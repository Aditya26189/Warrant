# Draft Responsible NLP Research Checklist (ARR / ACL 2027)

*Prepared for researcher verification before completing the OpenReview ARR submission form (mandatory within 48 hours of the January 4, 2027 submission deadline).*

---

## Section A: Potential Risks & Limitations
- **A1. Did you discuss limitations of your work?**  
  **Yes** (mandatory uncounted `Limitations` section in `paper/main.tex`, Page 8). Explicitly discloses all 9 scope constraints: single dataset (`TriviaQA`), two 7B checkpoints, shared entity-cluster test items, tokenizer-matched contiguous context prefixes rather than byte-identical strings, model-specific chat templates and hardware precision (`bfloat16` Qwen vs. Turing-validated `float16` compute in Mistral), greedy decoding & NF4 quantization, imperfect automated alias grading + verbosity truncation + single-item `32/439` FPR fragility, bundled `C2` intervention (length/topic/prefix without `C3`/`C4` controls), and residual non-IID dependence risk between entity clusters.
- **A2. Did you discuss potential risks, misuse, or societal consequences?**  
  **Yes** (`Ethics Statement`, Page 8). Highlights operational deployment risk: relying on global AUROC or transferred short-context thresholds under context shifts can silently halve error recall (`Qwen`) or exceed false-alarm budgets (`Mistral`). Uses strictly public non-PII benchmarks.

## Section B: Scientific Artifacts Used & Created
- **B1. Did you cite creators of artifacts used and document licenses?**  
  **Yes**. Cites `TriviaQA` (Joshi et al., 2017; Apache-2.0 validation benchmark), `WikiText-103-raw-v1` (CC-BY-SA-3.0), `Qwen/Qwen2.5-7B-Instruct` (Apache-2.0), and `mistralai/Mistral-7B-Instruct-v0.3` (Apache-2.0). Intended research use matches academic evaluation licensing.
- **B2. Did you document personally identifying info (PII) / offensive content & new artifact access?**  
  **Yes / N/A for PII**. TriviaQA and WikiText prefixes are public encyclopedic/trivia corpora; zero human subjects, crowdworkers, or private customer data are present. Code and anonymous reproduction manifests accompany the supplement.

## Section C: Computational Experiments & Statistics
- **C1. Model sizes, compute infrastructure, budget, and software environment documented?**  
  **Yes** (`Section 4`, `REPRODUCIBILITY_MANIFEST.md`). Both 7B checkpoints (`~4.15 GB` NF4 peak model weight allocation, `5.08–6.31 GB` total allocated VRAM), `2x Tesla T4` GPU hardware, exact executed slot counts (`6,664` Qwen = `14.98h` session hours; `4,296` Mistral = `3.97h` session hours; `0` failures), pinned revisions, and software stack (`torch`, `transformers`, `bitsandbytes`, `scikit-learn`) are documented.
- **C2. Experimental setup, hyperparameters, statistical tests, error bars, and multiple comparisons disclosed?**  
  **Yes**. Exact `L2` logistic grid selection on held-out source `dev` (`L26 C=1e-4` Qwen, `L19 C=1e-4` Mistral; sensitivity `L23`, `L29`), NP calibration (`B=0.05, delta=0.05`), `5,000` paired cluster bootstrap CIs, Holm-Bonferroni family in Qwen (`alpha_FW = 0.05`), explicit separation of single confirmatory `C3_rep` (`p=0.00020`) vs. secondary endpoints in Mistral, and single-item binomial fragility are reported.

## Section D: Human Subjects & Annotation (Adjudication)
- **D1. Status of human annotations / audits:**  
  - Prior stratified grading audits (`150`-item stratified audits on Qwen and Mistral) were AI-conducted via a blinded pipeline inspection workflow rather than independent human annotators (`disclosed explicitly as AI-conducted in Limitations, Appendix A, and CLAIMS_AND_ARITHMETIC_AUDIT.md`).
  - **Pending Researcher / Human Action**: A `120`-item strictly blinded operational human adjudication sheet (`supplement/blind_operational_adjudication_sheet.{md,csv}`) covering all `35` Mistral `C2` FPs + `35` flagged TPs + `50` controls awaits independent human adjudication prior to finalizing archival claims.

## Section E: Use of AI Assistants
- **E1. Did you use AI assistants in coding, writing, or ideation, and disclose their scope?**  
  **Yes** (`AI Assistance Disclosure` in `paper/main.tex` Page 9 and `AI_ASSISTANCE_DISCLOSURE.md`). Fully disclosed per ACL Publication Ethics policy: LLM engineering assistant contributed across research framing and literature synthesis, experimental methodology refinement, pipeline implementation and orchestration, statistical/bootstrap and paired DeLong analyses, AI-conducted blinded grading audits, figure plotting, and LaTeX drafting/editing, while all locks, citations, numerical verification, and final claims remain under human researcher review and responsibility.
