"""Dataset preparation, historical-overlap exclusion, and cluster-safe splitting.

Covers pipeline stages 1 & 2:
- Exact reconstruction of Round 1 (3,000 items) and Round 2 (2,400 items) exclusions.
- Union exclusion under question_id, Round 1 normalizer, and Round 2 normalise_question.
- Near-duplicate question detection (inverted-index token Jaccard) and shared-answer
  entity grouping so all linked variants remain inside a single partition.
- Deterministic split manifest generation keeping final test IDs sealed until Phase 9.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import string
from typing import Any, Sequence

import numpy as np

from controlplane.validation.evalsets import normalise_question as r2_normalise_question

__all__ = [
    "CleanItem",
    "HistoricalExclusionIndex",
    "PartitionSpec",
    "assign_cluster_safe_splits",
    "build_clean_triviaqa_pool",
    "compute_item_clusters",
    "load_historical_exclusions",
    "r1_normalise_question",
    "r2_normalise_question",
    "select_cluster_representative_indices",
]

_R1_PUNCT_TABLE = str.maketrans("", "", string.punctuation)
_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "is",
        "was",
        "were",
        "are",
        "be",
        "which",
        "who",
        "what",
        "when",
        "where",
        "how",
        "why",
        "name",
        "and",
        "or",
        "by",
        "with",
        "from",
        "that",
        "this",
        "as",
        "it",
        "his",
        "her",
        "their",
        "its",
    }
)


def r1_normalise_question(text: str) -> str:
    """Reproduce Round 1 ``round1/src/data.py::normalize_question`` exactly."""
    return " ".join(text.lower().translate(_R1_PUNCT_TABLE).split())


@dataclass(frozen=True)
class HistoricalExclusionIndex:
    round1_count: int
    round2_count: int
    overlap_r1_r2: int
    excluded_qids: frozenset[str]
    excluded_r1_norms: frozenset[str]
    excluded_r2_norms: frozenset[str]
    canary_subset_verified: bool
    t960_same_qids_verified: bool

    def contains(self, question_id: str, question_text: str) -> bool:
        if question_id in self.excluded_qids:
            return True
        if r1_normalise_question(question_text) in self.excluded_r1_norms:
            return True
        if r2_normalise_question(question_text) in self.excluded_r2_norms:
            return True
        return False


@dataclass(frozen=True)
class CleanItem:
    question_id: str
    question: str
    r1_norm: str
    r2_norm: str
    aliases: tuple[str, ...]
    normalized_aliases: tuple[str, ...]
    primary_answer: str
    primary_answer_norm: str
    source_split: str
    question_source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PartitionSpec:
    name: str
    size: int


def load_historical_exclusions(
    repo_root: Path,
    *,
    dataset_rows: tuple[list[str], list[str], list[dict[str, Any]]] | None = None,
) -> HistoricalExclusionIndex:
    """Reconstruct Round 1 (3,000) and load Round 2 (2,400) TriviaQA exclusions."""
    r2_path = repo_root / "evalsets" / "triviaqa-600.json"
    t960_path = repo_root / "evalsets" / "triviaqa-2400-t960.json"
    canary_path = repo_root / "evalsets" / "canary-20-triviaqa.json"

    r2_data = json.loads(r2_path.read_text(encoding="utf-8"))
    t960_data = json.loads(t960_path.read_text(encoding="utf-8"))
    canary_data = json.loads(canary_path.read_text(encoding="utf-8"))

    r2_qids = {it["question_id"] for it in r2_data["items"]}
    t960_qids = {it["question_id"] for it in t960_data["items"]}
    canary_qids = {it["question_id"] for it in canary_data["items"]}

    canary_ok = canary_qids.issubset(r2_qids)
    t960_ok = t960_qids == r2_qids

    r2_r1norms = {r1_normalise_question(it["prompt"]) for it in r2_data["items"]}
    r2_r2norms = {r2_normalise_question(it["prompt"]) for it in r2_data["items"]}

    if dataset_rows is None:
        from datasets import load_dataset

        ds = load_dataset("mandarjoshi/trivia_qa", "rc.nocontext", split="validation")
        tbl = ds.data
        qids = tbl["question_id"].to_pylist()
        questions = tbl["question"].to_pylist()
        answers = tbl["answer"].to_pylist()
    else:
        qids, questions, answers = dataset_rows

    # Reconstruct round1/src/data.py deterministic selection (seed=1729, all validation)
    seen_r1: set[str] = set()
    r1_pool: list[tuple[str, str, str]] = []
    for qid, q, ans in zip(qids, questions, answers, strict=True):
        aliases = (ans or {}).get("aliases") or []
        if not aliases:
            continue
        qn = r1_normalise_question(q)
        if qn in seen_r1:
            continue
        seen_r1.add(qn)
        r1_pool.append((qid, q, qn))

    if len(r1_pool) < 3000:
        raise RuntimeError(
            f"Expected >= 3000 deduplicated validation rows for Round 1 replay, got {len(r1_pool)}"
        )
    rng = np.random.RandomState(1729)
    perm = rng.permutation(len(r1_pool))[:3000]
    r1_selected = [r1_pool[i] for i in perm]
    r1_qids = {row[0] for row in r1_selected}
    r1_r1norms = {row[2] for row in r1_selected}
    r1_r2norms = {r2_normalise_question(row[1]) for row in r1_selected}

    # Include any round1 explicit question IDs if Canary ever held any out-of-set items
    extra_qids = r2_qids | t960_qids | canary_qids
    excl_qids = frozenset(r1_qids | extra_qids)
    excl_r1norms = frozenset(r1_r1norms | r2_r1norms)
    excl_r2norms = frozenset(r1_r2norms | r2_r2norms)

    return HistoricalExclusionIndex(
        round1_count=len(r1_qids),
        round2_count=len(r2_qids),
        overlap_r1_r2=len(r1_qids & r2_qids),
        excluded_qids=excl_qids,
        excluded_r1_norms=excl_r1norms,
        excluded_r2_norms=excl_r2norms,
        canary_subset_verified=canary_ok,
        t960_same_qids_verified=t960_ok,
    )


def _norm_answer_str(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def build_clean_triviaqa_pool(
    exclusions: HistoricalExclusionIndex,
    *,
    dataset_name: str = "mandarjoshi/trivia_qa",
    dataset_config: str = "rc.nocontext",
    split: str = "validation",
    dataset_rows: tuple[list[str], list[str], list[dict[str, Any]], list[str]] | None = None,
) -> tuple[list[CleanItem], dict[str, int]]:
    """Extract clean non-overlapping TriviaQA items with audit counters."""
    if split == "test":
        raise ValueError("TriviaQA 'test' split has no public answers and is invalid")

    if dataset_rows is None:
        from datasets import load_dataset

        ds = load_dataset(dataset_name, dataset_config, split=split)
        tbl = ds.data
        qids = tbl["question_id"].to_pylist()
        questions = tbl["question"].to_pylist()
        answers = tbl["answer"].to_pylist()
        q_sources = (
            tbl["question_source"].to_pylist()
            if "question_source" in tbl.column_names
            else [""] * len(qids)
        )
    else:
        qids, questions, answers, q_sources = dataset_rows

    stats = {
        "raw_rows": len(qids),
        "dropped_missing_aliases": 0,
        "dropped_historical_overlap": 0,
        "dropped_internal_duplicate": 0,
        "clean_items": 0,
    }

    seen_r1: set[str] = set()
    seen_r2: set[str] = set()
    seen_qids: set[str] = set()
    clean: list[CleanItem] = []

    for qid, q, ans, qsrc in zip(qids, questions, answers, q_sources, strict=True):
        ans_dict = ans or {}
        raw_aliases = [str(a).strip() for a in (ans_dict.get("aliases") or []) if str(a).strip()]
        primary_val = str(ans_dict.get("value") or "").strip()
        if primary_val and primary_val not in raw_aliases:
            raw_aliases.insert(0, primary_val)
        if not raw_aliases or primary_val == "<unk>":
            stats["dropped_missing_aliases"] += 1
            continue

        if exclusions.contains(qid, q):
            stats["dropped_historical_overlap"] += 1
            continue

        n1 = r1_normalise_question(q)
        n2 = r2_normalise_question(q)
        if qid in seen_qids or n1 in seen_r1 or n2 in seen_r2:
            stats["dropped_internal_duplicate"] += 1
            continue

        seen_qids.add(qid)
        seen_r1.add(n1)
        seen_r2.add(n2)

        norm_aliases = tuple(
            dict.fromkeys(
                [_norm_answer_str(a) for a in raw_aliases if _norm_answer_str(a)]
            )
        )
        prim = primary_val if primary_val else raw_aliases[0]
        clean.append(
            CleanItem(
                question_id=qid,
                question=q,
                r1_norm=n1,
                r2_norm=n2,
                aliases=tuple(raw_aliases),
                normalized_aliases=norm_aliases,
                primary_answer=prim,
                primary_answer_norm=_norm_answer_str(prim),
                source_split=split,
                question_source=str(qsrc or ""),
            )
        )

    stats["clean_items"] = len(clean)
    return clean, stats


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def _content_tokens(text: str) -> frozenset[str]:
    toks = [t for t in r2_normalise_question(text).split() if t not in _STOPWORDS]
    return frozenset(toks)


def compute_item_clusters(
    items: list[CleanItem],
    *,
    near_dup_jaccard_threshold: float = 0.85,
) -> tuple[list[str], dict[str, int]]:
    """Group near-duplicate questions and shared primary-answer entities into clusters.

    All items inside a connected cluster stay in a single partition so entity-linked
    or templated questions cannot straddle train/dev/cal/test boundaries.
    """
    n = len(items)
    uf = _UnionFind(n)

    # 1. Link items sharing the exact same normalized primary answer (entity cluster)
    by_answer: dict[str, list[int]] = defaultdict(list)
    for idx, it in enumerate(items):
        if it.primary_answer_norm:
            by_answer[it.primary_answer_norm].append(idx)
    entity_edges = 0
    for idxs in by_answer.values():
        if len(idxs) > 1:
            base = idxs[0]
            for other in idxs[1:]:
                uf.union(base, other)
                entity_edges += 1

    # 2. Link near-duplicate / templated questions using token-set Jaccard over
    # candidate pairs sharing >= 2 non-stopword content tokens.
    tok_sets = [_content_tokens(it.question) for it in items]
    inverted: dict[str, list[int]] = defaultdict(list)
    for idx, toks in enumerate(tok_sets):
        for tok in toks:
            inverted[tok].append(idx)

    near_dup_edges = 0
    for idx, toks in enumerate(tok_sets):
        if len(toks) < 3:
            continue
        overlap_counts: dict[int, int] = defaultdict(int)
        for tok in toks:
            postings = inverted[tok]
            if len(postings) > 250:
                continue  # skip very common content nouns to bound quadratic pairs
            for cand in postings:
                if cand > idx:
                    overlap_counts[cand] += 1
        for cand, inter in overlap_counts.items():
            if inter < 3:
                continue
            union_sz = len(toks) + len(tok_sets[cand]) - inter
            if union_sz > 0 and (inter / union_sz) >= near_dup_jaccard_threshold:
                uf.union(idx, cand)
                near_dup_edges += 1

    roots = [uf.find(i) for i in range(n)]
    cluster_ids = [f"cl_{r:05d}" for r in roots]
    sizes: dict[int, int] = defaultdict(int)
    for r in roots:
        sizes[r] += 1
    multi_clusters = sum(1 for sz in sizes.values() if sz > 1)
    max_cluster_size = max(sizes.values(), default=0)

    diag = {
        "n_items": n,
        "n_clusters": len(sizes),
        "n_multi_item_clusters": multi_clusters,
        "max_cluster_size": max_cluster_size,
        "entity_links": entity_edges,
        "near_dup_links": near_dup_edges,
    }
    return cluster_ids, diag


def assign_cluster_safe_splits(
    items: list[CleanItem],
    cluster_ids: list[str],
    specs: list[PartitionSpec],
    *,
    seed: int = 1729,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Assign items into disjoint cluster-preserving splits with deterministic seed."""
    if len(items) != len(cluster_ids):
        raise ValueError("items and cluster_ids must match in length")

    total_needed = sum(s.size for s in specs)
    if total_needed > len(items):
        raise ValueError(
            f"Requested {total_needed} items across splits, only {len(items)} available"
        )

    # Sort items deterministically by question_id before permuting clusters so order
    # never depends on input traversal order.
    indexed = sorted(
        zip(items, cluster_ids, strict=True),
        key=lambda pair: pair[0].question_id,
    )
    clusters: dict[str, list[tuple[CleanItem, str]]] = defaultdict(list)
    for item, cid in indexed:
        clusters[cid].append((item, cid))

    ordered_cids = sorted(clusters.keys())
    rng = np.random.RandomState(seed)
    perm_idx = rng.permutation(len(ordered_cids))
    shuffled_cids = [ordered_cids[i] for i in perm_idx]

    # Allocate whole clusters deterministically to exact target partition sizes.
    remaining_cids = list(shuffled_cids)
    assigned: dict[str, list[dict[str, Any]]] = {s.name: [] for s in specs}
    for spec in specs:
        while len(assigned[spec.name]) < spec.size:
            need = spec.size - len(assigned[spec.name])
            pick_idx = next(
                (i for i, cid in enumerate(remaining_cids) if len(clusters[cid]) <= need),
                None,
            )
            if pick_idx is None:
                raise RuntimeError(
                    f"Cannot hit exact cluster-safe size {spec.size} for split '{spec.name}'"
                )
            cid = remaining_cids.pop(pick_idx)
            for it, c in clusters[cid]:
                row = it.to_dict()
                row["cluster_id"] = c
                row["partition"] = spec.name
                assigned[spec.name].append(row)

    # Assert strict disjointness on QID, both norms, and cluster ID
    seen_qids: set[str] = set()
    seen_cids: set[str] = set()
    for s in specs:
        part_qids = {r["question_id"] for r in assigned[s.name]}
        part_cids = {r["cluster_id"] for r in assigned[s.name]}
        if seen_qids & part_qids:
            raise AssertionError(f"QID overlap detected into {s.name}")
        if seen_cids & part_cids:
            raise AssertionError(f"Cluster overlap detected into {s.name}")
        seen_qids |= part_qids
        seen_cids |= part_cids

    manifest_hash = hashlib.sha256(
        json.dumps(
            {s.name: [r["question_id"] for r in assigned[s.name]] for s in specs},
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    meta = {
        "seed": seed,
        "split_sizes": {s.name: len(assigned[s.name]) for s in specs},
        "total_assigned": len(seen_qids),
        "total_clusters_used": len(seen_cids),
        "remaining_unused_clean": len(items) - len(seen_qids),
        "split_manifest_sha256": manifest_hash,
    }
    return assigned, meta


def select_cluster_representative_indices(
    question_ids: Sequence[str],
    cluster_ids: Sequence[str],
) -> list[int]:
    """Select exactly one deterministic, outcome-blind representative index per cluster.

    Ranks members within each cluster by SHA-256(question_id) so selection never depends
    on answers, probe scores, or dataset arrival order.
    """
    if len(question_ids) != len(cluster_ids):
        raise ValueError("question_ids and cluster_ids must match in length")
    best_by_cluster: dict[str, tuple[str, int]] = {}
    for idx, (qid, cid) in enumerate(zip(question_ids, cluster_ids, strict=True)):
        digest = hashlib.sha256(str(qid).encode("utf-8")).hexdigest()
        prev = best_by_cluster.get(str(cid))
        if prev is None or digest < prev[0]:
            best_by_cluster[str(cid)] = (digest, idx)
    return sorted(v[1] for v in best_by_cluster.values())
