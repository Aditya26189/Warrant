"""Synthetic fixtures shared across Phase 2 tests."""

from __future__ import annotations

from . import _path_setup  # noqa: F401
from experiments.beyond_global_auroc.e4r_dev.eligibility.schema import ScreeningItem


def make_item(
    question_id: str,
    question: str,
    primary_answer: str = "Alpha",
    *,
    aliases: tuple[str, ...] = (),
    cluster_id: str | None = None,
    answer_type: str = "synthetic_type",
    question_source: str = "https://example.org/synthetic",
    is_residual: bool = True,
    memberships: tuple[str, ...] = (),
    partition: str = "",
) -> ScreeningItem:
    return ScreeningItem(
        question_id=question_id,
        question=question,
        question_source=question_source,
        answer_type=answer_type,
        aliases=aliases,
        primary_answer=primary_answer,
        historical_cluster_id=cluster_id or f"cluster-{question_id}",
        source_memberships=memberships,
        partition=partition,
        is_residual=is_residual,
    )


def make_exposure(
    question_id: str,
    question: str,
    primary_answer: str = "Alpha",
    *,
    aliases: tuple[str, ...] = (),
    memberships: tuple[str, ...] = ("synthetic_exposure",),
) -> ScreeningItem:
    return ScreeningItem(
        question_id=question_id,
        question=question,
        question_source="https://exposure.example/synthetic",
        answer_type="synthetic_type",
        aliases=aliases,
        primary_answer=primary_answer,
        historical_cluster_id=f"exposure-{question_id}",
        source_memberships=memberships,
        partition="synthetic_exposure",
        is_residual=False,
    )
