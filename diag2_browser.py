"""Diagnostic v2: Careful browser automation with network monitoring.

Key changes from v1:
- Use persistent browser context (user data dir) so consent persists
- Monitor ALL network including SSE/streaming
- Longer human-like delays
- Use the real Intel prompt
- Capture request/response bodies for API calls
- Check for Turnstile/reCAPTCHA token generation
"""

import json
import os
import time
from playwright.sync_api import sync_playwright

PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? "
    "Analyze based on current 18A progress, cost structure, and competitive landscape."
)
ARENA_URL = "https://arena.ai"
USER_DATA_DIR = "/tmp/arena_browser_profile"


def main():
    network_log = []
    api_responses = {}

    with sync_playwright() as pw:
        # Use persistent context (preserves cookies between runs)
        context = pw.chromium.launch_persistent_context(
            user_data_dir=USER_DATA_DIR,
            headless=False,
            slow_mo=80,
            viewport={"width": 1440, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )

        page = context.pages[0] if context.pages else context.new_page()

        # Remove webdriver flag
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        """)

        # Network monitoring
        def on_request(request):
            url = request.url
            entry = {
                "ts": round(time.time(), 2),
                "method": request.method,
                "url": url[:300],
                "type": request.resource_type,
            }
            if request.post_data:
                entry["body"] = request.post_data[:500]
            network_log.append(entry)

            # Log interesting requests
            interesting = any(
                k in url.lower()
                for k in ["/api/", "/chat", "recaptcha", "turnstile", "consent", "tou"]
            )
            if interesting:
                print(f"  >> {request.method} {url[:120]}")
                if request.post_data:
                    print(f"     BODY: {request.post_data[:200]}")

        def on_response(response):
            url = response.url
            interesting = any(
                k in url.lower()
                for k in ["/api/", "/chat", "recaptcha", "consent", "tou"]
            )
            if interesting:
                status = response.status
                print(f"  << {status} {url[:120]}")
                try:
                    ct = response.headers.get("content-type", "")
                    if status < 400 and ("json" in ct or "text" in ct):
                        body = response.text()
                        api_responses[url[:200]] = {
                            "status": status,
                            "body": body[:1000],
                        }
                        print(f"     RESP: {body[:200]}")
                except:
                    pass

        page.on("request", on_request)
        page.on("response", on_response)

        # Step 1: Navigate
        print("=" * 60)
        print("STEP 1: Navigate to arena.ai")
        print("=" * 60)
        page.goto(ARENA_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(4000)  # Generous wait for JS
        page.screenshot(path="diag2_01_loaded.png")
        print(f"  URL: {page.url}")

        # Check if there's already a consent cookie
        cookies = context.cookies()
        tou_cookies = [
            c
            for c in cookies
            if "tou" in c["name"].lower() or "consent" in c["name"].lower()
        ]
        print(f"  Consent-related cookies: {len(tou_cookies)}")
        for c in tou_cookies:
            print(f"    {c['name']}={c['value'][:50]}")

        # Step 2: Type prompt (human-like)
        print("\n" + "=" * 60)
        print("STEP 2: Type prompt")
        print("=" * 60)
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)

        # Click with a slight offset for realism
        textarea.click()
        page.wait_for_timeout(800)

        # Type character by character with variable delay
        textarea.type(PROMPT, delay=40)
        page.wait_for_timeout(1500)
        page.screenshot(path="diag2_02_typed.png")
        print(f"  Typed {len(PROMPT)} chars")

        # Step 3: Submit
        print("\n" + "=" * 60)
        print("STEP 3: Submit prompt")
        print("=" * 60)
        submit_btn = page.locator("button[type='submit']").first
        page.wait_for_timeout(500)
        submit_btn.click()
        print("  Clicked submit")
        page.wait_for_timeout(3000)
        page.screenshot(path="diag2_03_after_submit.png")

        # Step 4: Handle consent
        print("\n" + "=" * 60)
        print("STEP 4: Handle consent dialog")
        print("=" * 60)

        # Check if consent dialog appeared
        try:
            agree_locator = page.locator("button:has-text('Agree')")
            agree_locator.wait_for(state="visible", timeout=5000)
            print("  Consent dialog visible!")

            # Check if button is disabled
            is_disabled = page.evaluate("""() => {
                const btn = document.querySelector('button');
                const btns = document.querySelectorAll('button');
                for (const b of btns) {
                    if (b.textContent.trim() === 'Agree') {
                        return {
                            disabled: b.disabled,
                            opacity: getComputedStyle(b).opacity,
                            pointerEvents: getComputedStyle(b).pointerEvents,
                            classes: b.className,
                            type: b.type,
                            ariaDisabled: b.getAttribute('aria-disabled'),
                        };
                    }
                }
                return null;
            }""")
            print(f"  Agree button state: {json.dumps(is_disabled, indent=2)}")

            # Wait for it to become enabled
            print("  Waiting for Agree to become enabled (up to 30s)...")
            for wait_i in range(15):
                page.wait_for_timeout(2000)
                state = page.evaluate("""() => {
                    const btns = document.querySelectorAll('button');
                    for (const b of btns) {
                        if (b.textContent.trim() === 'Agree') {
                            return { disabled: b.disabled, opacity: getComputedStyle(b).opacity };
                        }
                    }
                    return null;
                }""")
                elapsed = (wait_i + 1) * 2
                print(
                    f"    [{elapsed}s] disabled={state and state.get('disabled')}, opacity={state and state.get('opacity')}"
                )

                if state and not state.get("disabled"):
                    print("  Agree button is ENABLED!")
                    page.wait_for_timeout(500)

                    # Click it
                    agree_locator.click()
                    print("  Clicked Agree")
                    page.wait_for_timeout(3000)
                    page.screenshot(path="diag2_04_after_agree.png")
                    print(f"  URL after agree: {page.url}")
                    break
            else:
                print("  Agree button never became enabled. Trying Enter key...")
                page.keyboard.press("Enter")
                page.wait_for_timeout(3000)
                page.screenshot(path="diag2_04_after_enter.png")
                print(f"  URL after Enter: {page.url}")

        except Exception as e:
            print(f"  No consent dialog: {e}")

        # Step 5: Check if on chat page
        print("\n" + "=" * 60)
        print(f"STEP 5: Current state")
        print("=" * 60)
        current_url = page.url
        print(f"  URL: {current_url}")
        on_chat = "/c/" in current_url
        print(f"  On chat page: {on_chat}")

        if not on_chat:
            # Check if the dialog is still there
            dialog_visible = page.locator("button:has-text('Agree')").is_visible()
            print(f"  Consent dialog still visible: {dialog_visible}")

            if dialog_visible:
                # Try pressing Enter instead
                print("  Trying Enter key on the dialog...")
                page.keyboard.press("Enter")
                page.wait_for_timeout(5000)
                current_url = page.url
                print(f"  URL after Enter: {current_url}")
                on_chat = "/c/" in current_url

        if on_chat:
            print("\n" + "=" * 60)
            print("STEP 6: Wait for responses")
            print("=" * 60)

            for i in range(30):  # Up to 60 seconds
                page.wait_for_timeout(2000)
                elapsed = (i + 1) * 2

                # Comprehensive DOM check
                state = page.evaluate("""() => {
                    const body = document.body.textContent || '';
                    const searching = body.includes('Searching...');

                    // Get ALL text content from the main area
                    const main = document.querySelector('main') || document.body;
                    const allDivs = main.querySelectorAll('div');
                    const textBlocks = [];
                    for (const d of allDivs) {
                        const text = d.textContent.trim();
                        const rect = d.getBoundingClientRect();
                        if (text.length > 100 && d.children.length < 10 && rect.width > 200) {
                            textBlocks.push({
                                len: text.length,
                                preview: text.substring(0, 150),
                                x: Math.round(rect.x),
                                y: Math.round(rect.y),
                                w: Math.round(rect.width),
                                classes: (d.className || '').substring(0, 80),
                            });
                        }
                    }

                    return {
                        searching,
                        textBlockCount: textBlocks.length,
                        textBlocks: textBlocks.slice(0, 10),
                    };
                }""")

                print(
                    f"\n  [{elapsed}s] searching={state['searching']}, blocks={state['textBlockCount']}"
                )
                for tb in state.get("textBlocks", [])[:5]:
                    print(
                        f"    [{tb['x']},{tb['y']} w={tb['w']}] len={tb['len']}: {tb['preview'][:80]}..."
                    )

                if not state["searching"] and state["textBlockCount"] > 0:
                    # Check if any block looks like a real response (not just the prompt)
                    real_responses = [
                        tb
                        for tb in state.get("textBlocks", [])
                        if tb["len"] > 200 and PROMPT[:30] not in tb["preview"]
                    ]
                    if len(real_responses) >= 2:
                        print(f"\n  FOUND {len(real_responses)} response blocks!")
                        break

                page.screenshot(path=f"diag2_wait_{elapsed}s.png")
        else:
            print("\n  FAILED to reach chat page.")
            page.screenshot(path="diag2_05_failed.png")

        # Final screenshot + DOM
        page.screenshot(path="diag2_final.png")
        final_html = page.evaluate("""() => {
            return document.body.innerHTML.substring(0, 10000);
        }""")
        with open("diag2_final_dom.html", "w") as f:
            f.write(final_html)

        # Save network log
        with open("diag2_network.json", "w") as f:
            json.dump(network_log, f, indent=2, default=str)

        with open("diag2_api_responses.json", "w") as f:
            json.dump(api_responses, f, indent=2, default=str)

        print(f"\n{'=' * 60}")
        print(f"Total network requests: {len(network_log)}")
        api_calls = [e for e in network_log if "/api/" in e["url"]]
        print(f"API calls: {len(api_calls)}")
        for ac in api_calls:
            print(f"  {ac['method']} {ac['url'][:100]}")

        context.close()

    print("\nDONE.")


if __name__ == "__main__":
    main()
