# Licensing of synrag

| What | License |
|---|---|
| **synrag engine** (the `synrag` binary) and **models** (Synapse, reranker) | **synrag Community License** — below. Not open source. |
| **Code in this repository**: Python SDK, connectors, MCP server (`python/`), examples (`examples/`), benchmark scripts (`benchmarks/`), `docker/`, `docker-compose.yml`, `install.sh` | **Apache License 2.0** — [LICENSE-APACHE-2.0.txt](LICENSE-APACHE-2.0.txt), [NOTICE](NOTICE) |
| Documentation (`README.md`, `BENCHMARKS.md`, `docs/`) | © SYNLABS MCHJ; may be quoted and linked with attribution |

The Apache-2.0 code may be used, modified and redistributed under Apache 2.0, including commercially. It does not grant any
right to the engine or the models, which are governed only by the Community License or a paid license.

---

# synrag Community License

Version 1.1 · 26 November 2026 · Copyright © 2026 SYNLABS MCHJ (SYNLABS MCHJ). All rights reserved.

## Summary — who may do what

| Use | Community (free) | Paid license needed |
|---|:---:|---|
| Personal use, learning, evaluation | ✓ | — |
| Commercial use and production | ✓ | — |
| Internal use in a company, government body or non-profit | ✓ | — |
| Backend of your own application, website, agent or SaaS product | ✓ | — |
| More than 1,000,000 chunks in total in your organization | | **Production** (per installation) or **Enterprise** |
| SSO, per-document access lists, audit log, encryption at rest, rollback detection, cluster coordinator | | **Enterprise** |
| Shipping the engine or the models inside software you distribute to others | | **OEM** agreement |
| Offering synrag itself as a hosted search service, white-label search API or resold search infrastructure | | **service agreement** |
| Reselling or sublicensing the engine or the models | — | not permitted, except under an OEM or service agreement |

Paid editions, their limits and prices are published at **[ai.synlabs.pro/pricing](https://ai.synlabs.pro/pricing/)** and governed by
the **[Terms of Service](https://ai.synlabs.pro/terms/)** and your order. A free 14-day Enterprise trial is available there.

## Definitions

- **Software** — the synrag binary and the models (Synapse, reranker) distributed by SYNLABS MCHJ.
- **Organization** — the legal entity or individual using the Software, together with its **Affiliates** (entities that
  control it, are controlled by it or are under common control with it). Contractors use the Software on the Organization's
  behalf and within its limits.
- **Installation** — one deployment of the Software serving one set of collections: a single server, or the shards and replicas
  of one cluster.
- **Chunk** — an indexed unit of text, as counted by the Software (`GET /license` reports the number in use).

## Terms

1. **Grant.** SYNLABS MCHJ grants the Organization a free, non-exclusive, non-transferable license to download, install and use the
   Software for any lawful purpose, including commercial use and production, subject to this license.
2. **Community limits.** Without a paid license the Organization may index up to **1,000,000 chunks in total across all its
   Installations**, without the features reserved for paid licenses (SSO, per-document access lists, audit log, encryption at
   rest, rollback detection, cluster coordinator). Splitting documents, collections or Installations, or spreading them over
   Affiliates, in order to stay under this limit is not permitted. The Organization may not circumvent the limits or the license
   mechanism.
3. **Your own products.** Using the Software as the backend of the Organization's own applications, websites, agents and SaaS
   products, including ones the Organization's customers use, is permitted. Offering the Software's search itself as a product —
   a hosted search engine, a white-label search API or resold search infrastructure — requires a service agreement.
4. **No redistribution.** The Organization may not sell, sublicense, publish or distribute the Software or the models, alone or as
   part of another product, without an OEM agreement with SYNLABS MCHJ.
5. **No reverse engineering.** The Organization may not decompile, disassemble or modify the Software, or extract model weights
   for use outside the Software, except where applicable law expressly permits it.
6. **Paid licenses.** Paid licenses are delivered as signed license files that state their edition, limits, features and term.
   A Production license covers the number of Installations it states; an Enterprise license covers the Organization. After the end
   of a paid term the Software keeps working fully for 30 days, then serves searches without accepting new documents for 90 days,
   and then stops serving until the license is renewed. Exporting data (`synrag export`) remains possible at all times, with or
   without a license — your data is never locked away.
7. **Your data.** The Software processes data on the Organization's systems and sends nothing to SYNLABS MCHJ: no telemetry,
   no activation server.
8. **No warranty.** THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND. TO THE EXTENT PERMITTED BY LAW, SYNLABS MCHJ
   IS NOT LIABLE FOR ANY DAMAGES ARISING FROM ITS USE. Warranties for paid licenses are set out in the Terms of Service.
9. **Termination.** This license ends automatically if the Organization breaches it.

Third-party notices (training data of the Synapse model): [ai.synlabs.pro/license](https://ai.synlabs.pro/license/#notices).
Questions: [info@synlabs.pro](mailto:info@synlabs.pro).
