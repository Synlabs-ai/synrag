#!/usr/bin/env python3
"""Push a BEIR corpus into a running synrag server (or cluster coordinator) through POST /add.

  python3 bench/load_http.py DATA --url http://127.0.0.1:7878 [--collection kb] [--api-key K] [--acl-groups 10]

--acl-groups N: every document gets one ACL group `group:g<i>` (i = stable hash of the id mod N), to measure
the cost of document-level access control.
"""
import argparse, hashlib, json, os, time, urllib.request


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("--url", required=True)
    ap.add_argument("--collection", default=None)
    ap.add_argument("--api-key", default=None)
    ap.add_argument("--acl-groups", type=int, default=0)
    ap.add_argument("--batch", type=int, default=500)
    a = ap.parse_args()
    path = (f"/c/{a.collection}" if a.collection else "") + "/add"
    hdr = {"Content-Type": "application/json"}
    if a.api_key:
        hdr["Authorization"] = f"Bearer {a.api_key}"
    docs, n, t = [], 0, time.time()

    def flush():
        req = urllib.request.Request(a.url + path, data=json.dumps({"docs": docs}).encode(), method="POST", headers=hdr)
        with urllib.request.urlopen(req, timeout=600) as f:
            f.read()
        docs.clear()

    for line in open(os.path.join(a.data, "corpus.jsonl"), encoding="utf-8"):
        c = json.loads(line)
        d = {"source": str(c["_id"]), "title": c.get("title") or "", "text": c.get("text") or ""}
        if a.acl_groups:
            g = int(hashlib.sha256(d["source"].encode()).hexdigest(), 16) % a.acl_groups
            d["acl"] = [f"group:g{g}"]
        docs.append(d)
        n += 1
        if len(docs) >= a.batch:
            flush()
    if docs:
        flush()
    print(f"loaded {n} documents in {time.time() - t:.1f} s", flush=True)


if __name__ == "__main__":
    main()
