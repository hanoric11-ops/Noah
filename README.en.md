<div align="center">

<img src="assets/readme/hero_en.svg" alt="Noah v1.0 — Private Local AI Assistant" width="100%"/>

<p align="center">
  <a href="README.md">🇷🇺 Русский</a> &nbsp;|&nbsp; <b>🇬🇧 English</b>
</p>

**An AI assistant that lives right on your computer — not in someone else's cloud.**
It hears natural speech, responds with an offline voice, speaks **7 languages**, sees your screen, manages files and apps,
remembers your projects, and runs even without internet access — on **Windows**, **Linux**, and **Android**.

<br/>

<p align="center">
  <a href="https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-Setup-v1.0.exe">
    <img src="assets/readme/dl_windows_en.svg" alt="Download Noah-Setup-v1.0.exe Installer for Windows" width="275"/>
  </a>
  &nbsp;
  <a href="https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-v1.0-portable.zip">
    <img src="assets/readme/dl_portable_en.svg" alt="Download Portable ZIP" width="275"/>
  </a>
  &nbsp;
  <a href="https://github.com/hanoric11-ops/Noah/releases/download/v1.0/NoahMobile.apk">
    <img src="assets/readme/dl_android_en.svg" alt="Download NoahMobile.apk for Android" width="275"/>
  </a>
</p>

<p align="center">
  <a href="https://github.com/hanoric11-ops/Noah/releases/tag/v1.0">
    <img src="assets/readme/dl_releases_en.svg" alt="All v1.0 release files and SHA256SUMS.txt" width="390"/>
  </a>
</p>

</div>

---

## ⚡ Why Noah Instead of a Browser Chat?

Most AI services live on third-party servers, charge monthly subscriptions, and only output text inside a browser tab. **Noah works differently:**

<div align="center">
  <img src="assets/readme/showcase_en.svg" alt="Four Core Capabilities of Noah" width="100%"/>
</div>

<br/>

| Capability | Typical Cloud Chatbot | **Noah v1.0 on Your PC** |
|---|---|---|
| **Privacy & Data** | Chats and files go to remote servers | **Stored locally in your `data/` folder** + DLP filter |
| **PC Control** | Manual copy-pasting of replies | **146 built-in actions:** files, office, screen, OS tweaks, games, CLI, companions, NeMo Helix |
| **Multilingual (i18n)** | Single interface without local speech stack | **Full UI & speech in 7 languages (`RU/EN/DE/FR/ES/UK/KK`)**, per-profile locale + `Speaches` |
| **Voice & Avatar** | None or paid voice add-on | **Offline speech** (`Blue TTS v3` + `GigaAM-v3` + `Qwen3-TTS`) & **live 3D/2D avatar** (`Noah Core Sphere` / `Astral` + 39 3D models) |
| **Hardware Adaptation** | Locked to server plan | **`PrismML llama.cpp` (`CUDA / Vulkan / CPU`)**, `vram_cap_gb`, GGUF quantization |
| **Multi-User PC** | Single shared account | **Isolated profiles** with trust tiers (`owner` / `verified` / `unverified`) |
| **Phone & Remote** | Separate chat without PC access | **`NoahMobile.apk` + Web remote + OpenAI API + VPS relay + Telegram bridge** |
| **Cost of Ownership** | Monthly fees & message caps | **Free for personal non-commercial use**, zero message limits |

---

## 🎯 Full Feature Overview (v1.0)

Click any section below to inspect every real module and capability included in Noah:

<details>
<summary><b>🌍 Multilingual Support (`i18n`) & Per-Profile Language</b> — 7 UI/speech languages & `Speaches` server</summary>

- **7 supported languages (`noah/i18n/`):** Russian (`ru`), English (`en`), German (`de`), French (`fr`), Spanish (`es`), Ukrainian (`uk`), and Kazakh (`kk`).
- **Localized UI (7 languages):** instant switching of panels, navigation, controls, and statuses in Settings.
- **Per-user language binding:** each user profile stores its own interface language, TTS voice, STT routing, and 3D avatar.
- **Automatic STT routing + `Speaches`:** uses local `GigaAM-v3` for Russian, `faster-whisper` for other languages, and optionally connects to an OpenAI-compatible **`Speaches`** server (`/v1/audio/speech` and `/v1/audio/transcriptions`) for multilingual TTS/STT with automatic fallback to built-in engines.

</details>

<details>
<summary><b>🧠 Local Brain, Hardware Adaptation & Multi-Agents</b> — llama.cpp, quantization, routing, `Planner` & `MCP`</summary>

- **First-run wizard (`firstrun`) & hardware profiler:** detects CPU, RAM, GPU, and VRAM automatically, recommends the best GGUF model, and sets up the runtime stack.
- **Built-in `PrismML llama.cpp` (`CUDA 12.4` / `Vulkan` / `CPU`):** enforces a VRAM cap (`vram_cap_gb = 8.0 GB`) with layer offload to system RAM, supports dense models like **`Ternary-Bonsai-2.5-27B Q2_0`**, custom GGUF quantization via `llama-quantize` (`models_quant_plan` / `models_quantize`), plus `Ollama` and cloud APIs (`OpenAI`, `Anthropic`, `Gemini`, `DeepSeek`, `Groq`, `OpenRouter`, `Mistral`, `xAI`, or custom endpoints).
- **Role-based routing & `IPW` metrics:** separate models per role (`chat`, `code`, `appgen`, `studio`, `rag`, `planner`, `guard`, `selfdev`), token speed and VRAM budget telemetry, plus a dedicated port `8081` for background `selfdev` without colliding with active chat.
- **Smart load governor (`loadguard` + `bgops`):** 3-resource throttling (CPU + RAM + GPU) keeps idle load around 0–3%; toggle **`unlimited_heavy_mode`** to lift limits during science, studio, or training workloads.
- **Multi-agent orchestration & code execution:** DAG task **`Planner`** + 5-role sub-agent pool (`planner`, `researcher`, `coder`, `reviewer`, `executor`), **`CodeActionExecutor`** (AST-checked sandboxed Python execution), formal **`MCP` bridge** (`Model Context Protocol`), and optional **`exo`** LAN cluster support.

</details>

<details>
<summary><b>🎤 Voice, Ears & Diction</b> — GigaAM-v3, Blue TTS v3, stress marks, `Qwen3-TTS` cloning & diagnostics</summary>

- **Offline speech recognition:** high-accuracy **`GigaAM-v3`** (int8) for Russian plus **`faster-whisper`** as multilingual fallback, wake-word detection ("Noah" / "Ной") with auto-gain and echo cancellation, and live audio diagnostics (`Noah_VoiceDiag.bat`).
- **Natural speech synthesis (`Blue TTS v3`):** 15 offline voices at 44.1 kHz, automatic Russian stress marks and `ё` restoration, normalization of numbers, dates, and abbreviations (`voice_human`), and code-block filtering before reading aloud.
- **Speech director & `Qwen3-TTS` (`VoiceDirector` + `voice_studio`):** multi-speaker dialogue scripts, pauses, emotion tags (`[joy]`, `[calm]`, `[whisper]`), `Qwen3-TTS` studio backend (3s WAV voice cloning + `x_vector_only`, 9 `CustomVoice` speakers, `VoiceDesign` from text prompt), and end-to-end latency profiler (`voice.latency_report`).

</details>

<details>
<summary><b>💼 App Generator (`appgen` + `UI/UX Pro Max`), Studio, Office & Career</b> — 15 appgen actions, video/books & resumes</summary>

- **Full-stack App Generator (`appgen` — 15 actions + `UI/UX Pro Max`):** 6 project templates (`default`, `landing`, `dashboard`, `portfolio`, `tool`, `store` with **`Platega`** payments & HMAC webhooks), built-in local design intelligence engine **`ui_ux_design` (`UI/UX Pro Max`)** (palettes, font pairings, UX rules, and CSS/DTCG tokens for `design_query`), design branches (`appgen_branch`), iterative edits and `.history/vN` rollbacks, visual DOM/CSS inspector and themes, live runner with log reader & autofix, and instant `/app/<slug>/` preview.
- **Creative Studio (`studio` — 12 actions):** image generation (`ComfyUI`), video (`LTX-Video`), scripted movies (`MoneyPrinterTurbo`), multi-chapter story/book generation (`studio_book`), local engine manager, style presets, history, and gallery.
- **Office documents & career tools:** read, create, and edit `Word` (`.docx`), `Excel` (`.xlsx`), `PowerPoint` (`.pptx`), and `PDF` with macro/zip-bomb protection (`office_safety.py`), plus job search, resume/cover-letter generation, and interview prep (`job_search`).
- **Repository architecture map (`archmap`):** builds module dependency graphs in `SVG` and `PNG`.

</details>

<details>
<summary><b>🖥️ PC Control, Screen Vision, Science, Browser, Companions & Games</b> — cleanup, Winhance, System Informer, 18 sci packages & 402 skills</summary>

- **Screen vision (`screensense` + `vision`):** lightweight background screen observer (<1% CPU, compact local deltas with zero data leakage) and on-demand local OCR / VLM ("read the error on screen", `screen_events`).
- **Disk hygiene & OS customization:** fast file indexer (`fileindex`), duplicate finder and largest-folder analyzer, leftover uninstaller cleanup and temp cleaner (`cleanup` — 8 actions), safe Windows/Linux personalization (theme, wallpaper, accent color, taskbar) with auto registry/settings backup and 1-click rollback (`os_personalize`, `os_backup`), **`Winhance`** optimization presets & safe launcher (with automatic pre-launch `os_backup`), live process/network inspection & **`System Informer`** companion, clipboard history (`cliplog`), resumable download manager (`dlman`), and Windows service / autostart installer (`install_service`).
- **PC automation, agents & companions:** isolated headless browser (`browser_use`), **`n8n`** workflow triggers, sandboxed coding contractor **`Ouroboros`** (strictly isolated in `sandbox/ouroboros_workspaces` on port `18765`), **`SillyTavern`** OpenAI `/v1` bridge & bidirectional PNG/JSON card sync, safe CLI wrapper without shell injection (`cli_hands`), and screen **`GUI` agent** with confirmation prompts.
- **Science, skills & hot-plug plugins:** lazy installer for **18 scientific libraries** (`sci_packages` — bioinformatics, chemistry, physics/math, data science, neuroscience), **402 built-in `SKILL.md` skills** (including `ui-ux-pro-max`, `nemo-helix-*`, business, engineering, science, IT, design, finance, daily life), and hot-reloadable third-party `plugin.json` packages.
- **Games & saves (`game_saves` + `game_bridge`):** automatic game-save discovery, deduplication, and ZIP backup, plus a bridge for supported games.

</details>

<details>
<summary><b>🧩 Memory, Profiles & Safe Self-Evolution</b> — knowledge graph, `UpdateRecovery` & SFT/QLoRA</summary>

- **Profile isolation & trust levels:** each user has isolated dialogues, facts, habits, reminders, projects, and contacts; access tiers enforce `owner` / `verified` / `unverified` + `TOFU` device pairing.
- **Smart memory (`Memory` + `KnowledgeStore`):** inverted full-text dialogue search, semantic knowledge graph (triples + export/import), background consolidation (`MemoryConsolidator`), long-context compression (`ContextCompressor`), and process/habit analytics (`systemwatch`).
- **Controlled self-evolution (`selfdev`):** `background_first` mode on dedicated port `8081` plus optional night cycle; every proposed patch is tested in an isolated **`EvolutionWorktree`**, saved to `data/mind/proposals/` with before/after hashes, and applied only after your **manual diff review** — while **`UpdateRecovery`** automatically restores a healthy state if startup fails.
- **Model fine-tuning (`finetune`):** DLP-scrubbed SFT/QLoRA dataset export, `train_unsloth.py` generation, and local training runs.

</details>

<details>
<summary><b>🎭 Desktop Panel (22 Sections) & Live 3D Avatar</b> — Web3D VRM, 39 models & character cards</summary>

- **PySide6 Control Panel (22 sections):** *Command Center, Chat, Reminders, Memory, Actions (with live search & quick tiles), Settings, Logs, Users, Contacts, Skills, Projects, Explorer, External Models, Support, Mind, Studio, Apps, Architecture, Security, Auto & Office, Search & Agents, Mind PRO* + 42 crisp vector SVG icons.
- **`Web3D` stage (`Three.js` + `@pixiv/three-vrm`):** built-in J.A.R.V.I.S.-inspired holographic spheres (`android` — **Noah Sphere Core**, `aria-3d` — **Aria Sphere Astral**) with plasma core, 48-band voice equalizer and 420 particles; **39** ready-to-use Grab3D models with automatic 19-bone humanoid rigging, T-pose arm relaxation, gestures and floor anchoring, 360° Studio orbit inspection, and custom `.vrm`, `.glb`, `.gltf`, `.obj`, `.fbx` model loading.
- **Personas (`personas` — 5 actions):** import, export, switch, and edit `JSON` (V1/V2/V3) and `PNG chara_card` character cards.

</details>

<details>
<summary><b>📱 Web Remote, Android APK, VPS Relay & Gateway</b> — PairDrop, Syncthing, Telegram, Email & A2A</summary>

- **Web Remote (port `8800`) & OpenAI API:** full browser cockpit, OpenAI-compatible API (`/v1/models`, `/v1/chat/completions`), live `/app/<slug>/` preview with `SameSite` cookies, LAN file sharing (`PairDrop` `/api/share` + chunked relay/Telegram delivery for large files), **`Syncthing`** sync bundles (`sync_prepare_bundle`), QR/token phone pairing (`/api/pairing`), and background heavy-task notifications.
- **Android Companion (`NoahMobile.apk`):** mobile voice input & TTS, chat, memory, reminders, PC screenshots, backups, confirmation prompts for risky actions, and seamless switching between **LAN / VPS Relay / Telegram Bridge**.
- **Lightweight `VPS Relay` (`relay/noah_relay.py`):** runs on a 512 MB RAM VPS, single port for HTTP + PC WS tunnel + mobile WS push, HMAC auth, and trusted-device control.
- **Messaging & mail gateway (`gateway`):** `Telegram` (including fallback PC control via Telegram bridge), `Discord`, `Gmail`, `IMAP/SMTP` (`Yandex Mail`, `Mail.ru` with outbound DLP check), plus signed **`A2A`** node-to-node envelopes with replay protection.

</details>

<details>
<summary><b>🛡️ Security, Guardian & Code Audit</b> — `socket_guard`, DLP, sandbox & reverse audit</summary>

- **Isolated Guardian (`supervisor.py` + `supervisor_worker.py`):** separate worker process with sanitized environment and HMAC IPC, blocking unauthorized Python socket traffic (`socket_guard`).
- **Strict domain allowlist:** **86** vetted hosts in `ALLOWED_HOSTS` (editable only manually via the desktop panel with audit logging) plus disk self-replication scan.
- **DLP filter & OS protection:** intercepts passwords, tokens, API keys, and card numbers before leaving via network, email, webhooks, backups, or training exports; blocks writes to critical system paths; verifies tokens with `hmac.compare_digest`; prevents duplicate instances via `noah.lock`.
- **Sandbox & deep security audit (`sandbox` + `security_audit` + `code_review`):** isolated Python/command execution (AST filter + Win32 Job Object / memory limits), script inspection (`AST` + `VirusTotal`), 5-phase static codebase security audit, URL & IDN phishing check (`check_url` + `urlscan.io`), and static PE/ELF/script reverse audit without execution (`reverse_audit`).
- **NVIDIA NeMo Helix integration (`noah/helix/`, 8 actions):**
  - **Guardrails & Jailbreak Detection:** protects inbound messages, external channels, and attachments against `prompt_injection`, `jailbreak`, Base64/zero-width obfuscation, plus `closed-book` eval filtering.
  - **PII & Secret Shield + Anonymizer:** context-guarded scanner (Luhn cards, `nvapi-`, `sk-`, `ghp_`, `AKIA`, `AIza`, `JWT`, private keys) and dataset/log redaction.
  - **Compass & Evals / Eval Author:** local `TraceRecorder` (`traces.db`), recurring failure/anomaly insights, automated trace-to-eval test authoring, and `ExactMatch`, `F1`, `BLEU`, `NumberCheck`, `ToolAcc`, `LLM-Judge` metrics.
  - **Agent Hardener (War-Game):** automated *Attack → Defend → Validate* red-teaming across 6 threat categories.
  - **Switchyard Routing & Prompt Master (+ GA):** `capability_router` / `stage_router` / `random_routing` model selection, 9-dimension prompt optimization, and `GA Prompt Optimizer` with adaptive `Oracle Feedback` + `Safe Synthesizer`.

</details>

---

## 🚀 Quick Start in 1 Minute

Choose your platform to see setup instructions:

<details open>
<summary><b>🪟 Windows 10 / 11 (x64) — Installer, Noah.exe or Run from Source</b></summary>

**Fastest way:** run the graphical installer [`Noah-Setup-v1.0.exe`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-Setup-v1.0.exe) (lets you pick the app folder, AI models drive, and setup profile), or download standalone [`Noah.exe`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah.exe) / [`Noah-v1.0-portable.zip`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-v1.0-portable.zip).

**No separate Python, Ollama, or llama.cpp installation is required after setup.** On first launch, Noah automatically selects and downloads a local inference engine and AI model; this needs an internet connection and several gigabytes of free disk space. Downloading and setup happen in the background. Without internet, missing local AI files cannot be fetched; cloud mode, if selected, requires internet and your own API key. This is not an offline installer: the model is not included in the installer.

**Run from source:**
```bat
git clone https://github.com/hanoric11-ops/Noah.git
cd Noah
```
1. On first run, launch **`Noah_FixPython.bat`** — sets up embedded Python in `runtime/` and installs `requirements.txt`.
2. Pick a launch mode:
   - **`Noah_GUI.bat`** — full desktop panel with 3D avatar & system tray;
   - **`Noah.bat`** — console mode (`python run_noah.py --console`);
   - **`Noah_VoiceDiag.bat`** — live microphone, speaker & voice-pipeline test;
   - **`Noah_Selftest.bat`** — memory and Mind subsystem self-check;
   - `python run_noah.py --hidden` — silent startup to system tray.

</details>

<details>
<summary><b>🐧 Linux (Ubuntu / Debian / Arch / Fedora)</b></summary>

1. Install system dependencies:
   - **Ubuntu / Debian:**
     ```bash
     sudo apt update && sudo apt install -y python3 python3-venv python3-pip \
       portaudio19-dev ffmpeg libgl1 libegl1 libxcb-cursor0 libxkbcommon0 \
       libdbus-1-3 xclip wl-clipboard tesseract-ocr tesseract-ocr-rus grim
     ```
   - **Arch Linux:**
     ```bash
     sudo pacman -S --needed python python-pip portaudio ffmpeg \
       xclip wl-clipboard tesseract tesseract-data-rus grim
     ```
   - **Fedora:**
     ```bash
     sudo dnf install -y python3 python3-pip portaudio-devel ffmpeg \
       xclip wl-clipboard tesseract tesseract-langpack-rus grim
     ```
2. Clone the repository and set up the virtual environment:
   ```bash
   git clone https://github.com/hanoric11-ops/Noah.git
   cd Noah
   chmod +x *.sh
   ./noah_setup_linux.sh
   ```
3. Launch: `./noah_gui.sh` (GUI, `--hidden` for tray) or `./noah_console.sh` (console).

</details>

<details>
<summary><b>📱 Android + Remote Access from Anywhere (VPS Relay)</b></summary>

1. Install [`NoahMobile.apk`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/NoahMobile.apk) on your phone (Android 7.0+).
2. On your PC, open **Settings → Mobile Remote** (port `8800`) and scan the QR code or enter your PC address and access token in the app.
3. To reach your home PC over cellular networks without a static IP, deploy `relay/noah_relay.py` on any minimal VPS following [`relay/README.md`](relay/README.md) (or use the built-in Telegram bridge).

</details>

<details>
<summary><b>🧩 Documentation, API Keys & Repository Structure</b></summary>

- **Configuration & API keys:** [`docs/API_KEYS.md`](docs/API_KEYS.md) — local/cloud models, `Speaches`, messengers, mail, `VirusTotal`, and `Platega` (user data lives in `data/` or `NOAH_DATA_DIR`).
- **3D Avatars:** [`docs/AVATARS.md`](docs/AVATARS.md) — loading and configuring custom VRM/GLB/FBX models.
- **Skill Catalog:** [`docs/skills/MANIFEST.md`](docs/skills/MANIFEST.md) — directory of all 402 `SKILL.md` skills.
- **Code Layout:** `noah/` (`core.py`, `companions.py`, `ui_ux.py`, `helix/` — NeMo Helix Guardrails/Compass/Evals/Hardener/Switchyard/Prompt Master, `brains/`, `actions/` — 39 modules / 146 actions, `i18n/`, `mind/`, `ui/` + `web3d/`, `remote/`, `speaches_client.py`, `supervisor.py` + `supervisor_worker.py`), `android/`, `relay/`, `scripts/`, `tests/`.

</details>

---

<div align="center">

## 💎 Support the Project & Contact the Author

Noah is developed as an independent open-source project — free for personal non-commercial use.
**Your support helps test new local models, improve voice quality, and grow the mobile companion!**

<br/>

<p align="center">
  <a href="https://pay.cloudtips.ru/p/063b57c">
    <img src="assets/readme/btn_cloudtips_en.svg" alt="Support via CloudTips" width="370"/>
  </a>
  &nbsp;&nbsp;
  <a href="https://boosty.to/hanoric1/donate">
    <img src="assets/readme/btn_boosty_en.svg" alt="Support on Boosty" width="370"/>
  </a>
</p>

<p align="center">
  <a href="https://t.me/hanoric1">
    <img src="assets/readme/btn_telegram_en.svg" alt="Message in Telegram @hanoric1" width="370"/>
  </a>
  &nbsp;&nbsp;
  <a href="mailto:hanoric11@gmail.com">
    <img src="assets/readme/btn_email_en.svg" alt="Email hanoric11@gmail.com" width="370"/>
  </a>
</p>

<p align="center">
  <a href="mailto:hanoric11@gmail.com?subject=Noah%20%E2%80%94%20Commercial%20License">
    <img src="assets/readme/btn_license_en.svg" alt="Commercial License & Partnership (Email)" width="340"/>
  </a>
</p>

</div>

<details>
<summary><b>✨ How Donations Help Noah Grow</b></summary>

- **New local models & performance tuning:** validating quantizations for mainstream GPUs (4–8 GB VRAM) and optimizing CPU speed.
- **Voice, multilingual (`i18n`) & 3D avatar upgrades:** new emotion presets, pronunciation fixes, and smoother animations.
- **Android client & release builds:** automated hardware testing, mobile remote enhancements, and Windows installer polish.
- Thank you to everyone supporting Noah with donations, GitHub stars, or feedback!

</details>

<details>
<summary><b>💼 Commercial Licensing, Integration & Partnerships</b></summary>

For personal, home, and research use, **Noah is completely free** ([`LICENSE`](LICENSE)).
If you wish to use the code or builds in commercial products, SaaS services, retail, or enterprise deployments, please reach out:

- 💬 **Fastest reply on Telegram:** [open chat with `@hanoric1`](https://t.me/hanoric1)
- 📧 **Official licensing email:** [send licensing inquiry](mailto:hanoric11@gmail.com?subject=Noah%20%E2%80%94%20Commercial%20License)
- 🤝 **Suggestions, ideas & bug reports:** [email `hanoric11@gmail.com`](mailto:hanoric11@gmail.com?subject=Noah%20%E2%80%94%20Feedback)

</details>

---

## 📄 License & Third-Party Components

**Noah** is distributed under the **Noah Personal Non-Commercial License** — see [`LICENSE`](LICENSE):
free for personal non-commercial use, including the right for private individuals to study and modify the source code provided all notices and attribution to the **Noah** project (`@hanoric1`) are preserved; commercial use, sale, or commercial distribution requires written permission from the author.

Included and optionally fetched open-source components (`Three.js`, `@pixiv/three-vrm`, `PySide6`/Qt, embedded Python, etc.) are listed in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`noah/ui/web3d/vendor/LICENSES.txt`](noah/ui/web3d/vendor/LICENSES.txt).

> **⚠️ Disclaimer:** Noah can access files, actions, and system tools on your PC. Critical operations require confirmation, and outbound network requests are governed by Guardian's allowlist and DLP filter. Running large local models on CPU only (without a GPU) may produce slower responses.
