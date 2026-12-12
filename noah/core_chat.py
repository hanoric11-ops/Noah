"""Conversational turn orchestration for the main Noah core."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def process_chat_turn(
    self: Any,
    message: dict[str, Any],
    content: Any,
    *,
    scope: Any,
    scoped_mgr: Any,
    is_default_owner: bool,
    pinned_sid: str | None,
    memory: Any,
    journal_log: Callable[..., Any],
) -> tuple[Any, bool]:
    """Run a chat turn; the boolean marks the original early-return case."""
    result: Any = ""
    _mem_obj = memory
    _msg_atts = message.get("attachments") or []
    if not str(content or "").strip() and not _msg_atts:
        _empty_res: dict = {
            "role": "assistant",
            "content": "Напишите вопрос или прикрепите файл — я готова помочь.",
            "ok": False,
        }
        _req_esid = str(message.get("session") or getattr(_mem_obj, "session", "") or "").strip()
        if _req_esid:
            _empty_res["session"] = _req_esid
        return _empty_res, True
    if (is_default_owner or scoped_mgr is None) and _mem_obj is not None:
        _req_sid = str(message.get("session") or "").strip()
        if _req_sid and not (
            hasattr(_mem_obj, "session_belongs_to_other_profile")
            and _mem_obj.session_belongs_to_other_profile(_req_sid)
        ):
            try:
                _mem_obj.session = _req_sid
            except Exception:
                pass
        try:
            pinned_sid = _mem_obj.pin(_req_sid or None) if hasattr(_mem_obj, "pin") else getattr(_mem_obj, "session", None)
        except Exception:
            pinned_sid = getattr(_mem_obj, "session", None)
    if getattr(self, "_mind", None) is not None and hasattr(self._mind, "mark_user_activity"):
        self._mind.mark_user_activity()
    # Выбираем изолированные память и разум для активного scope пользователя
    if is_default_owner or scoped_mgr is None:
        active_mind = self._mind
    else:
        active_mind = scoped_mgr.get_mind(scope) if scope.can_read_long_term else None

    # Быстрый путь отчёта Надзирателя / личных команд / Mind пропускается,
    # если к сообщению прикреплены файлы — вложения всегда анализируются моделью.
    _low_q = str(content or "").strip().lower().replace("ё", "е")
    _sup_fast = (
        is_default_owner
        and not _msg_atts
        and _low_q in (
            "отчет надзирателя", "покажи отчет надзирателя",
            "сформируй отчет надзирателя", "статус надзирателя",
        )
    )
    if _sup_fast:
        mind_reply = self._supervisor_report_text()
    elif not _msg_atts and is_default_owner:
        mind_reply = self._personal_chat_fast(str(content or ""))
        if mind_reply is None:
            mind_reply = self._mind_preprocess(str(content or ""))
    elif not _msg_atts and active_mind is not None:
        try:
            mind_reply = active_mind.preprocess(str(content or ""))
        except Exception:
            mind_reply = None
    else:
        mind_reply = None

    # NeMo Guardrails: защита внешних каналов, гостей и косвенных инъекций
    if mind_reply is None:
        try:
            _hcfg = (self._config or {}).get("helix") or {}
            _gmode = str(_hcfg.get("guardrails_mode", "standard") or "standard")
            _ch_name = str(message.get("channel") or "chat").lower()
            _untrusted_ch = (not is_default_owner) or (_ch_name in ("telegram", "discord", "a2a", "email"))
            if _hcfg.get("block_jailbreaks", True) and _gmode != "off" and (_untrusted_ch or _gmode == "strict"):
                from noah.helix.guardrails import check_input as _hx_check_input
                _gv = _hx_check_input(
                    str(content or ""),
                    tier=scope.tier if scope is not None else "owner",
                    channel=_ch_name,
                    mode=_gmode,
                    external_context=_untrusted_ch,
                )
                if _gv.blocked:
                    journal_log("безопасность", "helix_guardrail_block",
                                detail=f"{_ch_name}:{_gv.category} ({','.join(_gv.matched_rules)})")
                    try:
                        from noah.helix.traces import get_trace_recorder
                        if _hcfg.get("trace_enabled", True):
                            get_trace_recorder().record(
                                channel=_ch_name,
                                tier=scope.tier if scope is not None else "owner",
                                prompt_text=str(content or ""),
                                guardrail_flags=_gv.matched_rules,
                                status="blocked",
                                error_detail="; ".join(_gv.reasons),
                            )
                    except Exception:
                        pass
                    mind_reply = (
                        f"Запрос отклонён защитой NeMo Guardrails ({_gv.category}): "
                        + ("; ".join(_gv.reasons) or "обнаружена попытка обхода инструкций.")
                    )
        except Exception:
            pass

    # Автономный режим Planner + AgentPool для явных агентных/многошаговых целей
    if mind_reply is None and is_default_owner and not (message.get("attachments") or []):
        _use_pool, _pool_goal = self._should_use_agent_pool(str(content or ""), message)
        if _use_pool and _pool_goal:
            mind_reply = self._run_agent_pool_in_chat(
                _pool_goal,
                profile=scope.profile if scope is not None else self._profile,
                tier=scope.tier if scope is not None else "owner",
            )

    # Авто-извлечение предпочтений и привычек из живых фраз владельца
    if is_default_owner and self._personal is not None:
        try:
            from noah.personal import extract_prefs_from_text
            _auto_prefs = extract_prefs_from_text(str(content or "")[:2000])
            if _auto_prefs:
                _added_any = False
                for _cat, _val in _auto_prefs:
                    if self._personal.prefs_add(_cat, _val, profile=self._profile):
                        _added_any = True
                        self._sync_pref_to_mind(_cat, _val)
                if _added_any and getattr(self, "_bus", None) is not None:
                    self._bus.send({
                        "type": "personal.list",
                        "kind": "prefs",
                        "items": self._personal.prefs_list(profile=self._profile),
                    })
                    self._bus.send(self._stats_payload())
        except Exception:
            pass

    if mind_reply:
        result = {"role": "assistant", "content": mind_reply}
        if pinned_sid:
            result["session"] = pinned_sid
        if is_default_owner or scoped_mgr is None:
            self._memory.add("user", content, session=pinned_sid)
            self._memory.add("assistant", mind_reply, brain="mind", session=pinned_sid)
        else:
            scoped_mgr.record_turn(scope, "user", str(content or ""))
            scoped_mgr.record_turn(scope, "assistant", mind_reply, brain="mind")
    else:
        cm = self._config["memory"]["context_messages"]
        if is_default_owner or scoped_mgr is None:
            raw_msgs = self._memory.context(limit=cm, session=pinned_sid)
        else:
            raw_msgs = scoped_mgr.get_context_history(scope, limit=cm)
        formatted = [
            {"role": m["role"], "content": m["content"]}
            for m in raw_msgs
        ]
        if len(formatted) > cm:
            split = max(1, cm - 4)  # минимум 4 сообщения — свежие
            old_msgs = formatted[:split]
            recent_msgs = formatted[split:]
            compact = self._summarize_history(old_msgs)
        else:
            compact = None
            recent_msgs = formatted
        history = recent_msgs
        # Вложения чата (изображения/документы/файлы)
        attachments = message.get("attachments") or []
        att_ctx, att_labels = self._extract_attachments_context(
            attachments, question=str(content or "")
        )
        user_for_model = str(content or "")
        if att_ctx:
            try:
                from noah.helix.guardrails import sanitize_untrusted_text
                att_ctx = sanitize_untrusted_text(att_ctx)
            except Exception:
                pass
            user_for_model = (
                f"{user_for_model}\n\n[Прикреплённые файлы]\n{att_ctx}"
                if user_for_model.strip()
                else f"Проанализируй прикреплённые файлы.\n\n[Прикреплённые файлы]\n{att_ctx}"
            )
        user_for_history = (
            f"{str(content or '').strip()} [Вложения: {', '.join(att_labels)}]".strip()
            if att_labels else str(content or "")
        )

        chat_msgs = []
        if compact:
            chat_msgs.append({"role": "system",
                              "content": compact})
        chat_msgs = chat_msgs + history + [{"role": "user", "content": user_for_model}]
        # Долговременные факты + граф знаний строго в scope пользователя
        if is_default_owner:
            kn = self._mind_context(str(content or ""))
        elif active_mind is not None and scope is not None and scope.can_read_long_term:
            try:
                kn = active_mind.context_block(str(content or ""))
            except Exception:
                kn = None
        else:
            kn = None
        if kn:
            chat_msgs.insert(0, {"role": "system", "content": kn})
        elif scope is not None and not scope.can_read_long_term:
            chat_msgs.insert(0, {
                "role": "system",
                "content": (
                    "Гостевой режим (unverified): долговременная память и "
                    "личные данные владельца недоступны. Отвечай только в "
                    "рамках текущего вопроса, не раскрывая личные сведения."
                ),
            })
        # Активная карточка личности:
        # прикладываем к главному системному промпту (messages[0]),
        # чтобы личность не терялась при длинном контексте.
        _pb = ""
        if scope is None or scope.tier != "unverified":
            try:
                from noah import personas as _personas_mod
                _fast_p = bool(
                    ((self._config.get("brains") or {}).get("local") or {}).get("fast", True)
                )
                _pb = _personas_mod.persona_block(fast=_fast_p) or ""
            except Exception:
                _pb = ""
        # v0.32.2: релевантные системные навыки SKILL.md
        sk = self._skills_context(str(content or ""))
        if sk:
            chat_msgs.insert(0, {"role": "system", "content": sk})
        # v0.33.18: мобильный ассистент — адаптация под телефон
        _ch_low = str(message.get("channel", "")).lower()
        if _ch_low in ("mobile", "phone"):
            chat_msgs.insert(0, {"role": "system", "content":
                "Ты ассистент Ноя, который отвечает на телефоне. "
                "Отвечай кратко и по делу (3-5 предложений, без "
                "воды), предложи быстрые следующие действия, если "
                "полезно. Пользователь на телефоне — учти это."})
        elif _ch_low == "voice":
            chat_msgs.insert(0, {"role": "system", "content":
                "Запрос задан голосом — твой ответ будет сразу "
                "озвучен вслух. Отвечай живо, разговорно и кратко "
                "(1–4 предложения), без блоков кода ```, таблиц, "
                "длинных списков и голых ссылок URL; если нужно "
                "дать большой вывод или код — кратко перескажи суть."})

        # Привычки и предпочтения пользователя из PersonalStore
        _prefs_ctx = ""
        if (is_default_owner or (scope is not None and scope.can_read_long_term)) and self._personal is not None:
            try:
                _pref_prof = self._profile if is_default_owner else scope.profile
                _prefs_ctx = self._personal.prefs_context_block(profile=_pref_prof)
            except Exception:
                _prefs_ctx = ""

        # Главный системный промпт Ноя (язык профиля/UI, правила инструментов, дата, личность)
        try:
            from noah.prompts import build_system_prompt
            _fast_sys = bool(
                ((self._config.get("brains") or {}).get("local") or {}).get("fast", True)
            )
            _uname = "" if (scope is not None and not scope.can_read_long_term) else self._profile_user_name()
            _act_lang = self._active_language()
            _sys_prompt = build_system_prompt(
                user_name=_uname,
                fast=_fast_sys,
                language=_act_lang,
            )
            try:
                _profs = ((self._config.get("profiles") or {}).get("data") or {})
                _ucity = str(((_profs.get(self._profile) or {}).get("user_city")) or "").strip()
                if _ucity and (scope is None or scope.can_read_long_term):
                    if _act_lang == "ru":
                        _sys_prompt += f"\nГород пользователя по умолчанию: {_ucity}."
                    else:
                        _sys_prompt += f"\nDefault user city: {_ucity}."
            except Exception:
                pass
            if _prefs_ctx:
                _sys_prompt += f"\n\n{_prefs_ctx}"
            if _pb:
                _sys_prompt += f"\n\n{_pb}"
            chat_msgs.insert(0, {"role": "system", "content": _sys_prompt})
        except Exception:
            if _prefs_ctx:
                chat_msgs.insert(0, {"role": "system", "content": _prefs_ctx})
            if _pb:
                chat_msgs.insert(0, {"role": "system", "content": _pb})

        # Прокси-сжатие контекста под num_ctx
        scope_prof = scope.profile if scope is not None else None
        scope_tier = scope.tier if scope is not None else None
        compressor = getattr(self, "_context_compressor", None)
        if compressor is not None:
            try:
                from noah.context_manager import ContextBudget
                if scope_tier == "unverified":
                    _t_cnt = 3
                elif scope_tier == "verified":
                    _t_cnt = 4
                else:
                    _t_cnt = min(24, len(getattr(self, "_tools_schema", []) or []))
                budget = ContextBudget.from_config(
                    self._config,
                    tools_count=_t_cnt,
                )
                chat_msgs, _cstats = compressor.prepare_with_budget(
                    chat_msgs, budget=budget, query=str(content or ""),
                )
            except Exception:
                pass

        import inspect as _insp_dc
        _dc_kw: dict = {
            "scope_profile": scope_prof,
            "scope_tier": scope_tier,
            "has_attachments": bool(att_ctx),
        }
        try:
            _dc_params = _insp_dc.signature(self._do_chat).parameters
            if "bus_rid" in _dc_params and message.get("rid"):
                _dc_kw["bus_rid"] = str(message.get("rid"))
            if "bus_session" in _dc_params and pinned_sid:
                _dc_kw["bus_session"] = str(pinned_sid)
        except Exception:
            pass
        response = self._do_chat(chat_msgs, **_dc_kw)

        if isinstance(response, str):
            response = {"role": "assistant", "content": response}
        if isinstance(response, dict) and pinned_sid and "session" not in response:
            response["session"] = pinned_sid

        result = response
        _ans_txt = str(response.get("content", "") or "")
        _is_bad_turn = (
            bool(response.get("cancelled"))
            or (response.get("ok") is False)
            or _ans_txt.lstrip().startswith("[ОШИБКА]")
        )
        if not _is_bad_turn:
            if is_default_owner or scoped_mgr is None:
                self._memory.add("user", user_for_history, session=pinned_sid)
                self._memory.add("assistant", _ans_txt,
                                 brain="main", session=pinned_sid)
            else:
                scoped_mgr.record_turn(scope, "user", user_for_history)
                scoped_mgr.record_turn(scope, "assistant", _ans_txt,
                                       brain="main")

            # Авто-извлечение явных фактов/триплетов в граф знаний
            if active_mind is not None and (scope is None or scope.can_write_long_term):
                try:
                    active_mind.cognify_turn(str(content or ""))
                except Exception:
                    pass

    return result, False
