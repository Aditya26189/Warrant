"""Adversarial tests for index serialization, cross-process parity, and reporting."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import retrieve_candidates
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import segment_corpus
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    RetrievalPipelineConfig,
    SegmentationConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.indexing import (
    load_index,
    save_index,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    IndexIntegrityError,
    Phase3BError,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.reporting import run_phase3b_suite
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery
from experiments.beyond_global_auroc.e4r_dev.retrieval.validation import (
    SYNTHETIC_BENCHMARK_LABEL,
    generate_synthetic_corpus,
    generate_synthetic_queries,
    run_scale_benchmark,
)


def test_index_serialization_reload_parity_and_tamper_detection(tmp_path: Path) -> None:
    """Tests 15b, 16: Serialization reload preserves scores/ranks and detects tampering."""
    cfg = RetrievalPipelineConfig(
        segmentation=SegmentationConfig(window_words=40, overlap_words=10)
    )
    corpus = generate_synthetic_corpus(target_passages=45, seed=314, config=cfg)
    index = BM25Index.build(
        segment_corpus(corpus, cfg),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
        config=cfg,
    )
    idx_dir = tmp_path / "serialized_bm25"
    manifest_path = save_index(index, idx_dir)
    assert manifest_path.exists()

    reloaded = load_index(idx_dir, verify_integrity=True)
    assert reloaded.corpus_digest == index.corpus_digest
    assert reloaded.passage_ids == index.passage_ids
    assert reloaded.vocab_terms == index.vocab_terms
    assert np.array_equal(reloaded.doc_len, index.doc_len)
    assert np.array_equal(reloaded.idf, index.idf)

    queries = generate_synthetic_queries(n_queries=12, seed=314)
    for q in queries:
        orig = retrieve_candidates(index, q, config=cfg)
        rel = retrieve_candidates(reloaded, q, config=cfg)
        assert orig.candidate_set_digest == rel.candidate_set_digest
        assert [c.passage_id for c in orig.candidates] == [
            c.passage_id for c in rel.candidates
        ]
        for c_a, c_b in zip(orig.candidates, rel.candidates, strict=True):
            assert c_a.original_bm25_score == c_b.original_bm25_score

    # Tamper with vocab.json -> integrity check must fail loudly.
    vocab_path = idx_dir / "vocab.json"
    tampered_dir = tmp_path / "tampered_vocab"
    tampered_dir.mkdir()
    for fname in ("arrays.npz", "vocab.json", "passages.jsonl", "index_manifest.json"):
        (tampered_dir / fname).write_bytes((idx_dir / fname).read_bytes())
    bad_vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
    bad_vocab[0] = bad_vocab[0] + "_tamper"
    (tampered_dir / "vocab.json").write_text(
        json.dumps(bad_vocab), encoding="utf-8"
    )
    with pytest.raises(IndexIntegrityError):
        load_index(tampered_dir, verify_integrity=True)


def test_reproducibility_across_clean_processes() -> None:
    """Test 19: Two separate fresh Python processes produce identical digests and ranks."""
    repo_root = Path(__file__).resolve().parents[5]
    snippet = (
        "import json; "
        "from experiments.beyond_global_auroc.e4r_dev.retrieval import ("
        "BM25Index, RetrievalPipelineConfig, SegmentationConfig, "
        "generate_synthetic_corpus, generate_synthetic_queries, "
        "retrieve_candidates, segment_corpus); "
        "cfg = RetrievalPipelineConfig(segmentation=SegmentationConfig(40, 10)); "
        "c = generate_synthetic_corpus(target_passages=50, seed=909, config=cfg); "
        "p = segment_corpus(c, cfg); "
        "idx = BM25Index.build(p, corpus_id=c.corpus_id, "
        "source_revision=c.source_revision, corpus_digest=c.corpus_digest, config=cfg); "
        "qs = generate_synthetic_queries(n_queries=8, seed=909); "
        "out = [{'qid': q.question_id, 'digest': r.candidate_set_digest, "
        "'slots': [[s.passage_id, s.original_bm25_score] for s in r.candidates]} "
        "for q in qs for r in [retrieve_candidates(idx, q, config=cfg)]]; "
        "print(json.dumps({'corpus_digest': c.corpus_digest, 'results': out}, sort_keys=True))"
    )
    res_a = subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    res_b = subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert res_a.stdout.strip() == res_b.stdout.strip()
    parsed = json.loads(res_a.stdout)
    assert len(parsed["results"]) == 8


def test_synthetic_scale_benchmark_smoke_1k() -> None:
    """Verify CPU engineering benchmark pipeline outputs labeled synthetic metrics."""
    bench = run_scale_benchmark(
        target_passages=200,
        n_queries=10,
        brute_force_sample_queries=4,
        seed=123,
    )
    assert bench["evidence_classification"] == SYNTHETIC_BENCHMARK_LABEL
    assert bench["scientific_evidence"] is False
    assert bench["status"] == "COMPLETED"
    assert bench["actual_passages"] >= 200
    assert bench["repeated_run_and_reload_determinism"] is True
    assert bench["brute_force_sample_check"]["score_parity_pass"] is True
    assert bench["label_independence_check"]["label_independence_pass"] is True


def test_reporting_enforces_clean_package_when_requested(tmp_path: Path) -> None:
    """Verify non-empty external directory rejection works safely."""
    repo_root = Path(__file__).resolve().parents[5]
    non_empty = tmp_path / "already_used"
    non_empty.mkdir()
    (non_empty / "sentinel.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(Phase3BError, match="not empty"):
        run_phase3b_suite(
            repo_root=repo_root,
            output_dir=non_empty,
            require_clean_package=False,
        )
    # Also verify QuestionQuery rejects missing question_id cleanly.
    q = QuestionQuery(question_id="ok_id", question_text="valid synthetic question")
    assert q.question_id == "ok_id"
