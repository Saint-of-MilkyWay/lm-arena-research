Implement the missing Layer 1 LM Arena interaction/capture adapter on top of the existing lm_arena_research project.

Current state:
- The backend research engine exists and tests pass
- Missing piece: live LM Arena interaction / capture adapter

Goal:
Add a practical Layer 1 implementation that lets OpenClaw operate LM Arena enough to:
1. submit a prompt
2. capture visible outputs from the Arena page
3. store them in the existing engine
4. continue toward a loopable workflow

Hard constraints:
- Do NOT implement anti-bot bypassing, CAPTCHA bypassing, stealth techniques, or vote manipulation
- Do NOT claim unsupported built-in browser tools exist if they do not
- Keep the implementation honest about fragility and partial support
- If fully live control is not achievable in this environment, implement the strongest practical adapter/scaffold possible and make that explicit

What to build:
1. Extend Layer 1 in the repo with a real LM Arena adapter module
2. Add CLI commands related to Arena capture, such as examples like:
   - arena-start-session / arena-open / arena-capture / arena-submit-prompt (adapt names as appropriate)
3. If browser automation is available through practical means in this environment, use it
4. If not fully available, implement a supervised workflow that still improves materially over pure manual paste:
   - structured capture format
   - import helpers for saved page text / copied blocks
   - session linking
   - explicit status/errors
5. Wire captured responses into existing DB/session/prompt/response flow
6. Update README with exact capabilities and limitations
7. Add tests where practical

Important:
- I care more about an honest, usable implementation than fake completeness
- If you can only implement a supervised capture adapter and command surface, do that well
- Preserve future extensibility for fuller browser-driven control later

When completely finished:
1. Run tests
2. Print DONE summary with what is truly implemented vs stubbed
3. Run: openclaw system event --text "Done: OpenCode implemented Layer 1 LM Arena capture adapter" --mode now
