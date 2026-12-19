# E4 test matrix — fixtures, expectations, existing coverage, execution status, vulnerabilities

Status: critic-pass review of pilot plan §5–§6; **no test was executed in this audit** (read-only; no code changed). Fixture expectations are hand calculations, engineering checks only, not evidence about E4 outcomes. Existing repo suite (20 tests) last passed before this audit on unchanged code; it was not rerun here.

## 1. Definitions checked (pilot plan §4–§5)

- Failure y = 1; larger score = greater risk; work separately by backbone and cap; first assigned passage alone supports original single-passage calculations; never choose the most damaging draw.
- U = mean failure of the four passages per question; F = mean failure among tied lowest-risk passages; G = 100·(U−F) (failures avoided per 100 choices).
- W = equal-weight average, over mixed questions, of the fraction of failure–success pairs in correct risk order, half credit for ties; undefined for a question without both labels.
- r = fraction of questions with 1–3 failures; report n0–n4 counts.

## 2. Fixture matrix (plan §6) with critic hand checks

| # | Fixture / property | Expected | Hand check | Existing repo coverage | Status |
|---|---|---|---|---|---|
| 1 | Four equal scores, mixed labels | W = 0.5; G = 0 | all pairs tie → half credit; all four tied as lowest risk → F = U | partial: `bga/within.py` W only | NOT EXECUTED; G untested |
| 2 | All four pass or all four fail | W undefined; G contributes 0 | no mixed pairs; F = U ∈ {0,1} so G = 0 | `tests/test_core.py:48-57` covers undefined W | PARTIAL |
| 3 | Question-constant score (offset invariance) | W = 0.5 by construction | offsets cancel in pairwise ordering | `test_w_static_offset_reversal_and_undefined` | PARTIAL |
| 4 | Risks descending, failures 1,0,0,1 | W = 0.5; G = −0.5 | fail–success pairs: 2 of 4 ordered (0.5); lowest-risk slot 3 is a failure → F = 1, U = 0.5 | none for G | NOT EXECUTED |
| 5 | Risks descending, failures 0,1,1,0 | W = 0.5; G = +0.5 | 2 of 4 pairs ordered; lowest-risk slot 3 is success → F = 0, U = 0.5 | none for G | NOT EXECUTED |
| 6 | Swap two same-label score rows | identity digest fails even when AUROC unchanged | digest binds ordered row keys and scores; same-label swap leaves aggregate AUROC invariant but not digest | none | NOT EXECUTED |
| 7 | Sign reversal of all scores | W → 1 − W | pairwise ordering reverses; ties stay ties | `test_w_static_offset_reversal_and_undefined` | COVERED for W |
| 8 | Duplicate entity under alias, repeated draw across folds, article reuse | reject before scoring | — | none | NOT EXECUTED |
| 9 | Missing fourth passage, duplicate key, ungraded output | flag incomplete; withhold full-cohort conclusion | — | none | NOT EXECUTED |
| 10 | Generated tokens in features | fail | features must be prefill-only, before answer tokens | `inventory.json` missing_inputs; no test | NOT EXECUTED |
| 11 | Tie broken by passage order, changed risk sign, cap-dependent prefix reuse | fail against independent reference | ties must be resolved explicitly and symmetrically | none | NOT EXECUTED |
| 12 | Tied-score W | half credit per pair | e.g. one failure ties both successes → 0.25 | `bga/within.py` implements half-credit ties; a dedicated tie test was not found in `tests/test_core.py` | NOT EXECUTED |

Key critic point: fixtures 4 and 5 show the same W = 0.5 with opposite G (−0.5 vs +0.5). A W-only report cannot distinguish a harmful selection from a beneficial one; both W and G must be primary, and G must be compared with short-prompt, text and entropy policies and oracle H (η = G/H). A tied (question-constant) scorer yields G = 0, not a positive result.

## 3. Round 3.1 statistical evidence that bears on E4 tests (RECORDED)

- Claim A inference validity **FAIL**: bootstrap procedures do not hold one-sided 0.025 at the boundary (21/45 cell×procedure scopes FAIL); only the conservative analytic DeLong passes (13/13 PASS, worst 0.017).
- DeLong conservatism cause: critical value 2.2414 (two-sided alpha/2 quantile) used in a one-sided alpha=0.025 test; one-sided critical value is 1.96; SE not inflated. Amendment prepared, not activated; frozen procedure unchanged.
- Partial-null generators: realised within-class correlation ≈ corr² (0.81 / 0.7744), not corr, and normal constructors do not calibrate finite-population D to the boundary.
- Claim B: power 0.28 [0.23, 0.33] at n=829 and 0.75 [0.69, 0.79] at n=2,400 for L=0.010; n80 ≈ 2,663 [2,429, 2,975] per backbone; archived calibration pool 490 rows; no fresh entities.
- Consequences for E4: pre-specify one primary family for W and G at entity level; use entity-clustered intervals; do not use the unconfirmed `paired_studentized` bootstrap at a boundary; never treat zero pilot variance as proof of zero future variance; do not pool across backbones or caps; treat a low mixed yield as INCONCLUSIVE, not as evidence of absence.
- Known harness boundary defect (critic phase 1 audit): `paired.top(y, x, 0)` returns −2.0 instead of 0.0/raising; reference harness must not be reused unpatched.

## 4. Leakage-protection falsification attempts (review)

| Attack | Current protection | Residual vulnerability |
|---|---|---|
| Screens leak reference answers into features/prompts | MiniLM cosine/literal/stem screens use reference-derived data privately | Not independently reproducible by a non-blind engineer; privacy boundary is procedural only |
| Grader sees model, condition or score | Plan hides model/condition; rubric frozen before scores joined | Ordering/format must be randomized; no encoding of condition in text; not implemented |
| Outcome-driven replacement / cherry-picked draw | Pre-generation attrition under frozen reserve order; never replace on outcomes; first assigned passage only | Requires custodian to enforce; none exists |
| Alias/entity reuse across splits | 0 cluster IDs in >1 partition | 581 alias strings cross partitions, never enumerated; transitive links unverified |
| Article-level dependence | 971/1,000 calibration articles also in test; 20 and 36 repeated articles | Must ban article reuse across entities in E4; not tested |
| Cap or backbone pooling | Plan requires separate reporting | 24-token truncations in smoke (1 truncated of 64); cap equivalence unverified; 128 cap never run |
| Score-only replay passed off as E4 evidence | No E4 outcome exists in archive | Four-passage data never generated; smoke has only C0/C2 |
| Selection of "best" policy after seeing G | Rules forbid choosing scale from observed effect; precision declared first | Not enforced until an independent reviewer sees the blinded outputs |

## 5. What must be implemented and tested before any pilot evidence is admissible

1. Reference implementation of W, G, H, η, r, n0–n4 with pinned tie rules and unit tests covering fixtures 1–12 (independent hand-calculated expected values).
2. Identity digest over `(entity, question, article/condition, model revision, draw, cap)`; test that same-label row swaps and missing rows fail.
3. Leakage tests: duplicate entity/alias rejection, article reuse rejection, missing fourth passage flag, generated-token-in-feature guard, cap-mixing guard.
4. Grader-blindness fixture: shuffled conditions, stripped metadata; second-grader agreement and adjudication path; ambiguous/refusal rules.
5. Entity-level interval calibration on synthetic data before any real pilot claim (the Round 3.1 lesson); no interval procedure is declared valid until it passes its own calibration cells.

**Execution status:** all of the above: NOT EXECUTED in this audit; the only ready local asset is `bga/within.py` (W only).
