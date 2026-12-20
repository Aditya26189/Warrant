# Phase 3B Retrieval Methodology Specification

This document freezes the CPU-only Phase 3B deterministic BM25 engineering
specification under `experiments/beyond_global_auroc/e4r_dev/retrieval/`. All
numeric benchmarks run against synthetic corpora (`SYNTHETIC_ENGINEERING`) only;
chunking and duplicate thresholds below remain engineering defaults subject to
prospective approval prior to Phase 3C real-corpus integration.

## 1. Frozen BM25 Formulation

| Parameter | Value | Notes |
|---|---:|---|
| `k1` | `1.2` | Term-frequency saturation parameter |
| `b` | `0.75` | Document-length normalization weight |
| `retrieval_depth` | `50` | Initial top-k pool retrieved prior to deduplication |
| `final_distinct_passages` | `4` | Maximum candidate slots retained per question |
| `idf_formulation` | Positive Robertson / Sparck Jones | `log(1 + (N - df(t) + 0.5) / (df(t) + 0.5))` |
| `query_term_weighting` | Preserve duplicates | Repeated query tokens contribute linearly in order |
| `only_positive_scores` | `True` | Zero-score non-matching passages are excluded from hits |
| `tie_break_rule` | `canonical_passage_id_asc` | Equal scores break by ascending `passage_id` |
| `score_atol` | `1e-10` | Maximum allowed float64 diff vs brute force |

Given query tokens $(q_1, \dots, q_m)$ and passage $p$ of normalized length
$|p|$ with average passage length $\text{avgdl}$ across $N$ passages:

$$\text{IDF}(t) = \ln\!\left(1 + \frac{N - \text{df}(t) + 0.5}{\text{df}(t) + 0.5}\right)$$

$$\text{score}(q, p) = \sum_{i=1}^{m} \mathbf{1}[\text{tf}(q_i, p) > 0] \cdot
\text{IDF}(q_i) \cdot \frac{\text{tf}(q_i, p)\cdot (k_1 + 1)}{\text{tf}(q_i, p) +
k_1\left(1 - b + b \cdot \frac{|p|}{\text{avgdl}}\right)}$$

Empty or punctuation-only queries, queries containing only unknown terms, and
all-empty corpora yield zero hits cleanly with `empty_query` recorded on the
result object.

## 2. Deterministic Tokenization & Normalization

For non-ASCII text, tokenization applies the following frozen pipeline:

1. Apply `unicodedata.normalize("NFKC", text)`.
2. Apply Unicode `.casefold()`.
3. Decompose via `NFKD` and strip non-spacing combining marks (`category == "Mn"`).
4. Replace every non-alphanumeric character (`not ch.isalnum()`) with `" "`.
5. Split on ASCII whitespace into a canonical `tuple[str, ...]`.

For pure-ASCII strings (`text.isascii()`), `.lower()` and a C-level ASCII
translation table built directly from `chr(code).isalnum()` execute identically
to the full Unicode pipeline and are verified by automated equivalence tests.
Verbatim passage text is preserved separately from normalized tokens at all
stages.

## 3. Versioned Corpus & Deterministic Chunking

Corpus documents bind `(corpus_id, source_revision, doc_id, title, text)` via a
canonical SHA-256 `doc_digest` and an order-normalized `corpus_digest` sorted by
`doc_id`. Passage segmentation operates strictly within single-document
boundaries:

- **Window length**: `150` whitespace-delimited words (`\S+`).
- **Overlap**: `30` words (`stride = 120` words).
- **Short documents** (`<= 150` words): single passage marked
  `is_short_document=True` and `is_final_fragment=True`.
- **Final fragments** (`< 150` words at document tail): emitted once using the
  preceding stride start and marked `is_final_fragment=True`.
- **Passage identifier**: `{doc_id}__p{chunk_index:04d}_{char_start}_{char_end}_{sha256_prefix12}`
  computed deterministically from `(corpus_id, source_revision, doc_id,
  window_words, overlap_words, char_start, char_end)`.

## 4. Deduplication & Candidate Construction

1. Retrieve up to `50` highest-ranked hits preserving original 1-based BM25
   ranks and raw scores.
2. Drop exact normalized text duplicates (`exact_dedup_sha256` match against an
   already retained higher-ranked candidate).
3. Drop near duplicates using the documented deterministic token-set Jaccard
   rule: $J(A, B) = |A \cap B| / |A \cup B| \ge 0.80$ over unique normalized
   tokens against any previously retained slot.
4. Retain the first qualifying `<= 4` passages in original rank order; record
   every skipped duplicate event, every retained repeated source `doc_id`, and
   every retained same-article overlapping chunk without imposing unapproved
   article-diversity caps (`impose_article_diversity = False`).
5. Preserve rank-1 original BM25 passage identity as baseline `B`. Report
   fewer than 4 qualifying slots via `insufficient_candidates=True` and
   `missing_slots > 0` without silent replacement.

## 5. Leakage & Integrity Barriers

- Query validation (`validate_query_input`) accepts only raw question strings or
  clean `(question_id, question_text)` inputs; answer strings, aliases, gold
  flags, correctness labels (`y`, `y0`, `y1`, `label`, etc.), probe scores,
  outcomes, and `B4` / `protected` fields raise `UnauthorizedInputError`.
- Path validation (`assert_authorized_path`) blocks historical test/calibration
  files, `generations.jsonl`, `experiments/context_transfer*`, and `b4` /
  `protected` paths.
- Future post-grading selector evaluation supports `retrieval_rank_one`,
  `uniform_passage`, `frozen_probe`, `min_first_token_entropy`,
  `max_first_token_prob_margin`, `no_context`, and `oracle_min_failure`,
  computing $\Delta = \operatorname{mean}(B - F)$ and
  $H_B = \operatorname{mean}(B - \min_j y_j)$ only after explicit 1-to-1
  passage-digest binding verification (`verify_candidate_score_binding`).
