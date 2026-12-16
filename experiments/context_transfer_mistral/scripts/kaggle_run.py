"""Helper to upload private Kaggle datasets, push private GPU kernels, wait for completion, and retrieve/verify outputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import tarfile
import time
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

MISTRAL_DIR = PROJECT_ROOT / "experiments/context_transfer_mistral"


def _retry_net(fn: Any, *, attempts: int = 8, base_sleep: float = 5.0) -> Any:
    import http.client
    import requests
    import urllib3

    transient = (
        OSError,
        json.JSONDecodeError,
        requests.RequestException,
        urllib3.exceptions.HTTPError,
        http.client.HTTPException,
    )
    for attempt in range(attempts):
        try:
            return fn()
        except transient as exc:
            if attempt + 1 >= attempts:
                raise
            wait = min(60.0, base_sleep * (2**attempt))
            print(f"Transient network error ({exc}); retrying in {wait:.0f}s...", flush=True)
            time.sleep(wait)
    raise RuntimeError("Unreachable retry fallthrough")


def _dataset_exists(api: Any, dataset_ref: str) -> bool:
    slug = dataset_ref.split("/", 1)[-1]
    hits = api.dataset_list(mine=True, search=slug)
    return any(str(getattr(d, "ref", "")) == dataset_ref for d in (hits or []))


def _ensure_private_dataset(api: Any, ds_dir: Path, dataset_ref: str, *, notes: str) -> None:
    if _dataset_exists(api, dataset_ref):
        resp = api.dataset_create_version(
            str(ds_dir),
            version_notes=notes,
            quiet=False,
            convert_to_csv=False,
            delete_old_versions=False,
            dir_mode="skip",
        )
    else:
        resp = api.dataset_create_new(
            str(ds_dir),
            public=False,
            quiet=False,
            convert_to_csv=False,
            dir_mode="skip",
        )
    print("Dataset upload response:", resp, flush=True)
    for _ in range(30):
        st = str(api.dataset_status(dataset_ref)).lower()
        print(f"Dataset {dataset_ref} status: {st}", flush=True)
        if "ready" in st:
            return
        if "error" in st:
            raise RuntimeError(f"Dataset {dataset_ref} failed: {st}")
        time.sleep(5)
    raise TimeoutError(f"Timed out waiting for dataset {dataset_ref} to become ready")


def _unpack_outputs(mode: str, out_dir: Path) -> dict[str, Any]:
    art_root = MISTRAL_DIR / "artifacts"
    part_map = {
        "smoke": ["smoke"],
        "smoke_fp16": ["smoke_fp16"],
        "source": ["train", "dev"],
        "calibration": ["calibration"],
        "test_chunk1": ["test_chunk1"],
        "test_chunk2": ["test_chunk2"],
    }
    summary: dict[str, Any] = {"mode": mode, "out_dir": str(out_dir), "partitions": {}}
    for part in part_map[mode]:
        dst = art_root / part
        dst.mkdir(parents=True, exist_ok=True)
        gen_src = out_dir / part / "generations.jsonl"
        if not gen_src.is_file():
            raise FileNotFoundError(f"Missing generations.jsonl for {part} in {out_dir}")
        shutil.copy2(gen_src, dst / "generations.jsonl")
        tar_src = out_dir / f"{part}_pooled_chunks.tar.gz"
        if not tar_src.is_file():
            raise FileNotFoundError(f"Missing {tar_src}")
        with tarfile.open(tar_src, "r:gz") as tf:
            tf.extractall(path=dst, filter="data")
        npz_count = len(list((dst / "pooled_chunks").glob("*.npz")))
        n_gen = sum(1 for l in (dst / "generations.jsonl").open("r", encoding="utf-8") if l.strip())
        summary["partitions"][part] = {"generations": n_gen, "npz_files": npz_count}

    for meta_fn in (
        "model_manifest.json",
        "equivalence_check.json",
        "smoke_validation_checks.json",
        f"{mode}_telemetry_summary.json",
    ):
        src = out_dir / meta_fn
        if src.is_file():
            dst_meta = art_root / ("smoke" if mode == "smoke" else mode) / meta_fn
            dst_meta.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst_meta)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        required=True,
        choices=("smoke", "smoke_fp16", "source", "calibration", "test_chunk1", "test_chunk2"),
    )
    parser.add_argument("--skip-dataset-upload", action="store_true")
    parser.add_argument("--attach-only", action="store_true")
    parser.add_argument("--poll-seconds", type=int, default=45)
    parser.add_argument("--max-wait-minutes", type=int, default=360)
    args = parser.parse_args(argv)

    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    _retry_net(api.authenticate)
    _retry_net(api.quota_view_cli)

    ds_key = "test" if args.mode.startswith("test_") else ("smoke" if args.mode == "smoke_fp16" else args.mode)
    ds_dir = MISTRAL_DIR / f"kaggle_dataset_{ds_key}"
    ds_meta = json.loads((ds_dir / "dataset-metadata.json").read_text(encoding="utf-8"))
    dataset_ref = str(ds_meta["id"])

    bundle_dir = MISTRAL_DIR / f"kaggle_bundle_{args.mode}"
    k_meta = json.loads((bundle_dir / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert k_meta["is_private"] is True, "Kernel metadata must remain private"
    kernel_ref = str(k_meta["id"])

    if not args.attach_only:
        if not args.skip_dataset_upload:
            _ensure_private_dataset(api, ds_dir, dataset_ref, notes=f"Warrant Mistral {args.mode}")

        push_resp = _retry_net(lambda: api.kernels_push(str(bundle_dir)))
        print(f"Pushed private kernel {kernel_ref}: {push_resp}", flush=True)
    else:
        print(f"Attaching to existing kernel {kernel_ref} without re-pushing...", flush=True)

    deadline = time.time() + args.max_wait_minutes * 60
    final_status = ""
    while time.time() < deadline:
        time.sleep(args.poll_seconds)
        st_obj = _retry_net(lambda: api.kernels_status(kernel_ref))
        status_str = str(getattr(st_obj, "status", st_obj))
        fail_msg = getattr(st_obj, "failure_message", getattr(st_obj, "failureMessage", None))
        print(f"[{time.strftime('%H:%M:%S')}] {kernel_ref}: {status_str}", flush=True)
        if "COMPLETE" in status_str.upper():
            final_status = status_str
            break
        if "ERROR" in status_str.upper() or "CANCEL" in status_str.upper():
            err_dir = MISTRAL_DIR / f"kaggle_out_{args.mode}"
            err_dir.mkdir(parents=True, exist_ok=True)
            _retry_net(lambda: api.kernels_output(kernel_ref, path=str(err_dir), force=True, quiet=False))
            raise RuntimeError(f"Kernel {kernel_ref} ended with {status_str}: {fail_msg} (logs in {err_dir})")
    else:
        raise TimeoutError(f"Kernel {kernel_ref} exceeded max wait ({args.max_wait_minutes} min)")

    out_dir = MISTRAL_DIR / f"kaggle_out_{args.mode}"
    out_dir.mkdir(parents=True, exist_ok=True)
    token: str | None = None
    downloaded: list[str] = []
    while True:
        cur_tok = token
        files, token = _retry_net(
            lambda tok=cur_tok: api.kernels_output(kernel_ref, path=str(out_dir), force=True, quiet=False, page_token=tok)
        )
        downloaded.extend(files or [])
        if not token:
            break

    unpacked = _unpack_outputs(args.mode, out_dir)
    print("UNPACKED:", json.dumps({"status": final_status, "files": downloaded, **unpacked}, indent=2), flush=True)
    _retry_net(api.quota_view_cli)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
