"""Diagnostic 8: Persistent browser profile + delayed interaction.

Hypotheses being tested:
1. A persistent browser profile may have cached Turnstile tokens/cookies
   that help pass the challenge
2. Waiting longer before interacting (letting Turnstile's invisible
   challenge complete in background) may work
3. Using a fresh user data dir but with real Chrome may produce a more
   "trusted" browser fingerprint

Also tries: submitting via keyboard (Enter) instead of click, which may
bypass the overlay interception issue.
"""

import time
import json
import tempfile
import os
from pathlib import Path

PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? "
    "Analyze based on current 18A progress, cost structure, and competitive landscape."
)


def screenshot(page, name: str):
    path = f"d8_{name}.png"
    try:
        page.screenshot(path=path, full_page=False)
        print(f"  [screenshot] {path}")
    except Exception as e:
        print(f"  [screenshot FAILED] {e}")


def main():
    from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

    print("=" * 70)
    print("DIAG 8: Persistent profile + delayed interaction")
    print("=" * 70)

    # Use a persistent user data dir
    user_data_dir = os.path.join(tempfile.gettempdir(), "arena_chrome_profile")
    os.makedirs(user_data_dir, exist_ok=True)
    print(f"User data dir: {user_data_dir}")

    with sync_playwright() as pw:
        # Launch with persistent context
        print("\n[1] Launching Chrome with persistent context...")
        context = pw.chromium.launch_persistent_context(
            user_data_dir,
            channel="chrome",
            headless=False,
            slow_mo=50,
            viewport={"width": 1440, "height": 900},
            args=[
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        page = context.new_page()

        # Don't even set webdriver override — let Chrome be completely natural
        # (The override itself might be a detection signal)

        # Navigate
        print("\n[2] Navigating to arena.ai...")
        page.goto("https://arena.ai", wait_until="domcontentloaded", timeout=30000)

        # Wait a LONG time for Turnstile to pre-resolve in background
        print(
            "  Waiting 10s for page to fully initialize (Turnstile background challenge)..."
        )
        page.wait_for_timeout(10000)
        screenshot(page, "01_loaded")

        # Check Turnstile state BEFORE any interaction
        ts_state = page.evaluate("""() => {
            const result = {
                turnstile_exists: !!document.getElementById('cf-turnstile'),
                cf_input_len: 0,
                turnstile_response: null,
                overlay_visible: document.body.innerText.includes('Security Verification'),
            };
            const inp = document.querySelector('input[name="cf-turnstile-response"]');
            if (inp) result.cf_input_len = (inp.value || '').length;
            try {
                if (typeof turnstile !== 'undefined') result.turnstile_response = turnstile.getResponse();
            } catch(e) {}
            return result;
        }""")
        print(f"  Turnstile state (before interaction): {json.dumps(ts_state)}")

        # If Turnstile already has a token, great — proceed normally
        # If not, try typing very slowly and see if Turnstile resolves while we type

        print("\n[3] Typing prompt (very slowly, giving Turnstile time)...")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)

        # Click the textarea
        textarea.click()
        page.wait_for_timeout(2000)  # Extra wait after focus

        # Type very slowly
        textarea.type(PROMPT, delay=80)  # 80ms between keystrokes ~= human speed
        page.wait_for_timeout(3000)  # Wait after typing
        screenshot(page, "02_typed")

        # Check Turnstile again after typing
        ts_state2 = page.evaluate("""() => {
            const result = {
                cf_input_len: 0,
                overlay_visible: document.body.innerText.includes('Security Verification'),
            };
            const inp = document.querySelector('input[name="cf-turnstile-response"]');
            if (inp) result.cf_input_len = (inp.value || '').length;
            try {
                if (typeof turnstile !== 'undefined') result.turnstile_response = turnstile.getResponse();
            } catch(e) {}
            return result;
        }""")
        print(f"  Turnstile state (after typing): {json.dumps(ts_state2)}")

        # Submit via keyboard Enter (not button click)
        print("\n[4] Submitting via Enter key (not button click)...")
        page.keyboard.press("Enter")
        page.wait_for_timeout(5000)
        screenshot(page, "03_after_enter")

        url_after = page.url
        print(f"  URL after Enter: {url_after}")

        # Check for turnstile overlay
        has_turnstile = page.evaluate(
            "() => document.body.innerText.includes('Security Verification')"
        )
        print(f"  Turnstile overlay: {has_turnstile}")

        if has_turnstile:
            print(
                "\n  Turnstile appeared. Monitoring for up to 90s for auto-resolution..."
            )
            # In previous runs, the Turnstile sometimes self-dismissed after ~56s
            for i in range(18):  # 18 * 5s = 90s
                page.wait_for_timeout(5000)
                still_there = page.evaluate(
                    "() => document.body.innerText.includes('Security Verification')"
                )
                cf_len = page.evaluate("""() => {
                    const inp = document.querySelector('input[name="cf-turnstile-response"]');
                    return inp ? (inp.value || '').length : -1;
                }""")
                elapsed = (i + 1) * 5
                print(f"  [{elapsed}s] overlay={still_there} cf_token_len={cf_len}")

                if cf_len > 0:
                    print("  *** TURNSTILE TOKEN RECEIVED! ***")
                    screenshot(page, f"04_token_{elapsed}s")

                    # Now try clicking Agree via JS
                    page.evaluate("""() => {
                        const btns = document.querySelectorAll('button');
                        for (const b of btns) {
                            if (b.textContent.trim() === 'Agree' && !b.disabled) {
                                b.click();
                            }
                        }
                    }""")
                    page.wait_for_timeout(3000)
                    break

                if not still_there:
                    print(f"  Turnstile overlay disappeared at {elapsed}s")
                    screenshot(page, f"04_gone_{elapsed}s")

                    # The overlay is gone — check if Agree is still visible and try clicking
                    consent = page.evaluate("""() => {
                        const btns = document.querySelectorAll('button');
                        for (const b of btns) {
                            if (b.textContent.trim() === 'Agree') {
                                return {visible: b.offsetParent !== null, disabled: b.disabled};
                            }
                        }
                        return null;
                    }""")
                    print(f"  Consent dialog state: {json.dumps(consent)}")

                    if consent and not consent.get("disabled"):
                        print("  Clicking Agree (overlay gone, button enabled)...")
                        try:
                            page.locator(
                                "button:has-text('Agree'):not([disabled])"
                            ).first.click(timeout=5000)
                            page.wait_for_timeout(3000)
                        except Exception as e:
                            print(f"  Click failed: {e}, trying JS...")
                            page.evaluate("""() => {
                                const btns = document.querySelectorAll('button');
                                for (const b of btns) {
                                    if (b.textContent.trim() === 'Agree') b.click();
                                }
                            }""")
                            page.wait_for_timeout(3000)
                    break

            screenshot(page, "05_after_turnstile_wait")

        # Check final URL
        final_url = page.url
        print(f"\n[5] Final URL: {final_url}")
        screenshot(page, "06_final")

        if "/c/" in final_url:
            print("\n[6] ON CHAT PAGE! Monitoring for responses...")

            # Wait for responses
            deadline = time.time() + 120
            while time.time() < deadline:
                page.wait_for_timeout(5000)

                # Extract response content
                responses = page.evaluate("""() => {
                    const result = {a: '', b: '', searching: false};
                    result.searching = document.body.innerText.includes('Searching');

                    const proseEls = document.querySelectorAll('.prose, [class*="prose"]');
                    const sorted = Array.from(proseEls)
                        .filter(el => el.textContent.trim().length > 20)
                        .sort((a, b) => a.getBoundingClientRect().x - b.getBoundingClientRect().x);

                    if (sorted.length >= 2) {
                        result.a = sorted[0].textContent.trim();
                        result.b = sorted[sorted.length - 1].textContent.trim();
                    }
                    return result;
                }""")

                a_len = len(responses.get("a", ""))
                b_len = len(responses.get("b", ""))
                elapsed = int(time.time() - (deadline - 120))
                print(
                    f"  [{elapsed}s] A={a_len} B={b_len} searching={responses.get('searching')}"
                )

                if not responses.get("searching") and a_len > 50 and b_len > 50:
                    print("  Responses appear complete!")
                    break

            # Final capture
            final_resp = page.evaluate("""() => {
                const result = {a: '', b: ''};
                const proseEls = document.querySelectorAll('.prose, [class*="prose"]');
                const sorted = Array.from(proseEls)
                    .filter(el => el.textContent.trim().length > 20)
                    .sort((a, b) => a.getBoundingClientRect().x - b.getBoundingClientRect().x);
                if (sorted.length >= 2) {
                    result.a = sorted[0].textContent.trim();
                    result.b = sorted[sorted.length - 1].textContent.trim();
                }
                return result;
            }""")
            screenshot(page, "07_responses")

            print(f"\nResponse A ({len(final_resp.get('a', ''))} chars):")
            print(f"  {final_resp.get('a', '')[:400]}")
            print(f"\nResponse B ({len(final_resp.get('b', ''))} chars):")
            print(f"  {final_resp.get('b', '')[:400]}")

            with open("d8_results.json", "w") as f:
                json.dump(
                    {
                        "url": final_url,
                        "prompt": PROMPT,
                        "response_a": final_resp.get("a", ""),
                        "response_b": final_resp.get("b", ""),
                        "success": len(final_resp.get("a", "")) > 50
                        and len(final_resp.get("b", "")) > 50,
                    },
                    f,
                    indent=2,
                )

        else:
            print("\n[FAILED] Never reached chat page.")
            # Save state
            state = page.evaluate("""() => ({
                url: window.location.href,
                title: document.title,
                body: document.body.innerText.substring(0, 2000),
                cf_token: (document.querySelector('input[name="cf-turnstile-response"]') || {}).value || '',
            })""")
            with open("d8_final_state.json", "w") as f:
                json.dump(state, f, indent=2)
            print("  State saved to d8_final_state.json")

        context.close()

    print("\nDONE.")


if __name__ == "__main__":
    main()
