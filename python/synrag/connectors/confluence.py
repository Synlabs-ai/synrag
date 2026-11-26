"""Atlassian Confluence (Cloud: e-mail + API token; Data Center / Server: personal access token)."""

from __future__ import annotations

import base64
import urllib.parse
from typing import Dict, Iterator, List, Optional, Sequence

from . import Connector, Item
from ._http import get_json


class ConfluenceConnector(Connector):
    """Pages (and optionally blog posts) of the given spaces, with their read restrictions as ACLs.

    ACL mapping: page read restrictions → `group:<group name>` / `user:<accountId or username>`. A page
    without its own restrictions gets `space_acl` (None = visible to everyone with access to the collection).
    Restrictions inherited from ancestor pages are applied when `inherit=True` (one extra request per page
    whose ancestors are restricted)."""

    name = "confluence"

    def __init__(self, base_url: str, spaces: Sequence[str], *, email: Optional[str] = None, api_token: Optional[str] = None,
                 pat: Optional[str] = None, space_acl: Optional[Dict[str, List[str]]] = None, types: Sequence[str] = ("page",),
                 inherit: bool = True, page_size: int = 50):
        self.base = base_url.rstrip("/")
        self.spaces = list(spaces)
        if pat:
            self.auth = f"Bearer {pat}"
        elif email and api_token:
            self.auth = "Basic " + base64.b64encode(f"{email}:{api_token}".encode()).decode()
        else:
            raise ValueError("Confluence: give email + api_token (Cloud) or pat (Data Center)")
        self.space_acl = space_acl or {}
        self.types = types
        self.inherit = inherit
        self.page_size = page_size

    def _get(self, path: str) -> dict:
        url = path if path.startswith("http") else f"{self.base}{path}"
        return get_json(url, headers={"Authorization": self.auth, "Accept": "application/json"})

    @staticmethod
    def _restrictions(obj: dict) -> List[str]:
        r = ((obj.get("restrictions") or {}).get("read") or {}).get("restrictions") or {}
        out = [f"group:{g.get('name')}" for g in (r.get("group") or {}).get("results", []) if g.get("name")]
        for u in (r.get("user") or {}).get("results", []):
            uid = u.get("accountId") or u.get("username") or u.get("userKey")
            if uid:
                out.append(f"user:{uid}")
        return out

    def _acl(self, page: dict, space: str) -> Optional[List[str]]:
        own = self._restrictions(page)
        if own:
            return own
        if self.inherit:
            for anc in reversed(page.get("ancestors") or []):
                a = self._get(f"/rest/api/content/{anc['id']}?expand=restrictions.read.restrictions.user,restrictions.read.restrictions.group")
                r = self._restrictions(a)
                if r:
                    return r
        return self.space_acl.get(space)

    def items(self) -> Iterator[Item]:
        expand = "body.storage,version,ancestors,restrictions.read.restrictions.user,restrictions.read.restrictions.group"
        for space in self.spaces:
            for typ in self.types:
                path = f"/rest/api/content?{urllib.parse.urlencode({'spaceKey': space, 'type': typ, 'limit': self.page_size, 'expand': expand})}"
                while path:
                    r = self._get(path)
                    for p in r.get("results", []):
                        html = ((p.get("body") or {}).get("storage") or {}).get("value", "")
                        title = p.get("title", "")
                        doc = f"<html><head><title>{title}</title></head><body><h1>{title}</h1>{html}</body></html>"
                        yield Item(
                            source=f"confluence:{space}:{p['id']}.html",
                            version=str((p.get("version") or {}).get("number", "")),
                            title=title,
                            acl=self._acl(p, space),
                            fetch=lambda d=doc: d.encode("utf-8"),
                        )
                    links = r.get("_links") or {}
                    nxt = links.get("next")
                    # Cloud: base = https://<site>/wiki, next = /rest/api/content?...
                    path = f"{(links.get('base') or self.base).rstrip('/')}{nxt}" if nxt else None
