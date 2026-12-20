"""Top-k deterministic BM25 retrieval enforcing strict question-only input barriers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .bm25 import BM25Index
from .provenance import sha256_text, validate_query_input
from .tokenizer import tokenize_with_info


@dataclass(frozen=True)
class QuestionQuery:
    """Clean question-only query record containing no answers, aliases, or scores."""

    question_id: str
    question_text: str

    def __post_init__(self) -> None:
        validate_query_input(
            {"question_id": self.question_id, "question_text": self.question_text}
        )


@dataclass(frozen=True)
class RetrievalHit:
    """Single top-k BM25 passage hit retaining original score and 1-based rank."""

    passage_id: str
    doc_id: str
    doc_title: str
    chunk_index: int
    word_start: int
    word_end: int
    original_rank: int
    bm25_score: float
    text: str
    normalized_tokens: tuple[str, ...]
    exact_dedup_sha256: str
    passage_digest: str
    is_short_document: bool
    is_final_fragment: bool


@dataclass(frozen=True)
class RetrievalResult:
    """Deterministic top-k retrieval payload prior to candidate deduplication."""

    question_id: str
    query_text: str
    query_tokens: tuple[str, ...]
    empty_query: bool
    corpus_id: str
    source_revision: str
    corpus_digest: str
    retrieval_depth_requested: int
    hits: tuple[RetrievalHit, ...]


def retrieve_top_k(
    index: BM25Index,
    query: str | Mapping[str, Any] | QuestionQuery,
    *,
    top_k: int | None = None,
) -> RetrievalResult:
    """Retrieve the highest-ranked ``top_k`` passages using original question text only."""
    qid, raw_text = validate_query_input(query)
    resolved_qid = qid if qid is not None else f"q_{sha256_text(raw_text)[:12]}"
    depth = top_k if top_k is not None else index.config.candidates.retrieval_depth

    tok_result = tokenize_with_info(raw_text, index.config.tokenization)
    if tok_result.is_empty:
        return RetrievalResult(
            question_id=resolved_qid,
            query_text=raw_text,
            query_tokens=(),
            empty_query=True,
            corpus_id=index.corpus_id,
            source_revision=index.source_revision,
            corpus_digest=index.corpus_digest,
            retrieval_depth_requested=depth,
            hits=(),
        )

    ranked = index.rank_tokens(tok_result.tokens, top_k=depth)
    hits: list[RetrievalHit] = []
    for rank_idx, (passage_idx, score) in enumerate(ranked, start=1):
        passage = index.passages[passage_idx]
        hits.append(
            RetrievalHit(
                passage_id=passage.passage_id,
                doc_id=passage.doc_id,
                doc_title=passage.doc_title,
                chunk_index=passage.chunk_index,
                word_start=passage.word_start,
                word_end=passage.word_end,
                original_rank=rank_idx,
                bm25_score=score,
                text=passage.text,
                normalized_tokens=passage.normalized_tokens,
                exact_dedup_sha256=passage.exact_dedup_sha256,
                passage_digest=passage.passage_digest,
                is_short_document=passage.is_short_document,
                is_final_fragment=passage.is_final_fragment,
            )
        )

    return RetrievalResult(
        question_id=resolved_qid,
        query_text=raw_text,
        query_tokens=tok_result.tokens,
        empty_query=False,
        corpus_id=index.corpus_id,
        source_revision=index.source_revision,
        corpus_digest=index.corpus_digest,
        retrieval_depth_requested=depth,
        hits=tuple(hits),
    )
