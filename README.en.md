<div align="center">

<img src="assets/readme/hero_en.svg" alt="Noah v1.0 — Private Local AI Assistant" width="100%"/>

<p align="center">
  <a href="README.md">🇷🇺 Русский</a> &nbsp;|&nbsp; <b>🇬🇧 English</b>
</p>

**A desktop AI assistant with local models, voice, memory and PC tools.**
Windows and Linux run the desktop app; Android is a companion remote. Offline use requires the relevant local engines and models to be installed.

**Installable [test prerelease v1.0-rc.1](https://github.com/hanoric11-ops/Noah/releases/tag/v1.0-rc.1)** · [Windows installer (.exe)](https://github.com/hanoric11-ops/Noah/releases/download/v1.0-rc.1/Noah-Setup-v1.0.exe) · [Portable Windows (.zip)](https://github.com/hanoric11-ops/Noah/releases/download/v1.0-rc.1/Noah-win64.zip) · [Android 1.0.1 (.apk, debug)](https://github.com/hanoric11-ops/Noah/releases/download/v1.0-rc.1/NoahMobile.apk)

The EXE and APK are direct downloads, not Actions ZIPs. [SHA-256 checksums](https://github.com/hanoric11-ops/Noah/releases/download/v1.0-rc.1/SHA256SUMS.txt) · [Build and Checkup for the same commit](https://github.com/hanoric11-ops/Noah/actions/runs/51528476348). The stable v1.0 links follow.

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

> **Published v1.0:** the buttons above link to the Windows installer, source ZIP (named Portable ZIP in the release), and Android APK. [SHA256SUMS.txt](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/SHA256SUMS.txt). These files do not contain the changes in this branch.


</div>

---

## ⚡ What Noah Does

Noah can use local models and local data. External services are optional and require their own setup.

<div align="center">
  <img src="assets/readme/showcase_en.svg" alt="Four Core Capabilities of Noah" width="100%"/>
</div>

<br/>

| Area | What is available |
|---|---|
| **Models and memory** | Ollama or llama.cpp, local project data and profiles; configured cloud providers are optional. |
| **Desktop tools** | Files, documents, screen tools, AppGen and Studio. External engines have separate setup requirements. |
| **Voice and avatars** | Local speech backends after setup and built-in Web3D characters such as `android` and `aria-3d`. |
| **Mobile access** | Android is a remote client for Noah on the PC, not an on-device inference engine. |
| **Network and safety** | Permission checks and configurable policies; no guarantee against every malicious file or instruction. |

---

## 🆕 What changed in these sources

**422 bundled `SKILL.md` entries · 187 registered actions · 77 UI icons.** Counted with `python scripts/prepare_release.py --check`; these are source-tree counts, not the contents of the published v1.0 installer. A skill is a catalog entry, not an installed external tool.

<details open>
<summary><b>Changes since the branch's starting snapshot</b></summary>

- **Local models:** the picker reads the Ollama/llama.cpp catalog and can find an installed `llmfit` 1.1.26. It shows hardware fit and estimated tokens/s; without llmfit, installed models remain selectable. Choosing a model, downloading weights and measuring real speed are separate steps.
- **Windows software and public web:** WinGet search, comparison and installed-state checks; install and open require confirmation. Added bounded public HTTPS reading and a download action that requires a successful local ClamAV scan before releasing the file; a scanned file is not guaranteed safe.
- **Studio, apps and companions:** AppGen revision comparison and rollback, loopback preview; ComfyUI job/result recovery; named local n8n webhook after confirmation; SillyTavern status and local model selection/probe. External services must be running and configured separately.
- **Jobs and memory:** HH/Habr import, duplicate handling and local vacancy comparison; PDF citations and optional local OCR; reproducible memory/RAG fixtures. Tests with synthetic data don't establish quality on live services.
- **Distribution:** private build settings are excluded from default release configs. Added artifact inventory, installer smoke checks and pinned third-party sources. See [the integration review](NOAH_INTEGRATION_REVIEW.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [the release checklist](docs/RELEASE_CHECKLIST.md).

</details>

---

## 🎯 Feature Overview

Expand a section to see the main modules. Availability depends on the platform, configuration and any external engines installed.

<details>
<summary><b>🌍 Multilingual Support (`i18n`) & Per-Profile Language</b> — 7 UI/speech languages & `Speaches` server</summary>

- **7 supported languages (`noah/i18n/`):** Russian (`ru`), English (`en`), German (`de`), French (`fr`), Spanish (`es`), Ukrainian (`uk`), and Kazakh (`kk`).
- **Localized UI (7 languages):** instant switching of panels, navigation, controls, and statuses in Settings.
- **Per-user language binding:** each user profile stores its own interface language, TTS voice, STT routing, and 3D avatar.
- **Automatic STT routing + `Speaches`:** uses local `GigaAM-v3` for Russian, `faster-whisper` for other languages, and optionally connects to an OpenAI-compatible **`Speaches`** server (`/v1/audio/speech` and `/v1/audio/transcriptions`) for multilingual TTS/STT with automatic fallback to built-in engines.

</details>

<details>
<summary><b>🧠 Local Brain, Hardware Adaptation & Multi-Agents</b> — llama.cpp, quantization, routing, `Planner` & `MCP`</summary>

- **First run:** detects the available CPU, RAM and GPU/VRAM. Engine setup and optional downloads are separate from model recommendations.
- **Support for `PrismML llama.cpp` (`CUDA 12.4` / `Vulkan` / `CPU`):** enforces a VRAM cap (`vram_cap_gb = 8.0 GB`) with layer offload to system RAM, supports dense models like **`Ternary-Bonsai-2.5-27B Q2_0`**, custom GGUF quantization via `llama-quantize` (`models_quant_plan` / `models_quantize`), plus `Ollama` and cloud APIs (`OpenAI`, `Anthropic`, `Gemini`, `DeepSeek`, `Groq`, `OpenRouter`, `Mistral`, `xAI`, or custom endpoints).
- **Role-based routing & `IPW` metrics:** separate models per role (`chat`, `code`, `appgen`, `studio`, `rag`, `planner`, `guard`, `selfdev`), token speed and VRAM budget telemetry, plus a dedicated port `8081` for background `selfdev` without colliding with active chat.
- **Smart load governor (`loadguard` + `bgops`):** 3-resource throttling (CPU + RAM + GPU) can limit background load; toggle **`unlimited_heavy_mode`** to lift limits during science, studio, or training workloads.
- **Multi-agent orchestration & code execution:** DAG task **`Planner`** + 5-role sub-agent pool (`planner`, `researcher`, `coder`, `reviewer`, `executor`), **`CodeActionExecutor`** (Python execution with AST checks), formal **`MCP` bridge** (`Model Context Protocol`), and optional **`exo`** LAN cluster support.

- **Model recommendations:** in **Settings → Local Brain**, refresh the model list from Ollama or llama.cpp. **Model recommendations and speed estimates** looks for the optional `llmfit` 1.1.26 next to Noah, in `tools`, or on `PATH`, then asks before running it. Its tokens/s values are estimates, not measured speed. Without llmfit you can still choose models listed by the server. The picker does not download models or switch automatically.

</details>

<details>
<summary><b>🎤 Voice, Ears & Diction</b> — GigaAM-v3, Blue TTS v3, stress marks, `Qwen3-TTS` cloning & diagnostics</summary>

- **Offline speech recognition:** high-accuracy **`GigaAM-v3`** (int8) for Russian plus **`faster-whisper`** as multilingual fallback, wake-word detection ("Noah" / "Ной") with auto-gain and echo cancellation, and live audio diagnostics (`Noah_VoiceDiag.bat`).
- **Natural speech synthesis (`Blue TTS v3`):** 15 offline voices at 44.1 kHz, automatic Russian stress marks and `ё` restoration, normalization of numbers, dates, and abbreviations (`voice_human`), and code-block filtering before reading aloud.
- **Speech director & `Qwen3-TTS` (`VoiceDirector` + `voice_studio`):** multi-speaker dialogue scripts, pauses, emotion tags (`[joy]`, `[calm]`, `[whisper]`), `Qwen3-TTS` studio backend (3s WAV voice cloning + `x_vector_only`, 9 `CustomVoice` speakers, `VoiceDesign` from text prompt), and end-to-end latency profiler (`voice.latency_report`).

</details>

<details>
<summary><b>💼 App Generator (`appgen` + `UI/UX Pro Max`), Studio, Office & Career</b> — app generation, media and documents</summary>

- **Full-stack App Generator (`appgen` — 15 actions + `UI/UX Pro Max`):** 6 project templates (`default`, `landing`, `dashboard`, `portfolio`, `tool`, `store` with **`Platega`** payments & HMAC webhooks), built-in local design intelligence engine **`ui_ux_design` (`UI/UX Pro Max`)** (palettes, font pairings, UX rules, and CSS/DTCG tokens for `design_query`), design branches (`appgen_branch`), iterative edits and `.history/vN` rollbacks, visual DOM/CSS inspector and themes, live runner with log reader & autofix, and instant `/app/<slug>/` preview.
- **Creative Studio (`studio` — 12 actions):** image generation (`ComfyUI`), video (`LTX-Video`), scripted movies (`MoneyPrinterTurbo`), multi-chapter story/book generation (`studio_book`), local engine manager, style presets, history, and gallery.
- **Office documents & career tools:** read, create, and edit `Word` (`.docx`), `Excel` (`.xlsx`), `PowerPoint` (`.pptx`), and `PDF` with macro/zip-bomb protection (`office_safety.py`), plus job search, resume/cover-letter generation, and interview prep (`job_search`).
- **Repository architecture map (`archmap`):** builds module dependency graphs in `SVG` and `PNG`.

</details>

<details>
<summary><b>🖥️ PC Control, Screen Vision, Science, Browser, Companions & Games</b> — cleanup, Winhance, System Informer, 18 sci packages & skill catalog</summary>

- **Screen vision (`screensense` + `vision`):** lightweight background screen observer (background mode, compact local deltas with zero data leakage) and on-demand local OCR / VLM ("read the error on screen", `screen_events`).
- **Disk hygiene & OS customization:** fast file indexer (`fileindex`), duplicate finder and largest-folder analyzer, leftover uninstaller cleanup and temp cleaner (`cleanup` — 8 actions), safe Windows/Linux personalization (theme, wallpaper, accent color, taskbar) with auto registry/settings backup and 1-click rollback (`os_personalize`, `os_backup`), **`Winhance`** optimization presets & safe launcher (with automatic pre-launch `os_backup`), live process/network inspection & **`System Informer`** companion, clipboard history (`cliplog`), resumable download manager (`dlman`), and Windows service / autostart installer (`install_service`).
- **PC automation, agents & companions:** isolated headless browser (`browser_use`), **`n8n`** workflow triggers, optional coding tool **`Ouroboros`** (with a separate workspace in `sandbox/ouroboros_workspaces` on port `18765`), **`SillyTavern`** OpenAI `/v1` bridge & bidirectional PNG/JSON card sync, CLI wrapper for allowed tools (`cli_hands`), and screen **`GUI` agent** with confirmation prompts.
- **Science, skills & hot-plug plugins:** lazy installer for **18 scientific libraries** (`sci_packages` — bioinformatics, chemistry, physics/math, data science, neuroscience), **built-in `SKILL.md` skills** (including `ui-ux-pro-max`, `nemo-helix-*`, business, engineering, science, IT, design, finance, daily life), and hot-reloadable third-party `plugin.json` packages.
- **Games & saves (`game_saves` + `game_bridge`):** automatic game-save discovery, deduplication, and ZIP backup, plus a bridge for supported games.

</details>

<details>
<summary><b>🧩 Memory, Profiles & Self-Evolution</b> — knowledge graph, `UpdateRecovery` & SFT/QLoRA</summary>

- **Profile isolation & trust levels:** each user has isolated dialogues, facts, habits, reminders, projects, and contacts; access tiers enforce `owner` / `verified` / `unverified` + `TOFU` device pairing.
- **Smart memory (`Memory` + `KnowledgeStore`):** inverted full-text dialogue search, semantic knowledge graph (triples + export/import), background consolidation (`MemoryConsolidator`), long-context compression (`ContextCompressor`), and process/habit analytics (`systemwatch`).
- **Self-development (`selfdev`):** the repository includes patch proposals, worktree checks and recovery tools. Review the diff and test a patch before applying it.
- **Model fine-tuning (`finetune`):** DLP-scrubbed SFT/QLoRA dataset export, `train_unsloth.py` generation, and local training runs.

</details>

<details>
<summary><b>🎭 Desktop Panel (Multiple Pages) & Live 3D Avatar</b> — Web3D VRM, model catalog & character cards</summary>

- **PySide6 Control Panel (multiple pages):** *Command Center, Chat, Reminders, Memory, Actions (with live search & quick tiles), Settings, Logs, Users, Contacts, Skills, Projects, Explorer, External Models, Support, Mind, Studio, Apps, Architecture, Security, Auto & Office, Search & Agents, Mind PRO* + vector SVG icons.
- **`Web3D` stage (`Three.js` + `@pixiv/three-vrm`):** the built-in **Noah — Aurora** (`android`) with hovering motion, an illuminated visor and a speech-reactive star, plus **Aria** (`aria-3d`) in VRM format; **39** ready-to-use Grab3D models with automatic 19-bone humanoid rigging, T-pose arm relaxation, gestures and floor anchoring, 360° Studio orbit inspection, and custom `.vrm`, `.glb`, `.gltf`, `.obj`, `.fbx` model loading.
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
- **Network policy:** bounded public HTTPS reads are separate from trusted service access. The allowlist is used for protected service requests, not as a count of all sites users can read.
- **DLP filter & OS protection:** intercepts passwords, tokens, API keys, and card numbers before leaving via network, email, webhooks, backups, or training exports; blocks writes to critical system paths; verifies tokens with `hmac.compare_digest`; prevents duplicate instances via `noah.lock`.
- **Security tooling:** `sandbox`, `security_audit` and `code_review` include checks for scripts, URLs and code. External scanners require separate configuration. The checks are not a guarantee of safe execution.
- **NVIDIA NeMo Helix integration (`noah/helix/`, 8 actions):**
  - **Guardrails & Jailbreak Detection:** protects inbound messages, external channels, and attachments against `prompt_injection`, `jailbreak`, Base64/zero-width obfuscation, plus `closed-book` eval filtering.
  - **PII & Secret Shield + Anonymizer:** context-guarded scanner (Luhn cards, `nvapi-`, `sk-`, `ghp_`, `AKIA`, `AIza`, `JWT`, private keys) and dataset/log redaction.
  - **Compass & Evals / Eval Author:** local `TraceRecorder` (`traces.db`), recurring failure/anomaly insights, automated trace-to-eval test authoring, and `ExactMatch`, `F1`, `BLEU`, `NumberCheck`, `ToolAcc`, `LLM-Judge` metrics.
  - **Agent Hardener (War-Game):** automated *Attack → Defend → Validate* red-teaming across 6 threat categories.
  - **Switchyard Routing & Prompt Master (+ GA):** `capability_router` / `stage_router` / `random_routing` model selection, 9-dimension prompt optimization, and `GA Prompt Optimizer` with adaptive `Oracle Feedback` + `Safe Synthesizer`.

</details>

---

## 🚀 Quick Start

Choose your platform to see setup instructions:

<details open>
<summary><b>🪟 Windows 10 / 11 (x64) — Installer, Noah.exe or Run from Source</b></summary>

**Published v1.0:** use the [Windows installer](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-Setup-v1.0.exe). The archive named [Portable ZIP](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-v1.0-portable.zip) contains source files. For a fresh `--onedir` build, keep `dist/Noah` together and run `Noah.exe` from that directory. Model weights are not built into the installer; missing dependencies may need network access and disk space.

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

**Build the current source on Windows** (PowerShell, Python 3.12 with `pip`):

```powershell
python -m pip install -r requirements.txt pyinstaller pyflakes
python .\scripts\prepare_release.py --check
python .\scripts\build_exe.py
```

For an installer, install Inno Setup 6 and add `--require-installer`. See [the release checklist](docs/RELEASE_CHECKLIST.md) for smoke checks.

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

**Published v1.0 (Android 7.0+):** install the [release APK](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/NoahMobile.apk) and follow the connection instructions in that version. It does not include the new one-time QR flow or live control described below.

**Testing Android 1.0.1 (Android 7.0+):**

1. [Download `NoahMobile.apk` directly](https://github.com/hanoric11-ops/Noah/releases/download/v1.0-rc.1/NoahMobile.apk). It may not install over an APK signed with a different key. Do not uninstall your existing app without first checking how to preserve its settings.
2. Run Noah on your PC from [the matching candidate commit](https://github.com/hanoric11-ops/Noah/commit/6908dfed12c8a853a8f24593411d5901976d748c), not the published v1.0 installer. Put both devices on the same local network. In the PC mobile remote settings, select **Connect phone via QR**, then scan and confirm in NoahMobile. No address or token is entered manually.
3. Live viewing and control use separate, temporary permissions granted on the PC. Cellular access requires a compatible HTTPS relay; live video and input outside the LAN also require TURN. See the [relay setup](relay/README.md) and [physical-device acceptance checklist](docs/ANDROID_PC_ACCEPTANCE.md). The emulator passed QR pairing; physical camera, desktop input, and cellular access are not yet verified.

</details>

<details>
<summary><b>🧩 Documentation, API Keys & Repository Structure</b></summary>

- **Configuration & API keys:** [`docs/API_KEYS.md`](docs/API_KEYS.md) — local/cloud models, `Speaches`, messengers, mail, `VirusTotal`, and `Platega` (user data lives in `data/` or `NOAH_DATA_DIR`).
- **3D Avatars:** [`docs/AVATARS.md`](docs/AVATARS.md) — loading and configuring custom VRM/GLB/FBX models.
- **Skill Catalog:** [`docs/skills/MANIFEST.md`](docs/skills/MANIFEST.md) — reference for the bundled `SKILL.md` catalog (422 entries in the current source tree).
- **Code Layout:** `noah/` (`core.py`, `companions.py`, `ui_ux.py`, `helix/` — NeMo Helix Guardrails/Compass/Evals/Hardener/Switchyard/Prompt Master, `brains/`, `actions/` — action registry, `i18n/`, `mind/`, `ui/` + `web3d/`, `remote/`, `speaches_client.py`, `supervisor.py` + `supervisor_worker.py`), `android/`, `relay/`, `scripts/`, `tests/`.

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

> These are public contact details for reaching the author directly. Diagnostics in the app remain local by default. Do not post logs or tokens in public reports.

---

## 📄 License & Third-Party Components

**Noah** is distributed under the **Noah Personal Non-Commercial License** — see [`LICENSE`](LICENSE):
free for personal non-commercial use, including the right for private individuals to study and modify the source code provided all notices and attribution to the **Noah** project (`@hanoric1`) are preserved; commercial use, sale, or commercial distribution requires written permission from the author.

Included and optionally fetched open-source components (`Three.js`, `@pixiv/three-vrm`, `PySide6`/Qt, embedded Python, etc.) are listed in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`noah/ui/web3d/vendor/LICENSES.txt`](noah/ui/web3d/vendor/LICENSES.txt).

> **⚠️ Disclaimer:** Noah can access files, actions, and system tools on your PC. Some actions require confirmation. Network rules and DLP reduce risk but do not guarantee safety. Running large local models on CPU only (without a GPU) may produce slower responses.

> **Development status and liability.** Noah is still under development and is provided “as is.” The developer does not guarantee the preservation of user data, absolute security, or full functionality of all features. To the extent permitted by applicable law, the developer is not liable for loss or corruption of data or for the consequences of failures when using the software. Back up important files before installing or updating Noah or using it to work with those files.
