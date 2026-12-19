from __future__ import annotations

from experiments.beyond_global_auroc.e4r_dev.eligibility.normalization import (
    AmbiguityCatalog,
    char_ngram_set,
    conservative_norm,
    normalized_alias_values,
    question_norm_variants,
    template_signature,
    template_signature_and_slots,
)
from experiments.beyond_global_auroc.e4r_dev.eligibility.schema import ScreeningItem


def test_conservative_norm_preserves_digits_negation_and_token_boundaries() -> None:
    normalized = conservative_norm("  Don't STOP, Café!! 1,000  ")
    assert normalized == "don t stop cafe 1 000"
    assert conservative_norm("１０００") == "1000"
    assert conservative_norm("1,000") != conservative_norm("1000")
    assert "not" in conservative_norm("is not here")


def test_question_variants_include_all_three_deterministic_schemes() -> None:
    variants = question_norm_variants("Café signal?")
    assert set(variants) == {"historical_r1", "historical_r2", "conservative"}
    assert variants["conservative"] == "cafe signal"


def test_alias_normalization_discards_own_primary_and_normalizes_surfaces() -> None:
    item = ScreeningItem(
        question_id="q",
        question="Question?",
        question_source="fixture",
        answer_type="synthetic",
        aliases=("ALPHA", "Beta!"),
        primary_answer="Alpha",
        historical_cluster_id="c",
    )
    values = normalized_alias_values(item)
    assert "alpha" not in values["conservative"]
    assert "beta" in values["conservative"]
    assert values["historical"]


def test_ambiguity_catalog_flags_all_predeclared_signal_types() -> None:
    catalog = AmbiguityCatalog(
        primary_frequency={"washington": 5},
        alias_frequency={"alpha": 5},
        multi_entity_alias_surfaces=frozenset({"shared"}),
    )
    assert "documented_ambiguous_surface" in catalog.classify_surface("washington")
    assert "frequent_primary_surface" in catalog.classify_surface("washington")
    assert "frequent_alias_surface" in catalog.classify_surface("alpha")
    assert "shared_alias_multiple_entities" in catalog.classify_surface("shared")
    assert "short_single_token" in catalog.classify_surface("may")
    assert "numeric_only" in catalog.classify_surface("1999")
    assert "date_like" in catalog.classify_surface("may 5")
    assert "single_token_broad" not in catalog.classify_surface("zeus")
    assert "single_token_broad" in catalog.classify_surface("zeus", strict=True)
    assert not catalog.is_ambiguous("new york")


def test_template_signature_masks_numbers_quotes_and_later_entities() -> None:
    first = 'Which city hosted the 1992 Summer Games in "Atlantis"?'
    second = 'Which city hosted the 2020 Winter Games in "Utopia"?'
    first_frame, first_slots = template_signature_and_slots(first)
    second_frame, second_slots = template_signature_and_slots(second)
    assert first_frame == second_frame
    assert template_signature(first) == first_frame
    assert "1992" not in first_frame
    assert "Atlantis" not in first_frame
    assert "<num>" in first_frame
    assert "<quoted>" in first_frame
    assert "<entity>" in first_frame
    assert first_slots != second_slots


def test_char_ngram_set_is_exact_and_short_input_safe() -> None:
    assert char_ngram_set("abcde") == frozenset({"abcde"})
    assert char_ngram_set("abcdef") == frozenset({"abcde", "bcdef"})
    assert char_ngram_set("") == frozenset()
    assert char_ngram_set("abcd") == frozenset()
