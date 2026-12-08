"""Системный медиа-контроллер Ноя (clean-room).

Читает состояние воспроизведения ("Сейчас играет") и управляет плеерами
на Windows (WinRT GSMTC + виртуальные медиа-клавиши) и Linux (playerctl / MPRIS)
без привязки к закрытым сторонним библиотекам.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass

_CACHE_LOCK = threading.Lock()
_STATUS_CACHE: dict[str, object] = {"ts": 0.0, "data": None}

_CMD_ALIASES: dict[str, str] = {
    "play_pause": "play_pause",
    "playpause": "play_pause",
    "toggle": "play_pause",
    "play": "play_pause",
    "pause": "play_pause",
    "пауза": "play_pause",
    "продолжить": "play_pause",
    "играть": "play_pause",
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

_WIN_MEDIA_VK = {
    "next": 0xB0,       # VK_MEDIA_NEXT_TRACK
    "prev": 0xB1,       # VK_MEDIA_PREV_TRACK
    "stop": 0xB2,       # VK_MEDIA_STOP
    "play_pause": 0xB3, # VK_MEDIA_PLAY_PAUSE
}

_PLAYERCTL_CMD = {
    "play_pause": "play-pause",
    "next": "next",
    "prev": "previous",
    "stop": "stop",
}

_WIN_GSMTC_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(1500) | Out-Null
    return $netTask.Result
}
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$sess = $mgr.GetCurrentSession()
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


def _probe_windows_gsmtc(timeout_s: float) -> MediaSnapshot:
    ps = shutil.which("powershell") or shutil.which("powershell.exe") or "powershell"
    kw: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": max(0.8, timeout_s),
        "check": False,
    }
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    try:
        res = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-Command", _WIN_GSMTC_PS],
            **kw,
        )
    except Exception as exc:
        return MediaSnapshot(
            ok=False,
            available=True,
            backend="windows:gsmtc",
            status_text="Медиа-клавиши готовы (статус GSMTC недоступен)",
            error=str(exc),
        )
    raw = (res.stdout or "").strip()
    if res.returncode != 0 or not raw:
        return MediaSnapshot(
            ok=True,
            available=True,
            playing=False,
            status="idle",
            backend="windows:gsmtc",
            status_text="Сейчас ничего не играет",
        )
    try:
        # Берём последнюю строку на случай лишних предупреждений в stdout.
        data = json.loads(raw.splitlines()[-1])
    except Exception as exc:
        return MediaSnapshot(
            ok=False,
            available=True,
            backend="windows:gsmtc",
            status_text="Медиа-клавиши готовы",
            error=str(exc),
        )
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
    """Отправить команду системному плееру: play_pause | next | prev | stop."""
    norm = normalize_media_command(command)
    if norm is None:
        return {
            "ok": False,
            "command": str(command or ""),
            "error": "Неизвестная медиа-команда. Используйте play_pause, next, prev или stop.",
        }

    invalidate_media_cache()

    if sys.platform.startswith("win"):
        vk = _WIN_MEDIA_VK[norm]
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.keybd_event(vk, 0, 0, 0)
            user32.keybd_event(vk, 0, 2, 0)
            time.sleep(0.08)
            status = get_media_status(timeout_s=timeout_s, force=True)
            return {"ok": True, "command": norm, "backend": "windows:vk", "media": status}
        except Exception as exc:
            return {"ok": False, "command": norm, "backend": "windows:vk", "error": str(exc)}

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
