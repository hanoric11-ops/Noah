"""Feature handler for the automation bus messages."""
from __future__ import annotations

import json
from typing import Any


def handle_automation(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "automation.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        from noah import DATA_DIR as _data_dir
        from noah.actions.n8n import format_n8n_status, n8n as _n8n_fn
        from noah.remote import effective_remote_port, list_office_files
        from noah.workflow_builder import WorkflowEngine

        auto_extra: dict = {}
        ok = True
        if act.startswith("wf_"):
            eng = WorkflowEngine(_data_dir)
            wf_name = str(message.get("name", "") or "").strip()
            if act == "wf_list":
                wfs = eng.list_workflows()
                auto_extra["workflows"] = wfs
                auto_extra["active_workflow"] = wfs[0] if wfs else None
                msg_out = f"Локальных сценариев: {len(wfs)}"
            elif act == "wf_create_template":
                tpl = str(message.get("template_id") or "system_health_watch").strip()
                wf = eng.create_from_template(tpl, custom_name=wf_name)
                auto_extra["workflows"] = eng.list_workflows()
                auto_extra["active_workflow"] = wf
                ok = wf is not None
                msg_out = f"Создан сценарий из шаблона «{tpl}»: {wf.get('name') if wf else 'ошибка'}."
            elif act == "wf_add_step":
                step_act = str(message.get("action_name") or "brain_ipw").strip()
                step_ttl = str(message.get("step_title") or step_act).strip()
                wf = eng.add_step(wf_name, title=step_ttl, action_name=step_act)
                auto_extra["workflows"] = eng.list_workflows()
                auto_extra["active_workflow"] = wf
                ok = wf is not None
                msg_out = (
                    f"Добавлен шаг «{step_ttl}» в сценарий «{wf.get('name')}»."
                    if wf
                    else f"Сценарий «{wf_name}» не найден — сначала создайте из шаблона."
                )
            elif act == "wf_run":
                res = eng.run_workflow(wf_name, safe_only=True)
                ok = bool(res.get("ok"))
                auto_extra["workflows"] = eng.list_workflows()
                auto_extra["active_workflow"] = eng.get_workflow(wf_name)
                auto_extra["last_run"] = res
                msg_out = str(res.get("summary") or res.get("error") or "Не удалось запустить сценарий.")
            elif act == "wf_export_n8n":
                exp = eng.export_n8n_json(wf_name)
                ok = exp is not None
                if exp is None:
                    msg_out = "Сценарий не найден. Выберите сценарий для экспорта."
                else:
                    auto_extra["n8n_template"] = exp
                    msg_out = "Шаблон n8n готов. Он неактивен и содержит заглушки вместо действий Ноя."
            elif act == "wf_history":
                msg_out = json.dumps(eng.history(limit=10), ensure_ascii=False, indent=2)
            elif act == "wf_delete":
                ok_d = ok = eng.delete_workflow(wf_name)
                wfs = eng.list_workflows()
                auto_extra["workflows"] = wfs
                auto_extra["active_workflow"] = wfs[0] if wfs else None
                msg_out = "Сценарий удалён." if ok_d else f"Сценарий «{wf_name}» не найден."
            elif act == "wf_kanban_board":
                kb = eng.kanban_board()
                auto_extra["kanban"] = kb
                msg_out = f"Канбан-доска: карточек {kb['total']}."
            elif act == "wf_kanban_add":
                kb = eng.kanban_add(
                    str(message.get("title") or wf_name),
                    column=str(message.get("column") or "idea"),
                    note=str(message.get("note") or ""),
                )
                auto_extra["kanban"] = kb
                ok = bool(kb.get("ok"))
                msg_out = "Карточка добавлена на Канбан-доску." if kb.get("ok") else str(kb.get("error") or "Ошибка")
            elif act == "wf_kanban_move":
                kb = eng.kanban_move(str(message.get("card_id") or ""), str(message.get("column") or "plan"))
                auto_extra["kanban"] = kb
                ok = bool(kb.get("ok"))
                msg_out = "Карточка перемещена." if kb.get("ok") else str(kb.get("error") or "Ошибка")
            elif act == "wf_kanban_delete":
                kb = eng.kanban_delete(str(message.get("card_id") or ""))
                auto_extra["kanban"] = kb
                ok = bool(kb.get("ok"))
                msg_out = "Карточка удалена." if kb.get("ok") else str(kb.get("error") or "Ошибка")
            else:
                wfs = eng.list_workflows()
                auto_extra["workflows"] = wfs
                msg_out = json.dumps(wfs, ensure_ascii=False, indent=2)
        elif act == "status":
            msg_out = format_n8n_status()
            try:
                _eng_st = WorkflowEngine(_data_dir)
                _wfs_st = _eng_st.list_workflows()
                auto_extra["workflows"] = _wfs_st
                auto_extra["active_workflow"] = _wfs_st[0] if _wfs_st else None
                auto_extra["kanban"] = _eng_st.kanban_board()
            except Exception:
                pass
        elif act in ("setup", "workflows", "executions", "rules", "add_rule", "delete_rule", "trigger_rule"):
            msg_out = _n8n_fn(
                action=act,
                active=None if act == "workflows" else True,
                workflow_id=str(message.get("workflow_id", "") or ""),
                name_or_id=str(message.get("name", "") or ""),
                trigger=str(message.get("trigger", "manual") or "manual"),
                action_name=str(message.get("action_name", "") or ""),
                mode=str(message.get("mode", "start") or "start"),
            )
        elif act == "office_list":
            files = list_office_files()
            msg_out = f"Локальных офисных файлов: {len(files)}\n" + "\n".join(
                f"• {f['name']} ({f['kind']})" for f in files
            )
        else:
            port = effective_remote_port(core._config)
            url = f"http://127.0.0.1:{port}/office"
            auto_extra["office_url"] = url
            _rem_srv = getattr(core, "_remote_srv", None)
            _port_open = bool(getattr(_rem_srv, "_http", None) is not None)
            if not _port_open:
                import socket as _sock
                try:
                    with _sock.create_connection(("127.0.0.1", port), timeout=0.2):
                        _port_open = True
                except Exception:
                    _port_open = False
            auto_extra["office_ready"] = _port_open
            if _port_open:
                msg_out = f"Веб-офис Univer и локальные вебхуки: {url}"
            else:
                msg_out = (
                    f"Веб-офис Univer ({url}) сейчас не запущен: включите "
                    "«Удалённый пульт / Веб-офис» в Настройках и повторите."
                )
        bus.send({"type": "automation.result", "ok": ok, "action": act, "message": msg_out, **auto_extra})
        return
