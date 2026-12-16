# Generative AI Assistance Disclosure Record (ACL / ARR Question E1)

Consistent with the **ACL Policy on Publication Ethics** and **ARR Responsible NLP Research Checklist Question E1**, this document records the exact scope of generative AI assistance used across the study so the submitting researcher can verify and accurately declare it on OpenReview.

## 1. Specific Areas of AI Assistance
1. **Research Framing, Literature Synthesis, & Methodology**: Structured organization of the three-property evaluation framework (`global discrimination`, `incremental contextual information & transition sensitivity`, `frozen operating-point reliability`), literature matrix construction cross-checked against primary sources, and experimental methodology/protocol refinement (`PROTOCOL.md v0.1–v0.3.1` and Mistral `PROTOCOL.md`, including same-target `s0`-vs-`s1` baselines, DeLong cross-checks, and static-inheritance analysis).
2. **Experimental Engineering & Orchestration**: Python pipeline implementation for TriviaQA/WikiText contamination checks, prompt construction, prefill-vs-generation parity assertions, NP calibration, paired bootstrap inference, paired DeLong analytical cross-checks, four-term exact decompositions, exploratory target-trained `C2` probe refits, Kaggle notebook packaging, and cross-model comparison plots.
3. **Statistical Audits, Blinded Pipeline Audits, & Verification**: Regression unit tests, `20/20` arithmetic identity checks (`arithmetic_verification.json`), single-item binomial fragility calculations (`fp_breach_sensitivity.json`), AI-conducted `150`-item stratified blinded grading audits on Qwen and Mistral, and generation of the `120`-item strictly blinded operational human adjudication worksheet (`blind_operational_adjudication_sheet.{md,csv}`).
4. **Manuscript Drafting & LaTeX Editing**: Drafting and refining prose, tables, LaTeX bibliography formatting (`references.bib`), and visual inspection/fixes for the anonymous ARR manuscript (`paper/main.tex` -> `paper/main.pdf`).

## 2. Human Researcher Verification & Accountability Scope
Generative AI tools **do not meet ACL authorship criteria** and are **not listed as co-authors**. Prior to ARR submission, the human researcher retains full intellectual responsibility for:
- Manually reading the compiled manuscript ([paper/main.pdf](paper/main.pdf)), supplementary files, and cited works.
- Verifying every experimental decision lock, dataset license, and statistical interpretation.
- Independently reviewing or assigning qualified human adjudication on `blind_operational_adjudication_sheet.{md,csv}` (`32/439` Mistral operational FPR sensitivity).
- Confirming co-author consent, ORCID/OpenReview profiles, Qualified Service Contributor nomination, and final OpenReview submission approval.
