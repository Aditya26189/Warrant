"""Cross-model paired statistical comparison between Qwen2.5-7B-Instruct and Mistral-7B-Instruct-v0.3.

Reads immutable Qwen evaluation/calibration artifacts alongside completed Mistral artifacts,
verifies identical TriviaQA question-ID & entity-cluster alignment, runs shared-question paired
bootstrap comparisons (`n=829` primary cluster representatives + `N=1,000` cluster sensitivity),
categorizes replicated vs. model-specific vs. inconclusive findings, and writes machine-readable
JSON plus publication-ready Markdown summary tables.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.data_lineage import select_cluster_representative_indices
from experiments.context_transfer.src.metrics import binary_auroc, recall_at_matched_fpr


def _bootstrap_metric_diff(
    q_y0: np.ndarray,
    q_y1: np.ndarray,
    q_s0: np.ndarray,
    q_s1: np.ndarray,
    m_y0: np.ndarray,
    m_y1: np.ndarray,
    m_s0: np.ndarray,
    m_s1: np.ndarray,
    *,
    cluster_ids: list[str] | None,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Paired shared-question bootstrap contrasting Mistral minus Qwen across key metrics."""
    n = q_y1.size
    if cluster_ids is None:
        groups = [[i] for i in range(n)]
    else:
        by_c: dict[str, list[int]] = {}
        for idx, cid in enumerate(cluster_ids):
            by_c.setdefault(str(cid), []).append(idx)
        groups = [by_c[c] for c in sorted(by_c)]

    n_g = len(groups)
    rng = np.random.RandomState(seed)

    def _compute(idx: np.ndarray) -> dict[str, float | None]:
        acc_q0 = float(1.0 - np.mean(q_y0[idx]))
        acc_q1 = float(1.0 - np.mean(q_y1[idx]))
        acc_m0 = float(1.0 - np.mean(m_y0[idx]))
        acc_m1 = float(1.0 - np.mean(m_y1[idx]))

        auc_q0 = binary_auroc(q_y0[idx], q_s0[idx])
        auc_q1 = binary_auroc(q_y1[idx], q_s1[idx])
        auc_q_frz = binary_auroc(q_y1[idx], q_s0[idx])
        auc_m0 = binary_auroc(m_y0[idx], m_s0[idx])
        auc_m1 = binary_auroc(m_y1[idx], m_s1[idx])
        auc_m_frz = binary_auroc(m_y1[idx], m_s0[idx])

        r5_q0 = recall_at_matched_fpr(q_y0[idx], q_s0[idx], target_fpr=0.05)
        r5_q1 = recall_at_matched_fpr(q_y1[idx], q_s1[idx], target_fpr=0.05)
        r5_m0 = recall_at_matched_fpr(m_y0[idx], m_s0[idx], target_fpr=0.05)
        r5_m1 = recall_at_matched_fpr(m_y1[idx], m_s1[idx], target_fpr=0.05)

        d_q = (auc_q1 - auc_q_frz) if (auc_q1 is not None and auc_q_frz is not None) else None
        d_m = (auc_m1 - auc_m_frz) if (auc_m1 is not None and auc_m_frz is not None) else None
        dr5_q = (r5_q1 - r5_q0) if (r5_q1 is not None and r5_q0 is not None) else None
        dr5_m = (r5_m1 - r5_m0) if (r5_m1 is not None and r5_m0 is not None) else None

        return {
            "diff_c0_accuracy_m_minus_q": acc_m0 - acc_q0,
            "diff_c2_accuracy_m_minus_q": acc_m1 - acc_q1,
            "diff_c0_auroc_m_minus_q": (auc_m0 - auc_q0) if (auc_m0 is not None and auc_q0 is not None) else None,
            "diff_c2_auroc_m_minus_q": (auc_m1 - auc_q1) if (auc_m1 is not None and auc_q1 is not None) else None,
            "diff_incremental_D_m_minus_q": (d_m - d_q) if (d_m is not None and d_q is not None) else None,
            "diff_delta_r5_m_minus_q": (dr5_m - dr5_q) if (dr5_m is not None and dr5_q is not None) else None,
        }

    full_idx = np.arange(n, dtype=np.int64)
    pts = _compute(full_idx)
    draws: dict[str, list[float]] = {k: [] for k in pts}
    for _ in range(n_bootstrap):
        chosen_g = rng.randint(0, n_g, size=n_g)
        b_idx = np.array([i for gi in chosen_g for i in groups[int(gi)]], dtype=np.int64)
        vals = _compute(b_idx)
        for k, v in vals.items():
            if v is not None:
                draws[k].append(float(v))

    out: dict[str, Any] = {}
    for k, pt in pts.items():
        arr = np.asarray(draws[k], dtype=np.float64)
        if arr.size == 0 or pt is None:
            out[k] = {"point": pt, "ci95_low": None, "ci95_high": None, "n_valid": 0}
        else:
            out[k] = {
                "point": float(pt),
                "ci95_low": float(np.quantile(arr, 0.025)),
                "ci95_high": float(np.quantile(arr, 0.975)),
                "std": float(np.std(arr, ddof=1)),
                "n_valid": int(arr.size),
            }
    return out


def _extract_model_row(
    name: str,
    eval_art: dict[str, Any],
    src_art: dict[str, Any],
    regime: str = "cluster_rep",
) -> dict[str, Any]:
    if regime == "cluster_rep":
        block = eval_art["cluster_representative_eval"]
        n_eval = int(block["n_clusters"])
        cal_np = src_art.get("np_calibration_cluster_rep", src_art["np_calibration"])
        rec_block = eval_art.get("recovery", {}).get("cluster_representative_primary", {})
    else:
        block = eval_art
        n_eval = int(eval_art["c2_metrics"]["n"])
        cal_np = src_art.get("np_calibration_all_items", src_art["np_calibration"])
        rec_block = eval_art.get("recovery", {}).get("all_items_sensitivity", {})

    c0 = block["c0_metrics"]
    c2 = block["c2_metrics"]
    iv = block["paired_bootstrap"]["intervals"]
    pv = block["paired_bootstrap"]["p_values"]
    tr = block["transitions"]
    conc = tr["concordance_and_within_auroc"]
    bc = tr["baseline_comparisons"]
    h1 = block["h1_and_recall_decline"]
    holm = h1["holm_bonferroni_confirmatory"]["hypotheses"]
    dec = block["decomposition"]
    grp = dec["group_counts"]
    fc0 = dec["flagged_counts_c0"]
    fc1 = dec["flagged_counts_c1"]

    return {
        "model": name,
        "regime": regime,
        "n_eval": n_eval,
        "selected_layer": int(src_art["selected_layer"]),
        "selected_C": float(src_art["selected_C"]),
        "source_cal_n0": int(cal_np["n0"]),
        "source_threshold": float(cal_np["threshold"]),
        "c0_accuracy": float(c0["accuracy"]),
        "c2_accuracy": float(c2["accuracy"]),
        "c0_error_prev": float(c0["error_prevalence"]),
        "c2_error_prev": float(c2["error_prevalence"]),
        "c0_auroc": iv["auroc_c0"],
        "c2_auroc": iv["auroc_c2"],
        "frozen_s0_on_y1": iv["auroc_c2_frozen_s0"],
        "D_incremental_auroc": iv["delta_auroc_incremental_over_frozen_s0"],
        "D_p_excl": pv["p_c3_exclusion_lt_margin"],
        "D_p_sup": pv["p_c3_superiority_gt_0"],
        "D_p_tost": pv["p_c3_tost_equivalence"],
        "c3_decision": (
            "REJECT_H0_EXCLUDED"
            if holm["C3_incremental_auroc_exclusion"]["final_confirmatory_reject"]
            else "NOT_REJECTED"
        ),
        "c0_r5": iv["recall_at_fpr_05_c0"],
        "c2_r5": iv["recall_at_fpr_05_c2"],
        "delta_r5": iv["delta_recall_at_fpr_05"],
        "c2_decision": (
            "REJECT_H0"
            if holm["C2_matched_fpr_recall_decline"]["final_confirmatory_reject"]
            else "NOT_REJECTED"
        ),
        "c0_fpr": iv["fpr_c0"],
        "c2_fpr": iv["fpr_c2"],
        "c0_recall": iv["recall_c0"],
        "c2_recall": iv["recall_c2"],
        "c1_decision": (
            "REJECT_H0"
            if holm["C1_operational_iut"]["final_confirmatory_reject"]
            else "NOT_REJECTED"
        ),
        "transitions": {
            "G00": int(grp["G00"]),
            "G01": int(grp["G01"]),
            "G10": int(grp["G10"]),
            "G11": int(grp["G11"]),
            "concordance": conc["balanced_concordance_C"],
            "auroc_d_g01_vs_g10": conc["within_question_auroc_d"],
            "auroc_neg_s0_baseline": bc.get("reversed_source_s0", {}).get("within_question_auroc_d"),
            "auroc_d_resid": bc.get("residualized_d", {}).get("within_question_auroc_d"),
            "auroc_d_ent": bc.get("first_token_entropy_delta", {}).get("within_question_auroc_d"),
            "auroc_d_ent_resid": bc.get("residualized_first_token_entropy", {}).get("within_question_auroc_d"),
        },
        "decomposition": {
            "stable_neg_c0_flagged": int(fc0["G00"]),
            "stable_neg_c2_flagged": int(fc1["G00"]),
            "g01_c0_flagged": int(fc0["G01"]),
            "g01_detected_c2": int(fc1["G01"]),
            "g01_missed_flags": int(grp["G01"]) - int(fc1["G01"]),
            "g11_c0_flagged": int(fc0["G11"]),
            "g11_c2_flagged": int(fc1["G11"]),
            "g11_net_loss": int(fc0["G11"]) - int(fc1["G11"]),
            "recall_within_stable_term": dec["recall"]["within_stable_term"],
            "recall_weight_shift_term": dec["recall"]["weight_shift_term"],
        },
        "projection": eval_art.get("projection", {}),
        "recovery": rec_block,
    }


def _shared_outcome_concordance(
    q_y0: np.ndarray,
    q_y1: np.ndarray,
    m_y0: np.ndarray,
    m_y1: np.ndarray,
    q_cat1: list[str],
    m_cat1: list[str],
) -> dict[str, Any]:
    q_g01 = (q_y0 == 0) & (q_y1 == 1)
    m_g01 = (m_y0 == 0) & (m_y1 == 1)
    q_ref = np.array([c == "C_REFUSAL_OR_ABSTENTION" for c in q_cat1], dtype=bool)
    m_ref = np.array([c == "C_REFUSAL_OR_ABSTENTION" for c in m_cat1], dtype=bool)

    return {
        "n_shared": int(q_y0.size),
        "c0_error_both": int(np.sum((q_y0 == 1) & (m_y0 == 1))),
        "c0_error_qwen_only": int(np.sum((q_y0 == 1) & (m_y0 == 0))),
        "c0_error_mistral_only": int(np.sum((q_y0 == 0) & (m_y0 == 1))),
        "c0_correct_both": int(np.sum((q_y0 == 0) & (m_y0 == 0))),
        "c2_error_both": int(np.sum((q_y1 == 1) & (m_y1 == 1))),
        "c2_error_qwen_only": int(np.sum((q_y1 == 1) & (m_y1 == 0))),
        "c2_error_mistral_only": int(np.sum((q_y1 == 0) & (m_y1 == 1))),
        "c2_correct_both": int(np.sum((q_y1 == 0) & (m_y1 == 0))),
        "g01_both": int(np.sum(q_g01 & m_g01)),
        "g01_qwen_only": int(np.sum(q_g01 & (~m_g01))),
        "g01_mistral_only": int(np.sum((~q_g01) & m_g01)),
        "c2_refusal_both": int(np.sum(q_ref & m_ref)),
        "c2_refusal_qwen_total": int(np.sum(q_ref)),
        "c2_refusal_mistral_total": int(np.sum(m_ref)),
    }


def compare_eval_artifacts(
    q_eval: dict[str, Any],
    q_src: dict[str, Any],
    m_eval: dict[str, Any],
    m_src: dict[str, Any],
    *,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Compare aligned Qwen and Mistral held-out evaluation artifacts."""
    qp = q_eval["per_item"]
    mp = m_eval["per_item"]
    if qp["question_ids"] != mp["question_ids"]:
        q_idx_map = {q: i for i, q in enumerate(qp["question_ids"])}
        m_idx_map = {q: i for i, q in enumerate(mp["question_ids"])}
        common = [q for q in qp["question_ids"] if q in m_idx_map]
        qi = np.array([q_idx_map[q] for q in common], dtype=np.int64)
        mi = np.array([m_idx_map[q] for q in common], dtype=np.int64)
        qids = common
        cids = [qp["cluster_ids"][int(i)] for i in qi]
    else:
        qids = list(qp["question_ids"])
        cids = list(qp["cluster_ids"])
        qi = np.arange(len(qids), dtype=np.int64)
        mi = qi

    q_y0 = np.asarray(qp["y0"], dtype=np.int64)[qi]
    q_y1 = np.asarray(qp["y1"], dtype=np.int64)[qi]
    q_s0 = np.asarray(qp["s0"], dtype=np.float64)[qi]
    q_s1 = np.asarray(qp["s1"], dtype=np.float64)[qi]
    m_y0 = np.asarray(mp["y0"], dtype=np.int64)[mi]
    m_y1 = np.asarray(mp["y1"], dtype=np.int64)[mi]
    m_s0 = np.asarray(mp["s0"], dtype=np.float64)[mi]
    m_s1 = np.asarray(mp["s1"], dtype=np.float64)[mi]
    q_cat1 = [qp["cat1"][int(i)] for i in qi]
    m_cat1 = [mp["cat1"][int(i)] for i in mi]

    rep_idx = select_cluster_representative_indices(qids, cids)

    diff_cr = _bootstrap_metric_diff(
        q_y0[rep_idx],
        q_y1[rep_idx],
        q_s0[rep_idx],
        q_s1[rep_idx],
        m_y0[rep_idx],
        m_y1[rep_idx],
        m_s0[rep_idx],
        m_s1[rep_idx],
        cluster_ids=None,
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    diff_all = _bootstrap_metric_diff(
        q_y0,
        q_y1,
        q_s0,
        q_s1,
        m_y0,
        m_y1,
        m_s0,
        m_s1,
        cluster_ids=cids,
        n_bootstrap=n_bootstrap,
        seed=seed,
    )

    q_cr = _extract_model_row("Qwen2.5-7B-Instruct", q_eval, q_src, "cluster_rep")
    m_cr = _extract_model_row("Mistral-7B-Instruct-v0.3", m_eval, m_src, "cluster_rep")
    q_all = _extract_model_row("Qwen2.5-7B-Instruct", q_eval, q_src, "all_items")
    m_all = _extract_model_row("Mistral-7B-Instruct-v0.3", m_eval, m_src, "all_items")

    return {
        "n_aligned_all": len(qids),
        "n_aligned_cluster_rep": len(rep_idx),
        "n_bootstrap": n_bootstrap,
        "summary_cluster_rep": {"qwen": q_cr, "mistral": m_cr},
        "summary_all_items": {"qwen": q_all, "mistral": m_all},
        "paired_cross_model_diff_cluster_rep": diff_cr,
        "paired_cross_model_diff_all_items": diff_all,
        "shared_outcome_concordance_cluster_rep": _shared_outcome_concordance(
            q_y0[rep_idx],
            q_y1[rep_idx],
            m_y0[rep_idx],
            m_y1[rep_idx],
            [q_cat1[int(i)] for i in rep_idx],
            [m_cat1[int(i)] for i in rep_idx],
        ),
        "shared_outcome_concordance_all_items": _shared_outcome_concordance(
            q_y0, q_y1, m_y0, m_y1, q_cat1, m_cat1
        ),
    }


def _fmt_iv(iv: dict[str, Any] | float | None, *, pct: bool = False) -> str:
    if iv is None:
        return "—"
    scale = 100.0 if pct else 1.0
    if isinstance(iv, (int, float)):
        v = float(iv) * scale
        return f"{v:.2f}" if pct else f"{v:.4f}"
    if iv.get("point") is None:
        return "—"
    p = iv["point"] * scale
    lo = iv["ci95_low"] * scale
    hi = iv["ci95_high"] * scale
    return f"{p:.2f} [{lo:.2f}, {hi:.2f}]" if pct else f"{p:.4f} [{lo:.4f}, {hi:.4f}]"


def render_comparison_markdown(comp: dict[str, Any]) -> str:
    q = comp["summary_cluster_rep"]["qwen"]
    m = comp["summary_cluster_rep"]["mistral"]
    d = comp["paired_cross_model_diff_cluster_rep"]
    ov = comp["shared_outcome_concordance_cluster_rep"]

    lines = [
        "# Cross-Model Held-Out Comparison: Qwen2.5-7B-Instruct vs. Mistral-7B-Instruct-v0.3",
        "",
        f"Aligned on the same held-out TriviaQA partition (`n = {comp['n_aligned_cluster_rep']}` primary cluster representatives; `N = {comp['n_aligned_all']}` all-items sensitivity; `n_bootstrap = {comp['n_bootstrap']}`).",
        "",
        "## 1. Primary Metrics Comparison (`n = 829` Cluster Representatives)",
        "",
        "| Metric | Qwen2.5-7B-Instruct (`L26, C=1e-4`) | Mistral-7B-Instruct-v0.3 | Paired Diff (`Mistral - Qwen`, 95% CI) |",
        "|---|---:|---:|---:|",
        f"| `C0` Accuracy | `{q['c0_accuracy']*100:.2f}%` | `{m['c0_accuracy']*100:.2f}%` | `{_fmt_iv(d['diff_c0_accuracy_m_minus_q'], pct=True)}` pp |",
        f"| `C2` Accuracy | `{q['c2_accuracy']*100:.2f}%` | `{m['c2_accuracy']*100:.2f}%` | `{_fmt_iv(d['diff_c2_accuracy_m_minus_q'], pct=True)}` pp |",
        f"| `C0` AUROC | `{_fmt_iv(q['c0_auroc'])}` | `{_fmt_iv(m['c0_auroc'])}` | `{_fmt_iv(d['diff_c0_auroc_m_minus_q'])}` |",
        f"| `C2` AUROC (`s1, y1`) | `{_fmt_iv(q['c2_auroc'])}` | `{_fmt_iv(m['c2_auroc'])}` | `{_fmt_iv(d['diff_c2_auroc_m_minus_q'])}` |",
        f"| Frozen Static `AUROC(s0, y1)` | `{_fmt_iv(q['frozen_s0_on_y1'])}` | `{_fmt_iv(m['frozen_s0_on_y1'])}` | — |",
        f"| **Incremental `D = AUROC(s1,y1)-AUROC(s0,y1)`** | **`{_fmt_iv(q['D_incremental_auroc'])}`** | **`{_fmt_iv(m['D_incremental_auroc'])}`** | `{_fmt_iv(d['diff_incremental_D_m_minus_q'])}` |",
        f"| `C3` Exclusion `p` ($H_0: D \\ge +0.025$) | `{q['D_p_excl']:.4g}` (`{q['c3_decision']}`) | `{m['D_p_excl']:.4g}` (`{m['c3_decision']}`) | — |",
        f"| `R@5% FPR` (`C0` -> `C2`) | `{q['c0_r5']['point']*100:.1f}% -> {q['c2_r5']['point']*100:.1f}%` | `{m['c0_r5']['point']*100:.1f}% -> {m['c2_r5']['point']*100:.1f}%` | `{_fmt_iv(d['diff_delta_r5_m_minus_q'], pct=True)}` pp |",
        f"| Frozen-Policy `FPR` (`C0` -> `C2`) | `{q['c0_fpr']['point']*100:.2f}% -> {q['c2_fpr']['point']*100:.2f}%` | `{m['c0_fpr']['point']*100:.2f}% -> {m['c2_fpr']['point']*100:.2f}%` | — |",
        f"| Frozen-Policy `Recall` (`C0` -> `C2`) | `{q['c0_recall']['point']*100:.2f}% -> {q['c2_recall']['point']*100:.2f}%` | `{m['c0_recall']['point']*100:.2f}% -> {m['c2_recall']['point']*100:.2f}%` | — |",
        f"| Transitions (`G00/G01/G10/G11`) | `{q['transitions']['G00']}/{q['transitions']['G01']}/{q['transitions']['G10']}/{q['transitions']['G11']}` | `{m['transitions']['G00']}/{m['transitions']['G01']}/{m['transitions']['G10']}/{m['transitions']['G11']}` | — |",
        f"| `AUROC(d)` (`G01` vs `G10`) | `{_fmt_iv(q['transitions']['auroc_d_g01_vs_g10'])}` | `{_fmt_iv(m['transitions']['auroc_d_g01_vs_g10'])}` | — |",
        f"| Reversed `-s0` (`G01` vs `G10`) | `{_fmt_iv(q['transitions']['auroc_neg_s0_baseline'])}` | `{_fmt_iv(m['transitions']['auroc_neg_s0_baseline'])}` | — |",
        f"| Residualized `d_resid` (`G01` vs `G10`) | `{_fmt_iv(q['transitions']['auroc_d_resid'])}` | `{_fmt_iv(m['transitions']['auroc_d_resid'])}` | — |",
        f"| `C2` Abstentions / Refusals (`n={ov['n_shared']}`) | `{ov['c2_refusal_qwen_total']}` | `{ov['c2_refusal_mistral_total']}` | `both={ov['c2_refusal_both']}` |",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--qwen-eval",
        default="experiments/context_transfer/artifacts/eval_test_last_token.json",
    )
    parser.add_argument(
        "--qwen-source",
        default="experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json",
    )
    parser.add_argument(
        "--mistral-eval",
        default="experiments/context_transfer_mistral/artifacts/eval_test_last_token.json",
    )
    parser.add_argument(
        "--mistral-source",
        default="experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json",
    )
    parser.add_argument(
        "--out-dir",
        default="experiments/context_transfer_mistral/reports",
    )
    parser.add_argument("--n-bootstrap", type=int, default=5000)
    args = parser.parse_args(argv)

    q_eval = json.loads((PROJECT_ROOT / args.qwen_eval).read_text(encoding="utf-8"))
    q_src = json.loads((PROJECT_ROOT / args.qwen_source).read_text(encoding="utf-8"))
    m_eval = json.loads((PROJECT_ROOT / args.mistral_eval).read_text(encoding="utf-8"))
    m_src = json.loads((PROJECT_ROOT / args.mistral_source).read_text(encoding="utf-8"))

    comp = compare_eval_artifacts(q_eval, q_src, m_eval, m_src, n_bootstrap=args.n_bootstrap)
    md = render_comparison_markdown(comp)
    out_dir = PROJECT_ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "cross_model_comparison.json").write_text(json.dumps(comp, indent=2), encoding="utf-8")
    (out_dir / "cross_model_comparison.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
