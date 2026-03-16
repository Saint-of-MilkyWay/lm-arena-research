"""Tests for the refinement engine."""

from __future__ import annotations

import pytest

from lm_arena_research import db
from lm_arena_research.compare import compare_all_for_prompt
from lm_arena_research.refine import local_refine, refine_hypothesis


@pytest.fixture
def tmp_db(tmp_path):
    path = str(tmp_path / "test.db")
    db.init_db(path)
    return path


@pytest.fixture
def populated_db(tmp_db):
    """Create a session with prompts, responses, and comparisons."""
    s = db.create_session("S", db_path=tmp_db)
    h = db.create_hypothesis(s.id, "Model A is better at code", db_path=tmp_db)
    p = db.create_prompt(s.id, "Write a sort function", db_path=tmp_db)

    db.create_response(
        p.id, "model-a", "def sort(lst):\n    return sorted(lst)", db_path=tmp_db
    )
    db.create_response(
        p.id,
        "model-b",
        '# Sort Function\n\n```python\ndef sort(lst: list) -> list:\n    """Sort a list."""\n    return sorted(lst)\n```\n\nThis uses Python\'s built-in Timsort.',
        db_path=tmp_db,
    )

    compare_all_for_prompt(p.id, tmp_db, force_heuristic=True)
    return tmp_db, h.id


class TestLocalRefine:
    def test_no_evidence(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        h = db.create_hypothesis(s.id, "Some hypothesis", db_path=tmp_db)
        suggestion, summary = local_refine(h.id, tmp_db)
        assert "Not enough" in suggestion

    def test_with_evidence(self, populated_db):
        db_path, hyp_id = populated_db
        suggestion, summary = local_refine(hyp_id, db_path)
        assert "comparison" in suggestion.lower()
        assert "Evidence from" in summary

    def test_nonexistent_hypothesis(self, tmp_db):
        with pytest.raises(ValueError):
            local_refine(999, tmp_db)


class TestRefineHypothesis:
    def test_persists_refinement(self, populated_db):
        db_path, hyp_id = populated_db
        ref = refine_hypothesis(hyp_id, db_path, force_local=True)
        assert ref.id is not None
        assert ref.hypothesis_id == hyp_id
        assert ref.suggestion != ""

        # Check it was persisted
        refs = db.list_refinements(hyp_id, db_path)
        assert len(refs) == 1
