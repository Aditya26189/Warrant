"""Fixture tests. Archived JSON is checked only for the published counts."""

from __future__ import annotations

import numpy as np
import pytest

from bga.blocks import decompose
from bga.fit import fit_fold
from bga.freeze import verify_prediction_manifest, digest
from bga.metrics import auroc, expected_hits, logical_mistral_budget_bounds
from bga.within import within_question_w


def test_auroc_perfect_reversed_constant_and_ties():
    labels = np.array([1, 1, 0, 0])
    assert auroc(labels, np.array([3.0, 2.0, 1.0, 0.0])) == 1.0
    assert auroc(labels, np.array([0.0, 1.0, 2.0, 3.0])) == 0.0
    assert auroc(labels, np.array([1.0, 1.0, 1.0, 1.0])) == 0.5
    assert auroc(labels, np.array([1.0, 0.0, 1.0, 0.0])) == 0.5


def test_block_identity_and_shift():
    rng = np.random.RandomState(0)
    y0 = rng.randint(0, 2, size=80)
    y1 = rng.randint(0, 2, size=80)
    s0 = rng.normal(size=80)
    s1 = s0 + 4.0
    part = decompose(y0, y1, s0, s1)
    assert abs(part["contribution_sum"] - part["D"]) < 1e-12
    assert abs(part["D"]) < 1e-12


def test_hits_edges():
    y = np.array([1, 0, 1, 0])
    s = np.array([0.1, 0.2, 0.2, 0.0])
    assert expected_hits(y, s, 0) == 0.0
    with pytest.raises(ValueError):
        expected_hits(y, s, 5)


def test_logical_bounds():
    bounds = logical_mistral_budget_bounds()
    assert bounds["k15"]["min_updated_minus_static"] == -8
    assert bounds["k60"]["max_updated_minus_static"] == 25


def test_w_static_offset_reversal_and_undefined():
    questions = ["q1", "q1", "q1", "q1", "q2", "q2", "q2", "q2"]
    labels = np.array([1, 1, 0, 0, 1, 0, 1, 0])
    scores = np.array([0.9, 0.8, 0.2, 0.1, 0.7, 0.2, 0.6, 0.3])
    static = np.array([0.2, 0.2, 0.2, 0.2, 3.0, 3.0, 3.0, 3.0])
    assert within_question_w(questions, labels, static)["W"] == 0.5
    base = within_question_w(questions, labels, scores)["W"]
    shifted = scores + np.array([5, 5, 5, 5, -2, -2, -2, -2])
    assert within_question_w(questions, labels, shifted)["W"] == base
    assert within_question_w(questions, labels, -scores)["W"] == pytest.approx(1.0 - base)
    joint = 1.5 + 0.7 * scores
    assert within_question_w(questions, labels, joint)["W"] == base
    assert within_question_w(["q"] * 4, np.ones(4, dtype=int), scores[:4])["defined"] is False


def test_scaler_ignores_held_out_mutation():
    rng = np.random.RandomState(1)
    s0 = rng.normal(size=40)
    s1 = s0 + rng.normal(scale=0.1, size=40)
    e0 = rng.normal(size=40)
    e1 = e0
    y = (s0 + rng.normal(scale=0.5, size=40) > 0).astype(int)
    train = np.arange(30)
    test = np.arange(30, 40)
    first = fit_fold("static_s0", s0[train], s1[train], e0[train], e1[train], y[train], 1.0)
    s0_mut = s0.copy()
    s0_mut[test] += 25
    second = fit_fold("static_s0", s0_mut[train], s1[train], e0[train], e1[train], y[train], 1.0)
    assert np.allclose(first.scaler.mean_, second.scaler.mean_)
    assert np.allclose(first.clf.coef_, second.clf.coef_)


def test_freeze_detects_tamper_and_missing():
    predictions = {"a": 0.1, "b": 0.2}
    manifest = {"ids": ["a", "b"], "prediction_digest": digest({"predictions": predictions})}
    assert verify_prediction_manifest(manifest, predictions)["status"] == "FIXTURE_CHECKED"
    with pytest.raises(ValueError):
        verify_prediction_manifest(manifest, {"a": 9.0, "b": 0.2})
    with pytest.raises(ValueError):
        verify_prediction_manifest(manifest, {"a": 0.1})


def test_auroc_rows_matches_scalar_auroc():
    from bga.power_sim import _auroc_rows

    rng = np.random.RandomState(11)
    y = rng.randint(0, 2, size=(6, 40))
    s = rng.normal(size=(6, 40))
    y[2, :] = 1  # all-positive row is invalid and must read NaN
    rows = _auroc_rows(y, s)
    assert np.isnan(rows[2])
    for i in (0, 1, 3, 4, 5):
        assert rows[i] == pytest.approx(auroc(y[i], s[i]))


def test_screen_claim_a_deterministic_and_prefix_stable():
    from bga.power_sim import screen_claim_a

    pools = {
        "A": (np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]), np.array([0, 1, 0, 1, 0, 1, 0, 1])),
        "B": (np.array([0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85]), np.array([1, 0, 1, 0, 1, 0, 1, 0])),
    }
    full = screen_claim_a(pools, n_population=8, n_sample=6, n_studies=8, n_boot=40, seed=5)
    again = screen_claim_a(pools, n_population=8, n_sample=6, n_studies=8, n_boot=40, seed=5)
    assert full == again
    part = screen_claim_a(pools, n_population=8, n_sample=6, n_studies=3, n_boot=40, seed=5)
    assert part["n_studies"] == 3
    for key in part["pass_upper_below_0.025"]:
        assert part["pass_upper_below_0.025"][key]["n"] == 3


def test_screen_claim_a_reports_wilson_and_flags_synthetic():
    from bga.power_sim import screen_claim_a

    pools = {"A": (np.array([0.1, 0.4, 0.7, 0.2, 0.5, 0.8]), np.array([0, 1, 0, 1, 0, 1]))}
    out = screen_claim_a(pools, n_population=6, n_sample=4, n_studies=5, n_boot=40, seed=3)
    assert out["label"] == "SYNTHETIC_PLANNING"
    for stats in out["pass_upper_below_0.025"].values():
        assert 0.0 <= stats["ci95_wilson"][0] <= stats["rate"] <= stats["ci95_wilson"][1] <= 1.0


def test_subgroup_deltas_and_spread_hand_case():
    from bga.subgroup_sim import subgroup_deltas, _spread

    y = np.array([0, 1, 0, 1, 0, 1, 0, 1])
    group = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    s0 = np.array([1.0, 2.0, 3.0, 4.0, 1.0, 2.0, 3.0, 4.0])
    s1 = np.array([2.0, 2.5, 3.0, 1.0, 1.0, 2.0, 3.0, 4.0])
    deltas = subgroup_deltas(y, s0, s1, group)
    assert deltas[0] == pytest.approx(-0.5)
    assert deltas[1] == pytest.approx(0.0)
    assert _spread(deltas) == pytest.approx(0.5)


def test_subgroup_screen_matched_control_is_deterministic_and_labeled():
    from bga.subgroup_sim import run_subgroup_screen

    rng = np.random.RandomState(4)
    n = 240
    y = np.tile(np.array([0, 1]), n // 2)
    s0 = 0.6 * y + rng.normal(0.0, 1.0, size=n)
    ids = [f"c{i}" for i in range(n)]
    out = run_subgroup_screen(s0, y, ids, n_population=n, n_sample=n, n_reps=20, seed=9)
    again = run_subgroup_screen(s0, y, ids, n_population=n, n_sample=n, n_reps=20, seed=9)
    assert out == again
    assert out["label"] == "SYNTHETIC_PLANNING"
    assert out["n_reps_valid"] == 20
    assert out["spread"]["treated"]["mean"] > out["spread"]["control"]["mean"]
    for stats in out["rates"].values():
        assert 0.0 <= stats["ci95_wilson"][0] <= stats["rate"] <= stats["ci95_wilson"][1] <= 1.0
