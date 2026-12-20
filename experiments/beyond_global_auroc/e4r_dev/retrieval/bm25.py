"""Deterministic positive-IDF BM25 inverted index on CPU."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

from .chunking import PassageRecord
from .config import BM25Config, RetrievalPipelineConfig
from .provenance import CorpusValidationError


@dataclass(frozen=True)
class BM25Index:
    """In-memory deterministic BM25 inverted index backed by sorted NumPy arrays."""

    corpus_id: str
    source_revision: str
    corpus_digest: str
    config: RetrievalPipelineConfig
    passages: tuple[PassageRecord, ...]
    passage_ids: tuple[str, ...]
    doc_len: np.ndarray
    avgdl: float
    vocab_terms: tuple[str, ...]
    term_to_id: dict[str, int]
    df: np.ndarray
    idf: np.ndarray
    indptr: np.ndarray
    term_passages: np.ndarray
    term_tf: np.ndarray

    @property
    def n_passages(self) -> int:
        """Total number of indexed passages ``N``."""
        return len(self.passages)

    @property
    def vocab_size(self) -> int:
        """Number of distinct indexed vocabulary terms."""
        return len(self.vocab_terms)

    @classmethod
    def build(
        cls,
        passages: Sequence[PassageRecord],
        *,
        corpus_id: str,
        source_revision: str,
        corpus_digest: str,
        config: RetrievalPipelineConfig | None = None,
    ) -> "BM25Index":
        """Construct a deterministic inverted index over segmented passages."""
        cfg = config or RetrievalPipelineConfig()
        if not passages:
            raise CorpusValidationError("cannot build BM25 index over empty passages")

        ordered = tuple(sorted(passages, key=lambda p: p.passage_id))
        passage_ids = tuple(p.passage_id for p in ordered)
        if len(set(passage_ids)) != len(passage_ids):
            raise CorpusValidationError("duplicate passage_id encountered in index")

        n_passages = len(ordered)
        doc_len = np.empty(n_passages, dtype=np.int32)
        postings_pids: dict[str, list[int]] = {}
        postings_tfs: dict[str, list[int]] = {}

        for pid, passage in enumerate(ordered):
            tokens = passage.normalized_tokens
            doc_len[pid] = len(tokens)
            if not tokens:
                continue
            counts = Counter(tokens)
            for term, tf in counts.items():
                pid_list = postings_pids.get(term)
                if pid_list is None:
                    postings_pids[term] = [pid]
                    postings_tfs[term] = [tf]
                else:
                    pid_list.append(pid)
                    postings_tfs[term].append(tf)

        avgdl = float(np.mean(doc_len, dtype=np.float64))
        vocab_terms = tuple(sorted(postings_pids.keys()))
        vocab_size = len(vocab_terms)
        term_to_id = {term: tid for tid, term in enumerate(vocab_terms)}

        df = np.empty(vocab_size, dtype=np.int32)
        idf = np.empty(vocab_size, dtype=np.float64)
        indptr = np.zeros(vocab_size + 1, dtype=np.int64)

        total_postings = 0
        for tid, term in enumerate(vocab_terms):
            d_freq = len(postings_pids[term])
            df[tid] = d_freq
            idf[tid] = math.log(
                1.0 + (n_passages - d_freq + 0.5) / (d_freq + 0.5)
            )
            total_postings += d_freq
            indptr[tid + 1] = total_postings

        term_passages = np.empty(total_postings, dtype=np.int32)
        term_tf = np.empty(total_postings, dtype=np.int32)
        for tid, term in enumerate(vocab_terms):
            start = int(indptr[tid])
            end = int(indptr[tid + 1])
            term_passages[start:end] = postings_pids[term]
            term_tf[start:end] = postings_tfs[term]

        return cls(
            corpus_id=corpus_id,
            source_revision=source_revision,
            corpus_digest=corpus_digest,
            config=cfg,
            passages=ordered,
            passage_ids=passage_ids,
            doc_len=doc_len,
            avgdl=avgdl,
            vocab_terms=vocab_terms,
            term_to_id=term_to_id,
            df=df,
            idf=idf,
            indptr=indptr,
            term_passages=term_passages,
            term_tf=term_tf,
        )

    def score_tokens(self, query_tokens: Sequence[str]) -> np.ndarray:
        """Compute BM25 float64 scores across all indexed passages.

        Repeated query tokens accumulate linearly in exact query sequence order
        under ``config.bm25.query_term_weighting == 'preserve_duplicates'``.
        Unknown terms contribute 0.0.
        """
        scores = np.zeros(self.n_passages, dtype=np.float64)
        if not query_tokens or self.avgdl == 0.0:
            return scores

        bm25_cfg: BM25Config = self.config.bm25
        k1 = float(bm25_cfg.k1)
        b = float(bm25_cfg.b)
        len_norm_all = k1 * (
            1.0 - b + b * (self.doc_len.astype(np.float64) / self.avgdl)
        )

        for term in query_tokens:
            tid = self.term_to_id.get(term)
            if tid is None:
                continue
            start = int(self.indptr[tid])
            end = int(self.indptr[tid + 1])
            pids = self.term_passages[start:end]
            tfs = self.term_tf[start:end].astype(np.float64)
            numer = tfs * (k1 + 1.0)
            denom = tfs + len_norm_all[pids]
            scores[pids] += float(self.idf[tid]) * (numer / denom)

        return scores

    def rank_tokens(
        self, query_tokens: Sequence[str], *, top_k: int
    ) -> list[tuple[int, float]]:
        """Return up to ``top_k`` ``(passage_idx, score)`` sorted by ``(-score, id)``."""
        if top_k < 1:
            raise ValueError("top_k must be >= 1")
        scores = self.score_tokens(query_tokens)
        if not np.isfinite(scores).all():
            raise FloatingPointError("non-finite BM25 scores encountered")
        if self.config.bm25.only_positive_scores:
            matching = np.flatnonzero(scores > 0.0)
        else:
            matching = np.arange(self.n_passages, dtype=np.int64)
        if matching.size == 0:
            return []
        # passage_ids are strictly ascending with index, so lexsort((matching, -scores))
        # guarantees exact tie-breaking by ascending canonical passage_id.
        order = np.lexsort((matching, -scores[matching]))
        selected = matching[order[:top_k]]
        return [(int(idx), float(scores[idx])) for idx in selected]
