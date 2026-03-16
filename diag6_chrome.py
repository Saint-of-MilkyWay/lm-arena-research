"""Diagnostic 6: Use REAL Chrome (not Playwright's Chromium) via channel='chrome'.

The hypothesis is that real Chrome is less likely to be fingerprinted by
Cloudflare Turnstile because it has a genuine browser profile, extensions API,
and standard Chrome CDP behavior that Turnstile expects.

This script:
1. Launches real Chrome via Playwright channel="chrome"
2. Navigates to arena.ai
3. Types the test prompt
4. Monitors for Turnstile Security Verification overlay
5. If Turnstile passes: submits prompt, handles consent, waits for responses
6. Captures detailed evidence at every step
"""

import time
import json
import sys
from pathlib import Path

PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? "
    "Analyze based on current 18A progress, cost structure, and competitive landscape."
)

SCREENSHOT_DIR = Path(".")


def screenshot(page, name: str):
    path = str(SCREENSHOT_DIR / f"d6_{name}.png")
    try:
        page.screenshot(path=path, full_page=False)
        print(f"  [screenshot] {path}")
    except Exception as e:
        print(f"  [screenshot FAILED] {e}")
    return path


def check_turnstile(page) -> dict:
    """Check if Turnstile Security Verification overlay is present and its state."""
    return page.evaluate("""() => {
        const result = {
            overlay_visible: false,
            overlay_text: '',
            cf_input_value_len: 0,
            turnstile_response: null,
            turnstile_widget_exists: false,
        };

        // Check for the Security Verification overlay
        const allText = document.body.innerText || '';
        if (allText.includes('Security Verification')) {
            result.overlay_visible = true;
            result.overlay_text = 'Security Verification detected';
        }

        // Check for cf-turnstile-response input
        const cfInput = document.querySelector('input[name="cf-turnstile-response"]');
        if (cfInput) {
            result.cf_input_value_len = (cfInput.value || '').length;
        }

        // Check for turnstile widget
        const widget = document.getElementById('cf-turnstile');
        if (widget) {
            result.turnstile_widget_exists = true;
        }

        // Try to get turnstile response
        try {
            if (typeof turnstile !== 'undefined' && turnstile.getResponse) {
                result.turnstile_response = turnstile.getResponse();
            }
        } catch (e) {}

        return result;
    }""")


def check_consent_dialog(page) -> dict:
    """Check if the Terms of Use consent dialog is present."""
    return page.evaluate("""() => {
        const result = {
            dialog_visible: false,
            agree_button_visible: false,
            agree_button_disabled: true,
        };

        const buttons = document.querySelectorAll('button');
        for (const btn of buttons) {
            if (btn.textContent.trim() === 'Agree') {
                result.agree_button_visible = btn.offsetParent !== null;
                result.agree_button_disabled = btn.disabled;
                result.dialog_visible = true;
            }
        }

        return result;
    }""")


def extract_responses(page) -> dict:
    """Extract response text from both panels using multiple strategies."""
    return page.evaluate("""() => {
        const result = {a: '', b: '', method: 'none', debug: ''};

        // Strategy 1: Find panels by "Assistant A" / "Assistant B" header text
        // then look for .prose or markdown content below
        const allElements = document.querySelectorAll('*');
        let panelA = null, panelB = null;

        for (const el of allElements) {
            const directText = Array.from(el.childNodes)
                .filter(n => n.nodeType === 3)
                .map(n => n.textContent.trim())
                .join('');
            const fullText = el.textContent.trim();

            if (directText === 'Assistant A' || fullText === 'Assistant A') {
                // Walk up to find a substantial container
                let container = el.parentElement;
                for (let i = 0; i < 5 && container; i++) {
                    const prose = container.querySelector('.prose, [class*="prose"], [class*="markdown"]');
                    if (prose && prose.textContent.trim().length > 20) {
                        panelA = prose;
                        break;
                    }
                    container = container.parentElement;
                }
            }
            if (directText === 'Assistant B' || fullText === 'Assistant B') {
                let container = el.parentElement;
                for (let i = 0; i < 5 && container; i++) {
                    const prose = container.querySelector('.prose, [class*="prose"], [class*="markdown"]');
                    if (prose && prose.textContent.trim().length > 20) {
                        panelB = prose;
                        break;
                    }
                    container = container.parentElement;
                }
            }
        }

        if (panelA && panelB) {
            result.a = panelA.textContent.trim();
            result.b = panelB.textContent.trim();
            result.method = 'header_walk';
            return result;
        }

        // Strategy 2: Find all .prose elements and use position (left=A, right=B)
        const proseEls = document.querySelectorAll('.prose, [class*="prose"]');
        const candidates = [];
        for (const el of proseEls) {
            const rect = el.getBoundingClientRect();
            const text = el.textContent.trim();
            if (text.length > 20 && rect.width > 100) {
                candidates.push({el, x: rect.x, text});
            }
        }
        candidates.sort((a, b) => a.x - b.x);

        if (candidates.length >= 2) {
            result.a = candidates[0].text;
            result.b = candidates[candidates.length - 1].text;
            result.method = 'position_sort';
            return result;
        }

        // Strategy 3: Use TreeWalker to find substantial text blocks
        const walker = document.createTreeWalker(
            document.body,
            NodeFilter.SHOW_TEXT,
            null,
            false
        );
        const textBlocks = [];
        let node;
        while (node = walker.nextNode()) {
            const text = node.textContent.trim();
            if (text.length > 50) {
                const rect = node.parentElement.getBoundingClientRect();
                textBlocks.push({text, x: rect.x, y: rect.y});
            }
        }

        result.debug = `Found ${candidates.length} prose, ${textBlocks.length} text blocks`;
        return result;
    }""")


def main():
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout
    except ImportError:
        print("ERROR: playwright not installed")
        return

    print("=" * 70)
    print("DIAG 6: Real Chrome via channel='chrome'")
    print("=" * 70)

    with sync_playwright() as pw:
        # Launch REAL Chrome, not Playwright's bundled Chromium
        print("\n[1] Launching real Chrome (channel='chrome', headed)...")
        try:
            browser = pw.chromium.launch(
                channel="chrome",
                headless=False,
                slow_mo=80,
                args=[
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
        except Exception as e:
            print(f"FAILED to launch Chrome: {e}")
            print("Falling back to default Chromium...")
            browser = pw.chromium.launch(
                headless=False,
                slow_mo=80,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )

        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            # Do NOT set a custom user agent — let Chrome use its real UA
        )
        page = context.new_page()

        # Remove webdriver flag
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)

        # -------------------------------------------------------------------
        # Step 1: Navigate to Arena
        # -------------------------------------------------------------------
        print("\n[2] Navigating to arena.ai...")
        page.goto("https://arena.ai", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        screenshot(page, "01_loaded")

        url_after_load = page.url
        print(f"  URL: {url_after_load}")
        ua = page.evaluate("() => navigator.userAgent")
        print(f"  User-Agent: {ua}")
        wd = page.evaluate("() => navigator.webdriver")
        print(f"  navigator.webdriver: {wd}")

        # Check for Turnstile BEFORE typing
        ts_before = check_turnstile(page)
        print(f"  Turnstile BEFORE typing: {json.dumps(ts_before)}")

        # -------------------------------------------------------------------
        # Step 2: Type the prompt
        # -------------------------------------------------------------------
        print("\n[3] Typing prompt...")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        page.wait_for_timeout(500)
        textarea.fill("")
        textarea.type(PROMPT, delay=25)
        page.wait_for_timeout(1000)
        screenshot(page, "02_typed")

        # Check Turnstile after typing
        ts_after_type = check_turnstile(page)
        print(f"  Turnstile AFTER typing: {json.dumps(ts_after_type)}")

        # -------------------------------------------------------------------
        # Step 3: Submit
        # -------------------------------------------------------------------
        print("\n[4] Clicking submit...")
        submit_btn = page.locator("button[type='submit']").first
        submit_btn.click()
        page.wait_for_timeout(3000)
        screenshot(page, "03_after_submit")

        url_after_submit = page.url
        print(f"  URL after submit: {url_after_submit}")

        # Check Turnstile after submit
        ts_after_submit = check_turnstile(page)
        print(f"  Turnstile AFTER submit: {json.dumps(ts_after_submit)}")

        # -------------------------------------------------------------------
        # Step 4: Handle Turnstile or Consent
        # -------------------------------------------------------------------
        if ts_after_submit.get("overlay_visible"):
            print("\n[!] TURNSTILE SECURITY VERIFICATION detected!")
            print("  Waiting up to 60s for it to resolve...")

            for i in range(12):  # 12 * 5s = 60s
                page.wait_for_timeout(5000)
                ts_check = check_turnstile(page)
                cf_len = ts_check.get("cf_input_value_len", 0)
                print(
                    f"  [{(i + 1) * 5}s] overlay={ts_check.get('overlay_visible')} cf_response_len={cf_len}"
                )
                screenshot(page, f"04_turnstile_{(i + 1) * 5}s")

                if cf_len > 0:
                    print("  TURNSTILE RESOLVED! Token received.")
                    break
                if not ts_check.get("overlay_visible"):
                    print("  Turnstile overlay gone (timeout or resolved).")
                    break
            else:
                print("  TURNSTILE NEVER RESOLVED after 60s.")

        # Check for consent dialog
        print("\n[5] Checking for consent dialog...")
        consent = check_consent_dialog(page)
        print(f"  Consent state: {json.dumps(consent)}")

        if consent.get("dialog_visible"):
            print("  Consent dialog found. Waiting for Agree to be enabled...")
            for i in range(12):
                page.wait_for_timeout(2500)
                consent = check_consent_dialog(page)
                print(
                    f"  [{(i + 1) * 2.5}s] agree_disabled={consent.get('agree_button_disabled')}"
                )
                if not consent.get("agree_button_disabled"):
                    print("  Agree is ENABLED! Clicking...")
                    agree_btn = page.locator(
                        "button:has-text('Agree'):not([disabled])"
                    ).first
                    agree_btn.click()
                    page.wait_for_timeout(2000)
                    screenshot(page, "05_after_agree")
                    break
            else:
                print("  Agree never became enabled. Trying Enter key...")
                page.keyboard.press("Enter")
                page.wait_for_timeout(2000)
                screenshot(page, "05_after_enter")

        # -------------------------------------------------------------------
        # Step 5: Check if we're on chat page
        # -------------------------------------------------------------------
        page.wait_for_timeout(3000)
        current_url = page.url
        print(f"\n[6] Current URL: {current_url}")
        screenshot(page, "06_chat_page")

        if "/c/" not in current_url:
            print("  NOT on chat page. Trying to submit again...")
            # Try submitting again — the prompt may have been lost
            try:
                textarea2 = page.locator(
                    "textarea[name='message'], textarea[placeholder*='Ask']"
                ).first
                if textarea2.is_visible():
                    val = textarea2.input_value()
                    if not val.strip():
                        textarea2.type(PROMPT, delay=25)
                    submit2 = page.locator("button[type='submit']").first
                    submit2.click()
                    page.wait_for_timeout(5000)

                    # Handle consent again if needed
                    consent2 = check_consent_dialog(page)
                    if consent2.get("dialog_visible") and not consent2.get(
                        "agree_button_disabled"
                    ):
                        page.locator(
                            "button:has-text('Agree'):not([disabled])"
                        ).first.click()
                        page.wait_for_timeout(2000)

                    current_url = page.url
                    print(f"  URL after retry: {current_url}")
            except Exception as e:
                print(f"  Retry failed: {e}")

        # -------------------------------------------------------------------
        # Step 6: Wait for responses
        # -------------------------------------------------------------------
        if "/c/" in current_url:
            print("\n[7] ON CHAT PAGE! Waiting for responses...")

            # Wait for "Searching..." to appear and then disappear
            try:
                page.locator("text=Searching").first.wait_for(
                    state="visible", timeout=10000
                )
                print("  Saw 'Searching...' — models are working")
            except Exception:
                print(
                    "  Didn't see 'Searching...', checking for response content directly"
                )

            # Monitor response content over time
            print("  Monitoring response panels for up to 120s...")
            deadline = time.time() + 120
            last_a_len = 0
            last_b_len = 0
            stable_count = 0

            while time.time() < deadline:
                page.wait_for_timeout(3000)

                responses = extract_responses(page)
                a_len = len(responses.get("a", ""))
                b_len = len(responses.get("b", ""))
                method = responses.get("method", "none")

                searching = page.evaluate("""() => {
                    return document.body.innerText.includes('Searching');
                }""")

                elapsed = int(time.time() - (deadline - 120))
                print(
                    f"  [{elapsed}s] A={a_len} B={b_len} method={method} searching={searching} stable={stable_count}/3"
                )

                if not searching and a_len > 50 and b_len > 50:
                    if a_len == last_a_len and b_len == last_b_len:
                        stable_count += 1
                        if stable_count >= 3:
                            print("  RESPONSES COMPLETE!")
                            break
                    else:
                        stable_count = 0

                last_a_len = a_len
                last_b_len = b_len

            # Final extraction
            page.wait_for_timeout(3000)
            final = extract_responses(page)
            screenshot(page, "07_final_responses")

            print(f"\n{'=' * 70}")
            print("FINAL RESULTS")
            print(f"{'=' * 70}")
            print(f"Method: {final.get('method')}")
            print(f"Response A ({len(final.get('a', ''))} chars):")
            a_text = final.get("a", "")
            print(f"  {a_text[:500]}{'...' if len(a_text) > 500 else ''}")
            print(f"\nResponse B ({len(final.get('b', ''))} chars):")
            b_text = final.get("b", "")
            print(f"  {b_text[:500]}{'...' if len(b_text) > 500 else ''}")

            # Save full results to JSON
            result_data = {
                "url": current_url,
                "prompt": PROMPT,
                "response_a": a_text,
                "response_b": b_text,
                "response_a_len": len(a_text),
                "response_b_len": len(b_text),
                "method": final.get("method"),
                "debug": final.get("debug", ""),
                "success": len(a_text) > 50 and len(b_text) > 50,
            }
            with open("d6_results.json", "w") as f:
                json.dump(result_data, f, indent=2)
            print(f"\nResults saved to d6_results.json")

            if result_data["success"]:
                print("\n*** SUCCESS: Got substantial responses from both models! ***")
            else:
                print("\n*** PARTIAL: Responses too short or extraction failed ***")

        else:
            print("\n[FAILED] Never reached chat page.")
            print(f"  Final URL: {current_url}")
            screenshot(page, "07_failed")

            # Dump page state for debugging
            page_text = page.evaluate(
                "() => document.body.innerText.substring(0, 3000)"
            )
            print(f"  Page text (first 3000 chars): {page_text[:1000]}")

        browser.close()

    print("\nDONE.")


if __name__ == "__main__":
    main()
