"""Explicit GGUF install bootstraps the local runtime without claiming readiness."""
from pathlib import Path

import pytest

from noah import llama_server, modelstore
from noah.actions.models import models_install


@pytest.mark.parametrize('engine_state', ['present', 'missing', 'failed'])
def test_install_model_reports_engine_stage(tmp_path, monkeypatch, engine_state):
    model = tmp_path / 'qwen3-4b.gguf'
    model.write_bytes(b'fixture')
    engine = tmp_path / 'llama-server.exe'
    calls = []
    monkeypatch.setattr(modelstore, 'install', lambda _: model)
    monkeypatch.setattr(llama_server, 'find_server_binary',
                        lambda: engine if engine_state == 'present' else None)

    def download():
        calls.append('download')
        if engine_state == 'failed':
            raise OSError('test download failure')
        return engine

    monkeypatch.setattr(llama_server, 'download_prismml_server', download)
    result = models_install('qwen3-4b')
    assert str(model) in result and model.is_file()
    assert calls == ([] if engine_state == 'present' else ['download'])
    assert ('Движок llama.cpp установлен' in result) == (engine_state == 'missing')
    assert ('Не удалось установить llama.cpp' in result) == (engine_state == 'failed')


def test_downloaded_engine_lives_in_user_data_and_is_discoverable(tmp_path, monkeypatch):
    from noah import paths

    data = tmp_path / 'data'
    monkeypatch.setattr(paths, 'app_data_dir', lambda: data)
    monkeypatch.setattr(llama_server.sys, '_MEIPASS', str(tmp_path / 'resources'), raising=False)
    monkeypatch.delenv('NOAH_LLAMA_SERVER', raising=False)
    target = llama_server._prismml_install_dir()
    assert target == data / 'bin' / 'prismml'
    target.mkdir(parents=True)
    binary = target / llama_server._server_exe_name()
    binary.touch()
    assert Path(llama_server.download_prismml_server()) == binary
    assert llama_server.find_server_binary() == binary
