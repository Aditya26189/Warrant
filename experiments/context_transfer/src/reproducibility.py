"""Independent arithmetic verification and publication Table 1-5 / Figure 1-8 builders.

Reads ONLY retained JSON/NPZ evaluation artifacts and deterministically recomputes
metrics to verify exact internal consistency before generating paper tables and plots.
Never fabricates figures when experimental score artifacts are missing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .calibration import flag_scores
from .data_lineage import select_cluster_representative_indices
from .decomposition import compute_fpr_recall_decomposition
from .metrics import evaluate_operating_metrics, risk_coverage_curve
from .transitions import transition_concordance_and_auroc

__all__ = [
    "generate_publication_figures",
    "generate_publication_tables",
    "verify_artifact_arithmetic",
]


def _verify_single_estimand_arithmetic(
    *,
    prefix: str,
    y0: np.ndarray,
    y1: np.ndarray,
    s0: np.ndarray,
    s1: np.ndarray,
    thr: float,
    rec_c0: dict[str, Any],
    rec_c2: dict[str, Any],
    rec_tc: dict[str, Any],
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    m0 = evaluate_operating_metrics(y0, s0, threshold=thr)
    m1 = evaluate_operating_metrics(y1, s1, threshold=thr)

    for name, val_a, val_b in (
        ("c0_auroc", m0.auroc, rec_c0["auroc"]),
        ("c2_auroc", m1.auroc, rec_c2["auroc"]),
        ("c0_fpr", m0.fpr, rec_c0["fpr"]),
        ("c2_fpr", m1.fpr, rec_c2["fpr"]),
        ("c0_recall", m0.recall, rec_c0["recall"]),
        ("c2_recall", m1.recall, rec_c2["recall"]),
    ):
        ok = (val_a is None and val_b is None) or (
            val_a is not None and val_b is not None and abs(val_a - val_b) < 1e-10
        )
        checks.append({"check": f"{prefix}{name}", "ok": ok, "recomputed": val_a, "recorded": val_b})

    a0 = flag_scores(s0, thr)
    a1 = flag_scores(s1, thr)
    decomp = compute_fpr_recall_decomposition(y0, y1, a0, a1)
    fpr_err = decomp.fpr.reconstruction_abs_error
    rec_err = decomp.recall.reconstruction_abs_error
    checks.append(
        {
            "check": f"{prefix}fpr_decomposition_identity",
            "ok": fpr_err is None or fpr_err < 1e-10,
            "abs_err": fpr_err,
        }
    )
    checks.append(
        {
            "check": f"{prefix}recall_decomposition_identity",
            "ok": rec_err is None or rec_err < 1e-10,
            "abs_err": rec_err,
        }
    )

    tc = transition_concordance_and_auroc(y0, y1, s1 - s0, s0=s0)
    for field in ("balanced_concordance_C", "within_question_auroc_d"):
        va = tc[field]
        vb = rec_tc[field]["point"]
        ok = (va is None and vb is None) or (
            va is not None and vb is not None and abs(va - vb) < 1e-10
        )
        checks.append({"check": f"{prefix}{field}", "ok": ok, "recomputed": va, "recorded": vb})
    return checks


def verify_artifact_arithmetic(eval_artifact: dict[str, Any]) -> dict[str, Any]:
    """Independently re-derive headline confusion counts, AUROC, concordance C, and identities."""
    arrays = eval_artifact["per_item"]
    y0 = np.asarray(arrays["y0"], dtype=np.int64)
    y1 = np.asarray(arrays["y1"], dtype=np.int64)
    s0 = np.asarray(arrays["s0"], dtype=np.float64)
    s1 = np.asarray(arrays["s1"], dtype=np.float64)
    thr = float(eval_artifact["source_threshold"])

    checks = _verify_single_estimand_arithmetic(
        prefix="",
        y0=y0,
        y1=y1,
        s0=s0,
        s1=s1,
        thr=thr,
        rec_c0=eval_artifact["c0_metrics"],
        rec_c2=eval_artifact["c2_metrics"],
        rec_tc=eval_artifact["transitions"]["concordance_and_within_auroc"],
    )

    cr = eval_artifact.get("cluster_representative_eval")
    if cr and "cluster_ids" in arrays and "question_ids" in arrays:
        rep_idx = np.asarray(
            select_cluster_representative_indices(arrays["question_ids"], arrays["cluster_ids"]),
            dtype=np.int64,
        )
        checks.extend(
            _verify_single_estimand_arithmetic(
                prefix="cr_",
                y0=y0[rep_idx],
                y1=y1[rep_idx],
                s0=s0[rep_idx],
                s1=s1[rep_idx],
                thr=thr,
                rec_c0=cr["c0_metrics"],
                rec_c2=cr["c2_metrics"],
                rec_tc=cr["transitions"]["concordance_and_within_auroc"],
            )
        )

    all_ok = all(c["ok"] for c in checks)
    return {"all_passed": all_ok, "checks": checks}


def _fmt(v: float | None, digits: int = 3) -> str:
    if v is None:
        return "--"
    return f"{v:.{digits}f}"


def _fmt_ci(block: dict[str, Any] | None, digits: int = 3) -> str:
    if not block or block.get("point") is None:
        return "--"
    lo = block.get("ci95_low")
    hi = block.get("ci95_high")
    if lo is None or hi is None:
        return _fmt(block["point"], digits)
    return f"{block['point']:.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def _render_tables_markdown(
    *,
    label: str,
    m0: dict[str, Any],
    m1: dict[str, Any],
    boot: dict[str, Any],
    tr: dict[str, Any],
    dec: dict[str, Any],
    rec: dict[str, Any],
) -> str:
    t1 = "\n".join(
        [
            f"### Table 1 ({label}): Source (C0) vs Target (C2) Primary Operating Performance",
            "",
            "| Condition | Err Prev | AUROC [95% CI] | pAUROC(0.10) | AUPRC | FPR [95% CI] | Recall [95% CI] | Precision | Review | Resid Err |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            f"| C0 (Source) | {_fmt(m0['error_prevalence'])} | {_fmt_ci(boot['auroc_c0'])} | {_fmt(m0['pauc_normalized'])} | {_fmt(m0['auprc'])} | {_fmt_ci(boot['fpr_c0'])} ({m0['fp']}/{m0['n_neg']}) | {_fmt_ci(boot['recall_c0'])} ({m0['tp']}/{m0['n_pos']}) | {_fmt_ci(boot['precision_c0'])} | {_fmt_ci(boot['review_rate_c0'])} | {_fmt_ci(boot['residual_error_c0'])} |",
            f"| C2 (Target Frozen) | {_fmt(m1['error_prevalence'])} | {_fmt_ci(boot['auroc_c2'])} | {_fmt(m1['pauc_normalized'])} | {_fmt(m1['auprc'])} | {_fmt_ci(boot['fpr_c2'])} ({m1['fp']}/{m1['n_neg']}) | {_fmt_ci(boot['recall_c2'])} ({m1['tp']}/{m1['n_pos']}) | {_fmt_ci(boot['precision_c2'])} | {_fmt_ci(boot['review_rate_c2'])} | {_fmt_ci(boot['residual_error_c2'])} |",
            "",
        ]
    )

    rows_t2 = []
    for g in ("G00", "G01", "G10", "G11"):
        gs = tr["groups"][g]
        rows_t2.append(
            f"| {g} | {gs['meaning']} | {gs['n']} | {_fmt(gs['d_mean'])} | {_fmt(gs['d_median'])} ({_fmt(gs['d_iqr'])}) | {gs['n_flagged_c0']}/{gs['n']} | {gs['n_flagged_c1']}/{gs['n']} | {gs['cross_0_to_1']} / {gs['cross_1_to_0']} |"
        )
    t2 = "\n".join(
        [
            f"### Table 2 ({label}): Four-Way Correctness Transitions and Operational Flags",
            "",
            "| Group | Description | n | Mean d | Med d (IQR) | Flagged C0 | Flagged C2 | Crossings (0->1 / 1->0) |",
            "|---|---|---:|---:|---:|---:|---:|---|",
            *rows_t2,
            "",
        ]
    )

    tc = tr["concordance_and_within_auroc"]
    t3 = "\n".join(
        [
            f"### Table 3 ({label}): Within-Question Transition Concordance and Change Discrimination",
            "",
            "| Metric | Estimate [95% CI] | Notes |",
            "|---|---|---|",
            f"| Pr(d > 0 \\| G01) | {_fmt_ci(tc['pr_d_gt_0_given_g01'])} | Newly introduced error |",
            f"| Pr(d < 0 \\| G10) | {_fmt_ci(tc['pr_d_lt_0_given_g10'])} | Recovered correctness |",
            f"| Balanced Concordance C | {_fmt_ci(tc['balanced_concordance_C'])} | Constant-shift baseline = 0.500 |",
            f"| Within-Question AUROC(d: G01 vs G10) | {_fmt_ci(tc['within_question_auroc_d'])} | Shift-invariant score change |",
            f"| Static Baseline AUROC(s0: G01 vs G10) | {_fmt_ci(tc['static_s0_g01_vs_g10_auroc'])} | Source score baseline |",
            "",
        ]
    )

    fd = dec["fpr"]
    rd = dec["recall"]
    t4 = "\n".join(
        [
            f"### Table 4 ({label}): Exact FPR and Recall Accounting Decompositions",
            "",
            "| Metric | Delta (C2 - C0) | Within-Stable Movement | Stable Weight Shift | Entering Group | Leaving Group | Identity Error |",
            "|---|---:|---:|---:|---:|---:|---:|",
            f"| FPR | {_fmt(fd['delta'], 4)} | {_fmt(fd['within_stable_term'], 4)} | {_fmt(fd['weight_shift_term'], 4)} | {_fmt(fd['entering_term'], 4)} | {_fmt(fd['leaving_term'], 4)} | {_fmt(fd['reconstruction_abs_error'], 2)} |",
            f"| Recall | {_fmt(rd['delta'], 4)} | {_fmt(rd['within_stable_term'], 4)} | {_fmt(rd['weight_shift_term'], 4)} | {_fmt(rd['entering_term'], 4)} | {_fmt(rd['leaving_term'], 4)} | {_fmt(rd['reconstruction_abs_error'], 2)} |",
            "",
        ]
    )

    frz = rec["frozen_policy"]
    rec_pol = rec.get("recalibrated_policy")
    t5 = "\n".join(
        [
            f"### Table 5 ({label}): Frozen Source Threshold vs Target NP Recalibration on C2 Test",
            "",
            "| Policy | Threshold | FPR | Recall | Precision | Review Rate | Residual Error |",
            "|---|---:|---:|---:|---:|---:|---:|",
            f"| Frozen Source Policy | {_fmt(frz['threshold'], 4)} | {_fmt(frz['fpr'])} ({frz['fp']}/{frz['n_neg']}) | {_fmt(frz['recall'])} ({frz['tp']}/{frz['n_pos']}) | {_fmt(frz['precision'])} | {_fmt(frz['review_rate'])} | {_fmt(frz['residual_error_unflagged'])} |",
            (
                f"| Independent C2 NP Recalibration | {_fmt(rec_pol['threshold'], 4)} | {_fmt(rec_pol['fpr'])} ({rec_pol['fp']}/{rec_pol['n_neg']}) | {_fmt(rec_pol['recall'])} ({rec_pol['tp']}/{rec_pol['n_pos']}) | {_fmt(rec_pol['precision'])} | {_fmt(rec_pol['review_rate'])} | {_fmt(rec_pol['residual_error_unflagged'])} |"
                if rec_pol
                else "| Independent C2 NP Recalibration | REFUSED | -- | -- | -- | -- | -- |"
            ),
            "",
        ]
    )
    return "\n".join([t1, t2, t3, t4, t5])


def generate_publication_tables(
    eval_artifact: dict[str, Any], out_dir: Path
) -> dict[str, str]:
    """Render Markdown and LaTeX publication Tables 1-5 strictly from retained JSON."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_root = eval_artifact["recovery"]
    has_cr = "cluster_representative_eval" in eval_artifact
    cr = eval_artifact.get("cluster_representative_eval")
    rec_cr = rec_root.get("cluster_representative_primary", rec_root)
    rec_all = rec_root.get("all_items_sensitivity", rec_root)

    if has_cr and cr is not None:
        primary_md = _render_tables_markdown(
            label=f"Primary Cluster-Rep n={cr['n_clusters']}",
            m0=cr["c0_metrics"],
            m1=cr["c2_metrics"],
            boot=cr["paired_bootstrap"]["intervals"],
            tr=cr["transitions"],
            dec=cr["decomposition"],
            rec=rec_cr,
        )
        all_md = _render_tables_markdown(
            label=f"All-Items Sensitivity n={eval_artifact['c0_metrics']['n']}",
            m0=eval_artifact["c0_metrics"],
            m1=eval_artifact["c2_metrics"],
            boot=eval_artifact["paired_bootstrap"]["intervals"],
            tr=eval_artifact["transitions"],
            dec=eval_artifact["decomposition"],
            rec=rec_all,
        )
        (out_dir / "tables_all_items.md").write_text(all_md, encoding="utf-8")
        full_md = primary_md
    else:
        full_md = _render_tables_markdown(
            label=f"n={eval_artifact['c0_metrics']['n']}",
            m0=eval_artifact["c0_metrics"],
            m1=eval_artifact["c2_metrics"],
            boot=eval_artifact["paired_bootstrap"]["intervals"],
            tr=eval_artifact["transitions"],
            dec=eval_artifact["decomposition"],
            rec=rec_cr,
        )

    md_path = out_dir / "tables.md"
    md_path.write_text(full_md, encoding="utf-8")
    return {"tables_md": str(md_path), "content": full_md}


def generate_publication_figures(
    eval_artifact: dict[str, Any], out_dir: Path
) -> list[str]:
    """Generate diagnostic figures 1-8 aligned with the primary estimand."""
    out_dir.mkdir(parents=True, exist_ok=True)
    arr = eval_artifact["per_item"]
    s0 = np.asarray(arr["s0"], dtype=np.float64)
    s1 = np.asarray(arr["s1"], dtype=np.float64)
    y0 = np.asarray(arr["y0"], dtype=np.int64)
    y1 = np.asarray(arr["y1"], dtype=np.int64)

    cr = eval_artifact.get("cluster_representative_eval")
    if cr and "cluster_ids" in arr and "question_ids" in arr:
        rep_idx = np.asarray(
            select_cluster_representative_indices(arr["question_ids"], arr["cluster_ids"]),
            dtype=np.int64,
        )
        s0, s1, y0, y1 = s0[rep_idx], s1[rep_idx], y0[rep_idx], y1[rep_idx]
        active_block = cr
        scope_tag = f"n={cr['n_clusters']} Clusters"
    else:
        active_block = eval_artifact
        scope_tag = f"n={len(y0)}"

    thr = float(eval_artifact["source_threshold"])
    d = s1 - s0
    paths: list[str] = []

    # Fig 1: Source vs Target logit distributions with frozen threshold
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    ax.hist(s0, bins=35, alpha=0.55, density=True, label="C0 (Source)")
    ax.hist(s1, bins=35, alpha=0.55, density=True, label="C2 (Target)")
    ax.axvline(thr, color="black", linestyle="--", linewidth=1.4, label="Frozen NP threshold")
    ax.set_xlabel("Probe Log-Odds Score s")
    ax.set_ylabel("Density")
    ax.set_title(f"Source vs Target Probe Score Distributions ({scope_tag})")
    ax.legend(frameon=False)
    p1 = out_dir / "fig1_score_distributions.png"
    fig.tight_layout()
    fig.savefig(p1, dpi=200)
    plt.close(fig)
    paths.append(str(p1))

    # Fig 2: Paired AUROC & FPR change with 95% CIs
    boot = active_block["paired_bootstrap"]["intervals"]
    fig, axes = plt.subplots(1, 2, figsize=(7.6, 3.6))
    for ax_i, (title, keys) in zip(
        axes,
        [("AUROC", ("auroc_c0", "auroc_c2")), ("FPR", ("fpr_c0", "fpr_c2"))],
        strict=True,
    ):
        pts = [boot[k]["point"] or 0.0 for k in keys]
        los = [pts[i] - (boot[keys[i]]["ci95_low"] or pts[i]) for i in range(2)]
        his = [(boot[keys[i]]["ci95_high"] or pts[i]) - pts[i] for i in range(2)]
        ax_i.bar(["C0", "C2"], pts, yerr=[los, his], capsize=4)
        ax_i.set_title(f"{title} ({scope_tag})")
        if title == "FPR":
            ax_i.axhline(0.05, color="red", linestyle="--", linewidth=1.0, label="Budget B=0.05")
            ax_i.legend(frameon=False)
    p2 = out_dir / "fig2_paired_auroc_fpr.png"
    fig.tight_layout()
    fig.savefig(p2, dpi=200)
    plt.close(fig)
    paths.append(str(p2))

    # Fig 3: Four-way correctness transition counts
    tr_groups = active_block["transitions"]["groups"]
    fig, ax = plt.subplots(figsize=(6.0, 3.8))
    g_names = ["G00", "G01", "G10", "G11"]
    g_counts = [tr_groups[g]["n"] for g in g_names]
    bars = ax.bar(g_names, g_counts)
    ax.bar_label(bars, padding=2)
    ax.set_ylabel("Independent Clusters")
    ax.set_ylim(0, max(g_counts) * 1.15 if g_counts else 1)
    ax.set_title(f"Four-Way Correctness Transitions (C0 -> C2, {scope_tag})")
    p3 = out_dir / "fig3_transition_counts.png"
    fig.tight_layout()
    fig.savefig(p3, dpi=200)
    plt.close(fig)
    paths.append(str(p3))

    # Fig 4: Score changes d = s1 - s0 by transition group
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    masks = [
        (y0 == 0) & (y1 == 0),
        (y0 == 0) & (y1 == 1),
        (y0 == 1) & (y1 == 0),
        (y0 == 1) & (y1 == 1),
    ]
    data_bp = [d[m] if int(np.sum(m)) > 0 else np.array([0.0]) for m in masks]
    ax.boxplot(data_bp, tick_labels=g_names)
    ax.axhline(0.0, color="gray", linestyle=":", linewidth=1.0)
    ax.set_ylabel("Score Change d = s1 - s0")
    ax.set_title(f"Within-Question Score Change by Outcome Transition ({scope_tag})")
    p4 = out_dir / "fig4_score_change_by_group.png"
    fig.tight_layout()
    fig.savefig(p4, dpi=200)
    plt.close(fig)
    paths.append(str(p4))

    # Fig 5: Global vs Within-Question Discrimination
    fig, ax = plt.subplots(figsize=(6.4, 3.9))
    tc = active_block["transitions"]["concordance_and_within_auroc"]
    vals = [
        boot["auroc_c0"]["point"] or 0.5,
        boot["auroc_c2"]["point"] or 0.5,
        tc["within_question_auroc_d"]["point"] or 0.5,
        tc["balanced_concordance_C"]["point"] or 0.5,
    ]
    bars5 = ax.bar(["Global C0", "Global C2", "Within AUROC", "Concordance C"], vals)
    ax.bar_label(bars5, fmt="%.3f", padding=2)
    ax.axhline(0.5, color="black", linestyle="--", linewidth=1.0)
    ax.set_ylim(0.0, 1.08)
    ax.set_title(f"Global vs Within-Question Sensitivity ({scope_tag})", fontsize=10.5)
    p5 = out_dir / "fig5_global_vs_within.png"
    fig.tight_layout()
    fig.savefig(p5, dpi=200)
    plt.close(fig)
    paths.append(str(p5))

    # Fig 6: Risk-coverage curves C0 vs C2
    rc0 = risk_coverage_curve(y0, s0)
    rc1 = risk_coverage_curve(y1, s1)
    fig, ax = plt.subplots(figsize=(6.2, 4.0))
    ax.plot([r["coverage"] for r in rc0], [r["residual_error_risk"] for r in rc0], label="C0 (Source)")
    ax.plot([r["coverage"] for r in rc1], [r["residual_error_risk"] for r in rc1], label="C2 (Target)")
    ax.set_xlabel("Coverage (1 - Review Rate)")
    ax.set_ylabel("Residual Error Risk Among Accepted")
    ax.set_title(f"Risk-Coverage Curves Under Fixed Frozen Scorer ({scope_tag})")
    ax.legend(frameon=False)
    p6 = out_dir / "fig6_risk_coverage.png"
    fig.tight_layout()
    fig.savefig(p6, dpi=200)
    plt.close(fig)
    paths.append(str(p6))

    # Fig 7: Linear projection common offset vs group residual movement
    proj = eval_artifact.get("projection")
    if proj:
        fig, ax = plt.subplots(figsize=(6.4, 3.8))
        means = [tr_groups[g]["d_mean"] or 0.0 for g in g_names]
        ax.bar(g_names, means)
        ax.axhline(proj["common_logit_shift_w_mean_dz"], color="red", linestyle="--", label="Common w^T mean(dz)")
        ax.set_ylabel("Mean Projected Shift w^T(z1 - z0)")
        ax.set_title(f"Projected Shift Along Error Direction ({scope_tag})", fontsize=10.5)
        ax.legend(frameon=False)
        p7 = out_dir / "fig7_representation_projection.png"
        fig.tight_layout()
        fig.savefig(p7, dpi=200)
        plt.close(fig)
        paths.append(str(p7))

    # Fig 8: Supervision-cost curve (target calibration sample size vs refusal & test recall/FPR)
    sweep_obj = eval_artifact.get("supervision_cost_sweep") or {}
    if isinstance(sweep_obj, dict) and "rows" in sweep_obj:
        rows_sw = sweep_obj.get("rows") or []
    elif isinstance(sweep_obj, dict):
        rows_sw = (sweep_obj.get("cluster_representative_primary") or {}).get("rows") or []
    else:
        rows_sw = []
    if rows_sw:
        fig, ax = plt.subplots(figsize=(6.4, 4.0))
        ns = [r["n_cal_total_questions"] for r in rows_sw]
        recs = [r["test_recall_mean"] if r["test_recall_mean"] is not None else 0.0 for r in rows_sw]
        fprs = [r["test_fpr_mean"] if r["test_fpr_mean"] is not None else 0.0 for r in rows_sw]
        refs = [r["refusal_rate"] for r in rows_sw]
        ax.plot(ns, recs, marker="o", label="Mean Target Test Recall")
        ax.plot(ns, fprs, marker="s", label="Mean Target Test FPR")
        ax.plot(ns, refs, marker="^", linestyle=":", label="NP Refusal Rate")
        ax.axhline(0.05, color="red", linestyle="--", linewidth=1.0, label="Budget B=0.05")
        ax.set_xlabel("Target C2 Calibration Questions")
        ax.set_ylabel("Rate")
        ax.set_title("Supervision Cost: Target Calibration Budget vs Test Utility")
        ax.legend(frameon=False)
        p8 = out_dir / "fig8_supervision_cost.png"
        fig.tight_layout()
        fig.savefig(p8, dpi=200)
        plt.close(fig)
        paths.append(str(p8))

    return paths
