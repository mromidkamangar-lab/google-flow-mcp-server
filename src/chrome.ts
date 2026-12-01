import { AsyncLocalStorage } from "node:async_hooks";
import { execSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { chromium, type Browser, type Page } from "playwright-core";

export const FLOW_URL = "https://flow.google.com/";
// Flow's buttons are found by their English names ("Start generation", "Download"...), so Flow has to show in English
// whatever language the Google account uses. `hl=en` on the address does that: `hl=es` turned every label Spanish on
// an English account (2026-10-13), the choice holds through Flow's in-app navigation, and the browser's own language
// changes nothing. It only lasts until the next full page load, so every load adds it and ensureEnglish re-checks.
export const inEnglish = (url: string): string => {
  const u = new URL(url);
  u.searchParams.set("hl", "en");
  return u.toString();
};
const FLOW_HOSTS = /^https:\/\/(flow\.google\.com|labs\.google\/fx)/;
export const HOME_DIR = process.env.FLOW_MCP_HOME ?? join(homedir(), ".flow-mcp");
export const PROFILE_DIR = join(HOME_DIR, "chrome-profile");
export const ACCOUNTS_DIR = join(HOME_DIR, "accounts");
export const ACTIVE_ACCOUNT_FILE = join(HOME_DIR, "active_account");

export function sanitizeAccountName(name: string): string {
  const clean = name.trim().replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
  if (!clean) throw new Error("Invalid account name.");
  return clean;
}

export function getActiveAccount(): string {
  try {
    if (existsSync(ACTIVE_ACCOUNT_FILE)) {
      const val = readFileSync(ACTIVE_ACCOUNT_FILE, "utf8").trim();
      if (val) return sanitizeAccountName(val);
    }
  } catch {}
  return "default";
}

export function profileDirFor(account: string): string {
  const clean = sanitizeAccountName(account);
  if (clean === "default") return PROFILE_DIR;
  return join(ACCOUNTS_DIR, clean, "chrome-profile");
}

export function listAccountProfiles(): string[] {
  const names = new Set<string>(["default"]);
  try {
    if (existsSync(ACCOUNTS_DIR)) {
      for (const ent of readdirSync(ACCOUNTS_DIR, { withFileTypes: true })) {
        if (ent.isDirectory()) names.add(ent.name);
      }
    }
  } catch {}
  return Array.from(names);
}
export const CDP_PORT = Number(process.env.FLOW_MCP_CDP_PORT ?? 9333);
const EXTERNAL_CDP_URL = process.env.FLOW_MCP_CDP_URL?.trim();
const CDP_URL = EXTERNAL_CDP_URL || `http://127.0.0.1:${CDP_PORT}`;

const CHROME_PATHS = [
  process.env.FLOW_MCP_CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  // Windows also installs Chrome here: 32-bit builds, and per-user installs made without admin rights.
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  process.env.LOCALAPPDATA ? `${process.env.LOCALAPPDATA}\\Google\\Chrome\\Application\\chrome.exe` : undefined,
].filter((p): p is string => Boolean(p));

let browser: Browser | null = null;

const workerStore = new AsyncLocalStorage<string>();
const workerPages = new Map<string, Page>();

export function runWithWorker<T>(workerId: string, fn: () => Promise<T>): Promise<T> {
  return workerStore.run(workerId, fn);
}


async function cdpUp(): Promise<boolean> {
  try {
    const res = await fetch(`${CDP_URL}/json/version`, { signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

// Real Chrome with a dedicated profile: Google sign-in works normally and the
// session persists, while the user's everyday profile is never touched.
export function chromeExecutable(): string {
  const chromePath = CHROME_PATHS.find((p) => existsSync(p));
  if (!chromePath) throw new Error("Google Chrome not found. Set FLOW_MCP_CHROME to the Chrome executable path.");
  return chromePath;
}

async function launchChrome(profileDir?: string): Promise<void> {
  const chromePath = chromeExecutable();
  const dir = profileDir ?? profileDirFor(getActiveAccount());
  mkdirSync(dir, { recursive: true });
  const child = spawn(
    chromePath,
    [
      `--user-data-dir=${dir}`,
      `--remote-debugging-port=${CDP_PORT}`,
      "--no-first-run",
      "--no-default-browser-check",
      inEnglish(FLOW_URL),
    ],
    { detached: true, stdio: "ignore" },
  );
  child.unref();
  for (let i = 0; i < 40; i++) {
    if (await cdpUp()) return;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`Chrome started but CDP port ${CDP_PORT} never came up.`);
}

export async function getBrowser(): Promise<Browser> {
  if (browser?.isConnected()) return browser;
  if (!(await cdpUp())) {
    if (EXTERNAL_CDP_URL) throw new Error(`External CDP (Obscura) unreachable at ${EXTERNAL_CDP_URL}`);
    await launchChrome();
  }
  browser = await chromium.connectOverCDP(CDP_URL);
  return browser;
}

let tabInitMutex: Promise<void> = Promise.resolve();
function withTabLock<T>(fn: () => Promise<T>): Promise<T> {
  const next = tabInitMutex.then(fn, fn);
  tabInitMutex = next.then(() => {}, () => {});
  return next;
}

async function ensureTabInProject(page: Page): Promise<void> {
  if (/\/project\/[0-9a-f-]{36}/.test(page.url())) return;
  if (/\/about|accounts\.google\.com/.test(page.url())) return;
  const btn = page.getByRole("button", { name: /new project/i }).first();
  const visible = await btn.waitFor({ state: "visible", timeout: 15_000 }).then(() => true, () => false);
  if (!visible) return;
  await btn.click();
  await page.waitForURL(/\/project\/[0-9a-f-]{36}/, { timeout: 30_000 }).catch(() => {});
}

export async function getFlowPage(): Promise<Page> {
  return withTabLock(async () => {
    const b = await getBrowser();
    const context = b.contexts()[0];
    if (!context) throw new Error("Chrome has no browser context; restart the Flow Chrome window.");
    const wid = workerStore.getStore();
    if (wid) {
      const cached = workerPages.get(wid);
      if (cached && !cached.isClosed() && FLOW_HOSTS.test(cached.url())) {
        await ensureEnglish(cached);
        await ensureTabInProject(cached);
        return cached;
      }
      const flowPages = context.pages().filter((p) => FLOW_HOSTS.test(p.url()));
      const claimed = new Set(workerPages.values());
      const free = flowPages.find((p) => !claimed.has(p) && /\/project\/[0-9a-f-]{36}/.test(p.url()))
        || flowPages.find((p) => !claimed.has(p));
      if (free) {
        workerPages.set(wid, free);
        await ensureEnglish(free);
        await ensureTabInProject(free);
        return free;
      }
      const page = await context.newPage();
      workerPages.set(wid, page);
      await page.goto(inEnglish(FLOW_URL), { waitUntil: "domcontentloaded" });
      await ensureEnglish(page);
      await ensureTabInProject(page);
      return page;
    }

    const flowPages = context.pages().filter((p) => FLOW_HOSTS.test(p.url()));
    const projectPage = flowPages.find((p) => /\/project\/[0-9a-f-]{36}/.test(p.url()));
    const existing = projectPage || flowPages[0];
    if (existing) {
      await ensureEnglish(existing);
      return existing;
    }
    const page = await context.newPage();
    await page.goto(inEnglish(FLOW_URL), { waitUntil: "domcontentloaded" });
    await ensureEnglish(page);
    return page;
  });
}

// Reloads Flow in English when it is showing in another language (a page the user opened by hand, or Flow redirecting
// to an address without hl). Sign-in pages are left alone.
export async function ensureEnglish(page: Page): Promise<void> {
  if (!/^https:\/\/flow\.google\.com\//.test(page.url())) return;
  const lang = () => page.evaluate(() => document.documentElement.lang).catch(() => "");
  const now = await lang();
  if (!now || /^en\b/i.test(now)) return;
  await page.goto(inEnglish(page.url()), { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => document.documentElement.lang, null, { timeout: 15_000 }).catch(() => {});
  const after = await lang();
  if (after && !/^en\b/i.test(after)) {
    throw new Error(
      `Flow is showing in "${after}" and would not switch to English. flow-mcp finds Flow's buttons by their English names. ` +
        `Add ?hl=en to the end of Flow's address in the Flow Chrome window, or set your Google account's language to English (myaccount.google.com/language).`,
    );
  }
}

export async function switchAccountProfile(account: string): Promise<{ account: string; profile_dir: string; cdp_ready: boolean }> {
  const clean = sanitizeAccountName(account);
  const dir = profileDirFor(clean);
  mkdirSync(HOME_DIR, { recursive: true });
  mkdirSync(dir, { recursive: true });
  writeFileSync(ACTIVE_ACCOUNT_FILE, clean, "utf8");

  workerPages.clear();
  if (browser) {
    await browser.close().catch(() => {});
    browser = null;
  }
  try {
    execSync(`pkill -f "remote-debugging-port=${CDP_PORT}" || true`, { stdio: "ignore" });
  } catch {}
  for (let i = 0; i < 20; i++) {
    if (!(await cdpUp())) break;
    await new Promise((r) => setTimeout(r, 250));
  }
  await launchChrome(dir);
  browser = await chromium.connectOverCDP(CDP_URL);
  return { account: clean, profile_dir: dir, cdp_ready: true };
}
