Priority reset: the only thing that matters now is real browser operation of LM Arena.

User feedback is clear:
- Without real hands-and-eyes browser operation on LM Arena, this project is effectively a failure.
- Stop optimizing backend/docs unless required to support real operation.

Your task:
1. Focus exclusively on implementing and testing real browser operation against the live LM Arena site.
2. Use the existing project only as needed to support this.
3. You must genuinely test against the live site, not mocks.
4. Only claim success if you actually achieve these on the live site:
   - open LM Arena
   - submit a prompt
   - read/capture the model outputs from the page
   - persist them into the engine
5. If you cannot complete one of those steps, identify the exact real blocker (e.g. CAPTCHA, Cloudflare challenge, DOM issue, login wall, anti-bot block) and produce concrete evidence/logs/code.
6. Be tough and iterative. Try multiple practical approaches, but do NOT do anti-bot bypass, CAPTCHA solving, stealth evasion, vote manipulation, or anything deceptive.
7. If fully autonomous operation is impossible in this environment, then implement the strongest genuinely tested supervised browser workflow possible and prove it works.
8. Keep docs accurate: separate "actually works" from "planned".

Suggested implementation directions:
- Try Playwright or other practical browser automation available on host.
- Test whether a headed browser session is more viable than headless.
- Try user-supervised capture flows if autonomous DOM control fails.
- Wire whatever actually works into the existing CLI/project.

Test prompt to use on LM Arena if you get that far:
"Will Intel Foundry achieve breakeven by 2027? Analyze based on current 18A progress, cost structure, and competitive landscape."

Success bar:
- Real LM Arena page interaction, not mocks
- Real captured output stored into project
- Clear proof in repo/logs

When finished:
1. Run relevant tests
2. Leave evidence files/logs in repo
3. Print DONE with: what genuinely works / what fails / exact blocker if any
4. Run: openclaw system event --text "Done: OpenCode tested real LM Arena browser operation" --mode now
