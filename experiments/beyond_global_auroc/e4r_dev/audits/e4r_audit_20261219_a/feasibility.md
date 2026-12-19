# E4-R feasibility check — protocol, eligibility, conditions for go

Run `e4r_audit_20261219_a` | 2026-12-19 | Read-only audit per `Warrant_E4R_Agent_Prompt.md` §2–§4.
Not permission to execute. No model calls, no GPU, no grading, no index construction, no code changes.

## 1. Research question and endpoint

**Question.** Can a frozen correctness probe trained only on short, question-only prompts choose a single retrieved passage that reduces the same model's failure relative to a locked, inexpensive selector, and more than a question-difficulty-only explanation?

**Proposed primary endpoint (from the master assignment).** For each backbone and each prespecified passage cap, the paired difference in failure rate:
`F − B` (locked inexpensive selector failure minus frozen-probe selector failure) across eligible entities, with a prespecified minimum important difference and interval before grading. Report both directions; do not require favorable pilot effects as a condition for scientific continuation; distinguish inadequate precision from evidence of absence.
A per-model claim requires both backbones, analogous to the Round 3.1 accord.

**Estimands per model and cap** (y = 1 failure under the frozen rubric, including refusal):
- `U`: mean failure over the four candidate passages.
- `F`: failure of the passage chosen by the frozen probe (minimum frozen failure logit over the four passage prompts), averaged uniformly over exact score ties.
- `B`: failure of the locked inexpensive passage selector (e.g., BM25 or a frozen embedding similarity ranker; must be declared before seeing grades).
- Within-question ranking `W`: mean over mixed-outcome questions of the pairwise AUC of four passage scores for failures vs successes (ties = 0.5); report eligible (mixed) questions / all complete questions and the failure-count histogram n0…n4. `W` is undefined for all-success or all-fail questions; `W = 0.5` under a question-constant score.
- Opportunity vs selection skill: for each backbone and cap, tabulate counts `n0…n4` by number of failing passages among `N` complete questions. This separates selecting the best of four from uniform choice.
- Grading-error sensitivity (to prescribe, not yet measured): for one unique selected passage, a success→failure grading flip increases uniform risk by 1/4 and selected risk by 1 for that question; report grading audit coverage.

**Key identification risk.** The probe was trained on question-only last-token activations (C0). Applying it to passaged prompts is a prompt-condition shift, not an in-domain ranking task; its scores may move with passage length, formatting or position rather than relevance. Therefore every apparent gain must be compared against: (a) uniform choice `U`, (b) locked cheap selector `B`, (c) a question-constant score (static difficulty), and (d) the W static-offset/reversal invariants already unit-tested (`tests/test_core.py:48-57`, `bga/within.py`).

## 2. Feasibility of what the pilot needs

| Requirement | Needed | Present in repo | Status |
|---|---|---|---|
| Frozen probe parameters | Weights, scaler, layer, threshold-free scoring | Qwen L26 (3584 features, sha `9387ea7a3394cf20…`), Mistral L19 (4096 features), full JSON with weights+scaler | **PASS** (parameters recoverable; B1 still blocked by missing activations/GPU replay) |
| Eight separate smoke entities | 8 entities × 4 passages, disjoint from prior partitions | Smoke split: 32 questions in 27 clusters; assignments cover all four context conditions for only 8/32 questions; max 3 distinct non-C0 passages per question | **BLOCKED** |
| 64 pilot entities | 64 entities × 4 distinct screened passages = 256 passages, alias/cluster-disjoint | Pilot split 200 questions / 156 clusters; pilot, calibration and test each have exactly 1 context passage per question; residual `remaining_unused_clean` = 2,470 items with no saved item list, cluster map or article eligibility | **BLOCKED** |
| Four-passage candidate pools | Natural retrieval of relevant + distractor passages per question | Context bank C2 = ~1,024-token **unrelated** Wikipedia passage (distractor, not retrieval); 4/4 screened C2 passages per question never archived | **BLOCKED** |
| Retrieval pipeline | Pinned corpus snapshot, retriever checkpoint, chunking, top-k, passage IDs/ranks, duplicate handling, query construction without gold leakage | No retrieval code, index, query log or corpus snapshot anywhere in repo; `sentence-transformers`/`transformers` installed but no retrieval index; Qwen cache snapshot shows only config/tokenizer (0.011 GB) | **NOT_BUILT / BLOCKED** |
| Fresh generations | 2 backbones × 4 passages × (8 smoke + 64 pilot) + short prompt | GPU `not_visible` locally (`results/inventory.json`); historical generations exist only for C0/C2/C3/C4 smoke and C0/C2 pilot | **BLOCKED** |
| Blinded grading | 2 independent human graders + adjudicator per master assignment | Sample blinded queue/keymap exists in `artifacts_smoke/`; no named graders, no E4-R rubric, no adjudication record | **BLOCKED** |
| Statistical design | Entity-cluster paired bootstrap; primary endpoint pre-declaration; tie rule; cap; MID | W code and tests exist; reference harness has paired/Accord machinery; no E4-R protocol preregistration exists (protocol `local-design-1` is explicitly `proposed_operational_details_not_preregistered`) | **CONDITIONAL** |
| Prior-art differentiation | Local verification of closest retrieval-utility and question-only probe works | Only question-only probe, Gemma transfer, Duan transfer, Shaik flip, GSM-DC, Wen, Shire, Kamath, PopQA rows are locally verified; retrieval-utility leads (eRAG, KV24, Glance, ICR, passage-utility papers, Li & Chen, Kumar) NOT retrieved | **INCONCLUSIVE** |

## 3. Conditions that must hold before any smoke authorization

1. **Eligibility freeze.** Custodian produces an explicit item-level file for the candidate pool (question IDs, cluster IDs, normalized aliases, article IDs) showing: 8 smoke entities and 64 pilot entities (or an alternative predeclared number supported by power) with ≥4 distinct retrieved passages each and zero cluster/alias/article overlap with train, dev, calibration, test, prior smoke/pilot, and previous Round 3.1 exposures. Resolve the 581 cross-partition alias strings first.
2. **Retrieval build (separate phase, not this audit).** Pin corpus revision, chunk boundaries, retriever checkpoint/digest, query construction (question-only, no gold pages/aliases/answer-conditioned filtering), top-k depth, passage IDs/ranks, duplicate handling. Record whether any query uses gold pages or answer aliases; if so, declare the design as leakage-prone or rebuild.
3. **Locked selector baseline.** Define B (cheap selector) and U (uniform) before scoring; predeclare cap and tie-breaking (including exact ties in probe logits and in retriever ranks).
4. **Scoring protocol.** Probe scores four passage prompts before the first generated token; probe never sees passage-ranking supervision; no answer features, gold aliases, or retrieval relevance labels enter probe input.
5. **Grading.** Two named blinded human graders plus an adjudicator; rubric and refusal/completeness categories frozen before releasing scores; grading-error audit on a sample.
6. **Statistics pre-declaration.** Primary endpoint (`F − B`), MID, interval method (entity-cluster bootstrap with seed), multiple-comparison allocation, stopping rule, and handling of incomplete questions (four complete grades required; missing slots block that entity).
7. **Publication and B4.** Remain NOT_CLEARED and LOCKED regardless of pilot result; venue deadline does not override gates.

## 4. Deviations and unresolved fields not yet auditable

- Pilot plan describes a 4-passage-per-question design; the archived context bank is a single-context (C2 distractor) design for pilot/calibration/test and partial multi-condition only in smoke (8/32 with all four). Any E4-R execution requires a new passage set and is a new study, not a replay.
- The probe's transfer from question-only C0 prompts to retrieved-passage prompts is itself the scientific question; results cannot be interpreted as "selection skill" without the static and cheap baselines.
- Budget: 2 backbones × 5 prompts (short C0 + four passages) × 2 caps × 8 smoke = 160 slots; pilot 2 × 5 × 2 × 64 = 1,280 slots (1,280 generations + up to 2,560 human ratings if every slot is graded; 64 × 4 = 256 passage ratings per backbone if grading only selected paths). GPU-hours and grading hours are NOT_MEASURED; no compute budget is approved in this audit.
- Entropy/margin baseline availability: a top-two margin feature was not found in stored artifacts or extraction code (only first-token entropy was referenced); treat margin as unavailable unless the engineer locates it.
