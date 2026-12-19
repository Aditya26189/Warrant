# E4-R test matrix — required checks, evidence, missing tests, consequences

Run `e4r_audit_20261219_a` | 2026-12-19 | Status wording: PASS / FAIL / BLOCKED / INCONCLUSIVE. Future quantities are NOT_MEASURED.
Evidence types: FILE (repo artifact), COMPUTED (this run), PRIOR_AUDIT (verified earlier in `e4_dev/audits/e4_audit_20261219_a`), EXTERNAL_NOT_RETRIEVED.

| # | Gate / check | Status | Evidence (path, key, line/digest) | Consequence if failed | Smallest recovery action |
|---|---|---|---|---|---|
| B0 | Handoff archive integrity | **PASS** | COMPUTED: `Warrant_E4R_IDE.zip` sha256 `5f1ea129…`; outer `SHA256SUMS` 2/2; inner zip `ed4160d7…`; inner sums 11/11; `ProbeIDE.zip` sums 24/24 | Cannot trust frozen reference | Re-download the archive |
| B0b | Frozen probe recovery | **PASS** | FILE: Qwen `artifacts/source_model/frozen_source_last_token.json` (2,040,508 B, `9387ea7a3394cf20…`, L26, 3584 feats); Mistral L19, 4096 feats; weights+scaler stored | No baseline; no probe for E4-R | Freeze weights+scaler digest in scoring manifest |
| B0c | Round 3.1 published D replay | **PASS** | PRIOR_AUDIT: Qwen D −0.0082, Mistral D −0.0136 from `eval_test_last_token.json`; 829 rows each | Published table can't be trusted as baseline | None |
| B1 | Activation/GPU replay of probe | **BLOCKED** | FILE: `results/bundle.json` B1_reason: activations, GPU generation, grader re-execution absent; B1 BLOCKED | Historical claims remain unverified beyond table arithmetic | Restore activations + GPU run + graders, or accept as unreproduced |
| E-R1 | Eight separate smoke entities | **BLOCKED** | COMPUTED: smoke 32 q / 27 clusters; only 8/32 have all four context conditions; pilot/cal/test have 1 context passage per q | Smoke cannot test four-passage selection | Custodian freezes 8 fresh entities with ≥4 distinct passages and zero overlap |
| E-R2 | 64 pilot entities with 4 passages | **BLOCKED** | FILE: `remaining_unused_clean` 2,470 items only; 581 alias strings across partitions; 0 cluster overlap; no per-item residual file | No eligible pilot cohort | Produce item-level eligibility manifest; resolve alias collisions; predeclare N |
| E-R3 | Article/passage capacity | **BLOCKED** | PRIOR_AUDIT: 14,692 articles parsed, 3,600 passages (C0 2,545; C1–C4 1,032–1,055); 4/4 screened C2 per question never archived; C2 = unrelated Wikipedia passage (`context_bank.py:4-5`) | No four-passage bank exists | Build and freeze a retrieval passage bank (separate phase) |
| E-R4 | Retrieval pipeline without answer leakage | **BLOCKED** | COMPUTED: no retriever code/index/query log/corpus snapshot in repo; `sentence-transformers` installed, no index; HF snapshot shows config/tokenizer only | Cannot generate retrieved candidates; leakage status unknown | Engineer builds and documents pinned corpus/retriever/top-k/passage IDs; audit for gold leakage |
| E-R5 | Fresh generations (GPU) | **BLOCKED** | FILE: `results/inventory.json` environment `gpu: not_visible` | Cannot run C0+4-passage generations locally | Provision GPU/remote runner; lock decode policy |
| E-R6 | Blind human grading | **BLOCKED** | FILE: `artifacts_smoke/blind_adjudication_queue.json` exists as sample; no named graders/adjudicator | Grades fabricated or single-grader | Name 2 blinded graders + adjudicator; freeze rubric |
| E-R7 | Within-question W implementation | **PASS** | FILE: `bga/within.py`; `tests/test_core.py:48-57` tests static offset, reversal, undefined all-stable | W would be undefined or miscomputed | Keep existing tests |
| E-R8 | Opportunity tabulation n0…n4 | **NOT_RUN (future data)** | Specification in `Warrant_E4R_Agent_Prompt.md` §4 criterion 1 | Cannot separate opportunity from skill | Predeclare table; compute after grades |
| E-R9 | Primary endpoint `F − B` + interval | **NOT_MEASURED** | Master §4 criterion 7; no pilot data exist | Cannot claim effect or precision | Predeclare MID, bootstrap seed, model/cap allocation |
| E-R10 | Static / cheap-selector controls | **NOT_RUN (future data)** | PLAN.md §2 (U, B, static difficulty); no selector B defined yet | Apparent gain may be difficulty-only | Lock B and U before scoring |
| E-R11 | Tie handling in probe selection | **BLOCKED (unresolved field)** | Master §4 criterion 5 requires uniform averaging over exact score ties; no tie rule or data yet | Hidden tie-breaking inflates F or B | Predeclare exact tie rule and logging |
| E-R12 | Grading-error sensitivity | **NOT_RUN** | Master §4 criterion 2 (success→failure flip: +1/4 uniform risk, +1 selected risk) | Grading noise could reverse sign | Audit grading on sample; report flip sensitivity |
| E-R13 | Probe transfer vs C0 in-domain check | **INCONCLUSIVE** | FILE: C0 vs C2 AUROC exists (`eval_test_last_token.json`: Qwen C0 0.8053, C2 0.8224; Mistral 0.7416, 0.7652) but no per-passage scores | Probe may rank by prompt artifact | Run smoke; compare W to 0.5 and static-offset invariants |
| E-R14 | Prior-art novelty verification | **INCONCLUSIVE** | FILE: local verified rows in `prior_art.csv`; eRAG/KV24/Glance/ICR/passage-utility leads NOT_VERIFIED (full texts inaccessible) | Novelty claim unsupported | Retrieve and audit the six missing sources before any novelty claim |
| E-R15 | Publication / B4 gates | **UNCHANGED: NOT_CLEARED / LOCKED** | FILE: `results/bundle.json` publication NOT_CLEARED; B4 LOCKED; hard_fail []; E4_within_question_real BLOCKED; B3 RUN_ON_PREVIOUSLY_SEEN_ROWS | Premature clearance | Keep locked; reconcile after real fresh data |

## Required tests to author when a pipeline exists (not written in this audit)

- Deterministic seed and digest checks on passage IDs/ranks; fail on missing slot or duplicate passage.
- Leakage tests: query cannot contain gold answer aliases; probe feature vector cannot include answer tokens or retrieval scores.
- Tie tests: exact score ties produce uniform averaged F; rank ties in B produce fractional allocation at fixed k.
- Static-control tests: W = 0.5 for a question-constant score; invariance to question offsets; reversal under a negative-slope label flip.
- Entity-cluster bootstrap: resample clusters, not rows; recompute all paired statistics per draw.
- Grading-error injection: one flip changes uniform risk by 1/4 and selected risk per the declared formula.
