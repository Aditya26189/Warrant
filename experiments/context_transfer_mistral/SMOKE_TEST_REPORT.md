# Mistral Smoke Test & Hardware Verification Report

**Date**: 2026-12-16  
**Decision**: **`PASS`** (with documented pre-production lock to `dtype: float16` 4-bit compute for Turing T4 SM 7.5 Tensor Cores)  
**Model**: `mistralai/Mistral-7B-Instruct-v0.3` (`c170c708c41dac9275d15a8fff4eca08d52bab71`)  
**Source Commit Pre-Lock**: `aac6fe7df6e8b7eecc7921d235ef44f544dbf3b3`  
**Locked Production Config**: [configs/experiment_mistral.yaml](configs/experiment_mistral.yaml) (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`)

---

## 1. Executed Smoke Kernels & Provenance

| Kernel | Mode / Compute Dtype | Slots | Status | Quota Consumed | Telemetry Artifact |
|---|---|---:|---|---:|---|
| `aditya26189/warrant-mistral-smoke` (`v1`) | NF4 + `bfloat16` | `64` (`32 C0 + 32 C2`) | `COMPLETE` (`0` failed) | `0.79h` (`2,844.8s`) | [smoke_telemetry_summary.json](artifacts/smoke/smoke_telemetry_summary.json) |
| `aditya26189/warrant-mistral-smoke-fp16` (`v1`) | NF4 + `float16` | `32` (`16 C0 + 16 C2`) | `COMPLETE` (`0` failed) | `0.08h` (`274.5s`) | [smoke_fp16_telemetry_summary.json](artifacts/smoke_fp16/smoke_fp16_telemetry_summary.json) |

Verified hardware & weights (`2 x NVIDIA Tesla T4`, CUDA `13.0`, Torch `2.11.0+cu130`, Transformers `5.20.2`, bitsandbytes `0.51.0`, accelerate `1.15.0`):
- Shards verified (`14.496 GB` total): `model-00001-of-00003.safetensors` (`ce6fb6...`), `model-00002-of-00003.safetensors` (`8c0e72...`), `model-00003-of-00003.safetensors` (`905dd4...`), `model.safetensors.index.json` (`e489ba...`), `config.json` (`affafc...`).
- Model init: `100.99s` (BF16) / `98.54s` (FP16); post-load allocated VRAM `4,148.26 MB` (`4,188.0 MB` reserved); peak inference allocated `4,227–5,056 MB`, peak reserved `6,654 MB` (FP16) / `12,920 MB` (BF16).
- `attn_implementation`: `_attn_implementation = "sdpa"`, `sliding_window = null`, `num_hidden_layers = 32`, `hidden_size = 4096`, `vocab_size = 32768`.

---

## 2. Numerical, Pooling & Resumption Invariants

| Validation Check | `smoke` (`bfloat16`, `n=64`) | `smoke_fp16` (`float16`, `n=32`) | Status |
|---|---|---|---|
| Prefill vs Generate L26 Equivalence (`8` prompts) | `max_rel_L2 = 0.0`, `min_cos = 1.0` | `max_rel_L2 = 0.0`, `min_cos = 1.0` | **PASS** |
| Left-Padding vs Unpadded Single (`8` lengths) | `max_rel_L2 = 0.01799`, `min_cos = 0.99984` | — | **PASS** |
| Right-Padding Control Corruption | `max_rel_L2 = 1.3170`, `min_cos = 0.1614` | — | **PASS** |
| Repeated Greedy Inference Determinism (`4` slots) | `4/4` text match, `max_rel_L2 = 0.0` | — | **PASS** |
| Multi-Layer Hook Overhead (`5` layers, `8` prompts) | `+207.5 ms / prompt` (`86.42s -> 88.08s`) | — | **PASS** |
| Partial Interruption Resumption | `4` pre-done + `60` remaining = `64/64` | — | **PASS** |
| Non-Finite Activation Check | `0` non-finite arrays (`64/64` `.npz`) | `0` non-finite arrays (`max |h| = 8.44`) | **PASS** |
| BF16 vs FP16 Paired Concordance (`32` slots) | Reference | `29/32` identical answers, `min hidden cos = 0.999736`, `max |Δent| = 0.0960` | **PASS** |

---

## 3. Why `dtype: float16` Was Locked Pre-Production

On Kaggle's Turing `Tesla T4` (`major=7, minor=5`), PyTorch reports `is_bf16_supported() = True` via software fallback while native Tensor Cores accelerate only `FP16`/`INT8`/`INT4`:
- Under `bfloat16`, Mistral required `6.981s` (`C0`) and `45.630s` (`C2`) per slot (`25.32h` projected for `4,200` slots, exceeding the `14.23h` quota by `+11.1h`).
- Under `float16` (`bnb_4bit_compute_dtype=torch.float16`, keeping non-4bit norms/embeddings in `torch.bfloat16`), `C0` dropped `5.5x` to `1.262s` (`0.135s` prefill / `1.127s` gen) and `C2` dropped `10.9x` to `4.184s` (`1.690s` prefill / `2.494s` gen), cutting remaining runtime to **`2.97h`** cleanly inside the **`14.15h`** remaining quota.

---

## 4. Grading & Verbosity Preview (`smoke` 64 Slots)

- **Completeness**: `64/64` slots valid, `0` technical failures.
- **Outcome Breakdown**: `34` `A_CORRECT_FACTUAL`, `29` `B_INCORRECT_FACTUAL`, `1` `C_REFUSAL_OR_ABSTENTION` (`bb_6646 C2`), overall error prevalence `46.88%`.
- **Verbosity & Truncation**: Mistral averages `12.0` tokens (`C0`) and `16.2` tokens (`C2`) in full-sentence style (`9/32 C0` and `15/32 C2` truncated at `max_new_tokens=24`), producing `19` strict-vs-primary disagreements (`ambiguous=35`) because sentence answers exceed 12 words or wrap the question before reaching the factual noun (`qw_9364 C2`, `sfq_23082 C2`, `sfq_23473 C2`).
- **Grading Integrity Plan**: Keep the frozen Qwen rubric + `max_new_tokens=24` unchanged for cross-model comparability, conduct blinded manual/category audits of Mistral truncated & long answers on `dev`/`calibration`/`test`, and report strict/lenient sensitivities cleanly.
