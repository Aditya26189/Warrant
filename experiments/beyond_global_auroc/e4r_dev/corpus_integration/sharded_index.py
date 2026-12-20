"""Bounded-memory sharded BM25 index with exact global statistics and canonical ties."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import gc
import hashlib
import json
import math
from pathlib import Path
import random
import re
import shutil
import sqlite3
import time
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import psutil

from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    CandidateSet,
    build_candidate_set,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import compute_passage_id
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    RetrievalPipelineConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CandidateBindingError,
    CorpusValidationError,
    IndexIntegrityError,
    Phase3BError,
    assert_authorized_path,
    canonical_json_dumps,
    sha256_file,
    sha256_text,
    validate_query_input,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import (
    QuestionQuery,
    RetrievalHit,
    RetrievalResult,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.tokenizer import (
    exact_dedup_text,
    tokenize,
    tokenize_with_info,
)
from .wikitext_stream import PINNED_CONFIG, PINNED_REVISION, StreamedArticle

SHARDED_INDEX_SCHEMA = "e4r-phase3c-sharded-bm25-v1"
_WORD_RE = re.compile(r"\S+")


class ResourceBudgetExceededError(Phase3BError):
    """Raised when working RAM delta or remaining free disk crosses safety bounds."""


@dataclass(frozen=True)
class ResourceBudget:
    """Operational RAM and disk safety limits frozen prior to corpus build."""

    initial_available_ram_bytes: int
    initial_free_disk_bytes: int
    baseline_rss_bytes: int
    max_ram_delta_bytes: int
    min_free_disk_bytes: int
    ram_fraction_cap: float = 0.60
    disk_preserve_fraction: float = 0.20

    @classmethod
    def freeze(
        cls,
        target_dir: Path,
        *,
        ram_fraction_cap: float = 0.60,
        disk_preserve_fraction: float = 0.20,
        max_ram_delta_bytes_override: int | None = None,
    ) -> "ResourceBudget":
        """Snapshot system RAM/disk and lock conservative working ceilings."""
        vm = psutil.virtual_memory()
        probe_path = target_dir if target_dir.exists() else target_dir.parent
        while not probe_path.exists():
            probe_path = probe_path.parent
        du = shutil.disk_usage(probe_path)
        rss = psutil.Process().memory_info().rss
        computed_cap = int(vm.available * ram_fraction_cap)
        if max_ram_delta_bytes_override is not None:
            computed_cap = min(computed_cap, max_ram_delta_bytes_override)
        min_free = int(du.free * disk_preserve_fraction)
        return cls(
            initial_available_ram_bytes=int(vm.available),
            initial_free_disk_bytes=int(du.free),
            baseline_rss_bytes=int(rss),
            max_ram_delta_bytes=max(computed_cap, 32 * 1024 * 1024),
            min_free_disk_bytes=min_free,
            ram_fraction_cap=ram_fraction_cap,
            disk_preserve_fraction=disk_preserve_fraction,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize budget thresholds in bytes and MiB."""
        mib = 1024 * 1024
        return {
            "initial_available_ram_bytes": self.initial_available_ram_bytes,
            "initial_available_ram_mb": self.initial_available_ram_bytes / mib,
            "initial_free_disk_bytes": self.initial_free_disk_bytes,
            "initial_free_disk_gb": self.initial_free_disk_bytes / (1024**3),
            "baseline_rss_bytes": self.baseline_rss_bytes,
            "baseline_rss_mb": self.baseline_rss_bytes / mib,
            "max_ram_delta_bytes": self.max_ram_delta_bytes,
            "max_ram_delta_mb": self.max_ram_delta_bytes / mib,
            "min_free_disk_bytes": self.min_free_disk_bytes,
            "min_free_disk_gb": self.min_free_disk_bytes / (1024**3),
            "ram_fraction_cap": self.ram_fraction_cap,
            "disk_preserve_fraction": self.disk_preserve_fraction,
        }


def _check_budget(
    budget: ResourceBudget, watch_dir: Path, state: dict[str, int]
) -> None:
    rss = psutil.Process().memory_info().rss
    delta = rss - budget.baseline_rss_bytes
    state["peak_rss_bytes"] = max(state["peak_rss_bytes"], rss)
    state["peak_rss_delta_bytes"] = max(state["peak_rss_delta_bytes"], delta)
    du_free = shutil.disk_usage(watch_dir).free
    state["min_observed_free_disk_bytes"] = min(
        state["min_observed_free_disk_bytes"], du_free
    )
    if delta > budget.max_ram_delta_bytes:
        raise ResourceBudgetExceededError(
            f"working RSS delta {delta / (1024**2):.1f} MiB exceeded ceiling "
            f"{budget.max_ram_delta_bytes / (1024**2):.1f} MiB"
        )
    if du_free < budget.min_free_disk_bytes:
        raise ResourceBudgetExceededError(
            f"free disk {du_free / (1024**3):.2f} GiB fell below floor "
            f"{budget.min_free_disk_bytes / (1024**3):.2f} GiB"
        )


def _bm25_idf_udf(df_val: int, n_global: int) -> float:
    return math.log(1.0 + (n_global - df_val + 0.5) / (df_val + 0.5))


def _dir_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _segment_spans(
    text: str, *, window_words: int, overlap_words: int
) -> list[tuple[int, int, int, int]]:
    word_spans = [m.span() for m in _WORD_RE.finditer(text)]
    n_words = len(word_spans)
    if n_words == 0:
        return []
    stride = window_words - overlap_words
    windows: list[tuple[int, int, int, int]] = []
    start = 0
    while start < n_words:
        end = min(start + window_words, n_words)
        char_start = word_spans[start][0]
        char_end = word_spans[end - 1][1]
        windows.append((start, end, char_start, char_end))
        if end >= n_words:
            break
        start += stride
    return windows


def _flush_shard(
    *,
    shard_id: int,
    shard_dir: Path,
    passage_rows: list[tuple[Any, ...]],
    doc_lens: array,
    term_list: list[str],
    flat_tids: array,
    flat_rows: array,
    flat_tfs: array,
    passages_conn: sqlite3.Connection,
    stage_conn: sqlite3.Connection,
    row_permutation_seed: int | None,
) -> dict[str, Any]:
    n_local = len(doc_lens)
    shard_dir.mkdir(parents=True, exist_ok=True)

    # Optionally remap local_row arbitrarily to torture-test tie-breaking parity.
    if row_permutation_seed is not None:
        perm = list(range(n_local))
        random.Random(row_permutation_seed + shard_id).shuffle(perm)
        inv_perm = np.asarray(perm, dtype=np.uint32)
        remapped_doc_lens = np.empty(n_local, dtype=np.int32)
        new_passage_rows: list[tuple[Any, ...]] = []
        for old_r, row_tuple in enumerate(passage_rows):
            new_r = perm[old_r]
            remapped_doc_lens[new_r] = doc_lens[old_r]
            new_passage_rows.append((shard_id, new_r, *row_tuple[2:]))
        doc_lens_np = remapped_doc_lens
        rows_np = inv_perm[np.frombuffer(flat_rows, dtype=np.uint32)]
        db_rows = new_passage_rows
    else:
        doc_lens_np = np.frombuffer(doc_lens, dtype=np.uint32).astype(np.int32)
        rows_np = np.frombuffer(flat_rows, dtype=np.uint32)
        db_rows = passage_rows

    tids_np = np.frombuffer(flat_tids, dtype=np.uint32)
    tfs_np = np.frombuffer(flat_tfs, dtype=np.uint32)

    n_terms = len(term_list)
    if tids_np.size > 0:
        order = np.lexsort((rows_np, tids_np))
        sorted_tids = tids_np[order]
        sorted_rows = rows_np[order]
        sorted_tfs = tfs_np[order]
        counts = np.bincount(sorted_tids, minlength=n_terms).astype(np.int64)
        indptr = np.zeros(n_terms + 1, dtype=np.int64)
        np.cumsum(counts, out=indptr[1:])
    else:
        sorted_rows = np.empty(0, dtype=np.uint32)
        sorted_tfs = np.empty(0, dtype=np.uint32)
        counts = np.zeros(n_terms, dtype=np.int64)
        indptr = np.zeros(n_terms + 1, dtype=np.int64)

    np.save(shard_dir / "doc_len.npy", doc_lens_np, allow_pickle=False)
    np.save(shard_dir / "indptr.npy", indptr, allow_pickle=False)
    np.save(shard_dir / "term_rows.npy", sorted_rows, allow_pickle=False)
    np.save(shard_dir / "term_tf.npy", sorted_tfs, allow_pickle=False)

    passages_conn.executemany(
        "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", db_rows
    )
    passages_conn.commit()

    term_rows_stage = [
        (term, shard_id, tid, int(counts[tid]))
        for tid, term in enumerate(term_list)
    ]
    stage_conn.executemany(
        "INSERT INTO raw_shard_terms VALUES (?,?,?,?)", term_rows_stage
    )
    stage_conn.commit()

    files_meta = {
        fn: {
            "bytes": (shard_dir / fn).stat().st_size,
            "sha256": sha256_file(shard_dir / fn),
        }
        for fn in ("doc_len.npy", "indptr.npy", "term_rows.npy", "term_tf.npy")
    }
    return {
        "shard_id": shard_id,
        "n_passages": n_local,
        "vocab_size": n_terms,
        "total_tokens": int(np.sum(doc_lens_np, dtype=np.int64)),
        "postings_count": int(sorted_rows.size),
        "files": files_meta,
    }


def build_sharded_bm25_index(
    articles: Iterable[StreamedArticle],
    *,
    output_dir: Path | str,
    corpus_id: str = PINNED_CONFIG,
    source_revision: str = PINNED_REVISION,
    max_passages_per_shard: int = 50_000,
    config: RetrievalPipelineConfig | None = None,
    budget: ResourceBudget | None = None,
    row_permutation_seed: int | None = None,
    reverse_shard_ids: bool = False,
) -> dict[str, Any]:
    """Stream articles into a disk-backed sharded global-BM25 index within RAM caps."""
    if max_passages_per_shard < 1:
        raise ValueError("max_passages_per_shard must be >= 1")
    cfg = config or RetrievalPipelineConfig()
    out = assert_authorized_path(output_dir, context="sharded index directory")
    if out.exists() and any(out.iterdir()):
        raise Phase3BError(f"sharded index directory is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)

    active_budget = budget or ResourceBudget.freeze(out)
    budget_state = {
        "peak_rss_bytes": psutil.Process().memory_info().rss,
        "peak_rss_delta_bytes": (
            psutil.Process().memory_info().rss - active_budget.baseline_rss_bytes
        ),
        "min_observed_free_disk_bytes": active_budget.initial_free_disk_bytes,
    }
    t0 = time.perf_counter()

    passages_db_path = out / "passages.sqlite"
    vocab_db_path = out / "vocab.sqlite"
    stage_db_path = out / "vocab_stage.sqlite"
    shards_root = out / "shards"
    shards_root.mkdir(parents=True, exist_ok=True)

    passages_conn = sqlite3.connect(passages_db_path)
    stage_conn = sqlite3.connect(stage_db_path)
    passages_conn.execute("PRAGMA journal_mode = DELETE")
    passages_conn.execute("PRAGMA synchronous = NORMAL")
    passages_conn.execute("PRAGMA temp_store = FILE")
    passages_conn.execute("PRAGMA cache_size = -16384")

    stage_conn.execute("PRAGMA journal_mode = OFF")
    stage_conn.execute("PRAGMA synchronous = OFF")
    stage_conn.execute("PRAGMA temp_store = FILE")
    stage_conn.execute("PRAGMA cache_size = -16384")

    passages_conn.execute(
        """
        CREATE TABLE articles (
            doc_id TEXT PRIMARY KEY,
            article_index INTEGER NOT NULL,
            corpus_id TEXT NOT NULL,
            source_revision TEXT NOT NULL,
            title TEXT NOT NULL,
            start_file INTEGER NOT NULL,
            start_row INTEGER NOT NULL,
            end_file INTEGER NOT NULL,
            end_row INTEGER NOT NULL,
            word_count INTEGER NOT NULL,
            passage_count INTEGER NOT NULL,
            doc_digest TEXT NOT NULL
        ) WITHOUT ROWID
        """
    )
    passages_conn.execute(
        """
        CREATE TABLE passages (
            shard_id INTEGER NOT NULL,
            local_row INTEGER NOT NULL,
            passage_id TEXT NOT NULL,
            doc_id TEXT NOT NULL,
            doc_title TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            word_start INTEGER NOT NULL,
            word_end INTEGER NOT NULL,
            word_count INTEGER NOT NULL,
            char_start INTEGER NOT NULL,
            char_end INTEGER NOT NULL,
            doc_len INTEGER NOT NULL,
            is_short_document INTEGER NOT NULL,
            is_final_fragment INTEGER NOT NULL,
            exact_dedup_sha256 TEXT NOT NULL,
            passage_digest TEXT NOT NULL,
            text TEXT NOT NULL,
            PRIMARY KEY (shard_id, local_row)
        ) WITHOUT ROWID
        """
    )
    stage_conn.execute(
        """
        CREATE TABLE raw_shard_terms (
            term TEXT NOT NULL,
            shard_id INTEGER NOT NULL,
            shard_tid INTEGER NOT NULL,
            shard_df INTEGER NOT NULL
        )
        """
    )

    seg = cfg.segmentation
    tok_cfg = cfg.tokenization

    shard_seq = 0
    shard_metas: list[dict[str, Any]] = []
    article_batch: list[tuple[Any, ...]] = []
    passage_rows: list[tuple[Any, ...]] = []
    doc_lens = array("I")
    term_to_tid: dict[str, int] = {}
    term_list: list[str] = []
    flat_tids = array("I")
    flat_rows = array("I")
    flat_tfs = array("I")

    total_articles = 0
    total_passages = 0
    total_tokens = 0
    corpus_digest_hasher = hashlib.sha256()

    def _next_shard_id(seq_idx: int) -> int:
        # Optional non-monotonic shard ID test toggle.
        return (10_000 - seq_idx) if reverse_shard_ids else seq_idx

    def _emit_shard() -> None:
        nonlocal shard_seq, passage_rows, doc_lens, term_to_tid, term_list
        nonlocal flat_tids, flat_rows, flat_tfs
        if not doc_lens:
            return
        if article_batch:
            passages_conn.executemany(
                "INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", article_batch
            )
            passages_conn.commit()
            article_batch.clear()

        sid = _next_shard_id(shard_seq)
        meta = _flush_shard(
            shard_id=sid,
            shard_dir=shards_root / f"shard_{sid:05d}",
            passage_rows=passage_rows,
            doc_lens=doc_lens,
            term_list=term_list,
            flat_tids=flat_tids,
            flat_rows=flat_rows,
            flat_tfs=flat_tfs,
            passages_conn=passages_conn,
            stage_conn=stage_conn,
            row_permutation_seed=row_permutation_seed,
        )
        shard_metas.append(meta)
        shard_seq += 1

        passage_rows.clear()
        doc_lens = array("I")
        term_to_tid.clear()
        term_list.clear()
        flat_tids = array("I")
        flat_rows = array("I")
        flat_tfs = array("I")
        gc.collect()
        _check_budget(active_budget, out, budget_state)

    try:
        for article in articles:
            spans = _segment_spans(
                article.text,
                window_words=seg.window_words,
                overlap_words=seg.overlap_words,
            )
            if not spans:
                continue
            total_articles += 1
            corpus_digest_hasher.update(
                f"{article.doc_id}\0{article.doc_digest}\n".encode("utf-8")
            )
            article_batch.append(
                (
                    article.doc_id,
                    article.article_index,
                    article.corpus_id,
                    article.source_revision,
                    article.title,
                    article.start_file,
                    article.start_row,
                    article.end_file,
                    article.end_row,
                    article.word_count,
                    len(spans),
                    article.doc_digest,
                )
            )
            for chunk_idx, (w_start, w_end, c_start, c_end) in enumerate(spans):
                raw_slice = article.text[c_start:c_end]
                pid = compute_passage_id(
                    corpus_id=article.corpus_id,
                    source_revision=article.source_revision,
                    doc_id=article.doc_id,
                    window_words=seg.window_words,
                    overlap_words=seg.overlap_words,
                    char_start=c_start,
                    char_end=c_end,
                    chunk_index=chunk_idx,
                )
                norm_tokens = tokenize(raw_slice, tok_cfg)
                exact_sha = sha256_text(exact_dedup_text(raw_slice))
                p_digest = sha256_text(
                    f"{pid}\0{article.doc_digest}\0{raw_slice}"
                )
                local_row = len(doc_lens)
                doc_len = len(norm_tokens)
                doc_lens.append(doc_len)
                total_passages += 1
                total_tokens += doc_len

                is_short = int(len(spans) == 1 and (w_end - w_start) < seg.window_words)
                is_final = int((w_end - w_start) < seg.window_words)
                sid_preview = _next_shard_id(shard_seq)
                passage_rows.append(
                    (
                        sid_preview,
                        local_row,
                        pid,
                        article.doc_id,
                        article.title,
                        chunk_idx,
                        w_start,
                        w_end,
                        w_end - w_start,
                        c_start,
                        c_end,
                        doc_len,
                        is_short,
                        is_final,
                        exact_sha,
                        p_digest,
                        raw_slice,
                    )
                )

                counts: dict[str, int] = {}
                for term in norm_tokens:
                    counts[term] = counts.get(term, 0) + 1
                for term, tf in counts.items():
                    tid = term_to_tid.get(term)
                    if tid is None:
                        tid = len(term_list)
                        term_to_tid[term] = tid
                        term_list.append(term)
                    flat_tids.append(tid)
                    flat_rows.append(local_row)
                    flat_tfs.append(tf)

                if len(doc_lens) >= max_passages_per_shard:
                    _emit_shard()

            if len(article_batch) >= 2000:
                passages_conn.executemany(
                    "INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    article_batch,
                )
                passages_conn.commit()
                article_batch.clear()

        _emit_shard()
        if article_batch:
            passages_conn.executemany(
                "INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                article_batch,
            )
            passages_conn.commit()
            article_batch.clear()

        if total_passages == 0:
            raise CorpusValidationError("cannot build sharded index with zero passages")

        t_pass1 = time.perf_counter()

        passages_conn.execute(
            "CREATE UNIQUE INDEX idx_passages_pid ON passages(passage_id)"
        )
        passages_conn.commit()

        _check_budget(active_budget, out, budget_state)

        # Pass 2: Consolidate global DF/IDF and shard lookup table strictly on disk.
        stage_conn.execute("CREATE INDEX idx_stage_term ON raw_shard_terms(term)")
        stage_conn.commit()

        vocab_conn = sqlite3.connect(vocab_db_path)
        vocab_conn.execute("PRAGMA journal_mode = DELETE")
        vocab_conn.execute("PRAGMA synchronous = NORMAL")
        vocab_conn.execute("PRAGMA temp_store = FILE")
        vocab_conn.execute("PRAGMA cache_size = -16384")
        vocab_conn.create_function("bm25_idf", 2, _bm25_idf_udf, deterministic=True)

        stage_escaped = str(stage_db_path).replace("'", "''")
        vocab_conn.execute(f"ATTACH DATABASE '{stage_escaped}' AS stage_db")
        vocab_conn.execute(
            """
            CREATE TABLE global_terms (
                term TEXT PRIMARY KEY,
                global_df INTEGER NOT NULL,
                global_idf REAL NOT NULL
            ) WITHOUT ROWID
            """
        )
        vocab_conn.execute(
            """
            INSERT INTO global_terms (term, global_df, global_idf)
            SELECT term, SUM(shard_df), bm25_idf(SUM(shard_df), ?)
            FROM stage_db.raw_shard_terms
            GROUP BY term
            """,
            (total_passages,),
        )
        vocab_conn.execute(
            """
            CREATE TABLE shard_terms (
                term TEXT NOT NULL,
                shard_id INTEGER NOT NULL,
                shard_tid INTEGER NOT NULL,
                PRIMARY KEY (term, shard_id)
            ) WITHOUT ROWID
            """
        )
        vocab_conn.execute(
            """
            INSERT INTO shard_terms (term, shard_id, shard_tid)
            SELECT term, shard_id, shard_tid
            FROM stage_db.raw_shard_terms
            """
        )
        vocab_conn.commit()
        vocab_conn.execute("DETACH DATABASE stage_db")
        vocab_size_global = int(
            vocab_conn.execute("SELECT COUNT(*) FROM global_terms").fetchone()[0]
        )
        vocab_conn.close()
    finally:
        passages_conn.close()
        stage_conn.close()

    temp_stage_bytes = stage_db_path.stat().st_size if stage_db_path.exists() else 0
    if stage_db_path.exists():
        stage_db_path.unlink()

    _check_budget(active_budget, out, budget_state)
    t_end = time.perf_counter()

    avgdl_global = float(total_tokens) / float(total_passages)
    corpus_digest = sha256_text(
        f"{corpus_id}\0{source_revision}\0{total_articles}\0"
        f"{corpus_digest_hasher.hexdigest()}"
    )

    db_files_meta = {
        fn: {
            "bytes": (out / fn).stat().st_size,
            "sha256": sha256_file(out / fn),
        }
        for fn in ("passages.sqlite", "vocab.sqlite")
    }

    manifest: dict[str, Any] = {
        "schema": SHARDED_INDEX_SCHEMA,
        "pipeline_schema": cfg.schema,
        "config": cfg.to_dict(),
        "config_sha256": cfg.config_sha256(),
        "corpus_id": corpus_id,
        "source_revision": source_revision,
        "corpus_digest": corpus_digest,
        "n_articles": total_articles,
        "n_passages_global": total_passages,
        "total_tokens_global": total_tokens,
        "avgdl_global": avgdl_global,
        "vocab_size_global": vocab_size_global,
        "n_shards": len(shard_metas),
        "max_passages_per_shard": max_passages_per_shard,
        "shards": shard_metas,
        "db_files": db_files_meta,
    }
    manifest_payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    manifest["manifest_digest"] = sha256_text(manifest_payload)
    (out / "index_manifest.json").write_text(
        canonical_json_dumps(manifest), encoding="utf-8", newline="\n"
    )

    total_disk_bytes = _dir_bytes(out)
    return {
        "output_dir": str(out),
        "n_articles": total_articles,
        "n_passages_global": total_passages,
        "vocab_size_global": vocab_size_global,
        "avgdl_global": avgdl_global,
        "n_shards": len(shard_metas),
        "corpus_digest": corpus_digest,
        "manifest_digest": manifest["manifest_digest"],
        "pass1_seconds": t_pass1 - t0,
        "pass2_seconds": t_end - t_pass1,
        "total_build_seconds": t_end - t0,
        "index_disk_bytes": total_disk_bytes,
        "index_disk_mb": total_disk_bytes / (1024 * 1024),
        "temp_stage_db_bytes": temp_stage_bytes,
        "temp_stage_db_mb": temp_stage_bytes / (1024 * 1024),
        "budget": active_budget.to_dict(),
        "peak_rss_bytes": budget_state["peak_rss_bytes"],
        "peak_rss_mb": budget_state["peak_rss_bytes"] / (1024 * 1024),
        "peak_rss_delta_bytes": budget_state["peak_rss_delta_bytes"],
        "peak_rss_delta_mb": budget_state["peak_rss_delta_bytes"] / (1024 * 1024),
        "min_observed_free_disk_bytes": budget_state["min_observed_free_disk_bytes"],
    }


@dataclass(frozen=True)
class ShardHandle:
    """Memory-mapped numeric arrays for one shard."""

    shard_id: int
    n_passages: int
    doc_len: np.ndarray
    indptr: np.ndarray
    term_rows: np.ndarray
    term_tf: np.ndarray


@dataclass(frozen=True)
class GlobalHitDebugInfo:
    """Raw global BM25 boundary & tie audit attached alongside CandidateSet."""

    retrieval: RetrievalResult
    candidate_set: CandidateSet
    tie_at_rank_1: bool
    tie_at_rank_4: bool
    tie_at_rank_50: bool
    retrieval_only_ms: float
    end_to_end_ms: float


class ShardedBM25Index:
    """Read-only global BM25 engine operating over bounded-memory shards and SQLite."""

    def __init__(
        self,
        *,
        index_dir: Path,
        manifest: dict[str, Any],
        config: RetrievalPipelineConfig,
        shards: dict[int, ShardHandle],
        passages_conn: sqlite3.Connection,
        vocab_conn: sqlite3.Connection,
    ) -> None:
        self.index_dir = index_dir
        self.manifest = manifest
        self.config = config
        self.corpus_id = str(manifest["corpus_id"])
        self.source_revision = str(manifest["source_revision"])
        self.corpus_digest = str(manifest["corpus_digest"])
        self.n_passages_global = int(manifest["n_passages_global"])
        self.avgdl_global = float(manifest["avgdl_global"])
        self.vocab_size_global = int(manifest["vocab_size_global"])
        self._shards = shards
        self._passages_conn = passages_conn
        self._vocab_conn = vocab_conn
        self._closed = False

    def __enter__(self) -> "ShardedBM25Index":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close SQLite connections cleanly and release NumPy memmap references."""
        if self._closed:
            return
        self._shards.clear()
        self._passages_conn.close()
        self._vocab_conn.close()
        self._closed = True
        gc.collect()

    def _fetch_query_terms(
        self, unique_terms: Sequence[str]
    ) -> tuple[dict[str, float], dict[int, dict[str, int]]]:
        if not unique_terms:
            return {}, {}
        placeholders = ",".join("?" for _ in unique_terms)
        idf_rows = self._vocab_conn.execute(
            f"SELECT term, global_idf FROM global_terms WHERE term IN ({placeholders})",
            tuple(unique_terms),
        ).fetchall()
        idf_map = {str(term): float(idf) for term, idf in idf_rows}

        if not idf_map:
            return {}, {}

        shard_rows = self._vocab_conn.execute(
            f"SELECT term, shard_id, shard_tid FROM shard_terms "
            f"WHERE term IN ({placeholders})",
            tuple(unique_terms),
        ).fetchall()
        per_shard: dict[int, dict[str, int]] = {}
        for term, shard_id, shard_tid in shard_rows:
            per_shard.setdefault(int(shard_id), {})[str(term)] = int(shard_tid)
        return idf_map, per_shard

    def _fetch_passage_ids(
        self, shard_id: int, local_rows: Sequence[int]
    ) -> dict[int, str]:
        out: dict[int, str] = {}
        batch_size = 800
        for idx in range(0, len(local_rows), batch_size):
            chunk = [int(r) for r in local_rows[idx : idx + batch_size]]
            placeholders = ",".join("?" for _ in chunk)
            rows = self._passages_conn.execute(
                f"SELECT local_row, passage_id FROM passages "
                f"WHERE shard_id = ? AND local_row IN ({placeholders})",
                (shard_id, *chunk),
            ).fetchall()
            for r_id, pid in rows:
                out[int(r_id)] = str(pid)
        if len(out) != len(set(int(r) for r in local_rows)):
            raise IndexIntegrityError(
                f"shard {shard_id} missing passage_id rows during lookup"
            )
        return out

    def retrieve_with_diagnostics(
        self,
        query: str | Mapping[str, Any] | QuestionQuery,
        *,
        top_k: int | None = None,
    ) -> GlobalHitDebugInfo:
        """Retrieve global top-k hits and <=4 distinct candidates with timing & ties."""
        t_e2e_start = time.perf_counter()
        qid, raw_text = validate_query_input(query)
        resolved_qid = qid if qid is not None else f"q_{sha256_text(raw_text)[:12]}"
        depth = top_k if top_k is not None else self.config.candidates.retrieval_depth

        tok_result = tokenize_with_info(raw_text, self.config.tokenization)
        if tok_result.is_empty or self.avgdl_global == 0.0:
            t_ret = (time.perf_counter() - t_e2e_start) * 1000.0
            empty_ret = RetrievalResult(
                question_id=resolved_qid,
                query_text=raw_text,
                query_tokens=(),
                empty_query=tok_result.is_empty,
                corpus_id=self.corpus_id,
                source_revision=self.source_revision,
                corpus_digest=self.corpus_digest,
                retrieval_depth_requested=depth,
                hits=(),
            )
            cset = build_candidate_set(empty_ret, self.config.candidates)
            t_end = (time.perf_counter() - t_e2e_start) * 1000.0
            return GlobalHitDebugInfo(
                retrieval=empty_ret,
                candidate_set=cset,
                tie_at_rank_1=False,
                tie_at_rank_4=False,
                tie_at_rank_50=False,
                retrieval_only_ms=t_ret,
                end_to_end_ms=t_end,
            )

        t_ret_start = time.perf_counter()
        unique_terms = list(dict.fromkeys(tok_result.tokens))
        idf_map, shard_term_map = self._fetch_query_terms(unique_terms)

        k1 = float(self.config.bm25.k1)
        b = float(self.config.bm25.b)
        avgdl = self.avgdl_global

        # Fetch up to depth + 1 per shard (tie-inclusive) to audit rank-50 boundary ties.
        shard_fetch_k = depth + 1
        pre_pool: list[tuple[float, int, int]] = []

        for shard_id in sorted(shard_term_map):
            handle = self._shards[shard_id]
            term_tids = shard_term_map[shard_id]
            scores = np.zeros(handle.n_passages, dtype=np.float64)

            for term in tok_result.tokens:
                tid = term_tids.get(term)
                if tid is None:
                    continue
                gid = idf_map.get(term)
                if gid is None:
                    continue
                start = int(handle.indptr[tid])
                end = int(handle.indptr[tid + 1])
                if start >= end:
                    continue
                rows = handle.term_rows[start:end]
                tfs = handle.term_tf[start:end].astype(np.float64)
                dls = handle.doc_len[rows].astype(np.float64)
                len_norm = k1 * (1.0 - b + b * (dls / avgdl))
                scores[rows] += gid * (tfs * (k1 + 1.0)) / (tfs + len_norm)

            if not np.isfinite(scores).all():
                raise FloatingPointError(
                    f"non-finite BM25 score in shard {shard_id}"
                )

            pos_rows = np.flatnonzero(scores > 0.0)
            if pos_rows.size == 0:
                continue

            if pos_rows.size > shard_fetch_k:
                cutoff = float(
                    np.partition(scores[pos_rows], -shard_fetch_k)[-shard_fetch_k]
                )
                cand_rows = pos_rows[scores[pos_rows] >= cutoff]
            else:
                cand_rows = pos_rows

            for r in cand_rows:
                pre_pool.append((float(scores[int(r)]), shard_id, int(r)))

        if len(pre_pool) > shard_fetch_k:
            pre_pool.sort(key=lambda item: -item[0])
            global_cutoff = pre_pool[shard_fetch_k - 1][0]
            survivors = [item for item in pre_pool if item[0] >= global_cutoff]
        else:
            survivors = pre_pool

        rows_by_shard: dict[int, list[int]] = {}
        for _, sid, lrow in survivors:
            rows_by_shard.setdefault(sid, []).append(lrow)

        pid_lookup: dict[tuple[int, int], str] = {}
        for sid in sorted(rows_by_shard):
            fetched_ids = self._fetch_passage_ids(sid, rows_by_shard[sid])
            for lrow, pid in fetched_ids.items():
                pid_lookup[(sid, lrow)] = pid

        global_pool: list[tuple[float, str, int, int]] = [
            (score, pid_lookup[(sid, lrow)], sid, lrow)
            for score, sid, lrow in survivors
        ]
        # Canonical sort strictly by (-score, passage_id_str) regardless of row or shard order.
        global_pool.sort(key=lambda item: (-item[0], item[1]))
        t_ret_done = time.perf_counter()

        # Verify no duplicate passage_id across shards and check cutoff boundary ties.
        top_pool = global_pool[:depth]
        seen_pids = {item[1] for item in top_pool}
        if len(seen_pids) != len(top_pool):
            raise CandidateBindingError("duplicate passage_id merged across shards")

        def _has_tie_at_idx(pos_zero: int) -> bool:
            if len(global_pool) <= pos_zero:
                return False
            target_score = global_pool[pos_zero][0]
            left = pos_zero > 0 and math.isclose(
                global_pool[pos_zero - 1][0], target_score, abs_tol=1e-12, rel_tol=0.0
            )
            right = (pos_zero + 1) < len(global_pool) and math.isclose(
                global_pool[pos_zero + 1][0], target_score, abs_tol=1e-12, rel_tol=0.0
            )
            return left or right

        tie_1 = _has_tie_at_idx(0)
        tie_4 = _has_tie_at_idx(3)
        tie_50 = _has_tie_at_idx(49) if depth >= 50 else False

        hits: list[RetrievalHit] = []
        if top_pool:
            conds = " OR ".join("(shard_id = ? AND local_row = ?)" for _ in top_pool)
            params: list[int] = []
            for _, _, sid, lrow in top_pool:
                params.extend([sid, lrow])
            fetched = self._passages_conn.execute(
                "SELECT p.shard_id, p.local_row, p.passage_id, p.doc_id, "
                "p.doc_title, p.chunk_index, p.word_start, p.word_end, "
                "p.char_start, p.char_end, p.is_short_document, "
                "p.is_final_fragment, p.exact_dedup_sha256, p.passage_digest, "
                "p.text, a.doc_digest "
                "FROM passages AS p JOIN articles AS a ON p.doc_id = a.doc_id "
                f"WHERE {conds.replace('shard_id', 'p.shard_id').replace('local_row', 'p.local_row')}",
                params,
            ).fetchall()
            row_lookup = {
                (int(row[0]), int(row[1])): row for row in fetched
            }
            seg_cfg = self.config.segmentation
            for rank_idx, (score, expected_pid, sid, lrow) in enumerate(
                top_pool, start=1
            ):
                rec = row_lookup.get((sid, lrow))
                if rec is None:
                    raise CandidateBindingError(
                        f"missing passage payload for ({sid}, {lrow})"
                    )
                if str(rec[2]) != expected_pid:
                    raise CandidateBindingError(
                        f"score-to-passage swap at ({sid}, {lrow}): "
                        f"{rec[2]!r} != {expected_pid!r}"
                    )
                doc_id_s = str(rec[3])
                recomputed_pid = compute_passage_id(
                    corpus_id=self.corpus_id,
                    source_revision=self.source_revision,
                    doc_id=doc_id_s,
                    window_words=seg_cfg.window_words,
                    overlap_words=seg_cfg.overlap_words,
                    char_start=int(rec[8]),
                    char_end=int(rec[9]),
                    chunk_index=int(rec[5]),
                )
                if recomputed_pid != expected_pid:
                    raise CandidateBindingError(
                        f"canonical passage_id tamper detected at ({sid}, {lrow}): "
                        f"{expected_pid!r} != {recomputed_pid!r}"
                    )
                passage_text = str(rec[14])
                doc_digest_s = str(rec[15])
                expected_p_digest = sha256_text(
                    f"{expected_pid}\0{doc_digest_s}\0{passage_text}"
                )
                if str(rec[13]) != expected_p_digest:
                    raise CandidateBindingError(
                        f"passage_digest tamper detected for {expected_pid!r}"
                    )
                norm_tokens = tokenize(passage_text, self.config.tokenization)
                hits.append(
                    RetrievalHit(
                        passage_id=expected_pid,
                        doc_id=doc_id_s,
                        doc_title=str(rec[4]),
                        chunk_index=int(rec[5]),
                        word_start=int(rec[6]),
                        word_end=int(rec[7]),
                        original_rank=rank_idx,
                        bm25_score=score,
                        text=passage_text,
                        normalized_tokens=norm_tokens,
                        exact_dedup_sha256=str(rec[12]),
                        passage_digest=str(rec[13]),
                        is_short_document=bool(rec[10]),
                        is_final_fragment=bool(rec[11]),
                    )
                )

        retrieval = RetrievalResult(
            question_id=resolved_qid,
            query_text=raw_text,
            query_tokens=tok_result.tokens,
            empty_query=False,
            corpus_id=self.corpus_id,
            source_revision=self.source_revision,
            corpus_digest=self.corpus_digest,
            retrieval_depth_requested=depth,
            hits=tuple(hits),
        )
        cset = build_candidate_set(retrieval, self.config.candidates)
        t_end = time.perf_counter()
        return GlobalHitDebugInfo(
            retrieval=retrieval,
            candidate_set=cset,
            tie_at_rank_1=tie_1,
            tie_at_rank_4=tie_4,
            tie_at_rank_50=tie_50,
            retrieval_only_ms=(t_ret_done - t_ret_start) * 1000.0,
            end_to_end_ms=(t_end - t_e2e_start) * 1000.0,
        )

    def retrieve_candidates(
        self,
        query: str | Mapping[str, Any] | QuestionQuery,
    ) -> CandidateSet:
        """Retrieve global top-50 and construct deduplicated <=4 candidate slots."""
        return self.retrieve_with_diagnostics(query).candidate_set


def _parse_pipeline_config(raw: Mapping[str, Any]) -> RetrievalPipelineConfig:
    from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
        BM25Config,
        CandidateConfig,
        SegmentationConfig,
        TokenizationConfig,
    )

    return RetrievalPipelineConfig(
        schema=str(raw["schema"]),
        segmentation=SegmentationConfig(**raw["segmentation"]),
        tokenization=TokenizationConfig(**raw["tokenization"]),
        bm25=BM25Config(**raw["bm25"]),
        candidates=CandidateConfig(**raw["candidates"]),
    )


def load_sharded_index(
    index_dir: Path | str, *, verify_integrity: bool = True
) -> ShardedBM25Index:
    """Open and memory-map a verified sharded BM25 index."""
    root = assert_authorized_path(index_dir, context="sharded index input directory")
    manifest_path = root / "index_manifest.json"
    if not manifest_path.is_file():
        raise IndexIntegrityError(f"missing index_manifest.json in {root}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IndexIntegrityError(f"invalid index_manifest.json: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != SHARDED_INDEX_SCHEMA:
        raise IndexIntegrityError("unexpected sharded index_manifest schema")

    if verify_integrity:
        recorded_digest = manifest.get("manifest_digest")
        copy = {k: v for k, v in manifest.items() if k != "manifest_digest"}
        computed = sha256_text(json.dumps(copy, sort_keys=True, separators=(",", ":")))
        if recorded_digest != computed:
            raise IndexIntegrityError("sharded index_manifest.json digest mismatch")

        db_files = manifest.get("db_files", {})
        for db_name in ("passages.sqlite", "vocab.sqlite"):
            fpath = root / db_name
            meta = db_files.get(db_name)
            if not isinstance(meta, dict) or not fpath.is_file():
                raise IndexIntegrityError(f"missing {db_name}")
            if fpath.stat().st_size != meta.get("bytes"):
                raise IndexIntegrityError(f"byte-size mismatch for {db_name}")
            if sha256_file(fpath) != meta.get("sha256"):
                raise IndexIntegrityError(f"SHA-256 mismatch for {db_name}")

        for shard_meta in manifest["shards"]:
            sid = int(shard_meta["shard_id"])
            sdir = root / "shards" / f"shard_{sid:05d}"
            for fname, fmeta in shard_meta["files"].items():
                target = sdir / fname
                if not target.is_file():
                    raise IndexIntegrityError(f"missing shard {sid} file {fname}")
                if target.stat().st_size != fmeta["bytes"]:
                    raise IndexIntegrityError(f"shard {sid} size mismatch: {fname}")
                if sha256_file(target) != fmeta["sha256"]:
                    raise IndexIntegrityError(f"shard {sid} SHA-256 mismatch: {fname}")

    config = _parse_pipeline_config(manifest["config"])
    if verify_integrity and config.config_sha256() != manifest.get("config_sha256"):
        raise IndexIntegrityError("sharded config_sha256 mismatch")

    shards: dict[int, ShardHandle] = {}
    for shard_meta in manifest["shards"]:
        sid = int(shard_meta["shard_id"])
        sdir = root / "shards" / f"shard_{sid:05d}"
        shards[sid] = ShardHandle(
            shard_id=sid,
            n_passages=int(shard_meta["n_passages"]),
            doc_len=np.load(sdir / "doc_len.npy", mmap_mode="r", allow_pickle=False),
            indptr=np.load(sdir / "indptr.npy", mmap_mode="r", allow_pickle=False),
            term_rows=np.load(sdir / "term_rows.npy", mmap_mode="r", allow_pickle=False),
            term_tf=np.load(sdir / "term_tf.npy", mmap_mode="r", allow_pickle=False),
        )

    passages_conn = sqlite3.connect(
        f"{(root / 'passages.sqlite').resolve().as_uri()}?mode=ro", uri=True
    )
    passages_conn.execute("PRAGMA cache_size = -8192")
    vocab_conn = sqlite3.connect(
        f"{(root / 'vocab.sqlite').resolve().as_uri()}?mode=ro", uri=True
    )
    vocab_conn.execute("PRAGMA cache_size = -8192")

    return ShardedBM25Index(
        index_dir=root,
        manifest=manifest,
        config=config,
        shards=shards,
        passages_conn=passages_conn,
        vocab_conn=vocab_conn,
    )
