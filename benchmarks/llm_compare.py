#!/usr/bin/env python3
"""Paired comparison of context variants from llm_answer.py score files, with bootstrap confidence intervals.

  python3 -I bench/llm_compare.py scores1.jsonl scores2.jsonl ... --pairs pack@250:naive@500,pack@500:naive@500

For each pair A:B prints, per set and pooled over all sets, the mean per-question difference A−B of F1 / EM
and real prompt tokens, with a 95 % paired bootstrap interval (questions resampled, 2000 rounds), plus the
share of questions where A is better / worse. A difference whose interval contains 0 is not established.
"""
import argparse, collections, json, random


def boot(diffs, rounds=2000, seed=7):
    rnd = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(diffs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(rounds))
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scores", nargs="+")
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--metric", default="f1", choices=["f1", "em", "contains"])
    a = ap.parse_args()
    s = collections.defaultdict(dict)  # (set, qid) -> variant -> record
    for path in a.scores:
        for l in open(path, encoding="utf-8"):
            r = json.loads(l)
            s[(r["set"], r["qid"])][r["variant"]] = r
    sets = sorted({k[0] for k in s})
    for pair in a.pairs.split(","):
        va, vb = pair.split(":")
        print(f"== {va} − {vb}  ({a.metric})")
        print(f"{'set':<14} {'n':>5} {'Δ' + a.metric:>8} {'95% CI':>18} {'A better':>9} {'B better':>9} {'tokens A/B':>12}")
        rows = []
        for st in sets + ["POOLED"]:
            keys = [k for k in s if (st == "POOLED" or k[0] == st) and va in s[k] and vb in s[k]]
            if not keys:
                continue
            d = [s[k][va][a.metric] - s[k][vb][a.metric] for k in keys]
            lo, hi = boot(d)
            ta = sum(s[k][va]["tokens"] for k in keys) / len(keys)
            tb = sum(s[k][vb]["tokens"] for k in keys) / len(keys)
            better = sum(x > 1e-9 for x in d) / len(d)
            worse = sum(x < -1e-9 for x in d) / len(d)
            print(f"{st:<14} {len(d):>5} {sum(d) / len(d):>+8.3f} [{lo:+.3f}, {hi:+.3f}] {better:>9.2f} {worse:>9.2f} {ta:>6.0f}/{tb:<5.0f}")


if __name__ == "__main__":
    main()
