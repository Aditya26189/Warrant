"""Frozen data contracts and predeclared rules for E4-R Phase 2 screening.

The constants in this module were fixed before computing any empirical
retention, component, bias, or sensitivity result. They are intentionally
conservative and deterministic; changing them requires a new rules version and
regenerated artifacts under a new destination.
"""

from __future__ import annotations

from dataclasses import dataclass

RULES_SCHEMA = "e4r-conservative-screening-rules-v1"
RESULTS_SCHEMA = "e4r-conservative-screening-results-v1"
OUTPUT_SCHEMA = "e4r-phase2-private-outputs-v1"

REQUIRED_SMOKE_ENTITIES = 8
REQUIRED_DEV_ENTITIES = 64
REQUIRED_CAPACITY_ENTITIES = 72

NEAR_DUP_PRIMARY_THRESHOLD = 0.85
NEAR_DUP_SENSITIVITY_THRESHOLDS = (0.80, 0.85, 0.90, 0.95)
CHAR_NGRAM_SIZE = 5
CHAR_NGRAM_THRESHOLD = 0.92
FREQUENT_PRIMARY_OCCURRENCE_THRESHOLD = 5
FREQUENT_ALIAS_OCCURRENCE_THRESHOLD = 5
SHORT_SINGLE_TOKEN_MAX_LENGTH = 3

AMBIGUOUS_SURFACE_LEXICON = frozenset(
    {
        "washington",
        "victoria",
        "jordan",
        "mercury",
        "may",
        "united",
        "january",
        "february",
        "march",
        "april",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    }
)

DECISION_A = "A"
DECISION_B = "B"
DECISION_C = "C"
DECISION_D = "D"

DECISION_LABELS = {
    DECISION_A: "INSUFFICIENT CANDIDATE CAPACITY",
    DECISION_B: "CANDIDATE CAPACITY AVAILABLE / CERTIFICATION PENDING",
    DECISION_C: "PROVENANCE OR EXPOSURE EVIDENCE INCOMPLETE",
    DECISION_D: "ELIGIBILITY INDEPENDENTLY CERTIFIED",
}

OUTPUT_FILES = (
    "phase2_summary.md",
    "eligibility_screen.md",
    "exposure_inventory.csv",
    "attrition.csv",
    "contamination_summary.json",
    "component_analysis.json",
    "normalization_comparison.md",
    "selection_bias.md",
    "sensitivity_analysis.md",
    "adversarial_review.md",
    "test_results.json",
    "reproducibility_manifest.json",
    "decision.md",
    "digest_manifest.json",
)

FIGURE_FILES = (
    "attrition.png",
    "component_size_distribution.png",
    "conservative_vs_historical_retention.png",
    "exclusion_reasons.png",
    "near_duplicate_sensitivity.png",
)


@dataclass(frozen=True)
class ScreeningItem:
    """One residual candidate or one documented exposure question.

    ``aliases`` contains only non-primary raw alias surfaces after exact-string
    deduplication against the primary answer. ``source_memberships`` records
    aggregate source labels for exposures and is empty for residual candidates.
    """

    question_id: str
    question: str
    question_source: str
    answer_type: str
    aliases: tuple[str, ...]
    primary_answer: str
    historical_cluster_id: str
    source_memberships: tuple[str, ...] = ()
    partition: str = ""
    is_residual: bool = True


@dataclass(frozen=True)
class ScreeningPolicy:
    """Frozen policy parameters for conservative and strict analyses."""

    name: str
    near_dup_token_threshold: float
    char_ngram_threshold: float | None
    quarantine_primary_ambiguity: bool
    quarantine_alias_edges: bool
    strict_broad_ambiguity: bool


CONSERVATIVE_POLICY = ScreeningPolicy(
    name="conservative",
    near_dup_token_threshold=NEAR_DUP_PRIMARY_THRESHOLD,
    char_ngram_threshold=CHAR_NGRAM_THRESHOLD,
    quarantine_primary_ambiguity=True,
    quarantine_alias_edges=True,
    strict_broad_ambiguity=False,
)

STRICT_POLICY = ScreeningPolicy(
    name="strict",
    near_dup_token_threshold=NEAR_DUP_SENSITIVITY_THRESHOLDS[0],
    char_ngram_threshold=CHAR_NGRAM_THRESHOLD,
    quarantine_primary_ambiguity=True,
    quarantine_alias_edges=True,
    strict_broad_ambiguity=True,
)


@dataclass(frozen=True)
class ExposureNearMatch:
    """Best or threshold-qualified near-duplicate similarity for one pair."""

    exposure_question_id: str
    token_jaccard: float
    char_jaccard: float
    same_template: bool


@dataclass(frozen=True)
class ResidualNearLink:
    """A residual-to-residual near-duplicate similarity above a threshold."""

    left_index: int
    right_index: int
    token_jaccard: float
    char_jaccard: float
    same_template: bool


@dataclass(frozen=True)
class ResidualEdge:
    """One deterministic undirected edge between residual candidate indices."""

    left_index: int
    right_index: int
    edge_type: str
    token_jaccard: float = 0.0
    char_jaccard: float = 0.0


@dataclass(frozen=True)
class StageAccounting:
    """Sequential attrition row for the principal conservative policy."""

    stage: str
    questions_remaining: int
    historical_clusters_remaining: int
    independent_components: int
    questions_removed_at_stage: int
    max_feasible_capacity: int
    notes: str


@dataclass(frozen=True)
class DecisionResult:
    """Primary feasibility decision and its auditable support."""

    decision: str
    label: str
    conservative_questions_remaining: int
    conservative_components_remaining: int
    conservative_capacity: int
    historical_capacity: int
    exposure_coverage_complete: bool
    certification_status: str
    rationale: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    smallest_next_action: str
