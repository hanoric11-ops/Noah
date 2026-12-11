"""Usage aggregates reach selfdev only by opt-in and through a local-only route."""
from __future__ import annotations

import pytest


def _usage_rows():
    return [
        {
            "source": "os_app",
            "subject_id": "Firefox.exe",
            "time_bucket": "morning",
            "uses": 3,
            "active_seconds": 420,
            "days": 2,
            "window_title": "private window title must be discarded",
        },
        {
            "source": "noah_function",
            "subject_id": "files_search",
            "time_bucket": "afternoon",
            "uses": 5,
            "active_seconds": 0,
            "days": 3,
        },
        {
            "source": "os_app",
            "subject_id": "https://example.invalid/private",
            "time_bucket": "night",
            "uses": 1,
            "active_seconds": 60,
            "days": 1,
        },
        {
            "source": "noah_function",
            "subject_id": "files_read",
            "time_bucket": "evening",
            "uses": 2,
            "active_seconds": 10,
            "days": 1,
        },
        {
            "source": "os_app",
            "subject_id": "private-app.exe",
            "time_bucket": "lunch",
            "uses": 2,
            "active_seconds": 60,
            "days": 1,
        },
    ]


def test_evolution_rechecks_and_bounds_opt_in_usage_aggregates(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    calls = []

    def provider(*, limit):
        calls.append(limit)
        return _usage_rows()

    disabled = EvolutionEngine(
        tmp_path / "disabled",
        usage_provider=provider,
        usage_patterns_enabled=False,
    )
    try:
        assert "usage_patterns" not in disabled.collect_facts()
        assert calls == []
    finally:
        disabled._ideas_conn.close()

    enabled = EvolutionEngine(
        tmp_path / "enabled",
        usage_provider=provider,
        usage_patterns_enabled=True,
    )
    try:
        facts = enabled.collect_facts()
        assert calls == [20]
        assert facts["usage_patterns"] == [
            {
                "source": "os_app",
                "subject_id": "firefox.exe",
                "time_bucket": "morning",
                "uses": 3,
                "active_seconds": 420,
                "days": 2,
            },
            {
                "source": "noah_function",
                "subject_id": "files_search",
                "time_bucket": "afternoon",
                "uses": 5,
                "active_seconds": 0,
                "days": 3,
            },
        ]
        assert "window_title" not in repr(facts["usage_patterns"])
        prompt_without_opt_in = enabled._facts_text(facts, [])
        assert "firefox.exe" not in prompt_without_opt_in
    finally:
        enabled._ideas_conn.close()


def test_usage_summary_balances_functions_and_desktop_apps(tmp_path):
    from noah.selfdev_worker import UsagePatternStore

    store = UsagePatternStore(tmp_path / "usage.sqlite3", retention_days=30)
    try:
        for index in range(6):
            store.record("noah_function", f"action_{index}", event_count=100)
        store.record("os_app", "firefox.exe", active_seconds=1200)
        store.record("os_app", "editor.exe", active_seconds=800)

        items = store.summary(limit=4)
        assert len(items) == 4
        assert sum(item["source"] == "noah_function" for item in items) == 2
        assert sum(item["source"] == "os_app" for item in items) == 2
    finally:
        store.close()


def test_mind_config_is_a_second_opt_in_gate(tmp_path):
    from noah.mind import Mind

    calls = []

    def provider(*, limit):
        calls.append(limit)
        return _usage_rows()

    mind = Mind(
        data_dir=tmp_path / "mind",
        cfg={"mind": {"usage_patterns": {"enabled": False}}},
        usage_provider=provider,
    )
    try:
        assert "usage_patterns" not in mind.evolution.collect_facts()
        assert calls == []
    finally:
        mind.knowledge.close()
        mind.evolution._ideas_conn.close()


def test_usage_derived_reflections_follow_configured_retention(tmp_path):
    import time

    from noah.mind.evolution import EvolutionEngine
    from noah.mind.memory import KnowledgeStore

    knowledge = KnowledgeStore(tmp_path / "memory.db", profile="alice")
    try:
        expired_id = knowledge.add_reflection("usage_selfdev", "expired", "old insight")
        kept_id = knowledge.add_reflection("usage_selfdev", "current", "current insight")
        ordinary_id = knowledge.add_reflection("самоанализ", "ordinary", "ordinary report")
        cutoff = time.time() - 8 * 24 * 60 * 60
        with knowledge._lock:
            knowledge._conn.execute(
                "UPDATE reflections SET ts = ? WHERE id IN (?, ?)",
                (cutoff, expired_id, ordinary_id),
            )
            knowledge._conn.commit()

        engine = EvolutionEngine(
            tmp_path / "mind",
            knowledge=knowledge,
            cfg={"usage_patterns": {"retention_days": 7}},
        )
        try:
            reflection_ids = {item["id"] for item in knowledge.reflections(limit=20)}
            assert expired_id not in reflection_ids
            assert kept_id in reflection_ids
            assert ordinary_id in reflection_ids
        finally:
            engine._ideas_conn.close()
    finally:
        knowledge.close()


def test_evolution_usage_opt_in_can_be_reconfigured_live(tmp_path):
    from noah.mind.evolution import EvolutionEngine
    from noah.mind.memory import KnowledgeStore

    knowledge = KnowledgeStore(tmp_path / "memory.db", profile="alice")
    provider_rows = [{
        "source": "noah_function",
        "subject_id": "files_search",
        "time_bucket": "morning",
        "uses": 2,
        "active_seconds": 0,
        "days": 1,
    }]
    engine = EvolutionEngine(
        tmp_path / "mind",
        knowledge=knowledge,
        cfg={"usage_patterns": {"enabled": False, "retention_days": 90}},
        usage_patterns_enabled=False,
    )
    try:
        assert engine._collect_usage_patterns() is None
        engine.configure_usage_patterns(
            enabled=True,
            retention_days=7,
            usage_provider=lambda **_kwargs: provider_rows,
        )
        assert engine._collect_usage_patterns() == provider_rows
        assert engine._usage_retention_days == 7

        engine.configure_usage_patterns(
            enabled=False,
            retention_days=7,
            usage_provider=lambda **_kwargs: provider_rows,
        )
        assert engine._collect_usage_patterns() is None
        assert engine._usage_provider is None
    finally:
        engine._ideas_conn.close()
        knowledge.close()


def test_revoking_consent_during_local_usage_analysis_prevents_persistence(tmp_path):
    from noah.mind.evolution import EvolutionEngine
    from noah.mind.memory import KnowledgeStore

    knowledge = KnowledgeStore(tmp_path / "memory.db", profile="alice")
    usage_rows = [{
        "source": "noah_function",
        "subject_id": "files_search",
        "time_bucket": "morning",
        "uses": 2,
        "active_seconds": 0,
        "days": 1,
    }]
    engine = None

    def local_brain(_system, _user, **kwargs):
        assert kwargs.get("local_only") is True
        engine.configure_usage_patterns(
            enabled=False, retention_days=90, usage_provider=None,
        )
        return "ВЫВОД: локальная проверка завершена."

    engine = EvolutionEngine(
        tmp_path / "mind",
        knowledge=knowledge,
        brain=local_brain,
        cfg={"usage_patterns": {"enabled": True, "retention_days": 90}},
        usage_provider=lambda **_kwargs: usage_rows,
        usage_patterns_enabled=True,
        brain_local_only=True,
    )
    engine.collect_facts = lambda: {"usage_patterns": usage_rows}
    try:
        result = engine._run_cycle_safe("test")
        assert "не сохранен" in result
        assert knowledge.reflections(limit=10) == []
        assert list(engine.reviews_dir.glob("*.md")) == []
    finally:
        engine._ideas_conn.close()
        knowledge.close()


def test_consent_revocation_wins_if_it_arrives_before_usage_reflection_commit(tmp_path):
    import threading

    from noah.mind.evolution import EvolutionEngine
    from noah.mind.memory import KnowledgeStore

    knowledge = KnowledgeStore(tmp_path / "memory.db", profile="alice")
    usage_rows = [{
        "source": "noah_function",
        "subject_id": "files_search",
        "time_bucket": "morning",
        "uses": 2,
        "active_seconds": 0,
        "days": 1,
    }]
    engine = EvolutionEngine(
        tmp_path / "mind",
        knowledge=knowledge,
        brain=lambda *_args, **_kwargs: "ВЫВОД: локальный анализ выполнен.",
        cfg={"usage_patterns": {"enabled": True, "retention_days": 90}},
        usage_provider=lambda **_kwargs: usage_rows,
        usage_patterns_enabled=True,
        brain_local_only=True,
    )
    engine.collect_facts = lambda: {"usage_patterns": usage_rows}
    reached_archive = threading.Event()
    continue_cycle = threading.Event()
    engine._prune_reviews = lambda *_args, **_kwargs: (
        reached_archive.set(), continue_cycle.wait(timeout=5),
    )
    result = []
    thread = threading.Thread(
        target=lambda: result.append(engine._run_cycle_safe("test")),
    )
    try:
        thread.start()
        assert reached_archive.wait(timeout=5)
        engine.configure_usage_patterns(
            enabled=False, retention_days=90, usage_provider=None,
        )
        continue_cycle.set()
        thread.join(timeout=5)
        assert not thread.is_alive()
        assert result and "не сохранен" in result[0]
        assert knowledge.reflections(limit=10) == []
    finally:
        continue_cycle.set()
        thread.join(timeout=5)
        engine._ideas_conn.close()
        knowledge.close()


def test_clearing_usage_reflections_is_profile_scoped(tmp_path):
    from noah.mind.memory import KnowledgeStore

    knowledge = KnowledgeStore(tmp_path / "memory.db", profile="alice")
    try:
        alice_id = knowledge.add_reflection("usage_selfdev", "alice", "usage insight")
        bob_id = knowledge.add_reflection(
            "usage_selfdev", "bob", "another insight", profile="bob",
        )
        ordinary_id = knowledge.add_reflection("самоанализ", "alice", "ordinary")

        assert knowledge.clear_usage_reflections(profile="alice") == 1
        remaining = {item["id"] for item in knowledge.reflections(limit=20)}
        assert alice_id not in remaining
        assert bob_id not in remaining
        assert ordinary_id in remaining

        knowledge.profile = "bob"
        assert {item["id"] for item in knowledge.reflections(limit=20)} == {bob_id}
    finally:
        knowledge.close()


def test_scoped_profiles_do_not_retain_the_mutated_default_mind(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah.user_isolation import ScopedMemoryManager
    import noah.mind as mind_module

    class _FreshMind:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setattr(mind_module, "Mind", _FreshMind)
    default_memory = object()
    default_mind = object()
    manager = ScopedMemoryManager(
        memory_db_path=tmp_path / "memory.db",
        mind_dir=tmp_path / "mind",
        default_profile="Alice",
        default_memory=default_memory,
        default_mind=default_mind,
        cfg={"mind": {"usage_patterns": {"enabled": True}}},
    )

    manager.set_default_profile(
        "Bob", default_memory=default_memory, default_mind=default_mind,
    )
    assert "alice" not in manager._memories
    assert "alice" not in manager._minds

    alice_scope = SimpleNamespace(
        profile="alice", ephemeral=False, can_read_long_term=True,
    )
    bob_scope = SimpleNamespace(
        profile="bob", ephemeral=False, can_read_long_term=True,
    )
    alice_mind = manager.get_mind(alice_scope)
    assert isinstance(alice_mind, _FreshMind)
    assert alice_mind is not default_mind
    assert "usage_provider" not in alice_mind.kwargs
    assert manager.get_mind(bob_scope) is default_mind


def test_enabled_mind_reads_only_the_current_usage_profile(tmp_path):
    from noah.mind import Mind

    class _Profiles:
        active = "Alice"
        rows = {
            "Alice": [{
                "source": "os_app", "subject_id": "editor.exe",
                "time_bucket": "morning", "uses": 1,
                "active_seconds": 30, "days": 1,
            }],
            "Bob": [{
                "source": "os_app", "subject_id": "browser.exe",
                "time_bucket": "evening", "uses": 2,
                "active_seconds": 60, "days": 1,
            }],
        }

        def summary(self, *, limit):
            return self.rows[self.active][:limit]

    profiles = _Profiles()
    mind = Mind(
        data_dir=tmp_path / "mind",
        profile="Alice",
        cfg={"mind": {"usage_patterns": {"enabled": True}}},
        usage_provider=profiles.summary,
    )
    try:
        assert mind.evolution.collect_facts()["usage_patterns"][0]["subject_id"] == "editor.exe"
        # NoahCore switches the usage client before it switches the active Mind profile.
        profiles.active = "Bob"
        mind.set_profile("Bob")
        assert mind.evolution.collect_facts()["usage_patterns"][0]["subject_id"] == "browser.exe"
    finally:
        mind.knowledge.close()
        mind.evolution._ideas_conn.close()


def test_usage_informed_selfdev_is_local_and_profile_scoped(tmp_path):
    from noah.mind.evolution import EvolutionEngine
    from noah.mind.memory import KnowledgeStore

    knowledge = KnowledgeStore(tmp_path / "memory.db", profile="alice")
    calls = []

    def local_brain(system, user, *, local_only=False):
        calls.append({"system": system, "user": user, "local_only": local_only})
        return (
            "ВЫВОД: Firefox.exe часто используется в устойчивом рабочем сценарии Noah.\n"
            "УРОК: предлагать короткий путь для повторяемых задач.\n"
            "ИДЕЯ: закрепить быстрый доступ | упростить повседневный сценарий."
        )

    engine = EvolutionEngine(
        tmp_path / "mind",
        knowledge=knowledge,
        brain=local_brain,
        usage_provider=lambda *, limit: _usage_rows(),
        usage_patterns_enabled=True,
        brain_local_only=True,
    )
    try:
        report = engine._cycle("тест")
        assert calls and calls[0]["local_only"] is True
        assert "firefox.exe" in calls[0]["user"]
        assert "files_search" in calls[0]["user"]
        assert "Firefox.exe" not in report
        assert "firefox.exe" not in report.lower()
        assert engine.ideas() == []  # не записываем профильную идею в общий backlog
        alice_reflections = knowledge.reflections(limit=20)
        assert any("приложение" in item["body"].lower() for item in alice_reflections)
        knowledge.profile = "bob"
        assert not any(
            "приложение" in item["body"].lower()
            for item in knowledge.reflections(limit=20)
        )

        archived = next(engine.reviews_dir.glob("*.md")).read_text(encoding="utf-8")
        assert "firefox.exe" not in archived.lower()
        assert "files_search" not in archived
        assert '"included_in_local_only_request": true' in archived
        assert '"details_archived": false' in archived
    finally:
        knowledge.close()
        engine._ideas_conn.close()


def test_non_local_brain_never_receives_usage_aggregates(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    prompts = []

    def brain(system, user):
        prompts.append(user)
        return "ВЫВОД: система работает штатно и готова к улучшениям."

    engine = EvolutionEngine(
        tmp_path / "mind",
        brain=brain,
        usage_provider=lambda *, limit: _usage_rows(),
        usage_patterns_enabled=True,
        brain_local_only=False,
    )
    try:
        engine._cycle("тест")
        assert prompts
        assert "firefox.exe" not in prompts[0]
        assert "files_search" not in prompts[0]
        archived = next(engine.reviews_dir.glob("*.md")).read_text(encoding="utf-8")
        assert '"included_in_local_only_request": false' in archived
        assert "firefox.exe" not in archived.lower()
    finally:
        engine._ideas_conn.close()


def test_router_local_only_excludes_cloud_specialists_and_fallbacks():
    from noah.brains import BrainError, Router
    from noah.brains.ollama_local import FallbackNeeded

    class _Provider:
        requires_api_key = True
        supports_streaming = False

        def __init__(self, name, *, fail=False):
            self.name = name
            self.model = name
            self.base_url = (
                "http://127.0.0.1:11434" if name == "local"
                else "https://cloud.example"
            )
            self.fail = fail
            self.calls = 0

        def label(self):
            return self.name

        def chat(self, messages, tools, **kwargs):
            self.calls += 1
            if self.fail:
                raise FallbackNeeded("local model unavailable")
            return f"reply from {self.name}", []

    local = _Provider("local", fail=True)
    cloud = _Provider("cloud")
    router = Router(
        {
            "route_mode": "cloud_first",
            "local": {"enabled": False},
            "cloud": {"enabled": False},
        },
        {"block_cloud_on_card_numbers": False},
    )
    router.local = local
    router.cloud = cloud
    router.specialists = {"selfdev": cloud}
    router._local_for_role = lambda role, task_profile="", unlimited=False: local

    with pytest.raises(BrainError):
        router.chat(
            [{"role": "user", "content": "локальный анализ паттернов"}],
            tools=None,
            role="selfdev",
            local_only=True,
        )
    assert local.calls == 1
    assert cloud.calls == 0

    # A provider configured with a remote host is rejected even if it has the
    # nominal "local" role; local-only means loopback on this device.
    local.base_url = "https://model-host.example/v1"
    local.fail = False
    with pytest.raises(BrainError):
        router.chat(
            [{"role": "user", "content": "локальный анализ паттернов"}],
            tools=None,
            role="selfdev",
            local_only=True,
        )
    assert local.calls == 1
    assert cloud.calls == 0
