"""Session export to Markdown."""

from __future__ import annotations

from typing import Optional

from . import db


def export_session_markdown(session_id: int, db_path: str = db.DEFAULT_DB_PATH) -> str:
    """Export an entire session as a Markdown document."""
    session = db.get_session(session_id, db_path)
    if session is None:
        raise ValueError(f"Session {session_id} not found.")

    lines = []
    lines.append(f"# Session: {session.name}")
    lines.append(f"*Created: {session.created_at}*\n")
    if session.description:
        lines.append(f"> {session.description}\n")

    # Hypotheses
    hypotheses = db.list_hypotheses(session_id, db_path)
    if hypotheses:
        lines.append("## Hypotheses\n")
        for h in hypotheses:
            parent = f" (refined from #{h.parent_id})" if h.parent_id else ""
            lines.append(f"### Hypothesis #{h.id} (v{h.version}){parent}")
            lines.append(f"{h.text}\n")

            # Refinements for this hypothesis
            assert h.id is not None
            refinements = db.list_refinements(h.id, db_path)
            if refinements:
                lines.append(f"#### Refinements for Hypothesis #{h.id}\n")
                for r in refinements:
                    lines.append(f"**Suggestion:** {r.suggestion}\n")
                    if r.evidence_summary:
                        lines.append(
                            f"<details><summary>Evidence</summary>\n\n```\n{r.evidence_summary}\n```\n</details>\n"
                        )

    # Prompts and Responses
    prompts = db.list_prompts(session_id, db_path)
    if prompts:
        lines.append("## Prompts & Responses\n")
        for p in prompts:
            assert p.id is not None
            cat = f" [{p.category}]" if p.category else ""
            lines.append(f"### Prompt #{p.id}{cat}")
            lines.append(f"```\n{p.text}\n```\n")

            responses = db.list_responses(p.id, db_path)
            if responses:
                for resp in responses:
                    lines.append(
                        f"#### Response from `{resp.model_name}` (#{resp.id}, source: {resp.source})"
                    )
                    lines.append(f"```\n{resp.text}\n```\n")

            comparisons = db.list_comparisons(p.id, db_path)
            if comparisons:
                lines.append(f"#### Comparisons for Prompt #{p.id}\n")
                lines.append("| # | Response A | Response B | Winner | Method |")
                lines.append("|---|-----------|-----------|--------|--------|")
                for c in comparisons:
                    lines.append(
                        f"| {c.id} | #{c.response_a_id} | #{c.response_b_id} | {c.winner} | {c.method} |"
                    )
                lines.append("")
                for c in comparisons:
                    if c.reasoning:
                        lines.append(
                            f"<details><summary>Comparison #{c.id} reasoning</summary>\n\n```\n{c.reasoning}\n```\n</details>\n"
                        )

    lines.append("---\n*Exported by LM Arena Research Orchestration Tool*")
    return "\n".join(lines)
