"""Adversarial tests for corpus versioning, digests, order invariance, and chunking."""

from __future__ import annotations

from pathlib import Path

import pytest

from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import (
    segment_corpus,
    segment_document,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import SegmentationConfig
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    CorpusDocument,
    compute_corpus_digest,
    compute_document_digest,
    ingest_corpus_records,
    load_corpus_jsonl,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CorpusIntegrityError,
    CorpusValidationError,
    canonical_json_dumps,
)


def _make_record(doc_id: str, text: str, *, title: str = "Art") -> dict[str, object]:
    cid = "syn_corpus"
    rev = "v1"
    return {
        "corpus_id": cid,
        "source_revision": rev,
        "doc_id": doc_id,
        "title": title,
        "text": text,
        "metadata": {"source": "synthetic"},
        "doc_digest": compute_document_digest(
            corpus_id=cid, source_revision=rev, doc_id=doc_id, title=title, text=text
        ),
    }


def test_input_order_invariance() -> None:
    """Test 10: Permuting input documents produces bit-identical corpus & index state."""
    recs = [
        _make_record("doc_c", "gamma one two three"),
        _make_record("doc_a", "alpha four five six"),
        _make_record("doc_b", "beta alpha seven"),
    ]
    c_fwd = ingest_corpus_records(recs)
    c_rev = ingest_corpus_records(list(reversed(recs)))
    assert c_fwd.corpus_digest == c_rev.corpus_digest

    p_fwd = segment_corpus(c_fwd)
    p_rev = segment_corpus(c_rev)
    assert [p.passage_id for p in p_fwd] == [p.passage_id for p in p_rev]

    idx_fwd = BM25Index.build(
        p_fwd,
        corpus_id=c_fwd.corpus_id,
        source_revision=c_fwd.source_revision,
        corpus_digest=c_fwd.corpus_digest,
    )
    idx_rev = BM25Index.build(
        p_rev,
        corpus_id=c_rev.corpus_id,
        source_revision=c_rev.source_revision,
        corpus_digest=c_rev.corpus_digest,
    )
    assert idx_fwd.passage_ids == idx_rev.passage_ids
    assert idx_fwd.vocab_terms == idx_rev.vocab_terms
    assert list(idx_fwd.score_tokens(["alpha", "beta"])) == list(
        idx_rev.score_tokens(["alpha", "beta"])
    )


def test_duplicate_document_ids_rejected() -> None:
    """Test 11a: Duplicate doc_id entries inside one corpus must fail loudly."""
    rec1 = _make_record("dup_doc", "hello world")
    rec2 = _make_record("dup_doc", "different text")
    with pytest.raises(CorpusValidationError, match="duplicate doc_id"):
        ingest_corpus_records([rec1, rec2])


def test_corrupted_corpus_digests(tmp_path: Path) -> None:
    """Test 15: Corrupted doc_digest and corpus_digest raise CorpusIntegrityError."""
    bad = _make_record("d1", "valid text")
    bad["doc_digest"] = "0" * 64
    with pytest.raises(CorpusIntegrityError, match="digest mismatch"):
        ingest_corpus_records([bad])

    good = _make_record("d1", "valid text")
    corpus_file = tmp_path / "corpus.jsonl"
    manifest_file = tmp_path / "corpus_manifest.json"
    import json

    corpus_file.write_text(json.dumps(good) + "\n", encoding="utf-8")
    doc_obj = ingest_corpus_records([good]).documents[0]
    real_digest = compute_corpus_digest(
        corpus_id="syn_corpus", source_revision="v1", documents=[doc_obj]
    )
    manifest_file.write_text(
        canonical_json_dumps(
            {
                "corpus_id": "syn_corpus",
                "source_revision": "v1",
                "corpus_digest": real_digest,
            }
        ),
        encoding="utf-8",
    )
    loaded = load_corpus_jsonl(corpus_file, manifest_path=manifest_file)
    assert loaded.corpus_digest == real_digest

    manifest_file.write_text(
        canonical_json_dumps(
            {
                "corpus_id": "syn_corpus",
                "source_revision": "v1",
                "corpus_digest": "f" * 64,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorpusIntegrityError, match="corpus digest mismatch"):
        load_corpus_jsonl(corpus_file, manifest_path=manifest_file)


def test_overlapping_chunks_short_docs_and_boundaries() -> None:
    """Test 13 (chunking invariants): 150-word window, 30 overlap, short & final chunks."""
    seg = SegmentationConfig(window_words=150, overlap_words=30)
    # Short document (40 words) -> 1 short/final fragment.
    short_text = " ".join(f"w{i}" for i in range(40))
    short_doc = CorpusDocument(
        corpus_id="c",
        source_revision="v1",
        doc_id="short_doc",
        title="Short",
        text=short_text,
        metadata={},
        doc_digest=compute_document_digest(
            corpus_id="c",
            source_revision="v1",
            doc_id="short_doc",
            title="Short",
            text=short_text,
        ),
    )
    short_passages = segment_document(short_doc, seg)
    assert len(short_passages) == 1
    assert short_passages[0].is_short_document is True
    assert short_passages[0].is_final_fragment is True
    assert short_passages[0].word_count == 40

    # Exact 150 words -> 1 full passage, not flagged as short.
    exact_text = " ".join(f"e{i}" for i in range(150))
    exact_doc = CorpusDocument(
        corpus_id="c",
        source_revision="v1",
        doc_id="exact_doc",
        title="Exact",
        text=exact_text,
        metadata={},
        doc_digest=compute_document_digest(
            corpus_id="c",
            source_revision="v1",
            doc_id="exact_doc",
            title="Exact",
            text=exact_text,
        ),
    )
    exact_passages = segment_document(exact_doc, seg)
    assert len(exact_passages) == 1
    assert exact_passages[0].is_short_document is False
    assert exact_passages[0].is_final_fragment is False

    # 305 words -> starts 0..150, 120..270, 240..305 (final fragment of 65 words, overlap 30).
    long_text = " ".join(f"tok{i}" for i in range(305))
    long_doc = CorpusDocument(
        corpus_id="c",
        source_revision="v1",
        doc_id="long_doc",
        title="Long",
        text=long_text,
        metadata={},
        doc_digest=compute_document_digest(
            corpus_id="c",
            source_revision="v1",
            doc_id="long_doc",
            title="Long",
            text=long_text,
        ),
    )
    long_passages = segment_document(long_doc, seg)
    assert len(long_passages) == 3
    assert [(p.word_start, p.word_end) for p in long_passages] == [
        (0, 150),
        (120, 270),
        (240, 305),
    ]
    assert long_passages[0].word_end - long_passages[1].word_start == 30
    assert long_passages[1].word_end - long_passages[2].word_start == 30
    assert long_passages[2].is_final_fragment is True
    assert long_passages[1].is_final_fragment is False

    # No passage may cross document boundary.
    corpus = ingest_corpus_records([short_doc, long_doc])
    all_passages = segment_corpus(corpus)
    assert all(
        (p.doc_id == "short_doc" and "tok" not in p.text)
        or (p.doc_id == "long_doc" and "w0" not in p.text)
        for p in all_passages
    )
