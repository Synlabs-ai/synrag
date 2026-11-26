#!/usr/bin/env python3
"""A minimal tool-using agent over your documents: synrag as the retrieval tool, any OpenAI-compatible LLM.

  # local LLM via Ollama (or vLLM / llama.cpp server / OpenAI: set --llm-url and OPENAI_API_KEY)
  python3 examples/agent_demo.py --docs ./docs --llm-url http://127.0.0.1:11434/v1 --model qwen3:8b \
      "How many days do customers have to request a refund?"

The model decides when to call `search_documents`; synrag returns only the passages that answer the question,
with [n] citations, under a token budget. No dependencies beyond the standard library.
"""
import argparse, json, os, sys, time, urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from synrag import Server  # noqa: E402

SYSTEM = ("You answer questions about the user's documents. Always call search_documents first, then answer briefly "
          "using only the returned passages and cite them as [n]. If the passages do not contain the answer, say so.")


def chat(url, model, messages, tools, key):
    body = json.dumps({"model": model, "messages": messages, "tools": tools, "temperature": 0}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    with urllib.request.urlopen(req, timeout=600) as f:
        return json.loads(f.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--docs", nargs="*", default=[], help="files / directories to index (if the index does not exist)")
    ap.add_argument("--index", default="agent_demo.syn")
    ap.add_argument("--student", help="Synapse model (multilingual semantic search)")
    ap.add_argument("--llm-url", default="http://127.0.0.1:11434/v1")
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--budget", type=int, default=1500)
    a = ap.parse_args()
    key = os.environ.get("OPENAI_API_KEY", "")
    with Server(a.index, build_from=a.docs, student=a.student) as rag:
        tools = [rag.tool()]
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": a.question}]
        for step in range(4):
            t = time.time()
            msg = chat(a.llm_url, a.model, messages, tools, key)["choices"][0]["message"]
            llm_s = time.time() - t
            calls = msg.get("tool_calls") or []
            if not calls:
                print(f"\n{msg.get('content', '').strip()}\n\n[LLM {llm_s:.1f} s]")
                return
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for c in calls:
                args = json.loads(c["function"].get("arguments") or "{}")
                args.setdefault("budget", a.budget)
                t = time.time()
                out = rag.call_tool(args)
                print(f"[tool] search_documents({args.get('query')!r}) → {len(out)} chars in {(time.time() - t) * 1e3:.1f} ms  [LLM {llm_s:.1f} s]")
                messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": out})
        print("stopped after 4 steps")


if __name__ == "__main__":
    main()
