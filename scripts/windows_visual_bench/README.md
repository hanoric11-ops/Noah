# Windows-style Noah visual bench

This browser preview mirrors the current Windows/PySide6 panel layout for quick visual checks in Linux sandboxes where Qt/`libGL.so.1` is unavailable. It is a **visual harness**, not the original desktop app and not, by itself, a functional E2E test. Its demo pages keep demo data in the browser and do not write Noah data. The embedded avatar page uses Noah's bundled Web3D engine and local VRM/GLB assets.

## Read-only preview

Run from the repository root:

```bash
python scripts/windows_visual_bench/server.py --host 0.0.0.0 --port 8891
```

The server serves the UI at `/`, the bundled Web3D page under `/web3d/`, and same-origin model routes at `/builtin-models/`. The latter is important when running behind the Arena preview proxy. The live bridge is **off by default**.

## Temporary live Windows bridge

Use this only for an explicitly paired, short-lived QA session. The bench host must be reachable from the Windows PC. For a remote host, open the bench through HTTPS (the Windows agent rejects remote plain HTTP). Do not expose the bridge on an untrusted network, and do not share the preview URL or pairing code.

1. Start the server with `--enable-bridge`; it prints a one-time code to the server console:

   ```bash
   python scripts/windows_visual_bench/server.py --host 0.0.0.0 --port 8891 --enable-bridge
   ```

2. Open the bench's **Live QA** page and enter that code to pair the browser.
3. On the Windows PC that is running Noah, from this checkout run the command shown in the page, replacing the preview URL and code:

   ```powershell
   python scripts/windows_visual_bench/windows_agent.py --bench-url https://<bench-preview-host> --code <12-character-code>
   ```

   The agent requires Pillow (already listed in `requirements.txt`). Noah must be running. Navigation uses Noah's local authenticated bus; chat and direct actions use the optional local Remote API (default `http://127.0.0.1:8800`). If the token is stored outside this checkout's default `data/noah.token`, pass its local path with `--token-file`; the token is never sent to the bench.

The Windows agent captures only a visible top-level Noah window with Win32 `PrintWindow`. It never falls back to whole-screen capture. The bridge blocks full-screen/screen-history/clipboard tools, shell/OS commands, code-execution paths, destructive actions, and workflow triggers that could hide unsafe steps. Messages are screened before entering Noah's `visual_qa` chat channel; model-requested tools are filtered and evaluated again in Noah Core. The direct-action allowlist is deliberately small (`models_status` plus explicitly authorized installation actions); every other action, even if the legacy registry calls it `safe`, requires a default-No confirmation on the Windows PC. If the native confirmation UI is unavailable, the action is denied. The session itself has a hard expiry, and losing the browser heartbeat revokes the session. Frames and bridge credentials remain in process memory and are not written to disk.

The bridge is temporary and uses in-memory state; restarting the server revokes its pairing. Do not enable it on a public or untrusted network. The UI preview remains a shell around the real Windows screenshot; its local demo pages are not live Noah state.

## Windows runner reports

The existing GitHub Hardware Verify workflow uploads a report artifact when GitHub artifact storage is available. From an authenticated checkout, download the latest completed run to ignored workspace storage:

```powershell
python scripts/windows_visual_bench/fetch_ci_reports.py --latest
```

Reports go to `.arena/windows_visual_bench/reports/`. If artifact quota/storage prevents an upload, the script reports that failure; use the workflow run URL/commit comment instead. It does not delete older report folders.
