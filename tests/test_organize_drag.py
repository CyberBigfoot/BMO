"""Dragging page thumbnails reorders the PDF (sidebar and Organize pages)."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PyQt6.QtWidgets import QApplication

from app.tools import page_manager as pm


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    appdata = tmp_path / "appdata"
    (appdata / "BMO").mkdir(parents=True)
    (appdata / "BMO" / "settings.json").write_text(
        json.dumps({"check_for_updates": False}), encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    import app.state.settings as settings_mod
    monkeypatch.setattr(settings_mod, "_INSTANCE", None)
    from app.main_window import MainWindow
    win = MainWindow()
    win.resize(1280, 860)
    win.show()
    yield win
    for i in range(win.tabs.count()):
        win.tabs.widget(i).state.mark_saved()
    win.close()
    win.deleteLater()
    qt_app.processEvents()


def _texts(state):
    return [state.doc[i].get_text().strip() for i in range(state.page_count)]


def _drag(panel, mime, pos: QPoint) -> bool:
    """Enter, move and drop at *pos* on the list's viewport, as Qt delivers a drag."""
    viewport = panel.viewport()
    actions = Qt.DropAction.MoveAction | Qt.DropAction.CopyAction
    buttons, mods = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    enter = QDragEnterEvent(pos, actions, mime, buttons, mods)
    QApplication.sendEvent(viewport, enter)
    if not enter.isAccepted():
        return False
    move = QDragMoveEvent(pos, actions, mime, buttons, mods)
    QApplication.sendEvent(viewport, move)
    assert panel._drop_line is not None                    # the blue insertion bar shows
    drop = QDropEvent(QPointF(pos), actions, mime, buttons, mods, QEvent.Type.Drop)
    QApplication.sendEvent(viewport, drop)
    return drop.isAccepted()


def _right_of(panel, page: int) -> QPoint:
    rect = panel.visualItemRect(panel.item(page))
    return QPoint(rect.right() - 3, rect.center().y())


def _left_of(panel, page: int) -> QPoint:
    rect = panel.visualItemRect(panel.item(page))
    return QPoint(rect.left() + 3, rect.center().y())


def test_order_after_move():
    assert pm.order_after_move(5, [0], 3) == ([1, 2, 0, 3, 4], [2])
    assert pm.order_after_move(5, [3], 0) == ([3, 0, 1, 2, 4], [0])
    assert pm.order_after_move(5, [1, 3], 5) == ([0, 2, 4, 1, 3], [3, 4])
    assert pm.order_after_move(5, [1, 3], 2) == ([0, 1, 3, 2, 4], [1, 2])
    assert pm.order_after_move(3, [1], 1)[0] == [0, 1, 2]   # dropped beside itself


def test_lists_accept_drops_on_the_viewport(qt_app):
    from app.viewer.thumbnail_panel import ThumbnailPanel
    panel = ThumbnailPanel()
    try:
        # Static movement turns viewport drops off; that refused every drag.
        assert panel.viewport().acceptDrops() and panel.dragEnabled()
    finally:
        panel.deleteLater()


def test_drag_reorders_in_organize_pages(window, qt_app, make_pdf):
    from app.ui.dialogs.organize_pages_dialog import OrganizePagesDialog
    window.open_path(str(make_pdf(("one", "two", "three", "four"))))
    state = window.current_state()
    dialog = OrganizePagesDialog(window, state)
    dialog.resize(1100, 700)
    dialog.show()
    qt_app.processEvents()
    grid = dialog.pages
    try:
        assert grid._columns() > 1                            # a grid, not a column
        assert _drag(grid, grid.page_mime([0]), _right_of(grid, 2))
        assert _texts(state) == ["two", "three", "one", "four"]
        assert dialog.selection() == [2]                      # the moved page stays selected
        # Several pages move together and keep their order.
        assert _drag(grid, grid.page_mime([1, 3]), _left_of(grid, 0))
        assert _texts(state) == ["three", "four", "two", "one"]
        assert dialog.selection() == [0, 1]
        state.undo()
        assert _texts(state) == ["two", "three", "one", "four"]
        # Drags from another list are not taken as page moves.
        other = QMimeData()
        other.setData("application/x-bmo-pages", b'{"panel": 1, "pages": [0]}')
        assert not _drag(grid, other, _right_of(grid, 3))
        assert _texts(state) == ["two", "three", "one", "four"]
    finally:
        dialog.close()
        dialog.deleteLater()


def test_drop_pdf_file_into_organize_pages(window, qt_app, make_pdf):
    from app.ui.dialogs.organize_pages_dialog import OrganizePagesDialog
    window.open_path(str(make_pdf(("one", "two"))))
    extra = make_pdf(("new A", "new B"), name="extra.pdf")
    state = window.current_state()
    dialog = OrganizePagesDialog(window, state)
    dialog.resize(1100, 700)
    dialog.show()
    qt_app.processEvents()
    try:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(extra))])
        assert _drag(dialog.pages, mime, _right_of(dialog.pages, 0))
        assert _texts(state) == ["one", "new A", "new B", "two"]
        assert dialog.selection() == [1, 2]
    finally:
        dialog.close()
        dialog.deleteLater()


def test_sidebar_thumbnails_drag_vertically(window, qt_app, make_pdf):
    window.open_path(str(make_pdf(("one", "two", "three"))))
    state = window.current_state()
    thumbs = window.sidebar.thumbnails
    qt_app.processEvents()
    if thumbs._columns() > 1:
        pytest.skip("sidebar is wide enough for a grid here")
    rect = thumbs.visualItemRect(thumbs.item(2))
    below_last = QPoint(rect.center().x(), rect.bottom() - 3)
    assert _drag(thumbs, thumbs.page_mime([0]), below_last)
    assert _texts(state) == ["two", "three", "one"]
    # A PDF dropped on the sidebar is left for the window, which opens it.
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(make_pdf(("x",), name="x.pdf")))])
    enter = QDragEnterEvent(below_last, Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    thumbs.dragEnterEvent(enter)          # sent through Qt it goes on to the window
    assert not enter.isAccepted()


def test_menu_moves_several_pages(window, qt_app, make_pdf):
    window.open_path(str(make_pdf(("one", "two", "three", "four"))))
    state = window.current_state()
    assert window.on_thumb_context("move_down", [0, 1]) == [1, 2]
    assert _texts(state) == ["three", "one", "two", "four"]
    assert window.on_thumb_context("move_up", [1, 2]) == [0, 1]
    assert _texts(state) == ["one", "two", "three", "four"]
    assert pm.move_pages_to(state, [0], 3) == [3]
    assert _texts(state) == ["two", "three", "four", "one"]
