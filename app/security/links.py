"""Validate user-activated links without dispatching PDF launch actions."""
from urllib.parse import urlsplit


def normalize_uri(value):
    value = str(value).strip()
    if not value or any(ord(c) < 32 for c in value):
        raise ValueError("Enter a valid website or email link.")
    if ":" not in value.split("/", 1)[0]:
        value = "https://" + value
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in ("https", "http", "mailto"):
        raise ValueError("Only http, https and mailto links are supported.")
    if parsed.scheme.lower() in ("https", "http") and (not parsed.hostname or parsed.username or parsed.password):
        raise ValueError("Enter a website URL without embedded credentials.")
    if parsed.scheme.lower() == "mailto" and not parsed.path:
        raise ValueError("The email link needs a recipient.")
    return value
