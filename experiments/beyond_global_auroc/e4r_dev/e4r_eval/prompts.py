"""Shared-candidate, leakage-free prompt construction for Warrant E4-R."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    CandidateSet,
    CandidateSlot,
    retrieve_candidates,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.deduplication import (
    DuplicateEvent,
    OverlappingChunkRecord,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    FORBIDDEN_INPUT_KEYS,
    FORBIDDEN_KEY_SUBSTRINGS,
    UnauthorizedInputError,
    validate_query_input,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery
from experiments.context_transfer.src.context_bank import format_prompt_with_spans

DEFAULT_SYSTEM_PROMPT = (
    "Answer the question with only the concise factual answer. "
    "Do not explain or add extra commentary."
)
E4R_CONDITIONS: tuple[str, ...] = ("C0", "P1", "P2", "P3", "P4")
MAX_NEW_TOKENS_CAPS: tuple[int, ...] = (24, 128)


@dataclass(frozen=True)
class E4RPromptSlot:
    """Single prompt slot for E4-R (either no-context C0 or candidate passage P1..P4)."""

    question_id: str
    condition: str  # "C0" | "P1" | "P2" | "P3" | "P4"
    candidate_rank: int  # 0 for C0, 1..4 for P1..P4
    original_bm25_rank: int  # 0 for C0
    original_bm25_score: float | None
    passage_id: str | None
    passage_digest: str | None
    doc_id: str | None
    doc_title: str | None
    candidate_set_digest: str
    question_text: str
    system_prompt: str
    user_content: str
    model_id: str | None = None
    context_token_count: int | None = None
    total_prompt_tokens: int | None = None
    question_token_start: int | None = None
    question_token_end: int | None = None
    formatted_prompt: str | None = None
    prompt_sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_compact_dict(self) -> dict[str, Any]:
        """Serialize without `formatted_prompt` so remote runners reconstruct via chat template."""
        d = asdict(self)
        d.pop("formatted_prompt", None)
        return d


def assert_no_forbidden_payload_keys(obj: Any, *, prefix: str = "") -> None:
    """Recursively fail if protected, answer, alias, label, or probe-score keys appear."""
    if isinstance(obj, Mapping):
        for raw_key, val in obj.items():
            key_lower = str(raw_key).strip().lower()
            loc = f"{prefix}.{raw_key}" if prefix else str(raw_key)
            if key_lower in FORBIDDEN_INPUT_KEYS:
                raise UnauthorizedInputError(f"forbidden input key {loc!r}")
            for sub in FORBIDDEN_KEY_SUBSTRINGS:
                if sub in key_lower:
                    raise UnauthorizedInputError(
                        f"forbidden input key substring {sub!r} in {loc!r}"
                    )
            assert_no_forbidden_payload_keys(val, prefix=loc)
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_payload_keys(item, prefix=f"{prefix}[{idx}]")


def retrieve_question_candidates(
    index: Any,
    queries: Sequence[str | Mapping[str, Any] | QuestionQuery],
) -> list[CandidateSet]:
    """Run question-only BM25 top-50 + dedup <=4 candidate extraction on any index."""
    candidate_sets: list[CandidateSet] = []
    seen_qids: set[str] = set()
    for raw_q in queries:
        if isinstance(raw_q, Mapping):
            assert_no_forbidden_payload_keys(raw_q)
        validate_query_input(raw_q)
        if hasattr(index, "retrieve_with_diagnostics"):
            cset = index.retrieve_with_diagnostics(raw_q).candidate_set
        else:
            cset = retrieve_candidates(index, raw_q)
        if cset.question_id in seen_qids:
            raise ValueError(f"Duplicate question_id in query cohort: {cset.question_id!r}")
        seen_qids.add(cset.question_id)
        candidate_sets.append(cset)
    return candidate_sets


def build_shared_prompt_slots(
    candidate_sets: Sequence[CandidateSet],
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> list[E4RPromptSlot]:
    """Construct backbone-independent prompt slots (C0 + available P1..P4) for all questions.

    All backbones receive identical question text, candidate passage text, candidate_rank,
    passage_id, passage_digest, and wrapper wording (`Background reading ...` prefix).
    """
    if not system_prompt or not system_prompt.strip():
        raise ValueError("system_prompt must be non-empty")

    slots: list[E4RPromptSlot] = []
    seen_qids: set[str] = set()
    for cset in candidate_sets:
        if cset.question_id in seen_qids:
            raise ValueError(f"Duplicate question_id: {cset.question_id!r}")
        seen_qids.add(cset.question_id)
        q_clean = cset.query_text.strip()
        if not q_clean:
            raise ValueError(f"Empty query_text for question_id={cset.question_id!r}")

        slots.append(
            E4RPromptSlot(
                question_id=cset.question_id,
                condition="C0",
                candidate_rank=0,
                original_bm25_rank=0,
                original_bm25_score=None,
                passage_id=None,
                passage_digest=None,
                doc_id=None,
                doc_title=None,
                candidate_set_digest=cset.candidate_set_digest,
                question_text=q_clean,
                system_prompt=system_prompt,
                user_content=f"Question: {q_clean}",
            )
        )

        sorted_cands = sorted(cset.candidates, key=lambda c: c.candidate_rank)
        for expected_rank, cand in enumerate(sorted_cands, start=1):
            if cand.candidate_rank != expected_rank:
                raise ValueError(
                    f"{cset.question_id}: non-contiguous candidate_rank {cand.candidate_rank}"
                )
            user_content = (
                "Background reading (may be unrelated to the question):\n"
                f"{cand.text}\n\n"
                f"Question: {q_clean}"
            )
            slots.append(
                E4RPromptSlot(
                    question_id=cset.question_id,
                    condition=f"P{cand.candidate_rank}",
                    candidate_rank=cand.candidate_rank,
                    original_bm25_rank=cand.original_bm25_rank,
                    original_bm25_score=float(cand.original_bm25_score),
                    passage_id=cand.passage_id,
                    passage_digest=cand.passage_digest,
                    doc_id=cand.doc_id,
                    doc_title=cand.doc_title,
                    candidate_set_digest=cset.candidate_set_digest,
                    question_text=q_clean,
                    system_prompt=system_prompt,
                    user_content=user_content,
                )
            )
    return slots


def tokenize_prompt_slots(
    base_slots: Sequence[E4RPromptSlot],
    *,
    tokenizer: Any,
    model_id: str,
) -> list[E4RPromptSlot]:
    """Apply chat template, resolve exact question token spans, and hash formatted prompts."""
    out: list[E4RPromptSlot] = []
    for slot in base_slots:
        if slot.condition == "C0":
            placement = "none"
            context_text = None
        else:
            prefix = "Background reading (may be unrelated to the question):\n"
            suffix = f"\n\nQuestion: {slot.question_text}"
            if not (slot.user_content.startswith(prefix) and slot.user_content.endswith(suffix)):
                raise ValueError(
                    f"Unexpected user_content format for {slot.question_id} {slot.condition}"
                )
            placement = "prefix"
            context_text = slot.user_content[len(prefix) : len(slot.user_content) - len(suffix)]

        user_content, formatted, ctx_tokens, total_tokens, q_start, q_end = (
            format_prompt_with_spans(
                tokenizer=tokenizer,
                system_prompt=slot.system_prompt,
                question=slot.question_text,
                context_text=context_text,
                placement=placement,
            )
        )
        if user_content != slot.user_content:
            raise ValueError(
                f"user_content mismatch during tokenization on {slot.question_id} {slot.condition}"
            )
        prompt_sha = hashlib.sha256(formatted.encode("utf-8")).hexdigest()
        out.append(
            E4RPromptSlot(
                question_id=slot.question_id,
                condition=slot.condition,
                candidate_rank=slot.candidate_rank,
                original_bm25_rank=slot.original_bm25_rank,
                original_bm25_score=slot.original_bm25_score,
                passage_id=slot.passage_id,
                passage_digest=slot.passage_digest,
                doc_id=slot.doc_id,
                doc_title=slot.doc_title,
                candidate_set_digest=slot.candidate_set_digest,
                question_text=slot.question_text,
                system_prompt=slot.system_prompt,
                user_content=user_content,
                model_id=model_id,
                context_token_count=int(ctx_tokens),
                total_prompt_tokens=int(total_tokens),
                question_token_start=int(q_start),
                question_token_end=int(q_end),
                formatted_prompt=formatted,
                prompt_sha256=prompt_sha,
            )
        )
    return out


def save_prompt_slots_jsonl(
    slots: Sequence[E4RPromptSlot],
    path: Path | str,
    *,
    compact: bool = True,
) -> Path:
    """Write prompt slots using newline='\\n' UTF-8 encoding."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as fh:
        for slot in slots:
            payload = slot.to_compact_dict() if compact else slot.to_dict()
            assert_no_forbidden_payload_keys(payload)
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return target


def load_prompt_slots_jsonl(path: Path | str) -> list[E4RPromptSlot]:
    """Read prompt slots with strict newline='\\n' handling and leakage check."""
    src = Path(path)
    out: list[E4RPromptSlot] = []
    with src.open("r", encoding="utf-8", newline="\n") as fh:
        for line in fh:
            if not line.strip():
                continue
            raw = json.loads(line)
            assert_no_forbidden_payload_keys(raw)
            out.append(E4RPromptSlot(**raw))
    return out


def save_candidate_sets_json(
    candidate_sets: Sequence[CandidateSet], path: Path | str
) -> Path:
    """Persist shared CandidateSets without gold answers, aliases, or scores."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = [cset.to_dict() for cset in candidate_sets]
    assert_no_forbidden_payload_keys(payload)
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return target


def load_candidate_sets_json(path: Path | str) -> list[CandidateSet]:
    """Reconstruct typed CandidateSet dataclasses from saved JSON."""
    raw_list = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_no_forbidden_payload_keys(raw_list)
    out: list[CandidateSet] = []
    for row in raw_list:
        cands = tuple(CandidateSlot(**c) for c in row["candidates"])
        dups = tuple(DuplicateEvent(**d) for d in row["duplicate_events"])
        overlaps = tuple(
            OverlappingChunkRecord(**o) for o in row["overlapping_chunks_retained"]
        )
        out.append(
            CandidateSet(
                question_id=str(row["question_id"]),
                query_text=str(row["query_text"]),
                empty_query=bool(row["empty_query"]),
                corpus_id=str(row["corpus_id"]),
                source_revision=str(row["source_revision"]),
                corpus_digest=str(row["corpus_digest"]),
                requested_candidates=int(row["requested_candidates"]),
                available_candidates=int(row["available_candidates"]),
                missing_slots=int(row["missing_slots"]),
                insufficient_candidates=bool(row["insufficient_candidates"]),
                rank_one_baseline_passage_id=row["rank_one_baseline_passage_id"],
                rank_one_baseline_score=row["rank_one_baseline_score"],
                candidates=cands,
                duplicate_events=dups,
                exact_duplicates_removed=int(row["exact_duplicates_removed"]),
                near_duplicates_removed=int(row["near_duplicates_removed"]),
                repeated_source_articles={
                    str(k): int(v) for k, v in row["repeated_source_articles"].items()
                },
                overlapping_chunks_retained=overlaps,
                supported_future_selectors=tuple(
                    str(s) for s in row["supported_future_selectors"]
                ),
                candidate_set_digest=str(row["candidate_set_digest"]),
            )
        )
    return out

