"""Tests for the ingestion layer and CLI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from lm_arena_research import db
from lm_arena_research.ingest import (
    add_manual_response,
    import_batch_from_directory,
    import_response_from_file,
)


@pytest.fixture
def tmp_db(tmp_path):
    path = str(tmp_path / "test.db")
    db.init_db(path)
    return path


class TestFileImport:
    def test_import_single_file(self, tmp_db, tmp_path):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test prompt", db_path=tmp_db)

        resp_file = tmp_path / "response.txt"
        resp_file.write_text("This is the model response.\nWith multiple lines.")

        r = import_response_from_file(str(resp_file), p.id, "test-model", tmp_db)
        assert r.id is not None
        assert r.source == "file_import"
        assert "model response" in r.text
        assert "source_file" in r.metadata

    def test_import_nonexistent_file(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test", db_path=tmp_db)
        with pytest.raises(FileNotFoundError):
            import_response_from_file("/nonexistent/file.txt", p.id, "m", tmp_db)

    def test_import_batch(self, tmp_db, tmp_path):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test", db_path=tmp_db)

        resp_dir = tmp_path / "responses"
        resp_dir.mkdir()
        (resp_dir / "gpt4_response.txt").write_text("GPT-4 answer")
        (resp_dir / "claude_response.txt").write_text("Claude answer")
        (resp_dir / "ignored.json").write_text("{}")  # Should be skipped

        results = import_batch_from_directory(str(resp_dir), p.id, db_path=tmp_db)
        assert len(results) == 2
        names = {r.model_name for r in results}
        assert "gpt4" in names
        assert "claude" in names


class TestManualCapture:
    def test_add_manual(self, tmp_db):
        s = db.create_session("S", db_path=tmp_db)
        p = db.create_prompt(s.id, "Test", db_path=tmp_db)
        r = add_manual_response(p.id, "my-model", "  The answer is 42.  ", tmp_db)
        assert r.text == "The answer is 42."
        assert r.source == "manual"


class TestCLI:
    def _run(self, *args, db_path=None):
        cmd = [sys.executable, "-m", "lm_arena_research"]
        if db_path:
            cmd.extend(["--db", db_path])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30)

    def test_help(self):
        result = self._run("--help")
        assert result.returncode == 0
        assert (
            "hypothesis" in result.stdout.lower()
            or "Available commands" in result.stdout
        )

    def test_init_db(self, tmp_path):
        db_path = str(tmp_path / "cli_test.db")
        result = self._run("init-db", db_path=db_path)
        assert result.returncode == 0
        assert "initialized" in result.stdout.lower()

    def test_demo(self, tmp_path):
        db_path = str(tmp_path / "demo.db")
        result = self._run("demo", db_path=db_path)
        assert result.returncode == 0
        assert "Demo data loaded" in result.stdout

    def test_full_workflow(self, tmp_path):
        db_path = str(tmp_path / "workflow.db")

        # init
        self._run("init-db", db_path=db_path)

        # create session
        result = self._run("new-session", "--name", "Test", db_path=db_path)
        assert result.returncode == 0
        assert "Session #1" in result.stdout

        # list sessions
        result = self._run("list-sessions", db_path=db_path)
        assert "Test" in result.stdout

        # add hypothesis
        result = self._run(
            "new-hypothesis",
            "--session-id",
            "1",
            "--text",
            "GPT-4 > Claude at math",
            db_path=db_path,
        )
        assert result.returncode == 0

        # add prompt
        result = self._run(
            "add-prompt",
            "--session-id",
            "1",
            "--text",
            "Solve x^2 = 4",
            db_path=db_path,
        )
        assert result.returncode == 0

        # add responses
        self._run(
            "add-response",
            "--prompt-id",
            "1",
            "--model",
            "gpt-4",
            "--text",
            "x = 2 or x = -2",
            db_path=db_path,
        )
        self._run(
            "add-response",
            "--prompt-id",
            "1",
            "--model",
            "claude",
            "--text",
            "The solutions are x=2 and x=-2.\n\nWe can verify: 2^2=4 and (-2)^2=4.",
            db_path=db_path,
        )

        # compare
        result = self._run("compare-prompt", "--prompt-id", "1", db_path=db_path)
        assert result.returncode == 0
        assert "Winner" in result.stdout

        # export
        result = self._run("export-session", "--session-id", "1", db_path=db_path)
        assert result.returncode == 0
        assert "# Session" in result.stdout
