"""Phase 3B contract verification, git diff capture, and digest parity checks."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    RetrievalPipelineConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import Phase3BError

EXPECTED_PHASE3B_COMMIT = "59d9f374b2f6e1270e0db7156ad40ac748324c64"
EXPECTED_PHASE3B_CONFIG_SHA256 = (
    "53e655cbb5a9b2d25802dda8f019070f545612debd4a2c678e309481052b563a"
)
PHASE3B_PACKAGE_REL = "experiments/beyond_global_auroc/e4r_dev/retrieval"


def _run_cmd(cmd: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def verify_phase3b_contract(
    *,
    repo_root: Path,
    logs_dir: Path | None = None,
    run_phase3b_tests: bool = True,
) -> dict[str, Any]:
    """Verify frozen Phase 3B package, config digest, tests, and readable diffs."""
    repo = repo_root.resolve()
    cfg = RetrievalPipelineConfig()
    actual_cfg_sha = cfg.config_sha256()
    cfg_match = actual_cfg_sha == EXPECTED_PHASE3B_CONFIG_SHA256

    head_proc = _run_cmd(["git", "rev-parse", "HEAD"], cwd=repo)
    head_commit = head_proc.stdout.strip() if head_proc.returncode == 0 else "UNAVAILABLE"

    p3b_head_tree = _run_cmd(
        ["git", "rev-parse", f"HEAD:{PHASE3B_PACKAGE_REL}"], cwd=repo
    )
    p3b_ref_tree = _run_cmd(
        ["git", "rev-parse", f"{EXPECTED_PHASE3B_COMMIT}:{PHASE3B_PACKAGE_REL}"],
        cwd=repo,
    )
    phase3b_tree_matches_ref = (
        p3b_head_tree.returncode == 0
        and p3b_ref_tree.returncode == 0
        and p3b_head_tree.stdout.strip() == p3b_ref_tree.stdout.strip()
    )

    p3b_status = _run_cmd(
        ["git", "status", "--porcelain", "--", PHASE3B_PACKAGE_REL], cwd=repo
    )
    p3b_clean = p3b_status.returncode == 0 and not p3b_status.stdout.strip()

    ext_diff_stat = _run_cmd(
        ["git", "diff", "--stat", "--", ".", f":!{PHASE3B_PACKAGE_REL}"], cwd=repo
    )
    ext_diff_full = _run_cmd(
        ["git", "diff", "--", ".", f":!{PHASE3B_PACKAGE_REL}"], cwd=repo
    )
    if logs_dir is not None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / "external_diff_before_phase3c.patch").write_text(
            ext_diff_full.stdout, encoding="utf-8", newline="\n"
        )

    phase3b_test_log = _run_cmd(
        ["git", "log", "--stat", "-n", "3", "--", PHASE3B_PACKAGE_REL], cwd=repo
    )

    ruff_exit = 0
    pytest_exit = 0
    if run_phase3b_tests:
        ruff_bin = shutil.which("ruff")
        ruff_cmd = (
            [ruff_bin, "check", PHASE3B_PACKAGE_REL, "--no-cache"]
            if ruff_bin
            else [sys.executable, "-m", "ruff", "check", PHASE3B_PACKAGE_REL, "--no-cache"]
        )
        ruff_res = _run_cmd(ruff_cmd, cwd=repo)
        ruff_exit = ruff_res.returncode

        pytest_res = _run_cmd(
            [
                sys.executable,
                "-m",
                "pytest",
                f"{PHASE3B_PACKAGE_REL}/tests",
                "-ra",
                "-q",
                "-p",
                "no:cacheprovider",
            ],
            cwd=repo,
        )
        pytest_exit = pytest_res.returncode
        if logs_dir is not None:
            (logs_dir / "phase3b_regression.log").write_text(
                f"[ruff exit={ruff_exit}]\n{ruff_res.stdout}\n{ruff_res.stderr}\n"
                f"[pytest exit={pytest_exit}]\n{pytest_res.stdout}\n{pytest_res.stderr}\n",
                encoding="utf-8",
                newline="\n",
            )
        if ruff_exit != 0 or pytest_exit != 0:
            raise Phase3BError(
                f"Phase 3B contract regression failed: ruff={ruff_exit}, "
                f"pytest={pytest_exit}"
            )

    if not cfg_match:
        raise Phase3BError(
            f"Phase 3B config_sha256 mismatch: expected {EXPECTED_PHASE3B_CONFIG_SHA256}, "
            f"got {actual_cfg_sha}"
        )

    return {
        "head_commit": head_commit,
        "expected_phase3b_reference_commit": EXPECTED_PHASE3B_COMMIT,
        "head_matches_phase3b_reference": head_commit == EXPECTED_PHASE3B_COMMIT,
        "phase3b_tree_sha256_matches_ref": phase3b_tree_matches_ref,
        "phase3b_package_clean": p3b_clean,
        "config_sha256": actual_cfg_sha,
        "expected_config_sha256": EXPECTED_PHASE3B_CONFIG_SHA256,
        "config_sha256_matches": cfg_match,
        "phase3b_ruff_exit_code": ruff_exit,
        "phase3b_pytest_exit_code": pytest_exit,
        "external_diff_stat": ext_diff_stat.stdout.strip(),
        "phase3b_commit_history": phase3b_test_log.stdout.strip(),
        "phase3c_departures": [
            (
                "Storage and postings engine: replaces full in-memory PassageRecord "
                "materialization with SQLite passage storage plus memory-mapped bounded "
                "per-shard CSR postings using global N, global avgdl, and global DF/IDF."
            ),
            (
                "Tie breaking: enforces explicit (-bm25_score, canonical_passage_id) "
                "string tie-breaking decoupled from shard-local integer row offsets."
            ),
        ],
    }
