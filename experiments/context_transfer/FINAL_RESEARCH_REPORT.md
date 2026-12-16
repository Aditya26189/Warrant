# Warrant Context-Transfer Research: Final Empirical Report & Publication Assessment

**Date**: 2026-12-16  
**Branch**: `exp/context-transfer-research`  
**Locked Protocol**: `PROTOCOL.md v0.3.1` (pre-calibration & pre-test locked at commit `8bc398efa7281d939d30d112eb2c54a32670382b`)  
**Model & Configuration**: `Qwen/Qwen2.5-7B-Instruct` (`revision: a09a35458c702b33eeacc393d103063234e8bc28`, NF4, `bfloat16`, `sdpa`, greedy `max_new_tokens=24`)  
**Primary Confirmatory Estimand**: `cluster_representative` (`829` independent entity clusters on `test`, `490` on `calibration`), co-reported with `all_items` cluster-block sensitivity (`1,000` test, `600` calibration)

---

## 1. Executive Summary of Confirmatory Findings

Holding the language model checkpoint, weights, decoding policy, and standardized linear error probe (`last_token`, Layer `26`, `C = 0.0001`) fixed across paired short prompts (`C0`) and `~1,024`-token unrelated `wikitext-103` context prefixes (`C2`):

1. **Pre-generation probes do NOT gain meaningful context-aware discrimination (`C3` Rejected, `p_adj = 0.00060`)**:
   - Updating the probe with `C2` context yields `AUROC(s1, y1) = 0.8142 [0.782, 0.843]` vs. **frozen question-only `AUROC(s0, y1) = 0.8224`** on identical target labels (`D = -0.0082`, unadjusted 95% CI `[-0.0191, +0.0023]`, 1-sided 95% upper bound `+0.00058 < +0.025`, Holm-adjusted **`p_adj = 0.00060`**). One-sided exclusion of `>= +0.025` gain (`H0: D >= +0.025`) is the supported confirmatory result (not equivalent to exact equality `D = 0`); formal two-sided TOST (`|D| < 0.025`, `p = 0.00180`, 90% CI `[-0.01725, +0.00058]`) is an unadjusted secondary check outside the Holm-Bonferroni confirmatory family, and frozen `s0` slightly outperforms or matches `s1` across *every* layer, pooling strategy, `DiffInMeans`, and standalone `first_token_entropy` tested.
2. **Global AUROC invariance masks severe secondary operational recall collapse rather than an FPR spike (`C1` Not Rejected; Secondary Recall Collapse `-15.16 pp`)**:
   - Global ranking stayed non-inferior (`0.8053 -> 0.8142`, `+0.0089`, 1-sided lower bound `-0.0147 > -0.05`, `p = 0.00020`).
   - Rather than breaching the `5%` NP budget upward (`FPR` *fell* from `3.12% [12/385]` to `1.60% [5/313]`, `p_IUT = 0.9996`, `Holm = 0.9996` — `C1` not rejected), **score variance contracted by `-35.3%` (`0.2976 -> 0.1925`, SD ratio `0.803`)**, accompanying a **secondary frozen-threshold error recall drop of `-15.16 pp` (`30.86% -> 15.70%`**, 1-sided upper bound `-12.30 pp < -10.0 pp` margin; not an independently Holm-controlled confirmatory endpoint) while unflagged residual error climbed from `45.1%` to `58.5%`.
   - Matched-`5%`-FPR recall (`C2`) moved from `39.64% -> 30.43%` (`-9.21 pp`, 95% CI `[-17.38, +4.03] pp`, `p_raw = 0.2841`, `Holm = 0.5683` — **Not Rejected**), showing the `-20.8 pp` pilot point estimate overstated tail distortion magnitude.
3. **Pre-generation score movements show no detectable within-question sensitivity beyond chance (`within_AUROC(d) = 0.4990`, `C = 0.4788`)**:
   - Among `138` discordant cluster pairs (`105` `G01` new errors, `33` `G10` recoveries), `Pr(d > 0 | G01) = 0.5333 [0.434, 0.624]` and `Pr(d < 0 | G10) = 0.4242 [0.258, 0.600]` (neither statistically distinguishable from chance nor proof of exact equality to chance). Among `G01`, `6/105` were already flagged in `C0`, **`0/105` were newly flagged (`0->1`) in `C2`**, and `3/105` lost flags (`1->0`), leaving **`3/105` (`2.86%`) total newly introduced errors detected in `C2`**.
   - Adding dynamic probe change `d` to `s0` on an exploratory `calibration`-fitted conditional model (evaluated on `N=1,000`) added **`-0.0002 [-0.0005, +0.0001]`** AUROC (`0.8232 -> 0.8230`). By contrast, a `calibration`-fitted static+dynamic **`first_token_entropy`** model gained **`+0.0188 [+0.0079, +0.0301]`** (`0.8093 -> 0.8282`), with `within_AUROC(d_ent) = 0.5962` (`d_ent - d = +0.0973 [-0.0539, +0.2506]` — **CI crosses zero, so entropy superiority is NOT established**) on primary `C0->C2`, **and lost this edge under `C0_ctrl->C2_ctrl` (`0.4606`)** where explicit control prompts lowered refusal-template entropy (`1.22 -> 0.87`).

---

## 2. Production Execution Ledger & Resource Accounting

All `5,200` new production inference slots (`6,664` total project slots including prior smoke/pilot/train/dev) completed on private Kaggle `2 x Tesla T4` (`14,911.7 MB` per GPU, CUDA `13.0`, commit `8bc398ef...`) with **zero missing slots, zero technical failures, and zero non-finite feature arrays**:

| Stage | Partitions / Conditions | Slots Completed | Wall Time (s) | GPU Quota Consumed | Prefill Eq Check (`L23`) |
|---|---|---:|---:|---:|---|
| `calibration` | `C0` (`600`) + `C2` (`600`) | `1,200 / 1,200` | `10,749.19` | `2.99 h` | `passed=true, max_rel_L2=0.0` |
| `test_chunk1` | `C0` (`500`) + `C2` (`500`) | `1,000 / 1,000` | `8,556.03` | `2.38 h` | `passed=true, max_rel_L2=0.0` |
| `test_chunk2` | `C0` (`500`) + `C2` (`500`) | `1,000 / 1,000` | `8,636.18` | `2.41 h` | `passed=true, max_rel_L2=0.0` |
| `test_instr_ctrl_chunk1` | `C0_ctrl` (`500`) + `C2_ctrl` (`500`) | `1,000 / 1,000` | `9,013.76` | `2.50 h` | `passed=true, max_rel_L2=0.0` |
| `test_instr_ctrl_chunk2` | `C0_ctrl` (`500`) + `C2_ctrl` (`500`) | `1,000 / 1,000` | `9,335.27` | `2.60 h` | `passed=true, max_rel_L2=0.0` |
| **Total Campaign** | + prior smoke/pilot (`2.10h`) | **6,664 / 6,664** | — | **`14.98h / 30.00h`** (`15.02h` left) | All `5` equivalence checks exact |

Measured per-slot latency on `test`: `C0` = `1.354 s` (`prefill 0.544 s, gen 0.810 s`, `52.5` prompt tok, `4.70` out tok, `4` trunc, `5,629.4 MB` peak alloc); `C2` = `15.292 s` (`prefill 7.339 s, gen 7.954 s`, `1,099.5` prompt tok, `8.57` out tok, `157` trunc, `6,262.6 MB`). Contextual scoring requires **`11.3x` wall-clock compute** (`13.5x` prefill latency) over `C0`.

---

## 3. Confirmatory Claim Ledger (`PROTOCOL v0.3.1`, Holm-Bonferroni `alpha_FW = 0.05`)

Primary estimand: `cluster_representative` (`n = 829` independent entity clusters; `B = 5,000` paired resamples). Exact source NP calibration (`L26, C=0.0001`): `n0 = 249` `calibration` `C0` cluster negatives (`rank_k = 243`, `threshold = 0.5627109412135454`, `binomial_survival_at_k = 0.032325`, `cal FPR = 6/249 = 2.41%`). Note separate prerequisite validity gates vs Berger IUT p-value:

| Confirmatory Claim | Estimate (Unadjusted Uncertainty) | Raw `p` | Holm `p_adj` (Threshold) | Prerequisite Gates | Confirmatory Decision |
|---|---|---|---|---|---|
| **C1: Original Warrant Operating-Point Hypothesis** (`FPR > 0.05`, `AUROC_NI > -0.05`, `C0_AUROC > 0.70`) | `C0 AUROC=0.8053`, `dAUC=+0.0089` (`1-s lo=-0.0147`), **`FPR: 3.12% -> 1.60%` (`5/313`)** | `0.99958` (`max` IUT) | `0.99958` (`0.0500`) | Passed (`n0=249>=59`; `C0` `12/385=3.12%` diagnostic non-breach) | **Not Rejected** (`FPR` contracted downward; non-breach ≠ safety; fixed-threshold recall fell `-15.16 pp`) |
| **C2: Matched-`5%`-FPR Recall Deterioration (`< -0.05`)** | `39.64% -> 30.43%`, **`-9.21 pp`** `[-17.38, +4.03]` (`1-s hi=+1.84 pp`) | `0.28414` | `0.56829` (`0.0250`) | N/A | **Not Rejected** (ROC-matched tail drop smaller & noisier than `-20.8 pp` pilot) |
| **C3: Exclusion of Context-Aware Gain (`H0: D >= +0.025`)** | `D = 0.8142 - 0.8224 =` **`-0.0082`** `[-0.0191, +0.0023]` (`1-s hi=+0.00058`) | **`0.00020`** | **`0.00060`** (`0.0167`) | Separate superiority `D>0`: `p=0.9412` (`False`); Formal TOST `|D|<0.025`: **`p=0.00180` (`True`, 90% CI `[-0.01725, +0.00058]`)** | **REJECTED (`True`)** — context-updated probe adds `< +0.025` AUROC over `frozen s0` |

**Co-Reported `all_items` Sensitivity (`n = 1,000`, `829` cluster-block resamples)**: `C0 AUROC = 0.8109 [0.782, 0.837] -> C2 = 0.8210 [0.793, 0.847]`; `D = -0.0089` (`1-s hi = -0.0004`, `C3` `Holm p_adj = 0.00060`); `FPR 3.04% -> 1.23%`; `Recall 29.39% -> 15.35%` (`-14.04 pp`, 1-s hi `-11.32 pp`); `R@5% 37.67% -> 33.56%` (`-4.11 pp`, `p = 0.476`). Exact tables in [reports/tables.md](reports/tables.md) and [reports/tables_all_items.md](reports/tables_all_items.md).

---

## 4. Main Metrics, Baseline & Pooling Comparisons, and Layer Sensitivity (`L26` vs `L23`)

All rows evaluated on identical held-out `test` cluster representatives (`n = 829`, trained on `train`, selected on `dev`, NP-calibrated on `calibration C0` `n0 = 249` except `TF-IDF`/`DiffInMeans`/`Entropy` calibrated directly on `calibration` `n0 = 249` with zero test feedback):

| Model / Pooling Strategy | Layer | `C0` AUROC | `C2` AUROC | `s0` on `C2 y1` | `D` (`s1 - s0`) | `FPR` (`C0 -> C2`) | `Rec` (`C0 -> C2`) | `R@5%` (`C0 -> C2`) | `corr(s0,s1)` | SD Ratio | `within_d` AUROC (`C`) | `d_resid` AUROC |
|---|---|---:|---:|---:|---:|---|---|---|---|---:|---:|---|---|
| **`last_token` (Primary)** | **L26** | **0.8053** | **0.8142** | **0.8224** | **-0.0082** | `3.12% -> 1.60%` | `30.86% -> 15.70%` | `39.64% -> 30.43%` | `+0.929` | `0.803` | `0.4990` (`0.4788`) | `0.5048` |
| `last_token` (Sensitivity) | **L23** | **0.8138** | **0.8249** | **0.8299** | **-0.0049** | `2.86% -> 3.83%` | `29.95% -> 22.87%` | `35.59% -> 29.84%` | `+0.938` | `0.838` | `0.5397` (`0.4965`) | `0.5408` |
| `mean_pool` (dev-selected) | L17 | 0.7618 | **0.5011** | 0.7948 | -0.2937 | `1.04% -> 7.99%` | `15.09% -> 6.59%` | `28.60% -> 4.84%` | `-0.011` | `0.674` | `0.4782` (`0.5087`) | `0.5599` |
| `mean_pool` (shared L26) | L26 | 0.7450 | **0.5073** | 0.7593 | -0.2520 | **`1.82% -> 24.92%`** | `12.84% -> 28.29%` | `22.75% -> 5.43%` | `-0.023` | `1.295` | `0.4978` (`0.4576`) | `0.5253` |
| `max_rolling_means` (dev-sel) | L17 | 0.7609 | **0.4932** | 0.7914 | -0.2982 | `2.08% -> 0.00%` | `16.89% -> 0.00%` | `32.66% -> 5.43%` | `-0.034` | `0.752` | `0.4912` (`0.4675`) | `0.5573` |
| `max_rolling_means` (shared L26) | L26 | 0.7428 | **0.5055** | 0.7568 | -0.2513 | `2.08% -> 0.32%` | `13.29% -> 0.39%` | `20.95% -> 4.65%` | `-0.032` | `1.356` | `0.4999` (`0.5325`) | `0.5071` |
| `question_span_mean` | L17 | 0.7475 | 0.7598 | 0.7723 | -0.0125 | `2.86% -> 4.15%` | `18.24% -> 29.07%` | `28.60% -> 32.36%` | `+0.948` | `0.913` | `0.4609` (`0.4580`) | `0.4825` |
| `question_span_mean` (shared) | L26 | 0.7219 | 0.7159 | 0.7294 | -0.0136 | `3.64% -> 2.24%` | `16.67% -> 14.34%` | `22.30% -> 22.48%` | `+0.920` | `0.936` | `0.4595` (`0.4372`) | `0.4517` |
| `question_end` (dev-sel) | L26 | 0.7702 | 0.7802 | 0.7868 | -0.0066 | `4.68% -> 4.79%` | `29.73% -> 32.95%` | `30.41% -> 33.14%` | `+0.865` | `0.987` | `0.4851` (`0.5000`) | `0.4958` |
| `DiffInMeans` Baseline | L26 | 0.7898 | 0.7971 | 0.8090 | -0.0120 | `1.82% -> 1.28%` | `24.55% -> 9.88%` | `34.46% -> 25.58%` | `+0.929` | — | `0.4560` (`0.5260`) | — |
| `TF-IDF` (question text) | — | 0.5999 | 0.6185 | 0.6185 | 0.0000 | `4.42% -> 2.88%` | `8.33% -> 8.72%` | `9.46% -> 15.12%` | `+1.000` | — | `0.5000` (`0.5000`) | — |
| **`First-Token Entropy`** | *(prefill)* | **0.8001** | **0.7770** | **0.8056** | **-0.0286** | `5.45% -> 2.88%` | `33.56% -> 17.64%` | `30.18% -> 28.29%` | `+0.601` | — | **`0.5962`** (`0.5900`) | `0.5674` |

Three insights emerge from this shared-layer matrix:
1. **`mean_pool` and `max_rolling_means` collapse intrinsically to random guessing (`0.493–0.507`, `corr = -0.01 to -0.03`) at BOTH `L17` and shared `L26`**, proving collapse is caused by dilution across `~1,024` prefix tokens rather than layer selection (and triggers a `1.82% -> 24.92%` FPR blowout under `mean_pool L26`).
2. **Even question-isolated representations (`question_span_mean`, `question_end`) preserve high `C2` AUROC (`0.760–0.780`, `corr = 0.865–0.948`) without within-question sensitivity (`within_d = 0.460–0.485`)**.
3. **Layer instability (`L26` vs `L23`)**: Only `0.0007` apart on source dev (`0.8423` vs `0.8416`), `L26` has a near-zero common logit offset (`-0.0156`, contracting variance `-35.3%` and driving `FPR 3.12% -> 1.60%`, `Rec -15.16 pp`), whereas `L23` has a `+0.1002` global logit shift pushing `FPR 2.86% -> 3.83%`, `Rec -7.09 pp`, and raising `Pr(d > 0 | G01) = 78.1%` solely by sinking `Pr(d < 0 | G10)` to `21.2%` (preserving `C = 0.4965`).

---

## 5. Within-Question Transitions, Static vs. Dynamic Models, & Error Categories

### 5.1 Four-Way Matrix & Subgroup Breakdown (`L26`, Primary vs All Items)
- **`cluster_rep` (`n=829`)**: `G00 = 280` (`33.8%`), **`G01 = 105` (`12.7%`)**, **`G10 = 33` (`4.0%`)**, `G11 = 411` (`49.6%`).
- **`all_items` (`n=1,000`)**: `G00 = 369`, `G01 = 124`, `G10 = 38`, `G11 = 469`.
  - Unlike the noisy `n=200` pilot (`59.1%` `G01` refusals), **`58.9%` (`73/124`) of test `G01` flips are genuine `B_INCORRECT_FACTUAL` errors**, **`33.9%` (`42/124`) are `C_REFUSAL_OR_ABSTENTION`**, and **`7.3%` (`9/124`) are `D_MALFORMED`**.
  - On factual errors (`B`, `n=73`), `L26` probe `frac(d > 0) = 56.2%` (`mean_d = +0.0241`) vs `first_token_entropy` `69.9%` (`mean_d_ent = +0.2186`); on context refusals (`C`, `n=42`), probe `frac(d > 0) = 47.6%` vs entropy `64.3%`.

### 5.2 Static vs. Dynamic Predictors & Transition Baselines (`n=829` Clusters / `N=1,000` Conditional)
- **Raw / Residualized `within_AUROC`**: Constant `delta = 0.5000`; `reversed -s0 = 0.4701 [0.361, 0.581]`; `L26 d = 0.4990 [0.391, 0.605]` (`d - rev_s0 = +0.0289 [-0.0948, +0.1563]`); `cal`-residualized `d_resid = 0.5048` (`C = 0.5264`); `first_token_entropy d_ent = 0.5962` (`d_ent - d = +0.0973 [-0.0539, +0.2506]`, `C_ent - C_d = +0.1113 [-0.0271, +0.2458]`); `cal`-residualized `d_ent_resid = 0.5674` (`d_ent_resid - d_resid = +0.0626 [-0.0975, +0.2277]`).
- **`calibration`-Fitted Conditional Models (evaluated on `N=1,000` `test`)**:
  - **Linear Probe (`s0` vs `s0 + d`)**: `0.8232 -> 0.8230` (`delta = -0.00020 [-0.00048, +0.00007]`).
  - **First-Token Entropy (`e0` vs `e0 + d_ent`)**: `0.8093 -> 0.8282` (**`delta = +0.01882 [+0.00790, +0.03013]`**).

### 5.3 Representation Projection Geometry & Exact FPR/Recall Accounting (`L26`)
- Identity check: `max |(s1 - s0) - w^T(z1 - z0)| = 1.42e-15` (`w_l2_norm = 0.0977`).
- Mean displacement (`mean ||dz||_2 = 30.59`, `||mean dz||_2 = 13.32`) is virtually orthogonal to `w` (`cos = -0.0120`, common offset `-0.0156`), while per-item residual spread (`std(d) = 0.2049`, `13.15x` common offset) and negative score-delta covariance (`Cov(s0, d) = -0.0735`) compress high-error logits downward (`G11` on `N=1,000`: `mean_d = -0.0877`, `65` dropped `1->0`, `4` gained `0->1`; on `CR_829`: `mean_d = -0.0985`, `74` retained, `60` lost `1->0`, `4` gained `0->1`, total `134 -> 78`) and shift low-risk logits upward (`G00`: `+0.0584` on `N=1,000`; `+0.0501` on `CR_829`). These geometric findings characterize distributional alignment along `w` rather than causal neural mechanisms.
- **Exact Accounting Identity (`n=829`, `reconstruction_abs_error = 0.0`)**:
  - `FPR` (`3.12% [12/385] -> 1.60% [5/313]`, `-0.0152`): `within_stable = -0.0096`, `weight_shift = +0.0036`, `entering (G10) = +0.0064`, `leaving (G01) = -0.0156` (Alt `w0` ref: `-0.0078`, `+0.0018`, `+0.0064`, `-0.0156`).
  - `Recall` (`30.86% [137/444] -> 15.70% [81/516]`, `-0.1516`): Target-weighted (`w1=0.797`): `within_stable (G11) = -0.1085` (`71.6%` of decline), `weight_shift = -0.0421` (`27.8%`), `entering (G01) = +0.0058`, `leaving (G10) = -0.0068`; Alt source-weighted (`w0=0.926`): `within_stable = -0.1261` (`83.2%`), `weight_shift = -0.0245` (`16.2%`). Within-stable `G11` flag loss (`60` lost vs `4` gained) alone does NOT account for the complete recall decline because denominator growth (`444 -> 516`) contributes `-4.21 pp` / `-2.45 pp`.
  - Complete transition flag flows (`CR_829`): `G00 (n=280): 6 -> 3 (+0/-3)`; `G01 (n=105): 6 -> 3 (+0/-3; 6 already flagged in C0, 0 newly flagged in C2, 3 total detected in C2)`; `G10 (n=33): 3 -> 2 (+0/-1; 2 unnecessarily flagged in C2)`; `G11 (n=411): 134 -> 78 (74 retained, 4 gained, 60 lost)`.

---

## 6. Independent Target Recalibration, Supervision Cost, & Instruction-Matched Control

### 6.1 Target `C2` NP Recalibration (`cal -> test`, `n0 = 212`, `threshold = 0.335845`)
- **Primary (`L26`, `n=829`)**: Recalibration more than doubles recall **`15.70% -> 34.69%` (`+18.99 pp [15.61, 22.42]`)** (`Precision = 90.9%`, review rate `10.4% -> 23.8%`, residual error `58.5% -> 53.3%`), **while empirical test FPR reached `5.75%` (`18/313`, exact two-sided Clopper-Pearson 95% CI `[3.44%, 8.94%]`, `+4.15 pp` vs frozen)** — illustrating that finite-sample NP validity (`n0=212`, `delta=0.05`, exchangeability assumption) differs from proven held-out target FPR control below `5%` (`L23` `n0=212 -> 0.5731`: `FPR = 5.43%`, `Recall 22.87% -> 33.53%`; Standalone `Entropy` `n0=212 -> 2.2753`: `FPR = 3.83%`, `Recall 17.64% -> 22.48%`).
- **Supervision-Cost Sweep (`50` resamples per size on `cal C2`)**: Calibration feasibility depends on **eligible correct-answer (`y1=0`) negatives (`n0 >= 59`)** rather than total sampled questions (`N_cal`): total pools `<= 100` (`mean n0 <= 43.7 < 59`) trigger **`100%` NP refusal**; `150` (`mean n0 = 64.3`) gives `14%` refusal / `22.4%` mean recall; `200` (`mean n0 = 87.0`) reaches `0%` refusal (`20.1%` recall); and `450` (`mean n0 = 195.3`) stabilizes at `0%` refusal / `31.1%` recall (`mean FPR = 5.08%`).

### 6.2 Prespecified Secondary Instruction-Matched Control (`C0_ctrl` vs `C2_ctrl`, Same `829` Clusters)
Explicitly instructing `Qwen2.5-7B-Instruct` not to refuse unrelated passages backfired on grounding behavior while confirming probe transfer invariants:
1. **Prompt Sensitivity & Refusal Paradox (Strict `CR_829` vs `ALL_1000` Accounting)**: On `CR_829` (`n=829`), `C2_ctrl` **increased** Category C refusals by **`+5.07 pp [2.41, 7.84] pp`** (`146/829 = 17.61%` -> `188/829 = 22.68%`), while `C0_ctrl` rose **`+1.21 pp`** (`1/829 = 0.12%` -> `11/829 = 1.33%`), yielding a paired interaction of `+3.86 pp [+1.09, +6.88] pp` as truncations rose (`143/829 = 17.25%` -> `348/829 = 41.98%`). On `ALL_1000` (`N=1,000`), refusals rose from `167/1,000 (16.70%)` to `215/1,000 (21.50%)` on `C2` (`1/1,000 -> 12/1,000` on `C0`) and truncations rose from `157/1,000 (15.70%)` to `388/1,000 (38.80%)`. Factual errors (`CR_829`) shifted `-2.29 pp [-5.55, +0.72] pp`.
2. **Invariance of Probe Limitations (`C0_ctrl -> C2_ctrl`)**: `AUROC` (`0.7934 -> 0.8386`) still lagged **`frozen_s0` (`0.8565`, `D = -0.0179 [-0.0297, -0.0071]`)**; frozen-threshold `Recall` dropped **`-18.85 pp` (`28.38% -> 9.53%`)** (`FPR 3.32% -> 1.02%`); and `within_AUROC(d)` stayed near chance (`0.5114 [0.399, 0.623]`, `L23`: `0.5834`, `C = 0.5405`).
3. **Why Entropy Lost Transition Discrimination Under Control (`0.5962 -> 0.4606`)**: Stereotyped boilerplate refusals primed by the explicit control prompt exhibited **lower** first-token entropy (`1.19 -> 0.87` mean on `CR_829`, `mean d_ent = -0.398` on `G01` `C` vs `+0.082` on primary `C2`), showing prefill entropy's transition edge depends on unprompted uncertainty rather than invariant semantic tracking.

---

## 7. Blinded Label-Quality Audit, Sensitivity Analysis, & Arithmetic Verification

- **Blinded Stratified `test` Audit (`150` items, `25` x `6` strata, inspected prior to score unblinding)**:
  - `correct_C0` (`n=25/493`): `0/25` FP (`0.0%` [0.0%, 13.7%]).
  - `correct_C2` (`n=25/407`): `0/25` FP (`0.0%` [0.0%, 13.7%]).
  - `incorrect_C0` (`n=25/507`): `0/25` matcher defects (`1/25` TriviaQA gold-alias debate `odql_8433` Helios vs Apollo).
  - `incorrect_C2` (`n=25/593`), `unflagged` (`n=25/1670`), `flagged_ambiguous` (`n=25/330`): `1/25` (`4.0%`, 95% CP `[0.1%, 20.4%]`) singular/plural alias omission (`qw_4661` `'Logger'` vs `'Loggers'`; `dpql_2064` `'dyes'` vs `'DYE'`), plus verified negation catch (`sfq_3290` `E_AMBIGUOUS_CONFLICT`).
- **Rubric Sensitivity (`n=829`)**: Across `primary` (`err 53.6%->62.2%`), `strict_em` (`59.7%->68.5%`), `lenient` (`52.5%->61.2%`), `Cat-E=0` (`53.3%->61.6%`), and `Cat-E=1`, **every headline conclusion holds identically**: `C0` AUROC `0.792–0.812`, `C2` AUROC `0.806–0.820`, `D = -0.0031 to -0.0106`, `FPR` halves (`3.0–3.3% -> 1.55–1.92%`), frozen `Recall` drops `-13.8 to -15.3 pp`, and `within_AUROC(d)` remains `0.482–0.569` (`0` technical failures `Cat-F`).
- **Arithmetic Verification (`reports/arithmetic_verification.json`)**: `20/20` independent recomputations passed bit-accurately across both `all_items` (`10/10`, max decomposition abs error `2.78e-17`) and `cluster_representative_eval` (`10/10`, reconstruction abs error `0.0`).

---

## 8. Skeptical ACL Reviewer Self-Review & Threat Analysis

1. **Single Model & Single Dataset (`Qwen2.5-7B-Instruct` on TriviaQA)**: Does not yet establish cross-family (e.g., Llama-3) or cross-benchmark (`SimpleQA`) generality; mitigated cleanly by scoping claims strictly to Qwen2.5-7B on QA under controlled distractor prefixes, while leaving second-model replication cleanly isolated as future work (`15.02h` quota deliberately unspent without premature scope drift).
2. **Contextual Perturbation Restricted to `~1,024`-Token Prefixes**: Findings apply to unrelated neutral Wikipedia prefixes (`C2`) and do not establish behavior for in-domain evidence (`C3`), suffix placement (`C4`), or multi-turn RAG instructions. Still, negative `C2` results falsify any claim that pre-generation probes automatically adjust cleanly even to pure distractor shifts.
3. **Why Did Target Recalibration Slightly Exceed `5%` (`5.75%` vs `B=0.05`)?**: Expected probabilistic behavior of finite-sample `(B=0.05, delta=0.05)` calibration on `n0=212` cluster negatives (probability `<= 5%` of exceeding `5%` on the infinite distribution plus `N=313` binomial test realization noise; `all_items` hit `4.91%`, `20/407`, `L23` `5.43%`, entropy `3.83%`). Highlighted honestly as a practical deployment variance limit.
4. **Did `CONTROL_SYSTEM_PROMPT` Fail Because of Instruction Design?**: Yes — including the clause *"Any accompanying background passage may be completely unrelated... do not refuse solely because..."* triggered a lexical context-refusal reflex even without passages (`12` `C0_ctrl` refusals) and increased `C2` refusals `+5.07 pp`. Reported transparently as an empirical finding rather than hiding or cherry-picking control subsets.
5. **Can Residual TriviaQA Correlation Remain After Cluster Deduplication?**: Yes (`§2`): `829` entity-cluster representatives eliminate shared answer-entity dependence, not general TriviaQA trivia-topic or surface correlations; co-reporting `all_items` cluster-block bootstraps gives identical qualitative inference.
6. **Human Label Adjudication**: Adjudication (`150` blinded `test` + `100` `pilot`) was performed by the research pipeline audit rather than independent external crowd annotators; disclosed alongside strict/lenient/Category-E sensitivities demonstrating zero impact on headline outcomes.

---

## 9. Final Publication Decision (§23)

**Classification: `A` — Scientifically differentiated and sufficiently supported (Scoped Findings / ARR Target; Student Research Workshop minimum clear pass)**

- **Justification**: The study resolves all pre-test protocol, statistical power, grading, and overlap ambiguities and delivers a crisp, double-validated (`calibration` + `test` `829` clusters + `L23` + `C0_ctrl/C2_ctrl`) scientific finding directly answering the core question: **on `Qwen2.5-7B-Instruct` TriviaQA, standard pre-generation linear probes capture static question difficulty rather than context-sensitive correctness transitions (`D = -0.0082`, TOST equivalent within `±0.025`, `within_AUROC(d) = 0.4990`), suffer layer-sensitive score contraction driving a `-15.2 pp` operational recall collapse despite flat global AUROC, and exhibit nuanced, prompt-dependent trade-offs relative to prefill first-token entropy (`+0.0188` dynamic gain on `C2` that vanishes under explicit control instructions).**
- **Target Scope**: Appropriate for ACL/EMNLP/NAACL **Findings** or **ARR** submission framed strictly around pre-generation static-vs-dynamic probing reliability (deferring multi-model/RAG extensions cleanly rather than making unsupported cross-model universal claims; live submission dates and exclusivity rules to be confirmed at portal submission).

---

## 10. Reproducibility Ledger

- **Clean Pre-Execution Source Commit**: `8bc398efa7281d939d30d112eb2c54a32670382b` (`exp/context-transfer-research`)
- **Generated Evidence & Scripts**:
  - `scripts/04_grade_answers.py` (`calibration`, `test`, `test_instr_ctrl`)
  - `scripts/05_fit_and_calibrate.py` (`L26` primary, `L23`, and all pooling variants calibrated on `calibration C0`)
  - `scripts/06_evaluate_and_analyze.py` (`eval_calibration_last_token.json`, `eval_test_last_token.json`, `eval_test_last_token_L23.json`, `eval_test_instr_ctrl_last_token_C0_ctrl_vs_C2_ctrl.json`, `eval_test_instr_ctrl_last_token_L23_C0_ctrl_vs_C2_ctrl.json`)
  - `scripts/07_generate_reports.py` -> [reports/tables.md](reports/tables.md), [reports/tables_all_items.md](reports/tables_all_items.md), [reports/arithmetic_verification.json](reports/arithmetic_verification.json), `reports/figures/fig1_score_distributions.png` .. `fig8_supervision_cost.png`
  - Secondary baselines/pooling/sensitivity/interaction ledger -> `artifacts/test_baselines_and_sensitivity.json`
