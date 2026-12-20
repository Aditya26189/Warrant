"""Leakage barriers, path guards, integrity exceptions, and provenance capture."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess
from typing import Any, Mapping


class RetrievalError(RuntimeError):
    """Base error for Phase 3B deterministic retrieval failures."""


class UnauthorizedInputError(RetrievalError):
    """Raised when protected, label, answer, or test inputs are supplied."""


class CorpusValidationError(RetrievalError):
    """Raised when corpus documents violate schema or identity invariants."""


class CorpusIntegrityError(RetrievalError):
    """Raised when a document or corpus cryptographic digest fails checks."""


class IndexIntegrityError(RetrievalError):
    """Raised when serialized index manifests or files fail digest verification."""


class CandidateBindingError(RetrievalError):
    """Raised when downstream scores fail passage-identity binding checks."""


class Phase3BError(RetrievalError):
    """Raised when Phase 3B output/verification preconditions are violated."""


FORBIDDEN_INPUT_KEYS: frozenset[str] = frozenset(
    {
        "answer",
        "answer_aliases",
        "answers",
        "alias",
        "aliases",
        "b4",
        "c0_metrics",
        "c2_metrics",
        "cat0",
        "cat1",
        "cluster_representative_eval",
        "correct",
        "evaluation_outcomes",
        "gold_answer",
        "gold_answers",
        "incorrect",
        "label",
        "labels",
        "normalized_aliases",
        "outcome",
        "outcome_category_breakdown",
        "paired_bootstrap",
        "probe_score",
        "probe_scores",
        "protected",
        "s0",
        "s1",
        "score_logits",
        "score_probs",
        "transitions",
        "y",
        "y0",
        "y1",
    }
)

FORBIDDEN_KEY_SUBSTRINGS: tuple[str, ...] = (
    "gold_answer",
    "answer_alias",
    "probe_score",
    "graded_decision",
    "eval_outcome",
    "protected_record",
)

FORBIDDEN_PATH_TOKENS: tuple[str, ...] = (
    "eval_test",
    "eval_calibration",
    "pooled_chunks",
    "graded_decisions",
    "generations.jsonl",
    "blind_adjudication",
    "artifacts_smoke",
    "experiments/context_transfer/",
    "experiments/context_transfer_mistral/",
    "/b4",
    "\\b4",
    "b4_",
    "_b4",
    "protected",
)


def utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(payload: bytes) -> str:
    """Compute hex SHA-256 of raw bytes."""
    return hashlib.sha256(payload).hexdigest()


def sha256_text(text: str) -> str:
    """Compute hex SHA-256 of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path | str) -> str:
    """Stream-hash file contents without loading large files whole."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_dumps(payload: Any) -> str:
    """Serialize payload deterministically with sorted keys and LF formatting."""
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _check_key_name(key: str, *, context: str) -> None:
    lowered = key.strip().lower()
    if lowered in FORBIDDEN_INPUT_KEYS:
        raise UnauthorizedInputError(
            f"forbidden key {key!r} detected in {context}: retrieval must remain "
            "isolated from answers, labels, probe scores, outcomes, and B4"
        )
    for token in FORBIDDEN_KEY_SUBSTRINGS:
        if token in lowered:
            raise UnauthorizedInputError(
                f"forbidden key pattern {token!r} ({key!r}) detected in {context}"
            )


def assert_no_forbidden_keys(obj: Any, *, context: str) -> None:
    """Recursively reject forbidden answer/label/score/B4 keys in input dicts."""
    if isinstance(obj, Mapping):
        for raw_key, value in obj.items():
            if not isinstance(raw_key, str):
                raise CorpusValidationError(
                    f"mapping keys must be strings in {context}, got {type(raw_key)}"
                )
            _check_key_name(raw_key, context=context)
            assert_no_forbidden_keys(value, context=f"{context}.{raw_key}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_forbidden_keys(item, context=f"{context}[{idx}]")


def assert_authorized_path(path: Path | str, *, context: str = "input path") -> Path:
    """Reject paths pointing to historical test/cal, B4, or protected files."""
    resolved = Path(path).resolve()
    norm = resolved.as_posix().lower()
    for token in FORBIDDEN_PATH_TOKENS:
        if token.lower().replace("\\", "/") in norm:
            raise UnauthorizedInputError(
                f"unauthorized {context} rejected by Phase 3B leakage guard: {resolved}"
            )
    return resolved


def validate_query_input(query: Any) -> tuple[str | None, str]:
    """Accept only plain string queries or clean (question_id, question_text)."""
    if isinstance(query, str):
        return None, query
    if isinstance(query, Mapping):
        assert_no_forbidden_keys(query, context="query")
        allowed = {"question_id", "question_text", "question"}
        extra = sorted(set(query) - allowed)
        if extra:
            raise UnauthorizedInputError(
                f"query mapping contains unexpected fields {extra}; only "
                f"{sorted(allowed)} are permitted"
            )
        qid = query.get("question_id")
        if qid is not None and (not isinstance(qid, str) or not qid.strip()):
            raise CorpusValidationError("question_id must be a non-empty string")
        text = query.get("question_text", query.get("question"))
        if not isinstance(text, str):
            raise CorpusValidationError("query text must be a string")
        return qid, text
    if hasattr(query, "question_text") and hasattr(query, "question_id"):
        attrs = set(vars(query)) if hasattr(query, "__dict__") else set()
        for attr in attrs:
            _check_key_name(attr, context="query_object")
        qid = getattr(query, "question_id")
        text = getattr(query, "question_text")
        if not isinstance(qid, str) or not qid.strip():
            raise CorpusValidationError("question_id must be a non-empty string")
        if not isinstance(text, str):
            raise CorpusValidationError("question_text must be a string")
        return qid, text
    raise UnauthorizedInputError(
        f"unsupported query object type {type(query).__name__}; pass str or clean query"
    )


def _git(repo: Path, *args: str) -> tuple[int, str, str]:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def package_file_hashes(repo_root: Path, package_rel: str) -> dict[str, Any]:
    """Compute sorted SHA-256 digests and sizes for every Python file in package."""
    pkg = repo_root / package_rel
    rows: dict[str, Any] = {}
    for path in sorted(pkg.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rows[path.relative_to(repo_root).as_posix()] = {
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
    return rows


def capture_environment() -> dict[str, str]:
    """Record installed versions of dependencies without loading heavy ML stacks."""
    versions: dict[str, str] = {}
    for pkg in ("numpy", "scipy", "PyYAML", "pytest", "ruff", "psutil"):
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = "NOT_INSTALLED"
    versions["python"] = platform.python_version()
    versions["platform"] = platform.platform()
    return versions


def capture_source_provenance(
    repo_root: Path, package_rel: str
) -> dict[str, Any]:
    """Capture git revision and package file hashes for Phase 3B manifests."""
    repo = repo_root.resolve()
    c_code, commit, _ = _git(repo, "rev-parse", "HEAD")
    b_code, branch, _ = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    s_code, status_text, _ = _git(repo, "status", "--porcelain")
    p_code, pkg_status, _ = _git(repo, "status", "--porcelain", "--", package_rel)
    return {
        "git_commit": commit if c_code == 0 else "UNAVAILABLE",
        "git_branch": branch if b_code == 0 else "UNAVAILABLE",
        "git_status_available": s_code == 0,
        "git_worktree_dirty": bool(status_text),
        "package_path": package_rel,
        "package_git_status": pkg_status.splitlines() if p_code == 0 else [],
        "package_source_clean": p_code == 0 and not pkg_status,
        "package_file_sha256": package_file_hashes(repo, package_rel),
    }
