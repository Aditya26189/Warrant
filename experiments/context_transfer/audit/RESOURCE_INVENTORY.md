# Resource Inventory (`experiments/context_transfer`)

Audit date: 2026-12-14  
Host platform: Windows 11/10 local CPU workstation

## 1. Local Compute and Python Environment

| Resource | Status | Verified Details |
|---|---|---|
| OS & Shell | Available | Windows, PowerShell 5.1 |
| Python | Available | `3.12.10` |
| PyTorch / CUDA | **CPU only** | `torch 2.9.1+cpu`, `torch.cuda.is_available() == False`; `nvidia-smi` absent; GPU adapter reports `AMD Radeon(TM) Graphics` only |
| Core scientific packages | Available | `scipy 1.16.3`, `scikit-learn 1.7.2`, `matplotlib 3.10.8`, `datasets`, `transformers`, `tokenizers`, `kaggle 2.2.5`, `kagglesdk 0.1.38` |
| Dev/lint/test tools | Available | `pytest`, `ruff 0.16.6`, `git` |
| LaTeX / CLI helpers | Absent locally | `pdflatex`, `runpodctl`, `gh` not installed on local PATH |

## 2. Offline Cached Datasets and Model Files

| Asset | Local Path / State | Verified Details |
|---|---|---|
| `mandarjoshi/trivia_qa` (`rc.nocontext`) | **Full dataset cached locally** | `~/.cache/huggingface/datasets/mandarjoshi___trivia_qa/rc.nocontext/0.0.0/0f7faf33a3908546c6fd5b73a660e0f8ff173c2f`; `train=138,384`, `validation=17,944`, `test=17,210` |
| `Qwen/Qwen2.5-7B-Instruct` tokenizer & config | **Tokenizer & config cached; weights NOT cached** | Snapshot `a09a35458c702b33eeacc393d103063234e8bc28`; `tokenizer.json`, `vocab.json`, `merges.txt`, `tokenizer_config.json`, `config.json` present (`28` layers, `hidden_size=3584`, `vocab_size=152064` / `151665`); zero `.safetensors` shards on disk |
| Other HF dataset caches | Present in `~/.cache/huggingface/datasets/` | `tatsu-lab___alpaca`, `trivia_qa` |
| Repo evalsets (`evalsets/`) | Committed JSONs | `triviaqa-600.json` (2,400 items), `triviaqa-2400-t960.json` (same 2,400 QIDs resplit), `canary-20-triviaqa.json` (20 items subset of `triviaqa-600`) |
| Historical activation caches (`.npz`) | Absent locally | Gitignored (`results/cache-*.npz`) and not present on local disk |

## 3. Remote Compute & Credentials Audit

| Resource | Status | Notes |
|---|---|---|
| Kaggle API (`aditya26189`) | Authenticated locally (`KAGGLE_USERNAME` & `KAGGLE_API_TOKEN` in env) | `kaggle 2.2.5` lists private kernels (`aditya26189/...`); existing repo `kaggle/kernel-metadata.json` targets legacy `aditya103856/controlplane-extract`. Live T4x2 quota / internet / session authorization for new `experiments/context_transfer` runs requires user confirmation or safe kernel check before execution. |
| Runpod / Cloud GPU | Not configured | No `.runpod` directory, no `runpodctl`, no `RUNPOD_*` env vars |
| Hugging Face Hub token | Not set | `HF_TOKEN` not present in env (`Qwen2.5-7B-Instruct` is public Apache-2.0, un-gated, while gated models such as `Llama-3.1-8B-Instruct` would require explicit HF token + access approval) |
| Paid LLM / API judge credits | None configured | No `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or `ADAPTION_*` env vars |

## 4. Expected Resource Requirements (from Historical T4x2 Benchmarks)

- Round 1 extraction on Tesla T4x2 (`n=3,000` short-context TriviaQA items, NF4 `Qwen2.5-7B-Instruct`): `8,386s` (`~2h 20m` at `~2.56s` median generation + `~0.35s` prefill per response).
- Adding C2 (`~1,024`-token prefix) increases prefill sequence length ~6x–10x vs C0 (`max_padded_length=192` in Round 1), so smoke testing 32 paired items on actual target GPU is required before budgeting 2,800 (Tier A) or 4,200–6,200 (Tier B) generation slots.
