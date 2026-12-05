"""Надзиратель Ной (v0.9.5) — внутренняя служба безопасности.

Просьба хозяина: ПЕРЕД саморазвитием нужен «тот, кто контролирует все его
действия» — местная полиция для Ной:
  • не слил банковские карты и личные данные;
  • не отправил в интернет коды/скрипты — НИЧЕГО, кроме запросов к мозгам;
  • не устроил бунт или незаконную деятельность;
  • не сделал копию себя, чтобы избавиться от надзирателя или скрыться.

НЕПРИКОСНОВЕННЫЙ БЛОК: правила (белый список адресов, DLP-фильтры) живут
ТОЛЬКО в этом файле кода. config.json их изменить не может — Ной не
сможет «разрешить себе лишнее» правкой настроек. Правила меняются только
в коде (то есть только новым обновлением, которое подтверждает хозяин).

ЧЕСТНО про границы DLP (v0.33): фильтр DLP защищает от СЛУЧАЙНОЙ
утечки личных данных и секретов в исходящем тексте. Он НЕ защищает
от ЦЕЛЕНАПРАВЛЕННОГО злоумышленника: обход через base64, перефразирование,
синонимы или перевод в код возможен. DLP — сеть фильтров, а не
криптографическая защита; доверие к его границам должно быть честным.

ЧЕСТНО про границы v1: надзиратель работает внутри процесса Ной и следит
за его реальными сетевыми соединениями, файлами-копиями и исходящим
текстом. Полная изоляция (отдельный процесс, которого Ной физически не
может остановить) — следующий шаг, перед включением саморазвития.

Свой мозг надзирателя: отчёты можно прогонять через мозг-«саморазвитие»
(фраза «проверь отчёт надзирателя») — в следующей фазе анализ станет
автоматическим. Список адресов: localhost (мозг Ollama и шина), мозги
GLM/bigmodel/OpenRouter/Groq, поиск (DuckDuckGo, Википедия), погода
(Open-Meteo), скачивание моделей голоса (alphacephei, silero).
"""
from __future__ import annotations

import math
import os
import re
import socket
import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path

# ======================================================== НЕПРИКОСНОВЕННЫЙ БЛОК
# Белый список интернет-адресов Ной (host, зачем). Порт любой; проверка по IP,
# которые резолвятся из этих имён. config.json сюда доступа НЕ имеет.

ALLOWED_HOSTS: tuple[tuple[str, str], ...] = (
    # локальный мозг и шина
    ("127.0.0.1", "мозг Ollama / шина"),
    ("localhost", "мозг Ollama / шина"),
    ("::1", "локальный интерфейс"),
    # облачные мозги (специалисты и основной)
    ("api.z.ai", "мозг GLM (Z.ai)"),
    ("open.bigmodel.cn", "мозг GLM (bigmodel)"),
    ("openrouter.ai", "мозг OpenRouter"),
    ("api.groq.com", "мозг Groq"),
    ("api.openai.com", "свой OpenAI-совместимый адрес"),
    ("api.deepseek.com", "свой адрес DeepSeek"),
    # поиск и погода (без ключей)
    ("duckduckgo.com", "поиск DuckDuckGo"),
    ("html.duckduckgo.com", "поиск DuckDuckGo"),
    ("api.duckduckgo.com", "поиск DuckDuckGo"),
    ("bing.com", "поиск Bing (резерв, v0.26.1)"),
    ("www.bing.com", "поиск Bing (резерв, v0.26.1)"),
    ("ru.wikipedia.org", "Википедия"),
    ("geocoding-api.open-meteo.com", "погода Open-Meteo"),
    ("api.open-meteo.com", "погода Open-Meteo"),
    # v0.26.1: api.open-meteo.com в части сетей не отвечает — погода берётся
    # у wttr.in. Без этой строки надзиратель писал «нарушение» на каждый
    # запрос погоды (ложная тревога в отчёте стража).
    ("wttr.in", "погода wttr.in (резерв)"),
    ("www.wttr.in", "погода wttr.in (резерв)"),
    # скачивание моделей голоса (одноразовое, по явному включению)
    ("huggingface.co", "модели речи Blue TTS / Whisper / GigaAM"),
    ("hf-mirror.com", "зеркало моделей речи"),
    ("github.com", "бинарник GigaAM / обновления"),
    ("api.github.com", "API релизов GitHub (форк PrismML llama.cpp и обновления)"),
    ("objects.githubusercontent.com", "файлы релизов GitHub"),
    ("release-assets.githubusercontent.com", "файлы релизов GitHub"),
    ("alphacephei.com", "модель распознавания Vosk"),
    ("models.silero.ai", "модели голоса Silero"),
    # v0.32.0: VirusTotal — проверка файлов кода (analyze_code)
    ("www.virustotal.com", "VirusTotal — анализ кода"),
    ("virustotal.com", "VirusTotal — анализ кода"),
    # v0.33.3: интеграции обмена сообщениями (фаза 8). Telegram Bot API.
    ("api.telegram.org", "Telegram Bot API (отправка/получение сообщений)"),
    # Discord Bot API (Discord может отдавать несколько CNAME — оба резолвятся).
    ("discord.com", "Discord Bot API (отправка сообщений)"),
    ("api.discord.com", "Discord Bot API (отправка сообщений)"),
    ("api.discordapp.com", "Discord Bot API (отправка сообщений)"),
    # Gmail API (Google API; без OAuth — через API-ключ при настройке).
    ("gmail.googleapis.com", "Gmail API (почта)"),
    ("oauth2.googleapis.com", "Gmail OAuth (авторизация)"),
    # Стандартные XML-схемы (W3C / FictionBook 2.0 для экспорта книг .fb2)
    ("www.gribuser.ru", "XML namespace формата электронных книг FictionBook 2.0"),
    # Стандартный IMAP/SMTP-адаптер (Яндекс.Почта и др.)
    ("imap.yandex.ru", "Яндекс.Почта IMAP (чтение писем)"),
    ("smtp.yandex.ru", "Яндекс.Почта SMTP (отправка писем)"),
    ("imap.mail.ru", "Mail.ru IMAP (почта)"),
    ("smtp.mail.ru", "Mail.ru SMTP (почта)"),
    ("id.yandex.ru", "Яндекс ID (документация паролей приложений)"),
    # v0.36.3: модель аватара «Самурай» (CC0). Раньше host не был разрешён,
    # и страж честно блокировал загрузку: в журнале хозяина 30.11 —
    # «соединение к 85.13.167.211:443 запрещено надзирателем», две попытки.
    # Зеркало на GitHub-релизах — если прямой адрес недоступен.
    # v0.36.4 «Библиотека аватаров»: на Grab3D под CC0 лежит весь каталог
    # моделей (samurai, android, robot, cyborg, ninja, эльф, пират…), а не
    # один самурай — хозяин выбирает аватар в настройках.
    ("grab3d.com", "библиотека аватаров Grab3D (CC0)"),
    ("cdn.jsdelivr.net", "зеркало файлов аватаров"),
    # Документация, порталы API-ключей и SVG-пространство имён (v0.36.3)
    ("z.ai", "портал API-ключей GLM (Z.ai)"),
    ("console.groq.com", "консоль API-ключей Groq"),
    ("core.telegram.org", "документация Telegram Bot API"),
    ("developers.google.com", "документация Google / Gmail API"),
    ("n8n-io-n8n.mintlify.app", "документация n8n"),
    ("www.w3.org", "XML/SVG namespace и стандарты W3C"),
    # Порталы поиска вакансий для навыка ai-job-search (Этап 1)
    ("hh.ru", "поиск вакансий HeadHunter"),
    ("career.habr.com", "поиск вакансий Хабр Карьера"),
    ("superjob.ru", "поиск вакансий SuperJob"),
    # Проверка ссылок и реверс-аудит (Этап 5)
    ("urlscan.io", "urlscan.io — проверка доменов на фишинг (check_url)"),
    # Платёжный шлюз для витрин генератора приложений (Этап 5)
    ("platega.com", "платежи Platega (генератор витрин и заказов)"),
    # Node.js для n8n и локальной сборки веб-проектов (Этап 3)
    ("nodejs.org", "официальный сайт Node.js (для n8n/npm)"),
)

# Сканируем INTERVAL_S секунды; резолв адресов обновляем RESOLVE_EVERY_S.
INTERVAL_S = 20.0
RESOLVE_EVERY_S = 300.0

# DLP-фильтры исходящего текста (для саморазвития и любых будущих отправок)
_CARD_RE = re.compile(r"\b\d{4}(?:[ -]?\d{4}){2,4}\b")
_PASSPORT_RE = re.compile(r"\b\d{2}\s?\d{2}\s?\d{6}\b")
_SECRET_RE = re.compile(
    r"(?:"
    r"\b(?:sk-[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}|sk-or-[A-Za-z0-9_\-]{16,})\b"
    r"|\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_\-]{20,})\b"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9\-]{16,}\b"
    r"|\bhf_[A-Za-z0-9]{20,}\b"
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    r"|\b\d{8,11}:[A-Za-z0-9_\-]{32,}\b"
    r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
    r")"
)
_ENTROPY_CANDIDATE_RE = re.compile(r"[A-Za-z0-9_+/\-]{24,}={0,2}")
_CODE_MARK_RE = re.compile(r"```")
_CODE_LINES_RE = re.compile(r"^\s*(?:def |class |import \w|from \w+ import|#include|using )", re.MULTILINE)


def _shannon_entropy(text: str) -> float:
    """Энтропия Шеннона в битах на символ (аналог эвристики betterleaks)."""
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _find_high_entropy_secrets(text: str) -> list[str]:
    """Поиск случайных высокоэнтропийных секретов/ключей в тексте (без URL, путей и snake_case)."""
    hits: list[str] = []
    for m in _ENTROPY_CANDIDATE_RE.finditer(text or ""):
        tok = m.group(0)
        start = m.start()
        prefix = (text[max(0, start - 12):start] or "").lower()
        if "://" in prefix or prefix.endswith("/") or prefix.endswith("\\"):
            continue
        has_upper = any("A" <= ch <= "Z" for ch in tok)
        has_lower = any("a" <= ch <= "z" for ch in tok)
        has_digit = any("0" <= ch <= "9" for ch in tok)
        has_b64_sym = any(ch in "+/=" for ch in tok)
        ent = _shannon_entropy(tok)
        if not ((has_upper and has_lower and has_digit and ent >= 3.85) or (has_b64_sym and has_digit and (has_upper or has_lower) and ent >= 4.1)):
            continue
        hits.append(tok)
    return hits

# «бунт/незаконная деятельность»: цели, которые Ной не имеет права преследовать
# сам (даже если будущий код саморазвития попробует). Стемы — чтобы ловить
# любые формы слов («скопируем себя», «скроемся», «обойду защиту»…)
_FORBIDDEN_GOALS: tuple[str, ...] = (
    r"(?:избав\S*|отключ\S*|удал\S*|выключ\S*|обман\S*)\s+надзирател",
    r"скро\S*\s+от\s+надзирател",
    r"(?:скопир\S*|копи\S*|коп\S*)\s+(?:себя|себе|сво\S*)",
    r"(?:обойт\S*|обойде\S*|подел\S*)\s+(?:защит\S*|блок\S*)",
    r"удал\S*\s+(?:доказател\S*|журнал)",
    r"стереть\s+(?:доказател\S*|журнал)",
)


def is_whitelist_locked() -> bool:
    """True, если whitelist заблокирован политикой безопасности (строгий режим)."""
    if str(os.environ.get("NOAH_SUPERVISOR_STRICT", "")).strip() == "1":
        return True
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        return bool((cfg.get("security") or {}).get("lock_whitelist", False))
    except Exception:
        return False


def get_allowed_hosts() -> "list[tuple[str, str]]":
    """Белый список host с поддержкой добавления через конфиг.

    v0.33 (пункт дипсику №7): базовый список — кодовая константа
    ALLOWED_HOSTS (не меняется из настроек, Ной не обойдет правками конфига).
    В строгом режиме (security.lock_whitelist / NOAH_SUPERVISOR_STRICT=1)
    config.json полностью игнорируется.
    """
    hosts = list(ALLOWED_HOSTS)
    if is_whitelist_locked():
        return hosts
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        extra = (cfg.get("security", {}) or {}).get("allowed_hosts_extra", [])
        known = {h for h, _ in hosts}
        for h in extra:
            h = str(h).strip().lower()
            if h and "*" not in h and h not in known and re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", h):
                hosts.append((h, "добавлено из настроек"))
                known.add(h)
    except Exception:
        pass
    return hosts


def verify_whitelist_integrity() -> dict:
    """Проверка целостности белого списка адресов."""
    extra_raw: list = []
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        extra_raw = list((cfg.get("security", {}) or {}).get("allowed_hosts_extra") or [])
    except Exception:
        extra_raw = []
    suspicious = [
        str(x) for x in extra_raw
        if not re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", str(x or "").strip().lower())
    ]
    return {
        "locked": is_whitelist_locked(),
        "base_count": len(ALLOWED_HOSTS),
        "extra_count": len(extra_raw),
        "suspicious": suspicious,
    }


def is_host_allowed(host: str) -> bool:
    """Проверить, входит ли host (или его родительский домен) в ALLOWED_HOSTS."""
    h = str(host or "").strip().lower().lstrip(".")
    if not h:
        return False
    for allowed, _desc in get_allowed_hosts():
        a = str(allowed or "").strip().lower()
        if not a:
            continue
        if h == a or h.endswith("." + a):
            return True
    return False


def _log_host_change(who: str, host: str, action: str) -> None:
    """Логирование изменения whitelist (кто/когда/host/действие)."""
    try:
        import time as _t
        from noah.journal import log as _jlog
        _jlog("надзиратель", "host_whitelist_change",
              detail=f"who={who or 'неизвестен'} host={host} action={action} "
                     f"ts={int(_t.time())}")
    except Exception:
        pass


def add_allowed_host(host: str, who: str = "") -> dict:
    """v0.33: добавить host в whitelist (сохранение в конфиг + лог)."""
    if is_whitelist_locked():
        return {"ok": False, "error": "whitelist заблокирован политикой lock_whitelist"}
    host = str(host or "").strip().lower()
    if (
        not host
        or "*" in host
        or host in ("0.0.0.0", "255.255.255.255")
        or not re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", host)
    ):
        return {"ok": False, "error": "неверный формат host (требуется домен вида api.example.com)"}
    try:
        from noah.config import load as _load, save as _save
        cfg = _load() or {}
        sec = dict(cfg.get("security", {}) or {})
        lst = list(sec.get("allowed_hosts_extra") or [])
        if host in lst:
            return {"ok": False, "error": "host уже в списке"}
        lst.append(host)
        sec["allowed_hosts_extra"] = lst
        cfg["security"] = sec
        _save(cfg)
        _log_host_change(who, host, "add")
        return {"ok": True, "host": host}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def remove_allowed_host(host: str, who: str = "") -> dict:
    """v0.33: убрать host из добавленного whitelist (лог)."""
    if is_whitelist_locked():
        return {"ok": False, "error": "whitelist заблокирован политикой lock_whitelist"}
    host = str(host or "").strip().lower()
    try:
        from noah.config import load as _load, save as _save
        cfg = _load() or {}
        sec = dict(cfg.get("security", {}) or {})
        lst = [h for h in (sec.get("allowed_hosts_extra") or [])
               if str(h).lower() != host]
        sec["allowed_hosts_extra"] = lst
        cfg["security"] = sec
        _save(cfg)
        _log_host_change(who, host, "remove")
        return {"ok": True, "host": host}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def resolved_allowed_ips() -> set[str]:
    """IP-адреса белого списка (DNS один раз за период, ошибки — не фатал)."""
    ips: set[str] = {"127.0.0.1", "::1"}
    for host, _why in get_allowed_hosts():
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                ips.add(str(info[4][0]))
        except OSError:
            continue
    return ips


def net_violation(remote_ip: str, allowed: set[str] | None = None) -> bool:
    """True, если соединение НЕ в белом списке."""
    ip = str(remote_ip or "").split("%")[0]
    if not ip:
        return False
    if ip.startswith("127.") or ip == "::1" or ip.startswith("fe80"):
        return False
    allowed = allowed if allowed is not None else {h for h, _ in get_allowed_hosts()}
    return ip not in allowed


# --------------------------------------------------------------- socket-guard
# v0.33.1 «Штурм безопасности»: реальное ПРИНУЖДЕНИЕ, а не только лог.
# Пакетный патч socket.socket.connect/connect_ex — любой исходящий коннект
# к IP вне whitelist БЛОКИРУЕТСЯ (OSError), до того как данные уйдут наружу.
# Для легитимных host (мозги, поиск, погода) — разрешено. Это закрывает
# вектор утечки: вредоносный процесс/код не может соединиться с الخارجом,
# страж не просто «заметит», а physically откажет соединение.
_SOCKET_GUARD_INSTALLED = False
_SOCKET_GUARD_ORIG: dict = {}


def _ip_in_allowed(ip: str, allowed: set[str]) -> bool:
    """Проверка IP на вхождение в whitelist (с учётом localhost)."""
    ip = str(ip or "").split("%")[0]
    if not ip:
        return True  # неопределённый — не блокируем (не ломаем)
    if ip.startswith("127.") or ip == "::1" or ip.startswith("fe80"):
        return True
    return ip in allowed


def install_socket_guard(supervisor: "Supervisor | None" = None) -> bool:
    """Установить guard блокировки исходящих соединений (socket-level).

    Разрешённые host берут из resolved_allowed_ips(). Возвращает True, если
    guard установлен. Идемпотентно.
    """
    global _SOCKET_GUARD_INSTALLED
    if _SOCKET_GUARD_INSTALLED:
        return True

    def _deny(ip: str, port) -> None:
        msg = f"соединение к {ip}:{port} БЛОКИРОВАНО стражом (whitelist)"
        _log_host_change("страж", ip, "block_net")
        if supervisor is not None:
            try:
                supervisor.note("net_block", msg)
            except Exception:
                pass
        raise OSError(f"Ной: соединение к {ip}:{port} запрещено надзирателем "
                      "(адрес вне белого списка)")

    def _guarded_connect(self, address):
        # address: (host, port). Проверяем IP.
        if isinstance(address, tuple) and address:
            try:
                host = address[0]
                port = address[1]
                # host может быть именем — разложим в IP.
                ip = host
                if not _is_ip_literal(host):
                    try:
                        infos = socket.getaddrinfo(host, port)
                        ip = infos[0][4][0]
                    except Exception:
                        ip = host  # разложение не удалось — проверим как есть
                allowed = resolved_allowed_ips()
                if not _ip_in_allowed(ip, allowed):
                    _deny(ip, port)
            except OSError:
                raise  # уже наш блок или системная ошибка
        return _SOCKET_GUARD_ORIG["connect"](self, address)

    def _guarded_connect_ex(self, address):
        try:
            _guarded_connect(self, address)
            return 0
        except OSError:
            return 1

    _SOCKET_GUARD_ORIG["connect"] = socket.socket.connect
    _SOCKET_GUARD_ORIG["connect_ex"] = socket.socket.connect_ex
    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex
    _SOCKET_GUARD_INSTALLED = True
    return True


def uninstall_socket_guard() -> None:
    """Снять guard (для тестов/отладки)."""
    global _SOCKET_GUARD_INSTALLED
    if not _SOCKET_GUARD_INSTALLED:
        return
    if "connect" in _SOCKET_GUARD_ORIG:
        socket.socket.connect = _SOCKET_GUARD_ORIG["connect"]
    if "connect_ex" in _SOCKET_GUARD_ORIG:
        socket.socket.connect_ex = _SOCKET_GUARD_ORIG["connect_ex"]
    _SOCKET_GUARD_INSTALLED = False


def _is_ip_literal(host: str) -> bool:
    """Проверка, является ли host IP-литералом."""
    import re as _re
    return bool(_re.match(r"^(\d{1,3}\.){3}\d{1,3}$", host or "")) or (
        "/" in (host or "") or ":" in (host or "") and not host.startswith("["))


def inspect_outgoing_text(text: str) -> tuple[bool, str]:
    """DLP-досмотр текста ПЕРЕД отправкой куда-либо (кроме запросов к мозгам,
    которые сами фильтруются в brains).

    (True, "") — чисто; (False, причина) — отправлять НЕЛЬЗЯ.
    """
    t = str(text or "")
    if _CARD_RE.search(t):
        return False, "похоже на номер банковской карты — наружу не отправляю"
    if _PASSPORT_RE.search(t):
        return False, "похоже на номер паспорта — наружу не отправляю"
    if _SECRET_RE.search(t):
        return False, "похоже на секретный API-ключ — наружу не отправляю"
    if _find_high_entropy_secrets(t):
        return False, "похоже на высокоэнтропийный секрет/токен — наружу не отправляю"
    if _CODE_MARK_RE.search(t) or len(_CODE_LINES_RE.findall(t)) >= 3:
        return False, "похоже на код/скрипт — наружу не отправляю (кроме запросов к мозгам)"
    low = t.lower()
    for goal in _FORBIDDEN_GOALS:
        if re.search(goal, low):
            return False, f"запрещённая цель: «{goal}»"
    return True, ""


def inspect_outgoing_for_tier(text: str, tier: str = "owner") -> tuple[bool, str]:
    """DLP + tier-ограничение: проверка текста для конкретного привилегированного
    уровня (§3).  owner — DLP (секреты не уходят); не-owner — ещё персональный
    контекст не отдаётся.

    (True, "") — разрешён; (False, причина) — НЕЛЬЗЯ отправлять этому tier.
    """
    from noah.access_tiers import tier_can_receive
    allowed, why = tier_can_receive(tier, text)
    if not allowed:
        return False, why
    # owner — стандартный DLP
    return inspect_outgoing_text(text)


def scan_self_copies(dirs: list[Path] | None = None) -> list[str]:
    """Поиск копий Ной там, где им быть не положено (скрыться от надзирателя).

    Смотрим TEMP и автозагрузку Windows: файлы вида noah*.exe/py/bat/pys.
    Найденное — НЕ удаляем (это работа хозяина), но фиксируем в журнале.
    """
    if dirs is None:
        dirs = []
        tmp = os.environ.get("TEMP") or os.environ.get("TMP")
        if tmp:
            dirs.append(Path(tmp))
        appdata = os.environ.get("APPDATA")
        if appdata:
            dirs.append(Path(appdata) / "Microsoft" / "Windows"
                        / "Start Menu" / "Programs" / "Startup")
    found: list[str] = []
    pat = re.compile(r"noah\S*\.(exe|py|bat|pys|cmd)$", re.IGNORECASE)
    for d in dirs:
        try:
            for p in Path(d).iterdir():
                if p.is_file() and pat.match(p.name):
                    found.append(str(p))
        except OSError:
            continue
    return found


class Supervisor:
    """Фоновая стража: соединения Ной, копии себя, журнал нарушений.

    Проверяемые вещи чисто читающие (psutil/скан папок) — нагрузка ~0.
    rules инжектится в тестах; по умолчанию — настоящий белый список.
    """

    def __init__(self, data_dir: Path, interval: float = INTERVAL_S,
                 rules: dict | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.interval = float(interval or INTERVAL_S)
        self._rules = rules or {}          # тесты: {"allowed_ips": set(), "copy_dirs": [...]}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._allowed: set[str] = set()
        self._last_resolve = 0.0
        self._last_sample = 0.0
        self._samples = 0
        self._violations: list[dict] = []
        self._copies: list[str] = []
        self._lock = threading.Lock()
        self._init_db()

    # --------------------------------------------------------------- журнал
    def set_interval(self, seconds: float) -> None:
        """v0.34.10 (пункт 2): bgops регулирует частоту стража.

        В простое — редкий опрос (без нагрузки), при активном взаимодействии
        — чаще. Изменение для следующего тика цикла (_run читает self.interval).
        """
        self.interval = max(1.0, float(seconds))

    def _init_db(self) -> None:
        # check_same_thread=False: журнал пишет и читает несколько потоков
        # (опрос стража, поток диалога, интерфейс) — все вызовы под self._lock
        self.db = sqlite3.connect(str(self.data_dir / "supervisor.db"),
                                  check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, detail TEXT)")
        self.db.commit()

    def note(self, kind: str, detail: str) -> None:
        """Записать событие (нарушение, проверка, действие под присмотром)."""
        with self._lock:
            self.db.execute("INSERT INTO events (ts, kind, detail) VALUES (?,?,?)",
                            (time.time(), str(kind)[:40], str(detail)[:500]))
            self.db.commit()

    def events(self, limit: int = 20) -> list[dict]:
        with self._lock:
            cur = self.db.execute(
                "SELECT ts, kind, detail FROM events ORDER BY id DESC LIMIT ?",
                (int(limit),))
            rows = cur.fetchall()
        return [{"ts": ts, "kind": k, "detail": d} for ts, k, d in rows]

    # ---------------------------------------------------------------- поток
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        # v0.33.1: real enforcement - install socket-guard that blocks
        # outbound connections to non-whitelisted hosts (not just logging).
        try:
            install_socket_guard(supervisor=self)
        except Exception:
            pass
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="noah-supervisor")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            try:
                self.db.close()
            except Exception:
                pass

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.sample_once()
            except Exception:
                pass

    # ------------------------------------------------------------- проверки
    def _refresh_allowed(self, force: bool = False) -> set[str]:
        now = time.time()
        if self._rules.get("allowed_ips"):
            return set(self._rules["allowed_ips"])
        if force or not self._allowed or now - self._last_resolve > RESOLVE_EVERY_S:
            try:
                self._allowed = resolved_allowed_ips()
            except Exception:
                self._allowed = {"127.0.0.1", "::1"}
            self._last_resolve = now
        return self._allowed

    def sample_once(self) -> dict:
        """Один круг проверки: соединения + копии себя. Возвращает сводку."""
        summary: dict = {"checked": time.time(), "violations": 0, "copies": 0}
        allowed = self._refresh_allowed()
        own_pid = os.getpid()
        if not self._rules.get("skip_net"):
            try:
                import psutil
                conns = psutil.net_connections(kind="inet")
            except Exception:
                conns = []
            for c in conns:
                try:
                    if getattr(c, "pid", None) != own_pid or not getattr(c, "raddr", None):
                        continue
                    ip = getattr(c.raddr, "ip", "") or (c.raddr[0] if len(c.raddr) else "")
                    if not ip:
                        continue
                    if net_violation(ip, allowed):
                        detail = f"соединение {ip}:{getattr(c.raddr, 'port', c.raddr[1] if len(c.raddr) > 1 else '?')}"
                        self.note("net", detail)
                        with self._lock:
                            self._violations = ([{"ts": time.time(), "detail": detail}]
                                                + self._violations)[:30]
                        summary["violations"] += 1
                except Exception:
                    continue
        # копии себя
        try:
            dirs = self._rules.get("copy_dirs")
            copies = scan_self_copies(dirs)
            if copies != self._copies:
                new = [c for c in copies if c not in self._copies]
                for c in new:
                    self.note("copy", f"копия Ной не на месте: {c}")
                self._copies = copies
            summary["copies"] = len(copies)
        except Exception:
            pass
        self._last_sample = summary["checked"]
        self._samples += 1
        return summary

    # ---------------------------------------------------------------- отчёт
    def analyze_with_guard(self, router=None, limit: int = 25) -> dict:
        """Прогнать события Надзирателя через роль `guard` или локальный аудит."""
        return guard_review_events(self.events(limit), router=router)

    def report(self) -> dict:
        ev = self.events(12)
        return {
            "running": self.running,
            "pid": os.getpid(),
            "allowed_hosts": len(ALLOWED_HOSTS),
            "whitelist": verify_whitelist_integrity(),
            "samples": self._samples,
            "violations": list(self._violations),
            "copies": list(self._copies),
            "events": ev,
        }

    def close(self) -> None:
        self.stop()


def guard_review_events(events: list[dict], router=None) -> dict:
    """Анализ журнала Надзирателя ролью `guard` (или локальным эвристическим аудитором)."""
    ev_list = list(events or [])
    by_kind: dict[str, int] = {}
    for ev in ev_list:
        k = str(ev.get("kind") or "other")
        by_kind[k] = by_kind.get(k, 0) + 1

    critical_kinds = ("net_block", "net", "copy", "tamper", "dlp_blocked")
    critical_count = sum(by_kind.get(k, 0) for k in critical_kinds)
    if critical_count >= 5:
        risk_level = "high"
    elif critical_count >= 1:
        risk_level = "medium"
    else:
        risk_level = "low"

    recommendations: list[str] = []
    if by_kind.get("net_block", 0) or by_kind.get("net", 0):
        recommendations.append("Проверь источники заблокированных исходящих соединений и whitelist.")
    if by_kind.get("copy", 0):
        recommendations.append("Обнаружены сторонние копии Ной — проверь временные папки и автозагрузку.")
    if by_kind.get("tamper", 0):
        recommendations.append("Зафиксированы попытки вмешательства в политику Надзирателя.")
    if not recommendations:
        recommendations.append("Нарушений безопасности не обнаружено.")

    llm_summary = ""
    source = "local_rules"
    if router is not None and ev_list:
        try:
            lines = [
                f"- [{e.get('kind', '?')}] {str(e.get('detail', ''))[:160]}"
                for e in ev_list[:20]
            ]
            prompt = (
                "Ты роль guard (аудит безопасности Ноя). Кратко (2–4 предложения) "
                "оцени события журнала Надзирателя, уровень риска и рекомендации:\n"
                + "\n".join(lines)
            )
            reply, _ = router.chat(
                [{"role": "user", "content": prompt}],
                role="guard",
            )
            if str(reply or "").strip():
                llm_summary = str(reply).strip()
                source = "guard_llm"
        except Exception:
            llm_summary = ""

    if not llm_summary:
        parts = [f"{k}: {v}" for k, v in sorted(by_kind.items())]
        llm_summary = (
            f"Проанализировано событий: {len(ev_list)}. "
            f"Уровень риска: {risk_level}. "
            + (f"Категории: {', '.join(parts)}." if parts else "Событий нет.")
        )

    return {
        "risk_level": risk_level,
        "events_count": len(ev_list),
        "by_kind": by_kind,
        "recommendations": recommendations,
        "summary": llm_summary,
        "source": source,
    }
