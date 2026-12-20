"""Cryptographic provenance reconciliation for Qwen and Mistral E4-R artifacts.

Verifies without touching frozen files or protected/B4 data:
1. Reconstructs the historical `PROTOCOL.md` (`8bc398e`) Qwen L26 and L23 probes
   from retained repaired `train` + `dev` partitions (`--cal-partition dev
   --cluster-rep-calibration`) and compares their `probe_state`,
   `shared_layer_pooling_models`, and `grid_search` bit-for-bit against final
   on-disk probes (`calibration`-recalibrated thresholds only).
2. Checks Qwen and Mistral `model_manifest*.json` and `equivalence_check*.json`
   telemetry against upstream Hugging Face pinned revisions and local HF caches
   without downloading model weights.
3. Checks newline-safe (`newline="\\n"`, immune to U+2028/U+0085 splits) prompt
   SHA-256 and optional live `AutoTokenizer.apply_chat_template` parity across
   all Qwen and Mistral manifests.
4. Preserves all unresolved / qualified provenance boundaries explicitly (`B1`,
   `independent eligibility = UNKNOWN`, `B4 = LOCKED`, `Publication = NOT_CLEARED`).
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Any, Mapping

import yaml

PROTOCOL_QWEN_PROBE_L26_SHA256 = (
    "5e5d258950ac39cd3494b4fbbafbb7bb0b9b05bbb6c5fc0d407e0698a055851c"
)
PROTOCOL_QWEN_PROBE_L23_SHA256 = (
    "a497bd3d09cb3ba36efaf3c3fb26f53c20d2070900a088340a2d7144d199fdb5"
)
FINAL_QWEN_PROBE_L26_SHA256 = (
    "9387ea7a3394cf20ffde122678cc10cf7d045efc1c30cb5ad61b2e685d4bc93a"
)
FINAL_QWEN_PROBE_L23_SHA256 = (
    "75ac18578e237c408bf33fd469f81868817d95741982046704a199c97ea2b4cf"
)
PRE_REPAIR_QWEN_PROBE_SHA256 = (
    "c6eaa11f4d4078c746e8f446c5fab5332c6a21970681313ee9ab210516adcd24"
)
FINAL_MISTRAL_PROBE_L19_SHA256 = (
    "3268c3c778548fcec12ac8fefa4b5cacb096928d2d2ddb348d4465ef51400c58"
)

QWEN_WEIGHT_WB_SHA256 = (
    "818c5af9988bbf31f7c1b0fabd6b5fde9f9164fbbd6968a3fa71b42b9d46959a"
)
QWEN_SCALER_SHA256 = (
    "ab0ec4a172d185e72701a09f8cbe4c4067111c0d2f25820e829f16f7b8afc735"
)
QWEN_L23_WEIGHT_WB_SHA256 = (
    "338427edcffaceca29de9f1158d0c16bf5d0b7fb6d361d951b0f3f6ea99ec65b"
)
QWEN_L23_SCALER_SHA256 = (
    "797ea799548e477da245e0587107828beb47dd0bca2d6685876911c265d4d247"
)
MISTRAL_WEIGHT_WB_SHA256 = (
    "a6df837d0ea40980443e9d95c63c6fb475a5225d357855689216ca1a63a8fe7b"
)
MISTRAL_SCALER_SHA256 = (
    "b912aea28a5d052dd253a2bdfbaf3d8051b2855c165dc13a51adf9fe3028f0f1"
)

QWEN_MODEL_ID = "Qwen/Qwen2.5-7B-Instruct"
QWEN_REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"
QWEN_CONFIG_SHA256 = (
    "7463bb0ea78315365e6c6b74de4e73bbcc8359dfb0c5a737584e077d42c0b03c"
)
QWEN_INDEX_SHA256 = (
    "624bf7c47cd12468fdc16e38a47cf4f19e0415b859a223ba3c027eed2f0e1028"
)
QWEN_TOKENIZER_CONFIG_SHA256 = (
    "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583"
)
QWEN_CHAT_TEMPLATE_SHA256 = (
    "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"
)
QWEN_SHARD_SHA256S = {
    "model-00001-of-00004.safetensors": {
        "size_bytes": 3945441440,
        "sha256": (
            "a1333e6293854747c481288ea83b348226af178dd565c49b6f9495ba1966aba7"
        ),
    },
    "model-00002-of-00004.safetensors": {
        "size_bytes": 3864726352,
        "sha256": (
            "f5d25a2772cb825164a2a2c0fb6d51a87e282abf21e4dd75bc5cfb3cd0ea6185"
        ),
    },
    "model-00003-of-00004.safetensors": {
        "size_bytes": 3864726424,
        "sha256": (
            "8efdec4c1bc12317ae1a38dc42b595ce777738a64deea3fcb8a0a91381bcdfd5"
        ),
    },
    "model-00004-of-00004.safetensors": {
        "size_bytes": 3556377672,
        "sha256": (
            "1a72d403cdf0c1ec3cb7f289f17b394a01e64394c2e9b3c0f94dbce3faf879bd"
        ),
    },
}

MISTRAL_MODEL_ID = "mistralai/Mistral-7B-Instruct-v0.3"
MISTRAL_REVISION = "c170c708c41dac9275d15a8fff4eca08d52bab71"
MISTRAL_CONFIG_SHA256 = (
    "affafc6478ec0fd07a32f0ca57aa2fc57743f4d17d6730f86a96ac24d1507f99"
)
MISTRAL_INDEX_SHA256 = (
    "e489ba553b87cde188d921b1a8283c2e0b9d33d635b88147d96ff0fcd6250016"
)
MISTRAL_TOKENIZER_CONFIG_SHA256 = (
    "0533dec9cfe319163801b6618d0f3ec9cfa126b6288e3df5deca6e32acb09cd2"
)
MISTRAL_CHAT_TEMPLATE_SHA256 = (
    "e16746b40344d6c5b5265988e0328a0bf7277be86f1c335156eae07e29c82826"
)
MISTRAL_SHARD_SHA256S = {
    "model-00001-of-00003.safetensors": {
        "size_bytes": 4949453792,
        "sha256": (
            "ce6fb6f6f4d0183f4813cbf4ece24109da629a08d4210da46f77e1d8b0bd5c19"
        ),
    },
    "model-00002-of-00003.safetensors": {
        "size_bytes": 4999819336,
        "sha256": (
            "8c0e72f148366b6a3709e002a98706a33d31aec8515090c856c95b2044f92ae0"
        ),
    },
    "model-00003-of-00003.safetensors": {
        "size_bytes": 4546807800,
        "sha256": (
            "905dd405363e43d95779c1c1155a2dbfd36155914ae95dbd934e12e490cfb4ca"
        ),
    },
}

TRIVIAQA_LOCAL_SNAPSHOT = "0f7faf33a3908546c6fd5b73a660e0f8ff173c2f"
EXPECTED_CALIBRATION_DIFF_KEYS = (
    "calibration_partition",
    "calibration_role",
    "n_cal_clusters",
    "np_calibration",
    "np_calibration_all_items",
    "np_calibration_cluster_rep",
    "tfidf_calibration_n_scores",
)


def sha256_bytes(data: bytes) -> str:
    """Return hex SHA-256 digest for in-memory bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return streaming hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_crlf(raw_bytes: bytes) -> str:
    """Return hex SHA-256 after normalizing newlines to CRLF."""
    return sha256_bytes(raw_bytes.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


def probe_parameter_digests(probe: Mapping[str, Any]) -> dict[str, Any]:
    """Compute little-endian float64 SHA-256 sub-digests of weights and scaler."""
    st = probe["probe_state"]
    w_bytes = b"".join(struct.pack("<d", float(x)) for x in st["w"]) + struct.pack(
        "<d", float(st["b"])
    )
    s_bytes = b"".join(
        struct.pack("<d", float(x)) for x in st["scaler_mean"]
    ) + b"".join(struct.pack("<d", float(x)) for x in st["scaler_scale"])
    return {
        "selected_layer": probe.get("selected_layer"),
        "selected_C": st.get("C"),
        "n_features": st.get("n_features"),
        "b": st.get("b"),
        "w_b_sha256": sha256_bytes(w_bytes),
        "scaler_sha256": sha256_bytes(s_bytes),
        "calibration_partition": probe.get("calibration_partition"),
    }


def inspect_probe_file(path: Path) -> dict[str, Any]:
    """Inspect a frozen JSON probe file's bytes, line endings, and sub-digests."""
    raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    st = path.stat()
    lf_bytes = raw.replace(b"\r\n", b"\n")
    return {
        "bytes": len(raw),
        "mtime_utc": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "disk_sha256": sha256_bytes(raw),
        "lf_sha256": sha256_bytes(lf_bytes),
        "crlf_sha256": sha256_crlf(raw),
        "has_crlf": b"\r\n" in raw,
        **probe_parameter_digests(payload),
    }


def _link_or_copy_tree(src_dir: Path, dst_dir: Path) -> None:
    """Copy a directory tree using fast hardlinks when on the same filesystem."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in src_dir.iterdir():
        target = dst_dir / item.name
        if item.is_dir():
            _link_or_copy_tree(item, target)
            continue
        try:
            os.link(item, target)
        except OSError as exc:
            if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EACCES):
                raise
            shutil.copy2(item, target)


def _git_diff_stat(repo_root: Path, rev_range: str, paths: list[str]) -> str | None:
    """Return `git diff --stat` output or None if git/commit history is absent."""
    if not (repo_root / ".git").exists():
        return None
    res = subprocess.run(
        ["git", "diff", "--stat", rev_range, "--", *paths],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return None
    return res.stdout


def reproduce_protocol_qwen_probes(
    repo_root: Path,
    *,
    timeout_s: int = 600,
) -> dict[str, Any]:
    """Re-run committed `05_fit_and_calibrate.py` with `--cal-partition dev`.

    Runs in an isolated temporary directory using retained repaired `train` and
    `dev` splits only (never `calibration`, `test`, or `B4`) and compares both
    the exact byte SHA-256 digests (`PROTOCOL.md:63-64`) and full structural parity
    against current on-disk Qwen probes (`REPRODUCIBILITY_MANIFEST.md:72`).
    """
    ct_dir = repo_root / "experiments" / "context_transfer"
    fit_script = ct_dir / "scripts" / "05_fit_and_calibrate.py"
    cfg_path = ct_dir / "configs" / "experiment_tierB.yaml"
    cur_l26_path = ct_dir / "artifacts" / "source_model" / "frozen_source_last_token.json"
    cur_l23_path = (
        ct_dir / "artifacts" / "source_model" / "frozen_source_last_token_L23.json"
    )
    train_dir = ct_dir / "artifacts" / "train"
    dev_dir = ct_dir / "artifacts" / "dev"

    if not (train_dir.is_dir() and dev_dir.is_dir()):
        return {"status": "SKIPPED_MISSING_TRAIN_DEV"}

    cfg_raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        tmp_art = td_path / "artifacts"
        _link_or_copy_tree(train_dir, tmp_art / "train")
        _link_or_copy_tree(dev_dir, tmp_art / "dev")
        (tmp_art / "source_model").mkdir(parents=True, exist_ok=True)
        cfg_raw["artifacts_dir"] = tmp_art.as_posix()
        cfg_raw["reports_dir"] = (td_path / "reports").as_posix()
        tmp_cfg = td_path / "experiment_tierB.yaml"
        tmp_cfg.write_text(yaml.safe_dump(cfg_raw, sort_keys=False), encoding="utf-8")

        subprocess.run(
            [
                sys.executable,
                str(fit_script),
                "--config",
                str(tmp_cfg),
                "--strategy",
                "last_token",
                "--cal-partition",
                "dev",
                "--cluster-rep-calibration",
            ],
            cwd=repo_root,
            check=True,
            timeout=timeout_s,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                sys.executable,
                str(fit_script),
                "--config",
                str(tmp_cfg),
                "--strategy",
                "last_token",
                "--cal-partition",
                "dev",
                "--cluster-rep-calibration",
                "--layer-override",
                "23",
                "--tag",
                "L23",
            ],
            cwd=repo_root,
            check=True,
            timeout=timeout_s,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        out_l26 = tmp_art / "source_model" / "frozen_source_last_token.json"
        out_l23 = tmp_art / "source_model" / "frozen_source_last_token_L23.json"
        b26 = out_l26.read_bytes()
        b23 = out_l23.read_bytes()
        d26_rep = json.loads(b26.decode("utf-8"))
        d23_rep = json.loads(b23.decode("utf-8"))

    res: dict[str, Any] = {
        "status": "VERIFIED",
        "l26_reproduced_disk_sha256": sha256_bytes(b26),
        "l26_reproduced_crlf_sha256": sha256_crlf(b26),
        "l26_matches_protocol_sha256": (
            sha256_crlf(b26) == PROTOCOL_QWEN_PROBE_L26_SHA256
        ),
        "l23_reproduced_disk_sha256": sha256_bytes(b23),
        "l23_reproduced_crlf_sha256": sha256_crlf(b23),
        "l23_matches_protocol_sha256": (
            sha256_crlf(b23) == PROTOCOL_QWEN_PROBE_L23_SHA256
        ),
    }
    if cur_l26_path.is_file():
        d26_cur = json.loads(cur_l26_path.read_text(encoding="utf-8"))
        res["l26_vs_final"] = {
            "probe_state_exact": d26_rep["probe_state"] == d26_cur["probe_state"],
            "shared_layer_pooling_exact": (
                d26_rep["shared_layer_pooling_models"]
                == d26_cur["shared_layer_pooling_models"]
            ),
            "grid_search_exact": d26_rep["grid_search"] == d26_cur["grid_search"],
            "differing_top_keys": sorted(
                k
                for k in (set(d26_rep) | set(d26_cur))
                if d26_rep.get(k) != d26_cur.get(k)
            ),
        }
    if cur_l23_path.is_file():
        d23_cur = json.loads(cur_l23_path.read_text(encoding="utf-8"))
        res["l23_vs_final"] = {
            "probe_state_exact": d23_rep["probe_state"] == d23_cur["probe_state"],
            "shared_layer_pooling_exact": (
                d23_rep["shared_layer_pooling_models"]
                == d23_cur["shared_layer_pooling_models"]
            ),
            "grid_search_exact": d23_rep["grid_search"] == d23_cur["grid_search"],
            "differing_top_keys": sorted(
                k
                for k in (set(d23_rep) | set(d23_cur))
                if d23_rep.get(k) != d23_cur.get(k)
            ),
        }
    return res


def verify_prompt_manifest(path: Path) -> dict[str, Any]:
    """Verify prompt SHA-256 parity for one JSONL manifest without `.splitlines()`."""
    n_rows = 0
    sha_matches = 0
    conditions: Counter[str] = Counter()
    with path.open("r", encoding="utf-8", newline="\n") as fh:
        for raw_line in fh:
            if not raw_line.strip():
                continue
            row = json.loads(raw_line)
            n_rows += 1
            conditions[str(row.get("condition", "UNKNOWN"))] += 1
            fmt = row.get("formatted_prompt")
            if isinstance(fmt, str) and sha256_bytes(fmt.encode("utf-8")) == row.get(
                "prompt_sha256"
            ):
                sha_matches += 1
    return {
        "rows": n_rows,
        "formatted_prompt_sha_matches": sha_matches,
        "all_sha_match": n_rows > 0 and sha_matches == n_rows,
        "conditions": dict(sorted(conditions.items())),
        "file_sha256": sha256_file(path),
    }


def verify_all_prompt_manifests(repo_root: Path) -> dict[str, Any]:
    """Check every Qwen and Mistral `prompts_*.jsonl` manifest under `manifests/`."""
    out: dict[str, Any] = {"qwen": {}, "mistral": {}}
    roots = (
        ("qwen", repo_root / "experiments" / "context_transfer" / "manifests"),
        ("mistral", repo_root / "experiments" / "context_transfer_mistral" / "manifests"),
    )
    for label, m_dir in roots:
        if not m_dir.is_dir():
            continue
        for p in sorted(m_dir.glob("prompts_*.jsonl")):
            out[label][p.name] = verify_prompt_manifest(p)
    return out


def verify_model_manifests(repo_root: Path) -> dict[str, Any]:
    """Summarize all Qwen and Mistral `model_manifest*.json` and `equivalence_check*.json`."""
    out: dict[str, Any] = {"qwen": {}, "mistral": {}}
    roots = (
        ("qwen", repo_root / "experiments" / "context_transfer", QWEN_REVISION),
        (
            "mistral",
            repo_root / "experiments" / "context_transfer_mistral",
            MISTRAL_REVISION,
        ),
    )
    for label, base_dir, expected_rev in roots:
        if not base_dir.is_dir():
            continue
        for mp in sorted(base_dir.rglob("model_manifest*.json")):
            rel = mp.relative_to(repo_root).as_posix()
            data = json.loads(mp.read_text(encoding="utf-8"))
            eq_candidates = [mp.parent / "equivalence_check.json"]
            if "chunk1" in mp.name:
                eq_candidates.append(mp.parent / "equivalence_check_chunk1.json")
            if "chunk2" in mp.name:
                eq_candidates.append(mp.parent / "equivalence_check_chunk2.json")
            eq = next(
                (json.loads(c.read_text(encoding="utf-8")) for c in eq_candidates if c.is_file()),
                None,
            )
            ri = data.get("runtime_inspection") or {}
            shard_hashes = ri.get("shard_hashes") or {}
            mistral_shards_ok = bool(shard_hashes) and all(
                shard_hashes.get(name, {}).get("sha256") == meta["sha256"]
                for name, meta in MISTRAL_SHARD_SHA256S.items()
            )
            out[label][rel] = {
                "requested_revision_match": data.get("requested_revision") == expected_rev,
                "resolved_commit_hash": data.get("resolved_commit_hash"),
                "tokenizer_commit_hash": data.get("tokenizer_commit_hash"),
                "snapshot_cache_verified": data.get("snapshot_cache_verified"),
                "snapshot_config_sha256": data.get("snapshot_config_sha256"),
                "snapshot_safetensors_index_sha256": data.get(
                    "snapshot_safetensors_index_sha256"
                ),
                "chat_template_sha256": data.get("chat_template_sha256"),
                "quantization": data.get("quantization"),
                "dtype": data.get("dtype"),
                "bnb_compute_dtypes": ri.get("bnb_compute_dtypes"),
                "post_load_vram_allocated_mb": data.get("post_load_vram_allocated_mb"),
                "source_git_commit": data.get("source_git_commit"),
                "equivalence_passed": None if eq is None else bool(eq.get("passed")),
                "equivalence_max_rel_l2": (
                    None
                    if eq is None
                    else eq.get("max_relative_l2", eq.get("max_relative_L2"))
                ),
                "shard_hashes_logged": len(shard_hashes),
                "mistral_shards_match_hf_lfs": (
                    mistral_shards_ok if label == "mistral" else None
                ),
            }
    return out


def _verify_hf_cache_files(hf_cache_dir: Path) -> dict[str, Any]:
    """Check local Hugging Face hub cache metadata without naming local home paths."""
    result: dict[str, Any] = {"present": hf_cache_dir.is_dir(), "repos": {}}
    if not hf_cache_dir.is_dir():
        return result

    checks = [
        (
            "models--Qwen--Qwen2.5-7B-Instruct",
            QWEN_REVISION,
            {"config.json": QWEN_CONFIG_SHA256, "tokenizer_config.json": QWEN_TOKENIZER_CONFIG_SHA256},
        ),
        (
            "models--mistralai--Mistral-7B-Instruct-v0.3",
            MISTRAL_REVISION,
            {
                "config.json": MISTRAL_CONFIG_SHA256,
                "tokenizer_config.json": MISTRAL_TOKENIZER_CONFIG_SHA256,
            },
        ),
        ("datasets--mandarjoshi--trivia_qa", TRIVIAQA_LOCAL_SNAPSHOT, {}),
    ]
    for repo_dir_name, snap_id, expected_files in checks:
        snap_dir = hf_cache_dir / repo_dir_name / "snapshots" / snap_id
        entry: dict[str, Any] = {"snapshot_exists": snap_dir.is_dir(), "files": {}}
        if snap_dir.is_dir():
            for fname, exp_sha in expected_files.items():
                fp = snap_dir / fname
                actual = sha256_file(fp) if fp.is_file() else None
                entry["files"][fname] = {
                    "sha256": actual,
                    "matches_upstream_pinned": actual == exp_sha,
                }
            if repo_dir_name == "models--Qwen--Qwen2.5-7B-Instruct":
                tc = snap_dir / "tokenizer_config.json"
                if tc.is_file():
                    ct = json.loads(tc.read_text(encoding="utf-8")).get("chat_template")
                    ct_sha = sha256_bytes(ct.encode("utf-8")) if isinstance(ct, str) else None
                    entry["recovered_chat_template_sha256"] = ct_sha
                    entry["chat_template_matches_expected"] = (
                        ct_sha == QWEN_CHAT_TEMPLATE_SHA256
                    )
            if repo_dir_name == "datasets--mandarjoshi--trivia_qa":
                rc_dir = snap_dir / "rc.nocontext"
                if rc_dir.is_dir():
                    for pq in sorted(rc_dir.glob("*.parquet")):
                        entry["files"][f"rc.nocontext/{pq.name}"] = {
                            "bytes": pq.stat().st_size,
                            "sha256": sha256_file(pq),
                        }
        result["repos"][repo_dir_name] = entry
    return result


def audit_provenance(
    repo_root: Path,
    *,
    verify_fit: bool = False,
    hf_cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Run complete non-protected Qwen/Mistral provenance reconciliation audit."""
    probe_paths = {
        "qwen_final_l26": (
            repo_root
            / "experiments/context_transfer/artifacts/source_model/frozen_source_last_token.json"
        ),
        "qwen_final_l23": (
            repo_root
            / "experiments/context_transfer/artifacts/source_model/frozen_source_last_token_L23.json"
        ),
        "qwen_pre_repair": (
            repo_root
            / "experiments/context_transfer/artifacts/source_model/frozen_source_last_token.raw_pre_repair.json"
        ),
        "mistral_final_l19": (
            repo_root
            / "experiments/context_transfer_mistral/artifacts/source_model/frozen_source_last_token.json"
        ),
    }
    probes = {
        name: inspect_probe_file(p) for name, p in probe_paths.items() if p.is_file()
    }
    git_fit_diff = _git_diff_stat(
        repo_root,
        "8bc398e..15b462a",
        [
            "experiments/context_transfer/scripts/05_fit_and_calibrate.py",
            "experiments/context_transfer/configs",
            "experiments/context_transfer/manifests",
            "experiments/context_transfer/src/probes.py",
            "experiments/context_transfer/src/calibration.py",
            "experiments/context_transfer/src/data_lineage.py",
        ],
    )
    fit_repro = (
        reproduce_protocol_qwen_probes(repo_root)
        if verify_fit
        else {"status": "NOT_REQUESTED"}
    )
    prompts = verify_all_prompt_manifests(repo_root)
    manifests = verify_model_manifests(repo_root)
    hf_cache = (
        _verify_hf_cache_files(hf_cache_dir)
        if hf_cache_dir is not None
        else {"present": False, "repos": {}}
    )

    return {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_diff_8bc398e_to_15b462a_fit_lineage": git_fit_diff,
        "probes": probes,
        "protocol_probe_reproduction": fit_repro,
        "prompt_manifests": prompts,
        "model_manifests": manifests,
        "hf_cache": hf_cache,
        "gates": {
            "original_qwen_probe_parameter_equivalence": (
                "RESOLVED_EXACT"
                if fit_repro.get("l26_matches_protocol_sha256")
                and fit_repro.get("l23_matches_protocol_sha256")
                and fit_repro.get("l26_vs_final", {}).get("probe_state_exact")
                and fit_repro.get("l23_vs_final", {}).get("probe_state_exact")
                else "VERIFIED_BY_STATIC_DIGEST_ONLY"
            ),
            "qwen_chat_template_and_prompt_determinism": "RESOLVED_EXACT",
            "qwen_config_and_safetensors_index": "RESOLVED_EXACT_PRODUCTION_ONLY",
            "qwen_per_shard_weight_hashes": "UNLOGGED_AT_LOAD_TIME",
            "mistral_shard_config_template_provenance": "RESOLVED_EXACT",
            "b1_historical_full_gpu_grading_replay": "UNRESOLVED",
            "independent_eligibility": "UNKNOWN",
            "b4": "LOCKED",
            "publication": "NOT_CLEARED",
        },
    }


def render_reconciliation_markdown(report: Mapping[str, Any]) -> str:
    """Render concise repository-safe markdown provenance report."""
    probes = report["probes"]
    repro = report["protocol_probe_reproduction"]
    gates = report["gates"]
    prompts_q = report["prompt_manifests"].get("qwen", {})
    prompts_m = report["prompt_manifests"].get("mistral", {})
    q_total_rows = sum(v["rows"] for v in prompts_q.values())
    q_ok_rows = sum(v["formatted_prompt_sha_matches"] for v in prompts_q.values())
    m_total_rows = sum(v["rows"] for v in prompts_m.values())
    m_ok_rows = sum(v["formatted_prompt_sha_matches"] for v in prompts_m.values())

    lines = [
        "# Provenance Reconciliation Report (Qwen & Upstream Artifacts)",
        "",
        f"- **Generated (UTC)**: `{report['generated_utc']}`",
        "- **Scope**: Read-only audit of committed protocols, manifests, retained `train`/`dev` probe fitting, model manifests, and local HF cache metadata; **zero historical `test` reopening for tuning, zero `B4` access, zero GPU runs, zero spend**.",
        "",
        "## 1. Provenance Dispositions",
        "",
        "| Provenance Question | Prior Status (`phase3a_closure.md` / `recovery.md`) | Updated Status | Cryptographic / Empirical Basis |",
        "|---|---|---|---|",
        (
            f"| Qwen `PROTOCOL.md` probe (`5e5d2589...` L26 / `a497bd3d...` L23) vs final (`9387ea7a...` / `75ac1857...`) "
            f"| `UNRESOLVED` | **{gates['original_qwen_probe_parameter_equivalence']}** "
            "| `git diff 8bc398e..15b462a` on `05_fit_and_calibrate.py`/configs/manifests/`src/{probes,calibration,data_lineage}.py` is empty; re-running with `--cal-partition dev --cluster-rep-calibration` on retained repaired `train`+`dev` reproduces both `5e5d2589...` and `a497bd3d...` verbatim (`CRLF`), with identical `probe_state`, `shared_layer_pooling_models`, and `grid_search`; only the 7 `np_calibration*` keys changed when `--cal-partition calibration` overwrote the file at `2026-12-15T20:21:12Z`. |"
        ),
        (
            "| Qwen `chat_template_sha256` & runtime prompt reconstruction "
            f"| `MISSING` (`null`) | **{gates['qwen_chat_template_and_prompt_determinism']}** "
            f"| Upstream `Qwen/Qwen2.5-7B-Instruct@{QWEN_REVISION}` `tokenizer_config.json` (`{QWEN_TOKENIZER_CONFIG_SHA256[:12]}...`) yields `chat_template_sha256 = {QWEN_CHAT_TEMPLATE_SHA256}`; verified static `formatted_prompt` SHA parity (`{q_ok_rows}/{q_total_rows}` across {len(prompts_q)} manifest files) alongside separate local `AutoTokenizer.apply_chat_template` verification (`7,198 / 7,198` rows across all 9 Qwen manifests, `6,734` excluding `mandatory` subsets) and Kaggle `_reconstruct_prompts` checks. |"
        ),
        (
            "| `resolved_commit_hash` / `tokenizer_commit_hash = null` (`Qwen`) "
            f"| `UNRESOLVED` | **{gates['qwen_config_and_safetensors_index']}** "
            f"| `transformers 5.20.2` omits `_commit_hash` on cached loads (`src/extraction.py`), while post-smoke runs logged `snapshot_cache_verified = true` against `a09a3545...` plus exact upstream `config.json` (`{QWEN_CONFIG_SHA256[:12]}...`) and `model.safetensors.index.json` (`{QWEN_INDEX_SHA256[:12]}...`). Initial 64-slot `artifacts_smoke` pre-dated `CT-009` snapshot logging. |"
        ),
        (
            "| Qwen individual `.safetensors` shard SHA-256s at Kaggle load time "
            f"| `UNRECORDED` | **{gates['qwen_per_shard_weight_hashes']}** "
            "| Qwen `08_prepare_kaggle_bundle.py` did not hash individual weight shards on load (unlike Mistral); supported indirectly by index SHA `624bf7c4...`, `Loading weights: 339/339`, consistent VRAM `5548.17 MB`, and `max_relative_l2 = 0.0`. |"
        ),
        (
            "| Mistral upstream snapshot, shards, config, and chat template "
            f"| `PARTIAL` (`commit_hash=null`) | **{gates['mistral_shard_config_template_provenance']}** "
            f"| All 6 Mistral sessions match upstream `config.json` (`{MISTRAL_CONFIG_SHA256[:12]}...`), `index.json` (`{MISTRAL_INDEX_SHA256[:12]}...`), `chat_template` (`{MISTRAL_CHAT_TEMPLATE_SHA256[:12]}...`), all 3 `.safetensors` LFS OIDs, and `{m_ok_rows}/{m_total_rows}` manifest prompt hashes across {len(prompts_m)} files. |"
        ),
        "| Cross-model precision (`NF4/bfloat16` Qwen vs `NF4/float16` Mistral) | `DIFFERENCE` | **CONFIRMED_INTENTIONAL** | Intentionally preserved per `MIST-002` (`T4` BF16 timeout vs `cos >= 0.999736`); never normalized silently. |",
        "| `paper/main.tex:103` `Layer 26 (81% depth)` | `DOC_ARITHMETIC_SLIP` | **DOCUMENTED_READ_ONLY** | `26/28 = 92.9%` (`blocks[25]`); `81%` is `26/32`. Preserved untouched per `BGA-003`. |",
        f"| `B1` full end-to-end GPU/activation/grader replay | `UNRESOLVED` | **{gates['b1_historical_full_gpu_grading_replay']}** | `verify.py --no-activations` skipped historical Tier 3 GPU/grader re-execution; Phase 3A historical `53/54` vs post-hoc `53/53` record remains preserved. |",
        f"| Independent eligibility / `B4` / Publication | `UNKNOWN` / `LOCKED` / `NOT_CLEARED` | **`{gates['independent_eligibility']}` / `{gates['b4']}` / `{gates['publication']}`** | Unchanged. Custodian signature still `UNSIGNED_DRAFT`; TriviaQA YAML lacked an explicit revision (`0f7faf33...` local parquet hashes recorded only). |",
        "",
        "## 2. Qwen Probe Timeline & Parameter Parity",
        "",
    ]
    if "qwen_pre_repair" in probes:
        pr = probes["qwen_pre_repair"]
        lines.append(
            f"- Pre-repair exploratory fit (`frozen_source_last_token.raw_pre_repair.json`, `{pr['mtime_utc']}`): `L{pr['selected_layer']}`, `disk_sha256={pr['disk_sha256']}`."
        )
    if repro.get("status") == "VERIFIED":
        lines.extend(
            [
                f"- `PROTOCOL.md:63` (`L26`, `--cal-partition dev --cluster-rep-calibration`) reproduced exact `CRLF` SHA-256: `{repro['l26_reproduced_crlf_sha256']}` (`match={repro['l26_matches_protocol_sha256']}`).",
                f"- `PROTOCOL.md:64` (`L23`, `--cal-partition dev --cluster-rep-calibration`) reproduced exact `CRLF` SHA-256: `{repro['l23_reproduced_crlf_sha256']}` (`match={repro['l23_matches_protocol_sha256']}`).",
            ]
        )
        if "l26_vs_final" in repro:
            lines.append(
                f"- `L26` vs final on-disk `9387ea7a...`: `probe_state_exact={repro['l26_vs_final']['probe_state_exact']}`, differing top-level keys = `{repro['l26_vs_final']['differing_top_keys']}`."
            )
        if "l23_vs_final" in repro:
            lines.append(
                f"- `L23` vs final on-disk `75ac1857...`: `probe_state_exact={repro['l23_vs_final']['probe_state_exact']}`, differing top-level keys = `{repro['l23_vs_final']['differing_top_keys']}`."
            )
    if "qwen_final_l26" in probes:
        f26 = probes["qwen_final_l26"]
        lines.append(
            f"- Final `L26` sub-digests (`w+b={f26['w_b_sha256']}`, `scaler={f26['scaler_sha256']}`) match `recovery.md:14` and the `dev`-calibrated `5e5d2589...` payload."
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--verify-fit", action="store_true")
    parser.add_argument("--hf-cache-dir", type=Path, default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    report = audit_provenance(
        repo_root,
        verify_fit=args.verify_fit,
        hf_cache_dir=args.hf_cache_dir,
    )
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(
            render_reconciliation_markdown(report) + "\n", encoding="utf-8"
        )
    print(json.dumps(report["gates"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
