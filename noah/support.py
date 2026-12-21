"""Local support drafts and optionally configured diagnostic delivery."""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from noah import __version__ as _NOAH_VERSION
from noah.paths import app_data_dir

_SUPPORT_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def support_recipient() -> str:
    """Use only a local operator-provided address, not old/imported settings."""
    address = os.environ.get("NOAH_SUPPORT_EMAIL", "").strip()
    return address if len(address) <= 254 and _SUPPORT_ADDRESS.fullmatch(address) else ""

_LOCK = threading.Lock()
_LOCAL = threading.local()
_RECENT_ERRORS: dict[str, float] = {}
_HOUR_TIMESTAMPS: list[float] = []

_DEDUP_WINDOW_S = 900.0   # одинаковая (where, action) не чаще раза в 15 минут
_MAX_AUTO_PER_HOUR = 8     # жёсткий потолок авто-отчётов за час
_MAX_HISTORY = 200

_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_SECRET_PREFIX_RE = re.compile(
    r"\b(sk-[A-Za-z0-9_\-]{12,}|gsk_[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}|"
    r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9\-]{12,}|"
    r"Bearer\s+[A-Za-z0-9\._\-]{16,})\b"
)
_KV_SECRET_RE = re.compile(
    r'("(?:api_key|password|app_password|bot_token|secret|client_secret|refresh_token|access_token)"\s*:\s*")([^"]+)(")',
    re.IGNORECASE,
)


def support_dir() -> Path:
    d = Path(app_data_dir()) / "support"
    d.mkdir(parents=True, exist_ok=True)
    return d


def outbox_dir() -> Path:
    d = support_dir() / "outbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def history_path() -> Path:
    return support_dir() / "history.json"


def _load_cfg() -> dict:
    try:
        from noah import config as cfgmod
        return cfgmod.load() or {}
    except Exception:
        return {}


def support_settings(cfg: dict | None = None) -> dict:
    c = cfg if isinstance(cfg, dict) else _load_cfg()
    sec = c.get("support") if isinstance(c.get("support"), dict) else {}
    return {
        "developer_email": support_recipient(),
        "auto_send_errors": bool(support_recipient()) and sec.get("auto_send_errors") is True,
        "include_logs": sec.get("include_logs") is True,
        "include_hardware": sec.get("include_hardware") is True,
        "sender_contact": str(sec.get("sender_contact") or "").strip(),
    }


def save_support_settings(
    *,
    auto_send_errors: bool | None = None,
    include_logs: bool | None = None,
    include_hardware: bool | None = None,
    sender_contact: str | None = None,
) -> dict:
    from noah import config as cfgmod
    cfg = cfgmod.load() or {}
    sec = cfg.setdefault("support", {})
    sec.pop("developer_email", None)
    if auto_send_errors is not None:
        sec["auto_send_errors"] = bool(auto_send_errors)
    if include_logs is not None:
        sec["include_logs"] = bool(include_logs)
    if include_hardware is not None:
        sec["include_hardware"] = bool(include_hardware)
    if sender_contact is not None:
        sec["sender_contact"] = str(sender_contact or "").strip()[:160]
    cfgmod.save(cfg)
    return support_settings(cfg)


def _collect_config_secrets(cfg: dict) -> list[str]:
    secrets: list[str] = []

    def _walk(obj: object, key_hint: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                _walk(v, str(k).lower())
        elif isinstance(obj, list):
            for item in obj:
                _walk(item, key_hint)
        elif isinstance(obj, str) and obj.strip():
            if any(tok in key_hint for tok in ("key", "pass", "token", "secret")):
                s = obj.strip()
                if len(s) >= 4:
                    secrets.append(s)

    _walk(cfg or {})
    return sorted(set(secrets), key=len, reverse=True)


def sanitize_report_text(text: str, cfg: dict | None = None) -> str:
    """Вырезать пароли, API-ключи, токены и номера банковских карт перед отправкой."""
    out = str(text or "")
    if not out:
        return ""
    c = cfg if isinstance(cfg, dict) else _load_cfg()
    for sec in _collect_config_secrets(c):
        out = out.replace(sec, "[СКРЫТО]")
    out = _KV_SECRET_RE.sub(r"\1[СКРЫТО]\3", out)
    out = _SECRET_PREFIX_RE.sub("[СКРЫТО]", out)

    def _mask_card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19:
            return "[КАРТА СКРЫТА]"
        return m.group(0)

    out = _CARD_RE.sub(_mask_card, out)
    return out


def detect_transport_status(cfg: dict | None = None) -> dict:
    """Определить доступный канал отправки писем на явно настроенный адрес."""
    c = cfg if isinstance(cfg, dict) else _load_cfg()
    if not support_recipient():
        return {"ready": False, "mode": "local", "from_addr": "",
                "label": "Адрес поддержки не задан: отчёты сохраняются локально"}
    # 1. SMTP (Яндекс / Mail.ru / Gmail / custom)
    try:
        from noah.actions import email_imap as _em
        raw_em = c.get("email") or {}
        if bool(raw_em.get("enabled", True)):
            acc = _em._cfg()
            if acc.get("enabled") and acc.get("address") and acc.get("password"):
                return {
                    "ready": True,
                    "mode": "smtp",
                    "from_addr": str(acc["address"]),
                    "label": f"SMTP ({acc.get('preset', 'custom')} · {acc['address']})",
                }
    except Exception:
        pass

    # 2. Gmail OAuth2
    try:
        gm = c.get("gmail") or {}
        has_token = bool(str(gm.get("access_token") or "").strip())
        has_refresh = bool(
            str(gm.get("refresh_token") or "").strip()
            and str(gm.get("client_id") or "").strip()
            and str(gm.get("client_secret") or "").strip()
        )
        if has_token or has_refresh:
            u = str(gm.get("user_email") or "me")
            return {
                "ready": True,
                "mode": "gmail",
                "from_addr": u,
                "label": f"Gmail API ({u})",
            }
    except Exception:
        pass

    return {
        "ready": False,
        "mode": "mailto",
        "from_addr": "",
        "label": "Почтовый клиент ПК (mailto:) + локальный пакет (SMTP в Ное не настроен)",
    }


def _hardware_summary(cfg: dict) -> str:
    try:
        from noah import hardware as hw
        prof = hw.profile(force=False) or {}
        return (
            f"GPU: {prof.get('gpu_name') or 'нет'} ({prof.get('gpu_vram_gb', 0)} ГБ VRAM), "
            f"RAM: {prof.get('ram_gb', '?')} ГБ, CPU: {prof.get('cpu') or '?'}"
        )
    except Exception:
        return "не удалось прочитать профиль железа"


def _recent_errors_and_tail(max_lines: int = 80) -> tuple[list[str], str, str]:
    """Вернуть (ошибки [e]/[!] из журнала, хвост журнала, фрагмент свежего crash_*.log)."""
    err_lines: list[str] = []
    tail_txt = ""
    crash_txt = ""
    try:
        from noah import journal
        acts = journal.recent(160)
        for line in acts:
            if " [!] " in line or " [e] " in line:
                err_lines.append(line)
        tail_txt = "\n".join(acts[-max_lines:]) if acts else "(журнал пуст)"
        crashes = journal.crash_files()
        if crashes:
            latest = crashes[-1]
            raw = latest.read_text(encoding="utf-8", errors="replace")
            crash_txt = f"Файл: {latest.name}\n{raw[:3500]}"
    except Exception:
        pass
    return err_lines[-20:], tail_txt, crash_txt


def collect_diagnostic_package(
    category: str = "общий",
    summary: str = "",
    detail: str = "",
    exc: BaseException | None = None,
    *,
    include_logs: bool | None = None,
    include_hardware: bool | None = None,
    contact: str = "",
) -> str:
    """Собрать структурированный, очищенный от секретов пакет диагностики."""
    cfg = _load_cfg()
    s_cfg = support_settings(cfg)
    include_logs = s_cfg["include_logs"] if include_logs is None else include_logs
    include_hardware = s_cfg["include_hardware"] if include_hardware is None else include_hardware
    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    frozen_s = "exe (frozen)" if getattr(sys, "frozen", False) else "source (.py)"
    brains = (cfg.get("brains") or {})
    local_b = (brains.get("local") or {})
    voice_b = (cfg.get("voice") or {})

    lines: list[str] = [
        "=== ОТЧЁТ ПОДДЕРЖКИ ПО НОЙ ===",
        f"Получатель: {support_recipient()}",
        f"Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Версия Ной: {_NOAH_VERSION} ({frozen_s})",
        f"ОС: {platform.system()} {platform.release()} ({platform.machine()}) | Python {py}",
        f"Раздел / категория: {category or 'общий'}",
    ]
    eff_contact = str(contact or s_cfg.get("sender_contact") or "").strip()
    if eff_contact:
        lines.append(f"Контакт пользователя для ответа: {eff_contact}")
    if include_hardware:
        lines.append(f"Железо: {_hardware_summary(cfg)}")
    lines.append(
        f"Мозги: route={brains.get('route_mode', '?')}, "
        f"local={local_b.get('provider', '?')}/{local_b.get('model', '?')}, "
        f"cloud={bool((brains.get('cloud') or {}).get('enabled'))}"
    )
    lines.append(
        f"Голос: wake={bool(voice_b.get('wake_enabled'))}, "
        f"stt_gigaam={bool(voice_b.get('stt_gigaam'))}, "
        f"stt_dev={voice_b.get('stt_device', 'auto')}, "
        f"tts_dev={voice_b.get('tts_device', 'auto')}, "
        f"voice={voice_b.get('tts_voice', '?')}"
    )
    if summary:
        lines.extend(["", "── СУТЬ ОШИБКИ / ОБРАЩЕНИЯ ──", str(summary).strip()])
    if detail:
        lines.extend(["", "── ПОДРОБНОСТИ ──", str(detail).strip()])
    if exc is not None:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
        lines.extend(["", "── ТРЕЙСБЕК ──", tb[:4000]])

    if include_logs:
        errs, tail_txt, crash_txt = _recent_errors_and_tail(60)
        if errs:
            lines.extend(["", "── ПОСЛЕДНИЕ ОШИБКИ ИЗ ЖУРНАЛА ──", *errs])
        if crash_txt:
            lines.extend(["", "── ПОСЛЕДНИЙ CRASH-ОТЧЁТ ──", crash_txt])
        if tail_txt:
            lines.extend(["", "── ХВОСТ ЖУРНАЛА ДЕЙСТВИЙ ──", tail_txt])

    raw_report = "\n".join(lines)
    return sanitize_report_text(raw_report, cfg)


def compose_mailto_url(subject: str, body: str, to: str | None = None) -> str:
    """Сформировать безопасную ссылку mailto: (ограничение длины для браузера/почтовика)."""
    to = support_recipient() if to is None else to
    if not _SUPPORT_ADDRESS.fullmatch(to):
        return ""
    subj_s = str(subject or "Ной: обращение в поддержку").strip()[:160]
    body_s = str(body or "").strip()
    if len(body_s) > 1600:
        body_s = body_s[:1520] + "\n\n...(полный лог сохранён локально в папке support/outbox)"
    return f"mailto:{quote(to, safe='@.')}?subject={quote(subj_s)}&body={quote(body_s)}"


def _load_history() -> list[dict]:
    hp = history_path()
    if not hp.is_file():
        return []
    try:
        data = json.loads(hp.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_history(items: list[dict]) -> None:
    hp = history_path()
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text(json.dumps(items[-_MAX_HISTORY:], ensure_ascii=False, indent=2), encoding="utf-8")


def _append_history(entry: dict) -> None:
    with _LOCK:
        items = _load_history()
        items.append(entry)
        _save_history(items)


def list_history(limit: int = 60) -> list[dict]:
    with _LOCK:
        items = _load_history()
    lim = max(1, min(int(limit or 60), _MAX_HISTORY))
    return list(reversed(items[-lim:]))


def clear_history() -> None:
    with _LOCK:
        _save_history([])


def _deliver_via_configured_mail(subject: str, body: str, cfg: dict) -> tuple[bool, str, str]:
    """Попытаться отправить отчёт через настроенный в Ное SMTP или Gmail API.

    Возвращает (ok, channel, message).
    """
    tr = detect_transport_status(cfg)
    mode = tr.get("mode")
    if mode == "local":
        return False, "local_draft", tr["label"]

    if mode == "smtp":
        try:
            from noah.actions.email_imap import mail_send
            res = mail_send(to=support_recipient(), subject=subject, text=body)
            low = res.lower()
            if "письмо отправлено" in low:
                return True, "sent_smtp", res
            err_smtp = res
        except Exception as exc:
            err_smtp = f"{type(exc).__name__}: {exc}"
    else:
        err_smtp = ""

    # Запасная попытка через Gmail API если подключён
    try:
        gm = cfg.get("gmail") or {}
        if gm.get("access_token") or (gm.get("refresh_token") and gm.get("client_id")):
            from noah.actions.gmail import gmail_send_message
            res_g = gmail_send_message(to=support_recipient(), subject=subject, body=body)
            if "отправлено" in res_g.lower() or "id=" in res_g.lower():
                return True, "sent_gmail", res_g
            return False, "error", res_g
    except Exception as exc:
        if err_smtp:
            return False, "error", f"SMTP: {err_smtp}; Gmail: {type(exc).__name__}: {exc}"
        return False, "error", f"{type(exc).__name__}: {exc}"

    if err_smtp:
        return False, "error", err_smtp
    return False, "queued_outbox", "Почта внутри Ноя не настроена — пакет сохранён локально."


def send_report(
    category: str = "общий",
    subject: str = "",
    message: str = "",
    *,
    include_diag: bool = True,
    kind: str = "manual_letter",
    contact: str = "",
    exc: BaseException | None = None,
    detail: str = "",
    open_mailto_if_unconfigured: bool = False,
) -> dict:
    """Сформировать, сохранить и отправить письмо/отчёт разработчику на явно настроенный адрес."""
    cfg = _load_cfg()
    s_cfg = support_settings(cfg)
    cat = str(category or "общий").strip()
    subj = sanitize_report_text(
        str(subject or f"[Ной v{_NOAH_VERSION}] {cat}").strip(),
        cfg,
    )[:180]
    msg_clean = sanitize_report_text(str(message or "").strip(), cfg)

    if include_diag:
        full_body = collect_diagnostic_package(
            category=cat,
            summary=msg_clean or subj,
            detail=detail,
            exc=exc,
            include_logs=s_cfg["include_logs"],
            include_hardware=s_cfg["include_hardware"],
            contact=contact,
        )
    else:
        eff_contact = str(contact or s_cfg.get("sender_contact") or "").strip()
        head = [
            f"Ной v{_NOAH_VERSION} | Категория: {cat}",
            f"ОС: {platform.system()} {platform.release()}",
        ]
        if eff_contact:
            head.append(f"Контакт для ответа: {eff_contact}")
        full_body = sanitize_report_text("\n".join(head) + "\n\n" + msg_clean, cfg)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:20]
    rep_file = outbox_dir() / f"report_{stamp}.txt"
    rep_file.write_text(
        f"To: {support_recipient()}\nSubject: {subj}\n\n{full_body}\n",
        encoding="utf-8",
    )

    ok, status, info = _deliver_via_configured_mail(subj, full_body, cfg)
    mailto_url = compose_mailto_url(subj, full_body)
    if not ok and mailto_url and open_mailto_if_unconfigured and status in ("queued_outbox", "error"):
        try:
            import webbrowser
            webbrowser.open(mailto_url)
            status = "mailto_opened"
            info = (
                f"В Ное почта не настроена — открыт системный почтовый клиент для {support_recipient()}. "
                f"Полный отчёт сохранён в: {rep_file}"
            )
            ok = True
        except Exception as mexc:
            info = f"Отчёт сохранён в {rep_file}, но открыть почтовый клиент не удалось: {mexc}"

    entry = {
        "id": stamp,
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "category": cat,
        "subject": subj,
        "summary": (msg_clean or detail or subj)[:220],
        "status": status,
        "info": info[:260],
        "report_file": str(rep_file),
    }
    _append_history(entry)
    return {
        "ok": ok,
        "status": status,
        "message": info,
        "to": support_recipient(),
        "subject": subj,
        "body": full_body,
        "mailto_url": mailto_url,
        "report_file": str(rep_file),
        "entry": entry,
    }


def flush_outbox() -> dict:
    """Попытаться доотправить все отложенные отчёты из очереди на явно настроенный адрес."""
    cfg = _load_cfg()
    tr = detect_transport_status(cfg)
    recipient = support_recipient()
    if not tr.get("ready"):
        return {
            "ok": False,
            "sent": 0,
            "pending": sum(1 for it in list_history(200) if it.get("status") in ("queued_outbox", "error")),
            "message": f"Почта внутри Ноя не настроена ({tr['label']}). Укажите почту в Настройках или отправьте через mailto.",
        }
    sent_cnt = 0
    err_last = ""
    with _LOCK:
        items = _load_history()
        for it in items:
            if it.get("status") not in ("queued_outbox", "error"):
                continue
            rf = Path(str(it.get("report_file") or ""))
            if rf.is_symlink() or rf.resolve().parent != outbox_dir().resolve() or not rf.is_file():
                continue
            txt = rf.read_text(encoding="utf-8", errors="replace")
            if txt.split("\n", 1)[0] != f"To: {recipient}":
                err_last = "Адрес отчёта не совпадает с текущим получателем; сформируйте новый отчёт."
                continue
            subj = str(it.get("subject") or f"[Ной] Отчёт #{it.get('id', '')}")
            body = txt.split("\n\n", 1)[1] if "\n\n" in txt else txt
            ok, status, info = _deliver_via_configured_mail(subj, body, cfg)
            if ok:
                it["status"] = status
                it["info"] = info[:260]
                sent_cnt += 1
            else:
                err_last = info
        _save_history(items)
    pending = sum(1 for it in list_history(200) if it.get("status") in ("queued_outbox", "error"))
    msg = (
        f"Доотправлено отчётов на {support_recipient()}: {sent_cnt}."
        if sent_cnt > 0 else
        (err_last or "Неотправленных отчётов в очереди нет.")
    )
    return {"ok": sent_cnt > 0 or pending == 0, "sent": sent_cnt, "pending": pending, "message": msg}


def _should_skip_auto_error(where: str, action: str, *, force_in_test: bool = False) -> bool:
    if getattr(_LOCAL, "active", False):
        return True
    w_low = str(where or "").strip().lower()
    if w_low in ("поддержка", "support"):
        return True
    if not force_in_test and (
        os.environ.get("PYTEST_CURRENT_TEST")
        or os.environ.get("CI")
        or "pytest" in sys.modules
    ):
        return True
    s_cfg = support_settings()
    if not s_cfg["auto_send_errors"]:
        return True

    now = time.time()
    key = f"{w_low}:{str(action or '').strip().lower()[:80]}"
    with _LOCK:
        last = _RECENT_ERRORS.get(key, 0.0)
        if now - last < _DEDUP_WINDOW_S:
            return True
        _HOUR_TIMESTAMPS[:] = [t for t in _HOUR_TIMESTAMPS if now - t < 3600.0]
        if len(_HOUR_TIMESTAMPS) >= _MAX_AUTO_PER_HOUR:
            return True
        _RECENT_ERRORS[key] = now
        _HOUR_TIMESTAMPS.append(now)
    return False


def report_runtime_error(
    where: str,
    action: str,
    detail: str = "",
    *,
    exc: BaseException | None = None,
    is_crash: bool = False,
    force_in_test: bool = False,
    sync: bool = False,
) -> bool:
    """Зафиксировать системный/раздельный/голосовой сбой и отправить его на явно настроенный адрес.

    Безопасно для вызова из любого потока/подсистемы (включая journal.error):
    имеет защиту от рекурсии, дедупликацию и лимит частоты.
    """
    if _should_skip_auto_error(where, action, force_in_test=force_in_test):
        return False

    cat = "нативный сбой" if is_crash else (str(where or "система").strip() or "система")
    subj = f"[Ной v{_NOAH_VERSION}][{'КРАШ' if is_crash else 'ОШИБКА'}][{cat}] {str(action or '')[:90]}"
    kind = "crash" if is_crash else "auto_error"

    def _run() -> None:
        _LOCAL.active = True
        try:
            send_report(
                category=cat,
                subject=subj,
                message=str(action or ""),
                detail=str(detail or ""),
                include_diag=True,
                kind=kind,
                exc=exc,
                open_mailto_if_unconfigured=False,
            )
        except Exception:
            pass
        finally:
            _LOCAL.active = False

    if sync:
        _run()
    else:
        threading.Thread(target=_run, daemon=True, name="noah-support-report").start()
    return True


# Регистрация хука в журнале (разрыв импортного цикла journal <-> support).
# Регистрируем сам модуль: журнал вызывает support.report_runtime_error через
# атрибут модуля, поэтому monkeypatch в тестах подхватывается.
import sys as _sys  # noqa: E402

from noah import journal as _journal_mod  # noqa: E402

_journal_mod._SUPPORT_HOOK = _sys.modules[__name__]
