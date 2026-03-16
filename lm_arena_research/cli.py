"""CLI entry point for the LM Arena Research Orchestration Tool.

Uses argparse (stdlib) to keep dependencies minimal.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import textwrap
from pathlib import Path

from . import db
from .arena import (
    capture_and_store,
    end_arena_session,
    get_arena_session,
    import_auto_capture_json,
    import_battle_file,
    list_arena_sessions,
    open_arena,
    parse_battle_text,
    run_auto_capture,
    start_arena_session,
)
from .compare import compare_all_for_prompt, compare_responses
from .demo import load_demo
from .export import export_session_markdown
from .ingest import (
    add_manual_response,
    import_batch_from_directory,
    import_response_from_file,
)
from .refine import refine_hypothesis

# Browser capture (optional -- requires playwright)
try:
    from .browser import browser_capture_and_store, capture_arena_battle

    _HAS_BROWSER = True
except ImportError:
    _HAS_BROWSER = False


def _get_db(args) -> str:
    return getattr(args, "db", db.DEFAULT_DB_PATH)


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------


def cmd_init_db(args):
    path = db.init_db(_get_db(args))
    print(f"Database initialized: {path}")


def cmd_new_session(args):
    db.init_db(_get_db(args))
    s = db.create_session(args.name, args.description or "", _get_db(args))
    print(f"Session #{s.id} created: {s.name}")


def cmd_list_sessions(args):
    sessions = db.list_sessions(_get_db(args))
    if not sessions:
        print("No sessions yet. Create one with 'new-session'.")
        return
    for s in sessions:
        print(f"  #{s.id}  {s.name}  ({s.created_at})")
        if s.description:
            print(f"        {s.description[:80]}")


def cmd_new_hypothesis(args):
    h = db.create_hypothesis(
        session_id=args.session_id,
        text=args.text,
        version=args.version,
        parent_id=args.parent_id,
        db_path=_get_db(args),
    )
    print(f"Hypothesis #{h.id} (v{h.version}) created in session #{h.session_id}")


def cmd_list_hypotheses(args):
    hyps = db.list_hypotheses(args.session_id, _get_db(args))
    if not hyps:
        print("No hypotheses for this session.")
        return
    for h in hyps:
        parent = f" (from #{h.parent_id})" if h.parent_id else ""
        print(f"  #{h.id} v{h.version}{parent}: {h.text[:100]}")


def cmd_add_prompt(args):
    p = db.create_prompt(args.session_id, args.text, args.category or "", _get_db(args))
    print(f"Prompt #{p.id} added to session #{p.session_id}")


def cmd_list_prompts(args):
    prompts = db.list_prompts(args.session_id, _get_db(args))
    if not prompts:
        print("No prompts for this session.")
        return
    for p in prompts:
        cat = f" [{p.category}]" if p.category else ""
        print(f"  #{p.id}{cat}: {p.text[:100]}")


def cmd_add_response(args):
    text = args.text
    if text == "-":
        print("Enter response text (Ctrl-D / Ctrl-Z to finish):")
        text = sys.stdin.read()
    r = add_manual_response(args.prompt_id, args.model, text, _get_db(args))
    print(f"Response #{r.id} from '{r.model_name}' added to prompt #{r.prompt_id}")


def cmd_list_responses(args):
    responses = db.list_responses(args.prompt_id, _get_db(args))
    if not responses:
        print("No responses for this prompt.")
        return
    for r in responses:
        preview = r.text[:80].replace("\n", " ")
        print(f"  #{r.id} [{r.model_name}] ({r.source}): {preview}...")


def cmd_import_response_file(args):
    r = import_response_from_file(args.file, args.prompt_id, args.model, _get_db(args))
    print(f"Response #{r.id} imported from '{args.file}' (model: {r.model_name})")


def cmd_import_response_dir(args):
    results = import_batch_from_directory(
        args.dir, args.prompt_id, args.model or "", _get_db(args)
    )
    print(f"Imported {len(results)} response(s) from '{args.dir}'")
    for r in results:
        print(f"  #{r.id} [{r.model_name}]")


def cmd_compare_prompt(args):
    force_heuristic = getattr(args, "local", False)
    if args.response_a and args.response_b:
        comp = compare_responses(
            args.prompt_id,
            args.response_a,
            args.response_b,
            _get_db(args),
            force_heuristic=force_heuristic,
        )
        comparisons = [comp]
    else:
        comparisons = compare_all_for_prompt(
            args.prompt_id, _get_db(args), force_heuristic=force_heuristic
        )

    if not comparisons:
        print("Need at least 2 responses to compare. Add more responses first.")
        return

    for c in comparisons:
        print(
            f"\nComparison #{c.id}: Response #{c.response_a_id} vs #{c.response_b_id}"
        )
        print(f"  Winner: {c.winner} (method: {c.method})")
        if c.reasoning:
            print(f"  Reasoning:\n{textwrap.indent(c.reasoning, '    ')}")


def cmd_refine_hypothesis(args):
    ref = refine_hypothesis(args.hypothesis_id, _get_db(args), force_local=args.local)
    print(f"\nRefinement #{ref.id} for Hypothesis #{ref.hypothesis_id}")
    print(f"\nSuggestion:\n{ref.suggestion}")
    if ref.evidence_summary:
        print(f"\nEvidence:\n{ref.evidence_summary}")


def cmd_export_session(args):
    md = export_session_markdown(args.session_id, _get_db(args))
    if args.output:
        Path(args.output).write_text(md, encoding="utf-8")
        print(f"Exported to {args.output}")
    else:
        print(md)


def cmd_demo(args):
    summary = load_demo(_get_db(args))
    print(summary)
    print("\nTry: python -m lm_arena_research export-session --session-id 1")


# ---------------------------------------------------------------------------
# Arena command handlers
# ---------------------------------------------------------------------------


def cmd_arena_start(args):
    db.init_db(_get_db(args))
    arena_session = start_arena_session(
        session_id=args.session_id,
        notes=args.notes or "",
        db_path=_get_db(args),
    )
    print(f"Arena capture session started for research session #{args.session_id}")
    print(f"  Status: {arena_session.status}")
    print(f"  Created: {arena_session.created_at}")
    if arena_session.notes:
        print(f"  Notes: {arena_session.notes}")
    print("\nWorkflow:")
    print("  1. Run 'arena-open' to open LM Arena in your browser")
    print("  2. Submit your prompt in the Arena")
    print("  3. Copy the battle text (prompt + both responses)")
    print("  4. Run 'arena-capture' to parse and store the battle")


def cmd_arena_open(args):
    mode = getattr(args, "mode", "battle")
    success, message = open_arena(mode)
    print(message)
    if success:
        print("\nAfter you receive Arena responses, capture them with 'arena-capture'.")


def cmd_arena_status(args):
    if args.session_id:
        arena_session = get_arena_session(args.session_id)
        if arena_session is None:
            print(f"No active arena session for research session #{args.session_id}.")
            return
        print(f"Arena session for research session #{arena_session.session_id}:")
        print(f"  Status: {arena_session.status}")
        print(f"  Battles captured: {len(arena_session.battles)}")
        print(f"  Created: {arena_session.created_at}")
        if arena_session.notes:
            print(f"  Notes: {arena_session.notes}")
        for i, battle in enumerate(arena_session.battles, 1):
            revealed = (
                f" ({battle.model_a} vs {battle.model_b})" if battle.revealed else ""
            )
            print(f"  Battle {i}: {battle.prompt_text[:60]}...{revealed}")
    else:
        sessions = list_arena_sessions()
        if not sessions:
            print("No active arena sessions. Start one with 'arena-start'.")
            return
        for s in sessions:
            print(f"  Session #{s.session_id}: {s.status} ({len(s.battles)} battles)")


def cmd_arena_capture(args):
    db_path = _get_db(args)

    # Read capture text from argument, file, or stdin
    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
    elif args.text and args.text != "-":
        text = args.text
    else:
        print("Paste the Arena battle text below.")
        print("Include the prompt and both model responses.")
        print("Supported formats:")
        print("  - Labeled: 'Prompt: ... Model A: ... Model B: ...'")
        print("  - Separated: three blocks split by '---'")
        print("  - Paragraphs: three blocks split by blank lines")
        print("Finish with Ctrl-D (Unix) or Ctrl-Z + Enter (Windows).")
        print("---")
        text = sys.stdin.read()

    if not text.strip():
        print("Error: No capture text provided.", file=sys.stderr)
        return

    battle, ra, rb = capture_and_store(
        text=text,
        prompt_id=args.prompt_id,
        session_id=getattr(args, "session_id", None),
        vote=args.vote or "",
        model_a=args.model_a or "",
        model_b=args.model_b or "",
        db_path=db_path,
    )

    print(f"Battle captured and stored:")
    print(f"  Prompt: {battle.prompt_text[:80]}...")
    print(f"  Response A (#{ra.id}): [{ra.model_name}] {ra.text[:60]}...")
    print(f"  Response B (#{rb.id}): [{rb.model_name}] {rb.text[:60]}...")
    if battle.revealed:
        print(f"  Models revealed: {battle.model_a} vs {battle.model_b}")
    if battle.vote:
        print(f"  Vote recorded: {battle.vote}")
    print(f"\nResponses stored as arena_capture source in prompt #{args.prompt_id}.")


def cmd_arena_import_battle(args):
    db_path = _get_db(args)

    battle, ra, rb = import_battle_file(
        file_path=args.file,
        prompt_id=args.prompt_id,
        session_id=getattr(args, "session_id", None),
        model_a=args.model_a or "",
        model_b=args.model_b or "",
        db_path=db_path,
    )

    print(f"Battle imported from '{args.file}':")
    print(f"  Prompt: {battle.prompt_text[:80]}...")
    print(f"  Response A (#{ra.id}): [{ra.model_name}] {ra.text[:60]}...")
    print(f"  Response B (#{rb.id}): [{rb.model_name}] {rb.text[:60]}...")


def cmd_arena_end(args):
    arena_session = end_arena_session(args.session_id)
    if arena_session is None:
        print(f"No active arena session for research session #{args.session_id}.")
        return
    print(f"Arena session for research session #{args.session_id} completed.")
    print(f"  Total battles captured: {len(arena_session.battles)}")


def cmd_arena_browser_capture(args):
    """Run browser-automated Arena capture (experimental -- likely blocked)."""
    if not _HAS_BROWSER:
        print(
            "Error: Browser capture requires playwright.\n"
            "Install: pip install playwright && python -m playwright install chromium",
            file=sys.stderr,
        )
        return

    print(
        "WARNING: Automated browser capture is experimental and currently\n"
        "blocked by Cloudflare Turnstile in all tested configurations.\n"
        "The recommended workflow is supervised capture via 'arena-capture'.\n"
        "See browser.py and README for details.\n",
        file=sys.stderr,
    )

    import logging

    if args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    db_path = _get_db(args)
    db.init_db(db_path)

    # Ensure session exists; create one if needed
    session_id = args.session_id
    session = db.get_session(session_id, db_path)
    if session is None:
        print(
            f"Error: Session #{session_id} not found. Create it first.", file=sys.stderr
        )
        return

    prompt_text = args.prompt
    if prompt_text == "-":
        print("Enter prompt text (Ctrl-D to finish):")
        prompt_text = sys.stdin.read().strip()

    if not prompt_text:
        print("Error: No prompt text provided.", file=sys.stderr)
        return

    print(f"Starting browser capture for session #{session_id}...")
    print(f"  Prompt: {prompt_text[:80]}...")
    print(f"  Headless: {args.headless}")
    print(f"  This will open a Chromium browser window. Do not interact with it.")
    print()

    result, ra_id, rb_id = browser_capture_and_store(
        prompt_text=prompt_text,
        session_id=session_id,
        headless=args.headless,
        screenshot_dir=args.screenshot_dir or ".",
        db_path=db_path,
    )

    if result.success:
        print(f"\nSUCCESS! Captured Arena battle.")
        print(f"  Chat URL: {result.chat_url}")
        print(
            f"  Response A (#{ra_id}): {len(result.response_a)} chars [{result.model_a}]"
        )
        print(f"    Preview: {result.response_a[:120]}...")
        print(
            f"  Response B (#{rb_id}): {len(result.response_b)} chars [{result.model_b}]"
        )
        print(f"    Preview: {result.response_b[:120]}...")
        print(f"  Timing: {result.timing_seconds}s")
        if result.screenshot_path:
            print(f"  Screenshot: {result.screenshot_path}")
    else:
        print(f"\nFAILED: {result.error}")
        print(f"  Timing: {result.timing_seconds}s")
        if result.screenshot_path:
            print(f"  Screenshot: {result.screenshot_path}")
        print("\nTroubleshooting:")
        print("  - Ensure you have a display (headed mode requires it)")
        print("  - Try running with --verbose for detailed logging")
        print("  - Check evidence screenshots for the exact failure point")


def cmd_arena_auto_capture(args):
    """Run automated Arena capture via Crawlee + Playwright Node.js sidecar."""
    db_path = _get_db(args)
    db.init_db(db_path)

    prompt_text = args.prompt
    if prompt_text == "-":
        print("Enter prompt text (Ctrl-D to finish):")
        prompt_text = sys.stdin.read().strip()

    if not prompt_text:
        print("Error: No prompt text provided.", file=sys.stderr)
        return

    # Ensure prompt_id exists, or create one
    prompt_id = args.prompt_id
    if prompt_id is None:
        # Auto-create in session 1
        session_id = args.session_id if args.session_id else 1
        session = db.get_session(session_id, db_path)
        if session is None:
            session = db.create_session(
                "Auto Capture", "Created by arena-auto-capture", db_path
            )
            session_id = session.id or 1
        p = db.create_prompt(session_id, prompt_text, "auto_capture", db_path)
        prompt_id = p.id or 1
        print(f"Created prompt #{prompt_id} in session #{session_id}")

    print(f"Starting automated Arena capture...")
    print(f"  Prompt: {prompt_text[:80]}{'...' if len(prompt_text) > 80 else ''}")
    print(f"  Prompt ID: {prompt_id}")
    print(f"  Headless: {args.headless}")
    print(f"  Blocker timeout: {args.timeout}s")
    print(f"  Response timeout: {args.response_timeout}s")
    print()

    try:
        battle, ra, rb = run_auto_capture(
            prompt_text=prompt_text,
            prompt_id=prompt_id,
            session_id=args.session_id,
            timeout=args.timeout,
            response_timeout=args.response_timeout,
            headless=args.headless,
            mode=args.mode,
            db_path=db_path,
        )

        print(f"\nCapture successful!")
        print(f"  Prompt: {battle.prompt_text[:80]}...")
        print(
            f"  Response A (#{ra.id}): [{ra.model_name}] "
            f"{ra.text[:80]}{'...' if len(ra.text) > 80 else ''}"
        )
        print(
            f"  Response B (#{rb.id}): [{rb.model_name}] "
            f"{rb.text[:80]}{'...' if len(rb.text) > 80 else ''}"
        )
        print(f"  Response A length: {len(ra.text)} chars")
        print(f"  Response B length: {len(rb.text)} chars")
        print(f"\nResponses stored as arena_capture source in prompt #{prompt_id}.")
    except (RuntimeError, FileNotFoundError, ValueError) as e:
        print(f"\nCapture failed: {e}", file=sys.stderr)
        print("\nTroubleshooting:", file=sys.stderr)
        print("  - Run in headed mode (default) to see the browser", file=sys.stderr)
        print(
            "  - If Turnstile appears, solve it manually -- session cookie persists",
            file=sys.stderr,
        )
        print(
            "  - Check total_war_results/ for screenshots and JSON output",
            file=sys.stderr,
        )
        return
    except subprocess.TimeoutExpired:
        print(
            "\nCapture timed out. The Node.js process did not complete in time.",
            file=sys.stderr,
        )
        return


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lm-arena-research",
        description="LM Arena Research Orchestration Tool -- hypothesis refinement through model comparison.",
    )
    parser.add_argument(
        "--db", default=db.DEFAULT_DB_PATH, help="Path to SQLite database file."
    )

    sub = parser.add_subparsers(dest="command", help="Available commands")

    # init-db
    sub.add_parser("init-db", help="Initialize the database (create tables).")

    # new-session
    p = sub.add_parser("new-session", help="Create a new research session.")
    p.add_argument("--name", required=True, help="Session name.")
    p.add_argument("--description", default="", help="Session description.")

    # list-sessions
    sub.add_parser("list-sessions", help="List all sessions.")

    # new-hypothesis
    p = sub.add_parser("new-hypothesis", help="Add a hypothesis to a session.")
    p.add_argument("--session-id", type=int, required=True)
    p.add_argument("--text", required=True, help="Hypothesis text.")
    p.add_argument("--version", type=int, default=1)
    p.add_argument(
        "--parent-id",
        type=int,
        default=None,
        help="Parent hypothesis ID for refinement chain.",
    )

    # list-hypotheses
    p = sub.add_parser("list-hypotheses", help="List hypotheses for a session.")
    p.add_argument("--session-id", type=int, required=True)

    # add-prompt
    p = sub.add_parser("add-prompt", help="Add a test prompt to a session.")
    p.add_argument("--session-id", type=int, required=True)
    p.add_argument("--text", required=True, help="Prompt text.")
    p.add_argument("--category", default="", help="Optional category tag.")

    # list-prompts
    p = sub.add_parser("list-prompts", help="List prompts for a session.")
    p.add_argument("--session-id", type=int, required=True)

    # add-response
    p = sub.add_parser("add-response", help="Add a model response to a prompt.")
    p.add_argument("--prompt-id", type=int, required=True)
    p.add_argument("--model", required=True, help="Model name.")
    p.add_argument(
        "--text", required=True, help='Response text (use "-" to read from stdin).'
    )

    # list-responses
    p = sub.add_parser("list-responses", help="List responses for a prompt.")
    p.add_argument("--prompt-id", type=int, required=True)

    # import-response-file
    p = sub.add_parser(
        "import-response-file", help="Import a response from a text file."
    )
    p.add_argument("--prompt-id", type=int, required=True)
    p.add_argument("--model", required=True, help="Model name.")
    p.add_argument("--file", required=True, help="Path to the response file.")

    # import-response-dir
    p = sub.add_parser(
        "import-response-dir",
        help="Import all .txt/.md files from a directory as responses.",
    )
    p.add_argument("--prompt-id", type=int, required=True)
    p.add_argument(
        "--model", default="", help="Model name (inferred from filename if empty)."
    )
    p.add_argument("--dir", required=True, help="Directory path.")

    # compare-prompt
    p = sub.add_parser("compare-prompt", help="Compare responses for a prompt.")
    p.add_argument("--prompt-id", type=int, required=True)
    p.add_argument(
        "--response-a", type=int, default=None, help="Specific response A ID."
    )
    p.add_argument(
        "--response-b", type=int, default=None, help="Specific response B ID."
    )
    p.add_argument(
        "--local",
        action="store_true",
        help="Force local/heuristic comparison (skip API judge even if OPENAI_API_KEY is set).",
    )

    # refine-hypothesis
    p = sub.add_parser(
        "refine-hypothesis", help="Generate refinement suggestions for a hypothesis."
    )
    p.add_argument("--hypothesis-id", type=int, required=True)
    p.add_argument(
        "--local",
        action="store_true",
        help="Force local/heuristic refinement (skip API).",
    )

    # export-session
    p = sub.add_parser("export-session", help="Export a session as Markdown.")
    p.add_argument("--session-id", type=int, required=True)
    p.add_argument(
        "--output",
        "-o",
        default="",
        help="Output file path (prints to stdout if empty).",
    )

    # demo
    sub.add_parser("demo", help="Load demo/seed data and run example comparisons.")

    # --- Arena capture commands (Layer 1) ---

    # arena-start
    p = sub.add_parser(
        "arena-start",
        help="Start an arena capture session linked to a research session.",
    )
    p.add_argument("--session-id", type=int, required=True, help="Research session ID.")
    p.add_argument("--notes", default="", help="Optional notes for this arena session.")

    # arena-open
    p = sub.add_parser(
        "arena-open",
        help="Open LM Arena in the default browser (convenience helper).",
    )
    p.add_argument(
        "--mode",
        choices=["battle", "direct"],
        default="battle",
        help="Arena mode: 'battle' for side-by-side, 'direct' for direct chat.",
    )

    # arena-status
    p = sub.add_parser(
        "arena-status",
        help="Show status of arena capture sessions.",
    )
    p.add_argument(
        "--session-id",
        type=int,
        default=None,
        help="Research session ID (omit to list all).",
    )

    # arena-capture
    p = sub.add_parser(
        "arena-capture",
        help="Capture an Arena battle (prompt + two responses) and store in DB.",
    )
    p.add_argument(
        "--prompt-id", type=int, required=True, help="Prompt ID to link responses to."
    )
    p.add_argument(
        "--session-id",
        type=int,
        default=None,
        help="Research session ID (for session tracking).",
    )
    p.add_argument(
        "--text", default="-", help="Battle text (use '-' or omit to read from stdin)."
    )
    p.add_argument("--file", default="", help="Read battle text from a file instead.")
    p.add_argument("--model-a", default="", help="Override Model A name (if revealed).")
    p.add_argument("--model-b", default="", help="Override Model B name (if revealed).")
    p.add_argument(
        "--vote",
        default="",
        choices=["a", "b", "tie", "both_bad", ""],
        help="Record your vote (optional).",
    )

    # arena-import-battle
    p = sub.add_parser(
        "arena-import-battle",
        help="Import a saved Arena battle from a text file.",
    )
    p.add_argument(
        "--prompt-id", type=int, required=True, help="Prompt ID to link responses to."
    )
    p.add_argument("--file", required=True, help="Path to saved battle text file.")
    p.add_argument(
        "--session-id",
        type=int,
        default=None,
        help="Research session ID (for session tracking).",
    )
    p.add_argument("--model-a", default="", help="Override Model A name.")
    p.add_argument("--model-b", default="", help="Override Model B name.")

    # arena-end
    p = sub.add_parser(
        "arena-end",
        help="End an arena capture session.",
    )
    p.add_argument("--session-id", type=int, required=True, help="Research session ID.")

    # arena-browser-capture
    p = sub.add_parser(
        "arena-browser-capture",
        help=(
            "[EXPERIMENTAL] Automated browser capture. Currently blocked by "
            "Cloudflare Turnstile; use 'arena-capture' for the supported supervised workflow."
        ),
    )
    p.add_argument("--session-id", type=int, required=True, help="Research session ID.")
    p.add_argument(
        "--prompt",
        required=True,
        help='Prompt text to submit (use "-" to read from stdin).',
    )
    p.add_argument(
        "--headless",
        action="store_true",
        default=False,
        help="Run headless (likely blocked by Cloudflare). Default: headed.",
    )
    p.add_argument(
        "--screenshot-dir",
        default=".",
        help="Directory to save evidence screenshots.",
    )
    p.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=False,
        help="Enable verbose logging.",
    )

    # arena-auto-capture
    p = sub.add_parser(
        "arena-auto-capture",
        help=(
            "Automated Arena capture: runs Crawlee + Playwright to submit a prompt, "
            "capture responses, and import into the DB. Single-command workflow."
        ),
    )
    p.add_argument(
        "--prompt",
        required=True,
        help='Prompt text to submit (use "-" to read from stdin).',
    )
    p.add_argument(
        "--prompt-id",
        type=int,
        default=None,
        help="Prompt ID to link responses to (auto-created if omitted).",
    )
    p.add_argument(
        "--session-id",
        type=int,
        default=None,
        help="Research session ID (auto-created if omitted).",
    )
    p.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="Blocker detection timeout in seconds (default: 180).",
    )
    p.add_argument(
        "--response-timeout",
        type=int,
        default=180,
        help="Response wait timeout in seconds (default: 180).",
    )
    p.add_argument(
        "--headless",
        action="store_true",
        default=False,
        help="Run headless (likely blocked by Cloudflare). Default: headed.",
    )
    p.add_argument(
        "--mode",
        choices=["direct", "battle"],
        default="direct",
        help="Arena mode: 'direct' for direct chat, 'battle' for side-by-side.",
    )

    return parser


COMMAND_MAP = {
    "init-db": cmd_init_db,
    "new-session": cmd_new_session,
    "list-sessions": cmd_list_sessions,
    "new-hypothesis": cmd_new_hypothesis,
    "list-hypotheses": cmd_list_hypotheses,
    "add-prompt": cmd_add_prompt,
    "list-prompts": cmd_list_prompts,
    "add-response": cmd_add_response,
    "list-responses": cmd_list_responses,
    "import-response-file": cmd_import_response_file,
    "import-response-dir": cmd_import_response_dir,
    "compare-prompt": cmd_compare_prompt,
    "refine-hypothesis": cmd_refine_hypothesis,
    "export-session": cmd_export_session,
    "demo": cmd_demo,
    # Arena capture commands (Layer 1)
    "arena-start": cmd_arena_start,
    "arena-open": cmd_arena_open,
    "arena-status": cmd_arena_status,
    "arena-capture": cmd_arena_capture,
    "arena-import-battle": cmd_arena_import_battle,
    "arena-end": cmd_arena_end,
    # Browser automation (Layer 1b)
    "arena-browser-capture": cmd_arena_browser_capture,
    # Automated capture (Crawlee + Playwright sidecar)
    "arena-auto-capture": cmd_arena_auto_capture,
}


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    handler = COMMAND_MAP.get(args.command)
    if handler is None:
        print(f"Unknown command: {args.command}", file=sys.stderr)
        return 1

    try:
        handler(args)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
