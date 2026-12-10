"""Private, reusable contact details and reviewed AcroForm field mappings."""
from __future__ import annotations

import json
import re

import fitz

from app.editor import form_automation
from app.security import local_vault
from app.utils.paths import appdata_dir


FIELDS = {
    "Full name": ("name", "your name", "contact name"),
    "First name": ("given name", "forename"),
    "Last name": ("surname", "family name"),
    "Company": ("business name", "company name", "organization", "organisation"),
    "Email": ("email address", "e mail", "e mail address"),
    "Phone": ("telephone", "phone number", "mobile", "mobile phone"),
    "Street address": ("address", "address line 1", "street"),
    "City": ("town", "locality"),
    "State / province": ("state", "province", "region"),
    "Postal code": ("zip", "zip code", "postcode"),
    "Country": ("country name",),
}
PROFILES = ("Personal", "Business")


def profile_path(slot):
    if slot not in PROFILES:
        raise ValueError("Unknown profile.")
    return appdata_dir() / f"fill-{slot.lower()}.bin"


def load(slot):
    path = profile_path(slot)
    if not path.exists():
        return {}
    data = json.loads(local_vault.unprotect(path.read_bytes()).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("The saved profile is unreadable.")
    return {key: data[key] for key in FIELDS if isinstance(data.get(key), str) and data[key]}


def normalize(text):
    return re.sub(r"[\W_]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)).casefold().strip()


def fields(doc):
    """Names are the write keys, so guard every widget sharing a name."""
    blocked, found = set(), {}
    rules = form_automation.rules(doc)
    for page in doc:
        for w in page.widgets() or []:
            name = w.field_name
            if not name:
                continue
            if (w.field_type != fitz.PDF_WIDGET_TYPE_TEXT or w.field_flags & (1 | fitz.PDF_TX_FIELD_IS_PASSWORD)
                    or rules.get(name, {}).get("formula")):
                blocked.add(name)
            else:
                found.setdefault(name, (page.number, w.field_label or name, str(w.field_value or "")))
                if w.field_value:
                    found[name] = (page.number, w.field_label or name, str(w.field_value))
    return {key: value for key, value in found.items() if key not in blocked}


def suggest(name, label, profile):
    labels = {normalize(v) for v in (name, label)}
    possible = []
    for key in profile:
        aliases = {normalize(v) for v in (key, *FIELDS[key])}
        if labels & aliases:
            return key, True
        if any(f" {alias} " in f" {value} " for alias in aliases for value in labels):
            possible.append(key)
    return (possible[0], False) if len(possible) == 1 else (None, False)
