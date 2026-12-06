"""Стандартный IMAP/SMTP-адаптер почты Ной (Яндекс.Почта, Mail.ru и свой IMAP/SMTP).

Дополняет Gmail API (OAuth2), не заменяя его и не удаляя прежние ключи.
Работает на стандартной библиотеке Python (`imaplib`, `smtplib`, `email`) без
лишних зависимостей.

Для Яндекс.Почты:
  • включите «Сборщик почты с программы (IMAP)» в настройках Яндекс.Почты;
  • создайте пароль приложения в Яндекс ID (https://id.yandex.ru/security/app-passwords);
  • укажите адрес (`you@yandex.ru`) и пароль приложения в `config.json → email`.

Хосты `imap.yandex.ru`, `smtp.yandex.ru`, `imap.mail.ru`, `smtp.mail.ru`
разрешены в whitelist Надзирателя (`noah/supervisor.py`).
"""
from __future__ import annotations

import email
from email.header import decode_header
from email.message import EmailMessage
from email.utils import parseaddr
import imaplib
import re
import smtplib

from noah.actions import Action, register

MAIL_PRESETS: dict[str, dict] = {
    "yandex": {
        "title": "Яндекс.Почта",
        "imap_host": "imap.yandex.ru",
        "imap_port": 993,
        "smtp_host": "smtp.yandex.ru",
        "smtp_port": 465,
        "use_ssl": True,
    },
    "mailru": {
        "title": "Mail.ru",
        "imap_host": "imap.mail.ru",
        "imap_port": 993,
        "smtp_host": "smtp.mail.ru",
        "smtp_port": 465,
        "use_ssl": True,
    },
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    raw = _load_cfg() or {}
    sec = raw.get("email") or raw.get("yandex_mail") or {}
    preset_name = str(sec.get("preset") or "yandex").strip().lower()
    preset = MAIL_PRESETS.get(preset_name, MAIL_PRESETS["yandex"])
    return {
        "enabled": bool(sec.get("enabled", True)),
        "preset": preset_name,
        "address": str(sec.get("address") or sec.get("user") or "").strip(),
        "password": str(sec.get("password") or sec.get("app_password") or "").strip(),
        "imap_host": str(sec.get("imap_host") or preset["imap_host"]).strip(),
        "imap_port": int(sec.get("imap_port") or preset["imap_port"]),
        "smtp_host": str(sec.get("smtp_host") or preset["smtp_host"]).strip(),
        "smtp_port": int(sec.get("smtp_port") or preset["smtp_port"]),
        "use_ssl": bool(sec.get("use_ssl", preset["use_ssl"])),
        "timeout": max(5, min(60, int(sec.get("timeout") or 15))),
    }


def _dlp_guard_text(text: str) -> str | None:
    try:
        from noah.supervisor import inspect_outgoing_text
        allowed, why = inspect_outgoing_text(str(text or ""))
        if not allowed:
            return why
    except Exception:
        pass
    return None


def _decode_mime(raw: str | None) -> str:
    if not raw:
        return ""
    parts: list[str] = []
    try:
        for chunk, enc in decode_header(str(raw)):
            if isinstance(chunk, bytes):
                parts.append(chunk.decode(enc or "utf-8", errors="replace"))
            else:
                parts.append(str(chunk))
        return "".join(parts).strip()
    except Exception:
        return str(raw)


def _extract_body(msg: email.message.Message, max_chars: int = 4000) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            ctype = str(part.get_content_type() or "").lower()
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            txt = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                plain_parts.append(txt)
            elif ctype == "text/html":
                html_parts.append(txt)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            txt = payload.decode(charset, errors="replace")
            if str(msg.get_content_type() or "").lower() == "text/html":
                html_parts.append(txt)
            else:
                plain_parts.append(txt)
    body = "\n".join(plain_parts).strip()
    if not body and html_parts:
        raw_html = "\n".join(html_parts)
        body = _HTML_TAG_RE.sub(" ", raw_html)
        body = re.sub(r"\s+", " ", body).strip()
    if not body:
        return "(текст письма пуст или содержит только вложения)"
    return body[:max_chars] + (" …(обрезано)" if len(body) > max_chars else "")


def _not_configured_msg(cfg: dict) -> str:
    return (
        f"Почта ({cfg['imap_host']}): не заданы email.address и пароль приложения "
        "email.password в config.json. Для Яндекс.Почты создайте пароль приложения "
        "в Яндекс ID (https://id.yandex.ru/security/app-passwords) и включите IMAP "
        "в настройках почтового ящика."
    )


def _imap_connect(cfg: dict) -> imaplib.IMAP4:
    from noah.supervisor import guard_outbound_url, WhitelistBlockedError
    wl_ok, wl_msg = guard_outbound_url(cfg["imap_host"], service=cfg["imap_host"])
    if not wl_ok:
        raise WhitelistBlockedError(host=cfg["imap_host"], service=cfg["imap_host"], reason=wl_msg)
    if cfg["use_ssl"]:
        conn: imaplib.IMAP4 = imaplib.IMAP4_SSL(cfg["imap_host"], cfg["imap_port"], timeout=cfg["timeout"])
    else:
        conn = imaplib.IMAP4(cfg["imap_host"], cfg["imap_port"], timeout=cfg["timeout"])
    conn.login(cfg["address"], cfg["password"])
    return conn


def mail_status() -> str:
    """Проверить настройки и подключение к почтовому ящику по IMAP (safe)."""
    cfg = _cfg()
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в Настройках."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)
    conn = None
    try:
        conn = _imap_connect(cfg)
        typ, data = conn.select("INBOX", readonly=True)
        total = data[0].decode("ascii", errors="ignore") if (typ == "OK" and data and data[0]) else "?"
        return (
            f"Почта ({cfg['preset']}): подключение OK ({cfg['address']} → "
            f"{cfg['imap_host']}:{cfg['imap_port']}), писем во Входящих: {total}."
        )
    except Exception as exc:
        return f"Почта ({cfg['imap_host']}): ошибка подключения — {type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def mail_list(max_results: int = 10, folder: str = "INBOX", unread_only: bool = False) -> str:
    """Список последних писем из папки по IMAP (safe)."""
    cfg = _cfg()
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в Настройках."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)
    limit = max(1, min(int(max_results or 10), 50))
    fld = str(folder or "INBOX").strip() or "INBOX"
    criteria = "UNSEEN" if unread_only else "ALL"
    conn = None
    try:
        conn = _imap_connect(cfg)
        typ, _ = conn.select(fld, readonly=True)
        if typ != "OK":
            return f"Почта: не удалось открыть папку «{fld}»."
        typ, data = conn.search(None, criteria)
        if typ != "OK" or not data or not data[0]:
            return f"Почта ({fld}): писем не найдено."
        ids = data[0].split()[-limit:]
        rows: list[str] = []
        for msg_id in reversed(ids):
            st, msg_data = conn.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            hdr = email.message_from_bytes(msg_data[0][1])
            subj = _decode_mime(hdr.get("Subject")) or "(без темы)"
            frm = _decode_mime(hdr.get("From"))
            date_s = str(hdr.get("Date") or "")[:32]
            sid = msg_id.decode("ascii", errors="ignore")
            rows.append(f"• id={sid} | От: {frm[:60]} | Тема: {subj[:90]} ({date_s})")
        if not rows:
            return f"Почта ({fld}): не удалось прочитать заголовки."
        return f"Почта ({cfg['address']} · {fld}, показано {len(rows)}):\n" + "\n".join(rows)
    except Exception as exc:
        return f"Почта: ошибка чтения списка — {type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def mail_read(msg_id: str, folder: str = "INBOX") -> str:
    """Прочитать текст конкретного письма по id (safe)."""
    cfg = _cfg()
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в настройках (включите в разделе Почта)."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)
    mid = str(msg_id or "").strip()
    if not mid or not re.fullmatch(r"\d+", mid):
        return "Почта: укажите числовой id письма (см. action='list')."
    fld = str(folder or "INBOX").strip() or "INBOX"
    conn = None
    try:
        conn = _imap_connect(cfg)
        typ, _ = conn.select(fld, readonly=True)
        if typ != "OK":
            return f"Почта: не удалось открыть папку «{fld}»."
        st, msg_data = conn.fetch(mid.encode("ascii"), "(RFC822)")
        if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
            return f"Почта: письмо id={mid} не найдено."
        msg = email.message_from_bytes(msg_data[0][1])
        subj = _decode_mime(msg.get("Subject")) or "(без темы)"
        frm = _decode_mime(msg.get("From"))
        date_s = str(msg.get("Date") or "")[:40]
        body = _extract_body(msg)
        return f"От: {frm}\nДата: {date_s}\nТема: {subj}\n\n{body}"
    except Exception as exc:
        return f"Почта: ошибка чтения письма {mid} — {type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def mail_send(to: str, subject: str, text: str) -> str:
    """Отправить письмо по SMTP (confirm — внешняя коммуникация, DLP-контроль)."""
    cfg = _cfg()
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в Настройках."
    to_addr = parseaddr(str(to or "").strip())[1] or str(to or "").strip()
    subj = str(subject or "").strip()
    body = str(text or "").strip()
    if not (to_addr and "@" in to_addr and body):
        return "Почта: укажите корректный адрес получателя ('to') и текст ('text')."
    reason = _dlp_guard_text(f"{subj}\n{body}")
    if reason:
        return f"Почта: отправка ЗАБЛОКИРОВАНА Надзирателем — {reason}."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)

    from noah.supervisor import guard_outbound_url, find_whitelist_block_in_exception
    wl_ok, wl_msg = guard_outbound_url(cfg["smtp_host"], service=cfg["smtp_host"])
    if not wl_ok:
        return wl_msg

    msg = EmailMessage()
    msg["From"] = cfg["address"]
    msg["To"] = to_addr
    msg["Subject"] = subj or "(без темы)"
    msg.set_content(body)

    try:
        if cfg["use_ssl"] and int(cfg["smtp_port"]) == 465:
            with smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], timeout=cfg["timeout"]) as srv:
                srv.login(cfg["address"], cfg["password"])
                srv.send_message(msg)
        else:
            with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=cfg["timeout"]) as srv:
                srv.ehlo()
                srv.starttls()
                srv.login(cfg["address"], cfg["password"])
                srv.send_message(msg)
        return f"Почта ({cfg['preset']}): письмо отправлено на {to_addr} (тема: {msg['Subject']})."
    except Exception as exc:
        blk = find_whitelist_block_in_exception(exc)
        if blk is not None:
            return str(blk)
        return f"Почта: ошибка отправки SMTP — {type(exc).__name__}: {exc}"


def mail(action: str = "status", to: str = "", subject: str = "", text: str = "",
         msg_id: str = "", folder: str = "INBOX", max_results: int = 10,
         unread_only: bool = False) -> str:
    """Единый фасад стандартной почты (IMAP/SMTP, Яндекс.Почта и др.).

    Под-действия: status, list, read, send.
    """
    a = str(action or "status").strip().lower()
    if a == "status":
        return mail_status()
    if a == "list":
        return mail_list(max_results=max_results or 10, folder=folder, unread_only=bool(unread_only))
    if a == "read":
        return mail_read(msg_id=msg_id, folder=folder)
    if a == "send":
        return mail_send(to=to, subject=subject, text=text)
    return f"mail: неизвестное под-действие «{a}». Доступны: status, list, read, send."


def _mail_risk(args: dict) -> str:
    return "confirm" if str((args or {}).get("action", "")).strip().lower() == "send" else "safe"


register(Action(
    name="mail",
    description="Стандартная почта по IMAP/SMTP (пресет Яндекс.Почта, Mail.ru, любой IMAP/SMTP): "
                "статус, чтение и отправка писем. Под-действия: status, list, read, send.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status / list / read / send.", "default": "status"},
            "to": {"type": "string", "description": "Адрес получателя (для send)."},
            "subject": {"type": "string", "description": "Тема письма (для send)."},
            "text": {"type": "string", "description": "Текст письма (для send)."},
            "msg_id": {"type": "string", "description": "ID письма (для read)."},
            "folder": {"type": "string", "description": "Папка IMAP (по умолчанию INBOX)."},
            "max_results": {"type": "integer", "description": "Сколько писем показать (для list)."},
            "unread_only": {"type": "boolean", "description": "Только непрочитанные (для list)."},
        },
        "required": [],
    },
    risk=_mail_risk,
    func=mail,
    details_fn=lambda a: [
        f"Под-действие: {a.get('action', 'status')}",
        f"Кому: {a.get('to', '')}",
        f"Тема: {a.get('subject', '')}",
    ],
))
