# Historical Evidence Map (`Warrant` Round 1 & Round 2)

This document traces every key quantitative claim cited in the research brief to its committed source artifact and distinguishes **verified arithmetic**, **historical evidence**, **confounded/incomplete evidence**, and **unmeasured target behavior**.

## 1. Summary Table of Historical Claims

| Historical Claim | Value | Exact Artifact Source | Evaluation Split / Dataset | Known Scientific Limitation / Status |
|---|---|---|---|---|
| Round 1 source test AUROC | `0.8551` (`0.8551414`, 95% CI `[0.8217, 0.8878]`) | [round1/results/probe_test.json](../../../round1/results/probe_test.json) | TriviaQA `rc.nocontext` val subset, `n=600` test (`1800/600/600`) | Historical evidence (`layer=23, C=0.0001`, base rate `0.3883`, recall `0.1416`, flag rate `0.0617`, threshold tuned to overall `target_flag_rate=0.05`) |
| Round 2 source test AUROC (`T1-last_token`) | `0.8256` (`0.8255524`, 95% CI `[0.7934, 0.8567]`) | [results/validation-T1-last_token.json](../../../results/validation-T1-last_token.json) | `triviaqa-600`, `n=600` test (`1200/600/600`) | Historical evidence (`layer=23, C=0.001` val AUROC `0.8201`, base rate `0.4617`, `277/600` errors); activation cache `.npz` absent locally |
| Historical recall at selected op-point | `0.0794` (`0.0794224`, `22/277`, 95% CI `[0.0496, 0.1115]`) | [results/validation-T1-last_token.json](../../../results/validation-T1-last_token.json) | `triviaqa-600` test (`n=600`), `P-conservative` (`thr=0.940337`) | Selected by **overall `flag_rate_budget=0.05`** (`flag_rate=0.0417`, `25/600`; precision `0.8800`; FPR `3/323=0.0093`), **not** NP FPR `B=0.05` |
| OOS NP sweep at `target_fpr=0.05` | Recall `0.2708` (`75/277`), OOS test FPR `0.0372` (`12/323`) | [results/fpr_sweep_oos/sweep.json](../../../results/fpr_sweep_oos/sweep.json) | `triviaqa-600` val -> test (`n_val_neg=329`, `k=9`, `thr=0.857347`) | Historical evidence on C0 (`flag_rate=0.1450`); val `ucb=0.04725 <= 0.05` |
| Transferred `last_token` AUROC under context | `0.8135` (`0.8134815`) | [results/transfer-T1-last_token.json](../../../results/transfer-T1-last_token.json) | `triviaqa-longctx-600` (`n=600`), `thr=0.940337` | **Not evidence of C2 answer prediction**: copied C0 `response` & `label` verbatim (`277/600` identical `labels`, all 600 scores changed). Contexts were `2,838–11,103` tokens (`med=6,954`) of 8 repeated paragraphs. (`recall=0.1264`, `flag=0.0650`, `FPR=0.0124`) |
| Transferred `mean_pool` AUROC under context | `0.5015` (`0.5015145`, source test `0.7855`, val `0.7718`) | [results/transfer-T1-mean_pool.json](../../../results/transfer-T1-mean_pool.json) | `triviaqa-longctx-600` (`n=600`), `thr=0.905095` | **REFUSED** (`auroc_lower_ci: 0.4546 <= 0.55`); `0/600` flagged (`recall=0.0`, `FPR=0.0`); also used reused short-context labels |
| Transferred `max_rolling_means` AUROC under context | `0.5553` (`0.5552972`, source test `0.7853`, val `0.7712`) | [results/transfer-T1-max_rolling_means.json](../../../results/transfer-T1-max_rolling_means.json) | `triviaqa-longctx-600` (`n=600`), `thr=0.902391` | **REFUSED** (`auroc_lower_ci: 0.5105 <= 0.55`; `lift_lower_ci: 0.969 <= 1.0`); `flag_rate=0.5433` (`326/600`), `recall=0.5848` (`162/277`), `FPR=0.5077` (`164/323`); reused short-context labels |
| `FPR-001` adaptive returned bound counterexample | Noncoverage `0.076302 > 0.05` at `n=100, B=0.05, delta=0.05, K=1` | [FPR-001-adaptive-bound.md](../../../docs/research/fpr_reporting/issues/FPR-001-adaptive-bound.md) | Analytical exact finite-sample counterexample | **Verified defect**: `cp_upper(realized_k, n)` lacks adaptive coverage guarantee; fixed-budget NP rank test remains valid and isolated from adaptive CI claim |

## 2. Verification Level Taxonomy

1. **Verified arithmetic (run in this session)**:
   - `python scripts/verify.py --no-activations`: confirmed `92/92` README claims match artifacts and `25/25` frozen-score metric blocks recompute deterministically from `results/scores/*.json`.
   - Direct Python comparison of `results/scores/validation-T1-last_token.json` vs `results/scores/transfer-T1-last_token.json`: confirmed `question_ids` identical (`n=600`), `labels` identical (`277` errors / `323` correct), and `600/600` probe scores differ.
2. **Historical evidence (committed artifacts only, `.npz` absent locally)**:
   - Round 1 & Round 2 short-context AUROCs and threshold evaluations were produced prior to commit `eda84ee` on Kaggle Tesla T4x2 (`transformers 5.0.0`, `torch 2.10.0+cu128`).
   - Re-running model inference or activation extraction requires GPU compute and model weights not stored in git.
3. **Unmeasured scientific quantities requiring fresh paired experiment**:
   - Fresh model generation under neutral long-context prefix `C2` (`~1,024` tokens) paired with `C0` on non-overlapping TriviaQA questions.
   - All four-way correctness-transition frequencies (`G00`, `G01`, `G10`, `G11`), transition concordance `C`, change-score AUROC, exact FPR/recall decompositions, representation projection `d = w^T(z1 - z0)`, and independent target recalibration performance.
