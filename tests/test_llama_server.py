"""Тесты noah/llama_server.py (пункт 1: llama.cpp сервер внутри программы)."""
from __future__ import annotations

import socket
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.llama_server as ls


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def stub_server(tmp_path, monkeypatch):
    """Фейковый llama-server: слушает порт и принимает тестовые подключения."""
    script = tmp_path / "fake_llama_server.py"
    script.write_text(textwrap.dedent('''
        #!/usr/bin/env python3
        import socket, sys
        port = int(sys.argv[sys.argv.index("--port") + 1])
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        s.listen(16)
        s.settimeout(0.5)
        while True:
            try:
                conn, _ = s.accept()
                conn.close()
            except TimeoutError:
                pass
            except OSError:
                break
    ''').lstrip(), encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("NOAH_LLAMA_SERVER", str(script))
    return script


def test_find_binary_env_override(stub_server, monkeypatch):
    """Явное переопределение NOAH_LLAMA_SERVER находит binary."""
    b = ls.find_server_binary()
    assert b is not None and b.exists()


def test_find_binary_none(monkeypatch):
    """Нет binary везде — честно None (не падает)."""
    monkeypatch.delenv("NOAH_LLAMA_SERVER", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    # проверим пути project/bundled — установим для теста пустые
    monkeypatch.setattr(ls, "_server_exe_name", lambda: "no-such-binary")
    assert ls.find_server_binary() is None


def test_is_up_and_health_down():
    port = _free_port()
    assert ls.is_up(port=port, timeout=0.3) is False
    h = ls.health(port=port)
    assert h["running"] is False


def test_start_and_stop(stub_server):
    """Запуск stub-сервера, здоровье, остановка."""
    port = _free_port()
    proc = ls.start(Path(__file__).resolve().parent.parent / "VERSION.txt",
                    port=port, ctx=4096)
    try:
        assert ls.is_up(port=port), "сервер должен подняться"
        assert proc.poll() is None
    finally:
        ls.stop()
    time.sleep(0.2)
    assert ls.is_up(port=port, timeout=0.3) is False


def test_start_no_binary(monkeypatch):
    """Нет binary — RuntimeError с честным сообщением."""
    monkeypatch.delenv("NOAH_LLAMA_SERVER", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(ls, "_server_exe_name", lambda: "no-such-binary")
    with pytest.raises(RuntimeError, match="llama-server binary не найден"):
        ls.start(Path("whatever.gguf"))


def test_start_missing_model(stub_server):
    port = _free_port()
    with pytest.raises(RuntimeError, match="модель не найдена"):
        ls.start(Path("/nonexistent/model.gguf"), port=port)


def test_ensure_for_config_disabled(monkeypatch):
    """Локальные мозги выключены — nothing started."""
    monkeypatch.setattr("noah.config.load", lambda: {
        "brains": {"local": {"enabled": False, "provider": "llamacpp"}},
    })
    out = ls.ensure_for_config()
    assert out["started"] is False
    assert "не включены" in out["reason"]


def test_ensure_for_config_no_model(monkeypatch):
    monkeypatch.setattr("noah.config.load", lambda: {
        "brains": {"local": {"enabled": True, "provider": "llamacpp",
                             "model": "", "port": 8080, "num_ctx": 4096}},
    })
    monkeypatch.setattr("noah.modelstore.model_path_for_selected", lambda: None)
    monkeypatch.setattr("noah.brains.local_catalog.find_running_llama_endpoint", lambda *_: None)
    out = ls.ensure_for_config()
    assert out["started"] is False
    assert "не установлена" in out["reason"]


def test_spawn_uses_no_webui_only_when_supported(monkeypatch):
    """_spawn не передаёт несуществующий --no-web-ui, а использует --no-webui из --help."""
    cmds: list[list[str]] = []
    monkeypatch.setattr(ls, "find_server_binary", lambda flavor="auto": Path("/tmp/llama-server"))
    monkeypatch.setattr(ls.subprocess, "Popen", lambda cmd, **kw: cmds.append(cmd) or object())

    monkeypatch.setattr(ls, "_server_help", lambda _b: "  --no-webui    disable web UI\n  --flash-attn [on|off|auto]\n")
    ls._spawn(Path("m.gguf"), 8080, "127.0.0.1", 4096)
    assert "--no-webui" in cmds[-1]
    assert "--no-web-ui" not in cmds[-1]
    assert ["--flash-attn", "on"] == cmds[-1][cmds[-1].index("--flash-attn"):cmds[-1].index("--flash-attn") + 2]


def test_start_crash_includes_stderr_tail(tmp_path, monkeypatch):
    """При падении llama-server start() добавляет хвост stderr в RuntimeError."""
    bad = tmp_path / "bad_server.py"
    bad.write_text("import sys; sys.stderr.write('invalid argument: --bad\\n'); sys.exit(2)\n", encoding="utf-8")
    model = tmp_path / "m.gguf"
    model.write_bytes(b"gguf")
    monkeypatch.setenv("NOAH_LLAMA_SERVER", str(bad))
    port = _free_port()
    with pytest.raises(RuntimeError, match="invalid argument: --bad"):
        ls.start(model, port=port, ctx=512)



@pytest.mark.parametrize("busy", [False, True])
def test_reconfigure_reports_scheduled_not_restarted(tmp_path, monkeypatch, caplog, busy):
    from types import SimpleNamespace
    from noah import config, modelstore

    model = tmp_path / 'test.gguf'
    model.touch()
    monkeypatch.setattr(config, 'load', lambda: {'brains': {'local': {
        'enabled': True, 'provider': 'llamacpp', 'port': 8765}}})
    monkeypatch.setattr(modelstore, 'model_path_for_selected', lambda: model)
    monkeypatch.setattr(ls, '_proc', SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(ls, '_running_params', ('old.gguf', 8764, ls.DEFAULT_HOST, 4096, 0))
    monkeypatch.setattr(ls, 'adaptive_launch_plan', lambda *args, **kwargs: {'ctx': 4096, 'n_gpu_layers': 0})
    stopped = []
    monkeypatch.setattr(ls, '_is_port_bound', lambda port: busy and port == 8765)
    monkeypatch.setattr(ls, 'stop_port', stopped.append)
    monkeypatch.setattr(ls, '_start_compat', lambda *args: None)
    jobs = []
    monkeypatch.setattr(ls.threading, 'Thread', lambda **kw: SimpleNamespace(start=lambda: jobs.append(kw['target'])))

    result = ls.reconfigure_for_config()
    assert result == {'restarted': False, 'restart_scheduled': True, 'port': 8765, 'n_gpu_layers': 0}
    assert len(jobs) == 1 and not caplog.records
    jobs[0]()
    assert stopped == ([] if busy else [8764])
    assert ('порт 8765 занят' if busy else 'перезапуск не удался') in caplog.text
