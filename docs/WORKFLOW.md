# Current Workflow

This document captures the **current working workflow** in the repository as it
exists today.

## 1. Supported core workflow

The supported path is the local research loop:

1. Initialize the SQLite database.
2. Create a research session.
3. Add one or more hypotheses.
4. Add prompts to test those hypotheses.
5. Collect responses:
   - manually,
   - from files,
   - or through supervised LM Arena capture.
6. Run comparisons for a prompt.
7. Generate refinement suggestions.
8. Export the full session as Markdown.

This is the most stable workflow in the repo and does not require any external
API keys.

## 2. Ingestion paths

There are currently four meaningful input paths.

### A. Manual response entry

- CLI command adds a response directly to a prompt.
- Good for ad hoc experiments or copied model output.

### B. File import

- Imports `.txt` or `.md` files into the database.
- Good for reproducible batch experiments and archived outputs.

### C. Supervised Arena capture

- Start an Arena session linked to a research session.
- Open LM Arena in a real browser.
- User submits the prompt manually.
- User copies the prompt + response pair text.
- CLI parses the pasted text and stores both sides as `arena_capture` responses.

This is the **honest supported LM Arena workflow**.

### D. Automated Arena capture

- Python CLI can call a Node.js sidecar.
- The sidecar launches Playwright / Crawlee with a persistent profile.
- It attempts live capture and writes JSON to `total_war_results/`.
- Python then imports that JSON into SQLite.

This path exists, but should still be treated as **experimental** because live
LM Arena access is affected by Cloudflare / Turnstile checks.

## 3. Compare and refine loop

Once responses are stored, the workflow becomes consistent regardless of the
source.

1. `compare-prompt` creates pairwise comparisons.
2. The heuristic engine is always available.
3. If credentials are configured, an API judge can be used.
4. `refine-hypothesis` summarizes evidence across prompts in the session.
5. `export-session` produces a Markdown report of the full research trace.

## 4. Practical workflow hierarchy

If choosing the default path, use this order:

1. **Local manual/file workflow** for guaranteed operation
2. **Supervised Arena capture** for live Arena evidence
3. **Automated Arena capture** only when testing browser viability

## 5. Output artifacts in the repo

The repo currently produces or uses these artifact types:

- SQLite database files for canonical research state
- Markdown exports for reporting
- JSON capture artifacts in `total_war_results/`
- diagnostic logs and browser evidence files in the repo root
- tests that validate the core workflow and adapter behavior

## 6. Current truth statement

The repo's strongest proven workflow is:

**local research orchestration + supervised Arena capture + deterministic
comparison/refinement/export**.

The repo also contains active experimentation toward more automated browser
capture, but that should remain documented as experimental until it is proven
reliable against the live site.