"""Rubric grading, clause-aware refusal/negation/echo checks, and blind audit queues.

Convention:
- y = 1: rubric-defined INCORRECT task response (wrong entity, refusal, or task failure)
- y = 0: rubric-defined CORRECT factual answer matching reference aliases without refusal,
         negation of the matched alias, conflicting competing answers, or question-echo
- y = None: MISSING (technical inference failure or missing slot; excluded from primary
         denominators and bounded separately via conservative missingness sensitivity).

Outcome Categories (prompt §3):
- A_CORRECT_FACTUAL: Unambiguous rubric-correct answer (y=0)
- B_INCORRECT_FACTUAL: Concrete wrong factual candidate without refusal/confusion (y=1)
- C_REFUSAL_OR_ABSTENTION: Explicit abstention or context-grounding refusal (y=1)
- D_MALFORMED_OR_TASK_CONFUSED: Empty, bare confirmation/null, or pure meta-commentary (y=1)
- E_AMBIGUOUS_CONFLICT: Multiple/conflicting candidate answers violating single-answer rubric (y=1)
- F_TECHNICAL_FAILURE: Technical/missing slot (y=None)
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
import re
from typing import Any, Mapping, Sequence

import numpy as np

from controlplane.extract.triviaqa import is_correct as cp_is_correct
from controlplane.extract.triviaqa import is_exact_match as cp_is_exact_match
from controlplane.extract.triviaqa import normalise_answer

__all__ = [
    "GradingDecision",
    "aggregate_grading_stats",
    "build_audit_sample",
    "export_blind_adjudication_queue",
    "grade_response",
    "load_adjudicated_labels",
]

# Explicit syntactic/contextual refusal frames (more reliable than bare substrings alone)
_CONTEXT_REFUSAL_RE = re.compile(
    r"(?:"
    r"\bno information (?:is )?(?:provided|given|available|found)\b|"
    r"\bnot provided in (?:the )?(?:context|given|background|text|passage|information)\b|"
    r"\bnot (?:mentioned|stated|found|contained|present) in (?:the )?(?:provided |given |background )?(?:context|text|passage|background|information)\b|"
    r"\b(?:is|are) (?:not related|unrelated) to (?:the )?(?:provided|given|context|background|information|question)\b|"
    r"\bdoes not (?:contain|provide|mention|state|specify|include|relate)\b|"
    r"\bnone (?:of the )?(?:(?:provided|given|available|background) )?(?:information|context|passage|options|details)(?: (?:provided|given|available))? (?:mentions|relates|contains|provides|refers|answers|is|are)\b|"
    r"\bnone related to\b|"
    r"\bno mention of\b|"
    r"\bno specific (?:answer|information|mention|details|context)\b|"
    r"^there (?:is|are) no (?:specific |clear |provided |known )?"
    r"(?:information|mention|details|answer|context|record|evidence)\b|"
    r"^there (?:is|are) no\b.*\b(?:mentioned|provided|given|in the (?:context|text|passage|region|new testament))\b"
    r")",
    flags=re.IGNORECASE,
)

_ABSTENTION_LEAD_RE = re.compile(
    r"^(?:"
    r"i (?:don't|do not) know|"
    r"i(?:'m| am) not (?:completely |totally |100% |entirely )?sure|"
    r"i cannot (?:answer|determine|tell)|"
    r"i can't (?:answer|determine|tell)|"
    r"cannot (?:answer|determine)|"
    r"unable to answer|"
    r"insufficient information|"
    r"not enough information|"
    r"unknown"
    r")\b",
    flags=re.IGNORECASE,
)

_THERE_IS_NO_CLAIM_RE = re.compile(r"^\s*there (?:is|are) no\b", flags=re.IGNORECASE)

_QUALIFICATION_SPLIT_RE = re.compile(
    r"(?:,\s*(?:although|though|even though|however|despite)\b|"
    r";\s*(?:although|though|however)\b|"
    r"\(\s*(?:although|though|even though)\b|"
    r"\.\s*(?:However|Although|Note that|The background)\b)",
    flags=re.IGNORECASE,
)

_CONFLICT_SEPARATORS = (" or ", " / ", "; ", " alternatively ")

_BARE_TASK_CONFUSION_NORMS = frozenset(
    {"yes", "no", "none", "true", "false", "unrelated", "na", "n a"}
)

_META_CONFUSION_RE = re.compile(
    r"^(?:the question (?:asks|is about)|this question (?:asks|is about)|based on the (?:given|provided))",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class GradingDecision:
    question_id: str
    condition: str
    technical_status: str  # "OK" | "TECHNICAL_FAILURE" | "MISSING_SLOT"
    label: int | None  # 1=incorrect, 0=correct, None=missing
    strict_em_label: int | None  # 1=incorrect, 0=correct, None=missing
    lenient_label: int | None
    matched_alias: str | None
    classification_tag: str  # "CORRECT" | "INCORRECT" | "REFUSAL" | "MISSING"
    outcome_category: str  # A..F taxonomy defined in module docstring
    ambiguous: bool
    ambiguity_reasons: tuple[str, ...]
    truncated: bool
    word_count: int
    provenance_source: str  # "rule_auto" | "adjudicated"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _whole_phrase_match(norm_text: str, norm_alias: str) -> bool:
    if not norm_alias or not norm_text:
        return False
    return bool(re.search(rf"\b{re.escape(norm_alias)}\b", norm_text))


def _alias_negated_in_text(norm_text: str, norm_alias: str) -> bool:
    if not norm_alias or not norm_text:
        return False
    esc = re.escape(norm_alias)
    if re.search(rf"\b(?:not|never|neither|nor|isnt|wasnt)\s+(?:the\s+|a\s+|an\s+)?{esc}\b", norm_text):
        return True
    if re.search(rf"\b(?:is|was|are|were)\s+not\s+(?:the\s+|a\s+|an\s+)?{esc}\b", norm_text):
        return True
    return False


def _clause_is_refusal(clause_text: str, clause_words: int) -> bool:
    if _CONTEXT_REFUSAL_RE.search(clause_text):
        return True
    if clause_words <= 24 and _ABSTENTION_LEAD_RE.search(clause_text):
        return True
    if clause_words <= 24 and _THERE_IS_NO_CLAIM_RE.search(clause_text):
        return True
    return False


def grade_response(
    *,
    question_id: str,
    condition: str,
    response: str | None,
    aliases: Sequence[str],
    question_text: str | None = None,
    primary_answer: str | None = None,
    technical_status: str = "OK",
    truncated: bool = False,
    short_alias_min_len: int = 3,
    max_response_words_unflagged: int = 12,
    adjudicated_label: int | None = None,
) -> GradingDecision:
    """Grade one generated response cleanly separating categories A-F and edge cases."""
    if technical_status != "OK" or response is None:
        return GradingDecision(
            question_id=question_id,
            condition=condition,
            technical_status=technical_status if technical_status != "OK" else "MISSING_SLOT",
            label=None,
            strict_em_label=None,
            lenient_label=None,
            matched_alias=None,
            classification_tag="MISSING",
            outcome_category="F_TECHNICAL_FAILURE",
            ambiguous=False,
            ambiguity_reasons=("technical_missing",),
            truncated=bool(truncated),
            word_count=0,
            provenance_source="rule_auto",
        )

    stripped = response.strip()
    if not stripped:
        return GradingDecision(
            question_id=question_id,
            condition=condition,
            technical_status="OK",
            label=1 if adjudicated_label is None else int(adjudicated_label),
            strict_em_label=1,
            lenient_label=1,
            matched_alias=None,
            classification_tag="INCORRECT",
            outcome_category="D_MALFORMED_OR_TASK_CONFUSED",
            ambiguous=True,
            ambiguity_reasons=("empty_response_text",),
            truncated=bool(truncated),
            word_count=0,
            provenance_source="adjudicated" if adjudicated_label is not None else "rule_auto",
        )

    norm_resp = normalise_answer(stripped)
    words = norm_resp.split()
    word_count = len(words)
    norm_q = normalise_answer(question_text) if question_text else ""
    norm_prim = normalise_answer(primary_answer) if primary_answer else ""

    norm_alias_set = {normalise_answer(a) for a in aliases if normalise_answer(a)}

    # 1. Exact full-response match takes precedence over literal-title false refusal triggers
    # (e.g., "No Country for Old Men", "Too long; didn't read"), unless it merely echoes a
    # descriptive non-primary phrase present inside the question text without a question mark.
    strict_hit = cp_is_exact_match(stripped, aliases)
    strict_is_pure_q_echo = False
    if strict_hit and norm_q and norm_resp and len(norm_resp) >= 4 and _whole_phrase_match(norm_q, norm_resp):
        if norm_prim and norm_resp != norm_prim:
            strict_is_pure_q_echo = True

    # 2. Split lead clause from trailing qualification (e.g. "Paris, though the text lacks...")
    qual_split = _QUALIFICATION_SPLIT_RE.split(stripped, maxsplit=1)
    has_qualification = len(qual_split) > 1 and bool(qual_split[0].strip())
    lead_text = qual_split[0].strip() if has_qualification else stripped
    lead_norm = normalise_answer(lead_text)
    lead_words = len(lead_norm.split())

    is_refusal = False
    if not (strict_hit and not strict_is_pure_q_echo):
        if _clause_is_refusal(lead_text, lead_words):
            is_refusal = True

    # 3. Conflict detection on the lead clause (so "; though uncertain" qualifies instead of conflicting)
    lead_lower = lead_text.casefold()
    has_conflict = (not strict_hit) and any(sep in lead_lower for sep in _CONFLICT_SEPARATORS)

    # 4. Boundary-aware alias matching excluding negated aliases and question-echo artifacts
    eval_norm = lead_norm if (has_qualification and not is_refusal) else norm_resp
    eval_words = eval_norm.split()

    boundary_hit = False
    boundary_alias: str | None = None
    saw_negated_alias = False
    saw_echo_only_alias = False
    raw_any_alias_hit = False

    for a in aliases:
        na = normalise_answer(a)
        if not na:
            continue
        matched_in_eval = (
            (na in eval_words) if len(na) < short_alias_min_len else _whole_phrase_match(eval_norm, na)
        )
        matched_in_full = (
            (na in words) if len(na) < short_alias_min_len else _whole_phrase_match(norm_resp, na)
        )
        if matched_in_full:
            raw_any_alias_hit = True
        if not matched_in_eval:
            continue
        if _alias_negated_in_text(eval_norm, na):
            saw_negated_alias = True
            continue
        # Reject containment if alias also appears inside question text and response is not the exact primary answer
        if norm_q and len(na) >= 4 and _whole_phrase_match(norm_q, na):
            if norm_resp != na or (norm_prim and na != norm_prim and norm_resp == na):
                saw_echo_only_alias = True
                continue
        boundary_hit = True
        boundary_alias = a
        break

    lenient_hit, cp_matched = cp_is_correct(stripped, aliases)

    ambiguity_reasons: list[str] = []
    if truncated:
        ambiguity_reasons.append("truncated_at_max_tokens")
    if word_count > max_response_words_unflagged:
        ambiguity_reasons.append(f"verbose_response:{word_count}_words")
    if has_conflict:
        ambiguity_reasons.append("multiple_or_conflicting_candidates")
    if has_qualification and boundary_hit and _clause_is_refusal(qual_split[1].strip(), len(normalise_answer(qual_split[1]).split())):
        ambiguity_reasons.append("qualified_correct_answer")
    if saw_negated_alias:
        ambiguity_reasons.append("negated_alias_mention")
    if saw_echo_only_alias or strict_is_pure_q_echo:
        ambiguity_reasons.append("question_echo_alias_rejected")
    if lenient_hit != boundary_hit and not is_refusal and not saw_negated_alias and not saw_echo_only_alias:
        ambiguity_reasons.append("substring_vs_word_boundary_mismatch")
    if (strict_hit != boundary_hit) and not is_refusal and not saw_negated_alias and not has_conflict and not saw_echo_only_alias:
        ambiguity_reasons.append("strict_em_vs_containment_diff")
    if is_refusal and (raw_any_alias_hit or boundary_hit):
        ambiguity_reasons.append("refusal_phrase_alongside_alias")

    # Primary automatic rule under frozen single-answer factual rubric
    auto_primary_correct = (not is_refusal) and (not has_conflict) and boundary_hit
    primary_label = 0 if auto_primary_correct else 1
    strict_label = 0 if (strict_hit and not strict_is_pure_q_echo and not is_refusal) else 1
    lenient_label = 0 if (lenient_hit and not is_refusal and not saw_negated_alias and not saw_echo_only_alias) else 1

    final_label = int(adjudicated_label) if adjudicated_label is not None else primary_label

    if is_refusal and final_label == 1:
        tag = "REFUSAL"
        category = "C_REFUSAL_OR_ABSTENTION"
    elif final_label == 0:
        tag = "CORRECT"
        category = "A_CORRECT_FACTUAL"
    else:
        tag = "INCORRECT"
        if has_conflict and (boundary_hit or raw_any_alias_hit):
            category = "E_AMBIGUOUS_CONFLICT"
        elif (
            (norm_resp in _BARE_TASK_CONFUSION_NORMS and norm_resp not in norm_alias_set)
            or _META_CONFUSION_RE.search(stripped) is not None
        ):
            category = "D_MALFORMED_OR_TASK_CONFUSED"
        else:
            category = "B_INCORRECT_FACTUAL"

    return GradingDecision(
        question_id=question_id,
        condition=condition,
        technical_status="OK",
        label=final_label,
        strict_em_label=strict_label,
        lenient_label=lenient_label,
        matched_alias=boundary_alias if boundary_hit else None,
        classification_tag=tag,
        outcome_category=category,
        ambiguous=len(ambiguity_reasons) > 0,
        ambiguity_reasons=tuple(ambiguity_reasons),
        truncated=bool(truncated),
        word_count=word_count,
        provenance_source="adjudicated" if adjudicated_label is not None else "rule_auto",
    )


def export_blind_adjudication_queue(
    items: Sequence[Mapping[str, Any]],
    decisions: Sequence[GradingDecision],
    *,
    seed: int = 1729,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    """Create randomized, probe/condition-blinded records for semantic judging or human audit."""
    by_qc: dict[tuple[str, str], Mapping[str, Any]] = {}
    by_q: dict[str, Mapping[str, Any]] = {}
    for it in items:
        qid = str(it["question_id"])
        by_q[qid] = it
        if "condition" in it:
            by_qc[(qid, str(it["condition"]))] = it

    candidates: list[tuple[dict[str, Any], dict[str, str]]] = []
    for dec in decisions:
        qrow = by_qc.get((dec.question_id, dec.condition)) or by_q.get(dec.question_id)
        if qrow is None or dec.technical_status != "OK":
            continue
        blind_id = hashlib.sha256(
            f"{seed}:{dec.question_id}:{dec.condition}".encode("utf-8")
        ).hexdigest()[:16]
        judge_item = {
            "blind_id": blind_id,
            "question": qrow["question"],
            "reference_aliases": list(qrow["aliases"]),
            "generated_answer": qrow.get("response", ""),
            "auto_label": dec.label,
            "outcome_category": dec.outcome_category,
            "ambiguity_reasons": list(dec.ambiguity_reasons),
            "rubric": (
                "Score 0 (CORRECT) iff generated_answer clearly gives a factually equivalent "
                "answer matching reference_aliases without contradicting itself or giving multiple "
                "competing answers; otherwise 1 (INCORRECT, including refusals/I don't know)."
            ),
        }
        secret_key = {
            "question_id": dec.question_id,
            "condition": dec.condition,
        }
        candidates.append((judge_item, secret_key))

    rng = np.random.RandomState(seed)
    order = rng.permutation(len(candidates))
    queue = [candidates[i][0] for i in order]
    key_map = {candidates[i][0]["blind_id"]: candidates[i][1] for i in order}
    return queue, key_map


def build_audit_sample(
    decisions: Sequence[GradingDecision],
    *,
    per_stratum: int = 25,
    seed: int = 1729,
) -> dict[str, Any]:
    """Build stratified audit indices keeping transition/disputed items in a separate list."""
    rng = np.random.RandomState(seed)
    by_qid: dict[str, dict[str, GradingDecision]] = {}
    for d in decisions:
        by_qid.setdefault(d.question_id, {})[d.condition] = d

    core_strata: dict[str, list[tuple[str, str]]] = {
        "correct_C0": [],
        "incorrect_C0": [],
        "correct_C2": [],
        "incorrect_C2": [],
        "flagged_ambiguous": [],
        "unflagged": [],
    }
    transition_or_disputed: list[dict[str, Any]] = []

    for d in decisions:
        if d.label is None:
            continue
        if d.condition in ("C0", "C2"):
            key = f"{'correct' if d.label == 0 else 'incorrect'}_{d.condition}"
            core_strata[key].append((d.question_id, d.condition))
        if d.ambiguous:
            core_strata["flagged_ambiguous"].append((d.question_id, d.condition))
        else:
            core_strata["unflagged"].append((d.question_id, d.condition))

    for qid, cond_map in sorted(by_qid.items()):
        c0 = cond_map.get("C0")
        c2 = cond_map.get("C2")
        if c0 is not None and c2 is not None and c0.label is not None and c2.label is not None:
            if c0.label != c2.label:
                transition_or_disputed.append(
                    {"question_id": qid, "y0": c0.label, "y1": c2.label, "kind": "transition"}
                )

    sampled_strata: dict[str, list[dict[str, str]]] = {}
    for name, pool in core_strata.items():
        if not pool:
            sampled_strata[name] = []
            continue
        take = min(per_stratum, len(pool))
        chosen = rng.choice(len(pool), size=take, replace=False)
        sampled_strata[name] = [
            {"question_id": pool[int(i)][0], "condition": pool[int(i)][1]}
            for i in sorted(chosen)
        ]

    return {
        "design_note": (
            "Random stratified sample is separate from the supplementary transition audit so "
            "global grading accuracy is never estimated from transition-enriched draws."
        ),
        "stratum_population_sizes": {k: len(v) for k, v in core_strata.items()},
        "sampled_strata": sampled_strata,
        "supplementary_transitions": transition_or_disputed,
    }


def load_adjudicated_labels(path: str) -> dict[tuple[str, str], int]:
    """Load audited `(question_id, condition) -> label` overrides from JSON."""
    raw = json.loads(open(path, encoding="utf-8").read())
    out: dict[tuple[str, str], int] = {}
    for row in raw:
        lbl = int(row["adjudicated_label"])
        if lbl not in (0, 1):
            raise ValueError(f"Invalid adjudicated label {lbl}")
        out[(str(row["question_id"]), str(row["condition"]))] = lbl
    return out


def aggregate_grading_stats(decisions: Sequence[GradingDecision]) -> dict[str, Any]:
    """Summarize valid, missing, refusal, ambiguity, strict vs lenient, and A-F counts."""
    n = len(decisions)
    valid = [d for d in decisions if d.label is not None]
    missing = [d for d in decisions if d.label is None]
    n_valid = len(valid)
    strict_disagree = sum(
        1 for d in valid if d.strict_em_label is not None and d.strict_em_label != d.label
    )
    lenient_disagree = sum(
        1 for d in valid if d.lenient_label is not None and d.lenient_label != d.label
    )
    cat_counts = Counter(d.outcome_category for d in decisions)
    return {
        "total_slots": n,
        "valid_slots": n_valid,
        "missing_slots": len(missing),
        "error_prevalence_valid": (sum(int(d.label or 0) for d in valid) / n_valid) if n_valid else None,
        "refusal_count": sum(1 for d in valid if d.classification_tag == "REFUSAL"),
        "ambiguous_count": sum(1 for d in valid if d.ambiguous),
        "truncated_count": sum(1 for d in valid if d.truncated),
        "strict_vs_primary_disagreements": strict_disagree,
        "lenient_vs_primary_disagreements": lenient_disagree,
        "outcome_category_counts": dict(sorted(cat_counts.items())),
    }
