import { existsSync, mkdirSync, readdirSync, renameSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { Page } from "playwright-core";
import { getBrowser, inEnglish } from "./chrome.js";

export const VIDS_HOME = "https://docs.google.com/videos/u/0/?hl=en";
export const VIDS_CREATE = "https://docs.google.com/videos/create?hl=en";

const DOWNLOAD_DIR = join(homedir(), ".flow-mcp", "vids-downloads");
const SYSTEM_DOWNLOADS = join(homedir(), "Downloads");

function snapshotDownloads(): Set<string> {
  const seen = new Set<string>();
  for (const d of [DOWNLOAD_DIR, SYSTEM_DOWNLOADS]) {
    if (existsSync(d)) {
      for (const f of readdirSync(d)) seen.add(`${d}/${f}`);
    }
  }
  return seen;
}

async function waitForDownload(page: Page, before: Set<string>, timeoutMs: number): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  let stable: { path: string; size: number } | undefined;
  while (Date.now() < deadline) {
    await page.waitForTimeout(400);
    for (const d of [DOWNLOAD_DIR, SYSTEM_DOWNLOADS]) {
      if (!existsSync(d)) continue;
      for (const f of readdirSync(d)) {
        if (before.has(`${d}/${f}`) || f.endsWith(".crdownload") || f.startsWith(".")) continue;
        const p = join(d, f);
        const sz = statSync(p).size;
        if (stable?.path === p && stable.size === sz && sz > 0) return p;
        stable = { path: p, size: sz };
      }
    }
  }
  throw new Error("Timed out waiting for Google Vids download file.");
}

async function getVidsPage(docUrl?: string): Promise<{ page: Page; owned: boolean }> {
  const b = await getBrowser();
  const ctx = b.contexts()[0];
  if (!ctx) throw new Error("Chrome has no browser context.");
  const page = await ctx.newPage();
  const target = docUrl?.trim() ? inEnglish(docUrl.trim()) : VIDS_CREATE;
  await page.goto(target, { waitUntil: "domcontentloaded", timeout: 45_000 });
  await page.waitForTimeout(4500);
  if (/accounts\.google\.com/.test(page.url())) {
    await page.close().catch(() => {});
    throw new Error("Google Vids is not signed in. Please sign into Google via VNC.");
  }
  if ((await page.title()).toLowerCase().includes("access denied")) {
    await page.close().catch(() => {});
    throw new Error("Access Denied to the specified Google Vids document for the active Google account.");
  }
  return { page, owned: true };
}

async function dismissGettingStarted(page: Page, aspectRatio?: string): Promise<void> {
  if (aspectRatio === "9:16") {
    const portBtn = page.locator("button[aria-label='Create a portrait video']").first();
    if (await portBtn.isVisible().catch(() => false)) {
      await portBtn.click();
      await page.waitForTimeout(500);
    }
  } else if (aspectRatio === "1:1") {
    const sqBtn = page.locator("button[aria-label='Create a square video']").first();
    if (await sqBtn.isVisible().catch(() => false)) {
      await sqBtn.click();
      await page.waitForTimeout(500);
    }
  } else if (aspectRatio === "16:9") {
    const landBtn = page.locator("button[aria-label='Create a landscape video']").first();
    if (await landBtn.isVisible().catch(() => false)) {
      await landBtn.click();
      await page.waitForTimeout(500);
    }
  }

  const blankBtn = page.locator("button:has-text('Blank vid')").first();
  if (await blankBtn.isVisible().catch(() => false)) {
    await blankBtn.click();
    await page.waitForTimeout(600);
  }
  const closeBtn = page.locator("[role='dialog'] [aria-label='Close']").last();
  if (await closeBtn.isVisible().catch(() => false)) {
    await closeBtn.click();
    await page.waitForTimeout(500);
  }
}

export async function vidsStatus(): Promise<Record<string, unknown>> {
  const b = await getBrowser();
  const ctx = b.contexts()[0];
  if (!ctx) return { available: false, signedIn: false, error: "No Chrome context" };
  const page = await ctx.newPage();
  try {
    await page.goto(VIDS_HOME, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await page.waitForTimeout(2500);
    const url = page.url();
    const signedIn = !/accounts\.google\.com/.test(url) && /docs\.google\.com\/videos/.test(url);
    return {
      available: signedIn,
      signedIn,
      url,
      title: await page.title().catch(() => ""),
      features: ["ai-video-omni", "ai-video-veo", "ai-image", "ai-voiceover", "ai-avatar", "mp4-export"],
    };
  } finally {
    await page.close().catch(() => {});
  }
}

export async function vidsExportDoc(docUrl: string, outputDir: string, stem = "vids-export"): Promise<string> {
  mkdirSync(outputDir, { recursive: true });
  mkdirSync(DOWNLOAD_DIR, { recursive: true });
  const { page } = await getVidsPage(docUrl);
  try {
    await dismissGettingStarted(page);
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Page.setDownloadBehavior", { behavior: "allow", downloadPath: DOWNLOAD_DIR }).catch(() => {});

    const before = snapshotDownloads();
    await page.getByRole("menuitem", { name: "File" }).click({ timeout: 10_000 });
    await page.waitForTimeout(500);
    const dlItem = page.locator("[role='menuitem']:has-text('Download')").first();
    await dlItem.hover({ timeout: 5000 });
    await page.waitForTimeout(700);
    const mp4Item = page.locator("[role='menuitem']:has-text('MP4'), [role='menuitem']:has-text('Video')").last();
    await mp4Item.click({ timeout: 10_000 });

    const downloaded = await waitForDownload(page, before, 180_000);
    const dest = join(outputDir, `${stem}.mp4`);
    renameSync(downloaded, dest);
    return dest;
  } finally {
    await page.close().catch(() => {});
  }
}

export async function vidsGenerateMedia(params: {
  prompt: string;
  type: "video" | "image";
  aspect_ratio?: string;
  duration?: number;
  model?: string;
  output_dir: string;
  file_stem: string;
  doc_url?: string;
}): Promise<{ file: string; doc_url: string; engine: string }> {
  mkdirSync(params.output_dir, { recursive: true });
  mkdirSync(DOWNLOAD_DIR, { recursive: true });

  const { page } = await getVidsPage(params.doc_url);
  const capturedMedia: { url: string; contentType: string; buf: Buffer }[] = [];

  page.on("response", async (resp) => {
    try {
      const ct = (resp.headers()["content-type"] || "").toLowerCase();
      const url = resp.url();
      if (resp.status() === 200 && (ct.startsWith("video/") || (params.type === "image" && ct.startsWith("image/") && !url.includes("googleusercontent.com/a/")))) {
        const len = Number(resp.headers()["content-length"] || "0");
        if (len > 15_000 || ct.startsWith("video/")) {
          const buf = await resp.body().catch(() => Buffer.alloc(0));
          if (buf.length > 15_000) capturedMedia.push({ url, contentType: ct, buf });
        }
      }
    } catch {}
  });

  try {
    const docUrl = page.url();
    await dismissGettingStarted(page, params.aspect_ratio);

    if (params.type === "image") {
      const imgBtn = page.locator("button[aria-label='Generate an image']").first();
      await imgBtn.click({ timeout: 15_000 });
      await page.waitForTimeout(1200);

      const promptBox = page.locator("textarea, [contenteditable='true'], [aria-label*='Describe']").last();
      await promptBox.waitFor({ state: "visible", timeout: 15_000 });
      await promptBox.click();
      await promptBox.fill(params.prompt);
      await page.waitForTimeout(400);

      const genBtn = page.locator("button[aria-label='Generate'], button:has-text('Create'), button:has-text('Generate')").last();
      await genBtn.click({ timeout: 10_000 });

      const deadline = Date.now() + 120_000;
      while (Date.now() < deadline) {
        if (capturedMedia.length > 0) break;
        const imgs = await page.evaluate(() =>
          Array.from(document.querySelectorAll("img"))
            .filter((i) => i.offsetParent !== null && i.naturalWidth >= 256 && /^https?:|^blob:|^data:image/.test(i.src))
            .map((i) => i.src)
        );
        if (imgs.length > 0) {
          const src = imgs[imgs.length - 1];
          const res = await page.request.get(src).catch(() => null);
          if (res && res.ok()) {
            const buf = await res.body();
            if (buf.length > 10_000) {
              const dest = join(params.output_dir, `${params.file_stem}.png`);
              const { writeFileSync } = await import("node:fs");
              writeFileSync(dest, buf);
              return { file: dest, doc_url: docUrl, engine: "google-vids" };
            }
          }
        }
        await page.waitForTimeout(1500);
      }

      if (capturedMedia.length > 0) {
        const last = capturedMedia[capturedMedia.length - 1];
        const ext = last.contentType.includes("jpeg") ? "jpg" : "png";
        const dest = join(params.output_dir, `${params.file_stem}.${ext}`);
        const { writeFileSync } = await import("node:fs");
        writeFileSync(dest, last.buf);
        return { file: dest, doc_url: docUrl, engine: "google-vids" };
      }
      throw new Error("Google Vids image generation timed out without producing an image.");
    }

    // Video generation in Google Vids (Omni / Veo)
    const promptBox = page.locator("[aria-label^='Describe your video']").first();
    if (!(await promptBox.isVisible().catch(() => false))) {
      await page.locator("#content-library-rail-video-generation-element, button[aria-label='Generate an AI video clip']").first().click({ timeout: 15_000 });
      await promptBox.waitFor({ state: "visible", timeout: 15_000 });
    }

    await promptBox.click();
    await promptBox.fill(params.prompt);
    await page.waitForTimeout(500);

    const genBtn = page.locator("button[aria-label='Generate']").first();
    await genBtn.click({ timeout: 10_000 });

    // Wait up to 240s for video preview / network capture or Insert button
    const deadline = Date.now() + 240_000;
    while (Date.now() < deadline) {
      if (capturedMedia.some((m) => m.contentType.startsWith("video/"))) {
        const vid = capturedMedia.filter((m) => m.contentType.startsWith("video/")).pop()!;
        const dest = join(params.output_dir, `${params.file_stem}.mp4`);
        const { writeFileSync } = await import("node:fs");
        writeFileSync(dest, vid.buf);
        return { file: dest, doc_url: docUrl, engine: "google-vids" };
      }
      const insertBtn = page.locator("button:has-text('Insert')").last();
      if (await insertBtn.isVisible().catch(() => false)) {
        await insertBtn.click().catch(() => {});
        await page.waitForTimeout(2000);
        break;
      }
      await page.waitForTimeout(2000);
    }

    // Fallback: export the Vids project as MP4 via File -> Download
    const exported = await vidsExportDoc(docUrl, params.output_dir, params.file_stem);
    return { file: exported, doc_url: docUrl, engine: "google-vids" };
  } finally {
    await page.close().catch(() => {});
  }
}
