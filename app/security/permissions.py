"""Honor the permission flags of owner-password-protected PDFs.

A PDF can open without a password yet forbid printing, copying or changes;
only its owner (permissions) password lifts those limits. BMO used to open
such files fully editable and let *Remove password protection* save an
unrestricted copy without that password. :class:`DocumentState` now records
the rights it was opened with; this module maps commands and tools to the
permission each one needs, so the window can disable what is not allowed.
"""
from __future__ import annotations

import fitz

PRINT = fitz.PDF_PERM_PRINT
COPY = fitz.PDF_PERM_COPY
MODIFY = fitz.PDF_PERM_MODIFY
ANNOTATE = fitz.PDF_PERM_ANNOTATE
FORM = fitz.PDF_PERM_FORM
ASSEMBLE = fitz.PDF_PERM_ASSEMBLE
# Any one of these lets the document change in some way.
ANY_EDIT = MODIFY | ANNOTATE | FORM | ASSEMBLE
ALL = (PRINT | fitz.PDF_PERM_PRINT_HQ | COPY | MODIFY | ANNOTATE | FORM
       | fitz.PDF_PERM_ACCESSIBILITY | ASSEMBLE)

LOCKED_MESSAGE = ("This document's security settings don't allow that. Use "
                  "Protect ▸ Unlock restrictions… with its permissions (owner) password.")

_BY_PERMISSION = {
    PRINT: ("Print",),
    COPY: ("Copy text", "Copy area", "Export to Word", "Export tables",
           "Embedded images…", "Images…", "Text…", "Markdown…", "Extract", "Split",
           "Create image PDF/A-2b copy…"),
    ANNOTATE: ("Highlight", "Underline", "Strikethrough", "Sticky note", "Stamp", "Draw",
               "Eraser", "Rectangle", "Ellipse", "Line", "Arrow", "Distance", "Area",
               "Add text box", "Type on form", "Import comments (XFDF)…",
               "Insert text", "Replace text", "Squiggly underline", "Area highlight",
               "Callout", "Attach file", "Cloud", "Polygon", "Polyline"),
    FORM: ("Fill form", "Fill from my profile", "Reset form", "Import data",
           "Sign with certificate"),
    MODIFY: ("Edit text", "Add text", "Edit image", "Add image", "Add link", "Mark redactions",
             "Apply redactions", "Search & redact", "Find sensitive", "Watermark",
             "Header & footer", "Bates numbering", "Crop", "Text field", "Checkbox",
             "Dropdown", "Radio group", "Signature field", "Detect fields",
             "Field rules", "Tab order", "Flatten form fields", "Flatten comments",
             "Recognize text (OCR)", "Correct OCR text", "Clean scans",
             "Reduce file size", "Sanitize document", "Tags & reading order",
             "Place signature", "Add initials"),
    ASSEMBLE: ("Delete pages…", "Insert pages from PDF…", "Insert blank page", "Reverse order",
               "Replace pages…", "Organize pages",
               "90° clockwise", "90° counter-clockwise", "180°", "Booklet"),
}

#: Ribbon command label -> permission bit it needs. Renaming a ribbon command
#: means renaming it here too; ``test_window_disables_forbidden_commands_until_unlocked``
#: fails if a label here no longer names a command.
COMMAND_PERMISSIONS = {label: bit for bit, labels in _BY_PERMISSION.items()
                       for label in labels}

#: Canvas tool id (``Tool.*`` values) -> permission bit it needs.
TOOL_PERMISSIONS = {
    **{tool: ANNOTATE for tool in ("highlight", "underline", "strike", "note", "pen",
                                    "rect", "ellipse", "line", "arrow", "textbox",
                                    "stamp", "eraser", "measure", "measure_area",
                                    "squiggly", "area_highlight", "insert_text",
                                    "replace_text", "callout", "cloud", "polygon",
                                    "polyline", "attach_file")},
    **{tool: MODIFY for tool in ("edit_text", "add_text", "edit_image", "link", "sign", "redact",
                                  "crop", "formfield")},
    "snapshot": COPY,
}


def is_complete(permissions: int) -> bool:
    """True when *permissions* grants every right (as owner access does)."""
    return permissions & ALL == ALL
