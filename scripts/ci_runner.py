#!/usr/bin/env python3
"""Кроссплатформенный оркестратор CI-проверок на self-hosted ПК (Windows/Linux).

Запускает по шагам (не прерывая сбор отчёта при ошибке на одном из шагов):
  1. scripts/verify_hardware.py -> ci_artifacts/verify_stdout.txt + verify_report.md + PNG
  2. python -m pyflakes noah    -> ci_artifacts/pyflakes.log (ловит undefined name)
  3. python -m pytest tests -q  -> ci_artifacts/pytest_out.txt (если RUN_FULL_PYTEST != 0)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run_and_tee(cmd: list[str], log_path: Path, *, env: dict | None = None) -> int:
    print(f"\n>>> Running: {' '.join(cmd)}", flush=True)
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    chunks: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        chunks.append(line)
    rc = proc.wait()
    log_path.write_text("".join(chunks), encoding="utf-8")
    return rc


def main() -> int:
    art_dir = Path(os.environ.get("VERIFY_ARTIFACTS_DIR") or (ROOT / "ci_artifacts")).resolve()
    art_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    overall_rc = 0

    # 1. Hardware + UI + PrismML + selfdev + mail
    rc_hw = _run_and_tee([py, str(ROOT / "scripts" / "verify_hardware.py")], art_dir / "verify_stdout.txt")
    if rc_hw != 0:
        print(f"::error::verify_hardware.py failed (exit {rc_hw})", flush=True)
        overall_rc = 1

    # 2. pyflakes (F821 undefined names)
    rc_pf = _run_and_tee([py, "-m", "pyflakes", "noah"], art_dir / "pyflakes.log")
    pf_text = (art_dir / "pyflakes.log").read_text(encoding="utf-8", errors="replace")
    undef = [ln for ln in pf_text.splitlines() if "undefined name" in ln.lower()]
    if undef:
        print("::error::pyflakes found undefined names:\n" + "\n".join(undef[:20]), flush=True)
        overall_rc = 1
    else:
        print(f"pyflakes OK (0 undefined names, raw rc={rc_pf})", flush=True)

    # 3. Full pytest suite
    if os.environ.get("VERIFY_RUN_PYTEST", "1").strip().lower() not in ("0", "false", "no"):
        pt_env = dict(os.environ)
        pt_env["PYTHONUTF8"] = "1"
        pt_env["PYTHONIOENCODING"] = "utf-8"
        rc_pt = _run_and_tee(
            [py, "-m", "pytest", "tests", "-q", "--tb=short"],
            art_dir / "pytest_out.txt",
            env=pt_env,
        )
        if rc_pt != 0:
            print(f"::error::pytest failed (exit {rc_pt})", flush=True)
            overall_rc = 1

    return overall_rc


if __name__ == "__main__":
    raise SystemExit(main())
