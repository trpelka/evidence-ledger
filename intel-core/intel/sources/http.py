"""Minimal JSON client on the standard library.

Two rules, both about not lying to yourself:

1. Every request carries a named user agent. Anonymous scraping is what gets a
   product blocked, and a paid check cannot depend on being indistinguishable
   from an attack.
2. A failure raises `SourceError`. It never returns empty data. "The register
   said nothing" and "the register did not answer" must stay different states,
   because the second one must never end up as a clean report.

No external dependencies: `intel-core` stays installable with a stock Python.
"""
from __future__ import annotations

import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .base import SourceError

USER_AGENT = "intel-core/0.1 (company verification; +https://github.com/trpelka)"
TIMEOUT = 30


def _ssl_context() -> ssl.SSLContext:
    """A verifying context that also trusts the bundle requests already ships.

    Python on Windows does not always load the system trust store, and `requests`
    solving that with certifi does not help `urllib`. Loading the same bundle
    keeps the dependency list at zero without silently disabling verification.
    """
    context = ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return context


SSL_CONTEXT = _ssl_context()


def _load(payload: bytes, url: str) -> Any:
    text = payload.decode("utf-8", "replace").strip()
    if not text:
        raise SourceError(f"{url}: empty response")
    try:
        return json.loads(text)
    except ValueError as exc:
        raise SourceError(f"{url}: not JSON ({text[:120]!r})") from exc


def _open(request: urllib.request.Request, url: str, timeout: int) -> Any:
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=SSL_CONTEXT) as response:
            return _load(response.read(), url)
    except urllib.error.HTTPError as exc:
        body = exc.read()[:200].decode("utf-8", "replace")
        raise SourceError(f"{url}: HTTP {exc.code} {exc.reason} {body}".strip()) from exc
    except urllib.error.URLError as exc:
        raise SourceError(f"{url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise SourceError(f"{url}: timed out after {timeout}s") from exc


def get_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = TIMEOUT,
) -> Any:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})})
    return _open(request, url, timeout)


def post_json(
    url: str,
    body: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    timeout: int = TIMEOUT,
) -> Any:
    payload = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=payload, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
        **(headers or {}),
    })
    return _open(request, url, timeout)


def basic_auth(key: str, secret: str = "") -> dict[str, str]:
    """Companies House and a few other registers want HTTP Basic, key as user."""
    token = base64.b64encode(f"{key}:{secret}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


Client = Any  # a callable with the get_json/post_json signature, swappable in tests
