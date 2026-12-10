"""Safety tests for the opt-in live Studio engine diagnostic."""
from __future__ import annotations

import json

from scripts import diagnose_studio_engines as diag


def test_diagnostic_contacts_only_plain_loopback_http():
    local, note = diag._local_endpoint("comfyui", "http://localhost:8188/api")
    assert local == "http://localhost:8188/api"
    assert note == "loopback:8188"

    for endpoint in (
        "https://example.com:8188",
        "http://192.168.1.10:8188",
        "http://user:pass@127.0.0.1:8188",
        "not a url",
    ):
        target, reason = diag._local_endpoint("comfyui", endpoint)
        assert target is None
        assert "not contacted" in reason or "invalid" in reason


def test_diagnostic_path_override_finds_existing_engine(tmp_path, monkeypatch):
    engine = tmp_path / "ComfyUI"
    engine.mkdir()
    (engine / "main.py").write_text("# test fixture\n", encoding="utf-8")
    monkeypatch.setenv("NOAH_STUDIO_COMFYUI_DIR", str(engine))

    assert diag._find_engine("comfyui") == engine.resolve()


def test_diagnostic_accepts_explicit_json_engine_path(tmp_path, monkeypatch):
    engine = tmp_path / "ComfyUI"
    engine.mkdir()
    (engine / "main.py").write_text("# fixture\n", encoding="utf-8")
    monkeypatch.setenv("STUDIO_ENGINE_PATHS", json.dumps({"comfyui": str(engine)}))

    assert diag._find_engine("comfyui") == engine.resolve()


def test_diagnostic_searches_the_users_preserved_data_dir(tmp_path, monkeypatch):
    engine = tmp_path / "studio" / "engines" / "ComfyUI"
    engine.mkdir(parents=True)
    (engine / "main.py").write_text("# fixture\n", encoding="utf-8")
    monkeypatch.setenv("NOAH_DIAG_USER_DATA_DIR", str(tmp_path))

    assert diag._find_engine("comfyui") == engine.resolve()


def test_diagnostic_uses_runner_python_only_as_last_resort(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    runner_python = tmp_path / "ci-python.exe"
    runner_python.write_bytes(b"python fixture")
    engine_path = tmp_path / "MoneyPrinterTurbo"
    engine_path.mkdir()
    monkeypatch.setenv("NOAH_PY", str(runner_python))
    monkeypatch.delenv("NOAH_ENGINE_PYTHON", raising=False)

    with diag._diagnostic_engine_python(
        engine_path, SimpleNamespace(_engine_python=lambda _path: "")
    ):
        assert os.environ["NOAH_ENGINE_PYTHON"] == str(runner_python)
        with diag._clean_engine_environment():
            assert os.environ["NOAH_ENGINE_PYTHON"] == str(runner_python)
            assert "NOAH_PY" not in os.environ
    assert "NOAH_ENGINE_PYTHON" not in os.environ


def test_diagnostic_does_not_override_engine_virtual_environment(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    runner_python = tmp_path / "ci-python.exe"
    runner_python.write_bytes(b"python fixture")
    engine_path = tmp_path / "MoneyPrinterTurbo"
    engine_path.mkdir()
    monkeypatch.setenv("NOAH_PY", str(runner_python))
    monkeypatch.delenv("NOAH_ENGINE_PYTHON", raising=False)

    with diag._diagnostic_engine_python(
        engine_path, SimpleNamespace(_engine_python=lambda _path: "engine-venv-python")
    ):
        assert "NOAH_ENGINE_PYTHON" not in os.environ


def test_diagnostic_config_snapshot_restores_original_or_removes_temporary_file(tmp_path):
    config = tmp_path / "config.toml"
    config.write_bytes(b"[app]\nlisten_port = 8080\n")
    before = diag._snapshot_file(config)
    assert before is not None and before[0] is True
    config.write_bytes(b"temporary test config")
    diag._restore_file(config, before)
    assert config.read_bytes() == b"[app]\nlisten_port = 8080\n"

    missing = tmp_path / "created-during-test.toml"
    absent = diag._snapshot_file(missing)
    assert absent == (False, b"", None)
    missing.write_text("temporary", encoding="utf-8")
    diag._restore_file(missing, absent)
    assert not missing.exists()


def test_diagnostic_redacts_profile_paths_and_inline_credentials():
    text = r"C:\Users\Alice\ComfyUI\main.py: api_key=super-secret-token"
    redacted = diag._redact_text(text)
    assert "Alice" not in redacted
    assert "super-secret-token" not in redacted
    assert "%USERPROFILE%" in redacted
    assert "<redacted>" in redacted


def test_engine_diagnostic_never_probes_the_other_nonlocal_endpoint(tmp_path):
    from types import SimpleNamespace

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    observed = []
    fake = SimpleNamespace(_STUDIO_PROCS={}, _engines_dir=lambda: str(log_dir))

    def start(*, engine, command, auto_unload_llm):
        observed.append(dict(fake._cfg()))
        return {"ok": True, "api_ready": True, "message": "local API ready"}

    def discover():
        observed.append(dict(fake._cfg()))
        return {"comfyui": {"api_ready": True, "running": True}}

    fake.studio_engine_control = start
    fake.discover_studio_engines = discover
    fake._comfy_list_checkpoints = lambda _cfg: (True, [])
    fake._ensure_moneyprinter_port = lambda *_args: None
    settings = {
        "comfy": "http://127.0.0.1:8188",
        "moneyprinter": "https://remote.example:8085",
        "model": "",
        "video_model": "",
        "timeout": 5,
        "mp_custom": True,
    }

    result = diag._engine_run("comfyui", None, settings, fake)
    assert result["api_ready"] is True
    assert observed and all(item["moneyprinter"] == "http://127.0.0.1:1" for item in observed)
