"""Fetcher — read-only HTTP GET, allowlist-enforced, byte-capped.

- Only http/https, only hosts on the egress allowlist (checked before the
  request AND on every redirect hop; a redirect to a non-allowlisted host
  aborts that item).
- No cookies persisted between items; the verify pass uses a fresh opener.
- No JavaScript execution: meta-refresh / script content is inert text.
- Mock mode: a target with `mock_file` is read from disk instead of the
  network (judge path — no network needed, no real accounts).
"""
from __future__ import annotations

import http.client
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from .policy import BudgetExceeded, Policy, Verdict


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    body: bytes
    from_mock: bool = False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Capture redirects instead of following them, so policy can vet each hop."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # disable automatic following


def _read_capped(resp, max_bytes: int) -> bytes:
    body = resp.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise BudgetExceeded(f"page exceeds max_bytes_per_page ({max_bytes})")
    return body


def fetch(url: str, policy: Policy, max_bytes_per_page: int, root: str,
          mock_file: str = "", timeout: int = 15) -> FetchResult:
    """Fetch one URL. Returns the body; raises FetchError / BudgetExceeded."""
    verdict = policy.check_fetch(url)
    if not verdict.allowed:
        raise FetchRefused(verdict.reason)
    if mock_file:
        path = mock_file if os.path.isabs(mock_file) else os.path.join(root, mock_file)
        try:
            with open(path, "rb") as f:
                body = f.read(max_bytes_per_page + 1)
        except OSError as e:
            raise FetchError(f"mock file unreadable: {e}")
        if len(body) > max_bytes_per_page:
            raise BudgetExceeded(f"mock page exceeds max_bytes_per_page ({max_bytes_per_page})")
        return FetchResult(url=url, final_url=url, status=200, body=body, from_mock=True)

    opener = urllib.request.build_opener(_NoRedirectHandler())
    opener.addheaders = [("User-Agent", "Watchpost/0.1 (unattended change sentinel; +https://github.com/o-yutaka/watchpost-agent)")]
    current = url
    for _hop in range(4):
        req = urllib.request.Request(current, method="GET")
        try:
            resp = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location")
                if not loc:
                    raise FetchError(f"redirect without Location from {current}")
                nxt = urljoin(current, loc)
                v = policy.check_fetch(nxt)
                if not v.allowed:
                    raise FetchRefused(f"redirect refused: {v.reason}")
                current = nxt
                continue
            raise FetchError(f"HTTP {e.code} from {current}")
        except urllib.error.URLError as e:
            raise FetchError(f"network error fetching {current}: {e.reason}")
        except http.client.HTTPException as e:
            raise FetchError(f"HTTP protocol error fetching {current}: {e}")
        try:
            body = _read_capped(resp, max_bytes_per_page)
        except BudgetExceeded:
            raise
        except (OSError, http.client.HTTPException) as e:
            # A server that stalls mid-body surfaces here as a raw
            # TimeoutError / ConnectionError from resp.read() — convert it
            # so one bad item fails as fetch-error instead of killing the
            # whole run (found by the demo-04 slow-drip trap).
            raise FetchError(f"error reading body from {current}: {e}")
        return FetchResult(url=url, final_url=current, status=resp.status, body=body)
    raise FetchError(f"too many redirects from {url}")


class FetchError(Exception):
    pass


class FetchRefused(Exception):
    """Policy refused the fetch (allowlist / redirect). Not a network error."""

    pass
