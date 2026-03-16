Build an end-to-end local research orchestration tool based on the previously drafted docs.

Goal:
Implement a working v1 for LM Arena-centered hypothesis refinement research.

Critical constraints:
- This is for research assistance, not leaderboard abuse.
- Do NOT implement anti-bot bypassing, CAPTCHA bypassing, stealth automation, or vote manipulation.
- Do NOT assume unverified built-in OpenClaw browser tools.
- It is acceptable for LM Arena ingestion to be manual / clipboard-assisted / file-based in v1.
- Build a real runnable project, not just docs.

Deliverables:
1. A runnable project in this repo
2. README.md with setup and usage
3. CLI for:
   - creating a hypothesis
   - adding prompts
   - capturing responses manually
   - importing responses from text files
   - listing sessions/hypotheses/prompts/responses
   - comparing responses for a prompt
   - generating refinement suggestions
   - exporting a markdown session summary
4. SQLite storage
5. Clear project structure
6. Tests for core logic where practical
7. Example seed/demo data if helpful

Architecture requirements:
- Layer 1: interaction surfaces
  - manual capture
  - file import
  - optional placeholder/stub for future Arena capture adapters
- Layer 2: storage/session memory
  - SQLite
  - hypotheses, prompts, responses, sessions, comparisons
- Layer 3: compare/judge/refine loop
  - implement a deterministic/local comparison fallback
  - if an API judge is not configured, still produce useful comparison output heuristically
  - if API keys are configured, optionally support judge-model comparison, but project must still work without them

Implementation preferences:
- Python 3.11+ preferred, but adapt if host constraints require 3.9 compatibility
- Use a solid CLI library if available, otherwise argparse is fine
- Minimize dependencies
- Make the tool practical and readable

Need concrete commands like:
- init-db
- new-hypothesis
- add-prompt
- add-response
- import-response-file
- compare-prompt
- refine-hypothesis
- export-session
- demo

Important:
- Write down the rationale in docs inside the repo too
- Keep the tool useful for future extension to supervised VM/browser workflows

When completely finished:
1. Run tests if present
2. Print a concise DONE summary with files created and how to run it
3. Run this command to notify me:
openclaw system event --text "Done: OpenCode built end-to-end LM Arena research orchestration v1" --mode now
