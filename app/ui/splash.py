"""Animated BMO startup splash.

Shows BMO's document monogram with the tagline, then fades into the main window within
~1.5 seconds. Plays an optional startup chime if ``assets/sounds/startup.wav``
exists and sound is available.
"""
from __future__ import annotations

from PyQt6.QtCore import QPropertyAnimation, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QWidget

from app.ui import theme as theme_mod
from app.utils.paths import asset_path


class BmoSplash(QWidget):
    def __init__(self, theme_name: str = "dark") -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.SplashScreen)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._c = theme_mod.palette(theme_name)
        self.resize(460, 300)
        self._logo = QPixmap()
        logo_file = asset_path("bmo-pdf-logo.png")
        if logo_file.exists():
            self._logo = QPixmap(str(logo_file))
        self._center_on_screen()

    def _center_on_screen(self) -> None:
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen:
            self.move(screen.center().x() - self.width() // 2,
                      screen.center().y() - self.height() // 2)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(8, 8, self.width() - 16, self.height() - 16)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)
        p.fillPath(path, QColor(self._c["surface"]))
        p.setPen(QColor(self._c["accent"]))
        p.drawPath(path)

        if not self._logo.isNull():
            scaled = self._logo.scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int((self.width() - scaled.width()) / 2), 44, scaled)
        else:
            from app.ui.icons import pixmap
            p.drawPixmap(155, 44, pixmap("logo", 150, "accent"))

        p.setPen(QColor(self._c["text"]))
        p.setFont(QFont("Inter", 20, QFont.Weight.Bold))
        p.drawText(QRectF(0, 200, self.width(), 30), Qt.AlignmentFlag.AlignCenter, "BMO")
        p.setPen(QColor(self._c["muted"]))
        p.setFont(QFont("Inter", 9))
        p.drawText(QRectF(0, 234, self.width(), 24), Qt.AlignmentFlag.AlignCenter,
                   "Your Digital Document Companion")
        p.end()

    def show_then(self, callback, delay_ms: int = 1500) -> None:
        """Display, play chime, then fade out and invoke *callback*."""
        self.setWindowOpacity(0.0)
        self.show()
        fade_in = QPropertyAnimation(self, b"windowOpacity", self)
        fade_in.setDuration(280)
        fade_in.setStartValue(0.0)
        fade_in.setEndValue(1.0)
        fade_in.start()
        self._fade_in = fade_in
        self._play_chime()
        QTimer.singleShot(delay_ms, lambda: self._fade_out(callback))

    def _fade_out(self, callback) -> None:
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(320)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)

        def done() -> None:
            self.close()
            callback()

        anim.finished.connect(done)
        anim.start()
        self._fade_out_anim = anim

    def _play_chime(self) -> None:
        chime = asset_path("sounds", "startup.wav")
        if not chime.exists():
            return
        try:
            from PyQt6.QtMultimedia import QSoundEffect
            from PyQt6.QtCore import QUrl
            self._sfx = QSoundEffect()
            self._sfx.setSource(QUrl.fromLocalFile(str(chime)))
            self._sfx.setVolume(0.4)
            self._sfx.play()
        except Exception:
            pass  # QtMultimedia is optional
