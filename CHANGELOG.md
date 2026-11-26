# Changelog

## 1.16.0 — 26 November 2026

- `synrag export <index.syn> [-o docs.jsonl]`: every document with its text and access list, in the `POST /add` format —
  works at any time, with or without a license.
- Licensing: Community limit counted per organization; Production licenses state the number of installations; after a paid
  term ends — 30 days fully working, 90 days read-only, then serving stops until renewal (export keeps working).
- A server without a license refuses collections that contain documents with access lists.
- Python SDK, connectors, MCP server, examples and scripts are now Apache-2.0; the engine and models stay under the
  synrag Community License.

## 1.15.0 — 26 November 2026

First public release.

- Hybrid retrieval: BM25 (analyzer for any language, stemmers for English, Russian, Arabic, Hindi) + Synapse embeddings
  (21.3M parameters, 129 languages, CPU) + contextual reranker.
- Parsers: PDF, DOCX, XLSX, PPTX, ODF, HTML, Markdown, CSV, JSON, ZIP; OCR hook.
- Compact context with `[n]` citations under a token budget.
- HTTP server: collections, API keys and roles, live updates with a crash-safe journal, Prometheus metrics.
- Enterprise (licensed): SSO (OIDC), per-document ACLs, audit log with external checkpoints, encryption at rest,
  rollback detection, sharded and replicated cluster, Helm chart.
- Editions: free Community edition (one server, 1M chunks); licenses verified offline.
- Python SDK, connectors (S3, Confluence, SharePoint, Google Drive, SQL, folders), MCP server.
