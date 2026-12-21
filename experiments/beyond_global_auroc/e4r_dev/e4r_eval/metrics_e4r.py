"""Post-grading selector evaluation, W, eta, and entity-cluster uncertainty for E4-R."""

from __future__ import annotations

from pathlib import Path
import math
import sys
from typing import Any, Mapping, Sequence

import numpy as np

from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    CandidateScoreRecord,
    CandidateSet,
    verify_candidate_score_binding,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CandidateBindingError,
)


def _import_bga_metrics_and_within():
    bga_parent = str(Path(__file__).resolve().parents[2])
    if bga_parent not in sys.path:
        sys.path.insert(0, bga_parent)
    from bga.metrics import auroc as bga_auroc
    from bga.within import permutation_pvalue as within_permutation_pvalue
    from bga.within import within_question_w

    return bga_auroc, within_question_w, within_permutation_pvalue

SELECTOR_POLICIES: tuple[str, ...] = (
    "retrieval_rank_one",
    "uniform_passage",
    "frozen_probe",
    "min_first_token_entropy",
    "max_first_token_prob_margin",
    "no_context",
    "oracle_min_failure",
)


def _select_extremum_tie_mean(
    values: np.ndarray,
    keys: np.ndarray,
    *,
    minimize: bool,
) -> tuple[float, int]:
    """Return uniform mean of `values` across ties on the extremum of `keys`."""
    if not np.all(np.isfinite(keys)):
        raise CandidateBindingError("selector key array contains non-finite values")
    target = float(np.min(keys) if minimize else np.max(keys))
    mask = keys == target
    n_tied = int(np.sum(mask))
    if n_tied < 1:
        raise CandidateBindingError("extremum selection produced empty tie set")
    return float(np.mean(values[mask])), n_tied


def entity_cluster_paired_summary(
    qids: Sequence[str],
    diffs: Sequence[float] | np.ndarray,
    *,
    cluster_ids_by_qid: Mapping[str, str] | None = None,
    n_boot: int = 2000,
    n_perm: int = 2000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Summarize paired selector differences with entity-cluster SE, bootstrap CI, and sign-flip p."""
    arr = np.asarray(diffs, dtype=np.float64)
    if len(qids) != arr.size or arr.size == 0:
        raise ValueError("qids and diffs must share the same positive length")
    if not np.all(np.isfinite(arr)):
        raise ValueError("diffs must be finite")

    cluster_buckets: dict[str, list[float]] = {}
    for qid, val in zip(qids, arr.tolist(), strict=True):
        cid = str(cluster_ids_by_qid.get(qid, qid)) if cluster_ids_by_qid else str(qid)
        cluster_buckets.setdefault(cid, []).append(float(val))

    ordered_cids = sorted(cluster_buckets)
    cluster_means = np.asarray(
        [float(np.mean(cluster_buckets[cid])) for cid in ordered_cids],
        dtype=np.float64,
    )
    n_clusters = int(cluster_means.size)
    point_mean_questions = float(np.mean(arr))
    point_mean_clusters = float(np.mean(cluster_means))

    if n_clusters >= 2:
        se_clusters = float(np.std(cluster_means, ddof=1) / math.sqrt(n_clusters))
    else:
        se_clusters = None

    rng = np.random.default_rng(seed)
    if n_clusters >= 2 and n_boot > 0:
        boot_means = np.empty(n_boot, dtype=np.float64)
        for b_idx in range(n_boot):
            draw = rng.integers(0, n_clusters, size=n_clusters)
            boot_means[b_idx] = float(np.mean(cluster_means[draw]))
        ci_low = float(np.quantile(boot_means, 0.025))
        ci_high = float(np.quantile(boot_means, 0.975))
    else:
        ci_low = point_mean_clusters
        ci_high = point_mean_clusters

    p_two_sided: float | None = None
    if n_clusters >= 1 and n_perm > 0:
        obs_abs = abs(point_mean_clusters)
        if obs_abs == 0.0:
            p_two_sided = 1.0
        elif n_clusters <= 12:
            # Exact enumeration over all 2^m Rademacher cluster sign assignments.
            total = 1 << n_clusters
            extreme = 0
            for mask in range(total):
                signs = np.asarray(
                    [1.0 if ((mask >> bit) & 1) else -1.0 for bit in range(n_clusters)],
                    dtype=np.float64,
                )
                if abs(float(np.mean(signs * cluster_means))) >= obs_abs - 1e-12:
                    extreme += 1
            p_two_sided = float(extreme / total)
        else:
            extreme = 0
            for _ in range(n_perm):
                signs = rng.choice((-1.0, 1.0), size=n_clusters)
                if abs(float(np.mean(signs * cluster_means))) >= obs_abs - 1e-12:
                    extreme += 1
            p_two_sided = float((extreme + 1) / (n_perm + 1))

    return {
        "n_questions": int(arr.size),
        "n_clusters": n_clusters,
        "mean_question_equal": point_mean_questions,
        "mean_cluster_equal": point_mean_clusters,
        "cluster_se": se_clusters,
        "bootstrap_ci_95_cluster": [ci_low, ci_high],
        "sign_flip_p_two_sided": p_two_sided,
        "nonzero_question_count": int(np.sum(arr != 0.0)),
    }


def detect_score_passage_swap(
    candidate_sets: Sequence[CandidateSet],
    score_records_by_qid: Mapping[str, Sequence[CandidateScoreRecord]],
) -> None:
    """Validate exact score-to-passage binding across an entire evaluation batch."""
    for cset in candidate_sets:
        if cset.question_id not in score_records_by_qid:
            raise CandidateBindingError(
                f"missing score records for question_id={cset.question_id!r}"
            )
        records = sorted(
            score_records_by_qid[cset.question_id], key=lambda r: r.candidate_rank
        )
        verify_candidate_score_binding(cset, records)


def evaluate_e4r_suite(
    candidate_sets: Sequence[CandidateSet],
    score_records_by_qid: Mapping[str, Sequence[CandidateScoreRecord]],
    *,
    no_context_failure_by_qid: Mapping[str, float | None],
    cluster_ids_by_qid: Mapping[str, str] | None = None,
    n_boot: int = 2000,
    n_perm: int = 2000,
    seed: int = 1729,
) -> dict[str, Any]:
    """Evaluate all E4-R comparators, endpoints (Delta, H_B, G, H, eta, W), and CIs.

    Enforces strict passage-identity binding, consistent `(model_id, max_new_tokens_cap)`,
    and zero silent missing-outcome drops.
    """
    detect_score_passage_swap(candidate_sets, score_records_by_qid)

    expected_model_id: str | None = None
    expected_cap: int | None = None

    complete_qids: list[str] = []
    missing_c0_qids: list[str] = []
    missing_candidate_outcome_qids: list[str] = []

    b_vals: list[float] = []
    u_vals: list[float] = []
    f_vals: list[float] = []
    e_vals: list[float] = []
    m_vals: list[float] = []
    c0_vals: list[float] = []
    oracle_vals: list[float] = []

    probe_tie_qids = 0
    entropy_tie_qids = 0
    margin_tie_qids = 0
    mixed_qids = 0

    flat_qids: list[str] = []
    flat_labels: list[int] = []
    flat_probe_scores: list[float] = []

    per_question: list[dict[str, Any]] = []

    for cset in candidate_sets:
        qid = cset.question_id
        records = sorted(score_records_by_qid[qid], key=lambda r: r.candidate_rank)
        if not records:
            raise CandidateBindingError(f"{qid}: zero candidate slots")

        for rec in records:
            if not rec.prompt_hash:
                raise CandidateBindingError(f"{qid} rank={rec.candidate_rank}: empty prompt_hash")
            if expected_model_id is None:
                expected_model_id = rec.model_id
            elif rec.model_id != expected_model_id:
                raise CandidateBindingError(
                    f"mixed model_id in single suite: {rec.model_id!r} != {expected_model_id!r}"
                )
            if expected_cap is None:
                expected_cap = int(rec.max_new_tokens_cap)
            elif int(rec.max_new_tokens_cap) != expected_cap:
                raise CandidateBindingError(
                    f"mixed max_new_tokens_cap: {rec.max_new_tokens_cap} != {expected_cap}"
                )

        if qid not in no_context_failure_by_qid or no_context_failure_by_qid[qid] is None:
            missing_c0_qids.append(qid)
            continue

        ys_raw = [rec.y_failure for rec in records]
        if any(y is None for y in ys_raw):
            missing_candidate_outcome_qids.append(qid)
            continue
        ys = np.asarray([float(y) for y in ys_raw], dtype=np.float64)
        if not np.all(np.isin(ys, (0.0, 1.0))):
            raise CandidateBindingError(f"{qid}: candidate outcomes must be binary 0/1")

        c0_raw = no_context_failure_by_qid[qid]
        assert c0_raw is not None
        c0_y = float(c0_raw)
        if c0_y not in (0.0, 1.0):
            raise CandidateBindingError(f"{qid}: no-context y_failure must be binary 0/1")

        if any(
            rec.probe_logit is None
            or rec.first_token_entropy is None
            or rec.first_token_prob_margin is None
            for rec in records
        ):
            raise CandidateBindingError(
                f"{qid}: missing probe_logit, first_token_entropy, or first_token_prob_margin"
            )

        probe_scores = np.asarray([float(rec.probe_logit) for rec in records], dtype=np.float64)
        entropies = np.asarray([float(rec.first_token_entropy) for rec in records], dtype=np.float64)
        margins = np.asarray([float(rec.first_token_prob_margin) for rec in records], dtype=np.float64)

        b_y = float(ys[0])  # candidate_rank == 1 verified against rank_one_baseline_passage_id
        u_y = float(np.mean(ys))
        f_y, f_ties = _select_extremum_tie_mean(ys, probe_scores, minimize=True)
        e_y, e_ties = _select_extremum_tie_mean(ys, entropies, minimize=True)
        m_y, m_ties = _select_extremum_tie_mean(ys, margins, minimize=False)
        o_y = float(np.min(ys))

        if f_ties > 1:
            probe_tie_qids += 1
        if e_ties > 1:
            entropy_tie_qids += 1
        if m_ties > 1:
            margin_tie_qids += 1
        if o_y < float(np.max(ys)):
            mixed_qids += 1

        complete_qids.append(qid)
        b_vals.append(b_y)
        u_vals.append(u_y)
        f_vals.append(f_y)
        e_vals.append(e_y)
        m_vals.append(m_y)
        c0_vals.append(c0_y)
        oracle_vals.append(o_y)

        for y_val, p_val in zip(ys.tolist(), probe_scores.tolist(), strict=True):
            flat_qids.append(qid)
            flat_labels.append(int(y_val))
            flat_probe_scores.append(float(p_val))

        per_question.append(
            {
                "question_id": qid,
                "cluster_id": str(cluster_ids_by_qid.get(qid, qid)) if cluster_ids_by_qid else qid,
                "n_candidates": len(records),
                "is_mixed": bool(o_y < float(np.max(ys))),
                "y_retrieval_rank_one": b_y,
                "y_uniform_passage": u_y,
                "y_frozen_probe": f_y,
                "y_min_first_token_entropy": e_y,
                "y_max_first_token_prob_margin": m_y,
                "y_no_context": c0_y,
                "y_oracle_min_failure": o_y,
                "delta_B_minus_F": b_y - f_y,
                "opportunity_H_B": b_y - o_y,
                "gain_G_U_minus_F": u_y - f_y,
                "opportunity_H_U": u_y - o_y,
            }
        )

    if not complete_qids:
        raise CandidateBindingError("zero complete questions available for E4-R evaluation")

    b_arr = np.asarray(b_vals, dtype=np.float64)
    u_arr = np.asarray(u_vals, dtype=np.float64)
    f_arr = np.asarray(f_vals, dtype=np.float64)
    e_arr = np.asarray(e_vals, dtype=np.float64)
    m_arr = np.asarray(m_vals, dtype=np.float64)
    c0_arr = np.asarray(c0_vals, dtype=np.float64)
    o_arr = np.asarray(oracle_vals, dtype=np.float64)

    delta_mean = float(np.mean(b_arr - f_arr))
    h_b_mean = float(np.mean(b_arr - o_arr))
    g_mean = float(np.mean(u_arr - f_arr))
    h_mean = float(np.mean(u_arr - o_arr))
    eta_unclipped = float(g_mean / h_mean) if h_mean > 0.0 else None

    bga_auroc, within_question_w, within_permutation_pvalue = _import_bga_metrics_and_within()
    w_res = within_question_w(
        flat_qids,
        np.asarray(flat_labels, dtype=np.int64),
        np.asarray(flat_probe_scores, dtype=np.float64),
    )
    w_perm = within_permutation_pvalue(
        flat_qids,
        np.asarray(flat_labels, dtype=np.int64),
        np.asarray(flat_probe_scores, dtype=np.float64),
        n_perm=n_perm,
        seed=seed,
    )
    pooled_auc = bga_auroc(
        np.asarray(flat_labels, dtype=np.int64),
        np.asarray(flat_probe_scores, dtype=np.float64),
    )

    paired = {
        "delta_B_minus_F": entity_cluster_paired_summary(
            complete_qids, b_arr - f_arr, cluster_ids_by_qid=cluster_ids_by_qid, n_boot=n_boot, n_perm=n_perm, seed=seed
        ),
        "gain_G_U_minus_F": entity_cluster_paired_summary(
            complete_qids, u_arr - f_arr, cluster_ids_by_qid=cluster_ids_by_qid, n_boot=n_boot, n_perm=n_perm, seed=seed
        ),
        "entropy_minus_probe": entity_cluster_paired_summary(
            complete_qids, e_arr - f_arr, cluster_ids_by_qid=cluster_ids_by_qid, n_boot=n_boot, n_perm=n_perm, seed=seed
        ),
        "margin_minus_probe": entity_cluster_paired_summary(
            complete_qids, m_arr - f_arr, cluster_ids_by_qid=cluster_ids_by_qid, n_boot=n_boot, n_perm=n_perm, seed=seed
        ),
        "no_context_minus_probe": entity_cluster_paired_summary(
            complete_qids, c0_arr - f_arr, cluster_ids_by_qid=cluster_ids_by_qid, n_boot=n_boot, n_perm=n_perm, seed=seed
        ),
        "no_context_minus_rank_one": entity_cluster_paired_summary(
            complete_qids, c0_arr - b_arr, cluster_ids_by_qid=cluster_ids_by_qid, n_boot=n_boot, n_perm=n_perm, seed=seed
        ),
    }

    return {
        "model_id": expected_model_id,
        "max_new_tokens_cap": expected_cap,
        "counts": {
            "n_questions_total": len(candidate_sets),
            "n_complete_questions": len(complete_qids),
            "n_missing_no_context": len(missing_c0_qids),
            "n_missing_candidate_outcomes": len(missing_candidate_outcome_qids),
            "missing_no_context_qids": missing_c0_qids,
            "missing_candidate_outcome_qids": missing_candidate_outcome_qids,
            "n_mixed_questions": mixed_qids,
            "probe_tie_questions": probe_tie_qids,
            "entropy_tie_questions": entropy_tie_qids,
            "margin_tie_questions": margin_tie_qids,
        },
        "selector_failure_rates": {
            "retrieval_rank_one": float(np.mean(b_arr)),
            "uniform_passage": float(np.mean(u_arr)),
            "frozen_probe": float(np.mean(f_arr)),
            "min_first_token_entropy": float(np.mean(e_arr)),
            "max_first_token_prob_margin": float(np.mean(m_arr)),
            "no_context": float(np.mean(c0_arr)),
            "oracle_min_failure_hindsight": float(np.mean(o_arr)),
        },
        "endpoints": {
            "delta_B_minus_F": delta_mean,
            "opportunity_H_B": h_b_mean,
            "gain_G_U_minus_F": g_mean,
            "opportunity_H": h_mean,
            "eta_unclipped": eta_unclipped,
            "within_question_w": {**w_res, "permutation": w_perm},
            "descriptive_pooled_auroc": {
                "value": pooled_auc,
                "warning": "Descriptive only; never substitute pooled AUROC for Delta, G, eta, or W.",
            },
        },
        "paired_comparisons": paired,
        "per_question": per_question,
    }
