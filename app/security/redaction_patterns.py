"""Preset patterns for finding sensitive data before redacting it.

Pure logic, no Qt — the UI in :mod:`app.ui.dialogs.redact_scan_dialog` presents
these findings for approval before anything is marked.

Two design rules drive this module:

**Validate, don't just match.** A bare 16-digit regex flags invoice numbers,
order references and part numbers, and a reviewer faced with hundreds of false
positives stops reading them. Card numbers are Luhn-checked and IBANs mod-97
checked, so what reaches the review table is worth reviewing.

**Never silently drop a match.** ``page.search_for`` can't locate text that is
line-wrapped or split across spans, so some matches have no rectangle. Those are
reported as warnings rather than discarded: a match the user never sees is
content they will believe was redacted when it wasn't.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

import fitz

from app.tools import text_match
from app.tools.text_match import Match


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    description: str
    pattern: re.Pattern[str]
    validator: Callable[[str], bool] | None = None
    enabled_by_default: bool = True


# --------------------------------------------------------------- validators
def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def luhn_valid(value: str) -> bool:
    """Standard Luhn checksum used by payment cards."""
    digits = _digits(value)
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def iban_valid(value: str) -> bool:
    """ISO 13616 mod-97 check."""
    compact = "".join(value.split()).upper()
    if not 15 <= len(compact) <= 34 or not compact[:2].isalpha():
        return False
    rearranged = compact[4:] + compact[:4]
    converted = ""
    for char in rearranged:
        if char.isdigit():
            converted += char
        elif char.isalpha():
            converted += str(ord(char) - 55)
        else:
            return False
    try:
        return int(converted) % 97 == 1
    except ValueError:
        return False


def ssn_valid(value: str) -> bool:
    """Reject the ranges the SSA never issues, which are usually placeholders."""
    digits = _digits(value)
    if len(digits) != 9:
        return False
    area, group, serial = digits[:3], digits[3:5], digits[5:]
    if area in ("000", "666") or area.startswith("9"):
        return False
    return group != "00" and serial != "0000"


# ------------------------------------------------------------------ presets
PRESETS: dict[str, Preset] = {
    "ssn": Preset(
        "ssn", "US Social Security numbers",
        "123-45-6789 and 123456789",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b|\b(?<!\d)\d{9}(?!\d)\b"),
        ssn_valid),
    "credit_card": Preset(
        "credit_card", "Payment card numbers",
        "13–19 digits passing a Luhn check",
        re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
        luhn_valid),
    "email": Preset(
        "email", "Email addresses",
        "name@example.com",
        re.compile(r"\b[\w.%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    "phone_us": Preset(
        "phone_us", "US phone numbers",
        "(555) 123-4567, 555-123-4567",
        re.compile(r"(?:\+1[ -]?)?(?:\(\d{3}\)[ -]?|\b\d{3}[ -])\d{3}[ -]\d{4}\b")),
    "phone_intl": Preset(
        "phone_intl", "International phone numbers",
        "+44 20 7123 4567",
        re.compile(r"\+\d{1,3}[ -]?(?:\d[ -]?){6,14}\d"),
        enabled_by_default=False),
    "iban": Preset(
        "iban", "IBAN bank accounts",
        "Country prefix plus a mod-97 check",
        re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}[ ]?[A-Z0-9]{1,4}\b"),
        iban_valid),
    "date": Preset(
        "date", "Dates",
        "2026-07-27, 27/07/2026 — off by default, matches heavily",
        re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{2,4})\b"),
        enabled_by_default=False),
}


@dataclass
class Finding:
    """One candidate for redaction, awaiting the user's approval."""

    preset_key: str
    preset_label: str
    match: Match
    approved: bool = True

    @property
    def page(self) -> int:
        return self.match.page

    @property
    def text(self) -> str:
        return self.match.text

    @property
    def locatable(self) -> bool:
        return self.match.locatable


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    cancelled: bool = False
    pages_without_text: list[int] = field(default_factory=list)

    @property
    def locatable(self) -> list[Finding]:
        return [f for f in self.findings if f.locatable]

    @property
    def warnings(self) -> list[Finding]:
        """Matches that were found but cannot be covered by a redaction box."""
        return [f for f in self.findings if not f.locatable]


def default_keys() -> list[str]:
    return [k for k, p in PRESETS.items() if p.enabled_by_default]


def scan(
    doc: fitz.Document,
    keys: list[str] | None = None,
    custom: list[str] | None = None,
    *,
    pages: tuple[int, ...] | None = None,
    interrupted: Callable[[], bool] | None = None,
    progress: Callable[[int, int], bool] | None = None,
) -> ScanResult:
    """Find every preset/custom pattern occurrence in *doc*.

    Runs against a plain document so it can execute on a background job's
    private copy. Custom entries are regex strings; an invalid one is skipped
    rather than aborting the whole scan.
    """
    selected = [PRESETS[k] for k in (keys if keys is not None else default_keys())
                if k in PRESETS]
    for index, expression in enumerate(custom or []):
        try:
            selected.append(Preset(f"custom_{index}", f"Custom: {expression}",
                                   "User-defined pattern", re.compile(expression)))
        except re.error:
            continue

    indices = pages if pages is not None else tuple(range(doc.page_count))
    stop = interrupted or (lambda: False)
    result = ScanResult()
    seen: set[tuple[int, str, float, float]] = set()

    for done, page_number in enumerate(indices):
        if stop():
            result.cancelled = True
            return result
        page = doc[page_number]
        text = page.get_text("text")
        if not text.strip():
            result.pages_without_text.append(page_number)
        for preset in selected:
            for match in text_match.find_matches(
                    page, page_number, preset.pattern, interrupted=stop, text=text):
                if preset.validator is not None and not preset.validator(match.text):
                    continue
                # Presets overlap (a phone number can match two patterns);
                # keep one finding per distinct place on the page.
                key = (page_number, match.text,
                       round(match.rect.x0, 1) if match.rect else -1.0,
                       round(match.rect.y0, 1) if match.rect else -1.0)
                if key in seen:
                    continue
                seen.add(key)
                result.findings.append(Finding(preset.key, preset.label, match))
        if progress is not None and progress(done + 1, len(indices)):
            result.cancelled = True
            return result
    return result
