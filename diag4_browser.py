"""Diagnostic v4: Handle consent BEFORE submitting.

Key insight: The consent dialog appears during typing (before submit),
and its overlay blocks all clicks behind it. Must dismiss consent first.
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
    api_log = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            slow_mo=80,
            args=["--disable-blink-features=AutomationControlled", "--no-first-run"],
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

        # Network monitor
        def on_response(response):
            url = response.url
            if "/api/" in url:
                entry = {"status": response.status, "url": url[:300]}
                api_log.append(entry)
                print(f"  API: {response.status} {url[:120]}")
                try:
                    ct = response.headers.get("content-type", "")
                    if "json" in ct and response.status < 500:
                        body = response.text()
                        entry["body"] = body[:1000]
                        print(f"       {body[:200]}")
                except:
                    pass

        page.on("response", on_response)

        # Step 1: Navigate
        print("=" * 60)
        print("STEP 1: Navigate to arena.ai")
        print("=" * 60)
        page.goto(ARENA_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(5000)
        page.screenshot(path="d4_01_loaded.png")
        print(f"  URL: {page.url}")

        # Step 2: Type prompt
        print("\nSTEP 2: Type prompt")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        page.wait_for_timeout(800)
        textarea.type(PROMPT, delay=40)
        page.wait_for_timeout(2000)
        page.screenshot(path="d4_02_typed.png")
        print(f"  Typed {len(PROMPT)} chars")

        # Step 3: Handle consent dialog (appears during/after typing)
        print("\nSTEP 3: Handle consent dialog (must dismiss before submit)")
        consent_dialog = page.locator(
            "div[role='dialog'], div[data-state='open'][class*='z-']"
        )
        agree_btn = page.locator("button:has-text('Agree')")

        try:
            agree_btn.wait_for(state="visible", timeout=5000)
            print("  Consent dialog visible!")
            page.screenshot(path="d4_03_consent_visible.png")

            # Check button state and wait for it to be enabled
            for i in range(30):
                state = page.evaluate("""() => {
                    const btns = document.querySelectorAll('button');
                    for (const b of btns) {
                        if (b.textContent.trim() === 'Agree') {
                            return {
                                disabled: b.disabled,
                                opacity: getComputedStyle(b).opacity,
                                pointerEvents: getComputedStyle(b).pointerEvents,
                                hasDisabledClass: b.className.includes('disabled'),
                            };
                        }
                    }
                    return null;
                }""")

                elapsed = (i + 1) * 2
                if state:
                    print(
                        f"  [{elapsed}s] disabled={state['disabled']}, opacity={state['opacity']}, pe={state['pointerEvents']}"
                    )

                    if not state["disabled"]:
                        print(f"  AGREE ENABLED at {elapsed}s!")
                        page.wait_for_timeout(500)
                        agree_btn.click()
                        print("  Clicked Agree!")
                        page.wait_for_timeout(5000)  # Wait for consent processing
                        page.screenshot(path="d4_04_after_agree.png")
                        print(f"  URL after agree: {page.url}")
                        break
                else:
                    print(f"  [{elapsed}s] Button not found in DOM")

                page.wait_for_timeout(2000)
            else:
                print("  Agree never enabled (60s). Trying Enter key...")
                page.keyboard.press("Enter")
                page.wait_for_timeout(5000)
                page.screenshot(path="d4_04_after_enter.png")
                print(f"  URL after Enter: {page.url}")
        except PwTimeout:
            print("  No consent dialog appeared (may already be accepted)")

        # Check if dialog is dismissed
        page.wait_for_timeout(2000)
        overlay_gone = page.evaluate("""() => {
            const overlay = document.querySelector('div[data-state="open"][class*="fixed"][class*="inset-0"]');
            return !overlay;
        }""")
        print(f"\n  Overlay dismissed: {overlay_gone}")

        # Step 4: NOW submit the prompt
        print("\nSTEP 4: Submit prompt (after consent)")
        current_url = page.url

        if "/c/" in current_url:
            print(f"  Already navigated to chat: {current_url}")
        else:
            # Check if textarea still has our prompt
            textarea_val = page.evaluate("""() => {
                const ta = document.querySelector('textarea[name="message"]') ||
                           document.querySelector('textarea[placeholder*="Ask"]');
                return ta ? ta.value : null;
            }""")
            print(f"  Textarea value: {(textarea_val or '')[:80]}...")

            if not textarea_val or not textarea_val.strip():
                print("  Textarea is empty! Re-typing prompt...")
                textarea2 = page.locator(
                    "textarea[name='message'], textarea[placeholder*='Ask']"
                ).first
                textarea2.click()
                page.wait_for_timeout(500)
                textarea2.type(PROMPT, delay=30)
                page.wait_for_timeout(1000)

            # Click submit (now that overlay should be gone)
            print("  Clicking submit...")
            try:
                submit_btn = page.locator("button[type='submit']").first
                submit_btn.click(timeout=10000)
                print("  Submit clicked!")
            except PwTimeout:
                print("  Submit button click timed out. Trying force click...")
                submit_btn.click(force=True)
                print("  Force-clicked submit!")

            page.wait_for_timeout(8000)
            page.screenshot(path="d4_05_after_submit.png")
            print(f"  URL after submit: {page.url}")

            # There might be a SECOND consent dialog after submit
            try:
                agree2 = page.locator("button:has-text('Agree'):not([disabled])")
                agree2.wait_for(state="visible", timeout=5000)
                print("  Second consent dialog! Clicking Agree...")
                agree2.click()
                page.wait_for_timeout(5000)
                print(f"  URL after 2nd agree: {page.url}")
            except PwTimeout:
                print("  No second consent dialog")

        # Step 5: Monitor for responses
        print(f"\nSTEP 5: Check state")
        page.screenshot(path="d4_06_state.png")
        print(f"  URL: {page.url}")
        on_chat = "/c/" in page.url
        print(f"  On chat page: {on_chat}")

        if on_chat:
            print("\n  Monitoring for responses (up to 120s)...")
            last_a_len = 0
            last_b_len = 0
            stable_count = 0

            for i in range(60):
                page.wait_for_timeout(2000)
                elapsed = (i + 1) * 2

                info = page.evaluate("""() => {
                    const body = document.body.textContent || '';
                    const searching = body.includes('Searching...');
                    const thinking = body.includes('Thinking...');

                    // Find Assistant A/B header elements and their panel containers
                    const findPanel = (label) => {
                        const walker = document.createTreeWalker(
                            document.body, NodeFilter.SHOW_TEXT
                        );
                        while (walker.nextNode()) {
                            if (walker.currentNode.textContent.trim() === label) {
                                // Walk up to find the panel container
                                let node = walker.currentNode.parentElement;
                                for (let i = 0; i < 8 && node; i++) {
                                    const text = node.textContent || '';
                                    // Panel should contain the label + response text
                                    if (text.length > 200 && text.includes(label)) {
                                        // Strip the label from text
                                        const clean = text.replace(label, '').trim();
                                        if (clean.length > 50) {
                                            return { len: clean.length, preview: clean.substring(0, 300) };
                                        }
                                    }
                                    node = node.parentElement;
                                }
                            }
                        }
                        return { len: 0, preview: '' };
                    };

                    const panelA = findPanel('Assistant A');
                    const panelB = findPanel('Assistant B');

                    return { searching, thinking, a: panelA, b: panelB };
                }""")

                a_len = info["a"]["len"]
                b_len = info["b"]["len"]
                s = "S" if info["searching"] else "."
                t = "T" if info["thinking"] else "."

                print(f"  [{elapsed:3d}s] {s}{t} A={a_len:6d} B={b_len:6d}", end="")

                if (
                    not info["searching"]
                    and not info["thinking"]
                    and a_len > 500
                    and b_len > 500
                ):
                    if a_len == last_a_len and b_len == last_b_len:
                        stable_count += 1
                        print(f"  stable={stable_count}/3", end="")
                        if stable_count >= 3:
                            print("\n\n  RESPONSES COMPLETE!")
                            # Extract full response text
                            full = page.evaluate("""() => {
                                const findPanel = (label) => {
                                    const walker = document.createTreeWalker(
                                        document.body, NodeFilter.SHOW_TEXT
                                    );
                                    while (walker.nextNode()) {
                                        if (walker.currentNode.textContent.trim() === label) {
                                            let node = walker.currentNode.parentElement;
                                            for (let i = 0; i < 8 && node; i++) {
                                                const text = node.textContent || '';
                                                if (text.length > 200 && text.includes(label)) {
                                                    return text.replace(label, '').trim();
                                                }
                                                node = node.parentElement;
                                            }
                                        }
                                    }
                                    return '';
                                };
                                return { a: findPanel('Assistant A'), b: findPanel('Assistant B') };
                            }""")

                            print(f"  A: {len(full['a'])} chars")
                            print(f"  B: {len(full['b'])} chars")

                            with open("d4_response_a.txt", "w") as f:
                                f.write(full["a"])
                            with open("d4_response_b.txt", "w") as f:
                                f.write(full["b"])

                            page.screenshot(path="d4_07_complete.png")
                            break
                    else:
                        stable_count = 0
                else:
                    stable_count = 0

                last_a_len = a_len
                last_b_len = b_len
                print()

                if i % 10 == 9:
                    page.screenshot(path=f"d4_wait_{elapsed}s.png")
            else:
                print("\n\n  TIMEOUT after 120s")
                page.screenshot(path="d4_timeout.png")

                # Dump final DOM for debugging
                dom = page.evaluate("() => document.body.innerHTML.substring(0, 10000)")
                with open("d4_timeout_dom.html", "w") as f:
                    f.write(dom)
        else:
            print("\n  FAILED to reach chat page")
            page.screenshot(path="d4_failed.png")

        # Save API log
        with open("d4_api_log.json", "w") as f:
            json.dump(api_log, f, indent=2)
        print(f"\nAPI log: {len(api_log)} entries")

        browser.close()

    print("\nDONE.")


if __name__ == "__main__":
    main()
