"""Phase 3C bounded real-corpus runner, resource profiler, and 6-deliverable writer."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any
import xml.etree.ElementTree as ET

from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    RetrievalPipelineConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    assert_authorized_path,
    canonical_json_dumps,
    capture_environment,
    capture_source_provenance,
    package_file_hashes,
    sha256_file,
    sha256_text,
    utc_now,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.reporting import (
    validate_output_destination,
)
from .contract_audit import PHASE3B_PACKAGE_REL, verify_phase3b_contract
from .diagnostics import (
    build_frozen_query_manifest,
    collect_prefix_until_passages,
    evaluate_full_index_suite,
    verify_prefix_exhaustive_brute_force,
    write_coverage_csv,
)
from .sharded_index import (
    ResourceBudget,
    ResourceBudgetExceededError,
    build_sharded_bm25_index,
)
from .wikitext_stream import (
    PINNED_CONFIG,
    PINNED_DATASET_ID,
    PINNED_LICENSE,
    PINNED_REVISION,
    StreamAccounting,
    iter_streamed_articles,
    verify_pinned_wikitext_files,
)

PHASE3C_PACKAGE_REL = "experiments/beyond_global_auroc/e4r_dev/corpus_integration"


def _run_subprocess(
    cmd: list[str], *, cwd: Path, log_path: Path
) -> dict[str, Any]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    elapsed = time.perf_counter() - t0
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        f"$ {' '.join(cmd)}\nexit_code={proc.returncode}\n"
        f"elapsed_seconds={elapsed:.4f}\n=== STDOUT ===\n{proc.stdout}\n"
        f"=== STDERR ===\n{proc.stderr}\n",
        encoding="utf-8",
        newline="\n",
    )
    return {
        "command": cmd,
        "command_str": " ".join(cmd),
        "exit_code": proc.returncode,
        "elapsed_seconds": elapsed,
        "log_file": log_path.name,
    }


def _parse_junit_xml(junit_path: Path) -> dict[str, Any]:
    if not junit_path.exists():
        return {
            "collected": 0,
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "errors": 1,
            "cases": [],
        }
    tree = ET.parse(junit_path)
    cases: list[dict[str, Any]] = []
    passed = failed = skipped = errors = 0
    for tc in tree.getroot().iter("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        duration = float(tc.attrib.get("time", "0.0"))
        if tc.find("failure") is not None:
            status = "failed"
            failed += 1
        elif tc.find("error") is not None:
            status = "error"
            errors += 1
        elif tc.find("skipped") is not None:
            status = "skipped"
            skipped += 1
        else:
            status = "passed"
            passed += 1
        cases.append(
            {
                "node": f"{classname}::{name}" if classname else name,
                "status": status,
                "duration_seconds": duration,
            }
        )
    return {
        "collected": len(cases),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "errors": errors,
        "cases": cases,
    }


def _build_decision_md(
    *,
    headline: str,
    contract: dict[str, Any],
    phase3c_tests: dict[str, Any],
    prefix_10k: dict[str, Any],
    prefix_100k: dict[str, Any] | None,
    full_build: dict[str, Any] | None,
    full_eval: dict[str, Any] | None,
    row_accounting: dict[str, Any] | None,
    largest_verified_desc: str,
    unresolved_risk: str,
    smallest_next_action: str,
) -> str:
    ord12 = full_eval["ordinary_12_panel"] if full_eval else {}
    ks = full_eval["known_source_diagnostics"] if full_eval else {}
    title_ks = ks.get("title", {})
    p8_ks = ks.get("prefix8", {})
    lines = [
        headline,
        "",
        "## Phase 3C Real-Corpus Integration Decision",
        "",
        f"- **Phase 3B Reference Commit**: `{contract['head_commit']}` "
        f"(matches `59d9f374b2f6e1270e0db7156ad40ac748324c64`: "
        f"`{contract['head_matches_phase3b_reference']}`)",
        f"- **Phase 3B Config Digest**: `{contract['config_sha256']}` "
        f"(matches: `{contract['config_sha256_matches']}`)",
        f"- **Phase 3C Regression Suite**: `{phase3c_tests['passed']}/{phase3c_tests['collected']}` passed "
        f"(failed={phase3c_tests['failed']}, skipped={phase3c_tests['skipped']}, "
        f"ruff_exit={phase3c_tests['ruff_exit_code']})",
        f"- **Prefix 10k Exhaustive Brute-Force Check (`REAL_CORPUS_ENGINEERING_PREFIX_ONLY`)**: "
        f"`{prefix_10k['nontrivial_positive_hit_queries']}` nontrivial queries, "
        f"max diff `{prefix_10k['max_score_diff_vs_brute_force']:.2e}`, "
        f"top-50 mismatches `{prefix_10k['top50_id_mismatches']}`, "
        f"top-4 mismatches `{prefix_10k['top4_candidate_id_mismatches']}`",
    ]
    if prefix_100k is not None:
        lines.append(
            f"- **Prefix 100k Resource Measurement**: "
            f"`{prefix_100k['n_passages_global']:,}` passages across "
            f"`{prefix_100k['n_articles']:,}` articles, "
            f"build `{prefix_100k['total_build_seconds']:.2f}s`, "
            f"disk `{prefix_100k['index_disk_mb']:.2f} MB`, "
            f"peak RSS delta `{prefix_100k['peak_rss_delta_mb']:.2f} MB`"
        )
    if row_accounting is not None:
        lines.append(
            f"- **WikiText-103 Row & Article Accounting**: "
            f"`{row_accounting['total_rows_read']:,}` rows read, "
            f"`row_accounting_exact={row_accounting['row_accounting_exact']}`, "
            f"`{row_accounting['articles_emitted']:,}` non-empty articles "
            f"(`{row_accounting['duplicate_title_articles']}` duplicate titles, "
            f"`{row_accounting['articles_spanning_files']}` file-spanning articles)"
        )
    if full_build is not None and full_eval is not None:
        ret_lat = full_eval["warm_query_latencies"]["retrieval_only_ms"]
        e2e_lat = full_eval["warm_query_latencies"]["end_to_end_ms"]
        lines.extend(
            [
                f"- **Full Corpus Index (`REAL_CORPUS_ENGINEERING`)**: "
                f"`{full_build['n_passages_global']:,}` passages, "
                f"`{full_build['n_shards']}` shards, "
                f"build `{full_build['total_build_seconds']:.2f}s`, "
                f"disk `{full_build['index_disk_mb']:.2f} MB`, "
                f"peak RSS `{full_build['peak_rss_mb']:.2f} MB` "
                f"(delta `+{full_build['peak_rss_delta_mb']:.2f} MB`)",
                f"- **Reload & Cross-Process Parity**: "
                f"reload_mismatches=`{full_eval['reload_parity']['id_or_digest_mismatches']}`, "
                f"child_mismatches=`{full_eval['cross_process_parity']['id_or_digest_mismatches']}`, "
                f"source_span_verified=`{full_eval['source_span_resolution']['all_spans_verified']}`",
                f"- **Latencies (Cold First Query vs Warm Panel N={full_eval['warm_query_latencies']['sample_size']})**: "
                f"cold ret/e2e=`{full_eval['cold_start']['cold_first_query_retrieval_only_ms']:.2f} / "
                f"{full_eval['cold_start']['cold_first_query_end_to_end_ms']:.2f} ms`; "
                f"warm retrieval median/p95=`{ret_lat['median_ms']:.2f} / {ret_lat['p95_ms']:.2f} ms`; "
                f"warm end-to-end median/p95=`{e2e_lat['median_ms']:.2f} / {e2e_lat['p95_ms']:.2f} ms`",
                f"- **Known-Source Diagnostics (Deliberately Easy 128 Articles, Non-QA)**: "
                f"title `@1/@4/@50 = {title_ks.get('hit_at_1')}/{title_ks.get('hit_at_4')}/{title_ks.get('hit_at_50')}` out of `{title_ks.get('total')}`; "
                f"prefix-8 `@1/@4/@50 = {p8_ks.get('hit_at_1')}/{p8_ks.get('hit_at_4')}/{p8_ks.get('hit_at_50')}` out of `{p8_ks.get('total')}`",
                f"- **Ordinary 12 Panel (Candidate Population Coverage Only)**: "
                f"`{ord12.get('with_any_candidate')}/12` >=1 candidate, "
                f"`{ord12.get('with_all_4_candidates')}/12` 4/4 candidates, "
                f"`{ord12.get('with_raw_top50_full')}/12` 50/50 raw hits, "
                f"attrition exact={ord12.get('total_exact_dups_removed')}, "
                f"near={ord12.get('total_near_dups_removed')}, "
                f"repeated_article_queries={ord12.get('queries_with_repeated_articles')}/12",
            ]
        )

    lines.extend(
        [
            "",
            "## Summary Boundary & Gates",
            "",
            f"- **Primary Corpus Limitation**: `{PINNED_DATASET_ID}` (`{PINNED_CONFIG}`) "
            "is a ~29k-article unscreened language-modeling snapshot (filtered for clean "
            "Wikipedia Good/Featured text), NOT full Wikipedia; retrieval speed or hit "
            "rates here do NOT measure TriviaQA scientific relevance or sufficiency.",
            f"- **Largest verified index**: {largest_verified_desc}",
            f"- **Unresolved risk**: {unresolved_risk}",
            f"- **Smallest next action**: {smallest_next_action}",
            "",
            "```text",
            "No GPU, no cohort selection, no inference.",
            "Independent eligibility: UNKNOWN",
            "B1: UNRESOLVED",
            "B4: LOCKED",
            "Publication: NOT_CLEARED",
            "```",
        ]
    )
    return "\n".join(lines) + "\n"


def run_phase3c_suite(
    *,
    repo_root: Path,
    corpus_dir: Path | str,
    output_dir: Path | str,
    index_output_dir: Path | str | None = None,
    max_passages_per_shard: int = 50_000,
    config: RetrievalPipelineConfig | None = None,
) -> Path:
    """Execute complete Phase 3C bounded real-corpus integration and write deliverables."""
    cfg = config or RetrievalPipelineConfig()
    repo = repo_root.resolve()
    out = validate_output_destination(repo, output_dir)
    out.mkdir(parents=True, exist_ok=True)
    logs_dir = out / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    resolved_corpus_dir = assert_authorized_path(corpus_dir, context="Phase 3C corpus")
    if index_output_dir is None:
        index_root = assert_authorized_path(
            out / "full_index", context="Phase 3C full index"
        )
    else:
        index_root = validate_output_destination(repo, index_output_dir)

    env = capture_environment()

    # 1. Verify Phase 3B contract, readable diff outside retrieval/, and tests.
    contract = verify_phase3b_contract(
        repo_root=repo, logs_dir=logs_dir, run_phase3b_tests=True
    )

    # 2. Verify Phase 3C own unit tests & lint cleanly before full build.
    ruff_bin = shutil.which("ruff")
    ruff_cmd = (
        [ruff_bin, "check", PHASE3C_PACKAGE_REL, "--no-cache"]
        if ruff_bin
        else [sys.executable, "-m", "ruff", "check", PHASE3C_PACKAGE_REL, "--no-cache"]
    )
    ruff_res = _run_subprocess(ruff_cmd, cwd=repo, log_path=logs_dir / "ruff_phase3c.log")

    with tempfile.TemporaryDirectory(prefix="e4r_phase3c_pytest_") as tmp_py:
        tmp_path = Path(tmp_py)
        junit_xml = tmp_path / "junit.xml"
        basetemp = tmp_path / "basetemp"
        pytest_cmd = [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            f"{PHASE3C_PACKAGE_REL}/tests",
            "-ra",
            "-vv",
            "-p",
            "no:cacheprovider",
            f"--basetemp={basetemp}",
            f"--junitxml={junit_xml}",
        ]
        pytest_run = _run_subprocess(
            pytest_cmd, cwd=repo, log_path=logs_dir / "pytest_phase3c.log"
        )
        phase3c_tests = {
            "command_str": pytest_run["command_str"],
            "pytest_exit_code": pytest_run["exit_code"],
            "ruff_exit_code": ruff_res["exit_code"],
            "elapsed_seconds": pytest_run["elapsed_seconds"],
            **_parse_junit_xml(junit_xml),
        }

    # 3. Verify pinned WikiText-103 parquet SHA-256 digests prior to parsing.
    verified_files = verify_pinned_wikitext_files(resolved_corpus_dir)
    parquet_paths = [Path(row["path"]) for row in verified_files]

    # Freeze initial RAM & disk limits before prefix/full indexing.
    initial_budget = ResourceBudget.freeze(
        out, ram_fraction_cap=0.60, disk_preserve_fraction=0.20
    )

    # 4. Deterministic prefix benchmarks & 10k exhaustive brute-force verification.
    with tempfile.TemporaryDirectory(prefix="e4r_phase3c_pfx_") as tmp_pfx:
        pfx_root = Path(tmp_pfx)
        pfx10k_dir = pfx_root / "prefix_10k"
        prefix_10k = verify_prefix_exhaustive_brute_force(
            parquet_paths, prefix_dir=pfx10k_dir, target_passages=10_000, config=cfg
        )
        # Clean 10k dir cleanly before testing 100k prefix so disk overhead stays minimal.
        shutil.rmtree(pfx10k_dir, ignore_errors=False)

        pfx100k_dir = pfx_root / "prefix_100k"
        arts_100k, _, acc_100k = collect_prefix_until_passages(
            parquet_paths, target_passages=100_000, config=cfg
        )
        budget_100k = ResourceBudget.freeze(pfx_root)
        prefix_100k = build_sharded_bm25_index(
            arts_100k,
            output_dir=pfx100k_dir,
            max_passages_per_shard=max_passages_per_shard,
            config=cfg,
            budget=budget_100k,
        )
        prefix_100k["prefix_accounting"] = acc_100k.to_dict()
        shutil.rmtree(pfx100k_dir, ignore_errors=False)

    # 5. Stream & build full pinned WikiText-103 corpus index under bounded budget.
    full_budget = ResourceBudget.freeze(index_root)
    full_accounting = StreamAccounting(files_verified=verified_files)
    full_build: dict[str, Any] | None = None
    full_eval: dict[str, Any] | None = None
    coverage_rows: list[dict[str, Any]] = []
    manifest_entries: list[dict[str, Any]] = []
    budget_halted = False
    budget_error_msg: str | None = None

    try:
        articles_stream = iter_streamed_articles(
            parquet_paths,
            accounting=full_accounting,
            corpus_id=PINNED_CONFIG,
            source_revision=PINNED_REVISION,
        )
        full_build = build_sharded_bm25_index(
            articles_stream,
            output_dir=index_root,
            corpus_id=PINNED_CONFIG,
            source_revision=PINNED_REVISION,
            max_passages_per_shard=max_passages_per_shard,
            config=cfg,
            budget=full_budget,
        )
    except ResourceBudgetExceededError as exc:
        budget_halted = True
        budget_error_msg = str(exc)

    row_acct_dict = full_accounting.to_dict()

    if full_build is not None and not budget_halted:
        manifest_entries, sealed_origins = build_frozen_query_manifest(
            passages_db_path=index_root / "passages.sqlite",
            config=cfg,
            known_source_count=128,
        )
        full_eval, coverage_rows = evaluate_full_index_suite(
            repo_root=repo,
            parquet_paths=parquet_paths,
            index_dir=index_root,
            output_dir=out,
            manifest_entries=manifest_entries,
            sealed_origins=sealed_origins,
        )

    tests_ok = (
        phase3c_tests["ruff_exit_code"] == 0
        and phase3c_tests["pytest_exit_code"] == 0
        and phase3c_tests["collected"] > 0
        and phase3c_tests["failed"] == 0
        and phase3c_tests["errors"] == 0
        and phase3c_tests["skipped"] == 0
    )
    prefix_ok = prefix_10k["exhaustive_prefix_parity_pass"] is True

    if budget_halted:
        if prefix_ok and prefix_100k is not None:
            headline = "PARTIAL_ENGINEERING_ONLY"
            largest_desc = (
                f"prefix_100k ({prefix_100k['n_passages_global']:,} passages, "
                f"full build halted cleanly by resource cap: {budget_error_msg})"
            )
        else:
            headline = "BLOCKED"
            largest_desc = f"none (resource limit: {budget_error_msg})"
    elif (
        full_build is not None
        and full_eval is not None
        and tests_ok
        and prefix_ok
        and row_acct_dict["row_accounting_exact"]
        and row_acct_dict["total_rows_read"] == 1_801_350
        and row_acct_dict["articles_spanning_files"] > 0
        and full_eval["reload_parity"]["pass"]
        and full_eval["cross_process_parity"]["pass"]
        and full_eval["source_span_resolution"]["all_spans_verified"]
    ):
        headline = "FULL_CORPUS_ENGINEERING_PASS"
        largest_desc = (
            f"Full `{PINNED_DATASET_ID}/{PINNED_CONFIG}` training split: "
            f"`{full_build['n_passages_global']:,}` passages across "
            f"`{full_build['n_articles']:,}` articles and `{full_build['n_shards']}` "
            f"shards (`{full_build['index_disk_mb']:.2f} MB` on disk, peak RSS delta "
            f"`+{full_build['peak_rss_delta_mb']:.2f} MB`)."
        )
    else:
        headline = "FAILED"
        largest_desc = "Full build ran but one or more integrity/test/parity checks failed."

    unresolved_risk = (
        "WikiText-103 is a small filtered encyclopedia/language-modeling dataset "
        "(29,444 articles) whose factual coverage for TriviaQA entities and "
        "natural question difficulty relative to TriviaQA/Wiki evidence remains unmeasured."
    )
    smallest_next_action = (
        "Conduct offline retrieval-coverage and corpus-suitability evaluation (or "
        "complete independent cohort eligibility certification) prior to authorizing "
        "any Phase 4 GPU smoke execution."
    )

    input_manifest = {
        "dataset_id": PINNED_DATASET_ID,
        "config": PINNED_CONFIG,
        "pinned_revision": PINNED_REVISION,
        "license_attribution": PINNED_LICENSE,
        "source_note": (
            "Unscreened WikiText-103 raw training split for Phase 3C engineering only; "
            "not redistributed and not validated as full Wikipedia or scientific QA corpus."
        ),
        "files": verified_files,
        "row_accounting": row_acct_dict,
        "frozen_config": cfg.to_dict(),
        "frozen_config_sha256": cfg.config_sha256(),
        "frozen_query_manifest_count": len(manifest_entries),
        "frozen_query_manifest_sha256": sha256_text(
            json.dumps(manifest_entries, sort_keys=True, separators=(",", ":"))
        ),
    }
    resource_profile = {
        "environment": env,
        "initial_budget": initial_budget.to_dict(),
        "synthetic_reference_disclaimer": (
            "Measurements below are REAL_CORPUS_ENGINEERING on WikiText-103 raw, "
            "distinct from Phase 3B SYNTHETIC_ENGINEERING projections."
        ),
        "prefix_10k": {
            "evidence_classification": "REAL_CORPUS_ENGINEERING",
            **prefix_10k["build_stats"],
        },
        "prefix_100k": {
            "evidence_classification": "REAL_CORPUS_ENGINEERING",
            **prefix_100k,
        },
        "full_corpus_budget": full_budget.to_dict(),
        "full_corpus_build": full_build,
        "budget_halted": budget_halted,
        "budget_halt_reason": budget_error_msg,
        "full_corpus_query_latencies": (
            {
                "cold_start": full_eval["cold_start"],
                "warm_query_latencies": full_eval["warm_query_latencies"],
                "child_process_rss_mb": {
                    "baseline": full_eval["cross_process_parity"]["child_baseline_rss_mb"],
                    "peak": full_eval["cross_process_parity"]["child_peak_rss_mb"],
                    "delta": full_eval["cross_process_parity"]["child_peak_rss_delta_mb"],
                },
            }
            if full_eval is not None
            else None
        ),
    }
    retrieval_validation = {
        "headline": headline,
        "phase3b_contract_audit": contract,
        "phase3c_tests_and_lint": phase3c_tests,
        "prefix_10k_exhaustive_brute_force": prefix_10k,
        "full_corpus_evaluation": full_eval,
    }

    write_coverage_csv(out / "coverage.csv", coverage_rows)
    (out / "input_manifest.json").write_text(
        canonical_json_dumps(input_manifest), encoding="utf-8", newline="\n"
    )
    (out / "resource_profile.json").write_text(
        canonical_json_dumps(resource_profile), encoding="utf-8", newline="\n"
    )
    (out / "retrieval_validation.json").write_text(
        canonical_json_dumps(retrieval_validation), encoding="utf-8", newline="\n"
    )
    (out / "decision.md").write_text(
        _build_decision_md(
            headline=headline,
            contract=contract,
            phase3c_tests=phase3c_tests,
            prefix_10k=prefix_10k,
            prefix_100k=prefix_100k,
            full_build=full_build,
            full_eval=full_eval,
            row_accounting=row_acct_dict,
            largest_verified_desc=largest_desc,
            unresolved_risk=unresolved_risk,
            smallest_next_action=smallest_next_action,
        ),
        encoding="utf-8",
        newline="\n",
    )

    artifact_digests = {
        p.relative_to(out).as_posix(): {
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        }
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.name != "digest_manifest.json" and "full_index" not in p.parts
    }

    manifest = {
        "schema": "e4r-phase3c-deliverables-manifest-v1",
        "generated_at_utc": utc_now(),
        "headline": headline,
        "phase3b_provenance": capture_source_provenance(repo, PHASE3B_PACKAGE_REL),
        "phase3c_provenance": {
            "package_path": PHASE3C_PACKAGE_REL,
            "package_file_sha256": package_file_hashes(repo, PHASE3C_PACKAGE_REL),
            **capture_source_provenance(repo, PHASE3C_PACKAGE_REL),
        },
        "full_index_manifest_digest": (
            full_build["manifest_digest"] if full_build is not None else None
        ),
        "artifacts": artifact_digests,
    }
    (out / "digest_manifest.json").write_text(
        canonical_json_dumps(manifest), encoding="utf-8", newline="\n"
    )
    return out
