# Gap Analysis Fix Design

## Rationality
The repo already has a solid research-engine core, but its core local workflow is broken by a judge-selection bug and its Crawlee/browser story is fragmented. This module exists to restore the documented offline-first behavior, tighten the supported CLI surface, and make supervised browser/Crawlee integration more coherent for future Windows/VMware use.

## Architecture
- Input: existing Python CLI, comparison engine, browser/Crawlee artifacts, test suite.
- Output: fixed local-first compare flow, clearer browser/capture behavior, improved docs/tests for supported workflows.
- Dependencies: Python test suite, existing `lm_arena_research` package, optional Node/Crawlee sidecar.

## Design Summary
- Preserve the three-layer architecture.
- `compare.py` must only use API judging when credentials/config are actually available; otherwise it must use heuristics.
- CLI should expose an honest supported default and avoid implying full browser automation works when it is known to be blocked.
- Keep Crawlee artifacts as supervised/experimental unless a clean DB import path is added.
- Favor minimal, high-confidence edits that make the documented workflow true again.

## Implementation Plan
1. Fix judge availability detection and add/adjust tests so local compare works without API keys.
2. Review CLI/browser wording and behavior to make unsupported/experimental paths explicit.
3. Add a small integration bridge or documentation note for Crawlee outputs if practical without expanding scope too much.
4. Run tests and summarize exact changes.

## Constraints
- Do not implement CAPTCHA bypass, stealth, or vote manipulation.
- Must preserve manual/supervised workflow honesty.
- Must keep the project usable without API keys.
- No TODO stubs in final code.
