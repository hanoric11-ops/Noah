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
    out = ls.ensure_for_config()
    assert out["started"] is False
    assert "не установлена" in out["reason"]
