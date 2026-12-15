"""Target recalibration, supervision-cost analysis, and exploratory heuristics.

Compares on identical independent C2 test observations with fresh C2 labels:
A. Frozen source probe + frozen source NP threshold.
B. Frozen source probe + independently NP-recalibrated target threshold (using fresh C2
   negative calibration labels only; never test labels).
And optional exploratory references clearly flagged as non-confirmatory:
- Supervision-cost subsample sweep (measuring refusal frequency vs recall/FPR across n_cal).
- Unlabeled mean-score centering heuristic (explicitly without formal FPR guarantee).
- Target-fitted probe upper bound (trained cleanly on target train/dev/cal splits if present).
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np

from .calibration import calibrate_np_threshold
from .metrics import evaluate_operating_metrics, paired_bootstrap_metrics

__all__ = [
    "evaluate_target_recalibration",
    "evaluate_unlabeled_centering_heuristic",
    "supervision_cost_sweep",
]


def evaluate_target_recalibration(
    *,
    y_cal_c2: np.ndarray,
    s_cal_c2: np.ndarray,
    y_test_c2: np.ndarray,
    s_test_c2: np.ndarray,
    source_threshold: float,
    budget_B: float = 0.05,
    delta: float = 0.05,
    cluster_ids_test: Sequence[str] | None = None,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Compare frozen source threshold vs independently recalibrated NP C2 threshold."""
    yc_cal = np.asarray(y_cal_c2, dtype=np.int64)
    sc_cal = np.asarray(s_cal_c2, dtype=np.float64)
    yc_test = np.asarray(y_test_c2, dtype=np.int64)
    sc_test = np.asarray(s_test_c2, dtype=np.float64)

    cal_neg_scores = sc_cal[yc_cal == 0]
    receipt = calibrate_np_threshold(
        cal_neg_scores, budget_B=budget_B, delta=delta
    )
    frozen_metrics = evaluate_operating_metrics(
        yc_test, sc_test, threshold=source_threshold
    )
    if receipt.status != "CALIBRATED" or receipt.threshold is None:
        return {
            "status": "REFUSED",
            "calibration_receipt": receipt.to_dict(),
            "frozen_policy": frozen_metrics.to_dict(),
            "recalibrated_policy": None,
            "paired_comparison": None,
        }

    target_thr = float(receipt.threshold)
    recal_metrics = evaluate_operating_metrics(
        yc_test, sc_test, threshold=target_thr
    )
    # Paired bootstrap on identical C2 test items between frozen thr and target thr:
    # Shift scores by threshold difference so evaluate_operating_metrics(thr=0) compares flags!
    comp_boot = paired_bootstrap_metrics(
        yc_test,
        sc_test - source_threshold,
        yc_test,
        sc_test - target_thr,
        threshold=0.0,
        cluster_ids=cluster_ids_test,
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    return {
        "status": "CALIBRATED",
        "calibration_receipt": receipt.to_dict(),
        "frozen_policy": frozen_metrics.to_dict(),
        "recalibrated_policy": recal_metrics.to_dict(),
        "paired_policy_delta": {
            "delta_fpr": comp_boot.intervals["delta_fpr"],
            "delta_recall": comp_boot.intervals["delta_recall"],
            "review_rate_frozen": comp_boot.intervals["review_rate_c0"],
            "review_rate_recalibrated": comp_boot.intervals["review_rate_c2"],
        },
        "note": (
            "Recalibrating an unchanged scorer cannot alter AUROC; it strictly trades "
            "FPR control against error recall along the identical target ROC curve."
        ),
    }


def supervision_cost_sweep(
    *,
    y_cal_c2: np.ndarray,
    s_cal_c2: np.ndarray,
    y_test_c2: np.ndarray,
    s_test_c2: np.ndarray,
    subsample_sizes: Sequence[int] = (60, 100, 150, 200, 300, 450, 600),
    n_repeats: int = 50,
    budget_B: float = 0.05,
    delta: float = 0.05,
    seed: int = 1729,
) -> dict[str, Any]:
    """Measure refusal rate, test FPR, and test recall as a function of target cal labels m."""
    yc_cal = np.asarray(y_cal_c2, dtype=np.int64)
    sc_cal = np.asarray(s_cal_c2, dtype=np.float64)
    yc_test = np.asarray(y_test_c2, dtype=np.int64)
    sc_test = np.asarray(s_test_c2, dtype=np.float64)
    n_cal_avail = yc_cal.size
    rng = np.random.RandomState(seed)

    rows: list[dict[str, Any]] = []
    for m in subsample_sizes:
        if m > n_cal_avail:
            continue
        repeats = 1 if m == n_cal_avail else n_repeats
        n_refused = 0
        n_neg_counts: list[int] = []
        test_fprs: list[float] = []
        test_recalls: list[float] = []
        for _ in range(repeats):
            idx = (
                np.arange(n_cal_avail)
                if m == n_cal_avail
                else rng.choice(n_cal_avail, size=m, replace=False)
            )
            neg_sub = sc_cal[idx][yc_cal[idx] == 0]
            n_neg_counts.append(int(neg_sub.size))
            rec = calibrate_np_threshold(neg_sub, budget_B=budget_B, delta=delta)
            if rec.status != "CALIBRATED" or rec.threshold is None:
                n_refused += 1
                continue
            op = evaluate_operating_metrics(yc_test, sc_test, threshold=rec.threshold)
            if op.fpr is not None:
                test_fprs.append(op.fpr)
            if op.recall is not None:
                test_recalls.append(op.recall)
        rows.append(
            {
                "n_cal_total_questions": int(m),
                "n_repeats": repeats,
                "mean_n0_negatives": float(np.mean(n_neg_counts)),
                "refusal_rate": float(n_refused / repeats),
                "n_calibrated": repeats - n_refused,
                "test_fpr_mean": float(np.mean(test_fprs)) if test_fprs else None,
                "test_fpr_exceed_B_rate": (
                    float(np.mean(np.asarray(test_fprs) > budget_B))
                    if test_fprs
                    else None
                ),
                "test_recall_mean": float(np.mean(test_recalls)) if test_recalls else None,
                "test_recall_median": (
                    float(np.median(test_recalls)) if test_recalls else None
                ),
            }
        )
    return {
        "kind": "PREDECLARED_SUPERVISION_COST_SWEEP",
        "budget_B": budget_B,
        "delta": delta,
        "rows": rows,
    }


def evaluate_unlabeled_centering_heuristic(
    *,
    s_cal_c0: np.ndarray,
    s_cal_c2: np.ndarray,
    y_test_c2: np.ndarray,
    s_test_c2: np.ndarray,
    source_threshold: float,
) -> dict[str, Any]:
    """Exploratory unlabeled mean-centering baseline (NO finite-sample FPR guarantee)."""
    shift = float(np.mean(s_cal_c2) - np.mean(s_cal_c0))
    centered_test = np.asarray(s_test_c2, dtype=np.float64) - shift
    op = evaluate_operating_metrics(y_test_c2, centered_test, threshold=source_threshold)
    return {
        "kind": "EXPLORATORY_HEURISTIC_UNLABELED_CENTERING",
        "has_np_guarantee": False,
        "estimated_logit_shift": shift,
        "effective_threshold_in_c2_space": float(source_threshold + shift),
        "test_metrics": op.to_dict(),
    }
