"""Build Mistral-7B-Instruct-v0.3 tokenizer-matched splits, C0/C2 prompts, and lineage logs.

Copies the Qwen TriviaQA entity-cluster partitions verbatim so model-family comparisons
isolate the backbone change, re-slices each C2 WikiText passage from Qwen's exact
`article_title` / `passage_id` to [973, 1075] Mistral SentencePiece tokens (1,024 +/- 5%),
re-verifies literal/alias/question/semantic answer leakage, and records full dual-tokenizer
text/overlap lineage without modifying any file in `experiments/context_transfer/`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Callable

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import config_hash, load_experiment_config
from experiments.context_transfer.src.context_bank import (
    PairedPromptRecord,
    check_answer_and_instruction_leakage,
    format_prompt_with_spans,
)

_PREFIX_HEADER = "Background reading (may be unrelated to the question):\n"
_SENT_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_CLAUSE_END_RE = re.compile(r"(?<=[.;,])\s+")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_qwen_passage_text(user_content: str, question_text: str) -> str:
    q_clean = question_text.strip()
    suffix = f"\n\nQuestion: {q_clean}"
    if not user_content.startswith(_PREFIX_HEADER) or not user_content.endswith(suffix):
        raise ValueError("Qwen C2 user_content does not match canonical prefix/question wrapper")
    return user_content[len(_PREFIX_HEADER) : -len(suffix)]


def _best_cut_within(
    text: str,
    boundaries: list[int],
    count_tokens_fn: Callable[[str], int],
    *,
    target_tokens: int,
    min_tokens: int,
    max_tokens: int,
) -> tuple[str, int] | None:
    """Binary-search contiguous `text[:pos]` across sorted `boundaries` near `target_tokens`."""
    lo, hi = 0, len(boundaries) - 1
    best: tuple[str, int] | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = text[: boundaries[mid]].rstrip()
        n_tok = count_tokens_fn(cand)
        if n_tok <= max_tokens:
            if n_tok >= min_tokens:
                if best is None or abs(n_tok - target_tokens) < abs(best[1] - target_tokens):
                    best = (cand, n_tok)
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _slice_clause_fallback(
    text: str,
    count_tokens_fn: Callable[[str], int],
    *,
    target_tokens: int,
    min_tokens: int,
    max_tokens: int,
) -> tuple[str, int, str]:
    """Deterministically take a contiguous prefix `text[:pos]` inside `[min_tokens, max_tokens]`."""
    sent_bounds = [m.start() for m in _SENT_END_RE.finditer(text)] + [len(text)]
    hit = _best_cut_within(
        text, sent_bounds, count_tokens_fn, target_tokens=target_tokens, min_tokens=min_tokens, max_tokens=max_tokens
    )
    if hit is not None:
        return hit[0], hit[1], "sentence_prefix"

    clause_bounds = sorted({*sent_bounds, *(m.start() for m in _CLAUSE_END_RE.finditer(text))})
    hit = _best_cut_within(
        text, clause_bounds, count_tokens_fn, target_tokens=target_tokens, min_tokens=min_tokens, max_tokens=max_tokens
    )
    if hit is not None:
        return hit[0], hit[1], "clause_prefix"

    word_bounds = [m.start() for m in re.finditer(r"\s+", text)] + [len(text)]
    hit = _best_cut_within(
        text, word_bounds, count_tokens_fn, target_tokens=target_tokens, min_tokens=min_tokens, max_tokens=max_tokens
    )
    if hit is not None:
        return hit[0], hit[1], "word_prefix"
    raise ValueError(f"Failed to trim contiguous prefix into [{min_tokens}, {max_tokens}]")


def _compute_minilm_similarities(
    questions: list[dict[str, Any]],
    passage_texts: list[str],
    tok: Any,
    mod: Any,
) -> tuple[list[float], list[float]]:
    """Compute normalized MiniLM question-passage and alias-passage cosine similarities."""
    import torch

    def _encode(texts: list[str], batch_size: int = 64) -> np.ndarray:
        embs = []
        with torch.inference_mode():
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                enc = tok(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=256,
                    return_tensors="pt",
                )
                out = mod(**enc).last_hidden_state
                mask = enc["attention_mask"].unsqueeze(-1).float()
                pooled = (out * mask).sum(dim=1) / torch.clamp(mask.sum(dim=1), min=1e-9)
                normed = torch.nn.functional.normalize(pooled, p=2, dim=1)
                embs.append(normed.cpu().numpy())
        return np.vstack(embs)

    q_emb = _encode([str(q["question"]) for q in questions])
    a_emb = _encode(["; ".join(q["aliases"][:5]) for q in questions])
    p_emb = _encode([t[:1500] for t in passage_texts])
    q_sims = [float(x) for x in np.sum(q_emb * p_emb, axis=1)]
    a_sims = [float(x) for x in np.sum(a_emb * p_emb, axis=1)]
    return q_sims, a_sims


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="experiments/context_transfer_mistral/configs/experiment_mistral.yaml",
    )
    parser.add_argument(
        "--qwen-manifests-dir",
        default="experiments/context_transfer/manifests",
    )
    parser.add_argument("--skip-minilm", action="store_true")
    args = parser.parse_args(argv)

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    from transformers import AutoTokenizer

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    qwen_m_dir = PROJECT_ROOT / args.qwen_manifests_dir
    m_dir = PROJECT_ROOT / cfg.manifests_dir
    m_dir.mkdir(parents=True, exist_ok=True)

    mtok = AutoTokenizer.from_pretrained(
        cfg.model.model_id,
        revision=cfg.model.revision,
        local_files_only=True,
        trust_remote_code=False,
    )
    mtok.padding_side = cfg.model.padding_side
    if mtok.pad_token_id is None:
        mtok.pad_token = mtok.eos_token

    count_mistral = lambda s: len(mtok.encode(s, add_special_tokens=False))
    target_tok = cfg.context_bank.target_tokens_c2
    min_tok = int(round(target_tok * (1.0 - cfg.context_bank.tolerance_fraction)))
    max_tok = int(round(target_tok * (1.0 + cfg.context_bank.tolerance_fraction)))

    if args.skip_minilm:
        minilm_tok, minilm_mod = None, None
    else:
        from transformers import AutoModel

        minilm_tok = AutoTokenizer.from_pretrained("sentence-transformers/all-MiniLM-L6-v2", local_files_only=True)
        minilm_mod = AutoModel.from_pretrained("sentence-transformers/all-MiniLM-L6-v2", local_files_only=True).eval()

    split_names = ("smoke", "train", "dev", "calibration", "test")
    copied_splits: dict[str, str] = {}
    split_lookup: dict[str, dict[str, dict[str, Any]]] = {}
    for part in split_names:
        src = qwen_m_dir / f"split_{part}.json"
        dst = m_dir / f"split_{part}.json"
        shutil.copy2(src, dst)
        copied_splits[part] = hashlib.sha256(dst.read_bytes()).hexdigest()
        rows = json.loads(dst.read_text(encoding="utf-8"))
        split_lookup[part] = {str(r["question_id"]): r for r in rows}

    # Source-only C0 partitions (`train`, `dev`)
    for part in ("train", "dev"):
        recs: list[PairedPromptRecord] = []
        for qid in sorted(split_lookup[part]):
            qrow = split_lookup[part][qid]
            uc, fmt, ctx_tok, tot_tok, qs, qe = format_prompt_with_spans(
                tokenizer=mtok,
                system_prompt=cfg.model.system_prompt,
                question=str(qrow["question"]),
                context_text=None,
                placement="none",
            )
            recs.append(
                PairedPromptRecord(
                    question_id=qid,
                    condition="C0",
                    passage_id=None,
                    article_title=None,
                    context_token_count=ctx_tok,
                    total_prompt_tokens=tot_tok,
                    question_token_start=qs,
                    question_token_end=qe,
                    user_content=uc,
                    formatted_prompt=fmt,
                    prompt_sha256=_sha256_text(fmt),
                    max_semantic_sim_to_answer=None,
                    question_topic_similarity=None,
                )
            )
        out_p = m_dir / f"prompts_{part}.jsonl"
        out_p.write_text(
            "\n".join(json.dumps(r.to_dict(), ensure_ascii=False) for r in recs) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    # Paired C0 + C2 partitions (`smoke`, `calibration`, `test`)
    paired_sources = (
        ("smoke", "prompts_smoke_mandatory64.jsonl", "prompts_smoke_mandatory64.jsonl"),
        ("calibration", "prompts_calibration.jsonl", "prompts_calibration.jsonl"),
        ("test", "prompts_test.jsonl", "prompts_test.jsonl"),
    )
    summary_stats: dict[str, Any] = {
        "config_sha256": config_hash(cfg),
        "model_id": cfg.model.model_id,
        "revision": cfg.model.revision,
        "tokenizer_commit_hash": getattr(mtok, "init_kwargs", {}).get("_commit_hash"),
        "target_tokens_c2": target_tok,
        "token_bounds_c2": [min_tok, max_tok],
        "copied_split_sha256": copied_splits,
        "partitions": {},
    }

    for part, qwen_prompt_fn, out_prompt_fn in paired_sources:
        with (qwen_m_dir / qwen_prompt_fn).open("r", encoding="utf-8", newline="\n") as fh:
            q_recs = [json.loads(line) for line in fh if line.strip()]
        qwen_c2_by_qid = {
            str(r["question_id"]): r for r in q_recs if str(r["condition"]) == "C2"
        }
        qids = sorted(split_lookup[part])
        if set(qids) != set(qwen_c2_by_qid):
            raise RuntimeError(f"Mismatched QIDs between split_{part} and {qwen_prompt_fn}")

        c2_passages: list[tuple[str, dict[str, Any], str, str, int, str, int]] = []
        for qid in qids:
            qrow = split_lookup[part][qid]
            qr = qwen_c2_by_qid[qid]
            qwen_txt = _extract_qwen_passage_text(str(qr["user_content"]), str(qrow["question"]))
            mistral_txt, mistral_tok_n, trim_method = _slice_clause_fallback(
                qwen_txt,
                count_mistral,
                target_tokens=target_tok,
                min_tokens=min_tok,
                max_tokens=max_tok,
            )
            qwen_tok_under_mistral = count_mistral(qwen_txt)
            c2_passages.append(
                (qid, qr, qwen_txt, mistral_txt, mistral_tok_n, trim_method, qwen_tok_under_mistral)
            )

        if minilm_mod is not None:
            q_list = [split_lookup[part][x[0]] for x in c2_passages]
            m_texts = [x[3] for x in c2_passages]
            topic_sims, ans_sims = _compute_minilm_similarities(q_list, m_texts, minilm_tok, minilm_mod)
        else:
            topic_sims = [None for _ in c2_passages]
            ans_sims = [None for _ in c2_passages]

        out_prompts: list[PairedPromptRecord] = []
        lineage_rows: list[dict[str, Any]] = []
        new_leak_failures: list[tuple[str, list[str]]] = []
        qwen_inherited_flags: list[tuple[str, list[str]]] = []
        trim_counts: dict[str, int] = {}
        char_overlaps: list[float] = []
        tok_counts: list[int] = []

        for idx, (qid, qr, qwen_txt, mistral_txt, mistral_tok_n, trim_method, qwen_tok_m) in enumerate(
            c2_passages
        ):
            qrow = split_lookup[part][qid]
            a_sim = ans_sims[idx]
            t_sim = topic_sims[idx]
            qwen_clean, _qwen_reasons = check_answer_and_instruction_leakage(
                qwen_txt,
                aliases=qrow["aliases"],
                question_text=str(qrow["question"]),
                short_alias_min_len=cfg.grading.short_alias_min_len,
                answer_similarity=a_sim,
                max_answer_similarity=0.20,
            )
            clean, reasons = check_answer_and_instruction_leakage(
                mistral_txt,
                aliases=qrow["aliases"],
                question_text=str(qrow["question"]),
                short_alias_min_len=cfg.grading.short_alias_min_len,
                answer_similarity=a_sim,
                max_answer_similarity=0.20,
            )
            if not clean:
                if qwen_clean:
                    new_leak_failures.append((qid, reasons))
                else:
                    qwen_inherited_flags.append((qid, reasons))
                    if part in ("calibration", "test"):
                        new_leak_failures.append((qid, reasons))

            uc0, fmt0, ctx0, tot0, qs0, qe0 = format_prompt_with_spans(
                tokenizer=mtok,
                system_prompt=cfg.model.system_prompt,
                question=str(qrow["question"]),
                context_text=None,
                placement="none",
            )
            out_prompts.append(
                PairedPromptRecord(
                    question_id=qid,
                    condition="C0",
                    passage_id=None,
                    article_title=None,
                    context_token_count=ctx0,
                    total_prompt_tokens=tot0,
                    question_token_start=qs0,
                    question_token_end=qe0,
                    user_content=uc0,
                    formatted_prompt=fmt0,
                    prompt_sha256=_sha256_text(fmt0),
                    max_semantic_sim_to_answer=None,
                    question_topic_similarity=None,
                )
            )

            uc2, fmt2, ctx2, tot2, qs2, qe2 = format_prompt_with_spans(
                tokenizer=mtok,
                system_prompt=cfg.model.system_prompt,
                question=str(qrow["question"]),
                context_text=mistral_txt,
                placement="prefix",
            )
            out_prompts.append(
                PairedPromptRecord(
                    question_id=qid,
                    condition="C2",
                    passage_id=str(qr["passage_id"]),
                    article_title=str(qr["article_title"]),
                    context_token_count=ctx2,
                    total_prompt_tokens=tot2,
                    question_token_start=qs2,
                    question_token_end=qe2,
                    user_content=uc2,
                    formatted_prompt=fmt2,
                    prompt_sha256=_sha256_text(fmt2),
                    max_semantic_sim_to_answer=a_sim,
                    question_topic_similarity=t_sim,
                )
            )

            char_ratio = len(mistral_txt) / max(1, len(qwen_txt))
            char_overlaps.append(char_ratio)
            tok_counts.append(ctx2)
            trim_counts[trim_method] = trim_counts.get(trim_method, 0) + 1
            lineage_rows.append(
                {
                    "question_id": qid,
                    "passage_id": str(qr["passage_id"]),
                    "article_title": str(qr["article_title"]),
                    "qwen_passage_text": qwen_txt,
                    "mistral_passage_text": mistral_txt,
                    "qwen_passage_sha256": _sha256_text(qwen_txt),
                    "mistral_passage_sha256": _sha256_text(mistral_txt),
                    "qwen_context_tokens_qwen_tok": int(qr["context_token_count"]),
                    "qwen_context_tokens_mistral_tok": int(qwen_tok_m),
                    "mistral_context_tokens_mistral_tok": int(ctx2),
                    "is_strict_prefix_of_qwen": qwen_txt.startswith(mistral_txt),
                    "char_overlap_ratio": round(char_ratio, 6),
                    "trim_method": trim_method,
                    "leakage_clean": clean,
                    "leakage_reasons": reasons,
                    "max_semantic_sim_to_answer": a_sim,
                    "question_topic_similarity": t_sim,
                }
            )

        if new_leak_failures:
            raise RuntimeError(f"Mistral {part} leakage check failed: {new_leak_failures[:5]}")

        out_p = m_dir / out_prompt_fn
        out_p.write_text(
            "\n".join(json.dumps(r.to_dict(), ensure_ascii=False) for r in out_prompts) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        lin_p = m_dir / f"c2_lineage_{part}.jsonl"
        lin_p.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in lineage_rows) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        summary_stats["partitions"][part] = {
            "n_questions": len(qids),
            "n_prompts": len(out_prompts),
            "mistral_c2_tokens_min": min(tok_counts),
            "mistral_c2_tokens_median": int(np.median(tok_counts)),
            "mistral_c2_tokens_max": max(tok_counts),
            "strict_prefix_of_qwen_count": sum(1 for r in lineage_rows if r["is_strict_prefix_of_qwen"]),
            "char_overlap_ratio_min": round(min(char_overlaps), 4),
            "char_overlap_ratio_median": round(float(np.median(char_overlaps)), 4),
            "trim_methods": trim_counts,
            "new_mistral_leak_failures": 0,
            "inherited_qwen_expanded_subalias_notes": qwen_inherited_flags,
            "prompt_file_sha256": hashlib.sha256(out_p.read_bytes()).hexdigest(),
            "lineage_file_sha256": hashlib.sha256(lin_p.read_bytes()).hexdigest(),
        }

    manifest_out = m_dir / "context_bank_manifest.json"
    manifest_out.write_text(json.dumps(summary_stats, indent=2), encoding="utf-8")
    print(json.dumps(summary_stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
