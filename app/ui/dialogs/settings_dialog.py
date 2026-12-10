"""Preferences dialog (Settings) — mirrors the options in spec section 10.

The options are grouped by what people come here to change: how BMO looks,
what happens when files open, how work is saved, and privacy. Each control
keeps its attribute name and stored value; only the wording and grouping are
for people. Every control has a tooltip saying what it does.
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.state.settings import get_settings
from app.utils import shell_merge


def _combo(options: list[tuple[str, object]], current, *, custom_suffix=None) -> QComboBox:
    box = QComboBox()
    for label, value in options:
        box.addItem(label, value)
    idx = box.findData(current)
    if idx < 0 and custom_suffix is not None:
        box.addItem(f"{current}{custom_suffix}", current)
        idx = box.count() - 1
    if idx >= 0:
        box.setCurrentIndex(idx)
    return box


def _section(title: str, rows) -> QGroupBox:
    """A titled group of (label, control, help) rows; help becomes the tooltip."""
    box = QGroupBox(title)
    form = QFormLayout(box)
    for label, control, help_text in rows:
        control.setToolTip(help_text)
        control.setAccessibleDescription(help_text)
        if label:
            caption = QLabel(label)
            caption.setToolTip(help_text)
            caption.setBuddy(control)
            form.addRow(caption, control)
        else:
            form.addRow(control)
    return box


class SettingsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        from app.ui.dialogs.responsive import enable_dialog_resize
        enable_dialog_resize(self)
        self.setMinimumWidth(480)
        s = get_settings()

        # --- Appearance ---
        self.theme = _combo([("Dark", "dark"), ("Light", "light"), ("Same as Windows", "system")],
                            s.get("theme"))
        self.ui_scale = _combo([("100%", 100), ("110%", 110), ("125%", 125),
                                ("150%", 150)], int(s.get("ui_scale", 100)))
        self.density = _combo([("Comfortable", "comfortable"), ("Compact", "compact")],
                              s.get("ribbon_density", "comfortable"))
        self.tool_keys = QCheckBox("Choose tools with single letters (H, V, Z, S, U…)")
        self.tool_keys.setChecked(bool(s.get("single_key_tools", True)))

        # --- Opening documents ---
        self.startup = _combo([("Show the start screen", "empty"), ("Open the last file", "last_file"),
                               ("Reopen the last session", "previous_session"),
                               ("Ask which file to open", "file_picker")], s.get("startup_behavior"))
        self.zoom = _combo([("Fit page", "fit_page"), ("Fit width", "fit_width"),
                            ("100%", "100")], str(s.get("default_zoom")), custom_suffix="%")
        self.view = _combo([("Single page", "single"), ("Continuous", "continuous"),
                            ("Two-page", "two_page")], s.get("default_view_mode"))
        self.recent = _combo([("5", 5), ("10", 10), ("20", 20)],
                             int(s.get("recent_files_count")))

        # --- Saving and recovery ---
        self.autosave = _combo([("Off", 0), ("1 min", 1), ("5 min", 5), ("10 min", 10)],
                               int(s.get("auto_save_interval")), custom_suffix=" min")
        self.recovery = _combo([("Off", 0), ("1 min", 1), ("2 min", 2), ("5 min", 5)],
                               int(s.get("recovery_interval", 1)), custom_suffix=" min")

        # --- Privacy and security ---
        self.autolock = _combo([("Off", 0), ("1 min", 1), ("5 min", 5),
                                ("10 min", 10), ("30 min", 30)], int(s.get("auto_lock_timeout")))
        self.clipboard = _combo([("Off", 0), ("30 s", 30), ("60 s", 60)],
                                int(s.get("secure_clipboard")))
        self.print_wm = QLineEdit(str(s.get("watermark_on_print")))
        self.print_wm.setPlaceholderText("Leave empty for none, e.g. PRINTED BY BMO")

        # --- This computer ---
        self.language = _combo([("English (US)", "en_US")], s.get("language"))
        self.updates = QCheckBox("Check for updates automatically")
        self.updates.setChecked(bool(s.get("check_for_updates")))
        self.merge_menu = QCheckBox("Add “Merge into PDF” to the File Explorer right-click menu")
        self.merge_menu.setChecked(bool(s.get("shell_merge_menu")))
        self.merge_menu.setEnabled(shell_merge.IS_WINDOWS)

        sections = [
            _section("Appearance", [
                ("Theme:", self.theme, "Light or dark colors. “Same as Windows” follows your Windows setting."),
                ("Text and control size:", self.ui_scale, "Make text, buttons and menus larger."),
                ("Ribbon:", self.density, "Compact uses a smaller ribbon to leave more room for the document. "
                                          "You can also switch it from View ▸ Window ▸ Compact ribbon."),
                ("", self.tool_keys, "The same letters as Acrobat's single-key accelerators: H Hand, "
                                     "V Select, Z Zoom area, S Sticky note, U Highlight, D Draw, "
                                     "K Stamp, X Text box. Turn off if you press them by accident."),
            ]),
            _section("Opening documents", [
                ("When BMO starts:", self.startup, "What BMO shows when you start it without opening a file."),
                ("Starting zoom:", self.zoom, "The zoom used the first time a document opens. "
                                              "Documents you opened before resume where you left off."),
                ("Page display:", self.view, "Show one page at a time, scroll through all pages, or show pages side by side."),
                ("Recent files to list:", self.recent, "How many files Home and Open ▸ Recent PDFs remember."),
            ]),
            _section("Saving and recovery", [
                ("Save changes automatically:", self.autosave,
                 "Writes your edits into the PDF itself at this interval. Off means nothing changes "
                 "until you choose Save."),
                ("Keep recovery copies:", self.recovery,
                 "Keeps a private backup of unsaved edits at this interval, so they can be restored "
                 "after a crash. Your PDF is not changed."),
            ]),
            _section("Privacy and security", [
                ("Lock protected files when idle:", self.autolock,
                 "After this much inactivity, password-protected documents are hidden until their "
                 "password is entered again."),
                ("Clear the clipboard:", self.clipboard,
                 "Removes text and images you copied from BMO from the clipboard after this many seconds."),
                ("Print watermark:", self.print_wm, "Text printed across every page you print. Leave empty for none."),
            ]),
            _section("This computer", [
                ("Language:", self.language, "The language of BMO's menus and messages."),
                ("", self.updates, "At most once a day, ask the BMO update server whether a newer version is available. "
                                   "Nothing about your documents is sent."),
                ("", self.merge_menu,
                 "Select PDFs, Word documents and pictures in File Explorer, then right-click to merge "
                 "them into one PDF.\nOn Windows 11 it lives under “Show more options”."),
            ]),
        ]

        # One label column across every section, so the options line up.
        captions = [label for box in sections for label in box.findChildren(QLabel)]
        width = max(label.sizeHint().width() for label in captions)
        for label in captions:
            label.setMinimumWidth(width)

        for key, control in (("theme", self.theme), ("ui_scale", self.ui_scale),
            ("check_for_updates", self.updates), ("recovery_interval", self.recovery),
            ("auto_save_interval", self.autosave), ("startup_behavior", self.startup)):
            if s.is_managed(key):
                control.setEnabled(False)
                control.setToolTip("Managed by your organization")

        lay = QVBoxLayout(self)
        if s.policy_error:
            lay.addWidget(QLabel(s.policy_error))
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        for section in sections:
            body_layout.addWidget(section)
        body_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)
        hint = QLabel("Hover over an option to see what it does.")
        hint.setObjectName("Muted")
        lay.addWidget(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(540, min(760, body.sizeHint().height() + 120))

    def apply(self) -> None:
        get_settings().update({
            "theme": self.theme.currentData(),
            "default_zoom": self.zoom.currentData(),
            "default_view_mode": self.view.currentData(),
            "ribbon_density": self.density.currentData(),
            "single_key_tools": self.tool_keys.isChecked(),
            "ui_scale": self.ui_scale.currentData(),
            "recent_files_count": self.recent.currentData(),
            "auto_save_interval": self.autosave.currentData(),
            "recovery_interval": self.recovery.currentData(),
            "auto_lock_timeout": self.autolock.currentData(),
            "secure_clipboard": self.clipboard.currentData(),
            "watermark_on_print": self.print_wm.text(),
            "startup_behavior": self.startup.currentData(),
            "language": self.language.currentData(),
            "check_for_updates": self.updates.isChecked(),
            "shell_merge_menu": self.merge_menu.isChecked(),
        })
        # Explorer reads this from the registry, so the preference has to be
        # pushed there immediately rather than waiting for the next start.
        shell_merge.sync_registration(self.merge_menu.isChecked())
