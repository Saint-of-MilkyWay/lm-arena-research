"""Hypothesis refinement engine (Layer 3, part 2).

Analyses comparison results and generates refinement suggestions.
Works fully locally with deterministic logic; optionally calls an LLM for
richer suggestions if an API key is present.
"""

from __future__ import annotations

import json
import os
import re
import textwrap
from typing import Dict, List, Optional, Tuple

from . import db
from .models import Comparison, Hypothesis, Refinement


# ---------------------------------------------------------------------------
# Local / deterministic refinement
# ---------------------------------------------------------------------------


def _gather_evidence(hypothesis_id: int, db_path: str) -> Tuple[Hypothesis, List[dict]]:
    """Collect all comparison evidence relevant to a hypothesis's session."""
    hyp = db.get_hypothesis(hypothesis_id, db_path)
    if hyp is None:
        raise ValueError(f"Hypothesis {hypothesis_id} not found.")

    prompts = db.list_prompts(hyp.session_id, db_path)
    evidence: List[dict] = []

    for p in prompts:
        assert p.id is not None
        comparisons = db.list_comparisons(p.id, db_path)
        for c in comparisons:
            ra = db.get_response(c.response_a_id, db_path)
            rb = db.get_response(c.response_b_id, db_path)
            evidence.append(
                {
                    "prompt_id": p.id,
                    "prompt_text": p.text[:200],
                    "model_a": ra.model_name if ra else "?",
                    "model_b": rb.model_name if rb else "?",
                    "winner": c.winner,
                    "method": c.method,
                    "reasoning": c.reasoning[:300],
                    "scores": c.scores_json,
                }
            )

    return hyp, evidence


def _summarize_evidence(evidence: List[dict]) -> str:
    """Build a concise text summary of comparison evidence."""
    if not evidence:
        return "No comparisons recorded yet."

    model_wins: Dict[str, int] = {}
    model_losses: Dict[str, int] = {}
    model_ties: Dict[str, int] = {}

    for e in evidence:
        ma, mb = e["model_a"], e["model_b"]
        for m in (ma, mb):
            model_wins.setdefault(m, 0)
            model_losses.setdefault(m, 0)
            model_ties.setdefault(m, 0)

        if e["winner"] == "a":
            model_wins[ma] += 1
            model_losses[mb] += 1
        elif e["winner"] == "b":
            model_wins[mb] += 1
            model_losses[ma] += 1
        else:
            model_ties[ma] += 1
            model_ties[mb] += 1

    lines = [f"Evidence from {len(evidence)} comparison(s):"]
    for m in sorted(model_wins.keys()):
        lines.append(
            f"  {m}: {model_wins[m]}W / {model_losses.get(m, 0)}L / {model_ties.get(m, 0)}T"
        )

    # Dimension aggregates if heuristic scores are available
    dim_totals_a: Dict[str, float] = {}
    dim_totals_b: Dict[str, float] = {}
    dim_count: Dict[str, int] = {}

    for e in evidence:
        try:
            scores = (
                json.loads(e["scores"]) if isinstance(e["scores"], str) else e["scores"]
            )
        except (json.JSONDecodeError, TypeError):
            continue
        for dim, vals in scores.items():
            if isinstance(vals, dict):
                dim_totals_a[dim] = dim_totals_a.get(dim, 0) + vals.get("a", 0)
                dim_totals_b[dim] = dim_totals_b.get(dim, 0) + vals.get("b", 0)
                dim_count[dim] = dim_count.get(dim, 0) + 1

    if dim_totals_a:
        lines.append("  Average dimension scores across comparisons:")
        for dim in sorted(dim_totals_a.keys()):
            n = dim_count[dim]
            avg_a = dim_totals_a[dim] / n
            avg_b = dim_totals_b[dim] / n
            lines.append(f"    {dim}: avg_a={avg_a:.2f}, avg_b={avg_b:.2f}")

    return "\n".join(lines)


def local_refine(hypothesis_id: int, db_path: str) -> Tuple[str, str]:
    """Generate a refinement suggestion purely from local heuristics.

    Returns (suggestion, evidence_summary).
    """
    hyp, evidence = _gather_evidence(hypothesis_id, db_path)
    summary = _summarize_evidence(evidence)

    if not evidence:
        suggestion = (
            "Not enough comparison data to refine this hypothesis. "
            "Add more prompts, collect responses, and run comparisons first."
        )
        return suggestion, summary

    # Identify patterns
    model_wins: Dict[str, int] = {}
    for e in evidence:
        if e["winner"] == "a":
            model_wins[e["model_a"]] = model_wins.get(e["model_a"], 0) + 1
        elif e["winner"] == "b":
            model_wins[e["model_b"]] = model_wins.get(e["model_b"], 0) + 1

    best_model = max(model_wins, key=lambda k: model_wins[k]) if model_wins else None
    n_comparisons = len(evidence)

    parts = []
    parts.append(f"Based on {n_comparisons} comparison(s):")

    if best_model:
        parts.append(
            f"- Model '{best_model}' performed best overall ({model_wins[best_model]} wins). "
            f"Consider refining the hypothesis to account for this model's strengths."
        )

    # Look at dimension-level patterns
    try:
        dim_advantages: Dict[str, str] = {}
        for e in evidence:
            scores = (
                json.loads(e["scores"]) if isinstance(e["scores"], str) else e["scores"]
            )
            if not isinstance(scores, dict):
                continue
            for dim, vals in scores.items():
                if isinstance(vals, dict):
                    if vals.get("a", 0) > vals.get("b", 0) + 0.1:
                        dim_advantages[dim] = dim_advantages.get(dim, "") + "a"
                    elif vals.get("b", 0) > vals.get("a", 0) + 0.1:
                        dim_advantages[dim] = dim_advantages.get(dim, "") + "b"
        for dim, trend in dim_advantages.items():
            a_count = trend.count("a")
            b_count = trend.count("b")
            if a_count > b_count:
                parts.append(
                    f"- Dimension '{dim}' consistently favored the first response."
                )
            elif b_count > a_count:
                parts.append(
                    f"- Dimension '{dim}' consistently favored the second response."
                )
    except Exception:
        pass

    parts.append(
        "- Consider narrowing the hypothesis to focus on the dimensions where "
        "the difference is most pronounced."
    )
    parts.append(
        "- Try adding more diverse prompts to test edge cases of the hypothesis."
    )

    suggestion = "\n".join(parts)
    return suggestion, summary


# ---------------------------------------------------------------------------
# Optional API-powered refinement
# ---------------------------------------------------------------------------


def api_refine(hypothesis_id: int, db_path: str) -> Tuple[str, str]:
    """Use an LLM to generate a richer refinement suggestion."""
    try:
        import openai  # type: ignore
    except ImportError:
        return local_refine(hypothesis_id, db_path)

    hyp, evidence = _gather_evidence(hypothesis_id, db_path)
    summary = _summarize_evidence(evidence)

    if not evidence:
        return local_refine(hypothesis_id, db_path)

    prompt_text = textwrap.dedent(f"""\
        You are a research assistant helping refine a hypothesis about LLM behavior.

        ## Current Hypothesis
        {hyp.text}

        ## Comparison Evidence
        {summary}

        Based on this evidence, suggest a refined or more specific hypothesis.
        Be concrete and actionable. Include what new prompts could help test the refinement.
    """)

    try:
        client = openai.OpenAI()
        completion = client.chat.completions.create(
            model=os.environ.get("LM_ARENA_JUDGE_MODEL", "gpt-4o-mini"),
            messages=[{"role": "user", "content": prompt_text}],
            temperature=0.3,
            max_tokens=800,
        )
        suggestion = completion.choices[0].message.content.strip()
        return suggestion, summary
    except Exception as e:
        # Fall back to local
        local_sug, _ = local_refine(hypothesis_id, db_path)
        return f"{local_sug}\n\n(API refinement failed: {e})", summary


# ---------------------------------------------------------------------------
# High-level refine function
# ---------------------------------------------------------------------------


def refine_hypothesis(
    hypothesis_id: int,
    db_path: str = db.DEFAULT_DB_PATH,
    force_local: bool = False,
) -> Refinement:
    """Generate and persist a refinement suggestion.

    Uses API if available, otherwise local heuristics.
    """
    if not force_local and os.environ.get("OPENAI_API_KEY"):
        suggestion, evidence_summary = api_refine(hypothesis_id, db_path)
    else:
        suggestion, evidence_summary = local_refine(hypothesis_id, db_path)

    ref = db.create_refinement(
        hypothesis_id=hypothesis_id,
        suggestion=suggestion,
        evidence_summary=evidence_summary,
        db_path=db_path,
    )
    return ref
