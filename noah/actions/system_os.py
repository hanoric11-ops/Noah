"""Персонализация ОС и бэкап настроек ОС/реестра.

Принцип безопасности:
  1) Перед ЛЮБЫМ изменением темы, обоев, акцента или панели задач
     обязательно создаётся автобэкап текущих настроек ОС/реестра.
  2) Бэкапы сохраняются в `backups_dir(resolve_backup_root()) / "os_backups"`
     в виде JSON-снимка параметров (а на Windows — дополнительно экспорт
     веток HKCU через `reg export`).
  3) Откат выполняется в 1 клик (`os_backup(action="restore", name="latest")`).

Действия:
  os_personalize — status (safe), set_theme / set_wallpaper / set_accent /
                   set_taskbar (confirm + автобэкап до изменения).
  os_backup      — list / snapshot_apps (safe), create / restore /
                   restore_point (confirm).
"""
from __future__ import annotations

import ctypes
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from noah.actions.registry import Action, register
from noah.backup import backups_dir, resolve_backup_root

_HEX_COLOR_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")
_WALLPAPER_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}

_WIN_REG_KEYS = (
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
    r"HKCU\Control Panel\Desktop",
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Accent",
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
)


def os_backups_dir() -> Path:
    d = backups_dir(resolve_backup_root()) / "os_backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _hex_to_abgr_dword(hex_color: str) -> int:
    c = hex_color.lstrip("#")
    r = int(c[0:2], 16)
    g = int(c[2:4], 16)
    b = int(c[4:6], 16)
    return (0xFF << 24) | (b << 16) | (g << 8) | r


def _abgr_dword_to_hex(val: int) -> str:
    r = val & 0xFF
    g = (val >> 8) & 0xFF
    b = (val >> 16) & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _run_cmd(argv: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        res = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
        return int(res.returncode), res.stdout or "", res.stderr or ""
    except Exception as exc:
        return 1, "", str(exc)


# ------------------------------------------------------------------ backend ОС

def read_os_state() -> dict:
    """Прочитать текущее состояние персонализации ОС (Windows / Linux)."""
    state = {
        "platform": sys.platform,
        "theme": "unknown",
        "wallpaper": "",
        "accent": "",
        "taskbar_alignment": "",
        "taskbar_autohide": None,
    }
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                    val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
                    state["theme"] = "light" if int(val) else "dark"
            except Exception:
                pass
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as k:
                    wp, _ = winreg.QueryValueEx(k, "Wallpaper")
                    state["wallpaper"] = str(wp or "")
            except Exception:
                pass
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as k:
                    col, _ = winreg.QueryValueEx(k, "AccentColorMenu")
                    state["accent"] = _abgr_dword_to_hex(int(col))
            except Exception:
                pass
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced") as k:
                    al, _ = winreg.QueryValueEx(k, "TaskbarAl")
                    state["taskbar_alignment"] = "center" if int(al) == 1 else "left"
            except Exception:
                pass
        except Exception:
            pass
        return state

    # Linux (GNOME / gsettings) — resolve only a system-installed executable.
    gsettings = _trusted_linux_command("gsettings")
    if gsettings:
        rc, out, _ = _run_cmd([gsettings, "get", "org.gnome.desktop.interface", "color-scheme"])
        if rc == 0:
            state["theme"] = "dark" if "dark" in out.lower() else "light"
        rc2, out2, _ = _run_cmd([gsettings, "get", "org.gnome.desktop.background", "picture-uri"])
        if rc2 == 0:
            state["wallpaper"] = out2.strip().strip("'\"")
    return state


def _apply_theme_os(theme: str) -> dict:
    t = str(theme or "").strip().lower()
    if t not in ("dark", "light"):
        return {"ok": False, "error": "Тема должна быть 'dark' или 'light'."}

    if os.name == "nt":
        try:
            import winreg  # type: ignore
            val = 0 if t == "dark" else 1
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
                winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
            return {"ok": True, "theme": t, "backend": "winreg"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    gsettings = _trusted_linux_command("gsettings")
    if gsettings:
        scheme = "prefer-dark" if t == "dark" else "default"
        rc, _out, err = _run_cmd([gsettings, "set", "org.gnome.desktop.interface", "color-scheme", scheme])
        if rc == 0:
            return {"ok": True, "theme": t, "backend": "gsettings"}
        return {"ok": False, "error": err or "gsettings failed"}

    # Fallback-маркер пользовательского конфига (headless Linux без DE)
    cfg_p = os_backups_dir() / "linux_theme_state.json"
    cfg_p.write_text(json.dumps({"theme": t}, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "theme": t, "backend": "local_state", "note": "DE (gsettings) не обнаружен, сохранено локально."}


def _apply_wallpaper_os(path: str) -> dict:
    p = Path(str(path or "")).expanduser()
    if not p.is_file():
        return {"ok": False, "error": f"Файл обоев не найден: {p}"}
    if p.suffix.lower() not in _WALLPAPER_EXTS:
        return {"ok": False, "error": f"Неподдерживаемый формат обоев ({p.suffix})."}

    abs_path = str(p.resolve())
    if os.name == "nt":
        try:
            SPI_SETDESKWALLPAPER = 20
            SPIF_UPDATEINIFILE = 0x01
            SPIF_SENDCHANGE = 0x02
            ok = bool(ctypes.windll.user32.SystemParametersInfoW(
                SPI_SETDESKWALLPAPER, 0, abs_path, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE
            ))
            return {"ok": ok, "wallpaper": abs_path, "backend": "SystemParametersInfoW"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    if shutil.which("gsettings"):
        uri = p.resolve().as_uri()
        rc, _out, err = _run_cmd(["gsettings", "set", "org.gnome.desktop.background", "picture-uri", uri])
        _run_cmd(["gsettings", "set", "org.gnome.desktop.background", "picture-uri-dark", uri])
        if rc == 0:
            return {"ok": True, "wallpaper": abs_path, "backend": "gsettings"}
        return {"ok": False, "error": err or "gsettings failed"}

    cfg_p = os_backups_dir() / "linux_theme_state.json"
    cur = {}
    if cfg_p.is_file():
        try:
            cur = json.loads(cfg_p.read_text(encoding="utf-8"))
        except Exception:
            cur = {}
    cur["wallpaper"] = abs_path
    cfg_p.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "wallpaper": abs_path, "backend": "local_state"}


def _apply_accent_os(color_hex: str) -> dict:
    raw = str(color_hex or "").strip()
    if not _HEX_COLOR_RE.match(raw):
        return {"ok": False, "error": "Цвет должен быть в формате #RRGGBB (например #2b7de9)."}
    norm = "#" + raw.lstrip("#").lower()
    if os.name == "nt":
        try:
            import winreg  # type: ignore
            dword = _hex_to_abgr_dword(norm)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as k:
                winreg.SetValueEx(k, "AccentColorMenu", 0, winreg.REG_DWORD, dword)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                winreg.SetValueEx(k, "ColorPrevalence", 0, winreg.REG_DWORD, 1)
            return {"ok": True, "accent": norm, "backend": "winreg"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    cfg_p = os_backups_dir() / "linux_theme_state.json"
    cur = {}
    if cfg_p.is_file():
        try:
            cur = json.loads(cfg_p.read_text(encoding="utf-8"))
        except Exception:
            cur = {}
    cur["accent"] = norm
    cfg_p.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "accent": norm, "backend": "local_state"}


def _apply_taskbar_os(autohide: bool | None = None, alignment: str = "") -> dict:
    al = str(alignment or "").strip().lower()
    if al and al not in ("left", "center"):
        return {"ok": False, "error": "alignment должен быть 'left' или 'center'."}

    if os.name == "nt":
        try:
            import winreg  # type: ignore
            if al:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced") as k:
                    winreg.SetValueEx(k, "TaskbarAl", 0, winreg.REG_DWORD, 1 if al == "center" else 0)
            if autohide is not None:
                key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StuckRects3"
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as k:
                    data, rtype = winreg.QueryValueEx(k, "Settings")
                    buf = bytearray(data)
                    if len(buf) > 8:
                        buf[8] = 0x03 if autohide else 0x02
                        winreg.SetValueEx(k, "Settings", 0, rtype, bytes(buf))
            return {"ok": True, "alignment": al, "autohide": autohide, "backend": "winreg"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    if shutil.which("gsettings") and al:
        pos = "BOTTOM"
        _run_cmd(["gsettings", "set", "org.gnome.shell.extensions.dash-to-dock", "dock-position", pos])
        if autohide is not None:
            _run_cmd(["gsettings", "set", "org.gnome.shell.extensions.dash-to-dock", "dock-fixed", "false" if autohide else "true"])
    return {"ok": True, "alignment": al, "autohide": autohide, "backend": "local_state"}


# ------------------------------------------------------------------ бэкап и откат

def create_os_backup(tag: str = "manual") -> dict:
    """Создать снимок настроек ОС (и экспорт веток реестра на Windows)."""
    bdir = os_backups_dir()
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_tag = re.sub(r"[^a-zA-Z0-9_\-]+", "_", str(tag or "manual").strip())[:40] or "manual"
    base_name = f"os_{stamp}_{safe_tag}"
    state = read_os_state()

    reg_files: list[str] = []
    if os.name == "nt" and shutil.which("reg"):
        for idx, reg_key in enumerate(_WIN_REG_KEYS, 1):
            rf = bdir / f"{base_name}_{idx}.reg"
            rc, _out, _err = _run_cmd(["reg", "export", reg_key, str(rf), "/y"], timeout=10)
            if rc == 0 and rf.is_file():
                reg_files.append(rf.name)

    payload = {
        "name": f"{base_name}.json",
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "tag": safe_tag,
        "state": state,
        "reg_files": reg_files,
    }
    json_path = bdir / f"{base_name}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "name": json_path.name, "path": str(json_path), "reg_files": reg_files, "state": state}


def list_os_backups() -> list[dict]:
    bdir = os_backups_dir()
    items: list[dict] = []
    for p in sorted(bdir.glob("os_*.json"), reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            items.append({
                "name": p.name,
                "created_at": data.get("created_at", ""),
                "tag": data.get("tag", ""),
                "reg_files": data.get("reg_files", []),
                "state": data.get("state", {}),
            })
        except Exception:
            continue
    return items


def restore_os_backup(name: str = "latest") -> dict:
    """Восстановить настройки ОС и реестра из снимка (1-клик откат)."""
    bdir = os_backups_dir()
    items = list_os_backups()
    target_name = str(name or "latest").strip()
    if target_name in ("", "latest", "last", "последний"):
        if not items:
            return {"ok": False, "error": "Нет ни одного бэкапа настроек ОС."}
        target_name = items[0]["name"]

    snap_path = bdir / os.path.basename(target_name)
    if not snap_path.is_file():
        return {"ok": False, "error": f"Бэкап ОС не найден: {target_name}"}

    data = json.loads(snap_path.read_text(encoding="utf-8"))
    reg_imported = 0
    if os.name == "nt" and shutil.which("reg"):
        for rf_name in data.get("reg_files") or []:
            rf = bdir / os.path.basename(str(rf_name))
            if rf.is_file():
                rc, _out, _err = _run_cmd(["reg", "import", str(rf)], timeout=10)
                if rc == 0:
                    reg_imported += 1

    st = data.get("state") or {}
    applied: list[str] = []
    if st.get("theme") in ("dark", "light"):
        if _apply_theme_os(st["theme"]).get("ok"):
            applied.append(f"theme={st['theme']}")
    wp = str(st.get("wallpaper") or "")
    if wp and Path(wp.replace("file://", "")).is_file():
        if _apply_wallpaper_os(wp.replace("file://", "")).get("ok"):
            applied.append("wallpaper")
    acc = str(st.get("accent") or "")
    if acc and _HEX_COLOR_RE.match(acc):
        if _apply_accent_os(acc).get("ok"):
            applied.append(f"accent={acc}")
    al = str(st.get("taskbar_alignment") or "")
    if al in ("left", "center") or st.get("taskbar_autohide") is not None:
        _apply_taskbar_os(autohide=st.get("taskbar_autohide"), alignment=al)
        applied.append("taskbar")

    return {
        "ok": True,
        "name": target_name,
        "reg_imported": reg_imported,
        "applied": applied,
    }


def _optional_inventory_limit(limit: int | None) -> int | None:
    """Normalize an optional caller-requested cap without imposing a hard maximum."""
    return None if limit is None else max(1, int(limit))


def _application_entry_directories() -> tuple[Path, ...]:
    """Return the system and current-user desktop launcher directories."""
    return (Path("/usr/share/applications"), Path.home() / ".local" / "share" / "applications")


def collect_installed_apps(limit: int | None = None) -> list[dict]:
    """Collect all available app records; an optional caller limit is not capped."""
    apps: list[dict] = []
    seen: set[str] = set()
    selected_limit = _optional_inventory_limit(limit)
    if os.name == "nt":
        try:
            import winreg  # type: ignore
            roots = [
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]
            for hive, sub in roots:
                try:
                    with winreg.OpenKey(hive, sub) as key:
                        count = winreg.QueryInfoKey(key)[0]
                        for i in range(count):
                            if selected_limit is not None and len(apps) >= selected_limit:
                                return apps
                            try:
                                sk_name = winreg.EnumKey(key, i)
                                with winreg.OpenKey(key, sk_name) as sk:
                                    dn, _ = winreg.QueryValueEx(sk, "DisplayName")
                                    ver = ""
                                    try:
                                        ver, _ = winreg.QueryValueEx(sk, "DisplayVersion")
                                    except Exception:
                                        pass
                                    name = str(dn or "").strip()
                                    if name and name.lower() not in seen:
                                        seen.add(name.lower())
                                        apps.append({"name": name, "version": str(ver or "")})
                            except Exception:
                                continue
                except Exception:
                    continue
        except Exception:
            pass
    else:
        for directory in _application_entry_directories():
            if not directory.is_dir():
                continue
            for fp in sorted(directory.glob("*.desktop")):
                name = fp.stem
                if name.lower() not in seen:
                    seen.add(name.lower())
                    apps.append({"name": name, "source": str(directory)})
                if selected_limit is not None and len(apps) >= selected_limit:
                    break
            if selected_limit is not None and len(apps) >= selected_limit:
                break
    return apps if selected_limit is None else apps[:selected_limit]


def _security_state_from_bool(value: object) -> str:
    if value is True:
        return "enabled"
    if value is False:
        return "disabled"
    return "unknown"


def _windows_directory() -> Path | None:
    """Ask Windows for its directory instead of trusting process environment variables."""
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        length = int(ctypes.windll.kernel32.GetWindowsDirectoryW(buffer, len(buffer)))
        if length <= 0 or length >= len(buffer):
            return None
        return Path(buffer.value)
    except Exception:
        return None


def _windows_powershell_executable() -> str | None:
    """Use the inbox PowerShell binary, never an executable selected from user PATH."""
    root = _windows_directory()
    if root is None:
        return None
    candidate = root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        return str(candidate) if candidate.is_file() else None
    except Exception:
        return None


def _collect_windows_protection_status() -> list[dict]:
    """Query only built-in firewall/Defender status through a fixed PowerShell script."""
    powershell = _windows_powershell_executable()
    if not powershell:
        return [
            {"component": "Windows Defender Firewall", "state": "unknown"},
            {
                "component": "Microsoft Defender Antivirus",
                "state": "unknown",
                "realtime_protection": "unknown",
            },
        ]

    script = r"""
$ErrorActionPreference = 'Stop'
$firewall = @()
$firewallOk = $false
try {
    $firewall = @(Get-NetFirewallProfile -ErrorAction Stop | ForEach-Object {
        $profileEnabled = $null
        if ($null -ne $_.Enabled) { $profileEnabled = [bool]$_.Enabled }
        [PSCustomObject]@{ profile = [string]$_.Name; enabled = $profileEnabled }
    })
    $firewallOk = $true
} catch {}
$antivirus = $null
$antivirusOk = $false
try {
    $status = Get-MpComputerStatus -ErrorAction Stop
    $antivirusEnabled = $null
    $realtimeEnabled = $null
    if ($null -ne $status.AntivirusEnabled) { $antivirusEnabled = [bool]$status.AntivirusEnabled }
    if ($null -ne $status.RealTimeProtectionEnabled) { $realtimeEnabled = [bool]$status.RealTimeProtectionEnabled }
    $antivirus = [PSCustomObject]@{
        enabled = $antivirusEnabled
        realtime = $realtimeEnabled
    }
    $antivirusOk = $true
} catch {}
[PSCustomObject]@{
    firewall_ok = $firewallOk
    firewall = $firewall
    antivirus_ok = $antivirusOk
    antivirus = $antivirus
} | ConvertTo-Json -Compress -Depth 4
"""
    rc, stdout, _stderr = _run_cmd(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
        timeout=15,
    )
    try:
        payload = json.loads(stdout) if rc == 0 else {}
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    results: list[dict] = []
    firewall_rows = payload.get("firewall")
    if payload.get("firewall_ok") is True and isinstance(firewall_rows, list):
        for row in firewall_rows:
            if not isinstance(row, dict):
                continue
            profile = str(row.get("profile") or "")
            if profile not in {"Domain", "Private", "Public"}:
                continue
            results.append({
                "component": f"Windows Defender Firewall / {profile}",
                "state": _security_state_from_bool(row.get("enabled")),
            })
    if not any(row["component"].startswith("Windows Defender Firewall /") for row in results):
        results.append({"component": "Windows Defender Firewall", "state": "unknown"})

    antivirus = payload.get("antivirus")
    if payload.get("antivirus_ok") is True and isinstance(antivirus, dict):
        results.append({
            "component": "Microsoft Defender Antivirus",
            "state": _security_state_from_bool(antivirus.get("enabled")),
            "realtime_protection": _security_state_from_bool(antivirus.get("realtime")),
        })
    else:
        results.append({
            "component": "Microsoft Defender Antivirus",
            "state": "unknown",
            "realtime_protection": "unknown",
        })
    return results


def _trusted_linux_command(name: str) -> str | None:
    """Resolve a known system utility only from standard OS executable directories."""
    found = shutil.which(name)
    if not found:
        return None
    try:
        resolved = Path(found).resolve(strict=True)
    except Exception:
        return None
    roots = (Path("/usr/bin"), Path("/usr/sbin"), Path("/bin"), Path("/sbin"))
    return str(resolved) if any(resolved == root or root in resolved.parents for root in roots) else None


def _collect_linux_protection_status() -> list[dict]:
    """Inspect common firewall controllers without exposing or exporting their rules."""
    results: list[dict] = []

    ufw = _trusted_linux_command("ufw")
    if ufw is None:
        ufw_state = "not_detected"
    else:
        rc, stdout, _stderr = _run_cmd([ufw, "status"], timeout=8)
        first_line = next((line.strip() for line in stdout.splitlines() if line.strip()), "")
        status_value = first_line.split(":", 1)[1].strip().lower() if ":" in first_line else ""
        ufw_state = (
            "enabled" if rc == 0 and status_value == "active"
            else "disabled" if rc == 0 and status_value == "inactive"
            else "unknown"
        )
    results.append({"component": "UFW", "state": ufw_state})

    firewalld = _trusted_linux_command("firewall-cmd")
    if firewalld is None:
        firewalld_state = "not_detected"
    else:
        rc, stdout, _stderr = _run_cmd([firewalld, "--state"], timeout=8)
        state_text = stdout.strip().lower()
        firewalld_state = (
            "enabled" if rc == 0 and state_text == "running"
            else "disabled" if state_text in {"not running", "not running."}
            else "unknown"
        )
    results.append({"component": "firewalld", "state": firewalld_state})
    return results


def collect_protection_status() -> list[dict]:
    """Return bounded status for selected built-in protection controllers only."""
    if os.name == "nt":
        return _collect_windows_protection_status()
    if sys.platform.startswith("linux"):
        return _collect_linux_protection_status()
    raise RuntimeError("Protection status is unsupported on this platform.")


def _normalize_service_state(value: object) -> str:
    state = str(value or "").strip().lower()
    if state in {"running", "active"}:
        return "running"
    if state in {"stopped", "inactive"}:
        return "stopped"
    if state in {"paused"}:
        return "paused"
    if state in {"failed", "maintenance"}:
        return "failed"
    if state in {"startpending", "stoppending", "continuepending", "pausepending",
                  "activating", "deactivating", "reloading"}:
        return "transitioning"
    return "unknown"


def _collect_windows_services(limit: int | None = None) -> list[dict]:
    """Read all service names and coarse states using the inbox Service Control Manager API."""
    powershell = _windows_powershell_executable()
    if not powershell:
        return []
    selected_limit = _optional_inventory_limit(limit)
    script = r"""
$ErrorActionPreference = 'Stop'
$services = @(Get-Service -ErrorAction Stop |
    Sort-Object -Property Name |
    ForEach-Object {
        [PSCustomObject]@{ name = [string]$_.Name; status = [string]$_.Status }
    })
ConvertTo-Json -InputObject $services -Compress -Depth 3
"""
    rc, stdout, _stderr = _run_cmd(
        [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
        timeout=15,
    )
    try:
        payload = json.loads(stdout) if rc == 0 else []
    except Exception:
        payload = []
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return []
    rows: list[dict] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        rows.append({"name": name, "status": _normalize_service_state(row.get("status"))})
    return rows if selected_limit is None else rows[:selected_limit]


def _collect_linux_services(limit: int | None = None) -> list[dict]:
    """List all loaded systemd service units, omitting descriptions and other columns."""
    systemctl = _trusted_linux_command("systemctl")
    if systemctl is None:
        return []
    selected_limit = _optional_inventory_limit(limit)
    rc, stdout, _stderr = _run_cmd(
        [systemctl, "list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain"],
        timeout=12,
    )
    if rc != 0:
        return []
    rows: list[dict] = []
    for line in stdout.splitlines():
        fields = line.strip().lstrip("●* ").split()
        if len(fields) < 3:
            continue
        unit = fields[0]
        if not unit.endswith(".service"):
            continue
        rows.append({"name": unit, "status": _normalize_service_state(fields[2])})
    rows.sort(key=lambda row: row["name"].casefold())
    return rows if selected_limit is None else rows[:selected_limit]


def collect_services(limit: int | None = None) -> list[dict]:
    """Return all available service names and coarse runtime states by default."""
    if os.name == "nt":
        return _collect_windows_services(limit)
    if sys.platform.startswith("linux"):
        return _collect_linux_services(limit)
    raise RuntimeError("Service inventory is unsupported on this platform.")


def create_windows_restore_point(description: str = "Noah OS checkpoint") -> dict:
    """Создать точку восстановления системы Windows (требует прав Администратора)."""
    if os.name != "nt":
        return {"ok": False, "error": "Точки восстановления Windows доступны только на Windows."}
    try:
        from scripts.install_service import is_admin
        if not is_admin():
            return {
                "ok": False,
                "requires_admin": True,
                "error": "Для создания точки восстановления Windows требуются права Администратора (UAC).",
            }
    except Exception:
        pass
    safe_desc = re.sub(r"[^a-zA-Zа-яА-ЯёЁ0-9 ._\-]", "", str(description or "Noah OS checkpoint"))[:80]
    rc, out, err = _run_cmd([
        "powershell",
        "-NoProfile",
        "-Command",
        f"Checkpoint-Computer -Description '{safe_desc}' -RestorePointType 'MODIFY_SETTINGS'",
    ], timeout=60)
    if rc == 0:
        return {"ok": True, "description": safe_desc}
    return {"ok": False, "error": (err or out or "Checkpoint-Computer failed").strip()}


# ------------------------------------------------------------------ действия Ноя

def os_personalize(
    action: str = "status",
    theme: str = "",
    path: str = "",
    color_hex: str = "",
    autohide: bool | None = None,
    alignment: str = "",
) -> str:
    """Персонализация ОС с обязательным автобэкапом перед изменением."""
    act = str(action or "status").strip().lower()
    if act == "status":
        st = read_os_state()
        return (
            f"Персонализация ОС ({st['platform']}):\n"
            f"• Тема: {st.get('theme') or 'неизвестно'}\n"
            f"• Обои: {st.get('wallpaper') or 'не заданы'}\n"
            f"• Акцент: {st.get('accent') or 'по умолчанию'}\n"
            f"• Панель задач: выравнивание={st.get('taskbar_alignment') or 'по умолчанию'}, "
            f"автоскрытие={st.get('taskbar_autohide')}"
        )

    bak = create_os_backup(tag=f"before_{act}")
    if act in ("set_theme", "theme"):
        res = _apply_theme_os(theme)
    elif act in ("set_wallpaper", "wallpaper"):
        res = _apply_wallpaper_os(path)
    elif act in ("set_accent", "accent"):
        res = _apply_accent_os(color_hex)
    elif act in ("set_taskbar", "taskbar"):
        res = _apply_taskbar_os(autohide=autohide, alignment=alignment)
    else:
        return "Неизвестное action для os_personalize. Используйте: status, set_theme, set_wallpaper, set_accent, set_taskbar."

    if not res.get("ok"):
        return f"Не удалось применить ({act}): {res.get('error', 'ошибка')}. Бэкап сохранён: {bak['name']}."
    return f"Применено ({act}). Автобэкап прежних настроек ОС сохранён: {bak['name']}."


def os_backup(action: str = "list", name: str = "latest", tag: str = "", description: str = "") -> str:
    """Бэкапы и откат настроек ОС/реестра + снимок программ."""
    act = str(action or "list").strip().lower()
    if act == "list":
        items = list_os_backups()
        if not items:
            return f"Бэкапов ОС пока нет (каталог: {os_backups_dir()})."
        lines = [f"Бэкапов настроек ОС: {len(items)} ({os_backups_dir()}):"]
        for i, it in enumerate(items[:15], 1):
            lines.append(f"  {i}. {it['name']} · {it.get('created_at', '')} · tag={it.get('tag', '')}")
        return "\n".join(lines)
    if act == "create":
        res = create_os_backup(tag=tag or "manual")
        return f"Бэкап ОС создан: {res['name']} (reg-файлов: {len(res['reg_files'])})."
    if act in ("restore", "rollback"):
        res = restore_os_backup(name=name or "latest")
        if not res.get("ok"):
            return f"Откат ОС не выполнен: {res.get('error')}"
        return (
            f"Настройки ОС откачены к «{res['name']}». "
            f"Импортировано веток реестра: {res['reg_imported']}; параметры: {', '.join(res['applied']) or 'восстановлены'}."
        )
    if act in ("snapshot_apps", "apps"):
        apps = collect_installed_apps()
        snap_p = os_backups_dir() / f"apps_snapshot_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        snap_p.write_text(json.dumps(apps, ensure_ascii=False, indent=2), encoding="utf-8")
        return f"Снимок установленных программ сохранён: {snap_p.name} (программ: {len(apps)})."
    if act == "restore_point":
        res = create_windows_restore_point(description=description or "Noah OS checkpoint")
        if not res.get("ok"):
            return f"Точка восстановления не создана: {res.get('error')}"
        return f"Создана точка восстановления Windows: «{res['description']}»."
    return "Неизвестное action для os_backup. Используйте: list, create, restore, snapshot_apps, restore_point."


register(Action(
    name="os_personalize",
    description="Персонализация ОС (тема dark/light, обои, акцент #RRGGBB, панель задач) "
                "с автоматическим бэкапом прежних настроек перед изменением.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "set_theme", "set_wallpaper", "set_accent", "set_taskbar"]},
            "theme": {"type": "string", "enum": ["dark", "light", ""]},
            "path": {"type": "string", "description": "Путь к картинке для обоев"},
            "color_hex": {"type": "string", "description": "Акцентный цвет в формате #RRGGBB"},
            "autohide": {"type": "boolean", "description": "Автоскрытие панели задач"},
            "alignment": {"type": "string", "enum": ["left", "center", ""]},
        },
        "required": ["action"],
    },
    risk=lambda args: "safe" if str((args or {}).get("action") or "status").strip().lower() == "status" else "confirm",
    func=os_personalize,
))

register(Action(
    name="os_backup",
    description="Бэкапы и 1-клик откат настроек ОС и реестра, снимок ПО и точка восстановления Windows.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "create", "restore", "snapshot_apps", "restore_point"]},
            "name": {"type": "string", "description": "Имя снимка бэкапа ОС или 'latest'"},
            "tag": {"type": "string", "description": "Метка для нового снимка"},
            "description": {"type": "string", "description": "Описание точки восстановления Windows"},
        },
        "required": ["action"],
    },
    risk=lambda args: "safe" if str((args or {}).get("action") or "list").strip().lower() in ("list", "snapshot_apps") else "confirm",
    func=os_backup,
))
