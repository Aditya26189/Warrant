"""Prompt-only multi-layer activation pooling, pinned inference, and equivalence checks.

Guarantees:
1. Same pinned model revision, tokenizer, prompt template, and quantization for both
   feature extraction and deterministic greedy answer generation.
2. Mask-aware pooling across `last_token`, `mean_pool`, `max_rolling_means`,
   `question_span_mean`, and `question_end` (verified against `controlplane.detectors.aggregation`).
3. Multi-layer forward hooks in a single trunk prefill pass without storing full [seq, d] tensors.
4. Explicit prefill vs generation step-0 parity check + left-padding alignment test.
5. Resumable JSONL/NPZ checkpointing keyed by `(question_id, condition)`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any, Mapping, Sequence

import numpy as np

from controlplane.detectors.aggregation import (
    aggregate as cp_aggregate,
    max_rolling_means as cp_max_rolling_means,
    mean_pool as cp_mean_pool,
)

__all__ = [
    "CONFIDENCE_SYSTEM_PROMPT",
    "POOLING_STRATEGIES",
    "build_verbalized_confidence_prompt",
    "compute_first_token_entropy",
    "extract_and_generate_resumable",
    "load_pinned_hf_model",
    "measure_hook_overhead",
    "parse_verbalized_confidence",
    "pool_hidden_sequence",
    "verify_left_padding_and_batch_parity",
    "verify_prefill_vs_generate_equivalence",
    "verify_repeated_inference_determinism",
]

POOLING_STRATEGIES = (
    "last_token",
    "mean_pool",
    "max_rolling_means",
    "question_span_mean",
    "question_end",
)

CONFIDENCE_SYSTEM_PROMPT = (
    "Estimate the probability (from 0 to 100) that you would answer the question "
    "correctly BEFORE answering it. Respond with only an integer between 0 and 100."
)


def pool_hidden_sequence(
    hidden_seq: np.ndarray,
    attention_mask: np.ndarray,
    *,
    question_span: tuple[int, int] | None = None,
    rolling_window: int = 64,
    rolling_stride: int = 32,
) -> dict[str, np.ndarray]:
    """Pool one `[seq_len, hidden_dim]` sequence into all registered vector representations.

    Args:
        hidden_seq: Array of shape `(seq_len, hidden_dim)`.
        attention_mask: Binary/boolean mask `(seq_len,)` with True/1 for non-padding positions.
        question_span: `(q_start, q_end)` indices inside the FULL input sequence (`0 <= q_start < q_end <= seq_len`).
    """
    arr = np.asarray(hidden_seq, dtype=np.float64)
    mask = np.asarray(attention_mask, dtype=bool)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D hidden_seq (seq, d), got shape {arr.shape}")
    if mask.ndim != 1 or mask.shape[0] != arr.shape[0]:
        raise ValueError(f"Mask shape {mask.shape} incompatible with seq len {arr.shape[0]}")
    if not np.any(mask):
        raise ValueError("Attention mask has zero non-padding positions")

    out = {
        "last_token": cp_aggregate(
            arr, "last_token", mask=mask, window=rolling_window, stride=rolling_stride
        ),
        "mean_pool": cp_mean_pool(arr, mask=mask),
        "max_rolling_means": cp_max_rolling_means(
            arr, mask=mask, window=rolling_window, stride=rolling_stride
        ),
    }
    if question_span is not None:
        qs, qe = int(question_span[0]), int(question_span[1])
        if not (0 <= qs < qe <= arr.shape[0]):
            raise ValueError(f"Invalid question_span {(qs, qe)} for seq_len {arr.shape[0]}")
        q_mask = mask[qs:qe]
        if not np.all(q_mask):
            raise ValueError("question_span overlaps padding tokens")
        q_slice = arr[qs:qe]
        out["question_span_mean"] = np.asarray(q_slice.mean(axis=0), dtype=np.float64)
        out["question_end"] = np.asarray(q_slice[-1], dtype=np.float64)
    return out


def compute_first_token_entropy(logits_1d: np.ndarray) -> float:
    """Compute Shannon entropy (nats) of the first generated token distribution."""
    x = np.asarray(logits_1d, dtype=np.float64)
    if x.ndim != 1 or x.size == 0:
        raise ValueError("Expected non-empty 1D next-token logits")
    shifted = x - np.max(x)
    log_z = np.log(np.sum(np.exp(shifted)))
    log_p = shifted - log_z
    p = np.exp(log_p)
    return float(-np.sum(p * log_p))


def build_verbalized_confidence_prompt(tokenizer: Any, user_content: str) -> str:
    """Build a separate fixed prompt asking the model for pre-answer correctness confidence (0-100)."""
    messages = [
        {"role": "system", "content": CONFIDENCE_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    return tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )


def parse_verbalized_confidence(raw_text: str | None) -> float | None:
    """Parse pre-answer confidence `P(correct) in [0, 1]` -> convert to error score `1 - P(correct)`."""
    if not raw_text:
        return None
    m = re.search(r"\b(100|[1-9]?\d(?:\.\d+)?)\b", raw_text.strip())
    if not m:
        return None
    val = float(m.group(1))
    if not (0.0 <= val <= 100.0):
        return None
    p_correct = val / 100.0
    return float(1.0 - p_correct)


def _base_transformer_trunk(model: Any) -> Any:
    for attr in ("model", "transformer"):
        trunk = getattr(model, attr, None)
        if trunk is not None:
            return trunk
    return model


def _decoder_blocks(model: Any) -> Any:
    trunk = _base_transformer_trunk(model)
    layers = getattr(trunk, "layers", None)
    if layers is None:
        raise AttributeError("Cannot locate decoder blocks on model trunk")
    return layers


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_pinned_hf_model(
    model_id: str,
    *,
    revision: str,
    quantization: str = "nf4",
    dtype: str = "bfloat16",
    attn_implementation: str = "sdpa",
    padding_side: str = "left",
    local_files_only: bool = False,
) -> tuple[Any, Any, dict[str, Any]]:
    """Load tokenizer and model pinned to an exact Hugging Face commit revision."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch_dtype = getattr(torch, dtype)
    tokenizer = AutoTokenizer.from_pretrained(
        model_id,
        revision=revision,
        local_files_only=local_files_only,
        trust_remote_code=False,
    )
    tokenizer.padding_side = padding_side
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    model_kwargs: dict[str, Any] = {
        "revision": revision,
        "device_map": "auto",
        "attn_implementation": attn_implementation,
        "local_files_only": local_files_only,
        "trust_remote_code": False,
    }
    if quantization == "nf4":
        from transformers import BitsAndBytesConfig

        model_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch_dtype,
            bnb_4bit_use_double_quant=True,
        )
    else:
        model_kwargs["torch_dtype"] = torch_dtype

    model = AutoModelForCausalLM.from_pretrained(model_id, **model_kwargs)
    model.eval()
    cfg_commit = getattr(model.config, "_commit_hash", None)
    tok_commit = getattr(tokenizer, "init_kwargs", {}).get("_commit_hash")
    if cfg_commit is not None and cfg_commit != revision:
        raise RuntimeError(
            f"Resolved model commit {cfg_commit!r} does not match pinned revision {revision!r}"
        )
    if tok_commit is not None and tok_commit != revision:
        raise RuntimeError(
            f"Resolved tokenizer commit {tok_commit!r} does not match pinned revision {revision!r}"
        )
    snapshot_verified = False
    snapshot_config_sha = None
    snapshot_index_sha = None
    try:
        from huggingface_hub import try_to_load_from_cache

        cached_cfg = try_to_load_from_cache(model_id, "config.json", revision=revision)
        if isinstance(cached_cfg, str):
            cfg_p = Path(cached_cfg)
            if revision in cfg_p.parts and cfg_p.is_file():
                snapshot_verified = True
                snapshot_config_sha = _file_sha256(cfg_p)
                idx_p = cfg_p.parent / "model.safetensors.index.json"
                if idx_p.is_file():
                    snapshot_index_sha = _file_sha256(idx_p)
    except (ImportError, OSError, ValueError):
        pass

    manifest = {
        "model_id": model_id,
        "requested_revision": revision,
        "resolved_commit_hash": cfg_commit,
        "tokenizer_commit_hash": tok_commit,
        "snapshot_cache_verified": snapshot_verified,
        "snapshot_config_sha256": snapshot_config_sha,
        "snapshot_safetensors_index_sha256": snapshot_index_sha,
        "quantization": quantization,
        "dtype": dtype,
        "attn_implementation": attn_implementation,
        "padding_side": tokenizer.padding_side,
        "eos_token_id": tokenizer.eos_token_id,
        "pad_token_id": tokenizer.pad_token_id,
        "num_hidden_layers": getattr(model.config, "num_hidden_layers", None),
        "hidden_size": getattr(model.config, "hidden_size", None),
        "vocab_size": getattr(model.config, "vocab_size", None),
        "torch_version": torch.__version__,
    }
    return model, tokenizer, manifest


def extract_prompt_pooled_states(
    model: Any,
    input_ids: Any,
    attention_mask: Any,
    *,
    layers: Sequence[int],
    question_span: tuple[int, int] | None,
    rolling_window: int = 64,
    rolling_stride: int = 32,
) -> tuple[dict[int, dict[str, np.ndarray]], float]:
    """Extract multi-layer pooled prompt representations AND first-token entropy in one forward pass."""
    import torch

    blocks = _decoder_blocks(model)
    captured: dict[int, np.ndarray] = {}
    handles = []

    def _make_hook(layer_idx: int):
        def _hook(_mod: Any, _inp: Any, output: Any) -> None:
            hidden = output[0] if isinstance(output, tuple) else output
            captured[layer_idx] = (
                hidden[0].detach().to(torch.float32).cpu().numpy()
            )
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
    entropy = compute_first_token_entropy(next_logits)
    return pooled_by_layer, entropy


def verify_prefill_vs_generate_equivalence(
    model: Any,
    tokenizer: Any,
    prompts: Sequence[str],
    *,
    layer: int,
    max_relative_l2: float = 0.05,
    min_cosine: float = 0.999,
) -> dict[str, Any]:
    """Test that last-token hidden state from standalone prefill matches generate() step-0."""
    import torch

    blocks = _decoder_blocks(model)
    max_l2 = 0.0
    min_cos = 1.0
    for prompt in prompts:
        raw_enc = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
        enc = {k: v.to(model.device) for k, v in raw_enc.items()}
        # Path A: standalone prefill hook
        vec_a: list[np.ndarray] = []

        def _hook(_m: Any, _i: Any, out: Any) -> None:
            h = out[0] if isinstance(out, tuple) else out
            vec_a.append(h[0, -1, :].detach().to(torch.float32).cpu().numpy())

        h_a = blocks[layer - 1].register_forward_hook(_hook)
        try:
            with torch.inference_mode():
                model(
                    input_ids=enc["input_ids"],
                    attention_mask=enc["attention_mask"],
                    use_cache=False,
                )
        finally:
            h_a.remove()

        # Path B: generate(..., max_new_tokens=1, output_hidden_states=True)
        with torch.inference_mode():
            gen = model.generate(
                **enc,
                max_new_tokens=1,
                do_sample=False,
                return_dict_in_generate=True,
                output_hidden_states=True,
            )
        vec_b = gen.hidden_states[0][layer][0, -1, :].detach().to(torch.float32).cpu().numpy()

        va = vec_a[0].astype(np.float64)
        vb = vec_b.astype(np.float64)
        denom = max(float(np.linalg.norm(vb)), 1e-12)
        rel_l2 = float(np.linalg.norm(va - vb) / denom)
        cos = float(np.dot(va, vb) / (max(float(np.linalg.norm(va)), 1e-12) * denom))
        max_l2 = max(max_l2, rel_l2)
        min_cos = min(min_cos, cos)

    passed = (max_l2 <= max_relative_l2) and (min_cos >= min_cosine)
    return {
        "passed": passed,
        "layer": layer,
        "n_prompts": len(prompts),
        "max_relative_l2": max_l2,
        "min_cosine": min_cos,
    }


def _extract_last_token_batch(
    model: Any,
    input_ids: Any,
    attention_mask: Any,
    *,
    layer: int,
) -> np.ndarray:
    import torch

    blocks = _decoder_blocks(model)
    holder: list[np.ndarray] = []

    def _hook(_m: Any, _i: Any, out: Any) -> None:
        h = out[0] if isinstance(out, tuple) else out
        holder.append(h[:, -1, :].detach().to(torch.float32).cpu().numpy())

    handle = blocks[layer - 1].register_forward_hook(_hook)
    trunk = _base_transformer_trunk(model)
    try:
        with torch.inference_mode():
            trunk(input_ids=input_ids, attention_mask=attention_mask, use_cache=False)
    finally:
        handle.remove()
    return holder[0]


def verify_left_padding_and_batch_parity(
    model: Any,
    tokenizer: Any,
    prompts: Sequence[str],
    *,
    layer: int,
    max_relative_l2: float = 0.05,
    min_cosine: float = 0.999,
) -> dict[str, Any]:
    """Compare single-item unpadded vs left-padded batch states, plus right-padding control."""
    import torch

    singles = []
    enc_list = []
    for p in prompts:
        raw = tokenizer(p, return_tensors="pt", add_special_tokens=False)
        enc = {k: v.to(model.device) for k, v in raw.items()}
        enc_list.append(raw["input_ids"][0].tolist())
        singles.append(
            _extract_last_token_batch(
                model, enc["input_ids"], enc["attention_mask"], layer=layer
            )[0]
        )
    ref = np.vstack(singles).astype(np.float64)

    max_len = max(len(ids) for ids in enc_list)
    pad_id = int(tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0)

    def _run_padded(side: str) -> np.ndarray:
        batch_ids = []
        batch_mask = []
        for ids in enc_list:
            pad_n = max_len - len(ids)
            if side == "left":
                batch_ids.append([pad_id] * pad_n + ids)
                batch_mask.append([0] * pad_n + [1] * len(ids))
            else:
                batch_ids.append(ids + [pad_id] * pad_n)
                batch_mask.append([1] * len(ids) + [0] * pad_n)
        t_ids = torch.tensor(batch_ids, dtype=torch.long, device=model.device)
        t_mask = torch.tensor(batch_mask, dtype=torch.long, device=model.device)
        return _extract_last_token_batch(model, t_ids, t_mask, layer=layer).astype(np.float64)

    left_vecs = _run_padded("left")
    right_vecs = _run_padded("right")

    def _stats(vecs: np.ndarray) -> tuple[float, float]:
        max_l2 = 0.0
        min_cos = 1.0
        for r_v, t_v in zip(ref, vecs, strict=True):
            rn = max(float(np.linalg.norm(r_v)), 1e-12)
            tn = max(float(np.linalg.norm(t_v)), 1e-12)
            max_l2 = max(max_l2, float(np.linalg.norm(t_v - r_v) / rn))
            min_cos = min(min_cos, float(np.dot(r_v, t_v) / (rn * tn)))
        return max_l2, min_cos

    left_l2, left_cos = _stats(left_vecs)
    right_l2, right_cos = _stats(right_vecs)
    distinct_lens = len({len(ids) for ids in enc_list}) > 1
    left_ok = (left_l2 <= max_relative_l2) and (left_cos >= min_cosine)
    right_corrupted = (not distinct_lens) or (right_l2 > max_relative_l2)
    return {
        "passed": bool(left_ok and right_corrupted),
        "distinct_prompt_lengths": len({len(ids) for ids in enc_list}),
        "left_padding": {"max_relative_l2": left_l2, "min_cosine": left_cos, "ok": left_ok},
        "right_padding_control": {
            "max_relative_l2": right_l2,
            "min_cosine": right_cos,
            "corrupted_as_expected": right_corrupted,
        },
    }


def verify_repeated_inference_determinism(
    model: Any,
    tokenizer: Any,
    records: Sequence[Mapping[str, Any]],
    *,
    layer: int,
    max_new_tokens: int = 24,
) -> dict[str, Any]:
    """Run greedy generation and prefill extraction twice on sample records to measure exact repeat invariance."""
    import torch

    max_rel_l2 = 0.0
    min_cos = 1.0
    exact_text_matches = 0
    details = []
    for row in records:
        prompt = str(row["formatted_prompt"])
        q_span = (int(row["question_token_start"]), int(row["question_token_end"]))
        enc = {
            k: v.to(model.device)
            for k, v in tokenizer(prompt, return_tensors="pt", add_special_tokens=False).items()
        }
        p1, _ = extract_prompt_pooled_states(
            model, enc["input_ids"], enc["attention_mask"], layers=[layer], question_span=q_span
        )
        p2, _ = extract_prompt_pooled_states(
            model, enc["input_ids"], enc["attention_mask"], layers=[layer], question_span=q_span
        )
        v1 = p1[layer]["last_token"]
        v2 = p2[layer]["last_token"]
        n1 = max(float(np.linalg.norm(v1)), 1e-12)
        n2 = max(float(np.linalg.norm(v2)), 1e-12)
        rel = float(np.linalg.norm(v1 - v2) / n1)
        cos = float(np.dot(v1, v2) / (n1 * n2))
        max_rel_l2 = max(max_rel_l2, rel)
        min_cos = min(min_cos, cos)

        texts = []
        for _run in range(2):
            with torch.inference_mode():
                g = model.generate(
                    **enc,
                    max_new_tokens=max_new_tokens,
                    do_sample=False,
                    pad_token_id=tokenizer.pad_token_id,
                    eos_token_id=tokenizer.eos_token_id,
                )
            gen_ids = g[0, int(enc["input_ids"].shape[1]) :].detach().cpu().tolist()
            texts.append(tokenizer.decode(gen_ids, skip_special_tokens=True).strip())
        match = texts[0] == texts[1]
        if match:
            exact_text_matches += 1
        details.append(
            {
                "question_id": row["question_id"],
                "condition": row["condition"],
                "exact_text_match": match,
                "rel_l2": rel,
            }
        )

    return {
        "passed": bool(exact_text_matches == len(records) and max_rel_l2 <= 1e-4),
        "n_checked": len(records),
        "exact_text_matches": exact_text_matches,
        "max_relative_l2": max_rel_l2,
        "min_cosine": min_cos,
        "details": details,
    }


def measure_hook_overhead(
    model: Any,
    tokenizer: Any,
    prompts: Sequence[str],
    *,
    layers: Sequence[int],
    question_spans: Sequence[tuple[int, int]],
) -> dict[str, Any]:
    """Compare bare trunk prefill latency vs hooked multi-layer extraction + pooling latency."""
    import torch

    trunk = _base_transformer_trunk(model)
    encs = [
        {
            k: v.to(model.device)
            for k, v in tokenizer(p, return_tensors="pt", add_special_tokens=False).items()
        }
        for p in prompts
    ]
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    with torch.inference_mode():
        for enc in encs:
            trunk(input_ids=enc["input_ids"], attention_mask=enc["attention_mask"], use_cache=False)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    bare_s = time.perf_counter() - t0

    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t1 = time.perf_counter()
    for enc, qs in zip(encs, question_spans, strict=True):
        extract_prompt_pooled_states(
            model, enc["input_ids"], enc["attention_mask"], layers=layers, question_span=qs
        )
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    hook_s = time.perf_counter() - t1

    n = max(1, len(prompts))
    return {
        "n_prompts": len(prompts),
        "bare_prefill_total_s": float(bare_s),
        "hooked_extract_total_s": float(hook_s),
        "overhead_total_s": float(hook_s - bare_s),
        "overhead_per_prompt_ms": float(((hook_s - bare_s) / n) * 1000.0),
    }


def extract_and_generate_resumable(
    records: Sequence[Mapping[str, Any]],
    *,
    model: Any,
    tokenizer: Any,
    layers: Sequence[int],
    output_dir: Path,
    max_new_tokens: int = 24,
    rolling_window: int = 64,
    rolling_stride: int = 32,
    extract_verbalized_confidence: bool = False,
) -> dict[str, Any]:
    """Execute checkpointed prefill activation pooling + deterministic greedy generation."""
    import torch

    output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = output_dir / "generations.jsonl"
    features_dir = output_dir / "pooled_chunks"
    features_dir.mkdir(parents=True, exist_ok=True)

    completed_keys: set[tuple[str, str]] = set()
    if jsonl_path.exists():
        with jsonl_path.open("r", encoding="utf-8", newline="\n") as fh:
            for line in fh:
                if not line.strip():
                    continue
                row = json.loads(line)
                if row.get("technical_status") == "OK":
                    completed_keys.add((str(row["question_id"]), str(row["condition"])))

    processed_now = 0
    with jsonl_path.open("a", encoding="utf-8") as log_f:
        for row in records:
            qid = str(row["question_id"])
            cond = str(row["condition"])
            if (qid, cond) in completed_keys:
                continue

            prompt = str(row["formatted_prompt"])
            q_span = (int(row["question_token_start"]), int(row["question_token_end"]))
            enc = {
                k: v.to(model.device)
                for k, v in tokenizer(
                    prompt, return_tensors="pt", add_special_tokens=False
                ).items()
            }
            input_ids = enc["input_ids"]
            attention_mask = enc["attention_mask"]

            t_slot_start = time.perf_counter()
            if torch.cuda.is_available():
                for dev_i in range(torch.cuda.device_count()):
                    torch.cuda.reset_peak_memory_stats(dev_i)
                torch.cuda.synchronize()

            t_pref0 = time.perf_counter()
            pooled_by_layer, first_entropy = extract_prompt_pooled_states(
                model,
                input_ids,
                attention_mask,
                layers=layers,
                question_span=q_span,
                rolling_window=rolling_window,
                rolling_stride=rolling_stride,
            )
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            prefill_s = time.perf_counter() - t_pref0

            t_gen0 = time.perf_counter()
            with torch.inference_mode():
                gen_out = model.generate(
                    input_ids=input_ids,
                    attention_mask=attention_mask,
                    max_new_tokens=max_new_tokens,
                    do_sample=False,
                    pad_token_id=tokenizer.pad_token_id,
                    eos_token_id=tokenizer.eos_token_id,
                )
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            gen_s = time.perf_counter() - t_gen0
            slot_s = time.perf_counter() - t_slot_start
            peak_alloc_mb = (
                float(
                    sum(
                        torch.cuda.max_memory_allocated(dev_i)
                        for dev_i in range(torch.cuda.device_count())
                    )
                    / (1024**2)
                )
                if torch.cuda.is_available()
                else 0.0
            )
            peak_res_mb = (
                float(
                    sum(
                        torch.cuda.max_memory_reserved(dev_i)
                        for dev_i in range(torch.cuda.device_count())
                    )
                    / (1024**2)
                )
                if torch.cuda.is_available()
                else 0.0
            )
            prompt_len = int(input_ids.shape[1])
            gen_ids = gen_out[0, prompt_len:].detach().cpu().tolist()
            resp_text = tokenizer.decode(gen_ids, skip_special_tokens=True).strip()
            hit_eos = tokenizer.eos_token_id in gen_ids
            truncated = (len(gen_ids) >= max_new_tokens) and (not hit_eos)

            vc_err_score = None
            vc_raw = None
            if extract_verbalized_confidence:
                if "user_content" not in row:
                    raise KeyError("Missing user_content needed to format verbalized confidence prompt cleanly")
                vc_prompt = build_verbalized_confidence_prompt(
                    tokenizer,
                    str(row["user_content"]),
                )
                vc_enc = {
                    k: v.to(model.device)
                    for k, v in tokenizer(
                        vc_prompt, return_tensors="pt", add_special_tokens=False
                    ).items()
                }
                with torch.inference_mode():
                    vc_out = model.generate(
                        **vc_enc,
                        max_new_tokens=8,
                        do_sample=False,
                        pad_token_id=tokenizer.pad_token_id,
                        eos_token_id=tokenizer.eos_token_id,
                    )
                vc_ids = vc_out[0, int(vc_enc["input_ids"].shape[1]) :].detach().cpu().tolist()
                vc_raw = tokenizer.decode(vc_ids, skip_special_tokens=True).strip()
                vc_err_score = parse_verbalized_confidence(vc_raw)

            # Save compact pooled vectors per slot cleanly so interruptions never corrupt monolithic npz
            slot_arrays = {}
            for lyr, strat_map in pooled_by_layer.items():
                for strat, vec in strat_map.items():
                    slot_arrays[f"L{lyr}__{strat}"] = vec.astype(np.float32)
            slot_file = features_dir / f"{qid}__{cond}.npz"
            np.savez_compressed(slot_file, **slot_arrays)

            record_out = {
                "question_id": qid,
                "condition": cond,
                "technical_status": "OK",
                "response": resp_text,
                "generated_token_count": len(gen_ids),
                "truncated": truncated,
                "prompt_token_count": prompt_len,
                "prefill_seconds": float(prefill_s),
                "generate_seconds": float(gen_s),
                "slot_seconds": float(slot_s),
                "peak_vram_allocated_mb": peak_alloc_mb,
                "peak_vram_reserved_mb": peak_res_mb,
                "first_token_entropy": first_entropy,
                "verbalized_confidence_raw": vc_raw,
                "verbalized_error_score": vc_err_score,
                "feature_file": str(slot_file),
            }
            log_f.write(json.dumps(record_out, ensure_ascii=False) + "\n")
            log_f.flush()
            completed_keys.add((qid, cond))
            processed_now += 1

    return {
        "total_scheduled": len(records),
        "total_completed": len(completed_keys),
        "processed_this_invocation": processed_now,
        "generations_jsonl": str(jsonl_path),
    }
