#!/usr/bin/env python3
"""SQuAD-format QA (SQuAD v1.1, XQuAD) -> BEIR directory + gold answers, for answer-quality benchmarks.

Corpus: every paragraph of the given SQuAD files (deduplicated), title = article title.
Questions: taken from --questions (any language, e.g. xquad.ru.json); the gold paragraph and the gold
answers come from --gold by question id (XQuAD ids are SQuAD dev ids), so a Russian question is asked
against the English corpus and graded against the English answers.

  python3 -I bench/qa_to_beir.py OUT --corpus squad-dev-v1.1.json squad-train-v1.1.json \
      --gold squad-dev-v1.1.json --questions xquad.ru.json [--ids-from xquad.ru.json]
Writes OUT/corpus.jsonl, OUT/queries.jsonl, OUT/qrels/test.tsv, OUT/answers.jsonl, OUT/gold_contexts.jsonl.
"""
import argparse, hashlib, json, os


def paragraphs(path):
    for art in json.load(open(path, encoding="utf-8"))["data"]:
        title = art.get("title", "").replace("_", " ")
        for p in art["paragraphs"]:
            yield title, p


def pid(text):
    return "p" + hashlib.sha1(text.strip().encode()).hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--corpus", nargs="+", required=True)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--questions", required=True)
    ap.add_argument("--ids-from", default=None)
    a = ap.parse_args()

    os.makedirs(os.path.join(a.out, "qrels"), exist_ok=True)
    seen = set()
    with open(os.path.join(a.out, "corpus.jsonl"), "w", encoding="utf-8") as f:
        for path in a.corpus:
            for title, p in paragraphs(path):
                i = pid(p["context"])
                if i not in seen:
                    seen.add(i)
                    f.write(json.dumps({"_id": i, "title": title, "text": p["context"].strip()}, ensure_ascii=False) + "\n")

    gold = {}
    for title, p in paragraphs(a.gold):
        for qa in p["qas"]:
            gold[qa["id"]] = (pid(p["context"]), title, p["context"].strip(), sorted({x["text"] for x in qa["answers"]}))
    keep = None
    if a.ids_from:
        keep = {qa["id"] for _, p in paragraphs(a.ids_from) for qa in p["qas"]}
    n = 0
    with open(os.path.join(a.out, "queries.jsonl"), "w", encoding="utf-8") as fq, \
         open(os.path.join(a.out, "qrels", "test.tsv"), "w", encoding="utf-8") as fr, \
         open(os.path.join(a.out, "answers.jsonl"), "w", encoding="utf-8") as fa, \
         open(os.path.join(a.out, "gold_contexts.jsonl"), "w", encoding="utf-8") as fg:
        fr.write("query-id\tcorpus-id\tscore\n")
        for _, p in paragraphs(a.questions):
            for qa in p["qas"]:
                qid = qa["id"]
                if qid not in gold or (keep is not None and qid not in keep):
                    continue
                g_pid, g_title, g_ctx, answers = gold[qid]
                assert g_pid in seen, "gold paragraph missing from corpus"
                fq.write(json.dumps({"_id": qid, "text": qa["question"].strip()}, ensure_ascii=False) + "\n")
                fr.write(f"{qid}\t{g_pid}\t1\n")
                fa.write(json.dumps({"qid": qid, "answers": answers}, ensure_ascii=False) + "\n")
                fg.write(json.dumps({"qid": qid, "context": f"[1] {g_title}\n{g_ctx}"}, ensure_ascii=False) + "\n")
                n += 1
    print(f"{a.out}: corpus {len(seen)} paragraphs, {n} questions")


if __name__ == "__main__":
    main()
