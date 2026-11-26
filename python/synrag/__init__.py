"""Python client for synrag (no dependencies).

    from synrag import Server
    with Server("docs.syn", build_from=["./docs"]) as rag:      # starts `synrag serve`, builds the index if missing
        ctx = rag.context("how do refunds work?", budget=800)   # compressed context with [n] citations
        print(ctx.text, ctx.sources)
        rag.add([{"source": "faq.md", "title": "FAQ", "text": "..."}])   # live update, journaled

Or connect to a running server: `Client("http://127.0.0.1:7878")`.
For agents: `rag.tool()` gives an OpenAI-style function definition and `rag.call_tool(arguments)` runs it.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence

__all__ = ["Client", "Server", "Hit", "Source", "Context", "SynragError"]
__version__ = "1.16.1"


class SynragError(RuntimeError):
    pass


@dataclass
class Hit:
    rank: int
    score: float
    source: str
    title: str
    heading: str
    page: int
    text: str


@dataclass
class Source:
    cite: int
    source: str
    title: str
    heading: str
    page: int
    score: float


@dataclass
class Context:
    text: str
    tokens: int
    source_tokens: int
    sources: List[Source] = field(default_factory=list)
    took_ms: float = 0.0


class Client:
    """HTTP client for `synrag serve`."""

    def __init__(self, url: str = "http://127.0.0.1:7878", timeout: float = 60.0, *,
                 api_key: Optional[str] = None, collection: Optional[str] = None):
        """`api_key`: an API key or an SSO token (sent as `Authorization: Bearer`).
        `collection`: work in this collection (`/c/<name>/...`); None = the server's `default`."""
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.api_key = api_key
        self.collection = collection

    def using(self, collection: str) -> "Client":
        """A client for another collection on the same server (same credentials)."""
        return Client(self.url, self.timeout, api_key=self.api_key, collection=collection)

    # -- transport --
    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        h = dict(extra or {})
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _p(self, op: str) -> str:
        return f"/c/{urllib.parse.quote(self.collection)}/{op}" if self.collection else f"/{op}"

    def _get(self, path: str, **params: Any) -> Dict[str, Any]:
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        return self._open(urllib.request.Request(f"{self.url}{path}?{q}" if q else f"{self.url}{path}", headers=self._headers()))

    def _post(self, path: str, body: Dict[str, Any], method: str = "POST") -> Dict[str, Any]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return self._open(urllib.request.Request(f"{self.url}{path}", data=data, method=method,
                                                 headers=self._headers({"Content-Type": "application/json"})))

    def _open(self, req: urllib.request.Request) -> Dict[str, Any]:
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as f:
                return json.loads(f.read() or b"{}")
        except urllib.error.HTTPError as e:
            raise SynragError(f"{e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None
        except urllib.error.URLError as e:
            raise SynragError(f"synrag server not reachable at {self.url}: {e.reason}") from None

    # -- API --
    def health(self) -> Dict[str, Any]:
        return self._get("/health")

    def search(self, query: str, k: int = 10) -> List[Hit]:
        r = self._get(self._p("search"), q=query, k=k)
        return [Hit(h["rank"], h["score"], h["source"], h["title"], h["heading"], h["page"], h["text"]) for h in r["hits"]]

    def context(self, query: str, budget: int = 1500) -> Context:
        """Agent-ready context: the sentences that answer the query, under a token budget, with [n] citations."""
        r = self._get(self._p("context"), q=query, budget=budget)
        srcs = [Source(s["cite"], s["source"], s["title"], s["heading"], s["page"], s["score"]) for s in r["sources"]]
        return Context(r["context"], r["tokens"], r["source_tokens"], srcs, r.get("took_us", 0) / 1000)

    def add(self, docs: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        """Add or replace documents: [{"source": id, "title": ..., "text": ..., "acl": ["group:x", ...]}].
        Same source = new version. `acl` (optional): who may see the document; none = everyone with access
        to the collection."""
        out = []
        for d in docs:
            x = {"source": d["source"], "title": d.get("title", ""), "text": d.get("text", "")}
            if d.get("acl"):
                x["acl"] = list(d["acl"])
            out.append(x)
        return self._post(self._p("add"), {"docs": out})

    def upload(self, source: str, data: bytes, *, title: Optional[str] = None,
               acl: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """Upload a file (PDF, DOCX, XLSX, PPTX, HTML, ...): parsed on the server. Same source = new version."""
        q = {"source": source}
        if title:
            q["title"] = title
        if acl:
            q["acl"] = ",".join(acl)
        url = f"{self.url}{self._p('upload')}?{urllib.parse.urlencode(q)}"
        return self._open(urllib.request.Request(url, data=data, method="POST",
                                                 headers=self._headers({"Content-Type": "application/octet-stream"})))

    def delete(self, sources: Sequence[str]) -> Dict[str, Any]:
        return self._post(self._p("delete"), {"sources": list(sources)})

    def save(self) -> Dict[str, Any]:
        """Write a snapshot of the index (and empty the update journal)."""
        return self._post(self._p("save"), {})

    # -- collections (server started with --data <dir>) --
    def collections(self) -> List[Dict[str, Any]]:
        return self._get("/collections")["collections"]

    def create_collection(self, name: str) -> Dict[str, Any]:
        return self._post(f"/collections/{urllib.parse.quote(name)}", {})

    def drop_collection(self, name: str) -> Dict[str, Any]:
        return self._post(f"/collections/{urllib.parse.quote(name)}", {}, method="DELETE")

    # -- agents --
    def tool(self, name: str = "search_documents", description: Optional[str] = None) -> Dict[str, Any]:
        """OpenAI / OpenAI-compatible function-calling definition of the search tool."""
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description or "Search the document collection and return the passages that answer the "
                               "question, with numbered citations [n]. Use it before answering questions about the documents.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "What to look for, in the user's language."},
                        "budget": {"type": "integer", "description": "Maximum tokens of context to return (default 800)."},
                    },
                    "required": ["query"],
                },
            },
        }

    def call_tool(self, arguments: Any, default_budget: int = 800) -> str:
        """Run the tool for an agent: arguments as dict or JSON string → context text with a source list."""
        if isinstance(arguments, str):
            arguments = json.loads(arguments or "{}")
        ctx = self.context(str(arguments.get("query", "")), int(arguments.get("budget") or default_budget))
        if not ctx.text.strip():
            return "No relevant passages found."
        refs = "\n".join(f"[{s.cite}] {s.title or s.source}" + (f" — {s.heading}" if s.heading else "") +
                         (f" (p. {s.page})" if s.page else "") for s in ctx.sources)
        return f"{ctx.text}\n\nSources:\n{refs}"


def _installed(kind: str, name: str) -> Optional[str]:
    """A file put in place by the installer (curl -fsSL https://ai.synlabs.pro/install.sh | sh): the binary in
    $SYNRAG_PREFIX/bin or ~/.local/bin, the models in ~/.synrag/models — found even when that is not on PATH
    (MCP clients often start servers with a minimal environment)."""
    if kind == "bin":
        dirs = [os.path.join(os.environ.get("SYNRAG_PREFIX", ""), "bin"), os.path.expanduser("~/.local/bin")]
    else:
        dirs = [os.environ.get("SYNRAG_MODELS", ""), os.path.expanduser("~/.synrag/models")]
    for d in dirs:
        p = os.path.join(d, name) if d else ""
        if p and os.path.exists(p):
            return p
    return None


def default_student() -> Optional[str]:
    """The Synapse model installed by the installer, if any."""
    return _installed("models", "synapse.synm")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server(Client):
    """Runs a local `synrag serve` process (the single binary) and connects to it.

    index:       path of the index file (created from `build_from` if it does not exist)
    build_from:  files / directories to index (PDF, Office, HTML, Markdown, CSV, JSON, ZIP, text)
    student:     Synapse model file (multilingual semantic channel); rerank: reranker head (needs student)
    """

    def __init__(self, index: str, build_from: Optional[Sequence[str]] = None, *, binary: Optional[str] = None,
                 student: Optional[str] = None, rerank: Optional[str] = None, port: Optional[int] = None,
                 extra_args: Sequence[str] = (), startup_timeout: float = 120.0):
        self.binary = binary or os.environ.get("SYNRAG_BIN") or shutil.which("synrag") or _installed("bin", "synrag") or "synrag"
        self.index = index
        if not os.path.exists(index):
            src = list(build_from or [])
            tmp = None
            if not src:  # start with an empty collection
                tmp = tempfile.mkdtemp(prefix="synrag-empty-")
                src = [tmp]
            subprocess.run([self.binary, "index", *src, "-o", index], check=True, stdout=subprocess.DEVNULL)
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        self.port = port or _free_port()
        args = [self.binary, "serve", index, "--port", str(self.port)]
        if student:
            args += ["--student", student]
        if rerank:
            args += ["--rerank", rerank]
        args += list(extra_args)
        # server log to a temp file (a pipe nobody reads could fill up and block the server)
        self._log = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=self._log)
        super().__init__(f"http://127.0.0.1:{self.port}")
        t0 = time.time()
        while True:
            if self.proc.poll() is not None:
                self._log.seek(0)
                msg = self._log.read().decode("utf-8", "replace")[-500:]
                self._log.close()
                raise SynragError(f"synrag serve exited: {msg}")
            try:
                self.health()
                break
            except SynragError:
                if time.time() - t0 > startup_timeout:
                    self.close()
                    raise
                time.sleep(0.05)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if not self._log.closed:
            self._log.close()

    def __enter__(self) -> "Server":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
