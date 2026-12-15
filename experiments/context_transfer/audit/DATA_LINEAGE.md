# Data Lineage (`experiments/context_transfer`)

Audit date: 2026-12-14  
Source cache verified: `mandarjoshi/trivia_qa` configuration `rc.nocontext`  
Local cache path: `~/.cache/huggingface/datasets/mandarjoshi___trivia_qa/rc.nocontext/0.0.0/0f7faf33a3908546c6fd5b73a660e0f8ff173c2f`

## 1. Upstream Dataset Inventory (`mandarjoshi/trivia_qa`, `rc.nocontext`)

| Split | Raw Rows | Rows With Non-Empty Answer Aliases | Suitability |
|---|---:|---:|---|
| `train` | 138,384 | 138,384 | Usable public labels/aliases (separate split from `validation`; `76,349` unique normalized questions, `31` overlap `R1 | R2`) |
| `validation` | 17,944 | 17,944 | Primary source matching historical `R1` & `R2` domain (`9,961` unique `round1`-normalized questions; `5,302` remain untouched after excluding `R1 | R2` under QID + both normalizers) |
| `test` | 17,210 | **0** (`<unk>`, `aliases=[]`) | **Excluded**: public ground-truth answers are withheld |

> Note on license metadata: `dataset_info.json` in the local Hugging Face cache leaves `"license": ""`. Upstream TriviaQA (Joshi et al., ACL 2017) is distributed under Apache-2.0. License/provenance verification will be recorded alongside the frozen manifest.

## 2. Historical Exposure Reconstruction (`R1` and `R2`)

### 2.1 Round 1 (`round1/results/`)
- Source: `mandarjoshi/trivia_qa` (`rc.nocontext`, `validation`), deduplicated across all 17,944 rows using `round1/src/data.py::normalize_question` (`lower().translate(str.maketrans("", "", string.punctuation))`, whitespace collapsed) -> `9,961` unique questions (`7,983` duplicates dropped).
- Sampling: `np.random.RandomState(1729).permutation(9961)[:3000]` -> `3,000` questions (`1800` train / `600` val / `600` test).
- **Epistemic provenance status**: `round1/results/` stores summary integers (`rows_loaded=17944`, `duplicates_dropped=7983`, `n_final=3000`, `seed=1729`) in `data_stats.json` / `extract_meta.json`, NOT the explicit list of 3,000 `question_id` strings. Replay exclusion matches those historical row/duplicate totals and `round1/src/data.py` code exactly, assuming unchanged HF `mandarjoshi/trivia_qa` `validation` row order since Aug 2026; it is therefore an algorithmic replay rather than committed per-ID proof. By contrast, Round 2 (`triviaqa-600.json`, `triviaqa-2400-t960.json`, `canary-20-triviaqa.json`) commits every `question_id` verbatim.

### 2.2 Round 2 (`evalsets/triviaqa-600.json`, `triviaqa-2400-t960.json`, `canary-20-triviaqa.json`)
- `evalsets/triviaqa-600.json`: `2,400` unique questions (`1200` train / `600` val / `600` test), sampled via `controlplane/extract/triviaqa.py::load_triviaqa` (`normalise_question` using NFKC + `casefold()` + `re.sub(r"[^\w\s]", " ", ...)`).
- `evalsets/triviaqa-2400-t960.json`: Exact same `2,400` QIDs as `triviaqa-600.json` resplit into `960/480/960`.
- `evalsets/canary-20-triviaqa.json`: `20` items strictly inside `triviaqa-600.json` (`len(canary - triviaqa-600) == 0`).
- `triviaqa-longctx-600` (`results/transfer-T1-*.json`): Same `600` `test` QIDs as `triviaqa-600.json`.

### 2.3 Overlap and Residual Clean Pool (Verified Offline)
- `|R1|` = `3,000` unique QIDs & normalized strings
- `|R2|` = `2,400` unique QIDs & normalized strings
- `|R1 ∩ R2|` = `742` overlapping items
- `|R1 ∪ R2|` = **`4,658`** unique historical questions excluded unconditionally
- Residual unused `validation` pool after excluding any row matching `R1 ∪ R2` by `question_id`, `round1` `normalize_question`, or `controlplane` `normalise_question` (and deduplicating by both normalizers): **`5,302` clean unique questions**.

## 3. Clean Partitioning Capacity vs Protocol Budgets

- Preferred Tier B budget (plus smoke and planning pilots):
  - `train`: `800`
  - `dev`: `200`
  - `calibration`: `600`
  - `test`: `1,000`
  - `smoke pilot`: `32`
  - `planning pilot`: `200` (provisional `128–200`)
  - **Total required**: `2,832` unique questions
- Residual `5,302` clean `validation` questions comfortably cover the entire `2,832` design (`2,470` remaining unused in `validation` as unexposed reserve for potential confirmation extension), while still leaving `76,318` non-overlapping `train` questions unused.
- Before locking final partitions (`Phase 9`), Stage 1/2 dataset preparation must additionally check:
  - Fuzzy / near-duplicate question text matching across splits.
  - Shared reference-answer entities and templated question families (grouped together in one split if clustered).
  - Pretraining exposure disclaimer: excluding `R1 ∪ R2` removes *experimental/split leakage* only; it does not imply absence of TriviaQA in Qwen2.5 pretraining corpora.
