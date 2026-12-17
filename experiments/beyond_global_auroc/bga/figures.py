"""Figures for archived-score results. Synthetic panels are titled as fixtures."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def _interval(ax, y, low, point, high, color: str, label: str | None = None) -> None:
    ax.plot([low, high], [y, y], color=color, lw=2, label=label)
    ax.plot([point], [y], "o", color=color)


def figure_intervals(path: Path, rows: list[dict[str, object]]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.2))
    for ax, key, title, xlabel in (
        (axes[0], "D", "Same-target D on archived CR_829", "AUC(s1, y1) − AUC(s0, y1)"),
        (axes[1], "L", "Exploratory log-loss gap on CR_829", "loss(static) − loss(joint), nats"),
    ):
        subset = [row for row in rows if row["family"] == key]
        for i, row in enumerate(subset):
            _interval(ax, i, float(row["low"]), float(row["point"]), float(row["high"]), str(row["color"]))
            ax.text(float(row["high"]), i, "  " + str(row["name"]), va="center", fontsize=8)
        ax.axvline(0.025 if key == "D" else 0.0, color="0.4", ls="--", lw=1)
        if key == "D":
            ax.axvline(0.0, color="0.7", lw=1)
        ax.set_yticks([])
        ax.set_title(title)
        ax.set_xlabel(xlabel)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def figure_blocks(path: Path, models: list[dict[str, object]]) -> None:
    fig, ax = plt.subplots(figsize=(8.2, 4.4))
    names = [str(block["name"]) for block in models[0]["blocks"]]
    x = np.arange(len(names))
    width = 0.36
    for offset, model in zip((-width / 2, width / 2), models, strict=True):
        vals = [float(block["contribution"]) for block in model["blocks"]]
        ax.bar(x + offset, vals, width=width, label=str(model["model"]))
    ax.axhline(0.0, color="0.3", lw=1)
    ax.set_xticks(x)
    ax.set_xticklabels(names, rotation=20, ha="right")
    ax.set_ylabel("Contribution to D")
    ax.set_title("Signed four-block contributions")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def figure_workload(path: Path, curves: list[dict[str, object]]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.2))
    for ax, curve in zip(axes, curves, strict=True):
        k = np.asarray(curve["k"], dtype=float)
        ax.plot(k, curve["hits_s0"], label="s0", lw=1.5)
        ax.plot(k, curve["hits_s1"], label="s1", lw=1.5)
        ax.set_title(str(curve["title"]))
        ax.set_xlabel("Reviews k")
        ax.set_ylabel("Expected failures caught")
        ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def figure_w_status(path: Path, panels: dict[str, object]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.2))
    axes[0].bar(
        ["K=4 mixed\neligibility", "Single-passage\noutcome change"],
        [np.nan, float(panels["single_passage_change_rate"])],
        color=["0.85", "C0"],
    )
    axes[0].set_ylim(0, 1)
    axes[0].set_ylabel("Fraction of questions")
    axes[0].set_title("W eligibility is not in the archive")
    axes[0].text(0, 0.5, "not measured", ha="center", va="center")
    gap = panels.get("instruction_gap_change")
    axes[1].axvline(0.0, color="0.5", lw=1)
    if gap is None:
        axes[1].set_title("128-token cap and instruction contrast")
        axes[1].text(0.5, 0.5, "cap 128: not run\ninstruction file: absent", ha="center", va="center")
        axes[1].set_axis_off()
    else:
        axes[1].plot([gap["low"], gap["high"]], [0, 0], color="C0", lw=2)
        axes[1].plot([gap["point"]], [0], "o", color="C0")
        axes[1].set_yticks([])
        axes[1].set_xlabel("Change in (failure_C2 − failure_C0)")
        axes[1].set_title("Exploratory instruction contrast, archived test")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def figure_synthetic_w(path: Path, static_w: float, positive_w: float, negative_w: float) -> None:
    fig, ax = plt.subplots(figsize=(6.2, 3.6))
    labels = ["static fixture", "positive slope", "negative slope"]
    vals = [static_w, positive_w, negative_w]
    ax.bar(labels, vals, color=["0.6", "C2", "C3"])
    ax.axhline(0.5, color="0.2", ls="--", lw=1)
    ax.set_ylim(0, 1)
    ax.set_ylabel("W")
    ax.set_title("SYNTHETIC FIXTURE — not a model result")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def figure_power_screen(path: Path, payload: dict) -> None:
    """Bar chart of synthetic pass rates with Wilson 95% intervals."""
    a = payload["power_claim_a"]
    keys = list(a["pass_upper_below_0.025"])
    rates = [float(a["pass_upper_below_0.025"][k]["rate"]) for k in keys]
    lo = [
        max(0.0, r - float(a["pass_upper_below_0.025"][k]["ci95_wilson"][0]))
        for k, r in zip(keys, rates, strict=True)
    ]
    hi = [
        max(0.0, float(a["pass_upper_below_0.025"][k]["ci95_wilson"][1]) - r)
        for k, r in zip(keys, rates, strict=True)
    ]
    colors = ["C3" if k.endswith("boundary_0.025") else ("C0" if k.endswith("negative_0.02") else "0.6") for k in keys]
    fig, ax = plt.subplots(figsize=(9.0, 4.0))
    x = np.arange(len(keys))
    ax.bar(x, rates, color=colors)
    ax.errorbar(x, rates, yerr=[lo, hi], fmt="none", ecolor="black", capsize=3, lw=1)
    ax.set_xticks(x)
    ax.set_xticklabels(keys, rotation=25, ha="right", fontsize=8)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Share of synthetic studies with upper endpoint < 0.025")
    ax.set_title(f"SYNTHETIC PLANNING SCREEN ({a['n_studies']} studies; not a model measurement)")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
