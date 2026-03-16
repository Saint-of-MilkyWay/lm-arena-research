"""Diagnostic v3: Simplified but robust. Focus on getting to chat page and monitoring responses."""

import json
import time
from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? "
    "Analyze based on current 18A progress, cost structure, and competitive landscape."
)
ARENA_URL = "https://arena.ai"


def main():
    api_log = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            slow_mo=80,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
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

        # Lightweight network monitor -- only log API calls
        def on_response(response):
            url = response.url
            if "/api/" in url or "turnstile" in url.lower():
                entry = {
                    "ts": round(time.time(), 2),
                    "status": response.status,
                    "url": url[:300],
                }
                api_log.append(entry)
                print(f"  API: {response.status} {url[:120]}")
                try:
                    ct = response.headers.get("content-type", "")
                    if "json" in ct and response.status < 500:
                        body = response.text()
                        entry["body"] = body[:500]
                        if len(body) > 0:
                            print(f"       {body[:150]}")
                except:
                    pass

        page.on("response", on_response)

        # Step 1: Navigate
        print("STEP 1: Navigate")
        page.goto(ARENA_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(5000)
        page.screenshot(path="d3_01_loaded.png")
        print(f"  URL: {page.url}")

        # Step 2: Type prompt
        print("\nSTEP 2: Type prompt")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        page.wait_for_timeout(1000)
        textarea.type(PROMPT, delay=40)
        page.wait_for_timeout(2000)
        page.screenshot(path="d3_02_typed.png")

        # Step 3: Submit
        print("\nSTEP 3: Submit")
        submit_btn = page.locator("button[type='submit']").first
        submit_btn.click()
        page.wait_for_timeout(3000)
        page.screenshot(path="d3_03_submitted.png")
        print(f"  URL: {page.url}")

        # Step 4: Consent handling - careful polling
        print("\nSTEP 4: Consent dialog")
        agree_visible = page.locator("button:has-text('Agree')").is_visible()
        print(f"  Agree button visible: {agree_visible}")

        if agree_visible:
            # Poll the disabled state every 2s for up to 60s
            for i in range(30):
                state = page.evaluate("""() => {
                    const btns = document.querySelectorAll('button');
                    for (const b of btns) {
                        if (b.textContent.trim() === 'Agree') {
                            return {
                                disabled: b.disabled,
                                opacity: getComputedStyle(b).opacity,
                                pointerEvents: getComputedStyle(b).pointerEvents,
                            };
                        }
                    }
                    return null;
                }""")
                elapsed = (i + 1) * 2
                disabled = state.get("disabled") if state else "unknown"
                opacity = state.get("opacity") if state else "unknown"
                print(f"  [{elapsed}s] disabled={disabled}, opacity={opacity}")

                if state and not state.get("disabled"):
                    print(f"  ENABLED at {elapsed}s! Clicking...")
                    page.locator("button:has-text('Agree')").click()
                    page.wait_for_timeout(5000)
                    print(f"  URL after click: {page.url}")
                    break

                page.wait_for_timeout(2000)
            else:
                print("  NEVER ENABLED after 60s. Trying Enter key...")
                page.keyboard.press("Enter")
                page.wait_for_timeout(5000)
                print(f"  URL after Enter: {page.url}")

        page.screenshot(path="d3_04_after_consent.png")
        print(f"\n  Final URL: {page.url}")
        on_chat = "/c/" in page.url

        # If still not on chat, try re-submitting
        if not on_chat:
            print("\n  Not on chat page. Checking if dialog dismissed...")
            agree_still = page.locator("button:has-text('Agree')").is_visible()
            print(f"  Dialog still showing: {agree_still}")

            if not agree_still:
                # Dialog dismissed but didn't navigate -- re-submit
                print("  Dialog dismissed. Re-submitting prompt...")
                textarea2 = page.locator(
                    "textarea[name='message'], textarea[placeholder*='Ask']"
                ).first
                if textarea2.is_visible():
                    val = textarea2.input_value()
                    if not val.strip():
                        textarea2.type(PROMPT, delay=30)
                    page.wait_for_timeout(500)
                    page.locator("button[type='submit']").first.click()
                    page.wait_for_timeout(10000)
                    print(f"  URL after re-submit: {page.url}")
                    on_chat = "/c/" in page.url
                    page.screenshot(path="d3_05_resubmit.png")

        # Step 5: Monitor responses
        if on_chat:
            print(f"\nSTEP 5: On chat page {page.url}")
            print("  Monitoring for responses...")

            for i in range(45):  # Up to 90 seconds
                page.wait_for_timeout(2000)
                elapsed = (i + 1) * 2

                info = page.evaluate("""() => {
                    const body = document.body.textContent || '';
                    const searching = body.includes('Searching...');
                    const thinking = body.includes('Thinking...');

                    // Get the main content area
                    const main = document.querySelector('main') || document.body;

                    // Find response panels by looking for Assistant A/B headers
                    const panels = {};
                    const allEls = main.querySelectorAll('*');
                    let foundA = false, foundB = false;

                    for (const el of allEls) {
                        const t = el.textContent.trim();
                        if (!foundA && t === 'Assistant A' && el.children.length === 0) {
                            // This is the header. The response is in a sibling/cousin element
                            let container = el.parentElement;
                            // Go up until we find a container with substantial content
                            for (let tries = 0; tries < 5 && container; tries++) {
                                const cText = container.textContent.trim();
                                if (cText.length > 100) {
                                    panels.a = {
                                        len: cText.length,
                                        preview: cText.substring(0, 300),
                                        tag: container.tagName,
                                        class: (container.className || '').substring(0, 80),
                                    };
                                    foundA = true;
                                    break;
                                }
                                container = container.parentElement;
                            }
                        }
                        if (!foundB && t === 'Assistant B' && el.children.length === 0) {
                            let container = el.parentElement;
                            for (let tries = 0; tries < 5 && container; tries++) {
                                const cText = container.textContent.trim();
                                if (cText.length > 100) {
                                    panels.b = {
                                        len: cText.length,
                                        preview: cText.substring(0, 300),
                                        tag: container.tagName,
                                        class: (container.className || '').substring(0, 80),
                                    };
                                    foundB = true;
                                    break;
                                }
                                container = container.parentElement;
                            }
                        }
                    }

                    return { searching, thinking, panels, url: window.location.href };
                }""")

                s = "S" if info["searching"] else "."
                t = "T" if info["thinking"] else "."
                pa = info["panels"].get("a", {})
                pb = info["panels"].get("b", {})
                a_len = pa.get("len", 0)
                b_len = pb.get("len", 0)

                print(f"  [{elapsed:3d}s] {s}{t} A={a_len:5d} B={b_len:5d}")

                # If we have substantial responses and not searching
                if (
                    not info["searching"]
                    and not info["thinking"]
                    and a_len > 500
                    and b_len > 500
                ):
                    print(f"\n  RESPONSES COMPLETE!")
                    print(
                        f"  Panel A ({a_len} chars): {pa.get('preview', '')[:200]}..."
                    )
                    print(
                        f"  Panel B ({b_len} chars): {pb.get('preview', '')[:200]}..."
                    )
                    page.screenshot(path="d3_06_responses.png")

                    # Save full response text
                    full = page.evaluate("""() => {
                        const main = document.querySelector('main') || document.body;
                        const allEls = main.querySelectorAll('*');
                        let panelA = '', panelB = '';

                        for (const el of allEls) {
                            const t = el.textContent.trim();
                            if (t === 'Assistant A' && el.children.length === 0) {
                                let c = el.parentElement;
                                for (let i = 0; i < 5 && c; i++) {
                                    if (c.textContent.length > 200) {
                                        panelA = c.textContent;
                                        break;
                                    }
                                    c = c.parentElement;
                                }
                            }
                            if (t === 'Assistant B' && el.children.length === 0) {
                                let c = el.parentElement;
                                for (let i = 0; i < 5 && c; i++) {
                                    if (c.textContent.length > 200) {
                                        panelB = c.textContent;
                                        break;
                                    }
                                    c = c.parentElement;
                                }
                            }
                        }
                        return { a: panelA, b: panelB };
                    }""")

                    with open("d3_response_a.txt", "w") as f:
                        f.write(full["a"])
                    with open("d3_response_b.txt", "w") as f:
                        f.write(full["b"])
                    print(
                        f"  Saved to d3_response_a.txt ({len(full['a'])} chars) and d3_response_b.txt ({len(full['b'])} chars)"
                    )
                    break

                if i % 5 == 4:
                    page.screenshot(path=f"d3_wait_{elapsed}s.png")
            else:
                print("\n  TIMEOUT: Responses did not complete within 90s")
                page.screenshot(path="d3_timeout.png")
        else:
            print(f"\nFAILED: Not on chat page. URL: {page.url}")
            page.screenshot(path="d3_failed.png")

        # Save logs
        with open("d3_api_log.json", "w") as f:
            json.dump(api_log, f, indent=2)
        print(f"\nAPI log: {len(api_log)} entries saved to d3_api_log.json")

        browser.close()

    print("DONE.")


if __name__ == "__main__":
    main()
