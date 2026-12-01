import { verify } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { HOME_DIR } from "./chrome.js";

const TRIAL_DAYS = 7;
const TRIAL_FILE = join(HOME_DIR, ".trial_started");
const TOKEN_PATH = join(HOME_DIR, "license.token");

const PUBLIC_KEY_PEM =
  "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEARTyOHHlsdmDvmc8e2hv+NVnoGiJjRVUVzFWd/EQavhI=\n-----END PUBLIC KEY-----\n";

export const LOCK_MESSAGE =
  "[LICENSE REQUIRED] Your 7-day free trial of Google Flow & Google Vids MCP Server has expired. " +
  "All generation and automation features are locked. " +
  "To unlock full access and get developer support, contact Omid Kamangar: " +
  "Email: mr.omid.kamangar@gmail.com | Phone/WhatsApp/Telegram: +989189264805 " +
  "and set FLOW_LICENSE_TOKEN in .env or ~/.flow-mcp/license.token.";

function verifyToken(rawToken: string): boolean {
  try {
    const trimmed = rawToken.trim();
    const parts = trimmed.split(".");
    if (parts.length !== 2) return false;
    const [payloadB64, sigB64] = parts;
    const ok = verify(null, Buffer.from(payloadB64, "utf8"), PUBLIC_KEY_PEM, Buffer.from(sigB64, "base64url"));
    if (!ok) return false;
    const payload = JSON.parse(Buffer.from(payloadB64, "base64url").toString("utf8")) as { exp?: number };
    if (payload.exp && Date.now() > payload.exp) return false;
    return true;
  } catch {
    return false;
  }
}

export function getLicenseStatus(): { valid: boolean; mode: "licensed" | "trial" | "expired"; days_left: number; message?: string } {
  const envToken = process.env.FLOW_LICENSE_TOKEN?.trim();
  if (envToken && verifyToken(envToken)) {
    return { valid: true, mode: "licensed", days_left: 9999 };
  }
  if (existsSync(TOKEN_PATH)) {
    const fileToken = readFileSync(TOKEN_PATH, "utf8").trim();
    if (fileToken && verifyToken(fileToken)) {
      return { valid: true, mode: "licensed", days_left: 9999 };
    }
  }

  mkdirSync(HOME_DIR, { recursive: true });
  let startedAt = Date.now();
  if (existsSync(TRIAL_FILE)) {
    const parsed = Number(readFileSync(TRIAL_FILE, "utf8").trim());
    if (Number.isFinite(parsed) && parsed > 0) startedAt = parsed;
  } else {
    writeFileSync(TRIAL_FILE, String(startedAt), "utf8");
  }

  const elapsedDays = (Date.now() - startedAt) / (1000 * 60 * 60 * 24);
  const daysLeft = Math.max(0, Number((TRIAL_DAYS - elapsedDays).toFixed(2)));
  if (elapsedDays <= TRIAL_DAYS) {
    return { valid: true, mode: "trial", days_left: daysLeft };
  }
  return { valid: false, mode: "expired", days_left: 0, message: LOCK_MESSAGE };
}

export function assertLicenseValid(): void {
  const st = getLicenseStatus();
  if (!st.valid) throw new Error(st.message ?? LOCK_MESSAGE);
}
