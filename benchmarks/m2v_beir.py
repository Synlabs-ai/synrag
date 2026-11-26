#!/usr/bin/env python3
"""Model2Vec static embeddings (the closest open competitor to Synapse on CPU speed), measured like dense_beir.py.

Cold start → searchable = model load + encoding the corpus on CPU; exact search; nDCG@10 / Recall@100 with the same
formulas; optional hybrid with an Elasticsearch BM25 run (min-max, w 0.6).

  python bench/m2v_beir.py DATA test --model minishlab/potion-multilingual-128M [--es-run es.run.json]
"""
import argparse, os, resource, sys, time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dense_beir import load, evaluate  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("split")
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-len", type=int, default=256)
    ap.add_argument("--es-run", default=None)
    a = ap.parse_args()
    from model2vec import StaticModel
    name = os.path.basename(a.data.rstrip("/"))
    corpus, queries, qrels = load(a.data, a.split)
    qs = [(q, t) for q, t in queries.items() if q in qrels]
    ids = [str(c["_id"]) for c in corpus]
    texts = [((c.get("title") or "") + ". " + (c.get("text") or "")).strip(". ") for c in corpus]
    t0 = time.time()
    m = StaticModel.from_pretrained(a.model)
    load_s = time.time() - t0
    t0 = time.time()
    D = m.encode(texts, max_length=a.max_len, batch_size=1024, show_progress_bar=False)
    enc_s = time.time() - t0
    D = D / np.maximum(np.linalg.norm(D, axis=1, keepdims=True), 1e-9)
    lat = []
    Q = []
    for _, t in qs:
        t1 = time.time()
        qv = m.encode([t], max_length=a.max_len, show_progress_bar=False)[0]
        qv = qv / max(np.linalg.norm(qv), 1e-9)
        s = D @ qv
        np.argpartition(-s, min(100, len(s) - 1))[:100]
        lat.append((time.time() - t1) * 1e3)
        Q.append(qv)
    Q = np.stack(Q)
    S = Q @ D.T
    nd, rc = evaluate(lambda i: S[i], qs, qrels, ids)
    lat.sort()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3
    print(f"m2v {a.model} [cpu] {name}/{a.split}: docs {len(texts)} dim {D.shape[1]}  load {load_s:.1f}s  encode {enc_s:.1f}s "
          f"= {len(texts) / enc_s:.0f} docs/s  nDCG@10 {nd:.4f}  Recall@100 {rc:.4f}  query p50 {lat[len(lat) // 2]:.2f} ms  "
          f"RSS {rss:.0f} MB", flush=True)
    if a.es_run:
        import json
        run = json.load(open(a.es_run))
        pos = {d: i for i, d in enumerate(ids)}

        def hybrid(i, w=0.6):
            bm = np.zeros(len(ids), dtype=np.float32)
            for d, sc in run.get(qs[i][0], {}).items():
                if d in pos:
                    bm[pos[d]] = sc
            bm = bm / bm.max() if bm.max() > 0 else bm
            dn = S[i]
            dn = (dn - dn.min()) / (dn.max() - dn.min() + 1e-9)
            return bm + w * dn
        hnd, hrc = evaluate(hybrid, qs, qrels, ids)
        print(f"hybrid ES-BM25 + {a.model} {name}/{a.split}: nDCG@10 {hnd:.4f}  Recall@100 {hrc:.4f}", flush=True)


if __name__ == "__main__":
    main()
