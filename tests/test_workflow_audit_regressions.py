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
