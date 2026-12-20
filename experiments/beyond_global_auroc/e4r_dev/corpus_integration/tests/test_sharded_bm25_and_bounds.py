"""Tests for global BM25 statistics across shards, shard-local IDF reversal, and budgets."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import (
    ResourceBudget,
    ResourceBudgetExceededError,
    build_sharded_bm25_index,
    load_sharded_index,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_integration.wikitext_stream import (
    StreamedArticle,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import segment_corpus
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    CorpusDocument,
    compute_document_digest,
    ingest_corpus_records,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import (
    QuestionQuery,
    retrieve_top_k,
)


def _both(idx: int, doc_id: str, text: str) -> tuple[StreamedArticle, CorpusDocument]:
    did_sha = compute_document_digest(
        corpus_id="glob_test",
        source_revision="v1",
        doc_id=doc_id,
        title=f"Title {idx}",
        text=text,
    )
    art = StreamedArticle(
        article_index=idx,
        doc_id=doc_id,
        corpus_id="glob_test",
        source_revision="v1",
        title=f"Title {idx}",
        text=text,
        start_file=0,
        start_row=idx * 2,
        end_file=0,
        end_row=idx * 2 + 1,
        body_row_count=1,
        empty_rows_inside=0,
        nested_heading_count=0,
        malformed_heading_count=0,
        spanned_files=False,
        word_count=len(text.split()),
        doc_digest=did_sha,
    )
    doc = CorpusDocument(
        corpus_id="glob_test",
        source_revision="v1",
        doc_id=doc_id,
        title=f"Title {idx}",
        text=text,
        metadata={},
        doc_digest=did_sha,
    )
    return art, doc


def test_global_idf_beats_shard_local_idf_reversal_and_matches_phase3b(
    tmp_path: Path,
) -> None:
    """Prove shard-local IDF would invert ranking whereas sharded global BM25 agrees 100%."""
    # Shard 0 (5 docs): all 5 have "localcommon"; doc_s0_rare has ONLY "globcommon localcommon";
    # Wait: make Shard 0 have 4 docs with "alpha" and 1 doc with "beta",
    # and Shard 1 have 20 docs ALL with "beta" (and NONE with "alpha").
    # Shard 0 local view: df0("alpha") = 4 > df0("beta") = 1  -> local IDF would prefer "beta".
    # Global view (N = 25): df("alpha") = 4 << df("beta") = 21 -> global IDF MUST strictly rank "alpha" ahead!
    pairs = []
    # Shard 0 (max_passages_per_shard=5):
    pairs.append(_both(0, "d_00_alpha_hit", "alpha filla fillb"))
    pairs.append(_both(1, "d_01_alpha", "alpha fillc filld"))
    pairs.append(_both(2, "d_02_alpha", "alpha fille fillf"))
    pairs.append(_both(3, "d_03_alpha", "alpha fillg fillh"))
    pairs.append(_both(4, "d_04_beta_in_s0", "beta filli fillj"))
    # Shard 1..4 (remaining 20 docs all contain "beta" cleanly with identical length):
    for j in range(20):
        pairs.append(_both(5 + j, f"d_{5 + j:02d}_beta", f"beta fillk{j} fillm"))

    arts = [p[0] for p in pairs]
    docs = [p[1] for p in pairs]

    corpus = ingest_corpus_records(docs)
    mono = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )

    s_dir = tmp_path / "global_idf_shards"
    build_sharded_bm25_index(
        arts,
        output_dir=s_dir,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        max_passages_per_shard=5,
        budget=ResourceBudget.freeze(tmp_path),
    )

    with load_sharded_index(s_dir, verify_integrity=True) as sidx:
        res = sidx.retrieve_with_diagnostics(QuestionQuery("q_rev", "alpha beta"))
        mono_res = retrieve_top_k(mono, QuestionQuery("q_rev", "alpha beta"), top_k=50)

        # Global top hits MUST be the 4 "alpha" passages strictly above every "beta" passage!
        assert [h.doc_id for h in res.retrieval.hits[:4]] == [
            "d_00_alpha_hit",
            "d_01_alpha",
            "d_02_alpha",
            "d_03_alpha",
        ]
        # Verify exact bit-level agreement against monolithic Phase 3B BM25Index!
        assert [h.passage_id for h in res.retrieval.hits] == [
            h.passage_id for h in mono_res.hits
        ]
        for h_s, h_m in zip(res.retrieval.hits, mono_res.hits, strict=True):
            assert math.isclose(h_s.bm25_score, h_m.bm25_score, abs_tol=1e-12, rel_tol=0.0)


def test_resource_budget_guard_triggers_cleanly(tmp_path: Path) -> None:
    """Confirm strict RAM delta ceiling raises ResourceBudgetExceededError explicitly."""
    arts = [
        _both(i, f"bdoc_{i}", "word " * 10)[0]
        for i in range(6)
    ]
    tight_budget = ResourceBudget(
        initial_available_ram_bytes=100 * 1024 * 1024,
        initial_free_disk_bytes=10 * 1024**3,
        baseline_rss_bytes=0,  # forces rss - 0 > max_ram_delta immediately at first flush!
        max_ram_delta_bytes=1,
        min_free_disk_bytes=1024,
    )
    with pytest.raises(ResourceBudgetExceededError, match="exceeded ceiling"):
        build_sharded_bm25_index(
            arts,
            output_dir=tmp_path / "tight_out",
            corpus_id="glob_test",
            source_revision="v1",
            max_passages_per_shard=2,
            budget=tight_budget,
        )
