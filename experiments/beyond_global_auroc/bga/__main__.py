"""Command line for the local programme."""

from __future__ import annotations

import argparse
import sys

from bga.run_programme import run_all, run_power_screen, run_subgroup_screen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Beyond Global AUROC local programme")
    parser.add_argument(
        "command",
        choices=[
            "run-all",
            "inventory",
            "validate",
            "reproduce",
            "decompose",
            "fit",
            "evaluate-dev",
            "assign",
            "infer",
            "blind",
            "adjudicate",
            "within",
            "power",
            "power-screen",
            "subgroup-screen",
            "freeze",
            "score-once",
            "report",
        ],
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--n-studies", type=int, default=1000)
    parser.add_argument("--n-boot", type=int, default=120)
    parser.add_argument("--n-jobs", type=int, default=1)
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--with-claim-b", action="store_true")
    parser.add_argument("--n-reps", type=int, default=200)
    args = parser.parse_args(argv)
    if args.command == "subgroup-screen":
        run_subgroup_screen(n_reps=args.n_reps, seed=args.seed)
        return 0
    if args.command == "power-screen":
        run_power_screen(
            args.n_studies,
            seed=args.seed,
            n_boot=args.n_boot,
            n_jobs=args.n_jobs,
            with_claim_b=args.with_claim_b,
        )
        return 0
    if args.command in {"adjudicate"}:
        print("BLOCKED: no human grades will be simulated")
        return 3
    if args.command in {"assign", "infer"} and args.dry_run:
        print("BLOCKED: dry run does not call a model or invent passages")
        return 3
    if args.command == "score-once" and args.dry_run:
        print("FIXTURE_ONLY: a local digest check is not a custodian")
        return 3
    # Every scientific command goes through the same archived-score programme.
    # Blocked stages are recorded inside the bundle rather than replaced.
    run_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
