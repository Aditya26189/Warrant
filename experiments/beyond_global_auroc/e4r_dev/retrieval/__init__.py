"""Isolated Phase 3B deterministic BM25 retrieval package for Warrant E4-R."""

from __future__ import annotations

from .bm25 import BM25Index
from .candidates import (
    CandidateScoreRecord,
    CandidateSet,
    CandidateSlot,
    FUTURE_SELECTOR_POLICIES,
    build_candidate_set,
    evaluate_selector_endpoints,
    retrieve_candidates,
    verify_candidate_score_binding,
)
from .chunking import (
    PassageRecord,
    compute_passage_id,
    segment_corpus,
    segment_document,
)
from .config import (
    BM25Config,
    CandidateConfig,
    RetrievalPipelineConfig,
    SCHEMA_VERSION,
    SegmentationConfig,
    TokenizationConfig,
)
from .corpus import (
    CorpusCollection,
    CorpusDocument,
    compute_corpus_digest,
    compute_document_digest,
    ingest_corpus_records,
    load_corpus_jsonl,
)
from .deduplication import (
    DeduplicationResult,
    DuplicateEvent,
    OverlappingChunkRecord,
    filter_and_record_duplicates,
    token_set_jaccard,
)
from .indexing import INDEX_MANIFEST_SCHEMA, load_index, save_index
from .provenance import (
    CandidateBindingError,
    CorpusIntegrityError,
    CorpusValidationError,
    IndexIntegrityError,
    Phase3BError,
    RetrievalError,
    UnauthorizedInputError,
)
from .reporting import PACKAGE_REL, run_phase3b_suite, validate_output_destination
from .retrieval import QuestionQuery, RetrievalHit, RetrievalResult, retrieve_top_k
from .tokenizer import TokenizationResult, exact_dedup_text, tokenize, tokenize_with_info
from .validation import (
    BruteForceBM25Reference,
    SYNTHETIC_BENCHMARK_LABEL,
    brute_force_bm25_scores,
    compare_index_with_brute_force,
    generate_synthetic_corpus,
    generate_synthetic_queries,
    run_scale_benchmark,
    verify_label_independence,
    verify_short_and_boundary_invariants,
)

__all__ = [
    "BM25Config",
    "BM25Index",
    "BruteForceBM25Reference",
    "CandidateBindingError",
    "CandidateConfig",
    "CandidateScoreRecord",
    "CandidateSet",
    "CandidateSlot",
    "CorpusCollection",
    "CorpusDocument",
    "CorpusIntegrityError",
    "CorpusValidationError",
    "DeduplicationResult",
    "DuplicateEvent",
    "FUTURE_SELECTOR_POLICIES",
    "INDEX_MANIFEST_SCHEMA",
    "IndexIntegrityError",
    "OverlappingChunkRecord",
    "PACKAGE_REL",
    "PassageRecord",
    "Phase3BError",
    "QuestionQuery",
    "RetrievalError",
    "RetrievalHit",
    "RetrievalPipelineConfig",
    "RetrievalResult",
    "SCHEMA_VERSION",
    "SYNTHETIC_BENCHMARK_LABEL",
    "SegmentationConfig",
    "TokenizationConfig",
    "TokenizationResult",
    "UnauthorizedInputError",
    "brute_force_bm25_scores",
    "build_candidate_set",
    "compare_index_with_brute_force",
    "compute_corpus_digest",
    "compute_document_digest",
    "compute_passage_id",
    "evaluate_selector_endpoints",
    "exact_dedup_text",
    "filter_and_record_duplicates",
    "generate_synthetic_corpus",
    "generate_synthetic_queries",
    "ingest_corpus_records",
    "load_corpus_jsonl",
    "load_index",
    "retrieve_candidates",
    "retrieve_top_k",
    "run_phase3b_suite",
    "run_scale_benchmark",
    "save_index",
    "segment_corpus",
    "segment_document",
    "token_set_jaccard",
    "tokenize",
    "tokenize_with_info",
    "validate_output_destination",
    "verify_candidate_score_binding",
    "verify_label_independence",
    "verify_short_and_boundary_invariants",
]
