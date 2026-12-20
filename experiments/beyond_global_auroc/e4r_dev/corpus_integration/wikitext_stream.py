"""Pinned WikiText-103 Parquet verification and streaming article boundary parser."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, Iterator, Sequence

import pyarrow.parquet as pq

from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    compute_document_digest,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CorpusIntegrityError,
    CorpusValidationError,
    assert_authorized_path,
    sha256_file,
    sha256_text,
)

PINNED_DATASET_ID = "Salesforce/wikitext"
PINNED_CONFIG = "wikitext-103-raw-v1"
PINNED_REVISION = "b08601e04326c79dfdd32d625aee71d232d685c3"
PINNED_BASE_URL = (
    "https://huggingface.co/datasets/Salesforce/wikitext/resolve/"
    f"{PINNED_REVISION}/wikitext-103-raw-v1"
)
PINNED_FILES: tuple[tuple[str, str], ...] = (
    (
        "train-00000-of-00002.parquet",
        "74da360f23826045b3e6ac6375411fdb15f003030aa74f2596ed08b857cb9212",
    ),
    (
        "train-00001-of-00002.parquet",
        "ba090ac30dbf5461e8dcbdd1a1b8e6f3cf9c2c756d64f0c1220450acd514f720",
    ),
)
PINNED_LICENSE = "CC BY-SA 3.0 and GFDL"

_TOP_HEADING_RE = re.compile(r"^\s*=\s+(.+?)\s+=\s*$")
_NESTED_HEADING_RE = re.compile(r"^\s*(?:=\s+){2,}.*?(?:\s+=){2,}\s*$")
_EQ_EDGE_RE = re.compile(r"^\s*=.*=\s*$")
_WORD_RE = re.compile(r"\S+")


def classify_wikitext_line(raw: str) -> tuple[str, str | None]:
    """Classify one WikiText raw line into empty, top_heading, nested_heading, or body.

    Top-level headings match `` = Title = `` where nested ``= = ... = =`` and
    asymmetric malformed lines (e.g., `` = = = x = ``) are preserved as article
    content rather than fabricating spurious article splits.
    """
    if not raw or not raw.strip():
        return "empty", None
    if _NESTED_HEADING_RE.match(raw):
        return "nested_heading", None
    top_match = _TOP_HEADING_RE.match(raw)
    if top_match is not None:
        inner = top_match.group(1).strip()
        if not inner or inner.startswith("=") or inner.endswith("="):
            return "malformed_heading", None
        return "top_heading", inner
    if _EQ_EDGE_RE.match(raw):
        return "malformed_heading", None
    return "body", None


def compute_wikitext_doc_id(
    *, start_file: int, start_row: int, title: str
) -> str:
    """Create a deterministic, shard-count-invariant doc_id from source coordinates."""
    suffix = sha256_text(f"{start_file}:{start_row}:{title}")[:8]
    return f"wt103_f{start_file}r{start_row:07d}_{suffix}"


def assemble_article_body_text(body_rows: Sequence[str]) -> str:
    """Join raw non-heading lines deterministically preserving line coordinates."""
    return "\n".join(line.rstrip("\r\n") for line in body_rows)


@dataclass(frozen=True)
class StreamedArticle:
    """One complete WikiText article assembled across row groups and files."""

    article_index: int
    doc_id: str
    corpus_id: str
    source_revision: str
    title: str
    text: str
    start_file: int
    start_row: int
    end_file: int
    end_row: int
    body_row_count: int
    empty_rows_inside: int
    nested_heading_count: int
    malformed_heading_count: int
    spanned_files: bool
    word_count: int
    doc_digest: str


@dataclass
class StreamAccounting:
    """Exact row reconciliation and exclusion counters for streamed WikiText ingestion."""

    files_verified: list[dict[str, Any]]
    total_rows_read: int = 0
    empty_rows_total: int = 0
    empty_rows_outside_articles: int = 0
    empty_rows_inside_articles: int = 0
    top_heading_rows: int = 0
    nested_heading_rows: int = 0
    malformed_heading_rows_as_body: int = 0
    body_text_rows: int = 0
    preamble_excluded_rows: int = 0
    articles_flushed_total: int = 0
    articles_emitted: int = 0
    articles_excluded_empty_body: int = 0
    unique_titles: int = 0
    duplicate_title_articles: int = 0
    articles_spanning_files: int = 0
    total_body_words: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize reconciliation counters and accounting invariant check."""
        accounted_rows = (
            self.empty_rows_total
            + self.top_heading_rows
            + self.nested_heading_rows
            + self.malformed_heading_rows_as_body
            + self.body_text_rows
            + self.preamble_excluded_rows
        )
        return {
            "files_verified": self.files_verified,
            "total_rows_read": self.total_rows_read,
            "accounted_rows": accounted_rows,
            "row_accounting_exact": (accounted_rows == self.total_rows_read),
            "empty_rows_total": self.empty_rows_total,
            "empty_rows_outside_articles": self.empty_rows_outside_articles,
            "empty_rows_inside_articles": self.empty_rows_inside_articles,
            "top_heading_rows": self.top_heading_rows,
            "nested_heading_rows": self.nested_heading_rows,
            "malformed_heading_rows_as_body": self.malformed_heading_rows_as_body,
            "body_text_rows": self.body_text_rows,
            "preamble_excluded_rows": self.preamble_excluded_rows,
            "articles_flushed_total": self.articles_flushed_total,
            "articles_emitted": self.articles_emitted,
            "articles_excluded_empty_body": self.articles_excluded_empty_body,
            "unique_titles": self.unique_titles,
            "duplicate_title_articles": self.duplicate_title_articles,
            "articles_spanning_files": self.articles_spanning_files,
            "total_body_words": self.total_body_words,
        }


def verify_pinned_wikitext_files(
    corpus_dir: Path | str,
    *,
    expected_files: Sequence[tuple[str, str]] = PINNED_FILES,
) -> list[dict[str, Any]]:
    """Verify approved local WikiText Parquet files against pinned SHA-256 digests."""
    base = assert_authorized_path(corpus_dir, context="WikiText corpus directory")
    verified: list[dict[str, Any]] = []
    for file_idx, (filename, expected_sha) in enumerate(expected_files):
        fpath = assert_authorized_path(base / filename, context=f"corpus[{filename}]")
        if not fpath.is_file():
            raise CorpusValidationError(
                f"missing required WikiText Parquet file: {fpath}"
            )
        actual_sha = sha256_file(fpath)
        if actual_sha != expected_sha:
            raise CorpusIntegrityError(
                f"SHA-256 mismatch for {filename}: expected {expected_sha}, "
                f"got {actual_sha}"
            )
        pf = pq.ParquetFile(fpath)
        col_names = list(pf.schema_arrow.names)
        if "text" not in col_names:
            raise CorpusValidationError(
                f"Parquet file {filename} missing required 'text' column: {col_names}"
            )
        verified.append(
            {
                "file_index": file_idx,
                "filename": filename,
                "path": str(fpath),
                "bytes": fpath.stat().st_size,
                "sha256": actual_sha,
                "expected_sha256": expected_sha,
                "sha256_verified": True,
                "num_rows": pf.metadata.num_rows,
                "num_row_groups": pf.metadata.num_row_groups,
                "url": f"{PINNED_BASE_URL}/{filename}",
            }
        )
    return verified


def stream_rows_from_sources(
    sources: Sequence[tuple[int, Sequence[str]] | Path],
) -> Iterator[tuple[int, int, str]]:
    """Yield ``(file_index, file_row_index, text)`` from Parquet paths or row streams."""
    for file_idx, src in enumerate(sources):
        if isinstance(src, Path):
            pf = pq.ParquetFile(src)
            row_offset = 0
            for rg_idx in range(pf.num_row_groups):
                col = pf.read_row_group(rg_idx, columns=["text"]).column("text")
                rows = col.to_pylist()
                for local_idx, val in enumerate(rows):
                    yield file_idx, row_offset + local_idx, "" if val is None else str(val)
                row_offset += len(rows)
        else:
            f_idx, rows = src
            for row_idx, val in enumerate(rows):
                yield f_idx, row_idx, val


def iter_streamed_articles(
    sources: Sequence[tuple[int, Sequence[str]] | Path],
    *,
    accounting: StreamAccounting,
    corpus_id: str = PINNED_CONFIG,
    source_revision: str = PINNED_REVISION,
    max_articles: int | None = None,
) -> Iterator[StreamedArticle]:
    """Stream complete articles across ordered files and row groups without boundary splits."""
    cur_title: str | None = None
    cur_start_file = 0
    cur_start_row = 0
    cur_end_file = 0
    cur_end_row = 0
    cur_lines: list[str] = []
    cur_empty = 0
    cur_nested = 0
    cur_malformed = 0

    seen_titles: set[str] = set()
    emitted_idx = 0

    def _flush() -> StreamedArticle | None:
        nonlocal emitted_idx
        if cur_title is None:
            return None
        accounting.articles_flushed_total += 1
        accounting.empty_rows_inside_articles += cur_empty
        text = assemble_article_body_text(cur_lines)
        words = len(_WORD_RE.findall(text))
        if words == 0:
            accounting.articles_excluded_empty_body += 1
            return None
        if cur_title in seen_titles:
            accounting.duplicate_title_articles += 1
        else:
            seen_titles.add(cur_title)
        accounting.unique_titles = len(seen_titles)
        spanned = cur_end_file > cur_start_file
        if spanned:
            accounting.articles_spanning_files += 1
        doc_id = compute_wikitext_doc_id(
            start_file=cur_start_file, start_row=cur_start_row, title=cur_title
        )
        digest = compute_document_digest(
            corpus_id=corpus_id,
            source_revision=source_revision,
            doc_id=doc_id,
            title=cur_title,
            text=text,
        )
        article = StreamedArticle(
            article_index=emitted_idx,
            doc_id=doc_id,
            corpus_id=corpus_id,
            source_revision=source_revision,
            title=cur_title,
            text=text,
            start_file=cur_start_file,
            start_row=cur_start_row,
            end_file=cur_end_file,
            end_row=cur_end_row,
            body_row_count=len(cur_lines),
            empty_rows_inside=cur_empty,
            nested_heading_count=cur_nested,
            malformed_heading_count=cur_malformed,
            spanned_files=spanned,
            word_count=words,
            doc_digest=digest,
        )
        emitted_idx += 1
        accounting.articles_emitted += 1
        accounting.total_body_words += words
        return article

    for file_idx, row_idx, raw in stream_rows_from_sources(sources):
        accounting.total_rows_read += 1
        kind, heading_title = classify_wikitext_line(raw)
        if kind == "top_heading" and heading_title is not None:
            accounting.top_heading_rows += 1
            finished = _flush()
            if finished is not None:
                yield finished
                if max_articles is not None and emitted_idx >= max_articles:
                    return
            cur_title = heading_title
            cur_start_file = file_idx
            cur_start_row = row_idx
            cur_end_file = file_idx
            cur_end_row = row_idx
            cur_lines = []
            cur_empty = 0
            cur_nested = 0
            cur_malformed = 0
        elif kind == "empty":
            accounting.empty_rows_total += 1
            if cur_title is None:
                accounting.empty_rows_outside_articles += 1
            else:
                cur_empty += 1
                cur_lines.append(raw)
                cur_end_file = file_idx
                cur_end_row = row_idx
        elif cur_title is None:
            accounting.preamble_excluded_rows += 1
        else:
            if kind == "nested_heading":
                accounting.nested_heading_rows += 1
                cur_nested += 1
            elif kind == "malformed_heading":
                accounting.malformed_heading_rows_as_body += 1
                cur_malformed += 1
            else:
                accounting.body_text_rows += 1
            cur_lines.append(raw)
            cur_end_file = file_idx
            cur_end_row = row_idx

    last_article = _flush()
    if last_article is not None:
        if max_articles is None or last_article.article_index < max_articles:
            yield last_article


def resolve_article_body_from_parquet(
    parquet_paths: Sequence[Path],
    *,
    start_file: int,
    start_row: int,
    end_file: int,
    end_row: int,
) -> str:
    """Re-read raw Parquet coordinates independently to verify source-span fidelity."""
    if start_file < 0 or end_file >= len(parquet_paths) or start_file > end_file:
        raise CorpusValidationError(
            f"invalid source file span ({start_file}, {end_file})"
        )
    collected: list[str] = []
    for f_idx in range(start_file, end_file + 1):
        pf = pq.ParquetFile(parquet_paths[f_idx])
        first_body_row = (start_row + 1) if f_idx == start_file else 0
        last_body_row = (
            end_row if f_idx == end_file else (pf.metadata.num_rows - 1)
        )
        if last_body_row < first_body_row:
            continue
        rg_base = 0
        for rg in range(pf.num_row_groups):
            rg_len = pf.metadata.row_group(rg).num_rows
            rg_end = rg_base + rg_len - 1
            if rg_end >= first_body_row and rg_base <= last_body_row:
                rows = pf.read_row_group(rg, columns=["text"]).column("text").to_pylist()
                lo = max(0, first_body_row - rg_base)
                hi = min(rg_len - 1, last_body_row - rg_base)
                for pos in range(lo, hi + 1):
                    val = rows[pos]
                    collected.append("" if val is None else str(val))
            rg_base += rg_len
            if rg_base > last_body_row:
                break
    return assemble_article_body_text(collected)
