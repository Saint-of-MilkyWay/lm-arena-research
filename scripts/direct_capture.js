#!/usr/bin/env node
/**
 * scripts/direct_capture.js - Direct Playwright capture (no Crawlee)
 * 
 * Uses Playwright's launchPersistentContext for session persistence.
 */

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
    timeout: 180,
    responseTimeout: 180,
    headless: false,
    userDataDir: path.join(__dirname, '..', 'tw_chrome_profile'),
    outputDir: path.join(__dirname, '..', 'total_war_results'),
    mode: 'direct',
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
Usage: node scripts/direct_capture.js --prompt "Your prompt here"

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

function log(msg) {
  const ts = new Date().toISOString().slice(11, 19);
  console.log(`[${ts}] ${msg}`);
}

function generateOutputPath(outputDir) {
  const ts = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  return path.join(outputDir, `auto_capture_${ts}.json`);
}

function ensureDir(dir) {
  if (!fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }
}

async function detectAndWaitForBlocker(page, timeoutSeconds) {
  const timeoutMs = timeoutSeconds * 1000;
  const start = Date.now();

  log(`Checking for blockers (timeout: ${timeoutSeconds}s)...`);

  while (Date.now() - start < timeoutMs) {
    const elapsed = Math.round((Date.now() - start) / 1000);
    const title = await page.title().catch(() => '');
    const url = page.url();

    // Check for Cloudflare interstitial
    if (title.includes('Just a moment') || title.includes('Checking')) {
      if (elapsed % 10 === 0) {
        log(`  Cloudflare interstitial detected (${elapsed}s)...`);
      }
      await page.waitForTimeout(2000);
      continue;
    }

    // Check if we've reached the Arena page
    if (title.includes('Arena') || title.includes('LMArena') || url.includes('lmarena.ai')) {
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
        return text.includes('Security Verification') || text.includes('Verify you are human');
      });

      if (hasSecurityVerification) {
        if (elapsed % 15 === 0 && elapsed > 0) {
          log(`  Security Verification detected (${elapsed}s) - solve Turnstile manually...`);
        }
        await page.waitForTimeout(2000);
        continue;
      }

      if (elapsed > 5 && elapsed % 10 === 0) {
        log(`  Page loaded, waiting for chat UI (${elapsed}s)...`);
      }
      await page.waitForTimeout(2000);
      continue;
    }

    await page.waitForTimeout(2000);
  }

  // Timeout reached
  const finalTitle = await page.title().catch(() => '');
  const bodyText = await page.evaluate(() => (document.body.innerText || '').slice(0, 1000)).catch(() => '');

  const isCloudflare = finalTitle.includes('Just a moment') || finalTitle.includes('Checking');
  const isSecurityVerification = bodyText.includes('Security Verification') || bodyText.includes('Verify you are human');

  let blockerType = 'unknown';
  let message = 'Timed out waiting for Arena page to become interactive';

  if (isCloudflare) {
    blockerType = 'cloudflare_interstitial';
    message = 'Cloudflare interstitial page did not clear within timeout.';
  } else if (isSecurityVerification) {
    blockerType = 'security_verification_turnstile';
    message = 'Cloudflare Turnstile Security Verification requires human interaction.';
  }

  return { blocked: true, blockerType, message };
}

async function main() {
  const config = parseArgs();

  log('============================================================');
  log('DIRECT PLAYWRIGHT CAPTURE');
  log('============================================================');
  log('');
  log(`Prompt: ${config.prompt.slice(0, 80)}...`);
  log(`Mode: ${config.mode}`);
  log(`Target: https://lmarena.ai/?mode=${config.mode}`);
  log(`Blocker timeout: ${config.timeout}s`);
  log(`Response timeout: ${config.responseTimeout}s`);
  log(`Headless: ${config.headless}`);
  log(`Session dir: ${config.userDataDir}`);
  log('');
  log('Starting capture...');
  log('A browser window will open. If Turnstile appears, solve it manually.');
  log('');

  ensureDir(config.outputDir);
  ensureDir(config.userDataDir);

  const outputPath = generateOutputPath(config.outputDir);
  let result = {
    prompt: config.prompt,
    mode: config.mode,
    timestamp: new Date().toISOString(),
    status: 'pending',
    response_a: null,
    response_b: null,
    model_a_name: null,
    model_b_name: null,
  };

  let browser = null;
  let context = null;

  try {
    // Use launchPersistentContext for session persistence
    context = await chromium.launchPersistentContext(config.userDataDir, {
      headless: config.headless,
      viewport: { width: 1280, height: 900 },
      args: [
        '--disable-blink-features=AutomationControlled',
        '--no-first-run',
        '--no-default-browser-check',
        '--disable-infobars',
      ],
    });

    const page = context.pages()[0] || await context.newPage();

    // Mask webdriver
    await page.addInitScript(() => {
      Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
      if (!window.chrome) window.chrome = {};
      if (!window.chrome.runtime) window.chrome.runtime = {};
    });

    // Navigate to Arena
    const targetUrl = `https://lmarena.ai/?mode=${config.mode}`;
    log(`Navigating to: ${targetUrl}`);
    await page.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 60000 });

    // Step 1: Blocker detection
    const blockerResult = await detectAndWaitForBlocker(page, config.timeout);
    if (blockerResult.blocked) {
      result.status = 'blocked';
      result.blocker_type = blockerResult.blockerType;
      result.blocker_message = blockerResult.message;
      log(`BLOCKER: ${blockerResult.blockerType} - ${blockerResult.message}`);
      
      // Write result and exit
      fs.writeFileSync(outputPath, JSON.stringify(result, null, 2));
      log(`Output: ${outputPath}`);
      console.log(`OUTPUT_FILE=${outputPath}`);
      await context.close();
      process.exit(1);
    }

    // Step 2: Submit prompt
    log('Submitting prompt...');
    
    // Find the input textarea
    const textarea = await page.locator('textarea, [contenteditable="true"]').first();
    await textarea.waitFor({ state: 'visible', timeout: 30000 });
    await textarea.click();
    await textarea.fill(config.prompt);
    
    // Find and click send button
    const sendButton = await page.locator('button[type="submit"], button:has-text("Send"), button[aria-label*="Send"]').first();
    await sendButton.click();
    
    log('Prompt submitted. Waiting for responses...');

    // Step 3: Wait for responses
    const responseStart = Date.now();
    const responseTimeoutMs = config.responseTimeout * 1000;
    let responsesFound = false;

    while (Date.now() - responseStart < responseTimeoutMs && !responsesFound) {
      const elapsed = Math.round((Date.now() - responseStart) / 1000);
      
      // Check for response containers
      const responseContainers = await page.locator('[class*="response"], [class*="message"], .markdown').all();
      
      // Try to extract responses
      try {
        // Look for model name labels
        const modelLabels = await page.locator('[class*="model"], [class*="name"]').allTextContents();
        
        // Look for response text
        const responseTexts = await page.locator('[class*="response"], [class*="answer"]').allTextContents();
        
        if (responseTexts.length >= 2 && responseTexts[0].length > 100) {
          log(`Responses detected (${elapsed}s)`);
          result.response_a = responseTexts[0]?.slice(0, 8000) || null;
          result.response_b = responseTexts[1]?.slice(0, 8000) || null;
          result.model_a_name = modelLabels[0] || 'Unknown A';
          result.model_b_name = modelLabels[1] || 'Unknown B';
          responsesFound = true;
        }
      } catch (e) {
        // Continue waiting
      }

      if (!responsesFound) {
        if (elapsed % 15 === 0 && elapsed > 0) {
          log(`  Waiting for responses (${elapsed}s)...`);
        }
        await page.waitForTimeout(3000);
      }
    }

    if (responsesFound) {
      result.status = 'success';
      log('Capture successful!');
    } else {
      result.status = 'timeout';
      log('Timeout waiting for responses');
    }

    // Take final screenshot
    try {
      const screenshotPath = outputPath.replace('.json', '.png');
      await page.screenshot({ path: screenshotPath, fullPage: true });
      result.screenshot = screenshotPath;
    } catch (e) {
      // Ignore screenshot errors
    }

    // Write result
    fs.writeFileSync(outputPath, JSON.stringify(result, null, 2));
    log(`Output: ${outputPath}`);
    console.log(`OUTPUT_FILE=${outputPath}`);

    await context.close();
    log('Done.');
    process.exit(result.status === 'success' ? 0 : 1);

  } catch (error) {
    result.status = 'error';
    result.error = error.message;
    log(`Error: ${error.message}`);
    fs.writeFileSync(outputPath, JSON.stringify(result, null, 2));
    console.log(`OUTPUT_FILE=${outputPath}`);
    
    if (context) await context.close();
    process.exit(1);
  }
}

main();
