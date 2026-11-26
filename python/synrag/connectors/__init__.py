"""Connectors: keep a synrag collection in sync with an external source (standard library only).

Every connector lists the source's items with a version (ETag, modification time, version number) and
their access list; `sync()` uploads new and changed items, deletes the ones that disappeared, and remembers
versions in a small JSON state file, so repeated runs only move what changed. Run it from cron / a
Kubernetes CronJob / an Airflow task.

    from synrag import Client
    from synrag.connectors import sync
    from synrag.connectors.s3 import S3Connector
    c = Client("http://synrag:7878", api_key="sk_...", collection="kb")
    print(sync(S3Connector("docs-bucket", prefix="policies/", region="eu-central-1"), c, "s3_state.json"))

Document ACLs: connectors map the source's permissions to principals (`user:<id>`, `group:<id>`) that match
the claims of the company's SSO tokens (see the server's --jwt-groups-claim / --jwt-user-claim).
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator, List, Optional

__all__ = ["Item", "Connector", "SyncReport", "sync"]


@dataclass
class Item:
    """One document of a source."""

    source: str
    """stable id; keep the file extension in it (format detection), e.g. s3://bucket/a/report.pdf"""
    version: str
    """changes whenever the content (or ACL) changes"""
    title: str = ""
    acl: Optional[List[str]] = None
    """principals allowed to see it; None = everyone with access to the collection"""
    fetch: Optional[Callable[[], bytes]] = None
    """lazy download of the file bytes (parsed by the server: PDF, DOCX, HTML, ...)"""
    text: Optional[str] = None
    """or the text itself (database rows, wiki pages already in text form)"""


class Connector:
    name = "connector"

    def items(self) -> Iterator[Item]:  # pragma: no cover - interface
        raise NotImplementedError


@dataclass
class SyncReport:
    seen: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    failed: List[str] = field(default_factory=list)
    seconds: float = 0.0


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def _save(path: str, state: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def sync(connector: Connector, client, state_path: str, *, delete_missing: bool = True,
         batch: int = 100, save_every: int = 200) -> SyncReport:
    """Bring `client`'s collection in line with the connector's items. Idempotent; safe to rerun after a crash."""
    t0 = time.time()
    state = _load(state_path)
    versions = state.get("versions", {})
    rep = SyncReport()
    seen = set()
    pending_text: List[dict] = []
    pending_versions: dict = {}

    def flush():
        if pending_text:
            client.add(pending_text)
            versions.update(pending_versions)
            pending_text.clear()
            pending_versions.clear()

    for it in connector.items():
        rep.seen += 1
        seen.add(it.source)
        ver = it.version + "|" + ",".join(sorted(it.acl or []))
        if versions.get(it.source) == ver:
            rep.unchanged += 1
            continue
        is_new = it.source not in versions
        try:
            if it.text is not None:
                pending_text.append({"source": it.source, "title": it.title, "text": it.text, "acl": it.acl or []})
                pending_versions[it.source] = ver
                if len(pending_text) >= batch:
                    flush()
            else:
                data = it.fetch() if it.fetch else b""
                if not data:
                    raise ValueError("empty content")
                client.upload(it.source, data, title=it.title or None, acl=it.acl)
                versions[it.source] = ver
            if is_new:
                rep.added += 1
            else:
                rep.updated += 1
        except Exception as e:  # keep going; the item is retried on the next run
            rep.failed.append(f"{it.source}: {e}")
        if (rep.added + rep.updated) % save_every == 0:
            flush()
            _save(state_path, {"versions": versions, "connector": connector.name})
    flush()
    if delete_missing:
        gone = [s for s in versions if s not in seen]
        for i in range(0, len(gone), batch):
            part = gone[i:i + batch]
            client.delete(part)
            for s in part:
                versions.pop(s, None)
            rep.deleted += len(part)
    _save(state_path, {"versions": versions, "connector": connector.name, "synced_at": int(time.time())})
    rep.seconds = round(time.time() - t0, 3)
    return rep
