"""Build model-facing chat context, prompt layers, and turn metadata."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChatPrompt:
    messages: list[dict[str, Any]]
    user_for_history: str
    call_kwargs: dict[str, Any]


def build_chat_prompt(
    core: Any,
    message: dict[str, Any],
    content: Any,
    *,
    scope: Any,
    scoped_mgr: Any,
    is_default_owner: bool,
    active_mind: Any,
    pinned_sid: str | None,
) -> ChatPrompt:
    """Assemble scoped history and system context for ``NoahCore._do_chat``."""
    self = core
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
        chat_msgs.append({"role": "system", "content": compact})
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
        _task_guidance = ""
        _sys_prompt = build_system_prompt(
            user_name=_uname,
            fast=_fast_sys,
            language=_act_lang,
        )
        try:
            from noah.core_chat_routing import detect_task_profile, task_profile_guidance
            _task_profile = detect_task_profile(str(content or ""))
            if scope is not None and scope.tier in {"unverified", "verified"}:
                _is_ru_task_lang = str(_act_lang or "").lower().startswith("ru")
                _task_guidance = (
                    "Для этого уровня доступны только ограниченные инструменты. "
                    "Если запрошенное действие нельзя выполнить доступными инструментами, "
                    "прямо объясни ограничение; не обещай выполнение и не утверждай, "
                    "что действие уже выполнено."
                    if _is_ru_task_lang else
                    "This access tier has a restricted set of tools. If the requested action "
                    "cannot be performed with the available tools, state that limitation "
                    "clearly; do not promise or claim that the action was completed."
                )
            else:
                _task_guidance = task_profile_guidance(_task_profile, _act_lang)
            # Keep task-specific safety guidance in its own short system block.
            # Context compression can shorten the main prompt, but should retain this block.
        except Exception:
            pass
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
        if _task_guidance:
            chat_msgs.insert(1, {"role": "system", "content": _task_guidance})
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
    _dc_kw: dict[str, Any] = {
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
    return ChatPrompt(
        messages=chat_msgs,
        user_for_history=user_for_history,
        call_kwargs=_dc_kw,
    )
