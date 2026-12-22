from types import SimpleNamespace

from noah.core_handlers.mind import handle_mind
from noah.mind.memory import MemoryConsolidator


def test_memory_bus_does_not_edit_another_active_profile(tmp_path):
    calls, replies = [], []
    mind = SimpleNamespace(mind_action=lambda *a, **kw: calls.append((a, kw)) or {"status": "ok"})
    core = SimpleNamespace(_profile="second", _mind=mind, _home_widgets_dir=tmp_path)
    bus = SimpleNamespace(send=replies.append)
    handle_mind(core, bus, {"type": "mind.action", "action": "forget", "id": 4,
                            "expected_profile": "first", "rid": "old"})
    assert not calls
    assert replies[-1]["rid"] == "old" and not replies[-1]["ok"]
    handle_mind(core, bus, {"type": "mind.action", "action": "daily_digest", "hours": 72,
                            "expected_profile": "second", "rid": "wanted"})
    action, kwargs = calls[0]
    assert action == ("daily_digest",) and kwargs["hours"] == 72
    assert not {"expected_profile", "rid"}.intersection(kwargs)
    assert replies[-1]["profile"] == "second" and replies[-1]["rid"] == "wanted"


def test_digest_recent_facts_use_selected_period():
    now = 1_000_000
    knowledge = SimpleNamespace(notes=lambda limit: [
        {"content": "two days old", "updated": now - 48 * 3600},
        {"content": "six days old", "updated": now - 144 * 3600},
    ], reflections=lambda limit: [])
    digest = MemoryConsolidator()
    for hours, expected in [(24, 0), (72, 1), (168, 2)]:
        result = digest.build_daily_digest(knowledge, hours=hours, now_ts=now)
        assert result["stats"]["recent_notes"] == expected
        assert f"{hours} ч" in result["markdown"]
        assert "обновлено за сутки" not in result["markdown"]
