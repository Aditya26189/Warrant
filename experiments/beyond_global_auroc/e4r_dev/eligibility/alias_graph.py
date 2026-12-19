"""Deterministic union-find graph for entity, alias, and near-duplicate links."""

from __future__ import annotations

from collections import defaultdict
import hashlib
from typing import Iterable, Sequence

from .normalization import (
    AmbiguityCatalog,
    normalized_alias_values,
    normalized_primary_values,
)
from .schema import ResidualEdge, ScreeningItem

EDGE_HISTORICAL_CLUSTER = "historical_cluster"
EDGE_PRIMARY_ANSWER = "primary_answer"
EDGE_ALIAS_EQUIVALENCE = "alias_equivalence"
EDGE_AMBIGUOUS_ALIAS = "ambiguous_alias_overlap"
EDGE_NEAR_DUPLICATE = "near_duplicate"

EDGE_TYPES = (
    EDGE_HISTORICAL_CLUSTER,
    EDGE_PRIMARY_ANSWER,
    EDGE_ALIAS_EQUIVALENCE,
    EDGE_AMBIGUOUS_ALIAS,
    EDGE_NEAR_DUPLICATE,
)

_BASE_EDGE_TYPES = (
    EDGE_HISTORICAL_CLUSTER,
    EDGE_PRIMARY_ANSWER,
    EDGE_ALIAS_EQUIVALENCE,
    EDGE_AMBIGUOUS_ALIAS,
)


class DeterministicUnionFind:
    """Union-find whose roots are always the smallest member index."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, node: int) -> int:
        root = node
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[node] != node:
            parent = self._parent[node]
            self._parent[node] = root
            node = parent
        return root

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if left_root < right_root:
            self._parent[right_root] = left_root
        else:
            self._parent[left_root] = right_root


def component_members(size: int, edges: Iterable[ResidualEdge]) -> list[tuple[int, ...]]:
    union_find = DeterministicUnionFind(size)
    for edge in edges:
        union_find.union(edge.left_index, edge.right_index)
    grouped: dict[int, list[int]] = defaultdict(list)
    for index in range(size):
        grouped[union_find.find(index)].append(index)
    return sorted(
        (tuple(members) for members in grouped.values()),
        key=lambda members: (members[0], len(members)),
    )


def active_component_members(
    size: int,
    edges: Iterable[ResidualEdge],
    active: Sequence[bool],
) -> list[tuple[int, ...]]:
    """Return connected components restricted to currently active nodes."""
    restricted_edges = [
        edge
        for edge in edges
        if active[edge.left_index] and active[edge.right_index]
    ]
    union_find = DeterministicUnionFind(size)
    for edge in restricted_edges:
        union_find.union(edge.left_index, edge.right_index)
    grouped: dict[int, list[int]] = defaultdict(list)
    for index, is_active in enumerate(active):
        if is_active:
            grouped[union_find.find(index)].append(index)
    return sorted(
        (tuple(members) for members in grouped.values()),
        key=lambda members: (members[0], len(members)),
    )


def component_size_summary(components: Sequence[tuple[int, ...]]) -> dict[str, object]:
    sizes = sorted((len(component) for component in components), reverse=True)
    if not sizes:
        return {
            "component_count": 0,
            "question_count": 0,
            "largest_component": 0,
            "multi_question_components": 0,
            "singleton_components": 0,
            "size_histogram": {},
            "top_10_sizes": [],
        }
    histogram: dict[str, int] = {}
    for size in sizes:
        key = str(size)
        histogram[key] = histogram.get(key, 0) + 1
    return {
        "component_count": len(components),
        "question_count": sum(sizes),
        "largest_component": sizes[0],
        "multi_question_components": sum(1 for size in sizes if size > 1),
        "singleton_components": sum(1 for size in sizes if size == 1),
        "size_histogram": dict(sorted(histogram.items(), key=lambda row: int(row[0]))),
        "top_10_sizes": sizes[:10],
    }


def _star_edges(
    group: list[int], edge_type: str
) -> list[ResidualEdge]:
    ordered = sorted(group)
    if len(ordered) < 2:
        return []
    anchor = ordered[0]
    return [
        ResidualEdge(
            left_index=anchor,
            right_index=other,
            edge_type=edge_type,
        )
        for other in ordered[1:]
    ]


def _deduplicate_edges(edges: Iterable[ResidualEdge]) -> tuple[ResidualEdge, ...]:
    unique: dict[tuple[int, int, str], ResidualEdge] = {}
    for edge in edges:
        left, right = sorted((edge.left_index, edge.right_index))
        key = (left, right, edge.edge_type)
        if key not in unique:
            unique[key] = ResidualEdge(
                left_index=left,
                right_index=right,
                edge_type=edge.edge_type,
                token_jaccard=edge.token_jaccard,
                char_jaccard=edge.char_jaccard,
            )
    return tuple(unique[key] for key in sorted(unique))


def build_base_edges(
    residual: Sequence[ScreeningItem],
    catalog: AmbiguityCatalog,
    *,
    strict_broad: bool,
) -> tuple[tuple[ResidualEdge, ...], dict[str, object]]:
    """Build entity, historical-cluster, and alias edges before near-dup links."""
    edges: list[ResidualEdge] = []
    cluster_groups: dict[str, list[int]] = defaultdict(list)
    primary_groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    surface_occurrences: dict[tuple[str, str], list[tuple[int, bool]]] = defaultdict(list)
    alias_pair_links = 0
    ambiguous_alias_pair_links = 0
    alias_surfaces_multi = 0
    ambiguous_alias_surfaces_multi = 0
    shared_alias_surfaces: set[str] = set()
    alias_pair_links_by_variant: dict[str, int] = defaultdict(int)
    alias_surfaces_by_variant: dict[str, int] = defaultdict(int)
    ambiguous_alias_surfaces_by_variant: dict[str, int] = defaultdict(int)
    for index, item in enumerate(residual):
        cluster_groups[item.historical_cluster_id].append(index)
        primary_values = normalized_primary_values(item)
        for variant, value in primary_values.items():
            if value:
                primary_groups[(variant, value)].append(index)
                surface_occurrences[(variant, value)].append((index, True))
        alias_values = normalized_alias_values(item)
        for variant, values in alias_values.items():
            for value in values:
                if value:
                    surface_occurrences[(variant, value)].append((index, False))
    for members in cluster_groups.values():
        edges.extend(_star_edges(members, EDGE_HISTORICAL_CLUSTER))
    primary_edge_pairs: set[tuple[int, int]] = set()
    for members in primary_groups.values():
        ordered = sorted(set(members))
        star = _star_edges(ordered, EDGE_PRIMARY_ANSWER)
        edges.extend(star)
        for edge in star:
            primary_edge_pairs.add((edge.left_index, edge.right_index))
    for (variant, surface), occurrences in sorted(surface_occurrences.items()):
        indices = sorted({index for index, _ in occurrences})
        if len(indices) < 2:
            continue
        alias_members = {index for index, is_primary in occurrences if not is_primary}
        if not alias_members:
            continue
        shared_alias_surfaces.add(surface)
        pair_count = len(alias_members) * (len(indices) - len(alias_members))
        alias_members_ordered = sorted(alias_members)
        pair_count += len(alias_members_ordered) * (len(alias_members_ordered) - 1) // 2
        alias_pair_links += pair_count
        alias_surfaces_multi += 1
        alias_pair_links_by_variant[variant] += pair_count
        alias_surfaces_by_variant[variant] += 1
        is_ambiguous = catalog.is_ambiguous(surface, strict=strict_broad)
        edge_type = (
            EDGE_AMBIGUOUS_ALIAS if is_ambiguous else EDGE_ALIAS_EQUIVALENCE
        )
        if is_ambiguous:
            ambiguous_alias_pair_links += pair_count
            ambiguous_alias_surfaces_multi += 1
            ambiguous_alias_surfaces_by_variant[variant] += 1
        edges.extend(_star_edges(indices, edge_type))
    deduplicated = _deduplicate_edges(edges)
    edge_counts = {
        edge_type: sum(1 for edge in deduplicated if edge.edge_type == edge_type)
        for edge_type in _BASE_EDGE_TYPES
    }
    diagnostics: dict[str, object] = {
        "edge_counts": edge_counts,
        "historical_clusters_with_multiple_residual_items": sum(
            1 for members in cluster_groups.values() if len(members) > 1
        ),
        "historical_cluster_union_edges": sum(
            1 for edge in deduplicated if edge.edge_type == EDGE_HISTORICAL_CLUSTER
        ),
        "primary_answer_groups_multi": sum(
            1 for members in primary_groups.values() if len(set(members)) > 1
        ),
        "shared_alias_normalized_surfaces": len(shared_alias_surfaces),
        "shared_alias_surface_group_links": alias_pair_links,
        "shared_alias_surface_group_links_by_variant": {
            variant: int(alias_pair_links_by_variant.get(variant, 0))
            for variant in ("historical", "conservative")
        },
        "shared_alias_surfaces_by_variant": {
            variant: int(alias_surfaces_by_variant.get(variant, 0))
            for variant in ("historical", "conservative")
        },
        "ambiguous_alias_surface_groups": alias_surfaces_multi,
        "ambiguous_alias_surfaces_broad": ambiguous_alias_surfaces_multi,
        "ambiguous_alias_surfaces_by_variant": {
            variant: int(ambiguous_alias_surfaces_by_variant.get(variant, 0))
            for variant in ("historical", "conservative")
        },
        "ambiguous_alias_pair_links": ambiguous_alias_pair_links,
        "primary_pair_links_also_shared_alias": sum(
            1
            for edge in deduplicated
            if edge.edge_type
            in {EDGE_ALIAS_EQUIVALENCE, EDGE_AMBIGUOUS_ALIAS}
            and (edge.left_index, edge.right_index) in primary_edge_pairs
        ),
    }
    return deduplicated, diagnostics


def add_near_duplicate_edges(
    base_edges: Sequence[ResidualEdge],
    near_links: Sequence[object],
) -> tuple[tuple[ResidualEdge, ...], dict[str, object]]:
    """Append exact near-duplicate edges while preserving existing edges."""
    combined = list(base_edges)
    added = 0
    for link in near_links:
        combined.append(
            ResidualEdge(
                left_index=int(getattr(link, "left_index")),
                right_index=int(getattr(link, "right_index")),
                edge_type=EDGE_NEAR_DUPLICATE,
                token_jaccard=float(getattr(link, "token_jaccard")),
                char_jaccard=float(getattr(link, "char_jaccard")),
            )
        )
        added += 1
    deduplicated = _deduplicate_edges(combined)
    return deduplicated, {
        "near_duplicate_edges_added": added,
        "total_edges": len(deduplicated),
        "edge_counts": {
            edge_type: sum(1 for edge in deduplicated if edge.edge_type == edge_type)
            for edge_type in EDGE_TYPES
        },
    }


def canonical_component_labels(
    components: Sequence[tuple[int, ...]],
    residual: Sequence[ScreeningItem],
) -> list[tuple[str, tuple[int, ...]]]:
    """Give each component an opaque deterministic hash label from sorted QIDs."""
    labelled: list[tuple[str, tuple[int, ...]]] = []
    for members in components:
        ordered_members = tuple(sorted(members))
        question_ids = sorted(residual[index].question_id for index in ordered_members)
        digest = hashlib.sha256(
            "\n".join(question_ids).encode("utf-8")
        ).hexdigest()[:16]
        labelled.append((f"cc_{digest}", ordered_members))
    return sorted(labelled, key=lambda row: (len(row[1]), row[0]), reverse=True)
