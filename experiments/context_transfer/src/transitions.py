"""Within-question correctness transitions, concordance C, and projection geometry.

Implements Phases 11 & 13:
1. Four-way transition groups G00, G01, G10, G11 with full score-distribution and
   threshold-crossing summaries.
2. Balanced Transition Direction Concordance:
   C = 0.5 * [Pr(d > 0 | G01) + Pr(d < 0 | G10)] with 0.5 tie credit (`None` if either empty).
3. Within-question discrimination: AUROC using d = s1 - s0 to separate G01 (1) vs G10 (0),
   invariant to a common additive offset, compared against s0 static-difficulty baseline,
   constant baseline (0.5), verbalized confidence change, and first-token entropy change.
4. Representation projection diagnostics: numerical check d = w^T (z1 - z0), common vector
   offset vs question-specific distortion, variance breakdown, and group displacement.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

import numpy as np

from .calibration import flag_scores
from .metrics import binary_auroc

__all__ = [
    "GroupTransitionSummary",
    "analyze_linear_projection",
    "analyze_transitions",
    "apply_linear_residualizer",
    "evaluate_static_vs_dynamic_models",
    "fit_linear_residualizer",
    "fit_static_vs_dynamic_models",
    "transition_concordance_and_auroc",
]


@dataclass(frozen=True)
class GroupTransitionSummary:
    group: str  # "G00" | "G01" | "G10" | "G11"
    meaning: str
    n: int
    s0_mean: float | None
    s0_median: float | None
    s1_mean: float | None
    s1_median: float | None
    d_mean: float | None
    d_median: float | None
    d_iqr: float | None
    d_std: float | None
    frac_d_gt_zero: float | None
    frac_d_lt_zero: float | None
    n_flagged_c0: int
    n_flagged_c1: int
    cross_0_to_1: int
    cross_1_to_0: int
    rate_flagged_c0: float | None
    rate_flagged_c1: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _summarize_group(
    name: str,
    meaning: str,
    mask: np.ndarray,
    s0: np.ndarray,
    s1: np.ndarray,
    d: np.ndarray,
    a0: np.ndarray,
    a1: np.ndarray,
) -> GroupTransitionSummary:
    n = int(np.sum(mask))
    if n == 0:
        return GroupTransitionSummary(
            group=name,
            meaning=meaning,
            n=0,
            s0_mean=None,
            s0_median=None,
            s1_mean=None,
            s1_median=None,
            d_mean=None,
            d_median=None,
            d_iqr=None,
            d_std=None,
            frac_d_gt_zero=None,
            frac_d_lt_zero=None,
            n_flagged_c0=0,
            n_flagged_c1=0,
            cross_0_to_1=0,
            cross_1_to_0=0,
            rate_flagged_c0=None,
            rate_flagged_c1=None,
        )

    s0_g, s1_g, d_g = s0[mask], s1[mask], d[mask]
    a0_g, a1_g = a0[mask], a1[mask]
    q25, q75 = np.percentile(d_g, [25.0, 75.0])
    f0 = int(np.sum(a0_g == 1))
    f1 = int(np.sum(a1_g == 1))
    return GroupTransitionSummary(
        group=name,
        meaning=meaning,
        n=n,
        s0_mean=float(np.mean(s0_g)),
        s0_median=float(np.median(s0_g)),
        s1_mean=float(np.mean(s1_g)),
        s1_median=float(np.median(s1_g)),
        d_mean=float(np.mean(d_g)),
        d_median=float(np.median(d_g)),
        d_iqr=float(q75 - q25),
        d_std=float(np.std(d_g, ddof=1)) if n > 1 else 0.0,
        frac_d_gt_zero=float(np.mean((d_g > 0.0) + 0.5 * (d_g == 0.0))),
        frac_d_lt_zero=float(np.mean((d_g < 0.0) + 0.5 * (d_g == 0.0))),
        n_flagged_c0=f0,
        n_flagged_c1=f1,
        cross_0_to_1=int(np.sum((a0_g == 0) & (a1_g == 1))),
        cross_1_to_0=int(np.sum((a0_g == 1) & (a1_g == 0))),
        rate_flagged_c0=float(f0 / n),
        rate_flagged_c1=float(f1 / n),
    )


def transition_concordance_and_auroc(
    y0: np.ndarray,
    y1: np.ndarray,
    d: np.ndarray,
    s0: np.ndarray | None = None,
) -> dict[str, Any]:
    """Compute balanced transition concordance C and within-question G01-vs-G10 AUROC."""
    y0_a = np.asarray(y0, dtype=np.int64)
    y1_a = np.asarray(y1, dtype=np.int64)
    d_a = np.asarray(d, dtype=np.float64)

    g01 = (y0_a == 0) & (y1_a == 1)
    g10 = (y0_a == 1) & (y1_a == 0)
    n01 = int(np.sum(g01))
    n10 = int(np.sum(g10))

    p01 = float(np.mean((d_a[g01] > 0.0) + 0.5 * (d_a[g01] == 0.0))) if n01 > 0 else None
    p10 = float(np.mean((d_a[g10] < 0.0) + 0.5 * (d_a[g10] == 0.0))) if n10 > 0 else None
    if p01 is not None and p10 is not None:
        concordance = 0.5 * (p01 + p10)
    else:
        concordance = None

    # Change-score AUROC separating G01 (1) from G10 (0)
    disc_mask = g01 | g10
    if n01 > 0 and n10 > 0:
        disc_y = (y1_a[disc_mask] == 1).astype(np.int64)  # G01=1, G10=0
        within_auroc_d = binary_auroc(disc_y, d_a[disc_mask])
        static_s0_auroc = (
            binary_auroc(disc_y, np.asarray(s0, dtype=np.float64)[disc_mask])
            if s0 is not None
            else None
        )
    else:
        within_auroc_d = None
        static_s0_auroc = None

    return {
        "n_g01": n01,
        "n_g10": n10,
        "pr_d_gt_0_given_g01": p01,
        "pr_d_lt_0_given_g10": p10,
        "balanced_concordance_C": concordance,
        "within_question_auroc_d": within_auroc_d,
        "static_s0_g01_vs_g10_auroc": static_s0_auroc,
    }


def fit_linear_residualizer(
    baseline_s0: np.ndarray, delta_s: np.ndarray
) -> dict[str, float]:
    """Fit ordinary least-squares `d = slope * s0 + intercept` strictly on independent data."""
    x = np.asarray(baseline_s0, dtype=np.float64)
    y = np.asarray(delta_s, dtype=np.float64)
    valid = np.isfinite(x) & np.isfinite(y)
    if int(np.sum(valid)) < 3:
        raise ValueError("Need at least 3 finite pairs to fit linear residualizer")
    slope, intercept = np.polyfit(x[valid], y[valid], 1)
    return {"slope": float(slope), "intercept": float(intercept), "n_fit": int(np.sum(valid))}


def apply_linear_residualizer(
    baseline_s0: np.ndarray, delta_s: np.ndarray, params: Mapping[str, float]
) -> np.ndarray:
    """Apply frozen `(slope, intercept)` without inspecting evaluation distribution."""
    return np.asarray(delta_s, dtype=np.float64) - (
        float(params["slope"]) * np.asarray(baseline_s0, dtype=np.float64) + float(params["intercept"])
    )


def fit_static_vs_dynamic_models(
    y1: np.ndarray,
    s0: np.ndarray,
    d: np.ndarray,
    *,
    ent0: np.ndarray | None = None,
    d_ent: np.ndarray | None = None,
    seed: int = 1729,
) -> dict[str, Any]:
    """Fit frozen 1D static (`s0`) vs 2D static+dynamic (`s0, d`) target logistic models independently."""
    from sklearn.linear_model import LogisticRegression

    y = np.asarray(y1, dtype=np.int64)
    s0_a = np.asarray(s0, dtype=np.float64)
    d_a = np.asarray(d, dtype=np.float64)
    m_stat = LogisticRegression(C=1.0, max_iter=1000, random_state=seed).fit(s0_a.reshape(-1, 1), y)
    m_dyn = LogisticRegression(C=1.0, max_iter=1000, random_state=seed).fit(np.column_stack([s0_a, d_a]), y)
    out: dict[str, Any] = {
        "n_fit": int(y.size),
        "probe_static": {
            "coef": m_stat.coef_[0].tolist(),
            "intercept": float(m_stat.intercept_[0]),
        },
        "probe_static_plus_dynamic": {
            "coef": m_dyn.coef_[0].tolist(),
            "intercept": float(m_dyn.intercept_[0]),
        },
    }
    if ent0 is not None and d_ent is not None:
        e0 = np.asarray(ent0, dtype=np.float64)
        de = np.asarray(d_ent, dtype=np.float64)
        valid = np.isfinite(e0) & np.isfinite(de)
        if int(np.sum(valid)) >= 20 and np.unique(y[valid]).size == 2:
            e_stat = LogisticRegression(C=1.0, max_iter=1000, random_state=seed).fit(
                e0[valid].reshape(-1, 1), y[valid]
            )
            e_dyn = LogisticRegression(C=1.0, max_iter=1000, random_state=seed).fit(
                np.column_stack([e0[valid], de[valid]]), y[valid]
            )
            out["entropy_static"] = {
                "coef": e_stat.coef_[0].tolist(),
                "intercept": float(e_stat.intercept_[0]),
            }
            out["entropy_static_plus_dynamic"] = {
                "coef": e_dyn.coef_[0].tolist(),
                "intercept": float(e_dyn.intercept_[0]),
            }
    return out


def evaluate_static_vs_dynamic_models(
    models: Mapping[str, Any],
    y1: np.ndarray,
    s0: np.ndarray,
    d: np.ndarray,
    *,
    ent0: np.ndarray | None = None,
    d_ent: np.ndarray | None = None,
    cluster_ids: Sequence[str] | None = None,
    n_bootstrap: int = 2000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Evaluate frozen static vs static+dynamic linear predictors on independent held-out C2 data."""
    y = np.asarray(y1, dtype=np.int64)
    s0_a = np.asarray(s0, dtype=np.float64)
    d_a = np.asarray(d, dtype=np.float64)

    def _score(model_dict: Mapping[str, Any], X: np.ndarray) -> np.ndarray:
        w = np.asarray(model_dict["coef"], dtype=np.float64)
        b = float(model_dict["intercept"])
        return X @ w + b

    sc_stat = _score(models["probe_static"], s0_a.reshape(-1, 1))
    sc_dyn = _score(models["probe_static_plus_dynamic"], np.column_stack([s0_a, d_a]))

    # Setup cluster resampling
    if cluster_ids is None:
        grps = [np.array([i], dtype=np.int64) for i in range(y.size)]
    else:
        by_c: dict[str, list[int]] = {}
        for idx, c in enumerate(cluster_ids):
            by_c.setdefault(str(c), []).append(idx)
        grps = [np.asarray(v, dtype=np.int64) for _, v in sorted(by_c.items())]

    def _boot_diff(a: np.ndarray, b: np.ndarray, yy: np.ndarray) -> dict[str, Any]:
        pt_a = binary_auroc(yy, a)
        pt_b = binary_auroc(yy, b)
        pt_diff = (pt_b - pt_a) if (pt_a is not None and pt_b is not None) else None
        rng = np.random.RandomState(seed)
        diffs, va, vb = [], [], []
        for _ in range(n_bootstrap):
            if cluster_ids is None:
                bi = rng.randint(0, yy.size, size=yy.size)
            else:
                picks = rng.randint(0, len(grps), size=len(grps))
                bi = np.concatenate([grps[c] for c in picks])
            ua = binary_auroc(yy[bi], a[bi])
            ub = binary_auroc(yy[bi], b[bi])
            if ua is not None:
                va.append(ua)
            if ub is not None:
                vb.append(ub)
            if ua is not None and ub is not None:
                diffs.append(ub - ua)
        arr = np.asarray(diffs, dtype=np.float64)
        return {
            "static_auroc": pt_a,
            "static_plus_dynamic_auroc": pt_b,
            "delta_auroc": pt_diff,
            "ci95_low": float(np.percentile(arr, 2.5)) if arr.size else None,
            "ci95_high": float(np.percentile(arr, 97.5)) if arr.size else None,
            "onesided_95_low": float(np.percentile(arr, 5.0)) if arr.size else None,
            "onesided_95_high": float(np.percentile(arr, 95.0)) if arr.size else None,
            "n_valid": int(arr.size),
        }

    out: dict[str, Any] = {
        "n_eval": int(y.size),
        "probe_comparison": _boot_diff(sc_stat, sc_dyn, y),
    }
    if (
        ent0 is not None
        and d_ent is not None
        and "entropy_static" in models
        and "entropy_static_plus_dynamic" in models
    ):
        e0 = np.asarray(ent0, dtype=np.float64)
        de = np.asarray(d_ent, dtype=np.float64)
        es = _score(models["entropy_static"], e0.reshape(-1, 1))
        ed = _score(models["entropy_static_plus_dynamic"], np.column_stack([e0, de]))
        out["entropy_comparison"] = _boot_diff(es, ed, y)
    return out


def analyze_transitions(
    y0: np.ndarray,
    s0: np.ndarray,
    y1: np.ndarray,
    s1: np.ndarray,
    *,
    threshold: float,
    cluster_ids: Sequence[str] | None = None,
    n_bootstrap: int = 5000,
    seed: int = 1729,
    alt_deltas: Mapping[str, np.ndarray] | None = None,
    probe_residualizer: Mapping[str, float] | None = None,
    ent0: np.ndarray | None = None,
    ent1: np.ndarray | None = None,
    entropy_residualizer: Mapping[str, float] | None = None,
    residualizer_source: str | None = None,
) -> dict[str, Any]:
    """Run full Phase 11 transition matrix, fixed-orientation baselines, residualized comparisons, and paired CIs."""
    y0_a = np.asarray(y0, dtype=np.int64)
    s0_a = np.asarray(s0, dtype=np.float64)
    y1_a = np.asarray(y1, dtype=np.int64)
    s1_a = np.asarray(s1, dtype=np.float64)
    d = s1_a - s0_a

    # Fixed-orientation reversed source score (-s0) & optionally independently residualized d / d_ent
    neg_s0 = -s0_a
    resolved_resid_source = residualizer_source or "INDEPENDENT_FROZEN_RESIDUALIZER"
    if probe_residualizer is not None:
        d_resid = apply_linear_residualizer(s0_a, d, probe_residualizer)
        d_resid_source = resolved_resid_source
    else:
        d_resid = None
        d_resid_source = "NOT_PROVIDED"

    if ent0 is not None and ent1 is not None:
        e0_a = np.asarray(ent0, dtype=np.float64)
        e1_a = np.asarray(ent1, dtype=np.float64)
        d_ent = e1_a - e0_a
        if entropy_residualizer is not None:
            d_ent_resid = apply_linear_residualizer(e0_a, d_ent, entropy_residualizer)
            e_resid_source = resolved_resid_source
        else:
            d_ent_resid = None
            e_resid_source = "NOT_PROVIDED"
    else:
        d_ent = None
        d_ent_resid = None
        e_resid_source = "NOT_PROVIDED"

    a0 = flag_scores(s0_a, threshold)
    a1 = flag_scores(s1_a, threshold)

    masks = {
        "G00": ((y0_a == 0) & (y1_a == 0), "Stable correct (0->0)"),
        "G01": ((y0_a == 0) & (y1_a == 1), "Newly introduced error (0->1)"),
        "G10": ((y0_a == 1) & (y1_a == 0), "Recovered correctness (1->0)"),
        "G11": ((y0_a == 1) & (y1_a == 1), "Stable error (1->1)"),
    }
    group_summaries = {
        k: _summarize_group(k, desc, m, s0_a, s1_a, d, a0, a1).to_dict()
        for k, (m, desc) in masks.items()
    }

    # Explicit outcome detection rates for G01 / G10
    n01 = group_summaries["G01"]["n"]
    g01_m = masks["G01"][0]
    g01_details = {
        "n": n01,
        "fraction_detected_target": (int(np.sum(a1[g01_m] == 1)) / n01) if n01 > 0 else None,
        "fraction_newly_flagged": (int(np.sum((a0[g01_m] == 0) & (a1[g01_m] == 1))) / n01)
        if n01 > 0
        else None,
        "fraction_missed_target": (int(np.sum(a1[g01_m] == 0)) / n01) if n01 > 0 else None,
        "fraction_score_increases": group_summaries["G01"]["frac_d_gt_zero"],
    }

    n10 = group_summaries["G10"]["n"]
    g10_m = masks["G10"][0]
    g10_details = {
        "n": n10,
        "fraction_still_flagged_target": (int(np.sum(a1[g10_m] == 1)) / n10)
        if n10 > 0
        else None,
        "fraction_no_longer_flagged": (int(np.sum((a0[g10_m] == 1) & (a1[g10_m] == 0))) / n10)
        if n10 > 0
        else None,
        "fraction_score_decreases": group_summaries["G10"]["frac_d_lt_zero"],
    }

    point_conc = transition_concordance_and_auroc(y0_a, y1_a, d, s0=s0_a)

    # Cluster / question bootstrap for C, components, and within-question AUROC
    n = y0_a.size
    if cluster_ids is None:
        cluster_groups = [np.array([i], dtype=np.int64) for i in range(n)]
    else:
        by_cid: dict[str, list[int]] = {}
        for idx, cid in enumerate(cluster_ids):
            by_cid.setdefault(str(cid), []).append(idx)
        cluster_groups = [np.asarray(idxs, dtype=np.int64) for _, idxs in sorted(by_cid.items())]
    n_clusters = len(cluster_groups)

    rng = np.random.RandomState(seed)
    boot_keys = (
        "pr_d_gt_0_given_g01",
        "pr_d_lt_0_given_g10",
        "balanced_concordance_C",
        "within_question_auroc_d",
        "static_s0_g01_vs_g10_auroc",
        "reversed_s0_g01_vs_g10_auroc",
    )
    boot_vals: dict[str, list[float]] = {k: [] for k in boot_keys}
    diff_pairs = (
        "d_minus_reversed_s0",
        "d_resid_minus_constant_05",
        "d_resid_minus_reversed_s0",
        "d_ent_minus_d",
        "d_ent_resid_minus_d_resid",
        "concordance_ent_minus_d",
    )
    diff_vals: dict[str, list[float]] = {k: [] for k in diff_pairs}

    for _ in range(n_bootstrap):
        sampled = rng.randint(0, n_clusters, size=n_clusters)
        idx = np.concatenate([cluster_groups[c] for c in sampled])
        res_b = transition_concordance_and_auroc(y0_a[idx], y1_a[idx], d[idx], s0=s0_a[idx])
        res_neg = transition_concordance_and_auroc(y0_a[idx], y1_a[idx], neg_s0[idx])
        for k in ("pr_d_gt_0_given_g01", "pr_d_lt_0_given_g10", "balanced_concordance_C", "within_question_auroc_d", "static_s0_g01_vs_g10_auroc"):
            if res_b[k] is not None:
                boot_vals[k].append(float(res_b[k]))
        if res_neg["within_question_auroc_d"] is not None:
            boot_vals["reversed_s0_g01_vs_g10_auroc"].append(float(res_neg["within_question_auroc_d"]))

        auc_d_b = res_b["within_question_auroc_d"]
        auc_neg_b = res_neg["within_question_auroc_d"]
        if auc_d_b is not None and auc_neg_b is not None:
            diff_vals["d_minus_reversed_s0"].append(float(auc_d_b) - float(auc_neg_b))

        auc_dr_b = None
        if d_resid is not None:
            res_dr = transition_concordance_and_auroc(y0_a[idx], y1_a[idx], d_resid[idx])
            auc_dr_b = res_dr["within_question_auroc_d"]
            if auc_dr_b is not None:
                diff_vals["d_resid_minus_constant_05"].append(float(auc_dr_b) - 0.5)
                if auc_neg_b is not None:
                    diff_vals["d_resid_minus_reversed_s0"].append(float(auc_dr_b) - float(auc_neg_b))

        if d_ent is not None:
            res_ent = transition_concordance_and_auroc(y0_a[idx], y1_a[idx], d_ent[idx])
            auc_ent_b = res_ent["within_question_auroc_d"]
            if auc_ent_b is not None and auc_d_b is not None:
                diff_vals["d_ent_minus_d"].append(float(auc_ent_b) - float(auc_d_b))
            if res_ent["balanced_concordance_C"] is not None and res_b["balanced_concordance_C"] is not None:
                diff_vals["concordance_ent_minus_d"].append(
                    float(res_ent["balanced_concordance_C"]) - float(res_b["balanced_concordance_C"])
                )
            if d_ent_resid is not None and auc_dr_b is not None:
                res_er = transition_concordance_and_auroc(y0_a[idx], y1_a[idx], d_ent_resid[idx])
                if res_er["within_question_auroc_d"] is not None:
                    diff_vals["d_ent_resid_minus_d_resid"].append(
                        float(res_er["within_question_auroc_d"]) - float(auc_dr_b)
                    )

    neg_s0_pt = transition_concordance_and_auroc(y0_a, y1_a, neg_s0)
    point_all = {**point_conc, "reversed_s0_g01_vs_g10_auroc": neg_s0_pt["within_question_auroc_d"]}
    boot_summary = {}
    for k in boot_keys:
        arr = np.asarray(boot_vals[k], dtype=np.float64)
        boot_summary[k] = {
            "point": point_all[k],
            "ci95_low": float(np.percentile(arr, 2.5)) if arr.size else None,
            "ci95_high": float(np.percentile(arr, 97.5)) if arr.size else None,
            "n_valid_resamples": int(arr.size),
        }

    baseline_comparisons = {
        "constant_delta_baseline": {
            "balanced_concordance_C": 0.5,
            "within_question_auroc_d": 0.5,
        },
        "source_s0": {
            "within_question_auroc_d": point_conc["static_s0_g01_vs_g10_auroc"],
        },
        "reversed_source_s0": {
            "within_question_auroc_d": neg_s0_pt["within_question_auroc_d"],
            "pr_d_gt_0_given_g01": neg_s0_pt["pr_d_gt_0_given_g01"],
            "pr_d_lt_0_given_g10": neg_s0_pt["pr_d_lt_0_given_g10"],
            "balanced_concordance_C": neg_s0_pt["balanced_concordance_C"],
        },
    }
    if d_resid is not None:
        dr_pt = transition_concordance_and_auroc(y0_a, y1_a, d_resid)
        baseline_comparisons["residualized_d"] = {**dr_pt, "source": d_resid_source}
    if d_ent_resid is not None:
        er_pt = transition_concordance_and_auroc(y0_a, y1_a, d_ent_resid)
        baseline_comparisons["residualized_first_token_entropy"] = {**er_pt, "source": e_resid_source}

    if alt_deltas:
        for b_name, b_delta in alt_deltas.items():
            b_arr = np.asarray(b_delta, dtype=np.float64)
            valid = np.isfinite(b_arr)
            if int(np.sum(valid)) == 0:
                baseline_comparisons[b_name] = {"n_valid": 0}
                continue
            res_alt = transition_concordance_and_auroc(
                y0_a[valid], y1_a[valid], b_arr[valid], s0=None
            )
            res_alt["n_valid"] = int(np.sum(valid))
            baseline_comparisons[b_name] = res_alt

    # Summarize paired difference intervals cleanly
    dr_pt_val = baseline_comparisons.get("residualized_d", {}).get("within_question_auroc_d")
    ent_pt = (
        transition_concordance_and_auroc(y0_a, y1_a, d_ent)
        if d_ent is not None
        else {}
    )
    er_pt_val = baseline_comparisons.get("residualized_first_token_entropy", {}).get(
        "within_question_auroc_d"
    )
    pt_diffs = {
        "d_minus_reversed_s0": (
            float(point_conc["within_question_auroc_d"]) - float(neg_s0_pt["within_question_auroc_d"])
            if (point_conc["within_question_auroc_d"] is not None and neg_s0_pt["within_question_auroc_d"] is not None)
            else None
        ),
        "d_resid_minus_constant_05": (float(dr_pt_val) - 0.5) if dr_pt_val is not None else None,
        "d_resid_minus_reversed_s0": (
            float(dr_pt_val) - float(neg_s0_pt["within_question_auroc_d"])
            if (dr_pt_val is not None and neg_s0_pt["within_question_auroc_d"] is not None)
            else None
        ),
        "d_ent_minus_d": (
            float(ent_pt["within_question_auroc_d"]) - float(point_conc["within_question_auroc_d"])
            if (ent_pt.get("within_question_auroc_d") is not None and point_conc["within_question_auroc_d"] is not None)
            else None
        ),
        "d_ent_resid_minus_d_resid": (
            float(er_pt_val) - float(dr_pt_val)
            if (er_pt_val is not None and dr_pt_val is not None)
            else None
        ),
        "concordance_ent_minus_d": (
            float(ent_pt["balanced_concordance_C"]) - float(point_conc["balanced_concordance_C"])
            if (ent_pt.get("balanced_concordance_C") is not None and point_conc["balanced_concordance_C"] is not None)
            else None
        ),
    }
    paired_diff_intervals = {}
    for dk in diff_pairs:
        arr = np.asarray(diff_vals[dk], dtype=np.float64)
        paired_diff_intervals[dk] = {
            "point": pt_diffs[dk],
            "ci95_low": float(np.percentile(arr, 2.5)) if arr.size else None,
            "ci95_high": float(np.percentile(arr, 97.5)) if arr.size else None,
            "n_valid_resamples": int(arr.size),
        }

    return {
        "groups": group_summaries,
        "g01_operational": g01_details,
        "g10_operational": g10_details,
        "concordance_and_within_auroc": boot_summary,
        "baseline_comparisons": baseline_comparisons,
        "paired_predictor_differences": paired_diff_intervals,
    }


def analyze_linear_projection(
    z0: np.ndarray,
    z1: np.ndarray,
    w: np.ndarray,
    b: float,
    y0: np.ndarray,
    y1: np.ndarray,
    *,
    s0_recorded: np.ndarray | None = None,
    s1_recorded: np.ndarray | None = None,
) -> dict[str, Any]:
    """Decompose d = w^T(z1 - z0) into uniform offset vs question-specific score dispersion."""
    z0_a = np.asarray(z0, dtype=np.float64)
    z1_a = np.asarray(z1, dtype=np.float64)
    w_a = np.asarray(w, dtype=np.float64)
    y0_a = np.asarray(y0, dtype=np.int64)
    y1_a = np.asarray(y1, dtype=np.int64)

    s0 = z0_a @ w_a + float(b)
    s1 = z1_a @ w_a + float(b)
    dz = z1_a - z0_a
    d = dz @ w_a

    max_ident_err = float(np.max(np.abs((s1 - s0) - d)))
    max_s0_err = (
        float(np.max(np.abs(s0 - np.asarray(s0_recorded, dtype=np.float64))))
        if s0_recorded is not None
        else None
    )
    max_s1_err = (
        float(np.max(np.abs(s1 - np.asarray(s1_recorded, dtype=np.float64))))
        if s1_recorded is not None
        else None
    )

    mean_dz = np.mean(dz, axis=0)
    common_shift = float(np.dot(w_a, mean_dz))
    residual_d = d - common_shift

    w_norm = float(np.linalg.norm(w_a))
    dz_norms = np.linalg.norm(dz, axis=1)
    mean_dz_norm = float(np.linalg.norm(mean_dz))
    cosine_mean_dz_w = (
        float(np.dot(w_a, mean_dz) / (w_norm * mean_dz_norm))
        if (w_norm > 0 and mean_dz_norm > 0)
        else None
    )

    var_s0 = float(np.var(s0, ddof=1)) if s0.size > 1 else 0.0
    var_s1 = float(np.var(s1, ddof=1)) if s1.size > 1 else 0.0
    var_d = float(np.var(d, ddof=1)) if d.size > 1 else 0.0
    cov_s0_d = float(np.cov(s0, d, ddof=1)[0, 1]) if s0.size > 1 else 0.0

    groups = {
        "G00": (y0_a == 0) & (y1_a == 0),
        "G01": (y0_a == 0) & (y1_a == 1),
        "G10": (y0_a == 1) & (y1_a == 0),
        "G11": (y0_a == 1) & (y1_a == 1),
    }
    group_proj = {}
    for gname, gm in groups.items():
        gn = int(np.sum(gm))
        group_proj[gname] = {
            "n": gn,
            "mean_d": float(np.mean(d[gm])) if gn > 0 else None,
            "std_d": float(np.std(d[gm], ddof=1)) if gn > 1 else (0.0 if gn == 1 else None),
            "mean_dz_l2": float(np.mean(dz_norms[gm])) if gn > 0 else None,
        }

    return {
        "identity_max_abs_err_s1_minus_s0_eq_w_dz": max_ident_err,
        "max_s0_recorded_diff": max_s0_err,
        "max_s1_recorded_diff": max_s1_err,
        "w_l2_norm": w_norm,
        "common_mean_dz_l2": mean_dz_norm,
        "cosine_mean_dz_with_w": cosine_mean_dz_w,
        "mean_item_dz_l2": float(np.mean(dz_norms)),
        "common_logit_shift_w_mean_dz": common_shift,
        "residual_deviation_std": float(np.std(residual_d, ddof=1)) if d.size > 1 else 0.0,
        "var_s0": var_s0,
        "var_s1": var_s1,
        "var_d": var_d,
        "cov_s0_d": cov_s0_d,
        "ratio_std_d_to_abs_common_shift": (
            float(np.std(residual_d, ddof=1) / abs(common_shift))
            if (d.size > 1 and abs(common_shift) > 1e-12)
            else None
        ),
        "group_projections": group_proj,
    }
