# Second-Model Feasibility & Compute Budget (`mistralai/Mistral-7B-Instruct-v0.3`)

**Date**: 2026-12-16  
**Locked Config**: [configs/experiment_mistral.yaml](configs/experiment_mistral.yaml) (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`)  
**Live Verified Kaggle GPU Quota (Post-Smoke)**: **`14.15h` remaining** (`15.85h / 30.00h` used, `refreshAt 2026-12-19T00:00:00Z`).

---

## 1. Verified Architecture, Hardware Precision & Context Parity

| Property | `Qwen/Qwen2.5-7B-Instruct` (Completed) | `mistralai/Mistral-7B-Instruct-v0.3` (Verified on Kaggle `2x Tesla T4`) |
|---|---|---|
| **Pinned Commit & Gate** | `a09a35458c702b33eeacc393d103063234e8bc28` (Open) | `c170c708c41dac9275d15a8fff4eca08d52bab71` (Open, Apache-2.0) |
| **Verified Shards** | ~`15.2 GB` | `14.496 GB` (`3` shards; SHA-256 verified in smoke) |
| **Trunk & Grid** | `Qwen2ForCausalLM` (`28L`, `h=3584`, `kv=4`, `[14,17,20,23,26]`) | `MistralForCausalLM` (`32L`, `h=4096`, `kv=8`, `sliding_window=null`, `[16,19,23,26,29]`) |
| **4-Bit Compute Dtype** | NF4 + `bfloat16` (`7.72s` prefill / `16.09s` `C2`) | **Locked `dtype: float16` (`bnb_4bit_compute_dtype=torch.float16`, residual/norms `torch.bfloat16`)** |
| **Why `float16` Required on T4 (`SM 7.5`)** | — | Measured `bfloat16` took `45.630s/C2` (`25.32h` infeasible vs `14.23h`); `float16` cuts `C2` `10.9x` to `4.184s` (`cos >= 0.999736`, `0` NaN, `max |h|=8.44`) |
| **Context Bank Alignment** | Original `C2` (`[973, 1,075]` Qwen BPE) | `1,632/1,632` exact byte-prefix substrings of Qwen articles (`[973, 1,075]` Mistral tokens, median `1,030`, min char overlap `81.5%`, `0` new leaks) |

---

## 2. Measured Throughput & Remaining Quota Projection (Full `800 / 200 / 600 / 1,000`)

From measured `smoke_fp16` (`2 x Tesla T4`, `sdpa`, `max_new_tokens=24`, plus `~160s` per-session init + equivalence + packaging):
- **Measured `C0`**: `1.2622s / slot` (`0.1349s` prefill + `1.1273s` gen; median `0.8075s`).
- **Measured `C2`**: `4.1842s / slot` (`1.6900s` prefill + `2.4941s` gen; median `4.3159s`).

| Execution Stage | Workload | Measured-Rate Inference | Init + Packaging | Projected Session Time | Status |
|---|---|---:|---:|---:|---|
| **`smoke` (BF16)** | `64` (`32 C0 + 32 C2`) + full invariants | — | — | `0.79h` (actual) | Done |
| **`smoke_fp16`** | `32` (`16 C0 + 16 C2`) + equivalence | — | — | `0.08h` (actual) | Done |
| **`source`** (`train`+`dev`) | `1,000 C0` | `21.04 min` (`0.351h`) | `~3 min` | **`0.40h`** | Ready |
| **`calibration`** | `600 C0 + 600 C2` | `54.46 min` (`0.908h`) | `~3 min` | **`0.96h`** | Ready |
| **`test_chunk1` + `test_chunk2`** | `1,000 C0 + 1,000 C2` (`2 x 500` pairs) | `90.77 min` (`1.513h`) | `~6 min` | **`1.61h`** | Ready |
| **Total Remaining (`4,200` slots)** | **`2,600 C0 + 1,600 C2`** | **`2.77h`** | **`0.20h`** | **`2.97h`** (`~3.6h` w/ +20% safety buffer) | **PASS (`10.5h+` spare of `14.15h`)** |

---

## 3. Production Gate Decision: **`PASS`**
Full Tier-B replication (`train=800`, `dev=200`, `cal=600`, `test=1,000`, `4,200` production slots) fits comfortably within the remaining `14.15h` Kaggle GPU quota with zero sample-size reduction needed.
