"""Planning simulations. Outputs are synthetic and are not model measurements."""

from __future__ import annotations

import numpy as np

from bga.fit import C_GRID, fixed_folds, fit_fold
from bga.metrics import auroc, logit_loss, percentile_interval
from scipy.stats import rankdata


def _wilson(p: float, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Wilson score interval for a Monte Carlo rate over n independent studies."""
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * np.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return float(max(0.0, centre - half)), float(min(1.0, centre + half))


def _mix_scores(s0: np.ndarray, y: np.ndarray, target_d: float, rng: np.random.RandomState) -> tuple[np.ndarray, float]:
    """Build s1 whose same-target D is near target_d on this fixed population."""
    if abs(target_d) < 1e-15:
        base = auroc(y, s0)
        assert base is not None
        return s0.copy(), 0.0
    # A positive target uses an oracle aligned with failure. A negative target
    # uses the opposite oracle so that raising the mixture weight lowers D.
    sign = 1.0 if target_d >= 0.0 else -1.0
    oracle = sign * y.astype(np.float64) + rng.normal(0.0, 0.05, size=y.size)
    lo, hi = 0.0, 1.0
    best_s1 = s0.copy()
    best_gap = 1e9
    achieved = 0.0
    for _ in range(24):
        mid = 0.5 * (lo + hi)
        s1 = (1.0 - mid) * s0 + mid * oracle
        d_value = auroc(y, s1)
        d_base = auroc(y, s0)
        if d_value is None or d_base is None:
            break
        delta = float(d_value - d_base)
        if abs(delta - target_d) < best_gap:
            best_gap = abs(delta - target_d)
            best_s1 = s1
            achieved = delta
        if target_d >= 0.0:
            if delta < target_d:
                lo = mid
            else:
                hi = mid
        elif delta < target_d:
            hi = mid
        else:
            lo = mid
    return best_s1, achieved


def _auroc_rows(y: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Row-wise tie-aware AUROC with half credit for ties."""
    n_pos = y.sum(axis=1).astype(np.float64)
    n = float(y.shape[1])
    ranks = rankdata(s, method="average", axis=1)
    pos_rank_sum = (ranks * y).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = (pos_rank_sum - n_pos * (n_pos + 1.0) / 2.0) / (n_pos * (n - n_pos))
    return out


def _claim_a_upper(y: np.ndarray, s0: np.ndarray, s1: np.ndarray, rng: np.random.RandomState, n_boot: int) -> float | None:
    n = y.size
    idx = rng.randint(0, n, size=(n_boot, n))
    yb = y[idx]
    row_pos = yb.sum(axis=1)
    valid = (row_pos > 0) & (row_pos < n)
    if not valid.any():
        return None
    yb = yb[valid]
    a1 = _auroc_rows(yb, s1[idx][valid])
    a0 = _auroc_rows(yb, s0[idx][valid])
    ok = np.isfinite(a1) & np.isfinite(a0)
    draws = (a1 - a0)[ok].tolist()
    if len(draws) < max(20, n_boot // 2):
        return None
    return percentile_interval(draws)["high"]


_SCENARIOS = ("boundary_0.025", "negative_0.02", "exact_zero")
_STUDY_STATE: dict[str, object] = {}


def _claim_a_study(study_seed: int) -> tuple[dict[tuple[str, str], float | None], dict[str, bool], bool | None, bool | None]:
    """Run one synthetic study. Each study draws only from its own study_seed."""
    state = _STUDY_STATE
    populations = state["populations"]
    names = state["names"]
    n_population = state["n_population"]
    n_sample = state["n_sample"]
    n_boot = state["n_boot"]
    study_rng = np.random.RandomState(study_seed)
    upper: dict[tuple[str, str], float | None] = {}
    for name in names:
        pop = populations[name]
        idx = study_rng.randint(0, n_population, size=n_sample)
        y = pop["y"][idx]
        s0 = pop["s0"][idx]
        for label in _SCENARIOS:
            s1 = pop["scenarios"][label]["s1"][idx]
            upper[(name, label)] = _claim_a_upper(y, s0, s1, study_rng, n_boot)
    passes = {
        f"{name}:{label}": bool(value is not None and value < 0.025)
        for (name, label), value in upper.items()
    }
    joint: bool | None = None
    joint_gain: bool | None = None
    if len(names) >= 2:
        a = upper[(names[0], "boundary_0.025")]
        b = upper[(names[1], "negative_0.02")]
        joint = bool(a is not None and b is not None and a < 0.025 and b < 0.025)
        g0 = upper[(names[0], "negative_0.02")]
        g1 = upper[(names[1], "negative_0.02")]
        joint_gain = bool(g0 is not None and g1 is not None and g0 < 0.025 and g1 < 0.025)
    return upper, passes, joint, joint_gain


def screen_claim_a(
    pools: dict[str, tuple[np.ndarray, np.ndarray]],
    *,
    n_population: int,
    n_sample: int,
    n_studies: int,
    n_boot: int,
    seed: int,
    n_jobs: int = 1,
) -> dict[str, object]:
    """Estimate how often the upper endpoint falls below +0.025.

    pools maps a backbone name to (s0, y1) development scores. The returned
    rates are Monte Carlo statements about this simulator. Study seeds are
    drawn in order before any study runs, so n_jobs does not change the draws.
    """
    rng = np.random.RandomState(seed)
    names = list(pools)
    populations: dict[str, dict[str, np.ndarray | float]] = {}
    for name in names:
        s0, y = pools[name]
        take = rng.randint(0, s0.size, size=n_population)
        s0p = s0[take]
        yp = y[take]
        scenarios = {}
        for label, target in (("boundary_0.025", 0.025), ("negative_0.02", -0.02), ("exact_zero", 0.0)):
            s1, achieved = _mix_scores(s0p, yp, target, rng)
            scenarios[label] = {"s1": s1, "achieved_population_D": achieved}
        populations[name] = {"s0": s0p, "y": yp, "scenarios": scenarios}
    study_seeds = [int(rng.randint(0, 2**31 - 1)) for _ in range(n_studies)]

    def rate(mask: list[bool]) -> dict[str, object]:
        arr = np.asarray(mask, dtype=np.float64)
        n = int(arr.size)
        p = float(arr.mean()) if n else float("nan")
        se = float(np.sqrt(p * (1.0 - p) / n)) if n else float("nan")
        return {"rate": p, "se": se, "n": n, "ci95_wilson": list(_wilson(p, n)) if n else [float("nan")] * 2}

    results: dict[str, object] = {"population_D": {}, "studies": {}}
    for name in names:
        results["population_D"][name] = {
            label: populations[name]["scenarios"][label]["achieved_population_D"]
            for label in _SCENARIOS
        }
    _STUDY_STATE.clear()
    _STUDY_STATE.update(
        {
            "populations": populations,
            "names": names,
            "n_population": n_population,
            "n_sample": n_sample,
            "n_boot": n_boot,
        }
    )
    if n_jobs > 1 and n_studies > 1:
        import multiprocessing

        with multiprocessing.Pool(processes=min(n_jobs, n_studies)) as pool:
            studies = pool.map(_claim_a_study, study_seeds, chunksize=max(1, n_studies // (n_jobs * 8)))
    else:
        studies = [_claim_a_study(study_seed) for study_seed in study_seeds]
    _STUDY_STATE.clear()
    passes: dict[str, list[bool]] = {f"{name}:{label}": [] for name in names for label in _SCENARIOS}
    joint_boundary_and_negative: list[bool] = []
    joint_both_negative: list[bool] = []
    for _, study_passes, joint, joint_gain in studies:
        for key in passes:
            passes[key].append(study_passes[key])
        if joint is not None:
            joint_boundary_and_negative.append(joint)
        if joint_gain is not None:
            joint_both_negative.append(joint_gain)
    results["pass_upper_below_0.025"] = {key: rate(val) for key, val in passes.items()}
    results["joint_one_boundary_one_negative"] = rate(joint_boundary_and_negative)
    results["joint_both_negative"] = rate(joint_both_negative)
    results["n_studies"] = n_studies
    results["n_boot"] = n_boot
    results["n_sample"] = n_sample
    results["seed"] = seed
    results["label"] = "SYNTHETIC_PLANNING"
    return results


def screen_claim_b(
    s0: np.ndarray,
    s1: np.ndarray,
    y: np.ndarray,
    *,
    n_sample: int,
    n_studies: int,
    n_boot: int,
    seed: int,
    permute_null: bool,
) -> dict[str, object]:
    """Refit the declared grid inside each synthetic study. Screening folds are 3."""
    rng = np.random.RandomState(seed)
    take = rng.randint(0, s0.size, size=max(n_sample * 4, s0.size))
    s0p = s0[take]
    s1p = s1[take].copy()
    yp = y[take]
    if permute_null:
        edges = np.unique(np.quantile(s0p, np.linspace(0, 1, 11)))
        bins = np.digitize(s0p, edges[1:-1]) if edges.size >= 3 else np.zeros(s0p.size, dtype=int)
        for b in np.unique(bins):
            idx = np.flatnonzero(bins == b)
            s1p[idx] = s1p[idx][rng.permutation(idx.size)]
    passes = []
    estimates = []
    invalid = 0
    for _ in range(n_studies):
        study_rng = np.random.RandomState(rng.randint(0, 2**31 - 1))
        idx = study_rng.randint(0, s0p.size, size=n_sample)
        order = study_rng.permutation(n_sample)
        cut = n_sample // 2
        tr, te = order[:cut], order[cut:]
        y_tr, y_te = yp[idx][tr], yp[idx][te]
        if len(np.unique(y_tr)) < 2 or len(np.unique(y_te)) < 2 or cut < 30:
            invalid += 1
            continue
        groups = np.arange(cut)
        # Unique groups make GroupKFold a deterministic partition of rows.
        folds = fixed_folds(groups, n_folds=3)
        def chosen(kind: str) -> float:
            best_c, best_loss = C_GRID[0], None
            for C in C_GRID:
                pred = np.full(cut, np.nan)
                ok = True
                for train_ix, test_ix in folds:
                    if len(np.unique(y_tr[train_ix])) < 2:
                        ok = False
                        break
                    model = fit_fold(
                        kind,
                        s0p[idx][tr][train_ix],
                        s1p[idx][tr][train_ix],
                        s0p[idx][tr][train_ix],
                        s1p[idx][tr][train_ix],
                        y_tr[train_ix],
                        C,
                    )
                    pred[test_ix] = model.predict(
                        s0p[idx][tr][test_ix],
                        s1p[idx][tr][test_ix],
                        s0p[idx][tr][test_ix],
                        s1p[idx][tr][test_ix],
                    )
                if not ok or not np.isfinite(pred).all():
                    continue
                loss = float(logit_loss(pred, y_tr).mean())
                if best_loss is None or loss < best_loss:
                    best_loss = loss
                    best_c = C
            return float(best_c)

        c_static = chosen("static_s0")
        c_joint = chosen("joint_s0_s1")
        static = fit_fold("static_s0", s0p[idx][tr], s1p[idx][tr], s0p[idx][tr], s1p[idx][tr], y_tr, c_static)
        joint = fit_fold("joint_s0_s1", s0p[idx][tr], s1p[idx][tr], s0p[idx][tr], s1p[idx][tr], y_tr, c_joint)
        loss_s = logit_loss(static.predict(s0p[idx][te], s1p[idx][te], s0p[idx][te], s1p[idx][te]), y_te)
        loss_j = logit_loss(joint.predict(s0p[idx][te], s1p[idx][te], s0p[idx][te], s1p[idx][te]), y_te)
        gap = loss_s - loss_j
        estimates.append(float(gap.mean()))
        boots = []
        n_te = gap.size
        for _draw in range(n_boot):
            draw = study_rng.randint(0, n_te, size=n_te)
            boots.append(float(gap[draw].mean()))
        low = percentile_interval(boots)["low"]
        passes.append(bool(low > 0.0))
    arr = np.asarray(passes, dtype=np.float64)
    p = float(arr.mean()) if arr.size else float("nan")
    se = float(np.sqrt(max(p * (1.0 - p), 0.0) / arr.size)) if arr.size else float("nan")
    return {
        "label": "SYNTHETIC_PLANNING",
        "permute_null": permute_null,
        "n_studies_completed": int(arr.size),
        "n_invalid": invalid,
        "pass_lower_above_zero": {
            "rate": p,
            "se": se,
            "n": int(arr.size),
            "ci95_wilson": list(_wilson(p, int(arr.size))) if arr.size else [float("nan")] * 2,
        },
        "mean_point_L": float(np.mean(estimates)) if estimates else None,
        "n_boot": n_boot,
        "n_sample": n_sample,
        "folds": 3,
        "note": "Three folds are a planning screen. The archived-data fit uses five.",
    }
