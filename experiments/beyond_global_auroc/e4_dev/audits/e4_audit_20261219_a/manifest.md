# E4 audit manifest — run e4_audit_20261219_a

2026-12-19. Scope: read-only audit; the only files written in this run are the six reports below in this directory.

## Handoff integrity (recomputed this audit, DIRECTLY_CHECKED)

| Item | SHA-256 |
|---|---|
| `ProbeIDE.zip` (repo root copy = Downloads copy, byte-identical) | `aee2a8b2584d0c6b72f2d2d2a1258ce155082bcc514a208309a9b490cf560f2c` |
| Inner `SHA256SUMS` entries (24 files incl. `PLAN.md`, `protocol.json`, `harness/*`) | 24/24 recomputed from archive bytes match; mismatches 0 |
| Accord embedded in `harness/Accord.md` | `c574c56687e0b0905edc1f4f5bf11f92a38b9b73a857764f574457286e646a7a` (matches `protocol.json.accord_sha256`) |
| `Warrant_E4_Pilot_Plan.md` (Downloads) | `54e20ac30cadd9f239d9d8bda8e925157995dee9d5bf34b0af0813fc76bcd102` |

## Audit deliverables

| File | Bytes | SHA-256 |
|---|---|---|
| `inventory.md` | 5878 | PENDING — see note |
| `lineage.csv` | 4476 | PENDING — see note |
| `prior_art.csv` | 3183 | PENDING — see note |
| `pilot_spec.md` | 8858 | PENDING — see note |
| `test_matrix.md` | 7712 | PENDING — see note |
| `decision.md` | 7427 | PENDING — see note |
| `manifest.md` | this file | PENDING — see note |

Note: the sandbox shell stopped executing commands partway through this audit; in the follow-up turn every shell command was again refused by the approval gate before it ran, so the hashes of the deliverables and the Semantic Scholar retry could not be executed. Sizes above are from the directory listing after the final edits (the previous 7668 figure for `test_matrix.md` predates the last edit). The SHA-256 column remains uncomputed until the shell is available; compute with, from `experiments/beyond_global_auroc/e4_dev/audits/e4_audit_20261219_a`:

```
python -c "import hashlib,os;[print(f, hashlib.sha256(open(f,'rb').read()).hexdigest()) for f in sorted(os.listdir('.')) if os.path.isfile(f)]"
```

## Key evidence files referenced (unchanged this audit)

- `experiments/context_transfer/artifacts/eval_test_last_token.json` (Qwen CR_829 summaries)
- `experiments/context_transfer_mistral/artifacts/eval_test_last_token.json` (Mistral CR_829 summaries)
- `experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json` (L26, C=1e-4)
- `experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json` (L19, C=1e-4)
- `experiments/context_transfer/manifests/assignments_{smoke,pilot,dev,calibration,test,train}.json`
- `experiments/context_transfer/manifests/dataset_lineage_manifest.json` (`remaining_unused_clean: 2470`)
- `experiments/beyond_global_auroc/results/{inventory,bundle,round3_1_recovery_matrix,round3_1_verification_checks}.json`
- `experiments/beyond_global_auroc/reports/{inventory,publication_readiness,round3_decision,round3_verification}.md`
- `experiments/beyond_global_auroc/bga/within.py`, `tests/test_core.py` (W implementation and tests)
- `experiments/context_transfer/src/extraction.py` (hook registration, line 291)
- `experiments/beyond_global_auroc/prior_art.csv` (25 rows; none of the five target sources)

## Not done in this audit (by scope or blockage)

No model calls or GPU use; no human-grader contact; no spending; no commits, pushes or configuration changes; no new simulations; no fresh-cohort or B4 access; no test suite execution (no source file changed); hashes of the deliverables (command above); retrieval of the five target papers' full texts (Zhou §3.1, eRAG, KV24, Li & Chen, Kumar — arXiv/OpenReview/Semantic Scholar rate limits and bot blocks).
