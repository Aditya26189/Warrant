"""Candidate construction, identity binding verification, and endpoint schema."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

import numpy as np

from .bm25 import BM25Index
from .config import CandidateConfig, RetrievalPipelineConfig
from .deduplication import (
    DuplicateEvent,
    OverlappingChunkRecord,
    filter_and_record_duplicates,
)
from .provenance import CandidateBindingError, sha256_text
from .retrieval import QuestionQuery, RetrievalResult, retrieve_top_k

FUTURE_SELECTOR_POLICIES: tuple[str, ...] = (
    "retrieval_rank_one",
    "uniform_passage",
    "frozen_probe",
    "min_first_token_entropy",
    "max_first_token_prob_margin",
    "no_context",
    "oracle_min_failure",
)


@dataclass(frozen=True)
class CandidateSlot:
    """Single immutable candidate slot preserving original rank and provenance."""

    question_id: str
    candidate_rank: int
    original_bm25_rank: int
    original_bm25_score: float
    passage_id: str
    passage_digest: str
    doc_id: str
    doc_title: str
    word_start: int
    word_end: int
    text: str
    normalized_token_count: int


@dataclass(frozen=True)
class CandidateSet:
    """Immutable up-to-4 candidate bundle preserving rank-1 baseline and gaps."""

    question_id: str
    query_text: str
    empty_query: bool
    corpus_id: str
    source_revision: str
    corpus_digest: str
    requested_candidates: int
    available_candidates: int
    missing_slots: int
    insufficient_candidates: bool
    rank_one_baseline_passage_id: str | None
    rank_one_baseline_score: float | None
    candidates: tuple[CandidateSlot, ...]
    duplicate_events: tuple[DuplicateEvent, ...]
    exact_duplicates_removed: int
    near_duplicates_removed: int
    repeated_source_articles: dict[str, int]
    overlapping_chunks_retained: tuple[OverlappingChunkRecord, ...]
    supported_future_selectors: tuple[str, ...]
    candidate_set_digest: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize candidate set to a JSON-compatible dictionary."""
        return asdict(self)


def build_candidate_set(
    retrieval: RetrievalResult,
    config: CandidateConfig | None = None,
) -> CandidateSet:
    """Construct the final up-to-4 qualifying candidate bundle from top-k hits."""
    cfg = config or CandidateConfig()
    dedup = filter_and_record_duplicates(retrieval.hits, cfg)
    rank_one_id = retrieval.hits[0].passage_id if retrieval.hits else None
    rank_one_score = retrieval.hits[0].bm25_score if retrieval.hits else None

    slots: list[CandidateSlot] = []
    for cand_rank, hit in enumerate(dedup.qualifying_hits, start=1):
        slots.append(
            CandidateSlot(
                question_id=retrieval.question_id,
                candidate_rank=cand_rank,
                original_bm25_rank=hit.original_rank,
                original_bm25_score=hit.bm25_score,
                passage_id=hit.passage_id,
                passage_digest=hit.passage_digest,
                doc_id=hit.doc_id,
                doc_title=hit.doc_title,
                word_start=hit.word_start,
                word_end=hit.word_end,
                text=hit.text,
                normalized_token_count=len(hit.normalized_tokens),
            )
        )

    available = len(slots)
    requested = cfg.final_distinct_passages
    missing = max(0, requested - available)
    if slots and rank_one_id is not None and slots[0].passage_id != rank_one_id:
        raise CandidateBindingError(
            "rank-one baseline passage diverged from first qualifying candidate"
        )

    binding_lines = "\n".join(
        f"{slot.candidate_rank}:{slot.passage_id}:{slot.passage_digest}"
        for slot in slots
    )
    set_digest = sha256_text(
        f"{retrieval.question_id}\0{retrieval.corpus_digest}\0{binding_lines}"
    )

    return CandidateSet(
        question_id=retrieval.question_id,
        query_text=retrieval.query_text,
        empty_query=retrieval.empty_query,
        corpus_id=retrieval.corpus_id,
        source_revision=retrieval.source_revision,
        corpus_digest=retrieval.corpus_digest,
        requested_candidates=requested,
        available_candidates=available,
        missing_slots=missing,
        insufficient_candidates=(available < requested),
        rank_one_baseline_passage_id=rank_one_id,
        rank_one_baseline_score=rank_one_score,
        candidates=tuple(slots),
        duplicate_events=dedup.duplicate_events,
        exact_duplicates_removed=dedup.exact_duplicates_removed,
        near_duplicates_removed=dedup.near_duplicates_removed,
        repeated_source_articles=dedup.repeated_source_articles,
        overlapping_chunks_retained=dedup.overlapping_chunks_retained,
        supported_future_selectors=FUTURE_SELECTOR_POLICIES,
        candidate_set_digest=set_digest,
    )


def retrieve_candidates(
    index: BM25Index,
    query: str | Mapping[str, Any] | QuestionQuery,
    *,
    config: RetrievalPipelineConfig | None = None,
) -> CandidateSet:
    """Retrieve top-50 passages and construct the final qualifying <=4 candidates."""
    cfg = config or index.config
    retrieval = retrieve_top_k(
        index, query, top_k=cfg.candidates.retrieval_depth
    )
    return build_candidate_set(retrieval, cfg.candidates)


@dataclass(frozen=True)
class CandidateScoreRecord:
    """Schema for post-generation / post-grading candidate selector binding checks."""

    question_id: str
    passage_id: str
    passage_digest: str
    candidate_rank: int
    original_bm25_rank: int
    model_id: str
    max_new_tokens_cap: int
    prompt_hash: str
    probe_logit: float | None = None
    first_token_entropy: float | None = None
    first_token_prob_margin: float | None = None
    y_failure: float | None = None


def verify_candidate_score_binding(
    candidate_set: CandidateSet,
    score_records: Sequence[CandidateScoreRecord],
) -> None:
    """Verify exact 1-to-1 identity binding between candidate slots and scores.

    Rejects swapped score-to-passage associations even if pooled AUROC or marginals
    appear unchanged.
    """
    if len(score_records) != len(candidate_set.candidates):
        raise CandidateBindingError(
            f"{candidate_set.question_id}: expected {len(candidate_set.candidates)} "
            f"score records, got {len(score_records)}"
        )
    by_rank = {slot.candidate_rank: slot for slot in candidate_set.candidates}
    seen_ranks: set[int] = set()
    for rec in score_records:
        if rec.question_id != candidate_set.question_id:
            raise CandidateBindingError(
                f"question_id mismatch: {rec.question_id!r} != "
                f"{candidate_set.question_id!r}"
            )
        if rec.candidate_rank in seen_ranks:
            raise CandidateBindingError(
                f"duplicate candidate_rank {rec.candidate_rank} for "
                f"{candidate_set.question_id!r}"
            )
        seen_ranks.add(rec.candidate_rank)
        slot = by_rank.get(rec.candidate_rank)
        if slot is None:
            raise CandidateBindingError(
                f"unexpected candidate_rank {rec.candidate_rank} for "
                f"{candidate_set.question_id!r}"
            )
        if rec.passage_id != slot.passage_id:
            raise CandidateBindingError(
                f"score-to-passage swap detected at rank {rec.candidate_rank}: "
                f"score bound to {rec.passage_id!r}, candidate is {slot.passage_id!r}"
            )
        if rec.passage_digest != slot.passage_digest:
            raise CandidateBindingError(
                f"passage_digest mismatch for {slot.passage_id!r}"
            )
        if rec.original_bm25_rank != slot.original_bm25_rank:
            raise CandidateBindingError(
                f"original_bm25_rank mismatch for {slot.passage_id!r}: "
                f"{rec.original_bm25_rank} != {slot.original_bm25_rank}"
            )


def evaluate_selector_endpoints(
    candidate_sets: Sequence[CandidateSet],
    score_records_by_qid: Mapping[str, Sequence[CandidateScoreRecord]],
) -> dict[str, Any]:
    """Compute future endpoint ``Delta = mean(B - F)`` and ceiling ``H_B``.

    Intended strictly for post-grading evaluation (or synthetic verification in Phase
    3B). Minimum-probe-logit ties are averaged uniformly across tied candidates.
    """
    deltas: list[float] = []
    ceilings: list[float] = []
    baseline_failures: list[float] = []
    probe_failures: list[float] = []
    uniform_failures: list[float] = []
    mixed_count = 0

    for cset in candidate_sets:
        if not cset.candidates:
            continue
        records = sorted(
            score_records_by_qid[cset.question_id],
            key=lambda r: r.candidate_rank,
        )
        verify_candidate_score_binding(cset, records)
        ys = np.asarray(
            [
                float(rec.y_failure)
                for rec in records
                if rec.y_failure is not None
            ],
            dtype=np.float64,
        )
        if ys.size != len(records):
            raise CandidateBindingError(
                f"{cset.question_id}: missing y_failure labels for evaluation"
            )
        logits = np.asarray(
            [
                float(rec.probe_logit)
                for rec in records
                if rec.probe_logit is not None
            ],
            dtype=np.float64,
        )
        if logits.size != len(records):
            raise CandidateBindingError(
                f"{cset.question_id}: missing probe_logit scores for evaluation"
            )

        b_val = float(ys[0])  # candidate_rank == 1 == retrieval rank-one baseline
        min_logit = float(np.min(logits))
        tied_mask = logits == min_logit
        f_val = float(np.mean(ys[tied_mask]))
        oracle_val = float(np.min(ys))
        uniform_val = float(np.mean(ys))

        if oracle_val < float(np.max(ys)):
            mixed_count += 1
        deltas.append(b_val - f_val)
        ceilings.append(b_val - oracle_val)
        baseline_failures.append(b_val)
        probe_failures.append(f_val)
        uniform_failures.append(uniform_val)

    if not deltas:
        raise CandidateBindingError("no populated candidate sets to evaluate")

    delta = float(np.mean(deltas))
    h_b = float(np.mean(ceilings))
    return {
        "n_questions": len(deltas),
        "n_mixed_questions": mixed_count,
        "baseline_B_failure_rate": float(np.mean(baseline_failures)),
        "frozen_probe_F_failure_rate": float(np.mean(probe_failures)),
        "uniform_failure_rate": float(np.mean(uniform_failures)),
        "delta_B_minus_F": delta,
        "opportunity_ceiling_H_B": h_b,
        "delta_le_H_B": bool(delta <= h_b + 1e-12),
    }
