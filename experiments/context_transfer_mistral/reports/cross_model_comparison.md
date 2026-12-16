# Cross-Model Held-Out Comparison: Qwen2.5-7B-Instruct vs. Mistral-7B-Instruct-v0.3

Aligned on the same held-out TriviaQA partition (`n = 829` primary cluster representatives; `N = 1000` all-items sensitivity; `n_bootstrap = 5000`).

## 1. Primary Metrics Comparison (`n = 829` Cluster Representatives)

| Metric | Qwen2.5-7B-Instruct (`L26, C=1e-4`) | Mistral-7B-Instruct-v0.3 | Paired Diff (`Mistral - Qwen`, 95% CI) |
|---|---:|---:|---:|
| `C0` Accuracy | `46.44%` | `62.61%` | `16.16 [12.67, 19.66]` pp |
| `C2` Accuracy | `37.76%` | `52.96%` | `15.20 [11.46, 18.94]` pp |
| `C0` AUROC | `0.8053 [0.7755, 0.8331]` | `0.7416 [0.7069, 0.7738]` | `-0.0637 [-0.1035, -0.0248]` |
| `C2` AUROC (`s1, y1`) | `0.8142 [0.7823, 0.8433]` | `0.7517 [0.7183, 0.7848]` | `-0.0626 [-0.1033, -0.0219]` |
| Frozen Static `AUROC(s0, y1)` | `0.8224 [0.7925, 0.8499]` | `0.7652 [0.7320, 0.7962]` | — |
| **Incremental `D = AUROC(s1,y1)-AUROC(s0,y1)`** | **`-0.0082 [-0.0191, 0.0023]`** | **`-0.0136 [-0.0322, 0.0049]`** | `-0.0053 [-0.0277, 0.0168]` |
| `C3` Exclusion `p` ($H_0: D \ge +0.025$) | `0.0002` (`REJECT_H0_EXCLUDED`) | `0.0002` (`REJECT_H0_EXCLUDED`) | — |
| `R@5% FPR` (`C0` -> `C2`) | `39.6% -> 30.4%` | `25.2% -> 26.4%` | `10.46 [-4.96, 25.29]` pp |
| Frozen-Policy `FPR` (`C0` -> `C2`) | `3.12% -> 1.60%` | `2.89% -> 7.29%` | — |
| Frozen-Policy `Recall` (`C0` -> `C2`) | `30.86% -> 15.70%` | `15.16% -> 34.10%` | — |
| Transitions (`G00/G01/G10/G11`) | `280/105/33/411` | `409/110/30/280` | — |
| `AUROC(d)` (`G01` vs `G10`) | `0.4990 [0.3907, 0.6046]` | `0.5803 [0.4699, 0.6882]` | — |
| Reversed `-s0` (`G01` vs `G10`) | `0.4701` | `0.4358` | — |
| Residualized `d_resid` (`G01` vs `G10`) | `0.5048` | `0.5942` | — |
| `C2` Abstentions / Refusals (`n=829`) | `146` | `43` | `both=19` |
