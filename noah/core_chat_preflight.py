"""Pre-model shortcuts, access checks, and lightweight chat policies."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChatPreflight:
    active_mind: Any
    mind_reply: Any


def prepare_chat_preflight(
    core: Any,
    message: dict[str, Any],
    content: Any,
    *,
    scope: Any,
    scoped_mgr: Any,
    is_default_owner: bool,
    has_attachments: Any,
    journal_log: Callable[..., Any],
) -> ChatPreflight:
    """Resolve an early reply and the Mind selected for this chat scope."""
    self = core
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
        and not has_attachments
        and _low_q in (
            "отчет надзирателя", "покажи отчет надзирателя",
            "сформируй отчет надзирателя", "статус надзирателя",
        )
    )
    if _sup_fast:
        mind_reply = self._supervisor_report_text()
    elif not has_attachments and is_default_owner:
        mind_reply = self._personal_chat_fast(str(content or ""))
        if mind_reply is None:
            mind_reply = self._mind_preprocess(str(content or ""))
    elif not has_attachments and active_mind is not None:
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

    return ChatPreflight(active_mind=active_mind, mind_reply=mind_reply)
