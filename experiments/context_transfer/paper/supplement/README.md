# Anonymous Supplementary Material Guide

This folder contains the fully anonymized supplementary materials accompanying **Beyond Global AUROC: Do Pre-Generation Correctness Probes Track Context-Sensitive Answer Reliability?**.

## Contents

1. `REPRODUCIBILITY_MANIFEST.md` — Model revisions, configuration digests, dataset/context/evaluation/post-hoc/DeLong SHA-256 hashes, reconciled generation slot ledger (`6,664` Qwen + `4,296` Mistral = `10,960` total executed slots, `0` failures), and offline CPU verification instructions (including explicit disclosure that Tier 3 historical activation replay was skipped under `--no-activations`).
2. `CLAIM_LEDGER_AND_LIMITATIONS.md` — Complete confirmatory vs. secondary claim ledger across both model families, exact single-item binomial fragility table for Mistral's secondary `32/439` false-positive rate increase, all nine disclosed study limitations (explicitly separating AI-conducted stratified audits from pending human adjudication), paired DeLong (1988) cross-checks, and the post-hoc sensitivity / exploratory target-trained `C2` refit ledger.
3. `blind_operational_adjudication_sheet.md` & `blind_operational_adjudication_sheet.csv` — Strictly blinded `120`-item human adjudication bundle covering all `35` Mistral `C2` false positives (`32` primary cluster + `3` cluster siblings), `35` flagged `C2` true positives, `20` near-threshold unflagged `C2` controls, and `30` `C0` comparison controls, shuffled deterministically with condition, model identity, detector score, and decision status masked. (The sealed keymap and sensitivity calculations remain separated outside this reviewer sheet to prevent adjudication bias.)
