"""Системный медиа-контроллер Ноя (clean-room).

Читает состояние воспроизведения ("Сейчас играет") и управляет плеерами
на Windows (WinRT GSMTC) и Linux (playerctl / MPRIS)
без привязки к закрытым сторонним библиотекам.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass

_CACHE_LOCK = threading.Lock()
_VOLUME_ADJUST_LOCK = threading.Lock()
_BRIGHTNESS_LOCK = threading.RLock()
_STATUS_CACHE: dict[str, object] = {"ts": 0.0, "data": None}

_CMD_ALIASES: dict[str, str] = {
    "play_pause": "play_pause",
    "playpause": "play_pause",
    "toggle": "play_pause",
    "play": "play",
    "pause": "pause",
    "пауза": "pause",
    "продолжить": "play",
    "играть": "play",
    "next": "next",
    "skip": "next",
    "forward": "next",
    "следующий": "next",
    "дальше": "next",
    "prev": "prev",
    "previous": "prev",
    "back": "prev",
    "предыдущий": "prev",
    "назад": "prev",
    "stop": "stop",
    "стоп": "stop",
}

_WIN_GSMTC_METHOD = {
    "play_pause": "TryTogglePlayPauseAsync",
    "play": "TryPlayAsync",
    "pause": "TryPauseAsync",
    "next": "TrySkipNextAsync",
    "prev": "TrySkipPreviousAsync",
    "stop": "TryStopAsync",
}

_PLAYERCTL_CMD = {
    "play_pause": "play-pause",
    "play": "play",
    "pause": "pause",
    "next": "next",
    "prev": "previous",
    "stop": "stop",
}

_WIN_GSMTC_SESSION_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    if (-not $netTask.Wait(1500)) { throw 'GSMTC operation timed out' }
    return $netTask.Result
}
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$sess = $mgr.GetCurrentSession()
"""

_WIN_GSMTC_PS = _WIN_GSMTC_SESSION_PS + r"""
if ($null -eq $sess) {
    @{ ok = $true; available = $true; playing = $false; status = 'idle'; title = ''; artist = ''; album = ''; source_app = '' } | ConvertTo-Json -Compress
    exit 0
}
$pb = $sess.GetPlaybackInfo()
$status = if ($null -ne $pb) { [string]$pb.PlaybackStatus } else { 'Unknown' }
$props = Await ($sess.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
@{
    ok = $true
    available = $true
    playing = ($status -eq 'Playing')
    status = $status.ToLowerInvariant()
    title = [string]($props.Title)
    artist = [string]($props.Artist)
    album = [string]($props.AlbumTitle)
    source_app = [string]($sess.SourceAppUserModelId)
} | ConvertTo-Json -Compress
""".strip()


@dataclass
class MediaSnapshot:
    ok: bool = True
    available: bool = False
    playing: bool = False
    status: str = "idle"
    title: str = ""
    artist: str = ""
    album: str = ""
    source_app: str = ""
    backend: str = "none"
    status_text: str = "Сейчас тишина"
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_media_command(command: str) -> str | None:
    key = str(command or "").strip().lower().replace("-", "_")
    return _CMD_ALIASES.get(key)


def invalidate_media_cache() -> None:
    with _CACHE_LOCK:
        _STATUS_CACHE["ts"] = 0.0
        _STATUS_CACHE["data"] = None


def _format_status_text(snap: MediaSnapshot) -> str:
    if snap.title and snap.artist:
        track = f"{snap.artist} — {snap.title}"
    elif snap.title:
        track = snap.title
    elif snap.playing:
        track = "Воспроизведение"
    else:
        return "Сейчас ничего не играет"
    prefix = "Играет: " if snap.playing else "На паузе: "
    return prefix + track


def _probe_linux_playerctl(timeout_s: float) -> MediaSnapshot:
    exe = shutil.which("playerctl")
    if not exe:
        return MediaSnapshot(
            ok=True,
            available=False,
            backend="linux:none",
            status_text="Плеер не подключён (установите playerctl для MPRIS)",
        )
    try:
        res = subprocess.run(
            [
                exe,
                "metadata",
                "--format",
                "{{status}}\t{{title}}\t{{artist}}\t{{album}}\t{{playerName}}",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception as exc:
        return MediaSnapshot(
            ok=False,
            available=True,
            backend="linux:playerctl",
            status_text="Не удалось опросить плеер",
            error=str(exc),
        )
    out = (res.stdout or "").strip()
    if res.returncode != 0 or not out:
        return MediaSnapshot(
            ok=True,
            available=True,
            playing=False,
            status="idle",
            backend="linux:playerctl",
            status_text="Сейчас ничего не играет",
        )
    parts = (out.splitlines()[0] + "\t\t\t\t").split("\t")
    st_raw = parts[0].strip().lower()
    snap = MediaSnapshot(
        ok=True,
        available=True,
        playing=(st_raw == "playing"),
        status=st_raw or "idle",
        title=parts[1].strip(),
        artist=parts[2].strip(),
        album=parts[3].strip(),
        source_app=parts[4].strip(),
        backend="linux:playerctl",
    )
    snap.status_text = _format_status_text(snap)
    return snap


def _windows_gsmtc_json(script: str, timeout_s: float) -> dict:
    ps = shutil.which("powershell") or shutil.which("powershell.exe") or "powershell"
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}
    res = subprocess.run(
        [ps, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
        capture_output=True, text=True, encoding="utf-8-sig", errors="replace",
        timeout=max(0.8, timeout_s), check=True, **flags,
    )
    data = json.loads(res.stdout.strip().splitlines()[-1])
    if not isinstance(data, dict) or type(data.get("ok")) is not bool:
        raise ValueError("Некорректный ответ GSMTC")
    return data


def _probe_windows_gsmtc(timeout_s: float) -> MediaSnapshot:
    try:
        data = _windows_gsmtc_json(_WIN_GSMTC_PS, timeout_s)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
        return MediaSnapshot(ok=False, available=False, backend="windows:gsmtc",
                             status_text="Статус плеера Windows недоступен", error=type(exc).__name__)
    snap = MediaSnapshot(
        ok=bool(data.get("ok", True)),
        available=bool(data.get("available", True)),
        playing=bool(data.get("playing", False)),
        status=str(data.get("status", "idle") or "idle"),
        title=str(data.get("title", "") or "").strip(),
        artist=str(data.get("artist", "") or "").strip(),
        album=str(data.get("album", "") or "").strip(),
        source_app=str(data.get("source_app", "") or "").strip(),
        backend="windows:gsmtc",
    )
    snap.status_text = _format_status_text(snap)
    return snap


def get_media_status(timeout_s: float = 2.0, cache_ttl: float = 3.0, force: bool = False) -> dict:
    """Получить текущий статус системного медиаплеера с коротким TTL-кэшем."""
    now = time.monotonic()
    if not force and cache_ttl > 0:
        with _CACHE_LOCK:
            cached = _STATUS_CACHE.get("data")
            ts = float(_STATUS_CACHE.get("ts") or 0.0)
            if isinstance(cached, dict) and (now - ts) < cache_ttl:
                return dict(cached)

    if sys.platform.startswith("win"):
        snap = _probe_windows_gsmtc(timeout_s)
    elif sys.platform.startswith("linux"):
        snap = _probe_linux_playerctl(timeout_s)
    else:
        snap = MediaSnapshot(
            ok=True,
            available=False,
            backend=f"other:{sys.platform}",
            status_text="Управление медиа доступно на Windows и Linux",
        )

    out = snap.to_dict()
    with _CACHE_LOCK:
        _STATUS_CACHE["ts"] = time.monotonic()
        _STATUS_CACHE["data"] = dict(out)
    return out


def send_media_command(command: str, timeout_s: float = 2.0) -> dict:
    """Отправить команду системному плееру: play_pause | play | pause | next | prev | stop."""
    norm = normalize_media_command(command)
    if norm is None:
        return {
            "ok": False,
            "command": str(command or ""),
            "error": "Неизвестная медиа-команда. Используйте play_pause, play, pause, next, prev или stop.",
        }

    invalidate_media_cache()

    if sys.platform.startswith("win"):
        method = _WIN_GSMTC_METHOD[norm]
        script = _WIN_GSMTC_SESSION_PS + f"""
if ($null -eq $sess) {{
    @{{ok = $false; reason = 'no_session'}} | ConvertTo-Json -Compress
    exit 0
}}
$accepted = Await ($sess.{method}()) ([bool])
@{{ok = [bool]$accepted}} | ConvertTo-Json -Compress
"""
        result = {"ok": False, "command": norm, "backend": "windows:gsmtc"}
        try:
            reply = _windows_gsmtc_json(script, timeout_s)
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return {**result, "error": "Не удалось получить подтверждение от плеера Windows."}
        if not reply["ok"]:
            reason = "Нет активного плеера Windows." if reply.get("reason") == "no_session" else "Плеер отклонил команду."
            return {**result, "error": reason}
        return {**result, "ok": True, "media": get_media_status(timeout_s=timeout_s, force=True)}

    if sys.platform.startswith("linux"):
        exe = shutil.which("playerctl")
        if not exe:
            return {
                "ok": False,
                "command": norm,
                "backend": "linux:playerctl",
                "error": "Для управления плеером в Linux требуется утилита playerctl.",
            }
        try:
            res = subprocess.run(
                [exe, _PLAYERCTL_CMD[norm]],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout or "Нет активного плеера").strip()
                return {
                    "ok": False,
                    "command": norm,
                    "backend": "linux:playerctl",
                    "error": err,
                }
            time.sleep(0.05)
            status = get_media_status(timeout_s=timeout_s, force=True)
            return {"ok": True, "command": norm, "backend": "linux:playerctl", "media": status}
        except Exception as exc:
            return {"ok": False, "command": norm, "backend": "linux:playerctl", "error": str(exc)}

    return {
        "ok": False,
        "command": norm,
        "backend": f"other:{sys.platform}",
        "error": f"Платформа {sys.platform} пока не поддерживает системные медиа-клавиши.",
    }


def get_now_playing(timeout_s: float = 2.0, cache_ttl: float = 3.0, force: bool = False) -> dict:
    """Совместимая обёртка для PWA-пульта: возвращает словарь статуса трека со статусом 'playing'/'paused'/'idle'."""
    d = dict(get_media_status(timeout_s=timeout_s, cache_ttl=cache_ttl, force=force) or {})
    if "status" not in d:
        if d.get("playing"):
            d["status"] = "playing"
        elif d.get("title"):
            d["status"] = "paused"
        else:
            d["status"] = "idle"
    return d


def control_media(command: str, timeout_s: float = 2.0) -> tuple[bool, str]:
    """Совместимая обёртка для PWA-пульта: выполняет медиа-команду и возвращает (ok, message)."""
    res = send_media_command(command, timeout_s=timeout_s)
    ok = bool(res.get("ok"))
    msg = str(
        res.get("error")
        or (res.get("media") or {}).get("status_text")
        or ("Выполнено" if ok else "Не удалось выполнить медиа-команду")
    )
    return ok, msg


def _clamp_pct(val: int | float) -> int:
    return max(0, min(100, int(round(float(val)))))


def get_volume_level(timeout_s: float = 1.5) -> dict:
    """Прочитать текущий уровень мастер-громкости (0..100) и флаг mute."""
    if sys.platform.startswith("win"):
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            device = AudioUtilities.GetSpeakers()
            # Новые версии pycaw возвращают AudioDevice с готовым
            # EndpointVolume; старые IMMDevice нужно активировать вручную.
            vol = getattr(device, "EndpointVolume", None)
            if vol is None:
                iface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                vol = cast(iface, POINTER(IAudioEndpointVolume))
            level = _clamp_pct(vol.GetMasterVolumeLevelScalar() * 100.0)
            muted = bool(vol.GetMute())
            return {"ok": True, "level": level, "muted": muted, "backend": "windows:pycaw"}
        except Exception as exc:
            return {"ok": False, "level": 50, "muted": False, "backend": "windows:pycaw", "error": str(exc)}

    if sys.platform.startswith("linux"):
        wpctl = shutil.which("wpctl")
        if wpctl:
            try:
                res = subprocess.run(
                    [wpctl, "get-volume", "@DEFAULT_AUDIO_SINK@"],
                    capture_output=True, text=True, timeout=timeout_s, check=False,
                )
                out = (res.stdout or "").strip()
                if res.returncode == 0 and out:
                    parts = out.split()
                    for token in parts:
                        try:
                            fval = float(token)
                            return {
                                "ok": True,
                                "level": _clamp_pct(fval * 100.0),
                                "muted": "[MUTED]" in out.upper(),
                                "backend": "linux:wpctl",
                            }
                        except ValueError:
                            continue
            except Exception:
                pass
        pactl = shutil.which("pactl")
        if pactl:
            try:
                res = subprocess.run(
                    [pactl, "get-sink-volume", "@DEFAULT_SINK@"],
                    capture_output=True, text=True, timeout=timeout_s, check=False,
                )
                import re as _re
                m = _re.search(r"(\d+)%", res.stdout or "")
                if res.returncode == 0 and m:
                    m_res = subprocess.run(
                        [pactl, "get-sink-mute", "@DEFAULT_SINK@"],
                        capture_output=True, text=True, timeout=timeout_s, check=False,
                    )
                    muted = "yes" in (m_res.stdout or "").lower()
                    return {
                        "ok": True,
                        "level": _clamp_pct(int(m.group(1))),
                        "muted": muted,
                        "backend": "linux:pactl",
                    }
            except Exception:
                pass
        amixer = shutil.which("amixer")
        if amixer:
            try:
                res = subprocess.run(
                    [amixer, "get", "Master"],
                    capture_output=True, text=True, timeout=timeout_s, check=False,
                )
                import re as _re
                m = _re.search(r"\[(\d{1,3})%\]", res.stdout or "")
                if res.returncode == 0 and m:
                    return {
                        "ok": True,
                        "level": _clamp_pct(int(m.group(1))),
                        "muted": "[off]" in (res.stdout or "").lower(),
                        "backend": "linux:amixer",
                    }
            except Exception:
                pass
        return {"ok": False, "level": 50, "muted": False, "backend": "linux:none", "error": "Нет wpctl/pactl/amixer"}

    return {"ok": False, "level": 50, "muted": False, "backend": f"other:{sys.platform}", "error": "Не поддерживается"}


def adjust_volume(delta_pct: int) -> dict:
    """Изменить мастер-громкость относительно прочитанного текущего уровня."""
    try:
        delta = int(delta_pct)
    except (TypeError, ValueError):
        return {"ok": False, "level": None, "delta": 0, "error": "Некорректный шаг громкости."}

    # Колесо может прислать несколько событий почти одновременно. Сериализуем
    # чтение + запись, чтобы шаги не терялись (например, два раза +5 не стали +5).
    with _VOLUME_ADJUST_LOCK:
        try:
            cur = get_volume_level()
        except Exception as exc:
            cur = {"ok": False, "error": str(exc)}
        if not isinstance(cur, dict) or not cur.get("ok"):
            detail = str((cur or {}).get("error") or "уровень не прочитан") if isinstance(cur, dict) else "уровень не прочитан"
            backend = str(cur.get("backend") or "") if isinstance(cur, dict) else ""
            result = {
                "ok": False,
                "level": None,
                "delta": delta,
                "error": f"Не удалось прочитать текущую громкость: {detail}",
            }
            if backend:
                result["backend"] = backend
            return result

        try:
            base = _clamp_pct(cur.get("level"))
        except (TypeError, ValueError, OverflowError):
            return {
                "ok": False,
                "level": None,
                "delta": delta,
                "error": "Не удалось определить текущую громкость.",
            }

        if delta == 0:
            return {"ok": True, "level": base, "delta": 0, "message": "Громкость без изменений."}

        target = _clamp_pct(base + delta)
        try:
            from noah.actions.system import set_volume
            msg = str(set_volume(target) or "")
        except Exception as exc:
            return {"ok": False, "level": base, "delta": delta, "error": str(exc)}

        ok = bool(msg.strip()) and not msg.strip().lower().startswith(("ошибка", "не удалось"))
        result = {
            "ok": ok,
            # При ошибке показываем фактически прочитанное значение, а не
            # целевое, которое система не подтвердила.
            "level": target if ok else base,
            "delta": delta,
        }
        result["message" if ok else "error"] = msg or "Не удалось изменить громкость."
        backend = str(cur.get("backend") or "")
        if backend:
            result["backend"] = backend
        return result


def get_brightness(timeout_s: float = 1.5) -> dict:
    """Прочитать яркость экрана (0..100), где доступно (ноутбуки / ACPI / DDC)."""
    if sys.platform.startswith("win"):
        ps = shutil.which("powershell") or shutil.which("powershell.exe") or "powershell"
        kw: dict = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": timeout_s, "check": False}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000
        try:
            res = subprocess.run(
                [ps, "-NoProfile", "-NonInteractive", "-Command",
                 "$ErrorActionPreference='Stop'; Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Where-Object Active | Select-Object -First 1 -ExpandProperty CurrentBrightness"],
                **kw,
            )
            raw = (res.stdout or "").strip()
            if res.returncode == 0 and raw.isdigit():
                return {"ok": True, "level": _clamp_pct(int(raw)), "backend": "windows:wmi"}
        except Exception as exc:
            return {"ok": False, "level": 75, "backend": "windows:wmi", "error": str(exc)}
        return {"ok": False, "level": 75, "backend": "windows:wmi", "error": "Монитор не поддерживает WMI brightness"}

    if sys.platform.startswith("linux"):
        bctl = shutil.which("brightnessctl")
        if bctl:
            try:
                cur = subprocess.run([bctl, "--class=backlight", "get"], capture_output=True, text=True, timeout=timeout_s, check=False)
                mx = subprocess.run([bctl, "--class=backlight", "max"], capture_output=True, text=True, timeout=timeout_s, check=False)
                if cur.returncode == 0 and mx.returncode == 0:
                    c_v = float(cur.stdout.strip())
                    m_v = float(mx.stdout.strip())
                    if 0 <= c_v <= m_v and m_v > 0 and math.isfinite(m_v):
                        return {"ok": True, "level": _clamp_pct(100.0 * c_v / m_v), "backend": "linux:brightnessctl"}
            except Exception:
                pass
        from pathlib import Path as _Path
        bl_root = _Path("/sys/class/backlight")
        if bl_root.is_dir():
            for dev in sorted(bl_root.iterdir()):
                try:
                    c_v = float((dev / "brightness").read_text().strip())
                    m_v = float((dev / "max_brightness").read_text().strip())
                    if 0 <= c_v <= m_v and m_v > 0 and math.isfinite(m_v):
                        return {"ok": True, "level": _clamp_pct(100.0 * c_v / m_v), "backend": f"linux:sysfs:{dev.name}"}
                except Exception:
                    continue
        return {"ok": False, "level": 75, "backend": "linux:none", "error": "Яркость недоступна"}

    return {"ok": False, "level": 75, "backend": f"other:{sys.platform}", "error": "Не поддерживается"}


def set_brightness(level: int, timeout_s: float = 1.8) -> dict:
    """Установить яркость экрана (0..100)."""
    with _BRIGHTNESS_LOCK:
        return _set_brightness(level, timeout_s)


def _set_brightness(level: int, timeout_s: float) -> dict:
    try:
        if isinstance(level, bool) or not math.isfinite(float(level)):
            raise ValueError
        target = _clamp_pct(level)
    except (TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "Некорректный уровень яркости."}
    if sys.platform.startswith("win"):
        ps = shutil.which("powershell") or shutil.which("powershell.exe") or "powershell"
        kw: dict = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": timeout_s, "check": False}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000
        try:
            ps_script = (
                "$ErrorActionPreference='Stop'; "
                "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Where-Object Active | Select-Object -First 1; "
                "if ($null -eq $m) { throw 'WmiMonitorBrightnessMethods unavailable' }; "
                f"$r = Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
                f"-Arguments @{{Timeout=[uint32]0; Brightness=[byte]{target}}}; "
                "if ($null -eq $r.ReturnValue -or $r.ReturnValue -ne 0) { throw 'WmiSetBrightness failed' }; "
                "'NOAH_BRIGHTNESS_OK'"
            )
            res = subprocess.run(
                [ps, "-NoProfile", "-NonInteractive", "-Command", ps_script],
                **kw,
            )
            if res.returncode == 0 and (res.stdout or "").strip() == "NOAH_BRIGHTNESS_OK":
                return {"ok": True, "level": target, "backend": "windows:wmi", "message": f"Яркость установлена на {target}%."}
            return {"ok": False, "level": target, "backend": "windows:wmi", "error": (res.stderr or "WMI error").strip()}
        except Exception as exc:
            return {"ok": False, "level": target, "backend": "windows:wmi", "error": str(exc)}

    if sys.platform.startswith("linux"):
        bctl = shutil.which("brightnessctl")
        if bctl:
            try:
                res = subprocess.run([bctl, "--class=backlight", "--machine-readable", "set", f"{max(5, target)}%"],
                                     capture_output=True, text=True, timeout=timeout_s, check=False)
                if res.returncode != 0:
                    return {"ok": False, "backend": "linux:brightnessctl",
                            "error": (res.stderr or "brightnessctl отклонил изменение яркости.").strip()}
                rows = [row.split(",") for row in (res.stdout or "").strip().splitlines()]
                if len(rows) == 1 and len(rows[0]) == 5 and rows[0][1] == "backlight":
                    current, maximum = int(rows[0][2]), int(rows[0][4])
                    if 0 <= current <= maximum and maximum > 0:
                        actual = _clamp_pct(100.0 * current / maximum)
                        return {"ok": True, "level": actual, "backend": "linux:brightnessctl",
                                "message": f"Яркость установлена на {actual}%."}
                return {"ok": False, "backend": "linux:brightnessctl", "error": "brightnessctl не подтвердил уровень яркости."}
            except Exception as exc:
                return {"ok": False, "backend": "linux:brightnessctl", "error": str(exc)}
        return {"ok": False, "level": target, "backend": "linux:none", "error": "Установите brightnessctl для управления яркостью на Linux."}

    return {"ok": False, "level": target, "backend": f"other:{sys.platform}", "error": "Не поддерживается"}


def adjust_brightness(delta_pct: int) -> dict:
    """Изменить яркость экрана относительно текущего значения на delta_pct."""
    try:
        if isinstance(delta_pct, bool):
            raise ValueError
        delta = int(delta_pct)
    except (TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "Некорректное смещение яркости."}
    with _BRIGHTNESS_LOCK:
        cur = get_brightness()
        if not cur.get("ok"):
            return {**cur, "delta": delta, "error": "Не удалось прочитать текущую яркость; уровень не изменён."}
        target = max(5, min(100, int(cur["level"]) + delta))
        return {**set_brightness(target), "delta": delta}


def _parse_pactl_sink_inputs(raw: str) -> list[dict]:
    """Разобрать вывод `pactl list sink-inputs` в чистый список аудиопотоков приложений."""
    import re as _re
    sessions: list[dict] = []
    cur: dict | None = None
    for raw_line in str(raw or "").splitlines():
        line = raw_line.strip()
        m_id = _re.match(r"^Sink Input #(\d+)", line)
        if m_id:
            if cur is not None:
                sessions.append(cur)
            cur = {"id": int(m_id.group(1)), "name": f"stream-{m_id.group(1)}", "pid": 0, "volume_pct": 100, "muted": False}
            continue
        if cur is None:
            continue
        if line.startswith("Mute:"):
            cur["muted"] = "yes" in line.lower()
        elif line.startswith("Volume:"):
            m_v = _re.search(r"(\d{1,3})%", line)
            if m_v:
                cur["volume_pct"] = _clamp_pct(int(m_v.group(1)))
        elif line.startswith("application.name ="):
            cur["name"] = line.split("=", 1)[1].strip().strip('"')
        elif line.startswith("application.process.binary =") and cur["name"].startswith("stream-"):
            cur["name"] = line.split("=", 1)[1].strip().strip('"')
        elif line.startswith("application.process.id ="):
            try:
                cur["pid"] = int(line.split("=", 1)[1].strip().strip('"'))
            except ValueError:
                pass
    if cur is not None:
        sessions.append(cur)
    return sessions


def list_app_audio_sessions(timeout_s: float = 2.0) -> list[dict]:
    """Список активных аудио-сессий приложений (микшер по программам)."""
    if sys.platform.startswith("win"):
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
            by_name: dict[str, dict] = {}
            for sess in AudioUtilities.GetAllSessions() or []:
                proc = getattr(sess, "Process", None)
                if proc is None:
                    continue
                try:
                    name = str(proc.name() or "").strip()
                    pid = int(proc.pid)
                except Exception:
                    continue
                if not name:
                    continue
                try:
                    sv = sess._ctl.QueryInterface(ISimpleAudioVolume)
                    vol_pct = _clamp_pct(sv.GetMasterVolume() * 100.0)
                    muted = bool(sv.GetMute())
                except Exception:
                    vol_pct = 100
                    muted = False
                entry = {"id": pid, "pid": pid, "name": name, "volume_pct": vol_pct, "muted": muted}
                key = name.lower()
                prev = by_name.get(key)
                if prev is None or (prev["muted"] and not muted) or (prev["muted"] == muted and vol_pct > prev["volume_pct"]):
                    by_name[key] = entry
            return list(by_name.values())
        except Exception:
            return []

    if sys.platform.startswith("linux"):
        pactl = shutil.which("pactl")
        if not pactl:
            return []
        try:
            res = subprocess.run([pactl, "list", "sink-inputs"], capture_output=True, text=True,
                                 timeout=timeout_s, check=False, env={**os.environ, "LC_ALL": "C"})
            if res.returncode == 0:
                return _parse_pactl_sink_inputs(res.stdout or "")
        except Exception:
            pass
        return []

    return []


def set_app_volume(
    app_name: str,
    level_pct: int | None = None,
    muted: bool | None = None,
    timeout_s: float = 2.0,
) -> dict:
    """Установить громкость или mute конкретного приложения в микшере."""
    needle = str(app_name or "").strip().casefold()
    if not needle:
        return {"ok": False, "error": "Укажите имя приложения для микшера."}
    if level_pct is None and muted is None:
        return {"ok": False, "error": "Укажите громкость или состояние звука."}
    if muted is not None and type(muted) is not bool:
        return {"ok": False, "error": "Состояние звука должно быть логическим значением."}
    try:
        if level_pct is not None and (isinstance(level_pct, bool) or not math.isfinite(float(level_pct))):
            raise ValueError
        level = _clamp_pct(level_pct) if level_pct is not None else None
    except (TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "Некорректная громкость приложения."}

    if sys.platform.startswith("win"):
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
            sessions = []
            for sess in AudioUtilities.GetAllSessions() or []:
                proc = getattr(sess, "Process", None)
                if proc is not None:
                    try:
                        name = str(proc.name() or "").strip()
                    except Exception:
                        continue
                    if name:
                        sessions.append((name, sess))
        except Exception as exc:
            return {"ok": False, "error": f"Не удалось прочитать микшер Windows: {type(exc).__name__}."}
        backend = "windows:pycaw"

        def apply(sess, operation):
            volume = sess._ctl.QueryInterface(ISimpleAudioVolume)
            if operation == "volume":
                volume.SetMasterVolume(level / 100.0, None)
            else:
                volume.SetMute(1 if muted else 0, None)
            return True

    elif sys.platform.startswith("linux"):
        pactl = shutil.which("pactl")
        if not pactl:
            return {"ok": False, "error": "Для по-приложенческого микшера на Linux требуется pactl (PulseAudio/PipeWire)."}
        sessions = [(item["name"], item["id"]) for item in list_app_audio_sessions(timeout_s=timeout_s)]
        backend = "linux:pactl"

        def apply(sid, operation):
            command, value = (("set-sink-input-volume", f"{level}%") if operation == "volume"
                              else ("set-sink-input-mute", "1" if muted else "0"))
            result = subprocess.run([pactl, command, str(sid), value], capture_output=True,
                                    timeout=timeout_s, check=False)
            return result.returncode == 0

    else:
        return {"ok": False, "error": f"Платформа {sys.platform} не поддерживает по-приложенческий микшер."}

    exact = [(name, session) for name, session in sessions if name.casefold() == needle]
    matches = exact or [(name, session) for name, session in sessions if needle in name.casefold()]
    if not matches:
        return {"ok": False, "error": f"Приложение «{app_name}» не найдено среди активных аудиопотоков."}
    if len({name.casefold() for name, _ in matches}) > 1:
        return {"ok": False, "error": "Подходят несколько приложений. Укажите точное имя из микшера."}

    operations = (["volume"] if level is not None else []) + (["mute"] if muted is not None else [])
    succeeded = 0
    for _name, session in matches:
        for operation in operations:
            try:
                succeeded += int(apply(session, operation))
            except Exception:
                pass
    total = len(matches) * len(operations)
    result = {"ok": succeeded == total, "matched": [name for name, _ in matches], "level": level,
              "muted": muted, "backend": backend, "applied": succeeded, "requested": total}
    if succeeded != total:
        result["error"] = f"Микшер применил {succeeded} из {total} изменений. Проверьте состояние аудиопотоков."
    return result
