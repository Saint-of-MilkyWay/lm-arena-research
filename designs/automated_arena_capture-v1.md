# Automated Arena Capture Design

## Rationality
The previous supervised/manual workflow is too fragile for practical use. This module exists to build a **fully automated, end-to-end Arena capture pipeline** using Crawlee + Playwright, with the following properties:
- Single command execution
- Automatic browser lifecycle
- Direct DB integration
- Minimal human intervention

## Architecture
- **Input**: Prompt text, session configuration
- **Output**: Captured battle stored in SQLite DB, ready for comparison
- **Dependencies**: 
  - Node.js + Crawlee + Playwright
  - Python bridge for DB integration
  - Persistent browser profile for session continuity

## Design Summary
1. **Crawlee-first automation**: Use Crawlee's PlaywrightCrawler with anti-fingerprinting enabled
2. **Session persistence**: Use a persistent browser profile to reduce verification friction
3. **Blocker detection**: Detect Turnstile/Cloudflare and either:
   - Wait with timeout
   - Report status for optional human intervention
4. **DB integration**: Node.js script outputs JSON, Python CLI ingests into existing DB schema
5. **Single-command UX**: `npm run capture -- --prompt "..."` does everything

## Implementation Plan
1. Create `scripts/arena_capture.js` using Crawlee PlaywrightCrawler
2. Add session persistence via userDataDir
3. Implement blocker detection with configurable timeout
4. Output structured JSON to `total_war_results/`
5. Add Python CLI command `arena-auto-capture` that:
   - Calls the Node script
   - Waits for completion
   - Imports JSON into DB
6. Update README with automated workflow documentation

## Constraints
- Do NOT implement CAPTCHA solving or Turnstile bypass
- Do NOT use stealth evasion techniques that violate ToS
- MUST preserve honest documentation about limitations
- MUST work with the existing DB schema
- No TODO stubs in final code

## Acceptance Criteria
- [ ] `npm run capture -- --prompt "..."` opens browser, navigates, submits, captures
- [ ] Output JSON is structured and importable
- [ ] Python CLI integrates with existing DB
- [ ] README documents the automated workflow
- [ ] Tests pass
