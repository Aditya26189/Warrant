"""Merge Mistral held-out test_chunk1 and test_chunk2 into unified `artifacts/test/`.

Verifies exact `2,000/2,000` slot completeness across all 1,000 test questions (1,000 C0 + 1,000 C2),
zero missing or duplicate `(question_id, condition)` keys, exact `npz` existence and finiteness,
and records combined chunk telemetry provenance.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sys

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-dir",
        default="experiments/context_transfer_mistral",
    )
    args = parser.parse_args(argv)

    base = PROJECT_ROOT / args.base_dir
    splits = json.loads((base / "manifests/split_test.json").read_text(encoding="utf-8"))
    expected_qids = {str(r["question_id"]) for r in splits}
    assert len(expected_qids) == 1000

    art_dir = base / "artifacts"
    test_dir = art_dir / "test"
    pool_dst = test_dir / "pooled_chunks"
    pool_dst.mkdir(parents=True, exist_ok=True)

    merged_rows: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()
    chunk_summaries = {}

    for chunk in ("test_chunk1", "test_chunk2"):
        c_dir = art_dir / chunk
        tel = json.loads((c_dir / f"{chunk}_telemetry_summary.json").read_text(encoding="utf-8"))
        eq = json.loads((c_dir / "equivalence_check.json").read_text(encoding="utf-8"))
        if not eq.get("passed"):
            raise RuntimeError(f"Equivalence check failed on {chunk}: {eq}")
        chunk_summaries[chunk] = {
            "telemetry": tel["partitions"][chunk],
            "model_load_seconds": tel["model_load_seconds"],
            "end_to_end_script_seconds": tel["end_to_end_script_seconds"],
            "equivalence_check": eq,
        }

        with (c_dir / "generations.jsonl").open("r", encoding="utf-8", newline="\n") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                row = json.loads(raw)
                qid = str(row["question_id"])
                cond = str(row["condition"])
                key = (qid, cond)
                if key in seen_keys:
                    raise RuntimeError(f"Duplicate slot while merging test chunks: {key}")
                if row.get("technical_status") != "OK":
                    raise RuntimeError(f"Failed generation slot in {chunk}: {row}")

                src_npz = c_dir / "pooled_chunks" / f"{qid}__{cond}.npz"
                if not src_npz.is_file():
                    raise FileNotFoundError(f"Missing chunk npz: {src_npz}")
                arrs = np.load(src_npz)
                for k in arrs.files:
                    if not np.all(np.isfinite(arrs[k])):
                        raise RuntimeError(f"Non-finite array in {src_npz} key {k}")

                dst_npz = pool_dst / src_npz.name
                shutil.copy2(src_npz, dst_npz)
                row["feature_file"] = str(dst_npz.relative_to(PROJECT_ROOT)).replace("\\", "/")
                merged_rows.append(row)
                seen_keys.add(key)

    expected_keys = {(q, c) for q in expected_qids for c in ("C0", "C2")}
    if seen_keys != expected_keys:
        missing = sorted(expected_keys - seen_keys)[:10]
        extra = sorted(seen_keys - expected_keys)[:10]
        raise RuntimeError(f"Merged test key mismatch: missing={missing}, extra={extra}")

    merged_rows.sort(key=lambda r: (str(r["question_id"]), str(r["condition"])))
    out_jsonl = test_dir / "generations.jsonl"
    out_jsonl.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in merged_rows) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    cond_counts = dict(Counter(str(r["condition"]) for r in merged_rows))
    summary = {
        "n_questions": len(expected_qids),
        "n_slots": len(merged_rows),
        "condition_counts": cond_counts,
        "nonfinite_arrays": 0,
        "chunks": chunk_summaries,
    }
    (test_dir / "test_merge_manifest.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps({"n_slots": len(merged_rows), "condition_counts": cond_counts}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
