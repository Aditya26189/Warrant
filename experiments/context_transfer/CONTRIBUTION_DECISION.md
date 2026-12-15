# Phase 1 Novelty Gate and Contribution Decision (`experiments/context_transfer`)

Decision date: 2026-12-14  
Gate outcome: **GO (Targeted Scope — Mechanism + Operational Reliability Extension)**

## 1. Honest Novelty Assessment

A rigorous check of current literature (through November 2026) rules out three naive claims that would fail ACL/EMNLP peer review:

1. **NOT novel**: Showing that pre-generation linear probes can rank TriviaQA correctness above chance (`No Answer Needed`, `arXiv:2509.10625`; `P(IK)`, Kadavath et al. 2022; Slobodkin et al. 2023).
2. **NOT novel in isolation**: Showing that AUROC can stay nearly flat while a fixed operating threshold suffers severe FPR spikes—Shire & Kim (`arXiv:2611.19216`, Nov 2026) already proved that exact AUROC–FPR dissociation for frozen activation guardrail probes under *model backbone updates*.
3. **NOT novel in isolation**: Showing that post-generation LLM confidence fails to track answer changes cleanly under language variation (`Xia et al. 2026`, UncertaiNLP) or protocol shifts (`Kim & Kang 2026`, `arXiv:2605.27752`).

Continuing merely to reproduce static TriviaQA probing or AUROC invariance without paired fresh-answer mechanics would be classified **STOP / REJECT** under our novelty gate.

## 2. Specific Differentiated Contribution Warrant Establishes (`GO`)

Warrant's upgraded research design passes the novelty gate for **Student Research Workshop / Findings** (and potentially main track depending on empirical strength and replication) along **three tightly coupled, unaddressed scientific questions**:

1. **Do Pre-Generation Correctness Probes Track Context-Induced Correctness Changes Within Questions?**  
   Prior probing studies evaluate across *different questions* (`No Answer Needed`) or under *static prompt labels across changing weights* (`2611.19216`). By holding both the model checkpoint and question fixed while injecting controlled neutral/matched/repositioned context and generating **paired fresh greedy answers**, Warrant decomposes probe signal into:
   - Between-question correctness ranking (global AUROC), versus
   - Within-question correctness-transition sensitivity: transition direction concordance $C = \frac{1}{2}[\Pr(d > 0 \mid G_{01}) + \Pr(d < 0 \mid G_{10})]$, change-score AUROC distinguishing newly introduced errors ($G_{01}$) from recovered answers ($G_{10}$), and direct comparison against a question-only frozen baseline (`s_0`) and same-model verbalized confidence.
   - Note: Both empirical outcomes are scientifically consequential—either pre-generation probes meaningfully update in response to context-induced correctness flips, or strong global AUROC coexists with near-chance within-question tracking because probes primarily encode static question difficulty plus representation displacement.

2. **Exact Accounting When Context Shift Changes Underlying Correctness Labels (Not Just Score Shift)**  
   Unlike weight-update guardrail failure (`2611.19216`), context perturbations change what the LLM generates ($y_0 \to y_1$). Under Neyman–Pearson finite-sample control $(B=0.05, \delta=0.05)$, we derive and verify an **exact four-group empirical accounting identity** separating FPR and recall changes into (a) within-group threshold crossings ($G_{00}, G_{11}$) and (b) correctness-transition composition terms ($G_{01}, G_{10}$)—demonstrating mathematically why label-free benign-set threshold resets can fail or misbehave when correctness labels themselves transition.

3. **Geometric Mechanism & Supervision Cost of Recovery**  
   Using linear logit identity $d = w^\top(z_1 - z_0)$ plus controlled content (`C3`) and placement (`C4`) contrasts and pooling/span comparisons (`last_token`, `mean_pool`, `max_rolling_means`, `question_span_mean`, `question_end`), Warrant tests whether threshold failure arises from a largely uniform context-offset vector or question-specific distortion, and quantifies how many fresh target negative labels are required for independent NP recalibration without recall collapse.

4. **Methodological Self-Correction**  
   Explicitly supersedes Warrant's earlier flawed transfer setup (where short-context labels were reused and thresholds targeted overall flag rate rather than NP FPR).

## 3. Target Venue Alignment (Conditional on Actual Results)

- **Minimum Target**: Student Research Workshop (e.g., NAACL 2027 SRW, deadline **January 11, 2027**, pending author student-eligibility confirmation & GPU execution feasibility) or ARR early-2027 cycle (ACL 2027 ARR deadline **January 4, 2027**, commitment **March 15, 2027**).
- **Findings / Main Track Criterion**: Requires completed independent planning pilot + protocol lock + full paired confirmatory test (`C0` vs `C2` + `C3`/`C4` controls + ideally second model or `SimpleQA` replication if primary transition precision justifies it). Venue choice and archival policy will strictly follow empirical maturity and Section 23 classification.
