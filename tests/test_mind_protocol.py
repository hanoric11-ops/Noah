"""v0.33.13: протокол «Разум» для панели (mind.* по шине).

Проверяет, что _process_bus_message ядра корректно обрабатывает
mind.status / mind.list / mind.action и отвечает в шину:
- mind.status → mind.status (ok + данные);
- mind.list   → mind.list   (kind: notes/ideas/reflections/modules);
- mind.action → mind.result (remember/idea_add/forget/evolve/run_module…);
- без Разума — честный ответ ok=False.
"""
class _FakeBus:
    """Заглушка шины: перехватывает отправленные сообщения."""

    def __init__(self):
        self.sent: list[dict] = []

    def send(self, msg: dict) -> None:
        self.sent.append(msg)


class _FakeCore:
    """Минимальный ядро-заглушка для _process_bus_message: только _mind."""

    def __init__(self, mind):
        self._mind = mind


def _make_mind(tmp_path):
    from noah.mind import Mind
    return Mind(data_dir=tmp_path / "mind", profile="test")


def _call_bus(core, bus, msg):
    from noah.core import _process_bus_message
    _process_bus_message(core, bus, msg)


def test_mind_status_ok(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    mind.knowledge.remember("любит пиццу", topic="еда")
    _call_bus(core, bus, {"type": "mind.status", "origin": "panel"})
    assert len(bus.sent) == 1
    m = bus.sent[0]
    assert m["type"] == "mind.status" and m["ok"] is True
    assert m["data"]["memory"]["notes"] == 1
    assert m["data"]["evolve"] is False
    assert "memory.db" not in str(m)  # нет чувствительных данных


def test_mind_list_notes_and_ideas(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    mind.knowledge.remember("факт один")
    mind.knowledge.remember("факт два")
    mind.evolution.idea_add("идея А")
    mind.evolution.idea_add("идея Б")

    _call_bus(core, bus, {"type": "mind.list", "kind": "notes",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.list" and m["kind"] == "notes" and m["ok"] is True
    assert len(m["items"]) == 2
    assert m["items"][0]["content"] in ("факт один", "факт два")

    _call_bus(core, bus, {"type": "mind.list", "kind": "ideas",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.list" and m["kind"] == "ideas" and m["ok"] is True
    assert len(m["items"]) == 2
    assert {it["status"] for it in m["items"]} == {"новая"}


def test_mind_list_modules_and_reflections(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.list", "kind": "modules",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.list" and m["kind"] == "modules" and m["ok"] is True
    assert isinstance(m["items"], list) and m["items"]

    _call_bus(core, bus, {"type": "mind.list", "kind": "reflections",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.list" and m["kind"] == "reflections"
    assert m["ok"] is True


def test_mind_action_remember_and_forget(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.action", "action": "remember",
                          "content": "хозяин любит кофе", "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.result" and m["action"] == "remember"
    assert m["ok"] is True and m["result"]["status"] == "ok"
    nid = m["result"]["id"]
    assert nid and mind.knowledge.find(nid)

    _call_bus(core, bus, {"type": "mind.action", "action": "forget",
                          "id": nid, "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.result" and m["action"] == "forget"
    assert m["ok"] is True
    assert mind.knowledge.find(nid) is None


def test_mind_action_idea_flow(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.action", "action": "idea_add",
                          "title": "идея из панели", "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is True and m["result"]["status"] == "ok"
    iid = m["result"]["id"]
    _call_bus(core, bus, {"type": "mind.action", "action": "approve_idea",
                          "id": iid, "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.result" and m["action"] == "approve_idea"
    assert m["ok"] is True


def test_mind_action_evolve_toggle(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.action", "action": "evolve_on",
                          "origin": "panel"})
    assert bus.sent[-1]["ok"] is True
    assert bus.sent[-1]["result"]["evolve"] is True
    _call_bus(core, bus, {"type": "mind.action", "action": "evolve_off",
                          "origin": "panel"})
    assert bus.sent[-1]["result"]["evolve"] is False


def test_mind_graph_link_and_query(tmp_path):
    """Граф знаний: связь создаётся, сущность находит свои связи."""
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_link",
                          "src": "Ноя", "dst": "Компьютер", "relation": "управляет",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is True and m["result"]["status"] == "ok"
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_query",
                          "name": "Ноя", "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is True and m["result"]["status"] == "ok"
    node = m["result"]["node"]
    assert node["name"] == "Ноя"
    assert any(l["to"] == "Компьютер" and l["relation"] == "управляет"
               for l in node["links"])
    # обратная связь
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_query",
                          "name": "Компьютер", "origin": "panel"})
    node = bus.sent[-1]["result"]["node"]
    assert any(l["from"] == "Ноя" for l in node["inbound"])


def test_mind_graph_stats_and_empty(tmp_path):
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    # пустой граф
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_stats",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is True and m["result"]["nodes"] == 0 and m["result"]["edges"] == 0
    # неизвестная сущность — не_найден (ядро ставит ok=False)
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_query",
                          "name": "Неизвестное", "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is False and m["result"]["status"] == "not_found"
    # связь с пустым именем — игнор (ok=False)
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_link",
                          "src": "", "dst": "Компьютер", "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is False and m["result"]["status"] == "ignored"


def test_mind_graph_context_in_dialog(tmp_path):
    """Граф знаний попадает в контекст диалога."""
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_link",
                          "src": "Ноя", "dst": "Компьютер", "relation": "управляет",
                          "origin": "panel"})
    ctx = mind.context_block("Как Ноя управляет компьютером?")
    assert ctx and "Граф знаний" in ctx
    assert "Ноя" in ctx and "управляет" in ctx
    # без ссылок на сущности — граф не подкладывается
    ctx2 = mind.context_block("Просто привет")
    assert ctx2 is None or "Граф знаний" not in ctx2


def test_mind_graph_export_import(tmp_path):
    """Граф знаний экспортируется и импортируется (общая память)."""
    mind = _make_mind(tmp_path)
    core = _FakeCore(mind)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_link",
                          "src": "Ноя", "dst": "Компьютер", "relation": "управляет",
                          "origin": "panel"})
    _call_bus(core, bus, {"type": "mind.action", "action": "graph_export",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["ok"] is True
    graph = m["result"]["graph"]
    assert any(n["name"] == "Ноя" for n in graph["nodes"])
    assert any(e["relation"] == "управляет" for e in graph["edges"])
    # импорт в пустой граф другого профиля/разума
    mind2 = _make_mind(tmp_path / "second")
    added = mind2.knowledge.graph_import(graph)
    assert added >= 2
    node = mind2.knowledge.graph_node("Компьютер")
    assert node and any(l["relation"] == "управляет" for l in node["inbound"])
    # исходящая связь для «Ноя»
    node2 = mind2.knowledge.graph_node("Ноя")
    assert node2 and any(l["to"] == "Компьютер" for l in node2["links"])


def test_mind_protocol_without_mind(tmp_path):
    core = _FakeCore(None)
    bus = _FakeBus()
    _call_bus(core, bus, {"type": "mind.status", "origin": "panel"})
    assert bus.sent[-1]["type"] == "mind.status" and bus.sent[-1]["ok"] is False
    _call_bus(core, bus, {"type": "mind.list", "kind": "notes",
                          "origin": "panel"})
    m = bus.sent[-1]
    assert m["type"] == "mind.list" and m["ok"] is False and m["items"] == []
    _call_bus(core, bus, {"type": "mind.action", "action": "remember",
                          "content": "x", "origin": "panel"})
    assert bus.sent[-1]["type"] == "mind.result" and bus.sent[-1]["ok"] is False
