"""Deterministic exact/near-duplicate filtering and same-article/overlap tracking."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from .config import CandidateConfig
from .retrieval import RetrievalHit


@dataclass(frozen=True)
class DuplicateEvent:
    """Audit record for an exact or near-duplicate passage detected in top-k."""

    passage_id: str
    original_rank: int
    reason: str
    matched_passage_id: str
    jaccard_similarity: float


@dataclass(frozen=True)
class OverlappingChunkRecord:
    """Record noting overlapping word spans from the same source document."""

    passage_id_a: str
    passage_id_b: str
    doc_id: str
    word_overlap: int


@dataclass(frozen=True)
class DeduplicationResult:
    """Qualifying candidates plus duplicate and article/chunk-overlap telemetry."""

    qualifying_hits: tuple[RetrievalHit, ...]
    duplicate_events: tuple[DuplicateEvent, ...]
    exact_duplicates_removed: int
    near_duplicates_removed: int
    repeated_source_articles: dict[str, int]
    overlapping_chunks_retained: tuple[OverlappingChunkRecord, ...]


def token_set_jaccard(tokens_a: Sequence[str], tokens_b: Sequence[str]) -> float:
    """Compute exact Jaccard similarity over unique normalized token sets."""
    set_a = frozenset(tokens_a)
    set_b = frozenset(tokens_b)
    if not set_a and not set_b:
        return 1.0
    union = len(set_a | set_b)
    if union == 0:
        return 0.0
    return float(len(set_a & set_b) / union)


def _find_overlaps(hits: Sequence[RetrievalHit]) -> tuple[OverlappingChunkRecord, ...]:
    records: list[OverlappingChunkRecord] = []
    for i, left in enumerate(hits):
        for right in hits[i + 1 :]:
            if left.doc_id != right.doc_id:
                continue
            overlap = min(left.word_end, right.word_end) - max(
                left.word_start, right.word_start
            )
            if overlap > 0:
                records.append(
                    OverlappingChunkRecord(
                        passage_id_a=left.passage_id,
                        passage_id_b=right.passage_id,
                        doc_id=left.doc_id,
                        word_overlap=overlap,
                    )
                )
    return tuple(records)


def filter_and_record_duplicates(
    hits: Sequence[RetrievalHit],
    config: CandidateConfig | None = None,
) -> DeduplicationResult:
    """Filter exact/near duplicates deterministically and record source overlaps.

    Note: ``impose_article_diversity`` is ``False`` by policy, so repeated articles
    and valid sliding-window overlapping chunks are retained when non-duplicate
    and explicitly recorded in telemetry.
    """
    cfg = config or CandidateConfig()
    kept_all: list[RetrievalHit] = []
    kept_token_sets: list[frozenset[str]] = []
    seen_exact: dict[str, str] = {}
    seen_token_tuples: dict[tuple[str, ...], str] = {}
    events: list[DuplicateEvent] = []
    exact_removed = 0
    near_removed = 0

    for hit in hits:
        matched_exact = seen_exact.get(hit.exact_dedup_sha256)
        if matched_exact is None and hit.normalized_tokens:
            matched_exact = seen_token_tuples.get(hit.normalized_tokens)
        if matched_exact is not None and cfg.remove_exact_duplicates:
            exact_removed += 1
            events.append(
                DuplicateEvent(
                    passage_id=hit.passage_id,
                    original_rank=hit.original_rank,
                    reason="exact_duplicate",
                    matched_passage_id=matched_exact,
                    jaccard_similarity=1.0,
                )
            )
            continue

        hit_set = frozenset(hit.normalized_tokens)
        near_match_id: str | None = None
        near_sim = 0.0
        for prior, prior_set in zip(kept_all, kept_token_sets, strict=True):
            if not hit_set and not prior_set:
                sim = 1.0
            else:
                union = len(hit_set | prior_set)
                sim = float(len(hit_set & prior_set) / union) if union else 0.0
            if sim >= cfg.near_duplicate_jaccard_threshold:
                near_match_id = prior.passage_id
                near_sim = sim
                break

        if near_match_id is not None:
            events.append(
                DuplicateEvent(
                    passage_id=hit.passage_id,
                    original_rank=hit.original_rank,
                    reason="near_duplicate",
                    matched_passage_id=near_match_id,
                    jaccard_similarity=near_sim,
                )
            )
            if cfg.remove_near_duplicates:
                near_removed += 1
                continue

        kept_all.append(hit)
        kept_token_sets.append(hit_set)
        seen_exact.setdefault(hit.exact_dedup_sha256, hit.passage_id)
        if hit.normalized_tokens:
            seen_token_tuples.setdefault(hit.normalized_tokens, hit.passage_id)

    final_hits = tuple(kept_all[: cfg.final_distinct_passages])
    doc_counts = Counter(hit.doc_id for hit in final_hits)
    repeated_articles = {
        doc_id: count for doc_id, count in sorted(doc_counts.items()) if count > 1
    }
    overlaps = _find_overlaps(final_hits)

    return DeduplicationResult(
        qualifying_hits=final_hits,
        duplicate_events=tuple(events),
        exact_duplicates_removed=exact_removed,
        near_duplicates_removed=near_removed,
        repeated_source_articles=repeated_articles,
        overlapping_chunks_retained=overlaps,
    )
