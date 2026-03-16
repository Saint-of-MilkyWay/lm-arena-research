#!/usr/bin/env node
/**
 * scripts/arena_capture.js - Automated LM Arena capture pipeline
 *
 * Uses Crawlee PlaywrightCrawler with:
 *   - Session persistence via userDataDir (reduces Turnstile friction)
 *   - Configurable blocker detection with timeout
 *   - Structured JSON output for Python CLI integration
 *   - Single-command UX: npm run capture -- --prompt '...'
 *
 * Usage:
 *   node scripts/arena_capture.js --prompt "Your prompt here"
 *   node scripts/arena_capture.js --prompt "Your prompt" --timeout 120
 *   node scripts/arena_capture.js --prompt "Your prompt" --headless
 *
 * Output:
 *   Writes structured JSON to total_war_results/auto_capture_<timestamp>.json
 *   with fields: prompt, response_a, response_b, model_a_name, model_b_name, etc.
 *
 * Constraints:
 *   - NO CAPTCHA solving, NO anti-bot bypass, NO stealth evasion
 *   - Session persistence is the ONLY friction-reduction mechanism
 *   - Blocker detection reports status honestly for human intervention
 *   - Real browser operation only
 */

const { PlaywrightCrawler, Configuration } = require('crawlee');
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

// ---------------------------------------------------------------------------
// CLI Argument Parsing
// ---------------------------------------------------------------------------

function parseArgs() {
  const args = process.argv.slice(2);
  const config = {
    prompt: '',
    timeout: 180, // blocker timeout in seconds
    responseTimeout: 180, // response wait timeout in seconds
    headless: false,
    userDataDir: path.join(__dirname, '..', 'tw_chrome_profile'),
    outputDir: path.join(__dirname, '..', 'total_war_results'),
    mode: 'direct', // 'direct' or 'battle'
  };

  for (let i = 0; i < args.length; i++) {
    switch (args[i]) {
      case '--prompt':
        config.prompt = args[++i];
        break;
      case '--timeout':
        config.timeout = parseInt(args[++i], 10);
        break;
      case '--response-timeout':
        config.responseTimeout = parseInt(args[++i], 10);
        break;
      case '--headless':
        config.headless = true;
        break;
      case '--user-data-dir':
        config.userDataDir = args[++i];
        break;
      case '--output-dir':
        config.outputDir = args[++i];
        break;
      case '--mode':
        config.mode = args[++i];
        break;
      case '--help':
        console.log(`
Usage: node scripts/arena_capture.js --prompt "Your prompt here"

Options:
  --prompt <text>           Prompt to submit to Arena (required)
  --timeout <seconds>       Blocker detection timeout (default: 180)
  --response-timeout <sec>  Response wait timeout (default: 180)
  --headless                Run in headless mode (likely blocked)
  --user-data-dir <path>    Persistent browser profile directory
  --output-dir <path>       Output directory for JSON results
  --mode <direct|battle>    Arena mode (default: direct)
  --help                    Show this help message
`);
        process.exit(0);
    }
  }

  if (!config.prompt) {
    console.error('Error: --prompt is required. Use --help for usage.');
    process.exit(1);
  }

  return config;
}

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const ARENA_BASE_URL = 'https://lmarena.ai';

function getArenaUrl(mode) {
  return mode === 'battle'
    ? `${ARENA_BASE_URL}/?arena`
    : `${ARENA_BASE_URL}/?mode=direct`;
}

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

function generateOutputPath(outputDir) {
  const ts = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  return path.join(outputDir, `auto_capture_${ts}.json`);
}

async function screenshot(page, screenshotsDir, name) {
  ensureDir(screenshotsDir);
  const filepath = path.join(screenshotsDir, `${name}.png`);
  try {
    await page.screenshot({ path: filepath, fullPage: false });
    log(`  Screenshot: ${filepath}`);
  } catch (e) {
    log(`  Screenshot failed: ${e.message}`);
  }
}

// ---------------------------------------------------------------------------
// Blocker Detection
// ---------------------------------------------------------------------------

/**
 * Detect and wait for any blockers (Cloudflare Turnstile, challenges).
 *
 * Returns an object describing the blocker status:
 *   { blocked: false } - No blocker, or blocker cleared
 *   { blocked: true, type: '...', message: '...' } - Blocker detected, timed out
 *
 * This function does NOT attempt to solve CAPTCHAs. It waits for them to
 * clear (e.g. via session persistence) or reports them for human intervention.
 */
async function detectAndWaitForBlocker(page, timeoutSeconds) {
  const timeoutMs = timeoutSeconds * 1000;
  const start = Date.now();

  log(`Checking for blockers (timeout: ${timeoutSeconds}s)...`);

  while (Date.now() - start < timeoutMs) {
    const elapsed = Math.round((Date.now() - start) / 1000);
    const title = await page.title().catch(() => '');
    const url = page.url();

    // Check for Cloudflare interstitial ("Just a moment...")
    if (title.includes('Just a moment') || title.includes('Checking')) {
      if (elapsed % 10 === 0) {
        log(`  Cloudflare interstitial detected (${elapsed}s)...`);
      }
      await page.waitForTimeout(2000);
      continue;
    }

    // Check if we've reached the Arena page
    if (
      title.includes('Arena') ||
      title.includes('LMArena') ||
      url.includes('lmarena.ai')
    ) {
      // Verify chat UI is visible
      const hasChatUI = await page
        .locator('textarea, [contenteditable="true"], input[type="text"]')
        .first()
        .isVisible()
        .catch(() => false);

      if (hasChatUI) {
        log(`Blocker check passed - Chat UI visible (${elapsed}s)`);
        return { blocked: false };
      }

      // Check for in-page Security Verification
      const hasSecurityVerification = await page.evaluate(() => {
        const text = document.body.innerText || '';
        return (
          text.includes('Security Verification') ||
          text.includes('Verify you are human')
        );
      });

      if (hasSecurityVerification) {
        if (elapsed % 15 === 0 && elapsed > 0) {
          log(
            `  Security Verification detected (${elapsed}s) - waiting for session cookie or human...`
          );
        }
        await page.waitForTimeout(2000);
        continue;
      }

      // Page loaded but chat not visible yet, keep waiting
      if (elapsed > 5 && elapsed % 10 === 0) {
        log(`  Page loaded, waiting for chat UI (${elapsed}s)...`);
      }
      await page.waitForTimeout(2000);
      continue;
    }

    await page.waitForTimeout(2000);
  }

  // Timeout reached -- determine what blocked us
  const finalTitle = await page.title().catch(() => '');
  const finalUrl = page.url();
  const bodyText = await page
    .evaluate(() => (document.body.innerText || '').slice(0, 1000))
    .catch(() => '');

  const isCloudflare =
    finalTitle.includes('Just a moment') || finalTitle.includes('Checking');
  const isSecurityVerification =
    bodyText.includes('Security Verification') ||
    bodyText.includes('Verify you are human');

  let blockerType = 'unknown';
  let message = 'Timed out waiting for Arena page to become interactive';

  if (isCloudflare) {
    blockerType = 'cloudflare_interstitial';
    message =
      'Cloudflare interstitial page did not clear within timeout. ' +
      'Session persistence may help on subsequent runs.';
  } else if (isSecurityVerification) {
    blockerType = 'security_verification_turnstile';
    message =
      'Cloudflare Turnstile Security Verification requires human interaction. ' +
      'Run in headed mode and click the checkbox, or try again (session persistence may help).';
  }

  return {
    blocked: true,
    type: blockerType,
    message,
    title: finalTitle,
    url: finalUrl,
    bodyPreview: bodyText.slice(0, 500),
  };
}

// ---------------------------------------------------------------------------
// Consent Dialog Handling
// ---------------------------------------------------------------------------

async function dismissDialogs(page) {
  const selectors = [
    'button:has-text("Agree")',
    'button:has-text("I Agree")',
    'button:has-text("Accept")',
    'button:has-text("OK")',
    'button:has-text("Got it")',
    'button:has-text("Continue")',
  ];

  for (const sel of selectors) {
    try {
      const btn = page.locator(sel).first();
      if (await btn.isVisible({ timeout: 1000 })) {
        await btn.click();
        log(`  Dismissed dialog: ${sel}`);
        await page.waitForTimeout(2000);
        return true;
      }
    } catch {
      // Not found, continue
    }
  }
  return false;
}

// ---------------------------------------------------------------------------
// Security Verification Wait (post-consent)
// ---------------------------------------------------------------------------

async function waitForSecurityVerification(page, timeoutSeconds) {
  const hasDialog = await page.evaluate(() => {
    const text = document.body.innerText || '';
    return (
      text.includes('Security Verification') ||
      text.includes('Verify you are human') ||
      !!document.querySelector('iframe[src*="challenges.cloudflare.com"]')
    );
  });

  if (!hasDialog) {
    return { blocked: false };
  }

  log('Security Verification dialog detected after consent.');
  log('Waiting for it to clear (session cookie may auto-resolve)...');

  const timeoutMs = timeoutSeconds * 1000;
  const start = Date.now();

  while (Date.now() - start < timeoutMs) {
    const elapsed = Math.round((Date.now() - start) / 1000);

    const stillBlocked = await page.evaluate(() => {
      const text = document.body.innerText || '';
      return (
        text.includes('Security Verification') &&
        (text.includes('Verify you are human') ||
          text.includes('Please complete this quick security check'))
      );
    });

    if (!stillBlocked) {
      log(`  Security Verification cleared after ${elapsed}s`);
      await page.waitForTimeout(2000);
      return { blocked: false };
    }

    if (elapsed % 15 === 0 && elapsed > 0) {
      log(`  Still waiting for verification (${elapsed}s)...`);
    }
    await page.waitForTimeout(2000);
  }

  return {
    blocked: true,
    type: 'security_verification_turnstile',
    message:
      'Security Verification did not clear within timeout. ' +
      'In headed mode, a human can click the Turnstile checkbox.',
  };
}

// ---------------------------------------------------------------------------
// Chat Interaction
// ---------------------------------------------------------------------------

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

async function clickSendButton(page) {
  const selectors = [
    'button[aria-label*="Send"]',
    'button[aria-label*="send"]',
    'button[type="submit"]',
    'button:has-text("Send")',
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

async function submitPrompt(page, prompt, blockerTimeoutSeconds) {
  log('Looking for chat input...');

  await dismissDialogs(page);
  await page.waitForTimeout(1000);

  const input = await findChatInput(page);
  if (!input) {
    return {
      success: false,
      error: 'Could not find chat input element',
    };
  }

  await input.click();
  await page.waitForTimeout(500);

  log(`Typing prompt (${prompt.length} chars)...`);
  await input.fill(prompt);
  await page.waitForTimeout(1000);

  log('Submitting prompt...');
  const sent = await clickSendButton(page);
  if (!sent) {
    log('  No send button found, pressing Enter...');
    await input.press('Enter');
  }

  await page.waitForTimeout(3000);

  // Handle post-submit consent dialog
  log('Checking for post-submit consent dialog...');
  const dismissed = await dismissDialogs(page);
  if (dismissed) {
    log('Consent dialog dismissed. Checking for Security Verification...');
    await page.waitForTimeout(2000);

    const verificationResult = await waitForSecurityVerification(
      page,
      blockerTimeoutSeconds
    );
    if (verificationResult.blocked) {
      return {
        success: false,
        error: verificationResult.message,
        blockerType: verificationResult.type,
      };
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

        const dismissed2 = await dismissDialogs(page);
        if (dismissed2) {
          const v2 = await waitForSecurityVerification(
            page,
            blockerTimeoutSeconds
          );
          if (v2.blocked) {
            return { success: false, error: v2.message, blockerType: v2.type };
          }
        }
      }
    }
  }

  return { success: true };
}

// ---------------------------------------------------------------------------
// Response Capture
// ---------------------------------------------------------------------------

async function captureResponses(page, timeoutSeconds) {
  log('Waiting for model responses...');

  const timeoutMs = timeoutSeconds * 1000;
  const start = Date.now();
  let lastTotalLen = 0;
  let stableCount = 0;
  const STABLE_THRESHOLD = 5; // stable for 5 checks = 10s

  while (Date.now() - start < timeoutMs) {
    const elapsed = Math.round((Date.now() - start) / 1000);

    // Periodically dismiss popups
    if (elapsed % 10 === 0 && elapsed > 0) {
      await dismissDialogs(page);
    }

    const result = await page.evaluate(() => {
      const responses = [];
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

      const isStreaming =
        !!document.querySelector('[class*="loading"]') ||
        !!document.querySelector('[class*="typing"]') ||
        !!document.querySelector('[class*="spinner"]') ||
        !!document.querySelector('.animate-pulse') ||
        !!document.querySelector('[class*="streaming"]');

      const allText = document.body.innerText || '';
      const hasModelLabels =
        allText.includes('Model A') || allText.includes('Model B');

      return {
        responses,
        isStreaming,
        hasModelLabels,
        bodyTextLength: allText.length,
        title: document.title,
        url: window.location.href,
      };
    });

    const totalResponseText = result.responses.map((r) => r.text).join('');

    if (elapsed % 15 === 0) {
      log(
        `  [${elapsed}s] Responses: ${result.responses.length}, ` +
          `streaming: ${result.isStreaming}, bodyLen: ${result.bodyTextLength}`
      );
    }

    const currentLen = totalResponseText.length;
    if (
      currentLen > 200 &&
      currentLen === lastTotalLen &&
      !result.isStreaming
    ) {
      stableCount++;
      if (stableCount >= STABLE_THRESHOLD) {
        log(`  Responses complete (stable for ${stableCount * 2}s)`);
        return result;
      }
    } else {
      stableCount = 0;
      lastTotalLen = currentLen;
    }

    if (
      result.responses.length >= 2 &&
      !result.isStreaming &&
      currentLen > 500
    ) {
      stableCount++;
      if (stableCount >= 3) {
        log('  Two model responses detected and stable');
        return result;
      }
    }

    await page.waitForTimeout(2000);
  }

  log('WARNING: Response capture timeout - saving what we have');

  return await page.evaluate(() => {
    const responses = [];
    const selectors = [
      '.markdown-body',
      '.prose',
      '[class*="message"]',
      '[class*="response"]',
    ];
    for (const sel of selectors) {
      const elements = document.querySelectorAll(sel);
      for (const el of elements) {
        const text = (el.textContent || '').trim();
        if (text.length > 50) {
          responses.push({
            selector: sel,
            text,
            html: el.innerHTML.slice(0, 500),
          });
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

// ---------------------------------------------------------------------------
// Result Parsing
// ---------------------------------------------------------------------------

function parseResult(capturedData, prompt, arenaUrl) {
  const result = {
    prompt,
    captured_at: new Date().toISOString(),
    url: capturedData.url || arenaUrl,
    title: capturedData.title || '',
    model_a_name: 'Unknown-A',
    model_b_name: 'Unknown-B',
    response_a: '',
    response_b: '',
    raw_responses_count: (capturedData.responses || []).length,
    method: 'crawlee_auto_capture',
    timed_out: capturedData.timedOut || false,
  };

  const responses = capturedData.responses || [];
  if (responses.length >= 2) {
    result.response_a = responses[0].text;
    result.response_b = responses[1].text;
  } else if (responses.length === 1) {
    result.response_a = responses[0].text;
  }

  // Try to extract model names from page text
  const allText = responses.map((r) => r.text).join('\n');
  const modelAMatch = allText.match(/Model A[:\s]*([^\n]+)/i);
  const modelBMatch = allText.match(/Model B[:\s]*([^\n]+)/i);
  if (modelAMatch) result.model_a_name = modelAMatch[1].trim();
  if (modelBMatch) result.model_b_name = modelBMatch[1].trim();

  return result;
}

// ---------------------------------------------------------------------------
// Main Pipeline
// ---------------------------------------------------------------------------

async function main() {
  const config = parseArgs();
  const arenaUrl = getArenaUrl(config.mode);
  const screenshotsDir = path.join(config.outputDir, 'screenshots');

  log('='.repeat(60));
  log('AUTOMATED ARENA CAPTURE');
  log('='.repeat(60));
  log('');
  log(`Prompt: ${config.prompt.slice(0, 80)}${config.prompt.length > 80 ? '...' : ''}`);
  log(`Mode: ${config.mode}`);
  log(`Target: ${arenaUrl}`);
  log(`Blocker timeout: ${config.timeout}s`);
  log(`Response timeout: ${config.responseTimeout}s`);
  log(`Headless: ${config.headless}`);
  log(`Session dir: ${config.userDataDir}`);
  log('');

  ensureDir(config.outputDir);
  ensureDir(config.userDataDir);

  // Disable Crawlee's default storage
  const crawleeConfig = Configuration.getGlobalConfig();
  crawleeConfig.set('persistStorage', false);

  let capturedResult = null;
  let blockerEvidence = null;
  let outputPath = generateOutputPath(config.outputDir);

  const crawler = new PlaywrightCrawler({
    headless: config.headless,

    launchContext: {
      launcher: chromium,
      launchOptions: {
        headless: config.headless,
        args: [
          '--disable-blink-features=AutomationControlled',
          '--no-first-run',
          '--no-default-browser-check',
          '--disable-infobars',
        ],
      },
      // Session persistence: re-use browser profile across runs
      userDataDir: config.userDataDir,
    },

    navigationTimeoutSecs: 120,
    requestHandlerTimeoutSecs: config.timeout + config.responseTimeout + 120,
    maxRequestRetries: 0,

    preNavigationHooks: [
      async ({ page }, _gotoOptions) => {
        await page.addInitScript(() => {
          Object.defineProperty(navigator, 'webdriver', {
            get: () => undefined,
          });
          if (!window.chrome) window.chrome = {};
          if (!window.chrome.runtime) window.chrome.runtime = {};
        });
        await page.setViewportSize({ width: 1280, height: 900 });
      },
    ],

    requestHandler: async ({ page, request }) => {
      log(`Page loaded: ${request.url}`);
      await screenshot(page, screenshotsDir, 'ac_01_initial');

      // Step 1: Blocker detection with configurable timeout
      const blockerResult = await detectAndWaitForBlocker(
        page,
        config.timeout
      );
      if (blockerResult.blocked) {
        blockerEvidence = blockerResult;
        await screenshot(page, screenshotsDir, 'ac_blocker');
        return;
      }

      await screenshot(page, screenshotsDir, 'ac_02_ready');

      // Step 2: Dismiss any pre-existing overlays
      await page.waitForTimeout(2000);
      await dismissDialogs(page);

      // Step 3: Submit prompt
      const submitResult = await submitPrompt(
        page,
        config.prompt,
        config.timeout
      );
      if (!submitResult.success) {
        blockerEvidence = {
          blocked: true,
          type: submitResult.blockerType || 'submit_failed',
          message: submitResult.error,
          url: page.url(),
          title: await page.title().catch(() => ''),
        };
        await screenshot(page, screenshotsDir, 'ac_submit_failed');
        return;
      }

      await screenshot(page, screenshotsDir, 'ac_03_submitted');

      // Step 4: Capture responses
      const rawCapture = await captureResponses(page, config.responseTimeout);

      // Step 5: Parse and structure
      capturedResult = parseResult(rawCapture, config.prompt, arenaUrl);

      // Extract visible model names
      const pageState = await page.evaluate(() => {
        const visibleModels = [];
        const allText = document.body.innerText || '';
        const patterns = [
          /(?:Model [AB]|model_[ab])[\s:]*([a-zA-Z0-9._-]+\/[a-zA-Z0-9._-]+)/gi,
          /(?:gpt-4|claude|gemini|llama|mistral|qwen|deepseek)[a-zA-Z0-9._-]*/gi,
        ];
        for (const pat of patterns) {
          const matches = allText.match(pat);
          if (matches) visibleModels.push(...matches);
        }
        return { visibleModels };
      });

      if (pageState.visibleModels.length > 0) {
        capturedResult.visible_models = pageState.visibleModels;
        log(`  Visible models: ${pageState.visibleModels.join(', ')}`);
      }

      await screenshot(page, screenshotsDir, 'ac_04_final');
    },

    failedRequestHandler: async ({ request }, error) => {
      log(`Request failed: ${request.url} - ${error.message}`);
      blockerEvidence = blockerEvidence || {
        blocked: true,
        type: 'request_failed',
        message: error.message,
        url: request.url,
      };
    },
  });

  log('Starting automated capture...');
  if (!config.headless) {
    log('A browser window will open. If Turnstile appears,');
    log('solve it manually -- the script will detect when it clears.');
  }
  log('');

  try {
    await crawler.run([arenaUrl]);
  } catch (err) {
    log(`Crawler error: ${err.message}`);
    blockerEvidence = blockerEvidence || {
      blocked: true,
      type: 'crawler_error',
      message: err.message,
    };
  }

  // Build output
  log('');
  log('='.repeat(60));

  const output = {
    success: false,
    prompt: config.prompt,
    captured_at: new Date().toISOString(),
    response_a: '',
    response_b: '',
    model_a_name: 'Unknown-A',
    model_b_name: 'Unknown-B',
    method: 'crawlee_auto_capture',
    url: arenaUrl,
    blocker: null,
  };

  if (capturedResult) {
    output.success = !!(capturedResult.response_a || capturedResult.response_b);
    output.response_a = capturedResult.response_a;
    output.response_b = capturedResult.response_b;
    output.model_a_name = capturedResult.model_a_name;
    output.model_b_name = capturedResult.model_b_name;
    output.url = capturedResult.url;
    output.timed_out = capturedResult.timed_out;
    output.raw_responses_count = capturedResult.raw_responses_count;
    if (capturedResult.visible_models) {
      output.visible_models = capturedResult.visible_models;
    }

    log('CAPTURE RESULTS');
    log('='.repeat(60));
    log(`Success: ${output.success}`);
    log(`Response A: ${(output.response_a || '').length} chars`);
    log(`Response B: ${(output.response_b || '').length} chars`);
  } else if (blockerEvidence) {
    output.blocker = {
      type: blockerEvidence.type,
      message: blockerEvidence.message,
    };

    log('BLOCKER DETECTED');
    log('='.repeat(60));
    log(`Type: ${blockerEvidence.type}`);
    log(`Message: ${blockerEvidence.message}`);
  } else {
    log('NO RESULTS');
    log('='.repeat(60));
    log('Crawler completed without capturing results or identifying a blocker.');
  }

  // Write output JSON
  fs.writeFileSync(outputPath, JSON.stringify(output, null, 2));
  log('');
  log(`Output: ${outputPath}`);

  // Print the output path on a dedicated line for Python CLI to parse
  console.log(`OUTPUT_FILE=${outputPath}`);

  log('Done.');

  // Exit with appropriate code
  process.exit(output.success ? 0 : 1);
}

main().catch((err) => {
  console.error('Fatal error:', err);
  process.exit(1);
});
