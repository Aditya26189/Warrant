# Verified Literature Audit (`experiments/context_transfer`)

Audit date: 2026-12-14  
Verification policy: Every citation, author list, venue/identifier, and method/experiment description below was checked via web search in this session. Details not directly confirmed from retrieved sources (e.g., unretrieved full PDF appendix tables) are explicitly marked rather than inferred.

## 1. Core Pre-Generation Probing & Internal Truthfulness Work

### 1.1 Moreno Cencerrado et al. (2025/2026) — `arXiv:2509.10625`
- **Title**: *No Answer Needed: Predicting LLM Answer Accuracy from Question-Only Linear Probes*
- **Authors**: Iván Vicente Moreno Cencerrado, Arnau Padrés Masdemont, Anton Gonzalvez Hawthorne, David Demitri Africa, Lorenzo Pacchiardi
- **Source & Status**: arXiv:2509.10625; associated presentation at ICLR 2026 Workshop (*Principled Design for Trustworthy AI*); preprint / under review.
- **Methods & Experiments Retrieved**: Extracts residual-stream activations after reading the question (specifically at the last prompt token before any generation begins) across multiple open-weight model families (`Qwen`, `Llama`, `Mistral`, `Gemma`; 7B to 70B parameters). Fits linear probes (difference-of-means / logistic regression) to define an "in-advance correctness direction" across intermediate layers, evaluating in-distribution and OOD on factual QA datasets (`TriviaQA`, `PopQA`, `SimpleQA`, `Natural Questions` variants) and mathematical reasoning (`GSM8K`). Compares via AUROC against verbalized confidence and black-box baselines; examines correlation with explicit `"I don't know"` abstention. Predictive power saturates in intermediate layers and degrades on multi-step math reasoning.
- **Limitations / Gap vs Warrant**: Evaluates static cross-question correctness only; does not test context perturbations holding each question fixed, does not generate paired fresh answers under injected context, does not evaluate frozen NP operating-point thresholds (`FPR`), and does not measure within-question transition concordance (`G01` vs `G10`).

### 1.2 Paganelli, Civelli, Bernardelle, & Demartini (2026) — `arXiv:2610.06216`
- **Title**: *Cross-lingual Calibration of Pre-Generation Success Probes for Multilingual LLM Routing*
- **Authors**: Andrea Paganelli, Stefano Civelli, Pietro Bernardelle, Gianluca Demartini
- **Source & Status**: arXiv:2610.06216 (October 2026 preprint; exact peer-review status unconfirmed).
- **Methods & Experiments Retrieved**: Extracts layer-wise pre-generation activations post-prompt for binary answer success prediction on 3,000 translated `MATH` problems across 10 languages and 8 open-weight model configurations, testing English-trained probes vs pooled multilingual supervision for cost-aware model routing. Reports discrimination (ranking), calibration degradation post-transfer, and routed success vs modeled cost savings.
- **Limitations / Gap vs Warrant**: Domain is cross-lingual `MATH` model routing (question language changes across models rather than context injection under an unchanged English QA query and unchanged model); does not analyze fixed NP FPR budgets, correctness-transition concordance, or four-group FPR/recall decompositions.

### 1.3 Mrykhin & Malykh (2026) — `arXiv:2608.08024`
- **Title**: *Prompt Embedding Probes (PEP): Hallucination Detection in LLMs from Hidden States*
- **Authors**: Zakhar Mrykhin, Valentin Malykh
- **Source & Status**: arXiv:2608.08024 (August 8, 2026 preprint).
- **Methods & Experiments Retrieved**: Evaluates parameter-efficient prompt-based hidden-state probes keeping the LLM backbone frozen across both post-generation and pre-generation ("to-be-generated") settings for hallucination detection.
- **Limitations / Gap vs Warrant**: Focuses on probe parameterization architecture rather than operating-point transfer, NP guarantees, or paired context perturbations.

### 1.4 Orgad, Toker, Gekhman, Reichart, Szpektor, Kotek, & Belinkov (2025) — `ICLR 2025`
- **Title**: *LLMs Know More Than They Show: On the Intrinsic Representation of LLM Hallucinations*
- **Authors**: Hadas Orgad, Michael Toker, Zorik Gekhman, Roi Reichart, Idan Szpektor, Hadas Kotek, Yonatan Belinkov
- **Source & Status**: ICLR 2025 (`arXiv:2410.02707`; OpenReview `KRnsX5Em3W`).
- **Methods & Experiments Retrieved**: Applies linear probing classifiers on hidden states (`TriviaQA`, `Natural Questions`, `HotpotQA`) focused on exact answer token spans during/around generation. Shows truthfulness signals concentrate on exact answer tokens, detectors fail to generalize across distinct skills/datasets, and internal activations can encode true answers even when greedy/sampled decoding hallucinates.
- **Limitations / Gap vs Warrant**: Focuses primarily on answer-token states and knowledge-behavior gap across datasets rather than purely pre-generation prompt pooling under fixed-question context perturbations or NP operating-point calibration.

### 1.5 Slobodkin, Goldman, Caciularu, Dagan, & Ravfogel (2023) — `EMNLP 2023`
- **Title**: *The Curious Case of Hallucinatory (Un)answerability: Finding Truths in the Hidden States of Over-Confident Large Language Models*
- **Authors**: Aviv Slobodkin, Omer Goldman, Avi Caciularu, Ido Dagan, Shauli Ravfogel
- **Source & Status**: EMNLP 2023 (`2023.emnlp-main.220`, pp. 3607–3625).
- **Methods & Experiments Retrieved**: Probes unanswerable query representations (including first-decoded-token hidden states) to show internal awareness of unanswerability even when outputs are overconfident hallucinations.

### 1.6 Foundational Pre-Gen & Truthfulness Linear Probe Papers
- **Kadavath et al. (2022)** (`arXiv:2207.05221`, *Language Models (Mostly) Know What They Know*): Introduces $P(\text{True})$ and $P(\text{IK})$ via prompting/finetuning; finds $P(\text{IK})$ increases with helpful hints/context and struggles with OOD calibration.
- **Azaria & Mitchell (2023)** (`2023.findings-emnlp.68`, *The Internal State of an LLM Knows When It's Lying*): Trains classifiers on hidden layer activations of statement prompts to predict truthfulness.
- **Marks & Tegmark (2024)** (COLM 2024, `arXiv:2310.06824`, *The Geometry of Truth: Emergent Linear Structure in Large Language Model Representations of True/False Datasets*): Shows emergent linear truth directions via difference-in-means probes and causal steering on curated true/false statements.

## 2. Operating-Point Failure, Context Perturbations & Confidence Evaluation

### 2.1 Shire & Kim (2026) — `arXiv:2611.19216` (Closest Operating-Point Sibling)
- **Title**: *Operating-Point Failure of Frozen Guardrail Probes Under Backbone Updates*
- **Authors**: Yusuf Khalid Shire, Sang-Chul Kim (Kookmin University)
- **Source & Status**: arXiv:2611.19216 (submitted November 14, 2026; preprint).
- **Methods & Experiments Retrieved**: Tracks linear guardrail/prompt-injection activation probes with frozen thresholds (targeting ~1% FPR) across 18 cells / 16 open-weight LLM backbone updates (evaluating on guardrail benchmarks including `SPML`, `Qualifire`, `deepset`, `Alpaca`, `OpenAssistant`, `TensorTrust`, `BIPIA`, `NotInject`, `PIDS-Bench`). Finds AUROC changes `<= 0.0058` across updates while actual FPR surges (e.g., `1.01% -> 15.12%`), escaping standard staleness checks. Proposes a two-moment score model and unlabeled benign-prompt threshold resets (also testing 1% poisoning vulnerability).
- **Critical Distinction vs Warrant**:
  1. **Domain & Static Labels**: Guardrail labels `y` (harmful vs benign input prompt) are **fixed properties of the prompt**, independent of model generation. In Warrant's QA correctness setting, `y` is a property of the **newly generated answer under the shifted context**, creating genuine four-way correctness transitions (`G00`, `G01`, `G10`, `G11`).
  2. **Source of Shift**: `2611.19216` varies **backbone weights** (fine-tuning/preference updates) on an unchanged prompt, whereas Warrant holds both **model weights and probe weights fixed** and perturbs **input context**.
  3. **Analytical & Statistical Tools**: `2611.19216` does not use NP order-statistic calibration `(B, delta)`, does not have label-flip groups (`G01`/`G10`), cannot define within-question correctness transition concordance, and does not decompose FPR/recall changes into within-group drift vs label-composition transitions. (Moreover, unlabeled "benign" reset assumes negative-class stationarity—which fails when `G10` / `G01` transitions alter the negative class!)

### 2.2 Xia, Ulmer, Blevins, Liu, Schütze, & Roth (2026) — `2026.uncertainlp-main.15` (`arXiv:2601.08064`)
- **Title**: *Calibration Is Not Enough: Evaluating Confidence Estimation Under Language Variations*
- **Authors**: Yuxi Xia, Dennis Ulmer, Terra Blevins, Yihong Liu, Hinrich Schütze, Benjamin Roth
- **Source & Status**: Third Workshop on Uncertainty-Aware NLP (UncertaiNLP 2026, EMNLP 2026, pp. 245–274).
- **Methods & Experiments Retrieved**: Evaluates **five post-hoc / behavioral confidence estimators**—length-normalized token probability (`Prob`), Platt Scaling (`PS`), Verbalized Confidence (`VC`), `P(True)`, and an auxiliary text classifier (`Calib-1-Focal`)—on `SciQ` and `PopQA` across instruction-tuned models up to 72B (`Qwen`, `Llama`, etc.). Introduces three evaluation criteria: **Robustness** (stability across paraphrased prompts), **Stability** (consistency across semantically equivalent answers), and **Sensitivity** (confidence drop/change when comparing semantically different answers). Finds estimators have high robustness/stability but weak sensitivity.
- **Critical Distinction vs Warrant**: Evaluates *post-generation* behavioral/logit confidence estimators (no pre-generation hidden-state probing), measures Sensitivity across semantically different generated answer strings rather than fixed-question pre-generation internal probe trajectories paired with context shifts, and does not evaluate frozen NP operational FPR control or exact FPR/recall accounting.

### 2.3 Kim & Kang (2026) — `arXiv:2605.27752`
- **Title**: *Asking Is Not Enough / Same Answer, Different Confidence: Protocol Sensitivity in LLM Confidence Calibration*
- **Authors**: Hankyeol Kim, Pilsung Kang (note: arXiv listing titles evolved between May and October 2026; exact version diff on OpenReview/arXiv noted).
- **Source & Status**: arXiv:2605.27752 (May 26, 2026; updated October 2026).
- **Methods & Experiments Retrieved**: Compares token-probability confidence vs verbalized confidence across four QA datasets and 7B–8B models (plus larger Qwen2.5 checks). Demonstrates that varying target answer selection, probability readout position, conditioning context framing, and ECE estimators reverses which confidence signal appears better calibrated; shows verbalized confidence often tracks surface answer plausibility rather than correctness.
- **Critical Distinction vs Warrant**: Does not probe internal hidden activations, evaluate NP error budgets, or track paired context-induced correctness flips.

### 2.4 Khanmohammadi et al. (2025) — `2025.emnlp-main.530` (CCPS)
- **Title**: *Calibrating LLM Confidence by Probing Perturbed Representation Stability*
- **Authors**: Reza Khanmohammadi, Erfan Miahi, Mehrsa Mardikoraem, Simerjot Kaur, Ivan Brugere, Charese H. Smiley, Kundan S. Thind, Mohammad M. Ghassemi
- **Source & Status**: EMNLP 2025, pp. 10448–10514.
- **Methods & Experiments Retrieved**: Extracts final-layer hidden states **of generated tokens**, applies **adversarial perturbations directly to hidden representations**, and feeds stability features through 1D CNN + MLP classifiers on `MMLU` / `MMLU-Pro` (`8B–32B` Llama, Qwen, Mistral) to improve confidence calibration.
- **Critical Distinction vs Warrant**: Operates **post-generation** on **synthetic adversarial hidden-state perturbations** (not pre-generation linear probes under natural input-context augmentation), and optimizes overall ECE rather than operating-point FPR or paired correctness tracking.

### 2.5 Wen, Howe, & Wang (2024) — `2024.findings-emnlp.197`
- **Title**: *Characterizing LLM Abstention Behavior in Science QA with Context Perturbations*
- **Authors**: Bingbing Wen, Bill Howe, Lucy Lu Wang
- **Source & Status**: Findings of EMNLP 2024, pp. 3437–3450.
- **Methods & Experiments Retrieved**: Evaluates black-box LLM abstention (`"I don't know"`) across `SQuAD2`, `PubMedQA`, `BioASQ`, `QASPER` under *Given Context*, *No Context*, *Random Context*, and *Noisy Context* across six models (`Llama 2`, `Vicuna`, `Flan-T5`, `Mistral`, `GPT-3.5`, `GPT-4o`). Finds persistent inability to abstain appropriately under noisy/corrupted contexts.
- **Critical Distinction vs Warrant**: Measures behavioral generation-time abstention only; uses no internal probes, no global vs within-question discrimination separation, and no statistical operating-point guarantees.

### 2.6 Selective Prediction & Statistical Calibration Foundations
- **Kamath, Jia, & Liang (ACL 2020, `2020.acl-main.503`, pp. 5684–5696)**: *Selective Question Answering under Domain Shift* — shows QA softmax max-probabilities are overconfident OOD and trains an auxiliary calibrator using OOD examples to maintain selective accuracy-coverage tradeoffs; predates LLM internal probing and paired context interventions.
- **Tong, Feng, & Li (Science Advances 2018, `10.1126/sciadv.aao1659`)**: *Neyman–Pearson classification algorithms and NP receiver operating characteristics* — proves exact finite-sample Type-I error control ($P(\text{FPR} > B) \le \delta$) via order-statistic rank selection on independent negative calibration scores.
- **Duan et al. (ACL 2024)** (*Shifting Attention to Relevance*) & **Liang et al. (`arXiv:2611.15735`, Nov 2026)** (*Where Is Uncertainty Observed?*): Study token-relevance weighting and mechanistic locations of post/mid-generation uncertainty; do not investigate pre-generation probe shift or paired FPR decomposition under context perturbations.

## 3. Target Venue Check (As of December 14, 2026)

- **NAACL 2027 Student Research Workshop (SRW)**: Direct OpenReview submission deadline **January 11, 2027** (archival and non-archival tracks; first author must be a current student — eligibility to be confirmed by researcher).
- **ACL 2027 (Kyoto, Japan, Aug 17–22, 2027)**: ARR cycle deadline **January 4, 2027** (and subsequent March 2027 commitment window); SRW timeline tracks ACL cycles.
- **EACL 2027 (Athens, Greece, Mar 9–14, 2027)**: Late-year SRW OpenReview dates (~Dec 16–23, 2026) are imminent/closing; unsuitable for full paired empirical completion without rushing.
- **Submission Ethics & AI Policies**: ACL/ARR policies mandate full Responsible NLP Checklist, non-authorship of AI tools, and transparent disclosure of AI assistance in writing/coding. Exact eligibility, anonymity, and page limits must be verified on the chosen venue portal prior to any submission.
