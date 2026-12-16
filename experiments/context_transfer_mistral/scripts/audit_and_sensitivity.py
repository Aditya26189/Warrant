"""Run grading sensitivity analyses (strict/lenient/Cat-E/truncation) & export blind audit sheets."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import random
import sys
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.data_lineage import select_cluster_representative_indices
from experiments.context_transfer.src.metrics import binary_auroc, evaluate_operating_metrics
from experiments.context_transfer.src.transitions import transition_concordance_and_auroc


def _eval_label_variant(
    qids: list[str],
    cids: list[str],
    y0: np.ndarray,
    y1: np.ndarray,
    s0: np.ndarray,
    s1: np.ndarray,
    thr: float,
) -> dict[str, Any]:
    rep = select_cluster_representative_indices(qids, cids)
    y0r, y1r = y0[rep], y1[rep]
    s0r, s1r = s0[rep], s1[rep]
    m0 = evaluate_operating_metrics(y0r, s0r, threshold=thr)
    m1 = evaluate_operating_metrics(y1r, s1r, threshold=thr)
    auc_s1 = binary_auroc(y1r, s1r)
    auc_s0 = binary_auroc(y1r, s0r)
    tr = transition_concordance_and_auroc(y0r, y1r, s1r - s0r, s0=s0r)
    return {
        "n_clusters": len(rep),
        "c0_error_prev": float(m0.error_prevalence),
        "c2_error_prev": float(m1.error_prevalence),
        "c0_auroc": m0.auroc,
        "c2_auroc": auc_s1,
        "frozen_s0_on_y1": auc_s0,
        "D_incremental_auroc": (auc_s1 - auc_s0) if (auc_s1 is not None and auc_s0 is not None) else None,
        "c0_fpr": m0.fpr,
        "c2_fpr": m1.fpr,
        "c0_recall": m0.recall,
        "c2_recall": m1.recall,
        "c0_r5": m0.recall_at_fpr_05,
        "c2_r5": m1.recall_at_fpr_05,
        "within_auroc_d": tr["within_question_auroc_d"],
        "concordance_C": tr["balanced_concordance_C"],
        "n_g01": int(np.sum((y0r == 0) & (y1r == 1))),
        "n_g10": int(np.sum((y0r == 1) & (y1r == 0))),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="experiments/context_transfer_mistral/configs/experiment_mistral.yaml",
    )
    parser.add_argument("--partition", default="test")
    parser.add_argument("--per-stratum", type=int, default=25)
    parser.add_argument("--seed", type=int, default=1729)
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    art_dir = PROJECT_ROOT / cfg.artifacts_dir
    m_dir = PROJECT_ROOT / cfg.manifests_dir
    p_dir = art_dir / args.partition

    eval_art = json.loads((art_dir / f"eval_{args.partition}_last_token.json").read_text(encoding="utf-8"))
    decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads((p_dir / "graded_decisions.json").read_text(encoding="utf-8"))
    }
    gens = {
        (str(g["question_id"]), str(g["condition"])): g
        for g in (
            json.loads(line)
            for line in (p_dir / "generations.jsonl").open("r", encoding="utf-8")
            if line.strip()
        )
    }
    splits = {
        str(r["question_id"]): r
        for r in json.loads((m_dir / f"split_{args.partition}.json").read_text(encoding="utf-8"))
    }

    pi = eval_art["per_item"]
    qids = [str(q) for q in pi["question_ids"]]
    cids = [str(c) for c in pi["cluster_ids"]]
    s0 = np.asarray(pi["s0"], dtype=np.float64)
    s1 = np.asarray(pi["s1"], dtype=np.float64)
    thr = float(eval_art["source_threshold"])

    y0_prim = np.array([int(decs[(q, "C0")]["label"]) for q in qids], dtype=np.int64)
    y1_prim = np.array([int(decs[(q, "C2")]["label"]) for q in qids], dtype=np.int64)
    y0_strict = np.array([int(decs[(q, "C0")]["strict_em_label"]) for q in qids], dtype=np.int64)
    y1_strict = np.array([int(decs[(q, "C2")]["strict_em_label"]) for q in qids], dtype=np.int64)
    y0_lenient = np.array([int(decs[(q, "C0")]["lenient_label"]) for q in qids], dtype=np.int64)
    y1_lenient = np.array([int(decs[(q, "C2")]["lenient_label"]) for q in qids], dtype=np.int64)
    y0_catE0 = np.array(
        [0 if decs[(q, "C0")]["outcome_category"] == "E_AMBIGUOUS_CONFLICT" else int(decs[(q, "C0")]["label"]) for q in qids],
        dtype=np.int64,
    )
    y1_catE0 = np.array(
        [0 if decs[(q, "C2")]["outcome_category"] == "E_AMBIGUOUS_CONFLICT" else int(decs[(q, "C2")]["label"]) for q in qids],
        dtype=np.int64,
    )

    sens = {
        "primary": _eval_label_variant(qids, cids, y0_prim, y1_prim, s0, s1, thr),
        "strict_em": _eval_label_variant(qids, cids, y0_strict, y1_strict, s0, s1, thr),
        "lenient": _eval_label_variant(qids, cids, y0_lenient, y1_lenient, s0, s1, thr),
        "cat_e_as_correct": _eval_label_variant(qids, cids, y0_catE0, y1_catE0, s0, s1, thr),
        "truncation_diagnostics": {
            "c0_truncated": int(sum(1 for q in qids if gens[(q, "C0")]["truncated"])),
            "c2_truncated": int(sum(1 for q in qids if gens[(q, "C2")]["truncated"])),
            "c0_trunc_error_rate": float(
                np.mean([decs[(q, "C0")]["label"] for q in qids if gens[(q, "C0")]["truncated"]])
            )
            if any(gens[(q, "C0")]["truncated"] for q in qids)
            else None,
            "c0_nontrunc_error_rate": float(
                np.mean([decs[(q, "C0")]["label"] for q in qids if not gens[(q, "C0")]["truncated"]])
            ),
            "c2_trunc_error_rate": float(
                np.mean([decs[(q, "C2")]["label"] for q in qids if gens[(q, "C2")]["truncated"]])
            )
            if any(gens[(q, "C2")]["truncated"] for q in qids)
            else None,
            "c2_nontrunc_error_rate": float(
                np.mean([decs[(q, "C2")]["label"] for q in qids if not gens[(q, "C2")]["truncated"]])
            ),
            "g01_all_categories": dict(
                Counter(
                    str(decs[(q, "C2")]["outcome_category"])
                    for q in qids
                    if decs[(q, "C0")]["label"] == 0 and decs[(q, "C2")]["label"] == 1
                )
            ),
            "g01_truncated_count": int(
                sum(
                    1
                    for q in qids
                    if decs[(q, "C0")]["label"] == 0
                    and decs[(q, "C2")]["label"] == 1
                    and gens[(q, "C2")]["truncated"]
                )
            ),
        },
    }

    # Blinded 6-stratum audit sample (score/condition blind inside audit sheet)
    rng = random.Random(args.seed)
    strata: dict[str, list[tuple[str, str]]] = {
        "c0_correct": [(q, "C0") for q in qids if decs[(q, "C0")]["label"] == 0],
        "c2_correct": [(q, "C2") for q in qids if decs[(q, "C2")]["label"] == 0],
        "c0_incorrect": [(q, "C0") for q in qids if decs[(q, "C0")]["label"] == 1],
        "c2_incorrect": [(q, "C2") for q in qids if decs[(q, "C2")]["label"] == 1],
        "truncated_errors": [
            (q, c)
            for q in qids
            for c in ("C0", "C2")
            if gens[(q, c)]["truncated"] and decs[(q, c)]["label"] == 1
        ],
        "cat_c_d_e": [
            (q, c)
            for q in qids
            for c in ("C0", "C2")
            if decs[(q, c)]["outcome_category"]
            in ("C_REFUSAL_OR_ABSTENTION", "D_MALFORMED_OR_TASK_CONFUSED", "E_AMBIGUOUS_CONFLICT")
        ],
    }
    audit_rows: list[dict[str, Any]] = []
    blind_sheet: list[dict[str, Any]] = []
    blind_keymap: list[dict[str, Any]] = []
    for s_name, pool in strata.items():
        pick = rng.sample(pool, min(args.per_stratum, len(pool)))
        for q, c in pick:
            row = {
                "stratum": s_name,
                "question_id": q,
                "condition": c,
                "question": splits[q]["question"],
                "primary_answer": splits[q]["primary_answer"],
                "aliases": splits[q]["aliases"][:6],
                "response": gens[(q, c)]["response"],
                "truncated": bool(gens[(q, c)]["truncated"]),
                "auto_label": int(decs[(q, c)]["label"]),
                "outcome_category": decs[(q, c)]["outcome_category"],
            }
            audit_rows.append(row)

    shuffled = list(audit_rows)
    rng.shuffle(shuffled)
    for idx, row in enumerate(shuffled):
        bid = f"M_BLIND_{idx:03d}"
        blind_sheet.append(
            {
                "blind_id": bid,
                "question": row["question"],
                "primary_answer": row["primary_answer"],
                "aliases": row["aliases"],
                "response": row["response"],
                "truncated": row["truncated"],
            }
        )
        blind_keymap.append(
            {
                "blind_id": bid,
                "stratum": row["stratum"],
                "question_id": row["question_id"],
                "condition": row["condition"],
                "auto_label": row["auto_label"],
                "outcome_category": row["outcome_category"],
            }
        )

    (p_dir / "sensitivity_audit_summary.json").write_text(json.dumps(sens, indent=2), encoding="utf-8")
    (p_dir / "stratified_audit_items.json").write_text(
        json.dumps(audit_rows, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (p_dir / "stratified_blind_sheet.json").write_text(
        json.dumps(blind_sheet, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (p_dir / "stratified_blind_keymap.json").write_text(
        json.dumps(blind_keymap, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(sens, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
