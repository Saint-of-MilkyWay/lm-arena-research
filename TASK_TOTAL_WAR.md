TOTAL WAR: Solve the Hands and Eyes problem on LM Arena.

Previous findings:
- Cloudflare Turnstile (overlay z-index 110) blocks Playwright interaction.
- Detected via navigator.webdriver, PAT attestation, etc.

New intelligence:
1. Crawlee (https://github.com/apify/crawlee)
   - Specifically built for stealth and flying under the radar.
   - Built-in anti-fingerprinting and human-like headers.
2. LMArenaBridge (https://github.com/CloudWaddie/LMArenaBridge)
   - Uses `arena-auth-prod-v1` cookie extraction.
   - Mentioned "Camoufox" and "Chrome fetch fallback".
   - Uses a userscript proxy for reCAPTCHA flows.

Goal:
Combine these strategies to achieve real hands/eyes on LM Arena.

Task:
1. Evaluate Crawlee with Playwright in stealth mode.
2. Implement a "Camoufox" or similar stealth browser configuration.
3. If autonomous interaction remains blocked by Turnstile, implement a "Turnstile-Passed Persistent Session" strategy:
   - Provide a way to launch a browser, let the user manually pass the Cloudflare gate once.
   - Save that session state (cookies/localstorage/persistent profile).
   - Use that authenticated session for subsequent automated prompts.
4. Test with the Intel Foundry prompt: "Will Intel Foundry achieve breakeven by 2027? Analyze based on current 18A progress, cost structure, and competitive landscape."
5. Extract the real Model A and Model B responses.
6. Record them in the research engine.

Requirements:
- Install Crawlee or other required tools locally in this repo.
- Produce a runnable script `total_war_arena.js` or `total_war_arena.py`.
- No mocks. Real live data only.
- Be all out. Eliminate restrictions on how we achieve this.

When finished:
1. Run the test.
2. Print DONE with proof of capture.
3. Run: openclaw system event --text "Done: OpenCode solved LM Arena hands/eyes via Total War strategy" --mode now
