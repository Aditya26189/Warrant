# Paired Context-Transfer Probing Research (`experiments/context_transfer`)

Isolated research extension to Warrant investigating:

> *Do Pre-Generation Error Probes Track Answer-Correctness Changes? Paired Context Perturbations and Operating-Point Reliability*

## Architecture Overview

- `configs/`: Pinned YAML experiment specs (`experiment_tierB.yaml`, `experiment_smoke.yaml`).
- `audit/`: Phase 0 repository, historical evidence, data lineage, resource, and blocker audits.
- `manifests/`: Excluded-overlap clean TriviaQA splits and deterministic leakage-screened context banks (`test` held sealed prior to Phase 9 lock).
- `src/`: Library implementations (`config`, `data_lineage`, `context_bank`, `grading`, `extraction`, `probes`, `calibration`, `metrics`, `transitions`, `decomposition`, `recovery`, `power`, `reproducibility`).
- `scripts/`: Thin stage CLI runners (`01_prepare_datasets.py` .. `07_generate_reports.py`).
- `tests/`: Reference, parity, checkpoint/resume, arithmetic verification, and 8 adversarial synthetic fixtures.
- `paper/`: Verified literature bibliography (`references.bib`).

## Reproducible Stage Pipeline

1. **Dataset preparation & historical exclusion**:
   `python experiments/context_transfer/scripts/01_prepare_datasets.py --config experiments/context_transfer/configs/experiment_tierB.yaml`
2. **Context bank construction & leakage check** (requires local Qwen tokenizer + WikiText corpus):
   `python experiments/context_transfer/scripts/02_build_context_bank.py --config experiments/context_transfer/configs/experiment_tierB.yaml`
3. **Activation extraction & greedy generation** (requires CUDA GPU + pinned HF weights):
   `python experiments/context_transfer/scripts/03_extract_and_generate.py --config experiments/context_transfer/configs/experiment_smoke.yaml --partition smoke`
4. **Grading & blind audit queues**:
   `python experiments/context_transfer/scripts/04_grade_answers.py --config ... --partition ...`
5. **Source probe fitting & NP calibration**:
   `python experiments/context_transfer/scripts/05_fit_and_calibrate.py --config ...`
6. **Paired evaluation, transitions, decompositions & recovery**:
   `python experiments/context_transfer/scripts/06_evaluate_and_analyze.py --config ... --eval-partition pilot`
7. **Arithmetic verification, tables & figures**:
   `python experiments/context_transfer/scripts/07_generate_reports.py --config ... --eval-json ...`

## Verification

```powershell
ruff check experiments/context_transfer
python -m pytest experiments/context_transfer/tests -v
```
