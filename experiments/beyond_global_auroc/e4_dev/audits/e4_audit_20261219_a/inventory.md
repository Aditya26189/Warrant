# E4 audit inventory — versions, authorized coverage, evidence quality, missing resources

Run: `e4_audit_20261219_a` | 2026-12-19 | Scope: read-only audit per `Warrant_E4_Agent_Prompt.md` §2–§3.
No model calls, no GPU, no code changes, no simulations, no B4/fresh-label access; only these six reports were written.
Evidence tiers used below: `DIRECTLY_CHECKED` (bytes read and arithmetic recomputed this session),
`RECORDED_ONLY` (read from a repo artifact without independent recomputation), `UNAVAILABLE`.

## 1. Handoff package and versions

| Item | Value | Tier |
|---|---|---|
| `ProbeIDE.zip` SHA-256 | `aee2a8b2584d0c6b72f2d2d2a1258ce155082bcc514a208309a9b490cf560f2c` | DIRECTLY_CHECKED |
| Inner `SHA256SUMS` | 24/24 entries recomputed from archive bytes match; mismatches 0 | DIRECTLY_CHECKED |
| Embedded accord SHA-256 | `c574c56687e0b0905edc1f4f5bf11f92a38b9b73a857764f574457286e646a7a` = `protocol.json.accord_sha256` | DIRECTLY_CHECKED |
| `Warrant_E4_Pilot_Plan.md` (Downloads) SHA-256 | `54e20ac30cadd9f239d9d8bda8e925157995dee9d5bf34b0af0813fc76bcd102` | DIRECTLY_CHECKED |
| `protocol.json` | version `local-design-1`; status `proposed_operational_details_not_preregistered` | DIRECTLY_CHECKED |
| `Warrant_E4_Review.md`, `ProbePlanReview01–06` | not found in repo or Desktop/Downloads/Documents scan | UNAVAILABLE |
| Repo branch / HEAD | `exp/beyond-global-auroc` / `e1181e40ef7f` (from `results/round3_1_sha256_manifest.json`) | RECORDED_ONLY |
| Qwen checkpoint | `Qwen/Qwen2.5-7B-Instruct`, requested revision `a09a35458c702b33eeacc393d103063234e8bc28`, 28 blocks, bf16/NF4/SDPA/left-pad/greedy 24 | RECORDED_ONLY |
| Mistral checkpoint | `Mistral-7B-Instruct-v0.3`, requested revision `c170c708c41dac9275d15a8fff4eca08d52bab71`, 32 blocks, fp16/NF4/SDPA | RECORDED_ONLY |
| Resolved model/tokenizer commit hashes | `resolved_commit_hash` and tokenizer hash are `null` in the manifests inspected | DIRECTLY_CHECKED |
| Qwen frozen probe | `last_token`, layers 14–29 grid, selected L26, C=1e-4, seed 1729, 3584 features, sha `9387ea7a…`; dev AUROC L26 0.84235, L23 0.84165 | DIRECTLY_CHECKED |
| Mistral frozen probe | `last_token`, layers 14–31 grid, selected L19, C=1e-4, seed 1729, 4096 features, sha `3268c3c7…`; dev AUROC L19 0.84272, L29 0.82433 | DIRECTLY_CHECKED |

## 2. Authorized coverage (what this audit could and did verify)

- Population arithmetic: 5,302 clean items; 800 train + 200 source dev + 600 calibration + 1,000 test + 32 smoke + 200 pilot = 2,832 assigned; residual 2,470 recorded as `remaining_unused_clean` (`experiments/context_transfer/manifests/dataset_lineage_manifest.json:35-38`). Split leakage: 0 cluster IDs in >1 partition, 581 normalized alias strings in >1 partition (never enumerated as entities).
- Qwen and Mistral test summaries: `eval_test_last_token.json` on disk, `n_clusters = 829`; protocol targets recomputed from stored per-item scores.
- Four-passage coverage: all six `assignments_*.json` have at most one distinct passage per `(question, condition)`; smoke is 32 questions × {C0, C2} = 64 slots (134 prompt rows), not four passages per question. E4 within-question has **zero archived coverage**.
- Probe layer convention: `experiments/context_transfer/src/extraction.py:291` registers `blocks[layer_idx - 1]`; `inventory.json` `layer_hook` keeps weights labeled L26 and records 26/28 = 0.9286 ≠ 0.81 (26/32 = 0.8125 is an arithmetic coincidence, not evidence).
- Read-only network checks for prior-art identity only: arXiv abs pages for 2610.00296 and 2404.13781 returned HTTP 200; OpenReview forum page returned a JS shell (HTTP 200) and OpenReview API returned HTTP 403.
- No test suite was run in this audit (no source file changed). The shell was restricted partway through by an unanswered approval for an out-of-project path; all subsequent evidence came from file-read tools.

## 3. Evidence quality and known limits

- Arm's-length provenance does not exist: no independent custodian, no human grades, and the B1/lineage facts are self-attested by artifacts produced in the same workspace.
- `resolved_commit_hash` is absent, so the actual model snapshot used for archived AUCs cannot be proven from the archive.
- Mistral formal artifacts record `float16` (NF4); the Qwen smoke manifest records `bfloat16`. Dtype heterogeneity is recorded, not resolved here.
- Paper text "L26 (81% depth)" (`experiments/context_transfer/paper/main.tex`) conflicts with 26/28 = 92.86%; weights are L26 and this audit does not guess the intended layer.
- Round 3.1 statistics remain as decided: Claim A inference-validity FAIL (bootstrap boundary undercoverage), DeLong conservative (crit 2.2414 vs one-sided 1.96; amendment prepared, not activated), Claim B underpowered at n=829/2400 (0.28/0.75 at L=0.010), n80 ≈ 2,663 > 490 archived calibration pool; publication **NOT_CLEARED**; B4 **LOCKED**.

## 4. Commands executed this session (read-only)

- `python -c` (hashlib over `ProbeIDE.zip`; zip member SHA-256 vs `SHA256SUMS`).
- `python -c` (zipfile reads of `protocol.json`, `SHA256SUMS`, `PLAN.md`, `AGENTS.md`).
- `python -c` (JSON reads of `eval_test_last_token.json` ×2, `frozen_source_last_token.json` ×2, `assignments_smoke.json`, `bundle.json`, `inventory.json`, `round3_1_verification_checks.json`).
- `urllib.request.urlopen` (arXiv abs pages; OpenReview forum page).

## 5. Missing resources (recorded in `results/inventory.json` `missing_inputs`)

Activation matrices to refit the source probe; local GPU and pinned model snapshots for generation replay; K=4 screened passages with generation records; separately executed 128-token generations; a fresh entity list disjoint from every historical exposure (including the 2,470 unassigned remainder); PopQA rows with overlap removal; two human graders and a tie-breaker; an independent custodian outside this filesystem.
