"""Protocol handlers for non-chat requests entering NoahCore."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def process_non_chat_message(
    self: Any,
    message: dict,
    msg_type: str,
    content: Any,
    scope: Any,
    scoped_mgr: Any,
    is_default_owner: bool,
    *,
    journal_log: Callable[..., Any],
    path_class: Any,
    datetime_module: Any,
    clip_store_class: Any,
    screen_reader: Callable[..., Any],
) -> Any:
    """Handle mind/tool/file/supervisor protocol messages without owning dispatch state."""
    Path = path_class
    datetime = datetime_module
    ClipStore = clip_store_class
    whats_on_screen = screen_reader
    result: Any = ""
    if msg_type == "mind" and isinstance(content, dict):
        if scope is not None and scope.tier == "unverified":
            result = {"status": "denied",
                      "message": "Команды Разума недоступны в гостевом режиме."}
        elif is_default_owner or scoped_mgr is None:
            if self._mind is None:
                result = {"status": "error", "message": "Разум недоступен"}
            else:
                try:
                    result = self._mind.mind_action(
                        str(content.get("action", "status")),
                        **{k: v for k, v in content.items() if k != "action"})
                except Exception as exc:
                    result = {"status": "error", "message": str(exc)[:300]}
        else:
            act_name = str(content.get("action", "status")).lower()
            if act_name in ("evolve_on", "evolve_off", "approve_idea",
                            "reject_idea", "done_idea", "run_module", "review_now"):
                result = {"status": "denied",
                          "message": "Управление саморазвитием доступно только владельцу."}
            else:
                u_mind = scoped_mgr.get_mind(scope)
                if u_mind is None:
                    result = {"status": "error", "message": "Разум недоступен"}
                else:
                    try:
                        result = u_mind.mind_action(
                            act_name,
                            **{k: v for k, v in content.items() if k != "action"})
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)[:300]}

        if is_default_owner or scoped_mgr is None:
            self._memory.add("mind_call",
                             f"{content.get('action', 'status')}({content.get('id', '')})",
                             brain="mind")
        elif scope is not None and scope.can_write_long_term:
            scoped_mgr.record_turn(
                scope, "mind_call",
                f"{content.get('action', 'status')}({content.get('id', '')})",
                brain="mind",
            )

    elif msg_type == "tool" and isinstance(content, dict):
        tool_name = str(content.get("name", "") or "")
        tool_args = dict(content.get("arguments", {}) or {})
        _denied_tool = False
        if scope is not None and scope.tier == "unverified":
            if tool_name not in {"web_search", "get_weather", "list_skills"}:
                _denied_tool = True
                result = {"status": "denied",
                          "message": "Инструмент недоступен в гостевом режиме."}
        elif scope is not None and scope.tier == "verified":
            if tool_name not in {"web_search", "get_weather", "list_skills", "job_search"}:
                _denied_tool = True
                result = {"status": "denied",
                          "message": "Инструмент доступен только владельцу."}
            elif tool_name == "job_search":
                tool_args["profile"] = scope.profile

        if not _denied_tool:
            if tool_name == "job_search" and scope is not None and not tool_args.get("profile"):
                tool_args["profile"] = scope.profile
            if tool_name in self._handlers:
                result = self._handlers[tool_name](**tool_args)
            elif self._action_execute is not None:
                # v0.29.8: прямые tool-запросы шины (панель) идут в
                # реестр действий — раньше всё падало в «Неизвестный
                # инструмент», и панель не могла выполнить НИЧЕГО.
                out = str(self._action_execute(tool_name, tool_args))
                if out.startswith("Неизвестное действие"):
                    result = {"status": "error", "message": out}
                else:
                    result = {"status": "ok", "result": out}
            else:
                result = {"status": "error", "message": f"Неизвестный инструмент: {tool_name}"}

        if is_default_owner or scoped_mgr is None:
            self._memory.add(
                "tool_call",
                f"{tool_name}(arguments={tool_args})",
                brain="main"
            )
            self._memory.add("tool_response", str(result), brain="main")
        elif scope is not None and scope.can_write_long_term:
            scoped_mgr.record_turn(scope, "tool_call", f"{tool_name}(arguments={tool_args})", brain="main")
            scoped_mgr.record_turn(scope, "tool_response", str(result), brain="main")

    elif msg_type == "cores.status":
        try:
            from noah.core_cores_runtime import cores_status_payload

            result = cores_status_payload(
                content,
                kernel_manager=getattr(self, "_kernel_manager", None),
            )
        except Exception as exc:
            result = {"status": "error", "message": f"cores.status: {exc}"}

    elif msg_type == "cores.control":
        try:
            if scope is not None and scope.tier != "owner":
                result = {"status": "denied", "message": "Операция cores.control доступна только владельцу."}
            else:
                name = str((content or {}).get("name") or "").strip().lower()
                op = str((content or {}).get("op") or "status").strip().lower()
                allowed_names = {"main", "supervisor", "selfdev", "usage", "gateway", "index", "voice", "remote"}
                allowed_ops = {"status", "start", "stop", "restart", "ensure_running"}
                if name not in allowed_names:
                    result = {"status": "error", "message": f"cores.control: unknown kernel '{name}'"}
                elif op not in allowed_ops:
                    result = {"status": "error", "message": f"cores.control: unsupported op '{op}'"}
                else:
                    km = getattr(self, "_kernel_manager", None)
                    if km is None:
                        result = {"status": "error", "message": "cores.control: kernel manager unavailable"}
                    else:
                        result = km.control_kernel(name, op)
                        if isinstance(result, dict):
                            result.setdefault("status", "ok" if result.get("ok") else "error")
                            result.setdefault("type", "cores.control")
        except Exception as exc:
            result = {"status": "error", "message": f"cores.control: {exc}"}

    elif msg_type in ("vision", "file", "clipboard", "supervisor.host_add", "supervisor.host_remove", "cores.control") and scope is not None and scope.tier != "owner":
        result = {"status": "denied",
                  "message": f"Операция «{msg_type}» доступна только владельцу."}

    elif msg_type == "vision":
        image_path = content.get("image_path", "")
        prompt_vision = content.get("prompt", "")

        result = ""
        if image_path:
            try:
                result = whats_on_screen(prompt_vision or "Опиши изображение:")
            except Exception as exc:
                if self._journal_file:
                    journal_log("ядро", "error_router_vision",
                               detail=f"Ошибка vision: {exc}", level="e")
                result = "[ОШИБКА] Модель зрения недоступна или произошла ошибка."

        self._memory.add("vision_prompt", prompt_vision)
        self._memory.add("vision_result", result, brain="main")

    elif msg_type == "file":
        file_action = content.get("action", "")
        file_path = content.get("path", "")

        if file_action == "find_first":
            try:
                p = Path(file_path)
                first_file = next(p.iterdir(), None)
                result = {
                    "status": "ok" if first_file else "empty",
                    "path": str(first_file) if first_file else None,
                    "name": first_file.name if first_file else None
                }
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

        elif file_action == "search":
            search_text = content.get("text", "")
            limit = content.get("limit", 10)
            try:
                idx = self._get_fileindex()
                files = idx.search(search_text, limit=limit)
                result = {
                    "status": "ok",
                    "files": [{"path": f["path"], "name": f.get("name", "")} for f in files],
                    "count": len(files)
                }
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

        elif file_action == "read":
            try:
                path = Path(file_path)
                content_text = path.read_text(encoding="utf-8")
                result = {
                    "status": "ok",
                    "content": content_text,
                    "path": str(path)
                }
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

        elif file_action == "write":
            p = Path(file_path)
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content.get("text", ""), encoding="utf-8")
                result = {"status": "ok", "path": str(p)}
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

        elif file_action == "copy_path":
            source = content.get("source", "")
            dest = content.get("dest", "")
            try:
                Path(source).replace(Path(dest))
                result = {"status": "ok", "copied": str(source)}
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

        elif file_action == "list_dir":
            try:
                p = Path(file_path)
                entries = []
                for item in p.iterdir():
                    stat = item.stat()
                    entries.append({
                        "name": item.name,
                        "path": str(item),
                        "size": stat.st_size,
                        "is_dir": item.is_dir(),
                        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                    })
                result = {"status": "ok", "entries": entries}
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

        else:
            result = {"status": "unknown_action", "action": file_action}

    elif msg_type == "clipboard":
        store = ClipStore(str(self._cliplog_path))

        action = content.get("action", "")

        if action == "recent":
            limit = content.get("limit", 10)
            clips = store.recent(limit=int(limit))
            result = {"status": "ok", "clips": clips}

        elif action == "restore_previous":
            before_text = content.get("before", "")
            prev = store.previous(before_text)
            if prev:
                store.add(prev["text"])
                self._memory.add(
                    "clipboard_restore",
                    "Восстановлен текст из истории клипборда",
                    brain="main"
                )
                result = {"status": "ok", "restored": prev}
            else:
                result = {"status": "empty"}

        elif action == "add":
            text = content.get("text", "")
            if store.add(text):
                result = {"status": "added"}
            else:
                result = {"status": "ignored"}

        else:
            result = {"status": "unknown_action"}

    # Изменения whitelist host — через Надзирателя, с аудитом (кто/когда/host/действие).
    # host/who могут идти как на верхнем уровне, так и в content.
    elif msg_type in ("supervisor.host_add", "supervisor.host_remove"):
        if isinstance(content, dict):
            host = str(content.get("host", "") or "")
            who = str(content.get("who", message.get("who", "")) or "")
        else:
            host = str(message.get("host", "") or "")
            who = str(message.get("who", "") or "")
        if self._supervisor is None:
            result = {"status": "error", "message": "Страж недоступен"}
        else:
            try:
                from noah.supervisor import (add_allowed_host,
                                              get_allowed_hosts,
                                              remove_allowed_host,
                                              verify_whitelist_integrity)
                if msg_type == "supervisor.host_add":
                    r = add_allowed_host(host, who=who)
                else:
                    r = remove_allowed_host(host, who=who)
                result = {"status": "ok" if r.get("ok") else "error",
                          "message": r.get("error", ""),
                          "host": host,
                          "hosts": get_allowed_hosts(),
                          "integrity": verify_whitelist_integrity()}
            except Exception as exc:
                result = {"status": "error",
                          "message": f"{type(exc).__name__}: {exc}"}
            self._memory.add("supervisor_host_change",
                             f"{msg_type} host={host} by={who}",
                             brain="mind")

    elif msg_type == "supervisor.adapt":
        try:
            from noah.supervisor import (
                adapt_whitelist_from_config,
                get_allowed_hosts,
                get_recent_whitelist_blocks,
                verify_whitelist_integrity,
            )
            rep = adapt_whitelist_from_config(who=str(message.get("who") or "panel_adapt"))
            result = {
                "status": "ok" if rep.get("ok") else "error",
                "message": rep.get("summary", ""),
                "report": rep,
                "hosts": get_allowed_hosts(),
                "integrity": verify_whitelist_integrity(),
                "recent_blocks": get_recent_whitelist_blocks(15),
            }
        except Exception as exc:
            result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

    elif msg_type == "supervisor.set_auto_adapt":
        try:
            from noah.supervisor import (
                adapt_whitelist_from_config,
                get_allowed_hosts,
                set_auto_adapt_enabled,
                verify_whitelist_integrity,
            )
            enabled = bool(message.get("enabled", True))
            r = set_auto_adapt_enabled(enabled, who=str(message.get("who") or "panel"))
            rep = adapt_whitelist_from_config(who="auto_adapt_enable") if (r.get("ok") and enabled) else None
            result = {
                "status": "ok" if r.get("ok") else "error",
                "message": (rep.get("summary") if rep else r.get("error", "")),
                "auto_adapt": bool(enabled and r.get("ok")),
                "hosts": get_allowed_hosts(),
                "integrity": verify_whitelist_integrity(),
            }
        except Exception as exc:
            result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

    elif msg_type == "supervisor.set_allow_all_safe":
        try:
            from noah.supervisor import (
                get_allowed_hosts,
                set_allow_all_safe_sites,
                verify_whitelist_integrity,
            )
            enabled = bool(message.get("enabled", False))
            r = set_allow_all_safe_sites(enabled, who=str(message.get("who") or "panel"))
            result = {
                "status": "ok" if r.get("ok") else "error",
                "message": (
                    "Доступ ко всем безопасным сайтам включён (фишинг и опасные зоны по-прежнему блокируются)."
                    if (enabled and r.get("ok"))
                    else (r.get("error") or "Доступ ограничен белым списком и доверенными семействами.")
                ),
                "allow_all_safe_sites": bool(enabled and r.get("ok")),
                "hosts": get_allowed_hosts(),
                "integrity": verify_whitelist_integrity(),
            }
        except Exception as exc:
            result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

    elif msg_type == "supervisor.assess_host":
        try:
            from noah.supervisor import assess_host_safety
            target = str(message.get("host") or content or "").strip()
            v = assess_host_safety(target)
            result = {"status": "ok", "verdict": v}
        except Exception as exc:
            result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

    else:
        result = {"role": "assistant",
                 "content": f"Тип сообщения не поддерживается: {msg_type}"}

    return result
