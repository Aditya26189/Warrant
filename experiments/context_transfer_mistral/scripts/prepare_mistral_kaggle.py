"""Build isolated private Kaggle GPU datasets & kernel scripts for Mistral-7B-Instruct-v0.3 replication.

Modes:
- smoke: 32 paired questions (64 slots) with full equivalence, padding, determinism, hook-overhead,
  resumption, shard-SHA256, and effective-dtype telemetry.
- source: train (800 C0) + dev (200 C0) = 1,000 C0 slots in one session.
- calibration: calibration (600 C0 + 600 C2) = 1,200 slots.
- test_chunk1: test pairs [0:500] = 1,000 slots.
- test_chunk2: test pairs [500:1000] = 1,000 slots.

Never bundles split gold answers/aliases (`split_*.json`) or local credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_MIN_CONTROLPLANE_EXTRACT_INIT = '''"""Minimal extract init for remote execution isolation."""
from .triviaqa import is_correct, is_exact_match, normalise_answer

__all__ = ["is_correct", "is_exact_match", "normalise_answer"]
'''

_MIN_CONTROLPLANE_DETECTORS_INIT = '''"""Minimal detectors init for remote execution isolation."""
from .aggregation import AggregationError, aggregate, max_rolling_means, mean_pool

__all__ = ["AggregationError", "aggregate", "max_rolling_means", "mean_pool"]
'''

_MISTRAL_MODES = ("smoke", "smoke_fp16", "source", "calibration", "test_chunk1", "test_chunk2")


def _add_bytes(tar: tarfile.TarFile, arcname: str, data: bytes) -> None:
    ti = tarfile.TarInfo(name=arcname)
    ti.size = len(data)
    tar.addfile(ti, io.BytesIO(data))


def _compact_prompt_bytes(prompt_path: Path) -> bytes:
    lines = []
    with prompt_path.open("r", encoding="utf-8", newline="\n") as fh:
        for raw in fh:
            if not raw.strip():
                continue
            r = json.loads(raw)
            compact = {k: v for k, v in r.items() if k != "formatted_prompt"}
            lines.append(json.dumps(compact, ensure_ascii=False))
    return ("\n".join(lines) + "\n").encode("utf-8")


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


def _build_tarball_bytes(mode: str) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tar:
        code_files = [
            "experiments/__init__.py",
            "experiments/context_transfer/__init__.py",
            "experiments/context_transfer/src/__init__.py",
            "experiments/context_transfer/src/config.py",
            "experiments/context_transfer/src/context_bank.py",
            "experiments/context_transfer/src/grading.py",
            "experiments/context_transfer/src/extraction.py",
            "experiments/context_transfer_mistral/__init__.py",
            "experiments/context_transfer_mistral/configs/experiment_mistral.yaml",
            "controlplane/__init__.py",
            "controlplane/extract/triviaqa.py",
            "controlplane/detectors/aggregation.py",
        ]
        for rel in code_files:
            src = PROJECT_ROOT / rel
            if not src.exists():
                raise FileNotFoundError(f"Required bundle source missing: {src}")
            _add_bytes(tar, rel, src.read_bytes())

        m_dir = PROJECT_ROOT / "experiments/context_transfer_mistral/manifests"
        prompt_map = {
            "smoke": [("prompts_smoke_mandatory64.jsonl", "prompts_smoke_mandatory64.jsonl")],
            "smoke_fp16": [("prompts_smoke_mandatory64.jsonl", "prompts_smoke_mandatory64.jsonl")],
            "source": [
                ("prompts_train.jsonl", "prompts_train.jsonl"),
                ("prompts_dev.jsonl", "prompts_dev.jsonl"),
            ],
            "calibration": [("prompts_calibration.jsonl", "prompts_calibration.jsonl")],
            "test_chunk1": [("prompts_test.jsonl", "prompts_test.jsonl")],
            "test_chunk2": [("prompts_test.jsonl", "prompts_test.jsonl")],
        }
        for src_fn, dst_fn in prompt_map[mode]:
            p = m_dir / src_fn
            if not p.is_file():
                raise FileNotFoundError(f"Missing Mistral prompt manifest: {p}")
            _add_bytes(
                tar,
                f"experiments/context_transfer_mistral/manifests/{dst_fn}",
                _compact_prompt_bytes(p),
            )

        _add_bytes(tar, "controlplane/extract/__init__.py", _MIN_CONTROLPLANE_EXTRACT_INIT.encode("utf-8"))
        _add_bytes(tar, "controlplane/detectors/__init__.py", _MIN_CONTROLPLANE_DETECTORS_INIT.encode("utf-8"))

    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


def _make_kaggle_runner(
    mode: str, git_commit: str, payload_sha: str, archive_name: str
) -> str:
    cfg_rel = "experiments/context_transfer_mistral/configs/experiment_mistral.yaml"
    dtype_override: str | None = None
    if mode == "smoke":
        part_specs = [("smoke", "prompts_smoke_mandatory64.jsonl", None, 64, ("C0", "C2"))]
    elif mode == "smoke_fp16":
        part_specs = [("smoke_fp16", "prompts_smoke_mandatory64.jsonl", [0, 16], 32, ("C0", "C2"))]
        dtype_override = "float16"
    elif mode == "source":
        part_specs = [
            ("train", "prompts_train.jsonl", None, 800, ("C0",)),
            ("dev", "prompts_dev.jsonl", None, 200, ("C0",)),
        ]
    elif mode == "calibration":
        part_specs = [("calibration", "prompts_calibration.jsonl", None, 1200, ("C0", "C2"))]
    elif mode == "test_chunk1":
        part_specs = [("test_chunk1", "prompts_test.jsonl", [0, 500], 1000, ("C0", "C2"))]
    elif mode == "test_chunk2":
        part_specs = [("test_chunk2", "prompts_test.jsonl", [500, 1000], 1000, ("C0", "C2"))]
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    return f'''"""Isolated Kaggle GPU execution script for Mistral-7B-Instruct-v0.3 ({mode})."""

from __future__ import annotations

from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tarfile
import time

MODE = {mode!r}
SOURCE_GIT_COMMIT = {git_commit!r}
BUNDLE_SHA256 = {payload_sha!r}
ARCHIVE_NAME = {archive_name!r}
CONFIG_REL = {cfg_rel!r}
DTYPE_OVERRIDE = {dtype_override!r}
PART_SPECS = {part_specs!r}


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
        print("Installing missing GPU dependencies:", need, flush=True)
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


def _reconstruct_prompts(path: Path, tokenizer, system_prompt: str) -> list[dict]:
    records = []
    with path.open("r", encoding="utf-8", newline="\\n") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            if "formatted_prompt" not in r:
                msgs = [
                    {{"role": "system", "content": system_prompt}},
                    {{"role": "user", "content": r["user_content"]}},
                ]
                fmt = tokenizer.apply_chat_template(
                    msgs, tokenize=False, add_generation_prompt=True
                )
                got_sha = hashlib.sha256(fmt.encode("utf-8")).hexdigest()
                if got_sha != r["prompt_sha256"]:
                    raise RuntimeError(
                        f"Prompt SHA mismatch on {{r['question_id']}} {{r['condition']}}: {{got_sha}} != {{r['prompt_sha256']}}"
                    )
                r["formatted_prompt"] = fmt
            records.append(r)
    return records


def _gpu_hardware_report() -> dict:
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


def _sum_cuda_peak_mb() -> tuple[float, float]:
    import torch

    if not torch.cuda.is_available():
        return 0.0, 0.0
    alloc = sum(torch.cuda.max_memory_allocated(i) for i in range(torch.cuda.device_count()))
    res = sum(torch.cuda.max_memory_reserved(i) for i in range(torch.cuda.device_count()))
    return round(alloc / (1024**2), 2), round(res / (1024**2), 2)


def _inspect_effective_dtypes(
    model, tokenizer, sample_prompt: str, primary_layer: int, model_id: str, revision: str
) -> dict:
    import torch
    from huggingface_hub import try_to_load_from_cache
    from experiments.context_transfer.src.extraction import _decoder_blocks

    param_dtypes = dict(Counter(str(p.dtype) for p in model.parameters()))
    compute_dtypes = sorted(
        {{str(getattr(m, "compute_dtype", None)) for m in model.modules() if hasattr(m, "compute_dtype")}}
    )
    hook_dtypes = []
    blocks = _decoder_blocks(model)
    def _hook(_mod, _inp, out):
        t = out[0] if isinstance(out, tuple) else out
        hook_dtypes.append(str(t.dtype))
    h = blocks[primary_layer].register_forward_hook(_hook)
    try:
        enc = {{k: v.to(model.device) for k, v in tokenizer(sample_prompt, return_tensors="pt", add_special_tokens=False).items()}}
        with torch.inference_mode():
            model(**enc, use_cache=False)
    finally:
        h.remove()

    shard_hashes = {{}}
    cached_cfg = try_to_load_from_cache(model_id, "config.json", revision=revision)
    if isinstance(cached_cfg, str):
        snap_dir = Path(cached_cfg).parent
        for p in sorted(snap_dir.glob("*.safetensors")):
            shard_hashes[p.name] = {{"size_bytes": p.stat().st_size, "sha256": _stream_sha256(p)}}

    return {{
        "parameter_dtypes": param_dtypes,
        "bnb_compute_dtypes": compute_dtypes,
        "hook_hidden_dtype": hook_dtypes[0] if hook_dtypes else None,
        "actual_attn_implementation": getattr(model.config, "_attn_implementation", None),
        "sliding_window": getattr(model.config, "sliding_window", None),
        "shard_hashes": shard_hashes,
    }}


def _summarize_generations(rows: list[dict]) -> dict:
    by_cond = {{}}
    for cond in sorted({{str(r["condition"]) for r in rows}}):
        sub = [r for r in rows if str(r["condition"]) == cond]
        ok = [r for r in sub if r.get("technical_status") == "OK"]
        by_cond[cond] = {{
            "n_total": len(sub),
            "n_ok": len(ok),
            "n_failed": len(sub) - len(ok),
            "mean_prompt_tokens": round(statistics.mean(r["prompt_token_count"] for r in ok), 2) if ok else None,
            "mean_prefill_s": round(statistics.mean(r["prefill_seconds"] for r in ok), 4) if ok else None,
            "mean_generate_s": round(statistics.mean(r["generate_seconds"] for r in ok), 4) if ok else None,
            "mean_slot_s": round(statistics.mean(r["slot_seconds"] for r in ok), 4) if ok else None,
            "median_slot_s": round(statistics.median(r["slot_seconds"] for r in ok), 4) if ok else None,
            "mean_generated_tokens": round(statistics.mean(r["generated_token_count"] for r in ok), 2) if ok else None,
            "truncated_count": sum(1 for r in ok if r.get("truncated")),
            "max_peak_vram_allocated_mb": max((r["peak_vram_allocated_mb"] for r in ok), default=0.0),
            "max_peak_vram_reserved_mb": max((r["peak_vram_reserved_mb"] for r in ok), default=0.0),
        }}
    return by_cond


def main() -> int:
    t_start = time.perf_counter()
    kaggle_out = Path("/kaggle/working")
    if not kaggle_out.exists():
        kaggle_out = Path.cwd() / "kaggle_out"
    work_root = kaggle_out / "warrant_work"
    _unpack(work_root)
    sys.path.insert(0, str(work_root))

    _ensure_deps()

    import dataclasses
    import numpy as np
    import torch
    import transformers
    import bitsandbytes
    import accelerate

    from experiments.context_transfer.src.config import config_hash, load_experiment_config
    from experiments.context_transfer.src.extraction import (
        extract_and_generate_resumable,
        load_pinned_hf_model,
        measure_hook_overhead,
        verify_left_padding_and_batch_parity,
        verify_prefill_vs_generate_equivalence,
        verify_repeated_inference_determinism,
    )

    hw = _gpu_hardware_report()
    print("HARDWARE:", json.dumps(hw, indent=2), flush=True)
    if not hw["cuda_available"]:
        raise RuntimeError("CUDA GPU unavailable in Kaggle session")

    cfg = load_experiment_config(work_root / CONFIG_REL)
    if DTYPE_OVERRIDE is not None:
        cfg = dataclasses.replace(cfg, model=dataclasses.replace(cfg.model, dtype=DTYPE_OVERRIDE))
    for dev_i in range(torch.cuda.device_count()):
        torch.cuda.reset_peak_memory_stats(dev_i)

    t_load0 = time.perf_counter()
    model, tokenizer, model_manifest = load_pinned_hf_model(
        cfg.model.model_id,
        revision=cfg.model.revision,
        quantization=cfg.model.quantization,
        dtype=cfg.model.dtype,
        attn_implementation=cfg.model.attn_implementation,
        padding_side=cfg.model.padding_side,
    )
    torch.cuda.synchronize()
    model_load_s = time.perf_counter() - t_load0
    load_alloc_mb, load_res_mb = _sum_cuda_peak_mb()

    model_manifest["source_git_commit"] = SOURCE_GIT_COMMIT
    model_manifest["config_sha256"] = config_hash(cfg)
    model_manifest["bundle_sha256"] = BUNDLE_SHA256
    model_manifest["transformers_version"] = transformers.__version__
    model_manifest["bitsandbytes_version"] = bitsandbytes.__version__
    model_manifest["accelerate_version"] = accelerate.__version__
    model_manifest["model_load_seconds"] = round(model_load_s, 3)
    model_manifest["post_load_vram_allocated_mb"] = load_alloc_mb
    model_manifest["post_load_vram_reserved_mb"] = load_res_mb
    model_manifest["hardware"] = hw
    model_manifest["chat_template_sha256"] = hashlib.sha256(
        str(getattr(tokenizer, "chat_template", "")).encode("utf-8")
    ).hexdigest()

    m_dir = work_root / cfg.manifests_dir
    telemetry = {{
        "mode": MODE,
        "model_load_seconds": round(model_load_s, 3),
        "post_load_vram_allocated_mb": load_alloc_mb,
        "post_load_vram_reserved_mb": load_res_mb,
        "partitions": {{}},
    }}

    for idx_part, (part_label, prompt_file, chunk_slice, expected_slots, expected_conds) in enumerate(PART_SPECS):
        all_recs = _reconstruct_prompts(m_dir / prompt_file, tokenizer, cfg.model.system_prompt)
        if chunk_slice is not None:
            qids_sorted = sorted({{str(r["question_id"]) for r in all_recs}})
            keep_q = set(qids_sorted[chunk_slice[0] : chunk_slice[1]])
            recs = [r for r in all_recs if str(r["question_id"]) in keep_q]
        else:
            recs = all_recs

        cnt = dict(Counter(r["condition"] for r in recs))
        assert len(recs) == expected_slots, (part_label, len(recs), cnt)
        assert set(cnt) == set(expected_conds), (part_label, cnt)

        if idx_part == 0:
            if len(expected_conds) == 2:
                s_prompts = [r["formatted_prompt"] for r in recs if r["condition"] == expected_conds[0]][:4] + [
                    r["formatted_prompt"] for r in recs if r["condition"] == expected_conds[1]
                ][:4]
            else:
                s_prompts = [r["formatted_prompt"] for r in recs[:8]]

            dtype_info = _inspect_effective_dtypes(
                model, tokenizer, s_prompts[0], cfg.extraction.primary_layer, cfg.model.model_id, cfg.model.revision
            )
            model_manifest["runtime_inspection"] = dtype_info
            (kaggle_out / "model_manifest.json").write_text(json.dumps(model_manifest, indent=2), encoding="utf-8")

            eq_res = verify_prefill_vs_generate_equivalence(
                model, tokenizer, s_prompts, layer=cfg.extraction.primary_layer
            )
            (kaggle_out / "equivalence_check.json").write_text(json.dumps(eq_res, indent=2), encoding="utf-8")
            if not eq_res["passed"]:
                raise RuntimeError(f"Equivalence check failed: {{eq_res}}")

            if MODE == "smoke":
                pad_res = verify_left_padding_and_batch_parity(
                    model, tokenizer, s_prompts, layer=cfg.extraction.primary_layer
                )
                smoke_pairs = [r for r in recs if r["condition"] == "C0"][:2] + [
                    r for r in recs if r["condition"] == "C2"
                ][:2]
                det_res = verify_repeated_inference_determinism(
                    model, tokenizer, smoke_pairs, layer=cfg.extraction.primary_layer, max_new_tokens=cfg.model.max_new_tokens
                )
                hook_recs = [r for r in recs if r["condition"] == "C0"][:4] + [
                    r for r in recs if r["condition"] == "C2"
                ][:4]
                hook_res = measure_hook_overhead(
                    model,
                    tokenizer,
                    [r["formatted_prompt"] for r in hook_recs],
                    layers=cfg.extraction.layers,
                    question_spans=[(int(r["question_token_start"]), int(r["question_token_end"])) for r in hook_recs],
                )
                (kaggle_out / "smoke_validation_checks.json").write_text(
                    json.dumps(
                        {{
                            "left_padding_and_batch_parity": pad_res,
                            "repeated_inference_determinism": det_res,
                            "hook_overhead": hook_res,
                        }},
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                if not pad_res["passed"] or not det_res["passed"]:
                    raise RuntimeError(f"Smoke invariant failed: pad={{pad_res}} det={{det_res}}")

        out_dir = work_root / cfg.artifacts_dir / part_label
        out_dir.mkdir(parents=True, exist_ok=True)
        if MODE == "smoke":
            res_partial = extract_and_generate_resumable(
                recs[:4],
                model=model,
                tokenizer=tokenizer,
                layers=cfg.extraction.layers,
                output_dir=out_dir,
                max_new_tokens=cfg.model.max_new_tokens,
                rolling_window=cfg.extraction.rolling_window,
                rolling_stride=cfg.extraction.rolling_stride,
                extract_verbalized_confidence=False,
            )
            res = extract_and_generate_resumable(
                recs,
                model=model,
                tokenizer=tokenizer,
                layers=cfg.extraction.layers,
                output_dir=out_dir,
                max_new_tokens=cfg.model.max_new_tokens,
                rolling_window=cfg.extraction.rolling_window,
                rolling_stride=cfg.extraction.rolling_stride,
                extract_verbalized_confidence=False,
            )
            resumption_ok = (res_partial["processed_this_invocation"] == 4) and (res["processed_this_invocation"] == len(recs) - 4)
            assert resumption_ok, (res_partial, res)
        else:
            res_partial = None
            res = extract_and_generate_resumable(
                recs,
                model=model,
                tokenizer=tokenizer,
                layers=cfg.extraction.layers,
                output_dir=out_dir,
                max_new_tokens=cfg.model.max_new_tokens,
                rolling_window=cfg.extraction.rolling_window,
                rolling_stride=cfg.extraction.rolling_stride,
                extract_verbalized_confidence=False,
            )

        part_out_sub = kaggle_out / part_label
        part_out_sub.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_dir / "generations.jsonl", part_out_sub / "generations.jsonl")

        with (out_dir / "generations.jsonl").open("r", encoding="utf-8", newline="\\n") as fh:
            gen_rows = [json.loads(l) for l in fh if l.strip()]
        nan_count = 0
        for row in gen_rows:
            if row.get("technical_status") == "OK" and row.get("feature_file"):
                arrs = np.load(row["feature_file"])
                for k in arrs.files:
                    if not np.all(np.isfinite(arrs[k])):
                        nan_count += 1
        assert nan_count == 0, f"Found {{nan_count}} non-finite feature arrays in {{part_label}}"

        tar_path = kaggle_out / f"{{part_label}}_pooled_chunks.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(out_dir / "pooled_chunks", arcname="pooled_chunks")
        shutil.rmtree(out_dir / "pooled_chunks", ignore_errors=True)

        part_tel = {{
            "extraction": res,
            "resumption_check": {{"partial": res_partial, "passed": True}} if res_partial else None,
            "nonfinite_arrays": nan_count,
            "tar_bytes": tar_path.stat().st_size,
            "per_condition": _summarize_generations(gen_rows),
        }}
        telemetry["partitions"][part_label] = part_tel

    telemetry["end_to_end_script_seconds"] = round(time.perf_counter() - t_start, 2)
    (kaggle_out / f"{{MODE}}_telemetry_summary.json").write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    print("TELEMETRY:", json.dumps(telemetry, indent=2), flush=True)
    shutil.rmtree(work_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=_MISTRAL_MODES)
    parser.add_argument("--username", default="aditya26189")
    args = parser.parse_args(argv)

    raw_tar, payload_sha = _build_tarball_bytes(args.mode)
    git_commit = _git_head()

    base = PROJECT_ROOT / "experiments/context_transfer_mistral"
    bundle_dir = base / f"kaggle_bundle_{args.mode}"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    is_test = args.mode.startswith("test_")
    ds_key = "test" if is_test else ("smoke" if args.mode == "smoke_fp16" else args.mode)
    dataset_slug = f"warrant-mistral-{ds_key}-inputs"
    archive_name = f"mistral_{ds_key}_inputs.tar.xz"
    ds_dir = base / f"kaggle_dataset_{ds_key}"
    ds_dir.mkdir(parents=True, exist_ok=True)
    (ds_dir / archive_name).write_bytes(raw_tar)
    ds_meta = {
        "title": f"Warrant Mistral {ds_key} Inputs",
        "id": f"{args.username}/{dataset_slug}",
        "licenses": [{"name": "CC0-1.0"}],
    }
    (ds_dir / "dataset-metadata.json").write_text(json.dumps(ds_meta, indent=2), encoding="utf-8")

    slug = f"warrant-mistral-{args.mode.replace('_', '-')}"
    title = f"Warrant Mistral {args.mode}"
    code_name = f"run_mistral_{args.mode}.py"
    script_text = _make_kaggle_runner(args.mode, git_commit, payload_sha, archive_name)
    run_path = bundle_dir / code_name
    run_path.write_text(script_text, encoding="utf-8")

    kernel_meta = {
        "id": f"{args.username}/{slug}",
        "title": title,
        "code_file": code_name,
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": True,
        "keywords": [],
        "dataset_sources": [f"{args.username}/{dataset_slug}"],
        "kernel_sources": [],
        "competition_sources": [],
        "model_sources": [],
    }
    (bundle_dir / "kernel-metadata.json").write_text(json.dumps(kernel_meta, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "mode": args.mode,
                "bundle_dir": str(bundle_dir),
                "dataset_dir": str(ds_dir),
                "dataset_source": f"{args.username}/{dataset_slug}",
                "kernel_slug": f"{args.username}/{slug}",
                "tarball_bytes": len(raw_tar),
                "bundle_sha256": payload_sha,
                "script_bytes": run_path.stat().st_size,
                "git_commit": git_commit,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
