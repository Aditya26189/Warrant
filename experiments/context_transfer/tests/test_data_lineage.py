"""Tests for historical TriviaQA exclusion, deduplication, near-dup/entity clustering, and splits."""

from __future__ import annotations

from experiments.context_transfer.src.data_lineage import (
    CleanItem,
    HistoricalExclusionIndex,
    PartitionSpec,
    assign_cluster_safe_splits,
    build_clean_triviaqa_pool,
    compute_item_clusters,
    r1_normalise_question,
    r2_normalise_question,
    select_cluster_representative_indices,
)


def _mock_item(qid: str, q: str, ans: str) -> CleanItem:
    return CleanItem(
        question_id=qid,
        question=q,
        r1_norm=r1_normalise_question(q),
        r2_norm=r2_normalise_question(q),
        aliases=(ans,),
        normalized_aliases=(ans.lower(),),
        primary_answer=ans,
        primary_answer_norm=ans.lower(),
        source_split="validation",
        question_source="mock",
    )


def test_historical_exclusion_catches_qid_and_both_normalizers() -> None:
    ex = HistoricalExclusionIndex(
        round1_count=1,
        round2_count=1,
        overlap_r1_r2=0,
        excluded_qids=frozenset({"q_hist"}),
        excluded_r1_norms=frozenset({r1_normalise_question("Who painted the Mona Lisa?")}),
        excluded_r2_norms=frozenset({r2_normalise_question("What's U.S. capital city?")}),
        canary_subset_verified=True,
        t960_same_qids_verified=True,
    )
    assert ex.contains("q_hist", "Unseen question?")
    assert ex.contains("q_new", "who painted the mona lisa")
    # R2 normalizer turns punctuation into spaces: "what s u s capital city"
    assert ex.contains("q_new2", "What's U.S. capital city?")
    assert not ex.contains("q_new3", "Who invented the telephone?")


def test_clean_pool_drops_missing_aliases_overlaps_and_duplicates() -> None:
    ex = HistoricalExclusionIndex(
        round1_count=1,
        round2_count=0,
        overlap_r1_r2=0,
        excluded_qids=frozenset({"q_bad"}),
        excluded_r1_norms=frozenset(),
        excluded_r2_norms=frozenset(),
        canary_subset_verified=True,
        t960_same_qids_verified=True,
    )
    rows = (
        ["q_bad", "q_unk", "q_ok1", "q_dup", "q_ok2"],
        [
            "Old historical question?",
            "No answer question?",
            "Capital of France?",
            "Capital of France?!",  # duplicate normalized question
            "Author of 1984?",
        ],
        [
            {"aliases": ["A"], "value": "A"},
            {"aliases": [], "value": "<unk>"},
            {"aliases": ["Paris"], "value": "Paris"},
            {"aliases": ["Paris"], "value": "Paris"},
            {"aliases": ["George Orwell"], "value": "George Orwell"},
        ],
        ["w", "w", "w", "w", "w"],
    )
    pool, stats = build_clean_triviaqa_pool(ex, dataset_rows=rows)
    assert [it.question_id for it in pool] == ["q_ok1", "q_ok2"]
    assert stats["dropped_historical_overlap"] == 1
    assert stats["dropped_missing_aliases"] == 1
    assert stats["dropped_internal_duplicate"] == 1


def test_clusters_keep_shared_entity_and_neardup_in_same_split() -> None:
    items = [
        _mock_item("q1", "Which French city holds the Eiffel Tower?", "Paris"),
        _mock_item("q2", "Name the European capital known for the Louvre?", "Paris"),  # shared entity
        _mock_item("q3", "In which year did Apollo 11 land humans on the Moon?", "1969"),
        _mock_item("q4", "Which year did Apollo 11 land humans on the Moon first?", "Year 1969"),  # near-dup
        _mock_item("q5", "Chemical symbol for gold element?", "Au"),
        _mock_item("q6", "Largest planet in the Solar System?", "Jupiter"),
        _mock_item("q7", "Painter of Starry Night artwork?", "Van Gogh"),
        _mock_item("q8", "Playwright who wrote Hamlet?", "Shakespeare"),
    ]
    cids, diag = compute_item_clusters(items, near_dup_jaccard_threshold=0.70)
    assert cids[0] == cids[1]  # shared answer Paris -> same cluster
    assert cids[2] == cids[3]  # near-dup question -> same cluster
    assert diag["n_multi_item_clusters"] >= 2

    specs = [PartitionSpec("train", 4), PartitionSpec("test", 4)]
    splits, meta = assign_cluster_safe_splits(items, cids, specs, seed=42)
    train_cids = {r["cluster_id"] for r in splits["train"]}
    test_cids = {r["cluster_id"] for r in splits["test"]}
    assert train_cids.isdisjoint(test_cids)
    assert meta["split_sizes"] == {"train": 4, "test": 4}

    rep = select_cluster_representative_indices(
        [it.question_id for it in items], cids
    )
    assert len(rep) == len(set(cids))
    assert len({cids[i] for i in rep}) == len(rep)
