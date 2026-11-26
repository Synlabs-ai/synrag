# synrag Community License

Version 1.0 · 26 November 2026 · Copyright © 2026 SYNLABS LLC. All rights reserved.

## Summary — what is free and what needs a license

**Free (Community edition), for everyone** — individuals, startups, companies, governments, non-profits, including
commercial use and production:

- one synrag server per installation, up to **1,000,000 indexed chunks** (all collections together);
- all search features: BM25, the Synapse model, the reranker, document parsers, context with citations;
- REST API, collections, API keys and roles, metrics, live updates; the Python SDK, connectors and MCP server;
- using synrag as the backend of your own application, website, internal tool or service.

**A paid license is needed when you** —

| You need | License | Price |
|---|---|---|
| more than 1M chunks on a server (up to 50M) | **Production** | $99 / month or $999 / year |
| SSO (OIDC tokens), per-document access lists, audit log, encryption at rest, the cluster coordinator, or unlimited chunks | **Enterprise** | from $999 / month or $9,999 / year |
| to ship synrag (binary or models) inside a product you distribute to others | **OEM** | on request |
| to offer synrag itself as a hosted search service to third parties | **service agreement** | on request |

Licenses are signed files verified offline. When a paid license expires, synrag keeps serving searches with all security
features on and stops accepting new documents after a 30-day grace period — your data is never locked away.
Plans and a free 14-day Enterprise trial: [ai.synlabs.pro/pricing](https://ai.synlabs.pro/pricing/).

## Terms

This is not an open-source license. It covers the synrag binaries and models published in this repository's Releases and
at ai.synlabs.pro, and the contents of this repository (Python SDK, connectors, MCP server, examples, scripts, documentation).

1. **Grant.** SYNLABS LLC grants you a free, non-exclusive, non-transferable license to download, install and use the synrag
   binary and the bundled models (Synapse, reranker) — the "Software" — for any lawful purpose, including commercial use,
   subject to this license.
2. **Limits.** Without a paid license the Software runs as the Community edition: one server per installation, up to
   1,000,000 indexed chunks, without the features reserved for paid licenses (SSO, document access lists, audit log,
   encryption at rest, cluster coordinator). You may not circumvent these limits or the license mechanism.
3. **No redistribution.** You may not sell, sublicense, publish or redistribute the Software or the models, alone or as part
   of another product, or offer the Software as a standalone hosted service to third parties, without a written OEM or
   service agreement with SYNLABS LLC. Using the Software as the backend of your own application or service is allowed.
4. **Repository contents.** You may use, copy and modify the Python SDK, connectors, MCP server, examples and scripts in this
   repository to work with synrag, including inside your own applications.
5. **No reverse engineering.** You may not decompile, disassemble or modify the Software or extract model weights for use
   outside the Software, except where applicable law expressly permits it.
6. **Your data.** The Software processes data on your systems and sends nothing to SYNLABS LLC.
7. **No warranty.** THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND. TO THE EXTENT PERMITTED BY LAW,
   SYNLABS LLC IS NOT LIABLE FOR ANY DAMAGES ARISING FROM ITS USE.
8. **Termination.** This license ends automatically if you breach it. Paid licenses are governed by the
   [Terms of Service](https://ai.synlabs.pro/terms/).

Third-party notices (training data of the Synapse model): [ai.synlabs.pro/license](https://ai.synlabs.pro/license/#notices).
