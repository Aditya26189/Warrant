# Anonymous Scientific Claim Ledger, Operational Fragility Sensitivity, & Limitations

## 1. Cross-Model Claim Status Ledger (`n = 829` Primary Cluster Representatives)

| Model | Claim / Diagnostic | Protocol Status | Effect Size & 95% Interval / Bounds | Raw / Parity `p` | Interpretation Boundary |
|---|---|---|---|---|---|
| **Qwen2.5-7B (`L26`)** | **`C3`**: $H_0: D \ge +0.025$ ($D = \mathrm{AUROC}(s_1,y_1)-\mathrm{AUROC}(s_0,y_1)$) | **Confirmed Confirmatory** (Holm $\alpha_{\mathrm{FW}}=0.05$) | `D = -0.0082 [-0.0191, +0.0023]`, 1-s upper `+0.00058` | `p_raw = 0.00020`, `Holm p_adj = 0.00060` | Rejects meaningful $\ge +0.025$ contextual AUROC improvement over frozen $s_0$; does not establish zero contextual information |
| **Mistral-7B (`L19`)** | **`C3_rep`**: $H_0: D \ge +0.025$ | **Confirmed Sole Confirmatory** ($\alpha=0.05$) | `D = -0.0136 [-0.0322, +0.0049]`, 1-s upper `+0.00191` | **`p = 0.00020`** (`3-test parity Holm 0.00060`) | Replicates one-sided exclusion; unadjusted TOST fails ($p_{\mathrm{lower}}=0.1218$), so two-sided equivalence is **not** established |
| **Qwen2.5-7B (`L26`)** | **`C1`**: Fixed-policy FPR breach (`>5%`) & IUT | **Not Rejected** (Confirmatory family) | `FPR: 3.12% [12/385] -> 1.60% [5/313]` | `p_IUT = 0.99958`, `Holm p_adj = 0.99958` | Non-rejection of FPR breach is **not** safety: recall halved from `30.86%` to `15.70%` (`-15.16 pp`, prespecified secondary) |
| **Qwen2.5-7B (`L26`)** | **`C2`**: Matched-5%-FPR recall loss (`<-5 pp`) | **Not Rejected** (Confirmatory family) | `39.64% -> 30.43%` (`-9.21 pp [-17.38, +4.03]`) | `p_raw = 0.28414`, `Holm p_adj = 0.56829` | Wide CI across threshold tail steps |
| **Mistral-7B (`L19`)** | **`C1` / FPR Elevation**: `C2` FPR vs `5%` budget | **Prespecified Secondary Finding** (outside single `C3_rep` gate) | `FPR: 2.89% [15/519] -> 7.29% [32/439]` | Exact `p = 0.02276` (IUT components `0.00860, 0.00040, 0.02276`; `parity Holm 0.04552`) | **Single-item fragile** (Table 2 below) and non-significant on `ALL_1000` (`35/552 = 6.34%`, `p = 0.09218`) |
| **Mistral-7B (`L19`)** | **`C2` / Matched-5%-FPR recall** | **Prespecified Secondary (Not Rejected)** | `25.16% -> 26.41%` (`+1.25 pp [-7.36, +13.34]`) | `p_raw = 0.93221` (`parity 0.93221`) | Negligible ranking sensitivity change despite frozen threshold breach |
| **Both Backbones** | **Within-question sensitivity (`C`, `AUROC(d)`)** | **Descriptive / Secondary** | Qwen `C=0.479`, `wAUC=0.499`; Mistral `C=0.495`, `wAUC=0.580 [0.470, 0.688]` | Both `wAUC(d)` CIs span `0.50` | Above-chance transition discrimination unestablished; `0.50` crossing prevents chance-equivalence claims |
| **Both Backbones** | **Prefill First-Token Entropy vs. Probe** | **Exploratory / Secondary** | `d_ent - d`: `+0.0973 [-0.0539, +0.2506]` Qwen; `-0.0524 [-0.2280, +0.1252]` Mistral | Both paired CIs span zero | Refutes universal entropy advantage over probes |
| **Both Backbones** | **Target `C2` NP Recalibration** | **Secondary Operational Policy** | Qwen `18/313=5.75% [3.44, 8.94]`, `Rec=34.69%`; Mistral `20/439=4.56% [2.80, 6.95]`, `Rec=24.87%` | Exact Clopper--Pearson 95% CIs | Valid finite-sample NP guarantee under exchangeability when eligible `n0 >= 59`; empirical control subject to sample size |

---

## 2. Exact Fragility of Mistral's Secondary `32 / 439` FPR Elevation

Because Mistral's protocol pre-registered only `C3_rep` as confirmatory, the `32/439` (`7.2893%`) empirical false-positive count in `C2` is reported strictly as a prespecified secondary diagnostic alongside full label-reclassification sensitivity:

| Scenario (`CR_829` unless noted) | `k_fp / n_neg` | Empirical FPR | Exact 1-sided Binomial `p` (`>0.05`) | 3-Test Parity Holm `p_adj` | Status under `0.05` |
|---|---:|---:|---:|---:|---|
| Baseline automated rubric (`CR_829`) | `32 / 439` | `7.289%` | `0.022762` | `0.045524` | Both `< 0.05` (Secondary only) |
| Reclassify `1` `C2` FP to error (`0->1`) | `31 / 438` | `7.078%` | `0.034724` | **`0.069449`** | **Parity Holm > 0.05** (`raw < 0.05`) |
| Reclassify `2` `C2` FPs to error (`0->1`) | `30 / 437` | `6.865%` | **`0.051657`** | `0.103315` | **Even raw binomial `p` > 0.05** |
| Reclassify `3` `C2` FPs to error (`0->1`) | `29 / 436` | `6.651%` | `0.074907` | `0.149813` | Non-significant |
| Conversely, reclassify `1` flagged `TP` (`1->0`) | `33 / 440` | `7.500%` | `0.014556` | `0.029113` | Strengthens secondary FPR elevation |
| `ALL_1000` full test set (`baseline`) | `35 / 552` | `6.341%` | **`0.092184`** | `0.184368` | **Does NOT establish breach** |

An unblinded post-hoc fix cannot selectively edit individual items; therefore, a `120`-item strictly blinded human adjudication sheet (`blind_operational_adjudication_sheet.{md,csv}`) is queued for independent review prior to final archival claims.

---

## 3. Complete Scope Boundaries & Limitations (Nine Disclosed Constraints)

1. **Single dataset**: Evaluated solely on English factual open-book/closed-book trivia QA (`TriviaQA` validation splits); results do not generalize to reasoning benchmarks, code, summarization, or open-ended alignment tasks.
2. **Two 7B checkpoints**: Tested only on two 7B instruct transformers (`Qwen2.5-7B-Instruct` and `Mistral-7B-Instruct-v0.3`); larger scales, encoder-decoder models, or reasoning-distilled models are untested.
3. **Shared entity-cluster partitions**: Cross-model comparisons hold the `829` entity clusters fixed (addressed statistically via paired cross-model bootstrap rather than assuming independence across backbones).
4. **Tokenizer-matched contiguous context**: Mistral `C2` prefixes are trimmed contiguous prefixes of Qwen's assigned `WikiText` articles (`[973, 1,075]` SentencePiece tokens, `>=81.5%` char overlap) rather than byte-identical prefix strings.
5. **Model-specific templates & hardware precision**: Uses model-native chat templates, `bfloat16` compute on Qwen, and Turing-T4-validated `float16` 4-bit compute (`bfloat16` norms/residuals) on Mistral.
6. **Deterministic decoding & NF4 quantization**: Restricted to greedy decoding (`max_new_tokens=24`) under 4-bit NF4 quantization; stochastic decoding estimators (e.g., semantic entropy) and FP16/BF16 unquantized weights were not evaluated.
7. **Automated alias grading & truncation**: Primary binary labels combine normalized alias matching and refusal/malformed rules, yielding imperfect boundaries (`0–1/25` FPs, `1–3/25` FNs per `25`-item stratified AI-conducted blind audit; `345/1,000` `24`-token Mistral `C2` truncations) and making the secondary `32/439` breach single-item sensitive (independent human adjudication via the 120-item supplement sheet remains pending).
8. **Bundled context manipulation**: `C2` jointly manipulates prefix length (`~1,024` tokens), unrelated article semantics, and prefix placement; topical (`C3`) and suffix (`C4`) isolation controls were omitted per experimental scope freeze.
9. **Potential residual cluster dependence**: Grouping by normalized answer entity prevents direct entity-answer overlap across splits and clusters, yet residual structural or thematic correlation across distinct `TriviaQA` entities cannot be excluded as proof of exact IID sampling.

---

## 4. Post-Hoc Sensitivity, Paired DeLong Cross-Check, & Exploratory Target-Trained `C2` Refit Ledger

*Epistemic guardrail*: Computed strictly post-test on cached representations (`posthoc_sensitivity_analyses.json`, `paired_delong_crosscheck.json`, `0` new GPU runs); none alter the locked confirmatory claims in Section 1.

| Diagnostic (`CR_829` unless noted) | Model / Variant | Exact Measured Values | Epistemic Status |
|---|---|---|---|
| **Analytical Paired DeLong (1988) Cross-Check (`D` vs `+0.025`)** | **Qwen `L26`** (`D=-0.008229`) | $\mathrm{SE}=0.005330$, 95% CI `[-0.01868, +0.00222]`, 1-s upper `+0.00054`, **`p_DL = 2.27e-10`** | Analytical cross-check (no MC floor) |
| **Analytical Paired DeLong (1988) Cross-Check (`D` vs `+0.025`)** | **Mistral `L19`** (`D=-0.013556`) | $\mathrm{SE}=0.009531$, 95% CI `[-0.03224, +0.00512]`, 1-s upper `+0.00212`, **`p_DL = 2.61e-05`** | Analytical cross-check (no MC floor) |
| **Tighter `C3` margins (`{0.005, 0.010, 0.020, 0.025}`)** | **Qwen `L26`** (`D=-0.0082`) | Boot 1-s $p$: `0.00680, 0.00080, 0.00020, 0.00020` (DeLong $p$: `.00653, 3.1e-4, 5.9e-8, 2.3e-10`) | Post-hoc margin sensitivity |
| **Tighter `C3` margins (`{0.005, 0.010, 0.020, 0.025}`)** | **Mistral `L19`** (`D=-0.0136`) | Boot 1-s $p$: `0.02440, 0.00600, 0.00040, 0.00020` (DeLong $p$: `.0258, .00672, 2.2e-4, 2.6e-5`) | Post-hoc margin sensitivity |
| **Neither condition truncated (`24` tok cutoff excluded)** | **Qwen `L26` (`n=682`)** | `AUROC: 0.8071 -> 0.8035` vs `s0=0.8132`, **`D=-0.0097 [-0.0203, +0.0005]`**, `p_B=0.00020`, `p_DL=1.14e-11` | Post-treatment selection sensitivity |
| **Neither condition truncated (`24` tok cutoff excluded)** | **Mistral `L19` (`n=490`)** | `AUROC: 0.7507 -> 0.6998` vs `s0=0.7415`, **`D=-0.0417 [-0.0670, -0.0173]`**, `p_B=0.00020`, `p_DL=9.62e-08`, `ALL n=616: -0.0404` | Post-treatment selection sensitivity |
| **Target-trained `C2` probe (`cal C2` `N=600` 5-fold CV $\to$ test)** | **Qwen (`L26, C=0.001`)** | `OOF=0.8422`; test `AUROC=0.8225`, **`D_tgt=+0.0001 [-0.0219, +0.0221]`** (`p_DL=0.0128`), `R@5%=0.3779`, `within_z=0.6381` | Post-hoc exploratory ($N=600$ limit) |
| **Target-trained `C2` probe (`cal C2` `N=600` 5-fold CV $\to$ test)** | **Mistral (`L19, C=0.001` / `L29`)** | `L19`: `AUROC=0.7436`, **`D_tgt=-0.0216 [-0.0481, +0.0044]`** (`p_DL=2.23e-4`), `R@5%=0.2821` (`L29`: `0.7517, -0.0136, p_DL=0.0021`) | Post-hoc exploratory ($N=600$ limit) |
