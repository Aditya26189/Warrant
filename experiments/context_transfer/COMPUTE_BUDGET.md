# Reconciled GPU Compute Budget & Tier-B Schedule (`experiments/context_transfer`)

Measured hardware: Kaggle `NvidiaTeslaT4` x2 (`14,911.7 MB` x2 = `2` GPU devices per session-hour), `Qwen/Qwen2.5-7B-Instruct` (`revision: a09a35458c702b33eeacc393d103063234e8bc28`, NF4, `bfloat16` compute, `sdpa`, `batch_size=1`, prompt-only extraction + deterministic greedy `max_new_tokens=24`).

---

## 1. Executed GPU Telemetry (Verified Logs)

| Stage / Run | Kernel (`aditya26189/...`) | Slots Completed | Missing / Failed | Wall Time (s) | **Session Hours** | **T4 Device-Hours** | Peak Alloc VRAM |
|---|---|---:|---:|---:|---:|---:|---:|
| 32-Pair Smoke (`32 C0 + 32 C2`, w/ VC) | `warrant-context-transfer-smoke-extraction` | `64 / 64` | `0` | `983.02` | `0.27 h` | `0.55 h` | `6,223 MB` |
| Source + Pilot (`800+200 C0` + `200 C0+200 C2`, VC on pilot) | `warrant-context-transfer-pilot-extraction` | `1,400 / 1,400` | `0` | `6,567.07` | `1.82 h` | `3.65 h` | `6,223.4 MB` |
| **Cumulative GPU Spent** | — | **`1,464 / 1,464`** | **`0`** | **`7,550.09`** | **`2.10 h`** | **`4.19 h`** | **`6,223.4 MB`** |

Measured per-slot breakdowns from the `1,400`-slot run:
- **`C0` core slot** (prefill + extraction + greedy 24-tok generation): **`1.337 s / slot`** on `pilot` (`0.581 s` prefill + `0.756 s` generate; `1.308 s` on `train`, `1.276 s` on `dev`).
- **`C2` core slot** (~`1,024`-tok context + question, prefill + extraction + generation): **`15.323 s / slot`** (`7.387 s` prefill + `7.936 s` generate).
- **First-token predictive entropy**: **`0.00 s` extra inference cost** (exact float64 Shannon entropy over full vocabulary computed inline inside the existing prefill `lm_head` forward pass).
- **Separate pre-answer verbalized-confidence (`VC`) baseline prompt**: **`+4.22 s / slot`** (`1,687.9 s` across `400` pilot slots including I/O; doubled prompt executions).
- **Per-session model download & initialization**: **`108.83 s` (~`0.030 h` per Kaggle session)**.

---

## 2. Reconciled Remaining Tier-B Core Projections (Zero Double-Counting)

Remaining core mandatory workload is **`3,200` slots**: `1,600 C0` (`600 cal + 1,000 test`) and `1,600 C2` (`600 cal + 1,000 test`). Using exact measured `pilot` averages (`1.337 s` per `C0`, `15.323 s` per `C2`, i.e., `16.660 s` per paired `(C0, C2)` question):

| Stage / Allocation | `C0` Slots | `C2` / Ctrl Slots | Core Inference (`s`) | Core Inference (**Session h**) | Init Overhead (`109 s/sess`) | Recommended Kernel Plan | Total **w/ Init** (incl. ~5% retry margin) | **T4 Device-Hours** (x2 GPUs) | With Optional `VC` (`+4.22 s/slot`) |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|
| **`calibration`** (`1` session) | `600` | `600` (`C2`) | `9,996 s` | **`2.78 h`** | `+0.03 h` | `1` private kernel | **`2.81 h`** *(~2.95 h)* | `5.62 h` *(~5.90 h)* | `4.21 h` *(`+1.41 h`)* |
| **`test` (Core `C0+C2`, `2` chunks)** | `1,000` | `1,000` (`C2`) | `16,660 s` | **`4.63 h`** | `+0.06 h` | `2` x `500`-pair chunks (`~2.35 h` ea) | **`4.69 h`** *(~4.92 h)* | `9.38 h` *(~9.85 h)* | `7.03 h` *(`+2.34 h`)* |
| **Core Confirmatory Subtotal** | **`1,600`** | **`1,600`** | **`26,656 s`** | **`7.40 h`** | **`+0.09 h`** | **`3` Kaggle sessions** | **`7.50 h`** *(~7.87 h)* | **`15.00 h`** *(~15.75 h)* | **`11.25 h`** *(`+3.75 h`)* |
| **Instruction Control (`test` `C0_ctrl+C2_ctrl`, §7)** | `1,000` | `1,000` (`C2_ctrl`) | `16,660 s` | **`4.63 h`** | `+0.06 h` | `2` x `500`-pair chunks (`~2.35 h` ea) | **`4.69 h`** *(~4.92 h)* | `9.38 h` *(~9.85 h)* | *(excluded: no VC)* |
| **Optional `C3+C4` Controls (`test`, §15)** | — | `2,000` (`C3+C4`) | `30,646 s` | **`8.51 h`** | `+0.06 h` | `2` x `500`-pair chunks (`~4.3 h` ea) | **`8.57 h`** *(~9.00 h)* | `17.14 h` *(~18.00 h)* | *(excluded: no VC)* |

---

## 3. Quota Accounting & Baseline Priority Policy (§11)

- **Kaggle Weekly Quota Status**: Cumulative execution to date is **`2.10 GPU-session hours`** (`0.27 h` smoke + `1.82 h` source/pilot). Against standard Kaggle weekly `30.0`-session-hour limits, nominal headroom is **`~27.90 session hours`** (user must confirm exact live remaining quota in Kaggle settings before launching multi-hour runs; Kaggle CLI `2.2.5` does not expose remaining personal quota via terminal).
- **Pre-Lock Baseline Priority Decision (`PROTOCOL v0.3`, `CT-011`)**:
  1. **Include First-Token Predictive Entropy (`0.00 s` extra inference)**: Computed directly inside the existing pinned prefill pass on all `cal` and `test` slots (`3,200` slots).
  2. **Drop Separate Verbalized Confidence (`VC`) on Core `calibration` and `test` (`saves 3.75 GPU-session h`, ~33% of runtime)**: Justified pre-test because (a) `VC` requires a separate second prompt pass (`+4.22 s / slot`), and (b) on the independent pilot `VC` already collapsed to constant `0%` confidence (`verbalized_error_score = 1.0`) for **`193 / 197`** valid `C2` items (`C2 AUROC = 0.5222`). Its pilot collapse is reported directly and transparently.
  3. **Prioritize `C0_ctrl + C2_ctrl` Instruction-Matched Control (`+4.69 h` w/ init) Over Exploratory Context Lengths**: Directly resolves the `13 / 22` (`59%`) `G01` context-grounding-refusal threat identified in the pilot (`test_instr_ctrl` prompts already built and frozen in `manifests/prompts_test_instr_ctrl.jsonl`), staying comfortably inside nominal quota (`2.10 + 7.50 + 4.69 = 14.29 h < 30.0 h`). Optional `C3/C4` content/placement controls (`+8.57 h`) remain deferred until core `C0/C2` results are inspected and confirmed interpretable.
