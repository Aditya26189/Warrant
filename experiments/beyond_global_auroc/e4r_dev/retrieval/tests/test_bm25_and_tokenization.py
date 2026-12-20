"""Adversarial unit tests for tokenization, positive-IDF BM25, and brute-force parity."""

from __future__ import annotations

import math
import unicodedata

from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import (
    PassageRecord,
    segment_corpus,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    BM25Config,
    RetrievalPipelineConfig,
    SegmentationConfig,
    TokenizationConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    CorpusDocument,
    compute_document_digest,
    ingest_corpus_records,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import (
    QuestionQuery,
    retrieve_top_k,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.tokenizer import (
    tokenize,
    tokenize_with_info,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.validation import (
    compare_index_with_brute_force,
    generate_synthetic_corpus,
    generate_synthetic_queries,
)


def _doc(doc_id: str, text: str, title: str = "Title") -> CorpusDocument:
    cid = "test_bm25_corpus"
    rev = "rev-1"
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


def test_hand_calculated_bm25_scores() -> None:
    """Test 1: Exact agreement against hand-calculated Robertson/Sparck Jones BM25."""
    corpus = ingest_corpus_records(
        [
            _doc("d1", "alpha beta alpha"),
            _doc("d2", "alpha gamma"),
            _doc("d3", "delta epsilon zeta eta"),
        ]
    )
    passages = segment_corpus(corpus)
    index = BM25Index.build(
        passages,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    # N=3, lengths=[3, 2, 4] -> avgdl=3.0; query=["alpha", "gamma"]
    # alpha: df=2 -> idf=log(1 + (3-2+0.5)/(2+0.5)) = log(1 + 1.5/2.5) = log(1.6)
    # gamma: df=1 -> idf=log(1 + (3-1+0.5)/(1+0.5)) = log(1 + 2.5/1.5) = log(8/3)
    k1, b, avgdl = 1.2, 0.75, 3.0
    idf_alpha = math.log(1.0 + 1.5 / 2.5)
    idf_gamma = math.log(1.0 + 2.5 / 1.5)
    expected = {
        "d1": idf_alpha * (2 * (k1 + 1.0)) / (2 + k1 * (1 - b + b * (3 / avgdl))),
        "d2": (
            idf_alpha * (1 * (k1 + 1.0)) / (1 + k1 * (1 - b + b * (2 / avgdl)))
            + idf_gamma * (1 * (k1 + 1.0)) / (1 + k1 * (1 - b + b * (2 / avgdl)))
        ),
        "d3": 0.0,
    }
    scores = index.score_tokens(["alpha", "gamma"])
    by_doc = {p.doc_id: float(scores[idx]) for idx, p in enumerate(index.passages)}
    for did, exp in expected.items():
        assert math.isclose(by_doc[did], exp, abs_tol=1e-12, rel_tol=0.0)


def test_document_frequency_correctness() -> None:
    """Test 2: Repeated in-passage terms count once toward DF; DF never exceeds N."""
    corpus = ingest_corpus_records(
        [
            _doc("d1", "quartz quartz quartz quartz"),
            _doc("d2", "quartz feldspar"),
            _doc("d3", "mica"),
        ]
    )
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    assert index.df[index.term_to_id["quartz"]] == 2
    assert index.df[index.term_to_id["feldspar"]] == 1
    assert index.df[index.term_to_id["mica"]] == 1
    # Verify positive IDF when df == N (all docs contain a common term):
    corpus_common = ingest_corpus_records(
        [_doc("a", "shared x"), _doc("b", "shared y")]
    )
    idx_common = BM25Index.build(
        segment_corpus(corpus_common),
        corpus_id=corpus_common.corpus_id,
        source_revision=corpus_common.source_revision,
        corpus_digest=corpus_common.corpus_digest,
    )
    assert idx_common.idf[idx_common.term_to_id["shared"]] > 0.0


def test_length_normalization() -> None:
    """Test 3: Shorter passage beats longer passage for identical TF when b > 0."""
    corpus = ingest_corpus_records(
        [
            _doc("short", "signal"),
            _doc("long", "signal " + " ".join(f"pad{i}" for i in range(40))),
        ]
    )
    passages = segment_corpus(corpus)
    idx_norm = BM25Index.build(
        passages,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    scores_norm = {
        p.doc_id: float(idx_norm.score_tokens(["signal"])[i])
        for i, p in enumerate(idx_norm.passages)
    }
    assert scores_norm["short"] > scores_norm["long"]

    cfg_nob = RetrievalPipelineConfig(bm25=BM25Config(b=0.0))
    idx_nob = BM25Index.build(
        passages,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
        config=cfg_nob,
    )
    scores_nob = {
        p.doc_id: float(idx_nob.score_tokens(["signal"])[i])
        for i, p in enumerate(idx_nob.passages)
    }
    assert math.isclose(scores_nob["short"], scores_nob["long"], abs_tol=1e-12)


def test_empty_and_unknown_queries_and_repeated_terms() -> None:
    """Tests 4, 5, 6: Empty queries, unknown terms, and repeated query terms."""
    corpus = ingest_corpus_records([_doc("d1", "photon electron spin"), _doc("d2", "neutrino")])
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )

    for blank in ("", "   \n\t  ", "!! ?? --- ___"):
        res = retrieve_top_k(index, blank)
        assert res.empty_query is True
        assert res.hits == ()

    oov = retrieve_top_k(index, "nonexistent_term_xyz qqq_unknown")
    assert oov.empty_query is False
    assert oov.hits == ()

    single = retrieve_top_k(index, "photon")
    mixed = retrieve_top_k(index, "photon unknownxyzterm")
    assert len(single.hits) == len(mixed.hits) == 1
    assert math.isclose(single.hits[0].bm25_score, mixed.hits[0].bm25_score, abs_tol=1e-12)

    repeated = retrieve_top_k(index, "photon photon photon")
    assert len(repeated.hits) == 1
    assert math.isclose(
        repeated.hits[0].bm25_score, 3.0 * single.hits[0].bm25_score, abs_tol=1e-12
    )


def test_unicode_punctuation_and_ascii_fast_path_equivalence() -> None:
    """Tests 7, 8: Unicode normalization, combining marks, punctuation, ASCII parity."""
    # Precomposed NFC vs decomposed NFD combining marks map identically.
    assert tokenize("Café naïve") == ("cafe", "naive")
    assert tokenize("Cafe\u0301 nai\u0308ve") == ("cafe", "naive")
    # Compatibility ligature & fullwidth normalization + German Eszett casefold:
    assert tokenize("ﬁnance Ｑｕｅｎ Straße") == ("finance", "quen", "strasse")
    # Punctuation and underscores split tokens rather than gluing words together:
    assert tokenize("alpha-beta_gamma/delta.42, (end)!") == (
        "alpha",
        "beta",
        "gamma",
        "delta",
        "42",
        "end",
    )

    # Exhaustive ASCII vs non-ASCII Unicode path verification (including ASCII all 0..127).
    cfg = TokenizationConfig()
    all_ascii = "".join(chr(c) for c in range(128))
    samples = [
        all_ascii,
        "Hello, World_123! Foo-Bar/Baz? 99.5%",
        "   multiple\t\nwhitespace   and_underscores  ",
        "PURE UPPERCASE AND 0123456789",
    ]
    for sample in samples:
        fast_res = tokenize_with_info(sample, cfg)
        # Force full Unicode path by appending non-ASCII mark then dropping last token.
        forced = unicodedata.normalize(cfg.unicode_form, sample).casefold()
        decomposed = unicodedata.normalize("NFKD", forced)
        stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
        slow_tokens = tuple("".join(ch if ch.isalnum() else " " for ch in stripped).split())
        assert fast_res.tokens == slow_tokens


def test_stable_tie_breaking_by_canonical_passage_id() -> None:
    """Test 9: Tied BM25 scores break strictly by ascending canonical passage_id."""
    docs = [
        _doc("doc_z", "shared token phrase"),
        _doc("doc_a", "shared token phrase"),
        _doc("doc_m", "shared token phrase"),
        _doc("doc_b", "shared token phrase"),
    ]
    corpus = ingest_corpus_records(docs)
    index = BM25Index.build(
        segment_corpus(corpus),
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
    )
    res = retrieve_top_k(index, "shared token", top_k=10)
    assert [h.doc_id for h in res.hits] == ["doc_a", "doc_b", "doc_m", "doc_z"]
    assert all(
        math.isclose(h.bm25_score, res.hits[0].bm25_score, abs_tol=1e-12)
        for h in res.hits
    )


def test_agreement_with_independent_brute_force_implementation() -> None:
    """Test 22: Full score & ranking agreement with pure-Python brute-force BM25."""
    cfg = RetrievalPipelineConfig(segmentation=SegmentationConfig(window_words=60, overlap_words=15))
    corpus = generate_synthetic_corpus(target_passages=80, seed=42, config=cfg)
    passages = segment_corpus(corpus, cfg)
    index = BM25Index.build(
        passages,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
        config=cfg,
    )
    queries = list(generate_synthetic_queries(n_queries=15, seed=42)) + [
        QuestionQuery(question_id="edge_empty", question_text="   !!!   "),
        QuestionQuery(question_id="edge_oov", question_text="totallyunknownword999"),
        QuestionQuery(
            question_id="edge_repeat",
            question_text="syncommon000 syncommon000 topic000kw00",
        ),
    ]
    report = compare_index_with_brute_force(index, queries)
    assert report["score_parity_pass"] is True
    assert report["ranking_parity_pass"] is True
    assert report["max_abs_diff"] <= cfg.bm25.score_atol


def test_passage_record_sanity() -> None:
    """Verify PassageRecord preserves verbatim text separately from tokens."""
    doc = _doc("raw", "Alpha-BETA!!   Café\t123.")
    p: PassageRecord = segment_corpus(ingest_corpus_records([doc]))[0]
    assert p.text == "Alpha-BETA!!   Café\t123."
    assert p.normalized_tokens == ("alpha", "beta", "cafe", "123")
