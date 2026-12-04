#!/usr/bin/env python3
"""Кроссплатформенный оркестратор CI-проверок на self-hosted ПК (Windows/Linux).

Запускает по шагам (не прерывая сбор отчёта при ошибке на одном из шагов):
  1. scripts/verify_hardware.py -> ci_artifacts/verify_stdout.txt + verify_report.md + PNG
  2. python -m pyflakes noah    -> ci_artifacts/pyflakes.log (ловит undefined name)
  3. python -m pytest tests     -> ci_artifacts/pytest_out.txt (если RUN_FULL_PYTEST != 0)
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=15,
            )
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_and_tee(cmd: list[str], log_path: Path, *, env: dict | None = None, timeout_s: int = 480) -> int:
    print(f"\n>>> Running: {' '.join(cmd)}", flush=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    run_env = dict(os.environ if env is None else env)
    run_env["PYTHONUNBUFFERED"] = "1"
    run_env["PYTHONFAULTHANDLER"] = "1"
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=run_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    timed_out = [False]

    def _watchdog() -> None:
        timed_out[0] = True
        print(f"\n::error::Process timed out after {timeout_s}s: {' '.join(cmd)}", flush=True)
        _kill_tree(proc)

    timer = threading.Timer(timeout_s, _watchdog)
    timer.daemon = True
    timer.start()
    try:
        assert proc.stdout is not None
        with open(log_path, "w", encoding="utf-8", buffering=1) as lf:
            for line in proc.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
                lf.write(line)
                lf.flush()
            if timed_out[0]:
                lf.write(f"\n[CI_TIMEOUT after {timeout_s}s]\n")
                lf.flush()
        rc = proc.wait(timeout=15)
    except Exception as exc:
        _kill_tree(proc)
        rc = 124
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"\n[CI_RUNNER_EXCEPTION {type(exc).__name__}: {exc}]\n")
    finally:
        timer.cancel()
    return 124 if timed_out[0] else rc


def main() -> int:
    art_dir = Path(os.environ.get("VERIFY_ARTIFACTS_DIR") or (ROOT / "ci_artifacts")).resolve()
    art_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    overall_rc = 0

    # 0. Swarm passes (Роли 4–8, последовательно по SWARM_PASS=pass1..pass5|all)
    swarm_sel = os.environ.get("SWARM_PASS", "none").strip().lower()
    pass_map = {
        "pass1": ("swarm_pass1_ui.py", "swarm_pass1_stdout.txt", 300),
        "pass2": ("swarm_pass2_chat.py", "swarm_pass2_stdout.txt", 360),
        "pass3": ("swarm_pass3_fuzz.py", "swarm_pass3_stdout.txt", 240),
        "pass4": ("swarm_pass4_integrations.py", "swarm_pass4_stdout.txt", 300),
        "pass5": ("swarm_pass5_contracts.py", "swarm_pass5_stdout.txt", 300),
    }
    selected_passes: list[str] = []
    if swarm_sel == "all":
        selected_passes = ["pass1", "pass2", "pass3", "pass4", "pass5"]
    elif swarm_sel in pass_map:
        selected_passes = [swarm_sel]

    for pk in selected_passes:
        script_name, log_name, p_timeout = pass_map[pk]
        rc_sw = _run_and_tee(
            [py, str(ROOT / "scripts" / script_name)],
            art_dir / log_name,
            timeout_s=p_timeout,
        )
        if rc_sw != 0:
            print(f"::error::{script_name} failed (exit {rc_sw})", flush=True)
            overall_rc = 1

    # 1. Hardware + UI + PrismML + voice + all subsystems
    if os.environ.get("VERIFY_RUN_HARDWARE", "1").strip().lower() not in ("0", "false", "no"):
        hw_timeout = 1500 if (os.environ.get("VERIFY_DOWNLOAD_BONSAI") == "1" or os.environ.get("VERIFY_DOWNLOAD_TEST_MODEL") == "1") else 480
        rc_hw = _run_and_tee(
            [py, str(ROOT / "scripts" / "verify_hardware.py")],
            art_dir / "verify_stdout.txt",
            timeout_s=hw_timeout,
        )
        if rc_hw != 0:
            print(f"::error::verify_hardware.py failed (exit {rc_hw})", flush=True)
            overall_rc = 1

    # 2. pyflakes (F821 undefined names)
    rc_pf = _run_and_tee([py, "-m", "pyflakes", "noah"], art_dir / "pyflakes.log", timeout_s=120)
    pf_text = (art_dir / "pyflakes.log").read_text(encoding="utf-8", errors="replace")
    undef = [ln for ln in pf_text.splitlines() if "undefined name" in ln.lower()]
    if undef:
        print("::error::pyflakes found undefined names:\n" + "\n".join(undef[:20]), flush=True)
        overall_rc = 1
    else:
        print(f"pyflakes OK (0 undefined names, raw rc={rc_pf})", flush=True)

    # 3. Full pytest suite (с faulthandler_timeout=45с на случай зависших тестов)
    if os.environ.get("VERIFY_RUN_PYTEST", "1").strip().lower() not in ("0", "false", "no"):
        pt_env = dict(os.environ)
        pt_env["PYTHONUTF8"] = "1"
        pt_env["PYTHONIOENCODING"] = "utf-8"
        rc_pt = _run_and_tee(
            [
                py, "-m", "pytest", "tests", "-v", "--tb=short",
                "-o", "faulthandler_timeout=45",
                "-o", "faulthandler_exit_on_timeout=true",
            ],
            art_dir / "pytest_out.txt",
            env=pt_env,
            timeout_s=480,
        )
        if rc_pt != 0:
            print(f"::error::pytest failed (exit {rc_pt})", flush=True)
            overall_rc = 1

    return overall_rc


if __name__ == "__main__":
    raise SystemExit(main())
