"""Мобильный ассистент Ноя — удалённый доступ, синхронизация и веб-пульт.

Локальный HTTP-сервер (без внешних зависимостей) + шина Ноя + опциональный
исходящий туннель к минимальному VPS-релею (noah/remote/relay_client.py):
- диалог с Ноем с синхронизацией сессий чата ПК ↔ телефон;
- полная синхронизация (профили, память, напоминания, контакты, проекты,
  привычки, монитор ПК, скриншоты, бэкапы, подтверждения confirm-действий);
- удалённый запуск функций ПК (студия, генератор приложений, архитектура,
  поиск, дообучение, код-ревью, навыки, браузер) с получением готовых файлов;
- локальный и вне-LAN обмен файлами (прямой, чанковый через VPS и
  через Telegram Bot API);
- локальный веб-просмотр документов, превью приложений и OpenAI-совместимый API (/v1/*).

Запуск: RemoteServer(port=...) — start()/stop(). В build: python -m noah.remote.
"""
from __future__ import annotations

import base64
import collections
import hashlib
import json
import os
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from noah import __version__
from noah.actions import REGISTRY
from noah.bus import BusClient
from noah.paths import app_data_dir
from noah.remote.adaptive import UsageTracker, device_profile
from noah.remote.pairing import MobilePairing, mobile_route_allowed
from noah.remote.sync import (  # noqa: F401
    backups_list,
    capture_pc_screenshot,
    capture_mobile_screen,
    collect_full_sync,
    create_pc_backup,
    delete_chat_session,
    get_heavy_artifact_path,
    get_heavy_job,
    get_session_messages,
    list_chat_sessions,
    list_heavy_jobs,
    memory_snapshot,
    mutate_personal,
    mutate_reminder,
    personal_snapshot,
    profiles_snapshot,
    remember_fact,
    reminders_snapshot,
    resolve_screenshot_file,
    save_share_chunk,
    start_heavy_job,
    HeavyJobRequestError,
    switch_profile_local,
)

DEFAULT_PORT = 8800
CHAT_WAIT_S = 30.0
MAX_OPENAI_REQUEST_BYTES = 2 * 1024 * 1024
from noah.remote_share import (
    MAX_SHARE_BYTES,
    MAX_SHARE_FILES,
    _FORBIDDEN_SHARE_EXTS,
    _FORBIDDEN_STAGE_EXTS,
    _FORBIDDEN_STAGE_NAMES,
    _WIN_RESERVED_NAMES,
    _share_dir,
    _SHARE_WRITE_LOCK,
    shelf_at_capacity,
    save_share_bytes,
    _safe_share_name,
    list_shared_files as _list_shared_files,
)


def list_shared_files(*, skip_links: bool = False) -> list[dict]:
    """Список файлов; использует путь фасада для сохранения monkeypatch-контракта."""
    return _list_shared_files(share_dir=_share_dir(), skip_links=skip_links)


def _strict_bool(val: object, default: bool = False) -> bool:
    """Строгое приведение JSON-значения к bool (строки 'false'/'0'/'no' -> False)."""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "on", "да"):
            return True
        if s in ("false", "0", "no", "off", "нет", ""):
            return False
        return False
    return False

_STATE_LOCK = threading.Lock()
_ACTIVE_SERVER: "RemoteServer | None" = None
_ACTIVE_RELAY = None




def _office_dir() -> Path:
    d = Path(app_data_dir()) / "office"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_office_path(raw_name: str) -> Path | None:
    """Безопасный путь офисного документа (строго внутри data/office/)."""
    txt = str(raw_name or "").strip()
    if not txt or "\x00" in txt:
        return None
    odir = _office_dir().resolve()
    if os.path.isabs(txt):
        try:
            source = Path(txt)
            if source.is_symlink():
                return None
            cand = source.resolve()
            if not cand.is_relative_to(odir) or cand.name.startswith("."):
                return None
            if cand.suffix.lower() not in (".csv", ".xlsx", ".docx", ".md", ".txt"):
                return None
            stem = cand.stem.upper()
            if stem in _WIN_RESERVED_NAMES:
                return None
            return cand
        except Exception:
            return None
    if any(ch in txt for ch in "/\\:"):
        return None
    name = txt
    if not name or name in (".", "..") or name.startswith("."):
        return None
    stem, ext = os.path.splitext(name)
    if stem.upper() in _WIN_RESERVED_NAMES:
        return None
    if ext.lower() not in (".csv", ".xlsx", ".docx", ".md", ".txt"):
        return None
    candidate = odir / name
    return None if candidate.is_symlink() else candidate


def list_office_files() -> list[dict]:
    """Список таблиц и документов в data/office/."""
    odir = _office_dir()
    items = []
    for entry in sorted(odir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_symlink() or not entry.is_file() or entry.name.startswith("."):
            continue
        ext = entry.suffix.lower()
        if ext not in (".csv", ".xlsx", ".docx", ".md", ".txt"):
            continue
        st = entry.stat()
        kind = "sheet" if ext in (".csv", ".xlsx") else "doc"
        items.append({"name": entry.name, "path": str(entry), "kind": kind, "size": int(st.st_size)})
    return items


def _office_revision_token(revision: tuple[int, ...]) -> str:
    return ":".join(map(str, revision))


def read_office_document(raw_path: str) -> dict:
    """Load editable plain data or a read-only preview of a structured file."""
    p = _safe_office_path(raw_path)
    if p is None:
        return {"ok": False, "message": "Недопустимый путь или формат."}
    ext = p.suffix.lower()
    meta = {"ok": True, "name": p.name, "path": str(p), "read_only": ext in {".xlsx", ".docx"}}
    try:
        from noah.actions.office import _office_revision

        meta["revision"] = _office_revision_token(_office_revision(p))
        if ext == ".csv":
            import csv
            with p.open("r", encoding="utf-8-sig", newline="") as stream:
                rows = []
                for row in csv.reader(stream):
                    if len(rows) >= 1000 or len(row) > 100:
                        return {"ok": False, "message": "Таблица превышает лимит веб-редактора: 1000 строк × 100 столбцов."}
                    rows.append(row)
                return {**meta, "kind": "sheet", "rows": rows}
        if ext == ".xlsx":
            import openpyxl
            wb = openpyxl.load_workbook(p, read_only=True)
            try:
                rows = [["" if cell is None else str(cell) for cell in row]
                        for row in wb.active.iter_rows(max_row=min(wb.active.max_row or 200, 200),
                                                       max_col=min(wb.active.max_column or 40, 40), values_only=True)]
            finally:
                wb.close()
            return {**meta, "kind": "sheet", "rows": rows,
                    "message": "Предпросмотр активного листа: до 200 строк × 40 столбцов. Для правок используйте Office в Ное."}
        if ext == ".docx":
            from docx import Document
            doc = Document(p)
            text = "\n".join(paragraph.text for paragraph in doc.paragraphs)[:25000]
            return {**meta, "kind": "doc", "text": text,
                    "message": "Предпросмотр абзацев документа. Для правок используйте Office в Ное."}
        return {**meta, "kind": "doc", "text": p.read_text(encoding="utf-8")}
    except Exception as exc:
        return {"ok": False, "message": f"Ошибка чтения {p.name}: {type(exc).__name__}."}


def save_office_document(raw_path: str, *, rows: list | None = None, text: str | None = None,
                         revision: str | None = None) -> dict:
    """Atomically save plain documents and create new structured documents."""
    from noah.actions.office import _office_revision, _save_office_file

    p = _safe_office_path(raw_path)
    if p is None:
        return {"ok": False, "message": "Недопустимый путь или формат."}
    ext = p.suffix.lower()
    if ext in {".xlsx", ".docx"} and p.exists():
        return {"ok": False, "message": "Этот формат в веб-офисе доступен только для просмотра; исходный файл не изменён."}
    try:
        try:
            original = _office_revision(p)
        except FileNotFoundError:
            original = None
        expected = _office_revision_token(original) if original is not None else None
        if revision != expected:
            return {"ok": False, "message": "Файл уже существует или изменился; откройте его заново перед сохранением."}
        if ext in {".csv", ".xlsx"}:
            if not isinstance(rows, list) or any(not isinstance(row, list) for row in rows):
                return {"ok": False, "message": "Для таблицы передайте список строк."}
            if ext == ".csv":
                if len(rows) > 1000 or any(len(row) > 100 for row in rows):
                    return {"ok": False, "message": "Таблица превышает лимит веб-редактора: 1000 строк × 100 столбцов."}
                import csv
                from io import StringIO

                buf = StringIO(newline="")
                csv.writer(buf).writerows(rows)
                data = buf.getvalue().encode("utf-8")
                _save_office_file(str(p), lambda stream: stream.write(data), original=original,
                                  create_only=original is None)
            else:
                import openpyxl

                wb = openpyxl.Workbook()
                try:
                    for row in rows:
                        wb.active.append(row)
                    _save_office_file(str(p), wb.save, create_only=True)
                finally:
                    wb.close()
        else:
            if not isinstance(text, str):
                return {"ok": False, "message": "Для документа передайте текст."}
            if ext == ".docx":
                from docx import Document

                doc = Document()
                for line in text.splitlines():
                    doc.add_paragraph(line)
                _save_office_file(str(p), doc.save, create_only=True)
            else:
                data = text.encode("utf-8")
                _save_office_file(str(p), lambda stream: stream.write(data), original=original,
                                  create_only=original is None)
        return {"ok": True, "name": p.name, "path": str(p), "message": f"Файл «{p.name}» сохранён.",
                "read_only": ext in {".xlsx", ".docx"}, "revision": _office_revision_token(_office_revision(p))}
    except Exception as exc:
        return {"ok": False, "message": f"Ошибка записи {p.name}: {type(exc).__name__}."}


def stage_file_to_share(src_path: str | Path) -> dict:
    """Безопасно положить локальный файл на полку PairDrop (data/share/)."""
    import shutil as _shutil
    from tempfile import NamedTemporaryFile

    try:
        src = Path(str(src_path)).expanduser().resolve()
    except Exception:
        return {"ok": False, "error": "Некорректный путь к файлу."}
    if not src.is_file():
        return {"ok": False, "error": f"Файл не найден: {src.name}"}
    if src.name.lower() in _FORBIDDEN_STAGE_NAMES or src.suffix.lower() in _FORBIDDEN_STAGE_EXTS:
        return {"ok": False, "error": f"Файл «{src.name}» защищён политикой безопасности."}
    ok_name, clean_name, err = _safe_share_name(src.name)
    if not ok_name:
        return {"ok": False, "error": err}
    try:
        sz = int(src.stat().st_size)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    if sz > MAX_SHARE_BYTES:
        return {"ok": False, "error": f"Файл «{src.name}» больше лимита {MAX_SHARE_BYTES // (1024 * 1024)} МБ."}

    sdir = _share_dir()
    dest = sdir / clean_name

    full = {"ok": False, "error": f"Полка обмена заполнена (лимит {MAX_SHARE_FILES} файлов)."}
    temporary = None
    try:
        if shelf_at_capacity(dest, MAX_SHARE_FILES):
            return full
        if src != dest:
            with NamedTemporaryFile(dir=sdir, prefix=".stage-", delete=False) as stream:
                temporary = Path(stream.name)
            _shutil.copy2(src, temporary)
            sz = temporary.stat().st_size
            if sz > MAX_SHARE_BYTES:
                return {"ok": False, "error": f"Файл «{src.name}» больше лимита {MAX_SHARE_BYTES // (1024 * 1024)} МБ."}
            with _SHARE_WRITE_LOCK:
                if shelf_at_capacity(dest, MAX_SHARE_FILES):
                    return full
                temporary.replace(dest)
                temporary = None
    except OSError as exc:
        return {"ok": False, "error": f"Не удалось поместить файл на полку: {exc}"}
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return {"ok": True, "name": clean_name, "path": str(dest), "size": sz}


def remove_shared_file(raw_name: str) -> dict:
    """Удалить файл с полки обмена data/share/."""
    ok_name, clean_name, err = _safe_share_name(raw_name)
    if not ok_name:
        return {"ok": False, "error": err}
    dest = _share_dir() / clean_name
    if not dest.is_file():
        return {"ok": False, "error": f"Файл «{clean_name}» не найден на полке."}
    try:
        dest.unlink()
        return {"ok": True, "name": clean_name}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}



# ---------------------------------------------------------------- авто-спаривание NoahMobile
def lan_ip_candidates() -> list[str]:
    """Определить локальные IPv4-адреса ПК в домашней сети (без внешнего трафика)."""
    found: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0] or "").strip()
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in found:
                found.append(ip)
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = str(s.getsockname()[0] or "").strip()
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in found:
                found.insert(0, ip)
    except OSError:
        pass
    return found or ["127.0.0.1"]


def effective_remote_port(cfg: dict) -> int:
    """Prefer the bound listener over pending settings in this process."""
    with _STATE_LOCK:
        server = _ACTIVE_SERVER
        if server is not None and server._http is not None:
            return server.port
    return int((cfg.get("remote") or {}).get("port") or DEFAULT_PORT)


def build_mobile_connect_uri(
    *,
    lan_host: str = "",
    port: int | None = None,
    token: str = "",
    relay_url: str = "",
    relay_key: str = "",
    node_id: str = "default",
    device_id: str = "",
    tg_token: str = "",
    tg_chat_id: str = "",
    mode: str = "auto",
) -> str:
    """Собрать ссылку noah://connect?... для 1-кликовой настройки NoahMobile.apk."""
    try:
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
    except Exception:
        cfg = {}
    rem = cfg.get("remote") or {}
    rc = rem.get("relay") or {}
    tg = cfg.get("telegram") or {}

    use_port = int(port or effective_remote_port(cfg))
    ip = str(lan_host or "").strip() or lan_ip_candidates()[0]
    from ipaddress import IPv6Address

    try:
        IPv6Address(ip[1:-1] if ip.startswith("[") and ip.endswith("]") else ip)
    except ValueError:
        # Explicit host:port (including [IPv6]:port) takes precedence.
        lan_addr = ip if ":" in ip else f"{ip}:{use_port}"
    else:
        lan_addr = f"[{ip.strip('[]')}]:{use_port}"

    tok = str(token or "").strip()
    if not tok:
        with _STATE_LOCK:
            srv = _ACTIVE_SERVER
        if srv is not None:
            tok = str(srv.state._token or "").strip()
    if not tok:
        try:
            from noah.hub import _TOKEN
            tok = str(_TOKEN or "").strip()
        except Exception:
            tok = ""

    raw_relay = str(relay_url or rc.get("url") or "").strip()
    if raw_relay:
        try:
            from noah.remote.relay_client import relay_http_base_url
            raw_relay = relay_http_base_url(raw_relay) or raw_relay
        except Exception:
            pass

    params: list[tuple[str, str]] = [("mode", str(mode or "auto").strip() or "auto")]
    if lan_addr:
        params.append(("lan", lan_addr))
    if raw_relay:
        params.append(("relay", raw_relay))
    if tok:
        params.append(("token", tok))
    rkey = str(relay_key or rc.get("client_key") or "").strip()
    if rkey:
        params.append(("relay_key", rkey))
    nid = str(node_id or rc.get("node_id") or "default").strip() or "default"
    if nid and nid != "default":
        params.append(("node", nid))
    if str(device_id or "").strip():
        params.append(("device", str(device_id).strip()))
    tgt = str(tg_token or tg.get("bot_token") or "").strip()
    tgc = str(tg_chat_id or tg.get("chat_id") or "").strip()
    if tgt and tgc:
        params.append(("tg_token", tgt))
        params.append(("tg_chat", tgc))
    return "noah://connect?" + urlencode(params)


# ---------------------------------------------------------------- управление релеем
def get_relay_status() -> dict:
    """Текущий статус исходящего VPS-релей туннеля."""
    with _STATE_LOCK:
        rel = _ACTIVE_RELAY
    if rel is not None:
        st = rel.status()
        st["enabled"] = True
        return st
    try:
        from noah.config import load as load_cfg
        from noah.remote.relay_client import extract_relay_host, relay_http_base_url, relay_ws_url
        cfg = (load_cfg() or {}).get("remote") or {}
        rc = cfg.get("relay") or {}
        url = str(rc.get("url") or "").strip()
        sec = str(rc.get("secret") or "").strip()
        return {
            "enabled": bool(rc.get("enabled", False)),
            "configured": bool(url and sec),
            "connected": False,
            "ws_url": relay_ws_url(url),
            "public_url": relay_http_base_url(url),
            "node_id": str(rc.get("node_id") or "default"),
            "host": extract_relay_host(url),
            "host_allowed": False,
            "last_error": "",
            "last_connected_ts": 0.0,
            "requests_proxied": 0,
            "bytes_rx": 0,
            "bytes_tx": 0,
        }
    except Exception:
        return {"enabled": False, "configured": False, "connected": False}


def configure_relay(
    *,
    enabled: bool = True,
    url: str = "",
    secret: str = "",
    node_id: str = "default",
    trusted_devices: list[str] | None = None,
    require_trusted_device: bool = False,
    client_key: str = "",
    local_port: int | None = None,
    local_token: str = "",
) -> dict:
    """Запустить, перенастроить или остановить исходящий VPS-туннель."""
    global _ACTIVE_RELAY
    from noah.remote.relay_client import RelayTunnelClient

    with _STATE_LOCK:
        srv = _ACTIVE_SERVER
        prev = _ACTIVE_RELAY

    port = int(local_port or (srv.port if srv is not None else DEFAULT_PORT))
    tok = str(local_token or (srv.state._token if srv is not None else "")).strip()
    if not tok:
        try:
            from noah.hub import _TOKEN
            tok = _TOKEN
        except Exception:
            tok = ""

    if not enabled or not str(url or "").strip() or not str(secret or "").strip():
        if prev is not None:
            prev.stop()
        with _STATE_LOCK:
            _ACTIVE_RELAY = None
        return get_relay_status()

    if prev is not None:
        prev.stop()

    client = RelayTunnelClient(
        url=url,
        secret=secret,
        node_id=node_id or "default",
        local_port=port,
        local_token=tok,
        trusted_devices=list(trusted_devices or []),
        require_trusted_device=require_trusted_device,
        client_key=client_key,
        mobile_pairing=srv.state.mobile_pairing if srv is not None and srv.port == port else None,
    )
    client.start()
    with _STATE_LOCK:
        _ACTIVE_RELAY = client
    return client.status()


def push_mobile_event(event: dict) -> bool:
    """Отправить push-событие в локальный буфер и на подключённые через VPS мобильные клиенты."""
    with _STATE_LOCK:
        srv = _ACTIVE_SERVER
        rel = _ACTIVE_RELAY
    if srv is not None:
        srv.state.push_event(event)
    if rel is not None and rel.connected:
        return bool(rel.push_event(event))
    return False




# Регистрация хуков remote_live (разрыв циклов remote <-> sync/bridge).
from noah import remote_live as _remote_live  # noqa: E402

_remote_live._push_hook = push_mobile_event
_remote_live._relay_hook = get_relay_status

class _RemoteState:
    """Состояние мобильного ассистента: шина + ожидание ответа + привычки + confirm."""

    def __init__(self, bus_url: str, token: str):
        self.bus = BusClient(bus_url, "remote", on_message=self._on_bus)
        self._pending: dict[str, dict] = {}
        self._confirms: dict[str, dict] = {}
        self._confirm_list_wait: dict[str, dict] = {}
        self._events: collections.deque = collections.deque(maxlen=80)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._token = token
        self.heavy_request_scope = object()
        self.mobile_pairing = MobilePairing()
        from noah.remote.screen_rtc import ScreenRTC
        self.screen_rtc = ScreenRTC()
        self.usage = UsageTracker(mind=None)
        self._profile = device_profile()

    def set_device_profile(self, profile: dict) -> None:
        self._profile = profile

    def start(self) -> None:
        self.bus.start()
        for _ in range(50):
            if self.bus.connected:
                break
            time.sleep(0.1)
        self._ready.set()

    def stop(self) -> None:
        self.bus.stop()

    def push_event(self, ev: dict) -> None:
        item = dict(ev or {})
        item.setdefault("ts", round(time.time(), 3))
        with self._lock:
            self._events.append(item)

    def events_since(self, since_ts: float = 0.0) -> list[dict]:
        with self._lock:
            return [dict(e) for e in self._events if float(e.get("ts") or 0) > since_ts]

    def _on_bus(self, msg: dict) -> None:
        mtype = str(msg.get("type", ""))
        if mtype == "chat.assistant":
            rid = str(msg.get("rid", ""))
            with self._lock:
                pend = self._pending.get(rid)
            if pend is not None:
                pend["msg"] = msg
                pend["done"].set()
            ev = {"type": "chat.assistant", "text": str(msg.get("text") or ""), "rid": rid}
            self.push_event(ev)
            try:
                with _STATE_LOCK:
                    rel = _ACTIVE_RELAY
                if rel is not None and rel.connected:
                    rel.push_event(ev)
            except Exception:
                pass
        elif mtype == "action.confirm_request":
            req_id = str(msg.get("id") or "")
            if req_id:
                entry = {
                    "id": req_id,
                    "action": str(msg.get("action") or ""),
                    "title": str(msg.get("title") or ""),
                    "details": list(msg.get("details") or []),
                    "ts": round(time.time(), 2),
                }
                with self._lock:
                    self._confirms[req_id] = entry
                self.push_event({"type": "action.confirm_request", **entry})
                try:
                    with _STATE_LOCK:
                        rel = _ACTIVE_RELAY
                    if rel is not None and rel.connected:
                        rel.push_event({"type": "action.confirm_request", **entry})
                except Exception:
                    pass
        elif mtype == "action.confirm_response":
            req_id = str(msg.get("id") or "")
            with self._lock:
                self._confirms.pop(req_id, None)
        elif mtype == "action.confirm_list":
            rid = str(msg.get("rid") or "")
            with self._lock:
                waiter = self._confirm_list_wait.get(rid)
            if waiter is not None:
                waiter["items"] = list(msg.get("items") or [])
                waiter["done"].set()
        elif mtype == "notify.show":
            self.push_event({
                "type": "notify.show",
                "title": str(msg.get("title") or "Уведомление"),
                "text": str(msg.get("text") or ""),
            })

    def list_confirms(self) -> list[dict]:
        if self.bus.connected:
            rid = f"cl_{int(time.time() * 1000)}"
            ev = threading.Event()
            with self._lock:
                self._confirm_list_wait[rid] = {"done": ev, "items": []}
            self.bus.send({"type": "action.confirm_list", "rid": rid})
            if ev.wait(1.0):
                with self._lock:
                    w = self._confirm_list_wait.pop(rid, {})
                return list(w.get("items") or [])
            with self._lock:
                self._confirm_list_wait.pop(rid, None)
        with self._lock:
            return list(self._confirms.values())

    def resolve_confirm(self, req_id: str, approved: bool, remember: bool = False) -> dict:
        rid = str(req_id or "").strip()
        if not rid:
            return {"ok": False, "error": "Укажите id подтверждения."}
        with self._lock:
            existed = self._confirms.pop(rid, None) is not None
        if self.bus.connected:
            self.bus.send({
                "type": "action.confirm_response",
                "id": rid,
                "approved": bool(approved),
                "remember": bool(remember),
            })
            return {"ok": True, "id": rid, "approved": bool(approved), "sent": True}
        return {"ok": existed, "id": rid, "approved": bool(approved), "sent": False}

    def send_mind(self, action: str, **kw) -> dict:
        """Команда в Разум через шину (общая память ПК + телефон)."""
        self.bus.send({"type": "mind", "content": {"action": action, **kw}})
        return {"status": "sent"}

    def record_usage(self, kind: str, detail: str = "") -> dict:
        """Записать привычку телефонного использования и сбросить в Разум."""
        self.usage.record(kind, detail)
        st = self.usage._flush_if_due(force=True)
        if st.get("ok"):
            report = st.get("report", "")
            self.send_mind("reflection_add", kind="mobile_usage",
                           title="Мобильное использование", body=report)
            self.send_mind("remember_mobile",
                           content=f"Привычки на телефоне: {report}",
                           topic="мобильные привычки", kind="привычка",
                           importance=2, source="самосовершенствование")
            return st
        return {"ok": False, "buffered": self.usage.stats()["buffered"]}

    def ask_chat(self, text: str, rid: str, session_id: str = "") -> dict:
        """Отправить чат и подождать ответа (с тайм-аутом)."""
        sid_clean = str(session_id or "").strip()
        rid_clean = str(rid or "").strip() or f"mob-{int(time.time() * 1000)}"
        if sid_clean and self.bus.connected:
            self.bus.send({"type": "chat.open_session", "session": sid_clean, "switch": True})
        done = threading.Event()
        with self._lock:
            self._pending[rid_clean] = {"done": done, "msg": None}
        chat_pkt: dict = {"type": "chat.user", "text": text, "rid": rid_clean,
                          "channel": "mobile"}
        if sid_clean:
            chat_pkt["session"] = sid_clean
        self.bus.send(chat_pkt)
        if done.wait(CHAT_WAIT_S):
            with self._lock:
                p = self._pending.pop(rid_clean, {})
            m = p.get("msg") or {}
            if m.get("type") == "chat.assistant":
                answer = str(m.get("text", ""))
                max_chars = int(self._profile.get("max_chars", 900))
                if self._profile.get("concise") and len(answer) > max_chars:
                    answer = answer[:max_chars].rstrip() + "…"
                msg_ok = (
                    bool(m.get("ok", True))
                    and not bool(m.get("cancelled", False))
                    and not answer.lstrip().startswith("[ОШИБКА]")
                )
                return {"ok": msg_ok, "answer": answer,
                        "brain": m.get("brain", ""),
                        "session": m.get("session", sid_clean),
                        "device": self._profile.get("device", "")}
            return {"ok": False, "answer": ""}
        with self._lock:
            self._pending.pop(rid_clean, None)
        return {"ok": False, "answer": "Ной не ответил за 30 с — проверьте, что ядро работает."}

    def run_action(self, name: str, args: dict, confirmed: bool) -> str:
        """Выполнить действие через центральный registry authorization gate."""
        act = REGISTRY.get(str(name))
        if act is None:
            return f"Неизвестное действие: {name}"
        safe_args = args if isinstance(args, dict) else {}
        try:
            from noah.actions import effective_risk, execute
            from noah.config import load as load_config
            cfg = load_config(strict_policy=True)
            if not isinstance(cfg, dict):
                raise ValueError("Invalid action permissions")
            risk = effective_risk(str(name), safe_args, cfg)
        except Exception:
            return "Политика разрешений недоступна; действие не запущено."
        if risk == "deny":
            return f"Действие «{name}» запрещено настройками разрешений пользователя."
        if risk == "confirm" and confirmed is not True:
            return (f"Действие «{name}» требует подтверждения — нажмите "
                    "подтверждение на телефоне (confirmed).")
        return str(execute(str(name), safe_args, confirmed=confirmed is True))


def _derive_app_preview_token(token: str) -> str:
    """Узкий токен превью /app/, не дающий доступа к /api/* и мастер-токену."""
    import hashlib
    import hmac

    if not token:
        return ""
    return hmac.new(
        str(token).encode("utf-8"),
        b"noah-app-preview-v1",
        hashlib.sha256,
    ).hexdigest()[:32]


def _inject_ptok_into_app_html(raw_html: str, ptok: str) -> str:
    """Пробросить ?ptok=... в относительные href/src при показе в sandboxed iframe."""
    qtok = quote(ptok, safe="")

    def _repl(m: re.Match) -> str:
        attr, qch, val = m.group(1), m.group(2), m.group(3)
        low = val.strip().lower()
        if (
            not val
            or low.startswith(("http://", "https://", "//", "data:", "blob:", "javascript:", "mailto:", "#"))
            or val.startswith("/")
        ):
            return m.group(0)
        sep = "&" if "?" in val else "?"
        if "#" in val:
            base, frag = val.split("#", 1)
            new_val = f"{base}{sep}ptok={qtok}#{frag}"
        else:
            new_val = f"{val}{sep}ptok={qtok}"
        return f"{attr}={qch}{new_val}{qch}"

    return re.sub(r"""\b(href|src)\s*=\s*(["'])([^"']+)\2""", _repl, raw_html, flags=re.IGNORECASE)


_REMOTE_ICONS = {
    "previous": '<path d="M5 5v14m14-14-11 7 11 7z"/>',
    "play-pause": '<path d="M4 5v14l9-7zM16 6v12m4-12v12"/>',
    "next": '<path d="M19 5v14M5 5l11 7-11 7z"/>',
    "volume-down": '<path d="M3 9h4l5-4v14l-5-4H3zM16 12h5"/>',
    "volume-up": '<path d="M3 9h4l5-4v14l-5-4H3zM16 12h5m-2.5-2.5v5"/>',
    "mute": '<path d="M3 9h4l5-4v14l-5-4H3zM16 9l5 6m0-6-5 6"/>',
    "music": '<path d="M9 18V5l11-2v13M9 8l11-2"/><ellipse cx="6" cy="18" rx="3" ry="2"/><ellipse cx="17" cy="16" rx="3" ry="2"/>',
    "refresh": '<path d="M20 9a8 8 0 0 0-14-3L3 9m0-5v5h5m-4 6a8 8 0 0 0 14 3l3-3m0 5v-5h-5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "file": '<path d="M6 2h8l5 5v15H6zM14 2v6h5M9 13h7m-7 4h7"/>',
    "upload": '<path d="M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6"/>',
    "download": '<path d="M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    "send": '<path d="m22 2-7 20-4-9-9-4 20-7zM11 13 22 2"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3m4 0-1 15H6L5 6m5 4v7m4-7v7"/>',
    "more": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
}


def _remote_icon(name: str) -> str:
    return ('<svg class="remoteIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" '
            'aria-hidden="true" focusable="false">' + _REMOTE_ICONS[name] + '</svg>')


def _mobile_orb_style() -> str:
    # Keep the art inline so LAN, relay and Android use the same rendering.
    try:
        data = (Path(__file__).resolve().parents[2] / "assets/noah-mobile-orb.webp").read_bytes()
    except OSError:
        return ""
    return "--mobile-orb-art:url(data:image/webp;base64," + base64.b64encode(data).decode("ascii") + ");"


def _html_page(token: str, *, paired: bool = False, transport: dict | None = None) -> str:
    """Полностью автономный мобильный клиент (работает по LAN, через VPS и внутри NoahMobile.apk)."""
    transport_json = json.dumps(transport or {}, ensure_ascii=True).replace("<", "\\u003c")
    paired_style = (
        ".tabs button:not(#tab-btn-chat):not(#tab-btn-sync):not(#tab-btn-share),"
        "#sync-tab .card:not(:first-child),#sync-tab .card:first-child > .row{display:none}"
    ) if paired else ""
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#070b12">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" type="image/svg+xml" href="/icon.svg">
<title>Ассистент Ной</title>
<style>
:root{{--bg:#070b12;--bg2:#0d1522;--fg:#f1f5f9;--muted:#94a3b8;--acc:#06b6d4;--acc2:#38bdf8;--cyan:#67e8f9;--card:rgba(13,21,34,.88);--border:rgba(56,189,248,.18);--ok:#34d399;--warn:#fbbf24;--bad:#f87171}}
*{{box-sizing:border-box;-webkit-tap-highlight-color:transparent}}
body{{margin:0 auto;font-family:system-ui,-apple-system,Segoe UI,Inter,Arial,sans-serif;background:radial-gradient(circle at 88% -5%,rgba(6,182,212,.18),transparent 42%),radial-gradient(circle at 8% 18%,rgba(79,70,229,.16),transparent 38%),var(--bg);color:var(--fg);padding:12px 12px 24px;max-width:860px;min-height:100vh}}
.topbar{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px}}
h1{{font-size:20px;background:linear-gradient(120deg,#f1f5f9,#a5f3fc,#818cf8);-webkit-background-clip:text;-webkit-text-fill-color:transparent;margin:2px 0;letter-spacing:.2px;font-weight:800}}
.hdrTools{{display:flex;align-items:center;gap:6px;flex-wrap:wrap}}
.badge{{display:inline-flex;align-items:center;gap:5px;padding:5px 11px;border-radius:999px;font-size:11.5px;font-weight:700;cursor:pointer;border:1px solid rgba(52,211,153,.38);background:rgba(52,211,153,.13);color:#6ee7b7;transition:.15s}}
.badge:hover{{transform:translateY(-1px)}}
.badge.warn{{border-color:rgba(251,191,36,.45);background:rgba(251,191,36,.15);color:#fde68a}}
.statusRow{{display:flex;align-items:center;gap:7px;margin:2px 0 10px}}
.dot{{width:8px;height:8px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok);flex-shrink:0}}
#status{{font-size:12px;color:var(--muted)}}
.tabs{{display:flex;gap:6px;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;-webkit-overflow-scrolling:touch;margin-bottom:12px;padding-bottom:2px}}
.tabs::-webkit-scrollbar{{display:none}}
.tabs button{{flex:0 0 auto;padding:8px 13px;border-radius:11px;border:1px solid var(--border);background:var(--card);color:var(--fg);cursor:pointer;font-size:12.5px;font-weight:500;white-space:nowrap;transition:.15s}}
.tabs button:hover{{border-color:rgba(56,189,248,.48);background:rgba(23,34,53,.92)}}
.tabs button.active{{background:linear-gradient(135deg,var(--acc),#4f46e5);color:#ffffff;border-color:rgba(103,232,249,.65);font-weight:700;box-shadow:0 4px 14px rgba(6,182,212,.28)}}
.card{{background:var(--card);backdrop-filter:blur(12px);border:1px solid var(--border);border-radius:16px;padding:14px;margin-bottom:12px;box-shadow:0 8px 26px rgba(0,0,0,.32),inset 0 1px 0 rgba(255,255,255,.04)}}
.row{{display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;align-items:center}}
input[type=text],textarea,select{{padding:9px 12px;border-radius:11px;border:1px solid var(--border);background:rgba(9,14,24,.92);color:var(--fg);font-size:14px;transition:border-color .15s}}
input[type=text]:focus,textarea:focus,select:focus{{outline:none;border-color:var(--acc2);box-shadow:0 0 0 2px rgba(6,182,212,.22)}}
#chat input{{flex:1;padding:12px 15px;border-radius:22px;border:1px solid var(--border);background:rgba(9,14,24,.94);color:var(--fg);font-size:15.5px;min-width:150px}}
#chat button.sendBtn{{padding:11px 17px;border:0;border-radius:22px;background:linear-gradient(135deg,var(--acc),#4f46e5);color:#ffffff;cursor:pointer;font-size:15px;font-weight:700;box-shadow:0 4px 14px rgba(6,182,212,.32)}}
#mic{{background:rgba(6,182,212,.14)!important;color:var(--acc2)!important;font-size:18px;border:1px solid var(--border)!important;border-radius:50%;width:42px;height:42px;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;padding:0!important}}
#log{{margin-top:10px;font-size:14.5px;line-height:1.52;word-break:break-word;max-height:46vh;overflow-y:auto;display:flex;flex-direction:column;gap:8px;padding-right:2px}}
#log .me{{align-self:flex-end;max-width:86%;color:#f1f5f9;background:linear-gradient(135deg,rgba(6,182,212,.28),rgba(79,70,229,.26));border:1px solid rgba(56,189,248,.42);padding:9px 13px;border-radius:16px 16px 4px 16px;text-align:left}}
#log .noah{{align-self:flex-start;max-width:92%;color:var(--fg);background:rgba(13,21,34,.94);border:1px solid rgba(56,189,248,.20);border-left:3px solid var(--acc);padding:10px 13px;border-radius:14px 16px 16px 4px}}
#log .sys{{opacity:.8;font-size:12px;text-align:center;margin:2px auto;padding:4px 10px;background:rgba(255,255,255,.04);border-radius:99px}}
#log .typing{{align-self:flex-start;font-size:13px;color:var(--acc2);background:rgba(6,182,212,.10);border:1px dashed rgba(56,189,248,.35);padding:7px 12px;border-radius:12px;animation:pulse 1.2s ease-in-out infinite}}
@keyframes pulse{{0%,100%{{opacity:.55}}50%{{opacity:1}}}}
#quick{{display:flex;flex-wrap:wrap;gap:7px}}
#quick button,.pill{{padding:7px 13px;border:1px solid var(--border);border-radius:18px;background:rgba(15,23,42,.92);color:var(--fg);cursor:pointer;font-size:12.5px;font-weight:500;transition:.14s}}
#quick button:hover,.pill:hover{{border-color:rgba(56,189,248,.52);background:rgba(23,34,53,.95)}}
#mobileScreen{{margin-top:14px;padding-top:12px;border-top:1px solid var(--border)}}
#mobileScreenNote,#mobileScreenRevoked{{color:var(--muted);font-size:12.5px;line-height:1.45;margin-top:8px}}
#mobileLiveVideo{{display:block;margin:10px 0 0;border-radius:12px}}
#mobileLiveVideo.hidden{{display:none}}
#mobileInputText{{min-width:0;flex:1}}
#mobileScreen button:disabled{{opacity:.5;cursor:default}}
.pill.acc{{background:linear-gradient(135deg,var(--acc),#4f46e5);color:#ffffff;border-color:rgba(103,232,249,.55);font-weight:700}}
.pill.ok{{background:var(--ok);color:#06231a;border-color:var(--ok);font-weight:700}}
.pill.danger{{background:#dc2626;color:#fff;border-color:#ef4444;font-weight:600}}
#memory{{font-size:13px;color:var(--muted)}}
iframe.preview{{width:100%;height:340px;border:1px solid var(--border);border-radius:12px;background:#070b12;margin-top:8px}}
.act{{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 0;border-bottom:1px solid rgba(56,189,248,.12)}}
.act b{{font-size:13px;font-weight:600}}
.act span{{font-size:11.5px;color:var(--muted)}}
.act button{{padding:6px 12px;border:0;border-radius:9px;background:linear-gradient(135deg,var(--acc),#4f46e5);color:#ffffff;cursor:pointer;font-size:12px;font-weight:600}}
.act button.danger{{background:#dc2626;color:#fff}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin-top:8px}}
.statbox{{background:rgba(11,10,20,.88);border:1px solid var(--border);border-top:2px solid rgba(139,92,246,.45);border-radius:12px;padding:10px 11px;font-size:12px}}
.statbox b{{display:block;font-size:15.5px;color:var(--acc2);margin-top:3px}}
.tag{{display:inline-block;padding:2px 7px;border-radius:6px;font-size:10.5px;font-weight:700;margin-right:6px}}
.tag.base{{background:rgba(56,189,248,.16);color:#7dd3fc}}
.tag.auto{{background:rgba(52,211,153,.16);color:#6ee7b7}}
.tag.custom{{background:rgba(167,139,250,.22);color:#ddd6fe}}
#confirmBanner{{background:rgba(59,30,10,.92);border:1px solid var(--warn);border-radius:14px;padding:11px;margin-bottom:10px}}
.remoteIcon{{width:17px;height:17px;flex:none;vertical-align:middle}}
.shareActions{{display:flex;flex-wrap:wrap;gap:6px}}
.iconLabel{{display:inline-flex;align-items:center;justify-content:center;gap:5px}}
.mobileHero,.mobileMenu,.mobileNavIcon,.mobileSendIcon,.mobileMicIcon,.mobileChatOptions,.deckIntro,.deckMediaMark,.shareIntro{{display:none}}
@media (max-width: 600px){{
  :root{{--fg:#f5f5ff;--muted:#a6adc8;--border:#8795dc44;--acc2:#afbaff}}
  body{{margin:0;max-width:none;padding:calc(16px + env(safe-area-inset-top)) 14px calc(90px + env(safe-area-inset-bottom));
    background:radial-gradient(ellipse at 50% 29%,#253668 0%,transparent 44%),linear-gradient(160deg,#0b1020,#111a30 60%,#0b1020);min-height:100dvh}}
  .topbar{{display:flex;flex-wrap:nowrap;padding:15px 16px;margin:0 0 14px;border-radius:23px;
    background:linear-gradient(150deg,#1e2439,#151b2c);border:1px solid #788bd653;
    box-shadow:0 5px 0 #30407763,0 9px 22px #05071397,inset 0 1px 0 #b6c4ff22}}
  .topbar h1{{font-size:34px;line-height:1.1;letter-spacing:-.04em;background:none;-webkit-text-fill-color:#fff;color:#fff}}
  .desktopTitle,.hdrTools,.statusRow{{display:none}}
  .mobileMenu{{display:flex;align-items:center;gap:7px}}
  .mobileStatus{{color:#def8e6;background:#24513e;border:1px solid #427951;border-radius:999px;padding:5px 9px;font-size:12px;white-space:nowrap}}
  .mobileStatus:not([data-connected="true"]){{background:#343b55;border-color:#67708d;color:#e0e6fb}}
  .mobileMenu button,.mobileTools summary{{color:#c0c9e8;background:#242e49;border:1px solid #8192cb50;border-radius:12px;cursor:pointer}}
  .mobileMenu button{{width:34px;height:34px;font-size:19px}}
  .topbar.tools-open{{flex-wrap:wrap}}
  .topbar.tools-open .hdrTools{{display:flex;flex-basis:100%}}
  .tabs{{position:fixed;z-index:10;left:0;right:0;bottom:0;margin:0;gap:9px;padding:8px 14px calc(8px + env(safe-area-inset-bottom));
    background:#151a2a;border-top:1px solid #8593d55e;box-shadow:0 -4px 20px #7b85e326;overflow:visible}}
  .tabs button{{display:none;flex:1 1 0;min-width:0;min-height:57px;padding:5px 2px;border-radius:18px;
    background:transparent;border:1px solid transparent;font-size:13px;color:#b0b7d1}}
  .tabs #tab-btn-chat,.tabs #tab-btn-share,.tabs #tab-btn-deck,.tabs #tab-btn-sync.paired-main{{display:grid;justify-items:center;align-content:center;gap:3px}}
  .tabs button.active{{background:linear-gradient(150deg,#384f93,#323c71);color:#fff;border-color:#94a8ff89;
    box-shadow:inset 0 0 10px #b4c0ff35,0 0 15px #6b81fa42}}
  .mobileNavIcon,.mobileSendIcon{{display:block;width:22px;height:22px}}
  .desktopNavLabel,.desktopSendLabel,.desktopMicLabel{{display:none}}
  .mobileMicIcon{{display:block;width:20px;height:20px}}
  .topbar.tools-open .mobileChatOptions{{display:inline-block}}
  .tabs.tools-open{{flex-wrap:wrap}}
  .tabs.tools-open button{{display:grid;justify-items:center;align-content:center;gap:3px;flex-basis:29%;white-space:normal}}
  .card{{background:linear-gradient(150deg,#1c2439,#141a2a);border-radius:19px;backdrop-filter:none;
    box-shadow:0 6px 16px #0507129c,inset 0 0 10px #8ea3ff12}}
  .mobileHero{{display:grid;justify-items:center;gap:12px;margin:22px 0 20px;color:#c2cbed;font-size:19px;font-weight:600}}
  .mobileOrb{{display:block;position:relative;width:clamp(104px,33vw,145px);aspect-ratio:1;border-radius:50%;
    border:1px solid #c0c7ff;background:var(--mobile-orb-art,none) center / cover,radial-gradient(ellipse at 27% 20%,#d1daff 0%,#747dc5 7%,transparent 27%),
    radial-gradient(ellipse at 54% 61%,#151e53 22%,transparent 50%),
    conic-gradient(from 25deg,#0c1234,#293a8b,#8d8ffb,#26336e,#338cb1,#252b67,#0c1234);
    box-shadow:inset 0 0 0 3px #879de06d,inset 0 0 20px #040822,0 0 22px #95aaff7a,0 13px 27px #010414b0}}
  .mobileOrb::after{{content:'';position:absolute;inset:6% 10% 57%;border-radius:50%;
    border-top:2px solid #dbe4ffbb;transform:rotate(-24deg);background:linear-gradient(#acc2ff35,transparent)}}
  #chat-tab:not(.hidden){{display:flex;flex-direction:column;min-height:calc(100dvh - 181px - env(safe-area-inset-top) - env(safe-area-inset-bottom))}}
  #chat{{display:flex;flex:1;flex-direction:column;padding:0;border:0;margin-bottom:0;background:none;box-shadow:none}}
  #chat > .chatHeader{{display:none!important}}
  .mobileTools .chatHeader{{margin:10px 0}}
  #log{{flex:1;max-height:44dvh;margin:0 0 auto;gap:18px;padding:4px 1px 13px 0}}
  #log .me,#log .noah{{white-space:pre-line;padding:13px 14px;border-radius:17px;box-shadow:0 4px 12px #0609159c,inset 0 0 8px #90a3ff20}}
  #log .me{{background:linear-gradient(150deg,#273759,#1d2948);border:1px solid #7b8bd56b;font-weight:650}}
  #log .noah{{margin-left:33px;max-width:calc(100% - 36px);position:relative;background:#181e30;border:1px solid #8999ec63}}
  #log .noah::before{{content:'';position:absolute;left:-34px;top:2px;width:24px;aspect-ratio:1;border-radius:50%;
    background:var(--mobile-orb-art,none) center / cover,radial-gradient(circle at 30% 25%,#d5e0ff,#455bb6 28%,#121842 57%,#778ceb);box-shadow:0 0 9px #6f8fea77}}
  #chat .composer{{flex-wrap:nowrap;gap:7px;margin-top:12px;padding:6px 7px;border:1px solid #8795dc65;border-radius:32px;
    background:#171c2d;box-shadow:0 6px 20px #040714a0,inset 0 0 9px #8d9fff22}}
  #chat input#q{{min-width:0;width:0;padding:8px;border:0;border-radius:16px;background:transparent;font-size:16px}}
  #chat button.sendBtn,#mic{{display:grid;place-items:center;flex:none;width:44px;height:44px;padding:0;border-radius:50%}}
  #chat button.sendBtn{{background:linear-gradient(135deg,#6f84fa,#574bd3)}}
  .mobileTools[open]{{margin-top:12px}}
  .mobileTools summary{{display:none}}
  .deckIntro{{display:block;margin:19px 2px 13px}}
  .deckIntro h2{{font-size:25px;letter-spacing:-.035em;margin:0 0 4px}}
  .deckIntro p{{margin:0;color:var(--muted);font-size:13px}}
  .deckMedia{{background:radial-gradient(ellipse at 15% 5%,#343c70,transparent 65%),linear-gradient(160deg,#232c4e,#141a2e)}}
  .deckMediaStatus{{display:flex;align-items:center;gap:12px;padding:12px 0 4px}}
  .deckMediaMark{{display:grid;place-items:center;flex:none;width:42px;height:42px;border-radius:13px;
    font-size:24px;background:#323f73;border:1px solid #94a8ff70;color:#cbd4ff;box-shadow:0 0 13px #7888e245}}
  #deckMediaTrack{{margin:0!important;overflow-wrap:anywhere;font-weight:650}}
  .deckMediaButtons{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}}
  #deck-tab .pill{{min-height:44px;padding:6px 8px;line-height:1.2}}
  #deck-tab .deckMediaButtons .pill{{display:grid;justify-items:center;align-content:center;gap:4px;min-height:62px;
    border-radius:13px;background:#1a243e}}
  .deckMediaButtons .remoteIcon,.deckMediaMark .remoteIcon{{width:21px;height:21px}}
  .mobileMenu button{{display:grid;place-items:center}}
  #deck-tab .deckMediaButtons .acc{{background:linear-gradient(135deg,#5268cf,#4e45ac)}}
  .deckTaskForm{{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:7px}}
  #deckTaskInput{{min-width:0;width:100%;font-size:16px}}
  #deckTasksList .act > div{{min-width:0;overflow-wrap:anywhere}}
  #deckTasksList .act button{{min-height:44px;flex:none}}
  .shareIntro{{display:block;margin:19px 2px 13px}}
  .shareIntro h2{{font-size:25px;letter-spacing:-.035em;margin:0 0 4px}}
  .shareIntro p{{margin:0;color:var(--muted);font-size:13px}}
  .shareControls{{display:grid;grid-template-columns:minmax(0,1fr) auto}}
  #shareFile{{grid-column:1 / -1;width:100%;min-width:0;color:var(--muted);background:#11182b;
    border:1px solid var(--border);border-radius:13px;padding:5px;overflow:hidden}}
  #shareFile::file-selector-button{{min-height:44px;margin-right:7px;padding:6px 9px;
    border:1px solid var(--border);border-radius:10px;color:var(--fg);background:#263555}}
  #share-tab .pill,#shareList button{{min-height:44px}}
  #share-tab button:disabled{{opacity:.55;cursor:wait}}
  #shareList .shareItem{{align-items:stretch;flex-direction:column;gap:8px}}
  .shareMeta{{display:flex;align-items:center;gap:9px;min-width:0}}
  .shareMetaText{{min-width:0;overflow-wrap:anywhere}}
  .shareMeta > .remoteIcon{{width:24px;height:24px;color:#b2c4ff}}
  .shareActions{{display:flex;flex-wrap:wrap;gap:5px}}
  #shareList .shareActions button{{padding-inline:8px}}
  button:focus-visible,summary:focus-visible{{outline:2px solid #cbd6ff;outline-offset:-2px}}
}}
@media (min-width: 601px){{
  .mobileTitle,.mobileNavLabel,.mobileSendIcon,.mobileTools summary{{display:none}}
  .mobileTools:not([open]) > :not(summary){{display:revert}}
}}
.hidden{{display:none}}
{paired_style}
</style>
</head>
<body style="{_mobile_orb_style()}">
<div class="topbar">
  <h1 id="hdrTitle"><span class="desktopTitle">🧠 Ассистент Ной</span><span class="mobileTitle">Ной</span></h1>
  <div class="mobileMenu"><span class="mobileStatus" id="mobileStatus" data-connected="pending" role="status">Подключение…</span><button type="button" aria-label="Другие разделы и настройки" aria-expanded="false" onclick="toggleMobileTools(this)">{_remote_icon("more")}</button></div>
  <div class="hdrTools">
    <button id="pwaInstallBtn" class="pill acc hidden" onclick="installPwaApp()">📲 PWA</button>
    <button id="guardChip" class="badge" onclick="showTab('guard-tab', document.getElementById('tab-btn-guard'))">🛡 Страж: …</button>
    <button class="pill mobileChatOptions" onclick="openMobileChatOptions()">Настройки чата</button>
    <button id="langToggle" class="pill" onclick="toggleRemoteLang()">RU / EN</button>
    <button id="androidCfgBtn" class="pill hidden" onclick="window.NoahAndroid && window.NoahAndroid.openSettings()" title="Настройки подключения">⚙</button>
  </div>
</div>
<div class="statusRow"><span class="dot"></span><div id="status">подключение…</div></div>
<div id="pairedSessionUnavailable" class="card hidden" role="status">
  <b>QR-сессия больше недоступна</b>
  <p>Чтобы снова подключить чат и файлы, откройте «Сканировать QR» в NoahMobile и отсканируйте новый код с ПК.</p>
  <button id="pairedSessionSettings" class="pill hidden" onclick="window.NoahAndroid.openSettings()">Открыть настройки подключения</button>
</div>
<div id="confirmBanner" class="hidden"></div>

<div class="tabs">
  <button id="tab-btn-chat" class="active" aria-current="page" onclick="showTab('chat-tab', this)"><svg class="mobileNavIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z"/><path d="M7 9h10M7 13h7"/></svg><span class="desktopNavLabel">Диалог</span><span class="mobileNavLabel">Чат</span></button>
  <button id="tab-btn-deck" onclick="showTab('deck-tab', this)"><svg class="mobileNavIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M3 12h18M3 18h18"/><circle cx="8" cy="6" r="2" fill="#232d4b"/><circle cx="16" cy="12" r="2" fill="#232d4b"/><circle cx="10" cy="18" r="2" fill="#232d4b"/></svg><span class="desktopNavLabel">🎛 Пульт</span><span class="mobileNavLabel">Пульт</span></button>
  <button id="tab-btn-heavy" onclick="showTab('heavy-tab', this)">Тяжёлые фичи</button>
  <button id="tab-btn-sync" class="{'paired-main' if paired else ''}" onclick="showTab('sync-tab', this)"><svg class="mobileNavIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 4h20v13H2zM8 21h8m-4-4v4"/></svg><span class="desktopNavLabel">Синхронизация ПК</span><span class="mobileNavLabel">ПК</span></button>
  <button id="tab-btn-guard" onclick="showTab('guard-tab', this)">🛡 Страж и Сеть</button>
  <button id="tab-btn-office" onclick="showTab('office-tab', this)">Офис (Univer)</button>
  <button id="tab-btn-apps" onclick="showTab('apps-tab', this)">Студия (Appgen)</button>
  <button id="tab-btn-share" onclick="showTab('share-tab', this)"><svg class="mobileNavIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h7l2 2h9v11H3zM3 7V4h7l2 2h9v3"/></svg><span class="desktopNavLabel">Файлы (PairDrop)</span><span class="mobileNavLabel">Файлы</span></button>
  <button id="tab-btn-actions" onclick="showTab('actions-tab', this)">Действия</button>
</div>

<div id="chat-tab">
  <div class="mobileHero" aria-hidden="true"><span class="mobileOrb"></span><span id="mobileGreeting">Чем помочь?</span></div>
  <div class="card" id="chat">
    <div class="chatHeader" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <b>Диалог с ПК</b>
      <div style="display:flex;align-items:center;gap:8px">
        <label style="font-size:12px;opacity:.8"><input id="ttsAuto" type="checkbox"> 🔊 Озвучивать</label>
        <button class="pill" style="padding:3px 9px;font-size:11.5px" onclick="stopSpeak()" title="Остановить озвучку">⏹</button>
      </div>
    </div>
    <div id="log"><span style="opacity:.6">общая память с ПК — задайте вопрос…</span></div>
    <div class="row composer">
      <input id="q" type="text" placeholder="Спросите…" autocomplete="off">
      <button id="mic" title="Голосовой ввод" onclick="startVoiceInput()"><span class="desktopMicLabel">🎤</span><svg class="mobileMicIcon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/></svg></button>
      <button class="sendBtn" onclick="send()" aria-label="Отправить"><span class="desktopSendLabel">Отпр.</span><svg class="mobileSendIcon" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M21 3 2 11l7 3 3 7 9-18ZM9 14l6-5"/></svg></button>
    </div>
  </div>

  <details class="mobileTools" open><summary>Настройки диалога</summary>
  <div class="card" id="chatSessions">
    <div class="row" style="margin-top:0">
      <select id="sessSel" style="flex:1"><option value="">Текущий диалог…</option></select>
      <button class="pill acc" onclick="newSession()">+ Новый</button>
      <button class="pill" onclick="loadSyncSnapshot()">↻ Синхр.</button>
    </div>
  </div>
  <div class="card">
    <b>Личность персонажа</b>
    <div class="row">
      <select id="personaSel"><option value="">По умолчанию (обычный Ной)</option></select>
      <button class="pill" onclick="applyPersona()">Применить</button>
      <button class="pill" onclick="resetPersona()">Сбросить</button>
    </div>
  </div>

  <div class="card">
    <b>Быстрые команды</b>
    <div id="quick" style="margin-top:8px"></div>
  </div>

  <div class="card">
    <b>Общая память</b>
    <div id="memory" style="margin-top:6px">загрузка…</div>
  </div>
  </details>
</div>

<div id="heavy-tab" class="hidden">
  <div class="card">
    <b>🚀 Тяжёлые фичи ПК (Studio · AppGen · ArchMap · RAG · Fine-tune)</b>
    <div class="row">
      <select id="heavyKind">
        <option value="studio:book">📚 Studio: написать книгу</option>
        <option value="studio:image">🎨 Studio: генерация картинки</option>
        <option value="studio:video">🎬 Studio: видео (Wan/SVD)</option>
        <option value="studio:text">✍ Studio: длинный текст</option>
        <option value="appgen:generate">🛠 AppGen: создать приложение</option>
        <option value="archmap:svg">🗺 ArchMap: карта архитектуры</option>
        <option value="rag:query">🔎 RAG: поиск по базе знаний</option>
        <option value="finetune:check">🧬 Fine-tune: диагностика</option>
        <option value="finetune:prepare">📦 Fine-tune: собрать датасет</option>
        <option value="review:code">🛡 Код-ревью проекта</option>
        <option value="browser:search">🌐 Браузер-агент</option>
      </select>
      <button class="pill acc" onclick="runHeavyTask()">Запустить на ПК</button>
      <button class="pill" onclick="takePcScreenshot()">📸 Скриншот ПК</button>
    </div>
    <div class="row">
      <input id="heavyPrompt" type="text" placeholder="Тема, промпт, имя приложения или поисковый запрос…" style="flex:1">
    </div>
    <div id="heavyNote" style="font-size:12px;opacity:.75;margin-top:6px">Задачи выполняются на мощностях вашего ПК (CPU/GPU), результаты и файлы доступны здесь.</div>
    <div id="shotWrap" class="hidden" style="margin-top:8px">
      <img id="shotImg" style="max-width:100%;border-radius:10px;border:1px solid rgba(255,255,255,.15)" alt="Скриншот ПК">
    </div>
  </div>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <b>Журнал тяжёлых задач</b>
      <button class="pill" onclick="loadHeavyJobs()">↻ Обновить</button>
    </div>
    <div id="heavyList" style="margin-top:8px"><span style="opacity:.7">пока нет задач…</span></div>
  </div>
</div>

<div id="sync-tab" class="hidden">
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <b>🖥 {"Состояние ПК" if paired else "Монитор и профили ПК"}</b>
      <button class="pill" onclick="loadSyncSnapshot()">↻ Синхронизировать</button>
    </div>
    <div class="grid2" id="monGrid"></div>
    <div id="mobileScreenRevoked" class="hidden" role="status">Доступ к экрану завершён. Чат и файлы остаются доступны.</div>
    <div id="mobileScreen" class="hidden">
      <div class="row" style="justify-content:space-between;margin-top:0">
        <b>Экран ПК</b><span id="mobileScreenScope" class="tag base"></span>
      </div>
      <div class="row">
        <button id="mobileScreenStart" class="pill acc" onclick="startMobileVideo()">▶ Прямой эфир</button>
        <button id="mobileScreenStop" class="pill" onclick="stopMobileVideo()" disabled>■ Остановить</button>
      </div>
      <div id="mobileScreenNote" role="status"></div>
      <video id="mobileLiveVideo" tabindex="0" aria-label="Экран ПК" class="hidden" autoplay muted playsinline style="width:100%;aspect-ratio:16/9;background:#000"></video>
      <div id="mobileControl" class="hidden">
        <div class="row"><input id="mobileInputText" type="text" maxlength="32" aria-label="Текст для ПК" placeholder="Текст для ПК">
          <button class="pill" onclick="sendMobileText()">Ввести на ПК</button></div>
        <div class="row">
          <button class="pill" onclick="sendMobileInput({{kind:'key',key:'enter'}})">Enter</button>
          <button class="pill" onclick="sendMobileInput({{kind:'key',key:'backspace'}})">⌫</button>
          <button class="pill" onclick="sendMobileInput({{kind:'key',key:'tab'}})">Tab</button>
          <button class="pill" onclick="sendMobileInput({{kind:'key',key:'esc'}})">Esc</button>
          <button class="pill" onclick="mobileRightClick()">Правая кнопка</button>
          <button class="pill" onclick="sendMobileInput({{kind:'scroll',steps:3}})">Прокрутить вверх</button>
          <button class="pill" onclick="sendMobileInput({{kind:'scroll',steps:-3}})">Прокрутить вниз</button>
          <button class="pill" onclick="sendMobileInput({{kind:'shortcut',name:'copy'}})">Копировать</button>
          <button class="pill" onclick="sendMobileInput({{kind:'shortcut',name:'paste'}})">Вставить</button>
        </div>
      </div>
    </div>
    <div class="row">
      <span>Профиль:</span>
      <select id="profSel"></select>
      <button class="pill acc" onclick="switchProfile()">Переключить</button>
    </div>
  </div>
  <div class="card">
    <b>⏰ Напоминания</b>
    <div class="row">
      <input id="remText" type="text" placeholder="через 30 мин позвонить маме" style="flex:1">
      <button class="pill acc" onclick="addReminder()">+ Напомнить</button>
    </div>
    <div id="remList" style="margin-top:8px"></div>
  </div>
  <div class="card">
    <b>🧠 Долгосрочная память и факты</b>
    <div class="row">
      <input id="memAdd" type="text" placeholder="Запомнить важный факт…" style="flex:1">
      <button class="pill acc" onclick="rememberFact()">Запомнить</button>
    </div>
    <div id="memItems" style="margin-top:8px"></div>
  </div>
  <div class="card">
    <b>👥 Контакты · 📁 Проекты · 🔁 Привычки</b>
    <div id="persSummary" style="margin-top:8px;font-size:13px"></div>
  </div>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <b>💾 Резервные копии ПК</b>
      <button class="pill ok" onclick="createBackup()">+ Создать бэкап</button>
    </div>
    <div id="backupList" style="margin-top:8px"></div>
  </div>
</div>

<div id="guard-tab" class="hidden">
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <b>🛡 Надзиратель и сетевой белый список</b>
      <button class="pill" onclick="loadWhitelist()">↻ Обновить</button>
    </div>
    <div class="grid2" id="guardGrid"></div>
    <div class="row" style="margin-top:10px">
      <label style="display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer">
        <input id="wlAutoToggle" type="checkbox" onchange="toggleAutoAdapt(this.checked)">
        <span>Автоадаптация белых списков (безопасные домены из настроек)</span>
      </label>
      <button class="pill acc" onclick="adaptWhitelistNow()">⚡ Адаптировать сейчас</button>
    </div>
    <div id="guardNote" style="font-size:12px;color:var(--muted);margin-top:8px">Надзиратель контролирует исходящие сетевые запросы и автоматически адаптирует доверенные сервисы.</div>
  </div>
  <div class="card">
    <b>Проверить или добавить домен в whitelist</b>
    <div class="row">
      <input id="wlHostInput" type="text" placeholder="Домен или URL (например: api.groq.com)" style="flex:1">
      <button class="pill" onclick="assessWhitelistHost()">🔎 Проверить</button>
      <button class="pill acc" onclick="addWhitelistHost()">➕ Добавить</button>
    </div>
    <div id="wlAssessOut" style="font-size:12.5px;margin-top:8px;white-space:pre-wrap"></div>
  </div>
  <div class="card">
    <b>🚫 Недавние блокировки запросов</b>
    <div id="wlBlocksList" style="margin-top:8px;font-size:12.5px"><span style="opacity:.7">Блокировок не зафиксировано.</span></div>
  </div>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <b>Разрешённые домены</b>
      <input id="wlFilter" type="text" placeholder="Поиск по домену…" oninput="renderWhitelistHosts()" style="min-width:160px;padding:6px 10px;font-size:13px">
    </div>
    <div id="wlHostList" style="margin-top:8px;max-height:40vh;overflow-y:auto"></div>
  </div>
</div>

<div id="office-tab" class="hidden">
  <div class="card">
    <b>Локальный веб-офис Univer (Таблицы + Документы оффлайн)</b>
    <div class="row">
      <select id="offSel"><option value="">Выберите файл…</option></select>
      <input id="offNewName" type="text" placeholder="budget.csv или notes.md" style="flex:1;min-width:140px">
      <button class="pill" onclick="officeCreate()">+ Создать</button>
      <button id="offSave" class="pill" onclick="officeSave()">💾 Сохранить</button>
    </div>
    <div id="offNote" style="font-size:12px;opacity:.75;margin:6px 0">Поддерживаются формулы =SUM(A1:A5), =AVG(...), =MIN(...), =MAX(...) и файлы .csv/.xlsx/.docx/.md/.txt.</div>
    <div id="offSheetWrap" class="hidden" style="overflow:auto;max-height:52vh">
      <div class="row" style="margin-bottom:6px">
        <button class="pill" onclick="officeAddRow()">+ Строка</button>
        <button class="pill" onclick="officeAddCol()">+ Столбец</button>
      </div>
      <table id="offGrid" style="border-collapse:collapse;width:100%;font-size:13px"></table>
    </div>
    <textarea id="offDoc" class="hidden" rows="12" style="width:100%;font-family:monospace"></textarea>
  </div>
</div>

<div id="apps-tab" class="hidden">
  <div class="card">
    <b>Живое превью приложений и редактор тем</b>
    <div class="row">
      <select id="appSel"><option value="">Выберите приложение…</option></select>
      <button class="pill" onclick="openAppPreview()">Обновить превью</button>
      <button class="pill" onclick="styleAppTheme('ocean')">Тема Ocean</button>
      <button class="pill" onclick="styleAppTheme('light')">Светлая</button>
      <button class="pill" onclick="styleAppTheme('dark')">Тёмная</button>
    </div>
    <div id="appNote" style="font-size:12px;opacity:.75;margin-top:6px">Выберите сгенерированное веб-приложение для предпросмотра.</div>
    <iframe id="appFrame" class="preview hidden" sandbox="allow-scripts allow-forms allow-modals" referrerpolicy="no-referrer" title="Appgen Live Preview"></iframe>
  </div>
</div>

<div id="share-tab" class="hidden">
  <header class="shareIntro"><h2>Файлы</h2><p>Файловая полка Ноя</p></header>
  <div class="card">
    <b>Обмен файлами</b>
    <div class="row shareControls">
      <input id="shareFile" type="file" style="font-size:13px">
      <button id="shareUpload" class="pill acc iconLabel" onclick="uploadSharedFile()">{_remote_icon("upload")} Отправить на ПК</button>
      <button class="pill iconLabel" onclick="loadSharedFiles()">{_remote_icon("refresh")} Обновить</button>
    </div>
    <div id="shareNote" role="status" style="font-size:12px;opacity:.75;margin-top:6px">Файлы хранятся в data/share/ (до 25 МБ). Крупные файлы передаются чанками, есть отправка в Telegram.</div>
    <progress id="shareProgress" class="hidden" aria-label="Ход отправки файла" style="width:100%;accent-color:var(--acc2)"></progress>
    <div id="shareList" aria-live="polite" style="margin-top:8px"><span style="opacity:.7">загрузка…</span></div>
  </div>
</div>

<div id="actions-tab" class="hidden">
  <div class="card">
    <b>Действия</b>
    <div id="actions" style="margin-top:8px"><span style="opacity:.7">загрузка…</span></div>
  </div>
</div>

<div id="deck-tab" class="hidden">
  <header class="deckIntro"><h2>Пульт</h2><p>Медиа, задачи и быстрые действия на ПК</p></header>
  <div class="card deckMedia">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
      <b>🎵 Медиа-пульт ПК</b>
      <button class="pill iconLabel" onclick="loadRemoteDeck()">{_remote_icon("refresh")} Обновить</button>
    </div>
    <div class="deckMediaStatus"><span class="deckMediaMark" aria-hidden="true">{_remote_icon("music")}</span><div id="deckMediaTrack" style="margin-top:8px;font-size:13.5px;color:var(--acc2)">Нет активного трека</div></div>
    <div class="row deckMediaButtons">
      <button class="pill" onclick="sendMediaCmd('prev')">{_remote_icon("previous")} <span>Назад</span></button>
      <button class="pill acc" onclick="sendMediaCmd('play_pause')">{_remote_icon("play-pause")} <span>Пуск / пауза</span></button>
      <button class="pill" onclick="sendMediaCmd('next')">{_remote_icon("next")} <span>Дальше</span></button>
      <button class="pill" onclick="sendMediaCmd('volume_down')">{_remote_icon("volume-down")} <span>Тише</span></button>
      <button class="pill" onclick="sendMediaCmd('volume_up')">{_remote_icon("volume-up")} <span>Громче</span></button>
      <button class="pill" onclick="sendMediaCmd('mute')">{_remote_icon("mute")} <span>Без звука</span></button>
    </div>
  </div>

  <div class="card">
    <b>✅ Командный центр · Задачи</b>
    <div class="row deckTaskForm">
      <input id="deckTaskInput" type="text" placeholder="Новая задача в Командный центр…" style="flex:1">
      <button class="pill acc iconLabel" onclick="deckAddTask()">{_remote_icon("plus")} Задача</button>
    </div>
    <div id="deckTasksList" style="margin-top:8px"></div>
  </div>

  <div class="card">
    <b>⚡ Сценарии Workflow Builder</b>
    <div id="deckWorkflowsList" style="margin-top:8px"><span style="opacity:.7">Нет сценариев…</span></div>
  </div>

  <div class="card">
    <b>🎮 Игровой коуч · Перевод экрана · Тихие часы</b>
    <div class="row">
      <button class="pill acc" onclick="runRemoteCoach('coach')">🎯 Подсказка по игре</button>
      <button class="pill" onclick="runRemoteCoach('translate_screen')">🌐 Перевести экран ПК</button>
      <button class="pill" onclick="requestRemoteProactive()">✦ Совет Ноя</button>
      <button class="pill" onclick="toggleRemoteDnd(60)">🌙 Тишина 60 мин</button>
    </div>
    <div id="deckCoachOut" style="margin-top:8px;font-size:12.5px;white-space:pre-wrap;color:var(--muted)"></div>
  </div>
</div>

<script>
const TOKEN = {json.dumps(token)};
const APP_TOKEN = {json.dumps("" if paired else _derive_app_preview_token(token))};
const PAIRED = {json.dumps(paired)};
const _qs = new URLSearchParams(location.search);
const _transport = {transport_json};
const RELAY_KEY = _transport.relayKey || _qs.get('relay_key') || '';
const NODE_ID = _transport.node || _qs.get('node') || '';
const DEVICE_ID = _transport.device || _qs.get('device_id') || '';
const _authHdr = () => {{
  const h = {{'X-Noah-Token': TOKEN}};
  if (RELAY_KEY) h['X-Relay-Key'] = RELAY_KEY;
  if (NODE_ID) h['X-Noah-Node'] = NODE_ID;
  if (DEVICE_ID) h['X-Noah-Device-Id'] = DEVICE_ID;
  return h;
}};
const rid = () => 'm' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
let profile = {{device: 'desktop'}};
let _curSession = '';
let _lastEvTs = 0;

function openMobileChatOptions() {{
  showTab('chat-tab', document.getElementById('tab-btn-chat'));
  const options = document.querySelector('.mobileTools');
  options.open = !options.open;
  if (options.open) options.scrollIntoView({{block: 'nearest'}});
}}

function toggleMobileTools(button) {{
  const expanded = button.getAttribute('aria-expanded') === 'true';
  button.setAttribute('aria-expanded', String(!expanded));
  document.querySelector('.topbar').classList.toggle('tools-open', !expanded);
  document.querySelector('.tabs').classList.toggle('tools-open', !expanded);
}}

const narrowChat = matchMedia('(max-width: 600px)');
function arrangeChatOptions() {{
  const options = document.querySelector('.mobileTools');
  const header = document.querySelector('.chatHeader');
  const chat = document.getElementById('chat');
  options.open = !narrowChat.matches;
  const sessions = document.getElementById('chatSessions');
  if (narrowChat.matches) options.querySelector('summary').after(header, sessions);
  else {{
    chat.before(sessions);
    chat.prepend(header);
  }}
}}
arrangeChatOptions();
narrowChat.addEventListener('change', arrangeChatOptions);

function setMobileConnection(connected) {{
  const chip = document.getElementById('mobileStatus');
  chip.dataset.connected = String(connected);
  const en = _uiLang === 'en';
  chip.textContent = connected
    ? (PAIRED ? (en ? 'Connected via QR' : 'Подключено по QR') : (en ? 'Online' : 'На связи'))
    : (en ? 'Offline' : 'Нет связи');
}}

function showTab(tabId, btn) {{
  const menu = document.querySelector('.mobileMenu button');
  if (menu.getAttribute('aria-expanded') === 'true') toggleMobileTools(menu);
  if (tabId !== 'sync-tab' && _liveVideo) stopMobileVideo();
  ['chat-tab', 'deck-tab', 'heavy-tab', 'sync-tab', 'guard-tab', 'office-tab', 'apps-tab', 'share-tab', 'actions-tab'].forEach(id => {{
    const el = document.getElementById(id);
    if (el) el.classList.toggle('hidden', id !== tabId);
  }});
  document.querySelectorAll('.tabs button').forEach(b => {{
    b.classList.toggle('active', b === btn);
    if (b === btn) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  }});
  if (tabId === 'deck-tab') loadRemoteDeck();
  if (tabId === 'heavy-tab') loadHeavyJobs();
  if (tabId === 'sync-tab') loadSyncSnapshot();
  if (tabId === 'guard-tab') loadWhitelist();
  if (tabId === 'office-tab') officeLoadList();
  if (tabId === 'apps-tab') loadApps();
  if (tabId === 'share-tab') loadSharedFiles();
}}

async function apiGet(path) {{
  const r = await fetch(path, {{headers: _authHdr()}});
  return r.json();
}}

async function api(path, body) {{
  const r = await fetch(path, {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json', ..._authHdr()}},
    body: JSON.stringify(body || {{}})
  }});
  return r.json();
}}

// ---------- TTS / STT (Android bridge или браузер) ----------
function speakText(text) {{
  const t = String(text || '').trim();
  if (!t) return;
  if (window.NoahAndroid && typeof window.NoahAndroid.speak === 'function') {{
    window.NoahAndroid.speak(t.slice(0, 900));
    return;
  }}
  if (window.speechSynthesis) {{
    try {{
      const u = new SpeechSynthesisUtterance(t.slice(0, 900));
      u.lang = 'ru-RU';
      window.speechSynthesis.speak(u);
    }} catch (e) {{}}
  }}
}}

function stopSpeak() {{
  if (window.NoahAndroid && typeof window.NoahAndroid.stopSpeak === 'function') {{
    window.NoahAndroid.stopSpeak();
  }}
  if (window.speechSynthesis) {{
    try {{ window.speechSynthesis.cancel(); }} catch (e) {{}}
  }}
}}

window.onNoahVoiceResult = function(txt) {{
  const q = document.getElementById('q');
  if (q && txt) {{ q.value = txt; send(txt); }}
}};

function startVoiceInput() {{
  if (window.NoahAndroid && typeof window.NoahAndroid.startVoice === 'function') {{
    window.NoahAndroid.startVoice();
    return;
  }}
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {{ addLog('🎤 Голосовой ввод не поддерживается браузером.', 'sys'); return; }}
  const rec = new SR();
  rec.lang = 'ru-RU';
  rec.interimResults = false;
  rec.onresult = e => {{
    const t = e.results[0][0].transcript;
    document.getElementById('q').value = t;
    send(t);
  }};
  try {{ rec.start(); }} catch (e) {{}}
}}

// ---------- Диалог и сессии ----------
function addLog(text, cls) {{
  const d = document.createElement('div');
  d.className = cls;
  const span = document.createElement('span');
  span.textContent = text;
  d.appendChild(span);
  if (cls === 'noah' && String(text || '').trim()) {{
    const tools = document.createElement('span');
    tools.style.cssText = 'display:inline-flex;gap:4px;margin-left:8px;vertical-align:middle';
    const spk = document.createElement('button');
    spk.className = 'pill';
    spk.style.cssText = 'padding:2px 7px;font-size:11px';
    spk.innerHTML = '<svg width=12 height=12 viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width=2 aria-hidden="true"><path d="M3 9h4l5-4v14l-5-4H3zM15 9a4 4 0 0 1 0 6m3-9a8 8 0 0 1 0 12"/></svg>';
    spk.title = 'Озвучить ответ';
    spk.onclick = () => speakText(text);
    const cp = document.createElement('button');
    cp.className = 'pill';
    cp.style.cssText = 'padding:2px 7px;font-size:11px';
    const copyIcon = '<svg width=12 height=12 viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width=2 aria-hidden="true"><rect x=8 y=8 width=12 height=12 rx=2/><path d="M16 5V4H4v12h1"/></svg>';
    cp.innerHTML = copyIcon;
    cp.title = 'Копировать';
    cp.onclick = async () => {{
      try {{ await navigator.clipboard.writeText(String(text)); cp.textContent = '✓'; setTimeout(() => cp.innerHTML = copyIcon, 1200); }} catch (e) {{}}
    }};
    tools.appendChild(spk);
    tools.appendChild(cp);
    d.appendChild(tools);
  }}
  const log = document.getElementById('log');
  if (log.firstChild && log.firstChild.style && log.firstChild.style.opacity === '0.6') log.innerHTML = '';
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
}}

async function send(text) {{
  const q = document.getElementById('q');
  const t = (text || q.value).trim();
  if (!t) return;
  q.value = '';
  addLog(t, 'me');
  const log = document.getElementById('log');
  const typ = document.createElement('div');
  typ.className = 'typing';
  typ.textContent = (_uiLang === 'en' ? 'Noah is thinking…' : 'Ной думает…');
  log.appendChild(typ);
  log.scrollTop = log.scrollHeight;
  try {{
    const r = await api('/api/chat', {{text: t, rid: rid(), session_id: _curSession}});
    typ.remove();
    if (!_curSession && r.session) _curSession = r.session;
    const ans = r.answer || '(нет ответа)';
    addLog(ans, r.ok ? 'noah' : 'sys');
    if (r.ok && document.getElementById('ttsAuto')?.checked) speakText(ans);
  }} catch (e) {{
    typ.remove();
    addLog('⚠ Ошибка соединения с ПК', 'sys');
  }}
}}

document.getElementById('q').addEventListener('keydown', e => {{
  if (e.key === 'Enter') send();
}});

async function newSession() {{
  const r = await api('/api/sessions', {{action: 'new'}});
  _curSession = r.session || '';
  document.getElementById('log').innerHTML = '<span style="opacity:.6">новый диалог начат…</span>';
  await loadSyncSnapshot();
}}

// ---------- Баннер подтверждений ----------
function renderConfirms(items) {{
  const box = document.getElementById('confirmBanner');
  if (!items || !items.length) {{
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }}
  box.classList.remove('hidden');
  box.innerHTML = '<b>⚠ Требуется подтверждение на ПК:</b>';
  items.forEach(c => {{
    const row = document.createElement('div');
    row.className = 'row';
    const sp = document.createElement('span');
    sp.style.flex = '1';
    sp.textContent = (c.action || c.title || c.id) + (c.args ? ' ' + c.args : '');
    const okBtn = document.createElement('button');
    okBtn.className = 'pill ok';
    okBtn.textContent = '✅ Разрешить';
    okBtn.onclick = async () => {{ await api('/api/confirm', {{id: c.id, approved: true}}); loadSyncSnapshot(); }};
    const noBtn = document.createElement('button');
    noBtn.className = 'pill danger';
    noBtn.textContent = '🚫 Отклонить';
    noBtn.onclick = async () => {{ await api('/api/confirm', {{id: c.id, approved: false}}); loadSyncSnapshot(); }};
    row.appendChild(sp); row.appendChild(okBtn); row.appendChild(noBtn);
    box.appendChild(row);
  }});
}}

// ---------- Полная синхронизация ПК ----------
let _liveVideo = null;
let _mobileInputAllowed = false;
let _lastPointer = null;
let _lastMoveAt = 0;
let _dragTimer = null;
function sendMobileInput(event) {{
  const channel = _liveVideo?.input;
  if (!channel || channel.readyState !== 'open' || !_liveVideo.inputReady) return false;
  if (['move','keep_drag','scroll'].includes(event.kind) && channel.bufferedAmount > 4096) return false;
  try {{ channel.send(JSON.stringify(event)); return true; }} catch (e) {{ return false; }}
}}
function sendMobileText() {{
  const field = document.getElementById('mobileInputText');
  if (field.value && sendMobileInput({{kind:'text',text:field.value}})) field.value = '';
}}
function mobileRightClick() {{
  if (_lastPointer) sendMobileInput({{..._lastPointer,kind:'right_click'}});
}}
const _controlVideo = document.getElementById('mobileLiveVideo');
function mobilePointer(event, kind) {{
  if (!_liveVideo?.inputReady || event.isPrimary === false) return;
  const bounds = _controlVideo.getBoundingClientRect();
  const x = Math.min(.99999, Math.max(0, (event.clientX-bounds.left)/bounds.width));
  const y = Math.min(.99999, Math.max(0, (event.clientY-bounds.top)/bounds.height));
  _lastPointer = {{x,y}};
  if (kind === 'move' && performance.now() - _lastMoveAt < 30) return;
  _lastMoveAt = performance.now();
  sendMobileInput({{kind,x,y}});
}}
_controlVideo.addEventListener('pointerdown', event => {{
  if (!_liveVideo?.inputReady || !event.isPrimary || event.button !== 0) return;
  event.preventDefault();
  _controlVideo.focus({{preventScroll:true}});
  _controlVideo.setPointerCapture(event.pointerId);
  mobilePointer(event, 'down');
  clearInterval(_dragTimer);
  _dragTimer = setInterval(() => sendMobileInput({{kind:'keep_drag'}}), 500);
}});
_controlVideo.addEventListener('pointermove', event => mobilePointer(event, 'move'));
function releaseMobilePointer() {{
  clearInterval(_dragTimer);
  _dragTimer = null;
  sendMobileInput({{kind:'up'}});
}}
for (const event of ['pointerup','pointercancel','lostpointercapture']) {{
  _controlVideo.addEventListener(event, e => {{ if (e.isPrimary) releaseMobilePointer(); }});
}}
_controlVideo.addEventListener('blur', releaseMobilePointer);
_controlVideo.addEventListener('wheel', event => {{
  if (!_liveVideo?.inputReady || !event.deltaY) return;
  event.preventDefault();
  sendMobileInput({{kind:'scroll',steps:event.deltaY < 0 ? 2 : -2}});
}}, {{passive:false}});
_controlVideo.addEventListener('keydown', event => {{
  if (!_liveVideo?.inputReady || event.isComposing) return;
  const key = event.key.toLowerCase();
  const names = {{escape:'esc',arrowleft:'left',arrowright:'right',arrowup:'up',arrowdown:'down'}};
  const shortcuts = {{a:'select_all',c:'copy',v:'paste',x:'cut',z:'undo'}};
  let message = null;
  if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && Object.hasOwn(shortcuts,key)) {{
    message = {{kind:'shortcut',name:shortcuts[key]}};
  }} else if (!event.ctrlKey && !event.metaKey && !event.altKey) {{
    if (Object.hasOwn(names,key)) message = {{kind:'key',key:names[key]}};
    else if (['enter','backspace','delete','home','end'].includes(key)) message = {{kind:'key',key}};
    else if ([...event.key].length === 1) message = {{kind:'text',text:event.key}};
  }}
  if (message && sendMobileInput(message)) event.preventDefault();
}});
_controlVideo.addEventListener('contextmenu', e => {{
  if (_liveVideo?.inputReady) {{ e.preventDefault(); mobilePointer(e, 'right_click'); }}
}});

function stopMobileVideo(message = 'Просмотр остановлен.') {{
  const active = _liveVideo;
  releaseMobilePointer();
  _liveVideo = null;
  if (active) {{
    active.abort.abort();
    active.pc?.close();
    const video = document.getElementById('mobileLiveVideo');
    video.pause();
    video.srcObject = null;
    video.classList.add('hidden');
    video.style.touchAction = '';
    document.getElementById('mobileControl').classList.add('hidden');
    _lastPointer = null;
  }}
  document.getElementById('mobileScreenStart').disabled = false;
  document.getElementById('mobileScreenStop').disabled = true;
  document.getElementById('mobileScreenNote').textContent = message;
}}
async function startMobileVideo() {{
  if (_liveVideo) return;
  const note = document.getElementById('mobileScreenNote');
  if (!window.RTCPeerConnection) {{
    note.textContent = 'Этот WebView не поддерживает WebRTC.';
    return;
  }}
  const video = document.getElementById('mobileLiveVideo');
  const abort = new AbortController();
  const active = {{pc:null, abort}};
  _liveVideo = active;
  document.getElementById('mobileScreenStart').disabled = true;
  document.getElementById('mobileScreenStop').disabled = false;
  const timer = setTimeout(() => {{
    if (_liveVideo === active && active.pc?.connectionState !== 'connected') stopMobileVideo('Не удалось подключить экран ПК.');
  }}, 18000);
  abort.signal.addEventListener('abort', () => clearTimeout(timer), {{once:true}});
  let ice;
  try {{
    const reply = await fetch('/api/mobile-screen/ice', {{headers:_authHdr(), cache:'no-store', signal:abort.signal}});
    ice = await reply.json();
    if (_liveVideo !== active) return;
    if (!reply.ok) {{ stopMobileVideo(ice.message || 'Доступ к экрану недоступен.'); return; }}
    active.pc = new RTCPeerConnection({{iceServers:ice.iceServers, iceTransportPolicy:ice.iceTransportPolicy, bundlePolicy:'max-bundle'}});
  }} catch (e) {{
    if (_liveVideo === active) stopMobileVideo('Не удалось подготовить соединение с экраном.');
    return;
  }}
  const pc = active.pc;
  pc.ontrack = (event) => {{
    if (_liveVideo !== active) return;
    video.srcObject = new MediaStream([event.track]);
    video.classList.remove('hidden');
    video.play().catch(() => {{}});
  }};
  pc.onconnectionstatechange = () => {{
    if (_liveVideo !== active) return;
    if (pc.connectionState === 'connected') note.textContent = ice.iceTransportPolicy === 'relay' ? 'Через TURN · без звука' : 'Прямое подключение · без звука';
    if (['disconnected', 'failed', 'closed'].includes(pc.connectionState)) stopMobileVideo('Связь с экраном прервалась.');
  }};
  try {{
    note.textContent = 'Устанавливаю прямое соединение с ПК…';
    pc.addTransceiver('video', {{direction: 'recvonly'}});
    if (_mobileInputAllowed) {{
      active.input = pc.createDataChannel('noah-screen-input');
      active.input.onmessage = event => {{
        if (_liveVideo !== active || event.data !== 'ready') return;
        active.inputReady = true;
        video.style.touchAction = 'none';
        document.getElementById('mobileControl').classList.remove('hidden');
      }};
      active.input.onclose = () => {{
        if (_liveVideo !== active) return;
        releaseMobilePointer();
        active.inputReady = false;
        video.style.touchAction = '';
        document.getElementById('mobileControl').classList.add('hidden');
      }};
    }}
    await pc.setLocalDescription(await pc.createOffer());
    await new Promise(resolve => {{
      const ready = () => {{
        if (pc.iceGatheringState !== 'complete' && !abort.signal.aborted) return;
        pc.removeEventListener('icegatheringstatechange', ready);
        abort.signal.removeEventListener('abort', ready);
        resolve();
      }};
      pc.addEventListener('icegatheringstatechange', ready);
      abort.signal.addEventListener('abort', ready);
      ready();
    }});
    if (abort.signal.aborted) return;
    const r = await fetch('/api/mobile-screen/offer', {{method:'POST',
      headers: {{'Content-Type':'application/json', ..._authHdr()}},
      body: JSON.stringify({{sdp: pc.localDescription.sdp, control: Boolean(active.input)}}), signal:abort.signal}});
    if (!r.ok) {{
      const error = await r.json().catch(() => ({{}}));
      if (_liveVideo === active) stopMobileVideo(error.message || 'Прямое соединение недоступно.');
      return;
    }}
    await pc.setRemoteDescription(await r.json());
  }} catch (e) {{
    if (_liveVideo === active) stopMobileVideo('Прямое соединение недоступно.');
  }}
}}
document.addEventListener('visibilitychange', () => {{
  if (document.hidden && _liveVideo) stopMobileVideo();
}});

let _mobileAccessRequested = 0;
let _mobileAccessApplied = 0;
function applyMobileScreenAccess(d, request) {{
  if (!PAIRED || typeof d.screen_allowed !== 'boolean' || request < _mobileAccessApplied) return;
  _mobileAccessApplied = request;
  _mobileInputAllowed = d.control_allowed === true;
  const screen = document.getElementById('mobileScreen');
  const revoked = document.getElementById('mobileScreenRevoked');
  const allowed = d.screen_allowed === true;
  if (allowed) {{
    revoked.classList.add('hidden');
    document.getElementById('mobileScreenScope').textContent = _mobileInputAllowed ? 'Экран и управление' : 'Только просмотр';
  }} else if (!screen.classList.contains('hidden')) {{
    revoked.classList.remove('hidden');
    if (_liveVideo) stopMobileVideo();
  }}
  screen.classList.toggle('hidden', !allowed);
}}

async function loadSyncSnapshot() {{
  const accessRequest = ++_mobileAccessRequested;
  try {{
    const d = await apiGet('/api/sync?session=' + encodeURIComponent(_curSession || ''));
    if (!d.ok) return;
    if (!_curSession && d.active_session) _curSession = d.active_session;
    renderConfirms(d.pending_confirms || []);

    // Сессии
    const sSel = document.getElementById('sessSel');
    sSel.innerHTML = '';
    (d.sessions || []).forEach(s => {{
      const o = document.createElement('option');
      o.value = s.session;
      o.textContent = (s.title || s.session) + ' (' + s.messages + ')';
      if (s.session === _curSession) o.selected = true;
      sSel.appendChild(o);
    }});
    sSel.onchange = async () => {{
      _curSession = sSel.value;
      const h = await api('/api/sessions', {{action: 'switch', session: _curSession}});
      const log = document.getElementById('log');
      log.innerHTML = '';
      (h.messages || []).forEach(m => addLog((m.role === 'user' ? 'Я: ' : '') + m.content, m.role === 'user' ? 'me' : 'noah'));
    }};

    // Монитор ПК
    const mon = d.monitor || {{}};
    const rel = d.relay || {{}};
    const mg = document.getElementById('monGrid');
    mg.innerHTML = '';
    [
      ['CPU', (mon.cpu_pct ?? '?') + '%'],
      ['RAM', (mon.ram_used_gb ?? '?') + '/' + (mon.ram_total_gb ?? '?') + ' ГБ'],
      ['Диск свободно', (mon.disk_free_gb ?? '?') + ' ГБ'],
      ['Мозг', mon.local_model || 'auto'],
      ['VPS-релей', rel.connected ? '🟢 онлайн' : (rel.configured ? '🟡 ждёт' : '⚪ выкл')],
      ...(PAIRED ? [] : [['Профиль', (d.profile && d.profile.active) || 'default']]),
    ].forEach(([k, v]) => {{
      const b = document.createElement('div');
      b.className = 'statbox';
      b.innerHTML = '<span></span><b></b>';
      b.querySelector('span').textContent = k;
      b.querySelector('b').textContent = String(v);
      mg.appendChild(b);
    }});

    if (PAIRED) {{
      applyMobileScreenAccess(d, accessRequest);
      return;
    }}

    // Профили
    const pSel = document.getElementById('profSel');
    pSel.innerHTML = '';
    const pInfo = d.profile || {{active: 'default', known: ['default']}};
    (pInfo.known || ['default']).forEach(nm => {{
      const o = document.createElement('option');
      o.value = nm; o.textContent = nm;
      if (nm === pInfo.active) o.selected = true;
      pSel.appendChild(o);
    }});

    // Напоминания
    const rBox = document.getElementById('remList');
    rBox.innerHTML = '';
    const rems = d.reminders || [];
    if (!rems.length) rBox.innerHTML = '<span style="opacity:.65">Активных напоминаний нет.</span>';
    rems.forEach(it => {{
      const row = document.createElement('div');
      row.className = 'act';
      row.innerHTML = '<div><b></b><br><span></span></div>';
      row.querySelector('b').textContent = it.text;
      row.querySelector('span').textContent = it.due_str || '';
      const b = document.createElement('button');
      b.textContent = '✓ Готово';
      b.onclick = async () => {{ await api('/api/reminders', {{action: 'done', id: it.id}}); loadSyncSnapshot(); }};
      row.appendChild(b);
      rBox.appendChild(row);
    }});

    // Память
    const mem = d.memory || {{}};
    document.getElementById('memory').textContent =
      mem.note || ('Фактов: ' + mem.facts + ' · размышлений: ' + mem.reflections + ' (синхронизировано с ПК)');
    const mBox = document.getElementById('memItems');
    mBox.innerHTML = '';
    (mem.items || []).slice(0, 10).forEach(it => {{
      const p = document.createElement('div');
      p.style.cssText = 'padding:5px 0;border-bottom:1px solid rgba(255,255,255,.06);font-size:13px';
      p.textContent = '• [' + (it.topic || 'память') + '] ' + (it.content || '');
      mBox.appendChild(p);
    }});

    // Контакты, проекты, привычки
    document.getElementById('persSummary').textContent =
      'Контактов: ' + (d.contacts || []).length +
      ' · Проектов: ' + (d.projects || []).length +
      ' · Привычек: ' + (d.habits || []).length;

    // Бэкапы
    const bBox = document.getElementById('backupList');
    bBox.innerHTML = '';
    (d.backups || []).forEach(bk => {{
      const row = document.createElement('div');
      row.style.cssText = 'padding:4px 0;font-size:12.5px';
      row.textContent = '• ' + bk.name + ' (' + bk.size_kb + ' КБ)';
      bBox.appendChild(row);
    }});
  }} catch (e) {{}}
}}

async function switchProfile() {{
  const nm = document.getElementById('profSel').value;
  if (!nm) return;
  await api('/api/profiles', {{name: nm}});
  loadSyncSnapshot();
}}
async function addReminder() {{
  const inp = document.getElementById('remText');
  const txt = (inp.value || '').trim();
  if (!txt) return;
  await api('/api/reminders', {{action: 'add', text: txt}});
  inp.value = '';
  loadSyncSnapshot();
}}
async function rememberFact() {{
  const inp = document.getElementById('memAdd');
  const txt = (inp.value || '').trim();
  if (!txt) return;
  await api('/api/memory', {{action: 'remember', text: txt}});
  inp.value = '';
  loadSyncSnapshot();
}}
async function createBackup() {{
  const r = await api('/api/backups', {{tag: 'mobile'}});
  document.getElementById('status').textContent = r.message || 'Бэкап создан';
  loadSyncSnapshot();
}}

// ---------- Тяжёлые фичи ПК ----------
let heavyPending = null;
let heavySending = false;
async function runHeavyTask() {{
  const note = document.getElementById('heavyNote');
  if (heavySending) return;
  const raw = document.getElementById('heavyKind').value || 'studio:book';
  const [kind, mode] = raw.split(':');
  const prompt = (document.getElementById('heavyPrompt').value || '').trim();
  if (heavyPending && Date.now() - heavyPending.created > 14 * 60 * 1000) {{
    note.textContent = 'Время безопасного повтора истекло. Проверьте список задач и обновите страницу перед новым запуском.';
    return;
  }}
  if (heavyPending && (heavyPending.body.kind !== kind || heavyPending.body.prompt !== prompt ||
      heavyPending.body.params.mode !== mode)) {{
    note.textContent = 'Статус прошлой отправки неизвестен. Восстановите прежний запрос для повтора или сначала проверьте список задач.';
    return;
  }}
  if (!heavyPending) {{
    const bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    const request_id = Array.from(bytes, x => x.toString(16).padStart(2, '0')).join('');
    heavyPending = {{created: Date.now(), body: {{kind, prompt, params: {{mode}},
        confirmed: true, sync_wait_s: 2.0, request_id}}}};
  }}
  heavySending = true;
  note.textContent = 'Отправка задачи на ПК…';
  try {{
    const r = await api('/api/heavy', heavyPending.body);
    heavyPending = null;
    if (!r.ok || !r.job_id) {{
      note.textContent = r.error || 'ПК не подтвердил приём задачи.';
      return;
    }}
    note.textContent = 'Задача ' + r.job_id + ' (' + heavyStatusLabel(r.status) + ')';
    loadHeavyJobs();
    setTimeout(loadHeavyJobs, 2500);
  }} catch (_) {{
    note.textContent = 'Ответ ПК не получен. Проверьте список задач; при обрыве связи можно повторить тот же запрос этой кнопкой. После перезапуска ПК повтор может запустить новую задачу.';
  }} finally {{
    heavySending = false;
  }}
}}

function heavyStatusLabel(status) {{
  return ({{ running: 'выполняется', done: 'завершено', error: 'ошибка',
             denied: 'отказано', confirmation_required: 'нужно подтверждение' }})[status] || status || '';
}}

async function loadHeavyJobs() {{
  const d = await apiGet('/api/heavy');
  const box = document.getElementById('heavyList');
  box.innerHTML = '';
  const items = d.jobs || [];
  if (!items.length) {{ box.innerHTML = '<span style="opacity:.7">пока нет задач…</span>'; return; }}
  items.forEach(j => {{
    const card = document.createElement('div');
    card.style.cssText = 'padding:8px 0;border-bottom:1px solid rgba(255,255,255,.08)';
    const hdr = document.createElement('div');
    hdr.innerHTML = '<b></b> <span style="opacity:.7;font-size:12px"></span>';
    hdr.querySelector('b').textContent = '[' + j.kind + '] ' + (j.prompt || j.job_id);
    hdr.querySelector('span').textContent = ' · ' + heavyStatusLabel(j.status) + (j.elapsed_s ? ' (' + j.elapsed_s + 'с)' : '');
    const sm = document.createElement('div');
    sm.style.cssText = 'font-size:12.5px;opacity:.9;white-space:pre-wrap;margin-top:4px';
    sm.textContent = j.summary || j.error || '';
    card.appendChild(hdr); card.appendChild(sm);
    (j.artifacts || []).forEach(a => {{
      const b = document.createElement('button');
      b.className = 'pill acc';
      b.style.marginTop = '6px';
      b.textContent = '⬇ ' + a.name + ' (' + Math.ceil(a.size / 1024) + ' КБ)';
      b.onclick = () => downloadWithToken(a.url, a.name);
      card.appendChild(b);
    }});
    box.appendChild(card);
  }});
}}

async function takePcScreenshot() {{
  document.getElementById('heavyNote').textContent = 'Делаю снимок экрана ПК…';
  const d = await apiGet('/api/screenshot');
  if (!d.ok) {{ document.getElementById('heavyNote').textContent = d.message || 'Ошибка'; return; }}
  const resp = await fetch(d.url, {{headers: _authHdr()}});
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  document.getElementById('shotImg').src = url;
  document.getElementById('shotWrap').classList.remove('hidden');
  document.getElementById('heavyNote').textContent = '📸 Снимок получен: ' + d.name;
}}

async function downloadWithToken(url, filename) {{
  const resp = await fetch(url, {{headers: _authHdr()}});
  if (!resp.ok) return;
  const blob = await resp.blob();
  if (window.NoahAndroid && typeof window.NoahAndroid.saveBase64File === 'function') {{
    const reader = new FileReader();
    reader.onload = () => {{
      const res = String(reader.result || '');
      const b64 = res.includes(',') ? res.split(',')[1] : res;
      window.NoahAndroid.saveBase64File(filename || 'noah_file.bin', blob.type || 'application/octet-stream', b64);
    }};
    reader.readAsDataURL(blob);
    return;
  }}
  const obj = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = obj; a.download = filename; a.click();
  setTimeout(() => URL.revokeObjectURL(obj), 1500);
}}

// ---------- Локальный веб-офис Univer ----------
let _offCurPath = '';
let _offRevision = null;
let _offCurKind = '';
let _offRows = [['Товар', 'Цена', 'Кол-во', 'Сумма'], ['Сервер', '12000', '1', '=B2*C2'], ['Итого', '', '', '=SUM(D2:D2)']];
function _colName(idx) {{
  let s = '', n = idx;
  while (n >= 0) {{ s = String.fromCharCode(65 + (n % 26)) + s; n = Math.floor(n / 26) - 1; }}
  return s;
}}
function _cellRefToRC(ref) {{
  const m = /^([A-Z]+)(\\d+)$/i.exec(ref.trim());
  if (!m) return null;
  let col = 0;
  for (const ch of m[1].toUpperCase()) col = col * 26 + (ch.charCodeAt(0) - 64);
  return [parseInt(m[2], 10) - 1, col - 1];
}}
function _evalFormula(raw, depth = 0) {{
  const s = String(raw ?? '').trim();
  if (!s.startsWith('=') || depth > 5) return s;
  const expr = s.slice(1).trim();
  const rangeVals = (rng) => {{
    const [a, b] = rng.split(':').map(_cellRefToRC);
    if (!a || !b) return [];
    const vals = [];
    for (let r = Math.min(a[0], b[0]); r <= Math.max(a[0], b[0]); r++) {{
      for (let c = Math.min(a[1], b[1]); c <= Math.max(a[1], b[1]); c++) {{
        const v = parseFloat(_evalFormula((_offRows[r] || [])[c] ?? '', depth + 1));
        if (!isNaN(v)) vals.push(v);
      }}
    }}
    return vals;
  }};
  const fnM = /^(SUM|AVG|MIN|MAX)\\(([^)]+)\\)$/i.exec(expr);
  if (fnM) {{
    const vals = rangeVals(fnM[2]);
    if (!vals.length) return '0';
    const op = fnM[1].toUpperCase();
    if (op === 'SUM') return String(vals.reduce((a, b) => a + b, 0));
    if (op === 'AVG') return String((vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(2));
    if (op === 'MIN') return String(Math.min(...vals));
    if (op === 'MAX') return String(Math.max(...vals));
  }}
  const arith = expr.replace(/\\b([A-Z]+\\d+)\\b/gi, (_, ref) => {{
    const rc = _cellRefToRC(ref);
    if (!rc) return '0';
    const v = parseFloat(_evalFormula((_offRows[rc[0]] || [])[rc[1]] ?? '0', depth + 1));
    return isNaN(v) ? '0' : String(v);
  }});
  if (/^[0-9+\\-*/().\\s]+$/.test(arith)) {{
    try {{ return String(Function('"use strict";return (' + arith + ')')()); }} catch (e) {{}}
  }}
  return s;
}}
function _renderGrid() {{
  const tbl = document.getElementById('offGrid');
  tbl.innerHTML = '';
  const maxCols = Math.max(4, ..._offRows.map(r => r.length));
  const thead = document.createElement('tr');
  thead.innerHTML = '<th style="border:1px solid #30363d;padding:4px;background:#161b22">#</th>';
  for (let c = 0; c < maxCols; c++) {{
    const th = document.createElement('th');
    th.style.cssText = 'border:1px solid #30363d;padding:4px 8px;background:#161b22';
    th.textContent = _colName(c);
    thead.appendChild(th);
  }}
  tbl.appendChild(thead);
  _offRows.forEach((row, r) => {{
    const tr = document.createElement('tr');
    const rth = document.createElement('th');
    rth.style.cssText = 'border:1px solid #30363d;padding:4px 6px;background:#161b22';
    rth.textContent = String(r + 1);
    tr.appendChild(rth);
    for (let c = 0; c < maxCols; c++) {{
      const td = document.createElement('td');
      td.style.cssText = 'border:1px solid #30363d;padding:0;min-width:90px';
      const inp = document.createElement('input');
      const rawVal = String(row[c] ?? '');
      inp.value = rawVal.startsWith('=') ? _evalFormula(rawVal) : rawVal;
      inp.title = rawVal;
      inp.style.cssText = 'width:100%;border:0;background:transparent;color:var(--fg);padding:5px 6px;font-size:13px';
      inp.readOnly = document.getElementById('offSave').disabled;
      inp.onfocus = () => {{ inp.value = String((_offRows[r] || [])[c] ?? ''); }};
      inp.onblur = () => {{
        if (inp.readOnly || inp.value === rawVal) {{ inp.value = rawVal.startsWith('=') ? _evalFormula(rawVal) : rawVal; return; }}
        if (!_offRows[r]) _offRows[r] = [];
        _offRows[r][c] = inp.value;
        _renderGrid();
      }};
      td.appendChild(inp);
      tr.appendChild(td);
    }}
    tbl.appendChild(tr);
  }});
}}
async function officeLoadList() {{
  const d = await apiGet('/api/office/list');
  const sel = document.getElementById('offSel');
  sel.innerHTML = '<option value="">Выберите файл…</option>';
  (d.files || []).forEach(f => {{
    const o = document.createElement('option');
    o.value = f.name;
    o.textContent = f.name + ' [' + f.kind + ']';
    if (f.name === _offCurPath) o.selected = true;
    sel.appendChild(o);
  }});
  sel.onchange = () => {{ if (sel.value) officeOpen(sel.value); }};
}}
async function officeOpen(name) {{
  const d = await apiGet('/api/office/open?path=' + encodeURIComponent(name));
  if (!d.ok) {{ document.getElementById('offNote').textContent = d.message || 'Ошибка'; return; }}
  _offCurPath = d.name; _offCurKind = d.kind; _offRevision = d.revision;
  document.getElementById('offSave').disabled = !!d.read_only;
  document.getElementById('offDoc').readOnly = !!d.read_only;
  document.getElementById('offSheetWrap').classList.toggle('hidden', d.kind !== 'sheet');
  document.getElementById('offDoc').classList.toggle('hidden', d.kind !== 'doc');
  if (d.kind === 'sheet') {{ _offRows = d.rows || [['']]; _renderGrid(); }}
  else {{ document.getElementById('offDoc').value = d.text || ''; }}
  document.getElementById('offNote').textContent = d.message || ('Открыт: ' + d.name);
}}
function officeCreate() {{
  const nm = (document.getElementById('offNewName').value || '').trim() || 'sheet1.csv';
  _offCurPath = nm; _offRevision = null;
  document.getElementById('offSave').disabled = false;
  document.getElementById('offDoc').readOnly = false;
  const isSheet = nm.endsWith('.csv') || nm.endsWith('.xlsx');
  _offCurKind = isSheet ? 'sheet' : 'doc';
  document.getElementById('offSheetWrap').classList.toggle('hidden', !isSheet);
  document.getElementById('offDoc').classList.toggle('hidden', isSheet);
  if (isSheet) {{ _offRows = [['Колонка A', 'Колонка B', 'Сумма'], ['10', '20', '=SUM(A2:B2)']]; _renderGrid(); }}
  else {{ document.getElementById('offDoc').value = '# ' + nm + '\\n\\n'; }}
  document.getElementById('offNote').textContent = 'Новый файл: ' + nm + ' (нажмите Сохранить)';
}}
function officeAddRow() {{ _offRows.push(new Array(_offRows[0]?.length || 4).fill('')); _renderGrid(); }}
function officeAddCol() {{ _offRows.forEach(r => r.push('')); _renderGrid(); }}
async function officeSave() {{
  const target = _offCurPath || (document.getElementById('offNewName').value || '').trim() || 'sheet1.csv';
  const payload = _offCurKind === 'doc'
    ? {{path: target, revision: _offRevision, text: document.getElementById('offDoc').value}}
    : {{path: target, revision: _offRevision, rows: _offRows}};
  const d = await api('/api/office/save', payload);
  document.getElementById('offNote').textContent = d.message || (d.ok ? 'Сохранено' : 'Ошибка');
  if (d.ok) {{ _offRevision = d.revision; }}
  if (d.ok && d.read_only) {{ document.getElementById('offSave').disabled = true; }}
  officeLoadList();
}}

// ---------- Личности и Appgen ----------
async function loadPersonas() {{
  const d = await apiGet('/api/personas');
  const sel = document.getElementById('personaSel');
  sel.innerHTML = '<option value="">По умолчанию (обычный Ной)</option>';
  (d.items || []).forEach(it => {{
    const o = document.createElement('option');
    o.value = it.slug; o.textContent = it.name || it.slug;
    if (d.active && it.slug === d.active) o.selected = true;
    sel.appendChild(o);
  }});
}}
async function applyPersona() {{
  const slug = document.getElementById('personaSel').value;
  const r = await api('/api/persona', {{action: slug ? 'set' : 'off', slug}});
  addLog('🎭 ' + (r.message || 'обновлено'), 'sys');
}}
async function resetPersona() {{
  document.getElementById('personaSel').value = '';
  const r = await api('/api/persona', {{action: 'off'}});
  addLog('🎭 ' + (r.message || 'личность сброшена'), 'sys');
}}
async function loadApps() {{
  const d = await apiGet('/api/apps');
  const sel = document.getElementById('appSel');
  const cur = sel.value;
  sel.innerHTML = '<option value="">Выберите приложение…</option>';
  (d.apps || []).forEach(a => {{
    const o = document.createElement('option');
    o.value = a.slug; o.textContent = a.slug + ' (' + a.kind + ')';
    if (a.slug === cur) o.selected = true;
    sel.appendChild(o);
  }});
}}
function openAppPreview() {{
  const slug = document.getElementById('appSel').value;
  const fr = document.getElementById('appFrame');
  const note = document.getElementById('appNote');
  if (!slug) {{ fr.classList.add('hidden'); note.textContent = 'Выберите приложение из списка.'; return; }}
  let url = '/app/' + encodeURIComponent(slug) + '/index.html?ptok=' + encodeURIComponent(APP_TOKEN) + '&t=' + Date.now();
  if (RELAY_KEY) url += '&relay_key=' + encodeURIComponent(RELAY_KEY);
  if (NODE_ID) url += '&node=' + encodeURIComponent(NODE_ID);
  if (DEVICE_ID) url += '&device_id=' + encodeURIComponent(DEVICE_ID);
  fr.src = url;
  fr.classList.remove('hidden');
  note.textContent = 'Превью: ' + slug;
}}
async function styleAppTheme(theme) {{
  const slug = document.getElementById('appSel').value;
  if (!slug) return;
  const res = await api('/api/action', {{name: 'appgen_style', args: {{slug, theme}}, confirmed: true}});
  document.getElementById('appNote').textContent = res.result || '';
  openAppPreview();
}}

// ---------- PairDrop (LAN + VPS чанками + Telegram) ----------
async function loadSharedFiles() {{
  const box = document.getElementById('shareList');
  let d;
  try {{
    d = await apiGet('/api/share');
    if (!Array.isArray(d.files)) throw new Error('Invalid file list');
  }} catch {{
    box.textContent = 'Не удалось загрузить список файлов. Нажмите «Обновить».';
    return;
  }}
  box.innerHTML = '';
  const items = d.files || [];
  if (!items.length) {{ box.innerHTML = '<span style="opacity:.7">Общая папка пуста.</span>'; return; }}
  items.forEach(f => {{
    const row = document.createElement('div');
    row.className = 'act shareItem';
    const meta = document.createElement('div');
    meta.className = 'shareMeta';
    meta.innerHTML = '{_remote_icon("file")}<div class="shareMetaText"><b></b><br><span></span></div>';
    meta.querySelector('b').textContent = f.name;
    meta.querySelector('.shareMetaText span').textContent = (f.size / 1024).toFixed(1) + ' КБ';
    const btns = document.createElement('div');
    btns.className = 'shareActions';
    const dl = document.createElement('button');
    dl.className = 'iconLabel';
    dl.innerHTML = '{_remote_icon("download")} Скачать';
    dl.onclick = () => downloadWithToken('/api/share/' + encodeURIComponent(f.name), f.name);
    const tg = document.createElement('button');
    tg.className = 'iconLabel';
    tg.innerHTML = '{_remote_icon("send")} Telegram';
    tg.onclick = async () => {{
      const r = await api('/api/share/telegram', {{name: f.name}});
      document.getElementById('shareNote').textContent = r.message || (r.ok ? 'Отправлено' : 'Ошибка');
    }};
    const del = document.createElement('button');
    del.innerHTML = '{_remote_icon("trash")} Удалить';
    del.className = 'danger iconLabel';
    del.onclick = async () => {{ await api('/api/share/delete', {{name: f.name}}); loadSharedFiles(); }};
    btns.appendChild(dl);
    if (!PAIRED) {{ btns.appendChild(tg); btns.appendChild(del); }}
    row.appendChild(meta); row.appendChild(btns);
    box.appendChild(row);
  }});
}}

async function uploadSharedFile() {{
  const inp = document.getElementById('shareFile');
  const button = document.getElementById('shareUpload');
  const progress = document.getElementById('shareProgress');
  const note = document.getElementById('shareNote');
  if (button.disabled) return;
  if (!inp.files || !inp.files.length) {{ note.textContent = 'Выберите файл для отправки.'; return; }}
  const f = inp.files[0];
  if (f.size > 25 * 1024 * 1024) {{ note.textContent = 'Файл больше 25 МБ — лимит обмена.'; return; }}
  inp.disabled = button.disabled = true;
  progress.removeAttribute('value');
  progress.classList.remove('hidden');
  note.textContent = 'Чтение файла…';
  try {{
    const dataUrl = await new Promise((resolve, reject) => {{
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = reader.onabort = reject;
      reader.readAsDataURL(f);
    }});
    const b64 = dataUrl.slice(dataUrl.indexOf(',') + 1);
    const CHUNK = 480 * 1024;
    const total = Math.max(1, Math.ceil(b64.length / CHUNK));
    const uid = total > 1 ? rid() : null;
    progress.max = total;
    progress.value = 0;
    let result;
    for (let i = 0; i < total; i++) {{
      note.textContent = total === 1 ? 'Отправка файла…' : 'Отправка части ' + (i + 1) + ' из ' + total + '…';
      result = total === 1
        ? await api('/api/share/upload', {{name: f.name, content_b64: b64}})
        : await api('/api/share/chunk', {{upload_id: uid, name: f.name, seq: i, total,
                                         data_b64: b64.slice(i * CHUNK, (i + 1) * CHUNK)}});
      if (!result.ok) {{ note.textContent = result.message || 'Не удалось отправить файл.'; return; }}
      progress.value = i + 1;
    }}
    if (result.partial) {{ note.textContent = 'ПК не подтвердил завершение отправки. Попробуйте ещё раз.'; return; }}
    note.textContent = result.message || 'Файл отправлен.';
    inp.value = '';
    await loadSharedFiles();
  }} catch {{
    note.textContent = 'Не удалось прочитать или отправить файл. Попробуйте ещё раз.';
  }} finally {{
    inp.disabled = button.disabled = false;
    progress.classList.add('hidden');
  }}
}}

// ---------- Инициализация и поллинг событий ----------
(async function() {{
  if (PAIRED) {{
    document.getElementById('status').textContent = '📱 Подключено по QR';
    return;
  }}
  const d = await apiGet('/api/hardware?ua=' + encodeURIComponent(navigator.userAgent) + '&width=' + window.innerWidth);
  profile = d.profile || profile;
  document.getElementById('status').textContent =
    '📱 ' + profile.device + ' · ' + (profile.concise ? 'краткий режим' : 'полный режим');
}})();

(async function() {{
  if (PAIRED) return;
  const d = await apiGet('/api/quick');
  const box = document.getElementById('quick');
  (d.quick || []).forEach(q => {{
    const b = document.createElement('button');
    b.textContent = q; b.onclick = () => send(q);
    box.appendChild(b);
  }});
}})();

(async function() {{
  if (PAIRED) return;
  const d = await apiGet('/api/actions');
  const box = document.getElementById('actions');
  box.innerHTML = '';
  (d.actions || []).forEach(a => {{
    const row = document.createElement('div');
    row.className = 'act';
    const meta = document.createElement('div');
    meta.innerHTML = '<b></b><br><span></span>';
    meta.querySelector('b').textContent = a.name;
    meta.querySelector('span').textContent = a.risk;
    const btn = document.createElement('button');
    btn.textContent = a.risk === 'confirm' ? 'Запустить' : 'Выполнить';
    if (a.risk === 'confirm') btn.className = 'danger';
    btn.onclick = async () => {{
      btn.textContent = '…';
      const res = await api('/api/action', {{name: a.name, args: a.args, confirmed: true}});
      btn.textContent = a.risk === 'confirm' ? 'Запустить' : 'Выполнить';
      addLog('🔧 ' + a.name + ': ' + (res.result || ''), 'sys');
    }};
    row.appendChild(meta); row.appendChild(btn);
    box.appendChild(row);
  }});
}})();

// ---------- Страж и белые списки ----------
let _wlData = {{hosts: [], integrity: {{}}, auto_adapt: true, locked: false, recent_blocks: []}};
let _uiLang = localStorage.getItem('noah_remote_lang') || 'ru';

function applyRemoteLang() {{
  const en = _uiLang === 'en';
  const map = {{
    'hdrTitle': en ? '🧠 Noah Assistant' : '🧠 Ассистент Ной',
    'tab-btn-chat': en ? 'Chat' : 'Диалог',
    'tab-btn-heavy': en ? 'Heavy Tasks' : 'Тяжёлые фичи',
    'tab-btn-sync': en ? 'PC Sync' : 'Синхронизация ПК',
    'tab-btn-guard': en ? '🛡 Guardian' : '🛡 Страж и Сеть',
    'tab-btn-office': en ? 'Office (Univer)' : 'Офис (Univer)',
    'tab-btn-apps': en ? 'Studio (Appgen)' : 'Студия (Appgen)',
    'tab-btn-share': en ? 'Files (PairDrop)' : 'Файлы (PairDrop)',
    'tab-btn-actions': en ? 'Actions' : 'Действия',
  }};
  Object.entries(map).forEach(([id, txt]) => {{
    const el = document.getElementById(id);
    if (el) (el.querySelector('.desktopNavLabel, .desktopTitle') || el).textContent = txt;
  }});
  document.querySelector('.mobileTitle').textContent = en ? 'Noah' : 'Ной';
  document.getElementById('mobileGreeting').textContent = en ? 'How can I help?' : 'Чем помочь?';
  ['chat', 'deck', 'sync', 'share'].forEach((id, i) => {{
    document.querySelector('#tab-btn-' + id + ' .mobileNavLabel').textContent =
      (en ? ['Chat', 'Deck', 'PC', 'Files'] : ['Чат', 'Пульт', 'ПК', 'Файлы'])[i];
  }});
  const chip = document.getElementById('mobileStatus');
  if (chip.dataset.connected !== 'pending') setMobileConnection(chip.dataset.connected === 'true');
  const qInp = document.getElementById('q');
  if (qInp) qInp.placeholder = en ? 'Message Noah…' : 'Написать Ною…';
  const lt = document.getElementById('langToggle');
  if (lt) lt.textContent = en ? 'EN / RU' : 'RU / EN';
}}

function toggleRemoteLang() {{
  _uiLang = _uiLang === 'en' ? 'ru' : 'en';
  try {{ localStorage.setItem('noah_remote_lang', _uiLang); }} catch (e) {{}}
  applyRemoteLang();
  loadWhitelist();
}}

function renderWhitelistHosts() {{
  const box = document.getElementById('wlHostList');
  if (!box) return;
  const q = (document.getElementById('wlFilter')?.value || '').trim().toLowerCase();
  const items = (_wlData.hosts || []).filter(it => !q || String(it.host || '').toLowerCase().includes(q) || String(it.reason || '').toLowerCase().includes(q));
  box.innerHTML = '';
  if (!items.length) {{
    box.innerHTML = '<span style="opacity:.7">Ничего не найдено.</span>';
    return;
  }}
  items.forEach(it => {{
    const row = document.createElement('div');
    row.className = 'act';
    const left = document.createElement('div');
    const tagCls = it.kind === 'auto' ? 'auto' : (it.kind === 'custom' ? 'custom' : 'base');
    const tagLbl = it.kind === 'auto' ? 'АВТО' : (it.kind === 'custom' ? 'СВОЙ' : 'БАЗА');
    left.innerHTML = '<span class="tag ' + tagCls + '">' + tagLbl + '</span><b></b><br><span></span>';
    left.querySelector('b').textContent = it.host;
    left.querySelector('span:last-child').textContent = it.reason || '';
    row.appendChild(left);
    if (it.kind === 'custom' && !_wlData.locked) {{
      const rm = document.createElement('button');
      rm.className = 'danger';
      rm.textContent = 'Убрать';
      rm.onclick = () => removeWhitelistHost(it.host);
      row.appendChild(rm);
    }}
    box.appendChild(row);
  }});
}}

async function loadWhitelist() {{
  try {{
    const d = await apiGet('/api/whitelist');
    if (!d.ok) return;
    _wlData = d;
    const chip = document.getElementById('guardChip');
    if (chip) {{
      const n = (d.hosts || []).length;
      chip.textContent = (_uiLang === 'en' ? '🛡 Guard: ' : '🛡 Страж: ') + n;
      chip.classList.toggle('warn', Boolean(d.locked));
    }}
    const tog = document.getElementById('wlAutoToggle');
    if (tog) tog.checked = Boolean(d.auto_adapt);
    const gg = document.getElementById('guardGrid');
    if (gg) {{
      const itg = d.integrity || {{}};
      gg.innerHTML = '';
      [
        [_uiLang === 'en' ? 'Total domains' : 'Всего доменов', String((d.hosts || []).length)],
        [_uiLang === 'en' ? 'Base (locked)' : 'Базовые (код)', String(itg.base_count ?? 0)],
        [_uiLang === 'en' ? 'Auto-adapted' : 'Автоадаптировано', String(itg.auto_count ?? 0)],
        [_uiLang === 'en' ? 'Custom' : 'Свои (пользов.)', String(itg.extra_count ?? 0)],
        [_uiLang === 'en' ? 'Mode' : 'Режим', d.locked ? '🔒 Строгий' : '🛡 Активен'],
      ].forEach(([k, v]) => {{
        const b = document.createElement('div');
        b.className = 'statbox';
        b.innerHTML = '<span></span><b></b>';
        b.querySelector('span').textContent = k;
        b.querySelector('b').textContent = v;
        gg.appendChild(b);
      }});
    }}
    const blkBox = document.getElementById('wlBlocksList');
    if (blkBox) {{
      const blks = d.recent_blocks || [];
      blkBox.innerHTML = '';
      if (!blks.length) {{
        blkBox.innerHTML = '<span style="opacity:.7">Блокировок запросов за эту сессию нет.</span>';
      }} else {{
        blks.forEach(b => {{
          const row = document.createElement('div');
          row.className = 'act';
          row.innerHTML = '<div><b></b><br><span></span></div>';
          row.querySelector('b').textContent = '[' + (b.channel || 'сеть') + '] ' + (b.service || b.host || b.url);
          row.querySelector('span').textContent = b.reason || 'не внесён в белые списки';
          blkBox.appendChild(row);
        }});
      }}
    }}
    renderWhitelistHosts();
  }} catch (e) {{}}
}}

async function toggleAutoAdapt(enabled) {{
  const r = await api('/api/whitelist/auto', {{enabled: Boolean(enabled)}});
  document.getElementById('guardNote').textContent = r.message || (enabled ? 'Автоадаптация включена.' : 'Автоадаптация выключена.');
  await loadWhitelist();
}}

async function adaptWhitelistNow() {{
  const r = await api('/api/whitelist/adapt', {{}});
  document.getElementById('guardNote').textContent = r.summary || r.message || 'Адаптация завершена.';
  await loadWhitelist();
}}

async function assessWhitelistHost() {{
  const host = (document.getElementById('wlHostInput')?.value || '').trim();
  const out = document.getElementById('wlAssessOut');
  if (!host) {{ out.textContent = 'Введите домен или URL.'; return; }}
  const r = await api('/api/whitelist/assess', {{host}});
  const v = r.verdict || {{}};
  out.textContent = ((v.allowed ?? v.safe) ? '✅ Безопасен' : '⛔ Заблокирован') +
    ' · Доверие: ' + (v.score ?? 0) + '/100' +
    ' · ' + (v.reason || '') +
    (r.already_allowed ? ' (уже в белом списке)' : '');
}}

async function addWhitelistHost() {{
  const inp = document.getElementById('wlHostInput');
  const host = (inp?.value || '').trim();
  if (!host) return;
  const r = await api('/api/whitelist/add', {{host}});
  document.getElementById('wlAssessOut').textContent = r.message || (r.ok ? 'Добавлено в белый список.' : 'Отклонено.');
  if (r.ok && inp) inp.value = '';
  await loadWhitelist();
}}

async function removeWhitelistHost(host) {{
  const r = await api('/api/whitelist/remove', {{host}});
  document.getElementById('guardNote').textContent = r.message || (r.ok ? 'Удалено.' : 'Нельзя удалить.');
  await loadWhitelist();
}}

loadPersonas();
loadSyncSnapshot();
loadWhitelist();
applyRemoteLang();
if (window.NoahAndroid && typeof window.NoahAndroid.openSettings === 'function') {{
  const cfgBtn = document.getElementById('androidCfgBtn');
  if (cfgBtn) cfgBtn.classList.remove('hidden');
}}

// ---------- PWA установка и Service Worker ----------
let _pwaPrompt = null;
window.addEventListener('beforeinstallprompt', (e) => {{
  e.preventDefault();
  _pwaPrompt = e;
  const btn = document.getElementById('pwaInstallBtn');
  if (btn) btn.classList.remove('hidden');
}});
async function installPwaApp() {{
  if (!_pwaPrompt) return;
  _pwaPrompt.prompt();
  try {{ await _pwaPrompt.userChoice; }} catch (e) {{}}
  _pwaPrompt = null;
  const btn = document.getElementById('pwaInstallBtn');
  if (btn) btn.classList.add('hidden');
}}
if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === '127.0.0.1' || location.hostname === 'localhost')) {{
  navigator.serviceWorker.register('/sw.js').catch(() => {{}});
}}

// ---------- Мобильный пульт (Медиа, Задачи, Сценарии, Коуч) ----------
async function loadRemoteDeck() {{
  try {{
    const d = await apiGet('/api/deck');
    if (!d || !d.ok) return;
    const m = d.media || {{}};
    const mEl = document.getElementById('deckMediaTrack');
    if (mEl) {{
      const ttl = (m.title || '').trim();
      const art = (m.artist || '').trim();
      mEl.textContent = ttl ? (art ? (art + ' — ' + ttl) : ttl) + ' [' + (m.status || 'playing') + ']' : 'Нет активного трека';
    }}
    const tBox = document.getElementById('deckTasksList');
    if (tBox) {{
      const tasks = (d.home && d.home.tasks) || [];
      tBox.innerHTML = '';
      if (!tasks.length) {{
        tBox.innerHTML = '<span style="opacity:.7">Задач пока нет.</span>';
      }} else {{
        tasks.slice(0, 8).forEach(it => {{
          const row = document.createElement('div');
          row.className = 'act';
          const lbl = document.createElement('span');
          lbl.textContent = (it.done ? '✅ ' : '⬜ ') + (it.title || '');
          const btn = document.createElement('button');
          btn.textContent = it.done ? 'Вернуть' : 'Готово';
          btn.onclick = () => deckToggleTask(it.id);
          row.appendChild(lbl);
          row.appendChild(btn);
          tBox.appendChild(row);
        }});
      }}
    }}
    const wBox = document.getElementById('deckWorkflowsList');
    if (wBox) {{
      const wfs = d.workflows || [];
      wBox.innerHTML = '';
      if (!wfs.length) {{
        wBox.innerHTML = '<span style="opacity:.7">Сценариев Workflow пока нет.</span>';
      }} else {{
        wfs.forEach(wf => {{
          const row = document.createElement('div');
          row.className = 'act';
          const info = document.createElement('div');
          const b = document.createElement('b');
          b.textContent = wf.name || wf.id;
          const sp = document.createElement('div');
          const spSpan = document.createElement('span');
          spSpan.textContent = String(wf.step_count || 0) + ' шагов · ' + String(wf.trigger_type || 'manual')
            + (wf.enabled === false ? ' · авто выкл.' : '');
          sp.appendChild(spSpan);
          info.appendChild(b);
          info.appendChild(sp);
          const btn = document.createElement('button');
          btn.textContent = '▶ Запустить';
          btn.onclick = () => runRemoteWorkflow(wf.id);
          row.appendChild(info);
          row.appendChild(btn);
          wBox.appendChild(row);
        }});
      }}
    }}
  }} catch (e) {{}}
}}

async function sendMediaCmd(command) {{
  const r = await api('/api/media', {{command}});
  const m = r.media || {{}};
  const mEl = document.getElementById('deckMediaTrack');
  if (mEl) {{
    if (r.ok === false) {{
      mEl.textContent = r.message || r.error || 'Не удалось выполнить команду';
      return;
    }}
    const ttl = (m.title || '').trim();
    mEl.textContent = ttl ? ttl + ' [' + (m.status || 'ok') + ']' : (r.message || 'Выполнено');
  }}
}}

async function deckAddTask() {{
  const inp = document.getElementById('deckTaskInput');
  const title = (inp && inp.value || '').trim();
  if (!title) return;
  inp.value = '';
  await api('/api/home', {{action: 'task_add', title}});
  await loadRemoteDeck();
}}

async function deckToggleTask(id) {{
  await api('/api/home', {{action: 'task_toggle', id}});
  await loadRemoteDeck();
}}

async function runRemoteWorkflow(id) {{
  const r = await api('/api/workflows/run', {{id}});
  const out = document.getElementById('deckCoachOut');
  if (out) out.textContent = r.summary || r.error || JSON.stringify(r);
}}

async function runRemoteCoach(mode) {{
  const out = document.getElementById('deckCoachOut');
  if (out) out.textContent = 'Анализирую экран ПК…';
  const r = await api('/api/coach', {{mode}});
  if (out) out.textContent = r.advice || r.translated_text || r.error || JSON.stringify(r);
}}

async function toggleRemoteDnd(minutes) {{
  const r = await api('/api/companion_life', {{action: 'set_dnd', minutes}});
  const out = document.getElementById('deckCoachOut');
  if (out) {{
    if (!r.ok) {{
      out.textContent = r.error || 'Ошибка';
    }} else if (!minutes || !(r.status && r.status.dnd_active)) {{
      out.textContent = '☀ Тихий режим выключен.';
    }} else {{
      out.textContent = '🌙 Тихий режим включён на ' + minutes + ' мин.';
    }}
  }}
}}

async function requestRemoteProactive() {{
  const out = document.getElementById('deckCoachOut');
  if (out) out.textContent = 'Собираю обстановку…';
  const r = await api('/api/companion_life', {{action: 'pulse_now', force: true}});
  const ev = r && r.event;
  if (out) {{
    if (ev && ev.title) out.textContent = '✦ ' + ev.title + ': ' + (ev.text || '');
    else out.textContent = (r && r.status && r.status.dnd_active) ? '🌙 Включён тихий режим.' : 'Ной на посту — всё штатно.';
  }}
}}

// ---------- Устойчивый live-polling с exponential backoff ----------
let _pollBackoffMs = 4000;
let _pairedPollFailures = 0;
function showPairedSessionUnavailable(unavailable) {{
  if (!PAIRED) return;
  const banner = document.getElementById('pairedSessionUnavailable');
  banner.classList.toggle('hidden', !unavailable);
  const settings = document.getElementById('pairedSessionSettings');
  settings.classList.toggle('hidden', !window.NoahAndroid || typeof window.NoahAndroid.openSettings !== 'function');
  const dot = document.querySelector('.dot');
  if (dot && unavailable) dot.style.background = 'var(--bad)';
  document.getElementById('status').textContent = unavailable ? 'QR-сессия недоступна' : 'Подключено по QR';
}}

async function pollEventsLoop() {{
  try {{
    if (!PAIRED) {{
      const c = await apiGet('/api/confirms');
      renderConfirms(c.items || []);
    }}
    const accessRequest = ++_mobileAccessRequested;
    const response = await fetch('/api/events?since=' + _lastEvTs, {{headers: _authHdr(), cache: 'no-store'}});
    if (!response.ok) {{
      setMobileConnection(false);
      if (response.status < 500) {{
        if (PAIRED && response.status === 401) {{
          applyMobileScreenAccess({{screen_allowed:false, control_allowed:false}}, accessRequest);
          document.getElementById('mobileScreenRevoked').classList.add('hidden');
          showPairedSessionUnavailable(true);
        }}
        _pairedPollFailures = 0;
        _pollBackoffMs = 16000;
        return;
      }}
      throw new Error('poll failed: ' + response.status);
    }}
    const ev = await response.json();
    applyMobileScreenAccess(ev, accessRequest);
    showPairedSessionUnavailable(false);
    _pairedPollFailures = 0;
    (ev.events || []).forEach(it => {{
      _lastEvTs = Math.max(_lastEvTs, Number(it.ts || 0));
      if (it.type === 'notify.show') addLog('🔔 ' + it.title + ': ' + it.text, 'sys');
      if (it.type === 'heavy.done') loadHeavyJobs();
    }});
    _pollBackoffMs = 4000;
    setMobileConnection(true);
    const dot = document.querySelector('.dot');
    if (dot) dot.style.background = 'var(--ok)';
  }} catch (e) {{
    setMobileConnection(false);
    _pollBackoffMs = Math.min(16000, _pollBackoffMs * 2);
    const dot = document.querySelector('.dot');
    if (dot) dot.style.background = 'var(--warn)';
    if (PAIRED && ++_pairedPollFailures === 2 && window.NoahAndroid
        && typeof window.NoahAndroid.reconnectPairedTransport === 'function') {{
      window.NoahAndroid.reconnectPairedTransport();
    }}
  }} finally {{
    setTimeout(pollEventsLoop, _pollBackoffMs);
  }}
}}
setTimeout(pollEventsLoop, 2500);
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "NoahRemote/" + __version__
    state: _RemoteState = None  # type: ignore[assignment]

    def _token_ok(self, parsed, *, allow_app_cookie: bool = False, allow_app_ptok: bool = False) -> bool:
        import hmac
        tok = self.headers.get("X-Noah-Token") or ""
        q = parse_qs(parsed.query)
        mobile_token = tok or (q.get("token", [""])[0] if parsed.path == "/" else "")
        pairing = getattr(self.state, "mobile_pairing", None)
        if mobile_token and pairing is not None and pairing.accepts(mobile_token):
            if not mobile_route_allowed(self.command, parsed.path):
                return False
            self._paired_mobile_token = mobile_token
            return True
        if tok:
            return hmac.compare_digest(tok, self.state._token)
        auth = str(self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            btok = auth[7:].strip()
            if btok:
                if hmac.compare_digest(btok, self.state._token):
                    self._noah_api_key_context = None
                    return True
                # Generated Noah API keys are deliberately accepted only by the
                # OpenAI-compatible surface, never by the broader remote-control API.
                if parsed.path.startswith("/v1/"):
                    try:
                        from noah.api_keys import authenticate
                        context = authenticate(btok)
                    except Exception:
                        context = None
                    if context:
                        self._noah_api_key_context = context
                        return True
        q = parse_qs(parsed.query)
        qtok = q.get("token", [""])[0]
        if qtok:
            return hmac.compare_digest(qtok, self.state._token)
        if allow_app_ptok:
            ptok = q.get("ptok", [""])[0]
            expected_ptok = _derive_app_preview_token(self.state._token)
            if ptok and expected_ptok and hmac.compare_digest(ptok, expected_ptok):
                return True
        if allow_app_cookie:
            raw_cookie = self.headers.get("Cookie") or ""
            for part in raw_cookie.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "noah_tok" and v:
                    return hmac.compare_digest(v, self.state._token)
        return False

    def _log_api_activity(self, action: str, *, model: str = "", outcome: str = "ok") -> None:
        """Audit generated-key API use without recording prompts, replies, or secrets."""
        context = getattr(self, "_noah_api_key_context", None)
        if context is None:
            return
        try:
            from noah import journal
            key_id = str(context.get("id") or "unknown")[:32]
            safe_model = " ".join(str(model or "").split())[:100]
            journal.log(
                "api_activity", str(action)[:80],
                detail=f"key_id={key_id} model={safe_model or '-'} outcome={str(outcome)[:32]}",
            )
        except Exception:
            pass

    def _api_key_allows(self, scope: str, model: str = "") -> bool:
        context = getattr(self, "_noah_api_key_context", None)
        if context is None:
            return True  # legacy device token; retain existing behavior
        # Never expose generated bearer credentials over plaintext LAN HTTP.
        # Loopback clients are local to this PC; remote clients need a TLS proxy.
        try:
            import ipaddress
            import ssl
            peer = ipaddress.ip_address(str(self.client_address[0]).split("%", 1)[0])
            if not peer.is_loopback and not isinstance(self.connection, ssl.SSLSocket):
                return False
        except Exception:
            return False
        if scope not in (context.get("scopes") or []):
            return False
        allowed_models = context.get("models") or []
        return not model or not allowed_models or model in allowed_models

    def _openai_provider_map(self):
        """Configured model IDs that this API can actually serve directly."""
        from noah.brains import Router
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
        brains = cfg.get("brains") or {}
        router = Router(brains, cfg.get("privacy"))
        from noah.brains.local_catalog import api_model_providers
        context = getattr(self, "_noah_api_key_context", None) or {}
        return router, api_model_providers(router, brains.get("local") or {},
                                           model_engine=context.get("model_engine") or "")

    def _openai_local_alias(self):
        """Resolve the legacy alias to inference only, never to the panel chat bus."""
        from noah.brains import Router
        from noah.brains.local_catalog import api_model_providers
        from noah.config import load as load_cfg

        cfg = load_cfg() or {}
        brains = cfg.get("brains") or {}
        local = brains.get("local") or {}
        engine = str(local.get("provider") or "ollama").lower()
        router = Router(brains, cfg.get("privacy"))
        providers = api_model_providers(router, local, model_engine=engine)
        field = "model" if engine == "llamacpp" else "preferred_model"
        selected = str(local.get(field) or "auto").strip()
        if selected.lower() == "auto":
            return next(iter(providers.values()), None)
        return providers.get(selected)

    def _sse_begin(self, req_id: str, model: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self._sse_req_id = req_id
        self._sse_model = model
        self._sse_created = int(time.time())
        self._sse_delta({"role": "assistant"})

    def _sse_delta(self, delta: dict) -> None:
        payload = {"id": getattr(self, "_sse_req_id", "chatcmpl-noah"),
                   "object": "chat.completion.chunk",
                   "created": getattr(self, "_sse_created", int(time.time())),
                   "model": getattr(self, "_sse_model", "noah-local"),
                   "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
        self.wfile.write(("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8"))
        self.wfile.flush()

    def _sse_finish(self) -> None:
        payload = {"id": getattr(self, "_sse_req_id", "chatcmpl-noah"),
                   "object": "chat.completion.chunk",
                   "created": getattr(self, "_sse_created", int(time.time())),
                   "model": getattr(self, "_sse_model", "noah-local"),
                   "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
        self.wfile.write(("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self._log_api_activity("chat.complete", model=getattr(self, "_sse_model", ""), outcome="ok_stream")

    def _openai_error(self, code: int, message: str, *, error_type: str = "invalid_request_error",
                      error_code: str | None = None) -> None:
        error = {"message": str(message), "type": str(error_type)}
        if error_code:
            error["code"] = str(error_code)
        self._json(code, {"error": error})

    def _json(self, code: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if self.path.startswith(("/api/mobile-pairing/", "/api/mobile-screen/")):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _html(self, code: int, html: str) -> None:
        data = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file_bytes(self, file_path: Path, ctype: str = "application/octet-stream", *, attachment: bool = True) -> None:
        raw_bytes = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if attachment:
            ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", file_path.name) or "file.bin"
            utf8_name = quote(file_path.name, safe="")
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{utf8_name}',
            )
        self.send_header("Content-Length", str(len(raw_bytes)))
        self.end_headers()
        self.wfile.write(raw_bytes)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/manifest.webmanifest":
            from noah.remote.pwa import build_pwa_manifest
            raw = json.dumps(build_pwa_manifest(), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/sw.js":
            from noah.remote.pwa import build_service_worker_js
            raw = build_service_worker_js().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/icon.svg":
            from noah.remote.pwa import PWA_ICON_SVG
            raw = PWA_ICON_SVG.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/api/deck":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            from noah.remote.pwa import build_remote_deck_snapshot
            self._json(200, build_remote_deck_snapshot())
            return
        if parsed.path == "/":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен обязателен"})
                return
            mobile = getattr(self, "_paired_mobile_token", "")
            transport = None
            if mobile and self.headers.get("X-Noah-Via") == "relay":
                transport = {"relayKey": self.headers.get("X-Relay-Key", ""),
                             "node": self.headers.get("X-Noah-Node", ""),
                             "device": self.headers.get("X-Noah-Device-Id", "")}
            page = _html_page(mobile or self.state._token, paired=bool(mobile), transport=transport)
            self._html(200, page)
            return
        if parsed.path == "/office":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._html(200, _html_page(self.state._token).replace(
                "showTab('chat-tab'", "showTab('office-tab'"
            ))
            return
        if parsed.path == "/api/office/list":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "files": list_office_files()})
            return
        if parsed.path == "/api/office/open":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            self._json(200, read_office_document(q.get("path", [""])[0]))
            return
        if parsed.path.startswith("/api/webhook/"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            rule_id = unquote(parsed.path[len("/api/webhook/"):]).strip("/")
            from noah.actions.n8n import trigger_local_rule
            self._json(200, trigger_local_rule(rule_id, payload={"method": "GET"}))
            return
        if parsed.path == "/api/status":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            if getattr(self, "_paired_mobile_token", ""):
                self._json(200, {"ok": True, "core": self.state.bus.connected})
                return
            q = parse_qs(parsed.query)
            probe = q.get("probe", ["0"])[0].strip().lower() in ("1", "true", "yes", "on")
            cores_payload = {}
            try:
                from noah.remote_live import cores_payload
                cores_payload = cores_payload(probe_health=probe)
            except Exception:
                cores_payload = {"cores": []}
            cores_info = cores_payload.get("cores") or []
            self._json(200, {
                "ok": True,
                "version": __version__,
                "core": self.state.bus.connected,
                "actions": len(REGISTRY),
                "device": self.state._profile.get("device"),
                "relay": get_relay_status(),
                "cores": [c.get("name") for c in cores_info],
                "cores_health": probe,
            })
            return
        if parsed.path == "/api/cores":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            probe = q.get("probe", ["0"])[0].strip().lower() in ("1", "true", "yes", "on")
            try:
                from noah.remote_live import cores_payload
                payload = cores_payload(probe_health=probe)
                self._json(200, {
                    "ok": True,
                    "cores": payload.get("cores", []),
                    "report": payload.get("report", ""),
                    "probe": probe,
                })
            except Exception as exc:
                self._json(500, {"ok": False, "error": str(exc)})
            return
        if parsed.path == "/api/relay/status":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "relay": get_relay_status()})
            return
        if parsed.path == "/api/pairing":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            with _STATE_LOCK:
                srv = _ACTIVE_SERVER
            cur_port = srv.port if srv is not None else DEFAULT_PORT
            rel = get_relay_status()
            self._json(200, {
                "ok": True,
                "lan_ips": lan_ip_candidates(),
                "port": cur_port,
                "relay": rel,
                "uri": build_mobile_connect_uri(port=cur_port, token=self.state._token),
            })
            return
        if parsed.path == "/api/sync":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            sid = q.get("session", [""])[0]
            if getattr(self, "_paired_mobile_token", ""):
                from noah.remote_live import collect_pc_monitor

                sessions = list_chat_sessions(limit=25)
                cur = sid or (sessions[0]["session"] if sessions else "")
                monitor = collect_pc_monitor()
                relay = get_relay_status()
                self._json(200, {
                    "ok": True,
                    "sessions": sessions,
                    "active_session": cur,
                    "history": get_session_messages(cur, limit=120) if cur else [],
                    "screen_allowed": self.state.mobile_pairing.screen_allowed(self._paired_mobile_token),
                    "control_allowed": self.state.mobile_pairing.screen_allowed(self._paired_mobile_token, control=True),
                    "monitor": {key: monitor[key] for key in (
                        "cpu_pct", "ram_used_gb", "ram_total_gb", "disk_free_gb", "local_model"
                    ) if key in monitor},
                    "relay": {key: bool(relay.get(key)) for key in ("configured", "connected")},
                })
                return
            self._json(200, collect_full_sync(
                pending_confirms=self.state.list_confirms(),
                relay_status=get_relay_status(),
                session_id=sid,
            ))
            return
        if parsed.path == "/api/monitor":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            from noah.remote.telegram_bridge import collect_pc_monitor
            self._json(200, {
                **collect_pc_monitor(),
                "pending_confirms": len(self.state.list_confirms()),
                "core_connected": self.state.bus.connected,
            })
            return
        if parsed.path == "/api/sessions":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "sessions": list_chat_sessions(limit=40)})
            return
        if parsed.path.startswith("/api/sessions/") and parsed.path.endswith("/messages"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            sid = unquote(parsed.path[len("/api/sessions/"):-len("/messages")]).strip("/")
            self._json(200, {"ok": True, "session": sid, "messages": get_session_messages(sid, limit=200)})
            return
        if parsed.path == "/api/profiles":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, profiles_snapshot())
            return
        if parsed.path == "/api/reminders":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, reminders_snapshot())
            return
        if parsed.path in ("/api/contacts", "/api/projects", "/api/habits", "/api/personal"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            pers = personal_snapshot()
            if parsed.path == "/api/personal":
                self._json(200, {"ok": True, **pers})
            else:
                key = parsed.path.rsplit("/", 1)[-1]
                self._json(200, {"ok": True, key: pers.get(key) or []})
            return
        if parsed.path == "/api/confirms":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "items": self.state.list_confirms()})
            return
        if parsed.path == "/api/events":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            try:
                since = float(q.get("since", ["0"])[0] or 0.0)
            except ValueError:
                since = 0.0
            mobile = getattr(self, "_paired_mobile_token", "")
            if mobile:
                pairing = self.state.mobile_pairing
                self._json(200, {"ok": True, "events": [],
                                 "screen_allowed": pairing.screen_allowed(mobile),
                                 "control_allowed": pairing.screen_allowed(mobile, control=True)})
            else:
                self._json(200, {"ok": True, "events": self.state.events_since(since)})
            return
        if parsed.path == "/api/mobile-screen/ice":
            if not self._token_ok(parsed):
                self._json(401, {"ok": False})
                return
            if not self.state.mobile_pairing.screen_allowed(getattr(self, "_paired_mobile_token", "")):
                self._json(403, {"ok": False, "message": "Требуется QR с разрешением на экран."})
                return
            if self.headers.get("X-Noah-Via") != "relay":
                self._json(200, {"ok": True, "iceServers": [], "iceTransportPolicy": "all"})
                return
            from noah.remote.screen_turn import screen_turn_from_env
            turn = screen_turn_from_env() if self.client_address[0] == "127.0.0.1" else None
            identity = self.state.mobile_pairing.screen_turn_identity(self._paired_mobile_token)
            if turn is None or identity is None:
                self._json(409, {"ok": False, "message": "Для экрана вне локальной сети укажите TURN-сервер в настройках запуска Ноя на ПК."})
                return
            self._json(200, {"ok": True, "iceServers": [turn.ice_server(identity)], "iceTransportPolicy": "relay"})
            return
        if parsed.path == "/api/mobile-screen":
            if not self._token_ok(parsed):
                self._json(401, {"ok": False})
                return
            mobile = getattr(self, "_paired_mobile_token", "")
            pairing = self.state.mobile_pairing
            if not pairing.screen_allowed(mobile):
                self._json(403, {"ok": False})
                return
            if parsed.query:
                self._json(400, {"ok": False})
                return
            if not pairing.screen_allowed(mobile, capture=True):
                self._json(429 if pairing.screen_allowed(mobile) else 403, {"ok": False})
                return
            try:
                payload = capture_mobile_screen()
            except Exception:
                self._json(503, {"ok": False, "message": "Экран ПК недоступен."})
                return
            if not pairing.screen_allowed(mobile):
                self._json(403, {"ok": False})
                return
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if parsed.path == "/api/screenshot":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            raw_flag = q.get("raw", ["0"])[0] in ("1", "true", "yes")
            fname = q.get("file", [""])[0]
            if fname:
                f = resolve_screenshot_file(fname)
                if f is None:
                    self._json(404, {"ok": False, "message": "Скриншот не найден."})
                    return
                self._send_file_bytes(f, "image/png", attachment=False)
                return
            shot = capture_pc_screenshot()
            if raw_flag and shot.get("ok") and shot.get("path"):
                self._send_file_bytes(Path(shot["path"]), "image/png", attachment=False)
                return
            shot.pop("path", None)
            self._json(200 if shot.get("ok") else 500, shot)
            return
        if parsed.path == "/api/backups":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "items": backups_list()})
            return
        if parsed.path == "/api/heavy":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "jobs": list_heavy_jobs()})
            return
        if parsed.path.startswith("/api/heavy/"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            tail = parsed.path[len("/api/heavy/"):].strip("/")
            parts = tail.split("/")
            job_id = unquote(parts[0])
            if len(parts) == 3 and parts[1] == "artifact":
                try:
                    idx = int(parts[2])
                except ValueError:
                    self._json(400, {"ok": False, "error": "Неверный индекс артефакта."})
                    return
                ap = get_heavy_artifact_path(job_id, idx)
                if ap is None:
                    self._json(404, {"ok": False, "error": "Артефакт не найден."})
                    return
                self._send_file_bytes(ap)
                return
            job = get_heavy_job(job_id)
            if job is None:
                self._json(404, {"ok": False, "error": "Задача не найдена."})
                return
            self._json(200, {"ok": True, "job": job})
            return
        if parsed.path == "/api/hardware":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            ua = q.get("ua", [""])[0]
            width = int(q.get("width", ["0"])[0] or 0)
            profile = device_profile(ua, width)
            self.state.set_device_profile(profile)
            self._json(200, {"ok": True, "profile": profile})
            return
        if parsed.path == "/api/memory":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            query_str = q.get("q", [""])[0]
            try:
                limit = max(1, min(100, int(q.get("limit", ["20"])[0] or 20)))
            except ValueError:
                limit = 20
            self._json(200, {"ok": True, "memory": memory_snapshot(query=query_str, limit=limit)})
            return
        if parsed.path == "/api/quick":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {
                "ok": True,
                "quick": self.state._profile.get("quick", []),
                "device": self.state._profile.get("device"),
            })
            return
        if parsed.path == "/api/actions":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            items = [{"name": a.name, "risk": a.risk_for({}), "args": {}}
                     for a in sorted(REGISTRY.values(), key=lambda x: (x.risk_for({}), x.name))]
            self._json(200, {"ok": True, "actions": items})
            return
        if parsed.path == "/api/whitelist":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            from noah.supervisor import (
                ALLOWED_HOSTS,
                get_allowed_hosts,
                get_recent_whitelist_blocks,
                is_auto_adapt_enabled,
                is_whitelist_locked,
                verify_whitelist_integrity,
            )
            from noah.config import load as _load_cfg
            _cfg = _load_cfg() or {}
            _sec = _cfg.get("security") or {}
            _base_set = {h for h, _w in ALLOWED_HOSTS}
            _auto_set = {
                str(x.get("host") or "").strip().lower()
                for x in (_sec.get("allowed_hosts_auto") or [])
                if isinstance(x, dict) and x.get("host")
            }
            hosts_payload = []
            for h, w in get_allowed_hosts():
                hl = str(h or "").strip().lower()
                kind = "base" if hl in _base_set else ("auto" if hl in _auto_set else "custom")
                hosts_payload.append({"host": h, "reason": w, "kind": kind})
            self._json(200, {
                "ok": True,
                "hosts": hosts_payload,
                "auto_adapt": is_auto_adapt_enabled(),
                "locked": is_whitelist_locked(),
                "integrity": verify_whitelist_integrity(),
                "recent_blocks": get_recent_whitelist_blocks(20),
            })
            return
        if parsed.path == "/api/personas":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            try:
                from noah import personas as _personas_mod
                self._json(200, {
                    "ok": True,
                    "items": _personas_mod.list_personas(),
                    "active": _personas_mod.active_slug(),
                })
            except Exception as exc:
                self._json(200, {"ok": False, "items": [], "active": "", "error": str(exc)})
            return
        if parsed.path == "/api/apps":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            try:
                from noah.actions.appgen import _app_kind, _apps_dir
                ad = _apps_dir()
                apps = []
                if os.path.isdir(ad):
                    for slug in sorted(os.listdir(ad)):
                        full = os.path.join(ad, slug)
                        if os.path.isdir(full):
                            apps.append({"slug": slug, "kind": _app_kind(full)})
                self._json(200, {"ok": True, "apps": apps})
            except Exception as exc:
                self._json(200, {"ok": False, "apps": [], "error": str(exc)})
            return
        if parsed.path.startswith("/app/"):
            if not self._token_ok(parsed, allow_app_cookie=True, allow_app_ptok=True):
                self._json(401, {"error": "токен"})
                return
            from noah.actions.appgen import _apps_dir, _safe_app_file, _slug
            tail = parsed.path[len("/app/"):]
            parts = tail.split("/", 1)
            raw_slug = unquote(parts[0] or "")
            rel = unquote(parts[1]) if len(parts) > 1 and parts[1] else "index.html"
            app_dir = os.path.join(_apps_dir(), _slug(raw_slug))
            target = _safe_app_file(app_dir, rel) if os.path.isdir(app_dir) else None
            if not target or not os.path.isfile(target):
                self._json(404, {"error": "файл приложения не найден"})
                return
            ext = os.path.splitext(target)[1].lower()
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".svg": "image/svg+xml",
                ".json": "application/json; charset=utf-8",
            }.get(ext, "text/plain; charset=utf-8")
            raw_bytes = Path(target).read_bytes()
            q = parse_qs(parsed.query)
            used_ptok = bool(q.get("ptok", [""])[0] and not q.get("token", [""])[0])
            if ext == ".html" and used_ptok:
                ptok_val = _derive_app_preview_token(self.state._token)
                raw_bytes = _inject_ptok_into_app_html(
                    raw_bytes.decode("utf-8", errors="replace"),
                    ptok_val,
                ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self' 'unsafe-inline' data: blob:; frame-ancestors 'self'",
            )
            if rel == "index.html" and not used_ptok:
                self.send_header("Set-Cookie", f"noah_tok={self.state._token}; HttpOnly; SameSite=Strict; Path=/app/")
            self.send_header("Content-Length", str(len(raw_bytes)))
            self.end_headers()
            self.wfile.write(raw_bytes)
            return
        if parsed.path == "/api/keys":
            # Management uses the existing full device token; generated keys
            # cannot create or revoke credentials.
            if not self._token_ok(parsed):
                self._json(401, {"ok": False, "error": "unauthorized"})
                return
            from noah.api_keys import list_keys
            self._json(200, {"ok": True, "keys": list_keys()})
            return
        if parsed.path == "/v1/models":
            if not self._token_ok(parsed):
                self._openai_error(401, "Invalid Noah API key", error_type="authentication_error",
                                   error_code="invalid_api_key")
                return
            if not self._api_key_allows("models:read"):
                self._log_api_activity("models.list", outcome="denied_scope")
                self._openai_error(403, "API key scope does not allow model listing", error_type="permission_error",
                                   error_code="insufficient_scope")
                return
            now = int(time.time())
            models = [{"id": "noah-local", "object": "model", "created": now, "owned_by": "noah"}]
            try:
                _router, _providers = self._openai_provider_map()
                for _mname, _provider in sorted(_providers.items()):
                    if _mname and _mname != "noah-local":
                        models.append({"id": _mname, "object": "model", "created": now,
                                       "owned_by": str(getattr(_provider, "provider", "local") or "local")})
            except Exception:
                pass
            key_ctx = getattr(self, "_noah_api_key_context", None)
            if key_ctx is not None and key_ctx.get("models"):
                allowed = set(key_ctx["models"])
                models = [m for m in models if m.get("id") in allowed]
            self._log_api_activity("models.list", outcome=f"ok count={len(models)}")
            self._json(200, {"object": "list", "data": models})
            return
        if parsed.path == "/api/share":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "files": list_shared_files(skip_links=bool(getattr(self, "_paired_mobile_token", "")))})
            return
        if parsed.path.startswith("/api/share/"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            raw_name = unquote(parsed.path[len("/api/share/"):])
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
                self._json(404, {"error": err or "файл не найден"})
                return
            target = _share_dir() / clean_name
            if not target.is_file() or (getattr(self, "_paired_mobile_token", "") and (target.is_symlink() or target.resolve().parent != target.parent.resolve())):
                self._json(404, {"error": "файл не найден"})
                return
            self._send_file_bytes(target)
            return
        self._json(404, {"error": "нет такого пути"})

    def _exchange_mobile_pairing(self) -> None:
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 1 <= n <= 512:
                raise ValueError("invalid body size")
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("invalid body")
        except (ValueError, OSError):
            self._json(400, {"ok": False, "error": "Неверный запрос подключения."})
            return
        token = self.state.mobile_pairing.exchange(body.get("code"))
        if token is None:
            self._json(403, {"ok": False, "error": "Код недействителен. Создайте новый QR на ПК."})
            return
        self._json(200, {"ok": True, "token": token})

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/mobile-pairing/exchange":
            if self.headers.get("X-Noah-Via"):
                self._json(403, {"ok": False, "error": "Первичное подключение доступно только в LAN."})
                return
            self._exchange_mobile_pairing()
            return
        if not self._token_ok(parsed):
            if parsed.path.startswith("/v1/"):
                self._openai_error(401, "Invalid Noah API key", error_type="authentication_error",
                                   error_code="invalid_api_key")
            else:
                self._json(401, {"error": "токен"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
        except Exception:
            if parsed.path.startswith("/v1/"):
                self._openai_error(400, "Invalid Content-Length")
            else:
                self._json(400, {"error": "некорректный Content-Length"})
            return
        if n < 0:
            if parsed.path.startswith("/v1/"):
                self._openai_error(400, "Invalid Content-Length")
            else:
                self._json(400, {"error": "отрицательный Content-Length"})
            return
        max_body = MAX_OPENAI_REQUEST_BYTES if parsed.path == "/v1/chat/completions" else 40 * 1024 * 1024
        if getattr(self, "_paired_mobile_token", "") and parsed.path in ("/api/share/upload", "/api/share/chunk"):
            max_body = 512 * 1024
        if parsed.path == "/api/mobile-screen/offer":
            max_body = 16 * 1024
        if n > max_body:
            if parsed.path.startswith("/v1/"):
                self._openai_error(413, "Request body is too large",
                                   error_type="request_too_large", error_code="request_too_large")
            else:
                self._json(413, {"error": "слишком большое тело запроса"})
            return
        try:
            raw_body = self.rfile.read(n) if n > 0 else b""
            body = json.loads(raw_body.decode("utf-8", errors="replace") or "{}")
            if not isinstance(body, dict):
                body = {}
        except Exception:
            if parsed.path.startswith("/v1/"):
                self._openai_error(400, "Request body must be valid UTF-8 JSON")
            else:
                self._json(400, {"error": "плохой JSON"})
            return

        if parsed.path == "/api/mobile-screen/offer":
            turn = None
            if self.headers.get("X-Noah-Via"):
                from noah.remote.screen_turn import screen_turn_from_env
                if self.headers.get("X-Noah-Via") == "relay" and self.client_address[0] == "127.0.0.1":
                    turn = screen_turn_from_env()
                if turn is None:
                    self._json(409, {"ok": False, "message": "Для экрана вне локальной сети укажите TURN-сервер в настройках запуска Ноя на ПК."})
                    return
            token = getattr(self, "_paired_mobile_token", "")
            pairing = self.state.mobile_pairing
            if not pairing.screen_allowed(token):
                self._json(403, {"ok": False, "message": "Требуется QR с разрешением на просмотр экрана."})
                return
            if not isinstance(body, dict) or not isinstance(body.get("sdp"), str):
                self._json(400, {"ok": False, "message": "Некорректный запрос WebRTC."})
                return
            control = body.get("control") is True
            if control and not pairing.screen_allowed(token, control=True):
                self._json(403, {"ok": False, "message": "Требуется отдельный QR для управления ПК."})
                return
            from noah.remote.screen_rtc import screen_rtc_unavailable_reason
            if reason := screen_rtc_unavailable_reason():
                self._json(409, {"ok": False, "message": reason})
                return
            try:
                answer = self.state.screen_rtc.answer(body["sdp"], self.client_address[0],
                                                      lambda: pairing.screen_allowed(token),
                                                      (lambda: pairing.screen_allowed(token, control=True)) if control else None,
                                                      turn=turn)
            except Exception:
                self._json(409, {"ok": False, "message": "Не удалось согласовать прямое подключение WebRTC."})
                return
            self._json(200, answer)
            return

        if parsed.path in ("/api/mobile-pairing/issue", "/api/mobile-pairing/revoke", "/api/mobile-pairing/revoke-screen"):
            import hmac
            if (self.client_address[0] != "127.0.0.1"
                    or self.headers.get("X-Noah-Via")
                    or not hmac.compare_digest(self.headers.get("X-Noah-Token", ""), self.state._token)):
                self._json(403, {"ok": False, "error": "Требуется доступ с ПК Ноя."})
                return
            if parsed.path.endswith("/revoke-screen"):
                self.state.mobile_pairing.revoke_screen()
                self._json(200, {"ok": True})
                return
            if parsed.path.endswith("/revoke"):
                self.state.mobile_pairing.revoke_all()
                self._json(200, {"ok": True})
                return
            control = body.get("control") is True
            screen = body.get("screen") is True or control
            if screen:
                from noah.remote.screen_rtc import screen_rtc_unavailable_reason
                if reason := screen_rtc_unavailable_reason():
                    self._json(409, {"ok": False, "error": reason})
                    return
            from ipaddress import IPv4Address, IPv4Network
            networks = tuple(IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
            hosts = [host for host in lan_ip_candidates() if ":" not in host
                     and any(IPv4Address(host) in network for network in networks)]
            if not hosts:
                self._json(409, {"ok": False, "error": "Не найден LAN-адрес ПК. Подключитесь к Wi-Fi или Ethernet."})
                return
            code, seconds = self.state.mobile_pairing.issue(screen=screen, control=control)
            fields = {"pair": code, "lan": f"{hosts[0]}:{self.server.server_port}"}
            from noah.remote.relay_client import external_api_relay_base
            with _STATE_LOCK:
                relay = _ACTIVE_RELAY
            if (relay is not None and relay.mobile_pairing is self.state.mobile_pairing
                    and not relay.require_trusted_device and not relay.trusted_devices):
                base = external_api_relay_base(relay.raw_url)
                # The mobile web UI uses origin-relative API paths.
                if (base and not urlparse(base).path and len(relay.node_id) <= 128
                        and all(33 <= ord(c) <= 126 for c in relay.client_key)):
                    candidate = {**fields, "relay": base, "node": relay.node_id}
                    if relay.client_key:
                        candidate["rk"] = relay.client_key
                    if len(urlencode(candidate)) <= 900:
                        fields = candidate
            uri = "noah://connect?" + urlencode(fields)
            self._json(200, {"ok": True, "uri": uri, "expires_in": seconds, "via_relay": "relay" in fields, "screen": screen, "control": control})
            return

        if parsed.path == "/api/keys":
            from noah.api_keys import create_key, revoke_key
            action = str(body.get("action") or "create").strip().lower()
            try:
                if action == "create":
                    result = create_key(
                        str(body.get("name") or ""),
                        scopes=body.get("scopes") if isinstance(body.get("scopes"), list) else None,
                        models=body.get("models") if isinstance(body.get("models"), list) else None,
                        expires_in=body.get("expires_in"),
                    )
                    self._json(201, {"ok": True, "key": result})
                elif action == "revoke":
                    ok = revoke_key(str(body.get("id") or ""))
                    self._json(200 if ok else 404, {"ok": ok})
                else:
                    self._json(400, {"ok": False, "error": "action must be create or revoke"})
            except (TypeError, ValueError) as exc:
                self._json(400, {"ok": False, "error": str(exc)})
            except OSError:
                self._json(503, {"ok": False, "error": "API key store unavailable"})
            return
        if parsed.path in ("/api/media", "/api/home", "/api/workflows/run", "/api/coach", "/api/companion_life"):
            from noah.remote.pwa import execute_remote_deck_action
            code, payload = execute_remote_deck_action(parsed.path, body)
            self._json(code, payload)
            return
        if parsed.path == "/api/relay/reconnect":
            from noah.config import load as load_cfg
            rc = ((load_cfg() or {}).get("remote") or {}).get("relay") or {}
            raw_td = body.get("trusted_devices") if "trusted_devices" in body else (rc.get("trusted_devices") or [])
            td = [str(x) for x in raw_td] if isinstance(raw_td, list) else []
            st = configure_relay(
                enabled=_strict_bool(body.get("enabled"), default=bool(rc.get("enabled", True))),
                url=str(body.get("url") or rc.get("url") or ""),
                secret=str(body.get("secret") or rc.get("secret") or ""),
                node_id=str(body.get("node_id") or rc.get("node_id") or "default"),
                trusted_devices=td,
                require_trusted_device=_strict_bool(body.get("require_trusted_device"),
                                                   default=rc.get("require_trusted_device") is True),
                client_key=str(body.get("client_key") or rc.get("client_key") or ""),
            )
            self._json(200, {"ok": True, "relay": st})
            return
        if parsed.path == "/api/office/save":
            raw_p = str(body.get("path") or body.get("name") or "")
            res = save_office_document(raw_p, rows=body.get("rows"), text=body.get("text"),
                                       revision=body.get("revision"))
            self._json(200 if res.get("ok") else 400, res)
            return
        if parsed.path.startswith("/api/webhook/"):
            rule_id = unquote(parsed.path[len("/api/webhook/"):]).strip("/")
            from noah.actions.n8n import trigger_local_rule
            self._json(200, trigger_local_rule(rule_id, payload=body if isinstance(body, dict) else {}))
            return
        if parsed.path == "/api/chat":
            text = str(body.get("text", "") or "").strip()
            if not text:
                self._json(400, {"ok": False, "answer": "пустой текст"})
                return
            self.state.record_usage("chat", text[:60])
            r = self.state.ask_chat(
                text,
                str(body.get("rid") or "r"),
                session_id=str(body.get("session_id") or ""),
            )
            self._json(200, r)
            return
        if parsed.path == "/api/sessions":
            act = str(body.get("action") or "new").lower()
            sid = str(body.get("session") or "")
            if act == "new":
                import uuid
                new_sid = uuid.uuid4().hex[:12]
                if self.state.bus.connected:
                    self.state.bus.send({"type": "chat.new_session", "session": new_sid})
                self._json(200, {"ok": True, "session": new_sid})
                return
            if act == "switch" and sid:
                if self.state.bus.connected:
                    self.state.bus.send({"type": "chat.open_session", "session": sid, "switch": True})
                self._json(200, {"ok": True, "session": sid, "messages": get_session_messages(sid)})
                return
            if act == "delete" and getattr(self, "_paired_mobile_token", ""):
                self._json(403, {"ok": False, "error": "Удаление доступно на ПК."})
                return
            if act == "delete" and sid:
                n_del = delete_chat_session(sid)
                if self.state.bus.connected:
                    self.state.bus.send({"type": "memory.session.delete", "session": sid})
                self._json(200, {"ok": True, "deleted": n_del})
                return
            self._json(400, {"ok": False, "error": "Некорректное действие для сессии."})
            return
        if parsed.path == "/api/profiles":
            name = str(body.get("name") or "").strip()
            res = switch_profile_local(name)
            if res.get("ok") and self.state.bus.connected:
                self.state.bus.send({"type": "profile.switch", "name": name})
            self._json(200 if res.get("ok") else 400, res)
            return
        if parsed.path == "/api/reminders":
            act = str(body.get("action") or "add").lower()
            res = mutate_reminder(act, body)
            if res.get("ok") and self.state.bus.connected:
                self.state.bus.send({"type": "reminders.list"})
            self._json(200 if res.get("ok") else 400, res)
            return
        if parsed.path == "/api/memory":
            act = str(body.get("action") or "remember").lower()
            if act == "remember":
                res = remember_fact(str(body.get("text") or ""), topic=str(body.get("topic") or "мобильный"))
                self._json(200 if res.get("ok") else 400, res)
                return
            self._json(400, {"ok": False, "error": f"Неизвестное действие памяти: {act}"})
            return
        if parsed.path in ("/api/contacts", "/api/projects", "/api/habits"):
            kind = parsed.path.rsplit("/", 1)[-1]
            act = str(body.get("action") or "add").lower()
            res = mutate_personal(kind, act, body)
            self._json(200 if res.get("ok") else 400, res)
            return
        if parsed.path == "/api/confirm":
            res = self.state.resolve_confirm(
                str(body.get("id") or ""),
                _strict_bool(body.get("approved"), default=False),
                _strict_bool(body.get("remember"), default=False),
            )
            self._json(200 if res.get("ok") else 404, res)
            return
        if parsed.path == "/api/backups":
            res = create_pc_backup(tag=str(body.get("tag") or "mobile"))
            self._json(200 if res.get("ok") else 500, res)
            return
        if parsed.path == "/api/heavy":
            kind = str(body.get("kind") or "").strip().lower()
            if not kind:
                self._json(400, {"ok": False, "error": "Укажите kind тяжёлой задачи."})
                return
            try:
                sync_wait_s = float(body.get("sync_wait_s") or 0.0)
            except (ValueError, TypeError):
                self._json(400, {"ok": False, "error": "Некорректное значение sync_wait_s."})
                return
            if sync_wait_s != sync_wait_s:  # NaN
                sync_wait_s = 0.0
            try:
                job = start_heavy_job(
                    kind=kind,
                    prompt=str(body.get("prompt") or ""),
                    params=body.get("params") if isinstance(body.get("params"), dict) else {},
                    confirmed=_strict_bool(body.get("confirmed"), default=False),
                    sync_wait_s=max(0.0, min(25.0, sync_wait_s)),
                    request_id=body.get("request_id"),
                    request_scope=self.state.heavy_request_scope,
                )
            except HeavyJobRequestError as exc:
                self._json(exc.status, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, **job})
            return
        if parsed.path == "/api/action":
            name = str(body.get("name", "") or "")
            raw_args = body.get("args")
            if raw_args is None:
                args = {}
            elif isinstance(raw_args, dict):
                args = raw_args
            else:
                self._json(400, {"ok": False, "error": "Параметр args должен быть JSON-объектом."})
                return
            confirmed = _strict_bool(body.get("confirmed"), default=False)
            result = self.state.run_action(name, args, confirmed)
            self.state.record_usage("action", name)
            self._json(200, {"ok": True, "result": result})
            return
        if parsed.path == "/api/usage":
            kind = str(body.get("kind", "mobile") or "mobile")
            detail = str(body.get("detail", "") or "")
            st = self.state.record_usage(kind, detail)
            self._json(200, st)
            return
        if parsed.path == "/api/whitelist/adapt":
            from noah.supervisor import adapt_whitelist_from_config
            rep = adapt_whitelist_from_config(who="remote_mobile")
            if rep.get("ok") and self.state.bus.connected:
                self.state.bus.send({"type": "supervisor.adapt", "who": "remote_mobile"})
            self._json(200 if rep.get("ok") else 403, rep)
            return
        if parsed.path == "/api/whitelist/auto":
            from noah.supervisor import adapt_whitelist_from_config, set_auto_adapt_enabled
            enabled = _strict_bool(body.get("enabled"), default=True)
            r = set_auto_adapt_enabled(enabled, who="remote_mobile")
            rep = adapt_whitelist_from_config(who="remote_mobile_enable") if (r.get("ok") and enabled) else None
            msg = (rep.get("summary") if rep else r.get("error") or ("Автоадаптация включена." if enabled else "Автоадаптация выключена."))
            if r.get("ok") and self.state.bus.connected:
                self.state.bus.send({"type": "supervisor.set_auto_adapt", "enabled": enabled, "who": "remote_mobile"})
            self._json(200 if r.get("ok") else 403, {"ok": bool(r.get("ok")), "enabled": enabled, "message": msg, "report": rep})
            return
        if parsed.path == "/api/whitelist/assess":
            from noah.supervisor import assess_host_safety, is_host_allowed
            target = str(body.get("host") or "").strip()
            v = assess_host_safety(target)
            clean = str(v.get("host") or target)
            self._json(200, {
                "ok": True,
                "verdict": v,
                "already_allowed": bool(clean and is_host_allowed(clean)),
            })
            return
        if parsed.path == "/api/whitelist/add":
            from noah.supervisor import add_allowed_host, assess_host_safety
            raw_host = str(body.get("host") or "").strip()
            v = assess_host_safety(raw_host)
            clean = str(v.get("host") or raw_host)
            if not v.get("allowed", v.get("safe")):
                self._json(400, {"ok": False, "message": f"Отклонено Надзирателем: {v.get('reason')}", "verdict": v})
                return
            r = add_allowed_host(clean, who="remote_mobile")
            if r.get("ok") and self.state.bus.connected:
                self.state.bus.send({"type": "supervisor.host_add", "host": clean, "who": "remote_mobile"})
            self._json(200 if r.get("ok") else 400, {
                "ok": bool(r.get("ok")),
                "host": clean,
                "message": (f"Хост «{clean}» добавлен в белый список." if r.get("ok") else str(r.get("error") or "Отклонено.")),
            })
            return
        if parsed.path == "/api/whitelist/remove":
            from noah.supervisor import remove_allowed_host
            raw_host = str(body.get("host") or "").strip()
            r = remove_allowed_host(raw_host, who="remote_mobile")
            if r.get("ok") and self.state.bus.connected:
                self.state.bus.send({"type": "supervisor.host_remove", "host": raw_host, "who": "remote_mobile"})
            self._json(200 if r.get("ok") else 400, {
                "ok": bool(r.get("ok")),
                "host": raw_host,
                "message": (f"Хост «{raw_host}» удалён." if r.get("ok") else str(r.get("error") or "Нельзя удалить базовый хост.")),
            })
            return
        if parsed.path == "/api/persona":
            from noah import personas as _personas_mod
            act = str(body.get("action", "off") or "off").strip().lower()
            slug = str(body.get("slug", "") or "").strip()
            if act == "set" and slug:
                ok = _personas_mod.set_active(slug)
                if ok and self.state.bus.connected:
                    self.state.bus.send({"type": "persona.set", "slug": slug})
                msg = f"Личность «{slug}» включена." if ok else f"Личность «{slug}» не найдена."
            else:
                _personas_mod.off()
                ok = True
                if self.state.bus.connected:
                    self.state.bus.send({"type": "persona.off"})
                msg = "Личность сброшена (обычный Ной)."
            self._json(200, {"ok": ok, "active": _personas_mod.active_slug(), "message": msg})
            return
        if parsed.path == "/v1/chat/completions":
            requested_model = str(body.get("model") or "noah-local").strip()
            if not self._api_key_allows("chat:complete", requested_model):
                self._log_api_activity("chat.complete", model=requested_model, outcome="denied_scope_or_model")
                self._openai_error(403, "API key scope or model permission denied", error_type="permission_error",
                                   error_code="insufficient_scope")
                return
            try:
                if requested_model == "noah-local":
                    provider = self._openai_local_alias()
                    _model_providers = {"noah-local": provider} if provider is not None else {}
                else:
                    _router, _model_providers = self._openai_provider_map()
            except Exception:
                _model_providers = {}
            if requested_model not in _model_providers:
                self._log_api_activity("chat.complete", model=requested_model, outcome="model_not_found")
                self._openai_error(400, f"Model '{requested_model}' is unavailable. Check the selected local server and GET /v1/models.",
                                   error_type="invalid_request_error", error_code="model_not_found")
                return
            msgs = body.get("messages")
            if not isinstance(msgs, list) or not msgs:
                self._openai_error(400, "messages must be a non-empty array")
                return
            direct_messages = []
            for message in msgs:
                if not isinstance(message, dict) or message.get("role") not in ("system", "developer", "user", "assistant"):
                    continue
                content = message.get("content")
                if isinstance(content, list):
                    content = "\n".join(str(block.get("text") or block.get("content") or "")
                                        if isinstance(block, dict) else block
                                        for block in content if isinstance(block, (dict, str)))
                direct_messages.append({"role": message["role"], "content": str(content or "")})
            if not any(m["role"] == "user" and m["content"].strip() for m in direct_messages):
                self._openai_error(400, "messages must contain a non-empty user message")
                return
            if body.get("tools") or body.get("tool_choice") not in (None, "none"):
                self._openai_error(400, "Tool calling is not supported by this endpoint",
                                   error_type="invalid_request_error", error_code="unsupported_feature")
                return
            if body.get("n", 1) != 1:
                self._openai_error(400, "Only n=1 is supported",
                                   error_type="invalid_request_error", error_code="unsupported_feature")
                return
            req_id = "chatcmpl-" + str(int(time.time() * 1000))
            # Usage analytics may retain a model label, never any prompt text.
            self.state.record_usage("openai_api", f"model={requested_model[:100]}")
            # API chat bypasses the panel chat bus and calls only the
            # selected configured provider. Tool execution is intentionally off.
            _sse_started = False
            try:
                _provider = _model_providers[requested_model]
                if not body.get("stream") and callable(getattr(_provider, "chat_for_api", None)):
                    limit = body.get("max_completion_tokens")
                    if limit is None:
                        limit = body.get("max_tokens")
                    ans = _provider.chat_for_api(direct_messages, temperature=body.get("temperature"),
                                                 max_tokens=limit)
                elif getattr(_provider, "requires_api_key", False):
                    # One exact upstream request; avoid provider auto-fallbacks
                    # that could bypass the API key's model allowlist.
                    from noah.supervisor import guard_outbound_url
                    import requests as _requests
                    _url = str(getattr(_provider, "base_url", "") or "").rstrip("/") + "/chat/completions"
                    _ok, _why = guard_outbound_url(_url, service="external OpenAI-compatible API")
                    if not _ok:
                        raise RuntimeError("Configured provider endpoint blocked by Noah security policy")
                    _streaming = bool(body.get("stream"))
                    _payload = {"model": str(getattr(_provider, "model", "") or requested_model),
                                "messages": direct_messages, "stream": _streaming}
                    for _param in ("temperature", "top_p", "max_tokens", "presence_penalty", "frequency_penalty", "stop", "response_format"):
                        if body.get(_param) is not None:
                            _payload[_param] = body[_param]
                    if body.get("max_completion_tokens") is not None and "max_tokens" not in _payload:
                        _payload["max_tokens"] = body["max_completion_tokens"]
                    _up = _requests.post(_url, headers=_provider._headers(), json=_payload,
                                         timeout=(10, 120), stream=_streaming)
                    if _up.status_code != 200:
                        raise RuntimeError(f"upstream HTTP {_up.status_code}")
                    if _streaming:
                        self._sse_begin(req_id, requested_model)
                        _sse_started = True
                        for _raw_line in _up.iter_lines(decode_unicode=True):
                            _line = _raw_line.decode("utf-8", errors="replace") if isinstance(_raw_line, bytes) else str(_raw_line or "")
                            if not _line.startswith("data:"):
                                continue
                            _event = _line[5:].strip()
                            if _event == "[DONE]":
                                break
                            try:
                                _packet = json.loads(_event)
                                _choice = (_packet.get("choices") or [{}])[0]
                                _delta = _choice.get("delta") or {}
                                if _delta.get("tool_calls"):
                                    raise RuntimeError("upstream tool calls are not enabled")
                                _piece = _delta.get("content")
                                if _piece:
                                    self._sse_delta({"content": str(_piece)})
                            except json.JSONDecodeError:
                                continue
                        self._sse_finish()
                        _up.close()
                        return
                    _choice = (_up.json().get("choices") or [{}])[0]
                    _message = _choice.get("message") or {}
                    if _message.get("tool_calls"):
                        self._openai_error(400, "This endpoint does not execute model tool calls", error_type="invalid_request_error", error_code="unsupported_feature")
                        return
                    ans = str(_message.get("content") or "")
                else:
                    if bool(body.get("stream")):
                        self._sse_begin(req_id, requested_model)
                        _sse_started = True
                        _out = _provider.chat(
                            direct_messages, tools=None,
                            on_delta=lambda token: (self._sse_delta({"content": str(token)}) if token is not None else None),
                            temperature=body.get("temperature"),
                        )
                    else:
                        _out = _provider.chat(
                            direct_messages, tools=None, temperature=body.get("temperature"),
                        )
                    ans = str(_out[0] or "")
                    if len(_out) > 1 and _out[1]:
                        if _sse_started:
                            self.wfile.write(("data: " + json.dumps({"error": {"message": "Tool calls are unsupported", "type": "invalid_request_error", "code": "unsupported_feature"}}) + "\n\n").encode())
                            self.wfile.write(b"data: [DONE]\n\n")
                            self.wfile.flush()
                        else:
                            self._openai_error(400, "This endpoint does not execute model tool calls", error_type="invalid_request_error", error_code="unsupported_feature")
                        return
                    if _sse_started:
                        self._sse_finish()
                        return
                mdl_name = requested_model
            except Exception as exc:
                self._log_api_activity("chat.complete", model=requested_model,
                                       outcome=f"failed_{type(exc).__name__}")
                # Forward only fixed diagnostics or an upstream status number, not the raw exception.
                import re
                detail = str(exc)
                error_text = f"Selected model failed: {type(exc).__name__}"
                if type(exc).__name__ == "FallbackNeeded":
                    upstream_status = re.search(r"\bHTTP ([45][0-9]{2})\b", detail)
                    if upstream_status:
                        error_text = f"Selected model server returned HTTP {upstream_status.group(1)}"
                    elif detail.startswith(("Ollama не запущена", "Локальный llama.cpp сервер недоступен")):
                        error_text = "Selected local model server is unreachable"
                    elif detail == "Ollama отвечает слишком долго":
                        error_text = "Selected local model did not respond in time"
                    elif detail.startswith(("Ollama returned no text", "Пустой ответ")):
                        error_text = "Selected model returned no text"
                if _sse_started:
                    try:
                        err = {"error": {"message": error_text,
                                          "type": "server_error", "code": "upstream_error"}}
                        self.wfile.write(("data: " + json.dumps(err) + "\n\n").encode("utf-8"))
                        self.wfile.write(b"data: [DONE]\n\n")
                        self.wfile.flush()
                    except Exception:
                        pass
                else:
                    self._openai_error(502, error_text, error_type="server_error", error_code="upstream_error")
                return
            if bool(body.get("stream")):
                created_ts = int(time.time())
                c1 = {
                    "id": req_id,
                    "object": "chat.completion.chunk",
                    "created": created_ts,
                    "model": mdl_name,
                    "choices": [{
                        "index": 0,
                        "delta": {"role": "assistant", "content": ans},
                        "finish_reason": None,
                    }],
                }
                c2 = {
                    "id": req_id,
                    "object": "chat.completion.chunk",
                    "created": created_ts,
                    "model": mdl_name,
                    "choices": [{
                        "index": 0,
                        "delta": {},
                        "finish_reason": "stop",
                    }],
                }
                sse_body = (
                    f"data: {json.dumps(c1, ensure_ascii=False)}\n\n"
                    f"data: {json.dumps(c2, ensure_ascii=False)}\n\n"
                    "data: [DONE]\n\n"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(sse_body)))
                self.end_headers()
                self.wfile.write(sse_body)
                self._log_api_activity("chat.complete", model=mdl_name, outcome="ok_stream_buffered")
                return
            self._log_api_activity("chat.complete", model=mdl_name, outcome="ok")
            prompt_tokens = max(1, sum(len(message["content"]) for message in direct_messages) // 4)
            completion_tokens = max(1, len(ans) // 4)
            self._json(200, {
                "id": req_id,
                "object": "chat.completion",
                "created": int(time.time()),
                "model": mdl_name,
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": ans},
                    "finish_reason": "stop",
                }],
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
            })
            return
        if parsed.path == "/api/share/upload":
            raw_name = str(body.get("name") or "")
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name:
                self._json(400, {"ok": False, "message": err})
                return
            if "content_b64" in body and body.get("content_b64") is not None:
                try:
                    raw = base64.b64decode(str(body.get("content_b64") or ""), validate=True)
                except Exception:
                    self._json(400, {"ok": False, "message": "Некорректный base64."})
                    return
            elif "text" in body:
                raw = str(body.get("text") or "").encode("utf-8")
            else:
                self._json(400, {"ok": False, "message": "Нужен content_b64 или text."})
                return
            if len(raw) > MAX_SHARE_BYTES:
                self._json(413, {"ok": False, "message": "Файл больше 25 МБ."})
                return
            mobile = bool(getattr(self, "_paired_mobile_token", ""))
            if mobile and len(raw) > 360 * 1024:
                self._json(413, {"ok": False, "message": "Лимит QR-сессии: 360 КБ на файл."})
                return
            status, error = save_share_bytes(_share_dir() / clean_name, raw, exclusive=mobile, limit=MAX_SHARE_FILES)
            if error:
                self._json(status, {"ok": False, "message": error})
                return
            self._json(200, {
                "ok": True,
                "name": clean_name,
                "size": len(raw),
                "message": f"Файл «{clean_name}» ({len(raw)} Б) сохранён локально.",
            })
            return
        if parsed.path == "/api/share/chunk":
            try:
                seq = int(body.get("seq") if body.get("seq") is not None else 0)
                total = int(body.get("total") if body.get("total") is not None else 0)
            except (ValueError, TypeError):
                self._json(400, {"ok": False, "message": "Некорректные значения seq/total."})
                return
            mobile = getattr(self, "_paired_mobile_token", "")
            res = save_share_chunk(
                upload_id=str(body.get("upload_id") or ""),
                name=str(body.get("name") or ""),
                seq=seq,
                total=total,
                data_b64=str(body.get("data_b64") or ""),
                max_bytes=MAX_SHARE_BYTES,
                **({"mobile_scope": hashlib.sha256(mobile.encode("ascii")).hexdigest()} if mobile else {}),
            )
            self._json(200 if res.get("ok") else 400, res)
            return
        if parsed.path == "/api/share/telegram":
            raw_name = str(body.get("name") or "")
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name:
                self._json(400, {"ok": False, "message": err})
                return
            target = _share_dir() / clean_name
            if not target.is_file():
                self._json(404, {"ok": False, "message": "Файл не найден в PairDrop."})
                return
            from noah.remote.telegram_bridge import send_telegram_file
            ok_tg, msg_tg = send_telegram_file(
                target,
                caption=str(body.get("caption") or f"PairDrop: {clean_name}"),
                as_photo=_strict_bool(body.get("as_photo"), default=False),
            )
            self._json(200 if ok_tg else 400, {"ok": ok_tg, "message": msg_tg})
            return
        if parsed.path == "/api/share/delete":
            raw_name = str(body.get("name") or "")
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name:
                self._json(400, {"ok": False, "message": err})
                return
            target = _share_dir() / clean_name
            if not target.is_file():
                self._json(404, {"ok": False, "message": "Файл не найден."})
                return
            target.unlink()
            self._json(200, {"ok": True, "name": clean_name, "message": f"Удалён «{clean_name}»."})
            return
        self._json(404, {"error": "нет такого пути"})

    def do_DELETE(self):  # noqa: N802
        parsed = urlparse(self.path)
        if not self._token_ok(parsed):
            self._json(401, {"error": "токен"})
            return
        if parsed.path.startswith("/api/share/"):
            raw_name = unquote(parsed.path[len("/api/share/"):])
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
                self._json(404, {"ok": False, "message": err or "файл не найден"})
                return
            target = _share_dir() / clean_name
            if not target.is_file():
                self._json(404, {"ok": False, "message": "файл не найден"})
                return
            target.unlink()
            self._json(200, {"ok": True, "name": clean_name})
            return
        self._json(404, {"error": "нет такого пути"})

    def log_message(self, *a):  # тихо — пульт локальный
        pass


class _RemoteHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            # On Windows SO_REUSEADDR can let a second listener take over an
            # occupied port. Reserve it exclusively before binding instead.
            self.allow_reuse_address = False
            self.allow_reuse_port = False
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


class RemoteServer:
    """Пульт с телефона: локальный HTTP-сервер + шина + опциональный VPS-туннель."""

    def __init__(
        self,
        port: int = DEFAULT_PORT,
        bus_url: str = "ws://127.0.0.1:8765",
        token: str = "",
        relay_cfg: dict | None = None,
    ):
        self.port = int(port)
        self._http: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._relay_cfg = dict(relay_cfg) if isinstance(relay_cfg, dict) else None
        self.state = _RemoteState(bus_url, token)

    @property
    def listening(self) -> bool:
        return self._http is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> str:
        global _ACTIVE_SERVER
        if self._http is not None:
            return f"Пульт уже запущен на порту {self.port}"
        try:
            handler = type("RemoteRequestHandler", (_Handler,), {"state": self.state})
            self._http = _RemoteHTTPServer(("0.0.0.0", self.port), handler)
            self.port = int(self._http.server_address[1])
        except OSError as exc:
            return f"Пульт: не удалось запустить порт {self.port} — {exc}"
        try:
            self.state.start()
        except Exception:
            self._http.server_close()
            self._http = None
            self.state.stop()
            raise
        self._thread = threading.Thread(
            target=self._http.serve_forever, daemon=True, name="noah-remote",
        )
        self._thread.start()
        with _STATE_LOCK:
            _ACTIVE_SERVER = self

        relay_msg = ""
        rc = self._relay_cfg
        if rc is None:
            try:
                from noah.config import load as load_cfg
                rc = ((load_cfg() or {}).get("remote") or {}).get("relay") or {}
            except Exception:
                rc = {}
        if bool(rc.get("enabled", False)) and rc.get("url") and rc.get("secret"):
            st = configure_relay(
                enabled=True,
                url=str(rc.get("url") or ""),
                secret=str(rc.get("secret") or ""),
                node_id=str(rc.get("node_id") or "default"),
                trusted_devices=list(rc.get("trusted_devices") or []),
                require_trusted_device=rc.get("require_trusted_device") is True,
                client_key=str(rc.get("client_key") or ""),
                local_port=self.port,
                local_token=self.state._token,
            )
            relay_msg = f" VPS-релей: {st.get('ws_url')}."

        _lan_ips = lan_ip_candidates()
        _shown_ip = _lan_ips[0] if _lan_ips and _lan_ips[0] != "127.0.0.1" else "<IP-Ноя>"
        return (f"Пульт запущен: http://{_shown_ip}:{self.port}/ "
                f"(токен: data/noah.token). Мобильная страница открыта на телефоне.{relay_msg}")

    def stop(self) -> None:
        global _ACTIVE_SERVER, _ACTIVE_RELAY
        with _STATE_LOCK:
            rel = None
            if _ACTIVE_SERVER is self:
                _ACTIVE_SERVER = None
                rel = _ACTIVE_RELAY
                _ACTIVE_RELAY = None
        if rel is not None:
            try:
                rel.stop()
            except Exception:
                pass
        if self._http is not None:
            self._http.shutdown()
            self._http.server_close()
            self._http = None
        self.state.mobile_pairing.revoke_all()
        self.state.screen_rtc.stop()
        self.state.stop()


def main() -> None:
    import argparse
    from noah.config import load as _load_cfg
    from noah.hub import _TOKEN

    ap = argparse.ArgumentParser(description="Пульт с телефона — локальный web-пульт Ноя")
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()
    cfg = (_load_cfg() or {}).get("remote", {}) or {}
    port = args.port or int(cfg.get("port") or DEFAULT_PORT)
    server = RemoteServer(port=port, token=_TOKEN)
    print(server.start())
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.stop()
        print("\nПульт остановлен.")


if __name__ == "__main__":
    main()
