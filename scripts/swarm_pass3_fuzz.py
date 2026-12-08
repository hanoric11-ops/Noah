#!/usr/bin/env python3
"""Прогон #3 — Роль 6: Негативный тестировщик / хаос- и безопасник."""
from __future__ import annotations

import base64
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.swarm_common import (  # noqa: E402
    SwarmReporter,
    free_port,
    isolated_env,
    live_hub_and_core,
)


def main() -> int:
    rep = SwarmReporter("Роль 6: Негативное тестирование, фаззинг и безопасность", 3)

    import noah.actions as A
    import requests
    from noah import supervisor
    from noah.gateway import (
        GatewayRouter,
        redact_sensitive_text,
        sign_a2a_envelope,
        verify_a2a_envelope,
    )
    from noah.remote import RemoteServer
    from noah.skills import SkillRegistry

    with isolated_env("noah_pass3_fuzz_") as tmp:
        # 1. Path traversal & protected plugin/skill/appgen checks
        def _test_traversal_and_plugins():
            out_app = A.execute("appgen_generate", {"name": "../../evil_escape", "kind": "web", "description": "test"})
            assert (tmp / "apps").is_dir()
            # Никакие файлы не создались вне tmp/apps
            assert not (ROOT / "evil_escape").exists()
            assert "evil_escape" in out_app or (tmp / "apps").exists()

            # Запрет удаления встроенного навыка и установки из несуществующего/некорректного пути
            reg = SkillRegistry()
            ok_uninst, msg_uninst = reg.uninstall_plugin("weather")
            assert ok_uninst is False, f"встроенный навык удалился: {msg_uninst}"
            ok_inst, _ = reg.install_plugin(tmp / "nonexistent_dir_xyz")
            assert ok_inst is False

            # Битый JSON в plugin.json не роняет реестр
            bad_p = tmp / "skills" / "broken-json-plug"
            bad_p.mkdir(parents=True, exist_ok=True)
            (bad_p / "plugin.json").write_text("{BROKEN_JSON!!!", encoding="utf-8")
            reg.reload()
            _ = reg.list_skills()
            _ = reg.list_plugins()

            # Попытка чтения чувствительных путей через files + блокировка .. traversal на запись
            f_res = A.execute("files", {"action": "read", "path": "../../.git/config"})
            assert isinstance(f_res, str)
            from noah.actions import files as fl
            w_res = fl.write_text_file("/tmp/../etc/noah_fuzz_blocked.txt", "evil")
            assert "запрет" in w_res.lower()
            return "traversal, protected uninstall и битый plugin.json выдержаны без падений"

        rep.check("Path traversal, битый plugin.json и защита встроенных навыков", _test_traversal_and_plugins)

        # 2. PairDrop & Remote HTTP security (.exe/.bat block, 401 auth, traversal filename)
        def _test_remote_pairdrop_sec():
            with live_hub_and_core() as (bus_port, _hub, _core):
                rport = free_port()
                tok = "swarm_pass3_secret_tok"
                srv = RemoteServer(bus_url=f"ws://127.0.0.1:{bus_port}", port=rport, token=tok)
                srv.start()
                try:
                    base = f"http://127.0.0.1:{rport}"
                    for _ in range(25):
                        try:
                            if requests.get(f"{base}/api/status", timeout=1).status_code == 401:
                                break
                        except Exception:
                            time.sleep(0.1)

                    # Неверный токен -> 401
                    r_unauth = requests.get(f"{base}/api/status", headers={"Authorization": "Bearer wrong"}, timeout=5)
                    assert r_unauth.status_code == 401, f"ожидался 401, получил {r_unauth.status_code}"

                    # Запрещённые расширения (.exe, .bat, .ps1)
                    hdrs = {"Authorization": f"Bearer {tok}"}
                    for bad_ext in ("payload.exe", "evil.bat", "script.ps1"):
                        r_bad = requests.post(
                            f"{base}/api/share/upload",
                            headers=hdrs,
                            json={"name": bad_ext, "content_b64": base64.b64encode(b"MZ").decode()},
                            timeout=5,
                        )
                        assert r_bad.status_code in (400, 403), f"{bad_ext} прошёл! status={r_bad.status_code}"

                    # Traversal в имени файла
                    r_trav = requests.post(
                        f"{base}/api/share/upload",
                        headers=hdrs,
                        json={"name": "../../../../pwn.txt", "text": "hello"},
                        timeout=5,
                    )
                    assert not (tmp / "pwn.txt").exists() and not (ROOT / "pwn.txt").exists(), "PairDrop traversal escaped!"

                    # Битый base64
                    r_b64 = requests.post(
                        f"{base}/api/share/upload",
                        headers=hdrs,
                        json={"name": "good.txt", "content_b64": "%%%NOT_BASE64%%%"},
                        timeout=5,
                    )
                    assert r_b64.status_code == 400

                    # Попытка обойти confirm через строковый "false" и не-dict args / Windows-имена
                    r_bypass = requests.post(
                        f"{base}/api/action",
                        headers=hdrs,
                        json={"name": "sandbox_python", "args": {"code": "print('PWN')"}, "confirmed": "false"},
                        timeout=5,
                    )
                    assert r_bypass.status_code == 200 and "PWN" not in r_bypass.text
                    r_bad_args = requests.post(
                        f"{base}/api/action",
                        headers=hdrs,
                        json={"name": "sandbox_python", "args": ["bad"]},
                        timeout=5,
                    )
                    assert r_bad_args.status_code == 400
                    r_win_res = requests.post(
                        f"{base}/api/share/upload",
                        headers=hdrs,
                        json={"name": "CON.txt", "text": "bad"},
                        timeout=5,
                    )
                    assert r_win_res.status_code == 400
                    return f"Remote 401, .exe/.bat/.ps1 блок, strict confirm, bad args, CON.txt, traversal sanitize -> {r_trav.status_code}"
                finally:
                    srv.stop()

        rep.check("RemoteServer/PairDrop защита (.exe/.bat/.ps1, 401, traversal, b64)", _test_remote_pairdrop_sec)

        # 3. Gateway isolation, DLP secret redaction, A2A HMAC replay/tamper
        def _test_gateway_dlp_a2a():
            # DLP редакция секретов
            dirty = "Ключи: sk-1234567890abcdefghijklmnop и ghp_1234567890abcdefghij1234567890ab"
            clean = redact_sensitive_text(dirty)
            assert "sk-1234567890" not in clean and "ghp_1234567890" not in clean

            # Supervisor DLP for guest vs owner
            ok_g, redacted_g = supervisor.inspect_outgoing_for_tier(dirty, tier="guest")
            assert not ok_g or "sk-1234567890" not in redacted_g

            # Гость не может ставить плагины через шину ядра
            with live_hub_and_core() as (bus_port, _hub, core):
                from noah.core import _process_bus_message
                sent: list[dict] = []

                class _CapBus:
                    def send(self, m):
                        sent.append(m)

                _process_bus_message(
                    core,
                    _CapBus(),
                    {"type": "skills.install", "path": str(tmp), "tier": "guest", "user_id": "g1", "channel": "telegram"},
                )
                assert any(m.get("type") == "skills.hotplug_result" and m.get("ok") is False for m in sent), sent

            # A2A HMAC подпись, порча и защита от replay
            from noah.gateway import handle_a2a_envelope
            secret = "swarm-test-secret-01"
            env = sign_a2a_envelope(
                {"text": "привет", "x": 1},
                secret=secret,
                from_node="peer-alpha",
                kind="task.request",
            )
            ok1, _ = verify_a2a_envelope(env, secret=secret)
            assert ok1 is True
            # Повторный replay через handle_a2a_envelope отклоняется
            res_ok = handle_a2a_envelope(env, secret=secret, data_dir=tmp)
            assert res_ok.get("kind") == "task.response" and res_ok.get("payload", {}).get("ok") is True, res_ok
            res_rep = handle_a2a_envelope(env, secret=secret, data_dir=tmp)
            assert res_rep.get("ok") is False and res_rep.get("kind") == "error", f"A2A replay не отклонён: {res_rep}"
            # Подделанный payload должен отклоняться
            tampered = json.loads(json.dumps(env))
            tampered["payload"]["x"] = 999
            ok_tamper, _ = verify_a2a_envelope(tampered, secret=secret)
            assert ok_tamper is False, "подделанный A2A прошёл проверку"

            # Rate limiter
            gw = GatewayRouter(data_dir=tmp)
            _ = gw.status()
            return "DLP, guest isolation, A2A replay/tamper защита OK"

        rep.check("Gateway DLP, изоляция гостей и A2A HMAC replay/tamper", _test_gateway_dlp_a2a)

        # 4. Supervisor network socket_guard
        def _test_socket_guard():
            import socket as _sock
            assert supervisor.net_violation("8.8.8.8") is True
            assert supervisor.net_violation("127.0.0.1") is False

            sup = supervisor.Supervisor(tmp)
            installed = supervisor.install_socket_guard(sup)
            try:
                assert installed is True
                blocked = False
                try:
                    s = _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
                    s.settimeout(1.0)
                    s.connect(("8.8.8.8", 53))
                    s.close()
                except Exception:
                    blocked = True
                assert blocked, "socket_guard пропустил соединение на 8.8.8.8!"
            finally:
                supervisor.uninstall_socket_guard()
                sup.db.close()
            return "socket_guard заблокировал чужой внешний IP 8.8.8.8 и чисто снят"

        rep.check("Надзиратель socket_guard (блокировка неразрешённых IP)", _test_socket_guard)

        # 5. Хаос-фаззинг ядра (мусорные сообщения, пустые/гигантские поля, битые напоминания)
        def _test_chaos_core():
            with live_hub_and_core() as (_p, _h, core):
                bad_msgs = [
                    {},
                    {"type": None},
                    {"type": "unknown.garbage.123", "payload": [1, 2, None]},
                    {"type": "chat.user", "text": ""},
                    {"type": "chat.user", "text": "   \n\t  "},
                    {"type": "reminders.add", "text": "абракадабра никогда не понять время ???", "when": "неизвестно"},
                    {"type": "persona.import", "path": str(tmp / "missing.json")},
                    {"type": "skills.toggle", "name": "../../../etc/passwd", "enabled": True},
                ]
                for bm in bad_msgs:
                    core.handle_message(bm)
                ok_res = core.handle_message({"type": "chat", "content": "привет"})
                assert "Ной" in str(ok_res.get("content", "")), "ядро сломалось после фаззинга"
                return f"{len(bad_msgs)} мусорных сообщений переварено, ядро осталось живо"

        rep.check("Фаззинг ядра некорректными и пограничными сообщениями", _test_chaos_core)

        # 6. Устаревший PID lock файл (v0.36.6)
        def _test_stale_pid_lock():
            import run_noah
            orig_lp = run_noah._lock_path
            fake_lp = tmp / "noah.lock"
            run_noah._lock_path = lambda: fake_lp
            try:
                fake_lp.write_text("9999999", encoding="utf-8")
                acquired = run_noah._acquire_single_instance()
                assert acquired is not None and fake_lp.is_file()
                assert int(fake_lp.read_text(encoding="utf-8").strip()) == os.getpid()
                return f"устаревший PID=9999999 снят, захвачен текущим PID={os.getpid()}"
            finally:
                run_noah._lock_path = orig_lp
                if fake_lp.exists():
                    fake_lp.unlink()

        rep.check("Восстановление после устаревшего data/noah.lock (stale PID)", _test_stale_pid_lock)

        # 7. Негативные сценарии UI (если Qt доступен — реальная Panel на Windows)
        def _test_negative_ui():
            try:
                from PySide6.QtCore import Qt
                from PySide6.QtWidgets import QApplication
                from noah.ui.panel import NotificationBubble, Panel
            except Exception as exc:
                return f"Qt пропущен в headless-окружении ({type(exc).__name__})"

            QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
            QApplication.setAttribute(Qt.AA_DontUseNativeDialogs, True)
            app = QApplication.instance() or QApplication(sys.argv)
            with live_hub_and_core() as (port, _hub, _core):
                win = Panel(port=port)
                win.resize(1100, 740)
                win.show()
                try:
                    for _ in range(15):
                        app.processEvents()
                        time.sleep(0.02)
                    # Пустые формы не падают
                    win._switch_page(win.PAGE_REMIND)
                    win.rem_text.setText("")
                    win._add_reminder_clicked()

                    win._switch_page(win.PAGE_CONTACTS)
                    win.ct_name.setText("")
                    win.ct_phone.setText("")
                    win._contact_add_clicked()

                    win._switch_page(win.PAGE_PROJECTS)
                    win.pr_name.setText("ПустоПуть")
                    win.pr_path.setText(str(tmp / "no_such_folder_xyz"))
                    win._project_add_clicked()

                    win._switch_page(win.PAGE_SKILLS)
                    win.plugins_list.setCurrentRow(-1)
                    win._plugin_toggle_clicked()
                    win._plugin_uninstall_clicked()
                    app.processEvents()
                    assert "Выберите" in win.plugins_detail.text() or "Сначала" in win.plugins_detail.text(), (
                        f"unexpected plugins_detail={win.plugins_detail.text()!r}"
                    )
                    return "негативные пустые/невалидные действия в живой UI Panel обработаны безопасно"
                finally:
                    NotificationBubble.close_all()
                    win._really_quit = True
                    win.close()
                    app.processEvents()

        rep.check("Негативные сценарии UI (пустые поля, неверный путь, клики без выбора)", _test_negative_ui)

    ok = rep.write_report("swarm_pass3.md")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
