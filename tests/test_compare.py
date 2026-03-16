"""Tests for the comparison engine."""

from __future__ import annotations

import json
import os

import pytest

from lm_arena_research import db
from lm_arena_research.compare import (
    DimensionScore,
    _api_judge_available,
    compare_all_for_prompt,
    compare_responses,
    heuristic_compare,
)
from lm_arena_research.models import Response


@pytest.fixture
def tmp_db(tmp_path):
    path = str(tmp_path / "test.db")
    db.init_db(path)
    return path


class TestHeuristicCompare:
    def test_longer_response_scores_higher_thoroughness(self):
        ra = Response(text="Short answer.")
        rb = Response(
            text="This is a much longer and more detailed answer that covers multiple aspects of the question with examples and explanations."
        )
        winner, dims, reasoning = heuristic_compare(ra, rb)

        thoroughness = next(d for d in dims if d.name == "thoroughness")
        assert thoroughness.score_b > thoroughness.score_a

    def test_structured_response_scores_higher(self):
        ra = Response(
            text="Just a plain text answer with no formatting at all and no structure whatsoever in the entire response."
        )
        rb = Response(
            text="# Answer\n\n- Point one about the topic\n- Point two about the topic\n- Point three about the topic\n\nThis is well structured."
        )
        winner, dims, reasoning = heuristic_compare(ra, rb)

        structure = next(d for d in dims if d.name == "structure")
        assert structure.score_b > structure.score_a

    def test_identical_responses_tie(self):
        text = "This is a reasonably long response with some content about the topic."
        ra = Response(text=text)
        rb = Response(text=text)
        winner, dims, reasoning = heuristic_compare(ra, rb)
        assert winner == "tie"

    def test_returns_reasoning(self):
        ra = Response(text="Answer A with some content.")
        rb = Response(text="Answer B with some content.")
        winner, dims, reasoning = heuristic_compare(ra, rb)
        assert "Heuristic comparison" in reasoning


class TestApiJudgeAvailable:
    """Verify that _api_judge_available correctly gates on real credentials."""

    def test_unavailable_when_no_keys(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("KIMI_API_KEY", raising=False)
        assert _api_judge_available() is False

    def test_unavailable_when_keys_empty(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "")
        monkeypatch.setenv("KIMI_API_KEY", "")
        assert _api_judge_available() is False

    def test_unavailable_when_keys_whitespace(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "   ")
        monkeypatch.setenv("KIMI_API_KEY", "   ")
        assert _api_judge_available() is False

    def test_available_with_openai_key(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key-1234")
        monkeypatch.delenv("KIMI_API_KEY", raising=False)
        assert _api_judge_available() is True

    def test_available_with_kimi_key(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.setenv("KIMI_API_KEY", "sk-kimi-test-1234")
        assert _api_judge_available() is True

    def test_kimi_key_requires_sk_prefix(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.setenv("KIMI_API_KEY", "not-a-sk-key")
        assert _api_judge_available() is False


class TestCompareResponses:
    def test_compare_and_persist(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test prompt", db_path=tmp_db)
        ra = db.create_response(p.id, "model-a", "Short answer.", db_path=tmp_db)
        rb = db.create_response(
            p.id,
            "model-b",
            "# Detailed Answer\n\n- Point 1 with explanation\n- Point 2 with code example\n\n```python\nprint('hello')\n```",
            db_path=tmp_db,
        )

        comp = compare_responses(p.id, ra.id, rb.id, tmp_db, force_heuristic=True)
        assert comp.id is not None
        assert comp.method == "heuristic"
        assert comp.winner in ("a", "b", "tie")

        # Check it was persisted
        comps = db.list_comparisons(p.id, tmp_db)
        assert len(comps) == 1

    def test_compare_all_for_prompt(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test", db_path=tmp_db)
        db.create_response(p.id, "a", "Response A text here", db_path=tmp_db)
        db.create_response(p.id, "b", "Response B text here", db_path=tmp_db)
        db.create_response(p.id, "c", "Response C text here", db_path=tmp_db)

        comps = compare_all_for_prompt(p.id, tmp_db, force_heuristic=True)
        # 3 responses -> 3 pairs: (a,b), (a,c), (b,c)
        assert len(comps) == 3

    def test_compare_uses_heuristic_without_api_keys(self, tmp_db, monkeypatch):
        """Core regression test: compare works locally without any API keys."""
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("KIMI_API_KEY", raising=False)

        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Explain recursion", db_path=tmp_db)
        ra = db.create_response(
            p.id, "model-a", "Recursion is calling itself.", db_path=tmp_db
        )
        rb = db.create_response(
            p.id,
            "model-b",
            "# Recursion\n\nRecursion is a technique where a function calls itself "
            "to solve smaller instances of the same problem.\n\n"
            "## Example\n\n```python\ndef factorial(n):\n    if n <= 1:\n        return 1\n"
            "    return n * factorial(n - 1)\n```\n\n"
            "Key properties:\n- Base case to terminate\n- Recursive step that reduces the problem",
            db_path=tmp_db,
        )

        # Should use heuristic (not attempt API) when no keys are set
        comp = compare_responses(p.id, ra.id, rb.id, tmp_db)
        assert comp.id is not None
        assert comp.method == "heuristic"
        assert comp.winner in ("a", "b", "tie")
        assert "Heuristic comparison" in comp.reasoning

    def test_compare_all_uses_heuristic_without_api_keys(self, tmp_db, monkeypatch):
        """compare_all_for_prompt also falls back to heuristic without keys."""
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("KIMI_API_KEY", raising=False)

        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test", db_path=tmp_db)
        db.create_response(p.id, "a", "Response A text here.", db_path=tmp_db)
        db.create_response(p.id, "b", "Response B text here.", db_path=tmp_db)

        comps = compare_all_for_prompt(p.id, tmp_db)
        assert len(comps) == 1
        assert comps[0].method == "heuristic"
