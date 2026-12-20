"""Frozen Phase 3C query manifest construction, brute-force prefix, and source-span audit."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Mapping, Sequence

import pyarrow.parquet as pq

from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    build_candidate_set,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import (
    PassageRecord,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    RetrievalPipelineConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    compute_document_digest,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CandidateBindingError,
    sha256_text,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import (
    QuestionQuery,
    retrieve_top_k,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.tokenizer import tokenize
from experiments.beyond_global_auroc.e4r_dev.retrieval.validation import (
    BruteForceBM25Reference,
)
from .sharded_index import (
    GlobalHitDebugInfo,
    ResourceBudget,
    build_sharded_bm25_index,
    load_sharded_index,
)
from .wikitext_stream import (
    PINNED_CONFIG,
    PINNED_REVISION,
    StreamAccounting,
    assemble_article_body_text,
    classify_wikitext_line,
    iter_streamed_articles,
)

ORDINARY_ENGINEERING_QUERIES: tuple[tuple[str, str], ...] = (
    ("ord_01", "How do hurricanes form over warm water?"),
    ("ord_02", "What causes seasonal changes in daylight?"),
    ("ord_03", "How did early railways change passenger travel?"),
    ("ord_04", "What instruments are used in a string quartet?"),
    ("ord_05", "How does a solar eclipse occur?"),
    ("ord_06", "Why do migratory birds travel long distances?"),
    ("ord_07", "What role do wetlands play in flood control?"),
    ("ord_08", "How are volcanic islands formed?"),
    ("ord_09", "What materials were used to build medieval castles?"),
    ("ord_10", "How are Olympic host cities selected?"),
    ("ord_11", "What is the difference between a comet and an asteroid?"),
    ("ord_12", "How do coral reefs support marine life?"),
)

REAL_EDGE_QUERIES: tuple[tuple[str, str], ...] = (
    ("edge_empty", ""),
    ("edge_punct_only", "!!! --- ??? ..."),
    ("edge_oov_only", "zxqvunmappedterm99123 nonvocabtoken88412"),
    ("edge_repeat_term", "hurricane hurricane hurricane storm"),
    ("edge_unicode_nfkc", "Café naïve ﬁnance Straße"),
    ("edge_punct_split", "alpha-beta_gamma/delta (railway-system)"),
)


def summarize_latencies(samples_ms: Sequence[float]) -> dict[str, float]:
    """Compute non-additive summary latency stats without summing percentiles."""
    ordered = sorted(float(x) for x in samples_ms)
    n = len(ordered)
    if n == 0:
        return {"count": 0.0, "min_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}

    p95_idx = min(n - 1, max(0, int(math.ceil(0.95 * n)) - 1))
    return {
        "count": float(n),
        "min_ms": ordered[0],
        "median_ms": statistics.median(ordered),
        "p95_ms": ordered[p95_idx],
        "max_ms": ordered[-1],
    }


def collect_prefix_until_passages(
    parquet_paths: Sequence[Path],
    *,
    target_passages: int,
    config: RetrievalPipelineConfig,
) -> tuple[list[Any], int, StreamAccounting]:
    """Read complete WikiText articles until estimated passages >= target_passages."""
    accounting = StreamAccounting(files_verified=[])
    selected = []
    acc_passages = 0
    win = config.segmentation.window_words
    stride = config.segmentation.stride_words
    for art in iter_streamed_articles(
        parquet_paths, accounting=accounting, corpus_id=PINNED_CONFIG, source_revision=PINNED_REVISION
    ):
        selected.append(art)
        if art.word_count <= win:
            acc_passages += 1
        else:
            acc_passages += 1 + ((art.word_count - win + stride - 1) // stride)
        if acc_passages >= target_passages:
            break
    return selected, acc_passages, accounting


def verify_prefix_exhaustive_brute_force(
    parquet_paths: Sequence[Path],
    *,
    prefix_dir: Path,
    target_passages: int = 10_000,
    config: RetrievalPipelineConfig | None = None,
) -> dict[str, Any]:
    """Compare sharded index vs Phase 3B monolithic index and exhaustive brute force."""
    cfg = config or RetrievalPipelineConfig()
    articles, est_passages, prefix_acc = collect_prefix_until_passages(
        parquet_paths, target_passages=target_passages, config=cfg
    )
    budget = ResourceBudget.freeze(prefix_dir)
    build_stats = build_sharded_bm25_index(
        articles,
        output_dir=prefix_dir,
        max_passages_per_shard=2_500,  # force >=4 shards on 10k prefix to test cross-shard merging!
        config=cfg,
        budget=budget,
    )

    # Reconstruct in-memory PassageRecords directly from prefix SQLite (10k fits cleanly ~30 MB).
    conn = sqlite3.connect(prefix_dir / "passages.sqlite")
    rows = conn.execute(
        "SELECT passage_id, doc_id, doc_title, chunk_index, word_start, word_end, "
        "word_count, char_start, char_end, is_short_document, is_final_fragment, "
        "exact_dedup_sha256, passage_digest, text FROM passages"
    ).fetchall()
    conn.close()

    passage_records: list[PassageRecord] = []
    for row in rows:
        txt = str(row[13])
        passage_records.append(
            PassageRecord(
                passage_id=str(row[0]),
                corpus_id=PINNED_CONFIG,
                source_revision=PINNED_REVISION,
                doc_id=str(row[1]),
                doc_title=str(row[2]),
                chunk_index=int(row[3]),
                word_start=int(row[4]),
                word_end=int(row[5]),
                word_count=int(row[6]),
                char_start=int(row[7]),
                char_end=int(row[8]),
                text=txt,
                normalized_tokens=tokenize(txt, cfg.tokenization),
                exact_dedup_sha256=str(row[11]),
                is_short_document=bool(row[9]),
                is_final_fragment=bool(row[10]),
                passage_digest=str(row[12]),
            )
        )

    mono_index = BM25Index.build(
        passage_records,
        corpus_id=PINNED_CONFIG,
        source_revision=PINNED_REVISION,
        corpus_digest=str(build_stats["corpus_digest"]),
        config=cfg,
    )
    bf_ref = BruteForceBM25Reference.from_passages(mono_index.passages, cfg)

    # Construct 24 deterministic fixed queries on the 10k prefix:
    # rare/known terms from first 12 eligible prefix articles + common multi-term + tie + ord subset
    eligible = [a for a in articles if a.word_count >= 30 and a.title.strip()]
    eligible.sort(key=lambda a: (sha256_text(a.doc_id), a.doc_id))
    prefix_queries: list[QuestionQuery] = []
    for idx, art in enumerate(eligible[:10]):
        prefix_queries.append(
            QuestionQuery(f"pfx_title_{idx:02d}", art.title)
        )
        toks = tokenize(art.text, cfg.tokenization)
        prefix_queries.append(
            QuestionQuery(f"pfx_first8_{idx:02d}", " ".join(toks[:8]))
        )
    prefix_queries.extend(
        [
            QuestionQuery("pfx_multi_01", "the united states government and army"),
            QuestionQuery("pfx_multi_02", "railway passenger travel history"),
            QuestionQuery("pfx_repeat_01", "music music festival album"),
            QuestionQuery("pfx_common_01", "water island sea"),
        ]
    )

    atol = cfg.bm25.score_atol
    max_score_diff_vs_bf = 0.0
    max_score_diff_vs_mono = 0.0
    top50_id_mismatches = 0
    top4_id_mismatches = 0
    rank1_mismatches = 0
    nontrivial_queries = 0

    with load_sharded_index(prefix_dir, verify_integrity=True) as sidx:
        for q in prefix_queries:
            q_toks = tokenize(q.question_text, cfg.tokenization)
            sharded_dbg = sidx.retrieve_with_diagnostics(q)
            mono_ret = retrieve_top_k(mono_index, q, top_k=cfg.candidates.retrieval_depth)
            mono_cset = build_candidate_set(mono_ret, cfg.candidates)
            bf_top50 = bf_ref.rank_query_tokens(
                q_toks, top_k=cfg.candidates.retrieval_depth
            )

            s_ids = [h.passage_id for h in sharded_dbg.retrieval.hits]
            s_scores = [h.bm25_score for h in sharded_dbg.retrieval.hits]
            m_ids = [h.passage_id for h in mono_ret.hits]
            m_scores = [h.bm25_score for h in mono_ret.hits]
            bf_ids = [pid for pid, _ in bf_top50]
            bf_scores = [sc for _, sc in bf_top50]

            if s_ids:
                nontrivial_queries += 1

            if s_ids != bf_ids or s_ids != m_ids:
                top50_id_mismatches += 1
            for a, b in zip(s_scores, bf_scores, strict=True):
                max_score_diff_vs_bf = max(max_score_diff_vs_bf, abs(a - b))
            for a, b in zip(s_scores, m_scores, strict=True):
                max_score_diff_vs_mono = max(max_score_diff_vs_mono, abs(a - b))

            sc4 = [c.passage_id for c in sharded_dbg.candidate_set.candidates]
            mc4 = [c.passage_id for c in mono_cset.candidates]
            if sc4 != mc4:
                top4_id_mismatches += 1
            if (
                sharded_dbg.candidate_set.rank_one_baseline_passage_id
                != mono_cset.rank_one_baseline_passage_id
            ):
                rank1_mismatches += 1

    return {
        "evidence_classification": "REAL_CORPUS_ENGINEERING_PREFIX_ONLY",
        "scope_warning": "Prefix check only; NOT full 851k-passage brute-force parity.",
        "target_passages": target_passages,
        "estimated_passages": est_passages,
        "build_stats": build_stats,
        "prefix_accounting": prefix_acc.to_dict(),
        "queries_evaluated": len(prefix_queries),
        "nontrivial_positive_hit_queries": nontrivial_queries,
        "atol": atol,
        "max_score_diff_vs_brute_force": max_score_diff_vs_bf,
        "max_score_diff_vs_monolithic_phase3b": max_score_diff_vs_mono,
        "top50_id_mismatches": top50_id_mismatches,
        "top4_candidate_id_mismatches": top4_id_mismatches,
        "rank_one_mismatches": rank1_mismatches,
        "exhaustive_prefix_parity_pass": (
            nontrivial_queries >= 20
            and top50_id_mismatches == 0
            and top4_id_mismatches == 0
            and rank1_mismatches == 0
            and max_score_diff_vs_bf <= atol
            and max_score_diff_vs_mono <= atol
        ),
    }


def build_frozen_query_manifest(
    *,
    passages_db_path: Path,
    config: RetrievalPipelineConfig,
    known_source_count: int = 128,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    """Select canonical 128 known-source diagnostics + edge + ordinary queries."""
    conn = sqlite3.connect(
        f"{passages_db_path.resolve().as_uri()}?mode=ro", uri=True
    )
    eligible_rows = conn.execute(
        "SELECT doc_id, title, start_file, start_row, word_count "
        "FROM articles WHERE word_count >= 30 AND TRIM(title) != ''"
    ).fetchall()
    scored_ids = sorted(
        eligible_rows,
        key=lambda r: (sha256_text(str(r[0])), str(r[0])),
    )[:known_source_count]

    manifest_entries: list[dict[str, Any]] = []
    sealed_origins: dict[str, dict[str, str]] = {}

    for qid, qtext in REAL_EDGE_QUERIES:
        manifest_entries.append(
            {
                "query_set": "real_index_edge_cases",
                "question_id": qid,
                "question_text": qtext,
            }
        )

    for idx, (doc_id, title, _, _, _) in enumerate(scored_ids):
        doc_id_s = str(doc_id)
        title_s = str(title)
        chunks = conn.execute(
            "SELECT text FROM passages WHERE doc_id = ? ORDER BY chunk_index ASC LIMIT 1",
            (doc_id_s,),
        ).fetchall()
        first_chunk_txt = str(chunks[0][0]) if chunks else ""
        norm_toks = tokenize(first_chunk_txt, config.tokenization)
        prefix8_text = " ".join(norm_toks[:8])

        qid_title = f"ks_title_{idx:03d}"
        qid_p8 = f"ks_p8_{idx:03d}"
        manifest_entries.append(
            {
                "query_set": "known_source_title",
                "question_id": qid_title,
                "question_text": title_s,
            }
        )
        manifest_entries.append(
            {
                "query_set": "known_source_prefix8",
                "question_id": qid_p8,
                "question_text": prefix8_text,
            }
        )
        sealed_origins[qid_title] = {
            "expected_doc_id": doc_id_s,
            "construction": "title",
        }
        sealed_origins[qid_p8] = {
            "expected_doc_id": doc_id_s,
            "construction": "prefix8",
        }

    conn.close()

    for qid, qtext in ORDINARY_ENGINEERING_QUERIES:
        manifest_entries.append(
            {
                "query_set": "ordinary_12",
                "question_id": qid,
                "question_text": qtext,
            }
        )

    return manifest_entries, sealed_origins


def verify_hits_against_raw_parquet(
    *,
    parquet_paths: Sequence[Path],
    passages_db_path: Path,
    doc_ids_needed: set[str],
    returned_passages_to_verify: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Verify every returned passage resolves byte-for-byte back to raw Parquet spans."""
    if not returned_passages_to_verify:
        return {
            "unique_passages_checked": 0,
            "unique_articles_checked": 0,
            "span_mismatches": 0,
            "digest_mismatches": 0,
            "all_spans_verified": True,
        }

    conn = sqlite3.connect(
        f"{passages_db_path.resolve().as_uri()}?mode=ro", uri=True
    )
    art_rows: list[tuple[Any, ...]] = []
    sorted_dids = sorted(doc_ids_needed)
    for idx in range(0, len(sorted_dids), 800):
        chunk = sorted_dids[idx : idx + 800]
        placeholders = ",".join("?" for _ in chunk)
        art_rows.extend(
            conn.execute(
                f"SELECT doc_id, corpus_id, source_revision, title, start_file, "
                f"start_row, end_file, end_row, doc_digest FROM articles "
                f"WHERE doc_id IN ({placeholders})",
                tuple(chunk),
            ).fetchall()
        )
    conn.close()

    spans_by_coord: dict[tuple[int, int], dict[str, Any]] = {}
    for row in art_rows:
        info = {
            "doc_id": str(row[0]),
            "corpus_id": str(row[1]),
            "source_revision": str(row[2]),
            "title": str(row[3]),
            "start_file": int(row[4]),
            "start_row": int(row[5]),
            "end_file": int(row[6]),
            "end_row": int(row[7]),
            "doc_digest": str(row[8]),
        }
        spans_by_coord[(info["start_file"], info["start_row"])] = info

    passages_by_doc: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for pid, meta in returned_passages_to_verify.items():
        passages_by_doc.setdefault(str(meta["doc_id"]), []).append((pid, meta))

    span_mismatches = 0
    digest_mismatches = 0
    verified_passages = 0

    def _verify_closed_article(info: dict[str, Any], lines: list[str]) -> None:
        nonlocal span_mismatches, digest_mismatches, verified_passages
        did = info["doc_id"]
        raw_body = assemble_article_body_text(lines)
        expected_doc_digest = compute_document_digest(
            corpus_id=info["corpus_id"],
            source_revision=info["source_revision"],
            doc_id=did,
            title=info["title"],
            text=raw_body,
        )
        if expected_doc_digest != info["doc_digest"]:
            digest_mismatches += 1
        for pid, meta in passages_by_doc.get(did, ()):
            verified_passages += 1
            char_s = int(meta["char_start"])
            char_e = int(meta["char_end"])
            raw_slice = raw_body[char_s:char_e]
            if raw_slice != meta["text"]:
                span_mismatches += 1
            expected_p_digest = sha256_text(
                f"{pid}\0{info['doc_digest']}\0{raw_slice}"
            )
            if expected_p_digest != meta["passage_digest"]:
                digest_mismatches += 1

    # Single sequential scan verifying each needed article immediately upon close.
    active: dict[str, Any] | None = None
    active_lines: list[str] = []

    for f_idx, ppath in enumerate(parquet_paths):
        pf = pq.ParquetFile(ppath)
        row_offset = 0
        for rg in range(pf.num_row_groups):
            rows = pf.read_row_group(rg, columns=["text"]).column("text").to_pylist()
            for local_idx, raw_val in enumerate(rows):
                r_idx = row_offset + local_idx
                raw_str = "" if raw_val is None else str(raw_val)
                if active is not None:
                    kind, _ = classify_wikitext_line(raw_str)
                    if kind == "top_heading":
                        _verify_closed_article(active, active_lines)
                        active = None
                        active_lines = []
                    else:
                        active_lines.append(raw_str)
                        if (
                            f_idx == active["end_file"]
                            and r_idx == active["end_row"]
                        ):
                            _verify_closed_article(active, active_lines)
                            active = None
                            active_lines = []
                            continue
                starter = spans_by_coord.get((f_idx, r_idx))
                if starter is not None:
                    active = starter
                    active_lines = []
            row_offset += len(rows)
    if active is not None:
        _verify_closed_article(active, active_lines)

    missing_verifications = len(returned_passages_to_verify) - verified_passages
    span_mismatches += max(0, missing_verifications)

    return {
        "unique_passages_checked": len(returned_passages_to_verify),
        "unique_articles_checked": len(doc_ids_needed),
        "span_mismatches": span_mismatches,
        "digest_mismatches": digest_mismatches,
        "all_spans_verified": (span_mismatches == 0 and digest_mismatches == 0),
    }


def _run_queries_in_subprocess(
    *,
    repo_root: Path,
    index_dir: Path,
    query_manifest_path: Path,
    out_json_path: Path,
) -> dict[str, Any]:
    snippet = "\n".join(
        [
            "import json, psutil, sys",
            "from pathlib import Path",
            "from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import load_sharded_index",
            "from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery",
            "proc = psutil.Process()",
            "base_rss = proc.memory_info().rss",
            "manifest = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))",
            "results = {}",
            "peak_rss = base_rss",
            "with load_sharded_index(sys.argv[1], verify_integrity=True) as idx:",
            "    for item in manifest:",
            "        q = QuestionQuery(item['question_id'], item['question_text'])",
            "        dbg = idx.retrieve_with_diagnostics(q)",
            "        peak_rss = max(peak_rss, proc.memory_info().rss)",
            "        results[item['question_id']] = {",
            "            'top50_ids': [h.passage_id for h in dbg.retrieval.hits],",
            "            'top50_scores': [h.bm25_score for h in dbg.retrieval.hits],",
            "            'cand_ids': [c.passage_id for c in dbg.candidate_set.candidates],",
            "            'digest': dbg.candidate_set.candidate_set_digest,",
            "        }",
            "peak_rss = max(peak_rss, proc.memory_info().rss)",
            "payload = {",
            "    'baseline_rss_bytes': base_rss,",
            "    'peak_rss_bytes': peak_rss,",
            "    'peak_rss_delta_bytes': peak_rss - base_rss,",
            "    'results': results,",
            "}",
            "Path(sys.argv[3]).write_text(json.dumps(payload, sort_keys=True), encoding='utf-8')",
        ]
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            snippet,
            str(index_dir),
            str(query_manifest_path),
            str(out_json_path),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise CandidateBindingError(
            f"fresh child process verification failed (exit {proc.returncode}): "
            f"{proc.stderr}"
        )
    return json.loads(out_json_path.read_text(encoding="utf-8"))


def evaluate_full_index_suite(
    *,
    repo_root: Path,
    parquet_paths: Sequence[Path],
    index_dir: Path,
    output_dir: Path,
    manifest_entries: Sequence[dict[str, Any]],
    sealed_origins: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run all frozen queries across reload & fresh process + verify raw source spans."""
    query_manifest_path = output_dir / "logs" / "query_manifest.json"
    query_manifest_path.parent.mkdir(parents=True, exist_ok=True)
    query_manifest_path.write_text(
        json.dumps(list(manifest_entries), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # Cold-start timing on freshly loaded index (first query prior to warmups).
    t_open0 = time.perf_counter()
    cold_idx = load_sharded_index(index_dir, verify_integrity=True)
    t_open1 = time.perf_counter()
    first_item = next(
        m for m in manifest_entries if m["query_set"] == "ordinary_12"
    )
    cold_dbg = cold_idx.retrieve_with_diagnostics(
        QuestionQuery(first_item["question_id"], first_item["question_text"])
    )
    cold_query_ret_ms = cold_dbg.retrieval_only_ms
    cold_query_e2e_ms = cold_dbg.end_to_end_ms
    cold_idx.close()

    # Main warm pass after warmup queries
    primary_results: dict[str, GlobalHitDebugInfo] = {}
    returned_passages_meta: dict[str, dict[str, Any]] = {}
    doc_ids_needed: set[str] = set()

    with load_sharded_index(index_dir, verify_integrity=True) as sidx:
        # 3 deterministic warmups outside measured latency pool
        for w_idx in range(3):
            w_item = manifest_entries[min(w_idx, len(manifest_entries) - 1)]
            _ = sidx.retrieve_with_diagnostics(
                QuestionQuery(w_item["question_id"], w_item["question_text"])
            )

        for item in manifest_entries:
            q = QuestionQuery(item["question_id"], item["question_text"])
            dbg = sidx.retrieve_with_diagnostics(q)
            primary_results[item["question_id"]] = dbg
            for hit in dbg.retrieval.hits:
                doc_ids_needed.add(hit.doc_id)

        # Fetch char_start/char_end once for source-span verification
        if returned_passages_meta is not None and primary_results:
            all_pids = sorted(
                {
                    hit.passage_id
                    for dbg in primary_results.values()
                    for hit in dbg.retrieval.hits
                }
            )
            conn = sqlite3.connect(
                f"{(index_dir / 'passages.sqlite').resolve().as_uri()}?mode=ro",
                uri=True,
            )
            for idx in range(0, len(all_pids), 800):
                chunk = all_pids[idx : idx + 800]
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT passage_id, doc_id, char_start, char_end, passage_digest, text "
                    f"FROM passages WHERE passage_id IN ({ph})",
                    tuple(chunk),
                ).fetchall()
                for row in rows:
                    returned_passages_meta[str(row[0])] = {
                        "doc_id": str(row[1]),
                        "char_start": int(row[2]),
                        "char_end": int(row[3]),
                        "passage_digest": str(row[4]),
                        "text": str(row[5]),
                    }
            conn.close()

    # Reload verification pass
    reload_id_mismatches = 0
    reload_max_score_diff = 0.0
    with load_sharded_index(index_dir, verify_integrity=True) as sidx_reload:
        for item in manifest_entries:
            qid = item["question_id"]
            dbg_r = sidx_reload.retrieve_with_diagnostics(
                QuestionQuery(qid, item["question_text"])
            )
            dbg_p = primary_results[qid]
            if (
                [c.passage_id for c in dbg_r.candidate_set.candidates]
                != [c.passage_id for c in dbg_p.candidate_set.candidates]
                or [h.passage_id for h in dbg_r.retrieval.hits]
                != [h.passage_id for h in dbg_p.retrieval.hits]
                or dbg_r.candidate_set.candidate_set_digest
                != dbg_p.candidate_set.candidate_set_digest
            ):
                reload_id_mismatches += 1
            for ha, hb in zip(
                dbg_r.retrieval.hits, dbg_p.retrieval.hits, strict=True
            ):
                reload_max_score_diff = max(
                    reload_max_score_diff, abs(ha.bm25_score - hb.bm25_score)
                )

    # Fresh child subprocess verification pass
    with tempfile.TemporaryDirectory(prefix="e4r_phase3c_sub_") as tmp_dir:
        child_json = Path(tmp_dir) / "child_parity.json"
        child_payload = _run_queries_in_subprocess(
            repo_root=repo_root,
            index_dir=index_dir,
            query_manifest_path=query_manifest_path,
            out_json_path=child_json,
        )

    child_id_mismatches = 0
    child_max_score_diff = 0.0
    child_results = child_payload["results"]

    span_report = verify_hits_against_raw_parquet(
        parquet_paths=parquet_paths,
        passages_db_path=index_dir / "passages.sqlite",
        doc_ids_needed=doc_ids_needed,
        returned_passages_to_verify=returned_passages_meta,
    )

    coverage_rows: list[dict[str, Any]] = []
    missing_hist: dict[str, int] = {"0": 0, "1": 0, "2": 0, "3": 0, "4": 0}
    ret_latencies: list[float] = []
    e2e_latencies: list[float] = []

    ties_at_1 = 0
    ties_at_4 = 0
    ties_at_50 = 0
    rank1_retained_count = 0
    nonempty_count = 0
    total_exact_dups = 0
    total_near_dups = 0
    total_overlaps_retained = 0
    same_article_multi_queries = 0

    ks_stats = {
        "title": {"total": 0, "hit_at_1": 0, "hit_at_4": 0, "hit_at_50": 0},
        "prefix8": {"total": 0, "hit_at_1": 0, "hit_at_4": 0, "hit_at_50": 0},
    }
    ord_stats = {
        "total": 0,
        "with_any_candidate": 0,
        "with_all_4_candidates": 0,
        "with_raw_top50_full": 0,
        "total_exact_dups_removed": 0,
        "total_near_dups_removed": 0,
        "queries_with_repeated_articles": 0,
    }

    for item in manifest_entries:
        qid = item["question_id"]
        qset = item["query_set"]
        dbg = primary_results[qid]
        cset = dbg.candidate_set
        ret = dbg.retrieval

        child_rec = child_results[qid]
        c_match = (
            child_rec["cand_ids"] == [c.passage_id for c in cset.candidates]
            and child_rec["top50_ids"] == [h.passage_id for h in ret.hits]
            and child_rec["digest"] == cset.candidate_set_digest
        )
        if not c_match:
            child_id_mismatches += 1
        for sc, sp in zip(
            child_rec["top50_scores"], [h.bm25_score for h in ret.hits], strict=True
        ):
            child_max_score_diff = max(child_max_score_diff, abs(float(sc) - sp))

        missing_hist[str(cset.missing_slots)] = (
            missing_hist.get(str(cset.missing_slots), 0) + 1
        )
        ret_latencies.append(dbg.retrieval_only_ms)
        e2e_latencies.append(dbg.end_to_end_ms)

        if dbg.tie_at_rank_1:
            ties_at_1 += 1
        if dbg.tie_at_rank_4:
            ties_at_4 += 1
        if dbg.tie_at_rank_50:
            ties_at_50 += 1

        rank1_ok = (
            cset.rank_one_baseline_passage_id is None
            or (
                bool(cset.candidates)
                and cset.candidates[0].passage_id
                == cset.rank_one_baseline_passage_id
                and cset.candidates[0].original_bm25_rank == 1
            )
        )
        if rank1_ok and cset.candidates:
            rank1_retained_count += 1
        if cset.candidates:
            nonempty_count += 1

        total_exact_dups += cset.exact_duplicates_removed
        total_near_dups += cset.near_duplicates_removed
        total_overlaps_retained += len(cset.overlapping_chunks_retained)
        if cset.repeated_source_articles:
            same_article_multi_queries += 1

        distinct_articles = len({c.doc_id for c in cset.candidates})
        max_article_share = (
            max(
                (
                    sum(1 for c in cset.candidates if c.doc_id == did)
                    for did in {c.doc_id for c in cset.candidates}
                ),
                default=0,
            )
        )

        hit_1 = ""
        hit_4 = ""
        hit_50 = ""
        if qid in sealed_origins:
            expected_doc = sealed_origins[qid]["expected_doc_id"]
            kind = sealed_origins[qid]["construction"]
            h1 = bool(cset.candidates and cset.candidates[0].doc_id == expected_doc)
            h4 = any(c.doc_id == expected_doc for c in cset.candidates)
            h50 = any(h.doc_id == expected_doc for h in ret.hits)
            ks_stats[kind]["total"] += 1
            if h1:
                ks_stats[kind]["hit_at_1"] += 1
            if h4:
                ks_stats[kind]["hit_at_4"] += 1
            if h50:
                ks_stats[kind]["hit_at_50"] += 1
            hit_1 = str(int(h1))
            hit_4 = str(int(h4))
            hit_50 = str(int(h50))

        if qset == "ordinary_12":
            ord_stats["total"] += 1
            if cset.available_candidates >= 1:
                ord_stats["with_any_candidate"] += 1
            if cset.available_candidates == 4:
                ord_stats["with_all_4_candidates"] += 1
            if len(ret.hits) == 50:
                ord_stats["with_raw_top50_full"] += 1
            ord_stats["total_exact_dups_removed"] += cset.exact_duplicates_removed
            ord_stats["total_near_dups_removed"] += cset.near_duplicates_removed
            if cset.repeated_source_articles:
                ord_stats["queries_with_repeated_articles"] += 1

        coverage_rows.append(
            {
                "query_set": qset,
                "question_id": qid,
                "raw_top50_count": len(ret.hits),
                "available_candidates": cset.available_candidates,
                "missing_slots": cset.missing_slots,
                "exact_dups_removed": cset.exact_duplicates_removed,
                "near_dups_removed": cset.near_duplicates_removed,
                "distinct_articles_in_top4": distinct_articles,
                "max_candidates_from_single_article": max_article_share,
                "overlapping_chunks_retained": len(cset.overlapping_chunks_retained),
                "rank_one_retained": int(rank1_ok),
                "tie_at_rank_1": int(dbg.tie_at_rank_1),
                "tie_at_rank_4": int(dbg.tie_at_rank_4),
                "tie_at_rank_50": int(dbg.tie_at_rank_50),
                "source_hit_at_1": hit_1,
                "source_hit_at_4": hit_4,
                "source_hit_at_50": hit_50,
                "cross_process_match": int(c_match),
                "retrieval_only_ms": round(dbg.retrieval_only_ms, 4),
                "end_to_end_ms": round(dbg.end_to_end_ms, 4),
            }
        )

    summary = {
        "evidence_classification": "REAL_CORPUS_ENGINEERING",
        "total_queries": len(manifest_entries),
        "cold_start": {
            "index_load_seconds": t_open1 - t_open0,
            "cold_first_query_retrieval_only_ms": cold_query_ret_ms,
            "cold_first_query_end_to_end_ms": cold_query_e2e_ms,
        },
        "warm_query_latencies": {
            "warmup_queries_excluded": 3,
            "sample_size": len(manifest_entries),
            "retrieval_only_ms": summarize_latencies(ret_latencies),
            "end_to_end_ms": summarize_latencies(e2e_latencies),
        },
        "reload_parity": {
            "id_or_digest_mismatches": reload_id_mismatches,
            "max_score_diff": reload_max_score_diff,
            "pass": reload_id_mismatches == 0 and reload_max_score_diff == 0.0,
        },
        "cross_process_parity": {
            "id_or_digest_mismatches": child_id_mismatches,
            "max_score_diff": child_max_score_diff,
            "child_baseline_rss_mb": child_payload["baseline_rss_bytes"] / (1024 * 1024),
            "child_peak_rss_mb": child_payload["peak_rss_bytes"] / (1024 * 1024),
            "child_peak_rss_delta_mb": (
                child_payload["peak_rss_delta_bytes"] / (1024 * 1024)
            ),
            "pass": child_id_mismatches == 0 and child_max_score_diff == 0.0,
        },
        "source_span_resolution": span_report,
        "missing_slot_histogram": missing_hist,
        "attrition_and_concentration": {
            "nonempty_candidate_queries": nonempty_count,
            "rank_one_retained_count": rank1_retained_count,
            "total_exact_duplicates_removed": total_exact_dups,
            "total_near_duplicates_removed": total_near_dups,
            "queries_with_repeated_source_articles": same_article_multi_queries,
            "total_overlapping_chunks_retained": total_overlaps_retained,
            "ties_at_rank_1": ties_at_1,
            "ties_at_rank_4": ties_at_4,
            "ties_at_rank_50": ties_at_50,
        },
        "known_source_diagnostics": {
            "note": (
                "Deliberately easy synthetic diagnostic probes from first 128 eligible "
                "articles sorted by sha256(doc_id); CANNOT estimate natural QA relevance."
            ),
            **ks_stats,
        },
        "ordinary_12_panel": {
            "note": (
                "Verbatim 12 authored engineering queries; counts reflect candidate "
                "population coverage only, NOT scientific answer correctness or relevance."
            ),
            **ord_stats,
        },
    }
    return summary, coverage_rows


def write_coverage_csv(
    path: Path, coverage_rows: Sequence[Mapping[str, Any]]
) -> None:
    """Write aggregate per-query metrics CSV containing zero raw corpus text."""
    if not coverage_rows:
        path.write_text("", encoding="utf-8", newline="\n")
        return
    fieldnames = list(coverage_rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(coverage_rows)
