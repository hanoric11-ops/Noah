"""Планировщик и пул специализированных под-агентов Ноя.

Возможности:
  • Декомпозиция сложной цели на DAG шагов (до ``max_steps``) с проверкой на циклы;
  • Роли под-агентов: ``planner``, ``researcher``, ``coder``, ``reviewer``, ``executor``;
  • Выполнение кода только через ``CodeActionExecutor`` (AST + sandbox_python);
  • Выполнение инструментов только через ``MCPBridge`` с Human-in-the-loop
    (действия с ``risk == "confirm"`` ставятся на подтверждение человека);
  • Жёсткий бюджет шагов/времени и поддержка отмены (``cancel``) + живая
    телеметрия для панели «Пул агентов».
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Callable

from noah.file_leases import FileLeaseTable, LeaseClaimResult

SUBAGENT_ROLES: dict[str, str] = {
    "planner": "Декомпозиция цели и расстановка зависимостей",
    "researcher": "Поиск фактов в памяти, графе знаний и навыках",
    "coder": "Вычисления и обработка данных через AST + песочницу",
    "executor": "Вызов инструментов через MCP-мост (с Human-in-the-loop)",
    "reviewer": "Проверка качества, рисков и итоговый синтез ответа",
}


@dataclass
class AgentBudget:
    max_steps: int = 0          # 0 = без искусственного ограничения числа шагов
    max_wall_s: float = 0.0     # 0 = без искусственного таймаута пула
    allow_confirm_actions: bool = False  # True только при явном подтверждении пользователя


@dataclass
class AgentStep:
    step_id: str
    role: str
    goal: str
    depends_on: list[str] = field(default_factory=list)
    tool_name: str = ""
    tool_args: dict = field(default_factory=dict)
    code: str = ""
    status: str = "pending"   # pending | running | done | waiting_confirm | error | cancelled | skipped
    output: str = ""
    elapsed_s: float = 0.0


@dataclass
class AgentTask:
    task_id: str
    goal: str
    profile: str = "default"
    tier: str = "owner"
    status: str = "planned"   # planned | running | done | waiting_confirm | error | cancelled
    steps: list[AgentStep] = field(default_factory=list)
    final_answer: str = ""
    elapsed_s: float = 0.0
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def _safe_jlog(event: str, detail: str = "") -> None:
    try:
        from noah import journal
        journal.log("агенты", event, detail=detail)
    except Exception:
        pass


def _extract_json_array(text: str) -> list[dict] | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    m = re.search(r"\[[\s\S]*\]", raw)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        if isinstance(data, list) and all(isinstance(x, dict) for x in data):
            return data
    except Exception:
        return None
    return None


def _heuristic_steps(goal: str, max_steps: int = 0) -> list[AgentStep]:
    """Детерминированная декомпозиция задачи (работает всегда, даже без LLM)."""
    g = str(goal or "").strip()
    low = g.lower()
    steps: list[AgentStep] = []
    idx = 1
    cap = int(max_steps) if int(max_steps or 0) > 0 else 0

    def _can_add_more() -> bool:
        return cap <= 0 or len(steps) < cap - 1

    def _add(role: str, sgoal: str, deps: list[str] | None = None,
             tool_name: str = "", tool_args: dict | None = None, code: str = "") -> str:
        nonlocal idx
        sid = f"s{idx}"
        idx += 1
        steps.append(AgentStep(
            step_id=sid,
            role=role,
            goal=sgoal,
            depends_on=list(deps or []),
            tool_name=tool_name,
            tool_args=dict(tool_args or {}),
            code=code,
        ))
        return sid

    # 1. Контекст и релевантные факты/навыки (researcher)
    r_id = _add("researcher", f"Собрать релевантные факты и навыки для: {g[:140]}")
    last_ids = [r_id]

    # 2. Код / расчёты / парсинг / анализ данных (coder)
    code_kw = ("код", "скрипт", "python", "посчитай", "вычисл", "расчёт",
               "рассчитай", "парс", "json", "csv", "таблиц", "статистик", "алгоритм")
    if any(k in low for k in code_kw) and _can_add_more():
        c_id = _add(
            "coder",
            f"Подготовить и проверить в песочнице вычисление/скрипт по задаче: {g[:140]}",
            deps=[r_id],
        )
        last_ids.append(c_id)

    # 3. Инструментальное действие через MCP (executor) при явных признаках
    if any(k in low for k in ("ваканс", "резюме", "карьер", "поиск работы")) and _can_add_more():
        e_id = _add(
            "executor",
            "Проверить статус и профиль соискателя через MCP (job_search)",
            deps=[r_id],
            tool_name="job_search",
            tool_args={"action": "status"},
        )
        last_ids.append(e_id)
    elif any(k in low for k in ("навык", "skill", "умеешь")) and _can_add_more():
        e_id = _add(
            "executor",
            "Проверить доступные системные навыки через MCP (list_skills)",
            deps=[r_id],
            tool_name="list_skills",
            tool_args={},
        )
        last_ids.append(e_id)
    elif any(k in low for k in ("vram", "ipw", "модел", "ресурс", "нагрузк")) and _can_add_more():
        e_id = _add(
            "executor",
            "Снять метрики IPW и бюджета VRAM 5–6 ГБ",
            deps=[r_id],
            tool_name="brain_ipw",
            tool_args={},
        )
        last_ids.append(e_id)

    # 4. Финальный обзор и синтез ответа (reviewer)
    if cap <= 0 or len(steps) < cap:
        _add(
            "reviewer",
            f"Проверить результаты под-агентов и собрать итог по задаче: {g[:140]}",
            deps=last_ids,
        )
    return steps[:cap] if cap > 0 else steps


def _has_cycle(steps: list[AgentStep]) -> bool:
    by_id = {s.step_id: s for s in steps}
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    def dfs(sid: str) -> bool:
        st = state.get(sid, 0)
        if st == 1:
            return True
        if st == 2:
            return False
        state[sid] = 1
        step = by_id.get(sid)
        if step is not None:
            for dep in step.depends_on:
                if dep in by_id and dfs(dep):
                    return True
        state[sid] = 2
        return False

    return any(dfs(s.step_id) for s in steps)


def _topo_sort_steps(steps: list[AgentStep]) -> list[AgentStep]:
    """Топологическая сортировка шагов DAG с сохранением исходного порядка."""
    by_id = {s.step_id: s for s in steps}
    ordered: list[AgentStep] = []
    visited: set[str] = set()

    def visit(step: AgentStep) -> None:
        if step.step_id in visited:
            return
        visited.add(step.step_id)
        for dep in step.depends_on:
            if dep in by_id:
                visit(by_id[dep])
        ordered.append(step)

    for st in steps:
        visit(st)
    return ordered


class Planner:
    """Планировщик декомпозиции задач (роль ``planner`` в Router + эвристика)."""

    def __init__(self, router=None):
        self._router = router

    def decompose(self, goal: str, *, max_steps: int = 0,
                  use_llm: bool = True) -> list[AgentStep]:
        clean = str(goal or "").strip()
        if not clean:
            return []
        limit = max(1, int(max_steps)) if int(max_steps or 0) > 0 else 0

        if use_llm and self._router is not None:
            try:
                step_hint = f"на {limit} или меньше чётких шагов" if limit > 0 else "на необходимое число чётких шагов (столько, сколько требуется задаче, без искусственного сокращения)"
                sys_prompt = (
                    "Ты — планировщик Ноя (роль planner). Разбей сложную задачу пользователя "
                    f"{step_hint} в формате JSON-массива. "
                    "Каждый элемент: {\"step_id\": \"s1\", \"role\": \"researcher|coder|executor|reviewer\", "
                    "\"goal\": \"...\", \"depends_on\": []}. Только JSON."
                )
                content, _tcs, _lbl = self._router.chat(
                    [{"role": "system", "content": sys_prompt},
                     {"role": "user", "content": clean[:1000]}],
                    tools=None,
                    role="planner",
                )
                arr = _extract_json_array(content)
                if arr:
                    parsed: list[AgentStep] = []
                    valid_ids: set[str] = set()
                    sliced = arr[:limit] if limit > 0 else arr
                    for i, raw in enumerate(sliced, 1):
                        sid = str(raw.get("step_id") or f"s{i}").strip() or f"s{i}"
                        role = str(raw.get("role") or "researcher").strip().lower()
                        if role not in ("researcher", "coder", "executor", "reviewer"):
                            role = "researcher"
                        sgoal = str(raw.get("goal") or clean).strip()[:300]
                        deps = [str(d) for d in (raw.get("depends_on") or []) if str(d) in valid_ids]
                        valid_ids.add(sid)
                        parsed.append(AgentStep(
                            step_id=sid,
                            role=role,
                            goal=sgoal,
                            depends_on=deps,
                            tool_name=str(raw.get("tool_name") or "").strip(),
                            tool_args=dict(raw.get("tool_args") or {}) if isinstance(raw.get("tool_args"), dict) else {},
                            code=str(raw.get("code") or "").strip(),
                        ))
                    if parsed and not _has_cycle(parsed):
                        return parsed
            except Exception:
                pass

        return _heuristic_steps(clean, max_steps=limit)


class AgentPool:
    """Управляемый пул под-агентов (очередь, исполнение в бюджете, статусы для UI)."""

    def __init__(
        self,
        *,
        router=None,
        mind=None,
        mcp_bridge=None,
        code_executor=None,
        scoped_mem=None,
        max_history: int = 0,
    ):
        self._router = router
        self._mind = mind
        self._mcp = mcp_bridge
        self._code_exec = code_executor
        self._scoped_mem = scoped_mem
        self._planner = Planner(router=router)
        self._lock = threading.Lock()
        self._tasks: dict[str, AgentTask] = {}
        self._task_order: list[str] = []
        self._cancel_flags: dict[str, threading.Event] = {}
        self._max_history = max(0, int(max_history or 0))
        self._leases = FileLeaseTable()

    def claim_file(
        self,
        path: str,
        task_id: str,
        *,
        label: str = "",
        ttl_s: float | None = None,
    ) -> LeaseClaimResult:
        """Выдать задачу аренду на файл для защиты от гонок при работе в общем каталоге."""
        return self._leases.claim(path, task_id, label=label, ttl_s=ttl_s)

    def release_task_leases(self, task_id: str) -> int:
        """Снять все файловые аренды, выданные задаче ``task_id``."""
        return self._leases.release_task(task_id)

    def active_file_leases(self) -> list[dict]:
        """Вернуть снимок всех активных файловых аренд в пуле."""
        return self._leases.list_leases()

    def bind(self, *, router=None, mind=None, mcp_bridge=None,
             code_executor=None, scoped_mem=None) -> None:
        with self._lock:
            if router is not None:
                self._router = router
                self._planner = Planner(router=router)
            if mind is not None:
                self._mind = mind
            if mcp_bridge is not None:
                self._mcp = mcp_bridge
            if code_executor is not None:
                self._code_exec = code_executor
            if scoped_mem is not None:
                self._scoped_mem = scoped_mem

    def _get_mcp(self):
        if self._mcp is not None:
            return self._mcp
        from noah.mcp_bridge import get_mcp_bridge
        return get_mcp_bridge()

    def _get_code_exec(self):
        if self._code_exec is not None:
            return self._code_exec
        from noah.code_action import CodeActionExecutor
        return CodeActionExecutor()

    def _register_task(self, task: AgentTask) -> None:
        with self._lock:
            self._tasks[task.task_id] = task
            self._task_order.append(task.task_id)
            self._cancel_flags[task.task_id] = threading.Event()
            if self._max_history > 0:
                while len(self._task_order) > self._max_history:
                    old_id = self._task_order.pop(0)
                    self._tasks.pop(old_id, None)
                    self._cancel_flags.pop(old_id, None)

    def create_plan(
        self,
        goal: str,
        *,
        profile: str = "default",
        tier: str = "owner",
        max_steps: int = 0,
        use_llm: bool = True,
    ) -> AgentTask:
        now = time.time()
        tid = f"task_{uuid.uuid4().hex[:8]}"
        steps = self._planner.decompose(goal, max_steps=max_steps, use_llm=use_llm)
        task = AgentTask(
            task_id=tid,
            goal=str(goal or "").strip(),
            profile=str(profile or "default"),
            tier=str(tier or "owner"),
            status="planned",
            steps=steps,
            created_at=now,
            updated_at=now,
        )
        self._register_task(task)
        _safe_jlog("plan_created", f"{tid} ({len(steps)} шагов): {task.goal[:80]}")
        return task

    def cancel_task(self, task_id: str) -> bool:
        with self._lock:
            evt = self._cancel_flags.get(task_id)
            task = self._tasks.get(task_id)
            if evt is None or task is None:
                return False
            evt.set()
            if task.status in ("planned", "running", "waiting_confirm"):
                task.status = "cancelled"
                task.updated_at = time.time()
                for st in task.steps:
                    if st.status in ("pending", "running", "waiting_confirm"):
                        st.status = "cancelled"
            return True

    def _run_researcher(self, step: AgentStep, task: AgentTask) -> str:
        notes: list[str] = []
        if task.tier in ("owner", "verified"):
            target_mind = self._mind
            if (
                self._scoped_mem is not None
                and task.profile
                and (target_mind is None or getattr(target_mind, "profile", "default") != task.profile)
            ):
                try:
                    from noah.user_isolation import MemoryScope
                    sc = MemoryScope(
                        profile=task.profile,
                        tier=task.tier,
                        can_read_long_term=True,
                        can_write_long_term=True,
                        can_access_owner_data=(task.tier == "owner"),
                        ephemeral=False,
                    )
                    target_mind = self._scoped_mem.get_mind(sc)
                except Exception:
                    target_mind = None
            elif task.tier != "owner" and getattr(target_mind, "profile", "default") != task.profile:
                target_mind = None
            if target_mind is not None:
                try:
                    ctx = target_mind.context_block(step.goal, top_k=4)
                    if ctx:
                        notes.append(ctx)
                except Exception:
                    pass
        try:
            from noah.skills import SkillRegistry
            sk = SkillRegistry().context_block(task.goal)
            if sk:
                notes.append(sk[:500])
        except Exception:
            pass
        if not notes:
            return f"Исследование завершено: локальных заметок/навыков по «{task.goal[:80]}» не найдено."
        return "\n\n".join(notes)

    def _run_coder(self, step: AgentStep, task: AgentTask,
                   budget: AgentBudget) -> tuple[str, str]:
        if task.tier != "owner":
            return "error", "Выполнение кода под-агентом доступно только владельцу."
        code = step.code.strip()
        if not code:
            # Безопасная генерация простого диагностического отчёта или извлечение чисел из цели
            code = (
                "import json, re\n"
                "goal = NOAH_CONTEXT.get('goal', '')\n"
                "nums = [float(x) for x in re.findall(r'\\d+(?:\\.\\d+)?', goal)]\n"
                "print(json.dumps({'goal_len': len(goal), 'numbers': nums, 'sum': sum(nums)}, ensure_ascii=False))"
            )
        ex = self._get_code_exec()
        val = ex.validate(code)
        if not val.ok:
            return "error", f"AST-фильтр отклонил код: {val.error}"
        if not budget.allow_confirm_actions and step.code.strip():
            return "waiting_confirm", (
                f"Подготовлен проверенный AST Python-скрипт ({len(code)} симв.) — "
                "требуется подтверждение владельца перед запуском."
            )
        res = ex.run(code, context={"goal": task.goal, "step": step.goal})
        return ("done" if res.ok else "error"), (res.output or res.error)

    def _run_executor(self, step: AgentStep, task: AgentTask,
                      budget: AgentBudget) -> tuple[str, str]:
        if not step.tool_name:
            return "done", "Инструмент не указан — шаг пропущен."
        mcp = self._get_mcp()
        res = mcp.call_tool(
            step.tool_name,
            step.tool_args,
            tier=task.tier,
            profile=task.profile,
            confirmed=budget.allow_confirm_actions,
        )
        texts = "\n".join(
            c.get("text", "") for c in (res.get("content") or []) if isinstance(c, dict)
        )
        if res.get("requiresConfirmation"):
            return "waiting_confirm", texts
        if res.get("isError"):
            return "error", texts
        return "done", texts

    def _run_reviewer(self, step: AgentStep, task: AgentTask,
                      prior_outputs: list[tuple[str, str]]) -> str:
        summary_lines = [f"Итог по задаче «{task.goal}»:"]
        for role, out in prior_outputs:
            preview = str(out or "").strip().replace("\n", " ")[:240]
            summary_lines.append(f"- [{role}] {preview}")

        if self._router is not None:
            try:
                prompt = "\n".join(summary_lines)
                content, _tcs, _lbl = self._router.chat(
                    [
                        {"role": "system", "content": (
                            "Ты — ревьюер пула агентов Ноя. Кратко и точно проверь "
                            "результаты шагов и сформулируй единый вывод без выдумывания."
                        )},
                        {"role": "user", "content": prompt[:2500]},
                    ],
                    tools=None,
                    role="main",
                )
                if str(content or "").strip():
                    return str(content).strip()
            except Exception:
                pass
        return "\n".join(summary_lines)

    def run_task(
        self,
        goal: str,
        *,
        profile: str = "default",
        tier: str = "owner",
        budget: AgentBudget | None = None,
        use_llm: bool = True,
        on_step: Callable[[AgentTask, AgentStep], None] | None = None,
    ) -> AgentTask:
        b = budget or AgentBudget()
        task = self.create_plan(
            goal,
            profile=profile,
            tier=tier,
            max_steps=b.max_steps,
            use_llm=use_llm,
        )
        if task.tier == "unverified":
            task.status = "error"
            task.final_answer = "Пул агентов недоступен в гостевом режиме (unverified)."
            task.updated_at = time.time()
            return task

        if _has_cycle(task.steps):
            task.status = "error"
            task.final_answer = "План содержит циклическую зависимость — выполнение остановлено."
            task.updated_at = time.time()
            return task

        t0 = time.monotonic()
        task.status = "running"
        task.updated_at = time.time()
        cancel_evt = self._cancel_flags.get(task.task_id)
        done_ids: set[str] = set()
        outputs: list[tuple[str, str]] = []
        waiting_confirm = False

        steps_list = task.steps[:b.max_steps] if (b.max_steps and b.max_steps > 0) else task.steps
        try:
            for step in _topo_sort_steps(steps_list):
                if cancel_evt is not None and cancel_evt.is_set():
                    task.status = "cancelled"
                    break
                if b.max_wall_s and b.max_wall_s > 0 and (time.monotonic() - t0) > b.max_wall_s:
                    step.status = "error"
                    step.output = f"Превышен лимит времени пула ({b.max_wall_s} с)."
                    task.status = "error"
                    break
                if any(dep not in done_ids for dep in step.depends_on):
                    step.status = "skipped"
                    step.output = "Пропущен: предыдущий зависимый шаг не завершён."
                    continue

                s0 = time.monotonic()
                step.status = "running"
                task.updated_at = time.time()
                if step.role == "researcher":
                    step.output = self._run_researcher(step, task)
                    step.status = "done"
                elif step.role == "coder":
                    st, out = self._run_coder(step, task, b)
                    step.status = st
                    step.output = out
                elif step.role == "executor":
                    st, out = self._run_executor(step, task, b)
                    step.status = st
                    step.output = out
                elif step.role == "reviewer":
                    step.output = self._run_reviewer(step, task, outputs)
                    step.status = "done"
                else:
                    step.output = f"Неизвестная роль под-агента: {step.role}"
                    step.status = "error"

                step.elapsed_s = round(time.monotonic() - s0, 3)
                task.updated_at = time.time()
                if on_step is not None:
                    try:
                        on_step(task, step)
                    except Exception:
                        pass

                if step.status == "done":
                    done_ids.add(step.step_id)
                    outputs.append((step.role, step.output))
                elif step.status == "waiting_confirm":
                    waiting_confirm = True
                    outputs.append((step.role, step.output))
                    break
        finally:
            if not waiting_confirm:
                self.release_task_leases(task.task_id)

        task.elapsed_s = round(time.monotonic() - t0, 3)
        if task.status != "cancelled":
            if waiting_confirm:
                task.status = "waiting_confirm"
            elif any(s.status == "error" for s in task.steps) and not done_ids:
                task.status = "error"
            elif task.status != "error":
                task.status = "done"

        if outputs:
            task.final_answer = outputs[-1][1]
        elif not task.final_answer:
            task.final_answer = "Задача завершена без выходных данных."
        task.updated_at = time.time()
        _safe_jlog("task_finished", f"{task.task_id} status={task.status} ({task.elapsed_s}с)")
        return task

    def get_task(self, task_id: str) -> dict | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return t.to_dict() if t else None

    def status_snapshot(self, limit: int = 0) -> dict:
        with self._lock:
            lim = int(limit or 0)
            ids = list(reversed(self._task_order[-lim:] if lim > 0 else self._task_order))
            tasks = [self._tasks[tid].to_dict() for tid in ids if tid in self._tasks]
        running = sum(1 for t in tasks if t["status"] == "running")
        waiting = sum(1 for t in tasks if t["status"] == "waiting_confirm")
        done = sum(1 for t in tasks if t["status"] == "done")
        return {
            "roles": dict(SUBAGENT_ROLES),
            "counts": {
                "total": len(tasks),
                "running": running,
                "waiting_confirm": waiting,
                "done": done,
            },
            "tasks": tasks,
            "leases": self.active_file_leases(),
        }


_GLOBAL_POOL = AgentPool()


def get_agent_pool() -> AgentPool:
    return _GLOBAL_POOL
