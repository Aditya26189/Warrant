"""Stage 4-6: GPU pinned prefill activation pooling + deterministic greedy generation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from experiments.context_transfer.src.config import load_experiment_config
from experiments.context_transfer.src.extraction import (
    extract_and_generate_resumable,
    load_pinned_hf_model,
    verify_prefill_vs_generate_equivalence,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--partition", required=True)
    parser.add_argument("--with-verbalized-confidence", action="store_true")
    parser.add_argument("--skip-equiv-check", action="store_true")
    args = parser.parse_args(argv)

    cfg = load_experiment_config(PROJECT_ROOT / args.config)
    prompt_file = PROJECT_ROOT / cfg.manifests_dir / f"prompts_{args.partition}.jsonl"
    with prompt_file.open("r", encoding="utf-8", newline="\n") as fh:
        records = [json.loads(line) for line in fh if line.strip()]
    out_dir = PROJECT_ROOT / cfg.artifacts_dir / args.partition
    out_dir.mkdir(parents=True, exist_ok=True)

    model, tokenizer, model_manifest = load_pinned_hf_model(
        cfg.model.model_id,
        revision=cfg.model.revision,
        quantization=cfg.model.quantization,
        dtype=cfg.model.dtype,
        attn_implementation=cfg.model.attn_implementation,
        padding_side=cfg.model.padding_side,
    )
    (out_dir / "model_manifest.json").write_text(
        json.dumps(model_manifest, indent=2), encoding="utf-8"
    )

    if not args.skip_equiv_check:
        sample_prompts = [r["formatted_prompt"] for r in records[: cfg.extraction.equivalence_check_items]]
        eq = verify_prefill_vs_generate_equivalence(
            model,
            tokenizer,
            sample_prompts,
            layer=cfg.extraction.primary_layer,
        )
        (out_dir / "equivalence_check.json").write_text(
            json.dumps(eq, indent=2), encoding="utf-8"
        )
        if not eq["passed"]:
            raise RuntimeError(f"Prefill vs generate equivalence failed: {eq}")

    summary = extract_and_generate_resumable(
        records,
        model=model,
        tokenizer=tokenizer,
        layers=cfg.extraction.layers,
        output_dir=out_dir,
        max_new_tokens=cfg.model.max_new_tokens,
        rolling_window=cfg.extraction.rolling_window,
        rolling_stride=cfg.extraction.rolling_stride,
        extract_verbalized_confidence=args.with_verbalized_confidence,
    )
    (out_dir / "extraction_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
