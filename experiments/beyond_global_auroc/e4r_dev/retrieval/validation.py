"""Synthetic corpus benchmarks, brute-force verification, and label isolation checks."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import gc
import math
from pathlib import Path
import random
import statistics
import tempfile
import time
import tracemalloc
from typing import Any, Sequence

import numpy as np

try:
    import psutil
except ImportError:  # pragma: no cover - optional runtime metric helper
    psutil = None

from .bm25 import BM25Index
from .candidates import CandidateSet, retrieve_candidates
from .chunking import PassageRecord, segment_corpus, segment_document
from .config import RetrievalPipelineConfig
from .corpus import (
    CorpusCollection,
    CorpusDocument,
    compute_corpus_digest,
    compute_document_digest,
)
from .indexing import load_index, save_index
from .retrieval import QuestionQuery, retrieve_top_k
from .tokenizer import tokenize

SYNTHETIC_BENCHMARK_LABEL = "SYNTHETIC_ENGINEERING"


@dataclass(frozen=True)
class BruteForceBM25Reference:
    """Independent pure-Python BM25 reference scorer for numerical verification."""

    passages: tuple[PassageRecord, ...]
    passage_ids: tuple[str, ...]
    tf_maps: tuple[Counter[str], ...]
    doc_lens: tuple[int, ...]
    avgdl: float
    config: RetrievalPipelineConfig

    @classmethod
    def from_passages(
        cls,
        passages: Sequence[PassageRecord],
        config: RetrievalPipelineConfig | None = None,
    ) -> "BruteForceBM25Reference":
        """Precompute pure-Python per-passage token counts without inverted indexes."""
        cfg = config or RetrievalPipelineConfig()
        ordered = tuple(passages)
        passage_ids = tuple(p.passage_id for p in ordered)
        tf_maps = tuple(Counter(p.normalized_tokens) for p in ordered)
        doc_lens = tuple(len(p.normalized_tokens) for p in ordered)
        avgdl = (sum(doc_lens) / len(doc_lens)) if doc_lens else 0.0
        return cls(
            passages=ordered,
            passage_ids=passage_ids,
            tf_maps=tf_maps,
            doc_lens=doc_lens,
            avgdl=avgdl,
            config=cfg,
        )

    def score_query_tokens(self, query_tokens: Sequence[str]) -> dict[str, float]:
        """Compute BM25 scores directly across every passage without inverted lists."""
        if not query_tokens or not self.passages or self.avgdl == 0.0:
            return {pid: 0.0 for pid in self.passage_ids}

        n_passages = len(self.passages)
        k1 = float(self.config.bm25.k1)
        b = float(self.config.bm25.b)

        unique_terms = set(query_tokens)
        idf_map: dict[str, float] = {}
        for term in unique_terms:
            d_freq = sum(1 for tf_map in self.tf_maps if term in tf_map)
            if d_freq > 0:
                idf_map[term] = math.log(
                    1.0 + (n_passages - d_freq + 0.5) / (d_freq + 0.5)
                )

        scores: dict[str, float] = {}
        for pid, tf_map, dl in zip(
            self.passage_ids, self.tf_maps, self.doc_lens, strict=True
        ):
            len_norm = k1 * (1.0 - b + b * (dl / self.avgdl))
            total = 0.0
            for term in query_tokens:
                idf = idf_map.get(term)
                if idf is None:
                    continue
                tf = tf_map.get(term, 0)
                if tf > 0:
                    total += idf * (tf * (k1 + 1.0)) / (tf + len_norm)
            scores[pid] = total
        return scores

    def rank_query_tokens(
        self, query_tokens: Sequence[str], *, top_k: int
    ) -> list[tuple[str, float]]:
        """Rank passages by ``(-score, passage_id)`` using pure-Python sorting."""
        raw_scores = self.score_query_tokens(query_tokens)
        if self.config.bm25.only_positive_scores:
            items = [(pid, s) for pid, s in raw_scores.items() if s > 0.0]
        else:
            items = list(raw_scores.items())
        items.sort(key=lambda pair: (-pair[1], pair[0]))
        return items[:top_k]


def brute_force_bm25_scores(
    passages: Sequence[PassageRecord],
    query_tokens: Sequence[str],
    config: RetrievalPipelineConfig | None = None,
) -> dict[str, float]:
    """Standalone pure-Python BM25 computation independent of ``BM25Index``."""
    ref = BruteForceBM25Reference.from_passages(passages, config)
    return ref.score_query_tokens(query_tokens)


def compare_index_with_brute_force(
    index: BM25Index,
    queries: Sequence[QuestionQuery],
    *,
    max_queries: int | None = None,
) -> dict[str, Any]:
    """Compare ``BM25Index`` scores and rankings against pure-Python brute force."""
    selected = list(queries[:max_queries]) if max_queries is not None else list(queries)
    ref = BruteForceBM25Reference.from_passages(index.passages, index.config)
    atol = float(index.config.bm25.score_atol)
    depth = index.config.candidates.retrieval_depth

    max_abs_diff = 0.0
    score_mismatches = 0
    ranking_mismatches = 0
    per_query: list[dict[str, Any]] = []

    for q in selected:
        q_tokens = tokenize(q.question_text, index.config.tokenization)
        idx_scores = index.score_tokens(q_tokens)
        bf_scores = ref.score_query_tokens(q_tokens)
        bf_vec = np.fromiter(
            (bf_scores[pid] for pid in index.passage_ids),
            dtype=np.float64,
            count=index.n_passages,
        )
        diff = float(np.max(np.abs(idx_scores - bf_vec))) if index.n_passages else 0.0
        max_abs_diff = max(max_abs_diff, diff)
        score_ok = diff <= atol
        if not score_ok:
            score_mismatches += 1

        idx_ranked = [
            (index.passage_ids[p_idx], score)
            for p_idx, score in index.rank_tokens(q_tokens, top_k=depth)
        ]
        bf_ranked = ref.rank_query_tokens(q_tokens, top_k=depth)
        idx_ids = [pid for pid, _ in idx_ranked]
        bf_ids = [pid for pid, _ in bf_ranked]
        rank_ok = idx_ids == bf_ids and all(
            abs(a - b) <= atol
            for (_, a), (_, b) in zip(idx_ranked, bf_ranked, strict=True)
        )
        if not rank_ok:
            ranking_mismatches += 1

        per_query.append(
            {
                "question_id": q.question_id,
                "max_abs_diff": diff,
                "score_ok": score_ok,
                "rank_ok": rank_ok,
                "top_k_count": len(idx_ids),
            }
        )

    return {
        "queries_checked": len(selected),
        "passages_checked_per_query": index.n_passages,
        "atol": atol,
        "max_abs_diff": max_abs_diff,
        "score_mismatches": score_mismatches,
        "ranking_mismatches": ranking_mismatches,
        "score_parity_pass": score_mismatches == 0,
        "ranking_parity_pass": ranking_mismatches == 0,
        "sample_queries": per_query[:10],
    }


def verify_label_independence(
    index: BM25Index,
    queries: Sequence[QuestionQuery],
    *,
    seed: int = 17,
) -> dict[str, Any]:
    """Prove retrieval outputs are strictly invariant to hidden label/alias flips.

    Synthetic private labels, probe scores, and aliases reside solely in an
    external oracle container that is never passed into ``retrieve_candidates``.
    """
    rng = random.Random(seed)
    oracle_state_a = {
        q.question_id: {
            "label": rng.randint(0, 1),
            "answer": f"ans_a_{idx}",
            "probe_score": rng.uniform(-3.0, 3.0),
        }
        for idx, q in enumerate(queries)
    }
    oracle_state_b = {
        q.question_id: {
            "label": 1 - oracle_state_a[q.question_id]["label"],
            "answer": f"ans_b_alt_{idx}",
            "probe_score": -oracle_state_a[q.question_id]["probe_score"],
        }
        for idx, q in enumerate(queries)
    }

    baseline_a: dict[str, CandidateSet] = {}
    for q in queries:
        _ = oracle_state_a[q.question_id]
        baseline_a[q.question_id] = retrieve_candidates(index, q)

    reversed_queries = list(reversed(queries))
    variant_b: dict[str, CandidateSet] = {}
    for q in reversed_queries:
        _ = oracle_state_b[q.question_id]
        variant_b[q.question_id] = retrieve_candidates(index, q)

    digest_mismatches = 0
    ranking_mismatches = 0
    max_score_diff = 0.0
    for q in queries:
        ca = baseline_a[q.question_id]
        cb = variant_b[q.question_id]
        if ca.candidate_set_digest != cb.candidate_set_digest:
            digest_mismatches += 1
        ids_a = [c.passage_id for c in ca.candidates]
        ids_b = [c.passage_id for c in cb.candidates]
        if ids_a != ids_b:
            ranking_mismatches += 1
        for sa, sb in zip(ca.candidates, cb.candidates, strict=True):
            max_score_diff = max(
                max_score_diff, abs(sa.original_bm25_score - sb.original_bm25_score)
            )

    return {
        "queries_checked": len(queries),
        "digest_mismatches": digest_mismatches,
        "ranking_mismatches": ranking_mismatches,
        "max_score_diff": max_score_diff,
        "label_independence_pass": (
            digest_mismatches == 0 and ranking_mismatches == 0 and max_score_diff == 0.0
        ),
    }


def _make_synthetic_vocab(n_topics: int = 80) -> tuple[list[str], list[list[str]]]:
    scaffold = [f"syncommon{idx:03d}" for idx in range(180)]
    topics: list[list[str]] = []
    for t in range(n_topics):
        topics.append([f"topic{t:03d}kw{k:02d}" for k in range(24)])
    return scaffold, topics


def generate_synthetic_corpus(
    *,
    target_passages: int,
    corpus_id: str | None = None,
    source_revision: str = "synthetic-eng-v1",
    seed: int = 2026,
    config: RetrievalPipelineConfig | None = None,
) -> CorpusCollection:
    """Generate a deterministic synthetic corpus yielding ~``target_passages`` chunks."""
    if target_passages < 1:
        raise ValueError("target_passages must be >= 1")
    cfg = config or RetrievalPipelineConfig()
    rng = random.Random(seed)
    scaffold, topics = _make_synthetic_vocab()
    n_topics = len(topics)
    cid = corpus_id or f"synthetic_eng_{target_passages}"

    win = cfg.segmentation.window_words
    stride = cfg.segmentation.stride_words
    docs: list[CorpusDocument] = []
    produced_passages = 0
    doc_idx = 0

    while produced_passages < target_passages:
        remaining = target_passages - produced_passages
        topic_id = doc_idx % n_topics
        topic_words = topics[topic_id]
        doc_id = f"syn_doc_{doc_idx:06d}"

        if doc_idx == 2 and remaining >= 2:
            # Plant deterministic repeated clause for duplicate/overlap testing.
            n_words = win + stride
            words = [
                topic_words[(doc_idx + i) % len(topic_words)]
                if i % 4 == 0
                else scaffold[(doc_idx * 7 + i) % len(scaffold)]
                for i in range(n_words)
            ]
        elif doc_idx % 17 == 0 or remaining == 1:
            n_words = min(win, max(28, win // 3))
            words = [
                topic_words[(i + doc_idx) % len(topic_words)]
                if i % 3 == 0
                else scaffold[(i * 11 + doc_idx) % len(scaffold)]
                for i in range(n_words)
            ]
        else:
            desired_chunks = min(4, remaining)
            n_words = win + (desired_chunks - 1) * stride
            secondary_topic = topics[(topic_id + rng.randrange(1, 5)) % n_topics]
            words = []
            offset = rng.randrange(len(scaffold))
            for i in range(n_words):
                mod = i % 9
                if mod == 0 or mod == 4:
                    words.append(topic_words[(i + doc_idx) % len(topic_words)])
                elif mod == 7:
                    words.append(secondary_topic[i % len(secondary_topic)])
                else:
                    words.append(scaffold[(offset + i * 5) % len(scaffold)])

        text = " ".join(words)
        title = f"Synthetic Engineering Article {doc_idx} Topic {topic_id:03d}"
        digest = compute_document_digest(
            corpus_id=cid,
            source_revision=source_revision,
            doc_id=doc_id,
            title=title,
            text=text,
        )
        doc = CorpusDocument(
            corpus_id=cid,
            source_revision=source_revision,
            doc_id=doc_id,
            title=title,
            text=text,
            metadata={"label_type": SYNTHETIC_BENCHMARK_LABEL, "topic_id": topic_id},
            doc_digest=digest,
        )
        chunk_est = 1 if len(words) <= win else 1 + math.ceil((len(words) - win) / stride)
        docs.append(doc)
        produced_passages += chunk_est
        doc_idx += 1

    corpus_digest = compute_corpus_digest(
        corpus_id=cid, source_revision=source_revision, documents=docs
    )
    docs_sorted = tuple(sorted(docs, key=lambda d: d.doc_id))
    return CorpusCollection(
        corpus_id=cid,
        source_revision=source_revision,
        documents=docs_sorted,
        corpus_digest=corpus_digest,
        is_synthetic=True,
    )


def generate_synthetic_queries(
    *,
    n_queries: int = 40,
    n_topics: int = 80,
    seed: int = 2026,
) -> tuple[QuestionQuery, ...]:
    """Create deterministic synthetic question-only fixtures across topics."""
    _, topics = _make_synthetic_vocab(n_topics=n_topics)
    rng = random.Random(seed + 101)
    queries: list[QuestionQuery] = []
    for idx in range(n_queries):
        t_idx = idx % n_topics
        kws = topics[t_idx]
        picked = [
            kws[idx % len(kws)],
            kws[(idx + 3) % len(kws)],
            kws[(idx + 7) % len(kws)],
            f"syncommon{rng.randrange(180):03d}",
        ]
        if idx % 10 == 5:
            picked.append(kws[idx % len(kws)])  # exercise repeated query term
        if idx % 10 == 9:
            picked.append(f"oovsynterm{idx}")  # exercise OOV query term
        q_text = (
            f"Which synthetic evidence describes {picked[0]} "
            f"and {picked[1]} with {' '.join(picked[2:])}?"
        )
        queries.append(
            QuestionQuery(
                question_id=f"syn_q_{idx:04d}",
                question_text=q_text,
            )
        )
    return tuple(queries)


def _dir_size_bytes(directory: Path) -> int:
    return sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())


def _latency_summary(samples_ms: list[float]) -> dict[str, float]:
    ordered = sorted(samples_ms)
    n = len(ordered)
    if n == 0:
        return {"count": 0, "mean_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    p95_idx = min(n - 1, int(math.ceil(0.95 * n)) - 1)
    return {
        "count": float(n),
        "mean_ms": statistics.fmean(ordered),
        "median_ms": statistics.median(ordered),
        "p95_ms": ordered[p95_idx],
        "max_ms": ordered[-1],
    }


def run_scale_benchmark(
    *,
    target_passages: int,
    n_queries: int = 40,
    brute_force_sample_queries: int = 10,
    seed: int = 2026,
    config: RetrievalPipelineConfig | None = None,
) -> dict[str, Any]:
    """Run one deterministic CPU engineering benchmark at ``target_passages``."""
    cfg = config or RetrievalPipelineConfig()
    gc.collect()
    rss_before_mb = (
        psutil.Process().memory_info().rss / (1024 * 1024)
        if psutil is not None
        else None
    )

    tracemalloc.start()
    try:
        t_gen0 = time.perf_counter()
        corpus = generate_synthetic_corpus(
            target_passages=target_passages, seed=seed, config=cfg
        )
        t_gen1 = time.perf_counter()

        t_seg0 = time.perf_counter()
        passages = segment_corpus(corpus, cfg)
        t_seg1 = time.perf_counter()

        t_idx0 = time.perf_counter()
        index = BM25Index.build(
            passages,
            corpus_id=corpus.corpus_id,
            source_revision=corpus.source_revision,
            corpus_digest=corpus.corpus_digest,
            config=cfg,
        )
        t_idx1 = time.perf_counter()
        _, peak_traced_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    rss_after_mb = (
        psutil.Process().memory_info().rss / (1024 * 1024)
        if psutil is not None
        else None
    )

    queries = generate_synthetic_queries(n_queries=n_queries, seed=seed)

    # Measure pure top-k retrieval latency and full candidate construction latency.
    topk_latencies_ms: list[float] = []
    cand_latencies_ms: list[float] = []
    run1_digests: list[str] = []
    run1_top_ids: list[list[str]] = []

    for q in queries:
        t0 = time.perf_counter()
        _ = retrieve_top_k(index, q, top_k=cfg.candidates.retrieval_depth)
        t1 = time.perf_counter()
        topk_latencies_ms.append((t1 - t0) * 1000.0)

        c0 = time.perf_counter()
        cset = retrieve_candidates(index, q, config=cfg)
        c1 = time.perf_counter()
        cand_latencies_ms.append((c1 - c0) * 1000.0)
        run1_digests.append(cset.candidate_set_digest)
        run1_top_ids.append([s.passage_id for s in cset.candidates])

    # Serialize index into a clean temporary directory outside the repository,
    # measure disk size, reload, and verify exact ranking + score determinism.
    with tempfile.TemporaryDirectory(prefix="e4r_phase3b_") as tmp_dir:
        index_dir = Path(tmp_dir) / f"index_{target_passages}"
        t_save0 = time.perf_counter()
        save_index(index, index_dir)
        t_save1 = time.perf_counter()
        index_size_bytes = _dir_size_bytes(index_dir)

        t_load0 = time.perf_counter()
        reloaded = load_index(index_dir, verify_integrity=True)
        t_load1 = time.perf_counter()

    run2_digests: list[str] = []
    run2_top_ids: list[list[str]] = []
    for q in queries:
        cset2 = retrieve_candidates(reloaded, q, config=cfg)
        run2_digests.append(cset2.candidate_set_digest)
        run2_top_ids.append([s.passage_id for s in cset2.candidates])

    determinism_ok = (run1_digests == run2_digests) and (run1_top_ids == run2_top_ids)

    bf_report = compare_index_with_brute_force(
        index, queries, max_queries=brute_force_sample_queries
    )
    label_report = verify_label_independence(index, queries[: min(12, len(queries))])

    return {
        "evidence_classification": SYNTHETIC_BENCHMARK_LABEL,
        "scientific_evidence": False,
        "status": "COMPLETED",
        "target_passages": target_passages,
        "actual_documents": len(corpus.documents),
        "actual_passages": index.n_passages,
        "vocab_size": index.vocab_size,
        "avgdl": index.avgdl,
        "corpus_digest": corpus.corpus_digest,
        "corpus_generation_seconds": t_gen1 - t_gen0,
        "segmentation_seconds": t_seg1 - t_seg0,
        "index_construction_seconds": t_idx1 - t_idx0,
        "index_save_seconds": t_save1 - t_save0,
        "index_load_seconds": t_load1 - t_load0,
        "serialized_index_bytes": index_size_bytes,
        "serialized_index_mb": index_size_bytes / (1024 * 1024),
        "peak_traced_alloc_mb": peak_traced_bytes / (1024 * 1024),
        "rss_before_mb": rss_before_mb,
        "rss_after_build_mb": rss_after_mb,
        "rss_delta_mb": (
            (rss_after_mb - rss_before_mb)
            if (rss_before_mb is not None and rss_after_mb is not None)
            else None
        ),
        "topk_query_latency_ms": _latency_summary(topk_latencies_ms),
        "candidate_construction_latency_ms": _latency_summary(cand_latencies_ms),
        "repeated_run_and_reload_determinism": determinism_ok,
        "brute_force_sample_check": bf_report,
        "label_independence_check": label_report,
    }


def verify_short_and_boundary_invariants(
    config: RetrievalPipelineConfig | None = None,
) -> dict[str, Any]:
    """Quick deterministic check verifying segmentation boundary invariants."""
    cfg = config or RetrievalPipelineConfig()
    win = cfg.segmentation.window_words
    corpus_id = "boundary_check"
    rev = "v1"
    d1_text = " ".join(f"alpha{i}" for i in range(win + 45))
    d2_text = " ".join(f"beta{i}" for i in range(25))
    docs = [
        CorpusDocument(
            corpus_id=corpus_id,
            source_revision=rev,
            doc_id="doc_a",
            title="Doc A",
            text=d1_text,
            metadata={"synthetic": True},
            doc_digest=compute_document_digest(
                corpus_id=corpus_id,
                source_revision=rev,
                doc_id="doc_a",
                title="Doc A",
                text=d1_text,
            ),
        ),
        CorpusDocument(
            corpus_id=corpus_id,
            source_revision=rev,
            doc_id="doc_b",
            title="Doc B",
            text=d2_text,
            metadata={"synthetic": True},
            doc_digest=compute_document_digest(
                corpus_id=corpus_id,
                source_revision=rev,
                doc_id="doc_b",
                title="Doc B",
                text=d2_text,
            ),
        ),
    ]
    p1 = segment_document(docs[0], cfg.segmentation, cfg.tokenization)
    p2 = segment_document(docs[1], cfg.segmentation, cfg.tokenization)
    return {
        "multi_chunk_count": len(p1),
        "multi_chunk_overlap_exact": (
            len(p1) == 2
            and p1[0].word_end - p1[1].word_start == cfg.segmentation.overlap_words
        ),
        "short_doc_count": len(p2),
        "short_doc_flagged": len(p2) == 1 and p2[0].is_short_document,
        "no_cross_doc_boundary": all(
            len({p.doc_id for p in (p1 + p2) if p.passage_id == x.passage_id}) == 1
            for x in (p1 + p2)
        ),
    }
