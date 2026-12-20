"""Frozen configuration dataclasses for E4-R Phase 3B deterministic BM25 retrieval."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Any

SCHEMA_VERSION = "e4r-retrieval-phase3b-v1"


@dataclass(frozen=True)
class SegmentationConfig:
    """Deterministic passage windowing defaults pending real-corpus approval."""

    window_words: int = 150
    overlap_words: int = 30

    def __post_init__(self) -> None:
        if isinstance(self.window_words, bool) or self.window_words < 1:
            raise ValueError("window_words must be an integer >= 1")
        if isinstance(self.overlap_words, bool) or not (
            0 <= self.overlap_words < self.window_words
        ):
            raise ValueError("overlap_words must satisfy 0 <= overlap < window_words")

    @property
    def stride_words(self) -> int:
        """Number of words advanced between successive passage windows."""
        return self.window_words - self.overlap_words


@dataclass(frozen=True)
class TokenizationConfig:
    """Frozen Unicode, casefolding, and punctuation handling specification."""

    unicode_form: str = "NFKC"
    casefold: bool = True
    strip_combining_marks: bool = True
    non_alnum_separator: str = "space"
    drop_empty_tokens: bool = True

    def __post_init__(self) -> None:
        if self.unicode_form not in {"NFC", "NFKC", "NFD", "NFKD"}:
            raise ValueError(f"unsupported unicode_form: {self.unicode_form!r}")
        if self.non_alnum_separator != "space":
            raise ValueError("non_alnum_separator must be 'space'")
        if self.drop_empty_tokens is not True:
            raise ValueError("drop_empty_tokens must be True")


@dataclass(frozen=True)
class BM25Config:
    """Frozen positive-IDF Robertson/Sparck Jones BM25 parameters."""

    k1: float = 1.2
    b: float = 0.75
    idf_formulation: str = "positive_robertson_sparck_jones"
    query_term_weighting: str = "preserve_duplicates"
    only_positive_scores: bool = True
    score_atol: float = 1e-10

    def __post_init__(self) -> None:
        if isinstance(self.k1, bool) or self.k1 < 0.0:
            raise ValueError("k1 must be a finite float >= 0")
        if isinstance(self.b, bool) or not (0.0 <= self.b <= 1.0):
            raise ValueError("b must satisfy 0.0 <= b <= 1.0")
        if self.idf_formulation != "positive_robertson_sparck_jones":
            raise ValueError("idf_formulation must be positive_robertson_sparck_jones")
        if self.query_term_weighting != "preserve_duplicates":
            raise ValueError("query_term_weighting must be preserve_duplicates")
        if self.only_positive_scores is not True:
            raise ValueError("only_positive_scores must be True")
        if self.score_atol <= 0.0:
            raise ValueError("score_atol must be > 0")


@dataclass(frozen=True)
class CandidateConfig:
    """Candidate selection, deduplication, and tie-breaking policy."""

    retrieval_depth: int = 50
    final_distinct_passages: int = 4
    near_duplicate_rule: str = "token_jaccard_ge_threshold"
    near_duplicate_jaccard_threshold: float = 0.80
    remove_exact_duplicates: bool = True
    remove_near_duplicates: bool = True
    impose_article_diversity: bool = False
    tie_break_rule: str = "canonical_passage_id_asc"

    def __post_init__(self) -> None:
        if self.retrieval_depth < 1:
            raise ValueError("retrieval_depth must be >= 1")
        if self.final_distinct_passages < 1:
            raise ValueError("final_distinct_passages must be >= 1")
        if self.near_duplicate_rule != "token_jaccard_ge_threshold":
            raise ValueError("unsupported near_duplicate_rule")
        if not (0.0 < self.near_duplicate_jaccard_threshold <= 1.0):
            raise ValueError("near_duplicate_jaccard_threshold must lie in (0, 1]")
        if self.impose_article_diversity is not False:
            raise ValueError(
                "impose_article_diversity cannot be enabled without predeclaration"
            )
        if self.tie_break_rule != "canonical_passage_id_asc":
            raise ValueError("tie_break_rule must be canonical_passage_id_asc")


@dataclass(frozen=True)
class RetrievalPipelineConfig:
    """Complete frozen Phase 3B retrieval configuration."""

    schema: str = SCHEMA_VERSION
    segmentation: SegmentationConfig = SegmentationConfig()
    tokenization: TokenizationConfig = TokenizationConfig()
    bm25: BM25Config = BM25Config()
    candidates: CandidateConfig = CandidateConfig()

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration as a deterministic dictionary."""
        return asdict(self)

    def config_sha256(self) -> str:
        """Compute canonical SHA-256 digest of the serialized configuration."""
        payload = json.dumps(
            self.to_dict(), sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()
