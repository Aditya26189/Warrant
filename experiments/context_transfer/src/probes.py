"""Probe training, frozen serialization, and baseline detectors.

Key design guarantees:
1. Scaler (StandardScaler) fits on training features ONLY.
2. Layer and C hyperparameter selection runs on source DEV only (zero shifted/test use).
3. Retains exact linear logits `s = w^T z + b` (higher = greater predicted error
   likelihood y=1) alongside monotonic logistic probabilities `1 / (1 + exp(-s))`.
4. Includes all required baselines: random allocation, question TF-IDF + LogisticRegression,
   question-only frozen probe, and optional difference-in-means direction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from .metrics import binary_auroc

__all__ = [
    "DiffInMeansProbe",
    "LinearProbeWithLogits",
    "TfidfTextProbe",
    "select_layer_and_c",
]


@dataclass
class LinearProbeWithLogits:
    """Standardized L2 logistic regression exposing exact linear logit parameterization."""

    C: float = 0.001
    class_weight: str | None = "balanced"
    standardize: bool = True
    max_iter: int = 2000
    solver: str = "lbfgs"
    seed: int = 1729
    scaler_: StandardScaler | None = None
    clf_: LogisticRegression | None = None
    n_features_: int = 0

    def fit(self, X: np.ndarray, y: np.ndarray) -> "LinearProbeWithLogits":
        X_arr = np.asarray(X, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.int64)
        if X_arr.ndim != 2:
            raise ValueError(f"Expected 2D feature matrix, got shape {X_arr.shape}")
        if X_arr.shape[0] != y_arr.shape[0]:
            raise ValueError("Mismatched feature and label row counts")
        uniq = np.unique(y_arr)
        if not np.array_equal(uniq, np.array([0, 1])):
            raise ValueError(f"Expected binary labels {{0, 1}}, got {uniq.tolist()}")

        if self.standardize:
            self.scaler_ = StandardScaler()
            Z = self.scaler_.fit_transform(X_arr)
        else:
            self.scaler_ = None
            Z = X_arr

        self.clf_ = LogisticRegression(
            C=self.C,
            class_weight=self.class_weight,
            max_iter=self.max_iter,
            solver=self.solver,
            random_state=self.seed,
        )
        self.clf_.fit(Z, y_arr)
        if list(self.clf_.classes_) != [0, 1]:
            raise RuntimeError(f"Unexpected class order: {self.clf_.classes_}")
        self.n_features_ = int(X_arr.shape[1])
        return self

    def transform_z(self, X: np.ndarray) -> np.ndarray:
        """Transform raw features using the frozen training scaler."""
        X_arr = np.asarray(X, dtype=np.float64)
        if self.clf_ is None:
            raise RuntimeError("Probe not fitted")
        if self.scaler_ is None:
            return X_arr
        return self.scaler_.transform(X_arr)

    @property
    def w(self) -> np.ndarray:
        """Linear probe weight vector in standardized representation space (y=1 positive)."""
        if self.clf_ is None:
            raise RuntimeError("Probe not fitted")
        return np.asarray(self.clf_.coef_[0], dtype=np.float64)

    @property
    def b(self) -> float:
        """Linear probe intercept."""
        if self.clf_ is None:
            raise RuntimeError("Probe not fitted")
        return float(self.clf_.intercept_[0])

    def score_logits(self, X: np.ndarray) -> np.ndarray:
        """Return log-odds scores `s = w^T z + b` where higher = higher P(error)."""
        Z = self.transform_z(X)
        return Z @ self.w + self.b

    def score_probs(self, X: np.ndarray) -> np.ndarray:
        """Return logistic probabilities `P(y=1 | x)`."""
        Z = self.transform_z(X)
        assert self.clf_ is not None
        return np.asarray(self.clf_.predict_proba(Z)[:, 1], dtype=np.float64)

    def state_dict(self) -> dict[str, Any]:
        if self.clf_ is None:
            raise RuntimeError("Probe not fitted")
        return {
            "C": float(self.C),
            "class_weight": self.class_weight,
            "standardize": bool(self.standardize),
            "max_iter": int(self.max_iter),
            "solver": self.solver,
            "seed": int(self.seed),
            "n_features": self.n_features_,
            "w": self.w.tolist(),
            "b": self.b,
            "scaler_mean": self.scaler_.mean_.tolist() if self.scaler_ is not None else None,
            "scaler_scale": self.scaler_.scale_.tolist() if self.scaler_ is not None else None,
        }

    @classmethod
    def from_state_dict(cls, state: dict[str, Any]) -> "LinearProbeWithLogits":
        obj = cls(
            C=float(state["C"]),
            class_weight=state.get("class_weight", "balanced"),
            standardize=bool(state["standardize"]),
            max_iter=int(state.get("max_iter", 2000)),
            solver=str(state.get("solver", "lbfgs")),
            seed=int(state.get("seed", 1729)),
        )
        w = np.asarray(state["w"], dtype=np.float64)
        b = float(state["b"])
        clf = LogisticRegression()
        clf.classes_ = np.array([0, 1], dtype=np.int64)
        clf.coef_ = w.reshape(1, -1)
        clf.intercept_ = np.array([b], dtype=np.float64)
        obj.clf_ = clf
        obj.n_features_ = int(w.size)
        if state.get("scaler_mean") is not None:
            sc = StandardScaler()
            sc.mean_ = np.asarray(state["scaler_mean"], dtype=np.float64)
            sc.scale_ = np.asarray(state["scaler_scale"], dtype=np.float64)
            sc.var_ = sc.scale_ ** 2
            sc.n_features_in_ = obj.n_features_
            obj.scaler_ = sc
        return obj


@dataclass
class TfidfTextProbe:
    """TF-IDF + L2 LogisticRegression question/prompt text baseline."""

    C: float = 1.0
    max_features: int = 20000
    ngram_range: tuple[int, int] = (1, 2)
    class_weight: str | None = "balanced"
    seed: int = 1729
    vectorizer_: TfidfVectorizer | None = None
    clf_: LogisticRegression | None = None

    def fit(self, texts: Sequence[str], y: np.ndarray) -> "TfidfTextProbe":
        y_arr = np.asarray(y, dtype=np.int64)
        self.vectorizer_ = TfidfVectorizer(
            max_features=self.max_features,
            ngram_range=self.ngram_range,
            lowercase=True,
        )
        X = self.vectorizer_.fit_transform(list(texts))
        self.clf_ = LogisticRegression(
            C=self.C,
            class_weight=self.class_weight,
            max_iter=2000,
            solver="lbfgs",
            random_state=self.seed,
        )
        self.clf_.fit(X, y_arr)
        return self

    def score_logits(self, texts: Sequence[str]) -> np.ndarray:
        if self.vectorizer_ is None or self.clf_ is None:
            raise RuntimeError("TfidfTextProbe not fitted")
        X = self.vectorizer_.transform(list(texts))
        return np.asarray(self.clf_.decision_function(X), dtype=np.float64)


@dataclass
class DiffInMeansProbe:
    """Optional unregularized difference-in-means linear direction baseline in z-space."""

    seed: int = 1729
    scaler_: StandardScaler | None = None
    w_: np.ndarray | None = None
    b_: float = 0.0

    def fit(self, X: np.ndarray, y: np.ndarray) -> "DiffInMeansProbe":
        X_arr = np.asarray(X, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.int64)
        self.scaler_ = StandardScaler()
        Z = self.scaler_.fit_transform(X_arr)
        mu1 = Z[y_arr == 1].mean(axis=0)
        mu0 = Z[y_arr == 0].mean(axis=0)
        diff = mu1 - mu0
        norm = float(np.linalg.norm(diff))
        self.w_ = (diff / norm) if norm > 0 else diff
        mid = 0.5 * (mu1 + mu0)
        self.b_ = -float(np.dot(self.w_, mid))
        return self

    def score_logits(self, X: np.ndarray) -> np.ndarray:
        if self.scaler_ is None or self.w_ is None:
            raise RuntimeError("DiffInMeansProbe not fitted")
        Z = self.scaler_.transform(np.asarray(X, dtype=np.float64))
        return Z @ self.w_ + self.b_


def select_layer_and_c(
    train_by_layer: dict[int, np.ndarray],
    y_train: np.ndarray,
    dev_by_layer: dict[int, np.ndarray],
    y_dev: np.ndarray,
    *,
    layers: Sequence[int],
    c_grid: Sequence[float],
    class_weight: str | None = "balanced",
    standardize: bool = True,
    max_iter: int = 2000,
    solver: str = "lbfgs",
    seed: int = 1729,
) -> tuple[int, float, LinearProbeWithLogits, list[dict[str, Any]]]:
    """Select `(layer, C)` maximizing source DEV AUROC; refit/return best fitted probe."""
    grid_results: list[dict[str, Any]] = []
    best_auroc = -1.0
    best_layer = int(layers[0])
    best_C = float(c_grid[0])
    best_probe: LinearProbeWithLogits | None = None

    for lyr in layers:
        X_tr = train_by_layer[lyr]
        X_dv = dev_by_layer[lyr]
        for C in c_grid:
            probe = LinearProbeWithLogits(
                C=float(C),
                class_weight=class_weight,
                standardize=standardize,
                max_iter=max_iter,
                solver=solver,
                seed=seed,
            ).fit(X_tr, y_train)
            dv_logits = probe.score_logits(X_dv)
            dv_auroc = binary_auroc(y_dev, dv_logits)
            grid_results.append(
                {
                    "layer": int(lyr),
                    "C": float(C),
                    "dev_auroc": dv_auroc,
                }
            )
            if dv_auroc is not None and dv_auroc > best_auroc:
                best_auroc = dv_auroc
                best_layer = int(lyr)
                best_C = float(C)
                best_probe = probe

    if best_probe is None:
        raise RuntimeError("Could not evaluate valid DEV AUROC across layer/C grid")
    return best_layer, best_C, best_probe, grid_results
