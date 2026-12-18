"""Orchestrate archived-score analyses and write the local ledger."""

from __future__ import annotations

import csv
import json
import platform
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from numpy.random import RandomState

from bga.blocks import decompose
from bga.cohort import (
    EXPERIMENT,
    REPO,
    REFERENCE,
    column,
    load_json,
    paired_rows,
    probe_declaration,
    representatives,
    sha256_file,
)
from bga.figures import figure_blocks, figure_intervals, figure_synthetic_w, figure_w_status, figure_workload
from bga.fit import fit_fold, permute_s1_within_s0_bins, select_c
from bga.freeze import write_fixture
from bga.metrics import auroc, expected_hits, hit_curve, partial_roc_area, percentile_interval, round_decimal
from bga.power_sim import screen_claim_a, screen_claim_b
from bga.render import render_documents
from bga.within import within_question_w


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(value):
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, np.ndarray):
        return _clean(value.tolist())
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_clean(payload), indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)


def _arrays(rows: list[dict]) -> dict[str, np.ndarray]:
    return {
        "y0": column(rows, "y0", np.int64),
        "y1": column(rows, "y1", np.int64),
        "s0": column(rows, "s0", np.float64),
        "s1": column(rows, "s1", np.float64),
        "e0": column(rows, "e0", np.float64),
        "e1": column(rows, "e1", np.float64),
        "groups": np.asarray([str(row["cluster_id"]) for row in rows]),
    }


def _bootstrap_dict(n: int, statistic, n_draws: int, seed: int) -> dict[str, dict]:
    rng = RandomState(seed)
    store: dict[str, list[float]] = {}
    invalid: dict[str, int] = {}
    for _ in range(n_draws):
        idx = rng.randint(0, n, size=n)
        result = statistic(idx)
        for key, value in result.items():
            store.setdefault(key, [])
            invalid.setdefault(key, 0)
            if value is None or not np.isfinite(value):
                invalid[key] += 1
            else:
                store[key].append(float(value))
    out: dict[str, dict] = {}
    for key, draws in store.items():
        summary = {"n_invalid": invalid[key], "n_requested": n_draws, "seed": seed}
        if draws:
            summary.update(percentile_interval(draws))
        else:
            summary.update({"n_valid": 0, "low": None, "high": None, "mean": None, "se": None})
        out[key] = summary
    return out


def _budget_table(y: np.ndarray, s0: np.ndarray, s1: np.ndarray, ks: list[int], seed: int) -> list[dict]:
    def statistic(idx: np.ndarray) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        yy, a, b = y[idx], s0[idx], s1[idx]
        for k in ks:
            if k > yy.size:
                out[f"k{k}_diff"] = None
                continue
            out[f"k{k}_diff"] = expected_hits(yy, b, k) - expected_hits(yy, a, k)
        return out

    boot = _bootstrap_dict(y.size, statistic, 5000, seed)
    rows = []
    for k in ks:
        rows.append(
            {
                "k": k,
                "hits_s0": expected_hits(y, s0, k),
                "hits_s1": expected_hits(y, s1, k),
                "difference": expected_hits(y, s1, k) - expected_hits(y, s0, k),
                "difference_interval": boot[f"k{k}_diff"],
            }
        )
    return rows


def _check_reference_hashes() -> dict:
    listing = (REFERENCE / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    bad = []
    for line in listing:
        if not line.strip():
            continue
        digest, rel = line.split("  ", 1)
        target = REFERENCE / rel[2:] if rel.startswith("./") else REFERENCE / rel
        if not target.is_file() or sha256_file(target) != digest:
            bad.append(rel)
    return {"n_files": len([line for line in listing if line.strip()]), "mismatches": bad}


def _split_audit() -> dict:
    manifest_dir = REPO / "experiments" / "context_transfer" / "manifests"
    partitions: dict[str, set[str]] = {}
    alias_owner: dict[str, set[str]] = {}
    cluster_owner: dict[str, set[str]] = {}
    r1_nonempty = 0
    n_rows = {}
    for path in sorted(manifest_dir.glob("split_*.json")):
        name = path.stem.replace("split_", "")
        rows = json.loads(path.read_text(encoding="utf-8"))
        n_rows[name] = len(rows)
        partitions[name] = set()
        for row in rows:
            qid = str(row["question_id"])
            partitions[name].add(qid)
            cluster_owner.setdefault(str(row["cluster_id"]), set()).add(name)
            if str(row.get("r1_norm") or "").strip():
                r1_nonempty += 1
            for alias in row.get("normalized_aliases") or []:
                token = str(alias).strip().casefold()
                if token:
                    alias_owner.setdefault(token, set()).add(name)
    overlap = {}
    names = list(partitions)
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            shared = partitions[left] & partitions[right]
            if shared:
                overlap[f"{left}|{right}"] = len(shared)
    alias_pairs: dict[str, int] = {}
    for owners in alias_owner.values():
        if len(owners) < 2:
            continue
        ordered = sorted(owners)
        for i, left in enumerate(ordered):
            for right in ordered[i + 1 :]:
                key = f"{left}|{right}"
                alias_pairs[key] = alias_pairs.get(key, 0) + 1
    alias_collisions = sum(1 for owners in alias_owner.values() if len(owners) > 1)
    cluster_collisions = sum(1 for owners in cluster_owner.values() if len(owners) > 1)
    assigned = sum(n_rows.values())
    return {
        "rows": n_rows,
        "assigned_rows": assigned,
        "unique_question_ids": len(set().union(*partitions.values()) if partitions else set()),
        "question_id_overlaps": overlap,
        "normalized_alias_strings_in_more_than_one_partition": alias_collisions,
        "alias_string_partition_pairs": alias_pairs,
        "cluster_ids_in_more_than_one_partition": cluster_collisions,
        "rows_with_nonempty_r1_norm": r1_nonempty,
        "stated_clean_pool": 5302,
        "stated_assigned_slots": 2832,
        "stated_arithmetic_gap": 2470,
        "gap_note": (
            "The assigned manifest rows are the study slots. Their union is not "
            "evidence that the unpublished remainder is unseen."
        ),
    }


def _replay_model(spec: dict, protocol_row: list[float]) -> dict:
    test_rows = representatives(paired_rows(REPO / spec["test"]))
    cal_rows = representatives(paired_rows(REPO / spec["calibration"]))
    test = _arrays(test_rows)
    point = decompose(test["y0"], test["y1"], test["s0"], test["s1"])
    auc_s0_y0 = auroc(test["y0"], test["s0"])
    stored = load_json(REPO / spec["test"])
    stored_d = stored["cluster_representative_eval"]["paired_bootstrap"]["intervals"][
        "delta_auroc_incremental_over_frozen_s0"
    ]
    stored_s1 = stored["cluster_representative_eval"]["paired_bootstrap"]["intervals"]["auroc_c2"]
    stored_s0 = stored["cluster_representative_eval"]["paired_bootstrap"]["intervals"]["auroc_c2_frozen_s0"]

    def d_stat(idx: np.ndarray) -> dict[str, float | None]:
        a1 = auroc(test["y1"][idx], test["s1"][idx])
        a0 = auroc(test["y1"][idx], test["s0"][idx])
        out: dict[str, float | None] = {
            "D": None if a1 is None or a0 is None else a1 - a0,
            "auc_s1": a1,
            "auc_s0": a0,
        }
        try:
            part = decompose(test["y0"][idx], test["y1"][idx], test["s0"][idx], test["s1"][idx])
            for block in part["blocks"]:
                out[str(block["name"])] = None if block["empty"] else float(block["contribution"])
                out[str(block["name"]) + "_empty"] = 1.0 if block["empty"] else 0.0
        except ValueError:
            for name in ("G11_vs_G00", "G01_vs_G00", "G11_vs_G10", "G01_vs_G10"):
                out[name] = None
                out[name + "_empty"] = None
        return out

    boot = _bootstrap_dict(test["y1"].size, d_stat, 5000, 1729)
    rounded = {
        "auc_s0_y0": round_decimal(float(auc_s0_y0)),
        "auc_s0_y1": round_decimal(point["auc_s0_y1"]),
        "auc_s1_y1": round_decimal(point["auc_s1_y1"]),
        "D": round_decimal(point["D"]),
    }
    expected = {
        "auc_s0_y0": protocol_row[0],
        "auc_s0_y1": protocol_row[1],
        "auc_s1_y1": protocol_row[2],
        "D": protocol_row[3],
        "G00": int(protocol_row[4]),
        "G01": int(protocol_row[5]),
        "G10": int(protocol_row[6]),
        "G11": int(protocol_row[7]),
    }
    count_ok = all(point["counts"][key] == expected[key] for key in ("G00", "G01", "G10", "G11"))
    round_ok = all(rounded[key] == expected[key] for key in ("auc_s0_y0", "auc_s0_y1", "auc_s1_y1", "D"))
    interval_gap = max(
        abs(boot["D"]["low"] - stored_d["ci95_low"]),
        abs(boot["D"]["high"] - stored_d["ci95_high"]),
        abs(boot["auc_s1"]["low"] - stored_s1["ci95_low"]),
        abs(boot["auc_s1"]["high"] - stored_s1["ci95_high"]),
        abs(boot["auc_s0"]["low"] - stored_s0["ci95_low"]),
        abs(boot["auc_s0"]["high"] - stored_s0["ci95_high"]),
    )
    return {
        "model": spec["name"],
        "n_test_representatives": len(test_rows),
        "n_calibration_representatives": len(cal_rows),
        "probe": probe_declaration(REPO / spec["probe"]),
        "point": point,
        "auc_s0_y0": auc_s0_y0,
        "rounded": rounded,
        "rounded_auc_difference": round_decimal(point["auc_s1_y1"]) - round_decimal(point["auc_s0_y1"]),
        "protocol": expected,
        "counts_match_protocol": count_ok,
        "rounded_values_match_protocol": round_ok,
        "bootstrap": boot,
        "stored_interval_max_abs_gap": interval_gap,
        "bootstrap_matches_stored_interval": bool(interval_gap < 1e-9),
        "point_gap_vs_stored": abs(float(point["D"]) - float(stored_d["point"])),
        "partial_roc_s0": partial_roc_area(test["y1"], test["s0"]),
        "partial_roc_s1": partial_roc_area(test["y1"], test["s1"]),
        "entropy_auc_e0_y1": auroc(test["y1"], test["e0"]),
        "entropy_auc_e1_y1": auroc(test["y1"], test["e1"]),
        "categories_y1": dict(Counter(str(row["cat1"]) for row in test_rows)),
        "calibration_rows": cal_rows,
        "test_rows": test_rows,
    }


def _fit_model(replay: dict) -> dict:
    cal = _arrays(replay["calibration_rows"])
    test = _arrays(replay["test_rows"])
    y = cal["y1"]
    methods = [
        "static_s0",
        "joint_s0_s1",
        "s1_only",
        "dup_s0",
        "spline_s0",
        "spline_s0_s1",
        "product",
        "static_e0",
        "joint_e0_e1",
    ]
    oof = {}
    eval_rows = {}
    errors = {}
    for kind in methods:
        try:
            chosen = select_c(cal["s0"], cal["s1"], cal["e0"], cal["e1"], y, cal["groups"], kind)
            fitted = fit_fold(kind, cal["s0"], cal["s1"], cal["e0"], cal["e1"], y, float(chosen["selected_C"]))
            logits = fitted.predict(test["s0"], test["s1"], test["e0"], test["e1"])
            from bga.metrics import logit_loss

            row_loss = logit_loss(logits, test["y1"])
            oof[kind] = {
                "selected_C": chosen["selected_C"],
                "oof_mean_loss": chosen["oof_mean_loss"],
                "grid": chosen["grid"],
                "oof_logits": chosen["oof_logits"],
            }
            eval_rows[kind] = {"mean_loss": float(row_loss.mean()), "row_loss": row_loss, "n_iter": int(np.max(fitted.clf.n_iter_)), "n_features": int(np.ravel(fitted.clf.coef_).size)}
        except Exception as exc:  # noqa: BLE001 -- a failed control must stay visible, not be dropped silently
            errors[kind] = f"{type(exc).__name__}: {exc}"
    comparisons = {}
    intervals = {}
    if "static_s0" in eval_rows and "joint_s0_s1" in eval_rows:
        gap = eval_rows["static_s0"]["row_loss"] - eval_rows["joint_s0_s1"]["row_loss"]

        def stat(idx: np.ndarray) -> dict[str, float]:
            return {"L": float(gap[idx].mean())}

        intervals["linear_joint"] = _bootstrap_dict(gap.size, stat, 5000, 1729)["L"]
        comparisons["linear_joint"] = float(gap.mean())
    if "static_s0" in eval_rows and "spline_s0" in eval_rows and "joint_s0_s1" in eval_rows:
        # Flexible static control uses the spline's own loss, not the linear static loss.
        gap_s = eval_rows["spline_s0"]["row_loss"] - eval_rows["joint_s0_s1"]["row_loss"]

        def stat_s(idx: np.ndarray) -> dict[str, float]:
            return {"L": float(gap_s[idx].mean())}

        intervals["joint_minus_spline"] = _bootstrap_dict(gap_s.size, stat_s, 5000, 1729)["L"]
        comparisons["joint_minus_spline_using_L_definition"] = float(gap_s.mean())
    if "spline_s0" in eval_rows and "spline_s0_s1" in eval_rows:
        gap_b = eval_rows["spline_s0"]["row_loss"] - eval_rows["spline_s0_s1"]["row_loss"]

        def stat_b(idx: np.ndarray) -> dict[str, float]:
            return {"L": float(gap_b[idx].mean())}

        intervals["spline_joint"] = _bootstrap_dict(gap_b.size, stat_b, 5000, 1729)["L"]
        comparisons["spline_joint"] = float(gap_b.mean())
    if "static_e0" in eval_rows and "joint_e0_e1" in eval_rows:
        gap_e = eval_rows["static_e0"]["row_loss"] - eval_rows["joint_e0_e1"]["row_loss"]

        def stat_e(idx: np.ndarray) -> dict[str, float]:
            return {"L": float(gap_e[idx].mean())}

        intervals["entropy"] = _bootstrap_dict(gap_e.size, stat_e, 5000, 1729)["L"]
        comparisons["entropy"] = float(gap_e.mean())
    perm_gains = []
    if "static_s0" in oof:
        for draw in range(5):
            scrambled = permute_s1_within_s0_bins(cal["s0"], cal["s1"], n_bins=10, seed=20261217 + draw)
            chosen = select_c(cal["s0"], scrambled, cal["e0"], cal["e1"], y, cal["groups"], "joint_s0_s1")
            perm_gains.append(float(oof["static_s0"]["oof_mean_loss"] - chosen["oof_mean_loss"]))
    leakage = _leakage_check(cal)
    public_oof = {
        kind: {key: value for key, value in payload.items() if key != "oof_logits"}
        for kind, payload in oof.items()
    }
    public_eval = {
        kind: {key: value for key, value in payload.items() if key != "row_loss"}
        for kind, payload in eval_rows.items()
    }
    return {
        "oof": public_oof,
        "evaluation_cr829": public_eval,
        "comparisons": comparisons,
        "intervals": intervals,
        "permutation_oof_joint_gain": perm_gains,
        "permutation_note": "Five within-decile permutations on calibration. Bins are coarse, so residual dependence can remain.",
        "scaler_leakage_check": leakage,
        "method_errors": errors,
        "oof_logits": {kind: payload["oof_logits"] for kind, payload in oof.items()},
        "question_ids": [str(row["question_id"]) for row in replay["calibration_rows"]],
        "y1": y,
    }


def _leakage_check(cal: dict[str, np.ndarray]) -> dict[str, object]:
    groups = cal["groups"]
    from bga.fit import fixed_folds

    train, test = fixed_folds(groups)[0]
    first = fit_fold("static_s0", cal["s0"][train], cal["s1"][train], cal["e0"][train], cal["e1"][train], cal["y1"][train], 1.0)
    mutated_s0 = cal["s0"].copy()
    mutated_s0[test] = mutated_s0[test] + 50.0
    second = fit_fold(
        "static_s0",
        mutated_s0[train],
        cal["s1"][train],
        cal["e0"][train],
        cal["e1"][train],
        cal["y1"][train],
        1.0,
    )
    same = bool(
        np.allclose(first.scaler.mean_, second.scaler.mean_)
        and np.allclose(first.clf.coef_, second.clf.coef_)
    )
    return {"unchanged_when_heldout_scores_move": same, "fold_size_train": int(train.size)}


def _work(replay: dict, conditional_ks: list[int] | None) -> dict:
    test = _arrays(replay["test_rows"])
    n = test["y1"].size
    ks = [max(1, int(np.floor(frac * n))) for frac in (0.01, 0.05, 0.10)]
    table = _budget_table(test["y1"], test["s0"], test["s1"], ks, 1729)
    conditional = None
    if conditional_ks:
        mask = test["y0"] == 0
        conditional = {
            "n": int(mask.sum()),
            "population": "originally_correct_y0_equals_0",
            "budgets": _budget_table(test["y1"][mask], test["s0"][mask], test["s1"][mask], conditional_ks, 1729),
            "curve_s0": hit_curve(test["y1"][mask], test["s0"][mask]),
            "curve_s1": hit_curve(test["y1"][mask], test["s1"][mask]),
        }
    def pauc_stat(idx: np.ndarray) -> dict[str, float | None]:
        p0 = partial_roc_area(test["y1"][idx], test["s0"][idx])
        p1 = partial_roc_area(test["y1"][idx], test["s1"][idx])
        if p0 is None or p1 is None:
            return {"partial_difference": None}
        return {"partial_difference": p1 - p0}

    return {
        "review_fraction_budgets": table,
        "review_fraction_note": "k = max(1, floor(fraction × n)). This is a review budget, not an FPR.",
        "conditional": conditional,
        "partial_difference_interval": _bootstrap_dict(n, pauc_stat, 2000, 1729)["partial_difference"],
        "curve_s0": hit_curve(test["y1"], test["s0"]),
        "curve_s1": hit_curve(test["y1"], test["s1"]),
    }


def _instruction(spec: dict, base_rows: list[dict]) -> dict | None:
    path = spec.get("instruction")
    if not path or not (REPO / path).is_file():
        return None
    ctrl = {str(row["question_id"]): row for row in representatives(paired_rows(REPO / path))}
    base = {str(row["question_id"]): row for row in base_rows}
    shared = sorted(set(base) & set(ctrl))
    if not shared:
        return {"status": "NO_SHARED_IDS"}
    delta = np.asarray(
        [
            (int(ctrl[qid]["y1"]) - int(ctrl[qid]["y0"])) - (int(base[qid]["y1"]) - int(base[qid]["y0"]))
            for qid in shared
        ],
        dtype=np.float64,
    )

    def stat(idx: np.ndarray) -> dict[str, float]:
        return {"change": float(delta[idx].mean())}

    boot = _bootstrap_dict(delta.size, stat, 2000, 1729)["change"]
    return {
        "status": "EXPLORATORY_ARCHIVED_TEST",
        "n_shared": len(shared),
        "point": float(delta.mean()),
        "low": boot["low"],
        "high": boot["high"],
        "meaning": "Change in the paired C2−C0 failure gap after the archived instruction-control prompts.",
    }


def _blind_audit() -> dict:
    path = REPO / "experiments" / "context_transfer" / "paper" / "supplement" / "blind_operational_adjudication_sheet.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    forbidden = {"s0", "s1", "score", "threshold", "hypothesis", "auroc", "stratum"}
    leaked = [field for field in fields if field.casefold() in forbidden]
    human_cols = [field for field in fields if field.startswith("human_") or field.startswith("adjudicator")]
    filled = 0
    for row in rows:
        if any(str(row.get(col) or "").strip() for col in human_cols):
            filled += 1
    return {
        "n_rows": len(rows),
        "columns": fields,
        "forbidden_columns_present": leaked,
        "human_fields_filled": filled,
        "grader_identifiers": "absent",
        "status": "BLOCKED",
        "reason": "The sheet has no completed human grades. An agent cannot adjudicate or sign it.",
    }


def _environment() -> dict:
    import scipy
    import sklearn

    usage = shutil.disk_usage(REPO)
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu_count": __import__("os").cpu_count(),
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "sklearn": sklearn.__version__,
        "gpu": "not_visible",
        "nvidia_smi": shutil.which("nvidia-smi"),
        "disk_free_gb": round(usage.free / (1024**3), 2),
        "harness_pins": "numpy==2.3.5 scipy==1.17.0 scikit-learn==1.8.0",
        "pin_note": "Pins were not installed. Replay uses the installed versions and compares stored intervals directly.",
    }


def _specs() -> list[dict]:
    return [
        {
            "name": "Qwen2.5-7B-Instruct",
            "test": "experiments/context_transfer/artifacts/eval_test_last_token.json",
            "calibration": "experiments/context_transfer/artifacts/eval_calibration_last_token.json",
            "probe": "experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json",
            "instruction": "experiments/context_transfer/artifacts/eval_test_instr_ctrl_last_token_C0_ctrl_vs_C2_ctrl.json",
            "conditional_ks": None,
        },
        {
            "name": "Mistral-7B-Instruct-v0.3",
            "test": "experiments/context_transfer_mistral/artifacts/eval_test_last_token.json",
            "calibration": "experiments/context_transfer_mistral/artifacts/eval_calibration_last_token.json",
            "probe": "experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json",
            "instruction": None,
            "conditional_ks": [15, 60],
        },
    ]


def run_all() -> dict:
    results = EXPERIMENT / "results"
    figures = EXPERIMENT / "figures"
    reports = EXPERIMENT / "reports"
    for directory in (results, figures, reports):
        directory.mkdir(parents=True, exist_ok=True)
    protocol = load_json(REFERENCE / "protocol.json")
    specs = _specs()
    inventory = {
        "generated_utc": _now(),
        "reference_hashes": _check_reference_hashes(),
        "splits": _split_audit(),
        "environment": _environment(),
        "layer_hook": {
            "code": "experiments/context_transfer/src/extraction.py registers blocks[layer_idx - 1]",
            "stored_num_hidden_layers": None,
            "paper_phrase": "L26 described as 81% in a 28-block network",
            "arithmetic_under_the_papers_28_block_premise": "26/28 = 0.9286, which is not 0.81",
            "action": "Weights stay labeled L26. The 81% sentence is not corrected into a new layer id.",
        },
        "missing_inputs": [
            "activation matrices required to refit the source probe",
            "a local GPU and pinned model snapshots for generation replay",
            "K=4 screened passages with generation records",
            "separately executed 128-token generations",
            "a fresh entity list shown to be disjoint from every historical exposure, including the unassigned remainder",
            "PopQA rows with overlap removal",
            "two human graders and a tie-breaker",
            "an independent custodian outside this filesystem",
        ],
    }
    write_json(results / "inventory.json", inventory)

    replays = []
    fits = []
    works = []
    instructions = []
    hard_fail = []
    for spec in specs:
        replay = _replay_model(spec, protocol["historical"][spec["name"]])
        if not replay["counts_match_protocol"] or not replay["rounded_values_match_protocol"]:
            hard_fail.append(spec["name"] + " protocol mismatch")
        if not replay["bootstrap_matches_stored_interval"]:
            hard_fail.append(spec["name"] + f" bootstrap gap {replay['stored_interval_max_abs_gap']}")
        if replay["point_gap_vs_stored"] > 1e-9:
            hard_fail.append(spec["name"] + f" point gap {replay['point_gap_vs_stored']}")
        fitted = _fit_model(replay)
        if not fitted["scaler_leakage_check"]["unchanged_when_heldout_scores_move"]:
            hard_fail.append(spec["name"] + " scaler leakage check failed")
        work = _work(replay, spec["conditional_ks"])
        instr = _instruction(spec, replay["test_rows"])
        # Drop row objects before serialization.
        replay_public = {key: value for key, value in replay.items() if key not in {"calibration_rows", "test_rows"}}
        replays.append(replay_public)
        fit_public = {key: value for key, value in fitted.items() if key not in {"oof_logits", "y1"}}
        fit_public["question_ids_sha256"] = __import__("hashlib").sha256(
            "\n".join(fitted["question_ids"]).encode("utf-8")
        ).hexdigest()
        fits.append({"model": spec["name"], **fit_public})
        works.append({"model": spec["name"], **{k: v for k, v in work.items() if not str(k).startswith("curve")}})
        instructions.append({"model": spec["name"], "instruction": instr})
        write_json(
            results / f"oof_{spec['name'].split('-')[0].lower()}.json",
            {
                "question_id": fitted["question_ids"],
                "y1": fitted["y1"],
                "logits": fitted["oof_logits"],
            },
        )
        if spec["name"].startswith("Qwen"):
            qwen_full = work
        else:
            mistral_full = work

    cal_pools = {}
    for spec in specs:
        rows = representatives(paired_rows(REPO / spec["calibration"]))
        arr = _arrays(rows)
        cal_pools[spec["name"]] = (arr["s0"], arr["y1"], arr["s1"])
    power_d = screen_claim_a(
        {name: (values[0], values[1]) for name, values in cal_pools.items()},
        n_population=3000,
        n_sample=829,
        n_studies=1000,
        n_boot=120,
        seed=20261217,
    )
    power_l = {
        name: {
            "null": screen_claim_b(s0, s1, y, n_sample=400, n_studies=1000, n_boot=80, seed=20261217, permute_null=True),
            "empirical_resample": screen_claim_b(s0, s1, y, n_sample=400, n_studies=1000, n_boot=80, seed=20261218, permute_null=False),
        }
        for name, (s0, y, s1) in cal_pools.items()
    }
    fixture = write_fixture(results / "freeze_fixture")
    blind = _blind_audit()
    synthetic_w = _synthetic_w()
    bundle = {
        "generated_utc": _now(),
        "study_id": "bga-archived-replay-2026-12-17",
        "inventory": inventory,
        "replay": replays,
        "fit": fits,
        "workload": works,
        "instruction": instructions,
        "power_claim_a": power_d,
        "power_claim_b": power_l,
        "freeze_fixture": fixture,
        "blind": blind,
        "synthetic_w": synthetic_w,
        "hard_fail": hard_fail,
        "gates": _gates(replays, fits, hard_fail, power_d),
    }
    write_json(results / "bundle.json", bundle)
    figure_intervals(figures / "fig1_intervals.png", _interval_rows(fits, replays))
    figure_blocks(
        figures / "fig2_blocks.png",
        [{"model": item["model"], "blocks": item["point"]["blocks"]} for item in replays],
    )
    figure_workload(
        figures / "fig3_workload.png",
        [
            {
                "title": "All CR_829 questions, Qwen",
                "k": list(range(1, len(qwen_full["curve_s0"]) + 1)),
                "hits_s0": qwen_full["curve_s0"],
                "hits_s1": qwen_full["curve_s1"],
            },
            {
                "title": "Mistral, originally correct",
                "k": list(range(1, len(mistral_full["conditional"]["curve_s0"]) + 1)),
                "hits_s0": mistral_full["conditional"]["curve_s0"],
                "hits_s1": mistral_full["conditional"]["curve_s1"],
            },
        ],
    )
    change_rates = [
        (item["point"]["counts"]["G01"] + item["point"]["counts"]["G10"]) / item["point"]["n"] for item in replays
    ]
    instr_gap = next((item["instruction"] for item in instructions if item["instruction"]), None)
    figure_w_status(
        figures / "fig4_w_status.png",
        {"single_passage_change_rate": float(np.mean(change_rates)), "instruction_gap_change": instr_gap},
    )
    figure_synthetic_w(
        figures / "figA_synthetic_w.png",
        synthetic_w["static"],
        synthetic_w["positive"],
        synthetic_w["negative"],
    )
    render_documents(bundle, reports, EXPERIMENT / "manuscript")
    _append_worklog(bundle)
    if hard_fail:
        raise SystemExit("invariant failure: " + "; ".join(hard_fail))
    return bundle


def _synthetic_w() -> dict[str, float]:
    questions = ["q1", "q1", "q1", "q1", "q2", "q2", "q2", "q2"]
    labels = np.array([1, 1, 0, 0, 1, 0, 1, 0])
    positive = np.array([0.9, 0.8, 0.2, 0.1, 0.7, 0.2, 0.6, 0.3])
    static = np.array([0.4, 0.4, 0.4, 0.4, -1.0, -1.0, -1.0, -1.0])
    return {
        "static": float(within_question_w(questions, labels, static)["W"]),
        "positive": float(within_question_w(questions, labels, positive)["W"]),
        "negative": float(within_question_w(questions, labels, -positive)["W"]),
        "offset_unchanged": bool(
            within_question_w(questions, labels, positive + np.array([5, 5, 5, 5, -3, -3, -3, -3]))["W"]
            == within_question_w(questions, labels, positive)["W"]
        ),
        "undefined_when_stable": within_question_w(["q"] * 4, np.ones(4, dtype=int), positive[:4])["defined"] is False,
    }


def _interval_rows(fits: list[dict], replays: list[dict]) -> list[dict]:
    rows = []
    for replay in replays:
        boot = replay["bootstrap"]["D"]
        rows.append(
            {
                "family": "D",
                "name": replay["model"].split("-")[0],
                "point": replay["point"]["D"],
                "low": boot["low"],
                "high": boot["high"],
                "color": "C0" if replay["model"].startswith("Qwen") else "C1",
            }
        )
    for fit in fits:
        if "linear_joint" not in fit["intervals"]:
            continue
        interval = fit["intervals"]["linear_joint"]
        rows.append(
            {
                "family": "L",
                "name": fit["model"].split("-")[0] + " linear",
                "point": fit["comparisons"]["linear_joint"],
                "low": interval["low"],
                "high": interval["high"],
                "color": "C0" if fit["model"].startswith("Qwen") else "C1",
            }
        )
        if "spline_joint" in fit["intervals"]:
            interval = fit["intervals"]["spline_joint"]
            rows.append(
                {
                    "family": "L",
                    "name": fit["model"].split("-")[0] + " spline",
                    "point": fit["comparisons"]["spline_joint"],
                    "low": interval["low"],
                    "high": interval["high"],
                    "color": "C2" if fit["model"].startswith("Qwen") else "C3",
                }
            )
    return rows


def _gates(replays: list[dict], fits: list[dict], hard_fail: list[str], power_d: dict) -> dict:
    numeric = all(item["counts_match_protocol"] and item["rounded_values_match_protocol"] and item["bootstrap_matches_stored_interval"] for item in replays)
    return {
        "B0_counts_and_rounding": "PASS" if numeric else "FAIL",
        "B1_full_reconstruction": "BLOCKED",
        "B1_reason": "Unrounded scores and the recorded probe declaration replay the published table, but activations, GPU generation, and grader re-execution are absent. A numeric match does not pass B1.",
        "B2_synthetic_controls": "PASS" if not hard_fail else "FAIL",
        "B3_exploratory_fit": "RUN_ON_PREVIOUSLY_SEEN_ROWS",
        "B4_fresh_confirmation": "LOCKED",
        "claim_A_fresh": "BLOCKED",
        "claim_B_fresh": "BLOCKED",
        "E3_inference": "BLOCKED",
        "E4_within_question_real": "BLOCKED",
        "E5_human_grades": "BLOCKED",
        "E6_external_popqa": "BLOCKED",
        "publication": "NOT_CLEARED",
        "hard_fail": hard_fail,
        "power_screen_is_not_clearance": True,
        "power_claim_a_label": power_d.get("label"),
    }


def _append_worklog(bundle: dict) -> None:
    path = EXPERIMENT / "WORKLOG.jsonl"
    n_prior = 0
    if path.exists():
        n_prior = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    record = {
        "attempt_id": f"A{n_prior:03d}",
        "timestamp_utc": bundle["generated_utc"],
        "stage": "E0-E6",
        "actor": "local_programme",
        "action": "Archived-score replay, exploratory fit, synthetic planning",
        "command": "python -m bga run-all",
        "status": "FAIL" if bundle["hard_fail"] else "COMPLETED_WITH_BLOCKED_GATES",
        "details": "Fresh confirmation, GPU generation, K=4 passages, human grading, and PopQA remain blocked.",
    }
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")


def run_power_screen(
    n_studies: int,
    *,
    seed: int = 20261217,
    n_boot: int = 120,
    n_jobs: int = 1,
    with_claim_b: bool = False,
) -> dict:
    """Run the planning Monte Carlo at the protocol count and save it separately.

    These are synthetic simulations, not model measurements. The screen is a
    planning device and never clears a claim or the publication gate.
    """
    if n_studies < 1:
        raise ValueError("n_studies must be positive")
    results_dir = EXPERIMENT / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    cal_pools = {}
    for spec in _specs():
        rows = representatives(paired_rows(REPO / spec["calibration"]))
        arr = _arrays(rows)
        cal_pools[spec["name"]] = (arr["s0"], arr["y1"], arr["s1"])
    power_d = screen_claim_a(
        {name: (values[0], values[1]) for name, values in cal_pools.items()},
        n_population=3000,
        n_sample=829,
        n_studies=n_studies,
        n_boot=n_boot,
        seed=seed,
        n_jobs=n_jobs,
    )
    payload: dict[str, object] = {
        "generated_utc": _now(),
        "environment": _environment(),
        "label": "SYNTHETIC_PLANNING",
        "power_claim_a": _clean(power_d),
    }
    if with_claim_b:
        payload["power_claim_b"] = {
            name: {
                "null": _clean(screen_claim_b(s0, s1, y, n_sample=400, n_studies=n_studies, n_boot=80, seed=seed, permute_null=True)),
                "empirical_resample": _clean(screen_claim_b(s0, s1, y, n_sample=400, n_studies=n_studies, n_boot=80, seed=seed + 1, permute_null=False)),
            }
            for name, (s0, y, s1) in cal_pools.items()
        }
    out = results_dir / f"power_screen_{n_studies}.json"
    write_json(out, payload)
    reports_dir = EXPERIMENT / "reports"
    figures_dir = EXPERIMENT / "figures"
    reports_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)
    from bga.figures import figure_power_screen
    from bga.render import render_power_screen

    (reports_dir / f"power_screen_{n_studies}.md").write_text(render_power_screen(payload), encoding="utf-8", newline="\n")
    figure_power_screen(figures_dir / f"fig_power_screen_{n_studies}.png", payload)
    path = EXPERIMENT / "WORKLOG.jsonl"
    n_prior = 0
    if path.exists():
        n_prior = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    record = {
        "attempt_id": f"A{n_prior:03d}",
        "timestamp_utc": payload["generated_utc"],
        "stage": "E6-planning",
        "actor": "local_programme",
        "action": f"Synthetic planning screen at {n_studies} studies (claim A" + (", claim B" if with_claim_b else "") + ")",
        "command": f"python -m bga power-screen --n-studies {n_studies} --seed {seed} --n-boot {n_boot}",
        "status": "SYNTHETIC_ONLY",
        "output": str(out.relative_to(EXPERIMENT)).replace("\\", "/"),
        "details": "Planning device only; does not clear claim A, claim B, or the publication gate.",
    }
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")
    return payload


def run_subgroup_screen(
    *,
    n_reps: int = 200,
    seed: int = 20261217,
) -> dict:
    """Run the matched pooled-AUROC subgroup screen and write a local note.

    Synthetic construction labeled SYNTHETIC_PLANNING plus an archived
    descriptive table. Writes results/subgroup_screen.json and
    reports/subgroup_screen_note.md only; never touches the bundle, the
    publication ledger, or clearance.
    """
    from bga.subgroup_sim import archived_subgroup_table, render_subgroup_figure, render_subgroup_note, run_subgroup_screen as screen

    results_dir = EXPERIMENT / "results"
    reports_dir = EXPERIMENT / "reports"
    results_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)
    screens: dict[str, object] = {}
    archived: list[dict[str, object]] = []
    for spec in _specs():
        rows = representatives(paired_rows(REPO / spec["calibration"]))
        arr = _arrays(rows)
        cluster_ids = [str(r["cluster_id"]) for r in rows]
        screens[spec["name"]] = screen(
            arr["s0"],
            arr["y1"],
            cluster_ids,
            n_reps=n_reps,
            seed=seed,
        )
        test_rows = representatives(paired_rows(REPO / spec["test"]))
        table = archived_subgroup_table(test_rows, seed=seed)
        table["model"] = spec["name"]
        archived.append(table)
    payload: dict[str, object] = {
        "generated_utc": _now(),
        "environment": _environment(),
        "label": "SYNTHETIC_PLANNING",
        "screens": screens,
        "archived_descriptive": archived,
        "publication_clearance_changed": False,
    }
    out = results_dir / "subgroup_screen.json"
    write_json(out, payload)
    note = reports_dir / "subgroup_screen_findings.md"
    note.write_text(render_subgroup_note(screens[_specs()[0]["name"]], archived), encoding="utf-8", newline="\n")
    figures_dir = EXPERIMENT / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    render_subgroup_figure(payload, figures_dir / "fig_subgroup_screen.png")
    path = EXPERIMENT / "WORKLOG.jsonl"
    n_prior = 0
    if path.exists():
        n_prior = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    record = {
        "attempt_id": f"A{n_prior:03d}",
        "timestamp_utc": payload["generated_utc"],
        "stage": "E6-planning",
        "actor": "local_programme",
        "action": f"Synthetic subgroup-ranking screen at {n_reps} replications plus archived descriptive table",
        "command": f"python -m bga subgroup-screen --n-reps {n_reps} --seed {seed}",
        "status": "SYNTHETIC_ONLY",
        "output": str(out.relative_to(EXPERIMENT)).replace("\\", "/"),
        "details": "Local note only; does not change publication clearance, claim A, or claim B.",
    }
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")
    return payload
