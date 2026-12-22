"""Application bus protocol adapter, independent of the core implementation.

The adapter accepts the core and bus as ports plus the few application-level
callbacks that retain stable monkeypatch and embedding seams in ``noah.core``.
"""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from noah.core_handlers.chat import handle_chat_message


# Voice command token used by both chat and bus command handling.
_STOP_VOICE_WORDS = frozenset({
    "стоп", "стой", "хватит", "замолчи", "молчи",
    "тихо", "перестань", "прекрати", "достаточно", "stop",
})


def _is_stop_command(text: str, wake_word: str = "ной") -> bool:
    """Явная короткая команда остановки речи/ответа («стоп», «ной, хватит!»)."""
    toks = re.findall(r"[а-яёa-z0-9]+", str(text or "").lower())
    if not toks or len(toks) > 4:
        return False
    w = str(wake_word or "ной").strip().lower()
    core = [t for t in toks if t != w and t not in ("эй", "ну", "а", "пожалуйста")]
    return 1 <= len(core) <= 2 and any(t in _STOP_VOICE_WORDS for t in core)


# Типы сообщений, которые служба ядра обрабатывает. Всё прочее (эхо наших
# ответов chat.assistant, core.result, служебные сообщения шины) — молча
# игнорируется: иначе ответ, вернувшийся от шины обратно, обрабатывался бы
# как новый вопрос, и служба зациклилась бы сама на себе.
_KNOWN_TYPES = frozenset((
    "chat.user", "chat", "chat.cancel", "chat.new_session", "chat.open_session",
    "mind", "tool", "vision", "file", "clipboard",
    # v0.30.0 «Голос и уши из интерфейса»: голосовой тракт управляется
    # из панели — ядро слушает эти сообщения (см. VoiceService).
    "voice.wake_toggle", "voice.mouth_start", "voice.mouth_end",
    "config.updated",
    # v0.30.1 «Интерфейс работает»: панель просит данные (история, профиль,
    # память, напоминания, действия, файлы) — ядро на них отвечает. Раньше
    # эти запросы падали в пустоту (не в _KNOWN_TYPES), и интерфейс показывал
    # пустоту/заглушки.
    "stats.get", "memory.sessions", "memory.history",
    "memory.session.delete", "memory.clear", "usage.clear",
    "wizard.save", "actions.list",
    "personal.list", "prefs.add", "prefs.delete",
    "contacts.add", "contacts.delete", "contacts.import", "contacts.export",
    "skills.add", "skills.delete", "skills.run",
    "projects.add", "projects.delete", "projects.open",
    "reminders.list", "reminders.add", "reminders.update", "reminders.remove",
    "notifications.list", "notifications.clear",
    "profile.switch", "profiles.edit", "profiles.delete",
    "quick.run", "files.open", "files.search", "files.smart_search",
    "files.rescan", "files.status", "clip.copied",
    "action.confirm_response",
    "supervisor.host_add", "supervisor.host_remove",
    "supervisor.adapt", "supervisor.set_auto_adapt", "supervisor.set_allow_all_safe", "supervisor.assess_host",
    # v0.33.13: панель «Разум» (память/идеи/модули)
    "mind.status", "mind.list", "mind.action",
    # Пул агентов, IPW-метрики, MCP-мост
    "agents.status", "agents.plan", "agents.run", "agents.cancel",
    "ipw.status", "mcp.list",
    # выбор/импорт/сброс карточек личности
    "persona.list", "persona.set", "persona.off", "persona.import", "persona.delete",
    # hot-plug плагинов и навыков без перезапуска
    "skills.plugins", "skills.reload", "skills.toggle", "skills.install", "skills.uninstall",
    # игровой мост
    "game.status", "game.connect", "game.command", "game.state", "game.disconnect",
    # мультипользовательский мессенджер-шлюз и A2A
    "gateway.status", "gateway.inbound", "a2a.message",
    # чат и 7 специализированных разделов UI
    "chat.regen", "chat.model_switch",
    "studio.action", "appgen.action", "archmap.action",
    "security.action", "helix.action", "automation.action", "search_agents.action", "mind_pro.action",
    # Блок 1, Блок 2, Блок 3 и Блок 5: Командный центр, переводчик, диктовка, Companion Life, Игровой коуч и Палитра
    "home.action", "translator.action", "dictation.action", "companion_life.action",
    "game_coach.action", "palette.action", "teach.action",
    # удалённый confirm-список и управление VPS-релеем
    "action.confirm_list", "relay.status", "relay.reconnect",
    # диагностика задержек голоса и статус Qwen3-TTS
    "voice.latency_report", "voice.qwen3_status", "voice.qwen3_install",
    # внешние компаньоны (System Informer, SillyTavern, Ouroboros, Winhance)
    "companion.action",
    # поддержка ПО: диагностика и письма разработчику
    "support.status", "support.preview", "support.send",
    "support.flush", "support.clear", "support.save_settings",
    # модульный реестр ядер (main/supervisor/selfdev/usage/remote)
    "cores.status",
    "cores.control",
))


def _chat_model_label(core: Any) -> str:
    """Имя модели, которая реально отвечает в чате (для core.info)."""
    try:
        info = core._router.info()
        return str(info.get("chat_model") or info.get("local_model") or "?")
    except Exception:
        return "?"


def _core_info_payload(core: Any, include_profile: bool = False) -> dict[str, Any]:
    """Собрать честный core.info с моделью и режимом маршрутизации."""
    brains = ((getattr(core, "_config", None) or {}).get("brains") or {})
    rinfo = {}
    try:
        rinfo = core._router.info() if getattr(core, "_router", None) is not None else {}
    except Exception:
        rinfo = {}
    payload = {
        "type": "core.info",
        "local_model": _chat_model_label(core),
        "route_mode": str(brains.get("route_mode", "local_first") or "local_first"),
        "unlimited_heavy_mode": bool(brains.get("unlimited_heavy_mode", False)),
        "task_profiles": dict(rinfo.get("task_models") or {}),
    }
    if include_profile:
        try:
            payload["profile"] = core._profile
            payload["profiles_known"] = core._profiles_known()
            payload["user_name"] = core._profile_user_name()
        except Exception:
            pass
    return payload


def process_bus_message(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    *,
    known_types: frozenset[str],
    is_stop_command: Callable[..., bool],
    core_info_payload: Callable[..., dict[str, Any]],
    app_data_dir: Callable[[], Path],
    journal_log: Callable[..., Any],
    load_config: Callable[..., Any],
) -> None:
    """Один шаг службы: сообщение из шины -> обработка -> ответ в шину.

    Протокол — тот же, на котором сидят панель и консоль (noah/console.py):
      вопрос   {type: "chat.user", text: …}   и старое  {type: "chat", content: …}
      статусы  {type: "chat.status", state: "thinking", detail: …}
      ответ    {type: "chat.assistant", text: …}
      объявка  {type: "core.info", local_model: …}
    Прочие известные типы (mind/tool/vision/file/clipboard) обрабатываются
    ядром как раньше, результат уходит в шину как core.result.
    """
    msg_type = str(message.get("type", ""))
    if msg_type not in known_types:
        return
    # защита от собственного эха (шина развешивает сообщения всем клиентам),
    # кроме голосовых команд от VoiceService (будилка живёт в процессе core
    # и шлёт chat.user с channel="voice").
    if str(message.get("origin", "")) == "core" and not (
        msg_type == "chat.user" and str(message.get("channel", "")) == "voice"
    ):
        return
    if str(message.get("origin", "")) in ("ui", "ui-console"):
        core._ui_bus_seen = True

    if msg_type == "action.confirm_response":
        core._resolve_confirm_response(message)
        return

    # ---- v0.30.0: голосовой тракт из интерфейса (см. VoiceService) ----
    if msg_type == "voice.wake_toggle":
        v = getattr(core, "voice", None)
        if v is not None:
            v.on_wake_toggle(bool(message.get("enabled")))
        return
    if msg_type in ("voice.mouth_start", "voice.mouth_end"):
        v = getattr(core, "voice", None)
        if v is not None:
            v.on_mouth_state(msg_type == "voice.mouth_start")
        return
    if msg_type == "voice.latency_report":
        from noah.voice_director import get_latency_profiler
        prof = get_latency_profiler()
        bus.send({
            "type": "voice.latency_report",
            "summary": prof.summary(),
            "report": prof.format_report(),
        })
        return
    if msg_type == "voice.qwen3_status":
        from noah.voice_director import Qwen3TTSStudio
        st = Qwen3TTSStudio(data_dir=app_data_dir())
        bus.send({
            "type": "voice.qwen3_status",
            "setup": st.check_qwen3_setup(),
            "profiles": st.list_profiles(),
        })
        return
    if msg_type == "voice.qwen3_install":
        from noah.voice_director import Qwen3TTSStudio
        st = Qwen3TTSStudio(data_dir=app_data_dir())
        res = st.install_backend(dry_run=bool(message.get("dry_run", False)))
        bus.send({
            "type": "voice.qwen3_install",
            **res,
            "setup": st.check_qwen3_setup(),
        })
        return
    if msg_type == "usage.clear":
        try:
            cleared, reflections_cleared = core._clear_usage_data()
        except Exception as exc:
            journal_log("ядро", "selfdev_clear_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
            cleared, reflections_cleared = False, 0
        bus.send({
            "type": "usage.clear_result",
            "ok": bool(cleared),
            "reflections_cleared": int(reflections_cleared),
            "message": (
                "Сохранённые сводки активности и выводы активного профиля удалены. "
                "Если учёт включён, новый сбор продолжится."
                if cleared else
                "Не удалось полностью удалить данные активности. Проверьте, что worker и память доступны."
            ),
        })
        return

    if msg_type == "config.updated":
        core.reload_runtime_config()
        if hasattr(core, "_clear_answer_cache"):
            core._clear_answer_cache()
        try:
            bus.send(core._stats_payload())
            bus.send(core_info_payload(core))
            _actions_items = []
            _overrides = ((core._config.get("actions") or {}).get("overrides") or {})
            for a in (core._actions_registry() or []):
                risk = a.risk_for({}) if hasattr(a, "risk_for") else a.risk
                _actions_items.append({
                    "name": a.name,
                    "description": a.description,
                    "risk": risk if isinstance(risk, str) else "динамический",
                    "policy": str(_overrides.get(a.name, "auto") or "auto"),
                    "policy_locked": bool(getattr(a, "policy_locked", False)),
                })
            bus.send({"type": "actions.list", "items": _actions_items})
        except Exception:
            pass
        return

    if msg_type == "chat.cancel":
        core.cancel_chat()
        bus.send({"type": "chat.status", "state": "idle",
                  "detail": "генерация остановлена"})
        return

    if msg_type in {"chat.user", "chat", "chat.new_session", "chat.model_switch", "chat.regen"}:
        handle_chat_message(
            core,
            bus,
            message,
            msg_type,
            is_stop_command=is_stop_command,
            core_info_payload=core_info_payload,
        )
        return


    # ---- v0.30.1 «Интерфейс работает»: панель просит данные и ядро
    # отвечает. Раньше эти запросы не были в known_types — падали в
    # пустоту, и интерфейс показывал заглушки (пустая история, нет
    # профиля после знакомства, нет статистики и т.д.).
    try:
        if msg_type == "stats.get":
            bus.send(core._stats_payload())
            return

        if msg_type in {"memory.sessions", "memory.history", "chat.open_session", "memory.session.delete", "memory.clear"}:
            from noah.core_handlers.memory import handle_memory
            handle_memory(core, bus, message, msg_type)
            return



        if msg_type == "action.confirm_list":
            bus.send({
                "type": "action.confirm_list",
                "items": core.list_pending_confirms(),
                "rid": message.get("rid"),
            })
            return

        if msg_type in ("relay.status", "relay.reconnect"):
            from noah.remote import configure_relay, get_relay_status
            if msg_type == "relay.reconnect":
                cfg = load_config() or {}
                rel = ((cfg.get("remote") or {}).get("relay") or {})
                configure_relay(
                    enabled=bool(rel.get("enabled", False)),
                    url=str(rel.get("url") or ""),
                    secret=str(rel.get("secret") or ""),
                    node_id=str(rel.get("node_id") or "default"),
                    trusted_devices=list(rel.get("trusted_devices") or []),
                    require_trusted_device=rel.get("require_trusted_device") is True,
                    client_key=str(rel.get("client_key") or ""),
                )
            bus.send({
                "type": "relay.status",
                "relay": get_relay_status(),
                "rid": message.get("rid"),
            })
            return



        if msg_type == "wizard.save":
            _ok = core._save_wizard(message)
            bus.send({"type": "wizard.saved", "ok": _ok,
                      "prefs_saved": int(message.get("_prefs_saved", 0))})
            if _ok:
                bus.send({"type": "personal.list", "kind": "prefs",
                          "items": core._personal_list("prefs")})
                bus.send(core._stats_payload())
            return

        if msg_type == "actions.list":
            items = []
            _overrides = ((core._config.get("actions") or {}).get("overrides") or {})
            for a in (core._actions_registry() or []):
                risk = a.risk_for({}) if hasattr(a, "risk_for") else a.risk
                items.append({"name": a.name, "description": a.description,
                              "risk": risk if isinstance(risk, str)
                                     else "динамический",
                              "policy": str(_overrides.get(a.name, "auto") or "auto"),
                              "policy_locked": bool(getattr(a, "policy_locked", False))})
            bus.send({"type": "actions.list", "items": items})
            return

        if msg_type in {
            "personal.list", "persona.list", "persona.set", "persona.off",
            "persona.import", "persona.delete", "prefs.add", "prefs.delete",
            "contacts.add", "contacts.delete", "contacts.import", "contacts.export",
            "skills.add", "skills.delete", "skills.run",
            "projects.add", "projects.delete", "projects.open",
        }:
            from noah.core_handlers.personal import handle_personal
            handle_personal(core, bus, message, msg_type, app_data_dir=app_data_dir)
            return



        if msg_type in {
            "skills.plugins", "skills.reload", "skills.toggle",
            "skills.install", "skills.uninstall",
        }:
            from noah.core_handlers.skills import handle_skills
            handle_skills(core, bus, message)
            return

        if msg_type in {
            "game.status", "game.connect", "game.command",
            "game.state", "game.disconnect",
        }:
            from noah.core_handlers.game import handle_game
            handle_game(core, bus, message)
            return

        if msg_type in {"gateway.status", "gateway.inbound", "a2a.message"}:
            from noah.core_handlers.gateway import handle_gateway
            handle_gateway(core, bus, message)
            return

        if msg_type in {
            "reminders.list", "reminders.add", "reminders.update", "reminders.remove",
            "notifications.list", "notifications.clear",
        }:
            from noah.core_handlers.reminders import handle_reminders
            handle_reminders(core, bus, message)
            return

        if msg_type in {"profile.switch", "profiles.edit", "profiles.delete"}:
            from noah.core_handlers.profiles import handle_profiles
            handle_profiles(core, bus, message)
            return

        if msg_type == "quick.run":
            from noah.core_handlers.quick_actions import handle_quick_action
            handle_quick_action(core, bus, message)
            return

        if msg_type in {
            "files.open", "files.search", "files.smart_search",
            "files.rescan", "files.status",
        }:
            from noah.core_handlers.files import handle_files
            handle_files(core, bus, message)
            return

        if msg_type == "clip.copied":
            from noah.core_handlers.clipboard import handle_clipboard
            handle_clipboard(core, bus, message)
            return

        if msg_type in {"mind.status", "mind.list", "mind.action"}:
            from noah.core_handlers.mind import handle_mind
            handle_mind(core, bus, message)
            return

        # ---- Пул агентов, IPW-метрики, MCP-мост ----
        if msg_type in {
            "agents.status", "agents.plan", "agents.run", "agents.cancel",
            "ipw.status", "mcp.list",
        }:
            from noah.core_handlers.agents import handle_agents
            handle_agents(core, bus, message)
            return

        # ---- Обработчики 7 специализированных страниц интерфейса ----
        if msg_type == "studio.action":
            from noah.core_handlers.studio import handle_studio
            handle_studio(core, bus, message)
            return

        if msg_type == "appgen.action":
            from noah.core_handlers.appgen import handle_appgen
            handle_appgen(core, bus, message, msg_type)
            return

        if msg_type == "companion.action":
            from noah.core_handlers.companions import handle_companion
            handle_companion(core, bus, message, msg_type)
            return

        if msg_type == "archmap.action":
            from noah.core_handlers.archmap import handle_archmap
            handle_archmap(core, bus, message)
            return

        if msg_type == "security.action":
            from noah.core_handlers.security import handle_security
            handle_security(core, bus, message, msg_type)
            return

        if msg_type == "helix.action":
            from noah.core_handlers.helix import handle_helix
            handle_helix(core, bus, message, msg_type, app_data_dir=app_data_dir)
            return

        if msg_type == "automation.action":
            from noah.core_handlers.automation import handle_automation
            handle_automation(core, bus, message, msg_type)
            return

        if msg_type == "search_agents.action":
            from noah.core_handlers.search_agents import handle_search_agents
            handle_search_agents(core, bus, message, msg_type)
            return

        if msg_type == "mind_pro.action":
            from noah.core_handlers.mind_pro import handle_mind_pro
            handle_mind_pro(core, bus, message, msg_type, core_info_payload=core_info_payload)
            return

        if msg_type in {
            "support.status", "support.preview", "support.send", "support.flush",
            "support.clear", "support.save_settings",
        }:
            from noah.core_handlers.support import handle_support
            handle_support(core, bus, message, msg_type)
            return

        if msg_type == "home.action":
            from noah.core_handlers.home import handle_home
            handle_home(core, bus, message, msg_type)
            return

        if msg_type == "translator.action":
            from noah.core_handlers.translator import handle_translator
            handle_translator(core, bus, message, msg_type)
            return

        if msg_type == "dictation.action":
            from noah.core_handlers.dictation import handle_dictation
            handle_dictation(core, bus, message, msg_type)
            return

        if msg_type == "companion_life.action":
            from noah.core_handlers.companion_life import handle_companion_life
            handle_companion_life(core, bus, message, msg_type)
            return

        if msg_type == "game_coach.action":
            from noah.core_handlers.game_coach import handle_game_coach
            handle_game_coach(core, bus, message, msg_type)
            return

        if msg_type == "palette.action":
            from noah.core_handlers.palette import handle_palette
            handle_palette(core, bus, message, msg_type)
            return

        if msg_type == "teach.action":
            from noah.core_handlers.teach import handle_teach
            handle_teach(core, bus, message, msg_type)
            return
    except Exception as _exc:
        journal_log("ядро", "panel_request_error",
                    detail=f"{msg_type}: {type(_exc).__name__}: {_exc}",
                    level="e")
        _err_map = {
            "studio.action": "studio.result",
            "appgen.action": "appgen.result",
            "archmap.action": "archmap.result",
            "security.action": "security.result",
            "helix.action": "helix.result",
            "automation.action": "automation.result",
            "search_agents.action": "search_agents.result",
            "mind_pro.action": "mind_pro.result",
            "companion.action": "companion.result",
            "support.send": "support.sent",
            "support.flush": "support.flush_result",
            "quick.run": "action.executed",
            "home.action": "home.widgets",
            "translator.action": "translator.result",
            "dictation.action": "dictation.result",
            "companion_life.action": "companion_life.result",
            "game_coach.action": "game_coach.result",
            "palette.action": "palette.result",
            "teach.action": "teach.state",
        }
        if msg_type in _err_map:
            err_msg = f"Ошибка: {type(_exc).__name__}: {_exc}"
            payload = {
                "type": _err_map[msg_type],
                "ok": False,
                "action": str(message.get("action") or message.get("name") or ""),
                "message": err_msg,
            }
            if msg_type == "quick.run":
                payload["result"] = err_msg
                payload["quick"] = True
            bus.send(payload)
            return
        if msg_type in ("reminders.add", "reminders.update", "reminders.remove"):
            rid = message.get("request_id")
            correlation = {"request_id": rid} if isinstance(rid, str) and rid else {}
            bus.send({"type": "reminders.result", "ok": False,
                      "message": "Не удалось изменить напоминание.", **correlation})
            return

        if msg_type in ("files.status", "files.search", "files.smart_search", "files.rescan"):
            rid = message.get("request_id")
            correlation = {"request_id": rid} if isinstance(rid, str) and rid else {}
            bus.send({
                "type": "files.status" if msg_type == "files.status" else "files.results",
                "items": [],
                **correlation,
                "status": {"error": f"{type(_exc).__name__}: {_exc}"},
            })
            return

    # mind / tool / vision / file / clipboard — прежняя обработка ядра
    result = core.handle_message(message)
    if isinstance(result, dict):
        bus.send({"type": "core.result", "request_type": msg_type,
                  "result": result})


def dispatch_bus_message(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    *,
    process_message: Callable[..., None],
    journal_log: Callable[..., Any],
) -> None:
    """Диспетчер цикла шины: тяжёлые и IO-запросы выполняются в фоновых потоках,
    чтобы цикл продолжал принимать chat.cancel и опрашивать напоминания без задержек."""
    mtype = str((message or {}).get("type", ""))
    if getattr(core, "_stopped", False):
        return
    _ASYNC_TYPES = (
        "chat.user", "chat", "chat.regen", "agents.run",
        "files.rescan", "files.status", "files.search", "files.smart_search", "files.open",
        "quick.run", "stats.get",
        "mind.status", "mind.list", "mind.action", "usage.clear",
        "gateway.inbound", "a2a.message",
        "studio.action", "appgen.action", "archmap.action",
        "security.action", "helix.action", "automation.action", "search_agents.action", "mind_pro.action",
        "companion.action", "voice.qwen3_install", "home.action", "translator.action", "dictation.action",
        "companion_life.action", "game_coach.action", "palette.action", "teach.action",
        "support.status", "support.preview", "support.send", "support.flush",
    )
    if mtype in _ASYNC_TYPES:
        def _run() -> None:
            cur = threading.current_thread()
            try:
                if getattr(core, "_stopped", False):
                    return
                process_message(core, bus, message)
            except Exception as _dexc:
                if getattr(core, "_stopped", False):
                    return
                journal_log("ядро", "serve_message_error",
                            detail=f"ошибка фоновой обработки {mtype}: {_dexc}",
                            level="e")
                if mtype in ("chat.user", "chat", "chat.regen"):
                    try:
                        bus.send({"type": "chat.status", "state": "idle", "detail": "ошибка обработки"})
                    except Exception:
                        pass
            finally:
                wlock = getattr(core, "_bus_workers_lock", None)
                wset = getattr(core, "_bus_workers", None)
                if wlock is not None and wset is not None:
                    with wlock:
                        wset.discard(cur)

        th = threading.Thread(target=_run, daemon=True, name=f"noah-bus-{mtype[:16]}")
        wlock = getattr(core, "_bus_workers_lock", None)
        wset = getattr(core, "_bus_workers", None)
        if wlock is not None and wset is not None:
            with wlock:
                if getattr(core, "_stopped", False):
                    return
                wset.add(th)
        th.start()
        return
    process_message(core, bus, message)
