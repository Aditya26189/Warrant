"""Cryptographically verified serialization and reload for BM25 indexes."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any

import numpy as np

from .bm25 import BM25Index
from .chunking import PassageRecord
from .config import (
    BM25Config,
    CandidateConfig,
    RetrievalPipelineConfig,
    SCHEMA_VERSION,
    SegmentationConfig,
    TokenizationConfig,
)
from .provenance import (
    IndexIntegrityError,
    assert_authorized_path,
    canonical_json_dumps,
    sha256_file,
    sha256_text,
)

INDEX_MANIFEST_SCHEMA = "e4r-retrieval-index-manifest-v1"


def _compute_manifest_digest(manifest_without_self: dict[str, Any]) -> str:
    payload = json.dumps(
        manifest_without_self, sort_keys=True, separators=(",", ":")
    )
    return sha256_text(payload)


def save_index(index: BM25Index, output_dir: Path | str) -> Path:
    """Serialize a BM25 index to disk with per-file and manifest SHA-256 hashes."""
    out = assert_authorized_path(output_dir, context="index output directory")
    out.mkdir(parents=True, exist_ok=True)

    arrays_path = out / "arrays.npz"
    vocab_path = out / "vocab.json"
    passages_path = out / "passages.jsonl"
    manifest_path = out / "index_manifest.json"

    np.savez(
        arrays_path,
        doc_len=index.doc_len,
        df=index.df,
        idf=index.idf,
        indptr=index.indptr,
        term_passages=index.term_passages,
        term_tf=index.term_tf,
    )
    vocab_path.write_text(
        canonical_json_dumps(list(index.vocab_terms)),
        encoding="utf-8",
        newline="\n",
    )
    with passages_path.open("w", encoding="utf-8", newline="\n") as handle:
        for passage in index.passages:
            row = asdict(passage)
            row["normalized_tokens"] = list(passage.normalized_tokens)
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    files_meta = {
        name: {
            "bytes": (out / name).stat().st_size,
            "sha256": sha256_file(out / name),
        }
        for name in ("arrays.npz", "vocab.json", "passages.jsonl")
    }
    manifest: dict[str, Any] = {
        "schema": INDEX_MANIFEST_SCHEMA,
        "pipeline_schema": SCHEMA_VERSION,
        "config": index.config.to_dict(),
        "config_sha256": index.config.config_sha256(),
        "corpus_id": index.corpus_id,
        "source_revision": index.source_revision,
        "corpus_digest": index.corpus_digest,
        "n_passages": index.n_passages,
        "vocab_size": index.vocab_size,
        "avgdl": index.avgdl,
        "files": files_meta,
    }
    manifest["index_digest"] = _compute_manifest_digest(manifest)
    manifest_path.write_text(
        canonical_json_dumps(manifest), encoding="utf-8", newline="\n"
    )
    return manifest_path


def _parse_config(raw: dict[str, Any]) -> RetrievalPipelineConfig:
    return RetrievalPipelineConfig(
        schema=str(raw["schema"]),
        segmentation=SegmentationConfig(**raw["segmentation"]),
        tokenization=TokenizationConfig(**raw["tokenization"]),
        bm25=BM25Config(**raw["bm25"]),
        candidates=CandidateConfig(**raw["candidates"]),
    )


def load_index(
    index_dir: Path | str, *, verify_integrity: bool = True
) -> BM25Index:
    """Reload a serialized BM25 index after verifying all cryptographic digests."""
    root = assert_authorized_path(index_dir, context="index input directory")
    manifest_path = root / "index_manifest.json"
    if not manifest_path.is_file():
        raise IndexIntegrityError(f"missing index_manifest.json in {root}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IndexIntegrityError(f"invalid index_manifest.json: {exc}") from exc

    if not isinstance(manifest, dict) or manifest.get("schema") != INDEX_MANIFEST_SCHEMA:
        raise IndexIntegrityError("unexpected index_manifest schema")

    if verify_integrity:
        recorded_digest = manifest.get("index_digest")
        manifest_copy = {k: v for k, v in manifest.items() if k != "index_digest"}
        if recorded_digest != _compute_manifest_digest(manifest_copy):
            raise IndexIntegrityError("index_manifest.json index_digest mismatch")

        files_meta = manifest.get("files")
        if not isinstance(files_meta, dict):
            raise IndexIntegrityError("index_manifest missing files mapping")
        for filename in ("arrays.npz", "vocab.json", "passages.jsonl"):
            entry = files_meta.get(filename)
            target = root / filename
            if not isinstance(entry, dict) or not target.is_file():
                raise IndexIntegrityError(f"missing indexed artifact {filename}")
            if target.stat().st_size != entry.get("bytes"):
                raise IndexIntegrityError(f"byte-size mismatch in {filename}")
            if sha256_file(target) != entry.get("sha256"):
                raise IndexIntegrityError(f"SHA-256 mismatch in {filename}")

    config = _parse_config(manifest["config"])
    if verify_integrity and config.config_sha256() != manifest.get("config_sha256"):
        raise IndexIntegrityError("index config_sha256 mismatch")

    vocab_terms = tuple(json.loads((root / "vocab.json").read_text(encoding="utf-8")))
    term_to_id = {term: idx for idx, term in enumerate(vocab_terms)}

    passages_list: list[PassageRecord] = []
    with (root / "passages.jsonl").open("r", encoding="utf-8", newline="\n") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            passages_list.append(
                PassageRecord(
                    passage_id=row["passage_id"],
                    corpus_id=row["corpus_id"],
                    source_revision=row["source_revision"],
                    doc_id=row["doc_id"],
                    doc_title=row["doc_title"],
                    chunk_index=int(row["chunk_index"]),
                    word_start=int(row["word_start"]),
                    word_end=int(row["word_end"]),
                    word_count=int(row["word_count"]),
                    char_start=int(row["char_start"]),
                    char_end=int(row["char_end"]),
                    text=row["text"],
                    normalized_tokens=tuple(row["normalized_tokens"]),
                    exact_dedup_sha256=row["exact_dedup_sha256"],
                    is_short_document=bool(row["is_short_document"]),
                    is_final_fragment=bool(row["is_final_fragment"]),
                    passage_digest=row["passage_digest"],
                )
            )
    passages = tuple(passages_list)
    passage_ids = tuple(p.passage_id for p in passages)
    if list(passage_ids) != sorted(passage_ids):
        raise IndexIntegrityError("reloaded passages are not canonically sorted")

    with np.load(root / "arrays.npz", allow_pickle=False) as arrays:
        doc_len = np.asarray(arrays["doc_len"], dtype=np.int32)
        df = np.asarray(arrays["df"], dtype=np.int32)
        idf = np.asarray(arrays["idf"], dtype=np.float64)
        indptr = np.asarray(arrays["indptr"], dtype=np.int64)
        term_passages = np.asarray(arrays["term_passages"], dtype=np.int32)
        term_tf = np.asarray(arrays["term_tf"], dtype=np.int32)

    if len(passages) != int(manifest["n_passages"]) or doc_len.size != len(passages):
        raise IndexIntegrityError("reloaded passage count mismatch")
    if len(vocab_terms) != int(manifest["vocab_size"]) or df.size != len(vocab_terms):
        raise IndexIntegrityError("reloaded vocabulary size mismatch")
    if (
        indptr.shape != (len(vocab_terms) + 1,)
        or int(indptr[0]) != 0
        or int(indptr[-1]) != term_passages.size
        or term_passages.size != term_tf.size
    ):
        raise IndexIntegrityError("reloaded inverted index CSR shape mismatch")

    return BM25Index(
        corpus_id=str(manifest["corpus_id"]),
        source_revision=str(manifest["source_revision"]),
        corpus_digest=str(manifest["corpus_digest"]),
        config=config,
        passages=passages,
        passage_ids=passage_ids,
        doc_len=doc_len,
        avgdl=float(manifest["avgdl"]),
        vocab_terms=vocab_terms,
        term_to_id=term_to_id,
        df=df,
        idf=idf,
        indptr=indptr,
        term_passages=term_passages,
        term_tf=term_tf,
    )
