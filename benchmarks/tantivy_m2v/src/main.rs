//! Competitor stand: Tantivy (BM25, language analyzers, in-RAM index) + Model2Vec-RS (static embeddings, Rust)
//! + hybrid min-max fusion — measured on BEIR-format data the same way as `synrag beir` and bench/dense_beir.py.
//!
//!   tantivy_m2v DATA SPLIT --model DIR --lang en|de|ar|zh|hi|other [--w 0.6] [--int8] [--tok simple|ws]
//!
//! Prints: cold start → searchable (read + BM25 index + model load + corpus encoding), encoding docs/s,
//! nDCG@10 / Recall@100 for BM25, dense and hybrid, single-query hybrid latency p50, peak RSS, index size.
use std::collections::HashMap;
use std::time::Instant;

use model2vec_rs::model::StaticModel;
use tantivy::collector::TopDocs;
use tantivy::query::{BooleanQuery, Occur, Query, QueryParser, TermQuery};
use tantivy::schema::{IndexRecordOption, Schema, TextFieldIndexing, TextOptions, FAST};
use tantivy::tokenizer::{
    Language, LowerCaser, NgramTokenizer, RemoveLongFilter, SimpleTokenizer, Stemmer, StopWordFilter, TextAnalyzer,
    WhitespaceTokenizer,
};
use tantivy::{doc, Index, TantivyDocument, Term};

fn arg<'a>(a: &'a [String], k: &str) -> Option<&'a str> {
    a.iter().position(|x| x == k).and_then(|i| a.get(i + 1)).map(|s| s.as_str())
}

fn read_jsonl(p: &std::path::Path) -> Vec<serde_json::Value> {
    std::fs::read_to_string(p)
        .unwrap_or_else(|e| panic!("{}: {e}", p.display()))
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| serde_json::from_str(l).unwrap())
        .collect()
}

fn ndcg10(ranked: &[usize], rels: &HashMap<usize, i64>) -> f64 {
    let dcg: f64 = ranked.iter().take(10).enumerate().map(|(i, d)| *rels.get(d).unwrap_or(&0) as f64 / ((i + 2) as f64).log2()).sum();
    let mut ideal: Vec<i64> = rels.values().cloned().filter(|&r| r > 0).collect();
    ideal.sort_by(|a, b| b.cmp(a));
    let idcg: f64 = ideal.iter().take(10).enumerate().map(|(i, &r)| r as f64 / ((i + 2) as f64).log2()).sum();
    if idcg > 0.0 { dcg / idcg } else { 0.0 }
}

fn recall100(ranked: &[usize], rels: &HashMap<usize, i64>) -> f64 {
    let n = rels.values().filter(|&&r| r > 0).count().max(1);
    ranked.iter().take(100).filter(|d| rels.get(d).map_or(false, |&r| r > 0)).count() as f64 / n as f64
}

fn peak_rss_mb() -> f64 {
    let s = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    s.lines().find(|l| l.starts_with("VmHWM")).and_then(|l| l.split_whitespace().nth(1)).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0) / 1e3
}

/// 8 independent accumulators so the compiler vectorises the exact dense scan
fn dot(a: &[f32], b: &[f32]) -> f32 {
    let mut acc = [0f32; 8];
    let (ca, cb) = (a.chunks_exact(8), b.chunks_exact(8));
    let (ra, rb) = (ca.remainder(), cb.remainder());
    for (x, y) in ca.zip(cb) {
        for k in 0..8 {
            acc[k] += x[k] * y[k];
        }
    }
    acc.iter().sum::<f32>() + ra.iter().zip(rb).map(|(x, y)| x * y).sum::<f32>()
}

fn top_k(scores: &[(usize, f32)], k: usize) -> Vec<usize> {
    let mut v = scores.to_vec();
    v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());
    v.into_iter().take(k).map(|x| x.0).collect()
}

fn main() -> tantivy::Result<()> {
    let a: Vec<String> = std::env::args().collect();
    let dir = std::path::PathBuf::from(&a[1]);
    let split = &a[2];
    let model_dir = arg(&a, "--model").expect("--model DIR");
    let lang = arg(&a, "--lang").unwrap_or("en");
    let w: f32 = arg(&a, "--w").unwrap_or("0.6").parse().unwrap();
    let tok = arg(&a, "--tok").unwrap_or("simple");
    let one_field = !a.iter().any(|x| x == "--two-fields");

    let t_cold = Instant::now();
    // ---- read
    let corpus = read_jsonl(&dir.join("corpus.jsonl"));
    let queries = read_jsonl(&dir.join("queries.jsonl"));
    let ids: Vec<String> = corpus.iter().map(|c| c["_id"].as_str().map(String::from).unwrap_or_else(|| c["_id"].to_string())).collect();
    let titles: Vec<String> = corpus.iter().map(|c| c["title"].as_str().unwrap_or("").to_string()).collect();
    let bodies: Vec<String> = corpus.iter().map(|c| c["text"].as_str().unwrap_or("").to_string()).collect();
    let pos: HashMap<&str, usize> = ids.iter().enumerate().map(|(i, s)| (s.as_str(), i)).collect();
    let t_read = t_cold.elapsed().as_secs_f64();

    // ---- BM25 index (Tantivy, in RAM, language analyzer)
    let t = Instant::now();
    let analyzer = {
        let b = match (lang, tok) {
            ("zh", _) => TextAnalyzer::builder(NgramTokenizer::new(1, 2, false).unwrap()).dynamic(),
            (_, "ws") => TextAnalyzer::builder(WhitespaceTokenizer::default()).dynamic(),
            _ => TextAnalyzer::builder(SimpleTokenizer::default()).dynamic(),
        };
        let b = b.filter_dynamic(RemoveLongFilter::limit(40)).filter_dynamic(LowerCaser);
        let stem = match lang {
            "en" => Some(Language::English),
            "de" => Some(Language::German),
            "ar" => Some(Language::Arabic),
            "ru" => Some(Language::Russian),
            "es" => Some(Language::Spanish),
            "tr" => Some(Language::Turkish),
            _ => None,
        };
        // stop words (where Tantivy ships a list) before stemming, like Elasticsearch's language analyzers
        let b = match stem.and_then(StopWordFilter::new) {
            Some(f) if !a.iter().any(|x| x == "--no-stop") => b.filter_dynamic(f),
            _ => b,
        };
        match stem {
            Some(l) => b.filter_dynamic(Stemmer::new(l)).build(),
            None => b.build(),
        }
    };
    let mut sb = Schema::builder();
    let topt = TextOptions::default()
        .set_indexing_options(TextFieldIndexing::default().set_tokenizer("lang").set_index_option(IndexRecordOption::WithFreqsAndPositions));
    let f_title = sb.add_text_field("title", topt.clone());
    let f_body = sb.add_text_field("body", topt);
    let f_idx = sb.add_u64_field("idx", FAST);
    let index = Index::create_in_ram(sb.build());
    index.tokenizers().register("lang", analyzer);
    let mut writer = index.writer_with_num_threads::<TantivyDocument>(12, 12 * 100_000_000)?;
    for i in 0..corpus.len() {
        if one_field {
            // one field "title. text" (the text the embedding models see)
            let all = if titles[i].is_empty() { bodies[i].clone() } else { format!("{}. {}", titles[i], bodies[i]) };
            writer.add_document(doc!(f_body => all, f_idx => i as u64))?;
        } else {
            writer.add_document(doc!(f_title => titles[i].as_str(), f_body => bodies[i].as_str(), f_idx => i as u64))?;
        }
    }
    writer.commit()?;
    let reader = index.reader()?;
    let searcher = reader.searcher();
    let idx_cols: Vec<_> = searcher.segment_readers().iter().map(|s| s.fast_fields().u64("idx").unwrap()).collect();
    let bm25_s = t.elapsed().as_secs_f64();
    let index_mb = searcher.space_usage().map(|u| u.total().get_bytes() as f64 / 1e6).unwrap_or(0.0);
    let qp = QueryParser::for_index(&index, if one_field { vec![f_body] } else { vec![f_title, f_body] });

    // ---- Model2Vec-RS: load + encode corpus (rayon, all cores)
    let t = Instant::now();
    let mut model = StaticModel::from_pretrained(model_dir, None, Some(true), None).expect("model");
    if a.iter().any(|x| x == "--int8") {
        model = model.quantize_int8();
    }
    let load_s = t.elapsed().as_secs_f64();
    let texts: Vec<String> = (0..corpus.len())
        .map(|i| if titles[i].is_empty() { bodies[i].clone() } else { format!("{}. {}", titles[i], bodies[i]) })
        .collect();
    let t = Instant::now();
    let dvec = model.encode_flat_with_args(&texts, Some(256), Some(true));
    let enc_s = t.elapsed().as_secs_f64();
    let dim = model.dim();
    let ready_s = t_cold.elapsed().as_secs_f64();

    // ---- queries
    let mut qrels: HashMap<String, HashMap<usize, i64>> = HashMap::new();
    for (n, l) in std::fs::read_to_string(dir.join("qrels").join(format!("{split}.tsv"))).unwrap().lines().enumerate() {
        let f: Vec<&str> = l.split('\t').collect();
        if n == 0 && f[0].contains("query") || f.len() < 3 {
            continue;
        }
        if let Some(&d) = pos.get(f[1]) {
            qrels.entry(f[0].to_string()).or_default().insert(d, f[2].trim().parse().unwrap_or(0));
        }
    }
    let qs: Vec<(String, String)> = queries
        .iter()
        .filter_map(|q| {
            let id = q["_id"].as_str().map(String::from).unwrap_or_else(|| q["_id"].to_string());
            qrels.contains_key(&id).then(|| (id, q["text"].as_str().unwrap_or("").to_string()))
        })
        .collect();
    let (mut nb, mut nd, mut nh, mut rb, mut rd, mut rh) = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    let mut lat = Vec::with_capacity(qs.len());
    for (qid, q) in &qs {
        let t = Instant::now();
        // BM25 top-100
        // OR of the analysed query tokens (like an Elasticsearch `match` query); the query parser would turn a
        // multi-token word (Chinese without spaces, n-grams) into a phrase query
        let query: Box<dyn Query> = if one_field {
            let mut ana = index.tokenizer_for_field(f_body)?;
            let mut ts = ana.token_stream(q);
            let mut clauses: Vec<(Occur, Box<dyn Query>)> = Vec::new();
            while ts.advance() {
                let t = Term::from_field_text(f_body, &ts.token().text);
                clauses.push((Occur::Should, Box::new(TermQuery::new(t, IndexRecordOption::WithFreqs))));
            }
            Box::new(BooleanQuery::new(clauses))
        } else {
            qp.parse_query_lenient(q).0
        };
        let top = searcher.search(&query, &TopDocs::with_limit(100).order_by_score())?;
        let bm: Vec<(usize, f32)> = top
            .iter()
            .map(|(s, addr)| (idx_cols[addr.segment_ord as usize].first(addr.doc_id).unwrap() as usize, *s))
            .collect();
        // dense, exact over all documents
        let qv = model.encode_single(q);
        let dense: Vec<f32> = dvec.chunks_exact(dim).map(|d| dot(d, &qv)).collect();
        // hybrid: BM25 / max + w * min-max(dense)  (as in bench/dense_beir.py --es-run)
        let bmax = bm.iter().map(|x| x.1).fold(0.0f32, f32::max);
        let (dmin, dmax) = dense.iter().fold((f32::MAX, f32::MIN), |(lo, hi), &v| (lo.min(v), hi.max(v)));
        let mut h: Vec<f32> = dense.iter().map(|&v| w * (v - dmin) / (dmax - dmin + 1e-9)).collect();
        if bmax > 0.0 {
            for &(d, s) in &bm {
                h[d] += s / bmax;
            }
        }
        let hy: Vec<(usize, f32)> = h.into_iter().enumerate().collect();
        let hr = top_k(&hy, 100);
        lat.push(t.elapsed().as_secs_f64() * 1e3);
        let rels = &qrels[qid];
        let br: Vec<usize> = bm.iter().map(|x| x.0).collect();
        let dr = top_k(&dense.iter().cloned().enumerate().collect::<Vec<_>>(), 100);
        nb += ndcg10(&br, rels);
        rb += recall100(&br, rels);
        nd += ndcg10(&dr, rels);
        rd += recall100(&dr, rels);
        nh += ndcg10(&hr, rels);
        rh += recall100(&hr, rels);
    }
    lat.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let n = qs.len().max(1) as f64;
    let name = dir.file_name().unwrap().to_string_lossy();
    println!(
        "tantivy+m2v {name}/{split} [{lang}{}]: docs {}  ready (cold start → searchable) {:.2} s = read {:.2} + bm25 index {:.2} + model load {:.2} + encode {:.2} ({:.0} docs/s)  \
         index {:.1} MB  vectors f32 {:.1} MB  RSS {:.0} MB",
        if a.iter().any(|x| x == "--int8") { ",int8" } else { "" },
        corpus.len(), ready_s, t_read, bm25_s, load_s, enc_s, corpus.len() as f64 / enc_s, index_mb, dvec.len() as f64 * 4.0 / 1e6, peak_rss_mb()
    );
    println!(
        "  nDCG@10 bm25 {:.4} dense {:.4} hybrid {:.4}   Recall@100 bm25 {:.4} dense {:.4} hybrid {:.4}   hybrid query p50 {:.2} ms",
        nb / n, nd / n, nh / n, rb / n, rd / n, rh / n, lat[lat.len() / 2]
    );
    Ok(())
}
