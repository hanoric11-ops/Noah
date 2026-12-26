import json
import os

import pytest

from noah.workflow_builder import WorkflowEngine


def test_bad_trigger_cache_does_not_remove_workflows(tmp_path):
    path = tmp_path / 'workflows.json'
    WorkflowEngine(tmp_path).save_workflow({'name': 'first'})
    data = json.loads(path.read_text(encoding='utf-8'))
    data['file_mtimes'] = 42
    path.write_text(json.dumps(data), encoding='utf-8')
    engine = WorkflowEngine(tmp_path)
    engine.save_workflow({'name': 'second'})
    assert [w['name'] for w in WorkflowEngine(tmp_path).list_workflows()] == ['first', 'second']


def test_unreadable_workflow_store_is_not_overwritten(tmp_path):
    path = tmp_path / 'workflows.json'
    path.write_bytes(b'{broken')
    engine = WorkflowEngine(tmp_path)
    assert engine.poll_triggers() == []
    with pytest.raises(ValueError, match='Исходный файл сохранён'):
        engine.save_workflow({'name': 'replacement'})
    assert path.read_bytes() == b'{broken'


def test_file_change_is_delivered_to_every_subscriber(tmp_path):
    watched = tmp_path / 'watched.txt'
    watched.write_text('old', encoding='utf-8')
    engine = WorkflowEngine(tmp_path)
    for name in ('one', 'two'):
        engine.save_workflow({'name': name, 'trigger_type': 'file_changed',
                              'trigger_config': {'path': str(watched)},
                              'steps': [{'kind': 'notify', 'args': {'message': name}}]})
    assert engine.poll_triggers() == []
    stamp = watched.stat().st_mtime + 10
    watched.write_text('new', encoding='utf-8')
    os.utime(watched, (stamp, stamp))
    assert [run['wf_name'] for run in engine.poll_triggers()] == ['one', 'two']
    assert engine.poll_triggers() == []


def test_n8n_placeholder_export_is_inactive(tmp_path):
    engine = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({'name': 'example', 'enabled': True,
                               'steps': [{'kind': 'notify', 'args': {'message': 'test'}}]})
    export = engine.export_n8n_json(wf['id'])
    assert export['active'] is False
    assert export['nodes'][1]['type'] == 'n8n-nodes-base.noOp'


def test_n8n_template_exports_supported_schedule_and_omits_action_arguments(tmp_path):
    import json

    engine = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({
        'name': 'Hourly report', 'trigger_type': 'schedule', 'trigger_config': {'interval_min': 180},
        'steps': [{'id': 'same', 'title': 'Send report', 'args': {'api_key': 'fixture-secret'}},
                  {'id': 'same', 'title': 'Archive report', 'args': {'path': '/fixture/private'}}],
    })
    result = engine.export_n8n_json(wf['id'])
    trigger, first, second = result['nodes']
    assert trigger['type'] == 'n8n-nodes-base.scheduleTrigger' and trigger['typeVersion'] == 1
    assert trigger['parameters'] == {'rule': {'interval': [{'field': 'hours', 'hoursInterval': 3}]}}
    assert len({node['id'] for node in result['nodes']}) == 3
    assert first['parameters'] == second['parameters'] == {}
    assert result['connections'][first['name']]['main'][0][0]['node'] == second['name']
    exported = json.dumps(result)
    assert 'fixture-secret' not in exported and '/fixture/private' not in exported


def test_n8n_template_falls_back_to_manual_for_local_triggers_and_unsupported_intervals(tmp_path):
    import json

    engine = WorkflowEngine(tmp_path)
    for trigger, config in [('file_changed', {'path': '/fixture/private'}), ('schedule', {'interval_min': 90})]:
        wf = engine.save_workflow({'name': trigger, 'trigger_type': trigger, 'trigger_config': config})
        result = engine.export_n8n_json(wf['id'])
        node = result['nodes'][0]
        assert result['active'] is False
        assert node['type'] == 'n8n-nodes-base.manualTrigger'
        assert node['parameters'] == {} and node['notesInFlow']
        assert '/fixture/private' not in json.dumps(result)


def test_workflow_views_share_current_definitions_and_kanban_state(tmp_path):
    desktop, mobile = WorkflowEngine(tmp_path), WorkflowEngine(tmp_path)
    one = desktop.save_workflow({'name': 'Desktop workflow'})
    card = mobile.kanban_add('Mobile card')['card']
    two = mobile.save_workflow({'name': 'Mobile workflow'})
    assert desktop.add_step(one['id'], title='Desktop step') is not None
    assert [item['id'] for item in mobile.list_workflows()] == [one['id'], two['id']]
    assert mobile.get_workflow(one['id'])['steps'][0]['title'] == 'Desktop step'
    assert desktop.kanban_board()['cards'][0]['id'] == card['id']


def test_running_workflow_is_exclusive_and_does_not_overwrite_later_edits(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from noah.actions.registry import Action, REGISTRY
    from noah.remote.pwa import execute_remote_deck_action

    entered, release = Event(), Event()

    def work():
        entered.set()
        if not release.wait(4):
            raise TimeoutError
        return 'done'

    action = 'fixture_workflow_slow'
    monkeypatch.setitem(REGISTRY, action, Action(action, '', {}, 'safe', work))
    desktop, other = WorkflowEngine(tmp_path), WorkflowEngine(tmp_path)
    original = desktop.save_workflow({'name': 'Desktop workflow', 'steps': [{'action_name': action}]})
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(desktop.run_workflow, original['id'], safe_only=True)
        try:
            assert entered.wait(3)
            status, result = execute_remote_deck_action('/api/workflows/run', {'id': original['id']}, data_dir=tmp_path)
            assert status == 409 and result['status'] == 'busy'
            assert other.add_step(original['id'], title='Added while running') is not None
            other.kanban_add('Added while running')
        finally:
            release.set()
        assert future.result(timeout=5)['ok']
    assert len(other.get_workflow(original['id'])['steps']) == 2
    assert other.kanban_board()['total'] == 1
    assert len(other.history()) == 1 and other.history()[0]['steps_done'] == 1
    # Saving a stale form must not wind back execution metadata or its schedule.
    assert other.save_workflow(original)['last_run_ts'] > 0


def test_workflow_stops_on_action_failure_and_pwa_does_not_run_confirm_actions(tmp_path, monkeypatch):
    from noah.actions.registry import Action, ActionFailure, REGISTRY
    from noah.remote.pwa import execute_remote_deck_action

    monkeypatch.setitem(REGISTRY, 'fixture_workflow_failure', Action('fixture_workflow_failure', '', {}, 'safe',
                                                                   lambda: ActionFailure('fixture failure')))
    monkeypatch.setitem(REGISTRY, 'fixture_workflow_confirm', Action('fixture_workflow_confirm', '', {}, 'confirm',
                                                                   lambda: pytest.fail('needs separate confirmation')))
    engine = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({'name': 'Fail', 'steps': [
        {'action_name': 'fixture_workflow_failure'}, {'kind': 'notify', 'args': {'message': 'must not run'}},
    ]})
    result = engine.run_workflow(wf['id'], safe_only=True)
    assert not result['ok'] and result['steps_done'] == 1
    assert result['step_results'][0]['output'] == 'fixture failure'
    assert not engine.history()[0]['ok']
    wf = engine.save_workflow({'name': 'Confirm', 'steps': [{'action_name': 'fixture_workflow_confirm'}]})
    status, blocked = execute_remote_deck_action('/api/workflows/run', {'id': wf['id']}, data_dir=tmp_path)
    assert status == 200 and not blocked['ok']
    assert 'требует подтверждения' in blocked['step_results'][0]['output']


def test_poll_without_file_changes_does_not_write_workflow_store(tmp_path, monkeypatch):
    engine = WorkflowEngine(tmp_path)
    engine.save_workflow({'name': 'Manual workflow'})
    monkeypatch.setattr(engine, '_save', lambda: pytest.fail('unchanged scheduler tick wrote workflows.json'))
    assert engine.poll_triggers() == []


def test_legacy_workflow_ids_are_stable_after_refresh(tmp_path):
    (tmp_path / 'workflows.json').write_text(json.dumps({'workflows': [
        {'name': 'Legacy', 'steps': [{'kind': 'notify', 'title': 'Notice'}]},
    ]}), encoding='utf-8')
    first, second = WorkflowEngine(tmp_path), WorkflowEngine(tmp_path)
    old = first.list_workflows()[0]
    assert second.get_workflow(old['id'])['steps'][0]['id'] == old['steps'][0]['id']
    assert first.run_workflow(old['id'])['step_results'][0]['id'] == old['steps'][0]['id']


def test_scheduled_attempt_is_not_immediately_replayed_when_history_save_fails(tmp_path, monkeypatch):
    engine = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({'name': 'Scheduled', 'trigger_type': 'schedule',
                               'trigger_config': {'interval_min': 5}, 'steps': [{'kind': 'notify'}]})
    save = engine._save
    calls = 0

    def save_with_failure():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError('history save failed')
        save()

    monkeypatch.setattr(engine, '_save', save_with_failure)
    result, = engine.poll_triggers(now_ts=1000)
    assert result['history_saved'] is False and result['step_results'][0]['ok']
    restarted = WorkflowEngine(tmp_path)
    assert restarted.get_workflow(wf['id'])['last_run_ts'] == 1000
    assert restarted.poll_triggers(now_ts=1001) == []
    assert restarted.poll_triggers(now_ts=1300)[0]['ok']


def test_failed_durable_start_does_not_run_workflow_steps(tmp_path, monkeypatch):
    engine = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({'name': 'Not started', 'steps': [{'kind': 'notify'}]})

    def reject_start():
        raise OSError('disk unavailable')

    monkeypatch.setattr(engine, '_save', reject_start)
    monkeypatch.setattr(engine, '_run_step', lambda *_: pytest.fail('workflow ran without its start record'))
    result = engine.run_workflow(wf['id'])
    assert result['status'] == 'store_unavailable'
    assert engine.get_workflow(wf['id'])['last_run_ts'] == 0


def test_mobile_workflow_catalog_does_not_serialize_desktop_action_arguments(tmp_path):
    from noah.remote.pwa import build_remote_deck_snapshot

    engine = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({'name': 'Local file report', 'trigger_type': 'file_changed',
                               'trigger_config': {'path': '/fixture/private-report'},
                               'steps': [{'action_name': 'unused', 'args': {'api_key': 'fixture-secret'}}]})
    public = build_remote_deck_snapshot(tmp_path)['workflows']
    assert public == [{'id': wf['id'], 'name': wf['name'], 'trigger_type': 'file_changed',
                       'enabled': True, 'step_count': 1}]
    assert 'fixture-secret' not in json.dumps(public)


def test_file_event_retries_only_subscriber_whose_start_could_not_be_saved(tmp_path, monkeypatch):
    watched = tmp_path / 'watched.txt'
    watched.write_text('old')
    engine = WorkflowEngine(tmp_path)
    for name in ('one', 'two'):
        engine.save_workflow({'name': name, 'trigger_type': 'file_changed',
                              'trigger_config': {'path': str(watched)}, 'steps': [{'kind': 'notify'}]})
    assert engine.poll_triggers() == []
    stamp = watched.stat().st_mtime + 10
    os.utime(watched, (stamp, stamp))
    real_save = engine._save
    calls = 0

    def fail_first_save():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError('simulated transient disk failure')
        return real_save()

    monkeypatch.setattr(engine, '_save', fail_first_save)
    assert [run['wf_name'] for run in engine.poll_triggers()] == ['two']
    restarted = WorkflowEngine(tmp_path)
    assert [run['wf_name'] for run in restarted.poll_triggers()] == ['one']
    assert restarted.poll_triggers() == []


def test_scheduler_drops_stale_candidate_after_trigger_edit(tmp_path, monkeypatch):
    engine = WorkflowEngine(tmp_path)
    other = WorkflowEngine(tmp_path)
    wf = engine.save_workflow({'name': 'Scheduled', 'trigger_type': 'schedule',
                               'trigger_config': {'interval_min': 1}, 'steps': [{'kind': 'notify'}]})
    run = engine.run_workflow

    def edit_before_run(*args, **kwargs):
        other.save_workflow({**wf, 'trigger_config': {'interval_min': 60}})
        return run(*args, **kwargs)

    monkeypatch.setattr(engine, 'run_workflow', edit_before_run)
    assert engine.poll_triggers(now_ts=600) == []
    assert other.history() == []
    assert other.get_workflow(wf['id'])['last_run_ts'] == 0


def test_run_prefers_id_to_matching_name(tmp_path):
    engine = WorkflowEngine(tmp_path)
    engine.save_workflow({'id': 'first-id', 'name': 'scheduled-id'})
    engine.save_workflow({'id': 'scheduled-id', 'name': 'Scheduled', 'trigger_type': 'schedule',
                          'steps': [{'kind': 'notify'}]})
    result, = engine.poll_triggers(now_ts=4000)
    assert result['wf_id'] == 'scheduled-id'
    assert engine.run_workflow('scheduled-id')['wf_id'] == 'scheduled-id'


def test_workflow_management_resolves_id_before_name_and_deletes_only_one(tmp_path):
    engine = WorkflowEngine(tmp_path)
    engine.save_workflow({'id': 'other', 'name': 'target'})
    target = engine.save_workflow({'id': 'target', 'name': 'Named differently'})
    assert engine.get_workflow('target') == target
    assert engine.toggle_workflow('target', False)['id'] == 'target'
    assert engine.add_step('target', title='Test', kind='notify')['id'] == 'target'
    assert engine.delete_workflow('target')
    other, = engine.list_workflows()
    assert other['id'] == 'other' and other['enabled'] and not other['steps']
