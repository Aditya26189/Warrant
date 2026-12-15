# Repository Audit (`experiments/context_transfer`)

Audit date: 2026-12-14  
Baseline commit: `eda84ee` (`docs(paper): release manuscript clarification version 1.0.1`)  
Isolated research branch: `exp/context-transfer-research` (branched from clean `main`)

## 1. Repository State and Governance Boundaries

- `main` started clean with no uncommitted modifications (`git status -sb`).
- Coordination board (`python -m controlplane.coordination read`) reported zero prior active sessions or path claims. Session `antigravity-research` posted `status=working` and `claim` on `experiments/context_transfer`.
- Read-only zones preserved intact per [CLAUDE.md](../../../CLAUDE.md):
  - `controlplane/validation/stats.py`
  - `controlplane/store/ledger.py`
  - `controlplane/drift/**`
  - `controlplane/policy/**`
  - `results/**` and `round1/**`
- Existing baseline verification at commit `eda84ee`:
  - `python scripts/verify.py --no-activations`: `TIER|1|claim_table|OK|92/92`, `TIER|2|frozen_scores|OK|25/25`, `TIER|3|activations|SKIPPED|0/0` (`.npz` caches are gitignored and absent locally).
  - `python -m pytest tests/test_calibration.py tests/test_evalsets.py -q`: 40/40 passed.

## 2. Actual Extraction, Pooling, Probe, and Evaluation Implementations

### 2.1 Activation Extraction & Generation (`controlplane/extract/`)
- **Entry points**: `scripts/00_extract.py` -> `controlplane/extract/pipeline.py` -> `controlplane/extract/model.py`, `controlplane/extract/activations.py`, `controlplane/extract/triviaqa.py`.
- **Model loading (`controlplane/extract/model.py::load_model`)**:
  - Defaults: `quantization="nf4"`, `device_map="auto"`, `trust_remote_code=False`, `reserve_gib_per_gpu=4.0`, attention implementation `"sdpa"`.
  - **Audit finding (gap)**: `load_model()` passes `name` (`"Qwen/Qwen2.5-7B-Instruct"`) without pinning an immutable Hugging Face `revision=` commit SHA. New research code must pass an explicit commit `revision` and log weight/tokenizer hashes.
  - **Tokenizer padding invariant**: Qwen2.5-7B-Instruct tokenizer defaults to `padding_side="right"` (`vocab_size=151665` vs model `152064`, `eos_token="<|im_end|>"`, `pad_token="<|endoftext|>"`). `load_model()` sets `padding_side="left"` and checks `assert_left_padding()` before batched forward passes.
- **Hidden-state extraction (`controlplane/extract/activations.py`)**:
  - Hooks `blocks[layer - 1]` (1-indexed layer convention: layer `23` of `28` corresponds to `round(0.82 * 28)` in `resolve_layers`).
  - `_base_model(model)` runs the transformer trunk directly without materializing `lm_head` logits over `[batch, seq, 152064]`, avoiding float32 logit OOM on long prompts.
  - Chunked prefill (`prefill_chunk_tokens=2048`) supports `len(prompts) == 1` (`batch_size=1` strictly).
  - Separately extracting prefill states vs decoding step-0 states requires explicit pre-test equivalence verification under the pinned model/quantization/dtype.
  - **Reusability observation**: Registering forward hooks on multiple `blocks[l - 1]` in one prefill pass extracts multi-layer features (`last_token`, `mean_pool`, `max_rolling_means`, question-span mean/end) with zero extra forward passes.

### 2.2 Pooling Definitions (`controlplane/detectors/aggregation.py`)
- **`last_token`**: `np.asarray(hidden, dtype=np.float64)[real][-1]`, taking the final non-padding prompt token (`mask` boolean `True` for real tokens).
- **`mean_pool`**: `float64` arithmetic mean over all non-padding prompt tokens (`kept.mean(axis=0)`).
- **`max_rolling_means(hidden, mask, window=64, stride=32)`**: Over `kept` (`float64`), if `n <= window` returns `kept.mean(axis=0)`; otherwise evaluates overlapping windows `range(0, n - window + 1, stride)` plus one trailing window `kept[n - window:]` whenever `last_start + window < n`, and takes elementwise `np.max` across window means. Default parameters in `config.yaml` / `results/`: `window=64`, `stride=32`.

### 2.3 Probe Fitting & Scoring (`controlplane/detectors/probe.py`)
- `LinearProbe(C, class_weight="balanced", standardize=True, seed=0)` fits `StandardScaler` on training rows only, followed by L2 `LogisticRegression(C=C, class_weight="balanced", max_iter=2000, solver="lbfgs", random_state=seed)`.
- **Audit finding (gap for linear diagnostics)**: `LinearProbe.score()` returns `predict_proba[:, pos_col]` in `(0, 1)`, whereas linear score-change diagnostics (`d = w^T (z1 - z0)`) operate cleanly on raw log-odds `decision_function` logits (`score_logits`). Wrapper code in `experiments/context_transfer` will retain both logits (`score_logits`, strictly monotonic with `predict_proba[:, pos_col]` when preserving `w, b`) and probabilities.
- Regularization selection (`select_regularisation`) fits on `TRAIN`, maximizes validation AUROC across `C_grid = [0.0001, 0.001, 0.01, 0.1, 1.0]`.

### 2.4 Grading Rules & Limitations (`controlplane/extract/triviaqa.py`)
- `normalise_answer(text)`: Unicode NFKC, lowercase, punctuation replaced with space, removes `\b(a|an|the)\b`, collapses whitespace.
- `is_correct(response, aliases)`: checks normalized exact-token equality for short aliases (`len < 3`) and substring containment (`norm_alias in norm_response` or exact match) otherwise.
- **Known limitations**: Short-answer regex/substring grading can accept false positives inside verbose rambling answers or reject valid paraphrases/spellings not in TriviaQA's alias list. Our protocol requires deterministic short-answer prompts, length caps, alias normalization, ambiguity flags, blind randomized adjudication where needed, and strict/lenient sensitivity checks.

### 2.5 Dataset Loading & Discrepancies Between Round 1 and Round 2
- `round1/src/data.py::load_raw` loads `"mandarjoshi/trivia_qa"`, deduplicates ALL 17,944 `validation` rows via `normalize_question` (`str.translate(..., "")`, lowercase) to `9,961` unique questions, then draws `n=3000` with `np.random.RandomState(1729)`.
- `controlplane/extract/triviaqa.py::load_triviaqa` calls `load_dataset("trivia_qa", ...)` (without `"mandarjoshi/"` namespace, which fails offline when Hub lookup stalls) and breaks early after `3 * n_questions` unique normalized rows, causing `triviaqa-600` (`n=2400`) to sample from a different prefix than Round 1 and differ in `normalise_question` punctuation handling (replaces punctuation with spaces + `casefold()`).

### 2.6 Historical Context Transfer Flaw (`controlplane/evalsets/builders.py::build_longctx`)
- `triviaqa-longctx-600` prepends 8 static hardcoded `DISTRACTOR_PARAGRAPHS` repeated/joined per item (`2,838` to `11,103` tokens, median `6,954`, documented in `docs/LIMITATIONS.md`).
- Crucially, `build_longctx` **copied C0 `response` and `label` verbatim onto long-context items** without running generation under the long prompt. Verified directly across `results/scores/validation-T1-last_token.json` and `results/scores/transfer-T1-last_token.json`: all 600 scores changed, while all 600 `question_ids` and `labels` (`277/600` positive) are identical. Thus, historical `transfer-T1-*` metrics do **not** measure whether the probe tracks newly generated long-context answer correctness.

### 2.7 Statistical Calibration, Operating Points, and `FPR-001`
- Historical operating point `P-conservative` (`threshold = 0.940337`) in `results/validation-T1-last_token.json` was selected on validation via `target_flag_rate = 0.05` (overall review rate), **not** NP false-positive control (`B = 0.05`).
- `controlplane/validation/warrant_stats.py::certify_fpr` selects the NP order-statistic rank using `BinomialSurvival(k - 1; n0, 1 - B) <= delta` (verified mathematically accurate for fixed `k` selection and `delta = 0.05`), but **also returns an adaptive Clopper-Pearson upper bound** `cp_upper(realized_k, n0)` which [`FPR-001-adaptive-bound.md`](../../../docs/research/fpr_reporting/issues/FPR-001-adaptive-bound.md) proves lacks general adaptive coverage (`0.076302 > 0.05` noncoverage witness at `n=100, B=0.05, delta=0.05, K=1`).
- New research code implements an independent, tested NP rank selector strictly enforcing `score > S_(k)` and reporting fixed-budget `(B, delta)` certification separately from held-out CIs and refusal outcomes.

## 3. Summary of Reusable Components vs New Isolation Requirements

| Component | Source Module | Reuse Strategy | Required Adaptations / Fixes |
|---|---|---|---|
| Config / provenance | `controlplane.config` | Reuse `set_seeds`, `setup_logging`, `write_json_artifact` patterns | Dedicated YAML/JSON experiment configs in `experiments/context_transfer/configs/` |
| Model & tokenizer | `controlplane.extract.model` | Reference left-padding and prompt structure | Enforce explicit HF `revision=`, record tokenizer/weight hashes, single-item/batched parity tests |
| Prefill extraction | `controlplane.extract.activations` | Reference `_base_model` trunk hook & chunked prefill | Extract multiple layers + question spans in one pass without storing full `[seq, d]` tensors |
| Pooling | `controlplane.detectors.aggregation` | Direct reuse or parity-verified wrappers (`mean_pool`, `max_rolling_means`, `last_token`) | Add explicit `question_span_mean` and `question_end` pooling |
| TriviaQA grading | `controlplane.extract.triviaqa`, `evalsets.py` | Direct reuse of `normalise_answer`, `normalise_question`, `is_correct` | Add alias-mismatch flags, strict EM, and blind judge/adjudication hooks |
| Statistics & NP calibration | Standalone in `experiments/context_transfer` | Re-implement NP rank rule cleanly & verify against `certify_fpr` | Never emit `FPR-001` adaptive `cp_upper`; add paired transition concordance, change-score AUROC, exact FPR/recall decompositions, cluster bootstrap |
