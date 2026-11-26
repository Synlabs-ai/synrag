#!/usr/bin/env python3
"""Belebele (facebook/belebele, CC BY-SA 4.0) → BEIR layout for retrieval, as MTEB BelebeleRetrieval:
queries = the questions of one language, corpus = the distinct FLORES passages of that language, qrels = the
passage each question was written about. Never used to train or tune synrag (independent test set).

  python bench/belebele_beir.py OUT_DIR kaz_Cyrl uzn_Latn ...   → OUT_DIR/belebele_<lang>/{corpus,queries}.jsonl, qrels/test.tsv
"""
import hashlib, json, os, sys

from huggingface_hub import hf_hub_download


def main():
    out = sys.argv[1]
    for lang in sys.argv[2:]:
        p = hf_hub_download("facebook/belebele", f"data/{lang}.jsonl", repo_type="dataset")
        rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        d = os.path.join(out, f"belebele_{lang}")
        os.makedirs(os.path.join(d, "qrels"), exist_ok=True)
        pid = {}
        with open(os.path.join(d, "corpus.jsonl"), "w", encoding="utf-8") as c:
            for r in rows:
                t = r["flores_passage"].strip()
                if t not in pid:
                    pid[t] = "p" + hashlib.sha1(t.encode()).hexdigest()[:12]
                    c.write(json.dumps({"_id": pid[t], "title": "", "text": t}, ensure_ascii=False) + "\n")
        with open(os.path.join(d, "queries.jsonl"), "w", encoding="utf-8") as q, \
                open(os.path.join(d, "qrels", "test.tsv"), "w", encoding="utf-8") as qr:
            qr.write("query-id\tcorpus-id\tscore\n")
            for i, r in enumerate(rows):
                qid = f"q{i}"
                q.write(json.dumps({"_id": qid, "text": r["question"].strip()}, ensure_ascii=False) + "\n")
                qr.write(f"{qid}\t{pid[r['flores_passage'].strip()]}\t1\n")
        print(f"{lang}: {len(rows)} questions, {len(pid)} passages", flush=True)


if __name__ == "__main__":
    main()
