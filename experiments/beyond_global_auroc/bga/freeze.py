"""Fixture manifest checks. A local file is not an isolation boundary."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def canonical_bytes(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(payload: dict) -> str:
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def verify_prediction_manifest(manifest: dict, predictions: dict[str, float]) -> dict[str, object]:
    ids = [str(item) for item in manifest.get("ids", [])]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate manifest ids")
    pred_ids = [str(key) for key in predictions]
    if len(pred_ids) != len(set(pred_ids)):
        raise ValueError("duplicate prediction ids")
    missing = sorted(set(ids) - set(pred_ids))
    extra = sorted(set(pred_ids) - set(ids))
    if missing or extra:
        raise ValueError(f"id mismatch missing={missing} extra={extra}")
    if manifest.get("prediction_digest") != digest({"predictions": {i: predictions[i] for i in ids}}):
        raise ValueError("prediction digest mismatch")
    return {"status": "FIXTURE_CHECKED", "n": len(ids), "isolation": "NOT_A_CUSTODIAN_BOUNDARY"}


def write_fixture(directory: Path) -> dict[str, object]:
    directory.mkdir(parents=True, exist_ok=True)
    predictions = {"e1": 0.2, "e2": -0.4, "e3": 1.1}
    manifest = {
        "ids": ["e1", "e2", "e3"],
        "prediction_digest": digest({"predictions": predictions}),
        "study_id": "fixture-only",
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (directory / "predictions.json").write_text(json.dumps(predictions, indent=2), encoding="utf-8")
    checked = verify_prediction_manifest(manifest, predictions)
    tampered = dict(predictions)
    tampered["e1"] = 0.9
    tamper_error = None
    try:
        verify_prediction_manifest(manifest, tampered)
    except ValueError as exc:
        tamper_error = str(exc)
    missing_error = None
    try:
        verify_prediction_manifest(manifest, {"e1": 0.2, "e2": -0.4})
    except ValueError as exc:
        missing_error = str(exc)
    return {
        "checked": checked,
        "tamper_detected": tamper_error is not None,
        "missing_detected": missing_error is not None,
        "real_fresh_scoring": "NOT_RUN",
        "reason": "No separate custodian and no fresh held-out labels were opened.",
    }
