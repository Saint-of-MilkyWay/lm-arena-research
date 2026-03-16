"""Comparison / judge engine (Layer 3, part 1).

Provides deterministic heuristic comparison as the always-available fallback,
plus an optional API-based judge when an API key is configured.
"""

from __future__ import annotations

import json
import math
import os
import re
import textwrap
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import db
from .models import Comparison, Response


# ---------------------------------------------------------------------------
# Heuristic scoring dimensions
# ---------------------------------------------------------------------------


@dataclass
class DimensionScore:
    name: str
    score_a: float
    score_b: float
    note: str = ""


def _word_count(text: str) -> int:
    return len(text.split())


def _sentence_count(text: str) -> int:
    return max(1, len(re.split(r"[.!?]+", text.strip())) - 1) if text.strip() else 0


def _unique_word_ratio(text: str) -> float:
    words = [w.lower() for w in re.findall(r"\w+", text)]
    if not words:
        return 0.0
    return len(set(words)) / len(words)


def _code_block_count(text: str) -> int:
    return len(re.findall(r"```", text)) // 2


def _has_structure(text: str) -> bool:
    """Check for headings, bullet points, numbered lists."""
    return bool(re.search(r"(^#{1,3}\s|^\s*[-*]\s|^\s*\d+[.)]\s)", text, re.MULTILINE))


def _specificity_score(text: str) -> float:
    """Rough heuristic: more numbers / technical terms = more specific."""
    numbers = len(re.findall(r"\b\d+\.?\d*\b", text))
    tech_terms = len(
        re.findall(
            r"\b(?:algorithm|function|parameter|variable|API|endpoint|database|query|schema|"
            r"latency|throughput|complexity|O\(|log\s*n|benchmark|metric|precision|recall)\b",
            text,
            re.IGNORECASE,
        )
    )
    word_c = max(1, _word_count(text))
    return min(1.0, (numbers + tech_terms) / word_c * 10)


# ---------------------------------------------------------------------------
# Heuristic comparison
# ---------------------------------------------------------------------------


def heuristic_compare(
    response_a: Response, response_b: Response
) -> Tuple[str, List[DimensionScore], str]:
    """Compare two responses using deterministic heuristics.

    Returns (winner, dimension_scores, reasoning) where winner is "a", "b", or "tie".
    """
    dims: List[DimensionScore] = []

    # --- Length / thoroughness (normalized, mild preference for longer) ---
    wc_a, wc_b = _word_count(response_a.text), _word_count(response_b.text)
    max_wc = max(wc_a, wc_b, 1)
    dims.append(
        DimensionScore(
            "thoroughness",
            score_a=wc_a / max_wc,
            score_b=wc_b / max_wc,
            note=f"word counts: A={wc_a}, B={wc_b}",
        )
    )

    # --- Vocabulary richness ---
    ur_a, ur_b = (
        _unique_word_ratio(response_a.text),
        _unique_word_ratio(response_b.text),
    )
    dims.append(
        DimensionScore(
            "vocabulary_richness",
            score_a=ur_a,
            score_b=ur_b,
            note=f"unique ratios: A={ur_a:.2f}, B={ur_b:.2f}",
        )
    )

    # --- Structure ---
    struct_a = 1.0 if _has_structure(response_a.text) else 0.3
    struct_b = 1.0 if _has_structure(response_b.text) else 0.3
    dims.append(
        DimensionScore(
            "structure",
            score_a=struct_a,
            score_b=struct_b,
            note="presence of headings / lists / formatting",
        )
    )

    # --- Specificity ---
    sp_a, sp_b = (
        _specificity_score(response_a.text),
        _specificity_score(response_b.text),
    )
    dims.append(
        DimensionScore(
            "specificity",
            score_a=sp_a,
            score_b=sp_b,
            note=f"specificity: A={sp_a:.2f}, B={sp_b:.2f}",
        )
    )

    # --- Code examples ---
    cc_a, cc_b = _code_block_count(response_a.text), _code_block_count(response_b.text)
    max_cc = max(cc_a, cc_b, 1)
    dims.append(
        DimensionScore(
            "code_examples",
            score_a=cc_a / max_cc,
            score_b=cc_b / max_cc,
            note=f"code blocks: A={cc_a}, B={cc_b}",
        )
    )

    # --- Aggregate ---
    weights = {
        "thoroughness": 0.20,
        "vocabulary_richness": 0.15,
        "structure": 0.20,
        "specificity": 0.25,
        "code_examples": 0.20,
    }

    total_a = sum(d.score_a * weights.get(d.name, 0.2) for d in dims)
    total_b = sum(d.score_b * weights.get(d.name, 0.2) for d in dims)

    # Determine winner with a small tie margin
    tie_margin = 0.03
    if abs(total_a - total_b) < tie_margin:
        winner = "tie"
    elif total_a > total_b:
        winner = "a"
    else:
        winner = "b"

    reasoning_lines = [f"Heuristic comparison (A={total_a:.3f}, B={total_b:.3f}):"]
    for d in dims:
        reasoning_lines.append(
            f"  {d.name}: A={d.score_a:.2f} B={d.score_b:.2f} (w={weights.get(d.name, 0.2)}) -- {d.note}"
        )
    reasoning_lines.append(f"Winner: {winner}")
    reasoning = "\n".join(reasoning_lines)

    return winner, dims, reasoning


# ---------------------------------------------------------------------------
# Optional API judge (works only if OPENAI_API_KEY is set)
# ---------------------------------------------------------------------------


def _api_judge_available() -> bool:
    """Return True only when usable API credentials are configured.

    Checks for OPENAI_API_KEY or KIMI_API_KEY in the environment.
    Without a valid key the API judge will always fail, so we fall back
    to the deterministic heuristic engine instead.
    """
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    kimi_key = os.environ.get("KIMI_API_KEY", "").strip()
    if kimi_key and kimi_key.startswith("sk-"):
        return True
    if openai_key:
        return True
    return False


def api_judge_compare(
    prompt_text: str, response_a: Response, response_b: Response
) -> Tuple[str, str]:
    """Use an LLM as judge. Returns (winner, reasoning)."""
    try:
        import openai  # type: ignore
    except ImportError:
        return "tie", "openai package not installed; falling back."

    # Try Kimi if key provided, otherwise fallback to OpenAI/System
    client = None
    model = os.environ.get("LM_ARENA_JUDGE_MODEL", "gpt-4o-mini")
    kimi_key = os.environ.get("KIMI_API_KEY", "")
    if kimi_key and kimi_key.startswith("sk-"):
        try:
            client = openai.OpenAI(
                api_key=kimi_key, base_url="https://api.moonshot.cn/v1"
            )
            model = os.environ.get("LM_ARENA_JUDGE_MODEL", "moonshot-v1-8k")
        except Exception:
            client = None

    if client is None:
        client = openai.OpenAI()
        model = os.environ.get("LM_ARENA_JUDGE_MODEL", "gpt-4o-mini")

    judge_prompt = textwrap.dedent(f"""\
        You are an impartial judge comparing two AI responses to the same prompt.

        ## Prompt
        {prompt_text}

        ## Response A (model: {response_a.model_name})
        {response_a.text[:3000]}

        ## Response B (model: {response_b.model_name})
        {response_b.text[:3000]}

        Evaluate on: accuracy, helpfulness, clarity, depth.
        Reply with EXACTLY one JSON object:
        {{"winner": "a" | "b" | "tie", "reasoning": "<brief explanation>"}}
    """)

    try:
        completion = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": judge_prompt}],
            temperature=0.0,
            max_tokens=500,
        )
        raw = (completion.choices[0].message.content or "").strip()
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group())
            return data.get("winner", "tie"), data.get("reasoning", raw)
    except Exception as e:
        # Final fallback: use heuristic winner but label as API error
        winner, _, h_reasoning = heuristic_compare(response_a, response_b)
        return (
            winner,
            f"API judge failed ({e}). Falling back to heuristic: {h_reasoning}",
        )

    return "tie", "Could not parse judge response."


# ---------------------------------------------------------------------------
# High-level compare function
# ---------------------------------------------------------------------------


def compare_responses(
    prompt_id: int,
    response_a_id: int,
    response_b_id: int,
    db_path: str = db.DEFAULT_DB_PATH,
    force_heuristic: bool = False,
) -> Comparison:
    """Compare two responses and persist the result.

    Uses API judge if available and not force_heuristic, otherwise heuristic.
    """
    ra = db.get_response(response_a_id, db_path)
    rb = db.get_response(response_b_id, db_path)
    prompt = db.get_prompt(prompt_id, db_path)

    if ra is None or rb is None or prompt is None:
        raise ValueError("Response or prompt not found.")

    if not force_heuristic and _api_judge_available():
        winner, reasoning = api_judge_compare(prompt.text, ra, rb)
        method = "api_judge"
        scores_json = "{}"
    else:
        winner, dims, reasoning = heuristic_compare(ra, rb)
        method = "heuristic"
        scores_json = json.dumps(
            {d.name: {"a": round(d.score_a, 3), "b": round(d.score_b, 3)} for d in dims}
        )

    comp = db.create_comparison(
        prompt_id=prompt_id,
        response_a_id=response_a_id,
        response_b_id=response_b_id,
        winner=winner,
        method=method,
        reasoning=reasoning,
        scores_json=scores_json,
        db_path=db_path,
    )
    return comp


def compare_all_for_prompt(
    prompt_id: int,
    db_path: str = db.DEFAULT_DB_PATH,
    force_heuristic: bool = False,
) -> List[Comparison]:
    """Compare every unique pair of responses for a prompt."""
    responses = db.list_responses(prompt_id, db_path)
    comparisons = []
    for i in range(len(responses)):
        for j in range(i + 1, len(responses)):
            rid_a = responses[i].id
            rid_b = responses[j].id
            assert rid_a is not None and rid_b is not None
            comp = compare_responses(prompt_id, rid_a, rid_b, db_path, force_heuristic)
            comparisons.append(comp)
    return comparisons
