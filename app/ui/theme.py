"""BMO visual language — color palettes and Qt stylesheet generation.

Two palettes (``dark`` is the powered-on default, ``light`` is the daytime
mode). :func:`apply_theme` installs a generated stylesheet on the running
``QApplication``. Colors come straight from the design language in the spec.
"""
from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

# --- BMO brand constants (shared across themes) -------------------------------
BMO_BLUE = "#6BA6FF"
SCREEN_BLUE = "#2875E5"
AMBER = "#F5A623"
DANGER = "#E05A5A"

DARK = {
    "bg": "#191B20",
    "surface": "#22252B",
    "surface_alt": "#2B2E35",
    "elevated": "#2B2E35",
    "border": "#393D46",
    "text": "#EDF0F5",
    "muted": "#A8B0BD",
    "accent": BMO_BLUE,
    "accent_text": "#191B20",
    "primary": "#2875E5",
    "primary_text": "#FFFFFF",
    "secondary": SCREEN_BLUE,
    "amber": AMBER,
    "danger": DANGER,
    "canvas": "#15171B",
    "selection": "#263C5B",
}

LIGHT = {
    "bg": "#F7F8FA",
    "surface": "#FFFFFF",         # title bar, toolbar, panels, menus, dialogs
    "surface_alt": "#F1F3F6",
    "elevated": "#FFFFFF",
    "border": "#E2E5EB",
    "text": "#202631",
    "muted": "#626C7A",
    "accent": "#2469CF",
    "accent_text": "#FFFFFF",
    "primary": "#2469CF",
    "primary_text": "#FFFFFF",
    "secondary": SCREEN_BLUE,
    "amber": AMBER,
    "danger": DANGER,
    "canvas": "#EEF0F3",
    "selection": "#E4EFFF",
}


def resolve_theme(name: str) -> str:
    """Map ``system`` to a concrete palette name."""
    if name == "system":
        try:
            hints = QApplication.styleHints()
            scheme = hints.colorScheme()
            from PyQt6.QtCore import Qt
            return "light" if scheme == Qt.ColorScheme.Light else "dark"
        except Exception:
            return "dark"
    return name if name in ("dark", "light") else "dark"


def palette(name: str) -> dict[str, str]:
    return LIGHT if resolve_theme(name) == "light" else DARK


def build_stylesheet(name: str, ui_scale: int | float = 100) -> str:
    c = dict(palette(name))
    try:
        scale = max(0.8, min(float(ui_scale) / 100.0, 2.0))
    except (TypeError, ValueError):
        scale = 1.0
    # Pixel sizes keep the Qt stylesheet consistent across platform styles;
    # the application font below scales native controls to match.
    c["font_size"] = 14
    from app.utils.paths import asset_path
    mode = resolve_theme(name)
    c["arrow_up"] = asset_path(f"icons/ui-up-{mode}.svg").as_posix()
    c["arrow_down"] = asset_path(f"icons/ui-down-{mode}.svg").as_posix()
    c["check_icon"] = asset_path("icons/ui-check.svg").as_posix()
    sheet = _QSS_TEMPLATE.format(**c)
    # Scale explicit hierarchy sizes with the same accessibility preference.
    import re
    return re.sub(r"font-size: (\d+)px", lambda m: f"font-size: {max(11, round(int(m[1]) * scale))}px", sheet)


def apply_theme(app: QApplication, name: str, ui_scale: int | float = 100) -> None:
    from app.ui.readability import install
    install(app)
    c = palette(name)
    sheet = build_stylesheet(name, ui_scale)
    if app.styleSheet() != sheet:
        app.setStyleSheet(sheet)
    try:
        scale = max(0.8, min(float(ui_scale) / 100.0, 2.0))
    except (TypeError, ValueError):
        scale = 1.0
    font = app.font()
    if font.pointSizeF() != 10.0 * scale:
        font.setPointSizeF(10.0 * scale)
        app.setFont(font)
    # A matching QPalette keeps native widgets (tooltips, dialogs) consistent.
    qp = QPalette()
    qp.setColor(QPalette.ColorRole.Window, QColor(c["bg"]))
    qp.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    qp.setColor(QPalette.ColorRole.Base, QColor(c["surface"]))
    qp.setColor(QPalette.ColorRole.AlternateBase, QColor(c["surface_alt"]))
    qp.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    qp.setColor(QPalette.ColorRole.Button, QColor(c["surface"]))
    qp.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    qp.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
    qp.setColor(QPalette.ColorRole.HighlightedText, QColor(c["accent_text"]))
    qp.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["elevated"]))
    qp.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    qp.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["muted"]))
    if app.palette() != qp:
        app.setPalette(qp)


_QSS_TEMPLATE = """
* {{
    font-family: "Inter", "Segoe UI", sans-serif;
    font-size: {font_size}px;
}}
QWidget {{
    background-color: {bg};
    color: {text};
}}
QToolTip {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {accent};
    border-radius: 4px;
    padding: 4px 8px;
}}
/* Labels never paint their own box on a panel/dialog surface; the few that
   need a background (e.g. #Readout) opt back in via their own ID rule. */
QLabel {{ background: transparent; }}

/* --- Panels / surfaces --- */
QFrame#Panel, QFrame#Sidebar, QFrame#RightPanel {{
    background-color: {surface};
    border: none;
    border-radius: 8px;
}}
/* The right-panel content host must be transparent or it paints a darker box
   behind the tool tips / controls instead of showing the panel surface. */
QWidget#RightPanelBody {{ background: transparent; }}
QFrame#TitleBar {{
    background-color: {surface};
    border-bottom: 1px solid {border};
}}
/* Title-bar children must be transparent so nothing paints a box on the bar. */
QFrame#TitleBar QLabel {{ background: transparent; }}
QFrame#TitleBar QPushButton {{ background: transparent; border: none; }}
QLabel#TitleText {{
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 1px;
    color: {text};
    background: transparent;
}}
QLabel#TitleSub {{
    font-size: 12px;
    font-weight: 600;
    color: {muted};
    background: transparent;
}}
QLabel#SectionHeader {{
    color: {muted};
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    padding: 6px 8px 2px 8px;
}}
QLabel#Muted {{ color: {muted}; }}

/* --- Menu bar --- */
QMenuBar {{
    background-color: {surface};
    color: {text};
    border-bottom: 1px solid {border};
    padding: 2px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 6px 12px;
    border-radius: 4px;
}}
QMenuBar::item:selected {{ background-color: {surface_alt}; }}
QMenuBar::item:pressed {{ background-color: {accent}; color: {accent_text}; }}
QMenu {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 6px 24px 6px 24px;
    border-radius: 4px;
}}
QMenu::item:selected {{ background-color: {accent}; color: {accent_text}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 6px; }}

/* --- Toolbars --- */
QToolBar {{
    background-color: {surface};
    border: none;
    border-bottom: 1px solid {border};
    spacing: 3px;
    padding: 6px 8px;
}}
QToolBar::separator {{
    background: {border};
    width: 1px;
    margin: 5px 6px;
}}
/* No min-width/min-height here: a QSS minimum lets layouts squeeze a button
   below its natural (text-based) size, which mid-elides ribbon labels
   ("Zoo...out"). Padding alone keeps icon-only buttons a comfortable size. */
QToolButton {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 5px;
}}
QToolButton:hover {{ background-color: {surface_alt}; border-color: {border}; }}
QToolButton:focus {{ border: 2px solid {secondary}; }}
QToolButton:pressed, QToolButton:checked {{
    background-color: {accent};
    color: {accent_text};
    border-color: {accent};
}}
QToolButton::menu-indicator {{ image: none; }}
QToolButton#DangerTool:hover {{ background-color: {danger}; color: #fff; }}

/* --- Ribbon (tab strip + grouped button band) --- */
QFrame#Ribbon {{
    background-color: {surface};
    border: none;
    border-bottom: 1px solid {border};
}}
QWidget#RibbonTabs {{
    background-color: {surface};
    border-bottom: 1px solid {border};
}}
QToolButton#RibbonTab {{
    background: transparent;
    color: {muted};
    border: none;
    border-top: 2px solid transparent;
    border-radius: 0;
    padding: 6px 16px 7px 16px;
    font-size: 13px;
    font-weight: 600;
}}
QToolButton#RibbonTab:hover {{ color: {text}; background-color: {surface_alt}; }}
QToolButton#RibbonTab:checked {{
    color: {accent};
    background-color: {surface_alt};
    border-top: 2px solid {accent};
}}
QScrollArea#RibbonScroll {{ background: transparent; border: none; }}
QWidget#RibbonPage {{ background-color: {surface}; }}
QToolButton#RibbonBtn {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 6px;
    font-size: 11px;
}}
QDialog#CommandPalette {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
}}
QDialog#CommandPalette QLineEdit {{
    font-size: 14px;
    padding: 8px 10px;
}}
QDialog#CommandPalette QLabel#PaletteTitle {{ font-weight: 600; }}
QDialog#CommandPalette QToolButton#PaletteClose {{ border: none; border-radius: 4px; padding: 4px; }}
QDialog#CommandPalette QToolButton#PaletteClose:hover {{ background-color: {surface_alt}; }}
QDialog#CommandPalette QListWidget {{
    border: none;
    background: transparent;
    font-size: 13px;
}}
QToolButton#RibbonBtn:hover {{ background-color: {surface_alt}; border-color: {border}; }}
QToolButton#RibbonBtn:focus, QToolButton#RibbonChrome:focus, QToolButton#RibbonTab:focus {{
    border: 2px solid {secondary};
}}
QToolButton#RibbonBtn:checked, QToolButton#RibbonBtn[active="true"] {{
    background-color: {accent};
    color: {accent_text};
    border-color: {accent};
}}
QToolButton#RibbonBtn[danger="true"]:hover {{ background-color: {danger}; color: #fff; }}
QToolButton#RibbonBtn[has_menu="true"] {{ padding-right: 18px; }}
QToolButton#RibbonBtn::menu-indicator {{ image: none; }}
QToolButton#RibbonChrome {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px;
}}
QToolButton#RibbonChrome:hover {{ background-color: {surface_alt}; border-color: {border}; }}
QToolButton#RibbonChrome::menu-indicator {{ image: none; }}
QLabel#RibbonCaption {{
    color: {muted};
    font-size: 11px;
    font-weight: 600;
}}
QFrame#RibbonSep {{ color: {border}; max-width: 1px; margin: 8px 5px; }}

/* Compact, editable readouts in the ribbon (page x/y, zoom %). */
QLabel#Readout, QSpinBox#RibbonReadout, QComboBox#RibbonReadout {{
    color: {text};
    background-color: {bg};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: 600;
    font-size: 12px;
}}
QSpinBox#RibbonReadout:disabled, QComboBox#RibbonReadout:disabled {{
    background-color: {surface_alt};
    color: {muted};
}}

/* --- Buttons --- */
QPushButton {{
    background-color: {surface_alt};
    color: {text};
    border: 1px solid {border};
    border-radius: 4px;
    padding: 7px 16px;
    font-weight: 500;
}}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:focus {{ border: 2px solid {secondary}; }}
QPushButton:pressed {{ background-color: {elevated}; }}
QPushButton:disabled {{ color: {muted}; border-color: {border}; }}
QPushButton#Segment {{ padding: 6px 10px; }}
QPushButton#Segment:checked {{ background-color: {selection}; color: {accent}; border-color: {accent}; font-weight: 600; }}
QPushButton#Primary {{
    background-color: {accent};
    color: {accent_text};
    border: none;
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background-color: {secondary}; color: #fff; }}
QPushButton#Danger {{
    background-color: {danger};
    color: #fff;
    border: none;
}}
QPushButton#WindowControl {{
    background: transparent;
    border: none;
    border-radius: 0;
    padding: 6px 12px;
    color: {muted};
}}
QPushButton#WindowControl:hover {{ background-color: {surface_alt}; color: {text}; }}
QPushButton#CloseControl:hover {{ background-color: {danger}; color: #fff; }}

/* --- Inputs --- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {bg};
    color: {text};
    border: 1px solid {border};
    border-radius: 4px;
    padding: 6px 8px;
    selection-background-color: {accent};
    selection-color: {accent_text};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 2px solid {secondary};
}}
QLineEdit#SearchBar {{
    background-color: {bg};
    border-radius: 14px;
    padding: 6px 14px;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
/* The parent already provides the frame and padding. Styling these embedded
   editors like standalone QLineEdits clips their text inside numeric fields. */
QAbstractSpinBox QLineEdit, QComboBox QLineEdit,
QAbstractSpinBox QLineEdit:focus, QComboBox QLineEdit:focus {{
    border: none;
    border-radius: 0;
    padding: 0;
    background: transparent;
}}
QComboBox QAbstractItemView {{
    background-color: {elevated};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {accent};
    selection-color: {accent_text};
    border-radius: 4px;
}}

/* --- Check / radio --- */
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px;
    border: 1px solid {border};
    background: {bg};
}}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
}}
QCheckBox::indicator:focus, QRadioButton::indicator:focus {{ border: 2px solid {secondary}; }}

/* --- Group boxes --- */
QGroupBox {{
    background: transparent;
    border: 1px solid {border};
    border-radius: 8px;
    margin-top: 14px;
    padding: 10px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: {accent};
}}

/* --- Tabs (document tabs) --- */
QTabWidget::pane {{ border: none; }}
QTabBar {{ background: {bg}; qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: {surface};
    color: {muted};
    border: 1px solid {border};
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 7px 16px;
    margin-right: 2px;
    max-width: 240px;
}}
QTabBar::tab:selected {{
    background: {surface_alt};
    color: {text};
    border-top: 2px solid {accent};
}}
QTabBar::tab:hover {{ color: {text}; }}
QTabBar::tab:focus {{ border: 2px solid {secondary}; }}
/* Per-tab close button (a QToolButton installed on the tab's right side). */
QToolButton#TabClose {{
    background: transparent;
    border: none;
    border-radius: 4px;
    padding: 1px;
    margin-left: 4px;
}}
QToolButton#TabClose:hover {{ background-color: {danger}; }}

/* --- Lists / trees (sidebar, annotations, outline) --- */
QListWidget, QTreeWidget, QTreeView, QListView {{
    background-color: {surface};
    border: none;
    border-radius: 8px;
    padding: 4px;
}}
QListWidget::item, QTreeWidget::item {{
    padding: 5px 6px;
    border-radius: 4px;
}}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {accent};
    color: {accent_text};
}}
QListWidget::item:hover, QTreeWidget::item:hover {{ background-color: {surface_alt}; }}
QHeaderView::section {{
    background-color: {surface_alt};
    color: {muted};
    border: none;
    padding: 4px 8px;
}}

/* --- Inner side tabs (Thumbnails/Outline/...) --- */
QTabWidget#SidebarTabs::pane {{
    border: none;
    background: {surface};
}}
QTabWidget#SidebarTabs > QTabBar::tab {{
    border-radius: 4px;
    padding: 6px 10px;
    margin: 2px;
    max-width: 9999px;
}}

/* --- Splitter --- */
QSplitter::handle {{ background: {bg}; }}
QSplitter::handle:horizontal {{ width: 4px; }}
QSplitter::handle:hover {{ background: {accent}; }}

/* --- Scrollbars --- */
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {border};
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {accent}; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {border};
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{ background: {accent}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* --- Status bar --- */
QStatusBar {{
    background-color: {surface};
    color: {muted};
    border-top: 1px solid {border};
}}
QStatusBar QLabel {{ color: {muted}; padding: 0 6px; }}
QStatusBar::item {{ border: none; }}

/* --- Progress --- */
QProgressBar {{
    background-color: {bg};
    border: 1px solid {border};
    border-radius: 6px;
    text-align: center;
    color: {text};
    height: 16px;
}}
QProgressBar::chunk {{ background-color: {accent}; border-radius: 5px; }}

/* --- Slider --- */
QSlider::groove:horizontal {{ height: 4px; background: {border}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {accent};
    width: 14px; height: 14px;
    margin: -6px 0;
    border-radius: 7px;
}}

/* --- Dialogs --- */
QDialog {{ background-color: {surface}; }}
QDialog QLabel {{ color: {text}; }}

/* Approved document-studio refresh. */
QWidget {{ background: transparent; }}
QMainWindow, QStackedWidget {{ background: {bg}; }}
QDialog, QMenu {{ background: {surface}; }}
QFrame#Sidebar, QFrame#RightPanel {{ border-radius: 0; }}
QFrame#Sidebar {{ background: {bg}; border-right: 1px solid {border}; }}
QFrame#RightPanel {{ border-left: 1px solid {border}; }}
QLabel#InspectorHeading, QLabel#SidebarHeading {{ font-size: 15px; font-weight: 600; color: {text}; }}
QLabel#SectionHeader {{ text-transform: none; padding: 10px 0 2px; font-size: 13px; color: {text}; }}
QFrame#TitleBar {{ background: {bg}; border: none; }}
QLabel#TitleText {{ font-size: 18px; letter-spacing: 0; }}
QToolButton#TitleAction {{ padding: 6px 9px; }}
QToolButton#TitleSave, QPushButton#Primary {{ background: {primary}; color: {primary_text}; border: none; border-radius: 6px; padding: 7px 18px; }}
QToolButton#TitleSave:hover, QPushButton#Primary:hover {{ background: {secondary}; }}
QTabBar#DocumentTabs {{ background: transparent; }}
QTabBar#DocumentTabs::tab {{ background: transparent; border: none; padding: 10px 12px; min-width: 100px; max-width: 260px; }}
QTabBar#DocumentTabs::tab:selected {{ background: {surface}; color: {text}; border: none; }}
QToolButton#HomeTab:checked {{ background: {surface}; color: {accent}; border: none; }}
QWidget#RibbonTabs {{ background: {bg}; border: none; }}
QToolButton#RibbonTab {{ font-size: 13px; color: {text}; font-weight: 500; border: none; border-bottom: 2px solid transparent; padding: 10px 13px; }}
QToolButton#RibbonTab:checked {{ background: transparent; color: {accent}; border: none; border-bottom: 2px solid {accent}; }}
QToolButton#RibbonBtn {{ font-size: 13px; padding: 7px 9px; }}
QToolButton#RibbonBtn:checked, QToolButton#RibbonBtn[active="true"], QToolButton#NavRailButton:checked {{ background: {selection}; color: {accent}; border: 1px solid transparent; }}
QToolButton#NavRailButton {{ padding: 10px; border: none; border-radius: 7px; }}
QFrame#NavigationRail {{ background: {bg}; border-right: 1px solid {border}; }}
QToolButton#ToolSearch {{ border: 1px solid {border}; border-radius: 6px; color: {muted}; padding: 5px 12px; }}
QSpinBox#RibbonReadout, QComboBox#RibbonReadout {{ background: transparent; font-weight: 400; font-size: 13px; padding: 4px 8px; }}
QPushButton {{ background: transparent; border-radius: 6px; }}
QFrame#NoticeBar {{ background: {selection}; border: none; border-bottom: 1px solid {border}; }}
QLabel#NoticeText {{ color: {text}; font-size: 13px; }}
QFrame#NoticeBar QPushButton, QFrame#ClickHint QPushButton {{ padding: 5px 14px; }}
QFrame#ClickHint {{ background: {surface}; border: 1px solid {border}; border-radius: 10px; }}
QFrame#ClickHint QLabel {{ color: {text}; font-size: 13px; }}
QToolButton#FormatButton {{ border: 1px solid transparent; border-radius: 6px; padding: 5px; }}
QToolButton#FormatButton:hover {{ background: {surface_alt}; }}
QToolButton#FormatButton:checked {{ background: {selection}; border-color: {accent}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {surface_alt}; border-radius: 6px; }}
QLineEdit#SearchBar {{ border-radius: 6px; }}
QListWidget#PageThumbnails {{ background: {bg}; border-radius: 0; }}
QListWidget#PageThumbnails::item {{ padding: 10px; border: 1px solid transparent; border-radius: 6px; }}
QListWidget#PageThumbnails::item:selected {{ background: {selection}; color: {accent}; border: 1px solid {accent}; }}
QSplitter::handle {{ background: {border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QStatusBar {{ padding: 3px 8px; }}
QStatusBar QLabel {{ padding: 0 4px; }}
QStatusBar QPushButton {{ border: none; padding: 4px 7px; color: {muted}; }}
QScrollBar:vertical {{ width: 10px; }}
QScrollBar:horizontal {{ height: 10px; }}
QToolButton:disabled {{ color: {muted}; }}
QComboBox::down-arrow {{ image: url("{arrow_down}"); width: 12px; height: 12px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 18px; border: none; background: transparent; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 18px; border: none; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{arrow_up}"); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{arrow_down}"); width: 10px; height: 10px; }}
QCheckBox::indicator:checked {{ image: url("{check_icon}"); background: {primary}; border-color: {primary}; }}
QCheckBox:focus {{ outline: none; }}
"""
