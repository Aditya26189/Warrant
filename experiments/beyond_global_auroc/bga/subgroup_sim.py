"""Can a matched pooled-AUROC change hide materially different subgroup ranking?

Synthetic demonstration on the archived calibration population plus an
archived descriptive table on the test cohorts. Outputs are labeled
SYNTHETIC_PLANNING, are not model measurements, and never clear a claim
or the publication gate.

Construction. Split clusters into G subgroups by hash (entity-stable, and
prespecified before any score is inspected). A "treated" replacement score
moves within-subgroup ranking up in half the subgroups and down in the
other half by the same prespecified magnitude m; a matched "control"
replacement moves every subgroup by the same signed amount. Both are
bisected so the pooled same-target AUROC change equals the treated pooled
change tau_t, and replications are kept only when |tau_t| and
|tau_c - tau_t| are inside the prespecified pooled tolerance. The
comparison is the within-replication spread max_g Delta_g - min_g Delta_g
of subgroup AUROC changes: the pooling hazard is realized when the treated
spread is material while the control spread is not.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import numpy as np
from scipy.stats import rankdata

from bga.metrics import auroc, percentile_interval
from bga.power_sim import _wilson

POOL_TOLERANCE = 0.005
MATERIAL_SPREAD = 0.05
DEFAULT_MAGNITUDE = 0.10
DEFAULT_N_GROUPS = 4
LABEL = "SYNTHETIC_PLANNING"


def _rank_auroc(y: np.ndarray, s: np.ndarray) -> float | None:
    """Mann-Whitney AUROC without per-call validation, for the inner loops."""
    n_pos = y.sum()
    n_neg = y.size - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    ranks = rankdata(s, method="average")
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))


def _blend(s0: np.ndarray, y: np.ndarray, target: float, rng: np.random.RandomState, iterations: int = 12) -> tuple[np.ndarray, float | None]:
    """Blend s0 with a signed oracle until the within-group delta nears target."""
    base = _rank_auroc(y, s0)
    if base is None:
        return s0.copy(), None
    if abs(target) < 1e-15:
        return s0.copy(), 0.0
    sign = 1.0 if target >= 0.0 else -1.0
    oracle = sign * y.astype(np.float64) + rng.normal(0.0, 0.05, size=y.size)
    lo, hi = 0.0, 1.0
    best_s1, best_gap, achieved = s0.copy(), 1e9, 0.0
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        s1 = (1.0 - mid) * s0 + mid * oracle
        value = _rank_auroc(y, s1)
        if value is None:
            break
        delta = value - base
        if abs(delta - target) < best_gap:
            best_gap, best_s1, achieved = abs(delta - target), s1, delta
        if target >= 0.0:
            if delta < target:
                lo = mid
            else:
                hi = mid
        else:
            if delta > target:
                lo = mid
            else:
                hi = mid
    return best_s1, achieved


def subgroup_key(cluster_id: str, n_groups: int) -> int:
    """Hash a cluster id into one of n_groups entity-stable subgroups."""
    digest = hashlib.sha256(str(cluster_id).encode("utf-8")).digest()
    return int(digest[0]) % n_groups


def subgroup_aurocs(y: np.ndarray, s: np.ndarray, group: np.ndarray) -> dict[int, float | None]:
    """Tie-aware AUROC of s within each subgroup; None where single-class."""
    out: dict[int, float | None] = {}
    for g in np.unique(group):
        mask = group == g
        out[int(g)] = _rank_auroc(y[mask], s[mask])
    return out


def subgroup_deltas(y: np.ndarray, s0: np.ndarray, s1: np.ndarray, group: np.ndarray) -> dict[int, float | None]:
    """Per-subgroup AUROC(s1) minus AUROC(s0); None where either is undefined."""
    a0 = subgroup_aurocs(y, s0, group)
    a1 = subgroup_aurocs(y, s1, group)
    return {g: (None if a0[g] is None or a1[g] is None else float(a1[g]) - float(a0[g])) for g in a0}


def _construct(s0: np.ndarray, y: np.ndarray, group: np.ndarray, signs: dict[int, float], magnitude: float, rng: np.random.RandomState) -> np.ndarray:
    s1 = s0.copy()
    for g, sign in signs.items():
        mask = group == g
        s1[mask], _ = _blend(s0[mask], y[mask], sign * magnitude, rng)
    return s1


def _pooled_delta(y: np.ndarray, s0: np.ndarray, s1: np.ndarray) -> float | None:
    a0 = _rank_auroc(y, s0)
    a1 = _rank_auroc(y, s1)
    if a0 is None or a1 is None:
        return None
    return float(a1) - float(a0)


def _match_treated(s0, y, group, signs, magnitude, rng, lo=-0.2, hi=0.2, iterations=12):
    """Balanced opposite-sign targets plus a uniform offset so pooled D is ~0.

    Opposite-sign within-group tilts also move cross-group pairs; the uniform
    offset absorbs that and is bisected until the pooled change is zero.
    """
    best, best_gap = None, 1e9
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        targets = {g: sign * magnitude + mid for g, sign in signs.items()}
        s1 = _construct(s0, y, group, targets, 1.0, rng)
        delta = _pooled_delta(y, s0, s1)
        if delta is None:
            return None
        gap = abs(delta)
        if gap < best_gap:
            best_gap, best = gap, s1.copy()
        if delta < 0.0:
            lo = mid
        else:
            hi = mid
    return best


def _match_control(s0, y, group, tau_t, rng, lo=-0.25, hi=0.25, iterations=12):
    """Uniform per-subgroup target whose pooled change matches tau_t."""
    all_signs = {int(g): 1.0 for g in np.unique(group)}
    best, best_gap = None, 1e9
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        s1 = _construct(s0, y, group, all_signs, mid, rng)
        delta = _pooled_delta(y, s0, s1)
        if delta is None:
            return None
        gap = abs(delta - tau_t)
        if gap < best_gap:
            best_gap, best = gap, s1.copy()
        if delta < tau_t:
            lo = mid
        else:
            hi = mid
    return best


def _spread(deltas: dict[int, float | None]) -> float | None:
    values = [v for v in deltas.values() if v is not None]
    if len(values) != len(deltas):
        return None
    return float(max(values) - min(values))


def run_subgroup_screen(
    s0: np.ndarray,
    y: np.ndarray,
    cluster_ids: list[str],
    *,
    n_groups: int = DEFAULT_N_GROUPS,
    magnitude: float = DEFAULT_MAGNITUDE,
    n_population: int = 3000,
    n_sample: int = 829,
    n_reps: int = 200,
    seed: int = 20261217,
) -> dict[str, object]:
    """Monte Carlo the pooling hazard on a resampled archived population.

    Each replication resamples the population, draws a study sample, builds
    the treated (balanced opposite-sign) and control (uniform-sign)
    replacement scores at matched pooled change, and records subgroup
    spreads. Rates carry Wilson 95% intervals over replications.
    """
    if n_reps < 1 or n_groups < 2 or n_sample < 10:
        raise ValueError("n_reps, n_groups and n_sample must be plausible")
    rng = np.random.RandomState(seed)
    take = rng.randint(0, s0.size, size=n_population)
    s0p, yp = s0[take], y[take]
    groups_p = np.asarray([subgroup_key(c, n_groups) for c in cluster_ids], dtype=int)[take]
    signs = {int(g): (1.0 if g < n_groups / 2 else -1.0) for g in range(n_groups)}
    treated_m: list[float] = []
    control_m: list[float] = []
    pooled_t: list[float] = []
    pooled_c: list[float] = []
    pooled_ok: list[bool] = []
    treated_material: list[bool] = []
    control_material: list[bool] = []
    for _rep in range(n_reps):
        rep_rng = np.random.RandomState(rng.randint(0, 2**31 - 1))
        idx = rep_rng.randint(0, n_population, size=n_sample)
        y_s, s0_s, group_s = yp[idx], s0p[idx], groups_p[idx]
        counts = {int(g): int((group_s == g).sum()) for g in range(n_groups)}
        if min(counts.values()) < 20 or min(int((y_s[group_s == g] == 1).sum()) for g in range(n_groups)) < 5:
            continue
        s1_t = _match_treated(s0_s, y_s, group_s, signs, magnitude, rep_rng)
        if s1_t is None:
            continue
        tau_t = _pooled_delta(y_s, s0_s, s1_t)
        if tau_t is None or abs(tau_t) > POOL_TOLERANCE:
            continue
        s1_c = _match_control(s0_s, y_s, group_s, tau_t, rep_rng)
        if s1_c is None:
            continue
        tau_c = _pooled_delta(y_s, s0_s, s1_c)
        if tau_c is None or abs(tau_c - tau_t) > POOL_TOLERANCE:
            continue
        spread_t = _spread(subgroup_deltas(y_s, s0_s, s1_t, group_s))
        spread_c = _spread(subgroup_deltas(y_s, s0_s, s1_c, group_s))
        if spread_t is None or spread_c is None:
            continue
        treated_m.append(spread_t)
        control_m.append(spread_c)
        pooled_t.append(tau_t)
        pooled_c.append(tau_c)
        pooled_ok.append(True)
        treated_material.append(spread_t >= MATERIAL_SPREAD)
        control_material.append(spread_c >= MATERIAL_SPREAD)
    n = len(pooled_ok)
    if n < 20:
        raise RuntimeError(f"only {n} valid replications; construction failed")
    return {
        "label": LABEL,
        "n_reps_requested": n_reps,
        "n_reps_valid": n,
        "n_sample": n_sample,
        "n_population": n_population,
        "n_groups": n_groups,
        "magnitude": magnitude,
        "pool_tolerance": POOL_TOLERANCE,
        "material_spread": MATERIAL_SPREAD,
        "seed": seed,
        "pooled_delta": {
            "treated": percentile_interval(pooled_t),
            "control": percentile_interval(pooled_c),
        },
        "spread": {
            "treated": percentile_interval(treated_m),
            "control": percentile_interval(control_m),
        },
        "rates": {
            "pooled_within_tolerance": {"n": n, **_rate(pooled_ok)},
            "treated_spread_material": {"n": n, **_rate(treated_material)},
            "control_spread_material": {"n": n, **_rate(control_material)},
        },
    }


def _rate(mask: list[bool]) -> dict[str, object]:
    arr = np.asarray(mask, dtype=np.float64)
    n = int(arr.size)
    p = float(arr.mean()) if n else float("nan")
    return {
        "rate": p,
        "ci95_wilson": list(_wilson(p, n)) if n else [float("nan")] * 2,
    }


def archived_subgroup_table(
    rows: list[dict[str, object]],
    *,
    n_groups: int = DEFAULT_N_GROUPS,
    n_draws: int = 500,
    seed: int = 20261217,
) -> dict[str, object]:
    """Descriptive per-subgroup D on an archived cohort, with spread interval.

    This is a description of archived scores, not a synthetic construction
    and not a claim.
    """
    from bga.cohort import column
    from bga.metrics import entity_bootstrap

    y = column(rows, "y1", int)
    s0 = column(rows, "s0", float)
    s1 = column(rows, "s1", float)
    group = np.asarray([subgroup_key(str(r["cluster_id"]), n_groups) for r in rows], dtype=int)
    deltas = subgroup_deltas(y, s0, s1, group)
    spread = _spread(deltas)

    def stat(idx: np.ndarray) -> float | None:
        return _spread(subgroup_deltas(y[idx], s0[idx], s1[idx], group[idx]))

    boot = entity_bootstrap(y.size, stat, n_draws=n_draws, seed=seed)
    return {
        "n": int(y.size),
        "n_groups": n_groups,
        "subgroup_D": {str(g): v for g, v in deltas.items()},
        "pooled_D": _pooled_delta(y, s0, s1),
        "spread": spread,
        "spread_interval": {k: boot.get(k) for k in ("low", "high", "n_valid", "n_invalid")},
        "label": "ARCHIVED_DESCRIPTIVE",
    }


def render_subgroup_note(payload: dict[str, object], archived: list[dict[str, object]]) -> str:
    """Render the local synthetic note. Never part of the publication ledger."""
    lines = [
        "# Local note: matched pooled AUROC versus subgroup ranking",
        "",
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "",
        "Synthetic screen label: SYNTHETIC_PLANNING. Not a model measurement, not a claim, not clearance. The archived table is descriptive only.",
        "",
        "## Question",
        "",
        "Can two scores with a matched, tolerance-level pooled AUROC change rank subgroups materially differently? Prespecified: pooled tolerance 0.005, material subgroup spread 0.05, four hash subgroups, treated magnitude 0.10.",
        "",
        "## Method",
        "",
        "Treated: within-subgroup ranking improved in half the subgroups and degraded in the other half by the same magnitude, bisected to a common pooled change. Control: every subgroup moved uniformly, bisected to the same pooled change. Replications with pooled change outside tolerance are discarded. Spread is max minus min subgroup AUROC change per replication.",
        "",
        "## Results (synthetic screen)",
        "",
        f"- Valid replications: {payload['n_reps_valid']} of {payload['n_reps_requested']} requested (n_sample={payload['n_sample']}, seed={payload['seed']}).",
        f"- Treated subgroup spread: mean {payload['spread']['treated']['mean']:.4f}, 95% percentile interval [{payload['spread']['treated']['low']:.4f}, {payload['spread']['treated']['high']:.4f}].",
        f"- Control subgroup spread: mean {payload['spread']['control']['mean']:.4f}, interval [{payload['spread']['control']['low']:.4f}, {payload['spread']['control']['high']:.4f}].",
    ]
    for key, val in payload["rates"].items():
        lines.append(
            f"- {key}: {val['rate']:.3f} [{val['ci95_wilson'][0]:.3f}, {val['ci95_wilson'][1]:.3f}] (n={val['n']})."
        )
    lines += [
        "",
        "## Archived descriptive table (not synthetic, not a claim)",
        "",
        "| Backbone | Pooled D | Subgroup D by hash group | Spread [95% perc.] |",
        "|---|---|---|---|",
    ]
    for item in archived:
        sub = ", ".join(
            f"g{g}={v:+.4f}"
            for g, v in sorted(item["subgroup_D"].items(), key=lambda kv: int(kv[0]))
            if v is not None
        )
        si = item["spread_interval"]
        lines.append(
            f"| {item['model']} | {item['pooled_D']:+.4f} | {sub} | {item['spread']:.4f} [{si.get('low', float('nan')):+.4f}, {si.get('high', float('nan')):+.4f}] |"
        )
    lines += [
        "",
        "## Limitations",
        "",
        "- The synthetic construction is by design an adversarial demonstration: it shows that the pooled estimator is blind to offsetting subgroup changes, not that any archived pair realizes the worst case.",
        "- Subgroups are hash-assigned clusters, not semantic topics; a semantic grouping could differ.",
        "- The screen tests ranking (AUROC) only; calibration and operating points are untouched.",
        "- Nothing here changes publication clearance, claim A, or claim B.",
        "",
    ]
    return "\n".join(lines)


def render_subgroup_figure(payload: dict[str, object], path) -> None:
    """Bar chart of treated versus matched-control subgroup spread."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = list(payload["screens"])
    x = np.arange(len(names))
    width = 0.36
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    for offset, key, color, label in (
        (-width / 2, "treated", "#1f77b4", "Treated (balanced opposite sign)"),
        (width / 2, "control", "#7f7f7f", "Matched control (uniform)"),
    ):
        stats = [payload["screens"][name]["spread"][key] for name in names]
        means = np.asarray([float(s["mean"]) for s in stats])
        lows = np.asarray([float(s["low"]) for s in stats])
        highs = np.asarray([float(s["high"]) for s in stats])
        ax.bar(x + offset, means, width=width, color=color, label=label)
        ax.errorbar(x + offset, means, yerr=[means - lows, highs - means], fmt="none", ecolor="black", capsize=3)
    ax.axhline(float(payload["screens"][names[0]]["material_spread"]), color="0.4", ls="--", lw=1)
    ax.set_xticks(x)
    ax.set_xticklabels(names)
    ax.set_ylabel("Subgroup AUROC-change spread (max - min)")
    ax.set_title("SYNTHETIC PLANNING SCREEN (matched pooled AUROC; not a model measurement)", fontsize=10)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
