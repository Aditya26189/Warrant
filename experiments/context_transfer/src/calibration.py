"""Exact finite-sample Neyman-Pearson order-statistic calibration.

Implements Tong, Feng, and Li (2018) rank selection:
For n0 i.i.d. correct-answer calibration scores sorted ascending S_(1) <= ... <= S_(n0),
choose the smallest admissible 1-indexed rank k in {1, ..., n0} satisfying:

    BinomialSurvival(k - 1; n0, 1 - B) <= delta

and set threshold tau = S_(k), flagging strictly when score > tau.
Under this rule, even with arbitrary score ties or point masses,
P(Pr(S > tau) > B) <= delta holds for fresh independent negative draws.
Does NOT report FPR-001 adaptive Clopper-Pearson upper bounds.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import ceil, log
from typing import Any

import numpy as np
from scipy.stats import binom

__all__ = [
    "NPCalibrationReceipt",
    "calibrate_np_threshold",
    "flag_scores",
    "min_negatives_for_np",
    "np_rank_for_n",
]


@dataclass(frozen=True)
class NPCalibrationReceipt:
    status: str  # "CALIBRATED" | "REFUSED"
    reason: str
    budget_B: float
    delta: float
    n0: int
    min_n0_required: int
    rank_k: int | None
    threshold: float | None
    binomial_survival_at_k: float | None
    n_cal_ties_at_threshold: int
    is_constant_scores: bool
    n_cal_strictly_flagged: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def min_negatives_for_np(budget_B: float, delta: float) -> int:
    """Minimum n0 such that even rank k = n0 satisfies (1 - B)**n0 <= delta."""
    if not (0.0 < budget_B < 1.0):
        raise ValueError(f"budget_B must be in (0, 1), got {budget_B}")
    if not (0.0 < delta < 1.0):
        raise ValueError(f"delta must be in (0, 1), got {delta}")
    return int(ceil(log(delta) / log(1.0 - budget_B)))


def np_rank_for_n(n0: int, budget_B: float, delta: float) -> int | None:
    """Return smallest 1-indexed k in [1, n0] with Binom(n0, 1-B) >= k tail <= delta."""
    if n0 <= 0:
        return None
    if n0 < min_negatives_for_np(budget_B, delta):
        return None
    k_vals = np.arange(1, n0 + 1, dtype=np.int64)
    # binom.sf(k - 1, n0, 1 - B) = P(Binomial(n0, 1 - B) >= k)
    sf_vals = binom.sf(k_vals - 1, n0, 1.0 - budget_B)
    admissible = k_vals[sf_vals <= delta]
    if admissible.size == 0:
        return None
    return int(admissible[0])


def flag_scores(scores: np.ndarray, threshold: float) -> np.ndarray:
    """Strictly flag score > threshold (integer 0/1 array)."""
    arr = np.asarray(scores, dtype=np.float64)
    if np.isnan(arr).any():
        raise ValueError("Cannot threshold array containing NaNs")
    return (arr > float(threshold)).astype(np.int64)


def calibrate_np_threshold(
    negative_scores: np.ndarray,
    *,
    budget_B: float = 0.05,
    delta: float = 0.05,
) -> NPCalibrationReceipt:
    """Calibrate NP operating threshold on independent correct-answer (y=0) scores."""
    arr = np.asarray(negative_scores, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"negative_scores must be 1D, got shape {arr.shape}")
    arr = arr[np.isfinite(arr)]
    n0 = int(arr.size)
    min_req = min_negatives_for_np(budget_B, delta)
    if n0 == 0:
        return NPCalibrationReceipt(
            status="REFUSED",
            reason="no finite correct-answer (y=0) calibration observations",
            budget_B=float(budget_B),
            delta=float(delta),
            n0=0,
            min_n0_required=min_req,
            rank_k=None,
            threshold=None,
            binomial_survival_at_k=None,
            n_cal_ties_at_threshold=0,
            is_constant_scores=False,
            n_cal_strictly_flagged=0,
        )

    is_const = bool(np.all(arr == arr[0]))
    k = np_rank_for_n(n0, budget_B, delta)
    if k is None:
        return NPCalibrationReceipt(
            status="REFUSED",
            reason=(
                f"insufficient negative sample n0={n0} < min_n0_required={min_req} "
                f"for B={budget_B}, delta={delta}"
            ),
            budget_B=float(budget_B),
            delta=float(delta),
            n0=n0,
            min_n0_required=min_req,
            rank_k=None,
            threshold=None,
            binomial_survival_at_k=None,
            n_cal_ties_at_threshold=0,
            is_constant_scores=is_const,
            n_cal_strictly_flagged=0,
        )

    sorted_s = np.sort(arr)
    tau = float(sorted_s[k - 1])
    sf_val = float(binom.sf(k - 1, n0, 1.0 - budget_B))
    n_ties = int(np.sum(sorted_s == tau))
    n_flagged = int(np.sum(sorted_s > tau))
    note = (
        "calibrated; warning: constant scores collapse strict thresholding to 0 flags"
        if is_const
        else "calibrated via exact NP order-statistic rank rule"
    )
    return NPCalibrationReceipt(
        status="CALIBRATED",
        reason=note,
        budget_B=float(budget_B),
        delta=float(delta),
        n0=n0,
        min_n0_required=min_req,
        rank_k=k,
        threshold=tau,
        binomial_survival_at_k=sf_val,
        n_cal_ties_at_threshold=n_ties,
        is_constant_scores=is_const,
        n_cal_strictly_flagged=n_flagged,
    )
