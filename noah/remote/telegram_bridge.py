"""Резервный канал управления ПК и обмена файлами через Telegram Bot API.

Используется, когда VPS-релей не настроен или временно недоступен:
  • команды владельца (/status, /sys, /screenshot, /confirm, /approve, /deny,
    /files, /getfile, /profile, /heavy, /run);
  • приём документов, фото и голосовых сообщений из Telegram в локальную папку
    обмена файлами (data/share/) с проверкой расширений и прав (только tier=owner);
  • безопасная отправка файлов и скриншотов в Telegram с DLP-защитой.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from noah.access_tiers import OWNER
from noah.paths import app_data_dir

_MAX_TG_FILE_BYTES = 20 * 1024 * 1024  # лимит Telegram Bot API для скачивания
_FORBIDDEN_OUTBOUND_NAMES = frozenset({
    "noah.token", "config.json", "secrets.json", ".env", "credentials.json",
    "supervisor_ipc.json", "selfdev_evolution_runtime.json", "selfdev_usage_runtime.json",
    "main_runtime.json",
    "access.json",
})
_FORBIDDEN_OUTBOUND_EXTS = frozenset({
    ".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx",
})


def _share_dir() -> Path:
    d = Path(app_data_dir()) / "share"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _is_safe_outbound_file(file_path: str | Path) -> tuple[bool, Path | None, str]:
    """Проверить, что файл можно безопасно отправить в Telegram (без секретов/БД)."""
    try:
        p = Path(str(file_path)).resolve()
    except Exception:
        return False, None, "Некорректный путь к файлу."
    if not p.is_file():
        return False, None, f"Файл не найден: {p.name}"
    if p.name.lower() in _FORBIDDEN_OUTBOUND_NAMES or p.suffix.lower() in _FORBIDDEN_OUTBOUND_EXTS:
        return False, None, f"Отправка файла «{p.name}» запрещена политикой безопасности."
    try:
        if p.stat().st_size > 48 * 1024 * 1024:
            return False, None, "Файл больше 48 МБ (лимит Bot API)."
    except OSError:
        return False, None, "Не удалось прочитать размер файла."
    return True, p, ""


def send_telegram_file(
    file_path: str | Path,
    *,
    chat_id: str = "",
    caption: str = "",
    as_photo: bool = False,
) -> tuple[bool, str]:
    """Отправить документ или фото в Telegram через Bot API (с DLP-контролем)."""
    from noah.actions import telegram as tg
    from noah.supervisor import inspect_outgoing_text

    ok_p, p, err = _is_safe_outbound_file(file_path)
    if not ok_p or p is None:
        return False, err

    cap = str(caption or "").strip()[:1000]
    if cap:
        dlp_ok, why = inspect_outgoing_text(cap)
        if not dlp_ok:
            return False, f"DLP заблокировал подпись к файлу: {why}"

    cfg = tg._cfg()
    if not cfg.get("token"):
        return False, "Telegram: токен бота не задан."
    target = str(chat_id or cfg.get("chat_id") or "").strip()
    if not target:
        return False, "Telegram: не задан chat_id."

    endpoint = "sendPhoto" if as_photo else "sendDocument"
    field = "photo" if as_photo else "document"
    url = f"{cfg['base']}/bot{cfg['token']}/{endpoint}"
    try:
        import requests
        with p.open("rb") as fh:
            resp = requests.post(
                url,
                data={"chat_id": target, **({"caption": cap} if cap else {})},
                files={field: (p.name, fh)},
                timeout=max(15, int(cfg.get("timeout") or 30)),
            )
        data = resp.json() if resp.content else {}
        if resp.ok and data.get("ok"):
            return True, f"Файл «{p.name}» отправлен в Telegram."
        return False, f"Telegram {endpoint}: {data.get('description') or resp.status_code}"
    except Exception as exc:
        return False, f"Ошибка отправки в Telegram: {type(exc).__name__}: {exc}"


def download_telegram_attachment(msg: dict[str, Any], *, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Скачать документ/фото/голосовое из Telegram-сообщения в data/share/ (PairDrop)."""
    from noah.actions import telegram as tg
    from noah.remote import _safe_share_name

    c = cfg or tg._cfg()
    if not c.get("token"):
        return {"ok": False, "error": "Нет токена бота"}

    file_id = ""
    raw_name = ""
    kind = ""
    if isinstance(msg.get("document"), dict):
        doc = msg["document"]
        file_id = str(doc.get("file_id") or "")
        raw_name = str(doc.get("file_name") or f"tg_doc_{file_id[:8]}.bin")
        kind = "document"
    elif isinstance(msg.get("photo"), list) and msg["photo"]:
        ph = msg["photo"][-1]
        file_id = str(ph.get("file_id") or "")
        raw_name = f"tg_photo_{msg.get('message_id', file_id[:6])}.jpg"
        kind = "photo"
    elif isinstance(msg.get("voice"), dict):
        vc = msg["voice"]
        file_id = str(vc.get("file_id") or "")
        raw_name = f"tg_voice_{msg.get('message_id', file_id[:6])}.ogg"
        kind = "voice"
    elif isinstance(msg.get("audio"), dict):
        au = msg["audio"]
        file_id = str(au.get("file_id") or "")
        raw_name = str(au.get("file_name") or f"tg_audio_{file_id[:8]}.mp3")
        kind = "audio"

    if not file_id:
        return {"ok": False, "skipped": True}

    ok_name, clean_name, err = _safe_share_name(raw_name)
    if not ok_name:
        return {"ok": False, "kind": kind, "error": err}

    ok_meta, meta = tg._api(c, "GET", f"/bot{c['token']}/getFile", params={"file_id": file_id})
    if not ok_meta:
        return {"ok": False, "kind": kind, "error": str(meta.get("error") or meta)}
    file_info = meta.get("result") or {}
    fsize = int(file_info.get("file_size") or 0)
    if fsize > _MAX_TG_FILE_BYTES:
        return {"ok": False, "kind": kind, "error": "Файл больше 20 МБ (лимит getFile Bot API)."}
    f_path = str(file_info.get("file_path") or "").lstrip("/")
    if not f_path:
        return {"ok": False, "kind": kind, "error": "Пустой file_path в ответе getFile."}

    dl_url = f"{c['base']}/file/bot{c['token']}/{f_path}"
    try:
        import requests
        r = requests.get(dl_url, timeout=max(20, int(c.get("timeout") or 30)))
        if not r.ok:
            return {"ok": False, "kind": kind, "error": f"HTTP {r.status_code} при скачивании файла."}
        if len(r.content) > _MAX_TG_FILE_BYTES:
            return {"ok": False, "kind": kind, "error": "Файл превышает 20 МБ."}
        dest = _share_dir() / clean_name
        dest.write_bytes(r.content)
        transcript = ""
        if kind == "voice":
            transcript = _try_transcribe_voice(dest)
        return {
            "ok": True,
            "kind": kind,
            "name": clean_name,
            "path": str(dest),
            "size": len(r.content),
            "transcript": transcript,
        }
    except Exception as exc:
        return {"ok": False, "kind": kind, "error": f"{type(exc).__name__}: {exc}"}


def _try_transcribe_voice(audio_path: Path) -> str:
    """Мягкая попытка распознать голосовое сообщение локальным STT (если доступен)."""
    try:
        from noah import voice_engine as ve
        ears = getattr(ve.ENGINE, "ears", None)
        if ears is not None and hasattr(ears, "transcribe_file"):
            return str(ears.transcribe_file(str(audio_path)) or "").strip()
    except Exception:
        pass
    return ""


def collect_pc_monitor() -> dict[str, Any]:
    """Собрать компактный снимок состояния ПК (CPU, RAM, диск, профиль, релей)."""
    info: dict[str, Any] = {"ok": True}
    try:
        import psutil
        vm = psutil.virtual_memory()
        du = psutil.disk_usage(str(app_data_dir()))
        info.update({
            "cpu_pct": round(float(psutil.cpu_percent(interval=0.05)), 1),
            "ram_pct": round(float(vm.percent), 1),
            "ram_used_gb": round(vm.used / (1024 ** 3), 2),
            "ram_total_gb": round(vm.total / (1024 ** 3), 2),
            "disk_free_gb": round(du.free / (1024 ** 3), 1),
            "disk_pct": round(float(du.percent), 1),
        })
        bat = psutil.sensors_battery()
        if bat is not None:
            info["battery_pct"] = round(float(bat.percent), 1)
            info["power_plugged"] = bool(bat.power_plugged)
    except Exception:
        pass
    try:
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
        info["profile"] = str(((cfg.get("profiles") or {}).get("active")) or "default")
        info["route_mode"] = str(((cfg.get("brains") or {}).get("route_mode")) or "local_first")
        info["local_model"] = str((((cfg.get("brains") or {}).get("local")) or {}).get("model") or "auto")
    except Exception:
        pass
    try:
        from noah.remote import get_relay_status
        info["relay"] = get_relay_status()
    except Exception:
        pass
    return info


def handle_owner_command(
    text: str,
    *,
    tier: str,
    chat_id: str = "",
    core=None,
) -> dict[str, Any] | None:
    """Обработать слэш-команду управления ПК от владельца (Telegram Bot API).

    Возвращает dict {"handled": True, "reply": str, "file": str|None, "as_photo": bool}
    или None, если это не слэш-команда управления.
    """
    raw = str(text or "").strip()
    if not raw.startswith("/"):
        return None
    parts = raw.split(maxsplit=1)
    cmd = parts[0].split("@", 1)[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    known_cmds = {
        "/help", "/start", "/status", "/sys", "/screenshot",
        "/confirm", "/approve", "/deny", "/files", "/getfile",
        "/profile", "/heavy", "/run",
    }
    if cmd not in known_cmds:
        return None

    if cmd in ("/help", "/start"):
        return {
            "handled": True,
            "reply": (
                "🤖 Удалённый мост Ноя (Telegram Bot API):\n"
                "• /status — состояние Ноя, мозга и VPS-релея\n"
                "• /sys — CPU, RAM, диск, батарея\n"
                "• /screenshot — снимок экрана ПК\n"
                "• /confirm — ожидающие подтверждения действия\n"
                "• /approve <id> / /deny <id> — подтвердить/отклонить\n"
                "• /files — список файлов PairDrop на ПК\n"
                "• /getfile <имя> — получить файл с ПК\n"
                "• /heavy <studio|appgen|archmap|rag|finetune> <запрос>\n"
                "• /profile [имя] — профиль пользователя\n"
                "• Также можно просто отправить файл/фото/голос — они попадут на ПК в PairDrop."
            ),
        }

    if tier != OWNER:
        return {
            "handled": True,
            "reply": "⛔ Эта команда управления ПК доступна только владельцу (tier=owner).",
        }

    if cmd in ("/status", "/sys"):
        mon = collect_pc_monitor()
        relay = mon.get("relay") or {}
        r_state = "онлайн" if relay.get("connected") else ("настроен" if relay.get("configured") else "не настроен")
        return {
            "handled": True,
            "reply": (
                f"🖥 ПК Ноя · профиль «{mon.get('profile', 'default')}»\n"
                f"• CPU: {mon.get('cpu_pct', '?')}% · RAM: {mon.get('ram_used_gb', '?')}/{mon.get('ram_total_gb', '?')} ГБ ({mon.get('ram_pct', '?')}%)\n"
                f"• Диск свободно: {mon.get('disk_free_gb', '?')} ГБ\n"
                f"• Мозг: {mon.get('local_model', 'auto')} ({mon.get('route_mode', 'local_first')})\n"
                f"• VPS-релей: {r_state}"
            ),
        }

    if cmd == "/files":
        from noah.remote import list_shared_files
        files = list_shared_files()
        if not files:
            return {"handled": True, "reply": "📂 Папка PairDrop (data/share/) сейчас пуста."}
        lines = ["📂 Файлы PairDrop на ПК:"]
        for f in files[:25]:
            kb = round(f["size"] / 1024, 1)
            lines.append(f"• {f['name']} ({kb} КБ)")
        lines.append("Чтобы скачать файл сюда: /getfile <имя>")
        return {"handled": True, "reply": "\n".join(lines)}

    if cmd == "/getfile":
        if not arg:
            return {"handled": True, "reply": "Укажите имя файла: /getfile <имя>"}
        from noah.remote import _safe_share_name
        ok_name, clean_name, err = _safe_share_name(arg)
        if not ok_name:
            return {"handled": True, "reply": f"⛔ {err}"}
        target = _share_dir() / clean_name
        if not target.is_file():
            return {"handled": True, "reply": f"Файл «{clean_name}» не найден в PairDrop."}
        if chat_id:
            sent, msg = send_telegram_file(target, chat_id=chat_id, caption=f"PairDrop: {clean_name}")
            return {"handled": True, "reply": msg if not sent else f"📤 Отправил «{clean_name}»."}
        return {"handled": True, "reply": f"Файл готов: {target}", "file": str(target), "as_photo": False}

    if cmd == "/screenshot":
        try:
            from noah.actions.system import take_screenshot
            out = str(take_screenshot() or "")
            m = re.search(r"([A-Za-z]:\\[^\n]+|/[^\n]+\.(?:png|jpg|jpeg))", out)
            if m and Path(m.group(1)).is_file():
                spath = Path(m.group(1))
                if chat_id:
                    sent, msg = send_telegram_file(spath, chat_id=chat_id, caption="Снимок экрана ПК", as_photo=True)
                    return {"handled": True, "reply": msg if not sent else "📸 Снимок экрана отправлен."}
                return {"handled": True, "reply": out, "file": str(spath), "as_photo": True}
            return {"handled": True, "reply": f"📸 {out}"}
        except Exception as exc:
            return {"handled": True, "reply": f"Ошибка снимка экрана: {exc}"}

    if cmd == "/confirm":
        pending = []
        if core is not None and hasattr(core, "list_pending_confirms"):
            pending = core.list_pending_confirms()
        if not pending:
            return {"handled": True, "reply": "✅ Ожидающих подтверждения действий нет."}
        lines = ["⏳ Ожидают подтверждения:"]
        for it in pending:
            lines.append(f"• {it.get('id')}: {it.get('action')} ({it.get('args', '')})")
        lines.append("Ответьте /approve <id> или /deny <id>.")
        return {"handled": True, "reply": "\n".join(lines)}

    if cmd in ("/approve", "/deny"):
        req_id = arg.split()[0] if arg else ""
        if not req_id:
            return {"handled": True, "reply": f"Укажите ID: {cmd} <req_id>"}
        approved = (cmd == "/approve")
        ok = False
        if core is not None and hasattr(core, "_resolve_confirm_response"):
            ok = bool(core._resolve_confirm_response({"id": req_id, "approved": approved}))
        if ok:
            return {"handled": True, "reply": f"{'✅ Подтверждено' if approved else '🚫 Отклонено'}: {req_id}"}
        return {"handled": True, "reply": f"Запрос «{req_id}» не найден или уже закрыт."}

    if cmd == "/profile":
        if not arg:
            from noah.config import load as load_cfg
            cfg = load_cfg() or {}
            prof = cfg.get("profiles") or {}
            return {
                "handled": True,
                "reply": f"👤 Профиль: {prof.get('active', 'default')} (доступные: {', '.join(prof.get('known') or ['default'])})",
            }
        if core is not None and hasattr(core, "switch_profile"):
            msg = core.switch_profile(arg)
            return {"handled": True, "reply": f"👤 {msg}"}
        return {"handled": True, "reply": "Переключение профиля требует запущенного ядра."}

    if cmd == "/heavy":
        sub_parts = arg.split(maxsplit=1)
        if not sub_parts:
            return {"handled": True, "reply": "Формат: /heavy <studio|appgen|archmap|rag|finetune> <запрос>"}
        kind = sub_parts[0].lower()
        prompt = sub_parts[1].strip() if len(sub_parts) > 1 else ""
        from noah.remote import start_heavy_job
        job = start_heavy_job(kind=kind, prompt=prompt, sync_wait_s=8.0)
        return {
            "handled": True,
            "reply": f"🚀 Задача {job.get('job_id')} [{kind}] → {job.get('status')}\n{str(job.get('summary') or job.get('error') or '')[:1500]}",
        }

    if cmd == "/run":
        if not arg:
            return {"handled": True, "reply": "Формат: /run <действие> [{\"arg\": \"val\"}]"}
        r_parts = arg.split(maxsplit=1)
        act_name = r_parts[0].strip()
        raw_args = r_parts[1].strip() if len(r_parts) > 1 else "{}"
        confirm_flag = False
        if act_name.endswith("!"):
            act_name = act_name[:-1]
            confirm_flag = True
        try:
            args_dict = json.loads(raw_args) if raw_args else {}
            if not isinstance(args_dict, dict):
                args_dict = {}
        except Exception:
            args_dict = {}
        from noah.actions import REGISTRY, effective_risk, execute
        act = REGISTRY.get(act_name)
        if act is None:
            return {"handled": True, "reply": f"Неизвестное действие: {act_name}"}
        try:
            from noah.config import load as load_config
            loaded_cfg = load_config()
            policy_cfg = loaded_cfg if isinstance(loaded_cfg, dict) else {}
        except Exception:
            policy_cfg = {}
        risk = effective_risk(act_name, args_dict, policy_cfg)
        if risk == "deny":
            return {"handled": True, "reply": f"Действие «{act_name}» запрещено настройками разрешений пользователя."}
        if risk == "confirm" and not confirm_flag:
            return {
                "handled": True,
                "reply": f"⚠ Действие «{act_name}» требует подтверждения. Повторите с «!» для подтверждения: /run {act_name}! {raw_args}",
            }
        res = str(execute(act_name, args_dict, confirmed=confirm_flag is True))
        return {"handled": True, "reply": f"🔧 {act_name}:\n{res[:3200]}"}

    return None
