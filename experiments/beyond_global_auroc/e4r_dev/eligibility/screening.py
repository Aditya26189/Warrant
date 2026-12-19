"""Conservative exposure screening, transitive graph accounting, and capacity."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .alias_graph import (
    active_component_members,
    add_near_duplicate_edges,
    build_base_edges,
    component_members,
    component_size_summary,
    EDGE_AMBIGUOUS_ALIAS,
    EDGE_NEAR_DUPLICATE,
)
from .near_duplicates import (
    NearDuplicateFloorIndex,
    NearDuplicateView,
    build_near_duplicate_index,
    view_near_duplicates,
)
from .normalization import (
    AmbiguityCatalog,
    conservative_norm,
    normalized_alias_values,
    normalized_primary_values,
    question_norm_variants,
)
from .schema import (
    CONSERVATIVE_POLICY,
    NEAR_DUP_SENSITIVITY_THRESHOLDS,
    ScreeningItem,
    ScreeningPolicy,
    StageAccounting,
    STRICT_POLICY,
)


@dataclass(frozen=True)
class ExposureIndexes:
    """Normalized exposure lookups mapping to authorized source labels only."""

    qids: Mapping[str, frozenset[str]]
    questions: Mapping[str, Mapping[str, frozenset[str]]]
    primary_answers: Mapping[str, Mapping[str, frozenset[str]]]
    aliases: Mapping[str, Mapping[str, frozenset[str]]]


@dataclass(frozen=True)
class DirectEvidence:
    identifier: bool
    identifier_sources: frozenset[str]
    question_schemes: tuple[str, ...]
    question_sources: frozenset[str]
    primary_match: bool
    primary_status: str
    primary_schemes: tuple[str, ...]
    primary_sources: frozenset[str]
    alias_match: bool
    alias_status: str
    alias_categories: tuple[str, ...]
    alias_schemes: tuple[str, ...]
    alias_sources: frozenset[str]
    near_duplicate: bool
    near_duplicate_max_token: float
    near_duplicate_max_char: float
    near_duplicate_sources: frozenset[str]
    item_ambiguity_reasons: tuple[str, ...]

    @property
    def any_direct(self) -> bool:
        return bool(
            self.identifier
            or self.question_schemes
            or self.primary_match
            or self.alias_match
            or self.near_duplicate
        )

    @property
    def matched_sources(self) -> frozenset[str]:
        return frozenset(
            set(self.identifier_sources)
            | set(self.question_sources)
            | set(self.primary_sources)
            | set(self.alias_sources)
            | set(self.near_duplicate_sources)
        )

    @property
    def direct_reason_types(self) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.identifier:
            reasons.append("identifier_overlap")
        if self.question_schemes:
            reasons.append("question_normalization")
        if self.primary_match:
            reasons.append("primary_answer_overlap")
        if self.alias_match:
            reasons.append("alias_overlap")
        if self.near_duplicate:
            reasons.append("near_duplicate_overlap")
        return tuple(reasons)


@dataclass(frozen=True)
class PolicyScreenResult:
    policy: ScreeningPolicy
    direct: tuple[DirectEvidence, ...]
    base_edges: tuple[Any, ...]
    all_edges: tuple[Any, ...]
    near_view: NearDuplicateView
    base_diagnostics: dict[str, Any]
    near_edge_diagnostics: dict[str, Any]
    attribution: tuple[StageAccounting, ...]
    final_active_indices: tuple[int, ...]
    final_components: tuple[tuple[int, ...], ...]
    component_analysis: dict[str, Any]
    contamination_summary: dict[str, Any]
    normalization_summary: dict[str, Any]


@dataclass(frozen=True)
class ScreeningRun:
    near_index: NearDuplicateFloorIndex
    conservative: PolicyScreenResult
    strict: PolicyScreenResult
    sensitivity: Mapping[str, PolicyScreenResult]
    exposure_indexes: ExposureIndexes


def _union_labels(
    mapping: dict[str, set[str]], key: str, labels: frozenset[str]
) -> None:
    if key in mapping:
        mapping[key].update(labels)
    else:
        mapping[key] = set(labels)


def build_exposure_indexes(exposures: Sequence[ScreeningItem]) -> ExposureIndexes:
    qids: dict[str, set[str]] = defaultdict(set)
    questions: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    primary: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    aliases: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for item in exposures:
        labels = frozenset(
            item.source_memberships or (item.partition or "unknown_exposure",)
        )
        qids[item.question_id].update(labels)
        for variant, value in question_norm_variants(item.question).items():
            if value:
                questions[variant][value].update(labels)
        for variant, value in normalized_primary_values(item).items():
            if value:
                primary[variant][value].update(labels)
        for variant, values in normalized_alias_values(item).items():
            for value in values:
                aliases[variant][value].update(labels)
    frozen_questions = {
        variant: {value: frozenset(labels) for value, labels in table.items()}
        for variant, table in questions.items()
    }
    frozen_primary = {
        variant: {value: frozenset(labels) for value, labels in table.items()}
        for variant, table in primary.items()
    }
    frozen_aliases = {
        variant: {value: frozenset(labels) for value, labels in table.items()}
        for variant, table in aliases.items()
    }
    return ExposureIndexes(
        qids={qid: frozenset(labels) for qid, labels in qids.items()},
        questions=frozen_questions,
        primary_answers=frozen_primary,
        aliases=frozen_aliases,
    )


def _collect_sources(
    index: Mapping[str, Mapping[str, frozenset[str]]],
    variant: str,
    value: str,
) -> frozenset[str]:
    return index.get(variant, {}).get(value, frozenset())


def _direct_evidence(
    residual: Sequence[ScreeningItem],
    indexes: ExposureIndexes,
    catalog: AmbiguityCatalog,
    near_view: NearDuplicateView,
    policy: ScreeningPolicy,
) -> tuple[DirectEvidence, ...]:
    rows: list[DirectEvidence] = []
    for index, item in enumerate(residual):
        identifier = item.question_id in indexes.qids
        identifier_sources = indexes.qids.get(item.question_id, frozenset())
        question_schemes: list[str] = []
        question_sources: set[str] = set()
        for variant, value in question_norm_variants(item.question).items():
            if value and variant in indexes.questions:
                labels = indexes.questions[variant].get(value, frozenset())
                if labels:
                    question_schemes.append(variant)
                    question_sources.update(labels)
        primary_schemes: list[str] = []
        primary_sources: set[str] = set()
        primary_reason_values: set[str] = set()
        for variant, value in normalized_primary_values(item).items():
            if value and variant in indexes.primary_answers:
                labels = indexes.primary_answers[variant].get(value, frozenset())
                if labels:
                    primary_schemes.append(variant)
                    primary_sources.update(labels)
                    primary_reason_values.add(value)
        primary_match = bool(primary_schemes)
        primary_reasons: set[str] = set()
        if primary_match:
            primary_reasons.update(
                catalog.classify_surface(
                    conservative_norm(item.primary_answer),
                    strict=policy.strict_broad_ambiguity,
                )
            )
            for value in primary_reason_values:
                primary_reasons.update(
                    catalog.classify_surface(
                        value, strict=policy.strict_broad_ambiguity
                    )
                )
        primary_status = (
            ("ambiguous" if primary_reasons else "confirmed")
            if primary_match
            else "none"
        )
        alias_categories: set[str] = set()
        alias_sources: set[str] = set()
        alias_schemes: set[str] = set()
        alias_reasons: set[str] = set()
        primary_values = normalized_primary_values(item)
        alias_values = normalized_alias_values(item)
        for variant in ("historical", "conservative"):
            for alias_value in alias_values[variant]:
                primary_labels = (
                    indexes.primary_answers.get(variant, {}).get(alias_value)
                )
                if primary_labels:
                    alias_categories.add("alias_to_exposed_primary")
                    alias_sources.update(primary_labels)
                    alias_schemes.add(variant)
                    alias_reasons.update(
                        catalog.classify_surface(
                            alias_value, strict=policy.strict_broad_ambiguity
                        )
                    )
                alias_labels = indexes.aliases.get(variant, {}).get(alias_value)
                if alias_labels:
                    alias_categories.add("alias_to_exposed_alias")
                    alias_sources.update(alias_labels)
                    alias_schemes.add(variant)
                    alias_reasons.update(
                        catalog.classify_surface(
                            alias_value, strict=policy.strict_broad_ambiguity
                        )
                    )
            primary_value = primary_values[variant]
            if primary_value:
                alias_labels = (
                    indexes.aliases.get(variant, {}).get(primary_value)
                )
                if alias_labels:
                    alias_categories.add("primary_to_exposed_alias")
                    alias_sources.update(alias_labels)
                    alias_schemes.add(variant)
                    alias_reasons.update(
                        catalog.classify_surface(
                            primary_value, strict=policy.strict_broad_ambiguity
                        )
                    )
        alias_match = bool(alias_categories)
        alias_status = (
            ("ambiguous" if alias_reasons else "non_ambiguous_single_alias")
            if alias_match
            else "none"
        )
        near_matches = near_view.exposure_matches[index]
        near_sources: set[str] = set()
        for match in near_matches:
            near_sources.update(indexes.qids.get(match.exposure_question_id, frozenset()))
        near_duplicate = bool(near_matches)
        near_max_token = max(
            (match.token_jaccard for match in near_matches), default=0.0
        )
        near_max_char = max(
            (match.char_jaccard for match in near_matches), default=0.0
        )
        item_ambiguity_reasons: set[str] = set()
        if policy.quarantine_primary_ambiguity:
            item_ambiguity_reasons.update(
                catalog.item_primary_reasons(
                    item, strict=policy.strict_broad_ambiguity
                )
            )
            if policy.strict_broad_ambiguity:
                item_ambiguity_reasons.update(
                    catalog.item_any_alias_reasons(
                        item, strict=policy.strict_broad_ambiguity
                    )
                )
        rows.append(
            DirectEvidence(
                identifier=identifier,
                identifier_sources=identifier_sources,
                question_schemes=tuple(question_schemes),
                question_sources=frozenset(question_sources),
                primary_match=primary_match,
                primary_status=primary_status,
                primary_schemes=tuple(primary_schemes),
                primary_sources=frozenset(primary_sources),
                alias_match=alias_match,
                alias_status=alias_status,
                alias_categories=tuple(sorted(alias_categories)),
                alias_schemes=tuple(sorted(alias_schemes)),
                alias_sources=frozenset(alias_sources),
                near_duplicate=near_duplicate,
                near_duplicate_max_token=near_max_token,
                near_duplicate_max_char=near_max_char,
                near_duplicate_sources=frozenset(near_sources),
                item_ambiguity_reasons=tuple(sorted(item_ambiguity_reasons)),
            )
        )
    return tuple(rows)


def _active_remaining(
    residual: Sequence[ScreeningItem],
    active: Sequence[bool],
    edges: Sequence[Any],
) -> tuple[int, int, int]:
    questions_remaining = sum(1 for flag in active if flag)
    clusters_remaining = len(
        {
            item.historical_cluster_id
            for index, item in enumerate(residual)
            if active[index]
        }
    )
    components = active_component_members(len(residual), edges, active)
    return questions_remaining, clusters_remaining, len(components)


def _stage_row(
    stage: str,
    residual: Sequence[ScreeningItem],
    active: Sequence[bool],
    edges: Sequence[Any],
    removed_questions: int,
    notes: str,
) -> StageAccounting:
    questions_remaining, clusters_remaining, components_remaining = _active_remaining(
        residual, active, edges
    )
    return StageAccounting(
        stage=stage,
        questions_remaining=questions_remaining,
        historical_clusters_remaining=clusters_remaining,
        independent_components=components_remaining,
        questions_removed_at_stage=removed_questions,
        max_feasible_capacity=components_remaining,
        notes=notes,
    )


def _attrition_and_final(
    residual: Sequence[ScreeningItem],
    direct: Sequence[DirectEvidence],
    base_edges: Sequence[Any],
    all_edges: Sequence[Any],
    policy: ScreeningPolicy,
) -> tuple[tuple[StageAccounting, ...], tuple[int, ...], tuple[tuple[int, ...], ...]]:
    n = len(residual)
    active = [True] * n
    initial_clusters = len({item.historical_cluster_id for item in residual})
    rows: list[StageAccounting] = [
        StageAccounting(
            stage="historical_residual",
            questions_remaining=n,
            historical_clusters_remaining=initial_clusters,
            independent_components=initial_clusters,
            questions_removed_at_stage=0,
            max_feasible_capacity=initial_clusters,
            notes="Verified residual pool before Phase 2 exposure and ambiguity screening.",
        )
    ]
    reason_masks = {
        "identifier_overlap": {
            index for index, evidence in enumerate(direct) if evidence.identifier
        },
        "question_normalization": {
            index
            for index, evidence in enumerate(direct)
            if evidence.question_schemes
        },
        "primary_answer_overlap": {
            index for index, evidence in enumerate(direct) if evidence.primary_match
        },
        "alias_overlap": {
            index for index, evidence in enumerate(direct) if evidence.alias_match
        },
    }
    for stage in (
        "identifier_overlap",
        "question_normalization",
        "primary_answer_overlap",
        "alias_overlap",
    ):
        mask = reason_masks[stage]
        removed = [index for index in range(n) if active[index] and index in mask]
        for index in removed:
            active[index] = False
        rows.append(
            _stage_row(
                stage,
                residual,
                active,
                base_edges,
                len(removed),
                "Sequential direct exposure match removal; candidate-candidate historical, primary-answer, and alias graph components are reflected in independent component counts from this stage onward.",
            )
        )
    base_seed = set().union(*reason_masks.values())
    base_components = component_members(n, base_edges)
    base_tainted_nodes: set[int] = set()
    for component in base_components:
        if any(index in base_seed for index in component):
            base_tainted_nodes.update(component)
    removed_transitive = [
        index for index in range(n) if active[index] and index in base_tainted_nodes
    ]
    for index in removed_transitive:
        active[index] = False
    rows.append(
        _stage_row(
            "transitive_contamination",
            residual,
            active,
            base_edges,
            len(removed_transitive),
            "Remove every remaining member of a base entity/alias component containing any direct exposure seed.",
        )
    )
    near_seed = {
        index for index, evidence in enumerate(direct) if evidence.near_duplicate
    }
    all_seed = base_seed | near_seed
    combined_components = component_members(n, all_edges)
    combined_tainted_nodes: set[int] = set()
    for component in combined_components:
        if any(index in all_seed for index in component):
            combined_tainted_nodes.update(component)
    removed_near = [
        index for index in range(n) if active[index] and index in combined_tainted_nodes
    ]
    for index in removed_near:
        active[index] = False
    rows.append(
        _stage_row(
            "near_duplicates",
            residual,
            active,
            all_edges,
            len(removed_near),
            "Add exact token/character near-duplicate edges; remove components tainted by direct near-duplicate exposure or newly connected to an earlier seed; merge other duplicate components without selecting representatives.",
        )
    )
    ambiguous_item_indices = {
        index
        for index, evidence in enumerate(direct)
        if evidence.item_ambiguity_reasons
    }
    active_components_before = active_component_members(n, all_edges, active)
    ambiguous_edge_active_nodes: set[int] = set()
    if policy.quarantine_alias_edges:
        for edge in all_edges:
            if (
                edge.edge_type == EDGE_AMBIGUOUS_ALIAS
                and active[edge.left_index]
                and active[edge.right_index]
            ):
                ambiguous_edge_active_nodes.add(edge.left_index)
                ambiguous_edge_active_nodes.add(edge.right_index)
    quarantined_components: list[tuple[int, ...]] = []
    for component in active_components_before:
        if any(index in ambiguous_item_indices for index in component) or any(
            index in ambiguous_edge_active_nodes for index in component
        ):
            quarantined_components.append(component)
    quarantined_nodes = {
        index for component in quarantined_components for index in component
    }
    removed_ambiguity = [
        index for index in range(n) if active[index] and index in quarantined_nodes
    ]
    for index in removed_ambiguity:
        active[index] = False
    rows.append(
        _stage_row(
            "ambiguity_quarantine",
            residual,
            active,
            all_edges,
            len(removed_ambiguity),
            "Quarantine whole active components with ambiguous candidate surfaces or ambiguity-flagged alias edges.",
        )
    )
    final_components = active_component_members(n, all_edges, active)
    final_row = _stage_row(
        "final_conservative_candidates",
        residual,
        active,
        all_edges,
        0,
        "One-question-per-component maximum capacity; no representative or cohort selected.",
    )
    rows.append(final_row)
    final_indices = tuple(index for index, flag in enumerate(active) if flag)
    return tuple(rows), final_indices, tuple(final_components)


def _edges_affect_components(
    n: int, all_edges: Sequence[Any], component_set: Sequence[tuple[int, ...]]
) -> dict[str, Any]:
    component_of: dict[int, int] = {}
    for component_index, component in enumerate(component_set):
        for member in component:
            component_of[member] = component_index
    components_with_ambiguous: set[int] = set()
    for edge in all_edges:
        if edge.edge_type == EDGE_AMBIGUOUS_ALIAS:
            components_with_ambiguous.add(component_of[edge.left_index])
    nodes_with_ambiguous = sum(
        len(component_set[index]) for index in components_with_ambiguous
    )
    return {
        "components_with_ambiguous_alias_edges": len(components_with_ambiguous),
        "questions_in_components_with_ambiguous_alias_edges": nodes_with_ambiguous,
        "largest_component_with_ambiguous_alias_edges": max(
            (len(component_set[index]) for index in components_with_ambiguous),
            default=0,
        ),
        "node_count": n,
    }


def _component_analysis(
    residual: Sequence[ScreeningItem],
    direct: Sequence[DirectEvidence],
    base_edges: Sequence[Any],
    all_edges: Sequence[Any],
    final_components: Sequence[tuple[int, ...]],
    near_view: NearDuplicateView,
    base_diagnostics: Mapping[str, Any],
) -> dict[str, Any]:
    n = len(residual)
    base_components = component_members(n, base_edges)
    full_components = component_members(n, all_edges)
    without_ambiguous_edges = tuple(
        edge for edge in all_edges if edge.edge_type != EDGE_AMBIGUOUS_ALIAS
    )
    no_ambiguous_components = component_members(n, without_ambiguous_edges)
    direct_seed = {index for index, evidence in enumerate(direct) if evidence.any_direct}
    exposure_components = []
    for component in full_components:
        if any(index in direct_seed for index in component):
            exposure_components.append(component)
    exposure_connected_nodes = {
        index for component in exposure_components for index in component
    }
    direct_by_reason = {
        "identifier_overlap": sum(
            1 for evidence in direct if evidence.identifier
        ),
        "question_normalization": sum(
            1 for evidence in direct if evidence.question_schemes
        ),
        "primary_answer_overlap": sum(
            1 for evidence in direct if evidence.primary_match
        ),
        "alias_overlap": sum(1 for evidence in direct if evidence.alias_match),
        "near_duplicate_overlap": sum(
            1 for evidence in direct if evidence.near_duplicate
        ),
    }
    ambiguous_effect = _edges_affect_components(n, all_edges, full_components)
    return {
        "question_count": n,
        "edge_counts_all": dict(
            Counter(edge.edge_type for edge in all_edges)
        ),
        "edge_counts_base": dict(
            Counter(edge.edge_type for edge in base_edges)
        ),
        "base_graph": component_size_summary(base_components),
        "full_graph": component_size_summary(full_components),
        "full_graph_without_ambiguous_alias_edges": component_size_summary(
            no_ambiguous_components
        ),
        "ambiguous_alias_edge_effect": {
            "components_with_ambiguous_alias_edges": ambiguous_effect[
                "components_with_ambiguous_alias_edges"
            ],
            "questions_in_components_with_ambiguous_alias_edges": (
                ambiguous_effect[
                    "questions_in_components_with_ambiguous_alias_edges"
                ]
            ),
            "largest_component_with_ambiguous_alias_edges": ambiguous_effect[
                "largest_component_with_ambiguous_alias_edges"
            ],
            "component_count_without_ambiguous_alias_edges": len(
                no_ambiguous_components
            ),
            "component_reduction_from_ambiguous_alias_edges": len(
                no_ambiguous_components
            )
            - len(full_components),
            "largest_component_without_ambiguous_alias_edges": (
                component_size_summary(no_ambiguous_components)[
                    "largest_component"
                ]
            ),
        },
        "near_duplicate_component_effect": {
            "component_count_base_graph": len(base_components),
            "component_count_with_near_duplicate_edges": len(full_components),
            "component_reduction_from_near_duplicate_edges": len(base_components)
            - len(full_components),
            "near_duplicate_edge_count": sum(
                1 for edge in all_edges if edge.edge_type == EDGE_NEAR_DUPLICATE
            ),
            "near_duplicate_links_residual_pairs": len(
                near_view.residual_links
            ),
            "near_duplicate_residual_links_same_template": sum(
                1 for link in near_view.residual_links if link.same_template
            ),
        },
        "exposure_connected": {
            "direct_exposure_questions": len(direct_seed),
            "exposure_connected_components": len(exposure_components),
            "exposure_connected_questions": len(exposure_connected_nodes),
            "indirectly_connected_questions": len(
                exposure_connected_nodes - direct_seed
            ),
            "direct_by_reason": direct_by_reason,
            "direct_multi_reason_questions": sum(
                1
                for evidence in direct
                if len(evidence.direct_reason_types) > 1
            ),
        },
        "retained": {
            "retained_questions": sum(
                len(component) for component in final_components
            ),
            "independent_candidate_components": len(final_components),
            "component_sizes": component_size_summary(final_components),
            "maximum_feasible_capacity": len(final_components),
        },
        "historical_clusters_remaining": len(
            {
                residual[index].historical_cluster_id
                for component in final_components
                for index in component
            }
        ),
        "interpretation_guard": (
            "Connected components are deterministic uncertainty groups, not proof "
            "that a shared alias or giant component is a single historical entity. "
            "The maximum feasible capacity is at most one question per independent component."
        ),
        "base_graph_diagnostics": dict(base_diagnostics),
    }


def _normalization_summary(
    direct: Sequence[DirectEvidence],
    base_diagnostics: Mapping[str, Any],
) -> dict[str, Any]:
    question_r1 = sum(
        1 for evidence in direct if "historical_r1" in evidence.question_schemes
    )
    question_r2 = sum(
        1 for evidence in direct if "historical_r2" in evidence.question_schemes
    )
    question_cons = sum(
        1 for evidence in direct if "conservative" in evidence.question_schemes
    )
    question_hist_any = sum(
        1
        for evidence in direct
        if "historical_r1" in evidence.question_schemes
        or "historical_r2" in evidence.question_schemes
    )
    question_conservative_only = sum(
        1
        for evidence in direct
        if "conservative" in evidence.question_schemes
        and "historical_r1" not in evidence.question_schemes
        and "historical_r2" not in evidence.question_schemes
    )
    question_historical_only = sum(
        1
        for evidence in direct
        if ("historical_r1" in evidence.question_schemes or "historical_r2" in evidence.question_schemes)
        and "conservative" not in evidence.question_schemes
    )
    primary_hist = sum(
        1
        for evidence in direct
        if evidence.primary_match and "historical" in evidence.primary_schemes
    )
    primary_cons = sum(
        1
        for evidence in direct
        if evidence.primary_match and "conservative" in evidence.primary_schemes
    )
    primary_cons_only = sum(
        1
        for evidence in direct
        if evidence.primary_match
        and "conservative" in evidence.primary_schemes
        and "historical" not in evidence.primary_schemes
    )
    primary_hist_only = sum(
        1
        for evidence in direct
        if evidence.primary_match
        and "historical" in evidence.primary_schemes
        and "conservative" not in evidence.primary_schemes
    )
    alias_hist = sum(
        1
        for evidence in direct
        if evidence.alias_match and "historical" in evidence.alias_schemes
    )
    alias_cons = sum(
        1
        for evidence in direct
        if evidence.alias_match and "conservative" in evidence.alias_schemes
    )
    alias_cons_only = sum(
        1
        for evidence in direct
        if evidence.alias_match
        and "conservative" in evidence.alias_schemes
        and "historical" not in evidence.alias_schemes
    )
    alias_hist_only = sum(
        1
        for evidence in direct
        if evidence.alias_match
        and "historical" in evidence.alias_schemes
        and "conservative" not in evidence.alias_schemes
    )
    return {
        "question": {
            "historical_r1_matches": question_r1,
            "historical_r2_matches": question_r2,
            "conservative_matches": question_cons,
            "historical_any_matches": question_hist_any,
            "conservative_only_matches": question_conservative_only,
            "historical_only_matches": question_historical_only,
            "both_historical_and_conservative": sum(
                1
                for evidence in direct
                if "conservative" in evidence.question_schemes
                and (
                    "historical_r1" in evidence.question_schemes
                    or "historical_r2" in evidence.question_schemes
                )
            ),
        },
        "primary_answer": {
            "historical_matches": primary_hist,
            "conservative_matches": primary_cons,
            "conservative_only_matches": primary_cons_only,
            "historical_only_matches": primary_hist_only,
            "both": sum(
                1
                for evidence in direct
                if evidence.primary_match
                and "historical" in evidence.primary_schemes
                and "conservative" in evidence.primary_schemes
            ),
        },
        "alias": {
            "historical_matches": alias_hist,
            "conservative_matches": alias_cons,
            "conservative_only_matches": alias_cons_only,
            "historical_only_matches": alias_hist_only,
            "both": sum(
                1
                for evidence in direct
                if evidence.alias_match
                and "historical" in evidence.alias_schemes
                and "conservative" in evidence.alias_schemes
            ),
        },
        "candidate_alias_graph": {
            "historical_group_links": base_diagnostics.get(
                "shared_alias_surface_group_links_by_variant", {}
            ).get("historical", 0),
            "conservative_group_links": base_diagnostics.get(
                "shared_alias_surface_group_links_by_variant", {}
            ).get("conservative", 0),
            "historical_surface_groups": base_diagnostics.get(
                "shared_alias_surfaces_by_variant", {}
            ).get("historical", 0),
            "conservative_surface_groups": base_diagnostics.get(
                "shared_alias_surfaces_by_variant", {}
            ).get("conservative", 0),
        },
        "caveat": (
            "Normalization-only counts are descriptive and are not used to tune "
            "the principal policy or thresholds."
        ),
    }


def _contamination_summary(
    residual: Sequence[ScreeningItem],
    direct: Sequence[DirectEvidence],
    attribution: Sequence[StageAccounting],
    near_view: NearDuplicateView,
    near_index: NearDuplicateFloorIndex,
    base_diagnostics: Mapping[str, Any],
    near_edge_diagnostics: Mapping[str, Any],
    normalization_summary: Mapping[str, Any],
    policy: ScreeningPolicy,
) -> dict[str, Any]:
    source_counts: Counter[str] = Counter()
    category_sources: dict[str, Counter[str]] = {
        "identifier": Counter(),
        "question": Counter(),
        "primary": Counter(),
        "alias": Counter(),
        "near_duplicate": Counter(),
    }
    alias_categories: Counter[str] = Counter()
    primary_status: Counter[str] = Counter()
    alias_status: Counter[str] = Counter()
    for evidence in direct:
        for source in evidence.matched_sources:
            source_counts[source] += 1
        for source in evidence.identifier_sources:
            category_sources["identifier"][source] += 1
        for source in evidence.question_sources:
            category_sources["question"][source] += 1
        for source in evidence.primary_sources:
            category_sources["primary"][source] += 1
        for source in evidence.alias_sources:
            category_sources["alias"][source] += 1
        for source in evidence.near_duplicate_sources:
            category_sources["near_duplicate"][source] += 1
        if evidence.primary_match:
            primary_status[evidence.primary_status] += 1
        if evidence.alias_match:
            alias_status[evidence.alias_status] += 1
            for category in evidence.alias_categories:
                alias_categories[category] += 1
    reason_counts = {
        "identifier_overlap": sum(1 for evidence in direct if evidence.identifier),
        "question_normalization": sum(
            1 for evidence in direct if evidence.question_schemes
        ),
        "primary_answer_overlap": sum(
            1 for evidence in direct if evidence.primary_match
        ),
        "alias_overlap": sum(1 for evidence in direct if evidence.alias_match),
        "near_duplicate_overlap": sum(
            1 for evidence in direct if evidence.near_duplicate
        ),
    }
    return {
        "policy": policy.name,
        "question_count": len(residual),
        "direct_exposure_questions": sum(
            1 for evidence in direct if evidence.any_direct
        ),
        "direct_reason_question_counts": reason_counts,
        "direct_multi_reason_questions": sum(
            1 for evidence in direct if len(evidence.direct_reason_types) > 1
        ),
        "direct_reason_combination_counts": dict(
            Counter(
                "|".join(evidence.direct_reason_types)
                for evidence in direct
                if evidence.direct_reason_types
            )
        ),
        "primary_overlap_status_counts": dict(primary_status),
        "alias_overlap_status_counts": dict(alias_status),
        "alias_overlap_category_counts": dict(alias_categories),
        "matched_source_question_counts": dict(sorted(source_counts.items())),
        "matched_source_counts_by_evidence": {
            key: dict(sorted(counter.items()))
            for key, counter in category_sources.items()
        },
        "sequential_attrition": [row.__dict__ for row in attribution],
        "candidate_candidate_base_diagnostics": dict(base_diagnostics),
        "near_duplicate": {
            "policy_token_threshold": policy.near_dup_token_threshold,
            "policy_char_threshold": policy.char_ngram_threshold,
            "view_diagnostics": dict(near_view.diagnostics),
            "edge_diagnostics": dict(near_edge_diagnostics),
            "floor_diagnostics": {
                key: value
                for key, value in near_index.diagnostics.items()
                if key != "validation"
            },
        },
        "near_duplicate_validation": near_index.diagnostics.get(
            "validation", {}
        ),
        "normalization_comparison": dict(normalization_summary),
    }


def screen_policy(
    residual: Sequence[ScreeningItem],
    exposures: Sequence[ScreeningItem],
    catalog: AmbiguityCatalog,
    near_index: NearDuplicateFloorIndex,
    exposure_indexes: ExposureIndexes,
    policy: ScreeningPolicy,
) -> PolicyScreenResult:
    near_view = view_near_duplicates(
        near_index,
        residual,
        exposures,
        token_threshold=policy.near_dup_token_threshold,
        char_threshold=policy.char_ngram_threshold,
    )
    direct = _direct_evidence(residual, exposure_indexes, catalog, near_view, policy)
    base_edges, base_diagnostics = build_base_edges(
        residual, catalog, strict_broad=policy.strict_broad_ambiguity
    )
    all_edges, near_edge_diagnostics = add_near_duplicate_edges(
        base_edges, near_view.residual_links
    )
    attribution, final_active, final_components = _attrition_and_final(
        residual, direct, base_edges, all_edges, policy
    )
    normalization_summary = _normalization_summary(direct, base_diagnostics)
    component_analysis = _component_analysis(
        residual,
        direct,
        base_edges,
        all_edges,
        final_components,
        near_view,
        base_diagnostics,
    )
    contamination_summary = _contamination_summary(
        residual,
        direct,
        attribution,
        near_view,
        near_index,
        base_diagnostics,
        near_edge_diagnostics,
        normalization_summary,
        policy,
    )
    return PolicyScreenResult(
        policy=policy,
        direct=direct,
        base_edges=base_edges,
        all_edges=all_edges,
        near_view=near_view,
        base_diagnostics=base_diagnostics,
        near_edge_diagnostics=near_edge_diagnostics,
        attribution=attribution,
        final_active_indices=final_active,
        final_components=final_components,
        component_analysis=component_analysis,
        contamination_summary=contamination_summary,
        normalization_summary=normalization_summary,
    )


def run_screening(
    residual: Sequence[ScreeningItem],
    exposures: Sequence[ScreeningItem],
    catalog: AmbiguityCatalog,
    *,
    near_index: NearDuplicateFloorIndex | None = None,
) -> ScreeningRun:
    """Run conservative, strict, and predeclared threshold sensitivity analyses."""
    index = (
        near_index
        if near_index is not None
        else build_near_duplicate_index(residual, exposures, validate=True)
    )
    exposure_indexes = build_exposure_indexes(exposures)
    conservative = screen_policy(
        residual,
        exposures,
        catalog,
        index,
        exposure_indexes,
        CONSERVATIVE_POLICY,
    )
    strict = screen_policy(
        residual,
        exposures,
        catalog,
        index,
        exposure_indexes,
        STRICT_POLICY,
    )
    sensitivity: dict[str, PolicyScreenResult] = {}
    for threshold in NEAR_DUP_SENSITIVITY_THRESHOLDS:
        key = f"{threshold:.2f}"
        if threshold == CONSERVATIVE_POLICY.near_dup_token_threshold:
            sensitivity[key] = conservative
            continue
        policy = ScreeningPolicy(
            name=f"sensitivity_{key}",
            near_dup_token_threshold=threshold,
            char_ngram_threshold=CONSERVATIVE_POLICY.char_ngram_threshold,
            quarantine_primary_ambiguity=CONSERVATIVE_POLICY.quarantine_primary_ambiguity,
            quarantine_alias_edges=CONSERVATIVE_POLICY.quarantine_alias_edges,
            strict_broad_ambiguity=CONSERVATIVE_POLICY.strict_broad_ambiguity,
        )
        sensitivity[key] = screen_policy(
            residual,
            exposures,
            catalog,
            index,
            exposure_indexes,
            policy,
        )
    return ScreeningRun(
        near_index=index,
        conservative=conservative,
        strict=strict,
        sensitivity=sensitivity,
        exposure_indexes=exposure_indexes,
    )
