# Context-Transfer Experiment Status

Branch: `exp/context-transfer-research` (branched from clean `main` at `eda84ee`)  
Last updated: 2026-12-15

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
| **Gate G5** | Reconciled GPU compute budget & Kaggle verification | **PASS (`AUTH + QUOTA OK`)** | `COMPUTE_BUDGET.md`: `2.10 h` spent; remaining core (`3,200` slots + entropy, no VC) = `7.40 h` (`~7.50 h` incl. init, `15.0` T4 device-h: `cal 2.81 h` + `test 4.69 h` across `2` chunks) + optional `test_instr_ctrl` (`~4.69 h`). Live `kaggle quota`: `27.90 h / 30.00 h` remaining (`refreshAt 2026-12-19T00:00:00Z`). Ready to push independent `calibration` after clean pre-dispatch commit. |
