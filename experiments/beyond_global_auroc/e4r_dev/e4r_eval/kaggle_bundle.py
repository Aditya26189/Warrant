"""Self-contained private Kaggle GPU bundle & runner builder for Warrant E4-R."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
from typing import Any

from .prompts import MAX_NEW_TOKENS_CAPS, load_prompt_slots_jsonl, save_prompt_slots_jsonl
from .scoring import E4R_BACKBONES, load_verified_frozen_probe

PROJECT_ROOT = Path(__file__).resolve().parents[4]
SUPPORTED_MODES: tuple[str, ...] = ("smoke", "dev")

_MIN_CONTROLPLANE_EXTRACT_INIT = '''"""Minimal extract init for remote execution isolation."""
from .triviaqa import is_correct, is_exact_match, normalise_answer

__all__ = ["is_correct", "is_exact_match", "normalise_answer"]
'''

_MIN_CONTROLPLANE_DETECTORS_INIT = '''"""Minimal detectors init for remote execution isolation."""
from .aggregation import AggregationError, aggregate, max_rolling_means, mean_pool

__all__ = ["AggregationError", "aggregate", "max_rolling_means", "mean_pool"]
'''

_MIN_E4R_DEV_INIT = '''"""Minimal e4r_dev init for remote execution isolation."""
'''

_MIN_BGA_ROOT_INIT = '''"""Minimal beyond_global_auroc init for remote execution isolation."""
'''

_MIN_AUDITS_INIT = '''"""Minimal audits init for remote execution isolation."""
'''

_MIN_RECON_INIT = '''"""Minimal provenance reconciliation init for remote execution isolation."""
'''


def _add_bytes(tar: tarfile.TarFile, arcname: str, data: bytes) -> None:
    ti = tarfile.TarInfo(name=arcname)
    ti.size = len(data)
    tar.addfile(ti, io.BytesIO(data))


def _git_head() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build_e4r_tarball_bytes(
    backbone: str,
    *,
    prompt_slots_path: Path | str,
    probe_path: Path | str | None = None,
    verify_frozen_sha256: bool = True,
) -> tuple[bytes, str, str]:
    """Create minimal `.tar.xz` bundle with zero answers, aliases, labels, or B4 records."""
    if backbone not in E4R_BACKBONES:
        raise ValueError(f"Unknown backbone {backbone!r}; expected {sorted(E4R_BACKBONES)}")
    spec = E4R_BACKBONES[backbone]
    resolved_probe = (
        Path(probe_path) if probe_path is not None else PROJECT_ROOT / spec.probe_rel_path
    )
    loaded_probe = load_verified_frozen_probe(
        resolved_probe,
        expected_spec=spec,
        verify_frozen_sha256=verify_frozen_sha256,
    )

    slots = load_prompt_slots_jsonl(prompt_slots_path)
    if not slots:
        raise ValueError(f"Prompt manifest is empty: {prompt_slots_path}")

    compact_buf = io.StringIO()
    for slot in slots:
        d = slot.to_compact_dict()
        compact_buf.write(json.dumps(d, ensure_ascii=False) + "\n")
    compact_bytes = compact_buf.getvalue().encode("utf-8")

    code_files = [
        "experiments/__init__.py",
        "experiments/context_transfer/__init__.py",
        "experiments/context_transfer/src/__init__.py",
        "experiments/context_transfer/src/context_bank.py",
        "experiments/context_transfer/src/grading.py",
        "experiments/context_transfer/src/extraction.py",
        "experiments/beyond_global_auroc/bga/__init__.py",
        "experiments/beyond_global_auroc/bga/metrics.py",
        "experiments/beyond_global_auroc/bga/within.py",
        "experiments/beyond_global_auroc/e4r_dev/audits/provenance_reconciliation_20261220/reconcile.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/__init__.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/candidates.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/provenance.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/retrieval.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/tokenizer.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/bm25.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/config.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/deduplication.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/chunking.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/corpus.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/indexing.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/reporting.py",
        "experiments/beyond_global_auroc/e4r_dev/retrieval/validation.py",
        "experiments/beyond_global_auroc/e4r_dev/e4r_eval/__init__.py",
        "experiments/beyond_global_auroc/e4r_dev/e4r_eval/prompts.py",
        "experiments/beyond_global_auroc/e4r_dev/e4r_eval/scoring.py",
        "experiments/beyond_global_auroc/e4r_dev/e4r_eval/metrics_e4r.py",
        "experiments/beyond_global_auroc/e4r_dev/e4r_eval/blind_grading.py",
        "controlplane/__init__.py",
        "controlplane/extract/triviaqa.py",
        "controlplane/detectors/aggregation.py",
    ]

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tar:
        for rel in code_files:
            src = PROJECT_ROOT / rel
            if not src.is_file():
                raise FileNotFoundError(f"Required bundle source missing: {src}")
            _add_bytes(tar, rel, src.read_bytes())

        _add_bytes(tar, "controlplane/extract/__init__.py", _MIN_CONTROLPLANE_EXTRACT_INIT.encode("utf-8"))
        _add_bytes(tar, "controlplane/detectors/__init__.py", _MIN_CONTROLPLANE_DETECTORS_INIT.encode("utf-8"))
        _add_bytes(tar, "experiments/beyond_global_auroc/__init__.py", _MIN_BGA_ROOT_INIT.encode("utf-8"))
        _add_bytes(tar, "experiments/beyond_global_auroc/e4r_dev/__init__.py", _MIN_E4R_DEV_INIT.encode("utf-8"))
        _add_bytes(tar, "experiments/beyond_global_auroc/e4r_dev/audits/__init__.py", _MIN_AUDITS_INIT.encode("utf-8"))
        _add_bytes(
            tar,
            "experiments/beyond_global_auroc/e4r_dev/audits/provenance_reconciliation_20261220/__init__.py",
            _MIN_RECON_INIT.encode("utf-8"),
        )
        _add_bytes(tar, "e4r_inputs/prompts_compact.jsonl", compact_bytes)
        _add_bytes(tar, "e4r_inputs/frozen_probe.json", resolved_probe.read_bytes())

    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest(), loaded_probe.file_sha256


def make_e4r_kaggle_runner_script(
    backbone: str,
    mode: str,
    *,
    git_commit: str,
    bundle_sha256: str,
    archive_name: str,
    verify_frozen_sha256: bool = True,
    dtype_override: str | None = None,
) -> str:
    """Render an isolated Kaggle GPU execution script for `qwen` or `mistral` E4-R runs."""
    if backbone not in E4R_BACKBONES:
        raise ValueError(f"Unknown backbone {backbone!r}")
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"Unknown mode {mode!r}; expected {SUPPORTED_MODES}")

    return f'''"""Isolated Kaggle GPU E4-R runner ({backbone}, {mode})."""

from __future__ import annotations

from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time

BACKBONE = {backbone!r}
MODE = {mode!r}
SOURCE_GIT_COMMIT = {git_commit!r}
BUNDLE_SHA256 = {bundle_sha256!r}
ARCHIVE_NAME = {archive_name!r}
VERIFY_FROZEN_SHA256 = {verify_frozen_sha256!r}
DTYPE_OVERRIDE = {dtype_override!r}
GENERATION_CAPS = {MAX_NEW_TOKENS_CAPS!r}


def _stream_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ensure_deps() -> None:
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    need = []
    for pkg, pip_spec in (
        ("yaml", "pyyaml"),
        ("bitsandbytes", "bitsandbytes>=0.45.0"),
        ("accelerate", "accelerate>=1.0.0"),
    ):
        if importlib.util.find_spec(pkg) is None:
            need.append(pip_spec)
    if need:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *need], check=True)


def _locate_archive() -> Path:
    matches = list(Path("/kaggle/input").rglob(ARCHIVE_NAME))
    if not matches:
        raise FileNotFoundError(f"Could not locate {{ARCHIVE_NAME}} under /kaggle/input")
    return matches[0]


def _unpack(work_root: Path) -> None:
    arc = _locate_archive()
    actual_sha = _stream_sha256(arc)
    if actual_sha != BUNDLE_SHA256:
        raise RuntimeError(f"Bundle SHA mismatch: {{actual_sha}} != {{BUNDLE_SHA256}}")
    work_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arc, mode="r:xz") as tar:
        tar.extractall(path=work_root, filter="data")


def _hardware_report() -> dict:
    import torch

    smi = ""
    try:
        smi = subprocess.run(["nvidia-smi"], capture_output=True, text=True, check=False).stdout
    except OSError:
        smi = "nvidia-smi unavailable"
    devs = []
    for i in range(torch.cuda.device_count()):
        prop = torch.cuda.get_device_properties(i)
        devs.append(
            {{
                "index": i,
                "name": prop.name,
                "total_memory_mb": round(prop.total_memory / (1024**2), 1),
                "major": prop.major,
                "minor": prop.minor,
            }}
        )
    return {{
        "cuda_available": torch.cuda.is_available(),
        "is_bf16_supported": bool(torch.cuda.is_bf16_supported()) if torch.cuda.is_available() else False,
        "device_count": torch.cuda.device_count(),
        "devices": devs,
        "nvidia_smi": smi.strip(),
    }}


def _verify_hf_snapshot_and_shards(spec, tokenizer) -> dict:
    from huggingface_hub import try_to_load_from_cache

    chat_sha = hashlib.sha256(str(getattr(tokenizer, "chat_template", "")).encode("utf-8")).hexdigest()
    cached_cfg = try_to_load_from_cache(spec.model_id, "config.json", revision=spec.revision)
    shard_hashes = {{}}
    cfg_sha = None
    idx_sha = None
    tok_cfg_sha = None
    if isinstance(cached_cfg, str):
        snap_dir = Path(cached_cfg).parent
        cfg_sha = _stream_sha256(Path(cached_cfg))
        idx_p = snap_dir / "model.safetensors.index.json"
        if idx_p.is_file():
            idx_sha = _stream_sha256(idx_p)
        tok_p = snap_dir / "tokenizer_config.json"
        if tok_p.is_file():
            tok_cfg_sha = _stream_sha256(tok_p)
        for p in sorted(snap_dir.glob("*.safetensors")):
            shard_hashes[p.name] = {{"size_bytes": p.stat().st_size, "sha256": _stream_sha256(p)}}

    if VERIFY_FROZEN_SHA256:
        if cfg_sha != spec.expected_config_sha256:
            raise RuntimeError(f"config.json SHA mismatch: {{cfg_sha}} != {{spec.expected_config_sha256}}")
        if idx_sha != spec.expected_index_sha256:
            raise RuntimeError(f"index.json SHA mismatch: {{idx_sha}} != {{spec.expected_index_sha256}}")
        if chat_sha != spec.expected_chat_template_sha256:
            raise RuntimeError(f"chat_template SHA mismatch: {{chat_sha}} != {{spec.expected_chat_template_sha256}}")
        for s_name, expected in spec.expected_shard_sha256s.items():
            got = shard_hashes.get(s_name)
            if got is None or got["sha256"] != expected["sha256"] or got["size_bytes"] != expected["size_bytes"]:
                raise RuntimeError(f"Shard verification failed for {{s_name}}: {{got}} != {{expected}}")
    return {{
        "config_sha256": cfg_sha,
        "index_sha256": idx_sha,
        "tokenizer_config_sha256": tok_cfg_sha,
        "chat_template_sha256": chat_sha,
        "shard_hashes": shard_hashes,
    }}


def main() -> int:
    t_start = time.perf_counter()
    kaggle_out = Path("/kaggle/working")
    if not kaggle_out.exists():
        kaggle_out = Path.cwd() / "kaggle_out"
        kaggle_out.mkdir(parents=True, exist_ok=True)
    work_root = kaggle_out / "warrant_work"
    _unpack(work_root)
    sys.path.insert(0, str(work_root))

    _ensure_deps()
    import torch
    import numpy as np

    from experiments.beyond_global_auroc.e4r_dev.e4r_eval.prompts import (
        load_prompt_slots_jsonl,
        tokenize_prompt_slots,
    )
    from experiments.beyond_global_auroc.e4r_dev.e4r_eval.scoring import (
        E4R_BACKBONES,
        load_verified_frozen_probe,
        run_e4r_extraction_and_scoring,
        verify_generation_cap_prefix_parity,
    )
    from experiments.context_transfer.src.extraction import (
        load_pinned_hf_model,
        verify_left_padding_and_batch_parity,
        verify_prefill_vs_generate_equivalence,
        verify_repeated_inference_determinism,
    )

    hw = _hardware_report()
    print("HARDWARE:", json.dumps(hw, indent=2), flush=True)
    if not hw["cuda_available"]:
        raise RuntimeError("CUDA GPU unavailable in Kaggle session")

    spec = E4R_BACKBONES[BACKBONE]
    dtype = DTYPE_OVERRIDE or spec.dtype
    probe = load_verified_frozen_probe(
        work_root / "e4r_inputs/frozen_probe.json",
        expected_spec=spec,
        verify_frozen_sha256=VERIFY_FROZEN_SHA256,
    )

    for dev_i in range(torch.cuda.device_count()):
        torch.cuda.reset_peak_memory_stats(dev_i)

    t_load0 = time.perf_counter()
    model, tokenizer, model_manifest = load_pinned_hf_model(
        spec.model_id,
        revision=spec.revision,
        quantization=spec.quantization,
        dtype=dtype,
        attn_implementation=spec.attn_implementation,
        padding_side=spec.padding_side,
    )
    torch.cuda.synchronize()
    load_s = time.perf_counter() - t_load0

    snap_info = _verify_hf_snapshot_and_shards(spec, tokenizer)
    model_manifest["source_git_commit"] = SOURCE_GIT_COMMIT
    model_manifest["bundle_sha256"] = BUNDLE_SHA256
    model_manifest["model_load_seconds"] = round(load_s, 3)
    model_manifest["hardware"] = hw
    model_manifest["snapshot_and_shards"] = snap_info
    model_manifest["probe"] = probe.metadata_dict()
    (kaggle_out / "model_manifest.json").write_text(json.dumps(model_manifest, indent=2), encoding="utf-8")

    compact_slots = load_prompt_slots_jsonl(work_root / "e4r_inputs/prompts_compact.jsonl")
    tok_slots = tokenize_prompt_slots(compact_slots, tokenizer=tokenizer, model_id=spec.model_id)
    for orig, tokd in zip(compact_slots, tok_slots, strict=True):
        if orig.prompt_sha256 is not None and orig.prompt_sha256 != tokd.prompt_sha256:
            raise RuntimeError(f"Prompt SHA mismatch on {{orig.question_id}} {{orig.condition}}")

    recs = [slot.to_dict() for slot in tok_slots]
    sample_prompts = [r["formatted_prompt"] for r in recs[:6]]
    eq_res = verify_prefill_vs_generate_equivalence(model, tokenizer, sample_prompts, layer=spec.selected_layer)
    if not eq_res["passed"]:
        raise RuntimeError(f"Equivalence check failed: {{eq_res}}")

    smoke_report = {{"prefill_vs_generate_equivalence": eq_res}}
    if MODE == "smoke":
        smoke_report["left_padding_and_batch_parity"] = verify_left_padding_and_batch_parity(
            model, tokenizer, sample_prompts, layer=spec.selected_layer
        )
        smoke_report["repeated_inference_determinism"] = verify_repeated_inference_determinism(
            model, tokenizer, recs[:4], layer=spec.selected_layer, max_new_tokens=GENERATION_CAPS[0]
        )
        smoke_report["generation_cap_prefix_parity"] = verify_generation_cap_prefix_parity(
            model, tokenizer, sample_prompts[:4], short_cap=GENERATION_CAPS[0], long_cap=GENERATION_CAPS[1]
        )
        for name, chk in smoke_report.items():
            if not chk.get("passed"):
                raise RuntimeError(f"Smoke invariant failed ({{name}}): {{chk}}")
    (kaggle_out / "smoke_checks.json").write_text(json.dumps(smoke_report, indent=2), encoding="utf-8")

    run_dir = work_root / "run_out"
    if MODE == "smoke" and len(recs) >= 6:
        run_e4r_extraction_and_scoring(
            recs[:5], model=model, tokenizer=tokenizer, probe=probe, output_dir=run_dir, model_id=spec.model_id, caps=GENERATION_CAPS
        )
    res = run_e4r_extraction_and_scoring(
        recs, model=model, tokenizer=tokenizer, probe=probe, output_dir=run_dir, model_id=spec.model_id, caps=GENERATION_CAPS
    )

    with (run_dir / "generations.jsonl").open("r", encoding="utf-8", newline="\\n") as fh:
        rows = [json.loads(ln) for ln in fh if ln.strip()]
    nan_count = 0
    for row in rows:
        arrs = np.load(row["feature_file"])
        for k in arrs.files:
            if not np.all(np.isfinite(arrs[k])):
                nan_count += 1
    assert nan_count == 0, f"Non-finite arrays detected: {{nan_count}}"

    shutil.copy2(run_dir / "generations.jsonl", kaggle_out / "generations.jsonl")
    with tarfile.open(kaggle_out / "pooled_chunks.tar.gz", "w:gz") as tf:
        tf.add(run_dir / "pooled_chunks", arcname="pooled_chunks")

    summary = {{
        "backbone": BACKBONE,
        "mode": MODE,
        "source_git_commit": SOURCE_GIT_COMMIT,
        "bundle_sha256": BUNDLE_SHA256,
        "n_slots": len(rows),
        "condition_counts": dict(Counter(r["condition"] for r in rows)),
        "extraction": res,
        "nonfinite_arrays": nan_count,
        "end_to_end_seconds": round(time.perf_counter() - t_start, 2),
    }}
    (kaggle_out / "telemetry_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    shutil.rmtree(work_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def prepare_e4r_kaggle_bundle(
    *,
    backbone: str,
    mode: str,
    prompt_slots_path: Path | str,
    out_dir: Path | str,
    username: str = "aditya26189",
    probe_path: Path | str | None = None,
    verify_frozen_sha256: bool = True,
    dtype_override: str | None = None,
) -> dict[str, Any]:
    """Write Kaggle dataset archive + kernel script + metadata to private `out_dir`."""
    if backbone not in E4R_BACKBONES:
        raise ValueError(f"Unknown backbone {backbone!r}")
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"Unknown mode {mode!r}")

    raw_tar, bundle_sha, probe_sha = build_e4r_tarball_bytes(
        backbone,
        prompt_slots_path=prompt_slots_path,
        probe_path=probe_path,
        verify_frozen_sha256=verify_frozen_sha256,
    )
    git_commit = _git_head()
    root = Path(out_dir)
    ds_dir = root / f"kaggle_dataset_{backbone}_{mode}"
    kn_dir = root / f"kaggle_kernel_{backbone}_{mode}"
    ds_dir.mkdir(parents=True, exist_ok=True)
    kn_dir.mkdir(parents=True, exist_ok=True)

    dataset_slug = f"warrant-e4r-{backbone}-{mode}-inputs"
    archive_name = f"e4r_{backbone}_{mode}_inputs.tar.xz"
    (ds_dir / archive_name).write_bytes(raw_tar)
    (ds_dir / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": f"Warrant E4R {backbone} {mode} Inputs",
                "id": f"{username}/{dataset_slug}",
                "licenses": [{"name": "CC0-1.0"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    code_name = f"run_e4r_{backbone}_{mode}.py"
    script_text = make_e4r_kaggle_runner_script(
        backbone,
        mode,
        git_commit=git_commit,
        bundle_sha256=bundle_sha,
        archive_name=archive_name,
        verify_frozen_sha256=verify_frozen_sha256,
        dtype_override=dtype_override,
    )
    (kn_dir / code_name).write_text(script_text, encoding="utf-8")
    (kn_dir / "kernel-metadata.json").write_text(
        json.dumps(
            {
                "id": f"{username}/warrant-e4r-{backbone}-{mode}",
                "title": f"Warrant E4R {backbone} {mode}",
                "code_file": code_name,
                "language": "python",
                "kernel_type": "script",
                "is_private": True,
                "enable_gpu": True,
                "enable_tpu": False,
                "enable_internet": True,
                "keywords": [],
                "dataset_sources": [f"{username}/{dataset_slug}"],
                "kernel_sources": [],
                "competition_sources": [],
                "model_sources": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Also copy normalized prompt slots alongside bundle for auditability (still label-free).
    save_prompt_slots_jsonl(load_prompt_slots_jsonl(prompt_slots_path), root / f"prompts_{backbone}_{mode}.jsonl")
    return {
        "backbone": backbone,
        "mode": mode,
        "dataset_dir": str(ds_dir),
        "kernel_dir": str(kn_dir),
        "archive_name": archive_name,
        "tarball_bytes": len(raw_tar),
        "bundle_sha256": bundle_sha,
        "probe_sha256": probe_sha,
        "git_commit": git_commit,
    }
