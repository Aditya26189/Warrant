"""Tests for the blinded operational adjudication package and FP sensitivity math."""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer_mistral.scripts.build_operational_adjudication_package import (
    compute_fp_breach_sensitivity_table,
)


def test_fp_breach_sensitivity_fragility_math() -> None:
    sens = compute_fp_breach_sensitivity_table()
    cr = sens["cr_829_baseline"]
    assert cr["k_fp"] == 32
    assert cr["n_neg"] == 439
    assert abs(cr["exact_one_sided_p"] - 0.02276185700505307) < 1e-12
    assert abs(cr["parity_holm_3test_adj_p"] - 0.04552371401010614) < 1e-12

    flips = {row["reclassified_c2_fp_to_error"]: row for row in sens["cr_829_fp_to_error_flips"]}
    # Flipping 1 FP out of 32 breaks parity Holm 0.05; flipping 2 breaks raw p < 0.05.
    assert flips[1]["parity_holm_lt_0_05"] is False
    assert flips[1]["exact_one_sided_p"] < 0.05
    assert flips[2]["raw_lt_0_05"] is False
    assert sens["all_1000_baseline"]["exact_one_sided_p"] > 0.05


def test_generated_blind_sheet_has_zero_score_threshold_or_condition_leak() -> None:
    sheet_path = PROJECT_ROOT / "experiments/context_transfer_mistral/artifacts/test/blind_operational_adjudication_sheet.json"
    keymap_path = PROJECT_ROOT / "experiments/context_transfer_mistral/artifacts/test/blind_operational_adjudication_keymap.json"
    sheet_md_path = PROJECT_ROOT / "experiments/context_transfer/paper/supplement/blind_operational_adjudication_sheet.md"
    sheet_csv_path = PROJECT_ROOT / "experiments/context_transfer/paper/supplement/blind_operational_adjudication_sheet.csv"

    assert sheet_path.is_file() and keymap_path.is_file()
    assert sheet_md_path.is_file() and sheet_csv_path.is_file()

    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    keymap = json.loads(keymap_path.read_text(encoding="utf-8"))
    assert sheet["n_items"] == 120
    assert keymap["n_items"] == 120
    assert keymap["strata_counts"]["c2_fp_cr"] == 32
    assert keymap["strata_counts"]["c2_fp_nonrep"] == 3
    assert keymap["strata_counts"]["c0_fp_cr"] == 15

    forbidden_item_keys = {
        "question_id",
        "cluster_id",
        "is_cluster_rep",
        "condition",
        "stratum",
        "automated_y",
        "automated_category",
        "probe_score",
        "source_threshold",
        "margin_above_threshold",
        "flagged",
    }
    for row in sheet["items"]:
        assert not (forbidden_item_keys & set(row.keys()))

    # Verify the markdown & CSV sheets contain zero leaked threshold, model, condition, ID, or significance cues.
    for text in [sheet_md_path.read_text(encoding="utf-8"), sheet_csv_path.read_text(encoding="utf-8")]:
        lower = text.lower()
        assert "0.9488" not in text
        assert "c2_fp" not in lower
        assert "p_value" not in lower
        assert "mistral" not in lower
        assert "threshold" not in lower
