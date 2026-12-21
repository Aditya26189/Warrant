"""Corpus-suitability & proxy retrieval-headroom evaluation on disjoint TriviaQA train."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Mapping, Sequence

import numpy as np
import pyarrow.parquet as pq

from controlplane.extract.triviaqa import normalise_answer
from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import (
    ShardedBM25Index,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery

CORPUS_SUITABILITY_LABEL = "OFFLINE_CORPUS_SUITABILITY_TRAIN_SPLIT"


@dataclass(frozen=True)
class SuitabilityQuestion:
    """Single TriviaQA train item cleanly separated from validation/test/B4."""

    question_id: str
    question: str
    aliases: tuple[str, ...]
    entity_titles: tuple[str, ...]
    matched_wiki_entity: str | None


def _unique_aliases(answer_struct: Mapping[str, Any] | None) -> tuple[str, ...]:
    if not answer_struct:
        return ()
    seen: set[str] = set()
    ordered: list[str] = []
    raw_candidates: list[str] = []
    for key in ("aliases", "normalized_aliases"):
        vals = answer_struct.get(key) or []
        raw_candidates.extend(str(v) for v in vals if v)
    val = answer_struct.get("value")
    if val:
        raw_candidates.append(str(val))
    for cand in raw_candidates:
        norm = normalise_answer(cand)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        ordered.append(cand)
    return tuple(ordered)


def load_corpus_normalized_titles(passages_db_path: Path) -> frozenset[str]:
    """Read unique normalized article titles from a read-only Phase 3C SQLite DB."""
    if not passages_db_path.is_file():
        raise FileNotFoundError(f"Missing passages SQLite database: {passages_db_path}")
    uri = f"file:{passages_db_path.resolve()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        rows = conn.execute("SELECT DISTINCT title FROM articles").fetchall()
    return frozenset(
        norm for (title,) in rows if (norm := normalise_answer(str(title)))
    )


def _read_validation_exclusions(
    validation_parquet: Path,
) -> tuple[frozenset[str], frozenset[str]]:
    """Load only question_id and question strings from validation for exclusion."""
    table = pq.read_table(validation_parquet, columns=["question_id", "question"])
    qids = table["question_id"].to_pylist()
    qs = table["question"].to_pylist()
    excl_qids = frozenset(str(qid) for qid in qids if qid)
    excl_norms = frozenset(
        norm for q in qs if (norm := normalise_answer(str(q)))
    )
    return excl_qids, excl_norms


def load_disjoint_triviaqa_train_sample(
    train_parquet: Path,
    validation_parquet: Path,
    *,
    sample_size: int = 500,
    seed: int = 20261221,
) -> tuple[list[SuitabilityQuestion], list[SuitabilityQuestion], dict[str, int]]:
    """Load clean TriviaQA train questions disjoint from validation and sample N."""
    if not train_parquet.is_file():
        raise FileNotFoundError(f"Missing TriviaQA train parquet: {train_parquet}")
    if not validation_parquet.is_file():
        raise FileNotFoundError(
            f"Missing TriviaQA validation parquet: {validation_parquet}"
        )

    excl_qids, excl_norms = _read_validation_exclusions(validation_parquet)
    table = pq.read_table(
        train_parquet,
        columns=["question_id", "question", "answer", "entity_pages"],
    )
    qids = table["question_id"].to_pylist()
    questions = table["question"].to_pylist()
    answers = table["answer"].to_pylist()
    entity_pages = table["entity_pages"].to_pylist()

    stats = {
        "raw_train_rows": len(qids),
        "dropped_validation_overlap": 0,
        "dropped_empty_or_no_aliases": 0,
        "dropped_internal_duplicate": 0,
        "clean_disjoint_train": 0,
        "sample_size": 0,
    }
    seen_norms: set[str] = set()
    clean: list[SuitabilityQuestion] = []

    for qid, q_raw, ans, ep in zip(
        qids, questions, answers, entity_pages, strict=True
    ):
        qid_s = str(qid)
        q_s = str(q_raw).strip()
        q_norm = normalise_answer(q_s)
        if not q_norm:
            stats["dropped_empty_or_no_aliases"] += 1
            continue
        if qid_s in excl_qids or q_norm in excl_norms:
            stats["dropped_validation_overlap"] += 1
            continue
        if q_norm in seen_norms:
            stats["dropped_internal_duplicate"] += 1
            continue
        aliases = _unique_aliases(ans)
        if not aliases:
            stats["dropped_empty_or_no_aliases"] += 1
            continue
        seen_norms.add(q_norm)
        titles = tuple(
            str(t) for t in ((ep or {}).get("title") or []) if t
        )
        matched = (ans or {}).get("matched_wiki_entity_name")
        matched_s = str(matched) if matched else None
        clean.append(
            SuitabilityQuestion(
                question_id=qid_s,
                question=q_s,
                aliases=aliases,
                entity_titles=titles,
                matched_wiki_entity=matched_s,
            )
        )

    stats["clean_disjoint_train"] = len(clean)
    if sample_size > len(clean):
        raise ValueError(
            f"Requested sample_size={sample_size} exceeds clean disjoint train={len(clean)}"
        )
    rng = np.random.RandomState(seed)
    idx = rng.choice(len(clean), size=sample_size, replace=False)
    sample = [clean[int(i)] for i in sorted(idx.tolist())]
    stats["sample_size"] = len(sample)
    return clean, sample, stats


def _prepare_normalized_aliases(
    aliases: Sequence[str],
    *,
    question_text: str = "",
) -> tuple[
    tuple[str, ...],
    tuple[tuple[str, ...], ...],
    tuple[tuple[str, ...], ...],
]:
    """Pre-normalize aliases once per question (all aliases + non-tautological subset)."""
    norm_q = normalise_answer(question_text) if question_text else ""
    q_tokens = tuple(norm_q.split()) if norm_q else ()

    norm_strs: list[str] = []
    norm_toks: list[tuple[str, ...]] = []
    non_q_toks: list[tuple[str, ...]] = []
    for alias in aliases:
        a_norm = normalise_answer(alias)
        if not a_norm:
            continue
        toks = tuple(a_norm.split())
        if not toks:
            continue
        norm_strs.append(a_norm)
        norm_toks.append(toks)
        if not _token_subseq_present(q_tokens, toks):
            non_q_toks.append(toks)
    return tuple(norm_strs), tuple(norm_toks), tuple(non_q_toks)


def _token_subseq_present(
    haystack_tokens: Sequence[str],
    needle_tokens: Sequence[str],
    haystack_set: frozenset[str] | None = None,
) -> bool:
    m = len(needle_tokens)
    n = len(haystack_tokens)
    if m == 0 or m > n:
        return False
    if m == 1:
        if haystack_set is not None:
            return needle_tokens[0] in haystack_set
        return needle_tokens[0] in haystack_tokens
    first = needle_tokens[0]
    needle_t = tuple(needle_tokens)
    for start in range(n - m + 1):
        if (
            haystack_tokens[start] == first
            and tuple(haystack_tokens[start : start + m]) == needle_t
        ):
            return True
    return False


def _match_pre_normalized(
    norm_text: str,
    text_tokens: tuple[str, ...],
    text_token_set: frozenset[str],
    norm_strs: Sequence[str],
    norm_toks: Sequence[tuple[str, ...]],
    non_q_toks: Sequence[tuple[str, ...]],
) -> tuple[bool, bool, bool]:
    """Return ``(strict_token_match, non_q_strict_match, lenient_match)``."""
    strict_ok = False
    non_q_ok = False
    lenient_ok = False
    for a_norm, a_toks in zip(norm_strs, norm_toks, strict=True):
        if not lenient_ok:
            if len(a_norm) < 3:
                if a_norm in text_token_set:
                    lenient_ok = True
            elif a_norm in norm_text:
                lenient_ok = True
        if not strict_ok and _token_subseq_present(
            text_tokens, a_toks, text_token_set
        ):
            strict_ok = True
        if strict_ok and lenient_ok:
            break
    for a_toks in non_q_toks:
        if _token_subseq_present(text_tokens, a_toks, text_token_set):
            non_q_ok = True
            break
    return strict_ok, non_q_ok, lenient_ok


def is_strict_token_alias_match(
    text: str, aliases: Sequence[str]
) -> tuple[bool, str | None]:
    """Check whether any normalized alias appears as contiguous whole tokens."""
    norm_text = normalise_answer(text)
    if not norm_text:
        return False, None
    tokens = tuple(norm_text.split())
    n_toks = len(tokens)
    for alias in aliases:
        a_norm = normalise_answer(alias)
        if not a_norm:
            continue
        a_toks = tuple(a_norm.split())
        m = len(a_toks)
        if m == 0 or m > n_toks:
            continue
        if m == 1:
            if a_toks[0] in tokens:
                return True, a_norm
            continue
        first = a_toks[0]
        for start in range(n_toks - m + 1):
            if tokens[start] == first and tokens[start : start + m] == a_toks:
                return True, a_norm
    return False, None


def passage_matches_entity_title(
    doc_title: str,
    entity_titles: Sequence[str],
    matched_wiki_entity: str | None,
) -> bool:
    """True when a retrieved passage's article title matches a question entity."""
    norm_doc = normalise_answer(doc_title)
    if not norm_doc:
        return False
    targets = [t for t in entity_titles if t]
    if matched_wiki_entity:
        targets.append(matched_wiki_entity)
    return any(normalise_answer(t) == norm_doc for t in targets)


def evaluate_title_pool_coverage(
    questions: Sequence[SuitabilityQuestion],
    corpus_normalized_titles: frozenset[str],
) -> dict[str, Any]:
    """Measure structural WikiText-103 title overlap across clean disjoint train."""
    n = len(questions)
    with_entity_pages = 0
    entity_page_any_hit = 0
    with_matched_wiki = 0
    matched_wiki_hit = 0
    either_hit = 0

    for q in questions:
        ep_norms = {normalise_answer(t) for t in q.entity_titles if normalise_answer(t)}
        if ep_norms:
            with_entity_pages += 1
        ep_ok = bool(ep_norms & corpus_normalized_titles)
        if ep_ok:
            entity_page_any_hit += 1

        m_norm = (
            normalise_answer(q.matched_wiki_entity) if q.matched_wiki_entity else ""
        )
        if m_norm:
            with_matched_wiki += 1
        m_ok = bool(m_norm and m_norm in corpus_normalized_titles)
        if m_ok:
            matched_wiki_hit += 1
        if ep_ok or m_ok:
            either_hit += 1

    return {
        "n_questions": n,
        "corpus_unique_normalized_titles": len(corpus_normalized_titles),
        "with_entity_pages": with_entity_pages,
        "entity_page_any_title_hit": entity_page_any_hit,
        "entity_page_any_title_rate": (
            entity_page_any_hit / with_entity_pages if with_entity_pages else 0.0
        ),
        "with_matched_wiki_entity": with_matched_wiki,
        "matched_wiki_entity_title_hit": matched_wiki_hit,
        "matched_wiki_entity_title_rate": (
            matched_wiki_hit / with_matched_wiki if with_matched_wiki else 0.0
        ),
        "either_entity_title_hit": either_hit,
        "either_entity_title_rate": either_hit / n if n else 0.0,
    }


def compute_proxy_opportunity_metrics(
    per_query_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Summarize candidate coverage, concentration, and proxy opportunity headroom."""
    n = len(per_query_rows)
    if n == 0:
        raise ValueError("per_query_rows must be non-empty")

    missing_hist: Counter[int] = Counter()
    strict_hit_hist: Counter[int] = Counter()
    non_q_hit_hist: Counter[int] = Counter()
    lenient_hit_hist: Counter[int] = Counter()
    distinct_art_sum = 0
    single_article_only = 0
    repeated_article_queries = 0
    total_overlap_chunks = 0
    total_exact_dups = 0
    total_near_dups = 0

    strict_r1 = 0
    strict_top4 = 0
    strict_top50 = 0
    strict_rescue = 0
    strict_mixed = 0
    strict_r1_hit_rest_miss = 0

    non_q_r1 = 0
    non_q_top4 = 0
    non_q_top50 = 0
    non_q_rescue = 0
    non_q_mixed = 0

    lenient_r1 = 0
    lenient_top4 = 0
    lenient_top50 = 0
    lenient_rescue = 0

    title_r1 = 0
    title_top4 = 0
    title_top50 = 0

    ret_ms: list[float] = []
    e2e_ms: list[float] = []

    for row in per_query_rows:
        missing_hist[int(row["missing_slots"])] += 1
        strict_hit_hist[int(row["strict_hits_in_top4"])] += 1
        nq_cnt = int(row.get("non_q_hits_in_top4", row["strict_hits_in_top4"]))
        non_q_hit_hist[nq_cnt] += 1
        lenient_hit_hist[int(row["lenient_hits_in_top4"])] += 1

        d_arts = int(row["distinct_articles_in_top4"])
        distinct_art_sum += d_arts
        if d_arts == 1 and int(row["available_candidates"]) > 0:
            single_article_only += 1
        if int(row["has_repeated_articles"]):
            repeated_article_queries += 1
        total_overlap_chunks += int(row["overlapping_chunks_retained"])
        total_exact_dups += int(row["exact_dups_removed"])
        total_near_dups += int(row["near_dups_removed"])

        sr1 = bool(row["strict_hit_rank1"])
        st4 = bool(row["strict_hit_top4"])
        st50 = bool(row["strict_hit_top50"])
        s_cnt = int(row["strict_hits_in_top4"])
        avail = int(row["available_candidates"])
        if sr1:
            strict_r1 += 1
        if st4:
            strict_top4 += 1
        if st50:
            strict_top50 += 1
        if (not sr1) and st4:
            strict_rescue += 1
        if 0 < s_cnt < avail:
            strict_mixed += 1
            if sr1:
                strict_r1_hit_rest_miss += 1

        nqr1 = bool(row.get("non_q_hit_rank1", sr1))
        nqt4 = bool(row.get("non_q_hit_top4", st4))
        nqt50 = bool(row.get("non_q_hit_top50", st50))
        if nqr1:
            non_q_r1 += 1
        if nqt4:
            non_q_top4 += 1
        if nqt50:
            non_q_top50 += 1
        if (not nqr1) and nqt4:
            non_q_rescue += 1
        if 0 < nq_cnt < avail:
            non_q_mixed += 1

        lr1 = bool(row["lenient_hit_rank1"])
        lt4 = bool(row["lenient_hit_top4"])
        if lr1:
            lenient_r1 += 1
        if lt4:
            lenient_top4 += 1
        if bool(row["lenient_hit_top50"]):
            lenient_top50 += 1
        if (not lr1) and lt4:
            lenient_rescue += 1

        if bool(row["title_hit_rank1"]):
            title_r1 += 1
        if bool(row["title_hit_top4"]):
            title_top4 += 1
        if bool(row["title_hit_top50"]):
            title_top50 += 1

        ret_ms.append(float(row["retrieval_only_ms"]))
        e2e_ms.append(float(row["end_to_end_ms"]))

    strict_top4_rate = strict_top4 / n
    strict_rescue_rate = strict_rescue / n
    non_q_top4_rate = non_q_top4 / n
    non_q_rescue_rate = non_q_rescue / n
    all_4_rate = missing_hist.get(0, 0) / n

    if non_q_top4_rate >= 0.40 and non_q_rescue_rate >= 0.10 and all_4_rate >= 0.90:
        verdict = "SUFFICIENT_OPPORTUNITY"
    elif non_q_top4_rate >= 0.20 and non_q_rescue_rate >= 0.05:
        verdict = "MARGINAL_OPPORTUNITY"
    else:
        verdict = "INSUFFICIENT_CORPUS_COVERAGE"

    return {
        "n_queries": n,
        "verdict": verdict,
        "candidate_coverage": {
            "with_all_4_candidates": missing_hist.get(0, 0),
            "with_all_4_candidates_rate": all_4_rate,
            "missing_slot_histogram": {
                str(k): missing_hist.get(k, 0) for k in range(5)
            },
        },
        "concentration": {
            "mean_distinct_articles_in_top4": distinct_art_sum / n,
            "single_article_only_top4_count": single_article_only,
            "single_article_only_top4_rate": single_article_only / n,
            "queries_with_repeated_articles": repeated_article_queries,
            "total_overlapping_chunks_retained": total_overlap_chunks,
            "total_exact_dups_removed": total_exact_dups,
            "total_near_dups_removed": total_near_dups,
        },
        "strict_token_alias": {
            "hit_at_rank1": strict_r1,
            "hit_at_rank1_rate": strict_r1 / n,
            "hit_at_top4": strict_top4,
            "hit_at_top4_rate": strict_top4_rate,
            "hit_at_top50": strict_top50,
            "hit_at_top50_rate": strict_top50 / n,
            "rank1_miss_top4_rescue": strict_rescue,
            "rank1_miss_top4_rescue_rate": strict_rescue_rate,
            "mixed_top4_count": strict_mixed,
            "mixed_top4_rate": strict_mixed / n,
            "rank1_hit_mixed_count": strict_r1_hit_rest_miss,
            "hits_in_top4_histogram": {
                str(k): strict_hit_hist.get(k, 0) for k in range(5)
            },
        },
        "non_tautological_alias": {
            "hit_at_rank1": non_q_r1,
            "hit_at_rank1_rate": non_q_r1 / n,
            "hit_at_top4": non_q_top4,
            "hit_at_top4_rate": non_q_top4_rate,
            "hit_at_top50": non_q_top50,
            "hit_at_top50_rate": non_q_top50 / n,
            "rank1_miss_top4_rescue": non_q_rescue,
            "rank1_miss_top4_rescue_rate": non_q_rescue_rate,
            "mixed_top4_count": non_q_mixed,
            "mixed_top4_rate": non_q_mixed / n,
            "hits_in_top4_histogram": {
                str(k): non_q_hit_hist.get(k, 0) for k in range(5)
            },
        },
        "lenient_triviaqa_alias": {
            "hit_at_rank1": lenient_r1,
            "hit_at_rank1_rate": lenient_r1 / n,
            "hit_at_top4": lenient_top4,
            "hit_at_top4_rate": lenient_top4 / n,
            "hit_at_top50": lenient_top50,
            "hit_at_top50_rate": lenient_top50 / n,
            "rank1_miss_top4_rescue": lenient_rescue,
            "rank1_miss_top4_rescue_rate": lenient_rescue / n,
            "hits_in_top4_histogram": {
                str(k): lenient_hit_hist.get(k, 0) for k in range(5)
            },
        },
        "entity_title": {
            "hit_at_rank1": title_r1,
            "hit_at_rank1_rate": title_r1 / n,
            "hit_at_top4": title_top4,
            "hit_at_top4_rate": title_top4 / n,
            "hit_at_top50": title_top50,
            "hit_at_top50_rate": title_top50 / n,
        },
        "latency_ms": {
            "retrieval_median_ms": float(np.median(ret_ms)),
            "retrieval_p95_ms": float(np.percentile(ret_ms, 95)),
            "end_to_end_median_ms": float(np.median(e2e_ms)),
            "end_to_end_p95_ms": float(np.percentile(e2e_ms, 95)),
        },
    }


def evaluate_corpus_suitability(
    index: ShardedBM25Index,
    questions: Sequence[SuitabilityQuestion],
    *,
    train_filter_stats: Mapping[str, Any] | None = None,
    pool_title_coverage: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Query the frozen BM25 index with question text only and score coverage."""
    per_query: list[dict[str, Any]] = []
    for q in questions:
        # Enforce zero leakage: QuestionQuery contains only ID and raw question text.
        query = QuestionQuery(question_id=q.question_id, question_text=q.question)
        dbg = index.retrieve_with_diagnostics(query)
        cset = dbg.candidate_set
        hits50 = dbg.retrieval.hits
        cands = cset.candidates

        norm_strs, norm_toks, non_q_toks = _prepare_normalized_aliases(
            q.aliases, question_text=q.question
        )
        cand_norms = []
        for c in cands:
            nt = normalise_answer(c.text)
            toks = tuple(nt.split())
            cand_norms.append(
                _match_pre_normalized(
                    nt, toks, frozenset(toks), norm_strs, norm_toks, non_q_toks
                )
            )
        strict_cands = [x[0] for x in cand_norms]
        non_q_cands = [x[1] for x in cand_norms]
        lenient_cands = [x[2] for x in cand_norms]
        title_cands = [
            passage_matches_entity_title(
                c.doc_title, q.entity_titles, q.matched_wiki_entity
            )
            for c in cands
        ]

        strict_50 = False
        non_q_50 = False
        lenient_50 = False
        strict_r1 = False
        non_q_r1 = False
        lenient_r1 = False
        cand_by_pid = {
            c.passage_id: pair for c, pair in zip(cands, cand_norms, strict=True)
        }
        for idx_h, h in enumerate(hits50):
            cached = cand_by_pid.get(h.passage_id)
            if cached is None:
                nt = normalise_answer(h.text)
                toks = tuple(nt.split())
                cached = _match_pre_normalized(
                    nt, toks, frozenset(toks), norm_strs, norm_toks, non_q_toks
                )
            if idx_h == 0:
                strict_r1, non_q_r1, lenient_r1 = cached
            strict_50 = strict_50 or cached[0]
            non_q_50 = non_q_50 or cached[1]
            lenient_50 = lenient_50 or cached[2]
            if strict_50 and non_q_50 and lenient_50:
                break

        title_50 = any(
            passage_matches_entity_title(
                h.doc_title, q.entity_titles, q.matched_wiki_entity
            )
            for h in hits50
        )
        title_r1 = (
            passage_matches_entity_title(
                hits50[0].doc_title, q.entity_titles, q.matched_wiki_entity
            )
            if hits50
            else False
        )
        distinct_articles = len({c.doc_id for c in cands})

        per_query.append(
            {
                "question_id": q.question_id,
                "raw_top50_count": len(hits50),
                "available_candidates": cset.available_candidates,
                "missing_slots": cset.missing_slots,
                "distinct_articles_in_top4": distinct_articles,
                "has_repeated_articles": int(
                    distinct_articles < cset.available_candidates
                ),
                "overlapping_chunks_retained": len(cset.overlapping_chunks_retained),
                "exact_dups_removed": cset.exact_duplicates_removed,
                "near_dups_removed": cset.near_duplicates_removed,
                "strict_hit_rank1": int(strict_r1),
                "strict_hits_in_top4": sum(int(x) for x in strict_cands),
                "strict_hit_top4": int(any(strict_cands)),
                "strict_hit_top50": int(strict_50),
                "non_q_hit_rank1": int(non_q_r1),
                "non_q_hits_in_top4": sum(int(x) for x in non_q_cands),
                "non_q_hit_top4": int(any(non_q_cands)),
                "non_q_hit_top50": int(non_q_50),
                "lenient_hit_rank1": int(lenient_r1),
                "lenient_hits_in_top4": sum(int(x) for x in lenient_cands),
                "lenient_hit_top4": int(any(lenient_cands)),
                "lenient_hit_top50": int(lenient_50),
                "title_hit_rank1": int(title_r1),
                "title_hit_top4": int(any(title_cands)),
                "title_hit_top50": int(title_50),
                "retrieval_only_ms": round(dbg.retrieval_only_ms, 4),
                "end_to_end_ms": round(dbg.end_to_end_ms, 4),
            }
        )

    summary = compute_proxy_opportunity_metrics(per_query)
    report: dict[str, Any] = {
        "evidence_classification": CORPUS_SUITABILITY_LABEL,
        "corpus": {
            "corpus_id": index.corpus_id,
            "source_revision": index.source_revision,
            "corpus_digest": index.corpus_digest,
            "n_passages_global": index.n_passages_global,
            "vocab_size_global": index.vocab_size_global,
            "avgdl_global": index.avgdl_global,
        },
        "train_filter_stats": dict(train_filter_stats or {}),
        "pool_title_coverage": dict(pool_title_coverage or {}),
        "retrieval_suitability": summary,
        "gates": {
            "experimental_cohort_selected": False,
            "gpu_execution": False,
            "independent_eligibility": "UNKNOWN",
            "b1": "UNRESOLVED",
            "b4": "LOCKED",
            "publication": "NOT_CLEARED",
        },
    }
    return report, per_query
