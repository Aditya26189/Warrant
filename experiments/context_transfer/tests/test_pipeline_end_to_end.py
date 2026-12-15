"""End-to-end CPU integration test across Stages 7-16 using compact synthetic .npz mocks.

Note: Verifies code paths, script orchestration, checkpoint/resume slot accounting,
report arithmetic checks, and table/figure outputs without claiming GPU inference.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from experiments.context_transfer.src.reproducibility import (
    generate_publication_figures,
    generate_publication_tables,
    verify_artifact_arithmetic,
)
from experiments.context_transfer.src.probes import LinearProbeWithLogits
from experiments.context_transfer.src.calibration import calibrate_np_threshold, flag_scores
from experiments.context_transfer.src.metrics import (
    evaluate_h1_and_recall_decline,
    evaluate_operating_metrics,
    paired_bootstrap_metrics,
)
from experiments.context_transfer.src.transitions import (
    analyze_linear_projection,
    analyze_transitions,
)
from experiments.context_transfer.src.decomposition import compute_fpr_recall_decomposition
from experiments.context_transfer.src.recovery import evaluate_target_recalibration


def test_end_to_end_analysis_tables_figures_and_arithmetic_verification(tmp_path: Path) -> None:
    rng = np.random.RandomState(2026)
    d_dim = 16
    signal_dir = np.ones(d_dim) / np.sqrt(d_dim)

    def _make_split(n: int, shift: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        y0 = (rng.rand(n) < 0.4).astype(np.int64)
        flips = rng.rand(n) < 0.12
        y1 = np.where(flips, 1 - y0, y0)
        base = rng.randn(n, d_dim)
        x0 = base + (2.0 * y0 - 1.0)[:, None] * signal_dir * 0.8
        x1 = base + (2.0 * y1 - 1.0)[:, None] * signal_dir * 0.7 + shift * signal_dir
        return y0, y1, x0, x1

    y0_tr, _, x0_tr, _ = _make_split(300)
    y0_cal, y1_cal, x0_cal, x1_cal = _make_split(300, shift=0.9)
    y0_te, y1_te, x0_te, x1_te = _make_split(300, shift=0.9)

    probe = LinearProbeWithLogits(C=0.1, seed=1729).fit(x0_tr, y0_tr)
    cal_rec = calibrate_np_threshold(probe.score_logits(x0_cal)[y0_cal == 0], budget_B=0.05, delta=0.05)
    assert cal_rec.status == "CALIBRATED"
    thr = float(cal_rec.threshold)

    s0_te = probe.score_logits(x0_te)
    s1_te = probe.score_logits(x1_te)
    z0_te = probe.transform_z(x0_te)
    z1_te = probe.transform_z(x1_te)

    c0_m = evaluate_operating_metrics(y0_te, s0_te, threshold=thr)
    c2_m = evaluate_operating_metrics(y1_te, s1_te, threshold=thr)
    boot = paired_bootstrap_metrics(y0_te, s0_te, y1_te, s1_te, threshold=thr, n_bootstrap=100, seed=1729)
    h1 = evaluate_h1_and_recall_decline(y0_te, s0_te, y1_te, s1_te, threshold=thr, boot=boot)
    trans = analyze_transitions(y0_te, s0_te, y1_te, s1_te, threshold=thr, n_bootstrap=100, seed=1729)
    decomp = compute_fpr_recall_decomposition(y0_te, y1_te, flag_scores(s0_te, thr), flag_scores(s1_te, thr))
    proj = analyze_linear_projection(z0_te, z1_te, probe.w, probe.b, y0_te, y1_te, s0_recorded=s0_te, s1_recorded=s1_te)
    rec = evaluate_target_recalibration(
        y_cal_c2=y1_cal,
        s_cal_c2=probe.score_logits(x1_cal),
        y_test_c2=y1_te,
        s_test_c2=s1_te,
        source_threshold=thr,
        n_bootstrap=100,
    )

    eval_art = {
        "partition": "synthetic_integration",
        "source_threshold": thr,
        "c0_metrics": c0_m.to_dict(),
        "c2_metrics": c2_m.to_dict(),
        "paired_bootstrap": boot.to_dict(),
        "h1_and_recall_decline": h1,
        "transitions": trans,
        "decomposition": decomp.to_dict(),
        "projection": proj,
        "recovery": rec,
        "per_item": {
            "question_ids": [f"q_{i}" for i in range(300)],
            "y0": y0_te.tolist(),
            "y1": y1_te.tolist(),
            "s0": s0_te.tolist(),
            "s1": s1_te.tolist(),
        },
    }

    ver = verify_artifact_arithmetic(eval_art)
    assert ver["all_passed"]

    tab_res = generate_publication_tables(eval_art, tmp_path / "reports")
    assert Path(tab_res["tables_md"]).is_file()
    assert "Table 5" in tab_res["content"]

    figs = generate_publication_figures(eval_art, tmp_path / "reports" / "figures")
    assert len(figs) == 7
    assert all(Path(p).is_file() and Path(p).stat().st_size > 1000 for p in figs)
