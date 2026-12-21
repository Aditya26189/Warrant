"""Structured JSON, CSV, and markdown reporting for corpus suitability audits."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Mapping, Sequence


def render_suitability_markdown(report: Mapping[str, Any]) -> str:
    """Render concise decision markdown summarizing corpus suitability findings."""
    corpus = report["corpus"]
    rs = report["retrieval_suitability"]
    pool = report.get("pool_title_coverage") or {}
    sa = rs["strict_token_alias"]
    nqa = rs.get("non_tautological_alias", sa)
    la = rs["lenient_triviaqa_alias"]
    et = rs["entity_title"]
    cov = rs["candidate_coverage"]
    conc = rs["concentration"]
    lat = rs["latency_ms"]

    lines = [
        rs["verdict"],
        "",
        "# E4-R Phase 3D — Offline Corpus-Suitability & Proxy Opportunity Audit",
        "",
        f"- **Classification**: `{report['evidence_classification']}` (disjoint `TriviaQA train`; zero `validation`, cohort, historical `test`, or `B4` access)",
        f"- **Corpus**: `{corpus['corpus_id']}` @ `{corpus['source_revision']}` (`{corpus['n_passages_global']}` passages, `avgdl={corpus['avgdl_global']:.2f}`)",
        f"- **Sample Evaluated**: `{rs['n_queries']}` clean disjoint `TriviaQA train` questions",
        "",
        "## 1. Structural Pool Entity-Title Coverage",
        "",
    ]
    if pool:
        lines.extend(
            [
                f"- **Clean disjoint train questions**: `{pool['n_questions']}` against `{pool['corpus_unique_normalized_titles']}` unique normalized corpus titles",
                f"- **`entity_pages.title` hit**: `{pool['entity_page_any_title_hit']} / {pool['with_entity_pages']}` (`{pool['entity_page_any_title_rate']:.2%}`)",
                f"- **`matched_wiki_entity` hit**: `{pool['matched_wiki_entity_title_hit']} / {pool['with_matched_wiki_entity']}` (`{pool['matched_wiki_entity_title_rate']:.2%}`)",
                f"- **Either entity title hit**: `{pool['either_entity_title_hit']} / {pool['n_questions']}` (`{pool['either_entity_title_rate']:.2%}`)",
                "",
            ]
        )

    lines.extend(
        [
            "## 2. BM25 Top-4 Coverage & Proxy Opportunity Ceiling",
            "",
            "| Metric | Count / Rate |",
            "|---|---:|",
            f"| 4/4 candidate slots populated | `{cov['with_all_4_candidates']} / {rs['n_queries']}` (`{cov['with_all_4_candidates_rate']:.2%}`) |",
            f"| Mean distinct articles in top-4 | `{conc['mean_distinct_articles_in_top4']:.2f}` |",
            f"| Single-article-only top-4 (`distinct=1`) | `{conc['single_article_only_top4_count']} / {rs['n_queries']}` (`{conc['single_article_only_top4_rate']:.2%}`) |",
            f"| Exact / near duplicates removed | `{conc['total_exact_dups_removed']}` exact, `{conc['total_near_dups_removed']}` near |",
            f"| Non-tautological alias hit @ Rank 1 / Top-4 / Top-50 | `{nqa['hit_at_rank1_rate']:.2%}` / `{nqa['hit_at_top4_rate']:.2%}` / `{nqa['hit_at_top50_rate']:.2%}` |",
            f"| **Non-tautological Rank-1 miss rescued in Ranks 2..4 (proxy $H_B$)** | **`{nqa['rank1_miss_top4_rescue']} / {rs['n_queries']}` (`{nqa['rank1_miss_top4_rescue_rate']:.2%}`)** |",
            f"| Non-tautological mixed candidate sets (`1..3 / 4` hits) | `{nqa['mixed_top4_count']} / {rs['n_queries']}` (`{nqa['mixed_top4_rate']:.2%}`) |",
            f"| Strict token-alias hit (all aliases) @ Rank 1 / Top-4 / Top-50 | `{sa['hit_at_rank1_rate']:.2%}` / `{sa['hit_at_top4_rate']:.2%}` / `{sa['hit_at_top50_rate']:.2%}` |",
            f"| Strict Rank-1 miss rescued (all aliases) | `{sa['rank1_miss_top4_rescue']} / {rs['n_queries']}` (`{sa['rank1_miss_top4_rescue_rate']:.2%}`) |",
            f"| Strict mixed candidate sets (all aliases) | `{sa['mixed_top4_count']} / {rs['n_queries']}` (`{sa['mixed_top4_rate']:.2%}`) |",
            f"| Lenient `is_correct` hit @ Rank 1 / Top-4 / Top-50 | `{la['hit_at_rank1_rate']:.2%}` / `{la['hit_at_top4_rate']:.2%}` / `{la['hit_at_top50_rate']:.2%}` |",
            f"| Lenient Rank-1 miss rescued in Ranks 2..4 | `{la['rank1_miss_top4_rescue']} / {rs['n_queries']}` (`{la['rank1_miss_top4_rescue_rate']:.2%}`) |",
            f"| Entity-title match @ Rank 1 / Top-4 / Top-50 | `{et['hit_at_rank1_rate']:.2%}` / `{et['hit_at_top4_rate']:.2%}` / `{et['hit_at_top50_rate']:.2%}` |",
            f"| Latency median / P95 (end-to-end) | `{lat['end_to_end_median_ms']:.2f}` ms / `{lat['end_to_end_p95_ms']:.2f}` ms |",
            "",
            "## 3. Gates",
            "",
            "```text",
            "Experimental cohort selected: NO",
            "GPU execution: NO",
            "Independent eligibility: UNKNOWN",
            "B1: UNRESOLVED",
            "B4: LOCKED",
            "Publication: NOT_CLEARED",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def write_suitability_outputs(
    out_dir: Path,
    report: Mapping[str, Any],
    per_query: Sequence[Mapping[str, Any]],
) -> None:
    """Write machine-readable JSON, per-query CSV, and decision markdown."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "suitability_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / "decision.md").write_text(
        render_suitability_markdown(report), encoding="utf-8"
    )
    if per_query:
        fieldnames = list(per_query[0].keys())
        with (out_dir / "per_query_coverage.csv").open(
            "w", encoding="utf-8", newline=""
        ) as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(per_query)
