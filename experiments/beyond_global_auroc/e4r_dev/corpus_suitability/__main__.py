"""CLI runner for Phase 3D offline corpus-suitability evaluation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import (
    load_sharded_index,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_suitability.reporting import (
    write_suitability_outputs,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_suitability.suitability import (
    evaluate_corpus_suitability,
    evaluate_title_pool_coverage,
    load_corpus_normalized_titles,
    load_disjoint_triviaqa_train_sample,
)

DEFAULT_TQA_DIR = (
    Path.home()
    / ".cache"
    / "huggingface"
    / "hub"
    / "datasets--mandarjoshi--trivia_qa"
    / "snapshots"
    / "0f7faf33a3908546c6fd5b73a660e0f8ff173c2f"
    / "rc.nocontext"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--train-parquet",
        type=Path,
        default=DEFAULT_TQA_DIR / "train-00000-of-00001.parquet",
    )
    parser.add_argument(
        "--validation-parquet",
        type=Path,
        default=DEFAULT_TQA_DIR / "validation-00000-of-00001.parquet",
    )
    parser.add_argument("--sample-size", type=int, default=500)
    parser.add_argument("--seed", type=int, default=20261221)
    args = parser.parse_args(argv)

    clean_train, sample, stats = load_disjoint_triviaqa_train_sample(
        args.train_parquet,
        args.validation_parquet,
        sample_size=args.sample_size,
        seed=args.seed,
    )
    titles = load_corpus_normalized_titles(args.index_dir / "passages.sqlite")
    pool_title_cov = evaluate_title_pool_coverage(clean_train, titles)

    with load_sharded_index(args.index_dir, verify_integrity=True) as idx:
        report, per_query = evaluate_corpus_suitability(
            idx,
            sample,
            train_filter_stats=stats,
            pool_title_coverage=pool_title_cov,
        )
    write_suitability_outputs(args.out_dir, report, per_query)
    print(
        json.dumps(
            {
                "verdict": report["retrieval_suitability"]["verdict"],
                "pool_either_title_rate": pool_title_cov["either_entity_title_rate"],
                "non_tautological_top4_rate": report["retrieval_suitability"][
                    "non_tautological_alias"
                ]["hit_at_top4_rate"],
                "non_tautological_rescue_rate": report["retrieval_suitability"][
                    "non_tautological_alias"
                ]["rank1_miss_top4_rescue_rate"],
                "strict_top4_rate": report["retrieval_suitability"][
                    "strict_token_alias"
                ]["hit_at_top4_rate"],
                "strict_rank1_miss_rescue_rate": report["retrieval_suitability"][
                    "strict_token_alias"
                ]["rank1_miss_top4_rescue_rate"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
