"""Stage 8-10: Fit source probe & baselines on train/dev and calibrate NP threshold on C0 cal."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.data_lineage import (
    select_cluster_representative_indices,
)
from experiments.context_transfer.src.calibration import calibrate_np_threshold
from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.metrics import binary_auroc
from experiments.context_transfer.src.probes import (
    DiffInMeansProbe,
    LinearProbeWithLogits,
    TfidfTextProbe,
    select_layer_and_c,
)


def _resolve_feature_path(
    artifacts_dir: Path, partition: str, qid: str, condition: str, recorded: str
) -> Path:
    rec = Path(recorded)
    if rec.is_file():
        return rec
    local = artifacts_dir / partition / "pooled_chunks" / f"{qid}__{condition}.npz"
    if local.is_file():
        return local
    raise FileNotFoundError(
        f"Missing pooled feature file for ({partition}, {qid}, {condition}): tried {rec} and {local}"
    )


def _load_partition_arrays(
    manifests_dir: Path,
    artifacts_dir: Path,
    partition: str,
    condition: str,
    layers: tuple[int, ...],
    strategy: str,
) -> tuple[list[str], list[str], np.ndarray, dict[int, np.ndarray]]:
    split_rows = {
        str(r["question_id"]): r
        for r in json.loads((manifests_dir / f"split_{partition}.json").read_text(encoding="utf-8"))
    }
    decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads(
            (artifacts_dir / partition / "graded_decisions.json").read_text(encoding="utf-8")
        )
    }
    gen_map = {}
    with (artifacts_dir / partition / "generations.jsonl").open("r", encoding="utf-8", newline="\n") as fh:
        for line in fh:
            if line.strip():
                g = json.loads(line)
                gen_map[(str(g["question_id"]), str(g["condition"]))] = g

    qids: list[str] = []
    questions: list[str] = []
    labels: list[int] = []
    feats: dict[int, list[np.ndarray]] = {lyr: [] for lyr in layers}

    for qid in sorted(split_rows):
        d = decs.get((qid, condition))
        g = gen_map.get((qid, condition))
        if d is None or g is None or d["label"] is None:
            continue
        npz = np.load(
            _resolve_feature_path(
                artifacts_dir, partition, qid, condition, str(g["feature_file"])
            )
        )
        qids.append(qid)
        questions.append(str(split_rows[qid]["question"]))
        labels.append(int(d["label"]))
        for lyr in layers:
            feats[lyr].append(npz[f"L{lyr}__{strategy}"].astype(np.float64))

    return (
        qids,
        questions,
        np.asarray(labels, dtype=np.int64),
        {lyr: np.vstack(feats[lyr]) for lyr in layers},
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--strategy", default="last_token")
    parser.add_argument("--cal-partition", default="calibration")
    parser.add_argument(
        "--cluster-rep-calibration",
        action="store_true",
        help="Use 1 representative per entity cluster for primary NP threshold selection.",
    )
    parser.add_argument(
        "--layer-override",
        type=int,
        default=None,
        help="Optional prespecified sensitivity layer override (e.g. L23 alongside primary L26).",
    )
    parser.add_argument("--tag", default="", help="Optional output filename suffix (e.g. L23).")
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    manifests_dir = PROJECT_ROOT / cfg.manifests_dir
    artifacts_dir = PROJECT_ROOT / cfg.artifacts_dir
    out_dir = artifacts_dir / "source_model"
    out_dir.mkdir(parents=True, exist_ok=True)

    _, q_tr, y_tr, X_tr = _load_partition_arrays(
        manifests_dir, artifacts_dir, "train", "C0", cfg.extraction.layers, args.strategy
    )
    _, q_dv, y_dv, X_dv = _load_partition_arrays(
        manifests_dir, artifacts_dir, "dev", "C0", cfg.extraction.layers, args.strategy
    )
    cal_qids, _, y_cal, X_cal = _load_partition_arrays(
        manifests_dir,
        artifacts_dir,
        args.cal_partition,
        "C0",
        cfg.extraction.layers,
        args.strategy,
    )

    best_layer, best_C, best_probe, grid = select_layer_and_c(
        X_tr,
        y_tr,
        X_dv,
        y_dv,
        layers=(args.layer_override,) if args.layer_override is not None else cfg.extraction.layers,
        c_grid=cfg.probe.c_grid,
        class_weight=cfg.probe.class_weight,
        standardize=cfg.probe.standardize,
        max_iter=cfg.probe.max_iter,
        solver=cfg.probe.solver,
        seed=cfg.probe.seed,
    )

    # Same-layer pooling comparison (avoid conflating pooling with layer selection)
    shared_layer = cfg.extraction.primary_layer
    shared_layer_pooling = {}
    for strat in cfg.extraction.pooling_strategies:
        try:
            _, _, y_trs, X_trs = _load_partition_arrays(
                manifests_dir, artifacts_dir, "train", "C0", (shared_layer,), strat
            )
            _, _, y_dvs, X_dvs = _load_partition_arrays(
                manifests_dir, artifacts_dir, "dev", "C0", (shared_layer,), strat
            )
        except (KeyError, FileNotFoundError):
            continue
        p_s = LinearProbeWithLogits(
            C=best_C,
            class_weight=cfg.probe.class_weight,
            standardize=cfg.probe.standardize,
            max_iter=cfg.probe.max_iter,
            solver=cfg.probe.solver,
            seed=cfg.probe.seed,
        ).fit(X_trs[shared_layer], y_trs)
        shared_layer_pooling[strat] = {
            "layer": shared_layer,
            "C": best_C,
            "dev_auroc": binary_auroc(y_dvs, p_s.score_logits(X_dvs[shared_layer])),
            "state": p_s.state_dict(),
        }

    # Baselines fitted on TRAIN
    tfidf = TfidfTextProbe(
        C=1.0,
        max_features=cfg.probe.tfidf_max_features,
        ngram_range=cfg.probe.tfidf_ngram_range,
        class_weight=cfg.probe.class_weight,
        seed=cfg.probe.seed,
    ).fit(q_tr, y_tr)
    dim_probe = DiffInMeansProbe(seed=cfg.probe.seed).fit(X_tr[best_layer], y_tr)

    cal_logits = best_probe.score_logits(X_cal[best_layer])
    np_all = calibrate_np_threshold(
        cal_logits[y_cal == 0],
        budget_B=cfg.stats.np_budget_B,
        delta=cfg.stats.np_delta,
    )
    cal_split_rows = {
        str(r["question_id"]): r
        for r in json.loads(
            (manifests_dir / f"split_{args.cal_partition}.json").read_text(encoding="utf-8")
        )
    }
    cal_cids = [str(cal_split_rows[q]["cluster_id"]) for q in cal_qids]
    rep_idx = select_cluster_representative_indices(cal_qids, cal_cids)
    y_cal_rep = y_cal[rep_idx]
    logits_cal_rep = cal_logits[rep_idx]
    np_cluster_rep = calibrate_np_threshold(
        logits_cal_rep[y_cal_rep == 0],
        budget_B=cfg.stats.np_budget_B,
        delta=cfg.stats.np_delta,
    )
    np_receipt = np_cluster_rep if args.cluster_rep_calibration else np_all

    tfidf_cal_logits = tfidf.score_logits(
        [
            r["question"]
            for r in cal_split_rows.values()
            if r["question_id"] in set(cal_qids)
        ]
    )

    artifact = {
        "selected_strategy": args.strategy,
        "calibration_partition": args.cal_partition,
        "calibration_mode": "cluster_representative" if args.cluster_rep_calibration else "all_items",
        "calibration_role": (
            "INDEPENDENT_SOURCE_CALIBRATION"
            if args.cal_partition == "calibration"
            else "EXPLORATORY_DEV_PLANNING_CALIBRATION"
        ),
        "selected_layer": best_layer,
        "selected_C": best_C,
        "grid_search": grid,
        "probe_state": best_probe.state_dict(),
        "np_calibration": np_receipt.to_dict(),
        "np_calibration_all_items": np_all.to_dict(),
        "np_calibration_cluster_rep": np_cluster_rep.to_dict(),
        "n_cal_clusters": len(rep_idx),
        "diff_in_means_dev_auroc": binary_auroc(y_dv, dim_probe.score_logits(X_dv[best_layer])),
        "tfidf_dev_auroc": binary_auroc(y_dv, tfidf.score_logits(q_dv)),
        "tfidf_calibration_n_scores": int(tfidf_cal_logits.size),
        "shared_layer_pooling_models": shared_layer_pooling,
    }
    tag_suffix = f"_{args.tag}" if args.tag else ""
    (out_dir / f"frozen_source_{args.strategy}{tag_suffix}.json").write_text(
        json.dumps(artifact, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "selected_layer": best_layer,
                "selected_C": best_C,
                "np_status": np_receipt.status,
                "np_threshold": np_receipt.threshold,
                "np_n0": np_receipt.n0,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
