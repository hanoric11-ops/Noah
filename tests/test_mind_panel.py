"""v0.33.13: статическая проверка панели «Разум».

PySide6 не установлен в тест-окружении, поэтому UI проверяется
статически: наличие страницы, навигации, протокола mind.* и
обработки сообщений в Panel. GUI-поведение проверяется вручную.
"""
PANEL = "noah/ui/panel.py"
CORE = "noah/core.py"


def _read(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if path == PANEL:
        with open("noah/ui/panel_knowledge_mixin.py", encoding="utf-8") as f:
            text += "\n" + f.read()
    return text


def test_panel_has_mind_page():
    text = _read(PANEL)
    assert "def _mind_page(self)" in text
    assert "PAGE_MIND" in text
    assert "PAGE_LABELS" in text and '"Разум"' in text
    # страница в stack и навигация
    assert "self.stack.addWidget(self._mind_page())" in text
    assert "(12, \"brain\", \"Разум\")" in text


def test_panel_switch_page_mind():
    text = _read(PANEL)
    assert "elif idx == self.PAGE_MIND:" in text
    assert "self._refresh_mind()" in text


def test_panel_handles_mind_bus_messages():
    text = _read(PANEL)
    for mtype in ("mind.status", "mind.list", "mind.result"):
        assert f"elif mtype == \"{mtype}\":" in text


def test_panel_mind_controls():
    text = _read(PANEL)
    # память / идеи / модули + действия
    assert "self.mind_notes_list" in text
    assert "self.mind_ideas_list" in text
    assert "self.mind_modules_list" in text
    assert "_mind_add_note" in text and "_mind_del_note" in text
    assert "_mind_add_idea" in text and "_mind_approve_idea" in text
    assert "_mind_done_idea" in text and "_mind_reject_idea" in text
    assert "_mind_run_module" in text
    assert "_mind_toggle_evolve" in text and "_mind_review" in text


def test_panel_mind_graph_block():
    """v0.33.27: блок графа знаний в панели Разум."""
    text = _read(PANEL)
    assert "self.mind_graph_text" in text
    assert "self.mind_graph_v" in text
    assert "_mind_graph_stats" in text and "_mind_graph_find" in text
    # действия через протокол mind.action
    assert '"action": "graph_stats"' in text
    assert '"action": "graph_query"' in text
    # обработка ответов разума
    assert 'elif action == "graph_stats":' in text
    assert 'elif action == "graph_query":' in text


def test_core_mind_protocol():
    bus = _read("noah/core_bus.py")
    handler = _read("noah/core_handlers/mind.py")
    # протокол в списке известных типов и делегирование в feature handler
    for mtype in ("mind.status", "mind.list", "mind.action"):
        assert mtype in bus
    assert '"mind.status",' in bus and '"mind.list",' in bus
    assert '"mind.action",' in bus
    assert 'if msg_type in {"mind.status", "mind.list", "mind.action"}:' in bus
    assert "handle_mind(core, bus, message)" in bus
    # обработка находится в выделенном handler, контракт ответов не изменился
    assert 'if msg_type == "mind.status":' in handler
    assert 'if msg_type == "mind.list":' in handler
    assert 'if msg_type == "mind.action":' in handler
    assert "evolve_enabled()" in handler  # флаг саморазвития для панели
