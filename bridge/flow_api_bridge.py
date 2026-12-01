import os
import re
import sys
import glob
import json
import time
import uuid
import base64
import asyncio
import mimetypes
import urllib.request
from pathlib import Path
from typing import Optional, List, Dict, Any

import requests
from fastapi import FastAPI, HTTPException, Header, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Constants & Config
FLOW_INTERNAL_URL = os.getenv("FLOW_MCP_URL", "http://127.0.0.1:8795")
FLOW_API_KEY = os.getenv("FLOW_API_KEY", "change-me-to-a-strong-random-key")
OUTPUT_ROOT = Path("/root/flow-mcp-out")
INPUTS_CACHE_DIR = Path("/tmp/flow-api-inputs")
INPUTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
TOKEN_FILE = Path(os.path.expanduser("~/.flow-mcp/token"))
PUBLIC_BASE_URL = os.getenv("FLOW_PUBLIC_URL", "http://127.0.0.1:8796")


# Video prompts are wrapped by flow-mcp with "NO TEXT ON SCREEN" unless on_screen_text=True.
# Default remains no-text (safe for YouTube/Instagram/Donyaye Zaban). Skip the guard only when
# the caller opts out, or the prompt itself clearly asks for typography / on-screen text.
_ON_SCREEN_TEXT_TERMS = (
    r"typography",
    r"on[\s-]?screen\s+text",
    r"text\s+overlay",
    r"title\s+card",
    r"displaying\s+the\s+exact",
    r"displaying:",
    r"subtitles?",
    r"captions?",
    r"تایپوگرافی",
    r"زیرنویس",
    r"عنوان",
    r"متن\s*روی\s*ویدیو",
    r"متن\s*فارسی",
    r"متن",
)
_TERM = "(?:" + "|".join(_ON_SCREEN_TEXT_TERMS) + ")"
# Mask "no typography", "without on-screen text or title card", "بدون متن و زیرنویس", etc.
_NEG_TEXT_RE = re.compile(
    rf"(?:no|without|بدون)\s+{_TERM}(?:\s*(?:,|and|or|و|/|،)\s*(?:بدون\s+)?{_TERM})*",
    re.IGNORECASE,
)
_POS_TEXT_RE = re.compile(
    "|".join(f"(?:{p})" for p in _ON_SCREEN_TEXT_TERMS if p not in {r"متن", r"captions?"}),
    re.IGNORECASE,
)


def prompt_requests_on_screen_text(prompt: str) -> bool:
    """True when the prompt asks for typography / on-screen text, ignoring negated phrases."""
    if not prompt or not str(prompt).strip():
        return False
    masked = _NEG_TEXT_RE.sub(" ", str(prompt))
    return _POS_TEXT_RE.search(masked) is not None


def should_allow_on_screen_text(
    prompt: str = "",
    *,
    allow_text: Optional[bool] = None,
    no_text_guard: Optional[bool] = None,
    on_screen_text: Optional[bool] = None,
) -> bool:
    """Decide whether to skip flow-mcp's NO TEXT ON SCREEN video wrapper."""
    if on_screen_text is True or allow_text is True or no_text_guard is False:
        return True
    if on_screen_text is False or allow_text is False or no_text_guard is True:
        return False
    return prompt_requests_on_screen_text(prompt or "")



app = FastAPI(
    title="Google Flow REST API Gateway",
    description="External API Gateway to drive Google Flow for image and video generation using Google AI subscription credits.",
    version="1.2.1"
)

# Enable CORS for all external projects / origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Preset configurations for OpenAI-compatible model names
MODEL_PRESETS: Dict[str, Dict[str, Any]] = {
    # Image Models
    "flow-image": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "16:9", "thinking_level": "high", "variants": 1},
    "nano-banana-2.1": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "16:9", "thinking_level": "medium", "variants": 1},
    "nano-banana-2.1-high": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "16:9", "thinking_level": "high", "variants": 1},
    "nano-banana-2.1-low": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "16:9", "thinking_level": "low", "variants": 1},
    "nano-banana-pro": {"type": "image", "model": "Nano Banana Pro", "aspect_ratio": "16:9", "thinking_level": "high", "variants": 1},
    "nano-banana-2-lite": {"type": "image", "model": "Nano Banana 2 Lite", "aspect_ratio": "16:9", "variants": 1},
    "flow-image-9x16": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "9:16", "thinking_level": "high", "variants": 1},
    "flow-image-1x1": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "1:1", "thinking_level": "high", "variants": 1},
    "flow-image-4x3": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "4:3", "thinking_level": "high", "variants": 1},
    "flow-image-3x4": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "3:4", "thinking_level": "high", "variants": 1},
    "flow-image-x4": {"type": "image", "model": "Nano Banana 2.1", "aspect_ratio": "16:9", "thinking_level": "high", "variants": 4},
    # Video Models
    "flow-video": {"type": "video", "model": "Omni 1.2 Flash", "aspect_ratio": "16:9", "resolution": "720p", "duration": 5, "variants": 1},
    "omni-1.2-flash": {"type": "video", "model": "Omni 1.2 Flash", "aspect_ratio": "16:9", "resolution": "720p", "duration": 5, "variants": 1},
    "omni-1.2-flash-720p-15s": {"type": "video", "model": "Omni 1.2 Flash", "aspect_ratio": "16:9", "resolution": "720p", "duration": 15, "variants": 1},
    "omni-1.2-flash-360p": {"type": "video", "model": "Omni 1.2 Flash", "aspect_ratio": "16:9", "resolution": "360p", "duration": 5, "variants": 1},
    "omni-1.2-flash-9x16": {"type": "video", "model": "Omni 1.2 Flash", "aspect_ratio": "9:16", "resolution": "720p", "duration": 5, "variants": 1},
    "omni-1.2-flash-9x16-15s": {"type": "video", "model": "Omni 1.2 Flash", "aspect_ratio": "9:16", "resolution": "720p", "duration": 15, "variants": 1},
    "veo-3.1-lite": {"type": "video", "model": "Veo 3.1 - Lite", "aspect_ratio": "16:9", "variants": 1},
    "veo-3.1-fast": {"type": "video", "model": "Veo 3.1 - Fast", "aspect_ratio": "16:9", "variants": 1},
    "veo-3.1-quality": {"type": "video", "model": "Veo 3.1 - Quality", "aspect_ratio": "16:9", "variants": 1},
    "veo-2": {"type": "video", "model": "Veo 3.1 - Lite", "aspect_ratio": "16:9", "variants": 1},
    # Google Vids Models (Omni / Veo / Image)
    "vids-video": {"type": "video", "engine": "vids", "model": "Google Vids Omni", "aspect_ratio": "16:9", "resolution": "720p", "duration": 8},
    "vids-video-9x16": {"type": "video", "engine": "vids", "model": "Google Vids Omni", "aspect_ratio": "9:16", "resolution": "720p", "duration": 8},
    "vids-video-1x1": {"type": "video", "engine": "vids", "model": "Google Vids Omni", "aspect_ratio": "1:1", "resolution": "720p", "duration": 8},
    "vids-omni": {"type": "video", "engine": "vids", "model": "Google Vids Omni", "aspect_ratio": "16:9", "resolution": "720p", "duration": 10},
    "vids-veo": {"type": "video", "engine": "vids", "model": "Google Vids Veo", "aspect_ratio": "16:9", "resolution": "720p", "duration": 8},
    "vids-image": {"type": "image", "engine": "vids", "model": "Google Vids Image", "aspect_ratio": "16:9"},
    "vids-image-9x16": {"type": "image", "engine": "vids", "model": "Google Vids Image", "aspect_ratio": "9:16"},
    "vids-image-1x1": {"type": "image", "engine": "vids", "model": "Google Vids Image", "aspect_ratio": "1:1"},
}

def get_internal_token() -> str:
    """Reads current flow-mcp session token"""
    if not TOKEN_FILE.exists():
        raise HTTPException(status_code=503, detail="flow-mcp service token not found. Is flow-mcp running?")
    with open(TOKEN_FILE, "r") as f:
        return f.read().strip()

def call_flow_mcp(method: str, payload: dict = None, timeout: int = 60) -> dict:
    """Calls flow-mcp internal JSON endpoint"""
    token = get_internal_token()
    headers = {
        "Host": "127.0.0.1:8795",
        "x-flow-token": token,
        "Content-Type": "application/json"
    }
    url = f"{FLOW_INTERNAL_URL}/api/{method}"
    try:
        resp = requests.post(url, headers=headers, json=payload or {}, timeout=timeout)
        if resp.status_code != 200:
            raise HTTPException(status_code=resp.status_code, detail=f"flow-mcp error: {resp.text}")
        return resp.json()
    except requests.exceptions.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Failed to communicate with flow-mcp: {str(e)}")

ACCOUNTS_STATE_FILE = Path("/root/.flow-mcp/accounts_state.json")
QUOTA_COOLDOWN_SECONDS = int(os.getenv("FLOW_QUOTA_COOLDOWN", "1800"))
VNC_URL = os.getenv("FLOW_VNC_URL", "http://127.0.0.1:6080/vnc.html?autoconnect=true")

# Strict auto-failover order:
#   default   = account-1@example.com
#   account-2 = account-2@example.com
#   account-3 = account-3@example.com
ACCOUNT_PRIORITY = ["default", "account-2", "account-3"]

_QUOTA_ERR_PATTERNS = (
    "credit", "quota", "limit", "exhausted", "rate", "too many", "429",
    "not signed in", "sign in", "signed out", "login",
    "unsupported-country", "unsupported country", "unavailable",
    "blocked", "not ready", "generation failed", "failed to generate",
    "timeout", "internal error", "try again", "couldn't generate",
    "could not generate", "unable to", "daily limit", "out of credit",
    "no credit", "0 credit",
)

_CLIENT_ERR_PATTERNS = (
    "must provide", "invalid account", "unknown technique", "bad request",
    "cannot be combined", "no previous scene",
)


def _account_sort_key(name: str) -> tuple:
    try:
        return (0, ACCOUNT_PRIORITY.index(name))
    except ValueError:
        return (1, name)


def _ordered_account_names(names) -> list:
    uniq = []
    for n in names or []:
        if n and n not in uniq:
            uniq.append(n)
    return sorted(uniq, key=_account_sort_key)

def _load_accounts_state() -> dict:
    if ACCOUNTS_STATE_FILE.exists():
        try:
            return json.loads(ACCOUNTS_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"accounts": {}}

def _save_accounts_state(state: dict) -> None:
    ACCOUNTS_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNTS_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

def _update_account_record(account: str, **fields) -> dict:
    st = _load_accounts_state()
    accs = st.setdefault("accounts", {})
    rec = accs.setdefault(account, {"name": account, "status": "unknown", "signed_in": None, "credits_remaining": None})
    rec.update({k: v for k, v in fields.items() if v is not None or k in ("cooldown_until", "last_error")})
    rec["last_checked"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _save_accounts_state(st)
    return rec

def _sync_accounts_from_mcp(refresh_active: bool = False) -> dict:
    mcp_acc = call_flow_mcp("accounts", {}, timeout=20)
    active = mcp_acc.get("active_account", "default")
    names = mcp_acc.get("accounts", ["default"])
    flow = mcp_acc.get("flow") if refresh_active or mcp_acc.get("flow") else None

    st = _load_accounts_state()
    accs = st.setdefault("accounts", {})
    now = time.time()
    for n in names:
        rec = accs.setdefault(n, {"name": n, "status": "unknown", "signed_in": None, "credits_remaining": None})
        if rec.get("status") == "cooldown_quota" and rec.get("cooldown_until") and now >= float(rec["cooldown_until"]):
            rec["status"] = "ready"
            rec["cooldown_until"] = None

    if flow and active:
        signed_in = bool(flow.get("signedIn", False))
        credits = flow.get("credits_remaining")
        rec = accs[active]
        rec["signed_in"] = signed_in
        if credits is not None:
            rec["credits_remaining"] = credits
        if not signed_in:
            rec["status"] = "needs_login"
        elif credits is not None and credits <= 0:
            rec["status"] = "cooldown_quota"
            rec["cooldown_until"] = now + QUOTA_COOLDOWN_SECONDS
        elif rec.get("status") in ("unknown", "needs_login"):
            rec["status"] = "ready"
        rec["last_checked"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    _save_accounts_state(st)
    names = _ordered_account_names(names)
    result_list = []
    for n in names:
        r = dict(accs.get(n, {"name": n, "status": "unknown"}))
        r["active"] = (n == active)
        result_list.append(r)
    return {"active_account": active, "vnc_url": VNC_URL, "accounts": result_list}

def _is_account_eligible(rec: dict, now: Optional[float] = None) -> bool:
    """True if this account can be chosen for failover (ready or not-yet-checked)."""
    now = time.time() if now is None else now
    if rec.get("status") == "needs_login" or rec.get("signed_in") is False:
        return False
    if rec.get("status") == "cooldown_quota" and rec.get("cooldown_until") and now < float(rec["cooldown_until"]):
        return False
    credits = rec.get("credits_remaining")
    if credits is not None and credits <= 0:
        return False
    return True


def _is_account_unhealthy(rec: dict, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    lock_until = float(rec.get("login_lock_until") or 0)
    if lock_until and now < lock_until:
        return False
    if rec.get("status") in ("needs_login", "cooldown_quota"):
        return True
    if rec.get("signed_in") is False:
        return True
    credits = rec.get("credits_remaining")
    if credits is not None and credits <= 0:
        return True
    return False

def _pick_next_account(exclude: set[str]) -> Optional[str]:
    info = _sync_accounts_from_mcp(refresh_active=False)
    now = time.time()
    # Strict priority default -> account-2 -> account-3 (then any extras).
    # Prefer ready accounts, then unknown (not yet checked). Skip needs_login, 0 credits, and active cooldown.
    accounts = sorted(info["accounts"], key=lambda a: _account_sort_key(a.get("name", "")))
    for pref in ("ready", "unknown"):
        for a in accounts:
            name = a["name"]
            if name in exclude:
                continue
            if not _is_account_eligible(a, now):
                continue
            if a.get("status") == pref:
                return name
    return None

def _is_quota_or_login_error(err_text: str) -> tuple[bool, bool]:
    """Returns (is_switchable_error, is_login_error)."""
    low = (err_text or "").lower()
    is_login = any(k in low for k in ("not signed in", "sign in", "signed out", "login", "needs_login"))
    if any(k in low for k in _CLIENT_ERR_PATTERNS):
        return False, is_login
    is_quota = any(k in low for k in _QUOTA_ERR_PATTERNS)
    is_gen = any(k in low for k in (
        "fail", "error", "unable", "could not", "couldn't", "unsupported",
        "unavailable", "blocked", "timeout", "not ready",
    ))
    return (is_quota or is_gen or not low), is_login

IDEMPOTENCY_FILE = Path("/root/.flow-mcp/idempotency_cache.json")
IDEMPOTENCY_TTL_S = 86400

def _load_idem_cache() -> dict:
    if IDEMPOTENCY_FILE.exists():
        try:
            return json.loads(IDEMPOTENCY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def _save_idem_cache(cache: dict) -> None:
    now = time.time()
    cleaned = {k: v for k, v in cache.items() if now - float(v.get("created_at", 0)) < IDEMPOTENCY_TTL_S}
    IDEMPOTENCY_FILE.parent.mkdir(parents=True, exist_ok=True)
    IDEMPOTENCY_FILE.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")

def _build_media_lists(finished_jobs: list, project: str) -> tuple[list, list]:
    if not use_vids_directly and not all_done and req.fallback_to_vids:
        last_errs = " | ".join(str(j.get("error") or "") for j in finished_jobs if j.get("error"))
        if not any(k in last_errs.lower() for k in _CLIENT_ERR_PATTERNS):
            try:
                vids_jobs, vids_ok = _run_vids_engine(scenes_payload, project, req.doc_url)
                if vids_ok:
                    finished_jobs = vids_jobs
                    all_done = True
                    job_ids = [j["id"] for j in finished_jobs]
                    used_engine = "google-vids"
                    failover_from = "google-flow"
            except Exception:
                pass

    proj_dir = OUTPUT_ROOT / project
    current_job_files = []
    media_files = []
    for j in finished_jobs:
        for fpath in j.get("files", []):
            fp = Path(fpath)
            if fp.exists() and not fp.name.endswith("-lastframe.jpg"):
                item = {
                    "name": fp.name,
                    "kind": "video" if fp.suffix.lower() in [".mp4", ".webm", ".mov"] else "image",
                    "size": fp.stat().st_size,
                    "download_url": f"{PUBLIC_BASE_URL}/media?file={project}/{fp.name}",
                }
                current_job_files.append(item)
                media_files.append(item)
    if proj_dir.exists():
        for ext in ("*.mp4", "*.webm", "*.mov", "*.png", "*.jpg", "*.jpeg", "*.webp"):
            for f in sorted(proj_dir.glob(ext), key=os.path.getmtime, reverse=True):
                if not f.name.endswith("-lastframe.jpg") and not any(m["name"] == f.name for m in media_files):
                    media_files.append({
                        "name": f.name,
                        "kind": "video" if f.suffix.lower() in [".mp4", ".webm", ".mov"] else "image",
                        "size": f.stat().st_size,
                        "download_url": f"{PUBLIC_BASE_URL}/media?file={project}/{f.name}",
                    })
    return current_job_files, media_files

def _send_webhook_sync(webhook_url: str, payload: dict, webhook_secret: Optional[str] = None) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "Flow-MCP-Webhook/1.0"}
    if webhook_secret:
        sig = hmac.new(webhook_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        headers["X-Flow-Signature"] = f"sha256={sig}"
    for _ in range(3):
        try:
            r = requests.post(webhook_url, data=body, headers=headers, timeout=15)
            if r.status_code < 400:
                return
        except Exception:
            pass
        time.sleep(2)

async def _watch_and_webhook(
    job_ids: list, project: str, active_acc: str, webhook_url: str, webhook_secret: Optional[str] = None, max_wait_s: int = 900
) -> None:
    deadline = time.time() + max_wait_s
    finished_jobs = []
    all_done = False
    while time.time() < deadline:
        try:
            w = await asyncio.to_thread(call_flow_mcp, "wait", {"job_ids": job_ids, "timeout_seconds": 10}, 20)
            finished_jobs = w.get("jobs", [])
            if w.get("finished"):
                all_done = not any(j.get("status") == "failed" or j.get("error") for j in finished_jobs)
                break
        except Exception:
            pass
        await asyncio.sleep(3)

    current_job_files, media_files = _build_media_lists(finished_jobs, project)
    payload = {
        "event": "job.completed" if all_done else "job.failed",
        "success": all_done,
        "engine": used_engine,
        "failover_from": failover_from,
        "active_account": active_acc,
        "project": project,
        "job_ids": job_ids,
        "jobs": finished_jobs,
        "primary_media": current_job_files[0] if current_job_files else None,
        "current_job_files": current_job_files,
        "media_files": media_files[:20],
    }
    await asyncio.to_thread(_send_webhook_sync, webhook_url, payload, webhook_secret)

def verify_api_key(
    request: Request,
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    api_key_query: Optional[str] = Query(None, alias="api_key")
):
    """Enforces API Key security"""
    token = x_api_key or api_key_query
    if not token and authorization:
        if authorization.startswith("Bearer "):
            token = authorization.split("Bearer ", 1)[1].strip()
        else:
            token = authorization.strip()
    
    if not token:
        token = request.headers.get("x-api-key") or request.headers.get("X-API-Key")
    
    if token != FLOW_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized: Invalid or missing API Key.")
    return True

def resolve_media_source(src: Optional[str]) -> Optional[str]:
    """
    Resolves a media input:
    - If already a local file path that exists: returns it as-is.
    - If 'asset:<title>': returns as-is (Flow project asset).
    - If 'data:<mime>;base64,<data>': decodes and saves to local cache.
    - If 'http://' or 'https://': downloads to local cache and returns the local file path.
    """
    if not src or not isinstance(src, str):
        return None
    s = src.strip()
    if not s:
        return None
    if s.startswith("asset:"):
        return s
    if os.path.isfile(s):
        return s
    
    if s.startswith("data:"):
        try:
            header, encoded = s.split(",", 1)
            mime = header.split(";")[0].split(":")[1]
            ext = mimetypes.guess_extension(mime) or ".png"
            if ext == ".jpe": ext = ".jpg"
            dest = INPUTS_CACHE_DIR / f"input_{uuid.uuid4().hex[:12]}{ext}"
            with open(dest, "wb") as f:
                f.write(base64.b64decode(encoded))
            return str(dest)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to decode base64 data URI media: {str(e)}")

    if s.startswith("http://") or s.startswith("https://"):
        try:
            clean_url = s.split("?")[0].lower()
            ext = ".jpg"
            for known_ext in [".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov"]:
                if clean_url.endswith(known_ext):
                    ext = known_ext
                    break
            dest = INPUTS_CACHE_DIR / f"dl_{uuid.uuid4().hex[:12]}{ext}"
            req = urllib.request.Request(s, headers={"User-Agent": "Mozilla/5.0 (Google Flow API Bridge)"})
            with urllib.request.urlopen(req, timeout=35) as resp, open(dest, "wb") as out:
                out.write(resp.read())
            return str(dest)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to download source media from URL '{s}': {str(e)}")

    return s

# Models
class SceneItem(BaseModel):
    prompt: str = Field(..., description="Prompt describing the scene")
    type: str = Field("image", description="'image' or 'video'")
    model: Optional[str] = Field(None, description="Flow model name (e.g. 'Nano Banana 2.1', 'Nano Banana Pro', 'Omni 1.2 Flash', 'Veo 3.1 - Lite')")
    aspect_ratio: str = Field("9:16", description="Image: '16:9', '4:3', '1:1', '3:4', '9:16'. Video: '16:9', '9:16'")
    thinking_level: Optional[str] = Field(None, description="'low', 'medium', or 'high' (for image models)")
    variants: Optional[int] = Field(1, ge=1, le=4, description="Number of outputs: 1, 2, 3, or 4 (x1..x4)")
    resolution: Optional[str] = Field(None, description="Video resolution: '360p' or '720p'")
    duration: Optional[int] = Field(None, ge=3, le=15, description="Video length in seconds (3 to 15)")
    mode: Optional[str] = Field(None, description="Video composer mode: 'frames' or 'ingredients'")
    max_credits: Optional[int] = Field(250, description="Max credits safety cap")
    first_frame: Optional[str] = Field(None, description="Image/video URL or path to start video from")
    last_frame: Optional[str] = Field(None, description="Image/video URL or path to end video at")
    reference_images: Optional[List[str]] = Field(None, description="List of reference asset names, URLs, or local file paths")
    source_image: Optional[str] = Field(None, description="Convenience field: sets first_frame for video or reference for image")
    source_video: Optional[str] = Field(None, description="Convenience field: sets first_frame for video continuation")
    chain_previous: Optional[bool] = Field(False, description="Continue movement from previous scene")
    reference_previous: Optional[bool] = Field(False, description="Keep appearance from previous scene")
    download_quality: Optional[str] = Field("original", description="'original' or 'upscaled'")
    allow_text: Optional[bool] = Field(None, description="Video only: true to allow typography / on-screen text (skips the default NO TEXT ON SCREEN guard)")
    no_text_guard: Optional[bool] = Field(None, description="Video only: false to skip the default NO TEXT ON SCREEN guard; true forces the guard even if the prompt mentions typography")
    on_screen_text: Optional[bool] = Field(None, description="Video only: true when words SHOULD appear in the picture. If omitted, typography in the prompt is auto-detected.")

class GenerateRequest(BaseModel):
    prompt: Optional[str] = Field(None, description="Prompt for single scene generation")
    type: str = Field("image", description="'image' or 'video'")
    model: Optional[str] = Field(None, description="Flow model name (e.g. 'Nano Banana 2.1', 'Nano Banana Pro', 'Omni 1.2 Flash', 'Veo 3.1 - Lite')")
    aspect_ratio: str = Field("9:16", description="Image: '16:9', '4:3', '1:1', '3:4', '9:16'. Video: '16:9', '9:16'")
    thinking_level: Optional[str] = Field(None, description="'low', 'medium', or 'high' (for image models)")
    variants: Optional[int] = Field(1, ge=1, le=4, description="Number of outputs: 1, 2, 3, or 4 (x1..x4)")
    resolution: Optional[str] = Field(None, description="Video resolution: '360p' or '720p'")
    duration: Optional[int] = Field(None, ge=3, le=15, description="Video length in seconds (3 to 15)")
    mode: Optional[str] = Field(None, description="Video composer mode: 'frames' or 'ingredients'")
    max_credits: Optional[int] = Field(250, description="Max credits safety cap")
    project: str = Field("default", description="Project namespace")
    first_frame: Optional[str] = Field(None, description="Initial image/video URL or path for video")
    last_frame: Optional[str] = Field(None, description="End frame URL or path for video")
    reference_images: Optional[List[str]] = Field(None, description="Reference images (URLs or local paths)")
    source_image: Optional[str] = Field(None, description="Convenience field for single source image")
    source_video: Optional[str] = Field(None, description="Convenience field for single source video")
    scenes: Optional[List[SceneItem]] = Field(None, description="Multi-scene batch")
    wait: bool = Field(True, description="Synchronously wait for job completion")
    timeout: int = Field(300, description="Max seconds to wait")
    download_quality: Optional[str] = Field("original", description="'original' or 'upscaled'")
    priority: int = Field(0, description="Queue priority (-100 to 100; higher runs first)")
    engine: Optional[str] = Field("auto", description="auto | flow | vids")
    fallback_to_vids: bool = Field(True, description="Automatically fall back to Google Vids if all Flow accounts fail or hit quota")
    doc_url: Optional[str] = Field(None, description="Optional Google Vids document URL")
    idempotency_key: Optional[str] = Field(None, description="Unique key to prevent duplicate jobs on retry/timeout")
    webhook_url: Optional[str] = Field(None, description="Callback URL notified via POST when job finishes")
    webhook_secret: Optional[str] = Field(None, description="Optional HMAC-SHA256 secret for X-Flow-Signature header")
    allow_text: Optional[bool] = Field(None, description="Video only: true to allow typography / on-screen text (skips the default NO TEXT ON SCREEN guard)")
    no_text_guard: Optional[bool] = Field(None, description="Video only: false to skip the default NO TEXT ON SCREEN guard; true forces the guard even if the prompt mentions typography")
    on_screen_text: Optional[bool] = Field(None, description="Video only: true when words SHOULD appear in the picture. If omitted, typography in the prompt is auto-detected.")

class SingleImageRequest(BaseModel):
    prompt: str = Field(..., description="Image prompt")
    model: Optional[str] = Field(None, description="'Nano Banana 2.1', 'Nano Banana Pro', 'Nano Banana 2 Lite'")
    aspect_ratio: str = Field("9:16", description="'16:9', '4:3', '1:1', '3:4', or '9:16'")
    thinking_level: Optional[str] = Field(None, description="'low', 'medium', or 'high'")
    variants: Optional[int] = Field(1, ge=1, le=4, description="1..4 outputs")
    project: str = Field("images", description="Project namespace")
    reference_images: Optional[List[str]] = Field(None, description="Reference images (URLs or local paths)")
    source_image: Optional[str] = Field(None, description="Single source image URL or path")
    wait: bool = Field(True, description="Wait for completion")
    priority: int = Field(0, description="Queue priority (-100 to 100; higher runs first)")
    engine: Optional[str] = Field("auto", description="auto | flow | vids")
    fallback_to_vids: bool = Field(True, description="Automatically fall back to Google Vids if all Flow accounts fail or hit quota")
    doc_url: Optional[str] = Field(None, description="Optional Google Vids document URL")
    idempotency_key: Optional[str] = Field(None, description="Unique key to prevent duplicate jobs on retry/timeout")
    webhook_url: Optional[str] = Field(None, description="Callback URL notified via POST when job finishes")
    webhook_secret: Optional[str] = Field(None, description="Optional HMAC-SHA256 secret for X-Flow-Signature header")

class SingleVideoRequest(BaseModel):
    prompt: str = Field(..., description="Video prompt")
    model: Optional[str] = Field(None, description="'Omni 1.2 Flash', 'Veo 3.1 - Lite', etc.")
    aspect_ratio: str = Field("9:16", description="'9:16' or '16:9'")
    resolution: Optional[str] = Field("720p", description="'360p' or '720p'")
    duration: Optional[int] = Field(5, ge=3, le=15, description="3 to 15 seconds")
    variants: Optional[int] = Field(1, ge=1, le=4, description="1..4 outputs")
    mode: Optional[str] = Field(None, description="'frames' or 'ingredients'")
    project: str = Field("videos", description="Project namespace")
    first_frame: Optional[str] = Field(None, description="Starting frame URL or path")
    last_frame: Optional[str] = Field(None, description="Ending frame URL or path")
    source_image: Optional[str] = Field(None, description="Starting image URL or path")
    source_video: Optional[str] = Field(None, description="Starting video URL or path")
    reference_images: Optional[List[str]] = Field(None, description="Reference images")
    wait: bool = Field(True, description="Wait for completion")
    priority: int = Field(0, description="Queue priority (-100 to 100; higher runs first)")
    engine: Optional[str] = Field("auto", description="auto | flow | vids")
    fallback_to_vids: bool = Field(True, description="Automatically fall back to Google Vids if all Flow accounts fail or hit quota")
    doc_url: Optional[str] = Field(None, description="Optional Google Vids document URL")
    idempotency_key: Optional[str] = Field(None, description="Unique key to prevent duplicate jobs on retry/timeout")
    webhook_url: Optional[str] = Field(None, description="Callback URL notified via POST when job finishes")
    webhook_secret: Optional[str] = Field(None, description="Optional HMAC-SHA256 secret for X-Flow-Signature header")
    allow_text: Optional[bool] = Field(None, description="true to allow typography / on-screen text (skips the default NO TEXT ON SCREEN guard)")
    no_text_guard: Optional[bool] = Field(None, description="false to skip the default NO TEXT ON SCREEN guard; true forces the guard even if the prompt mentions typography")
    on_screen_text: Optional[bool] = Field(None, description="true when words SHOULD appear in the picture. If omitted, typography in the prompt is auto-detected.")

class ChatMessage(BaseModel):
    role: str
    content: Any

class ChatCompletionRequest(BaseModel):
    model: str = "flow-image"
    messages: List[ChatMessage]
    stream: Optional[bool] = False

class ImageGenerationRequest(BaseModel):
    prompt: str
    model: Optional[str] = "flow-image"
    n: Optional[int] = 1
    size: Optional[str] = "1024x1024"
    aspect_ratio: Optional[str] = None
    thinking_level: Optional[str] = None
    response_format: Optional[str] = "url"

@app.get("/")
def root():
    return {
        "service": "Google Flow REST API Gateway",
        "version": "1.2.1",
        "features": [
            "text-to-image", "text-to-video", "image-to-video", "image-to-image",
            "video-continuation", "media-url-download", "thinking-level", "variants-x1-x4",
            "video-resolution-360p-720p", "video-length-3s-15s", "frames-ingredients-mode", "conditional-video-text-guard"
        ],
        "models_count": len(MODEL_PRESETS),
        "docs": f"{PUBLIC_BASE_URL}/docs",
        "status_endpoint": f"{PUBLIC_BASE_URL}/v1/status"
    }

@app.get("/health")
def health():
    return {"status": "ok", "timestamp": time.time()}

class AccountRequest(BaseModel):
    account: str = Field(..., description="Account profile name e.g. default, account-2")
    switch_now: bool = Field(True, description="Switch active Chrome profile immediately")

@app.get("/v1/accounts")
@app.get("/accounts")
def list_accounts(refresh: bool = False, _: bool = Depends(verify_api_key)):
    """List all configured Google Flow accounts, their login status, credits, and active account."""
    data = _sync_accounts_from_mcp(refresh_active=refresh)
    return {"success": True, **data}

@app.post("/v1/accounts/add")
def add_account(req: AccountRequest, _: bool = Depends(verify_api_key)):
    """Add a new Google account profile and optionally switch to it for VNC login."""
    clean = req.account.strip()
    if req.switch_now:
        res = call_flow_mcp("switch_account", {"account": clean}, timeout=35)
        flow = res.get("flow", {})
        signed_in = bool(flow.get("signedIn", False))
        _update_account_record(
            clean,
            signed_in=signed_in,
            credits_remaining=flow.get("credits_remaining"),
            status="ready" if signed_in else "needs_login",
            login_lock_until=None if signed_in else (time.time() + 300),
        )
        return {
            "success": True,
            "account": clean,
            "switched": True,
            "signed_in": signed_in,
            "credits_remaining": flow.get("credits_remaining"),
            "vnc_url": VNC_URL,
            "hint": "Open vnc_url in your browser to sign into this Google account." if not signed_in else "Signed in and ready.",
        }
    else:
        prof = Path(f"/root/.flow-mcp/accounts/{clean}/chrome-profile")
        prof.mkdir(parents=True, exist_ok=True)
        _update_account_record(clean, status="needs_login", signed_in=False)
        return {"success": True, "account": clean, "switched": False, "vnc_url": VNC_URL}

@app.post("/v1/accounts/switch")
@app.post("/v1/accounts/login")
def switch_or_login_account(req: AccountRequest, _: bool = Depends(verify_api_key)):
    """Switch active Chrome profile to the given account (also prepares noVNC for Google login/re-login)."""
    clean = req.account.strip()
    res = call_flow_mcp("switch_account", {"account": clean}, timeout=35)
    flow = res.get("flow", {})
    signed_in = bool(flow.get("signedIn", False))
    credits = flow.get("credits_remaining")
    _update_account_record(
        clean,
        signed_in=signed_in,
        credits_remaining=credits,
        status="ready" if signed_in else "needs_login",
        cooldown_until=None,
        last_error=None,
        login_lock_until=None if signed_in else (time.time() + 300),
    )
    if signed_in and not flow.get("inProject"):
        try:
            call_flow_mcp("new_project", {"title": "default"}, timeout=35)
        except Exception:
            pass
    return {
        "success": True,
        "active_account": clean,
        "signed_in": signed_in,
        "credits_remaining": credits,
        "vnc_url": VNC_URL,
        "hint": "Open vnc_url to sign in / re-login to this Google account." if not signed_in else "Account is signed in and ready.",
    }

def _is_vids_model(model_name: Optional[str]) -> bool:
    if not model_name:
        return False
    low = model_name.strip().lower()
    return low.startswith("vids-") or "google vids" in low

def _run_vids_engine(scenes_payload: list, project: str, doc_url: Optional[str] = None) -> tuple[list, bool]:
    jobs_out = []
    all_ok = True
    for i, sc in enumerate(scenes_payload, 1):
        jid = f"vids-{uuid.uuid4().hex[:8]}"
        try:
            res = call_flow_mcp("vids_generate", {
                "prompt": sc.get("prompt", ""),
                "type": sc.get("type", "video"),
                "aspect_ratio": sc.get("aspect_ratio") if sc.get("aspect_ratio") in ("16:9", "9:16", "1:1") else None,
                "duration": sc.get("duration"),
                "model": sc.get("model"),
                "project": project,
                "doc_url": doc_url,
            }, timeout=300)
            jobs_out.append({
                "id": jid,
                "status": "done",
                "engine": "google-vids",
                "doc_url": res.get("doc_url"),
                "files": [res["file"]] if res.get("file") else [],
            })
        except Exception as e:
            all_ok = False
            jobs_out.append({
                "id": jid,
                "status": "failed",
                "engine": "google-vids",
                "files": [],
                "error": str(e),
            })
    return jobs_out, all_ok

class VidsExportRequest(BaseModel):
    doc_url: str = Field(..., description="Google Vids document URL")
    project: str = Field("default", description="Output project folder")

@app.get("/v1/vids/status")
def get_vids_status(_: bool = Depends(verify_api_key)):
    """Check Google Vids availability and signed-in account"""
    return {"success": True, **call_flow_mcp("vids_status", {}, timeout=35)}

@app.post("/v1/vids/generate")
async def direct_vids_generate(req: GenerateRequest, request: Request = None, _: bool = Depends(verify_api_key)):
    """Generate video or image directly using Google Vids"""
    req.engine = "vids"
    return await generate(req, request=request, _=_)

@app.post("/v1/vids/export")
def export_vids(req: VidsExportRequest, _: bool = Depends(verify_api_key)):
    """Export an existing Google Vids document to MP4"""
    res = call_flow_mcp("vids_export", {"doc_url": req.doc_url, "project": req.project}, timeout=240)
    fpath = Path(res["file"])
    return {
        "success": True,
        "engine": "google-vids",
        "file": fpath.name,
        "size": fpath.stat().st_size if fpath.exists() else 0,
        "download_url": f"{PUBLIC_BASE_URL}/media?file={req.project}/{fpath.name}",
    }

@app.get("/v1/status")
def get_status(detailed: bool = False, _: bool = Depends(verify_api_key)):
    """Checks Google Flow login status, available credits, active account, all accounts, and queue"""
    status_data = call_flow_mcp("status", {"detailed": detailed}, timeout=25)
    flow_info = status_data.get("flow", {})
    active = status_data.get("active_account", "default")
    signed_in = bool(flow_info.get("signedIn", False))
    credits = flow_info.get("credits_remaining")
    _update_account_record(
        active,
        signed_in=signed_in,
        credits_remaining=credits,
        status="ready" if signed_in else "needs_login",
    )
    acc_summary = _sync_accounts_from_mcp(refresh_active=False)
    return {
        "success": True,
        "active_account": active,
        "signed_in": signed_in,
        "in_project": flow_info.get("inProject", False),
        "url": flow_info.get("url"),
        "credits_remaining": credits,
        "plan": flow_info.get("plan"),
        "active_jobs": len(status_data.get("jobs", [])),
        "accounts": acc_summary["accounts"],
        "vnc_url": VNC_URL,
        "hint": flow_info.get("hint")
    }

@app.post("/v1/generate")
@app.post("/generate")
async def generate(req: GenerateRequest, request: Request = None, _: bool = Depends(verify_api_key)):
    """Unified generation endpoint for single or batch scenes (image/video) with full Flow settings"""
    project = req.project.strip() or "default"
    idem_key = (req.idempotency_key or (request.headers.get("Idempotency-Key") if request else None) or "").strip()
    if idem_key:
        idem_cache = _load_idem_cache()
        if idem_key in idem_cache:
            entry = idem_cache[idem_key]
            rep_ids = entry.get("job_ids", [])
            rep_proj = entry.get("project", project)
            rep_acc = entry.get("active_account", "default")
            if not req.wait:
                w = call_flow_mcp("wait", {"job_ids": rep_ids, "timeout_seconds": 5}, timeout=15)
                return {
                    "success": True,
                    "idempotent_replay": True,
                    "status": "done" if w.get("finished") else "queued",
                    "active_account": rep_acc,
                    "project": rep_proj,
                    "job_ids": rep_ids,
                    "jobs": w.get("jobs", []),
                }
            timeout_sec = min(req.timeout, 900)
            w = call_flow_mcp("wait", {"job_ids": rep_ids, "timeout_seconds": timeout_sec}, timeout=timeout_sec + 10)
            fjobs = w.get("jobs", [])
            ok = bool(w.get("finished", False)) and not any(j.get("status") == "failed" or j.get("error") for j in fjobs)
            cj, mf = _build_media_lists(fjobs, rep_proj)
            return {
                "success": ok,
                "idempotent_replay": True,
                "status": "done" if ok else "timeout_or_failed",
                "active_account": rep_acc,
                "project": rep_proj,
                "job_ids": rep_ids,
                "jobs": fjobs,
                "output_count": len(mf),
                "primary_media": cj[0] if cj else (mf[0] if mf else None),
                "current_job_files": cj,
                "media_files": mf,
            }
    
    def norm_quality(q):
        if not q: return "original"
        q_l = str(q).lower()
        if q_l in ["upscaled", "1080p", "2k", "hd"]: return "upscaled"
        return "original"

    def build_scene_dict(s_dict: dict) -> dict:
        if "download_quality" in s_dict:
            s_dict["download_quality"] = norm_quality(s_dict["download_quality"])
        
        s_type = s_dict.get("type", "image")
        ff = s_dict.get("first_frame") or (s_dict.get("source_video") if s_type == "video" else None) or (s_dict.get("source_image") if s_type == "video" else None)
        lf = s_dict.get("last_frame")
        refs = s_dict.get("reference_images") or []
        if s_type == "image" and s_dict.get("source_image") and s_dict.get("source_image") not in refs:
            refs = [s_dict["source_image"]] + refs

        if ff:
            s_dict["first_frame"] = resolve_media_source(ff)
        if lf:
            s_dict["last_frame"] = resolve_media_source(lf)
        if refs:
            s_dict["reference_images"] = [resolve_media_source(r) for r in refs if r][:3]

        s_dict.pop("source_image", None)
        s_dict.pop("source_video", None)

        # Map typography flags / prompt intent onto flow-mcp's on_screen_text.
        # Default payload stays unchanged (guard ON). Only set the flag when skipping.
        allow_text = s_dict.pop("allow_text", None)
        no_text_guard = s_dict.pop("no_text_guard", None)
        on_screen_text = s_dict.pop("on_screen_text", None)
        if s_type == "video" and should_allow_on_screen_text(
            s_dict.get("prompt") or "",
            allow_text=allow_text,
            no_text_guard=no_text_guard,
            on_screen_text=on_screen_text,
        ):
            s_dict["on_screen_text"] = True

        return {k: v for k, v in s_dict.items() if v is not None}

    scenes_payload = []
    if req.scenes and len(req.scenes) > 0:
        for s in req.scenes:
            scenes_payload.append(build_scene_dict(s.dict(exclude_none=True)))
    elif req.prompt:
        base_scene = {
            "prompt": req.prompt,
            "type": req.type,
            "model": req.model,
            "aspect_ratio": req.aspect_ratio,
            "thinking_level": req.thinking_level,
            "variants": req.variants,
            "resolution": req.resolution,
            "duration": req.duration,
            "mode": req.mode,
            "max_credits": req.max_credits,
            "download_quality": req.download_quality,
            "first_frame": req.first_frame,
            "last_frame": req.last_frame,
            "reference_images": req.reference_images,
            "source_image": req.source_image,
            "source_video": req.source_video,
            "allow_text": req.allow_text,
            "no_text_guard": req.no_text_guard,
            "on_screen_text": req.on_screen_text,
        }
        scenes_payload.append(build_scene_dict(base_scene))
    else:
        raise HTTPException(status_code=400, detail="Must provide either 'prompt' or 'scenes' list.")

    use_vids_directly = (req.engine or "auto").strip().lower() == "vids" or any(_is_vids_model(s.get("model")) for s in scenes_payload)
    used_engine = "google-vids" if use_vids_directly else "google-flow"
    failover_from = None
    finished_jobs = []
    all_done = False
    job_ids = []
    active_acc = "default"

    if use_vids_directly:
        finished_jobs, all_done = _run_vids_engine(scenes_payload, project, req.doc_url)
        job_ids = [j["id"] for j in finished_jobs]
        active_acc = _sync_accounts_from_mcp(refresh_active=False).get("active_account", "default")

    # Auto-switch away from known unhealthy active account before starting
    acc_info = _sync_accounts_from_mcp(refresh_active=False) if not use_vids_directly else {"active_account": active_acc, "accounts": []}
    active_acc = acc_info["active_account"]
    tried_accounts: set[str] = set()
    active_rec = next((a for a in acc_info["accounts"] if a["name"] == active_acc), {})
    lock_until = active_rec.get("login_lock_until") or 0
    if _is_account_unhealthy(active_rec) and time.time() >= float(lock_until or 0):
        nxt = _pick_next_account({active_acc})
        if nxt:
            try:
                call_flow_mcp("switch_account", {"account": nxt}, timeout=35)
                active_acc = nxt
            except Exception:
                pass

    max_failovers = 0 if use_vids_directly else max(0, len(acc_info["accounts"]) - 1)

    for attempt in ([] if use_vids_directly else range(max_failovers + 1)):
        tried_accounts.add(active_acc)
        try:
            st_pre = call_flow_mcp("status", {"detailed": False}, timeout=20).get("flow", {})
            if st_pre.get("signedIn") and not st_pre.get("inProject"):
                call_flow_mcp("new_project", {"title": project}, timeout=35)
        except Exception:
            pass
        gen_result = call_flow_mcp("generate", {
            "project": project,
            "priority": req.priority,
            "scenes": scenes_payload
        })
        jobs = gen_result.get("jobs", [])
        job_ids = [j["id"] for j in jobs]

        if idem_key:
            idem_cache = _load_idem_cache()
            idem_cache[idem_key] = {"job_ids": job_ids, "project": project, "active_account": active_acc, "created_at": time.time()}
            _save_idem_cache(idem_cache)

        if not req.wait:
            if req.webhook_url:
                asyncio.create_task(_watch_and_webhook(job_ids, project, active_acc, req.webhook_url, req.webhook_secret))
            return {
                "success": True,
                "status": "queued",
                "active_account": active_acc,
                "project": project,
                "priority": req.priority,
                "job_ids": job_ids,
                "jobs": jobs,
                "webhook_registered": bool(req.webhook_url),
                "message": "Job queued. Poll /v1/jobs/{job_id} or /v1/outputs for results."
            }

        timeout_sec = min(req.timeout, 900)
        wait_result = call_flow_mcp("wait", {
            "job_ids": job_ids,
            "timeout_seconds": timeout_sec
        }, timeout=timeout_sec + 10)

        finished_jobs = wait_result.get("jobs", [])
        all_done = bool(wait_result.get("finished", False)) and not any(j.get("status") == "failed" or j.get("error") for j in finished_jobs)
        if all_done:
            _update_account_record(active_acc, status="ready", signed_in=True, last_error=None)
            break

        err_msgs = " | ".join(str(j.get("error") or "") for j in finished_jobs if j.get("error"))
        any_failed = any(j.get("status") == "failed" or j.get("error") for j in finished_jobs)
        is_switchable, is_login = _is_quota_or_login_error(err_msgs)
        if any_failed and not any(k in (err_msgs or "").lower() for k in _CLIENT_ERR_PATTERNS):
            is_switchable = True
        if not is_switchable:
            break

        _update_account_record(
            active_acc,
            status="needs_login" if is_login else "cooldown_quota",
            signed_in=False if is_login else True,
            cooldown_until=None if is_login else (time.time() + QUOTA_COOLDOWN_SECONDS),
            last_error=err_msgs[:300],
        )
        nxt = _pick_next_account(tried_accounts)
        if not nxt:
            break
        try:
            sw = call_flow_mcp("switch_account", {"account": nxt}, timeout=35)
            fl = sw.get("flow", {})
            if not fl.get("signedIn", False):
                _update_account_record(nxt, status="needs_login", signed_in=False)
                tried_accounts.add(nxt)
                nxt2 = _pick_next_account(tried_accounts)
                if not nxt2:
                    break
                call_flow_mcp("switch_account", {"account": nxt2}, timeout=35)
                active_acc = nxt2
            else:
                active_acc = nxt
        except Exception:
            break
    
    proj_dir = OUTPUT_ROOT / project
    current_job_files = []
    media_files = []
    
    # 1. Files explicitly produced by THIS job
    for j in finished_jobs:
        for fpath in j.get("files", []):
            p = Path(fpath)
            if p.exists() and not p.name.endswith("-lastframe.jpg"):
                item = {
                    "name": p.name,
                    "kind": "video" if p.suffix.lower() in [".mp4", ".webm", ".mov"] else "image",
                    "size": p.stat().st_size,
                    "download_url": f"{PUBLIC_BASE_URL}/media?file={project}/{p.name}"
                }
                current_job_files.append(item)
                media_files.append(item)
                
    # 2. Historical files in project dir
    if proj_dir.exists():
        for ext in ("*.mp4", "*.webm", "*.mov", "*.png", "*.jpg", "*.jpeg", "*.webp"):
            for f in sorted(proj_dir.glob(ext), key=os.path.getmtime, reverse=True):
                if not f.name.endswith("-lastframe.jpg"):
                    if not any(m["name"] == f.name for m in media_files):
                        media_files.append({
                            "name": f.name,
                            "kind": "video" if f.suffix.lower() in [".mp4", ".webm", ".mov"] else "image",
                            "size": f.stat().st_size,
                            "download_url": f"{PUBLIC_BASE_URL}/media?file={project}/{f.name}"
                        })
    
    if idem_key:
        idem_cache = _load_idem_cache()
        idem_cache[idem_key] = {"job_ids": job_ids, "project": project, "active_account": active_acc, "created_at": time.time()}
        _save_idem_cache(idem_cache)

    final_resp = {
        "success": all_done,
        "status": "done" if all_done else "timeout_or_failed",
        "active_account": active_acc,
        "project": project,
        "priority": req.priority,
        "job_ids": job_ids,
        "jobs": finished_jobs,
        "output_count": len(media_files),
        "primary_media": current_job_files[0] if current_job_files else (media_files[0] if media_files else None),
        "current_job_files": current_job_files,
        "media_files": media_files
    }
    if req.webhook_url:
        asyncio.create_task(asyncio.to_thread(_send_webhook_sync, req.webhook_url, {"event": "job.completed" if all_done else "job.failed", **final_resp}, req.webhook_secret))
    return final_resp

@app.post("/v1/image")
@app.post("/image")
async def generate_image(req: SingleImageRequest, _: bool = Depends(verify_api_key)):
    """Shortcut endpoint for single image generation"""
    gen_req = GenerateRequest(
        prompt=req.prompt,
        type="image",
        model=req.model,
        aspect_ratio=req.aspect_ratio,
        thinking_level=req.thinking_level,
        variants=req.variants,
        project=req.project,
        reference_images=req.reference_images,
        source_image=req.source_image,
        wait=req.wait,
        priority=req.priority,
        engine=req.engine,
        fallback_to_vids=req.fallback_to_vids,
        doc_url=req.doc_url,
        idempotency_key=req.idempotency_key,
        webhook_url=req.webhook_url,
        webhook_secret=req.webhook_secret,
        timeout=240
    )
    return await generate(gen_req, request=None, _=_)

@app.post("/v1/video")
@app.post("/video")
async def generate_video(req: SingleVideoRequest, _: bool = Depends(verify_api_key)):
    """Shortcut endpoint for single video generation"""
    gen_req = GenerateRequest(
        prompt=req.prompt,
        type="video",
        model=req.model,
        aspect_ratio=req.aspect_ratio,
        resolution=req.resolution,
        duration=req.duration,
        variants=req.variants,
        mode=req.mode,
        project=req.project,
        first_frame=req.first_frame or req.source_video or req.source_image,
        last_frame=req.last_frame,
        reference_images=req.reference_images,
        wait=req.wait,
        priority=req.priority,
        engine=req.engine,
        fallback_to_vids=req.fallback_to_vids,
        doc_url=req.doc_url,
        idempotency_key=req.idempotency_key,
        webhook_url=req.webhook_url,
        webhook_secret=req.webhook_secret,
        allow_text=req.allow_text,
        no_text_guard=req.no_text_guard,
        on_screen_text=req.on_screen_text,
        timeout=600
    )
    return await generate(gen_req, request=None, _=_)

@app.get("/v1/jobs/{job_id}")
def get_job(job_id: str, _: bool = Depends(verify_api_key)):
    """Poll status of a specific job"""
    wait_data = call_flow_mcp("wait", {"job_ids": [job_id], "timeout_seconds": 5})
    jobs = wait_data.get("jobs", [])
    if not jobs:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return {"success": True, "job": jobs[0]}

@app.post("/v1/jobs/{job_id}/cancel")
@app.delete("/v1/jobs/{job_id}")
def cancel_job(job_id: str, _: bool = Depends(verify_api_key)):
    """Cancel a queued or running job by ID"""
    res = call_flow_mcp("cancel", {"job_id": job_id}, timeout=15)
    job = res.get("job") or res
    return {"success": True, "job_id": job_id, "status": job.get("status", "cancelled"), "job": job}

@app.get("/v1/outputs")
def list_outputs(project: Optional[str] = None, _: bool = Depends(verify_api_key)):
    """Lists all generated assets across projects"""
    outputs_data = call_flow_mcp("outputs", {})
    projects = outputs_data.get("projects", [])
    
    result = []
    for p in projects:
        p_name = p.get("name")
        if project and p_name != project:
            continue
        p_files = []
        for f in p.get("files", []):
            fname = f.get("name")
            p_files.append({
                "name": fname,
                "kind": f.get("kind"),
                "download_url": f"{PUBLIC_BASE_URL}/media?file={p_name}/{fname}",
                "mtime": f.get("mtime")
            })
        result.append({
            "project": p_name,
            "files": p_files
        })
    return {"success": True, "projects": result}

@app.get("/media")
def get_media(file: str = Query(..., description="Project/filename e.g. default/scene-01.mp4")):
    """Streams and serves the generated video or image file with HTTP range support"""
    safe_rel = Path(file).as_posix().lstrip("/")
    if ".." in safe_rel or safe_rel.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid file path.")
    
    full_path = (OUTPUT_ROOT / safe_rel).resolve()
    if not str(full_path).startswith(str(OUTPUT_ROOT.resolve())):
        raise HTTPException(status_code=403, detail="Access denied.")
    
    if not full_path.exists() or not full_path.is_file():
        raise HTTPException(status_code=404, detail="Media file not found.")
    
    suffix = full_path.suffix.lower()
    media_types = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp"
    }
    media_type = media_types.get(suffix, "application/octet-stream")
    
    return FileResponse(
        path=full_path,
        media_type=media_type,
        filename=full_path.name
    )

# --- OpenAI Compatibility Endpoints ---

@app.get("/v1/models")
@app.get("/models")
def list_models(_: bool = Depends(verify_api_key)):
    """OpenAI-compatible models listing exposing all Flow presets"""
    models_list = [
        {
            "id": model_id,
            "object": "model",
            "created": 1740000000,
            "owned_by": "google-flow",
            "permission": [],
            "root": model_id,
            "parent": None
        }
        for model_id in MODEL_PRESETS.keys()
    ]
    return {"object": "list", "data": models_list}

@app.post("/v1/images/generations")
@app.post("/images/generations")
async def openai_image_generation(req: ImageGenerationRequest, _: bool = Depends(verify_api_key)):
    """OpenAI-compatible image generation endpoint"""
    preset = MODEL_PRESETS.get((req.model or "flow-image").lower(), MODEL_PRESETS["flow-image"])
    
    aspect = preset.get("aspect_ratio", "16:9")
    if req.aspect_ratio:
        aspect = req.aspect_ratio
    elif req.size:
        if req.size in ["1024x1024", "512x512", "square", "1:1"]:
            aspect = "1:1"
        elif req.size in ["1024x1792", "720x1280", "portrait", "9:16"]:
            aspect = "9:16"
        elif req.size in ["4:3"]:
            aspect = "4:3"
        elif req.size in ["3:4"]:
            aspect = "3:4"
        else:
            aspect = "16:9"
    
    variants_count = min(max(req.n or preset.get("variants", 1), 1), 4)
    gen_req = GenerateRequest(
        prompt=req.prompt,
        type="image",
        model=preset.get("model"),
        aspect_ratio=aspect,
        thinking_level=req.thinking_level or preset.get("thinking_level"),
        variants=variants_count,
        project="omniroute-gen",
        wait=True,
        timeout=240
    )
    result = await generate(gen_req, _)
    files = result.get("current_job_files") or ([result["primary_media"]] if result.get("primary_media") else [])
    if not files:
        raise HTTPException(status_code=500, detail="Failed to retrieve generated image URL from Google Flow.")
    
    return {
        "created": int(time.time()),
        "data": [
            {
                "url": f["download_url"],
                "revised_prompt": req.prompt
            }
            for f in files
        ]
    }

@app.post("/v1/chat/completions")
@app.post("/chat/completions")
async def openai_chat_completions(req: ChatCompletionRequest, _: bool = Depends(verify_api_key)):
    """OpenAI-compatible chat completions endpoint for OmniRoute agents, supporting all Flow presets and multimodal media"""
    user_prompt = ""
    extracted_images = []
    
    for msg in reversed(req.messages):
        if msg.role == "user":
            if isinstance(msg.content, str):
                user_prompt = msg.content
            elif isinstance(msg.content, list):
                parts = []
                for p in msg.content:
                    if isinstance(p, dict):
                        if p.get("type") == "text":
                            parts.append(p.get("text", ""))
                        elif p.get("type") == "image_url":
                            img_obj = p.get("image_url", {})
                            u = img_obj.get("url") if isinstance(img_obj, dict) else str(img_obj)
                            if u:
                                extracted_images.append(u)
                    elif isinstance(p, str):
                        parts.append(p)
                user_prompt = " ".join(parts)
            break
    
    if not user_prompt.strip():
        user_prompt = "A high-end cinematic visual"
    
    m_key = req.model.lower()
    if m_key.startswith("flow/"):
        m_key = m_key[5:]
    
    preset = MODEL_PRESETS.get(m_key)
    if not preset:
        is_video_fallback = "video" in m_key or "veo" in m_key or "omni" in m_key
        preset = MODEL_PRESETS["flow-video"] if is_video_fallback else MODEL_PRESETS["flow-image"]
    
    is_video = preset["type"] == "video"
    timeout = 600 if is_video else 240
    
    first_frame_val = None
    ref_images_val = None
    if extracted_images:
        if is_video:
            first_frame_val = extracted_images[0]
        else:
            ref_images_val = extracted_images[:3]

    gen_req = GenerateRequest(
        prompt=user_prompt,
        type=preset["type"],
        model=preset.get("model"),
        aspect_ratio=preset.get("aspect_ratio", "16:9"),
        thinking_level=preset.get("thinking_level"),
        variants=preset.get("variants", 1),
        resolution=preset.get("resolution"),
        duration=preset.get("duration"),
        project="omniroute-chat",
        first_frame=first_frame_val,
        reference_images=ref_images_val,
        wait=True,
        timeout=timeout
    )
    result = await generate(gen_req, _)
    files = result.get("current_job_files") or ([result["primary_media"]] if result.get("primary_media") else [])
    
    if not files:
        content_text = f"{'Video' if is_video else 'Image'} generation timed out or failed."
    else:
        lines = [f"### Google Flow ({req.model})"]
        for idx, f in enumerate(files, 1):
            u = f["download_url"]
            if is_video:
                lines.append(f"- **Video {idx}:** [Watch / Download Video]({u})\n  `{u}`")
            else:
                lines.append(f"![Generated Image {idx}]({u})\n**Direct URL:** {u}")
        content_text = "\n\n".join(lines)
    
    job_id = result.get("job_ids", ["flow"])[0] if result.get("job_ids") else "flow"
    return {
        "id": f"chatcmpl-{job_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": req.model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": content_text
                },
                "finish_reason": "stop"
            }
        ],
        "usage": {
            "prompt_tokens": len(user_prompt.split()),
            "completion_tokens": 35,
            "total_tokens": len(user_prompt.split()) + 35
        }
    }

@app.get("/login-info")
def login_info():
    try:
        acc = _sync_accounts_from_mcp(refresh_active=False)
    except Exception:
        acc = {"active_account": "default", "accounts": []}
    return {
        "vnc_url": VNC_URL,
        "active_account": acc.get("active_account"),
        "accounts": acc.get("accounts", []),
        "instructions": "Open vnc_url in your browser to sign into the active Google account. To switch which account is on VNC, call POST /v1/accounts/login with {\"account\": \"account-2\"}."
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("flow_api_bridge:app", host="127.0.0.1", port=8790, reload=False)
