"""Configuration dataclasses and deterministic hashing for context_transfer."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

__all__ = [
    "ContextBankConfig",
    "DatasetConfig",
    "ExperimentConfig",
    "ExtractionConfig",
    "GradingConfig",
    "ModelConfig",
    "ProbeConfig",
    "StatsConfig",
    "config_hash",
    "load_experiment_config",
]


@dataclass(frozen=True)
class ModelConfig:
    model_id: str = "Qwen/Qwen2.5-7B-Instruct"
    revision: str = "a09a35458c702b33eeacc393d103063234e8bc28"
    quantization: str = "nf4"
    dtype: str = "bfloat16"
    attn_implementation: str = "sdpa"
    padding_side: str = "left"
    system_prompt: str = (
        "Answer the question with only the concise factual answer. "
        "Do not explain or add extra commentary."
    )
    max_new_tokens: int = 24
    do_sample: bool = False


@dataclass(frozen=True)
class DatasetConfig:
    dataset_name: str = "mandarjoshi/trivia_qa"
    dataset_config: str = "rc.nocontext"
    primary_split: str = "validation"
    seed: int = 1729
    n_train: int = 800
    n_dev: int = 200
    n_calibration: int = 600
    n_test: int = 1000
    n_smoke: int = 32
    n_pilot: int = 200
    near_dup_jaccard_threshold: float = 0.85


@dataclass(frozen=True)
class ContextBankConfig:
    corpus_name: str = "Salesforce/wikitext"
    corpus_config: str = "wikitext-103-raw-v1"
    target_tokens_c2: int = 1024
    tolerance_fraction: float = 0.05
    target_tokens_c1: int = 256
    semantic_similarity_max_c2: float = 0.25
    semantic_similarity_min_c3: float = 0.30
    seed: int = 20261214


@dataclass(frozen=True)
class ExtractionConfig:
    layers: tuple[int, ...] = (14, 17, 20, 23, 26)
    primary_layer: int = 23
    pooling_strategies: tuple[str, ...] = (
        "last_token",
        "mean_pool",
        "max_rolling_means",
        "question_span_mean",
        "question_end",
    )
    rolling_window: int = 64
    rolling_stride: int = 32
    prefill_chunk_tokens: int = 2048
    batch_size: int = 1
    equivalence_check_items: int = 8


@dataclass(frozen=True)
class ProbeConfig:
    c_grid: tuple[float, ...] = (0.0001, 0.001, 0.01, 0.1, 1.0)
    class_weight: str = "balanced"
    standardize: bool = True
    max_iter: int = 2000
    solver: str = "lbfgs"
    seed: int = 1729
    tfidf_max_features: int = 20000
    tfidf_ngram_range: tuple[int, int] = (1, 2)


@dataclass(frozen=True)
class GradingConfig:
    short_alias_min_len: int = 3
    max_response_words_unflagged: int = 12
    audit_sample_per_stratum: int = 25
    seed: int = 1729


@dataclass(frozen=True)
class StatsConfig:
    np_budget_B: float = 0.05
    np_delta: float = 0.05
    alpha: float = 0.05
    auroc_noninferiority_margin: float = -0.05
    recall_deterioration_margin: float = -0.10
    min_source_auroc_lower: float = 0.70
    n_bootstrap: int = 5000
    low_fpr_max: float = 0.10
    seed: int = 1729


@dataclass(frozen=True)
class ExperimentConfig:
    experiment_name: str = "context_transfer_tierB"
    artifacts_dir: str = "experiments/context_transfer/artifacts"
    manifests_dir: str = "experiments/context_transfer/manifests"
    reports_dir: str = "experiments/context_transfer/reports"
    model: ModelConfig = field(default_factory=ModelConfig)
    dataset: DatasetConfig = field(default_factory=DatasetConfig)
    context_bank: ContextBankConfig = field(default_factory=ContextBankConfig)
    extraction: ExtractionConfig = field(default_factory=ExtractionConfig)
    probe: ProbeConfig = field(default_factory=ProbeConfig)
    grading: GradingConfig = field(default_factory=GradingConfig)
    stats: StatsConfig = field(default_factory=StatsConfig)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _merge_dataclass(cls: type, raw: dict[str, Any] | None) -> Any:
    if not raw:
        return cls()
    valid = {f.name for f in cls.__dataclass_fields__.values()}
    unknown = set(raw) - valid
    if unknown:
        raise ValueError(f"Unknown keys for {cls.__name__}: {sorted(unknown)}")
    coerced = {}
    for k, v in raw.items():
        if isinstance(v, list):
            coerced[k] = tuple(v)
        else:
            coerced[k] = v
    return cls(**coerced)


def load_experiment_config(path: str | Path) -> ExperimentConfig:
    """Load and validate an experiment YAML configuration."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("Experiment config root must be a YAML mapping")
    top_keys = {
        "experiment_name",
        "artifacts_dir",
        "manifests_dir",
        "reports_dir",
        "model",
        "dataset",
        "context_bank",
        "extraction",
        "probe",
        "grading",
        "stats",
    }
    unknown = set(raw) - top_keys
    if unknown:
        raise ValueError(f"Unknown top-level config keys: {sorted(unknown)}")
    return ExperimentConfig(
        experiment_name=raw.get("experiment_name", "context_transfer_tierB"),
        artifacts_dir=raw.get(
            "artifacts_dir", "experiments/context_transfer/artifacts"
        ),
        manifests_dir=raw.get(
            "manifests_dir", "experiments/context_transfer/manifests"
        ),
        reports_dir=raw.get(
            "reports_dir", "experiments/context_transfer/reports"
        ),
        model=_merge_dataclass(ModelConfig, raw.get("model")),
        dataset=_merge_dataclass(DatasetConfig, raw.get("dataset")),
        context_bank=_merge_dataclass(ContextBankConfig, raw.get("context_bank")),
        extraction=_merge_dataclass(ExtractionConfig, raw.get("extraction")),
        probe=_merge_dataclass(ProbeConfig, raw.get("probe")),
        grading=_merge_dataclass(GradingConfig, raw.get("grading")),
        stats=_merge_dataclass(StatsConfig, raw.get("stats")),
    )


def config_hash(cfg: ExperimentConfig) -> str:
    """Canonical SHA-256 hex digest of normalized ExperimentConfig."""
    payload = json.dumps(cfg.to_dict(), sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
