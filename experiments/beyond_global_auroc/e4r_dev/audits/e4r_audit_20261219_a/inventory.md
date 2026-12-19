# E4-R audit inventory — inputs, versions, evidence coverage, missing resources

Run `e4r_audit_20261219_a` | 2026-12-19 | Read-only audit for `Warrant_E4R_Agent_Prompt.md` §1–§5.
No code changes, no model/GPU calls, no network calls, no test runs, no index construction, no commits, no pushes.
Publication remains NOT_CLEARED; B4 remains LOCKED.

## 1. Handoff inputs (checksum loop output; combined-check exit unresolved)

| Artifact | Bytes | SHA-256 | Verification |
|---|---|---|---|
| `Warrant_E4R_IDE.zip` (repo root) | 635,508 | `5f1ea129c06b422f652e99cacb6aff0c78e3be86140192406a41cb82a86f85e0` | hash computed from the file; outer `SHA256SUMS` lists two entries, 2/2 values match |
| `Warrant_E4R_Agent_Prompt.md` | 17,177 | `edaf2030da3f51c339c69d2559e4ce68a6d9ee5d2768ccdc84063edb711154df` | matches outer `SHA256SUMS` |
| nested `Warrant_E4_IDE_v1.1.zip` | 628,123 | `ed4160d7a5d5f71b5fbba27af6408f94db538b5ed3f0118c8a87bc8c8441fb68` | matches outer `SHA256SUMS`; inner `SHA256SUMS` loop printed 11 checked, 0 mismatches |
| nested `Warrant_E4_Pilot_Plan.md` | — | `54e20ac30cadd9f239d9d8bda8e925157995dee9d5bf34b0af0813fc76bcd102` | listed in inner `SHA256SUMS`; value taken from the inner archive earlier |
| nested `ProbeIDE.zip` | 610,981 | — | `SHA256SUMS` loop printed 24 checked, 0 mismatches |
| archive reviews | — | — | `Warrant_E4_Review.md` (5,533 B), `ProbePlanReview01–06` (4,189 / 4,142 / 2,535 / 2,754 / 2,577 / 3,633 B), `Manuscript_Check.md` (2,998 B) read this run |

Checksum verification rerun (checksum-only, UTF-8, exit 0): `outer (2, 0)`, `inner (11, 0)`, `probeide (24, 0)`; `Warrant_E4R_IDE.zip` sha256 `5f1ea129c06b422f652e99cacb6aff0c78e3be86140192406a41cb82a86f85e0`, `Warrant_E4R_Agent_Prompt.md` sha256 `edaf2030da3f51c339c69d2559e4ce68a6d9ee5d2768ccdc84063edb711154df`, `Warrant_E4_Pilot_Plan.md` sha256 `54e20ac30cadd9f239d9d8bda8e925157995dee9d5bf34b0af0813fc76bcd102`. An earlier combined command that also printed the reference docs exited 1; the clean checksum rerun supersedes it.

`protocol.json` (inside ProbeIDE.zip): `version = "local-design-1"`, `status = "proposed_operational_details_not_preregistered"`.
Archive `Warrant_E4_Review.md`, `ProbePlanReview01–06`, `Manuscript_Check.md` are explicitly advisory; the original pilot plan and accord are unchanged.
Extracted reference harness copy (not modified, not executed): `experiments/beyond_global_auroc/reference_harness/` (AGENTS.md, PLAN.md, protocol.json, harness/, evidence/).

## 2. Round 3.1 study assets present in the repository

| Asset | Path | State |
|---|---|---|
| Frozen Qwen probe | `experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json` (2,040,508 B, `9387ea7a3394cf20…`) | selected L26, C=1e-4, 3584 features, dev AUROC 0.84235; weights + scaler stored |
| Frozen Mistral probe | `experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json` | selected L19, C=1e-4, 4096 features, dev AUROC 0.84272; weights + scaler stored |
| Published eval artifacts | `artifacts/eval_test_last_token.json` (Qwen and Mistral) | Qwen D −0.0082; Mistral D −0.0136; 829 rows each, transitions 280/105/33/411 and 409/110/30/280 |
| Baselines/sensitivity | `artifacts/test_baselines_and_sensitivity.json` | present |
| Context bank | `experiments/context_transfer/src/context_bank.py` | C0 = question-only prompt; C2 = ~1,024-token **unrelated** public Wikipedia passage prepended (not retrieval of evidence) |
| Hidden-state extraction | `experiments/context_transfer/src/extraction.py:291` | hook registers `blocks[layer_idx - 1]`; weights stay labelled L26 |
| Within-question ranking metric W | `bga/within.py`; `tests/test_core.py:48-57` | implemented and unit-tested previously (20 tests passed, prior session) |
| Smoke bundle | `artifacts_smoke/` (`grading_summary.json`, `blind_adjudication_queue.json`, `blind_adjudication_keymap.json`, `generations.jsonl`) | 134 assignment rows, 32 questions, 64 valid slots |

## 3. Data partitions and coverage (computed this run from `manifests/`, aggregates only)

| Split | Rows | Unique questions | Unique clusters | Context passages per question |
|---|---|---|---|---|
| smoke | 32 | 32 | 27 | 1–3 (see below) |
| pilot | 200 | 200 | 156 | exactly 1 |
| calibration | 600 | 600 | — | exactly 1 |
| test | 1,000 | 1,000 | — | exactly 1 |
| train / source dev | 800 / 200 | — | — | — (prior audit) |

Pool 5,302; assigned 2,832; `remaining_unused_clean` 2,470 (`dataset_lineage_manifest.json:38`, computed as pool minus seen question IDs, with no per-item residual list saved).
Cluster IDs shared across partitions: 0 (prior audit). Normalized alias strings shared across partitions: 581 (prior audit).

Smoke assignment (`assignments_smoke.json`, 134 rows) — condition sets per question:
- 22 questions: {C0, C1, C2, C4}
- 8 questions: {C0, C1, C2, C3, C4} (all four context conditions)
- 2 questions: {C0, C2, C4}
Distinct non-C0 passages per question: 2 for 22 questions, 3 for 8, 1 for 2. Distinct articles per question: 1 for 24, 2 for 8.
**Conclusion: only 8 of 32 smoke questions have four context slots, and pilot/calibration/test have one context passage per question. No archived four-passage-per-question pool exists in any partition.**

Corpus/article capacity (prior audit `e4_dev/audits/e4_audit_20261219_a/`): 14,692 parsed articles, 3,600 passages (C0 2,545; C1–C4 1,032–1,055); 4/4 screened C2 passages never archived.
`remaining_unused_clean` = 2,470 counts items, not eligibility-verified entities or distinct articles; no list of those items is saved.

## 4. Retrieval, generation and grading resources

| Resource | Finding | Evidence |
|---|---|---|
| Retrieval code / index / query log / corpus snapshot | **NOT FOUND** in repository source (no bm25, faiss, sentence-transformers retriever, DPR/Contriever, reranker, or passage-ranking log) | repo-wide text search |
| Retriever package | `sentence-transformers`, `transformers`, `torch`, `datasets`, `nltk`, `scikit-learn` installed; no BM25/FAISS package found | `importlib.metadata` listing |
| Local HF cache | `models--Qwen--Qwen2.5-7B-Instruct` snapshot `a09a35458c70` contains only config/tokenizer files (0.011 GB); `models--microsoft--Multilingual-MiniLM-L12-H384` entry present; full enumeration of weight files not completed (shell blocked mid-check) | HF cache listing |
| GPU | `not_visible` | `experiments/beyond_global_auroc/results/inventory.json` |
| Human graders | none named; no fresh grading worksheet or adjudication record for E4-R | repo search |
| Venue deadline pressure | none overrides gates (Insights 2027 @ NAACL deadline 2027-02-05 recorded in prior audit as context only) | prior audit |

## 5. Round 3.1 status carried forward (unchanged)

- Claim A inference-validity FAIL (entity-cluster bootstrap boundary undercoverage); DeLong conservative (crit 2.2414 vs one-sided 1.96).
- Publication `NOT_CLEARED`; `B4_fresh_confirmation` LOCKED; `hard_fail` []; `E4_within_question_real` BLOCKED; B3 RUN_ON_PREVIOUSLY_SEEN_ROWS (`results/bundle.json`).
- E4 prior audit verdict: BLOCKED. This E4-R audit adds the retrieval-specific checks; it does not lift any gate.

## 6. Unavailable / unresolved resources

- Full texts for the E4-R overlap leads (KV24, Zhou `2610.00296` §3.1, Glance `2610.40454`, ICR `2410.02642`, passage utility `2502.18108` / `2510.11358`, eRAG `2404.13781`, retrieval benefit `2604.07985`, Li & Chen `2026.insights-1.11`, Kumar Insights 2026) are not retrievable offline; only the Zhou title/metadata was directly checked earlier. Marked NOT_VERIFIED in `prior_art.csv`.
- The full local HF cache enumeration and output-file digests could not be computed because shell commands were refused by the approval gate after a denied out-of-project cache read; see `manifest.md` for the exact command.
