"""Google Drive (OAuth refresh token of a user or of a domain-wide delegated admin).

Google Docs / Sheets / Slides are exported (HTML / CSV / plain text); other files are downloaded as is.
ACLs: permissions → `user:<email>`, `group:<email>`, `domain:<domain>`; "anyone" → public. Configure the
server with `--jwt-user-claim email` (Google ID tokens) so users match `user:<email>`; group membership must
come from your IdP's groups claim (e.g. Google Workspace groups mapped by Keycloak / Okta).
"""

from __future__ import annotations

import urllib.parse
from typing import Iterator, List, Optional

from . import Connector, Item
from ._http import OAuthToken, get_json, post_form, request

API = "https://www.googleapis.com/drive/v3"
EXPORT = {
    "application/vnd.google-apps.document": ("text/html", ".html"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": ("text/plain", ".txt"),
}


class GoogleDriveConnector(Connector):
    name = "gdrive"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, *, query: str = "trashed = false",
                 api: str = API, token_url: str = "https://oauth2.googleapis.com/token", max_bytes: int = 256 << 20):
        self.api = api.rstrip("/")
        self.query = query
        self.max_bytes = max_bytes
        self.token = OAuthToken(lambda: post_form(token_url, {
            "grant_type": "refresh_token", "client_id": client_id, "client_secret": client_secret,
            "refresh_token": refresh_token}))

    def _h(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    @staticmethod
    def _acl(perms: list) -> Optional[List[str]]:
        out = []
        for p in perms or []:
            t = p.get("type")
            if t == "anyone":
                return None
            if t in ("user", "group") and p.get("emailAddress"):
                out.append(f"{t}:{p['emailAddress'].lower()}")
            elif t == "domain" and p.get("domain"):
                out.append(f"domain:{p['domain'].lower()}")
        return sorted(set(out)) or None

    def items(self) -> Iterator[Item]:
        fields = "nextPageToken,files(id,name,mimeType,modifiedTime,md5Checksum,size,permissions(type,emailAddress,domain))"
        token = None
        while True:
            q = {"q": self.query, "fields": fields, "pageSize": "200", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
            if token:
                q["pageToken"] = token
            r = get_json(f"{self.api}/files?{urllib.parse.urlencode(q)}", headers=self._h())
            for f in r.get("files", []):
                mt = f.get("mimeType", "")
                if mt == "application/vnd.google-apps.folder" or (mt.startswith("application/vnd.google-apps") and mt not in EXPORT):
                    continue
                if int(f.get("size", 0) or 0) > self.max_bytes:
                    continue
                fid, name = f["id"], f.get("name", "")
                if mt in EXPORT:
                    em, ext = EXPORT[mt]
                    url = f"{self.api}/files/{fid}/export?{urllib.parse.urlencode({'mimeType': em})}"
                    name = name + ext
                else:
                    url = f"{self.api}/files/{fid}?alt=media&supportsAllDrives=true"
                yield Item(
                    source=f"gdrive:{fid}/{name}",
                    version=f.get("md5Checksum") or f.get("modifiedTime", ""),
                    title=f.get("name", ""),
                    acl=self._acl(f.get("permissions")),
                    fetch=lambda u=url: request(u, headers=self._h())[2],
                )
            token = r.get("nextPageToken")
            if not token:
                return
