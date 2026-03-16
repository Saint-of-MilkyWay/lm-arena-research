# Current Architecture

This repository follows a small layered architecture with a few sidecar entry
points.

## Overview

### Layer 1 — interaction surfaces

Primary files:

- `lm_arena_research/ingest.py`
- `lm_arena_research/arena.py`
- `lm_arena_research/browser.py`
- `scripts/arena_capture.js`
- `lm_arena_research/cli.py`

Responsibilities:

- accept responses from manual entry,
- import saved response files,
- parse supervised Arena battle text,
- experiment with browser-based Arena capture,
- normalize captured content into response records.

### Layer 2 — persistence

Primary files:

- `lm_arena_research/db.py`
- `lm_arena_research/models.py`

Responsibilities:

- define the SQLite schema,
- persist sessions, hypotheses, prompts, responses, comparisons, refinements,
- provide simple CRUD helpers,
- keep the rest of the system storage-agnostic.

### Layer 3 — analysis and reporting

Primary files:

- `lm_arena_research/compare.py`
- `lm_arena_research/refine.py`
- `lm_arena_research/export.py`

Responsibilities:

- compare responses with heuristics or optional API judging,
- aggregate evidence across prompts,
- generate refinement suggestions,
- export a session into Markdown.

## Main execution surfaces

### Python CLI

`lm_arena_research/cli.py` is the main orchestrator.

It handles:

- database setup,
- session and hypothesis management,
- prompt / response ingestion,
- Arena capture commands,
- compare / refine / export,
- the bridge into Node-based auto-capture.

### Node.js sidecar

`scripts/arena_capture.js` is a separate automation surface for live LM Arena
interaction.

It is intentionally isolated because:

- it depends on Node.js packages,
- it has browser-runtime complexity,
- it is more fragile than the local Python core,
- it should fail without corrupting the research engine.

## Data model

The core relational chain is:

`Session -> Hypothesis`

`Session -> Prompt -> Response -> Comparison`

`Hypothesis -> Refinement`

This allows the repo to capture both:

- the experimental setup, and
- the evidence derived from model outputs.

## Runtime data flow

### Local / supervised path

1. CLI receives a command.
2. Layer 1 ingests or parses response text.
3. Layer 2 stores normalized records in SQLite.
4. Layer 3 compares and refines.
5. Export renders the session to Markdown.

### Automated browser path

1. CLI invokes the Node sidecar.
2. Playwright / Crawlee attempts live Arena interaction.
3. The sidecar writes structured JSON output.
4. Python imports that JSON into SQLite.
5. The rest of the pipeline continues unchanged.

## State and persistence notes

- **Canonical persistence** lives in SQLite.
- **Arena active session state** in `arena.py` is process-local and in-memory.
- **Browser evidence** is written to JSON / screenshot artifacts outside the DB.

## Testing shape

The test suite emphasizes the Python core:

- DB behavior
- compare logic
- refine logic
- ingest CLI behavior
- Arena parsing and storage

This reflects the current architecture priority: keep the research engine stable
even when live browser automation is uncertain.