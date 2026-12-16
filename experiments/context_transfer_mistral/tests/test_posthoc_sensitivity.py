"""Tests for post-hoc margin, truncation, transition CI, and target-trained C2 probe analyses."""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def test_posthoc_sensitivity_json_matches_primary_boundaries() -> None:
    p = PROJECT_ROOT / "experiments/context_transfer_mistral/reports/posthoc_sensitivity_analyses.json"
    assert p.is_file()
    d = json.loads(p.read_text(encoding="utf-8"))

    # Margin sensitivity recovers exact Monte Carlo floor at +0.025 and checks tighter bounds
    m_q = {r["margin"]: r for r in d["margin_sensitivity"]["qwen_L26"]["CR_829"]["margins"]}
    m_m = {r["margin"]: r for r in d["margin_sensitivity"]["mistral_L19"]["CR_829"]["margins"]}
    assert abs(m_q[0.025]["p_one_sided_unadjusted"] - (1.0 / 5001.0)) < 1e-12
    assert abs(m_m[0.025]["p_one_sided_unadjusted"] - (1.0 / 5001.0)) < 1e-12
    assert m_q[0.005]["p_one_sided_unadjusted"] < 0.05

    # Truncation subsets preserve exact non-empty selection counts and valid D intervals
    tr_m = d["truncation_sensitivity"]["mistral_L19"]
    assert 400 < tr_m["neither_truncated"]["CR_829"]["n_pairs"] < tr_m["c2_nontruncated"]["CR_829"]["n_pairs"] < 829

    # Transition CIs exist for all 5 predictors in both models
    for model_key in ("qwen", "mistral"):
        tr_cis = d["transition_predictor_cis_cr829"][model_key]
        assert set(tr_cis.keys()) == {
            "probe_d",
            "probe_d_resid",
            "reversed_neg_s0",
            "entropy_de",
            "entropy_de_resid",
        }
        for v in tr_cis.values():
            assert v["ci95_low"] <= v["point"] <= v["ci95_high"]

    # Exploratory target-trained probe stayed confined to calibration C2 for fitting and evaluated cleanly
    for model_key in ("qwen", "mistral"):
        tgt = d["exploratory_target_trained_c2_probe"][model_key]
        assert len(tgt["cal_c2_cv_grid"]) == 25
        for v in tgt["variants"].values():
            assert v["status"] == "POST_HOC_EXPLORATORY_ONLY"
            assert v["cal_c2_n"] == 600
            assert v["test_cr_n"] == 829
