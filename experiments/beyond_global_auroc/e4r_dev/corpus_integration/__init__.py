"""Isolated Phase 3C bounded real-corpus sharded BM25 integration package."""

from __future__ import annotations

from .contract_audit import (
    EXPECTED_PHASE3B_COMMIT,
    EXPECTED_PHASE3B_CONFIG_SHA256,
    PHASE3B_PACKAGE_REL,
    verify_phase3b_contract,
)
from .diagnostics import (
    ORDINARY_ENGINEERING_QUERIES,
    REAL_EDGE_QUERIES,
    build_frozen_query_manifest,
    collect_prefix_until_passages,
    evaluate_full_index_suite,
    verify_hits_against_raw_parquet,
    verify_prefix_exhaustive_brute_force,
)
from .reporting import PHASE3C_PACKAGE_REL, run_phase3c_suite
from .sharded_index import (
    GlobalHitDebugInfo,
    ResourceBudget,
    ResourceBudgetExceededError,
    SHARDED_INDEX_SCHEMA,
    ShardedBM25Index,
    build_sharded_bm25_index,
    load_sharded_index,
)
from .wikitext_stream import (
    PINNED_BASE_URL,
    PINNED_CONFIG,
    PINNED_DATASET_ID,
    PINNED_FILES,
    PINNED_LICENSE,
    PINNED_REVISION,
    StreamAccounting,
    StreamedArticle,
    assemble_article_body_text,
    classify_wikitext_line,
    compute_wikitext_doc_id,
    iter_streamed_articles,
    resolve_article_body_from_parquet,
    verify_pinned_wikitext_files,
)

__all__ = [
    "EXPECTED_PHASE3B_COMMIT",
    "EXPECTED_PHASE3B_CONFIG_SHA256",
    "GlobalHitDebugInfo",
    "ORDINARY_ENGINEERING_QUERIES",
    "PHASE3B_PACKAGE_REL",
    "PHASE3C_PACKAGE_REL",
    "PINNED_BASE_URL",
    "PINNED_CONFIG",
    "PINNED_DATASET_ID",
    "PINNED_FILES",
    "PINNED_LICENSE",
    "PINNED_REVISION",
    "REAL_EDGE_QUERIES",
    "ResourceBudget",
    "ResourceBudgetExceededError",
    "SHARDED_INDEX_SCHEMA",
    "ShardedBM25Index",
    "StreamAccounting",
    "StreamedArticle",
    "assemble_article_body_text",
    "build_frozen_query_manifest",
    "build_sharded_bm25_index",
    "classify_wikitext_line",
    "collect_prefix_until_passages",
    "compute_wikitext_doc_id",
    "evaluate_full_index_suite",
    "iter_streamed_articles",
    "load_sharded_index",
    "resolve_article_body_from_parquet",
    "run_phase3c_suite",
    "verify_hits_against_raw_parquet",
    "verify_phase3b_contract",
    "verify_pinned_wikitext_files",
    "verify_prefix_exhaustive_brute_force",
]
