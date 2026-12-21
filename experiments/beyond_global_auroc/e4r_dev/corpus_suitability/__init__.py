"""Offline CPU corpus-suitability and proxy retrieval-opportunity audit."""

from .reporting import render_suitability_markdown, write_suitability_outputs
from .suitability import (
    CORPUS_SUITABILITY_LABEL,
    SuitabilityQuestion,
    compute_proxy_opportunity_metrics,
    evaluate_corpus_suitability,
    evaluate_title_pool_coverage,
    is_strict_token_alias_match,
    load_corpus_normalized_titles,
    load_disjoint_triviaqa_train_sample,
    passage_matches_entity_title,
)

__all__ = [
    "CORPUS_SUITABILITY_LABEL",
    "SuitabilityQuestion",
    "compute_proxy_opportunity_metrics",
    "evaluate_corpus_suitability",
    "evaluate_title_pool_coverage",
    "is_strict_token_alias_match",
    "load_corpus_normalized_titles",
    "load_disjoint_triviaqa_train_sample",
    "passage_matches_entity_title",
    "render_suitability_markdown",
    "write_suitability_outputs",
]
