"""Command-line orchestration for the E4-R Phase 2 screening run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[4]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.beyond_global_auroc.e4r_dev.eligibility.accounting import (
    build_decision,
    selection_bias_summary,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.exposure import (
    ExposureDataset,
    reconstruct_exposure_dataset,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.reporting import (
    run_verification_commands,
    write_all_outputs,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.screening import run_screening
from experiments.beyond_global_auroc.e4r_dev.triviaqa_replay import replay

PACKAGE_REL = "experiments/beyond_global_auroc/e4r_dev/eligibility"
DEFAULT_PARQUET = (
    Path.home()
    / ".cache"
    / "huggingface"
    / "hub"
    / "datasets--mandarjoshi--trivia_qa"
    / "snapshots"
    / "0f7faf33a3908546c6fd5b73a660e0f8ff173c2f"
    / "rc.nocontext"
    / "validation-00000-of-00001.parquet"
)


class Phase2Error(RuntimeError):
    """Raised when Phase 2 cannot produce a clean, reproducible output set."""


def validate_output_destination(repo_root: Path | str, output_dir: Path | str) -> Path:
    repo = Path(repo_root).resolve()
    out = Path(output_dir).resolve()
    if out == repo or repo in out.parents:
        raise Phase2Error("Phase 2 outputs must be written outside the public worktree")
    if out.exists() and any(out.iterdir()):
        raise Phase2Error(
            "Phase 2 output directory must be empty or absent; use a new destination"
        )
    return out


def check_clean_package(repo_root: Path | str) -> None:
    repo = Path(repo_root).resolve()
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", PACKAGE_REL],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise Phase2Error("unable to verify committed Phase 2 package source")
    if result.stdout.strip():
        raise Phase2Error(
            "Phase 2 package source has uncommitted changes; commit code before "
            "generating scientific outputs"
        )


def exposure_coverage_is_complete(dataset: ExposureDataset) -> bool:
    reconstruction = dataset.diagnostics["reconstruction"]
    verdicts = dataset.diagnostics["preflight_verdicts"]
    variants = reconstruction["prompt_variant_diagnostics"]
    variants_complete = len(variants) == 4 and all(
        entry.get("matches_split_question_ids") is True for entry in variants.values()
    )
    return bool(
        verdicts["input_integrity"] == "MATCHED"
        and verdicts["assignment_replay_core_match"]
        and verdicts["residual_accounting"] == "RECONCILED"
        and reconstruction["assignment_digest_matches"]
        and reconstruction["initial_residual_exposure_qid_overlap"] == 0
        and variants_complete
    )


def run_phase2(
    *,
    repo_root: Path | str,
    parquet_path: Path | str,
    output_dir: Path | str,
    preflight_dir: Path | str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).resolve()
    parquet = Path(parquet_path).resolve()
    out = validate_output_destination(repo, output_dir)
    check_clean_package(repo)
    preflight = (
        Path(preflight_dir).resolve()
        if preflight_dir is not None
        else out / "phase2_replay_preflight"
    )
    if preflight == repo or repo in preflight.parents:
        raise Phase2Error("S0 preflight outputs must be outside the public worktree")
    out.mkdir(parents=True, exist_ok=True)
    test_results = run_verification_commands(repo, out)
    if not test_results["test_summary"]["all_checks_passed"]:
        raise Phase2Error("Phase 2 pytest/ruff verification did not pass")
    dataset = reconstruct_exposure_dataset(
        repo_root=repo,
        parquet_path=parquet,
        preflight_dir=preflight,
    )
    run = run_screening(
        dataset.residual,
        dataset.exposures,
        dataset.ambiguity_catalog,
    )
    selection = selection_bias_summary(
        dataset.residual,
        dataset.ambiguity_catalog,
        run.conservative,
    )
    coverage_complete = exposure_coverage_is_complete(dataset)
    eligibility = replay.eligibility_result(None)
    decision = build_decision(
        residual_questions=len(dataset.residual),
        historical_clusters=dataset.diagnostics["reconstruction"][
            "residual_historical_clusters"
        ],
        run=run,
        exposure_coverage_complete=coverage_complete,
        certification_status=str(eligibility["status"]),
        s0_passed=True,
    )
    paths = write_all_outputs(
        repo=repo,
        output_dir=out,
        dataset=dataset,
        run=run,
        decision=decision,
        selection_bias=selection,
        test_results=test_results,
        parquet_path=parquet,
    )
    return {
        "output_dir": str(out),
        "preflight_dir": str(preflight),
        "decision": decision.decision,
        "decision_label": decision.label,
        "conservative_questions_remaining": decision.conservative_questions_remaining,
        "conservative_components_remaining": decision.conservative_components_remaining,
        "conservative_capacity": decision.conservative_capacity,
        "historical_capacity": decision.historical_capacity,
        "exposure_coverage_complete": coverage_complete,
        "certification_status": decision.certification_status,
        "test_summary": test_results["test_summary"],
        "written_outputs": len(paths),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=str(PROJECT_ROOT))
    parser.add_argument("--parquet", default=str(DEFAULT_PARQUET))
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--preflight-dir", default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = run_phase2(
            repo_root=args.repo_root,
            parquet_path=args.parquet,
            output_dir=args.output_dir,
            preflight_dir=args.preflight_dir,
        )
    except (Phase2Error, replay.ReplayError) as exc:
        print(
            json.dumps(
                {"status": "BLOCKED", "error": str(exc)},
                indent=2,
                sort_keys=True,
            )
        )
        return 1
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
