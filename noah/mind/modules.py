"""Модули по запросу Ной (v0.29.0 «Разум Ouroboros»).

Адаптация «навыков» razzant/ouroboros (MIT): отдельные модули, которые
Ной запускает ПО ПРОСЬБЕ хозяина. Два вида:
  • встроенные (в коде, безопасные): диагностика голоса, здоровье системы;
  • пользовательские: манифест data/mind/modules/<имя>.json → команда.

Безопасность (порядок Ной):
  • запуск без shell (списком аргументов) — никаких «cmd /c»;
  • пути в команде разрешены только внутри проекта и папки модулей;
  • тайм-аут на каждый запуск; запуск в фоновом потоке — чат не виснет;
  • результат пишется в летопись памяти и в журнал.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    from noah.journal import log as _jlog
except Exception:                       # pragma: no cover
    def _jlog(*a, **k):
        pass


def _tail(text: str, lines: int = 34) -> str:
    rows = [ln for ln in str(text or "").splitlines() if ln.strip()]
    return "\n".join(rows[-lines:]) if rows else "(пустой вывод)"


class ModuleRegistry:
    """Реестр модулей Ной: встроенные + пользовательские манифесты."""

    def __init__(self, mind_dir: str | Path, base_dir: str | Path,
                 modules_dir: str | Path | None = None, store=None):
        self.dir = Path(mind_dir)
        self.base_dir = Path(base_dir)
        self.modules_dir = (Path(modules_dir) if modules_dir
                            else self.dir / "modules")
        self.modules_dir.mkdir(parents=True, exist_ok=True)
        self.store = store                  # KnowledgeStore для летописи
        self._last: dict | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------- встроенные
    def _builtin(self) -> list[dict]:
        return [
            {
                "name": "diag_voice",
                "title": "Диагностика голоса",
                "phrases": ["диагностика голоса", "проверка голоса",
                            "проверь голос и уши"],
                "description": ("Полная проверка тракта «уши → мозг → рот» "
                                "(check_voice.py, без микрофона)."),
                "kind": "команда",
                "confirm": False,
                "timeout_s": 300,
                "command": [sys.executable, "check_voice.py", "--no-mic"],
            },
            {
                "name": "system_health",
                "title": "Здоровье системы",
                "phrases": ["здоровье системы", "как компьютер",
                            "состояние системы"],
                "description": ("Сводка: система, процессор, память, диск, "
                                "свободное место — всё локально."),
                "kind": "встроенный",
                "confirm": False,
                "timeout_s": 10,
            },
        ]

    # ------------------------------------------------------------- манифесты
    def _load_user_manifest(self, path: Path) -> dict:
        data = json.loads(path.read_text(encoding="utf-8"))
        name = str(data.get("name") or path.stem).strip()[:40]
        if not name:
            raise ValueError("нет имени модуля")
        phrases = [str(p).strip().lower()[:60]
                   for p in (data.get("phrases") or []) if str(p).strip()][:8]
        cmd = [str(a) for a in (data.get("command") or [])]
        if not cmd:
            raise ValueError("нет command")
        if cmd[0].lower() in ("python", "python3", "py"):
            cmd[0] = sys.executable
        allowed_roots = (self.base_dir.resolve(), self.modules_dir.resolve())
        for a in cmd[1:]:
            looks_path = bool(re.match(r"^[A-Za-z]:[\\/]?", a) or a.startswith("/"))
            if looks_path:
                p = Path(a).resolve()
                if not any(str(p).startswith(str(r)) for r in allowed_roots):
                    raise ValueError(f"путь вне проекта запрещён: {a}")
        timeout = int(data.get("timeout_s", 120))
        timeout = max(5, min(600, timeout))
        return {
            "name": name,
            "title": str(data.get("title") or name)[:80],
            "phrases": phrases,
            "description": str(data.get("description") or "")[:200],
            "kind": "манифест",
            "confirm": bool(data.get("confirm", False)),
            "timeout_s": timeout,
            "command": cmd,
        }

    def list_modules(self) -> list[dict]:
        out = self._builtin()
        for f in sorted(self.modules_dir.glob("*.json")):
            try:
                out.append(self._load_user_manifest(f))
            except Exception as exc:
                out.append({"name": f.stem, "title": "❌ сломанный манифест",
                            "description": f"{type(exc).__name__}: {exc}",
                            "kind": "ошибка", "phrases": [], "confirm": True,
                            "timeout_s": 0, "command": []})
        return out

    def find(self, name_or_phrase: str) -> dict | None:
        key = str(name_or_phrase or "").strip().lower()
        if not key:
            return None
        mods = self.list_modules()
        for m in mods:
            if m["name"].lower() == key or str(m.get("title", "")).lower() == key:
                return m
        for m in mods:
            if key in [p.lower() for p in m.get("phrases", [])]:
                return m
        for m in mods:
            if key in m["name"].lower() or key in str(m.get("title", "")).lower():
                return m
        return None

    def find_by_phrase(self, text: str) -> dict | None:
        low = str(text or "").lower().strip()
        for m in self.list_modules():
            for p in m.get("phrases", []):
                if p and (low == p or low.startswith(p) or f" {p}" in f" {low}"):
                    return m
        return None

    # ------------------------------------------------------------- запуск
    def run(self, name: str, confirmed: bool = False) -> dict:
        """Синхронный запуск (обычно из фонового потока run_async)."""
        mod = self.find(name)
        if mod is None or mod.get("kind") == "ошибка":
            return {"status": "error",
                    "message": f"Модуль «{name}» не найден или сломан"}
        if mod.get("confirm") and not confirmed:
            return {"status": "need_confirm",
                    "message": (f"Модуль «{mod['title']}» требует подтверждения: "
                                "скажите «подтверждаю, запусти модуль "
                                f"{mod['name']}».")}
        started = time.time()
        try:
            if mod.get("kind") == "встроенный":
                text = self._run_builtin(mod)
                ok = True
                err = ""
            else:
                proc = subprocess.run(
                    mod["command"], cwd=str(self.base_dir),
                    timeout=int(mod.get("timeout_s", 120)),
                    capture_output=True, text=True, errors="ignore")
                ok = proc.returncode == 0
                err = (proc.stderr or "")[-500:]
                text = _tail((proc.stdout or "") + ("\n" + err if err else ""))
        except subprocess.TimeoutExpired:
            ok, text, err = False, "", "превышен тайм-аут"
        except Exception as exc:
            ok, text, err = False, "", f"{type(exc).__name__}: {exc}"
        took = round(time.time() - started, 1)
        result = {
            "status": "ok" if ok else "error",
            "module": mod["name"],
            "title": mod["title"],
            "took_s": took,
            "text": text[:3500],
            "error": err,
        }
        with self._lock:
            self._last = result
        _jlog("разум", "module_run",
              detail=f"{mod['name']}: {'ok' if ok else 'ошибка'} за {took} с")
        if self.store is not None:
            try:
                self.store.add_reflection(
                    "модуль", f"Модуль «{mod['title']}» ({'готов' if ok else 'ошибка'})",
                    text[:1500])
            except Exception:
                pass
        return result

    def _run_builtin(self, mod: dict) -> str:
        if mod["name"] == "system_health":
            lines = [
                f"Система: {platform.platform()}",
                f"Python: {platform.python_version()}",
                f"Логических ядер: {os.cpu_count() or 0}",
            ]
            try:
                import psutil  # необязателен
                vm = psutil.virtual_memory()
                lines.append(f"Память: занято {vm.percent}% "
                             f"({round(vm.used / 2**30, 1)} из "
                             f"{round(vm.total / 2**30, 1)} ГБ)")
            except Exception:
                lines.append("Память: psutil не установлен — пропустил")
            try:
                du = shutil.disk_usage(str(self.base_dir))
                lines.append(f"Диск: свободно {round(du.free / 2**30, 1)} ГБ "
                             f"из {round(du.total / 2**30, 1)} ГБ")
            except Exception:
                pass
            return _tail("\n".join(lines), 12)
        raise ValueError(f"встроенный модуль неизвестен: {mod['name']}")

    def run_async(self, name: str, confirmed: bool = False) -> dict:
        """Запуск в фоне: сразу ответ, результат придёт в летопись памяти."""
        mod = self.find(name)
        if mod is None:
            return {"status": "error", "message": f"Модуль «{name}» не найден."}
        if mod.get("confirm") and not confirmed:
            return {"status": "need_confirm",
                    "message": (f"Модуль «{mod['title']}» требует подтверждения: "
                                "скажите «подтверждаю, запусти модуль "
                                f"{mod['name']}».")}
        with self._lock:
            self._last = {"status": "работает", "module": mod["name"],
                          "title": mod["title"], "text": "", "ts": time.time()}
        threading.Thread(target=self.run, daemon=True,
                         args=(mod["name"], True),
                         name=f"noah-module-{mod['name']}").start()
        return {"status": "started",
                "message": (f"Запускаю «{mod['title']}» — это до пары минут. "
                            "Потом скажите «результат модуля».")}

    def last_result(self) -> str:
        with self._lock:
            res = self._last
        if not res:
            return "Модули пока не запускались. Скажите «запусти модуль …»."
        if res.get("status") == "работает":
            return f"Модуль «{res.get('title')}» ещё работает — попросите чуть позже."
        head = (f"Модуль «{res.get('title')}»: "
                f"{'готов' if res.get('status') == 'ok' else 'ошибка'} "
                f"за {res.get('took_s', '?')} с.")
        body = str(res.get("text") or res.get("error") or "").strip()
        return head + ("\n" + body[:1200] if body else "")
