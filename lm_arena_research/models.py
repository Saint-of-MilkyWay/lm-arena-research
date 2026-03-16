"""Data models for the research orchestration tool.

Plain dataclasses used across all layers. No ORM dependency.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Optional


def _now() -> str:
    return datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"


@dataclass
class Session:
    id: Optional[int] = None
    name: str = ""
    description: str = ""
    created_at: str = field(default_factory=_now)


@dataclass
class Hypothesis:
    id: Optional[int] = None
    session_id: int = 0
    text: str = ""
    version: int = 1
    parent_id: Optional[int] = None
    created_at: str = field(default_factory=_now)


@dataclass
class Prompt:
    id: Optional[int] = None
    session_id: int = 0
    text: str = ""
    category: str = ""
    created_at: str = field(default_factory=_now)


@dataclass
class Response:
    id: Optional[int] = None
    prompt_id: int = 0
    model_name: str = ""
    text: str = ""
    source: str = "manual"  # manual | file_import | arena_capture
    metadata: str = ""  # JSON blob for extra info
    created_at: str = field(default_factory=_now)


@dataclass
class Comparison:
    id: Optional[int] = None
    prompt_id: int = 0
    response_a_id: int = 0
    response_b_id: int = 0
    winner: str = ""  # "a" | "b" | "tie"
    method: str = "heuristic"  # heuristic | api_judge
    reasoning: str = ""
    scores_json: str = ""  # JSON blob with dimension scores
    created_at: str = field(default_factory=_now)


@dataclass
class Refinement:
    id: Optional[int] = None
    hypothesis_id: int = 0
    suggestion: str = ""
    evidence_summary: str = ""
    new_hypothesis_id: Optional[int] = None
    created_at: str = field(default_factory=_now)
