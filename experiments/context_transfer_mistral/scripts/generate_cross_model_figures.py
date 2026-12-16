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


def make_global_and_operational_figure(
    comp: dict[str, Any], out_path: Path
) -> None:
    q = comp["summary_cluster_rep"]["qwen"]
    m = comp["summary_cluster_rep"]["mistral"]

    plt.rcParams.update({"font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9})
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6), dpi=300)

    # Panel A: Discrimination & C3 Incremental D
    ax = axes[0]
    _style_ax(ax)
    metrics_a = [
        ("C0\nAUROC", q["c0_auroc"], m["c0_auroc"]),
        ("C2\nAUROC(s1,y1)", q["c2_auroc"], m["c2_auroc"]),
        ("Static\nAUROC(s0,y1)", q["frozen_s0_on_y1"], m["frozen_s0_on_y1"]),
    ]
    x = np.arange(len(metrics_a))
    w = 0.34
    for mi, (label, color, key_idx) in enumerate(
        (("Qwen2.5-7B (L26)", "#1f5a8a", 1), ("Mistral-7B (L19)", "#c4512d", 2))
    ):
        pts, los, his = [], [], []
        for row in metrics_a:
            p, lo, hi = _errbars(row[key_idx])
            pts.append(p)
            los.append(lo)
            his.append(hi)
        bars = ax.bar(x + (mi - 0.5) * w, pts, width=w, label=label, color=color, alpha=0.88)
        ax.errorbar(
            x + (mi - 0.5) * w, pts, yerr=[los, his], fmt="none", ecolor="black", capsize=3, lw=1.0
        )
        for b, val, hi_v in zip(bars, pts, his, strict=True):
            ax.text(
                b.get_x() + b.get_width() / 2,
                val + hi_v + 0.008,
                f"{val:.3f}",
                ha="center",
                va="bottom",
                fontsize=7.3,
            )

    ax.set_xticks(x)
    ax.set_xticklabels([r[0] for r in metrics_a])
    ax.set_ylim(0.50, 0.96)
    ax.set_ylabel("Error AUROC (n=829 clusters)")
    ax.set_title("(a) Global & Static Target Ranking", fontweight="bold")
    ax.legend(loc="lower right", frameon=True, fontsize=8)

    # Inset callout for Incremental D vs +0.025 C3 margin
    dq = q["D_incremental_auroc"]
    dm = m["D_incremental_auroc"]
    callout = (
        f"Incremental D = AUROC(s1,y1) - AUROC(s0,y1)\n"
        f"  Qwen:    {dq['point']:+.4f} [{dq['ci95_low']:+.4f}, {dq['ci95_high']:+.4f}]\n"
        f"  Mistral: {dm['point']:+.4f} [{dm['ci95_low']:+.4f}, {dm['ci95_high']:+.4f}]\n"
        f"  C3 bound: +0.0250"
    )
    ax.text(
        0.02,
        0.97,
        callout,
        transform=ax.transAxes,
        va="top",
        ha="left",
        fontsize=7.2,
        family="monospace",
        bbox={"boxstyle": "round,pad=0.3", "facecolor": "#f7f7f7", "edgecolor": "#bbbbbb"},
    )

    # Panel B: Operating-Point FPR & Recall Transfer + Recalibration
    ax = axes[1]
    _style_ax(ax)
    ops = [
        ("C0\nFPR", q["c0_fpr"], m["c0_fpr"]),
        ("C2\nFPR", q["c2_fpr"], m["c2_fpr"]),
        ("C0\nRecall", q["c0_recall"], m["c0_recall"]),
        ("C2\nRecall", q["c2_recall"], m["c2_recall"]),
        ("C2 Recal.\nRecall", q["recovery"]["recalibrated_policy"], m["recovery"]["recalibrated_policy"]),
    ]
    x2 = np.arange(len(ops))
    for mi, (label, color, key_idx) in enumerate(
        (("Qwen2.5-7B (L26)", "#1f5a8a", 1), ("Mistral-7B (L19)", "#c4512d", 2))
    ):
        pts, los, his = [], [], []
        for idx_op, row in enumerate(ops):
            d_obj = row[key_idx]
            if idx_op == 4:
                p = float(d_obj["recall"])
                pts.append(p)
                los.append(0.0)
                his.append(0.0)
            else:
                p, lo, hi = _errbars(d_obj)
                pts.append(p)
                los.append(lo)
                his.append(hi)
        bars = ax.bar(x2 + (mi - 0.5) * w, [100 * p for p in pts], width=w, label=label, color=color, alpha=0.88)
        yerr_lo = [100 * l for l in los]
        yerr_hi = [100 * h for h in his]
        for idx_op, (px, lo_v, hi_v) in enumerate(zip(pts, yerr_lo, yerr_hi, strict=True)):
            if lo_v > 0 or hi_v > 0:
                ax.errorbar(
                    x2[idx_op] + (mi - 0.5) * w,
                    100 * px,
                    yerr=[[lo_v], [hi_v]],
                    fmt="none",
                    ecolor="black",
                    capsize=2.5,
                    lw=1.0,
                )
        for b, val, hi_v in zip(bars, pts, yerr_hi, strict=True):
            y_pos = max(100 * val + hi_v + 1.0, 6.2 if 100 * val < 5.0 and hi_v < 1.5 else 0.0)
            ax.text(
                b.get_x() + b.get_width() / 2,
                y_pos,
                f"{100*val:.1f}%",
                ha="center",
                va="bottom",
                fontsize=7.2,
            )

    ax.axhline(5.0, color="#444444", linestyle="--", lw=1.0, label="5% NP FPR budget")
    ax.set_xticks(x2)
    ax.set_xticklabels([r[0] for r in ops])
    ax.set_ylim(0, 50)
    ax.set_ylabel("Operational Rate (%)")
    ax.set_title("(b) Frozen NP Transfer & Target Recalibration", fontweight="bold")
    ax.legend(loc="upper left", frameon=True, fontsize=8)

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)


def make_transitions_and_entropy_figure(
    comp: dict[str, Any], out_path: Path
) -> None:
    q = comp["summary_cluster_rep"]["qwen"]
    m = comp["summary_cluster_rep"]["mistral"]

    plt.rcParams.update({"font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9})
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6), dpi=300)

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
        ax.text(b.get_x() + b.get_width() / 2, h + 8, f"{int(h)}", ha="center", va="bottom", fontsize=7.8)
    ax.set_xticks(x)
    ax.set_xticklabels(["G00\n(0->0)", "G01\n(0->1)", "G10\n(1->0)", "G11\n(1->1)"])
    ax.set_ylim(0, max(q_cnts + m_cnts) * 1.16)
    ax.set_ylabel("Cluster Count (n=829)")
    ax.set_title("(a) Paired Correctness Transitions", fontweight="bold")
    ax.legend(loc="upper left", frameon=True, fontsize=8)

    # Panel B: Within-Question AUROC across Predictors
    ax = axes[1]
    _style_ax(ax)
    preds = [
        ("Probe\nΔs", "auroc_d_g01_vs_g10", True),
        ("Resid.\nΔs_resid", "auroc_d_resid", False),
        ("Reversed\n-s0", "auroc_neg_s0_baseline", False),
        ("Entropy\nΔe", "auroc_d_ent", False),
        ("Resid.\nΔe_resid", "auroc_d_ent_resid", False),
    ]
    x2 = np.arange(len(preds))
    for mi, (label, color, obj) in enumerate(
        (("Qwen2.5-7B", "#1f5a8a", q), ("Mistral-7B", "#c4512d", m))
    ):
        vals = []
        for _, key, is_iv in preds:
            v = obj["transitions"][key]
            vals.append(float(v["point"]) if is_iv else (float(v) if v is not None else np.nan))
        bars = ax.bar(x2 + (mi - 0.5) * w, vals, width=w, color=color, alpha=0.88, label=label)
        hi_extras = [0.0] * len(vals)
        if mi == 0 or mi == 1:
            p0, lo0, hi0 = _errbars(obj["transitions"]["auroc_d_g01_vs_g10"])
            hi_extras[0] = hi0
            ax.errorbar(
                x2[0] + (mi - 0.5) * w, p0, yerr=[[lo0], [hi0]], fmt="none", ecolor="black", capsize=3, lw=1.0
            )
        for b, val, hx in zip(bars, vals, hi_extras, strict=True):
            if np.isfinite(val):
                ax.text(
                    b.get_x() + b.get_width() / 2,
                    val + hx + 0.011,
                    f"{val:.3f}",
                    ha="center",
                    va="bottom",
                    fontsize=7.3,
                )

    ax.axhline(0.50, color="#444444", linestyle="--", lw=1.0, label="Chance (0.50)")
    ax.set_xticks(x2)
    ax.set_xticklabels([p[0] for p in preds])
    ax.set_ylim(0.35, 0.82)
    ax.set_ylabel("Within-Question AUROC (G01 vs G10)")
    ax.set_title("(b) Transition Sensitivity vs. Static & Entropy Baselines", fontweight="bold")
    ax.legend(loc="upper right", frameon=True, fontsize=8)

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
        "--out-dir",
        default="experiments/context_transfer_mistral/reports/figures",
    )
    args = parser.parse_args(argv)

    comp = json.loads((PROJECT_ROOT / args.comparison_json).read_text(encoding="utf-8"))
    out_dir = PROJECT_ROOT / args.out_dir
    make_global_and_operational_figure(comp, out_dir / "fig_cm1_global_and_operating.png")
    make_transitions_and_entropy_figure(comp, out_dir / "fig_cm2_transitions_and_entropy.png")
    print(f"Generated cross-model figures in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
