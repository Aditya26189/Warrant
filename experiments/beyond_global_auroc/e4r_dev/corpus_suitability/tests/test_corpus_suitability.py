from __future__ import annotations

import json
from pathlib import Path
import sys

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import (
    build_sharded_bm25_index,
    load_sharded_index,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_integration.wikitext_stream import (
    PINNED_CONFIG,
    PINNED_REVISION,
    StreamedArticle,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_suitability import (
    SuitabilityQuestion,
    compute_proxy_opportunity_metrics,
    evaluate_corpus_suitability,
    evaluate_title_pool_coverage,
    is_strict_token_alias_match,
    load_corpus_normalized_titles,
    load_disjoint_triviaqa_train_sample,
    passage_matches_entity_title,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    compute_document_digest,
)


def _make_article(idx: int, doc_id: str, title: str, text: str) -> StreamedArticle:
    digest = compute_document_digest(
        corpus_id=PINNED_CONFIG,
        source_revision=PINNED_REVISION,
        doc_id=doc_id,
        title=title,
        text=text,
    )
    return StreamedArticle(
        article_index=idx,
        doc_id=doc_id,
        corpus_id=PINNED_CONFIG,
        source_revision=PINNED_REVISION,
        title=title,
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
        doc_digest=digest,
    )


def test_strict_token_alias_match_avoids_substring_false_positives() -> None:
    from controlplane.extract.triviaqa import is_correct as cp_is_correct

    assert is_strict_token_alias_match("Many palindromes exist.", ("Rome",)) == (
        False,
        None,
    )
    assert cp_is_correct("Many palindromes exist.", ("Rome",))[0] is True
    assert is_strict_token_alias_match("Visit ancient Rome today.", ("Rome",)) == (
        True,
        "rome",
    )
    assert is_strict_token_alias_match("Focus on this clause.", ("US",)) == (
        False,
        None,
    )
    assert cp_is_correct("Focus on this clause.", ("US",))[0] is False
    assert is_strict_token_alias_match("The United States won.", ("United States",))[0]


def test_load_disjoint_triviaqa_train_excludes_validation_and_dups(
    tmp_path: Path,
) -> None:
    val_table = pa.table(
        {
            "question_id": ["q_val_1"],
            "question": ["What is the capital of France?"],
        }
    )
    val_pq = tmp_path / "validation.parquet"
    pq.write_table(val_table, val_pq)

    train_table = pa.table(
        {
            "question_id": [
                "q_val_1",
                "q_t_dup_norm",
                "q_t_keep_1",
                "q_t_dup_int",
                "q_t_keep_2",
            ],
            "question": [
                "Unseen ID overlap",
                "What is the capital of France?",
                "Who discovered penicillin?",
                "Who discovered penicillin?",
                "Which planet has prominent rings?",
            ],
            "answer": [
                {
                    "aliases": ["Paris"],
                    "normalized_aliases": ["paris"],
                    "matched_wiki_entity_name": "Paris",
                    "value": "Paris",
                },
                {
                    "aliases": ["Paris"],
                    "normalized_aliases": ["paris"],
                    "matched_wiki_entity_name": "Paris",
                    "value": "Paris",
                },
                {
                    "aliases": ["Alexander Fleming", "Fleming"],
                    "normalized_aliases": ["alexander fleming", "fleming"],
                    "matched_wiki_entity_name": "Alexander Fleming",
                    "value": "Alexander Fleming",
                },
                {
                    "aliases": ["Alexander Fleming"],
                    "normalized_aliases": ["alexander fleming"],
                    "matched_wiki_entity_name": "Alexander Fleming",
                    "value": "Alexander Fleming",
                },
                {
                    "aliases": ["Saturn"],
                    "normalized_aliases": ["saturn"],
                    "matched_wiki_entity_name": "Saturn",
                    "value": "Saturn",
                },
            ],
            "entity_pages": [
                {"title": ["Paris"]},
                {"title": ["France"]},
                {"title": ["Penicillin"]},
                {"title": ["Penicillin"]},
                {"title": ["Saturn"]},
            ],
        }
    )
    train_pq = tmp_path / "train.parquet"
    pq.write_table(train_table, train_pq)

    clean, sample, stats = load_disjoint_triviaqa_train_sample(
        train_pq, val_pq, sample_size=2, seed=42
    )
    assert stats["raw_train_rows"] == 5
    assert stats["dropped_validation_overlap"] == 2
    assert stats["dropped_internal_duplicate"] == 1
    assert stats["clean_disjoint_train"] == 2
    assert [q.question_id for q in clean] == ["q_t_keep_1", "q_t_keep_2"]
    assert len(sample) == 2

    with pytest.raises(ValueError, match="exceeds clean"):
        load_disjoint_triviaqa_train_sample(train_pq, val_pq, sample_size=3, seed=42)


def test_end_to_end_synthetic_suitability_and_proxy_rescue_headroom(
    tmp_path: Path,
) -> None:
    articles = [
        _make_article(
            0,
            "doc_decoy",
            "Penicillin Discovery Overview",
            (
                "Who discovered penicillin penicillin penicillin in modern medicine "
                "laboratories without naming anyone here."
            ),
        ),
        _make_article(
            1,
            "doc_answer",
            "Alexander Fleming",
            (
                "Scottish physician Alexander Fleming discovered penicillin in 1928 "
                "while studying bacteria cultures."
            ),
        ),
        _make_article(
            2,
            "doc_other_1",
            "Antibiotic History",
            "Penicillin changed infectious disease medicine worldwide.",
        ),
        _make_article(
            3,
            "doc_other_2",
            "Microbiology Notes",
            "Early penicillin molds grew slowly on petri plates.",
        ),
    ]
    idx_dir = tmp_path / "idx"
    build_sharded_bm25_index(
        articles,
        output_dir=idx_dir,
        max_passages_per_shard=2,
    )

    titles = load_corpus_normalized_titles(idx_dir / "passages.sqlite")
    qs = [
        SuitabilityQuestion(
            question_id="q_rescue",
            question="Who discovered penicillin?",
            aliases=("Alexander Fleming",),
            entity_titles=("Alexander Fleming", "Penicillin"),
            matched_wiki_entity="Alexander Fleming",
        ),
        SuitabilityQuestion(
            question_id="q_miss",
            question="Who wrote Hamlet?",
            aliases=("William Shakespeare",),
            entity_titles=("Hamlet",),
            matched_wiki_entity="William Shakespeare",
        ),
    ]
    title_cov = evaluate_title_pool_coverage(qs, titles)
    assert title_cov["matched_wiki_entity_title_hit"] == 1

    with load_sharded_index(idx_dir, verify_integrity=True) as idx:
        report, per_query = evaluate_corpus_suitability(
            idx, qs, pool_title_coverage=title_cov
        )
    assert per_query[0]["strict_hit_rank1"] == 0
    assert per_query[0]["strict_hit_top4"] == 1
    assert per_query[0]["non_q_hit_top4"] == 1
    assert per_query[0]["distinct_articles_in_top4"] == 4
    assert per_query[0]["has_repeated_articles"] == 0
    assert per_query[1]["strict_hit_top4"] == 0
    sa = report["retrieval_suitability"]["strict_token_alias"]
    assert sa["rank1_miss_top4_rescue"] == 1
    assert sa["hit_at_top4"] == 1
    assert passage_matches_entity_title(
        "Alexander Fleming", ("Penicillin",), "Alexander Fleming"
    )

    # Question-echo alias tautology (like "Oedema" in TriviaQA synonyms) must be excluded.
    from experiments.beyond_global_auroc.e4r_dev.corpus_suitability.suitability import (
        _match_pre_normalized,
        _prepare_normalized_aliases,
    )

    nstrs, ntoks, nqtoks = _prepare_normalized_aliases(
        ("Oedema", "Dropsy"),
        question_text="Oedema is the technical term for which condition?",
    )
    txt = "oedema study by physician"
    s_ok, nq_ok, l_ok = _match_pre_normalized(
        txt, tuple(txt.split()), frozenset(txt.split()), nstrs, ntoks, nqtoks
    )
    assert s_ok is True
    assert l_ok is True
    assert nq_ok is False


def test_proxy_opportunity_verdict_boundaries() -> None:
    high_rows = [
        {
            "missing_slots": 0,
            "strict_hits_in_top4": 2,
            "distinct_articles_in_top4": 4,
            "has_repeated_articles": 0,
            "overlapping_chunks_retained": 0,
            "exact_dups_removed": 0,
            "near_dups_removed": 0,
            "available_candidates": 4,
            "strict_hit_rank1": False,
            "strict_hit_top4": True,
            "strict_hit_top50": True,
            "lenient_hit_rank1": False,
            "lenient_hits_in_top4": 2,
            "lenient_hit_top4": True,
            "lenient_hit_top50": True,
            "title_hit_rank1": False,
            "title_hit_top4": True,
            "title_hit_top50": True,
            "retrieval_only_ms": 1.0,
            "end_to_end_ms": 2.0,
        }
        for _ in range(10)
    ]
    res_high = compute_proxy_opportunity_metrics(high_rows)
    assert res_high["verdict"] == "SUFFICIENT_OPPORTUNITY"
    assert json.loads(json.dumps(res_high))["verdict"] == "SUFFICIENT_OPPORTUNITY"
