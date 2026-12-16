# Mistral Replication Decision Log

Append-only engineering and experimental decisions for `experiments/context_transfer_mistral/`. Never modifies `experiments/context_transfer/DECISIONS.md` or Qwen confirmatory outcomes.

## MIST-001 (2026-12-16): Cross-Model Partition & Context Construction
- Hold TriviaQA entity-cluster partitions (`smoke=32`, `train=800`, `dev=200`, `cal=600`, `test=1,000`) identical to `experiments/context_transfer/` so the backbone shift isolates model family.
- Slice Qwen's assigned `C2` WikiText articles contiguously to `[973, 1,075]` Mistral SentencePiece tokens (`median=1,030`, min char overlap `81.5%`, `0` new literal/alias leaks, MiniLM alias cosine `<= 0.20`). Explicit limitation logged: passages are tokenizer-matched contiguous prefixes rather than byte-identical strings (`~13%` SentencePiece density difference).

## MIST-002 (2026-12-16): Pre-Production Compute Dtype Lock (`float16`)
- Measured Kaggle `Tesla T4` (`SM 7.5`) `bfloat16` smoke latency was `45.630s/C2` (`25.32h` projected > `14.23h` quota).
- Verified 16-pair `smoke_fp16` (`bnb_4bit_compute_dtype=torch.float16`, residual/norms `torch.bfloat16`): `10.9x` `C2` speedup (`4.184s/C2`, `1.262s/C0`), `max_rel_L2=0.0` equivalence, `cos >= 0.999736` vs BF16, `max |h|=8.44`, `0` non-finite arrays, bringing the full `4,200`-slot workload to `~2.97h` within the `14.15h` live quota.
- Locked `dtype: float16` in `configs/experiment_mistral.yaml` (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`) prior to `source`, `calibration`, or `test` execution.

## MIST-003 (2026-12-16): Retain `max_new_tokens=24` & Deterministic Rubric with Truncation/Verbosity Audit
- Observed Mistral generates more verbose sentence answers (`~12–16` tokens, `24/64` smoke truncations, `19/64` strict-vs-primary word-length disagreements, `1/64` refusal) than Qwen.
- Retain `max_new_tokens=24` and the frozen grading rubric so primary cross-model contrasts hold decoding budget and grading rules fixed; quantify truncation-induced and verbosity-induced errors explicitly via outcome-category breakdown, strict/lenient sensitivity, and blinded adjudication audits.

## MIST-004 (2026-12-16): Freeze Source Scorer (`L19, C=1e-4`), Calibration Thresholds, & Pre-Test Lock
- Source inference (`800 train + 200 dev C0`, `0` failed slots) and `dev`-only selection cleanly chose `Layer 19, C=0.0001` (`dev AUROC=0.8427`; `L29=0.8243` saved separately as runner-up sensitivity).
- Independent `calibration` (`600 C0 + 600 C2`, `0` failed slots, `0.95h`) calibrated both `C0` (`n0=319`, threshold `0.94884052`, `p=0.0406`) and `C2` (`n0=285`, threshold `1.08632918`, `p=0.0248`) cleanly on `CR_490` and froze `calibration`-fitted residualizers (`probe slope=-0.14850`) and conditional logistic models (`CALIBRATION_REPORT.md`) prior to any held-out `test` dispatch (`12.84h` quota remaining vs `~1.61h` needed for `test`).

## MIST-005 (2026-12-16): Pre-Submission Freeze, Secondary Status of `C1`, Slot Reconciliation (`4,296`), & Blinded Adjudication Package
- Held-out `test` (`2,000` slots in `test_chunk1` + `test_chunk2`, `0` failed, `0` non-finite) confirmed locked `C3_rep` ($H_0: D \ge +0.025$: `D=-0.0136 [-0.0322, +0.0049]`, **`p=0.00020`**; `L29` `D=-0.0049, p=0.00060`) as the sole pre-registered confirmatory replication endpoint under `PROTOCOL.md`.
- Kept `C1` (`CR_829` `32/439=7.29%`, `p=0.02276`, parity Holm `0.04552`; `ALL_1000` `35/552=6.34%`, `p=0.09218`) explicitly classified as a prespecified secondary diagnostic rather than retroactive confirmatory rejection, quantified `1`-to-`5` FP flip fragility (`fp_breach_sensitivity.json`), and generated the `120`-item strictly blinded operational human adjudication package (`blind_operational_adjudication_sheet.json`, separated keymap).
- Reconciled exact executed Mistral generation slots across disk telemetry logs: `64` (`smoke` BF16 incl. `4` partial resumption) + `32` (`smoke_fp16`) + `800` (`train`) + `200` (`dev`) + `1,200` (`calibration`) + `2,000` (`test`) = **`4,296`** slots (`13,729.07 s` script wall time; `3.97 h` Kaggle quota consumed; `11.05 h` unspent), correcting the earlier `4,360` figure that double-counted the `64` BF16 smoke slots. Experimental expansion is permanently closed.

## MIST-006 (2026-12-16): CPU Post-Hoc Sensitivity, Non-Truncated Subset, & Target-Trained `C2` Probe Refit (`posthoc_sensitivity_analyses.json`)
- **Decision**: Execute `experiments/context_transfer_mistral/scripts/run_posthoc_sensitivity_analyses.py` purely on CPU from cached `pooled_chunks/*.npz` representations (`0` new GPU slots; locked `C3_rep` unchanged) and record exact measured findings:
  1. **Tighter `C3_rep` margin sensitivity (`Mistral L19`)**: Unadjusted one-sided exclusion holds on `CR_829` down to `+0.010` (`p=0.00600`) and `+0.005` (`p=0.02440`; `ALL_1000` `p=0.00380` / `0.01480`). `L29` excludes down to `+0.020` (`p=0.00340`, `+0.010` `p=0.05159` on `CR_829`).
  2. **Non-truncated subset (`neither_truncated`, explicitly post-treatment selected)**: On `CR_829` (`n=490`, err prev `28.2% -> 30.4%`), Mistral `L19` yields `AUROC 0.7507 -> 0.6998` vs `s0=0.7415`, giving **`D = -0.0417 [-0.0670, -0.0173]`** (`p=0.00020`, `FPR 1.14% -> 5.28%`; `ALL_1000 n=616: D=-0.0404`, `FPR 0.89% -> 4.34%`). Proves `C3_rep` is not a `24`-token truncation artifact.
  3. **Exploratory target-trained `C2` probe (`calibration C2 N=600` 5-fold GroupKFold -> held-out `CR_829`)**: `L19, C=0.001` (`OOF=0.7822`) yields held-out `AUROC=0.7436 [0.7089, 0.7768]`, **`D_tgt = -0.0216 [-0.0481, +0.0044]`** (`p_excl=0.00060`), `R@5%=0.2821`, `within_z=0.5758`; CV-best `L29, C=0.0001` (`OOF=0.7829`) yields `AUROC=0.7517 [0.7181, 0.7839]`, `D_tgt=-0.0136 [-0.0389, +0.0124]`, `R@5%=0.3179`, `within_z=0.5964`.
- **Justification**: Rules out verbosity truncation confounding and tests whether linear contextual readout failure is specific to frozen short-prompt weights without re-opening GPU inference or altering confirmatory claims.

## MIST-007 (2026-12-17): Analytical Paired DeLong Cross-Check & Minor Revision Freeze (`paired_delong_crosscheck.json`)
- **Decision**: Added independent paired DeLong (1988) cross-checks in `scripts/run_delong_crosscheck.py` (`paired_delong_crosscheck.json`, `sha256: 7eabd420b660fbad3fcef5f3f2aa93d4b56914c507eed7bbdac1eb7e250c891d`) preserving all locked 5,000-draw paired bootstraps: `Mistral L19` $D=-0.013556$, $\mathrm{SE}=0.009531$, 95% CI `[-0.032236, +0.005123]`, 1-s upper `+0.002120`, $p_{\mathrm{DL}}=2.61\times 10^{-5}$; `L29` $p_{\mathrm{DL}}=4.84\times 10^{-4}$; `neither_truncated n=490` $p_{\mathrm{DL}}=9.62\times 10^{-8}$; `target refit L19/L29` $p_{\mathrm{DL}}=2.23\times 10^{-4}$ / $2.10\times 10^{-3}$. Corrected attribution of the prior `150`-item stratified blind audit to AI-conducted blinded pipeline review, leaving the `120`-item operational adjudication worksheet explicitly pending human review.
- **Justification**: Provides analytical MC-floor-free confirmation of `C3_rep` and accurate human-vs-AI audit attribution prior to submission freeze.
