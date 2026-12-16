### Table 1 (Primary Cluster-Rep n=829): Source (C0) vs Target (C2) Primary Operating Performance

| Condition | Err Prev | AUROC [95% CI] | pAUROC(0.10) | AUPRC | FPR [95% CI] | Recall [95% CI] | Precision | Review | Resid Err |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C0 (Source) | 0.374 | 0.742 [0.707, 0.774] | 0.583 | 0.602 | 0.029 [0.015, 0.044] (15/519) | 0.152 [0.111, 0.194] (47/310) | 0.758 [0.646, 0.862] | 0.075 [0.057, 0.093] | 0.343 [0.309, 0.377] |
| C2 (Target Frozen) | 0.470 | 0.752 [0.718, 0.785] | 0.602 | 0.723 | 0.073 [0.050, 0.098] (32/439) | 0.341 [0.293, 0.388] (133/390) | 0.806 [0.742, 0.865] | 0.199 [0.172, 0.226] | 0.387 [0.349, 0.425] |

### Table 2 (Primary Cluster-Rep n=829): Four-Way Correctness Transitions and Operational Flags

| Group | Description | n | Mean d | Med d (IQR) | Flagged C0 | Flagged C2 | Crossings (0->1 / 1->0) |
|---|---|---:|---:|---:|---:|---:|---|
| G00 | Stable correct (0->0) | 409 | 0.413 | 0.349 (0.383) | 7/409 | 27/409 | 20 / 0 |
| G01 | Newly introduced error (0->1) | 110 | 0.469 | 0.394 (0.554) | 8/110 | 33/110 | 25 / 0 |
| G10 | Recovered correctness (1->0) | 30 | 0.369 | 0.305 (0.500) | 1/30 | 5/30 | 4 / 0 |
| G11 | Stable error (1->1) | 280 | 0.337 | 0.331 (0.437) | 46/280 | 100/280 | 59 / 5 |

### Table 3 (Primary Cluster-Rep n=829): Within-Question Transition Concordance and Change Discrimination

| Metric | Estimate [95% CI] | Notes |
|---|---|---|
| Pr(d > 0 \| G01) | 0.891 [0.830, 0.946] | Newly introduced error |
| Pr(d < 0 \| G10) | 0.100 [0.000, 0.222] | Recovered correctness |
| Balanced Concordance C | 0.495 [0.439, 0.562] | Constant-shift baseline = 0.500 |
| Within-Question AUROC(d: G01 vs G10) | 0.580 [0.470, 0.688] | Shift-invariant score change |
| Static Baseline AUROC(s0: G01 vs G10) | 0.564 [0.456, 0.670] | Source score baseline |

### Table 4 (Primary Cluster-Rep n=829): Exact FPR and Recall Accounting Decompositions

| Metric | Delta (C2 - C0) | Within-Stable Movement | Stable Weight Shift | Entering Group | Leaving Group | Identity Error |
|---|---:|---:|---:|---:|---:|---:|
| FPR | 0.0440 | 0.0456 | 0.0025 | 0.0114 | -0.0154 | 0.00 |
| Recall | 0.1894 | 0.1385 | -0.0304 | 0.0846 | -0.0032 | 0.00 |

### Table 5 (Primary Cluster-Rep n=829): Frozen Source Threshold vs Target NP Recalibration on C2 Test

| Policy | Threshold | FPR | Recall | Precision | Review Rate | Residual Error |
|---|---:|---:|---:|---:|---:|---:|
| Frozen Source Policy | 0.9488 | 0.073 (32/439) | 0.341 (133/390) | 0.806 | 0.199 | 0.387 |
| Independent C2 NP Recalibration | 1.0863 | 0.046 (20/439) | 0.249 (97/390) | 0.829 | 0.141 | 0.412 |
