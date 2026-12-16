"""Unit tests for the exact paired DeLong (1988) cross-check implementation."""

from __future__ import annotations

import math

import numpy as np
from sklearn.metrics import roc_auc_score

from experiments.context_transfer_mistral.scripts.run_delong_crosscheck import (
    _pairwise_structural_components,
    paired_delong_difference,
)


def test_delong_matches_sklearn_roc_with_ties_and_identities() -> None:
    rng = np.random.default_rng(1729)
    y = rng.integers(0, 2, size=80)
    s0 = np.round(rng.normal(loc=0.5 * y, scale=1.0, size=80), 1)  # force exact ties
    s1 = s0 + 0.35 * rng.normal(size=80)
    s1[:5] = s1[0]  # explicit tie block

    auc0, auc1, v10, v01 = _pairwise_structural_components(y, s0, s1)
    assert math.isclose(auc0, float(roc_auc_score(y, s0)), abs_tol=1e-12)
    assert math.isclose(auc1, float(roc_auc_score(y, s1)), abs_tol=1e-12)
    assert math.isclose(float(np.mean(v10[0])), float(np.mean(v01[0])), abs_tol=1e-12)
    assert math.isclose(float(np.mean(v10[1])), float(np.mean(v01[1])), abs_tol=1e-12)

    res = paired_delong_difference(y, s0, s1)
    assert math.isclose(res["D_point"], auc1 - auc0, abs_tol=1e-12)
    assert res["ci95_two_sided"][0] < res["D_point"] < res["ci95_two_sided"][1]
    assert res["onesided_95_upper"] < res["ci95_two_sided"][1]
    assert 0.0 < res["p_one_sided_excl_0_025"] < 1.0


def test_delong_identical_scores_give_zero_diff_and_se() -> None:
    rng = np.random.default_rng(42)
    y = np.array([0, 0, 0, 1, 1, 1, 0, 1, 0, 1], dtype=np.int64)
    s = rng.normal(size=10)
    res = paired_delong_difference(y, s, s.copy())
    assert math.isclose(res["D_point"], 0.0, abs_tol=1e-12)
    assert math.isclose(res["se_diff"], 0.0, abs_tol=1e-12)
    assert math.isclose(res["corr_auroc_s0_s1"], 1.0, abs_tol=1e-12)
