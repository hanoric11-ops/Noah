"""Мультипользовательский мессенджер-шлюз и A2A-протокол Ноя (Этапы 2 и 5).

Объединяет две задачи дорожной карты (`ИНТЕГРАЦИЯ_И_РАЗВИТИЕ.md`):
  1. **Единый шлюз входящих каналов** (Telegram / Discord / OpenClaw-адаптер /
     внешние мосты) поверх ``user_isolation.resolve_memory_scope()``:
       • владелец (``owner``), проверенные (``verified``) и гости (``unverified``)
         маршрутизируются в изолированные профили памяти и разума;
       • внешние запросы никогда не могут поднять себе ``tier``;
       • скользящий rate-limit на пару ``(channel, sender_id)`` защищает
         локальный GPU/LLM от флуда;
       • исходящие ответы для не-владельцев дополнительно фильтруются через
         ``supervisor.inspect_outgoing_text()`` и ``redact_sensitive_text()``.
  2. **A2A (Agent-to-Agent) протокол** (паттерн google/ax):
       • обмен задачами между узлами Ноя через подписанные HMAC-SHA256
         конверты (``sign_a2a_envelope`` / ``verify_a2a_envelope``) с окном
         свежести (анти-replay);
       • приём входящей A2A-задачи (``handle_a2a_envelope``) и отправка на
         разрешённый узел (``send_a2a_task``, только ``localhost``/``127.0.0.1``
         или ``ALLOWED_HOSTS`` + DLP-контроль).
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from noah.access_tiers import OWNER, UNVERIFIED, VERIFIED
from noah.supervisor import inspect_outgoing_text, is_host_allowed
from noah.user_isolation import resolve_memory_scope

DEFAULT_RATE_LIMITS: dict[str, int] = {
    OWNER: 60,
    VERIFIED: 20,
    UNVERIFIED: 5,
}
from noah.redact import redact_sensitive_text

class GatewayRateLimiter:
    """Потокобезопасный rate-limiter со скользящим окном на (channel, sender)."""

    def __init__(self, limits: dict[str, int] | None = None, window_s: float = 60.0):
        self._limits = dict(DEFAULT_RATE_LIMITS)
        if limits:
            self._limits.update({k: int(v) for k, v in limits.items()})
        self._window_s = max(1.0, float(window_s))
        self._buckets: dict[tuple[str, str], collections.deque[float]] = {}
        self._lock = threading.Lock()

    def allow(
        self,
        channel: str,
        sender_id: str,
        tier: str,
        *,
        now: float | None = None,
    ) -> tuple[bool, int, int]:
        """Проверить и учесть запрос. Возвращает (allowed, remaining, limit)."""
        ts = float(now if now is not None else time.time())
        limit = int(self._limits.get(tier, self._limits[UNVERIFIED]))
        key = (str(channel or "local").lower(), str(sender_id or "<anon>"))
        cutoff = ts - self._window_s
        with self._lock:
            dq = self._buckets.setdefault(key, collections.deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False, 0, limit
            dq.append(ts)
            remaining = max(0, limit - len(dq))
            return True, remaining, limit

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "window_s": self._window_s,
                "limits": dict(self._limits),
                "active_buckets": len(self._buckets),
            }


def _gateway_state_path(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        base = Path(data_dir)
    else:
        from noah.paths import app_data_dir
        base = Path(app_data_dir())
    return base / "gateway" / "state.json"


class GatewayRouter:
    """Маршрутизатор входящих сообщений внешних каналов и A2A."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        rate_limiter: GatewayRateLimiter | None = None,
    ):
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._limiter = rate_limiter or GatewayRateLimiter()
        self._lock = threading.Lock()
        self._stats = self._load_stats()

    def _state_file(self) -> Path:
        return _gateway_state_path(self._data_dir)

    def _cursors_file(self) -> Path:
        return self._state_file().with_name("cursors.json")

    def _load_cursors(self) -> dict:
        try:
            raw = json.loads(self._cursors_file().read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
        return {}

    def _save_cursors(self, cursors: dict) -> None:
        p = self._cursors_file()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(cursors, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _load_stats(self) -> dict:
        try:
            raw = json.loads(self._state_file().read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw.setdefault("channels", {})
                raw.setdefault("blocked_rate_limit", 0)
                raw.setdefault("blocked_dlp", 0)
                raw.setdefault("total_dispatched", 0)
                raw.setdefault("recent", [])
                return raw
        except Exception:
            pass
        return {
            "channels": {},
            "blocked_rate_limit": 0,
            "blocked_dlp": 0,
            "total_dispatched": 0,
            "recent": [],
        }

    def _save_stats(self) -> None:
        p = self._state_file()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self._stats, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _record_event(
        self,
        channel: str,
        sender_id: str,
        tier: str,
        outcome: str,
    ) -> None:
        ch = str(channel or "local").lower()
        sid_hash = hashlib.sha1(str(sender_id or "").encode("utf-8")).hexdigest()[:8] if sender_id else "anon"
        with self._lock:
            self._stats["total_dispatched"] = int(self._stats.get("total_dispatched", 0)) + 1
            ch_map = self._stats.setdefault("channels", {})
            ch_map[ch] = int(ch_map.get(ch, 0)) + 1
            if outcome == "rate_limit":
                self._stats["blocked_rate_limit"] = int(self._stats.get("blocked_rate_limit", 0)) + 1
            elif outcome == "dlp_blocked":
                self._stats["blocked_dlp"] = int(self._stats.get("blocked_dlp", 0)) + 1
            recent = list(self._stats.get("recent") or [])
            recent.append({
                "ts": round(time.time(), 2),
                "channel": ch,
                "sender_ref": sid_hash,
                "tier": tier,
                "outcome": outcome,
            })
            self._stats["recent"] = recent[-25:]
            self._save_stats()

    def dispatch_incoming(
        self,
        channel: str,
        sender_id: str,
        text: str,
        *,
        core=None,
        profile: str = "",
        chat_id: str = "",
        data_dir: str | Path | None = None,
        now: float | None = None,
    ) -> dict:
        """Маршрутизировать входящее сообщение через user_isolation и ядро."""
        ch = str(channel or "external").strip().lower() or "external"
        sid = str(sender_id or "").strip()
        clean_text = str(text or "").strip()
        if not clean_text:
            return {
                "ok": False,
                "blocked": True,
                "reason": "empty",
                "channel": ch,
                "tier": UNVERIFIED,
                "reply": "Пустое сообщение проигнорировано.",
            }

        eff_dir = data_dir if data_dir is not None else self._data_dir
        scope = resolve_memory_scope(
            {
                "channel": ch,
                "sender_id": sid,
                "profile": profile,
            },
            data_dir=eff_dir,
        )

        allowed_rl, remaining, limit = self._limiter.allow(
            ch, sid or chat_id or "anon", scope.tier, now=now,
        )
        if not allowed_rl:
            self._record_event(ch, sid, scope.tier, "rate_limit")
            return {
                "ok": False,
                "blocked": True,
                "reason": "rate_limit",
                "channel": ch,
                "tier": scope.tier,
                "profile": scope.profile,
                "limit": limit,
                "remaining": 0,
                "reply": "Превышен лимит сообщений для этого канала. Повторите позже.",
            }

        reply_text = ""
        outcome = "dry_run"
        if core is not None and hasattr(core, "handle_message"):
            req = {
                "type": "chat",
                "content": clean_text,
                "channel": ch,
                "sender_id": sid,
                "tier": scope.tier,
                "profile": scope.profile,
                "origin": f"gateway:{ch}",
            }
            if chat_id:
                req["chat_id"] = str(chat_id)
            res = core.handle_message(req) or {}
            reply_text = str(
                res.get("content") or res.get("text") or res.get("reply") or res.get("error") or ""
            ).strip()
            outcome = "ok"
        else:
            reply_text = (
                f"[{ch}] Маршрут проверен: tier={scope.tier}, "
                f"profile={scope.profile}, долговременная память="
                f"{'да' if scope.can_read_long_term else 'нет'}."
            )

        # Защита исходящего ответа: не-owner не должен получать секреты/персоналии
        if reply_text:
            reply_text = redact_sensitive_text(reply_text)
            if scope.tier != OWNER:
                dlp_ok, _why = inspect_outgoing_text(reply_text)
                if not dlp_ok:
                    self._record_event(ch, sid, scope.tier, "dlp_blocked")
                    return {
                        "ok": False,
                        "blocked": True,
                        "reason": "dlp_blocked",
                        "channel": ch,
                        "tier": scope.tier,
                        "profile": scope.profile,
                        "remaining": remaining,
                        "reply": "Ответ скрыт политикой безопасности Ноя (DLP).",
                    }

        self._record_event(ch, sid, scope.tier, outcome)
        return {
            "ok": True,
            "blocked": False,
            "reason": outcome,
            "channel": ch,
            "tier": scope.tier,
            "profile": scope.profile,
            "can_read_long_term": scope.can_read_long_term,
            "can_write_long_term": scope.can_write_long_term,
            "remaining": remaining,
            "reply": reply_text,
        }

    def poll_telegram_once(
        self,
        core=None,
        limit: int = 10,
        *,
        reply_back: bool = True,
        on_notice=None,
    ) -> dict:
        """Безопасно забрать новые сообщения из Telegram Bot API с offset-трекингом."""
        try:
            from noah.actions import telegram as tg
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": str(exc), "processed": 0}

        cfg = tg._cfg()
        if not cfg.get("token"):
            return {"ok": True, "skipped": True, "reason": "telegram.bot_token не задан", "processed": 0}

        cursors = self._load_cursors()
        offset = int(cursors.get("telegram_offset") or 0)
        params: dict = {"limit": max(1, min(int(limit), 50)), "timeout": 1}
        if offset > 0:
            params["offset"] = offset

        ok, data = tg._api(cfg, "GET", f"/bot{cfg['token']}/getUpdates", params=params)
        if not ok:
            return {"ok": False, "skipped": False, "reason": str(data.get("error") or data), "processed": 0}

        updates = tg.parse_telegram_updates(data.get("result"), offset=offset)
        if updates is None:
            return {"ok": False, "skipped": False, "reason": "Некорректный список обновлений Telegram", "processed": 0}
        results = []
        max_uid = offset - 1
        for upd in updates:
            uid = upd["update_id"]
            if uid > max_uid:
                max_uid = uid
            msg, frm, chat = tg.telegram_message(upd)
            text = str(msg.get("text") or msg.get("caption") or "").strip()
            sender = str(frm.get("id") or "")
            sender_name = str(frm.get("username") or frm.get("first_name") or sender or "Telegram")
            chat_id = str(chat.get("id") or "")
            if not sender or frm.get("is_bot"):
                continue

            # Определяем уровень доступа отправителя (owner / verified / unverified)
            scope = resolve_memory_scope(
                {"channel": "telegram", "sender_id": sender},
                data_dir=self._data_dir,
            )

            # Приём документов/фото/голосовых от владельца в общий обмен PairDrop
            att_info = None
            has_media = any(k in msg for k in ("document", "photo", "voice", "audio"))
            if has_media and scope.tier == OWNER:
                try:
                    from noah.remote.telegram_bridge import download_telegram_attachment
                    att_info = download_telegram_attachment(msg, cfg=cfg, api=tg)
                    if att_info.get("ok") and att_info.get("transcript") and not text:
                        text = str(att_info["transcript"]).strip()
                    if att_info.get("ok") and callable(on_notice):
                        try:
                            on_notice({
                                "channel": "telegram",
                                "title": f"Telegram файл · {sender_name}",
                                "text": f"Получен файл в PairDrop: {att_info.get('name')}",
                                "tier": scope.tier,
                            })
                        except Exception:
                            pass
                except Exception:
                    att_info = None

            # Слэш-команды удалённого управления ПК (паттерн telegram_owner_bot)
            if text.startswith("/"):
                try:
                    from noah.remote.telegram_bridge import handle_owner_command
                    cmd_res = handle_owner_command(
                        text, tier=scope.tier, chat_id=chat_id, core=core,
                    )
                    if cmd_res and cmd_res.get("handled"):
                        sent_cmd = False
                        if reply_back and cmd_res.get("reply") and chat_id:
                            chunks = tg.split_telegram_text(str(cmd_res["reply"]), max_len=4000)
                            sent_cmd = bool(chunks)
                            for part in chunks:
                                s_ok, _ = tg._api(
                                    cfg, "POST", f"/bot{cfg['token']}/sendMessage",
                                    json={"chat_id": chat_id, "text": part},
                                )
                                sent_cmd = sent_cmd and bool(s_ok)
                                if not s_ok:
                                    break
                        results.append({
                            "update_id": uid,
                            "tier": scope.tier,
                            "ok": scope.tier == OWNER,
                            "replied": sent_cmd,
                            "owner_cmd": True,
                        })
                        continue
                except Exception:
                    pass

            if not text:
                if att_info is not None:
                    reply_att = (
                        f"📥 Принял в PairDrop: {att_info.get('name')} ({att_info.get('size', 0)} Б)."
                        if att_info.get("ok")
                        else f"⚠ Файл не принят: {att_info.get('error', 'ошибка')}"
                    )
                    sent_att = False
                    if reply_back and chat_id:
                        s_ok, _ = tg._api(
                            cfg, "POST", f"/bot{cfg['token']}/sendMessage",
                            json={"chat_id": chat_id, "text": reply_att[:4000]},
                        )
                        sent_att = bool(s_ok)
                    results.append({
                        "update_id": uid,
                        "tier": scope.tier,
                        "ok": bool(att_info.get("ok")),
                        "replied": sent_att,
                        "attachment": att_info.get("name", ""),
                    })
                continue

            r = self.dispatch_incoming("telegram", sender, text, core=core, chat_id=chat_id)
            sent_back = False
            if reply_back and core is not None and r.get("ok") and r.get("reply") and chat_id:
                chunks = tg.split_telegram_text(str(r["reply"]), max_len=4000)
                sent_back = bool(chunks)
                for part in chunks:
                    s_ok, _s_data = tg._api(
                        cfg, "POST", f"/bot{cfg['token']}/sendMessage",
                        json={"chat_id": chat_id, "text": part},
                    )
                    sent_back = sent_back and bool(s_ok)
                    if not s_ok:
                        break
            if callable(on_notice):
                try:
                    on_notice({
                        "channel": "telegram",
                        "title": f"Telegram · {sender_name}",
                        "text": text[:240],
                        "tier": r.get("tier"),
                    })
                except Exception:
                    pass
            results.append({
                "update_id": uid,
                "tier": r.get("tier"),
                "ok": r.get("ok"),
                "replied": sent_back,
            })

        if updates and max_uid >= 0:
            cursors["telegram_offset"] = max_uid + 1
            self._save_cursors(cursors)
        return {"ok": True, "skipped": False, "processed": len(results), "items": results}

    def poll_discord_once(
        self,
        core=None,
        limit: int = 10,
        *,
        reply_back: bool = False,
        on_notice=None,
    ) -> dict:
        """Безопасно забрать новые сообщения из Discord-канала (исключая ботов)."""
        try:
            from noah.actions import discord as dc
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": str(exc), "processed": 0}

        cfg = dc._cfg()
        if not cfg.get("token") or not cfg.get("channel"):
            return {"ok": True, "skipped": True, "reason": "discord.bot_token/channel_id не заданы", "processed": 0}

        cursors = self._load_cursors()
        last_id = int(cursors.get("discord_last_id") or 0)
        ok, data = dc._api(
            cfg, "GET", f"/channels/{cfg['channel']}/messages",
            params={"limit": max(1, min(int(limit), 50))},
        )
        if not ok:
            return {"ok": False, "skipped": False, "reason": str(data.get("error") or data), "processed": 0}

        msgs = data if isinstance(data, list) else []
        # Первый опрос без курсора — запоминаем текущий максимум и не спамим старым архивом
        numeric_ids = [int(m.get("id")) for m in msgs if str(m.get("id") or "").isdigit()]
        if last_id == 0:
            if numeric_ids:
                cursors["discord_last_id"] = max(numeric_ids)
                self._save_cursors(cursors)
            return {"ok": True, "skipped": False, "processed": 0, "items": []}

        results = []
        max_id = last_id
        for m in reversed(msgs):
            raw_id = str(m.get("id") or "")
            if not raw_id.isdigit():
                continue
            mid = int(raw_id)
            if mid <= last_id:
                continue
            if mid > max_id:
                max_id = mid
            author = m.get("author") or {}
            if author.get("bot"):
                continue
            text = str(m.get("content") or "").strip()
            sender = str(author.get("id") or "")
            sender_name = str(author.get("username") or sender or "Discord")
            if not text or not sender:
                continue
            r = self.dispatch_incoming("discord", sender, text, core=core, chat_id=cfg["channel"])
            sent_back = False
            if reply_back and core is not None and r.get("ok") and r.get("reply"):
                from noah.actions.telegram import split_telegram_text as _split_chunks
                d_chunks = _split_chunks(str(r["reply"]), max_len=1900)
                sent_back = bool(d_chunks)
                for d_part in d_chunks:
                    s_ok, _ = dc._api(
                        cfg, "POST", f"/channels/{cfg['channel']}/messages",
                        json={"content": d_part},
                    )
                    sent_back = sent_back and bool(s_ok)
                    if not s_ok:
                        break
            if callable(on_notice):
                try:
                    on_notice({
                        "channel": "discord",
                        "title": f"Discord · {sender_name}",
                        "text": text[:240],
                        "tier": r.get("tier"),
                    })
                except Exception:
                    pass
            results.append({"id": raw_id, "tier": r.get("tier"), "ok": r.get("ok"), "replied": sent_back})

        if max_id > last_id:
            cursors["discord_last_id"] = max_id
            self._save_cursors(cursors)
        return {"ok": True, "skipped": False, "processed": len(results), "items": results}

    def poll_email_once(self, limit: int = 5, *, on_notice=None) -> dict:
        """Безопасно проверить новые входящие письма IMAP (BODY.PEEK без сброса UNSEEN)."""
        try:
            from noah.actions import email_imap as em
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": str(exc), "processed": 0}

        cfg = em._cfg()
        if not cfg.get("enabled") or not (cfg.get("address") and cfg.get("password")):
            return {"ok": True, "skipped": True, "reason": "email не настроен", "processed": 0}

        cursors = self._load_cursors()
        seen = set(str(x) for x in (cursors.get("email_seen_ids") or []))
        conn = None
        items = []
        try:
            conn = em._imap_connect(cfg)
            typ, _ = conn.select("INBOX", readonly=True)
            if typ != "OK":
                return {"ok": False, "skipped": False, "reason": "INBOX недоступен", "processed": 0}
            typ, data = conn.search(None, "UNSEEN")
            if typ != "OK" or not data or not data[0]:
                return {"ok": True, "skipped": False, "processed": 0, "items": []}
            ids = [mid.decode("ascii", "ignore") for mid in data[0].split()[-max(1, min(int(limit), 20)):]]
            new_ids = [mid for mid in ids if mid not in seen]
            if not seen and new_ids:
                # Инициализация без массового уведомления на старый архив, если больше 3 писем
                if len(new_ids) > 3:
                    cursors["email_seen_ids"] = ids[-50:]
                    self._save_cursors(cursors)
                    return {"ok": True, "skipped": False, "processed": 0, "items": []}
            import email as _email
            for mid in new_ids:
                st, msg_data = conn.fetch(mid.encode("ascii"), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                hdr = _email.message_from_bytes(msg_data[0][1])
                subj = em._decode_mime(hdr.get("Subject")) or "(без темы)"
                frm = em._decode_mime(hdr.get("From")) or "?"
                items.append({"id": mid, "from": frm, "subject": subj})
                seen.add(mid)
                if callable(on_notice):
                    try:
                        on_notice({
                            "channel": "email",
                            "title": f"Почта · {frm[:60]}",
                            "text": subj[:220],
                            "tier": "owner",
                        })
                    except Exception:
                        pass
            if items:
                cursors["email_seen_ids"] = sorted(seen)[-100:]
                self._save_cursors(cursors)
            return {"ok": True, "skipped": False, "processed": len(items), "items": items}
        except Exception as exc:
            return {"ok": False, "skipped": False, "reason": f"{type(exc).__name__}: {exc}", "processed": 0}
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass

    def poll_gmail_once(self, limit: int = 5, *, on_notice=None) -> dict:
        """Безопасно проверить новые входящие сообщения Gmail API."""
        try:
            from noah.actions import gmail as gm
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": str(exc), "processed": 0}

        cfg = gm._cfg()
        if not (cfg.get("access_token") or cfg.get("refresh_token")):
            return {"ok": True, "skipped": True, "reason": "gmail токен не задан", "processed": 0}

        ok, data = gm._api(
            cfg, "GET", f"/users/{cfg['user']}/messages",
            params={"maxResults": max(1, min(int(limit), 20)), "labelIds": "INBOX"},
        )
        if not ok:
            return {"ok": False, "skipped": False, "reason": str(data.get("error") or data), "processed": 0}

        msgs = data.get("messages") or []
        cursors = self._load_cursors()
        seen = set(str(x) for x in (cursors.get("gmail_seen_ids") or []))
        if not seen and msgs:
            cursors["gmail_seen_ids"] = [str(m.get("id")) for m in msgs if m.get("id")][-100:]
            self._save_cursors(cursors)
            return {"ok": True, "skipped": False, "processed": 0, "items": []}

        items = []
        for m in msgs:
            mid = str(m.get("id") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            snip = str(m.get("snippet") or "(новое письмо)")[:200]
            items.append({"id": mid, "snippet": snip})
            if callable(on_notice):
                try:
                    on_notice({
                        "channel": "gmail",
                        "title": "Gmail · новое письмо",
                        "text": snip,
                        "tier": "owner",
                    })
                except Exception:
                    pass
        if items:
            cursors["gmail_seen_ids"] = list(seen)[-100:]
            self._save_cursors(cursors)
        return {"ok": True, "skipped": False, "processed": len(items), "items": items}

    def status(self) -> dict:
        with self._lock:
            st = dict(self._stats)
        st["rate_limiter"] = self._limiter.snapshot()
        return st


# ---------------------------------------------------------------------------
# A2A (Agent-to-Agent) подписанные конверты
# ---------------------------------------------------------------------------

def _canonical_a2a_body(envelope: dict) -> bytes:
    body = {
        "a2a_version": str(envelope.get("a2a_version") or "1.0"),
        "msg_id": str(envelope.get("msg_id") or ""),
        "ts": round(float(envelope.get("ts") or 0.0), 3),
        "nonce": str(envelope.get("nonce") or ""),
        "from_node": str(envelope.get("from_node") or ""),
        "kind": str(envelope.get("kind") or ""),
        "payload": envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {},
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _default_a2a_secret() -> str:
    env_sec = str(os.environ.get("NOAH_A2A_SECRET") or "").strip()
    if env_sec:
        return env_sec
    try:
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
        sec = str(((cfg.get("gateway") or {}).get("a2a_secret")) or "").strip()
        if sec:
            return sec
    except Exception:
        pass
    try:
        from noah.remote import _read_or_create_token
        return str(_read_or_create_token() or "")
    except Exception:
        return ""


def sign_a2a_envelope(
    payload: dict,
    secret: str,
    *,
    from_node: str = "noah-local",
    kind: str = "task.request",
    msg_id: str | None = None,
    ts: float | None = None,
    nonce: str | None = None,
) -> dict:
    """Сформировать и подписать HMAC-SHA256 конверт протокола A2A."""
    sec = str(secret or "").encode("utf-8")
    if not sec:
        raise ValueError("Секрет A2A не может быть пустым.")
    env = {
        "a2a_version": "1.0",
        "msg_id": msg_id or uuid.uuid4().hex[:16],
        "ts": round(float(ts if ts is not None else time.time()), 3),
        "nonce": nonce or uuid.uuid4().hex[:12],
        "from_node": str(from_node or "noah-local").strip(),
        "kind": str(kind or "task.request").strip(),
        "payload": dict(payload or {}),
    }
    sig = hmac.new(sec, _canonical_a2a_body(env), hashlib.sha256).hexdigest()
    env["sig"] = sig
    return env


def verify_a2a_envelope(
    envelope: dict,
    secret: str,
    *,
    max_age_s: int = 300,
    now: float | None = None,
) -> tuple[bool, str]:
    """Проверить формат, срок свежести и HMAC-SHA256 подпись A2A-конверта."""
    if not isinstance(envelope, dict):
        return False, "Конверт A2A должен быть JSON-объектом."
    sec = str(secret or "").encode("utf-8")
    if not sec:
        return False, "Отсутствует локальный секрет A2A для проверки подписи."
    for req in ("msg_id", "ts", "from_node", "kind", "sig"):
        if not envelope.get(req):
            return False, f"В конверте A2A отсутствует обязательное поле '{req}'."
    try:
        ts_val = float(envelope.get("ts"))
    except (TypeError, ValueError):
        return False, "Некорректная метка времени ts."
    cur = float(now if now is not None else time.time())
    if abs(cur - ts_val) > max(10, int(max_age_s)):
        return False, "Конверт A2A просрочен (окно анти-replay)."
    expected = hmac.new(sec, _canonical_a2a_body(envelope), hashlib.sha256).hexdigest()
    got = str(envelope.get("sig") or "")
    if not hmac.compare_digest(expected, got):
        return False, "Неверная HMAC-подпись конверта A2A."
    return True, ""


_A2A_SEEN_NONCES: dict[str, float] = {}
_A2A_NONCE_LOCK = threading.Lock()


def _check_and_record_a2a_nonce(envelope: dict, data_dir: str | Path | None = None, ttl_s: float = 360.0) -> bool:
    nonce = str(envelope.get("nonce") or envelope.get("msg_id") or "").strip()
    if not nonce:
        return True
    scope = str(Path(data_dir).resolve()) if data_dir is not None else "global"
    key = f"{scope}:{nonce}"
    now = time.time()
    with _A2A_NONCE_LOCK:
        stale = [k for k, exp in _A2A_SEEN_NONCES.items() if exp <= now]
        for k in stale:
            _A2A_SEEN_NONCES.pop(k, None)
        if key in _A2A_SEEN_NONCES:
            return False
        _A2A_SEEN_NONCES[key] = now + max(30.0, float(ttl_s))
        if len(_A2A_SEEN_NONCES) > 4096:
            oldest = sorted(_A2A_SEEN_NONCES.items(), key=lambda kv: kv[1])[:1024]
            for k, _ in oldest:
                _A2A_SEEN_NONCES.pop(k, None)
        return True


def handle_a2a_envelope(
    envelope: dict,
    *,
    secret: str | None = None,
    core=None,
    node_name: str = "noah-local",
    data_dir: str | Path | None = None,
    gateway: GatewayRouter | None = None,
) -> dict:
    """Проверить и исполнить входящее A2A-сообщение от другого узла Ноя."""
    sec = str(secret if secret is not None else _default_a2a_secret())
    ok, why = verify_a2a_envelope(envelope, sec)
    if not ok:
        return {"ok": False, "error": why, "kind": "error"}
    if not _check_and_record_a2a_nonce(envelope, data_dir=data_dir):
        return {"ok": False, "error": "Повторный nonce A2A-конверта (replay).", "kind": "error"}

    kind = str(envelope.get("kind") or "").strip()
    from_node = str(envelope.get("from_node") or "peer").strip()
    payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}

    if kind == "ping":
        return sign_a2a_envelope(
            {"pong": True, "reply_to": envelope.get("msg_id"), "peer": from_node},
            sec,
            from_node=node_name,
            kind="pong",
        )

    if kind == "task.request":
        task_text = str(payload.get("task") or payload.get("text") or "").strip()
        gw = gateway or get_gateway(data_dir=data_dir)
        res = gw.dispatch_incoming(
            channel="a2a",
            sender_id=from_node,
            text=task_text,
            core=core,
            profile=str(payload.get("profile") or ""),
            data_dir=data_dir,
        )
        return sign_a2a_envelope(
            {
                "reply_to": envelope.get("msg_id"),
                "ok": bool(res.get("ok")),
                "tier": res.get("tier"),
                "blocked": bool(res.get("blocked")),
                "reason": res.get("reason", ""),
                "reply": str(res.get("reply") or ""),
            },
            sec,
            from_node=node_name,
            kind="task.response",
        )

    return {"ok": False, "error": f"Неподдерживаемый тип A2A-сообщения: {kind}", "kind": "error"}


def _is_a2a_url_allowed(url: str) -> tuple[bool, str, str]:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme not in ("http", "https"):
        return False, "Разрешены только http/https адреса узлов A2A.", ""
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "В URL узла A2A отсутствует хост.", ""
    if host in ("127.0.0.1", "localhost", "::1") or is_host_allowed(host):
        return True, "", host
    try:
        from noah.supervisor import guard_outbound_url
        ok_wl, msg_wl = guard_outbound_url(url, service=host)
        if ok_wl:
            return True, "", host
        return False, f"Хост '{host}' не разрешён: {msg_wl}", host
    except Exception:
        return False, (
            f"Хост '{host}' не разрешён — данный сервис ({host}) не внесён в белые списки "
            "Надзирателя (разрешены localhost/127.0.0.1 или ALLOWED_HOSTS)."
        ), host


def send_a2a_task(
    url: str,
    *,
    payload: dict,
    from_node: str = "noah-local",
    kind: str = "task.request",
    secret: str | None = None,
    timeout: int = 10,
) -> tuple[bool, str, dict]:
    """Подписать и отправить A2A-задачу на разрешённый узел Ноя."""
    url_ok, why, host = _is_a2a_url_allowed(url)
    if not url_ok:
        return False, why, {}

    sec = str(secret if secret is not None else _default_a2a_secret())
    if not sec:
        return False, "Не задан секрет A2A (NOAH_A2A_SECRET / gateway.a2a_secret / токен пульта).", {}

    # DLP-контроль исходящего payload до отправки по сети
    payload_str = json.dumps(payload or {}, ensure_ascii=False)
    dlp_ok, dlp_why = inspect_outgoing_text(payload_str)
    if not dlp_ok:
        return False, f"DLP заблокировал отправку A2A: {dlp_why}", {}

    env = sign_a2a_envelope(dict(payload or {}), sec, from_node=from_node, kind=kind)
    try:
        import requests
        r = requests.post(url, json=env, timeout=max(2, int(timeout)))
        if r.status_code >= 400:
            return False, f"Узел {host} вернул HTTP {r.status_code}: {r.text[:200]}", {}
        try:
            body = r.json()
        except Exception:
            body = {"raw": r.text[:400]}
        return True, f"A2A-сообщение ({kind}) доставлено на {host}.", body
    except Exception as exc:
        return False, f"Не удалось связаться с узлом {host}: {exc}", {}


_DEFAULT_GATEWAY: GatewayRouter | None = None
_GATEWAY_LOCK = threading.Lock()


def get_gateway(data_dir: str | Path | None = None) -> GatewayRouter:
    global _DEFAULT_GATEWAY
    if data_dir is not None:
        return GatewayRouter(data_dir=data_dir)
    with _GATEWAY_LOCK:
        if _DEFAULT_GATEWAY is None:
            _DEFAULT_GATEWAY = GatewayRouter()
        return _DEFAULT_GATEWAY


class GatewayDaemon:
    """Фоновый демон опроса каналов (паттерн OpenClaw: Telegram, Discord, Email, Gmail).

    Опрашивает только каналы, для которых в конфиге реально заданы ключи/токены;
    новые входящие сообщения передаёт в `core` и вызывает `on_notice(dict)` для
    уведомления в интерфейсе/облачке аватара.
    """

    _STARTUP_DELAY_S = 4.0

    def __init__(
        self,
        *,
        gateway: GatewayRouter | None = None,
        core=None,
        on_notice=None,
        interval_s: float = 25.0,
    ) -> None:
        self.gateway = gateway or get_gateway()
        self.core = core
        self.on_notice = on_notice
        self.interval_s = max(5.0, float(interval_s or 25.0))
        self._stop = threading.Event()
        self._lifecycle_lock = threading.Lock()
        self._channel_last_ok: dict[str, float] = {}
        self._poll_healthy = False
        self._healthy_poll_monotonic: float | None = None
        self._thread: threading.Thread | None = None
        self.running = False
        self.last_poll: dict = {}
        self._started_at_ts = 0.0
        self._last_ok_ts = 0.0
        self._last_error = ""
        self._poll_count = 0
        self._error_count = 0

    def poll_once(self) -> dict:
        from noah.config import load as _load_cfg
        cfg = (_load_cfg() or {}).get("gateway") or {}
        if not bool(cfg.get("poll_enabled", True)):
            self._poll_healthy = False
            return {"skipped": True, "reason": "gateway.poll_enabled=false"}
        auto_tg = bool(cfg.get("auto_reply_telegram", True))
        auto_dc = bool(cfg.get("auto_reply_discord", False))
        calls = (
            ("telegram", lambda: self.gateway.poll_telegram_once(
                core=self.core, reply_back=auto_tg, on_notice=self.on_notice)),
            ("discord", lambda: self.gateway.poll_discord_once(
                core=self.core, reply_back=auto_dc, on_notice=self.on_notice)),
            ("email", lambda: self.gateway.poll_email_once(on_notice=self.on_notice)),
            ("gmail", lambda: self.gateway.poll_gmail_once(on_notice=self.on_notice)),
        )
        out: dict = {}
        for channel, call in calls:
            if self._stop.is_set():
                break
            try:
                out[channel] = call()
            except Exception:
                out[channel] = {"ok": False, "reason": "poll_exception"}
        cancelled = self._stop.is_set()
        now = time.time()
        successful = [name for name, item in out.items() if isinstance(item, dict)
                      and item.get("ok") is True and not item.get("skipped")]
        errors = sum(isinstance(item, dict) and item.get("ok") is False for item in out.values())
        if not cancelled and successful:
            self._last_ok_ts = now
            self._channel_last_ok.update(dict.fromkeys(successful, now))
        self._poll_healthy = bool(successful) and not errors and not cancelled
        if self._poll_healthy:
            self._healthy_poll_monotonic = time.monotonic()
        self._poll_count += 1
        self._error_count += errors
        self._last_error = f"channel_errors={errors}" if errors else ""
        out.update(ts=round(now, 2), cancelled=cancelled)
        self.last_poll = out
        return out

    def start(self) -> bool:
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return not self._stop.is_set()
            self._stop.clear()
            self._poll_healthy = False
            self.running = True
            self._started_at_ts = time.time()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="noah-gateway-daemon")
            self._thread.start()
            return True

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stop.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()

    def status(self) -> dict:
        """Non-secret runtime snapshot for kernel manager / diagnostics."""
        lp = self.last_poll if isinstance(getattr(self, "last_poll", None), dict) else {}
        channels = []
        for k in ("telegram", "discord", "email", "gmail"):
            v = lp.get(k)
            if isinstance(v, dict):
                channels.append(k)
        ts = lp.get("ts")
        try:
            ts = float(ts) if ts is not None else None
        except Exception:
            ts = None
        started = float(getattr(self, "_started_at_ts", 0.0) or 0.0)
        uptime_s = max(0.0, time.time() - started) if (self.running and started > 0) else 0.0
        healthy_at = self._healthy_poll_monotonic
        age = max(0.0, time.monotonic() - healthy_at) if healthy_at is not None else None
        stale = age is not None and age > 2 * self.interval_s
        return {
            "name": "gateway",
            "kind": "gateway",
            "running": bool(getattr(self, "running", False)),
            "ready": self.running and not self._stop.is_set() and self._poll_healthy and not stale,
            "poll_stale": stale,
            "enabled": self.running and not self._stop.is_set(),
            "stopping": self.running and self._stop.is_set(),
            "channel_last_ok": dict(self._channel_last_ok),
            "interval_s": float(getattr(self, "interval_s", 0.0) or 0.0),
            "uptime_s": round(uptime_s, 3),
            "poll_count": int(getattr(self, "_poll_count", 0) or 0),
            "error_count": int(getattr(self, "_error_count", 0) or 0),
            "last_ok_ts": float(getattr(self, "_last_ok_ts", 0.0) or 0.0),
            "last_error": str(getattr(self, "_last_error", "") or "")[:200],
            "last_poll_ts": ts,
            "last_poll_channels": channels,
        }

    def _loop(self) -> None:
        try:
            # Give core services and the bus time to start.
            if self._stop.wait(self._STARTUP_DELAY_S):
                return
            while not self._stop.is_set():
                try:
                    from noah.config import load as _load_cfg
                    gcfg = (_load_cfg() or {}).get("gateway") or {}
                    self.interval_s = max(5.0, float(gcfg.get("poll_interval_s") or 25.0))
                    self.poll_once()
                except Exception:
                    self._poll_healthy = False
                    self._last_error = "poll_exception"
                    self._error_count += 1
                if self._stop.wait(self.interval_s):
                    break
        finally:
            with self._lifecycle_lock:
                self.running = False
