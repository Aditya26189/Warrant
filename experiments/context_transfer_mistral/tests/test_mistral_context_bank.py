"""Tests for Mistral-7B-Instruct-v0.3 context-bank construction and partition integrity."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import config_hash, load_experiment_config
from experiments.context_transfer.src.context_bank import check_answer_and_instruction_leakage
from experiments.context_transfer_mistral.scripts.build_mistral_context_bank import (
    _extract_qwen_passage_text,
    _slice_clause_fallback,
)


def test_slice_clause_fallback_handles_long_sentence_boundary() -> None:
    words = [f"word{i}" for i in range(600)]
    words[200] = "word200,"
    text = " ".join(words)
    cnt = lambda s: len(s.split())
    out, tok_n, method = _slice_clause_fallback(
        text, cnt, target_tokens=300, min_tokens=285, max_tokens=315
    )
    assert 285 <= tok_n <= 315
    assert method == "word_prefix"
    assert text.startswith(out)


def test_mistral_manifests_align_and_pass_bounds_if_built() -> None:
    cfg = load_experiment_config(
        PROJECT_ROOT / "experiments/context_transfer_mistral/configs/experiment_mistral.yaml"
    )
    assert cfg.extraction.layers == (16, 19, 23, 26, 29)
    assert cfg.model.dtype == "float16"
    assert config_hash(cfg) == "de803c45ec40b4566edb5c2e1dcc6665500349184344d298fa30c90948058e70"

    m_dir = PROJECT_ROOT / cfg.manifests_dir
    if not (m_dir / "context_bank_manifest.json").is_file():
        pytest.skip("Mistral context bank not yet generated")

    q_dir = PROJECT_ROOT / "experiments/context_transfer/manifests"
    expected_counts = {
        ("smoke", "prompts_smoke_mandatory64.jsonl"): 64,
        ("train", "prompts_train.jsonl"): 800,
        ("dev", "prompts_dev.jsonl"): 200,
        ("calibration", "prompts_calibration.jsonl"): 1200,
        ("test", "prompts_test.jsonl"): 2000,
    }
    min_tok = int(round(cfg.context_bank.target_tokens_c2 * (1.0 - cfg.context_bank.tolerance_fraction)))
    max_tok = int(round(cfg.context_bank.target_tokens_c2 * (1.0 + cfg.context_bank.tolerance_fraction)))

    for (part, prompt_fn), exp_n in expected_counts.items():
        q_split = json.loads((q_dir / f"split_{part}.json").read_text(encoding="utf-8"))
        m_split = json.loads((m_dir / f"split_{part}.json").read_text(encoding="utf-8"))
        assert [r["question_id"] for r in m_split] == [r["question_id"] for r in q_split]
        by_qid = {str(r["question_id"]): r for r in m_split}

        with (m_dir / prompt_fn).open("r", encoding="utf-8", newline="\n") as fh:
            recs = [json.loads(line) for line in fh if line.strip()]
        assert len(recs) == exp_n

        c0 = [r for r in recs if r["condition"] == "C0"]
        c2 = [r for r in recs if r["condition"] == "C2"]
        if part in ("train", "dev"):
            assert len(c0) == len(m_split)
            assert not c2
        else:
            assert {r["question_id"] for r in c0} == set(by_qid)
            assert {r["question_id"] for r in c2} == set(by_qid)
            lin_rows = {
                str(r["question_id"]): r
                for r in (
                    json.loads(line)
                    for line in (m_dir / f"c2_lineage_{part}.jsonl").open("r", encoding="utf-8")
                    if line.strip()
                )
            }
            assert set(lin_rows) == set(by_qid)
            for r in c2:
                assert min_tok <= r["context_token_count"] <= max_tok
                assert r["question_token_start"] > r["context_token_count"]
                assert r["question_token_end"] > r["question_token_start"]
                assert r["question_token_end"] <= r["total_prompt_tokens"]
                assert hashlib.sha256(r["formatted_prompt"].encode("utf-8")).hexdigest() == r["prompt_sha256"]
                qrow = by_qid[r["question_id"]]
                txt = _extract_qwen_passage_text(r["user_content"], qrow["question"])
                clean, reasons = check_answer_and_instruction_leakage(
                    txt,
                    aliases=qrow["aliases"],
                    question_text=qrow["question"],
                    short_alias_min_len=cfg.grading.short_alias_min_len,
                    answer_similarity=r["max_semantic_sim_to_answer"],
                    max_answer_similarity=0.20,
                )
                if part in ("calibration", "test"):
                    assert clean, (r["question_id"], reasons)
                else:
                    assert r["max_semantic_sim_to_answer"] <= 0.20
                lr = lin_rows[r["question_id"]]
                assert lr["is_strict_prefix_of_qwen"] is True
                assert lr["qwen_passage_text"].startswith(lr["mistral_passage_text"])
                assert lr["char_overlap_ratio"] >= 0.80


def test_mistral_prompt_reconstruction_matches_sha_if_built() -> None:
    m_dir = PROJECT_ROOT / "experiments/context_transfer_mistral/manifests"
    cfg = load_experiment_config(
        PROJECT_ROOT / "experiments/context_transfer_mistral/configs/experiment_mistral.yaml"
    )
    if not (m_dir / "prompts_smoke_mandatory64.jsonl").is_file():
        pytest.skip("Mistral context bank not yet generated")
    os.environ["HF_HUB_OFFLINE"] = "1"
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(
        cfg.model.model_id,
        revision=cfg.model.revision,
        local_files_only=True,
        trust_remote_code=False,
    )
    with (m_dir / "prompts_smoke_mandatory64.jsonl").open("r", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    for r in rows:
        fmt = tok.apply_chat_template(
            [
                {"role": "system", "content": cfg.model.system_prompt},
                {"role": "user", "content": r["user_content"]},
            ],
            tokenize=False,
            add_generation_prompt=True,
        )
        assert fmt == r["formatted_prompt"]
        assert hashlib.sha256(fmt.encode("utf-8")).hexdigest() == r["prompt_sha256"]
