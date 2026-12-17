"""Calibration-only logistic comparisons.

C is chosen by out-of-fold mean logistic loss on the development rows.
Splines, scalers, and the product term are fit inside each training fold.
Evaluation rows never enter those fits.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import SplineTransformer, StandardScaler

from bga.metrics import logit_loss


C_GRID = (0.0001, 0.001, 0.01, 0.1, 1.0, 10.0)


@dataclass
class FoldModel:
    scaler: StandardScaler | None
    spline0: SplineTransformer | None
    spline1: SplineTransformer | None
    clf: LogisticRegression
    kind: str

    def transform(self, s0: np.ndarray, s1: np.ndarray, e0: np.ndarray, e1: np.ndarray) -> np.ndarray:
        if self.kind == "static_s0":
            raw = s0.reshape(-1, 1)
        elif self.kind == "joint_s0_s1":
            raw = np.column_stack([s0, s1])
        elif self.kind == "s1_only":
            raw = s1.reshape(-1, 1)
        elif self.kind == "dup_s0":
            raw = np.column_stack([s0, s0])
        elif self.kind == "static_e0":
            raw = e0.reshape(-1, 1)
        elif self.kind == "joint_e0_e1":
            raw = np.column_stack([e0, e1])
        elif self.kind == "spline_s0":
            assert self.spline0 is not None
            return self.spline0.transform(s0.reshape(-1, 1))
        elif self.kind == "spline_s0_s1":
            assert self.spline0 is not None and self.spline1 is not None
            return np.column_stack(
                [self.spline0.transform(s0.reshape(-1, 1)), self.spline1.transform(s1.reshape(-1, 1))]
            )
        elif self.kind == "product":
            assert self.scaler is not None
            z = self.scaler.transform(np.column_stack([s0, s1]))
            return np.column_stack([z[:, 0], z[:, 1], z[:, 0] * z[:, 1]])
        else:
            raise ValueError(self.kind)
        assert self.scaler is not None
        return self.scaler.transform(raw)

    def predict(self, s0: np.ndarray, s1: np.ndarray, e0: np.ndarray, e1: np.ndarray) -> np.ndarray:
        return np.asarray(self.clf.decision_function(self.transform(s0, s1, e0, e1)), dtype=np.float64)


def _make_spline() -> SplineTransformer:
    return SplineTransformer(n_knots=4, degree=2, knots="quantile", include_bias=False)


def fit_fold(kind: str, s0, s1, e0, e1, y, C: float) -> FoldModel:
    scaler = None
    spline0 = None
    spline1 = None
    if kind == "spline_s0":
        spline0 = _make_spline().fit(s0.reshape(-1, 1))
        X = spline0.transform(s0.reshape(-1, 1))
    elif kind == "spline_s0_s1":
        spline0 = _make_spline().fit(s0.reshape(-1, 1))
        spline1 = _make_spline().fit(s1.reshape(-1, 1))
        X = np.column_stack([spline0.transform(s0.reshape(-1, 1)), spline1.transform(s1.reshape(-1, 1))])
    elif kind == "product":
        scaler = StandardScaler().fit(np.column_stack([s0, s1]))
        z = scaler.transform(np.column_stack([s0, s1]))
        X = np.column_stack([z[:, 0], z[:, 1], z[:, 0] * z[:, 1]])
    else:
        mapping = {
            "static_s0": s0.reshape(-1, 1),
            "joint_s0_s1": np.column_stack([s0, s1]),
            "s1_only": s1.reshape(-1, 1),
            "dup_s0": np.column_stack([s0, s0]),
            "static_e0": e0.reshape(-1, 1),
            "joint_e0_e1": np.column_stack([e0, e1]),
        }
        if kind not in mapping:
            raise ValueError(kind)
        scaler = StandardScaler().fit(mapping[kind])
        X = scaler.transform(mapping[kind])
    clf = LogisticRegression(
        C=float(C),
        solver="lbfgs",
        max_iter=4000,
        class_weight=None,
        random_state=0,
    )
    clf.fit(X, y)
    return FoldModel(scaler=scaler, spline0=spline0, spline1=spline1, clf=clf, kind=kind)


def fixed_folds(groups: np.ndarray, n_folds: int = 5) -> list[tuple[np.ndarray, np.ndarray]]:
    splitter = GroupKFold(n_splits=n_folds)
    dummy = np.zeros(groups.size)
    return [(train, test) for train, test in splitter.split(dummy, groups=groups)]


def select_c(s0, s1, e0, e1, y, groups, kind: str, c_grid: tuple[float, ...] = C_GRID) -> dict[str, object]:
    folds = fixed_folds(groups)
    records = []
    best_C = None
    best_loss = None
    best_pred = None
    for C in c_grid:
        pred = np.full(y.shape, np.nan)
        iters = []
        converged = True
        for train, test in folds:
            if len(np.unique(y[train])) < 2:
                raise ValueError("training fold is single-class")
            model = fit_fold(kind, s0[train], s1[train], e0[train], e1[train], y[train], C)
            pred[test] = model.predict(s0[test], s1[test], e0[test], e1[test])
            n_iter = int(np.max(model.clf.n_iter_))
            iters.append(n_iter)
            if n_iter >= 4000:
                converged = False
        loss = float(logit_loss(pred, y).mean())
        records.append({"C": C, "oof_mean_loss": loss, "max_iter_observed": max(iters), "converged": converged})
        if best_loss is None or loss < best_loss or (loss == best_loss and (best_C is None or C < best_C)):
            best_loss = loss
            best_C = C
            best_pred = pred.copy()
    assert best_C is not None and best_pred is not None and best_loss is not None
    return {
        "kind": kind,
        "selected_C": best_C,
        "oof_mean_loss": best_loss,
        "oof_logits": best_pred,
        "grid": records,
        "n_folds": len(folds),
    }


def refit_predict(kind: str, C: float, train: dict[str, np.ndarray], eval_rows: dict[str, np.ndarray]) -> dict[str, object]:
    model = fit_fold(kind, train["s0"], train["s1"], train["e0"], train["e1"], train["y"], C)
    logits = model.predict(eval_rows["s0"], eval_rows["s1"], eval_rows["e0"], eval_rows["e1"])
    loss = logit_loss(logits, eval_rows["y"])
    coef = np.asarray(model.clf.coef_, dtype=np.float64).ravel()
    return {
        "logits": logits,
        "row_loss": loss,
        "mean_loss": float(loss.mean()),
        "n_iter": int(np.max(model.clf.n_iter_)),
        "n_features": int(coef.size),
        "coefficients": [float(v) for v in coef],
        "intercept": float(model.clf.intercept_[0]),
        "train_fingerprint": {
            "scaler_mean": None if model.scaler is None else [float(v) for v in model.scaler.mean_],
            "scaler_scale": None if model.scaler is None else [float(v) for v in model.scaler.scale_],
            "coef": [float(v) for v in coef],
        },
    }


def permute_s1_within_s0_bins(s0: np.ndarray, s1: np.ndarray, *, n_bins: int, seed: int) -> np.ndarray:
    if n_bins < 2:
        raise ValueError("need at least two bins")
    edges = np.quantile(s0, np.linspace(0.0, 1.0, n_bins + 1))
    edges = np.unique(edges)
    if edges.size < 3:
        bins = np.zeros(s0.size, dtype=np.int64)
    else:
        bins = np.digitize(s0, edges[1:-1], right=False)
    rng = np.random.RandomState(seed)
    out = s1.copy()
    for b in np.unique(bins):
        idx = np.flatnonzero(bins == b)
        out[idx] = s1[idx][rng.permutation(idx.size)]
    return out
