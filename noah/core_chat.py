"""Conversational turn orchestration for the main Noah core."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from noah.core_chat_preflight import prepare_chat_preflight
from noah.core_chat_prompt import build_chat_prompt


def _record_exchange(memory: Any, question: Any, answer: str, *, brain: str, session: str | None) -> None:
    add_exchange = getattr(memory, "add_exchange", None)
    if callable(add_exchange):
        add_exchange(question, answer, brain=brain, session=session)
    else:
        memory.add("user", question, session=session)
        memory.add("assistant", answer, brain=brain, session=session)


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

    preflight = prepare_chat_preflight(
        self,
        message,
        content,
        scope=scope,
        scoped_mgr=scoped_mgr,
        is_default_owner=is_default_owner,
        has_attachments=_msg_atts,
        journal_log=journal_log,
    )
    active_mind = preflight.active_mind
    mind_reply = preflight.mind_reply

    if mind_reply:
        result = {"role": "assistant", "content": mind_reply}
        if pinned_sid:
            result["session"] = pinned_sid
        if is_default_owner or scoped_mgr is None:
            _record_exchange(_mem_obj, content, mind_reply, brain="mind", session=pinned_sid)
        else:
            scoped_mgr.record_turn(scope, "user", str(content or ""))
            scoped_mgr.record_turn(scope, "assistant", mind_reply, brain="mind")
    else:
        prepared = build_chat_prompt(
            self,
            message,
            content,
            scope=scope,
            scoped_mgr=scoped_mgr,
            is_default_owner=is_default_owner,
            active_mind=active_mind,
            pinned_sid=pinned_sid,
        )
        response = self._do_chat(prepared.messages, **prepared.call_kwargs)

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
                _record_exchange(_mem_obj, prepared.user_for_history, _ans_txt, brain="main", session=pinned_sid)
            else:
                scoped_mgr.record_turn(scope, "user", prepared.user_for_history)
                scoped_mgr.record_turn(scope, "assistant", _ans_txt,
                                       brain="main")

            # Авто-извлечение явных фактов/триплетов в граф знаний
            if active_mind is not None and (scope is None or scope.can_write_long_term):
                try:
                    active_mind.cognify_turn(str(content or ""))
                except Exception:
                    pass

    return result, False
