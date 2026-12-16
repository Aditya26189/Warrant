### Table 1 (All-Items Sensitivity n=1000): Source (C0) vs Target (C2) Primary Operating Performance

| Condition | Err Prev | AUROC [95% CI] | pAUROC(0.10) | AUPRC | FPR [95% CI] | Recall [95% CI] | Precision | Review | Resid Err |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C0 (Source) | 0.507 | 0.811 [0.782, 0.837] | 0.658 | 0.819 | 0.030 [0.015, 0.048] (15/493) | 0.294 [0.254, 0.335] (149/507) | 0.909 [0.859, 0.952] | 0.164 [0.141, 0.190] | 0.428 [0.393, 0.462] |
| C2 (Target Frozen) | 0.593 | 0.821 [0.793, 0.847] | 0.635 | 0.857 | 0.012 [0.002, 0.024] (5/407) | 0.153 [0.124, 0.185] (91/593) | 0.948 [0.900, 0.989] | 0.096 [0.077, 0.117] | 0.555 [0.522, 0.589] |

### Table 2 (All-Items Sensitivity n=1000): Four-Way Correctness Transitions and Operational Flags

| Group | Description | n | Mean d | Med d (IQR) | Flagged C0 | Flagged C2 | Crossings (0->1 / 1->0) |
|---|---|---:|---:|---:|---:|---:|---|
| G00 | Stable correct (0->0) | 369 | 0.058 | 0.045 (0.155) | 6/369 | 3/369 | 0 / 3 |
| G01 | Newly introduced error (0->1) | 124 | 0.031 | 0.014 (0.164) | 9/124 | 6/124 | 0 / 3 |
| G10 | Recovered correctness (1->0) | 38 | 0.005 | 0.008 (0.106) | 3/38 | 2/38 | 0 / 1 |
| G11 | Stable error (1->1) | 469 | -0.088 | -0.055 (0.189) | 146/469 | 85/469 | 4 / 65 |

### Table 3 (All-Items Sensitivity n=1000): Within-Question Transition Concordance and Change Discrimination

| Metric | Estimate [95% CI] | Notes |
|---|---|---|
| Pr(d > 0 \| G01) | 0.548 [0.458, 0.637] | Newly introduced error |
| Pr(d < 0 \| G10) | 0.474 [0.318, 0.636] | Recovered correctness |
| Balanced Concordance C | 0.511 [0.420, 0.606] | Constant-shift baseline = 0.500 |
| Within-Question AUROC(d: G01 vs G10) | 0.532 [0.436, 0.631] | Shift-invariant score change |
| Static Baseline AUROC(s0: G01 vs G10) | 0.504 [0.404, 0.605] | Source score baseline |

### Table 4 (All-Items Sensitivity n=1000): Exact FPR and Recall Accounting Decompositions

| Metric | Delta (C2 - C0) | Within-Stable Movement | Stable Weight Shift | Entering Group | Leaving Group | Identity Error |
|---|---:|---:|---:|---:|---:|---:|
| FPR | -0.0181 | -0.0074 | 0.0026 | 0.0049 | -0.0183 | 0.00 |
| Recall | -0.1404 | -0.1029 | -0.0418 | 0.0101 | -0.0059 | 0.00 |

### Table 5 (All-Items Sensitivity n=1000): Frozen Source Threshold vs Target NP Recalibration on C2 Test

| Policy | Threshold | FPR | Recall | Precision | Review Rate | Residual Error |
|---|---:|---:|---:|---:|---:|---:|
| Frozen Source Policy | 0.5627 | 0.012 (5/407) | 0.153 (91/593) | 0.948 | 0.096 | 0.555 |
| Independent C2 NP Recalibration | 0.3358 | 0.049 (20/407) | 0.332 (197/593) | 0.908 | 0.217 | 0.506 |
