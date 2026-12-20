"""Tests for pinned WikiText-103 checksums, cross-file article state, and edge syntax."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from experiments.beyond_global_auroc.e4r_dev.corpus_integration.wikitext_stream import (
    StreamAccounting,
    classify_wikitext_line,
    iter_streamed_articles,
    resolve_article_body_from_parquet,
    verify_pinned_wikitext_files,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CorpusIntegrityError,
    sha256_file,
)


def test_line_classification_and_malformed_headings() -> None:
    """Distinguish top headings from nested headings, empty lines, and malformed ones."""
    assert classify_wikitext_line("") == ("empty", None)
    assert classify_wikitext_line("   \n") == ("empty", None)
    assert classify_wikitext_line(" = Alan Turing = \n") == ("top_heading", "Alan Turing")
    assert classify_wikitext_line(" = = Early life = = \n") == ("nested_heading", None)
    assert classify_wikitext_line(" = = = π1 ( S1 ) = \n") == ("malformed_heading", None)
    assert classify_wikitext_line(" = = in conditions : if ( c = \n") == (
        "malformed_heading",
        None,
    )
    assert classify_wikitext_line(" Regular sentence text . \n") == ("body", None)


def test_streaming_across_files_duplicate_titles_empty_articles_and_reconciliation(
    tmp_path: Path,
) -> None:
    """Verify state carry across Parquet row groups and files with exact row accounting."""
    file0_rows = [
        "",
        "Stray preamble line ignored before first heading.\n",
        " = Empty Article To Skip = \n",
        "",
        " = Duplicate Title = \n",
        " = = First Subsection = = \n",
        "First article paragraph with words carried across end of file zero.\n",
    ]
    file1_rows = [
        "Continuation paragraph inside Duplicate Title from file one! \n",
        " = = = Malformed Math = \n",  # asymmetric/malformed treated cleanly as body
        "More body text ending first occurrence.\n",
        "",
        " = Duplicate Title = \n",
        "Second distinct article sharing same title string.\n",
    ]

    p0 = tmp_path / "train-00000-of-00002.parquet"
    p1 = tmp_path / "train-00001-of-00002.parquet"
    pq.write_table(pa.table({"text": file0_rows}), p0, row_group_size=3)
    pq.write_table(pa.table({"text": file1_rows}), p1, row_group_size=3)

    expected = [
        (p0.name, sha256_file(p0)),
        (p1.name, sha256_file(p1)),
    ]
    verified = verify_pinned_wikitext_files(tmp_path, expected_files=expected)
    assert len(verified) == 2

    acc = StreamAccounting(files_verified=verified)
    arts = list(
        iter_streamed_articles(
            [p0, p1],
            accounting=acc,
            corpus_id="wt_unit",
            source_revision="rev1",
        )
    )
    summary = acc.to_dict()
    assert summary["row_accounting_exact"] is True
    assert summary["total_rows_read"] == len(file0_rows) + len(file1_rows)
    assert summary["preamble_excluded_rows"] == 1
    assert summary["articles_excluded_empty_body"] == 1
    assert summary["articles_emitted"] == 2
    assert summary["unique_titles"] == 1
    assert summary["duplicate_title_articles"] == 1
    assert summary["articles_spanning_files"] == 1

    # Two duplicate-titled articles MUST get distinct coordinate-stable doc_ids!
    assert len(arts) == 2
    assert arts[0].doc_id != arts[1].doc_id
    assert arts[0].spanned_files is True
    assert arts[0].start_file == 0 and arts[0].end_file == 1
    assert "Continuation paragraph" in arts[0].text
    assert "= = = Malformed Math =" in arts[0].text

    # Reconstruct span directly from Parquet source coordinates and compare verbatim!
    restored = resolve_article_body_from_parquet(
        [p0, p1],
        start_file=arts[0].start_file,
        start_row=arts[0].start_row,
        end_file=arts[0].end_file,
        end_row=arts[0].end_row,
    )
    assert restored == arts[0].text

    # Corrupted SHA-256 must halt before parsing!
    with pytest.raises(CorpusIntegrityError, match="SHA-256 mismatch"):
        verify_pinned_wikitext_files(
            tmp_path,
            expected_files=[(p0.name, "0" * 64), (p1.name, sha256_file(p1))],
        )
