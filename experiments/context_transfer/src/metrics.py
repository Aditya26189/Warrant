"""Core discrimination, operational metrics, H1 inference, and paired bootstrap.

Implements:
- Exact Mann-Whitney AUROC (mid-rank ties, None on single-class)
- Normalized low-FPR partial AUROC (e.g. max_fpr=0.10) & AUPRC
- Operating point evaluation under strict `score > threshold`
- Exact one-sided binomial FPR exceedance test (H1 component)
- Paired question / cluster bootstrap (n=5,000) with one-sided bounds for H1
  AUROC non-inferiority and Recall deterioration.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
from scipy.stats import binomtest, rankdata

from .calibration import flag_scores

__all__ = [
    "OperatingMetrics",
    "PairedBootstrapSummary",
    "binary_auroc",
    "binary_auprc",
    "evaluate_h1_and_recall_decline",
    "evaluate_operating_metrics",
    "exact_one_sided_binomial_fpr_test",
    "holm_bonferroni_adjust",
    "paired_bootstrap_metrics",
    "partial_auroc",
    "recall_at_matched_fpr",
    "risk_coverage_curve",
]


def binary_auroc(labels: np.ndarray, scores: np.ndarray) -> float | None:
    """Compute exact Mann-Whitney AUROC with mid-rank tie handling (`None` if single class)."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    if y.size != s.size or y.size == 0:
        return None
    if np.isnan(s).any():
        return None
    n_pos = int(np.sum(y == 1))
    n_neg = y.size - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    order = np.argsort(s, kind="mergesort")
    s_sorted = s[order]
    if not np.any(np.diff(s_sorted) == 0.0):
        pos_rank_sum = float(np.sum(np.nonzero(y[order] == 1)[0] + 1))
    else:
        ranks = rankdata(s, method="average")
        pos_rank_sum = float(np.sum(ranks[y == 1]))
    auc = (pos_rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)
    return float(auc)


def _roc_curve_points(labels: np.ndarray, scores: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute exact empirical `(fpr, tpr)` ROC vertices handling ties safely."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    n_pos = int(np.sum(y == 1))
    n_neg = int(np.sum(y == 0))
    if n_pos == 0 or n_neg == 0:
        raise ValueError("Need both positive and negative classes for ROC")
    order = np.argsort(-s, kind="mergesort")
    s_sorted = s[order]
    y_sorted = y[order]

    # Collapse tie groups so ROC advances linearly across equal scores
    distinct_idx = np.where(np.diff(s_sorted) != 0)[0]
    threshold_idxs = np.r_[distinct_idx, y_sorted.size - 1]
    tps = np.cumsum(y_sorted)[threshold_idxs]
    fps = (threshold_idxs + 1) - tps
    fpr = np.r_[0.0, fps / n_neg]
    tpr = np.r_[0.0, tps / n_pos]
    return fpr, tpr


def partial_auroc(
    labels: np.ndarray, scores: np.ndarray, *, max_fpr: float = 0.10
) -> dict[str, float | None]:
    """Compute raw and McClish-normalized partial AUROC over `FPR in [0, max_fpr]`."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    if np.isnan(s).any() or np.sum(y == 1) == 0 or np.sum(y == 0) == 0:
        return {"raw": None, "normalized": None}
    fpr, tpr = _roc_curve_points(y, s)
    # Clip ROC linearly at max_fpr
    stop_idx = int(np.searchsorted(fpr, max_fpr, side="right"))
    fpr_clip = fpr[:stop_idx]
    tpr_clip = tpr[:stop_idx]
    if fpr_clip[-1] < max_fpr and stop_idx < fpr.size:
        x0, x1 = float(fpr[stop_idx - 1]), float(fpr[stop_idx])
        y0, y1 = float(tpr[stop_idx - 1]), float(tpr[stop_idx])
        frac = (max_fpr - x0) / max(x1 - x0, 1e-12)
        y_interp = y0 + frac * (y1 - y0)
        fpr_clip = np.r_[fpr_clip, max_fpr]
        tpr_clip = np.r_[tpr_clip, y_interp]
    raw_area = float(np.trapezoid(tpr_clip, fpr_clip))
    min_area = 0.5 * (max_fpr ** 2)
    max_area = max_fpr
    norm = (raw_area - min_area) / (max_area - min_area)
    # Standardize McClish normalization to map random=0.5, perfect=1.0:
    norm_05_10 = 0.5 * (1.0 + norm)
    return {"raw": raw_area, "normalized": float(norm_05_10)}


def binary_auprc(labels: np.ndarray, scores: np.ndarray) -> float | None:
    """Compute step-precision area under PR curve (identical to sklearn average_precision_score)."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    n_pos = int(np.sum(y == 1))
    if y.size == 0 or np.isnan(s).any() or n_pos == 0 or int(np.sum(y == 0)) == 0:
        return None
    # Group ties jointly so tie ordering never biases AP
    order = np.argsort(-s, kind="mergesort")
    s_sorted = s[order]
    y_sorted = y[order]
    distinct = np.where(np.diff(s_sorted) != 0)[0]
    ends = np.r_[distinct, y_sorted.size - 1]
    cum_tp = np.cumsum(y_sorted)[ends]
    cum_tot = ends + 1
    prec = cum_tp / cum_tot
    rec = cum_tp / n_pos
    rec_prev = np.r_[0.0, rec[:-1]]
    return float(np.sum((rec - rec_prev) * prec))


def recall_at_matched_fpr(
    labels: np.ndarray, scores: np.ndarray, *, target_fpr: float = 0.05
) -> float | None:
    """Maximum achievable ROC TPR interpolating cleanly at `fpr = target_fpr`."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    if np.isnan(s).any() or np.sum(y == 1) == 0 or np.sum(y == 0) == 0:
        return None
    fpr, tpr = _roc_curve_points(y, s)
    idx = int(np.searchsorted(fpr, target_fpr, side="right")) - 1
    idx = max(idx, 0)
    if idx == fpr.size - 1 or fpr[idx] == target_fpr:
        return float(tpr[idx])
    x0, x1 = float(fpr[idx]), float(fpr[idx + 1])
    y0, y1 = float(tpr[idx]), float(tpr[idx + 1])
    if x1 <= x0:
        return float(y1)
    return float(y0 + ((target_fpr - x0) / (x1 - x0)) * (y1 - y0))


def risk_coverage_curve(
    labels: np.ndarray, scores: np.ndarray, *, grid_points: int = 21
) -> list[dict[str, float]]:
    """Risk (error among accepted answers) vs coverage (1 - review_rate) when abstaining top error scores."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    n = y.size
    order = np.argsort(s, kind="mergesort")  # ascending error score: safest accepted first
    y_sorted = y[order]
    out: list[dict[str, float]] = []
    for cov in np.linspace(0.05, 1.0, grid_points):
        k = max(1, min(n, int(round(cov * n))))
        risk = float(np.mean(y_sorted[:k]))
        out.append({"coverage": k / n, "residual_error_risk": risk})
    return out


@dataclass(frozen=True)
class OperatingMetrics:
    n: int
    n_pos: int
    n_neg: int
    tp: int
    fp: int
    tn: int
    fn: int
    n_flagged: int
    n_unflagged: int
    accuracy: float | None
    error_prevalence: float | None
    auroc: float | None
    pauc_raw: float | None
    pauc_normalized: float | None
    auprc: float | None
    fpr: float | None
    recall: float | None
    precision: float | None
    review_rate: float | None
    residual_error_unflagged: float | None
    recall_at_fpr_05: float | None
    threshold: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_operating_metrics(
    labels: np.ndarray,
    scores: np.ndarray,
    *,
    threshold: float,
    low_fpr_max: float = 0.10,
) -> OperatingMetrics:
    """Compute complete threshold-free and strict `score > threshold` operating metrics."""
    y = np.asarray(labels, dtype=np.int64)
    s = np.asarray(scores, dtype=np.float64)
    if y.size != s.size or y.size == 0:
        raise ValueError("Empty or mismatched labels and scores")
    flags = flag_scores(s, threshold)
    n = int(y.size)
    n_pos = int(np.sum(y == 1))
    n_neg = int(np.sum(y == 0))
    tp = int(np.sum((flags == 1) & (y == 1)))
    fp = int(np.sum((flags == 1) & (y == 0)))
    tn = int(np.sum((flags == 0) & (y == 0)))
    fn = int(np.sum((flags == 0) & (y == 1)))
    n_flagged = tp + fp
    n_unflagged = tn + fn
    pauc = partial_auroc(y, s, max_fpr=low_fpr_max)

    return OperatingMetrics(
        n=n,
        n_pos=n_pos,
        n_neg=n_neg,
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        n_flagged=n_flagged,
        n_unflagged=n_unflagged,
        accuracy=(n_neg / n) if n else None,
        error_prevalence=(n_pos / n) if n else None,
        auroc=binary_auroc(y, s),
        pauc_raw=pauc["raw"],
        pauc_normalized=pauc["normalized"],
        auprc=binary_auprc(y, s),
        fpr=(fp / n_neg) if n_neg else None,
        recall=(tp / n_pos) if n_pos else None,
        precision=(tp / n_flagged) if n_flagged else None,
        review_rate=(n_flagged / n) if n else None,
        residual_error_unflagged=(fn / n_unflagged) if n_unflagged else None,
        recall_at_fpr_05=recall_at_matched_fpr(y, s, target_fpr=0.05),
        threshold=float(threshold),
    )


def exact_one_sided_binomial_fpr_test(
    k_fp: int,
    n_neg: int,
    *,
    budget_B: float = 0.05,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Exact one-sided H0: FPR <= B vs H1: FPR > B test via binomial survival."""
    if n_neg <= 0:
        return {
            "n_neg": 0,
            "k_fp": k_fp,
            "observed_fpr": None,
            "p_value": None,
            "reject_null_breach": False,
            "reason": "no negative observations",
        }
    res = binomtest(k_fp, n_neg, p=budget_B, alternative="greater")
    p_val = float(res.pvalue)
    return {
        "n_neg": int(n_neg),
        "k_fp": int(k_fp),
        "observed_fpr": float(k_fp / n_neg),
        "budget_B": float(budget_B),
        "alpha": float(alpha),
        "p_value": p_val,
        "reject_null_breach": bool(p_val <= alpha),
    }


@dataclass(frozen=True)
class PairedBootstrapSummary:
    n_items: int
    n_clusters: int
    n_bootstrap: int
    intervals: dict[str, dict[str, Any]]
    p_values: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def holm_bonferroni_adjust(
    p_values: Mapping[str, float | None], *, alpha_fw: float = 0.05
) -> dict[str, dict[str, Any]]:
    """Apply step-down Holm-Bonferroni FWER correction across a confirmatory family."""
    items = [
        (str(k), 1.0 if v is None else float(min(1.0, max(0.0, v))))
        for k, v in p_values.items()
    ]
    items.sort(key=lambda kv: kv[1])
    k_total = len(items)
    running_max = 0.0
    step_rejected = True
    out: dict[str, dict[str, Any]] = {}
    for rank_idx, (key, p_raw) in enumerate(items):
        mult = k_total - rank_idx
        adj = min(1.0, p_raw * mult)
        running_max = max(running_max, adj)
        step_thr = alpha_fw / mult
        step_rejected = bool(step_rejected and (p_raw <= step_thr))
        out[key] = {
            "raw_p_value": None if p_values[key] is None else p_raw,
            "rank": rank_idx + 1,
            "multiplier": mult,
            "stepdown_threshold": float(step_thr),
            "holm_adjusted_p_value": running_max,
            "rejected_holm": bool(running_max <= alpha_fw),
        }
    return out


def _boot_p_greater(vals: list[float], cutoff: float) -> float | None:
    """One-sided bootstrap p-value for H0: theta <= cutoff vs HA: theta > cutoff."""
    if not vals:
        return None
    arr = np.asarray(vals, dtype=np.float64)
    return float((1 + int(np.sum(arr <= cutoff))) / (arr.size + 1))


def _boot_p_less(vals: list[float], cutoff: float) -> float | None:
    """One-sided bootstrap p-value for H0: theta >= cutoff vs HA: theta < cutoff."""
    if not vals:
        return None
    arr = np.asarray(vals, dtype=np.float64)
    return float((1 + int(np.sum(arr >= cutoff))) / (arr.size + 1))


def _summarize_boot_array(point: float | None, vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {
            "point": point,
            "ci95_low": None,
            "ci95_high": None,
            "onesided_95_low": None,
            "onesided_95_high": None,
            "se": None,
            "n_valid": 0,
        }
    arr = np.asarray(vals, dtype=np.float64)
    return {
        "point": point,
        "ci95_low": float(np.percentile(arr, 2.5)),
        "ci95_high": float(np.percentile(arr, 97.5)),
        "onesided_95_low": float(np.percentile(arr, 5.0)),
        "onesided_95_high": float(np.percentile(arr, 95.0)),
        "se": float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0,
        "n_valid": int(arr.size),
    }


def paired_bootstrap_metrics(
    y0: np.ndarray,
    s0: np.ndarray,
    y1: np.ndarray,
    s1: np.ndarray,
    *,
    threshold: float,
    cluster_ids: Sequence[str] | None = None,
    n_bootstrap: int = 5000,
    seed: int = 1729,
    min_source_auroc_lower: float = 0.70,
    auroc_noninf_margin: float = -0.05,
    matched_fpr_recall_decline_margin: float = -0.05,
    incremental_auroc_equiv_margin: float = 0.025,
) -> PairedBootstrapSummary:
    """Cluster/question paired bootstrap across C0 and C2 operating metrics."""
    y0_a = np.asarray(y0, dtype=np.int64)
    s0_a = np.asarray(s0, dtype=np.float64)
    y1_a = np.asarray(y1, dtype=np.int64)
    s1_a = np.asarray(s1, dtype=np.float64)
    n = y0_a.size
    if not (s0_a.size == y1_a.size == s1_a.size == n):
        raise ValueError("Mismatched paired bootstrap inputs")

    if cluster_ids is None:
        cluster_groups = [np.array([i], dtype=np.int64) for i in range(n)]
    else:
        by_cid: dict[str, list[int]] = {}
        for idx, cid in enumerate(cluster_ids):
            by_cid.setdefault(str(cid), []).append(idx)
        cluster_groups = [np.asarray(idxs, dtype=np.int64) for _, idxs in sorted(by_cid.items())]

    n_clusters = len(cluster_groups)
    m0 = evaluate_operating_metrics(y0_a, s0_a, threshold=threshold)
    m1 = evaluate_operating_metrics(y1_a, s1_a, threshold=threshold)

    point_map: dict[str, float | None] = {
        "auroc_c0": m0.auroc,
        "auroc_c2": m1.auroc,
        "delta_auroc": (m1.auroc - m0.auroc) if (m0.auroc is not None and m1.auroc is not None) else None,
        "auroc_c2_frozen_s0": binary_auroc(y1_a, s0_a),
        "delta_auroc_incremental_over_frozen_s0": None,
        "recall_at_fpr_05_c0": m0.recall_at_fpr_05,
        "recall_at_fpr_05_c2": m1.recall_at_fpr_05,
        "delta_recall_at_fpr_05": (
            (m1.recall_at_fpr_05 - m0.recall_at_fpr_05)
            if (m0.recall_at_fpr_05 is not None and m1.recall_at_fpr_05 is not None)
            else None
        ),
        "fpr_c0": m0.fpr,
        "fpr_c2": m1.fpr,
        "delta_fpr": (m1.fpr - m0.fpr) if (m0.fpr is not None and m1.fpr is not None) else None,
        "recall_c0": m0.recall,
        "recall_c2": m1.recall,
        "delta_recall": (m1.recall - m0.recall) if (m0.recall is not None and m1.recall is not None) else None,
        "precision_c0": m0.precision,
        "precision_c2": m1.precision,
        "review_rate_c0": m0.review_rate,
        "review_rate_c2": m1.review_rate,
        "residual_error_c0": m0.residual_error_unflagged,
        "residual_error_c2": m1.residual_error_unflagged,
    }
    if m1.auroc is not None and point_map["auroc_c2_frozen_s0"] is not None:
        point_map["delta_auroc_incremental_over_frozen_s0"] = (
            m1.auroc - float(point_map["auroc_c2_frozen_s0"])
        )
    draws: dict[str, list[float]] = {k: [] for k in point_map}

    rng = np.random.RandomState(seed)
    f0_all = flag_scores(s0_a, threshold)
    f1_all = flag_scores(s1_a, threshold)

    for _ in range(n_bootstrap):
        sampled_c = rng.randint(0, n_clusters, size=n_clusters)
        idx = np.concatenate([cluster_groups[c] for c in sampled_c])
        yy0, ss0, ff0 = y0_a[idx], s0_a[idx], f0_all[idx]
        yy1, ss1, ff1 = y1_a[idx], s1_a[idx], f1_all[idx]

        auc0 = binary_auroc(yy0, ss0)
        auc1 = binary_auroc(yy1, ss1)
        auc_frz = binary_auroc(yy1, ss0)
        if auc0 is not None:
            draws["auroc_c0"].append(auc0)
        if auc1 is not None:
            draws["auroc_c2"].append(auc1)
        if auc0 is not None and auc1 is not None:
            draws["delta_auroc"].append(auc1 - auc0)
        if auc_frz is not None:
            draws["auroc_c2_frozen_s0"].append(auc_frz)
        if auc1 is not None and auc_frz is not None:
            draws["delta_auroc_incremental_over_frozen_s0"].append(auc1 - auc_frz)

        rr0 = recall_at_matched_fpr(yy0, ss0, target_fpr=0.05)
        rr1 = recall_at_matched_fpr(yy1, ss1, target_fpr=0.05)
        if rr0 is not None:
            draws["recall_at_fpr_05_c0"].append(rr0)
        if rr1 is not None:
            draws["recall_at_fpr_05_c2"].append(rr1)
        if rr0 is not None and rr1 is not None:
            draws["delta_recall_at_fpr_05"].append(rr1 - rr0)

        neg0 = int(np.sum(yy0 == 0))
        neg1 = int(np.sum(yy1 == 0))
        pos0 = int(np.sum(yy0 == 1))
        pos1 = int(np.sum(yy1 == 1))

        fpr0 = float(np.sum((ff0 == 1) & (yy0 == 0)) / neg0) if neg0 > 0 else None
        fpr1 = float(np.sum((ff1 == 1) & (yy1 == 0)) / neg1) if neg1 > 0 else None
        if fpr0 is not None:
            draws["fpr_c0"].append(fpr0)
        if fpr1 is not None:
            draws["fpr_c2"].append(fpr1)
        if fpr0 is not None and fpr1 is not None:
            draws["delta_fpr"].append(fpr1 - fpr0)

        rec0 = float(np.sum((ff0 == 1) & (yy0 == 1)) / pos0) if pos0 > 0 else None
        rec1 = float(np.sum((ff1 == 1) & (yy1 == 1)) / pos1) if pos1 > 0 else None
        if rec0 is not None:
            draws["recall_c0"].append(rec0)
        if rec1 is not None:
            draws["recall_c2"].append(rec1)
        if rec0 is not None and rec1 is not None:
            draws["delta_recall"].append(rec1 - rec0)

        nf0 = int(np.sum(ff0 == 1))
        nf1 = int(np.sum(ff1 == 1))
        if nf0 > 0:
            draws["precision_c0"].append(float(np.sum((ff0 == 1) & (yy0 == 1)) / nf0))
        if nf1 > 0:
            draws["precision_c2"].append(float(np.sum((ff1 == 1) & (yy1 == 1)) / nf1))

        draws["review_rate_c0"].append(float(nf0 / idx.size))
        draws["review_rate_c2"].append(float(nf1 / idx.size))

        uf0 = int(np.sum(ff0 == 0))
        uf1 = int(np.sum(ff1 == 0))
        if uf0 > 0:
            draws["residual_error_c0"].append(float(np.sum((ff0 == 0) & (yy0 == 1)) / uf0))
        if uf1 > 0:
            draws["residual_error_c2"].append(float(np.sum((ff1 == 0) & (yy1 == 1)) / uf1))

    summary = {
        k: _summarize_boot_array(point_map[k], draws[k]) for k in point_map
    }
    p_excl = _boot_p_less(draws["delta_auroc_incremental_over_frozen_s0"], incremental_auroc_equiv_margin)
    p_low = _boot_p_greater(draws["delta_auroc_incremental_over_frozen_s0"], -incremental_auroc_equiv_margin)
    p_tost = (
        max(p_excl, p_low) if (p_excl is not None and p_low is not None) else None
    )
    p_vals = {
        "p_source_disc_gt_min": _boot_p_greater(draws["auroc_c0"], min_source_auroc_lower),
        "p_delta_auroc_noninf": _boot_p_greater(draws["delta_auroc"], auroc_noninf_margin),
        "p_matched_fpr_recall_decline": _boot_p_less(
            draws["delta_recall_at_fpr_05"], matched_fpr_recall_decline_margin
        ),
        "p_c3_exclusion_lt_margin": p_excl,
        "p_c3_superiority_gt_0": _boot_p_greater(draws["delta_auroc_incremental_over_frozen_s0"], 0.0),
        "p_c3_lower_gt_neg_margin": p_low,
        "p_c3_tost_equivalence": p_tost,
    }
    return PairedBootstrapSummary(
        n_items=n,
        n_clusters=n_clusters,
        n_bootstrap=n_bootstrap,
        intervals=summary,
        p_values=p_vals,
    )


def evaluate_h1_and_recall_decline(
    y0: np.ndarray,
    s0: np.ndarray,
    y1: np.ndarray,
    s1: np.ndarray,
    *,
    threshold: float,
    boot: PairedBootstrapSummary,
    budget_B: float = 0.05,
    alpha: float = 0.05,
    auroc_noninf_margin: float = -0.05,
    recall_decline_margin: float = -0.10,
    matched_fpr_recall_decline_margin: float = -0.05,
    incremental_auroc_equiv_margin: float = 0.025,
    min_source_auroc_lower: float = 0.70,
    source_calibration_summary: Mapping[str, Any] | None = None,
    is_clustered_dependent: bool = False,
) -> Mapping[str, Any]:
    """Evaluate C1 IUT, C2 matched-FPR decline, C3 exclusion/superiority/TOST, & Holm FWER."""
    m0 = evaluate_operating_metrics(y0, s0, threshold=threshold)
    m1 = evaluate_operating_metrics(y1, s1, threshold=threshold)

    # 1. Explicit prerequisite validity gates (distinct from inferential IUT p-values)
    if source_calibration_summary is not None:
        cal_status = str(source_calibration_summary.get("status", "UNKNOWN"))
        cal_n0 = int(source_calibration_summary.get("n0", 0))
        min_req = int(source_calibration_summary.get("min_n0_required", 59))
        is_const = bool(source_calibration_summary.get("is_constant_scores", False))
        cal_valid = bool(cal_status == "CALIBRATED" and cal_n0 >= min_req and not is_const)
        cal_gate = {
            "provided": True,
            "status": cal_status,
            "n0": cal_n0,
            "min_n0_required": min_req,
            "is_constant_scores": is_const,
            "valid": cal_valid,
            "iid_np_guarantee_applicable": not is_clustered_dependent,
        }
    else:
        cal_valid = True
        cal_gate = {
            "provided": False,
            "status": "NOT_PROVIDED_ASSUMED_PREVALIDATED_IN_CALLER",
            "valid": True,
            "iid_np_guarantee_applicable": not is_clustered_dependent,
        }

    source_fpr_test = exact_one_sided_binomial_fpr_test(
        m0.fp, m0.n_neg, budget_B=budget_B, alpha=alpha
    )
    source_not_broken = not bool(source_fpr_test["reject_null_breach"])

    # 2. C1 Inferential Intersection-Union Test (max component p-value)
    auc0_lo = boot.intervals["auroc_c0"]["ci95_low"]
    p_src_disc = boot.p_values.get("p_source_disc_gt_min")
    if p_src_disc is None:
        p_src_disc = 0.0 if (auc0_lo is not None and auc0_lo > min_source_auroc_lower) else 1.0
    source_disc_ok = bool(p_src_disc <= (alpha / 2.0) or (auc0_lo is not None and auc0_lo > min_source_auroc_lower))

    dauc_lo1 = boot.intervals["delta_auroc"]["onesided_95_low"]
    p_ni = boot.p_values.get("p_delta_auroc_noninf")
    if p_ni is None:
        p_ni = 0.0 if (dauc_lo1 is not None and dauc_lo1 > auroc_noninf_margin) else 1.0
    auroc_noninf_ok = bool(dauc_lo1 is not None and dauc_lo1 > auroc_noninf_margin)

    target_fpr_test = exact_one_sided_binomial_fpr_test(
        m1.fp, m1.n_neg, budget_B=budget_B, alpha=alpha
    )
    p_tgt_breach = float(target_fpr_test["p_value"]) if target_fpr_test["p_value"] is not None else 1.0

    p_c1_iut = float(max(float(p_src_disc), float(p_ni), p_tgt_breach))
    validity_gates_ok = bool(cal_valid and source_not_broken)
    h1_pass = bool(validity_gates_ok and (p_c1_iut <= alpha))

    # 3. C2 Matched-5%-FPR Recall Deterioration (left-tailed: HA delta < -0.05)
    r05_iv = boot.intervals["delta_recall_at_fpr_05"]
    r05_hi1 = r05_iv["onesided_95_high"]
    p_c2 = boot.p_values.get("p_matched_fpr_recall_decline")
    if p_c2 is None and r05_hi1 is not None:
        p_c2 = 0.025 if r05_hi1 < matched_fpr_recall_decline_margin else 0.50
    r05_decline_sig = bool(
        (p_c2 is not None and p_c2 <= alpha) or (r05_hi1 is not None and r05_hi1 < matched_fpr_recall_decline_margin)
    )
    r05_decline_below_zero = bool(r05_hi1 is not None and r05_hi1 < 0.0)

    # 4. C3 Incremental Context AUROC Over Frozen Static s0 (Corrected v0.3.1!)
    # Primary C3 claim: one-sided exclusion H0: D >= +margin vs HA: D < +margin (NOT gated on D > 0!)
    inc_iv = boot.intervals["delta_auroc_incremental_over_frozen_s0"]
    inc_hi1 = inc_iv["onesided_95_high"]
    inc_lo1 = inc_iv["onesided_95_low"]
    p_c3_excl = boot.p_values.get("p_c3_exclusion_lt_margin")
    if p_c3_excl is None and inc_hi1 is not None:
        p_c3_excl = 0.025 if inc_hi1 < incremental_auroc_equiv_margin else 0.50
    p_c3_sup = boot.p_values.get("p_c3_superiority_gt_0")
    if p_c3_sup is None and inc_lo1 is not None:
        p_c3_sup = 0.025 if inc_lo1 > 0.0 else 0.50
    p_c3_low = boot.p_values.get("p_c3_lower_gt_neg_margin")
    p_c3_tost = boot.p_values.get("p_c3_tost_equivalence")

    c3_excl_unadj = bool(
        (p_c3_excl is not None and p_c3_excl <= alpha)
        or (inc_hi1 is not None and inc_hi1 < incremental_auroc_equiv_margin)
    )
    c3_sup_unadj = bool(
        (p_c3_sup is not None and p_c3_sup <= alpha) or (inc_lo1 is not None and inc_lo1 > 0.0)
    )
    c3_tost_unadj = bool(p_c3_tost is not None and p_c3_tost <= alpha)

    # 5. Holm-Bonferroni Step-Down Family Control across {C1, C2, C3}
    holm_raw = {
        "C1_operational_iut": p_c1_iut,
        "C2_matched_fpr_recall_decline": p_c2,
        "C3_incremental_auroc_exclusion": p_c3_excl,
    }
    holm_res = holm_bonferroni_adjust(holm_raw, alpha_fw=alpha)
    # C1 additionally enforces prerequisite validity gates (calibration + unbroken source)
    holm_res["C1_operational_iut"]["validity_gates_passed"] = validity_gates_ok
    holm_res["C1_operational_iut"]["final_confirmatory_reject"] = bool(
        validity_gates_ok and holm_res["C1_operational_iut"]["rejected_holm"]
    )
    holm_res["C2_matched_fpr_recall_decline"]["validity_gates_passed"] = True
    holm_res["C2_matched_fpr_recall_decline"]["final_confirmatory_reject"] = bool(
        holm_res["C2_matched_fpr_recall_decline"]["rejected_holm"]
    )
    holm_res["C3_incremental_auroc_exclusion"]["validity_gates_passed"] = True
    holm_res["C3_incremental_auroc_exclusion"]["final_confirmatory_reject"] = bool(
        holm_res["C3_incremental_auroc_exclusion"]["rejected_holm"]
    )

    # Secondary fixed-threshold recall decline diagnostic
    drec_hi1 = boot.intervals["delta_recall"]["onesided_95_high"]
    recall_decline_sig = bool(drec_hi1 is not None and drec_hi1 < recall_decline_margin)

    return {
        "h1_intersection_union_pass": h1_pass,
        "p_value_c1_iut": p_c1_iut,
        "validity_gates": {
            "source_calibration_validity": cal_gate,
            "source_policy_unbroken_diagnostic": {
                **source_fpr_test,
                "unbroken": source_not_broken,
                "note": "Failure to reject source FPR > B is a diagnostic prerequisite, NOT proof of FPR control.",
            },
            "exact_binomial_valid_assumption": not is_clustered_dependent,
            "all_c1_validity_gates_passed": validity_gates_ok,
        },
        "components": {
            "source_discrimination_useful": source_disc_ok,
            "source_auroc_ci95_low_unadjusted": auc0_lo,
            "p_source_disc_gt_min": p_src_disc,
            "source_fpr_test": source_fpr_test,
            "source_policy_unbroken_check": source_not_broken,
            "auroc_noninferiority_pass": auroc_noninf_ok,
            "delta_auroc_onesided_95_low_unadjusted": dauc_lo1,
            "p_auroc_noninferiority": p_ni,
            "auroc_noninferiority_margin": auroc_noninf_margin,
            "target_fpr_breach_test": target_fpr_test,
            "p_value_c1_iut": p_c1_iut,
        },
        "matched_fpr_05_recall_decline": {
            "recall_at_fpr05_c0": m0.recall_at_fpr_05,
            "recall_at_fpr05_c2": m1.recall_at_fpr_05,
            "delta_recall_at_fpr05_point": r05_iv["point"],
            "ci95_low_unadjusted": r05_iv["ci95_low"],
            "ci95_high_unadjusted": r05_iv["ci95_high"],
            "onesided_95_high_unadjusted": r05_hi1,
            "p_value_one_sided": p_c2,
            "decline_margin": matched_fpr_recall_decline_margin,
            "meaningful_matched_fpr_recall_decline_supported_unadjusted": r05_decline_sig,
            "meaningful_matched_fpr_recall_decline_supported_holm": holm_res[
                "C2_matched_fpr_recall_decline"
            ]["final_confirmatory_reject"],
            "nonzero_matched_fpr_recall_decline_supported": r05_decline_below_zero,
        },
        "incremental_context_auroc_over_static_s0": {
            "auroc_c2_s1": m1.auroc,
            "auroc_c2_frozen_s0": boot.intervals["auroc_c2_frozen_s0"]["point"],
            "point_estimate_D": inc_iv["point"],
            "ci95_low_unadjusted": inc_iv["ci95_low"],
            "ci95_high_unadjusted": inc_iv["ci95_high"],
            "c3_exclusion_of_meaningful_gain": {
                "null_hypothesis": f"D >= +{incremental_auroc_equiv_margin}",
                "alternative_hypothesis": f"D < +{incremental_auroc_equiv_margin}",
                "margin": incremental_auroc_equiv_margin,
                "onesided_95_upper_bound_unadjusted": inc_hi1,
                "p_value_one_sided": p_c3_excl,
                "requires_positive_D": False,
                "rejected_unadjusted": c3_excl_unadj,
                "rejected_holm": holm_res["C3_incremental_auroc_exclusion"]["final_confirmatory_reject"],
            },
            "ordinary_superiority_s1_vs_s0": {
                "null_hypothesis": "D <= 0.0",
                "alternative_hypothesis": "D > 0.0",
                "onesided_95_lower_bound_unadjusted": inc_lo1,
                "p_value_one_sided": p_c3_sup,
                "superiority_supported_unadjusted": c3_sup_unadj,
            },
            "formal_twosided_equivalence_tost": {
                "null_hypothesis": f"|D| >= {incremental_auroc_equiv_margin}",
                "ci90_twosided_unadjusted": [inc_lo1, inc_hi1],
                "p_value_lower": p_c3_low,
                "p_value_upper": p_c3_excl,
                "p_value_tost": p_c3_tost,
                "tost_equivalence_supported_unadjusted": c3_tost_unadj,
            },
            "inference_note": (
                "C3 tests one-sided exclusion H0: D >= +0.025 (HA: D < +0.025). "
                "Do not claim full two-sided equivalence from a one-sided upper bound alone, and "
                "do not claim context contains no information solely because this probe has small incremental AUROC."
            ),
        },
        "holm_bonferroni_confirmatory": {
            "family_alpha_fw": alpha,
            "hypotheses": holm_res,
        },
        "secondary_recall_deterioration": {
            "recall_c0": m0.recall,
            "recall_c2": m1.recall,
            "delta_recall_point": boot.intervals["delta_recall"]["point"],
            "delta_recall_onesided_95_high_unadjusted": drec_hi1,
            "recall_deterioration_margin": recall_decline_margin,
            "meaningful_recall_decline_supported": recall_decline_sig,
        },
    }
