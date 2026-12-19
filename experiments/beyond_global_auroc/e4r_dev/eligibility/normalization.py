"""Deterministic question, answer, alias, and surface-ambiguity normalization.

Historical normalizers are invoked without modification. The additional
conservative normalizer is documented here and preserves token boundaries,
digits, negation words, and all non-stopword content. Template and character
n-gram helpers are deterministic functions of question text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Mapping

import unicodedata

from experiments.context_transfer.src.data_lineage import (
    _content_tokens as historical_content_tokens,
    _norm_answer_str as historical_answer_norm,
    r1_normalise_question as historical_r1_question_norm,
    r2_normalise_question as historical_r2_question_norm,
)

from .schema import (
    AMBIGUOUS_SURFACE_LEXICON,
    CHAR_NGRAM_SIZE,
    FREQUENT_ALIAS_OCCURRENCE_THRESHOLD,
    FREQUENT_PRIMARY_OCCURRENCE_THRESHOLD,
    ScreeningItem,
    SHORT_SINGLE_TOKEN_MAX_LENGTH,
)

MONTH_TOKENS = frozenset(
    {
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)
DAY_TOKENS = frozenset(
    {
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    }
)
_DATE_LIKE_TOKENS = MONTH_TOKENS | DAY_TOKENS
_ORDINAL_RE = re.compile(r"^\d+(?:st|nd|rd|th)$")
_QUOTED_RE = re.compile(r'"[^"]*"|“[^”]*”|‘[^’]*’|\'[^\']*\'')
_WORD_RE = re.compile(
    r"__quoted__|__num__|[^\W_]+(?:['’\-][^\W_]+)*", flags=re.UNICODE
)


def conservative_norm(text: str) -> str:
    """Unicode NFKC + casefold + accent stripping + punctuation-to-space.

    Digits, negation words, stopwords, articles, and token order are retained.
    Punctuation becomes a token separator rather than being deleted, so values
    such as ``1,000`` and ``1000`` do not collapse onto one surface.
    """
    folded = unicodedata.normalize("NFKC", str(text)).casefold()
    decomposed = unicodedata.normalize("NFKD", folded)
    without_marks = "".join(
        ch for ch in decomposed if unicodedata.category(ch) != "Mn"
    )
    chars = [
        ch if (ch.isalnum() or ch.isspace()) else " " for ch in without_marks
    ]
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def question_norm_variants(question: str) -> dict[str, str]:
    """Return both recorded historical normalizations and the conservative one."""
    return {
        "historical_r1": historical_r1_question_norm(question),
        "historical_r2": historical_r2_question_norm(question),
        "conservative": conservative_norm(question),
    }


def answer_norm_variants(answer: str) -> dict[str, str]:
    """Return historical answer normalization and conservative normalization."""
    return {
        "historical": historical_answer_norm(answer),
        "conservative": conservative_norm(answer),
    }


def content_token_set(question: str) -> frozenset[str]:
    """Historical non-stopword content-token set used for token Jaccard."""
    return frozenset(historical_content_tokens(question))


def char_ngram_set(question: str, *, n: int = CHAR_NGRAM_SIZE) -> frozenset[str]:
    """Exact character n-gram set over the space-free conservative surface."""
    compact = conservative_norm(question).replace(" ", "")
    if len(compact) < n:
        return frozenset()
    return frozenset(compact[index : index + n] for index in range(len(compact) - n + 1))


def normalized_alias_values(item: ScreeningItem) -> dict[str, frozenset[str]]:
    """Normalized non-primary alias surfaces under historical and conservative norms."""
    historical: set[str] = set()
    conservative: set[str] = set()
    for alias in item.aliases:
        values = answer_norm_variants(alias)
        if values["historical"]:
            historical.add(values["historical"])
        if values["conservative"]:
            conservative.add(values["conservative"])
    primary_historical = historical_answer_norm(item.primary_answer)
    primary_conservative = conservative_norm(item.primary_answer)
    historical.discard(primary_historical)
    conservative.discard(primary_conservative)
    return {
        "historical": frozenset(historical),
        "conservative": frozenset(conservative),
    }


def normalized_primary_values(item: ScreeningItem) -> dict[str, str]:
    """Primary answer surfaces under both answer normalizations."""
    return answer_norm_variants(item.primary_answer)


def numeric_like_surface(normalized: str) -> bool:
    """True when every nonempty token is numeric or ordinal-like."""
    tokens = normalized.split()
    if not tokens:
        return False
    return all(token.isdigit() or bool(_ORDINAL_RE.fullmatch(token)) for token in tokens)


def date_like_surface(normalized: str) -> bool:
    """True for month/day names accompanied by a numeric token."""
    tokens = normalized.split()
    has_calendar_token = any(token in _DATE_LIKE_TOKENS for token in tokens)
    has_digit = any(any(ch.isdigit() for ch in token) for token in tokens)
    return has_calendar_token and (has_digit or len(tokens) == 1)


@dataclass(frozen=True)
class AmbiguityCatalog:
    """Corpus-level surface frequencies used by frozen ambiguity rules."""

    primary_frequency: Mapping[str, int] = field(default_factory=dict)
    alias_frequency: Mapping[str, int] = field(default_factory=dict)
    multi_entity_alias_surfaces: frozenset[str] = frozenset()
    frequent_primary_threshold: int = FREQUENT_PRIMARY_OCCURRENCE_THRESHOLD
    frequent_alias_threshold: int = FREQUENT_ALIAS_OCCURRENCE_THRESHOLD

    def classify_surface(
        self, normalized: str, *, strict: bool = False
    ) -> tuple[str, ...]:
        """Return deterministic ambiguity risk reasons for a normalized surface."""
        reasons: list[str] = []
        tokens = normalized.split()
        if not tokens:
            reasons.append("empty_surface")
        if normalized in AMBIGUOUS_SURFACE_LEXICON:
            reasons.append("documented_ambiguous_surface")
        if (
            len(tokens) == 1
            and len(tokens[0]) <= SHORT_SINGLE_TOKEN_MAX_LENGTH
        ):
            reasons.append("short_single_token")
        if strict and len(tokens) == 1 and "short_single_token" not in reasons:
            reasons.append("single_token_broad")
        if numeric_like_surface(normalized):
            reasons.append("numeric_only")
        if date_like_surface(normalized):
            reasons.append("date_like")
        primary_count = int(self.primary_frequency.get(normalized, 0))
        alias_count = int(self.alias_frequency.get(normalized, 0))
        if primary_count >= self.frequent_primary_threshold:
            reasons.append("frequent_primary_surface")
        if alias_count >= self.frequent_alias_threshold:
            reasons.append("frequent_alias_surface")
        if normalized in self.multi_entity_alias_surfaces:
            reasons.append("shared_alias_multiple_entities")
        return tuple(reasons)

    def is_ambiguous(self, normalized: str, *, strict: bool = False) -> bool:
        return bool(self.classify_surface(normalized, strict=strict))

    def item_primary_reasons(
        self, item: ScreeningItem, *, strict: bool = False
    ) -> tuple[str, ...]:
        return self.classify_surface(
            conservative_norm(item.primary_answer), strict=strict
        )

    def item_any_alias_reasons(
        self, item: ScreeningItem, *, strict: bool = False
    ) -> tuple[str, ...]:
        reasons: set[str] = set()
        for alias in item.aliases:
            reasons.update(
                self.classify_surface(conservative_norm(alias), strict=strict)
            )
        return tuple(sorted(reasons))


def template_signature_and_slots(question: str) -> tuple[str, tuple[str, ...]]:
    """Mask dates, numbers, quoted spans, and non-initial capitalized entities.

    The returned frame is a template; slot values remain explicit. Template
    equality alone is never treated as evidence that two questions are the same.
    """
    text = unicodedata.normalize("NFKC", str(question)).strip()
    text = _QUOTED_RE.sub(" __quoted__ ", text)
    text = re.sub(r"\d+", " __num__ ", text)
    tokens = _WORD_RE.findall(text)
    frame: list[str] = []
    slots: list[str] = []
    for index, token in enumerate(tokens):
        lowered = token.lower()
        if lowered in {"__quoted__", "__num__"}:
            placeholder = "<quoted>" if lowered == "__quoted__" else "<num>"
            if not frame or frame[-1] != placeholder:
                frame.append(placeholder)
            slots.append(placeholder)
            continue
        is_proper = (
            index > 0
            and token[:1].isupper()
            and lowered not in {"a", "an", "the"}
        )
        if is_proper:
            if not frame or frame[-1] != "<entity>":
                frame.append("<entity>")
            slots.append(conservative_norm(token))
            continue
        frame.append(conservative_norm(token))
    return " ".join(part for part in frame if part), tuple(slots)


def template_signature(question: str) -> str:
    """Return only the masked template frame for aggregate reporting."""
    return template_signature_and_slots(question)[0]
