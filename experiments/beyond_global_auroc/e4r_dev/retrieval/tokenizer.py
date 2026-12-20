"""Frozen deterministic tokenization and canonical text normalization."""

from __future__ import annotations

from dataclasses import dataclass
import unicodedata

from .config import TokenizationConfig

_ASCII_NONALNUM_TABLE = str.maketrans(
    {code: 32 for code in range(128) if not chr(code).isalnum()}
)


@dataclass(frozen=True)
class TokenizationResult:
    """Explicit tokenization record capturing empty-query flags."""

    tokens: tuple[str, ...]
    raw_char_len: int
    is_empty: bool


def exact_dedup_text(text: str) -> str:
    """Canonical text form for exact-duplicate passage detection."""
    if not isinstance(text, str):
        raise TypeError(f"expected str for text normalization, got {type(text)}")
    if text.isascii():
        return " ".join(text.lower().split())
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(folded.split())


def tokenize_with_info(
    text: str, config: TokenizationConfig | None = None
) -> TokenizationResult:
    """Tokenize text deterministically under frozen Unicode and punctuation rules.

    Steps:
    1. Apply ``unicodedata.normalize(config.unicode_form, text)`` (default NFKC).
    2. Apply ``.casefold()`` when ``config.casefold`` is enabled.
    3. Decompose via NFKD and drop non-spacing combining marks (category ``Mn``)
       when ``config.strip_combining_marks`` is enabled.
    4. Replace every non-alphanumeric character (all Unicode punctuation, symbols,
       underscores, and whitespace) with a single ASCII space so tokens split on
       punctuation boundaries rather than merging adjacent words or numbers.
    5. Split on ASCII spaces to yield a tuple of non-empty lowercase tokens.
    """
    if not isinstance(text, str):
        raise TypeError(f"expected str input to tokenizer, got {type(text)}")
    cfg = config or TokenizationConfig()
    if text.isascii():
        lowered = text.lower() if cfg.casefold else text
        tokens = tuple(lowered.translate(_ASCII_NONALNUM_TABLE).split())
        return TokenizationResult(
            tokens=tokens,
            raw_char_len=len(text),
            is_empty=(len(tokens) == 0),
        )
    normalized = unicodedata.normalize(cfg.unicode_form, text)
    if cfg.casefold:
        normalized = normalized.casefold()
    if cfg.strip_combining_marks:
        decomposed = unicodedata.normalize("NFKD", normalized)
        normalized = "".join(
            ch for ch in decomposed if unicodedata.category(ch) != "Mn"
        )
    cleaned = "".join(ch if ch.isalnum() else " " for ch in normalized)
    tokens = tuple(cleaned.split())
    return TokenizationResult(
        tokens=tokens,
        raw_char_len=len(text),
        is_empty=(len(tokens) == 0),
    )


def tokenize(text: str, config: TokenizationConfig | None = None) -> tuple[str, ...]:
    """Return normalized retrieval tokens for a passage or query string."""
    return tokenize_with_info(text, config).tokens
