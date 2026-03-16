"""Interaction surfaces (Layer 1).

Handles manual capture, file import, and provides stubs for future
Arena capture adapters.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import List, Optional

from . import db
from .models import Response


# ---------------------------------------------------------------------------
# File import
# ---------------------------------------------------------------------------


def import_response_from_file(
    file_path: str,
    prompt_id: int,
    model_name: str,
    db_path: str = db.DEFAULT_DB_PATH,
) -> Response:
    """Import a single response from a text file.

    The entire file content becomes the response text.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    text = path.read_text(encoding="utf-8")
    metadata = json.dumps({"source_file": str(path.resolve())})

    return db.create_response(
        prompt_id=prompt_id,
        model_name=model_name,
        text=text.strip(),
        source="file_import",
        metadata=metadata,
        db_path=db_path,
    )


def import_batch_from_directory(
    dir_path: str,
    prompt_id: int,
    model_name: str = "",
    db_path: str = db.DEFAULT_DB_PATH,
) -> List[Response]:
    """Import all .txt and .md files from a directory as responses.

    If model_name is empty, tries to infer from filename (e.g., 'gpt4_response.txt' -> 'gpt4').
    """
    d = Path(dir_path)
    if not d.is_dir():
        raise NotADirectoryError(f"Not a directory: {dir_path}")

    results: List[Response] = []
    for f in sorted(d.iterdir()):
        if f.suffix in (".txt", ".md"):
            name = model_name or f.stem.replace("_response", "").replace("_", "-")
            results.append(import_response_from_file(str(f), prompt_id, name, db_path))

    return results


# ---------------------------------------------------------------------------
# Manual capture helper
# ---------------------------------------------------------------------------


def add_manual_response(
    prompt_id: int,
    model_name: str,
    text: str,
    db_path: str = db.DEFAULT_DB_PATH,
) -> Response:
    """Add a response entered manually (e.g., pasted from clipboard)."""
    return db.create_response(
        prompt_id=prompt_id,
        model_name=model_name,
        text=text.strip(),
        source="manual",
        db_path=db_path,
    )


# ---------------------------------------------------------------------------
# Arena capture adapter stubs (Layer 1 extensibility)
# ---------------------------------------------------------------------------


class ArenaCaptureAdapter:
    """Base class / interface for future Arena capture adapters.

    In v1 this is a placeholder. Future implementations might:
    - Monitor a clipboard for Arena response pairs
    - Parse exported Arena battle logs
    - Integrate with supervised browser automation (VM-based)
    """

    name: str = "base"

    def capture(
        self, prompt_id: int, db_path: str = db.DEFAULT_DB_PATH
    ) -> List[Response]:
        """Capture responses from the arena. Override in subclasses."""
        raise NotImplementedError(
            f"Adapter '{self.name}' does not implement capture(). "
            "This is a stub for future extension."
        )


class ClipboardAdapter(ArenaCaptureAdapter):
    """Placeholder for a future clipboard-monitoring adapter."""

    name = "clipboard"

    def capture(
        self, prompt_id: int, db_path: str = db.DEFAULT_DB_PATH
    ) -> List[Response]:
        raise NotImplementedError(
            "Clipboard capture is not yet implemented. "
            "Use 'add-response' or 'import-response-file' for now."
        )


class ArenaLogAdapter(ArenaCaptureAdapter):
    """Placeholder for parsing exported Arena battle logs."""

    name = "arena_log"

    def capture(
        self, prompt_id: int, db_path: str = db.DEFAULT_DB_PATH
    ) -> List[Response]:
        raise NotImplementedError(
            "Arena log parsing is not yet implemented. "
            "Use 'import-response-file' to import saved Arena outputs."
        )


# Registry of capture adapters
# Import here to avoid circular imports at module level
def _get_supervised_adapter():
    from .arena import SupervisedArenaAdapter

    return SupervisedArenaAdapter


ADAPTERS = {
    "clipboard": ClipboardAdapter,
    "arena_log": ArenaLogAdapter,
    "supervised": _get_supervised_adapter,
}
