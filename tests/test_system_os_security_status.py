"""Tests for fixed read-only platform queries used by OS protection inventory."""
from __future__ import annotations

import json


def test_windows_powershell_resolves_inbox_binary_without_searching_path(monkeypatch, tmp_path):
    from noah.actions import system_os

    executable = tmp_path / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"test stub")
    monkeypatch.setattr(system_os, "_windows_directory", lambda: tmp_path)
    monkeypatch.setattr(
        system_os.shutil,
        "which",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("PATH lookup is forbidden")),
    )

    assert system_os._windows_powershell_executable() == str(executable)


def test_windows_protection_query_returns_only_known_boolean_status(monkeypatch):
    from noah.actions import system_os

    commands = []
    payload = {
        "firewall_ok": True,
        "firewall": [
            {"profile": "Domain", "enabled": True},
            {"profile": "Public", "enabled": False},
            {"profile": "Private", "enabled": "not-a-bool"},
            {"profile": "C:\\Users\\private", "enabled": True},
        ],
        "antivirus_ok": True,
        "antivirus": {
            "enabled": True,
            "realtime": False,
            "signature_version": "must not be returned",
        },
    }
    monkeypatch.setattr(system_os, "_windows_powershell_executable", lambda: "powershell.exe")

    def fake_run(argv, *, timeout=10):
        commands.append((list(argv), timeout))
        return 0, json.dumps(payload), "ignored stderr"

    monkeypatch.setattr(system_os, "_run_cmd", fake_run)

    result = system_os._collect_windows_protection_status()

    assert result == [
        {"component": "Windows Defender Firewall / Domain", "state": "enabled"},
        {"component": "Windows Defender Firewall / Public", "state": "disabled"},
        {"component": "Windows Defender Firewall / Private", "state": "unknown"},
        {
            "component": "Microsoft Defender Antivirus",
            "state": "enabled",
            "realtime_protection": "disabled",
        },
    ]
    assert len(commands) == 1
    argv, timeout = commands[0]
    assert argv[:4] == ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive"]
    assert argv[4] == "-Command"
    assert "Get-NetFirewallProfile" in argv[5]
    assert "Get-MpComputerStatus" in argv[5]
    assert timeout == 15


def test_windows_protection_query_fails_to_unknown_without_leaking_command_output(monkeypatch):
    from noah.actions import system_os

    monkeypatch.setattr(system_os, "_windows_powershell_executable", lambda: "powershell.exe")
    monkeypatch.setattr(
        system_os,
        "_run_cmd",
        lambda *_args, **_kwargs: (1, "private path and command output", "secret error"),
    )

    result = system_os._collect_windows_protection_status()

    assert result == [
        {"component": "Windows Defender Firewall", "state": "unknown"},
        {
            "component": "Microsoft Defender Antivirus",
            "state": "unknown",
            "realtime_protection": "unknown",
        },
    ]
    assert "private" not in json.dumps(result)
    assert "secret" not in json.dumps(result)


def test_linux_command_resolution_rejects_user_path_binaries(monkeypatch, tmp_path):
    from noah.actions import system_os

    fake_binary = tmp_path / "ufw"
    fake_binary.write_bytes(b"not an executable")
    monkeypatch.setattr(system_os.shutil, "which", lambda _name: str(fake_binary))

    assert system_os._trusted_linux_command("ufw") is None


def test_linux_protection_query_only_checks_ufw_and_firewalld_state(monkeypatch):
    from noah.actions import system_os

    commands = []
    monkeypatch.setattr(
        system_os,
        "_trusted_linux_command",
        lambda name: {"ufw": "/usr/sbin/ufw", "firewall-cmd": "/usr/bin/firewall-cmd"}.get(name),
    )

    def fake_run(argv, *, timeout=10):
        commands.append((list(argv), timeout))
        if argv[-1] == "status":
            return 0, "Status: active\nDefault: deny (incoming)\n", ""
        return 1, "not running", ""

    monkeypatch.setattr(system_os, "_run_cmd", fake_run)

    result = system_os._collect_linux_protection_status()

    assert result == [
        {"component": "UFW", "state": "enabled"},
        {"component": "firewalld", "state": "disabled"},
    ]
    assert commands == [
        (["/usr/sbin/ufw", "status"], 8),
        (["/usr/bin/firewall-cmd", "--state"], 8),
    ]


def test_linux_protection_query_marks_unavailable_controllers_as_not_detected(monkeypatch):
    from noah.actions import system_os

    monkeypatch.setattr(system_os, "_trusted_linux_command", lambda _name: None)
    monkeypatch.setattr(
        system_os,
        "_run_cmd",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("no command should run")),
    )

    result = system_os._collect_linux_protection_status()

    assert result == [
        {"component": "UFW", "state": "not_detected"},
        {"component": "firewalld", "state": "not_detected"},
    ]
