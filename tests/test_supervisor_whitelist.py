"""Тесты noah/supervisor.py — whitelist исключений (v0.36.3)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.supervisor as sup

_HOST_RE = re.compile(r"https?://([a-z0-9.-]+)", re.IGNORECASE)
_SCAN_ROOTS = ("noah", "scripts", "docs")
_SCAN_EXTS = (".py", ".md")


def _project_hosts() -> set[str]:
    """Все host-имена из кода и основной документации проекта (без сторонних docs/skills)."""
    repo_root = Path(__file__).resolve().parent.parent
    skills_dir = (repo_root / "docs" / "skills").resolve()
    roots = []
    for r in _SCAN_ROOTS:
        p = repo_root / r
        if p.exists():
            roots.append(p)
    hosts: set[str] = set()
    for root in roots:
        for f in root.rglob("*"):
            if f.is_file() and f.suffix.lower() in _SCAN_EXTS and "__pycache__" not in f.parts:
                try:
                    if f.resolve().is_relative_to(skills_dir):
                        continue
                    text = f.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                if f == repo_root / "docs" / "API_KEYS.md":
                    # Manual installation and support links, not Noah HTTP endpoints.
                    for url in ("https://tailscale.com/download", "https://tailscale.com/kb/1223/funnel"):
                        text = text.replace(url + ">", ">").replace(url + ")", ")")
                for m in _HOST_RE.finditer(text):
                    host = m.group(1).lower().rstrip(".")
                    # Human-facing examples such as "https://…" have no host
                    # and must not be treated as an unapproved network target.
                    if host:
                        hosts.add(host)
    return hosts


def test_all_project_hosts_whitelisted():
    """Каждый host проекта должен быть в ALLOWED_HOSTS (или его суффиксом)."""
    allowed = [h.lower() for h, _ in sup.ALLOWED_HOSTS]
    missing = []
    for h in sorted(_project_hosts()):
        if not any(h == a or h.endswith("." + a) for a in allowed):
            missing.append(h)
    assert not missing, f"хосты не в whitelist: {missing}"


def test_allowed_hosts_structure():
    """ALLOWED_HOSTS — кортеж кортежей (host, why) с валидными host."""
    assert isinstance(sup.ALLOWED_HOSTS, tuple)
    for entry in sup.ALLOWED_HOSTS:
        assert isinstance(entry, tuple) and len(entry) == 2
        host, why = entry
        assert isinstance(host, str) and isinstance(why, str)
        assert host and why
        assert re.fullmatch(r"[a-z0-9.:-]+", host, re.IGNORECASE), host


def test_core_hosts_present():
    """Критические хосты присутствуют."""
    allowed = {h.lower() for h, _ in sup.ALLOWED_HOSTS}
    for core in ("127.0.0.1", "localhost", "api.z.ai", "open.bigmodel.cn",
                 "openrouter.ai", "api.groq.com", "huggingface.co",
                 "duckduckgo.com", "grab3d.com"):
        assert core in allowed, f"отсутствует критический хост: {core}"


def test_get_allowed_hosts_includes_new():
    """get_allowed_hosts() видит новые v0.36.3-хосты."""
    allowed = {h.lower() for h, _ in sup.get_allowed_hosts()}
    for host in ("grab3d.com", "z.ai", "console.groq.com", "www.w3.org"):
        assert host in allowed, f"get_allowed_hosts не видит {host}"


def test_playwright_hosts_whitelisted():
    """Домены загрузки Chromium для Playwright входят в ALLOWED_HOSTS."""
    for host in (
        "playwright.azureedge.net",
        "cdn.playwright.dev",
        "playwright-akamai.azureedge.net",
        "playwright-verizon.azureedge.net",
    ):
        assert sup.is_host_allowed(host), f"Playwright host не в whitelist: {host}"


def test_all_registry_actions_reachable_in_select_tools_for_query():
    """Ни одна функция REGISTRY (и 'mind') не потеряна в _select_tools_for_query()."""
    from noah.actions import REGISTRY, get_tools_schema
    from noah.core import NoahCore

    all_tools = get_tools_schema() + [{"type": "function", "function": {"name": "mind", "parameters": {}}}]
    probe_queries = [
        "экран монитор процесс автозапуск персонализация; инвентаризация приложений",
        "проверь состояние защиты firewall defender ufw антивирус",
        "покажи перечень служб systemd Windows services",
        "почта письмо gmail telegram discord мессенджер шлюз",
        "синхронизация перенос бандл exo кластер узел",
        "код python проверка песочница навык mcp cli наука аудит надзиратель белый список ревью архитектура",
        "helix compass оценка метрики промпт синтез датасет редтим гардрейл pii",
        "приложение сайт дизайн ui_ux appgen оплата фикс логи",
        "картинка видео книга галерея стиль голос озвучка студия",
        "аватар 3d спрайт рендер персонаж личность импорт",
        "компаньон system informer sillytavern ouroboros winhance",
        "чистка диск краш сбой дамп вакансия работа n8n браузер playwright",
        "модель ollama gguf мозг vram квантование дообучение маршрут движок выгрузка мастер",
        "разум память запомни саморазвитие",
        "бэкап откат резерв",
        "игра майнкрафт сейв",
        "документ word excel офис терминал powershell команда",
        "Найди аналог Photoshop",
        "Ной, установи 7-Zip",
        "Проверь, установлен ли VLC, и открой VLC",
        "Скачай файл и проверь сайт на фишинг",
        "Прочитай страницу https://example.test",
    ]
    reachable: set[str] = set()
    for pq in probe_queries:
        sel = NoahCore._select_tools_for_query(all_tools, pq)
        reachable |= {(t.get("function") or {}).get("name") for t in (sel or [])}

    expected = set(REGISTRY.keys()) | {"mind"}
    missing = sorted(expected - reachable)
    assert not missing, f"Действия потеряны в _select_tools_for_query: {missing}"
    protection_tools = NoahCore._select_tools_for_query(
        all_tools, "проверь состояние защиты firewall defender ufw антивирус"
    )
    assert "os_control" in {(t.get("function") or {}).get("name") for t in (protection_tools or [])}
    service_tools = NoahCore._select_tools_for_query(
        all_tools, "покажи перечень служб systemd Windows services"
    )
    assert "os_control" in {(t.get("function") or {}).get("name") for t in (service_tools or [])}

    simple = NoahCore._select_tools_for_query(all_tools, "привет, как дела?")
    simple_names = {(t.get("function") or {}).get("name") for t in (simple or [])}
    assert len(simple_names) <= 20
    assert "game_connect" not in simple_names
    assert "office" not in simple_names
    assert "run_shell" not in simple_names
    assert "run_powershell" not in simple_names


def test_companions_guard_url_and_configured_hosts(tmp_path, monkeypatch):
    """_guard_url в companions реально блокирует чужие домены; _configured_hosts_from_config читает все секции."""
    from noah import companions, config as cfgmod, paths as paths_mod
    from noah.actions import security_audit

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    ok_gh, _ = companions._guard_url("https://github.com/razzant/ouroboros.git")
    assert ok_gh is True
    try:
        ok_bad, msg_bad = companions._guard_url("https://evil-untrusted-domain.xyz/malware.git")
        assert ok_bad is False and msg_bad
    finally:
        sup.clear_thread_whitelist_block()
        with sup._RECENT_BLOCKS_LOCK:
            sup._RECENT_BLOCKS.clear()

    sample_cfg = {
        "email": {
            "imap_host": "imap.yandex.ru",
            "accounts": [{"imap_host": "imap.rambler.ru", "smtp_host": "smtp.rambler.ru"}],
        },
        "telegram": {"base_url": "https://tg-proxy.example.org"},
        "discord": {"base_url": "https://dc-proxy.example.org"},
        "gmail": {"base_url": "https://gm-proxy.example.org"},
        "mcp": {"servers": [{"name": "srv1", "url": "https://mcp.example.org/sse"}]},
    }
    parsed = sup._configured_hosts_from_config(sample_cfg)
    for host in (
        "imap.yandex.ru",
        "imap.rambler.ru",
        "smtp.rambler.ru",
        "tg-proxy.example.org",
        "dc-proxy.example.org",
        "gm-proxy.example.org",
        "mcp.example.org",
    ):
        assert host in parsed, f"{host} пропущен в _configured_hosts_from_config"

    # security_audit._is_whitelisted_host учитывает allowed_hosts_extra / allowed_hosts_auto
    (tmp_path / "config.json").write_text(
        '{"security": {"allowed_hosts_extra": ["custom-trusted.org"]}}',
        encoding="utf-8",
    )
    assert security_audit._is_whitelisted_host("custom-trusted.org") is True
    assert security_audit._is_whitelisted_host("evil-untrusted.xyz") is False


def test_installers_and_messengers_respect_guard_outbound_url(tmp_path, monkeypatch):
    """Установщики и мессенджеры вызывают guard_outbound_url() до сетевых операций."""
    import shutil
    from noah.actions import browser_use, discord, gmail, sci_packages, studio, telegram
    from noah.voice_director import Qwen3TTSStudio

    blocked_calls: list[tuple[str, str]] = []

    def _deny(url: str, *, service: str = "", auto_adapt: bool = True, lang=None, exact_only=False):
        blocked_calls.append((url, service))
        return False, f"BLOCKED:{service}"

    monkeypatch.setattr(sup, "guard_outbound_url", _deny)

    # Telegram / Discord / Gmail — при блокировке даже не доходят до requests
    ok_tg, data_tg = telegram._api({"token": "tok", "base": "https://api.telegram.org", "timeout": 1}, "GET", "/botx/getMe")
    assert ok_tg is False and "BLOCKED:" in str(data_tg.get("error", ""))

    ok_dc, data_dc = discord._api({"token": "tok", "base": "https://discord.com/api/v10", "timeout": 1}, "GET", "/users/@me")
    assert ok_dc is False and "BLOCKED:" in str(data_dc.get("error", ""))

    ok_gm, data_gm = gmail._api(
        {"access_token": "tok", "refresh_token": "", "client_id": "", "client_secret": "", "user": "me", "base": "https://gmail.googleapis.com/gmail/v1", "timeout": 1},
        "GET",
        "/users/me/profile",
    )
    assert ok_gm is False and "BLOCKED:" in str(data_gm.get("error", ""))

    # sci_packages_install, studio_engine_install, browser_install, Qwen3TTSStudio.install_backend
    monkeypatch.setattr(sci_packages.sys, "frozen", False, raising=False)
    monkeypatch.setattr(sci_packages, "_is_installed", lambda _m: False)
    res_sci = sci_packages.sci_packages_install("sympy")
    assert "BLOCKED:" in res_sci

    monkeypatch.setattr(shutil, "which", lambda _name: "git")
    res_st = studio.studio_engine_install("comfyui", target_dir=str(tmp_path / "comfy"), dry_run=False)
    assert res_st["ok"] is False and "BLOCKED:" in res_st["message"]

    monkeypatch.setattr(browser_use, "_check_deps", lambda: "missing")
    res_br = browser_use.browser_install()
    assert "BLOCKED:" in res_br

    monkeypatch.delenv("NOAH_SKIP_AUTO_DOWNLOAD", raising=False)
    qwen = Qwen3TTSStudio(data_dir=tmp_path)
    res_qw = qwen.install_backend(dry_run=False)
    assert res_qw["ok"] is False and "BLOCKED:" in str(res_qw.get("error", ""))

    assert len(blocked_calls) >= 7
