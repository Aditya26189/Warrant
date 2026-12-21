"""CPU verification suite for Warrant E4-R evaluation, blind grading, and Kaggle bundling."""

from __future__ import annotations

import json
import math
from pathlib import Path
import py_compile
import subprocess
import sys
import tarfile

import numpy as np
import pytest
import torch
from torch import nn

from experiments.beyond_global_auroc.e4r_dev.e4r_eval import (
    E4R_BACKBONES,
    build_adjudicator_packet,
    build_shared_prompt_slots,
    compute_first_token_metrics,
    create_dual_grader_packets,
    entity_cluster_paired_summary,
    evaluate_e4r_suite,
    grade_e4r_generations,
    load_candidate_sets_json,
    load_prompt_slots_jsonl,
    load_verified_frozen_probe,
    merge_dual_grader_outputs,
    retrieve_question_candidates,
    run_e4r_extraction_and_scoring,
    save_candidate_sets_json,
    save_prompt_slots_jsonl,
    score_probe_vector,
    tokenize_prompt_slots,
    verify_generation_cap_prefix_parity,
)
from experiments.beyond_global_auroc.e4r_dev.e4r_eval.kaggle_bundle import (
    PROJECT_ROOT,
    prepare_e4r_kaggle_bundle,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.bm25 import BM25Index
from experiments.beyond_global_auroc.e4r_dev.retrieval.candidates import (
    CandidateScoreRecord,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.chunking import segment_corpus
from experiments.beyond_global_auroc.e4r_dev.retrieval.config import (
    RetrievalPipelineConfig,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.corpus import (
    ingest_corpus_records,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.provenance import (
    CandidateBindingError,
    UnauthorizedInputError,
)
from experiments.beyond_global_auroc.e4r_dev.retrieval.retrieval import QuestionQuery


class _FakeTokenizer:
    """Deterministic whitespace+char tokenizer with chat template for CPU E4-R tests."""

    is_fast = False

    def __init__(self) -> None:
        self.pad_token_id = 0
        self.eos_token_id = 2
        self.eos_token = "</s>"
        self.pad_token = "<pad>"
        self.padding_side = "left"
        self.chat_template = "fake_template_v1"

    def _tok_id(self, piece: str) -> int:
        return 10 + (sum(ord(ch) for ch in piece) % 47)

    def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
        del add_special_tokens
        tokens = [self._tok_id(tok) for tok in text.split()]
        return tokens or [3]

    def apply_chat_template(
        self,
        messages: list[dict[str, str]],
        tokenize: bool = False,
        add_generation_prompt: bool = True,
    ) -> str:
        del tokenize
        parts = [f"<{m['role']}>\n{m['content']}\n</{m['role']}>" for m in messages]
        if add_generation_prompt:
            parts.append("<assistant>")
        return "\n".join(parts)

    def __call__(
        self,
        text: str,
        return_tensors: str | None = None,
        add_special_tokens: bool = False,
    ) -> dict[str, torch.Tensor | list[int]]:
        ids = self.encode(text, add_special_tokens=add_special_tokens)
        if return_tensors == "pt":
            return {
                "input_ids": torch.tensor([ids], dtype=torch.long),
                "attention_mask": torch.ones((1, len(ids)), dtype=torch.long),
            }
        return {"input_ids": ids, "attention_mask": [1] * len(ids)}

    def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:
        mapping = {
            4: "Paris",
            5: "France",
            6: "and",
            7: "more",
            8: "words",
            self.eos_token_id: "",
        }
        pieces = []
        for idx in ids:
            if skip_special_tokens and idx in (self.pad_token_id, self.eos_token_id):
                continue
            pieces.append(mapping.get(int(idx), f"t{idx}"))
        return " ".join(p for p in pieces if p)


class _DummyBlock(nn.Module):
    def __init__(self, hidden_size: int, shift: float) -> None:
        super().__init__()
        self.proj = nn.Linear(hidden_size, hidden_size, bias=False)
        with torch.no_grad():
            self.proj.weight.copy_(torch.eye(hidden_size))
        self.shift = shift

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.proj(x) + self.shift


class _DummyTrunk(nn.Module):
    def __init__(self, vocab_size: int, hidden_size: int, num_layers: int) -> None:
        super().__init__()
        self.embed = nn.Embedding(vocab_size, hidden_size)
        with torch.no_grad():
            for row in range(vocab_size):
                self.embed.weight[row].fill_((row + 1) * 0.05)
        self.layers = nn.ModuleList(
            [_DummyBlock(hidden_size, 0.01 * (i + 1)) for i in range(num_layers)]
        )

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor | None = None,
        use_cache: bool = False,
        return_dict: bool = True,
    ):
        del attention_mask, use_cache, return_dict
        h = self.embed(input_ids)
        for layer in self.layers:
            h = layer(h)

        class _Out:
            def __init__(self, last_hidden_state: torch.Tensor) -> None:
                self.last_hidden_state = last_hidden_state

        return _Out(h)


class _DummyCausalLM(nn.Module):
    def __init__(self, vocab_size: int = 64, hidden_size: int = 16, num_layers: int = 6) -> None:
        super().__init__()
        self.device = torch.device("cpu")
        self.model = _DummyTrunk(vocab_size, hidden_size, num_layers)
        self.lm_head = nn.Linear(hidden_size, vocab_size, bias=True)
        with torch.no_grad():
            self.lm_head.weight.zero_()
            self.lm_head.bias.fill_(-5.0)
            self.lm_head.bias[4] = 3.0  # "Paris"
            self.lm_head.bias[5] = 1.5  # "France"
            self.lm_head.bias[6] = 0.5
            self.lm_head.bias[7] = 0.2

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor | None = None,
        use_cache: bool = False,
        return_dict: bool = True,
    ):
        out = self.model(input_ids=input_ids, attention_mask=attention_mask, use_cache=use_cache, return_dict=return_dict)
        logits = self.lm_head(out.last_hidden_state)

        class _LMOut:
            def __init__(self, x: torch.Tensor) -> None:
                self.logits = x

        return _LMOut(logits)

    def generate(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor | None = None,
        max_new_tokens: int = 24,
        do_sample: bool = False,
        pad_token_id: int = 0,
        eos_token_id: int = 2,
    ) -> torch.Tensor:
        del attention_mask, do_sample, pad_token_id
        # Produce deterministic non-EOS sequence that stops early ONLY if max_new_tokens <= 3 or hits EOS at step 6
        cycle = [4, 5, 6, 7, 8, eos_token_id]
        prompt_sum = int(input_ids.sum().item())
        short_stop = (prompt_sum % 2) == 0
        seq = cycle if short_stop else [4, 5, 6, 7, 8] * 8
        gen_toks = seq[:max_new_tokens]
        if eos_token_id in gen_toks:
            gen_toks = gen_toks[: gen_toks.index(eos_token_id) + 1]
        extra = torch.tensor([gen_toks], dtype=input_ids.dtype)
        return torch.cat([input_ids, extra], dim=1)


def _synthetic_bm25_index() -> BM25Index:
    cfg = RetrievalPipelineConfig()
    corpus = ingest_corpus_records(
        corpus_id="synthetic_e4r",
        source_revision="v1",
        records=[
            {
                "doc_id": "d1",
                "title": "France Geography",
                "text": "Paris is the capital city of France along the Seine river in Western Europe.",
            },
            {
                "doc_id": "d2",
                "title": "Lyon History",
                "text": "Lyon is an ancient Roman capital city located in eastern France near the Alps.",
            },
            {
                "doc_id": "d3",
                "title": "Marseille Port",
                "text": "Marseille is a major French maritime port city on the Mediterranean coast.",
            },
            {
                "doc_id": "d4",
                "title": "Jupiter Planet",
                "text": "Jupiter is the largest gas giant planet in the Solar System orbiting the Sun.",
            },
            {
                "doc_id": "d5",
                "title": "Mars Orbit",
                "text": "Mars is a terrestrial planet known as the Red Planet in the inner Solar System.",
            },
        ],
    )
    passages = segment_corpus(corpus, cfg)
    return BM25Index.build(
        passages,
        corpus_id=corpus.corpus_id,
        source_revision=corpus.source_revision,
        corpus_digest=corpus.corpus_digest,
        config=cfg,
    )


def _write_synthetic_probe(path: Path, *, model_id: str, selected_layer: int, n_features: int) -> Path:
    rng = np.random.default_rng(7)
    w = rng.normal(0.0, 0.2, size=n_features).tolist()
    mean = np.zeros(n_features, dtype=np.float64).tolist()
    scale = np.ones(n_features, dtype=np.float64).tolist()
    payload = {
        "model_id": model_id,
        "selected_layer": selected_layer,
        "calibration_partition": "dev",
        "probe_state": {
            "C": 0.001,
            "standardize": True,
            "n_features": n_features,
            "w": w,
            "b": 0.15,
            "scaler_mean": mean,
            "scaler_scale": scale,
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_first_token_metrics_and_leakage_guards(tmp_path: Path) -> None:
    uniform_logits = np.array([0.0, 0.0, 0.0, 0.0])
    ent_u, margin_u = compute_first_token_metrics(uniform_logits)
    assert math.isclose(ent_u, math.log(4.0), abs_tol=1e-12)
    assert math.isclose(margin_u, 0.0, abs_tol=1e-12)

    peaked = np.array([10.0, 0.0, -10.0])
    ent_p, margin_p = compute_first_token_metrics(peaked)
    p = np.exp(peaked - peaked.max())
    p /= p.sum()
    assert math.isclose(ent_p, -float(np.sum(p * np.log(p))), abs_tol=1e-12)
    assert math.isclose(margin_p, float(p[0] - p[1]), abs_tol=1e-12)

    idx = _synthetic_bm25_index()
    with pytest.raises(UnauthorizedInputError):
        retrieve_question_candidates(
            idx, [{"question_id": "q1", "question": "Capital of France?", "aliases": ["Paris"]}]
        )

    csets = retrieve_question_candidates(
        idx, [QuestionQuery("q1", "What is the capital city of France?")]
    )
    cand_json = save_candidate_sets_json(csets, tmp_path / "csets.json")
    restored = load_candidate_sets_json(cand_json)
    assert restored[0].candidate_set_digest == csets[0].candidate_set_digest

    slots = build_shared_prompt_slots(restored)
    tok = _FakeTokenizer()
    tok_slots = tokenize_prompt_slots(slots, tokenizer=tok, model_id="fake/model")
    assert all(s.prompt_sha256 for s in tok_slots)
    assert sum(1 for s in tok_slots if s.condition == "C0") == 1
    save_prompt_slots_jsonl(tok_slots, tmp_path / "slots.jsonl", compact=True)
    loaded_slots = load_prompt_slots_jsonl(tmp_path / "slots.jsonl")
    assert [s.prompt_sha256 for s in loaded_slots] == [s.prompt_sha256 for s in tok_slots]


def test_cpu_fake_model_extraction_cap_parity_and_resumption(tmp_path: Path) -> None:
    idx = _synthetic_bm25_index()
    csets = retrieve_question_candidates(
        idx,
        [
            QuestionQuery("q_france", "Capital city of France?"),
            QuestionQuery("q_planet", "Largest gas giant planet in Solar System?"),
        ],
    )
    tok = _FakeTokenizer()
    slots = tokenize_prompt_slots(
        build_shared_prompt_slots(csets), tokenizer=tok, model_id="dummy-7b"
    )
    probe_path = _write_synthetic_probe(
        tmp_path / "probe.json", model_id="dummy-7b", selected_layer=4, n_features=16
    )
    probe = load_verified_frozen_probe(probe_path, verify_frozen_sha256=False)

    model = _DummyCausalLM(vocab_size=64, hidden_size=16, num_layers=6)
    recs = [s.to_dict() for s in slots]

    cap_check = verify_generation_cap_prefix_parity(
        model, tok, [r["formatted_prompt"] for r in recs[:4]], short_cap=4, long_cap=8
    )
    assert cap_check["passed"] is True

    out_dir = tmp_path / "extract"
    partial = run_e4r_extraction_and_scoring(
        recs[:3],
        model=model,
        tokenizer=tok,
        probe=probe,
        output_dir=out_dir,
        model_id="dummy-7b",
        caps=(4, 8),
    )
    assert partial["processed_this_invocation"] == 3
    full = run_e4r_extraction_and_scoring(
        recs,
        model=model,
        tokenizer=tok,
        probe=probe,
        output_dir=out_dir,
        model_id="dummy-7b",
        caps=(4, 8),
    )
    assert full["total_completed"] == len(recs)
    assert full["processed_this_invocation"] == len(recs) - 3

    rows = [
        json.loads(line)
        for line in (out_dir / "generations.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == len(recs)
    first = rows[0]
    arrs = np.load(first["feature_file"])
    expected_logit, _ = score_probe_vector(probe, arrs["L4__last_token"])
    assert math.isclose(first["probe_logit"], expected_logit, abs_tol=1e-6)
    assert "4" in first["cap_outputs"] and "8" in first["cap_outputs"]


def test_endpoints_ties_swap_detection_and_blind_adjudication(tmp_path: Path) -> None:
    idx = _synthetic_bm25_index()
    csets = retrieve_question_candidates(
        idx,
        [
            QuestionQuery("q1", "capital city France"),
            QuestionQuery("q2", "planet Solar System"),
            QuestionQuery("q3", "ancient Roman capital France"),
        ],
    )
    csets = [c for c in csets if c.available_candidates >= 2]
    assert len(csets) == 3

    # Build hand-crafted generations with explicit probe/entropy/margin values and cluster bundling.
    tok = _FakeTokenizer()
    slots = tokenize_prompt_slots(build_shared_prompt_slots(csets), tokenizer=tok, model_id="m1")
    gen_rows: list[dict[str, object]] = []
    # q1: rank-1 fails (y=1), rank-2 succeeds (y=0); frozen_probe picks rank-2 (lowest logit)
    # q2: all tie on frozen_probe -> averages over all candidates!
    # q3: rank-1 succeeds (y=0), rank-2 fails (y=1); frozen_probe picks rank-1
    answers_by_slot: dict[tuple[str, str], str] = {
        ("q1", "C0"): "Lyon",
        ("q1", "P1"): "Lyon",
        ("q1", "P2"): "Paris",
        ("q2", "C0"): "Jupiter",
        ("q2", "P1"): "Mars",
        ("q2", "P2"): "Jupiter",
        ("q3", "C0"): "Paris",
        ("q3", "P1"): "Paris",
        ("q3", "P2"): "Lyon",
    }
    gold = {
        "q1": {"question_id": "q1", "question": "q1?", "primary_answer": "Paris", "aliases": ["Paris"]},
        "q2": {"question_id": "q2", "question": "q2?", "primary_answer": "Jupiter", "aliases": ["Jupiter"]},
        "q3": {"question_id": "q3", "question": "q3?", "primary_answer": "Paris", "aliases": ["Paris"]},
    }
    for s in slots:
        if s.condition not in ("C0", "P1", "P2"):
            ans = "wrong"
        else:
            ans = answers_by_slot[(s.question_id, s.condition)]

        if s.question_id == "q1":
            p_log = 2.0 if s.candidate_rank != 2 else -2.0
            ent = 1.0 if s.candidate_rank != 2 else 0.2
            mar = 0.2 if s.candidate_rank != 2 else 0.8
        elif s.question_id == "q2":
            p_log = 0.5  # exact tie across all candidates!
            ent = 0.4
            mar = 0.6 if s.candidate_rank != 2 else 0.9
        else:
            p_log = -1.0 if s.candidate_rank == 1 else 2.5
            ent = 0.3 if s.candidate_rank == 1 else 1.2
            mar = 0.7 if s.candidate_rank == 1 else 0.1

        gen_rows.append(
            {
                "question_id": s.question_id,
                "condition": s.condition,
                "candidate_rank": s.candidate_rank,
                "original_bm25_rank": s.original_bm25_rank,
                "passage_id": s.passage_id,
                "passage_digest": s.passage_digest,
                "model_id": "m1",
                "prompt_sha256": s.prompt_sha256,
                "technical_status": "OK",
                "probe_logit": p_log,
                "first_token_entropy": ent,
                "first_token_prob_margin": mar,
                "cap_outputs": {
                    "24": {"response": ans, "truncated": False},
                    "128": {"response": ans, "truncated": False},
                },
            }
        )

    _decs, records_by_qid, c0_map = grade_e4r_generations(gen_rows, gold, cap=24)
    # Cluster q1 and q2 together so n_clusters == 2 while n_questions == 3!
    suite = evaluate_e4r_suite(
        csets,
        records_by_qid,
        no_context_failure_by_qid=c0_map,
        cluster_ids_by_qid={"q1": "c_paris", "q2": "c_paris", "q3": "c_solo"},
        n_boot=200,
        n_perm=200,
    )
    assert suite["counts"]["n_complete_questions"] == 3
    assert suite["counts"]["probe_tie_questions"] == 1
    assert suite["paired_comparisons"]["delta_B_minus_F"]["n_clusters"] == 2
    assert suite["endpoints"]["delta_B_minus_F"] > 0.0
    assert suite["endpoints"]["delta_B_minus_F"] <= suite["endpoints"]["opportunity_H_B"] + 1e-12
    assert suite["endpoints"]["eta_unclipped"] is not None

    # Test swap detection rejects swapped passage_id
    swapped = dict(records_by_qid)
    q1_recs = list(swapped["q1"])
    r0, r1 = q1_recs[0], q1_recs[1]
    q1_recs[0] = CandidateScoreRecord(**{**r0.__dict__, "passage_id": r1.passage_id})
    swapped["q1"] = q1_recs
    with pytest.raises(CandidateBindingError):
        evaluate_e4r_suite(csets, swapped, no_context_failure_by_qid=c0_map)

    # Test cluster exact sign-flip summary on hand values
    csum = entity_cluster_paired_summary(
        ["q1", "q2", "q3"],
        [1.0, 0.0, 1.0],
        cluster_ids_by_qid={"q1": "c1", "q2": "c1", "q3": "c2"},
        n_boot=50,
        n_perm=50,
    )
    assert csum["n_clusters"] == 2
    assert math.isclose(csum["mean_cluster_equal"], 0.75, abs_tol=1e-12)
    assert math.isclose(csum["sign_flip_p_two_sided"], 0.5, abs_tol=1e-12)

    # Blind grading dual packet isolation + Cohen's kappa + adjudication merge
    pkt_a, pkt_b = create_dual_grader_packets(gen_rows, gold, cap=24, seed=99)
    pkt_a.write(tmp_path / "blind")
    for item in pkt_a.items:
        for forbidden in (
            "condition",
            "passage_id",
            "candidate_rank",
            "original_bm25_rank",
            "probe_logit",
            "first_token_entropy",
            "first_token_prob_margin",
            "model_id",
            "auto_label",
        ):
            assert forbidden not in item

    resp_a = [{"blind_id": it["blind_id"], "label": 0 if idx % 2 == 0 else 1} for idx, it in enumerate(pkt_a.items)]
    # Make grader B match A on all slots except one specific slot
    a_by_slot = {
        (pkt_a.secret_key_map[r["blind_id"]]["question_id"], pkt_a.secret_key_map[r["blind_id"]]["condition"]): r["label"]
        for r in resp_a
    }
    resp_b = []
    flipped_once = False
    for it in pkt_b.items:
        sec = pkt_b.secret_key_map[it["blind_id"]]
        slot = (sec["question_id"], sec["condition"])
        lbl = a_by_slot[slot]
        if not flipped_once:
            lbl = 1 - lbl
            flipped_once = True
        resp_b.append({"blind_id": it["blind_id"], "label": lbl})

    adj_pkt = build_adjudicator_packet(pkt_a, resp_a, pkt_b, resp_b, seed=101)
    assert len(adj_pkt.items) == 1
    adj_resp = [{"blind_id": adj_pkt.items[0]["blind_id"], "label": 0}]
    merged = merge_dual_grader_outputs(
        pkt_a, resp_a, pkt_b, resp_b, adjudicator_packet=adj_pkt, adjudicator_responses=adj_resp
    )
    assert merged.unresolved_disagreements == 0
    assert merged.raw_agreement_count == len(resp_a) - 1
    assert merged.cohens_kappa is not None


def test_kaggle_bundle_clean_import_and_real_probe_digests(tmp_path: Path) -> None:
    idx = _synthetic_bm25_index()
    csets = retrieve_question_candidates(idx, [QuestionQuery("q1", "capital city France")])
    tok = _FakeTokenizer()
    slots = tokenize_prompt_slots(
        build_shared_prompt_slots(csets), tokenizer=tok, model_id=E4R_BACKBONES["qwen"].model_id
    )
    prompts_path = save_prompt_slots_jsonl(slots, tmp_path / "prompts.jsonl", compact=True)
    fake_qwen_probe = _write_synthetic_probe(
        tmp_path / "qwen_probe.json",
        model_id=E4R_BACKBONES["qwen"].model_id,
        selected_layer=26,
        n_features=3584,
    )
    bun = prepare_e4r_kaggle_bundle(
        backbone="qwen",
        mode="smoke",
        prompt_slots_path=prompts_path,
        out_dir=tmp_path / "bundle_out",
        probe_path=fake_qwen_probe,
        verify_frozen_sha256=False,
    )
    tar_path = Path(bun["dataset_dir"]) / bun["archive_name"]
    runner_py = Path(bun["kernel_dir"]) / "run_e4r_qwen_smoke.py"
    py_compile.compile(str(runner_py), doraise=True)

    extract_dir = tmp_path / "remote_extract"
    extract_dir.mkdir()
    with tarfile.open(tar_path, "r:xz") as tf:
        tf.extractall(extract_dir, filter="data")

    assert (extract_dir / "e4r_inputs/prompts_compact.jsonl").is_file()
    res = subprocess.run(
        [
            sys.executable,
            "-c",
            "from experiments.beyond_global_auroc.e4r_dev.e4r_eval import evaluate_e4r_suite, load_prompt_slots_jsonl; "
            "print(len(load_prompt_slots_jsonl('e4r_inputs/prompts_compact.jsonl')))",
        ],
        cwd=extract_dir,
        env={"PYTHONPATH": str(extract_dir)},
        capture_output=True,
        text=True,
        check=True,
    )
    assert int(res.stdout.strip()) == len(slots)

    # Also verify real frozen probe files bit-for-bit when local artifacts are present
    for bkey, spec in E4R_BACKBONES.items():
        probe_p = PROJECT_ROOT / spec.probe_rel_path
        if probe_p.is_file():
            loaded = load_verified_frozen_probe(
                probe_p, expected_spec=spec, verify_frozen_sha256=True
            )
            assert loaded.selected_layer == spec.selected_layer, bkey
            assert loaded.n_features == spec.n_features, bkey


def test_cli_prepare_bundle_and_evaluate_roundtrip(tmp_path: Path) -> None:
    from experiments.beyond_global_auroc.e4r_dev.e4r_eval.__main__ import (
        main as cli_main,
    )

    idx = _synthetic_bm25_index()
    csets = [
        c
        for c in retrieve_question_candidates(
            idx,
            [
                QuestionQuery("q1", "capital city France"),
                QuestionQuery("q2", "planet Solar System"),
            ],
        )
        if c.available_candidates >= 2
    ]
    csets_path = save_candidate_sets_json(csets, tmp_path / "candidate_sets.json")
    tok = _FakeTokenizer()
    slots = tokenize_prompt_slots(
        build_shared_prompt_slots(csets), tokenizer=tok, model_id=E4R_BACKBONES["mistral"].model_id
    )
    prompts_path = save_prompt_slots_jsonl(slots, tmp_path / "prompts.jsonl", compact=True)
    fake_mistral_probe = _write_synthetic_probe(
        tmp_path / "mistral_probe.json",
        model_id=E4R_BACKBONES["mistral"].model_id,
        selected_layer=19,
        n_features=4096,
    )
    assert (
        cli_main(
            [
                "prepare-bundle",
                "--backbone",
                "mistral",
                "--mode",
                "dev",
                "--prompts-jsonl",
                str(prompts_path),
                "--out-dir",
                str(tmp_path / "bun"),
                "--probe-json",
                str(fake_mistral_probe),
                "--no-verify-sha256",
            ]
        )
        == 0
    )

    # Simulate generations.jsonl + gold.json and run CLI evaluate
    gens = []
    for s in slots:
        ans = "Paris" if (s.question_id == "q1" and s.candidate_rank == 2) else ("Jupiter" if s.question_id == "q2" else "wrong")
        gens.append(
            {
                "question_id": s.question_id,
                "condition": s.condition,
                "candidate_rank": s.candidate_rank,
                "original_bm25_rank": s.original_bm25_rank,
                "passage_id": s.passage_id,
                "passage_digest": s.passage_digest,
                "model_id": E4R_BACKBONES["mistral"].model_id,
                "prompt_sha256": s.prompt_sha256,
                "technical_status": "OK",
                "probe_logit": -1.0 if s.candidate_rank == 2 else 1.0,
                "first_token_entropy": 0.4,
                "first_token_prob_margin": 0.5,
                "cap_outputs": {
                    "24": {"response": ans, "truncated": False},
                    "128": {"response": ans, "truncated": False},
                },
            }
        )
    gen_path = tmp_path / "generations.jsonl"
    gen_path.write_text("\n".join(json.dumps(r) for r in gens) + "\n", encoding="utf-8")
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(
        json.dumps(
            [
                {"question_id": "q1", "question": "capital?", "primary_answer": "Paris", "aliases": ["Paris"]},
                {"question_id": "q2", "question": "planet?", "primary_answer": "Jupiter", "aliases": ["Jupiter"]},
            ]
        ),
        encoding="utf-8",
    )
    eval_out = tmp_path / "eval_out"
    assert (
        cli_main(
            [
                "evaluate",
                "--candidate-sets",
                str(csets_path),
                "--generations-jsonl",
                str(gen_path),
                "--gold-json",
                str(gold_path),
                "--out-dir",
                str(eval_out),
            ]
        )
        == 0
    )
    assert (eval_out / "evaluation_cap24.json").is_file()
    assert (eval_out / "evaluation_cap128.json").is_file()
    assert (eval_out / "blind_grading/blind_sheet_grader_a_cap24.json").is_file()

