# One-Page Research Summary for Reviewers & Area Chairs

**Working Title:** *Beyond Global AUROC: Do Pre-Generation Correctness Probes Track Context-Sensitive Answer Reliability?*  
**Target Venue / Track:** ACL Rolling Review (January 4, 2027 cycle $\to$ ACL 2027 Kyoto) — *Interpretability & Analysis of Models for NLP* or *NLP Applications / Reliability Evaluation*

---

## Core Scientific Question & Motivation
Linear error probes trained on pre-generation hidden states achieve high global AUROC (~0.74–0.84) for predicting whether an LLM will fail before decoding begins. Standard evaluations treat stable target AUROC after adding long context as evidence that the probe tracks contextual answer reliability—or even reuse short-context labels without regenerating answers. Yet global AUROC conflates **static question difficulty** (already visible in short prompts) with **context-sensitive correctness movement**.

## Locked Paired Evaluation Design
Across two independent 7B open-weight instruct backbones—**`Qwen2.5-7B-Instruct`** (`6,664` slots; 3-claim Holm confirmatory protocol v0.3.1) and an independent pre-registered external replication on **`Mistral-7B-Instruct-v0.3`** (`4,296` reconciled slots; sole confirmatory endpoint `C3_rep`)—we evaluate `TriviaQA` entity clusters (`n=829` shared cluster representatives from `1,000` paired questions; `4,658` historical overlap items excluded) under short prompts (`C0`) versus `~1,024`-token neutral `WikiText-103` prefixes (`C2`) with **fresh deterministic answers in both conditions** and strict step-0 prefill invariance (`max_rel_L2 = 0.0`). We test three distinct properties: (1) global discrimination, (2) incremental contextual predictive information over frozen short-context score `s0` on target labels `y1` plus within-question transition sensitivity (`G01` vs. `G10`), and (3) frozen Neyman–Pearson (`B=0.05`) operating-point transfer.

## Headline Empirical Results
1. **Principal Replicated Result (`C3` Confirmed in Both Models):** Updating probes with `~1,024`-token prefixes adds less than `+0.025` AUROC over frozen static `s0` on the *exact same* target labels `y1`:
   - `Qwen (L26)`: `AUROC(s1, y1) = 0.8142` vs. `AUROC(s0, y1) = 0.8224`, $D = -0.0082$ (`[-0.0191, +0.0023]`, Holm `p_adj = 0.00060`).
   - `Mistral (L19)`: `AUROC(s1, y1) = 0.7517` vs. `AUROC(s0, y1) = 0.7652`, $D = -0.0136$ (`[-0.0322, +0.0049]`, confirmatory `p = 0.00020`; parity Holm `0.00060`).  
   *(One-sided exclusion does not establish $D=0$; unadjusted Mistral TOST fails at $p_{\mathrm{lower}} = 0.1218$.)*
2. **Near-Chance Within-Question Sensitivity & Entropy Refutation:** On correctness reversals (`G01` vs. `G10`), balanced concordance sits near `0.50` in both models (`0.479` Qwen, `0.495` Mistral), and within-question `AUROC(d)` confidence intervals span `0.50` (`0.499 [0.391, 0.605]` Qwen; `0.580 [0.470, 0.688]` Mistral). Pre-fill first-token entropy shows no universal lead over probes (`+0.097` Qwen vs. `-0.052` Mistral, both CIs spanning `0`).
3. **Opposite Secondary Threshold Failures Explained via Projection Geometry:** Frozen C0 thresholds fail in **opposite directions** correlated with linear projection onto `w`: orthogonal displacement ($\cos=-0.012$) plus `-35.3%` logit variance contraction in Qwen leaves FPR below `5%` (`3.12% -> 1.60%`) while halving recall (`30.86% -> 15.70%`), whereas `+0.394` positive mean logit drift ($\cos=+0.124$) in Mistral pushes all transition groups upward (`FPR 2.89% -> 7.29%`, `32/439`, secondary exact `p=0.0228`, single-FP fragile; `ALL_1000` `6.34%`, `p=0.0922`). Independent NP target recalibration (`n0 >= 59` target negatives) restores balanced operation in both backbones (`5.75%` FPR / `34.69%` recall Qwen; `4.56%` FPR / `24.87%` recall Mistral).

## Why This Matters
High global target AUROC can mask both static-signal dominance and severe bi-directional operating-point failure; pre-generation monitor evaluations must benchmark against same-target static `s0`, decouple transition scores from `-s0` inheritance, monitor logit shift and dispersion contraction, and budget target-condition negatives for NP recalibration.
