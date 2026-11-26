# Reproducing the benchmarks

All numbers in [BENCHMARKS.md](../BENCHMARKS.md) come from these scripts plus the `synrag beir` command of the binary.
Datasets: BEIR (SciFact, NFCorpus, FiQA, SciDocs, ArguAna, TREC-COVID, Quora, MS MARCO), MLQA, MQA, Belebele — public downloads.

```bash
M=~/.synrag/models
# synrag on a BEIR-format directory (corpus.jsonl, queries.jsonl, qrels/test.tsv)
synrag beir DATA --split test --student $M/synapse.synm --set w_global=0.6 --stats            # fast
synrag beir DATA --split test --student $M/synapse.synm --set w_global=0.6 --rerank $M/rerank.synr
synrag beir DATA --split test --learn --student $M/synapse.synm --set w_dense=0.5 --set w_global=0.6   # full

python3 es_beir.py DATA test [--analyzer russian]                      # Elasticsearch 8.15 in Docker
python3 dense_beir.py DATA test --model intfloat/multilingual-e5-small --device cuda   # embedding models
python3 onnx_bench.py --model intfloat/multilingual-e5-small --speed-data FIQA --quality-data SCIFACT   # ONNX int8 / fp16
python3 m2v_beir.py DATA test --model minishlab/potion-multilingual-128M  # Model2Vec (Python)
(cd tantivy_m2v && RUSTFLAGS="-C target-cpu=native" cargo build --release)
tantivy_m2v/target/release/tantivy_m2v DATA test --model minishlab/potion-multilingual-128M --lang ar   # Tantivy + Model2Vec-RS
python3 hf_beir.py scidocs DATA --splits test                          # download extra BEIR sets
python3 belebele_beir.py OUT kaz_Cyrl                                  # Belebele as a retrieval task
python3 qa_to_beir.py ...                                              # MLQA / MQA to BEIR format

# HTTP against HTTP
synrag beir DATA --split test --student $M/synapse.synm --set w_global=0.6 --save-index d.syn
synrag serve d.syn --student $M/synapse.synm --set w_global=0.6 &
python3 http_bench.py DATA test --target synrag --url http://127.0.0.1:7878 [--keepalive]
python3 http_bench.py DATA test --target es --keepalive

# LLM answer quality and prompt tokens
synrag beir DATA --split test --student $M/synapse.synm --dump-contexts ctx.jsonl --baselines
python3 llm_answer.py DATA ctx.jsonl --url http://127.0.0.1:11434 --model qwen3-8b --sample 300
python3 llm_compare.py scores*.jsonl --pairs pack@250:naive@500
```

The scripts use the Python standard library, except the competitor runs (sentence-transformers, onnxruntime, model2vec;
Docker for Elasticsearch) — see each script's header. Hardware and settings: see [BENCHMARKS.md](../BENCHMARKS.md).
