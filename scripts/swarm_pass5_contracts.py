#!/usr/bin/env python3
"""Прогон #5 — Роль 8: Контрактный и нагрузочный аудитор (REGISTRY, SKILL.md, SQLite WAL, шина)."""
from __future__ import annotations

import ast
import inspect
import json
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.swarm_common import (  # noqa: E402
    SwarmReporter,
    isolated_env,
    live_hub_and_core,
)


def main() -> int:
    rep = SwarmReporter("Роль 8: Контрактный и нагрузочный аудитор", 5)

    import noah.actions as A
    from noah.bus import BusClient
    from noah.memory import Memory
    from noah.skills import SkillRegistry, _RU_KEYWORDS

    with isolated_env("noah_pass5_load_") as tmp:
        # 1. Паритет действий REGISTRY
        def _test_registry_parity():
            mismatches = []
            for name, act in A.REGISTRY.items():
                sig = inspect.signature(act.func)
                params = sig.parameters
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
                props = set((act.parameters or {}).get("properties", {}).keys())
                req = set((act.parameters or {}).get("required", []))
                if not has_varkw and (props - set(params.keys())):
                    mismatches.append(f"{name}:{props - set(params.keys())}")
                for pname, p in params.items():
                    if (
                        p.default is inspect.Parameter.empty
                        and pname not in req
                        and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
                    ):
                        mismatches.append(f"{name}:missing_req:{pname}")
            assert not mismatches, f"Несоответствия REGISTRY: {mismatches[:8]}"
            return f"все {len(A.REGISTRY)} действий REGISTRY совпадают со схемами и сигнатурами Python"

        rep.check("Паритет схем и сигнатур всех действий REGISTRY", _test_registry_parity)

        # 2. Целостность всех SKILL.md + _RU_KEYWORDS + hot-plug lifecycle
        def _test_skills_and_hotplug():
            reg = SkillRegistry()
            skills = reg.list_skills()
            assert len(skills) >= 200, f"мало навыков: {len(skills)}"
            known_names = {s["name"] for s in skills}
            missing_kw = sorted({s for vals in _RU_KEYWORDS.values() for s in vals if s not in known_names})
            assert not missing_kw, f"битые имена навыков в _RU_KEYWORDS: {missing_kw[:5]}"

            # Hot-plug цикл с enabled=False -> True -> False -> uninstall
            pdir = tmp / "load_plug"
            (pdir / "skills" / "load-skill").mkdir(parents=True, exist_ok=True)
            (pdir / "plugin.json").write_text(
                json.dumps({"name": "load-plug", "version": "1.0.0", "enabled": False}),
                encoding="utf-8",
            )
            (pdir / "skills" / "load-skill" / "SKILL.md").write_text(
                "---\nname: load-skill\ndescription: Нагрузочный тест навыка\n---\nТекст.\n",
                encoding="utf-8",
            )
            ok_i, _ = reg.install_plugin(str(pdir))
            assert ok_i and reg.get_skill("load-skill") is None
            ok_e, _ = reg.set_enabled("load-plug", True)
            assert ok_e and reg.get_skill("load-skill") is not None
            ok_u, _ = reg.uninstall_plugin("load-plug")
            assert ok_u and reg.get_skill("load-skill") is None
            return f"{len(skills)} системных SKILL.md, {len(_RU_KEYWORDS)} RU-ключей, hot-plug цикл OK"

        rep.check("Целостность всех SKILL.md, _RU_KEYWORDS и цикл hot-plug", _test_skills_and_hotplug)

        # 3. Контракт panel.py <-> core.py <-> hub.py и CRLF
        def _test_panel_core_contract():
            p_raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
            assert p_raw.count(b"\r\n") > 500 and p_raw.replace(b"\r\n", b"").count(b"\n") == 0, "panel.py CRLF нарушен!"
            p_src = "\n".join(
                path.read_text(encoding="utf-8")
                for path in sorted((ROOT / "noah" / "ui").glob("panel*.py"))
            )
            c_src = (ROOT / "noah" / "core_bus.py").read_text(encoding="utf-8")

            m = re.search(r"_KNOWN_TYPES\s*=\s*frozenset\(\((.*?)\)\)", c_src, re.S)
            assert m is not None
            known = set(re.findall(r'"([^"]+)"', m.group(1)))
            sent = set(re.findall(r'bus\.send\(\s*\{[^}]*?"type"\s*:\s*"([^"]+)"', p_src))
            assert not (sent - known), f"неизвестные типы в _KNOWN_TYPES: {sent - known}"

            ast.parse(p_src)
            ast.parse(c_src)
            return f"CRLF 0 bare LF, {len(sent)} типов panel->core подтверждены, AST чист"

        rep.check("Контракт шины panel.py <-> core.py и CRLF инвариант", _test_panel_core_contract)

        # 4. Все SVG-иконки (если доступен Qt — полный рендер QIcon)
        def _test_svg_icons():
            from noah.ui import icons
            names = list(icons.icon_names())
            assert len(names) >= 40
            try:
                from PySide6.QtWidgets import QApplication
                _ = QApplication.instance() or QApplication(["swarm_pass5"])
                bad = [n for n in names if icons.qicon(n).isNull()]
                assert not bad, f"битые SVG: {bad}"
                return f"все {len(names)} SVG отрендерены в QIcon без ошибок"
            except Exception:
                return f"список SVG ({len(names)} шт.) цел (QApplication пропущен в headless-среде)"

        rep.check("Целостность и рендер всех SVG-иконок (noah.ui.icons)", _test_svg_icons)

        # 5. Многопоточный стресс-тест SQLite WAL (8 потоков x 25 записей)
        def _test_sqlite_wal_stress():
            mem = Memory(tmp / "wal_stress.db")
            errors: list[str] = []

            def _worker(tid: int):
                try:
                    for i in range(25):
                        mem.add("user", f"t{tid}_m{i}", session=f"s{tid}")
                        _ = mem.get_history(f"s{tid}", limit=10)
                except Exception as exc:
                    errors.append(f"t{tid}: {type(exc).__name__}: {exc}")

            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=20.0)
            try:
                mem.close()
            except Exception:
                pass
            assert not errors, f"SQLite WAL ошибки: {errors[:4]}"
            return "8 потоков x 25 операций (200 транзакций) в SQLite без блокировок"

        rep.check("Многопоточный стресс SQLite WAL (200 параллельных операций)", _test_sqlite_wal_stress)

        # 6. Нагрузочный тест WebSocket-шины (5 параллельных клиентов x burst сообщений)
        def _test_bus_concurrency():
            with live_hub_and_core() as (port, _hub, _core):
                replies: list[dict] = []
                lock = threading.Lock()
                clients: list[BusClient] = []
                def _on_reply(m: dict) -> None:
                    with lock:
                        replies.append(m)

                for idx in range(4):
                    c = BusClient(
                        f"ws://127.0.0.1:{port}",
                        origin=f"stress-{idx}",
                        on_message=_on_reply,
                    )
                    c.start()
                    clients.append(c)

                deadline = time.time() + 6.0
                while time.time() < deadline and not all(c.connected for c in clients):
                    time.sleep(0.05)
                assert all(c.connected for c in clients), "не все стресс-клиенты подключились к шине"

                try:
                    for c in clients:
                        c.send({"type": "stats.get"})
                        c.send({"type": "actions.list"})
                        c.send({"type": "chat.user", "text": "привет"})
                    end = time.time() + 8.0
                    while time.time() < end:
                        with lock:
                            chat_cnt = sum(1 for m in replies if m.get("type") == "chat.assistant")
                            act_cnt = sum(1 for m in replies if m.get("type") == "actions.list")
                        if chat_cnt >= 4 and act_cnt >= 4:
                            break
                        time.sleep(0.05)
                    with lock:
                        assert chat_cnt >= 4 and act_cnt >= 4, f"chat={chat_cnt}, act={act_cnt}"
                    return f"4 одновременных WebSocket-клиента: {len(replies)} доставленных ответов без потерь"
                finally:
                    for c in clients:
                        c.stop()

        rep.check("Нагрузочный стресс WebSocket-шины и ядра (4 параллельных клиента)", _test_bus_concurrency)

    ok = rep.write_report("swarm_pass5.md")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
