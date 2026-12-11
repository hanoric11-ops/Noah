#!/usr/bin/env python3
"""Start a loopback-only Windows QA session without E2B or a network tunnel.

The browser, temporary bridge server, and Windows agent all run on this PC.
Only the fixed test profiles and actions already enforced by windows_agent.py
are available. Ctrl+C stops the agent and server process trees.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser

ROOT = Path(__file__).resolve().parents[2]
SERVER_SCRIPT = ROOT / "scripts" / "windows_visual_bench" / "server.py"
AGENT_SCRIPT = ROOT / "scripts" / "windows_visual_bench" / "windows_agent.py"
_READY_RE = re.compile(r"^NOAH_WINDOWS_VISUAL_BENCH_READY http://([^:/]+):(\d+)\s*$")
_PAIR_RE = re.compile(r"^NOAH_VISUAL_QA_BRIDGE_PAIRING_CODE=([A-HJ-NP-Z2-9]{12})\s*$")


def _relay_server_output(stream, output: queue.Queue[str | None]) -> None:
    try:
        for line in stream:
            output.put(line)
    finally:
        output.put(None)


def _start_server(output: queue.Queue[str | None]) -> subprocess.Popen:
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    server = subprocess.Popen(
        [
            sys.executable,
            str(SERVER_SCRIPT),
            "--host", "127.0.0.1",
            "--port", "0",
            "--enable-bridge",
            "--bridge-session-seconds", "3600",
        ],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        shell=False,
        creationflags=creationflags,
    )
    assert server.stdout is not None
    threading.Thread(
        target=_relay_server_output,
        args=(server.stdout, output),
        name="noah-qa-server-output",
        daemon=True,
    ).start()
    return server


def _wait_for_ready(server: subprocess.Popen, output: queue.Queue[str | None], timeout: float) -> tuple[int, str]:
    deadline = time.monotonic() + timeout
    port: int | None = None
    code: str | None = None
    stream_ended = False

    while time.monotonic() < deadline:
        if server.poll() is not None and output.empty():
            break
        try:
            line = output.get(timeout=min(0.25, max(0.01, deadline - time.monotonic())))
        except queue.Empty:
            continue
        if line is None:
            stream_ended = True
            if server.poll() is not None:
                break
            continue

        print(line, end="", flush=True)
        ready_match = _READY_RE.match(line.strip())
        pair_match = _PAIR_RE.match(line.strip())
        if ready_match:
            if ready_match.group(1) != "127.0.0.1":
                raise RuntimeError("Refusing to use a non-loopback QA server address.")
            port = int(ready_match.group(2))
        if pair_match:
            code = pair_match.group(1)
        if port is not None and code is not None:
            return port, code

    state = f"Код завершения сервера: {server.poll()}." if server.poll() is not None else ""
    if stream_ended:
        state += " Поток вывода сервера завершился."
    raise RuntimeError(f"Локальный QA-сервер не запустился за {timeout:.0f} с. {state}".strip())


def _stop_process_tree(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
            proc.wait(timeout=5)
            return
        except (OSError, subprocess.TimeoutExpired, AttributeError):
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                proc.wait(timeout=3)
                return
            except (OSError, subprocess.TimeoutExpired):
                pass
    else:
        try:
            proc.terminate()
            proc.wait(timeout=3)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        proc.kill()
        proc.wait(timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--startup-timeout", type=float, default=20.0, help="Seconds to wait for the local server.")
    args = parser.parse_args(argv)

    if os.name != "nt":
        parser.error("This launcher must run on the Windows PC that hosts Noah.")
    if not SERVER_SCRIPT.is_file() or not AGENT_SCRIPT.is_file() or not (ROOT / "tests").is_dir():
        parser.error("Run this launcher from a complete Noah checkout.")
    if not (1.0 <= args.startup_timeout <= 120.0):
        parser.error("--startup-timeout must be between 1 and 120 seconds.")

    print("Starting local-only QA: server binds to 127.0.0.1; no E2B tunnel is used.", flush=True)
    output: queue.Queue[str | None] = queue.Queue()
    server = _start_server(output)
    agent: subprocess.Popen | None = None
    try:
        port, code = _wait_for_ready(server, output, args.startup_timeout)
        bench_url = f"http://127.0.0.1:{port}"
        print(f"\nLocal QA page: {bench_url}", flush=True)
        print("Enter the 12-character code above in Live QA. Do not share the code.", flush=True)
        try:
            webbrowser.open(bench_url, new=2)
        except Exception as exc:
            print(f"Could not open the browser automatically: {exc}", flush=True)

        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        agent = subprocess.Popen(
            [
                sys.executable,
                str(AGENT_SCRIPT),
                "--bench-url", bench_url,
                "--code", code,
            ],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            shell=False,
            creationflags=creationflags,
        )
        print("Keep this PowerShell window and the Live QA tab open. Ctrl+C stops both local processes.", flush=True)

        while server.poll() is None and agent.poll() is None:
            time.sleep(0.25)
        if agent.poll() is not None:
            print(f"Windows agent exited with code {agent.returncode}.", flush=True)
        if server.poll() is not None:
            print(f"QA server exited with code {server.returncode}.", flush=True)
        return agent.returncode if agent.poll() is not None else (server.returncode or 0)
    except KeyboardInterrupt:
        print("\nStopping local QA session.", flush=True)
        return 0
    except Exception as exc:
        print(f"Local QA launcher error: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        _stop_process_tree(agent)
        _stop_process_tree(server)


if __name__ == "__main__":
    raise SystemExit(main())
