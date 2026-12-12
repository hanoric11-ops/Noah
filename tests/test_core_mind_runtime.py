"""Tests for Mind runtime bridges and startup recovery initialization."""
from __future__ import annotations

from types import SimpleNamespace


def test_mind_bootstrap_and_confirmation_keep_constructor_order(monkeypatch, tmp_path):
    from noah.mind import evolution
    from noah.core_mind_runtime import confirm_mind_startup, initialize_mind

    events = []
    data_dir = tmp_path / "data"
    config = {"mind": {"enabled": True}}
    memory = object()
    usage_summary = object()
    evolution_store = object()

    class _Mind:
        def __init__(self, **kwargs):
            events.append(("mind", kwargs))
            self.evolution = evolution_store

        def set_dialogue_memory(self, value):
            events.append(("dialogue_memory", value))

    class _Recovery:
        def __init__(self, value):
            events.append(("recovery", value))

        def startup_begin_boot(self):
            events.append(("startup_begin_boot",))
            return {"pending": True}

        def confirm_boot_ok(self):
            events.append(("confirm_boot_ok",))

    monkeypatch.setattr(evolution, "UpdateRecovery", _Recovery)
    core = SimpleNamespace(
        _config=config,
        _profile="Alice",
        _selfdev_usage=SimpleNamespace(summary=usage_summary),
        _memory=memory,
        _journal_file=data_dir / "journal.log",
    )

    initialize_mind(
        core,
        mind_factory=_Mind,
        migrate_mind_db=lambda path: events.append(("migrate", path)),
        app_data_dir=lambda: events.append(("app_data_dir",)) or data_dir,
        journal_log_fn=lambda *args, **kwargs: events.append(("log", args, kwargs)),
    )
    confirm_mind_startup(core)

    assert core._mind is not None
    assert core._recovery_startup == {"pending": True}
    assert events == [
        ("app_data_dir",),
        ("migrate", data_dir),
        ("app_data_dir",),
        (
            "mind",
            {
                "data_dir": data_dir / "mind",
                "profile": "Alice",
                "cfg": config,
                "usage_provider": usage_summary,
            },
        ),
        ("dialogue_memory", memory),
        ("recovery", evolution_store),
        ("startup_begin_boot",),
        ("recovery", evolution_store),
        ("confirm_boot_ok",),
    ]


def test_mind_bootstrap_keeps_optional_and_recovery_failures_isolated(
    monkeypatch, tmp_path,
):
    from noah.mind import evolution
    from noah.core_mind_runtime import initialize_mind

    no_calls = []
    disabled = SimpleNamespace(
        _config={"mind": {"enabled": False}},
        _profile="default",
        _selfdev_usage=None,
        _memory=object(),
        _journal_file=None,
    )
    initialize_mind(
        disabled,
        mind_factory=lambda **_kwargs: no_calls.append("factory"),
        migrate_mind_db=lambda _path: no_calls.append("migration"),
        app_data_dir=lambda: no_calls.append("data_dir"),
        journal_log_fn=lambda *_args, **_kwargs: no_calls.append("log"),
    )
    assert disabled._mind is None
    assert no_calls == []

    class _Mind:
        evolution = object()

        def set_dialogue_memory(self, _memory):
            pass

    class _Recovery:
        def __init__(self, _evolution):
            pass

        def startup_begin_boot(self):
            raise RuntimeError("recovery unavailable")

    monkeypatch.setattr(evolution, "UpdateRecovery", _Recovery)
    enabled = SimpleNamespace(
        _config={"mind": {"enabled": True}},
        _profile="default",
        _selfdev_usage=None,
        _memory=object(),
        _journal_file=tmp_path / "journal.log",
    )
    initialize_mind(
        enabled,
        mind_factory=lambda **_kwargs: _Mind(),
        migrate_mind_db=lambda _path: None,
        app_data_dir=lambda: tmp_path,
        journal_log_fn=lambda *_args, **_kwargs: None,
    )
    assert enabled._mind is not None
    assert enabled._recovery_startup is None


def test_mind_preprocess_and_context_keep_optional_failures_soft():
    from noah.core_mind_runtime import mind_context, preprocess_mind

    logs = []
    log_fn = lambda *args, **kwargs: logs.append((args, kwargs))
    unavailable = SimpleNamespace(_mind=None, _journal_file="journal.log")
    assert preprocess_mind(unavailable, "question", journal_log_fn=log_fn) is None
    assert mind_context(unavailable, "question") is None
    assert logs == []

    class _WorkingMind:
        def preprocess(self, text):
            return f"quick:{text}"

        def context_block(self, text):
            return f"facts:{text}"

    working = SimpleNamespace(_mind=_WorkingMind(), _journal_file=None)
    assert preprocess_mind(working, "hello", journal_log_fn=log_fn) == "quick:hello"
    assert mind_context(working, "hello") == "facts:hello"

    class _BrokenMind:
        def preprocess(self, _text):
            raise ValueError("preprocess unavailable")

        def context_block(self, _text):
            raise RuntimeError("context unavailable")

    broken = SimpleNamespace(_mind=_BrokenMind(), _journal_file="journal.log")
    assert preprocess_mind(broken, "hello", journal_log_fn=log_fn) is None
    assert mind_context(broken, "hello") is None
    assert logs == [
        (
            ("ядро", "mind_preprocess_error"),
            {
                "detail": "ValueError: preprocess unavailable",
                "level": "e",
            },
        ),
    ]


def test_sync_preference_to_mind_remembers_and_indexes_normalized_value():
    from noah.core_mind_runtime import sync_preference_to_mind

    events = []

    class _Knowledge:
        def remember(self, note_text, **kwargs):
            events.append(("remember", note_text, kwargs))
            return "note-42"

    class _Semantic:
        def index_note(self, note_id, note_text, **kwargs):
            events.append(("index_note", note_id, note_text, kwargs))

        def cognify(self, value, **kwargs):
            events.append(("cognify", value, kwargs))

    core = SimpleNamespace(
        _mind=SimpleNamespace(knowledge=_Knowledge(), semantic=_Semantic()),
    )
    sync_preference_to_mind(core, " привычки ", " зелёный чай ")
    sync_preference_to_mind(core, "привычки", "   ")

    assert events == [
        (
            "remember",
            "привычки: зелёный чай",
            {
                "topic": "привычки",
                "kind": "привычка",
                "importance": 2,
                "source": "личные_данные",
            },
        ),
        (
            "index_note",
            "note-42",
            "привычки: зелёный чай",
            {"source": "личные_данные", "topic": "привычки"},
        ),
        (
            "cognify",
            "зелёный чай",
            {
                "source": "личные_данные",
                "topic": "привычки",
                "store_note": False,
                "note_id": "note-42",
            },
        ),
    ]


def test_mind_tool_handler_reports_missing_mind_and_forwards_action():
    from noah.core_mind_runtime import handle_mind_tool

    unavailable = SimpleNamespace(_mind=None)
    assert handle_mind_tool(unavailable, "status") == {
        "status": "error",
        "message": "Разум недоступен",
    }

    calls = []
    mind = SimpleNamespace(
        mind_action=lambda action, **kwargs: calls.append((action, kwargs)) or {"ok": True},
    )
    result = handle_mind_tool(SimpleNamespace(_mind=mind), "search", topic="habits")

    assert result == {"ok": True}
    assert calls == [("search", {"topic": "habits"})]


def test_mind_database_migration_moves_only_legacy_mind_tables(tmp_path):
    import sqlite3

    from noah.core_mind_runtime import migrate_mind_database

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    legacy_db = data_dir / "memory.db"
    with sqlite3.connect(legacy_db) as conn:
        conn.executescript(
            """
            CREATE TABLE messages (id INTEGER PRIMARY KEY, content TEXT);
            CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT);
            CREATE TABLE note_versions (id INTEGER PRIMARY KEY, note_id INTEGER, body TEXT);
            CREATE TABLE reflections (id INTEGER PRIMARY KEY, kind TEXT, body TEXT);
            INSERT INTO messages VALUES (1, 'dialogue stays put');
            INSERT INTO notes VALUES (7, 'preference');
            INSERT INTO note_versions VALUES (8, 7, 'version');
            INSERT INTO reflections VALUES (9, 'lesson', 'reflection');
            """
        )

    logs = []
    migrate_mind_database(
        data_dir,
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )

    mind_db = data_dir / "mind" / "memory.db"
    assert mind_db.is_file()
    with sqlite3.connect(mind_db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert tables == {"notes", "note_versions", "reflections"}
        assert conn.execute("SELECT id, body FROM notes").fetchall() == [(7, "preference")]
        assert conn.execute("SELECT id, note_id, body FROM note_versions").fetchall() == [
            (8, 7, "version"),
        ]
        assert conn.execute("SELECT id, kind, body FROM reflections").fetchall() == [
            (9, "lesson", "reflection"),
        ]
    with sqlite3.connect(legacy_db) as conn:
        assert conn.execute("SELECT content FROM messages").fetchall() == [
            ("dialogue stays put",),
        ]

    # An existing destination makes the one-time migration a no-op.
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("INSERT INTO notes VALUES (10, 'later')")
    migrate_mind_database(data_dir, journal_log_fn=lambda *_args, **_kwargs: None)
    with sqlite3.connect(mind_db) as conn:
        assert conn.execute("SELECT id FROM notes ORDER BY id").fetchall() == [(7,)]
    assert len(logs) == 1
    assert logs[0][0] == ("ядро", "mind_db_migrated")
