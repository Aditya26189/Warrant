"""Prospective Joint H1, Recall@FPR, and Transition Precision Power Analysis.

Repaired in Phase 9 after Priority Zero audit:
- Uses exact inverse-normal Gaussian separation (`sigma1 = sqrt(2) * Phi^{-1}(AUROC_1) * scale_1`)
  rather than the broken `2.5 * delta_auroc_true` linear approximation.
- Supports score variance compression (`score_compression_ratio`), cluster-level correlation
  (`cluster_sizes`, `intra_cluster_corr`) with cluster bootstrap, and both parametric
  binormal/latent-difficulty mechanisms plus non-parametric paired pilot cluster resampling.
- Explicitly audits and reports achieved simulation parameters alongside power components
  (`cal_success_rate`, `source_unbreached_rate`, marginal FPR/NI/recall@FPR05, joint H1).
"""

from __future__ import annotations

from math import sqrt
from typing import Any, Sequence

import numpy as np
from scipy.stats import norm

from .calibration import calibrate_np_threshold
from .metrics import (
    binary_auroc,
    evaluate_operating_metrics,
    exact_one_sided_binomial_fpr_test,
    holm_bonferroni_adjust,
    recall_at_matched_fpr,
)

__all__ = [
    "auroc_for_sigma",
    "binomial_half_width",
    "sigma_for_auroc",
    "simulate_joint_h1_power",
    "simulate_pilot_empirical_bootstrap_power",
]


def _fast_auroc(y: np.ndarray, s: np.ndarray) -> float | None:
    """Fast exact Mann-Whitney AUROC avoiding scipy overhead when untied."""
    n_pos = int(np.sum(y == 1))
    n_neg = y.size - n_pos
    if n_pos == 0 or n_neg == 0 or np.isnan(s).any():
        return None
    order = np.argsort(s, kind="mergesort")
    if not np.any(np.diff(s[order]) == 0.0):
        pos_rank_sum = float(np.sum(np.nonzero(y[order] == 1)[0] + 1))
        return float((pos_rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))
    return binary_auroc(y, s)


def _fast_auroc_and_tpr(
    y: np.ndarray, s: np.ndarray, *, target_fpr: float = 0.05
) -> tuple[float | None, float | None]:
    """Single-sort exact Mann-Whitney AUROC & linearly interpolated TPR@target_fpr (tie-exact)."""
    n_pos = int(np.sum(y == 1))
    n_neg = y.size - n_pos
    if n_pos == 0 or n_neg == 0 or np.isnan(s).any():
        return None, None
    order = np.argsort(-s, kind="mergesort")
    s_desc = s[order]
    y_desc = y[order]
    diffs = np.diff(s_desc)
    if np.all(diffs != 0.0):
        pos_pos = np.nonzero(y_desc == 1)[0]
        pos_rank_sum = float(np.sum(y.size - pos_pos))
        auroc = float((pos_rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))
        tps = np.cumsum(y_desc)
        fps = np.arange(1, y.size + 1) - tps
        fpr = np.r_[0.0, fps / n_neg]
        tpr = np.r_[0.0, tps / n_pos]
    else:
        distinct_idx = np.where(diffs != 0.0)[0]
        threshold_idxs = np.r_[distinct_idx, y_desc.size - 1]
        tps = np.cumsum(y_desc)[threshold_idxs]
        fps = (threshold_idxs + 1) - tps
        fpr = np.r_[0.0, fps / n_neg]
        tpr = np.r_[0.0, tps / n_pos]
        auroc = float(np.trapezoid(tpr, fpr))
    idx = max(0, int(np.searchsorted(fpr, target_fpr, side="right")) - 1)
    if idx == fpr.size - 1 or fpr[idx] == target_fpr:
        return auroc, float(tpr[idx])
    frac = (target_fpr - fpr[idx]) / max(float(fpr[idx + 1] - fpr[idx]), 1e-12)
    return auroc, float(tpr[idx] + frac * (tpr[idx + 1] - tpr[idx]))


def _prepare_score_groups(s: np.ndarray) -> tuple[np.ndarray, int]:
    """Pre-map array indices onto descending unique-score group ids 0..G-1."""
    s_a = np.asarray(s, dtype=np.float64)
    order = np.argsort(-s_a, kind="mergesort")
    s_desc = s_a[order]
    is_new = np.empty(s_desc.size, dtype=bool)
    is_new[0] = True
    is_new[1:] = s_desc[1:] != s_desc[:-1]
    g_sorted = np.cumsum(is_new) - 1
    inv = np.empty_like(g_sorted)
    inv[order] = g_sorted
    return inv, int(g_sorted[-1] + 1)


def _weighted_auroc_and_tpr(
    grp_ids: np.ndarray,
    n_groups: int,
    w_pos_item: np.ndarray,
    w_neg_item: np.ndarray,
    *,
    target_fpr: float = 0.05,
) -> tuple[float | None, float | None]:
    """Compute exact Mann-Whitney AUROC & TPR@FPR from pre-grouped score integer weights."""
    wp = np.bincount(grp_ids, weights=w_pos_item, minlength=n_groups)
    wn = np.bincount(grp_ids, weights=w_neg_item, minlength=n_groups)
    keep = (wp + wn) > 0.0
    wp = wp[keep]
    wn = wn[keep]
    if wp.size == 0:
        return None, None
    tps = np.cumsum(wp)
    fps = np.cumsum(wn)
    n_pos = float(tps[-1])
    n_neg = float(fps[-1])
    if n_pos <= 0.0 or n_neg <= 0.0:
        return None, None
    fpr = np.r_[0.0, fps / n_neg]
    tpr = np.r_[0.0, tps / n_pos]
    auroc = float(np.trapezoid(tpr, fpr))
    idx = max(0, int(np.searchsorted(fpr, target_fpr, side="right")) - 1)
    if idx == fpr.size - 1 or fpr[idx] == target_fpr:
        return auroc, float(tpr[idx])
    x0, x1 = float(fpr[idx]), float(fpr[idx + 1])
    if x1 <= x0:
        return auroc, float(tpr[idx + 1])
    frac = (target_fpr - x0) / (x1 - x0)
    return auroc, float(tpr[idx] + frac * (tpr[idx + 1] - tpr[idx]))


def auroc_for_sigma(sigma: float, *, noise_scale: float = 1.0) -> float:
    """Exact theoretical AUROC for N(0, noise_scale^2) vs N(sigma, noise_scale^2)."""
    if noise_scale <= 0.0:
        raise ValueError("noise_scale must be > 0")
    return float(norm.cdf(float(sigma) / (sqrt(2.0) * float(noise_scale))))


def sigma_for_auroc(auroc: float, *, noise_scale: float = 1.0) -> float:
    """Exact signal separation sigma achieving `auroc` under equal-variance normal classes."""
    clipped = float(np.clip(auroc, 1e-5, 1.0 - 1e-5))
    return float(sqrt(2.0) * float(noise_scale) * float(norm.ppf(clipped)))


def binomial_half_width(n: int, p: float = 0.5) -> float:
    """Normal-approx 95% CI half-width at `(n, p)`."""
    if n <= 0:
        return float("nan")
    return float(1.959963985 * sqrt(p * (1.0 - p) / n))


def _generate_cluster_assignment(
    rng: np.random.RandomState, n_items: int, cluster_sizes: Sequence[int] | None
) -> list[np.ndarray]:
    if not cluster_sizes:
        return [np.array([i], dtype=np.int64) for i in range(n_items)]
    # Sample clusters with replacement from empirical size distribution until reaching n_items
    emp_sizes = np.asarray(cluster_sizes, dtype=np.int64)
    groups: list[np.ndarray] = []
    cur = 0
    while cur < n_items:
        sz = int(emp_sizes[rng.randint(0, emp_sizes.size)])
        take = min(sz, n_items - cur)
        groups.append(np.arange(cur, cur + take, dtype=np.int64))
        cur += take
    return groups


def _mc_se(p: float, n_mc: int) -> float:
    return float(sqrt(max(0.0, p * (1.0 - p)) / max(1, n_mc)))


def _boot_p_ge(vals: list[float], cutoff: float) -> float:
    if not vals:
        return 1.0
    arr = np.asarray(vals, dtype=np.float64)
    return float((1 + int(np.sum(arr <= cutoff))) / (arr.size + 1))


def _boot_p_le(vals: list[float], cutoff: float) -> float:
    if not vals:
        return 1.0
    arr = np.asarray(vals, dtype=np.float64)
    return float((1 + int(np.sum(arr >= cutoff))) / (arr.size + 1))


def simulate_joint_h1_power(
    *,
    n_cal: int,
    n_test: int,
    p_y0: float,
    p_01_given_0: float,
    p_10_given_1: float,
    auc_separation_sigma: float = 1.65,
    paired_corr: float = 0.90,
    target_shift_delta: float = 0.15,
    delta_auroc_true: float = -0.036,
    score_compression_ratio: float = 1.0,
    mode: str = "binormal",
    cluster_sizes_cal: Sequence[int] | None = None,
    cluster_sizes_test: Sequence[int] | None = None,
    intra_cluster_corr: float = 0.0,
    n_mc: int = 500,
    n_boot_inner: int = 250,
    budget_B: float = 0.05,
    delta: float = 0.05,
    alpha: float = 0.05,
    min_source_auroc_lower: float = 0.70,
    auroc_noninf_margin: float = -0.05,
    recall_fpr05_decline_margin: float = -0.05,
    incremental_auroc_excl_margin: float = 0.025,
    compute_recall_at_fpr05: bool = False,
    use_oracle_threshold: float | None = None,
    seed: int = 1729,
) -> dict[str, Any]:
    """Simulate NP calibration + paired (C0, C2) outcomes, scores, and all component H1 power rates.

    Modes:
    - `"binormal"`: Class-conditional normal draws `(s0 | y0) ~ N(sigma0*y0, 1)`,
      `(s1 | y1) ~ N(target_shift_delta + sigma1*y1, compression^2)` with paired noise correlation
      `paired_corr` and exact quantile-inverted `sigma1 = sigma_for_auroc(auc0 + delta_auroc_true, noise_scale=compression)`.
      When `paired_corr == 1.0`, `compression == 1.0`, `p_01 == 0`, `p_10 == 0`, and `delta_auroc_true == 0`,
      s0 and s1 share identical ordering deterministically.
    - `"pilot_anchored"`: Models strong marginal question-score retention (`corr(s0, s1) ~ 0.90-0.95`
      even across flips `y0 != y1`) by drawing latent score `s0`, contracting & shifting `s1` via
      `compression * s0 + target_shift_delta + noise_c1` calibrated to hit `AUROC_1 = auc0 + delta_auroc_true`.
    """
    if mode not in ("binormal", "pilot_anchored"):
        raise ValueError(f"Unsupported simulation mode: {mode}")
    if score_compression_ratio <= 0.0:
        raise ValueError("score_compression_ratio must be > 0")
    if not (0.0 <= intra_cluster_corr < 1.0):
        raise ValueError("intra_cluster_corr must be in [0, 1)")

    rng = np.random.RandomState(seed)

    auc0_theo = auroc_for_sigma(auc_separation_sigma, noise_scale=1.0)
    auc1_theo = float(np.clip(auc0_theo + delta_auroc_true, 1e-5, 1.0 - 1e-5))
    sigma1_theo = sigma_for_auroc(auc1_theo, noise_scale=score_compression_ratio)

    # PSD 2x2 correlation matrix handling exact paired_corr == 1.0 cleanly
    clipped_corr = float(np.clip(paired_corr, -1.0, 1.0))

    pass_cal = 0
    pass_src_unbreached = 0
    pass_fpr = 0
    pass_noninf = 0
    pass_joint = 0
    pass_recall_fpr05_decline = 0
    pass_c3_excl = 0
    pass_holm_c1 = 0
    pass_holm_c2 = 0
    pass_holm_c3 = 0
    pass_holm_all_c2_c3 = 0
    pass_holm_any = 0
    n_boot_undefined = 0

    observed_n01: list[int] = []
    observed_n10: list[int] = []
    ach_auc0: list[float] = []
    ach_auc1: list[float] = []
    ach_d_auc: list[float] = []
    ach_d_inc: list[float] = []
    ach_d_rec05: list[float] = []
    ach_var_s0: list[float] = []
    ach_var_s1: list[float] = []
    ach_mean_d: list[float] = []
    ach_corr_marg: list[float] = []
    ach_corr_cond: list[float] = []
    ach_py0: list[float] = []
    ach_py1: list[float] = []
    ach_p01: list[float] = []
    ach_p10: list[float] = []
    ach_boot_se: list[float] = []

    # Pre-calibrate additive target-label weight for `pilot_anchored` on a separate 40k generative draw
    # so population AUROC_1 == auc1_theo (zero test leakage; calibrates DGP parameter only).
    rho_t = float(np.clip(paired_corr, 0.0, 0.9999))
    anchored_beta = 0.0
    anchored_offset = 0.0
    if mode == "pilot_anchored":
        pop_rng = np.random.RandomState(seed + 99991)
        py0_pop = (pop_rng.rand(40000) < p_y0).astype(np.int64)
        pf01 = (py0_pop == 0) & (pop_rng.rand(40000) < p_01_given_0)
        pf10 = (py0_pop == 1) & (pop_rng.rand(40000) < p_10_given_1)
        py1_pop = py0_pop.copy()
        py1_pop[pf01] = 1
        py1_pop[pf10] = 0
        ps0_pop = pop_rng.randn(40000) + auc_separation_sigma * py0_pop
        pnoise = sqrt(max(1e-8, 1.0 - rho_t ** 2)) * pop_rng.randn(40000)
        ps1_base = score_compression_ratio * (rho_t * ps0_pop + pnoise)
        lo, hi = -2.0, 4.0
        for _ in range(28):
            mid = 0.5 * (lo + hi)
            auc_mid = binary_auroc(py1_pop, ps1_base + mid * py1_pop)
            if auc_mid is not None and auc_mid < auc1_theo:
                lo = mid
            else:
                hi = mid
        anchored_beta = 0.5 * (lo + hi)
        anchored_offset = -float(np.mean((ps1_base + anchored_beta * py1_pop)[py1_pop == 0]))

    def _draw_clustered_normals(n_items: int, groups: list[np.ndarray], corr_2d: float) -> np.ndarray:
        z0_ind = rng.randn(n_items)
        if corr_2d >= 1.0 - 1e-12:
            z1_ind = z0_ind.copy()
        elif corr_2d <= -1.0 + 1e-12:
            z1_ind = -z0_ind
        else:
            orth = rng.randn(n_items)
            z1_ind = corr_2d * z0_ind + sqrt(1.0 - corr_2d ** 2) * orth

        if intra_cluster_corr <= 0.0:
            return np.column_stack([z0_ind, z1_ind])

        # Shared cluster latent term preserves unit marginal variance per dimension
        w_cl = sqrt(intra_cluster_corr)
        w_in = sqrt(1.0 - intra_cluster_corr)
        z0_cl = np.empty(n_items, dtype=np.float64)
        z1_cl = np.empty(n_items, dtype=np.float64)
        for grp in groups:
            c0 = rng.randn()
            c1 = (
                c0
                if corr_2d >= 1.0 - 1e-12
                else (-c0 if corr_2d <= -1.0 + 1e-12 else corr_2d * c0 + sqrt(1.0 - corr_2d ** 2) * rng.randn())
            )
            z0_cl[grp] = c0
            z1_cl[grp] = c1
        return np.column_stack([w_cl * z0_cl + w_in * z0_ind, w_cl * z1_cl + w_in * z1_ind])

    for _ in range(n_mc):
        # 1. Independent source calibration draw
        cal_groups = _generate_cluster_assignment(rng, n_cal, cluster_sizes_cal)
        if use_oracle_threshold is not None:
            thr = float(use_oracle_threshold)
            pass_cal += 1
        else:
            z_cal = _draw_clustered_normals(n_cal, cal_groups, 1.0)[:, 0]
            y_cal = (rng.rand(n_cal) < p_y0).astype(np.int64)
            s_cal = z_cal + auc_separation_sigma * y_cal
            rec = calibrate_np_threshold(s_cal[y_cal == 0], budget_B=budget_B, delta=delta)
            if rec.status != "CALIBRATED" or rec.threshold is None:
                continue
            pass_cal += 1
            thr = float(rec.threshold)

        # 2. Independent paired test draw
        test_groups = _generate_cluster_assignment(rng, n_test, cluster_sizes_test)
        n_test_clusters = len(test_groups)

        if mode == "binormal":
            y0 = (rng.rand(n_test) < p_y0).astype(np.int64)
            flips_to_1 = (y0 == 0) & (rng.rand(n_test) < p_01_given_0)
            flips_to_0 = (y0 == 1) & (rng.rand(n_test) < p_10_given_1)
            y1 = y0.copy()
            y1[flips_to_1] = 1
            y1[flips_to_0] = 0

            latent = _draw_clustered_normals(n_test, test_groups, clipped_corr)
            s0 = latent[:, 0] + auc_separation_sigma * y0
            s1 = (
                score_compression_ratio * latent[:, 1]
                + sigma1_theo * y1
                + target_shift_delta
            )
        else:
            # Pilot-anchored mode: retains strong question-identity correlation across transitions
            # while DGP-calibrated `anchored_beta` guarantees population AUROC_1 == auc1_theo.
            u_base = _draw_clustered_normals(n_test, test_groups, clipped_corr)
            y0 = (rng.rand(n_test) < p_y0).astype(np.int64)
            flips_to_1 = (y0 == 0) & (rng.rand(n_test) < p_01_given_0)
            flips_to_0 = (y0 == 1) & (rng.rand(n_test) < p_10_given_1)
            y1 = y0.copy()
            y1[flips_to_1] = 1
            y1[flips_to_0] = 0

            s0 = u_base[:, 0] + auc_separation_sigma * y0
            raw_noise = sqrt(max(1e-8, 1.0 - rho_t ** 2)) * _draw_clustered_normals(
                n_test, test_groups, 1.0
            )[:, 0]
            s1_base = score_compression_ratio * (rho_t * s0 + raw_noise)
            s1 = s1_base + anchored_beta * y1 + anchored_offset + target_shift_delta

        observed_n01.append(int(np.sum(flips_to_1)))
        observed_n10.append(int(np.sum(flips_to_0)))

        auc0 = binary_auroc(y0, s0)
        auc1 = binary_auroc(y1, s1)
        auc_frz = binary_auroc(y1, s0)
        if auc0 is not None and auc1 is not None:
            ach_auc0.append(auc0)
            ach_auc1.append(auc1)
            ach_d_auc.append(auc1 - auc0)
        if auc1 is not None and auc_frz is not None:
            ach_d_inc.append(auc1 - auc_frz)
        r0_05 = recall_at_matched_fpr(y0, s0, target_fpr=budget_B)
        r1_05 = recall_at_matched_fpr(y1, s1, target_fpr=budget_B)
        if r0_05 is not None and r1_05 is not None:
            ach_d_rec05.append(r1_05 - r0_05)

        ach_var_s0.append(float(np.var(s0, ddof=1)))
        ach_var_s1.append(float(np.var(s1, ddof=1)))
        ach_mean_d.append(float(np.mean(s1 - s0)))
        if float(np.std(s0)) > 0.0 and float(np.std(s1)) > 0.0:
            ach_corr_marg.append(float(np.corrcoef(s0, s1)[0, 1]))
        g00 = (y0 == 0) & (y1 == 0)
        if np.sum(g00) > 2 and float(np.std(s0[g00])) > 0.0 and float(np.std(s1[g00])) > 0.0:
            ach_corr_cond.append(float(np.corrcoef(s0[g00], s1[g00])[0, 1]))
        ach_py0.append(float(np.mean(y0)))
        ach_py1.append(float(np.mean(y1)))
        n0_y0 = int(np.sum(y0 == 0))
        n1_y0 = int(np.sum(y0 == 1))
        if n0_y0 > 0:
            ach_p01.append(float(np.sum(flips_to_1) / n0_y0))
        if n1_y0 > 0:
            ach_p10.append(float(np.sum(flips_to_0) / n1_y0))

        m1 = evaluate_operating_metrics(y1, s1, threshold=thr)
        fpr_test = exact_one_sided_binomial_fpr_test(
            m1.fp, m1.n_neg, budget_B=budget_B, alpha=alpha
        )
        ok_fpr = bool(fpr_test["reject_null_breach"])
        if ok_fpr:
            pass_fpr += 1

        # Paired (cluster-aware if clustered!) bootstrap for C1 NI, C2 Recall@5%, & C3 Exclusion
        a0_vals = []
        d_aucs = []
        d_recs05 = []
        d_incs = []
        if cluster_sizes_test:
            max_sz = max(g.size for g in test_groups)
            cl_pad = np.zeros((n_test_clusters, max_sz), dtype=np.int64)
            cl_mask = np.zeros((n_test_clusters, max_sz), dtype=bool)
            for ci, grp in enumerate(test_groups):
                cl_pad[ci, : grp.size] = grp
                cl_mask[ci, : grp.size] = True
        for _b in range(n_boot_inner):
            if cluster_sizes_test:
                sampled_c = rng.randint(0, n_test_clusters, size=n_test_clusters)
                bi = cl_pad[sampled_c][cl_mask[sampled_c]]
            else:
                bi = rng.randint(0, n_test, size=n_test)
            if compute_recall_at_fpr05:
                a0, rr0 = _fast_auroc_and_tpr(y0[bi], s0[bi], target_fpr=budget_B)
                a1, rr1 = _fast_auroc_and_tpr(y1[bi], s1[bi], target_fpr=budget_B)
                a_frz = _fast_auroc(y1[bi], s0[bi])
                if rr0 is not None and rr1 is not None:
                    d_recs05.append(rr1 - rr0)
                if a1 is not None and a_frz is not None:
                    d_incs.append(a1 - a_frz)
            else:
                a0 = _fast_auroc(y0[bi], s0[bi])
                a1 = _fast_auroc(y1[bi], s1[bi])
            if a0 is not None:
                a0_vals.append(a0)
            if a0 is not None and a1 is not None:
                d_aucs.append(a1 - a0)
            else:
                n_boot_undefined += 1

        if d_aucs:
            ach_boot_se.append(float(np.std(d_aucs, ddof=1)))
        p_ni = _boot_p_ge(d_aucs, auroc_noninf_margin)
        p_sd = _boot_p_ge(a0_vals, min_source_auroc_lower)
        ok_noninf = bool(d_aucs and float(np.percentile(d_aucs, 5.0)) > auroc_noninf_margin)
        if ok_noninf:
            pass_noninf += 1
        ok_rec_decline = bool(
            d_recs05 and float(np.percentile(d_recs05, 95.0)) < recall_fpr05_decline_margin
        )
        if ok_rec_decline:
            pass_recall_fpr05_decline += 1
        ok_c3_excl = bool(
            d_incs and float(np.percentile(d_incs, 95.0)) < incremental_auroc_excl_margin
        )
        if ok_c3_excl:
            pass_c3_excl += 1

        m0 = evaluate_operating_metrics(y0, s0, threshold=thr)
        src_test = exact_one_sided_binomial_fpr_test(
            m0.fp, m0.n_neg, budget_B=budget_B, alpha=alpha
        )
        src_ok = not bool(src_test["reject_null_breach"])
        if src_ok:
            pass_src_unbreached += 1
        if ok_fpr and ok_noninf and src_ok:
            pass_joint += 1

        if compute_recall_at_fpr05:
            p_c1_iut = float(max(p_sd, p_ni, float(fpr_test["p_value"])))
            p_c2 = _boot_p_le(d_recs05, recall_fpr05_decline_margin)
            p_c3 = _boot_p_le(d_incs, incremental_auroc_excl_margin)
            holm = holm_bonferroni_adjust(
                {"C1": p_c1_iut, "C2": p_c2, "C3": p_c3}, alpha_fw=alpha
            )
            hc1 = bool(src_ok and holm["C1"]["rejected_holm"])
            hc2 = bool(holm["C2"]["rejected_holm"])
            hc3 = bool(holm["C3"]["rejected_holm"])
            if hc1:
                pass_holm_c1 += 1
            if hc2:
                pass_holm_c2 += 1
            if hc3:
                pass_holm_c3 += 1
            if hc2 and hc3:
                pass_holm_all_c2_c3 += 1
            if hc1 or hc2 or hc3:
                pass_holm_any += 1

    joint_p = float(pass_joint / n_mc)
    rec05_p = float(pass_recall_fpr05_decline / n_mc) if compute_recall_at_fpr05 else None
    c3_p = float(pass_c3_excl / n_mc) if compute_recall_at_fpr05 else None
    hc1_p = float(pass_holm_c1 / n_mc) if compute_recall_at_fpr05 else None
    hc2_p = float(pass_holm_c2 / n_mc) if compute_recall_at_fpr05 else None
    hc3_p = float(pass_holm_c3 / n_mc) if compute_recall_at_fpr05 else None

    return {
        "n_mc": n_mc,
        "n_boot_inner": n_boot_inner,
        "n_cal": n_cal,
        "n_test": n_test,
        "mode": mode,
        "clustered": bool(cluster_sizes_cal or cluster_sizes_test),
        "intended_auc_c0": auc0_theo,
        "intended_auc_c2": auc1_theo,
        "intended_delta_auroc": float(auc1_theo - auc0_theo),
        "intended_target_shift_delta": float(target_shift_delta),
        "intended_score_compression_ratio": float(score_compression_ratio),
        "achieved_mean_auc_c0": float(np.mean(ach_auc0)) if ach_auc0 else None,
        "achieved_mean_auc_c2": float(np.mean(ach_auc1)) if ach_auc1 else None,
        "achieved_mean_delta_auroc": float(np.mean(ach_d_auc)) if ach_d_auc else None,
        "achieved_mean_incremental_d": float(np.mean(ach_d_inc)) if ach_d_inc else None,
        "achieved_mean_delta_recall_at_fpr05": float(np.mean(ach_d_rec05)) if ach_d_rec05 else None,
        "achieved_mean_boot_se_delta_auroc": float(np.mean(ach_boot_se)) if ach_boot_se else None,
        "achieved_var_s0": float(np.mean(ach_var_s0)) if ach_var_s0 else None,
        "achieved_var_s1": float(np.mean(ach_var_s1)) if ach_var_s1 else None,
        "achieved_mean_d": float(np.mean(ach_mean_d)) if ach_mean_d else None,
        "achieved_marginal_corr_s0_s1": float(np.mean(ach_corr_marg)) if ach_corr_marg else None,
        "achieved_within_g00_corr": float(np.mean(ach_corr_cond)) if ach_corr_cond else None,
        "achieved_p_y0": float(np.mean(ach_py0)) if ach_py0 else None,
        "achieved_p_y1": float(np.mean(ach_py1)) if ach_py1 else None,
        "achieved_p_01_given_0": float(np.mean(ach_p01)) if ach_p01 else None,
        "achieved_p_10_given_1": float(np.mean(ach_p10)) if ach_p10 else None,
        "cal_success_rate": float(pass_cal / n_mc),
        "source_unbreached_rate": float(pass_src_unbreached / n_mc),
        "marginal_fpr_breach_power": float(pass_fpr / n_mc),
        "marginal_auroc_noninf_power": float(pass_noninf / n_mc),
        "marginal_recall_at_fpr05_decline_power": rec05_p,
        "marginal_c3_exclusion_power": c3_p,
        "joint_h1_power": joint_p,
        "holm_c1_power": hc1_p,
        "holm_c2_power": hc2_p,
        "holm_c3_power": hc3_p,
        "holm_both_c2_c3_power": (float(pass_holm_all_c2_c3 / n_mc) if compute_recall_at_fpr05 else None),
        "holm_any_power": (float(pass_holm_any / n_mc) if compute_recall_at_fpr05 else None),
        "mc_se": {
            "joint_h1": _mc_se(joint_p, n_mc),
            "marginal_c2": _mc_se(rec05_p, n_mc) if rec05_p is not None else None,
            "marginal_c3": _mc_se(c3_p, n_mc) if c3_p is not None else None,
            "holm_c1": _mc_se(hc1_p, n_mc) if hc1_p is not None else None,
            "holm_c2": _mc_se(hc2_p, n_mc) if hc2_p is not None else None,
            "holm_c3": _mc_se(hc3_p, n_mc) if hc3_p is not None else None,
        },
        "n_boot_undefined": int(n_boot_undefined),
        "expected_n_g01": float(np.mean(observed_n01)) if observed_n01 else 0.0,
        "expected_n_g10": float(np.mean(observed_n10)) if observed_n10 else 0.0,
        "illustrative_half_width_g01": (
            binomial_half_width(max(1, int(round(float(np.mean(observed_n01))))))
            if observed_n01
            else None
        ),
        "illustrative_half_width_g10": (
            binomial_half_width(max(1, int(round(float(np.mean(observed_n10))))))
            if observed_n10
            else None
        ),
    }


def simulate_pilot_empirical_bootstrap_power(
    *,
    y0_pilot: np.ndarray,
    y1_pilot: np.ndarray,
    s0_pilot: np.ndarray,
    s1_pilot: np.ndarray,
    cluster_ids_pilot: Sequence[str],
    n_cal_clusters: int,
    n_test_clusters: int,
    cluster_representative_only: bool = True,
    n_mc: int = 500,
    n_boot_inner: int = 250,
    budget_B: float = 0.05,
    delta: float = 0.05,
    alpha: float = 0.05,
    auroc_noninf_margin: float = -0.05,
    recall_fpr05_decline_margin: float = -0.05,
    incremental_auroc_excl_margin: float = 0.025,
    min_source_auroc_lower: float = 0.70,
    extra_target_shift: float = 0.0,
    seed: int = 1729,
) -> dict[str, Any]:
    """Non-parametric paired pilot cluster resampling power sensitivity analysis.

    Resamples actual pilot clusters with replacement up to `(n_cal_clusters, n_test_clusters)`
    preserving the empirical `(y0, y1, s0, s1)` joint law, contraction, and transition coupling,
    with optional `extra_target_shift` sensitivity around the pilot shift.
    """
    y0_p = np.asarray(y0_pilot, dtype=np.int64)
    y1_p = np.asarray(y1_pilot, dtype=np.int64)
    s0_p = np.asarray(s0_pilot, dtype=np.float64)
    s1_p = np.asarray(s1_pilot, dtype=np.float64) + float(extra_target_shift)

    by_cid: dict[str, list[int]] = {}
    for idx, cid in enumerate(cluster_ids_pilot):
        by_cid.setdefault(str(cid), []).append(idx)
    clusters = [np.asarray(idxs, dtype=np.int64) for _, idxs in sorted(by_cid.items())]
    n_pilot_cl = len(clusters)

    n_pilot_items = int(y0_p.size)
    cl_item_mat = np.zeros((n_pilot_cl, n_pilot_items), dtype=np.float64)
    for c_idx, c_arr in enumerate(clusters):
        cl_item_mat[c_idx, c_arr] = 1.0
    grp0, g0_n = _prepare_score_groups(s0_p)
    grp1, g1_n = _prepare_score_groups(s1_p)

    rng = np.random.RandomState(seed)
    pass_cal = pass_src_ok = pass_fpr = pass_noninf = pass_rec05 = pass_joint = 0
    pass_c3 = pass_hc1 = pass_hc2 = pass_hc3 = pass_hall = pass_hany = 0
    boot_ses = []
    d_aucs_mc = []
    d_inc_mc = []
    d_rec05_mc = []

    def _sample_items(n_cl: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        picks = rng.randint(0, n_pilot_cl, size=n_cl)
        if cluster_representative_only:
            idxs = np.array([clusters[c][rng.randint(0, clusters[c].size)] for c in picks], dtype=np.int64)
            return y0_p[idxs], y1_p[idxs], s0_p[idxs], s1_p[idxs], idxs
        all_idx = np.concatenate([clusters[c] for c in picks])
        return y0_p[all_idx], y1_p[all_idx], s0_p[all_idx], s1_p[all_idx], picks

    for _ in range(n_mc):
        yc0, _yc1, sc0, _sc1, _ = _sample_items(n_cal_clusters)
        rec = calibrate_np_threshold(sc0[yc0 == 0], budget_B=budget_B, delta=delta)
        if rec.status != "CALIBRATED" or rec.threshold is None:
            continue
        pass_cal += 1
        thr = float(rec.threshold)

        yt0, yt1, st0, st1, t_src_ids = _sample_items(n_test_clusters)
        a0 = binary_auroc(yt0, st0)
        a1 = binary_auroc(yt1, st1)
        a_frz = binary_auroc(yt1, st0)
        if a0 is not None and a1 is not None:
            d_aucs_mc.append(a1 - a0)
        if a1 is not None and a_frz is not None:
            d_inc_mc.append(a1 - a_frz)
        rr0 = recall_at_matched_fpr(yt0, st0, target_fpr=budget_B)
        rr1 = recall_at_matched_fpr(yt1, st1, target_fpr=budget_B)
        if rr0 is not None and rr1 is not None:
            d_rec05_mc.append(rr1 - rr0)

        m0 = evaluate_operating_metrics(yt0, st0, threshold=thr)
        m1 = evaluate_operating_metrics(yt1, st1, threshold=thr)
        src_test = exact_one_sided_binomial_fpr_test(m0.fp, m0.n_neg, budget_B=budget_B, alpha=alpha)
        tgt_test = exact_one_sided_binomial_fpr_test(m1.fp, m1.n_neg, budget_B=budget_B, alpha=alpha)
        src_ok = not bool(src_test["reject_null_breach"])
        ok_fpr = bool(tgt_test["reject_null_breach"])
        if src_ok:
            pass_src_ok += 1
        if ok_fpr:
            pass_fpr += 1

        a0_b, d_b, r_b, inc_b = [], [], [], []
        nt_cl = t_src_ids.size
        for _b in range(n_boot_inner):
            sc = rng.randint(0, nt_cl, size=nt_cl)
            drawn_ids = t_src_ids[sc]
            if cluster_representative_only:
                w = np.bincount(drawn_ids, minlength=n_pilot_items).astype(np.float64)
            else:
                cl_w = np.bincount(drawn_ids, minlength=n_pilot_cl).astype(np.float64)
                w = cl_w @ cl_item_mat
            w_p0 = w * y0_p
            w_n0 = w - w_p0
            w_p1 = w * y1_p
            w_n1 = w - w_p1
            ba0, br0 = _weighted_auroc_and_tpr(grp0, g0_n, w_p0, w_n0, target_fpr=budget_B)
            ba1, br1 = _weighted_auroc_and_tpr(grp1, g1_n, w_p1, w_n1, target_fpr=budget_B)
            ba_frz, _ = _weighted_auroc_and_tpr(grp0, g0_n, w_p1, w_n1, target_fpr=budget_B)
            if ba0 is not None:
                a0_b.append(ba0)
            if ba0 is not None and ba1 is not None:
                d_b.append(ba1 - ba0)
            if ba1 is not None and ba_frz is not None:
                inc_b.append(ba1 - ba_frz)
            if br0 is not None and br1 is not None:
                r_b.append(br1 - br0)
        if d_b:
            boot_ses.append(float(np.std(d_b, ddof=1)))
        ok_noninf = bool(d_b and float(np.percentile(d_b, 5.0)) > auroc_noninf_margin)
        ok_r05 = bool(r_b and float(np.percentile(r_b, 95.0)) < recall_fpr05_decline_margin)
        ok_c3 = bool(inc_b and float(np.percentile(inc_b, 95.0)) < incremental_auroc_excl_margin)
        if ok_noninf:
            pass_noninf += 1
        if ok_r05:
            pass_rec05 += 1
        if ok_c3:
            pass_c3 += 1
        if ok_fpr and ok_noninf and src_ok:
            pass_joint += 1
        p_c1_iut = float(
            max(
                _boot_p_ge(a0_b, min_source_auroc_lower),
                _boot_p_ge(d_b, auroc_noninf_margin),
                float(tgt_test["p_value"]),
            )
        )
        p_c2 = _boot_p_le(r_b, recall_fpr05_decline_margin)
        p_c3 = _boot_p_le(inc_b, incremental_auroc_excl_margin)
        hm = holm_bonferroni_adjust({"C1": p_c1_iut, "C2": p_c2, "C3": p_c3}, alpha_fw=alpha)
        hc1 = bool(src_ok and hm["C1"]["rejected_holm"])
        hc2 = bool(hm["C2"]["rejected_holm"])
        hc3 = bool(hm["C3"]["rejected_holm"])
        if hc1:
            pass_hc1 += 1
        if hc2:
            pass_hc2 += 1
        if hc3:
            pass_hc3 += 1
        if hc2 and hc3:
            pass_hall += 1
        if hc1 or hc2 or hc3:
            pass_hany += 1

    j_p = float(pass_joint / n_mc)
    r_p = float(pass_rec05 / n_mc)
    c3_p = float(pass_c3 / n_mc)
    hc1_p = float(pass_hc1 / n_mc)
    hc2_p = float(pass_hc2 / n_mc)
    hc3_p = float(pass_hc3 / n_mc)
    return {
        "n_mc": n_mc,
        "n_boot_inner": n_boot_inner,
        "n_cal_clusters": n_cal_clusters,
        "n_test_clusters": n_test_clusters,
        "cluster_representative_only": cluster_representative_only,
        "extra_target_shift": float(extra_target_shift),
        "cal_success_rate": float(pass_cal / n_mc),
        "source_unbreached_rate": float(pass_src_ok / n_mc),
        "marginal_fpr_breach_power": float(pass_fpr / n_mc),
        "marginal_auroc_noninf_power": float(pass_noninf / n_mc),
        "marginal_recall_at_fpr05_decline_power": r_p,
        "marginal_c3_exclusion_power": c3_p,
        "joint_h1_power": j_p,
        "holm_c1_power": hc1_p,
        "holm_c2_power": hc2_p,
        "holm_c3_power": hc3_p,
        "holm_both_c2_c3_power": float(pass_hall / n_mc),
        "holm_any_power": float(pass_hany / n_mc),
        "mc_se": {
            "joint_h1": _mc_se(j_p, n_mc),
            "marginal_c2": _mc_se(r_p, n_mc),
            "marginal_c3": _mc_se(c3_p, n_mc),
            "holm_c1": _mc_se(hc1_p, n_mc),
            "holm_c2": _mc_se(hc2_p, n_mc),
            "holm_c3": _mc_se(hc3_p, n_mc),
        },
        "mean_delta_auroc": float(np.mean(d_aucs_mc)) if d_aucs_mc else None,
        "mean_incremental_d": float(np.mean(d_inc_mc)) if d_inc_mc else None,
        "mean_delta_recall_at_fpr05": float(np.mean(d_rec05_mc)) if d_rec05_mc else None,
        "mean_boot_se_delta_auroc": float(np.mean(boot_ses)) if boot_ses else None,
    }
