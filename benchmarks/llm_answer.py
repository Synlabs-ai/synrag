#!/usr/bin/env python3
"""Answer quality of an LLM given the contexts a retriever hands it (stdlib only).

For every question and every context variant (synrag pack@B, naive top-k concat@B, gold paragraph,
no context) asks an OpenAI-compatible chat endpoint (llama.cpp `llama-server`, vLLM, ...) and grades the
answer against the gold answers: SQuAD exact match / token F1, plus "contains" (a gold answer appears in the
reply — robust to chatty models). Prompt tokens come from the server's `usage`, so they are real tokenizer counts.

  synrag beir DATA --split test --learn --student S.synm --set w_dense=0.5 --set w_global=0.6 \
      --dump-contexts ctx.jsonl --budgets 250,500,1000,2000
  python3 -I bench/llm_answer.py DATA ctx.jsonl --url http://127.0.0.1:8080 [--limit 500] [--workers 8]

Responses are cached in ctx.jsonl.answers.<model> so reruns only ask what is missing.
"""
import argparse, collections, hashlib, json, os, re, string, sys, time, unicodedata, urllib.request
from concurrent.futures import ThreadPoolExecutor

SYSTEM = ("You answer questions using only the provided context. Reply with the shortest exact answer "
          "(a name, number, date or short phrase) copied from the context, in the language of the context. "
          "No explanation. If the context does not contain the answer, reply: unknown")


def prompt(question, context):
    if context is None:
        return f"Question: {question}\nAnswer:"
    return f"Context:\n{context}\n\nQuestion: {question}\nAnswer:"


def norm(s):
    s = unicodedata.normalize("NFKC", s).lower()
    s = "".join(c for c in s if c not in string.punctuation and unicodedata.category(c)[0] != "P")
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    return " ".join(s.split())


def toks(s):
    n = norm(s)
    # CJK has no spaces: grade by characters
    return list(n.replace(" ", "")) if re.search(r"[぀-ヿ㐀-鿿]", n) else n.split()


def f1(pred, gold):
    p, g = toks(pred), toks(gold)
    common = collections.Counter(p) & collections.Counter(g)
    same = sum(common.values())
    if same == 0:
        return 0.0
    pr, rc = same / len(p), same / len(g)
    return 2 * pr * rc / (pr + rc)


def grade(pred, golds):
    pred = pred.strip().split("\n")[0]
    return (max(float(norm(pred) == norm(g)) for g in golds),
            max(f1(pred, g) for g in golds),
            max(float(norm(g) in norm(pred)) for g in golds if norm(g)) if any(norm(g) for g in golds) else 0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("contexts", nargs="+", help="ctx.jsonl[:label] — a label prefixes the variant names (e.g. adj)")
    ap.add_argument("--url", default=os.environ.get("LLM_URL", "http://127.0.0.1:8080"))
    ap.add_argument("--model", default="local")
    ap.add_argument("--limit", type=int, default=0, help="first N questions only")
    ap.add_argument("--sample", type=int, default=0, help="N questions chosen by id hash (stable, spread over the set)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=32)
    ap.add_argument("--reasoning", default="none", help="reasoning_effort sent to the server ('' to omit); 'none' turns off thinking (Qwen3 etc.)")
    a = ap.parse_args()

    queries = {j["_id"]: j["text"] for j in map(json.loads, open(os.path.join(a.data, "queries.jsonl"), encoding="utf-8"))}
    answers = {j["qid"]: j["answers"] for j in map(json.loads, open(os.path.join(a.data, "answers.jsonl"), encoding="utf-8"))}
    gold = {j["qid"]: j["context"] for j in map(json.loads, open(os.path.join(a.data, "gold_contexts.jsonl"), encoding="utf-8"))}
    qids = [q for q in queries if q in answers]
    if a.sample:
        qids = sorted(qids, key=lambda q: hashlib.sha1(q.encode()).hexdigest())[: a.sample]
    if a.limit:
        qids = qids[: a.limit]
    keep = set(qids)

    # (qid, variant) -> (context or None, evidence flag)
    jobs = {}
    for spec in a.contexts:
        path, _, label = spec.partition(":")
        for j in map(json.loads, open(path, encoding="utf-8")):
            if j["qid"] in keep and not (label and j["method"] == "naive"):
                jobs[(j["qid"], f'{label + "-" if label else ""}{j["method"]}@{j["budget"]}')] = (j["context"], j["evidence"])
    for q in qids:
        jobs[(q, "gold")] = (gold[q], True)
        jobs[(q, "none")] = (None, False)

    cache_path = f"{a.contexts[0].partition(':')[0]}.answers.{re.sub(r'[^A-Za-z0-9._-]', '_', a.model)}"
    cache = {}
    if os.path.exists(cache_path):
        for l in open(cache_path, encoding="utf-8"):
            j = json.loads(l)
            cache[j["key"]] = j
    out = open(cache_path, "a", encoding="utf-8")

    def ask(item):
        (q, var), (ctx, _) = item
        p = prompt(queries[q], ctx)
        key = hashlib.sha1((a.model + "\0" + SYSTEM + "\0" + p).encode()).hexdigest()
        if key in cache:
            return item[0], cache[key]
        body = {"model": a.model, "temperature": 0, "max_tokens": a.max_tokens,
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": p}]}
        if a.reasoning:
            body["reasoning_effort"] = a.reasoning
        for attempt in range(5):
            try:
                r = urllib.request.Request(a.url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                           headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(r, timeout=300) as f:
                    res = json.loads(f.read())
                break
            except Exception as e:  # server busy / restarting
                if attempt == 4:
                    raise
                time.sleep(2 + 3 * attempt)
        msg = res["choices"][0]["message"]
        rec = {"key": key, "reply": (msg.get("content") or "").strip(), "prompt_tokens": res.get("usage", {}).get("prompt_tokens", 0)}
        return item[0], rec

    t0 = time.time()
    results = {}
    todo = list(jobs.items())
    with ThreadPoolExecutor(a.workers) as ex:
        for i, (k, rec) in enumerate(ex.map(ask, todo)):
            if rec["key"] not in cache:
                cache[rec["key"]] = rec
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            results[k] = rec
            if (i + 1) % 500 == 0:
                out.flush()
                print(f"  {i + 1}/{len(todo)} asked, {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    out.close()

    agg = collections.defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0.0, 0.0])
    # per-question scores for paired statistics (bench/llm_compare.py)
    sc = open(f"{a.contexts[0].partition(':')[0]}.scores.{re.sub(r'[^A-Za-z0-9._-]', '_', a.model)}.jsonl", "w", encoding="utf-8")
    for (q, var), rec in results.items():
        em, f, c = grade(rec["reply"], answers[q])
        sc.write(json.dumps({"set": os.path.basename(a.data.rstrip("/")), "qid": q, "variant": var, "em": em, "f1": f, "contains": c, "tokens": rec["prompt_tokens"]}) + "\n")
        s = agg[var]
        s[0] += 1; s[1] += em; s[2] += f; s[3] += c; s[4] += rec["prompt_tokens"]; s[5] += jobs[(q, var)][1]

    sc.close()

    def order(v):
        m, _, b = v.partition("@")
        return ({"none": 0, "gold": 1}.get(m, 2), int(b) if b else 0, m)

    # answers are cached per prompt, so variants with identical contexts share one request

    print(f"{os.path.basename(a.data.rstrip('/'))}: {len(qids)} questions, model {a.model}")
    print(f"{'context':<12} {'EM':>6} {'F1':>6} {'contains':>9} {'prompt tok':>11} {'evidence':>9}")
    for v in sorted(agg, key=order):
        n, em, f, c, pt, ev = agg[v]
        print(f"{v:<12} {em / n:>6.3f} {f / n:>6.3f} {c / n:>9.3f} {pt / n:>11.0f} {ev / n:>9.3f}")


if __name__ == "__main__":
    main()
