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

import base64
import email
from email.header import decode_header
from email.message import EmailMessage
import hashlib
import imaplib
import json
import re
import smtplib
import ssl

from noah.actions.registry import Action, register, runtime_authorized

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
    "gmail": {
        "title": "Gmail",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465,
        "use_ssl": True,
    },
}

_MAX_PREVIEW_MESSAGE_BYTES = 2 * 1024 * 1024
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _normalize_account(sec: dict, *, fallback_enabled: bool = True) -> dict:
    preset_name = str(sec.get("preset") or "yandex").strip().lower()
    preset = MAIL_PRESETS.get(preset_name, MAIL_PRESETS["yandex"])
    addr = str(sec.get("address") or sec.get("user") or "").strip()
    invalid = []

    def integer(field: str, default: int, *, port: bool = False) -> int:
        raw = sec.get(field)
        if raw is None or raw == "":
            return default
        try:
            if not isinstance(raw, (int, str)) or isinstance(raw, bool):
                raise ValueError
            value = int(raw)
            if port and not 1 <= value <= 65535:
                raise ValueError
            return value
        except ValueError:
            invalid.append(field)
            return default

    imap_port = integer("imap_port", preset["imap_port"], port=True)
    smtp_port = integer("smtp_port", preset["smtp_port"], port=True)
    timeout = max(5, min(60, integer("timeout", 15)))
    return {
        "id": str(sec.get("id") or addr or preset_name).strip(),
        "label": str(sec.get("label") or addr or preset["title"]).strip(),
        "enabled": bool(sec.get("enabled", fallback_enabled)),
        "preset": preset_name,
        "address": addr,
        "password": str(sec.get("password") or sec.get("app_password") or "").strip(),
        "imap_host": str(sec.get("imap_host") or preset["imap_host"]).strip(),
        "imap_port": imap_port,
        "smtp_host": str(sec.get("smtp_host") or preset["smtp_host"]).strip(),
        "smtp_port": smtp_port,
        "smtp_tls_mode": str(sec.get("smtp_tls_mode") or "auto").strip().lower(),
        "use_ssl": bool(sec.get("use_ssl", preset["use_ssl"])),
        "timeout": timeout,
        **({"invalid_fields": tuple(invalid)} if invalid else {}),
    }


def list_accounts() -> list[dict]:
    """Вернуть все настроенные почтовые аккаунты (включая legacy single email)."""
    from noah.config import load as _load_cfg
    raw = _load_cfg() or {}
    sec = raw.get("email") or raw.get("yandex_mail") or {}
    return _accounts_from_section(sec)


def _accounts_from_section(sec: dict) -> list[dict]:
    accounts_raw = sec.get("accounts")
    global_enabled = bool(sec.get("enabled", True))
    out: list[dict] = []
    if isinstance(accounts_raw, list) and accounts_raw:
        for item in accounts_raw:
            if isinstance(item, dict):
                out.append(_normalize_account(item, fallback_enabled=global_enabled))
    primary = _normalize_account(sec, fallback_enabled=global_enabled)
    if not out and (primary["address"] or primary["password"] or primary["preset"]):
        out.append(primary)
    return out


def _account_settings_error(cfg: dict, protocol: str = "") -> str:
    fields = [field for field in cfg.get("invalid_fields", ())
              if not protocol or field == "timeout" or field.startswith(f"{protocol}_")]
    return f"Почта: исправьте настройки ящика ({', '.join(fields)})." if fields else ""


def _cfg(account: str = "", *, protocol: str = "") -> dict:
    from noah.config import load as _load_cfg
    raw = _load_cfg() or {}
    sec = raw.get("email") or raw.get("yandex_mail") or {}
    global_enabled = bool(sec.get("enabled", True))
    accounts = _accounts_from_section(sec)
    wanted = str(account or sec.get("active_account") or "").strip().lower()
    def selected_config(selected: dict) -> dict:
        cfg = {**selected, "enabled": global_enabled and selected["enabled"]}
        error = _account_settings_error(cfg, protocol)
        if error:
            cfg["error"] = error
        return cfg

    if wanted:
        # Account IDs identify a mailbox even when two servers share a login.
        for fields in (("id",), ("address",), ("label", "preset")):
            matches = [acc for acc in accounts if any(
                wanted == str(acc.get(field) or "").lower() for field in fields
            )]
            if len(matches) == 1:
                return selected_config(matches[0])
            if len(matches) > 1:
                return {"error": "Почта: неоднозначный аккаунт. Укажите точный email или id из списка аккаунтов."}
        return {"error": "Почта: указанный аккаунт не найден. Проверьте список аккаунтов."}
    if accounts:
        # In a multi-account setup the top-level fields are a legacy mirror,
        # not another mailbox. Prefer the matching real account when possible.
        legacy_address = str(sec.get("address") or "").strip().lower()
        matches = [item for item in accounts if legacy_address and item["address"].lower() == legacy_address]
        if len(matches) > 1:
            return {"error": "Почта: неоднозначный аккаунт. Укажите точный email или id из списка аккаунтов."}
        selected = matches[0] if matches else accounts[0]
        return selected_config(selected)
    return selected_config(_normalize_account(sec, fallback_enabled=global_enabled))


def _dlp_guard_text(text: str) -> str | None:
    from noah.trusted_service_http import outbound_text_block_reason
    return outbound_text_block_reason(text)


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
    def collect(part: email.message.Message) -> None:
        ctype = part.get_content_type()
        if part.get_content_disposition() == "attachment" or part.get_filename() or ctype.startswith("message/"):
            return
        if part.is_multipart():
            for child in part.get_payload():
                collect(child)
            return
        if ctype not in ("text/plain", "text/html"):
            return
        payload = part.get_payload(decode=True)
        if not payload:
            return
        try:
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")
        (plain_parts if ctype == "text/plain" else html_parts).append(text)

    collect(msg)
    body = "\n".join(plain_parts).strip()
    if not body and html_parts:
        raw_html = "\n".join(html_parts)
        body = _HTML_TAG_RE.sub(" ", raw_html)
        body = re.sub(r"\s+", " ", body).strip()
    if not body:
        return "(текст письма пуст или содержит только вложения)"
    return body[:max_chars] + (" …(обрезано)" if len(body) > max_chars else "")


def _not_configured_msg(cfg: dict) -> str:
    preset = str(cfg.get("preset") or "").lower()
    if preset == "gmail":
        hint = (
            "Для Gmail создайте Пароль приложения (App Password) в аккаунте Google "
            "(myaccount.google.com/apppasswords) при включённой 2FA и включите IMAP."
        )
    elif preset == "mailru":
        hint = "Для Mail.ru создайте пароль для внешнего приложения в Безопасности аккаунта."
    else:
        hint = (
            "Для Яндекс.Почты создайте пароль приложения в Яндекс ID "
            "(https://id.yandex.ru/security/app-passwords) и включите IMAP в настройках ящика."
        )
    return (
        f"Почта ({cfg['imap_host']}): не заданы email.address и пароль приложения "
        f"email.password в config.json. {hint}"
    )


def _imap_connect(cfg: dict) -> imaplib.IMAP4:
    from noah.supervisor import guard_outbound_url, WhitelistBlockedError
    wl_ok, wl_msg = guard_outbound_url(cfg["imap_host"], service=cfg["imap_host"])
    if not wl_ok:
        raise WhitelistBlockedError(host=cfg["imap_host"], service=cfg["imap_host"], reason=wl_msg)
    tls = ssl.create_default_context()
    if cfg["use_ssl"]:
        conn: imaplib.IMAP4 = imaplib.IMAP4_SSL(
            cfg["imap_host"], cfg["imap_port"], ssl_context=tls, timeout=cfg["timeout"],
        )
    else:
        conn = imaplib.IMAP4(cfg["imap_host"], cfg["imap_port"], timeout=cfg["timeout"])
    try:
        if not cfg["use_ssl"]:
            conn.starttls(ssl_context=tls)
        conn.login(cfg["address"], cfg["password"])
    except Exception:
        try:
            conn.shutdown()
        except Exception:
            pass
        raise
    return conn


def mail_accounts() -> str:
    """Показать список подключённых почтовых ящиков (safe)."""
    accounts = list_accounts()
    if not accounts:
        return "Почта: ни одного аккаунта пока не настроено."
    lines = [f"Почтовые аккаунты ({len(accounts)}):"]
    for idx, acc in enumerate(accounts, 1):
        error = _account_settings_error(acc)
        st = "вкл" if acc.get("enabled", True) else "выкл"
        lines.append(
            f"  {idx}. [{acc.get('preset', 'custom')}] {acc.get('address') or '(без адреса)'} "
            f"({acc.get('imap_host')}:{acc.get('imap_port')}, {st}; id: {acc.get('id')})"
            + (f" — {error}" if error else "")
        )
    return "\n".join(lines)


def mail_status(account: str = "") -> str:
    """Проверить настройки и подключение к почтовому ящику по IMAP (safe)."""
    cfg = _cfg(account, protocol="imap")
    if cfg.get("error"):
        return cfg["error"]
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в Настройках."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)
    conn = None
    try:
        conn = _imap_connect(cfg)
        typ, data = conn.select("INBOX", readonly=True)
        if typ != "OK":
            return "Почта: вход выполнен, но не удалось открыть папку «INBOX»."
        total = data[0].decode("ascii", errors="ignore") if data and data[0] else "?"
        return (
            f"Почта ({cfg['preset']}): подключение OK ({cfg['address']} → "
            f"{cfg['imap_host']}:{cfg['imap_port']}), писем во Входящих: {total}."
        )
    except Exception as exc:
        return f"Почта ({cfg['imap_host']}): ошибка подключения — {type(exc).__name__}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def _uid_number(raw: object) -> str | None:
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", errors="replace")
    if isinstance(raw, str) and re.fullmatch(r"[1-9][0-9]{0,9}", raw) and int(raw) <= 4294967295:
        return raw
    return None


def _uid_validity(conn: imaplib.IMAP4) -> str | None:
    _, values = conn.response("UIDVALIDITY")
    return _uid_number(values[0]) if values else None


def _mailbox_arg(folder: str) -> str:
    """Encode and quote an IMAP mailbox name (modified UTF-7, RFC 3501)."""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in folder):
        raise ValueError("invalid IMAP folder")
    if folder.upper() == "INBOX":
        return "INBOX"
    parts: list[str] = []
    non_ascii: list[str] = []

    def flush() -> None:
        if non_ascii:
            data = "".join(non_ascii).encode("utf-16-be")
            parts.append("&" + base64.b64encode(data).decode("ascii").rstrip("=").replace("/", ",") + "-")
            non_ascii.clear()

    for char in folder:
        if ord(char) > 127:
            non_ascii.append(char)
            continue
        flush()
        parts.append("&-" if char == "&" else char)
    flush()
    encoded = "".join(parts).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{encoded}"'


def _mailbox_scope(cfg: dict, folder: str) -> str:
    """Fingerprint the mailbox location, not its credentials or permissions."""
    fields = (str(cfg.get("imap_host", "")).lower(), cfg.get("imap_port"),
              cfg.get("address"), "INBOX" if folder.upper() == "INBOX" else folder)
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode("ascii")).hexdigest()[:24]


def _fetch_literals(data, wanted: set[str]) -> dict[str, bytes]:
    """Associate response literals with UIDs, not sequence numbers or order."""
    found: dict[str, bytes] = {}
    for index, item in enumerate(data or []):
        if not isinstance(item, tuple) or len(item) != 2:
            continue
        metadata, payload = item
        if not isinstance(metadata, bytes) or not isinstance(payload, bytes):
            continue
        # imaplib exposes attributes after the literal as a separate bytes item.
        tail = data[index + 1] if index + 1 < len(data) else None
        if isinstance(tail, bytes):
            metadata += b" " + tail
        match = re.search(rb"(?:^|[ (])UID ([0-9]+)(?=[ )]|$)", metadata, re.I)
        uid = _uid_number(match[1]) if match else None
        if uid in wanted:
            found.setdefault(uid, payload)
    return found


def mail_list(max_results: int = 10, folder: str = "INBOX", unread_only: bool = False,
              account: str = "") -> str:
    """Список последних писем из папки по IMAP (safe)."""
    cfg = _cfg(account, protocol="imap")
    if cfg.get("error"):
        return cfg["error"]
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в Настройках."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)
    try:
        limit = max(1, min(int(max_results or 10), 50))
    except (TypeError, ValueError, OverflowError):
        return "Почта: укажите целое число писем для списка."
    fld = str(folder or "INBOX")
    criteria = "UNSEEN" if unread_only else "ALL"
    try:
        mailbox = _mailbox_arg(fld)
    except (ValueError, UnicodeError):
        return "Почта: недопустимое имя папки IMAP."
    conn = None
    try:
        conn = _imap_connect(cfg)
        typ, _ = conn.select(mailbox, readonly=True)
        if typ != "OK":
            return f"Почта: не удалось открыть папку «{fld}»."
        validity = _uid_validity(conn)
        if validity is None:
            return "Почта: сервер не сообщил UIDVALIDITY; нельзя надёжно определить идентификаторы писем."
        typ, data = conn.uid("SEARCH", None, criteria)
        if typ != "OK":
            return f"Почта ({fld}): сервер не выполнил поиск писем."
        if not data or not data[0]:
            return f"Почта ({fld}): писем не найдено."
        ids = sorted({uid for item in data[0].split() if (uid := _uid_number(item))},
                     key=int, reverse=True)[:limit]
        rows: list[str] = []
        scope = _mailbox_scope(cfg, fld)
        if ids:
            st, msg_data = conn.uid("FETCH", ",".join(ids), "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            headers = _fetch_literals(msg_data, set(ids)) if st == "OK" else {}
        else:
            headers = {}
        for uid in ids:
            if uid not in headers:
                continue
            hdr = email.message_from_bytes(headers[uid])
            subj = _decode_mime(hdr.get("Subject")) or "(без темы)"
            frm = _decode_mime(hdr.get("From"))
            date_s = str(hdr.get("Date") or "")[:32]
            sid = f"{scope}:{validity}:{uid}"
            rows.append(f"• id={sid} | От: {frm[:60]} | Тема: {subj[:90]} ({date_s})")
        if not rows:
            return f"Почта ({fld}): не удалось прочитать заголовки."
        return f"Почта ({cfg['address']} · {fld}, показано {len(rows)}):\n" + "\n".join(rows)
    except Exception as exc:
        return f"Почта: ошибка чтения списка — {type(exc).__name__}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def mail_read(msg_id: str, folder: str = "INBOX", account: str = "") -> str:
    """Прочитать текст конкретного письма по id (safe)."""
    cfg = _cfg(account, protocol="imap")
    if cfg.get("error"):
        return cfg["error"]
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в настройках (включите в разделе Почта)."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)
    mid = str(msg_id or "").strip()
    fields = mid.split(":", 2)
    if (len(fields) != 3 or not re.fullmatch(r"[0-9a-f]{24}", fields[0])
            or not _uid_number(fields[1]) or not _uid_number(fields[2])):
        return "Почта: скопируйте полный id письма из нового списка."
    scope, validity, uid = fields
    fld = str(folder or "INBOX")
    if scope != _mailbox_scope(cfg, fld):
        return "Почта: id относится к другому ящику или папке; обновите список писем."
    try:
        mailbox = _mailbox_arg(fld)
    except (ValueError, UnicodeError):
        return "Почта: недопустимое имя папки IMAP."
    conn = None
    try:
        conn = _imap_connect(cfg)
        typ, _ = conn.select(mailbox, readonly=True)
        if typ != "OK":
            return f"Почта: не удалось открыть папку «{fld}»."
        if _uid_validity(conn) != validity:
            return "Почта: папка изменилась или выбрана другая папка; обновите список писем."
        # One extra byte tells us whether the complete message fit. Never
        # parse an incomplete MIME message as if it were the full body.
        fetch = f"(UID BODY.PEEK[]<0.{_MAX_PREVIEW_MESSAGE_BYTES + 1}>)"
        st, msg_data = conn.uid("FETCH", uid, fetch)
        messages = _fetch_literals(msg_data, {uid}) if st == "OK" else {}
        if uid not in messages:
            return f"Почта: письмо id={mid} не найдено."
        raw = messages[uid]
        if len(raw) > _MAX_PREVIEW_MESSAGE_BYTES:
            return "Почта: письмо больше 2 МиБ; откройте его в почтовом клиенте."
        msg = email.message_from_bytes(raw)
        subj = _decode_mime(msg.get("Subject")) or "(без темы)"
        frm = _decode_mime(msg.get("From"))
        date_s = str(msg.get("Date") or "")[:40]
        body = _extract_body(msg)
        return f"От: {frm}\nДата: {date_s}\nТема: {subj}\n\n{body}"
    except Exception as exc:
        return f"Почта: ошибка чтения письма {mid} — {type(exc).__name__}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def _single_mailbox(value: str) -> str | None:
    if not value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return None
    try:
        message = EmailMessage()
        message["To"] = value
        header = message["To"]
        if header.defects or len(header.addresses) != 1 or any(g.display_name is not None for g in header.groups):
            return None
        mailbox = header.addresses[0]
        return mailbox.addr_spec if mailbox.username and mailbox.domain else None
    except (ValueError, IndexError):
        return None


def mail_send(to: str, subject: str, text: str, account: str = "") -> str:
    """Отправить письмо по SMTP (confirm — внешняя коммуникация, DLP-контроль)."""
    cfg = _cfg(account, protocol="smtp")
    if cfg.get("error"):
        return cfg["error"]
    if not cfg["enabled"]:
        return "Почта (IMAP/SMTP) выключена в Настройках."
    smtp_mode = cfg.get("smtp_tls_mode", "auto")
    if smtp_mode not in {"auto", "implicit", "starttls"}:
        return "Почта: недопустимый режим TLS для SMTP."
    recipient = str(to or "")
    subj = str(subject or "")
    if any(ch in field for field in (recipient, subj) for ch in "\r\n\x00"):
        return "Почта: недопустимый символ в получателе или теме."
    to_addr = _single_mailbox(recipient)
    subj = subj.strip()
    body = str(text or "").strip()
    if not (to_addr and body):
        return "Почта: укажите корректный адрес получателя ('to') и текст ('text')."
    reason = _dlp_guard_text(f"{to_addr}\n{subj}\n{body}")
    if reason:
        return f"Почта: отправка ЗАБЛОКИРОВАНА Надзирателем — {reason}."
    if not (cfg["address"] and cfg["password"]):
        return _not_configured_msg(cfg)

    from_addr = _single_mailbox(cfg["address"])
    if not from_addr:
        return "Почта: исправьте адрес отправителя в настройках ящика."

    from noah.supervisor import guard_outbound_url, find_whitelist_block_in_exception
    wl_ok, wl_msg = guard_outbound_url(cfg["smtp_host"], service=cfg["smtp_host"], exact_only=True)
    if not wl_ok:
        return wl_msg

    accepted = False
    submission_error = None
    try:
        msg = EmailMessage()
        msg["From"] = from_addr
        msg["To"] = to_addr
        msg["Subject"] = subj or "(без темы)"
        msg.set_content(body)
        tls = ssl.create_default_context()
        implicit_tls = smtp_mode == "implicit" or (smtp_mode == "auto" and cfg["smtp_port"] == 465)
        options = {"timeout": cfg["timeout"]}
        if implicit_tls:
            client = smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], context=tls, **options)
        else:
            client = smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], **options)
        with client as srv:
            try:
                if not implicit_tls:
                    srv.ehlo()
                    srv.starttls(context=tls)
                srv.login(cfg["address"], cfg["password"])
                srv.send_message(msg)
                accepted = True
            except Exception as exc:
                submission_error = exc
                raise
    except Exception as exc:
        if not accepted:
            exc = submission_error if submission_error is not None else exc
            # A recent block from another operation can mask the actual error.
            blk = find_whitelist_block_in_exception(exc, recent_fallback=False)
            if blk is not None:
                return str(blk)
            return f"Почта: ошибка отправки SMTP — {type(exc).__name__}"
        # DATA was accepted. A failed QUIT must not invite a duplicate retry.
    return f"Почта ({cfg['preset']} · {cfg['address']}): письмо отправлено на {to_addr} (тема: {msg['Subject']}); SMTP-сервер принял письмо, доставка не подтверждена."


def mail(action: str = "status", to: str = "", subject: str = "", text: str = "",
         msg_id: str = "", folder: str = "INBOX", max_results: int = 10,
         unread_only: bool = False, account: str = "") -> str:
    """Единый фасад стандартной почты (IMAP/SMTP: Яндекс.Почта, Mail.ru, Gmail и др.).

    Под-действия: status, accounts, list, read, send.
    """
    a = str(action or "status").strip().lower()
    if a == "send" and not runtime_authorized("mail"):
        return "Отправка не выполнена: требуется отдельное подтверждение пользователя."
    if a == "accounts":
        return mail_accounts()
    if a == "status":
        return mail_status(account=account)
    if a == "list":
        return mail_list(max_results=max_results or 10, folder=folder,
                         unread_only=bool(unread_only), account=account)
    if a == "read":
        return mail_read(msg_id=msg_id, folder=folder, account=account)
    if a == "send":
        return mail_send(to=to, subject=subject, text=text, account=account)
    return f"mail: неизвестное под-действие «{a}». Доступны: status, accounts, list, read, send."


def _mail_risk(args: dict) -> str:
    return "confirm" if str((args or {}).get("action", "")).strip().lower() == "send" else "safe"


register(Action(
    name="mail",
    description="Почта по IMAP/SMTP (пресеты Яндекс.Почта, Mail.ru, Gmail, любой IMAP/SMTP, "
                "несколько аккаунтов): статус, список ящиков, чтение и отправка писем. "
                "Под-действия: status, accounts, list, read, send.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status / accounts / list / read / send.", "default": "status"},
            "account": {"type": "string", "description": "Email, метка или id нужного почтового ящика (если их несколько)."},
            "to": {"type": "string", "description": "Адрес получателя (для send)."},
            "subject": {"type": "string", "description": "Тема письма (для send)."},
            "text": {"type": "string", "description": "Текст письма (для send)."},
            "msg_id": {"type": "string", "description": "Полный id из list; используйте тот же аккаунт и папку."},
            "folder": {"type": "string", "description": "Папка IMAP (по умолчанию INBOX)."},
            "max_results": {"type": "integer", "description": "Сколько писем показать (для list)."},
            "unread_only": {"type": "boolean", "description": "Только непрочитанные (для list)."},
        },
        "required": [],
    },
    risk=_mail_risk,
    risk_policy=lambda args, _cfg: _mail_risk(args),
    policy_locked=True,
    enforce_authorization=True,
    rememberable=False,
    func=mail,
    details_fn=lambda a: [
        f"Под-действие: {a.get('action', 'status')}",
        f"Аккаунт: {a.get('account', '(активный)')}",
        f"Кому: {a.get('to', '')}",
        f"Тема: {a.get('subject', '')}",
    ],
))
