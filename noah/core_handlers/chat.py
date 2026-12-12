"""Conversation and session message handlers for the application bus."""
from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import Any


def handle_chat_message(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
    *,
    is_stop_command: Callable[..., bool],
    core_info_payload: Callable[..., dict[str, Any]],
) -> None:
    """Handle chat, regeneration, model selection, and session-start messages."""
    if msg_type in ("chat.user", "chat"):
        raw_txt = message.get("text", message.get("content", ""))
        if isinstance(raw_txt, list):
            text = "\n".join(
                str(b.get("text") or b.get("content") or "") if isinstance(b, dict) else str(b or "")
                for b in raw_txt
            ).strip()
        else:
            text = str(raw_txt or "").strip()
        attachments = message.get("attachments") or []
        if not text and not attachments:
            return
        try:
            from noah import journal
            journal.log("ядро", f"получил chat.user channel={message.get('channel')} «{text[:60]}»")
        except Exception:
            pass
        if text and not attachments and is_stop_command(text):
            try:
                from noah import voice_engine as ve
                ve.ENGINE.mouth_busy.clear()
            except Exception:
                pass
            core.cancel_chat()
            bus.send({"type": "voice.stop"})
            bus.send({"type": "chat.status", "state": "idle", "detail": "остановлен"})
            bus.send({
                "type": "chat.assistant",
                "text": "Остановился.",
                "brain": "система",
                "ts": time.time(),
                "channel": "text",
                "rid": message.get("rid"),
                "session": str(message.get("session") or getattr(getattr(core, "_memory", None), "session", "") or ""),
            })
            return
        _chat_lock = getattr(core, "_chat_lock", None) or contextlib.nullcontext()
        my_seq = int(getattr(core, "_chat_seq", 0))
        with _chat_lock:
            if int(getattr(core, "_chat_seq", 0)) != my_seq:
                bus.send({"type": "chat.status", "state": "idle",
                          "detail": "генерация остановлена"})
                bus.send({"type": "chat.assistant",
                          "text": "Генерация остановлена пользователем.",
                          "brain": "система",
                          "ok": False,
                          "cancelled": True,
                          "ts": time.time(),
                          "channel": message.get("channel"),
                          "rid": message.get("rid"),
                          "session": str(message.get("session") or getattr(getattr(core, "_memory", None), "session", "") or "")})
                return
            core._chat_cancel_event.clear()
            bus.send({"type": "chat.status", "state": "thinking",
                      "detail": "спрашиваю локальный мозг…"})
            _chat_req = {
                "type": "chat",
                "content": text,
                "channel": message.get("channel"),
                "attachments": attachments,
                "agent_mode": bool(message.get("agent_mode", False)),
            }
            if message.get("rid") is not None:
                _chat_req["rid"] = message.get("rid")
            if message.get("session"):
                _chat_req["session"] = str(message.get("session") or "")
            for _k in ("sender_id", "user_id", "profile", "tier"):
                if _k in message and message.get(_k) is not None:
                    _chat_req[_k] = message.get(_k)
            _mem_cur_sid = str(getattr(getattr(core, "_memory", None), "session", "") or "")
            try:
                result = core.handle_message(_chat_req)
            except Exception as _cexc:
                try:
                    from noah import journal
                    journal.log("ядро", f"ошибка ответа: {type(_cexc).__name__}: {_cexc}")
                except Exception:
                    pass
                bus.send({"type": "chat.status", "state": "idle",
                          "detail": "ошибка обработки запроса"})
                _err_pkt: dict = {
                    "type": "chat.assistant",
                    "ok": False,
                    "text": f"Не удалось сформировать ответ: {type(_cexc).__name__}: {_cexc}",
                    "brain": "система",
                    "ts": time.time(),
                    "channel": message.get("channel"),
                    "rid": message.get("rid"),
                    "session": str(message.get("session") or _mem_cur_sid),
                }
                try:
                    _lcfg = (getattr(core, "_config", None) or {}).get("companion_life") or {}
                    from noah.companion_life import CompanionLifeEngine
                    from noah import DATA_DIR as _data_dir
                    _err_pkt["mood_state"] = CompanionLifeEngine(
                        _data_dir,
                        profile=getattr(core, "_active_profile", lambda: "default")(),
                        config=_lcfg,
                    ).mood_snapshot()
                    if bool(_lcfg.get("proactive_chat_followups", True)) and str(text or "").strip():
                        _err_pkt["followups"] = [
                            {"label": "🔁 Повторить запрос", "prompt": str(text)[:300]},
                            {"label": "📊 Проверить систему", "prompt": "Проверь состояние локальных моделей, CPU, RAM и диска."},
                        ]
                except Exception:
                    pass
                bus.send(_err_pkt)
                return
            _res_sid = str((result.get("session") if isinstance(result, dict) else "") or message.get("session") or _mem_cur_sid)
            if core._chat_seq != my_seq or (isinstance(result, dict) and result.get("cancelled")):
                bus.send({"type": "chat.status", "state": "idle",
                          "detail": "генерация остановлена"})
                bus.send({"type": "chat.assistant",
                          "text": "Генерация остановлена пользователем.",
                          "brain": "система",
                          "ok": False,
                          "cancelled": True,
                          "ts": time.time(),
                          "channel": message.get("channel"),
                          "rid": message.get("rid"),
                          "session": _res_sid})
                return
            if isinstance(result, dict):
                answer = result.get("content", "")
            else:
                answer = "" if result is None else str(result)
            # v0.30.0: канал «voice» проходит через ядро — панель озвучивает
            # ответы на голосовые вопросы (рот в процессе панели).
            try:
                from noah import journal
                if not answer:
                    journal.log("ядро", f"пустой ответ на «{text[:60]}» channel={message.get('channel')}")
            except Exception:
                pass
            bus.send({"type": "chat.status", "state": "idle", "detail": "готов"})
            _ans_ok = (
                (bool(result.get("ok", True)) if isinstance(result, dict) else bool(str(answer or "").strip()))
                and not str(answer or "").lstrip().startswith("[ОШИБКА]")
            )
            _asst_pkt = {
                "type": "chat.assistant",
                "ok": _ans_ok,
                "text": str(answer),
                "brain": "main",
                "ts": time.time(),
                "channel": message.get("channel"),
                "rid": message.get("rid"),
                "session": _res_sid,
            }
            if isinstance(result, dict) and isinstance(result.get("trace"), dict):
                _asst_pkt["trace"] = result["trace"]
            try:
                _lcfg = (getattr(core, "_config", None) or {}).get("companion_life") or {}
                from noah.companion_life import CompanionLifeEngine, build_chat_followups
                from noah import DATA_DIR as _data_dir
                _asst_pkt["mood_state"] = CompanionLifeEngine(
                    _data_dir,
                    profile=getattr(core, "_active_profile", lambda: "default")(),
                    config=_lcfg,
                ).mood_snapshot()
                if bool(_lcfg.get("proactive_chat_followups", True)) and str(answer or "").strip():
                    _asst_pkt["followups"] = build_chat_followups(text, str(answer))
            except Exception:
                pass
            bus.send(_asst_pkt)
            return

    if msg_type == "chat.new_session":
        try:
            _req_new_sid = str(message.get("session") or "").strip()
            if _req_new_sid and not (
                hasattr(core._memory, "session_belongs_to_other_profile")
                and core._memory.session_belongs_to_other_profile(_req_new_sid)
            ):
                core._memory.session = _req_new_sid
            else:
                core._memory.new_session()
            bus.send({"type": "memory.sessions",
                      "items": core._memory.list_sessions(limit=40),
                      "current": core._memory.session})
        except Exception:
            pass
        bus.send({"type": "chat.status", "state": "idle",
                  "detail": "новый диалог начат"})
        return

    if msg_type == "chat.model_switch":
        # Быстрая смена модели / безлимитного режима из шапки чата (Open-WebUI UX)
        has_model_key = "model" in message
        model_id = str(message.get("model", "") or "").strip()
        unlimited = message.get("unlimited")
        try:
            from noah.config import load as _cload, save as _csave
            cfg = _cload()
            br = cfg.setdefault("brains", {})
            if has_model_key:
                eff_m = model_id or "auto"
                loc = br.setdefault("local", {})
                loc["preferred_model"] = eff_m
                loc["model"] = eff_m
            if unlimited is not None:
                br["unlimited_heavy_mode"] = bool(unlimited)
            _csave(cfg)
            core.reload_runtime_config()
            if hasattr(core, "_clear_answer_cache"):
                core._clear_answer_cache()
            bus.send(core_info_payload(core))
        except Exception:
            pass
        return

    if msg_type == "chat.regen":
        # Перегенерация / ветка альтернативного ответа (в обход кэша, с повышенной температурой и запретом повтора)
        text = str(message.get("text", "") or "").strip()
        if not text:
            return
        _chat_lock = getattr(core, "_chat_lock", None) or contextlib.nullcontext()
        my_seq = int(getattr(core, "_chat_seq", 0))
        with _chat_lock:
            if int(getattr(core, "_chat_seq", 0)) != my_seq:
                bus.send({"type": "chat.status", "state": "idle", "detail": "генерация остановлена"})
                bus.send({
                    "type": "chat.assistant",
                    "text": "Генерация остановлена пользователем.",
                    "brain": "система",
                    "ok": False,
                    "cancelled": True,
                    "ts": time.time(),
                    "channel": message.get("channel") or "text",
                    "rid": message.get("rid"),
                    "session": str(message.get("session") or getattr(getattr(core, "_memory", None), "session", "") or ""),
                })
                return
            core._chat_cancel_event.clear()
            prev_answers = [
                str(x or "").strip()
                for x in (message.get("previous_answers") or [])
                if str(x or "").strip()
            ]
            variant = int(message.get("variant") or (len(prev_answers) + 1) or 2)
            if variant < 2:
                variant = 2
            bus.send({"type": "chat.status", "state": "thinking",
                      "detail": f"генерирую альтернативный вариант №{variant}…"})
            ans = ""
            regen_trace = None
            _reg_ok = True
            mem = getattr(core, "_memory", None)
            pinned_sid = None
            if mem is not None:
                _req_rsid = str(message.get("session") or "").strip()
                if _req_rsid and not (
                    hasattr(mem, "session_belongs_to_other_profile")
                    and mem.session_belongs_to_other_profile(_req_rsid)
                ):
                    try:
                        mem.session = _req_rsid
                    except Exception:
                        pass
                try:
                    pinned_sid = mem.pin(_req_rsid or None) if hasattr(mem, "pin") else getattr(mem, "session", None)
                except Exception:
                    pinned_sid = getattr(mem, "session", None)
            try:
                do_chat = getattr(core, "_do_chat", None)
                if callable(do_chat) and mem is not None and hasattr(core, "_config"):
                    cm = int((core._config.get("memory") or {}).get("context_messages", 14) or 14)
                    raw_msgs = list(mem.context(limit=max(4, cm + 4), session=pinned_sid) or [])
                    # Вытащим прошлый ответ для того же вопроса, если UI его не прислал,
                    # и уберём хвостовой дубль вопроса/ответа из истории, чтобы LLM не копировала себя.
                    while raw_msgs:
                        tail = raw_msgs[-1]
                        if tail.get("role") == "assistant":
                            if not prev_answers and str(tail.get("content") or "").strip():
                                prev_answers.append(str(tail.get("content") or "").strip())
                            raw_msgs.pop()
                            continue
                        if tail.get("role") == "user" and str(tail.get("content") or "").strip() == text:
                            raw_msgs.pop()
                            continue
                        break
                    history = [{"role": m["role"], "content": m["content"]} for m in raw_msgs[-cm:]]
                    _fast_sys = bool(((core._config.get("brains") or {}).get("local") or {}).get("fast", True))
                    try:
                        from noah.prompts import build_system_prompt
                        _sys = build_system_prompt(
                            user_name=core._profile_user_name() if hasattr(core, "_profile_user_name") else "",
                            fast=_fast_sys,
                            language=core._active_language() if hasattr(core, "_active_language") else "ru",
                        )
                    except Exception:
                        _sys = "Ты Ной — живой интеллектуальный ассистент."
                    try:
                        if getattr(core, "_personal", None) is not None:
                            _pblk = core._personal.prefs_context_block(profile=getattr(core, "_profile", "default"))
                            if _pblk:
                                _sys += f"\n\n{_pblk}"
                    except Exception:
                        pass
                    try:
                        from noah import personas as _personas_mod
                        _pb = _personas_mod.persona_block(fast=_fast_sys) or ""
                        if _pb:
                            _sys += f"\n\n{_pb}"
                    except Exception:
                        pass
                    alt_rules = [
                        f"Пользователь запросил АЛЬТЕРНАТИВНЫЙ вариант ответа (ветка №{variant}) на тот же запрос.",
                        "Предложи заметно другой вариант: иную структуру, другие акценты, примеры, угол зрения или формулировку.",
                        "Запрещено повторять уже показанные варианты слово в слово или близким пересказом.",
                    ]
                    if prev_answers:
                        snippets = "\n---\n".join(p[:500] for p in prev_answers[-3:])
                        alt_rules.append(f"Предыдущие варианты, которые НЕЛЬЗЯ повторять:\n{snippets}")
                    extra_sys: list[dict] = []
                    try:
                        if hasattr(core, "_mind_context"):
                            _kn = core._mind_context(text)
                            if _kn:
                                extra_sys.append({"role": "system", "content": _kn})
                    except Exception:
                        pass
                    regen_msgs = (
                        [{"role": "system", "content": _sys + "\n\n" + "\n".join(alt_rules)}]
                        + extra_sys
                        + history
                        + [{"role": "user", "content": text}]
                    )
                    compressor = getattr(core, "_context_compressor", None)
                    if compressor is not None:
                        try:
                            from noah.context_manager import ContextBudget
                            _t_cnt = min(24, len(getattr(core, "_tools_schema", []) or []))
                            _rbudget = ContextBudget.from_config(core._config, tools_count=_t_cnt)
                            regen_msgs, _rcstats = compressor.prepare_with_budget(
                                regen_msgs, budget=_rbudget, query=text,
                            )
                        except Exception:
                            pass
                    temp_val = min(1.15, 0.90 + 0.08 * max(0, variant - 2))
                    import inspect as _insp_rg
                    _rg_kw: dict = {"bypass_cache": True, "temperature": temp_val}
                    try:
                        _rg_params = _insp_rg.signature(do_chat).parameters
                        if "bus_rid" in _rg_params and message.get("rid"):
                            _rg_kw["bus_rid"] = str(message.get("rid"))
                        if "bus_session" in _rg_params and pinned_sid:
                            _rg_kw["bus_session"] = str(pinned_sid)
                    except Exception:
                        pass
                    res = do_chat(regen_msgs, **_rg_kw)
                    ans = res.get("content", "") if isinstance(res, dict) else str(res or "")
                    regen_trace = res.get("trace") if isinstance(res, dict) else None
                    # Контрольный повтор, если малая модель всё же выдала почти идентичную строку
                    norm_ans = " ".join(ans.lower().split())
                    if ans and any(" ".join(p.lower().split()) == norm_ans for p in prev_answers):
                        try:
                            reset_pkt: dict = {"type": "chat.delta", "text": "", "reset": True}
                            if message.get("rid") is not None:
                                reset_pkt["rid"] = str(message.get("rid"))
                            if pinned_sid:
                                reset_pkt["session"] = str(pinned_sid)
                            bus.send(reset_pkt)
                        except Exception:
                            pass
                        regen_msgs[0]["content"] += (
                            "\nВАЖНО: Твоя предыдущая попытка совпала с уже показанным ответом! "
                            "Начни с совершенно другого вступления и измени порядок пунктов/примеров."
                        )
                        _rg_kw2 = dict(_rg_kw, temperature=1.08)
                        res2 = do_chat(regen_msgs, **_rg_kw2)
                        ans2 = res2.get("content", "") if isinstance(res2, dict) else str(res2 or "")
                        if ans2 and " ".join(ans2.lower().split()) != norm_ans:
                            ans = ans2
                            res = res2
                            regen_trace = res2.get("trace") if isinstance(res2, dict) else regen_trace
                    if getattr(core, "_chat_seq", my_seq) != my_seq or (isinstance(res, dict) and res.get("cancelled")):
                        bus.send({"type": "chat.status", "state": "idle", "detail": "генерация остановлена"})
                        bus.send({
                            "type": "chat.assistant",
                            "text": "Генерация остановлена пользователем.",
                            "brain": "система",
                            "ok": False,
                            "cancelled": True,
                            "ts": time.time(),
                            "channel": message.get("channel") or "text",
                            "rid": message.get("rid"),
                            "session": str(pinned_sid or ""),
                        })
                        return
                    if (isinstance(res, dict) and res.get("ok") is False) or str(ans or "").lstrip().startswith("[ОШИБКА]"):
                        _reg_ok = False
                    elif ans:
                        # Не дублируем user-вопрос в памяти, если последний user-ход уже этот же вопрос
                        tail_after = mem.context(limit=4, session=pinned_sid) or []
                        has_same_user = any(
                            m.get("role") == "user" and str(m.get("content") or "").strip() == text
                            for m in tail_after[-3:]
                        )
                        if not has_same_user:
                            mem.add("user", text, session=pinned_sid)
                        mem.add("assistant", ans, brain=f"вариант №{variant}", session=pinned_sid)
                else:
                    _fb_req: dict = {
                        "type": "chat",
                        "content": text,
                        "channel": message.get("channel") or "text",
                        "agent_mode": bool(message.get("agent_mode", False)),
                    }
                    if message.get("session"):
                        _fb_req["session"] = str(message.get("session") or "")
                    if message.get("rid") is not None:
                        _fb_req["rid"] = message.get("rid")
                    res = core.handle_message(_fb_req)
                    ans = res.get("content", "") if isinstance(res, dict) else str(res or "")
                    regen_trace = res.get("trace") if isinstance(res, dict) else None
                    if (isinstance(res, dict) and res.get("ok") is False) or str(ans or "").lstrip().startswith("[ОШИБКА]"):
                        _reg_ok = False
            except Exception as _rexc:
                _reg_ok = False
                ans = f"Ошибка перегенерации: {type(_rexc).__name__}: {_rexc}"
            finally:
                if mem is not None and hasattr(mem, "unpin"):
                    try:
                        mem.unpin()
                    except Exception:
                        pass
            bus.send({"type": "chat.status", "state": "idle", "detail": "готов"})
            _reg_pkt = {
                "type": "chat.assistant",
                "ok": _reg_ok and bool(str(ans or "").strip()),
                "text": str(ans),
                "brain": f"вариант №{variant}",
                "branch": True,
                "variant": variant,
                "trace": regen_trace,
                "ts": time.time(),
                "channel": message.get("channel") or "text",
                "rid": message.get("rid"),
                "session": str(pinned_sid or getattr(mem, "session", "") or ""),
            }
            try:
                _lcfg = (getattr(core, "_config", None) or {}).get("companion_life") or {}
                from noah.companion_life import CompanionLifeEngine, build_chat_followups
                from noah import DATA_DIR as _data_dir
                _reg_pkt["mood_state"] = CompanionLifeEngine(
                    _data_dir,
                    profile=getattr(core, "_active_profile", lambda: "default")(),
                    config=_lcfg,
                ).mood_snapshot()
                if bool(_lcfg.get("proactive_chat_followups", True)) and str(ans or "").strip():
                    if _reg_ok:
                        _reg_pkt["followups"] = build_chat_followups(text, str(ans))
                    else:
                        _reg_pkt["followups"] = [
                            {"label": "🔁 Повторить запрос", "prompt": str(text)[:300]},
                        ]
            except Exception:
                pass
            bus.send(_reg_pkt)
            return
