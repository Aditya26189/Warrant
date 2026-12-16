### Table 1 (All-Items Sensitivity n=1000): Source (C0) vs Target (C2) Primary Operating Performance

| Condition | Err Prev | AUROC [95% CI] | pAUROC(0.10) | AUPRC | FPR [95% CI] | Recall [95% CI] | Precision | Review | Resid Err |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C0 (Source) | 0.363 | 0.753 [0.721, 0.784] | 0.588 | 0.606 | 0.024 [0.013, 0.036] (15/637) | 0.146 [0.111, 0.185] (53/363) | 0.779 [0.675, 0.875] | 0.068 [0.053, 0.084] | 0.333 [0.302, 0.364] |
| C2 (Target Frozen) | 0.448 | 0.766 [0.735, 0.795] | 0.605 | 0.717 | 0.063 [0.044, 0.085] (35/552) | 0.326 [0.282, 0.370] (146/448) | 0.807 [0.746, 0.862] | 0.181 [0.158, 0.206] | 0.369 [0.334, 0.404] |

### Table 2 (All-Items Sensitivity n=1000): Four-Way Correctness Transitions and Operational Flags

| Group | Description | n | Mean d | Med d (IQR) | Flagged C0 | Flagged C2 | Crossings (0->1 / 1->0) |
|---|---|---:|---:|---:|---:|---:|---|
| G00 | Stable correct (0->0) | 514 | 0.413 | 0.350 (0.400) | 7/514 | 29/514 | 22 / 0 |
| G01 | Newly introduced error (0->1) | 123 | 0.484 | 0.415 (0.549) | 8/123 | 35/123 | 27 / 0 |
| G10 | Recovered correctness (1->0) | 38 | 0.394 | 0.322 (0.486) | 1/38 | 6/38 | 5 / 0 |
| G11 | Stable error (1->1) | 325 | 0.330 | 0.315 (0.431) | 52/325 | 111/325 | 65 / 6 |

### Table 3 (All-Items Sensitivity n=1000): Within-Question Transition Concordance and Change Discrimination

| Metric | Estimate [95% CI] | Notes |
|---|---|---|
| Pr(d > 0 \| G01) | 0.902 [0.850, 0.952] | Newly introduced error |
| Pr(d < 0 \| G10) | 0.079 [0.000, 0.179] | Recovered correctness |
| Balanced Concordance C | 0.491 [0.444, 0.546] | Constant-shift baseline = 0.500 |
| Within-Question AUROC(d: G01 vs G10) | 0.582 [0.481, 0.685] | Shift-invariant score change |
| Static Baseline AUROC(s0: G01 vs G10) | 0.596 [0.499, 0.691] | Source score baseline |

### Table 4 (All-Items Sensitivity n=1000): Exact FPR and Recall Accounting Decompositions

| Metric | Delta (C2 - C0) | Within-Stable Movement | Stable Weight Shift | Entering Group | Leaving Group | Identity Error |
|---|---:|---:|---:|---:|---:|---:|
| FPR | 0.0399 | 0.0399 | 0.0017 | 0.0109 | -0.0126 | 0.00 |
| Recall | 0.1799 | 0.1317 | -0.0272 | 0.0781 | -0.0028 | 0.00 |

### Table 5 (All-Items Sensitivity n=1000): Frozen Source Threshold vs Target NP Recalibration on C2 Test

| Policy | Threshold | FPR | Recall | Precision | Review Rate | Residual Error |
|---|---:|---:|---:|---:|---:|---:|
| Frozen Source Policy | 0.9488 | 0.063 (35/552) | 0.326 (146/448) | 0.807 | 0.181 | 0.369 |
| Independent C2 NP Recalibration | 1.0191 | 0.047 (26/552) | 0.275 (123/448) | 0.826 | 0.149 | 0.382 |
