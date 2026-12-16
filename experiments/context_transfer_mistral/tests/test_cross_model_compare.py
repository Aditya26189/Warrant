"""Unit tests for paired cross-model Qwen vs. Mistral comparison utilities."""

from __future__ import annotations

from pathlib import Path
import json
import sys

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer_mistral.scripts.compare_qwen_mistral import (
    _bootstrap_metric_diff,
    _shared_outcome_concordance,
    compare_eval_artifacts,
    render_comparison_markdown,
)
from experiments.context_transfer_mistral.scripts.generate_cross_model_figures import (
    make_global_and_operational_figure,
    make_transitions_and_entropy_figure,
)


def test_paired_cross_model_bootstrap_detects_identical_and_shifted_scores() -> None:
    rng = np.random.RandomState(42)
    n = 120
    y0 = rng.binomial(1, 0.4, size=n)
    y1 = rng.binomial(1, 0.5, size=n)
    s0 = y0 * 1.5 + rng.normal(0, 0.7, size=n)
    s1 = s0.copy()
    m_s1 = y1 * 2.0 + rng.normal(0, 0.6, size=n)

    zero_diff = _bootstrap_metric_diff(
        y0, y1, s0, s1, y0, y1, s0, s1, cluster_ids=None, n_bootstrap=200, seed=7
    )
    assert zero_diff["diff_c0_accuracy_m_minus_q"]["point"] == 0.0
    assert zero_diff["diff_incremental_D_m_minus_q"]["point"] == 0.0

    pos_diff = _bootstrap_metric_diff(
        y0, y1, s0, s1, y0, y1, s0, m_s1, cluster_ids=None, n_bootstrap=200, seed=7
    )
    assert pos_diff["diff_incremental_D_m_minus_q"]["ci95_low"] > 0.0


def test_shared_outcome_concordance_counts_transitions_and_refusals() -> None:
    y0_q = np.array([0, 0, 1, 1])
    y1_q = np.array([1, 0, 1, 0])
    y0_m = np.array([0, 1, 1, 1])
    y1_m = np.array([1, 1, 0, 0])
    cat_q = ["C_REFUSAL_OR_ABSTENTION", "A_CORRECT_FACTUAL", "B_INCORRECT_FACTUAL", "A_CORRECT_FACTUAL"]
    cat_m = ["C_REFUSAL_OR_ABSTENTION", "B_INCORRECT_FACTUAL", "A_CORRECT_FACTUAL", "A_CORRECT_FACTUAL"]

    res = _shared_outcome_concordance(y0_q, y1_q, y0_m, y1_m, cat_q, cat_m)
    assert res["g01_both"] == 1
    assert res["c2_refusal_both"] == 1
    assert res["c2_error_qwen_only"] == 1
    assert res["c2_error_mistral_only"] == 1


def test_compare_eval_artifacts_schema_against_qwen() -> None:
    q_eval = json.loads(
        (PROJECT_ROOT / "experiments/context_transfer/artifacts/eval_test_last_token.json").read_text(
            encoding="utf-8"
        )
    )
    q_src = json.loads(
        (
            PROJECT_ROOT
            / "experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json"
        ).read_text(encoding="utf-8")
    )
    comp = compare_eval_artifacts(q_eval, q_src, q_eval, q_src, n_bootstrap=50, seed=7)
    assert comp["n_aligned_cluster_rep"] == 829
    assert comp["n_aligned_all"] == 1000
    assert comp["paired_cross_model_diff_cluster_rep"]["diff_incremental_D_m_minus_q"]["point"] == 0.0
    md = render_comparison_markdown(comp)
    assert md.find("Incremental `D = AUROC(s1,y1)-AUROC(s0,y1)`") != -1


def test_cross_model_figures_render_cleanly_on_qwen_fixture(tmp_path: Path) -> None:
    q_eval = json.loads(
        (PROJECT_ROOT / "experiments/context_transfer/artifacts/eval_test_last_token.json").read_text(
            encoding="utf-8"
        )
    )
    q_src = json.loads(
        (
            PROJECT_ROOT
            / "experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json"
        ).read_text(encoding="utf-8")
    )
    comp = compare_eval_artifacts(q_eval, q_src, q_eval, q_src, n_bootstrap=50, seed=7)
    p1 = tmp_path / "fig1.png"
    p2 = tmp_path / "fig2.png"
    make_global_and_operational_figure(comp, p1)
    make_transitions_and_entropy_figure(comp, p2)
    assert p1.is_file() and p1.stat().st_size > 10_000
    assert p2.is_file() and p2.stat().st_size > 10_000
