# ACL 2027 / ARR January 2027 Submission Compliance Checklist

*Policies verified against official `aclrollingreview.org` and `aclweb.org` publications for ACL 2027 (Kyoto) / ARR January 2027 Cycle as of 2026-12-16.*

---

## 1. Verified Cycle Deadlines & Windows

| Milestone | Official Policy Date / Rule | Current Repo Status |
|---|---|---|
| **ARR Paper Submission** | **January 4, 2027 (23:59 AoE / UTC-12)** | Technical manuscript (`paper/main.pdf`, 11 pages; main body ends Page 8 Col 1) compiled & ready for researcher review |
| **Service Contributor Registration** | **January 6, 2027** (+48 hours after submission deadline via OpenReview) | **BLOCKER (Researcher Action)**: Requires qualifying contributor nomination & consent |
| **Responsible NLP Checklist Form** | **Within 48 hours** of submission deadline on OpenReview | Draft prepared in `RESPONSIBLE_NLP_CHECKLIST.md`; requires human sign-off on OpenReview |
| **Co-Author Full Profile & ORCID** | Submitting author at deadline; co-authors within **1 week** grace period (else desk reject risk) | **BLOCKER (Researcher Action)**: Verify all authors' OpenReview profiles, affiliation history & **ORCID** |
| **ARR Reviews & Meta-Reviews** | **March 9, 2027** | Future milestone |
| **ACL 2027 Commitment Deadline** | **March 15, 2027** (Decision May 7, 2027; ACL 2027 Kyoto Main Conf. Aug 20–22, 2027) | Future milestone |

---

## 2. Policy & Technical Compliance Audit

| Requirement | Verified Official Rule | Package Status | Action Needed |
|---|---|---|---|
| **Page Limit & Format** | `\documentclass[11pt]{article}` + `\usepackage[review]{acl}`, two-column, **<= 8 pages main body** + mandatory uncounted Limitations + optional Ethics / AI Disclosure + unlimited References & Appendix | **PASS**: `Section 7 Conclusion` terminates Page 8 Col 1 (`<= 8` pages); Limitations, Ethics, E1 AI Disclosure on Page 8; References & Appendices A–C on Pages 8–11 (`0` Overfull/warnings) | Researcher final read-through of `paper/main.pdf` |
| **Double-Blind Anonymization** | Two-way anonymized review; no author names, affiliations, personal usernames, or deanonymizing links inside PDF or supplement | **Audited**: `\usepackage[review]{acl}`, anonymous header; scripted scan checks `paper/` & `paper/supplement/` | Re-verify zero local path/account mentions in `Supplement` zip before upload |
| **Preprint & Anonymity Period** | ARR eliminated the mandatory anonymity period; non-anonymous preprints are permitted if declared at submission (or author may choose "no non-anonymous preprint" / anonymous ARR preprint) | Compliant — no unauthorized public release made | Researcher decides preprint setting during OpenReview submission |
| **Sustainable Reviewing / Service Contributor** | Guaranteed review requires a **qualified service contributor** (capped at `<= 2` papers per contributor; external-NLP qualifiers limited to matching tracks, e.g., ML track) | **UNRESOLVED (Researcher Action)** | Researcher must confirm/nominate qualified contributor & submit registration by **Jan 6, 2027** |
| **Submission Caps & No Dual Submission** | Author cap (`<= 20` total, `<= 5` first-author); strictly no concurrent submission elsewhere until ARR meta-review | No external submission made | Researcher verifies personal/co-author cycle submission caps |
| **Authorship Criteria** | All listed humans must satisfy ACL authorship standards; generative AI cannot be an author | AI disclosure drafted (`AI_ASSISTANCE_DISCLOSURE.md` + PDF E1 section) | Researcher finalizes authentic human author list & explicit co-author consent |
| **Target Track Selection** | ACL 2027 covers standard NLP tracks (`Interpretability and Analysis of Models for NLP`, `NLP Applications / Evaluation`, `Uncertainty & Reliability`) + Special Theme (*Homogenization and Knowledge Collapse in LLMs*) | Fits *Interpretability & Analysis of Models for NLP* cleanly (or ML-matched track if dictated by external service contributor) | Researcher selects final track on OpenReview |
| **Independent Human Adjudication of `32/439`** | Automated grader sensitivity shows `1` FP flip shifts secondary `32/439` (`p=0.0228`, parity `0.0455`) above parity `0.05` | **Packaged (`120` blinded items ready)**; prior `150`-item audits were **AI-conducted** only (`pending independent human review`) | **Pending Researcher Action**: Independent human completes `paper/supplement/blind_operational_adjudication_sheet.csv` prior to submission |

---

## 3. Explicit List of Remaining Researcher Actions (Before Clicking Submit)
1. **Do NOT submit automatically.** Review `paper/main.pdf`, `CLAIMS_AND_ARITHMETIC_AUDIT.md`, `REPRODUCIBILITY_MANIFEST.md`, and `ONE_PAGE_REVIEWER_SUMMARY.md` personally.
2. **Optional / Strongly Recommended Scientific Action**: Complete (or assign to a blinded colleague) the `120`-item worksheet `experiments/context_transfer/paper/supplement/blind_operational_adjudication_sheet.csv`, then score via a clean sensitivity script using the sealed keymap `experiments/context_transfer_mistral/artifacts/test/blind_operational_adjudication_keymap.json`. Record any adjudicated counts transparently as a sensitivity row without selectively revising the locked-rubric baseline.
3. **ARR Administrative Actions**:
   - Confirm full author list, **ORCID IDs**, affiliations, and career status on OpenReview.
   - Nominate and register the **Qualified Service Contributor** by **January 6, 2027** (48h post-submission) and ensure track eligibility matches.
   - Select preprint preference, submit the anonymous `main.pdf` + anonymous supplement bundle (containing `experiments/context_transfer/paper/supplement/*`) by **January 4, 2027 (23:59 AoE)**, and complete the **Responsible NLP Research Checklist** within 48h.
