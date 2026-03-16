"""Tests for the Layer 1 Arena capture adapter."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lm_arena_research import db
from lm_arena_research.arena import (
    ArenaBattle,
    ArenaSession,
    ArenaSessionStatus,
    SupervisedArenaAdapter,
    capture_and_store,
    end_arena_session,
    get_arena_session,
    import_auto_capture_json,
    import_battle_file,
    list_arena_sessions,
    open_arena,
    parse_battle_text,
    start_arena_session,
    store_battle,
    _active_sessions,
)


@pytest.fixture
def tmp_db(tmp_path):
    path = str(tmp_path / "test_arena.db")
    db.init_db(path)
    return path


@pytest.fixture(autouse=True)
def clear_sessions():
    """Clear in-memory arena sessions between tests."""
    _active_sessions.clear()
    yield
    _active_sessions.clear()


@pytest.fixture
def populated_db(tmp_db):
    """Create a session and prompt for testing."""
    s = db.create_session("Arena Test", "Testing arena capture", tmp_db)
    p = db.create_prompt(s.id, "Write a hello world program", "code", tmp_db)
    return tmp_db, s, p


# ---------------------------------------------------------------------------
# Parse battle text tests
# ---------------------------------------------------------------------------


class TestParseBattleText:
    def test_parse_labeled_format(self):
        text = """Prompt:
Write a hello world program

Model A:
print("Hello, World!")

Model B:
console.log("Hello, World!");
"""
        battle = parse_battle_text(text)
        assert "hello world" in battle.prompt_text.lower()
        assert "print" in battle.response_a
        assert "console.log" in battle.response_b
        assert battle.model_a == "arena-model-a"
        assert battle.model_b == "arena-model-b"

    def test_parse_labeled_format_assistant(self):
        text = """Prompt:
Explain recursion

Assistant A:
Recursion is when a function calls itself.

Assistant B:
Recursion is a technique where a function invokes itself to solve subproblems.
"""
        battle = parse_battle_text(text)
        assert "recursion" in battle.prompt_text.lower()
        assert "calls itself" in battle.response_a
        assert "invokes itself" in battle.response_b

    def test_parse_separator_format(self):
        text = """Write FizzBuzz
---
Here is FizzBuzz in Python:
for i in range(1, 101):
    if i % 15 == 0: print("FizzBuzz")
---
FizzBuzz solution:
for n in range(1, 101):
    print("Fizz"*(n%3==0) + "Buzz"*(n%5==0) or n)
"""
        battle = parse_battle_text(text)
        assert "FizzBuzz" in battle.prompt_text
        assert "range(1, 101)" in battle.response_a
        assert "Buzz" in battle.response_b

    def test_parse_double_newline_format(self):
        text = """What is 2+2?

The answer is 4.

Two plus two equals four. This is basic arithmetic."""
        battle = parse_battle_text(text)
        assert "2+2" in battle.prompt_text
        assert "answer is 4" in battle.response_a
        assert "basic arithmetic" in battle.response_b

    def test_parse_empty_text_raises(self):
        with pytest.raises(ValueError, match="Empty capture text"):
            parse_battle_text("")

    def test_parse_empty_whitespace_raises(self):
        with pytest.raises(ValueError, match="Empty capture text"):
            parse_battle_text("   \n   \n   ")

    def test_parse_single_block_fallback(self):
        text = "Just a single block of text with no structure."
        battle = parse_battle_text(text)
        # Should still return a battle, just with degraded parsing
        assert battle.raw_text == text
        assert battle.response_a == text

    def test_parse_preserves_raw_text(self):
        text = """Prompt:
Hello

Model A:
World A

Model B:
World B
"""
        battle = parse_battle_text(text)
        assert battle.raw_text == text.strip()

    def test_parse_model_reveal(self):
        text = """Prompt:
Test prompt

Model A:
Response from A

Model A is: gpt-4-turbo

Model B:
Response from B

Model B is: claude-3-opus
"""
        battle = parse_battle_text(text)
        assert battle.model_a == "gpt-4-turbo"
        assert battle.model_b == "claude-3-opus"
        assert battle.revealed is True


# ---------------------------------------------------------------------------
# Store battle tests
# ---------------------------------------------------------------------------


class TestStoreBattle:
    def test_store_battle_basic(self, populated_db):
        db_path, session, prompt = populated_db
        battle = ArenaBattle(
            prompt_text="Test prompt",
            response_a="Response A text",
            response_b="Response B text",
        )
        ra, rb = store_battle(battle, prompt.id, db_path)

        assert ra.id is not None
        assert rb.id is not None
        assert ra.source == "arena_capture"
        assert rb.source == "arena_capture"
        assert ra.model_name == "arena-model-a"
        assert rb.model_name == "arena-model-b"
        assert ra.text == "Response A text"
        assert rb.text == "Response B text"

        # Check metadata
        meta_a = json.loads(ra.metadata)
        assert meta_a["arena_capture"] is True
        assert meta_a["arena_side"] == "A"

        meta_b = json.loads(rb.metadata)
        assert meta_b["arena_side"] == "B"

    def test_store_battle_with_reveal(self, populated_db):
        db_path, session, prompt = populated_db
        battle = ArenaBattle(
            prompt_text="Test",
            response_a="A text",
            response_b="B text",
            model_a="gpt-4",
            model_b="claude-3",
            revealed=True,
            vote="a",
        )
        ra, rb = store_battle(battle, prompt.id, db_path)

        assert ra.model_name == "gpt-4"
        assert rb.model_name == "claude-3"

        meta_a = json.loads(ra.metadata)
        assert meta_a["arena_model_revealed"] == "gpt-4"
        assert meta_a["arena_vote"] == "a"

    def test_store_battle_nonexistent_prompt(self, tmp_db):
        battle = ArenaBattle(prompt_text="P", response_a="A", response_b="B")
        with pytest.raises(ValueError, match="Prompt #999 not found"):
            store_battle(battle, 999, tmp_db)

    def test_stored_responses_appear_in_list(self, populated_db):
        db_path, session, prompt = populated_db
        battle = ArenaBattle(prompt_text="P", response_a="A", response_b="B")
        store_battle(battle, prompt.id, db_path)

        responses = db.list_responses(prompt.id, db_path)
        assert len(responses) == 2
        sources = {r.source for r in responses}
        assert sources == {"arena_capture"}


# ---------------------------------------------------------------------------
# Capture and store integration
# ---------------------------------------------------------------------------


class TestCaptureAndStore:
    def test_capture_and_store_labeled(self, populated_db):
        db_path, session, prompt = populated_db
        text = """Prompt:
Write hello world

Model A:
print("Hello!")

Model B:
puts "Hello!"
"""
        battle, ra, rb = capture_and_store(text, prompt.id, db_path=db_path)

        assert ra.id is not None
        assert rb.id is not None
        assert ra.source == "arena_capture"
        assert "print" in ra.text
        assert "puts" in rb.text

    def test_capture_with_overrides(self, populated_db):
        db_path, session, prompt = populated_db
        text = """What is 1+1?

It's 2.

The answer is two."""
        battle, ra, rb = capture_and_store(
            text,
            prompt.id,
            vote="a",
            model_a="gpt-4",
            model_b="claude-3",
            db_path=db_path,
        )

        assert battle.vote == "a"
        assert battle.model_a == "gpt-4"
        assert battle.model_b == "claude-3"
        assert battle.revealed is True
        assert ra.model_name == "gpt-4"
        assert rb.model_name == "claude-3"

    def test_capture_updates_arena_session(self, populated_db):
        db_path, session, prompt = populated_db
        start_arena_session(session.id, db_path=db_path)

        text = """Prompt:
Test

Model A:
Response A

Model B:
Response B
"""
        capture_and_store(text, prompt.id, session_id=session.id, db_path=db_path)

        arena_session = get_arena_session(session.id)
        assert arena_session is not None
        assert len(arena_session.battles) == 1


# ---------------------------------------------------------------------------
# Arena session management tests
# ---------------------------------------------------------------------------


class TestArenaSession:
    def test_start_arena_session(self, populated_db):
        db_path, session, _ = populated_db
        arena_session = start_arena_session(session.id, "Test notes", db_path)

        assert arena_session.session_id == session.id
        assert arena_session.status == ArenaSessionStatus.ACTIVE.value
        assert arena_session.notes == "Test notes"
        assert len(arena_session.battles) == 0

    def test_start_session_nonexistent(self, tmp_db):
        with pytest.raises(ValueError, match="Research session #999 not found"):
            start_arena_session(999, db_path=tmp_db)

    def test_get_arena_session(self, populated_db):
        db_path, session, _ = populated_db
        start_arena_session(session.id, db_path=db_path)

        result = get_arena_session(session.id)
        assert result is not None
        assert result.session_id == session.id

    def test_get_nonexistent_session(self):
        result = get_arena_session(999)
        assert result is None

    def test_list_arena_sessions(self, populated_db):
        db_path, session, _ = populated_db
        assert len(list_arena_sessions()) == 0

        start_arena_session(session.id, db_path=db_path)
        assert len(list_arena_sessions()) == 1

    def test_end_arena_session(self, populated_db):
        db_path, session, _ = populated_db
        start_arena_session(session.id, db_path=db_path)

        result = end_arena_session(session.id)
        assert result is not None
        assert result.status == ArenaSessionStatus.COMPLETED.value

    def test_end_nonexistent_session(self):
        result = end_arena_session(999)
        assert result is None

    def test_arena_session_to_dict(self, populated_db):
        db_path, session, _ = populated_db
        arena_session = start_arena_session(session.id, db_path=db_path)
        d = arena_session.to_dict()
        assert d["session_id"] == session.id
        assert d["status"] == "active"
        assert d["battles_count"] == 0


# ---------------------------------------------------------------------------
# File import tests
# ---------------------------------------------------------------------------


class TestImportBattleFile:
    def test_import_battle_file(self, populated_db, tmp_path):
        db_path, session, prompt = populated_db
        battle_file = tmp_path / "battle.txt"
        battle_file.write_text("""Prompt:
Test prompt

Model A:
Alpha response

Model B:
Beta response
""")
        battle, ra, rb = import_battle_file(
            str(battle_file), prompt.id, db_path=db_path
        )
        assert ra.id is not None
        assert rb.id is not None
        assert "Alpha" in ra.text
        assert "Beta" in rb.text

    def test_import_nonexistent_file(self, populated_db):
        db_path, _, prompt = populated_db
        with pytest.raises(FileNotFoundError):
            import_battle_file("/nonexistent/battle.txt", prompt.id, db_path=db_path)


# ---------------------------------------------------------------------------
# SupervisedArenaAdapter tests
# ---------------------------------------------------------------------------


class TestSupervisedArenaAdapter:
    def test_capture_from_text(self, populated_db):
        db_path, _, prompt = populated_db
        adapter = SupervisedArenaAdapter()

        text = """Prompt:
Test

Model A:
Alpha

Model B:
Beta
"""
        responses = adapter.capture_from_text(text, prompt.id, db_path)
        assert len(responses) == 2
        assert responses[0].source == "arena_capture"
        assert responses[1].source == "arena_capture"

    def test_capture_from_file(self, populated_db, tmp_path):
        db_path, _, prompt = populated_db
        adapter = SupervisedArenaAdapter()

        battle_file = tmp_path / "battle.txt"
        battle_file.write_text("""Prompt:
File test

Model A:
File Alpha

Model B:
File Beta
""")
        responses = adapter.capture_from_file(str(battle_file), prompt.id, db_path)
        assert len(responses) == 2


# ---------------------------------------------------------------------------
# ArenaBattle dataclass tests
# ---------------------------------------------------------------------------


class TestArenaBattle:
    def test_to_dict(self):
        battle = ArenaBattle(
            prompt_text="Test",
            response_a="A",
            response_b="B",
            model_a="gpt-4",
            model_b="claude",
            revealed=True,
            vote="a",
        )
        d = battle.to_dict()
        assert d["prompt_text"] == "Test"
        assert d["model_a"] == "gpt-4"
        assert d["model_b"] == "claude"
        assert d["revealed"] is True
        assert d["vote"] == "a"


# ---------------------------------------------------------------------------
# CLI integration tests
# ---------------------------------------------------------------------------


class TestArenaCLI:
    def _run(self, *args, db_path=None):
        cmd = [sys.executable, "-m", "lm_arena_research"]
        if db_path:
            cmd.extend(["--db", db_path])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30)

    def test_arena_help_commands_listed(self):
        result = self._run("--help")
        assert result.returncode == 0
        assert "arena-start" in result.stdout
        assert "arena-capture" in result.stdout

    def test_arena_start_requires_session(self, tmp_path):
        db_path = str(tmp_path / "cli_arena.db")
        self._run("init-db", db_path=db_path)
        self._run("new-session", "--name", "Test", db_path=db_path)

        result = self._run("arena-start", "--session-id", "1", db_path=db_path)
        assert result.returncode == 0
        assert "Arena capture session started" in result.stdout

    def test_arena_start_nonexistent_session(self, tmp_path):
        db_path = str(tmp_path / "cli_arena2.db")
        self._run("init-db", db_path=db_path)

        result = self._run("arena-start", "--session-id", "999", db_path=db_path)
        assert result.returncode == 1
        assert "not found" in result.stderr.lower()

    def test_arena_capture_from_text(self, tmp_path):
        db_path = str(tmp_path / "cli_cap.db")
        self._run("init-db", db_path=db_path)
        self._run("new-session", "--name", "Cap", db_path=db_path)
        self._run(
            "add-prompt", "--session-id", "1", "--text", "Test prompt", db_path=db_path
        )

        battle_text = (
            "Prompt:\nTest\n\nModel A:\nAlpha response\n\nModel B:\nBeta response"
        )
        result = self._run(
            "arena-capture",
            "--prompt-id",
            "1",
            "--text",
            battle_text,
            db_path=db_path,
        )
        assert result.returncode == 0
        assert "Battle captured" in result.stdout
        assert "arena_capture" in result.stdout

    def test_arena_capture_from_file(self, tmp_path):
        db_path = str(tmp_path / "cli_capf.db")
        self._run("init-db", db_path=db_path)
        self._run("new-session", "--name", "CapF", db_path=db_path)
        self._run("add-prompt", "--session-id", "1", "--text", "Test", db_path=db_path)

        battle_file = tmp_path / "battle.txt"
        battle_file.write_text(
            "Prompt:\nHello\n\nModel A:\nWorld A\n\nModel B:\nWorld B"
        )

        result = self._run(
            "arena-capture",
            "--prompt-id",
            "1",
            "--file",
            str(battle_file),
            db_path=db_path,
        )
        assert result.returncode == 0
        assert "Battle captured" in result.stdout

    def test_arena_import_battle(self, tmp_path):
        db_path = str(tmp_path / "cli_import.db")
        self._run("init-db", db_path=db_path)
        self._run("new-session", "--name", "Import", db_path=db_path)
        self._run("add-prompt", "--session-id", "1", "--text", "Test", db_path=db_path)

        battle_file = tmp_path / "import_battle.txt"
        battle_file.write_text("What is 1+1?\n---\nIt's 2.\n---\nThe answer is two.")

        result = self._run(
            "arena-import-battle",
            "--prompt-id",
            "1",
            "--file",
            str(battle_file),
            db_path=db_path,
        )
        assert result.returncode == 0
        assert "Battle imported" in result.stdout

    def test_arena_capture_with_model_override(self, tmp_path):
        db_path = str(tmp_path / "cli_override.db")
        self._run("init-db", db_path=db_path)
        self._run("new-session", "--name", "Override", db_path=db_path)
        self._run("add-prompt", "--session-id", "1", "--text", "Test", db_path=db_path)

        battle_text = "Prompt:\nTest\n\nModel A:\nAlpha\n\nModel B:\nBeta"
        result = self._run(
            "arena-capture",
            "--prompt-id",
            "1",
            "--text",
            battle_text,
            "--model-a",
            "gpt-4",
            "--model-b",
            "claude-3",
            "--vote",
            "a",
            db_path=db_path,
        )
        assert result.returncode == 0
        assert "gpt-4" in result.stdout
        assert "claude-3" in result.stdout

    def test_arena_full_workflow(self, tmp_path):
        """End-to-end: init -> session -> prompt -> arena capture -> compare -> export."""
        db_path = str(tmp_path / "workflow.db")

        # Setup
        self._run("init-db", db_path=db_path)
        self._run("new-session", "--name", "Arena Workflow", db_path=db_path)
        self._run(
            "add-prompt",
            "--session-id",
            "1",
            "--text",
            "Write FizzBuzz",
            "--category",
            "code",
            db_path=db_path,
        )
        self._run(
            "new-hypothesis",
            "--session-id",
            "1",
            "--text",
            "Model A produces more complete code",
            db_path=db_path,
        )

        # Capture arena battle
        battle_text = (
            "Prompt:\nWrite FizzBuzz\n\n"
            "Model A:\nfor i in range(1, 101):\n"
            "    if i % 15 == 0: print('FizzBuzz')\n"
            "    elif i % 3 == 0: print('Fizz')\n"
            "    elif i % 5 == 0: print('Buzz')\n"
            "    else: print(i)\n\n"
            "Model B:\nfor n in range(1,101): print('Fizz'*(n%3<1)+'Buzz'*(n%5<1) or n)"
        )
        result = self._run(
            "arena-capture",
            "--prompt-id",
            "1",
            "--text",
            battle_text,
            "--model-a",
            "model-alpha",
            "--model-b",
            "model-beta",
            db_path=db_path,
        )
        assert result.returncode == 0

        # Verify responses stored
        result = self._run("list-responses", "--prompt-id", "1", db_path=db_path)
        assert "model-alpha" in result.stdout
        assert "model-beta" in result.stdout
        assert "arena_capture" in result.stdout

        # Compare
        result = self._run("compare-prompt", "--prompt-id", "1", db_path=db_path)
        assert result.returncode == 0
        assert "Winner" in result.stdout

        # Export
        result = self._run("export-session", "--session-id", "1", db_path=db_path)
        assert result.returncode == 0
        assert "arena_capture" in result.stdout or "model-alpha" in result.stdout


# ---------------------------------------------------------------------------
# Auto-capture JSON import tests
# ---------------------------------------------------------------------------


class TestImportAutoCaptureJson:
    def test_import_successful_capture(self, populated_db, tmp_path):
        db_path, session, prompt = populated_db
        json_file = tmp_path / "auto_capture.json"
        json_file.write_text(
            json.dumps(
                {
                    "success": True,
                    "prompt": "Test auto prompt",
                    "captured_at": "2026-03-16T00:00:00Z",
                    "response_a": "This is response A from Model A with enough text to be useful.",
                    "response_b": "This is response B from Model B with enough text to be useful.",
                    "model_a_name": "Unknown-A",
                    "model_b_name": "Unknown-B",
                    "method": "crawlee_auto_capture",
                    "url": "https://lmarena.ai/?mode=direct",
                }
            )
        )

        battle, ra, rb = import_auto_capture_json(
            str(json_file), prompt.id, db_path=db_path
        )

        assert ra.id is not None
        assert rb.id is not None
        assert ra.source == "arena_capture"
        assert rb.source == "arena_capture"
        assert "response A" in ra.text
        assert "response B" in rb.text
        assert ra.model_name == "arena-model-a"
        assert rb.model_name == "arena-model-b"

    def test_import_with_revealed_models(self, populated_db, tmp_path):
        db_path, session, prompt = populated_db
        json_file = tmp_path / "auto_capture_revealed.json"
        json_file.write_text(
            json.dumps(
                {
                    "success": True,
                    "prompt": "Test prompt",
                    "response_a": "Alpha response text content here.",
                    "response_b": "Beta response text content here.",
                    "model_a_name": "gpt-4-turbo",
                    "model_b_name": "claude-3-opus",
                    "method": "crawlee_auto_capture",
                }
            )
        )

        battle, ra, rb = import_auto_capture_json(
            str(json_file), prompt.id, db_path=db_path
        )

        assert ra.model_name == "gpt-4-turbo"
        assert rb.model_name == "claude-3-opus"
        assert battle.revealed is True

    def test_import_failed_capture_raises(self, populated_db, tmp_path):
        db_path, session, prompt = populated_db
        json_file = tmp_path / "auto_capture_failed.json"
        json_file.write_text(
            json.dumps(
                {
                    "success": False,
                    "prompt": "Test prompt",
                    "response_a": "",
                    "response_b": "",
                    "blocker": {
                        "type": "security_verification_turnstile",
                        "message": "Turnstile blocked the capture.",
                    },
                }
            )
        )

        with pytest.raises(RuntimeError, match="not successful"):
            import_auto_capture_json(str(json_file), prompt.id, db_path=db_path)

    def test_import_empty_responses_raises(self, populated_db, tmp_path):
        db_path, session, prompt = populated_db
        json_file = tmp_path / "auto_capture_empty.json"
        json_file.write_text(
            json.dumps(
                {
                    "success": True,
                    "prompt": "Test prompt",
                    "response_a": "",
                    "response_b": "",
                }
            )
        )

        with pytest.raises(RuntimeError, match="no response text"):
            import_auto_capture_json(str(json_file), prompt.id, db_path=db_path)

    def test_import_nonexistent_file_raises(self, populated_db):
        db_path, _, prompt = populated_db
        with pytest.raises(FileNotFoundError):
            import_auto_capture_json(
                "/nonexistent/capture.json", prompt.id, db_path=db_path
            )

    def test_import_updates_arena_session(self, populated_db, tmp_path):
        db_path, session, prompt = populated_db
        start_arena_session(session.id, db_path=db_path)

        json_file = tmp_path / "auto_capture_session.json"
        json_file.write_text(
            json.dumps(
                {
                    "success": True,
                    "prompt": "Session test",
                    "response_a": "Session response A text.",
                    "response_b": "Session response B text.",
                    "model_a_name": "Unknown-A",
                    "model_b_name": "Unknown-B",
                }
            )
        )

        import_auto_capture_json(
            str(json_file), prompt.id, session_id=session.id, db_path=db_path
        )

        arena_session = get_arena_session(session.id)
        assert arena_session is not None
        assert len(arena_session.battles) == 1


class TestAutoCaptureCliHelp:
    """Test that the arena-auto-capture CLI command is registered properly."""

    def _run(self, *args, db_path=None):
        cmd = [sys.executable, "-m", "lm_arena_research"]
        if db_path:
            cmd.extend(["--db", db_path])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30)

    def test_auto_capture_in_help(self):
        result = self._run("--help")
        assert result.returncode == 0
        assert "arena-auto-capture" in result.stdout

    def test_auto_capture_help(self):
        result = self._run("arena-auto-capture", "--help")
        assert result.returncode == 0
        assert "--prompt" in result.stdout
        assert "--timeout" in result.stdout
        assert "--response-timeout" in result.stdout
        assert "--headless" in result.stdout
        assert "--mode" in result.stdout
