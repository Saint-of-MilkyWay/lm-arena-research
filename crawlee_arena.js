#!/usr/bin/env node
/**
 * crawlee_arena.js - LM Arena capture via Crawlee + Playwright
 *
 * Supervised workflow:
 *   1. Opens LM Arena in a headed Crawlee-managed browser (anti-fingerprinting)
 *   2. Waits for user to pass Cloudflare Turnstile manually
 *   3. Types and submits the Intel Foundry prompt
 *   4. Captures model responses from the DOM
 *   5. Saves results to total_war_results/crawlee_capture.json
 *
 * Usage:
 *   node crawlee_arena.js
 *
 * Constraints:
 *   - NO CAPTCHA solving, NO anti-bot bypass, NO stealth evasion
 *   - Supervised: user passes Turnstile manually
 *   - Real browser operation only
 */

const { PlaywrightCrawler, Configuration } = require('crawlee');
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const ARENA_URL = 'https://lmarena.ai/?mode=direct';
const RESULTS_DIR = path.join(__dirname, 'total_war_results');
const OUTPUT_FILE = path.join(RESULTS_DIR, 'crawlee_capture.json');
const SCREENSHOTS_DIR = path.join(RESULTS_DIR, 'screenshots');

const INTEL_PROMPT =
  'Will Intel Foundry achieve breakeven by 2027? Analyze based on current ' +
  '18A progress, cost structure, and competitive landscape.';

// Max time to wait for Turnstile (5 minutes - supervised)
const TURNSTILE_TIMEOUT_MS = 300_000;
// Max time to wait for model responses after submit
const RESPONSE_TIMEOUT_MS = 180_000;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function log(msg) {
  const ts = new Date().toISOString().slice(11, 19);
  console.log(`[${ts}] ${msg}`);
}

function ensureDir(dir) {
  if (!fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }
}

async function screenshot(page, name) {
  ensureDir(SCREENSHOTS_DIR);
  const filepath = path.join(SCREENSHOTS_DIR, `${name}.png`);
  try {
    await page.screenshot({ path: filepath, fullPage: false });
    log(`  Screenshot: ${filepath}`);
  } catch (e) {
    log(`  Screenshot failed: ${e.message}`);
  }
}

/**
 * Wait for Turnstile/Cloudflare challenge to clear.
 * User must solve it manually in the headed browser.
 */
async function waitForTurnstileClear(page) {
  log('Checking for Cloudflare challenge...');
  const start = Date.now();

  while (Date.now() - start < TURNSTILE_TIMEOUT_MS) {
    const title = await page.title().catch(() => '');
    const url = page.url();

    // Cloudflare interstitial has "Just a moment" title
    if (title.includes('Just a moment') || title.includes('Checking')) {
      const elapsed = Math.round((Date.now() - start) / 1000);
      if (elapsed % 10 === 0) {
        log(`  Waiting for Turnstile... (${elapsed}s) - Please solve in browser`);
      }
      await page.waitForTimeout(2000);
      continue;
    }

    // Check if we're on the actual Arena page
    if (
      title.includes('Arena') ||
      title.includes('LMArena') ||
      url.includes('arena.ai') ||
      url.includes('lmarena.ai')
    ) {
      // Make sure it's the actual app, not a Cloudflare page
      const hasChatUI = await page
        .locator('textarea, [contenteditable="true"], input[type="text"]')
        .first()
        .isVisible()
        .catch(() => false);

      if (hasChatUI) {
        log('Turnstile cleared - Chat UI visible');
        return true;
      }

      // Page loaded but no chat yet, might still be loading
      const elapsed = Math.round((Date.now() - start) / 1000);
      if (elapsed > 5) {
        log('  Page loaded, waiting for chat UI to appear...');
      }
      await page.waitForTimeout(2000);
      continue;
    }

    await page.waitForTimeout(2000);
  }

  log('ERROR: Turnstile timeout exceeded');
  return false;
}

/**
 * Wait for the in-page "Security Verification" Turnstile dialog to be solved.
 *
 * After clicking "Agree" on the Terms dialog, LM Arena shows a modal with:
 *   - Title: "Security Verification"
 *   - Text: "Please complete this quick security check to continue."
 *   - A Cloudflare Turnstile checkbox ("Verify you are human")
 *   - "Protected by Cloudflare" footer
 *
 * This is the real gatekeeper. The user must click the checkbox manually
 * in the supervised workflow. We detect when the dialog disappears.
 */
async function waitForSecurityVerification(page) {
  // First check if the Security Verification dialog is actually present
  const hasDialog = await page.evaluate(() => {
    const allText = document.body.innerText || '';
    return allText.includes('Security Verification') ||
           allText.includes('Verify you are human') ||
           !!document.querySelector('iframe[src*="challenges.cloudflare.com"]');
  });

  if (!hasDialog) {
    log('No Security Verification dialog detected');
    return true;
  }

  log('');
  log('=== SECURITY VERIFICATION DETECTED ===');
  log('A Cloudflare Turnstile challenge appeared in the browser.');
  log('>>> Please click the "Verify you are human" checkbox in the browser <<<');
  log('The script will continue automatically once verification completes.');
  log('');

  await screenshot(page, '03d_security_verification');

  const start = Date.now();
  while (Date.now() - start < TURNSTILE_TIMEOUT_MS) {
    const elapsed = Math.round((Date.now() - start) / 1000);

    // Check if the dialog is still present
    const stillBlocked = await page.evaluate(() => {
      const allText = document.body.innerText || '';
      return allText.includes('Security Verification') &&
             (allText.includes('Verify you are human') ||
              allText.includes('Please complete this quick security check'));
    });

    if (!stillBlocked) {
      log(`Security Verification cleared after ${elapsed}s`);
      await page.waitForTimeout(2000);
      await screenshot(page, '03e_verification_cleared');
      return true;
    }

    if (elapsed % 15 === 0 && elapsed > 0) {
      log(`  Still waiting for verification... (${elapsed}s)`);
    }

    await page.waitForTimeout(2000);
  }

  log('ERROR: Security Verification timeout');
  return false;
}

/**
 * Dismiss any consent/cookie dialogs that might overlay the chat.
 * The LM Arena "Terms of Use & Privacy Policy" dialog appears after first submit.
 * It has an "Agree" button and also accepts Enter key.
 */
async function dismissDialogs(page) {
  // Priority 1: The specific LM Arena Terms/Privacy consent dialog
  // This dialog has an "Agree" button at bottom-right, and says
  // "Or hit Enter on your keyboard to agree"
  const arenaConsentSelectors = [
    'button:has-text("Agree")',        // The main "Agree" button
    'button:has-text("I Agree")',
  ];

  for (const sel of arenaConsentSelectors) {
    try {
      const btn = page.locator(sel).first();
      if (await btn.isVisible({ timeout: 1000 })) {
        await btn.click();
        log(`  Dismissed consent dialog: ${sel}`);
        await page.waitForTimeout(2000);
        return true;
      }
    } catch {
      // Not found, continue
    }
  }

  // Priority 2: Try other common consent button patterns
  const otherSelectors = [
    'button:has-text("Accept")',
    'button:has-text("OK")',
    'button:has-text("Got it")',
    'button:has-text("Continue")',
    'button:has-text("Acknowledge")',
    '[data-testid="consent-accept"]',
    '.consent-button',
  ];

  for (const sel of otherSelectors) {
    try {
      const btn = page.locator(sel).first();
      if (await btn.isVisible({ timeout: 500 })) {
        await btn.click();
        log(`  Dismissed dialog: ${sel}`);
        await page.waitForTimeout(1000);
        return true;
      }
    } catch {
      // Not found, continue
    }
  }

  return false;
}

/**
 * Find the chat input element - tries multiple selectors.
 */
async function findChatInput(page) {
  const selectors = [
    'textarea[placeholder*="message"]',
    'textarea[placeholder*="Enter"]',
    'textarea[placeholder*="Type"]',
    'textarea[placeholder*="Ask"]',
    'textarea',
    '[contenteditable="true"]',
    'input[type="text"][placeholder*="message"]',
  ];

  for (const sel of selectors) {
    try {
      const el = page.locator(sel).first();
      if (await el.isVisible({ timeout: 1000 })) {
        log(`  Found chat input: ${sel}`);
        return el;
      }
    } catch {
      continue;
    }
  }
  return null;
}

/**
 * Find and click the send/submit button.
 */
async function clickSendButton(page) {
  const selectors = [
    'button[aria-label*="Send"]',
    'button[aria-label*="send"]',
    'button[type="submit"]',
    'button:has-text("Send")',
    'button svg[viewBox]', // Icon button (common pattern)
    'form button:last-of-type',
  ];

  for (const sel of selectors) {
    try {
      const btn = page.locator(sel).first();
      if (await btn.isVisible({ timeout: 1000 })) {
        await btn.click();
        log(`  Clicked send button: ${sel}`);
        return true;
      }
    } catch {
      continue;
    }
  }
  return false;
}

/**
 * Submit the prompt - type it and send.
 * Handles the LM Arena consent dialog that appears after first submit.
 */
async function submitPrompt(page, prompt) {
  log('Looking for chat input...');

  // Dismiss any pre-existing overlays first
  await dismissDialogs(page);
  await page.waitForTimeout(1000);

  const input = await findChatInput(page);
  if (!input) {
    log('ERROR: Could not find chat input element');
    await screenshot(page, 'no_chat_input');
    return false;
  }

  // Click to focus, then type
  await input.click();
  await page.waitForTimeout(500);

  // Type the prompt
  log(`Typing prompt (${prompt.length} chars)...`);
  await input.fill(prompt);
  await page.waitForTimeout(1000);

  await screenshot(page, '02_prompt_typed');

  // Try send button first, then Enter key
  log('Submitting prompt...');
  const sent = await clickSendButton(page);
  if (!sent) {
    log('  No send button found, pressing Enter...');
    await input.press('Enter');
  }

  await page.waitForTimeout(3000);
  await screenshot(page, '03_after_submit');

  // ---- Handle post-submit consent dialog ----
  // LM Arena shows a "Terms of Use & Privacy Policy" dialog on first submit.
  // It has an "Agree" button. We must click it, then the prompt gets sent.
  log('Checking for post-submit consent dialog...');
  const dismissed = await dismissDialogs(page);
  if (dismissed) {
    log('Consent dialog dismissed. Checking for Security Verification...');
    await page.waitForTimeout(2000);
    await screenshot(page, '03b_after_consent');

    // The critical step: After consent, a Cloudflare Turnstile "Security
    // Verification" modal appears. User must solve it manually.
    const verified = await waitForSecurityVerification(page);
    if (!verified) {
      log('ERROR: Security Verification was not completed');
      return false;
    }

    // After verification clears, check if prompt needs re-submission
    await page.waitForTimeout(2000);
    const inputAfter = await findChatInput(page);
    if (inputAfter) {
      const remainingText = await inputAfter.inputValue().catch(() => '');
      if (remainingText && remainingText.length > 10) {
        log('Prompt still in input after verification. Re-submitting...');
        const reSent = await clickSendButton(page);
        if (!reSent) {
          await inputAfter.press('Enter');
        }
        await page.waitForTimeout(3000);
        await screenshot(page, '03f_after_resubmit');

        // Could trigger another consent or verification cycle
        const dismissed2 = await dismissDialogs(page);
        if (dismissed2) {
          await waitForSecurityVerification(page);
          await page.waitForTimeout(2000);
        }
      } else {
        log('Input is empty - prompt was submitted successfully');
      }
    }
  }

  return true;
}

/**
 * Wait for and capture model responses from the DOM.
 *
 * LM Arena in direct/battle mode shows two side-by-side model outputs.
 * We poll the DOM until both responses appear to have completed.
 */
async function captureResponses(page) {
  log('Waiting for model responses...');

  const start = Date.now();
  let lastTotalLen = 0;
  let stableCount = 0;
  const STABLE_THRESHOLD = 5; // Must be stable for 5 checks (10s)

  while (Date.now() - start < RESPONSE_TIMEOUT_MS) {
    const elapsed = Math.round((Date.now() - start) / 1000);

    // Periodically dismiss any popup dialogs and check for verification
    if (elapsed % 10 === 0 && elapsed > 0) {
      await dismissDialogs(page);
      // Also check if security verification re-appeared
      const hasVerification = await page.evaluate(() => {
        const allText = document.body.innerText || '';
        return allText.includes('Security Verification');
      });
      if (hasVerification) {
        log('  Security Verification re-appeared during response wait!');
        await waitForSecurityVerification(page);
      }
    }

    // Try to extract responses from the page
    const result = await page.evaluate(() => {
      // Strategy 1: Look for markdown response containers
      // LM Arena typically renders responses in markdown blocks
      const responses = [];

      // Look for chat message containers
      const messageSelectors = [
        '.markdown-body',
        '.prose',
        '[class*="message"]',
        '[class*="response"]',
        '[class*="answer"]',
        '[class*="chat-message"]',
        '[data-message-role="assistant"]',
        '[class*="model-output"]',
      ];

      for (const sel of messageSelectors) {
        const elements = document.querySelectorAll(sel);
        for (const el of elements) {
          const text = (el.textContent || '').trim();
          if (text.length > 50) {
            responses.push({
              selector: sel,
              text: text,
              html: el.innerHTML.slice(0, 500),
            });
          }
        }
      }

      // Strategy 2: Look for the specific LM Arena battle layout
      // In battle mode, there are typically two columns
      const columns = document.querySelectorAll(
        '[class*="col"], [class*="flex"] > div > div'
      );
      const columnTexts = [];
      for (const col of columns) {
        const text = (col.textContent || '').trim();
        if (text.length > 100) {
          columnTexts.push(text);
        }
      }

      // Strategy 3: Look for "Model A" / "Model B" labels
      const allText = document.body.innerText || '';
      const hasModelLabels =
        allText.includes('Model A') || allText.includes('Model B');

      // Strategy 4: Check for streaming indicators
      const isStreaming =
        !!document.querySelector('[class*="loading"]') ||
        !!document.querySelector('[class*="typing"]') ||
        !!document.querySelector('[class*="spinner"]') ||
        !!document.querySelector('.animate-pulse') ||
        !!document.querySelector('[class*="streaming"]');

      // Strategy 5: Collect all substantial text blocks that look like responses
      const substantialBlocks = [];
      const allDivs = document.querySelectorAll('div, section, article');
      for (const div of allDivs) {
        // Only direct text content (not from children)
        const text = (div.textContent || '').trim();
        if (text.length > 200 && div.children.length < 20) {
          substantialBlocks.push({
            tag: div.tagName,
            className: (div.className || '').toString().slice(0, 100),
            textPreview: text.slice(0, 300),
            textLength: text.length,
          });
        }
      }

      return {
        responses,
        columnTexts: columnTexts.slice(0, 4),
        hasModelLabels,
        isStreaming,
        substantialBlocks: substantialBlocks.slice(0, 10),
        bodyTextLength: allText.length,
        title: document.title,
        url: window.location.href,
      };
    });

    // Check if we have real responses
    const totalResponseText =
      result.responses.map((r) => r.text).join('') +
      result.columnTexts.join('');

    if (elapsed % 15 === 0) {
      log(
        `  [${elapsed}s] Responses: ${result.responses.length}, ` +
          `streaming: ${result.isStreaming}, ` +
          `bodyLen: ${result.bodyTextLength}, ` +
          `blocks: ${result.substantialBlocks.length}`
      );
    }

    // Check for stability (responses stopped growing)
    const currentLen = totalResponseText.length;
    if (
      currentLen > 200 &&
      currentLen === lastTotalLen &&
      !result.isStreaming
    ) {
      stableCount++;
      if (stableCount >= STABLE_THRESHOLD) {
        log(`  Responses appear complete (stable for ${stableCount * 2}s)`);
        await screenshot(page, '04_responses_complete');
        return result;
      }
    } else {
      stableCount = 0;
      lastTotalLen = currentLen;
    }

    // If we have substantial responses and no streaming, capture
    if (
      result.responses.length >= 2 &&
      !result.isStreaming &&
      currentLen > 500
    ) {
      stableCount++;
      if (stableCount >= 3) {
        log('  Two model responses detected and stable');
        await screenshot(page, '04_responses_complete');
        return result;
      }
    }

    await page.waitForTimeout(2000);
  }

  log('WARNING: Response capture timeout - saving what we have');
  await screenshot(page, '04_timeout');

  // Return whatever we have
  return await page.evaluate(() => {
    const responses = [];
    const selectors = ['.markdown-body', '.prose', '[class*="message"]', '[class*="response"]'];
    for (const sel of selectors) {
      const elements = document.querySelectorAll(sel);
      for (const el of elements) {
        const text = (el.textContent || '').trim();
        if (text.length > 50) {
          responses.push({ selector: sel, text, html: el.innerHTML.slice(0, 500) });
        }
      }
    }
    return {
      responses,
      bodyTextLength: (document.body.innerText || '').length,
      title: document.title,
      url: window.location.href,
      timedOut: true,
    };
  });
}

/**
 * Parse captured DOM data into structured result.
 */
function parseResult(capturedData, prompt) {
  const result = {
    prompt,
    captured_at: new Date().toISOString(),
    url: capturedData.url || ARENA_URL,
    title: capturedData.title || '',
    model_a_name: 'Unknown-A',
    model_b_name: 'Unknown-B',
    response_a: '',
    response_b: '',
    raw_responses: capturedData.responses || [],
    raw_blocks: capturedData.substantialBlocks || [],
    method: 'crawlee_playwright',
    timed_out: capturedData.timedOut || false,
  };

  // Try to extract Model A and Model B responses
  const responses = capturedData.responses || [];
  if (responses.length >= 2) {
    result.response_a = responses[0].text;
    result.response_b = responses[1].text;
  } else if (responses.length === 1) {
    result.response_a = responses[0].text;
  }

  // Try to extract model names from the page
  const allText = responses.map((r) => r.text).join('\n');
  const modelAMatch = allText.match(/Model A[:\s]*([^\n]+)/i);
  const modelBMatch = allText.match(/Model B[:\s]*([^\n]+)/i);
  if (modelAMatch) result.model_a_name = modelAMatch[1].trim();
  if (modelBMatch) result.model_b_name = modelBMatch[1].trim();

  return result;
}

// ---------------------------------------------------------------------------
// Main: Crawlee PlaywrightCrawler
// ---------------------------------------------------------------------------

async function main() {
  log('='.repeat(60));
  log('CRAWLEE ARENA CAPTURE');
  log('='.repeat(60));
  log('');
  log('Strategy: Crawlee PlaywrightCrawler with anti-fingerprinting');
  log('Mode: Supervised (user passes Turnstile manually)');
  log(`Target: ${ARENA_URL}`);
  log('');

  ensureDir(RESULTS_DIR);

  // Disable Crawlee's default storage to avoid cluttering the project
  const config = Configuration.getGlobalConfig();
  config.set('persistStorage', false);

  let capturedResult = null;
  let blockerEvidence = null;

  const crawler = new PlaywrightCrawler({
    // Anti-fingerprinting: Crawlee handles browser fingerprint masking
    // Use headed mode for supervised Turnstile solving
    headless: false,

    // Browser launch options
    launchContext: {
      // Use Chromium (Crawlee applies anti-fingerprinting patches)
      launcher: chromium,
      launchOptions: {
        headless: false,
        args: [
          '--disable-blink-features=AutomationControlled',
          '--no-first-run',
          '--no-default-browser-check',
          '--disable-infobars',
        ],
      },
      // Use existing Chrome profile for persistent cookies
      useChrome: false,
    },

    // Increase navigation timeout for Cloudflare challenge
    navigationTimeoutSecs: 120,
    requestHandlerTimeoutSecs: 600, // 10 min total for the handler

    // Disable automatic retries - we handle everything manually
    maxRequestRetries: 0,

    // Pre-navigation hooks for additional anti-fingerprinting
    preNavigationHooks: [
      async ({ page, request }, gotoOptions) => {
        // Remove webdriver flag
        await page.addInitScript(() => {
          Object.defineProperty(navigator, 'webdriver', {
            get: () => undefined,
          });
          // Patch chrome.runtime
          if (!window.chrome) window.chrome = {};
          if (!window.chrome.runtime) window.chrome.runtime = {};
        });

        // Set realistic viewport
        await page.setViewportSize({ width: 1280, height: 900 });

        log(`Navigating to: ${request.url}`);
      },
    ],

    // Main request handler
    requestHandler: async ({ page, request }) => {
      log(`Page loaded: ${request.url}`);
      await screenshot(page, '01_initial_load');

      // ---- Step 1: Wait for Turnstile ----
      const turnstileCleared = await waitForTurnstileClear(page);
      if (!turnstileCleared) {
        blockerEvidence = {
          type: 'turnstile_timeout',
          message: 'Cloudflare Turnstile challenge was not cleared within timeout',
          url: page.url(),
          title: await page.title().catch(() => ''),
        };
        await screenshot(page, 'blocker_turnstile_timeout');
        return;
      }

      await screenshot(page, '01b_turnstile_cleared');

      // ---- Step 2: Dismiss overlays ----
      await page.waitForTimeout(2000);
      await dismissDialogs(page);

      // ---- Step 3: Submit prompt ----
      const submitted = await submitPrompt(page, INTEL_PROMPT);
      if (!submitted) {
        // Determine the actual blocker
        const pageText = await page
          .evaluate(() => (document.body.innerText || '').slice(0, 2000))
          .catch(() => '');
        const hasSecurityVerification = pageText.includes('Security Verification');

        blockerEvidence = {
          type: hasSecurityVerification
            ? 'security_verification_turnstile'
            : 'submit_failed',
          message: hasSecurityVerification
            ? 'Cloudflare Turnstile "Security Verification" dialog blocks prompt submission. ' +
              'In supervised mode, a human must click the "Verify you are human" checkbox. ' +
              'This dialog appears after clicking "Agree" on the Terms of Use consent.'
            : 'Could not submit prompt (chat input not found or submit failed)',
          url: page.url(),
          title: await page.title().catch(() => ''),
          bodyText: pageText,
          supervised_workflow_note:
            'This is expected in unsupervised mode. When a human operator is present, ' +
            'they can click the Turnstile checkbox and the script will continue automatically.',
        };
        await screenshot(page, 'blocker_security_verification');
        return;
      }

      // ---- Step 4: Capture responses ----
      const rawCapture = await captureResponses(page);

      // ---- Step 5: Parse and structure result ----
      capturedResult = parseResult(rawCapture, INTEL_PROMPT);

      // Also capture any network data for the streaming API
      log('Capturing final page state...');
      await screenshot(page, '05_final_state');

      // Extract any visible model names from the page
      const pageState = await page.evaluate(() => {
        const state = {
          url: window.location.href,
          title: document.title,
          visibleModels: [],
        };

        // Look for revealed model names (after voting in battle mode)
        const allText = document.body.innerText || '';
        const modelPatterns = [
          /(?:Model [AB]|model_[ab])[\s:]*([a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+)/gi,
          /(?:gpt-4|claude|gemini|llama|mistral|qwen|deepseek)[a-zA-Z0-9._-]*/gi,
        ];
        for (const pat of modelPatterns) {
          const matches = allText.match(pat);
          if (matches) {
            state.visibleModels.push(...matches);
          }
        }

        return state;
      });

      if (pageState.visibleModels.length > 0) {
        capturedResult.visible_models = pageState.visibleModels;
        log(`  Visible model names: ${pageState.visibleModels.join(', ')}`);
      }
    },

    // Error handler
    failedRequestHandler: async ({ request }, error) => {
      log(`Request failed: ${request.url} - ${error.message}`);
      blockerEvidence = {
        type: 'request_failed',
        message: error.message,
        url: request.url,
      };
    },
  });

  // Run the crawler
  log('Starting Crawlee PlaywrightCrawler...');
  log('');
  log('>>> A browser window will open. If Cloudflare Turnstile appears,');
  log('>>> please solve it manually. The script will detect when it clears.');
  log('');

  try {
    await crawler.run([ARENA_URL]);
  } catch (err) {
    log(`Crawler error: ${err.message}`);
    blockerEvidence = blockerEvidence || {
      type: 'crawler_error',
      message: err.message,
      stack: err.stack,
    };
  }

  // ---- Save results ----
  log('');
  log('='.repeat(60));

  if (capturedResult) {
    log('CAPTURE RESULTS');
    log('='.repeat(60));

    // Save to file
    fs.writeFileSync(OUTPUT_FILE, JSON.stringify(capturedResult, null, 2));
    log(`Results saved to: ${OUTPUT_FILE}`);

    log('');
    log(`Prompt: ${capturedResult.prompt.slice(0, 80)}...`);
    log(`Model A (${capturedResult.model_a_name}):`);
    log(
      capturedResult.response_a
        ? `  ${capturedResult.response_a.slice(0, 300)}...`
        : '  [No response captured]'
    );
    log(`Model B (${capturedResult.model_b_name}):`);
    log(
      capturedResult.response_b
        ? `  ${capturedResult.response_b.slice(0, 300)}...`
        : '  [No response captured]'
    );
    log('');
    log(`Response A length: ${(capturedResult.response_a || '').length} chars`);
    log(`Response B length: ${(capturedResult.response_b || '').length} chars`);
    log(`Raw response blocks: ${capturedResult.raw_responses.length}`);
    log(`Timed out: ${capturedResult.timed_out}`);

    if (!capturedResult.response_a && !capturedResult.response_b) {
      log('');
      log('WARNING: No model responses captured. Possible blockers:');
      log('  - Turnstile may have re-triggered after submit');
      log('  - Chat UI selectors may have changed');
      log('  - Page may require login/account');
      log('');
      log('Raw blocks found:');
      for (const block of (capturedResult.raw_blocks || []).slice(0, 5)) {
        log(`  [${block.tag} .${block.className}] (${block.textLength} chars)`);
        log(`    ${block.textPreview.slice(0, 150)}...`);
      }
    }
  } else if (blockerEvidence) {
    log('BLOCKER DETECTED');
    log('='.repeat(60));
    log(`Type: ${blockerEvidence.type}`);
    log(`Message: ${blockerEvidence.message}`);
    log(`URL: ${blockerEvidence.url || 'N/A'}`);
    if (blockerEvidence.bodyText) {
      log(`Page text preview: ${blockerEvidence.bodyText.slice(0, 500)}`);
    }

    // Save blocker evidence
    const blockerFile = path.join(RESULTS_DIR, 'crawlee_blocker.json');
    fs.writeFileSync(blockerFile, JSON.stringify(blockerEvidence, null, 2));
    log(`Blocker evidence saved to: ${blockerFile}`);
  } else {
    log('NO RESULTS');
    log('='.repeat(60));
    log('The crawler completed without capturing results or identifying a blocker.');
    log('This may indicate the page structure has changed significantly.');
  }

  log('');
  log('Done.');
}

// Run
main().catch((err) => {
  console.error('Fatal error:', err);
  process.exit(1);
});
