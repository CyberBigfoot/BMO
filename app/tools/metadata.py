"""Document metadata — read and edit the standard PDF info dictionary.

PyMuPDF exposes the PDF *info* dictionary as ``doc.metadata`` (a plain dict).
We only let the user edit the standard authoring fields; everything else
(``producer``, dates, ``format``, ``encryption``) is reported read-only and
left untouched so a save never rewrites information BMO didn't mean to.
"""
from __future__ import annotations

from app.state.document_state import DocumentState

# Standard PDF info fields the user may edit, in display order.
EDITABLE_FIELDS = ("title", "author", "subject", "keywords", "creator")


def get_metadata(state: DocumentState) -> dict[str, str]:
    """Return a copy of the document's info dictionary."""
    return dict(state.doc.metadata or {})


def set_metadata(state: DocumentState, values: dict[str, str]) -> bool:
    """Apply edited metadata fields; undoable. Returns ``True`` if anything
    actually changed (a no-op edit leaves the undo stack and dirty flag alone).
    """
    meta = dict(state.doc.metadata or {})
    if not any(
        key in values and values[key] != meta.get(key, "") for key in EDITABLE_FIELDS
    ):
        return False
    state.begin_edit()
    for key in EDITABLE_FIELDS:
        if key in values:
            meta[key] = values[key]
    state.doc.set_metadata(meta)
    state.mark_modified()
    return True
