# Audited Prospective Power & Transition Precision Analysis (`POWER_ANALYSIS.md`)

**Date**: 2026-12-15  
**Source Inputs**: Corrected independent `n=200` (`156`-cluster) planning pilot (`eval_pilot_last_token.json`, `L26 C=0.0001`), cluster manifests (`split_{calibration,test}.json`), and `POWER_AUDIT.md` (Priority Zero code audit).  
**Simulation Artifacts**: `scratch/power_phase9_results.json` via repaired `src/power.py` (`n_mc = 500`, `n_boot_inner = 250`, `B = 0.05`, `delta = 0.05`, `alpha = 0.05`, `auroc_noninf_margin = -0.05`, `recall_fpr05_decline_margin = -0.05`, `seed = 1729`).  
**Epistemic Rule**: Zero `calibration` or `test` outcomes were generated or inspected. All estimates derive strictly from independent pilot parameters and outcome-blind cluster sizes.

---

## 1. Resolution of Phase 8 Non-Inferiority Power Discrepancy (Summary of `POWER_AUDIT.md`)

Phase 8 reported `~99.0%–99.7%` AUROC non-inferiority power at `delta_auroc_true = -0.036` despite pilot paired uncertainty `delta_AUROC = -0.0358 [-0.0800, +0.0062]` (`1-sided low = -0.0716`). Our 12-point audit caught the exact defect:
1. **Wrong Binormal Jacobian (`2.5` vs `~7.0`)**: Old `src/power.py` computed `sigma1 = sigma0 + 2.5 * delta_auroc_true` instead of inverting `AUROC(sigma) = Phi(sigma / sqrt(2))` (`d(sigma)/d(AUROC) = 7.00` at `AUROC_0 = 0.878`). Passing `-0.036` produced `sigma1 = 1.560` -> **`achieved_delta_auroc = -0.0133`** (`+0.037` above the `-0.05` margin with `SE = 0.0080`, giving `99.5%` power!).
2. **Additional Pre-Audit Gaps Fixed**: Unmodeled target score compression (`0.82–0.84x` SD ratio), omitted transition score continuity (`corr = 0.953` vs binormal flip jumps `0.859`), omitted within-cluster correlation in `all_items`, and unlogged `source_unbreached_rate` / `n_boot_undefined`.

Under the repaired exact inverse (`binormal` + DGP-calibrated `pilot_anchored`) at `N = 829` (`cluster_rep`) and `N = 1,000` (`all_items`):
- **At `delta_AUROC = -0.036`**: NI power is **`40.2%` (`cluster_rep`) / `38.0%` (`all_items`)** under `binormal` (`achieved = -0.0353/-0.0370`, `SE = 0.0107/0.0098`) and **`23.2%` / `25.0%`** under `pilot_anchored` (`corr = 0.963`, `SE = 0.0137/0.0125`) — closely matching the user's analytic diagnostic (`36.4% / 41.2%`).
- **At `delta_AUROC = -0.050` (Exact Null Boundary)**: Nominal rejection is **`6.6%` (`cluster_rep`) / `4.8%` (`all_items`, `ICC=0.25`)**.
- **At `delta_AUROC = -0.025`**: NI power rises to **`77.2%` / `80.6%`** (`binormal`) and **`49.6%` / `60.8%`** (`pilot_anchored`).

---

## 2. Partition Cluster Structure & NP Order-Statistic Conservatism

| Partition | Total Items (`N`) | Unique Clusters (`N_clusters`) | Singletons | Multi-Item Clusters | Max Cluster Size | Estimand Role (`PROTOCOL v0.3`) |
|---|---:|---:|---:|---:|---:|---|
| `pilot` | 200 | **156** | 128 | 28 (`72` items) | 6 | Independent planning pilot (`156` clusters) |
| `train` | 800 | **676** | 595 | 81 (`205` items) | 6 | Source probe fitting (`C0`) |
| `dev` | 200 | **173** | 154 | 19 (`46` items) | 4 | Source layer/regularization selection (`C0`) |
| `calibration` | 600 | **490** | 426 | 64 (`174` items) | 7 | **`490` clusters primary i.i.d.** (`600` cluster-block sensitivity) |
| `test` | 1,000 | **829** | 723 | 106 (`277` items) | 11 | **`829` clusters primary i.i.d.** (`1,000` cluster-block sensitivity) |

At exact NP calibration (`B = 0.05, delta = 0.05`, `src/calibration.py`):
- `n0 = 240–260` (`490` cal clusters @ `~49–53%` `C0` acc): `rank_k = 234–253`, binomial survival `0.042–0.050`, **expected source FPR `2.90%–3.07%`**.
- *(Reference only — NOT i.i.d.)* `n0 = 290–310` (`600` items): `rank_k = 282–302`, `2.89%–3.09%`. Because source FPR starts `~2 pp` below `5%`, small positive target shifts without heavy tail expansion struggle to trigger an exact `FPR > 0.05` binomial breach.

---

## 3. Multi-Scenario Prospective Power (`n_mc = 500`, `n_boot_inner = 250`)

Repaired baseline generative rates from audited pilot (`cluster_rep`: `p_y0 = 0.500`, `p_01 = 0.2051`, `p_10 = 0.0769`; `all_items`: `p_y0 = 0.465`, `p_01 = 0.2056`, `p_10 = 0.0753`; `auc_separation_sigma = 1.55` -> `AUROC_0 = 0.8635`). All `cal_success_rate = 100%`, `n_boot_undefined = 0`.

### 3.1 Parametric Scenarios (`cluster_rep` i.i.d. `490/829` vs. `all_items` `600/1000` w/ `ICC=0.25`)

| Scenario (`mode`, `delta_AUROC`, `shift`, `comp`) | Regime | Achieved `dAUC` (`boot SE`) | Source Unbreach | Marg `FPR>5%` | Marg `NI > -0.05` | **Joint `H1`** | `Recall@5%` Decline `< -0.05` *(ach `dRec`)* |
|---|---|---:|---:|---:|---:|---:|---|
| `binormal`, `-0.036`, `+0.15`, `0.85` | `cluster_rep (490/829)` | `-0.0353` (`0.0107`) | `99.4%` | `0.0%` | **`40.2%`** | **`0.0%`** | `10.8%` *(`-0.080`)* |
| `binormal`, `-0.036`, `+0.15`, `0.85` | `all_items (600/1000, ICC=0.25)` | `-0.0370` (`0.0098`) | `99.0%` | `0.2%` | **`38.0%`** | **`0.0%`** | `17.2%` *(`-0.086`)* |
| `pilot_anchored`, `-0.036`, `+0.10`, `0.84` | `cluster_rep (490/829)` | `-0.0384` (`0.0137`) | `99.8%` | `0.8%` | **`23.2%`** | **`0.0%`** | `6.2%` *(`-0.077`)* |
| `pilot_anchored`, `-0.036`, `+0.10`, `0.84` | `all_items (600/1000, ICC=0.25)` | `-0.0377` (`0.0125`) | `99.8%` | `0.4%` | **`25.0%`** | **`0.0%`** | `4.0%` *(`-0.059`)* |
| `binormal`, `-0.025`, `+0.30`, `0.90` | `cluster_rep (490/829)` | `-0.0244` (`0.0105`) | `99.4%` | `4.6%` | **`77.2%`** | **`3.2%`** | `3.2%` *(`-0.056`)* |
| `binormal`, `-0.025`, `+0.30`, `0.90` | `all_items (600/1000, ICC=0.25)` | `-0.0260` (`0.0096`) | `99.0%` | `6.0%` | **`80.6%`** | **`3.4%`** | `4.2%` *(`-0.062`)* |
| `pilot_anchored`, `-0.025`, `+0.25`, `0.88` | `cluster_rep (490/829)` | `-0.0272` (`0.0137`) | `99.8%` | `10.0%` | **`49.6%`** | **`3.0%`** | `2.2%` *(`-0.053`)* |
| `pilot_anchored`, `-0.025`, `+0.25`, `0.88` | `all_items (600/1000, ICC=0.25)` | `-0.0265` (`0.0125`) | `99.8%` | `8.4%` | **`60.8%`** | **`3.8%`** | `0.6%` *(`-0.035`)* |
| `binormal`, `-0.020`, `+0.65`, `0.95` | `cluster_rep (490/829)` | `-0.0193` (`0.0111`) | `99.4%` | **`71.6%`** | **`86.4%`** | **`60.8%`** | `1.6%` *(`-0.044`)* |
| `binormal`, `-0.020`, `+0.65`, `0.95` | `all_items (600/1000, ICC=0.25)` | `-0.0210` (`0.0101`) | `99.0%` | **`86.6%`** | **`90.0%`** | **`77.2%`** | `3.4%` *(`-0.051`)* |
| **Null NI boundary**, `-0.050`, `0.00`, `1.0` | `cluster_rep (490/829)` | `-0.0492` (`0.0111`) | `99.4%` | `0.4%` | **`6.6%`** | `0.0%` | `31.2%` *(`-0.109`)* |
| **Null NI boundary**, `-0.050`, `0.00`, `1.0` | `all_items (600/1000, ICC=0.25)` | `-0.0510` (`0.0101`) | `99.0%` | `0.8%` | **`4.8%`** | `0.0%` | `40.2%` *(`-0.115`)* |

### 3.2 Paired Empirical Resampling Over Actual Repaired Pilot Clusters (`L26`)

Resampling actual repaired `pilot` clusters (`156` clusters -> `490 cal` / `829 test` cluster-draws) preserves the exact non-Gaussian tail compression and `-20.8 to -23.9 pp` pilot `Recall@5% FPR` drop (note: empirical pilot bootstrap reflects uncertainty in one `n=200` / `156`-cluster pilot, where `pilot` observed `delta_R@5% = -0.208 [-0.438, +0.023]`):

| Empirical Shift Sensitivity | Regime | Mean `dAUC` (`boot SE`) | Marg `FPR>5%` | Marg `NI > -0.05` | **Joint `H1`** | **`Recall@5% < -0.05` Power** *(mean `dR@5%`)* |
|---|---|---:|---:|---:|---:|---|
| **`pilot_raw` (`extra_shift = 0.00`)** | `cluster_rep (490/829)` | `-0.0350` (`0.0122`) | `55.4%` | `32.8%` | **`11.4%`** | **`98.2%`** *(`-0.251`)* |
| **`pilot_raw` (`extra_shift = 0.00`)** | `all_items (600/1000)` | `-0.0349` (`0.0102`) | `11.2%` | `44.2%` | **`1.2%`** | **`91.8%`** *(`-0.206`)* |
| `pilot + 0.15` | `cluster_rep (490/829)` | `-0.0350` (`0.0122`) | `92.0%` | `32.8%` | **`27.2%`** | **`98.2%`** *(`-0.251`)* |
| `pilot + 0.15` | `all_items (600/1000)` | `-0.0349` (`0.0102`) | `77.4%` | `44.2%` | **`29.6%`** | **`91.8%`** *(`-0.206`)* |
| `pilot + 0.30` | `cluster_rep (490/829)` | `-0.0350` (`0.0122`) | `96.8%` | `32.8%` | **`31.4%`** | **`98.2%`** *(`-0.251`)* |
| `pilot + 0.30` | `all_items (600/1000)` | `-0.0349` (`0.0102`) | `100.0%` | `44.2%` | **`44.2%`** | **`91.8%`** *(`-0.206`)* |

*(Note: Why is `joint_h1` lower than `min(marginal)` in `pilot_raw`? Because random pilot resamples with high `C0` AUROC or negative `dAUC` fluctuate negatively with `FPR` breach or `source_unbreached = 99.4%`. Moreover, normal-tail binormals under-predict the `L26` upper-tail `Recall@5%` drop seen in the real non-Gaussian `pilot` activations: `-0.07` binormal vs `-0.21` to `-0.25` pilot empirical!)*

---

## 4. Transition Precision (`G01` vs. `G10`)

Using exact audited `pilot` transition rates (`cluster_rep`: `16/156 = 10.3% G01`, `6/156 = 3.8% G10`; `all_items`: `22/200 = 11.0% G01`, `7/200 = 3.5% G10`):

| Evaluation Scope | `N` | Expected `n_G01` | Expected `n_G10` | 95% Half-Width `Pr(d>0\|G01)` *(p=0.5)* | 95% Half-Width `Pr(d<0\|G10)` *(p=0.5)* | 95% Half-Width `within_auroc_d` |
|---|---:|---:|---:|---:|---:|---:|
| Pilot `cluster_rep` *(obs)* | 156 | `16.0` | `6.0` | `±0.245` | `±0.400` | `±0.277` |
| Pilot `all_items` *(obs)* | 200 | `22.0` | `7.0` | `±0.209` | `±0.370` | `±0.250` |
| **Tier B `test` `cluster_rep`** | **829** | **85.0** | **31.9** | **`±0.106`** | **`±0.173`** | **`±0.118`** |
| Tier B `test` `all_items` | 1,000 | 110.0 | 35.0 | `±0.093` | `±0.166` | `±0.110` |

**Implication Locked in `PROTOCOL v0.3` / `v0.3.1`**: `test` (`829` independent clusters) provides solid confirmatory precision for **static vs. context incremental AUROC** (`SE ≈ 0.011–0.014` -> tight `[-0.02, +0.02]` CIs vs `+0.025` exclusion bound) and high sensitivity for **pilot-scale `Recall@5%` loss** (`91.8%–98.2%` empirically when non-Gaussian tail compression holds), while keeping **joint `H1` FPR-breach** honest (low power under small shifts -> failure to reject is NOT safety) and keeping **rare `G10` (`n ≈ 32` clusters) transition contrasts secondary / mechanistic**.

---

## 5. Marginal vs. Joint H1 vs. Family-Wise Holm-Bonferroni (`alpha_FW = 0.05`) Power (`v0.3.1`)

Under `PROTOCOL v0.3.1`, confirmatory claims `{C1, C2, C3}` (IUT `H1`, matched-5%-FPR recall decline `< -0.05`, and one-sided incremental AUROC exclusion `H0: D >= +0.025`) are controlled via exact step-down Holm-Bonferroni at `alpha_FW = 0.05` (`src/power.py`). Parametric scenarios used `n_mc = 250` (`n_boot_inner = 200`); empirical pilot-resampling used `n_mc = 400` (`n_boot_inner = 200`).

### 5.1 Parametric Scenarios (`n_mc = 250`, MC SE in parentheses)

Because standard generative `binormal`/`pilot_anchored` transitions move `s1` via `+sigma1 * y1`, they generate `D = AUROC(s1, y1) - AUROC(s0, y1) ≈ +0.060 to +0.082`, so parametric `C3` exclusion power is `0.0%` by construction:

| Scenario (`mode`, `delta_AUROC`, `shift`, `comp`) | Regime | `joint_h1` | `holm_C1` | `marg_C2` | `holm_C2` |
|---|---|---:|---:|---:|---:|
| `pilot_anchored`, `-0.036`, `+0.10`, `0.84` | `cluster_rep (490/829)` | `0.0%` | `0.0%` | `5.6%` (`1.45%`) | `1.6%` (`0.79%`) |
| `pilot_anchored`, `-0.036`, `+0.10`, `0.84` | `all_items (600/1000)` | `0.0%` | `0.0%` | `2.4%` | `0.4%` |
| `binormal`, `-0.025`, `+0.30`, `0.90` | `cluster_rep (490/829)` | `1.6%` (`0.79%`) | `0.8%` | `—` | `0.4%` |
| `binormal`, `-0.025`, `+0.30`, `0.90` | `all_items (600/1000)` | `6.0%` (`1.50%`) | `3.2%` | `—` | `1.6%` |
| `binormal`, `-0.020`, `+0.65`, `0.95` | `cluster_rep (490/829)` | `60.8%` (`3.09%`) | `43.2%` (`3.13%`) | `—` | `—` |
| `binormal`, `-0.020`, `+0.65`, `0.95` | `all_items (600/1000)` | `76.8%` (`2.67%`) | `56.4%` (`3.14%`) | `—` | `—` |
| **Null NI boundary**, `-0.050`, `0.00`, `1.0` | `cluster_rep (490/829)` | `0.0%` | `—` | `30.4%` | `10.4%` (`1.93%`) |
| **Null NI boundary**, `-0.050`, `0.00`, `1.0` | `all_items (600/1000)` | `0.0%` | `—` | `36.8%` | `18.4%` (`2.45%`) |

*(Note: At `binormal_mod` marginal NI power is `84.0%` / `82.8%` and marginal FPR-breach power is `3.6%` / `8.4%`; at the `-0.050` null boundary marginal NI rejection is `4.8%` / `3.6%`.)*

### 5.2 Exploratory Empirical Pilot Resampling (`n_mc = 400`, `n_boot_inner = 200`)

**Warning**: Empirical pilot-resampling estimates resample from a single `n=200` (`156`-cluster) pilot and reflect finite-sample DGP uncertainty; **they are exploratory planning sensitivities, NOT guaranteed future test outcomes**:

| Scenario | Regime | Mean `dAUC` / `d_inc` / `dR@5%` | `joint_h1` (`SE`) | `holm_C1` (`SE`) | `marg_C2 -> holm_C2` (`SE`) | `marg_C3 -> holm_C3` (`SE`) | `holm_both_C2_C3` |
|---|---|---|---:|---:|---:|---:|---:|
| `pilot_raw` (`+0.00`) | `cluster_rep (490/829)` | `-0.0352` / `-0.0040` / `-0.2529` | `11.25%` (`1.58%`) | `10.25%` (`1.52%`) | `98.25% -> 94.75%` (`1.12%`) | `100.0% -> 99.75%` (`0.25%`) | `94.5%` |
| `pilot_raw` (`+0.00`) | `all_items (600/1000)` | `—` | `0.75%` (`0.43%`) | `0.50%` | `91.25% -> 82.75%` (`1.89%`) | `100.0% -> 100.0%` | `82.75%` |
| `pilot + 0.15` | `cluster_rep (490/829)` | `—` | `27.5%` | `24.75%` | `-> 94.75%` | `-> 99.75%` | `—` |
| `pilot + 0.15` | `all_items (600/1000)` | `—` | `28.75%` | `25.50%` | `-> 84.25%` | `-> 100.0%` | `—` |
