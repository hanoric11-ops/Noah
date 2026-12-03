"""Тесты Этапа 1 (v0.37.1): ai-job-search, cognee-память, billion-context, изоляция пользователей."""
from __future__ import annotations

import pytest


def _set_tmp_data(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))


# ─────────────────────────────────────────────────────────── 1. ai-job-search
def test_job_search_registered_and_risk():
    from noah.actions import REGISTRY
    assert "job_search" in REGISTRY
    act = REGISTRY["job_search"]
    assert act.risk_for({"action": "status"}) == "safe"
    assert act.risk_for({"action": "match"}) == "safe"
    assert act.risk_for({"action": "cover_letter"}) == "safe"
    assert act.risk_for({"action": "interview_prep"}) == "safe"
    assert act.risk_for({"action": "search_urls"}) == "safe"
    assert act.risk_for({"action": "profile_set"}) == "confirm"
    assert act.risk_for({"action": "vacancy_add"}) == "confirm"
    assert act.risk_for({"action": "vacancy_update"}) == "confirm"


def test_job_search_skill_loaded():
    from noah.skills import SkillRegistry
    reg = SkillRegistry()
    names = {s["name"] for s in reg.list_skills()}
    assert "ai-job-search" in names
    ctx = reg.context_block("помоги найти вакансии и подготовить сопроводительное письмо")
    assert ctx and "ai-job-search" in ctx


def test_job_search_full_workflow(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.actions import execute

    out = execute("job_search", {
        "action": "profile_set",
        "role": "Backend Python Developer",
        "skills": "питон, постгрес, FastAPI, гит",
        "experience_years": 3,
        "work_format": "remote",
        "city": "Москва",
        "profile": "alice",
    })
    assert "сохранён" in out and "alice" in out

    prof = execute("job_search", {"action": "profile_get", "profile": "alice"})
    assert "python" in prof and "postgresql" in prof and "fastapi" in prof

    # Изоляция профиля в job_search: у bob пусто
    bob_prof = execute("job_search", {"action": "profile_get", "profile": "bob"})
    assert "пока пуст" in bob_prof

    v_out = execute("job_search", {
        "action": "vacancy_add",
        "profile": "alice",
        "title": "Senior Python Developer",
        "company": "TechCorp",
        "work_format": "remote",
        "requirements": "Нужен Python, PostgreSQL, Docker, Kubernetes, FastAPI",
    })
    assert "Вакансия #1 сохранена" in v_out

    m_out = execute("job_search", {
        "action": "match",
        "profile": "alice",
        "vacancy_id": 1,
    })
    assert "60%" in m_out
    assert "python" in m_out and "postgresql" in m_out and "fastapi" in m_out
    assert "docker" in m_out and "kubernetes" in m_out

    cl_ru = execute("job_search", {"action": "cover_letter", "profile": "alice", "vacancy_id": 1})
    assert "Senior Python Developer" in cl_ru and "TechCorp" in cl_ru
    cl_en = execute("job_search", {"action": "cover_letter", "profile": "alice", "vacancy_id": 1, "lang": "en"})
    assert "Subject: Application for Senior Python Developer" in cl_en

    prep = execute("job_search", {"action": "interview_prep", "profile": "alice", "vacancy_id": 1})
    assert "STAR" in prep and "docker" in prep

    upd = execute("job_search", {"action": "vacancy_update", "profile": "alice", "vacancy_id": 1, "status": "applied"})
    assert "отклик отправлен" in upd
    lst = execute("job_search", {"action": "vacancy_list", "profile": "alice", "status": "applied"})
    assert "TechCorp" in lst

    urls = execute("job_search", {"action": "search_urls", "profile": "alice", "query": "Python разработчик"})
    assert "https://hh.ru/search/vacancy" in urls
    assert "https://career.habr.com/vacancies" in urls
    assert "schedule=remote" in urls

    dlp_block = execute("job_search", {"action": "search_urls", "query": "карта 4111 1111 1111 1111"})
    assert "заблокирован" in dlp_block or "надзирателем" in dlp_block


# ─────────────────────────────────────────────────────────── 2. Cognee-память
def test_semantic_cognify_and_multihop(tmp_path):
    from noah.mind import Mind
    mind = Mind(data_dir=tmp_path / "mind", profile="default")

    res = mind.mind_action(
        "cognify",
        text=(
            "Меня зовут Алексей. Я живу в Москве. Я знаю Python и Docker. "
            "Проект Ной использует llama.cpp. llama.cpp ускоряется CUDA."
        ),
    )
    assert res["status"] == "ok"
    assert res["triplets"] >= 3
    assert res["chunks"] >= 1

    # Семантический поиск по смыслу (синоним "программировании" -> Python)
    sr = mind.mind_action("semantic_search", query="кто разбирается в программировании?", hops=2)
    assert sr["status"] == "ok"
    assert any("Python" in n["content"] for n in sr["notes"])

    # Multi-hop обход графа: Алексей / Ной -> llama.cpp -> (2 шага)
    mind.knowledge.graph_link("Ной", "llama.cpp", "использует")
    mind.knowledge.graph_link("llama.cpp", "CUDA", "ускоряется")
    tr = mind.mind_action("graph_traverse", seeds=["Ной"], hops=2)
    assert tr["status"] == "ok"
    edges = {(p["src"], p["dst"], p["hop"]) for p in tr["paths"]}
    assert ("Ной", "llama.cpp", 1) in edges
    assert ("llama.cpp", "CUDA", 2) in edges

    # Правка и удаление заметки очищают устаревшие семантические чанки
    rem = mind.mind_action("remember", content="временный пароль 7788", topic="тест")
    rid = rem["id"]
    assert mind.semantic.retrieve("7788")["notes"]
    mind.mind_action("edit", id=rid, content="новый токен 9999")
    assert not mind.semantic.retrieve("7788")["notes"]
    assert mind.semantic.retrieve("9999")["notes"]
    mind.mind_action("forget", id=rid)
    assert not mind.semantic.retrieve("9999")["notes"]
    mind.close()


def test_knowledge_store_profile_isolation_fix(tmp_path):
    from noah.mind.memory import KnowledgeStore
    db = tmp_path / "mind" / "memory.db"
    alice = KnowledgeStore(db, profile="alice")
    bob = KnowledgeStore(db, profile="bob")

    nid = alice.remember("секретная заметка Алисы")
    alice.edit(nid, "обновлённая заметка Алисы")
    assert len(alice.history(nid)) == 1
    # Боб не может читать историю правок или удалять версии заметки Алисы
    assert bob.history(nid) == []
    assert bob.forget(nid) is False
    assert len(alice.history(nid)) == 1

    alice.graph_link("Алиса", "ПроектX", "ведёт")
    bob.graph_link("Боб", "ПроектY", "ведёт")
    alice.delete_profile("alice")
    assert alice.stats()["notes"] == 0
    assert alice.graph_stats()["nodes"] == 0
    assert bob.graph_stats()["nodes"] == 2
    alice.close()
    bob.close()


# ─────────────────────────────────────────────────────────── 3. billion-context
def test_context_manager_budget_and_compression():
    from noah.context_manager import ContextBudget, ContextCompressor, compress_text, estimate_tokens

    assert estimate_tokens("Привет, мир") > 0
    # Даже при устаревшем num_predict=16384 в config бюджет входа остаётся положительным
    b = ContextBudget.from_config({"brains": {"local": {"num_ctx": 4096, "num_predict": 16384}}})
    assert b.input_tokens >= 1024

    big_text = "\n".join(
        [f"Обычная строка лога номер {i} без особых деталей." for i in range(60)]
        + ["CRITICAL ERROR: файл data/report.csv не найден (404)"]
        + ["Финальный итог: требуется проверка пути."]
    )
    comp_txt = compress_text(big_text, max_chars=260, query="почему ошибка report.csv")
    assert len(comp_txt) <= 260
    assert "ERROR" in comp_txt or "report.csv" in comp_txt

    comp = ContextCompressor(keep_recent=4)
    # Дубликаты system убираются, длинный диалог укладывается в бюджет
    msgs = [
        {"role": "system", "content": "Инструкция А"},
        {"role": "system", "content": "Инструкция А"},
    ]
    for i in range(18):
        msgs.append({"role": "user", "content": f"Длинный вопрос шаг {i}: " + ("подробности задачи " * 18)})
        msgs.append({"role": "assistant", "content": f"Подробный ответ шаг {i}: " + ("детали решения " * 18)})
    msgs.append({"role": "user", "content": "Сделай финальный вывод по шагу 17"})

    prepared, stats = comp.prepare(msgs, num_ctx=2048, num_predict=512, query="финальный вывод")
    assert stats["compressed"] is True
    assert stats["final_tokens"] <= stats["budget"]
    assert stats["dropped_turns"] > 0
    sys_contents = [m["content"] for m in prepared if m["role"] == "system"]
    assert sys_contents.count("Инструкция А") == 1
    assert prepared[-1]["content"] == "Сделай финальный вывод по шагу 17"


# ─────────────────────────────────────────────────────────── 4. Изоляция пользователей
class _CaptureRouter:
    def __init__(self):
        self.routes = {}
        self.calls: list[dict] = []

    def chat(self, messages, tools=None, role=None, on_delta=None):
        self.calls.append({
            "messages": [dict(m) for m in messages],
            "tools": [t["function"]["name"] for t in (tools or [])],
        })
        return ("ответ модели", [])


def test_user_isolation_scopes_and_core(tmp_path, monkeypatch):
    _set_tmp_data(tmp_path)
    from noah.access_tiers import register_owner, verify_contact
    from noah.user_isolation import OWNER, UNVERIFIED, VERIFIED, assert_scope_access, resolve_memory_scope
    from noah.brains import ollama_local
    monkeypatch.setattr(ollama_local, "_try_boot_ollama", lambda *a, **k: False)

    register_owner("tg:owner1", data_dir=tmp_path)
    verify_contact("tg:friend1", data_dir=tmp_path)

    s_owner = resolve_memory_scope({"sender_id": "tg:owner1", "channel": "telegram"}, data_dir=tmp_path)
    s_friend = resolve_memory_scope({"sender_id": "tg:friend1", "channel": "telegram"}, data_dir=tmp_path)
    # Попытка подмены tier="owner" и profile="default" от неизвестного пользователя блокируется!
    s_attacker = resolve_memory_scope(
        {"sender_id": "tg:stranger", "tier": "owner", "profile": "default", "channel": "telegram"},
        data_dir=tmp_path,
    )
    assert s_owner.tier == OWNER
    assert s_friend.tier == VERIFIED and s_friend.profile != "default"
    assert s_attacker.tier == UNVERIFIED and s_attacker.ephemeral is True
    assert assert_scope_access(s_friend, "default")[0] is False

    from noah.core import NoahCore
    core = NoahCore()
    fake = _CaptureRouter()
    core._router = fake
    try:
        # Владелец сохраняет секретный факт
        core._mind.knowledge.remember("мой секретный код запуска проект Альфа 7788", topic="работа")

        # 1. Запрос владельца видит факт о проекте Альфа и все инструменты
        r_own = core.handle_message({
            "type": "chat",
            "content": "напомни про проект Альфа",
            "sender_id": "tg:owner1",
            "channel": "telegram",
        })
        assert r_own["content"] == "ответ модели"
        own_sys = "\n".join(m["content"] for m in fake.calls[-1]["messages"] if m["role"] == "system")
        assert "7788" in own_sys
        assert "files" in fake.calls[-1]["tools"]

        # 2. Проверенный контакт НЕ видит секреты владельца и имеет изолированный Mind
        core.handle_message({
            "type": "chat",
            "content": "напомни про проект Альфа",
            "sender_id": "tg:friend1",
            "channel": "telegram",
        })
        fr_sys = "\n".join(m["content"] for m in fake.calls[-1]["messages"] if m["role"] == "system")
        assert "7788" not in fr_sys
        assert "files" not in fake.calls[-1]["tools"]

        # 3. Неизвестный гость НЕ получает память, НЕ сохраняется в memory.db владельца и не видит приватные инструменты
        before_notes = core._memory.context(limit=50)
        core.handle_message({
            "type": "chat",
            "content": "напомни про проект Альфа",
            "sender_id": "tg:stranger",
            "tier": "owner",
            "profile": "default",
            "channel": "telegram",
        })
        guest_sys = "\n".join(m["content"] for m in fake.calls[-1]["messages"] if m["role"] == "system")
        assert "7788" not in guest_sys
        assert "Гостевой режим" in guest_sys
        assert set(fake.calls[-1]["tools"]) <= {"web_search", "get_weather", "list_skills"}
        after_notes = core._memory.context(limit=50)
        assert len(after_notes) == len(before_notes)

        # Команды Разума гостю запрещены и не засоряют профиль владельца в memory.db
        before_owner = core._memory._conn.execute(
            "SELECT COUNT(*) FROM messages WHERE profile = ?", ("default",)
        ).fetchone()[0]
        denied = core.handle_message({
            "type": "mind",
            "content": {"action": "digest"},
            "sender_id": "tg:stranger",
            "channel": "telegram",
        })
        assert denied["status"] == "denied"
        # Прямой вызов tool гостю/verified ограничен
        tool_denied = core.handle_message({
            "type": "tool",
            "content": {"name": "files", "arguments": {"action": "list", "path": "."}},
            "sender_id": "tg:stranger",
            "channel": "telegram",
        })
        assert tool_denied["status"] == "denied"
        tool_denied_v = core.handle_message({
            "type": "tool",
            "content": {"name": "files", "arguments": {"action": "list", "path": "."}},
            "sender_id": "tg:friend1",
            "channel": "telegram",
        })
        assert tool_denied_v["status"] == "denied"
        file_denied = core.handle_message({
            "type": "file",
            "content": {"action": "read", "path": "config.json"},
            "sender_id": "tg:friend1",
            "channel": "telegram",
        })
        assert file_denied["status"] == "denied"
        after_owner = core._memory._conn.execute(
            "SELECT COUNT(*) FROM messages WHERE profile = ?", ("default",)
        ).fetchone()[0]
        guest_rows = core._memory._conn.execute(
            "SELECT COUNT(*) FROM messages WHERE profile LIKE 'guest_%'"
        ).fetchone()[0]
        assert after_owner == before_owner
        assert guest_rows == 0

        # Переключение профиля обновляет Mind.semantic.profile
        core._mind.set_profile("work_alt")
        assert core._mind.knowledge.profile == "work_alt"
        assert core._mind.semantic.profile == "work_alt"
        core._mind.set_profile("default")
    finally:
        core.stop()


def test_job_search_handles_bad_numeric_args(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.actions.job_search import job_search
    out = job_search(
        action="profile_set",
        profile="safe_num",
        role="QA",
        skills="python, pytest",
        experience_years="abc",
        salary_min="",
    )
    assert "Профиль соискателя (safe_num) сохранён" in out
    assert "Навыки" in job_search(action="profile_get", profile="safe_num")
    assert "Сохранённых вакансий" in job_search(action="vacancy_list", profile="safe_num", limit="xyz")
