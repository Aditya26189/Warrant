"""Four-block partition of the same-target AUROC difference.

D = AUC(s1, y1) - AUC(s0, y1) equals the weight-sum of within-block
differences. Weights use the target-positive and target-negative margins.
y0 stratifies retrospectively and is not a score feature.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

from bga.metrics import auroc


BLOCK_SPECS: tuple[tuple[str, int, int], ...] = (
    ("G11_vs_G00", 1, 0),
    ("G01_vs_G00", 0, 0),
    ("G11_vs_G10", 1, 1),
    ("G01_vs_G10", 0, 1),
)


def transition_code(y0: int, y1: int) -> str:
    return f"G{int(y0)}{int(y1)}"


def decompose(
    y0: Sequence[int] | np.ndarray,
    y1: Sequence[int] | np.ndarray,
    s0: Sequence[float] | np.ndarray,
    s1: Sequence[float] | np.ndarray,
) -> dict[str, object]:
    y0_a = np.asarray(y0, dtype=np.int64)
    y1_a = np.asarray(y1, dtype=np.int64)
    s0_a = np.asarray(s0, dtype=np.float64)
    s1_a = np.asarray(s1, dtype=np.float64)
    auc0 = auroc(y1_a, s0_a)
    auc1 = auroc(y1_a, s1_a)
    if auc0 is None or auc1 is None:
        raise ValueError("target labels are single-class")
    difference = float(auc1 - auc0)
    n_pos = int(y1_a.sum())
    n_neg = int(y1_a.size - n_pos)
    blocks: list[dict[str, object]] = []
    contribution_sum = 0.0
    for name, src_pos, src_neg in BLOCK_SPECS:
        pos = (y0_a == src_pos) & (y1_a == 1)
        neg = (y0_a == src_neg) & (y1_a == 0)
        n_b_pos = int(pos.sum())
        n_b_neg = int(neg.sum())
        weight = float(n_b_pos * n_b_neg / (n_pos * n_neg))
        mask = pos | neg
        if n_b_pos == 0 or n_b_neg == 0:
            delta = None
            contribution = 0.0
        else:
            b0 = auroc(y1_a[mask], s0_a[mask])
            b1 = auroc(y1_a[mask], s1_a[mask])
            if b0 is None or b1 is None:
                raise RuntimeError("masked block lost a class")
            delta = float(b1 - b0)
            contribution = float(weight * delta)
        contribution_sum += contribution
        blocks.append(
            {
                "name": name,
                "n_pos": n_b_pos,
                "n_neg": n_b_neg,
                "weight": weight,
                "delta": delta,
                "contribution": contribution,
                "empty": bool(n_b_pos == 0 or n_b_neg == 0),
            }
        )
    if abs(contribution_sum - difference) > 1e-12:
        raise AssertionError(
            f"block contributions {contribution_sum} differ from D {difference}"
        )
    g01 = (y0_a == 0) & (y1_a == 1)
    g00 = (y0_a == 0) & (y1_a == 0)
    g10 = (y0_a == 1) & (y1_a == 0)
    g11 = (y0_a == 1) & (y1_a == 1)
    change_new = _pair_auc(s1_a - s0_a, g01, g00)
    change_recovery = _pair_auc(s0_a - s1_a, g10, g11)
    return {
        "n": int(y1_a.size),
        "n_pos": n_pos,
        "n_neg": n_neg,
        "auc_s0_y1": auc0,
        "auc_s1_y1": auc1,
        "D": difference,
        "blocks": blocks,
        "contribution_sum": contribution_sum,
        "auc_s1_minus_s0_G01_vs_G00": change_new,
        "auc_s0_minus_s1_G10_vs_G11": change_recovery,
        "counts": {
            "G00": int(g00.sum()),
            "G01": int(g01.sum()),
            "G10": int(g10.sum()),
            "G11": int(g11.sum()),
        },
    }


def _pair_auc(score: np.ndarray, pos: np.ndarray, neg: np.ndarray) -> float | None:
    if int(pos.sum()) == 0 or int(neg.sum()) == 0:
        return None
    mask = pos | neg
    labels = np.zeros(int(mask.sum()), dtype=np.int64)
    labels[: int(pos.sum())] = 1
    # Rebuild in mask order so labels follow rows.
    labels = pos[mask].astype(np.int64)
    return auroc(labels, score[mask])
