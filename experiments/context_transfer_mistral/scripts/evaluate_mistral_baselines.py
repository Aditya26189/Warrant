"""Evaluate Mistral held-out baselines (DiffInMeans L19, First-Token Entropy, TF-IDF) using cal->test NP."""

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

from experiments.context_transfer.src.calibration import calibrate_np_threshold
from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.data_lineage import select_cluster_representative_indices
from experiments.context_transfer.src.metrics import (
    binary_auroc,
    evaluate_operating_metrics,
    paired_bootstrap_metrics,
)
from experiments.context_transfer.src.probes import DiffInMeansProbe, TfidfTextProbe


def _score_and_summarize(
    name: str,
    *,
    y_cal0: np.ndarray,
    s_cal0: np.ndarray,
    y0_cr: np.ndarray,
    y1_cr: np.ndarray,
    s0_cr: np.ndarray,
    s1_cr: np.ndarray,
    budget_B: float,
    delta: float,
    n_bootstrap: int,
    seed: int,
) -> dict[str, Any]:
    np_cal = calibrate_np_threshold(s_cal0[y_cal0 == 0], budget_B=budget_B, delta=delta)
    thr = float(np_cal.threshold)
    m0 = evaluate_operating_metrics(y0_cr, s0_cr, threshold=thr)
    m1 = evaluate_operating_metrics(y1_cr, s1_cr, threshold=thr)
    boot = paired_bootstrap_metrics(
        y0_cr,
        s0_cr,
        y1_cr,
        s1_cr,
        threshold=thr,
        cluster_ids=None,
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    auc_s1 = binary_auroc(y1_cr, s1_cr)
    auc_s0 = binary_auroc(y1_cr, s0_cr)
    return {
        "name": name,
        "np_calibration_cr": np_cal.to_dict(),
        "c0_metrics": m0.to_dict(),
        "c2_metrics": m1.to_dict(),
        "frozen_s0_on_y1": auc_s0,
        "D_incremental_auroc": (auc_s1 - auc_s0) if (auc_s1 is not None and auc_s0 is not None) else None,
        "paired_bootstrap": boot.to_dict(),
    }


def _load_arrays(
    cfg_dir_m: Path, cfg_dir_a: Path, partition: str, layer: int
) -> dict[str, Any]:
    splits = {
        str(r["question_id"]): r
        for r in json.loads((cfg_dir_m / f"split_{partition}.json").read_text(encoding="utf-8"))
    }
    decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads(
            (cfg_dir_a / partition / "graded_decisions.json").read_text(encoding="utf-8")
        )
    }
    gens = {
        (str(g["question_id"]), str(g["condition"])): g
        for g in (
            json.loads(l)
            for l in (cfg_dir_a / partition / "generations.jsonl").open("r", encoding="utf-8")
            if l.strip()
        )
    }
    qids = sorted(splits)
    cids = [str(splits[q]["cluster_id"]) for q in qids]
    qs = [str(splits[q]["question"]) for q in qids]
    rep = select_cluster_representative_indices(qids, cids)
    has_c2 = (qids[0], "C2") in decs
    y0 = np.array([int(decs[(q, "C0")]["label"]) for q in qids], dtype=np.int64)
    e0 = np.array([float(gens[(q, "C0")]["first_token_entropy"]) for q in qids], dtype=np.float64)
    X0 = np.vstack(
        [np.load(cfg_dir_a / partition / "pooled_chunks" / f"{q}__C0.npz")[f"L{layer}__last_token"].astype(np.float64) for q in qids]
    )
    out = {"qids": qids, "cids": cids, "questions": qs, "rep": rep, "y0": y0, "e0": e0, "X0": X0}
    if has_c2:
        out["y1"] = np.array([int(decs[(q, "C2")]["label"]) for q in qids], dtype=np.int64)
        out["e1"] = np.array([float(gens[(q, "C2")]["first_token_entropy"]) for q in qids], dtype=np.float64)
        out["X1"] = np.vstack(
            [np.load(cfg_dir_a / partition / "pooled_chunks" / f"{q}__C2.npz")[f"L{layer}__last_token"].astype(np.float64) for q in qids]
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="experiments/context_transfer_mistral/configs/experiment_mistral.yaml",
    )
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    m_dir = PROJECT_ROOT / cfg.manifests_dir
    a_dir = PROJECT_ROOT / cfg.artifacts_dir
    src_art = json.loads((a_dir / "source_model/frozen_source_last_token.json").read_text(encoding="utf-8"))
    layer = int(src_art["selected_layer"])

    tr = _load_arrays(m_dir, a_dir, "train", layer)
    cal = _load_arrays(m_dir, a_dir, "calibration", layer)
    tst = _load_arrays(m_dir, a_dir, "test", layer)

    dim = DiffInMeansProbe(seed=cfg.probe.seed).fit(tr["X0"], tr["y0"])
    tfidf = TfidfTextProbe(
        C=1.0,
        max_features=cfg.probe.tfidf_max_features,
        ngram_range=cfg.probe.tfidf_ngram_range,
        class_weight=cfg.probe.class_weight,
        seed=cfg.probe.seed,
    ).fit(tr["questions"], tr["y0"])

    rep_cal = cal["rep"]
    rep_tst = tst["rep"]

    results = {
        "layer": layer,
        "n_cal_cr": len(rep_cal),
        "n_test_cr": len(rep_tst),
        "diff_in_means": _score_and_summarize(
            "DiffInMeans_L19",
            y_cal0=cal["y0"][rep_cal],
            s_cal0=dim.score_logits(cal["X0"][rep_cal]),
            y0_cr=tst["y0"][rep_tst],
            y1_cr=tst["y1"][rep_tst],
            s0_cr=dim.score_logits(tst["X0"][rep_tst]),
            s1_cr=dim.score_logits(tst["X1"][rep_tst]),
            budget_B=cfg.stats.np_budget_B,
            delta=cfg.stats.np_delta,
            n_bootstrap=cfg.stats.n_bootstrap,
            seed=cfg.stats.seed,
        ),
        "first_token_entropy": _score_and_summarize(
            "FirstTokenEntropy",
            y_cal0=cal["y0"][rep_cal],
            s_cal0=cal["e0"][rep_cal],
            y0_cr=tst["y0"][rep_tst],
            y1_cr=tst["y1"][rep_tst],
            s0_cr=tst["e0"][rep_tst],
            s1_cr=tst["e1"][rep_tst],
            budget_B=cfg.stats.np_budget_B,
            delta=cfg.stats.np_delta,
            n_bootstrap=cfg.stats.n_bootstrap,
            seed=cfg.stats.seed,
        ),
        "tfidf_question": _score_and_summarize(
            "TfidfQuestion",
            y_cal0=cal["y0"][rep_cal],
            s_cal0=tfidf.score_logits([cal["questions"][i] for i in rep_cal]),
            y0_cr=tst["y0"][rep_tst],
            y1_cr=tst["y1"][rep_tst],
            s0_cr=tfidf.score_logits([tst["questions"][i] for i in rep_tst]),
            s1_cr=tfidf.score_logits([tst["questions"][i] for i in rep_tst]),
            budget_B=cfg.stats.np_budget_B,
            delta=cfg.stats.np_delta,
            n_bootstrap=cfg.stats.n_bootstrap,
            seed=cfg.stats.seed,
        ),
    }
    out_p = a_dir / "eval_test_baselines_cr829.json"
    out_p.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for k in ("diff_in_means", "first_token_entropy", "tfidf_question"):
        r = results[k]
        print(
            f"{k}: C0_AUROC={r['c0_metrics']['auroc']:.4f} C2_AUROC={r['c2_metrics']['auroc']:.4f} "
            f"s0_on_y1={r['frozen_s0_on_y1']:.4f} D={r['D_incremental_auroc']:.4f} "
            f"FPR={r['c0_metrics']['fpr']:.4f}->{r['c2_metrics']['fpr']:.4f} "
            f"Rec={r['c0_metrics']['recall']:.4f}->{r['c2_metrics']['recall']:.4f} "
            f"R5={r['c0_metrics']['recall_at_fpr_05']:.4f}->{r['c2_metrics']['recall_at_fpr_05']:.4f} "
            f"tau0={r['np_calibration_cr']['threshold']:.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
