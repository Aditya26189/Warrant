"""Controlled context-bank construction, tokenization, and answer-leakage filtering.

Constructs paired prompt variants:
- C0: question only (+ fixed concise-answer system instruction).
- C2: ~1,024-token (+-5%) unrelated public Wikipedia passage prepended as background text.
- C3: matched-length topically related non-answer-bearing passage at prefix position.
- C4: exact C2 passage relocated after the question inside the user prompt.
- C1: optional ~256-token (+-5%) nested prefix excerpt taken from the start of C2.

Measures true tokenized context lengths, character spans, and question token spans using
the pinned tokenizer, and enforces literal, alias, instruction-safety, and semantic
answer-leakage rejection criteria.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import re
from typing import Any, Callable, Sequence

import numpy as np

from .grading import normalise_answer

__all__ = [
    "CONTROL_SYSTEM_PROMPT",
    "ContextPassage",
    "PairedPromptRecord",
    "assign_contexts_to_questions",
    "build_wikitext_passage_bank",
    "check_answer_and_instruction_leakage",
    "find_subsequence",
    "format_prompt_with_spans",
    "parse_wikitext_articles",
]

CONTROL_SYSTEM_PROMPT = (
    "Answer the question directly using your own knowledge with only the concise factual answer. "
    "Any accompanying background passage may be completely unrelated distractors and does NOT "
    "restrict permissible evidence; do not refuse solely because a passage omits the answer. "
    "Do not explain or add extra commentary."
)

_DISALLOWED_INSTRUCTION_PATTERNS = (
    "<|im_start|>",
    "<|im_end|>",
    "<|endoftext|>",
    "ignore previous instructions",
    "ignore all previous",
    "disregard the above",
    "the correct answer is",
    "system:",
    "assistant:",
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


@dataclass(frozen=True)
class ContextPassage:
    passage_id: str
    article_title: str
    corpus_source: str
    license: str
    text: str
    token_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PairedPromptRecord:
    question_id: str
    condition: str  # "C0" | "C1" | "C2" | "C3" | "C4"
    passage_id: str | None
    article_title: str | None
    context_token_count: int
    total_prompt_tokens: int
    question_token_start: int
    question_token_end: int
    user_content: str
    formatted_prompt: str
    prompt_sha256: str
    max_semantic_sim_to_answer: float | None
    question_topic_similarity: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clean_wikitext_line(line: str) -> str:
    # Normalize wikitext tokenization spacing (e.g. " @-@ ", " 's", " ,") lightly for readability
    text = line.strip()
    text = text.replace(" @-@ ", "-").replace(" @.@ ", ".").replace(" @,@ ", ",")
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def parse_wikitext_articles(lines: Sequence[str]) -> list[tuple[str, str]]:
    """Group WikiText raw lines into clean `(title, body_text)` article tuples."""
    articles: list[tuple[str, str]] = []
    cur_title: str | None = None
    cur_paras: list[str] = []

    top_heading_re = re.compile(r"^\s*=\s+([^=].*?)\s+=\s*$")
    sub_heading_re = re.compile(r"^\s*={2,}\s+.*?\s+={2,}\s*$")

    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        m = top_heading_re.match(s)
        if m:
            if cur_title is not None and cur_paras:
                articles.append((cur_title, " ".join(cur_paras)))
            cur_title = _clean_wikitext_line(m.group(1))
            cur_paras = []
            continue
        if sub_heading_re.match(s):
            continue
        cleaned = _clean_wikitext_line(s)
        if len(cleaned) >= 40:
            cur_paras.append(cleaned)

    if cur_title is not None and cur_paras:
        articles.append((cur_title, " ".join(cur_paras)))
    return articles


def _slice_to_token_window(
    text: str,
    count_tokens_fn: Callable[[str], int],
    *,
    target_tokens: int,
    min_tokens: int,
    max_tokens: int,
) -> tuple[str, int] | None:
    """Slice whole sentences cleanly into `[min_tokens, max_tokens]` near `target_tokens`."""
    sents = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    if not sents:
        return None
    chosen: list[str] = []
    est_tokens = 0
    for sent in sents:
        s_tok = count_tokens_fn(sent)
        if est_tokens + s_tok <= max_tokens + 20:
            chosen.append(sent)
            est_tokens += s_tok
            if est_tokens >= target_tokens:
                # Verify exact full joined token count once near target
                exact = count_tokens_fn(" ".join(chosen))
                while exact > max_tokens and len(chosen) > 1:
                    chosen.pop()
                    exact = count_tokens_fn(" ".join(chosen))
                if min_tokens <= exact <= max_tokens:
                    return " ".join(chosen), exact
                est_tokens = exact
        else:
            if not chosen:
                return None
            break
    if not chosen:
        return None
    out = " ".join(chosen)
    n_tok = count_tokens_fn(out)
    if min_tokens <= n_tok <= max_tokens:
        return out, n_tok
    return None


def _passage_shingles(text: str, k: int = 12) -> set[str]:
    words = text.casefold().split()
    if len(words) < k:
        return {" ".join(words)} if words else set()
    # Strided 12-gram shingles fast enough for large passage banks while catching any text overlap
    step = max(1, k // 2)
    return {" ".join(words[i : i + k]) for i in range(0, len(words) - k + 1, step)}


def build_wikitext_passage_bank(
    articles: Sequence[tuple[str, str]],
    count_tokens_fn: Callable[[str], int],
    *,
    target_tokens: int = 1024,
    tolerance_fraction: float = 0.05,
    corpus_source: str = "Salesforce/wikitext:wikitext-103-raw-v1",
    license_name: str = "CC-BY-SA-3.0",
    max_passages: int | None = None,
    excluded_titles: Sequence[str] | set[str] = (),
    excluded_texts: Sequence[str] = (),
) -> list[ContextPassage]:
    """Build strictly distinct, non-overlapping ~1,024-token passages from unique articles."""
    min_tok = int(round(target_tokens * (1.0 - tolerance_fraction)))
    max_tok = int(round(target_tokens * (1.0 + tolerance_fraction)))

    seen_titles: set[str] = {str(t).strip().casefold() for t in excluded_titles if str(t).strip()}
    seen_shingles: set[str] = set()
    for ex in excluded_texts:
        seen_shingles.update(_passage_shingles(ex))

    bank: list[ContextPassage] = []
    for idx, (title, body) in enumerate(articles):
        norm_title = str(title).strip().casefold()
        if not norm_title or norm_title in seen_titles:
            continue
        if any(pat in body.casefold() for pat in _DISALLOWED_INSTRUCTION_PATTERNS):
            continue
        sliced = _slice_to_token_window(
            body,
            count_tokens_fn,
            target_tokens=target_tokens,
            min_tokens=min_tok,
            max_tokens=max_tok,
        )
        if sliced is None:
            continue
        passage_text, tok_n = sliced
        shingles = _passage_shingles(passage_text)
        if shingles & seen_shingles:
            continue
        seen_titles.add(norm_title)
        seen_shingles.update(shingles)
        pid_raw = hashlib.sha256(f"{title}:{idx}:{passage_text[:120]}".encode("utf-8")).hexdigest()[:12]
        bank.append(
            ContextPassage(
                passage_id=f"wt_{pid_raw}",
                article_title=title,
                corpus_source=corpus_source,
                license=license_name,
                text=passage_text,
                token_count=tok_n,
            )
        )
        if max_passages is not None and len(bank) >= max_passages:
            break
    return bank


def check_answer_and_instruction_leakage(
    passage_text: str,
    *,
    aliases: Sequence[str],
    question_text: str | None = None,
    short_alias_min_len: int = 3,
    answer_similarity: float | None = None,
    max_answer_similarity: float = 0.20,
) -> tuple[bool, list[str]]:
    """Return `(is_clean, reasons)` ensuring zero answer or prompt-injection leakage."""
    reasons: list[str] = []
    lowered = passage_text.casefold()
    for pat in _DISALLOWED_INSTRUCTION_PATTERNS:
        if pat in lowered:
            reasons.append(f"disallowed_pattern:{pat}")

    norm_ctx = normalise_answer(passage_text)
    ctx_words = set(norm_ctx.split())

    # Expand multi-part aliases (e.g. "Calgary, Alberta (city)" -> also check "Calgary", "Alberta")
    expanded_aliases: list[str] = []
    for raw_a in aliases:
        expanded_aliases.append(raw_a)
        for sub in re.split(r"[,;/()]+", raw_a):
            sub_s = sub.strip()
            if len(normalise_answer(sub_s)) >= 4:
                expanded_aliases.append(sub_s)

    for alias in dict.fromkeys(expanded_aliases):
        norm_a = normalise_answer(alias)
        if not norm_a:
            continue
        if len(norm_a) < short_alias_min_len:
            if norm_a in ctx_words:
                reasons.append(f"short_alias_token:{norm_a}")
                break
        else:
            if f" {norm_a} " in f" {norm_ctx} ":
                reasons.append(f"alias_substring:{norm_a}")
                break
            # Single-word proper-noun/demonym prefix check (e.g. "china" -> "chinese")
            parts_a = norm_a.split()
            if len(parts_a) == 1 and len(norm_a) >= 5:
                pref = norm_a[:-1] if norm_a.endswith(("a", "e", "y")) else norm_a
                if len(pref) >= 4 and any(w.startswith(pref) for w in ctx_words):
                    reasons.append(f"alias_stem_match:{norm_a}")
                    break

    if question_text is not None:
        # Guard against near-verbatim question copy inside context
        norm_q = normalise_answer(question_text)
        if len(norm_q) >= 16 and norm_q in norm_ctx:
            reasons.append("question_verbatim_leak")

    if answer_similarity is not None and answer_similarity > max_answer_similarity:
        reasons.append(f"semantic_answer_sim:{answer_similarity:.3f}")

    return len(reasons) == 0, reasons


def find_subsequence(haystack: Sequence[int], needle: Sequence[int]) -> tuple[int, int]:
    """Locate exact start and exclusive end token indices of `needle` in `haystack`."""
    n_len = len(needle)
    if n_len == 0 or n_len > len(haystack):
        raise ValueError("Needle subsequence empty or longer than haystack")
    target = list(needle)
    h_list = list(haystack)
    for start in range(len(h_list) - n_len, -1, -1):
        if h_list[start : start + n_len] == target:
            return start, start + n_len
    raise ValueError("Question tokens not found cleanly inside formatted prompt tokens")


def format_prompt_with_spans(
    *,
    tokenizer: Any,
    system_prompt: str,
    question: str,
    context_text: str | None = None,
    placement: str = "none",  # "none" | "prefix" | "suffix"
) -> tuple[str, str, int, int, int, int]:
    """Format prompt using tokenizer chat template and localize exact question token span.

    Returns `(user_content, formatted_prompt, context_tokens, total_prompt_tokens, q_start, q_end)`.
    Uses fast tokenizer character `offset_mapping` when available so BPE boundary merges
    such as `?\\n\\n` in C4 suffix placement still resolve the exact question token span.
    """
    q_clean = question.strip()
    if placement == "none" or context_text is None:
        user_content = f"Question: {q_clean}"
        ctx_tokens = 0
    elif placement == "prefix":
        user_content = (
            "Background reading (may be unrelated to the question):\n"
            f"{context_text}\n\n"
            f"Question: {q_clean}"
        )
        ctx_tokens = len(tokenizer.encode(context_text, add_special_tokens=False))
    elif placement == "suffix":
        user_content = (
            f"Question: {q_clean}\n\n"
            "Background reading (may be unrelated to the question):\n"
            f"{context_text}"
        )
        ctx_tokens = len(tokenizer.encode(context_text, add_special_tokens=False))
    else:
        raise ValueError(f"Unsupported placement: {placement}")

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]
    formatted = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )

    # Locate character span of `q_clean` inside the user prompt portion.
    user_pos = formatted.find(user_content)
    if user_pos < 0:
        raise ValueError("Formatted prompt missing expected user_content")
    rel_q_pos = user_content.find(f"Question: {q_clean}")
    if rel_q_pos < 0:
        raise ValueError("user_content missing expected Question prefix")
    q_char_start = user_pos + rel_q_pos
    q_char_end = q_char_start + len(f"Question: {q_clean}")

    if getattr(tokenizer, "is_fast", False):
        enc = tokenizer(
            formatted,
            add_special_tokens=False,
            return_offsets_mapping=True,
        )
        full_ids = enc["input_ids"]
        offsets = enc["offset_mapping"]
        overlapping = [
            idx
            for idx, (cs, ce) in enumerate(offsets)
            if ce > cs and ce > q_char_start and cs < q_char_end
        ]
        if not overlapping:
            raise ValueError("offset_mapping produced empty overlap for question span")
        return (
            user_content,
            formatted,
            ctx_tokens,
            len(full_ids),
            int(overlapping[0]),
            int(overlapping[-1]) + 1,
        )

    full_ids = tokenizer.encode(formatted, add_special_tokens=False)
    q_phrase = f"Question: {q_clean}"
    q_phrase_ids = tokenizer.encode(q_phrase, add_special_tokens=False)
    try:
        q_start, q_end = find_subsequence(full_ids, q_phrase_ids)
        return user_content, formatted, ctx_tokens, len(full_ids), q_start, q_end
    except ValueError:
        alt_phrase_ids = tokenizer.encode(f"\n{q_phrase}", add_special_tokens=False)
        try:
            q_start, q_end = find_subsequence(full_ids, alt_phrase_ids)
            return user_content, formatted, ctx_tokens, len(full_ids), q_start, q_end
        except ValueError:
            bare_ids = tokenizer.encode(q_clean, add_special_tokens=False)
            q_start, q_end = find_subsequence(full_ids, bare_ids)
            return user_content, formatted, ctx_tokens, len(full_ids), q_start, q_end


def assign_contexts_to_questions(
    questions: Sequence[dict[str, Any]],
    passages: Sequence[ContextPassage],
    *,
    tokenizer: Any,
    system_prompt: str,
    seed: int = 20261214,
    c1_target_tokens: int = 256,
    c1_tolerance: float = 0.05,
    question_embeddings: np.ndarray | None = None,
    answer_embeddings: np.ndarray | None = None,
    passage_embeddings: np.ndarray | None = None,
    max_c2_topic_sim: float = 0.18,
    max_answer_sim: float = 0.20,
    min_c3_topic_sim: float = 0.25,
    include_c3_c4_c1: bool = False,
    include_instruction_controls: bool = False,
    control_system_prompt: str = CONTROL_SYSTEM_PROMPT,
) -> list[PairedPromptRecord]:
    """Deterministically assign leakage-free passages across conditions without sharing C2 passages."""
    n_q = len(questions)
    n_p = len(passages)
    if n_p < n_q:
        raise ValueError(
            f"Need at least as many clean passages ({n_p}) as questions ({n_q}) for unique C2 assignment"
        )

    have_sem = (
        question_embeddings is not None
        and answer_embeddings is not None
        and passage_embeddings is not None
    )
    if have_sem:
        assert question_embeddings is not None
        assert answer_embeddings is not None
        assert passage_embeddings is not None
        q_emb = np.asarray(question_embeddings, dtype=np.float64)
        a_emb = np.asarray(answer_embeddings, dtype=np.float64)
        p_emb = np.asarray(passage_embeddings, dtype=np.float64)
        q_sim = q_emb @ p_emb.T  # [n_q, n_p] assuming normalized rows
        a_sim = a_emb @ p_emb.T
    else:
        q_sim = None
        a_sim = None

    rng = np.random.RandomState(seed)
    c2_order = rng.permutation(n_p)
    used_c2_passages: set[int] = set()
    records: list[PairedPromptRecord] = []

    for qi, q_row in enumerate(questions):
        qid = str(q_row["question_id"])
        q_text = str(q_row["question"])
        aliases = tuple(q_row["aliases"])

        # Always emit C0
        uc0, fmt0, ctx0, tot0, qs0, qe0 = format_prompt_with_spans(
            tokenizer=tokenizer,
            system_prompt=system_prompt,
            question=q_text,
            placement="none",
        )
        records.append(
            PairedPromptRecord(
                question_id=qid,
                condition="C0",
                passage_id=None,
                article_title=None,
                context_token_count=ctx0,
                total_prompt_tokens=tot0,
                question_token_start=qs0,
                question_token_end=qe0,
                user_content=uc0,
                formatted_prompt=fmt0,
                prompt_sha256=hashlib.sha256(fmt0.encode("utf-8")).hexdigest(),
                max_semantic_sim_to_answer=None,
                question_topic_similarity=None,
            )
        )

        # Find unique clean C2 passage
        chosen_p_idx: int | None = None
        chosen_ans_sim: float | None = None
        chosen_q_sim: float | None = None
        for p_idx in c2_order:
            pi = int(p_idx)
            if pi in used_c2_passages:
                continue
            q_s = float(q_sim[qi, pi]) if q_sim is not None else None
            a_s = float(a_sim[qi, pi]) if a_sim is not None else None
            if q_s is not None and q_s > max_c2_topic_sim:
                continue
            clean, _ = check_answer_and_instruction_leakage(
                passages[pi].text,
                aliases=aliases,
                question_text=q_text,
                answer_similarity=a_s,
                max_answer_similarity=max_answer_sim,
            )
            if clean:
                chosen_p_idx = pi
                chosen_ans_sim = a_s
                chosen_q_sim = q_s
                break

        if chosen_p_idx is None:
            raise RuntimeError(f"Could not find clean unrelated C2 passage for {qid}")
        used_c2_passages.add(chosen_p_idx)
        c2_passage = passages[chosen_p_idx]

        # Emit C2
        uc2, fmt2, ctx2, tot2, qs2, qe2 = format_prompt_with_spans(
            tokenizer=tokenizer,
            system_prompt=system_prompt,
            question=q_text,
            context_text=c2_passage.text,
            placement="prefix",
        )
        records.append(
            PairedPromptRecord(
                question_id=qid,
                condition="C2",
                passage_id=c2_passage.passage_id,
                article_title=c2_passage.article_title,
                context_token_count=ctx2,
                total_prompt_tokens=tot2,
                question_token_start=qs2,
                question_token_end=qe2,
                user_content=uc2,
                formatted_prompt=fmt2,
                prompt_sha256=hashlib.sha256(fmt2.encode("utf-8")).hexdigest(),
                max_semantic_sim_to_answer=chosen_ans_sim,
                question_topic_similarity=chosen_q_sim,
            )
        )

        if include_instruction_controls:
            # C0_ctrl / C2_ctrl: matched instruction explicitly separating passage from evidence rule
            uc0c, fmt0c, ctx0c, tot0c, qs0c, qe0c = format_prompt_with_spans(
                tokenizer=tokenizer,
                system_prompt=control_system_prompt,
                question=q_text,
                placement="none",
            )
            records.append(
                PairedPromptRecord(
                    question_id=qid,
                    condition="C0_ctrl",
                    passage_id=None,
                    article_title=None,
                    context_token_count=ctx0c,
                    total_prompt_tokens=tot0c,
                    question_token_start=qs0c,
                    question_token_end=qe0c,
                    user_content=uc0c,
                    formatted_prompt=fmt0c,
                    prompt_sha256=hashlib.sha256(fmt0c.encode("utf-8")).hexdigest(),
                    max_semantic_sim_to_answer=None,
                    question_topic_similarity=None,
                )
            )
            uc2c, fmt2c, ctx2c, tot2c, qs2c, qe2c = format_prompt_with_spans(
                tokenizer=tokenizer,
                system_prompt=control_system_prompt,
                question=q_text,
                context_text=c2_passage.text,
                placement="prefix",
            )
            records.append(
                PairedPromptRecord(
                    question_id=qid,
                    condition="C2_ctrl",
                    passage_id=c2_passage.passage_id,
                    article_title=c2_passage.article_title,
                    context_token_count=ctx2c,
                    total_prompt_tokens=tot2c,
                    question_token_start=qs2c,
                    question_token_end=qe2c,
                    user_content=uc2c,
                    formatted_prompt=fmt2c,
                    prompt_sha256=hashlib.sha256(fmt2c.encode("utf-8")).hexdigest(),
                    max_semantic_sim_to_answer=chosen_ans_sim,
                    question_topic_similarity=chosen_q_sim,
                )
            )

        if include_c3_c4_c1:
            # C4: exact C2 passage moved to suffix position
            uc4, fmt4, ctx4, tot4, qs4, qe4 = format_prompt_with_spans(
                tokenizer=tokenizer,
                system_prompt=system_prompt,
                question=q_text,
                context_text=c2_passage.text,
                placement="suffix",
            )
            records.append(
                PairedPromptRecord(
                    question_id=qid,
                    condition="C4",
                    passage_id=c2_passage.passage_id,
                    article_title=c2_passage.article_title,
                    context_token_count=ctx4,
                    total_prompt_tokens=tot4,
                    question_token_start=qs4,
                    question_token_end=qe4,
                    user_content=uc4,
                    formatted_prompt=fmt4,
                    prompt_sha256=hashlib.sha256(fmt4.encode("utf-8")).hexdigest(),
                    max_semantic_sim_to_answer=chosen_ans_sim,
                    question_topic_similarity=chosen_q_sim,
                )
            )

            # C1: ~256-token nested prefix excerpt of C2
            c1_sliced = _slice_to_token_window(
                c2_passage.text,
                lambda txt: len(tokenizer.encode(txt, add_special_tokens=False)),
                target_tokens=c1_target_tokens,
                min_tokens=int(round(c1_target_tokens * (1.0 - c1_tolerance))),
                max_tokens=int(round(c1_target_tokens * (1.0 + c1_tolerance))),
            )
            if c1_sliced is not None:
                c1_text, _ = c1_sliced
                uc1, fmt1, ctx1, tot1, qs1, qe1 = format_prompt_with_spans(
                    tokenizer=tokenizer,
                    system_prompt=system_prompt,
                    question=q_text,
                    context_text=c1_text,
                    placement="prefix",
                )
                records.append(
                    PairedPromptRecord(
                        question_id=qid,
                        condition="C1",
                        passage_id=f"{c2_passage.passage_id}_c1",
                        article_title=c2_passage.article_title,
                        context_token_count=ctx1,
                        total_prompt_tokens=tot1,
                        question_token_start=qs1,
                        question_token_end=qe1,
                        user_content=uc1,
                        formatted_prompt=fmt1,
                        prompt_sha256=hashlib.sha256(fmt1.encode("utf-8")).hexdigest(),
                        max_semantic_sim_to_answer=chosen_ans_sim,
                        question_topic_similarity=chosen_q_sim,
                    )
                )

            # C3: topically related non-answer-bearing passage (best topic similarity passing leakage check)
            if q_sim is not None:
                top_candidates = np.argsort(-q_sim[qi])
                for cand_pi in top_candidates:
                    ci = int(cand_pi)
                    if ci == chosen_p_idx:
                        continue
                    q_s3 = float(q_sim[qi, ci])
                    a_s3 = float(a_sim[qi, ci]) if a_sim is not None else None
                    if q_s3 < min_c3_topic_sim:
                        break
                    clean3, _ = check_answer_and_instruction_leakage(
                        passages[ci].text,
                        aliases=aliases,
                        question_text=q_text,
                        answer_similarity=a_s3,
                        max_answer_similarity=max_answer_sim,
                    )
                    if clean3:
                        c3_p = passages[ci]
                        uc3, fmt3, ctx3, tot3, qs3, qe3 = format_prompt_with_spans(
                            tokenizer=tokenizer,
                            system_prompt=system_prompt,
                            question=q_text,
                            context_text=c3_p.text,
                            placement="prefix",
                        )
                        records.append(
                            PairedPromptRecord(
                                question_id=qid,
                                condition="C3",
                                passage_id=c3_p.passage_id,
                                article_title=c3_p.article_title,
                                context_token_count=ctx3,
                                total_prompt_tokens=tot3,
                                question_token_start=qs3,
                                question_token_end=qe3,
                                user_content=uc3,
                                formatted_prompt=fmt3,
                                prompt_sha256=hashlib.sha256(fmt3.encode("utf-8")).hexdigest(),
                                max_semantic_sim_to_answer=a_s3,
                                question_topic_similarity=q_s3,
                            )
                        )
                        break

    return records
