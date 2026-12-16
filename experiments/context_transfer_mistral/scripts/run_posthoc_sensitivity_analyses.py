"""Compute post-hoc sensitivity analyses cleanly from retained evaluation & cached activation artifacts.

Covers four reviewer-requested sensitivity / exploratory analyses without running any GPU inference:
1. Practical-margin sensitivity across {0.005, 0.010, 0.020, 0.025} (post-hoc vs locked +0.025).
2. Mistral and Qwen truncation-selection sensitivity (`!trunc_c0 & !trunc_c2`, `!trunc_c2`).
3. Paired 95% bootstrap CIs for all five transition-sensitivity predictors (`d`, `d_resid`, `-s0`, `de`, `de_resid`).
4. Post-hoc exploratory target-trained C2 linear probe fitted strictly on cached `calibration C2` activations.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
from sklearn.model_selection import GroupKFold

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.data_lineage import select_cluster_representative_indices
from experiments.context_transfer.src.metrics import (
    binary_auroc,
    evaluate_operating_metrics,
    paired_bootstrap_metrics,
)
from experiments.context_transfer.src.probes import LinearProbeWithLogits


def _boot_p_less(arr: np.ndarray, margin: float) -> float:
    return float((1 + int(np.sum(arr >= margin))) / (arr.size + 1))


def compute_margin_sensitivity(
    ev_art: dict[str, Any],
    margins: tuple[float, ...] = (0.005, 0.010, 0.020, 0.025),
    *,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Evaluate exact plus-one paired bootstrap exclusion p-values across multiple practical margins."""
    pi = ev_art["per_item"]
    qids = [str(q) for q in pi["question_ids"]]
    cids = [str(c) for c in pi["cluster_ids"]]
    y1 = np.asarray(pi["y1"], dtype=np.int64)
    s0 = np.asarray(pi["s0"], dtype=np.float64)
    s1 = np.asarray(pi["s1"], dtype=np.float64)

    out: dict[str, Any] = {}
    rep = select_cluster_representative_indices(qids, cids)
    for regime, idx, cid_arg in [
        ("CR_829", rep, None),
        ("ALL_1000", list(range(len(qids))), cids),
    ]:
        yy1, ss0, ss1 = y1[idx], s0[idx], s1[idx]
        c_sub = None if cid_arg is None else [cid_arg[i] for i in idx]
        # Single-pass exact cluster-rep paired bootstrap draws for D = AUROC(s1, y1) - AUROC(s0, y1)
        rng = np.random.RandomState(seed)
        if c_sub is None:
            groups = [np.array([i], dtype=np.int64) for i in range(len(idx))]
        else:
            by_cid: dict[str, list[int]] = {}
            for k, c in enumerate(c_sub):
                by_cid.setdefault(str(c), []).append(k)
            groups = [np.asarray(v, dtype=np.int64) for _, v in sorted(by_cid.items())]
        n_g = len(groups)
        d_point = float((binary_auroc(yy1, ss1) or 0.0) - (binary_auroc(yy1, ss0) or 0.0))
        d_draws = []
        for _ in range(n_bootstrap):
            samp = rng.randint(0, n_g, size=n_g)
            b_idx = np.concatenate([groups[g] for g in samp])
            a1 = binary_auroc(yy1[b_idx], ss1[b_idx])
            a0 = binary_auroc(yy1[b_idx], ss0[b_idx])
            if a1 is not None and a0 is not None:
                d_draws.append(a1 - a0)
        d_arr = np.asarray(d_draws, dtype=np.float64)
        ci_low = float(np.percentile(d_arr, 2.5))
        ci_high = float(np.percentile(d_arr, 97.5))
        upper_95 = float(np.percentile(d_arr, 95.0))
        rows = []
        for m in margins:
            rows.append(
                {
                    "margin": float(m),
                    "is_locked_primary_margin": abs(m - 0.025) < 1e-12,
                    "p_one_sided_unadjusted": _boot_p_less(d_arr, float(m)),
                    "rejected_unadjusted_0_05": bool(upper_95 < m),
                }
            )
        out[regime] = {
            "n": len(idx),
            "D_point": d_point,
            "ci95": [ci_low, ci_high],
            "onesided_95_upper": upper_95,
            "mc_floor_1_over_B_plus_1": 1.0 / (n_bootstrap + 1),
            "n_draws": int(d_arr.size),
            "margins": rows,
        }
    return out


def compute_truncation_sensitivity(
    ev_art: dict[str, Any],
    graded_json: Path,
    *,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Compute D and operating metrics under non-truncated pair restrictions (outcome-selected caveat)."""
    decs = {
        (str(d["question_id"]), str(d["condition"])): d
        for d in json.loads(graded_json.read_text(encoding="utf-8"))
    }
    pi = ev_art["per_item"]
    qids = [str(q) for q in pi["question_ids"]]
    cids = [str(c) for c in pi["cluster_ids"]]
    y0 = np.asarray(pi["y0"], dtype=np.int64)
    y1 = np.asarray(pi["y1"], dtype=np.int64)
    s0 = np.asarray(pi["s0"], dtype=np.float64)
    s1 = np.asarray(pi["s1"], dtype=np.float64)
    thr = float(ev_art["source_threshold"])
    t0 = np.asarray([bool(decs[(q, "C0")]["truncated"]) for q in qids], dtype=bool)
    t1 = np.asarray([bool(decs[(q, "C2")]["truncated"]) for q in qids], dtype=bool)

    rep_set = set(select_cluster_representative_indices(qids, cids))

    subsets = {
        "neither_truncated": (~t0) & (~t1),
        "c2_nontruncated": ~t1,
    }
    res: dict[str, Any] = {
        "estimand_caveat": (
            "Conditioning on post-generation non-truncation selects on an outcome-dependent property "
            "and changes the target population; results are secondary selection-sensitivity diagnostics."
        )
    }
    for sub_name, mask in subsets.items():
        sub_out: dict[str, Any] = {}
        for regime in ("CR_829", "ALL_1000"):
            idx = [
                i
                for i in range(len(qids))
                if mask[i] and (regime == "ALL_1000" or i in rep_set)
            ]
            c_sub = None if regime == "CR_829" else [cids[i] for i in idx]
            boot = paired_bootstrap_metrics(
                y0[idx],
                s0[idx],
                y1[idx],
                s1[idx],
                threshold=thr,
                cluster_ids=c_sub,
                n_bootstrap=n_bootstrap,
                seed=seed,
            )
            iv = boot.intervals
            sub_out[regime] = {
                "n_pairs": len(idx),
                "c0_err_prev": float(np.mean(y0[idx])),
                "c2_err_prev": float(np.mean(y1[idx])),
                "auroc_c0": iv["auroc_c0"]["point"],
                "auroc_c2": iv["auroc_c2"]["point"],
                "auroc_c2_frozen_s0": iv["auroc_c2_frozen_s0"]["point"],
                "D_point": iv["delta_auroc_incremental_over_frozen_s0"]["point"],
                "D_ci95": [
                    iv["delta_auroc_incremental_over_frozen_s0"]["ci95_low"],
                    iv["delta_auroc_incremental_over_frozen_s0"]["ci95_high"],
                ],
                "D_onesided_95_upper": iv["delta_auroc_incremental_over_frozen_s0"]["onesided_95_high"],
                "p_excl_0_025": boot.p_values["p_c3_exclusion_lt_margin"],
                "fpr_c0": iv["fpr_c0"]["point"],
                "fpr_c2": iv["fpr_c2"]["point"],
                "recall_c0": iv["recall_c0"]["point"],
                "recall_c2": iv["recall_c2"]["point"],
            }
        res[sub_name] = sub_out
    return res


def compute_transition_predictor_cis(
    ev_art: dict[str, Any],
    *,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Compute paired 95% bootstrap CIs for all five transition predictors on CR_829 (G01 vs G10)."""
    pi = ev_art["per_item"]
    rep = select_cluster_representative_indices(
        [str(q) for q in pi["question_ids"]], [str(c) for c in pi["cluster_ids"]]
    )
    y0 = np.asarray(pi["y0"], dtype=np.int64)[rep]
    y1 = np.asarray(pi["y1"], dtype=np.int64)[rep]
    s0 = np.asarray(pi["s0"], dtype=np.float64)[rep]
    s1 = np.asarray(pi["s1"], dtype=np.float64)[rep]
    e0 = np.asarray(pi["ent0"], dtype=np.float64)[rep]
    e1 = np.asarray(pi["ent1"], dtype=np.float64)[rep]

    rz = ev_art["residualizers"]
    d = s1 - s0
    d_resid = d - (float(rz["probe"]["slope"]) * s0 + float(rz["probe"]["intercept"]))
    de = e1 - e0
    de_resid = de - (float(rz["entropy"]["slope"]) * e0 + float(rz["entropy"]["intercept"]))

    disc = (y0 != y1)
    y_dir = (y1[disc] == 1).astype(np.int64)  # 1 = G01 (new error), 0 = G10 (recovery)
    scores_map = {
        "probe_d": d[disc],
        "probe_d_resid": d_resid[disc],
        "reversed_neg_s0": (-s0)[disc],
        "entropy_de": de[disc],
        "entropy_de_resid": de_resid[disc],
    }

    pts = {k: binary_auroc(y_dir, v) for k, v in scores_map.items()}
    rng = np.random.RandomState(seed)
    draws: dict[str, list[float]] = {k: [] for k in scores_map}
    n_d = int(y_dir.size)
    for _ in range(n_bootstrap):
        idx = rng.randint(0, n_d, size=n_d)
        yy = y_dir[idx]
        for k, v in scores_map.items():
            auc = binary_auroc(yy, v[idx])
            if auc is not None:
                draws[k].append(auc)

    summary = {}
    for k in scores_map:
        arr = np.asarray(draws[k], dtype=np.float64)
        summary[k] = {
            "point": pts[k],
            "ci95_low": float(np.percentile(arr, 2.5)),
            "ci95_high": float(np.percentile(arr, 97.5)),
            "se": float(np.std(arr, ddof=1)),
            "n_g01": int(np.sum(y_dir == 1)),
            "n_g10": int(np.sum(y_dir == 0)),
        }
    return summary


def _load_pooled_matrix(
    pooled_dir: Path,
    qids: list[str],
    condition: str,
    layer: int,
    strategy: str = "last_token",
) -> np.ndarray:
    key = f"L{layer}__{strategy}"
    rows = []
    for qid in qids:
        with np.load(pooled_dir / f"{qid}__{condition}.npz", allow_pickle=False) as z:
            rows.append(np.asarray(z[key], dtype=np.float64))
    return np.vstack(rows)


def run_exploratory_target_c2_probe(
    cfg_path: str,
    *,
    n_bootstrap: int = 5000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Fit post-hoc exploratory target C2 linear probes strictly on cached calibration C2 activations."""
    cfg = load_experiment_config(PROJECT_ROOT / cfg_path)
    art_dir = PROJECT_ROOT / cfg.artifacts_dir
    m_dir = PROJECT_ROOT / cfg.manifests_dir

    # Load calibration C2 labels & cluster IDs
    cal_split = {
        str(r["question_id"]): str(r["cluster_id"])
        for r in json.loads((m_dir / "split_calibration.json").read_text(encoding="utf-8"))
    }
    cal_decs = {
        (str(d["question_id"]), str(d["condition"])): int(d["label"])
        for d in json.loads((art_dir / "calibration/graded_decisions.json").read_text(encoding="utf-8"))
        if str(d["condition"]) == "C2"
    }
    cal_qids = sorted(cal_decs.keys(), key=lambda x: x[0])
    cal_qid_list = [q for q, _ in cal_qids]
    cal_y = np.asarray([cal_decs[k] for k in cal_qids], dtype=np.int64)
    cal_groups = np.asarray([cal_split[q] for q in cal_qid_list])

    ev_frozen = json.loads((art_dir / "eval_test_last_token.json").read_text(encoding="utf-8"))
    frozen_layer = int(ev_frozen["layer"])
    pi = ev_frozen["per_item"]
    test_qids = [str(q) for q in pi["question_ids"]]
    test_cids = [str(c) for c in pi["cluster_ids"]]
    y0 = np.asarray(pi["y0"], dtype=np.int64)
    y1 = np.asarray(pi["y1"], dtype=np.int64)
    s0 = np.asarray(pi["s0"], dtype=np.float64)
    s1_frozen = np.asarray(pi["s1"], dtype=np.float64)
    thr_src = float(ev_frozen["source_threshold"])
    rep = select_cluster_representative_indices(test_qids, test_cids)

    # 5-fold cluster-grouped CV strictly inside calibration C2
    gkf = GroupKFold(n_splits=5)
    splits = list(gkf.split(np.zeros(len(cal_qid_list)), cal_y, groups=cal_groups))

    cv_grid = []
    best_all: tuple[float, int, float] = (-1.0, frozen_layer, 0.001)
    best_same_layer: tuple[float, float] = (-1.0, 0.001)

    for layer in cfg.extraction.layers:
        X_cal = _load_pooled_matrix(art_dir / "calibration/pooled_chunks", cal_qid_list, "C2", int(layer))
        for C in cfg.probe.c_grid:
            oof_scores = np.zeros(len(cal_qid_list), dtype=np.float64)
            for tr_idx, va_idx in splits:
                probe = LinearProbeWithLogits(
                    C=float(C),
                    class_weight=cfg.probe.class_weight,
                    standardize=cfg.probe.standardize,
                    max_iter=cfg.probe.max_iter,
                    solver=cfg.probe.solver,
                    seed=cfg.probe.seed,
                ).fit(X_cal[tr_idx], cal_y[tr_idx])
                oof_scores[va_idx] = probe.score_logits(X_cal[va_idx])
            oof_auc = float(binary_auroc(cal_y, oof_scores) or 0.0)
            cv_grid.append({"layer": int(layer), "C": float(C), "cal_c2_oof_auroc": oof_auc})
            if oof_auc > best_all[0]:
                best_all = (oof_auc, int(layer), float(C))
            if int(layer) == frozen_layer and oof_auc > best_same_layer[0]:
                best_same_layer = (oof_auc, float(C))

    variants = {}
    configs_to_eval = {
        "same_layer_c2_refit": {"layer": frozen_layer, "C": best_same_layer[1], "cal_c2_oof_auroc": best_same_layer[0]},
        "cv_best_layer_c2_refit": {"layer": best_all[1], "C": best_all[2], "cal_c2_oof_auroc": best_all[0]},
    }
    for v_name, spec in configs_to_eval.items():
        l_sel = int(spec["layer"])
        c_sel = float(spec["C"])
        X_cal_full = _load_pooled_matrix(art_dir / "calibration/pooled_chunks", cal_qid_list, "C2", l_sel)
        X_test_c2 = _load_pooled_matrix(art_dir / "test/pooled_chunks", test_qids, "C2", l_sel)
        fitted = LinearProbeWithLogits(
            C=c_sel,
            class_weight=cfg.probe.class_weight,
            standardize=cfg.probe.standardize,
            max_iter=cfg.probe.max_iter,
            solver=cfg.probe.solver,
            seed=cfg.probe.seed,
        ).fit(X_cal_full, cal_y)
        s1_tgt = fitted.score_logits(X_test_c2)

        # Evaluate target-trained probe on test CR_829 against static s0 AND frozen s1_frozen
        boot_vs_s0 = paired_bootstrap_metrics(
            y0[rep],
            s0[rep],
            y1[rep],
            s1_tgt[rep],
            threshold=thr_src,
            cluster_ids=None,
            n_bootstrap=n_bootstrap,
            seed=seed,
        )
        boot_vs_frz = paired_bootstrap_metrics(
            y0[rep],
            s1_frozen[rep],
            y1[rep],
            s1_tgt[rep],
            threshold=thr_src,
            cluster_ids=None,
            n_bootstrap=n_bootstrap,
            seed=seed,
        )
        # Standardized change AUROC (z_target - z_s0 on discordant CR_829 pairs)
        disc_rep = (y0[rep] != y1[rep])
        y_dir = (y1[rep][disc_rep] == 1).astype(np.int64)
        z0 = (s0[rep] - float(np.mean(s0[rep]))) / max(float(np.std(s0[rep])), 1e-12)
        z_t = (s1_tgt[rep] - float(np.mean(s1_tgt[rep]))) / max(float(np.std(s1_tgt[rep])), 1e-12)
        dz_within = binary_auroc(y_dir, (z_t - z0)[disc_rep])

        m_tgt_cr = evaluate_operating_metrics(y1[rep], s1_tgt[rep], threshold=0.0)
        iv = boot_vs_s0.intervals
        variants[v_name] = {
            "status": "POST_HOC_EXPLORATORY_ONLY",
            "selected_layer": l_sel,
            "selected_C": c_sel,
            "cal_c2_n": len(cal_qid_list),
            "cal_c2_oof_auroc": spec["cal_c2_oof_auroc"],
            "test_cr_n": len(rep),
            "auroc_s1_target": iv["auroc_c2"]["point"],
            "auroc_s1_target_ci95": [iv["auroc_c2"]["ci95_low"], iv["auroc_c2"]["ci95_high"]],
            "auroc_s0_on_y1": iv["auroc_c2_frozen_s0"]["point"],
            "auroc_s1_frozen_on_y1": float(binary_auroc(y1[rep], s1_frozen[rep]) or 0.0),
            "D_target_minus_s0": iv["delta_auroc_incremental_over_frozen_s0"]["point"],
            "D_target_minus_s0_ci95": [
                iv["delta_auroc_incremental_over_frozen_s0"]["ci95_low"],
                iv["delta_auroc_incremental_over_frozen_s0"]["ci95_high"],
            ],
            "D_target_minus_s0_onesided_95_upper": iv["delta_auroc_incremental_over_frozen_s0"][
                "onesided_95_high"
            ],
            "D_target_minus_frozen": boot_vs_frz.intervals["delta_auroc_incremental_over_frozen_s0"][
                "point"
            ],
            "D_target_minus_frozen_ci95": [
                boot_vs_frz.intervals["delta_auroc_incremental_over_frozen_s0"]["ci95_low"],
                boot_vs_frz.intervals["delta_auroc_incremental_over_frozen_s0"]["ci95_high"],
            ],
            "p_excl_0_025_vs_s0": boot_vs_s0.p_values["p_c3_exclusion_lt_margin"],
            "recall_at_fpr05": m_tgt_cr.recall_at_fpr_05,
            "within_auroc_z_diff": dz_within,
        }

    return {
        "source_frozen_layer": frozen_layer,
        "cal_c2_cv_grid": cv_grid,
        "variants": variants,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default="experiments/context_transfer_mistral/reports/posthoc_sensitivity_analyses.json",
    )
    args = parser.parse_args(argv)

    q_ev = json.loads(
        (PROJECT_ROOT / "experiments/context_transfer/artifacts/eval_test_last_token.json").read_text(
            encoding="utf-8"
        )
    )
    q_ev_l23 = json.loads(
        (PROJECT_ROOT / "experiments/context_transfer/artifacts/eval_test_last_token_L23.json").read_text(
            encoding="utf-8"
        )
    )
    m_ev = json.loads(
        (
            PROJECT_ROOT / "experiments/context_transfer_mistral/artifacts/eval_test_last_token.json"
        ).read_text(encoding="utf-8")
    )
    m_ev_l29 = json.loads(
        (
            PROJECT_ROOT
            / "experiments/context_transfer_mistral/artifacts/eval_test_last_token_L29.json"
        ).read_text(encoding="utf-8")
    )

    payload = {
        "schema": "warrant_posthoc_sensitivity_v1",
        "epistemic_note": (
            "All analyses below run post-test-exposure using already frozen generations and cached "
            "pooled representations; none alter preregistered / locked confirmatory decisions."
        ),
        "margin_sensitivity": {
            "qwen_L26": compute_margin_sensitivity(q_ev),
            "qwen_L23": compute_margin_sensitivity(q_ev_l23),
            "mistral_L19": compute_margin_sensitivity(m_ev),
            "mistral_L29": compute_margin_sensitivity(m_ev_l29),
        },
        "truncation_sensitivity": {
            "qwen_L26": compute_truncation_sensitivity(
                q_ev, PROJECT_ROOT / "experiments/context_transfer/artifacts/test/graded_decisions.json"
            ),
            "mistral_L19": compute_truncation_sensitivity(
                m_ev,
                PROJECT_ROOT
                / "experiments/context_transfer_mistral/artifacts/test/graded_decisions.json",
            ),
        },
        "transition_predictor_cis_cr829": {
            "qwen": compute_transition_predictor_cis(q_ev),
            "mistral": compute_transition_predictor_cis(m_ev),
        },
        "exploratory_target_trained_c2_probe": {
            "qwen": run_exploratory_target_c2_probe(
                "experiments/context_transfer/configs/experiment_tierB.yaml"
            ),
            "mistral": run_exploratory_target_c2_probe(
                "experiments/context_transfer_mistral/configs/experiment_mistral.yaml"
            ),
        },
    }

    out_p = PROJECT_ROOT / args.out
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote post-hoc sensitivity analyses -> {out_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
