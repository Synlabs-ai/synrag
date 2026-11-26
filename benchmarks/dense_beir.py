#!/usr/bin/env python3
"""Dense-embedding baselines on BEIR-format data, measured the same way as `synrag beir`.

Cold start → searchable: model load (from local cache) + encoding the whole corpus (+ L2 normalise; exact
search = brute-force dot product, i.e. a FAISS IndexFlatIP). Reports nDCG@10 / Recall@100 with the formulas
used by synrag, single-query latency (encode + search), docs/s, peak RAM / GPU memory, vector index size.
Optional hybrid with an Elasticsearch BM25 run (min-max fusion, as synrag fuses its channels).

  python bench/dense_beir.py DATA test --model intfloat/multilingual-e5-small --device cuda [--es-run es.run.json]
  CPU timing on a large corpus: --cpu-sample 5000 encodes only that many documents and projects the time.
"""
import argparse, json, math, os, resource, sys, time

import numpy as np

# query / document prefixes each model was trained with
PREFIX = {
    "intfloat/multilingual-e5-small": ("query: ", "passage: "),
    "intfloat/multilingual-e5-base": ("query: ", "passage: "),
    "BAAI/bge-small-en-v1.5": ("Represent this sentence for searching relevant passages: ", ""),
    "BAAI/bge-m3": ("", ""),
    "sentence-transformers/all-MiniLM-L6-v2": ("", ""),
    "google/embeddinggemma-2": ("task: search result | query: ", "title: none | text: "),
}


def ndcg10(ranked, rels):
    dcg = sum(rels.get(d, 0) / math.log2(i + 2) for i, d in enumerate(ranked[:10]) if rels.get(d, 0) > 0)
    ideal = sorted([r for r in rels.values() if r > 0], reverse=True)[:10]
    idcg = sum(r / math.log2(i + 2) for i, r in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0


def load(d, split):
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
    return corpus, queries, qrels


def evaluate(scores_fn, qs, qrels, ids):
    nd = rc = 0.0
    for qi, (qid, _) in enumerate(qs):
        s = scores_fn(qi)
        top = np.argpartition(-s, min(100, len(s) - 1))[:100]
        top = top[np.argsort(-s[top])]
        ranked = [ids[i] for i in top]
        rels = qrels[qid]
        nd += ndcg10(ranked, rels)
        nrel = max(1, sum(1 for r in rels.values() if r > 0))
        rc += sum(1 for x in ranked if rels.get(x, 0) > 0) / nrel
    return nd / len(qs), rc / len(qs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("split")
    ap.add_argument("--model", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--max-len", type=int, default=256)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--cpu-sample", type=int, default=0)
    ap.add_argument("--es-run", default=None, help="JSON {qid: {doc: score}} from bench/es_beir.py --dump-run")
    a = ap.parse_args()

    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(a.threads)
    name = os.path.basename(a.data.rstrip("/"))
    corpus, queries, qrels = load(a.data, a.split)
    qs = [(q, t) for q, t in queries.items() if q in qrels]
    ids = [str(c["_id"]) for c in corpus]
    texts = [((c.get("title") or "") + ". " + (c.get("text") or "")).strip(". ") for c in corpus]
    qp, dp = PREFIX.get(a.model, ("", ""))

    t0 = time.time()
    m = SentenceTransformer(a.model, device=a.device)
    m.max_seq_length = a.max_len
    load_s = time.time() - t0
    params = sum(p.numel() for p in m.parameters())
    if a.device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    enc_texts = texts if not a.cpu_sample else texts[: a.cpu_sample]
    t0 = time.time()
    D = m.encode([dp + t for t in enc_texts], batch_size=a.batch, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
    enc_s = time.time() - t0
    dps = len(enc_texts) / enc_s
    projected = a.cpu_sample and a.cpu_sample < len(texts)
    full_enc_s = len(texts) / dps
    gpu_mb = torch.cuda.max_memory_allocated() / 1e6 if a.device == "cuda" else 0.0
    line = (f"dense {a.model} [{a.device}] {name}/{a.split}: docs {len(texts)} params {params / 1e6:.1f}M dim {D.shape[1]}  "
            f"load {load_s:.1f}s  encode {full_enc_s:.1f}s{' (projected from ' + str(len(enc_texts)) + ' docs)' if projected else ''} "
            f"= {dps:.0f} docs/s  vectors f32 {len(texts) * D.shape[1] * 4 / 1e6:.1f} MB  gpu peak {gpu_mb:.0f} MB")
    if projected:
        print(line + f"  RSS {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3:.0f} MB", flush=True)
        return

    # queries: single-query latency (encode + exact search), then quality
    lat = []
    Q = []
    for _, t in qs:
        t1 = time.time()
        qv = m.encode([qp + t], normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)[0]
        s = D @ qv
        np.argpartition(-s, min(100, len(s) - 1))[:100]
        lat.append((time.time() - t1) * 1e3)
        Q.append(qv)
    Q = np.stack(Q)
    S = Q @ D.T
    nd, rc = evaluate(lambda i: S[i], qs, qrels, ids)
    lat.sort()
    p50 = lat[len(lat) // 2]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3
    print(line + f"  nDCG@10 {nd:.4f}  Recall@100 {rc:.4f}  query p50 {p50:.2f} ms  RSS {rss:.0f} MB", flush=True)

    if a.es_run:
        run = json.load(open(a.es_run))
        pos = {d: i for i, d in enumerate(ids)}

        def hybrid(i, w=0.6):
            qid = qs[i][0]
            bm = np.zeros(len(ids), dtype=np.float32)
            for d, sc in run.get(qid, {}).items():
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
