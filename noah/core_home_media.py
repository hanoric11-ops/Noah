"""Media and device-control actions exposed by the home surface."""
from __future__ import annotations

from typing import Any


def handle_home_media(
    message: dict,
    act: str,
    *,
    get_media_status: Any,
    send_media_command: Any,
) -> dict | None:
    """Handle media, volume, brightness and per-app mixer actions."""
    if act == "media":
        cmd = str(message.get("command") or "").strip()
        if not cmd:
            st = get_media_status(force=bool(message.get("force", True)))
            return {"ok": bool(st.get("ok", True)), "action": act, "media": st}
        mr = send_media_command(cmd)
        if not mr.get("media"):
            mr["media"] = get_media_status(force=False)
        return {"action": act, **mr}
    if act == "volume_step":
        from noah.media_control import adjust_volume
        try:
            delta = int(message.get("delta", 0) or 0)
        except (TypeError, ValueError):
            return {"ok": False, "action": act, "error": "Некорректный шаг громкости."}
        res = adjust_volume(delta)
        return {"action": act, **res}
    if act == "brightness_step":
        from noah.media_control import adjust_brightness
        try:
            delta = int(message.get("delta", 0) or 0)
        except (TypeError, ValueError):
            return {"ok": False, "action": act, "error": "Некорректный шаг яркости."}
        res = adjust_brightness(delta)
        return {"action": act, **res}
    if act == "app_mixer_list":
        from noah.media_control import list_app_audio_sessions
        return {"ok": True, "action": act, "sessions": list_app_audio_sessions()}
    if act == "app_mixer_set":
        from noah.media_control import list_app_audio_sessions, set_app_volume
        res = set_app_volume(
            str(message.get("app_name") or ""),
            level_pct=message.get("level"),
            muted=message.get("muted"),
        )
        if res.get("ok") or res.get("applied", 0) > 0:
            res["sessions"] = list_app_audio_sessions()
        return {"action": act, **res}

    return None
