"""Перенесено verbatim / хуки для разрыва импортных циклов remote-стека."""
from __future__ import annotations
from typing import Any

from noah.paths import app_data_dir

_push_hook = None
_relay_hook = None
_payload_hook = None


def push(event: dict) -> bool:
    fn = _push_hook
    return bool(fn and fn(event))


def relay_status() -> dict:
    fn = _relay_hook
    if fn is None:
        return {"enabled": False, "connected": False}
    try:
        return dict(fn())
    except Exception:
        return {"enabled": False, "connected": False}


def cores_payload(**kwargs) -> dict:
    fn = _payload_hook
    if fn is None:
        return {}
    try:
        return dict(fn(**kwargs))
    except Exception:
        return {}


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
        info["relay"] = relay_status()
    except Exception:
        pass
    return info
