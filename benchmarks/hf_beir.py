#!/usr/bin/env python3
"""Download a BEIR dataset from the HuggingFace mirror (BeIR/<name> parquet + BeIR/<name>-qrels) into the
plain BEIR layout used by `synrag beir`: corpus.jsonl, queries.jsonl, qrels/<split>.tsv.

  python bench/hf_beir.py msmarco OUT_DIR [--splits dev]
"""
import argparse, json, os

import pyarrow.parquet as pq
from huggingface_hub import hf_hub_download


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("out")
    ap.add_argument("--splits", default="dev,test")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "qrels"), exist_ok=True)
    for kind in ("corpus", "queries"):
        p = hf_hub_download(f"BeIR/{a.name}", f"{kind}/{kind}-00000-of-00001.parquet", repo_type="dataset")
        f = pq.ParquetFile(p)
        n = 0
        with open(os.path.join(a.out, f"{kind}.jsonl"), "w", encoding="utf-8") as out:
            for batch in f.iter_batches(batch_size=100_000):
                cols = batch.to_pydict()
                for i in range(len(cols["_id"])):
                    row = {"_id": str(cols["_id"][i]), "text": cols["text"][i] or ""}
                    if kind == "corpus":
                        row["title"] = cols.get("title", [""] * len(cols["_id"]))[i] or ""
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    n += 1
        print(f"{kind}: {n}", flush=True)
    for split in a.splits.split(","):
        try:
            p = hf_hub_download(f"BeIR/{a.name}-qrels", f"{split}.tsv", repo_type="dataset")
        except Exception as e:  # noqa: BLE001
            print(f"qrels {split}: not available ({e.__class__.__name__})")
            continue
        with open(p, encoding="utf-8") as src, open(os.path.join(a.out, "qrels", f"{split}.tsv"), "w", encoding="utf-8") as dst:
            dst.write(src.read())
        print(f"qrels {split}: ok", flush=True)


if __name__ == "__main__":
    main()
