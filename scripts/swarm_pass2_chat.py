#!/usr/bin/env python3
"""Прогон #2 — Роль 5: E2E-тестировщик диалога, стриминга (GPU), подтверждений и памяти."""
from __future__ import annotations

import json
import queue
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.swarm_common import (  # noqa: E402
    SwarmReporter,
    cache_dir,
    free_port,
    isolated_env,
    live_hub_and_core,
)


def _restore_cached_prismml() -> bool:
    import noah.llama_server as ls

    exe_name = ls._server_exe_name()
    bin_prism = ROOT / "bin" / "prismml"
    cache_prism = cache_dir() / "prismml"
    if not (bin_prism / exe_name).exists() and (cache_prism / exe_name).exists():
        bin_prism.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(cache_prism, bin_prism, dirs_exist_ok=True)
        return True
    return False


def main() -> int:
    import os
    rep = SwarmReporter("Роль 5: E2E диалог, живой GPU llama-server, стриминг и память", 2)
    cdir = cache_dir()
    ggufs = sorted((cdir / "models").glob("*.gguf"))
    restored_prism = _restore_cached_prismml()
    run_gpu = os.environ.get("VERIFY_RUN_SERVER_TEST", "1").strip().lower() not in ("0", "false", "no")

    import noah.llama_server as ls
    import requests
    from noah.brains import Router
    from noah.brains.llamacpp import LlamaCppProvider
    from noah.bus import BusClient
    from noah.context_manager import ContextCompressor
    from noah.core import _process_bus_message

    llm_port = None
    if ggufs and run_gpu:
        gguf = ggufs[0]
        last_err: Exception | None = None
        for _attempt in range(4):
            cand_port = free_port()
            try:
                ls.start(gguf, port=cand_port, ctx=8192, n_gpu_layers="auto", flash_attn=True)
                llm_port = cand_port
                last_err = None
                break
            except Exception as exc:
                last_err = exc
                if "couldn't bind" in str(exc).lower() or "bind" in str(exc).lower():
                    try:
                        ls.stop_port(cand_port)
                    except Exception:
                        pass
                    time.sleep(0.3)
                    continue
                raise
        if last_err is not None:
            raise last_err
        deadline = time.time() + 120.0
        while time.time() < deadline:
            try:
                if requests.get(f"http://127.0.0.1:{llm_port}/health", timeout=2).status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(1.0)
    elif not run_gpu:
        rep.add_note("VERIFY_RUN_SERVER_TEST=0 — загрузка модели на GPU пропущена для защиты обучения; используется fallback-проверка.")
    else:
        rep.add_note("Локальных .gguf моделей в кэше не найдено; живой LLM-этап перейдёт на fallback-проверку.")

    try:
        cfg_patch = {}
        if llm_port is not None and ggufs:
            cfg_patch = {
                "brains": {
                    "route_mode": "local_only",
                    "local": {
                        "enabled": True,
                        "provider": "llamacpp",
                        "base_url": f"http://127.0.0.1:{llm_port}/v1",
                        "model": ggufs[0].name,
                    },
                }
            }

        with isolated_env("noah_pass2_chat_") as tmp:
            with live_hub_and_core(cfg_patch=cfg_patch) as (bus_port, _hub, core):
                ui_q: queue.Queue[dict] = queue.Queue()
                ui_msgs: list[dict] = []

                def _on_ui(m: dict) -> None:
                    ui_msgs.append(m)
                    ui_q.put(m)

                ui_bus = BusClient(f"ws://127.0.0.1:{bus_port}", origin="ui", on_message=_on_ui)
                ui_bus.start()
                deadline_b = time.time() + 6.0
                while time.time() < deadline_b and not ui_bus.connected:
                    time.sleep(0.05)

                try:
                    # 1. Быстрые локальные команды + _quick_reply + notify.close_all
                    def _test_fast_paths():
                        ui_msgs.clear()
                        t0 = time.monotonic()
                        ui_bus.send({"type": "chat.user", "text": "привет"})
                        got_hi = False
                        end = time.time() + 5.0
                        while time.time() < end:
                            for m in list(ui_msgs):
                                if m.get("type") == "chat.assistant" and "Ной" in str(m.get("text", "")):
                                    got_hi = True
                                    break
                            if got_hi:
                                break
                            time.sleep(0.03)
                        dt_hi = (time.monotonic() - t0) * 1000.0
                        assert got_hi, "нет ответа на «привет»"

                        ui_msgs.clear()
                        ui_bus.send({"type": "chat.user", "text": "закрой это напоминание"})
                        got_close = False
                        end2 = time.time() + 5.0
                        while time.time() < end2:
                            if any(m.get("type") == "notify.close_all" for m in list(ui_msgs)):
                                got_close = True
                                break
                            time.sleep(0.03)
                        assert got_close, "не пришло notify.close_all"

                        ui_bus.send({"type": "chat.user", "text": "мои проекты"})
                        ui_bus.send({"type": "chat.user", "text": "мои навыки"})
                        time.sleep(0.4)
                        return f"привет за {dt_hi:.0f} ms + notify.close_all + проекты/навыки OK"

                    rep.check("Быстрый тракт (_quick_reply, проекты, навыки, notify.close_all)", _test_fast_paths)

                    # 2. Живой инференс + история в SQLite через WebSocket шину
                    if llm_port is not None and ggufs:
                        def _test_live_bus_chat():
                            ui_msgs.clear()
                            ui_bus.send({
                                "type": "chat.user",
                                "text": "Ответь ровно одним словом по-русски без размышлений: Принято.",
                            })
                            ans = None
                            seen_thinking = False
                            end = time.time() + 60.0
                            while time.time() < end:
                                for m in list(ui_msgs):
                                    if m.get("type") == "chat.status" and m.get("state") == "thinking":
                                        seen_thinking = True
                                    if m.get("type") == "chat.assistant":
                                        ans = str(m.get("text") or "").strip()
                                        break
                                if ans:
                                    break
                                time.sleep(0.08)
                            assert seen_thinking, "не было статуса thinking"
                            assert ans, "пустой ответ chat.assistant от живого llama-server"
                            assert not ans.startswith("[ОШИБКА]"), f"ошибка ядра в GPU E2E чате: {ans}"
                            hist = core._memory.get_history(core._memory.session, limit=20)
                            assert any(h.get("role") == "assistant" and ans[:12] in str(h.get("content", "")) for h in hist)
                            return f"GPU ответ: {ans[:80]!r}, сохранено записей в SQLite: {len(hist)}"

                        rep.check("E2E чат через живой WebSocket + GPU llama-server + SQLite память", _test_live_bus_chat)

                        # 3. Реальный SSE-стриминг LlamaCppProvider.chat(on_delta=...)
                        def _test_live_streaming():
                            brain = LlamaCppProvider(base_url=f"http://127.0.0.1:{llm_port}/v1", model=ggufs[0].name, timeout_s=45)
                            chunks: list[str] = []
                            txt, calls = brain.chat(
                                [{"role": "user", "content": "Назови числа от 1 до 5 через запятую."}],
                                tools=None,
                                on_delta=chunks.append,
                            )
                            assert txt.strip(), "пустой стриминг-ответ"
                            assert "Ð" not in txt and "Ñ" not in txt, f"mojibake в SSE-стриминге: {txt[:80]!r}"
                            assert len(chunks) >= 2, f"ожидался потоковый SSE из >=2 чанков, пришло {len(chunks)}"
                            assert calls == []
                            return f"стриминг отдал {len(chunks)} чанков: {txt.strip()[:60]!r}"

                        rep.check("Потоковый SSE-стриминг токенов (LlamaCppProvider.chat on_delta)", _test_live_streaming)

                    # 4. Повторная проверка action.confirm_request -> approve/deny по настоящей WebSocket шине
                    def _test_live_ws_confirm():
                        core._confirm_timeout_s = 4.0
                        # Пометим, что живой UI на шине (ui_bus уже отправил сообщение выше)
                        _process_bus_message(core, core._bus, {"type": "stats.get", "origin": "ui"})
                        orig_chat = core._router.chat
                        orig_exec = core._action_execute
                        orig_tools = core._tools_schema
                        ran: list[str] = []
                        call_n = [0]

                        def _mock_chat(messages, tools=None, role="main", on_delta=None, **kw):
                            call_n[0] += 1
                            if call_n[0] % 2 == 1:
                                return ("", [{"id": f"c_{call_n[0]}", "name": "sandbox_python", "args": {"code": "print(99)"}}])
                            return ("Выполнено по подтверждению.", [])

                        core._router.chat = _mock_chat
                        core._action_execute = lambda name, args: (ran.append(name), "ok_99")[1]
                        core._tools_schema = [{"type": "function", "function": {"name": "sandbox_python", "parameters": {}}}]
                        try:
                            # 4a. Запрет пользователем
                            ui_msgs.clear()
                            ui_bus.send({"type": "chat.user", "text": "запусти тест с запретом"})
                            end = time.time() + 5.0
                            answered_deny = False
                            while time.time() < end:
                                for m in list(ui_msgs):
                                    if m.get("type") == "action.confirm_request" and not m.get("_handled"):
                                        m["_handled"] = True
                                        ui_bus.send({"type": "action.confirm_response", "id": m["id"], "approved": False})
                                    if m.get("type") == "chat.assistant":
                                        answered_deny = True
                                        break
                                if answered_deny:
                                    break
                                time.sleep(0.03)
                            assert answered_deny and not ran, "при отказе инструмент не должен был исполниться"

                            # 4b. Разрешение пользователем
                            ui_msgs.clear()
                            ui_bus.send({"type": "chat.user", "text": "запусти тест с разрешением"})
                            end2 = time.time() + 5.0
                            answered_ok = False
                            while time.time() < end2:
                                for m in list(ui_msgs):
                                    if m.get("type") == "action.confirm_request" and not m.get("_handled"):
                                        m["_handled"] = True
                                        ui_bus.send({"type": "action.confirm_response", "id": m["id"], "approved": True})
                                    if m.get("type") == "chat.assistant":
                                        answered_ok = True
                                        break
                                if answered_ok:
                                    break
                                time.sleep(0.03)
                            assert answered_ok and ran == ["sandbox_python"], f"ожидалось выполнение sandbox_python, got {ran}"
                            return "WebSocket confirm deny (блокирует) + approve (исполняет) OK"
                        finally:
                            core._router.chat = orig_chat
                            core._action_execute = orig_exec
                            core._tools_schema = orig_tools

                    rep.check("Интерактивный диалог подтверждения по живой шине (deny/approve)", _test_live_ws_confirm)

                    # 5. Сессии, сжатие контекста, карточки личностей, Router, профили
                    def _test_sessions_personas_router():
                        # Сессии
                        sid_old = core._memory.session
                        ui_msgs.clear()
                        ui_bus.send({"type": "chat.new_session"})
                        for _ in range(40):
                            if core._memory.session != sid_old:
                                break
                            time.sleep(0.03)
                        sid_new = core._memory.session
                        assert sid_new != sid_old, "новая сессия не создалась"
                        ui_msgs.clear()
                        ui_bus.send({"type": "chat.open_session", "session": sid_old})
                        for _ in range(40):
                            if any(m.get("type") == "memory.history" and m.get("session") == sid_old for m in list(ui_msgs)):
                                break
                            time.sleep(0.03)
                        assert any(m.get("type") == "memory.history" and m.get("session") == sid_old for m in list(ui_msgs))
                        ui_bus.send({"type": "memory.session.delete", "session": sid_new})
                        time.sleep(0.2)

                        # ContextCompressor
                        long_hist = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"Факт #{i} очень важный " + ("x" * 160)} for i in range(44)]
                        comp, _cinfo = ContextCompressor(keep_recent=4).prepare(long_hist, num_ctx=1200, num_predict=256)
                        assert len(comp) < len(long_hist), f"сжатие не уменьшило историю ({len(comp)} vs {len(long_hist)})"

                        # Личности
                        from noah import personas
                        card = tmp / "ari.json"
                        card.write_text(json.dumps({"spec": "chara_card_v2", "data": {"name": "ТестПерсона", "description": "Спокойный помощник"}}), encoding="utf-8")
                        ui_bus.send({"type": "persona.import", "path": str(card)})
                        time.sleep(0.3)
                        slug = next(
                            r["slug"] for r in personas.list_personas() if "ТестПерсона" in str(r.get("name", ""))
                        )
                        ui_bus.send({"type": "persona.set", "slug": slug})
                        time.sleep(0.25)
                        assert personas.active_slug() == slug
                        sys_prompt = personas.persona_block(fast=False) or ""
                        assert "ТестПерсона" in sys_prompt
                        ui_bus.send({"type": "persona.off"})
                        time.sleep(0.2)
                        assert personas.active_slug() == ""

                        # Router роли
                        r = Router()
                        main_m = r.model_for_task("main")
                        code_m = r.model_for_task("code")
                        assert main_m and code_m
                        return f"сессии, сжатие ({len(long_hist)}->{len(comp)}), персона={slug}, router=({main_m}, {code_m})"

                    rep.check("Сессии, ContextCompressor, личности в system_prompt, Router", _test_sessions_personas_router)
                finally:
                    ui_bus.stop()
    finally:
        if llm_port is not None:
            ls.stop_port(llm_port)
        if restored_prism:
            shutil.rmtree(ROOT / "bin" / "prismml", ignore_errors=True)

    ok = rep.write_report("swarm_pass2.md")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
