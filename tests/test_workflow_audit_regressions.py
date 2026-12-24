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
