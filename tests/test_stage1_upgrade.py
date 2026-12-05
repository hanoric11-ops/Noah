"""Комплексные тесты доработок Этапа 1 (пункты 1.1–1.8)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock


def _set_tmp_data(tmp_path: Path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))


# ─────────────────────────────────────────────────────────── 1.1 IPC single-instance
def test_stage1_1_ipc_raise_roundtrip(tmp_path):
    _set_tmp_data(tmp_path)
    from noah.ipc import IpcRaiseServer, try_raise_running_instance

    called = []
    srv = IpcRaiseServer(data_dir=tmp_path, on_raise=lambda: called.append(True))
    port = srv.start()
    assert isinstance(port, int) and port > 0
    try:
        assert try_raise_running_instance(data_dir=tmp_path, timeout=1.5) is True
        assert called == [True]
    finally:
        srv.stop()
    # После остановки сервера поднять некого → False
    assert try_raise_running_instance(data_dir=tmp_path, timeout=0.4) is False


# ─────────────────────────────────────────────────────────── 1.2 Backup & rollback
def test_stage1_2_backup_rotate_and_crash_rollback(tmp_path):
    _set_tmp_data(tmp_path)
    from noah import backup as bak

    resolved = bak.resolve_backup_root()
    assert isinstance(resolved, Path)

    root = tmp_path
    cfg_file = root / "config.json"
    cfg_file.write_text('{"ok": true, "v": 1}', encoding="utf-8")
    (root / "data").mkdir(parents=True, exist_ok=True)

    # Создаём 7 бэкапов и крутим ротацию (keep=5)
    for idx in range(7):
        bak.create_backup(root, tag=f"t{idx}", version="0.37.2")
    removed = bak.rotate(root, keep=5)
    assert removed == 2
    assert len(bak.list_backups(root)) == 5

    # Имитируем порчу файла перед crash-loop
    cfg_file.write_text('{"broken": true}', encoding="utf-8")
    for _ in range(3):
        bak.record_boot_attempt(root, version="0.37.2")
    rolled = bak.maybe_rollback_on_crash_loop(root, threshold=2)
    assert rolled is not None
    assert json.loads(cfg_file.read_text(encoding="utf-8"))["ok"] is True

    # Действие noah_backup для пользователя и ИИ (Этап 1 п. 1.1)
    from noah.actions import REGISTRY
    from noah.actions.system import noah_backup
    assert REGISTRY["noah_backup"].risk_for({"action": "list"}) == "safe"
    assert REGISTRY["noah_backup"].risk_for({"action": "create"}) == "confirm"
    assert REGISTRY["noah_backup"].risk_for({"action": "restore"}) == "confirm"
    assert "Корень бэкапов" in noah_backup(action="list")
    created_msg = noah_backup(action="create", tag="test_act")
    assert "Бэкап Ноя создан" in created_msg
    restored_msg = noah_backup(action="restore", name="latest")
    assert "запланирован" in restored_msg
    assert bak.pending_restore(root) is not None


# ─────────────────────────────────────────────────────────── 1.3 Config defaults
def test_stage1_3_config_defaults():
    from noah.config import DEFAULTS
    assert DEFAULTS["backup"]["keep"] == 5
    assert DEFAULTS["remote"]["enabled"] is True
    assert int(DEFAULTS["remote"]["port"]) == 8800
    assert DEFAULTS["gateway"]["poll_enabled"] is True
    assert DEFAULTS["ui"]["language"] == "ru"
    assert "speaches" in DEFAULTS["voice"]


# ─────────────────────────────────────────────────────────── 1.4 Office & PDF CRUD
def test_stage1_4_office_pdf_crud_and_read_office(tmp_path):
    from noah.actions import office as off

    # DOCX create -> edit -> read_office
    dx = tmp_path / "doc.docx"
    assert "готов" in off.office_docx_create(str(dx), title="Отчёт Ной", content="Первый абзац.")
    assert "обновлён" in off.office_docx_edit(
        str(dx),
        append="Второй абзац.",
        replace_from="Первый",
        replace_to="Стартовый",
    )
    txt_dx = off.read_office(dx)
    assert "Отчёт Ной" in txt_dx
    assert "Стартовый абзац." in txt_dx
    assert "Второй абзац." in txt_dx

    # XLSX create -> edit -> read_office
    xl = tmp_path / "table.xlsx"
    assert "готова" in off.office_xlsx_create(str(xl), title="Баллы", content="Имя | Балл\nАня | 95")
    assert "обновлена" in off.office_xlsx_edit(str(xl), cell="B2", value="99", append_rows="Иван | 88")
    txt_xl = off.read_office(xl)
    assert "Аня" in txt_xl and "99" in txt_xl and "Иван" in txt_xl

    # PPTX create -> edit -> read_office
    pp = tmp_path / "deck.pptx"
    assert "готова" in off.office_pptx_create(str(pp), title="Презентация", content="Введение :: Тезис 1")
    pp_ed = off.office_pptx_edit(str(pp), add_slide=True, title="Итоги", content="Готово")
    assert "обновлена" in pp_ed
    txt_pp = off.read_office(pp)
    assert "Введение" in txt_pp and "Итоги" in txt_pp and "Готово" in txt_pp

    # PDF create (кириллица) -> merge -> split -> read_office
    p1 = tmp_path / "a.pdf"
    p2 = tmp_path / "b.pdf"
    merged = tmp_path / "merged.pdf"
    split_out = tmp_path / "page1.pdf"
    assert "PDF создан" in off.office_pdf_create(str(p1), title="Кириллический документ", content="Привет мир\nВторая строка")
    assert "PDF создан" in off.office_pdf_create(str(p2), title="Второй файл", content="Продолжение отчёта")
    assert "объединено" in off.office_pdf_merge(str(merged), inputs=f"{p1}, {p2}")
    txt_m = off.read_office(merged)
    assert "Привет мир" in txt_m or "Продолжение" in txt_m
    split_res = off.office_pdf_split(str(merged), pages="1", out_path=str(split_out))
    assert "извлечено" in split_res and split_out.is_file()


# ─────────────────────────────────────────────────────────── 1.5 Skills, sci_packages, security_audit
def test_stage1_5_skills_sci_packages_and_audit(tmp_path, monkeypatch):
    from noah.actions import REGISTRY
    from noah.actions.sci_packages import sci_packages
    from noah.actions.security_audit import codebase_security_audit
    from noah.skills import SkillRegistry

    reg = SkillRegistry()
    names = {s["name"] for s in reg.list_skills()}
    assert len(names) >= 390
    assert {"biopython", "rdkit", "security-audit", "ai-job-search"} <= names
    ctx = reg.context_block("проанализируй молекулу и химические соединения через rdkit")
    assert ctx and "rdkit" in ctx

    # sci_packages risk + frozen guard
    assert REGISTRY["sci_packages"].risk_for({"action": "status"}) == "safe"
    assert REGISTRY["sci_packages"].risk_for({"action": "check"}) == "safe"
    assert REGISTRY["sci_packages"].risk_for({"action": "install"}) == "confirm"
    bad_pkg = sci_packages(action="install", packages="evil; rm -rf /")
    assert "Отклонены" in bad_pkg or "Недопустим" in bad_pkg
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert "Noah.exe" in sci_packages(action="install", packages="biopython")
    monkeypatch.delattr(sys, "frozen", raising=False)

    # codebase_security_audit
    proj = tmp_path / "sample_app"
    proj.mkdir()
    secret_val = "sk_live_TEST_SECRET_VALUE_9876543210"
    (proj / "app.py").write_text(
        f'API_KEY = "{secret_val}"\n'
        'import subprocess\n'
        'def run(x):\n'
        '    return subprocess.run(x, shell=True)\n',
        encoding="utf-8",
    )
    report = codebase_security_audit(str(proj))
    assert "Coverage Ledger" in report
    assert secret_val not in report  # секрет замаскирован!
    assert "shell=True" in report

    # Профиль тяжёлых научных расчётов без лимита нагрузки (Этап 1 п. 1.5)
    from noah import loadguard
    assert loadguard.heavy_profile() is None
    with loadguard.heavy_profile_scope("scientific"):
        assert loadguard.heavy_profile() == "scientific"
        assert "scientific" in loadguard.report_line()
    assert loadguard.heavy_profile() is None


# ─────────────────────────────────────────────────────────── 1.6 Gateway polling & cursors
def test_stage1_6_gateway_polling_cursors_and_daemon(tmp_path, monkeypatch):
    _set_tmp_data(tmp_path)
    from noah.access_tiers import register_owner
    from noah.gateway import GatewayDaemon, GatewayRouter
    from noah.actions import discord as dc_mod
    from noah.actions import email_imap as em_mod
    from noah.actions import gmail as gm_mod
    from noah.actions import telegram as tg_mod

    register_owner("1001", data_dir=tmp_path)
    gw = GatewayRouter(data_dir=tmp_path)

    monkeypatch.setattr(tg_mod, "_cfg", lambda: {"token": "123:TEST", "chat_id": "", "base_url": "https://api.telegram.org", "timeout": 5})
    monkeypatch.setattr(em_mod, "_cfg", lambda: {"enabled": False, "address": "", "password": ""})
    monkeypatch.setattr(gm_mod, "_cfg", lambda: {"access_token": "", "refresh_token": ""})
    calls = []

    def fake_tg_api(_cfg, method, path, **kw):
        calls.append((method, path, kw))
        if path.endswith("/getUpdates"):
            offset = (kw.get("params") or {}).get("offset")
            if offset is None:
                return True, {"ok": True, "result": [
                    {"update_id": 50, "message": {"text": "Привет!", "from": {"id": 1001, "username": "owner"}, "chat": {"id": 9001}}}
                ]}
            return True, {"ok": True, "result": []}
        if path.endswith("/sendMessage"):
            return True, {"ok": True, "result": {"message_id": 1}}
        return False, {}

    monkeypatch.setattr(tg_mod, "_api", fake_tg_api)
    fake_core = MagicMock()
    fake_core.handle_message.return_value = {"content": "На связи!"}
    notices = []
    r1 = gw.poll_telegram_once(core=fake_core, reply_back=True, on_notice=notices.append)
    assert r1["ok"] is True and r1["processed"] == 1
    assert any(c[1] == "/bot123:TEST/getUpdates" for c in calls)
    assert any(c[1] == "/bot123:TEST/sendMessage" for c in calls)
    assert len(notices) == 1 and notices[0]["channel"] == "telegram"

    r2 = gw.poll_telegram_once(core=fake_core, reply_back=True)
    assert r2["processed"] == 0
    last_get = [c for c in calls if c[1].endswith("/getUpdates")][-1]
    assert last_get[2]["params"]["offset"] == 51

    # Discord cursor init + new message
    monkeypatch.setattr(dc_mod, "_cfg", lambda: {"token": "DC", "channel": "777", "base_url": "https://discord.com/api/v10", "timeout": 5})
    dc_calls = [0]

    def fake_dc_api(_cfg, method, path, **kw):
        dc_calls[0] += 1
        if dc_calls[0] == 1:
            return True, [{"id": "10", "content": "old", "author": {"id": "200", "username": "u"}}]
        return True, [
            {"id": "11", "content": "new msg", "author": {"id": "200", "username": "u"}},
            {"id": "10", "content": "old", "author": {"id": "200", "username": "u"}},
        ]

    monkeypatch.setattr(dc_mod, "_api", fake_dc_api)
    assert gw.poll_discord_once(core=fake_core)["processed"] == 0
    dc2 = gw.poll_discord_once(core=fake_core, on_notice=notices.append)
    assert dc2["processed"] == 1
    assert notices[-1]["channel"] == "discord"

    daemon = GatewayDaemon(gateway=gw, core=fake_core, on_notice=notices.append, interval_s=10)
    out = daemon.poll_once()
    assert "telegram" in out and "discord" in out


# ─────────────────────────────────────────────────────────── 1.7 i18n, Speaches, profile bindings
def test_stage1_7_i18n_speaches_and_profile_bindings(tmp_path, monkeypatch):
    _set_tmp_data(tmp_path)
    from noah import config as cfgmod
    from noah.i18n import get_language, normalize_lang, tr
    from noah.prompts import build_system_prompt
    from noah.speaches_client import SpeachesClient
    from noah.voice_engine import LocalEars, validate_text

    assert normalize_lang("en-US") == "en"
    assert normalize_lang("Русский") == "ru"
    assert tr("nav.settings", "en") == "Settings"
    assert tr("nav.settings", "ru") == "Настройки"

    cfg_sample = {
        "ui": {"language": "ru"},
        "voice": {"language": "ru"},
        "profiles": {"active": "john", "data": {"john": {"language": "en"}}},
    }
    assert get_language(cfg_sample) == "en"
    assert get_language(cfg_sample, profile="default") == "ru"

    p_en = build_system_prompt(user_name="John", fast=True, language="en")
    assert "You are Noah" in p_en and "English" in p_en
    p_ru = build_system_prompt(user_name="Иван", fast=True, language="ru")
    assert "Ты — Ной" in p_ru

    ok_en, _, _ = validate_text("Open calculator please", language="en")
    assert ok_en is True
    ok_bad_en, _, _ = validate_text("Открой калькулятор", language="en")
    assert ok_bad_en is False
    ok_de, _, _ = validate_text("Guten Morgen Welt", language="de")
    assert ok_de is True

    ears_de = LocalEars(language="de")
    assert not ears_de._use_gigaam()

    # Speaches HTTP client (моканный requests)
    import requests
    fake_wav = b"RIFF" + b"\x00" * 60

    def fake_post(url, **kw):
        resp = MagicMock()
        resp.status_code = 200
        if url.endswith("/v1/audio/speech"):
            resp.content = fake_wav
        else:
            resp.json.return_value = {"text": "Hello Noah"}
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    client = SpeachesClient("http://127.0.0.1:8000")
    out_wav = client.synthesize_wav("Hello world", out_dir=tmp_path)
    assert out_wav.is_file() and out_wav.read_bytes() == fake_wav
    stt_res = client.transcribe_wav(out_wav, language="en")
    assert stt_res["text"] == "Hello Noah" and stt_res["engine"] == "speaches"

    # Проверка сохранения и восстановления привязок профиля через NoahCore._switch_profile
    from noah import voice_engine as ve
    from noah.core import NoahCore
    cfg_path = tmp_path / "config.json"
    cfg_copy = json.loads(json.dumps(cfgmod.DEFAULTS))
    cfg_copy["profiles"]["data"]["alice"] = {
        "user_name": "Alice", "avatar_style": "elf", "tts_voice": "noa", "language": "en",
    }
    cfg_path.write_text(json.dumps(cfg_copy, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_path)
    # Изолируем прогрев движка речи от сетевых загрузок во время юнит-теста
    monkeypatch.setattr(ve.ENGINE, "reconfigure", lambda cfg: {"rebuilt": False})
    core_stub = NoahCore.__new__(NoahCore)
    core_stub._config = cfgmod.load()
    core_stub._profile = "default"
    core_stub._memory = None
    core_stub._personal = None
    core_stub._reminders = None
    core_stub._mind = None
    core_stub._scoped_mem = None
    core_stub.voice = None

    sw = core_stub._switch_profile("alice")
    assert sw["profile"] == "alice"
    assert sw["avatar_style"] == "elf"
    assert sw["tts_voice"] == "noa"
    assert sw["language"] == "en"
    assert core_stub._config["ui"]["language"] == "en"
    assert core_stub._config["voice"]["tts_voice"] == "noa"


# ─────────────────────────────────────────────────────────── 1.8 Extended job_search
def test_stage1_8_job_search_live_import_ats_adapt_mock(tmp_path, monkeypatch):
    _set_tmp_data(tmp_path)
    from noah.actions import job_search as js
    from noah.actions import office as off

    # 1. Импорт резюме из DOCX
    resume_docx = tmp_path / "resume.docx"
    off.office_docx_create(
        str(resume_docx),
        title="Backend Python Developer",
        content=(
            "Опыт работы: 5 лет\n"
            "Ключевые навыки: Python, FastAPI, PostgreSQL, Docker, pytest, CI/CD.\n"
            "Ускорил API на 40% и снизил ошибки на 30%."
        ),
    )
    imp = js.job_search(action="import_resume", profile="dev1", path=str(resume_docx))
    assert "Резюме импортировано" in imp
    assert "python" in imp and "fastapi" in imp

    # 2. Живой поиск hh.ru + Хабр Карьера (моканный requests.get)
    import requests

    def fake_get(url, **kw):
        resp = MagicMock()
        resp.status_code = 200
        if "api.hh.ru/vacancies/999" in url:
            resp.json.return_value = {
                "id": "999",
                "name": "Senior Python Engineer",
                "employer": {"name": "TechCorp"},
                "alternate_url": "https://hh.ru/vacancy/999",
                "salary": {"from": 250000, "to": 350000, "currency": "RUR"},
                "schedule": {"id": "remote"},
                "key_skills": [{"name": "Python"}, {"name": "FastAPI"}, {"name": "Kubernetes"}],
                "description": "<p>Опыт от 3 лет. Стек: Python, FastAPI, PostgreSQL.</p>",
            }
        elif "api.hh.ru/vacancies" in url:
            resp.json.return_value = {
                "items": [{
                    "id": "999",
                    "name": "Senior Python Engineer",
                    "employer": {"name": "TechCorp"},
                    "alternate_url": "https://hh.ru/vacancy/999",
                    "salary": {"from": 250000, "currency": "RUR"},
                    "area": {"name": "Москва"},
                    "schedule": {"id": "remote"},
                    "snippet": {"requirement": "Python, FastAPI, PostgreSQL"},
                }]
            }
        elif "career.habr.com/api/frontend/vacancies" in url:
            resp.json.return_value = {
                "list": [{
                    "id": "555",
                    "title": "Python Backend",
                    "company": {"title": "HabrOrg"},
                    "href": "/vacancies/555",
                    "remoteWork": True,
                    "skills": [{"title": "Python"}, {"title": "Docker"}],
                    "salary": {"formatted": "от 220 000 ₽"},
                }]
            }
        return resp

    monkeypatch.setattr(requests, "get", fake_get)
    live = js.job_search(action="search_live", profile="dev1", query="Python", source="all", save_top=True)
    assert "Senior Python Engineer" in live and "HabrOrg" in live and "Сохранено в трекер" in live

    fetched = js.job_search(action="fetch_vacancy", profile="dev1", hh_id="999")
    assert "Senior Python Engineer" in fetched and "kubernetes" in fetched

    ssrf = js.job_search(action="fetch_vacancy", profile="dev1", url="http://127.0.0.1:8080/admin")
    assert "отклонён" in ssrf

    # 3. ATS-оценка и адаптированное резюме
    ats = js.job_search(action="ats_score", profile="dev1", vacancy_id=1)
    assert "Итоговый индекс ATS:" in ats and "/100" in ats
    adapted = js.job_search(action="adapt_resume", profile="dev1", vacancy_id=1)
    assert "Адаптированное резюме" in adapted

    # 4. Тренажёр собеседования
    m1 = js.job_search(action="interview_mock", profile="dev1", vacancy_id=1)
    assert "Тренажёр собеседования #" in m1 and "Вопрос 1/" in m1
    m2 = js.job_search(
        action="interview_mock",
        profile="dev1",
        answer="Ситуация: падал сервис из-за блокировок БД. Оптимизировал индексы PostgreSQL, ускорил отклик на 45%.",
    )
    assert "Оценка ответа" in m2 and "Вопрос 2/" in m2
