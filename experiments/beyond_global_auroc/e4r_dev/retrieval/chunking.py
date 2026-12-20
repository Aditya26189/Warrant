"""Deterministic whitespace-window passage segmentation preserving original text."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .config import RetrievalPipelineConfig, SegmentationConfig, TokenizationConfig
from .corpus import CorpusCollection, CorpusDocument
from .provenance import CorpusValidationError, sha256_text
from .tokenizer import exact_dedup_text, tokenize

_WHITESPACE_WORD_RE = re.compile(r"\S+")


def compute_passage_id(
    *,
    corpus_id: str,
    source_revision: str,
    doc_id: str,
    window_words: int,
    overlap_words: int,
    char_start: int,
    char_end: int,
    chunk_index: int,
) -> str:
    """Create a deterministic canonical passage identifier from offsets and config."""
    key = (
        f"{corpus_id}\0{source_revision}\0{doc_id}\0"
        f"{window_words}\0{overlap_words}\0{char_start}\0{char_end}"
    )
    suffix = sha256_text(key)[:12]
    return f"{doc_id}__p{chunk_index:04d}_{char_start}_{char_end}_{suffix}"


@dataclass(frozen=True)
class PassageRecord:
    """Immutable segmented passage preserving verbatim and normalized forms."""

    passage_id: str
    corpus_id: str
    source_revision: str
    doc_id: str
    doc_title: str
    chunk_index: int
    word_start: int
    word_end: int
    word_count: int
    char_start: int
    char_end: int
    text: str
    normalized_tokens: tuple[str, ...]
    exact_dedup_sha256: str
    is_short_document: bool
    is_final_fragment: bool
    passage_digest: str


def segment_document(
    doc: CorpusDocument,
    seg_config: SegmentationConfig | None = None,
    tok_config: TokenizationConfig | None = None,
) -> tuple[PassageRecord, ...]:
    """Segment one document into fixed whitespace-word overlapping passages.

    Guarantees:
    - Never crosses document boundaries.
    - Short documents (``<= window_words``) produce exactly one passage marked
      ``is_short_document=True`` and ``is_final_fragment=True``.
    - Multi-window documents advance by ``stride = window_words - overlap_words``;
      any trailing fragment shorter than ``window_words`` is emitted once with
      ``is_final_fragment=True`` and preserves the preceding overlap slice.
    - Preserves original verbatim substring ``doc.text[char_start:char_end]``
      separately from retrieval-normalized tokens.
    """
    seg = seg_config or SegmentationConfig()
    tok = tok_config or TokenizationConfig()
    word_spans = [m.span() for m in _WHITESPACE_WORD_RE.finditer(doc.text)]
    n_words = len(word_spans)
    if n_words == 0:
        raise CorpusValidationError(
            f"document {doc.doc_id!r} contains zero whitespace-delimited words"
        )

    is_short = n_words < seg.window_words
    windows: list[tuple[int, int]] = []
    start = 0
    while start < n_words:
        end = min(start + seg.window_words, n_words)
        windows.append((start, end))
        if end >= n_words:
            break
        start += seg.stride_words

    records: list[PassageRecord] = []
    for chunk_idx, (w_start, w_end) in enumerate(windows):
        char_start = word_spans[w_start][0]
        char_end = word_spans[w_end - 1][1]
        raw_slice = doc.text[char_start:char_end]
        word_count = w_end - w_start
        is_final_fragment = word_count < seg.window_words
        passage_id = compute_passage_id(
            corpus_id=doc.corpus_id,
            source_revision=doc.source_revision,
            doc_id=doc.doc_id,
            window_words=seg.window_words,
            overlap_words=seg.overlap_words,
            char_start=char_start,
            char_end=char_end,
            chunk_index=chunk_idx,
        )
        norm_tokens = tokenize(raw_slice, tok)
        exact_sha = sha256_text(exact_dedup_text(raw_slice))
        passage_digest = sha256_text(f"{passage_id}\0{doc.doc_digest}\0{raw_slice}")
        records.append(
            PassageRecord(
                passage_id=passage_id,
                corpus_id=doc.corpus_id,
                source_revision=doc.source_revision,
                doc_id=doc.doc_id,
                doc_title=doc.title,
                chunk_index=chunk_idx,
                word_start=w_start,
                word_end=w_end,
                word_count=word_count,
                char_start=char_start,
                char_end=char_end,
                text=raw_slice,
                normalized_tokens=norm_tokens,
                exact_dedup_sha256=exact_sha,
                is_short_document=is_short,
                is_final_fragment=is_final_fragment,
                passage_digest=passage_digest,
            )
        )
    return tuple(records)


def segment_corpus(
    corpus: CorpusCollection,
    config: RetrievalPipelineConfig | None = None,
) -> tuple[PassageRecord, ...]:
    """Deterministically segment all documents in canonical passage_id order."""
    cfg = config or RetrievalPipelineConfig()
    passages: list[PassageRecord] = []
    for doc in corpus.documents:
        passages.extend(segment_document(doc, cfg.segmentation, cfg.tokenization))
    passages.sort(key=lambda p: p.passage_id)
    ids = [p.passage_id for p in passages]
    if len(set(ids)) != len(ids):
        raise CorpusValidationError("passage_id collision detected during segmentation")
    return tuple(passages)
