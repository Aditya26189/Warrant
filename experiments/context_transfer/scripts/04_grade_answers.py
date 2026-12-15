"""Stage 7: Grade freshly generated responses and prepare blind/audit queues."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.grading import (
    aggregate_grading_stats,
    build_audit_sample,
    export_blind_adjudication_queue,
    grade_response,
    load_adjudicated_labels,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--partition", required=True)
    parser.add_argument("--split-partition", default=None)
    parser.add_argument("--adjudicated-json", default=None)
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    split_name = args.split_partition or args.partition
    split_rows = json.loads(
        (PROJECT_ROOT / cfg.manifests_dir / f"split_{split_name}.json").read_text(encoding="utf-8")
    )
    by_qid = {str(r["question_id"]): r for r in split_rows}
    part_dir = PROJECT_ROOT / cfg.artifacts_dir / args.partition
    with (part_dir / "generations.jsonl").open("r", encoding="utf-8", newline="\n") as fh:
        gen_rows = [json.loads(line) for line in fh if line.strip()]
    overrides = load_adjudicated_labels(args.adjudicated_json) if args.adjudicated_json else {}

    decisions = []
    merged_for_audit = []
    for gr in gen_rows:
        qid = str(gr["question_id"])
        cond = str(gr["condition"])
        qinfo = by_qid[qid]
        dec = grade_response(
            question_id=qid,
            condition=cond,
            response=gr.get("response"),
            aliases=qinfo["aliases"],
            question_text=qinfo.get("question"),
            primary_answer=qinfo.get("primary_answer"),
            technical_status=str(gr.get("technical_status", "OK")),
            truncated=bool(gr.get("truncated", False)),
            short_alias_min_len=cfg.grading.short_alias_min_len,
            max_response_words_unflagged=cfg.grading.max_response_words_unflagged,
            adjudicated_label=overrides.get((qid, cond)),
        )
        decisions.append(dec)
        merged_for_audit.append(
            {
                **qinfo,
                "condition": cond,
                "response": gr.get("response", ""),
            }
        )

    summary = aggregate_grading_stats(decisions)
    audit_sample = build_audit_sample(
        decisions,
        per_stratum=cfg.grading.audit_sample_per_stratum,
        seed=cfg.grading.seed,
    )
    blind_queue, blind_keymap = export_blind_adjudication_queue(
        merged_for_audit, decisions, seed=cfg.grading.seed
    )

    (part_dir / "graded_decisions.json").write_text(
        json.dumps([d.to_dict() for d in decisions], indent=2), encoding="utf-8"
    )
    (part_dir / "grading_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    (part_dir / "audit_sample.json").write_text(
        json.dumps(audit_sample, indent=2), encoding="utf-8"
    )
    (part_dir / "blind_adjudication_queue.json").write_text(
        json.dumps(blind_queue, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (part_dir / "blind_adjudication_keymap.json").write_text(
        json.dumps(blind_keymap, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
