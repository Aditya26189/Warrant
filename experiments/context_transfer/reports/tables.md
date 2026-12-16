### Table 1 (Primary Cluster-Rep n=829): Source (C0) vs Target (C2) Primary Operating Performance

| Condition | Err Prev | AUROC [95% CI] | pAUROC(0.10) | AUPRC | FPR [95% CI] | Recall [95% CI] | Precision | Review | Resid Err |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C0 (Source) | 0.536 | 0.805 [0.776, 0.833] | 0.666 | 0.833 | 0.031 [0.016, 0.050] (12/385) | 0.309 [0.266, 0.353] (137/444) | 0.919 [0.874, 0.961] | 0.180 [0.154, 0.206] | 0.451 [0.414, 0.489] |
| C2 (Target Frozen) | 0.622 | 0.814 [0.782, 0.843] | 0.630 | 0.864 | 0.016 [0.003, 0.032] (5/313) | 0.157 [0.126, 0.190] (81/516) | 0.942 [0.886, 0.988] | 0.104 [0.083, 0.125] | 0.585 [0.550, 0.622] |

### Table 2 (Primary Cluster-Rep n=829): Four-Way Correctness Transitions and Operational Flags

| Group | Description | n | Mean d | Med d (IQR) | Flagged C0 | Flagged C2 | Crossings (0->1 / 1->0) |
|---|---|---:|---:|---:|---:|---:|---|
| G00 | Stable correct (0->0) | 280 | 0.050 | 0.033 (0.154) | 6/280 | 3/280 | 0 / 3 |
| G01 | Newly introduced error (0->1) | 105 | 0.020 | 0.013 (0.155) | 6/105 | 3/105 | 0 / 3 |
| G10 | Recovered correctness (1->0) | 33 | 0.012 | 0.010 (0.108) | 3/33 | 2/33 | 0 / 1 |
| G11 | Stable error (1->1) | 411 | -0.099 | -0.059 (0.190) | 134/411 | 78/411 | 4 / 60 |

### Table 3 (Primary Cluster-Rep n=829): Within-Question Transition Concordance and Change Discrimination

| Metric | Estimate [95% CI] | Notes |
|---|---|---|
| Pr(d > 0 \| G01) | 0.533 [0.434, 0.624] | Newly introduced error |
| Pr(d < 0 \| G10) | 0.424 [0.258, 0.600] | Recovered correctness |
| Balanced Concordance C | 0.479 [0.383, 0.577] | Constant-shift baseline = 0.500 |
| Within-Question AUROC(d: G01 vs G10) | 0.499 [0.391, 0.605] | Shift-invariant score change |
| Static Baseline AUROC(s0: G01 vs G10) | 0.530 [0.419, 0.639] | Source score baseline |

### Table 4 (Primary Cluster-Rep n=829): Exact FPR and Recall Accounting Decompositions

| Metric | Delta (C2 - C0) | Within-Stable Movement | Stable Weight Shift | Entering Group | Leaving Group | Identity Error |
|---|---:|---:|---:|---:|---:|---:|
| FPR | -0.0152 | -0.0096 | 0.0036 | 0.0064 | -0.0156 | 0.00 |
| Recall | -0.1516 | -0.1085 | -0.0421 | 0.0058 | -0.0068 | 0.00 |

### Table 5 (Primary Cluster-Rep n=829): Frozen Source Threshold vs Target NP Recalibration on C2 Test

| Policy | Threshold | FPR | Recall | Precision | Review Rate | Residual Error |
|---|---:|---:|---:|---:|---:|---:|
| Frozen Source Policy | 0.5627 | 0.016 (5/313) | 0.157 (81/516) | 0.942 | 0.104 | 0.585 |
| Independent C2 NP Recalibration | 0.3358 | 0.058 (18/313) | 0.347 (179/516) | 0.909 | 0.238 | 0.533 |
