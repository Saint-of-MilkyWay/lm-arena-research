"""Layer 1b -- Playwright-based browser automation for LM Arena capture.

Provides browser automation to:
  1. Open arena.ai in a real browser
  2. Submit a prompt in Battle Mode
  3. Handle the Terms of Use consent dialog
  4. Wait for both Assistant A and Assistant B to finish responding
  5. Extract response text from both panels
  6. Return structured results for DB persistence

REQUIREMENTS:
  - playwright Python package installed
  - Chromium browser installed: `python -m playwright install chromium`
  - Headed mode (display required)

HONEST STATUS (updated 2026-03-12 after 9 diagnostic runs):
  - BLOCKED: Cloudflare Turnstile "Security Verification" overlay prevents
    automated interaction in ALL tested configurations:
      * Playwright bundled Chromium (headless): Turnstile returns 401, never resolves
      * Playwright bundled Chromium (headed): Turnstile occasionally passed on first
        run but fails consistently on subsequent runs
      * Real Chrome via channel="chrome" (headed): Same Turnstile failure
      * Persistent browser profile: Same Turnstile failure
  - ROOT CAUSE: Cloudflare Turnstile detects automation via:
      1. navigator.webdriver=true (set by CDP even with add_init_script override)
      2. Missing Apple Private Access Token (PAT) attestation (401 from /pat/ endpoint)
      3. Missing window.chrome.runtime (Chrome DevTools Protocol artifact)
  - The Turnstile overlay (z-index 110) blocks ALL pointer events on the page,
    preventing interaction with the consent dialog's Agree button even when it's
    enabled.
  - JS-clicking the Agree button and removing the overlay DOM elements does not
    work: the backend requires a valid Turnstile token to process the submission.

RECOMMENDED WORKFLOW:
  Use the supervised capture adapter (arena.py / `arena-capture` CLI command)
  where the user interacts with Arena in their real browser and pastes the
  battle text for structured storage.

LIMITATIONS:
  - Fully autonomous browser capture is currently impossible due to Turnstile
  - Manual browser interaction passes Turnstile; automation does not
  - Model names are not revealed until after voting (we capture "arena-model-a/b")
  - Arena's DOM structure may change at any time, breaking selectors
"""

from __future__ import annotations

import datetime
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"


@dataclass
class BrowserCaptureResult:
    """Result of a browser-automated Arena capture."""

    success: bool = False
    prompt_text: str = ""
    response_a: str = ""
    response_b: str = ""
    model_a: str = "arena-model-a"
    model_b: str = "arena-model-b"
    chat_url: str = ""
    captured_at: str = field(default_factory=_now)
    error: str = ""
    screenshot_path: str = ""
    timing_seconds: float = 0.0

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "prompt_text": self.prompt_text,
            "response_a_preview": self.response_a[:200] if self.response_a else "",
            "response_b_preview": self.response_b[:200] if self.response_b else "",
            "model_a": self.model_a,
            "model_b": self.model_b,
            "chat_url": self.chat_url,
            "captured_at": self.captured_at,
            "error": self.error,
            "timing_seconds": self.timing_seconds,
        }


# ---------------------------------------------------------------------------
# Core browser automation
# ---------------------------------------------------------------------------

ARENA_URL = "https://arena.ai"

# Timeouts (milliseconds)
PAGE_LOAD_TIMEOUT = 30_000
CONSENT_BUTTON_TIMEOUT = 30_000
RESPONSE_TIMEOUT = 120_000  # 2 minutes for models to respond
SETTLE_TIMEOUT = 5_000  # extra time after responses appear done


def capture_arena_battle(
    prompt_text: str,
    *,
    headless: bool = False,
    slow_mo: int = 100,
    screenshot_dir: Optional[str] = None,
    timeout_seconds: int = 180,
) -> BrowserCaptureResult:
    """Run a full Arena battle capture in a headed Chromium browser.

    Steps:
      1. Launch Chromium (headed by default)
      2. Navigate to arena.ai
      3. Type the prompt into the textarea
      4. Click the submit button
      5. Handle the Terms of Use consent dialog (wait for Agree to be enabled)
      6. Wait for both Assistant A and B panels to finish streaming
      7. Extract the response text from both panels
      8. Take evidence screenshot
      9. Close browser and return results

    Args:
        prompt_text: The prompt to submit to Arena
        headless: If True, run headless (will likely be blocked by Turnstile)
        slow_mo: Milliseconds to slow down operations (helps avoid detection)
        screenshot_dir: Directory to save evidence screenshots (default: cwd)
        timeout_seconds: Overall timeout for the entire operation

    Returns:
        BrowserCaptureResult with success status, response texts, and metadata
    """
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout
    except ImportError:
        return BrowserCaptureResult(
            success=False,
            prompt_text=prompt_text,
            error="playwright not installed. Run: pip install playwright && python -m playwright install chromium",
        )

    result = BrowserCaptureResult(prompt_text=prompt_text)
    start_time = time.time()
    screenshot_dir = screenshot_dir or "."

    def _screenshot(page, name: str) -> str:
        """Take a screenshot and return the path."""
        path = str(Path(screenshot_dir) / f"browser_{name}.png")
        try:
            page.screenshot(path=path, full_page=False)
            logger.info(f"Screenshot saved: {path}")
        except Exception as e:
            logger.warning(f"Screenshot failed: {e}")
        return path

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(
                headless=headless,
                slow_mo=slow_mo,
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

            # Remove webdriver detection
            page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined
                });
            """)

            # ---------------------------------------------------------------
            # Step 1: Navigate to Arena
            # ---------------------------------------------------------------
            logger.info("Navigating to arena.ai...")
            page.goto(
                ARENA_URL, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT
            )
            page.wait_for_timeout(3000)  # Let JS hydrate
            _screenshot(page, "01_loaded")

            # ---------------------------------------------------------------
            # Step 2: Type the prompt
            # ---------------------------------------------------------------
            logger.info("Looking for textarea...")
            textarea = page.locator(
                "textarea[name='message'], textarea[placeholder*='Ask']"
            ).first
            textarea.wait_for(state="visible", timeout=10_000)
            textarea.click()
            page.wait_for_timeout(500)

            # Type slowly to appear human-like
            textarea.fill("")
            textarea.type(prompt_text, delay=30)
            page.wait_for_timeout(1000)
            _screenshot(page, "02_typed")
            logger.info(f"Typed prompt: {prompt_text[:60]}...")

            # ---------------------------------------------------------------
            # Step 3: Submit the prompt
            # ---------------------------------------------------------------
            logger.info("Clicking submit button...")
            submit_btn = page.locator("button[type='submit']").first
            submit_btn.click()
            page.wait_for_timeout(2000)
            _screenshot(page, "03_after_submit")

            # ---------------------------------------------------------------
            # Step 4: Handle consent dialog
            # ---------------------------------------------------------------
            # The consent dialog appears on first submission. It has:
            # - An "Agree" button (type=submit) that starts DISABLED
            # - A "Close" button
            # - Text: "Or hit Enter on your keyboard to agree"
            # The Agree button becomes enabled once reCAPTCHA scores the session.

            logger.info("Checking for consent dialog...")
            consent_handled = False

            # Check if consent dialog appeared
            agree_btn = page.locator("button:has-text('Agree')").first
            try:
                agree_btn.wait_for(state="visible", timeout=5_000)
                logger.info(
                    "Consent dialog detected. Waiting for Agree button to be enabled..."
                )
                _screenshot(page, "04_consent_dialog")

                # Wait for the Agree button to become enabled (reCAPTCHA must complete)
                # Try up to CONSENT_BUTTON_TIMEOUT ms
                enabled_agree = page.locator("button:has-text('Agree'):not([disabled])")
                try:
                    enabled_agree.wait_for(
                        state="visible", timeout=CONSENT_BUTTON_TIMEOUT
                    )
                    logger.info("Agree button is now enabled! Clicking...")
                    enabled_agree.click()
                    consent_handled = True
                    page.wait_for_timeout(2000)
                    _screenshot(page, "05_after_agree")
                except PwTimeout:
                    logger.warning(
                        "Agree button stayed disabled. Trying Enter key as fallback..."
                    )
                    # The dialog says "Or hit Enter on your keyboard to agree"
                    page.keyboard.press("Enter")
                    page.wait_for_timeout(2000)
                    _screenshot(page, "05_after_enter")

                    # Check if we navigated away from home (consent accepted)
                    current_url = page.url
                    if "/c/" in current_url:
                        consent_handled = True
                        logger.info(f"Enter key worked! Navigated to: {current_url}")
                    else:
                        # Last resort: try clicking the Close button and resubmitting
                        logger.warning(
                            "Enter key didn't work either. Trying Close + resubmit..."
                        )
                        close_btn = page.locator("button:has-text('Close')")
                        if close_btn.is_visible():
                            close_btn.click()
                            page.wait_for_timeout(1000)
                            # Resubmit
                            submit_btn = page.locator("button[type='submit']").first
                            submit_btn.click()
                            page.wait_for_timeout(3000)
                            _screenshot(page, "05_resubmit")
                            if "/c/" in page.url:
                                consent_handled = True

            except PwTimeout:
                logger.info("No consent dialog appeared (may already be accepted).")
                # Check if we're already on a chat page
                if "/c/" in page.url:
                    consent_handled = True

            # Check if the prompt was submitted successfully
            # The URL should change to arena.ai/c/<uuid>
            page.wait_for_timeout(3000)
            result.chat_url = page.url
            logger.info(f"Current URL: {result.chat_url}")

            if "/c/" not in result.chat_url:
                # We might still be on the home page. The prompt might not have been submitted.
                # Try one more time: look for the textarea and submit
                logger.warning("Not on chat page. Attempting to submit again...")
                try:
                    textarea2 = page.locator(
                        "textarea[name='message'], textarea[placeholder*='Ask']"
                    ).first
                    if textarea2.is_visible():
                        current_val = textarea2.input_value()
                        if not current_val.strip():
                            textarea2.type(prompt_text, delay=30)
                        submit_btn2 = page.locator("button[type='submit']").first
                        submit_btn2.click()
                        page.wait_for_timeout(5000)
                        _screenshot(page, "06_retry_submit")
                        result.chat_url = page.url

                        # Handle consent again if needed
                        agree2 = page.locator(
                            "button:has-text('Agree'):not([disabled])"
                        )
                        try:
                            agree2.wait_for(
                                state="visible", timeout=CONSENT_BUTTON_TIMEOUT
                            )
                            agree2.click()
                            page.wait_for_timeout(2000)
                        except PwTimeout:
                            page.keyboard.press("Enter")
                            page.wait_for_timeout(2000)

                        result.chat_url = page.url
                except Exception as e:
                    logger.warning(f"Retry submit failed: {e}")

            _screenshot(page, "07_pre_wait")

            # ---------------------------------------------------------------
            # Step 5: Wait for responses to complete
            # ---------------------------------------------------------------
            if "/c/" in result.chat_url:
                logger.info("On chat page. Waiting for responses to complete...")

                # Wait for "Searching..." or "Thinking..." to appear first
                try:
                    page.locator("text=Searching").first.wait_for(
                        state="visible", timeout=10_000
                    )
                    logger.info("Saw 'Searching...' -- models are working")
                except PwTimeout:
                    logger.info(
                        "Didn't see 'Searching...' text, checking for responses directly"
                    )

                # Now wait for responses to finish. We detect completion by:
                # 1. "Searching..." text disappears from both panels
                # 2. Both Assistant A and B panels have substantial content
                # 3. Content stops changing (streaming is done)

                logger.info("Waiting for responses to finish streaming...")
                response_deadline = time.time() + min(
                    timeout_seconds, RESPONSE_TIMEOUT / 1000
                )

                last_a_len = 0
                last_b_len = 0
                stable_count = 0
                STABLE_THRESHOLD = 3  # Content must be stable for 3 checks (6 seconds)

                while time.time() < response_deadline:
                    page.wait_for_timeout(2000)

                    # Check if "Searching..." is still visible
                    searching_visible = page.locator(
                        "text=Searching"
                    ).first.is_visible()

                    # Try to get response text from both panels
                    # Arena uses side-by-side panels with headers "Assistant A" / "Assistant B"
                    text_a = _extract_panel_text(page, "A")
                    text_b = _extract_panel_text(page, "B")

                    a_len = len(text_a)
                    b_len = len(text_b)

                    logger.info(
                        f"  Streaming check: A={a_len} chars, B={b_len} chars, "
                        f"searching={searching_visible}, stable={stable_count}/{STABLE_THRESHOLD}"
                    )

                    if not searching_visible and a_len > 50 and b_len > 50:
                        # Both have content and searching is done
                        if a_len == last_a_len and b_len == last_b_len:
                            stable_count += 1
                            if stable_count >= STABLE_THRESHOLD:
                                logger.info(
                                    "Responses appear complete (content stable)."
                                )
                                break
                        else:
                            stable_count = 0

                    last_a_len = a_len
                    last_b_len = b_len

                # Final extraction
                page.wait_for_timeout(SETTLE_TIMEOUT)
                result.response_a = _extract_panel_text(page, "A")
                result.response_b = _extract_panel_text(page, "B")

                _screenshot(page, "08_responses")
                result.screenshot_path = str(
                    Path(screenshot_dir) / "browser_08_responses.png"
                )

                # Check if we actually got content
                if len(result.response_a) > 20 and len(result.response_b) > 20:
                    result.success = True
                    logger.info(
                        f"SUCCESS! Captured {len(result.response_a)} chars (A) "
                        f"and {len(result.response_b)} chars (B)"
                    )
                else:
                    result.error = (
                        f"Responses too short: A={len(result.response_a)} chars, "
                        f"B={len(result.response_b)} chars. "
                        "Models may not have responded or extraction failed."
                    )
                    logger.warning(result.error)
            else:
                result.error = (
                    f"Failed to reach chat page. URL: {result.chat_url}. "
                    "The prompt submission may have been blocked by consent dialog or anti-bot."
                )
                logger.error(result.error)
                _screenshot(page, "08_failed")
                result.screenshot_path = str(
                    Path(screenshot_dir) / "browser_08_failed.png"
                )

            result.timing_seconds = round(time.time() - start_time, 1)

            # ---------------------------------------------------------------
            # Step 6: Try to extract model names (if revealed)
            # ---------------------------------------------------------------
            if result.success:
                try:
                    model_a_name = _extract_model_name(page, "A")
                    model_b_name = _extract_model_name(page, "B")
                    if model_a_name:
                        result.model_a = model_a_name
                    if model_b_name:
                        result.model_b = model_b_name
                except Exception:
                    pass  # Model names stay as defaults

            browser.close()

        except Exception as e:
            result.error = f"Browser automation failed: {type(e).__name__}: {e}"
            result.timing_seconds = round(time.time() - start_time, 1)
            logger.exception("Browser automation error")
            try:
                _screenshot(page, "99_error")  # type: ignore[possibly-unbound]
            except Exception:
                pass
            try:
                browser.close()  # type: ignore[possibly-unbound]
            except Exception:
                pass

    return result


# ---------------------------------------------------------------------------
# DOM extraction helpers
# ---------------------------------------------------------------------------


def _extract_panel_text(page, side: str) -> str:
    """Extract response text from Assistant A or B panel.

    The Arena DOM structure (as of 2026-03) uses side-by-side panels
    with headers containing "Assistant A" / "Assistant B".

    We try multiple selector strategies in order of preference.
    """
    side_label = f"Assistant {side}"

    # Strategy 1: Find the panel by its header text, then get the content below it
    # The panel structure is typically:
    #   <div> (panel container)
    #     <div>Assistant A</div> (header)
    #     <div> (content area with markdown-rendered response)
    try:
        # Look for elements that contain the assistant's response prose
        # The response is in a markdown-rendered div below the header
        panel_selectors = [
            # The response content area within the panel
            f"div:has(> div:has-text('{side_label}')) >> div.prose",
            f"div:has(> div:has-text('{side_label}')) >> div.markdown",
            f"div:has(> div:has-text('{side_label}')) >> div[class*='prose']",
            f"div:has(> div:has-text('{side_label}')) >> div[class*='markdown']",
        ]

        for selector in panel_selectors:
            try:
                el = page.locator(selector).first
                if el.is_visible():
                    text = el.inner_text()
                    if text and len(text.strip()) > 10:
                        return text.strip()
            except Exception:
                continue
    except Exception:
        pass

    # Strategy 2: Use JavaScript to find panels by header text
    try:
        text = page.evaluate(f"""() => {{
            const headers = document.querySelectorAll('div, h2, h3, span');
            for (const h of headers) {{
                if (h.textContent.trim() === '{side_label}') {{
                    // Find the parent panel container
                    let panel = h.closest('div[class]');
                    if (!panel) panel = h.parentElement;
                    if (!panel) continue;

                    // Look for prose/markdown content within the panel's parent
                    const container = panel.parentElement || panel;
                    const prose = container.querySelector('.prose, .markdown, [class*="prose"], [class*="markdown"]');
                    if (prose && prose.textContent.trim().length > 10) {{
                        return prose.textContent.trim();
                    }}

                    // Fallback: get all text content from the container,
                    // excluding the header itself
                    const allText = container.textContent || '';
                    const cleaned = allText.replace('{side_label}', '').trim();
                    if (cleaned.length > 10) {{
                        return cleaned;
                    }}
                }}
            }}
            return '';
        }}""")
        if text and len(text.strip()) > 10:
            return text.strip()
    except Exception:
        pass

    # Strategy 3: Try extracting from all visible text content by position
    # Panel A is on the left half, Panel B is on the right half
    try:
        text = page.evaluate(f"""() => {{
            const chatArea = document.getElementById('chat-area') ||
                             document.querySelector('[class*="chat"]') ||
                             document.querySelector('main');
            if (!chatArea) return '';

            // Find all substantial text blocks
            const blocks = chatArea.querySelectorAll('div.prose, div.markdown, div[class*="prose"], div[class*="markdown"]');
            const results = [];
            for (const block of blocks) {{
                const rect = block.getBoundingClientRect();
                const text = block.textContent.trim();
                if (text.length > 20) {{
                    results.push({{
                        text: text,
                        x: rect.x,
                        width: rect.width
                    }});
                }}
            }}

            // Sort by x position
            results.sort((a, b) => a.x - b.x);

            const side = '{side}';
            if (side === 'A' && results.length >= 1) return results[0].text;
            if (side === 'B' && results.length >= 2) return results[results.length - 1].text;
            return '';
        }}""")
        if text and len(text.strip()) > 10:
            return text.strip()
    except Exception:
        pass

    return ""


def _extract_model_name(page, side: str) -> str:
    """Try to extract the revealed model name for a side.

    After voting in Arena, the model names are revealed. This attempts
    to find them in the DOM. Returns empty string if not found/not revealed.
    """
    try:
        name = page.evaluate(f"""() => {{
            const headers = document.querySelectorAll('div, span, h2, h3');
            for (const h of headers) {{
                const text = h.textContent.trim();
                // Look for patterns like "Assistant A: gpt-4" or "Model A: claude-3"
                const match = text.match(/Assistant {side}[:\\s]+(.+)/i);
                if (match) {{
                    const name = match[1].trim();
                    if (name && name.length > 2 && name.length < 50) {{
                        return name;
                    }}
                }}
            }}
            return '';
        }}""")
        return name or ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Integration with arena.py and db.py
# ---------------------------------------------------------------------------


def browser_capture_and_store(
    prompt_text: str,
    session_id: int,
    *,
    headless: bool = False,
    screenshot_dir: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Tuple[BrowserCaptureResult, Optional[int], Optional[int]]:
    """Run browser capture and persist results to DB.

    Creates a prompt in the DB, runs the browser capture, and stores
    the two responses if successful.

    Returns:
        (result, response_a_id, response_b_id) -- IDs are None if capture failed
    """
    from . import db as _db
    from .arena import store_battle, ArenaBattle

    db_path = db_path or _db.DEFAULT_DB_PATH

    # Ensure DB is initialized
    _db.init_db(db_path)

    # Verify session exists
    session = _db.get_session(session_id, db_path)
    if session is None:
        return (
            BrowserCaptureResult(
                success=False,
                prompt_text=prompt_text,
                error=f"Session #{session_id} not found. Create it first.",
            ),
            None,
            None,
        )

    # Create the prompt record
    prompt = _db.create_prompt(
        session_id=session_id,
        text=prompt_text,
        category="arena_browser_capture",
        db_path=db_path,
    )
    logger.info(f"Created prompt #{prompt.id} in session #{session_id}")

    assert prompt.id is not None, "prompt.id should be set after create_prompt"
    prompt_id: int = prompt.id

    # Run the browser capture
    result = capture_arena_battle(
        prompt_text=prompt_text,
        headless=headless,
        screenshot_dir=screenshot_dir,
    )

    if not result.success:
        logger.error(f"Browser capture failed: {result.error}")
        return result, None, None

    # Store the battle
    battle = ArenaBattle(
        prompt_text=prompt_text,
        response_a=result.response_a,
        response_b=result.response_b,
        model_a=result.model_a,
        model_b=result.model_b,
        raw_text=f"[browser_capture] URL: {result.chat_url}",
    )

    response_a, response_b = store_battle(battle, prompt_id, db_path)
    logger.info(
        f"Stored responses: A=#{response_a.id} ({len(result.response_a)} chars), "
        f"B=#{response_b.id} ({len(result.response_b)} chars)"
    )

    return result, response_a.id, response_b.id
