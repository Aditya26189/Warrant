from __future__ import annotations

import random
import string

import numpy as np
import pytest

from .helpers import make_exposure, make_item
from experiments.beyond_global_auroc.e4r_dev.eligibility import near_duplicates
from experiments.beyond_global_auroc.e4r_dev.eligibility.near_duplicates import (
    NearDuplicateValidationError,
    _exact_jaccard_above,
    build_near_duplicate_index,
    view_near_duplicates,
)


def test_exact_sparse_engine_matches_brute_force_on_random_sets() -> None:
    generator = random.Random(20261219)
    vocabulary = [f"f{index}" for index in range(14)]
    left = [
        frozenset(generator.sample(vocabulary, generator.randint(1, 7)))
        for _ in range(30)
    ]
    right = [
        frozenset(generator.sample(vocabulary, generator.randint(1, 7)))
        for _ in range(41)
    ]
    rows, _ = _exact_jaccard_above(left, right, threshold=0.8)
    for left_index, left_set in enumerate(left):
        for right_index, right_set in enumerate(right):
            union = left_set | right_set
            expected = len(left_set & right_set) / len(union) if union else 0.0
            if expected < 0.8:
                expected = 0.0
            observed = rows[left_index].get(right_index, 0.0)
            assert abs(expected - observed) <= 1e-12


def test_same_source_pairs_are_strictly_upper_triangular() -> None:
    sets = [
        frozenset({"a", "b", "c", "d"}),
        frozenset({"a", "b", "c", "d", "e"}),
        frozenset({"x", "y"}),
    ]
    rows, pairs = _exact_jaccard_above(sets, sets, threshold=0.8, same_source=True)
    assert pairs == [(0, 1, 0.8)]
    assert rows[0] == {1: 0.8}
    assert rows[1] == {}


def test_token_near_duplicate_exposure_match_at_declared_floor() -> None:
    residual = [make_item("r1", "Amber birch cedar dahlia")]
    exposures = [make_exposure("e1", "Amber birch cedar dahlia fir")]
    index = build_near_duplicate_index(residual, exposures, validate=True)
    assert index.token_exposure[0][0] == pytest.approx(0.8)
    assert index.diagnostics["validation"]["token"]["passed"] is True


def test_character_signal_catches_typo_when_token_jaccard_is_zero() -> None:
    base = "".join(
        random.Random(20261219).choices(string.ascii_lowercase, k=300)
    )
    middle = len(base) // 2
    replacement = "q" if base[middle] != "q" else "z"
    typo = base[:middle] + replacement + base[middle + 1 :]
    residual = [make_item("r1", base)]
    exposures = [make_exposure("e1", typo)]
    index = build_near_duplicate_index(residual, exposures, validate=True)
    assert 0 not in index.token_exposure[0]
    assert index.char_exposure[0][0] >= 0.92


def test_template_equality_alone_creates_no_edge() -> None:
    residual = [
        make_item("r1", "Which event happened in 1992 in France?"),
        make_item("r2", "Which event happened in 2020 in Brazil?"),
    ]
    exposures = [make_exposure("e1", "unrelated exposure wording here")]
    index = build_near_duplicate_index(residual, exposures, validate=True)
    view = view_near_duplicates(
        index,
        residual,
        exposures,
        token_threshold=0.85,
        char_threshold=0.92,
    )
    assert not view.residual_links
    assert not any(view.exposure_matches)
    assert index.diagnostics["template_equivalence_edges_created"] == 0
    assert index.diagnostics["residual_largest_template_group"] == 2


def test_threshold_view_includes_exact_boundary_and_excludes_above_threshold() -> None:
    residual = [
        make_item("r1", "Amber birch cedar dahlia"),
        make_item("r2", "Amber birch cedar dahlia fir"),
    ]
    exposures = [make_exposure("e1", "unrelated exposure wording here")]
    index = build_near_duplicate_index(residual, exposures, validate=True)
    at_floor = view_near_duplicates(
        index,
        residual,
        exposures,
        token_threshold=0.80,
        char_threshold=None,
    )
    above = view_near_duplicates(
        index,
        residual,
        exposures,
        token_threshold=0.85,
        char_threshold=None,
    )
    assert len(at_floor.residual_links) == 1
    assert at_floor.residual_links[0].token_jaccard == pytest.approx(0.8)
    assert not above.residual_links


def test_empty_and_very_short_questions_do_not_mismatch_or_crash() -> None:
    residual = [make_item("r1", ""), make_item("r2", "?")]
    exposures = [make_exposure("e1", ""), make_exposure("e2", "ab")]
    index = build_near_duplicate_index(residual, exposures, validate=True)
    assert index.diagnostics["validation"]["token"]["passed"] is True
    assert index.diagnostics["validation"]["char_ngram"]["passed"] is True
    assert not index.token_residual_pairs
    assert not index.char_residual_pairs


def test_validation_fails_closed_when_sparse_engine_is_wrong(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    residual = [make_item("r1", "Amber birch cedar dahlia")]
    exposures = [make_exposure("e1", "Amber birch cedar dahlia")]

    def wrong_engine(
        left: object,
        right: object,
        left_lengths: object,
        right_lengths: object,
        start: int,
        stop: int,
    ) -> np.ndarray:
        return np.zeros((stop - start, len(right_lengths)), dtype=np.float64)  # type: ignore[arg-type]

    monkeypatch.setattr(near_duplicates, "_dense_jaccard_block", wrong_engine)
    with pytest.raises(NearDuplicateValidationError):
        build_near_duplicate_index(residual, exposures, validate=True)
