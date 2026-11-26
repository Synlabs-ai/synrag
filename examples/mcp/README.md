# synrag over MCP

Install the Python package (`pip install https://ai.synlabs.pro/download/synrag-1.16.0-py3-none-any.whl`), then:

- **Claude Desktop** — merge [claude_desktop_config.json](claude_desktop_config.json) into your config: the MCP server indexes
  `~/notes` on first start (`--build-from`) and serves it. Replace the paths with yours.
- **Cursor** — [cursor_mcp.json](cursor_mcp.json) as `.cursor/mcp.json`: connects to a running `synrag serve` (collection `kb`).
- **Claude Code** — `claude mcp add synrag -- synrag-mcp --index ~/notes.syn --build-from ~/notes --student ~/.synrag/models/synapse.synm`

Tools: `search_documents`, `get_context`, `list_collections`; `--allow-writes` adds `add_document`, `add_file`, `delete_documents`.
With API keys: `--url https://host --api-key KEY` (or `SYNRAG_API_KEY`).
