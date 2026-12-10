"""Edit one existing paragraph: plan where the text goes, then replace it.

Coordinates are unrotated page coordinates. Work is performed on a clone, so a
refused edit never changes the source document.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math

import fitz

from app.editor import fonts, paragraphs, tagged
from app.editor.paragraphs import TextBlock, text_blocks
from app.editor.text_layout import (_styles, check_text, guides_for, lay_out, paint, restyle,
                                    run_style, to_glyphs)

MARGIN = 4.0          # never grow text closer than this to the page edge
SMALLEST = .5         # shrink text at most this far to keep it on the page


@dataclass
class TextPlan:
    """Where edited text will go, before anything in the PDF changes."""

    rect: tuple
    layout: object
    scale: float = 1.0
    covers: bool = False    # runs into other text on the page


def page_bounds(page):
    return page.rect * page.derotation_matrix


def checked_rect(rect, page):
    r = fitz.Rect(rect)
    if not all(math.isfinite(v) for v in r) or r.is_empty or not page_bounds(page).contains(r):
        raise ValueError("The editing rectangle must be inside the page and have a positive size.")
    return r


class ParagraphEditor:
    """Lay out and apply edits to one paragraph of one page.

    Keeps fonts and surroundings resolved, so a plan is quick enough to make on
    every keystroke.
    """

    def __init__(self, page: fitz.Page, block: TextBlock, use_embedded: bool = True):
        if not block.supported:
            raise ValueError("This text is set at an angle, so it can't be edited in place. "
                             "Use Add text box to write over it.")
        self.page, self.block = page, block
        self._original = None
        self.resolver = fonts.FontResolver(page)
        self.resolver.use_embedded = use_embedded
        self.frame = paragraphs.frame_rect(block.rect, block.rotation)
        self.bounds = paragraphs.frame_rect(page_bounds(page), block.rotation)
        self.others = [paragraphs.frame_rect(other.rect, block.rotation) for other in text_blocks(page)
                       if not self._same(other)]

    def _same(self, other):
        return all(abs(a - b) < .05 for a, b in zip(other.rect, self.block.rect))

    # ------------------------------------------------------------- styles
    def chars(self, text, runs=None, family="original", size=None):
        if runs is not None:
            chars = [(ch, run_style(run)) for run in runs for ch in run.text]
        else:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            chars = list(zip(text, _styles(self.block, text)))
        scale = float(size) / self.block.size if size is not None else 1.0
        if family != "original" or scale != 1.0:
            chars = [(ch, restyle(style, family, scale)) for ch, style in chars]
        return chars

    def _measure_original(self, start, end):
        if self._original is None:
            glyphs = to_glyphs(self.resolver, [(ch, run_style(run)) for run in self.block.runs for ch in run.text])
            totals, total = [0.0] * (len(self.block.text) + 1), 0.0
            for glyph in glyphs:
                total += glyph.advance
                totals[glyph.pos + 1] = total
            self._original = totals
        return self._original[end] - self._original[start]

    # ------------------------------------------------------------ geometry
    def _room(self):
        """How far this paragraph may widen without touching anything."""
        u0, v0, u1, v1 = self.frame
        pad = max(2.0, .4 * self.block.size)
        margin = min(36.0, max(MARGIN, min([u0, *(o[0] for o in self.others)]) - self.bounds[0]))
        left, right = self.bounds[0] + margin, self.bounds[2] - margin
        for a0, b0, a1, b1 in self.others:
            if min(b1, v1) - max(b0, v0) > .2 * min(b1 - b0, v1 - v0):
                if a0 >= u1 - 1:
                    right = min(right, a0 - pad)
                elif a1 <= u0 + 1:
                    left = max(left, a1 + pad)
        return min(left, u0), max(right, u1)

    def _room_below(self, frame):
        u0, v0, u1, _ = frame
        bottom = self.bounds[3] - MARGIN
        below = self.frame[3] - .3 * self.block.size
        for a0, b0, a1, b1 in self.others:
            if b0 >= below and min(a1, u1) - max(a0, u0) > 0:
                bottom = min(bottom, b0 + .1 * self.block.size)
        return bottom - v0

    def _frame(self, frame, glyphs, moved):
        u0, v0, u1, v1 = frame
        if moved or self.block.soft_wrapped:
            return frame
        run = word = needed = longest = 0.0
        for glyph in glyphs:
            run = 0.0 if glyph.ch == "\n" else run + glyph.advance
            word = 0.0 if glyph.ch.isspace() else word + glyph.advance
            needed, longest = max(needed, run), max(longest, word)
        needed += max(0.0, self.block.indent) + .5
        left, right = self._room()
        # Rather use the margin than break a word or a number in two.
        if u0 + longest > right:
            right = min(self.bounds[2] - MARGIN, u0 + longest + .5)
        if u1 - longest < left:
            left = max(self.bounds[0] + MARGIN, u1 - longest - .5)
        if self._align == "center":
            middle = (u0 + u1) / 2
            half = max((u1 - u0) / 2, min(needed / 2, middle - left, right - middle))
            return middle - half, v0, middle + half, v1
        if self._align == "right":
            return min(u0, max(left, u1 - needed)), v0, u1, v1
        return u0, v0, max(u1, min(right, u0 + needed)), v1

    def _overlap(self, frame, other):
        slack = .22 * self.block.size
        return (min(frame[2], other[2]) - max(frame[0], other[0]) > 1
                and min(frame[3], other[3]) - max(frame[1], other[1]) > slack)

    def plan(self, text="", *, runs=None, family="original", size=None, spacing=None, align=None,
             rect=None, grow=True, fit=False) -> TextPlan:
        """Lay the text out, growing the box the way a person would expect.

        One line of text widens until it meets something, then wraps. Flowing
        paragraphs keep their width and grow downwards. Only text that would
        run off the page is made smaller (or, with *fit*, text that would run
        into what is below it).
        """
        block = self.block
        chars = self.chars(text, runs, family, size)
        written = "".join(ch for ch, _ in chars)
        check_text(written)
        self._align = align or block.align
        base = float(size if size is not None else block.size)
        spacing = float(spacing if spacing is not None else block.lineheight)
        if not 1 <= base <= 300 or not .5 <= spacing <= 3:
            raise ValueError("Choose a font size from 1 to 300 and line spacing from 0.5 to 3.")
        frame = paragraphs.frame_rect(rect, block.rotation) if rect is not None else self.frame
        indent = block.indent if self._align in ("left", "justify") else 0.0
        guides = guides_for(block, written, self._measure_original) if rect is None or same_width(rect, block) else ()
        original_sizes = {run.size for run in block.runs}
        scale = 1.0
        while True:
            styled = chars if scale == 1.0 else [(ch, restyle(style, scale=scale)) for ch, style in chars]
            glyphs = to_glyphs(self.resolver, styled)
            # The first line keeps its baseline unless the text is resized.
            sizes = Counter(g.style.size for g in glyphs if not g.ch.isspace())
            usual = max(sizes, key=sizes.get) if sizes else base * scale
            resized = usual / block.size if abs(usual / block.size - 1) > .02 and usual not in original_sizes else 1.0
            box = self._frame(frame, glyphs, rect is not None) if grow else frame
            first = (block.baseline if block.baseline is not None else block.size) * resized
            layout = lay_out(glyphs, box[2] - box[0], align=self._align, indent=indent * scale,
                             spacing=spacing, baseline=first, size=base * scale,
                             guides=guides if scale == 1.0 else (),
                             keep_pitch=resized == 1.0 and abs(spacing - block.lineheight) < .005)
            page_room = self.bounds[3] - MARGIN - box[1]
            available = min(page_room, max(self._room_below(box), self.frame[3] - self.frame[1])) if fit else page_room
            smallest = SMALLEST if fit else .8
            if not grow or layout.height <= max(available, self.frame[3] - self.frame[1]) or scale <= smallest:
                break
            scale = max(smallest, scale - .025)
        height = box[3] - box[1]
        if grow:
            if layout.height > max(page_room, height):
                # Near the foot of a page there is only room above.
                lift = min(layout.height - page_room, box[1] - self.bounds[1] - MARGIN)
                if layout.height - max(0, lift) > page_room + .5:
                    raise ValueError("There is too much text to fit on this page. Shorten it or use a smaller size.")
                box = (box[0], box[1] - lift, box[2], box[3] - lift)
            height = max(height, min(layout.height, self.bounds[3] - box[1]))
        inked = (box[0], box[1], box[2], box[1] + layout.height)
        covers = grow and any(self._overlap(inked, other) and not self._overlap(self.frame, other)
                              for other in self.others)
        return TextPlan(paragraphs.page_rect((box[0], box[1], box[2], box[1] + height), block.rotation),
                        layout, scale, covers)

    # ------------------------------------------------------------- applying
    def erase(self):
        """Remove the paragraph's original text, leaving everything else alone."""
        page, block = self.page, self.block
        doc = page.parent
        links = [link["xref"] for link in page.get_links() if link.get("xref")]
        # A character goes when a mark touches it, so each mark is a thin strip
        # along the middle of its line, clear of the lines above and below.
        for bbox in block.spans:
            r = fitz.Rect(bbox)
            if block.rotation in (90, 270):
                inset = max(r.width * .2, r.width * .5 - .15 * block.size)
                r.x0 += inset; r.x1 -= inset
            else:
                inset = max(r.height * .2, r.height * .5 - .15 * block.size)
                r.y0 += inset; r.y1 -= inset
            page.add_redact_annot(r, fill=False, cross_out=False)
        page.apply_redactions(images=0, graphics=0)
        self._restore_links(doc, page, links)

    @staticmethod
    def _restore_links(doc, page, before):
        """Editing words inside a hyperlink must not delete the hyperlink."""
        remaining = {link["xref"] for link in page.get_links() if link.get("xref")}
        lost = [xref for xref in before if xref not in remaining]
        if not lost:
            return
        kind, value = doc.xref_get_key(page.xref, "Annots")
        refs = []
        if kind == "xref":
            refs = tagged.array_items(doc.xref_object(int(value.split()[0]), compressed=True))
        elif kind == "array":
            refs = tagged.array_items(value)
        known = {int(r.split()[0]) for r in refs if r.endswith("R")}
        keep = []
        for xref in lost:
            try:
                if xref not in known and "/Link" in doc.xref_object(xref, compressed=True):
                    keep.append(f"{xref} 0 R")
            except Exception:
                continue
        if keep:
            doc.xref_set_key(page.xref, "Annots", "[" + " ".join(refs + keep) + "]")

    def apply(self, plan: TextPlan, *, invisible=None):
        block, page = self.block, self.page
        doc = page.parent
        marks = None
        if not block.invisible and tagged.is_tagged(doc):
            try:
                marks = tagged.shown_by_mark(doc, page)
            except Exception:
                marks = None
        self.erase()
        mark = None
        try:
            tagged.drop_empty_actual_text(page)
            if marks:
                now = tagged.shown_by_mark(doc, page)
                edited = [number for number, shown in marks.items() if now.get(number, 0) < shown]
                if edited and any(line.glyphs for line in plan.layout.lines):
                    mark = tagged.attach(doc, page, edited[0], marks)
        except Exception:
            mark = None   # the visible edit matters more than its tag
        paint(page, plan.rect, block.rotation, plan.layout,
              invisible=block.invisible if invisible is None else invisible, mark=mark)


def same_width(rect, block) -> bool:
    a = paragraphs.frame_rect(rect, block.rotation)
    b = paragraphs.frame_rect(block.rect, block.rotation)
    return abs((a[2] - a[0]) - (b[2] - b[0])) < .5


def check_editable(page):
    if list(page.annots(types=(fitz.PDF_ANNOT_REDACT,))):
        raise ValueError("Apply or remove pending redaction marks on this page before editing its text.")


def _drawn_correctly(page, plan) -> bool:
    """Confirm reused embedded fonts draw exactly the glyphs that were asked for."""
    wanted = Counter()
    for line in plan.layout.lines:
        for glyph in line.glyphs:
            if glyph.face.original and not glyph.ch.isspace():
                wanted[glyph.face.gid(glyph.ch)] += 1
    if not wanted:
        return True
    area = fitz.Rect(plan.rect) + (-20, -20, 20, 20)
    found = Counter(gid for span in page.get_texttrace() if fitz.Rect(span["bbox"]).intersects(area)
                    for _, gid, _, _ in span["chars"])
    return not wanted - found


def replace_text(data: bytes, page_index: int, block: TextBlock, text: str, rect=None, font="original",
                 size=None, lineheight=None, *, runs=None, align=None, grow=False, fit=False, look=None) -> bytes:
    """Replace one paragraph and return the edited PDF; *data* is never changed.

    With *grow* the box adapts to the text. Otherwise text must fit *rect*.
    *look* (from :mod:`app.editor.scan_text`) puts visible text over a scanned
    picture instead of only correcting the hidden recognized text.
    """
    for use_embedded in (True, False):
        with fitz.open(stream=data, filetype="pdf") as doc:
            page = doc[page_index]
            check_editable(page)
            target = tuple(checked_rect(rect, page)) if rect is not None else None
            # Work in unrotated coordinates throughout, then restore the page.
            rotation = page.rotation
            if rotation:
                page.set_rotation(0)
            editor = ParagraphEditor(page, block, use_embedded)
            if target is not None and not grow:
                for other in text_blocks(page):
                    box = fitz.Rect(other.rect)
                    if not editor._same(other) and fitz.Rect(target).intersects(box) \
                            and not fitz.Rect(block.rect).intersects(box):
                        raise ValueError("The replacement rectangle overlaps another text block. Resize it first.")
            plan = editor.plan(text, runs=runs, family=font, size=size, spacing=lineheight, align=align,
                               rect=target, grow=grow, fit=fit)
            if not grow:
                box = paragraphs.frame_rect(plan.rect, block.rotation)
                if plan.layout.height > box[3] - box[1] + .35 * (size or block.size):
                    raise ValueError("Text does not fit the box height. Enlarge the box or reduce the font size.")
            if look is not None:
                from app.editor import scan_text
                scan_text.apply(editor, plan, look)
            else:
                editor.apply(plan)
            if use_embedded and not _drawn_correctly(page, plan):
                continue
            if rotation:
                page.set_rotation(rotation)
            return doc.tobytes(garbage=4, deflate=True)
    raise ValueError("This text couldn't be changed without affecting its font.")


class ErasedPage:
    """The page without one paragraph, for drawing behind the on-page editor."""

    def __init__(self, data: bytes, page_index: int, block: TextBlock, look=None):
        self.doc = fitz.open(stream=data, filetype="pdf")
        page = self.doc[page_index]
        check_editable(page)
        rotation = page.rotation
        if rotation:
            page.set_rotation(0)
        editor = ParagraphEditor(page, block)
        if look is not None:
            from app.editor import scan_text
            scan_text.apply(editor, None, look)
        else:
            editor.erase()
        if rotation:
            page.set_rotation(rotation)
        self.page_index = page_index

    def pixmap(self, zoom, clip):
        return self.doc[self.page_index].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip,
                                                    colorspace=fitz.csRGB, alpha=False)

    def close(self):
        if not self.doc.is_closed:
            self.doc.close()
