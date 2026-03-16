"""Tests for the database layer."""

from __future__ import annotations

import os
import tempfile

import pytest

from lm_arena_research import db
from lm_arena_research.models import Session, Hypothesis, Prompt, Response, Comparison


@pytest.fixture
def tmp_db(tmp_path):
    """Provide a temporary database path and initialize it."""
    path = str(tmp_path / "test.db")
    db.init_db(path)
    return path


class TestInitDb:
    def test_creates_file(self, tmp_path):
        path = str(tmp_path / "new.db")
        assert not os.path.exists(path)
        db.init_db(path)
        assert os.path.exists(path)

    def test_idempotent(self, tmp_db):
        # Calling init_db again should not raise
        db.init_db(tmp_db)


class TestSessions:
    def test_create_and_list(self, tmp_db):
        s = db.create_session("Test Session", "A description", tmp_db)
        assert s.id is not None
        assert s.name == "Test Session"

        sessions = db.list_sessions(tmp_db)
        assert len(sessions) == 1
        assert sessions[0].id == s.id

    def test_get_session(self, tmp_db):
        s = db.create_session("S1", db_path=tmp_db)
        result = db.get_session(s.id, tmp_db)
        assert result is not None
        assert result.name == "S1"

    def test_get_nonexistent(self, tmp_db):
        assert db.get_session(999, tmp_db) is None


class TestHypotheses:
    def test_create_and_list(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        h = db.create_hypothesis(s.id, "Models X > Y at code", db_path=tmp_db)
        assert h.id is not None
        assert h.version == 1

        hyps = db.list_hypotheses(s.id, tmp_db)
        assert len(hyps) == 1

    def test_parent_chain(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        h1 = db.create_hypothesis(s.id, "Original", db_path=tmp_db)
        h2 = db.create_hypothesis(
            s.id, "Refined", version=2, parent_id=h1.id, db_path=tmp_db
        )
        assert h2.parent_id == h1.id


class TestPrompts:
    def test_create_and_list(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Write a sort function", "algorithms", tmp_db)
        assert p.id is not None

        prompts = db.list_prompts(s.id, tmp_db)
        assert len(prompts) == 1
        assert prompts[0].category == "algorithms"


class TestResponses:
    def test_create_and_list(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test prompt", db_path=tmp_db)
        r = db.create_response(p.id, "gpt-4", "Here is the answer...", db_path=tmp_db)
        assert r.id is not None
        assert r.source == "manual"

        responses = db.list_responses(p.id, tmp_db)
        assert len(responses) == 1


class TestComparisons:
    def test_create_and_list(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test", db_path=tmp_db)
        ra = db.create_response(p.id, "a", "Response A", db_path=tmp_db)
        rb = db.create_response(p.id, "b", "Response B", db_path=tmp_db)
        c = db.create_comparison(
            p.id, ra.id, rb.id, "a", "heuristic", "A was better", db_path=tmp_db
        )
        assert c.id is not None

        comps = db.list_comparisons(p.id, tmp_db)
        assert len(comps) == 1
        assert comps[0].winner == "a"


class TestRefinements:
    def test_create_and_list(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        h = db.create_hypothesis(s.id, "Test hyp", db_path=tmp_db)
        r = db.create_refinement(
            h.id, "Try narrowing scope", "evidence here", db_path=tmp_db
        )
        assert r.id is not None

        refs = db.list_refinements(h.id, tmp_db)
        assert len(refs) == 1
