"""Self-contained Kaggle GPU pilot + source train/dev extraction (1,400 mandatory slots)."""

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

SOURCE_GIT_COMMIT = "eda84eeb086627e6f7e9591cbefb7deca494ff7c"
BUNDLE_SHA256 = "8a9454987a1938e40663cbea8343c9d43d8bf812fe419d654cf85589aec2872f"
DATASET_SLUG = "aditya26189/warrant-context-transfer-pilot-inputs"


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


def _locate_archive(local_fallback: Path | None = None) -> Path:
    if local_fallback and local_fallback.is_file():
        return local_fallback
    matches = list(Path("/kaggle/input").rglob("pilot_inputs.tar.xz"))
    if not matches:
        raise FileNotFoundError("Could not locate pilot_inputs.tar.xz under /kaggle/input")
    return matches[0]


def _unpack(work_root: Path, archive_path: Path | None = None) -> None:
    arc = _locate_archive(archive_path)
    actual_sha = hashlib.sha256(arc.read_bytes()).hexdigest()
    if actual_sha != BUNDLE_SHA256:
        raise RuntimeError(f"Bundle SHA mismatch: {actual_sha} != {BUNDLE_SHA256}")
    work_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arc, mode="r:xz") as tar:
        tar.extractall(path=work_root, filter="data")


def _reconstruct_prompts(path: Path, tokenizer, system_prompt: str) -> list[dict]:
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if "formatted_prompt" not in r:
            msgs = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": r["user_content"]},
            ]
            fmt = tokenizer.apply_chat_template(
                msgs, tokenize=False, add_generation_prompt=True
            )
            got_sha = hashlib.sha256(fmt.encode("utf-8")).hexdigest()
            if got_sha != r["prompt_sha256"]:
                raise RuntimeError(
                    f"Reconstructed prompt SHA mismatch on {r['question_id']} {r['condition']}: {got_sha} != {r['prompt_sha256']}"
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
            {
                "index": i,
                "name": prop.name,
                "total_memory_mb": round(prop.total_memory / (1024**2), 1),
                "major": prop.major,
                "minor": prop.minor,
            }
        )
    return {
        "cuda_available": torch.cuda.is_available(),
        "device_count": torch.cuda.device_count(),
        "devices": devs,
        "nvidia_smi": smi.strip(),
    }


def _sum_cuda_peak_mb() -> tuple[float, float]:
    import torch

    if not torch.cuda.is_available():
        return 0.0, 0.0
    alloc = sum(torch.cuda.max_memory_allocated(i) for i in range(torch.cuda.device_count()))
    res = sum(torch.cuda.max_memory_reserved(i) for i in range(torch.cuda.device_count()))
    return round(alloc / (1024**2), 2), round(res / (1024**2), 2)


def main() -> int:
    t_start = time.perf_counter()
    kaggle_out = Path("/kaggle/working")
    if not kaggle_out.exists():
        kaggle_out = Path.cwd() / "kaggle_out"
    work_root = kaggle_out / "warrant_work"
    _unpack(work_root)
    sys.path.insert(0, str(work_root))

    _ensure_deps()

    import numpy as np
    import torch
    import transformers
    import bitsandbytes
    import accelerate

    from experiments.context_transfer.src.config import config_hash, load_experiment_config
    from experiments.context_transfer.src.extraction import (
        extract_and_generate_resumable,
        load_pinned_hf_model,
        verify_prefill_vs_generate_equivalence,
    )

    hw = _gpu_hardware_report()
    print("HARDWARE:", json.dumps(hw, indent=2), flush=True)
    if not hw["cuda_available"]:
        raise RuntimeError("CUDA GPU unavailable in Kaggle session")

    cfg_path = work_root / "experiments/context_transfer/configs/experiment_tierB.yaml"
    cfg = load_experiment_config(cfg_path)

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
    (kaggle_out / "model_manifest.json").write_text(json.dumps(model_manifest, indent=2), encoding="utf-8")

    m_dir = work_root / cfg.manifests_dir
    train_recs = _reconstruct_prompts(m_dir / "prompts_train.jsonl", tokenizer, cfg.model.system_prompt)
    dev_recs = _reconstruct_prompts(m_dir / "prompts_dev.jsonl", tokenizer, cfg.model.system_prompt)
    pilot_recs = _reconstruct_prompts(m_dir / "prompts_pilot_mandatory400.jsonl", tokenizer, cfg.model.system_prompt)
    assert len(train_recs) == 800 and len(dev_recs) == 200 and len(pilot_recs) == 400
    assert dict(Counter(r["condition"] for r in pilot_recs)) == {"C0": 200, "C2": 200}
    print("All 1,400 prompts reconstructed and verified against SHA-256.", flush=True)

    # Prefill vs generate equivalence on 4 C0 + 4 C2 pilot prompts
    c0_p = [r["formatted_prompt"] for r in pilot_recs if r["condition"] == "C0"][:4]
    c2_p = [r["formatted_prompt"] for r in pilot_recs if r["condition"] == "C2"][:4]
    eq_res = verify_prefill_vs_generate_equivalence(
        model, tokenizer, c0_p + c2_p, layer=cfg.extraction.primary_layer
    )
    (kaggle_out / "equivalence_check.json").write_text(json.dumps(eq_res, indent=2), encoding="utf-8")
    if not eq_res["passed"]:
        raise RuntimeError(f"Equivalence check failed: {eq_res}")

    schedule = [
        ("train", train_recs, False),
        ("dev", dev_recs, False),
        ("pilot", pilot_recs, True),
    ]
    telemetry = {
        "model_load_seconds": round(model_load_s, 3),
        "post_load_vram_allocated_mb": load_alloc_mb,
        "post_load_vram_reserved_mb": load_res_mb,
        "partitions": {},
    }

    for part_name, part_recs, run_vc in schedule:
        t_p0 = time.perf_counter()
        out_dir = work_root / cfg.artifacts_dir / part_name
        out_dir.mkdir(parents=True, exist_ok=True)
        res = extract_and_generate_resumable(
            part_recs,
            model=model,
            tokenizer=tokenizer,
            layers=cfg.extraction.layers,
            output_dir=out_dir,
            max_new_tokens=cfg.model.max_new_tokens,
            rolling_window=cfg.extraction.rolling_window,
            rolling_stride=cfg.extraction.rolling_stride,
            extract_verbalized_confidence=run_vc,
        )
        orig_cwd = os.getcwd()
        os.chdir(work_root)
        try:
            subprocess.run(
                [
                    sys.executable,
                    "experiments/context_transfer/scripts/04_grade_answers.py",
                    "--config", "experiments/context_transfer/configs/experiment_tierB.yaml",
                    "--partition", part_name,
                ],
                check=True,
            )
        finally:
            os.chdir(orig_cwd)

        part_out_sub = kaggle_out / part_name
        part_out_sub.mkdir(parents=True, exist_ok=True)
        for fn in (
            "generations.jsonl",
            "graded_decisions.json",
            "grading_summary.json",
            "audit_sample.json",
            "blind_adjudication_queue.json",
            "blind_adjudication_keymap.json",
        ):
            shutil.copy2(out_dir / fn, part_out_sub / fn)

        gen_rows = [json.loads(l) for l in (out_dir / "generations.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        nan_count = 0
        for row in gen_rows:
            arrs = np.load(row["feature_file"])
            for k in arrs.files:
                if not np.all(np.isfinite(arrs[k])):
                    nan_count += 1
        assert nan_count == 0, f"Found {nan_count} non-finite feature arrays in {part_name}"

        tar_path = kaggle_out / f"{part_name}_pooled_chunks.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(out_dir / "pooled_chunks", arcname="pooled_chunks")
        shutil.rmtree(out_dir / "pooled_chunks", ignore_errors=True)

        telemetry["partitions"][part_name] = {
            "extraction": res,
            "grading": json.loads((part_out_sub / "grading_summary.json").read_text(encoding="utf-8")),
            "wall_seconds": round(time.perf_counter() - t_p0, 2),
            "nonfinite_arrays": nan_count,
            "tar_bytes": tar_path.stat().st_size,
        }
        print(f"=== FINISHED {part_name} ===", json.dumps(telemetry["partitions"][part_name], indent=2), flush=True)

    telemetry["end_to_end_script_seconds"] = round(time.perf_counter() - t_start, 2)
    (kaggle_out / "pilot_telemetry_summary.json").write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    shutil.rmtree(work_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
