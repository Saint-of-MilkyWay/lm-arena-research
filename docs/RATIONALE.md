# Design Rationale

## Purpose

This repository is an **offline-first research orchestration tool** for testing
hypotheses about LLM behavior. The center of gravity is the local compare /
refine loop, with LM Arena capture acting as an input surface rather than the
entire product.

The project is explicitly scoped for **research assistance**, not leaderboard
gaming, anti-bot evasion, or vote automation.

## Current product stance

The codebase now has three practical modes:

1. **Core local workflow** — fully supported and works without external APIs.
2. **Supervised Arena capture** — supported, human-in-the-loop, honest default.
3. **Automated Arena capture experiments** — present in the repo, but still
   constrained by Cloudflare / Turnstile and should be described as
   experimental.

That split drives most architectural and documentation decisions.

## Architectural rationale

### Layer 1: Interaction surfaces

Layer 1 is intentionally thin. It should gather or import model outputs without
owning the research logic.

- **Manual entry** via CLI keeps the simplest path dependency-free.
- **File import** supports reproducible experiments from saved `.txt` / `.md`
  outputs.
- **Supervised Arena capture** gives the project a practical LM Arena workflow
  without making dishonest claims about browser autonomy.
- **Experimental browser / Crawlee paths** are kept as sidecars so they do not
  destabilize the local core.

This separation means new ingestion channels can be added without changing the
storage model or comparison logic.

### Layer 2: Storage / session memory

SQLite is the right default because the project is local, iterative, and small
enough that plain SQL stays readable.

- Zero external services required
- Easy test setup and teardown
- Natural fit for linked entities: sessions, hypotheses, prompts, responses,
  comparisons, refinements
- Good enough durability for local research traces

The schema stores the full evidence chain from prompt creation through export,
which keeps the workflow auditable.

### Layer 3: Compare / refine loop

The research engine is the most durable part of the repo, so it is designed to
work even when Arena automation is unavailable.

- **Heuristic comparison** is always available and deterministic.
- **Optional API judging** is additive rather than required.
- **Refinement** turns comparison output into next-step hypotheses.
- **Export** turns the DB state into a portable Markdown artifact.

This makes the repo useful even if every live Arena integration is temporarily
blocked.

## Key design decisions

### Why offline-first?

Because the main failure mode in this problem space is external dependency
fragility: API availability, model access, LM Arena UI changes, and bot
defenses. The repo should still provide value when none of those are reliable.

### Why `argparse`?

The CLI surface is broad but operationally simple. `argparse` keeps the package
lightweight and consistent with the dependency-minimal philosophy.

### Why dataclasses + raw SQL instead of an ORM?

- Small schema
- Easy debugging
- Minimal magic
- Better fit for a local research utility than a long-lived web service

### Why keep heuristic judging?

It is the only judge that is always available. The scores are imperfect, but
they provide a stable baseline and allow tests and demos to run in any local
environment.

### Why keep browser automation code if it is blocked?

Because the experiments still provide:

- evidence of real-world blockers,
- a place to continue supervised testing,
- a bridge for future recovery if Arena access becomes more stable,
- an honest record separating what is implemented from what is proven.

## Honest constraints

The repo intentionally avoids:

- CAPTCHA or Turnstile solving
- stealth evasion or deceptive anti-bot techniques
- automated voting or leaderboard manipulation
- pretending experimental capture is equivalent to supported capture

Those are policy and product constraints, not missing features.

## Current limitations

- **Autonomous browser capture is not reliable.** The Python Playwright path
  and Node/Crawlee path both document Cloudflare / Turnstile friction.
- **Heuristic comparison is shallow by design.** It measures surface-level
  proxies, not factual correctness.
- **Arena session tracking is in-memory.** Persistent evidence lives in the DB,
  but active session state is process-local.

## Why the current workflow still makes sense

Even with browser blockers, the repo remains coherent because the supported path
is still end-to-end:

1. create a session,
2. add a hypothesis,
3. collect responses manually, from files, or from supervised Arena capture,
4. compare,
5. refine,
6. export.

The browser experiments are important, but they are not the only reason the
project exists.
