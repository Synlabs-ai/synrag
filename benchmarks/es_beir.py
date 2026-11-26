#!/usr/bin/env python3
"""Elasticsearch BM25 baseline on BEIR, same machine and same metrics as `synrag beir`.

Setup as in the BEIR paper: `english` analyzer on title + text, multi_match best_fields (tie_breaker 0.5).
Measures bulk indexing time (until searchable), single-thread query latency (p50/p95), parallel
throughput and nDCG@10 / Recall@100 with the formulas used by synrag.

  docker run -d --name es-bench -p 127.0.0.1:9200:9200 -e discovery.type=single-node \
      -e xpack.security.enabled=false -e ES_JAVA_OPTS="-Xms4g -Xmx4g" \
      docker.elastic.co/elasticsearch/elasticsearch:8.15.3
  python3 bench/es_beir.py ~/synspace/eval/beir/scifact test
"""
import json, math, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

ES = os.environ.get("ES", "http://127.0.0.1:9200")


def req(method, path, body=None, ndjson=False):
    data = None
    if body is not None:
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    r = urllib.request.Request(ES + path, data=data, method=method,
                               headers={"Content-Type": "application/x-ndjson" if ndjson else "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=600) as f:
            return json.loads(f.read() or b"{}")
    except urllib.error.HTTPError as e:
        if method == "DELETE":
            return {}
        raise RuntimeError(e.read()[:300])


def ndcg10(ranked, rels):
    dcg = sum(rels.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked[:10]) if rels.get(d, 0) > 0)
    ideal = sorted([r for r in rels.values() if r > 0], reverse=True)[:10]
    idcg = sum(r / math.log2(i + 2) for i, r in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0


def main():
    d, split = sys.argv[1], sys.argv[2]  # optional: --dump-run FILE, --analyzer NAME (default english)
    analyzer = sys.argv[sys.argv.index("--analyzer") + 1] if "--analyzer" in sys.argv else "english"
    name = os.path.basename(d.rstrip("/"))
    corpus = [json.loads(l) for l in open(os.path.join(d, "corpus.jsonl"), encoding="utf-8") if l.strip()]
    queries = {}
    for l in open(os.path.join(d, "queries.jsonl"), encoding="utf-8"):
        if l.strip():
            j = json.loads(l)
            queries[str(j["_id"])] = j["text"]
    qrels = {}
    for i, l in enumerate(open(os.path.join(d, "qrels", f"{split}.tsv"), encoding="utf-8")):
        f = l.rstrip("\n").split("\t")
        if i == 0 and "query" in f[0]:
            continue
        if len(f) >= 3:
            qrels.setdefault(f[0], {})[f[1]] = int(f[2])
    qs = [(q, t) for q, t in queries.items() if q in qrels]

    idx = f"beir-{name}".lower()  # ES index names must be lowercase
    # benchmark box may be nearly full: don't let disk watermarks flip the index to read-only
    req("PUT", "/_cluster/settings", {"persistent": {"cluster.routing.allocation.disk.threshold_enabled": False}})
    req("DELETE", f"/{idx}")
    req("PUT", f"/{idx}", {
        "settings": {"number_of_shards": 1, "number_of_replicas": 0, "refresh_interval": "-1"},
        "mappings": {"properties": {"title": {"type": "text", "analyzer": analyzer},
                                    "text": {"type": "text", "analyzer": analyzer}}},
    })
    t0 = time.time()
    for s in range(0, len(corpus), 2000):
        lines = []
        for c in corpus[s:s + 2000]:
            lines.append(json.dumps({"index": {"_index": idx, "_id": str(c["_id"])}}))
            lines.append(json.dumps({"title": c.get("title") or "", "text": c.get("text") or ""}))
        r = req("POST", "/_bulk", "\n".join(lines) + "\n", ndjson=True)
        if r.get("errors"):
            bad = next(i for i in r["items"] if i["index"].get("error"))
            raise RuntimeError(f"bulk errors: {bad['index']['error']}")
    req("POST", f"/{idx}/_refresh")
    index_s = time.time() - t0
    size = req("GET", f"/{idx}/_stats/store")["indices"][idx]["total"]["store"]["size_in_bytes"]

    def search_scored(q, k=100):
        body = {"size": k, "_source": False,
                "query": {"multi_match": {"query": q, "type": "best_fields", "fields": ["title", "text"], "tie_breaker": 0.5}}}
        return [(h["_id"], h["_score"]) for h in req("POST", f"/{idx}/_search", body)["hits"]["hits"]]

    def search(q, k=100):
        return [d for d, _ in search_scored(q, k)]

    for _, q in qs[:20]:
        search(q)
    lat, nd, rc = [], 0.0, 0.0
    for qid, q in qs:
        t = time.time()
        ranked = search(q)
        lat.append((time.time() - t) * 1e3)
        rels = qrels[qid]
        nd += ndcg10(ranked, rels)
        nrel = max(1, sum(1 for r in rels.values() if r > 0))
        rc += sum(1 for x in ranked if rels.get(x, 0) > 0) / nrel
    t = time.time()
    with ThreadPoolExecutor(12) as ex:
        list(ex.map(lambda x: search(x[1], 10), qs))
    qps = len(qs) / (time.time() - t)
    if "--dump-run" in sys.argv:
        # top-100 BM25 scores per query, for hybrid fusion with dense baselines (bench/dense_beir.py --es-run)
        out = sys.argv[sys.argv.index("--dump-run") + 1]
        json.dump({qid: dict(search_scored(q)) for qid, q in qs}, open(out, "w"))
    lat.sort()
    p = lambda x: lat[int((len(lat) - 1) * x)]
    n = len(qs)
    print(f"elasticsearch {name}/{split}: docs {len(corpus)} queries {n}  nDCG@10 {nd/n:.4f}  Recall@100 {rc/n:.4f}  "
          f"index {index_s:.2f}s  on-disk {size/1e6:.1f} MB  latency p50 {p(0.5):.2f} ms p95 {p(0.95):.2f} ms  {qps:.0f} q/s (12 clients)", flush=True)


if __name__ == "__main__":
    main()
