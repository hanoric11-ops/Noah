"""Lifecycle coordination for messages entering the main Noah core."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def handle_message(
    core: Any,
    message: dict[str, Any],
    *,
    process_chat_turn: Callable[..., Any],
    process_non_chat_message: Callable[..., Any],
    app_data_dir: Callable[[], Any],
    journal_log: Callable[..., Any],
    path_class: Any,
    datetime_module: Any,
    clip_store_class: Any,
    screen_reader: Callable[..., Any],
) -> Any:
    """Resolve scope, dispatch a message, persist its response, and clean up state.

    The chat and non-chat implementations remain separate runtime ports. This
    function owns only their shared message lifecycle, while ``noah.core``
    keeps the compatibility facade and supplies its historical patch points.
    """
    self = core
    if getattr(self, "_stopped", False):
        return {"ok": False, "stopped": True}

    msg_type = message.get("type", "")
    content = message.get("content", "")
    if msg_type == "chat":
        if content is None:
            content = ""
        elif isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict):
                    text = block.get("text") or block.get("content") or ""
                    if text:
                        parts.append(str(text))
                elif isinstance(block, str) and block:
                    parts.append(block)
            content = "\n".join(parts)
        elif not isinstance(content, str):
            content = str(content)

    # Background services treat an active request differently from idle time.
    self._set_bg_active(True)
    scope = None
    scoped_mgr = getattr(self, "_scoped_mem", None)
    is_default_owner = True

    try:
        result: Any = ""
        try:
            # Keep the optional import and its module-level monkeypatch seam.
            from noah.user_isolation import resolve_memory_scope

            scope = resolve_memory_scope(
                message,
                default_profile=getattr(self, "_profile", "default"),
                data_dir=app_data_dir(),
            )
        except Exception:
            scope = None

        is_default_owner = (
            scope is None
            or (
                scope.tier == "owner"
                and scope.profile == getattr(self, "_profile", "default")
            )
        )

        pinned_sid: str | None = None
        memory = getattr(self, "_memory", None)
        if msg_type == "chat":
            result, chat_early_return = process_chat_turn(
                self,
                message,
                content,
                scope=scope,
                scoped_mgr=scoped_mgr,
                is_default_owner=is_default_owner,
                pinned_sid=pinned_sid,
                memory=memory,
                journal_log=journal_log,
            )
            if chat_early_return:
                return result
        else:
            result = process_non_chat_message(
                self,
                message,
                msg_type,
                content,
                scope,
                scoped_mgr,
                is_default_owner,
                journal_log=journal_log,
                path_class=path_class,
                datetime_module=datetime_module,
                clip_store_class=clip_store_class,
                screen_reader=screen_reader,
            )

        response = result if isinstance(result, dict) else {"status": "unknown"}
        response_text = (
            response.get("content", str(result))
            if isinstance(response, dict)
            else str(result)
        )
        if msg_type != "chat":
            if is_default_owner or scoped_mgr is None:
                self._memory.add("response", response_text, brain="main")
            elif scope is not None and scope.can_write_long_term:
                scoped_mgr.record_turn(scope, "response", response_text, brain="main")
        return result

    except Exception as exc:
        error_msg = f"Ошибка ядра при обработке: {type(exc).__name__}: {exc}"
        if self._journal_file:
            journal_log("ядро", "handle_message_error", detail=error_msg, level="e")
        return {
            "role": "assistant",
            "ok": False,
            "content": f"[ОШИБКА] Не удалось обработать сообщение: {str(exc)[:500]}",
        }
    finally:
        if memory is not None and hasattr(memory, "unpin"):
            try:
                memory.unpin()
            except Exception:
                pass
        self._set_bg_active(False)
