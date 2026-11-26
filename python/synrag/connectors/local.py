"""Local / mounted folders (NFS, SMB shares) and SQL databases (any DB-API 2.0 driver)."""

from __future__ import annotations

import os
from typing import Callable, Dict, Iterator, List, Optional, Sequence

from . import Connector, Item


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


class FolderConnector(Connector):
    """Files under a directory. ACLs from `acl_map` {path prefix (relative): [principals]} — the longest
    matching prefix wins — or a function `acl_for(relative_path)`."""

    name = "folder"

    def __init__(self, root: str, *, acl_map: Optional[Dict[str, List[str]]] = None,
                 acl_for: Optional[Callable[[str], Optional[List[str]]]] = None, suffixes: Optional[Sequence[str]] = None,
                 max_bytes: int = 256 << 20):
        self.root = os.path.abspath(root)
        self.acl_map = sorted((acl_map or {}).items(), key=lambda kv: -len(kv[0]))
        self.acl_for = acl_for
        self.suffixes = tuple(s.lower() for s in suffixes) if suffixes else None
        self.max_bytes = max_bytes

    def _acl(self, rel: str) -> Optional[List[str]]:
        if self.acl_for:
            return self.acl_for(rel)
        for pre, ps in self.acl_map:
            if rel.startswith(pre):
                return list(ps)
        return None

    def items(self) -> Iterator[Item]:
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for fn in sorted(filenames):
                if fn.startswith("."):
                    continue
                p = os.path.join(dirpath, fn)
                rel = os.path.relpath(p, self.root).replace(os.sep, "/")
                if self.suffixes and not fn.lower().endswith(self.suffixes):
                    continue
                st = os.stat(p)
                if st.st_size == 0 or st.st_size > self.max_bytes:
                    continue
                yield Item(source=f"file:{rel}", version=f"{st.st_mtime_ns}:{st.st_size}", title=fn, acl=self._acl(rel),
                           fetch=lambda q=p: _read(q))


class SQLConnector(Connector):
    """Rows of a query as documents. `connect` returns a DB-API 2.0 connection (sqlite3, psycopg, pymysql,
    oracledb, pyodbc, ...). Columns: `id_column` (required), `text_columns` (joined), optional `title_column`,
    `version_column` (e.g. updated_at; default = hash of the text) and `acl_column` (comma-separated principals)."""

    name = "sql"

    def __init__(self, connect: Callable[[], object], query: str, *, id_column: str, text_columns: Sequence[str],
                 title_column: Optional[str] = None, version_column: Optional[str] = None, acl_column: Optional[str] = None,
                 source_prefix: str = "sql:"):
        self.connect, self.query = connect, query
        self.id_column, self.text_columns = id_column, list(text_columns)
        self.title_column, self.version_column, self.acl_column = title_column, version_column, acl_column
        self.source_prefix = source_prefix

    def items(self) -> Iterator[Item]:
        import hashlib
        conn = self.connect()
        try:
            cur = conn.cursor()
            cur.execute(self.query)
            cols = [d[0] for d in cur.description]
            while True:
                rows = cur.fetchmany(1000)
                if not rows:
                    break
                for row in rows:
                    r = dict(zip(cols, row))
                    text = "\n".join(str(r[c]) for c in self.text_columns if r.get(c) not in (None, ""))
                    acl = None
                    if self.acl_column and r.get(self.acl_column):
                        acl = [x.strip() for x in str(r[self.acl_column]).split(",") if x.strip()]
                    ver = str(r[self.version_column]) if self.version_column else hashlib.sha256(text.encode()).hexdigest()[:16]
                    yield Item(source=f"{self.source_prefix}{r[self.id_column]}", version=ver,
                               title=str(r[self.title_column]) if self.title_column else "", acl=acl, text=text)
        finally:
            conn.close()
