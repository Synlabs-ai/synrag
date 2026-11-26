"""Small HTTP helpers for connectors (urllib, retries with backoff on 429 / 5xx)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple


class HTTPFailure(RuntimeError):
    pass


def request(url: str, *, method: str = "GET", headers: Optional[Dict[str, str]] = None, data: Optional[bytes] = None,
            timeout: float = 60.0, retries: int = 4) -> Tuple[int, Dict[str, str], bytes]:
    last: Any = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                return f.status, dict(f.headers), f.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                wait = float(e.headers.get("Retry-After", "0") or 0) or min(30.0, 0.5 * 2 ** attempt)
                time.sleep(wait)
                last = e
                continue
            raise HTTPFailure(f"{method} {url}: {e.code} {body[:300].decode('utf-8', 'replace')}") from None
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(min(30.0, 0.5 * 2 ** attempt))
                last = e
                continue
            raise HTTPFailure(f"{method} {url}: {e.reason}") from None
    raise HTTPFailure(f"{method} {url}: {last}")


def get_json(url: str, headers: Optional[Dict[str, str]] = None, **kw: Any) -> Any:
    return json.loads(request(url, headers=headers, **kw)[2] or b"null")


def post_form(url: str, form: Dict[str, str], headers: Optional[Dict[str, str]] = None) -> Any:
    h = {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}
    return json.loads(request(url, method="POST", headers=h, data=urllib.parse.urlencode(form).encode())[2])


class OAuthToken:
    """Caches an OAuth2 access token and refreshes it shortly before expiry."""

    def __init__(self, fetch):
        self._fetch = fetch
        self._tok: Optional[str] = None
        self._exp = 0.0

    def __call__(self) -> str:
        if not self._tok or time.time() > self._exp - 60:
            r = self._fetch()
            self._tok = r["access_token"]
            self._exp = time.time() + float(r.get("expires_in", 3600))
        return self._tok
