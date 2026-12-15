"""Exact four-way empirical accounting decompositions for paired FPR and Recall shift.

Follows Warrant_Protocol_v0.2_Amendment.md Section 3 exactly:
For paired conditions c in {0 (source), 1 (target)}, define outcome groups G_ab where
y0 = a and y1 = b (y=1 means rubric error, y=0 means correct answer), with size n_ab
and flagged count r_ab,c.

When conditioning denominators exist, q_ab,c = r_ab,c / n_ab. Whenever a transition
subgroup G_ab is empty (n_ab == 0), q_ab,c is recorded as None (undefined) and the
decomposition uses the exact zero count contribution rather than fabricating a rate.
Both target-reference (primary v0.2) and source-reference decompositions are reported
to quantify reference dependence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

__all__ = [
    "DecompositionReport",
    "RateDecomposition",
    "compute_fpr_recall_decomposition",
]


@dataclass(frozen=True)
class RateDecomposition:
    metric_name: str  # "FPR" | "Recall"
    rate0: float | None
    rate1: float | None
    delta: float | None
    denom0: int
    denom1: int
    stable_group: str  # "G00" | "G11"
    stable_n: int
    stable_q0: float | None
    stable_q1: float | None
    w0: float | None
    w1: float | None
    entering_group: str  # "G10" for FPR, "G01" for Recall
    entering_n: int
    entering_r1: int
    entering_q1: float | None
    leaving_group: str  # "G01" for FPR, "G10" for Recall
    leaving_n: int
    leaving_r0: int
    leaving_q0: float | None
    # Primary v0.2 decomposition: target weight w1 on within-group, q0 on weight shift
    within_stable_term: float | None
    weight_shift_term: float | None
    entering_term: float | None
    leaving_term: float | None
    reconstructed_delta: float | None
    reconstruction_abs_error: float | None
    # Alternative reference: source weight w0 on within-group, q1 on weight shift
    alt_within_stable_term: float | None
    alt_weight_shift_term: float | None
    alt_reconstructed_delta: float | None
    undefined_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DecompositionReport:
    n_total: int
    group_counts: dict[str, int]
    flagged_counts_c0: dict[str, int]
    flagged_counts_c1: dict[str, int]
    fpr: RateDecomposition
    recall: RateDecomposition

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_total": self.n_total,
            "group_counts": dict(self.group_counts),
            "flagged_counts_c0": dict(self.flagged_counts_c0),
            "flagged_counts_c1": dict(self.flagged_counts_c1),
            "fpr": self.fpr.to_dict(),
            "recall": self.recall.to_dict(),
        }


def _decompose_binary_rate(
    *,
    metric_name: str,
    stable_group: str,
    entering_group: str,
    leaving_group: str,
    n_stable: int,
    r_stable_0: int,
    r_stable_1: int,
    n_enter: int,
    r_enter_1: int,
    n_leave: int,
    r_leave_0: int,
) -> RateDecomposition:
    denom0 = n_stable + n_leave
    denom1 = n_stable + n_enter
    stable_q0 = (r_stable_0 / n_stable) if n_stable > 0 else None
    stable_q1 = (r_stable_1 / n_stable) if n_stable > 0 else None
    entering_q1 = (r_enter_1 / n_enter) if n_enter > 0 else None
    leaving_q0 = (r_leave_0 / n_leave) if n_leave > 0 else None

    if denom0 == 0 or denom1 == 0:
        missing = []
        if denom0 == 0:
            missing.append("denom0==0")
        if denom1 == 0:
            missing.append("denom1==0")
        return RateDecomposition(
            metric_name=metric_name,
            rate0=(r_stable_0 + r_leave_0) / denom0 if denom0 > 0 else None,
            rate1=(r_stable_1 + r_enter_1) / denom1 if denom1 > 0 else None,
            delta=None,
            denom0=denom0,
            denom1=denom1,
            stable_group=stable_group,
            stable_n=n_stable,
            stable_q0=stable_q0,
            stable_q1=stable_q1,
            w0=(n_stable / denom0) if denom0 > 0 else None,
            w1=(n_stable / denom1) if denom1 > 0 else None,
            entering_group=entering_group,
            entering_n=n_enter,
            entering_r1=r_enter_1,
            entering_q1=entering_q1,
            leaving_group=leaving_group,
            leaving_n=n_leave,
            leaving_r0=r_leave_0,
            leaving_q0=leaving_q0,
            within_stable_term=None,
            weight_shift_term=None,
            entering_term=None,
            leaving_term=None,
            reconstructed_delta=None,
            reconstruction_abs_error=None,
            alt_within_stable_term=None,
            alt_weight_shift_term=None,
            alt_reconstructed_delta=None,
            undefined_reason=", ".join(missing),
        )

    rate0 = (r_stable_0 + r_leave_0) / denom0
    rate1 = (r_stable_1 + r_enter_1) / denom1
    delta = rate1 - rate0
    w0 = n_stable / denom0
    w1 = n_stable / denom1

    # Entering and leaving raw count contributions avoid 0/0 when n_enter==0 or n_leave==0.
    entering_term = float(r_enter_1 / denom1)
    leaving_term = float(-r_leave_0 / denom0)

    if n_stable > 0:
        assert stable_q0 is not None and stable_q1 is not None
        within_stable_term = float(w1 * (stable_q1 - stable_q0))
        weight_shift_term = float((w1 - w0) * stable_q0)
        alt_within = float(w0 * (stable_q1 - stable_q0))
        alt_weight = float((w1 - w0) * stable_q1)
    else:
        within_stable_term = 0.0
        weight_shift_term = 0.0
        alt_within = 0.0
        alt_weight = 0.0

    reconstructed = within_stable_term + weight_shift_term + entering_term + leaving_term
    alt_reconstructed = alt_within + alt_weight + entering_term + leaving_term
    abs_err = float(abs(reconstructed - delta))
    return RateDecomposition(
        metric_name=metric_name,
        rate0=float(rate0),
        rate1=float(rate1),
        delta=float(delta),
        denom0=denom0,
        denom1=denom1,
        stable_group=stable_group,
        stable_n=n_stable,
        stable_q0=stable_q0,
        stable_q1=stable_q1,
        w0=float(w0),
        w1=float(w1),
        entering_group=entering_group,
        entering_n=n_enter,
        entering_r1=r_enter_1,
        entering_q1=entering_q1,
        leaving_group=leaving_group,
        leaving_n=n_leave,
        leaving_r0=r_leave_0,
        leaving_q0=leaving_q0,
        within_stable_term=within_stable_term,
        weight_shift_term=weight_shift_term,
        entering_term=entering_term,
        leaving_term=leaving_term,
        reconstructed_delta=float(reconstructed),
        reconstruction_abs_error=abs_err,
        alt_within_stable_term=alt_within,
        alt_weight_shift_term=alt_weight,
        alt_reconstructed_delta=float(alt_reconstructed),
        undefined_reason=None,
    )


def compute_fpr_recall_decomposition(
    y0: np.ndarray,
    y1: np.ndarray,
    flag0: np.ndarray,
    flag1: np.ndarray,
) -> DecompositionReport:
    """Compute exact 4-group FPR and Recall decompositions for paired outcomes."""
    y0_arr = np.asarray(y0, dtype=np.int64)
    y1_arr = np.asarray(y1, dtype=np.int64)
    a0_arr = np.asarray(flag0, dtype=np.int64)
    a1_arr = np.asarray(flag1, dtype=np.int64)
    n = y0_arr.size
    if not (y1_arr.size == a0_arr.size == a1_arr.size == n):
        raise ValueError("All arrays must have matching length")
    if n == 0:
        raise ValueError("Cannot decompose empty paired sample")
    if not (
        np.all(np.isin(y0_arr, (0, 1)))
        and np.all(np.isin(y1_arr, (0, 1)))
        and np.all(np.isin(a0_arr, (0, 1)))
        and np.all(np.isin(a1_arr, (0, 1)))
    ):
        raise ValueError("All labels and flags must be binary {0, 1}")

    groups = {
        "G00": (y0_arr == 0) & (y1_arr == 0),
        "G01": (y0_arr == 0) & (y1_arr == 1),
        "G10": (y0_arr == 1) & (y1_arr == 0),
        "G11": (y0_arr == 1) & (y1_arr == 1),
    }
    counts = {k: int(mask.sum()) for k, mask in groups.items()}
    r0 = {k: int(a0_arr[mask].sum()) for k, mask in groups.items()}
    r1 = {k: int(a1_arr[mask].sum()) for k, mask in groups.items()}

    fpr_dec = _decompose_binary_rate(
        metric_name="FPR",
        stable_group="G00",
        entering_group="G10",
        leaving_group="G01",
        n_stable=counts["G00"],
        r_stable_0=r0["G00"],
        r_stable_1=r1["G00"],
        n_enter=counts["G10"],
        r_enter_1=r1["G10"],
        n_leave=counts["G01"],
        r_leave_0=r0["G01"],
    )
    recall_dec = _decompose_binary_rate(
        metric_name="Recall",
        stable_group="G11",
        entering_group="G01",
        leaving_group="G10",
        n_stable=counts["G11"],
        r_stable_0=r0["G11"],
        r_stable_1=r1["G11"],
        n_enter=counts["G01"],
        r_enter_1=r1["G01"],
        n_leave=counts["G10"],
        r_leave_0=r0["G10"],
    )
    return DecompositionReport(
        n_total=n,
        group_counts=counts,
        flagged_counts_c0=r0,
        flagged_counts_c1=r1,
        fpr=fpr_dec,
        recall=recall_dec,
    )
