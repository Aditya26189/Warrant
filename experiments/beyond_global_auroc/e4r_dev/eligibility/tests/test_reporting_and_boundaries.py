from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ._path_setup import PROJECT_ROOT
from .helpers import make_exposure, make_item
from experiments.beyond_global_auroc.e4r_dev.eligibility import __main__ as cli
from experiments.beyond_global_auroc.e4r_dev.eligibility import reporting
from experiments.beyond_global_auroc.e4r_dev.eligibility.accounting import (
    build_decision,
    selection_bias_summary,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.exposure import (
    ExposureDataset,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.normalization import (
    AmbiguityCatalog,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.reporting import (
    write_all_outputs,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.schema import (
    FIGURE_FILES,
    OUTPUT_FILES,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.screening import run_screening


def _synthetic_dataset_and_run():
    residual = (
        make_item(
            "SYNTHETIC-UNIQUE-QID-9d8f",
            "Unique zephyr question with secret token?",
            "SyntheticAnswerXylophone",
            aliases=("SyntheticAliasSecret",),
            cluster_id="cluster-secret-u1",
            question_source="https://www.example.org/private-path-token",
            answer_type="synthetic_type",
        ),
        make_item(
            "SYNTHETIC-UNIQUE-QID-2b7c",
            "Another unrelated synthetic prompt about comets?",
            "DifferentAnswerOboe",
            cluster_id="cluster-secret-u2",
            question_source="https://example.net/private-path-token",
            answer_type="other_type",
        ),
    )
    exposures = (
        make_exposure(
            "SYNTHETIC-EXPOSURE-QID-77aa",
            "Unrelated exposed synthetic question?",
            "ExposureAnswerCello",
            memberships=("synthetic_source",),
        ),
    )
    catalog = AmbiguityCatalog()
    run = run_screening(residual, exposures, catalog)
    diagnostics = {
        "preflight_verdicts": {
            "input_integrity": "MATCHED",
            "historical_assignment_replay": "MISMATCH",
            "residual_accounting": "RECONCILED",
            "first_mismatch": "config_sha256",
            "config_hash_match": False,
            "b1": "UNRESOLVED",
            "b4": "LOCKED",
            "publication": "NOT_CLEARED",
            "assignment_replay_core_match": True,
            "assignment_replay_core_checks_matched": 26,
            "assignment_replay_core_checks_total": 26,
        },
        "input_verification": {
            "historical_byte_provenance": {"status": "NOT_PRESERVED"},
            "round1_membership_provenance": {"status": "RECONSTRUCTED"},
            "round2_membership_provenance": {"status": "COMMITTED_QID_LISTS"},
        },
        "config_hash_investigation": {
            "observed_config_sha256": "c" * 64,
            "expected_archived_config_sha256": "d" * 64,
        },
        "reconstruction": {
            "residual_questions": 2,
            "residual_historical_clusters": 2,
            "exposure_records": 1,
            "exposure_unique_question_ids": 1,
            "parquet_sha256": "a" * 64,
            "expected_parquet_sha256": "a" * 64,
            "parquet_bytes": 123,
            "independent_assignment_sha256": "b" * 64,
            "expected_assignment_sha256": "b" * 64,
            "assignment_digest_matches": True,
            "raw_rows": 10,
            "clean_items": 4,
            "assigned_questions": 2,
            "assigned_clusters": 2,
            "historical_cluster_diagnostics": {"n_clusters": 4},
        },
    }
    inventory_rows = (
        {
            "source_id": "synthetic_source",
            "source_reference": "synthetic-fixture",
            "exposure_kind": "synthetic",
            "identifier_or_grouping_method": "exact_qid",
            "question_count": 1,
            "cluster_count": "UNKNOWN",
            "count_status": "EXACT_COUNT_KNOWN",
            "provenance_status": "SYNTHETIC",
            "evidence_recorded": "YES",
            "exact_qid_overlap_with_residual": 0,
            "normalized_question_overlap_with_residual": 0,
            "notes": "synthetic aggregate inventory row",
        },
    )
    dataset = ExposureDataset(
        residual=residual,
        exposures=exposures,
        ambiguity_catalog=catalog,
        inventory_rows=inventory_rows,
        diagnostics=diagnostics,
    )
    return dataset, run


def test_all_outputs_are_written_redacted_and_digest_manifest_matches(
    tmp_path: Path,
) -> None:
    dataset, run = _synthetic_dataset_and_run()
    selection = selection_bias_summary(
        dataset.residual, dataset.ambiguity_catalog, run.conservative
    )
    decision = build_decision(
        residual_questions=2,
        historical_clusters=2,
        run=run,
        exposure_coverage_complete=True,
        certification_status="UNKNOWN",
    )
    test_results = {
        "schema": "e4r-phase2-test-results-v1",
        "commands": [{"name": "pytest", "exit_code": 0}],
        "test_summary": {
            "passed": 40,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
            "pytest_exit_code": 0,
            "ruff_exit_code": 0,
            "minimum_required_adversarial_tests": 30,
            "meets_minimum_test_count": True,
            "all_checks_passed": True,
        },
        "failures": [],
        "corrections": [],
    }
    output_dir = tmp_path / "private_outputs"
    output_dir.mkdir()
    (output_dir / "test_results.json").write_text(
        json.dumps(test_results), encoding="utf-8"
    )
    paths = write_all_outputs(
        repo=PROJECT_ROOT,
        output_dir=output_dir,
        dataset=dataset,
        run=run,
        decision=decision,
        selection_bias=selection,
        test_results=test_results,
        parquet_path=tmp_path / "pinned.parquet",
    )
    assert paths
    for name in OUTPUT_FILES:
        assert (output_dir / name).is_file(), name
    for name in FIGURE_FILES:
        assert (output_dir / "figures" / name).is_file(), name
    for name in ("decision.md", "attrition.csv", "selection_bias.md", "adversarial_review.md"):
        assert (output_dir / "redacted" / name).is_file(), name

    sentinels = (
        "SYNTHETIC-UNIQUE-QID-9d8f",
        "SYNTHETIC-UNIQUE-QID-2b7c",
        "SYNTHETIC-EXPOSURE-QID-77aa",
        "SyntheticAnswerXylophone",
        "DifferentAnswerOboe",
        "SyntheticAliasSecret",
        "Unique zephyr question with secret token",
        "private-path-token",
        "cluster-secret-u1",
    )
    text_suffixes = {".md", ".csv", ".json"}
    for path in output_dir.rglob("*"):
        if not path.is_file() or path.suffix not in text_suffixes:
            continue
        text = path.read_text(encoding="utf-8")
        for sentinel in sentinels:
            assert sentinel not in text, (path.name, sentinel)

    manifest = json.loads(
        (output_dir / "digest_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["entries"]
    for entry in manifest["entries"]:
        artifact = output_dir / entry["path"]
        assert artifact.is_file()
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        assert digest == entry["sha256"]
    roles = {entry["path"]: entry["role"] for entry in manifest["entries"]}
    assert roles["redacted/decision.md"] == "redacted_shareable_copy"
    assert roles["figures/attrition.png"] == "figure"

    reproducibility = json.loads(
        (output_dir / "reproducibility_manifest.json").read_text(encoding="utf-8")
    )
    assert reproducibility["schema"] == "e4r-phase2-reproducibility-manifest-v1"
    assert reproducibility["decision"]["primary_decision"] == "A"
    assert reproducibility["privacy"]["individual_records_in_reports"] is False
    decision_text = (output_dir / "decision.md").read_text(encoding="utf-8")
    assert "historical provenance replay verdict **MISMATCH**" in decision_text
    assert "historical assignment core replay **MATCHED (26/26)**" in decision_text


def test_output_destination_must_be_outside_repo_and_fresh(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(cli.Phase2Error):
        cli.validate_output_destination(repo, repo / "inside")
    fresh = tmp_path / "fresh"
    assert cli.validate_output_destination(repo, fresh) == fresh.resolve()
    nonempty = tmp_path / "nonempty"
    nonempty.mkdir()
    (nonempty / "existing.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(cli.Phase2Error):
        cli.validate_output_destination(repo, nonempty)


def test_clean_package_check_fails_closed_on_dirty_or_unavailable_git(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def clean_run(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cli.subprocess, "run", clean_run)
    cli.check_clean_package(PROJECT_ROOT)

    def dirty_run(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout=" M file.py\n", stderr="")

    monkeypatch.setattr(cli.subprocess, "run", dirty_run)
    with pytest.raises(cli.Phase2Error):
        cli.check_clean_package(PROJECT_ROOT)

    def failed_run(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=128, stdout="", stderr="fatal")

    monkeypatch.setattr(cli.subprocess, "run", failed_run)
    with pytest.raises(cli.Phase2Error):
        cli.check_clean_package(PROJECT_ROOT)


def _coverage_dataset(verdicts=None, reconstruction=None):
    base_verdicts = {
        "input_integrity": "MATCHED",
        "assignment_replay_core_match": True,
        "residual_accounting": "RECONCILED",
    }
    base_reconstruction = {
        "assignment_digest_matches": True,
        "initial_residual_exposure_qid_overlap": 0,
        "prompt_variant_diagnostics": {
            f"variant-{index}": {"matches_split_question_ids": True}
            for index in range(4)
        },
    }
    return SimpleNamespace(
        diagnostics={
            "preflight_verdicts": {**base_verdicts, **(verdicts or {})},
            "reconstruction": {**base_reconstruction, **(reconstruction or {})},
        }
    )


def test_exposure_coverage_requires_all_verdicts_and_prompt_matches() -> None:
    assert cli.exposure_coverage_is_complete(_coverage_dataset()) is True
    assert (
        cli.exposure_coverage_is_complete(
            _coverage_dataset(verdicts={"residual_accounting": "MISMATCH"})
        )
        is False
    )
    assert (
        cli.exposure_coverage_is_complete(
            _coverage_dataset(reconstruction={"assignment_digest_matches": False})
        )
        is False
    )
    assert (
        cli.exposure_coverage_is_complete(
            _coverage_dataset(
                reconstruction={"initial_residual_exposure_qid_overlap": 1}
            )
        )
        is False
    )
    bad_variants = {
        f"variant-{index}": {"matches_split_question_ids": True}
        for index in range(4)
    }
    bad_variants["variant-0"]["matches_split_question_ids"] = False
    assert (
        cli.exposure_coverage_is_complete(
            _coverage_dataset(
                reconstruction={"prompt_variant_diagnostics": bad_variants}
            )
        )
        is False
    )


def test_verification_commands_preserve_pytest_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        stdout = (
            "73 passed in 1.00s\n"
            if "pytest" in command
            else "All checks passed!\n"
        )
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(reporting.subprocess, "run", fake_run)
    output_dir = tmp_path / "outputs"
    output_dir.mkdir()
    result = reporting.run_verification_commands(PROJECT_ROOT, output_dir)
    assert result["test_summary"]["passed"] == 73
    assert result["test_summary"]["meets_minimum_test_count"] is True
    assert result["test_summary"]["all_checks_passed"] is True
    pytest_command = calls[0]
    assert pytest_command.count("-q") == 0
    assert "-p" in pytest_command and "no:cacheprovider" in pytest_command
