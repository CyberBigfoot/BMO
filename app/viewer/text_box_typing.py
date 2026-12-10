"""Type a text box on the page instead of in a dialog, as in Acrobat and Foxit.

Two kinds share the editor:

* ``"comment"`` — **Comment ▸ Add text box** (and **Type on form**): a FreeText
  comment that lists in the Comments panel and can be flattened later.
* ``"page"`` — **Edit PDF ▸ Add text**: real page text, as Acrobat's Edit PDF ▸
  Add Text creates. **Edit text** changes it later like any other text.

Drag a box or click where the text goes, then type. The box grows as you type.
Click elsewhere, press Esc or Ctrl+Enter, or switch tools to finish; an empty
box is dropped. Font, size, alignment and color come from the panel on the
right and apply while typing. Finishing is one undoable edit.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import fitz
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPen, QTextCursor, QTextOption
from PyQt6.QtWidgets import QFrame, QGraphicsProxyWidget, QTextEdit

from app.editor import annotation_tools as annot

#: PDF base-14 code -> (screen family, bold, italic, Windows TrueType file).
FONTS = {
    "helv": ("Arial", False, False, "arial.ttf"),
    "hebo": ("Arial", True, False, "arialbd.ttf"),
    "heit": ("Arial", False, True, "ariali.ttf"),
    "tiro": ("Times New Roman", False, False, "times.ttf"),
    "tibo": ("Times New Roman", True, False, "timesbd.ttf"),
    "tiit": ("Times New Roman", False, True, "timesi.ttf"),
    "cour": ("Courier New", False, False, "cour.ttf"),
    "cobo": ("Courier New", True, False, "courbd.ttf"),
    "coit": ("Courier New", False, True, "couri.ttf"),
}
_ALIGN = {0: Qt.AlignmentFlag.AlignLeft, 1: Qt.AlignmentFlag.AlignHCenter,
          2: Qt.AlignmentFlag.AlignRight}


def _rgb(color) -> tuple[float, float, float]:
    c = QColor(color)
    return (c.redF(), c.greenF(), c.blueF())


def _unicode_font_file(fontname: str) -> str | None:
    """A TrueType face for text the base-14 fonts cannot encode.

    Windows has the faces themselves. Elsewhere fontconfig finds them, or a
    face with the same measurements (Liberation Sans for Arial, Liberation
    Serif for Times New Roman, Liberation Mono for Courier New)."""
    family, bold, italic, filename = FONTS.get(fontname, FONTS["helv"])
    if sys.platform == "win32":
        candidate = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
        return str(candidate) if candidate.exists() else None
    pattern = ":".join([family] + [style for style, on in (("bold", bold), ("italic", italic)) if on])
    try:
        found = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True,
                               text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    path = Path(found) if found else None
    return str(path) if path and path.suffix.lower() in (".ttf", ".otf") and path.exists() else None


def plan_page_text(page: fitz.Page, rect: fitz.Rect, text: str, *, fontname: str = "helv",
                   fontsize: float = 12, color=QColor("#1A1F2E"), align: int = 0):
    """Where and how *text* fits as page content: ``(rect, insert_textbox kwargs)``.

    The box grows downward, as seen on the page, until the text fits; if the
    page ends first, the text is made smaller. Measured on a scratch page, so
    the document is untouched; raises ``ValueError`` if it cannot fit.
    """
    kwargs = {"fontsize": fontsize, "color": _rgb(color), "align": align,
              "rotate": page.rotation, "fontname": fontname if fontname in FONTS else "helv"}
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        font_file = _unicode_font_file(fontname)
        if font_file:
            kwargs.update(fontname="BMOText" + kwargs["fontname"], fontfile=font_file)
    page_box = page.rect   # visual coordinates
    visual = fitz.Rect(rect) * page.rotation_matrix
    visual.normalize()
    with fitz.open() as scratch:
        trial = scratch.new_page(width=page.mediabox.width, height=page.mediabox.height)
        for _ in range(80):
            target = visual * page.derotation_matrix
            target.normalize()
            missing = trial.insert_textbox(target, text, **kwargs)
            if missing >= 0:
                return target, kwargs
            if visual.y1 < page_box.y1 - 1:
                visual.y1 = min(page_box.y1, visual.y1 - missing + 2)
            elif kwargs["fontsize"] > 4:
                kwargs["fontsize"] = max(4, kwargs["fontsize"] * .9)
            else:
                break
    raise ValueError("The text does not fit on the page. Make the box larger or the text smaller.")


def write_page_text(page: fitz.Page, rect: fitz.Rect, text: str, **style) -> fitz.Rect:
    """Write *text* as real page content in *rect*; returns the rectangle used."""
    target, kwargs = plan_page_text(page, rect, text, **style)
    page.insert_textbox(target, text, **kwargs)
    return target


class _BoxEdit(QTextEdit):
    """Plain-text typing surface; letters belong to the box, not tool keys."""

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(2)

    def event(self, event):
        from app.viewer.field_fill import _owns_shortcut
        if event.type() == QEvent.Type.ShortcutOverride and _owns_shortcut(event):
            event.accept()
            return True
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape or (
                    event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                    and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.session.finish()
                return True
        return super().event(event)


class TextBoxSession(QObject):
    """A text box being typed. ``canvas.field_editor`` holds it while open."""

    def __init__(self, canvas, page_index: int, rect, kind: str, *, text: str = "",
                 xref: int | None = None, style: dict | None = None, callout=None):
        super().__init__(canvas)
        self.canvas, self.state = canvas, canvas.state
        self.page_index, self.kind, self.xref = page_index, kind, xref
        #: A Callout's arrow tip (unrotated page point), or None for a text box.
        self.callout = fitz.Point(callout) if callout is not None else None
        self._leader = None
        self.name = "Callout" if self.callout is not None else (
            "Text box" if kind == "comment" else "Text")
        self.closed = False
        self.style = {"fontname": canvas.text_font, "fontsize": float(canvas.text_size),
                      "align": canvas.text_align, "color": QColor(canvas.text_color),
                      "opacity": canvas.annot_opacity}
        self.style.update(style or {})
        self.box = canvas.pdf_rect_to_scene(page_index, fitz.Rect(rect))
        self._min_height = self.box.height()
        self.control = _BoxEdit(self)
        self.control.setPlainText(text)
        self.control.setAccessibleName("Text box" if kind == "comment" else "New page text")
        self.proxy = QGraphicsProxyWidget()
        self.proxy.setWidget(self.control)
        self.proxy.setZValue(32)
        canvas._scene.addItem(self.proxy)
        if self.callout is not None:
            # The arrow shows while typing, from the box to the point.
            pen = QPen(QColor(self.style["color"]), 1.5)
            self._leader = canvas._scene.addLine(0, 0, 0, 0, pen)
            self._leader.setZValue(31)
        self.apply_style()
        self.control.document().contentsChanged.connect(self._grow)
        self._grow()
        canvas.ensureVisible(self.box, 40, 60)
        canvas.setFocus(Qt.FocusReason.OtherFocusReason)
        self.proxy.setFocus()
        self.control.setFocus(Qt.FocusReason.MouseFocusReason)
        self.control.moveCursor(QTextCursor.MoveOperation.End)

    # ------------------------------------------------------------ styling
    def apply_style(self, **changes) -> None:
        """Font, size, alignment or color changed in the panel."""
        self.style.update({k: v for k, v in changes.items() if v is not None})
        family, bold, italic, _ = FONTS.get(self.style["fontname"], FONTS["helv"])
        font = QFont(family)
        font.setBold(bold)
        font.setItalic(italic)
        font.setPixelSize(max(4, round(self.style["fontsize"] * self.canvas.zoom)))
        self.control.setFont(font)
        option = QTextOption(_ALIGN.get(int(self.style["align"]), Qt.AlignmentFlag.AlignLeft))
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.control.document().setDefaultTextOption(option)
        color = QColor(self.style["color"]).name()
        # An existing box is covered while it is retyped.
        background = "rgba(255,255,255,235)" if self.xref else "rgba(255,255,255,150)"
        self.control.setStyleSheet(
            f"QTextEdit {{ background: {background}; color: {color};"
            " border: 1px dashed #2785F5; selection-background-color: #9CC3F5; }")
        self._grow()

    def _grow(self) -> None:
        """Grow downward as lines are added, within the page."""
        if self.closed:
            return
        self.proxy.setGeometry(self.box)   # wrap at the current width first
        needed = self.control.document().size().height() + 4
        slot = self.canvas._slots.get(self.page_index)
        bottom = slot.rect.bottom() if slot is not None else self.box.bottom()
        height = min(max(self._min_height, needed), max(self._min_height, bottom - self.box.top()))
        if abs(height - self.box.height()) > .5:
            self.box.setHeight(height)
            self.proxy.setGeometry(self.box)
        self._update_leader()

    def _update_leader(self) -> None:
        if self._leader is None:
            return
        tip = self.canvas.pdf_rect_to_scene(
            self.page_index, fitz.Rect(self.callout, self.callout)).center()
        box = self.box
        x = min(max(tip.x(), box.left()), box.right())
        y = min(max(tip.y(), box.top()), box.bottom())
        if box.left() < tip.x() < box.right():
            x = box.center().x()
        else:
            y = box.center().y()
        self._leader.setLine(tip.x(), tip.y(), x, y)
        pen = self._leader.pen()
        pen.setColor(QColor(self.style["color"]))
        self._leader.setPen(pen)

    # ------------------------------------------------------------ ending
    def contains(self, scene_point) -> bool:
        return not self.closed and self.box.contains(scene_point)

    def _pdf_rect(self) -> fitz.Rect:
        canvas, page = self.canvas, self.state.doc[self.page_index]
        p0 = canvas._to_pdf(self.page_index, self.box.topLeft())
        p1 = canvas._to_pdf(self.page_index, self.box.bottomRight())
        rect = fitz.Rect(p0, p1) * page.derotation_matrix
        rect.normalize()
        return rect & (page.rect * page.derotation_matrix)

    def _detach(self) -> None:
        self.closed = True
        if self.canvas.field_editor is self:
            self.canvas.field_editor = None
        scene = self.proxy.scene()
        if scene is not None:
            scene.removeItem(self.proxy)
        if self._leader is not None:
            try:
                if self._leader.scene() is not None:
                    self._leader.scene().removeItem(self._leader)
            except RuntimeError:
                pass   # the scene was rebuilt and already deleted it
            self._leader = None
        self.proxy.deleteLater()
        self.canvas.setFocus()

    def finish(self, deferred: bool = False) -> bool:
        if self.closed:
            return True
        text = self.control.toPlainText()
        rect = self._pdf_rect()
        self._detach()
        if deferred:
            QTimer.singleShot(0, lambda: self._commit(text, rect))
            return True
        return self._commit(text, rect)

    def finish_quietly(self) -> None:
        self.finish()

    def _commit(self, text: str, rect: fitz.Rect) -> bool:
        state = self.state
        if not state.is_open:
            return True
        style = self.style
        page = state.doc[self.page_index]
        if self.xref is None and not text.strip():
            return True   # nothing typed
        try:
            if self.kind == "page":
                # Measured first, so a box that cannot fit changes nothing.
                target, kwargs = plan_page_text(
                    page, rect, text, fontname=style["fontname"], fontsize=style["fontsize"],
                    color=style["color"], align=int(style["align"]))
                state.begin_edit()
                page.insert_textbox(target, text, **kwargs)
            else:
                state.begin_edit()
                if self.xref is not None:
                    old = page.load_annot(self.xref)
                    if old is not None:
                        page.delete_annot(old)
                if text.strip():
                    annot.add_freetext(page, rect, text, style["fontsize"], style["color"],
                                       align=int(style["align"]), fontname=style["fontname"],
                                       opacity=style.get("opacity", 1.0), callout=self.callout)
            state.mark_modified()
            return True
        except ValueError as exc:
            self.canvas.operation_failed.emit(str(exc))
            return False

    def cancel(self) -> None:
        if not self.closed:
            self._detach()

    def discard(self) -> None:
        self.cancel()
