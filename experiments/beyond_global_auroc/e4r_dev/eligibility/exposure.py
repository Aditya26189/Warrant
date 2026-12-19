"""Fail-closed historical exposure inventory and residual reconstruction.

This module calls the frozen Phase 1 replay and historical lineage helpers
read-only, then converts the verified residual pool and documented exposures
into isolated screening records. No frozen input or assignment manifest is
modified.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from experiments.beyond_global_auroc.e4r_dev.triviaqa_replay import replay
from experiments.context_transfer.src.data_lineage import (
    PartitionSpec,
    assign_cluster_safe_splits,
    build_clean_triviaqa_pool,
    compute_item_clusters,
    r1_normalise_question,
)

from .normalization import (
    AmbiguityCatalog,
    answer_norm_variants,
    question_norm_variants,
)
from .schema import (
    AMBIGUOUS_SURFACE_LEXICON,
    RULES_SCHEMA,
    ScreeningItem,
)

EXPECTED_PARQUET_SHA256 = replay.EXPECTED_PARQUET_SHA256
EXPECTED_ASSIGNMENT_SHA256 = replay.EXPECTED_ASSIGNMENT_SHA256
EXPECTED_RESIDUAL_QUESTIONS = 2470
EXPECTED_RESIDUAL_CLUSTERS = 2031
EXPECTED_ASSIGNED_QUESTIONS = 2832
EXPECTED_CLEAN_ITEMS = 5302
EXPECTED_RAW_ROWS = 17944
EXPECTED_ROUND1 = 3000
EXPECTED_ROUND2 = 2400

EXPOSURE_INVENTORY_COLUMNS = (
    "source_id",
    "source_reference",
    "exposure_kind",
    "identifier_or_grouping_method",
    "question_count",
    "cluster_count",
    "count_status",
    "provenance_status",
    "evidence_recorded",
    "exact_qid_overlap_with_residual",
    "normalized_question_overlap_with_residual",
    "notes",
)


class ExposureReconstructionError(RuntimeError):
    """Raised when Phase 2 cannot independently verify the residual pool."""


@dataclass(frozen=True)
class ExposureDataset:
    """Verified residual records, documented exposure records, and diagnostics."""

    residual: tuple[ScreeningItem, ...]
    exposures: tuple[ScreeningItem, ...]
    ambiguity_catalog: AmbiguityCatalog
    inventory_rows: tuple[dict[str, Any], ...]
    diagnostics: dict[str, Any]


@dataclass(frozen=True)
class _RawRow:
    question_id: str
    question: str
    answer: Mapping[str, Any]
    question_source: str


@dataclass(frozen=True)
class _SourceRecord:
    question_id: str
    question: str
    answer: Mapping[str, Any]
    question_source: str
    answer_type: str


def _raw_aliases(answer: Mapping[str, Any] | None) -> tuple[str, tuple[str, ...]]:
    answer_dict = answer or {}
    raw_aliases = [
        str(alias).strip()
        for alias in (answer_dict.get("aliases") or [])
        if str(alias).strip()
    ]
    primary = str(answer_dict.get("value") or "").strip()
    if primary and primary not in raw_aliases:
        raw_aliases.insert(0, primary)
    if not primary and raw_aliases:
        primary = raw_aliases[0]
    unique = tuple(dict.fromkeys(raw_aliases))
    nonprimary = tuple(alias for alias in unique if alias != primary)
    return primary, nonprimary


def _make_item(
    *,
    question_id: str,
    question: str,
    question_source: str,
    answer: Mapping[str, Any] | None,
    answer_type: str,
    historical_cluster_id: str,
    memberships: Sequence[str],
    partition: str,
    is_residual: bool,
) -> ScreeningItem:
    primary, nonprimary = _raw_aliases(answer)
    if not primary:
        raise ExposureReconstructionError(
            f"exposure/candidate record lacks a primary answer ({question_id})"
        )
    return ScreeningItem(
        question_id=str(question_id),
        question=str(question),
        question_source=str(question_source or ""),
        answer_type=str(answer_type or ""),
        aliases=nonprimary,
        primary_answer=primary,
        historical_cluster_id=str(historical_cluster_id),
        source_memberships=tuple(sorted(set(memberships))),
        partition=str(partition or ""),
        is_residual=is_residual,
    )


def _raw_answer_type_by_qid(dataset: replay.LoadedDataset) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for qid, answer in zip(dataset.question_ids, dataset.answers, strict=True):
        if qid not in mapping:
            mapping[qid] = str((answer or {}).get("type") or "")
    return mapping


def _reconstruct_round1_rows(raw_rows: Sequence[_RawRow]) -> list[_RawRow]:
    seen: set[str] = set()
    pool: list[_RawRow] = []
    for row in raw_rows:
        aliases = (row.answer or {}).get("aliases") or []
        if not aliases:
            continue
        normalized = r1_normalise_question(row.question)
        if normalized in seen:
            continue
        seen.add(normalized)
        pool.append(row)
    if len(pool) < EXPECTED_ROUND1:
        raise ExposureReconstructionError("fewer than 3,000 Round 1 candidate rows")
    rng = np.random.RandomState(1729)
    permutation = rng.permutation(len(pool))[:EXPECTED_ROUND1]
    return [pool[index] for index in permutation]


def _load_round2_source_records(
    repo_root: Path, raw_rows: Sequence[_RawRow]
) -> tuple[list[_SourceRecord], int]:
    path = repo_root / "evalsets" / "triviaqa-600.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload["items"]
    by_qid_question: dict[tuple[str, str], _RawRow] = {}
    by_qid: dict[str, list[_RawRow]] = defaultdict(list)
    for row in raw_rows:
        by_qid[row.question_id].append(row)
        by_qid_question[(row.question_id, row.question)] = row
    records: list[_SourceRecord] = []
    seen_qids: set[str] = set()
    for item in items:
        qid = str(item["question_id"])
        if qid in seen_qids:
            continue
        seen_qids.add(qid)
        prompt = str(item.get("prompt") or "").strip()
        raw = by_qid_question.get((qid, prompt))
        if raw is None:
            candidates = by_qid.get(qid, [])
            if not candidates:
                raise ExposureReconstructionError(
                    f"Round 2 question identifier absent from pinned input ({qid})"
                )
            raw = candidates[0]
        answer = raw.answer
        records.append(
            _SourceRecord(
                question_id=qid,
                question=prompt or raw.question,
                answer=answer,
                question_source=raw.question_source,
                answer_type=str((answer or {}).get("type") or ""),
            )
        )
    if len(seen_qids) != EXPECTED_ROUND2:
        raise ExposureReconstructionError(
            f"expected 2,400 Round 2 identifiers, reconstructed {len(seen_qids)}"
        )
    canary_path = repo_root / "evalsets" / "canary-20-triviaqa.json"
    canary_payload = json.loads(canary_path.read_text(encoding="utf-8"))
    canary_qids = {str(item["question_id"]) for item in canary_payload["items"]}
    if not canary_qids.issubset(seen_qids):
        raise ExposureReconstructionError("canary identifiers are not a Round 2 subset")
    return records, len(seen_qids)


def _read_prompt_variant(path: Path) -> tuple[int, set[str]]:
    if not path.is_file():
        return 0, set()
    prompt_count = 0
    qids: set[str] = set()
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                row = json.loads(stripped)
                prompt_count += 1
                qids.add(str(row.get("question_id", "")))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return prompt_count, qids
    return prompt_count, qids


def _build_ambiguity_catalog(raw_rows: Sequence[_RawRow]) -> AmbiguityCatalog:
    primary_hist: Counter[str] = Counter()
    primary_cons: Counter[str] = Counter()
    alias_hist: Counter[str] = Counter()
    alias_cons: Counter[str] = Counter()
    alias_first_primary_hist: dict[str, str] = {}
    alias_first_primary_cons: dict[str, str] = {}
    multi_entity_hist: set[str] = set()
    multi_entity_cons: set[str] = set()
    for row in raw_rows:
        answer = row.answer or {}
        primary = str(answer.get("value") or "").strip()
        primary_values = answer_norm_variants(primary) if primary else {
            "historical": "",
            "conservative": "",
        }
        hist_primary = primary_values["historical"]
        cons_primary = primary_values["conservative"]
        if hist_primary:
            primary_hist[hist_primary] += 1
        if cons_primary:
            primary_cons[cons_primary] += 1
        _, nonprimary = _raw_aliases(answer)
        all_aliases = list(nonprimary)
        if primary:
            all_aliases.insert(0, primary)
        hist_surfaces: set[str] = set()
        cons_surfaces: set[str] = set()
        for alias in all_aliases:
            values = answer_norm_variants(alias)
            if values["historical"]:
                hist_surfaces.add(values["historical"])
            if values["conservative"]:
                cons_surfaces.add(values["conservative"])
        for surface in hist_surfaces:
            alias_hist[surface] += 1
            if hist_primary:
                first = alias_first_primary_hist.setdefault(surface, hist_primary)
                if first != hist_primary:
                    multi_entity_hist.add(surface)
        for surface in cons_surfaces:
            alias_cons[surface] += 1
            if cons_primary:
                first = alias_first_primary_cons.setdefault(surface, cons_primary)
                if first != cons_primary:
                    multi_entity_cons.add(surface)
    primary_frequency: dict[str, int] = {}
    for key in set(primary_hist) | set(primary_cons):
        primary_frequency[key] = max(
            primary_hist.get(key, 0), primary_cons.get(key, 0)
        )
    alias_frequency: dict[str, int] = {}
    for key in set(alias_hist) | set(alias_cons):
        alias_frequency[key] = max(alias_hist.get(key, 0), alias_cons.get(key, 0))
    return AmbiguityCatalog(
        primary_frequency=primary_frequency,
        alias_frequency=alias_frequency,
        multi_entity_alias_surfaces=frozenset(
            multi_entity_hist | multi_entity_cons
        ),
    )


def _question_overlap_with_residual(
    source_records: Iterable[_SourceRecord],
    residual: Sequence[ScreeningItem],
) -> tuple[int, int]:
    records = list(source_records)
    residual_qids = {item.question_id for item in residual}
    source_qids = {record.question_id for record in records}
    qid_overlap = len(residual_qids & source_qids)
    residual_norms: dict[str, set[str]] = defaultdict(set)
    for item in residual:
        for variant, value in question_norm_variants(item.question).items():
            if value:
                residual_norms[variant].add(value)
    normalized_overlap: set[str] = set()
    for record in records:
        for variant, value in question_norm_variants(record.question).items():
            if value and value in residual_norms[variant]:
                normalized_overlap.add(f"{variant}:{value}")
    return qid_overlap, len(normalized_overlap)


def _inventory_row(
    *,
    source_id: str,
    source_reference: str,
    exposure_kind: str,
    identifier_or_grouping_method: str,
    question_count: int | str,
    cluster_count: int | str,
    count_status: str,
    provenance_status: str,
    evidence_recorded: bool,
    source_records: Sequence[_SourceRecord],
    residual: Sequence[ScreeningItem],
    notes: str,
) -> dict[str, Any]:
    qid_overlap, normalized_overlap = _question_overlap_with_residual(
        source_records, residual
    )
    return {
        "source_id": source_id,
        "source_reference": source_reference,
        "exposure_kind": exposure_kind,
        "identifier_or_grouping_method": identifier_or_grouping_method,
        "question_count": question_count,
        "cluster_count": cluster_count,
        "count_status": count_status,
        "provenance_status": provenance_status,
        "evidence_recorded": "YES" if evidence_recorded else "NO",
        "exact_qid_overlap_with_residual": qid_overlap,
        "normalized_question_overlap_with_residual": normalized_overlap,
        "notes": notes,
    }


def reconstruct_exposure_dataset(
    *,
    repo_root: Path | str,
    parquet_path: Path | str,
    preflight_dir: Path | str,
) -> ExposureDataset:
    """Run frozen replay preflight and reconstruct the authorized residual pool."""
    repo = Path(repo_root).resolve()
    parquet = Path(parquet_path).resolve()
    preflight = Path(preflight_dir).resolve()
    preflight.mkdir(parents=True, exist_ok=True)
    checks, replay_exit = replay.run_replay(
        repo_root=repo,
        parquet_path=parquet,
        output_dir=preflight,
    )
    verdicts = checks["verdicts"]
    if verdicts["input_integrity"] != "MATCHED":
        raise ExposureReconstructionError("Phase 2 S0 input integrity did not match")
    if not verdicts["assignment_replay_core_match"]:
        raise ExposureReconstructionError("Phase 2 S0 historical assignment replay mismatch")
    if verdicts["residual_accounting"] != "RECONCILED":
        raise ExposureReconstructionError("Phase 2 S0 residual accounting mismatch")
    if replay_exit not in {0, 2}:
        raise ExposureReconstructionError(
            f"Phase 2 S0 replay preflight exited {replay_exit}"
        )
    historical_inputs = replay.verify_historical_round2_inputs(repo)
    dataset = replay.load_pinned_dataset(parquet)
    config, config_path, observed_config_hash = replay.load_pinned_config(
        repo, replay.HISTORICAL_CONFIG_REL
    )
    exclusions = replay.load_historical_exclusions_checked(
        repo,
        dataset_rows=(dataset.question_ids, dataset.questions, dataset.answers),
    )
    pool, filter_stats = build_clean_triviaqa_pool(
        exclusions,
        dataset_name=config.dataset.dataset_name,
        dataset_config=config.dataset.dataset_config,
        split=config.dataset.primary_split,
        dataset_rows=(
            dataset.question_ids,
            dataset.questions,
            dataset.answers,
            dataset.question_sources,
        ),
    )
    cluster_ids, cluster_diag = compute_item_clusters(
        pool,
        near_dup_jaccard_threshold=config.dataset.near_dup_jaccard_threshold,
    )
    specs = [
        PartitionSpec("smoke", config.dataset.n_smoke),
        PartitionSpec("pilot", config.dataset.n_pilot),
        PartitionSpec("train", config.dataset.n_train),
        PartitionSpec("dev", config.dataset.n_dev),
        PartitionSpec("calibration", config.dataset.n_calibration),
        PartitionSpec("test", config.dataset.n_test),
    ]
    assigned, split_meta = assign_cluster_safe_splits(
        pool, cluster_ids, specs, seed=config.dataset.seed
    )
    structure = replay.validate_assignment_structure(assigned)
    residual_info = replay.validate_residual_structure(pool, cluster_ids, assigned)
    independent_digest = replay.assignment_digest_from_assigned(assigned)
    if independent_digest != EXPECTED_ASSIGNMENT_SHA256:
        raise ExposureReconstructionError("Phase 2 S0 independent assignment digest mismatch")
    if filter_stats["clean_items"] != EXPECTED_CLEAN_ITEMS:
        raise ExposureReconstructionError("Phase 2 S0 clean item count mismatch")
    if residual_info["residual_questions_direct"] != EXPECTED_RESIDUAL_QUESTIONS:
        raise ExposureReconstructionError("Phase 2 S0 residual question count mismatch")
    if residual_info["residual_whole_clusters_direct"] != EXPECTED_RESIDUAL_CLUSTERS:
        raise ExposureReconstructionError("Phase 2 S0 residual cluster count mismatch")
    if structure["assigned_unique_question_ids"] != EXPECTED_ASSIGNED_QUESTIONS:
        raise ExposureReconstructionError("Phase 2 S0 assigned question count mismatch")
    if cluster_diag["n_items"] != len(pool):
        raise ExposureReconstructionError("Phase 2 S0 cluster input count mismatch")

    raw_rows = [
        _RawRow(
            question_id=str(question_id),
            question=str(question),
            answer=answer or {},
            question_source=str(source or ""),
        )
        for question_id, question, answer, source in zip(
            dataset.question_ids,
            dataset.questions,
            dataset.answers,
            dataset.question_sources,
            strict=True,
        )
    ]
    raw_answer_type = _raw_answer_type_by_qid(dataset)
    raw_by_qid: dict[str, list[_RawRow]] = defaultdict(list)
    for row in raw_rows:
        raw_by_qid[row.question_id].append(row)
    round1_rows = _reconstruct_round1_rows(raw_rows)
    round1_qids = {row.question_id for row in round1_rows}
    if len(round1_qids) != exclusions.round1_count:
        raise ExposureReconstructionError("Phase 2 S0 Round 1 reconstruction count mismatch")
    round2_records, round2_qid_count = _load_round2_source_records(repo, raw_rows)

    assigned_qids = {
        str(row["question_id"])
        for rows in assigned.values()
        for row in rows
    }
    assigned_cluster_ids = {
        str(row["cluster_id"])
        for rows in assigned.values()
        for row in rows
    }
    pool_cluster_by_qid = {
        str(item.question_id): str(cid)
        for item, cid in zip(pool, cluster_ids, strict=True)
    }
    residual_items: list[ScreeningItem] = []
    for item in pool:
        if item.question_id in assigned_qids:
            continue
        residual_items.append(
            _make_item(
                question_id=item.question_id,
                question=item.question,
                question_source=item.question_source,
                answer={
                    "value": item.primary_answer,
                    "aliases": list(item.aliases),
                    "type": raw_answer_type.get(item.question_id, ""),
                },
                answer_type=raw_answer_type.get(item.question_id, ""),
                historical_cluster_id=pool_cluster_by_qid[item.question_id],
                memberships=(),
                partition="",
                is_residual=True,
            )
        )
    residual_items.sort(key=lambda item: item.question_id)
    residual_cluster_count = len(
        {item.historical_cluster_id for item in residual_items}
    )
    if residual_cluster_count != EXPECTED_RESIDUAL_CLUSTERS:
        raise ExposureReconstructionError("Phase 2 S0 sorted residual cluster count mismatch")

    memberships_by_key: dict[tuple[str, str], set[str]] = defaultdict(set)
    record_base: dict[tuple[str, str], ScreeningItem] = {}
    source_records: dict[str, list[_SourceRecord]] = {}

    def register_exposure_item(item: ScreeningItem, source_label: str) -> _SourceRecord:
        key = (item.question_id, item.question)
        memberships_by_key[key].add(source_label)
        existing = record_base.get(key)
        if existing is None:
            record_base[key] = item
            memberships_by_key[key].update(item.source_memberships)
        source_records.setdefault(source_label, []).append(
            _SourceRecord(
                question_id=item.question_id,
                question=item.question,
                answer={"value": item.primary_answer, "aliases": list(item.aliases)},
                question_source=item.question_source,
                answer_type=item.answer_type,
            )
        )
        return source_records[source_label][-1]

    round1_source_records: list[_SourceRecord] = []
    for row in round1_rows:
        item = _make_item(
            question_id=row.question_id,
            question=row.question,
            question_source=row.question_source,
            answer=row.answer,
            answer_type=str((row.answer or {}).get("type") or ""),
            historical_cluster_id="historical_exposure",
            memberships=("historical_round1_reconstructed",),
            partition="round1_activation",
            is_residual=False,
        )
        register_exposure_item(item, "historical_round1_reconstructed")
        round1_source_records.append(source_records["historical_round1_reconstructed"][-1])

    round2_source_records: list[_SourceRecord] = []
    for record in round2_records:
        item = _make_item(
            question_id=record.question_id,
            question=record.question,
            question_source=record.question_source,
            answer=record.answer,
            answer_type=record.answer_type,
            historical_cluster_id="historical_exposure",
            memberships=("historical_round2_committed_evalsets",),
            partition="round2_evalset",
            is_residual=False,
        )
        register_exposure_item(item, "historical_round2_committed_evalsets")
        round2_source_records.append(
            source_records["historical_round2_committed_evalsets"][-1]
        )

    assigned_source_records: dict[str, list[_SourceRecord]] = {}
    assigned_cluster_counts: dict[str, int] = {}
    for partition in ("smoke", "pilot", "train", "dev", "calibration", "test"):
        source_label = f"assigned_{partition}"
        rows = assigned[partition]
        assigned_cluster_counts[partition] = len(
            {str(row["cluster_id"]) for row in rows}
        )
        for row in rows:
            item = _make_item(
                question_id=str(row["question_id"]),
                question=str(row["question"]),
                question_source=str(row.get("question_source", "")),
                answer={
                    "value": str(row["primary_answer"]),
                    "aliases": list(row.get("aliases") or []),
                },
                answer_type=raw_answer_type.get(str(row["question_id"]), ""),
                historical_cluster_id=str(row["cluster_id"]),
                memberships=(source_label,),
                partition=partition,
                is_residual=False,
            )
            register_exposure_item(item, source_label)
        assigned_source_records[partition] = source_records[source_label]

    exposure_items: list[ScreeningItem] = []
    for key, base in sorted(record_base.items()):
        exposure_items.append(
            ScreeningItem(
                question_id=base.question_id,
                question=base.question,
                question_source=base.question_source,
                answer_type=base.answer_type,
                aliases=base.aliases,
                primary_answer=base.primary_answer,
                historical_cluster_id=base.historical_cluster_id,
                source_memberships=tuple(sorted(memberships_by_key[key])),
                partition=base.partition,
                is_residual=False,
            )
        )
    exposure_items.sort(key=lambda item: (item.question_id, item.question))

    canary_payload = json.loads(
        (repo / "evalsets" / "canary-20-triviaqa.json").read_text(encoding="utf-8")
    )
    canary_qids = {str(item["question_id"]) for item in canary_payload["items"]}
    canary_records = [
        record for record in round2_source_records if record.question_id in canary_qids
    ]
    t960_records = round2_source_records

    inventory_rows: list[dict[str, Any]] = []
    inventory_rows.append(
        _inventory_row(
            source_id="historical_round1_reconstructed",
            source_reference="round1/src/data.py; experiments/context_transfer/src/data_lineage.py::load_historical_exclusions",
            exposure_kind="historical_activation_pool",
            identifier_or_grouping_method="exact_qid_and_r1_r2_normalized_question",
            question_count=exclusions.round1_count,
            cluster_count="UNKNOWN",
            count_status="EXACT_COUNT_KNOWN",
            provenance_status="RECONSTRUCTED_FROM_PINNED_INPUT",
            evidence_recorded=False,
            source_records=round1_source_records,
            residual=residual_items,
            notes=(
                "3,000 selected TriviaQA rows reconstructed with seed 1729; original "
                "per-split membership and clusters are not preserved. Treats all "
                "Round 1 activation questions as exposed."
            ),
        )
    )
    inventory_rows.append(
        _inventory_row(
            source_id="historical_round2_committed_evalsets",
            source_reference="evalsets/triviaqa-600.json; evalsets/triviaqa-2400-t960.json",
            exposure_kind="historical_recorded_eval_and_resplit",
            identifier_or_grouping_method="exact_qid_and_r1_r2_normalized_question",
            question_count=round2_qid_count,
            cluster_count="UNKNOWN",
            count_status="EXACT_COUNT_KNOWN",
            provenance_status="COMMITTED_QID_LISTS",
            evidence_recorded=True,
            source_records=round2_source_records,
            residual=residual_items,
            notes=(
                "2,400 recorded question identifiers; t960 shares the same QID set. "
                "No historical cluster identifiers are available for these exposures."
            ),
        )
    )
    inventory_rows.append(
        _inventory_row(
            source_id="historical_round2_canary_subset",
            source_reference="evalsets/canary-20-triviaqa.json",
            exposure_kind="historical_canary_subset",
            identifier_or_grouping_method="exact_qid",
            question_count=len(canary_qids),
            cluster_count="UNKNOWN",
            count_status="EXACT_COUNT_KNOWN",
            provenance_status="COMMITTED_QID_LIST_SUBSET_OF_ROUND2",
            evidence_recorded=True,
            source_records=canary_records,
            residual=residual_items,
            notes="20 recorded canary identifiers; no new question membership beyond Round 2.",
        )
    )
    inventory_rows.append(
        _inventory_row(
            source_id="historical_round2_t960_resplit",
            source_reference="evalsets/triviaqa-2400-t960.json",
            exposure_kind="historical_resplit_and_sensitivity_membership",
            identifier_or_grouping_method="exact_qid",
            question_count=len({record.question_id for record in t960_records}),
            cluster_count="UNKNOWN",
            count_status="EXACT_COUNT_KNOWN",
            provenance_status="COMMITTED_QID_LIST_SAME_SET_AS_ROUND2",
            evidence_recorded=True,
            source_records=t960_records,
            residual=residual_items,
            notes="Resplit preserves the same 2,400 question IDs as the main Round 2 set.",
        )
    )
    partition_kinds = {
        "smoke": "prior_smoke_split",
        "pilot": "prior_pilot_split",
        "train": "prior_train_split",
        "dev": "prior_development_split",
        "calibration": "prior_calibration_split",
        "test": "prior_test_split",
    }
    for partition in ("smoke", "pilot", "train", "dev", "calibration", "test"):
        records = assigned_source_records[partition]
        inventory_rows.append(
            _inventory_row(
                source_id=f"assigned_{partition}",
                source_reference=(
                    f"experiments/context_transfer/manifests/assignments_{partition}.json; "
                    f"split_{partition}.json"
                ),
                exposure_kind=partition_kinds[partition],
                identifier_or_grouping_method="exact_qid_question_normalizers_historical_cluster",
                question_count=len(records),
                cluster_count=assigned_cluster_counts[partition],
                count_status="EXACT_COUNT_KNOWN",
                provenance_status="RECORDED_ASSIGNMENT_MANIFEST",
                evidence_recorded=True,
                source_records=records,
                residual=residual_items,
                notes=(
                    "Exact question membership and historical cluster IDs are recorded "
                    "in the historical assignment manifests; all six assigned splits "
                    "are treated as previously exposed."
                ),
            )
        )

    prompt_variant_specs = (
        (
            "context_transfer_smoke_mandatory64_prompts",
            "experiments/context_transfer/manifests/prompts_smoke_mandatory64.jsonl",
            "smoke",
            "Prompt variant records for the recorded smoke questions.",
        ),
        (
            "context_transfer_pilot_mandatory400_prompts",
            "experiments/context_transfer/manifests/prompts_pilot_mandatory400.jsonl",
            "pilot",
            "Prompt variant records for the recorded pilot questions.",
        ),
        (
            "context_transfer_test_prompts",
            "experiments/context_transfer/manifests/prompts_test.jsonl",
            "test",
            "Recorded test prompt records mapped to the test question membership.",
        ),
        (
            "context_transfer_test_instr_ctrl_prompts",
            "experiments/context_transfer/manifests/prompts_test_instr_ctrl.jsonl",
            "test",
            "Instruction-control sensitivity prompt records overlap the test question IDs.",
        ),
    )
    variant_diagnostics: dict[str, dict[str, Any]] = {}
    for source_id, relative_path, partition, note in prompt_variant_specs:
        prompt_count, prompt_qids = _read_prompt_variant(repo / relative_path)
        expected_qids = {
            str(row["question_id"]) for row in assigned[partition]
        }
        exact_match = bool(prompt_qids) and prompt_qids == expected_qids
        variant_diagnostics[source_id] = {
            "prompt_records_observed": prompt_count,
            "unique_question_ids_observed": len(prompt_qids),
            "matches_split_question_ids": exact_match,
        }
        inventory_rows.append(
            _inventory_row(
                source_id=source_id,
                source_reference=relative_path,
                exposure_kind="prompt_variant_or_sensitivity_record",
                identifier_or_grouping_method="exact_qid_inherited_from_split",
                question_count=len(expected_qids),
                cluster_count=assigned_cluster_counts[partition],
                count_status=(
                    "EXACT_COUNT_KNOWN"
                    if exact_match
                    else "RECORDED_PROMPT_PARSE_PARTIAL"
                ),
                provenance_status="RECORDED_PROMPT_MANIFEST",
                evidence_recorded=True,
                source_records=assigned_source_records[partition],
                residual=residual_items,
                notes=(
                    f"{note} Observed {prompt_count} parsed prompt rows; "
                    f"question-ID set match={exact_match}."
                ),
            )
        )

    inventory_rows.append(
        _inventory_row(
            source_id="context_transfer_historical_smoke_artifacts",
            source_reference="experiments/context_transfer/artifacts_smoke",
            exposure_kind="historical_smoke_evaluation_artifacts",
            identifier_or_grouping_method="exact_qid_inherited_from_smoke_split",
            question_count=len(assigned_source_records["smoke"]),
            cluster_count=assigned_cluster_counts["smoke"],
            count_status="EXACT_COUNT_KNOWN",
            provenance_status="RECORDED_EVALUATION_ARTIFACTS_DERIVED_FROM_SMOKE",
            evidence_recorded=True,
            source_records=assigned_source_records["smoke"],
            residual=residual_items,
            notes=(
                "Smoke evaluation artifacts and models were derived from the recorded "
                "smoke split; no new question membership beyond smoke is evidenced."
            ),
        )
    )
    for partition, filename in (
        ("smoke", "c2_lineage_smoke.jsonl"),
        ("calibration", "c2_lineage_calibration.jsonl"),
        ("test", "c2_lineage_test.jsonl"),
    ):
        inventory_rows.append(
            _inventory_row(
                source_id=f"context_transfer_mistral_{partition}_lineage",
                source_reference=(
                    f"experiments/context_transfer_mistral/manifests/{filename}"
                ),
                exposure_kind="historical_cross_model_evaluation_record",
                identifier_or_grouping_method="exact_qid_inherited_from_assigned_split",
                question_count=len(assigned_source_records[partition]),
                cluster_count=assigned_cluster_counts[partition],
                count_status="EXACT_COUNT_KNOWN",
                provenance_status="RECORDED_CROSS_MODEL_LINEAGE_DERIVED_FROM_SPLIT",
                evidence_recorded=True,
                source_records=assigned_source_records[partition],
                residual=residual_items,
                notes=(
                    "Cross-model historical exposure records map to the same recorded "
                    f"{partition} question membership; no new question cohort is indicated."
                ),
            )
        )
    inventory_rows.append(
        _inventory_row(
            source_id="context_transfer_mistral_posthoc_sensitivity",
            source_reference=(
                "experiments/context_transfer_mistral/reports/"
                "posthoc_sensitivity_analyses.json"
            ),
            exposure_kind="historical_sensitivity_analysis_record",
            identifier_or_grouping_method="exact_qid_inherited_from_test_split",
            question_count=len(assigned_source_records["test"]),
            cluster_count=assigned_cluster_counts["test"],
            count_status="EXACT_COUNT_KNOWN",
            provenance_status="RECORDED_POSTHOC_SENSITIVITY_DERIVED_FROM_TEST",
            evidence_recorded=True,
            source_records=assigned_source_records["test"],
            residual=residual_items,
            notes=(
                "Post-hoc sensitivity analyses use the recorded test question set; "
                "they add no new question identities."
            ),
        )
    )

    exposure_qids = {item.question_id for item in exposure_items}
    residual_qids = {item.question_id for item in residual_items}
    if residual_qids & exposure_qids:
        initial_overlap = len(residual_qids & exposure_qids)
    else:
        initial_overlap = 0
    ambiguity_catalog = _build_ambiguity_catalog(raw_rows)
    diagnostics: dict[str, Any] = {
        "schema": RULES_SCHEMA,
        "preflight_dir": str(preflight),
        "preflight_exit_code": replay_exit,
        "preflight_verdicts": {
            key: verdicts[key]
            for key in (
                "input_integrity",
                "historical_assignment_replay",
                "residual_accounting",
                "independent_eligibility",
                "overall",
                "first_mismatch",
                "assignment_replay_core_match",
                "assignment_replay_core_checks_matched",
                "assignment_replay_core_checks_total",
                "config_hash_match",
                "b1",
                "b4",
                "publication",
            )
        },
        "input_verification": checks["input_verification"],
        "config_hash_investigation": checks["config_hash_investigation"],
        "reconstruction": {
            "raw_rows": dataset.row_count,
            "raw_unique_question_ids": len(raw_by_qid),
            "parquet_sha256": dataset.sha256,
            "parquet_bytes": dataset.parquet_bytes,
            "expected_parquet_sha256": EXPECTED_PARQUET_SHA256,
            "clean_items": filter_stats["clean_items"],
            "historical_cluster_diagnostics": cluster_diag,
            "split_metadata": split_meta,
            "assignment_structure": structure,
            "residual_accounting": residual_info,
            "expected_assignment_sha256": EXPECTED_ASSIGNMENT_SHA256,
            "independent_assignment_sha256": independent_digest,
            "assignment_digest_matches": independent_digest
            == EXPECTED_ASSIGNMENT_SHA256,
            "seed": config.dataset.seed,
            "near_dup_historical_threshold": config.dataset.near_dup_jaccard_threshold,
            "config_path": config_path.resolve().relative_to(repo).as_posix(),
            "observed_config_sha256": observed_config_hash,
            "round1_questions": len(round1_rows),
            "round2_questions": round2_qid_count,
            "exposure_unique_question_ids": len(exposure_qids),
            "exposure_records": len(exposure_items),
            "residual_questions": len(residual_items),
            "residual_historical_clusters": residual_cluster_count,
            "initial_residual_exposure_qid_overlap": initial_overlap,
            "assigned_questions": len(assigned_qids),
            "assigned_clusters": len(assigned_cluster_ids),
            "saved_assignments_used": False,
            "implicit_downloads_disabled": True,
            "protected_or_b4_records_accessed": False,
            "historical_round2_inputs": historical_inputs,
            "prompt_variant_diagnostics": variant_diagnostics,
        },
        "ambiguity_catalog_diagnostics": {
            "primary_frequency_keys": len(ambiguity_catalog.primary_frequency),
            "alias_frequency_keys": len(ambiguity_catalog.alias_frequency),
            "multi_entity_alias_surface_count": len(
                ambiguity_catalog.multi_entity_alias_surfaces
            ),
            "frequent_primary_surface_count": sum(
                1
                for count in ambiguity_catalog.primary_frequency.values()
                if count >= ambiguity_catalog.frequent_primary_threshold
            ),
            "frequent_alias_surface_count": sum(
                1
                for count in ambiguity_catalog.alias_frequency.values()
                if count >= ambiguity_catalog.frequent_alias_threshold
            ),
            "ambiguous_lexicon_size": len(AMBIGUOUS_SURFACE_LEXICON),
        },
        "inventory_source_ids": [row["source_id"] for row in inventory_rows],
    }
    return ExposureDataset(
        residual=tuple(residual_items),
        exposures=tuple(exposure_items),
        ambiguity_catalog=ambiguity_catalog,
        inventory_rows=tuple(inventory_rows),
        diagnostics=diagnostics,
    )
