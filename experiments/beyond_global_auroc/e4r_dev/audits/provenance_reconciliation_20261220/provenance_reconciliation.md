# Provenance Reconciliation Report (Qwen & Upstream Artifacts)

- **Generated (UTC)**: `2026-12-20T17:40:22Z`
- **Scope**: Read-only audit of committed protocols, manifests, retained `train`/`dev` probe fitting, model manifests, and local HF cache metadata; **zero historical `test` reopening for tuning, zero `B4` access, zero GPU runs, zero spend**.

## 1. Provenance Dispositions

| Provenance Question | Prior Status (`phase3a_closure.md` / `recovery.md`) | Updated Status | Cryptographic / Empirical Basis |
|---|---|---|---|
| Qwen `PROTOCOL.md` probe (`5e5d2589...` L26 / `a497bd3d...` L23) vs final (`9387ea7a...` / `75ac1857...`) | `UNRESOLVED` | **RESOLVED_EXACT** | `git diff 8bc398e..15b462a` on `05_fit_and_calibrate.py`/configs/manifests/`src/{probes,calibration,data_lineage}.py` is empty; re-running with `--cal-partition dev --cluster-rep-calibration` on retained repaired `train`+`dev` reproduces both `5e5d2589...` and `a497bd3d...` verbatim (`CRLF`), with identical `probe_state`, `shared_layer_pooling_models`, and `grid_search`; only the 7 `np_calibration*` keys changed when `--cal-partition calibration` overwrote the file at `2026-12-15T20:21:12Z`. |
| Qwen `chat_template_sha256` & runtime prompt reconstruction | `MISSING` (`null`) | **RESOLVED_EXACT** | Upstream `Qwen/Qwen2.5-7B-Instruct@a09a35458c702b33eeacc393d103063234e8bc28` `tokenizer_config.json` (`5b5d4f65d0ac...`) yields `chat_template_sha256 = cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`; verified static `formatted_prompt` SHA parity (`7198/7198` across 9 manifest files) alongside separate local `AutoTokenizer.apply_chat_template` verification (`7,198 / 7,198` rows across all 9 Qwen manifests, `6,734` excluding `mandatory` subsets) and Kaggle `_reconstruct_prompts` checks. |
| `resolved_commit_hash` / `tokenizer_commit_hash = null` (`Qwen`) | `UNRESOLVED` | **RESOLVED_EXACT_PRODUCTION_ONLY** | `transformers 5.20.2` omits `_commit_hash` on cached loads (`src/extraction.py`), while post-smoke runs logged `snapshot_cache_verified = true` against `a09a3545...` plus exact upstream `config.json` (`7463bb0ea783...`) and `model.safetensors.index.json` (`624bf7c47cd1...`). Initial 64-slot `artifacts_smoke` pre-dated `CT-009` snapshot logging. |
| Qwen individual `.safetensors` shard SHA-256s at Kaggle load time | `UNRECORDED` | **UNLOGGED_AT_LOAD_TIME** | Qwen `08_prepare_kaggle_bundle.py` did not hash individual weight shards on load (unlike Mistral); supported indirectly by index SHA `624bf7c4...`, `Loading weights: 339/339`, consistent VRAM `5548.17 MB`, and `max_relative_l2 = 0.0`. |
| Mistral upstream snapshot, shards, config, and chat template | `PARTIAL` (`commit_hash=null`) | **RESOLVED_EXACT** | All 6 Mistral sessions match upstream `config.json` (`affafc6478ec...`), `index.json` (`e489ba553b87...`), `chat_template` (`e16746b40344...`), all 3 `.safetensors` LFS OIDs, and `4264/4264` manifest prompt hashes across 5 files. |
| Cross-model precision (`NF4/bfloat16` Qwen vs `NF4/float16` Mistral) | `DIFFERENCE` | **CONFIRMED_INTENTIONAL** | Intentionally preserved per `MIST-002` (`T4` BF16 timeout vs `cos >= 0.999736`); never normalized silently. |
| `paper/main.tex:103` `Layer 26 (81% depth)` | `DOC_ARITHMETIC_SLIP` | **DOCUMENTED_READ_ONLY** | `26/28 = 92.9%` (`blocks[25]`); `81%` is `26/32`. Preserved untouched per `BGA-003`. |
| `B1` full end-to-end GPU/activation/grader replay | `UNRESOLVED` | **UNRESOLVED** | `verify.py --no-activations` skipped historical Tier 3 GPU/grader re-execution; Phase 3A historical `53/54` vs post-hoc `53/53` record remains preserved. |
| Independent eligibility / `B4` / Publication | `UNKNOWN` / `LOCKED` / `NOT_CLEARED` | **`UNKNOWN` / `LOCKED` / `NOT_CLEARED`** | Unchanged. Custodian signature still `UNSIGNED_DRAFT`; TriviaQA YAML lacked an explicit revision (`0f7faf33...` local parquet hashes recorded only). |

## 2. Qwen Probe Timeline & Parameter Parity

- Pre-repair exploratory fit (`frozen_source_last_token.raw_pre_repair.json`, `2026-12-15T10:32:17Z`): `L23`, `disk_sha256=c6eaa11f4d4078c746e8f446c5fab5332c6a21970681313ee9ab210516adcd24`.
- `PROTOCOL.md:63` (`L26`, `--cal-partition dev --cluster-rep-calibration`) reproduced exact `CRLF` SHA-256: `5e5d258950ac39cd3494b4fbbafbb7bb0b9b05bbb6c5fc0d407e0698a055851c` (`match=True`).
- `PROTOCOL.md:64` (`L23`, `--cal-partition dev --cluster-rep-calibration`) reproduced exact `CRLF` SHA-256: `a497bd3d09cb3ba36efaf3c3fb26f53c20d2070900a088340a2d7144d199fdb5` (`match=True`).
- `L26` vs final on-disk `9387ea7a...`: `probe_state_exact=True`, differing top-level keys = `['calibration_partition', 'calibration_role', 'n_cal_clusters', 'np_calibration', 'np_calibration_all_items', 'np_calibration_cluster_rep', 'tfidf_calibration_n_scores']`.
- `L23` vs final on-disk `75ac1857...`: `probe_state_exact=True`, differing top-level keys = `['calibration_partition', 'calibration_role', 'n_cal_clusters', 'np_calibration', 'np_calibration_all_items', 'np_calibration_cluster_rep', 'tfidf_calibration_n_scores']`.
- Final `L26` sub-digests (`w+b=818c5af9988bbf31f7c1b0fabd6b5fde9f9164fbbd6968a3fa71b42b9d46959a`, `scaler=ab0ec4a172d185e72701a09f8cbe4c4067111c0d2f25820e829f16f7b8afc735`) match `recovery.md:14` and the `dev`-calibrated `5e5d2589...` payload.

