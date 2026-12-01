<div align="center">

# 🎨 Google Flow & Google Vids MCP Server + OpenAI/OmniRoute Gateway

**تولید خودکار ویدیو و تصویر هوش مصنوعی با Google Flow و Google Vids (Veo 3.1 / Omni 1.2 / Nano Banana) — همراه با سوییچ خودکار اکانت‌ها، Failover از Flow به Vids، درگاه FastAPI و پشتیبانی از OmniRoute**

*All-in-one open-source Model Context Protocol (MCP) server & OpenAI-compatible FastAPI gateway for [Google Flow](https://flow.google.com) and [Google Vids](https://docs.google.com/videos) — built for AI agents, OmniRoute, n8n, and automated video production pipelines.*

[![TypeScript](https://img.shields.io/badge/TypeScript-5.x-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Node.js](https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Gateway-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![MCP](https://img.shields.io/badge/MCP-Protocol-6B46C1)](https://modelcontextprotocol.io/)
[![Chrome CDP](https://img.shields.io/badge/Chrome-CDP%20Automation-4285F4?logo=googlechrome&logoColor=white)](https://chromedevtools.github.io/devtools-protocol/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

---

## 📖 معرفی (Overview)

**Google Flow MCP Server** یک راهکار کامل برای اتصال **Google Flow** (`flow.google.com`) به ایجنت‌های هوش مصنوعی (Claude، Cursor، Antigravity، n8n و سرویس‌های بک‌اند) است. این پروژه شامل دو بخش مکمل است:

1. **هسته MCP Daemon (`src/` — TypeScript/Node.js):** کنترل مرورگر Chrome واقعی از طریق CDP، مدیریت صف کارها (Queue)، نگهداری پروفایل لاگین‌شده گوگل، تولید تصویر/ویدیو، حفظ ثبات شخصیت‌ها (Character Consistency)، ویرایش تصویر و ویدیو، و مونتاژ خروجی.
2. **درگاه FastAPI REST & OpenAI-Compatible (`bridge/flow_api_bridge.py` — Python):** لایه امنیتی و API با پشتیبانی از `X-API-Key`، اندپوینت‌های استاندارد REST، سازگاری با فرمت OpenAI (`/v1/images/generations` و `/v1/chat/completions`) و پنل وضعیت ورود گوگل (noVNC).

---

## ✨ ویژگی‌های کلیدی (Features)

- 🖼️ **تولید تصویر و ویدیو با مدل‌های گوگل:** پشتیبانی از Imagen / Nano Banana / Veo در Google Flow با نسبت‌های تصویر مختلف (`16:9`, `9:16`, `1:1`, `4:5`).
- 🧬 **حفظ ثبات شخصیت (Character Consistency):** تعریف و فراخوانی شخصیت‌های ثابت در تمام صحنه‌ها (`flow_character`, `flow_character_edit`).
- 🎬 **تداوم و ویرایش ویدیو:** ادامه دادن ویدیو از فریم آخر (`flow_continue`) و ویرایش بخش‌های تصویر/ویدیو (`flow_edit`).
- 🎙️ **نریشن، صداگذاری و زیرنویس:** تولید صدا و زیرنویس و مونتاژ نهایی کلیپ‌ها (`flow_narrate`, `flow_captions`, `flow_assemble`).
- 🔌 **درگاه REST و سازگار با OpenAI API:** امکان فراخوانی مستقیم از n8n، وردپرس، ربات تلگرام یا هر کلاینت سازگار با OpenAI.
- 🔐 **امنیت با `X-API-Key`:** محافظت کامل از API و لینک‌های دانلود خروجی.
- 👥 **پشتیبانی چنداکانته و سوییچ خودکار (Multi-Account & Auto-Failover):** امکان تعریف چندین پروفایل گوگل (`default`, `account-2`, `account-3`, ...) و سوییچ خودکار به اکانت سالم بعدی هنگام اتمام کردیت، محدودیت کوتا یا خروج از حساب.
- 🎞️ **ادغام کامل Google Vids و سوییچ خودکار Flow → Vids:** پشتیبانی از مدل‌های `vids-video`، `vids-omni`، `vids-veo` و `vids-image` همراه با اندپوینت‌های `/v1/vids/status`، `/v1/vids/generate` و `/v1/vids/export`. اگر تمام اکانت‌های Flow به محدودیت بخورند، سیستم به‌صورت خودکار به **Google Vids** سوییچ می‌کند.
- 🛡️ **Text-Guard هوشمند (v1.2.1):** محافظت پیش‌فرض در برابر متن ناخواسته در ویدیو، با پشتیبانی از `allow_text` / `no_text_guard` و تشخیص خودکار پرامپت‌های تایپوگرافی.
- ⚡ **صف اولویت‌دار برای هر پروژه و کارگرهای هم‌زمان (Per-Project Priority & Multi-Tab Workers):** زمان‌بندی نوبتی (Round-Robin) بین پروژه‌ها با `priority` (`-100` تا `100`) و اجرای موازی روی چند تب مستقل Chrome تا صف یک پروژه، پروژه‌های دیگر را معطل نکند.
- 🛡️ **تشخیص سریع رد محتوا (Fast Policy Rejection):** اگر کاشی خروجی فقط گزینه Delete داشته باشد، بلافاصله بدون تکرار اضافی با خطای روشن سیاست محتوا برمی‌گردد.
- 🔑 **کلید یکتا (`idempotency_key`):** جلوگیری از ثبت کار تکراری و مصرف مجدد کردیت در صورت تایم‌اوت و ارسال مجدد درخواست.
- 🎲 **تولید چند نسخه هم‌زمان (`variants: 1..4`):** ساخت ۲ تا ۴ نسخه از یک پرامپت در یک درخواست.
- 🔔 **وب‌هوک (`webhook_url` و `webhook_secret`):** اطلاع‌رسانی خودکار `POST` پس از اتمام یا خطای کار (همراه با امضای `X-Flow-Signature`).
- 🛑 **لغو کار (`Cancel`):** امکان کنسل کردن کارهای در صف یا در حال اجرا با `POST /v1/jobs/{job_id}/cancel`.
- 🖥️ **پشتیبانی از لاگین روی سرور بی‌مانیتور (noVNC):** ورود امن به حساب‌های گوگل از طریق مرورگر تحت وب بدون نیاز به ذخیره رمز عبور در کد.

---

## 🎯 کاربردها (Use Cases)

- **تولید خودکار ریلز، شورتس و ویدیوهای اینستاگرام/یوتیوب/آپارات:** ساخت سناریو، تصویرسازی شخصیت‌محور، تبدیل به ویدیو و مونتاژ خودکار با ایجنت‌های هوش مصنوعی.
- **اتصال به n8n و ربات‌های تلگرام/وب:** ارائه یک API اختصاصی روی سرور شخصی برای تولید تصویر و ویدیو بدون محدودیت کلاینت‌های محلی.
- **تولید محتوای انبوه برای فروشگاه‌ها و انتشارات:** ساخت کاور، تیزر معرفی کتاب/محصول و بنرهای تبلیغاتی با برندینگ یکپارچه.

---

## 🏗️ معماری پروژه (Architecture)

```text
MCP Client / n8n / AI Agent
        │  (HTTPS + X-API-Key)
        ▼
  Nginx Reverse Proxy  (/flow/ -> 127.0.0.1:8796)
        │
        ▼
  FastAPI Gateway (bridge/flow_api_bridge.py :8796)
        │  (HTTP / Internal Queue)
        ▼
  Flow MCP Daemon (src/daemon.ts :8795)
        │  (Chrome DevTools Protocol :9333)
        ▼
  Google Chrome (Signed-in Google Flow Session)
```

---

## 🛠️ ابزارهای MCP و اندپوینت‌ها

### ابزارهای اصلی MCP
- `flow_status` — بررسی وضعیت سرویس، صف و لاگین حساب گوگل
- `flow_generate` — تولید تصویر یا ویدیو از پرامپت (با انتخاب مدل، نسبت تصویر و تصویر مرجع)
- `flow_wait` / `flow_cancel` / `flow_retry` — مدیریت صف و انتظار تکمیل رندر
- `flow_assets` / `flow_download` / `flow_trash` — مدیریت فایل‌ها و دانلود خروجی‌ها
- `flow_edit` / `flow_continue` — ویرایش خروجی یا ادامه ویدیو
- `flow_character` / `flow_character_edit` / `flow_characters` — مدیریت شخصیت‌های ثابت
- `flow_new_project` / `flow_techniques` — مدیریت پروژه و تکنیک‌های پرامپت‌نویسی
- `flow_narrate` / `flow_voices` / `flow_assemble` / `flow_transcribe` / `flow_captions` / `flow_presenter` — ابزارهای صداگذاری، زیرنویس و مونتاژ

### اندپوینت‌های REST API Gateway (`bridge/flow_api_bridge.py`)
- `GET /health` — بررسی سلامت سرویس
- `GET /v1/status` — وضعیت کامل دیمن، اکانت فعال، لیست اکانت‌ها و صف کارها (نیازمند `X-API-Key`)
- `GET /v1/accounts` — مشاهده لیست تمام اکانت‌های گوگل، وضعیت لاگین (`signed_in`) و کردیت باقی‌مانده
- `POST /v1/accounts/add` | `POST /v1/accounts/switch` | `POST /v1/accounts/login` — افزودن اکانت جدید، سوییچ بین اکانت‌ها یا باز کردن صفحه لاگین VNC برای یک اکانت خاص
- `GET /login-info` — مشاهده آدرس VNC و وضعیت کلی لاگین اکانت‌ها
- `POST /generate` | `POST /image` | `POST /video` — ثبت درخواست تولید (با پشتیبانی از `priority`، `variants`، `idempotency_key`، `webhook_url` و `wait`)
- `GET /v1/jobs/{job_id}` — پیگیری وضعیت کار
- `POST /v1/jobs/{job_id}/cancel` | `DELETE /v1/jobs/{job_id}` — لغو فوری کار در صف یا در حال اجرا
- `GET /v1/outputs` — لیست خروجی‌های تولیدشده
- `POST /v1/images/generations` & `POST /v1/chat/completions` — اندپوینت‌های سازگار با OpenAI SDK

---

## ⚙️ آموزش نصب و راه‌اندازی کامل (Installation & Setup)

### پیش‌نیازها
- Ubuntu 22.04 / 24.04 (یا لینوکس با قابلیت اجرای Google Chrome)
- Node.js 20+ و npm
- Python 3.10+
- Google Chrome نصب‌شده روی سرور (به‌همراه Xvfb و اختیاری x11vnc + noVNC برای لاگین اولیه)

### ۱. دریافت سورس و بیلد هسته TypeScript
```bash
git clone https://github.com/mromidkamangar-lab/google-flow-mcp-server.git
cd google-flow-mcp-server
npm install
npm run build
```

### ۲. راه‌اندازی درگاه FastAPI (Python Bridge)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r bridge/requirements.txt
```

### ۳. تنظیم متغیرهای محیطی (`.env`)
```bash
cp .env.example .env
chmod 600 .env
```
یک کلید تصادفی قوی بسازید:
```bash
openssl rand -hex 24
```
و مقدار `FLOW_API_KEY`، `FLOW_PUBLIC_URL` و `FLOW_VNC_URL` را داخل `.env` قرار دهید.

### ۴. اجرای سرویس‌ها
ترمینال ۱ — اجرای دیمن MCP (با `DISPLAY=:99` روی Xvfb):
```bash
FLOW_MCP_PORT=8795 FLOW_MCP_CDP_PORT=9333 DISPLAY=:99 node dist/daemon.js
```

ترمینال ۲ — اجرای درگاه FastAPI:
```bash
cd bridge
FLOW_MCP_URL=http://127.0.0.1:8795 FLOW_API_KEY="YOUR_SECRET_KEY" \
  ../.venv/bin/uvicorn flow_api_bridge:app --host 127.0.0.1 --port 8796
```

### ۵. لاگین حساب گوگل (یک‌بار برای همیشه)
1. اگر روی سرور بدون گرافیک هستید، سرویس `Xvfb` + `x11vnc` + `noVNC` را روی پورت `6080` اجرا کنید.
2. از طریق آدرس `https://your-domain.com/flow-login/vnc.html?autoconnect=true` وارد محیط مرورگر شوید و در `https://flow.google.com` با حساب گوگل خود لاگین کنید.
3. نشست در پروفایل کروم (`~/.flow-mcp/chrome-profile`) ذخیره می‌شود و از این به بعد تمام درخواست‌ها به‌صورت خودکار انجام خواهند شد.

### ۶. انتشار پشت Nginx + Cloudflare
نمونه تنظیمات در [`deploy/nginx.conf.example`](deploy/nginx.conf.example) قرار دارد.

---

## 🔌 نمونه تست و فراخوانی API

```bash
curl -X POST "https://your-domain.com/flow/generate/image" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_SECRET_KEY" \
  -d '{
    "prompt": "Minimalist studio photography of an open language textbook on a warm wooden desk, soft morning sunlight",
    "aspect_ratio": "9:16"
  }'
```

---

## 🚀 پشتیبانی از Obscura (مرورگر فوق‌سبک Rust/CDP)

این پروژه از اتصال به موتور مرورگر فوق‌سبک **[Obscura](https://github.com/h4ckf0r0day/obscura)** (مصرف رم ~۳۰ مگابایت، استارت آنی و Anti-Detect داخلی) از طریق پروتکل CDP پشتیبانی می‌کند:

- برای اتصال به Obscura CDP (مثلاً روی پورت `9222`) کافیست متغیر محیطی `FLOW_MCP_CDP_URL=http://127.0.0.1:9222` را تنظیم کنید.
- **نکته مهم:** برای سناریوهای **Google Flow** که نیاز به لاگین تعاملی حساب گوگل از طریق **noVNC** و نگهداری پروفایل کامل کروم (`--user-data-dir`) دارند، حالت پیش‌فرض (Google Chrome واقعی روی پورت `9333`) پیشنهاد می‌شود و Obscura بیشتر برای کارهای سبک اسکرپینگ، اتوماسیون ایجنت‌ها و کاهش مصرف رم سرور کاربرد دارد.

---

## 🔒 نکات امنیتی (Security Best Practices)

1. هرگز فایل `.env`، توکن‌ها و پوشه پروفایل کروم (`.flow-mcp/chrome-profile/`) را در گیت یا محیط عمومی آپلود نکنید.
2. پس از اتمام لاگین گوگل، دسترسی مسیر `/flow-login/` (noVNC) را در Nginx ببندید یا با Basic Auth / IP Whitelist محافظت کنید.
3. همیشه برای `FLOW_API_KEY` از یک رشته تصادفی بلند استفاده کنید.

---

## 📄 مجوز (License)

این پروژه تحت مجوز [MIT License](LICENSE) منتشر شده است.

---

<details>
<summary>🌐 English Summary (for Search & Global Developers)</summary>

**Google Flow MCP Server & API Gateway** combines a TypeScript/Node.js **Model Context Protocol (MCP)** daemon automating [Google Flow](https://flow.google.com) via Chrome DevTools Protocol (CDP) with a Python **FastAPI** REST & OpenAI-compatible gateway (`X-API-Key` protected). Supports Imagen/Veo generation, character consistency, video continuation, narration, captions, and FFmpeg assembly.

**Keywords:** `google-flow-mcp`, `google-flow-api`, `veo-automation`, `imagen-mcp`, `model-context-protocol`, `mcp-server`, `fastapi-gateway`, `openai-compatible`, `cdp-automation`, `ai-video-pipeline`.

</details>
