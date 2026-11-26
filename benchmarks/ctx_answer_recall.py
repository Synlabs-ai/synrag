#!/usr/bin/env python3
"""Answer recall of dumped contexts: does the context an agent receives contain a gold answer string?
A cheap, LLM-free proxy for answer quality (an LLM cannot answer from a context that lacks the answer).

  python3 -I bench/ctx_answer_recall.py DATA ctx.jsonl [--half dev|test]

--half splits questions deterministically by id (sha1 parity) so settings can be tuned on one half
and reported on the other.
"""
import argparse, collections, hashlib, json, os, re, unicodedata


def norm(s):
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"\s+", " ", s).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("contexts", nargs="+")
    ap.add_argument("--half", choices=["dev", "test"])
    a = ap.parse_args()
    answers = {j["qid"]: [norm(x) for x in j["answers"] if x.strip()]
               for j in map(json.loads, open(os.path.join(a.data, "answers.jsonl"), encoding="utf-8"))}

    def keep(q):
        if not a.half:
            return True
        odd = int(hashlib.sha1(q.encode()).hexdigest(), 16) & 1
        return (a.half == "dev") == (odd == 0)

    for path in a.contexts:
        agg = collections.defaultdict(lambda: [0, 0, 0, 0])
        for j in map(json.loads, open(path, encoding="utf-8")):
            q = j["qid"]
            if q not in answers or not keep(q):
                continue
            ctx = norm(j["context"])
            s = agg[(j["method"], j["budget"])]
            s[0] += 1
            s[1] += any(x in ctx for x in answers[q])
            s[2] += j["tokens"]
            s[3] += j["evidence"]
        print(f"== {path}" + (f" [{a.half}]" if a.half else ""))
        print(f"{'context':<12} {'answer in ctx':>13} {'gold doc in ctx':>15} {'tokens':>7}")
        for (m, b), (n, hit, tok, ev) in sorted(agg.items(), key=lambda x: (x[0][1], x[0][0])):
            print(f"{m + '@' + str(b):<12} {hit / n:>13.3f} {ev / n:>15.3f} {tok / n:>7.0f}")


if __name__ == "__main__":
    main()
