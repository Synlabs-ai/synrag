#!/usr/bin/env python3
"""HTTP-to-HTTP search benchmark: the same Python client against `synrag serve` and Elasticsearch.

Both servers are queried over HTTP with the same queries; the client measures single-client latency (p50/p95/p99),
throughput with N concurrent clients and nDCG@10 from the returned document ids (sanity check that the server
returns what the in-process evaluation measured).

  synrag serve fiqa.syn --student synapse.synm --set w_global=0.6 &        # index from: synrag beir DATA --save-index fiqa.syn
  python3 bench/http_bench.py DATA test --target synrag --url http://127.0.0.1:7878
  python3 bench/es_beir.py DATA test                                         # builds index beir-<name>
  python3 bench/http_bench.py DATA test --target es --url http://127.0.0.1:9200 [--keepalive]
"""
import argparse, http.client, json, math, os, threading, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor


def ndcg10(ranked, rels):
    # a document counts once (its first position), as in the standard evaluation (pytrec_eval / BEIR)
    seen = set()
    ranked = [d for d in ranked if not (d in seen or seen.add(d))]
    dcg = sum((2 ** rels.get(d, 0) - 1) / math.log2(i + 2) for i, d in enumerate(ranked[:10]))
    ideal = sorted((r for r in rels.values() if r > 0), reverse=True)[:10]
    idcg = sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("split")
    ap.add_argument("--target", choices=["synrag", "es"], required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--clients", type=int, default=12)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--keepalive", action="store_true", help="persistent connection per client thread")
    ap.add_argument("--api-key", default=None, help="synrag: Authorization: Bearer <key>")
    ap.add_argument("--collection", default=None, help="synrag: /c/<name>/search instead of /search")
    a = ap.parse_args()
    name = os.path.basename(a.data.rstrip("/"))
    queries = {}
    for l in open(os.path.join(a.data, "queries.jsonl"), encoding="utf-8"):
        if l.strip():
            j = json.loads(l)
            queries[str(j["_id"])] = j["text"]
    qrels = {}
    for i, l in enumerate(open(os.path.join(a.data, "qrels", f"{a.split}.tsv"), encoding="utf-8")):
        f = l.rstrip("\n").split("\t")
        if i == 0 and "query" in f[0]:
            continue
        if len(f) >= 3:
            qrels.setdefault(f[0], {})[f[1]] = int(f[2])
    qs = [(q, t) for q, t in queries.items() if q in qrels]
    u = urllib.parse.urlparse(a.url)
    local = threading.local()

    def conn():
        if not hasattr(local, "c"):
            local.c = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
        return local.c

    def search(q):
        if a.target == "synrag":
            path = (f"/c/{a.collection}" if a.collection else "") + f"/search?k={a.k}&q={urllib.parse.quote(q)}"
            hdr = {"Authorization": f"Bearer {a.api_key}"} if a.api_key else {}
            if a.keepalive:
                c = conn()
                c.request("GET", path, headers=hdr)
                data = c.getresponse().read()
            else:
                with urllib.request.urlopen(urllib.request.Request(a.url + path, headers=hdr), timeout=60) as f:
                    data = f.read()
            return [h["source"] for h in json.loads(data)["hits"]]
        body = json.dumps({"size": a.k, "_source": False,
                           "query": {"multi_match": {"query": q, "type": "best_fields", "fields": ["title", "text"], "tie_breaker": 0.5}}})
        path = f"/beir-{name}/_search"
        if a.keepalive:
            c = conn()
            c.request("POST", path, body, {"Content-Type": "application/json"})
            r = c.getresponse()
            data = r.read()
        else:
            r = urllib.request.Request(a.url + path, data=body.encode(), method="POST", headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(r, timeout=60) as f:
                data = f.read()
        return [h["_id"] for h in json.loads(data)["hits"]["hits"]]

    for _, q in qs[:30]:
        search(q)
    lat, nd = [], 0.0
    for qid, q in qs:
        t = time.perf_counter()
        ranked = search(q)
        lat.append((time.perf_counter() - t) * 1e3)
        nd += ndcg10(ranked, qrels[qid])
    t = time.perf_counter()
    with ThreadPoolExecutor(a.clients) as ex:
        list(ex.map(lambda x: search(x[1]), qs * 3))
    qps = 3 * len(qs) / (time.perf_counter() - t)
    lat.sort()
    p = lambda x: lat[int((len(lat) - 1) * x)]
    mode = " keep-alive" if a.keepalive else ""
    print(f"http {a.target}{mode} {name}/{a.split}: queries {len(qs)}  nDCG@10 {nd/len(qs):.4f}  "
          f"latency p50 {p(0.5):.2f} ms p95 {p(0.95):.2f} ms p99 {p(0.99):.2f} ms  {qps:.0f} q/s ({a.clients} clients)", flush=True)


if __name__ == "__main__":
    main()
