"""Persistent access to document navigation panels."""
from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QToolButton, QButtonGroup
from app.ui import icons


class NavigationRail(QFrame):
    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("NavigationRail")
        self.setFixedWidth(52)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 14, 5, 10)
        layout.setSpacing(8)
        self.buttons = []
        group = QButtonGroup(self)
        group.setExclusive(True)
        from app.ui.sidebar import PANEL_NAMES
        tips = {"Bookmarks": "Bookmarks — saved in the PDF",
                "Page marks": "Page marks — private, saved on this computer only"}
        for index, (icon, name) in enumerate(zip(("document", "outline", "comment", "pin",
                                                  "layers", "attach"), PANEL_NAMES)):
            button = QToolButton()
            button.setObjectName("NavRailButton")
            icons.themed(button.setIcon, icon, 21)
            button.setIconSize(QSize(21, 21))
            button.setCheckable(True)
            button.setToolTip(tips.get(name, name))
            button.setAccessibleName(name)
            button.clicked.connect(lambda _=False, i=index: self._select(window, i))
            group.addButton(button)
            self.buttons.append(button)
            layout.addWidget(button)
        self.buttons[0].setChecked(True)
        window.sidebar.tabs.currentChanged.connect(lambda i: self.buttons[i].setChecked(True))
        self.layers_button = self.buttons[PANEL_NAMES.index("Layers")]
        window.sidebar.layers.available.connect(self._set_layers_available)
        self._set_layers_available(window.sidebar.layers.has_layers)
        search = QToolButton()
        search.setObjectName("NavRailButton")
        icons.themed(search.setIcon, "search", 21)
        search.setToolTip("Search document (Ctrl+F)")
        search.setAccessibleName("Search document")
        search.clicked.connect(window.show_search)
        layout.insertWidget(2, search)
        layout.addStretch(1)
        layout.addWidget(window.sidebar_toggle_button)
        settings = QToolButton()
        settings.setObjectName("NavRailButton")
        icons.themed(settings.setIcon, "settings", 21)
        settings.setToolTip("Settings")
        settings.setAccessibleName("Settings")
        settings.clicked.connect(window.show_settings)
        layout.addWidget(settings)
        layout.addWidget(window.theme_button)
        layout.addWidget(window.help_button)

    def _set_layers_available(self, has_layers: bool) -> None:
        """Dim Layers for PDFs without optional-content layers."""
        self.layers_button.setEnabled(has_layers)
        self.layers_button.setToolTip("Layers" if has_layers else "Layers — this PDF has no layers")

    @staticmethod
    def _select(window, index):
        window.sidebar.show()
        window.sidebar.tabs.setCurrentIndex(index)
        from app.state.settings import get_settings
        get_settings().set("sidebar_visible", True)

