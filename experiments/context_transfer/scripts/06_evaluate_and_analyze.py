"""Stage 11-14: Frozen paired evaluation, transition diagnostics, decompositions, and recovery."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.calibration import flag_scores
from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.data_lineage import (
    select_cluster_representative_indices,
)
from experiments.context_transfer.src.decomposition import compute_fpr_recall_decomposition
from experiments.context_transfer.src.metrics import (
    evaluate_h1_and_recall_decline,
    evaluate_operating_metrics,
    paired_bootstrap_metrics,
)
from experiments.context_transfer.src.probes import LinearProbeWithLogits
from experiments.context_transfer.src.recovery import (
    evaluate_target_recalibration,
    evaluate_unlabeled_centering_heuristic,
    supervision_cost_sweep,
)
from experiments.context_transfer.src.transitions import (
    analyze_linear_projection,
    analyze_transitions,
    evaluate_static_vs_dynamic_models,
    fit_linear_residualizer,
    fit_static_vs_dynamic_models,
)


def _resolve_feature_path(
    artifacts_dir: Path, partition: str, qid: str, condition: str, recorded: str
) -> Path:
    rec = Path(recorded)
    if rec.is_file():
        return rec
    local = artifacts_dir / partition / "pooled_chunks" / f"{qid}__{condition}.npz"
    if local.is_file():
        return local
    raise FileNotFoundError(
        f"Missing pooled feature file for ({partition}, {qid}, {condition}): tried {rec} and {local}"
    )


def _load_paired_partition(
    manifests_dir: Path,
    artifacts_dir: Path,
    partition: str,
    layer: int,
    strategy: str,
    cond0: str = "C0",
    cond1: str = "C2",
    split_partition: str | None = None,
) -> dict[str, Any]:
    split_name = split_partition or partition
    split_rows = {
        str(r["question_id"]): r
        for r in json.loads((manifests_dir / f"split_{split_name}.json").read_text(encoding="utf-8"))
    }
    decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads(
            (artifacts_dir / partition / "graded_decisions.json").read_text(encoding="utf-8")
        )
    }
    gen_map = {}
    with (artifacts_dir / partition / "generations.jsonl").open("r", encoding="utf-8", newline="\n") as fh:
        for line in fh:
            if line.strip():
                g = json.loads(line)
                gen_map[(str(g["question_id"]), str(g["condition"]))] = g

    qids, cids, y0, y1, cat0, cat1, X0, X1 = [], [], [], [], [], [], [], []
    ent0, ent1, vc0, vc1 = [], [], [], []
    missing_slots = 0

    for qid in sorted(split_rows):
        d0 = decs.get((qid, cond0))
        d1 = decs.get((qid, cond1))
        g0 = gen_map.get((qid, cond0))
        g1 = gen_map.get((qid, cond1))
        if (
            d0 is None
            or d1 is None
            or g0 is None
            or g1 is None
            or d0["label"] is None
            or d1["label"] is None
        ):
            missing_slots += 1
            continue
        f0 = np.load(
            _resolve_feature_path(artifacts_dir, partition, qid, cond0, str(g0["feature_file"]))
        )[f"L{layer}__{strategy}"].astype(np.float64)
        f1 = np.load(
            _resolve_feature_path(artifacts_dir, partition, qid, cond1, str(g1["feature_file"]))
        )[f"L{layer}__{strategy}"].astype(np.float64)
        qids.append(qid)
        cids.append(str(split_rows[qid]["cluster_id"]))
        y0.append(int(d0["label"]))
        y1.append(int(d1["label"]))
        cat0.append(str(d0.get("outcome_category", "UNKNOWN")))
        cat1.append(str(d1.get("outcome_category", "UNKNOWN")))
        X0.append(f0)
        X1.append(f1)
        ent0.append(g0.get("first_token_entropy", np.nan))
        ent1.append(g1.get("first_token_entropy", np.nan))
        vc0.append(g0.get("verbalized_error_score") if g0.get("verbalized_error_score") is not None else np.nan)
        vc1.append(g1.get("verbalized_error_score") if g1.get("verbalized_error_score") is not None else np.nan)

    return {
        "question_ids": qids,
        "cluster_ids": cids,
        "y0": np.asarray(y0, dtype=np.int64),
        "y1": np.asarray(y1, dtype=np.int64),
        "cat0": cat0,
        "cat1": cat1,
        "X0": np.vstack(X0),
        "X1": np.vstack(X1),
        "ent0": np.asarray(ent0, dtype=np.float64),
        "ent1": np.asarray(ent1, dtype=np.float64),
        "vc0": np.asarray(vc0, dtype=np.float64),
        "vc1": np.asarray(vc1, dtype=np.float64),
        "missing_slots": np.array([missing_slots], dtype=np.int64),
    }


def _subgroup_transition_breakdown(
    y0: np.ndarray,
    y1: np.ndarray,
    cat0: list[str],
    cat1: list[str],
    s0: np.ndarray,
    s1: np.ndarray,
    ent0: np.ndarray,
    ent1: np.ndarray,
) -> dict[str, Any]:
    """Stratify G01/G10 score and entropy behavior by outcome category (§6 transparency)."""
    d = s1 - s0
    d_ent = ent1 - ent0
    out: dict[str, Any] = {
        "c0_category_counts": dict(sorted(Counter(cat0).items())),
        "c2_category_counts": dict(sorted(Counter(cat1).items())),
        "g01_by_c2_category": {},
        "g10_by_c0_category": {},
    }
    g01_idx = [i for i in range(y0.size) if y0[i] == 0 and y1[i] == 1]
    for cat in sorted({cat1[i] for i in g01_idx}):
        idxs = np.array([i for i in g01_idx if cat1[i] == cat], dtype=np.int64)
        e_valid = np.isfinite(d_ent[idxs])
        out["g01_by_c2_category"][cat] = {
            "n": int(idxs.size),
            "mean_s0": float(np.mean(s0[idxs])),
            "mean_s1": float(np.mean(s1[idxs])),
            "mean_d": float(np.mean(d[idxs])),
            "frac_d_gt_0": float(np.mean(d[idxs] > 0.0)),
            "mean_ent0": float(np.mean(ent0[idxs][e_valid])) if np.any(e_valid) else None,
            "mean_ent1": float(np.mean(ent1[idxs][e_valid])) if np.any(e_valid) else None,
            "mean_d_ent": float(np.mean(d_ent[idxs][e_valid])) if np.any(e_valid) else None,
            "frac_d_ent_gt_0": float(np.mean(d_ent[idxs][e_valid] > 0.0)) if np.any(e_valid) else None,
        }
    g10_idx = [i for i in range(y0.size) if y0[i] == 1 and y1[i] == 0]
    for cat in sorted({cat0[i] for i in g10_idx}):
        idxs = np.array([i for i in g10_idx if cat0[i] == cat], dtype=np.int64)
        e_valid = np.isfinite(d_ent[idxs])
        out["g10_by_c0_category"][cat] = {
            "n": int(idxs.size),
            "mean_s0": float(np.mean(s0[idxs])),
            "mean_s1": float(np.mean(s1[idxs])),
            "mean_d": float(np.mean(d[idxs])),
            "frac_d_lt_0": float(np.mean(d[idxs] < 0.0)),
            "mean_ent0": float(np.mean(ent0[idxs][e_valid])) if np.any(e_valid) else None,
            "mean_ent1": float(np.mean(ent1[idxs][e_valid])) if np.any(e_valid) else None,
            "mean_d_ent": float(np.mean(d_ent[idxs][e_valid])) if np.any(e_valid) else None,
            "frac_d_ent_lt_0": float(np.mean(d_ent[idxs][e_valid] < 0.0)) if np.any(e_valid) else None,
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--eval-partition", default="pilot")
    parser.add_argument("--adapter-fit-partition", default=None)
    parser.add_argument("--allow-confirmatory-test", action="store_true")
    parser.add_argument("--skip-recovery", action="store_true")
    parser.add_argument("--strategy", default="last_token")
    parser.add_argument("--cond0", default="C0")
    parser.add_argument("--cond1", default="C2")
    parser.add_argument("--split-partition", default=None)
    parser.add_argument("--source-tag", default="", help="Optional source model tag (e.g. L23).")
    args = parser.parse_args(argv)

    if (args.eval_partition == "test" or args.split_partition == "test") and not args.allow_confirmatory_test:
        raise SystemExit(
            "Refusing to expose confirmatory test partition without --allow-confirmatory-test (Phase 9 lock required)."
        )
    if args.adapter_fit_partition == args.eval_partition and args.eval_partition == "test":
        raise SystemExit("Forbidden: cannot fit adapters/residualizers on confirmatory test partition.")

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    manifests_dir = PROJECT_ROOT / cfg.manifests_dir
    artifacts_dir = PROJECT_ROOT / cfg.artifacts_dir
    tag_suffix = f"_{args.source_tag}" if args.source_tag else ""
    src_art = json.loads(
        (artifacts_dir / "source_model" / f"frozen_source_{args.strategy}{tag_suffix}.json").read_text(
            encoding="utf-8"
        )
    )
    if src_art["np_calibration"]["status"] != "CALIBRATED":
        raise SystemExit("Cannot evaluate operating threshold: NP calibration refused.")

    thr = float(src_art["np_calibration"]["threshold"])
    layer = int(src_art["selected_layer"])
    probe = LinearProbeWithLogits.from_state_dict(src_art["probe_state"])

    eval_data = _load_paired_partition(
        manifests_dir,
        artifacts_dir,
        args.eval_partition,
        layer,
        args.strategy,
        cond0=args.cond0,
        cond1=args.cond1,
        split_partition=args.split_partition,
    )
    y0, y1 = eval_data["y0"], eval_data["y1"]
    s0 = probe.score_logits(eval_data["X0"])
    s1 = probe.score_logits(eval_data["X1"])
    z0 = probe.transform_z(eval_data["X0"])
    z1 = probe.transform_z(eval_data["X1"])

    # Fit or load independent linear residualizers & static+dynamic conditional models
    if args.adapter_fit_partition is not None:
        fit_data = _load_paired_partition(
            manifests_dir,
            artifacts_dir,
            args.adapter_fit_partition,
            layer,
            args.strategy,
            cond0=args.cond0,
            cond1=args.cond1,
        )
        sf0 = probe.score_logits(fit_data["X0"])
        sf1 = probe.score_logits(fit_data["X1"])
        probe_res = fit_linear_residualizer(sf0, sf1 - sf0)
        ent_res = fit_linear_residualizer(fit_data["ent0"], fit_data["ent1"] - fit_data["ent0"])
        cond_models = fit_static_vs_dynamic_models(
            fit_data["y1"],
            sf0,
            sf1 - sf0,
            ent0=fit_data["ent0"],
            d_ent=fit_data["ent1"] - fit_data["ent0"],
            seed=cfg.stats.seed,
        )
        adapter_role = f"INDEPENDENT_FROZEN_FROM_{args.adapter_fit_partition}"
        static_vs_dyn_eval = evaluate_static_vs_dynamic_models(
            cond_models,
            y1,
            s0,
            s1 - s0,
            ent0=eval_data["ent0"],
            d_ent=eval_data["ent1"] - eval_data["ent0"],
            cluster_ids=eval_data["cluster_ids"],
            n_bootstrap=cfg.stats.n_bootstrap,
            seed=cfg.stats.seed,
        )
    else:
        # Exploratory in-sample planning characterization (never allowed for test)
        probe_res = fit_linear_residualizer(s0, s1 - s0)
        ent_res = fit_linear_residualizer(eval_data["ent0"], eval_data["ent1"] - eval_data["ent0"])
        cond_models = fit_static_vs_dynamic_models(
            y1,
            s0,
            s1 - s0,
            ent0=eval_data["ent0"],
            d_ent=eval_data["ent1"] - eval_data["ent0"],
            seed=cfg.stats.seed,
        )
        adapter_role = f"EXPLORATORY_IN_SAMPLE_{args.eval_partition}"
        static_vs_dyn_eval = {
            "status": "SKIPPED_SAME_SPLIT_NO_INDEPENDENT_FIT",
            "note": "Fitted model parameters saved below for frozen downstream evaluation.",
        }

    # Save adapters cleanly whenever fitting on non-test data
    if args.eval_partition != "test" and args.adapter_fit_partition is None:
        (artifacts_dir / "source_model" / f"frozen_adapters_{args.eval_partition}_{args.strategy}.json").write_text(
            json.dumps(
                {
                    "fit_partition": args.eval_partition,
                    "layer": layer,
                    "strategy": args.strategy,
                    "probe_residualizer": probe_res,
                    "entropy_residualizer": ent_res,
                    "static_vs_dynamic_models": cond_models,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    c0_m = evaluate_operating_metrics(
        y0, s0, threshold=thr, low_fpr_max=cfg.stats.low_fpr_max
    )
    c2_m = evaluate_operating_metrics(
        y1, s1, threshold=thr, low_fpr_max=cfg.stats.low_fpr_max
    )
    boot = paired_bootstrap_metrics(
        y0,
        s0,
        y1,
        s1,
        threshold=thr,
        cluster_ids=eval_data["cluster_ids"],
        n_bootstrap=cfg.stats.n_bootstrap,
        seed=cfg.stats.seed,
        min_source_auroc_lower=cfg.stats.min_source_auroc_lower,
        auroc_noninf_margin=cfg.stats.auroc_noninferiority_margin,
    )
    h1_res = evaluate_h1_and_recall_decline(
        y0,
        s0,
        y1,
        s1,
        threshold=thr,
        boot=boot,
        budget_B=cfg.stats.np_budget_B,
        alpha=cfg.stats.alpha,
        auroc_noninf_margin=cfg.stats.auroc_noninferiority_margin,
        recall_decline_margin=cfg.stats.recall_deterioration_margin,
        min_source_auroc_lower=cfg.stats.min_source_auroc_lower,
        source_calibration_summary=src_art.get("np_calibration_all_items", src_art["np_calibration"]),
        is_clustered_dependent=(len(set(eval_data["cluster_ids"])) < y0.size),
    )

    alt_deltas = {
        "question_only_frozen_delta": np.zeros_like(s0),
        "verbalized_confidence_delta": eval_data["vc1"] - eval_data["vc0"],
        "first_token_entropy_delta": eval_data["ent1"] - eval_data["ent0"],
    }
    trans = analyze_transitions(
        y0,
        s0,
        y1,
        s1,
        threshold=thr,
        cluster_ids=eval_data["cluster_ids"],
        n_bootstrap=cfg.stats.n_bootstrap,
        seed=cfg.stats.seed,
        alt_deltas=alt_deltas,
        probe_residualizer=probe_res,
        ent0=eval_data["ent0"],
        ent1=eval_data["ent1"],
        entropy_residualizer=ent_res,
        residualizer_source=adapter_role,
    )
    decomp = compute_fpr_recall_decomposition(
        y0, y1, flag_scores(s0, thr), flag_scores(s1, thr)
    )
    proj = analyze_linear_projection(
        z0, z1, probe.w, probe.b, y0, y1, s0_recorded=s0, s1_recorded=s1
    )
    subgroup_cats = _subgroup_transition_breakdown(
        y0, y1, eval_data["cat0"], eval_data["cat1"], s0, s1, eval_data["ent0"], eval_data["ent1"]
    )

    # Strictly independent cluster-representative sensitivity analysis
    rep_idx = select_cluster_representative_indices(
        eval_data["question_ids"], eval_data["cluster_ids"]
    )
    y0_r, y1_r = y0[rep_idx], y1[rep_idx]
    s0_r, s1_r = s0[rep_idx], s1[rep_idx]
    boot_r = paired_bootstrap_metrics(
        y0_r,
        s0_r,
        y1_r,
        s1_r,
        threshold=thr,
        cluster_ids=None,
        n_bootstrap=cfg.stats.n_bootstrap,
        seed=cfg.stats.seed,
        min_source_auroc_lower=cfg.stats.min_source_auroc_lower,
        auroc_noninf_margin=cfg.stats.auroc_noninferiority_margin,
    )
    trans_r = analyze_transitions(
        y0_r,
        s0_r,
        y1_r,
        s1_r,
        threshold=thr,
        cluster_ids=None,
        n_bootstrap=cfg.stats.n_bootstrap,
        seed=cfg.stats.seed,
        alt_deltas={
            "question_only_frozen_delta": np.zeros_like(s0_r),
            "verbalized_confidence_delta": (eval_data["vc1"] - eval_data["vc0"])[rep_idx],
            "first_token_entropy_delta": (eval_data["ent1"] - eval_data["ent0"])[rep_idx],
        },
        probe_residualizer=probe_res,
        ent0=eval_data["ent0"][rep_idx],
        ent1=eval_data["ent1"][rep_idx],
        entropy_residualizer=ent_res,
        residualizer_source=adapter_role,
    )
    decomp_r = compute_fpr_recall_decomposition(
        y0_r, y1_r, flag_scores(s0_r, thr), flag_scores(s1_r, thr)
    )
    cluster_rep_eval = {
        "primary_confirmatory_estimand": True,
        "estimand_note": "One deterministic outcome-blind representative per entity cluster; weights clusters equally.",
        "n_clusters": len(rep_idx),
        "c0_metrics": evaluate_operating_metrics(
            y0_r, s0_r, threshold=thr, low_fpr_max=cfg.stats.low_fpr_max
        ).to_dict(),
        "c2_metrics": evaluate_operating_metrics(
            y1_r, s1_r, threshold=thr, low_fpr_max=cfg.stats.low_fpr_max
        ).to_dict(),
        "paired_bootstrap": boot_r.to_dict(),
        "h1_and_recall_decline": evaluate_h1_and_recall_decline(
            y0_r,
            s0_r,
            y1_r,
            s1_r,
            threshold=thr,
            boot=boot_r,
            budget_B=cfg.stats.np_budget_B,
            alpha=cfg.stats.alpha,
            auroc_noninf_margin=cfg.stats.auroc_noninferiority_margin,
            recall_decline_margin=cfg.stats.recall_deterioration_margin,
            min_source_auroc_lower=cfg.stats.min_source_auroc_lower,
            source_calibration_summary=src_art.get("np_calibration_cluster_rep", src_art["np_calibration"]),
            is_clustered_dependent=False,
        ),
        "transitions": trans_r,
        "decomposition": decomp_r.to_dict(),
    }

    cal_grad_path = artifacts_dir / "calibration" / "graded_decisions.json"
    if (
        not args.skip_recovery
        and args.cond0 == "C0"
        and args.cond1 == "C2"
        and cal_grad_path.is_file()
    ):
        cal_data = _load_paired_partition(
            manifests_dir,
            artifacts_dir,
            "calibration",
            layer,
            args.strategy,
            cond0=args.cond0,
            cond1=args.cond1,
        )
        s_cal_0 = probe.score_logits(cal_data["X0"])
        s_cal_2 = probe.score_logits(cal_data["X1"])
        # Evaluate BOTH cluster-representative independent NP target recalibration AND all-item
        cal_rep_idx = select_cluster_representative_indices(
            cal_data["question_ids"], cal_data["cluster_ids"]
        )
        recovery_cluster_rep = evaluate_target_recalibration(
            y_cal_c2=cal_data["y1"][cal_rep_idx],
            s_cal_c2=s_cal_2[cal_rep_idx],
            y_test_c2=y1_r,
            s_test_c2=s1_r,
            source_threshold=thr,
            budget_B=cfg.stats.np_budget_B,
            delta=cfg.stats.np_delta,
            cluster_ids_test=None,
            n_bootstrap=cfg.stats.n_bootstrap,
            seed=cfg.stats.seed,
        )
        recovery_all_items = evaluate_target_recalibration(
            y_cal_c2=cal_data["y1"],
            s_cal_c2=s_cal_2,
            y_test_c2=y1,
            s_test_c2=s1,
            source_threshold=thr,
            budget_B=cfg.stats.np_budget_B,
            delta=cfg.stats.np_delta,
            cluster_ids_test=eval_data["cluster_ids"],
            n_bootstrap=cfg.stats.n_bootstrap,
            seed=cfg.stats.seed,
        )
        recovery = {
            "cluster_representative_primary": recovery_cluster_rep,
            "all_items_sensitivity": recovery_all_items,
        }
        cost_sweep = supervision_cost_sweep(
            y_cal_c2=cal_data["y1"][cal_rep_idx],
            s_cal_c2=s_cal_2[cal_rep_idx],
            y_test_c2=y1_r,
            s_test_c2=s1_r,
            budget_B=cfg.stats.np_budget_B,
            delta=cfg.stats.np_delta,
            seed=cfg.stats.seed,
        )
        unlabeled_heuristic = evaluate_unlabeled_centering_heuristic(
            s_cal_c0=s_cal_0,
            s_cal_c2=s_cal_2,
            y_test_c2=y1,
            s_test_c2=s1,
            source_threshold=thr,
        )
    else:
        recovery = {"status": "SKIPPED_NO_TARGET_CALIBRATION_PARTITION"}
        cost_sweep = {"status": "SKIPPED_NO_TARGET_CALIBRATION_PARTITION"}
        unlabeled_heuristic = {"status": "SKIPPED_NO_TARGET_CALIBRATION_PARTITION"}

    out_payload = {
        "partition": args.eval_partition,
        "conditions": [args.cond0, args.cond1],
        "status": "CONFIRMATORY" if args.eval_partition == "test" else "EXPLORATORY_OR_PILOT",
        "strategy": args.strategy,
        "layer": layer,
        "source_threshold": thr,
        "missing_paired_slots_excluded": int(eval_data["missing_slots"][0]),
        "adapter_role": adapter_role,
        "residualizers": {"probe": probe_res, "entropy": ent_res},
        "static_vs_dynamic_eval": static_vs_dyn_eval,
        "c0_metrics": c0_m.to_dict(),
        "c2_metrics": c2_m.to_dict(),
        "paired_bootstrap": boot.to_dict(),
        "h1_and_recall_decline": h1_res,
        "cluster_representative_eval": cluster_rep_eval,
        "transitions": trans,
        "outcome_category_breakdown": subgroup_cats,
        "decomposition": decomp.to_dict(),
        "projection": proj,
        "recovery": recovery,
        "supervision_cost_sweep": cost_sweep,
        "exploratory_unlabeled_centering": unlabeled_heuristic,
        "per_item": {
            "question_ids": eval_data["question_ids"],
            "cluster_ids": eval_data["cluster_ids"],
            "y0": y0.tolist(),
            "y1": y1.tolist(),
            "cat0": eval_data["cat0"],
            "cat1": eval_data["cat1"],
            "s0": s0.tolist(),
            "s1": s1.tolist(),
            "ent0": eval_data["ent0"].tolist(),
            "ent1": eval_data["ent1"].tolist(),
        },
    }
    suffix = "" if (args.cond0 == "C0" and args.cond1 == "C2") else f"_{args.cond0}_vs_{args.cond1}"
    eval_out = artifacts_dir / f"eval_{args.eval_partition}_{args.strategy}{tag_suffix}{suffix}.json"
    eval_out.write_text(json.dumps(out_payload, indent=2), encoding="utf-8")
    print(f"Wrote {eval_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
