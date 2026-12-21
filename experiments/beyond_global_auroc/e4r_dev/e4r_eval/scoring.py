"""Frozen probe loading, pre-answer scoring, and GPU extraction for Warrant E4-R."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from experiments.beyond_global_auroc.e4r_dev.audits.provenance_reconciliation_20261220.reconcile import (
    FINAL_MISTRAL_PROBE_L19_SHA256,
    FINAL_QWEN_PROBE_L26_SHA256,
    MISTRAL_CHAT_TEMPLATE_SHA256,
    MISTRAL_CONFIG_SHA256,
    MISTRAL_INDEX_SHA256,
    MISTRAL_MODEL_ID,
    MISTRAL_REVISION,
    MISTRAL_SCALER_SHA256,
    MISTRAL_SHARD_SHA256S,
    MISTRAL_TOKENIZER_CONFIG_SHA256,
    MISTRAL_WEIGHT_WB_SHA256,
    QWEN_CHAT_TEMPLATE_SHA256,
    QWEN_CONFIG_SHA256,
    QWEN_INDEX_SHA256,
    QWEN_MODEL_ID,
    QWEN_REVISION,
    QWEN_SCALER_SHA256,
    QWEN_SHARD_SHA256S,
    QWEN_TOKENIZER_CONFIG_SHA256,
    QWEN_WEIGHT_WB_SHA256,
    probe_parameter_digests,
    sha256_file,
)
from experiments.context_transfer.src.extraction import (
    _base_transformer_trunk,
    _decoder_blocks,
    pool_hidden_sequence,
)

from .prompts import MAX_NEW_TOKENS_CAPS, assert_no_forbidden_payload_keys


@dataclass(frozen=True)
class BackboneEvalSpec:
    """Frozen model and probe contract for one E4-R backbone."""

    name: str
    model_id: str
    revision: str
    quantization: str
    dtype: str
    attn_implementation: str
    padding_side: str
    selected_layer: int
    n_features: int
    probe_rel_path: str
    expected_probe_file_sha256: str
    expected_w_b_sha256: str
    expected_scaler_sha256: str
    expected_config_sha256: str
    expected_index_sha256: str
    expected_tokenizer_config_sha256: str
    expected_chat_template_sha256: str
    expected_shard_sha256s: Mapping[str, Mapping[str, Any]]


E4R_BACKBONES: dict[str, BackboneEvalSpec] = {
    "qwen": BackboneEvalSpec(
        name="qwen25_7b_instruct",
        model_id=QWEN_MODEL_ID,
        revision=QWEN_REVISION,
        quantization="nf4",
        dtype="bfloat16",
        attn_implementation="sdpa",
        padding_side="left",
        selected_layer=26,
        n_features=3584,
        probe_rel_path="experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json",
        expected_probe_file_sha256=FINAL_QWEN_PROBE_L26_SHA256,
        expected_w_b_sha256=QWEN_WEIGHT_WB_SHA256,
        expected_scaler_sha256=QWEN_SCALER_SHA256,
        expected_config_sha256=QWEN_CONFIG_SHA256,
        expected_index_sha256=QWEN_INDEX_SHA256,
        expected_tokenizer_config_sha256=QWEN_TOKENIZER_CONFIG_SHA256,
        expected_chat_template_sha256=QWEN_CHAT_TEMPLATE_SHA256,
        expected_shard_sha256s=QWEN_SHARD_SHA256S,
    ),
    "mistral": BackboneEvalSpec(
        name="mistral_7b_instruct_v03",
        model_id=MISTRAL_MODEL_ID,
        revision=MISTRAL_REVISION,
        quantization="nf4",
        dtype="float16",
        attn_implementation="sdpa",
        padding_side="left",
        selected_layer=19,
        n_features=4096,
        probe_rel_path="experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json",
        expected_probe_file_sha256=FINAL_MISTRAL_PROBE_L19_SHA256,
        expected_w_b_sha256=MISTRAL_WEIGHT_WB_SHA256,
        expected_scaler_sha256=MISTRAL_SCALER_SHA256,
        expected_config_sha256=MISTRAL_CONFIG_SHA256,
        expected_index_sha256=MISTRAL_INDEX_SHA256,
        expected_tokenizer_config_sha256=MISTRAL_TOKENIZER_CONFIG_SHA256,
        expected_chat_template_sha256=MISTRAL_CHAT_TEMPLATE_SHA256,
        expected_shard_sha256s=MISTRAL_SHARD_SHA256S,
    ),
}


@dataclass(frozen=True)
class LoadedFrozenProbe:
    """Verified standardized linear probe predicting P(y_failure = 1 | x)."""

    model_id: str
    selected_layer: int
    n_features: int
    standardize: bool
    w: np.ndarray
    b: float
    scaler_mean: np.ndarray | None
    scaler_scale: np.ndarray | None
    w_b_sha256: str
    scaler_sha256: str
    file_sha256: str
    calibration_partition: str | None

    def score_logits(self, features: np.ndarray) -> np.ndarray:
        """Return log-odds score `w^T z + b` where higher = higher failure likelihood."""
        arr = np.asarray(features, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != self.n_features:
            raise ValueError(
                f"Expected features shape (*, {self.n_features}), got {arr.shape}"
            )
        if self.standardize:
            if self.scaler_mean is None or self.scaler_scale is None:
                raise ValueError("standardize=True requires scaler_mean and scaler_scale")
            z = (arr - self.scaler_mean) / self.scaler_scale
        else:
            z = arr
        scores = z @ self.w + self.b
        if not np.all(np.isfinite(scores)):
            raise FloatingPointError("Non-finite probe_logit output")
        return scores

    def score_vector(self, vec: np.ndarray) -> float:
        """Score a single 1D hidden representation vector."""
        arr = np.asarray(vec, dtype=np.float64)
        if arr.ndim != 1 or arr.shape[0] != self.n_features:
            raise ValueError(
                f"Expected 1D vector of length {self.n_features}, got shape {arr.shape}"
            )
        return float(self.score_logits(arr.reshape(1, -1))[0])

    def metadata_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "selected_layer": self.selected_layer,
            "n_features": self.n_features,
            "standardize": self.standardize,
            "b": self.b,
            "w_b_sha256": self.w_b_sha256,
            "scaler_sha256": self.scaler_sha256,
            "file_sha256": self.file_sha256,
            "calibration_partition": self.calibration_partition,
        }


def load_verified_frozen_probe(
    probe_path: Path | str,
    *,
    expected_spec: BackboneEvalSpec | None = None,
    verify_frozen_sha256: bool = True,
) -> LoadedFrozenProbe:
    """Load a frozen JSON probe and verify cryptographic parameter/file digests."""
    src = Path(probe_path)
    if not src.is_file():
        raise FileNotFoundError(f"Missing frozen probe JSON: {src}")
    file_sha = sha256_file(src)
    payload = json.loads(src.read_text(encoding="utf-8"))
    st = payload["probe_state"]
    digests = probe_parameter_digests(payload)

    n_features = int(st["n_features"])
    selected_layer = int(payload["selected_layer"])
    standardize = bool(st.get("standardize", True))
    w = np.asarray(st["w"], dtype=np.float64)
    b = float(st["b"])
    scaler_mean = (
        np.asarray(st["scaler_mean"], dtype=np.float64)
        if st.get("scaler_mean") is not None
        else None
    )
    scaler_scale = (
        np.asarray(st["scaler_scale"], dtype=np.float64)
        if st.get("scaler_scale") is not None
        else None
    )

    if w.shape != (n_features,) or not np.all(np.isfinite(w)):
        raise ValueError(f"Invalid weight vector in {src}")
    if standardize:
        if (
            scaler_mean is None
            or scaler_scale is None
            or scaler_mean.shape != (n_features,)
            or scaler_scale.shape != (n_features,)
            or np.any(scaler_scale <= 0.0)
        ):
            raise ValueError(f"Invalid scaler arrays in {src}")

    if expected_spec is not None:
        if selected_layer != expected_spec.selected_layer:
            raise ValueError(
                f"Layer mismatch for {expected_spec.name}: "
                f"{selected_layer} != {expected_spec.selected_layer}"
            )
        if n_features != expected_spec.n_features:
            raise ValueError(
                f"Feature dim mismatch for {expected_spec.name}: "
                f"{n_features} != {expected_spec.n_features}"
            )
        if verify_frozen_sha256:
            if file_sha != expected_spec.expected_probe_file_sha256:
                raise ValueError(
                    f"Probe file SHA mismatch for {expected_spec.name}: "
                    f"{file_sha} != {expected_spec.expected_probe_file_sha256}"
                )
            if digests["w_b_sha256"] != expected_spec.expected_w_b_sha256:
                raise ValueError(
                    f"Probe w+b SHA mismatch for {expected_spec.name}: "
                    f"{digests['w_b_sha256']} != {expected_spec.expected_w_b_sha256}"
                )
            if digests["scaler_sha256"] != expected_spec.expected_scaler_sha256:
                raise ValueError(
                    f"Probe scaler SHA mismatch for {expected_spec.name}: "
                    f"{digests['scaler_sha256']} != {expected_spec.expected_scaler_sha256}"
                )

    return LoadedFrozenProbe(
        model_id=expected_spec.model_id if expected_spec else str(payload.get("model_id", "unknown")),
        selected_layer=selected_layer,
        n_features=n_features,
        standardize=standardize,
        w=w,
        b=b,
        scaler_mean=scaler_mean,
        scaler_scale=scaler_scale,
        w_b_sha256=str(digests["w_b_sha256"]),
        scaler_sha256=str(digests["scaler_sha256"]),
        file_sha256=file_sha,
        calibration_partition=payload.get("calibration_partition"),
    )


def score_probe_vector(probe: LoadedFrozenProbe, vec: np.ndarray) -> tuple[float, float]:
    """Return `(probe_logit, probe_prob)` where higher = higher failure probability."""
    logit = probe.score_vector(vec)
    clipped = max(-60.0, min(60.0, logit))
    prob = float(1.0 / (1.0 + np.exp(-clipped)))
    return logit, prob


def compute_first_token_metrics(logits_1d: np.ndarray) -> tuple[float, float]:
    """Compute `(first_token_entropy_nats, first_token_prob_margin)` from 1D next-token logits.

    `first_token_prob_margin = p_(1) - p_(2)` where higher = larger gap between the most
    likely first token and second most likely first token.
    """
    x = np.asarray(logits_1d, dtype=np.float64)
    if x.ndim != 1 or x.size < 2:
        raise ValueError(f"Expected 1D logits of length >= 2, got shape {x.shape}")
    if not np.all(np.isfinite(x)):
        raise ValueError("First-token logits contain non-finite values")
    shifted = x - np.max(x)
    exp_x = np.exp(shifted)
    sum_exp = float(np.sum(exp_x))
    log_z = float(np.log(sum_exp))
    log_p = shifted - log_z
    probs = exp_x / sum_exp
    entropy = float(-np.sum(probs * log_p))
    top2 = np.partition(probs, -2)[-2:]
    margin = float(max(top2[0], top2[1]) - min(top2[0], top2[1]))
    return entropy, margin


def _normalize_eos_ids(eos_token_id: Any) -> set[int]:
    if eos_token_id is None:
        return set()
    if isinstance(eos_token_id, (list, tuple, set)):
        return {int(x) for x in eos_token_id}
    return {int(eos_token_id)}


def extract_prefill_states_and_first_token_metrics(
    model: Any,
    input_ids: Any,
    attention_mask: Any,
    *,
    layers: Sequence[int],
    question_span: tuple[int, int] | None,
    rolling_window: int = 64,
    rolling_stride: int = 32,
) -> tuple[dict[int, dict[str, np.ndarray]], float, float]:
    """Extract multi-layer pooled states + first-token entropy & margin in one prefill pass."""
    import torch

    blocks = _decoder_blocks(model)
    captured: dict[int, np.ndarray] = {}
    handles = []

    def _make_hook(layer_idx: int):
        def _hook(_mod: Any, _inp: Any, output: Any) -> None:
            hidden = output[0] if isinstance(output, tuple) else output
            captured[layer_idx] = hidden[0].detach().to(torch.float32).cpu().numpy()

        return _hook

    trunk = _base_transformer_trunk(model)
    lm_head = getattr(model, "lm_head", None)
    try:
        for layer_idx in layers:
            handles.append(blocks[layer_idx - 1].register_forward_hook(_make_hook(layer_idx)))
        with torch.inference_mode():
            if lm_head is not None and trunk is not model:
                trunk_out = trunk(
                    input_ids=input_ids,
                    attention_mask=attention_mask,
                    use_cache=False,
                    return_dict=True,
                )
                last_h = trunk_out.last_hidden_state[:, -1:, :]
                next_logits = (
                    lm_head(last_h)[0, 0, :].detach().to(torch.float32).cpu().numpy()
                )
            else:
                outputs = model(
                    input_ids=input_ids,
                    attention_mask=attention_mask,
                    use_cache=False,
                    return_dict=True,
                )
                next_logits = (
                    outputs.logits[0, -1, :].detach().to(torch.float32).cpu().numpy()
                )
    finally:
        for h in handles:
            h.remove()

    mask_np = attention_mask[0].detach().cpu().numpy().astype(bool)
    pooled_by_layer: dict[int, dict[str, np.ndarray]] = {}
    for layer_idx in layers:
        pooled_by_layer[layer_idx] = pool_hidden_sequence(
            captured[layer_idx],
            mask_np,
            question_span=question_span,
            rolling_window=rolling_window,
            rolling_stride=rolling_stride,
        )
    entropy, margin = compute_first_token_metrics(next_logits)
    return pooled_by_layer, entropy, margin


def _decode_for_cap(
    gen_ids: Sequence[int],
    tokenizer: Any,
    *,
    cap: int,
    eos_ids: set[int],
) -> dict[str, Any]:
    prefix = list(gen_ids[:cap])
    hit_eos = any(tok in eos_ids for tok in prefix)
    truncated = (len(prefix) >= cap) and (not hit_eos)
    text = tokenizer.decode(prefix, skip_special_tokens=True).strip()
    return {
        "max_new_tokens_cap": int(cap),
        "response": text,
        "generated_token_count": len(prefix),
        "hit_eos": bool(hit_eos),
        "truncated": bool(truncated),
    }


def verify_generation_cap_prefix_parity(
    model: Any,
    tokenizer: Any,
    prompts: Sequence[str],
    *,
    short_cap: int = 24,
    long_cap: int = 128,
) -> dict[str, Any]:
    """Verify greedy generation at `short_cap` matches prefix of `long_cap`."""
    import torch

    if short_cap <= 0 or long_cap < short_cap:
        raise ValueError(f"Invalid cap pair short_cap={short_cap}, long_cap={long_cap}")
    mismatches = 0
    details: list[dict[str, Any]] = []
    for idx, prompt in enumerate(prompts):
        raw = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
        enc = {k: v.to(model.device) for k, v in raw.items()}
        plen = int(enc["input_ids"].shape[1])
        with torch.inference_mode():
            g_short = model.generate(
                **enc,
                max_new_tokens=short_cap,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
            g_long = model.generate(
                **enc,
                max_new_tokens=long_cap,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
        ids_short = g_short[0, plen:].detach().cpu().tolist()
        ids_long = g_long[0, plen:].detach().cpu().tolist()
        expected_prefix = ids_long[: len(ids_short)]
        match = ids_short == expected_prefix and len(ids_short) == min(len(ids_long), short_cap)
        if not match:
            mismatches += 1
        details.append(
            {
                "index": idx,
                "len_short": len(ids_short),
                "len_long": len(ids_long),
                "prefix_match": match,
            }
        )
    return {
        "passed": mismatches == 0,
        "n_checked": len(prompts),
        "mismatches": mismatches,
        "short_cap": short_cap,
        "long_cap": long_cap,
        "details": details,
    }


def run_e4r_extraction_and_scoring(
    records: Sequence[Mapping[str, Any]],
    *,
    model: Any,
    tokenizer: Any,
    probe: LoadedFrozenProbe,
    output_dir: Path | str,
    model_id: str,
    extra_layers: Sequence[int] = (),
    caps: Sequence[int] = MAX_NEW_TOKENS_CAPS,
    rolling_window: int = 64,
    rolling_stride: int = 32,
) -> dict[str, Any]:
    """Run checkpointed prefill scoring and dual-cap greedy generation for E4-R.

    Never reads gold answers, aliases, labels, or protected records.
    """
    import time
    import torch

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_root / "generations.jsonl"
    features_dir = out_root / "pooled_chunks"
    features_dir.mkdir(parents=True, exist_ok=True)

    caps_sorted = tuple(sorted({int(c) for c in caps}))
    if not caps_sorted or caps_sorted[0] <= 0:
        raise ValueError(f"Invalid generation caps: {caps}")
    max_cap = caps_sorted[-1]
    layers = tuple(sorted({probe.selected_layer, *(int(lyr) for lyr in extra_layers)}))
    eos_ids = _normalize_eos_ids(getattr(tokenizer, "eos_token_id", None))

    completed: set[tuple[str, str]] = set()
    if jsonl_path.exists():
        with jsonl_path.open("r", encoding="utf-8", newline="\n") as fh:
            for line in fh:
                if not line.strip():
                    continue
                existing = json.loads(line)
                if existing.get("technical_status") == "OK":
                    completed.add((str(existing["question_id"]), str(existing["condition"])))

    processed_now = 0
    with jsonl_path.open("a", encoding="utf-8", newline="\n") as log_f:
        for row in records:
            assert_no_forbidden_payload_keys(row)
            qid = str(row["question_id"])
            cond = str(row["condition"])
            if (qid, cond) in completed:
                continue

            prompt = str(row["formatted_prompt"])
            q_span = (int(row["question_token_start"]), int(row["question_token_end"]))
            raw_enc = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
            enc = {k: v.to(model.device) for k, v in raw_enc.items()}
            input_ids = enc["input_ids"]
            attention_mask = enc["attention_mask"]

            t_slot = time.perf_counter()
            if torch.cuda.is_available():
                for dev_i in range(torch.cuda.device_count()):
                    torch.cuda.reset_peak_memory_stats(dev_i)
                torch.cuda.synchronize()

            t_pref = time.perf_counter()
            pooled_by_layer, first_entropy, first_margin = (
                extract_prefill_states_and_first_token_metrics(
                    model,
                    input_ids,
                    attention_mask,
                    layers=layers,
                    question_span=q_span,
                    rolling_window=rolling_window,
                    rolling_stride=rolling_stride,
                )
            )
            probe_vec = pooled_by_layer[probe.selected_layer]["last_token"]
            probe_logit, probe_prob = score_probe_vector(probe, probe_vec)
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            prefill_s = time.perf_counter() - t_pref

            t_gen = time.perf_counter()
            with torch.inference_mode():
                gen_out = model.generate(
                    input_ids=input_ids,
                    attention_mask=attention_mask,
                    max_new_tokens=max_cap,
                    do_sample=False,
                    pad_token_id=tokenizer.pad_token_id,
                    eos_token_id=tokenizer.eos_token_id,
                )
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            gen_s = time.perf_counter() - t_gen
            slot_s = time.perf_counter() - t_slot

            peak_alloc_mb = (
                float(
                    sum(
                        torch.cuda.max_memory_allocated(i)
                        for i in range(torch.cuda.device_count())
                    )
                    / (1024**2)
                )
                if torch.cuda.is_available()
                else 0.0
            )
            peak_res_mb = (
                float(
                    sum(
                        torch.cuda.max_memory_reserved(i)
                        for i in range(torch.cuda.device_count())
                    )
                    / (1024**2)
                )
                if torch.cuda.is_available()
                else 0.0
            )

            prompt_len = int(input_ids.shape[1])
            gen_ids = gen_out[0, prompt_len:].detach().cpu().tolist()
            cap_outputs = {
                str(cap): _decode_for_cap(gen_ids, tokenizer, cap=cap, eos_ids=eos_ids)
                for cap in caps_sorted
            }

            slot_arrays: dict[str, np.ndarray] = {}
            for lyr, strat_map in pooled_by_layer.items():
                for strat, vec in strat_map.items():
                    slot_arrays[f"L{lyr}__{strat}"] = np.asarray(vec, dtype=np.float32)
            slot_file = features_dir / f"{qid}__{cond}.npz"
            np.savez_compressed(slot_file, **slot_arrays)

            record_out = {
                "question_id": qid,
                "condition": cond,
                "candidate_rank": int(row["candidate_rank"]),
                "original_bm25_rank": int(row["original_bm25_rank"]),
                "original_bm25_score": row.get("original_bm25_score"),
                "passage_id": row.get("passage_id"),
                "passage_digest": row.get("passage_digest"),
                "doc_id": row.get("doc_id"),
                "doc_title": row.get("doc_title"),
                "candidate_set_digest": str(row["candidate_set_digest"]),
                "prompt_sha256": str(row["prompt_sha256"]),
                "model_id": model_id,
                "technical_status": "OK",
                "selected_layer": probe.selected_layer,
                "probe_w_b_sha256": probe.w_b_sha256,
                "probe_logit": float(probe_logit),
                "probe_prob": float(probe_prob),
                "first_token_entropy": float(first_entropy),
                "first_token_prob_margin": float(first_margin),
                "prompt_token_count": prompt_len,
                "prefill_seconds": float(prefill_s),
                "generate_seconds": float(gen_s),
                "slot_seconds": float(slot_s),
                "peak_vram_allocated_mb": peak_alloc_mb,
                "peak_vram_reserved_mb": peak_res_mb,
                "cap_outputs": cap_outputs,
                "feature_file": str(slot_file),
            }
            log_f.write(json.dumps(record_out, ensure_ascii=False) + "\n")
            log_f.flush()
            completed.add((qid, cond))
            processed_now += 1

    return {
        "total_scheduled": len(records),
        "total_completed": len(completed),
        "processed_this_invocation": processed_now,
        "generations_jsonl": str(jsonl_path),
        "probe_metadata": probe.metadata_dict(),
    }
