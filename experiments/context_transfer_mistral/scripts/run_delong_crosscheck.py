"""Independent paired DeLong cross-check for same-target incremental AUROC D = AUROC(s1, y1) - AUROC(s0, y1).

Preserves all locked 5,000-draw paired cluster bootstrap results intact and adds exact
DeLong, DeLong & Clarke-Pearson (1988) variance, two-sided 95% CIs, one-sided 95%
upper bounds, and analytical p-values (free of Monte Carlo resolution floors) across
all primary, entropy, sensitivity-layer, truncation-subset, and post-hoc refit pairs.
"""

from __future__ import annotations

import json
import math
import pathlib
import sys
from typing import Any

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CT_DIR = ROOT / "experiments" / "context_transfer"
if str(CT_DIR) not in sys.path:
    sys.path.insert(0, str(CT_DIR))

from src.data_lineage import select_cluster_representative_indices  # noqa: E402
from src.metrics import binary_auroc  # noqa: E402


def _norm_cdf(z: float) -> float:
    """Standard normal cumulative distribution function."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _pairwise_structural_components(
    y: np.ndarray,
    score_a: np.ndarray,
    score_b: np.ndarray,
) -> tuple[float, float, np.ndarray, np.ndarray]:
    """Compute exact DeLong (1988) `(auc_a, auc_b, v10, v01)` with mid-rank ties."""
    yy = np.asarray(y, dtype=np.int64)
    sa = np.asarray(score_a, dtype=np.float64)
    sb = np.asarray(score_b, dtype=np.float64)
    if yy.ndim != 1 or sa.shape != yy.shape or sb.shape != yy.shape:
        raise ValueError("Inputs must be 1-D arrays of matching length")
    pos_mask = yy == 1
    neg_mask = yy == 0
    m = int(np.sum(pos_mask))
    n = int(np.sum(neg_mask))
    if m < 2 or n < 2:
        raise ValueError("Paired DeLong variance requires >= 2 positives and >= 2 negatives")

    pos_a, neg_a = sa[pos_mask], sa[neg_mask]
    pos_b, neg_b = sb[pos_mask], sb[neg_mask]

    psi_a = (pos_a[:, None] > neg_a[None, :]).astype(np.float64) + 0.5 * (
        pos_a[:, None] == neg_a[None, :]
    )
    psi_b = (pos_b[:, None] > neg_b[None, :]).astype(np.float64) + 0.5 * (
        pos_b[:, None] == neg_b[None, :]
    )

    v10 = np.vstack([np.mean(psi_a, axis=1), np.mean(psi_b, axis=1)])  # (2, m)
    v01 = np.vstack([np.mean(psi_a, axis=0), np.mean(psi_b, axis=0)])  # (2, n)
    auc_a = float(np.mean(v10[0]))
    auc_b = float(np.mean(v10[1]))
    return auc_a, auc_b, v10, v01


def paired_delong_difference(
    y: np.ndarray,
    s0: np.ndarray,
    s1: np.ndarray,
    *,
    margins: tuple[float, ...] = (0.005, 0.01, 0.02, 0.025),
    primary_margin: float = 0.025,
) -> dict[str, Any]:
    """Compute exact paired DeLong estimate, SE, CI, and one-sided exclusion p-values for D = AUROC(s1,y) - AUROC(s0,y)."""
    yy = np.asarray(y, dtype=np.int64)
    ss0 = np.asarray(s0, dtype=np.float64)
    ss1 = np.asarray(s1, dtype=np.float64)
    auc0, auc1, v10, v01 = _pairwise_structural_components(yy, ss0, ss1)
    m = v10.shape[1]
    n = v01.shape[1]

    # Sample covariance of structural components around observed AUCs
    dv10 = v10 - np.array([[auc0], [auc1]])
    dv01 = v01 - np.array([[auc0], [auc1]])
    s10 = (dv10 @ dv10.T) / float(m - 1)
    s01 = (dv01 @ dv01.T) / float(n - 1)
    cov = s10 / float(m) + s01 / float(n)

    diff = float(auc1 - auc0)
    var_auc0 = max(float(cov[0, 0]), 0.0)
    var_auc1 = max(float(cov[1, 1]), 0.0)
    var_diff = max(float(cov[0, 0] + cov[1, 1] - 2.0 * cov[0, 1]), 0.0)
    se_diff = float(math.sqrt(var_diff))
    corr = float(cov[0, 1] / math.sqrt(var_auc0 * var_auc1)) if var_auc0 > 0 and var_auc1 > 0 else 0.0

    z95_two = 1.959963984540054
    z95_one = 1.6448536269514722

    margin_tests: list[dict[str, Any]] = []
    for mg in margins:
        z_stat = (diff - mg) / se_diff if se_diff > 0 else (-math.inf if diff < mg else math.inf)
        p_excl = _norm_cdf(z_stat)
        margin_tests.append(
            {
                "margin": float(mg),
                "is_primary_margin": abs(mg - primary_margin) < 1e-12,
                "z_stat": float(z_stat),
                "p_one_sided_excl": float(p_excl),
            }
        )

    return {
        "n": int(yy.size),
        "n_pos": int(m),
        "n_neg": int(n),
        "auroc_s0": float(auc0),
        "auroc_s1": float(auc1),
        "D_point": float(diff),
        "se_auroc_s0": float(math.sqrt(var_auc0)),
        "se_auroc_s1": float(math.sqrt(var_auc1)),
        "corr_auroc_s0_s1": float(corr),
        "se_diff": float(se_diff),
        "ci95_two_sided": [float(diff - z95_two * se_diff), float(diff + z95_two * se_diff)],
        "onesided_95_upper": float(diff + z95_one * se_diff),
        "p_two_sided_vs_zero": float(2.0 * _norm_cdf(-abs(diff) / se_diff)) if se_diff > 0 else 1.0,
        "p_one_sided_excl_0_025": float(
            _norm_cdf((diff - primary_margin) / se_diff) if se_diff > 0 else 0.0
        ),
        "margin_tests": margin_tests,
    }


def main() -> int:
    q_ev = json.loads(
        (ROOT / "experiments/context_transfer/artifacts/eval_test_last_token.json").read_text(
            encoding="utf-8"
        )
    )
    q_l23 = json.loads(
        (ROOT / "experiments/context_transfer/artifacts/eval_test_last_token_L23.json").read_text(
            encoding="utf-8"
        )
    )
    m_ev = json.loads(
        (ROOT / "experiments/context_transfer_mistral/artifacts/eval_test_last_token.json").read_text(
            encoding="utf-8"
        )
    )
    m_l29 = json.loads(
        (
            ROOT / "experiments/context_transfer_mistral/artifacts/eval_test_last_token_L29.json"
        ).read_text(encoding="utf-8")
    )

    q_pi = q_ev["per_item"]
    m_pi = m_ev["per_item"]
    q_rep = select_cluster_representative_indices(q_pi["question_ids"], q_pi["cluster_ids"])
    m_rep = select_cluster_representative_indices(m_pi["question_ids"], m_pi["cluster_ids"])
    assert q_rep == m_rep

    # Cross-check exact equality with metrics.binary_auroc
    qy1 = np.asarray(q_pi["y1"], dtype=np.int64)[q_rep]
    qs0 = np.asarray(q_pi["s0"], dtype=np.float64)[q_rep]
    qs1 = np.asarray(q_pi["s1"], dtype=np.float64)[q_rep]
    qe0 = np.asarray(q_pi["ent0"], dtype=np.float64)[q_rep]
    qe1 = np.asarray(q_pi["ent1"], dtype=np.float64)[q_rep]

    my1 = np.asarray(m_pi["y1"], dtype=np.int64)[m_rep]
    ms0 = np.asarray(m_pi["s0"], dtype=np.float64)[m_rep]
    ms1 = np.asarray(m_pi["s1"], dtype=np.float64)[m_rep]
    me0 = np.asarray(m_pi["ent0"], dtype=np.float64)[m_rep]
    me1 = np.asarray(m_pi["ent1"], dtype=np.float64)[m_rep]

    # Non-truncated subsets for sensitivity cross-check
    q_decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads(
            (ROOT / "experiments/context_transfer/artifacts/test/graded_decisions.json").read_text(
                encoding="utf-8"
            )
        )
    }
    m_decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads(
            (
                ROOT / "experiments/context_transfer_mistral/artifacts/test/graded_decisions.json"
            ).read_text(encoding="utf-8")
        )
    }
    q_nontr_idx = [
        i
        for i in q_rep
        if not q_decs[(str(q_pi["question_ids"][i]), "C0")]["truncated"]
        and not q_decs[(str(q_pi["question_ids"][i]), "C2")]["truncated"]
    ]
    m_nontr_idx = [
        i
        for i in m_rep
        if not m_decs[(str(m_pi["question_ids"][i]), "C0")]["truncated"]
        and not m_decs[(str(m_pi["question_ids"][i]), "C2")]["truncated"]
    ]

    comparisons = {
        "qwen_L26_primary_cr829": paired_delong_difference(qy1, qs0, qs1),
        "qwen_L23_sens_cr829": paired_delong_difference(
            np.asarray(q_l23["per_item"]["y1"], dtype=np.int64)[q_rep],
            np.asarray(q_l23["per_item"]["s0"], dtype=np.float64)[q_rep],
            np.asarray(q_l23["per_item"]["s1"], dtype=np.float64)[q_rep],
        ),
        "qwen_entropy_cr829": paired_delong_difference(qy1, qe0, qe1),
        "qwen_L26_neither_truncated_cr": paired_delong_difference(
            np.asarray(q_pi["y1"], dtype=np.int64)[q_nontr_idx],
            np.asarray(q_pi["s0"], dtype=np.float64)[q_nontr_idx],
            np.asarray(q_pi["s1"], dtype=np.float64)[q_nontr_idx],
        ),
        "mistral_L19_primary_cr829": paired_delong_difference(my1, ms0, ms1),
        "mistral_L29_sens_cr829": paired_delong_difference(
            np.asarray(m_l29["per_item"]["y1"], dtype=np.int64)[m_rep],
            np.asarray(m_l29["per_item"]["s0"], dtype=np.float64)[m_rep],
            np.asarray(m_l29["per_item"]["s1"], dtype=np.float64)[m_rep],
        ),
        "mistral_entropy_cr829": paired_delong_difference(my1, me0, me1),
        "mistral_L19_neither_truncated_cr": paired_delong_difference(
            np.asarray(m_pi["y1"], dtype=np.int64)[m_nontr_idx],
            np.asarray(m_pi["s0"], dtype=np.float64)[m_nontr_idx],
            np.asarray(m_pi["s1"], dtype=np.float64)[m_nontr_idx],
        ),
    }

    # Include exploratory target-trained C2 probe refit vs frozen s0
    from src.config import load_experiment_config  # noqa: E402
    from src.metrics import paired_bootstrap_metrics  # noqa: E402
    from src.probes import LinearProbeWithLogits  # noqa: E402
    from experiments.context_transfer_mistral.scripts.run_posthoc_sensitivity_analyses import (  # noqa: E402
        _load_pooled_matrix,
    )

    def _fit_target_scores(cfg_rel: str, layer: int, c_val: float, test_qids: list[str], rep_idx: list[int]) -> np.ndarray:
        cfg = load_experiment_config(ROOT / cfg_rel)
        art_dir = ROOT / cfg.artifacts_dir
        cal_decs = {
            str(d["question_id"]): int(d["label"])
            for d in json.loads((art_dir / "calibration/graded_decisions.json").read_text(encoding="utf-8"))
            if str(d["condition"]) == "C2"
        }
        cal_qids = sorted(cal_decs.keys())
        cal_y = np.asarray([cal_decs[q] for q in cal_qids], dtype=np.int64)
        X_cal = _load_pooled_matrix(art_dir / "calibration/pooled_chunks", cal_qids, "C2", layer)
        X_test = _load_pooled_matrix(art_dir / "test/pooled_chunks", test_qids, "C2", layer)
        probe = LinearProbeWithLogits(
            C=c_val,
            class_weight=cfg.probe.class_weight,
            standardize=cfg.probe.standardize,
            max_iter=cfg.probe.max_iter,
            solver=cfg.probe.solver,
            seed=cfg.probe.seed,
        ).fit(X_cal, cal_y)
        return probe.score_logits(X_test)[rep_idx]

    q_tgt_scores = _fit_target_scores(
        "experiments/context_transfer/configs/experiment_tierB.yaml",
        26,
        0.001,
        [str(x) for x in q_pi["question_ids"]],
        q_rep,
    )
    m_tgt_l19 = _fit_target_scores(
        "experiments/context_transfer_mistral/configs/experiment_mistral.yaml",
        19,
        0.001,
        [str(x) for x in m_pi["question_ids"]],
        m_rep,
    )
    m_tgt_l29 = _fit_target_scores(
        "experiments/context_transfer_mistral/configs/experiment_mistral.yaml",
        29,
        0.0001,
        [str(x) for x in m_pi["question_ids"]],
        m_rep,
    )
    comparisons["qwen_target_refit_L26_vs_s0_cr829"] = paired_delong_difference(
        qy1, qs0, q_tgt_scores
    )
    comparisons["mistral_target_refit_L19_vs_s0_cr829"] = paired_delong_difference(
        my1, ms0, m_tgt_l19
    )
    comparisons["mistral_target_refit_L29_vs_s0_cr829"] = paired_delong_difference(
        my1, ms0, m_tgt_l29
    )

    # Also record locked-seed paired bootstrap CIs for Qwen First-Token Entropy (for exact Table 1 reporting)
    qy0 = np.asarray(q_pi["y0"], dtype=np.int64)[q_rep]
    q_ent_boot = paired_bootstrap_metrics(
        qy0,
        qe0,
        qy1,
        qe1,
        threshold=2.550583244066455,
        cluster_ids=None,
        n_bootstrap=5000,
        seed=1729,
    )

    assert abs(comparisons["qwen_L26_primary_cr829"]["auroc_s0"] - (binary_auroc(qy1, qs0) or 0.0)) < 1e-12
    assert abs(comparisons["qwen_L26_primary_cr829"]["auroc_s1"] - (binary_auroc(qy1, qs1) or 0.0)) < 1e-12
    assert abs(comparisons["mistral_L19_primary_cr829"]["auroc_s0"] - (binary_auroc(my1, ms0) or 0.0)) < 1e-12
    assert abs(comparisons["mistral_L19_primary_cr829"]["auroc_s1"] - (binary_auroc(my1, ms1) or 0.0)) < 1e-12

    payload = {
        "schema": "warrant_paired_delong_crosscheck_v1",
        "purpose": (
            "Independent analytical paired DeLong (1988) cross-check of D = AUROC(s1, y1) - AUROC(s0, y1) "
            "evaluated strictly on CR_829 cluster representatives, alongside locked 5,000-draw paired bootstrap inference."
        ),
        "comparisons": comparisons,
        "qwen_first_token_entropy_cr829_bootstrap": q_ent_boot.intervals,
    }
    out_path = ROOT / "experiments/context_transfer_mistral/reports/paired_delong_crosscheck.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out_path}")
    for name, res in comparisons.items():
        print(
            f"  {name:36s}: D={res['D_point']:+.6f} SE={res['se_diff']:.6f} "
            f"CI95=[{res['ci95_two_sided'][0]:+.6f}, {res['ci95_two_sided'][1]:+.6f}] "
            f"up95={res['onesided_95_upper']:+.6f} p_excl(0.025)={res['p_one_sided_excl_0_025']:.3e}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
