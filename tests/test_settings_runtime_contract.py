"""Saving settings and applying them to running services are separate contracts."""
from types import SimpleNamespace
from unittest.mock import Mock

from noah import config, llama_server, voice_engine
from noah.core_config_runtime import apply_runtime_config


def test_persisted_configuration_reaches_live_services(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    cfg = config.load()
    cfg["brains"]["local"]["num_ctx"] = 4096
    cfg["screensense"].update(enabled=False, watch_interval_sec=30)
    cfg["files"]["index_enabled"] = False
    cfg["voice"].update(wake_enabled=False, wake_word="ровер")

    thread = Mock()
    thread.is_alive.return_value = True
    screen = SimpleNamespace(_thread=thread, stop=Mock(), start=Mock())
    index = SimpleNamespace(stop=Mock(), reconfigure=Mock())
    voice = SimpleNamespace(on_config_updated=Mock())
    core = SimpleNamespace(_screenwatcher=screen, _fileindex=index, voice=voice,
                           _configure_usage_runtime=Mock(), _save_active_profile_bindings=Mock())
    router = Mock()
    journal = Mock()
    llm = Mock(return_value={"restarted": False, "restart_scheduled": True})
    ensure = Mock()
    monkeypatch.setattr(llama_server, "ensure_for_config", ensure)
    engine = Mock()
    monkeypatch.setattr(llama_server, "reconfigure_for_config", llm)
    monkeypatch.setattr(voice_engine, "ENGINE", engine)
    monkeypatch.setattr("noah.actions.vision.set_watcher", Mock())

    config.save(cfg)
    assert path.is_file()
    persisted = config.load()
    assert persisted["voice"]["wake_word"] == "ровер"
    screen.stop.assert_not_called()
    index.stop.assert_not_called()
    voice.on_config_updated.assert_not_called()

    apply_runtime_config(core, load_config=config.load, router_factory=router, journal_log=journal)
    assert core._router is router.return_value
    assert router.call_args.args[0]["local"]["num_ctx"] == 4096
    llm.assert_called_once_with()
    ensure.assert_not_called()
    assert screen.enabled is False and screen.interval == 30
    screen.stop.assert_called_once_with()
    index.stop.assert_called_once_with()
    index.reconfigure.assert_called_once_with(persisted["files"])
    index.reconfigure.reset_mock()
    voice.on_config_updated.assert_called_once_with(persisted)
    engine.reconfigure.assert_called_once_with(persisted)

    thread.is_alive.return_value = False
    cfg["screensense"]["enabled"] = cfg["files"]["index_enabled"] = True
    config.save(cfg)
    apply_runtime_config(core, load_config=config.load, router_factory=router, journal_log=journal)
    assert screen.enabled is True
    screen.start.assert_called_once_with()
    index.reconfigure.assert_called_once_with(config.load()["files"])
    journal.assert_not_called()


def test_runtime_remote_port_change_is_reported_as_pending(monkeypatch):
    monkeypatch.setattr(llama_server, 'reconfigure_for_config', lambda: {'restart_scheduled': True})
    monkeypatch.setattr(voice_engine, 'ENGINE', Mock())
    core = SimpleNamespace(_remote_srv=SimpleNamespace(port=8800, _http=object()),
                           _configure_usage_runtime=Mock(), _save_active_profile_bindings=Mock())
    cfg = {'remote': {'port': 8801, 'enabled': True}}
    journal = Mock()
    apply_runtime_config(core, load_config=lambda: cfg, router_factory=Mock(), journal_log=journal)
    journal.assert_any_call('ядро', 'remote_restart_required', detail='Порт 8800 остаётся активным до перезапуска Ноя.', level='w')
    assert core._remote_srv.port == 8800
