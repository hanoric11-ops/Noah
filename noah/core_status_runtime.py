"""Status payloads and readable Supervisor diagnostics."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def stats_payload(
    core: Any,
    *,
    time_module: Any,
    chat_model_label: Callable[..., Any],
) -> dict:
    """Собрать единую статистику состояния ядра для панели и чипов Главной."""
    self = core
    time = time_module
    try:
        from noah.core_cores_runtime import cores_status_payload
        _cp = cores_status_payload(
            probe_health=False,
            kernel_manager=getattr(self, "_kernel_manager", None),
        )
        _cores = _cp.get("cores", [])
        _components = _cp.get("components", {})
        _health = _cp.get("health", {})
    except Exception:
        _cores = []
        _components = {}
        _health = {}
    _st = self._memory.stats() if self._memory is not None else {}
    _rm = self._reminders.pending(limit=1000) if self._reminders else []
    _acts = len(self._tools_schema) if self._tools_schema else 0
    _contacts_n = _skills_n = _projects_n = _files_n = 0
    if self._personal is not None:
        try:
            _contacts_n = len(self._personal.contacts_list(profile=self._profile))
            _skills_n = len(self._personal.skills_list(profile=self._profile))
            _projects_n = len(self._personal.projects_list(profile=self._profile))
        except Exception:
            pass
    if getattr(self, "_fileindex", None) is not None:
        try:
            _files_n = int((self._fileindex.status() or {}).get("files", 0))
        except Exception:
            pass
    _ssw = self._screenwatcher
    if _ssw is not None and _ssw._thread is not None and _ssw._thread.is_alive():
        _ch = [t for t in _ssw._events if (time.time() - t) < 3600]
        _sc = {"watching": True,
               "interval_sec": _ssw.interval,
               "changes_per_hour": len(_ch),
               "total_changes": _ssw._total_changes}
    else:
        _sc = {"watching": False,
               "interval_sec": int((self._config.get("screensense", {}) or {})
                                   .get("watch_interval_sec", 20)),
               "changes_per_hour": 0,
               "total_changes": int(getattr(_ssw, "_total_changes", 0) or 0)}
    _mood_snap: dict = {}
    try:
        from noah import DATA_DIR as _data_dir
        from noah.companion_life import CompanionLifeEngine
        _cl_cfg = self._config.get("companion_life") if isinstance(self._config, dict) else None
        _mood_snap = CompanionLifeEngine(_data_dir, profile=self._profile, config=_cl_cfg).mood_snapshot()
    except Exception:
        _mood_snap = {}
    return {
        "type": "stats",
        "sessions": _st.get("sessions", 0),
        "messages": _st.get("messages", 0),
        "reminders_active": len(_rm),
        "actions_count": _acts,
        "contacts_count": _contacts_n,
        "skills_count": _skills_n,
        "projects_count": _projects_n,
        "files_indexed": _files_n,
        "profile": self._profile,
        "profiles_known": self._profiles_known(),
        "user_name": self._profile_user_name(),
        "screen": _sc,
        "brain": chat_model_label(self),
        "mood_state": _mood_snap,
        "cores": _cores,
        "components": _components,
        "health": _health,
    }


def supervisor_report_text(core: Any, *, time_module: Any) -> str:
    """Сформировать честный отчёт Надзирателя (безопасность, сеть, бэкапы)."""
    self = core
    time = time_module
    lines = ["🛡 **Отчёт Надзирателя Ной**"]
    if self._supervisor is not None:
        try:
            rep = self._supervisor.report()
            lines.append(
                f"• Служба Надзирателя: {'активна' if rep.get('running') else 'в режиме ожидания'} "
                f"(PID {rep.get('pid')}, проверок: {rep.get('samples', 0)})"
            )
            checks = rep.get("checks") or {}
            stale_after = max(5.0, float(rep.get("sample_interval_s") or 20) * 2)
            for key, label in (("network", "Проверка сети"), ("copies", "Поиск копий")):
                check = checks.get(key) or {}
                state = {"ok": "успешно", "error": "ошибка", "disabled": "отключена"}.get(
                    check.get("state"), "ещё не выполнена")
                ts = float(check.get("last_ok_ts") or 0)
                if ts:
                    age = max(0.0, time.time() - ts)
                    state += f"; последний успех {age:.0f} с назад"
                    if age > stale_after:
                        state += " (данные устарели)"
                lines.append(f"• {label}: {state}")
            viols = rep.get("violations") or []
            copies = rep.get("copies") or []
            lines.append(f"• Нарушения сети: {len(viols)}")
            lines.append(f"• Посторонние копии: {len(copies)}")
            evs = rep.get("events") or []
            if evs:
                lines.append("• Последние события:")
                for ev in evs[:5]:
                    ts_s = time.strftime("%d.%m %H:%M", time.localtime(float(ev.get("ts") or 0)))
                    lines.append(f"  — [{ts_s}] {ev.get('kind')}: {ev.get('detail')}")
        except Exception as exc:
            lines.append(f"• Статус Надзирателя: ошибка чтения ({exc})")
    else:
        lines.append("• Служба Надзирателя: не инициализирована")
    try:
        from noah.supervisor import get_allowed_hosts
        hosts = get_allowed_hosts()
        lines.append(f"• Белый список доменов: {len(hosts)} хост(ов)")
    except Exception:
        pass
    try:
        from noah.backup import list_backups, resolve_backup_root
        bks = list_backups(resolve_backup_root())
        if bks:
            lines.append(f"• Резервные копии: {len(bks)} (последняя: {bks[0]['name']}, {bks[0]['size_kb']} КБ)")
        else:
            lines.append("• Резервные копии: пока не создавались")
    except Exception:
        pass
    dlp = bool((self._config.get("privacy") or {}).get("block_cloud_on_card_numbers", True))
    lines.append(f"• DLP-защита (блокировка отправки карт в облако): {'вкл' if dlp else 'выкл'}")
    try:
        from noah.core_cores_runtime import cores_names

        names = cores_names(probe_health=False)
        lines.append(f"• Ядра: {len(names)} ({', '.join(names)})")
    except Exception:
        pass
    return "\n".join(lines)
