"""CLI entrypoint for Warrant E4-R Phase 3B synthetic verification & deliverables."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

from .reporting import run_phase3b_suite


def _default_repo_root() -> Path:
    # .../experiments/beyond_global_auroc/e4r_dev/retrieval/__main__.py -> repo root
    return Path(__file__).resolve().parents[4]


def main(argv: Sequence[str] | None = None) -> int:
    """Run Phase 3B validation and generate deliverables outside the git tree."""
    parser = argparse.ArgumentParser(
        prog="python -m experiments.beyond_global_auroc.e4r_dev.retrieval",
        description=(
            "Run Phase 3B deterministic BM25 tests, CPU synthetic benchmarks, "
            "and write deliverables to an external output directory."
        ),
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Absent or empty directory outside the git repository for deliverables.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_default_repo_root(),
        help="Repository root directory (defaults to enclosing Warrant checkout).",
    )
    parser.add_argument(
        "--max-scale",
        type=int,
        default=100_000,
        choices=(1_000, 10_000, 100_000),
        help="Largest synthetic passage benchmark tier to execute on CPU.",
    )
    parser.add_argument(
        "--allow-dirty-package",
        action="store_true",
        help=(
            "Allow dry-run execution when retrieval/ has uncommitted edits "
            "(disabled by default for official Phase 3B evidence)."
        ),
    )
    args = parser.parse_args(argv)

    out_dir = run_phase3b_suite(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        require_clean_package=(not args.allow_dirty_package),
        max_scale=args.max_scale,
    )
    decision_text = (out_dir / "phase3b_decision.md").read_text(encoding="utf-8")
    sys.stdout.write(f"Deliverables written to: {out_dir}\n")
    sys.stdout.write(decision_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
