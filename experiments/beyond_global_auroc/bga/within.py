"""Within-question ranking over K passages.

W averages question-level AUROCs on questions that contain both a failure
and a success. A question-constant score ties at 0.5. A cohort with no
mixed questions leaves W undefined; that is not a chance result.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from bga.metrics import auroc


def question_auc(labels: np.ndarray, scores: np.ndarray) -> float | None:
    return auroc(labels, scores)


def within_question_w(
    question_ids: list[str],
    labels: np.ndarray,
    scores: np.ndarray,
) -> dict[str, object]:
    buckets: dict[str, list[int]] = defaultdict(list)
    for i, qid in enumerate(question_ids):
        buckets[str(qid)].append(i)
    eligible: list[float] = []
    histogram = {str(k): 0 for k in range(5)}
    n_questions = len(buckets)
    for idxs in buckets.values():
        y = np.asarray(labels, dtype=np.int64)[idxs]
        s = np.asarray(scores, dtype=np.float64)[idxs]
        n_fail = int(y.sum())
        if n_fail <= 4:
            histogram[str(n_fail)] = int(histogram.get(str(n_fail), 0)) + 1
        else:
            histogram[str(n_fail)] = int(histogram.get(str(n_fail), 0)) + 1
        if 0 < n_fail < y.size:
            value = question_auc(y, s)
            if value is None:
                raise RuntimeError("mixed question produced an undefined AUC")
            eligible.append(float(value))
    if not eligible:
        return {
            "defined": False,
            "W": None,
            "n_questions": n_questions,
            "n_eligible": 0,
            "eligible_fraction": 0.0,
            "failure_histogram": histogram,
        }
    return {
        "defined": True,
        "W": float(np.mean(eligible)),
        "n_questions": n_questions,
        "n_eligible": len(eligible),
        "eligible_fraction": float(len(eligible) / n_questions),
        "failure_histogram": histogram,
    }


def permutation_pvalue(
    question_ids: list[str],
    labels: np.ndarray,
    scores: np.ndarray,
    *,
    n_perm: int,
    seed: int,
) -> dict[str, object]:
    """Exchange scores within a question. Plus-one tail versus the observed W."""
    observed = within_question_w(question_ids, labels, scores)
    if not observed["defined"]:
        return {"defined": False, "p_plus_one": None, "n_perm": n_perm}
    rng = np.random.RandomState(seed)
    index_map: dict[str, list[int]] = defaultdict(list)
    for i, qid in enumerate(question_ids):
        index_map[str(qid)].append(i)
    exceed = 0
    base = np.asarray(scores, dtype=np.float64).copy()
    y = np.asarray(labels, dtype=np.int64)
    for _ in range(n_perm):
        scrambled = base.copy()
        for idxs in index_map.values():
            draw = rng.permutation(len(idxs))
            scrambled[idxs] = base[np.asarray(idxs)[draw]]
        value = within_question_w(question_ids, y, scrambled)["W"]
        if value is not None and value >= float(observed["W"]):
            exceed += 1
    return {
        "defined": True,
        "W": observed["W"],
        "n_perm": n_perm,
        "n_ge": exceed,
        "p_plus_one": float((1 + exceed) / (n_perm + 1)),
    }
