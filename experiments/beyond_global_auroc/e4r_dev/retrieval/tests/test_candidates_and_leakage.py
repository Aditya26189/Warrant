"""Adversarial tests for dedup, overlap accounting, leakage guards, and binding."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    CandidateScoreRecord,
    FUTURE_SELECTOR_POLICIES,
    evaluate_selector_endpoints,
    retrieve_candidates,
    verify_candidate_score_binding,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import segment_corpus
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    CandidateConfig,
    RetrievalPipelineConfig,
    SegmentationConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    CorpusDocument,
    compute_document_digest,
    ingest_corpus_records,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CandidateBindingError,
    Phase3BError,
    UnauthorizedInputError,
    assert_authorized_path,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.reporting import (
    validate_output_destination,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import (
    QuestionQuery,
    retrieve_top_k,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.validation import (
    generate_synthetic_corpus,
    generate_synthetic_queries,
    verify_label_independence,
)


def _doc(doc_id: str, text: str, title: str = "Art") -> CorpusDocument:
    cid = "cand_test_corpus"
    rev = "v1"
    return CorpusDocument(
        corpus_id=cid,
        source_revision=rev,
        doc_id=doc_id,
        title=title,
        text=text,
        metadata={"synthetic": True},
        doc_digest=compute_document_digest(
            corpus_id=cid, source_revision=rev, doc_id=doc_id, title=title, text=text
        ),
    )


def test_duplicate_passages_near_duplicates_and_rank_one_preservation() -> None:
    """Tests 11b, 12, 21: Exact & near duplicates filtered; rank-1 baseline preserved."""
    # d_01: rank 1 ("target" appears 3 times -> highest BM25 score)
    base_words = ["target", "target", "target", "t1", "t2", "t3", "t4", "t5", "t6", "t7"]
    # d_02: exact normalized match (whitespace + case variation) -> must be dropped
    exact_dup_text = "TARGET target Target   T1 t2\tt3 t4 t5 t6 t7"
    # d_03: Jaccard = 9/ union 10 (wait: 9 shared out of 10 total => 0.90 >= 0.80) -> dropped
    near_dup_words = [
        "target",
        "target",
        "t1",
        "t2",
        "t3",
        "t4",
        "t5",
        "t6",
        "t7",
        "different99",
    ]
    # d_04: distinct topic sharing only "target" (Jaccard = 1/17 < 0.80) -> retained
    distinct_words = ["target", "u1", "u2", "u3", "u4", "u5", "u6", "u7", "u8", "u9"]

    corpus = ingest_corpus_records(
        [
            _doc("d_01", " ".join(base_words)),
            _doc("d_02", exact_dup_text),
            _doc("d_03", " ".join(near_dup_words)),
            _doc("d_04", " ".join(distinct_words)),
        ]
    )
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    cset = retrieve_candidates(index, QuestionQuery("q1", "target"))

    # Rank-1 baseline stays anchored to original BM25 rank 1 (d_01), even when duplicates are below it.
    assert cset.rank_one_baseline_passage_id is not None
    assert cset.rank_one_baseline_passage_id.startswith("d_01__")
    assert cset.candidates[0].passage_id == cset.rank_one_baseline_passage_id
    assert cset.candidates[0].original_bm25_rank == 1

    # d_02 dropped as exact dup, d_03 dropped as near dup, d_04 retained as rank 2 slot.
    assert [c.doc_id for c in cset.candidates] == ["d_01", "d_04"]
    assert cset.exact_duplicates_removed == 1
    assert cset.near_duplicates_removed == 1
    assert cset.available_candidates == 2
    assert cset.missing_slots == 2
    assert cset.insufficient_candidates is True


def test_overlapping_chunks_and_repeated_article_recording() -> None:
    """Test 13 (candidate policy): Records repeated articles and overlaps without forcing diversity."""
    cfg = RetrievalPipelineConfig(
        segmentation=SegmentationConfig(window_words=20, overlap_words=5),
        candidates=CandidateConfig(
            retrieval_depth=50,
            final_distinct_passages=4,
            near_duplicate_jaccard_threshold=0.80,
            impose_article_diversity=False,
        ),
    )
    # Build one 35-word article containing two distinct halves sharing only the 5-word overlap + "beacon".
    # Chunk 0: words 0..20, Chunk 1: words 15..35 (Jaccard is 6/34 ~ 0.176 < 0.80).
    part_a = [f"a{i}" for i in range(13)] + ["beacon", "beacon"]
    overlap = [f"ov{i}" for i in range(4)] + ["beacon"]
    part_b = [f"b{i}" for i in range(13)] + ["beacon", "beacon"]
    doc_multi = _doc("shared_article", " ".join(part_a + overlap + part_b))

    corpus = ingest_corpus_records([doc_multi])
    passages = segment_corpus(corpus, cfg)
    assert len(passages) == 2
    index = BM25Index.build(
        passages,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
        config=cfg,
    )
    cset = retrieve_candidates(index, "beacon", config=cfg)

    assert cset.available_candidates == 2
    assert cset.repeated_source_articles == {"shared_article": 2}
    assert len(cset.overlapping_chunks_retained) == 1
    assert cset.overlapping_chunks_retained[0].doc_id == "shared_article"
    assert cset.overlapping_chunks_retained[0].word_overlap == 5


def test_missing_passage_slots_reported_without_backfill() -> None:
    """Test 14: Insufficient qualifying passages report missing slots honestly."""
    corpus = ingest_corpus_records(
        [_doc("only1", "rareterm one"), _doc("unrelated", "nothing matches here")]
    )
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    cset = retrieve_candidates(index, "rareterm")
    assert cset.requested_candidates == 4
    assert cset.available_candidates == 1
    assert cset.missing_slots == 3
    assert cset.insufficient_candidates is True
    assert len(cset.candidates) == 1


def test_score_to_passage_identity_swaps_and_endpoint_schema() -> None:
    """Test 17: Detect swapped passage-to-score bindings & validate Delta / H_B math."""
    cfg = RetrievalPipelineConfig(segmentation=SegmentationConfig(window_words=20, overlap_words=5))
    docs = [
        _doc(f"d{i}", f"probeanchor {'probeanchor ' * (4 - i)} unique_{i}_alpha_{i}")
        for i in range(4)
    ]
    corpus = ingest_corpus_records(docs)
    index = BM25Index.build(
        segment_corpus(corpus, cfg),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
        config=cfg,
    )
    cset = retrieve_candidates(index, QuestionQuery("q_ep", "probeanchor"), config=cfg)
    assert cset.available_candidates == 4
    assert cset.supported_future_selectors == FUTURE_SELECTOR_POLICIES

    # Tied minimum probe logits on rank 2 and rank 3 -> uniform tie average of y = [0.0, 1.0] = 0.5.
    # Baseline rank 1 has y = 1.0, min_j y_j = 0.0 -> Delta = 1.0 - 0.5 = 0.5, H_B = 1.0 - 0.0 = 1.0.
    records = [
        CandidateScoreRecord(
            question_id="q_ep",
            passage_id=slot.passage_id,
            passage_digest=slot.passage_digest,
            candidate_rank=slot.candidate_rank,
            original_bm25_rank=slot.original_bm25_rank,
            model_id="SYNTHETIC_NO_MODEL",
            max_new_tokens_cap=8,
            prompt_hash="hash_ep",
            probe_logit=(-2.0 if slot.candidate_rank in {2, 3} else 1.5),
            y_failure=(0.0 if slot.candidate_rank == 2 else 1.0),
        )
        for slot in cset.candidates
    ]
    summary = evaluate_selector_endpoints([cset], {"q_ep": records})
    assert math.isclose(summary["delta_B_minus_F"], 0.5, abs_tol=1e-12)
    assert math.isclose(summary["opportunity_ceiling_H_B"], 1.0, abs_tol=1e-12)
    assert summary["delta_le_H_B"] is True

    # Swap passage_id between rank 1 and rank 2 -> must raise CandidateBindingError.
    swapped = list(records)
    swapped[0] = CandidateScoreRecord(
        question_id=records[0].question_id,
        passage_id=records[1].passage_id,
        passage_digest=records[0].passage_digest,
        candidate_rank=records[0].candidate_rank,
        original_bm25_rank=records[0].original_bm25_rank,
        model_id="SYNTHETIC_NO_MODEL",
        max_new_tokens_cap=8,
        prompt_hash="hash_ep",
        probe_logit=records[0].probe_logit,
        y_failure=records[0].y_failure,
    )
    with pytest.raises(CandidateBindingError, match="score-to-passage swap"):
        verify_candidate_score_binding(cset, swapped)


def test_retrieval_independence_from_hidden_fixture_labels() -> None:
    """Test 18: Retrieval is bit-identical when hidden labels/answers/probe scores flip."""
    corpus = generate_synthetic_corpus(target_passages=40, seed=77)
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    queries = generate_synthetic_queries(n_queries=16, seed=77)
    report = verify_label_independence(index, queries, seed=77)
    assert report["label_independence_pass"] is True
    assert report["digest_mismatches"] == 0
    assert report["ranking_mismatches"] == 0
    assert report["max_score_diff"] == 0.0


def test_prevention_of_unauthorized_inputs_and_paths(tmp_path: Path) -> None:
    """Test 20: Block gold answers, aliases, probe scores, B4, protected, and historical paths."""
    corpus = ingest_corpus_records([_doc("d1", "harmless benchmark passage")])
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )

    forbidden_queries: list[Any] = [
        {"question_id": "q1", "question_text": "foo", "answer": "bar"},
        {"question_id": "q1", "question_text": "foo", "answer_aliases": ["bar"]},
        {"question_id": "q1", "question_text": "foo", "label": 1},
        {"question_id": "q1", "question_text": "foo", "probe_score": -0.4},
        {"question_id": "q1", "question_text": "foo", "y0": 0, "y1": 1},
        {"question_id": "q1", "question_text": "foo", "b4": True},
        {"question_id": "q1", "question_text": "foo", "extra_field": "unexpected"},
    ]
    for bad_q in forbidden_queries:
        with pytest.raises(UnauthorizedInputError):
            retrieve_top_k(index, bad_q)
        with pytest.raises(UnauthorizedInputError):
            retrieve_candidates(index, bad_q)

    # Nested forbidden keys inside corpus document metadata must be rejected at ingestion.
    bad_meta_record = {
        "corpus_id": "c",
        "source_revision": "v1",
        "doc_id": "d_bad",
        "title": "Bad",
        "text": "some passage text",
        "metadata": {"nested": {"gold_answers": ["secret"]}},
    }
    with pytest.raises(UnauthorizedInputError):
        ingest_corpus_records([bad_meta_record])

    # Forbidden paths blocked before disk access.
    forbidden_paths = [
        tmp_path / "eval_test.json",
        tmp_path / "eval_calibration.json",
        tmp_path / "generations.jsonl",
        tmp_path / "b4_secret.json",
        tmp_path / "protected" / "records.json",
        Path("experiments/context_transfer/eval.json"),
    ]
    for bad_path in forbidden_paths:
        with pytest.raises(UnauthorizedInputError):
            assert_authorized_path(bad_path)

    # Reporting must reject writing deliverables inside the repository tree.
    repo_root = Path(__file__).resolve().parents[5]
    with pytest.raises(Phase3BError, match="outside repository worktree"):
        validate_output_destination(repo_root, repo_root / "experiments" / "bad_out")
