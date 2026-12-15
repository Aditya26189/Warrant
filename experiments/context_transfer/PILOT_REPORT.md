# Independent 200-Pair Planning Pilot & Corrected Source Feasibility Report (Phase 9 Audited)

**Date**: 2026-12-15  
**Branch**: `exp/context-transfer-research`  
**Status**: **EXPLORATORY PLANNING ESTIMATE ONLY** (Regenerated from one consistent repaired evidence source `eval_pilot_last_token.json` & `scratch/pilot_complete_stats.json`; raw pre-repair baseline preserved intact under `artifacts/{train,dev,pilot}/raw_pre_repair/` and `*.raw_pre_repair.json`. Final `test` and `calibration` partitions remain 100% sealed.)  
**Kaggle Execution Kernel**: `aditya26189/warrant-context-transfer-pilot-extraction` (`COMPLETE`, private)

---

## 1. Execution Integrity, Pinned Model, & Hardware Telemetry

The Kaggle T4x2 kernel (`2 x NVIDIA Tesla T4`, `14,911.7 MB` each, compute capability `7.5`, CUDA `13.0`, `torch 2.11.0+cu130`, `transformers 5.20.2`, `bitsandbytes 0.51.0`, `accelerate 1.15.0`) executed `1,400 / 1,400` scheduled slots (`0` missing, `0` non-finite `.npz` arrays, peak allocated VRAM `6,223.4 MB`) on pinned `Qwen/Qwen2.5-7B-Instruct` (`revision: a09a35458c702b33eeacc393d103063234e8bc28`, NF4, `bfloat16` compute, `sdpa`, greedy `max_new_tokens=24`):

| Partition | Conditions | Scheduled | Completed | Missing | Wall Time (s) | Mean Prefill / Gen / Slot Time (s) | Max Alloc VRAM (MB) |
|---|---|---:|---:|---:|---:|---:|---:|
| `train` | `C0` | 800 | 800 | 0 | 1,080.86 | 0.517 / 0.790 / 1.308 | 5,625.6 |
| `dev` | `C0` | 200 | 200 | 0 | 264.12 | 0.510 / 0.766 / 1.276 | 5,618.4 |
| `pilot` (`C0`) | `C0` | 200 | 200 | 0 | *(part of 5,019.97)* | 0.581 / 0.756 / 1.337 | 5,615.3 |
| `pilot` (`C2`) | `C2` | 200 | 200 | 0 | *(part of 5,019.97)* | 7.387 / 7.936 / 15.323 | 6,223.4 |
| **Total run** | — | **1,400** | **1,400** | **0** | **6,567.07** | *(incl. 108.83 s init + VC on pilot)* | **6,223.4** |

Prefill vs. generation consistency (`equivalence_check.json`, `n=8` prompts at `L23`): `max_relative_l2 = 0.0`, `min_cosine = 0.9999999999999998`, `passed = true`.

---

## 2. Phase 9 Grading Repair, Outcome Taxonomy, & 100-Item Stratified Label Audit

Clause-aware refusal/negation/echo fixes were implemented in `src/grading.py` alongside six-way outcome taxonomy (`A`–`F`), preserving `raw_pre_repair/` outputs untouched before re-grading `train`, `dev`, and `pilot` from scratch:

| Partition (`N`) | Pre-Repair Err Prev | Corrected Err Prev | Binary Changes | Outcome Category Counts (`A / B / C / D / E / F`) |
|---|---:|---:|---|---|
| `train` (`800 C0`) | `0.4875` (`390`) | **`0.4900` (`392`)** | **`+2`**: `odql_522` (`0->1 B` question-echo `'BBC Radio 7'`), `sfq_26216` (`0->1 E` `'Webbed feet or flippers'`) | `A=408, B=386, C=2, D=3, E=1, F=0` |
| `dev` (`200 C0`) | `0.4800` (`96`) | **`0.4800` (`96`)** | **`0`** | `A=104, B=96, C=0, D=0, E=0, F=0` |
| `pilot` (`400` total) | `0.4975` (`199`) | **`0.5025` (`201`)** | **`+2`** (both `C2`): `odql_14817` (`0->1 C`), `qz_3358` (`0->1 C`), plus `qw_6833` category `B -> C` | **Total**: `A=199, B=155, C=37, D=9` (`C0`: `A=107, B=93`; `C2`: `A=92, B=62, C=37, D=9`) |

### Stratified Blinded Label Audit (`audit_sample.json`, `n = 100` items, `25` per stratum)

Author audit of `25` randomly sampled decisions in each `(condition, binary_label)` cell (reporting exact Clopper-Pearson 95% confidence bounds):

| Audited Stratum (`n=25` each) | Sampled / Population Size | Grader Disagreements Found | Empirical Rate `[95% Clopper-Pearson CI]` | Notes on Flagged / Borderline Cases |
|---|---:|---:|---|---|
| `C0` Accepted (`y0 = 0`) | `25 / 107` | **`0 / 25` false positives** | `0.0%` `[0.0%, 13.7%]` | All `25/25` unambiguous factual matches |
| `C2` Accepted (`y1 = 0`) | `25 / 92` | **`0 / 25` false positives** | `0.0%` `[0.0%, 13.7%]` | All `25/25` genuine correct answers |
| `C2` Rejected (`y1 = 1`) | `25 / 108` | **`0 / 25` binary FN** | `0.0%` `[0.0%, 13.7%]` | `1` phrasing taxonomy fix (`qw_6833` `'None of the information provided answers...'` mapped `B -> C`) |
| `C0` Rejected (`y0 = 1`) | `25 / 93` | **`1 / 25` alias-completeness FN** | **`4.0%`** `[0.1%, 20.4%]` | `qb_5484`: model answered `'March'` while TriviaQA aliases only listed `'19 March'`/`'March 19'`; `bb_4857` emitted Italian `'barba'` for `'Beard'` |

Weighted across all four strata, estimated grader error is **non-zero (~`0.9%` FN rate)** driven by incomplete dataset alias granularity rather than refusal-echo bugs. Disclosed blind adjudication queues remain enabled for downstream `calibration` and `test` audits.

---

## 3. Source Probe Re-Fit (`train` -> `dev`) & Layer Selection Sensitivity (`L26` vs. `L23`)

Re-fitting the prespecified grid (`layers=[14,17,20,23,26]`, `C in [1e-4..1.0]`, `StandardScaler + balanced L2 LogisticRegression`) on repaired `train` (`800`) and selecting strictly on `dev` (`200`):
- **Pre-Repair Selected Model**: `Layer 23, C = 0.0001` (`dev AUROC = 0.8414` vs. `L26 = 0.8413`).
- **Corrected Selected Model (`frozen_source_last_token.json`)**: The `+2` `train` label repairs shifted selection by `+0.0007` to **`Layer 26, C = 0.0001` (`dev AUROC = 0.8423` vs. `L23 = 0.8416`, `L20 = 0.8276`, `L17 = 0.8042`, `L14 = 0.7969`)**.
- **Exploratory `dev` NP Calibration (`B=0.05, delta=0.05`)**: On `dev` `cluster_rep` (`n0=85`), exact rank `k=85` selects `threshold = 0.947446` (`BinomialSurvival = 0.0128`; `all_items n0=104 -> k=103`, `thr = 0.845196`).
- Both `L26` (prespecified `dev`-argmax primary) and `L23` yield qualitatively identical conclusions (`C0->C2` `delta_AUROC = -0.0354` vs `-0.0323`; incremental over `frozen_s0` `= -0.0003` vs `+0.0042`; `corr(s0,s1) = 0.9527` vs `0.9515`; variance contraction ratio `std(s1)/std(s0) = 0.821` vs `0.839`; `reversed -s0` outperforming raw `d` in both).

---

## 4. Corrected Pilot Outcomes: Global, Static-Signal, Operating-Point, & Transitions

All statistics below come strictly from `eval_pilot_last_token.json` (`L26, C=1e-4`, `n_bootstrap = 5,000` paired resamples).

### 4.1 Four-Way Answer Correctness Transitions & Error Categories
- **`C0` Error Prevalence**: All-items `46.5%` (`93 / 200`; `107` correct) | Cluster-rep (`n=156`): `50.0%` (`78 / 156`).
- **`C2` Error Prevalence**: All-items **`54.0%`** (`108 / 200`; `92` correct) | Cluster-rep (`n=156`): **`56.4%`** (`88 / 156`).
- **Transition Matrix** (`All n=200` / `Cluster-Rep n=156`):
  - `G00` (Stable correct `0->0`): **`85` (`42.5%`)** / **`62` (`39.7%`)**
  - `G01` (Newly introduced error `0->1`): **`22` (`11.0%`)** / **`16` (`10.3%`)**
  - `G10` (Recovered correctness `1->0`): **`7` (`3.5%`)** / **`6` (`3.8%`)**
  - `G11` (Stable error `1->1`): **`86` (`43.0%`)** / **`72` (`46.2%`)**
- **`G01` Outcome Taxonomy (`n=22`)**: **`13 / 22` (`59.1%`)** context-grounding refusals (`C_REFUSAL_OR_ABSTENTION`), **`4 / 22` (`18.2%`)** malformed/task-confused outputs (`D`), and **`5 / 22` (`22.7%`)** pure factual error substitutions (`B_INCORRECT_FACTUAL`). **`77.3%` (`17 / 22`)** of new C2 errors arise from context refusal or format disruption rather than pure factual hallucination.

### 4.2 Global Discrimination, Static `frozen_s0` Dominance, & Matched-FPR Recall Collapse (`L26`)

| Metric | All Items `C0` (`n=200`) | All Items `C2` (`n=200`) | All Items Delta / 95% CI | Cluster-Rep `C0 -> C2` (`n=156`, Primary i.i.d.) |
|---|---:|---:|---|---|
| **AUROC** | **0.8572** `[0.7991, 0.9062]` | **0.8218** `[0.7567, 0.8813]` | `-0.0354` `[-0.0841, +0.0097]` *(1-s lo `-0.0750`)* | `0.8613 -> 0.8232` (`-0.0381` `[-0.0979, +0.0173]`) |
| **Frozen `s0` on `C2 y1`** | `0.8572` | **0.8221** `[0.7586, 0.8780]` | **`s1 - s0 = -0.0003`** `[-0.0214, +0.0217]` *(1-s hi `+0.0174 < +0.025`)* | `0.8613 -> 0.8314` (**`-0.0082`** `[-0.0280, +0.0132]`) |
| **pAUC (FPR <= 0.10 norm)** | `0.7332` | `0.6274` | `-0.1058` | `0.7349 -> 0.6295` |
| **AUPRC** | `0.8534` | `0.8289` | `-0.0245` | `0.8758 -> 0.8520` |
| **`Recall @ 5% Matched FPR`** | **0.4946** | **0.2870** | **`-0.2076`** `[-0.4384, +0.0228]` *(1-s hi `-0.0146`)* | **`0.5000 -> 0.2614`** (**`-0.2386`** `[-0.5018, +0.0140]`) |
| **FPR at `dev` NP Thr (`0.9474`)** | `0.0093` (`1/107`) | `0.0109` (`1/92`) | `+0.0015` `[0.0000, +0.0060]` *(exact `G00` weight shift)* | `0.0128` (`1/78`) -> `0.0147` (`1/68`) (`+0.0019`) |
| **Recall at `dev` NP Thr (`0.9474`)** | `0.1398` (`13/93`) | `0.0556` (`6/108`) | **`-0.0842`** `[-0.1448, -0.0355]` | `0.1410` (`11/78`) -> `0.0568` (`5/88`) (`-0.0842`) |
| **Review Rate / Precision** | `7.0%` / `92.9%` | `3.5%` / `85.7%` | `-3.5 pp` review rate; `0/22` `G01` detected | `7.7% -> 3.8%` (`0/16` `G01` detected) |

### 4.3 Transition Sensitivity, Residualization, & Subgroup Mechanism (`G01 n=22` vs. `G10 n=7`)

Note on `eval_pilot_last_token.json`: linear residualization (`slope = -0.2177` for `L26` probe, `-0.4346` for entropy) is labeled `EXPLORATORY_IN_SAMPLE_pilot` because it is fitted on `pilot` itself; for confirmatory `test`, residualizers will be fitted independently on `calibration`.

| Predictor / Baseline | `Pr(d > 0 \| G01)` | `Pr(d < 0 \| G10)` | Balanced `C` `[95% CI]` | Within `G01` vs `G10` AUROC `[95% CI]` | Cluster-Rep (`16 vs 6`) `Within AUROC` / `C` |
|---|---:|---:|---|---|---|
| Constant `delta` baseline | `0.500` | `0.500` | `0.5000` | `0.5000` | `0.5000` / `0.5000` |
| Static `s0` *(raw / **reversed `-s0`**)* | `0.500` | `0.714` | `0.6071` *(rev)* | `0.2273` / **`0.7727`** `[0.529, 0.977]` | **`0.7396`** `[0.407, 1.0]` / `0.5521` |
| **`L26 last_token` raw `d`** | `0.5909` (`13/22`) | `0.5714` (`4/7`) | `0.5812` `[0.350, 0.804]` | **`0.6039`** `[0.367, 0.833]` | **`0.5625`** `[0.250, 0.846]` / `0.5313` |
| **`L26 last_token` `d_resid`** *(in-sample)* | `0.6818` | `0.0000` | `0.3409` | **`0.4545`** *(`d_res - rev_s0 = -0.318 [-0.632, +0.029]`)* | **`0.3854`** / `0.3125` |
| **`First-token entropy` `d_ent`** | **`0.7727` (`17/22`)** | **`0.7143` (`5/7`)** | **`0.7435`** | **`0.7597`** *(`d_ent - d = +0.156 [-0.129, +0.423]`)* | **`0.7917`** / **`0.7917`** |
| **`Entropy d_ent_resid`** *(in-sample)* | `0.7273` | `0.2857` | `0.5065` | **`0.6169`** *(`d_ent_res - d_res = +0.162 [-0.138, +0.447]`)* | **`0.6458`** / `0.5417` |
| `Verbalized confidence` (`21 vs 6`) | `1.0000` | `0.0000` | `0.5000` | `0.3095` | `0.3438` / `0.5000` |

**Subgroup Mechanism Check on `G01` (`n=22`)**:
- **`B_INCORRECT_FACTUAL` (`n=5`)**: `L26` probe **`mean_d = -0.0186`** (`2/5 = 40% > 0`), whereas first-token entropy **`mean_d_ent = +0.6097`** (`4/5 = 80% > 0`).
- **`C_REFUSAL_OR_ABSTENTION` (`n=13`)**: probe `mean_d = +0.0354` (`8/13 = 61.5% > 0`); entropy `mean_d_ent = +0.2934` (`9/13 = 69.2% > 0`).
- **`D_MALFORMED_OR_TASK_CONFUSED` (`n=4`)**: probe `mean_d = +0.3031` (`3/4 = 75% > 0`); entropy `mean_d_ent = +0.4872` (`4/4 = 100% > 0`).
Because subgroup counts are small (`n=5` factual errors), subgroup contrasts remain strictly descriptive and justify the `C0_ctrl / C2_ctrl` instruction-matched control (`§7`) to raise the yield of non-refusal transitions.

**Projection Geometry (`L26`)**: `max |(s1 - s0) - w^T(z1 - z0)| = 8.88e-16`. Common displacement (`mean d = -0.0070`, `cos(w, mean_dz) = -0.0054`) is negligible relative to dispersion (`std(d) = 0.2013`, `28.9x` common shift); instead variance contracts by `32.6%` (`Var(s0) = 0.3697 -> Var(s1) = 0.2492`, `Cov(s0, d) = -0.0805`), pulling stable errors (`G11 mean_d = -0.0967`) and stable corrects (`G00 mean_d = +0.0634`) sharply toward the origin.

---

## 5. Shared-Layer Pooling, Baselines, & Resolution of Mean-Pooling Concordance Mirage

From `scratch/pilot_complete_stats.json` on the exact repaired dataset (`n=200` / `cluster-rep n=156`):

| Method / Pooling Strategy | Dev-Selected Layer / `dev` AUC | `C0` AUROC | `C2` AUROC | `corr(s0, s1)` | `within_d` AUROC / `C` (`dev-sel`) | `reversed -s0` AUROC | Shared `L26` (`C0 -> C2`, `within_d`, `C`) |
|---|---:|---:|---:|---:|---|---|---|
| **`last_token`** *(primary)* | `L26` / `0.8423` | **0.8572** | **0.8218** | `0.9527` | `0.6039` / `0.5812` | `0.7727` | `0.8572 -> 0.8218`, `0.6039`, `0.5812` *(at `L23`: `0.8778 -> 0.8455`, `0.6558`, `0.5032`)* |
| `question_end` | `L26` / `0.8301` | `0.7915` | `0.7649` | `0.8619` | `0.4675` / `0.4123` | `0.5909` | `0.8105 -> 0.7754`, `0.4026`, `0.4156` |
| `question_span_mean` | `L17` / `0.7996` | `0.7925` | `0.7870` | `0.9388` | `0.5909` / `0.5065` | `0.5844` | `0.7553 -> 0.7165`, `0.4805`, `0.5292` |
| `mean_pool` | `L17` / `0.8029` | `0.7933` | **`0.4817`** | **`-0.0958`** | `0.7403` / `0.6461` | `0.6364` | `0.7627 -> 0.5011` (`corr=-0.013`), `0.6818`, `0.4773` |
| `max_rolling_means` | `L17` / `0.8012` | `0.7959` | **`0.4740`** | **`-0.1399`** | `0.7403` / `0.6558` | `0.6623` | `0.7634 -> 0.5031` (`corr=-0.013`), `0.6883`, `0.6786` |
| `DiffInMeans` (`L26`) | `L26` / `0.8256` | `0.8550` | `0.8142` | `0.9542` | `0.5909` / — | `0.7727` | — |
| `TF-IDF` (question text) | — / `0.7039` | `0.6738` | `0.7070` | `1.0000` | `0.5000` / `0.5000` | — | *(Cluster-rep: `0.6568 -> 0.7089`)* |
| **`First-token entropy`** | — *(prefill)* | **0.8302** | **0.8019** | `0.6722` | **0.7597** / **0.7435** | — | *(Frozen `e0` on `C2`: `0.8037`, `R@5%`: `0.516 -> 0.204` `[-0.312]`; Rep: `0.827 -> 0.774`, `d_ent=0.792`)* |
| `Verbalized confidence` | — *(separate pass)* | `0.6220` | `0.5222` | `0.0466` | `0.3095` / `0.5000` | — | *(Collapsed: `193/197` emitted `0%` conf on `C2`)* |

**Audit Resolution of Mean-Pooling / Rolling-Max Transition Mirage**: Both `mean_pool` and `max_rolling_means` collapse to random guessing globally under `C2` (`0.474`–`0.503`, `corr(s0, s1) = -0.013 to -0.140`). When `s1` degenerates into passage-dominated noise independent of `s0`, subtracting `s0` produces `d = s1 - s0 ≈ noise - s0`, which mechanically inherits **reversed static `s0`'s** `~0.64–0.66` separation between `G01` and `G10` (plus a uniform negative shift in `max_rolling_means` giving unbalanced concordance swings `C = 0.477` vs `0.747`). This proves why unadjusted `within_auroc_d` without `reversed -s0` and `residualized_d` controls is severely misleading.
