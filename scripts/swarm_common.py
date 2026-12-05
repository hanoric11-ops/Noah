#!/usr/bin/env python3
"""Общие хелперы для 5 последовательных проверок роя (Роли 4–8) на реальном ПК."""
from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def artifacts_dir() -> Path:
    d = Path(os.environ.get("VERIFY_ARTIFACTS_DIR") or (ROOT / "ci_artifacts")).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    default_cache = Path(os.environ.get("RUNNER_TOOL_CACHE") or tempfile.gettempdir()) / "_noah_ci_cache"
    d = Path(os.environ.get("NOAH_CI_CACHE") or default_cache).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextmanager
def isolated_env(prefix: str = "noah_swarm_"):
    """Полностью изолированная временная папка NOAH_DATA_DIR + config.json."""
    tmp = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    old_env = os.environ.get("NOAH_DATA_DIR")
    old_skip_dl = os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")
    os.environ["NOAH_DATA_DIR"] = str(tmp)
    os.environ["NOAH_SKIP_AUTO_DOWNLOAD"] = "1"

    import noah as noah_pkg
    import noah.config as cfgmod
    import noah.paths as pmod

    old_cfg_path = cfgmod.CONFIG_PATH
    old_pkg_data = getattr(noah_pkg, "DATA_DIR", None)
    iso_cfg = tmp / "config.json"
    if (ROOT / "config.json").is_file():
        shutil.copy2(ROOT / "config.json", iso_cfg)
    cfgmod.CONFIG_PATH = iso_cfg
    pmod.set_data_dir_override(str(tmp))
    noah_pkg.DATA_DIR = tmp
    try:
        yield tmp
    finally:
        cfgmod.CONFIG_PATH = old_cfg_path
        if old_env is None:
            os.environ.pop("NOAH_DATA_DIR", None)
            pmod.set_data_dir_override(None)
        else:
            os.environ["NOAH_DATA_DIR"] = old_env
            pmod.set_data_dir_override(old_env)
        if old_pkg_data is not None:
            noah_pkg.DATA_DIR = old_pkg_data
        if old_skip_dl is None:
            os.environ.pop("NOAH_SKIP_AUTO_DOWNLOAD", None)
        else:
            os.environ["NOAH_SKIP_AUTO_DOWNLOAD"] = old_skip_dl
        shutil.rmtree(tmp, ignore_errors=True)


@contextmanager
def live_hub_and_core(cfg_patch: dict | None = None):
    """Поднять реальные hub (start_in_thread) + NoahCore на живой локальной WebSocket-шине."""
    import noah.config as cfgmod
    import noah.hub as hubmod
    from noah.core import NoahCore

    cfg = cfgmod.load()
    cfg.setdefault("voice", {})["wake_enabled"] = False
    cfg.setdefault("screensense", {})["enabled"] = False
    cfg.setdefault("files", {})["index_enabled"] = False
    cfg.setdefault("profiles", {})["wizard_on_start"] = False
    cfg.setdefault("profiles", {})["ask_on_start"] = False
    cfg.setdefault("ui", {})["show_avatar"] = False
    if cfg_patch:
        for k, v in cfg_patch.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    cfgmod.save(cfg)

    hubmod._TOKEN = hubmod._load_or_create_token()
    port = free_port()
    stop_hub = hubmod.start_in_thread(port)
    time.sleep(0.35)

    core = NoahCore(port=port)
    core.start()
    deadline = time.time() + 10.0
    while time.time() < deadline:
        b = getattr(core, "_bus", None)
        if b is not None and b.connected:
            break
        time.sleep(0.05)
    try:
        yield port, hubmod, core
    finally:
        try:
            core.stop()
        except Exception:
            pass
        try:
            stop_hub()
        except Exception:
            pass


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    elapsed_ms: float = 0.0


@dataclass
class SwarmReporter:
    role_title: str
    pass_num: int
    results: list[CheckResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def check(self, name: str, fn) -> bool:
        t0 = time.monotonic()
        try:
            res = fn()
            dt = (time.monotonic() - t0) * 1000.0
            if isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], bool):
                ok, detail = res[0], str(res[1])
            elif isinstance(res, bool):
                ok, detail = res, "OK" if res else "False"
            else:
                ok, detail = True, str(res or "OK")
            self.results.append(CheckResult(name=name, ok=ok, detail=detail, elapsed_ms=dt))
            mark = "PASS" if ok else "FAIL"
            print(f"[{mark}] {name} ({dt:.0f} ms): {detail}", flush=True)
            return ok
        except Exception as exc:
            dt = (time.monotonic() - t0) * 1000.0
            detail = f"{type(exc).__name__}: {exc}"
            self.results.append(CheckResult(name=name, ok=False, detail=detail, elapsed_ms=dt))
            print(f"[FAIL] {name} ({dt:.0f} ms): {detail}", flush=True)
            return False

    def add_note(self, text: str) -> None:
        self.notes.append(text)
        print(f"[NOTE] {text}", flush=True)

    def write_report(self, filename: str) -> bool:
        passed = sum(1 for r in self.results if r.ok)
        failed = [r for r in self.results if not r.ok]
        lines = [
            f"### Прогон #{self.pass_num} — {self.role_title}",
            f"- Проверок: **{passed}/{len(self.results)}** пройдено, ошибок: **{len(failed)}**",
            "",
            "| Проверка | Статус | Время | Детали |",
            "|---|---|---:|---|",
        ]
        for r in self.results:
            st = "✅ PASS" if r.ok else "❌ FAIL"
            det = r.detail.replace("\n", " ").replace("|", "/")[:160]
            lines.append(f"| {r.name} | {st} | {r.elapsed_ms:.0f} ms | {det} |")
        if self.notes:
            lines.append("")
            lines.append("**Заметки роя:**")
            for n in self.notes:
                lines.append(f"- {n}")
        out_path = artifacts_dir() / filename
        out_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"\n=== ИТОГ Прогона #{self.pass_num}: {passed}/{len(self.results)} (ошибок {len(failed)}) ===", flush=True)
        return len(failed) == 0
