"""Versioned corpus ingestion, schema validation, and cryptographic digest checks."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from .provenance import (
    CorpusIntegrityError,
    CorpusValidationError,
    assert_authorized_path,
    assert_no_forbidden_keys,
    sha256_text,
)


def compute_document_digest(
    *,
    corpus_id: str,
    source_revision: str,
    doc_id: str,
    title: str,
    text: str,
) -> str:
    """Compute canonical SHA-256 digest binding document identity and content."""
    payload = f"{corpus_id}\0{source_revision}\0{doc_id}\0{title}\0{text}"
    return sha256_text(payload)


def compute_corpus_digest(
    *,
    corpus_id: str,
    source_revision: str,
    documents: Iterable["CorpusDocument"],
) -> str:
    """Compute order-normalized SHA-256 digest across sorted corpus documents."""
    sorted_docs = sorted(documents, key=lambda doc: doc.doc_id)
    lines = [
        f"{doc.doc_id}\0{doc.doc_digest}\n" for doc in sorted_docs
    ]
    header = f"{corpus_id}\0{source_revision}\0{len(sorted_docs)}\n"
    return sha256_text(header + "".join(lines))


@dataclass(frozen=True)
class CorpusDocument:
    """Immutable validated source document record."""

    corpus_id: str
    source_revision: str
    doc_id: str
    title: str
    text: str
    metadata: Mapping[str, Any]
    doc_digest: str

    def __post_init__(self) -> None:
        if not isinstance(self.corpus_id, str) or not self.corpus_id.strip():
            raise CorpusValidationError("corpus_id must be a non-empty string")
        if (
            not isinstance(self.source_revision, str)
            or not self.source_revision.strip()
        ):
            raise CorpusValidationError("source_revision must be a non-empty string")
        if not isinstance(self.doc_id, str) or not self.doc_id.strip():
            raise CorpusValidationError("doc_id must be a non-empty string")
        if not isinstance(self.title, str):
            raise CorpusValidationError("title must be a string")
        if not isinstance(self.text, str) or not self.text.strip():
            raise CorpusValidationError(
                f"document {self.doc_id!r} text must be non-empty"
            )
        if not isinstance(self.metadata, Mapping):
            raise CorpusValidationError("metadata must be a mapping")
        assert_no_forbidden_keys(
            self.metadata, context=f"document[{self.doc_id}].metadata"
        )
        frozen_meta = MappingProxyType(dict(self.metadata))
        object.__setattr__(self, "metadata", frozen_meta)
        expected = compute_document_digest(
            corpus_id=self.corpus_id,
            source_revision=self.source_revision,
            doc_id=self.doc_id,
            title=self.title,
            text=self.text,
        )
        if self.doc_digest != expected:
            raise CorpusIntegrityError(
                f"document {self.doc_id!r} digest mismatch: expected {expected}, "
                f"got {self.doc_digest}"
            )


@dataclass(frozen=True)
class CorpusCollection:
    """Versioned, canonically sorted corpus ready for segmentation and indexing."""

    corpus_id: str
    source_revision: str
    documents: tuple[CorpusDocument, ...]
    corpus_digest: str
    is_synthetic: bool = True

    def to_manifest(self) -> dict[str, Any]:
        """Return an aggregate-only manifest without exposing raw document text."""
        return {
            "corpus_id": self.corpus_id,
            "source_revision": self.source_revision,
            "n_documents": len(self.documents),
            "corpus_digest": self.corpus_digest,
            "is_synthetic": self.is_synthetic,
        }


def ingest_corpus_records(
    records: Iterable[CorpusDocument | Mapping[str, Any]],
    *,
    corpus_id: str | None = None,
    source_revision: str | None = None,
    verify_digests: bool = True,
    is_synthetic: bool = True,
) -> CorpusCollection:
    """Validate, digest-check, and canonically sort corpus records by ``doc_id``."""
    docs: list[CorpusDocument] = []
    seen_doc_ids: set[str] = set()
    resolved_corpus_id = corpus_id
    resolved_revision = source_revision

    for idx, item in enumerate(records):
        if isinstance(item, CorpusDocument):
            if resolved_corpus_id is None:
                resolved_corpus_id = item.corpus_id
            if resolved_revision is None:
                resolved_revision = item.source_revision
            if item.corpus_id != resolved_corpus_id:
                raise CorpusValidationError(
                    f"mixed corpus_id {item.corpus_id!r} != {resolved_corpus_id!r}"
                )
            if item.source_revision != resolved_revision:
                raise CorpusValidationError(
                    f"mixed source_revision {item.source_revision!r} != "
                    f"{resolved_revision!r}"
                )
            doc = item
        elif isinstance(item, Mapping):
            assert_no_forbidden_keys(item, context=f"corpus_record[{idx}]")
            cid = item.get("corpus_id", resolved_corpus_id)
            rev = item.get("source_revision", resolved_revision)
            if not isinstance(cid, str) or not cid.strip():
                raise CorpusValidationError(f"record {idx} missing corpus_id")
            if not isinstance(rev, str) or not rev.strip():
                raise CorpusValidationError(f"record {idx} missing source_revision")
            if resolved_corpus_id is None:
                resolved_corpus_id = cid
            if resolved_revision is None:
                resolved_revision = rev
            if cid != resolved_corpus_id or rev != resolved_revision:
                raise CorpusValidationError(
                    f"record {idx} corpus/revision mismatch: ({cid}, {rev}) vs "
                    f"({resolved_corpus_id}, {resolved_revision})"
                )
            doc_id = item.get("doc_id")
            title = item.get("title", "")
            text = item.get("text")
            metadata = item.get("metadata", {})
            if not isinstance(doc_id, str) or not doc_id.strip():
                raise CorpusValidationError(f"record {idx} missing valid doc_id")
            if not isinstance(title, str):
                raise CorpusValidationError(f"record {idx} title must be a string")
            if not isinstance(text, str) or not text.strip():
                raise CorpusValidationError(f"record {idx} missing non-empty text")
            if not isinstance(metadata, Mapping):
                raise CorpusValidationError(f"record {idx} metadata must be a mapping")
            computed = compute_document_digest(
                corpus_id=cid,
                source_revision=rev,
                doc_id=doc_id,
                title=title,
                text=text,
            )
            supplied = item.get("doc_digest")
            if supplied is not None:
                if not isinstance(supplied, str) or not supplied:
                    raise CorpusIntegrityError(
                        f"document {doc_id!r} has invalid doc_digest"
                    )
                if verify_digests and supplied != computed:
                    raise CorpusIntegrityError(
                        f"document {doc_id!r} digest mismatch: expected {computed}, "
                        f"got {supplied}"
                    )
            digest = supplied if supplied is not None else computed
            doc = CorpusDocument(
                corpus_id=cid,
                source_revision=rev,
                doc_id=doc_id,
                title=title,
                text=text,
                metadata=metadata,
                doc_digest=digest,
            )
        else:
            raise CorpusValidationError(
                f"record {idx} has unsupported type {type(item).__name__}"
            )

        if doc.doc_id in seen_doc_ids:
            raise CorpusValidationError(f"duplicate doc_id {doc.doc_id!r}")
        seen_doc_ids.add(doc.doc_id)
        docs.append(doc)

    if not docs or resolved_corpus_id is None or resolved_revision is None:
        raise CorpusValidationError("corpus must contain at least one document")

    sorted_docs = tuple(sorted(docs, key=lambda d: d.doc_id))
    corpus_digest = compute_corpus_digest(
        corpus_id=resolved_corpus_id,
        source_revision=resolved_revision,
        documents=sorted_docs,
    )
    return CorpusCollection(
        corpus_id=resolved_corpus_id,
        source_revision=resolved_revision,
        documents=sorted_docs,
        corpus_digest=corpus_digest,
        is_synthetic=is_synthetic,
    )


def load_corpus_jsonl(
    path: Path | str,
    *,
    corpus_id: str | None = None,
    source_revision: str | None = None,
    expected_corpus_digest: str | None = None,
    manifest_path: Path | str | None = None,
    verify_digests: bool = True,
    is_synthetic: bool = True,
) -> CorpusCollection:
    """Ingest a JSONL corpus file after passing Phase 3B path-leakage checks."""
    authorized = assert_authorized_path(path, context="corpus JSONL")
    if not authorized.is_file():
        raise CorpusValidationError(f"missing corpus JSONL file: {authorized}")
    manifest_expected_digest = expected_corpus_digest
    resolved_cid = corpus_id
    resolved_rev = source_revision
    if manifest_path is not None:
        auth_manifest = assert_authorized_path(
            manifest_path, context="corpus manifest"
        )
        if not auth_manifest.is_file():
            raise CorpusValidationError(
                f"missing corpus manifest file: {auth_manifest}"
            )
        try:
            manifest = json.loads(auth_manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CorpusValidationError(
                f"invalid corpus manifest JSON in {auth_manifest}: {exc}"
            ) from exc
        if not isinstance(manifest, dict):
            raise CorpusValidationError("corpus manifest must be a JSON object")
        assert_no_forbidden_keys(manifest, context="corpus_manifest")
        if resolved_cid is None and "corpus_id" in manifest:
            resolved_cid = str(manifest["corpus_id"])
        if resolved_rev is None and "source_revision" in manifest:
            resolved_rev = str(manifest["source_revision"])
        if "corpus_digest" in manifest and manifest_expected_digest is None:
            manifest_expected_digest = str(manifest["corpus_digest"])

    records: list[dict[str, Any]] = []
    with authorized.open("r", encoding="utf-8", newline="\n") as handle:
        for line_no, raw in enumerate(handle, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise CorpusValidationError(
                    f"invalid JSON in {authorized}:{line_no}: {exc}"
                ) from exc
            if not isinstance(parsed, dict):
                raise CorpusValidationError(
                    f"line {line_no} in {authorized} is not a JSON object"
                )
            records.append(parsed)
    collection = ingest_corpus_records(
        records,
        corpus_id=resolved_cid,
        source_revision=resolved_rev,
        verify_digests=verify_digests,
        is_synthetic=is_synthetic,
    )
    if (
        manifest_expected_digest is not None
        and collection.corpus_digest != manifest_expected_digest
    ):
        raise CorpusIntegrityError(
            f"corpus digest mismatch: expected {manifest_expected_digest}, "
            f"got {collection.corpus_digest}"
        )
    return collection
