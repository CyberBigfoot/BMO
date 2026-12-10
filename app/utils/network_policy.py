"""Bounded redirects with policy checks before every network request."""
from urllib.parse import urlparse, urljoin
import requests


def fetch(url, *, allowed_hosts=(), timeout=30):
    hosts = {host.lower() for host in allowed_hosts}
    for _ in range(6):
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
            raise ValueError("Only HTTP(S) URLs without embedded credentials can be opened.")
        if hosts and (parsed.scheme != "https" or (parsed.hostname or "").lower() not in hosts):
            raise ValueError("This URL is outside the managed HTTPS host allowlist.")
        response = requests.get(url, timeout=timeout, stream=True, allow_redirects=False)
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        location = response.headers.get("Location")
        response.close()
        if not location:
            raise ValueError("Redirect response has no destination.")
        url = urljoin(url, location)
    raise ValueError("Too many URL redirects.")
