# Context-Transfer Experiment Status

Branch: `exp/context-transfer-research` (branched from clean `main` at `eda84ee`)  
Last updated: 2026-12-16

## Stage Progress & Execution Gates

| Phase / Gate | Description | Status | Verified Artifacts / Notes |
|---|---|---|---|
| Phase 0 | Read-only repo, historical evidence, data lineage & resource audit | **Complete** | `audit/*.md`. Core integrity verified: `92/92` claims + `25/25` frozen scores (`scripts/verify.py --no-activations`). |
| Phase 1 | Full literature audit & novelty gate | **Complete (GO)** | `LITERATURE.md`, `NOVELTY_MATRIX.md`, `CONTRIBUTION_DECISION.md`, `paper/references.bib`. |
| Phase 2–7 | Isolated pipeline, lineage, context banks & analysis library | **Complete** | `5,302` clean TriviaQA items (`4,658` historical excluded). |
| Phase 8a | 32-pair (64-slot) Kaggle GPU smoke execution | **PASS (`COMPLETE`)** | `aditya26189/warrant-context-transfer-smoke-extraction` (`64/64` completed, `0` failed, `983 s`). See `SMOKE_TEST_REPORT.md`. |
| Phase 8b | 200-pair planning pilot + source `train/dev` (`1,400` slots) | **Complete (Exploratory)** | `aditya26189/warrant-context-transfer-pilot-extraction` (`1,400/1,400` slots, `0` missing, `6,567 s`). Raw artifacts preserved under `raw_pre_repair/`. |
| **Gate G1** | Repaired grading, 100-item stratified audit & regenerated consistent pilot | **PASS** | `src/grading.py` (`A–F` taxonomy), re-graded `train/dev/pilot`, re-fitted `frozen_source_last_token.json` (`L26 C=1e-4`), regenerated `eval_pilot_last_token.json` and `PILOT_REPORT.md`. Disclosed `1/25` (`4%`) `C0` alias FN (`~0.9%` weighted). |
| **Gate G2** | Priority Zero power simulation audit & repaired precision analysis | **PASS** | `POWER_AUDIT.md`, repaired `src/power.py` (`sigma_for_auroc`, `pilot_anchored`, cluster ICC/bootstrap, tie-exact `_weighted_auroc_and_tpr`), `POWER_ANALYSIS.md`, `tests/test_power_boundaries.py`. |
| **Gate G3** | Expanded `wikitext-103` context bank (`1,600` cal+test) & instr-ctrl | **PASS** | `3,600` unique `~1,024`-tok CC-BY-SA-3.0 passages (`0` prior-title overlap, `0` cal/test shingle overlap, `0` alias leaks, MiniLM screened), plus `prompts_test_instr_ctrl.jsonl` (`2,000` records). Fixed JSONL `\x85`/`\u2028` `.splitlines()` bug across all readers. |
| **Gate G4** | Executable `PROTOCOL.md v0.3` / `v0.3.1` locked pre-calibration & pre-test | **PASS (`LOCKED v0.3.1`)** | `PROTOCOL.md` (`v0.3.1` CONFIRMATORY LOCKED), `DECISIONS.md` (`CT-011`, `CT-012`), corrected C3 exclusion (`H0: D >= +0.025`), verified C1 IUT + Holm-Bonferroni (`alpha_FW = 0.05`), `qb_5484` disposition, prespecified `L23` sensitivity fit (`frozen_source_last_token_L23.json`). Sealed `calibration`/`test` remain unexecuted. |
| **Gate G5** | Reconciled GPU compute budget & Kaggle verification | **PASS** | `COMPUTE_BUDGET.md`: `2.10 h` pilot+smoke; `cal 2.99h` + `test 4.79h` + `test_instr_ctrl 5.10h` -> total **`14.98h / 30.00h`** used (`15.02h` unspent). |
| **Calibration** | Private Kaggle `calibration` (`1,200` slots) + NP gate | **PASS (`COMPLETE`)** | `aditya26189/warrant-context-transfer-calibration`: `1,200/1,200`, `0` missing/fail, `2.99h`. Independent `C0` NP (`L26`): `CALIBRATED` (`n0=249`, `rank=243`, `thr=0.5627`). `C2` NP (`n0=212`, `thr=0.3358`). |
| **Held-Out Test** | Private Kaggle `test` (`2,000` slots in 2 chunks) | **COMPLETE** | `test-chunk1` (`1,000/1,000`, `2.38h`) + `test-chunk2` (`1,000/1,000`, `2.41h`), merged `2,000/2,000` (`829` clusters). Blinded `150`-item audit (`0/50` FPs; `1/25` `C2` plural FN); grading sensitivity stable. |
| **Instr Control** | Secondary `test_instr_ctrl` (`2,000` slots in 2 chunks) | **COMPLETE** | `test-instr-ctrl-chunk1` (`1,000/1,000`, `2.50h`) + `chunk2` (`1,000/1,000`, `2.60h`). Refusal paradox (`C2_ctrl` `215` vs `167`), probe `D=-0.0179`, entropy `within_d` dropped `0.596 -> 0.461`. |
| **Phase 17 Final** | Confirmatory analysis, L23/pooling, & publication package | **COMPLETE (`Class A`)** | `eval_test_last_token.json`: `C3` **REJECTED** (`D=-0.0082`, `p_adj=0.00060`, TOST `p=0.00180`); `C1` not rejected (`FPR 3.12%->1.60%`, `Rec -15.16 pp`); `within_d=0.4990`, `C=0.4788`. `reports/tables.md`, `fig1–fig8`, `arithmetic_verification.json` (`20/20 ok`), `FINAL_RESEARCH_REPORT.md`. |
| **Phase 18 Audit & Rep Prep** | Final claims/arithmetic audit, ARR PDF compile & Mistral prep | **PASS (`GO_WITH_SMOKE_GATE`)** | `CLAIMS_AND_ARITHMETIC_AUDIT.md`, `paper/main.tex` + `paper/main.pdf` (8-p main body compiled via `tectonic` + `acl.sty`), `experiments/context_transfer_mistral/` (`mistralai/Mistral-7B-Instruct-v0.3` verified open Apache-2.0, `15.02h` quota confirmed, pre-smoke locked). |
