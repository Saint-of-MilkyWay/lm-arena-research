PHASE 1 REBOOT: Robust Authentication Capture

Previous attempt failed to capture 'arena-auth-prod-v1' because it was only looking in cookies.

Task:
1. Update `total_war_arena.py` to be more robust in finding the auth token.
2. In `phase1_authenticate`, check BOTH cookies and `localStorage`.
   - Common localStorage keys: `sb-lxzmxujz-auth-token`, `supabase.auth.token`, etc.
   - Look for any key containing "auth-token".
3. Add a check for the `Authorization` header in network requests (using `page.on('request', ...)`).
4. Improve the user instructions in the CLI output:
   - "Pass Turnstile"
   - "Wait for chat to load"
   - "IMPORTANT: Send a test message (e.g., 'hello') to ensure the auth token is generated and sent."
5. If only `cf_clearance` is found but no auth token, print a specific warning asking the user to send a message.
6. Once the script is updated, run `python3 total_war_arena.py auth`.

When cookies and auth token are both captured and saved to `total_war_session.json`, report success.
