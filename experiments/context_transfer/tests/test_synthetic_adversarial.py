"""All 8 required adversarial synthetic validation fixtures (Phase 16).

These verify metric invariants, statistical diagnostics, and edge cases cleanly; they
do NOT test empirical scientific hypotheses about real LLMs.
"""

from __future__ import annotations

import numpy as np

from experiments.context_transfer.src.calibration import flag_scores
from experiments.context_transfer.src.decomposition import compute_fpr_recall_decomposition
from experiments.context_transfer.src.metrics import (
    binary_auroc,
    evaluate_operating_metrics,
)
from experiments.context_transfer.src.recovery import evaluate_target_recalibration
from experiments.context_transfer.src.transitions import (
    analyze_linear_projection,
    transition_concordance_and_auroc,
)


def test_fixture_1_identical_ranking_with_additive_shift() -> None:
    rng = np.random.RandomState(1)
    y = rng.randint(0, 2, size=400)
    s0 = rng.randn(400) + 1.5 * y
    s1 = s0 + 1.25  # common positive offset
    thr = 1.1  # clean low source FPR

    m0 = evaluate_operating_metrics(y, s0, threshold=thr)
    m1 = evaluate_operating_metrics(y, s1, threshold=thr)
    assert abs(m0.auroc - m1.auroc) < 1e-12
    assert m1.fpr > m0.fpr + 0.20  # threshold fails despite identical AUROC


def test_fixture_2_strong_global_auroc_with_weak_within_question_sensitivity() -> None:
    rng = np.random.RandomState(2)
    n = 600
    # Intrinsic difficulty latent determines both C0 and overall C2 rank
    difficulty = rng.randn(n)
    y0 = (difficulty + 0.3 * rng.randn(n) > 0.2).astype(int)
    # Context flips ~10% of answers randomly without probe seeing which flipped
    y1 = y0.copy()
    flip = rng.rand(n) < 0.10
    y1[flip] = 1 - y1[flip]

    s0 = difficulty + 0.25 * rng.randn(n)
    # Probe shifts by pure noise + constant offset unrelated to y1 - y0
    s1 = s0 + 0.5 + 0.15 * rng.randn(n)

    assert binary_auroc(y0, s0) > 0.85
    assert binary_auroc(y1, s1) > 0.80
    tc = transition_concordance_and_auroc(y0, y1, s1 - s0, s0=s0)
    assert abs(tc["within_question_auroc_d"] - 0.5) < 0.12
    # Constant shift actually drives concordance components oppositely around 0.5
    assert abs(tc["balanced_concordance_C"] - 0.5) < 0.12


def test_fixture_3_reversed_score_change_direction() -> None:
    y0 = np.array([0] * 50 + [1] * 50)
    y1 = np.array([1] * 50 + [0] * 50)
    # G01 gets NEGATIVE score change; G10 gets POSITIVE score change
    d = np.r_[np.full(50, -0.8), np.full(50, +0.8)]
    tc = transition_concordance_and_auroc(y0, y1, d)
    assert tc["balanced_concordance_C"] == 0.0
    assert tc["within_question_auroc_d"] == 0.0


def test_fixture_4_perfect_concordance_negligible_operational_movement() -> None:
    y0 = np.array([0] * 60 + [1] * 60)
    y1 = y0.copy()
    y1[0:15] = 1  # G01
    y1[60:75] = 0  # G10
    s0 = np.r_[np.full(60, -2.0), np.full(60, -1.5)]
    thr = 1.0  # far above all scores
    # Exact right direction d (+1e-3 for G01, -1e-3 for G10)
    d = np.zeros(120)
    d[0:15] = 1e-3
    d[60:75] = -1e-3
    s1 = s0 + d

    tc = transition_concordance_and_auroc(y0, y1, d)
    assert tc["balanced_concordance_C"] == 1.0
    m0 = evaluate_operating_metrics(y0, s0, threshold=thr)
    m1 = evaluate_operating_metrics(y1, s1, threshold=thr)
    assert m0.fpr == 0.0 and m1.fpr == 0.0
    assert m0.recall == 0.0 and m1.recall == 0.0


def test_fixture_5_stable_correctness_with_new_false_positive_flags() -> None:
    y0 = np.array([0] * 80 + [1] * 20)
    y1 = y0.copy()  # zero transitions
    s0 = np.r_[np.full(80, -0.5), np.full(20, 1.5)]
    s1 = np.r_[np.full(20, 1.2), np.full(60, -0.5), np.full(20, 1.5)]
    thr = 0.5
    dec = compute_fpr_recall_decomposition(y0, y1, flag_scores(s0, thr), flag_scores(s1, thr))
    assert dec.fpr.delta == 0.25
    assert abs(dec.fpr.within_stable_term - 0.25) < 1e-12
    assert dec.fpr.weight_shift_term == 0.0
    assert dec.fpr.entering_term == 0.0 and dec.fpr.leaving_term == 0.0


def test_fixture_6_correctness_transitions_without_score_movement() -> None:
    # Probe score NEVER changes (d = 0 everywhere), yet FPR shifts solely due to transitions
    y0 = np.array([0] * 80 + [1] * 20)
    y1 = np.array([0] * 80 + [0] * 10 + [1] * 10)  # 10 high-scoring errors recovered into G10!
    s0 = np.r_[np.full(80, -1.0), np.full(20, 2.0)]
    s1 = s0.copy()
    thr = 0.5
    dec = compute_fpr_recall_decomposition(y0, y1, flag_scores(s0, thr), flag_scores(s1, thr))
    assert dec.fpr.within_stable_term == 0.0
    assert abs(dec.fpr.entering_term - (10.0 / 90.0)) < 1e-12
    assert abs(dec.fpr.delta - (10.0 / 90.0)) < 1e-12
    assert dec.fpr.reconstruction_abs_error < 1e-12


def test_fixture_7_fpr_improvement_accompanied_by_recall_collapse() -> None:
    rng = np.random.RandomState(7)
    # Badly shifted scorer loses discrimination or shifts negatively so recalibration crushes recall
    y_cal = np.array([0] * 300 + [1] * 100)
    s_cal = rng.randn(400)  # collapsed to chance discrimination!
    y_test = np.array([0] * 300 + [1] * 100)
    s_test = rng.randn(400)

    res = evaluate_target_recalibration(
        y_cal_c2=y_cal,
        s_cal_c2=s_cal,
        y_test_c2=y_test,
        s_test_c2=s_test,
        source_threshold=-2.0,  # overly aggressive frozen threshold
        budget_B=0.05,
        delta=0.05,
        n_bootstrap=100,
    )
    assert res["status"] == "CALIBRATED"
    assert res["recalibrated_policy"]["fpr"] < res["frozen_policy"]["fpr"]
    # Lower FPR here collapses recall down near <= 0.10 (budget level at chance ranking)
    assert res["recalibrated_policy"]["recall"] < 0.15


def test_fixture_8_single_class_and_empty_group_conditions() -> None:
    y_all0 = np.zeros(20, dtype=int)
    s = np.linspace(-1, 1, 20)
    m = evaluate_operating_metrics(y_all0, s, threshold=0.0)
    assert m.auroc is None
    assert m.auprc is None
    assert m.recall is None
    assert m.fpr is not None

    proj = analyze_linear_projection(
        np.zeros((20, 4)), np.ones((20, 4)), np.ones(4), 0.0, y_all0, y_all0
    )
    assert proj["identity_max_abs_err_s1_minus_s0_eq_w_dz"] < 1e-12
    assert proj["group_projections"]["G01"]["mean_d"] is None
    assert proj["group_projections"]["G11"]["n"] == 0
