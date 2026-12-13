"""Tests for full-by-default, read-only service inventory adapters."""
from __future__ import annotations

import json


def test_windows_service_query_returns_only_names_and_coarse_states(monkeypatch):
    from noah.actions import system_os

    commands = []
    payload = [
        {"name": "AlphaSvc", "status": "Running", "path": "C:/private/alpha.exe"},
        {"name": "BetaSvc", "status": "Stopped", "command_line": "secret command"},
        {"name": "GammaSvc", "status": "StartPending"},
        {"name": "DeltaSvc", "status": "Paused"},
    ]
    monkeypatch.setattr(system_os, "_windows_powershell_executable", lambda: "powershell.exe")

    def fake_run(argv, *, timeout=10):
        commands.append((list(argv), timeout))
        return 0, json.dumps(payload), "ignored stderr"

    monkeypatch.setattr(system_os, "_run_cmd", fake_run)

    result = system_os._collect_windows_services(limit=2)

    assert result == [
        {"name": "AlphaSvc", "status": "running"},
        {"name": "BetaSvc", "status": "stopped"},
    ]
    assert len(commands) == 1
    argv, timeout = commands[0]
    assert argv[:4] == ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive"]
    assert argv[4] == "-Command"
    assert "Get-Service" in argv[5]
    assert "Select-Object -First" not in argv[5]
    assert "Win32_Service" not in argv[5]
    assert timeout == 15


def test_windows_service_query_returns_all_rows_without_field_truncation(monkeypatch):
    from noah.actions import system_os

    long_name = "Service" + "x" * 190
    payload = [
        {"name": long_name, "status": "Running"},
        *[
            {"name": f"Service{index}", "status": "Stopped"}
            for index in range(1, 140)
        ],
    ]
    commands = []
    monkeypatch.setattr(system_os, "_windows_powershell_executable", lambda: "powershell.exe")
    monkeypatch.setattr(
        system_os,
        "_run_cmd",
        lambda argv, *, timeout=10: commands.append((list(argv), timeout)) or (0, json.dumps(payload), ""),
    )

    result = system_os._collect_windows_services()

    assert len(result) == 140
    assert result[0] == {"name": long_name, "status": "running"}
    assert "Select-Object -First" not in commands[0][0][5]


def test_windows_service_query_handles_single_object_and_unknown_state(monkeypatch):
    from noah.actions import system_os

    monkeypatch.setattr(system_os, "_windows_powershell_executable", lambda: "powershell.exe")
    monkeypatch.setattr(
        system_os,
        "_run_cmd",
        lambda *_args, **_kwargs: (0, json.dumps({"name": "SingleSvc", "status": "unexpected"}), ""),
    )

    assert system_os._collect_windows_services(limit=4) == [
        {"name": "SingleSvc", "status": "unknown"},
    ]


def test_linux_service_query_parses_only_allowlisted_columns(monkeypatch):
    from noah.actions import system_os

    commands = []
    output = (
        "alpha.service loaded active running Alpha service description\n"
        "beta.service loaded inactive dead Beta private description\n"
        "gamma.service loaded failed failed Gamma description\n"
        "var-lib.mount loaded active mounted Not a service unit\n"
    )
    monkeypatch.setattr(
        system_os,
        "_trusted_linux_command",
        lambda name: "/usr/bin/systemctl" if name == "systemctl" else None,
    )

    def fake_run(argv, *, timeout=10):
        commands.append((list(argv), timeout))
        return 0, output, "ignored stderr"

    monkeypatch.setattr(system_os, "_run_cmd", fake_run)

    result = system_os._collect_linux_services(limit=3)

    assert result == [
        {"name": "alpha.service", "status": "running"},
        {"name": "beta.service", "status": "stopped"},
        {"name": "gamma.service", "status": "failed"},
    ]
    assert commands == [(
        ["/usr/bin/systemctl", "list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain"],
        12,
    )]
    assert "description" not in json.dumps(result)
    assert "private" not in json.dumps(result)


def test_linux_service_query_returns_all_rows_and_full_unit_names(monkeypatch):
    from noah.actions import system_os

    long_unit = "x" * 190 + ".service"
    output = "".join(
        f"{unit} loaded active running description\n"
        for unit in [long_unit, *[f"service-{index}.service" for index in range(1, 140)]]
    )
    monkeypatch.setattr(
        system_os,
        "_trusted_linux_command",
        lambda name: "/usr/bin/systemctl" if name == "systemctl" else None,
    )
    monkeypatch.setattr(system_os, "_run_cmd", lambda *_args, **_kwargs: (0, output, ""))

    result = system_os._collect_linux_services()

    assert len(result) == 140
    assert any(row["name"] == long_unit for row in result)
    assert all(row["status"] == "running" for row in result)


def test_linux_service_query_fails_closed_when_command_errors(monkeypatch):
    from noah.actions import system_os

    monkeypatch.setattr(
        system_os,
        "_trusted_linux_command",
        lambda _name: "/usr/bin/systemctl",
    )
    monkeypatch.setattr(
        system_os,
        "_run_cmd",
        lambda *_args, **_kwargs: (1, "private path and service data", "secret error"),
    )

    assert system_os._collect_linux_services(limit=10) == []
