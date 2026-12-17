"""Tie-aware ranking statistics and entity bootstraps.

AUROC uses mid-ranks. A constant score is chance (0.5), not a missing
value. Single-class samples return None and must be counted as invalid
draws rather than imputed.
"""

from __future__ import annotations

from typing import Callable, Sequence

import numpy as np
from scipy.stats import rankdata


def as_1d(values: Sequence[float] | np.ndarray, dtype: type) -> np.ndarray:
    array = np.asarray(values, dtype=dtype)
    if array.ndim != 1:
        raise ValueError("expected a one-dimensional array")
    return array


def auroc(labels: Sequence[int] | np.ndarray, scores: Sequence[float] | np.ndarray) -> float | None:
    """Mann-Whitney AUROC with half credit for ties. None if a class is absent."""
    y = as_1d(labels, np.int64)
    s = as_1d(scores, np.float64)
    if y.size != s.size or y.size == 0:
        raise ValueError("labels and scores must have the same positive length")
    if not np.isfinite(s).all():
        raise ValueError("scores must be finite")
    if not np.isin(y, (0, 1)).all():
        raise ValueError("labels must be binary")
    n_pos = int(y.sum())
    n_neg = int(y.size - n_pos)
    if n_pos == 0 or n_neg == 0:
        return None
    ranks = rankdata(s, method="average")
    pos_rank_sum = float(ranks[y == 1].sum())
    return (pos_rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def logit_loss(logits: Sequence[float] | np.ndarray, labels: Sequence[int] | np.ndarray) -> np.ndarray:
    """Per-row logistic loss on the pre-sigmoid logit, via logaddexp."""
    h = as_1d(logits, np.float64)
    y = as_1d(labels, np.float64)
    if h.shape != y.shape:
        raise ValueError("logits and labels must match")
    if not np.isfinite(h).all():
        raise ValueError("logits must be finite")
    return np.logaddexp(0.0, h) - y * h


def expected_hits(labels: Sequence[int] | np.ndarray, scores: Sequence[float] | np.ndarray, k: int) -> float:
    """Expected positives in a budget of k reviews, splitting ties uniformly."""
    y = as_1d(labels, np.float64)
    s = as_1d(scores, np.float64)
    if y.shape != s.shape:
        raise ValueError("labels and scores must match")
    if k < 0 or k > y.size:
        raise ValueError("k out of range")
    if k == 0:
        return 0.0
    if not np.isfinite(s).all():
        raise ValueError("scores must be finite")
    threshold = np.sort(s)[-k]
    above = s > threshold
    tied = s == threshold
    n_above = int(above.sum())
    need = k - n_above
    if need < 0 or int(tied.sum()) == 0:
        raise RuntimeError("tie allocation failed")
    return float(y[above].sum() + need * y[tied].mean())


def hit_curve(labels: Sequence[int] | np.ndarray, scores: Sequence[float] | np.ndarray) -> np.ndarray:
    """Expected hits at budgets 1..n, with linear credit inside each tie group."""
    y = as_1d(labels, np.float64)
    s = as_1d(scores, np.float64)
    n = int(y.size)
    order = np.argsort(-s, kind="mergesort")
    y_sorted = y[order]
    s_sorted = s[order]
    out = np.empty(n, dtype=np.float64)
    cursor = 0
    hits_before = 0.0
    while cursor < n:
        nxt = cursor + 1
        while nxt < n and s_sorted[nxt] == s_sorted[cursor]:
            nxt += 1
        block = y_sorted[cursor:nxt]
        width = nxt - cursor
        share = float(block.sum()) / width
        for step in range(width):
            out[cursor + step] = hits_before + (step + 1) * share
        hits_before += float(block.sum())
        cursor = nxt
    return out


def partial_roc_area(
    labels: Sequence[int] | np.ndarray,
    scores: Sequence[float] | np.ndarray,
    fpr_limit: float = 0.05,
) -> float | None:
    """Trapezoidal ROC area on FPR in [0, fpr_limit]. Scale is that interval, not [0, 1]."""
    if not 0.0 < fpr_limit <= 1.0:
        raise ValueError("fpr_limit must lie in (0, 1]")
    y = as_1d(labels, np.int64)
    s = as_1d(scores, np.float64)
    n_pos = int(y.sum())
    n_neg = int(y.size - n_pos)
    if n_pos == 0 or n_neg == 0:
        return None
    order = np.argsort(-s, kind="mergesort")
    y_sorted = y[order]
    s_sorted = s[order]
    tps = 0
    fps = 0
    points: list[tuple[float, float]] = [(0.0, 0.0)]
    i = 0
    n = int(y.size)
    while i < n:
        j = i + 1
        while j < n and s_sorted[j] == s_sorted[i]:
            j += 1
        tps += int(y_sorted[i:j].sum())
        fps += int(j - i - y_sorted[i:j].sum())
        points.append((fps / n_neg, tps / n_pos))
        i = j
    area = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if x0 >= fpr_limit:
            break
        if x1 <= fpr_limit:
            area += (x1 - x0) * (y0 + y1) / 2.0
        else:
            if x1 == x0:
                continue
            t = (fpr_limit - x0) / (x1 - x0)
            y_lim = y0 + t * (y1 - y0)
            area += (fpr_limit - x0) * (y0 + y_lim) / 2.0
            break
    return float(area)


def round_decimal(value: float, places: int = 4) -> float:
    """Round-half-even decimal rounding, matching Python format."""
    return float(f"{value:.{places}f}")


def percentile_interval(draws: Sequence[float] | np.ndarray, probs: tuple[float, float] = (0.025, 0.975)) -> dict[str, float]:
    arr = as_1d(draws, np.float64)
    if arr.size == 0:
        raise ValueError("no valid draws")
    lo, hi = probs
    return {
        "n_valid": int(arr.size),
        "mean": float(arr.mean()),
        "se": float(arr.std(ddof=1)) if arr.size > 1 else 0.0,
        "low": float(np.quantile(arr, lo, method="linear")),
        "high": float(np.quantile(arr, hi, method="linear")),
    }


def entity_bootstrap(
    n: int,
    statistic: Callable[[np.ndarray], float | None],
    *,
    n_draws: int,
    seed: int,
) -> dict[str, float | int | None]:
    """Resample entity indices with replacement. Preserve duplicate draws by index."""
    if n <= 0:
        raise ValueError("empty sample")
    rng = np.random.RandomState(seed)
    valid: list[float] = []
    invalid = 0
    for _ in range(n_draws):
        idx = rng.randint(0, n, size=n)
        value = statistic(idx)
        if value is None or not np.isfinite(value):
            invalid += 1
        else:
            valid.append(float(value))
    out: dict[str, float | int | None] = {
        "n_requested": int(n_draws),
        "n_invalid": int(invalid),
        "seed": int(seed),
    }
    if valid:
        out.update(percentile_interval(valid))
    else:
        out.update({"n_valid": 0, "mean": None, "se": None, "low": None, "high": None})
    return out


def logical_mistral_budget_bounds() -> dict[str, dict[str, int]]:
    """Identification ranges from the printed 519-item alert table alone.

    Static top 15 is fixed at 8 new failures. The next 45 static ranks can
    be anywhere from 0 to 45 additional failures. Updated catches at the
    60-review threshold table are 33. These are not sampling intervals.
    """
    return {
        "k15": {"min_updated_minus_static": -8, "max_updated_minus_static": 7},
        "k60": {"min_updated_minus_static": -20, "max_updated_minus_static": 25},
    }
