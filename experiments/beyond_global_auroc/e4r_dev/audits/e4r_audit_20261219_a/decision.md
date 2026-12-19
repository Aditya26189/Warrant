# E4-R decision — gate table and single recommendation

Run `e4r_audit_20261219_a` | 2026-12-19 | Research feasibility audit only | Publication NOT_CLEARED | B4 LOCKED
No model calls, no GPU, no network, no index construction, no code changes, no test runs, no commits/pushes.

## Headline decision

**BLOCKED — do not authorize the E4-R retrieval pilot.** The frozen probes are recoverable and the historical arithmetic replays, but the study as specified cannot execute from local resources: there is no archived four-passage-per-question pool, no retriever/index/query log, no eligible-entity manifest for eight smoke and 64 pilot entities, no local GPU, and no named blinded graders. Novelty against the closest retrieval-utility work is unverified.

## Gate table

| Gate | Status | Evidence | Consequence | Smallest recovery |
|---|---|---|---|---|
| Handoff integrity (outer/inner/ProbeIDE sums) | **PASS** | Checksum-only rerun exit 0: `outer (2, 0)`, `inner (11, 0)`, `probeide (24, 0)`; `Warrant_E4R_IDE.zip` sha256 `5f1ea129…` | Reference materials verified | None |
| Probe recovery (weights/scaler/layers) | **PASS** | Qwen L26 `9387ea7a3394cf20…`; Mistral L19 `3268c3c778548fce…`; full JSON with weights+scaler | Probe parameters available | Freeze digests in scoring manifest |
| Round 3.1 D replay | **PASS** | Qwen −0.0082, Mistral −0.0136 from stored artifacts | Baseline table valid | None |
| B1 activation/GPU reproduction | **BLOCKED** | `results/bundle.json` B1_reason | Historical execution unverified | Restore activations, GPU run, graders |
| Smoke entities (8 × 4 passages) | **BLOCKED** | 32 smoke q; only 8/32 have four context conditions; max 3 distinct non-C0 passages | No smoke feasibility | Custodian freezes 8 fresh entities × 4 passages |
| Pilot entities (64 × 4 passages) | **BLOCKED** | Pilot 200 q/156 clusters with exactly 1 context passage each; `remaining_unused_clean` 2,470 has no item-level list; 581 alias collisions | No eligible cohort | Item-level eligibility manifest; resolve alias collisions |
| Passage bank | **BLOCKED** | C2 is unrelated Wikipedia passage (`context_bank.py:4-5`); 4/4 screened C2 per q never archived | Cannot score relevance selection | Build frozen retrieval bank (separate phase) |
| Retrieval pipeline (no answer leakage) | **BLOCKED** | No retriever code/index/log/corpus snapshot in repo; no BM25/FAISS package found | Cannot form retrieved candidates | Engineer builds pinned retriever + audit leakage |
| GPU for generation | **BLOCKED** | `results/inventory.json` environment `gpu: not_visible` | Cannot run fresh generations | Provision remote GPU; lock decode |
| Blind grading workforce | **BLOCKED** | Sample blinded queue only (`artifacts_smoke/`); no graders/adjudicator named | Grades not producible | Name 2 blinded graders + adjudicator |
| W metric implementation | **PASS** | `bga/within.py`; `tests/test_core.py:48-57` | Ranking metric usable | Keep tests |
| Primary endpoint, ties, MID, stopping | **INCONCLUSIVE** | Only `protocol.json` `proposed_operational_details_not_preregistered` | Cannot score once | Predeclare before smoke |
| Prior-art novelty | **INCONCLUSIVE** | eRAG/KV24/Glance/ICR/passage-utility/Li & Chen/Kumar leads NOT_VERIFIED; local rows cover only question-only probes and transfer | Do not claim first or unique | Retrieve and audit missing sources |
| Publication / B4 | **NOT_CLEARED / LOCKED** | `results/bundle.json`: publication NOT_CLEARED; B4 LOCKED; hard_fail []; B3 RUN_ON_PREVIOUSLY_SEEN_ROWS | No clearance from this audit | Reconcile only after fresh real data |

## Strongest verified fact

Frozen Qwen (L26) and Mistral (L19) probe parameters are present in the repository, and the published Round 3.1 D values (−0.0082, −0.0136) replay from stored artifacts. The handoff archive checksum verification rerun passed with exit 0 (outer 2/2, inner 11/11, ProbeIDE 24/24, 0 mismatches).

## Strongest objection

Even if the missing pool and retrieval pipeline were built, the pilot as written compares a question-only probe applied to passaged prompts against `U` and `B`. Without the opportunity tabulation (n0…n4), the locked cheap selector, and a static-difficulty control, any apparent "selection skill" could be a prompt-format artifact or question difficulty. The study design is conditional, not yet falsifiable as specified.

## Evidence paths

`experiments/beyond_global_auroc/e4r_dev/audits/e4r_audit_20261219_a/{inventory.md,lineage.csv,prior_art.csv,feasibility.md,test_matrix.md,decision.md,manifest.md}`;
`experiments/context_transfer/manifests/`; `experiments/context_transfer/src/context_bank.py:4-5`;
`experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json`;
`experiments/beyond_global_auroc/results/inventory.json`; `results/bundle.json`.

## Next action

Custodian: produce an item-level eligibility manifest addressing the 581 alias collisions and confirming whether any fresh entities have ≥4 distinct passages. Engineer: if the custodian finds eligible entities, specify the minimal pinned retrieval setup (corpus snapshot, retriever checkpoint, top-k, passage IDs, query/leakage audit) as a separate plan before writing any index. Researcher: verify the missing prior-art sources. Then request smoke authorization with predeclared endpoint, tie rule, cheap selector and grading plan.

Stand-up of the actual pilot remains BLOCKED; no feasibility claim is made beyond the gates above.

## Scope declaration

Read-only audit. Only the seven files in this run directory were written. No repository source modified, no model/GPU calls, no network calls, no index construction, no grading, no commits or pushes. Synthetic or hypothetical numbers are labelled; no numbers here are presented as pilot results.
