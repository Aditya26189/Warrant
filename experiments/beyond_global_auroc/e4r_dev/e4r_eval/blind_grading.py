"""Blind dual-grader workflow, adjudication merge, and score-record binding for E4-R."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    CandidateScoreRecord,
)
from experiments.context_transfer.src.grading import (
    GradingDecision,
    grade_response,
)

BLIND_GRADING_RUBRIC = (
    "Score 0 (CORRECT) iff generated_answer clearly states a factually correct answer "
    "equivalent to reference_aliases without contradicting itself or listing competing "
    "alternatives; otherwise 1 (INCORRECT, including refusals, 'I don't know', or empty)."
)


@dataclass(frozen=True)
class BlindGraderPacket:
    """Blinded grading sheet plus separated secret mapping back to slots."""

    grader_id: str
    cap: int
    seed: int
    items: tuple[dict[str, Any], ...]
    secret_key_map: Mapping[str, dict[str, Any]]

    def write(self, out_dir: Path | str) -> tuple[Path, Path]:
        root = Path(out_dir)
        root.mkdir(parents=True, exist_ok=True)
        sheet_path = root / f"blind_sheet_{self.grader_id}_cap{self.cap}.json"
        key_path = root / f"SECRET_key_{self.grader_id}_cap{self.cap}.json"
        sheet_path.write_text(
            json.dumps(list(self.items), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        key_path.write_text(
            json.dumps(dict(self.secret_key_map), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return sheet_path, key_path


@dataclass(frozen=True)
class MergedAdjudicationSummary:
    """Result of comparing two blind graders and checking adjudicated overrides."""

    cap: int
    total_graded: int
    raw_agreement_count: int
    raw_agreement_rate: float
    cohens_kappa: float | None
    disagreement_blind_ids: tuple[str, ...]
    unresolved_disagreements: int
    final_labels_by_slot: Mapping[tuple[str, str], int]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["final_labels_by_slot"] = {
            f"{k[0]}::{k[1]}": v for k, v in self.final_labels_by_slot.items()
        }
        return d


def _extract_cap_response(row: Mapping[str, Any], *, cap: int) -> tuple[str | None, bool]:
    cap_outputs = row.get("cap_outputs")
    if isinstance(cap_outputs, Mapping) and str(cap) in cap_outputs:
        sub = cap_outputs[str(cap)]
        return sub.get("response"), bool(sub.get("truncated", False))
    return row.get("response"), bool(row.get("truncated", False))


def grade_e4r_generations(
    generation_rows: Sequence[Mapping[str, Any]],
    gold_items_by_qid: Mapping[str, Mapping[str, Any]],
    *,
    cap: int,
    adjudicated_labels: Mapping[tuple[str, str], int] | None = None,
) -> tuple[
    list[GradingDecision],
    dict[str, list[CandidateScoreRecord]],
    dict[str, float | None],
]:
    """Grade extracted generations at `cap` and build bound CandidateScoreRecords + C0 labels."""
    decisions: list[GradingDecision] = []
    score_records_by_qid: dict[str, list[CandidateScoreRecord]] = {}
    no_context_failure_by_qid: dict[str, float | None] = {}

    for row in generation_rows:
        qid = str(row["question_id"])
        cond = str(row["condition"])
        gold = gold_items_by_qid.get(qid)
        if gold is None:
            raise KeyError(f"Missing gold reference entry for question_id={qid!r}")
        resp_text, truncated = _extract_cap_response(row, cap=cap)
        adj_lbl = adjudicated_labels.get((qid, cond)) if adjudicated_labels else None

        dec = grade_response(
            question_id=qid,
            condition=cond,
            response=resp_text,
            aliases=gold["aliases"],
            question_text=gold.get("question"),
            primary_answer=gold.get("primary_answer"),
            technical_status=str(row.get("technical_status", "OK")),
            truncated=truncated,
            adjudicated_label=adj_lbl,
        )
        decisions.append(dec)
        y_val = float(dec.label) if dec.label is not None else None

        if cond == "C0":
            no_context_failure_by_qid[qid] = y_val
            continue

        score_records_by_qid.setdefault(qid, []).append(
            CandidateScoreRecord(
                question_id=qid,
                passage_id=str(row["passage_id"]),
                passage_digest=str(row["passage_digest"]),
                candidate_rank=int(row["candidate_rank"]),
                original_bm25_rank=int(row["original_bm25_rank"]),
                model_id=str(row["model_id"]),
                max_new_tokens_cap=int(cap),
                prompt_hash=str(row["prompt_sha256"]),
                probe_logit=float(row["probe_logit"]) if row.get("probe_logit") is not None else None,
                first_token_entropy=(
                    float(row["first_token_entropy"])
                    if row.get("first_token_entropy") is not None
                    else None
                ),
                first_token_prob_margin=(
                    float(row["first_token_prob_margin"])
                    if row.get("first_token_prob_margin") is not None
                    else None
                ),
                y_failure=y_val,
            )
        )

    return decisions, score_records_by_qid, no_context_failure_by_qid


def create_dual_grader_packets(
    generation_rows: Sequence[Mapping[str, Any]],
    gold_items_by_qid: Mapping[str, Mapping[str, Any]],
    *,
    cap: int,
    seed: int = 1729,
) -> tuple[BlindGraderPacket, BlindGraderPacket]:
    """Export two shuffled, condition/passage/score-blinded grader packets."""
    packets: list[BlindGraderPacket] = []
    for offset, grader_id in ((0, "grader_a"), (1, "grader_b")):
        pkt_seed = int(seed + offset)
        rows_with_keys: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for row in generation_rows:
            if row.get("technical_status") != "OK":
                continue
            qid = str(row["question_id"])
            cond = str(row["condition"])
            model_id = str(row.get("model_id", ""))
            gold = gold_items_by_qid[qid]
            resp_text, _truncated = _extract_cap_response(row, cap=cap)
            blind_id = hashlib.sha256(
                f"{pkt_seed}:{model_id}:{cap}:{qid}:{cond}".encode("utf-8")
            ).hexdigest()[:16]
            public_item = {
                "blind_id": blind_id,
                "max_new_tokens_cap": int(cap),
                "question": str(gold["question"]),
                "reference_aliases": list(gold["aliases"]),
                "generated_answer": "" if resp_text is None else str(resp_text),
                "rubric": BLIND_GRADING_RUBRIC,
            }
            secret = {
                "question_id": qid,
                "condition": cond,
                "model_id": model_id,
                "cap": int(cap),
                "prompt_sha256": str(row.get("prompt_sha256", "")),
            }
            rows_with_keys.append((public_item, secret))

        rng = np.random.default_rng(pkt_seed)
        order = rng.permutation(len(rows_with_keys))
        items = tuple(rows_with_keys[int(i)][0] for i in order)
        key_map = {rows_with_keys[int(i)][0]["blind_id"]: rows_with_keys[int(i)][1] for i in order}
        packets.append(
            BlindGraderPacket(
                grader_id=grader_id,
                cap=int(cap),
                seed=pkt_seed,
                items=items,
                secret_key_map=key_map,
            )
        )
    return packets[0], packets[1]


def _cohens_kappa(labels_a: Sequence[int], labels_b: Sequence[int]) -> float | None:
    if len(labels_a) != len(labels_b) or not labels_a:
        return None
    n = len(labels_a)
    p0 = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / n
    pa1 = sum(1 for a in labels_a if a == 1) / n
    pb1 = sum(1 for b in labels_b if b == 1) / n
    pe = pa1 * pb1 + (1.0 - pa1) * (1.0 - pb1)
    if pe >= 1.0 - 1e-12:
        return None
    return float((p0 - pe) / (1.0 - pe))


def _unblind_grader_labels(
    grader_packet: BlindGraderPacket,
    grader_responses: Sequence[Mapping[str, Any]],
) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], Mapping[str, Any]]]:
    labels: dict[tuple[str, str], int] = {}
    items_by_slot: dict[tuple[str, str], Mapping[str, Any]] = {}
    public_by_blind = {it["blind_id"]: it for it in grader_packet.items}
    for resp in grader_responses:
        bid = str(resp["blind_id"])
        if bid not in grader_packet.secret_key_map:
            raise KeyError(f"Unknown blind_id {bid!r} for {grader_packet.grader_id}")
        sec = grader_packet.secret_key_map[bid]
        lbl = int(resp["label"])
        if lbl not in (0, 1):
            raise ValueError(f"Grader label must be 0 or 1, got {lbl}")
        slot = (str(sec["question_id"]), str(sec["condition"]))
        labels[slot] = lbl
        items_by_slot[slot] = public_by_blind[bid]
    return labels, items_by_slot


def build_adjudicator_packet(
    packet_a: BlindGraderPacket,
    responses_a: Sequence[Mapping[str, Any]],
    packet_b: BlindGraderPacket,
    responses_b: Sequence[Mapping[str, Any]],
    *,
    seed: int = 2729,
) -> BlindGraderPacket:
    """Create a blinded third-adjudicator packet strictly for grader A vs B disagreements."""
    labels_a, public_a = _unblind_grader_labels(packet_a, responses_a)
    labels_b, _ = _unblind_grader_labels(packet_b, responses_b)
    if set(labels_a) != set(labels_b):
        raise ValueError("Grader A and B graded different sets of slots")

    disagreed_slots = sorted(slot for slot in labels_a if labels_a[slot] != labels_b[slot])
    rows_with_keys: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for qid, cond in disagreed_slots:
        pub = public_a[(qid, cond)]
        adj_id = hashlib.sha256(f"{seed}:adj:{packet_a.cap}:{qid}:{cond}".encode("utf-8")).hexdigest()[:16]
        rows_with_keys.append(
            (
                {
                    "blind_id": adj_id,
                    "max_new_tokens_cap": packet_a.cap,
                    "question": pub["question"],
                    "reference_aliases": pub["reference_aliases"],
                    "generated_answer": pub["generated_answer"],
                    "grader_labels_anonymized": sorted(
                        [labels_a[(qid, cond)], labels_b[(qid, cond)]]
                    ),
                    "rubric": BLIND_GRADING_RUBRIC,
                },
                {"question_id": qid, "condition": cond, "cap": packet_a.cap},
            )
        )
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(rows_with_keys))
    return BlindGraderPacket(
        grader_id="adjudicator",
        cap=packet_a.cap,
        seed=seed,
        items=tuple(rows_with_keys[int(i)][0] for i in order),
        secret_key_map={
            rows_with_keys[int(i)][0]["blind_id"]: rows_with_keys[int(i)][1]
            for i in order
        },
    )


def merge_dual_grader_outputs(
    packet_a: BlindGraderPacket,
    responses_a: Sequence[Mapping[str, Any]],
    packet_b: BlindGraderPacket,
    responses_b: Sequence[Mapping[str, Any]],
    *,
    adjudicator_packet: BlindGraderPacket | None = None,
    adjudicator_responses: Sequence[Mapping[str, Any]] | None = None,
) -> MergedAdjudicationSummary:
    """Merge grader A, grader B, and optional adjudicator decisions, computing Cohen's kappa."""
    labels_a, _ = _unblind_grader_labels(packet_a, responses_a)
    labels_b, _ = _unblind_grader_labels(packet_b, responses_b)
    if set(labels_a) != set(labels_b):
        raise ValueError("Grader A and B slot sets do not match")

    ordered_slots = sorted(labels_a)
    vec_a = [labels_a[s] for s in ordered_slots]
    vec_b = [labels_b[s] for s in ordered_slots]
    disagreed = [s for s in ordered_slots if labels_a[s] != labels_b[s]]

    adj_labels: dict[tuple[str, str], int] = {}
    if adjudicator_packet is not None and adjudicator_responses is not None:
        adj_labels, _ = _unblind_grader_labels(adjudicator_packet, adjudicator_responses)

    final_labels: dict[tuple[str, str], int] = {}
    unresolved = 0
    for slot in ordered_slots:
        if labels_a[slot] == labels_b[slot]:
            final_labels[slot] = labels_a[slot]
        elif slot in adj_labels:
            final_labels[slot] = adj_labels[slot]
        else:
            unresolved += 1

    agree_count = sum(1 for a, b in zip(vec_a, vec_b, strict=True) if a == b)
    n_total = len(ordered_slots)
    return MergedAdjudicationSummary(
        cap=packet_a.cap,
        total_graded=n_total,
        raw_agreement_count=agree_count,
        raw_agreement_rate=(agree_count / n_total) if n_total else 0.0,
        cohens_kappa=_cohens_kappa(vec_a, vec_b),
        disagreement_blind_ids=tuple(f"{q}::{c}" for q, c in disagreed),
        unresolved_disagreements=unresolved,
        final_labels_by_slot=final_labels,
    )
