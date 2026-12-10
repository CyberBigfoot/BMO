"""Error messages in plain words.

A message says what didn't happen ("Couldn't save.") and why, in words a
person can act on ("The disk is full. Free up some space, or save somewhere
else."). Text from libraries and the operating system, such as
``code=2: cannot open document`` or ``[Errno 13] Permission denied: 'C:\\…'``,
never reaches the message. It is written to ``errors.log`` in BMO's log
folder for support instead, as Acrobat keeps its messages free of internals.

BMO's own messages (the ``ValueError`` texts its tools raise, such as "A
document must keep at least one page.") are already written for people and
are shown as they are.
"""
from __future__ import annotations

from PyQt6.QtWidgets import QMessageBox

from app.utils.plain_errors import FALLBACK, REASONS, explain, is_technical, log, log_path, plain  # noqa: F401


def compose(title: str, lead: str, error=None) -> str:
    """The text people read: *lead* (what didn't happen), then why."""
    reason, detail = explain(error)
    if detail:
        log(title, detail)
    lead = (lead or "").strip()
    if lead and lead[-1] not in ".!?":
        lead = lead.rstrip(":") + "."
    if not lead and detail:
        lead = f"\u201c{title}\u201d couldn't be finished."
    if reason == FALLBACK:
        # Nothing plainer to say, so say where the details went.
        reason += f" If it keeps happening, the details are in {log_path()}."
    if lead and reason:
        return f"{lead}\n\n{reason}"
    return lead or reason or f"\u201c{title}\u201d couldn't be finished."



def report(parent, title: str, lead: str, error=None, level: str = "warning"):
    """Show an error in plain words. *level* is warning, critical or information."""
    show = getattr(QMessageBox, level if level in ("warning", "critical", "information") else "warning")
    return show(parent, title, compose(title, lead, error))
