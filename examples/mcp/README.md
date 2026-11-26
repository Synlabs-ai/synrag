# synrag over MCP

1. Install the engine: `curl -fsSL https://ai.synlabs.pro/install.sh | sh` (binary + Synapse model).
2. The MCP server comes from PyPI and runs with [uv](https://docs.astral.sh/uv/): `uvx synrag-mcp` (or `pip install synrag-mcp`).
   It is listed in the official MCP Registry as `io.github.Synlabs-ai/synrag`.

- **Claude Desktop** — merge [claude_desktop_config.json](claude_desktop_config.json) into your config: the server indexes
  `/home/me/notes` on first start (`--build-from`) and serves it. Replace the paths with yours.
- **Cursor** — [cursor_mcp.json](cursor_mcp.json) as `.cursor/mcp.json`: connects to a running `synrag serve` (collection `kb`).
- **Claude Code** — `claude mcp add synrag -- uvx synrag-mcp --index ~/notes.syn --build-from ~/notes`

The server finds the installed engine (`~/.local/bin/synrag`) and the Synapse model (`~/.synrag/models`) by itself; override
with `--binary`, `--student PATH` or `--student none` (BM25 only).

Tools: `search_documents`, `get_context`, `list_collections`; `--allow-writes` adds `add_document`, `add_file`, `delete_documents`.
With API keys: `--url https://host --api-key KEY` (or `SYNRAG_API_KEY`).
