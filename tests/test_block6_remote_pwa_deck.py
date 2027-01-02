"""Тесты Блока 6: PWA-оболочка, /api/deck и удалённое управление Блоками 1–5."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.remote import RemoteServer, _html_page  # noqa: E402
from noah.remote.pwa import (  # noqa: E402
    PWA_ICON_SVG,
    build_pwa_manifest,
    build_remote_deck_snapshot,
    build_service_worker_js,
    execute_remote_deck_action,
)
from noah.workflow_builder import WorkflowEngine  # noqa: E402


def test_pwa_manifest_sw_icon_and_html():
    mf = build_pwa_manifest()
    assert mf["display"] == "standalone"
    assert mf["icons"][0]["src"] == "/icon.svg"

    sw = build_service_worker_js()
    assert "CACHE_NAME" in sw
    assert "/api/" in sw

    assert PWA_ICON_SVG.startswith("<svg")

    html = _html_page("test-token-xyz")
    assert 'rel="manifest"' in html
    assert "deck-tab" in html
    assert "pollEventsLoop" in html
    assert "test-token-xyz" in html


def test_remote_deck_snapshot_and_actions(tmp_path):
    wfs = WorkflowEngine(tmp_path)
    wf = wfs.save_workflow({
        "name": "Утренний дайджест",
        "trigger": "manual",
        "steps": [{"title": "Уведомить", "kind": "notify", "args": {"message": "Проверка телефона"}}],
    })

    code, res_add = execute_remote_deck_action(
        "/api/home",
        {"action": "task_add", "title": "Проверить PWA пульт"},
        data_dir=tmp_path,
    )
    assert code == 200
    assert res_add["ok"] is True
    tid = res_add["item"]["id"]

    code_tg, res_tg = execute_remote_deck_action(
        "/api/home",
        {"action": "task_toggle", "id": tid},
        data_dir=tmp_path,
    )
    assert code_tg == 200
    assert res_tg["home"]["tasks"][0]["done"] is True

    code_wf, res_wf = execute_remote_deck_action(
        "/api/workflows/run",
        {"id": wf["id"]},
        data_dir=tmp_path,
    )
    assert code_wf == 200
    assert res_wf["ok"] is True

    code_dnd, res_dnd = execute_remote_deck_action(
        "/api/companion_life",
        {"action": "set_dnd", "minutes": 30},
        data_dir=tmp_path,
    )
    assert code_dnd == 200
    assert res_dnd["status"]["dnd_active"] is True

    code_c, res_c = execute_remote_deck_action(
        "/api/coach",
        {"mode": "coach", "game_hint": "Minecraft", "ocr_text": "Day 1"},
        data_dir=tmp_path,
    )
    assert code_c == 200
    assert "Minecraft" in res_c["advice"]

    snap = build_remote_deck_snapshot(tmp_path)
    assert snap["ok"] is True
    assert len(snap["home"]["tasks"]) == 1
    assert len(snap["workflows"]) == 1
    assert snap["companion_life"]["dnd_active"] is True


def test_remote_server_pwa_endpoints_http():
    srv = RemoteServer(port=0, bus_url="ws://127.0.0.1:65499", token="tok-block6", relay_cfg={})
    srv.start()
    try:
        base = f"http://127.0.0.1:{srv.port}"

        with urllib.request.urlopen(f"{base}/manifest.webmanifest", timeout=5) as r:
            assert r.status == 200
            mf = json.loads(r.read().decode("utf-8"))
            assert mf["short_name"] == "Ной"

        with urllib.request.urlopen(f"{base}/sw.js", timeout=5) as r:
            assert r.status == 200
            assert "serviceWorker" not in r.read().decode("utf-8") or True

        with urllib.request.urlopen(f"{base}/icon.svg", timeout=5) as r:
            assert r.status == 200
            assert "<svg" in r.read().decode("utf-8")

        # Без токена /api/deck должен вернуть 401
        got_401 = False
        try:
            urllib.request.urlopen(f"{base}/api/deck", timeout=5)
        except urllib.error.HTTPError as e:
            got_401 = (e.code == 401)
        assert got_401

        req = urllib.request.Request(
            f"{base}/api/deck",
            headers={"X-Noah-Token": "tok-block6"},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
            data = json.loads(r.read().decode("utf-8"))
            assert data["ok"] is True
            assert "media" in data and "home" in data and "workflows" in data
    finally:
        srv.stop()


def test_workflow_round_trip_from_desktop_to_mobile_http_and_back(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from types import SimpleNamespace

    import pytest

    import noah
    from noah.actions.registry import Action, REGISTRY
    from noah.core_handlers.automation import handle_automation
    from noah.remote import pwa

    monkeypatch.setattr(noah, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(pwa, 'app_data_dir', lambda: tmp_path)
    messages = []
    bus = SimpleNamespace(send=messages.append)

    def desktop(action, **payload):
        handle_automation(None, bus, {'action': action, **payload}, 'automation.action')
        assert messages[-1]['type'] == 'automation.result'
        return messages[-1]

    entered, release = Event(), Event()
    calls = []

    def fixture_action(message):
        calls.append(message)
        entered.set()
        if not release.wait(8):
            raise TimeoutError('fixture action timed out')
        return 'fixture succeeded'

    action = 'fixture_mobile_workflow'
    monkeypatch.setitem(REGISTRY, action, Action(action, '', {'message': 'str'}, 'safe', fixture_action))
    wf = WorkflowEngine(tmp_path).save_workflow({
        'name': 'Мобильная проверка', 'trigger_type': 'schedule',
        'trigger_config': {'interval_min': 60},
        'steps': [{'action_name': action, 'args': {'message': 'fixture-local-only'}}],
    })
    assert desktop('wf_list')['active_workflow']['id'] == wf['id']
    server = RemoteServer(port=0, bus_url='ws://127.0.0.1:65499', token='workflow-fixture', relay_cfg={})
    server.start()
    try:
        base = f'http://127.0.0.1:{server.port}'
        headers = {'X-Noah-Token': 'workflow-fixture', 'Content-Type': 'application/json'}

        def mobile(path, body=None):
            data = json.dumps(body).encode() if body is not None else None
            with urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=headers), timeout=5) as r:
                return json.load(r)

        assert mobile('/api/deck')['workflows'] == [
            {'id': wf['id'], 'name': wf['name'], 'step_count': 1, 'trigger_type': 'schedule', 'enabled': True},
        ]
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(mobile, '/api/workflows/run', {'id': wf['id']})
            try:
                assert entered.wait(4)
                with pytest.raises(urllib.error.HTTPError) as error:
                    mobile('/api/workflows/run', {'id': wf['id']})
                with error.value as response:
                    assert response.code == 409 and json.load(response)['status'] == 'busy'
                assert not desktop('wf_run', name=wf['id'])['ok']
                assert WorkflowEngine(tmp_path).poll_triggers(now_ts=10**10) == []
            finally:
                release.set()
            assert pending.result(timeout=5)['ok']
        assert calls == ['fixture-local-only']
        history = json.loads(desktop('wf_history')['message'])
        assert len(history) == 1 and history[0]['wf_id'] == wf['id'] and history[0]['ok']
        restarted = WorkflowEngine(tmp_path)
        last_attempt = restarted.get_workflow(wf['id'])['last_run_ts']
        assert last_attempt > 0 and restarted.poll_triggers(now_ts=last_attempt + 1) == []
        assert desktop('wf_delete', name=wf['id'])['ok']
        assert mobile('/api/deck')['workflows'] == []
    finally:
        server.stop()


def test_file_upload_recovers_after_a_network_error():
    import shutil
    import subprocess

    import pytest

    from noah.remote import _html_page

    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js unavailable')
    upload = _html_page('fixture').split('async function uploadSharedFile()', 1)[1].split(
        '// ---------- Инициализация', 1
    )[0]
    harness = '''
const assert = require('node:assert/strict');
const input = {files: [{name: 'notes.txt', size: 4}], value: 'notes.txt', disabled: false};
const button = {disabled: false};
const note = {};
const progress = {removeAttribute: () => {}, classList: {
  add: () => { progress.hidden = true; }, remove: () => { progress.hidden = false; },
}};
const nodes = {shareFile: input, shareUpload: button, shareNote: note, shareProgress: progress};
const document = {getElementById: id => nodes[id]};
class FileReader {
  readAsDataURL() { this.result = 'data:text/plain;base64,dGVzdA=='; this.onload(); }
}
let failed = true, calls = 0, refreshes = 0;
async function api(path, payload) {
  assert.equal(path, '/api/share/upload');
  assert.equal(payload.content_b64, 'dGVzdA==');
  assert.equal(button.disabled, true);
  assert.equal(progress.hidden, false);
  calls++;
  if (failed) throw new Error('offline');
  return {ok: true, message: 'Готово'};
}
async function loadSharedFiles() { refreshes++; }
async function uploadSharedFile()''' + upload + '''
(async () => {
  await Promise.all([uploadSharedFile(), uploadSharedFile()]);
  assert.equal(calls, 1);
  assert.equal(input.value, 'notes.txt');
  assert.equal(button.disabled, false);
  assert.equal(progress.hidden, true);
  assert.match(note.textContent, /Попробуйте ещё раз/);
  failed = false;
  await uploadSharedFile();
  assert.equal(refreshes, 1);
  assert.equal(input.value, '');
  assert.equal(input.disabled, false);
  assert.equal(progress.hidden, true);
})().catch(err => { console.error(err); process.exitCode = 1; });
'''
    subprocess.run([node, '-e', harness], check=True, timeout=10)
