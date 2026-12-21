# Phase 3D — Offline Corpus-Suitability & Proxy Opportunity Audit

- **Evidence label**: `OFFLINE_CORPUS_SUITABILITY_TRAIN_SPLIT`
- **Index audited**: `Salesforce/wikitext` (`wikitext-103-raw-v1`) @ `b08601e04326c79dfdd32d625aee71d232d685c3` (`851,305` passages, `avgdl = 126.2928`, `corpus_digest = d14a6aa3f0a0995528683cf194e7cc909d02d736886ae15d55d3a224b79e18ac`)
- **Evaluation split**: Strictly disjoint `mandarjoshi/trivia_qa` (`rc.nocontext`) `train` sample (`N = 500`, `seed = 20261221`), after excluding `131` validation-overlap items and `62,003` internal duplicate normalized questions out of `138,384` raw `train` rows (`76,250` clean disjoint items remaining). Zero `validation`, experimental cohort, historical `test`, or `B4` items were accessed.

## Measured Results (`N = 500`)

| Metric | Count / Value | Rate / Share |
|---|---:|---:|
| Questions with all 4 candidate slots populated | `500 / 500` | `100.00%` |
| Mean distinct source articles in Top-4 | `3.362` | — |
| Single-article-only Top-4 sets | `13 / 500` | `2.60%` |
| Exact / near duplicates removed across 500 queries | `236` exact / `17` near | — |
| Overlapping chunks retained in Top-4 | `140` | — |
| Non-tautological alias hit @ Rank 1 | `111 / 500` | `22.20%` |
| Non-tautological alias hit @ Top-4 | `174 / 500` | `34.80%` |
| Non-tautological alias hit @ Top-50 | `300 / 500` | `60.00%` |
| **Non-tautological Rank-1 miss rescued in Ranks 2..4 (proxy $H_B$)** | **`63 / 500`** | **`12.60%`** |
| **Non-tautological mixed Top-4 sets (`1..3 / 4` hits)** | **`161 / 500`** | **`32.20%`** |
| Strict token-alias hit (all aliases) @ Rank 1 / Top-4 / Top-50 | `112` / `179` / `304` | `22.40%` / `35.80%` / `60.80%` |
| Strict Rank-1 miss rescued in Ranks 2..4 (all aliases) | `67 / 500` | `13.40%` |
| Lenient `is_correct` hit @ Rank 1 / Top-4 / Top-50 | `114` / `187` / `308` | `22.80%` / `37.40%` / `61.60%` |
| Lenient Rank-1 miss rescued in Ranks 2..4 | `73 / 500` | `14.60%` |
| End-to-end latency (median / P95) | `312.20 ms` / `647.19 ms` | — |
| Retrieval-only latency (median / P95) | `273.94 ms` / `589.19 ms` | — |

## Verdict & Methodological Interpretation

- **Verdict**: `MARGINAL_OPPORTUNITY`
- **Structural limitation discovered**:
  1. `mandarjoshi/trivia_qa` (`rc.nocontext`) omits `entity_pages` and `matched_wiki_entity_name` metadata (`0 / 76,250`), so corpus entity coverage cannot be assessed from TriviaQA entity titles alone.
  2. Unfiltered `answer.aliases` occasionally contain terms already appearing inside the question text (producing false positive string hits on unrelated passages); filtering out question-substring aliases yields the cleaner `non_tautological_alias` baseline (`12.60%` proxy $H_B$, `32.20%` mixed Top-4 sets).
  3. Because ~`65.20%` of train queries find no non-tautological alias in Top-4 over `WikiText-103-raw-v1`, actual downstream opportunity ($H_B$ and $H$) on `Qwen/Qwen2.5-7B-Instruct` and `mistralai/Mistral-7B-Instruct-v0.3` must be measured with blind factual grading rather than assumed from BM25 engineering pass alone. Even a `12.6%` proxy rank-1-miss rescue rate (plus cases where distractors induce hallucination even without gold answers) leaves measurable headroom to proceed into Phase 4 smoke verification once GPU capacity is available, while pre-registering whether a larger Wikipedia dump is warranted if dev opportunity falls below threshold.

## Gates

```text
Real corpus integrated (WikiText-103-raw-v1): YES (engineering corpus)
Experimental cohort selected: NO
GPU execution: NO
Independent eligibility: UNKNOWN
B1: UNRESOLVED
B4: LOCKED
Publication: NOT_CLEARED
```
