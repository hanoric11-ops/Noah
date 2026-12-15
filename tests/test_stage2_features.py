"""Тесты Этапа 2 (Мозг v2): планировщик + под-агенты, code-as-action, IPW/VRAM, MCP и UI-протокол."""
from __future__ import annotations

import ast
import json
from pathlib import Path


def _set_tmp_data(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))


# ─────────────────────────────────────────────────────────── 1. IPW & VRAM 5–6 ГБ
def test_ipw_and_vram_budget():
    from noah.ipw import IPWTracker, estimate_model_vram_gb, vram_headroom
    from noah.loadguard import report_line, vram_budget_status

    assert estimate_model_vram_gb("qwen3:4b") < 4.0
    assert estimate_model_vram_gb("qwen2.5-coder:14b") > 8.0

    ok_vram = vram_headroom(5.5, gpu_info={"gpu_present": True, "gpu_pct": 20.0, "vram_used_gb": 2.4, "vram_total_gb": 8.0})
    assert ok_vram["status"] == "ok" and ok_vram["budget_gb"] == 5.5

    tight_vram = vram_headroom(5.5, gpu_info={"gpu_present": True, "gpu_pct": 80.0, "vram_used_gb": 5.0, "vram_total_gb": 6.0})
    assert tight_vram["status"] == "tight"

    tracker = IPWTracker()
    rec = tracker.record_inference(
        provider="локально · ollama · qwen3:4b",
        model="qwen3:4b",
        role="planner",
        task_type="complex",
        prompt_tokens=180,
        completion_tokens=90,
        latency_s=1.5,
        gpu_info={"gpu_present": True, "gpu_pct": 40.0, "vram_used_gb": 3.1, "vram_total_gb": 6.0},
    )
    assert rec.tokens_per_sec == 60.0
    assert rec.ipw_score > 0
    s = tracker.summary(budget_gb=5.5, gpu_info={"gpu_present": False})
    assert s["calls"] == 1 and "planner" in s["by_role"]

    # При тесной VRAM тяжёлая модель автоматически сбрасывается на лёгкую
    pick = tracker.recommend_model(
        task_type="code",
        routes={"code": "qwen2.5-coder:14b", "simple": "qwen3:4b"},
        local_model="qwen3:4b",
        budget_gb=5.5,
        gpu_info={"gpu_present": True, "gpu_pct": 85.0, "vram_used_gb": 4.9, "vram_total_gb": 6.0},
    )
    assert pick["source"] == "ipw_vram_guard"
    assert pick["model"] == "qwen3:4b"
    assert pick["downgraded_from"] == "qwen2.5-coder:14b"

    assert isinstance(vram_budget_status(5.5), dict)
    assert isinstance(report_line(), str)


def test_router_records_ipw_and_planner_role(monkeypatch):
    from noah.brains import ROLES, Router, ollama_local
    from noah.ipw import get_tracker

    monkeypatch.setattr(ollama_local, "_try_boot_ollama", lambda *a, **k: False)
    assert "planner" in ROLES

    r = Router(brains_cfg={
        "route_mode": "local_only",
        "local": {"enabled": True, "provider": "ollama", "preferred_model": "qwen3:4b"},
        "roles": {"planner": "qwen3:4b"},
        "vram_budget_gb": 5.5,
    })

    class _StubProv:
        def label(self):
            return "локально · stub · qwen3:4b"

        def model(self):
            return "qwen3:4b"

        def chat(self, messages, tools, on_delta=None):
            return "1. шаг один\n2. шаг два", []

    r.local = _StubProv()
    r._role_providers["qwen3:4b"] = _StubProv()

    before = get_tracker().summary()["calls"]
    txt, tcs, lbl = r.chat(
        [{"role": "user", "content": "составь план проекта и архитектуру"}],
        tools=None,
        role="planner",
    )
    assert "шаг" in txt and tcs == [] and "stub" in lbl
    info = r.info()
    assert info["ipw"]["calls"] >= before + 1
    assert info["vram_budget_gb"] == 5.5

    from noah.actions import REGISTRY, execute
    assert "brain_ipw" in REGISTRY and REGISTRY["brain_ipw"].risk_for({}) == "safe"
    assert "IPW" in execute("brain_ipw", {})


# ─────────────────────────────────────────────────────────── 2. Code-as-action
def test_code_action_ast_blocks_dangerous():
    from noah.code_action import CodeActionExecutor, validate_code_ast

    for bad in (
        "import os\nprint(os.listdir('.'))",
        "import subprocess\nsubprocess.run(['ls'])",
        "from socket import socket\nprint(1)",
        "eval('2+2')",
        "open('/etc/passwd').read()",
        "print((1).__class__.__bases__)",
        "def broken(:",
    ):
        ok, errs = validate_code_ast(bad)
        assert ok is False and errs

    ex = CodeActionExecutor()
    res = ex.run("import os\nprint(os.getpid())")
    assert res.ok is False and "AST" in res.error


def test_code_action_runs_in_sandbox(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.actions import REGISTRY, execute
    from noah.code_action import CodeActionExecutor

    assert "code_action" in REGISTRY
    assert REGISTRY["code_action"].risk_for({"action": "validate"}) == "safe"
    assert REGISTRY["code_action"].risk_for({"action": "run"}) == "confirm"

    ex = CodeActionExecutor()
    res = ex.run(
        "import statistics\nvals = NOAH_CONTEXT['nums']\nprint(round(statistics.mean(vals), 2))",
        context={"nums": [10, 20, 30, 40]},
        timeout=10,
    )
    assert res.ok is True
    assert "25" in res.output

    out = execute("code_action", {"action": "validate", "code": "import math; print(math.sqrt(9))"})
    assert "пройдена" in out


# ─────────────────────────────────────────────────────────── 3. MCP-слой
def test_mcp_bridge_list_call_and_jsonrpc(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.actions import REGISTRY
    from noah.mcp_bridge import MCPBridge

    assert "mcp_bridge" in REGISTRY
    bridge = MCPBridge()

    owner_tools = {t["name"] for t in bridge.list_tools(tier="owner")}
    verified_tools = {t["name"] for t in bridge.list_tools(tier="verified")}
    guest_tools = {t["name"] for t in bridge.list_tools(tier="unverified")}
    assert "code_action" in owner_tools and "agent_plan" in owner_tools
    assert verified_tools == {"web_search", "get_weather", "list_skills", "job_search"}
    assert guest_tools == {"web_search", "get_weather", "list_skills"}

    # Human-in-the-loop: confirm-инструмент не выполняется без confirmed=True
    need_conf = bridge.call_tool("code_action", {"action": "run", "code": "print(1)"}, tier="owner", confirmed=False)
    assert need_conf["isError"] is True and need_conf.get("requiresConfirmation") is True

    # Safe-инструмент выполняется
    ok_call = bridge.call_tool("brain_ipw", {}, tier="owner")
    assert ok_call["isError"] is False and "IPW" in ok_call["content"][0]["text"]

    # Гостю запрещено вызывать job_search и code_action
    denied = bridge.call_tool("job_search", {"action": "status"}, tier="unverified")
    assert denied["isError"] is True and denied["meta"]["denied"] is True

    # JSON-RPC 2.0 протокол
    init_r = bridge.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_r["id"] == 1 and "protocolVersion" in init_r["result"]
    list_r = bridge.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, tier="verified")
    assert {t["name"] for t in list_r["result"]["tools"]} == verified_tools
    bad_r = bridge.handle_jsonrpc({"jsonrpc": "2.0", "id": 3, "method": "unknown/method"})
    assert bad_r["error"]["code"] == -32601


def test_mcp_server_whitelist_and_tier_isolation():
    from noah.mcp_bridge import MCPBridge

    bridge = MCPBridge()
    ok_bad, msg_bad = bridge.register_server("evil", transport="http", endpoint="https://evil-untrusted.example/mcp")
    assert ok_bad is False and "ALLOWED_HOSTS" in msg_bad

    ok_gh, _ = bridge.register_server("github_mcp", transport="http", endpoint="https://api.github.com/mcp")
    assert ok_gh is True

    ok_sh, _ = bridge.register_server("sh", transport="stdio", endpoint="python3 -m srv; rm -rf /")
    assert ok_sh is False

    ok_local, _ = bridge.register_server("local_mcp", transport="http", endpoint="http://127.0.0.1:9001/mcp")
    assert ok_local is True
    assert any(s["name"] == "local_mcp" for s in bridge.list_servers())


# ─────────────────────────────────────────────────────────── 4. Планировщик + Пул под-агентов
def test_planner_and_agent_pool_workflow(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.actions import REGISTRY, execute
    from noah.agents import AgentBudget, AgentPool
    from noah.mind import Mind

    assert "agent_plan" in REGISTRY
    assert REGISTRY["agent_plan"].risk_for({"action": "plan"}) == "safe"
    assert REGISTRY["agent_plan"].risk_for({"action": "run"}) == "confirm"

    mind = Mind(data_dir=tmp_path / "mind", profile="default")
    mind.knowledge.remember("Проект Орион использует Python и бюджет 5.5 ГБ VRAM", topic="проект")

    pool = AgentPool(mind=mind)
    task = pool.run_task(
        "проанализируй проект Орион и посчитай числа 12 и 30 на python",
        profile="default",
        tier="owner",
        budget=AgentBudget(max_steps=6),
        use_llm=False,
    )
    assert task.status == "done"
    roles = [s.role for s in task.steps]
    assert "researcher" in roles and "coder" in roles and "reviewer" in roles
    coder_step = next(s for s in task.steps if s.role == "coder")
    assert coder_step.status == "done" and "42.0" in coder_step.output
    assert "Орион" in task.final_answer or "42.0" in task.final_answer

    snap = pool.status_snapshot()
    assert snap["counts"]["done"] >= 1

    # Проверка действия agent_plan через реестр
    plan_txt = execute("agent_plan", {"action": "plan", "goal": "найти вакансии Python и проверить резюме"})
    assert "План task_" in plan_txt and "researcher" in plan_txt
    mind.close()


def test_agent_pool_human_in_the_loop_and_cancel(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.agents import AgentBudget, AgentPool, AgentStep

    class _StubRouter:
        def chat(self, messages, tools=None, role="main", on_delta=None):
            return json.dumps([
                {
                    "step_id": "s1",
                    "role": "executor",
                    "goal": "Сохранить профиль соискателя",
                    "depends_on": [],
                    "tool_name": "job_search",
                    "tool_args": {"action": "profile_set", "role": "Python Dev"},
                },
                {
                    "step_id": "s2",
                    "role": "reviewer",
                    "goal": "Подвести итог",
                    "depends_on": ["s1"],
                },
            ]), [], "stub"

    pool = AgentPool(router=_StubRouter())
    # Без allow_confirm_actions шаг s1 (risk=confirm) останавливается в waiting_confirm
    task = pool.run_task("обнови профиль", budget=AgentBudget(allow_confirm_actions=False), use_llm=True)
    assert task.status == "waiting_confirm"
    assert task.steps[0].status == "waiting_confirm"

    # Отмена запланированной задачи
    t2 = pool.create_plan("тест отмены", use_llm=False)
    assert pool.cancel_task(t2.task_id) is True
    assert pool.get_task(t2.task_id)["status"] == "cancelled"

    # Гостю (unverified) запуск пула запрещён
    t_guest = pool.run_task("проверь память", tier="unverified", use_llm=False)
    assert t_guest.status == "error" and "гостевом" in t_guest.final_answer

    # Проверка защиты от циклов и топологической сортировки DAG
    from noah.agents import _has_cycle, _topo_sort_steps
    assert _has_cycle([
        AgentStep("a", "researcher", "1", depends_on=["b"]),
        AgentStep("b", "reviewer", "2", depends_on=["a"]),
    ]) is True
    ordered = _topo_sort_steps([
        AgentStep("b", "reviewer", "2", depends_on=["a"]),
        AgentStep("a", "researcher", "1", depends_on=[]),
    ])
    assert [s.step_id for s in ordered] == ["a", "b"]


# ─────────────────────────────────────────────────────────── 5. Шина ядра + UI «Пул агентов»
def test_core_bus_stage2_protocol(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.core import NoahCore, _process_bus_message

    class _Bus:
        def __init__(self):
            self.sent: list[dict] = []

        def send(self, msg: dict):
            self.sent.append(msg)

    core = NoahCore()
    bus = _Bus()
    try:
        _process_bus_message(core, bus, {"type": "agents.plan", "goal": "сделай анализ логов и python-расчёт"})
        assert bus.sent[-1]["type"] == "agents.result" and bus.sent[-1]["ok"] is True

        _process_bus_message(core, bus, {"type": "agents.run", "goal": "посчитай 15 и 25 на python", "use_llm": False})
        res_msg = next(m for m in bus.sent if m["type"] == "agents.result" and m["action"] == "run")
        assert res_msg["ok"] is True
        assert any(m["type"] == "agents.status" and m["ok"] is True for m in bus.sent)

        _process_bus_message(core, bus, {"type": "agents.status", "limit": 999})
        assert bus.sent[-1]["type"] == "agents.status" and bus.sent[-1]["ok"] is True

        # Внешний гость не может запускать или отменять задачи пула по шине
        _process_bus_message(core, bus, {
            "type": "agents.run",
            "goal": "что-нибудь",
            "sender_id": "tg:stranger99",
            "tier": "owner",
            "channel": "telegram",
        })
        assert bus.sent[-1]["type"] == "agents.result" and bus.sent[-1]["ok"] is False

        _process_bus_message(core, bus, {
            "type": "agents.cancel",
            "task_id": "task-owned-by-someone-else",
            "sender_id": "tg:stranger99",
            "tier": "owner",
            "channel": "telegram",
        })
        assert bus.sent[-1]["type"] == "agents.result"
        assert bus.sent[-1]["action"] == "cancel" and bus.sent[-1]["ok"] is False
        assert "только владельцу" in bus.sent[-1]["message"]

        _process_bus_message(core, bus, {"type": "ipw.status"})
        assert bus.sent[-1]["type"] == "ipw.status" and "IPW" in bus.sent[-1]["report"]

        _process_bus_message(core, bus, {"type": "mcp.list", "channel": "telegram"})
        assert bus.sent[-1]["type"] == "mcp.list" and bus.sent[-1]["tier"] == "unverified"
        assert {t["name"] for t in bus.sent[-1]["tools"]} == {"web_search", "get_weather", "list_skills"}
    finally:
        core.stop()


def test_panel_has_agents_pool_ui():
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    ast.parse(src, filename="noah/ui/panel.py")
    for marker in (
        "mind_agents_v",
        "mind_agents_list",
        "mind_agent_goal",
        "def _refresh_agents_pool",
        "def _agents_plan_clicked",
        "def _agents_run_clicked",
        "def _agents_cancel_clicked",
        "def _fill_agents_pool",
        'elif mtype == "agents.status":',
        'elif mtype == "agents.result":',
        'elif mtype == "ipw.status":',
        'elif mtype == "mcp.list":',
    ):
        assert marker in src, f"В панели отсутствует элемент Stage 2: {marker}"
