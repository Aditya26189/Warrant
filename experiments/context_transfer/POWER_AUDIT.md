# Priority Zero Power Simulation Audit (`POWER_AUDIT.md`)

**Date**: 2026-12-15  
**Audited Code**: Pre-repair `experiments/context_transfer/src/power.py::simulate_joint_h1_power` vs. Phase 9 repaired implementation (`src/power.py` + `tests/test_power_boundaries.py`)  
**Audit Baseline Run**: `n_cal=600, n_test=1000, p_y0=0.465, p_01=0.2056, p_10=0.0753, auc_separation_sigma=1.65, paired_corr=0.95, target_shift_delta=0.15, delta_auroc_true=-0.036, n_mc=200, n_boot_inner=120, seed=1729`

---

## 1. Root Causes of the `99–99.7%` Non-Inferiority Power Discrepancy

The user's diagnostic calculation (using pilot paired uncertainty `SE = 0.0217` scaled to `N=829–1000`, predicting `~36.4%–41.2%` NI power at `delta_AUROC = -0.036`) uncovered a **real implementation bug** in the Phase 8 version of `simulate_joint_h1_power`:

1. **Primary Bug — Wrong Sigma-to-AUROC Conversion Slope (`2.5` vs `~7.0`)**:
   - Line 93 of pre-repair `src/power.py` set `sigma1 = max(0.2, auc_separation_sigma + 2.5 * delta_auroc_true)`.
   - Under the unit-variance binormal model `AUROC(sigma) = Phi(sigma / sqrt(2))`, at `sigma0 = 1.65` (`AUROC_0 = 0.8783`), the derivative is `d(AUROC)/d(sigma) = phi(1.1667)/sqrt(2) = 0.1428`, meaning `delta_sigma / delta_AUROC = 7.00` (not `2.5`!).
   - Consequently, passing `delta_auroc_true = -0.036` yielded `sigma1 = 1.65 - 0.090 = 1.560`, which corresponds to theoretical `AUROC_1 = 0.8650` and an **achieved `mean_delta_auroc = -0.01334`** (barely 37% of the intended `-0.036` deterioration!). Sitting `+0.0367` above the `-0.05` non-inferiority margin with bootstrap `SE = 0.00803` put the cutoff `4.6` standard errors away from `-0.05`, trivially yielding **`99.5%` NI power**!
2. **Secondary Discrepancy — Transition Jumps & Unmodeled Score Contraction (`SE = 0.0080` vs Pilot-Scaled `~0.011`)**:
   - In the pre-repair `binormal` formulation (`s1 = latent[:, 1] + sigma1 * y1 + shift`), every label flip `y0 != y1` injected a `±1.56` score jump, pulling marginal `corr(s0, s1)` down to `0.8592` while leaving within-group `corr(s0, s1 | G00) = 0.9499` and `Var(s1) = 1.600` near `Var(s0) = 1.673` (no `0.835x` score compression).
   - Meanwhile, in the actual pilot (`corr(s0, s1) = 0.9517` marginally, `std_s1 / std_s0 = 0.8345`), `s1` retains static `s0` while contracting variance and adding outcome noise on transitions (`pilot` paired bootstrap `SE(dAUC) = 0.0217`, which scales to `~0.0097` at `N=1,000` before clustering, and larger with intra-cluster correlation).

---

## 2. Full 12-Point Systematic Audit Checklist

| # | Audit Item | Pre-Repair Status / Measured Value | Phase 9 Repaired Implementation |
|---|---|---|---|
| **1** | **Achieved vs intended population AUROCs** | Intended `0.8783 -> 0.8423`; achieved **`0.8789 -> 0.8656`** (**FAIL** — wrong Jacobian) | Exact inverse `sigma1 = sqrt(2) * norm.ppf(AUROC_1) * scale_1` in `binormal`; DGP bisection in `pilot_anchored`; achieves intended `AUROC_0, AUROC_1` within MC error (`< 0.002`) |
| **2** | **Achieved `delta_AUROC` vs scenario parameter** | Intended `-0.0360`; achieved **`-0.01334`** (**FAIL**) | Matches `delta_auroc_true` across `[-0.12, +0.05]` in both `binormal` and `pilot_anchored` modes |
| **3** | **Source & target score pairing** | Paired `latent[:, 0], latent[:, 1]` via Cholesky, but flipped items shifted ±1.56 directly | Retains paired `binormal` exact option PLUS adds `pilot_anchored` mode preserving high question-identity correlation across transitions |
| **4** | **Simulated transition probabilities** | `p_01_given_0`: target `0.2056`, achieved `0.2063`; `p_10_given_1`: target `0.0753`, achieved `0.0744` (**PASS**) | Verified exact |
| **5** | **Outcome prevalence coherence** | `p_y0`: `0.4632`; implied `p_y1`: `0.5395` (~`0.465*(1-0.075) + 0.535*0.206 = 0.540`) (**PASS**) | Verified exact |
| **6** | **Score correlation conditioning** | Within-group `G00=0.9499`, `G11=0.9496`, marginal `0.8592` (collapsed vs pilot marginal `0.9517`) | Both marginal and within-group correlations logged and reported explicitly (`achieved_marginal_corr_s0_s1`, `achieved_within_g00_corr`) |
| **7** | **Score variance compression modeled** | **NOT MODELED** (`Var(s0)=1.673`, `Var(s1)=1.600`) | Explicit `score_compression_ratio` scales `C2` noise SD cleanly while recalibrating `sigma1` so target `AUROC_1` stays exact |
| **8** | **Source calibration & test independence** | Separate draws on sequential `rng` (`y_cal, s_cal` independent of `y0, s0, y1, s1`) (**PASS**) | Verified independent (plus optional `use_oracle_threshold` for null-FPR boundary tests) |
| **9** | **One-sided NI confidence bound** | `np.percentile(d_aucs, 5.0) > -0.05` (**PASS**, matches `metrics.py::paired_bootstrap_metrics`) | Preserved identically; additionally checks `d_recs05` 95th percentile for `Recall@5% FPR` |
| **10** | **Cluster dependence represented** | Omitted (`490/829` & `600/1000` treated equally as i.i.d.) (**GAP**) | Added optional `cluster_sizes_cal`, `cluster_sizes_test`, `intra_cluster_corr`, + cluster bootstrap inside NI loop; plus `simulate_pilot_empirical_bootstrap_power` over actual pilot clusters; explicitly distinguishes i.i.d. cluster-rep from dependent all-items |
| **11** | **Joint event vs marginal intersection** | `joint = 0.045 < marginal_fpr = 0.055` because hidden check `src_ok = 0.990` (`not src_test['reject_null_breach']`) plus `ok_fpr & ok_noninf` intersection (**HIDDEN IN OUTPUT**) | Explicitly returns `source_unbreached_rate`, `cal_success_rate`, `marginal_fpr_breach_power`, `marginal_auroc_noninf_power`, `marginal_recall_at_fpr05_decline_power`, and `joint_h1_power` |
| **12** | **Undefined bootstrap draws & calibration refusals** | Refusals skipped (`pass_cal` denominator kept as `n_mc`, conservative) and empty `d_aucs` failed NI; undefined count not logged | Logs explicit `n_boot_undefined`, `cal_success_rate`, and fails closed (`continue` counts refusal toward failed calibration in joint power denominator) |

---

## 3. Verified Boundary Test Coverage (`tests/test_power_boundaries.py`)

All 7 newly added boundary tests execute and pass under `pytest`:
1. `delta_auroc_true == auroc_noninf_margin (-0.05)` -> nominal ~`5%` NI acceptance (`0.01 <= power <= 0.12`).
2. `delta_auroc_true < margin (-0.09)` -> conservative `< 3%` NI acceptance (`<= alpha`).
3. Identical source & target rankings (`paired_corr=1.0, delta=0`) -> `achieved_mean_delta_auroc == 0.0`, `NI power == 1.0`.
4. Constant additive shift (`target_shift_delta=+0.75, delta=0`) -> `delta_AUROC == 0`, `marginal_fpr_breach_power > 0.90`.
5. Exact null `FPR == budget_B (0.05)` under oracle `Phi^{-1}(0.95)` threshold -> rejection rate `<= 0.085` (within MC sampling band around `alpha = 0.05`).
6. Score compression (`score_compression_ratio=0.75`) without mean shift (`target_shift_delta=0`) -> `Var(s1) < 0.70 * Var(s0)` while preserving `delta_AUROC ≈ 0`.
7. Strong ranking deterioration (`delta=-0.12`) with strong positive shift (`+0.85`) -> `marginal_fpr_breach_power > 0.90`, yet `NI power < 0.05` and **`joint_h1_power < 0.05`**.
