"""Confirmatory v0.3.1 inference validation: C3 exclusion vs superiority/TOST, C1 IUT, Holm-Bonferroni."""

from __future__ import annotations

import numpy as np

from experiments.context_transfer.src.metrics import (
    evaluate_h1_and_recall_decline,
    holm_bonferroni_adjust,
    paired_bootstrap_metrics,
)
from experiments.context_transfer.src.power import (
    auroc_for_sigma,
    sigma_for_auroc,
    simulate_pilot_empirical_bootstrap_power,
)


def test_c3_exclusion_does_not_require_positive_D_and_separates_tost() -> None:
    rng = np.random.RandomState(101)
    n = 450
    y0 = rng.randint(0, 2, size=n)
    y1 = y0.copy()
    s0 = rng.randn(n) + 1.5 * y1

    # Case A: D ~ 0 (s1 slightly perturbed around s0 without improving y1 rank)
    s1_zero = s0 + 0.08 * rng.randn(n)
    boot_a = paired_bootstrap_metrics(y0, s0, y1, s1_zero, threshold=1.0, n_bootstrap=300, seed=101)
    res_a = evaluate_h1_and_recall_decline(y0, s0, y1, s1_zero, threshold=1.0, boot=boot_a)
    c3_a = res_a["incremental_context_auroc_over_static_s0"]
    assert c3_a["c3_exclusion_of_meaningful_gain"]["rejected_unadjusted"] is True
    assert c3_a["c3_exclusion_of_meaningful_gain"]["requires_positive_D"] is False
    assert c3_a["ordinary_superiority_s1_vs_s0"]["superiority_supported_unadjusted"] is False

    # Case B: D ~ -0.06 (s1 clearly worse than static s0!)
    # One-sided exclusion D < +0.025 STILL holds, yet two-sided TOST |D| < 0.025 MUST FAIL!
    s1_worse = s0 + 1.15 * rng.randn(n)
    boot_b = paired_bootstrap_metrics(y0, s0, y1, s1_worse, threshold=1.0, n_bootstrap=300, seed=102)
    res_b = evaluate_h1_and_recall_decline(y0, s0, y1, s1_worse, threshold=1.0, boot=boot_b)
    c3_b = res_b["incremental_context_auroc_over_static_s0"]
    assert c3_b["point_estimate_D"] < -0.03
    assert c3_b["c3_exclusion_of_meaningful_gain"]["rejected_unadjusted"] is True
    assert c3_b["formal_twosided_equivalence_tost"]["tost_equivalence_supported_unadjusted"] is False

    # Case C: Genuine context-aware improvement D >> +0.025
    y1_shift = rng.randint(0, 2, size=n)
    s0_weak = rng.randn(n) + 0.5 * y1_shift
    s1_strong = rng.randn(n) * 0.4 + 1.8 * y1_shift
    boot_c = paired_bootstrap_metrics(y0, s0_weak, y1_shift, s1_strong, threshold=1.0, n_bootstrap=300, seed=103)
    res_c = evaluate_h1_and_recall_decline(y0, s0_weak, y1_shift, s1_strong, threshold=1.0, boot=boot_c)
    c3_c = res_c["incremental_context_auroc_over_static_s0"]
    assert c3_c["ordinary_superiority_s1_vs_s0"]["superiority_supported_unadjusted"] is True
    assert c3_c["c3_exclusion_of_meaningful_gain"]["rejected_unadjusted"] is False


def test_c1_iut_max_pvalue_and_validity_gates_separate() -> None:
    rng = np.random.RandomState(202)
    n = 300
    y0 = rng.randint(0, 2, size=n)
    y1 = y0.copy()
    s0 = rng.randn(n) + 1.6 * y1
    s1 = s0 + 1.2  # constant positive shift: preserves AUROC while breaching FPR on C2

    boot = paired_bootstrap_metrics(y0, s0, y1, s1, threshold=1.6, n_bootstrap=250, seed=202)
    # 1. Valid source calibration
    res_ok = evaluate_h1_and_recall_decline(
        y0, s0, y1, s1, threshold=1.6, boot=boot,
        source_calibration_summary={"status": "CALIBRATED", "n0": 150, "min_n0_required": 59, "is_constant_scores": False},
        is_clustered_dependent=False,
    )
    comp = res_ok["components"]
    expected_iut = max(comp["p_source_disc_gt_min"], comp["p_auroc_noninferiority"], comp["target_fpr_breach_test"]["p_value"])
    assert abs(res_ok["p_value_c1_iut"] - expected_iut) < 1e-12
    assert res_ok["h1_intersection_union_pass"] is True

    # 2. Failed calibration gate (n0 = 30 < 59): IUT p-value unchanged cleanly, yet final C1 gate fails!
    res_refused = evaluate_h1_and_recall_decline(
        y0, s0, y1, s1, threshold=1.6, boot=boot,
        source_calibration_summary={"status": "REFUSED_INSUFFICIENT_NEGATIVES", "n0": 30, "min_n0_required": 59, "is_constant_scores": False},
        is_clustered_dependent=False,
    )
    assert abs(res_refused["p_value_c1_iut"] - expected_iut) < 1e-12
    assert res_refused["validity_gates"]["all_c1_validity_gates_passed"] is False
    assert res_refused["h1_intersection_union_pass"] is False
    assert res_refused["holm_bonferroni_confirmatory"]["hypotheses"]["C1_operational_iut"]["final_confirmatory_reject"] is False


def test_holm_bonferroni_avoids_three_unadjusted_ci_fallacy() -> None:
    # All 3 p-values < 0.05 unadjusted, yet none clears step-down alpha/3 = 0.0167
    res_fail = holm_bonferroni_adjust({"C1": 0.020, "C2": 0.022, "C3": 0.024}, alpha_fw=0.05)
    for k in ("C1", "C2", "C3"):
        assert res_fail[k]["rejected_holm"] is False
        assert res_fail[k]["holm_adjusted_p_value"] >= 0.060 - 1e-12

    # Two strongly significant, one null
    res_mix = holm_bonferroni_adjust({"C1": 0.85, "C2": 0.004, "C3": 0.015}, alpha_fw=0.05)
    assert res_mix["C2"]["rejected_holm"] is True
    assert abs(res_mix["C2"]["holm_adjusted_p_value"] - 0.012) < 1e-12
    assert res_mix["C3"]["rejected_holm"] is True
    assert abs(res_mix["C3"]["holm_adjusted_p_value"] - 0.030) < 1e-12
    assert res_mix["C1"]["rejected_holm"] is False


def test_c3_empirical_pilot_resampling_holm_and_boundary_rate() -> None:
    # Check C3 exclusion boundary uniformity at exact D_true == +0.025 across MC reps
    rng = np.random.RandomState(303)
    sigma0 = 1.30
    auc0 = auroc_for_sigma(sigma0)
    sigma1 = sigma_for_auroc(auc0 + 0.025, noise_scale=1.0)
    rho = 0.90
    orth_sd = float(np.sqrt(1.0 - rho ** 2))
    beta1 = sigma1 - rho * sigma0

    reject_excl = 0
    n_rep = 100
    n = 350
    for i in range(n_rep):
        y1 = rng.randint(0, 2, size=n)
        s0 = rng.randn(n) + sigma0 * y1
        s1 = rho * s0 + orth_sd * rng.randn(n) + beta1 * y1
        boot = paired_bootstrap_metrics(y1, s0, y1, s1, threshold=1.0, n_bootstrap=150, seed=303 + i)
        if boot.p_values["p_c3_exclusion_lt_margin"] <= 0.05:
            reject_excl += 1
    assert 0.01 <= (reject_excl / n_rep) <= 0.12

    # Check empirical pilot resampling populates C3 & Holm FWER outputs cleanly
    y0_p = rng.randint(0, 2, 160)
    y1_p = y0_p.copy()
    y1_p[:15] = 1 - y1_p[:15]
    s0_p = rng.randn(160) + 1.4 * y0_p
    s1_p = 0.85 * s0_p + 0.15 + 0.2 * rng.randn(160)
    cids = [f"c_{j // 2}" for j in range(160)]
    emp = simulate_pilot_empirical_bootstrap_power(
        y0_pilot=y0_p,
        y1_pilot=y1_p,
        s0_pilot=s0_p,
        s1_pilot=s1_p,
        cluster_ids_pilot=cids,
        n_cal_clusters=100,
        n_test_clusters=120,
        n_mc=20,
        n_boot_inner=25,
        seed=55,
    )
    for k in ("marginal_c3_exclusion_power", "holm_c1_power", "holm_c2_power", "holm_c3_power"):
        assert 0.0 <= emp[k] <= 1.0
    assert emp["holm_c2_power"] <= emp["marginal_recall_at_fpr05_decline_power"] + 1e-12
    assert emp["mc_se"]["holm_c3"] >= 0.0
