from __future__ import annotations

from types import SimpleNamespace

import math

from .helpers import make_exposure, make_item
from experiments.beyond_global_auroc.e4r_dev.eligibility.accounting import (
    ATTRITION_COLUMNS,
    _binary_smd,
    attrition_rows,
    build_decision,
    policy_comparison_rows,
    selection_bias_summary,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.normalization import (
    AmbiguityCatalog,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.schema import (
    DECISION_A,
    DECISION_B,
    DECISION_C,
    DECISION_D,
    DECISION_LABELS,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.screening import run_screening


def _decision_run(component_count: int, questions_per_component: int = 1):
    components = tuple(
        tuple(range(index * questions_per_component, (index + 1) * questions_per_component))
        for index in range(component_count)
    )
    return SimpleNamespace(
        conservative=SimpleNamespace(
            final_components=components,
            final_active_indices=tuple(
                member for component in components for member in component
            ),
        )
    )


def test_decision_a_below_required_capacity_even_with_complete_coverage() -> None:
    result = build_decision(
        residual_questions=2470,
        historical_clusters=2031,
        run=_decision_run(71, 2),
        exposure_coverage_complete=True,
        certification_status="UNKNOWN",
    )
    assert result.decision == DECISION_A
    assert result.label == DECISION_LABELS[DECISION_A]
    assert result.conservative_capacity == 71
    assert result.conservative_questions_remaining == 142
    assert result.historical_capacity == 2031
    assert "below the required 72" in result.rationale[0]


def test_decision_b_at_exactly_72_without_independent_certification() -> None:
    result = build_decision(
        residual_questions=100,
        historical_clusters=90,
        run=_decision_run(72),
        exposure_coverage_complete=True,
        certification_status="UNKNOWN",
    )
    assert result.decision == DECISION_B
    assert result.conservative_capacity == 72
    assert "meeting the 72-entity capacity threshold" in result.rationale[0]
    assert "cannot self-certify" in result.rationale[1]


def test_decision_c_takes_precedence_when_exposure_coverage_is_incomplete() -> None:
    result = build_decision(
        residual_questions=100,
        historical_clusters=90,
        run=_decision_run(80),
        exposure_coverage_complete=False,
        certification_status="UNKNOWN",
    )
    assert result.decision == DECISION_C
    assert result.exposure_coverage_complete is False
    assert "Authorized exposure coverage is incomplete" in result.missing_evidence


def test_decision_c_takes_precedence_when_missing_evidence_is_supplied() -> None:
    result = build_decision(
        residual_questions=100,
        historical_clusters=90,
        run=_decision_run(10),
        exposure_coverage_complete=True,
        missing_evidence=("synthetic missing manifest",),
        certification_status="VERIFIED_INDEPENDENT",
    )
    assert result.decision == DECISION_C
    assert "synthetic missing manifest" in result.missing_evidence


def test_decision_c_when_s0_fails_even_with_capacity() -> None:
    result = build_decision(
        residual_questions=100,
        historical_clusters=90,
        run=_decision_run(90),
        exposure_coverage_complete=True,
        certification_status="UNKNOWN",
        s0_passed=False,
    )
    assert result.decision == DECISION_C
    assert any("S0" in item for item in result.missing_evidence)


def test_decision_d_requires_verified_independent_certification() -> None:
    result = build_decision(
        residual_questions=100,
        historical_clusters=90,
        run=_decision_run(72),
        exposure_coverage_complete=True,
        certification_status="VERIFIED_INDEPENDENT",
    )
    assert result.decision == DECISION_D
    assert result.label == DECISION_LABELS[DECISION_D]
    assert "did not grant GPU" in result.rationale[1]


def test_binary_smd_is_zero_for_constant_groups_and_signed_otherwise() -> None:
    assert _binary_smd(0.0, 0.0) == 0.0
    assert _binary_smd(0.5, 0.5) == 0.0
    assert _binary_smd(0.2, 0.8) > 0
    assert _binary_smd(0.8, 0.2) < 0


def test_selection_bias_summary_is_descriptive_and_handles_categories() -> None:
    residual = [
        make_item(
            "r1",
            "amber birch signal",
            "Alpha",
            question_source="https://www.example.org/a/b",
            answer_type="person",
            is_residual=True,
        ),
        make_item(
            "r2",
            "cedar dahlia signal",
            "Washington",
            question_source="https://other.test/c",
            answer_type="location",
            is_residual=True,
        ),
        make_item(
            "r3",
            "xylophone zephyr vortex",
            "Charlie",
            question_source="https://other.test/c",
            answer_type="other",
            is_residual=True,
        ),
    ]
    catalog = AmbiguityCatalog()
    fake_selected = SimpleNamespace(final_active_indices=(0,))
    summary = selection_bias_summary(residual, catalog, fake_selected)
    assert summary["groups"]["residual_questions"] == 3
    assert summary["groups"]["conservative_retained_questions"] == 1
    assert summary["groups"]["conservative_retention_rate"] == 1 / 3
    source_levels = {row["category"]: row for row in summary["question_source_domain"]["levels"]}
    assert set(source_levels) == {"example.org", "other.test"}
    assert source_levels["example.org"]["retained_questions"] == 1
    answer_levels = {row["category"]: row for row in summary["answer_type"]["levels"]}
    assert answer_levels["person"]["retention_rate"] == 1.0
    assert "correctness outcome" in summary["notes"]
    for values in summary["continuous_and_binary"].values():
        if values.get("standardized_difference") is not None:
            assert math.isfinite(values["standardized_difference"])


def test_selection_bias_summary_handles_no_retained_questions() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha")]
    fake_selected = SimpleNamespace(final_active_indices=())
    summary = selection_bias_summary(residual, AmbiguityCatalog(), fake_selected)
    assert summary["groups"]["conservative_retained_questions"] == 0
    assert summary["groups"]["conservative_retention_rate"] == 0.0
    assert all(
        row["retained_questions"] == 0
        for row in summary["question_source_domain"]["levels"]
    )


def test_policy_comparison_and_attrition_rows_expose_required_columns() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha")]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Delta")]
    run = run_screening(residual, exposures, AmbiguityCatalog())
    rows = attrition_rows(run.conservative)
    assert set(rows[0]) == set(ATTRITION_COLUMNS)
    comparison = policy_comparison_rows(
        len(residual), 1, run.conservative, run.strict
    )
    assert [row["policy"] for row in comparison] == [
        "historical_residual_baseline",
        "conservative",
        "strict",
    ]
    assert comparison[0]["capacity_at_least_72"] is False
    assert comparison[1]["question_retention_of_residual"] == 1.0
