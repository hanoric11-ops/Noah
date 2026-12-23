"""Feature handler for the search agents bus messages."""
from __future__ import annotations

import json
import os
from typing import Any


def handle_search_agents(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "search_agents.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        msg_out = ""
        res_ok = True
        result_scope = {}
        if act == "fts_search":
            q_fts = str(message.get("query", "") or "").strip()
            if not q_fts:
                res_ok = False
                msg_out = "Введите поисковый запрос для полнотекстового поиска (FTS5)."
            else:
                idx = core._get_fileindex()
                items = idx.search_content(q_fts, limit=15)
                msg_out = (
                    f"FTS5-поиск ({len(items)}):\n" + "\n".join(
                        f"• {it.get('name')} — {it.get('path')}"
                        + (f"\n  {it.get('snippet')}" if it.get("snippet") else "")
                        for it in items
                    )
                ) if items else "Совпадений не найдено."
        elif act == "ingest_doc":
            p = str(message.get("path", "") or "").strip()
            if not p:
                res_ok = False
                msg_out = "Укажите путь к документу (.md/.txt/.docx/.pdf)."
            elif not os.path.isfile(p):
                res_ok = False
                msg_out = f"Файл не найден: {p}"
            elif core._mind is None:
                res_ok = False
                msg_out = "Мозг/память Ноя сейчас не инициализирована."
            else:
                res = core._mind.mind_action("ingest_doc", path=p)
                msg_out = f"Индексация документа: {json.dumps(res, ensure_ascii=False)}"
        elif act == "browser_status":
            from noah.actions.browser_use import browser_available
            msg_out = browser_available()
        elif act == "browser_install":
            from noah.actions.browser_use import browser_install
            msg_out = browser_install()
        elif act == "browser_search":
            from noah.actions.browser_use import browser_search
            q = str(message.get("query", "") or "").strip()
            msg_out = browser_search(q) if q else "Укажите задачу для автономного браузера в поле запроса."
        elif act == "cli_discover":
            from noah.cli_hands import CLIHands
            rows = CLIHands().discover_installed_clis()
            msg_out = f"Найдено CLI-утилит ({len(rows)}):\n" + "\n".join(
                f"• {r['app']} — {r['executable']}" for r in rows
            )
        elif act == "gui_observe":
            from noah.gui_agent import GUIAgent
            msg_out = json.dumps(GUIAgent().observe(), ensure_ascii=False, indent=2)
        elif act == "skill_suggest":
            from noah.skill_forge import SkillForge
            turns = core._memory.context(limit=8) if hasattr(core, "_memory") else []
            ok_s, draft, err = SkillForge().suggest_from_session(turns)
            msg_out = draft.markdown if ok_s and draft else err
        elif act in ("rag_add_folder", "rag_sync", "rag_list", "rag_query", "rag_remove"):
            from noah import DATA_DIR as _data_dir
            from noah.folder_rag_profiles import open_profile_rag
            profile = str(core._active_profile() or "default")
            result_scope["profile"] = profile
            with open_profile_rag(_data_dir, profile) as rag:
                fp = str(message.get("path", "") or "").strip()
                q_rag = str(message.get("query", "") or "").strip()
                if act == "rag_add_folder":
                    msg_out = json.dumps(rag.index_folder(fp), ensure_ascii=False, indent=2) if fp else "Укажите путь к папке."
                elif act == "rag_sync":
                    msg_out = json.dumps(rag.sync_all(), ensure_ascii=False, indent=2)
                elif act == "rag_list":
                    msg_out = json.dumps({"stats": rag.stats(), "folders": rag.list_folders()}, ensure_ascii=False, indent=2)
                elif act == "rag_remove":
                    ok_rm = rag.remove_folder(fp)
                    msg_out = "Папка удалена из RAG." if ok_rm else "Папка не найдена."
                else:
                    msg_out = json.dumps(rag.query(q_rag, folder_filter=fp), ensure_ascii=False, indent=2) if q_rag else "Укажите вопрос для поиска по папкам."
        elif act in ("code_inspect", "code_plan", "code_check"):
            from noah.code_agent import inspect_workspace, plan_coding_task, run_workspace_checks
            raw_p = str(message.get("path", "") or ".").strip() or "."
            q_task = str(message.get("query", "") or "").strip()
            if os.path.isfile(raw_p):
                root_p = os.path.dirname(os.path.abspath(raw_p)) or "."
                if act == "code_plan" and os.path.basename(raw_p) not in q_task:
                    q_task = (f"Файл {os.path.basename(raw_p)}: {q_task}".strip(": "))
            else:
                root_p = raw_p
            if act == "code_plan":
                msg_out = json.dumps(plan_coding_task(root_p, q_task), ensure_ascii=False, indent=2)
            elif act == "code_check":
                msg_out = json.dumps(run_workspace_checks(root_p, checks=("git_status", "git_diff")), ensure_ascii=False, indent=2)
            else:
                msg_out = json.dumps(inspect_workspace(root_p), ensure_ascii=False, indent=2)
        bus.send({"type": "search_agents.result", "ok": res_ok, "action": act, "message": msg_out, **result_scope})
        return
