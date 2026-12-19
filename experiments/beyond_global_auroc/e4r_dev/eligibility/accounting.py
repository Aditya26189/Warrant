"""Attrition tables, policy decisions, selection-bias statistics, and sensitivity rows."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
import math
from statistics import mean, pstdev
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse

from .normalization import AmbiguityCatalog, conservative_norm
from .schema import (
    DECISION_A,
    DECISION_B,
    DECISION_C,
    DECISION_D,
    DECISION_LABELS,
    DecisionResult,
    REQUIRED_CAPACITY_ENTITIES,
    ScreeningItem,
)
from .screening import PolicyScreenResult, ScreeningRun

ATTRITION_COLUMNS = (
    "stage",
    "questions_remaining",
    "historical_clusters_remaining",
    "independent_candidate_components",
    "questions_removed_at_stage",
    "maximum_feasible_capacity",
    "notes",
)


def attrition_rows(result: PolicyScreenResult) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stage in result.attribution:
        row = asdict(stage)
        rows.append(
            {
                "stage": row["stage"],
                "questions_remaining": row["questions_remaining"],
                "historical_clusters_remaining": row[
                    "historical_clusters_remaining"
                ],
                "independent_candidate_components": row[
                    "independent_components"
                ],
                "questions_removed_at_stage": row["questions_removed_at_stage"],
                "maximum_feasible_capacity": row["max_feasible_capacity"],
                "notes": row["notes"],
            }
        )
    return rows


def policy_comparison_rows(
    residual_count: int,
    historical_clusters: int,
    conservative: PolicyScreenResult,
    strict: PolicyScreenResult,
) -> list[dict[str, Any]]:
    rows = [
        {
            "policy": "historical_residual_baseline",
            "description": "Full verified residual pool under legacy grouping only.",
            "questions_remaining": residual_count,
            "historical_clusters_remaining": historical_clusters,
            "independent_components": historical_clusters,
            "maximum_feasible_capacity": historical_clusters,
            "question_retention_of_residual": 1.0,
            "capacity_at_least_72": historical_clusters >= REQUIRED_CAPACITY_ENTITIES,
        }
    ]
    for result in (conservative, strict):
        retained = sum(len(component) for component in result.final_components)
        rows.append(
            {
                "policy": result.policy.name,
                "description": (
                    "Principal conservative screening policy."
                    if result.policy.name == "conservative"
                    else "Sensitivity policy with broader ambiguity quarantine and 0.80 near-duplicate threshold."
                ),
                "questions_remaining": retained,
                "historical_clusters_remaining": result.component_analysis[
                    "historical_clusters_remaining"
                ],
                "independent_components": len(result.final_components),
                "maximum_feasible_capacity": len(result.final_components),
                "question_retention_of_residual": (
                    retained / residual_count if residual_count else 0.0
                ),
                "capacity_at_least_72": len(result.final_components)
                >= REQUIRED_CAPACITY_ENTITIES,
            }
        )
    return rows


def sensitivity_rows(run: ScreeningRun) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for threshold_key in sorted(run.sensitivity, key=float):
        result = run.sensitivity[threshold_key]
        view = result.near_view.diagnostics
        retained = sum(len(component) for component in result.final_components)
        stage_by_name = {row.stage: row for row in result.attribution}
        rows.append(
            {
                "token_threshold": float(threshold_key),
                "char_threshold": result.policy.char_ngram_threshold,
                "near_duplicate_exposure_pairs": view["exposure_match_pairs"],
                "residuals_with_near_duplicate_exposure": view[
                    "residuals_with_exposure_match"
                ],
                "residual_near_duplicate_links": view[
                    "residual_near_duplicate_links"
                ],
                "questions_removed_at_near_duplicate_stage": stage_by_name[
                    "near_duplicates"
                ].questions_removed_at_stage,
                "questions_quarantined_for_ambiguity": stage_by_name[
                    "ambiguity_quarantine"
                ].questions_removed_at_stage,
                "questions_remaining": retained,
                "independent_components": len(result.final_components),
                "maximum_feasible_capacity": len(result.final_components),
                "capacity_at_least_72": len(result.final_components)
                >= REQUIRED_CAPACITY_ENTITIES,
            }
        )
    return rows


def _source_domain(question_source: str) -> str:
    raw = str(question_source or "").strip()
    if not raw:
        return "(missing)"
    parsed = urlparse(raw if "://" in raw else f"//{raw}")
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "(unparsed)"


def _continuous_metric(
    item: ScreeningItem,
    cluster_sizes: Mapping[str, int],
    catalog: AmbiguityCatalog,
) -> dict[str, float]:
    reasons = catalog.classify_surface(
        conservative_norm(item.primary_answer), strict=False
    )
    return {
        "question_words": float(len(item.question.split())),
        "question_chars": float(len(item.question.strip())),
        "answer_chars": float(len(item.primary_answer.strip())),
        "answer_alias_count_including_primary": float(len(item.aliases) + 1),
        "historical_cluster_size": float(cluster_sizes.get(item.historical_cluster_id, 0)),
        "numeric_or_date_answer": 1.0
        if {"numeric_only", "date_like"} & set(reasons)
        else 0.0,
        "entity_ambiguity_flag": 1.0 if reasons else 0.0,
    }


def _mean_and_smd(
    full_values: Sequence[float], retained_values: Sequence[float]
) -> dict[str, float | None]:
    if not full_values or not retained_values:
        return {
            "full_mean": mean(full_values) if full_values else None,
            "retained_mean": mean(retained_values) if retained_values else None,
            "full_sd": pstdev(full_values) if full_values else None,
            "retained_sd": pstdev(retained_values) if retained_values else None,
            "standardized_difference": None,
        }
    full_mean = mean(full_values)
    retained_mean = mean(retained_values)
    full_sd = pstdev(full_values)
    retained_sd = pstdev(retained_values)
    pooled = math.sqrt((full_sd**2 + retained_sd**2) / 2)
    standardized = (retained_mean - full_mean) / pooled if pooled > 0 else 0.0
    return {
        "full_mean": full_mean,
        "retained_mean": retained_mean,
        "full_sd": full_sd,
        "retained_sd": retained_sd,
        "standardized_difference": standardized,
    }


def _binary_smd(p_full: float, p_retained: float) -> float:
    variance = (p_full * (1 - p_full) + p_retained * (1 - p_retained)) / 2
    if variance <= 0:
        return 0.0 if p_full == p_retained else 0.0
    return (p_retained - p_full) / math.sqrt(variance)


def selection_bias_summary(
    residual: Sequence[ScreeningItem],
    catalog: AmbiguityCatalog,
    conservative: PolicyScreenResult,
) -> dict[str, Any]:
    retained_indices = set(conservative.final_active_indices)
    cluster_sizes = Counter(
        item.historical_cluster_id for item in residual
    )
    full_items = list(residual)
    retained_items = [
        item for index, item in enumerate(residual) if index in retained_indices
    ]
    full_metrics = [
        _continuous_metric(item, cluster_sizes, catalog) for item in full_items
    ]
    retained_metrics = [
        _continuous_metric(item, cluster_sizes, catalog) for item in retained_items
    ]
    metric_names = list(full_metrics[0].keys()) if full_metrics else []
    continuous: dict[str, Any] = {}
    for metric in metric_names:
        full_values = [row[metric] for row in full_metrics]
        retained_values = [row[metric] for row in retained_metrics]
        summary = _mean_and_smd(full_values, retained_values)
        is_binary = metric in {
            "numeric_or_date_answer",
            "entity_ambiguity_flag",
        }
        if is_binary:
            p_full = mean(full_values) if full_values else 0.0
            p_retained = mean(retained_values) if retained_values else 0.0
            summary["binary"] = True
            summary["full_proportion"] = p_full
            summary["retained_proportion"] = p_retained
            summary["standardized_difference"] = _binary_smd(p_full, p_retained)
        continuous[metric] = summary

    def categorical_summary(values_full: Sequence[str], values_retained: Sequence[str]) -> dict[str, Any]:
        full_counts = Counter(values_full)
        retained_counts = Counter(values_retained)
        levels = sorted(set(full_counts) | set(retained_counts))
        total_full = len(values_full)
        total_retained = len(values_retained)
        overall_retention = total_retained / total_full if total_full else 0.0
        rows: list[dict[str, Any]] = []
        for level in levels:
            n_full = full_counts.get(level, 0)
            n_retained = retained_counts.get(level, 0)
            share_full = n_full / total_full if total_full else 0.0
            share_retained = n_retained / total_retained if total_retained else 0.0
            retention_rate = n_retained / n_full if n_full else 0.0
            overall_exclusion = 1.0 - overall_retention
            category_exclusion = 1.0 - retention_rate
            rows.append(
                {
                    "category": level,
                    "residual_questions": n_full,
                    "retained_questions": n_retained,
                    "residual_share": share_full,
                    "retained_share": share_retained,
                    "retention_rate": retention_rate,
                    "exclusion_rate": category_exclusion,
                    "excess_exclusion_percentage_points": (
                        category_exclusion - overall_exclusion
                    )
                    * 100.0,
                    "share_shift_percentage_points": (
                        share_retained - share_full
                    )
                    * 100.0,
                    "standardized_difference": _binary_smd(
                        share_full, share_retained
                    ),
                }
            )
        rows.sort(key=lambda row: row["residual_questions"], reverse=True)
        return {
            "residual_questions": total_full,
            "retained_questions": total_retained,
            "overall_retention_rate": overall_retention,
            "overall_exclusion_rate": 1.0 - overall_retention,
            "levels": rows,
        }

    source_full = [_source_domain(item.question_source) for item in full_items]
    source_retained = [_source_domain(item.question_source) for item in retained_items]
    answer_type_full = [item.answer_type or "(missing)" for item in full_items]
    answer_type_retained = [
        item.answer_type or "(missing)" for item in retained_items
    ]
    return {
        "groups": {
            "residual_questions": len(full_items),
            "conservative_retained_questions": len(retained_items),
            "conservative_retention_rate": (
                len(retained_items) / len(full_items) if full_items else 0.0
            ),
        },
        "continuous_and_binary": continuous,
        "question_source_domain": categorical_summary(
            source_full, source_retained
        ),
        "answer_type": categorical_summary(
            answer_type_full, answer_type_retained
        ),
        "notes": (
            "Descriptive standardized differences only; no model score, "
            "correctness outcome, or causal claim is used. Question-source "
            "categories are domain-aggregated and redact individual URLs."
        ),
    }


def build_decision(
    *,
    residual_questions: int,
    historical_clusters: int,
    run: ScreeningRun,
    exposure_coverage_complete: bool,
    missing_evidence: Sequence[str] = (),
    certification_status: str = "MISSING",
    s0_passed: bool = True,
) -> DecisionResult:
    conservative_capacity = len(run.conservative.final_components)
    conservative_questions = sum(
        len(component) for component in run.conservative.final_components
    )
    missing = tuple(missing_evidence)
    if not s0_passed:
        missing = missing + ("Phase 2 S0 verified residual reconstruction failed",)
    if not exposure_coverage_complete:
        missing = missing + ("Authorized exposure coverage is incomplete",)
    if missing:
        decision = DECISION_C
        rationale = (
            "Required provenance or exposure evidence is missing or inconsistent; "
            "capacity cannot be treated as reliably determined.",
            *missing,
        )
        next_action = (
            "Restore or certify the specific missing exposure/provenance artifact, "
            "then rerun the frozen screening rules at a new destination."
        )
    elif conservative_capacity < REQUIRED_CAPACITY_ENTITIES:
        decision = DECISION_A
        rationale = (
            f"Only {conservative_capacity} conservative independent components remain, "
            f"below the required {REQUIRED_CAPACITY_ENTITIES} separate entities.",
            "Do not loosen rules, split graph components, or pad the cohort to reach 72.",
            "Historical residual capacity was "
            f"{historical_clusters} historical clusters from {residual_questions} questions.",
        )
        next_action = (
            "Stop the proposed 8-smoke/64-development cohort; any redesigned study "
            "requires a new predeclared protocol and new eligible data, not threshold tuning."
        )
    elif certification_status == "VERIFIED_INDEPENDENT":
        decision = DECISION_D
        rationale = (
            f"{conservative_capacity} conservative independent components remain and "
            "an independent certification has been supplied.",
            "This task itself did not grant GPU or model-experiment authorization.",
        )
        next_action = "Proceed only under the independently certified study scope; B1/B4/publication gates still apply."
    else:
        decision = DECISION_B
        rationale = (
            f"{conservative_capacity} conservative independent components remain, "
            f"meeting the {REQUIRED_CAPACITY_ENTITIES}-entity capacity threshold.",
            "Independent eligibility certification is still missing; this screening and test suite cannot self-certify.",
            "Prepare an unsigned aggregate-only custodian request without identifying the final 72.",
        )
        next_action = (
            "Obtain independent signed aggregate certification of historical exposure "
            "and entity disambiguation, then address B1/B4/publication gates before any GPU run."
        )
    return DecisionResult(
        decision=decision,
        label=DECISION_LABELS[decision],
        conservative_questions_remaining=conservative_questions,
        conservative_components_remaining=conservative_capacity,
        conservative_capacity=conservative_capacity,
        historical_capacity=historical_clusters,
        exposure_coverage_complete=exposure_coverage_complete,
        certification_status=certification_status,
        rationale=tuple(rationale),
        missing_evidence=missing,
        smallest_next_action=next_action,
    )
