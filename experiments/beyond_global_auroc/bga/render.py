"""Render the ledger from computed JSON. Do not type measured numbers by hand."""

from __future__ import annotations

from pathlib import Path


def _fmt(value, digits: int = 4) -> str:
    if value is None:
        return "NA"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _replay(bundle: dict, name: str) -> dict:
    return next(item for item in bundle["replay"] if item["model"] == name)


def _fit(bundle: dict, name: str) -> dict:
    return next(item for item in bundle["fit"] if item["model"] == name)


def _block_table(replay: dict) -> str:
    lines = [f"### {replay['model']}", "", "| Block | Weight | Delta | Contribution |", "|---|---:|---:|---:|"]
    for block in replay["point"]["blocks"]:
        lines.append(
            f"| {block['name']} | {_fmt(block['weight'])} | {_fmt(block['delta'], 6)} | {_fmt(block['contribution'], 6)} |"
        )
    lines.append(f"| D | 1 |  | {_fmt(replay['point']['D'], 6)} |")
    return "\n".join(lines)


def _workload_lines(bundle: dict) -> str:
    lines = ["Equal-budget expected failures caught, with fractional ties:"]
    for item in bundle["workload"]:
        lines.append(f"- {item['model']}:")
        for row in item["review_fraction_budgets"]:
            interval = row["difference_interval"]
            lines.append(
                f"  - k={row['k']}: s0 {_fmt(row['hits_s0'], 1)}, s1 {_fmt(row['hits_s1'], 1)}, "
                f"difference {_fmt(row['difference'], 1)} [{_fmt(interval['low'], 1)}, {_fmt(interval['high'], 1)}]."
            )
        cond = item.get("conditional")
        if cond:
            lines.append(f"  Originally correct questions, n={cond['n']}. The printed table alone left k=60 in [-20, +25].")
            for row in cond["budgets"]:
                interval = row["difference_interval"]
                lines.append(
                    f"  - k={row['k']}: s0 {_fmt(row['hits_s0'], 1)}, s1 {_fmt(row['hits_s1'], 1)}, "
                    f"difference {_fmt(row['difference'], 1)} [{_fmt(interval['low'], 1)}, {_fmt(interval['high'], 1)}]."
                )
    qwen_instr = next(item["instruction"] for item in bundle["instruction"] if item["model"].startswith("Qwen"))
    if qwen_instr and "point" in qwen_instr:
        lines.append(
            f"Archived Qwen instruction-control change in the C2−C0 failure gap: {_fmt(qwen_instr['point'], 4)} "
            f"[{_fmt(qwen_instr['low'], 4)}, {_fmt(qwen_instr['high'], 4)}] on {qwen_instr['n_shared']} shared representatives. "
            "This is an exploratory sensitivity on the published test questions, not a fresh wording experiment."
        )
    lines.append("The 128-token cap was not executed. K=4 within-question W was not measured.")
    return "\n".join(lines)


def _l_sentence(fit: dict) -> str:
    linear = fit["intervals"].get("linear_joint")
    spline = fit["intervals"].get("spline_joint")
    if linear is None:
        return "the linear joint comparison did not run"
    linear_pos = linear["low"] is not None and linear["low"] > 0
    spline_pos = bool(spline and spline["low"] is not None and spline["low"] > 0)
    spline_neg = bool(spline and spline["high"] is not None and spline["high"] < 0)
    if linear_pos and spline_pos:
        return "on this previously seen cohort the joint readout also beat the spline static control"
    if linear_pos and spline_neg:
        return "a linear joint gain reverses under the spline static control"
    if linear_pos:
        return "a linear joint gain does not clear the spline static control"
    if linear["high"] is not None and linear["high"] < 0:
        return "the joint readout has higher loss than the linear static score"
    return "the joint log-loss interval includes zero"


def render_documents(bundle: dict, reports: Path, manuscript: Path) -> None:
    reports.mkdir(parents=True, exist_ok=True)
    manuscript.mkdir(parents=True, exist_ok=True)
    (reports / "inventory.md").write_text(_inventory(bundle), encoding="utf-8", newline="\n")
    (reports / "decision.md").write_text(_decision(bundle), encoding="utf-8", newline="\n")
    (reports / "programme.md").write_text(_programme(bundle), encoding="utf-8", newline="\n")
    (reports / "publication_readiness.md").write_text(_publication(bundle), encoding="utf-8", newline="\n")
    (manuscript / "revision.md").write_text(_manuscript(bundle), encoding="utf-8", newline="\n")


def _inventory(bundle: dict) -> str:
    inv = bundle["inventory"]
    hashes = inv["reference_hashes"]
    env = inv["environment"]
    splits = inv["splits"]
    lines = [
        "# Inventory",
        "",
        f"Generated {bundle['generated_utc']}. Study id `{bundle['study_id']}`.",
        "",
        f"Reference SHA-256 check: {hashes['n_files']} files, {len(hashes['mismatches'])} mismatches.",
        f"Python {env['python']} on {env['platform']}. NumPy {env['numpy']}, SciPy {env['scipy']}, scikit-learn {env['sklearn']}.",
        f"CPU count {env['cpu_count']}. GPU: {env['gpu']}. Free disk {env['disk_free_gb']} GB.",
        f"Harness pins were not installed ({env['harness_pins']}).",
        "",
        "## Split manifests",
        "",
        f"Assigned rows by partition: `{splits['rows']}`.",
        f"Unique question ids across those manifests: {splits['unique_question_ids']}.",
        f"Question-id overlaps: `{splits['question_id_overlaps']}` or none.",
        f"Normalized alias strings shared by more than one partition: {splits['normalized_alias_strings_in_more_than_one_partition']}.",
        f"Those shared strings by partition pair: `{splits.get('alias_string_partition_pairs', {})}`.",
        "Cluster ids are the entity key used by the archived split. A shared answer string can belong to different questions, so the alias count is not itself a count of reused entities.",
        f"Cluster ids shared by more than one partition: {splits['cluster_ids_in_more_than_one_partition']}.",
        f"Rows with a non-empty historical R1 field: {splits['rows_with_nonempty_r1_norm']}.",
        "",
        splits["gap_note"],
        "",
        "## Layer index",
        "",
        inv["layer_hook"]["code"] + ".",
        f"Stored hidden-layer count: {inv['layer_hook']['stored_num_hidden_layers']}.",
        inv["layer_hook"]["arithmetic_under_the_papers_28_block_premise"] + ".",
        inv["layer_hook"]["action"],
        "",
        "## Missing inputs",
        "",
    ]
    lines.extend(f"- {item}" for item in inv["missing_inputs"])
    lines.append("")
    return "\n".join(lines)


def _decision(bundle: dict) -> str:
    gates = bundle["gates"]
    lines = [
        "# Decision",
        "",
        "Fresh claim A and fresh claim B were not scored. The rows below separate archived replay from locked confirmation.",
        "",
        "| Gate | Status |",
        "|---|---|",
    ]
    for key, value in gates.items():
        if key in {"hard_fail", "power_claim_a_label", "power_screen_is_not_clearance"}:
            continue
        lines.append(f"| {key} | {value} |")
    lines.extend(["", "## Archived same-target replay", ""])
    for item in bundle["replay"]:
        boot = item["bootstrap"]["D"]
        lines.append(
            f"- {item['model']}: unrounded D = {_fmt(item['point']['D'], 6)}, "
            f"interval [{_fmt(boot['low'], 6)}, {_fmt(boot['high'], 6)}], "
            f"rounded D = {_fmt(item['rounded']['D'])}, "
            f"protocol match = {item['rounded_values_match_protocol']}, "
            f"stored-interval gap = {item['stored_interval_max_abs_gap']:.3e}."
        )
    lines.extend(["", "## Exploratory joint loss on the same archived cohort", ""])
    for item in bundle["fit"]:
        lines.append(f"- {item['model']}: linear comparison — {_l_sentence(item)}.")
        linear = item["intervals"].get("linear_joint")
        if linear:
            lines.append(
                f"  Linear L = {_fmt(item['comparisons'].get('linear_joint'), 6)} "
                f"[{_fmt(linear['low'], 6)}, {_fmt(linear['high'], 6)}]."
            )
        spline = item["intervals"].get("spline_joint")
        if spline:
            lines.append(
                f"  Spline-capacity L = {_fmt(item['comparisons'].get('spline_joint'), 6)} "
                f"[{_fmt(spline['low'], 6)}, {_fmt(spline['high'], 6)}]."
            )
    lines.extend(["", _workload_lines(bundle), ""])
    lines.extend(
        [
            "The strongest sentence this run supports: on the already published CR_829 cohorts, the archived same-target upper endpoints stay below +0.025, and any statement about joint probability loss is exploratory on those same rows. That sentence is not a fresh confirmation and it is not a publication clearance.",
            "",
            f"Hard failures: {bundle['hard_fail'] or 'none'}.",
            "",
        ]
    )
    return "\n".join(lines)


def _programme(bundle: dict) -> str:
    qwen = _replay(bundle, "Qwen2.5-7B-Instruct")
    mistral = _replay(bundle, "Mistral-7B-Instruct-v0.3")
    return "\n".join(
        [
            "# Programme report",
            "",
            "The archived same-target scores do not show a +0.025 gain for the context-updated score. Within-question ranking on four passages was not measured, because those generations are not in the archive.",
            "",
            "## Question",
            "",
            "The programme asked whether an updated prefill score is a better replacement for the static score (D), whether the two scores together predict failure better than the static score (L), and whether the updated score ranks passages inside one question (W).",
            "",
            "## What was run",
            "",
            "E0 recomputed AUROC, D, group counts, and the 5,000-draw entity bootstrap from the archived per-item scores, using the minimum question-id digest as the representative rule and RandomState(1729).",
            "E1 decomposed D into four blocks and computed equal-budget expected hits, including Mistral's historical budgets of 15 and 60 among originally correct questions.",
            "E2 fit unweighted L2 logistics on calibration representatives only and scored the already seen CR_829 rows. Splines and the product term were fit inside training folds.",
            "E3, the real K=4 arm of E4, human adjudication, fresh confirmation, and PopQA were not run. The code paths for W, manifest tamper checks, and synthetic planning were executed on fixtures or resampled calibration scores and are labeled as such.",
            "",
            "## Numbers",
            "",
            f"Qwen unrounded D = {_fmt(qwen['point']['D'], 6)} with stored-interval gap {qwen['stored_interval_max_abs_gap']:.3e}.",
            f"Mistral unrounded D = {_fmt(mistral['point']['D'], 6)}. Rounded D = {_fmt(mistral['rounded']['D'])}. Difference of the separately rounded AUCs = {_fmt(mistral['rounded_auc_difference'])}.",
            "Block contributions are in `results/bundle.json` under `replay[].point.blocks` and sum to D within 1e-12 by construction of the check.",
            "Workload tables are under `workload`. Partial ROC areas are on the FPR scale [0, 0.05].",
            "Exploratory losses are under `fit`. Permutation gains are calibration-only.",
            "",
            "## What this does not establish",
            "",
            "It does not re-execute prompts, weights, or graders. It does not show that context is unused, that a probe is deployable, or that four passages can be ranked. It does not clear claim A or claim B. Synthetic W and the planning screen are not model measurements.",
            "",
            "## Open",
            "",
            "A fresh entity-disjoint sample, an external custodian, blinded human grades, a 128-token rerun, and the K=4 passage assignment would be required before either confirmatory claim can be scored. The unassigned remainder of the 5,302 pool is not assumed to be that sample.",
            "",
            "## Ledger",
            "",
            "- Code: `experiments/beyond_global_auroc/bga/`.",
            "- Command: `python -m bga run-all` from `experiments/beyond_global_auroc`.",
            "- Machine-readable bundle: `experiments/beyond_global_auroc/results/bundle.json`.",
            "- Figures: `experiments/beyond_global_auroc/figures/`.",
            "- Decisions: `experiments/beyond_global_auroc/DECISIONS.md` entries BGA-003 and BGA-004.",
            "",
        ]
    )


def _publication(bundle: dict) -> str:
    return "\n".join(
        [
            "# Publication readiness",
            "",
            "Not cleared.",
            "",
            "The accord requires raw-data reconstruction, blinded human adjudication, controlled decoding, a fresh entity-disjoint evaluation scored without the candidate seeing labels, an external replication attempt, and a resolved novelty review. This run has an archived-score replay and an exploratory refit on rows the original study already evaluated. It does not have a separate custodian, human signatures, a 128-token arm, K=4 passages, or PopQA.",
            "",
            "A negative or small archived D is a reportable description of that cohort. It is not a new confirmation, and the synthetic controls are not evidence about either model.",
            "",
            f"The planning Monte Carlo uses {bundle['power_claim_a']['n_studies']} synthetic studies per scenario (protocol minimum 1,000, finalists 10,000), which is a planning device and cannot validate the interval estimator on real data. At a population D of +0.025 the observed rates at which the upper endpoint fell below +0.025 were "
            + ", ".join(
                f"{key} {_fmt(val['rate'], 3)} (SE {_fmt(val['se'], 3)}, Wilson 95% [{_fmt(val['ci95_wilson'][0], 3)}, {_fmt(val['ci95_wilson'][1], 3)}])"
                for key, val in bundle["power_claim_a"]["pass_upper_below_0.025"].items()
                if key.endswith("boundary_0.025")
            )
            + ". The lowest pass rate at a negative or exact-zero population D was "
            + _fmt(min(val["rate"] for key, val in bundle["power_claim_a"]["pass_upper_below_0.025"].items() if not key.endswith("boundary_0.025")), 3)
            + "; a low boundary rate and high negative/zero rates are the conservative direction for the screen."
            + (" A finalist verification at 10,000 studies is recorded in results/power_screen_10000.json." if (Path(__file__).resolve().parent.parent / "results" / "power_screen_10000.json").exists() else "")
            + " No fresh labels were opened.",
            "",
            f"Gate record: `{bundle['gates']}`." ,
            "",
        ]
    )


def _manuscript(bundle: dict) -> str:
    qwen = _replay(bundle, "Qwen2.5-7B-Instruct")
    mistral = _replay(bundle, "Mistral-7B-Instruct-v0.3")
    qfit = _fit(bundle, "Qwen2.5-7B-Instruct")
    mfit = _fit(bundle, "Mistral-7B-Instruct-v0.3")
    lines = [
        "# Revision note",
        "",
        "## Abstract sentence that the archive supports",
        "",
        "On the published 829-representative cohorts, replacing the static prefill score with the context-updated score does not improve same-target failure ranking by +0.025 at the historical upper endpoint; whether the two scores together improve probability loss, and whether the updated score ranks passages inside a question, are not established by that comparison.",
        "",
        "This note revises the interpretation of the archived study. It is not a new experiment on unseen questions.",
        "",
        "## Same-target difference",
        "",
        "Both scores are compared with the regenerated failure label. A positive D would mean the updated score ranks that common outcome better than the static score.",
        "",
        f"Qwen: AUC(s0, y0) = {_fmt(qwen['auc_s0_y0'])}, AUC(s0, y1) = {_fmt(qwen['point']['auc_s0_y1'])}, AUC(s1, y1) = {_fmt(qwen['point']['auc_s1_y1'])}, D = {_fmt(qwen['point']['D'], 6)}.",
        f"Mistral: AUC(s0, y0) = {_fmt(mistral['auc_s0_y0'])}, AUC(s0, y1) = {_fmt(mistral['point']['auc_s0_y1'])}, AUC(s1, y1) = {_fmt(mistral['point']['auc_s1_y1'])}, D = {_fmt(mistral['point']['D'], 6)}.",
        f"Mistral's D rounded on its own is {_fmt(mistral['rounded']['D'])}. Subtracting the rounded AUCs gives {_fmt(mistral['rounded_auc_difference'])}. The second figure is a display difference, not the estimand.",
        "",
        "The historical intervals include zero and their upper ends are below +0.025. That excludes a gain of that size on this sample and this protocol. It does not show that the updated score is useless, and it does not show equivalence unless a predeclared two-sided procedure says so. The strict-grading Mistral point estimate is not re-intervaled here; the archived primary file is one rubric.",
        "",
        f"Prefill-entropy AUCs on the same labels are Qwen e0 = {_fmt(qwen['entropy_auc_e0_y1'])}, e1 = {_fmt(qwen['entropy_auc_e1_y1'])}, Mistral e0 = {_fmt(mistral['entropy_auc_e0_y1'])}, e1 = {_fmt(mistral['entropy_auc_e1_y1'])}. Entropy and the probe are different scores and should not share one range in the abstract.",
        "",
        "## Why a global AUC can miss the follow-up",
        "",
        "The four blocks partition D. Weights are the share of target-positive by target-negative pairs. Contributions sum to D.",
        "",
        _block_table(qwen),
        "",
        _block_table(mistral),
        "",
        "On both backbones the persistent-failure versus persistent-success block is negative and carries most of the weight. The new-failure versus persistent-success block is positive and smaller. The new-failure versus recovery block is under 3% of the pairs. A bound on global D does not bound that block. Matched review counts are a different question, and a 5% review budget is not a 5% false-positive rate.",
        "",
        _workload_lines(bundle),
        "",
        "## Joint prediction",
        "",
        "C was chosen on calibration representatives by out-of-fold log loss. CR_829 was already the published evaluation cohort, so these intervals are exploratory. The primary comparison is linear s0 versus linear (s0, s1). The spline comparison fits a four-knot quadratic spline to each score, so the joint spline has twice the basis count of the static spline. It is not an equal-parameter control.",
        "",
        f"Qwen linear L = {_fmt(qfit['comparisons'].get('linear_joint'), 6)} and {_l_sentence(qfit)}. Spline L = {_fmt(qfit['comparisons'].get('spline_joint'), 6)} with interval [{_fmt(qfit['intervals'].get('spline_joint', {}).get('low'), 6)}, {_fmt(qfit['intervals'].get('spline_joint', {}).get('high'), 6)}].",
        f"Mistral linear L = {_fmt(mfit['comparisons'].get('linear_joint'), 6)} and {_l_sentence(mfit)}. Spline L = {_fmt(mfit['comparisons'].get('spline_joint'), 6)} with interval [{_fmt(mfit['intervals'].get('spline_joint', {}).get('low'), 6)}, {_fmt(mfit['intervals'].get('spline_joint', {}).get('high'), 6)}].",
        "",
        "Mistral's spline interval lies above zero on this previously seen cohort. That is a small exploratory difference for a larger basis, not claim B, and it was not selected on fresh labels. Five within-decile permutations of calibration s1 put the linear out-of-fold gain inside the range of those permutations for both models. Entropy has its own static counterpart: Qwen's entropy L interval lies above zero and Mistral's includes zero. Those are not probe results.",
        "",
        "## Within-question ranking",
        "",
        "W is undefined in this archive. Each question has one updated passage, so there is no within-question ranking of four contexts. The cross-question contrast between new failures and recoveries is a different estimand and is not reported as W. The 128-token cap was not rerun. An instruction-control file, where present, is an exploratory sensitivity on the same test questions.",
        "",
        "## Layer sentence",
        "",
        "The extractor hooks decoder block L−1 and the artifact records L26. The repository does not store the hidden-layer count. Under the manuscript's own premise of 28 blocks, 26/28 is not 81%. The probe was not relabeled.",
        "",
        "## Claim table",
        "",
        "| Statement | Status |",
        "|---|---|",
        "| Archived D upper endpoint is below +0.025 on both backbones | Replayed from stored scores; not a new sample |",
        "| Joint loss improves on a fresh sample | Not scored |",
        "| Passages inside a question can be ranked | Not measured |",
        "| Ready to submit | No |",
        "",
        "Figures in `experiments/beyond_global_auroc/figures/` keep D and L on separate axes, show the block contributions and the matched-budget curves, and mark K=4 eligibility as unmeasured. The appendix figure is a synthetic fixture.",
        "",
    ]
    return "\n".join(lines)


def render_power_screen(payload: dict) -> str:
    """Render the planning-screen findings report from the saved JSON only."""
    a = payload["power_claim_a"]
    lines = [
        "# Planning screen: synthetic Monte Carlo",
        "",
        "Synthetic simulator only (label: SYNTHETIC_PLANNING). Not a model measurement, not a claim, not clearance.",
        "",
        f"Generated: {payload['generated_utc']}",
        f"Studies: {a['n_studies']} | sample n: {a['n_sample']} | bootstrap draws: {a['n_boot']} | seed: {a.get('seed', 'NA')}",
        "",
        "## Method",
        "",
        "For each backbone the development archive (s0, y1) is resampled to the declared population size and a context-updated score s1 is mixed so the population same-target D hits the scenario target exactly. Each study draws n_sample rows, bootstrap-resamples n_boot times, and records whether the 97.5% upper endpoint of D falls below +0.025 (the claim threshold). Rates are per-backbone pass fractions over the independent studies with Wilson 95% intervals.",
        "",
        "## Results: claim A screen",
        "",
        "| Backbone:scenario | Pass rate | SE | Wilson 95% | n |",
        "|---|---|---|---|---|",
    ]
    for key, val in a["pass_upper_below_0.025"].items():
        lines.append(
            f"| {key} | {_fmt(val['rate'], 3)} | {_fmt(val['se'], 3)} | "
            f"[{_fmt(val['ci95_wilson'][0], 3)}, {_fmt(val['ci95_wilson'][1], 3)}] | {val['n']} |"
        )
    lines += [
        "",
        f"Joint (one backbone at boundary +0.025, the other at -0.02): {_fmt(a['joint_one_boundary_one_negative']['rate'], 3)} "
        f"[{_fmt(a['joint_one_boundary_one_negative']['ci95_wilson'][0], 3)}, {_fmt(a['joint_one_boundary_one_negative']['ci95_wilson'][1], 3)}].",
    ]
    if "joint_both_negative" in a:
        j = a["joint_both_negative"]
        lines.append(
            f"Joint two-backbone success at D=-0.02 (plan target >= 0.80): {_fmt(j['rate'], 3)} "
            f"[{_fmt(j['ci95_wilson'][0], 3)}, {_fmt(j['ci95_wilson'][1], 3)}] (n={j['n']})."
        )
    lines += ["", "Population D by backbone and scenario:", ""]
    for name, scen in a["population_D"].items():
        for label, value in scen.items():
            lines.append(f"- {name} / {label}: {float(value):+.4f}")
    if "power_claim_b" in payload:
        lines += ["", "## Results: claim B screen", "", "| Backbone:variant | Lower endpoint above zero | Wilson 95% | n |", "|---|---|---|---|"]
        for name, variants in payload["power_claim_b"].items():
            for variant, stats in variants.items():
                key = next((k for k in ("null", "empirical_resample") if k in stats), variant)
                entry = stats
                for value in stats.values():
                    if isinstance(value, dict) and "rate" in value:
                        entry = value
                        break
                lines.append(
                    f"| {name}:{variant} | {_fmt(entry['rate'], 3)} | "
                    f"[{_fmt(entry['ci95_wilson'][0], 3)}, {_fmt(entry['ci95_wilson'][1], 3)}] | {entry['n']} |"
                )
    lines += [
        "",
        "## Limitations",
        "",
        "- Synthetic scores mix the development s0 with a noisy failure oracle by bisection so population D hits each scenario target exactly; the screen tests the interval estimator under its own construction, not real model behaviour.",
        "- The archive fixes n_sample=829; other candidate sample sizes are not simulated here.",
        "- Planning only: no fresh labels, no claim A or B clearance, no change to the publication gate.",
        "",
    ]
    return "\n".join(lines)
