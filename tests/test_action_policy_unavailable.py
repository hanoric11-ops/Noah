import pytest

from noah import config
from noah.actions.registry import Action, REGISTRY, execute
from noah.remote import _RemoteState
from noah.workflow_builder import WorkflowEngine, WorkflowStep


@pytest.mark.parametrize('raw', ['{broken', '{"actions":{"overrides":[]}}'])
def test_invalid_policy_blocks_dispatch_even_with_confirmation(tmp_path, monkeypatch, raw):
    path = tmp_path / 'config.json'
    path.write_text(raw, encoding='utf-8')
    monkeypatch.setattr(config, '_resolve_read_path', lambda: path)
    calls = []
    name = 'test_policy_guard'
    monkeypatch.setitem(REGISTRY, name, Action(
        name=name, description='test', parameters={}, risk='safe',
        func=lambda: calls.append(name), enforce_authorization=True,
    ))
    assert 'недоступна' in execute(name, {}, confirmed=True)
    assert 'недоступна' in _RemoteState.run_action(None, name, {}, confirmed=True)
    builder = WorkflowEngine(tmp_path / 'workflow')
    ok, message = builder._run_step(WorkflowStep(id='x', title='test', action_name=name), {}, False)
    assert not ok and 'недоступна' in message
    assert not calls


@pytest.mark.parametrize('ping_ok', [None, False, True])
def test_protected_execution_requires_configured_supervisor(tmp_path, monkeypatch, ping_ok):
    from types import SimpleNamespace
    from noah.supervisor_worker import SupervisorIpcClient

    config_path = tmp_path / 'config.json'
    config_path.write_text('{}', encoding='utf-8')
    monkeypatch.setattr(config, '_resolve_read_path', lambda: config_path)
    probe = []

    def from_data_dir(path, timeout):
        probe.append(timeout)
        return None if ping_ok is None else SimpleNamespace(ping=lambda: {'ok': ping_ok})

    monkeypatch.setattr(SupervisorIpcClient, 'from_data_dir', from_data_dir)
    calls = []
    monkeypatch.setitem(REGISTRY, 'protected_test', Action(
        name='protected_test', description='test', parameters={}, risk='confirm',
        func=lambda: calls.append(True) or 'done', enforce_authorization=True,
    ))
    assert 'подтверждение' in execute('protected_test', {}) and not probe
    result = execute('protected_test', {}, confirmed=True)
    assert probe == [0.5]
    if ping_ok:
        assert result == 'done' and calls == [True]
    else:
        assert 'не отвечает' in result and not calls
    config_path.write_text('{"supervisor":{"isolated_worker":false}}', encoding='utf-8')
    assert execute('protected_test', {}, confirmed=True) == 'done'
    assert probe == [0.5]
