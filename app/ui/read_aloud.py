"""Read Aloud — text-to-speech for the open document via Qt's speech engine
(Windows voices; no extra dependencies).

Reads from the current page onward, following along in the viewer. Rate and
voice are persisted in settings.
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from app.state.settings import get_settings


def is_available() -> bool:
    try:
        from PyQt6.QtTextToSpeech import QTextToSpeech  # noqa: F401
        return True
    except ImportError:
        return False


class ReadAloud(QObject):
    """Drives QTextToSpeech page by page. One instance per main window."""

    speaking_changed = pyqtSignal(bool)

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window
        self._tts = None
        self._active = False
        self._page = -1
        self._was_speaking = False

    # ------------------------------------------------------------- engine
    def _engine(self):
        if self._tts is None:
            from PyQt6.QtTextToSpeech import QTextToSpeech
            self._tts = QTextToSpeech(self)
            self._tts.stateChanged.connect(self._on_state)
            s = get_settings()
            try:
                self._tts.setRate(float(s.get("tts_rate", 0.0)))
            except (TypeError, ValueError):
                pass
            wanted = str(s.get("tts_voice", "") or "")
            if wanted:
                for v in self._tts.availableVoices():
                    if v.name() == wanted:
                        self._tts.setVoice(v)
                        break
        return self._tts

    @property
    def speaking(self) -> bool:
        return self._active

    # ------------------------------------------------------------ control
    def toggle(self) -> None:
        if self._active:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        st = self._window.current_state()
        if not st or not st.is_open:
            return
        self._active = True
        self._page = st.current_page - 1
        self.speaking_changed.emit(True)
        self._next_page()

    def stop(self) -> None:
        self._active = False
        self._was_speaking = False
        if self._tts is not None:
            self._tts.stop()
        self.speaking_changed.emit(False)

    def _next_page(self) -> None:
        st = self._window.current_state()
        if not self._active or not st or not st.is_open:
            self.stop()
            return
        page = self._page + 1
        while page < st.page_count:
            text = st.doc[page].get_text("text").strip()
            if text:
                self._page = page
                self._window.go_to_page(page)
                self._was_speaking = False
                self._engine().say(text)
                return
            page += 1
        self.stop()   # reached the end

    def _on_state(self, state) -> None:
        from PyQt6.QtTextToSpeech import QTextToSpeech
        if state == QTextToSpeech.State.Speaking:
            self._was_speaking = True
        elif state == QTextToSpeech.State.Ready and self._active and self._was_speaking:
            self._next_page()
        elif state == QTextToSpeech.State.Error:
            self.stop()

    # ----------------------------------------------------------- settings
    def voices(self) -> list[str]:
        try:
            return [v.name() for v in self._engine().availableVoices()]
        except Exception:
            return []

    def set_voice(self, name: str) -> None:
        get_settings().set("tts_voice", name)
        try:
            for v in self._engine().availableVoices():
                if v.name() == name:
                    self._engine().setVoice(v)
                    break
        except Exception:
            pass

    def set_rate(self, rate: float) -> None:
        get_settings().set("tts_rate", rate)
        try:
            self._engine().setRate(rate)
        except Exception:
            pass

    def current_rate(self) -> float:
        try:
            return float(get_settings().get("tts_rate", 0.0))
        except (TypeError, ValueError):
            return 0.0
