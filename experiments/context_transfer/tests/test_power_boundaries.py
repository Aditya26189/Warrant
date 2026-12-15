"""Boundary and validation tests for the repaired prospective power simulation (§2)."""

from __future__ import annotations

import numpy as np
from scipy.stats import norm

from experiments.context_transfer.src.metrics import binary_auroc, recall_at_matched_fpr
from experiments.context_transfer.src.power import (
    _fast_auroc_and_tpr,
    _prepare_score_groups,
    _weighted_auroc_and_tpr,
    auroc_for_sigma,
    sigma_for_auroc,
    simulate_joint_h1_power,
    simulate_pilot_empirical_bootstrap_power,
)


def test_sigma_auroc_inverse_and_achieved_delta_accuracy() -> None:
    auc0 = auroc_for_sigma(1.65)
    assert abs(auc0 - float(norm.cdf(1.65 / np.sqrt(2.0)))) < 1e-12
    s_rec = sigma_for_auroc(auc0 - 0.036, noise_scale=0.85)
    assert abs(auroc_for_sigma(s_rec, noise_scale=0.85) - (auc0 - 0.036)) < 1e-12

    for mode in ("binormal", "pilot_anchored"):
        pw = simulate_joint_h1_power(
            n_cal=490,
            n_test=829,
            p_y0=0.465,
            p_01_given_0=0.20,
            p_10_given_1=0.075,
            auc_separation_sigma=1.65,
            paired_corr=0.90,
            target_shift_delta=0.20,
            delta_auroc_true=-0.036,
            score_compression_ratio=0.90 if mode == "pilot_anchored" else 1.0,
            mode=mode,
            n_mc=80,
            n_boot_inner=60,
            seed=1729,
        )
        assert abs(pw["achieved_mean_delta_auroc"] - (-0.036)) < 0.01, (mode, pw)


def test_boundary_true_delta_equals_margin_is_nominal_and_below_margin_is_conservative() -> None:
    # At exact null boundary delta_auroc_true == -0.05, NI acceptance rate should be ~0.05
    pw_at_null = simulate_joint_h1_power(
        n_cal=400,
        n_test=600,
        p_y0=0.45,
        p_01_given_0=0.0,
        p_10_given_1=0.0,
        auc_separation_sigma=1.65,
        paired_corr=0.80,
        target_shift_delta=0.0,
        delta_auroc_true=-0.05,
        auroc_noninf_margin=-0.05,
        n_mc=150,
        n_boot_inner=80,
        seed=11,
    )
    assert 0.01 <= pw_at_null["marginal_auroc_noninf_power"] <= 0.12

    # Strictly below margin (-0.09 < -0.05): NI rejection rate must be well below nominal alpha=0.05
    pw_below = simulate_joint_h1_power(
        n_cal=400,
        n_test=600,
        p_y0=0.45,
        p_01_given_0=0.0,
        p_10_given_1=0.0,
        auc_separation_sigma=1.65,
        paired_corr=0.80,
        target_shift_delta=0.0,
        delta_auroc_true=-0.09,
        auroc_noninf_margin=-0.05,
        n_mc=100,
        n_boot_inner=80,
        seed=12,
    )
    assert pw_below["marginal_auroc_noninf_power"] <= 0.03


def test_boundary_identical_rankings_and_constant_additive_shift() -> None:
    pw_ident = simulate_joint_h1_power(
        n_cal=300,
        n_test=500,
        p_y0=0.45,
        p_01_given_0=0.0,
        p_10_given_1=0.0,
        paired_corr=1.0,
        target_shift_delta=0.0,
        delta_auroc_true=0.0,
        n_mc=60,
        n_boot_inner=50,
        seed=21,
    )
    assert abs(pw_ident["achieved_mean_delta_auroc"]) < 1e-12
    assert pw_ident["marginal_auroc_noninf_power"] == 1.0

    pw_shift = simulate_joint_h1_power(
        n_cal=490,
        n_test=800,
        p_y0=0.45,
        p_01_given_0=0.0,
        p_10_given_1=0.0,
        paired_corr=1.0,
        target_shift_delta=0.75,
        delta_auroc_true=0.0,
        n_mc=80,
        n_boot_inner=60,
        seed=22,
    )
    assert abs(pw_shift["achieved_mean_delta_auroc"]) < 1e-12
    assert pw_shift["marginal_fpr_breach_power"] > 0.90
    assert pw_shift["joint_h1_power"] <= pw_shift["marginal_fpr_breach_power"]


def test_boundary_fpr_equals_budget_score_compression_and_deterioration_with_breach() -> None:
    # 1. Oracle threshold at exact 95th percentile of N(0, 1) -> true FPR == 0.05 == budget B
    thr_oracle = float(norm.ppf(0.95))
    pw_null_fpr = simulate_joint_h1_power(
        n_cal=300,
        n_test=800,
        p_y0=0.45,
        p_01_given_0=0.0,
        p_10_given_1=0.0,
        paired_corr=0.90,
        target_shift_delta=0.0,
        delta_auroc_true=0.0,
        use_oracle_threshold=thr_oracle,
        n_mc=250,
        n_boot_inner=40,
        seed=31,
    )
    assert pw_null_fpr["marginal_fpr_breach_power"] <= 0.085

    # 2. Score compression without mean shift reduces Var(s1) vs Var(s0)
    pw_comp = simulate_joint_h1_power(
        n_cal=300,
        n_test=600,
        p_y0=0.45,
        p_01_given_0=0.0,
        p_10_given_1=0.0,
        paired_corr=0.95,
        target_shift_delta=0.0,
        delta_auroc_true=0.0,
        score_compression_ratio=0.75,
        n_mc=80,
        n_boot_inner=40,
        seed=32,
    )
    assert pw_comp["achieved_var_s1"] < 0.70 * pw_comp["achieved_var_s0"]
    assert abs(pw_comp["achieved_mean_delta_auroc"]) < 0.008

    # 3. Strong ranking deterioration (-0.12) WITH high shift (+0.85): FPR breaches, yet joint H1 fails!
    pw_bad = simulate_joint_h1_power(
        n_cal=490,
        n_test=829,
        p_y0=0.465,
        p_01_given_0=0.15,
        p_10_given_1=0.05,
        paired_corr=0.80,
        target_shift_delta=0.85,
        delta_auroc_true=-0.12,
        n_mc=100,
        n_boot_inner=80,
        seed=33,
    )
    assert pw_bad["marginal_fpr_breach_power"] > 0.90
    assert pw_bad["marginal_auroc_noninf_power"] < 0.05
    assert pw_bad["joint_h1_power"] < 0.05

    # 4. Pilot empirical bootstrap smoke check
    rng = np.random.RandomState(44)
    y0_p = rng.randint(0, 2, 160)
    y1_p = y0_p.copy()
    y1_p[:15] = 1 - y1_p[:15]
    s0_p = rng.randn(160) + 1.4 * y0_p
    s1_p = 0.85 * s0_p + 0.15 + 0.2 * rng.randn(160)
    cids = [f"c_{i // 2}" for i in range(160)]
    emp = simulate_pilot_empirical_bootstrap_power(
        y0_pilot=y0_p,
        y1_pilot=y1_p,
        s0_pilot=s0_p,
        s1_pilot=s1_p,
        cluster_ids_pilot=cids,
        n_cal_clusters=100,
        n_test_clusters=120,
        n_mc=25,
        n_boot_inner=30,
        seed=44,
    )
    assert 0.0 <= emp["joint_h1_power"] <= 1.0
    assert emp["joint_h1_power"] <= min(
        emp["marginal_fpr_breach_power"],
        emp["marginal_auroc_noninf_power"],
        emp["source_unbreached_rate"],
    )


def test_fast_and_weighted_auroc_tpr_match_reference_with_ties_and_zeros() -> None:
    y = np.array([0, 1, 0, 1, 0, 1, 0, 0, 1, 1], dtype=np.int64)
    s = np.array([0.2, 0.8, 0.5, 0.5, 0.1, 0.8, 0.2, 0.3, 0.9, 0.5], dtype=np.float64)
    w = np.array([2, 0, 3, 1, 4, 2, 0, 5, 1, 2], dtype=np.float64)
    y_exp = np.repeat(y, w.astype(np.int64))
    s_exp = np.repeat(s, w.astype(np.int64))

    ref_auc = binary_auroc(y_exp, s_exp)
    ref_r05 = recall_at_matched_fpr(y_exp, s_exp, target_fpr=0.10)
    fa_auc, fa_r05 = _fast_auroc_and_tpr(y_exp, s_exp, target_fpr=0.10)
    grps, n_grp = _prepare_score_groups(s)
    wt_auc, wt_r05 = _weighted_auroc_and_tpr(
        grps, n_grp, w * y, w * (1 - y), target_fpr=0.10
    )
    assert abs(fa_auc - ref_auc) < 1e-12
    assert abs(wt_auc - ref_auc) < 1e-12
    assert abs(fa_r05 - ref_r05) < 1e-12
    assert abs(wt_r05 - ref_r05) < 1e-12
