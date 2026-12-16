# Scientific Claims Audit, Independent Arithmetic Verification, Reviewer Simulation, and Publication Readiness Ledger

**Date**: 2026-12-16  
**Primary Study Scope (Immutable & Preserved)**: `Qwen/Qwen2.5-7B-Instruct` (`a09a35458c702b33eeacc393d103063234e8bc28`) on residual `TriviaQA` (`n=829` entity clusters, `N=1,000` paired test items, `6,664` completed inference slots, `PROTOCOL.md v0.3.1`, source commit `8bc398efa`).

---

## 1. Comprehensive Scientific Claims & Statistical Guardrails Ledger

| Claim ID / Topic | Supporting Artifact & Keypath | Exact Effect Size & Uncertainty | Statistical Status | Required Assumptions | Explicit Limitations & Claim Boundary |
|---|---|---|---|---|---|
| **C3: Incremental contextual AUROC exclusion (`H0: D >= +0.025`)** | `artifacts/eval_test_last_token.json` (`cluster_representative_eval.h1_and_recall_decline.incremental_context_auroc_over_static_s0`) | `D = AUROC(s1,y1) - AUROC(s0,y1) = 0.8142 - 0.8224 = -0.0082`, 95% CI `[-0.0191, +0.0023]`, 1-s upper `+0.00058`; `p_raw = 0.00020`, **`Holm p_adj = 0.00060`** | **Supported Confirmatory Result** (Holm-adjusted $\alpha_{\mathrm{FW}} = 0.05$) | Paired cluster bootstrap (`5,000` resamples); primary clusters (`n=829`) are cluster-deduplicated without proven full IID independence | One-sided exclusion rejects incremental gain $\ge +0.025$; **does NOT prove exact equality `D = 0`** or zero contextual representation information; single model/dataset |
| **Secondary TOST Equivalence (`|D| < 0.025`)** | `artifacts/eval_test_last_token.json` (`formal_twosided_equivalence_tost`) | 90% CI `[-0.01725, +0.00058]`, `p_TOST = 0.00180` | **Unadjusted Secondary Equivalence Check** (outside Holm confirmatory family) | Symmetric bootstrap tail quantiles | Not part of the 3-hypothesis Holm family; single model/dataset (`Qwen2.5-7B-Instruct`, `TriviaQA`, `C2` prefixes) |
| **C1: Original Operational Hypothesis (IUT)** | `artifacts/eval_test_last_token.json` (`components.target_fpr_breach_test`) | `AUROC: 0.8053 -> 0.8142` (`+0.0089`, 1-s lo `-0.0147 > -0.05`); `FPR: 3.12% [12/385] -> 1.60% [5/313]`; `p_IUT = 0.99958`, **`Holm p_adj = 0.99958`** | **NOT Rejected** (Prerequisite source validity passed) | Exact binomial sampling among `313` cluster-rep negatives | Non-rejection of FPR breach **is NOT proof of target safety**; recall dropped sharply (`30.86% -> 15.70%`) |
| **C2: Matched-5%-FPR Recall Decline (`< -0.05`)** | `artifacts/eval_test_last_token.json` (`matched_fpr_05_recall_decline`) | `39.64% -> 30.43%`, `-9.21 pp`, 95% CI `[-17.38, +4.03] pp`, 1-s upper `+1.84 pp`; `p_raw = 0.28414`, **`Holm p_adj = 0.56829`** | **NOT Rejected** | Empirical ROC interpolation on paired bootstrap (`5,000` resamples) | Wide uncertainty due to threshold-tail quantization; smaller than `-20.8 pp` noisy pilot estimate |
| **Secondary Fixed-Threshold Recall Collapse** | `artifacts/eval_test_last_token.json` (`secondary_recall_deterioration`) | `30.86% [137/444] -> 15.70% [81/516]`, `-15.16 pp`, 95% CI `[-18.71, -11.73] pp`, 1-s upper `-12.30 pp < -10.0 pp` | **Prespecified Secondary Endpoint** (NOT in Holm confirmatory family) | Fixed frozen source NP threshold $\tau_0 = 0.562711$ | Operational metric tied to $\tau_0$; exact cause is a combination of within-stable suppression and prevalence shift (`444 -> 516`), not isolated causation |
| **Within-Question Sensitivity (`C`, `within_AUROC(d)`)** | `artifacts/eval_test_last_token.json` (`transitions.concordance_and_within_auroc`) | `C = 0.4788` (`[0.3834, 0.5767]`); `within_AUROC(d) = 0.4990` (`[0.3907, 0.6046]`); `Pr(d>0\|G01)=0.533`, `Pr(d<0\|G10)=0.424` | **Descriptive / Secondary** | `n=138` discordant clusters (`105 G01`, `33 G10`) | **Shows no statistically detectable separation beyond chance (95% CI spans `0.50`) — NOT proof of exact equivalence to chance**; wide intervals due to `33 G10` |
| **Entropy vs. Probe Within-Question Difference** | `artifacts/eval_test_last_token.json` & `test_baselines_and_sensitivity.json` | `entropy within_AUROC = 0.5962` (`C = 0.5900`) vs probe `0.4990`; paired diff `+0.0973 [-0.0539, +0.2506]`; `cal`-fitted conditional (`N=1,000`) `d_ent: +0.01882 [+0.00790, +0.03013]` vs `d: -0.00020 [-0.00048, +0.00007]` | **Exploratory / Secondary Comparison** | `C0` & `C2` original prompts (`N=1,000` for conditional logit fit on `calibration`) | **Paired within-question diff CI crosses zero -> DO NOT claim entropy superiority**; conditional advantage vanishes under `C0_ctrl/C2_ctrl` (`0.5962 -> 0.4606`) where refusals lower initial entropy |
| **Representation Geometry & Variance Contraction** | `artifacts/eval_test_last_token.json` (`projection`) & `test_baselines_and_sensitivity.json` | `w^T(z1-z0)` identity `<=1.42e-15`; `cos(w, mean_dz)=-0.0120`; common shift `-0.0156`; `Var(s)` `-35.3%` (`0.2976 -> 0.1925`, `n=829` SD ratio `0.803`); `Cov(s0,d)=-0.0735` | **Descriptive Geometric Correlate** | Linear representation decomposition along frozen `L26` hyperplane | **Not an identified causal neural circuit or causal mechanism**; describes score movement geometry along $w$ |
| **Independent Target Recalibration** | `artifacts/eval_test_last_token.json` (`recovery.cluster_representative_primary`) | `cal C2 n0=212 -> tau1=0.3358 (rank 207, tail 0.0436)`; test `Recall 15.70% -> 34.69%` (`+18.99 pp [15.61, 22.42]`); empirical test `FPR = 18/313 = 5.75%` (Clopper–Pearson 95% CI **`[3.44%, 8.94%]`**) | **Secondary Operational Policy Analysis** | Exchangeability of `212` `cal C2` negative clusters; feasibility requires eligible `y1=0` `n0 >= 59` | Finite-sample NP validity holds under exchangeability, yet **does NOT prove empirical target FPR control strictly below 5%** (`5.75%` point estimate); fixed scorer AUROC unchanged |
| **Sensitivities (`L23`, pooling, `DiffInMeans`, `instr_ctrl`, grading)** | `artifacts/test_baselines_and_sensitivity.json` & `eval_test_instr_ctrl...json` | `L23` `D=-0.0049`; `mean_pool` `C2` `0.5011`; `DiffInMeans` `D=-0.0120`; `C2_ctrl` `CR_829` refusals `+5.07 pp`; strict/lenient/Cat-E preserve trends | **Exploratory / Robustness Sensitivity Checks** | Same question cluster structure | **Not independently confirmed hypotheses**; `C2_ctrl` increases refusals unexpectedly (`+5.07 pp`) |

---

## 2. Independent Arithmetic Reconstruction (`n=829` Primary & `N=1,000` Sensitivity)

Reconstructed bit-for-bit directly from retained `per_item` vectors in [eval_test_last_token.json](artifacts/eval_test_last_token.json) (`threshold = 0.5627109412135454`) and graded JSONLs:

### 2.1 Confusion Matrices & Transition Flag Flow (`L26`)
- **`cluster_representative` (`n=829`)**:
  - `C0`: $\mathrm{TP}=137$, $\mathrm{FP}=12$, $\mathrm{TN}=373$, $\mathrm{FN}=307$ $\implies \mathrm{FPR}_0 = 12/385 = 3.1169\%$, $\mathrm{Recall}_0 = 137/444 = 30.8559\%$.
  - `C2`: $\mathrm{TP}=81$, $\mathrm{FP}=5$, $\mathrm{TN}=308$, $\mathrm{FN}=435$ $\implies \mathrm{FPR}_1 = 5/313 = 1.5974\%$, $\mathrm{Recall}_1 = 81/516 = 15.6977\%$.
  - Group-by-group flag transitions (`a0 -> a1`):
    - **`G00` ($0\to 0$, `n=280`)**: `6 -> 3` (`3` stayed flagged `1->1`, `0` newly flagged `0->1`, `3` dropped `1->0`, `274` stayed unflagged `0->0`).
    - **`G01` (newly introduced errors, `0->1`, `n=105`)**: **`6/105` already flagged in `C0`**, **`0/105` newly flagged (`0->1`) in `C2`**, `3/105` dropped (`1->0`), leaving **`3/105` (`2.86%`) total newly introduced errors detected in `C2`** (all retained from `C0`). *Zero newly flagged errors $\ne$ zero detected errors.*
    - **`G10` (recovered correctness, `1->0`, `n=33`)**: `3/33` flagged in `C0`, **`2/33` (`6.06%`) remained unnecessarily flagged in `C2`** (`2` stayed `1->1`, `0` gained, `1` dropped, `30` unflagged).
    - **`G11` (stable errors, `1->1`, `n=411`)**: `134 -> 78` (**`74` retained `1->1`**, **`60` lost `1->0`**, **`4` newly gained `0->1`**, `273` unflagged). Check sums: negatives $G_{00}+G_{10}$ `C2` flags = $3+2=5$ (`FP`); positives $G_{01}+G_{11}$ `C2` flags = $3+78=81$ (`TP`). Exact match!
- **`all_items` (`N=1,000`)**:
  - `C0`: $\mathrm{TP}=149$, $\mathrm{FP}=15$, $\mathrm{TN}=478$, $\mathrm{FN}=358$ ($\mathrm{FPR}_0 = 3.0426\%$, $\mathrm{Recall}_0 = 29.3886\%$).
  - `C2`: $\mathrm{TP}=91$, $\mathrm{FP}=5$, $\mathrm{TN}=402$, $\mathrm{FN}=502$ ($\mathrm{FPR}_1 = 1.2285\%$, $\mathrm{Recall}_1 = 15.3457\%$).
  - `G00` (`n=369`): `6 -> 3`; `G01` (`n=124`): `9` in `C0`, `0` newly flagged `0->1`, `3` dropped, **`6/124` detected in `C2`**; `G10` (`n=38`): `3 -> 2`; `G11` (`n=469`): `146 -> 85` (`81` retained, `65` lost, `4` gained).

### 2.2 Exact Four-Term Recall & FPR Accounting (`n=829`, `abs_err = 0.0`)
- **`Delta Recall = -0.151582` (`0.308559 -> 0.156977`)**:
  - Target-weight formula ($w_1 = 411/516 = 0.796512$, $w_0 = 411/444 = 0.925676$):
    1. Within-stable (`G11`): $w_1(q_{11,1}-q_{11,0}) = \mathbf{-0.108527}$ (**`-10.85 pp` = `71.6%` of decline**).
    2. Stable weight shift: $(w_1 - w_0)q_{11,0} = \mathbf{-0.042112}$ (**`-4.21 pp` = `27.8%` of decline**).
    3. Entering `G01`: $+3/516 = \mathbf{+0.005814}$ (`+0.58 pp`).
    4. Leaving `G10`: $-3/444 = \mathbf{-0.006757}$ (`-0.68 pp`).
  - Alternative source-weight formula ($w_0$ on within-stable, $q_{11,1}$ on weight shift):
    1. Within-stable: $w_0(q_{11,1}-q_{11,0}) = \mathbf{-0.126126}$ (`83.2%`).
    2. Weight shift: $(w_1 - w_0)q_{11,1} = \mathbf{-0.024513}$ (`16.2%`).
  - **Key audit insight**: Within-stable `G11` flag loss alone (`60` lost vs `4` gained, $\Delta q_{11} = -13.63\,\text{pp}$) does **not** account for the complete `-15.16 pp` recall collapse—positive denominator expansion (`444 -> 516`) contributes `-4.21 pp` (`27.8%`) or `-2.45 pp` (`16.2%`).
- **`Delta FPR = -0.015194` (`0.031169 -> 0.015974`)**:
  - Within-stable (`G00`): `-0.009585` (`-0.007792` alt); weight shift: `+0.003585` (`+0.001792` alt); entering (`G10`): `+0.006390`; leaving (`G01`): `-0.015584`.

### 2.3 Target Recalibration Clopper–Pearson & Supervision-Cost Clarification
- Held-out recalibrated `C2` test (`n=829`): `18/313 = 0.057508` (`5.75%`); exact two-sided Clopper–Pearson 95% binomial CI = **`[3.4435%, 8.9367%]`** (`[3.44%, 8.94%]`). Finite-sample NP validity ($n_0=212 \implies$ `P(pop FPR > 0.05) <= 0.05` under exchangeability) must not be conflated with proven held-out empirical control (`5.75%` point estimate).
- Supervision-cost feasibility: Order-statistic NP calibration requires **eligible correct-answer (`y1=0`) negatives $n_0 \ge 59$** at $B=\delta=0.05$, NOT raw total sampled questions (`N_cal`). At `N_cal=100`, mean `n0 = 43.7 < 59` so refusal is `100%`; at `150`, mean `n0 = 64.3` yields `14%` refusal; `200` yields `mean n0 = 87.0` and `0%` refusal; `450` yields `mean n0 = 195.3` and `31.1%` mean recall.

### 2.4 Instruction-Control Numerator Reconciliation (`CR_829` vs `ALL_1000`)
- **`CR_829` (`n=829` cluster representatives)**:
  - `orig C0`: `A=385, B=438, C=1 (0.12%), D=3, E=2`; `truncated=4/829 (0.48%)`; `mean_ent=1.3268`.
  - `ctrl C0_ctrl`: `A=392, B=420, C=11 (1.33%)` (**`+10/829 = +1.21 pp`**), `D=2, E=4`; `truncated=91/829 (10.98%)`; `mean_ent=1.2171`.
  - `orig C2`: `A=313, B=335, C=146 (17.61%), D=30, E=5`; `truncated=143/829 (17.25%)`; `mean_ent=1.1906`.
  - `ctrl C2_ctrl`: `A=294, B=316, C=188 (22.68%)` (**`+42/829 = +5.07 pp`**, interaction `+32/829 = +3.86 pp`), `D=23, E=8`; `truncated=348/829 (41.98%)`; `mean_ent=0.8663`.
- **`ALL_1000` (`N=1,000` paired items)**:
  - `orig C0`: `C=1/1,000 (0.10%)`, `truncated=4/1,000 (0.40%)` -> `ctrl C0_ctrl`: `C=12/1,000 (1.20%)`, `truncated=97/1,000 (9.70%)`.
  - `orig C2`: `C=167/1,000 (16.70%)`, `truncated=157/1,000 (15.70%)` -> `ctrl C2_ctrl`: `C=215/1,000 (21.50%)`, `truncated=388/1,000 (38.80%)`.

---

## 3. Independent Skeptical ACL Reviewer Audit (§13)

| Critique Axis | Skeptical Reviewer Objection | Resolution Status from Existing Evidence | What Still Requires New Evidence |
|---|---|---|---|
| **Novelty vs. Prior Work** | Does Shire et al. (`2611.19216`), Paganelli et al. (`cross-lingual`), or Moreno-Cencerrado (`2509.10625`) already show global AUROC holds while thresholds fail? | **Resolved via differentiation**: Prior work did not jointly isolate (a) fresh target answers vs same-target frozen-$s_0$ baseline (`C3`), (b) within-question transition insensitivity + static inheritance in $d=s_1-s_0$, and (c) variance-contraction recall halving *with decreasing FPR* (`C1` not rejected). | Explicit framing as evaluation methodology & empirical mechanism (addressed in revised `main.tex`). |
| **Single Model / Single Dataset** | Could this reflect a quirk of Qwen2.5-7B-Instruct (NF4) or TriviaQA prefixes? | Partially scoped cleanly in Limitations (`Class A` contribution). **Cannot be fully resolved from Qwen+TriviaQA alone.** | **Priority external replication**: independent model family (`mistralai/Mistral-7B-Instruct-v0.3`) on aligned protocol. |
| **External Validity / Shift Design** | Unrelated 1,024-token `WikiText` prefixes (`C2`) conflate length, prefix position, and irrelevant text. | Partially tested via `L23`, pooling controls, and `C0_ctrl/C2_ctrl`; `C2` clearly breaks fixed thresholds cleanly. | Topical `C3` / suffix `C4` controls (deprioritized behind cross-model replication). |
| **Statistical Inference & Clustering** | Residual TriviaQA topic dependence beyond `829` entity clusters; non-rejection vs equality (`D=0`, `AUROC(d)=0.5`). | **Resolved in revision**: Non-IID caveat explicit, `N=1,000` cluster-block sensitivity co-reported, TOST demoted to unadjusted secondary check, near-chance CI framed non-equivalently. | Larger discordant counts ($G_{10}$) require higher $n$ across additional datasets/models for tight CIs around `within_AUROC`. |
| **Grading & Adjudication** | Automated alias matcher + AI-conducted `150`-item stratified blind pipeline audit (`0/50` FP, `1/25` plural FN `qw_4661`). | **Resolved via transparency & sensitivity**: Strict EM, lenient, and `Cat-E=0/1` preserve every headline finding; AI-only vs pending human adjudication disclosed cleanly. | Multi-annotator independent human validation for non-factual / open-ended domains. |
| **Prompt Dependence & Static Fair Comparison** | `C2_ctrl` failed to suppress refusals (+5.07 pp); static $s_0$ is a prompt baseline, not oracle difficulty. | **Resolved**: Reported honestly as negative causal-isolation result and defined $s_0$ explicitly as unaugmented prompt predictor, not intrinsic difficulty. | Prompt-robustness studies across diverse instruction families or RAG QA. |

---

## 4. ACL 2027 / January 4, 2027 ARR Policy & Disclosure Checklist (§12, §14)

- **Verified Dates (ARR January 2027 Cycle $\to$ ACL 2027 Kyoto)**:
  - Paper submission deadline: **January 4, 2027** (23:59 AoE).
  - Qualified Service Contributor registration deadline: **January 6, 2027** (48h post-submission under ACL Sustainable Reviewing Policy to avoid desk/capacity cap risk).
  - Author response: **February 14–18, 2027**; Meta-reviews released: **March 9, 2027**; ACL 2027 commitment: **March 15, 2027**; Conference: **August 17–22, 2027**.
- **Formatting & Submission Limits**: Official `\documentclass[11pt]{article}` + `\usepackage[review]{acl}`, two-column layout, **$\le 8$ pages** main body (long paper) + mandatory uncounted **Limitations** section + optional **Ethics Statement** + unlimited **References** + **Appendices** + Responsible NLP Checklist. Strict anonymity & single-submission exclusivity rules apply.
- **Generative AI Assistance Record (Question E1)**:
  - **Role of AI assistant**: Research framing and literature synthesis, experimental methodology refinement, pipeline coding (`Python`), Kaggle kernel staging/packaging scripts, statistical/bootstrap & paired DeLong analyses, AI-conducted blinded grading audits, figure plotting, and LaTeX formatting and drafting/revision of prose.
  - **Human Researcher Accountability**: AI cannot be listed as co-author; human author must manually audit the compiled PDF, statistical claims, raw generations/grading samples, bibliography entries, Responsible NLP Checklist, and submit only after personal verification.

---

## 5. Independent `Mistral-7B-Instruct-v0.3` Cross-Model Replication & Manuscript Upgrade Audit

**Replication Scope (`experiments/context_transfer_mistral/`)**: `mistralai/Mistral-7B-Instruct-v0.3` (`c170c708c41dac9275d15a8fff4eca08d52bab71`, Apache-2.0, NF4 `float16` compute / `bfloat16` norms verified pre-test on T4 `cos >= 0.9997`), shared `TriviaQA` splits (`n=829` cluster representatives, `N=1,000` pairs), tokenizer-matched contiguous `WikiText` prefixes (`[973, 1,075]` tokens), independent `L19, C=1e-4` dev selection (`dev AUROC = 0.8427`), **`4,296/4,296`** unique executed slots (`64` BF16 smoke incl. `4` resumption + `32` FP16 smoke comparison + `1,000` source + `1,200` cal + `2,000` test = `+32` vs `4,264` planned; `11.05h` Kaggle quota unspent, `0` failures). Combined Qwen + Mistral executed slots: **`10,960`**. Qwen primary confirmatory decisions above remain **immutable**. Note: `scripts/verify.py --no-activations` verified `92/92` historical claim-table entries and `25/25` frozen-score recomputations, with historical cached-activation Tier 3 skipped (`SKIPPED`).

### 5.1 Replication Claim Ledger (`n=829` Primary Estimand; Mistral Protocol Locks `C3_rep` Alone as Confirmatory)

| Claim ID / Topic | Supporting Artifact | Effect Size & Uncertainty | Statistical Status | Claim Boundary & Interpretation |
|---|---|---|---|---|
| **`C3_rep`: Incremental contextual AUROC (`H0: D >= +0.025`)** | [eval_test_last_token.json](../context_transfer_mistral/artifacts/eval_test_last_token.json) & [FINAL_MISTRAL_REPORT.md](../context_transfer_mistral/FINAL_MISTRAL_REPORT.md) | `D = 0.7517 - 0.7652 = -0.0136` (`95% CI [-0.0322, +0.0049]`, 1-s upper `+0.00191`); **`p = 0.00020`** (`parity Holm p_adj = 0.00060`; `D_Mistral - D_Qwen = -0.0053 [-0.0277, +0.0168]`) | **CONFIRMED** across both models (`L29` `D=-0.0049, p=0.00060`; `ALL_1000` `p=0.00020`) | Only pre-registered Mistral confirmatory endpoint ($\alpha=0.05$). Excludes `>= +0.025`; **NOT equality `D = 0` or TOST** (`p_TOST = 0.1218` non-significant) |
| **`C1` Operating Hypothesis (Secondary FPR Breach Diagnostic)** | [eval_test_last_token.json](../context_transfer_mistral/artifacts/eval_test_last_token.json) & [fp_breach_sensitivity.json](../context_transfer_mistral/artifacts/test/fp_breach_sensitivity.json) | `AUROC: 0.7416 -> 0.7517`; `FPR: 2.89% [15/519] -> 7.29% [32/439]`; IUT max `p = 0.022761857` (components `0.00860, 0.00040, 0.02276`), parity Holm `p_adj = 0.045523714` | **Prespecified Secondary Finding** (NOT confirmatory under Mistral protocol; **`ALL_1000`: `35/552 = 6.34%`, `p = 0.09218`** non-significant) | **Single-item fragile**: flipping `1` FP to error (`31/438`) shifts `p=0.03472`, parity `p_adj=0.06945` (`>0.05`); flipping `2` (`30/437`) pushes raw `p=0.05166 > 0.05` |
| **`C2`: Matched-5%-FPR Recall Decline (`< -0.05`)** | [eval_test_last_token.json](../context_transfer_mistral/artifacts/eval_test_last_token.json) | `25.16% -> 26.41%` (`+1.25 pp`), `p_raw = 0.9322` | **Prespecified Secondary (Not Rejected)** | Ranking at matched 5% FPR barely shifts despite threshold elevation |
| **Positive Projection Shift vs. Contraction** | [FINAL_MISTRAL_REPORT.md](../context_transfer_mistral/FINAL_MISTRAL_REPORT.md) | `cos(E[dz], w) = +0.1238`, `||E[dz]|| = 34.92`, common shift `+0.3941` (`84.8%` of `SD(d)=0.3340`); `var_ratio = 0.971` | **Descriptive Geometric Diagnostic** | Geometric correlate of opposite threshold shift vs Qwen (`cos=-0.0120`, `var_ratio=0.647`); **not an identified causal neural circuit** |
| **Transition Sensitivity & Entropy (`G01=110, G10=30`)** | [tables.md](../context_transfer_mistral/reports/tables.md) | `Pr(d>0\|G01)=0.8909`, `Pr(d<0\|G10)=0.1000`, `C = 0.4955 [0.4387, 0.5620]`, `AUROC(d) = 0.5803 [0.4699, 0.6882]` (`d_resid=0.5942`, `-s0=0.4358`); `entropy = 0.5279` (`d_ent - d = -0.0524 [-0.2280, +0.1252]`) | **Descriptive / Secondary** | Refutes universal first-token entropy advantage (`CI` spans zero); `+0.3941` shift raises both `G01` and `G10` flags |
| **Target `C2` NP Recalibration** | [tables.md](../context_transfer_mistral/reports/tables.md) | `cal C2 n0=285 -> tau1=1.0863`; `test CR_829 FPR = 20/439 = 4.56%` (exact Clopper–Pearson **`[2.80%, 6.95%]`**), `Recall = 24.87% (97/390)`, `Prec = 82.91%` | **Secondary Operational Policy Analysis** | Restores empirical FPR `< 5%` across opposite upward drift; depends on `n0 >= 59` negatives |

### 5.2 Mistral Confusion, Accounting, & Fragility Verification (`CR_829`, `20/20` Checks Pass)

- Verified bit-for-bit in [arithmetic_verification.json](../context_transfer_mistral/reports/arithmetic_verification.json) (`abs_err <= 6.94e-18` on `CR_829` and `<= 2.78e-17` on `ALL_1000`):
  - `C0`: $\mathrm{TP}=47, \mathrm{FP}=15, \mathrm{TN}=504, \mathrm{FN}=263$ ($\mathrm{FPR}_0 = 15/519 = 2.8902\%$, $\mathrm{Recall}_0 = 47/310 = 15.1613\%$).
  - `C2`: $\mathrm{TP}=133, \mathrm{FP}=32, \mathrm{TN}=407, \mathrm{FN}=257$ ($\mathrm{FPR}_1 = 32/439 = 7.2893\%$, $\mathrm{Recall}_1 = 133/390 = 34.1026\%$).
  - Transitions (`r0 -> r1`, crossings `0->1 / 1->0`): `G00=409` (`7 -> 27`, `+20 / -0`), `G01=110` (`8 -> 33`, `+25 / -0`), `G10=30` (`1 -> 5`, `+4 / -0`), `G11=280` (`46 -> 100`, `+59 / -5`). Check sums: Negatives $27+5=32$ (`FP`), Positives $33+100=133$ (`TP`). Exact match.
  - Four-term `Delta FPR = +0.043991`: within-stable `G00 = +0.045558` (`103.6%` of breach), weight shift `+0.002495`, entering `G10 = +0.011390`, leaving `G01 = -0.015453` (`abs_err = 6.94e-18`).
  - Four-term `Delta Recall = +0.189413`: within-stable `G11 = +0.138462`, weight shift `-0.030428`, entering `G01 = +0.084615`, leaving `G10 = -0.003226` (`abs_err = 0.0`).
- Blinded operational human adjudication package generated (`120` shuffled items covering all `35` `C2` FPs + `35` flagged `CR_829` `C2` TPs + near-threshold & `C0` controls; strict score/threshold blinding enforced by automated tests). See [fp_breach_sensitivity.json](../context_transfer_mistral/artifacts/test/fp_breach_sensitivity.json).

- [paper/main.tex](paper/main.tex) compiled cleanly with `tectonic 0.17.0` + `acl.sty` + `acl_natbib.bst` (`main.pdf`, **`11` pages total**, **`0` Overfull hboxes**, **`0` undefined refs/citations**; `Section 7 Conclusion` terminates on **Page 8 Col 1**, strictly within the **8-page main-body limit**, with `Limitations`, `Ethics Statement` on Page 8, `AI Assistance Disclosure` and `References` on Pages 8–9, and `Appendices A–C` cleanly balanced across Pages 9–11).
- Post-review upgrades executed strictly from cached representations (`0` new GPU slots; [../context_transfer_mistral/reports/posthoc_sensitivity_analyses.json](../context_transfer_mistral/reports/posthoc_sensitivity_analyses.json) and [../context_transfer_mistral/reports/paired_delong_crosscheck.json](../context_transfer_mistral/reports/paired_delong_crosscheck.json)):
  - **Qwen Entropy Reconciliation & Paired DeLong Cross-Check (`CR_829`)**: Reconciled Qwen frozen entropy target AUROC in `Table 1` to the artifact value `0.8056` (`0.8001 / 0.7770`, `D=-0.0286 [-0.0557, -0.0006]`), and added analytical paired DeLong (1988) cross-checks confirming `C3` free of Monte Carlo resolution floors (`Qwen L26`: $\mathrm{SE}=0.0053$, CI `[-0.0187, +0.0022]`, 1-s upper `+0.00054`, $p_{\mathrm{DeLong}}=2.27\times 10^{-10}$; `Mistral L19`: $\mathrm{SE}=0.0095$, CI `[-0.0322, +0.0051]`, 1-s upper `+0.00212`, $p_{\mathrm{DeLong}}=2.61\times 10^{-5}$).
  - **Margin sensitivity (`CR_829`)**: `C3` excludes down to `+0.010` (`p=0.00080` Qwen `L26`, `p=0.00600` Mistral `L19` bootstrap; DeLong $3.13\times 10^{-4}$ / $6.72\times 10^{-3}$) and `+0.005` (`p=0.00680`, `0.02440` bootstrap; DeLong $6.53\times 10^{-3}$ / $0.0258$).
  - **Non-truncated subset sensitivity (`neither_truncated`, selection caveat disclosed)**: Qwen `n=682 D=-0.0097 [-0.0203, +0.0005]` (`p_boot=0.00020`, $p_{\mathrm{DL}}=1.14\times 10^{-11}$); Mistral `n=490 D=-0.0417 [-0.0670, -0.0173]` (`p_boot=0.00020`, $p_{\mathrm{DL}}=9.62\times 10^{-8}$, `ALL n=616 D=-0.0404`).
  - **Exploratory target-trained `C2` probe (`calibration C2 N=600` 5-fold GroupKFold $\to$ `CR_829`)**: Exploratory refits show no clear evidence of improved global AUROC over frozen $s_0$ (`Qwen L26 C=0.001`: `AUROC=0.8225`, `D_tgt=+0.0001 [-0.0219, +0.0221]`, $p_{\mathrm{DL}}=0.0128$, `R@5%=0.3779`, `within_z=0.6381`; `Mistral L19 C=0.001`: `AUROC=0.7436`, `D_tgt=-0.0216 [-0.0481, +0.0044]`, $p_{\mathrm{DL}}=2.23\times 10^{-4}$; `CV-best L29`: `0.7517, D=-0.0136`), with $N=600$ adaptation sample size noted cleanly.
- Visually verified rendered PDF pages alongside upgraded 3-panel `fig_cm1`, 5-predictor 95% CI `fig_cm2`, `Table 1`, `Table 2`, and consolidated Appendix `Table 3` / `Table 4`. Note: prior `150`-item stratified audits (`Qwen` & `Mistral`) were AI-conducted blinded pipeline audits, whereas independent human adjudication (`120`-item sheet) remains pending researcher assignment. Stop gate met (no further datasets/models/controls initiated).
