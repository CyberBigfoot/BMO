"""Exercise the actual mouse target in the title bar after theme changes."""
import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from test_window_layout_state import qt_app, window, _open_doc


def _settle(app):
    for _ in range(5):
        app.processEvents()


def _blank_target(win):
    bar = win.title_bar.document_tabs
    point = QPoint(bar.width()-24, bar.height()//2)
    assert bar.tabAt(point) == -1
    target = bar.childAt(point) or bar
    return target, target.mapFrom(bar, point)


def _drag(target, point, delta):
    start = target.mapToGlobal(point)
    QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=point)
    end = start + delta
    event = QMouseEvent(QEvent.Type.MouseMove, QPointF(target.mapFromGlobal(end)),
                       QPointF(end), Qt.MouseButton.NoButton,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(target, event)
    QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=target.mapFromGlobal(end))


@pytest.mark.parametrize("with_document", [False, True])
def test_blank_title_space_drags_after_repeated_theme_changes(window, tmp_path, qt_app, with_document):
    win, _ = window({"theme":"light", "check_for_updates":False})
    if with_document:
        _open_doc(win, tmp_path)
    for theme in ("light", "dark", "light", "dark"):
        win.set_theme(theme)
        win.showNormal()
        win.move(80, 90)
        _settle(qt_app)
        target, point = _blank_target(win)
        before = win.pos()
        delta = QPoint(90, 65)
        _drag(target, point, delta)
        _settle(qt_app)
        assert win.pos() == before + delta, f"Title bar did not drag in {theme}"


def test_blank_title_space_double_click_and_restore_drag(window, qt_app):
    win, _ = window({"theme":"light", "check_for_updates":False})
    win.set_theme("dark")
    win.showNormal()
    _settle(qt_app)
    target, point = _blank_target(win)
    QTest.mouseDClick(target, Qt.MouseButton.LeftButton, pos=point)
    _settle(qt_app)
    assert win.isMaximized()
    target, point = _blank_target(win)
    _drag(target, point, QPoint(50, 100))
    _settle(qt_app)
    assert not win.isMaximized()
    target, point = _blank_target(win)
    before = win.pos()
    _drag(target, point, QPoint(35, 40))
    _settle(qt_app)
    assert win.pos() == before + QPoint(35, 40)


def test_document_tabs_and_home_keep_their_own_mouse_actions(window, tmp_path, qt_app):
    win, _ = window({"theme":"light", "check_for_updates":False})
    first = _open_doc(win, tmp_path)
    first_tab = win.current_tab()
    other = tmp_path/"other.pdf"
    other.write_bytes(first.read_bytes())
    win.open_path(other)
    win.set_theme("dark")
    _settle(qt_app)
    before = win.pos()
    bar = win.title_bar.document_tabs
    point = bar.tabRect(0).center()
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=point)
    assert win.current_tab() is first_tab
    _drag(bar, point, bar.tabRect(1).center()-point)
    _settle(qt_app)
    assert win.tabs.widget(1) is first_tab
    assert win.pos() == before
    QTest.mouseClick(win.title_bar.home_button, Qt.MouseButton.LeftButton)
    assert win.workspace_stack.currentWidget() is win.home
    assert win.pos() == before


def test_drag_space_remains_when_tabs_overflow(window, tmp_path, qt_app):
    win, _ = window()
    title = win.title_bar
    source = _open_doc(win, tmp_path, pages=1)
    for index in range(4):
        path = tmp_path / f"Another document with a long title {index}.pdf"
        path.write_bytes(source.read_bytes())
        win.open_path(path)
    win.resize(900, 650)
    _settle(qt_app)
    assert sum(title.document_tabs.tabRect(i).width() for i in range(5)) > title.document_tabs.width()
    point = QPoint(title.min_btn.x() - 28, title.height() // 2)
    assert title.childAt(point) is None
    initial = win.pos()
    delta = QPoint(60, 35)
    _drag(title, point, delta)
    assert win.pos() == initial + delta


@pytest.mark.parametrize("with_document", [False, True])
def test_resizing_from_each_actual_window_edge_and_corner(window, tmp_path, qt_app, with_document):
    win, _ = window()
    if with_document:
        _open_doc(win, tmp_path)
    win.setGeometry(80, 90, 1040, 690)
    _settle(qt_app)
    original = win.geometry()
    for x_side, y_side in ((-1, 0), (1, 0), (0, -1), (0, 1),
                           (-1, -1), (-1, 1), (1, -1), (1, 1)):
        win.setGeometry(original)
        _settle(qt_app)
        point = QPoint({-1: 3, 0: win.width() // 2, 1: win.width() - 4}[x_side],
                       {-1: 3, 0: win.height() // 2, 1: win.height() - 4}[y_side])
        assert win.childAt(point) is None
        delta = QPoint(30 * x_side, 24 * y_side)
        _drag(win, point, delta)
        assert win.geometry() == original.adjusted(min(0, delta.x()), min(0, delta.y()),
                                                   max(0, delta.x()), max(0, delta.y()))

    # Shrinking from the top left stops at the minimum and holds the opposite corner.
    win.setGeometry(original)
    _drag(win, QPoint(3, 3), QPoint(original.width(), original.height()))
    assert win.size() == win.minimumSize()
    assert win.geometry().bottomRight() == original.bottomRight()


def test_resize_border_tracks_maximize_fullscreen_and_restore(window, qt_app):
    win, _ = window()
    for change_state in (win.showMaximized, win.showFullScreen):
        change_state()
        _settle(qt_app)
        assert win.centralWidget().geometry() == win.rect()
        win.showNormal()
        _settle(qt_app)
        assert win.childAt(QPoint(2, 2)) is None
