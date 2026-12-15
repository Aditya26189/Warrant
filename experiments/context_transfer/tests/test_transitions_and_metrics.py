"""Reference cross-checks for AUROC, pAUROC, AUPRC, cluster bootstrap, concordance C, and projection."""

from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from experiments.context_transfer.src.metrics import (
    binary_auprc,
    binary_auroc,
    evaluate_operating_metrics,
    paired_bootstrap_metrics,
    partial_auroc,
    recall_at_matched_fpr,
)
from experiments.context_transfer.src.power import simulate_joint_h1_power
from experiments.context_transfer.src.transitions import (
    analyze_linear_projection,
    transition_concordance_and_auroc,
)


def test_auroc_pauroc_auprc_match_sklearn_references() -> None:
    rng = np.random.RandomState(31)
    y = rng.randint(0, 2, size=120)
    # Include ties deliberately
    s = np.round(rng.randn(120) + 1.1 * y, 1)

    assert abs(binary_auroc(y, s) - roc_auc_score(y, s)) < 1e-12
    assert abs(binary_auprc(y, s) - average_precision_score(y, s)) < 1e-12

    pauc = partial_auroc(y, s, max_fpr=0.10)
    assert pauc["normalized"] is not None
    assert abs(pauc["normalized"] - roc_auc_score(y, s, max_fpr=0.10)) < 0.015

    r05 = recall_at_matched_fpr(y, s, target_fpr=0.05)
    assert r05 is not None and 0.0 <= r05 <= 1.0

    # Single-class edge handling
    assert binary_auroc(np.zeros(10, dtype=int), np.arange(10.0)) is None
    assert binary_auprc(np.ones(10, dtype=int), np.arange(10.0)) is None


def test_concordance_ties_empty_and_projection_identity() -> None:
    y0 = np.array([0, 0, 0, 1, 1, 1])
    y1 = np.array([1, 1, 1, 0, 0, 0])
    # G01 deltas: [+1.0, 0.0, -0.5] -> (1 + 0.5 + 0)/3 = 0.5
    # G10 deltas: [-1.0, 0.0, -2.0] -> (1 + 0.5 + 1)/3 = 2.5/3
    d = np.array([1.0, 0.0, -0.5, -1.0, 0.0, -2.0])
    tc = transition_concordance_and_auroc(y0, y1, d, s0=np.zeros(6))
    assert abs(tc["pr_d_gt_0_given_g01"] - 0.5) < 1e-12
    assert abs(tc["pr_d_lt_0_given_g10"] - (2.5 / 3.0)) < 1e-12
    assert abs(tc["balanced_concordance_C"] - 0.5 * (0.5 + 2.5 / 3.0)) < 1e-12

    # Empty G10 leaves balanced C undefined (None), never 0.0!
    tc_empty = transition_concordance_and_auroc(
        np.array([0, 0]), np.array([1, 1]), np.array([0.5, -0.2])
    )
    assert tc_empty["balanced_concordance_C"] is None
    assert tc_empty["within_question_auroc_d"] is None

    # Exact linear projection identity verification
    rng = np.random.RandomState(42)
    z0 = rng.randn(50, 8)
    z1 = z0 + rng.randn(50, 8) * 0.2 + 0.3
    w = rng.randn(8)
    proj = analyze_linear_projection(z0, z1, w, -0.4, rng.randint(0, 2, 50), rng.randint(0, 2, 50))
    assert proj["identity_max_abs_err_s1_minus_s0_eq_w_dz"] < 1e-12


def test_paired_cluster_bootstrap_and_joint_h1_power_smoke() -> None:
    rng = np.random.RandomState(13)
    y0 = rng.randint(0, 2, size=100)
    y1 = y0.copy()
    s0 = rng.randn(100) + y0
    s1 = s0 + 0.4
    cids = [f"c_{i // 2}" for i in range(100)]
    boot = paired_bootstrap_metrics(
        y0, s0, y1, s1, threshold=0.8, cluster_ids=cids, n_bootstrap=100, seed=13
    )
    assert boot.n_clusters == 50
    assert boot.intervals["delta_fpr"]["point"] is not None
    op = evaluate_operating_metrics(y0, s0, threshold=0.8)
    assert op.n == 100

    pw = simulate_joint_h1_power(
        n_cal=200,
        n_test=250,
        p_y0=0.4,
        p_01_given_0=0.10,
        p_10_given_1=0.05,
        n_mc=20,
        n_boot_inner=25,
        seed=7,
    )
    assert 0.0 <= pw["joint_h1_power"] <= 1.0
    assert pw["marginal_fpr_breach_power"] >= pw["joint_h1_power"]
