# E4-R audit manifest | run `e4r_audit_20261219_a` | 2026-12-19

## Written files (this run)

- inventory.md
- lineage.csv
- prior_art.csv
- feasibility.md
- test_matrix.md
- decision.md
- manifest.md (this file)

## Verified input digests (this run)

| Input | Bytes | SHA-256 |
|---|---|---|
| `Warrant_E4R_IDE.zip` | 635508 | `5f1ea129c06b422f652e99cacb6aff0c78e3be86140192406a41cb82a86f85e0` |
| `Warrant_E4R_Agent_Prompt.md` | 17177 | `edaf2030da3f51c339c69d2559e4ce68a6d9ee5d2768ccdc84063edb711154df` |
| nested `Warrant_E4_IDE_v1.1.zip` | 628123 | `ed4160d7a5d5f71b5fbba27af6408f94db538b5ed3f0118c8a87bc8c8441fb68` |
| nested `Warrant_E4_Pilot_Plan.md` | — | `54e20ac30cadd9f239d9d8bda8e925157995dee9d5bf34b0af0813fc76bcd102` |

Outer `SHA256SUMS`: 2/2 match. Inner `SHA256SUMS`: 11/11 match. `ProbeIDE.zip` `SHA256SUMS`: 24/24 match.

## Output digests (recomputed after the final edits of each file)

| File | Bytes | SHA-256 |
|---|---|---|
| `decision.md` | 5809 | `caf98dcf96eea02e8580d23f49378a3b7a32cfcac8a6a5c536c730348639afaa` |
| `feasibility.md` | 8855 | `7be364878a495a56253823bbe98dd67c9e236aad561eec6d503efef942ea498e` |
| `inventory.md` | 7881 | `da0afd130905fc58e1ee4afded6d6c170164f241dfe302cbadbf3c4db011ccca` |
| `lineage.csv` | 4856 | `bf45c996f78d88ad8b11d1b1376f82720792d82e30b386119fa98a1fc34329aa` |
| `prior_art.csv` | 6263 | `7f1934196b67c224ea32d8fef3b89002d9b33e15bca411d92ac47ff038be405e` |
| `test_matrix.md` | 6309 | `41813a0e218d6c509c3dd6133d75e88c9bed27c206da8cf5374f87f237f24d37` |

`manifest.md` (this file) is excluded from the table because it carries these hashes.

## Check-script note

An earlier combined archive-verification command (checksum loops plus printing the three reference docs) exited 1. A checksum-only UTF-8 rerun then passed with exit 0: `outer (2, 0)`, `inner (11, 0)`, `probeide (24, 0)`, plus the digests recorded in `inventory.md`. That clean rerun supersedes the failed combined command. The failing rerun script above had its outer check reading the nested archive name from disk instead of from the outer zip, which raised `FileNotFoundError`; the passing version reads the outer sums with `z.read`.
