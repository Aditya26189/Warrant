# Replication Protocol v1.0 (Pre-Execution Draft): Mistral-7B-Instruct-v0.3

**Date**: 2026-12-16  
**Status**: Locked Pre-Production (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`, isolated from `experiments/context_transfer/`)  
**Immutable Primary Study**: `Qwen/Qwen2.5-7B-Instruct` on `TriviaQA` (`experiments/context_transfer/PROTOCOL.md v0.3.1`, commits `8bc398efa` / `6e5ff23`). Zero outcomes from this replication may overwrite or revise Qwen's confirmatory decisions (`C1`, `C2`, `C3`).

---

## 1. Research Objective & Design Isolation

Test whether the central empirical finding of the primary study—that pre-generation linear probes retain high global target AUROC while providing `< +0.025` incremental contextual discrimination over the frozen short-context score $s_0$—replicates across an **independent open-weights model family**: `mistralai/Mistral-7B-Instruct-v0.3` (`c170c708c41dac9275d15a8fff4eca08d52bab71`, Apache-2.0, ungated).

### Design Invariants
1. **Isolated Model-Family Contrast**: By default, hold the residual `TriviaQA` entity-cluster partitions constant (`train=800 [676]`, `dev=200 [173]`, `cal=600 [490]`, `test=1,000 [829]`, plus `smoke=32`) so differences isolate the backbone model change rather than question resampling; explicitly acknowledge cross-model dependence from shared test questions (optionally inspect untouched residual `TriviaQA` questions `n_avail=2,502` only if pre-registered separately).
2. **Tokenizer-Matched Context Construction**: Because Mistral SentencePiece (32k vocab) tokenizes English ~13% more densely than Qwen BPE (152k vocab; median `1,158` vs `1,024` tokens on sampled `C2` prefixes), rebuild `C2` prefixes from the **same non-overlapping `wikitext-103-raw-v1` articles** sliced under **Mistral's own tokenizer** strictly to `[973, 1,075]` Mistral tokens (`1,024 ± 5%`), re-verifying zero alias leaks and MiniLM similarity bounds.
3. **Independent Model-Specific Probe Selection & Calibration**: Never transfer Qwen layer index (`L26`), scaler parameters, probe weights, or threshold (`0.5627`). Select layer and L2 regularization `C` strictly on Mistral `source dev C0` across the proportional `32`-layer grid `[16, 19, 23, 26, 29]` (50%, 59%, 72%, 81%, 91% depth), then calibrate independently on Mistral `calibration` (`C0` and `C2`).
4. **Same Decoding & Grading Framework (with Hardware-Verified FP16 4-Bit Compute)**: Greedy decoding (`do_sample: false`, `max_new_tokens: 24`), `SDPA`, NF4 with `bnb_4bit_compute_dtype=torch.float16` (native Turing T4 `SM 7.5` Tensor Cores; pre-production smoke comparison confirmed `10.9x` `C2` speedup over emulated `bfloat16` (`4.184s` vs `45.630s`), `cos >= 0.999736`, max `|hidden| = 8.44`, `0` non-finite arrays, and residual/norm weights preserved in `torch.bfloat16`), left-padding, prompt-only activation pooling strictly preceding generated token 0, and identical deterministic grading rubric plus blinded post-collection audit.

---

## 2. Locked Confirmatory Endpoint & Secondary Suite

- **Primary Confirmatory Replication Endpoint (`C3_rep`, $\alpha = 0.05$, $n=829$ primary clusters)**:
  - Define $D_{\mathrm{rep}} = \mathrm{AUROC}(s_1, y_1) - \mathrm{AUROC}(s_0, y_1)$ using Mistral `s_0`, `s_1`, and freshly graded Mistral `C2` outcome labels `y_1`.
  - Null $H_0: D_{\mathrm{rep}} \ge +0.025$ vs. Alternative $H_A: D_{\mathrm{rep}} < +0.025$ (one-sided paired cluster bootstrap, $5{,}000$ resamples; one-sided exclusion reported separately from unadjusted TOST and ordinary superiority).
- **Prespecified Secondary / Replication Endpoints** (explicitly outside single confirmatory gate unless expanded via pre-test Holm amendment):
  1. `C0` and `C2` error prevalence, answer accuracy, AUROC, AUPRC, normalized pAUC.
  2. Fixed-threshold NP calibration (`calibration C0 -> test`), empirical FPR, recall, precision, residual error, and exact four-term FPR/recall accounting.
  3. Matched-5%-FPR recall decline ($\Delta\mathrm{Recall}@5\%$).
  4. Correctness-transition counts (`G00`, `G01`, `G10`, `G11`), balanced concordance $C$, within-question $\mathrm{AUROC}(d)$, static $s_0$, reversed $-s_0$, and calibration-residualized $d_{\mathrm{resid}}$.
  5. Exact prefill `first_token_entropy` (global, conditional vs `e0`, and within-question transition comparison vs `d`).
  6. Independent `calibration C2` NP target recalibration.
  7. Pooling (`last_token`, `mean_pool`, `max_rolling_means`, `question_span_mean`, `question_end`) & linear projection contraction geometry.

All second-model outcomes (including partial or full non-replication) will be reported alongside Qwen2.5-7B without editing Qwen's locked results.
