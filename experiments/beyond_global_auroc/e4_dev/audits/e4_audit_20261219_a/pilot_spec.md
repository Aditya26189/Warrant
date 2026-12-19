# E4 pilot specification check — deviations, unresolved fields, conditional costs

Status: specification check only, not permission to execute (pilot plan §5). The frozen candidate is
`Warrant_E4_Pilot_Plan.md` (SHA-256 `54e20ac3…`); plan sections are referenced by number. This file records only what deviates, what is unresolved, and conditional cost arithmetic. No field is changed or added here.

## 1. Confirmed as written (no change proposed)

- Design: 8 development smoke questions, then 64 unique development entities common to both backbones; one representative question per entity; one short prompt plus four C2 prefixes per question per model; no answer-bearing, contradictory or deliberately helpful passages in the main set.
- Per cap 64 × 2 × 5 = 640 slots; two caps = 1,280; +160 if 8 separate smoke entities run at both caps on both models; budget up to 2,560 pilot ratings plus adjudication before deduplication.
- Screening: literal, stem, question-copy and MiniLM cosine ≤ 0.20; 973–1,075 model tokens per passage per original rules; recheck under each tokenizer; reference-derived screening data stay private; pre-generation attrition under frozen reserve order, never outcome-based replacement.
- Scoring: original chat wrapper, NF4, SDPA, left padding, greedy, prefill-only scoring; row keys and scores sealed before grading; 24 tokens main cap, 128 sensitivity, executed separately unless cap equivalence (including EOS/stop) is verified; never omit a truncation.
- Grading: rubric with visible examples frozen before scores are joined; two independent blinded human graders plus adjudicator; model/condition/risk hidden; historical automated labels kept separate; missing generations stay missing.
- Analysis: failure y=1, higher score = higher risk; per backbone and cap; complete-cohort comparisons; W equal-weight over mixed questions with half credit for ties; r mixed fraction; n0–n4 histogram; G = 100·(U−F); paired policy contrasts vs entropy, text and short; report mean F(text)−F(probe), F(entropy)−F(probe), y(short)−F(probe); report oracle H and η=G/H.
- Decisions: precision planning only (W half-width 0.05 → ~385 mixed entities under max variance 0.25; 20% mixed → ~1,925 total; 800 gives ~160 mixed and ±0.077; G width ±0.02 → ceiling((1.96·SD/0.02)²) per contrast); never choose scale from observed effect or whether W crosses 0.5; GO/BLOCKED/INCONCLUSIVE/STOP rules per §7; no venue deadline overrides their conditions.

## 2. Deviations and corrections from this audit

| Item | Audit finding | Consequence |
|---|---|---|
| Qwen probe layer | Selected layer is **L26** (dev AUROC 0.84235; L23 ablation 0.84165); grid argmax L26 at C=1e-4 | Use the saved L26 weights; the 81% sentence (26/28 = 0.9286) is a documentation error only; do not change layer id |
| Mistral probe layer | Selected layer is **L19** (dev AUROC 0.84272; L29 0.82433), 4096 features | Use L19 weights; previous notes citing L29 were wrong |
| Protocol D arithmetic | Unrounded D = −0.008229 (Qwen) and −0.013556 (Mistral) → −0.0082 / −0.0136 at 4 dp; printed subtraction 0.7517−0.7652 = −0.0135 is 0.0001 off due to rounding order | Report D from unrounded values; do not quote printed subtraction for Mistral |
| `resolved_commit_hash` | Null in inspected manifests; only requested revisions preserved | Pin and record resolved snapshots before any GPU run |
| Mistral dtype | Formal calibration manifest float16/NF4; Qwen bfloat16/NF4 | Freeze per-backbone dtype from verified config; never pool across backbones |
| Four-passage archive | No archived split has >1 distinct passage per (question,condition); smoke has only one C2 passage per question | E4 needs new generation; smoke cannot be reused as coverage |

## 3. Unresolved fields that must be fixed before smoke

1. **Tie rule for G/F:** U is mean failure of four passages; F is mean failure among tied lowest-risk passages. Define the tie-breaking unit and whether ties are over the full score vector (including exactly tied top scores) before scoring.
2. **Comparator definitions on four passages:** text and entropy comparators are defined historically for single-passage prompts only; the per-four-passage score (e.g., which passage text statistic chooses) and whether no-prefix vs C0 short is the "short" baseline are not fixed in the plan text.
3. **Oracle H and η:** define H as the best-achievable G over the four passages per question and its aggregate weighting before results; freeze before unblinding.
4. **Identity digest:** specify canonical row key (entity, question, article/condition, model revision, draw, cap) and hash algorithm; digest must fail on same-label row swaps.
5. **Score sign and scaling:** failure = 1, larger score = higher risk already stated; confirm transformations (standardizer + sign) from the frozen probe artifact and write them into the spec.
6. **Prompt identity:** freeze the exact short prompt template and the four screened C2 prefixes per entity; cap-dependent prefix reuse is a failure condition.
7. **Grading rubric:** visible answer examples and ambiguous/refusal policy are not frozen yet; archived smoke had 6 ambiguous, 1 truncated, 3 strict-vs-primary disagreements in 64 slots.
8. **Capacity:** two independent blinded graders and adjudicator are not identified; an independent custodian outside this filesystem does not exist; a second agent in the same workspace cannot supply that boundary.
9. **Fresh candidate pool:** 2,470 residual clean rows are not shown to be eligible; 581 alias strings cross partitions; 971/1,000 calibration articles also appear in test (article-level dependence). Custodian must freeze a pool of ≥4 distinct screened unused articles per entity without cross-entity reuse.

## 4. Conditional cost table (illustrative only; no budget assumed)

Planning identity: GPU-hours = Σ device-seconds across cells × 1.25 contingency; device-seconds must be measured by the 8-entity smoke run first (tokenization, memory, retries, storage, grading). Only archived timing available as a recorded anchor: Mistral fp16 ≈ 4.18 s per C2 generation on a T4 (RECORDED_ONLY from config comment; Qwen unmeasured here).

| Scenario | Slots | Device-seconds if every slot cost the archived C2 anchor (4.18 s) | GPU-hours × 1.25 | Condition |
|---|---|---|---|---|
| 8-entity smoke, one cap, both backbones | 8×2×5 = 80 | 334 s | 0.12 | DERIVED anchor; must be measured |
| 8-entity smoke, two caps, both backbones | 160 | 669 s | 0.23 | DERIVED; cap 128 cost unknown |
| 64-entity pilot, one cap | 640 | 2,675 s | 0.93 | DERIVED; ignores prefill/length variance |
| 64-entity pilot, two caps | 1,280 | 5,350 s | 1.86 | DERIVED; upper bound only if 4.18 s holds for all prompts |
| With separate smoke entities | 1,440 | 6,019 s | 2.09 | DERIVED; real estimate needs smoke timing |

These are arithmetic illustrations from one recorded timing, not a budget; they do not establish any cost claim or authorize GPU spend. Human grading burden (2,560 ratings plus adjudication) and wall-clock capacity are unmeasured.

## 5. What must happen before the 8-entity smoke

- A separate execution authorization for model calls and a GPU session; none is granted by this handoff.
- An independent custodian who freezes the candidate pool (8 smoke entities, separate from the 64-entity pilot pool): four distinct screened unused articles per entity, seeds/order/rejection reasons/hashes recorded before generation; alias/transitive conflict resolution; no article reuse across entities.
- Pinned model snapshot records (requested and resolved commits for both backbones) and frozen scoring configuration (wrapper, position, NF4, SDPA, left padding, greedy, caps 24/128, EOS/stop).
- Frozen rubric, two identified blinded graders and an adjudicator; sealed-key digest specification; definitions of G/H/η and comparator choices above.
- Smoke timing measured for tokenization, memory, retries, storage and grading, with retry rules and terminal-record ledger fixed.

## 6. What must happen before the 64-entity pilot

- The 8-entity smoke completed and timed; every deviation documented; if smoke informed any design choice, the smoke entities stay separate.
- Pre-generation attrition verified with ≥4 qualifying passages per entity under a frozen reserve order (or stop and specify a dependence-aware revision).
- Custodian-signed split with no entity/article reuse and a recorded identity digest; both backbones and both caps assigned on the same entities.
- Human grading chain in place (rubric, blinding, partial human audit rules, adjudication, missing/refusal handling); automated grades remain separate.
- Precision plan declared before seeing outcomes (W and G targets, variance allowances, attrition); expansion decision rules per §7 with no automatic launch.
