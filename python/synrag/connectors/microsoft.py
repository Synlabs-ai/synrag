"""SharePoint Online / OneDrive for Business through Microsoft Graph (app registration, client credentials).

Required application permissions: Sites.Read.All (or Sites.Selected for chosen sites) and Files.Read.All.
ACLs: item permissions → `user:<Entra object id>` / `group:<Entra group id>`. Configure the server with
`--jwt-user-claim oid --jwt-groups-claim groups` so the users' Entra ID tokens carry the same ids.
"""

from __future__ import annotations

import urllib.parse
from typing import Iterator, List, Optional, Sequence

from . import Connector, Item
from ._http import OAuthToken, get_json, post_form, request

GRAPH = "https://graph.microsoft.com/v1.0"


class SharePointConnector(Connector):
    name = "sharepoint"

    def __init__(self, tenant_id: str, client_id: str, client_secret: str, *, site_id: Optional[str] = None,
                 drive_id: Optional[str] = None, folder: str = "", graph: str = GRAPH,
                 login: str = "https://login.microsoftonline.com", org_wide_acl: Optional[Sequence[str]] = None,
                 suffixes: Optional[Sequence[str]] = None, max_bytes: int = 256 << 20):
        if not (site_id or drive_id):
            raise ValueError("SharePoint: give site_id (document library of a site) or drive_id")
        self.graph = graph.rstrip("/")
        self.drive = f"/drives/{drive_id}" if drive_id else f"/sites/{site_id}/drive"
        self.folder = folder.strip("/")
        self.org_wide_acl = list(org_wide_acl) if org_wide_acl else None
        self.suffixes = tuple(s.lower() for s in suffixes) if suffixes else None
        self.max_bytes = max_bytes
        self.token = OAuthToken(lambda: post_form(f"{login.rstrip('/')}/{tenant_id}/oauth2/v2.0/token", {
            "grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret,
            "scope": "https://graph.microsoft.com/.default"}))

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    def _get(self, url: str) -> dict:
        return get_json(url if url.startswith("http") else self.graph + url, headers=self._h())

    def _acl(self, item_id: str) -> Optional[List[str]]:
        out: List[str] = []
        url = f"{self.drive}/items/{item_id}/permissions"
        while url:
            r = self._get(url)
            for p in r.get("value", []):
                ids = [p.get("grantedToV2") or {}] + list(p.get("grantedToIdentitiesV2") or [])
                for g in ids:
                    if (g.get("group") or {}).get("id"):
                        out.append(f"group:{g['group']['id']}")
                    if (g.get("user") or {}).get("id"):
                        out.append(f"user:{g['user']['id']}")
                    if (g.get("siteGroup") or {}).get("id"):
                        out.append(f"group:sp-{g['siteGroup']['id']}")
                if (p.get("link") or {}).get("scope") == "organization" and self.org_wide_acl:
                    out.extend(self.org_wide_acl)
                if (p.get("link") or {}).get("scope") == "anonymous":
                    return None  # anyone with the link
            url = r.get("@odata.nextLink")
        return sorted(set(out)) or None

    def items(self) -> Iterator[Item]:
        root = f"{self.drive}/root:/{urllib.parse.quote(self.folder)}:" if self.folder else f"{self.drive}/root"
        stack = [f"{root}/children?$top=200"]
        while stack:
            url = stack.pop()
            while url:
                r = self._get(url)
                for it in r.get("value", []):
                    if "folder" in it:
                        stack.append(f"{self.drive}/items/{it['id']}/children?$top=200")
                        continue
                    if "file" not in it or it.get("size", 0) > self.max_bytes:
                        continue
                    name = it.get("name", "")
                    if self.suffixes and not name.lower().endswith(self.suffixes):
                        continue
                    iid = it["id"]
                    yield Item(
                        source=it.get("webUrl") or f"sharepoint:{iid}/{name}",
                        version=it.get("cTag") or it.get("eTag") or it.get("lastModifiedDateTime", ""),
                        title=name,
                        acl=self._acl(iid),
                        fetch=lambda i=iid: request(f"{self.graph}{self.drive}/items/{i}/content", headers=self._h())[2],
                    )
                url = r.get("@odata.nextLink")
