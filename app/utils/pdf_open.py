"""Hand PDF file-manager opens to an editor in the same user's desktop session."""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject, QTimer, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from app.utils.paths import appdata_dir

_MAX_REQUEST = 256 * 1024


def _address_file() -> Path:
    if os.name == "nt":
        import ctypes
        session_id = ctypes.c_uint()
        ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session_id))
        session = f"{session_id.value}-{bool(ctypes.windll.shell32.IsUserAnAdmin())}"
        folder = Path(os.environ["LOCALAPPDATA"]) / "BMO" if os.environ.get("LOCALAPPDATA") else appdata_dir()
    else:
        session = "|".join(os.environ.get(key, "") for key in ("XDG_SESSION_ID", "WAYLAND_DISPLAY", "DISPLAY"))
        folder = Path(os.environ["XDG_RUNTIME_DIR"]) / "BMO" if os.environ.get("XDG_RUNTIME_DIR") else appdata_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    suffix = hashlib.sha256(session.encode()).hexdigest()[:16]
    return folder / f"pdf-open-{suffix}.peer"


def _socket_name(record: Path, token: uuid.UUID) -> str:
    name = f"bmo-pdf-{token.hex}"
    if os.name != "nt":
        # Separate Flatpak launches can have private /tmp directories. Put
        # the socket beside its discovery file when the Unix path limit permits.
        path = record.parent / name
        if len(os.fsencode(path)) < 104:
            return str(path)
    return name


def _read_address(record: Path) -> str:
    # The file holds only an unguessable endpoint name, never document paths.
    try:
        token = uuid.UUID(hex=record.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return ""
    return _socket_name(record, token)


class PdfOpenServer(QObject):
    open_requested = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self.lock = None
        self.pending = deque()
        self.opening = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._dispatch)

    @classmethod
    def for_launch(cls, app, paths):
        """Claim new opens, or return None when another editor accepted these."""
        server = cls(app)
        if not server.listen() and paths and cls.forward(paths):
            return None
        return server

    @staticmethod
    def forward(paths: list[str]) -> bool:
        try:
            record = _address_file()
            name = _read_address(record)
            # Simultaneous cold launches can see the owner's lock just before
            # it publishes its endpoint. Wait only while that lock exists.
            deadline = time.monotonic() + 0.25
            while not name and Path(str(record) + ".lock").exists() and time.monotonic() < deadline:
                time.sleep(0.01)
                name = _read_address(record)
        except OSError:
            return False
        if not name:
            return False
        message = json.dumps(paths, ensure_ascii=True).encode("ascii") + b"\n"
        if len(message) > _MAX_REQUEST:
            return False
        client = QLocalSocket()
        client.connectToServer(name)
        if not client.waitForConnected(350):
            return False
        # Establish that the editor can accept work before sending any paths.
        # A busy or stale endpoint can safely fall back to opening a new window.
        if not client.bytesAvailable() and not client.waitForReadyRead(2500):
            return False
        if bytes(client.read(1)) != b"+":
            return False
        if os.name == "nt":
            # Explorer gives the launcher foreground rights. Pass them to the
            # editor before it activates its window on the user's behalf.
            import ctypes
            found, pid, _, _ = QLockFile(str(record) + ".lock").getLockInfo()
            if found and pid > 0:
                ctypes.windll.user32.AllowSetForegroundWindow(pid)
        if client.write(message) != len(message):
            return False
        while client.bytesToWrite():
            if not client.waitForBytesWritten(1000):
                return False
        # The server acknowledges once the request is queued. The completed
        # write transferred ownership even if the acknowledgement arrives late.
        if not client.bytesAvailable():
            client.waitForReadyRead(1000)
        return True

    def listen(self) -> bool:
        try:
            self.record = _address_file()
            lock = QLockFile(str(self.record) + ".lock")
            lock.setStaleLockTime(0)
            if not lock.tryLock(0):
                return False
            self.lock = lock
            old_name = _read_address(self.record)
            if old_name:
                QLocalServer.removeServer(old_name)
            token = uuid.uuid4()
            if not self.server.listen(_socket_name(self.record, token)):
                self.close()
                return False
            staged = self.record.with_suffix(".new")
            staged.write_text(token.hex, encoding="ascii")
            staged.replace(self.record)
        except OSError:
            self.close()
            return False
        return True

    def close(self) -> None:
        if self.lock is not None:
            self.server.close()
            try:
                self.record.unlink(missing_ok=True)
            except OSError:
                pass
            self.lock.unlock()
            self.lock = None

    def _accept(self) -> None:
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            client.setReadBufferSize(_MAX_REQUEST + 1)
            timeout = QTimer(client)
            timeout.setSingleShot(True)
            timeout.timeout.connect(client.abort)
            timeout.start(5000)
            client.disconnected.connect(client.deleteLater)
            client.readyRead.connect(lambda c=client: self._receive(c))
            client.write(b"+")
            client.flush()
            if client.bytesAvailable():
                self._receive(client)

    def _receive(self, client) -> None:
        if client.bytesAvailable() > _MAX_REQUEST:
            client.abort()
            return
        if not client.canReadLine():
            return
        try:
            paths = json.loads(bytes(client.readLine()))
            if not isinstance(paths, list) or not paths or not all(
                isinstance(p, str) and "\x00" not in p and Path(p).is_absolute()
                and Path(p).suffix.lower() == ".pdf" for p in paths
            ):
                raise ValueError("Expected absolute PDF paths")
        except (ValueError, RecursionError):
            client.abort()
            return
        self.pending.extend(paths)
        client.write(b"+")
        client.disconnectFromServer()
        if not self.opening and not self.timer.isActive():
            self.timer.start(0)

    def _dispatch(self) -> None:
        if QApplication.activeModalWidget():
            self.timer.start(150)
            return
        self.opening = True
        try:
            self.open_requested.emit(self.pending.popleft())
        finally:
            self.opening = False
            if self.pending:
                self.timer.start(0)
