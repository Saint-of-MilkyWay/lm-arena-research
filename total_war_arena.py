#!/usr/bin/env python3
"""
TOTAL WAR: LM Arena Hands & Eyes -- Persistent Session Strategy

Strategy (learned from LMArenaBridge):
  1. Launch a real Chrome browser via Playwright persistent context.
  2. User manually passes Cloudflare Turnstile ONCE.
  3. Capture all session cookies (arena-auth-prod-v1, cf_clearance, etc.).
  4. Use direct HTTP API calls via httpx for all subsequent interactions.
  5. No mocks. Real data only.

Usage:
  python3 total_war_arena.py auth        # Phase 1: Launch browser, pass Turnstile, save session
  python3 total_war_arena.py battle      # Phase 2: Submit prompt, capture responses
  python3 total_war_arena.py full        # Both phases sequentially
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import secrets
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

# ---------------------------------------------------------------------------
# Constants (from LMArenaBridge analysis)
# ---------------------------------------------------------------------------

LMARENA_ORIGIN = "https://lmarena.ai"
ARENA_DIRECT_URL = "https://lmarena.ai/?mode=direct"
STREAM_CREATE_EVAL_PATH = "/nextjs-api/stream/create-evaluation"
NEXTJS_SIGNUP_PATH = "/nextjs-api/sign-up"

SESSION_FILE = Path(__file__).parent / "total_war_session.json"
PROFILE_DIR = Path(__file__).parent / "tw_chrome_profile"
RESULTS_DIR = Path(__file__).parent / "total_war_results"

INTEL_PROMPT = (
    "Will Intel Foundry achieve breakeven by 2027? Analyze based on current "
    "18A progress, cost structure, and competitive landscape."
)

TURNSTILE_SELECTORS = [
    "#cf-turnstile",
    'iframe[src*="challenges.cloudflare.com"]',
    '[style*="display: grid"] iframe',
]

TURNSTILE_INNER_SELECTORS = [
    "input[type='checkbox']",
    "div[role='checkbox']",
    "label",
]


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}")


def uuid7() -> str:
    """Generate a UUIDv7 (timestamp-based) matching LMArena's browser implementation."""
    timestamp_ms = int(time.time() * 1000)
    rand_a = secrets.randbits(12)
    rand_b = secrets.randbits(62)
    uuid_int = timestamp_ms << 80
    uuid_int |= (0x7000 | rand_a) << 64
    uuid_int |= 0x8000000000000000 | rand_b
    hex_str = f"{uuid_int:032x}"
    return f"{hex_str[0:8]}-{hex_str[8:12]}-{hex_str[12:16]}-{hex_str[16:20]}-{hex_str[20:32]}"


def save_session(data: dict) -> None:
    """Persist session cookies and metadata."""
    SESSION_FILE.write_text(json.dumps(data, indent=2))
    log(f"Session saved to {SESSION_FILE}")


def load_session() -> Optional[dict]:
    """Load previously saved session."""
    if not SESSION_FILE.exists():
        return None
    try:
        data = json.loads(SESSION_FILE.read_text())
        return data
    except Exception as e:
        log(f"Failed to load session: {e}")
        return None


def decode_arena_auth_token(token: str) -> Optional[dict]:
    """Decode the base64-encoded arena-auth-prod-v1 cookie."""
    token = str(token or "").strip()
    if not token.startswith("base64-"):
        return None
    b64 = token[len("base64-") :]
    if not b64:
        return None
    try:
        b64 += "=" * ((4 - (len(b64) % 4)) % 4)
        raw = base64.b64decode(b64.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def is_token_expired(token: str) -> bool:
    """Check if an arena-auth token is expired."""
    session = decode_arena_auth_token(token)
    if not session:
        return False  # Unknown format, assume valid
    expires_at = session.get("expires_at")
    if expires_at is None:
        return False
    try:
        return time.time() >= (float(expires_at) - 30)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Phase 1: Browser Authentication
# ---------------------------------------------------------------------------


async def click_turnstile(page) -> bool:
    """Attempt to find and click the Turnstile checkbox."""
    for selector in TURNSTILE_SELECTORS:
        try:
            frames = page.frames
            for frame in frames:
                try:
                    for inner_sel in TURNSTILE_INNER_SELECTORS:
                        elem = await frame.query_selector(inner_sel)
                        if elem:
                            await elem.click()
                            log(f"  Clicked Turnstile inner element: {inner_sel}")
                            return True
                except Exception:
                    continue

            elem = await page.query_selector(selector)
            if elem:
                box = await elem.bounding_box()
                if box:
                    cx = box["x"] + box["width"] / 2
                    cy = box["y"] + box["height"] / 2
                    await page.mouse.click(cx, cy)
                    log(f"  Clicked Turnstile element: {selector}")
                    return True
        except Exception:
            continue
    return False


async def phase1_authenticate() -> dict:
    """
    Launch a real Chrome browser with a persistent profile.
    User passes Cloudflare Turnstile manually.
    Auth token is captured from cookies, localStorage, AND network headers.
    """
    from playwright.async_api import async_playwright

    log("=" * 60)
    log("PHASE 1: Browser Authentication")
    log("=" * 60)
    log("")
    log("A Chrome browser will open to lmarena.ai.")
    log("YOU MUST:")
    log("  1. Pass the Cloudflare Turnstile challenge (click the checkbox)")
    log("  2. Wait for the chat page to fully load")
    log("  3. IMPORTANT: Send a test message (e.g., 'hello') to ensure")
    log("     the auth token is generated and sent.")
    log("  4. The script will detect success and save session automatically")
    log("")
    log("The script checks cookies, localStorage, AND network headers.")
    log("")

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    # Shared state for network-captured auth token
    header_auth_token: dict[str, str] = {}

    async with async_playwright() as p:
        # Use real Chrome if available, otherwise Playwright's bundled Chromium
        chrome_path = None
        for candidate in [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/usr/bin/google-chrome",
            "/usr/bin/chromium-browser",
        ]:
            if os.path.exists(candidate):
                chrome_path = candidate
                break

        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]

        log(f"Launching Chrome: {chrome_path or 'Playwright Chromium'}")
        log(f"Profile directory: {PROFILE_DIR}")

        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            executable_path=chrome_path,
            headless=False,
            args=launch_args,
            ignore_default_args=["--enable-automation"],
            viewport={"width": 1280, "height": 900},
        )

        # Stealth: remove webdriver flag
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            // Patch chrome.runtime to look like a real extension
            if (!window.chrome) window.chrome = {};
            if (!window.chrome.runtime) window.chrome.runtime = {};
        """)

        page = context.pages[0] if context.pages else await context.new_page()

        # -----------------------------------------------------------
        # Network request listener: capture Authorization headers
        # -----------------------------------------------------------
        def on_request(request):
            try:
                headers = request.headers
                auth_header = headers.get("authorization", "")
                if auth_header:
                    # Store the raw header value (e.g. "Bearer <token>")
                    header_auth_token["authorization"] = auth_header
                    log(
                        f"  [NET] Captured Authorization header ({len(auth_header)} chars)"
                    )
                # Also check for auth token in cookie header sent with request
                cookie_header = headers.get("cookie", "")
                if "arena-auth-prod-v1=" in cookie_header:
                    # Extract the value
                    for part in cookie_header.split(";"):
                        part = part.strip()
                        if part.startswith("arena-auth-prod-v1="):
                            val = part[len("arena-auth-prod-v1=") :]
                            if val and len(val) > 20:
                                header_auth_token["cookie_header"] = val
                                log(
                                    f"  [NET] Captured auth token from request Cookie header ({len(val)} chars)"
                                )
            except Exception:
                pass

        page.on("request", on_request)

        log("Navigating to LM Arena...")
        try:
            await page.goto(
                ARENA_DIRECT_URL, wait_until="domcontentloaded", timeout=60000
            )
        except Exception as e:
            log(f"Navigation warning (continuing): {e}")

        # Wait for Turnstile to clear
        log("Waiting for Cloudflare challenge...")
        log(">>> If a CAPTCHA appears, please solve it manually in the browser <<<")

        auth_token = None
        auth_source = None
        cf_clearance_warned = False
        max_wait = 300  # 5 minutes
        start = time.time()

        while (time.time() - start) < max_wait:
            # Check page title
            try:
                title = await page.title()
            except Exception:
                title = ""

            if "Just a moment" in title:
                # Try auto-clicking Turnstile
                await click_turnstile(page)
                await asyncio.sleep(2)
                continue

            # ------ Source 1: Cookies ------
            try:
                cookies = await context.cookies()
            except Exception:
                cookies = []

            cookie_dict = {}
            for c in cookies:
                name = c.get("name", "")
                value = c.get("value", "")
                domain = c.get("domain", "")
                if "arena" in domain or "lmarena" in domain:
                    cookie_dict[name] = value

            cookie_auth = cookie_dict.get("arena-auth-prod-v1")
            cf_clearance = cookie_dict.get("cf_clearance")

            # Check split cookies
            if not cookie_auth:
                parts = {}
                for c in cookies:
                    name = c.get("name", "")
                    if name == "arena-auth-prod-v1.0":
                        parts[0] = c.get("value", "")
                    elif name == "arena-auth-prod-v1.1":
                        parts[1] = c.get("value", "")
                if 0 in parts and 1 in parts:
                    cookie_auth = parts[0] + parts[1]
                    log(
                        f"  [COOKIE] Combined split auth cookies ({len(cookie_auth)} chars)"
                    )

            if cookie_auth:
                auth_token = cookie_auth
                auth_source = "cookie"

            # ------ Source 2: localStorage ------
            if not auth_token:
                try:
                    ls_token = await page.evaluate("""() => {
                        try {
                            // Check common Supabase / arena localStorage keys
                            const keys = Object.keys(localStorage);
                            for (const key of keys) {
                                if (key.includes('auth-token') ||
                                    key.includes('supabase.auth.token') ||
                                    key.includes('sb-') && key.includes('-auth-token')) {
                                    const val = localStorage.getItem(key);
                                    if (val && val.length > 20) {
                                        return {key: key, value: val};
                                    }
                                }
                            }
                            // Also check for supabase session in common key patterns
                            for (const key of keys) {
                                if (key.includes('supabase') || key.includes('arena')) {
                                    const val = localStorage.getItem(key);
                                    if (val && val.length > 50) {
                                        try {
                                            const parsed = JSON.parse(val);
                                            if (parsed.access_token || parsed.token) {
                                                return {key: key, value: val, parsed: true};
                                            }
                                        } catch(e) {}
                                    }
                                }
                            }
                            return null;
                        } catch(e) {
                            return null;
                        }
                    }""")
                    if ls_token:
                        key = ls_token.get("key", "")
                        val = ls_token.get("value", "")
                        is_parsed = ls_token.get("parsed", False)
                        if is_parsed:
                            # It's a JSON object with access_token
                            try:
                                parsed = json.loads(val)
                                auth_token = (
                                    parsed.get("access_token")
                                    or parsed.get("token")
                                    or val
                                )
                            except Exception:
                                auth_token = val
                        else:
                            auth_token = val
                        auth_source = f"localStorage[{key}]"
                        log(
                            f"  [LS] Captured auth token from localStorage key '{key}' ({len(auth_token)} chars)"
                        )
                except Exception:
                    pass

            # ------ Source 3: Network Authorization header ------
            if not auth_token and header_auth_token:
                if "authorization" in header_auth_token:
                    raw = header_auth_token["authorization"]
                    # Strip "Bearer " prefix if present
                    if raw.lower().startswith("bearer "):
                        auth_token = raw[7:]
                    else:
                        auth_token = raw
                    auth_source = "network_authorization_header"
                elif "cookie_header" in header_auth_token:
                    auth_token = header_auth_token["cookie_header"]
                    auth_source = "network_cookie_header"

            # ------ Evaluate result ------
            if auth_token and cf_clearance:
                log(
                    f"SUCCESS: Captured auth token via {auth_source} ({len(auth_token)} chars)"
                )
                log(f"SUCCESS: Captured cf_clearance ({len(cf_clearance)} chars)")
                break
            elif auth_token:
                log(f"Got auth token via {auth_source}, waiting for cf_clearance...")
            elif cf_clearance:
                if not cf_clearance_warned:
                    log("")
                    log("WARNING: cf_clearance found but NO auth token yet!")
                    log("The auth token is often only generated after you interact.")
                    log(
                        ">>> PLEASE SEND A TEST MESSAGE (e.g., 'hello') in the chat <<<"
                    )
                    log("")
                    cf_clearance_warned = True
                else:
                    log(
                        "Still waiting for auth token... (send a message if you haven't)"
                    )
            else:
                log("Waiting for session data... (interact with the page)")

            await asyncio.sleep(3)

        # Capture user agent
        try:
            user_agent = await page.evaluate("() => navigator.userAgent")
        except Exception:
            user_agent = None

        # Capture all cookies
        all_cookies = await context.cookies()
        cookie_store = {}
        for c in all_cookies:
            domain = c.get("domain", "")
            if "arena" in domain or "lmarena" in domain or "cloudflare" in domain:
                cookie_store[c["name"]] = c["value"]

        # Build session data
        session_data = {
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "auth_token": auth_token or "",
            "auth_source": auth_source or "none",
            "cf_clearance": cookie_store.get("cf_clearance", ""),
            "cf_bm": cookie_store.get("__cf_bm", ""),
            "cfuvid": cookie_store.get("_cfuvid", ""),
            "provisional_user_id": cookie_store.get("provisional_user_id", ""),
            "user_agent": user_agent,
            "all_cookies": cookie_store,
        }

        save_session(session_data)

        if auth_token:
            # Decode to check expiry
            decoded = decode_arena_auth_token(auth_token)
            if decoded:
                expires_at = decoded.get("expires_at")
                if expires_at:
                    exp_time = datetime.fromtimestamp(int(expires_at), tz=timezone.utc)
                    log(f"Token expires at: {exp_time.isoformat()}")

        await context.close()
        return session_data


# ---------------------------------------------------------------------------
# Phase 2: API Battle via HTTP
# ---------------------------------------------------------------------------


def build_cookie_header(session: dict) -> str:
    """Build a Cookie header string from session data."""
    parts = []
    if session.get("cf_clearance"):
        parts.append(f"cf_clearance={session['cf_clearance']}")
    if session.get("cf_bm"):
        parts.append(f"__cf_bm={session['cf_bm']}")
    if session.get("cfuvid"):
        parts.append(f"_cfuvid={session['cfuvid']}")
    if session.get("provisional_user_id"):
        parts.append(f"provisional_user_id={session['provisional_user_id']}")
    if session.get("auth_token"):
        parts.append(f"arena-auth-prod-v1={session['auth_token']}")
    return "; ".join(parts)


def build_headers(session: dict) -> dict:
    """Build request headers matching what a real browser would send."""
    headers = {
        "Content-Type": "text/plain;charset=UTF-8",
        "Cookie": build_cookie_header(session),
        "Origin": LMARENA_ORIGIN,
        "Referer": ARENA_DIRECT_URL,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }
    if session.get("user_agent"):
        headers["User-Agent"] = session["user_agent"]
    return headers


def build_battle_payload(prompt: str) -> dict:
    """
    Build the evaluation payload matching LM Arena's format.
    LMArena uses a 'battle' mode by default (two anonymous models).
    """
    eval_id = uuid7()
    return {
        "evaluationId": eval_id,
        "categoryTag": "hard_6",
        "prompt": prompt,
        "searchEnabled": False,
        "imageGenerationEnabled": False,
        "experimentalAttachments": [],
    }


async def phase2_battle(session: dict, prompt: str) -> Optional[dict]:
    """
    Submit a prompt to LM Arena via direct HTTP API and stream responses.
    Returns parsed Model A and Model B responses.
    """
    log("=" * 60)
    log("PHASE 2: API Battle")
    log("=" * 60)
    log(f"Prompt: {prompt[:80]}...")

    if not session.get("auth_token"):
        log("ERROR: No auth token in session. Run 'auth' phase first.")
        return None

    if is_token_expired(session.get("auth_token", "")):
        log("WARNING: Auth token appears to be expired. May need to re-authenticate.")

    headers = build_headers(session)
    payload = build_battle_payload(prompt)
    url = f"{LMARENA_ORIGIN}{STREAM_CREATE_EVAL_PATH}"

    log(f"Evaluation ID: {payload['evaluationId']}")
    log(f"POST {url}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    model_a_chunks = []
    model_b_chunks = []
    model_a_name = None
    model_b_name = None
    raw_lines = []

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=15.0, read=180.0, write=15.0, pool=15.0),
            follow_redirects=True,
            http2=True,
        ) as client:
            log("Sending request...")

            async with client.stream(
                "POST",
                url,
                headers=headers,
                content=json.dumps(payload),
            ) as response:
                log(f"Response status: {response.status_code}")

                if response.status_code == 403:
                    body = await response.aread()
                    body_text = body.decode("utf-8", errors="replace")
                    log(f"403 Forbidden: {body_text[:200]}")
                    if "recaptcha" in body_text.lower():
                        log(
                            "reCAPTCHA validation required. Trying browser-based approach..."
                        )
                        return await phase2_battle_browser(session, prompt)
                    return None

                if response.status_code == 401:
                    log("401 Unauthorized: Auth token expired or invalid.")
                    log("Re-run with 'auth' to get a fresh session.")
                    return None

                if response.status_code == 429:
                    log("429 Rate Limited. Try again later.")
                    return None

                if response.status_code != 200:
                    body = await response.aread()
                    log(
                        f"Error: HTTP {response.status_code}: {body.decode('utf-8', errors='replace')[:500]}"
                    )
                    return None

                log("Streaming response...")
                buffer = ""
                async for chunk in response.aiter_bytes():
                    text = chunk.decode("utf-8", errors="replace")
                    buffer += text
                    lines = buffer.split("\n")
                    buffer = lines[-1]  # Keep incomplete line
                    for line in lines[:-1]:
                        line = line.strip()
                        if not line:
                            continue
                        raw_lines.append(line)
                        parsed = parse_stream_line(line)
                        if parsed:
                            msg_type = parsed.get("type")
                            if msg_type == "model_info":
                                if not model_a_name:
                                    model_a_name = parsed.get("model_a")
                                if not model_b_name:
                                    model_b_name = parsed.get("model_b")
                                log(f"  Models: A={model_a_name}, B={model_b_name}")
                            elif msg_type == "text_a":
                                model_a_chunks.append(parsed.get("text", ""))
                            elif msg_type == "text_b":
                                model_b_chunks.append(parsed.get("text", ""))
                            elif msg_type == "done":
                                log("  Stream complete.")
                            elif msg_type == "error":
                                log(f"  Stream error: {parsed.get('error')}")

                # Process any remaining buffer
                if buffer.strip():
                    raw_lines.append(buffer.strip())

    except httpx.TimeoutException as e:
        log(f"Timeout: {e}")
        return None
    except Exception as e:
        log(f"Request failed: {type(e).__name__}: {e}")
        return None

    # Save raw stream data for debugging
    raw_file = RESULTS_DIR / f"raw_stream_{int(time.time())}.jsonl"
    raw_file.write_text("\n".join(raw_lines))
    log(f"Raw stream saved to: {raw_file}")

    # If we didn't parse structured model names/responses from the stream,
    # try to extract from the raw data
    if not model_a_chunks and not model_b_chunks and raw_lines:
        log("Attempting raw data extraction...")
        result = extract_from_raw_stream(raw_lines)
        if result:
            model_a_name = result.get("model_a_name")
            model_b_name = result.get("model_b_name")
            model_a_chunks = [result.get("model_a_text", "")]
            model_b_chunks = [result.get("model_b_text", "")]

    response_a = "".join(model_a_chunks)
    response_b = "".join(model_b_chunks)

    result = {
        "prompt": prompt,
        "evaluation_id": payload["evaluationId"],
        "model_a_name": model_a_name or "Unknown-A",
        "model_b_name": model_b_name or "Unknown-B",
        "response_a": response_a,
        "response_b": response_b,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "raw_line_count": len(raw_lines),
    }

    # Save result
    result_file = RESULTS_DIR / f"battle_{int(time.time())}.json"
    result_file.write_text(json.dumps(result, indent=2))
    log(f"Battle result saved to: {result_file}")

    return result


async def phase2_battle_browser(session: dict, prompt: str) -> Optional[dict]:
    """
    Fallback: Submit prompt via in-browser fetch when direct HTTP fails
    (e.g., reCAPTCHA required). Uses the persistent Chrome profile.
    """
    from playwright.async_api import async_playwright

    log("=" * 60)
    log("PHASE 2b: Browser-Based Battle (reCAPTCHA fallback)")
    log("=" * 60)

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    chrome_path = None
    for candidate in [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium-browser",
    ]:
        if os.path.exists(candidate):
            chrome_path = candidate
            break

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            executable_path=chrome_path,
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            ignore_default_args=["--enable-automation"],
            viewport={"width": 1280, "height": 900},
        )

        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            if (!window.chrome) window.chrome = {};
            if (!window.chrome.runtime) window.chrome.runtime = {};
        """)

        page = context.pages[0] if context.pages else await context.new_page()

        log("Navigating to LM Arena direct mode...")
        try:
            await page.goto(
                ARENA_DIRECT_URL, wait_until="domcontentloaded", timeout=60000
            )
        except Exception as e:
            log(f"Navigation warning: {e}")

        # Wait for Turnstile to clear
        for i in range(30):
            try:
                title = await page.title()
            except Exception:
                title = ""
            if "Just a moment" not in title:
                break
            log(f"  Waiting for Cloudflare... ({i + 1}/30)")
            await click_turnstile(page)
            await asyncio.sleep(2)

        # Wait for page to settle
        await asyncio.sleep(3)

        # Inject auth cookie if we have one
        if session.get("auth_token"):
            for origin in [LMARENA_ORIGIN, "https://arena.ai"]:
                await context.add_cookies(
                    [
                        {
                            "name": "arena-auth-prod-v1",
                            "value": session["auth_token"],
                            "url": origin,
                            "path": "/",
                        }
                    ]
                )

        # Set up response capture
        captured_lines = []

        async def report_chunk(source, line: str):
            if line and line.strip():
                captured_lines.append(line)

        await page.expose_binding("reportChunk", report_chunk)

        # Build the payload
        payload = build_battle_payload(prompt)

        # Execute the fetch in-browser (benefits from browser's own cookies, reCAPTCHA, etc.)
        log("Executing in-browser fetch...")

        fetch_script = """async ({url, body, timeoutMs}) => {
          const controller = new AbortController();
          const timer = setTimeout(() => controller.abort('timeout'), timeoutMs);
          try {
            const res = await fetch(url, {
              method: 'POST',
              headers: { 'content-type': 'text/plain;charset=UTF-8' },
              body: body,
              credentials: 'include',
              signal: controller.signal,
            });

            if (window.reportChunk) {
                await window.reportChunk(JSON.stringify({
                    __type: 'meta', status: res.status,
                    headers: Object.fromEntries([...res.headers.entries()])
                }));
            }

            if (!res.ok) {
                const errText = await res.text();
                if (window.reportChunk) await window.reportChunk(JSON.stringify({__type: 'error', text: errText}));
                return {status: res.status, text: errText};
            }

            if (res.body) {
              const reader = res.body.getReader();
              const decoder = new TextDecoder();
              let buffer = '';
              while (true) {
                const { value, done } = await reader.read();
                if (value) buffer += decoder.decode(value, { stream: true });
                if (done) buffer += decoder.decode();
                const parts = buffer.split(/\\r?\\n/);
                buffer = parts.pop() || '';
                for (const line of parts) {
                    if (line.trim() && window.reportChunk) await window.reportChunk(line);
                }
                if (done) break;
              }
              if (buffer.trim() && window.reportChunk) await window.reportChunk(buffer);
            } else {
              const text = await res.text();
              if (window.reportChunk) await window.reportChunk(text);
            }
            return {status: res.status, streaming: true};
          } catch (e) {
            return {status: 502, text: 'FETCH_ERROR:' + String(e)};
          } finally {
            clearTimeout(timer);
          }
        }"""

        result = await page.evaluate(
            fetch_script,
            {
                "url": STREAM_CREATE_EVAL_PATH,
                "body": json.dumps(payload),
                "timeoutMs": 180000,
            },
        )

        log(f"Browser fetch result: status={result.get('status')}")

        # Update session cookies from browser
        try:
            cookies = await context.cookies()
            cookie_store = {}
            for c in cookies:
                domain = c.get("domain", "")
                if "arena" in domain or "lmarena" in domain:
                    cookie_store[c["name"]] = c["value"]
            new_auth = cookie_store.get("arena-auth-prod-v1")
            if new_auth and new_auth != session.get("auth_token"):
                session["auth_token"] = new_auth
                session["all_cookies"].update(cookie_store)
                save_session(session)
                log("Updated session cookies from browser.")
        except Exception:
            pass

        await context.close()

    # Parse captured lines
    if captured_lines:
        raw_file = RESULTS_DIR / f"raw_browser_stream_{int(time.time())}.jsonl"
        raw_file.write_text("\n".join(captured_lines))
        log(f"Raw browser stream saved to: {raw_file}")

    # Extract results
    extracted = extract_from_raw_stream(captured_lines)
    if extracted:
        battle_result = {
            "prompt": prompt,
            "evaluation_id": payload["evaluationId"],
            "model_a_name": extracted.get("model_a_name", "Unknown-A"),
            "model_b_name": extracted.get("model_b_name", "Unknown-B"),
            "response_a": extracted.get("model_a_text", ""),
            "response_b": extracted.get("model_b_text", ""),
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "raw_line_count": len(captured_lines),
            "method": "browser_fetch",
        }
        result_file = RESULTS_DIR / f"battle_browser_{int(time.time())}.json"
        result_file.write_text(json.dumps(battle_result, indent=2))
        log(f"Battle result saved to: {result_file}")
        return battle_result

    return None


# ---------------------------------------------------------------------------
# Stream parsing
# ---------------------------------------------------------------------------


def parse_stream_line(line: str) -> Optional[dict]:
    """
    Parse a single line from LM Arena's streaming response.

    LM Arena uses a custom streaming format. Lines are typically:
      - Prefixed with a number and colon (e.g., "0:{json}")
      - Or plain JSON objects
      - Server-Sent Events format ("data: {json}")
    """
    line = line.strip()
    if not line:
        return None

    # Handle "0:{json}" format (Next.js RSC streaming)
    match = re.match(r"^(\d+):(.+)$", line)
    if match:
        idx = match.group(1)
        data_str = match.group(2)
        try:
            data = json.loads(data_str)
            return classify_stream_data(data, int(idx))
        except json.JSONDecodeError:
            # Might be a quoted string
            if data_str.startswith('"') and data_str.endswith('"'):
                try:
                    text = json.loads(data_str)
                    return {"type": "text_fragment", "text": text, "index": int(idx)}
                except Exception:
                    pass
        return None

    # Handle SSE format
    if line.startswith("data:"):
        data_str = line[5:].strip()
        if data_str == "[DONE]":
            return {"type": "done"}
        try:
            data = json.loads(data_str)
            return classify_stream_data(data, -1)
        except Exception:
            return None

    # Plain JSON
    try:
        data = json.loads(line)
        return classify_stream_data(data, -1)
    except Exception:
        return None


def classify_stream_data(data: Any, index: int) -> Optional[dict]:
    """Classify parsed stream data into our internal types."""
    if not isinstance(data, dict):
        if isinstance(data, str):
            return {"type": "text_fragment", "text": data, "index": index}
        return None

    # Model info (contains model IDs)
    if "modelAId" in data or "model_a_id" in data:
        return {
            "type": "model_info",
            "model_a": data.get("modelAId") or data.get("model_a_id"),
            "model_b": data.get("modelBId") or data.get("model_b_id"),
        }

    # Chat completion delta (OpenAI-style)
    if "choices" in data:
        for choice in data.get("choices", []):
            delta = choice.get("delta", {})
            content = delta.get("content", "")
            if content:
                # Determine which model based on index/metadata
                model_idx = choice.get("index", index)
                if model_idx == 0:
                    return {"type": "text_a", "text": content}
                elif model_idx == 1:
                    return {"type": "text_b", "text": content}
                else:
                    return {"type": "text_a", "text": content}

    # Stream deltas (custom format)
    if "delta" in data:
        content = data.get("delta", "")
        model = data.get("model", "")
        side = data.get("side", "")
        if side == "a" or "model_a" in str(model).lower():
            return {"type": "text_a", "text": content}
        elif side == "b" or "model_b" in str(model).lower():
            return {"type": "text_b", "text": content}

    # Error
    if "error" in data:
        return {"type": "error", "error": data["error"]}

    # Done signal
    if data.get("done") or data.get("finish_reason"):
        return {"type": "done"}

    return None


def extract_from_raw_stream(lines: List[str]) -> Optional[dict]:
    """
    Best-effort extraction of model names and responses from raw stream lines.
    Handles multiple LM Arena streaming format variants.
    """
    all_text = "\n".join(lines)

    # Try to find model IDs
    model_a = None
    model_b = None

    # Pattern: "modelAId":"xxx"
    match_a = re.search(r'"modelAId"\s*:\s*"([^"]+)"', all_text)
    match_b = re.search(r'"modelBId"\s*:\s*"([^"]+)"', all_text)
    if match_a:
        model_a = match_a.group(1)
    if match_b:
        model_b = match_b.group(1)

    # Alternative patterns
    if not model_a:
        match_a = re.search(r'"model_a"\s*:\s*"([^"]+)"', all_text)
        if match_a:
            model_a = match_a.group(1)
    if not model_b:
        match_b = re.search(r'"model_b"\s*:\s*"([^"]+)"', all_text)
        if match_b:
            model_b = match_b.group(1)

    # Try to extract text content
    text_a_parts = []
    text_b_parts = []

    for line in lines:
        line = line.strip()
        if not line:
            continue

        # Try Next.js RSC format: "0:..." for model A, "1:..." for model B
        match = re.match(r"^(\d+):(.+)$", line)
        if match:
            idx = int(match.group(1))
            data_str = match.group(2)

            # Try as JSON string (quoted text chunk)
            if data_str.startswith('"'):
                try:
                    text = json.loads(data_str)
                    if isinstance(text, str) and text:
                        if idx == 0:
                            text_a_parts.append(text)
                        elif idx == 1:
                            text_b_parts.append(text)
                    continue
                except Exception:
                    pass

            # Try as JSON object
            try:
                obj = json.loads(data_str)
                if isinstance(obj, dict):
                    # Could be a content delta
                    content = (
                        obj.get("content") or obj.get("text") or obj.get("delta", "")
                    )
                    if content and isinstance(content, str):
                        if idx == 0:
                            text_a_parts.append(content)
                        elif idx == 1:
                            text_b_parts.append(content)
                continue
            except Exception:
                pass

        # Try plain JSON
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                if "choices" in obj:
                    for choice in obj.get("choices", []):
                        choice_idx = choice.get("index", 0)
                        delta = choice.get("delta", {})
                        content = delta.get("content", "")
                        if content:
                            if choice_idx == 0:
                                text_a_parts.append(content)
                            elif choice_idx == 1:
                                text_b_parts.append(content)
        except Exception:
            pass

    if text_a_parts or text_b_parts:
        return {
            "model_a_name": model_a,
            "model_b_name": model_b,
            "model_a_text": "".join(text_a_parts),
            "model_b_text": "".join(text_b_parts),
        }

    return None


# ---------------------------------------------------------------------------
# Phase 3: Record in research engine
# ---------------------------------------------------------------------------


def record_in_engine(battle_result: dict) -> None:
    """Record battle results in the research engine database."""
    log("=" * 60)
    log("PHASE 3: Recording in Research Engine")
    log("=" * 60)

    # Try importing the research engine
    try:
        sys.path.insert(0, str(Path(__file__).parent))
        from lm_arena_research import db
    except ImportError as e:
        log(f"Could not import research engine: {e}")
        log("Results are saved as JSON files in total_war_results/")
        return

    db_path = os.environ.get("LM_ARENA_DB", "intel_research.db")
    db.init_db(db_path)

    # Create or find session
    sessions = db.list_sessions(db_path)
    session_obj = None
    for s in sessions:
        if "total_war" in s.name.lower() or "intel" in s.name.lower():
            session_obj = s
            break

    if not session_obj:
        session_obj = db.create_session(
            name="Total War Intel Foundry",
            description="Automated LM Arena capture via Total War strategy",
            db_path=db_path,
        )
        log(f"Created research session: {session_obj.id}")

    session_id = session_obj.id

    # Add prompt
    prompt_obj = db.create_prompt(
        session_id=session_id,
        text=battle_result["prompt"],
        category="intel_foundry",
        db_path=db_path,
    )
    log(f"Added prompt: {prompt_obj.id}")

    # Add responses
    resp_a = db.create_response(
        prompt_id=prompt_obj.id,
        model_name=battle_result["model_a_name"],
        text=battle_result["response_a"],
        source="lm_arena_total_war",
        metadata=json.dumps(
            {
                "evaluation_id": battle_result.get("evaluation_id"),
                "side": "A",
                "captured_at": battle_result.get("captured_at"),
            }
        ),
        db_path=db_path,
    )
    log(f"Added Response A ({battle_result['model_a_name']}): {resp_a.id}")

    resp_b = db.create_response(
        prompt_id=prompt_obj.id,
        model_name=battle_result["model_b_name"],
        text=battle_result["response_b"],
        source="lm_arena_total_war",
        metadata=json.dumps(
            {
                "evaluation_id": battle_result.get("evaluation_id"),
                "side": "B",
                "captured_at": battle_result.get("captured_at"),
            }
        ),
        db_path=db_path,
    )
    log(f"Added Response B ({battle_result['model_b_name']}): {resp_b.id}")

    log(f"Results recorded in {db_path}")


# ---------------------------------------------------------------------------
# Display results
# ---------------------------------------------------------------------------


def display_results(result: dict) -> None:
    """Pretty-print battle results."""
    log("")
    log("=" * 60)
    log("BATTLE RESULTS")
    log("=" * 60)
    log(f"Prompt: {result['prompt'][:100]}...")
    log(f"Evaluation ID: {result.get('evaluation_id', 'N/A')}")
    log(f"Captured at: {result.get('captured_at', 'N/A')}")
    log("")

    log(f"--- MODEL A: {result['model_a_name']} ---")
    response_a = result.get("response_a", "")
    if response_a:
        # Print first 500 chars
        preview = response_a[:500]
        log(preview)
        if len(response_a) > 500:
            log(f"... ({len(response_a)} chars total)")
    else:
        log("[No response captured]")

    log("")
    log(f"--- MODEL B: {result['model_b_name']} ---")
    response_b = result.get("response_b", "")
    if response_b:
        preview = response_b[:500]
        log(preview)
        if len(response_b) > 500:
            log(f"... ({len(response_b)} chars total)")
    else:
        log("[No response captured]")

    log("")
    log(f"Raw lines captured: {result.get('raw_line_count', 0)}")

    # Proof of capture
    if response_a or response_b:
        log("")
        log("PROOF OF CAPTURE:")
        log(f"  Response A length: {len(response_a)} chars")
        log(f"  Response B length: {len(response_b)} chars")
        log(f"  Model A: {result['model_a_name']}")
        log(f"  Model B: {result['model_b_name']}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    command = sys.argv[1].lower()
    prompt = INTEL_PROMPT
    if len(sys.argv) > 2:
        prompt = " ".join(sys.argv[2:])

    if command == "auth":
        session = await phase1_authenticate()
        if session.get("auth_token"):
            log("DONE: Authentication successful. Session saved.")
            log("Run 'python3 total_war_arena.py battle' to start a battle.")
        else:
            log("WARNING: No auth token captured. Check the browser interaction.")
            sys.exit(1)

    elif command == "battle":
        session = load_session()
        if not session:
            log("No saved session found. Running auth phase first...")
            session = await phase1_authenticate()

        if not session or not session.get("auth_token"):
            log("ERROR: Could not authenticate. Aborting.")
            sys.exit(1)

        result = await phase2_battle(session, prompt)
        if result:
            display_results(result)
            record_in_engine(result)
            log("")
            log("DONE")
        else:
            log("Battle failed. Check logs above.")
            sys.exit(1)

    elif command == "full":
        # Full pipeline: auth -> battle -> record
        session = await phase1_authenticate()
        if not session or not session.get("auth_token"):
            log("ERROR: Authentication failed. Aborting.")
            sys.exit(1)

        result = await phase2_battle(session, prompt)
        if result:
            display_results(result)
            record_in_engine(result)
            log("")
            log("DONE")
        else:
            log("Battle failed. Check logs above.")
            sys.exit(1)

    elif command == "status":
        session = load_session()
        if session:
            log("Session found:")
            log(f"  Captured at: {session.get('captured_at')}")
            log(
                f"  Auth token: {'Yes' if session.get('auth_token') else 'No'} ({len(session.get('auth_token', ''))} chars)"
            )
            log(f"  cf_clearance: {'Yes' if session.get('cf_clearance') else 'No'}")
            log(f"  User agent: {session.get('user_agent', 'N/A')[:60]}...")
            if session.get("auth_token"):
                expired = is_token_expired(session["auth_token"])
                decoded = decode_arena_auth_token(session["auth_token"])
                if decoded and decoded.get("expires_at"):
                    exp = datetime.fromtimestamp(
                        int(decoded["expires_at"]), tz=timezone.utc
                    )
                    log(
                        f"  Token expires: {exp.isoformat()} ({'EXPIRED' if expired else 'VALID'})"
                    )
        else:
            log("No session found. Run 'auth' first.")

        # Check results
        if RESULTS_DIR.exists():
            results = list(RESULTS_DIR.glob("battle_*.json"))
            log(f"  Battle results: {len(results)} files")
            for r in sorted(results)[-3:]:
                log(f"    {r.name}")

    else:
        print(f"Unknown command: {command}")
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
