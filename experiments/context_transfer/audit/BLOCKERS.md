# Blockers and Operational Constraints (`experiments/context_transfer`)

Audit date: 2026-12-14  
Branch: `exp/context-transfer-research`

## 1. Current Hard Blockers for Model Execution (Inference & Extraction)

1. **No local CUDA GPU**:
   - Workstation has CPU-only PyTorch (`2.9.1+cpu`, `torch.cuda.is_available() == False`) and AMD integrated graphics only (`nvidia-smi` absent).
   - Running `Qwen/Qwen2.5-7B-Instruct` extraction/generation for even a 32-pair smoke pilot on CPU is impractical (~minutes per single ~1,100-token forward/generation pass).
2. **No cached model weights (`*.safetensors`) on disk**:
   - Local cache for `Qwen/Qwen2.5-7B-Instruct` (`a09a35458c702b33eeacc393d103063234e8bc28`) contains tokenizer and `config.json` only. Downloading full BF16/FP16 weights (~15 GB) is required on the GPU execution host.
3. **Remote GPU Execution Authorization / Environment Verification Pending**:
   - Kaggle CLI (`kaggle 2.2.5`) is authenticated locally as `aditya26189`. However:
     - Repo's existing `kaggle/kernel-metadata.json` points to `aditya103856/controlplane-extract`.
     - New Kaggle kernel runs consume finite weekly GPU quota on the user's account and require internet enabled to download Hugging Face weights (or a private Kaggle model/dataset upload).
     - Explicit confirmation / quota availability on `aditya26189` Kaggle GPU (or alternative authorized GPU host) must be verified before dispatching remote GPU runs.
4. **External Paid Judge / API Credits Unavailable**:
   - No `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or `ADAPTION_*` env vars are configured. Ambiguous-label audit will initially rely on strict/lenient deterministic rules, open diagnostics, and clearly disclosed author/heuristic adjudication unless an authorized external judge key or free model is supplied.
5. **Local LaTeX Compiler Absent (`pdflatex` not found)**:
   - Manuscript/camera-ready PDF compilation cannot run locally until TeX Live / MiKTeX is available (Overleaf or CI LaTeX can compile generated `.tex`/figures).

## 2. Work Unblocked Immediately (CPU + Web Search)

- **Phase 1**: Full-paper literature verification, novelty matrix, contribution decision, verified BibTeX (`LITERATURE.md`, `NOVELTY_MATRIX.md`, `CONTRIBUTION_DECISION.md`, `paper/references.bib`).
- **Phase 2–4 (CPU)**: Dataset deduplication, historical-ID exclusion, near-duplicate/entity clustering checks, immutable `Qwen2.5-7B-Instruct` tokenizer length measurements, neutral & matched-topic context-bank construction + literal/semantic answer leakage checks, deterministic partition freezing (pilot + dev/cal/train manifests, keeping final-test locked until Phase 9).
- **Phase 5–14 & 16 (CPU)**: Full statistical, probe, calibration, H1/transition/decomposition/projection/recalibration/reproducibility library code + extensive unit tests and adversarial synthetic fixture verification (`pytest`, `ruff`).
