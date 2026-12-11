# Windows-style Noah visual bench

This browser preview mirrors the current Windows/PySide6 panel layout for quick visual checks in Linux sandboxes where Qt/`libGL.so.1` is unavailable. It is a **visual harness**, not the original desktop app and not, by itself, a functional E2E test. Its demo pages keep demo data in the browser and do not write Noah data. The embedded avatar page uses Noah's bundled Web3D engine and local VRM/GLB assets.

## Read-only preview

Run from the repository root:

```bash
python scripts/windows_visual_bench/server.py --host 0.0.0.0 --port 8891
```

The server serves the UI at `/`, the bundled Web3D page under `/web3d/`, and same-origin model routes at `/builtin-models/`. The latter is important when running behind the Arena preview proxy. The live bridge is **off by default**.

## One-command local Windows QA

For a PC-local review, no E2B sandbox, public URL, or port-forward is needed. From the current Noah checkout, run:

```powershell
python scripts\windows_visual_bench\run_local_qa.py
```

Start Noah separately in its normal Windows desktop session first; the launcher starts only the QA bench and agent, not the Noah application itself. The launcher binds the bench exclusively to `127.0.0.1` on an automatically selected port, starts the Windows agent, and opens the browser. Enter the one-time code printed in that PowerShell window under **Live QA**. Test requests still use only the fixed profiles and each run still requires a separate default-No confirmation on Windows. `Ctrl+C` stops the local agent and server. The assistant cannot access this loopback page directly; share the resulting screenshot/log in chat for review.

The local viewer heartbeat continues while the tab is backgrounded; browser timer throttling is tolerated for up to three minutes. The bridge still has a hard one-hour limit and revokes after the idle grace if its browser heartbeat disappears.

## Temporary live Windows bridge

Use this only for an explicitly paired, short-lived QA session. The bench host must be reachable from the Windows PC. For a remote host, open the bench through HTTPS (the Windows agent rejects remote plain HTTP). Do not expose the bridge on an untrusted network, and do not share the preview URL or pairing code.

1. Start the server with `--enable-bridge`; it prints a one-time code to the server console:

   ```bash
   python scripts/windows_visual_bench/server.py --host 0.0.0.0 --port 8891 --enable-bridge --bridge-session-seconds 3600
   ```

2. Open the bench's **Live QA** page and enter that code to pair the browser.
3. On the Windows PC that is running Noah, from this checkout run the command shown in the page, replacing the preview URL and code:

   ```powershell
   python scripts/windows_visual_bench/windows_agent.py --bench-url https://<bench-preview-host> --code <12-character-code>
   ```

   The agent requires Pillow (already listed in `requirements.txt`). Live screenshots/navigation/chat/actions need a running Noah window, its authenticated local bus, and the local Remote API (default `http://127.0.0.1:8800`). Fixed test profiles run against this checkout and do not need Noah's API. If the token is stored outside this checkout's default `data/noah.token`, pass its local path with `--token-file`; the token is never sent to the bench.

The Windows agent captures only a visible top-level Noah window with Win32 `PrintWindow`. It never falls back to whole-screen capture. The bridge blocks full-screen/screen-history/clipboard tools, arbitrary shell/OS commands, arbitrary code-execution paths, destructive actions, and workflow triggers. Messages are screened before entering Noah's `visual_qa` chat channel; model-requested tools are filtered and evaluated again in Noah Core. The direct-action allowlist is deliberately small (`models_status` plus explicitly authorized installation actions); every other action, even if the legacy registry calls it `safe`, requires a default-No confirmation on the Windows PC. If the native confirmation UI is unavailable, the action is denied.

Live QA also exposes four **fixed test profiles**: `supervisor_ipc`, `wake_native`, `full_pytest`, and `full_check`. Each profile has a hard-coded argv vector; no shell command, pytest selector, path, or environment value comes from the browser. The Windows agent shows a separate default-No confirmation on the PC for every test run. Test children receive a reduced environment with secret-like variables removed and an isolated temporary `NOAH_DATA_DIR`/home. `full_check` retains its report under the ignored `ci_artifacts/windows_visual_qa_*` folder, but disables model downloads, llama-server inference, and system-volume changes. It still executes the checked-out repository's test code as the local account, so only approve a checkout you trust.

The session has a hard expiry; closing the Live QA page or losing its heartbeat revokes it, and `Ctrl+C` stops the Windows agent. Frames and bridge credentials remain in process memory and are not written to disk. The Arena-side control endpoint binds to `127.0.0.1` on a separate ephemeral port; it is not exposed through the public preview. Restarting the server revokes its pairing. Do not enable it on an untrusted network, and do not share the preview URL or pairing code. The UI preview remains a shell around the real Windows screenshot; its local demo pages are not live Noah state.

## Windows runner reports

The existing GitHub Hardware Verify workflow uploads a report artifact when GitHub artifact storage is available. From an authenticated checkout, download the latest completed run to ignored workspace storage:

```powershell
python scripts/windows_visual_bench/fetch_ci_reports.py --latest
```

Reports go to `.arena/windows_visual_bench/reports/`. If artifact quota/storage prevents an upload, the script reports that failure; use the workflow run URL/commit comment instead. It does not delete older report folders.
