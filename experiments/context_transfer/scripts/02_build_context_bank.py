"""Stage 3: Build leakage-screened C0/C2(/C3/C4/C1) context bank and paired manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.context_bank import (
    PairedPromptRecord,
    assign_contexts_to_questions,
    build_wikitext_passage_bank,
    format_prompt_with_spans,
    parse_wikitext_articles,
)


def _load_sentence_embeddings(
    questions: list[dict[str, Any]],
    passages: list[Any],
    model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Compute normalized MiniLM embeddings locally if cached weights exist."""
    import torch
    from transformers import AutoModel, AutoTokenizer

    try:
        tok = AutoTokenizer.from_pretrained(model_name, local_files_only=True)
        mod = AutoModel.from_pretrained(model_name, local_files_only=True)
    except (OSError, ValueError):
        return None
    mod.eval()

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

    q_texts = [str(row["question"]) for row in questions]
    a_texts = ["; ".join(row["aliases"][:5]) for row in questions]
    p_texts = [str(p.text[:1500]) for p in passages]
    return _encode(q_texts), _encode(a_texts), _encode(p_texts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="experiments/context_transfer/configs/experiment_tierB.yaml",
    )
    parser.add_argument(
        "--partitions",
        nargs="+",
        default=["smoke", "pilot", "train", "dev", "calibration", "test"],
    )
    parser.add_argument("--with-controls", action="store_true")
    parser.add_argument("--with-instruction-controls", action="store_true")
    parser.add_argument("--parquet-path", default=None, help="Optional local WikiText parquet shard path")
    parser.add_argument("--skip-semantic-check", action="store_true")
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    manifests_dir = PROJECT_ROOT / cfg.manifests_dir
    manifests_dir.mkdir(parents=True, exist_ok=True)

    from datasets import load_dataset
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        cfg.model.model_id,
        revision=cfg.model.revision,
        local_files_only=True,
        trust_remote_code=False,
    )

    manifest_path = manifests_dir / "context_bank_manifest.json"
    summary: dict[str, Any] = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {"n_articles_parsed": 0, "n_passages_in_bank": 0, "partitions": {}}
    )

    c0_only_parts = [p for p in args.partitions if p in ("train", "dev")]
    ctx_parts = [p for p in args.partitions if p not in ("train", "dev")]

    def _write_part_outputs(
        part_name: str, q_rows: list[Any], recs: list[Any], sem_active: bool
    ) -> None:
        out_jsonl = manifests_dir / f"prompts_{part_name}.jsonl"
        with out_jsonl.open("w", encoding="utf-8") as fh:
            for r in recs:
                fh.write(json.dumps(r.to_dict(), ensure_ascii=False) + "\n")
        assign_meta = [
            {
                "question_id": r.question_id,
                "condition": r.condition,
                "passage_id": r.passage_id,
                "article_title": r.article_title,
                "context_token_count": r.context_token_count,
                "total_prompt_tokens": r.total_prompt_tokens,
                "question_token_start": r.question_token_start,
                "question_token_end": r.question_token_end,
                "prompt_sha256": r.prompt_sha256,
                "max_semantic_sim_to_answer": r.max_semantic_sim_to_answer,
                "question_topic_similarity": r.question_topic_similarity,
            }
            for r in recs
        ]
        (manifests_dir / f"assignments_{part_name}.json").write_text(
            json.dumps(assign_meta, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        c2_lengths = [r.context_token_count for r in recs if r.condition == "C2"]
        summary["partitions"][part_name] = {
            "n_questions": len(q_rows),
            "n_prompt_records": len(recs),
            "conditions": sorted({r.condition for r in recs}),
            "c2_token_min": min(c2_lengths) if c2_lengths else None,
            "c2_token_max": max(c2_lengths) if c2_lengths else None,
            "c2_token_median": float(np.median(c2_lengths)) if c2_lengths else None,
            "manifest_sha256": hashlib.sha256(out_jsonl.read_bytes()).hexdigest(),
            "semantic_check_active": sem_active,
        }

    for part in c0_only_parts:
        q_path = manifests_dir / f"split_{part}.json"
        if not q_path.exists():
            raise FileNotFoundError(f"Missing partition split: {q_path}")
        questions = json.loads(q_path.read_text(encoding="utf-8"))
        records = []
        for q_row in questions:
            uc0, fmt0, ctx0, tot0, qs0, qe0 = format_prompt_with_spans(
                tokenizer=tokenizer,
                system_prompt=cfg.model.system_prompt,
                question=str(q_row["question"]),
                placement="none",
            )
            records.append(
                PairedPromptRecord(
                    question_id=str(q_row["question_id"]),
                    condition="C0",
                    passage_id=None,
                    article_title=None,
                    context_token_count=ctx0,
                    total_prompt_tokens=tot0,
                    question_token_start=qs0,
                    question_token_end=qe0,
                    user_content=uc0,
                    formatted_prompt=fmt0,
                    prompt_sha256=hashlib.sha256(fmt0.encode("utf-8")).hexdigest(),
                    max_semantic_sim_to_answer=None,
                    question_topic_similarity=None,
                )
            )
        _write_part_outputs(part, questions, records, sem_active=False)

    if ctx_parts:
        if args.parquet_path:
            import pyarrow.parquet as pq

            tbl = pq.read_table(args.parquet_path, columns=["text"])
            all_lines = [str(t) for t in tbl["text"].to_pylist()]
            corpus_src_label = f"{cfg.context_bank.corpus_name}:{cfg.context_bank.corpus_config}:{Path(args.parquet_path).name}"
        else:
            ds = load_dataset(cfg.context_bank.corpus_name, cfg.context_bank.corpus_config)
            all_lines = []
            for sp in ("train", "validation", "test"):
                if sp in ds:
                    all_lines.extend(ds[sp]["text"])
            corpus_src_label = f"{cfg.context_bank.corpus_name}:{cfg.context_bank.corpus_config}"
        articles = parse_wikitext_articles(all_lines)

        # Exclude all article titles & text segments already used in earlier context partitions
        excluded_titles: set[str] = set()
        excluded_texts: list[str] = []
        prior_parts = {"smoke", "pilot"} - set(ctx_parts)
        for prior_p in prior_parts:
            prior_assign = manifests_dir / f"assignments_{prior_p}.json"
            prior_prompts = manifests_dir / f"prompts_{prior_p}.jsonl"
            if prior_assign.is_file():
                for row in json.loads(prior_assign.read_text(encoding="utf-8")):
                    if row.get("article_title"):
                        excluded_titles.add(str(row["article_title"]))
            if prior_prompts.is_file():
                with prior_prompts.open("r", encoding="utf-8", newline="\n") as fh:
                    for line in fh:
                        if line.strip():
                            r_p = json.loads(line)
                            if r_p.get("condition") in ("C2", "C3") and r_p.get("user_content"):
                                excluded_texts.append(str(r_p["user_content"]))

        total_q = 0
        for part in ctx_parts:
            qp = manifests_dir / f"split_{part}.json"
            if not qp.exists():
                raise FileNotFoundError(f"Missing partition split: {qp}")
            total_q += len(json.loads(qp.read_text(encoding="utf-8")))
        needed_passages = max(total_q * 2 + 400, 1200)
        passages = build_wikitext_passage_bank(
            articles,
            lambda txt: len(tokenizer.encode(txt, add_special_tokens=False)),
            target_tokens=cfg.context_bank.target_tokens_c2,
            tolerance_fraction=cfg.context_bank.tolerance_fraction,
            corpus_source=corpus_src_label,
            license_name="CC-BY-SA-3.0",
            max_passages=needed_passages,
            excluded_titles=excluded_titles,
            excluded_texts=excluded_texts,
        )
        print(
            f"Built {len(passages)} clean WikiText passages of target ~{cfg.context_bank.target_tokens_c2} tokens"
        )
        summary["n_articles_parsed"] = len(articles)
        summary["n_passages_in_bank"] = len(passages)
        summary["excluded_prior_titles"] = len(excluded_titles)

        p_cursor = 0
        for part in ctx_parts:
            q_path = manifests_dir / f"split_{part}.json"
            questions = json.loads(q_path.read_text(encoding="utf-8"))
            alloc_end = min(len(passages), p_cursor + max(len(questions) * 2, len(questions) + 100))
            part_passages = passages[p_cursor:alloc_end]
            p_cursor = alloc_end

            if args.skip_semantic_check:
                q_emb = a_emb = p_emb = None
            else:
                loaded = _load_sentence_embeddings(questions, part_passages)
                if loaded is None:
                    q_emb = a_emb = p_emb = None
                else:
                    q_emb, a_emb, p_emb = loaded

            include_ctrl = bool(args.with_controls)
            include_instr = bool(args.with_instruction_controls and part == "test")
            records = assign_contexts_to_questions(
                questions,
                part_passages,
                tokenizer=tokenizer,
                system_prompt=cfg.model.system_prompt,
                seed=cfg.context_bank.seed + sum(ord(c) for c in part),
                c1_target_tokens=cfg.context_bank.target_tokens_c1,
                c1_tolerance=cfg.context_bank.tolerance_fraction,
                question_embeddings=q_emb,
                answer_embeddings=a_emb,
                passage_embeddings=p_emb,
                max_c2_topic_sim=cfg.context_bank.semantic_similarity_max_c2,
                min_c3_topic_sim=cfg.context_bank.semantic_similarity_min_c3,
                include_c3_c4_c1=include_ctrl,
                include_instruction_controls=include_instr,
            )
            if include_instr:
                core_recs = [r for r in records if r.condition not in ("C0_ctrl", "C2_ctrl")]
                ctrl_recs = [r for r in records if r.condition in ("C0_ctrl", "C2_ctrl")]
                _write_part_outputs(part, questions, core_recs, sem_active=q_emb is not None)
                ctrl_jsonl = manifests_dir / f"prompts_{part}_instr_ctrl.jsonl"
                with ctrl_jsonl.open("w", encoding="utf-8") as fh:
                    for r in ctrl_recs:
                        fh.write(json.dumps(r.to_dict(), ensure_ascii=False) + "\n")
                summary["partitions"][f"{part}_instr_ctrl"] = {
                    "n_questions": len(questions),
                    "n_prompt_records": len(ctrl_recs),
                    "conditions": ["C0_ctrl", "C2_ctrl"],
                    "manifest_sha256": hashlib.sha256(ctrl_jsonl.read_bytes()).hexdigest(),
                    "semantic_check_active": q_emb is not None,
                }
            else:
                _write_part_outputs(part, questions, records, sem_active=q_emb is not None)

    manifest_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
