from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_gui_bat_prefers_packaged_executable_and_logs_exit_code():
    raw = (ROOT / "Noah_GUI.bat").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert all(byte < 128 for byte in raw)
    source = raw.decode("ascii")
    assert 'if exist "%~dp0dist\\Noah\\Noah.exe"' in source
    assert 'if exist "%~dp0Noah.exe"' in source
    assert 'if defined NOAH_EXE goto run_exe' in source
    assert source.index('if defined NOAH_EXE goto run_exe') < source.index(":pick_tk")
    assert '"%NOAH_EXE%"' in source
    assert "Noah.exe exit code" in source
