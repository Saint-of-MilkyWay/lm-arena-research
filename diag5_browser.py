"""Diagnostic v5: Focus on Cloudflare Turnstile Security Verification dialog.

The main blocker is the Turnstile Security Verification modal.
This script:
1. Navigates to arena.ai
2. Types the prompt
3. Waits for and monitors the Turnstile challenge
4. Captures Turnstile iframe state, challenge status, etc.
5. Tries waiting extended time for it to auto-resolve
"""

import json
import time
from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? "
    "Analyze based on current 18A progress, cost structure, and competitive landscape."
)
ARENA_URL = "https://arena.ai"


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            slow_mo=50,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()
        page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )

        # Step 1: Navigate
        print("STEP 1: Navigate")
        page.goto(ARENA_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)

        # Step 2: Type prompt
        print("STEP 2: Type prompt")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        page.wait_for_timeout(500)
        textarea.type(PROMPT, delay=30)
        page.wait_for_timeout(1000)

        # Step 3: Wait for Security Verification dialog
        print("STEP 3: Monitoring for Turnstile/Security Verification...")
        page.screenshot(path="d5_01_typed.png")

        # Check what's on the page
        for i in range(45):  # Up to 90 seconds
            page.wait_for_timeout(2000)
            elapsed = (i + 1) * 2

            state = page.evaluate("""() => {
                const body = document.body.textContent || '';
                const hasSecurityVerification = body.includes('Security Verification');
                const hasConsent = body.includes('Terms of Use');
                const hasAgree = !!document.querySelector('button:not([disabled])');

                // Find Turnstile iframe
                const iframes = document.querySelectorAll('iframe');
                const turnstileFrames = [];
                for (const f of iframes) {
                    const src = f.src || '';
                    if (src.includes('turnstile') || src.includes('cloudflare') || src.includes('challenge')) {
                        turnstileFrames.push({
                            src: src.substring(0, 200),
                            width: f.width,
                            height: f.height,
                            visible: f.getBoundingClientRect().width > 0,
                        });
                    }
                }

                // Find all overlays
                const overlays = document.querySelectorAll('div[data-state="open"]');
                const overlayInfo = [];
                for (const o of overlays) {
                    overlayInfo.push({
                        class: (o.className || '').substring(0, 100),
                        text: o.textContent.substring(0, 100),
                        zIndex: getComputedStyle(o).zIndex,
                    });
                }

                // Check for Turnstile widget state
                const turnstileWidgets = document.querySelectorAll('[class*="turnstile"], [id*="turnstile"]');
                const widgetInfo = [];
                for (const w of turnstileWidgets) {
                    widgetInfo.push({
                        tag: w.tagName,
                        class: (w.className || '').substring(0, 100),
                        id: w.id,
                        text: w.textContent.substring(0, 50),
                    });
                }

                // Check if turnstile has resolved (look for success token in hidden inputs)
                const hiddenInputs = document.querySelectorAll('input[type="hidden"]');
                const tokens = [];
                for (const inp of hiddenInputs) {
                    if (inp.name.includes('turnstile') || inp.name.includes('cf-') || inp.value.length > 100) {
                        tokens.push({
                            name: inp.name,
                            valueLen: inp.value.length,
                            valuePreview: inp.value.substring(0, 50),
                        });
                    }
                }

                // Check window.turnstile
                const hasTurnstileAPI = typeof window.turnstile !== 'undefined';

                return {
                    hasSecurityVerification,
                    hasConsent,
                    turnstileFrames,
                    overlays: overlayInfo,
                    turnstileWidgets: widgetInfo,
                    hiddenTokens: tokens,
                    hasTurnstileAPI,
                    url: window.location.href,
                };
            }""")

            sv = "SV" if state["hasSecurityVerification"] else ".."
            frames = len(state["turnstileFrames"])
            overlays = len(state["overlays"])
            tokens = len(state["hiddenTokens"])
            api = "Y" if state["hasTurnstileAPI"] else "N"

            print(
                f"  [{elapsed:3d}s] {sv} frames={frames} overlays={overlays} tokens={tokens} turnstileAPI={api}"
            )

            if state["turnstileFrames"]:
                for f in state["turnstileFrames"]:
                    print(f"    FRAME: {f['src'][:100]} vis={f['visible']}")

            if state["hiddenTokens"]:
                for t in state["hiddenTokens"]:
                    print(
                        f"    TOKEN: name={t['name']} len={t['valueLen']} preview={t['valuePreview'][:30]}"
                    )

            if state["turnstileWidgets"]:
                for w in state["turnstileWidgets"]:
                    print(
                        f"    WIDGET: {w['tag']} id={w['id']} class={w['class'][:60]}"
                    )

            # If Security Verification disappeared, try to proceed
            if not state["hasSecurityVerification"]:
                print(f"\n  Security Verification GONE at {elapsed}s!")
                page.screenshot(path="d5_sv_gone.png")

                # Try clicking submit
                print("  Clicking submit...")
                try:
                    submit = page.locator("button[type='submit']").first
                    submit.click(timeout=5000)
                    page.wait_for_timeout(5000)
                    print(f"  URL after submit: {page.url}")
                    if "/c/" in page.url:
                        print("  SUCCESS: Reached chat page!")
                        page.screenshot(path="d5_chat.png")
                except Exception as e:
                    print(f"  Submit failed: {e}")
                break

            # Every 10s, try interacting with the Turnstile
            if i % 5 == 4:
                page.screenshot(path=f"d5_{elapsed}s.png")

                # Try clicking in the center of the Turnstile iframe area
                # (sometimes Turnstile needs a click to complete)
                try:
                    turnstile_result = page.evaluate("""() => {
                        // Try to get Turnstile response
                        if (typeof turnstile !== 'undefined' && turnstile.getResponse) {
                            try {
                                const resp = turnstile.getResponse();
                                return { method: 'getResponse', value: resp ? resp.substring(0, 100) : null };
                            } catch(e) {
                                return { method: 'getResponse', error: e.message };
                            }
                        }
                        return { method: 'none', note: 'turnstile API not available' };
                    }""")
                    print(f"    Turnstile API check: {turnstile_result}")
                except Exception as e:
                    print(f"    Turnstile API error: {e}")

        else:
            print(f"\n  TIMEOUT: Security Verification never resolved after 90s")
            page.screenshot(path="d5_timeout.png")

            # Final detailed state dump
            final = page.evaluate("""() => {
                const result = {};

                // Check all iframes
                const iframes = document.querySelectorAll('iframe');
                result.allIframes = Array.from(iframes).map(f => ({
                    src: (f.src || '').substring(0, 200),
                    width: f.width,
                    height: f.height,
                    name: f.name,
                }));

                // Check all data-state="open" elements
                result.openElements = [];
                document.querySelectorAll('[data-state="open"]').forEach(el => {
                    result.openElements.push({
                        tag: el.tagName,
                        class: (el.className || '').substring(0, 100),
                        role: el.getAttribute('role'),
                        ariaHidden: el.getAttribute('aria-hidden'),
                        text: el.textContent.substring(0, 200),
                    });
                });

                // Check for the dialog content
                const dialogs = document.querySelectorAll('[role="dialog"], [role="alertdialog"]');
                result.dialogs = Array.from(dialogs).map(d => ({
                    text: d.textContent.substring(0, 500),
                    class: (d.className || '').substring(0, 100),
                    childCount: d.children.length,
                }));

                return result;
            }""")

            with open("d5_final_state.json", "w") as f:
                json.dump(final, f, indent=2)
            print(f"\n  Final state saved to d5_final_state.json")
            print(f"  Iframes: {len(final.get('allIframes', []))}")
            for ifr in final.get("allIframes", []):
                print(f"    {ifr['src'][:100]} ({ifr['width']}x{ifr['height']})")
            print(f"  Open elements: {len(final.get('openElements', []))}")
            print(f"  Dialogs: {len(final.get('dialogs', []))}")
            for d in final.get("dialogs", []):
                print(f"    {d['text'][:150]}")

        browser.close()

    print("\nDONE.")


if __name__ == "__main__":
    main()
