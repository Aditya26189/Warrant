"""Tests for NP order-statistic rank selection, tie handling, refusal, and FPR/recall identities."""

from __future__ import annotations

import numpy as np
from scipy.stats import binom

from experiments.context_transfer.src.calibration import (
    calibrate_np_threshold,
    flag_scores,
    min_negatives_for_np,
    np_rank_for_n,
)
from experiments.context_transfer.src.decomposition import compute_fpr_recall_decomposition


def test_min_n_and_exact_rank_against_reference_binomial() -> None:
    assert min_negatives_for_np(0.05, 0.05) == 59
    assert np_rank_for_n(58, 0.05, 0.05) is None
    assert np_rank_for_n(59, 0.05, 0.05) == 59

    # For n0=329, B=0.05, delta=0.05: verify smallest k with Binom(329, 0.95) >= k <= 0.05
    k = np_rank_for_n(329, 0.05, 0.05)
    assert k == 320
    assert float(binom.sf(k - 1, 329, 0.95)) <= 0.05
    assert float(binom.sf(k - 2, 329, 0.95)) > 0.05


def test_calibration_refusal_and_strict_tie_and_constant_behavior() -> None:
    ref = calibrate_np_threshold(np.linspace(0, 1, 58), budget_B=0.05, delta=0.05)
    assert ref.status == "REFUSED"
    assert ref.threshold is None

    # Exact ties at threshold: 320 ties at 1.0, 9 items at 2.0
    tied = np.array([1.0] * 320 + [2.0] * 9)
    cal = calibrate_np_threshold(tied, budget_B=0.05, delta=0.05)
    assert cal.status == "CALIBRATED"
    assert cal.threshold == 1.0
    assert cal.n_cal_ties_at_threshold == 320
    # Strict `score > threshold` must leave all 1.0 items unflagged and flag only 2.0
    assert int(flag_scores(tied, cal.threshold).sum()) == 9

    # Conservative boundary under heavy tie block spanning rank k (319 at 1.0, 10 at 2.0):
    # S_(320) = 2.0, so strict `score > 2.0` flags 0 items rather than violating B=0.05 (10/329=3% OK,
    # while rank guarantees finite-sample control!).
    heavy_tie = np.array([1.0] * 319 + [2.0] * 10)
    cal2 = calibrate_np_threshold(heavy_tie, budget_B=0.05, delta=0.05)
    assert cal2.threshold == 2.0
    assert int(flag_scores(heavy_tie, cal2.threshold).sum()) == 0

    # Constant scores: calibrated mathematically, warns and flags 0 strictly
    const = np.ones(100)
    cal_c = calibrate_np_threshold(const, budget_B=0.05, delta=0.05)
    assert cal_c.is_constant_scores is True
    assert int(flag_scores(const, cal_c.threshold).sum()) == 0


def test_exact_fpr_and_recall_decomposition_identity_and_empty_groups() -> None:
    rng = np.random.RandomState(7)
    for _ in range(25):
        y0 = rng.randint(0, 2, size=80)
        y1 = rng.randint(0, 2, size=80)
        a0 = rng.randint(0, 2, size=80)
        a1 = rng.randint(0, 2, size=80)
        rep = compute_fpr_recall_decomposition(y0, y1, a0, a1)
        assert rep.fpr.reconstruction_abs_error is not None
        assert rep.fpr.reconstruction_abs_error < 1e-12
        assert rep.recall.reconstruction_abs_error is not None
        assert rep.recall.reconstruction_abs_error < 1e-12
        assert abs(rep.fpr.alt_reconstructed_delta - rep.fpr.delta) < 1e-12
        assert abs(rep.recall.alt_reconstructed_delta - rep.recall.delta) < 1e-12

    # Empty G01 and G10 (zero label transitions) + non-empty movement in G00
    y0_e = np.array([0, 0, 0, 0, 1, 1])
    y1_e = np.array([0, 0, 0, 0, 1, 1])
    a0_e = np.array([0, 0, 0, 0, 1, 0])
    a1_e = np.array([1, 1, 0, 0, 1, 1])
    rep_e = compute_fpr_recall_decomposition(y0_e, y1_e, a0_e, a1_e)
    assert rep_e.fpr.entering_q1 is None
    assert rep_e.fpr.leaving_q0 is None
    assert abs(rep_e.fpr.within_stable_correct_term if hasattr(rep_e.fpr, "within_stable_correct_term") else rep_e.fpr.within_stable_term - 0.5) < 1e-12
    assert rep_e.fpr.reconstruction_abs_error < 1e-12
    assert rep_e.recall.reconstruction_abs_error < 1e-12

    # Empty G00 (zero stable correct)
    y0_z = np.array([0, 0, 1, 1])
    y1_z = np.array([1, 1, 0, 0])
    a0_z = np.array([1, 0, 0, 1])
    a1_z = np.array([1, 1, 0, 1])
    rep_z = compute_fpr_recall_decomposition(y0_z, y1_z, a0_z, a1_z)
    assert rep_z.fpr.stable_q0 is None
    assert rep_z.fpr.reconstruction_abs_error < 1e-12
