from __future__ import annotations

from pathlib import Path

import pytest

from .helpers import make_item
from experiments.beyond_global_auroc.e4r_dev.eligibility.exposure import (
    ExposureReconstructionError,
    _RawRow,
    _SourceRecord,
    _build_ambiguity_catalog,
    _inventory_row,
    _make_item,
    _question_overlap_with_residual,
    _raw_aliases,
    _read_prompt_variant,
    _reconstruct_round1_rows,
    reconstruct_exposure_dataset,
)
from experiments.beyond_global_auroc.e4r_dev.triviaqa_replay import replay


def test_raw_aliases_promotes_primary_and_deduplicates_nonprimary() -> None:
    primary, aliases = _raw_aliases(
        {"value": "Alpha", "aliases": ["Alpha", "Beta", "Beta", " "]}
    )
    assert primary == "Alpha"
    assert aliases == ("Beta",)
    primary, aliases = _raw_aliases({"value": "", "aliases": ["Beta", "Gamma"]})
    assert primary == "Beta"
    assert aliases == ("Gamma",)
    assert _raw_aliases(None) == ("", ())


def test_make_item_fails_closed_without_primary_answer() -> None:
    with pytest.raises(ExposureReconstructionError):
        _make_item(
            question_id="e1",
            question="Synthetic question?",
            question_source="fixture",
            answer={"aliases": []},
            answer_type="synthetic",
            historical_cluster_id="exposure",
            memberships=("fixture",),
            partition="fixture",
            is_residual=False,
        )


def test_round1_reconstruction_is_deterministic_deduplicated_and_filters_empty() -> None:
    rows = [
        _RawRow(
            question_id=f"q-{index}",
            question=f"synthetic activation question {index}?",
            answer={"value": "Alpha", "aliases": ["Alpha"]},
            question_source="fixture",
        )
        for index in range(3200)
    ]
    rows.extend(
        _RawRow(
            question_id=f"duplicate-{index}",
            question=f"synthetic activation question {index}?",
            answer={"value": "Alpha", "aliases": ["Alpha"]},
            question_source="fixture",
        )
        for index in range(25)
    )
    rows.append(
        _RawRow(
            question_id="empty-alias",
            question="missing aliases synthetic question?",
            answer={"value": "Alpha", "aliases": []},
            question_source="fixture",
        )
    )
    first = _reconstruct_round1_rows(rows)
    second = _reconstruct_round1_rows(rows)
    assert len(first) == 3000
    assert [row.question_id for row in first] == [row.question_id for row in second]
    assert len({row.question_id for row in first}) == 3000
    assert len({row.question for row in first}) == 3000
    assert "empty-alias" not in {row.question_id for row in first}
    assert not any(row.question_id.startswith("duplicate-") for row in first)


def test_round1_reconstruction_fails_closed_with_too_few_unique_rows() -> None:
    rows = [
        _RawRow(
            question_id=f"q-{index}",
            question=f"synthetic activation question {index}?",
            answer={"value": "Alpha", "aliases": ["Alpha"]},
            question_source="fixture",
        )
        for index in range(10)
    ]
    with pytest.raises(ExposureReconstructionError):
        _reconstruct_round1_rows(rows)


def test_prompt_variant_reader_handles_valid_blank_missing_and_malformed(
    tmp_path: Path,
) -> None:
    valid = tmp_path / "valid.jsonl"
    valid.write_text(
        '{"question_id": "q1"}\n\n{"question_id": "q2"}\n', encoding="utf-8"
    )
    assert _read_prompt_variant(valid) == (2, {"q1", "q2"})
    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text('{"question_id": "q1"}\n{broken\n', encoding="utf-8")
    count, qids = _read_prompt_variant(malformed)
    assert count == 1
    assert qids == {"q1"}
    missing = tmp_path / "missing.jsonl"
    assert _read_prompt_variant(missing) == (0, set())


def test_ambiguity_catalog_uses_corpus_frequencies_and_multi_entity_aliases() -> None:
    rows = [
        _RawRow(
            question_id="q1",
            question="first synthetic",
            answer={"value": "Alpha", "aliases": ["Shared", "Beta"]},
            question_source="fixture",
        ),
        _RawRow(
            question_id="q2",
            question="second synthetic",
            answer={"value": "Beta", "aliases": ["Shared"]},
            question_source="fixture",
        ),
    ]
    catalog = _build_ambiguity_catalog(rows)
    assert catalog.primary_frequency["alpha"] == 1
    assert catalog.primary_frequency["beta"] == 1
    assert catalog.alias_frequency["shared"] == 2
    assert "shared" in catalog.multi_entity_alias_surfaces
    assert "beta" in catalog.multi_entity_alias_surfaces


def test_question_overlap_counts_exact_qids_and_normalized_variants() -> None:
    residual = [make_item("q1", "Synthetic café question?")]
    records = [
        _SourceRecord(
            question_id="q1",
            question="synthetic cafe question",
            answer={"value": "Alpha", "aliases": ["Alpha"]},
            question_source="fixture",
            answer_type="synthetic",
        )
    ]
    qid_overlap, normalized_overlap = _question_overlap_with_residual(records, residual)
    assert qid_overlap == 1
    assert normalized_overlap >= 1


def test_inventory_row_records_exposure_overlap_and_evidence_flag() -> None:
    residual = [make_item("r1", "Synthetic question")]
    records = [
        _SourceRecord(
            question_id="r1",
            question="Synthetic question",
            answer={"value": "Alpha", "aliases": ["Alpha"]},
            question_source="fixture",
            answer_type="synthetic",
        )
    ]
    row = _inventory_row(
        source_id="synthetic_source",
        source_reference="fixture.json",
        exposure_kind="synthetic",
        identifier_or_grouping_method="exact_qid",
        question_count=1,
        cluster_count="UNKNOWN",
        count_status="EXACT_COUNT_KNOWN",
        provenance_status="SYNTHETIC",
        evidence_recorded=True,
        source_records=records,
        residual=residual,
        notes="synthetic row",
    )
    assert row["evidence_recorded"] == "YES"
    assert row["exact_qid_overlap_with_residual"] == 1
    assert row["normalized_question_overlap_with_residual"] >= 1


@pytest.mark.parametrize(
    ("verdicts", "exit_code", "message"),
    [
        (
            {
                "input_integrity": "MISMATCH",
                "assignment_replay_core_match": True,
                "residual_accounting": "RECONCILED",
            },
            0,
            "input integrity",
        ),
        (
            {
                "input_integrity": "MATCHED",
                "assignment_replay_core_match": False,
                "residual_accounting": "RECONCILED",
            },
            0,
            "assignment replay mismatch",
        ),
        (
            {
                "input_integrity": "MATCHED",
                "assignment_replay_core_match": True,
                "residual_accounting": "MISMATCH",
            },
            0,
            "residual accounting mismatch",
        ),
        (
            {
                "input_integrity": "MATCHED",
                "assignment_replay_core_match": True,
                "residual_accounting": "RECONCILED",
            },
            7,
            "exited",
        ),
    ],
)
def test_reconstruction_fails_closed_on_preflight_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    verdicts: dict[str, object],
    exit_code: int,
    message: str,
) -> None:
    def fake_run_replay(**_: object) -> tuple[dict[str, object], int]:
        return {"verdicts": verdicts}, exit_code

    monkeypatch.setattr(replay, "run_replay", fake_run_replay)
    with pytest.raises(ExposureReconstructionError, match=message):
        reconstruct_exposure_dataset(
            repo_root=tmp_path,
            parquet_path=tmp_path / "unused.parquet",
            preflight_dir=tmp_path / "preflight",
        )
    assert (tmp_path / "preflight").is_dir()
