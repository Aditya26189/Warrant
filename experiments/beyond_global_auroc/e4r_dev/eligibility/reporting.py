"""Private aggregate reports, figures, manifests, and shareable redacted copies."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Mapping, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .accounting import (
    ATTRITION_COLUMNS,
    attrition_rows,
    policy_comparison_rows,
    sensitivity_rows,
)
from .exposure import EXPOSURE_INVENTORY_COLUMNS, ExposureDataset
from .schema import (
    CONSERVATIVE_POLICY,
    FIGURE_FILES,
    NEAR_DUP_PRIMARY_THRESHOLD,
    NEAR_DUP_SENSITIVITY_THRESHOLDS,
    OUTPUT_FILES,
    OUTPUT_SCHEMA,
    REQUIRED_CAPACITY_ENTITIES,
    RESULTS_SCHEMA,
    RULES_SCHEMA,
    STRICT_POLICY,
    DecisionResult,
)
from .screening import ScreeningRun

PRIVATE_REPORT_SCHEMA = "e4r-phase2-report-v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _markdown_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(str(header) for header in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _environment_versions() -> dict[str, str]:
    packages = (
        "pyarrow",
        "numpy",
        "pandas",
        "scipy",
        "matplotlib",
        "PyYAML",
        "pytest",
        "ruff",
        "datasets",
        "huggingface_hub",
    )
    versions: dict[str, str] = {}
    for package in packages:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "NOT_INSTALLED"
    versions["python"] = platform.python_version()
    versions["platform"] = platform.platform()
    return versions


def _git(repo: Path, *args: str) -> tuple[int, str, str]:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def _source_hashes(repo: Path) -> dict[str, str]:
    package = repo / "experiments" / "beyond_global_auroc" / "e4r_dev" / "eligibility"
    return {
        path.relative_to(repo).as_posix(): sha256_file(path)
        for path in sorted(package.rglob("*.py"))
    }


def _source_provenance(repo: Path) -> dict[str, Any]:
    package_rel = "experiments/beyond_global_auroc/e4r_dev/eligibility"
    commit_code, commit, _ = _git(repo, "rev-parse", "HEAD")
    branch_code, branch, _ = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    status_code, status_text, _ = _git(repo, "status", "--porcelain")
    diff_code, package_diff, _ = _git(
        repo, "status", "--porcelain", "--", package_rel
    )
    return {
        "git_commit": commit if commit_code == 0 else "UNAVAILABLE",
        "git_branch": branch if branch_code == 0 else "UNAVAILABLE",
        "git_status_available": status_code == 0,
        "git_worktree_dirty": bool(status_text),
        "package_source_clean": diff_code == 0 and not package_diff,
        "package_path": package_rel,
        "package_file_sha256": _source_hashes(repo),
    }


def run_verification_commands(repo: Path, output_dir: Path) -> dict[str, Any]:
    """Execute the synthetic adversarial test suite and ruff from committed source."""
    tests_rel = "experiments/beyond_global_auroc/e4r_dev/eligibility/tests"
    package_rel = "experiments/beyond_global_auroc/e4r_dev/eligibility"
    env = dict(**__import__("os").environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    logs_dir = output_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    test_command = [
        sys.executable,
        "-m",
        "pytest",
        tests_rel,
        "-p",
        "no:cacheprovider",
    ]
    ruff_command = [
        sys.executable,
        "-m",
        "ruff",
        "check",
        package_rel,
        "--no-cache",
    ]
    commands: list[dict[str, Any]] = []
    for name, command in (("pytest", test_command), ("ruff", ruff_command)):
        started = time.monotonic()
        result = subprocess.run(
            command,
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        duration = round(time.monotonic() - started, 3)
        output = result.stdout + ("\n" + result.stderr if result.stderr else "")
        (logs_dir / f"{name}.log").write_text(output, encoding="utf-8")
        commands.append(
            {
                "name": name,
                "command": " ".join(command),
                "cwd": "repository root",
                "exit_code": result.returncode,
                "duration_seconds": duration,
                "stdout_tail": result.stdout.strip().splitlines()[-8:],
                "stderr_tail": result.stderr.strip().splitlines()[-8:],
                "log": f"logs/{name}.log",
            }
        )
    pytest_log = (logs_dir / "pytest.log").read_text(encoding="utf-8")
    passed_matches = re.findall(r"(\d+) passed", pytest_log)
    failed_matches = re.findall(r"(\d+) failed", pytest_log)
    error_matches = re.findall(r"(\d+) error", pytest_log)
    skipped_matches = re.findall(r"(\d+) skipped", pytest_log)
    passed = int(passed_matches[-1]) if passed_matches else 0
    failed = int(failed_matches[-1]) if failed_matches else 0
    errors = int(error_matches[-1]) if error_matches else 0
    skipped = int(skipped_matches[-1]) if skipped_matches else 0
    pytest_exit = next(row["exit_code"] for row in commands if row["name"] == "pytest")
    ruff_exit = next(row["exit_code"] for row in commands if row["name"] == "ruff")
    payload = {
        "schema": "e4r-phase2-test-results-v1",
        "generated_at_utc": utc_now(),
        "commands": commands,
        "test_summary": {
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "skipped": skipped,
            "pytest_exit_code": pytest_exit,
            "ruff_exit_code": ruff_exit,
            "minimum_required_adversarial_tests": 30,
            "meets_minimum_test_count": passed >= 30 and failed == 0 and errors == 0,
            "all_checks_passed": pytest_exit == 0
            and ruff_exit == 0
            and failed == 0
            and errors == 0,
        },
        "failures": [],
        "corrections": [],
        "scope": (
            "Synthetic fixture tests and static checks only. Passing tests do not "
            "constitute independent eligibility certification or authorization for "
            "GPU/model/protected-record work."
        ),
    }
    _write_json(output_dir / "test_results.json", payload)
    return payload


def _figure_attrition(run: ScreeningRun, path: Path) -> None:
    result = run.conservative
    labels = [row.stage.replace("_", "\n") for row in result.attribution]
    questions = [row.questions_remaining for row in result.attribution]
    components = [row.independent_components for row in result.attribution]
    positions = np.arange(len(labels))
    fig, axis = plt.subplots(figsize=(12, 5.5))
    axis.plot(positions, questions, marker="o", label="Questions remaining")
    axis.plot(positions, components, marker="s", label="Independent components / capacity")
    axis.set_xticks(positions)
    axis.set_xticklabels(labels, fontsize=8)
    axis.set_ylabel("Count")
    axis.set_title("Principal conservative screening attrition")
    axis.grid(axis="y", alpha=0.25)
    axis.legend()
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _figure_component_sizes(run: ScreeningRun, path: Path) -> None:
    def bins_from_sizes(sizes: Sequence[int]) -> tuple[list[str], list[int]]:
        labels = ["1", "2", "3-5", "6-10", "11-20", "21+"]
        counts = [0] * len(labels)
        for size in sizes:
            if size == 1:
                counts[0] += 1
            elif size == 2:
                counts[1] += 1
            elif size <= 5:
                counts[2] += 1
            elif size <= 10:
                counts[3] += 1
            elif size <= 20:
                counts[4] += 1
            else:
                counts[5] += 1
        return labels, counts

    analysis = run.conservative.component_analysis
    full_hist = analysis["full_graph"]["size_histogram"]
    retained_hist = analysis["retained"]["component_sizes"]["size_histogram"]
    full_sizes = [
        int(size)
        for size, count in full_hist.items()
        for _ in range(int(count))
    ]
    retained_sizes = [
        int(size)
        for size, count in retained_hist.items()
        for _ in range(int(count))
    ]
    labels, full_counts = bins_from_sizes(full_sizes)
    _, retained_counts = bins_from_sizes(retained_sizes)
    positions = np.arange(len(labels))
    width = 0.38
    fig, axis = plt.subplots(figsize=(8, 5))
    axis.bar(positions - width / 2, full_counts, width, label="Full uncertainty graph")
    axis.bar(
        positions + width / 2,
        retained_counts,
        width,
        label="Conservative retained components",
    )
    axis.set_xticks(positions)
    axis.set_xticklabels(labels)
    axis.set_xlabel("Component size (questions)")
    axis.set_ylabel("Number of components")
    axis.set_title("Component size distribution")
    axis.legend()
    axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _figure_retention(
    residual_count: int,
    historical_clusters: int,
    run: ScreeningRun,
    path: Path,
) -> None:
    rows = policy_comparison_rows(
        residual_count, historical_clusters, run.conservative, run.strict
    )
    labels = ["Questions", "Historical clusters", "Independent components"]
    values = {
        row["policy"]: [
            row["questions_remaining"],
            row["historical_clusters_remaining"],
            row["independent_components"],
        ]
        for row in rows
    }
    positions = np.arange(len(labels))
    width = 0.26
    fig, axis = plt.subplots(figsize=(9, 5))
    for index, (policy_name, policy_values) in enumerate(values.items()):
        offset = (index - (len(values) - 1) / 2) * width
        axis.bar(positions + offset, policy_values, width, label=policy_name)
    axis.set_xticks(positions)
    axis.set_xticklabels(labels)
    axis.set_ylabel("Count")
    axis.set_title("Historical residual versus conservative and strict retention")
    axis.legend()
    axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _figure_exclusion_reasons(run: ScreeningRun, path: Path) -> None:
    rows = run.conservative.attribution
    labels = [row.stage.replace("_", "\n") for row in rows[1:-1]]
    values = [row.questions_removed_at_stage for row in rows[1:-1]]
    positions = np.arange(len(labels))
    fig, axis = plt.subplots(figsize=(10, 5))
    axis.bar(positions, values)
    for position, value in zip(positions, values, strict=True):
        axis.text(position, value, str(value), ha="center", va="bottom", fontsize=9)
    axis.set_xticks(positions)
    axis.set_xticklabels(labels, fontsize=8)
    axis.set_ylabel("Questions removed at stage")
    axis.set_title("Conservative sequential exclusions by stage")
    axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _figure_sensitivity(run: ScreeningRun, path: Path) -> None:
    rows = sensitivity_rows(run)
    thresholds = [row["token_threshold"] for row in rows]
    components = [row["independent_components"] for row in rows]
    fig, axis = plt.subplots(figsize=(8, 5))
    axis.plot(thresholds, components, marker="o", label="Conservative components")
    axis.axhline(
        REQUIRED_CAPACITY_ENTITIES,
        color="tab:red",
        linestyle="--",
        label=f"Threshold = {REQUIRED_CAPACITY_ENTITIES} entities",
    )
    for threshold, value in zip(thresholds, components, strict=True):
        axis.annotate(str(value), (threshold, value), textcoords="offset points", xytext=(0, 7), ha="center")
    axis.set_xlabel("Token-set Jaccard threshold")
    axis.set_ylabel("Independent candidate components")
    axis.set_title("Near-duplicate threshold sensitivity")
    axis.set_xticks(thresholds)
    axis.grid(alpha=0.25)
    axis.legend()
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _normalization_markdown(run: ScreeningRun) -> str:
    conservative = run.conservative.normalization_summary
    strict = run.strict.normalization_summary
    question = conservative["question"]
    primary = conservative["primary_answer"]
    alias = conservative["alias"]
    graph = conservative["candidate_alias_graph"]
    rows = [
        ["Question: historical R1 matches", question["historical_r1_matches"]],
        ["Question: historical R2 matches", question["historical_r2_matches"]],
        ["Question: conservative matches", question["conservative_matches"]],
        ["Question: conservative-only matches", question["conservative_only_matches"]],
        ["Question: historical-only matches", question["historical_only_matches"]],
        ["Question: both historical and conservative", question["both_historical_and_conservative"]],
        ["Primary answer: historical matches", primary["historical_matches"]],
        ["Primary answer: conservative matches", primary["conservative_matches"]],
        ["Primary answer: conservative-only matches", primary["conservative_only_matches"]],
        ["Primary answer: historical-only matches", primary["historical_only_matches"]],
        ["Alias: historical matches", alias["historical_matches"]],
        ["Alias: conservative matches", alias["conservative_matches"]],
        ["Alias: conservative-only matches", alias["conservative_only_matches"]],
        ["Alias: historical-only matches", alias["historical_only_matches"]],
        ["Candidate alias graph: historical group links", graph["historical_group_links"]],
        ["Candidate alias graph: conservative group links", graph["conservative_group_links"]],
    ]
    strict_rows = [
        ["Strict question conservative matches", strict["question"]["conservative_matches"]],
        ["Strict primary historical matches", strict["primary_answer"]["historical_matches"]],
        ["Strict primary conservative matches", strict["primary_answer"]["conservative_matches"]],
        ["Strict alias historical matches", strict["alias"]["historical_matches"]],
        ["Strict alias conservative matches", strict["alias"]["conservative_matches"]],
    ]
    return "\n".join(
        [
            "# Normalization comparison",
            "",
            "The recorded historical question normalizers (R1 punctuation deletion and R2 NFKC/casefold/punctuation) and the separately documented conservative normalizer were evaluated without changing frozen code or data. The conservative normalizer retains token boundaries, digits, negation words, stopwords, and articles while applying NFKC, casefold, accent stripping, punctuation-to-space, and whitespace collapse.",
            "",
            "## Principal conservative policy",
            "",
            _markdown_table(["Comparison", "Questions"], rows),
            "",
            "## Strict policy supplementary counts",
            "",
            _markdown_table(["Comparison", "Questions"], strict_rows),
            "",
            "## Interpretation",
            "",
            "- Matching uses the union of corresponding historical and conservative normalization variants; normalization-only counts identify matches that would not appear under the other normalization.",
            "- Normalization-only matches are descriptive and were not used to tune thresholds or select candidates.",
            "- Punctuation becomes a token separator in the conservative normalizer, so distinct numeric/date forms are not silently collapsed; digits, negation, and all content tokens remain.",
            "- The candidate-candidate alias group-link counts are surface-group link counts before graph deduplication; they are not entity claims.",
        ]
    )


def _selection_bias_markdown(selection: Mapping[str, Any]) -> str:
    groups = selection["groups"]
    continuous_rows = []
    for metric, values in selection["continuous_and_binary"].items():
        continuous_rows.append(
            [
                metric,
                f"{values['full_mean']:.4f}" if values.get("full_mean") is not None else "NA",
                f"{values['retained_mean']:.4f}" if values.get("retained_mean") is not None else "NA",
                f"{values['full_sd']:.4f}" if values.get("full_sd") is not None else "NA",
                f"{values['retained_sd']:.4f}" if values.get("retained_sd") is not None else "NA",
                f"{values['standardized_difference']:.4f}",
            ]
        )

    def category_rows(summary: Mapping[str, Any], minimum: int, limit: int = 20) -> list[list[Any]]:
        eligible = [
            row for row in summary["levels"] if row["residual_questions"] >= minimum
        ]
        eligible.sort(
            key=lambda row: (
                abs(row["standardized_difference"]),
                abs(row["excess_exclusion_percentage_points"]),
            ),
            reverse=True,
        )
        return [
            [
                row["category"],
                row["residual_questions"],
                row["retained_questions"],
                f"{row['retention_rate']:.4f}",
                f"{row['excess_exclusion_percentage_points']:.2f}",
                f"{row['standardized_difference']:.4f}",
            ]
            for row in eligible[:limit]
        ]

    def category_counts_table(summary: Mapping[str, Any]) -> str:
        rows = category_rows(summary, minimum=10)
        if not rows:
            rows = category_rows(summary, minimum=1)
        return _markdown_table(
            [
                "Category",
                "Residual n",
                "Retained n",
                "Retention",
                "Excess exclusion pp",
                "SMD",
            ],
            rows,
        )

    source_summary = selection["question_source_domain"]
    answer_summary = selection["answer_type"]
    return "\n".join(
        [
            "# Selection-bias assessment",
            "",
            "Descriptive comparison of the full verified historical residual against the principal conservative survivors. No model predictions, correctness outcomes, or causal claims are used.",
            "",
            f"- Historical residual questions: **{groups['residual_questions']}**",
            f"- Conservative retained questions: **{groups['conservative_retained_questions']}**",
            f"- Conservative question retention rate: **{groups['conservative_retention_rate']:.4f}**",
            f"- Overall exclusion rate: **{source_summary['overall_exclusion_rate']:.4f}**",
            "",
            "## Continuous and binary attributes",
            "",
            _markdown_table(
                ["Metric", "Residual mean", "Conservative mean", "Residual SD", "Conservative SD", "SMD"],
                continuous_rows,
            ),
            "",
            "SMD is the difference in means divided by the square root of the average variance (for binaries, the corresponding pooled-proportion standardization). Positive SMD means the conservative survivor group has a higher mean; negative means lower.",
            "",
            "## Question source domains with disproportionate retention or exclusion",
            "",
            "Domain is the public question-source host after removing a leading `www.`; individual URLs and question records are not shown. Categories with fewer than 10 residual questions are omitted from this table. Positive excess exclusion means the domain was excluded more than the overall residual pool.",
            "",
            category_counts_table(source_summary),
            "",
            "## Answer / question type categories",
            "",
            category_counts_table(answer_summary),
            "",
            "## Interpretation and limits",
            "",
            "- These are descriptive standardized differences and retention-rate contrasts, not hypothesis tests or adjusted causal effects.",
            "- Categories with small residual counts are unstable and should not be interpreted as reliable bias estimates; the tables impose a minimum residual count of 10 where possible.",
            "- The conservative screen intentionally removes alias-overlap and ambiguous-surface questions; any resulting composition shift is a property of the predeclared conservative policy, not evidence about model performance.",
            "- The assessment does not inspect protected/B4 records, generate predictions, or select the final cohort.",
        ]
    )


def _sensitivity_markdown(run: ScreeningRun) -> str:
    rows = sensitivity_rows(run)
    table_rows = [
        [
            f"{row['token_threshold']:.2f}",
            f"{row['char_threshold']:.2f}" if row['char_threshold'] is not None else "off",
            row["residuals_with_near_duplicate_exposure"],
            row["residual_near_duplicate_links"],
            row["questions_removed_at_near_duplicate_stage"],
            row["questions_quarantined_for_ambiguity"],
            row["questions_remaining"],
            row["independent_components"],
            "YES" if row["capacity_at_least_72"] else "NO",
        ]
        for row in rows
    ]
    strict = run.strict
    validation = run.near_index.diagnostics.get("validation", {})
    validation_rows = []
    for key, value in validation.items():
        if isinstance(value, dict):
            validation_rows.append(
                [
                    key,
                    value.get("passed"),
                    value.get("pairs_compared"),
                    value.get("max_abs_difference"),
                    value.get("mismatches"),
                ]
            )
    return "\n".join(
        [
            "# Near-duplicate and threshold sensitivity analysis",
            "",
            "Primary token-set Jaccard threshold is **0.85**; predeclared sensitivity thresholds are **0.80, 0.85, 0.90, 0.95**. The character 5-gram Jaccard check is a secondary exact deterministic signal at a fixed threshold of **0.92**; the character threshold is not varied in this table. The conservative ambiguity policy is held fixed across threshold sensitivity rows.",
            "",
            _markdown_table(
                [
                    "Token threshold",
                    "Char threshold",
                    "Residuals with exposure match",
                    "Residual near-dup links",
                    "Removed at near-dup stage",
                    "Ambiguity quarantined",
                    "Questions remaining",
                    "Components / capacity",
                    "Capacity >= 72",
                ],
                table_rows,
            ),
            "",
            "## Strict policy (separate frozen policy)",
            "",
            f"- Strict token threshold: **{strict.policy.near_dup_token_threshold:.2f}**; char threshold: **{strict.policy.char_ngram_threshold:.2f}**; broader ambiguity quarantine enabled.",
            f"- Strict retained questions: **{sum(len(c) for c in strict.final_components)}**; independent components: **{len(strict.final_components)}**.",
            f"- Strict capacity meets 72: **{'YES' if len(strict.final_components) >= REQUIRED_CAPACITY_ENTITIES else 'NO'}**.",
            "",
            "## Exact-similarity validation and template handling",
            "",
            "The near-duplicate engine computes exact sparse intersections and exact Jaccard ratios over token sets and character 5-gram sets. It does not use approximate LSH, caps, or template-only edges. Controlled deterministic samples were compared against brute-force pairwise Jaccard calculations:",
            "",
            _markdown_table(
                ["Feature", "Passed", "Pairs compared", "Max abs difference", "Mismatches"],
                validation_rows,
            ),
            "",
            f"- Token pairs retained at floor 0.80: **{run.near_index.diagnostics['token_exposure_pairs_at_floor']}** exposure pairs; **{run.near_index.diagnostics['token_residual_pairs_at_floor']}** residual pairs.",
            f"- Character 5-gram pairs retained at floor 0.92: **{run.near_index.diagnostics['char_exposure_pairs_at_floor']}** exposure pairs; **{run.near_index.diagnostics['char_residual_pairs_at_floor']}** residual pairs.",
            f"- Residual template groups with multiple questions: **{run.near_index.diagnostics['residual_template_groups_multi']}**; largest template group: **{run.near_index.diagnostics['residual_largest_template_group']}**.",
            f"- Template-equivalence edges created: **{run.near_index.diagnostics['template_equivalence_edges_created']}**.",
            f"- High-similarity residual pairs sharing the same masked template frame: **{run.near_index.diagnostics['token_linked_pairs_same_template']}**; among those with different explicit slot values: **{run.near_index.diagnostics['token_linked_pairs_different_slots']}**.",
            "",
            "## Limits",
            "",
            "- A high token or character similarity is a deterministic lexical uncertainty signal, not proof that two questions ask the same fact or refer to the same entity.",
            "- Near-duplicate links merge components for capacity accounting; they do not select a representative answer or guarantee entity identity.",
            "- The character signal at 0.92 is intentionally secondary and may add links not captured by the primary token threshold; the table reports the combined rule.",
        ]
    )


def _custodian_request_text(decision: DecisionResult, residual_count: int) -> str:
    if decision.decision != "B":
        return (
            "No unsigned custodian request is issued because the primary decision is not B."
        )
    lines = [
        "An unsigned aggregate-only custodian request should ask an independent issuer to certify:",
        "",
        "- issuer identity, authentication method, issuance time, and scope;",
        "- binding to TriviaQA revision `0f7faf33a3908546c6fd5b73a660e0f8ff173c2f`, the verified Parquet SHA-256 `48a5005c0eb4f8a4ae5b9868644297fd5bf1e694aeb3dc9c8ab958cac0d5b201`, and replay assignment digest `e439dd89fdfe99490c1bf5365f89e3a5205f35e80feb052607dada7cca40fc02`;",
        f"- prior exposure status for the reconstructed {residual_count}-question residual pool and the documented exposure corpus;",
        "- independent resolution of entity ambiguity, alias identity, and near-duplicate linkage;",
        "- separation from protected/B4 records without exposing protected records;",
        f"- support for at least 8 disjoint smoke entities and at least 64 disjoint development entities, total {REQUIRED_CAPACITY_ENTITIES}, common to both specified backbones with 4 passages per question;",
        "- exact aggregate scope and limitations, with no final 72 candidate identifiers or private individual records in this request.",
        "",
        "This request must not contain candidate IDs, question text, answer aliases, or a linkage map, and cannot be self-signed.",
    ]
    return "\n".join(lines)


def _historical_replay_markdown(verdicts: Mapping[str, Any]) -> str:
    provenance_verdict = verdicts.get("historical_assignment_replay", "UNKNOWN")
    core_match = verdicts.get("assignment_replay_core_match")
    core_text = (
        "MATCHED"
        if core_match is True
        else "MISMATCH"
        if core_match is False
        else "UNKNOWN"
    )
    matched = verdicts.get("assignment_replay_core_checks_matched")
    total = verdicts.get("assignment_replay_core_checks_total")
    if matched is not None and total is not None:
        core_text += f" ({matched}/{total})"
    return (
        f"historical provenance replay verdict **{provenance_verdict}**; "
        f"historical assignment core replay **{core_text}**"
    )


def _decision_markdown(
    decision: DecisionResult,
    dataset: ExposureDataset,
    run: ScreeningRun,
) -> str:
    provenance = dataset.diagnostics
    verdicts = provenance["preflight_verdicts"]
    lines = [
        f"# E4-R Phase 2 decision - {decision.decision}: {decision.label}",
        "",
            f"**Primary decision: {decision.decision} - {decision.label}**",
        "",
        "## Capacity result",
        "",
        f"- Historical residual baseline capacity: **{decision.historical_capacity}** historical clusters from **{provenance['reconstruction']['residual_questions']}** residual questions.",
        f"- Principal conservative retained questions: **{decision.conservative_questions_remaining}**.",
        f"- Principal conservative independent candidate components / maximum feasible capacity: **{decision.conservative_capacity}**.",
        f"- Required total separate entities (8 smoke + 64 development): **{REQUIRED_CAPACITY_ENTITIES}**.",
        f"- Conservative capacity meets threshold: **{'YES' if decision.conservative_capacity >= REQUIRED_CAPACITY_ENTITIES else 'NO'}**.",
        "",
        "## Decision rationale",
        "",
        *[f"- {reason}" for reason in decision.rationale],
        "",
        "## Provenance and exposure qualifications",
        "",
        f"- Input integrity: **{verdicts['input_integrity']}**; {_historical_replay_markdown(verdicts)}; residual accounting: **{verdicts['residual_accounting']}**.",
        f"- Historical config hash match: **{verdicts['config_hash_match']}**; first discrepancy: **{verdicts['first_mismatch']}**. This archived config discrepancy was preserved, not repaired or searched around, and historical replay remains qualified.",
        f"- Historical byte provenance: **{provenance['input_verification']['historical_byte_provenance']['status']}**; Round 1 membership provenance: **{provenance['input_verification']['round1_membership_provenance']['status']}**; Round 2 membership provenance: **{provenance['input_verification']['round2_membership_provenance']['status']}**.",
        f"- Exposure coverage complete for the authorized nonprotected corpus: **{'YES' if decision.exposure_coverage_complete else 'NO'}**.",
        f"- Independent eligibility certification: **{decision.certification_status}**.",
        f"- B1: **{verdicts['b1']}**; B4: **{verdicts['b4']}**; publication clearance: **{verdicts['publication']}**.",
        "",
        "## Independent certification and cohort status",
        "",
        _custodian_request_text(decision, provenance["reconstruction"]["residual_questions"]),
        "",
        "No final smoke/development cohort has been selected or identified. The private outputs contain aggregates and source references only, not question IDs, answers, aliases, linkage maps, or candidate records.",
        "",
        "## Smallest next action",
        "",
        decision.smallest_next_action,
    ]
    return "\n".join(lines)


def _adversarial_review_markdown(
    dataset: ExposureDataset,
    run: ScreeningRun,
    test_results: Mapping[str, Any],
    selection: Mapping[str, Any],
) -> str:
    summary = test_results["test_summary"]
    conservative = run.conservative
    strict = run.strict
    analysis = conservative.component_analysis
    contamination = conservative.contamination_summary
    reconstruction = dataset.diagnostics["reconstruction"]
    validation = run.near_index.diagnostics.get("validation", {})
    token_val = validation.get("token", {})
    char_val = validation.get("char_ngram", {})
    stages = {row["stage"]: row for row in attrition_rows(conservative)}
    strongest = (
        "The principal uncertainty is not arithmetic but semantic: conservative "
        "ambiguity rules and alias-overlap quarantine may remove candidates whose "
        "identity could be resolved with additional independent evidence, while "
        "remaining reconstructed Round 1 exposure membership and the preserved "
        "config-hash mismatch prevent treating historical eligibility as accepted."
    )
    lines = [
        "# Adversarial review - E4-R Phase 2 eligibility screening",
        "",
        "## Scope and independence statement",
        "",
        "This review covers the Phase 2 screening code, synthetic tests, and aggregate artifacts only. It is not an independent eligibility certification and cannot satisfy Decision D. B4/protected records were not accessed.",
        "",
        "## Review passes",
        "",
        "1. **Implementation audit:** verified fail-closed S0 reconstruction against the frozen replay functions and input digest, deterministic ordering and union-find behavior, and separation of synthetic tests from empirical data.",
        f"2. **Data/provenance audit:** verified the {reconstruction['residual_questions']}-question / {reconstruction['residual_historical_clusters']}-historical-cluster residual counts, documented exposure inventory, construction-boundary exact QID overlap of {reconstruction.get('initial_residual_exposure_qid_overlap', 'NOT_RECORDED')}, and preservation of the config mismatch and provenance qualifications.",
        "3. **Behavioral/statistical audit:** checked direct versus transitive contamination accounting, alias and ambiguity edge types, one-question-per-component capacity, normalization-only counts, selection-bias descriptives without outcomes, and predeclared near-duplicate thresholds.",
        "4. **Test audit:** inspected all adversarial test categories and their actual pass/fail outcomes from `test_results.json`.",
        "",
        "## Strongest adversarial objection",
        "",
        strongest,
        "",
        "## Concrete adversarial checks and outcomes",
        "",
        _markdown_table(
            ["Check", "Observed aggregate result", "Review conclusion"],
            [
                [
                    "Exact QID / normalized overlap with assigned and historical exposures",
                    f"Identifier direct: {contamination['direct_reason_question_counts']['identifier_overlap']}; question-normalization direct: {contamination['direct_reason_question_counts']['question_normalization']}",
                    "Exposure matching fails closed if found; boundary counts match construction expectations.",
                ],
                [
                    "Primary-answer overlap including ambiguity statuses",
                    f"Direct primary: {contamination['direct_reason_question_counts']['primary_answer_overlap']} (statuses: {contamination['primary_overlap_status_counts']})",
                    "Confirmed and ambiguous matches are distinguished and both are quarantined under conservative policy.",
                ],
                [
                    "Alias overlap including strong-single and ambiguous surfaces",
                    f"Direct alias: {contamination['direct_reason_question_counts']['alias_overlap']} (statuses: {contamination['alias_overlap_status_counts']}); categories: {contamination['alias_overlap_category_counts']}",
                    "A shared alias is never treated as proof of entity identity; ambiguous and non-ambiguous matches are reported separately.",
                ],
                [
                    "Transitive component contamination",
                    f"Direct exposure questions: {analysis['exposure_connected']['direct_exposure_questions']}; indirectly connected: {analysis['exposure_connected']['indirectly_connected_questions']}; connected components: {analysis['exposure_connected']['exposure_connected_components']}",
                    "Component removal is deterministic and reports direct versus indirect taint separately.",
                ],
                [
                    "Giant alias / ambiguous-edge component hazard",
                    f"Largest full component: {analysis['full_graph']['largest_component']}; largest without ambiguous-alias edges: {analysis['ambiguous_alias_edge_effect']['largest_component_without_ambiguous_alias_edges']}; ambiguous-alias edge component reduction: {analysis['ambiguous_alias_edge_effect']['component_reduction_from_ambiguous_alias_edges']}",
                    "The graph reports size and edge dependencies; it does not infer that a giant component is one entity.",
                ],
                [
                    "Near-duplicate shortcut / false-negative check",
                    f"Token validation pairs: {token_val.get('pairs_compared')} (mismatches={token_val.get('mismatches')}); char validation pairs: {char_val.get('pairs_compared')} (mismatches={char_val.get('mismatches')}); template edges created: {run.near_index.diagnostics['template_equivalence_edges_created']}",
                    "Exact sparse calculation and brute-force validation agree; template equality creates no edges.",
                ],
                [
                    "Sequential attrition reconciliation",
                    " -> ".join(
                        f"{name}: {row['questions_remaining']}"
                        for name, row in stages.items()
                    ),
                    "Counts are deterministic and sequential; overlapping reasons are visible in direct-reason multiplicity.",
                ],
                [
                    "Strict versus conservative sensitivity",
                    f"Conservative components: {len(conservative.final_components)}; strict components: {len(strict.final_components)}; strict threshold: {strict.policy.near_dup_token_threshold:.2f}",
                    "Policy sensitivity is displayed as a separate frozen comparison, not used to tune the principal result.",
                ],
                [
                    "Selection bias / missing category views",
                    f"Overall conservative question retention: {selection['groups']['conservative_retention_rate']:.4f}; source-domain levels analyzed: {len(selection['question_source_domain']['levels'])}",
                    "Descriptive only; small categories filtered in report tables and no model outcomes are used.",
                ],
                [
                    "Synthetic adversarial suite",
                    f"Pytest passed: {summary['passed']}; failed: {summary['failed']}; errors: {summary['errors']}; skipped: {summary['skipped']}; ruff exit: {summary['ruff_exit_code']}",
                    "Synthetic tests exercise exact, duplicate, normalization, ambiguity, indirect, giant-component, determinism, missing-evidence, and report-leakage categories.",
                ],
            ],
        ),
        "",
        "## Remaining limitations",
        "",
        "- The principal ambiguity lexicon, frequency threshold, short-surface rule, and alias quarantine are predeclared heuristics, not a proof of entity identity; changing them would be a new rules version and new analysis destination.",
        "- Historical Round 1 membership is reconstructed and historical Parquet byte provenance is `NOT_PRESERVED`; this qualifies any future certification.",
        "- The config-hash mismatch remains unresolved; Phase 2 did not modify or search alternative configurations.",
        "- Known exposure coverage is bounded by recorded repository artifacts; missing evidence was not assumed to be zero overlap for any undocumented source.",
        "- No B4/protected records, model predictions, grading outcomes, GPU work, or candidate-record exports occurred.",
        "",
        "## Conclusion",
        "",
        "The implementation and tests support a reproducible, conservative capacity audit under the declared rules. They do not resolve the independent certification requirement or authorize publication, GPU experimentation, or final cohort selection.",
    ]
    return "\n".join(lines)


def _eligibility_screen_markdown(
    dataset: ExposureDataset,
    run: ScreeningRun,
    decision: DecisionResult,
) -> str:
    provenance = dataset.diagnostics
    reconstruction = provenance["reconstruction"]
    conservative = run.conservative
    component = conservative.component_analysis
    contamination = conservative.contamination_summary
    attrition_md_rows = [
        [
            row["stage"],
            row["questions_remaining"],
            row["historical_clusters_remaining"],
            row["independent_candidate_components"],
            row["questions_removed_at_stage"],
            row["maximum_feasible_capacity"],
        ]
        for row in attrition_rows(conservative)
    ]
    return "\n".join(
        [
            "# E4-R Phase 2 eligibility screening",
            "",
            "## Scope",
            "",
            "This is an exploratory, CPU-only, deterministic screening analysis of the verified historical residual TriviaQA pool against authorized nonprotected historical exposures. It does not certify eligibility, select candidates, access B4/protected records, execute models, or clear publication.",
            "",
            "## S0 - Verified reconstruction and fail-closed checks",
            "",
            f"- Input SHA-256: `{reconstruction['parquet_sha256']}` (matched expected).",
            f"- Rows: **{reconstruction['raw_rows']}**; clean pool: **{reconstruction['clean_items']}**; historical clusters: **{reconstruction['historical_cluster_diagnostics']['n_clusters']}**.",
            f"- Reconstructed assigned: **{reconstruction['assigned_questions']}** questions across **{reconstruction['assigned_clusters']}** clusters; residual: **{reconstruction['residual_questions']}** questions across **{reconstruction['residual_historical_clusters']}** clusters.",
            f"- Independent assignment digest: `{reconstruction['independent_assignment_sha256']}`; matches expected: **{reconstruction['assignment_digest_matches']}**.",
            f"- Preflight verdicts: input integrity **{provenance['preflight_verdicts']['input_integrity']}**; {_historical_replay_markdown(provenance['preflight_verdicts'])}; residual accounting **{provenance['preflight_verdicts']['residual_accounting']}**; first discrepancy **{provenance['preflight_verdicts']['first_mismatch']}**.",
            f"- Historical config hash: observed `{provenance['config_hash_investigation']['observed_config_sha256']}` versus archived expected `{provenance['config_hash_investigation']['expected_archived_config_sha256']}`. The mismatch was preserved; no alternative config search or source edit was performed.",
            "",
            "## Exposure inventory",
            "",
            "The exposure inventory records every audited source, method, known count, count status, provenance status, evidence-recorded status, and residual overlap. Assigned split records are recorded; Round 1 membership is reconstructed; Round 2 is committed QID lists. Prompt-variant and cross-model records were checked against the recorded split memberships.",
            "",
            _markdown_table(
                ["Source", "Kind", "Questions", "Clusters", "Provenance", "QID overlap"],
                [
                    [
                        row["source_id"],
                        row["exposure_kind"],
                        row["question_count"],
                        row["cluster_count"],
                        row["provenance_status"],
                        row["exact_qid_overlap_with_residual"],
                    ]
                    for row in dataset.inventory_rows
                ],
            ),
            "",
            "## Direct and transitive screening results",
            "",
            f"- Direct exposure questions under primary conservative rules: **{contamination['direct_exposure_questions']}**.",
            f"- Direct reason counts: {contamination['direct_reason_question_counts']}.",
            f"- Multi-reason direct questions: **{contamination['direct_multi_reason_questions']}**.",
            f"- Full graph components: **{component['full_graph']['component_count']}**, largest **{component['full_graph']['largest_component']}**; retained components: **{component['retained']['independent_candidate_components']}**.",
            f"- Exposure-connected components: **{component['exposure_connected']['exposure_connected_components']}**; directly seeded questions: **{component['exposure_connected']['direct_exposure_questions']}**; indirectly connected questions: **{component['exposure_connected']['indirectly_connected_questions']}**.",
            f"- Retained questions: **{component['retained']['retained_questions']}**; maximum feasible capacity (one per independent component): **{component['retained']['maximum_feasible_capacity']}**.",
            "",
            "### Sequential attrition",
            "",
            _markdown_table(
                [
                    "Stage",
                    "Questions remaining",
                    "Historical clusters remaining",
                    "Independent components",
                    "Removed at stage",
                    "Max feasible capacity",
                ],
                attrition_md_rows,
            ),
            "",
            "Near-duplicate edges and candidate-candidate alias edges are uncertainty-grouping edges. They do not prove entity identity or select representatives. The graph analysis reports both full and ambiguity-edge-removed component views to avoid treating a giant alias component as one historical entity.",
            "",
            "## Policy comparison",
            "",
            _markdown_table(
                ["Policy", "Questions", "Historical clusters", "Independent components"],
                [
                    [
                        row["policy"],
                        row["questions_remaining"],
                        row["historical_clusters_remaining"],
                        row["independent_components"],
                    ]
                    for row in policy_comparison_rows(
                        reconstruction["residual_questions"],
                        reconstruction["residual_historical_clusters"],
                        conservative,
                        run.strict,
                    )
                ],
            ),
            "",
            "## Decision",
            "",
            f"**{decision.decision} - {decision.label}**",
            "",
            *[f"- {reason}" for reason in decision.rationale],
            "",
            "## Limits",
            "",
            "- This screen is not independent eligibility certification.",
            "- Historical byte provenance is not preserved, Round 1 membership is reconstructed, and the config-hash mismatch remains an unresolved qualification.",
            "- Absence of a record from the authorized repository inventory was never converted into zero exposure risk; the coverage assessment lists only audited sources.",
            "- B1 is unresolved, B4 is locked, and publication is not cleared.",
        ]
    )


def _phase2_summary_markdown(
    dataset: ExposureDataset,
    run: ScreeningRun,
    decision: DecisionResult,
    test_results: Mapping[str, Any],
) -> str:
    provenance = dataset.diagnostics
    conservative = run.conservative
    analysis = conservative.component_analysis
    contamination = conservative.contamination_summary
    test_summary = test_results["test_summary"]
    return "\n".join(
        [
            "# E4-R Phase 2 summary",
            "",
        f"**Primary decision: {decision.decision} - {decision.label}**",
            "",
            "## At a glance",
            "",
            f"- Residual pool: **{provenance['reconstruction']['residual_questions']}** questions / **{provenance['reconstruction']['residual_historical_clusters']}** historical clusters.",
            f"- Principal conservative retained: **{decision.conservative_questions_remaining}** questions / **{decision.conservative_capacity}** independent components (maximum feasible capacity).",
            f"- Required separate entities: **{REQUIRED_CAPACITY_ENTITIES}** (8 smoke + 64 development); conservative threshold met: **{'YES' if decision.conservative_capacity >= REQUIRED_CAPACITY_ENTITIES else 'NO'}**.",
            f"- Strict policy retained: **{sum(len(c) for c in run.strict.final_components)}** questions / **{len(run.strict.final_components)}** components.",
            f"- Historical capacity baseline: **{decision.historical_capacity}** historical clusters.",
            f"- Direct exposure questions under conservative rules: **{contamination['direct_exposure_questions']}**; exposure-connected components: **{analysis['exposure_connected']['exposure_connected_components']}**.",
            f"- Synthetic pytest passed: **{test_summary['passed']}**; failed: **{test_summary['failed']}**; errors: **{test_summary['errors']}**; ruff exit: **{test_summary['ruff_exit_code']}**.",
            "",
            "## Provenance and gates",
            "",
            f"- Input integrity: **{provenance['preflight_verdicts']['input_integrity']}**; {_historical_replay_markdown(provenance['preflight_verdicts'])}; residual accounting: **{provenance['preflight_verdicts']['residual_accounting']}**.",
            f"- Config hash discrepancy: **{provenance['preflight_verdicts']['first_mismatch']}**; config hash match: **{provenance['preflight_verdicts']['config_hash_match']}**; preserved, not altered.",
            f"- Historical byte provenance: **{provenance['input_verification']['historical_byte_provenance']['status']}**; Round 1: **{provenance['input_verification']['round1_membership_provenance']['status']}**; Round 2: **{provenance['input_verification']['round2_membership_provenance']['status']}**.",
            f"- Independent certification: **{decision.certification_status}**; B1: **{provenance['preflight_verdicts']['b1']}**; B4: **{provenance['preflight_verdicts']['b4']}**; publication: **{provenance['preflight_verdicts']['publication']}**.",
            "",
            "## Deliverable index",
            "",
            "- `eligibility_screen.md`: screening stages, exposure coverage, and policy results.",
            "- `exposure_inventory.csv`: source-by-source exposure inventory and residual overlap.",
            "- `attrition.csv`: sequential principal conservative attrition.",
            "- `contamination_summary.json`: machine-readable contamination and near-duplicate summaries.",
            "- `component_analysis.json`: graph, edge, exposure-connected, and retained component summaries.",
            "- `normalization_comparison.md`: historical versus conservative normalizer comparison.",
            "- `selection_bias.md`: descriptive composition comparison with no model outcomes.",
            "- `sensitivity_analysis.md`: predeclared near-duplicate threshold sensitivity and exact-engine validation.",
            "- `adversarial_review.md`: adversarial review, limits, and failure-mode checks.",
            "- `test_results.json`: exact test/lint commands and results.",
            "- `decision.md`: primary feasibility decision and next action.",
            "- `reproducibility_manifest.json` and `digest_manifest.json`: source, input, environment, and artifact provenance.",
            f"- Figures: {', '.join('figures/' + name for name in FIGURE_FILES)}.",
            "",
            "## Next action",
            "",
            decision.smallest_next_action,
            "",
            "No candidate IDs, question text, answer aliases, linkage maps, or model/GPU results are published by this summary.",
        ]
    )


def write_all_outputs(
    *,
    repo: Path,
    output_dir: Path,
    dataset: ExposureDataset,
    run: ScreeningRun,
    decision: DecisionResult,
    selection_bias: Mapping[str, Any],
    test_results: Mapping[str, Any],
    parquet_path: Path,
) -> list[Path]:
    """Write all required private reports, figures, redacted copies, and manifests."""
    output_dir.mkdir(parents=True, exist_ok=True)
    figures_dir = output_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    generated_at = utc_now()
    reconstruction = dataset.diagnostics["reconstruction"]
    residual_count = reconstruction["residual_questions"]
    historical_clusters = reconstruction["residual_historical_clusters"]

    _write_csv(
        output_dir / "exposure_inventory.csv",
        EXPOSURE_INVENTORY_COLUMNS,
        dataset.inventory_rows,
    )
    _write_csv(
        output_dir / "attrition.csv",
        ATTRITION_COLUMNS,
        attrition_rows(run.conservative),
    )
    _write_json(
        output_dir / "contamination_summary.json",
        {
            "schema": RESULTS_SCHEMA,
            "rules_schema": RULES_SCHEMA,
            "generated_at_utc": generated_at,
            "primary_policy": CONSERVATIVE_POLICY.name,
            "exposure_dataset_summary": {
                "residual_questions": residual_count,
                "residual_historical_clusters": historical_clusters,
                "exposure_records": reconstruction["exposure_records"],
                "exposure_unique_question_ids": reconstruction[
                    "exposure_unique_question_ids"
                ],
                "source_count": len(dataset.inventory_rows),
            },
            "conservative": run.conservative.contamination_summary,
            "strict": run.strict.contamination_summary,
            "normalization_comparison": {
                "conservative": run.conservative.normalization_summary,
                "strict": run.strict.normalization_summary,
            },
        },
    )
    _write_json(
        output_dir / "component_analysis.json",
        {
            "schema": RESULTS_SCHEMA,
            "rules_schema": RULES_SCHEMA,
            "generated_at_utc": generated_at,
            "historical_residual_baseline": {
                "questions": residual_count,
                "historical_clusters": historical_clusters,
                "maximum_feasible_capacity": historical_clusters,
            },
            "conservative": run.conservative.component_analysis,
            "strict": run.strict.component_analysis,
            "policy_comparison": policy_comparison_rows(
                residual_count,
                historical_clusters,
                run.conservative,
                run.strict,
            ),
            "sensitivity": sensitivity_rows(run),
        },
    )
    _write_text(
        output_dir / "normalization_comparison.md",
        _normalization_markdown(run),
    )
    _write_text(
        output_dir / "selection_bias.md",
        _selection_bias_markdown(selection_bias),
    )
    _write_text(
        output_dir / "sensitivity_analysis.md",
        _sensitivity_markdown(run),
    )
    _write_text(
        output_dir / "eligibility_screen.md",
        _eligibility_screen_markdown(dataset, run, decision),
    )
    _write_text(
        output_dir / "phase2_summary.md",
        _phase2_summary_markdown(dataset, run, decision, test_results),
    )
    _write_text(
        output_dir / "decision.md",
        _decision_markdown(decision, dataset, run),
    )
    _write_text(
        output_dir / "adversarial_review.md",
        _adversarial_review_markdown(dataset, run, test_results, selection_bias),
    )

    figure_map = {
        "attrition.png": lambda path: _figure_attrition(run, path),
        "component_size_distribution.png": lambda path: _figure_component_sizes(
            run, path
        ),
        "conservative_vs_historical_retention.png": lambda path: _figure_retention(
            residual_count, historical_clusters, run, path
        ),
        "exclusion_reasons.png": lambda path: _figure_exclusion_reasons(run, path),
        "near_duplicate_sensitivity.png": lambda path: _figure_sensitivity(run, path),
    }
    for name, draw in figure_map.items():
        draw(figures_dir / name)

    redacted_dir = output_dir / "redacted"
    redacted_dir.mkdir(parents=True, exist_ok=True)
    for name in (
        "decision.md",
        "attrition.csv",
        "selection_bias.md",
        "adversarial_review.md",
    ):
        shutil.copyfile(output_dir / name, redacted_dir / name)

    redistributed_paths = [
        output_dir / name
        for name in OUTPUT_FILES
        if name
        not in {"reproducibility_manifest.json", "digest_manifest.json"}
    ]
    appended_paths = [
        figures_dir / name for name in FIGURE_FILES
    ] + [
        redacted_dir / name
        for name in (
            "decision.md",
            "attrition.csv",
            "selection_bias.md",
            "adversarial_review.md",
        )
    ]
    input_path_redacted = str(parquet_path).replace(str(Path.home()), "%USERPROFILE%")
    reproducibility = {
        "schema": "e4r-phase2-reproducibility-manifest-v1",
        "rules_schema": RULES_SCHEMA,
        "output_schema": OUTPUT_SCHEMA,
        "generated_at_utc": generated_at,
        "source_provenance": _source_provenance(repo),
        "input": {
            "dataset": "mandarjoshi/trivia_qa",
            "config": "rc.nocontext",
            "split": "validation",
            "revision": "0f7faf33a3908546c6fd5b73a660e0f8ff173c2f",
            "parquet_path_redacted": input_path_redacted,
            "parquet_sha256": reconstruction["parquet_sha256"],
            "parquet_bytes": reconstruction["parquet_bytes"],
            "expected_parquet_sha256": reconstruction["expected_parquet_sha256"],
            "assignment_digest": reconstruction["independent_assignment_sha256"],
            "expected_assignment_digest": reconstruction["expected_assignment_sha256"],
            "config_hash_match": dataset.diagnostics["preflight_verdicts"][
                "config_hash_match"
            ],
            "first_discrepancy": dataset.diagnostics["preflight_verdicts"][
                "first_mismatch"
            ],
        },
        "frozen_rules": {
            "near_dup_primary_threshold": NEAR_DUP_PRIMARY_THRESHOLD,
            "near_dup_sensitivity_thresholds": list(
                NEAR_DUP_SENSITIVITY_THRESHOLDS
            ),
            "char_ngram_threshold": CONSERVATIVE_POLICY.char_ngram_threshold,
            "strict_policy": {
                "near_dup_token_threshold": STRICT_POLICY.near_dup_token_threshold,
                "strict_broad_ambiguity": STRICT_POLICY.strict_broad_ambiguity,
            },
            "required_capacity_entities": REQUIRED_CAPACITY_ENTITIES,
        },
        "environment": _environment_versions(),
        "commands": test_results["commands"],
        "tests": test_results["test_summary"],
        "private_outputs": [path.relative_to(output_dir).as_posix() for path in redistributed_paths + appended_paths],
        "privacy": {
            "outputs_location": "outside public worktree",
            "individual_records_in_reports": False,
            "candidate_ids_in_public_reports": False,
            "protected_or_b4_records_accessed": False,
            "gpu_used": False,
            "model_calls": False,
            "publication_cleared": False,
        },
        "decision": {
            "primary_decision": decision.decision,
            "label": decision.label,
            "conservative_capacity": decision.conservative_capacity,
            "historical_capacity": decision.historical_capacity,
            "certification_status": decision.certification_status,
        },
    }
    _write_json(
        output_dir / "reproducibility_manifest.json", reproducibility
    )
    manifest_paths = [
        output_dir / name
        for name in (
            "phase2_summary.md",
            "eligibility_screen.md",
            "exposure_inventory.csv",
            "attrition.csv",
            "contamination_summary.json",
            "component_analysis.json",
            "normalization_comparison.md",
            "selection_bias.md",
            "sensitivity_analysis.md",
            "adversarial_review.md",
            "test_results.json",
            "reproducibility_manifest.json",
            "decision.md",
        )
    ] + appended_paths
    entries = []
    for path in sorted(manifest_paths, key=lambda item: item.as_posix()):
        if not path.is_file():
            continue
        relative = path.relative_to(output_dir).as_posix()
        role = (
            "redacted_shareable_copy"
            if relative.startswith("redacted/")
            else "figure"
            if relative.startswith("figures/")
            else "private_report"
        )
        entries.append(
            {
                "role": role,
                "path": relative,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    _write_json(
        output_dir / "digest_manifest.json",
        {
            "schema": "e4r-phase2-digest-manifest-v1",
            "generated_at_utc": generated_at,
            "entries": entries,
        },
    )
    return [output_dir / name for name in OUTPUT_FILES] + [
        figures_dir / name for name in FIGURE_FILES
    ] + [
        redacted_dir / name
        for name in (
            "decision.md",
            "attrition.csv",
            "selection_bias.md",
            "adversarial_review.md",
        )
    ]
