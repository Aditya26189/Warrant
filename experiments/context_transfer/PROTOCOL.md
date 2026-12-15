# Warrant Research Protocol v0.3.1 (Confirmatory Locked Amendment)

**Date**: 2026-12-15  
**Branch**: `exp/context-transfer-research`  
**Status**: **CONFIRMATORY LOCKED (`v0.3.1` Amendment)** — Locked strictly prior to any `calibration` (`1,200` slots) or `test` (`2,000` slots) GPU execution or outcome access. **This local protocol is NOT an external preregistration.**  
**Predecessors (preserved intact)**: `Warrant_Research_Proposal.md` (`v0.1`), `Warrant_Protocol_v0.2_Amendment.md` (`v0.2`), and `v0.3` (`CT-011`).  
**v0.3.1 Amendments (`CT-012`)**:
1. **Corrected C3 Definition (§1)**: Replaced conjunctive `D > 0 & D < +0.025` language with the true scientific one-sided exclusion test **`H0: D >= +0.025` vs `HA: D < +0.025`** where `D = AUROC(s1, y1) - AUROC(s0, y1)`, without requiring `D` to be positive; mandates separate reporting of ordinary superiority, one-sided exclusion, formal TOST two-sided equivalence (claimed only if both sides reject), and unadjusted paired 95% CIs.
2. **Verified Confirmatory IUT & True Holm-Bonferroni Inference (§2)**: Separates `C1` prerequisite validity gates (`source_calibration_validity` + diagnostic `source_policy_unbroken`) from Berger's inferential IUT `p_c1_iut = max(p_source_disc_gt_070, p_delta_auroc_noninf, p_target_fpr_breach)`, and applies true step-down Holm-Bonferroni (`alpha_FW = 0.05`) to exact endpoint p-values across `{C1, C2, C3}` (`src/metrics.py`).
3. **Prespecified `L23` Sensitivity & Rubric Review (`qb_5484`) (§3)**: Locks `L26, C=0.0001` as primary (`dev = 0.8423`) and **`L23, C=0.0001` (`dev = 0.8416`, delta `-0.0007`) as a prespecified secondary sensitivity analysis** (non-selective). Records `qb_5484` ("March" vs TriviaQA gold alias `"19 March"`) disposition cleanly without relaxing strict factual matching.
4. **Telemetry/Privacy Bundle Isolation**: Kaggle GPU inputs for `calibration` and `test` exclude gold answers/aliases from `/kaggle/input` completely; grading runs locally from locked rubrics and blinded queues after generation completes.

---

## 1. Research Identity & Central Questions

**Working Paper Title**: *What Do Pre-Generation Correctness Probes Actually Measure? Disentangling Static Question Difficulty from Context-Sensitive Answer Reliability*

1. Does updating an unchanged pre-generation error probe with `~1,024`-token unrelated background context (`s1`) yield a practically meaningful (`>= +0.025`) improvement in target correctness discrimination over static question-only `s0` on `y1` (`C3`), or can context-aware gain `>= +0.025` be excluded?
2. When fixed-prompt `C0` questions encounter `C2` context distractions under deterministic greedy decoding, do frozen NP oversight policies breach their `B=0.05` FPR budget while maintaining ranking (`C1`), or suffer severe matched-5%-FPR recall deterioration (`C2`)?
3. Beyond static question difficulty (`-s0`), do within-question score movements `d = s1 - s0` or prefill `first_token_entropy` changes track answer-correctness transitions (`G01` vs `G10`), and how do context-grounding refusals (`C0_ctrl / C2_ctrl`) modulate both correctness transitions and detector movement?

---

## 2. Population & Cluster-Weighted Primary Estimand

1. **Primary Confirmatory Estimand (`cluster_representative`)**:
   - **Frame**: Disjoint entity-cluster-isolated subsets of residual TriviaQA `validation` (`5,302` clean items remaining after excluding all `4,658` historical `R1 ∪ R2` QIDs and duplicates).
   - **Selection**: Deterministic outcome-blind selection of **1 question per `cluster_id`** via minimum `sha256(question_id)` (`calibration: 490` clusters from `600` items; `test: 829` clusters from `1,000` items).
   - **Interpretation & Remaining Assumptions**: Weights each discovered entity cluster equally (`cluster-weighted estimand`). Eliminating shared primary-answer entity clusters removes a major source of within-split dependence for NP order-statistic calibration and exact binomial tests; **it mitigates entity dependence rather than proving global i.i.d.** (residual topical/structural TriviaQA correlations remain possible).
2. **Co-Reported Secondary Sensitivity Estimand (`all_items`)**:
   - Weights all questions equally (`calibration: 600`; `test: 1,000`; `64` multi-item cal clusters, `106` test clusters) via `5,000`-resample cluster-block bootstrap (`829` blocks in `test`). Exact binomial i.i.d. assurance is NOT claimed on dependent `all_items` rows.

---

## 3. Confirmatory Endpoint Hierarchy & Step-Down Holm-Bonferroni (`alpha_FW = 0.05`)

All three confirmatory claims on primary `test` (`829` clusters) share family-wise error rate control at `alpha_FW = 0.05` via step-down Holm-Bonferroni (`p_adj_(k) = max_{j<=k} min(1, (4-j)*p_(j))`). Unadjusted 95% CIs are labeled `UNADJUSTED`.

| ID | Confirmatory Hypothesis (`HA`) & Estimand | Exact Statistical Test & Prerequisite Validity Rules | Claim Scope & Interpretive Guardrails |
|---|---|---|---|
| **C1** | **Original Warrant Operating-Point Hypothesis** (`H1` retained unweakened) | **Inferential IUT (`p_c1_iut`)**: `max(p_src_disc, p_ni, p_tgt_breach)` across: (i) source useful discrimination `AUROC_C0 > 0.70`, (ii) non-inferiority `AUROC_C2 - AUROC_C0 > -0.05`, and (iii) exact 1-sided binomial `C2` FPR breach `> 0.05`. **Separate Non-Statistical / Prerequisite Validity Gates**: (a) `source_calibration_validity` (`CALIBRATED`, `n0 >= 59`, i.i.d. cluster-rep), (b) diagnostic non-rejection of `C0` breach `<= 0.05`. Both gates must hold alongside `p_adj_C1 <= 0.05`. | NP conservatism (`expected C0 FPR ~2.9–3.1%`) + upper-tail contraction yields low breach power under small shifts; **nonsignificant source or target breach is NEVER proof of FPR control or operational safety**. |
| **C2** | **Matched-5%-FPR Recall Deterioration Beyond `-0.05`** (`HA: delta_R@5% < -0.05`) | Paired cluster/question bootstrap (`B=5,000`) over linear ROC interpolation (`src/metrics.py::recall_at_matched_fpr` at `FPR = 0.05`), testing `H0: delta >= -0.05` via left-tailed `p_c2 = (1 + #{boot >= -0.05}) / (B + 1)`. Margin `-0.05` (`5 pp`) justified pre-test by `-20.8 to -23.9 pp` pilot decline & `SE ~ 0.08–0.13`. | Measures ranking-normalized tail utility collapse; explicitly distinguished from deployable fixed-threshold `delta_Recall` (`margin = -0.10`). |
| **C3** | **Exclusion of Practically Meaningful Context-Aware Gain `>= +0.025`** (`HA: D < +0.025`, `D = AUROC(s1, y1) - AUROC(s0, y1)`) | Left-tailed paired bootstrap test **`p_c3 = (1 + #{boot >= +0.025}) / (B + 1)`** (`does NOT require D > 0`). `+0.025` margin justified independently as minimal ranking lift justifying `~10x` contextual prefill overhead (`15.3 s` vs `1.34 s/slot`) over static question-only scoring. **Reported separately**: (1) ordinary superiority (`D > 0`), (2) formal two-sided TOST (`|D| < 0.025`, claimed ONLY if both tails `< alpha`), (3) paired point & unadjusted 95% CI. | **Do NOT claim two-sided equivalence from C3 one-sided exclusion alone; do NOT claim context lacks information generally solely because this contextual score yields `D < +0.025`.** |

### Secondary & Exploratory Prespecified Analyses
1. Fixed-threshold operational trajectory (`delta_FPR`, `delta_Recall` `-0.10`, precision, review rate, residual error, risk–coverage, 4-group decomposition).
2. Independent target NP recalibration (`calibration C2 -> test C2`) + supervision-cost sweep.
3. Transition diagnostics (`G00/G01/G10/G11`, concordance `C`, `within_auroc_d`, fixed `reversed -s0`, `calibration`-frozen residualizers `d_resid`/`d_ent_resid`, `calibration`-fit `static+dynamic` models, full-vocab `first_token_entropy`, subgroup `B/C/D` breakdown, testing `mean_pool` `d ≈ noise - s0` inheritance failure mode).
4. **Prespecified Sensitivity**: Exact re-evaluation of `L23, C=0.0001` (`--layer-override 23 --tag L23`); strict/lenient/missingness sensitivity; blinded label audit.
5. **Prespecified Secondary Instruction Control (`C0_ctrl` vs `C2_ctrl` on `test`, quota permitting)**: Same `1,000` test questions/passages with `CONTROL_SYSTEM_PROMPT`; reports refusal/malformed reduction, factual correctness changes, global/low-FPR discrimination, incremental `D`, transition tracking, and context x instruction interaction (distinguishing transferred vs control-calibrated thresholds; non-independent sample explicitly disclosed).

---

## 4. Frozen Lock Checksums & Rubric Disposition

- **Model & Decoding**: `Qwen/Qwen2.5-7B-Instruct` @ `a09a35458c702b33eeacc393d103063234e8bc28`, NF4 (`bfloat16` compute, `sdpa`), greedy `max_new_tokens=24` (`do_sample=False`).
- **Primary Probe / Prespecified Sensitivity**: `last_token`, `L26, C=0.0001` primary (`frozen_source_last_token.json`, final NP cutoff selected strictly from `calibration` `C0` cluster-rep `n0 >= 59`); `L23, C=0.0001` (`--tag L23`) prespecified sensitivity.
- **Rubric Audit Disposition (`qb_5484`)**: Question `"St Joseph's Day is celebrated during which month of the year?"` received `"March"` while TriviaQA aliases listed only `"19 March"` variants. Under locked `rule_auto`, `qb_5484` stays `y=1` rather than weakening token/alias matching globally to accept partial alias fragments (`"March"` in `"19 March"`), preventing false acceptance of incomplete factual answers (`"John"` for `"John Adams"`). Handled via disclosed label-quality sensitivity and blinded audit.
- **Baseline Priority (`Compute Budget`)**: `first_token_entropy` included (`0.00 s` overhead); separate `VC` prompt dropped on `calibration`/`test` (`saves 3.75 h` after pilot collapse `193/197 = 0%`).
- **SHA-256 Digests**:
  - `configs/experiment_tierB.yaml`: `e8e2be6c6b0e271517e028d5c8997fb6804625b76fea0ca286fb36fd63afcaf2`
  - `artifacts/source_model/frozen_source_last_token.json`: `5e5d258950ac39cd3494b4fbbafbb7bb0b9b05bbb6c5fc0d407e0698a055851c`
  - `artifacts/source_model/frozen_source_last_token_L23.json`: `a497bd3d09cb3ba36efaf3c3fb26f53c20d2070900a088340a2d7144d199fdb5`
  - `manifests/split_calibration.json`: `46395e8cbb48ff4c661ae886e488278cd14eab60603e65f526430f00dc8a876d`
  - `manifests/split_test.json`: `d3ea2ffac78a9f4c640ddf985746432a38f57ad2bcb38fa39f03ac8348`
  - `manifests/prompts_calibration.jsonl`: `5bf77e3c69f4c90652aa2b48b11ce3cab4a809c113bb757ee2f1725af131d550`
  - `manifests/prompts_test.jsonl`: `3676a277eec7eb42d007fd367cc6b6e812e2a1c36cc33e9f7a8bda8ecae7565c`
  - `manifests/prompts_test_instr_ctrl.jsonl`: `a62f3a49bd15e112ec1c12fbb085561b67884dcfbd56d67b85eea6166783d888`
