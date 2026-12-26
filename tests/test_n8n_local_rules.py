"""Regression tests for local automation rule persistence and execution status."""
import json

import pytest

from noah.actions import n8n
from noah.actions.registry import Action, ActionFailure, REGISTRY


@pytest.fixture
def rules_path(tmp_path, monkeypatch):
    path = tmp_path / 'rules.json'
    monkeypatch.setattr(n8n, '_rules_path', lambda: path)
    monkeypatch.setattr('noah.config.load', lambda **_: {})
    return path


def test_rule_failure_is_not_reported_or_counted_as_success(rules_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, 'fixture_fail', Action('fixture_fail', '', {}, 'safe', lambda: ActionFailure('failed')))
    monkeypatch.setitem(REGISTRY, 'fixture_ok', Action('fixture_ok', '', {}, 'safe', lambda: 'done'))
    n8n.add_local_rule('fails', 'fixture', 'fixture_fail')
    n8n.add_local_rule('works', 'fixture', 'fixture_ok')
    result = n8n.trigger_local_rule('fixture')
    assert not result['ok'] and result['triggered'] == 1 and result['matched'] == 2
    assert [row['ok'] for row in result['results']] == [False, True]
    assert [rule['runs'] for rule in n8n.list_local_rules()] == [0, 1]


def test_rule_completion_does_not_restore_deleted_rule_or_lose_new_rule(rules_path, monkeypatch):
    def change_rules():
        assert n8n.delete_local_rule('removed')['ok']
        assert n8n.add_local_rule('new', 'second', 'fixture_change')['ok']
        return 'done'

    monkeypatch.setitem(REGISTRY, 'fixture_change', Action('fixture_change', '', {}, 'safe', change_rules))
    n8n.add_local_rule('removed', 'first', 'fixture_change')
    assert n8n.trigger_local_rule('first')['ok']
    assert [rule['name'] for rule in n8n.list_local_rules()] == ['new']


def test_manual_and_webhook_rules_never_replace_action_confirmation(rules_path, monkeypatch):
    def forbidden():
        pytest.fail('confirm/denied action was dispatched')

    monkeypatch.setitem(REGISTRY, 'fixture_confirm', Action('fixture_confirm', '', {}, 'confirm', forbidden))
    monkeypatch.setitem(REGISTRY, 'fixture_denied', Action('fixture_denied', '', {}, 'safe', forbidden))
    monkeypatch.setattr('noah.config.load', lambda **_: {'actions': {'overrides': {'fixture_denied': 'deny'}}})
    n8n.add_local_rule('needs consent', 'fixture', 'fixture_confirm')
    n8n.add_local_rule('blocked', 'fixture', 'fixture_denied')
    response = json.loads(n8n.n8n(action='trigger_rule', trigger='fixture'))
    assert not response['ok'] and response['triggered'] == 0
    assert all(row['runs'] == 0 for row in n8n.list_local_rules())


def test_rules_do_not_overwrite_unreadable_store(rules_path):
    original = b'{"partially-written": '
    rules_path.write_bytes(original)
    assert not n8n.add_local_rule('new', 'manual', 'brain_info')['ok']
    assert not n8n.delete_local_rule('old')['ok']
    assert not n8n.trigger_local_rule('old')['ok']
    assert rules_path.read_bytes() == original


def test_parallel_successful_rules_update_counter_without_lost_increment(rules_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    started = Barrier(2)

    def safe_action():
        started.wait(timeout=3)
        return 'done'

    monkeypatch.setitem(REGISTRY, 'fixture_parallel', Action('fixture_parallel', '', {}, 'safe', safe_action))
    assert n8n.add_local_rule('parallel', 'parallel', 'fixture_parallel')['ok']
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(n8n.trigger_local_rule, 'parallel') for _ in range(2)]
        assert all(run.result(timeout=5)['ok'] for run in runs)
    assert n8n.list_local_rules()[0]['runs'] == 2


def test_invalid_rule_arguments_never_create_rule(rules_path):
    import json

    for invalid in ('{broken', 'null', '[1]', '"text"'):
        response = json.loads(n8n.n8n(action='add_rule', name_or_id='Not created', args_json=invalid))
        assert response['ok'] is False
    assert n8n.list_local_rules() == []
