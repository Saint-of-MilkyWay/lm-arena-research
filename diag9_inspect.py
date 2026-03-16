"""Diagnostic 9: Inspect what Turnstile sees inside its iframe.

Key question: WHY does Turnstile fail?
Possible reasons:
1. It detects Playwright's CDP (Chrome DevTools Protocol) connection
2. It sees navigator.webdriver despite our override (iframe has own context)
3. It detects the automation flags in Chrome's command-line args
4. IP/rate limiting from previous attempts
5. Something else entirely

This script:
- Launches with MINIMAL automation signals
- Captures all network requests to Turnstile endpoints
- Inspects the Turnstile iframe contents
- Checks what's happening inside the iframe
"""

import time
import json
import os
from pathlib import Path

PROMPT = "What is 2+2?"  # Use a SHORT prompt to minimize typing time


def screenshot(page, name: str):
    path = f"d9_{name}.png"
    try:
        page.screenshot(path=path, full_page=False)
        print(f"  [screenshot] {path}")
    except Exception as e:
        print(f"  [screenshot FAILED] {e}")


def main():
    from playwright.sync_api import sync_playwright

    print("=" * 70)
    print("DIAG 9: Turnstile iframe inspection + network monitoring")
    print("=" * 70)

    with sync_playwright() as pw:
        # Launch with absolute minimum configuration
        browser = pw.chromium.launch(
            channel="chrome",
            headless=False,
            # NO slow_mo — let it be as fast as natural
            args=["--no-first-run", "--no-default-browser-check"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
        )

        # Capture network traffic related to Turnstile
        turnstile_requests = []
        page = context.new_page()

        def on_request(request):
            url = request.url
            if "turnstile" in url or "challenge" in url or "cloudflare" in url.lower():
                turnstile_requests.append(
                    {
                        "url": url,
                        "method": request.method,
                        "headers": dict(request.headers) if request.headers else {},
                    }
                )
                print(f"  [NET] {request.method} {url[:120]}")

        def on_response(response):
            url = response.url
            if "turnstile" in url or "challenge" in url or "cloudflare" in url.lower():
                print(f"  [NET RESP] {response.status} {url[:120]}")

        page.on("request", on_request)
        page.on("response", on_response)

        # Navigate
        print("\n[1] Navigating to arena.ai...")
        page.goto("https://arena.ai", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(5000)
        screenshot(page, "01_loaded")

        print(f"\n  Turnstile network requests so far: {len(turnstile_requests)}")

        # Check automation signals visible to the page
        signals = page.evaluate("""() => {
            return {
                webdriver: navigator.webdriver,
                languages: navigator.languages,
                plugins_count: navigator.plugins.length,
                chrome_runtime: typeof window.chrome !== 'undefined' && typeof window.chrome.runtime !== 'undefined',
                permissions: typeof navigator.permissions !== 'undefined',
                automation: typeof navigator.automation !== 'undefined',
                domAutomation: typeof window.domAutomationController !== 'undefined',
                cdc: !!document.querySelector('[cdc_adoQpoasnfa76pfcZLmcfl_Array]') || 
                     !!document.querySelector('[cdc_adoQpoasnfa76pfcZLmcfl_Promise]') ||
                     !!document.querySelector('[cdc_adoQpoasnfa76pfcZLmcfl_Symbol]'),
                webdriver_present: 'webdriver' in navigator,
                user_agent: navigator.userAgent,
            };
        }""")
        print(f"\n  Automation signals: {json.dumps(signals, indent=2)}")

        # Type a short prompt
        print("\n[2] Typing short prompt...")
        textarea = page.locator(
            "textarea[name='message'], textarea[placeholder*='Ask']"
        ).first
        textarea.wait_for(state="visible", timeout=10000)
        textarea.click()
        page.wait_for_timeout(1000)
        textarea.type(PROMPT, delay=50)
        page.wait_for_timeout(2000)

        # Check if Turnstile appeared just from typing
        has_overlay = page.evaluate(
            "() => document.body.innerText.includes('Security Verification')"
        )
        print(f"  Turnstile overlay after typing: {has_overlay}")

        if has_overlay:
            print("\n  Turnstile triggered just from typing (before submit)!")
        else:
            # Submit
            print("\n[3] Submitting...")
            page.keyboard.press("Enter")
            page.wait_for_timeout(3000)
            has_overlay = page.evaluate(
                "() => document.body.innerText.includes('Security Verification')"
            )
            print(f"  Turnstile overlay after submit: {has_overlay}")

        screenshot(page, "02_after_interaction")

        # Inspect the Turnstile iframe
        print("\n[4] Inspecting Turnstile iframe...")
        iframe_info = page.evaluate("""() => {
            const result = {
                total_iframes: document.querySelectorAll('iframe').length,
                turnstile_iframes: [],
                turnstile_widget: null,
            };

            // Check the turnstile widget div
            const widget = document.getElementById('cf-turnstile');
            if (widget) {
                result.turnstile_widget = {
                    innerHTML_len: widget.innerHTML.length,
                    display: window.getComputedStyle(widget).display,
                    visibility: window.getComputedStyle(widget).visibility,
                    dimensions: {
                        width: widget.offsetWidth,
                        height: widget.offsetHeight,
                    },
                    children: widget.children.length,
                };
            }

            // Find Turnstile iframes
            for (const iframe of document.querySelectorAll('iframe')) {
                const src = iframe.src || '';
                if (src.includes('turnstile') || src.includes('cloudflare') || src.includes('challenges')) {
                    result.turnstile_iframes.push({
                        src: src.substring(0, 200),
                        width: iframe.width,
                        height: iframe.height,
                        display: window.getComputedStyle(iframe).display,
                        visible: iframe.offsetParent !== null,
                    });
                }
            }

            return result;
        }""")
        print(f"  Iframe info: {json.dumps(iframe_info, indent=2)}")

        # Try to access iframe content (will likely be blocked by same-origin)
        print("\n[5] Trying to access Turnstile iframe content...")
        try:
            frames = page.frames
            print(f"  Total frames: {len(frames)}")
            for i, frame in enumerate(frames):
                url = frame.url
                if (
                    "turnstile" in url
                    or "challenge" in url
                    or "cloudflare" in url.lower()
                ):
                    print(f"  Frame {i}: {url[:150]}")
                    try:
                        content = frame.evaluate(
                            "() => document.body ? document.body.innerHTML.substring(0, 500) : 'no body'"
                        )
                        print(f"    Content: {content[:200]}")
                    except Exception as e:
                        print(
                            f"    Cannot access frame content: {type(e).__name__}: {e}"
                        )
        except Exception as e:
            print(f"  Frame access error: {e}")

        # Wait and monitor Turnstile state changes
        print("\n[6] Monitoring Turnstile for 30s...")
        for i in range(6):
            page.wait_for_timeout(5000)
            state = page.evaluate("""() => {
                const result = {
                    overlay: document.body.innerText.includes('Security Verification'),
                    cf_token_len: 0,
                };
                const inp = document.querySelector('input[name="cf-turnstile-response"]');
                if (inp) result.cf_token_len = (inp.value || '').length;
                
                // Check for any error messages
                const widget = document.getElementById('cf-turnstile');
                if (widget) {
                    result.widget_html_len = widget.innerHTML.length;
                    // Check for data attributes that might indicate state
                    for (const attr of widget.attributes) {
                        if (attr.name.startsWith('data-')) {
                            result[attr.name] = attr.value;
                        }
                    }
                }
                return result;
            }""")
            elapsed = (i + 1) * 5
            print(f"  [{elapsed}s] {json.dumps(state)}")

        # Save all captured network requests
        print(f"\n[7] Total Turnstile network requests: {len(turnstile_requests)}")
        for req in turnstile_requests[:20]:
            print(f"  {req['method']} {req['url'][:120]}")

        with open("d9_network.json", "w") as f:
            json.dump(turnstile_requests, f, indent=2)

        with open("d9_signals.json", "w") as f:
            json.dump({"signals": signals, "iframe_info": iframe_info}, f, indent=2)

        screenshot(page, "03_final")
        browser.close()

    print("\nDONE.")


if __name__ == "__main__":
    main()
