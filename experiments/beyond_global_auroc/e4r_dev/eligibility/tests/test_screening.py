from __future__ import annotations

from .helpers import make_exposure, make_item
from experiments.beyond_global_auroc.e4r_dev.eligibility.accounting import (
    attrition_rows,
    sensitivity_rows,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.normalization import (
    AmbiguityCatalog,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.screening import run_screening


def _run(residual, exposures, catalog=None):
    return run_screening(
        residual,
        exposures,
        catalog or AmbiguityCatalog(),
    )


def test_identifier_overlap_removes_residual_at_identifier_stage() -> None:
    residual = [make_item("q1", "amber birch signal")]
    exposures = [
        make_exposure("q1", "different exposure wording", memberships=("assigned_test",))
    ]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.identifier is True
    assert direct.identifier_sources == frozenset({"assigned_test"})
    rows = attrition_rows(run.conservative)
    assert rows[1]["stage"] == "identifier_overlap"
    assert rows[1]["questions_removed_at_stage"] == 1
    assert run.conservative.final_components == ()


def test_conservative_question_normalization_matches_accent_and_punctuation() -> None:
    residual = [make_item("r1", "Zéphyr signal?")]
    exposures = [make_exposure("e1", "zephyr signal", "Bravo")]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.question_schemes
    assert "conservative" in direct.question_schemes
    rows = {row["stage"]: row for row in attrition_rows(run.conservative)}
    assert rows["question_normalization"]["questions_removed_at_stage"] == 1
    assert run.conservative.final_components == ()


def test_confirmed_primary_overlap_is_removed_with_confirmed_status() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha")]
    exposures = [make_exposure("e1", "cedar dahlia signal", "Alpha")]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.primary_match is True
    assert direct.primary_status == "confirmed"
    rows = {row["stage"]: row for row in attrition_rows(run.conservative)}
    assert rows["primary_answer_overlap"]["questions_removed_at_stage"] == 1
    assert run.conservative.final_components == ()


def test_ambiguous_primary_overlap_is_distinguished_but_still_removed() -> None:
    residual = [make_item("r1", "amber birch signal", "Washington")]
    exposures = [make_exposure("e1", "cedar dahlia signal", "Washington")]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.primary_match is True
    assert direct.primary_status == "ambiguous"
    assert "documented_ambiguous_surface" in direct.item_ambiguity_reasons
    assert run.conservative.final_components == ()


def test_alias_to_exposed_primary_is_reported_and_removed() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha", aliases=("Bravo",))]
    exposures = [
        make_exposure("e1", "cedar dahlia signal", "Bravo", memberships=("src_a",))
    ]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.alias_match is True
    assert direct.alias_status == "non_ambiguous_single_alias"
    assert direct.alias_categories == ("alias_to_exposed_primary",)
    assert direct.alias_sources == frozenset({"src_a"})
    assert run.conservative.final_components == ()


def test_primary_to_exposed_alias_is_reported_and_removed() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha")]
    exposures = [
        make_exposure("e1", "cedar dahlia signal", "Charlie", aliases=("Alpha",))
    ]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.alias_categories == ("primary_to_exposed_alias",)
    assert direct.alias_match is True
    assert run.conservative.final_components == ()


def test_alias_to_exposed_alias_is_reported_and_removed() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha", aliases=("Bravo",))]
    exposures = [
        make_exposure("e1", "cedar dahlia signal", "Charlie", aliases=("Bravo",))
    ]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.alias_categories == ("alias_to_exposed_alias",)
    assert direct.alias_match is True
    assert run.conservative.final_components == ()


def test_overlapping_direct_reasons_are_counted_once_in_sequential_attrition() -> None:
    residual = [make_item("q1", "Amber birch signal?", "Alpha")]
    exposures = [make_exposure("q1", "Amber birch signal?", "Alpha")]
    run = _run(residual, exposures)
    direct = run.conservative.direct[0]
    assert direct.identifier and direct.question_schemes and direct.primary_match
    assert len(direct.direct_reason_types) >= 3
    rows = attrition_rows(run.conservative)
    assert sum(row["questions_removed_at_stage"] for row in rows) == 1
    assert rows[-1]["questions_remaining"] == 0


def test_transitive_alias_component_removal_reports_indirect_question() -> None:
    residual = [
        make_item("r1", "amber birch signal", "Alpha", aliases=("Bravo",), cluster_id="c1"),
        make_item("r2", "cedar dahlia signal", "Bravo", cluster_id="c2"),
        make_item("r3", "xylophone zephyr vortex", "Charlie", cluster_id="c3"),
    ]
    exposures = [make_exposure("e1", "unrelated exposure text", "Alpha")]
    run = _run(residual, exposures)
    rows = {row["stage"]: row for row in attrition_rows(run.conservative)}
    assert rows["primary_answer_overlap"]["questions_removed_at_stage"] == 1
    assert rows["transitive_contamination"]["questions_removed_at_stage"] == 1
    assert run.conservative.final_active_indices == (2,)
    connected = run.conservative.component_analysis["exposure_connected"]
    assert connected["direct_exposure_questions"] == 1
    assert connected["indirectly_connected_questions"] == 1


def test_direct_near_duplicate_taints_linked_residual_at_near_stage() -> None:
    base = (
        "udaxihhexdvxrcsnbacghqtargwuwrnhosizayzfwnkiegykdcmdlltizbxordmcrjutl"
        "sgwcbvhyjchdmioulfllgviwvuctufrxhfomiuwrhvkyybhbzkm"
    )
    changed = (
        "udaxihhexdvxrcsnbacghqtargwuwrnhosizayzfwnkiegykdcmdlltizbxoqdmcrjutl"
        "sgwcbvhyjchdmioulfllgviwvuctufrxhfomiuwrhvkyybhbzkm"
    )
    words = "amber birch cedar dahlia elm"
    residual = [
        make_item("r1", f"{base} {words}", "Alpha", cluster_id="c1"),
        make_item("r2", f"{base} {words} fir", "Bravo", cluster_id="c2"),
        make_item(
            "r3",
            "xylophone zephyr vortex nucleus",
            "Charlie",
            cluster_id="c3",
        ),
    ]
    exposures = [make_exposure("e1", f"{changed} {words}", "Delta")]
    run = _run(residual, exposures)
    direct = run.conservative.direct
    assert direct[0].near_duplicate is True
    assert direct[0].near_duplicate_max_char >= 0.92
    assert direct[0].near_duplicate_max_token < 0.85
    assert direct[1].near_duplicate is False
    rows = {row["stage"]: row for row in attrition_rows(run.conservative)}
    assert rows["near_duplicates"]["questions_removed_at_stage"] == 2
    assert run.conservative.final_active_indices == (2,)


def test_residual_near_duplicates_merge_for_capacity_without_representative() -> None:
    residual = [
        make_item("r1", "amber birch cedar dahlia elm fir", "Alpha", cluster_id="c1"),
        make_item(
            "r2",
            "amber birch cedar dahlia elm fir ginkgo",
            "Bravo",
            cluster_id="c2",
        ),
    ]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Charlie")]
    run = _run(residual, exposures)
    retained = run.conservative.component_analysis["retained"]
    assert retained["retained_questions"] == 2
    assert retained["independent_candidate_components"] == 1
    assert retained["maximum_feasible_capacity"] == 1
    assert run.conservative.final_active_indices == (0, 1)


def test_unmatched_ambiguous_primary_component_is_quarantined() -> None:
    residual = [
        make_item("r1", "amber birch signal", "Washington", cluster_id="c1"),
        make_item("r2", "cedar dahlia signal", "Charlie", cluster_id="c2"),
    ]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Delta")]
    run = _run(residual, exposures)
    rows = {row["stage"]: row for row in attrition_rows(run.conservative)}
    assert rows["ambiguity_quarantine"]["questions_removed_at_stage"] == 1
    assert run.conservative.final_active_indices == (1,)


def test_ambiguous_alias_edge_quarantines_whole_active_component() -> None:
    residual = [
        make_item("r1", "amber birch signal", "Washington", cluster_id="c1"),
        make_item(
            "r2",
            "cedar dahlia signal",
            "Charlie",
            aliases=("Washington",),
            cluster_id="c2",
        ),
    ]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Delta")]
    run = _run(residual, exposures)
    rows = {row["stage"]: row for row in attrition_rows(run.conservative)}
    assert rows["ambiguity_quarantine"]["questions_removed_at_stage"] == 2
    assert run.conservative.final_components == ()


def test_strict_policy_quarantines_broad_single_token_primary() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha")]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Delta")]
    run = _run(residual, exposures)
    assert len(run.conservative.final_components) == 1
    assert len(run.strict.final_components) == 0
    assert "single_token_broad" in run.strict.direct[0].item_ambiguity_reasons


def test_strict_policy_quarantines_broad_single_token_candidate_alias() -> None:
    residual = [
        make_item(
            "r1",
            "amber birch signal",
            "New York",
            aliases=("Zeus",),
            cluster_id="c1",
        )
    ]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Delta")]
    run = _run(residual, exposures)
    assert len(run.conservative.final_components) == 1
    assert len(run.strict.final_components) == 0
    assert "single_token_broad" in run.strict.direct[0].item_ambiguity_reasons


def test_historical_clusters_collapse_capacity_to_one_per_component() -> None:
    residual = [
        make_item("r1", "amber birch cedar", "Alpha", cluster_id="same"),
        make_item("r2", "xylophone zephyr vortex", "Bravo", cluster_id="same"),
    ]
    exposures = [make_exposure("e1", "unrelated exposure words", "Charlie")]
    run = _run(residual, exposures)
    retained = run.conservative.component_analysis["retained"]
    assert retained["retained_questions"] == 2
    assert retained["independent_candidate_components"] == 1
    assert len(run.conservative.final_components[0]) == 2


def test_unrelated_residual_is_retained_without_direct_evidence() -> None:
    residual = [make_item("r1", "amber birch signal", "Alpha")]
    exposures = [make_exposure("e1", "xylophone zephyr vortex", "Delta")]
    run = _run(residual, exposures)
    assert run.conservative.direct[0].any_direct is False
    assert run.conservative.final_active_indices == (0,)
    assert len(run.conservative.final_components) == 1


def test_sensitivity_thresholds_are_monotonic_and_use_predeclared_values() -> None:
    residual = [
        make_item("r1", "amber birch cedar dahlia elm fir", "Alpha", cluster_id="c1"),
        make_item(
            "r2",
            "amber birch cedar dahlia elm fir ginkgo",
            "Bravo",
            cluster_id="c2",
        ),
    ]
    exposures = [make_exposure("e1", "amber birch cedar dahlia elm fir", "Delta")]
    run = _run(residual, exposures)
    rows = sensitivity_rows(run)
    assert [row["token_threshold"] for row in rows] == [0.8, 0.85, 0.9, 0.95]
    retained = [row["questions_remaining"] for row in rows]
    components = [row["independent_components"] for row in rows]
    assert retained == sorted(retained)
    assert components == sorted(components)
    assert retained[0] <= retained[-1]
    assert components[0] < components[-1]


def test_sequential_attrition_reconciles_every_row_and_final_capacity() -> None:
    residual = [
        make_item("q1", "amber birch signal", "Alpha", cluster_id="c1"),
        make_item("r2", "cedar dahlia signal", "Bravo", cluster_id="c2"),
        make_item("r3", "xylophone zephyr vortex", "Charlie", cluster_id="c3"),
    ]
    exposures = [make_exposure("q1", "different exposure wording", "Delta")]
    run = _run(residual, exposures)
    rows = attrition_rows(run.conservative)
    for previous, current in zip(rows, rows[1:], strict=False):
        assert (
            previous["questions_remaining"]
            - current["questions_removed_at_stage"]
            == current["questions_remaining"]
        )
    retained = run.conservative.component_analysis["retained"]
    assert rows[-1]["questions_remaining"] == retained["retained_questions"]
    assert (
        rows[-1]["independent_candidate_components"]
        == retained["independent_candidate_components"]
    )
    assert rows[-1]["maximum_feasible_capacity"] == len(run.conservative.final_components)


def test_screening_is_invariant_to_exposure_input_order() -> None:
    residual = [
        make_item("r1", "amber birch signal", "Alpha", aliases=("Bravo",), cluster_id="c1"),
        make_item("r2", "cedar dahlia signal", "Bravo", cluster_id="c2"),
        make_item("r3", "amber birch cedar dahlia elm fir", "Charlie", cluster_id="c3"),
        make_item("r4", "amber birch cedar dahlia elm fir ginkgo", "Delta", cluster_id="c4"),
    ]
    exposures = [
        make_exposure("e1", "unrelated exposure text", "Alpha", memberships=("src1",)),
        make_exposure(
            "e2",
            "amber birch cedar dahlia elm fir",
            "Echo",
            memberships=("src2",),
        ),
    ]
    forward = _run(residual, exposures)
    reverse = _run(residual, list(reversed(exposures)))
    assert attrition_rows(forward.conservative) == attrition_rows(reverse.conservative)
    assert forward.conservative.final_active_indices == reverse.conservative.final_active_indices
    assert (
        forward.conservative.contamination_summary["direct_reason_question_counts"]
        == reverse.conservative.contamination_summary["direct_reason_question_counts"]
    )
    assert (
        forward.conservative.component_analysis["full_graph"]
        == reverse.conservative.component_analysis["full_graph"]
    )


def test_candidate_alias_groups_do_not_claim_entity_identity_in_report_guard() -> None:
    residual = [
        make_item("r1", "amber birch", "Alpha", aliases=("Shared",)),
        make_item("r2", "cedar dahlia", "Bravo", aliases=("Shared",)),
    ]
    exposures = [make_exposure("e1", "xylophone zephyr", "Charlie")]
    run = _run(residual, exposures)
    analysis = run.conservative.component_analysis
    assert "not proof" in analysis["interpretation_guard"]
    assert analysis["full_graph"]["largest_component"] == 2
    assert run.conservative.final_active_indices == (0, 1)
