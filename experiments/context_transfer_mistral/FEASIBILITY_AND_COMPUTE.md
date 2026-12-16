# Second-Model Feasibility & Compute Budget (`mistralai/Mistral-7B-Instruct-v0.3`)

**Date**: 2026-12-16  
**Validated Config**: [configs/experiment_mistral.yaml](configs/experiment_mistral.yaml) (`config_hash`: `6ddec00961b2b7cd192ec4a41e01ae74147db2b5e71e5531044e66d3c2b1c069`)  
**Live Verified Kaggle GPU Quota**: **`15.02h` remaining** out of `30.00h` weekly quota (checked via `kaggle.api.quota_view_cli()`; refreshes `2026-12-19T00:00:00Z`). Zero active kernels running.

---

## 1. Verified Access, Architecture, Tokenizer & Weight Compatibility

| Property | `Qwen/Qwen2.5-7B-Instruct` (Completed) | `mistralai/Mistral-7B-Instruct-v0.3` (Verified) | Replication Implication |
|---|---|---|---|
| **Hub Access & Gate** | Open (`gated: False`) | **Open (`gated: False`)** | Zero HF token gate / zero policy block |
| **Pinned Commit SHA** | `a09a35458c702b33eeacc393d103063234e8bc28` | **`c170c708c41dac9275d15a8fff4eca08d52bab71`** | Immutable snapshot verification supported |
| **License** | Apache-2.0 | **Apache-2.0** | Clean research / redistribution license |
| **Model Type & Trunk** | `Qwen2ForCausalLM` (`model.layers`, `28` layers, `hidden=3584`, `kv=4`) | **`MistralForCausalLM` (`model.layers`, `32` layers, `hidden=4096`, `kv=8`, `sliding_window=null`)** | Natively compatible with `_decoder_blocks(model)` in `src/extraction.py`; layer grid scaled proportionally to `[16, 19, 23, 26, 29]` |
| **Safetensors Download** | ~`15.2 GB` shards | **`14.496 GB` (`3` shards via `model.safetensors.index.json`; skips duplicate `consolidated.safetensors`)** | Fits Kaggle `/root/.cache` and `2x16 GB T4` NF4 VRAM cleanly |
| **Vocab / `lm_head`** | `152,064` | **`32,768` (`4.6x` smaller)** | Lower `lm_head` prefill logit / entropy overhead, offset by `+4` decoder layers (`32` vs `28`) & `2x` KV heads (`8` vs `4`) |
| **Chat Template (`system` + `user`)** | `<\|im_start\|>system...` | **`<s>[INST] {sys}\n\n{user}[/INST]` (`bos=<s>`, `eos=</s>`, `pad=None -> eos`)** | Verified directly via `AutoTokenizer.apply_chat_template`: zero system-role errors; `format_prompt_with_spans` passed (`q_span` localized) |
| **Tokenizer Token Inflation** | `1,024` baseline | **`med=1,158` (`min=1,087, max=1,258`) on Qwen `C2` text (~`+13%`)** | **Must re-slice `C2` prefixes to `[973, 1,075]` Mistral tokens** from the same non-overlapping WikiText articles |

---

## 2. Provisional Workload & Defensible Time Projections (Within `15.02h`)

Provisional replication workload matches core Tier-B (`pilot` omitted cleanly since Qwen already validated pipeline & margins, using `smoke` strictly for hardware/equivalence/verbosity calibration):
- **`smoke`**: `32` pairs (`32 C0 + 32 C2` = `64` slots).
- **`source`**: `800 train C0 + 200 dev C0` = `1,000 C0` slots.
- **`calibration`**: `600 C0 + 600 C2` = `1,200` slots.
- **`test`**: `1,000 C0 + 1,000 C2` = `2,000` slots.
- **Total Core Replication Workload**: **`4,264` slots (`2,632 C0 + 1,632 C2`)** across `5` Kaggle sessions (`init ~0.04h/session`).

| Throughput Scenario (relative to measured Qwen `1.354s C0 / 15.292s C2`) | `smoke` (`64`) | `source` (`1,000 C0`) | `cal` (`1,200`) | `test` (`2,000`, `2` chunks) | **Total Session Hours** | Fits Remaining `15.02h`? |
|---|---:|---:|---:|---:|---:|---|
| **1.00x Qwen baseline** (`1.35s C0 / 15.3s C2`) | `0.28h` | `0.42h` | `2.83h` | `4.71h` | **`8.24h`** | Yes (`+6.78h` buffer) |
| **1.35x Conservative (+35% KV/layer + output)** (`1.83s / 20.6s`) | `0.36h` | `0.55h` | `3.79h` | `6.32h` | **`11.02h`** | Yes (`+4.00h` buffer) |
| **1.70x High Verbosity (`~24 tok C0/C2`)** (`2.30s / 26.0s`) | `0.44h` | `0.68h` | `4.76h` | `7.93h` | **`13.81h`** | Tight (`+1.21h` buffer) |
| **>= 1.90x Breakeven Ceiling** | `0.48h` | `0.76h` | `5.32h` | `8.86h` | **`15.42h`** | Exceeds `15.02h` -> switch to `n=600` test Tier-A OR wait for `2026-12-19` quota reset |

**Unknown Prior to Smoke Run**: Whether `Mistral-7B-Instruct-v0.3` produces terse concise TriviaQA outputs (~`5` tokens like Qwen) or verbose full-sentence answers hitting `max_new_tokens=24` (`1.7x+`), and exact `C2` accuracy/refusal balance. **Gate**: A 32-pair (`~0.35h`) Kaggle smoke run must measure real Mistral latency, VRAM, prefill/generate parity, and grading parse quality BEFORE dispatching `source`/`cal`/`test`!

---

## 3. Replication Decision Recommendation: **`GO_WITH_SMOKE_GATE`**

- **Recommendation**: **GO** to Mistral context-bank build + **32-pair smoke validation (`~0.35h` / 2% of remaining quota)** upon researcher authorization, keeping full `source/cal/test` execution (`~8–14h`) conditional on the smoke throughput & answer-format gate:
  - If smoke confirms valid equivalence (`max_rel_L2 <= 1e-3`), clean alias-matcher grading (`<5%` verbosity breakage), and projected total workload `<= 13.8h` (`<= 1.70x` Qwen), proceed immediately with full `800/200/600/1000` within current `15.02h` quota.
  - If smoke measures `> 1.85x` Qwen latency or extreme refusal collapse (`>75%` error rate in `C0`), freeze a pre-test amendment (`Tier-A 600 test` or prompt/week-reset deferral) before spending `calibration/test` quota.
- **Deprioritized per §10**: `C3` topical and `C4` placement controls remain deferred behind cross-model external validity.
