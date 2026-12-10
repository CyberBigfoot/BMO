"""Secure update checking.

When configured, on startup and from Help → Check for Updates BMO fetches a small
JSON manifest over HTTPS and compares its version to the running one. This
module holds the *logic only* — fetching, parsing, version comparison and URL
validation — with no Qt dependency, so it stays easy to reason about and test.
The threading and UI live in the main window.

Security model (notify-only updater):

* The manifest is fetched over **HTTPS with normal TLS verification** — we never
  disable certificate checking. This protects the version check in transit.
* We do **not** download or execute anything. When a newer version is found we
  only open the official download page in the user's browser.
* The download URL the manifest hands us is **validated** before it is opened:
  it must be ``https://`` and its host must belong to :data:`TRUSTED_HOSTS`.
  So even if the manifest endpoint were tampered with, it cannot redirect users
  to an arbitrary phishing/malware page.
* The check is best-effort: any network/parse error fails quietly (startup is
  never blocked or delayed by a slow or offline server).

Installer authenticity must be checked separately. Development builds may be
unsigned; public releases require a verified, timestamped Authenticode signature.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from app import __version__

# PyInstaller includes this optional module when present at build time.
# Public source builds have no update service. See DEPLOYMENT.md for an example.
try:
    from app.utils._updates_local import MANIFEST_URL, TRUSTED_HOSTS
except ModuleNotFoundError as exc:
    if exc.name != "app.utils._updates_local":
        raise
    MANIFEST_URL = ""
    TRUSTED_HOSTS = ()

# Network timeout (connect, read) in seconds — kept short so a hung server never
# stalls the background check for long.
_TIMEOUT = (4.0, 6.0)

# Cap the manifest body so a hostile/broken server can't stream us megabytes.
_MAX_BYTES = 64 * 1024


@dataclass(frozen=True)
class UpdateInfo:
    """Details of an available newer release."""
    version: str
    url: str
    notes: str = ""


@dataclass(frozen=True)
class UpdateResult:
    """Outcome of a check.

    ``status`` is one of ``"update"`` (``info`` is set), ``"current"`` (already
    up to date), or ``"error"`` (couldn't check — ``error`` has a short reason).
    ``offline`` is True only when the failure looked like a local connectivity
    problem (DNS/connect/timeout), as opposed to the server responding badly.
    """
    status: str
    info: UpdateInfo | None = None
    error: str = ""
    offline: bool = False


# --------------------------------------------------------------------- version
def _parse_version(value: str) -> tuple[int, ...]:
    """Turn ``"1.2.0"`` into ``(1, 2, 0)`` for comparison.

    Tolerant of junk: non-numeric chunks and pre-release suffixes
    (``"1.1.0-beta"``) degrade gracefully rather than raising, so a malformed
    manifest can never crash the app — at worst it compares as ``(0,)``.
    """
    core = str(value).strip().split("-", 1)[0].split("+", 1)[0]
    parts: list[int] = []
    for chunk in core.split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer(remote: str, local: str = __version__) -> bool:
    """True if ``remote`` is a strictly newer version than ``local``."""
    return _parse_version(remote) > _parse_version(local)


# ------------------------------------------------------------------------- url
def is_safe_download_url(url: str) -> bool:
    """Only allow HTTPS links to a trusted host (or its subdomains)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return any(host == h or host.endswith("." + h) for h in TRUSTED_HOSTS)


# ----------------------------------------------------------------------- fetch
def fetch_manifest(url: str | None = None) -> dict:
    """Fetch and JSON-decode the manifest over HTTPS. Raises on any failure."""
    if url is None:
        url = MANIFEST_URL
    if not url:
        raise ValueError("This build has no update service configured.")
    if not url.lower().startswith("https://"):
        raise ValueError("Update manifest URL must be HTTPS")
    resp = requests.get(
        url,
        timeout=_TIMEOUT,
        headers={
            "User-Agent": f"BMO/{__version__}",
            "Accept": "application/json",
        },
        stream=True,
    )
    resp.raise_for_status()
    body = resp.raw.read(_MAX_BYTES + 1, decode_content=True)
    if len(body) > _MAX_BYTES:
        raise ValueError("Update manifest is unexpectedly large")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Update manifest is not a JSON object")
    return data


def check_for_update(local_version: str = __version__) -> UpdateResult:
    """Perform a full check and return a :class:`UpdateResult`.

    Never raises — network/parse problems come back as ``status == "error"``.
    """
    try:
        data = fetch_manifest()
    except (requests.ConnectionError, requests.Timeout) as exc:
        # Couldn't reach the server at all — likely no internet / DNS failure.
        return UpdateResult("error", error=str(exc), offline=True)
    except Exception as exc:  # noqa: BLE001 - best-effort; surface a short reason
        # Reached the server but the response was bad (HTTP error, junk JSON…).
        return UpdateResult("error", error=str(exc))

    version = str(data.get("version", "")).strip()
    if not version:
        return UpdateResult("error", error="Manifest missing a version")

    if not is_newer(version, local_version):
        return UpdateResult("current")

    url = str(data.get("url", "")).strip()
    if not is_safe_download_url(url):
        # A newer version exists but the manifest points somewhere untrusted —
        # treat as an error rather than sending the user to an unverified link.
        return UpdateResult("error", error="Update download link failed validation")

    notes = str(data.get("notes", "")).strip()
    return UpdateResult("update", info=UpdateInfo(version=version, url=url, notes=notes))
