"""Per-document audit / access log.

Records open / edit / annotate / print events as JSON lines under
``%AppData%\\BMO\\logs``.
"""
from __future__ import annotations

import json
import re
import socket
import getpass
from datetime import datetime
from pathlib import Path

from app.utils.paths import logs_dir


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name) or "document"


class AuditLog:
    def __init__(self, document_name: str) -> None:
        self.document_name = document_name
        self.path = logs_dir() / f"{_slug(document_name)}.log.jsonl"
        try:
            self.user = getpass.getuser()
        except Exception:
            self.user = "unknown"
        try:
            self.host = socket.gethostname()
        except Exception:
            self.host = "unknown"

    def log(self, event: str, **details) -> None:
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": event,
            "user": self.user,
            "host": self.host,
            "document": self.document_name,
        }
        entry.update(details)
        try:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except OSError:
            pass
        return out
