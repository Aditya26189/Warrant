"""CLI entrypoint for Warrant E4-R Phase 3C real-corpus CPU integration."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

from .reporting import run_phase3c_suite


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def main(argv: Sequence[str] | None = None) -> int:
    """Execute Phase 3C validation and generate private deliverables."""
    parser = argparse.ArgumentParser(
        prog="python -m experiments.beyond_global_auroc.e4r_dev.corpus_integration",
        description=(
            "Verify pinned WikiText-103 Parquet inputs, build bounded sharded global "
            "BM25 index, run prefix/full parity checks, and emit Phase 3C deliverables."
        ),
    )
    parser.add_argument(
        "--corpus-dir",
        required=True,
        type=Path,
        help="Private directory containing verified train-00000/1-of-00002.parquet files.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Absent or empty private output directory outside Git for deliverables.",
    )
    parser.add_argument(
        "--index-dir",
        type=Path,
        default=None,
        help="Optional separate private directory outside Git for the full sharded index.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_default_repo_root(),
        help="Repository root directory.",
    )
    parser.add_argument(
        "--max-passages-per-shard",
        type=int,
        default=50_000,
        help="Bounded passages held per shard buffer during Pass 1 build.",
    )
    args = parser.parse_args(argv)

    out = run_phase3c_suite(
        repo_root=args.repo_root,
        corpus_dir=args.corpus_dir,
        output_dir=args.output_dir,
        index_output_dir=args.index_dir,
        max_passages_per_shard=args.max_passages_per_shard,
    )
    sys.stdout.write(f"Phase 3C deliverables written to: {out}\n")
    sys.stdout.write((out / "decision.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
