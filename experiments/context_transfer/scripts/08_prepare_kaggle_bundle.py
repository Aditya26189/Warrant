"""Build isolated self-contained private Kaggle kernel bundles (`smoke` or `pilot`).

Never pushes automatically from this script. Strips duplicated chat-template wrappers
for compact transport when packing `pilot`, reconstructing exact `formatted_prompt` via
the pinned tokenizer on target and asserting exact `prompt_sha256` equality prior to inference.
Zero `calibration` or `test` splits and zero credentials are ever bundled.
"""

from __future__ import annotations

import argparse
import base64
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


def _add_bytes(tar: tarfile.TarFile, arcname: str, data: bytes) -> None:
    ti = tarfile.TarInfo(name=arcname)
    ti.size = len(data)
    tar.addfile(ti, io.BytesIO(data))


def _compact_split_bytes(split_path: Path) -> bytes:
    rows = json.loads(split_path.read_text(encoding="utf-8"))
    trimmed = [
        {
            "question_id": r["question_id"],
            "question": r["question"],
            "aliases": r["aliases"],
            "primary_answer": r["primary_answer"],
            "cluster_id": r["cluster_id"],
        }
        for r in rows
    ]
    return json.dumps(trimmed, ensure_ascii=False).encode("utf-8")


def _compact_prompt_bytes(prompt_path: Path) -> bytes:
    lines = []
    with prompt_path.open("r", encoding="utf-8", newline="\n") as fh:
        for raw in fh:
            if not raw.strip():
                continue
            r = json.loads(raw)
            # Drop formatted_prompt for transport; reconstructed & verified against prompt_sha256
            compact = {k: v for k, v in r.items() if k != "formatted_prompt"}
            lines.append(json.dumps(compact, ensure_ascii=False))
    return ("\n".join(lines) + "\n").encode("utf-8")


_PARTITION_MODES = (
    "smoke",
    "pilot",
    "calibration",
    "test_chunk1",
    "test_chunk2",
    "test_instr_ctrl_chunk1",
    "test_instr_ctrl_chunk2",
)


def build_tarball_b64(*, mode: str) -> tuple[str, str, int]:
    """Create LZMA compressed tarball for strictly authorized partitions (zero leaked gold answers for cal/test)."""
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
            "experiments/context_transfer/scripts/__init__.py",
            "experiments/context_transfer/scripts/04_grade_answers.py",
            "controlplane/__init__.py",
            "controlplane/extract/triviaqa.py",
            "controlplane/detectors/aggregation.py",
        ]
        if mode == "smoke":
            code_files.extend(
                [
                    "experiments/context_transfer/configs/experiment_smoke.yaml",
                    "experiments/context_transfer/manifests/split_smoke.json",
                    "experiments/context_transfer/manifests/prompts_smoke_mandatory64.jsonl",
                ]
            )
        elif mode in _PARTITION_MODES:
            code_files.append("experiments/context_transfer/configs/experiment_tierB.yaml")
        else:
            raise ValueError(f"Unsupported bundle mode: {mode}")

        for rel in code_files:
            src = PROJECT_ROOT / rel
            if not src.exists():
                raise FileNotFoundError(f"Required bundle source missing: {src}")
            _add_bytes(tar, rel, src.read_bytes())

        m_dir = PROJECT_ROOT / "experiments/context_transfer/manifests"
        if mode == "pilot":
            for part in ("train", "dev", "pilot"):
                _add_bytes(
                    tar,
                    f"experiments/context_transfer/manifests/split_{part}.json",
                    _compact_split_bytes(m_dir / f"split_{part}.json"),
                )
            for src_name, dst_name in (
                ("prompts_train.jsonl", "prompts_train.jsonl"),
                ("prompts_dev.jsonl", "prompts_dev.jsonl"),
                ("prompts_pilot_mandatory400.jsonl", "prompts_pilot_mandatory400.jsonl"),
            ):
                _add_bytes(
                    tar,
                    f"experiments/context_transfer/manifests/{dst_name}",
                    _compact_prompt_bytes(m_dir / src_name),
                )
        elif mode == "calibration":
            _add_bytes(
                tar,
                "experiments/context_transfer/manifests/prompts_calibration.jsonl",
                _compact_prompt_bytes(m_dir / "prompts_calibration.jsonl"),
            )
        elif mode in ("test_chunk1", "test_chunk2", "test_instr_ctrl_chunk1", "test_instr_ctrl_chunk2"):
            for fn in ("prompts_test.jsonl", "prompts_test_instr_ctrl.jsonl"):
                _add_bytes(
                    tar,
                    f"experiments/context_transfer/manifests/{fn}",
                    _compact_prompt_bytes(m_dir / fn),
                )

        _add_bytes(
            tar,
            "controlplane/extract/__init__.py",
            _MIN_CONTROLPLANE_EXTRACT_INIT.encode("utf-8"),
        )
        _add_bytes(
            tar,
            "controlplane/detectors/__init__.py",
            _MIN_CONTROLPLANE_DETECTORS_INIT.encode("utf-8"),
        )

    raw = buf.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    b64 = base64.b64encode(raw).decode("ascii")
    return b64, sha, len(raw)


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


def _make_pilot_runner(
    git_commit: str, payload_sha: str, dataset_slug: str
) -> str:
    return f'''"""Self-contained Kaggle GPU pilot + source train/dev extraction (1,400 mandatory slots)."""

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

SOURCE_GIT_COMMIT = "{git_commit}"
BUNDLE_SHA256 = "{payload_sha}"
DATASET_SLUG = "{dataset_slug}"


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
        raise RuntimeError(f"Bundle SHA mismatch: {{actual_sha}} != {{BUNDLE_SHA256}}")
    work_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arc, mode="r:xz") as tar:
        tar.extractall(path=work_root, filter="data")


def _reconstruct_prompts(path: Path, tokenizer, system_prompt: str) -> list[dict]:
    records = []
    with path.open("r", encoding="utf-8", newline="\n") as fh:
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
                    f"Reconstructed prompt SHA mismatch on {{r['question_id']}} {{r['condition']}}: {{got_sha}} != {{r['prompt_sha256']}}"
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
    assert dict(Counter(r["condition"] for r in pilot_recs)) == {{"C0": 200, "C2": 200}}
    print("All 1,400 prompts reconstructed and verified against SHA-256.", flush=True)

    # Prefill vs generate equivalence on 4 C0 + 4 C2 pilot prompts
    c0_p = [r["formatted_prompt"] for r in pilot_recs if r["condition"] == "C0"][:4]
    c2_p = [r["formatted_prompt"] for r in pilot_recs if r["condition"] == "C2"][:4]
    eq_res = verify_prefill_vs_generate_equivalence(
        model, tokenizer, c0_p + c2_p, layer=cfg.extraction.primary_layer
    )
    (kaggle_out / "equivalence_check.json").write_text(json.dumps(eq_res, indent=2), encoding="utf-8")
    if not eq_res["passed"]:
        raise RuntimeError(f"Equivalence check failed: {{eq_res}}")

    schedule = [
        ("train", train_recs, False),
        ("dev", dev_recs, False),
        ("pilot", pilot_recs, True),
    ]
    telemetry = {{
        "model_load_seconds": round(model_load_s, 3),
        "post_load_vram_allocated_mb": load_alloc_mb,
        "post_load_vram_reserved_mb": load_res_mb,
        "partitions": {{}},
    }}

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

        with (out_dir / "generations.jsonl").open("r", encoding="utf-8", newline="\n") as fh:
            gen_rows = [json.loads(l) for l in fh if l.strip()]
        nan_count = 0
        for row in gen_rows:
            arrs = np.load(row["feature_file"])
            for k in arrs.files:
                if not np.all(np.isfinite(arrs[k])):
                    nan_count += 1
        assert nan_count == 0, f"Found {{nan_count}} non-finite feature arrays in {{part_name}}"

        tar_path = kaggle_out / f"{{part_name}}_pooled_chunks.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(out_dir / "pooled_chunks", arcname="pooled_chunks")
        shutil.rmtree(out_dir / "pooled_chunks", ignore_errors=True)

        telemetry["partitions"][part_name] = {{
            "extraction": res,
            "grading": json.loads((part_out_sub / "grading_summary.json").read_text(encoding="utf-8")),
            "wall_seconds": round(time.perf_counter() - t_p0, 2),
            "nonfinite_arrays": nan_count,
            "tar_bytes": tar_path.stat().st_size,
        }}
        print(f"=== FINISHED {{part_name}} ===", json.dumps(telemetry["partitions"][part_name], indent=2), flush=True)

    telemetry["end_to_end_script_seconds"] = round(time.perf_counter() - t_start, 2)
    (kaggle_out / "pilot_telemetry_summary.json").write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    shutil.rmtree(work_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _make_partition_runner(
    mode: str, git_commit: str, payload_sha: str, dataset_slug: str, archive_name: str
) -> str:
    """Self-contained private Kaggle GPU extractor for calibration or 500-pair test chunks (no gold labels)."""
    cfg_map = {
        "calibration": ("prompts_calibration.jsonl", "calibration", "None", "('C0', 'C2')", 600),
        "test_chunk1": ("prompts_test.jsonl", "test_chunk1", "(0, 500)", "('C0', 'C2')", 500),
        "test_chunk2": ("prompts_test.jsonl", "test_chunk2", "(500, 1000)", "('C0', 'C2')", 500),
        "test_instr_ctrl_chunk1": ("prompts_test_instr_ctrl.jsonl", "test_instr_ctrl_chunk1", "(0, 500)", "('C0_ctrl', 'C2_ctrl')", 500),
        "test_instr_ctrl_chunk2": ("prompts_test_instr_ctrl.jsonl", "test_instr_ctrl_chunk2", "(500, 1000)", "('C0_ctrl', 'C2_ctrl')", 500),
    }
    prompt_file, part_label, chunk_slice, cond_set, exp_q = cfg_map[mode]
    return f'''"""Self-contained private Kaggle GPU extraction ({part_label}, zero leaked gold answers)."""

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

SOURCE_GIT_COMMIT = "{git_commit}"
BUNDLE_SHA256 = "{payload_sha}"
DATASET_SLUG = "{dataset_slug}"
ARCHIVE_NAME = "{archive_name}"
PART_LABEL = "{part_label}"
PROMPT_FILE = "{prompt_file}"
CHUNK_SLICE = {chunk_slice}
EXPECTED_Q = {exp_q}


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
    matches = list(Path("/kaggle/input").rglob(ARCHIVE_NAME))
    if not matches:
        raise FileNotFoundError(f"Could not locate {{ARCHIVE_NAME}} under /kaggle/input")
    return matches[0]


def _unpack(work_root: Path, archive_path: Path | None = None) -> None:
    arc = _locate_archive(archive_path)
    actual_sha = hashlib.sha256(arc.read_bytes()).hexdigest()
    if actual_sha != BUNDLE_SHA256:
        raise RuntimeError(f"Bundle SHA mismatch: {{actual_sha}} != {{BUNDLE_SHA256}}")
    work_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arc, mode="r:xz") as tar:
        tar.extractall(path=work_root, filter="data")


def _reconstruct_prompts(path: Path, tokenizer, system_prompt: str, control_prompt: str) -> list[dict]:
    records = []
    with path.open("r", encoding="utf-8", newline="\\n") as fh:
        for line in fh:
            if not line.strip():
                continue
            r = json.loads(line)
            if "formatted_prompt" not in r:
                sp = control_prompt if r.get("condition") in ("C0_ctrl", "C2_ctrl") else system_prompt
                msgs = [
                    {{"role": "system", "content": sp}},
                    {{"role": "user", "content": r["user_content"]}},
                ]
                fmt = tokenizer.apply_chat_template(
                    msgs, tokenize=False, add_generation_prompt=True
                )
                got_sha = hashlib.sha256(fmt.encode("utf-8")).hexdigest()
                if got_sha != r["prompt_sha256"]:
                    raise RuntimeError(
                        f"Reconstructed prompt SHA mismatch on {{r['question_id']}} {{r['condition']}}: {{got_sha}} != {{r['prompt_sha256']}}"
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
    from experiments.context_transfer.src.context_bank import CONTROL_SYSTEM_PROMPT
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
    all_recs = _reconstruct_prompts(
        m_dir / PROMPT_FILE, tokenizer, cfg.model.system_prompt, CONTROL_SYSTEM_PROMPT
    )
    if CHUNK_SLICE is not None:
        qids_sorted = sorted({{str(r["question_id"]) for r in all_recs}})
        s0_i, s1_i = CHUNK_SLICE
        keep_q = set(qids_sorted[s0_i:s1_i])
        recs = [r for r in all_recs if str(r["question_id"]) in keep_q]
    else:
        recs = all_recs

    cnt = dict(Counter(r["condition"] for r in recs))
    assert len(recs) == EXPECTED_Q * 2, (len(recs), cnt)
    assert set(cnt) == set({cond_set}), cnt
    print(f"Reconstructed & verified {{len(recs)}} prompts for {{PART_LABEL}}: {{cnt}}", flush=True)

    c0_cond, c1_cond = {cond_set}
    c0_p = [r["formatted_prompt"] for r in recs if r["condition"] == c0_cond][:4]
    c2_p = [r["formatted_prompt"] for r in recs if r["condition"] == c1_cond][:4]
    eq_res = verify_prefill_vs_generate_equivalence(
        model, tokenizer, c0_p + c2_p, layer=cfg.extraction.primary_layer
    )
    (kaggle_out / "equivalence_check.json").write_text(json.dumps(eq_res, indent=2), encoding="utf-8")
    if not eq_res["passed"]:
        raise RuntimeError(f"Equivalence check failed: {{eq_res}}")

    out_dir = work_root / cfg.artifacts_dir / PART_LABEL
    out_dir.mkdir(parents=True, exist_ok=True)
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

    part_out_sub = kaggle_out / PART_LABEL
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
    assert nan_count == 0, f"Found {{nan_count}} non-finite feature arrays in {{PART_LABEL}}"

    tar_path = kaggle_out / f"{{PART_LABEL}}_pooled_chunks.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(out_dir / "pooled_chunks", arcname="pooled_chunks")
    shutil.rmtree(out_dir / "pooled_chunks", ignore_errors=True)

    telemetry = {{
        "part_label": PART_LABEL,
        "extraction": res,
        "nonfinite_arrays": nan_count,
        "tar_bytes": tar_path.stat().st_size,
        "model_load_seconds": round(model_load_s, 3),
        "post_load_vram_allocated_mb": load_alloc_mb,
        "post_load_vram_reserved_mb": load_res_mb,
        "end_to_end_script_seconds": round(time.perf_counter() - t_start, 2),
    }}
    (kaggle_out / f"{{PART_LABEL}}_telemetry_summary.json").write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    print("TELEMETRY:", json.dumps(telemetry, indent=2), flush=True)
    shutil.rmtree(work_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default="smoke", choices=_PARTITION_MODES)
    parser.add_argument("--username", default="aditya26189")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)

    default_dirs = {
        "smoke": "experiments/context_transfer/kaggle_bundle",
        "pilot": "experiments/context_transfer/kaggle_bundle_pilot",
        "calibration": "experiments/context_transfer/kaggle_bundle_cal",
        "test_chunk1": "experiments/context_transfer/kaggle_bundle_test_chunk1",
        "test_chunk2": "experiments/context_transfer/kaggle_bundle_test_chunk2",
        "test_instr_ctrl_chunk1": "experiments/context_transfer/kaggle_bundle_test_ctrl_chunk1",
        "test_instr_ctrl_chunk2": "experiments/context_transfer/kaggle_bundle_test_ctrl_chunk2",
    }
    out_dir = PROJECT_ROOT / (args.out_dir or default_dirs[args.mode])
    out_dir.mkdir(parents=True, exist_ok=True)

    b64_payload, payload_sha, payload_bytes = build_tarball_b64(mode=args.mode)
    git_commit = _git_head()

    dataset_sources: list[str] = []
    if args.mode == "smoke":
        slug = "warrant-context-transfer-smoke-extraction"
        title = "Warrant Context-Transfer Smoke Extraction"
        code_name = "run_smoke.py"
        script_text = "# Rebuild in smoke mode via dedicated builder\n"
    elif args.mode == "pilot":
        dataset_slug = "warrant-context-transfer-pilot-inputs"
        ds_dir = PROJECT_ROOT / "experiments/context_transfer/kaggle_dataset_pilot"
        ds_dir.mkdir(parents=True, exist_ok=True)
        raw_tar = base64.b64decode(b64_payload.encode("ascii"))
        (ds_dir / "pilot_inputs.tar.xz").write_bytes(raw_tar)
        ds_meta = {
            "title": "Warrant Context-Transfer Pilot Inputs",
            "id": f"{args.username}/{dataset_slug}",
            "licenses": [{"name": "CC0-1.0"}],
        }
        (ds_dir / "dataset-metadata.json").write_text(
            json.dumps(ds_meta, indent=2), encoding="utf-8"
        )
        dataset_sources = [f"{args.username}/{dataset_slug}"]
        slug = "warrant-context-transfer-pilot-extraction"
        title = "Warrant Context-Transfer Pilot Extraction"
        code_name = "run_pilot.py"
        script_text = _make_pilot_runner(git_commit, payload_sha, dataset_sources[0])
    else:
        is_cal = args.mode == "calibration"
        dataset_slug = (
            "warrant-context-transfer-cal-inputs"
            if is_cal
            else "warrant-context-transfer-test-inputs"
        )
        archive_name = "cal_inputs.tar.xz" if is_cal else "test_inputs.tar.xz"
        ds_folder = "kaggle_dataset_cal" if is_cal else "kaggle_dataset_test"
        ds_dir = PROJECT_ROOT / "experiments/context_transfer" / ds_folder
        ds_dir.mkdir(parents=True, exist_ok=True)
        raw_tar = base64.b64decode(b64_payload.encode("ascii"))
        (ds_dir / archive_name).write_bytes(raw_tar)
        ds_meta = {
            "title": (
                "Warrant Context-Transfer Calibration Inputs"
                if is_cal
                else "Warrant Context-Transfer Test Inputs"
            ),
            "id": f"{args.username}/{dataset_slug}",
            "licenses": [{"name": "CC0-1.0"}],
        }
        (ds_dir / "dataset-metadata.json").write_text(
            json.dumps(ds_meta, indent=2), encoding="utf-8"
        )
        dataset_sources = [f"{args.username}/{dataset_slug}"]
        slug = f"warrant-context-transfer-{args.mode.replace('_', '-')}"
        title = f"Warrant Context-Transfer {args.mode}"
        code_name = f"run_{args.mode}.py"
        script_text = _make_partition_runner(
            args.mode, git_commit, payload_sha, dataset_sources[0], archive_name
        )

    meta = {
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
        "dataset_sources": dataset_sources,
        "kernel_sources": [],
        "competition_sources": [],
        "model_sources": [],
    }
    (out_dir / "kernel-metadata.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    if args.mode != "smoke":
        run_path = out_dir / code_name
        run_path.write_text(script_text, encoding="utf-8")
        print(
            json.dumps(
                {
                    "mode": args.mode,
                    "bundle_dir": str(out_dir),
                    "script_bytes": run_path.stat().st_size,
                    "tarball_bytes": payload_bytes,
                    "bundle_sha256": payload_sha,
                    "git_commit": git_commit,
                    "dataset_source": dataset_sources[0] if dataset_sources else None,
                    "kernel_slug": f"{args.username}/{slug}",
                },
                indent=2,
            )
        )
    else:
        print("Use non-smoke --mode to generate updated bundles; smoke preserved intact.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
