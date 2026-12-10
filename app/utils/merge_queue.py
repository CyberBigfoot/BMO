"""Coalesce several Explorer "Merge into PDF" launches into one dialog.

The shell verb is registered with ``MultiSelectModel=Player``, which asks
Windows to hand *all* selected files to a single process. That is a request,
not a promise: a selection long enough to blow the command-line limit, a
third-party shell replacement, or a fallback to the ``Document`` model all
start one BMO per file instead. Twenty merge dialogs each holding one file
would be worse than no feature at all.

So every ``--merge`` launch drops its paths into a shared queue directory and
races to create a lock file. Exactly one process wins and owns the merge; the
losers return immediately — **before Qt is imported**, which is what keeps a
hundred-file selection cheap. The winner starts its UI and then calls
:meth:`MergeClaim.collect`, which waits out the remainder of the coalescing
window and drains everything the other processes left behind.

The window is measured from the moment of the claim, so the Qt import the owner
does anyway runs *inside* it. In the normal single-process case the wait is
already over by the time ``collect`` is called and costs nothing.

Stdlib only, deliberately: this module runs before the app exists.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Sequence

# How long the owner keeps accepting stragglers, measured from its claim.
CLAIM_WINDOW = 1.5
# A lock older than this belonged to a process that died; take it over.
STALE_LOCK_SECONDS = 90.0
# A drop file older than this is debris from an abandoned run, not part of
# this merge — reading it would silently smuggle in unrelated files.
STALE_DROP_SECONDS = 120.0

_LOCK_NAME = "owner.lock"


def queue_dir() -> Path:
    """The shared rendezvous directory (created on demand).

    Deliberately under ``%LocalAppData%`` rather than ``%AppData%`` — this is
    machine-local scratch and must never roam or sync.
    """
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".cache"
    path = root / "BMO" / "merge-queue"
    path.mkdir(parents=True, exist_ok=True)
    return path


class MergeClaim:
    """Ownership of one merge. Only the process that won the race gets one."""

    def __init__(self, folder: Path, lock: Path, claimed_at: float) -> None:
        self._folder = folder
        self._lock = lock
        self._claimed_at = claimed_at
        self._released = False

    @property
    def claimed_at(self) -> float:
        return self._claimed_at

    def collect(self, window: float = CLAIM_WINDOW) -> list[str]:
        """Wait out the coalescing window, then drain the queue.

        Returns every path dropped by every process, in submission order and
        de-duplicated. Releases the claim afterwards, so a *later* right-click
        starts a fresh merge rather than joining this one.
        """
        remaining = (self._claimed_at + window) - time.monotonic()
        if remaining > 0:
            time.sleep(min(remaining, window))
        try:
            return self._drain()
        finally:
            self.release()

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        try:
            self._lock.unlink()
        except OSError:
            pass

    # ------------------------------------------------------------- internals
    def _drain(self) -> list[str]:
        paths: list[str] = []
        seen: set[str] = set()
        cutoff = time.time() - STALE_DROP_SECONDS
        # Drop files are named by timestamp, so sorting replays them in the
        # order the shell fired them.
        for drop in sorted(self._folder.glob("*.json")):
            try:
                fresh = drop.stat().st_mtime >= cutoff
                if fresh:
                    payload = json.loads(drop.read_text(encoding="utf-8"))
                    for value in payload.get("paths", []):
                        key = str(value).casefold()
                        if value and key not in seen:
                            seen.add(key)
                            paths.append(str(value))
            except (OSError, ValueError):
                pass    # unreadable debris must not stop the merge
            finally:
                try:
                    drop.unlink()
                except OSError:
                    pass
        return paths

    def __enter__(self) -> MergeClaim:
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()


def submit(paths: Sequence[str]) -> MergeClaim | None:
    """Queue *paths* and try to become the owner of this merge.

    Returns a :class:`MergeClaim` when this process should show the UI, or
    ``None`` when another process already owns the merge and will pick these
    paths up — in which case the caller should exit quietly.
    """
    folder = queue_dir()
    _drop(folder, paths)
    return _claim(folder)


# ------------------------------------------------------------------ internals
def _drop(folder: Path, paths: Sequence[str]) -> None:
    """Record *paths* for whichever process ends up owning the merge.

    Written to a temporary name and renamed into place so the owner can never
    read a half-written file.
    """
    name = f"{time.time_ns():020d}-{os.getpid()}"
    payload = json.dumps({"paths": [str(p) for p in paths], "pid": os.getpid()})
    part = folder / f"{name}.part"
    try:
        part.write_text(payload, encoding="utf-8")
        os.replace(part, folder / f"{name}.json")
    except OSError:
        try:
            part.unlink()
        except OSError:
            pass


def _claim(folder: Path) -> MergeClaim | None:
    lock = folder / _LOCK_NAME
    for attempt in (1, 2):
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if attempt == 1 and _is_stale(lock):
                try:
                    lock.unlink()
                except OSError:
                    return None
                continue
            return None
        except OSError:
            # Can't even create the lock (read-only profile, exotic policy).
            # Better one dialog per file than no feature: claim unconditionally.
            return MergeClaim(folder, lock, time.monotonic())
        else:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(str(os.getpid()))
            return MergeClaim(folder, lock, time.monotonic())
    return None


def _is_stale(lock: Path) -> bool:
    try:
        return (time.time() - lock.stat().st_mtime) > STALE_LOCK_SECONDS
    except OSError:
        return False
