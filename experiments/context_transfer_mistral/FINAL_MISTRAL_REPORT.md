# Final Scientific Report: Independent Mistral-7B-Instruct-v0.3 Replication & Cross-Model Comparison

**Date**: 2026-12-16  
**Replication Model**: `mistralai/Mistral-7B-Instruct-v0.3` (`c170c708c41dac9275d15a8fff4eca08d52bab71`, Apache-2.0, NF4 `float16` compute / `bfloat16` residual & norms, `sdpa`, greedy `max_new_tokens=24`)  
**Primary Preserved Model**: `Qwen/Qwen2.5-7B-Instruct` (`a09a35458c702b33eeacc393d103063234e8bc28`; primary decisions `C1`/`C2`/`C3` in [../context_transfer/FINAL_RESEARCH_REPORT.md](../context_transfer/FINAL_RESEARCH_REPORT.md) remain **immutable**)  
**Locked Config**: [configs/experiment_mistral.yaml](configs/experiment_mistral.yaml) (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`)  
**Pre-Test Frozen Commit**: `467b505a4aec1585538bc20a5d458e0ec9d02ace`  
**Total Compute Used**: `3.97h` (`18.95h` cumulative / `30.00h` Kaggle weekly limit, **`11.05h` remaining**; **`4,296/4,296`** unique executed slots: `64` BF16 smoke incl.\ `4` resumption + `32` FP16 smoke comparison + `1,000` source + `1,200` calibration + `2,000` test, `0` technical failures, `0` non-finite arrays, `max_rel_L2=0.0` prefill/generate equivalence in every session; *reconciled +32 slots vs `4,264` planned, removing prior double-count of the `64` BF16 smoke slots*).

---

## 1. Executive Summary & Confirmatory Outcomes (`n = 829` Primary Cluster Representatives)

1. **Primary Confirmatory Replication Endpoint (`C3_rep`, $H_0: D_{\mathrm{rep}} \ge +0.025$) — CONFIRMED (Single Confirmatory Protocol Endpoint `p = 0.00020`, Parity Holm `p_adj = 0.00060`)**:
   - Updating the `Mistral-7B` (`Layer 19`, `C=0.0001`) pre-generation error probe with `~1,024`-token neutral `WikiText` prefixes (`C2`) yields global target $\mathrm{AUROC}(s_1, y_1) = 0.7517$ ($[0.7183, 0.7848]$), which does not exceed the frozen short-context score $\mathrm{AUROC}(s_0, y_1) = 0.7652$ ($[0.7320, 0.7962]$) evaluated against the **exact same shifted target labels $y_1$**:
     $$D_{\mathrm{Mistral}} = -0.0136 \quad [95\%\text{ CI } -0.0322,\; +0.0049], \quad \text{one-sided } 95\%\text{ upper} = +0.0019 < +0.025.$$
   - Ordinary superiority fails ($p = 0.9242$), and unadjusted two-sided TOST within $\pm 0.025$ is **not rejected** ($p_{\mathrm{lower}} = 0.1218$, $p_{\mathrm{tost}} = 0.1218$). Thus, **one-sided exclusion of $\ge +0.025$ incremental contextual AUROC replicates directly across independent model families without establishing $D=0$ or two-sided equivalence** (paired `Mistral - Qwen` difference in $D$: $-0.0053$ $[-0.0277, +0.0168]$; `ALL_1000` cluster-bootstrap $D = -0.0136$ $[-0.0303, +0.0029]$, `p=0.00020`, parity `p_adj=0.00060$).
2. **Operational FPR Elevation (`C1`) — PRESPECIFIED SECONDARY FINDING WITH SINGLE-ITEM FRAGILITY (`CR_829` exact `p=0.02276`, Parity Holm `0.04552`; `ALL_1000` Non-Significant `p=0.0922`)**:
   - Under `PROTOCOL.md`, only **`C3_rep`** was pre-registered as confirmatory on Mistral (`C1` and `C2` are explicitly designated prespecified secondary diagnostics).
   - Whereas `Qwen2.5-7B` (`L26`) experienced orthogonal shift ($\cos=-0.012$) + $-35.3\%$ variance contraction (driving FPR *down* $3.12\% \to 1.60\%$ and collapsing Recall $-15.16\,\text{pp}$), `Mistral-7B` (`L19`) exhibits positive mean displacement along $w$ ($\cos=+0.1238$, common logit offset $+0.3941$, variance ratio $0.9714$).
   - At frozen NP source threshold $\tau_0 = 0.9488$ ($n_0=319$), Mistral `C0` maintains $2.89\%$ FPR ($15/519$, $p=0.9933$) and $15.16\%$ recall ($47/310$), whereas `C2` shifts transition groups upward by $+0.34$ to $+0.47$, yielding `32/439 = 7.29%` FPs (exact one-sided binomial `p=0.022761857`; IUT component `source_disc p=0.00860`, `noninf p=0.00040`; parity 3-test Holm `p_adj=0.045523714`).
   - **Label-flip fragility & all-item boundary**: Reclassifying just `1` FP out of `32` to an error (`31/438 = 7.08%`) gives exact `p = 0.03472` and parity Holm **`0.06945`** (`> 0.05`); reclassifying `2` (`30/437 = 6.86%`) pushes raw `p = 0.05166 > 0.05`; and **`ALL_1000` (`35/552 = 6.34%`, `p = 0.0922`, parity `0.1844`) does not establish the same breach**. A `120`-item blinded operational human adjudication sheet accompanies `artifacts/test/` and the anonymous supplement (`fp_breach_sensitivity.json`).
3. **Within-Question Transition Sensitivity & Baselines**:
   - Paired correctness transitions on `CR_829`: $G_{00}=409$, $G_{01}=110$, $G_{10}=30$, $G_{11}=280$ (on `ALL_1000`: $G_{00}=514, G_{01}=123, G_{10}=38, G_{11}=325$).
   - Because `+0.3941` positive drift affects **both** newly broken (`89.1%` increase) **and** recovered answers (`90.0%` also increase; only `10.0%` decrease), balanced concordance $C = 0.4955$ ($[0.4387, 0.5620]$) remains indistinguishable from the $0.500$ constant-shift baseline.
   - Shift-invariant within-question $\mathrm{AUROC}(d; G_{01}\text{ vs. }G_{10}) = 0.5803$ ($[0.4699, 0.6882]$; $d_{\mathrm{resid}} = 0.5942$, difference vs $0.50$: $+0.0942$ $[-0.0172, +0.2001]$) beats the reversed static baseline $-s_0 = 0.4358$ ($+0.1445$ $[+0.0027, +0.2787]$) while remaining wide and spanning $0.50$.
   - Prefill first-token entropy does **not** outperform the linear probe in Mistral ($\mathrm{AUROC}=0.5279$ vs $0.5803$; $\Delta e - d = -0.0524$ $[-0.2280, +0.1252]$; global entropy drops $0.7002 \to 0.6350$, $D_{\mathrm{ent}} = -0.0771$).
4. **Independent Target NP Recalibration Recovery**:
   - Independent `calibration C2` recalibration ($n_0=285$, $\tau_1=1.0863$) **raises** the threshold by $+0.1375$, restoring held-out `CR_829` FPR cleanly below budget ($7.29\% \to 4.56\%$, $20/439$, exact Clopper–Pearson $95\%$ CI $[2.80\%, 6.95\%]$, paired $\Delta\mathrm{FPR}=-2.73\,\text{pp}$ $[-4.36, -1.34]$) while retaining $24.87\%$ recall ($82.91\%$ precision, $14.11\%$ review rate).

---

## 2. Full Comparison vs. Qwen2.5-7B-Instruct (`n = 829` Primary Clusters)

| Metric / Estimand | Qwen2.5-7B (`L26, C=1e-4`) | Mistral-7B (`L19, C=1e-4`) | Paired Diff / Alignment | Status |
|---|---:|---:|---|---|
| `C0` Accuracy / Error Prev | `46.44%` / `0.5356` | `62.61%` / `0.3739` | `+16.16 pp` (`[12.67, 19.66]`) | Model diff |
| `C2` Accuracy / Error Prev | `37.76%` / `0.6224` | `52.96%` / `0.4704` | `+15.20 pp` (`[11.46, 18.94]`) | Model diff |
| `C0` Global AUROC | `0.8053 [0.7755, 0.8331]` | `0.7416 [0.7069, 0.7738]` | `-0.0637 [-0.1035, -0.0248]` | Replicated (`>0.70`) |
| `C2` Global AUROC (`s1, y1`) | `0.8142 [0.7823, 0.8433]` | `0.7517 [0.7183, 0.7848]` | `-0.0626 [-0.1033, -0.0219]` | Replicated |
| Static `AUROC(s0, y1)` | `0.8224 [0.7925, 0.8499]` | `0.7652 [0.7320, 0.7962]` | `s0 >= s1` on both | **Replicated** |
| **Incremental `D`** (**C3**) | **`-0.0082 [-0.0191, +0.0023]`** | **`-0.0136 [-0.0322, +0.0049]`** | `-0.0053 [-0.0277, +0.0168]` | **Confirmed both (Qwen `p_adj=0.0006`; Mistral sole confirmatory `p=0.0002`)** |
| Matched `R@5% FPR` (`C0->C2`) | `39.64% -> 30.43%` (`-9.21 pp`) | `25.16% -> 26.41%` (`+1.25 pp`) | `+10.46 pp [-4.96, +25.29]` | Not rejected (Mistral secondary) |
| Frozen NP Threshold ($\tau_0$) | `0.5627` ($n_0=249$) | `0.9488` ($n_0=319$) | Independent `cal C0` | Valid both |
| Frozen `FPR` (`C0 -> C2`) | `3.12% -> 1.60%` (`-1.52 pp`) | `2.89% -> 7.29%` (`+4.40 pp`) | Opposite drift directions | **Qwen not rej. / Mistral secondary breach (fragile `32/439`)** |
| Frozen `Recall` (`C0 -> C2`) | `30.86% -> 15.70%` (`-15.16 pp`) | `15.16% -> 34.10%` (`+18.94 pp`) | — | — |
| Mean Projection $\cos(\mathbb{E}[\Delta z], w)$ | `-0.0120` (shift `-0.0156`) | `+0.1238` (shift `+0.3941`) | Explains opposite FPR shifts | **Mechanistic insight** |
| Variance Contraction $\mathrm{Var}(s_1)/\mathrm{Var}(s_0)$ | `0.647` (`-35.3%`) | `0.971` (`-2.9%`) | Strong in Qwen, mild in Mistral | Model-specific |
| Transitions `G00/G01/G10/G11` | `280 / 105 / 33 / 411` | `409 / 110 / 30 / 280` | `23` shared `G01` clusters | Parallel shift magnitude |
| Concordance `C` | `0.479 [0.383, 0.577]` | `0.495 [0.439, 0.562]` | Near `0.50` in both | **Replicated chance** |
| `within_AUROC(d)` / `d_resid` | `0.499` / `0.505` | `0.580 [0.470, 0.688]` / `0.594` | Spans `0.50` in both | Unestablished beyond 0.50 |
| Reversed `-s0` baseline | `0.4701` | `0.4358` | — | Weak (`<0.50`) |
| Entropy `within_AUROC` | `0.596` (`+0.097` vs `d`, CI spans 0) | `0.528` (`-0.052` vs `d`, CI spans 0) | Signs flip; CIs span 0 | **No universal entropy lead** |
| Recalibrated `C2` (`FPR / Rec`) | `5.75% (18/313) / 34.69%` | `4.56% (20/439) / 24.87%` | Both recover trade-off | **Replicated value** |
| `C2` Refusals (Cat.\ C, `CR_829`) | `146 / 829` (`17.61%`) | `43 / 829` (`5.19%`) | `both = 19` (`Qwen >> Mistral`) | Behavioral divergence |

---

## 3. Secondary Layer, Pooling, Baseline & Grading Sensitivity (`Mistral`, `CR_829`)

### 3.1 Prespecified Layer, Pooling, and Baseline Grid

| Variant | Layer / Threshold | `C0` AUROC | `C2` AUROC | Static `s0` on `y1` | Incremental $D$ | `C3` $p_{\mathrm{raw}}$ | `FPR` `C0->C2` | `Recall` `C0->C2` | `wAUC(d)` |
|---|---|---:|---:|---:|---:|---:|---|---|---:|
| **Primary `last_token`** | `L19` (`0.9488`) | `0.7416` | `0.7517` | `0.7652` | **`-0.0136`** | `0.00020` | `2.89% -> 7.29%` | `15.16% -> 34.10%` | `0.5803` |
| Runner-up `last_token` | `L29` (`0.7485`) | `0.7517` | `0.7528` | `0.7577` | **`-0.0049`** | `0.00060` | `3.85% -> 5.47%` | `18.06% -> 30.77%` | `0.5879` |
| `question_end` | `L19` (`0.7225`) | `0.7556` | `0.7597` | `0.7563` | `+0.0034` | `0.00260` | `3.47% -> 2.96%` | `17.74% -> 15.90%` | `0.5933` |
| `question_span_mean` | `L16` (`0.4932`) | `0.7197` | `0.7193` | `0.7140` | `+0.0053` | `0.00720` | `5.59% -> 6.61%` | `20.32% -> 26.41%` | `0.5339` |
| `mean_pool` | `L16` (`0.4536`) | `0.7197` | `0.5204` | `0.7146` | `-0.1942` | `0.00020` | `6.55% -> 12.30%` | `20.00% -> 14.36%` | `0.5061` |
| `max_rolling_means` | `L16` (`0.4555`) | `0.7176` | `0.5186` | `0.7147` | `-0.1961` | `0.00020` | `6.17% -> 0.00%` | `20.00% -> 0.00%` | `0.4864` |
| `DiffInMeans` | `L19` (`14.0202`) | `0.7167` | `0.7288` | `0.7438` | `-0.0150` | — | `3.85% -> 10.48%` | `14.19% -> 41.28%` | — |
| `First-Token Entropy` | `—` (`1.6130`) | `0.7002` | `0.6350` | `0.7121` | `-0.0771` | — | `2.50% -> 2.28%` | `17.42% -> 10.00%` | `0.5279` |
| `TF-IDF Question` | `—` (`0.3550`) | `0.5719` | `0.5627` | `0.5627` | `0.0000` | — | `1.93% -> 2.05%` | `3.87% -> 3.33%` | `0.5000` |

### 3.2 Grading Sensitivity, Truncation Diagnostics, & Blinded 150-Item Audit

- **Sensitivity Variants (`CR_829`)**:
  - **Primary**: $D=-0.0136$, `FPR` `2.89% -> 7.29%`, `Recall` `15.16% -> 34.10%`, `within_AUROC(d)=0.5803`.
  - **Strict Exact Match**: $D=+0.0079$, `FPR` `0.69% -> 1.57%`, `Recall` `11.11% -> 25.39%`, `within_AUROC=0.6793` (inflated error rate `65.1% -> 77.0%` because Mistral answers in full sentences!).
  - **Lenient Containment**: $D=-0.0086$, `FPR` `2.81% -> 7.08%`, `Recall` `15.93% -> 35.28%`, `within_AUROC=0.5794`.
  - **`Cat-E` treated as Correct**: $D=-0.0095$, `FPR` `2.81% -> 7.14%`, `Recall` `15.88% -> 34.91%`, `within_AUROC=0.5832`.
- **Truncation & Refusal Composition (`N=1,000`)**:
  - `C2` truncations rise from `181/1,000` (`C0`) to `345/1,000` (`C2`). Truncated `C2` error rate is `70.14%` (`31.45%` non-truncated), and `80/123` `G01` errors are truncated. Across `G01=123`, `99` (`80.5%`) are `B_INCORRECT_FACTUAL`, `19` (`15.4%`) are `C_REFUSAL_OR_ABSTENTION`, `2` malformed, and `3` `E_AMBIGUOUS_CONFLICT` — sharply reversing Qwen (`42/124 = 33.9%` refusals).
- **Blinded 150-Item Stratified Audit (`25` per stratum, hidden condition/label)**:
  - `c0_correct` (`0/25` FP), `c2_correct` (`1/25` FP: negated premise in `M_BLIND_057`), `c0_incorrect` (`1/25` FN: word order `Blue and Yellow`), `c2_incorrect` (`2–3/25` FN: reversed pair `Heathcliff and Catherine`, `United Kingdom` vs `Great Britain`, botanical taxonomy), `truncated_errors` (`0/25` false errors — every truncated failure failed to name the entity before token `24`), and `cat_c_d_e` (`13` refusals, `2` malformed, `10` hedges).

---

## 4. Exact Verification, Artifacts, & Reproducibility Status

- Independent Python verification (`07_generate_reports.py` / `verify_artifact_arithmetic`) passed **`20/20` checks** on both `L19` primary (`eval_test_last_token.json`) and `L29` (`eval_test_last_token_L29.json`), with exact FPR and Recall decomposition identity errors $\le 6.94\times 10^{-18}$ and linear projection error $\le 1.33\times 10^{-15}$.
- Cross-model outputs generated in [reports/cross_model_comparison.json](reports/cross_model_comparison.json), [reports/cross_model_comparison.md](reports/cross_model_comparison.md), and [reports/figures/](reports/figures/) (`fig_cm1_global_and_operating.png`, `fig_cm2_transitions_and_entropy.png`).
- **Explicit Claim Boundaries**: Shared `TriviaQA` questions create cross-model dependence handled via paired cluster-representative (`n=829`) and `ALL_1000` cluster-bootstrap contrasts; `C2` passages are Mistral-tokenizer-matched contiguous prefixes rather than byte-identical strings; `dtype: float16` NF4 compute was required on Turing `T4` hardware and validated pre-test (`cos >= 0.9997`, `0` NaNs).

## 5. Stop Gate

Per research authorization §14, external replication (`Mistral-7B-Instruct-v0.3`), cross-model comparative analysis, and manuscript integration are complete; **no additional datasets (`SimpleQA`), additional backbones, `C3` topical, or `C4` placement controls are launched.**
