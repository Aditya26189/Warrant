from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[6]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.beyond_global_auroc.e4r_dev.audits.provenance_reconciliation_20261220 import (
    FINAL_MISTRAL_PROBE_L19_SHA256,
    FINAL_QWEN_PROBE_L23_SHA256,
    FINAL_QWEN_PROBE_L26_SHA256,
    MISTRAL_CHAT_TEMPLATE_SHA256,
    MISTRAL_CONFIG_SHA256,
    MISTRAL_INDEX_SHA256,
    MISTRAL_SCALER_SHA256,
    MISTRAL_SHARD_SHA256S,
    MISTRAL_WEIGHT_WB_SHA256,
    PRE_REPAIR_QWEN_PROBE_SHA256,
    QWEN_CONFIG_SHA256,
    QWEN_INDEX_SHA256,
    QWEN_L23_SCALER_SHA256,
    QWEN_L23_WEIGHT_WB_SHA256,
    QWEN_SCALER_SHA256,
    QWEN_WEIGHT_WB_SHA256,
    audit_provenance,
    inspect_probe_file,
    probe_parameter_digests,
    render_reconciliation_markdown,
    sha256_crlf,
    verify_all_prompt_manifests,
    verify_model_manifests,
    verify_prompt_manifest,
)


def test_probe_parameter_digests_and_crlf_parity(tmp_path: Path) -> None:
    payload = {
        "selected_layer": 26,
        "calibration_partition": "dev",
        "probe_state": {
            "C": 0.0001,
            "n_features": 2,
            "w": [0.25, -0.5],
            "b": 0.125,
            "scaler_mean": [1.0, 2.0],
            "scaler_scale": [0.5, 4.0],
        },
    }
    text = json.dumps(payload, indent=2) + "\n"
    p_lf = tmp_path / "probe_lf.json"
    p_crlf = tmp_path / "probe_crlf.json"
    p_lf.write_bytes(text.encode("utf-8"))
    p_crlf.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))

    info_lf = inspect_probe_file(p_lf)
    info_crlf = inspect_probe_file(p_crlf)
    assert info_lf["crlf_sha256"] == info_crlf["disk_sha256"]
    assert sha256_crlf(p_lf.read_bytes()) == info_crlf["disk_sha256"]
    assert info_lf["lf_sha256"] != info_crlf["disk_sha256"]
    assert info_lf["w_b_sha256"] == probe_parameter_digests(payload)["w_b_sha256"]
    assert info_lf["scaler_sha256"] == probe_parameter_digests(payload)["scaler_sha256"]


def test_prompt_manifest_handles_u2028_and_x85_without_splitlines_bug(
    tmp_path: Path,
) -> None:
    fmt1 = "Hello\u2028world\u0085line"
    fmt2 = "Second prompt"
    rows = [
        {
            "question_id": "q1",
            "condition": "C2",
            "formatted_prompt": fmt1,
            "prompt_sha256": hashlib.sha256(fmt1.encode("utf-8")).hexdigest(),
        },
        {
            "question_id": "q2",
            "condition": "C0",
            "formatted_prompt": fmt2,
            "prompt_sha256": hashlib.sha256(fmt2.encode("utf-8")).hexdigest(),
        },
    ]
    jsonl = tmp_path / "prompts_test.jsonl"
    jsonl.write_bytes(
        ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n").encode(
            "utf-8"
        )
    )
    res = verify_prompt_manifest(jsonl)
    assert res["rows"] == 2
    assert res["formatted_prompt_sha_matches"] == 2
    assert res["all_sha_match"] is True

    # Tampered hash must be detected.
    rows[1]["prompt_sha256"] = "0" * 64
    tampered = tmp_path / "prompts_tampered.jsonl"
    tampered.write_bytes(
        ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n").encode(
            "utf-8"
        )
    )
    bad = verify_prompt_manifest(tampered)
    assert bad["formatted_prompt_sha_matches"] == 1
    assert bad["all_sha_match"] is False


def test_synthetic_model_manifests_and_honesty_report_boundaries(
    tmp_path: Path,
) -> None:
    qwen_dir = (
        tmp_path
        / "experiments"
        / "context_transfer"
        / "artifacts"
        / "calibration"
    )
    mistral_dir = (
        tmp_path
        / "experiments"
        / "context_transfer_mistral"
        / "artifacts"
        / "calibration"
    )
    qwen_dir.mkdir(parents=True)
    mistral_dir.mkdir(parents=True)

    (qwen_dir / "model_manifest.json").write_text(
        json.dumps(
            {
                "model_id": "Qwen/Qwen2.5-7B-Instruct",
                "requested_revision": "a09a35458c702b33eeacc393d103063234e8bc28",
                "resolved_commit_hash": None,
                "tokenizer_commit_hash": None,
                "snapshot_cache_verified": True,
                "snapshot_config_sha256": QWEN_CONFIG_SHA256,
                "snapshot_safetensors_index_sha256": QWEN_INDEX_SHA256,
                "quantization": "nf4",
                "dtype": "bfloat16",
            }
        ),
        encoding="utf-8",
    )
    (qwen_dir / "equivalence_check.json").write_text(
        json.dumps({"passed": True, "max_relative_l2": 0.0}),
        encoding="utf-8",
    )
    (mistral_dir / "model_manifest.json").write_text(
        json.dumps(
            {
                "model_id": "mistralai/Mistral-7B-Instruct-v0.3",
                "requested_revision": "c170c708c41dac9275d15a8fff4eca08d52bab71",
                "resolved_commit_hash": None,
                "tokenizer_commit_hash": None,
                "snapshot_cache_verified": True,
                "snapshot_config_sha256": MISTRAL_CONFIG_SHA256,
                "snapshot_safetensors_index_sha256": MISTRAL_INDEX_SHA256,
                "chat_template_sha256": MISTRAL_CHAT_TEMPLATE_SHA256,
                "quantization": "nf4",
                "dtype": "float16",
                "runtime_inspection": {
                    "bnb_compute_dtypes": ["torch.float16"],
                    "shard_hashes": MISTRAL_SHARD_SHA256S,
                },
            }
        ),
        encoding="utf-8",
    )
    (mistral_dir / "equivalence_check.json").write_text(
        json.dumps({"passed": True, "max_relative_l2": 0.0}),
        encoding="utf-8",
    )

    manifests = verify_model_manifests(tmp_path)
    q_entry = next(iter(manifests["qwen"].values()))
    m_entry = next(iter(manifests["mistral"].values()))
    assert q_entry["requested_revision_match"] is True
    assert q_entry["shard_hashes_logged"] == 0
    assert q_entry["equivalence_passed"] is True
    assert m_entry["mistral_shards_match_hf_lfs"] is True
    assert m_entry["equivalence_max_rel_l2"] == 0.0

    report = audit_provenance(tmp_path, verify_fit=False)
    assert report["gates"]["b1_historical_full_gpu_grading_replay"] == "UNRESOLVED"
    assert report["gates"]["independent_eligibility"] == "UNKNOWN"
    assert report["gates"]["b4"] == "LOCKED"
    assert report["gates"]["publication"] == "NOT_CLEARED"
    md = render_reconciliation_markdown(report)
    assert Path.home().name not in md
    assert str(Path.home()) not in md
    assert "C:\\Users\\" not in md
    assert "53/54" in md
    assert "NOT_CLEARED" in md


def test_repo_frozen_probes_manifests_and_prompts_if_present() -> None:
    ct_src = REPO_ROOT / "experiments/context_transfer/artifacts/source_model"
    cm_src = REPO_ROOT / "experiments/context_transfer_mistral/artifacts/source_model"
    if not (ct_src / "frozen_source_last_token.json").is_file():
        pytest.skip("Gitignored source_model artifacts absent in clean clone")

    p26 = inspect_probe_file(ct_src / "frozen_source_last_token.json")
    assert p26["disk_sha256"] == FINAL_QWEN_PROBE_L26_SHA256
    assert p26["w_b_sha256"] == QWEN_WEIGHT_WB_SHA256
    assert p26["scaler_sha256"] == QWEN_SCALER_SHA256

    p23 = inspect_probe_file(ct_src / "frozen_source_last_token_L23.json")
    assert p23["disk_sha256"] == FINAL_QWEN_PROBE_L23_SHA256
    assert p23["w_b_sha256"] == QWEN_L23_WEIGHT_WB_SHA256
    assert p23["scaler_sha256"] == QWEN_L23_SCALER_SHA256

    pre = inspect_probe_file(ct_src / "frozen_source_last_token.raw_pre_repair.json")
    assert pre["disk_sha256"] == PRE_REPAIR_QWEN_PROBE_SHA256

    pm = inspect_probe_file(cm_src / "frozen_source_last_token.json")
    assert pm["disk_sha256"] == FINAL_MISTRAL_PROBE_L19_SHA256
    assert pm["w_b_sha256"] == MISTRAL_WEIGHT_WB_SHA256
    assert pm["scaler_sha256"] == MISTRAL_SCALER_SHA256

    prompts = verify_all_prompt_manifests(REPO_ROOT)
    if prompts["qwen"] or prompts["mistral"]:
        assert len(prompts["qwen"]) >= 7
        assert len(prompts["mistral"]) == 5
        for grp in ("qwen", "mistral"):
            for info in prompts[grp].values():
                assert info["all_sha_match"] is True

    manifests = verify_model_manifests(REPO_ROOT)
    for rel, info in manifests["qwen"].items():
        assert info["requested_revision_match"] is True
        if "artifacts_smoke" not in rel:
            assert info["snapshot_cache_verified"] is True
            assert info["snapshot_config_sha256"] == QWEN_CONFIG_SHA256
            assert info["snapshot_safetensors_index_sha256"] == QWEN_INDEX_SHA256
            assert info["equivalence_passed"] is True
            assert info["equivalence_max_rel_l2"] == 0.0
    for info in manifests["mistral"].values():
        assert info["requested_revision_match"] is True
        assert info["snapshot_cache_verified"] is True
        assert info["snapshot_config_sha256"] == MISTRAL_CONFIG_SHA256
        assert info["snapshot_safetensors_index_sha256"] == MISTRAL_INDEX_SHA256
        assert info["chat_template_sha256"] == MISTRAL_CHAT_TEMPLATE_SHA256
        assert info["mistral_shards_match_hf_lfs"] is True
        assert info["equivalence_passed"] is True
        assert info["equivalence_max_rel_l2"] == 0.0
