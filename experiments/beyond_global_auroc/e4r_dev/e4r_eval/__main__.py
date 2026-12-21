"""CLI entrypoint for Warrant E4-R evaluation, blind grading, and Kaggle bundling."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Sequence

from experiments.beyond_global_auroc.e4r_dev.corpus_integration.sharded_index import (
    load_sharded_index,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery

from .blind_grading import (
    create_dual_grader_packets,
    grade_e4r_generations,
)
from .kaggle_bundle import prepare_e4r_kaggle_bundle
from .metrics_e4r import evaluate_e4r_suite
from .prompts import (
    assert_no_forbidden_payload_keys,
    build_shared_prompt_slots,
    load_candidate_sets_json,
    retrieve_question_candidates,
    save_candidate_sets_json,
    save_prompt_slots_jsonl,
)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", newline="\n") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _cmd_build_candidates(args: argparse.Namespace) -> int:
    raw_queries = json.loads(Path(args.queries_json).read_text(encoding="utf-8"))
    assert_no_forbidden_payload_keys(raw_queries)
    queries = [
        QuestionQuery(question_id=str(row["question_id"]), question_text=str(row["question"]))
        for row in raw_queries
    ]
    index = load_sharded_index(args.index_dir)
    try:
        candidate_sets = retrieve_question_candidates(index, queries)
    finally:
        index.close()
    slots = build_shared_prompt_slots(candidate_sets)
    out = Path(args.out_dir)
    save_candidate_sets_json(candidate_sets, out / "candidate_sets.json")
    save_prompt_slots_jsonl(slots, out / "shared_prompt_slots.jsonl", compact=True)
    print(
        json.dumps(
            {
                "n_questions": len(candidate_sets),
                "n_prompt_slots": len(slots),
                "out_dir": str(out),
            },
            indent=2,
        )
    )
    return 0


def _cmd_prepare_bundle(args: argparse.Namespace) -> int:
    res = prepare_e4r_kaggle_bundle(
        backbone=args.backbone,
        mode=args.mode,
        prompt_slots_path=args.prompts_jsonl,
        out_dir=args.out_dir,
        username=args.username,
        probe_path=args.probe_json,
        verify_frozen_sha256=not args.no_verify_sha256,
        dtype_override=args.dtype_override,
    )
    print(json.dumps(res, indent=2))
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    candidate_sets = load_candidate_sets_json(args.candidate_sets)
    gen_rows = _load_jsonl(Path(args.generations_jsonl))
    gold_raw = json.loads(Path(args.gold_json).read_text(encoding="utf-8"))
    gold_by_qid = {str(r["question_id"]): r for r in gold_raw}
    clusters = (
        json.loads(Path(args.clusters_json).read_text(encoding="utf-8"))
        if args.clusters_json
        else None
    )

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    summary_all: dict[str, Any] = {}
    for cap in args.caps:
        _decs, records_by_qid, c0_map = grade_e4r_generations(
            gen_rows, gold_by_qid, cap=cap
        )
        res = evaluate_e4r_suite(
            candidate_sets,
            records_by_qid,
            no_context_failure_by_qid=c0_map,
            cluster_ids_by_qid=clusters,
        )
        (out_root / f"evaluation_cap{cap}.json").write_text(
            json.dumps(res, indent=2), encoding="utf-8"
        )
        pkt_a, pkt_b = create_dual_grader_packets(gen_rows, gold_by_qid, cap=cap)
        pkt_a.write(out_root / "blind_grading")
        pkt_b.write(out_root / "blind_grading")
        summary_all[f"cap_{cap}"] = {
            "endpoints": res["endpoints"],
            "selector_failure_rates": res["selector_failure_rates"],
        }
    print(json.dumps(summary_all, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_cand = sub.add_parser("build-candidates", help="Retrieve BM25 candidates and shared prompt slots")
    p_cand.add_argument("--index-dir", required=True)
    p_cand.add_argument("--queries-json", required=True)
    p_cand.add_argument("--out-dir", required=True)

    p_bun = sub.add_parser("prepare-bundle", help="Build private Kaggle dataset + runner bundle")
    p_bun.add_argument("--backbone", required=True, choices=("qwen", "mistral"))
    p_bun.add_argument("--mode", required=True, choices=("smoke", "dev"))
    p_bun.add_argument("--prompts-jsonl", required=True)
    p_bun.add_argument("--out-dir", required=True)
    p_bun.add_argument("--username", default="aditya26189")
    p_bun.add_argument("--probe-json", default=None)
    p_bun.add_argument("--dtype-override", default=None)
    p_bun.add_argument("--no-verify-sha256", action="store_true")

    p_eval = sub.add_parser("evaluate", help="Run automatic grading baseline, blind packet export, and E4-R stats")
    p_eval.add_argument("--candidate-sets", required=True)
    p_eval.add_argument("--generations-jsonl", required=True)
    p_eval.add_argument("--gold-json", required=True)
    p_eval.add_argument("--out-dir", required=True)
    p_eval.add_argument("--clusters-json", default=None)
    p_eval.add_argument("--caps", nargs="+", type=int, default=[24, 128])
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "build-candidates":
        return _cmd_build_candidates(args)
    if args.command == "prepare-bundle":
        return _cmd_prepare_bundle(args)
    if args.command == "evaluate":
        return _cmd_evaluate(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
