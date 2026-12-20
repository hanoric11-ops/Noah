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
