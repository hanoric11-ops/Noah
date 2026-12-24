"""Автотесты для адаптивного PrismML/llama-server, selfdev, IMAP/SMTP почты и Linux/Windows."""
from __future__ import annotations

import email.message
import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def test_hardware_vram_cap_and_prismml_backend(monkeypatch):
    import noah.hardware as hw
    import noah.ipw as ipw

    # 1. На GTX 1080 Ti (11 ГБ) рекомендует cuda-12.4 (CUDA 13 убрала Pascal),
    #    а эффективный бюджет по умолчанию для массовых ПК зажат <= 8.0 ГБ.
    gtx = {
        "gpu_name": "NVIDIA GeForce GTX 1080 Ti",
        "gpu_vram_gb": 11.0,
        "ram_gb": 32.0,
        "cpu": "AMD Ryzen 5 3600 (12 потоков)",
        "disk_free_gb": 120.0,
    }
    monkeypatch.setattr(hw, "profile", lambda force=False: gtx)
    assert hw.effective_vram_cap_gb(gtx, vram_cap_gb=8.0) == 8.0
    assert hw.recommend_prismml_backend(gtx) == "cuda-12.4"

    # AMD / Intel GPU -> vulkan; без GPU -> cpu
    amd = {"gpu_name": "AMD Radeon RX 6600", "gpu_vram_gb": 8.0, "ram_gb": 16.0, "cpu": "x86_64"}
    assert hw.recommend_prismml_backend(amd) == "vulkan"
    cpu_only = {"gpu_name": "", "gpu_vram_gb": 0.0, "ram_gb": 16.0, "cpu": "x86_64"}
    assert hw.recommend_prismml_backend(cpu_only) == "cpu"

    # 2. Ternary-Bonsai-2.5-27B Q2_0 (~7.67 GB) честно оценивается ipw
    est = ipw.estimate_model_vram_gb("Ternary-Bonsai-2.5-27B-Q2_0.gguf")
    assert 7.0 <= est <= 9.5


def test_llama_server_plan_assets_and_multiport(tmp_path, monkeypatch):
    import noah.hardware as hw
    import noah.llama_server as ls
    import noah.modelstore as ms

    # Каталог и резолвер моделей содержат bonsai-2.5-27b-q2
    spec = ms.spec_for_model("bonsai-2.5-27b-q2")
    assert spec is not None
    assert spec.runtime_flavor == "prismml"
    assert spec.filename == "Ternary-Bonsai-2.5-27B-Q2_0.gguf"

    # На массовом ПК с 8 ГБ VRAM и 32 ГБ ОЗУ adaptive_launch_plan удерживает <= 8 ГБ и включает q8_0 KV-кэш
    rtx8 = {
        "gpu_name": "NVIDIA GeForce RTX 3070",
        "gpu_vram_gb": 8.0,
        "ram_gb": 32.0,
    }
    monkeypatch.setattr(hw, "profile", lambda force=False: rtx8)
    m_path = tmp_path / "Ternary-Bonsai-2.5-27B-Q2_0.gguf"
    m_path.write_bytes(b"gguf" * 1024)
    plan = ls.adaptive_launch_plan(m_path, ctx=8192, vram_cap_gb=8.0, prof=rtx8)
    assert plan["cache_type_k"] == "q8_0"
    assert plan["cache_type_v"] == "q8_0"
    assert plan["flavor"] == "prismml"
    # 7.67 GB модель + KV + runtime > 8 GB -> частичный offload слоёв в ОЗУ
    assert plan["n_gpu_layers"].isdigit() and 0 < int(plan["n_gpu_layers"]) < 64

    # Подбор релизных ассетов PrismML для Windows и Linux (алфавитный порядок как в GitHub API: cudart ПЕРЕД llama)
    assets = [
        {"name": "cudart-llama-bin-win-cuda-12.4-x64.zip", "browser_download_url": "https://github.com/b"},
        {"name": "llama-prism-b12232-f702476-bin-win-cuda-12.4-x64.zip", "browser_download_url": "https://github.com/a"},
        {"name": "llama-prism-b12232-f702476-bin-win-vulkan-x64.zip", "browser_download_url": "https://github.com/c"},
        {"name": "llama-prism-b12232-f702476-bin-win-cpu-x64.zip", "browser_download_url": "https://github.com/d"},
        {"name": "llama-prism-b12232-f702476-bin-linux-cuda-12.4-x64.tar.gz", "browser_download_url": "https://github.com/e"},
        {"name": "llama-prism-b12232-f702476-bin-ubuntu-vulkan-x64.tar.gz", "browser_download_url": "https://github.com/f"},
        {"name": "llama-prism-b12232-f702476-bin-ubuntu-x64.tar.gz", "browser_download_url": "https://github.com/g"},
    ]
    nv_prof = {"gpu_name": "NVIDIA GeForce GTX 1080 Ti", "gpu_vram_gb": 11.0}
    vk_prof = {"gpu_name": "AMD Radeon RX 6600", "gpu_vram_gb": 8.0}
    cpu_prof = {"gpu_name": "", "gpu_vram_gb": 0.0}

    win_main, win_rt = ls.select_prismml_asset(assets, prof=nv_prof, platform="win32", machine="AMD64")
    assert win_main is not None and win_main["name"].startswith("llama-prism-") and "win-cuda-12.4" in win_main["name"]
    assert win_rt is not None and win_rt["name"].startswith("cudart-")

    lin_main, _ = ls.select_prismml_asset(assets, prof=nv_prof, platform="linux", machine="x86_64")
    assert lin_main is not None and "linux-cuda-12.4" in lin_main["name"]

    lin_vk, _ = ls.select_prismml_asset(assets, prof=vk_prof, platform="linux", machine="x86_64")
    assert lin_vk is not None and "vulkan" in lin_vk["name"]

    lin_cpu, _ = ls.select_prismml_asset(assets, prof=cpu_prof, platform="linux", machine="x86_64")
    assert lin_cpu is not None and lin_cpu["name"].endswith("bin-ubuntu-x64.tar.gz")


def test_router_selfdev_llamacpp_and_mind_refresh(tmp_path, monkeypatch):
    from noah.brains import Router
    from noah.brains.llamacpp import LlamaCppProvider
    from noah.mind import Mind

    # 1. Специалист selfdev на llamacpp работает без api_key и разрешён даже в local_only!
    cfg = {
        "local": {
            "enabled": True,
            "provider": "llamacpp",
            "base_url": "http://127.0.0.1:8080/v1",
            "model": "qwen3-4b",
            "selfdev_port": 8081,
        },
        "cloud": {"enabled": False},
        "specialists": {
            "selfdev": {
                "enabled": True,
                "provider": "llamacpp",
                "api_key": "",
                "model": "bonsai-2.5-27b-q2",
                "base_url": "http://127.0.0.1:8081/v1",
            }
        },
        "route_mode": "local_only",
    }
    router = Router(cfg)
    assert isinstance(router.local, LlamaCppProvider)
    assert "selfdev" in router.specialists
    assert isinstance(router.specialists["selfdev"], LlamaCppProvider)
    assert router.specialists["selfdev"].base_url == "http://127.0.0.1:8081/v1"

    # LlamaCppProvider.chat не падает в облачные пресеты и читает OpenAI /v1/models
    monkeypatch.setattr("noah.brains.llamacpp.requests", SimpleNamespace(
        get=lambda url, timeout=None: SimpleNamespace(
            status_code=200,
            json=lambda: {"data": [{"id": "bonsai-2.5-27b-q2"}]},
        ),
        post=lambda url, json=None, headers=None, stream=False, timeout=None: SimpleNamespace(
            status_code=200,
            json=lambda: {"choices": [{"message": {"content": "Локальный ответ selfdev"}}]},
        ),
    ))
    models = router.specialists["selfdev"]._get_available_models()
    assert models == ["bonsai-2.5-27b-q2"]
    reply, _tcs, who = router.chat(
        [{"role": "user", "content": "Анализ"}],
        tools=None,
        role="selfdev",
    )
    assert reply == "Локальный ответ selfdev"
    assert "llama.cpp" in who

    # 2. Mind._ask_brain пересобирает Router при смене конфига и зовёт prepare_role_server("selfdev")
    seen_roles = []
    monkeypatch.setattr("noah.config.load", lambda: {"brains": cfg, "privacy": {}})
    monkeypatch.setattr(Router, "prepare_role_server", lambda self, role="main", cfg=None: seen_roles.append(role) or None)
    monkeypatch.setattr(Router, "chat", lambda self, msgs, tools=None, role="", **kw: ("ok", [], "llama.cpp"))
    mind = Mind(tmp_path / "mind")
    out = mind._ask_brain("Ты selfdev.", "проверь систему")
    assert out == "ok"
    assert "selfdev" in seen_roles


def test_evolution_background_first_and_core_activity(tmp_path, monkeypatch):
    from noah.mind.evolution import EvolutionEngine
    from noah.mind import Mind
    from noah.core import NoahCore

    ev = EvolutionEngine(tmp_path / "evolve", cfg={
        "selfdev_mode": "background_first",
        "idle_wait_sec": 60,
        "background_interval_min": 10,
        "night_secondary_enabled": True,
        "night_start_hour": 23,
        "night_end_hour": 7,
    })
    ev.set_evolve(True)

    # При недавней активности пользователя фон ждёт idle_wait_sec
    ev.mark_user_activity(1000.0)
    assert ev.pulse(now=1020.0) is None

    # После паузы idle_wait_sec -> запускается приоритетный фоновый цикл
    monkeypatch.setattr(ev, "_run_cycle_safe", lambda trigger="": "Фон выполнен")
    res_bg = ev.pulse(now=1070.0)
    assert res_bg is not None and res_bg["mode"] == "background"

    # Вторичный ночной цикл в 02:00 запускается, если режим background_first или night_only
    import datetime as _dt
    night_ts = _dt.datetime(2026, 12, 4, 2, 0).timestamp()
    ev._last_user_activity = night_ts - 600.0
    ev._cfg["selfdev_mode"] = "night_only"
    res_night = ev.pulse(now=night_ts)
    assert res_night is not None and res_night["mode"] == "night"

    # background_only никогда не уходит в ночной цикл
    ev._cfg["selfdev_mode"] = "background_only"
    st = ev._load_state()
    st["last_background_cycle"] = night_ts
    ev._save_state(st)
    assert ev.pulse(now=night_ts + 60.0) is None

    # NoahCore / Mind прокидывает mark_user_activity() при msg_type == "chat"
    mind = Mind(tmp_path / "mind2")
    before = mind.evolution._last_user_activity
    core = NoahCore.__new__(NoahCore)
    core._mind = mind
    core._config = {}
    core._history = []
    core._profile = "default"
    core._scoped_mem = None
    core._personal = None
    core._journal_file = None
    core._set_bg_active = lambda _v: None
    core._memory = SimpleNamespace(add=lambda *a, **kw: None)
    core._personal_chat_fast = lambda _txt: "Быстрый ответ"
    core.send = lambda *a, **kw: None
    core.handle_message({"type": "ping"})
    assert mind.evolution._last_user_activity == before
    time.sleep(0.01)
    core.handle_message({"type": "chat", "content": "привет"})
    assert mind.evolution._last_user_activity > before


def test_yandex_imap_smtp_mail_and_preserved_keys(tmp_path, monkeypatch):
    import noah.config as cfgmod
    import noah.actions.email_imap as em
    from noah.actions import REGISTRY, execute

    # 1. Дефолты сохраняют VirusTotal + Telegram/Discord/Gmail и содержат Yandex IMAP/SMTP
    assert cfgmod.DEFAULTS["security"]["virustotal"]["api_key"] == ""
    for sec_name in ("telegram", "discord", "gmail", "email"):
        assert sec_name in cfgmod.DEFAULTS
    assert cfgmod.DEFAULTS["email"]["preset"] == "yandex"
    assert cfgmod.DEFAULTS["email"]["imap_host"] == "imap.yandex.ru"
    assert cfgmod.DEFAULTS["email"]["smtp_host"] == "smtp.yandex.ru"
    assert "mail" in REGISTRY

    # 2. Чтение и статус через mock IMAP4_SSL (пароль не светится!)
    monkeypatch.setattr("noah.config.load", lambda **kwargs: {
        "email": {
            "enabled": True,
            "preset": "yandex",
            "address": "user@yandex.ru",
            "password": "app-secret-password",
            "imap_host": "imap.yandex.ru",
            "imap_port": 993,
            "smtp_host": "smtp.yandex.ru",
            "smtp_port": 465,
        }
    })
    raw_msg = email.message.EmailMessage()
    raw_msg["Subject"] = "Отчёт"
    raw_msg["From"] = "boss@yandex.ru"
    raw_msg["Date"] = "Fri, 04 Dec 2026 12:00:00 +0300"
    raw_msg.set_content("Привет, это текст письма.")

    class _FakeIMAP:
        def __init__(self, host, port, timeout=None, ssl_context=None):
            import ssl
            assert ssl_context.check_hostname and ssl_context.verify_mode == ssl.CERT_REQUIRED

        def login(self, u, p):
            return ("OK", [b"Logged in"])

        def select(self, mailbox, readonly=True):
            return ("OK", [b"1"])

        def response(self, key):
            assert key == "UIDVALIDITY"
            return (key, [b"42"])

        def uid(self, command, *args):
            if command == "SEARCH":
                return ("OK", [b"77"])
            assert command == "FETCH" and args[0] == "77"
            return ("OK", [(b"1 (UID 77 BODY[] {20}", raw_msg.as_bytes())])

        def logout(self):
            return ("BYE", [])

    monkeypatch.setattr(em.imaplib, "IMAP4_SSL", _FakeIMAP)
    st = em.mail("status")
    assert "user@yandex.ru" in st
    assert "app-secret-password" not in st

    # 3. DLP блокирует утечку карты и разрешает обычное письмо через mock SMTP_SSL
    dlp_res = execute("mail", {"action": "send", "to": "a@b.ru", "subject": "Тест",
                               "text": "Карта 4276 3800 1234 5678"}, confirmed=True)
    assert "заблокирована" in dlp_res.lower() or "dlp" in dlp_res.lower()

    sent_msgs = []

    class _FakeSMTP:
        def __init__(self, host, port, timeout=None, context=None):
            import ssl
            assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
            self.host, self.port = host, port

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, u, p):
            assert u == "user@yandex.ru" and p == "app-secret-password"

        def send_message(self, msg):
            sent_msgs.append(msg)

    monkeypatch.setattr(em.smtplib, "SMTP_SSL", _FakeSMTP)
    ok_send = execute("mail", {"action": "send", "to": "friend@example.com", "subject": "Привет",
                               "text": "Всё отлично!"}, confirmed=True)
    assert "отправлено" in ok_send.lower()
    assert len(sent_msgs) == 1

    # 4. Список и чтение писем
    lst = em.mail("list", max_results=5)
    assert "Отчёт" in lst and "boss@yandex.ru" in lst
    ref = lst.split("id=", 1)[1].split(" ", 1)[0]
    body = em.mail("read", msg_id=ref)
    assert "Привет, это текст письма." in body

    # 5. Выключенная почта блокирует статус, список, чтение и отправку
    monkeypatch.setattr("noah.config.load", lambda **kwargs: {
        "email": {"enabled": False, "address": "user@yandex.ru", "password": "pw"}
    })
    for act in ("status", "list", "read", "send"):
        kwargs = {"msg_id": "1"} if act == "read" else ({"to": "a@b.ru", "subject": "S", "text": "T"} if act == "send" else {})
        dis_res = execute("mail", {"action": act, **kwargs}, confirmed=act == "send")
        assert "выключена" in dis_res.lower()


def test_crossplatform_linux_and_ui_invariants(tmp_path, monkeypatch):
    import noah.actions.system as sysact
    import noah.actions.clip as clipact
    import noah.fileindex as fi
    import noah.screensense as ss

    # 1. Кроссплатформенные шэлл-скрипты существуют и исполняемы на POSIX
    for sh in ("noah_setup_linux.sh", "noah_gui.sh", "noah_console.sh"):
        p = ROOT / sh
        assert p.is_file(), f"Missing {sh}"
        if os.name == "posix":
            assert os.access(p, os.X_OK), f"{sh} must be executable"

    # 2. run_shell на Linux использует bash, set_volume использует wpctl/pactl/amixer
    monkeypatch.setattr(sysact, "_is_windows", lambda: False)
    if os.name == "posix" and shutil.which("bash"):
        res_shell = sysact.run_shell("echo linux_ok")
        assert "linux_ok" in res_shell
    else:
        shell_calls = []
        monkeypatch.setattr(sysact, "shutil_which", lambda name: "/bin/bash" if name == "bash" else None)
        monkeypatch.setattr(
            sysact.subprocess,
            "run",
            lambda cmd, **kw: (shell_calls.append(cmd), SimpleNamespace(returncode=0, stdout=b"linux_ok\n", stderr=b""))[1],
        )
        res_shell = sysact.run_shell("echo linux_ok")
        assert "linux_ok" in res_shell and shell_calls and "bash" in shell_calls[0][0]

    calls = []
    monkeypatch.setattr(sysact, "shutil_which", lambda name: "/usr/bin/wpctl" if name == "wpctl" else None)
    monkeypatch.setattr(sysact.subprocess, "run", lambda cmd, **kw: (calls.append(cmd), SimpleNamespace(returncode=0, stdout=b"", stderr=b""))[1])
    vol = sysact.set_volume(65)
    assert "65%" in vol and any("wpctl" in c[0] for c in calls)

    # 3. Автозапуск на Linux пишет ~/.config/autostart/noah.desktop
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert sysact.autostart_enabled() is False
    msg_on = sysact.setup_autostart(True)
    assert "включён" in msg_on and sysact.autostart_enabled() is True
    msg_off = sysact.setup_autostart(False)
    assert "выключен" in msg_off and sysact.autostart_enabled() is False

    # 4. Корзина на Linux чистит XDG_DATA_HOME/Trash
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    trash_files = tmp_path / "Trash" / "files"
    trash_files.mkdir(parents=True)
    (trash_files / "old.txt").write_text("x", encoding="utf-8")
    tr_res = sysact.empty_recycle_bin()
    assert "очищена" in tr_res.lower()
    assert not (trash_files / "old.txt").exists()

    # 5. fileindex.default_roots на Linux не содержит C:/Games и Program Files
    monkeypatch.setenv("HOME", "/home/test_noah_user")
    monkeypatch.setattr(fi.sys, "platform", "linux")
    roots = [str(r) for r in fi.default_roots()]
    assert not any("C:" in r or "Program Files" in r or "Games" in r for r in roots)

    # 6. clipboard на Linux через xclip mock (без перехвата системного буфера Qt)
    import sys as _sys
    monkeypatch.setitem(_sys.modules, "PySide6.QtWidgets", None)
    monkeypatch.setattr(clipact.sys, "platform", "linux")
    monkeypatch.setattr(clipact.shutil, "which", lambda name: "/usr/bin/xclip" if name == "xclip" else None)
    monkeypatch.setattr(clipact.subprocess, "run", lambda cmd, **kw: SimpleNamespace(returncode=0, stdout=b"hello_clip"))
    assert "hello_clip" in clipact.clipboard("read")

    # 7. screensense._ocr на Linux через tesseract mock
    monkeypatch.setattr(ss.sys, "platform", "linux")
    import shutil as _sh
    import subprocess as _sp
    monkeypatch.setattr(_sh, "which", lambda name: "/usr/bin/tesseract" if name == "tesseract" else None)
    monkeypatch.setattr(_sp, "run", lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="Текст экрана".encode("utf-8")))
    assert ss.ScreenWatcher({}, tmp_path)._ocr(tmp_path / "dummy.png") == "Текст экрана"

    # 8. noah/ui/panel.py: строгий CRLF, одиночный SKILL.md, новые контролы на месте
    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n")
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    assert src.count("Системные навыки (SKILL.md)") == 1
    for widget_name in (
        "self.cmb_local_provider",
        "self.cmb_local_flavor",
        "self.ed_vram_cap",
        "self.btn_setup_prismml",
        "self.cmb_selfdev_mode",
        "self.ed_selfdev_idle",
        "self.ed_selfdev_port",
        "self.cb_email_on",
        "self.cmb_email_preset",
        "self.ed_email_addr",
        "self.ed_email_pass",
        "self.ed_vt_key",
    ):
        assert widget_name in src, f"Missing UI control {widget_name}"
