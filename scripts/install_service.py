#!/usr/bin/env python3
"""Установка службы Надзирателя и настройка прав ROOT (Этап 2 п. 2.1).

Поддерживает:
  - Проверку привилегий (`is_admin()`): Администратор на Windows / root на Linux.
  - Запрос разового подъёма прав (`request_uac_elevation()`): UAC `runas` на Windows,
    `pkexec` / `sudo` на Linux.
  - Windows: регистрацию задачи Планировщика (`NoahSupervisor`, `SYSTEM` /
    `HIGHEST`) и жёсткие NTFS ACL через `icacls` (защита правил и БД стража от
    перезаписи обычным пользователем/процессом).
  - Linux: systemd unit (`noah-supervisor.service`) с изоляцией прав.
  - Режим `--dry-run`, `--status`, `--install`, `--uninstall`.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TASK_NAME = "NoahSupervisor"
SERVICE_NAME = "noah-supervisor"
SYSTEMD_UNIT_PATH = Path("/etc/systemd/system/noah-supervisor.service")


def is_admin() -> bool:
    """True, если процесс запущен с правами Администратора (Windows) или root (POSIX)."""
    if os.name == "nt":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def build_elevation_args(argv: list[str] | None = None) -> list[str]:
    """Сформировать аргументы перезапуска текущего скрипта с повышенными правами."""
    script = str(Path(__file__).resolve())
    args = list(argv if argv is not None else sys.argv[1:])
    return [script, *args]


def request_uac_elevation(argv: list[str] | None = None) -> dict:
    """Запросить однократное повышение прав (UAC на Windows, pkexec/sudo на POSIX)."""
    if is_admin():
        return {"ok": True, "already_admin": True}
    args = build_elevation_args(argv)
    if os.name == "nt":
        params = subprocess.list2cmdline(args)
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(ROOT), 1)
            ok = int(rc) > 32
            return {"ok": ok, "code": int(rc), "method": "uac_runas"}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}", "method": "uac_runas"}

    helper = shutil.which("pkexec") or shutil.which("sudo")
    if not helper:
        return {"ok": False, "error": "не найден pkexec или sudo для повышения прав"}
    cmd = [helper, sys.executable, *args]
    return {"ok": False, "requires_tty_or_gui": True, "command": cmd, "method": Path(helper).name}


def build_windows_schtasks_commands(
    python_exe: str | Path,
    repo_dir: str | Path,
    data_dir: str | Path,
    *,
    strict: bool = True,
) -> dict:
    """Команды Планировщика Windows для службы неприкосновенного Надзирателя."""
    py = str(python_exe)
    dd = str(data_dir)
    strict_flag = " --strict" if strict else ""
    tr = f'"{py}" -m noah.supervisor_worker --data-dir "{dd}"{strict_flag}'
    create_cmd = [
        "schtasks",
        "/Create",
        "/TN",
        TASK_NAME,
        "/TR",
        tr,
        "/SC",
        "ONSTART",
        "/RU",
        "SYSTEM",
        "/RL",
        "HIGHEST",
        "/F",
    ]
    delete_cmd = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
    query_cmd = ["schtasks", "/Query", "/TN", TASK_NAME]
    return {
        "task_name": TASK_NAME,
        "command_line": tr,
        "working_dir": str(repo_dir),
        "create_cmd": create_cmd,
        "delete_cmd": delete_cmd,
        "query_cmd": query_cmd,
    }


def build_windows_task_xml(
    python_exe: str | Path,
    repo_dir: str | Path,
    data_dir: str | Path,
    *,
    strict: bool = True,
) -> str:
    """XML-манифест задачи Планировщика Windows (SYSTEM + HighestAvailable)."""
    py = _xml_escape(str(python_exe))
    wd = _xml_escape(str(repo_dir))
    dd = _xml_escape(str(data_dir))
    args = f'-m noah.supervisor_worker --data-dir "{dd}"' + (" --strict" if strict else "")
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.3">\n'
        "  <RegistrationInfo>\n"
        f"    <Description>Noah Immutable Supervisor Service ({TASK_NAME})</Description>\n"
        "  </RegistrationInfo>\n"
        "  <Triggers>\n"
        "    <BootTrigger><Enabled>true</Enabled></BootTrigger>\n"
        "  </Triggers>\n"
        "  <Principals>\n"
        '    <Principal id="Author">\n'
        "      <UserId>S-1-5-18</UserId>\n"
        "      <RunLevel>HighestAvailable</RunLevel>\n"
        "    </Principal>\n"
        "  </Principals>\n"
        "  <Settings>\n"
        "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
        "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
        "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
        "    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>\n"
        "  </Settings>\n"
        "  <Actions Context=\"Author\">\n"
        "    <Exec>\n"
        f"      <Command>{py}</Command>\n"
        f"      <Arguments>{_xml_escape(args)}</Arguments>\n"
        f"      <WorkingDirectory>{wd}</WorkingDirectory>\n"
        "    </Exec>\n"
        "  </Actions>\n"
        "</Task>\n"
    )


def build_windows_acl_commands(data_dir: str | Path, repo_dir: str | Path | None = None) -> list[list[str]]:
    """NTFS ACL (icacls): защита файлов Надзирателя от изменения непривилегированным процессом."""
    dd = Path(data_dir)
    rd = Path(repo_dir) if repo_dir else ROOT
    protected_targets = [
        rd / "noah" / "supervisor.py",
        rd / "noah" / "supervisor_worker.py",
        dd / "supervisor.db",
        dd / "supervisor_ipc.json",
    ]
    cmds: list[list[str]] = []
    for tgt in protected_targets:
        user_perm = "*S-1-5-11:(R)" if tgt.name == "supervisor_ipc.json" else "*S-1-5-11:(RX)"
        cmds.append([
            "icacls",
            str(tgt),
            "/inheritance:r",
            "/grant:r",
            "*S-1-5-18:(F)",       # NT AUTHORITY\SYSTEM
            "*S-1-5-32-544:(F)",   # BUILTIN\Administrators
            user_perm,             # Пользователю/Ною запрещена перезапись и удаление
        ])
    return cmds


def build_systemd_unit(
    python_exe: str | Path,
    repo_dir: str | Path,
    data_dir: str | Path,
    *,
    strict: bool = True,
) -> str:
    """Сформировать systemd unit для изолированного Надзирателя на Linux."""
    py = str(python_exe)
    rd = str(repo_dir)
    dd = str(data_dir)
    strict_flag = " --strict" if strict else ""
    return (
        "[Unit]\n"
        "Description=Noah Immutable Security Supervisor\n"
        "After=network.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={rd}\n"
        f"ExecStart={py} -m noah.supervisor_worker --data-dir \"{dd}\"{strict_flag}\n"
        "Restart=always\n"
        "RestartSec=5\n"
        "ProtectHome=read-only\n"
        f"ReadWritePaths={dd}\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def service_status(data_dir: str | Path | None = None) -> dict:
    """Проверить права ROOT и состояние службы/изолированного процесса Надзирателя."""
    from noah.paths import app_data_dir
    from noah.supervisor_worker import SupervisorIpcClient

    dd = Path(data_dir) if data_dir else app_data_dir()
    client = SupervisorIpcClient.from_data_dir(dd)
    ipc_alive = False
    if client is not None:
        try:
            ipc_alive = bool(client.ping().get("ok"))
        except Exception:
            ipc_alive = False

    registered = False
    if os.name == "nt":
        try:
            res = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True, timeout=5)
            registered = res.returncode == 0
        except Exception:
            registered = False
    else:
        registered = SYSTEMD_UNIT_PATH.is_file()

    return {
        "platform": sys.platform,
        "is_admin": is_admin(),
        "service_name": TASK_NAME if os.name == "nt" else SERVICE_NAME,
        "service_registered": registered,
        "ipc_alive": ipc_alive,
        "data_dir": str(dd),
    }


def install_service(
    data_dir: str | Path | None = None,
    *,
    dry_run: bool = False,
    strict: bool = True,
) -> dict:
    """Установить службу Надзирателя (Windows Task Scheduler + ACL / Linux systemd)."""
    from noah.paths import app_data_dir

    dd = Path(data_dir) if data_dir else app_data_dir()
    dd.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    if os.name == "nt":
        sched = build_windows_schtasks_commands(py, ROOT, dd, strict=strict)
        acl_cmds = build_windows_acl_commands(dd, ROOT)
        if dry_run:
            return {"ok": True, "dry_run": True, "platform": "windows", **sched, "acl_cmds": acl_cmds}
        if not is_admin():
            return {"ok": False, "requires_admin": True, "error": "Требуются права Администратора (UAC)"}
        res = subprocess.run(sched["create_cmd"], capture_output=True, text=True, timeout=20)
        if res.returncode != 0:
            return {"ok": False, "error": (res.stderr or res.stdout or "schtasks failed").strip()}
        acl_applied = 0
        for cmd in acl_cmds:
            target = Path(cmd[1])
            if target.exists():
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
                if r.returncode == 0:
                    acl_applied += 1
        return {"ok": True, "platform": "windows", "task_name": TASK_NAME, "acl_applied": acl_applied}

    unit = build_systemd_unit(py, ROOT, dd, strict=strict)
    if dry_run:
        return {"ok": True, "dry_run": True, "platform": "linux", "unit_path": str(SYSTEMD_UNIT_PATH), "unit": unit}
    if not is_admin():
        return {"ok": False, "requires_admin": True, "error": "Требуются права root (sudo / pkexec)"}
    SYSTEMD_UNIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SYSTEMD_UNIT_PATH.write_text(unit, encoding="utf-8")
    subprocess.run(["systemctl", "daemon-reload"], capture_output=True, timeout=15)
    subprocess.run(["systemctl", "enable", "--now", SERVICE_NAME], capture_output=True, timeout=20)
    return {"ok": True, "platform": "linux", "unit_path": str(SYSTEMD_UNIT_PATH)}


def uninstall_service(*, dry_run: bool = False) -> dict:
    """Удалить системную службу Надзирателя."""
    if os.name == "nt":
        cmd = ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]
        if dry_run:
            return {"ok": True, "dry_run": True, "cmd": cmd}
        if not is_admin():
            return {"ok": False, "requires_admin": True, "error": "Требуются права Администратора"}
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return {"ok": res.returncode == 0, "output": (res.stdout or res.stderr).strip()}

    if dry_run:
        return {"ok": True, "dry_run": True, "unit_path": str(SYSTEMD_UNIT_PATH)}
    if not is_admin():
        return {"ok": False, "requires_admin": True, "error": "Требуются права root"}
    subprocess.run(["systemctl", "disable", "--now", SERVICE_NAME], capture_output=True, timeout=15)
    if SYSTEMD_UNIT_PATH.is_file():
        SYSTEMD_UNIT_PATH.unlink()
    subprocess.run(["systemctl", "daemon-reload"], capture_output=True, timeout=15)
    return {"ok": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Служба неприкосновенного Надзирателя (ROOT/UAC)")
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-strict", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true")
    group.add_argument("--install", action="store_true")
    group.add_argument("--uninstall", action="store_true")
    group.add_argument("--elevate", action="store_true")
    args = parser.parse_args(argv)

    if args.elevate:
        import json
        print(json.dumps(request_uac_elevation(["--install"]), ensure_ascii=False, indent=2))
        return 0
    if args.install:
        import json
        res = install_service(args.data_dir or None, dry_run=args.dry_run, strict=not args.no_strict)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.uninstall:
        import json
        res = uninstall_service(dry_run=args.dry_run)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    import json
    print(json.dumps(service_status(args.data_dir or None), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
