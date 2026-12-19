# E4 decision — gate table and single recommendation

Run `e4_audit_20261219_a` | 2026-12-19 | Development E4 only, NOT_CLEARED | B4 LOCKED |
No model calls, no GPU, no human-grader contact, no code changes, no commits/pushes.
Tags: PASS / FAIL / BLOCKED / INCONCLUSIVE; future quantities are NOT_MEASURED.

## Single recommendation

**BLOCKED** — do not start the 8-entity smoke or the 64-entity pilot under this handoff.
The original-transfer E4 question is unresolved by accessible prior art and the archive has zero four-passage coverage (so this is not a STOP), but the independent boundary, pinned snapshots, human grading chain and four-passage candidate pool that the pilot requires do not exist. The next concrete action is to obtain, from the custodian side, a frozen candidate pool with four distinct screened unused articles per entity, alias/transitive resolution, resolved model-snapshot records, and two named blinded graders plus an adjudicator; only then can a separate smoke-execution authorization be requested.

## Gate table

| Gate | Verdict | Evidence | Consequence | Smallest missing dependency |
|---|---|---|---|---|
| B0 arithmetic (protocol targets) | **PASS** | Archived per-item cluster means: Qwen c0 0.8052709→0.8053; s0|y1 0.8224360→0.8224; c2 0.8142073→0.8142; D −0.0082287→−0.0082. Mistral 0.7416061→0.7416; 0.7652065→0.7652; 0.7516500→0.7517; D −0.0135564→−0.0136. Transitions Qwen 280/105/33/411, Mistral 409/110/30/280 (each sums to 829). Caution: printed 0.7517−0.7652 = −0.0135, 0.0001 from the protocol's −0.0136 (rounding order) | Historical table numerically consistent; supports B0 only | none for arithmetic; report unrounded D |
| B1 full reconstruction | **BLOCKED** | `results/bundle.json:2010-2012`: unrounded scores + probe declaration replay the published table, but activations, GPU generation and grader re-execution are absent; resolved revision/tokenizer hashes null in manifests; B1 reason: "A numeric match does not pass B1" | No independent regeneration; E4 cannot inherit B1 clearance | GPU + pinned snapshots; activation replay; grader re-execution |
| Split lineage (question IDs) | **PASS (scoped)** | 2,832 = 800+200+600+1000+32+200; 0 cluster IDs in >1 partition; 5,302 pool; 2,470 residual = `remaining_unused_clean` (sequence-exact arithmetic) | No evidence of question-ID leakage across partitions | none |
| Entity eligibility / fresh pool | **BLOCKED** | 581 alias strings in >1 partition, never enumerated; 971/1,000 calibration articles also in test; 20 and 36 repeated articles; 2,470 residual not shown eligible; no custodian outside filesystem | Cannot declare four fresh passages per entity; E4/B4 entity-disjointness unproven | Independent custodian; alias/transitive resolution; frozen ≥4 distinct screened unused articles per entity |
| Four-passage coverage (archive) | **BLOCKED** | Max 1 distinct passage per (question, condition) across all six assignment manifests; smoke 64 slots = 32×(C0,C2), one C2 passage each; inventory `missing_inputs`: "K=4 screened passages with generation records" | W and G for four passages cannot be computed from any existing data; no E4 outcome exists | New GPU generation run (pilot) under frozen spec |
| Probe lineage (local artifacts) | **PASS with correction** | Qwen `frozen_source_last_token.json`: selected L26, C=1e-4, 3584 features, sha 9387ea7a…, dev 0.84235 (L23 0.84165); Mistral: L19, C=1e-4, 4096 features, sha 3268c3c7…, dev 0.84272 (L29 0.82433); hook = blocks[layer_idx-1] (`extraction.py:291`); `inventory.json` layer_hook keeps L26; 26/28 = 0.9286 ≠ 0.81 (26/32 = 0.8125 is coincidence) | Weights are recoverable and unambiguous for local use; paper's "81%" is a documentation error | Resolved checkpoint/tokenizer revision records; doc correction only |
| Pre-generation scorer integrity (definitions) | **INCONCLUSIVE** | `bga/within.py` implements W only (ties 0.5, undefined when no mixed), covered by `tests/test_core.py:48-57` for offset/reversal/undefined. G, H, η, identity digest and fixtures 1–12 are not implemented/tested; W alone gives 0.5 for both G=−0.5 and G=+0.5 fixtures | Cannot run pilot scoring; W-only reporting would be misleading | Implement + pass fixtures 1–12 with independent reference values; digest; leakage guards |
| Comparator feasibility | **INCONCLUSIVE** | Historical text/entropy/short comparators exist for single-passage conditions; no four-passage comparator definition or generation logs on disk | Without short-prompt, text and entropy controls, G could be wrongly attributed to the probe | Freeze comparator definitions; new generation logs; smoke timing |
| Grading capacity | **BLOCKED** | Zero human grades on disk; smoke `grading_summary.json` automated only (64/64 valid; 6 ambiguous; 1 truncated; 3 strict-vs-primary disagreements) | No blinded adjudicated labels; pilot evidence inadmissible | Two independent blinded human graders + adjudicator; frozen rubric |
| Smoke resources | **BLOCKED** | No GPU/model calls authorized in this handoff; checkpoints not on disk (`inventory.json` `missing_inputs`); only a recorded T4 timing anchor (Mistral fp16 4.18 s/C2) | No timing, no 8-entity smoke, no cost or variance evidence | Separate execution authorization + GPU session + pinned snapshots; measured smoke timing |
| Novelty / overlap | **INCONCLUSIVE** | Zhou arXiv:2610.00296 title DIRECTLY_CHECKED live ("Certainty Is Not Just Correctness: Rethinking Token-Level Certainty in LLM Reasoning"; §3.1 not audited); eRAG page HTTP 200, content not audited; KV24 OpenReview forum JS shell, API HTTP 403; Li & Chen / Kumar (Insights 2026) not retrieved | Cannot claim novelty or non-overlap; repo already credits Zhou for equal-weight within-question AUROC — never claim W as invention | Fetch and read the five originals; resolve KV24 overlap; independent novelty check before venue claim |
| Publication / B4 | **NOT_CLEARED / LOCKED (unchanged)** | `results/bundle.json` gates: publication NOT_CLEARED; B4_fresh_confirmation LOCKED; hard_fail [] | No venue claim or submission action; the primary target (Insights 2027 @ NAACL, 4-page archival, deadline 2027-02-05) and backup RANLP 2027 are recorded intent only; deadlines do not override accord/§7 conditions | Independent validation, external replication, clean replay, human review; none present |

## What can now be asserted

Ascertainable: handoff integrity (ProbeIDE.zip SHA-256 matches; 24/24 inner hashes match; accord hash matches protocol); B0 arithmetic reproduces; split arithmetic sums exactly and 2,470 is explained as `remaining_unused_clean`, not corruption; the probe artifacts are Qwen L26/C1e-4 and Mistral L19/C1e-4; four-passage data never existed in the archive; no human grades or custodian exist.

Not established / NOT_MEASURED: entity-disjoint eligibility of the 2,470 remainder; resolved model snapshots; E4 W, G, or any outcome (future quantities); any novelty gap against KV24 or the Insights 2026 papers; GPU cost; human grading reliability.

## Boundary line

Read-only audit; only these six reports were written in this run directory. No model calls, GPU use, human/committee contact, spending, commits, pushes, configuration changes, new simulations, fresh-cohort access, or B4 access occurred. Publication clearance remains NOT_CLEARED; B4 remains LOCKED; the Accord and Round 3.1 stop are unchanged.
