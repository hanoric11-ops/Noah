"""Действия Блока 4: Workflow Builder, Folder RAG и Code Agent."""
from __future__ import annotations

import json

from noah import DATA_DIR
from noah.actions.registry import Action, register


def workflow_builder(
    action: str = "list",
    workflow_id: str = "",
    template_id: str = "",
    name: str = "",
    step_title: str = "",
    step_action: str = "",
    step_args_json: str = "",
) -> str:
    """Управление многошаговыми сценариями (Workflow Builder) и триггерами."""
    from noah.workflow_builder import BUILTIN_WORKFLOW_TEMPLATES, WorkflowEngine

    eng = WorkflowEngine(DATA_DIR)
    act = (action or "list").strip().lower()

    if act == "templates":
        rows = [
            {"id": k, "name": v["name"], "trigger": v["trigger_type"], "steps": len(v["steps"])}
            for k, v in BUILTIN_WORKFLOW_TEMPLATES.items()
        ]
        return json.dumps(rows, ensure_ascii=False, indent=2)

    if act == "create_from_template":
        wf = eng.create_from_template(template_id or workflow_id, custom_name=name)
        if not wf:
            return f"Шаблон «{template_id or workflow_id}» не найден."
        return json.dumps(wf, ensure_ascii=False, indent=2)

    if act == "add_step":
        args_d = {}
        if str(step_args_json or "").strip():
            try:
                args_d = json.loads(step_args_json)
            except Exception:
                args_d = {}
        wf = eng.add_step(
            workflow_id or name,
            title=step_title or step_action or "Шаг",
            action_name=step_action,
            args=args_d,
        )
        if not wf:
            return f"Сценарий «{workflow_id or name}» не найден."
        return json.dumps(wf, ensure_ascii=False, indent=2)

    if act == "run":
        res = eng.run_workflow(workflow_id or name, safe_only=True)
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "history":
        return json.dumps(eng.history(limit=10), ensure_ascii=False, indent=2)

    if act == "export_n8n":
        exp = eng.export_n8n_json(workflow_id or name)
        if not exp:
            return f"Сценарий «{workflow_id or name}» не найден."
        return json.dumps(exp, ensure_ascii=False, indent=2)

    if act == "delete":
        ok = eng.delete_workflow(workflow_id or name)
        return "Сценарий удалён." if ok else f"Сценарий «{workflow_id or name}» не найден."

    wfs = eng.list_workflows()
    return json.dumps(wfs, ensure_ascii=False, indent=2)


def folder_rag(
    action: str = "stats",
    folder_path: str = "",
    query: str = "",
    top_k: int = 6,
    pdf_ocr: bool = False,
) -> str:
    """Локальный RAG по папкам и документам (PDF/DOCX/MD/TXT/код) с цитатами."""
    from noah.folder_rag_profiles import active_folder_rag_profile, open_profile_rag

    act = (action or "stats").strip().lower()
    with open_profile_rag(DATA_DIR, active_folder_rag_profile()) as store:
        if act in ("add_folder", "index"):
            if not folder_path.strip():
                return "Укажите путь к папке в folder_path."
            res = store.index_folder(folder_path.strip(), pdf_ocr=pdf_ocr is True)
            return json.dumps(res, ensure_ascii=False, indent=2)
        if act == "sync":
            res = store.sync_all()
            return json.dumps(res, ensure_ascii=False, indent=2)
        if act == "remove":
            ok = store.remove_folder(folder_path.strip())
            return "Папка удалена из RAG." if ok else "Папка в индексе не найдена."
        if act == "list":
            return json.dumps(store.list_folders(), ensure_ascii=False, indent=2)
        if act == "query":
            if not query.strip():
                return "Укажите поисковый запрос в query."
            res = store.query(query.strip(), top_k=max(1, int(top_k or 6)), folder_filter=folder_path)
            return json.dumps(res, ensure_ascii=False, indent=2)
        return json.dumps(store.stats(), ensure_ascii=False)


def code_agent(
    action: str = "inspect",
    root_path: str = ".",
    task: str = "",
    checks: str = "git_status",
) -> str:
    """Code-агент и CLI-оркестратор: обзор проекта, план правок и безопасные проверки."""
    from noah.code_agent import inspect_workspace, plan_coding_task, run_workspace_checks

    act = (action or "inspect").strip().lower()
    if act == "plan":
        return json.dumps(plan_coding_task(root_path, task), ensure_ascii=False, indent=2)
    if act == "check":
        chk_list = tuple(c.strip() for c in str(checks or "git_status").split(",") if c.strip())
        return json.dumps(run_workspace_checks(root_path, checks=chk_list), ensure_ascii=False, indent=2)
    return json.dumps(inspect_workspace(root_path), ensure_ascii=False, indent=2)


register(
    Action(
        name="workflow_builder",
        description="Визуальный конструктор многошаговых сценариев (шаблоны, добавление шагов, запуск, история, экспорт в n8n)",
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "list, templates, create_from_template, add_step, run, history, export_n8n, delete",
                },
                "workflow_id": {"type": "string", "description": "ID или имя сценария"},
                "template_id": {"type": "string", "description": "ID шаблона (system_health_watch, companion_pulse, dev_quick_audit)"},
                "name": {"type": "string", "description": "Название сценария"},
                "step_title": {"type": "string", "description": "Заголовок нового шага"},
                "step_action": {"type": "string", "description": "Имя действия REGISTRY для шага"},
                "step_args_json": {"type": "string", "description": "JSON параметров шага"},
            },
            "required": [],
        },
        risk=lambda args: "confirm" if (args or {}).get("action") in ("run", "delete") else "safe",
        func=workflow_builder,
    )
)

register(
    Action(
        name="folder_rag",
        description="Локальный RAG по папкам с кодом и документами (add_folder, sync, list, query с цитатами, remove, stats)",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "add_folder, sync, list, query, remove, stats"},
                "folder_path": {"type": "string", "description": "Путь к папке на диске"},
                "query": {"type": "string", "description": "Поисковый вопрос к базе документов/кода"},
                "top_k": {"type": "integer", "description": "Максимум цитат"},
                "pdf_ocr": {"type": "boolean", "description": "При явном запросе: локальный OCR текстовых пустых страниц при индексации; требует PyMuPDF и Tesseract rus+eng."},
            },
            "required": [],
        },
        risk="safe",
        func=folder_rag,
    )
)

def workflow_kanban(
    action: str = "board",
    title: str = "",
    column: str = "idea",
    card_id: str = "",
    note: str = "",
) -> str:
    """Канбан-доска идей и сценариев: board | add | move | delete."""
    from noah.workflow_builder import WorkflowEngine

    eng = WorkflowEngine(DATA_DIR)
    act = str(action or "board").strip().lower()
    if act == "add":
        return json.dumps(eng.kanban_add(title, column=column, note=note), ensure_ascii=False, indent=2)
    if act == "move":
        return json.dumps(eng.kanban_move(card_id, column), ensure_ascii=False, indent=2)
    if act == "delete":
        return json.dumps(eng.kanban_delete(card_id), ensure_ascii=False, indent=2)
    return json.dumps(eng.kanban_board(), ensure_ascii=False, indent=2)


register(
    Action(
        name="code_agent",
        description="Code-агент и CLI-оркестратор для разработчика: анализ стека проекта (inspect), план правок (plan) и проверки git/pytest (check)",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "inspect, plan, check"},
                "root_path": {"type": "string", "description": "Путь к папке проекта"},
                "task": {"type": "string", "description": "Формулировка задачи разработки для action=plan"},
                "checks": {"type": "string", "description": "Через запятую для action=check: git_status, git_diff, pytest, python_version"},
            },
            "required": [],
        },
        risk="safe",
        func=code_agent,
    )
)

register(
    Action(
        name="workflow_kanban",
        description="Локальная Канбан-доска идей и сценариев автоматизации (Идея / План / В работе / Готово): просмотр, добавление и перемещение карточек",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["board", "add", "move", "delete"], "description": "Команда доски"},
                "title": {"type": "string", "description": "Заголовок новой карточки (для add)"},
                "column": {"type": "string", "enum": ["idea", "plan", "doing", "done"], "description": "Колонка: idea, plan, doing, done"},
                "card_id": {"type": "string", "description": "ID карточки (для move или delete)"},
                "note": {"type": "string", "description": "Короткое примечание к карточке"},
            },
            "required": [],
        },
        risk="safe",
        func=workflow_kanban,
    )
)
