#!/usr/bin/env python3
"""Optimised dense baselines: how much do ONNX Runtime, int8 and fp16 speed up the embedding models?

Same corpus texts, prefixes, max length (256) and pooling as bench/dense_beir.py. Variants:
  torch-cpu   PyTorch fp32 on CPU (the default setup of the main benchmark)
  ort-fp32    ONNX Runtime fp32 on CPU (graph optimisations on)
  ort-int8    ONNX Runtime, dynamic int8 quantisation (per-channel, uses AVX-512 VNNI)
  torch-fp16  PyTorch fp16 on GPU
Speed: docs/s on the first N FiQA documents (length-sorted batches, like sentence-transformers).
Quality: nDCG@10 on a small BEIR set with the full corpus, to check that int8 / fp16 keep quality.

  python bench/onnx_bench.py --model intfloat/multilingual-e5-small --speed-data FIQA --quality-data SCIFACT
"""
import argparse, os, sys, tempfile, time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dense_beir import PREFIX, load, evaluate  # noqa: E402

CLS_POOL = {"BAAI/bge-small-en-v1.5"}


def texts_of(corpus):
    return [((c.get("title") or "") + ". " + (c.get("text") or "")).strip(". ") for c in corpus]


class Encoder:
    def __init__(self, model, variant, tmp, threads, max_len):
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.tok = AutoTokenizer.from_pretrained(model)
        self.max_len, self.variant, self.cls = max_len, variant, model in CLS_POOL
        self.torch = torch
        if variant.startswith("torch"):
            dev = "cuda" if variant == "torch-fp16" else "cpu"
            m = AutoModel.from_pretrained(model).eval().to(dev)
            if variant == "torch-fp16":
                m = m.half()
            self.m, self.dev = m, dev
            return
        import onnxruntime as ort
        path = os.path.join(tmp, "model.onnx")
        if not os.path.exists(path):
            inner = AutoModel.from_pretrained(model).eval()
            d = self.tok(["hello world"], return_tensors="pt")
            names = ["input_ids", "attention_mask"] + (["token_type_ids"] if "token_type_ids" in d else [])

            class Wrap(torch.nn.Module):  # keyword call: transformers 5 forward() takes no positional extras
                def __init__(self, m):
                    super().__init__()
                    self.m = m

                def forward(self, *xs):
                    return self.m(**dict(zip(names, xs))).last_hidden_state

            m = Wrap(inner)
            dyn = {n: {0: "b", 1: "s"} for n in names}
            dyn["last_hidden_state"] = {0: "b", 1: "s"}
            torch.onnx.export(m, tuple(d[n] for n in names), path, input_names=names, output_names=["last_hidden_state"],
                              dynamic_axes=dyn, opset_version=17, dynamo=False)
        if variant == "ort-int8":
            from onnxruntime.quantization import QuantType, quantize_dynamic
            q = os.path.join(tmp, "model.int8.onnx")
            if not os.path.exists(q):
                quantize_dynamic(path, q, weight_type=QuantType.QInt8, per_channel=True)
            path = q
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.size_mb = os.path.getsize(path) / 1e6

    def __call__(self, texts, batch):
        order = np.argsort([-len(t) for t in texts])
        out = [None] * len(texts)
        for s in range(0, len(texts), batch):
            idx = order[s:s + batch]
            enc = self.tok([texts[i] for i in idx], padding=True, truncation=True, max_length=self.max_len,
                           return_tensors="np" if self.variant.startswith("ort") else "pt")
            if self.variant.startswith("ort"):
                h = self.sess.run(None, {k: v.astype(np.int64) for k, v in enc.items() if k in self.inputs})[0]
                mask = enc["attention_mask"].astype(np.float32)
            else:
                with self.torch.no_grad():
                    enc = {k: v.to(self.dev) for k, v in enc.items()}
                    h = self.m(**enc).last_hidden_state.float().cpu().numpy()
                mask = enc["attention_mask"].float().cpu().numpy()
            if self.cls:
                v = h[:, 0]
            else:
                v = (h * mask[..., None]).sum(1) / np.maximum(mask.sum(1, keepdims=True), 1e-9)
            v = v / np.linalg.norm(v, axis=1, keepdims=True)
            for j, i in enumerate(idx):
                out[i] = v[j]
        return np.stack(out).astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--variants", default="torch-cpu,ort-fp32,ort-int8,torch-fp16")
    ap.add_argument("--speed-data", required=True)
    ap.add_argument("--speed-docs", type=int, default=2000)
    ap.add_argument("--quality-data", required=True)
    ap.add_argument("--split", default="test")
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--threads", type=int, default=12)
    ap.add_argument("--max-len", type=int, default=256)
    a = ap.parse_args()
    import torch
    torch.set_num_threads(a.threads)
    qp, dp = PREFIX.get(a.model, ("", ""))
    sc, _, _ = load(a.speed_data, "test")
    speed_texts = [dp + t for t in texts_of(sc)[: a.speed_docs]]
    corpus, queries, qrels = load(a.quality_data, a.split)
    qs = [(q, t) for q, t in queries.items() if q in qrels]
    ids = [str(c["_id"]) for c in corpus]
    qual_texts = [dp + t for t in texts_of(corpus)]
    with tempfile.TemporaryDirectory() as tmp:
        for v in a.variants.split(","):
            enc = Encoder(a.model, v, tmp, a.threads, a.max_len)
            enc(speed_texts[:64], a.batch)  # warm-up
            if v == "torch-fp16":
                torch.cuda.synchronize()
            t0 = time.time()
            enc(speed_texts, a.batch)
            dps = len(speed_texts) / (time.time() - t0)
            D = enc(qual_texts, a.batch)
            Q = enc([qp + t for _, t in qs], a.batch)
            S = Q @ D.T
            nd, _ = evaluate(lambda i: S[i], qs, qrels, ids)
            extra = f"  onnx file {enc.size_mb:.0f} MB" if hasattr(enc, "size_mb") else ""
            print(f"opt {a.model} [{v}] speed {os.path.basename(a.speed_data.rstrip('/'))} {len(speed_texts)} docs: "
                  f"{dps:.0f} docs/s   quality {os.path.basename(a.quality_data.rstrip('/'))} nDCG@10 {nd:.4f}{extra}", flush=True)
            del enc


if __name__ == "__main__":
    main()
