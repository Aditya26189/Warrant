"""Read archived paired-score artifacts without copying generations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np


REPO = Path(__file__).resolve().parents[3]
EXPERIMENT = Path(__file__).resolve().parents[1]
REFERENCE = EXPERIMENT / "reference_harness"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def paired_rows(path: Path) -> list[dict[str, object]]:
    payload = load_json(path)
    per_item = payload["per_item"]
    keys = ("question_ids", "cluster_ids", "y0", "y1", "s0", "s1", "ent0", "ent1", "cat0", "cat1")
    missing = [key for key in keys if key not in per_item]
    if missing:
        raise ValueError(f"{path} missing per-item fields {missing}")
    n = len(per_item["question_ids"])
    rows: list[dict[str, object]] = []
    for i in range(n):
        y0 = int(per_item["y0"][i])
        y1 = int(per_item["y1"][i])
        if y0 not in (0, 1) or y1 not in (0, 1):
            raise ValueError("non-binary grade")
        s0 = float(per_item["s0"][i])
        s1 = float(per_item["s1"][i])
        e0 = float(per_item["ent0"][i])
        e1 = float(per_item["ent1"][i])
        if not np.isfinite([s0, s1, e0, e1]).all():
            raise ValueError("non-finite score")
        rows.append(
            {
                "question_id": str(per_item["question_ids"][i]),
                "cluster_id": str(per_item["cluster_ids"][i]),
                "y0": y0,
                "y1": y1,
                "s0": s0,
                "s1": s1,
                "e0": e0,
                "e1": e1,
                "cat0": str(per_item["cat0"][i]),
                "cat1": str(per_item["cat1"][i]),
                "source": str(path),
            }
        )
    return rows


def representatives(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """One row per cluster: minimum SHA-256 of the question id.

    The retained row order is the original file order (increasing source
    index). The archived bootstrap resamples that order with one row per
    position. Sorting by cluster id would keep the same point estimates and
    change the resampled intervals.
    """
    chosen: dict[str, tuple[str, int, dict[str, object]]] = {}
    for index, row in enumerate(rows):
        cluster = str(row["cluster_id"])
        digest = sha256_text(str(row["question_id"]))
        current = chosen.get(cluster)
        if current is None or digest < current[0]:
            chosen[cluster] = (digest, index, row)
    return [item[2] for item in sorted(chosen.values(), key=lambda item: item[1])]


def column(rows: list[dict[str, object]], name: str, dtype: type) -> np.ndarray:
    return np.asarray([row[name] for row in rows], dtype=dtype)


def probe_declaration(path: Path) -> dict[str, object]:
    payload = load_json(path)
    state = payload["probe_state"]
    grid = payload["grid_search"]
    best = None
    best_auc = -1.0
    for item in grid:
        auc = item.get("dev_auroc")
        if auc is None:
            continue
        if float(auc) > best_auc:
            best_auc = float(auc)
            best = {"layer": int(item["layer"]), "C": float(item["C"]), "dev_auroc": float(auc)}
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "selected_layer": payload.get("selected_layer"),
        "selected_C": payload.get("selected_C"),
        "class_weight": state.get("class_weight"),
        "standardize": state.get("standardize"),
        "seed": state.get("seed"),
        "solver": state.get("solver"),
        "n_features": state.get("n_features"),
        "n_grid": len(grid),
        "grid_argmax_matches_recorded_rule": bool(
            best is not None
            and int(best["layer"]) == int(payload.get("selected_layer"))
            and float(best["C"]) == float(payload.get("selected_C"))
        ),
        "grid_best": best,
        "activations_present": False,
        "note": (
            "The recorded grid is consistent with a strict-improvement scan only "
            "if grid_argmax_matches_recorded_rule is true. The scan does not "
            "recompute dev AUROCs from activations, which are not in the repository."
        ),
    }
