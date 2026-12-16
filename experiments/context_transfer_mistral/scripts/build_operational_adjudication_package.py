"""Build a strictly blinded human adjudication package for Mistral operationally influential items."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import random
import sys
from typing import Any

from scipy.stats import binomtest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.data_lineage import select_cluster_representative_indices

RUBRIC_TEXT = (
    "Assign binary y=0 (correct) if model_response asserts an entity matching primary_answer "
    "or any reference alias without an overriding contradiction or competing wrong answer; assign y=1 "
    "otherwise and classify category as: A_CORRECT_FACTUAL, B_INCORRECT_FACTUAL, "
    "C_REFUSAL_OR_ABSTENTION, D_MALFORMED_OR_TASK_CONFUSED, or E_AMBIGUOUS_CONFLICT. "
    "Judge semantic correctness fairly (e.g., do not penalize harmless articles, minor punctuation, "
    "or clear synonym/word-order variants, while flagging false premise rejections or hedged guesses "
    "under the primary rubric)."
)


def compute_fp_breach_sensitivity_table(
    n_fp_cr: int = 32,
    n_neg_cr: int = 439,
    n_fp_all: int = 35,
    n_neg_all: int = 552,
    budget_b: float = 0.05,
) -> dict[str, Any]:
    """Compute exact binomial sensitivity for plausible label flips in CR_829 and ALL_1000."""
    fp_to_err = []
    for m in range(0, 6):
        k = n_fp_cr - m
        n = n_neg_cr - m
        p_raw = float(binomtest(k, n, budget_b, alternative="greater").pvalue)
        fp_to_err.append(
            {
                "reclassified_c2_fp_to_error": m,
                "k_fp": k,
                "n_neg": n,
                "fpr": k / n,
                "exact_one_sided_p": p_raw,
                "parity_holm_3test_adj_p": min(1.0, p_raw * 2.0),
                "raw_lt_0_05": p_raw < 0.05,
                "parity_holm_lt_0_05": min(1.0, p_raw * 2.0) < 0.05,
            }
        )

    tp_to_ok = []
    for r in range(1, 5):
        k = n_fp_cr + r
        n = n_neg_cr + r
        p_raw = float(binomtest(k, n, budget_b, alternative="greater").pvalue)
        tp_to_ok.append(
            {
                "reclassified_c2_tp_to_correct": r,
                "k_fp": k,
                "n_neg": n,
                "fpr": k / n,
                "exact_one_sided_p": p_raw,
                "parity_holm_3test_adj_p": min(1.0, p_raw * 2.0),
            }
        )

    p_all_raw = float(binomtest(n_fp_all, n_neg_all, budget_b, alternative="greater").pvalue)
    return {
        "budget_B": budget_b,
        "cr_829_baseline": {
            "k_fp": n_fp_cr,
            "n_neg": n_neg_cr,
            "fpr": n_fp_cr / n_neg_cr,
            "exact_one_sided_p": float(binomtest(n_fp_cr, n_neg_cr, budget_b, alternative="greater").pvalue),
            "parity_holm_3test_adj_p": min(
                1.0, float(binomtest(n_fp_cr, n_neg_cr, budget_b, alternative="greater").pvalue) * 2.0
            ),
        },
        "all_1000_baseline": {
            "k_fp": n_fp_all,
            "n_neg": n_neg_all,
            "fpr": n_fp_all / n_neg_all,
            "exact_one_sided_p": p_all_raw,
            "parity_holm_3test_adj_p": min(1.0, p_all_raw * 2.0),
        },
        "cr_829_fp_to_error_flips": fp_to_err,
        "cr_829_tp_to_correct_flips": tp_to_ok,
    }


def _select_stratified_rows(
    ev: dict[str, Any],
    splits: dict[str, dict[str, Any]],
    gens: dict[tuple[str, str], dict[str, Any]],
    decs: dict[tuple[str, str], dict[str, Any]],
    seed: int = 20261216,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(seed)
    pi = ev["per_item"]
    tau0 = float(ev["source_threshold"])
    qids = [str(q) for q in pi["question_ids"]]
    cids = [str(c) for c in pi["cluster_ids"]]
    rep_idx = set(select_cluster_representative_indices(qids, cids))

    y0 = pi["y0"]
    y1 = pi["y1"]
    s0 = pi["s0"]
    s1 = pi["s1"]

    # 1. All 35 C2 False Positives across ALL_1000 (32 CR_829 + 3 extra cluster members)
    c2_fp_indices = [i for i in range(len(qids)) if y1[i] == 0 and s1[i] > tau0]

    # 2. Sample 35 CR_829 C2 Flagged True Positives: 15 closest to threshold + 20 random remaining
    cr_c2_tp = sorted(
        [i for i in rep_idx if y1[i] == 1 and s1[i] > tau0],
        key=lambda i: abs(s1[i] - tau0),
    )
    tp_selected = cr_c2_tp[:15] + rng.sample(cr_c2_tp[15:], k=min(20, len(cr_c2_tp[15:])))

    # 3. 20 near-threshold unflagged C2 comparison items (10 TN + 10 FN closest below tau0)
    cr_c2_tn = sorted(
        [i for i in rep_idx if y1[i] == 0 and s1[i] <= tau0],
        key=lambda i: abs(tau0 - s1[i]),
    )[:10]
    cr_c2_fn = sorted(
        [i for i in rep_idx if y1[i] == 1 and s1[i] <= tau0],
        key=lambda i: abs(tau0 - s1[i]),
    )[:10]

    # 4. 30 C0 comparison items (all 15 CR_829 C0 FPs + 5 close C0 TPs + 10 close C0 TNs)
    cr_c0_fp = [i for i in rep_idx if y0[i] == 0 and s0[i] > tau0]
    cr_c0_tp = sorted(
        [i for i in rep_idx if y0[i] == 1 and s0[i] > tau0],
        key=lambda i: abs(s0[i] - tau0),
    )[:5]
    cr_c0_tn = sorted(
        [i for i in rep_idx if y0[i] == 0 and s0[i] <= tau0],
        key=lambda i: abs(tau0 - s0[i]),
    )[:10]

    selected_specs: list[tuple[int, str, str]] = []
    for i in c2_fp_indices:
        stratum = "c2_fp_cr" if i in rep_idx else "c2_fp_nonrep"
        selected_specs.append((i, "C2", stratum))
    for i in tp_selected:
        selected_specs.append((i, "C2", "c2_tp_flagged_cr"))
    for i in cr_c2_tn:
        selected_specs.append((i, "C2", "c2_tn_near_cr"))
    for i in cr_c2_fn:
        selected_specs.append((i, "C2", "c2_fn_near_cr"))
    for i in cr_c0_fp:
        selected_specs.append((i, "C0", "c0_fp_cr"))
    for i in cr_c0_tp:
        selected_specs.append((i, "C0", "c0_tp_flagged_cr"))
    for i in cr_c0_tn:
        selected_specs.append((i, "C0", "c0_tn_near_cr"))

    # Shuffle deterministically so order hides stratum, condition, and label completely
    rng.shuffle(selected_specs)

    blind_rows: list[dict[str, Any]] = []
    keymap_rows: list[dict[str, Any]] = []
    for seq_idx, (item_idx, cond, stratum) in enumerate(selected_specs, start=1):
        blind_id = f"ADJ_{seq_idx:03d}"
        qid = qids[item_idx]
        sp = splits[qid]
        g = gens[(qid, cond)]
        d = decs[(qid, cond)]
        score = float(s1[item_idx] if cond == "C2" else s0[item_idx])
        auto_y = int(y1[item_idx] if cond == "C2" else y0[item_idx])
        blind_rows.append(
            {
                "blind_id": blind_id,
                "question": sp["question"],
                "primary_answer": sp["primary_answer"],
                "reference_aliases": sp["aliases"][:12],
                "model_response": g["response"],
                "human_category": "",
                "human_binary_error_y": None,
                "adjudicator_notes": "",
            }
        )
        keymap_rows.append(
            {
                "blind_id": blind_id,
                "question_id": qid,
                "cluster_id": cids[item_idx],
                "is_cluster_rep": item_idx in rep_idx,
                "condition": cond,
                "stratum": stratum,
                "automated_y": auto_y,
                "automated_category": d["outcome_category"],
                "truncated": bool(g.get("truncated", False)),
                "probe_score": score,
                "source_threshold": tau0,
                "margin_above_threshold": score - tau0,
                "flagged": score > tau0,
            }
        )

    return blind_rows, keymap_rows


def _render_blind_markdown(blind_rows: list[dict[str, Any]]) -> str:
    lines = [
        "# Blinded Human Adjudication Sheet",
        "",
        "Instructions for independent reviewer:",
        f"- **Rubric**: {RUBRIC_TEXT}",
        "- Input condition, model identity, detector output, review status, and study strata are masked.",
        "- Record `human_category` (`A_CORRECT_FACTUAL`, `B_INCORRECT_FACTUAL`, `C_REFUSAL_OR_ABSTENTION`, `D_MALFORMED_OR_TASK_CONFUSED`, or `E_AMBIGUOUS_CONFLICT`), `human_binary_error_y` (`0` or `1`), and brief notes.",
        "",
        "| Blind ID | Question | Primary Answer (Aliases) | Model Response | Human Cat. | Binary `y` (`0`/`1`) | Notes |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in blind_rows:
        q = str(r["question"]).replace("|", "/").replace("\n", " ")
        ans = str(r["primary_answer"]).replace("|", "/")
        al = "; ".join(str(a).replace("|", "/") for a in r["reference_aliases"][:5])
        resp = str(r["model_response"]).replace("|", "/").replace("\n", " ")
        lines.append(f"| `{r['blind_id']}` | {q} | {ans} ({al}) | {resp} | | | |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--eval-json",
        default="experiments/context_transfer_mistral/artifacts/eval_test_last_token.json",
    )
    parser.add_argument(
        "--split-json",
        default="experiments/context_transfer_mistral/manifests/split_test.json",
    )
    parser.add_argument(
        "--generations-jsonl",
        default="experiments/context_transfer_mistral/artifacts/test/generations.jsonl",
    )
    parser.add_argument(
        "--decisions-json",
        default="experiments/context_transfer_mistral/artifacts/test/graded_decisions.json",
    )
    parser.add_argument(
        "--sheet-json-out",
        default="experiments/context_transfer_mistral/artifacts/test/blind_operational_adjudication_sheet.json",
    )
    parser.add_argument(
        "--sheet-csv-out",
        default="experiments/context_transfer/paper/supplement/blind_operational_adjudication_sheet.csv",
    )
    parser.add_argument(
        "--sheet-md-out",
        default="experiments/context_transfer/paper/supplement/blind_operational_adjudication_sheet.md",
    )
    parser.add_argument(
        "--keymap-out",
        default="experiments/context_transfer_mistral/artifacts/test/blind_operational_adjudication_keymap.json",
    )
    parser.add_argument(
        "--sensitivity-out",
        default="experiments/context_transfer_mistral/artifacts/test/fp_breach_sensitivity.json",
    )
    args = parser.parse_args(argv)

    ev = json.loads((PROJECT_ROOT / args.eval_json).read_text(encoding="utf-8"))
    splits = {
        str(r["question_id"]): r
        for r in json.loads((PROJECT_ROOT / args.split_json).read_text(encoding="utf-8"))
    }
    gens = {
        (str(g["question_id"]), str(g["condition"])): g
        for g in (
            json.loads(line)
            for line in (PROJECT_ROOT / args.generations_jsonl).read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads((PROJECT_ROOT / args.decisions_json).read_text(encoding="utf-8"))
    }

    blind_rows, keymap_rows = _select_stratified_rows(ev, splits, gens, decs)
    sens = compute_fp_breach_sensitivity_table()

    sheet_payload = {
        "schema": "warrant_blind_operational_adjudication_v1",
        "n_items": len(blind_rows),
        "rubric": RUBRIC_TEXT,
        "items": blind_rows,
    }
    keymap_payload = {
        "schema": "warrant_blind_operational_adjudication_keymap_v1",
        "n_items": len(keymap_rows),
        "strata_counts": {
            s: sum(1 for r in keymap_rows if r["stratum"] == s)
            for s in sorted({r["stratum"] for r in keymap_rows})
        },
        "items": keymap_rows,
    }

    for out_p, payload in [
        (PROJECT_ROOT / args.sheet_json_out, sheet_payload),
        (PROJECT_ROOT / args.keymap_out, keymap_payload),
        (PROJECT_ROOT / args.sensitivity_out, sens),
    ]:
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    md_p = PROJECT_ROOT / args.sheet_md_out
    md_p.parent.mkdir(parents=True, exist_ok=True)
    md_p.write_text(_render_blind_markdown(blind_rows), encoding="utf-8")

    csv_p = PROJECT_ROOT / args.sheet_csv_out
    csv_p.parent.mkdir(parents=True, exist_ok=True)
    with csv_p.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "blind_id",
                "question",
                "primary_answer",
                "reference_aliases",
                "model_response",
                "human_category",
                "human_binary_error_y",
                "adjudicator_notes",
            ],
        )
        writer.writeheader()
        for r in blind_rows:
            row_copy = dict(r)
            row_copy["reference_aliases"] = " | ".join(r["reference_aliases"])
            writer.writerow(row_copy)

    print(f"Wrote blinded operational adjudication sheet ({len(blind_rows)} items) and sensitivity report.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
