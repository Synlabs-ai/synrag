# Changelog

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
