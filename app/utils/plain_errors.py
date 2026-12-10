"""Plain words for errors, without Qt, so tools and workers can use them too.

See app/ui/messages.py for how messages are shown. Library and system text
(``code=2: cannot open document``, ``[Errno 13] Permission denied: 'C:\…'``)
is turned into a reason a person can act on and logged to ``errors.log``;
BMO's own sentences pass through unchanged.
"""
from __future__ import annotations

import re
from datetime import datetime

#: (pattern in the error's type and text, what to tell the person). First match wins.
REASONS: tuple[tuple[str, str], ...] = (
    (r"password|encrypted|needs_pass|not authori[sz]ed to (open|decrypt)",
     "The PDF is protected with a password. Open it with its password, then try again."),
    (r"no scheme supplied|invalid url|invalid schema|missingschema",
     "That isn't a complete web address. It should start with https://"),
    (r"filedataerror|cannot open document|format error|no objects found|not a pdf|is no pdf|"
     r"broken|damaged|corrupt|eof marker|startxref|\bxref\b|syntax error|cannot recogni[sz]e|"
     r"bad ?zip|package not found|pdfreaderror|invalid pdf|trailer|zlib|inflate",
     "The file is damaged, or it isn't the kind of file its name says."),
    (r"filenotfounderror|no such file|cannot find the (file|path)|\[errno 2\]|\[winerror [23]\]",
     "The file can't be found. It may have been moved, renamed or deleted."),
    (r"failed to open|cannot identify image|unidentifiedimage",
     "BMO couldn't open the file. It may be damaged, or not the kind of file its name says."),
    (r"permissionerror|permission denied|access is denied|\[errno 13\]|\[winerror 5\]|"
     r"\[winerror 32\]|used by another process|read-only file system|\[errno 30\]",
     "BMO isn't allowed to use this file. Close it in any other program that has it open, "
     "and check that it isn't read-only or in a protected folder."),
    (r"no space left|disk (is )?full|not enough space|\[errno 28\]|\[winerror 112\]",
     "The disk is full. Free up some space, or save somewhere else."),
    (r"winerror 206|file ?name too long|\[errno 36\]",
     "The file's name or folder path is too long. Save it in a folder with a shorter path."),
    (r"memoryerror|out of memory|malloc|cannot allocate",
     "There isn't enough free memory. Close other documents or programs, then try again."),
    (r"\b40[13]\b.*(http|url)|(http|url).*\b40[13]\b|unauthori[sz]ed|forbidden",
     "That web address needs a sign-in that BMO doesn't have."),
    (r"\b404\b|not found for url",
     "Nothing was found at that web address. Check that it is typed correctly."),
    (r"connectionerror|connectionpool|max retries|name ?resolution|getaddrinfo|timed out|"
     r"timeout|ssl|certificate verify|network is unreachable|temporary failure|connection (refused|reset|aborted)",
     "BMO couldn't reach that web address. Check your internet connection and the address."),
    (r"unicode(en|de)codeerror|codec can't",
     "The file contains text in an encoding BMO can't read."),
)

FALLBACK = "Something unexpected went wrong. Please try again."

_TECHNICAL = re.compile(
    r"code=-?\d|\[errno|\[winerror|\bfz_|0x[0-9a-f]{3,}|traceback|"
    r"\b\w+(error|exception|warning)\b|\bnonetype\b|has no attribute|not subscriptable|"
    r"invalid literal for|unsupported operand|index out of range|unexpected keyword|"
    r"positional argument|line \d+ column \d+|connectionpool|max retries|"
    r"\bxref\b|cannot open|failed to open|no objects found|format error|eof marker|startxref|"
    r"no scheme supplied|invalid url|[a-z]:\\|/usr/|/home/|\.py\b",
    re.IGNORECASE)


def _text(error) -> tuple[str, str]:
    """(type name, message) for an exception or a message string."""
    if error is None:
        return "", ""
    if isinstance(error, BaseException):
        return type(error).__name__, str(error).strip()
    text = str(error).strip()
    # Job results arrive as "SomeError: message" strings.
    match = re.match(r"^([A-Za-z_][\w.]*(Error|Exception)):\s*(.*)$", text, re.DOTALL)
    if match:
        return match.group(1).rsplit(".", 1)[-1], match.group(3).strip()
    return "", text


def is_technical(error) -> bool:
    """True for text written by a library or the system rather than for people.

    The text decides, not the exception's type: BMO raises OSError or
    RuntimeError with sentences too, while library and system messages start
    in lower case or with a bracket, or name codes, error types and paths."""
    kind, text = _text(error)
    if not text:
        return bool(kind)
    if text[0].islower() or text[0] in "[(<{'\"\\/":
        return True               # BMO's own messages are sentences
    if re.search(r":\s+[a-z]", text) and not text.rstrip().endswith((".", "?", "!")):
        return True               # "Couldn't read: cannot identify image file"
    return bool(_TECHNICAL.search(text))


def explain(error) -> tuple[str, str]:
    """(what to tell the person, technical text to log or "")."""
    kind, text = _text(error)
    if not kind and not text:
        return "", ""
    if not is_technical(error):
        sentence = text[0].upper() + text[1:]
        return (sentence if sentence[-1] in ".!?\u201d)" else sentence + "."), ""
    detail = f"{kind}: {text}" if kind else text
    # "BMO couldn't read this picture: cannot identify image file" keeps its
    # plain first part.
    head, colon, _tail = text.partition(": ")
    lead = (head.rstrip(".") + "." if colon and head[:1].isupper() and len(head) < 90
            and not _TECHNICAL.search(head) else "")
    haystack = f"{kind} {text}".lower()
    for pattern, reason in REASONS:
        if re.search(pattern, haystack):
            return (f"{lead} {reason}" if lead else reason), detail
    return (lead or FALLBACK), detail


def log(title: str, detail: str) -> None:
    try:
        from app.utils.paths import logs_dir
        path = logs_dir() / "errors.log"
        stamp = datetime.now().isoformat(timespec="seconds")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp}  {title}: {detail}\n")
    except Exception:
        pass                      # a log that can't be written must not hide the message


def plain(error, title: str = "BMO") -> str:
    """The reason to show for *error*; technical text goes to the log."""
    reason, detail = explain(error)
    if detail:
        log(title, detail)
    return reason


def log_path() -> str:
    try:
        from app.utils.paths import logs_dir
        return str(logs_dir() / "errors.log")
    except Exception:
        return "BMO's errors.log"
