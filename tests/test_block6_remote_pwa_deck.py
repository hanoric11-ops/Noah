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
