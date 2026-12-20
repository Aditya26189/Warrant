"""Phase 3B contract parity, adversarial tie-breaking, edge cases, and swap guards."""

from __future__ import annotations

import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys

import pytest

from experiments.beyond_global_auroc.e4r_dev.corpus_integration.contract_audit import (
    verify_phase3b_contract,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import (
    ResourceBudget,
    build_sharded_bm25_index,
    load_sharded_index,
)
from experiments.beyond_global_auroc.e4r_dev.corpus_integration.wikitext_stream import (
    StreamedArticle,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    compute_document_digest,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CandidateBindingError,
    IndexIntegrityError,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery


def _art(idx: int, doc_id: str, text: str, title: str = "T") -> StreamedArticle:
    return StreamedArticle(
        article_index=idx,
        doc_id=doc_id,
        corpus_id="syn_tie_corpus",
        source_revision="v1",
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
        doc_digest=compute_document_digest(
            corpus_id="syn_tie_corpus",
            source_revision="v1",
            doc_id=doc_id,
            title=title,
            text=text,
        ),
    )


def test_phase3b_config_digest_and_clean_contract() -> None:
    """Verify frozen Phase 3B config digest without executing nested pytest recursion."""
    repo_root = Path(__file__).resolve().parents[5]
    info = verify_phase3b_contract(repo_root=repo_root, run_phase3b_tests=False)
    assert info["config_sha256_matches"] is True
    assert info["phase3b_package_clean"] is True


def test_mandatory_ties_shuffled_reversed_permuted_and_cross_process(
    tmp_path: Path,
) -> None:
    """Verify equal-score ties at ranks 1, 4, and 50 remain identical across layout chaos."""
    # Construct 60 distinct-topic articles with identical BM25 scores for "tieanchor":
    # - 15 top group ("tieanchor tieanchor x_{i}") -> higher tied score across rank 1..15 (covers ties at rank 1 and rank 4)
    # - 45 lower group ("tieanchor y_{i} pad1 pad2") -> equal tied score spanning ranks 16..60 (covers tie right at rank 50/51!)
    articles = []
    for i in range(15):
        did = f"doc_hi_{100 - i:03d}"
        articles.append(_art(i, did, f"tieanchor tieanchor distincth{i}"))
    for i in range(45):
        did = f"doc_lo_{200 - i:03d}"
        articles.append(_art(15 + i, did, f"tieanchor distinctl{i} padword1 padword2"))

    # Index A: forward order, shard size 12 -> 5 shards
    dir_a = tmp_path / "idx_a"
    build_sharded_bm25_index(
        articles,
        output_dir=dir_a,
        corpus_id="syn_tie_corpus",
        source_revision="v1",
        max_passages_per_shard=12,
        budget=ResourceBudget.freeze(tmp_path),
    )

    # Index B: shuffled ingestion + reversed shard IDs + permuted local rows + different shard size!
    rng = random.Random(2026)
    shuffled = list(articles)
    rng.shuffle(shuffled)
    dir_b = tmp_path / "idx_b"
    build_sharded_bm25_index(
        shuffled,
        output_dir=dir_b,
        corpus_id="syn_tie_corpus",
        source_revision="v1",
        max_passages_per_shard=9,
        budget=ResourceBudget.freeze(tmp_path),
        row_permutation_seed=777,
        reverse_shard_ids=True,
    )

    q = QuestionQuery("q_tie", "tieanchor")
    with load_sharded_index(dir_a, verify_integrity=True) as ia:
        res_a = ia.retrieve_with_diagnostics(q)
    with load_sharded_index(dir_b, verify_integrity=True) as ib:
        res_b = ib.retrieve_with_diagnostics(q)

    assert res_a.tie_at_rank_1 is True
    assert res_a.tie_at_rank_4 is True
    assert res_a.tie_at_rank_50 is True

    top50_a = [h.passage_id for h in res_a.retrieval.hits]
    top50_b = [h.passage_id for h in res_b.retrieval.hits]
    assert len(top50_a) == 50
    assert top50_a == top50_b
    assert [c.passage_id for c in res_a.candidate_set.candidates] == [
        c.passage_id for c in res_b.candidate_set.candidates
    ]
    # Assert strict canonical ascending passage_id inside each equal-score band!
    assert top50_a[:15] == sorted(top50_a[:15])
    assert top50_a[15:50] == sorted(top50_a[15:50])

    # Verify fresh subprocess parity on Index B!
    repo_root = Path(__file__).resolve().parents[5]
    snippet = (
        "import json, sys; "
        "from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import load_sharded_index; "
        "from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery; "
        "idx = load_sharded_index(sys.argv[1], verify_integrity=True); "
        "res = idx.retrieve_with_diagnostics(QuestionQuery('q_tie', 'tieanchor')); "
        "print(json.dumps({'top50': [h.passage_id for h in res.retrieval.hits], "
        "'cand': [c.passage_id for c in res.candidate_set.candidates]})); idx.close()"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", snippet, str(dir_b)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    sub_out = json.loads(proc.stdout)
    assert sub_out["top50"] == top50_a
    assert sub_out["cand"] == [c.passage_id for c in res_a.candidate_set.candidates]


def test_edge_fixtures_1_to_3_all_dups_and_rank50_survivor(tmp_path: Path) -> None:
    """Verify 1-3 matches, all-duplicate collapse, and distinct survivor at global rank 50."""
    # Construct 49 near-identical/duplicate passages scoring higher ("beacon beacon beacon ...")
    # plus 1 distinct passage ("beacon uniquefifth...") scoring strictly lower at rank 50,
    # plus 1 passage ("beacon zzzother51...") at rank 51 -> verifying rank 50 survives into slot 2!
    arts = []
    # Ranks 1..49: "beacon" repeated 4 times + shared 18 identical tokens -> Jaccard = 19/21 >= 0.90!
    common_tail = " ".join(f"c{k}" for k in range(18))
    for i in range(49):
        arts.append(
            _art(
                i,
                f"dup_{i:03d}",
                f"beacon beacon beacon beacon {common_tail} m{i}",
            )
        )
    # Rank 50: "beacon" repeated twice + shorter filler -> lower score than 4x, higher than 1x!
    arts.append(
        _art(
            49,
            "survivor_rank50",
            "beacon beacon " + " ".join(f"r50w{k}" for k in range(18)),
        )
    )
    # Rank 51: single "beacon" + long padding -> must stay outside rank 50 and never be backfilled!
    arts.append(
        _art(
            50,
            "outside_rank51",
            "beacon " + " ".join(f"pad{k}" for k in range(40)),
        )
    )
    # 1..3 match isolated query tokens
    arts.append(_art(51, "single_a", "rareone unique payload"))
    arts.append(_art(52, "pair_a", "raretwo foo"))
    arts.append(_art(53, "pair_b", "raretwo bar"))
    arts.append(_art(54, "alldup_1", "alldup same identical words only"))
    arts.append(_art(55, "alldup_2", "alldup same identical words only"))
    arts.append(_art(56, "alldup_3", "alldup same identical words only"))

    idx_dir = tmp_path / "edge_idx"
    build_sharded_bm25_index(
        arts,
        output_dir=idx_dir,
        corpus_id="syn_tie_corpus",
        source_revision="v1",
        max_passages_per_shard=15,
        budget=ResourceBudget.freeze(tmp_path),
    )

    with load_sharded_index(idx_dir, verify_integrity=True) as sidx:
        # Global rank 50 survivor after 48 near-dups in ranks 2..49!
        r50 = sidx.retrieve_with_diagnostics(QuestionQuery("q_r50", "beacon"))
        assert len(r50.retrieval.hits) == 50
        assert r50.retrieval.hits[49].doc_id == "survivor_rank50"
        assert [c.doc_id for c in r50.candidate_set.candidates] == [
            "dup_000",
            "survivor_rank50",
        ]
        assert r50.candidate_set.available_candidates == 2
        assert r50.candidate_set.missing_slots == 2
        assert "outside_rank51" not in [
            c.doc_id for c in r50.candidate_set.candidates
        ]

        # 1-match query
        r1 = sidx.retrieve_candidates("rareone")
        assert r1.available_candidates == 1
        assert r1.missing_slots == 3

        # 2-match query
        r2 = sidx.retrieve_candidates("raretwo")
        assert r2.available_candidates == 2
        assert r2.missing_slots == 2

        # All duplicates collapse honestly to 1 slot without padding
        r_dup = sidx.retrieve_candidates("alldup")
        assert r_dup.available_candidates == 1
        assert r_dup.exact_duplicates_removed == 2
        assert r_dup.missing_slots == 3


def test_sqlite_tamper_and_score_to_id_swap_rejected(tmp_path: Path) -> None:
    """Detect score/ID swaps via SQLite integrity checks and runtime binding guards."""
    from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
        CandidateScoreRecord,
        verify_candidate_score_binding,
    )

    arts = [_art(0, "d_first", "swapcheck alpha"), _art(1, "d_second", "swapcheck beta")]
    clean_dir = tmp_path / "clean_idx"
    build_sharded_bm25_index(
        arts,
        output_dir=clean_dir,
        corpus_id="syn_tie_corpus",
        source_revision="v1",
        max_passages_per_shard=1,
        budget=ResourceBudget.freeze(tmp_path),
    )

    # 1. On clean index, verify explicit swapped CandidateScoreRecord is rejected.
    with load_sharded_index(clean_dir, verify_integrity=True) as clean_idx:
        res = clean_idx.retrieve_candidates("swapcheck")
        assert len(res.candidates) == 2
        recs = [
            CandidateScoreRecord(
                question_id=res.question_id,
                passage_id=res.candidates[1 - i].passage_id,
                passage_digest=c.passage_digest,
                candidate_rank=c.candidate_rank,
                original_bm25_rank=c.original_bm25_rank,
                model_id="SYN",
                max_new_tokens_cap=8,
                prompt_hash="h",
            )
            for i, c in enumerate(res.candidates)
        ]
        with pytest.raises(CandidateBindingError, match="score-to-passage swap"):
            verify_candidate_score_binding(res, recs)

    # 2. Tampering SQLite passage_id fails BOTH load-time integrity AND runtime binding checks.
    conn = sqlite3.connect(clean_dir / "passages.sqlite")
    conn.execute("UPDATE passages SET passage_id = 'tampered_id' WHERE shard_id = 0")
    conn.commit()
    conn.close()
    with pytest.raises(IndexIntegrityError, match="SHA-256 mismatch"):
        load_sharded_index(clean_dir, verify_integrity=True)

    with load_sharded_index(clean_dir, verify_integrity=False) as unverified:
        with pytest.raises(CandidateBindingError, match="tamper detected"):
            unverified.retrieve_candidates("swapcheck")
