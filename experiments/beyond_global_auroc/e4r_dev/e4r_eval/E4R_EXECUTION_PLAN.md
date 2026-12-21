# E4-R Evaluation & Execution Plan (Phase 4 & Phase 5)

This package (`experiments/beyond_global_auroc/e4r_dev/e4r_eval/`) implements the complete pre-registered E4-R candidate-selection evaluation pipeline so GPU execution on Kaggle (or any CUDA host) can run cleanly without touching historical `test`, protected records, or `B4`.

## Architecture

1. **Shared Retrieval & Leakage-Free Prompts (`prompts.py`)**
   - Uses Phase 3B/3C deterministic BM25 (`k1 = 1.2`, `b = 0.75`, top-50 -> exact+near deduplication -> up to 4 candidates `P1..P4`) on original question text only.
   - Builds identical user prompt wrappers across backbones (`C0`: `Question: {q}`, `P1..P4`: `Background reading (may be unrelated to the question): ...`).
   - Enforces recursive forbidden-key leakage checks (`FORBIDDEN_INPUT_KEYS`, `FORBIDDEN_KEY_SUBSTRINGS`).

2. **Prefill Frozen-Probe & Uncertainty Scoring (`scoring.py`)**
   - Cryptographically verifies the frozen `last_token` probe against reconciled SHA-256 digests (`L26` `Qwen/Qwen2.5-7B-Instruct` and `L19` `mistralai/Mistral-7B-Instruct-v0.3`).
   - Captures hidden states AND exact first-token probabilities in one trunk forward pass to compute `probe_logit`, `probe_prob`, `first_token_entropy` (nats), and `first_token_prob_margin` (`p_(1) - p_(2)`).
   - Generates deterministically (`do_sample=False`) up to `max_new_tokens=128` while simultaneously deriving exact `cap=24` prefix outputs and verifying `cap=24` vs `cap=128` prefix equivalence on smoke runs.

3. **Bound Post-Grading Endpoints & Uncertainty (`metrics_e4r.py`)**
   - Enforces 1-to-1 `CandidateScoreRecord` identity binding before touching labels (`verify_candidate_score_binding`).
   - Reports all 7 comparators (`retrieval_rank_one`, `uniform_passage`, `frozen_probe`, `min_first_token_entropy`, `max_first_token_prob_margin`, `no_context`, and post-grading hindsight `oracle_min_failure`).
   - Computes primary endpoint $\Delta = \operatorname{mean}(B - F)$, opportunity $H_B = \operatorname{mean}(B - \min_j y_j)$, $G = \operatorname{mean}(U - F)$, $H = \operatorname{mean}(U - \min_j y_j)$, unclipped $\eta = G / H$, within-question $W$ + permutation $p$, and entity-cluster SE / bootstrap 95% CI / sign-flip $p$-value.

4. **Blind Dual-Grader + Adjudicator Workflow (`blind_grading.py`)**
   - Produces two separately shuffled grading packets (`grader_a`, `grader_b`) stripped of condition, candidate rank, BM25 score, probe score, entropy, margin, and model ID.
   - Merges independent grader responses, computes raw agreement and Cohen's $\kappa$, and emits a third blinded adjudicator packet strictly for disagreed slots.

5. **Private Kaggle Bundle Builder (`kaggle_bundle.py`)**
   - Builds isolated `.tar.xz` bundles + standalone scripts for `qwen` and `mistral` (`smoke` / `dev`) with zero gold answers/aliases, runtime `.safetensors` shard SHA-256 verification, and prompt-SHA verification.

## Execution Prerequisites Before GPU Launch

1. Obtain custodian sign-off on independent eligibility certification and select the disambiguated `8`-question smoke / `64`-question dev entity cohorts outside `B4` and historical splits.
2. Wait for Kaggle GPU quota refresh (observed `0.00h` remaining until `2026-12-26T00:00:00Z`) or attach another verified CUDA GPU environment.
3. Run 8-question (`40`-slot/backbone) smoke verification first (inspecting shard hashes, runtime dtype, prefix-cap parity, checkpoint resumption, and blind grading round-trip), then 64-question (`320`-slot/backbone) dev.
