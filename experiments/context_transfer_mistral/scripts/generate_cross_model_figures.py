"""Generate cross-model ACL manuscript figures from verified Qwen and Mistral JSON artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import binomtest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _style_ax(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.45)


def _errbars(iv: dict[str, Any]) -> tuple[float, float, float]:
    pt = float(iv["point"])
    lo = max(0.0, pt - float(iv["ci95_low"]))
    hi = max(0.0, float(iv["ci95_high"]) - pt)
    return pt, lo, hi


def _clopper_pearson_errbar(k: int, n: int) -> tuple[float, float, float]:
    res = binomtest(k, n).proportion_ci(confidence_level=0.95, method="exact")
    pt = k / n
    return pt, max(0.0, pt - float(res.low)), max(0.0, float(res.high) - pt)


def make_global_and_operational_figure(
    comp: dict[str, Any],
    out_path: Path,
    posthoc: dict[str, Any] | None = None,
) -> None:
    """3-panel Figure 1: (a) Direct D forest plot vs +0.025 margin, (b) FPR vs 5% budget, (c) Recall."""
    q = comp["summary_cluster_rep"]["qwen"]
    m = comp["summary_cluster_rep"]["mistral"]

    plt.rcParams.update({"font.size": 8.6, "axes.titlesize": 9.5, "axes.labelsize": 8.8})
    fig, axes = plt.subplots(
        1,
        3,
        figsize=(13.2, 3.85),
        dpi=300,
        gridspec_kw={"width_ratios": [1.35, 1.0, 1.0]},
    )

    # Panel (a): Direct Incremental AUROC D = AUROC(s1, y1) - AUROC(s0, y1) with 95% CIs vs +0.025 margin
    ax = axes[0]
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="x", linestyle=":", alpha=0.45)

    forest_rows: list[tuple[str, float, float, float, str, str]] = []
    dq = q["D_incremental_auroc"]
    dm = m["D_incremental_auroc"]
    forest_rows.append(
        ("Qwen L26 (Primary, frozen)", float(dq["point"]), float(dq["ci95_low"]), float(dq["ci95_high"]), "#1f5a8a", "o")
    )
    if posthoc:
        ms = posthoc["margin_sensitivity"]
        ql23 = ms["qwen_L23"]["CR_829"]
        forest_rows.append(
            ("Qwen L23 (Layer sens., frozen)", float(ql23["D_point"]), float(ql23["ci95"][0]), float(ql23["ci95"][1]), "#4c8cb8", "s")
        )
        qtgt = posthoc["exploratory_target_trained_c2_probe"]["qwen"]["variants"]["same_layer_c2_refit"]
        forest_rows.append(
            ("Qwen L26 (Target C2 refit, expl.)", float(qtgt["D_target_minus_s0"]), float(qtgt["D_target_minus_s0_ci95"][0]), float(qtgt["D_target_minus_s0_ci95"][1]), "#1f5a8a", "D")
        )
    forest_rows.append(
        ("Mistral L19 (Primary, frozen)", float(dm["point"]), float(dm["ci95_low"]), float(dm["ci95_high"]), "#c4512d", "o")
    )
    if posthoc:
        ms = posthoc["margin_sensitivity"]
        ml29 = ms["mistral_L29"]["CR_829"]
        forest_rows.append(
            ("Mistral L29 (Layer sens., frozen)", float(ml29["D_point"]), float(ml29["ci95"][0]), float(ml29["ci95"][1]), "#df8364", "s")
        )
        mtgt = posthoc["exploratory_target_trained_c2_probe"]["mistral"]["variants"]["same_layer_c2_refit"]
        forest_rows.append(
            ("Mistral L19 (Target C2 refit, expl.)", float(mtgt["D_target_minus_s0"]), float(mtgt["D_target_minus_s0_ci95"][0]), float(mtgt["D_target_minus_s0_ci95"][1]), "#c4512d", "D")
        )

    y_pos = np.arange(len(forest_rows))[::-1]
    ax.axvspan(0.025, 0.042, color="#f6d5d5", alpha=0.55, zorder=0)
    ax.axvline(0.0, color="#666666", linestyle=":", lw=1.0, zorder=1)
    ax.axvline(0.025, color="#9e1b1b", linestyle="--", lw=1.3, label="C3 bound (+0.025)", zorder=2)

    for idx_y, (lbl, pt, lo, hi, col, mk) in zip(y_pos, forest_rows, strict=True):
        ax.errorbar(
            pt,
            idx_y,
            xerr=[[max(0.0, pt - lo)], [max(0.0, hi - pt)]],
            fmt=mk,
            color=col,
            ecolor=col,
            markersize=5.6,
            capsize=3,
            lw=1.4,
            zorder=3,
        )
        ax.text(
            pt,
            idx_y + 0.22,
            f"{pt:+.4f}",
            ha="center",
            va="bottom",
            fontsize=7.0,
            color="#222222",
        )

    ax.set_yticks(y_pos)
    ax.set_yticklabels([r[0] for r in forest_rows], fontsize=7.5)
    ax.set_xlim(-0.056, 0.040)
    ax.set_ylim(-0.65, len(forest_rows) - 0.30)
    ax.set_xlabel("Incremental AUROC D = AUROC(s1,y1) - AUROC(s0,y1)")
    ax.set_title("(a) Incremental Contextual Gain vs. C3 Bound", fontweight="bold")
    ax.legend(loc="lower left", frameon=True, fontsize=7.2)

    # Panel (b): Separated FPR (%) panel against 5% NP budget
    ax = axes[1]
    _style_ax(ax)
    fpr_stages = ["C0\nFrozen", "C2\nFrozen", "C2 Target\nRecal."]
    x_f = np.arange(len(fpr_stages))
    w = 0.34

    q_rec = q["recovery"]["recalibrated_policy"]
    m_rec = m["recovery"]["recalibrated_policy"]
    q_recal_fpr, q_rl, q_rh = _clopper_pearson_errbar(int(q_rec["fp"]), int(q_rec["n_neg"]))
    m_recal_fpr, m_rl, m_rh = _clopper_pearson_errbar(int(m_rec["fp"]), int(m_rec["n_neg"]))

    for mi, (label, col, rows) in enumerate(
        (
            ("Qwen2.5-7B (L26)", "#1f5a8a", [_errbars(q["c0_fpr"]), _errbars(q["c2_fpr"]), (q_recal_fpr, q_rl, q_rh)]),
            ("Mistral-7B (L19)", "#c4512d", [_errbars(m["c0_fpr"]), _errbars(m["c2_fpr"]), (m_recal_fpr, m_rl, m_rh)]),
        )
    ):
        pts = [100 * r[0] for r in rows]
        los = [100 * r[1] for r in rows]
        his = [100 * r[2] for r in rows]
        bars = ax.bar(x_f + (mi - 0.5) * w, pts, width=w, label=label, color=col, alpha=0.88)
        ax.errorbar(
            x_f + (mi - 0.5) * w, pts, yerr=[los, his], fmt="none", ecolor="black", capsize=2.8, lw=1.0
        )
        for b, val, hv in zip(bars, pts, his, strict=True):
            y_txt = val + hv + 0.35
            if 4.15 <= y_txt <= 5.25:
                y_txt = 5.30
            ax.text(
                b.get_x() + b.get_width() / 2,
                y_txt,
                f"{val:.1f}%",
                ha="center",
                va="bottom",
                fontsize=7.3,
            )

    ax.axhline(5.0, color="#333333", linestyle="--", lw=1.1, label="5% NP budget")
    ax.set_xticks(x_f)
    ax.set_xticklabels(fpr_stages)
    ax.set_ylim(0, 12.8)
    ax.set_ylabel("False-Positive Rate (%)")
    ax.set_title("(b) FPR vs. 5% NP Budget", fontweight="bold")
    ax.legend(loc="upper left", frameon=True, fontsize=7.2)

    # Panel (c): Separated Error Detection Recall (%) panel
    ax = axes[2]
    _style_ax(ax)
    for mi, (label, col, rows) in enumerate(
        (
            (
                "Qwen2.5-7B (L26)",
                "#1f5a8a",
                [
                    _errbars(q["c0_recall"]),
                    _errbars(q["c2_recall"]),
                    (float(q_rec["recall"]), 0.0, 0.0),
                ],
            ),
            (
                "Mistral-7B (L19)",
                "#c4512d",
                [
                    _errbars(m["c0_recall"]),
                    _errbars(m["c2_recall"]),
                    (float(m_rec["recall"]), 0.0, 0.0),
                ],
            ),
        )
    ):
        pts = [100 * r[0] for r in rows]
        los = [100 * r[1] for r in rows]
        his = [100 * r[2] for r in rows]
        bars = ax.bar(x_f + (mi - 0.5) * w, pts, width=w, label=label, color=col, alpha=0.88)
        for xi, (px, lv, hv) in enumerate(zip(pts, los, his, strict=True)):
            if lv > 0 or hv > 0:
                ax.errorbar(
                    x_f[xi] + (mi - 0.5) * w, px, yerr=[[lv], [hv]], fmt="none", ecolor="black", capsize=2.8, lw=1.0
                )
        for b, val, hv in zip(bars, pts, his, strict=True):
            ax.text(
                b.get_x() + b.get_width() / 2,
                val + hv + 0.9,
                f"{val:.1f}%",
                ha="center",
                va="bottom",
                fontsize=7.3,
            )

    ax.set_xticks(x_f)
    ax.set_xticklabels(fpr_stages)
    ax.set_ylim(0, 47)
    ax.set_ylabel("Error Detection Recall (%)")
    ax.set_title("(c) Error Recall & Target Recovery", fontweight="bold")

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)


def make_transitions_and_entropy_figure(
    comp: dict[str, Any],
    out_path: Path,
    posthoc: dict[str, Any] | None = None,
) -> None:
    """2-panel Figure 2: (a) Paired transitions, (b) Within-question AUROC with full 95% paired CIs."""
    q = comp["summary_cluster_rep"]["qwen"]
    m = comp["summary_cluster_rep"]["mistral"]

    plt.rcParams.update({"font.size": 8.8, "axes.titlesize": 9.8, "axes.labelsize": 8.8})
    fig, axes = plt.subplots(1, 2, figsize=(11.2, 3.7), dpi=300)

    # Panel A: Transition counts (G00, G01, G10, G11)
    ax = axes[0]
    _style_ax(ax)
    groups = ["G00", "G01", "G10", "G11"]
    q_cnts = [q["transitions"][g] for g in groups]
    m_cnts = [m["transitions"][g] for g in groups]
    x = np.arange(len(groups))
    w = 0.34
    b1 = ax.bar(x - w / 2, q_cnts, width=w, color="#1f5a8a", alpha=0.88, label="Qwen2.5-7B")
    b2 = ax.bar(x + w / 2, m_cnts, width=w, color="#c4512d", alpha=0.88, label="Mistral-7B")
    for b in list(b1) + list(b2):
        h = b.get_height()
        ax.text(b.get_x() + b.get_width() / 2, h + 7, f"{int(h)}", ha="center", va="bottom", fontsize=7.6)
    ax.set_xticks(x)
    ax.set_xticklabels(["G00\n(0->0)", "G01\n(0->1)", "G10\n(1->0)", "G11\n(1->1)"])
    ax.set_ylim(0, max(q_cnts + m_cnts) * 1.18)
    ax.set_ylabel("Cluster Count (n=829)")
    ax.set_title("(a) Paired Correctness Transitions", fontweight="bold")
    ax.legend(loc="upper center", ncol=2, frameon=True, fontsize=7.8)

    # Panel B: Within-Question AUROC across Predictors WITH full 95% CIs
    ax = axes[1]
    _style_ax(ax)
    preds = [
        ("Probe\nd", "auroc_d_g01_vs_g10", True, "probe_d"),
        ("Resid.\nd_resid", "auroc_d_resid", False, "probe_d_resid"),
        ("Reversed\n-s0", "auroc_neg_s0_baseline", False, "reversed_neg_s0"),
        ("Entropy\nd_e", "auroc_d_ent", False, "entropy_de"),
        ("Resid.\nd_e,resid", "auroc_d_ent_resid", False, "entropy_de_resid"),
    ]
    x2 = np.arange(len(preds))
    for mi, (label, color, obj, ph_key) in enumerate(
        (("Qwen2.5-7B", "#1f5a8a", q, "qwen"), ("Mistral-7B", "#c4512d", m, "mistral"))
    ):
        vals, los, his = [], [], []
        ph_cis = (
            posthoc["transition_predictor_cis_cr829"][ph_key]
            if (posthoc and "transition_predictor_cis_cr829" in posthoc)
            else None
        )
        for _, key, is_iv, pk in preds:
            if ph_cis and pk in ph_cis:
                pt, lo, hi = _errbars(ph_cis[pk])
            else:
                v = obj["transitions"][key]
                if is_iv:
                    pt, lo, hi = _errbars(v)
                else:
                    pt = float(v) if v is not None else np.nan
                    lo, hi = 0.0, 0.0
            vals.append(pt)
            los.append(lo)
            his.append(hi)
        bars = ax.bar(x2 + (mi - 0.5) * w, vals, width=w, color=color, alpha=0.88, label=label)
        for xi, (pt, lv, hv) in enumerate(zip(vals, los, his, strict=True)):
            if np.isfinite(pt) and (lv > 0 or hv > 0):
                ax.errorbar(
                    x2[xi] + (mi - 0.5) * w, pt, yerr=[[lv], [hv]], fmt="none", ecolor="black", capsize=2.8, lw=1.0
                )
        for b, val, hv in zip(bars, vals, his, strict=True):
            if np.isfinite(val):
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    val + hv + 0.012,
                    f"{val:.3f}",
                    ha="center",
                    va="bottom",
                    fontsize=7.1,
                )

    ax.axhline(0.50, color="#444444", linestyle="--", lw=1.0, label="Chance (0.50)")
    ax.set_xticks(x2)
    ax.set_xticklabels([p[0] for p in preds])
    ax.set_ylim(0.28, 0.86)
    ax.set_ylabel("Within-Question AUROC (G01 vs G10)")
    ax.set_title("(b) Transition Sensitivity vs. Static & Entropy (95% CIs)", fontweight="bold")
    ax.legend(loc="upper center", ncol=3, frameon=True, fontsize=7.4)

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--comparison-json",
        default="experiments/context_transfer_mistral/reports/cross_model_comparison.json",
    )
    parser.add_argument(
        "--posthoc-json",
        default="experiments/context_transfer_mistral/reports/posthoc_sensitivity_analyses.json",
    )
    parser.add_argument(
        "--out-dir",
        default="experiments/context_transfer_mistral/reports/figures",
    )
    args = parser.parse_args(argv)

    comp = json.loads((PROJECT_ROOT / args.comparison_json).read_text(encoding="utf-8"))
    ph_path = PROJECT_ROOT / args.posthoc_json
    posthoc = json.loads(ph_path.read_text(encoding="utf-8")) if ph_path.is_file() else None
    out_dir = PROJECT_ROOT / args.out_dir
    make_global_and_operational_figure(
        comp, out_dir / "fig_cm1_global_and_operating.png", posthoc=posthoc
    )
    make_transitions_and_entropy_figure(
        comp, out_dir / "fig_cm2_transitions_and_entropy.png", posthoc=posthoc
    )
    print(f"Generated upgraded cross-model figures in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
