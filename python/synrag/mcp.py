"""MCP server for synrag: gives AI agents (Claude Desktop / Code, Cursor, Windsurf, any MCP client) search over your
documents with compressed, cited context. Standard library only; speaks MCP over stdio.

    # connect to a running server
    python -m synrag.mcp --url http://127.0.0.1:7878 [--api-key KEY | SYNRAG_API_KEY] [--collection kb]
    # or index a folder and serve it (starts `synrag serve` locally)
    python -m synrag.mcp --index ~/notes.syn --build-from ~/notes

Client configuration (e.g. claude_desktop_config.json / .cursor/mcp.json):

    {"mcpServers": {"synrag": {"command": "python3", "args": ["-m", "synrag.mcp", "--index", "/home/me/notes.syn",
                                                           "--build-from", "/home/me/notes"]}}}

Tools: search_documents, get_context, list_collections; with --allow-writes also add_document, add_file,
delete_documents (off by default: an agent should not change the knowledge base unless you allow it).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from typing import Any, Callable, Dict, List, Optional

from . import Client, Server, SynragError, __version__, default_student

PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]


def _tools(writes: bool) -> List[Dict[str, Any]]:
    t = [
        {
            "name": "search_documents",
            "description": "Search the document base (hybrid keyword + semantic, any language). Returns the best matching "
                           "passages with their source, title and page.",
            "inputSchema": {"type": "object", "properties": {
                "query": {"type": "string", "description": "what to look for, in natural language"},
                "k": {"type": "integer", "description": "number of results (default 8)", "minimum": 1, "maximum": 50}},
                "required": ["query"]},
            "annotations": {"readOnlyHint": True},
        },
        {
            "name": "get_context",
            "description": "Get the sentences that answer a question, compressed under a token budget, with [n] citations "
                           "and the list of cited sources. Use this before answering questions about the documents.",
            "inputSchema": {"type": "object", "properties": {
                "query": {"type": "string", "description": "the question"},
                "budget": {"type": "integer", "description": "token budget for the context (default 1200)", "minimum": 100,
                           "maximum": 20000}},
                "required": ["query"]},
            "annotations": {"readOnlyHint": True},
        },
        {
            "name": "list_collections",
            "description": "List the document collections on the server with their sizes.",
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True},
        },
    ]
    if writes:
        t += [
            {
                "name": "add_document",
                "description": "Add or replace a text document (same source = new version). Searchable immediately.",
                "inputSchema": {"type": "object", "properties": {
                    "source": {"type": "string", "description": "unique id, e.g. a file name or URL"},
                    "text": {"type": "string"}, "title": {"type": "string"}},
                    "required": ["source", "text"]},
            },
            {
                "name": "add_file",
                "description": "Index a local file (PDF, DOCX, XLSX, PPTX, ODF, HTML, Markdown, CSV, JSON, ZIP, text).",
                "inputSchema": {"type": "object", "properties": {
                    "path": {"type": "string", "description": "path on this machine"},
                    "title": {"type": "string"}},
                    "required": ["path"]},
            },
            {
                "name": "delete_documents",
                "description": "Delete documents by source.",
                "inputSchema": {"type": "object", "properties": {
                    "sources": {"type": "array", "items": {"type": "string"}}}, "required": ["sources"]},
                "annotations": {"destructiveHint": True},
            },
        ]
    return t


class McpServer:
    def __init__(self, client: Client, writes: bool = False):
        self.client = client
        self.writes = writes

    # -- tools --
    def call(self, name: str, a: Dict[str, Any]) -> str:
        c = self.client
        if name == "search_documents":
            hits = c.search(str(a["query"]), int(a.get("k") or 8))
            if not hits:
                return "No matching documents."
            out = []
            for h in hits:
                where = h.title or h.source
                if h.heading:
                    where += f" — {h.heading}"
                if h.page:
                    where += f" (p. {h.page})"
                out.append(f"[{h.rank}] {where}\nsource: {h.source}\n{h.text.strip()}")
            return "\n\n".join(out)
        if name == "get_context":
            ctx = c.context(str(a["query"]), int(a.get("budget") or 1200))
            if not ctx.text.strip():
                return "No relevant context found."
            refs = "\n".join(f"[{s.cite}] {s.title or s.source}" + (f" — {s.heading}" if s.heading else "")
                             + (f" (p. {s.page})" if s.page else "") + f" <{s.source}>" for s in ctx.sources)
            return f"{ctx.text.strip()}\n\nSources:\n{refs}"
        if name == "list_collections":
            try:
                cols = c.collections()
            except SynragError:
                return json.dumps(c.health())
            return "\n".join(f"{x['name']}: {x['docs']} documents, {x['chunks']} chunks" for x in cols) or "No collections."
        if not self.writes:
            raise PermissionError(f"tool {name!r} is not enabled (start the MCP server with --allow-writes)")
        if name == "add_document":
            r = c.add([{"source": str(a["source"]), "text": str(a["text"]), "title": str(a.get("title") or "")}])
            return f"Indexed {a['source']}: {r.get('added_chunks', '?')} chunks."
        if name == "add_file":
            p = os.path.expanduser(str(a["path"]))
            with open(p, "rb") as f:
                data = f.read()
            r = c.upload(os.path.basename(p), data, title=a.get("title") or None)
            return f"Indexed {p}: {r.get('added_chunks', '?')} chunks."
        if name == "delete_documents":
            r = c.delete([str(s) for s in a["sources"]])
            return f"Deleted {r.get('deleted_chunks', 0)} chunks."
        raise KeyError(f"unknown tool {name!r}")

    # -- JSON-RPC --
    def handle(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:  # notification (initialized, cancelled, ...)
            return None

        def ok(result: Any) -> Dict[str, Any]:
            return {"jsonrpc": "2.0", "id": mid, "result": result}

        if method == "initialize":
            want = params.get("protocolVersion")
            return ok({"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                       "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": "synrag", "version": __version__},
                       "instructions": "Search the user's documents with search_documents; call get_context before "
                                       "answering questions about them and cite sources as [n]."})
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": _tools(self.writes)})
        if method == "tools/call":
            name = params.get("name", "")
            try:
                text = self.call(name, params.get("arguments") or {})
                return ok({"content": [{"type": "text", "text": text}], "isError": False})
            except (SynragError, PermissionError, KeyError, ValueError, OSError) as e:
                return ok({"content": [{"type": "text", "text": f"error: {e}"}], "isError": True})
        if method in ("resources/list", "prompts/list"):
            return ok({method.split("/")[0]: []})
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}

    def serve(self, inp=None, out=None) -> None:
        inp = inp or sys.stdin
        out = out or sys.stdout
        for line in inp:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                resp: Optional[Dict[str, Any]] = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
            else:
                try:
                    resp = self.handle(msg)
                except Exception as e:  # never die on one bad request
                    traceback.print_exc(file=sys.stderr)
                    resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)}}
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(prog="synrag-mcp", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="running synrag server (default http://127.0.0.1:7878 unless --index is given)")
    ap.add_argument("--api-key", default=os.environ.get("SYNRAG_API_KEY"))
    ap.add_argument("--collection", help="collection on a --data server")
    ap.add_argument("--index", help="index file to serve locally (built from --build-from if missing)")
    ap.add_argument("--build-from", nargs="*", help="folders / files to index when the index does not exist")
    ap.add_argument("--binary", help="path to the synrag executable (default: on PATH)")
    ap.add_argument("--student", help="Synapse model (.synm) for semantic search (default: ~/.synrag/models/synapse.synm "
                                      "if installed; 'none' for BM25 only)")
    ap.add_argument("--allow-writes", action="store_true", help="enable add_document, add_file, delete_documents")
    a = ap.parse_args(argv)
    if a.index:
        student = None if a.student == "none" else (os.path.expanduser(a.student) if a.student else default_student())
        srv = Server(os.path.expanduser(a.index), build_from=[os.path.expanduser(p) for p in (a.build_from or [])] or None,
                     binary=a.binary, student=student)
        client: Client = srv
    else:
        client = Client(a.url or "http://127.0.0.1:7878", api_key=a.api_key, collection=a.collection)
    try:
        McpServer(client, writes=a.allow_writes).serve()
    finally:
        if a.index:
            srv.close()


if __name__ == "__main__":
    main()
