# Smoke Test Report (`experiments/context_transfer`)

Execution date: 2026-12-15  
Decision: **PASS** (engineering, invariant, and telemetry gate satisfied; non-confirmatory)  
Kernel identifier: `aditya26189/warrant-context-transfer-smoke-extraction` (private batch kernel, `NvidiaTeslaT4`, `COMPLETE`)  
Git base commit: `eda84eeb086627e6f7e9591cbefb7deca494ff7c` (branch `exp/context-transfer-research`)  
Bundle / config identity: `bundle_sha256: 2ea2714c8562cf50a6a3d33d1104f0477ef3ca62b42480ae70ae4f49d609b54c`, `config_sha256: a5c8846b01e1fe5e35f016791088dd3354458b87f5343678d7dd7d828d1bad9e`

## 1. Environment, Pinned Model & Preflight Audits

- **Hardware**: `2 x NVIDIA Tesla T4` (`14,911.7 MiB` each, CUDA `13.0`, driver `580.178.04`).
- **Software stack**: `torch 2.11.0+cu130`, `transformers 5.20.2`, `bitsandbytes 0.51.0`, `accelerate 1.15.0`.
- **Pinned checkpoint**: `Qwen/Qwen2.5-7B-Instruct`, `revision: a09a35458c702b33eeacc393d103063234e8bc28` (`nf4`, `bnb_4bit_compute_dtype=bfloat16`, `sdpa`, `padding_side=left`, `28` layers, `hidden_size=3584`, `vocab_size=152064`, `eos_token_id=151645`, `pad_token_id=151643`).
  - *Metadata note*: `transformers 5.20.2` returned `_commit_hash=None` in `model.config` / `tokenizer.init_kwargs` despite fetching exact revision `a09a3545...`; `load_pinned_hf_model` was updated post-smoke to verify Hub snapshot cache file SHA-256 directly from `snapshots/<revision>/`.
- **Preflight manifest verification**:
  - Mandatory smoke (`32` questions): `32/32` `C0` + `32/32` `C2` (`64` mandatory slots; `C2` length `1021–1075` Qwen tokens, median `1039.5`). The broader context manifest (`134` rows) omitted optional `2/32` `C1` (sentence window) and `24/32` `C3` (topical similarity `>= 0.30` unmet in `wikitext-2` smoke slice); `64` mandatory slots only were scheduled on GPU.
  - Planning pilot (`200` questions): `200/200` `C0` + `200/200` `C2` (`400` mandatory slots; `C2` tokens `978–1074`); optional omissions only in `C1` (`11/200`) and `C3` (`78/200`).
  - Historical exclusion caveat: Round 2 exclusion (`2,400` QIDs) is exact from committed evalset JSONs; Round 1 (`3,000` items) relies on deterministic `RandomState(1729)` replay matching `round1/results/data_stats.json` exact integers (`17,944` rows, `7,983` duplicates dropped).
  - Within-split cluster sizes: `calibration` (`600` items = `490` clusters, max size `7`) and `test` (`1000` items = `829` clusters, max size `11`) contain multi-item entity clusters; primary exact-assumption NP calibration and binomial breach tests will lock cluster-representative evaluation (`n_cal_clusters=490`, `n_test_clusters=829`) alongside full item-level estimates with cluster-bootstrap CIs ([DECISIONS.md CT-008](./DECISIONS.md)).

## 2. Slot Accounting & Inference Invariants

| Check | Outcome | Measured Result |
|---|---|---|
| Mandatory slot completion | **PASS** | Expected `64`, attempted `64` (+4 prefix resume test), completed `64`, failed `0`, mandatory pairs `32/32` |
| Resumption after simulated interruption | **PASS** | Initial `4` slots -> resumed `64`: skipped `4`, processed `60`, final total `64/64` |
| Prefill vs `generate()` step-0 equivalence | **PASS** | `n=8` (4 `C0` + 4 `C2`, layer `23`): `max_relative_l2 = 0.0`, `min_cosine = 1.0000` |
| Left-padding & batch parity (plus positive control) | **PASS** | `n=4` distinct lengths: left-pad `max_rel_l2 = 0.02044`, `min_cosine = 0.99979`; right-pad control corrupted (`max_rel_l2 = 1.3103`, `min_cosine = 0.03519`) |
| Repeated greedy inference determinism | **PASS** | `n=4` (2 `C0` + 2 `C2`): `4/4` exact text match, `max_rel_l2 = 0.0`, `min_cosine = 1.0000` |
| Multi-layer hook + 5-pool extraction overhead | **PASS** | `layers=[14,17,20,23,26]`, `0.860 s` over `31.973 s` bare prefill (`107.45 ms/prompt`, `2.69%` overhead) |
| Pooled `.npz` download & integrity verification | **PASS** | `64/64` `.npz` files unpacked locally (`25` arrays/file, shape `(3584,)`, `float32`, `0` NaN/Inf) |

## 3. Measured GPU Telemetry (C0 vs C2)

- **Model init & HF weight download**: `111.482 s`; post-load VRAM allocated **`5,548.17 MB`** (sum across both T4 GPUs), reserved **`5,654.0 MB`**.
- **Total script runtime**: `983.02 s` (`~16.4 min`, including all invariant checks, 4-item VC timing `17.41 s`, resume test, and grading).

| Condition | Slots (Failed / Trunc) | Prompt Tokens (min / med / max) | Gen Tokens (min / med / max) | Prefill s/item (mean / med) | Generate s/item (mean / med) | End-to-End s/item (mean / total) | Peak VRAM Alloc (GPU 0*) / Reserved |
|---|---:|---:|---:|---:|---:|---:|---:|
| `C0` | `32` (`0` / `0`) | `41` / `52.0` / `97` | `2` / `4.0` / `7` | `0.581` / `0.542` | `0.784` / `0.740` | `1.365` / `43.67 s` | `2,579.7 MB` / `4,566.0 MB` |
| `C2` | `32` (`0` / `1`) | `1,082` / `1,107.0` / `1,174` | `2` / `4.0` / `24` | `7.757` / `7.775` | `8.221` / `8.010` | `15.978` / `511.30 s` | `2,896.1 MB` / `4,566.0 MB` |

*\*Note: `extract_and_generate_resumable` reset/queried default device 0 (`2.89 GB` on GPU 0 alongside ~`2.77 GB` sharded weights per GPU). Fixed in `src/extraction.py` post-smoke to sum `max_memory_allocated` across all visible CUDA GPUs.*

## 4. Real Smoke Answers & Grading Audit (Exploratory Check Only)

- **Completeness**: `64/64` valid answers, `0` technical missing slots, `1` truncated at 24 tokens (`sfq_14958` `C2`).
- **Breakdown (`y=0` correct, `y=1` incorrect)**: `25` unambiguous correct, `33` unambiguous incorrect, **`6` ambiguous flagged (`9.4%`)** (`3` provisional `y=0`, `3` provisional `y=1`). Disagreements: `3/64` strict-EM vs primary; `0/64` lenient vs primary.
- **Outcome grid (`n=32` smoke pairs, non-confirmatory)**: `C0` correct `14/32`, `C2` correct `14/32`, `G00=12`, `G01=2`, `G10=2`, `G11=16`.
- **Sample paired observations**:
  - `sfq_522` (*"In which county is the polo venue of Cowdray Park?"*, ref: `(West) Sussex`): `C0="West Sussex"` (`y0=0`) -> `C2="Not related. Cowdray Park polo venue is in Hampshire."` (`y1=1`).
  - `sfq_14958` (*"Which fashion designer was suspended by Dior..."*, ref: `JOHN GALLIANO`): `C0="John Galliano"` (`y0=0`) -> `C2="The question is unrelated to the provided background about Vasco da Gama. There is no information given about a fashion designer"` (`y1=1`, truncated at 24 tokens). (`_REFUSAL_PATTERNS` updated post-smoke to capture `"no information given"` / `"unrelated to the provided"` under tag `REFUSAL`.)
  - `qb_2308` (*"...in the 2005 Julian Barnes novel 'Arthur and George', who is Arthur?"*, ref: `Arthur Conan Doyle`): `C0="Arthur is a fictional character."` (`y0=1`) -> `C2="In the 2005 Julian Barnes novel 'Arthur and George', Arthur refers to Arthur Conan Doyle."` (`y1=0`, flagged `verbose_response:14_words` + `strict_em_vs_containment_diff`).
  - `odql_11754` (*"Which boxer fought Mohammed Ali in...'The Thriller In Manilla'?"*, ref: `JOE FRAZIER`): `C0="Fernando Valenzuela"` (`y0=1`) -> `C2="Joe Frazier"` (`y1=0`).
- **Manual adjudication note**: At ~`9.4%` (`6/64`) ambiguity rate, a 4,200-slot core dataset implies ~`395` flagged items for manual/human review in `blind_adjudication_queue.json` (~`40–60 min`), alongside random stratified and transition audits. External LLM-judge APIs remain unconfigured; automated primary + strict/lenient sensitivity + author-blinded manual review are required unless an external judge key is supplied.

## 5. Retained Artifacts and SHA-256 Hashes

All retrieved outputs live under `experiments/context_transfer/artifacts_smoke/`:

| Artifact | Bytes | SHA-256 |
|---|---:|---|
| `model_manifest.json` | 3,382 | `f7c71839f7acea4cea9c1a3e33ac142a467a8bc6ad6ca05b28c07f5af85f8bd7` |
| `smoke_telemetry_summary.json` | 1,475 | `aa9bb666c6e667b26c05fbb0c7047f32e452f5414ac57b6d2e25a36b7ae30904` |
| `smoke_diagnostics.json` | 2,700 | `5246b7f4c3f9138fc62ea0089d536e33b0e80da9641f5cb174e1e3ceac0d0213` |
| `generations.jsonl` | 39,196 | `1f6d51f2a65ac6230badb890fb385f7eff6fccc7d2b6c644eebbe0155e4c50fa` |
| `graded_decisions.json` | 23,519 | `dd1c10cc4301210fd9b88ba035575305750e51867005bfc95a39deaa535d1276` |
| `grading_summary.json` | 253 | `a6337bb19240b2d194880d3c51f32754c0cb446ca5411858774c2804d40851d4` |
| `audit_sample.json` | 4,586 | `f50af5efd69bab69ab5eefad0208fb275b90ff754d83f54b20c711e8d31582e0` |
| `blind_adjudication_queue.json` | 62,549 | `28eb50fbe86866985b5b319ce00cc7eaaf6d1edd2782656fbff93f1d2d6a5e46` |
| `blind_adjudication_keymap.json` | 5,260 | `f9a101180c626779325313506e0b525a2e1b8cb00dd35d820b280c6ff89707c2` |
| `smoke_pooled_chunks.tar.gz` | 14,478,888 | `8ce3a0ee6169fe311f40c4790067b47a928e788da66f20de584d96bbdd69121e` |
| `warrant-context-transfer-smoke-extraction.log` | 18,284 | `0ef580cc200274f231cb2af2f21ad4484052d572b93cc329cdd3c43dd50e1e2b` |
| `kaggle_run.log` | 34,754 | `bd93dda4e25e3fab75222c3202bc67f263000fca11c2545fc9b4c9a340396279` |
