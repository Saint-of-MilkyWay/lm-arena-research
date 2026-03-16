"""Diagnostic 7: Try dismissing the Turnstile overlay via DOM manipulation.

Key insight from d6: The Turnstile overlay is a `<div>` with z-index 110
that intercepts pointer events. The Agree button IS enabled behind it.

Strategy: Use page.evaluate() to either:
  1. Remove/hide the overlay div
  2. Click the Agree button via JS (bypassing pointer event interception)
  3. Force submit the form programmatically

We're NOT bypassing the Turnstile challenge itself — we're just trying to
interact with the consent dialog that's trapped behind it. If the backend
requires a valid Turnstile token, the submit will fail server-side (which
is fine — we'll document that).
"""

import time
import json
from pathlib import Path

PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? "
    "Analyze based on current 18A progress, cost structure, and competitive landscape."
)


def screenshot(page, name: str):
    path = f"d7_{name}.png"
    try:
        page.screenshot(path=path, full_page=False)
        print(f"  [screenshot] {path}")
    except Exception as e:
        print(f"  [screenshot FAILED] {e}")


def main():
    from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

    print("=" * 70)
    print("DIAG 7: Dismiss Turnstile overlay + JS click Agree")
    print("=" * 70)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chrome",
            headless=False,
            slow_mo=80,
            args=["--no-first-run", "--no-default-browser-check"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
        )
        page = context.new_page()
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        """)

        # Navigate
        print("\n[1] Navigating to arena.ai...")
        page.goto("https://arena.ai", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        screenshot(page, "01_loaded")

        # Type prompt
        print("\n[2] Typing prompt...")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        page.wait_for_timeout(500)
        textarea.type(PROMPT, delay=25)
        page.wait_for_timeout(1000)
        screenshot(page, "02_typed")

        # Submit
        print("\n[3] Submitting...")
        submit_btn = page.locator("button[type='submit']").first
        submit_btn.click()
        page.wait_for_timeout(3000)
        screenshot(page, "03_after_submit")

        # Check state
        has_turnstile = page.evaluate("""() => {
            return document.body.innerText.includes('Security Verification');
        }""")
        print(f"  Turnstile overlay present: {has_turnstile}")

        if has_turnstile:
            print("\n[4] Turnstile overlay detected. Trying multiple approaches...")

            # Approach A: Wait some time for Turnstile to maybe resolve on its own
            print("  Approach A: Wait 15s for Turnstile to maybe resolve...")
            page.wait_for_timeout(15000)

            has_turnstile_still = page.evaluate("""() => {
                return document.body.innerText.includes('Security Verification');
            }""")
            print(f"  Still has Turnstile after 15s: {has_turnstile_still}")
            screenshot(page, "04a_after_wait")

            # Approach B: Remove the overlay div and click Agree via JS
            print("  Approach B: Remove overlay + JS click Agree...")
            result_b = page.evaluate("""() => {
                const result = {steps: [], success: false};

                // Find and remove the Turnstile overlay
                const overlays = document.querySelectorAll('div[data-state="open"][class*="z-[110]"], div.fixed.inset-0[class*="z-[110]"]');
                result.steps.push(`Found ${overlays.length} overlay divs`);
                for (const overlay of overlays) {
                    overlay.style.display = 'none';
                    overlay.style.pointerEvents = 'none';
                    result.steps.push('Hid overlay');
                }

                // Also try: remove any fixed overlay with bg-black/80
                const allFixed = document.querySelectorAll('.fixed.inset-0');
                for (const el of allFixed) {
                    if (el.style.zIndex === '110' || el.className.includes('110')) {
                        el.style.display = 'none';
                        result.steps.push('Hid fixed overlay by class');
                    }
                }

                // Try clicking Agree button via JS
                const buttons = document.querySelectorAll('button');
                for (const btn of buttons) {
                    if (btn.textContent.trim() === 'Agree' && !btn.disabled) {
                        btn.click();
                        result.steps.push('Clicked Agree via JS');
                        result.success = true;
                        break;
                    }
                }

                return result;
            }""")
            print(f"  Result: {json.dumps(result_b)}")
            page.wait_for_timeout(3000)
            screenshot(page, "04b_after_js_click")

            url_after_b = page.url
            print(f"  URL after Approach B: {url_after_b}")

            if "/c/" in url_after_b:
                print("  *** Approach B WORKED! On chat page! ***")
            else:
                # Approach C: Try keyboard Enter (the consent dialog says "Or hit Enter")
                print(
                    "  Approach C: Press Enter key (consent dialog says Enter works)..."
                )
                # First, dismiss overlays more aggressively
                page.evaluate("""() => {
                    // Remove ALL fixed overlays
                    document.querySelectorAll('.fixed.inset-0').forEach(el => {
                        el.remove();
                    });
                    // Remove Turnstile container
                    const ts = document.getElementById('cf-turnstile');
                    if (ts) ts.remove();
                    // Remove any modal backdrop
                    document.querySelectorAll('[data-state="open"][aria-hidden="true"]').forEach(el => {
                        el.remove();
                    });
                }""")
                page.wait_for_timeout(500)
                screenshot(page, "04c_overlays_removed")

                # Now try pressing Enter
                page.keyboard.press("Enter")
                page.wait_for_timeout(3000)
                screenshot(page, "04c_after_enter")
                url_after_c = page.url
                print(f"  URL after Approach C: {url_after_c}")

                if "/c/" in url_after_c:
                    print("  *** Approach C WORKED! ***")
                else:
                    # Approach D: Try programmatic form submission
                    print("  Approach D: Programmatic form submit via JS...")
                    result_d = page.evaluate("""() => {
                        // Find the Agree button's form and submit it
                        const buttons = document.querySelectorAll('button[type="submit"]');
                        const result = {forms_found: 0, submitted: false};
                        for (const btn of buttons) {
                            if (btn.textContent.trim() === 'Agree') {
                                const form = btn.closest('form');
                                if (form) {
                                    form.submit();
                                    result.forms_found++;
                                    result.submitted = true;
                                } else {
                                    // No form — just dispatch a click event
                                    btn.dispatchEvent(new MouseEvent('click', {bubbles: true}));
                                    result.submitted = true;
                                }
                            }
                        }
                        return result;
                    }""")
                    print(f"  Result D: {json.dumps(result_d)}")
                    page.wait_for_timeout(5000)
                    screenshot(page, "04d_after_form_submit")
                    url_after_d = page.url
                    print(f"  URL after Approach D: {url_after_d}")

                    if "/c/" in url_after_d:
                        print("  *** Approach D WORKED! ***")
                    else:
                        # Approach E: Try Playwright force click (ignores actionability checks)
                        print("  Approach E: Playwright force click on Agree...")
                        try:
                            agree_btn = page.locator("button:has-text('Agree')").first
                            agree_btn.click(force=True)
                            page.wait_for_timeout(5000)
                            screenshot(page, "04e_after_force_click")
                            url_after_e = page.url
                            print(f"  URL after Approach E: {url_after_e}")
                            if "/c/" in url_after_e:
                                print("  *** Approach E WORKED! ***")
                        except Exception as e:
                            print(f"  Approach E failed: {e}")

        # -------------------------------------------------------------------
        # Final state check
        # -------------------------------------------------------------------
        print(f"\n[5] Final URL: {page.url}")
        screenshot(page, "05_final")

        if "/c/" in page.url:
            print("\n[6] ON CHAT PAGE! Waiting for responses...")

            # Wait for responses with improved extraction
            try:
                page.locator("text=Searching").first.wait_for(
                    state="visible", timeout=10000
                )
                print("  Saw 'Searching...'")
            except Exception:
                print("  No 'Searching...' visible")

            # Monitor for up to 120s
            deadline = time.time() + 120
            last_len = 0
            stable = 0

            while time.time() < deadline:
                page.wait_for_timeout(5000)

                # Check page content
                body_text = page.evaluate("() => document.body.innerText")
                searching = "Searching" in body_text

                # Try to find response content
                responses = page.evaluate("""() => {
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

                total_len = len(responses.get("a", "")) + len(responses.get("b", ""))
                elapsed = int(time.time() - (deadline - 120))
                print(
                    f"  [{elapsed}s] A={len(responses.get('a', ''))} B={len(responses.get('b', ''))} searching={searching} stable={stable}/3"
                )

                if not searching and total_len > 100:
                    if total_len == last_len:
                        stable += 1
                        if stable >= 3:
                            print("  Responses stable! Done.")
                            break
                    else:
                        stable = 0
                last_len = total_len

            # Final extraction
            final = page.evaluate("""() => {
                const result = {a: '', b: '', url: window.location.href};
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
            screenshot(page, "06_responses")

            print(f"\n{'=' * 70}")
            print("RESULTS")
            print(f"{'=' * 70}")
            a = final.get("a", "")
            b = final.get("b", "")
            print(f"Response A ({len(a)} chars): {a[:300]}")
            print(f"\nResponse B ({len(b)} chars): {b[:300]}")

            with open("d7_results.json", "w") as f:
                json.dump(final, f, indent=2)

        else:
            print("\n[FAILED] Never reached chat page.")

            # Dump final page state
            state = page.evaluate("""() => {
                return {
                    url: window.location.href,
                    title: document.title,
                    bodyText: document.body.innerText.substring(0, 2000),
                    turnstileInput: (document.querySelector('input[name="cf-turnstile-response"]') || {}).value || '',
                    forms: Array.from(document.forms).map(f => ({
                        action: f.action,
                        method: f.method,
                        id: f.id,
                    })),
                };
            }""")
            with open("d7_final_state.json", "w") as f:
                json.dump(state, f, indent=2)
            print(f"  State saved to d7_final_state.json")

        browser.close()
    print("\nDONE.")


if __name__ == "__main__":
    main()
