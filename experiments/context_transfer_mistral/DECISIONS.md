# Mistral Replication Decision Log

Append-only engineering and experimental decisions for `experiments/context_transfer_mistral/`. Never modifies `experiments/context_transfer/DECISIONS.md` or Qwen confirmatory outcomes.

## MIST-001 (2026-12-16): Cross-Model Partition & Context Construction
- Hold TriviaQA entity-cluster partitions (`smoke=32`, `train=800`, `dev=200`, `cal=600`, `test=1,000`) identical to `experiments/context_transfer/` so the backbone shift isolates model family.
- Slice Qwen's assigned `C2` WikiText articles contiguously to `[973, 1,075]` Mistral SentencePiece tokens (`median=1,030`, min char overlap `81.5%`, `0` new literal/alias leaks, MiniLM alias cosine `<= 0.20`). Explicit limitation logged: passages are tokenizer-matched contiguous prefixes rather than byte-identical strings (`~13%` SentencePiece density difference).

## MIST-002 (2026-12-16): Pre-Production Compute Dtype Lock (`float16`)
- Measured Kaggle `Tesla T4` (`SM 7.5`) `bfloat16` smoke latency was `45.630s/C2` (`25.32h` projected > `14.23h` quota).
- Verified 16-pair `smoke_fp16` (`bnb_4bit_compute_dtype=torch.float16`, residual/norms `torch.bfloat16`): `10.9x` `C2` speedup (`4.184s/C2`, `1.262s/C0`), `max_rel_L2=0.0` equivalence, `cos >= 0.999736` vs BF16, `max |h|=8.44`, `0` non-finite arrays, bringing the full `4,200`-slot workload to `~2.97h` within the `14.15h` live quota.
- Locked `dtype: float16` in `configs/experiment_mistral.yaml` (`config_hash`: `de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70`) prior to `source`, `calibration`, or `test` execution.

## MIST-003 (2026-12-16): Retain `max_new_tokens=24` & Deterministic Rubric with Truncation/Verbosity Audit
- Observed Mistral generates more verbose sentence answers (`~12–16` tokens, `24/64` smoke truncations, `19/64` strict-vs-primary word-length disagreements, `1/64` refusal) than Qwen.
- Retain `max_new_tokens=24` and the frozen grading rubric so primary cross-model contrasts hold decoding budget and grading rules fixed; quantify truncation-induced and verbosity-induced errors explicitly via outcome-category breakdown, strict/lenient sensitivity, and blinded adjudication audits.
