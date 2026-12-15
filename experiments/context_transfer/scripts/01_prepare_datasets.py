"""Stage 1-2: Prepare clean TriviaQA pool excluding historical R1|R2 and freeze cluster-safe splits."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import config_hash, load_experiment_config
from experiments.context_transfer.src.data_lineage import (
    PartitionSpec,
    assign_cluster_safe_splits,
    build_clean_triviaqa_pool,
    compute_item_clusters,
    load_historical_exclusions,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="experiments/context_transfer/configs/experiment_tierB.yaml",
    )
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    manifests_dir = PROJECT_ROOT / cfg.manifests_dir
    manifests_dir.mkdir(parents=True, exist_ok=True)

    exclusions = load_historical_exclusions(PROJECT_ROOT)
    pool, filter_stats = build_clean_triviaqa_pool(
        exclusions,
        dataset_name=cfg.dataset.dataset_name,
        dataset_config=cfg.dataset.dataset_config,
        split=cfg.dataset.primary_split,
    )
    cluster_ids, cluster_diag = compute_item_clusters(
        pool,
        near_dup_jaccard_threshold=cfg.dataset.near_dup_jaccard_threshold,
    )

    specs = [
        PartitionSpec("smoke", cfg.dataset.n_smoke),
        PartitionSpec("pilot", cfg.dataset.n_pilot),
        PartitionSpec("train", cfg.dataset.n_train),
        PartitionSpec("dev", cfg.dataset.n_dev),
        PartitionSpec("calibration", cfg.dataset.n_calibration),
        PartitionSpec("test", cfg.dataset.n_test),
    ]
    assigned, split_meta = assign_cluster_safe_splits(
        pool, cluster_ids, specs, seed=cfg.dataset.seed
    )

    for split_name, rows in assigned.items():
        out_p = manifests_dir / f"split_{split_name}.json"
        out_p.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = {
        "config_sha256": config_hash(cfg),
        "exclusions": {
            "round1_count": exclusions.round1_count,
            "round2_count": exclusions.round2_count,
            "overlap_r1_r2": exclusions.overlap_r1_r2,
            "total_excluded_qids": len(exclusions.excluded_qids),
            "canary_subset_verified": exclusions.canary_subset_verified,
            "t960_same_qids_verified": exclusions.t960_same_qids_verified,
        },
        "filter_stats": filter_stats,
        "cluster_diagnostics": cluster_diag,
        "split_metadata": split_meta,
    }
    (manifests_dir / "dataset_lineage_manifest.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
