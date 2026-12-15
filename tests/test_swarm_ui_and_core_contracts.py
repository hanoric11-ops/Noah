"""Регрессионные тесты контрактов UI/ядра/плагинов (после аудита роя из 8 ролей)."""
from __future__ import annotations

import ast
import json
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.core import _process_bus_message  # noqa: E402
from noah.skills import SkillRegistry  # noqa: E402


def test_plugin_manifest_disabled_can_be_enabled_and_toggled(tmp_path):
    skills_root = tmp_path / "skills"
    pdir = skills_root / "opt-pack"
    (pdir / "skills" / "opt-skill").mkdir(parents=True, exist_ok=True)
    (pdir / "plugin.json").write_text(
        json.dumps({
            "name": "opt-pack",
            "version": "1.0.0",
            "description": "Выключенный по умолчанию плагин",
            "enabled": False,
        }),
        encoding="utf-8",
    )
    (pdir / "skills" / "opt-skill" / "SKILL.md").write_text(
        "---\nname: opt-skill\ndescription: Скрытый навык\n---\nИнструкция.\n",
        encoding="utf-8",
    )

    reg = SkillRegistry(skills_dir=skills_root)
    plugins = reg.list_plugins()
    assert len(plugins) == 1
    assert plugins[0]["name"] == "opt-pack"
    assert plugins[0]["enabled"] is False
    assert reg.list_skills() == []

    # Включение поверх "enabled": false в plugin.json
    ok, _ = reg.set_enabled("opt-pack", True)
    assert ok is True
    assert reg.list_plugins()[0]["enabled"] is True
    assert [s["name"] for s in reg.list_skills()] == ["opt-skill"]

    # Повторное отключение
    ok2, _ = reg.set_enabled("opt-pack", False)
    assert ok2 is True
    assert reg.list_plugins()[0]["enabled"] is False
    assert reg.list_skills() == []


def test_close_reminder_phrase_emits_notify_close_all(tmp_path, monkeypatch):
    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core

    core, bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    res = core.handle_message({"type": "chat", "content": "закрой это напоминание"})
    assert "Закрыл уведомление" in str(res.get("content", ""))
    assert any(m.get("type") == "notify.close_all" for m in bus.sent)
    core.stop()


def test_confirm_request_protocol_with_live_ui_and_headless(tmp_path, monkeypatch):
    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core

    core, bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    core._confirm_timeout_s = 3.0

    executed_calls: list[tuple[str, dict]] = []

    def _fake_exec(name: str, args: dict) -> str:
        executed_calls.append((name, dict(args)))
        return f"executed:{name}"

    core._action_execute = _fake_exec
    core._tools_schema = [{"type": "function", "function": {"name": "sandbox_python", "parameters": {}}}]

    calls_n = [0]

    def _fake_chat(messages, tools=None, role="main", on_delta=None, **kw):
        calls_n[0] += 1
        if calls_n[0] % 2 == 1:
            return ("", [{"id": f"tc_{calls_n[0]}", "name": "sandbox_python", "args": {"code": "print(1)"}}])
        return ("Готово.", [])

    core._router.chat = _fake_chat

    # 1. Без живого UI (_ui_bus_seen=False) confirm-действие не висит и не выполняется молча
    ans_headless = core._do_chat([{"role": "user", "content": "выполни"}])
    assert not executed_calls
    assert "Готово" in str(ans_headless.get("content", ""))

    # 2. С живым UI (_ui_bus_seen=True) отправляется action.confirm_request -> ответ approved=True исполняет
    _process_bus_message(core, bus, {"type": "stats.get", "origin": "ui"})
    assert core._ui_bus_seen is True

    bus.sent.clear()
    seen_req = []

    def _responder():
        deadline = time.time() + 2.5
        while time.time() < deadline:
            reqs = [m for m in list(bus.sent) if m.get("type") == "action.confirm_request"]
            if reqs:
                seen_req.append(reqs[-1])
                core._on_bus_early({
                    "type": "action.confirm_response",
                    "id": reqs[-1]["id"],
                    "approved": True,
                })
                return
            time.sleep(0.02)

    t = threading.Thread(target=_responder, daemon=True)
    t.start()
    ans_ui = core._do_chat([{"role": "user", "content": "выполни с подтверждением"}])
    t.join(timeout=3.0)

    assert len(seen_req) == 1
    assert executed_calls == [("sandbox_python", {"code": "print(1)"})]
    assert "Готово" in str(ans_ui.get("content", ""))
    core.stop()


def test_panel_bus_contract_and_crlf_and_plugin_widgets():
    panel_path = ROOT / "noah" / "ui" / "panel.py"
    raw = panel_path.read_bytes()
    assert raw.count(b"\r\n") > 5000
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0

    panel_src = raw.decode("utf-8")
    for mixin in ("panel_window_mixin.py", "panel_accounts_mixin.py", "panel_files_mixin.py",
                  "panel_support_mixin.py", "panel_knowledge_mixin.py", "panel_avatar_mixin.py"):
        panel_src += "\n" + (ROOT / "noah" / "ui" / mixin).read_text(encoding="utf-8")
    core_src = (ROOT / "noah" / "core.py").read_text(encoding="utf-8")
    bus_src = (ROOT / "noah" / "core_bus.py").read_text(encoding="utf-8")
    handler_src = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / "noah" / "core_handlers").glob("*.py"))
    )
    hub_src = (ROOT / "noah" / "hub.py").read_text(encoding="utf-8")
    core_runtime_src = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / "noah").glob("core_*.py"))
    )

    m = re.search(r"_KNOWN_TYPES\s*=\s*frozenset\(\((.*?)\)\)", bus_src, re.S)
    assert m is not None
    known = set(re.findall(r'"([^"]+)"', m.group(1)))
    sent_types = set(re.findall(r'bus\.send\(\s*\{[^}]*?"type"\s*:\s*"([^"]+)"', panel_src))
    assert not (sent_types - known), f"Missing in core._KNOWN_TYPES: {sent_types - known}"

    on_bus_types = set(re.findall(r'mtype\s*==\s*"([^"]+)"', panel_src))
    for grp in re.findall(r'mtype\s+in\s*\(([^)]+)\)', panel_src):
        on_bus_types.update(re.findall(r'"([^"]+)"', grp))
    emitted = set(re.findall(
        r'"type"\s*:\s*"([^"]+)"',
        core_src + "\n" + core_runtime_src + "\n" + bus_src + "\n" + handler_src + "\n" + hub_src,
    ))
    assert not (on_bus_types - emitted), f"Unemitted _on_bus types: {on_bus_types - emitted}"

    tree = ast.parse(panel_src)
    panel_classes = [n for n in tree.body if isinstance(n, ast.ClassDef)
                     and (n.name == "Panel" or n.name.endswith("Mixin"))]
    panel_methods = {n.name for cls in panel_classes for n in cls.body
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for required_method in (
        "_fill_plugins",
        "_on_plugin_clicked",
        "_plugin_toggle_clicked",
        "_plugin_install_clicked",
        "_plugin_uninstall_clicked",
    ):
        assert required_method in panel_methods
    assert "self._home_tiles" in panel_src
    assert "self.plugins_list" in panel_src


def test_personas_follows_dynamic_data_dir_and_a2a_blocks_replay(tmp_path, monkeypatch):
    from noah import paths as pmod
    from noah import personas
    from noah.gateway import handle_a2a_envelope, sign_a2a_envelope

    d1 = tmp_path / "pdir1"
    d2 = tmp_path / "pdir2"
    pmod.set_data_dir_override(str(d1))
    monkeypatch.setenv("NOAH_DATA_DIR", str(d1))
    card = tmp_path / "c.json"
    card.write_text(json.dumps({"spec": "chara_card_v2", "data": {"name": "ИзолПерсона"}}), encoding="utf-8")
    res = personas.import_card(card)
    assert personas.set_active(res["slug"]) is True
    assert (d1 / "personas" / "_state.json").is_file()

    # Переключаем NOAH_DATA_DIR -> personas переходит на d2 и не протекает из d1
    pmod.set_data_dir_override(str(d2))
    monkeypatch.setenv("NOAH_DATA_DIR", str(d2))
    assert personas.active_slug() == ""
    assert personas.list_personas() == []

    # Анти-replay в handle_a2a_envelope (повторный nonce отвергается)
    sec = "swarm-a2a-replay-sec"
    env = sign_a2a_envelope({"text": "ping"}, secret=sec, from_node="n1", kind="task.request")
    first = handle_a2a_envelope(env, secret=sec, data_dir=d2)
    second = handle_a2a_envelope(env, secret=sec, data_dir=d2)
    assert first.get("kind") == "task.response" and first["payload"]["ok"] is True
    assert second.get("ok") is False and second.get("kind") == "error"

