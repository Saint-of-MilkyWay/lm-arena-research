"""Diagnostic script: Submit prompt on arena.ai, monitor network + DOM.

This script captures:
1. All network requests/responses (especially API calls, SSE streams)
2. DOM snapshots at intervals
3. Console logs
4. The exact HTML structure of the response panels
"""

import json
import time
from playwright.sync_api import sync_playwright

PROMPT = "What is 2+2? Give a brief answer."  # Simple prompt for fast response
ARENA_URL = "https://arena.ai"


def main():
    network_log = []
    console_log = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            slow_mo=50,
            args=["--disable-blink-features=AutomationControlled"],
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

        # Remove webdriver flag
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        """)

        # Capture network
        def on_request(request):
            entry = {
                "ts": time.time(),
                "method": request.method,
                "url": request.url[:200],
                "resource_type": request.resource_type,
            }
            network_log.append(entry)
            if "chat" in request.url.lower() or "api" in request.url.lower():
                print(f"  NET>> {request.method} {request.url[:150]}")
                try:
                    body = request.post_data
                    if body:
                        print(f"    BODY: {body[:300]}")
                except:
                    pass

        def on_response(response):
            url = response.url[:200]
            if "chat" in url.lower() or "api" in url.lower():
                print(f"  NET<< {response.status} {url}")
                # Try to capture response body for API calls
                try:
                    if response.status == 200 and "json" in response.headers.get(
                        "content-type", ""
                    ):
                        body = response.text()
                        print(f"    RESP: {body[:500]}")
                except:
                    pass

        def on_console(msg):
            text = msg.text[:200] if msg.text else ""
            console_log.append({"type": msg.type, "text": text})
            if "error" in msg.type.lower() or "warn" in msg.type.lower():
                print(f"  CONSOLE[{msg.type}]: {text}")

        page.on("request", on_request)
        page.on("response", on_response)
        page.on("console", on_console)

        # Navigate
        print("1. Navigating to arena.ai...")
        page.goto(ARENA_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)

        # Type prompt
        print("2. Typing prompt...")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        textarea.type(PROMPT, delay=20)
        page.wait_for_timeout(500)

        # Submit
        print("3. Clicking submit...")
        submit_btn = page.locator("button[type='submit']").first
        submit_btn.click()
        page.wait_for_timeout(2000)

        # Handle consent
        print("4. Checking for consent dialog...")
        agree_btn = page.locator("button:has-text('Agree'):not([disabled])")
        try:
            agree_btn.wait_for(state="visible", timeout=30000)
            print("   Agree button enabled! Clicking...")
            agree_btn.click()
            page.wait_for_timeout(2000)
        except Exception as e:
            print(f"   Agree button not found/enabled: {e}")
            # Try Enter
            page.keyboard.press("Enter")
            page.wait_for_timeout(2000)

        print(f"5. Current URL: {page.url}")

        if "/c/" in page.url:
            print("6. On chat page! Monitoring for responses...")

            # Take snapshots every 5 seconds for 90 seconds
            for i in range(18):
                page.wait_for_timeout(5000)
                elapsed = (i + 1) * 5

                # Get the full page HTML of the response area
                dom_info = page.evaluate("""() => {
                    const result = {};

                    // Find all text that contains "Assistant"
                    const allElements = document.querySelectorAll('*');
                    const panels = [];
                    for (const el of allElements) {
                        const text = el.textContent || '';
                        if (el.children.length < 3 && (text.includes('Assistant A') || text.includes('Assistant B'))) {
                            // Get the parent container
                            const parent = el.parentElement;
                            if (parent) {
                                panels.push({
                                    tag: el.tagName,
                                    text: el.textContent.substring(0, 50),
                                    parentHTML: parent.innerHTML.substring(0, 500),
                                    parentClasses: parent.className,
                                });
                            }
                        }
                    }
                    result.panels = panels.slice(0, 6);

                    // Get ALL visible text blocks > 50 chars
                    const blocks = document.querySelectorAll('div, p, section, article');
                    const bigTexts = [];
                    for (const b of blocks) {
                        // Only direct text (not from children)
                        const directText = Array.from(b.childNodes)
                            .filter(n => n.nodeType === 3)
                            .map(n => n.textContent.trim())
                            .join(' ');
                        const allText = b.textContent.trim();

                        if (allText.length > 100 && b.children.length < 20) {
                            const rect = b.getBoundingClientRect();
                            bigTexts.push({
                                tag: b.tagName,
                                class: b.className.substring(0, 100),
                                textLen: allText.length,
                                textPreview: allText.substring(0, 200),
                                x: Math.round(rect.x),
                                y: Math.round(rect.y),
                                w: Math.round(rect.width),
                                h: Math.round(rect.height),
                            });
                        }
                    }
                    result.bigTexts = bigTexts.slice(0, 20);

                    // Check for any streaming indicators
                    result.searchingVisible = !!document.querySelector('[class*="searching"], [class*="loading"]');
                    result.searchingText = !!(document.body.textContent || '').includes('Searching');

                    // Look for prose/markdown rendered content
                    const proseEls = document.querySelectorAll('.prose, .markdown, [class*="prose"], [class*="markdown"]');
                    result.proseElements = Array.from(proseEls).map(el => ({
                        class: el.className.substring(0, 100),
                        textLen: el.textContent.length,
                        textPreview: el.textContent.substring(0, 200),
                    })).slice(0, 10);

                    return result;
                }""")

                searching = dom_info.get("searchingText", False)
                prose_count = len(dom_info.get("proseElements", []))
                big_count = len(dom_info.get("bigTexts", []))

                print(
                    f"\n   [{elapsed}s] searching={searching}, prose_els={prose_count}, big_text_blocks={big_count}"
                )

                for p in dom_info.get("proseElements", []):
                    print(
                        f"     PROSE: len={p['textLen']}, preview={p['textPreview'][:100]}"
                    )

                for bt in dom_info.get("bigTexts", [])[:5]:
                    print(
                        f"     TEXT: len={bt['textLen']}, pos=({bt['x']},{bt['y']}), preview={bt['textPreview'][:80]}"
                    )

                if not searching and prose_count > 0:
                    total_prose = sum(
                        p["textLen"] for p in dom_info.get("proseElements", [])
                    )
                    if total_prose > 200:
                        print(
                            f"   RESPONSES DETECTED! Total prose text: {total_prose} chars"
                        )
                        break

                page.screenshot(path=f"diag_{elapsed}s.png")

            # Final full DOM dump
            print("\n7. Final DOM analysis...")
            final_html = page.evaluate("""() => {
                const main = document.querySelector('main') || document.querySelector('#chat-area') || document.body;
                return main.innerHTML.substring(0, 5000);
            }""")
            with open("diag_final_dom.html", "w") as f:
                f.write(final_html)
            print(
                f"   Saved final DOM to diag_final_dom.html ({len(final_html)} chars)"
            )

            page.screenshot(path="diag_final.png")
        else:
            print(f"6. NOT on chat page. URL: {page.url}")
            page.screenshot(path="diag_not_on_chat.png")

        # Save network log
        api_calls = [
            e
            for e in network_log
            if "api" in e["url"].lower() or "chat" in e["url"].lower()
        ]
        with open("diag_network.json", "w") as f:
            json.dump(api_calls, f, indent=2, default=str)
        print(
            f"\n8. Saved {len(api_calls)} API/chat network entries to diag_network.json"
        )
        print(f"   Total network requests: {len(network_log)}")

        # Save console log
        errors = [c for c in console_log if c["type"] in ("error", "warning")]
        with open("diag_console.json", "w") as f:
            json.dump(errors, f, indent=2)
        print(f"   Console errors/warnings: {len(errors)}")

        browser.close()

    print(
        "\nDONE. Check diag_*.png, diag_final_dom.html, diag_network.json, diag_console.json"
    )


if __name__ == "__main__":
    main()
