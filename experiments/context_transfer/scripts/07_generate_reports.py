"""Stage 15-16: Verify artifact arithmetic and generate Tables 1-5 and Figures 1-7."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.reproducibility import (
    generate_publication_figures,
    generate_publication_tables,
    verify_artifact_arithmetic,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--eval-json", required=True)
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    eval_art = json.loads(Path(args.eval_json).read_text(encoding="utf-8"))
    ver = verify_artifact_arithmetic(eval_art)
    if not ver["all_passed"]:
        raise SystemExit(f"Arithmetic verification FAILED: {json.dumps(ver, indent=2)}")

    reports_dir = PROJECT_ROOT / cfg.reports_dir
    tables = generate_publication_tables(eval_art, reports_dir)
    figs = generate_publication_figures(eval_art, reports_dir / "figures")
    (reports_dir / "arithmetic_verification.json").write_text(
        json.dumps(ver, indent=2), encoding="utf-8"
    )
    print(json.dumps({"tables": tables["tables_md"], "figures": figs, "verified": True}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
