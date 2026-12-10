"""Add Watermark dialog — text or image, with opacity/rotation/position."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

from app.tools._util import FONT_MAP
from app.ui.widgets import ColorButton


class WatermarkDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add watermark")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Watermark made of:"))
        self.text_radio = QRadioButton("Words")
        self.text_radio.setChecked(True)
        self.image_radio = QRadioButton("A picture")
        self.text_radio.toggled.connect(self._update_mode)
        mode_row.addWidget(self.text_radio)
        mode_row.addWidget(self.image_radio)
        mode_row.addStretch(1)
        lay.addLayout(mode_row)

        form = QFormLayout()
        self.form = form
        self.text = QLineEdit("CONFIDENTIAL")
        form.addRow("Text:", self.text)

        self.image_path = QLineEdit()
        self.image_path.setReadOnly(True)
        self.browse = QPushButton("Browse…")
        self.browse.clicked.connect(self._browse)
        img_row = QHBoxLayout()
        img_row.addWidget(self.image_path, 1)
        img_row.addWidget(self.browse)
        form.addRow("Picture:", self._wrap(img_row))

        self.font = QComboBox()
        self.font.addItems(FONT_MAP.keys())
        form.addRow("Font:", self.font)

        self.size = QSpinBox()
        self.size.setRange(8, 300)
        self.size.setValue(54)
        self.size.setSuffix(" pt")
        form.addRow("Font size:", self.size)

        self.color = ColorButton("#8891A8")
        form.addRow("Color:", self.color)

        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(5, 100)
        self.opacity.setValue(25)
        self._op_label = QLabel("25%")
        self.opacity.valueChanged.connect(lambda v: self._op_label.setText(f"{v}%"))
        op_row = QHBoxLayout()
        op_row.addWidget(self.opacity, 1)
        op_row.addWidget(self._op_label)
        form.addRow("Opacity:", self._wrap(op_row))

        self.rotation = QSpinBox()
        self.rotation.setRange(-180, 180)
        self.rotation.setValue(45)
        self.rotation.setSuffix("°")
        self.rotation.setToolTip("45° runs corner to corner; 0° is level.")
        form.addRow("Angle:", self.rotation)

        self.position = QComboBox()
        for label, code in (("Middle of the page", "center"),
                            ("Repeated across the page", "tile"),
                            ("Bottom-right corner", "corner")):
            self.position.addItem(label, code)
        form.addRow("Where:", self.position)

        self.scale = QSpinBox()
        self.scale.setRange(5, 100)
        self.scale.setSingleStep(5)
        self.scale.setValue(50)
        self.scale.setSuffix(" % of the page width")
        form.addRow("Picture size:", self.scale)

        lay.addLayout(form)

        from PyQt6.QtWidgets import QCheckBox
        self.invisible = QCheckBox("Hidden: store the words in the file's information, not on the pages")
        self.invisible.toggled.connect(self._update_mode)
        lay.addWidget(self.invisible)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update_mode()

    def _wrap(self, inner) -> QLabel:
        from PyQt6.QtWidgets import QWidget
        w = QWidget()
        w.setLayout(inner)
        return w

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose watermark image", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.gif)")
        if path:
            self.image_path.setText(path)

    def _update_mode(self) -> None:
        is_text = self.text_radio.isChecked()
        visible = not (is_text and self.invisible.isChecked())
        # Show only the settings that apply, rather than a wall of greyed-out rows.
        rows = {self.text: is_text, self.image_path.parentWidget(): not is_text,
                self.font: is_text and visible, self.size: is_text and visible,
                self.color: is_text and visible, self.rotation: is_text and visible,
                self.opacity.parentWidget(): visible, self.position: visible,
                self.scale: not is_text}
        for field, shown in rows.items():
            self.form.setRowVisible(field, shown)
        self.invisible.setVisible(is_text)
        self.adjustSize()

    def values(self) -> dict:
        return {
            "is_text": self.text_radio.isChecked(),
            "text": self.text.text(),
            "image_path": self.image_path.text(),
            "font": self.font.currentText(),
            "fontsize": self.size.value(),
            "color": self.color.color(),
            "opacity": self.opacity.value() / 100.0,
            "rotation": self.rotation.value(),
            "position": self.position.currentData(),
            "scale": self.scale.value() / 100.0,
            "invisible": self.invisible.isChecked(),
        }
