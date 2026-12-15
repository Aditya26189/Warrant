"""Tests for mask-aware pooling, question-span alignment, entropy, confidence parsing, and probe scoring."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from torch import nn

from controlplane.detectors.aggregation import (
    aggregate as cp_aggregate,
    max_rolling_means as cp_max_rolling_means,
    mean_pool as cp_mean_pool,
)
from experiments.context_transfer.src.extraction import (
    compute_first_token_entropy,
    extract_and_generate_resumable,
    measure_hook_overhead,
    parse_verbalized_confidence,
    pool_hidden_sequence,
    verify_left_padding_and_batch_parity,
    verify_prefill_vs_generate_equivalence,
    verify_repeated_inference_determinism,
)
from experiments.context_transfer.src.probes import LinearProbeWithLogits


def test_left_and_right_padding_pooling_parity_and_question_spans() -> None:
    rng = np.random.RandomState(11)
    real_seq = rng.randn(100, 16)
    mask_real = np.ones(100, dtype=bool)
    p_unpadded = pool_hidden_sequence(
        real_seq, mask_real, question_span=(80, 95), rolling_window=64, rolling_stride=32
    )

    # Left-pad by 12 tokens -> question span shifts by +12
    pad = rng.randn(12, 16) * 999.0  # garbage in padded positions must be ignored!
    left_seq = np.vstack([pad, real_seq])
    left_mask = np.r_[np.zeros(12, dtype=bool), np.ones(100, dtype=bool)]
    p_left = pool_hidden_sequence(
        left_seq, left_mask, question_span=(92, 107), rolling_window=64, rolling_stride=32
    )

    for k in p_unpadded:
        assert np.allclose(p_unpadded[k], p_left[k], atol=1e-12)

    # Parity check against controlplane reference implementations
    assert np.allclose(
        p_left["last_token"],
        cp_aggregate(left_seq, "last_token", mask=left_mask, window=64, stride=32),
    )
    assert np.allclose(p_left["mean_pool"], cp_mean_pool(left_seq, mask=left_mask))
    assert np.allclose(
        p_left["max_rolling_means"],
        cp_max_rolling_means(left_seq, mask=left_mask, window=64, stride=32),
    )

    # Check exact question_end & question_span_mean
    assert np.allclose(p_left["question_end"], real_seq[94])
    assert np.allclose(p_left["question_span_mean"], real_seq[80:95].mean(axis=0))


def test_entropy_verbalized_parser_and_linear_probe_direction_identity() -> None:
    uniform_logits = np.zeros(10)
    assert abs(compute_first_token_entropy(uniform_logits) - np.log(10)) < 1e-10
    assert parse_verbalized_confidence("85") == 1.0 - 0.85
    assert parse_verbalized_confidence("Confidence: 100%") == 0.0
    assert parse_verbalized_confidence("cannot tell") is None

    rng = np.random.RandomState(5)
    y = np.array([0] * 40 + [1] * 40, dtype=np.int64)
    X = rng.randn(80, 12) + y[:, None] * 1.5
    probe = LinearProbeWithLogits(C=0.1, seed=5).fit(X, y)
    logits = probe.score_logits(X)
    probs = probe.score_probs(X)
    z = probe.transform_z(X)

    # Verify positive score direction means higher error likelihood (y=1)
    assert logits[y == 1].mean() > logits[y == 0].mean()
    # Verify exact linear decomposition s = w^T z + b and monotonic logistic mapping
    assert np.allclose(logits, z @ probe.w + probe.b, atol=1e-12)
    assert np.allclose(probs, 1.0 / (1.0 + np.exp(-logits)), atol=1e-12)
    # State round-trip
    restored = LinearProbeWithLogits.from_state_dict(probe.state_dict())
    assert np.allclose(restored.score_logits(X), logits, atol=1e-12)


class _TinyBlock(nn.Module):
    def __init__(self, d: int) -> None:
        super().__init__()
        self.proj = nn.Linear(d, d)

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        # Causal masked running prefix mean so left-padding preserves real tokens identically
        # while right-padding shifts index -1 to pad positions.
        B, T, D = x.shape
        causal = torch.tril(torch.ones((T, T), device=x.device, dtype=x.dtype))
        if mask is not None:
            key_m = mask.to(x.dtype)[:, None, :]  # [B, 1, T]
            weights = causal[None, :, :] * key_m
        else:
            weights = causal[None, :, :].expand(B, T, T)
        denom = weights.sum(dim=-1, keepdim=True).clamp(min=1.0)
        ctx = torch.bmm(weights, x) / denom
        return x + 0.1 * torch.tanh(self.proj(ctx))


class _TinyTrunk(nn.Module):
    def __init__(self, vocab: int, d: int, n_layers: int) -> None:
        super().__init__()
        self.embed = nn.Embedding(vocab, d)
        self.layers = nn.ModuleList([_TinyBlock(d) for _ in range(n_layers)])

    def forward(
        self, input_ids: torch.Tensor, attention_mask: torch.Tensor | None = None, **_kw
    ):
        h = self.embed(input_ids)
        hs = [h]
        for blk in self.layers:
            h = blk(h, mask=attention_mask)
            hs.append(h)

        class _Out:
            last_hidden_state = h
            hidden_states = tuple(hs)

        return _Out()


class _TinyCausalModel(nn.Module):
    def __init__(self, vocab: int = 32, d: int = 8, n_layers: int = 3) -> None:
        super().__init__()
        self.model = _TinyTrunk(vocab, d, n_layers)
        self.lm_head = nn.Linear(d, vocab, bias=False)
        self.device = torch.device("cpu")

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor | None = None, **_kw):
        out = self.model(input_ids, attention_mask=attention_mask)
        logits = self.lm_head(out.last_hidden_state)

        class _LMOut:
            pass

        res = _LMOut()
        res.logits = logits
        res.hidden_states = out.hidden_states
        return res

    @torch.inference_mode()
    def generate(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor | None = None,
        max_new_tokens: int = 2,
        return_dict_in_generate: bool = False,
        output_hidden_states: bool = False,
        **_kw,
    ):
        _ = attention_mask
        cur = input_ids.clone()
        step0_hs = None
        for step in range(max_new_tokens):
            out = self.forward(cur)
            if step == 0 and output_hidden_states:
                step0_hs = (out.hidden_states,)
            nxt = torch.argmax(out.logits[:, -1, :], dim=-1, keepdim=True)
            cur = torch.cat([cur, nxt], dim=1)
        if return_dict_in_generate:
            class _GenOut:
                sequences = cur
                hidden_states = step0_hs
            return _GenOut()
        return cur


class _TinyTok:
    pad_token_id = 0
    eos_token_id = 2

    def __call__(self, text: str, return_tensors: str = "pt", add_special_tokens: bool = False):
        _ = (return_tensors, add_special_tokens)
        ids = [(ord(c) % 28) + 3 for c in text]
        return {
            "input_ids": torch.tensor([ids], dtype=torch.long),
            "attention_mask": torch.ones((1, len(ids)), dtype=torch.long),
        }

    def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:
        _ = skip_special_tokens
        return " ".join(f"t{i}" for i in ids)

    def apply_chat_template(
        self, messages: list[dict[str, str]], tokenize: bool = False, add_generation_prompt: bool = True
    ) -> str:
        _ = tokenize
        parts = [f"<{m['role']}>{m['content']}</{m['role']}>" for m in messages]
        if add_generation_prompt:
            parts.append("<assistant>")
        return "\n".join(parts)


def test_mock_pytorch_trunk_hooks_equivalence_and_resume(tmp_path: Path) -> None:
    torch.manual_seed(0)
    mod = _TinyCausalModel(vocab=32, d=8, n_layers=3)
    mod.eval()
    tok = _TinyTok()

    eq = verify_prefill_vs_generate_equivalence(
        mod, tok, ["alpha question", "longer beta prompt text"], layer=2
    )
    assert eq["passed"]
    assert eq["min_cosine"] > 0.9999

    records = [
        {
            "question_id": "q1",
            "condition": "C0",
            "formatted_prompt": "hello world",
            "user_content": "hello world",
            "question_token_start": 0,
            "question_token_end": 5,
        },
        {
            "question_id": "q1",
            "condition": "C2",
            "formatted_prompt": "ctx plus hello world",
            "user_content": "ctx plus hello world",
            "question_token_start": 9,
            "question_token_end": 14,
        },
    ]
    # Simulate an interrupted first run that completed only (q1, C0)
    out_dir = tmp_path / "ext"
    r1 = extract_and_generate_resumable(
        records[:1], model=mod, tokenizer=tok, layers=[1, 2, 3], output_dir=out_dir, max_new_tokens=3
    )
    assert r1["processed_this_invocation"] == 1

    # Resume full schedule: must skip (q1, C0) and run only (q1, C2)
    r2 = extract_and_generate_resumable(
        records,
        model=mod,
        tokenizer=tok,
        layers=[1, 2, 3],
        output_dir=out_dir,
        max_new_tokens=3,
        extract_verbalized_confidence=True,
    )
    assert r2["total_scheduled"] == 2
    assert r2["total_completed"] == 2
    assert r2["processed_this_invocation"] == 1
    lines = (out_dir / "generations.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    npz = np.load(out_dir / "pooled_chunks" / "q1__C2.npz")
    assert "L2__last_token" in npz and "L2__question_span_mean" in npz

    lp = verify_left_padding_and_batch_parity(
        mod, tok, ["short", "a bit longer prompt", "even longer third example string"], layer=2
    )
    assert lp["passed"]
    assert lp["left_padding"]["ok"]
    assert lp["right_padding_control"]["corrupted_as_expected"]

    det = verify_repeated_inference_determinism(mod, tok, records, layer=2, max_new_tokens=3)
    assert det["passed"] and det["exact_text_matches"] == 2

    ovh = measure_hook_overhead(
        mod,
        tok,
        [r["formatted_prompt"] for r in records],
        layers=[1, 2, 3],
        question_spans=[(0, 5), (9, 14)],
    )
    assert ovh["n_prompts"] == 2
