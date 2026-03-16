# LM Arena Research Orchestration Tool

A local research tool for hypothesis refinement through LLM response comparison.
Designed for research assistance -- not leaderboard manipulation.

## Quick Start

```bash
# No external dependencies required for core functionality
python -m lm_arena_research init-db
python -m lm_arena_research demo

# Or install as a package
pip install -e .
lm-arena-research demo
```

## Requirements

- Python 3.9+
- No external dependencies for core functionality
- Optional: `openai` package for API-based judging (`pip install -e ".[judge]"`)
- Optional: `pytest` for tests (`pip install -e ".[dev]"`)

## Commands

### Database

```bash
# Initialize the database (creates tables, idempotent)
python -m lm_arena_research init-db

# Load demo/seed data
python -m lm_arena_research demo
```

### Sessions

```bash
# Create a new research session
python -m lm_arena_research new-session --name "Code Quality Study" --description "Comparing code gen"

# List all sessions
python -m lm_arena_research list-sessions
```

### Hypotheses

```bash
# Add a hypothesis to a session
python -m lm_arena_research new-hypothesis --session-id 1 \
    --text "GPT-4 produces more complete code than Claude for algorithmic tasks"

# List hypotheses
python -m lm_arena_research list-hypotheses --session-id 1
```

### Prompts

```bash
# Add a test prompt
python -m lm_arena_research add-prompt --session-id 1 \
    --text "Write a Python function to find the LCA of two nodes in a BST" \
    --category algorithms

# List prompts
python -m lm_arena_research list-prompts --session-id 1
```

### Responses

```bash
# Add a response manually
python -m lm_arena_research add-response --prompt-id 1 \
    --model gpt-4 --text "def find_lca(root, p, q): ..."

# Read response from stdin
echo "response text" | python -m lm_arena_research add-response \
    --prompt-id 1 --model claude --text -

# Import from a file
python -m lm_arena_research import-response-file --prompt-id 1 \
    --model gpt-4 --file responses/gpt4_output.txt

# Import all files from a directory
python -m lm_arena_research import-response-dir --prompt-id 1 \
    --dir responses/

# List responses for a prompt
python -m lm_arena_research list-responses --prompt-id 1
```

### Comparison

```bash
# Compare all responses for a prompt (uses heuristic scoring by default)
python -m lm_arena_research compare-prompt --prompt-id 1

# Compare two specific responses
python -m lm_arena_research compare-prompt --prompt-id 1 \
    --response-a 1 --response-b 2

# Force local heuristic (skip API even if OPENAI_API_KEY is set)
python -m lm_arena_research compare-prompt --prompt-id 1 --local
```

Comparison works fully offline with deterministic heuristics.
If `OPENAI_API_KEY` (or `KIMI_API_KEY`) is set, an optional LLM judge
is used instead; pass `--local` to override.

### Refinement

```bash
# Generate refinement suggestions for a hypothesis
python -m lm_arena_research refine-hypothesis --hypothesis-id 1

# Force local heuristic (skip API even if OPENAI_API_KEY is set)
python -m lm_arena_research refine-hypothesis --hypothesis-id 1 --local
```

### Export

```bash
# Export session as Markdown (stdout)
python -m lm_arena_research export-session --session-id 1

# Export to file
python -m lm_arena_research export-session --session-id 1 -o session_report.md
```

## Typical Workflow

1. **Create a session** with a research question
2. **State a hypothesis** about model behavior
3. **Add prompts** that test the hypothesis
4. **Collect responses** from different models (manually, from files, or from Arena)
5. **Compare** responses -- the tool scores them on thoroughness, structure, specificity, etc.
6. **Refine** the hypothesis based on comparison evidence
7. **Export** a session summary for documentation

## Arena Capture Workflow (Layer 1)

The Arena capture adapter provides a **supervised, human-in-the-loop** workflow
for collecting battle data from [LM Arena](https://lmarena.ai).

### What it does (honestly)

- **Structured capture**: Parse Arena battle text (prompt + Model A + Model B responses) from pasted text, files, or stdin
- **Multiple formats**: Supports labeled (`Model A: ...`), separator-delimited (`---`), and paragraph-separated formats
- **Session linking**: Arena capture sessions track battles and link to research sessions
- **Model reveal tracking**: Record revealed model names and votes
- **DB integration**: Captured responses are stored with `source="arena_capture"` and full metadata, then flow into the existing compare/refine pipeline
- **Best-effort parsing**: If the text can't be parsed perfectly, it stores what it can with degraded output rather than failing silently

### What it does NOT do

- **No browser automation**: The user must interact with LM Arena manually in their browser
- **No CAPTCHA/anti-bot bypass**: No stealth techniques of any kind
- **No vote manipulation**: Vote recording is observational only
- **No guaranteed parsing**: Arena's HTML/output format may change; parsing is best-effort

### Arena Commands

```bash
# Start an arena capture session (links to a research session)
python -m lm_arena_research arena-start --session-id 1 --notes "Testing code gen"

# Open LM Arena in your default browser
python -m lm_arena_research arena-open
python -m lm_arena_research arena-open --mode direct

# Check arena session status
python -m lm_arena_research arena-status
python -m lm_arena_research arena-status --session-id 1

# Capture a battle from pasted text (reads from stdin)
python -m lm_arena_research arena-capture --prompt-id 1

# Capture a battle from a text argument
python -m lm_arena_research arena-capture --prompt-id 1 \
    --text "Prompt:\nWrite hello world\n\nModel A:\nprint('Hello')\n\nModel B:\nputs 'Hello'"

# Capture from a saved file
python -m lm_arena_research arena-capture --prompt-id 1 --file battle.txt

# Capture with model names and vote
python -m lm_arena_research arena-capture --prompt-id 1 \
    --file battle.txt --model-a gpt-4 --model-b claude-3 --vote a

# Import a saved battle file (same as arena-capture --file, alternative name)
python -m lm_arena_research arena-import-battle --prompt-id 1 --file battle.txt

# End an arena capture session
python -m lm_arena_research arena-end --session-id 1
```

### Capture Text Formats

The parser accepts these formats (most to least structured):

**Format 1 -- Labeled sections:**
```
Prompt:
Write a hello world program

Model A:
print("Hello, World!")

Model B:
console.log("Hello, World!");
```

**Format 2 -- Separator-delimited:**
```
Write a hello world program
---
print("Hello, World!")
---
console.log("Hello, World!");
```

**Format 3 -- Paragraph-separated:**
```
Write a hello world program

print("Hello, World!")

console.log("Hello, World!");
```

### Typical Arena Workflow

```bash
# 1. Setup session and prompt
python -m lm_arena_research init-db
python -m lm_arena_research new-session --name "Code Quality Study"
python -m lm_arena_research add-prompt --session-id 1 --text "Write FizzBuzz" --category code
python -m lm_arena_research new-hypothesis --session-id 1 --text "Larger models produce more complete code"

# 2. Start arena capture session
python -m lm_arena_research arena-start --session-id 1

# 3. Open Arena, submit prompt, copy battle text
python -m lm_arena_research arena-open

# 4. Capture the battle (paste from clipboard)
python -m lm_arena_research arena-capture --prompt-id 1

# 5. After reveal, update with model names
python -m lm_arena_research arena-capture --prompt-id 1 \
    --file battle2.txt --model-a gpt-4 --model-b claude-3

# 6. Compare and analyze
python -m lm_arena_research compare-prompt --prompt-id 1
python -m lm_arena_research refine-hypothesis --hypothesis-id 1

# 7. Export
python -m lm_arena_research export-session --session-id 1 -o report.md
```

## Configuration

| Environment Variable | Purpose | Default |
|---------------------|---------|---------|
| `LM_ARENA_DB` | Database file path | `lm_arena_research.db` |
| `OPENAI_API_KEY` | Enable optional API-based judging (not required) | (not set -- heuristic used) |
| `KIMI_API_KEY` | Alternative API key for Moonshot/Kimi judge | (not set) |
| `LM_ARENA_JUDGE_MODEL` | Model for API judge | `gpt-4o-mini` |

All core functionality (compare, refine, export) works without any API keys.
The heuristic comparison engine is always available as the default.

## Comparison Dimensions

The heuristic comparison engine scores responses on:

| Dimension | Weight | What it measures |
|-----------|--------|-----------------|
| Thoroughness | 0.20 | Word count (normalized) |
| Vocabulary Richness | 0.15 | Unique word ratio |
| Structure | 0.20 | Headings, lists, formatting |
| Specificity | 0.25 | Numbers, technical terms |
| Code Examples | 0.20 | Code block count |

## Extending

The `arena.py` module provides the `SupervisedArenaAdapter` class for
human-in-the-loop Arena capture. The adapter pattern supports future extensions:

- **Clipboard monitoring adapter**: Watch clipboard for Arena paste events
- **Arena API adapter**: If/when LM Arena provides a public API
- **Log parser adapter**: Parse Arena's exported battle logs

The `ArenaCaptureAdapter` base class in `ingest.py` and the `ADAPTERS` registry
provide the extension points. See `docs/RATIONALE.md` for design details.

### Browser Automation Status

The `browser.py` module contains a Playwright-based adapter and the repo
includes Crawlee/Node.js sidecars for Arena capture. Cloudflare Turnstile
verification is required on first use; a persistent browser profile
reduces friction on subsequent runs.

## Automated Arena Capture

The automated capture pipeline (`arena-auto-capture`) provides a
**single-command workflow** for collecting Arena battle data using Crawlee +
Playwright. It handles browser lifecycle, prompt submission, response capture,
and DB import automatically.

### How it works

1. Launches a Crawlee PlaywrightCrawler with a **persistent browser profile**
   (`tw_chrome_profile/`) to maintain session cookies across runs
2. Navigates to LM Arena and detects any Cloudflare blockers
3. Submits the prompt, handles consent dialogs
4. Waits for model responses to complete (stability detection)
5. Outputs structured JSON to `total_war_results/`
6. Python CLI imports the JSON into the SQLite DB

### Quick start (single command)

```bash
# Via npm (Node.js only -- outputs JSON, no DB import)
npm run capture -- --prompt "Your research question here"

# Via Python CLI (full pipeline: browser -> JSON -> DB)
python -m lm_arena_research arena-auto-capture --prompt "Your research question here"
```

### Automated capture commands

```bash
# Basic automated capture (auto-creates session and prompt)
python -m lm_arena_research arena-auto-capture \
    --prompt "Will Intel Foundry achieve breakeven by 2027?"

# With explicit prompt ID (link to existing prompt)
python -m lm_arena_research arena-auto-capture \
    --prompt "Analyze Intel 18A progress" --prompt-id 1

# With custom timeouts
python -m lm_arena_research arena-auto-capture \
    --prompt "Complex analysis question" \
    --timeout 300 --response-timeout 300

# Battle mode (side-by-side comparison)
python -m lm_arena_research arena-auto-capture \
    --prompt "Write FizzBuzz" --mode battle
```

### Session persistence

The browser profile is stored in `tw_chrome_profile/` and persists across
runs. On first use, Cloudflare Turnstile verification may appear in the
headed browser window -- solve it manually and the session cookie will be
reused on subsequent runs, reducing or eliminating verification friction.

### Limitations (honest)

- **Cloudflare Turnstile**: On first use (or when cookies expire), the
  Turnstile checkbox requires a human click in the headed browser window.
  The script detects this and waits with a configurable timeout.
- **No CAPTCHA solving**: The pipeline does NOT implement any automated
  CAPTCHA solving or Turnstile bypass. This is by design.
- **No stealth evasion**: No techniques that violate Terms of Service.
- **Best-effort parsing**: Arena's DOM structure may change; response
  extraction is heuristic-based and not guaranteed.
- **Headed mode recommended**: Headless mode is almost certainly blocked
  by Cloudflare. Default is headed.

### Output format

Capture results are saved as JSON in `total_war_results/`:

```json
{
  "success": true,
  "prompt": "Your prompt text",
  "captured_at": "2026-03-16T...",
  "response_a": "Model A's response text...",
  "response_b": "Model B's response text...",
  "model_a_name": "Unknown-A",
  "model_b_name": "Unknown-B",
  "method": "crawlee_auto_capture",
  "url": "https://lmarena.ai/?mode=direct"
}
```

### Typical automated workflow

```bash
# 1. Initialize DB and create a research session
python -m lm_arena_research init-db
python -m lm_arena_research new-session --name "Intel Foundry Analysis"
python -m lm_arena_research new-hypothesis --session-id 1 \
    --text "Models diverge on Intel Foundry timeline predictions"

# 2. Run automated capture (auto-creates prompt, imports into DB)
python -m lm_arena_research arena-auto-capture \
    --prompt "Will Intel Foundry achieve breakeven by 2027?" \
    --session-id 1

# 3. Compare and analyze
python -m lm_arena_research compare-prompt --prompt-id 1
python -m lm_arena_research refine-hypothesis --hypothesis-id 1

# 4. Export
python -m lm_arena_research export-session --session-id 1 -o report.md
```

## Project Structure

```
lm_arena_research/
  __init__.py       - Package metadata
  __main__.py       - python -m entry point
  models.py         - Data classes (Session, Hypothesis, Prompt, Response, ...)
  db.py             - SQLite storage layer (Layer 2)
  ingest.py         - Interaction surfaces: file import, adapters (Layer 1)
  arena.py          - Arena capture adapter + auto-capture bridge (Layer 1)
  compare.py        - Heuristic + API comparison engine (Layer 3)
  refine.py         - Hypothesis refinement engine (Layer 3)
  export.py         - Markdown export
  demo.py           - Demo/seed data
  cli.py            - CLI commands (arena-*, arena-auto-capture)
scripts/
  arena_capture.js  - Crawlee + Playwright automated capture (Node.js)
tests/
  test_db.py        - Database layer tests
  test_compare.py   - Comparison engine tests
  test_refine.py    - Refinement engine tests
  test_ingest_cli.py - Ingestion and CLI integration tests
  test_arena.py     - Arena capture adapter tests
docs/
  RATIONALE.md      - Design rationale and architecture docs
```

## Running Tests

```bash
pip install -e ".[dev]"
pytest tests/ -v
```
