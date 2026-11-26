"""Amazon S3 (and S3-compatible: MinIO, Ceph, Yandex Object Storage, ...) with AWS Signature V4."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import os
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Callable, Dict, Iterator, List, Optional, Sequence

from . import Connector, Item
from ._http import request

_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def _quote(s: str, safe: str = "-_.~") -> str:
    return urllib.parse.quote(s, safe=safe)


def sigv4_headers(method: str, url: str, region: str, service: str, access_key: str, secret_key: str, *,
                  session_token: Optional[str] = None, payload: bytes = b"", extra: Optional[Dict[str, str]] = None,
                  now: Optional[datetime.datetime] = None, sign_payload_header: bool = True) -> Dict[str, str]:
    """Headers signing a request with AWS Signature Version 4 (returns all headers to send)."""
    u = urllib.parse.urlsplit(url)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date = amz_date[:8]
    payload_hash = hashlib.sha256(payload).hexdigest()
    headers = {"host": u.netloc, "x-amz-date": amz_date}
    if sign_payload_header:
        headers["x-amz-content-sha256"] = payload_hash
    if session_token:
        headers["x-amz-security-token"] = session_token
    for k, v in (extra or {}).items():
        headers[k.lower()] = v.strip()
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    canon_q = "&".join(f"{_quote(k)}={_quote(v)}" for k, v in sorted(q))
    canon_path = _quote(urllib.parse.unquote(u.path or "/"), safe="/-_.~")
    signed = ";".join(sorted(headers))
    canon_h = "".join(f"{k}:{headers[k]}\n" for k in sorted(headers))
    creq = f"{method}\n{canon_path}\n{canon_q}\n{canon_h}\n{signed}\n{payload_hash}"
    scope = f"{date}/{region}/{service}/aws4_request"
    sts = f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(creq.encode()).hexdigest()}"
    k = hmac.new(("AWS4" + secret_key).encode(), date.encode(), hashlib.sha256).digest()
    for part in (region, service, "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    out = {kk: vv for kk, vv in headers.items() if kk != "host"}
    out["Authorization"] = f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed}, Signature={sig}"
    return out


class S3Connector(Connector):
    """All objects under `prefix` of a bucket. Credentials: arguments or AWS_ACCESS_KEY_ID /
    AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN. `endpoint` for S3-compatible stores (path-style URLs).
    ACL: S3 has no user/group model of the company directory, so pass `acl` (same for all objects) or
    `acl_for(key) -> [principals]` (e.g. from a folder → group mapping)."""

    name = "s3"

    def __init__(self, bucket: str, prefix: str = "", region: str = "us-east-1", *, access_key: Optional[str] = None,
                 secret_key: Optional[str] = None, session_token: Optional[str] = None, endpoint: Optional[str] = None,
                 acl: Optional[Sequence[str]] = None, acl_for: Optional[Callable[[str], Optional[List[str]]]] = None,
                 suffixes: Optional[Sequence[str]] = None, max_bytes: int = 256 << 20):
        self.bucket, self.prefix, self.region = bucket, prefix, region
        self.ak = access_key or os.environ.get("AWS_ACCESS_KEY_ID", "")
        self.sk = secret_key or os.environ.get("AWS_SECRET_ACCESS_KEY", "")
        self.token = session_token or os.environ.get("AWS_SESSION_TOKEN")
        self.endpoint = endpoint.rstrip("/") if endpoint else None
        self.acl = list(acl) if acl else None
        self.acl_for = acl_for
        self.suffixes = tuple(s.lower() for s in suffixes) if suffixes else None
        self.max_bytes = max_bytes

    def _base(self) -> str:
        if self.endpoint:
            return f"{self.endpoint}/{_quote(self.bucket)}"
        return f"https://{self.bucket}.s3.{self.region}.amazonaws.com"

    def _get(self, url: str) -> bytes:
        h = sigv4_headers("GET", url, self.region, "s3", self.ak, self.sk, session_token=self.token)
        return request(url, headers=h)[2]

    def items(self) -> Iterator[Item]:
        token = None
        while True:
            q = {"list-type": "2", "prefix": self.prefix, "max-keys": "1000"}
            if token:
                q["continuation-token"] = token
            url = f"{self._base()}/?{urllib.parse.urlencode(q, quote_via=urllib.parse.quote)}"
            root = ET.fromstring(self._get(url))
            for c in root.iter(f"{_NS}Contents"):
                key = c.findtext(f"{_NS}Key") or ""
                size = int(c.findtext(f"{_NS}Size") or 0)
                if key.endswith("/") or size == 0 or size > self.max_bytes:
                    continue
                if self.suffixes and not key.lower().endswith(self.suffixes):
                    continue
                etag = (c.findtext(f"{_NS}ETag") or "").strip('"')
                obj_url = f"{self._base()}/{_quote(key, safe='/-_.~')}"
                yield Item(
                    source=f"s3://{self.bucket}/{key}",
                    version=etag or (c.findtext(f"{_NS}LastModified") or ""),
                    title=key.rsplit("/", 1)[-1],
                    acl=self.acl_for(key) if self.acl_for else self.acl,
                    fetch=lambda u=obj_url: self._get(u),
                )
            if (root.findtext(f"{_NS}IsTruncated") or "false") == "true":
                token = root.findtext(f"{_NS}NextContinuationToken")
            else:
                return
