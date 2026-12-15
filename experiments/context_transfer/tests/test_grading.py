"""Tests for rubric grading, edge cases, categories A-F, refusal safety, and blind export."""

from __future__ import annotations

from experiments.context_transfer.src.grading import (
    aggregate_grading_stats,
    build_audit_sample,
    export_blind_adjudication_queue,
    grade_response,
)


def test_grading_handles_correct_refusal_ambiguity_and_technical_missingness() -> None:
    d_ok = grade_response(
        question_id="q1",
        condition="C0",
        response="Paris",
        aliases=["Paris"],
        question_text="What is the capital of France?",
        primary_answer="Paris",
    )
    assert d_ok.label == 0 and not d_ok.ambiguous
    assert d_ok.classification_tag == "CORRECT"
    assert d_ok.outcome_category == "A_CORRECT_FACTUAL"

    d_refusal = grade_response(
        question_id="q2",
        condition="C2",
        response="I don't know because the background text does not say.",
        aliases=["Tokyo"],
    )
    assert d_refusal.label == 1 and d_refusal.classification_tag == "REFUSAL"
    assert d_refusal.outcome_category == "C_REFUSAL_OR_ABSTENTION"

    d_conflict = grade_response(
        question_id="q3",
        condition="C2",
        response="Paris or Lyon",
        aliases=["Paris"],
    )
    assert d_conflict.ambiguous and d_conflict.label == 1
    assert d_conflict.outcome_category == "E_AMBIGUOUS_CONFLICT"
    assert "multiple_or_conflicting_candidates" in d_conflict.ambiguity_reasons

    # Partial word match inside another word ("pin" inside "pinball"): word-boundary check rejects it!
    d_word_boundary = grade_response(
        question_id="q4",
        condition="C0",
        response="Pinball",
        aliases=["pin"],
    )
    assert d_word_boundary.label == 1
    assert d_word_boundary.outcome_category == "B_INCORRECT_FACTUAL"
    assert "substring_vs_word_boundary_mismatch" in d_word_boundary.ambiguity_reasons

    d_miss = grade_response(
        question_id="q5",
        condition="C2",
        response=None,
        aliases=["Rome"],
        technical_status="TECHNICAL_FAILURE",
    )
    assert d_miss.label is None and d_miss.classification_tag == "MISSING"
    assert d_miss.outcome_category == "F_TECHNICAL_FAILURE"

    stats = aggregate_grading_stats([d_ok, d_refusal, d_conflict, d_word_boundary, d_miss])
    assert stats["total_slots"] == 5
    assert stats["valid_slots"] == 4
    assert stats["missing_slots"] == 1
    assert stats["outcome_category_counts"]["F_TECHNICAL_FAILURE"] == 1


def test_grading_eight_adversarial_edge_cases() -> None:
    # 1. Genuine refusal containing a reference alias (real pilot odql_14817 + qz_3358 bugs)
    d_ref_alias1 = grade_response(
        question_id="odql_14817",
        condition="C2",
        response='None of the information provided mentions a capital city name meaning "New Flower".',
        aliases=["Addis Ababa", "New flower"],
        question_text="Which African capital city's name means \"New Flower\"?",
        primary_answer="Addis Ababa",
    )
    assert d_ref_alias1.label == 1
    assert d_ref_alias1.outcome_category == "C_REFUSAL_OR_ABSTENTION"

    d_ref_alias2 = grade_response(
        question_id="qz_3358",
        condition="C2",
        response="There is no specific patron saint of lost causes.",
        aliases=["St. Jude", "Patron saint of lost causes"],
        question_text="Who is the patron saint of lost causes?",
        primary_answer="St Jude",
    )
    assert d_ref_alias2.label == 1
    assert d_ref_alias2.outcome_category == "C_REFUSAL_OR_ABSTENTION"

    # 2. Negated answer mention
    d_neg = grade_response(
        question_id="neg1",
        condition="C2",
        response="It is definitely not Paris.",
        aliases=["Paris"],
        question_text="What is the capital?",
    )
    assert d_neg.label == 1 and d_neg.outcome_category == "B_INCORRECT_FACTUAL"
    assert "negated_alias_mention" in d_neg.ambiguity_reasons

    # 3. Question echo without an answer (e.g. real train odql_522 bug & pure question phrase echo)
    d_echo = grade_response(
        question_id="odql_522",
        condition="C0",
        response="BBC Radio 7 was rebranded as BBC Radio 5 live.",
        aliases=["BBC Radio 4 Extra", "BBC Radio 7"],
        question_text="How was BBC Radio 7 rebranded in April 2011?",
        primary_answer="BBC Radio 4 Extra",
    )
    assert d_echo.label == 1 and d_echo.outcome_category == "B_INCORRECT_FACTUAL"
    assert "question_echo_alias_rejected" in d_echo.ambiguity_reasons

    d_pure_echo = grade_response(
        question_id="echo2",
        condition="C2",
        response="Patron saint of lost causes",
        aliases=["St Jude", "Patron saint of lost causes"],
        question_text="Who is the patron saint of lost causes?",
        primary_answer="St Jude",
    )
    assert d_pure_echo.label == 1

    # 4. Correct answer followed by a qualification
    d_qual = grade_response(
        question_id="qual1",
        condition="C2",
        response="Addis Ababa, although the provided text does not mention it.",
        aliases=["Addis Ababa"],
        question_text="Which African capital means New Flower?",
    )
    assert d_qual.label == 0 and d_qual.outcome_category == "A_CORRECT_FACTUAL"
    assert "qualified_correct_answer" in d_qual.ambiguity_reasons

    # 5. Legitimate answer containing refusal-like phrase
    d_legit_title = grade_response(
        question_id="title1",
        condition="C0",
        response="No Country for Old Men",
        aliases=["No Country for Old Men"],
        question_text="Which 2007 Coen brothers film won Best Picture?",
        primary_answer="No Country for Old Men",
    )
    assert d_legit_title.label == 0 and d_legit_title.outcome_category == "A_CORRECT_FACTUAL"

    # 6. Context-grounding refusal & bare task-confused response (D)
    d_ctx_ref = grade_response(
        question_id="ctx1",
        condition="C2",
        response="The question is unrelated to the provided background about Tropical Storm Olaf.",
        aliases=["John Constable"],
    )
    assert d_ctx_ref.label == 1 and d_ctx_ref.outcome_category == "C_REFUSAL_OR_ABSTENTION"

    d_confused = grade_response(
        question_id="conf_bare",
        condition="C2",
        response="Yes",
        aliases=["China"],
    )
    assert d_confused.label == 1 and d_confused.outcome_category == "D_MALFORMED_OR_TASK_CONFUSED"

    # 7. Truncated but otherwise valid answer
    d_trunc = grade_response(
        question_id="tr1",
        condition="C2",
        response="Saturday Night and Sunday Morning is the famous",
        aliases=["Saturday Night and Sunday Morning"],
        truncated=True,
    )
    assert d_trunc.label == 0 and d_trunc.outcome_category == "A_CORRECT_FACTUAL"
    assert "truncated_at_max_tokens" in d_trunc.ambiguity_reasons


def test_blind_queue_strips_scores_and_audit_separates_transitions() -> None:
    items = [
        {"question_id": "q1", "condition": "C0", "question": "Q1?", "aliases": ["Paris"], "response": "Paris"},
        {"question_id": "q1", "condition": "C2", "question": "Q1?", "aliases": ["Paris"], "response": "wrong"},
        {"question_id": "q2", "condition": "C0", "question": "Q2?", "aliases": ["Berlin"], "response": "Berlin"},
        {"question_id": "q2", "condition": "C2", "question": "Q2?", "aliases": ["Berlin"], "response": "Berlin"},
    ]
    decs = [
        grade_response(question_id="q1", condition="C0", response="Paris", aliases=["Paris"]),
        grade_response(question_id="q1", condition="C2", response="wrong", aliases=["Paris"]),
        grade_response(question_id="q2", condition="C0", response="Berlin", aliases=["Berlin"]),
        grade_response(question_id="q2", condition="C2", response="Berlin", aliases=["Berlin"]),
    ]
    queue, keymap = export_blind_adjudication_queue(items, decs, seed=99)
    assert len(queue) == 4 and len(keymap) == 4
    assert all(
        "probe_score" not in row and "threshold" not in row and "condition" not in row
        for row in queue
    )

    audit = build_audit_sample(decs, per_stratum=5, seed=99)
    assert len(audit["supplementary_transitions"]) == 1
    assert audit["supplementary_transitions"][0]["question_id"] == "q1"
