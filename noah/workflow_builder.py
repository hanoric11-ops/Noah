"""Визуальный Workflow Builder и событийные триггеры Ноя (clean-room).

Поддерживает:
  • многошаговые цепочки (Trigger → Step 1 → Step 2 → ...) с сохранением в data/workflows.json;
  • условные переходы (`if_contains`, `if_not_empty`), подстановку ``{{prev.output}}``;
  • событийные триггеры: ``manual``, ``schedule`` (раз в N мин), ``system_alert`` (RAM/CPU/диск),
    ``file_changed`` (изменение mtime файла/папки);
  • встроенные готовые шаблоны + экспорт в n8n-совместимый JSON;
  • ленивый QPainter-холст ``create_workflow_canvas()`` для визуального показа графа в UI.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class WorkflowStep:
    id: str
    title: str
    kind: str = "action"          # action | notify | condition | code_validate
    action_name: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    condition_contains: str = ""  # выполнять только если prev_output содержит подстроку

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WorkflowStep":
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:8]),
            title=str(raw.get("title") or raw.get("action_name") or "Шаг"),
            kind=str(raw.get("kind") or "action").strip().lower(),
            action_name=str(raw.get("action_name") or "").strip(),
            args=dict(raw.get("args") or {}) if isinstance(raw.get("args"), dict) else {},
            condition_contains=str(raw.get("condition_contains") or ""),
        )


@dataclass
class WorkflowDef:
    id: str
    name: str
    description: str = ""
    enabled: bool = True
    trigger_type: str = "manual"      # manual | schedule | system_alert | file_changed
    trigger_config: dict[str, Any] = field(default_factory=dict)
    steps: list[WorkflowStep] = field(default_factory=list)
    created_ts: float = field(default_factory=time.time)
    last_run_ts: float = 0.0
    last_status: str = "idle"

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WorkflowDef":
        steps = [
            WorkflowStep.from_dict(s)
            for s in (raw.get("steps") or [])
            if isinstance(s, dict)
        ]
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:8]),
            name=str(raw.get("name") or "Новый сценарий").strip(),
            description=str(raw.get("description") or "").strip(),
            enabled=bool(raw.get("enabled", True)),
            trigger_type=str(raw.get("trigger_type") or "manual").strip().lower(),
            trigger_config=dict(raw.get("trigger_config") or {})
            if isinstance(raw.get("trigger_config"), dict)
            else {},
            steps=steps,
            created_ts=float(raw.get("created_ts") or time.time()),
            last_run_ts=float(raw.get("last_run_ts") or 0.0),
            last_status=str(raw.get("last_status") or "idle"),
        )


BUILTIN_WORKFLOW_TEMPLATES: dict[str, dict[str, Any]] = {
    "system_health_watch": {
        "name": "Контроль здоровья ПК и диска",
        "description": "При высокой нагрузке или по запросу проверяет систему и очистку.",
        "trigger_type": "system_alert",
        "trigger_config": {"ram_pct_gte": 90, "disk_free_gb_lt": 5, "cooldown_min": 60},
        "steps": [
            {"id": "s1", "title": "Проверка дисков и мусора", "kind": "action", "action_name": "cleanup_status", "args": {}},
            {"id": "s2", "title": "Отчёт о состоянии", "kind": "notify", "args": {"title": "Монитор ПК", "message": "{{prev.output}}"}},
        ],
    },
    "companion_pulse": {
        "name": "Сводка дня и Companion Life",
        "description": "Собирает статус фоновой заботы и обновляет граф знаний.",
        "trigger_type": "schedule",
        "trigger_config": {"interval_min": 180},
        "steps": [
            {"id": "s1", "title": "Статус Companion Life", "kind": "action", "action_name": "companion_life_status", "args": {"action": "status"}},
            {"id": "s2", "title": "Синхронизация графа", "kind": "action", "action_name": "knowledge_graph", "args": {"action": "sync"}},
        ],
    },
    "dev_quick_audit": {
        "name": "Быстрый аудит проекта (Git + CLI)",
        "description": "Проверяет доступные CLI-инструменты и статистику графа знаний.",
        "trigger_type": "manual",
        "trigger_config": {},
        "steps": [
            {"id": "s1", "title": "Список CLI", "kind": "action", "action_name": "cli_hands", "args": {"action": "list_apps"}},
            {"id": "s2", "title": "Статистика графа", "kind": "action", "action_name": "knowledge_graph", "args": {"action": "stats"}},
        ],
    },
}


def _render_args(args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    prev_out = str(ctx.get("prev_output") or "")
    trig_out = str(ctx.get("trigger_summary") or "")
    rendered: dict[str, Any] = {}
    for k, v in (args or {}).items():
        if isinstance(v, str):
            val = v.replace("{{prev.output}}", prev_out[:600]).replace("{{trigger.summary}}", trig_out[:300])
            rendered[k] = val
        else:
            rendered[k] = v
    return rendered


KANBAN_COLUMNS: tuple[tuple[str, str], ...] = (
    ("idea", "Идея"),
    ("plan", "План"),
    ("doing", "В работе"),
    ("done", "Готово"),
)
_KANBAN_KEYS = {k for k, _ in KANBAN_COLUMNS}


class WorkflowEngine:
    """Хранилище и исполнитель многошаговых сценариев с защитой рисковых действий."""

    def __init__(
        self,
        data_dir: str | Path,
        executor: Callable[[str, dict[str, Any], bool], tuple[bool, str]] | None = None,
    ) -> None:
        self._dir = Path(data_dir)
        self._path = self._dir / "workflows.json"
        self._lock = threading.Lock()
        self._executor = executor
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        empty = {"workflows": [], "executions": [], "file_mtimes": {}, "kanban": []}
        self._load_error = False
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return empty
        except (OSError, ValueError):
            raw = None
        try:
            if not isinstance(raw, dict):
                raise ValueError("invalid workflow document")
            definitions = raw.get("workflows", [])
            if not isinstance(definitions, list) or not all(isinstance(w, dict) for w in definitions):
                raise ValueError("invalid workflow definitions")
            wfs = [WorkflowDef.from_dict(w) for w in definitions]
        except (ValueError, TypeError, AttributeError, OverflowError):
            self._load_error = True
            logging.getLogger(__name__).warning("Не удалось прочитать workflows.json; запись заблокирована")
            return empty

        for key, expected in (("executions", list), ("file_mtimes", dict), ("kanban", list)):
            section = raw.get(key, empty[key])
            if not isinstance(section, expected):
                logging.getLogger(__name__).warning("Повреждён раздел workflows.json: %s", key)
            else:
                empty[key] = section
        return {"workflows": wfs,
                "executions": [e for e in empty["executions"] if isinstance(e, dict)][-40:],
                "file_mtimes": empty["file_mtimes"],
                "kanban": [c for c in empty["kanban"] if isinstance(c, dict) and c.get("title")][:120]}

    def _require_writable(self) -> None:
        if self._load_error:
            raise ValueError("Не удалось прочитать workflows.json. Исходный файл сохранён; сначала восстановите его.")

    def _save(self) -> None:
        self._require_writable()
        from noah.atomic_io import atomic_write_json

        payload = {
            "workflows": [asdict(w) for w in self._data["workflows"]],
            "executions": list(self._data["executions"])[-40:],
            "file_mtimes": dict(self._data["file_mtimes"]),
            "kanban": list(self._data.get("kanban") or [])[:120],
        }
        atomic_write_json(self._path, payload, indent=2)

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._lock:
            return [asdict(w) for w in self._data["workflows"]]

    def get_workflow(self, wf_id_or_name: str) -> dict[str, Any] | None:
        key = str(wf_id_or_name or "").strip().lower()
        with self._lock:
            for w in self._data["workflows"]:
                if w.id.lower() == key or w.name.lower() == key:
                    return asdict(w)
        return None

    def save_workflow(self, wf_dict: dict[str, Any]) -> dict[str, Any]:
        self._require_writable()
        wf = WorkflowDef.from_dict(wf_dict)
        with self._lock:
            idx = next((i for i, cur in enumerate(self._data["workflows"]) if cur.id == wf.id), None)
            if idx is None:
                self._data["workflows"].append(wf)
            else:
                self._data["workflows"][idx] = wf
            self._save()
            return asdict(wf)

    def create_from_template(self, template_id: str, custom_name: str = "") -> dict[str, Any] | None:
        tpl = BUILTIN_WORKFLOW_TEMPLATES.get(str(template_id or "").strip())
        if not tpl:
            return None
        wf_dict = {
            "id": uuid.uuid4().hex[:8],
            "name": custom_name.strip() or tpl["name"],
            "description": tpl["description"],
            "enabled": True,
            "trigger_type": tpl["trigger_type"],
            "trigger_config": dict(tpl.get("trigger_config") or {}),
            "steps": [dict(s) for s in tpl["steps"]],
        }
        return self.save_workflow(wf_dict)

    def add_step(
        self,
        wf_id_or_name: str,
        *,
        title: str,
        kind: str = "action",
        action_name: str = "",
        args: dict[str, Any] | None = None,
        condition_contains: str = "",
    ) -> dict[str, Any] | None:
        key = str(wf_id_or_name or "").strip().lower()
        with self._lock:
            for w in self._data["workflows"]:
                if w.id.lower() == key or w.name.lower() == key:
                    w.steps.append(
                        WorkflowStep(
                            id=uuid.uuid4().hex[:8],
                            title=str(title or action_name or "Шаг").strip(),
                            kind=str(kind or "action").strip().lower(),
                            action_name=str(action_name or "").strip(),
                            args=dict(args or {}),
                            condition_contains=str(condition_contains or ""),
                        )
                    )
                    self._save()
                    return asdict(w)
        return None

    def delete_workflow(self, wf_id_or_name: str) -> bool:
        key = str(wf_id_or_name or "").strip().lower()
        with self._lock:
            before = len(self._data["workflows"])
            self._data["workflows"] = [
                w for w in self._data["workflows"]
                if w.id.lower() != key and w.name.lower() != key
            ]
            changed = len(self._data["workflows"]) != before
            if changed:
                self._save()
            return changed

    def toggle_workflow(self, wf_id_or_name: str, enabled: bool | None = None) -> dict[str, Any] | None:
        key = str(wf_id_or_name or "").strip().lower()
        with self._lock:
            for w in self._data["workflows"]:
                if w.id.lower() == key or w.name.lower() == key:
                    w.enabled = (not w.enabled) if enabled is None else bool(enabled)
                    self._save()
                    return asdict(w)
        return None

    def _run_step(self, step: WorkflowStep, ctx: dict[str, Any], safe_only: bool) -> tuple[bool, str]:
        if step.condition_contains and step.condition_contains.lower() not in str(ctx.get("prev_output") or "").lower():
            return True, f"Пропущен по условию (не найдено «{step.condition_contains}»)"

        rargs = _render_args(step.args, ctx)
        if step.kind == "notify":
            msg = str(rargs.get("message") or ctx.get("prev_output") or step.title)
            ttl = str(rargs.get("title") or step.title or "Сценарий Ноя")
            return True, f"[{ttl}] {msg}"

        if step.kind == "code_validate":
            from noah.code_action import CodeActionExecutor
            res = CodeActionExecutor().validate(str(rargs.get("code") or ""))
            return res.ok, ("AST-проверка пройдена" if res.ok else res.error)

        # По умолчанию: действие Ноя из REGISTRY. Защищённые операции идут
        # через тот же authorization gate, что и chat/quick-run, а не напрямую в func.
        from noah.actions import REGISTRY, effective_risk, execute
        act = REGISTRY.get(step.action_name)
        if act is None:
            return False, f"Действие «{step.action_name}» не найдено в REGISTRY."
        try:
            from noah.config import load as load_config
            policy_cfg = load_config(strict_policy=True)
            if not isinstance(policy_cfg, dict):
                raise ValueError("Invalid action permissions")
        except Exception:
            return False, "Политика разрешений недоступна; действие не запущено."
        risk = effective_risk(step.action_name, rargs, policy_cfg)
        if risk == "deny":
            return False, f"Действие «{step.action_name}» запрещено настройками разрешений пользователя."
        if safe_only and risk != "safe":
            return False, f"Действие «{step.action_name}» требует подтверждения (risk={risk}), пропущено в безопасном авто-режиме."
        if bool(getattr(act, "enforce_authorization", False)) and risk != "safe":
            return False, f"Действие «{step.action_name}» требует отдельного подтверждения и не запускается из workflow."
        if self._executor is not None:
            return self._executor(step.action_name, rargs, safe_only)
        try:
            out = str(execute(step.action_name, rargs))
            return True, out
        except Exception as exc:
            return False, f"Ошибка шага {step.action_name}: {type(exc).__name__}: {exc}"

    def run_workflow(
        self,
        wf_id_or_name: str,
        *,
        trigger_summary: str = "ручной запуск",
        safe_only: bool = False,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        import math as _math
        try:
            ts = float(now_ts if now_ts is not None else time.time())
            if not _math.isfinite(ts):
                ts = time.time()
        except (TypeError, ValueError):
            ts = time.time()
        key = str(wf_id_or_name or "").strip().lower()
        with self._lock:
            target = next(
                (w for w in self._data["workflows"] if w.id.lower() == key or w.name.lower() == key),
                None,
            )
            if target is None:
                return {"ok": False, "error": f"Сценарий «{wf_id_or_name}» не найден.", "step_results": []}
            steps_copy = [WorkflowStep.from_dict(asdict(s)) for s in target.steps]
            wf_id = target.id
            wf_name = target.name

        ctx: dict[str, Any] = {"prev_output": "", "trigger_summary": trigger_summary}
        step_results: list[dict[str, Any]] = []
        all_ok = True

        for st in steps_copy:
            ok, out = self._run_step(st, ctx, safe_only)
            step_results.append({
                "id": st.id,
                "title": st.title,
                "kind": st.kind,
                "action_name": st.action_name,
                "ok": ok,
                "output": out[:1200],
            })
            if not ok:
                all_ok = False
                break
            ctx["prev_output"] = out

        last_out = str(step_results[-1].get("output") or "").strip() if step_results else ""
        status_word = "выполнен" if all_ok else "завершился с ошибкой"
        summary = f"Сценарий «{wf_name}» {status_word} ({len(step_results)}/{len(steps_copy)} шагов)"
        if last_out:
            summary += f": {last_out[:240]}"
        exec_rec = {
            "wf_id": wf_id,
            "wf_name": wf_name,
            "ts": ts,
            "trigger": trigger_summary,
            "ok": all_ok,
            "steps_done": len(step_results),
            "step_results": step_results,
            "summary": summary,
        }

        with self._lock:
            for w in self._data["workflows"]:
                if w.id == wf_id:
                    w.last_run_ts = ts
                    w.last_status = "ok" if all_ok else "error"
                    break
            self._data["executions"].append(exec_rec)
            self._data["executions"] = self._data["executions"][-40:]
            self._save()
        return exec_rec

    def poll_triggers(
        self,
        *,
        now_ts: float | None = None,
        metrics: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Проверить расписание, системные пороги и изменения отслеживаемых файлов."""
        import math as _math

        def _sfloat(v: Any, default: float) -> float:
            if isinstance(v, bool) or v is None:
                return default
            try:
                f = float(v)
                return f if _math.isfinite(f) else default
            except (TypeError, ValueError):
                return default

        if self._load_error:
            return []
        ts = _sfloat(now_ts, time.time())
        to_run: list[tuple[str, str]] = []

        with self._lock:
            previous_mtimes: dict[str, float] = self._data.get("file_mtimes") or {}
            file_mtimes = dict(previous_mtimes)
            for w in self._data["workflows"]:
                if not w.enabled:
                    continue
                t = w.trigger_type
                tcfg = w.trigger_config or {}
                if t == "schedule":
                    interval_min = max(1, int(round(_sfloat(tcfg.get("interval_min"), 60.0))))
                    if ts - _sfloat(w.last_run_ts, 0.0) >= interval_min * 60.0:
                        to_run.append((w.id, f"расписание (каждые {interval_min} мин)"))
                elif t == "system_alert" and isinstance(metrics, dict):
                    cooldown_min = max(5, int(round(_sfloat(tcfg.get("cooldown_min"), 60.0))))
                    if ts - _sfloat(w.last_run_ts, 0.0) < cooldown_min * 60.0:
                        continue
                    ram_th = _sfloat(tcfg.get("ram_pct_gte"), 92.0)
                    disk_th = _sfloat(tcfg.get("disk_free_gb_lt"), 4.0)
                    cpu_th = _sfloat(tcfg.get("cpu_pct_gte"), 96.0)
                    ram_v = metrics.get("ram_pct")
                    disk_v = metrics.get("disk_free_gb")
                    cpu_v = metrics.get("cpu_pct")
                    reasons = []
                    rv = _sfloat(ram_v, float("nan"))
                    dv = _sfloat(disk_v, float("nan"))
                    cv = _sfloat(cpu_v, float("nan"))
                    if _math.isfinite(rv) and rv >= ram_th:
                        reasons.append(f"RAM {rv:.0f}% >= {ram_th:.0f}%")
                    if _math.isfinite(dv) and dv < disk_th:
                        reasons.append(f"Диск {dv:.1f} ГБ < {disk_th:.1f} ГБ")
                    if _math.isfinite(cv) and cv >= cpu_th:
                        reasons.append(f"CPU {cv:.0f}% >= {cpu_th:.0f}%")
                    if reasons:
                        to_run.append((w.id, "системный порог: " + ", ".join(reasons)))
                elif t == "file_changed":
                    watch_path = str(tcfg.get("path") or "").strip()
                    if watch_path:
                        p = Path(watch_path)
                        if p.exists():
                            try:
                                mtime = p.stat().st_mtime
                                prev_mt = previous_mtimes.get(watch_path)
                                file_mtimes[watch_path] = mtime
                                if prev_mt is not None and mtime > float(prev_mt):
                                    to_run.append((w.id, f"изменён файл: {p.name}"))
                            except Exception:
                                pass
            self._data["file_mtimes"] = file_mtimes
            self._save()

        runs = []
        for wf_id, trig_note in to_run:
            runs.append(
                self.run_workflow(
                    wf_id, trigger_summary=trig_note, safe_only=True, now_ts=ts
                )
            )
        return runs

    def history(self, limit: int = 15) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(self._data["executions"][-max(1, int(limit)):]))

    def export_n8n_json(self, wf_id_or_name: str) -> dict[str, Any] | None:
        """Export an inactive template, not an executable copy of Noah actions."""
        wf = self.get_workflow(wf_id_or_name)
        if not wf:
            return None
        trigger_type = wf["trigger_type"]
        trig_name = f"Trigger ({trigger_type})"
        node_type = "n8n-nodes-base.manualTrigger"
        parameters: dict[str, Any] = {}
        notes = "Шаблон: замените заглушки действиями n8n перед активацией."
        if trigger_type == "schedule":
            raw = (wf.get("trigger_config") or {}).get("interval_min", 60)
            try:
                minutes = max(1, round(float(raw))) if not isinstance(raw, bool) else 60
            except (TypeError, ValueError, OverflowError):
                minutes = 60
            rule = None
            if minutes < 60:
                rule = {"field": "minutes", "minutesInterval": minutes}
            elif minutes % 60 == 0 and minutes < 24 * 60:
                rule = {"field": "hours", "hoursInterval": minutes // 60}
            if rule is not None:
                node_type = "n8n-nodes-base.scheduleTrigger"
                parameters = {"rule": {"interval": [rule]}}
                notes += " Проверьте время и часовой пояс расписания после импорта."
            else:
                notes += " Интервал Ноя не перенесён: настройте расписание вручную."
        elif trigger_type != "manual":
            notes += " Локальный триггер Ноя не переносится: выберите триггер в n8n."
        nodes: list[dict[str, Any]] = [{
            "id": "trigger",
            "name": trig_name,
            "type": node_type,
            "typeVersion": 1,
            "position": [180, 260],
            "parameters": parameters,
            "notes": notes,
            "notesInFlow": True,
        }]
        connections: dict[str, Any] = {}
        prev_name = trig_name
        for idx, st in enumerate(wf.get("steps") or []):
            nname = f"{idx + 1}. {st.get('title') or st.get('action_name') or 'Шаг'}"
            nodes.append({
                "id": f"step_{idx + 1}",
                "name": nname,
                "type": "n8n-nodes-base.noOp",
                "typeVersion": 1,
                "position": [420 + idx * 240, 260],
                "parameters": {},
                "notes": "Заглушка Ноя: добавьте нужное действие и его настройки вручную.",
            })
            connections[prev_name] = {"main": [[{"node": nname, "type": "main", "index": 0}]]}
            prev_name = nname
        return {"name": wf["name"], "nodes": nodes, "connections": connections, "settings": {}, "active": False}

    # ── Kanban-доска идей и сценариев (Идея / План / В работе / Готово) ──
    def _kanban_snapshot_unlocked(self) -> dict[str, Any]:
        cards = list(self._data.get("kanban") or [])
        columns = {k: [] for k, _ in KANBAN_COLUMNS}
        for c in cards:
            col = str(c.get("column") or "idea").lower()
            if col not in _KANBAN_KEYS:
                col = "idea"
            columns[col].append(dict(c))
        return {
            "columns": columns,
            "labels": dict(KANBAN_COLUMNS),
            "counts": {k: len(v) for k, v in columns.items()},
            "cards": cards,
            "total": len(cards),
        }

    def kanban_board(self) -> dict[str, Any]:
        with self._lock:
            return {"ok": True, **self._kanban_snapshot_unlocked()}

    def kanban_add(
        self,
        title: str,
        *,
        column: str = "idea",
        note: str = "",
        workflow_id: str = "",
    ) -> dict[str, Any]:
        clean = " ".join(str(title or "").split())[:160]
        if not clean:
            return {**self.kanban_board(), "ok": False, "error": "Укажите заголовок карточки."}
        col = str(column or "idea").strip().lower()
        if col not in _KANBAN_KEYS:
            col = "idea"
        with self._lock:
            cards = self._data.setdefault("kanban", [])
            card = {
                "id": uuid.uuid4().hex[:8],
                "title": clean,
                "column": col,
                "note": str(note or "").strip()[:300],
                "workflow_id": str(workflow_id or "").strip()[:32],
                "created_ts": int(time.time()),
                "updated_ts": int(time.time()),
            }
            cards.insert(0, card)
            self._data["kanban"] = cards[:120]
            self._save()
            return {"ok": True, "card": card, **self._kanban_snapshot_unlocked()}

    def kanban_move(self, card_id: str, target_column: str) -> dict[str, Any]:
        cid = str(card_id or "").strip()
        col = str(target_column or "").strip().lower()
        if col not in _KANBAN_KEYS:
            return {**self.kanban_board(), "ok": False, "error": f"Недопустимая колонка «{target_column}»."}
        with self._lock:
            cards = self._data.setdefault("kanban", [])
            found = None
            for c in cards:
                if str(c.get("id")) == cid:
                    c["column"] = col
                    c["updated_ts"] = int(time.time())
                    found = dict(c)
                    break
            if found is None:
                return {**self._kanban_snapshot_unlocked(), "ok": False, "error": "Карточка не найдена."}
            self._save()
            return {"ok": True, "card": found, **self._kanban_snapshot_unlocked()}

    def kanban_delete(self, card_id: str) -> dict[str, Any]:
        cid = str(card_id or "").strip()
        with self._lock:
            cards = self._data.setdefault("kanban", [])
            before = len(cards)
            self._data["kanban"] = [c for c in cards if str(c.get("id")) != cid]
            if len(self._data["kanban"]) == before:
                return {**self._kanban_snapshot_unlocked(), "ok": False, "error": "Карточка не найдена."}
            self._save()
            return {"ok": True, **self._kanban_snapshot_unlocked()}


def create_workflow_canvas(parent=None):
    """Ленивый интерактивный QPainter-холст для визуального графа сценария."""
    from PySide6.QtCore import Qt, QRectF, Signal
    from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
    from PySide6.QtWidgets import QWidget

    class WorkflowCanvas(QWidget):
        stepClicked = Signal(int)

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._wf: dict[str, Any] | None = None
            self._last_results: dict[str, dict[str, Any]] = {}
            self._selected_idx: int = -1
            self.setMinimumHeight(175)
            self.setMouseTracking(True)

        def set_workflow(
            self,
            wf: dict[str, Any] | None,
            last_run: dict[str, Any] | None = None,
        ) -> None:
            self._wf = wf
            self._last_results = {}
            if isinstance(last_run, dict):
                for sr in last_run.get("step_results") or []:
                    self._last_results[str(sr.get("id") or "")] = sr
            self._selected_idx = -1
            self.update()

        def _boxes(self) -> list[tuple[int, QRectF, str, str, str]]:
            if not self._wf:
                return []
            steps = list(self._wf.get("steps") or [])
            total = 1 + len(steps)
            w = max(480, self.width())
            box_w = min(155.0, max(108.0, (w - 40 - (total - 1) * 28) / max(1, total)))
            box_h = 74.0
            gap = 28.0
            start_x = max(16.0, (w - (total * box_w + (total - 1) * gap)) / 2.0)
            cy = max(24.0, (self.height() - box_h) / 2.0)

            out: list[tuple[int, QRectF, str, str, str]] = []
            # Узел 0 — триггер
            out.append((
                -1,
                QRectF(start_x, cy, box_w, box_h),
                f"⚡ Триггер: {self._wf.get('trigger_type', 'manual')}",
                str(self._wf.get("name") or "Сценарий"),
                "#22d3ee",
            ))
            for i, st in enumerate(steps):
                x = start_x + (i + 1) * (box_w + gap)
                sid = str(st.get("id") or "")
                sr = self._last_results.get(sid)
                col = "#34d399" if (sr and sr.get("ok")) else ("#ef4444" if sr else "#38bdf8")
                sub = str(st.get("action_name") or st.get("kind") or "action")
                out.append((i, QRectF(x, cy, box_w, box_h), str(st.get("title") or "Шаг"), sub, col))
            return out

        def mousePressEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton:
                pt = event.position()
                for idx, rect, *_ in self._boxes():
                    if rect.contains(pt):
                        self._selected_idx = idx
                        self.stepClicked.emit(idx)
                        self.update()
                        return
            super().mousePressEvent(event)

        def paintEvent(self, _event) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            bg = self.rect().adjusted(1, 1, -1, -1)
            p.setPen(QPen(QColor(56, 189, 248, 60), 1.2))
            p.setBrush(QBrush(QColor("#090f1c")))
            p.drawRoundedRect(bg, 12, 12)

            boxes = self._boxes()
            if not boxes:
                p.setPen(QColor("#94a3b8"))
                p.setFont(QFont("Segoe UI", 10))
                p.drawText(
                    bg,
                    Qt.AlignCenter | Qt.TextWordWrap,
                    "Выберите сценарий или создайте его из шаблона, чтобы увидеть цепочку шагов.",
                )
                p.end()
                return

            # Стрелки между блоками
            for i in range(len(boxes) - 1):
                r1 = boxes[i][1]
                r2 = boxes[i + 1][1]
                x1, y1 = r1.right(), r1.center().y()
                x2, y2 = r2.left(), r2.center().y()
                p.setPen(QPen(QColor("#0284c7"), 2.0))
                p.drawLine(int(x1), int(y1), int(x2 - 4), int(y2))
                p.drawLine(int(x2 - 9), int(y2 - 4), int(x2 - 3), int(y2))
                p.drawLine(int(x2 - 9), int(y2 + 4), int(x2 - 3), int(y2))

            f_title = QFont("Segoe UI", 9, QFont.Bold)
            f_sub = QFont("Segoe UI", 8)
            for idx, rect, title, sub, col_hex in boxes:
                col = QColor(col_hex)
                is_sel = idx == self._selected_idx
                p.setPen(QPen(QColor("#ffffff") if is_sel else col, 2.0 if is_sel else 1.4))
                p.setBrush(QBrush(QColor("#0f172a")))
                p.drawRoundedRect(rect, 10, 10)

                p.setPen(QColor("#f1f5f9"))
                p.setFont(f_title)
                p.drawText(
                    rect.adjusted(8, 8, -8, -32),
                    Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine,
                    title[:22],
                )
                p.setPen(col.lighter(130))
                p.setFont(f_sub)
                p.drawText(
                    rect.adjusted(8, 36, -8, -8),
                    Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine,
                    sub[:24],
                )
            p.end()

    return WorkflowCanvas(parent)
