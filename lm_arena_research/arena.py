"""Layer 1 -- LM Arena supervised capture adapter.

Provides structured tooling for a human-in-the-loop workflow with LM Arena
(lmarena.ai). The user interacts with the Arena in their browser; this module
provides commands to:

  - Start/manage arena capture sessions linked to research sessions
  - Open the Arena URL (delegates to the OS browser)
  - Capture response pairs from the Arena via structured text input
  - Import saved Arena battle logs / page text
  - Parse Arena battle output into structured model responses

CAPABILITIES (honest):
  - Structured capture & import of Arena battle text
  - Parsing of common Arena output formats (side-by-side, sequential)
  - Session linking (arena sessions -> research sessions -> prompts -> responses)
  - Status tracking for multi-battle capture workflows

LIMITATIONS (honest):
  - NO automated browser control -- user must interact with Arena manually
  - NO CAPTCHA bypass, anti-bot evasion, or stealth techniques
  - NO vote manipulation or automated voting
  - Parsing is best-effort; Arena's HTML structure may change at any time
  - The user is the automation layer; this tool is the structure layer

FUTURE EXTENSIBILITY:
  - Playwright/Selenium adapter slot for supervised browser automation
  - Clipboard monitoring adapter
  - Arena API adapter (if/when Arena provides a public API)
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import webbrowser
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import db
from .models import Response

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ARENA_URL = "https://arena.ai"
ARENA_BATTLE_URL = f"{ARENA_URL}/?arena"
ARENA_DIRECT_CHAT_URL = f"{ARENA_URL}/?direct"


def _now() -> str:
    return datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"


# ---------------------------------------------------------------------------
# Arena session state
# ---------------------------------------------------------------------------


class ArenaSessionStatus(str, Enum):
    """Status of an arena capture session."""

    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


@dataclass
class ArenaBattle:
    """One battle captured from the Arena.

    A battle consists of a prompt and two responses (Model A / Model B),
    optionally with revealed model names.
    """

    prompt_text: str
    response_a: str
    response_b: str
    model_a: str = "arena-model-a"  # Unknown until reveal
    model_b: str = "arena-model-b"
    revealed: bool = False
    vote: str = ""  # "a" | "b" | "tie" | "both_bad" | "" (no vote recorded)
    captured_at: str = field(default_factory=_now)
    raw_text: str = ""  # Original unparsed capture text

    def to_dict(self) -> dict:
        return {
            "prompt_text": self.prompt_text,
            "response_a": self.response_a,
            "response_b": self.response_b,
            "model_a": self.model_a,
            "model_b": self.model_b,
            "revealed": self.revealed,
            "vote": self.vote,
            "captured_at": self.captured_at,
        }


@dataclass
class ArenaSession:
    """Tracks an arena capture session linked to a research session."""

    session_id: int  # Research session ID
    status: str = ArenaSessionStatus.ACTIVE.value
    battles: List[ArenaBattle] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "status": self.status,
            "battles_count": len(self.battles),
            "created_at": self.created_at,
            "notes": self.notes,
        }


# In-memory session store (persists for process lifetime).
# For multi-process persistence, battles are stored in the DB as responses.
_active_sessions: Dict[int, ArenaSession] = {}


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------


def start_arena_session(
    session_id: int,
    notes: str = "",
    db_path: str = db.DEFAULT_DB_PATH,
) -> ArenaSession:
    """Start a new arena capture session linked to a research session.

    Validates that the research session exists in the DB.
    """
    session = db.get_session(session_id, db_path)
    if session is None:
        raise ValueError(f"Research session #{session_id} not found. Create it first.")

    arena_session = ArenaSession(session_id=session_id, notes=notes)
    _active_sessions[session_id] = arena_session
    return arena_session


def get_arena_session(session_id: int) -> Optional[ArenaSession]:
    """Get the active arena session for a research session, if any."""
    return _active_sessions.get(session_id)


def list_arena_sessions() -> List[ArenaSession]:
    """List all active arena sessions."""
    return list(_active_sessions.values())


def end_arena_session(session_id: int) -> Optional[ArenaSession]:
    """Mark an arena session as completed."""
    arena_session = _active_sessions.get(session_id)
    if arena_session:
        arena_session.status = ArenaSessionStatus.COMPLETED.value
    return arena_session


# ---------------------------------------------------------------------------
# Browser open (best-effort)
# ---------------------------------------------------------------------------


def open_arena(mode: str = "battle") -> Tuple[bool, str]:
    """Attempt to open LM Arena in the default browser.

    Returns (success, message).
    This is a convenience helper -- it does NOT automate the browser.
    """
    url = ARENA_BATTLE_URL if mode == "battle" else ARENA_DIRECT_CHAT_URL

    try:
        webbrowser.open(url)
        return True, f"Opened {url} in default browser."
    except Exception as e:
        return False, (
            f"Could not open browser automatically: {e}\nPlease open manually: {url}"
        )


# ---------------------------------------------------------------------------
# Capture / parsing
# ---------------------------------------------------------------------------

# Common Arena output markers
_MODEL_A_MARKERS = [
    r"(?:^|\n)\s*(?:Model A|Assistant A|Response A|\[A\]|Side A)[:\s]*\n",
    r"(?:^|\n)\s*---+\s*Model A\s*---+\s*\n",
]
_MODEL_B_MARKERS = [
    r"(?:^|\n)\s*(?:Model B|Assistant B|Response B|\[B\]|Side B)[:\s]*\n",
    r"(?:^|\n)\s*---+\s*Model B\s*---+\s*\n",
]
_SEPARATOR = r"\n\s*(?:---+|===+|___+|\*\*\*+)\s*\n"
_MODEL_REVEAL_PATTERN = re.compile(
    r"(?:Model [AB])\s*(?:is|was)\s*:?\s*(.+?)(?:\n|$)", re.IGNORECASE
)


def parse_battle_text(text: str) -> ArenaBattle:
    """Parse captured Arena battle text into a structured ArenaBattle.

    Supports several common formats:

    Format 1 -- Labeled sections:
        Prompt: <text>
        Model A: <text>
        Model B: <text>

    Format 2 -- Separator-delimited:
        <prompt>
        ---
        <response A>
        ---
        <response B>

    Format 3 -- Just three blocks (prompt, response A, response B) separated
    by double newlines.

    This is best-effort parsing. If the text doesn't match any known format,
    returns the entire text as response_a with an error note.
    """
    text = text.strip()
    if not text:
        raise ValueError("Empty capture text. Nothing to parse.")

    prompt_text = ""
    response_a = ""
    response_b = ""
    model_a = "arena-model-a"
    model_b = "arena-model-b"
    revealed = False

    # --- Try Format 1: Labeled sections ---
    # Look for "Prompt:" / "Model A:" / "Model B:" labels
    prompt_match = re.search(
        r"(?:^|\n)\s*(?:Prompt|Question|User|Input)[:\s]*\n(.*?)(?=\n\s*(?:Model|Assistant|Response|Side)\s*[AB])",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    model_a_match = re.search(
        r"(?:^|\n)\s*(?:Model|Assistant|Response|Side)\s*A[:\s]*\n(.*?)(?=\n\s*(?:Model|Assistant|Response|Side)\s*B|\Z)",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    model_b_match = re.search(
        r"(?:^|\n)\s*(?:Model|Assistant|Response|Side)\s*B[:\s]*\n(.*)",
        text,
        re.DOTALL | re.IGNORECASE,
    )

    if model_a_match and model_b_match:
        response_a = model_a_match.group(1).strip()
        response_b = model_b_match.group(1).strip()
        if prompt_match:
            prompt_text = prompt_match.group(1).strip()
        else:
            # Prompt might be everything before Model A
            before_a = text[: model_a_match.start()].strip()
            # Strip any "Prompt:" prefix
            before_a = re.sub(
                r"^(?:Prompt|Question|User|Input)[:\s]*",
                "",
                before_a,
                flags=re.IGNORECASE,
            ).strip()
            prompt_text = before_a if before_a else "(prompt not captured)"

        # Check for model reveals
        for line in text.splitlines():
            reveal = _MODEL_REVEAL_PATTERN.search(line)
            if reveal:
                name = reveal.group(1).strip()
                if "Model A" in line or "Assistant A" in line:
                    model_a = name
                    revealed = True
                elif "Model B" in line or "Assistant B" in line:
                    model_b = name
                    revealed = True

        return ArenaBattle(
            prompt_text=prompt_text,
            response_a=response_a,
            response_b=response_b,
            model_a=model_a,
            model_b=model_b,
            revealed=revealed,
            raw_text=text,
        )

    # --- Try Format 2: Separator-delimited ---
    parts = re.split(_SEPARATOR, text)
    if len(parts) >= 3:
        prompt_text = parts[0].strip()
        response_a = parts[1].strip()
        response_b = parts[2].strip()
        return ArenaBattle(
            prompt_text=prompt_text,
            response_a=response_a,
            response_b=response_b,
            model_a=model_a,
            model_b=model_b,
            raw_text=text,
        )

    # --- Try Format 3: Double-newline separated ---
    blocks = re.split(r"\n\s*\n", text)
    if len(blocks) >= 3:
        prompt_text = blocks[0].strip()
        response_a = blocks[1].strip()
        # Everything after block 2 is response B (may contain double newlines)
        response_b = "\n\n".join(blocks[2:]).strip()
        return ArenaBattle(
            prompt_text=prompt_text,
            response_a=response_a,
            response_b=response_b,
            model_a=model_a,
            model_b=model_b,
            raw_text=text,
        )

    # --- Fallback: couldn't parse ---
    # Store everything, let the user fix it
    return ArenaBattle(
        prompt_text="(could not parse prompt)",
        response_a=text,
        response_b="(could not parse -- only one block detected)",
        model_a=model_a,
        model_b=model_b,
        raw_text=text,
    )


def parse_battle_file(file_path: str) -> ArenaBattle:
    """Parse a saved Arena battle from a file."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Battle file not found: {file_path}")
    text = path.read_text(encoding="utf-8")
    return parse_battle_text(text)


# ---------------------------------------------------------------------------
# Store battle into DB
# ---------------------------------------------------------------------------


def store_battle(
    battle: ArenaBattle,
    prompt_id: int,
    db_path: str = db.DEFAULT_DB_PATH,
) -> Tuple[Response, Response]:
    """Store an ArenaBattle as two Response records linked to a prompt.

    Returns (response_a, response_b).
    """
    prompt = db.get_prompt(prompt_id, db_path)
    if prompt is None:
        raise ValueError(f"Prompt #{prompt_id} not found. Create it first.")

    metadata_a = json.dumps(
        {
            "arena_capture": True,
            "arena_side": "A",
            "arena_model_revealed": battle.model_a if battle.revealed else None,
            "arena_vote": battle.vote or None,
            "captured_at": battle.captured_at,
        }
    )
    metadata_b = json.dumps(
        {
            "arena_capture": True,
            "arena_side": "B",
            "arena_model_revealed": battle.model_b if battle.revealed else None,
            "arena_vote": battle.vote or None,
            "captured_at": battle.captured_at,
        }
    )

    response_a = db.create_response(
        prompt_id=prompt_id,
        model_name=battle.model_a,
        text=battle.response_a,
        source="arena_capture",
        metadata=metadata_a,
        db_path=db_path,
    )

    response_b = db.create_response(
        prompt_id=prompt_id,
        model_name=battle.model_b,
        text=battle.response_b,
        source="arena_capture",
        metadata=metadata_b,
        db_path=db_path,
    )

    return response_a, response_b


def capture_and_store(
    text: str,
    prompt_id: int,
    session_id: Optional[int] = None,
    vote: str = "",
    model_a: str = "",
    model_b: str = "",
    db_path: str = db.DEFAULT_DB_PATH,
) -> Tuple[ArenaBattle, Response, Response]:
    """Parse battle text, apply overrides, store to DB, and update arena session.

    This is the main entry point for the capture workflow.

    Returns (battle, response_a, response_b).
    """
    battle = parse_battle_text(text)

    # Apply user overrides
    if vote:
        battle.vote = vote
    if model_a:
        battle.model_a = model_a
        battle.revealed = True
    if model_b:
        battle.model_b = model_b
        battle.revealed = True

    response_a, response_b = store_battle(battle, prompt_id, db_path)

    # Update arena session if active
    if session_id is not None:
        arena_session = get_arena_session(session_id)
        if arena_session:
            arena_session.battles.append(battle)

    return battle, response_a, response_b


def import_battle_file(
    file_path: str,
    prompt_id: int,
    session_id: Optional[int] = None,
    model_a: str = "",
    model_b: str = "",
    db_path: str = db.DEFAULT_DB_PATH,
) -> Tuple[ArenaBattle, Response, Response]:
    """Import a battle from a saved file and store to DB."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Battle file not found: {file_path}")

    text = path.read_text(encoding="utf-8")
    return capture_and_store(
        text=text,
        prompt_id=prompt_id,
        session_id=session_id,
        model_a=model_a,
        model_b=model_b,
        db_path=db_path,
    )


# ---------------------------------------------------------------------------
# Supervised capture adapter (replaces stub in ingest.py)
# ---------------------------------------------------------------------------


class SupervisedArenaAdapter:
    """Supervised Arena capture adapter.

    This adapter implements the ArenaCaptureAdapter interface with a
    human-in-the-loop workflow:

    1. User opens Arena in their browser (open_arena helper or manually)
    2. User submits a prompt and waits for responses
    3. User copies the battle text (prompt + both responses)
    4. User provides the text via CLI (stdin, file, or argument)
    5. This adapter parses and stores the battle

    This is an honest implementation: it does NOT automate the browser.
    It provides structure, parsing, and storage for a manual workflow.
    """

    name = "supervised"

    def capture_from_text(
        self,
        text: str,
        prompt_id: int,
        db_path: str = db.DEFAULT_DB_PATH,
        **kwargs,
    ) -> List[Response]:
        """Capture from pasted/provided text."""
        _battle, ra, rb = capture_and_store(
            text=text,
            prompt_id=prompt_id,
            db_path=db_path,
            **kwargs,
        )
        return [ra, rb]

    def capture_from_file(
        self,
        file_path: str,
        prompt_id: int,
        db_path: str = db.DEFAULT_DB_PATH,
        **kwargs,
    ) -> List[Response]:
        """Capture from a saved file."""
        _battle, ra, rb = import_battle_file(
            file_path=file_path,
            prompt_id=prompt_id,
            db_path=db_path,
            **kwargs,
        )
        return [ra, rb]

    def capture(
        self,
        prompt_id: int,
        db_path: str = db.DEFAULT_DB_PATH,
    ) -> List[Response]:
        """Interactive capture from stdin."""
        print("Paste the Arena battle text below.")
        print("Include: prompt, Model A response, Model B response.")
        print("Finish with Ctrl-D (Unix) or Ctrl-Z + Enter (Windows).")
        print("---")
        text = sys.stdin.read()
        return self.capture_from_text(text, prompt_id, db_path)


# ---------------------------------------------------------------------------
# Automated capture via Node.js sidecar
# ---------------------------------------------------------------------------


def import_auto_capture_json(
    json_path: str,
    prompt_id: int,
    session_id: Optional[int] = None,
    db_path: str = db.DEFAULT_DB_PATH,
) -> Tuple[ArenaBattle, Response, Response]:
    """Import a JSON file produced by scripts/arena_capture.js into the DB.

    The JSON file must contain at minimum: prompt, response_a, response_b.
    Optionally: model_a_name, model_b_name, captured_at, url.

    Returns (battle, response_a, response_b).
    """
    p = Path(json_path)
    if not p.exists():
        raise FileNotFoundError(f"Auto-capture JSON not found: {json_path}")

    data = json.loads(p.read_text(encoding="utf-8"))

    if not data.get("success", False):
        blocker = data.get("blocker") or {}
        raise RuntimeError(
            f"Auto-capture was not successful. "
            f"Blocker: {blocker.get('type', 'unknown')} - "
            f"{blocker.get('message', 'No details available')}"
        )

    response_a_text = data.get("response_a", "")
    response_b_text = data.get("response_b", "")

    if not response_a_text and not response_b_text:
        raise RuntimeError(
            "Auto-capture JSON contains no response text. "
            "Both response_a and response_b are empty."
        )

    model_a = data.get("model_a_name", "arena-model-a")
    model_b = data.get("model_b_name", "arena-model-b")
    if model_a == "Unknown-A":
        model_a = "arena-model-a"
    if model_b == "Unknown-B":
        model_b = "arena-model-b"

    battle = ArenaBattle(
        prompt_text=data.get("prompt", "(prompt from auto-capture)"),
        response_a=response_a_text,
        response_b=response_b_text,
        model_a=model_a,
        model_b=model_b,
        revealed=model_a != "arena-model-a" or model_b != "arena-model-b",
        captured_at=data.get("captured_at", _now()),
        raw_text=json.dumps(data, indent=2),
    )

    response_a, response_b = store_battle(battle, prompt_id, db_path)

    # Update arena session if active
    if session_id is not None:
        arena_session = get_arena_session(session_id)
        if arena_session:
            arena_session.battles.append(battle)

    return battle, response_a, response_b


def run_auto_capture(
    prompt_text: str,
    prompt_id: int,
    session_id: Optional[int] = None,
    timeout: int = 180,
    response_timeout: int = 180,
    headless: bool = False,
    mode: str = "direct",
    db_path: str = db.DEFAULT_DB_PATH,
) -> Tuple[ArenaBattle, Response, Response]:
    """Run the automated arena capture pipeline end-to-end.

    1. Calls scripts/arena_capture.js via Node.js
    2. Waits for completion
    3. Parses the output JSON
    4. Imports into the DB

    Returns (battle, response_a, response_b).

    Raises RuntimeError if the capture fails (blocker, timeout, etc.).
    """
    prompt = db.get_prompt(prompt_id, db_path)
    if prompt is None:
        raise ValueError(f"Prompt #{prompt_id} not found. Create it first.")

    script_path = Path(__file__).parent.parent / "scripts" / "arena_capture.js"
    if not script_path.exists():
        raise FileNotFoundError(
            f"Arena capture script not found at {script_path}. "
            "Ensure scripts/arena_capture.js exists."
        )

    cmd = [
        "node",
        str(script_path),
        "--prompt",
        prompt_text,
        "--timeout",
        str(timeout),
        "--response-timeout",
        str(response_timeout),
        "--mode",
        mode,
    ]
    if headless:
        cmd.append("--headless")

    print(f"Running: {' '.join(cmd[:4])} --prompt '...' ...")

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout + response_timeout + 300,
    )

    # Print Node.js output for visibility
    if result.stdout:
        for line in result.stdout.splitlines():
            if not line.startswith("OUTPUT_FILE="):
                print(f"  [node] {line}")

    if result.stderr:
        for line in result.stderr.splitlines():
            print(f"  [node:err] {line}")

    # Find the output file path from stdout
    output_file = None
    for line in result.stdout.splitlines():
        if line.startswith("OUTPUT_FILE="):
            output_file = line.split("=", 1)[1].strip()
            break

    if not output_file or not Path(output_file).exists():
        raise RuntimeError(
            f"Auto-capture script did not produce an output file. "
            f"Exit code: {result.returncode}. "
            f"Check the node output above for details."
        )

    return import_auto_capture_json(output_file, prompt_id, session_id, db_path)
