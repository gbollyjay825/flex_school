#!/usr/bin/env node

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { chromium, devices } from "@playwright/test";

const CONFIRMATION_ENV = "FLEXSCHOOLS_PERF_CONFIRM_DISPOSABLE_STAGING";
const CONFIRMATION_VALUE = "I_ACKNOWLEDGE_THIS_IS_DISPOSABLE_STAGING";
const ALLOWLIST_ENV = "FLEXSCHOOLS_PERF_STAGING_HOST_ALLOWLIST";
const PRODUCTION_HOSTS = new Set([
  "flexschools.ng",
  "www.flexschools.ng",
  "admin.flexschools.ng",
  "api.flexschools.ng",
]);
const LCP_LIMIT_MS = 2500;
const MINIMUM_SAMPLES = 20;
const USAGE = `Usage: mobile_lcp.mjs
  --base-url <staging-origin>
  --release-sha <40-character-sha>
  --storage-state <private-playwright-state.json>
  --output <new-evidence.json>
  [--path /portal] [--samples 20] [--warmups 2] [--timeout-seconds 45]`;

function fail(message) {
  throw new Error(message);
}

function parseArgs(argv) {
  if (argv.includes("--help") || argv.includes("-h")) {
    console.log(USAGE);
    process.exit(0);
  }
  const options = {
    samples: 20,
    warmups: 2,
    path: "/portal",
    timeoutSeconds: 45,
  };
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (!argument.startsWith("--")) {
      fail(`unexpected argument ${argument}`);
    }
    const key = argument.slice(2);
    const value = argv[index + 1];
    if (!value || value.startsWith("--")) {
      fail(`${argument} requires a value`);
    }
    index += 1;
    if (key === "samples" || key === "warmups" || key === "timeout-seconds") {
      const number = Number(value);
      if (!Number.isInteger(number) || number < 0) {
        fail(`${argument} must be a non-negative integer`);
      }
      if (key === "timeout-seconds") {
        options.timeoutSeconds = number;
      } else {
        options[key] = number;
      }
    } else if (
      ["base-url", "release-sha", "storage-state", "output", "path"].includes(key)
    ) {
      const property = key.replaceAll("-", "_");
      options[property] = value;
    } else {
      fail(`unknown argument ${argument}`);
    }
  }
  for (const field of ["base_url", "release_sha", "storage_state", "output"]) {
    if (!options[field]) {
      fail(`--${field.replaceAll("_", "-")} is required`);
    }
  }
  return options;
}

function requireDisposableStaging(baseUrl) {
  let parsed;
  try {
    parsed = new URL(baseUrl);
  } catch {
    fail("base URL must be a valid URL");
  }
  const hostname = parsed.hostname.toLowerCase().replace(/\.$/, "");
  if (
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash ||
    parsed.pathname !== "/"
  ) {
    fail("base URL must be an origin without credentials, path, query, or fragment");
  }
  if (PRODUCTION_HOSTS.has(hostname)) {
    fail(`production host ${hostname} is forbidden`);
  }
  const allowlist = new Set(
    (process.env[ALLOWLIST_ENV] || "")
      .split(",")
      .map((value) => value.trim().toLowerCase().replace(/\.$/, ""))
      .filter(Boolean),
  );
  const labels = new Set(hostname.split(/[.-]/));
  const looksLikeStaging = ["stage", "staging", "stg"].some((label) =>
    labels.has(label),
  );
  const local = ["localhost", "127.0.0.1", "::1"].includes(hostname);
  if (!looksLikeStaging && !local && !allowlist.has(hostname)) {
    fail(`host is not recognizably staging; add it to ${ALLOWLIST_ENV}`);
  }
  if (parsed.protocol !== "https:" && !local) {
    fail("remote staging URLs must use HTTPS");
  }
  if (!["http:", "https:"].includes(parsed.protocol)) {
    fail("base URL must use HTTP or HTTPS");
  }
  if (process.env[CONFIRMATION_ENV] !== CONFIRMATION_VALUE) {
    fail(
      `set ${CONFIRMATION_ENV}=${CONFIRMATION_VALUE} after confirming the tenant and database are disposable`,
    );
  }
  return parsed.origin;
}

function validatePrivateFile(filePath) {
  const metadata = fs.lstatSync(filePath);
  if (metadata.isSymbolicLink() || !metadata.isFile()) {
    fail(`${filePath} must be a regular, non-symlink file`);
  }
  if (typeof process.getuid === "function" && metadata.uid !== process.getuid()) {
    fail(`${filePath} must be owned by the current operator`);
  }
  if (![0o400, 0o600].includes(metadata.mode & 0o777)) {
    fail(`${filePath} contains session credentials and must be mode 0400 or 0600`);
  }
}

function percentile(values, percentileValue) {
  if (values.length === 0) {
    fail("cannot calculate LCP without samples");
  }
  const ordered = [...values].sort((left, right) => left - right);
  const index = Math.max(
    0,
    Math.ceil((percentileValue / 100) * ordered.length) - 1,
  );
  return ordered[index];
}

function writeEvidence(filePath, document) {
  fs.mkdirSync(path.dirname(path.resolve(filePath)), { recursive: true });
  const descriptor = fs.openSync(filePath, "wx", 0o600);
  try {
    fs.writeFileSync(descriptor, `${JSON.stringify(document, null, 2)}\n`);
    fs.fsyncSync(descriptor);
  } finally {
    fs.closeSync(descriptor);
  }
}

async function measureOnce(browser, options, measured) {
  const context = await browser.newContext({
    ...devices["Pixel 7"],
    serviceWorkers: "block",
    storageState: options.storage_state,
  });
  try {
    await context.addInitScript(() => {
      window.__flexschoolsLcpValues = [];
      try {
        const observer = new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) {
            window.__flexschoolsLcpValues.push(
              entry.renderTime || entry.loadTime || entry.startTime,
            );
          }
        });
        observer.observe({ type: "largest-contentful-paint", buffered: true });
        window.__flexschoolsLcpObserver = observer;
      } catch {
        window.__flexschoolsLcpObserverFailed = true;
      }
    });
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send("Network.enable");
    await cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 150,
      downloadThroughput: 1_600_000 / 8,
      uploadThroughput: 750_000 / 8,
      connectionType: "cellular4g",
    });
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });

    const target = new URL(options.path, `${options.base_url}/`);
    if (target.origin !== options.base_url) {
      fail("dashboard path must remain on the staging portal origin");
    }
    const response = await page.goto(target.href, {
      waitUntil: "load",
      timeout: options.timeoutSeconds * 1000,
    });
    if (!response || response.status() >= 400) {
      fail(`dashboard navigation failed with HTTP ${response?.status() ?? "unknown"}`);
    }
    if (new URL(page.url()).origin !== options.base_url) {
      fail("dashboard redirected away from staging; refresh the authenticated storage state");
    }
    const finalUrl = new URL(page.url());
    const normalizePath = (value) => value.replace(/\/+$/, "") || "/";
    if (normalizePath(finalUrl.pathname) !== normalizePath(target.pathname)) {
      fail(
        `dashboard redirected to ${finalUrl.pathname}; refresh the authenticated storage state`,
      );
    }
    await page
      .locator('section[aria-label="School summary"]')
      .waitFor({ state: "visible", timeout: options.timeoutSeconds * 1000 });
    await page.waitForTimeout(3000);
    const result = await page.evaluate(() => ({
      failed: Boolean(window.__flexschoolsLcpObserverFailed),
      values: window.__flexschoolsLcpValues || [],
    }));
    if (result.failed || result.values.length === 0) {
      fail("browser did not report a Largest Contentful Paint entry");
    }
    const lcp = Math.max(...result.values);
    if (!Number.isFinite(lcp) || lcp <= 0) {
      fail("browser reported an invalid Largest Contentful Paint value");
    }
    if (measured) {
      return lcp;
    }
    return null;
  } finally {
    await context.close();
  }
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.samples < MINIMUM_SAMPLES) {
    fail(`--samples must be at least ${MINIMUM_SAMPLES}`);
  }
  if (options.timeoutSeconds < 1) {
    fail("--timeout-seconds must be at least 1");
  }
  if (!/^[0-9a-f]{40}$/.test(options.release_sha)) {
    fail("release SHA must contain 40 lowercase hexadecimal characters");
  }
  options.base_url = requireDisposableStaging(options.base_url);
  const configuredTarget = new URL(options.path, `${options.base_url}/`);
  if (
    configuredTarget.origin !== options.base_url ||
    configuredTarget.search ||
    configuredTarget.hash ||
    configuredTarget.pathname.replace(/\/+$/, "") !== "/portal"
  ) {
    fail("--path must resolve exactly to the authenticated /portal dashboard");
  }
  options.path = "/portal";
  validatePrivateFile(options.storage_state);

  const startedAt = new Date().toISOString();
  const started = performance.now();
  const browser = await chromium.launch({ headless: true });
  const browserVersion = browser.version();
  const values = [];
  try {
    for (let index = 0; index < options.warmups; index += 1) {
      await measureOnce(browser, options, false);
    }
    for (let index = 0; index < options.samples; index += 1) {
      values.push(await measureOnce(browser, options, true));
    }
  } finally {
    await browser.close();
  }

  const lcpP75Ms = percentile(values, 75);
  const passed = lcpP75Ms <= LCP_LIMIT_MS;
  const evidence = {
    schema_version: 1,
    harness: "mobile_dashboard_lcp",
    release_sha: options.release_sha,
    staging_base_url: options.base_url,
    started_at: startedAt,
    completed_at: new Date().toISOString(),
    duration_seconds: Number(((performance.now() - started) / 1000).toFixed(3)),
    workload: {
      dashboard_path: options.path,
      device: "Pixel 7",
      measured_samples: values.length,
      readiness_selector: 'section[aria-label="School summary"]',
      warmup_samples: options.warmups,
    },
    profile: {
      cpu_slowdown_multiplier: 4,
      download_bits_per_second: 1_600_000,
      latency_ms: 150,
      service_workers: "blocked",
      upload_bits_per_second: 750_000,
    },
    metrics: {
      lcp_p75_ms: Number(lcpP75Ms.toFixed(3)),
      lcp_samples_ms: values.map((value) => Number(value.toFixed(3))),
    },
    thresholds: {
      lcp_p75_ms_max: LCP_LIMIT_MS,
      minimum_samples: MINIMUM_SAMPLES,
    },
    passed,
    runner: {
      browser_version: browserVersion,
      hostname: os.hostname(),
      platform: process.platform,
    },
  };
  writeEvidence(options.output, evidence);
  console.log(`Mobile LCP evidence written to ${options.output}.`);
  if (!passed) {
    console.error("G3 mobile LCP threshold failed.");
    process.exitCode = 1;
    return;
  }
  console.log("G3 mobile LCP threshold passed.");
}

main().catch((error) => {
  console.error(`ERROR: ${error.message}`);
  process.exitCode = 2;
});
