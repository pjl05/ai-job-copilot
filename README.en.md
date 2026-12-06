<p align="center">
  <img src="./assets/logo.svg" width="140" alt="AI Job Copilot Logo">
</p>

<p align="center">
  <a href="./README.md">简体中文</a> · <b>English</b>
</p>

<p align="center">
  <a href="./LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Non--Commercial-161616?style=flat-square&labelColor=161616"></a>
  <a href="https://github.com/pjl05/ai-job-copilot/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/pjl05/ai-job-copilot?style=flat-square&color=223BFF&labelColor=161616"></a>
  <img alt="BYOK" src="https://img.shields.io/badge/AI-OpenAI%20%7C%20DeepSeek%20%7C%20Qwen%20%7C%20Kimi-223BFF?style=flat-square&labelColor=161616">
  <img alt="Stack Web" src="https://img.shields.io/badge/Web-Vue3%20%2B%20FastAPI%20%2B%20Next.js-161616?style=flat-square&labelColor=161616">
  <img alt="Stack Desktop" src="https://img.shields.io/badge/Desktop-Rust%20Tauri%20%2B%20PyQt6%20Whisper-161616?style=flat-square&labelColor=161616">
</p>

<h1 align="center">AI Job Copilot: Open-Source Full-Stack Career & Productivity Suite</h1>

<p align="center">
  <b>An end-to-end AI suite covering resume crafting & job autofill, company radar discovery, desktop coding/Q&A hotkeys, and local Whisper voice assistance.</b><br>
  Battle-tested in competitions and live production with <b>6,000+ users</b>, now fully open-sourced with native <b>BYOK (OpenAI-compatible providers)</b> and optional hosted license support.
</p>

<p align="center">
  <img src="./assets/hero-banner.jpg" width="100%"
       alt="AI Job Copilot Overview: FResume Workspace, Company Radar Map, Algo Hotkey Assistant, and Voice Copilot">
</p>

## Modules

<p align="center">
  <a href="#1-resume-craft-ai--ai-resume--application-workspace"><img alt="FResume" src="https://img.shields.io/badge/01-Resume%20Workspace-223BFF?style=for-the-badge&labelColor=161616"></a>
  <a href="#2-company-radar-map--lbs-company-discovery-pwa"><img alt="Company Map" src="https://img.shields.io/badge/02-Company%20Radar%20Map-223BFF?style=for-the-badge&labelColor=161616"></a>
  <a href="#3-algo-hotkey-assistant--lightweight-desktop-hotkey-helper"><img alt="AlgoAssistant" src="https://img.shields.io/badge/03-Algo%20Hotkey%20Helper-223BFF?style=for-the-badge&labelColor=161616"></a>
  <a href="#4-voice-copilot-assistant--local-asr--ai-overlay"><img alt="Face Assistant" src="https://img.shields.io/badge/04-Voice%20AI%20Copilot-223BFF?style=for-the-badge&labelColor=161616"></a>
</p>

---

### 1. `resume-craft-ai` — AI Resume & Application Workspace

- **Knowledge Base & 8-Step Guided Builder**: Structure your projects, internships, and metrics from scratch into a polished resume.
- **Three-Column Resume Canvas**: Original PDF/DOCX preview paired with modular AI scoring, section-by-section conversational rewriting, and smart one-page compression.
- **JD Matching Pipeline (SSE Streaming)**: Upload job descriptions or screenshots to extract key requirements, get match scores, tailored rewrite suggestions, and custom interview prep guides.
- **Chrome MV3 Autofill Extension**: Extract and copy application profile fields directly inside any hiring portal sidebar.

📖 Dev & Deploy Docs: [`resume-craft-ai/README.md`](./resume-craft-ai/README.md) · 📘 User Manual: [Feishu Wiki](https://lcnm792yr1ai.feishu.cn/wiki/YTy9wEgB9iu40Skr2iKcVvQgnLc)

---

### 2. `company-radar-map` — LBS Company Discovery PWA

- **Map-First Company Explorer**: Uses geolocation and AMap JS API 2.0 POI search to surface nearby companies on an interactive map.
- **AI Company & Role Fit Analysis**: Click any company for instant AI insights on business focus, suitable engineering roles, and personalized fit scoring.
- **3 Flexible AI Modes**: Server `.env` direct key, browser-stored BYOK custom endpoint, or hosted license token.

📖 Dev & Deploy Docs: [`company-radar-map/README.md`](./company-radar-map/README.md) · 📘 User Manual: [Feishu Wiki](https://lcnm792yr1ai.feishu.cn/wiki/YpUEw64gjiuwAkk85nochNBInag)

---

### 3. `algo-hotkey-assistant` — Lightweight Desktop Hotkey Helper

- **Rust + Tauri System Tray App**: Minimal footprint, runs silently in the background without clutter.
- **Three Independent Hotkey Channels**:
  - `Ctrl + Q` (Algorithms): Generates full solutions in your chosen language and copies to clipboard (with optional chunked pasting via `Ctrl + E`).
  - `Ctrl + W` (General Q&A): Concise technical answers and study notes.
  - `Ctrl + R` (Quick Choice Overlay): Subtle customizable bottom-right overlay with live appearance preview.

📖 Dev & Build Docs: [`algo-hotkey-assistant/README.md`](./algo-hotkey-assistant/README.md) · 📘 User Manual: [Feishu Wiki](https://lcnm792yr1ai.feishu.cn/wiki/HFgcwwQ3winH8hknxilc3xPpn5d)

---

### 4. `voice-copilot-assistant` — Local ASR & AI Overlay

- **100% Local Speech-to-Text**: Powered by `faster-whisper` + `webrtcvad` with microphone and Windows WASAPI loopback audio capture plus custom domain hotwords.
- **Context Pre-Analysis & Session Memory**: Pre-analyze resumes, job descriptions, or study topics before starting a mock interview or meeting session.
- **Built-in Connection Tester & Presets**: Configure DeepSeek, OpenAI, Qwen, Kimi, or SiliconFlow directly in the Qt settings panel (full audio loopback & overlay protection runs on Windows 10/11).

- **One-Command Local ASR Setup**: Run `python download_model.py` inside `voice-copilot-assistant` to download the `faster-whisper-small` speech model into `models/small/`.

📖 Dev & Setup Docs: [`voice-copilot-assistant/README.md`](./voice-copilot-assistant/README.md) · 📘 User Manual: [Feishu Wiki](https://lcnm792yr1ai.feishu.cn/wiki/UgBPwGYFIiHwdvkMhxacrTvrn0c)

---

## Connect Your Own AI (BYOK)

Every tool in this suite speaks the standard **OpenAI-compatible `/v1/chat/completions` protocol**, providing both one-click cloud presets and a dedicated **`+ Custom Model`** form (with `OpenAI Chat Completions` format, a **Full URL** toggle for exact non-standard endpoints, optional display name, and live connection test). Compatibility guards automatically strip DeepSeek-specific fields (`thinking` / `reasoning_effort`) when using generic endpoints, handle empty streaming `choices` chunks, and clean Markdown JSON fences:

| Provider | Base URL | Example Model |
|---|---|---|
| **DeepSeek** | `https://api.deepseek.com/v1` | `deepseek-chat` |
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o-mini` |
| **Qwen (DashScope)** | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| **Moonshot (Kimi)** | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| **SiliconFlow** | `https://api.siliconflow.cn/v1` | `Qwen/Qwen2.5-7B-Instruct` |
| **+ Custom Model** | Any `https://...` (optional **Full URL** mode) | Any Model ID |

---

## Dual-Mode Architecture

| Dimension | Open-Source / BYOK Mode | Hosted / Managed Mode (Optional) |
|---|---|---|
| **Target Audience** | Developers, technical users, self-hosters | Non-technical users wanting zero setup |
| **AI Cost** | Pay cloud model providers directly with your own API key | Uses managed server-side quota via activation codes |
| **Privacy** | Keys & local audio stay on your device or browser `localStorage` | Handled by the self-hosted `license-server` |

---

## Quick Start

```bash
git clone https://github.com/pjl05/ai-job-copilot.git
cd ai-job-copilot
```

Each subproject is self-contained—follow the `README.md` inside each folder (`resume-craft-ai`, `company-radar-map`, `algo-hotkey-assistant`, `voice-copilot-assistant`) to run or build.

---

## FAQ

- **Are my API keys uploaded to any third-party server?** No. Desktop apps store keys locally in your user config directory; web apps store keys in your browser's `localStorage` and forward them statelessly without persistence or logging.
- **Intended Use & Compliance:** `algo-hotkey-assistant` and `voice-copilot-assistant` are built as study, mock-interview practice, and real-time voice note-taking tools. Always comply with the rules of your school, employer, or testing platform.

## License & Usage Terms

This project is released under the [Non-Commercial Personal Use License](./LICENSE). **Personal use and free sharing with friends only — strictly no personal profit or commercial use:**

- **Allowed**: Self-hosting, local builds, personal study/modification, and recommending or sharing the repository **free of charge** with friends for their own personal use.
- **Prohibited**: Any form of monetization or commercial use, including selling source code/installers/activation codes, operating paid SaaS/hosted services, offering paid deployment/setup services, or bundling into paid courses/communities without prior written permission from the author.

If you find this suite helpful, a **Star ⭐** is always appreciated!
