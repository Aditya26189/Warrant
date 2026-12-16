# Final Research Evidence & Reproducibility Manifest (Anonymized)

**Status**: Experimental Expansion Permanently Closed (Freeze Audit Completed 2026-12-16)  
**Branch**: `exp/context-transfer-research`

---

## 1. Frozen Source Commits & Model Revisions

| Milestone / Campaign | Git Commit (Short) | Exact Purpose |
|---|---|---|
| Primary Qwen Pre-Execution Lock (`v0.3.1`) | `8bc398e` | Locked protocol v0.3.1, configs, manifests, and evaluation suite prior to Qwen cal/test |
| Primary Qwen Held-Out Completion | `52cf34c` | Recorded immutable Qwen calibration, test, instruction-control outcomes, and `FINAL_RESEARCH_REPORT.md` |
| Qwen Audit & Figure Alignment | `6e5ff23` / `aac6fe7` | 20-check arithmetic verification, ARR manuscript draft, and claims ledger |
| Mistral Context Bank & Smoke Lock | `308ac06` | SentencePiece `C2` context bank and FP16 T4 smoke validation (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`) |
| Mistral Source Probe & NP Calibration Freeze | `467b505` | Froze `Layer 19, C=1e-4` probe, `L29` sensitivity, and `cal C0/C2` thresholds prior to held-out test |
| Mistral Held-Out Integration & Final Freeze Audit | `f9c88be`, `a48a3f9` + HEAD freeze commit | Merged/graded `2,000` held-out slots, `20/20` arithmetic checks, blinded 120-item adjudication package, and ACL manuscript |

### Pinned Model Weight & Configuration Identities

| Backbone | HuggingFace ID & Pinned Revision | Config SHA-256 | Safetensors Index SHA-256 | Precision / Quantization / Attn |
|---|---|---|---|---|
| **Primary** | `Qwen/Qwen2.5-7B-Instruct` (`a09a35458c702b33eeacc393d103063234e8bc28`, Apache-2.0) | `7463bb0ea78315365e6c6b74de4e73bbcc8359dfb0c5a737584e077d42c0b03c` | Verifiable on HF cache (`resolved_commit_hash` null under offline Kaggle snapshot) | `NF4`, `bfloat16` compute, `SDPA`, greedy `max_new_tokens=24` |
| **Replication** | `mistralai/Mistral-7B-Instruct-v0.3` (`c170c708c41dac9275d15a8fff4eca08d52bab71`, Apache-2.0) | `affafc6478ec0fd07a32f0ca57aa2fc57743f4d17d6730f86a96ac24d1507f99` | `e489ba553b87cde188d921b1a8283c2e0b9d33d635b88147d96ff0fcd6250016` | `NF4`, Turing-validated `float16` compute (residuals/norms `bfloat16`), `SDPA`, greedy `max_new_tokens=24` |

---

## 2. Reconciled Generation Slot & Compute Ledger (`10,960` Total Slots, `0` Failures)

Every executed generation slot below is verified directly against retained `generations.jsonl` files and telemetry logs (`max_rel_L2 = 0.0` prefill/generate parity across all production sessions; `0` non-finite arrays).

### 2.1 Qwen2.5-7B-Instruct (`6,664` Core Slots; `14.98h` Kaggle `2x T4` Session Hours)

| Stage | Scientific Role | Conditions | Scheduled / Completed | Wall Time (`s`) | Session Hours | Notes |
|---|---|---|---:|---:|---:|---|
| `smoke` | Technical implementation smoke | `C0`, `C2` | `64 / 64` | `983.02` | `0.27h` | Included exploratory VC prompt pass |
| `train` | Independent source probe training | `C0` only | `800 / 800` | *(in pilot run)* | *(shared)* | Combined `train+dev+pilot` run = `6,567.07s` (`1.82h`) |
| `dev` | Source layer/C selection | `C0` only | `200 / 200` | *(in pilot run)* | *(shared)* | Selected `L26, C=1e-4` (`L23` saved as sensitivity) |
| `pilot` | Exploratory planning pilot | `C0`, `C2` | `400 / 400` | *(in pilot run)* | *(shared)* | Excluded from test; included VC (`+4.22s/slot`) |
| `calibration` | Independent NP source/target calibration | `C0`, `C2` | `1,200 / 1,200` | `10,749.19` | `2.99h` | Dropped external VC; inline float64 first-token entropy |
| `test` (2 chunks) | **Primary Confirmatory (`C1, C2, C3`)** | `C0`, `C2` | `2,000 / 2,000` | `17,192.21` | `4.79h` | `CR_829` primary, `ALL_1000` sensitivity |
| `test_instr_ctrl` (2 chunks) | Prespecified secondary instruction control | `C0_ctrl`, `C2_ctrl` | `2,000 / 2,000` | `18,349.03` | `5.10h` | Same questions; cannot serve as independent replication |
| **Qwen Subtotal** | — | — | **`6,664 / 6,664`** | **`53,840.52`** | **`14.98h`** | Immutable |

### 2.2 Mistral-7B-Instruct-v0.3 (`4,296` Reconciled Slots vs. `4,264` Planned; `3.97h` Session Hours)

*Reconciliation note*: `FINAL_MISTRAL_REPORT` initially wrote `4,296 FP16 + 64 BF16 = 4,360` by inadvertently counting the `64` `BF16` smoke slots twice inside both `4,296` and `+64`. Disk logs establish **`4,296` actual unique slots executed** (`+32` above the `4,264` plan due solely to the pre-production `smoke_fp16` dtype verification run; total FP16 slots = `4,232`, total BF16 slots = `64`).

| Stage | Scientific Role | Dtype / Compute | Scheduled / Completed | Wall Time (`s`) | Latency (`C0` / `C2`) | Notes |
|---|---|---|---:|---:|---|---|
| `smoke` | BF16 smoke + resumption (`4 + 60`) | `NF4 / bfloat16` | `64 / 64` | `2,844.82` | `6.98s` / `45.63s` | Proved T4 BF16 emulation infeasible (`~25.3h` proj.) |
| `smoke_fp16` | Pre-test FP16 validation benchmark (`+32` extra) | `NF4 / float16` | `32 / 32` | `274.50` | `1.26s` / `4.18s` | `cos >= 0.9997` vs BF16; locked before `source` |
| `source` (`train + dev`) | Independent probe fit + `L19` selection | `NF4 / float16` | `1,000 / 1,000` | `1,289.00` | `1.07s` / — | `800 train + 200 dev`; selected `L19, C=1e-4` |
| `calibration` | Independent NP `C0/C2` calibration + adapters | `NF4 / float16` | `1,200 / 1,200` | `3,405.72` | `1.08s` / `4.19s` | `CR_490`: `n0=319` (`C0`), `n0=285` (`C2`) |
| `test_chunk1 + chunk2` | **Confirmatory `C3_rep` & Prespecified Secondary Suite** | `NF4 / float16` | `2,000 / 2,000` | `5,915.03` | `~1.01s` / `~4.27s` | Zero failures (`chunk1 2867.04s`, `chunk2 3047.99s`) |
| **Mistral Subtotal** | — | — | **`4,296 / 4,296`** | **`13,729.07`** | — | Quota deducted: `3.97h` (`11.05h` unspent) |

---

## 3. Verified Artifact & Configuration SHA-256 Digest Table

| Artifact Path (Relative to Repo Root) | Size (Bytes) | Full SHA-256 |
|---|---:|---|
| `experiments/context_transfer/PROTOCOL.md` | `10,490` | `791362576569f31c0806d4602a29b2cafe8c2ca078e73806192b1866f537b57b` |
| `experiments/context_transfer/configs/experiment_tierB.yaml` | `1,878` | `e8e2be6c6b0e271517e028d5c8997fb6804625b76fea0ca286fb36fd63afcaf2` |
| `experiments/context_transfer/manifests/dataset_lineage_manifest.json` | `1,097` | `7da5c69ce0ce2f219c61976f5b66d95c578f98657f33c1c20c4e64b4db907d38` |
| `experiments/context_transfer/manifests/context_bank_manifest.json` | `2,643` | `39259aafe1d27d8c6b697619e0c8a4d0fac86113e5047cc4ce13f5f09010b6ac` |
| `experiments/context_transfer/manifests/split_train.json` | `1,076,805` | `896acaf83422fae2e60b13b76f400841727a1574c21c9591e5aa9d678958fff6` |
| `experiments/context_transfer/manifests/split_dev.json` | `262,566` | `c57cbd19626c3c800c10335288cf56de45f8be28e5010ac4a24271f2d5728952` |
| `experiments/context_transfer/manifests/split_calibration.json` | `814,928` | `46395e8cbb48ff4c661ae886e488278cd14eab60603e65f526430f00dc8a876d` |
| `experiments/context_transfer/manifests/split_test.json` | `1,412,203` | `d3ea2ffac78a9f488e1c9a640ddf985746432a38f57ad2bcb38fa39f03ac8348` |
| `experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json` | `2,040,508` | `9387ea7a3394cf20ffde122678cc10cf7d045efc1c30cb5ad61b2e685d4bc93a` |
| `experiments/context_transfer/artifacts/eval_calibration_last_token.json` | `202,480` | `a4805bec95ccc9bef96de2473cc4bcafd9df56c31a151e305caf23202840132d` |
| `experiments/context_transfer/artifacts/eval_test_last_token.json` | `294,805` | `0d41559f80fb54928eb4569fbd235326b0c1377851ec9473a1a060611c91c5da` |
| `experiments/context_transfer/artifacts/eval_test_instr_ctrl_last_token_C0_ctrl_vs_C2_ctrl.json` | `285,254` | `d1be316fff94f742e3b85def35030c41697328d3998e2a4c5c01268795b4f043` |
| `experiments/context_transfer/reports/arithmetic_verification.json` | `2,851` | `6f6829748950541d844303f6bb73d207c42807f57096e1c44978d152990b79c7` |
| `experiments/context_transfer_mistral/PROTOCOL.md` | `4,697` | `1412b411c59acdd79e5eb7bb70f9fcbc254b22541c7c8c2bb1c99dd09bcec65c` |
| `experiments/context_transfer_mistral/configs/experiment_mistral.yaml` | `2,699` | `1c41b2eff409a33492cb1aa037a3e19218ceece46a15ce67915eba1580dd7223` |
| `experiments/context_transfer_mistral/manifests/context_bank_manifest.json` | `3,098` | `f8bef0bd0d5a3913936f4043bd15e18023caa10bce74f6eb9c8d99d7652631bf` |
| `experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json` | `2,394,346` | `3268c3c778548fcec12ac8fefa4b5cacb096928d2d2ddb348d4465ef51400c58` |
| `experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token_L29.json` | `2,389,732` | `e04786723e2b425d0896b807d618a6ea0ae00946de0868c91b406ca189e72091` |
| `experiments/context_transfer_mistral/artifacts/source_model/frozen_adapters_calibration_last_token.json` | `982` | `607431418ebea9335e77650163f688ccea3ab290e87ad96641bda0e3aad7188f` |
| `experiments/context_transfer_mistral/artifacts/eval_calibration_last_token.json` | `191,795` | `b8c3c3e31f6222d7fc60c482816c76469b3248c2e9b8528a6c59c4106378936d` |
| `experiments/context_transfer_mistral/artifacts/eval_test_last_token.json` | `293,847` | `d4e23fb4715f7c3e1556df927e681146f3eb281f7731d2fac7b39913958f7ccd` |
| `experiments/context_transfer_mistral/artifacts/eval_test_last_token_L29.json` | `283,764` | `52eb08e57794b062f0ef9aaa422e49fcfe881f318057e06fcce010ad0b2dd956` |
| `experiments/context_transfer_mistral/artifacts/eval_test_baselines_cr829.json` | `28,175` | `15f1a6b5713bf854e529511c4faabcf5e16db87153410ff8a81377f5cce62a63` |
| `experiments/context_transfer_mistral/artifacts/test/grading_summary.json` | `486` | `63896c2ab7ec0b9aa0da093fb2bfa519e6d79c7b3ecaa5d0684932fa0d6c2be1` |
| `experiments/context_transfer_mistral/reports/arithmetic_verification.json` | `2,857` | `0d0a57415d0d48bca245d4581d539f4db55bfaf07a0185e6e1798d2819dac1b4` |
| `experiments/context_transfer_mistral/reports/cross_model_comparison.json` | `46,476` | `85bd3b575ff81ad8c40bb6ab4ee06036d8781dc52010f94e4af967b57cb0be47` |
| `experiments/context_transfer_mistral/reports/posthoc_sensitivity_analyses.json` | `29,690` | `dd5dc262d2215632d0d620e6ea086cfe150263a7894982703e035334cf3307bc` |
| `experiments/context_transfer_mistral/reports/paired_delong_crosscheck.json` | `21,998` | `7eabd420b660fbad3fcef5f3f2aa93d4b56914c507eed7bbdac1eb7e250c891d` |

*(Note: Full `config_hash` in runtime manifests of `experiment_mistral.yaml` is `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70` computed via `src.config.load_experiment_config` canonical hash, while raw file bytes SHA-256 is `1c41b2eff409a334...`.)*

---

## 4. Offline Verification & Reproduction Instructions

All grading, evaluation, statistical tests, figure generation, and blinded adjudication packaging execute locally on CPU from retained artifacts without GPU credits:

```bash
# 1. Re-run unit and regression suites across both experiments
python -m pytest -ra -q experiments/context_transfer/tests/ experiments/context_transfer_mistral/tests/

# 2. Re-verify core toolkit checks (note: --no-activations skips Tier 3 historical cache replay)
python scripts/verify.py --no-activations

# 3. Recompute Mistral baselines, arithmetic checks, cross-model comparison, post-hoc sensitivity, and figures
python experiments/context_transfer_mistral/scripts/evaluate_mistral_baselines.py
python experiments/context_transfer/scripts/07_generate_reports.py --config experiments/context_transfer_mistral/configs/experiment_mistral.yaml
python experiments/context_transfer_mistral/scripts/compare_qwen_mistral.py
python experiments/context_transfer_mistral/scripts/run_posthoc_sensitivity_analyses.py
python experiments/context_transfer_mistral/scripts/run_delong_crosscheck.py
python experiments/context_transfer_mistral/scripts/generate_cross_model_figures.py
python experiments/context_transfer_mistral/scripts/build_operational_adjudication_package.py

# 4. Compile anonymous manuscript PDF
tectonic --outdir experiments/context_transfer/paper experiments/context_transfer/paper/main.tex
```

**Explicit Verification Disclosure**: Repository verification via `scripts/verify.py --no-activations` verified Tier 1 (`92/92` historical claim table) and Tier 2 (`25/25` frozen-score recomputations) while reporting Tier 3 (`activations`) as `SKIPPED` because ~100 MB historical activation caches are excluded from git; prompt-only extraction invariance on both `Qwen2.5-7B-Instruct` and `Mistral-7B-Instruct-v0.3` is verified directly by the per-session `max_rel_L2 = 0.0` parity checks stored inside each retained `equivalence_check.json`.
