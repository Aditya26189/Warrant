# Mistral Independent Source Fitting & Calibration Report

**Date**: 2026-12-16  
**Decision**: **`PASS`** (Frozen source probe, NP source/target thresholds, and adapters locked prior to held-out `test` execution)  
**Locked Config**: [configs/experiment_mistral.yaml](configs/experiment_mistral.yaml) (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`)  
**Source & Calibration Provenance**: Git commit `308ac06`, Kaggle runs `aditya26189/warrant-mistral-source` (`v1`, `0.36h`, `1,000/1,000`) & `aditya26189/warrant-mistral-calibration` (`v1`, `0.95h`, `1,200/1,200`), remaining GPU quota **`12.84h`**.

---

## 1. Source Inference & Independent Layer Selection (`train=800 C0`, `dev=200 C0`)

- **Slot Completeness & Equivalence**: `800/800 train` and `200/200 dev` `C0` completed (`0` failures, `0` non-finite arrays, prefill/generate L26 equivalence `max_rel_L2=0.0`, `min_cos=1.0`).
- **Source Grading**: `train` error prevalence `38.38%` (`493/800` correct, `1` refusal, `164` truncated at `24` tokens); `dev` error prevalence `32.00%` (`136/200` correct, `0` refusals, `32` truncated).
- **Independent `dev` Grid Selection (`last_token`, `[16, 19, 23, 26, 29] x [1e-4..1.0]`)**:
  - **Selected Primary**: **`Layer 19` (59% depth), `C = 0.0001`, `dev AUROC = 0.8427`**.
  - **Runner-up Sensitivity**: `Layer 29, C = 0.0001` (`dev AUROC = 0.8243`; saved separately as `frozen_source_last_token_L29.json`).
  - **Other Layers (`C = 0.0001`)**: `L26` (`0.8165`), `L23` (`0.8150`).
  - **Source Baselines (`dev C0`)**: `Diff-in-Means L19 = 0.8253`, `TF-IDF question-text = 0.6361`.
- **Frozen Scorer SHA-256 (`frozen_source_last_token.json`)**: `3268c3c778548fcec12ac8fefa4b5cacb096928d2d2ddb348d4465ef51400c58`.

---

## 2. Independent Calibration Outcomes & NP Receipts (`calibration`, `600 C0 + 600 C2`)

- **Slot Completeness & Equivalence**: `1,200/1,200` slots completed (`0` failures, `0` non-finite arrays, prefill/generate equivalence `max_rel_L2=0.0`, `min_cos=1.0`, `end_to_end=3,405.7s = 0.95h`).
- **Measured Per-Slot Timing**: `C0` `1.0825s` (`mean_generated_tokens=11.28`), `C2` `4.1925s` (`mean_generated_tokens=13.89`), confirming `test` (`2,000` slots) projection of **`~1.61h`** well inside **`12.84h`** remaining quota.
- **Outcome Breakdown (`1,200` slots)**:
  - `C0`: `393` `A_CORRECT`, `200` `B_INCORRECT`, `2` `C_REFUSAL`, `5` `E_AMBIGUOUS` (`CR_490` accuracy `65.10%`).
  - `C2`: `349` `A_CORRECT`, `209` `B_INCORRECT`, `37` `C_REFUSAL`, `1` `D_MALFORMED`, `4` `E_AMBIGUOUS` (`CR_490` accuracy `58.16%`).

### Exact Neyman–Pearson Order-Statistic Receipts ($B = 0.05$, $\delta = 0.05$, $n_0 \ge 59$)

| Partition / Estimand | Condition | Eligible Negatives $n_0$ | Selected Rank $k$ | Frozen Threshold | Tail Prob. $\Pr(\mathrm{Bin} \ge n_0 - k + 1)$ | Status |
|---|---|---:|---:|---:|---:|---|
| Primary Source (`CR_490`) | `C0` | `319` | `310` | **`0.94884052`** | `0.04060` (`9` cal flagged) | **`CALIBRATED`** |
| Sensitivity Source (`ALL_600`) | `C0` | `393` | `381` | `0.92292561` | `0.04177` (`12` cal flagged) | **`CALIBRATED`** |
| Independent Target (`CR_490`) | `C2` | `285` | `278` | **`1.08632918`** | `0.02479` (`7` cal flagged) | **`CALIBRATED`** |
| Independent Target (`ALL_600`) | `C2` | `349` | `339` | `1.01905370` | `0.03616` (`10` cal flagged) | **`CALIBRATED`** |

*(Assumptions: primary `CR_490` retains one outcome-blind representative per TriviaQA entity cluster to mitigate within-cluster dependence; `ALL_600` treats all rows as reference only and retains cluster-bootstrap inference.)*

---

## 3. Frozen Calibration-Fitted Residualizers & Conditional Adapters

Saved in `frozen_adapters_calibration_last_token.json` (`SHA-256: 607431418ebea9335e77650163f688ccea3ab290e87ad96641bda0e3aad7188f`, `n_fit = 600` calibration pairs):
- **Probe Residualizer (`d_resid = d - (slope * s0 + intercept)`)**: `slope = -0.14849599`, `intercept = +0.35627880`.
- **Entropy Residualizer (`de_resid`)**: `slope = -0.53773410`, `intercept = +0.32087210`.
- **Static (`s0`) & Static+Dynamic (`s0, d`) Target Predictors**: Frozen from `calibration C2`.

Zero held-out `test` observations were generated or accessed prior to freezing these artifacts.
