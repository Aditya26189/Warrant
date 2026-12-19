"""Exact deterministic near-duplicate similarity over residual and exposure items."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
from scipy.sparse import csr_matrix

from .normalization import (
    char_ngram_set,
    content_token_set,
    template_signature,
    template_signature_and_slots,
)
from .schema import (
    CHAR_NGRAM_SIZE,
    CHAR_NGRAM_THRESHOLD,
    ExposureNearMatch,
    NEAR_DUP_SENSITIVITY_THRESHOLDS,
    ResidualNearLink,
    ScreeningItem,
)

_TOKEN_FLOOR = min(NEAR_DUP_SENSITIVITY_THRESHOLDS)


class NearDuplicateValidationError(RuntimeError):
    """Raised when sparse exact similarity disagrees with brute-force Jaccard."""


@dataclass(frozen=True)
class NearDuplicateFloorIndex:
    """All exact similarities at or above the smallest predeclared threshold."""

    token_exposure: tuple[dict[int, float], ...]
    char_exposure: tuple[dict[int, float], ...]
    token_residual_pairs: tuple[tuple[int, int, float], ...]
    char_residual_pairs: tuple[tuple[int, int, float], ...]
    diagnostics: dict[str, Any]


@dataclass(frozen=True)
class NearDuplicateView:
    """Threshold-specific exposure matches and candidate-candidate links."""

    exposure_matches: tuple[tuple[ExposureNearMatch, ...], ...]
    residual_links: tuple[ResidualNearLink, ...]
    diagnostics: dict[str, Any]


def _binary_csr(
    feature_sets: Sequence[frozenset[str]], vocabulary: dict[str, int]
) -> csr_matrix:
    indptr = [0]
    indices: list[int] = []
    for features in feature_sets:
        columns = sorted(vocabulary[token] for token in features)
        indices.extend(columns)
        indptr.append(len(indices))
    data = np.ones(len(indices), dtype=np.int32)
    return csr_matrix(
        (data, np.asarray(indices, dtype=np.int32), np.asarray(indptr, dtype=np.int32)),
        shape=(len(feature_sets), len(vocabulary)),
    )


def _vocabulary_for(
    left: Sequence[frozenset[str]], right: Sequence[frozenset[str]]
) -> dict[str, int]:
    vocabulary: dict[str, int] = {}
    for features in (*left, *right):
        for feature in features:
            if feature not in vocabulary:
                vocabulary[feature] = len(vocabulary)
    return vocabulary


def _dense_jaccard_block(
    left_matrix: csr_matrix,
    right_matrix: csr_matrix,
    left_lengths: np.ndarray,
    right_lengths: np.ndarray,
    start: int,
    stop: int,
) -> np.ndarray:
    block = left_matrix[start:stop]
    right_transpose = right_matrix.transpose().tocsc()
    intersections = (block @ right_transpose).toarray().astype(np.float64, copy=False)
    unions = (
        left_lengths[start:stop, None] + right_lengths[None, :] - intersections
    )
    similarity = np.zeros_like(intersections, dtype=np.float64)
    valid = unions > 0
    np.divide(intersections, unions, out=similarity, where=valid)
    return similarity


def _exact_jaccard_above(
    left: Sequence[frozenset[str]],
    right: Sequence[frozenset[str]],
    *,
    threshold: float,
    same_source: bool = False,
    block_size: int = 64,
) -> tuple[list[dict[int, float]], list[tuple[int, int, float]]]:
    if not left or not right:
        return [{} for _ in left], []
    vocabulary = _vocabulary_for(left, right)
    left_matrix = _binary_csr(left, vocabulary)
    right_matrix = left_matrix if same_source else _binary_csr(right, vocabulary)
    left_lengths = np.asarray([len(features) for features in left], dtype=np.float64)
    right_lengths = (
        left_lengths
        if same_source
        else np.asarray([len(features) for features in right], dtype=np.float64)
    )
    if vocabulary:
        left_matrix.sort_indices()
        right_matrix.sort_indices()
    row_hits: list[dict[int, float]] = [{} for _ in left]
    pair_hits: list[tuple[int, int, float]] = []
    for start in range(0, len(left), block_size):
        stop = min(start + block_size, len(left))
        similarity = _dense_jaccard_block(
            left_matrix, right_matrix, left_lengths, right_lengths, start, stop
        )
        mask = similarity >= threshold
        rows, columns = np.nonzero(mask)
        for local_row, column in zip(rows.tolist(), columns.tolist(), strict=True):
            global_row = start + local_row
            value = float(similarity[local_row, column])
            if same_source:
                if column > global_row:
                    row_hits[global_row][column] = value
                    pair_hits.append((global_row, column, value))
            else:
                row_hits[global_row][column] = value
    if same_source:
        pair_hits.sort(key=lambda row: (row[0], row[1]))
    return row_hits, pair_hits


def _validate_exact_engine(
    left: Sequence[frozenset[str]],
    right: Sequence[frozenset[str]],
    *,
    residual_items: Sequence[ScreeningItem],
    exposure_items: Sequence[ScreeningItem],
    max_residual: int = 32,
    max_exposure: int = 64,
) -> dict[str, Any]:
    if not residual_items or not exposure_items:
        return {
            "passed": True,
            "residual_sample_size": len(residual_items),
            "exposure_sample_size": len(exposure_items),
            "pairs_compared": 0,
            "max_abs_difference": 0.0,
            "mismatches": 0,
            "method": "exact_sparse_intersection_against_brute_force",
        }
    residual_positions = np.linspace(
        0, len(residual_items) - 1, min(max_residual, len(residual_items))
    ).round().astype(int)
    exposure_positions = np.linspace(
        0, len(exposure_items) - 1, min(max_exposure, len(exposure_items))
    ).round().astype(int)
    left_sample = [left[int(index)] for index in residual_positions]
    right_sample = [right[int(index)] for index in exposure_positions]
    vocabulary = _vocabulary_for(left_sample, right_sample)
    left_matrix = _binary_csr(left_sample, vocabulary)
    right_matrix = _binary_csr(right_sample, vocabulary)
    left_lengths = np.asarray([len(features) for features in left_sample], dtype=np.float64)
    right_lengths = np.asarray([len(features) for features in right_sample], dtype=np.float64)
    engine = _dense_jaccard_block(
        left_matrix, right_matrix, left_lengths, right_lengths, 0, len(left_sample)
    )
    max_abs = 0.0
    mismatches = 0
    pairs = 0
    for row_index, left_features in enumerate(left_sample):
        for column_index, right_features in enumerate(right_sample):
            union = left_features | right_features
            intersection = left_features & right_features
            brute = 0.0 if not union else len(intersection) / len(union)
            difference = abs(float(engine[row_index, column_index]) - brute)
            max_abs = max(max_abs, difference)
            pairs += 1
            if difference > 1e-12:
                mismatches += 1
    if mismatches:
        raise NearDuplicateValidationError(
            f"near-duplicate engine disagreed with brute force on {mismatches} pairs"
        )
    return {
        "passed": True,
        "residual_sample_size": len(left_sample),
        "exposure_sample_size": len(right_sample),
        "pairs_compared": pairs,
        "max_abs_difference": max_abs,
        "mismatches": mismatches,
        "method": "exact_sparse_intersection_against_brute_force",
        "selection": "deterministic_evenly_spaced_sorted_ids",
    }


def build_near_duplicate_index(
    residual_items: Sequence[ScreeningItem],
    exposure_items: Sequence[ScreeningItem],
    *,
    validate: bool = True,
) -> NearDuplicateFloorIndex:
    """Compute exact token and character Jaccard floors in sparse blocks."""
    residual_tokens = [content_token_set(item.question) for item in residual_items]
    exposure_tokens = [content_token_set(item.question) for item in exposure_items]
    residual_chars = [char_ngram_set(item.question) for item in residual_items]
    exposure_chars = [char_ngram_set(item.question) for item in exposure_items]
    token_cross, _ = _exact_jaccard_above(
        residual_tokens, exposure_tokens, threshold=_TOKEN_FLOOR
    )
    _, token_pairs = _exact_jaccard_above(
        residual_tokens,
        residual_tokens,
        threshold=_TOKEN_FLOOR,
        same_source=True,
    )
    char_cross, _ = _exact_jaccard_above(
        residual_chars, exposure_chars, threshold=CHAR_NGRAM_THRESHOLD
    )
    _, char_pairs = _exact_jaccard_above(
        residual_chars,
        residual_chars,
        threshold=CHAR_NGRAM_THRESHOLD,
        same_source=True,
    )
    residual_templates = [template_signature(item.question) for item in residual_items]
    exposure_templates = [template_signature(item.question) for item in exposure_items]
    residual_template_groups: dict[str, int] = {}
    for key in residual_templates:
        residual_template_groups[key] = residual_template_groups.get(key, 0) + 1
    exposure_template_groups: dict[str, int] = {}
    for key in exposure_templates:
        exposure_template_groups[key] = exposure_template_groups.get(key, 0) + 1
    residual_slots = [
        template_signature_and_slots(item.question)[1] for item in residual_items
    ]
    same_template_high_sim = 0
    different_slots_high_sim = 0
    for left, right, _ in token_pairs:
        if residual_templates[left] == residual_templates[right]:
            same_template_high_sim += 1
            if residual_slots[left] != residual_slots[right]:
                different_slots_high_sim += 1
    validation: dict[str, Any] = {
        "token": _validate_exact_engine(
            residual_tokens,
            exposure_tokens,
            residual_items=residual_items,
            exposure_items=exposure_items,
        ),
        "char_ngram": _validate_exact_engine(
            residual_chars,
            exposure_chars,
            residual_items=residual_items,
            exposure_items=exposure_items,
        ),
    } if validate else {"skipped": True}
    diagnostics = {
        "token_floor": _TOKEN_FLOOR,
        "char_ngram_size": CHAR_NGRAM_SIZE,
        "char_floor": CHAR_NGRAM_THRESHOLD,
        "token_exposure_pairs_at_floor": sum(len(row) for row in token_cross),
        "token_residual_pairs_at_floor": len(token_pairs),
        "char_exposure_pairs_at_floor": sum(len(row) for row in char_cross),
        "char_residual_pairs_at_floor": len(char_pairs),
        "max_token_exposure_jaccard": max(
            (value for row in token_cross for value in row.values()), default=0.0
        ),
        "max_char_exposure_jaccard": max(
            (value for row in char_cross for value in row.values()), default=0.0
        ),
        "residual_distinct_templates": len(residual_template_groups),
        "residual_template_groups_multi": sum(
            1 for count in residual_template_groups.values() if count > 1
        ),
        "residual_largest_template_group": max(
            residual_template_groups.values(), default=0
        ),
        "exposure_distinct_templates": len(exposure_template_groups),
        "token_linked_pairs_same_template": same_template_high_sim,
        "token_linked_pairs_different_slots": different_slots_high_sim,
        "template_equivalence_edges_created": 0,
        "template_rule": (
            "Template frame equality is reported only; it never creates an edge. "
            "All near-duplicate edges require exact token-Jaccard or exact "
            "character-n-gram-Jaccard similarity at the declared threshold."
        ),
        "validation": validation,
    }
    return NearDuplicateFloorIndex(
        token_exposure=tuple(token_cross),
        char_exposure=tuple(char_cross),
        token_residual_pairs=tuple(token_pairs),
        char_residual_pairs=tuple(char_pairs),
        diagnostics=diagnostics,
    )


def view_near_duplicates(
    index: NearDuplicateFloorIndex,
    residual_items: Sequence[ScreeningItem],
    exposure_items: Sequence[ScreeningItem],
    *,
    token_threshold: float,
    char_threshold: float | None,
) -> NearDuplicateView:
    """Filter exact floor similarities by a policy's declared thresholds."""
    residual_templates = [template_signature(item.question) for item in residual_items]
    exposure_templates = [template_signature(item.question) for item in exposure_items]
    exposure_matches: list[tuple[ExposureNearMatch, ...]] = []
    exposure_pair_count = 0
    for row_index, token_row in enumerate(index.token_exposure):
        char_row = index.char_exposure[row_index]
        exposure_indices = sorted(set(token_row) | set(char_row))
        matches: list[ExposureNearMatch] = []
        for exposure_index in exposure_indices:
            token_value = float(token_row.get(exposure_index, 0.0))
            char_value = float(char_row.get(exposure_index, 0.0))
            token_qualified = token_value >= token_threshold
            char_qualified = (
                char_threshold is not None and char_value >= char_threshold
            )
            if not (token_qualified or char_qualified):
                continue
            matches.append(
                ExposureNearMatch(
                    exposure_question_id=exposure_items[exposure_index].question_id,
                    token_jaccard=token_value,
                    char_jaccard=char_value,
                    same_template=(
                        residual_templates[row_index]
                        == exposure_templates[exposure_index]
                    ),
                )
            )
        exposure_pair_count += len(matches)
        exposure_matches.append(tuple(matches))
    char_pair_lookup = {
        (left, right): float(value)
        for left, right, value in index.char_residual_pairs
    }
    residual_pairs: dict[tuple[int, int], tuple[float, float]] = {}
    for left, right, value in index.token_residual_pairs:
        if value >= token_threshold:
            residual_pairs[(left, right)] = (
                float(value),
                char_pair_lookup.get((left, right), 0.0),
            )
    for left, right, value in index.char_residual_pairs:
        if char_threshold is not None and value >= char_threshold:
            previous = residual_pairs.get((left, right), (0.0, 0.0))
            residual_pairs[(left, right)] = (previous[0], float(value))
    links: list[ResidualNearLink] = []
    for (left, right), (token_value, char_value) in sorted(residual_pairs.items()):
        links.append(
            ResidualNearLink(
                left_index=left,
                right_index=right,
                token_jaccard=token_value,
                char_jaccard=char_value,
                same_template=residual_templates[left] == residual_templates[right],
            )
        )
    diagnostics = {
        "token_threshold": token_threshold,
        "char_threshold": char_threshold,
        "residuals_with_exposure_match": sum(
            1 for row in exposure_matches if row
        ),
        "exposure_match_pairs": exposure_pair_count,
        "residual_near_duplicate_links": len(links),
        "token_qualified_residual_links": sum(
            1 for left, right, value in index.token_residual_pairs
            if value >= token_threshold
        ),
        "char_qualified_residual_links": sum(
            1 for left, right, value in index.char_residual_pairs
            if char_threshold is not None and value >= char_threshold
        ),
        "residual_links_same_template": sum(
            1 for link in links if link.same_template
        ),
        "residual_links_different_slots": sum(
            1
            for link in links
            if link.same_template
            and template_signature_and_slots(residual_items[link.left_index].question)[1]
            != template_signature_and_slots(residual_items[link.right_index].question)[1]
        ),
    }
    return NearDuplicateView(
        exposure_matches=tuple(exposure_matches),
        residual_links=tuple(links),
        diagnostics=diagnostics,
    )
