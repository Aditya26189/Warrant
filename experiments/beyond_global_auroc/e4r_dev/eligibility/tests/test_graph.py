from __future__ import annotations

from types import SimpleNamespace

from .helpers import make_item
from experiments.beyond_global_auroc.e4r_dev.eligibility.alias_graph import (
    DeterministicUnionFind,
    EDGE_ALIAS_EQUIVALENCE,
    EDGE_AMBIGUOUS_ALIAS,
    EDGE_HISTORICAL_CLUSTER,
    EDGE_NEAR_DUPLICATE,
    EDGE_PRIMARY_ANSWER,
    active_component_members,
    add_near_duplicate_edges,
    build_base_edges,
    canonical_component_labels,
    component_members,
    component_size_summary,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.normalization import (
    AmbiguityCatalog,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.schema import ResidualEdge


def test_union_find_roots_are_smallest_members_and_components_sorted() -> None:
    union_find = DeterministicUnionFind(5)
    union_find.union(4, 3)
    union_find.union(2, 1)
    union_find.union(3, 1)
    assert union_find.find(4) == 1
    edges = [
        ResidualEdge(4, 3, EDGE_PRIMARY_ANSWER),
        ResidualEdge(2, 1, EDGE_PRIMARY_ANSWER),
        ResidualEdge(3, 1, EDGE_PRIMARY_ANSWER),
    ]
    assert component_members(5, edges) == [(0,), (1, 2, 3, 4)]


def test_active_components_do_not_bridge_through_removed_members() -> None:
    edges = [
        ResidualEdge(0, 1, EDGE_HISTORICAL_CLUSTER),
        ResidualEdge(1, 2, EDGE_HISTORICAL_CLUSTER),
    ]
    assert active_component_members(3, edges, [True, False, True]) == [(0,), (2,)]


def test_historical_cluster_ids_create_explicit_edges() -> None:
    residual = [
        make_item("r1", "amber birch", "Alpha", cluster_id="shared-cluster"),
        make_item("r2", "cedar dahlia", "Bravo", cluster_id="shared-cluster"),
    ]
    edges, diagnostics = build_base_edges(
        residual, AmbiguityCatalog(), strict_broad=False
    )
    assert [(edge.edge_type, edge.left_index, edge.right_index) for edge in edges] == [
        (EDGE_HISTORICAL_CLUSTER, 0, 1)
    ]
    assert diagnostics["edge_counts"][EDGE_HISTORICAL_CLUSTER] == 1


def test_equal_normalized_primary_answers_create_primary_edges() -> None:
    residual = [
        make_item("r1", "amber birch", "Alpha", cluster_id="c1"),
        make_item("r2", "cedar dahlia", "ALPHA!", cluster_id="c2"),
    ]
    edges, diagnostics = build_base_edges(
        residual, AmbiguityCatalog(), strict_broad=False
    )
    assert any(edge.edge_type == EDGE_PRIMARY_ANSWER for edge in edges)
    assert diagnostics["edge_counts"][EDGE_PRIMARY_ANSWER] == 1


def test_shared_nonambiguous_alias_creates_alias_equivalence_edge() -> None:
    residual = [
        make_item("r1", "amber birch", "Alpha", aliases=("Bravo",), cluster_id="c1"),
        make_item("r2", "cedar dahlia", "Charlie", aliases=("BRAVO",), cluster_id="c2"),
    ]
    edges, diagnostics = build_base_edges(
        residual, AmbiguityCatalog(), strict_broad=False
    )
    assert any(edge.edge_type == EDGE_ALIAS_EQUIVALENCE for edge in edges)
    assert diagnostics["edge_counts"][EDGE_AMBIGUOUS_ALIAS] == 0


def test_shared_primary_to_alias_surface_is_linked_and_classified() -> None:
    residual = [
        make_item("r1", "amber birch", "Alpha", cluster_id="c1"),
        make_item("r2", "cedar dahlia", "Beta", aliases=("Alpha",), cluster_id="c2"),
    ]
    edges, _ = build_base_edges(
        residual, AmbiguityCatalog(), strict_broad=False
    )
    assert any(
        edge.edge_type == EDGE_ALIAS_EQUIVALENCE
        and (edge.left_index, edge.right_index) == (0, 1)
        for edge in edges
    )


def test_ambiguous_shared_alias_creates_ambiguous_edge_type() -> None:
    catalog = AmbiguityCatalog(
        multi_entity_alias_surfaces=frozenset({"bravo"})
    )
    residual = [
        make_item("r1", "amber birch", "Alpha", aliases=("Bravo",), cluster_id="c1"),
        make_item("r2", "cedar dahlia", "Charlie", aliases=("Bravo",), cluster_id="c2"),
    ]
    edges, diagnostics = build_base_edges(
        residual, catalog, strict_broad=False
    )
    ambiguous = [edge for edge in edges if edge.edge_type == EDGE_AMBIGUOUS_ALIAS]
    assert len(ambiguous) == 1
    assert diagnostics["ambiguous_alias_surfaces_by_variant"] == {
        "historical": 1,
        "conservative": 1,
    }


def test_strict_broad_alias_policy_reclassifies_single_token_aliases() -> None:
    residual = [
        make_item("r1", "amber birch", "Alpha", aliases=("Zeus",), cluster_id="c1"),
        make_item("r2", "cedar dahlia", "Charlie", aliases=("ZEUS",), cluster_id="c2"),
    ]
    regular, _ = build_base_edges(
        residual, AmbiguityCatalog(), strict_broad=False
    )
    strict, _ = build_base_edges(
        residual, AmbiguityCatalog(), strict_broad=True
    )
    assert any(edge.edge_type == EDGE_ALIAS_EQUIVALENCE for edge in regular)
    assert any(edge.edge_type == EDGE_AMBIGUOUS_ALIAS for edge in strict)
    assert not any(edge.edge_type == EDGE_ALIAS_EQUIVALENCE for edge in strict)


def test_near_duplicate_edges_append_and_deduplicate_without_dropping_base() -> None:
    base = [ResidualEdge(0, 1, EDGE_PRIMARY_ANSWER)]
    links = [
        SimpleNamespace(
            left_index=1,
            right_index=0,
            token_jaccard=0.9,
            char_jaccard=0.95,
        ),
        SimpleNamespace(
            left_index=1,
            right_index=0,
            token_jaccard=0.9,
            char_jaccard=0.95,
        ),
        SimpleNamespace(
            left_index=2,
            right_index=1,
            token_jaccard=0.86,
            char_jaccard=0.4,
        ),
    ]
    edges, diagnostics = add_near_duplicate_edges(base, links)
    assert len(edges) == 3
    assert diagnostics["near_duplicate_edges_added"] == 3
    assert diagnostics["edge_counts"][EDGE_NEAR_DUPLICATE] == 2
    assert any(edge.edge_type == EDGE_PRIMARY_ANSWER for edge in edges)


def test_canonical_labels_are_opaque_deterministic_and_order_independent() -> None:
    residual = [
        make_item("q-sensitive-b", "amber", cluster_id="c1"),
        make_item("q-sensitive-a", "cedar", cluster_id="c2"),
        make_item("q-sensitive-c", "dahlia", cluster_id="c3"),
    ]
    first = canonical_component_labels([(0, 1), (2,)], residual)
    second = canonical_component_labels([(1, 0), (2,)], residual)
    assert first == second
    assert first[0][0].startswith("cc_")
    assert all("sensitive" not in label for label, _ in first)


def test_component_size_summary_reports_histogram_and_singletons() -> None:
    summary = component_size_summary([(0,), (1, 2), (3, 4, 5)])
    assert summary["component_count"] == 3
    assert summary["question_count"] == 6
    assert summary["largest_component"] == 3
    assert summary["multi_question_components"] == 2
    assert summary["singleton_components"] == 1
    assert summary["top_10_sizes"] == [3, 2, 1]


def test_empty_component_summary_is_zero_safe() -> None:
    summary = component_size_summary([])
    assert summary["component_count"] == 0
    assert summary["largest_component"] == 0
    assert summary["top_10_sizes"] == []
