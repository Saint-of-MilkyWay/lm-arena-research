"""SQLite storage layer (Layer 2).

Handles all database operations: schema creation, CRUD for every entity.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import List, Optional

from .models import Comparison, Hypothesis, Prompt, Refinement, Response, Session

DEFAULT_DB_PATH = os.environ.get("LM_ARENA_DB", "lm_arena_research.db")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hypotheses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    text TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    parent_id INTEGER REFERENCES hypotheses(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    text TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_id INTEGER NOT NULL REFERENCES prompts(id),
    model_name TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS comparisons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_id INTEGER NOT NULL REFERENCES prompts(id),
    response_a_id INTEGER NOT NULL REFERENCES responses(id),
    response_b_id INTEGER NOT NULL REFERENCES responses(id),
    winner TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'heuristic',
    reasoning TEXT NOT NULL DEFAULT '',
    scores_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refinements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id),
    suggestion TEXT NOT NULL,
    evidence_summary TEXT NOT NULL DEFAULT '',
    new_hypothesis_id INTEGER REFERENCES hypotheses(id),
    created_at TEXT NOT NULL
);
"""


def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a connection with row_factory set."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: str = DEFAULT_DB_PATH) -> str:
    """Create all tables. Idempotent."""
    conn = get_connection(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.close()
    return db_path


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


def create_session(
    name: str, description: str = "", db_path: str = DEFAULT_DB_PATH
) -> Session:
    conn = get_connection(db_path)
    s = Session(name=name, description=description)
    cur = conn.execute(
        "INSERT INTO sessions (name, description, created_at) VALUES (?, ?, ?)",
        (s.name, s.description, s.created_at),
    )
    s.id = cur.lastrowid
    conn.commit()
    conn.close()
    return s


def list_sessions(db_path: str = DEFAULT_DB_PATH) -> List[Session]:
    conn = get_connection(db_path)
    rows = conn.execute("SELECT * FROM sessions ORDER BY id").fetchall()
    conn.close()
    return [Session(**dict(r)) for r in rows]


def get_session(session_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Session]:
    conn = get_connection(db_path)
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    conn.close()
    return Session(**dict(row)) if row else None


# ---------------------------------------------------------------------------
# Hypotheses
# ---------------------------------------------------------------------------


def create_hypothesis(
    session_id: int,
    text: str,
    version: int = 1,
    parent_id: Optional[int] = None,
    db_path: str = DEFAULT_DB_PATH,
) -> Hypothesis:
    conn = get_connection(db_path)
    h = Hypothesis(
        session_id=session_id, text=text, version=version, parent_id=parent_id
    )
    cur = conn.execute(
        "INSERT INTO hypotheses (session_id, text, version, parent_id, created_at) VALUES (?, ?, ?, ?, ?)",
        (h.session_id, h.text, h.version, h.parent_id, h.created_at),
    )
    h.id = cur.lastrowid
    conn.commit()
    conn.close()
    return h


def list_hypotheses(
    session_id: int, db_path: str = DEFAULT_DB_PATH
) -> List[Hypothesis]:
    conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT * FROM hypotheses WHERE session_id = ? ORDER BY id", (session_id,)
    ).fetchall()
    conn.close()
    return [Hypothesis(**dict(r)) for r in rows]


def get_hypothesis(hyp_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Hypothesis]:
    conn = get_connection(db_path)
    row = conn.execute("SELECT * FROM hypotheses WHERE id = ?", (hyp_id,)).fetchone()
    conn.close()
    return Hypothesis(**dict(row)) if row else None


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------


def create_prompt(
    session_id: int, text: str, category: str = "", db_path: str = DEFAULT_DB_PATH
) -> Prompt:
    conn = get_connection(db_path)
    p = Prompt(session_id=session_id, text=text, category=category)
    cur = conn.execute(
        "INSERT INTO prompts (session_id, text, category, created_at) VALUES (?, ?, ?, ?)",
        (p.session_id, p.text, p.category, p.created_at),
    )
    p.id = cur.lastrowid
    conn.commit()
    conn.close()
    return p


def list_prompts(session_id: int, db_path: str = DEFAULT_DB_PATH) -> List[Prompt]:
    conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT * FROM prompts WHERE session_id = ? ORDER BY id", (session_id,)
    ).fetchall()
    conn.close()
    return [Prompt(**dict(r)) for r in rows]


def get_prompt(prompt_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Prompt]:
    conn = get_connection(db_path)
    row = conn.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
    conn.close()
    return Prompt(**dict(row)) if row else None


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------


def create_response(
    prompt_id: int,
    model_name: str,
    text: str,
    source: str = "manual",
    metadata: str = "{}",
    db_path: str = DEFAULT_DB_PATH,
) -> Response:
    conn = get_connection(db_path)
    r = Response(
        prompt_id=prompt_id,
        model_name=model_name,
        text=text,
        source=source,
        metadata=metadata,
    )
    cur = conn.execute(
        "INSERT INTO responses (prompt_id, model_name, text, source, metadata, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (r.prompt_id, r.model_name, r.text, r.source, r.metadata, r.created_at),
    )
    r.id = cur.lastrowid
    conn.commit()
    conn.close()
    return r


def list_responses(prompt_id: int, db_path: str = DEFAULT_DB_PATH) -> List[Response]:
    conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT * FROM responses WHERE prompt_id = ? ORDER BY id", (prompt_id,)
    ).fetchall()
    conn.close()
    return [Response(**dict(r)) for r in rows]


def get_response(
    response_id: int, db_path: str = DEFAULT_DB_PATH
) -> Optional[Response]:
    conn = get_connection(db_path)
    row = conn.execute(
        "SELECT * FROM responses WHERE id = ?", (response_id,)
    ).fetchone()
    conn.close()
    return Response(**dict(row)) if row else None


# ---------------------------------------------------------------------------
# Comparisons
# ---------------------------------------------------------------------------


def create_comparison(
    prompt_id: int,
    response_a_id: int,
    response_b_id: int,
    winner: str,
    method: str = "heuristic",
    reasoning: str = "",
    scores_json: str = "{}",
    db_path: str = DEFAULT_DB_PATH,
) -> Comparison:
    conn = get_connection(db_path)
    c = Comparison(
        prompt_id=prompt_id,
        response_a_id=response_a_id,
        response_b_id=response_b_id,
        winner=winner,
        method=method,
        reasoning=reasoning,
        scores_json=scores_json,
    )
    cur = conn.execute(
        "INSERT INTO comparisons (prompt_id, response_a_id, response_b_id, winner, method, reasoning, scores_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            c.prompt_id,
            c.response_a_id,
            c.response_b_id,
            c.winner,
            c.method,
            c.reasoning,
            c.scores_json,
            c.created_at,
        ),
    )
    c.id = cur.lastrowid
    conn.commit()
    conn.close()
    return c


def list_comparisons(
    prompt_id: int, db_path: str = DEFAULT_DB_PATH
) -> List[Comparison]:
    conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT * FROM comparisons WHERE prompt_id = ? ORDER BY id", (prompt_id,)
    ).fetchall()
    conn.close()
    return [Comparison(**dict(r)) for r in rows]


# ---------------------------------------------------------------------------
# Refinements
# ---------------------------------------------------------------------------


def create_refinement(
    hypothesis_id: int,
    suggestion: str,
    evidence_summary: str = "",
    new_hypothesis_id: Optional[int] = None,
    db_path: str = DEFAULT_DB_PATH,
) -> Refinement:
    conn = get_connection(db_path)
    r = Refinement(
        hypothesis_id=hypothesis_id,
        suggestion=suggestion,
        evidence_summary=evidence_summary,
        new_hypothesis_id=new_hypothesis_id,
    )
    cur = conn.execute(
        "INSERT INTO refinements (hypothesis_id, suggestion, evidence_summary, new_hypothesis_id, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            r.hypothesis_id,
            r.suggestion,
            r.evidence_summary,
            r.new_hypothesis_id,
            r.created_at,
        ),
    )
    r.id = cur.lastrowid
    conn.commit()
    conn.close()
    return r


def list_refinements(
    hypothesis_id: int, db_path: str = DEFAULT_DB_PATH
) -> List[Refinement]:
    conn = get_connection(db_path)
    rows = conn.execute(
        "SELECT * FROM refinements WHERE hypothesis_id = ? ORDER BY id",
        (hypothesis_id,),
    ).fetchall()
    conn.close()
    return [Refinement(**dict(r)) for r in rows]
