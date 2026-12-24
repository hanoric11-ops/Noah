#!/usr/bin/env python3
"""Run a real n8n/Noah acceptance check against an already installed n8n CLI.

The n8n database, owner, API key and workflow are disposable. The process
binds to loopback and this script does not read Noah's user configuration.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _port() -> int:
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return handle.getsockname()[1]


def _data(response, phase: str):
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"{phase}: HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError(f"{phase}: expected JSON") from exc


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def _exercise(base: str, root: Path, process: subprocess.Popen) -> None:
    import requests

    from noah import config
    from noah.actions import n8n
    from noah.actions.registry import execute
    from noah.core_handlers.automation import handle_automation
    from types import SimpleNamespace
    from noah.workflow_builder import WorkflowEngine

    cfg = {"base": base, "key": "", "timeout": 3}
    deadline = time.monotonic() + 90
    while not n8n._ping(cfg):
        if process.poll() is not None:
            raise RuntimeError(f"n8n exited before readiness (code {process.returncode})")
        if time.monotonic() > deadline:
            raise RuntimeError("n8n readiness timeout")
        time.sleep(0.4)
    print("PASS: Noah checked n8n readiness over HTTP", flush=True)

    with requests.Session() as client:
        client.trust_env = False
        options = {"timeout": 10, "allow_redirects": False}
        _data(client.post(base + "/rest/owner/setup", json={
            "email": "owner@example.invalid", "firstName": "Noah", "lastName": "Fixture",
            "password": "Aa0!" + secrets.token_hex(20),
        }, **options), "owner setup")
        credential = _data(client.post(base + "/rest/api-keys", json={
            "label": "Noah disposable acceptance", "expiresAt": None,
            "scopes": ["workflow:create", "workflow:list", "workflow:read", "workflow:activate", "execution:list"],
        }, **options), "API key creation")
        key = credential.get("data", {}).get("rawApiKey")
        if not isinstance(key, str) or not key:
            raise RuntimeError("API key creation did not return a key")
        ok, _ = n8n.probe_connection(base, key)
        if not ok or n8n.probe_connection(base, "invalid-fixture-key")[0]:
            raise RuntimeError("Noah did not distinguish valid and invalid API access")
        print("PASS: Noah accepted the valid API key and rejected the invalid key", flush=True)

        engine = WorkflowEngine(root / "noah")
        workflow = engine.save_workflow({
            "name": "Noah acceptance template", "trigger_type": "schedule",
            "trigger_config": {"interval_min": 180}, "steps": [{"title": "Placeholder"}],
        })
        exported = engine.export_n8n_json(workflow["id"])
        if not exported or exported.get("active") is not False:
            raise RuntimeError("Noah did not export an inactive template")
        payload = {name: exported[name] for name in ("name", "nodes", "connections", "settings")}
        headers = {"X-N8N-API-KEY": key}
        workflow_url = base + "/api/v1/workflows"
        created = _data(client.post(workflow_url, json=payload, headers=headers, **options), "template import")
        if not isinstance(created.get("id"), str) or not created["id"].isalnum():
            raise RuntimeError("template import did not return a workflow ID")
        loaded = _data(client.get(workflow_url + "/" + created["id"], headers=headers, **options), "template readback")
        if (loaded.get("active") is not False or loaded.get("name") != exported["name"]
                or loaded.get("nodes") != exported["nodes"] or loaded.get("connections") != exported["connections"]):
            raise RuntimeError("n8n readback differs from the exported inactive template")
        status, body = n8n._api({**cfg, "key": key}, "/api/v1/workflows", params={"active": "false", "limit": 1})
        rows, error = n8n._status_rows(status, body, "data")
        if error or not any(row.get("id") == created["id"] for row in rows):
            raise RuntimeError("Noah did not list the imported workflow")
        print("PASS: real n8n imported and returned the inactive Noah template", flush=True)

        # Activate only a separate, disposable webhook with no side-effect nodes.
        route = "noah-acceptance-" + secrets.token_hex(8)
        hook = {"name": "Noah acceptance webhook", "settings": {}, "connections": {}, "nodes": [{
            "id": "fixture-webhook", "name": "Webhook", "type": "n8n-nodes-base.webhook",
            "typeVersion": 2, "position": [180, 260], "webhookId": route,
            "parameters": {"httpMethod": "POST", "path": route, "responseMode": "onReceived", "options": {}},
        }]}
        created_hook = _data(client.post(workflow_url, json=hook, headers=headers, **options), "create webhook fixture")
        hook_id = created_hook.get("id")
        if not isinstance(hook_id, str) or not hook_id.isalnum():
            raise RuntimeError("webhook fixture did not return a workflow ID")
        _data(client.post(f"{workflow_url}/{hook_id}/activate", headers=headers, **options), "activate webhook fixture")
        n8n.save_config(base_url=base, api_key=key)
        settings = config.load()
        settings["n8n"]["webhooks"] = {"acceptance": route}
        config.save(settings)
        confirmation = execute("n8n_run_configured", {"name_or_id": "acceptance"})
        if "подтверждение" not in confirmation or "нет выполнений" not in n8n.executions(hook_id):
            raise RuntimeError("unconfirmed webhook call was not blocked")
        from noah.paths import app_data_dir
        from noah.supervisor_worker import SupervisorIpcClient, spawn_isolated_supervisor

        data_dir = app_data_dir()
        guardian = spawn_isolated_supervisor(data_dir, core_pid=os.getpid())
        try:
            daemon_deadline = time.monotonic() + 10
            while True:
                ipc = SupervisorIpcClient.from_data_dir(data_dir, timeout=0.5)
                if ipc is not None and ipc.ping().get("ok") is True:
                    break
                if guardian.poll() is not None or time.monotonic() > daemon_deadline:
                    raise RuntimeError("isolated Guardian did not become ready")
                time.sleep(0.25)
            accepted = execute("n8n_run_configured", {"name_or_id": "acceptance"}, confirmed=True)
        finally:
            _stop(guardian)
        if "принял запрос" not in accepted:
            raise RuntimeError(f"n8n did not acknowledge the confirmed webhook: {accepted}")
        deadline = time.monotonic() + 12
        while " — success" not in n8n.executions(hook_id):
            if time.monotonic() > deadline:
                raise RuntimeError("n8n did not report a successful execution")
            time.sleep(0.25)
        events: list[dict] = []
        bus = SimpleNamespace(send=events.append)
        handle_automation(None, bus, {"action": "workflows"}, "automation.action")
        if any(name not in events[-1]["message"] for name in (exported["name"], hook["name"])):
            raise RuntimeError("Automation panel readback is missing the active or inactive workflow")
        handle_automation(None, bus, {"action": "executions", "workflow_id": hook_id}, "automation.action")
        if " — success" not in events[-1]["message"]:
            raise RuntimeError("Automation panel readback did not include the successful execution")
        print("PASS: real webhook required confirmation and its result is visible in Automation", flush=True)


def _check_cli_import(executable: str, root: Path, env: dict[str, str]) -> None:
    from noah.workflow_builder import WorkflowEngine

    engine = WorkflowEngine(root / "noah")
    title = "Ноев шаблон для импорта JSON"
    workflow = engine.save_workflow({"name": title, "steps": [{"title": "Заглушка"}]})
    payload = engine.export_n8n_json(workflow["id"])
    if payload is None:
        raise RuntimeError("Noah did not generate an import file")
    source, readback = root / "noah-template.json", root / "cli-readback.json"
    source.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (root / "cli.log").open("wb") as log:
        for action, option in (("import:workflow", f"--input={source}"), ("export:workflow", f"--output={readback}")):
            args = [executable, action, option]
            if action == "export:workflow":
                args.append("--all")
            try:
                result = subprocess.run(args, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=60)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"n8n {action} timed out") from exc
            if result.returncode != 0:
                raise RuntimeError(f"n8n {action} exited with code {result.returncode}")
    documents = json.loads(readback.read_text(encoding="utf-8"))
    matches = [workflow for workflow in documents if workflow.get("name") == title]
    if (len(matches) != 1 or matches[0].get("active") is not False
            or matches[0].get("nodes") != payload["nodes"]
            or matches[0].get("connections") != payload["connections"]):
        raise RuntimeError("workflow imported by n8n CLI does not match the exported JSON")
    print("PASS: real n8n CLI imported the JSON file with Cyrillic names and kept it inactive", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", default="n8n", help="path to an installed n8n CLI (no download)")
    args = parser.parse_args()
    executable = shutil.which(args.cli)
    if not executable:
        parser.error("n8n CLI not found; install it with a compatible Node.js before running this check")
    port = _port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="noah-real-n8n-") as directory:
        root = Path(directory)
        # Use a clean configuration rather than inheriting N8N_*, DB_* or proxy settings.
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT") if key in os.environ}
        env.update({"HOME": directory, "USERPROFILE": directory, "N8N_USER_FOLDER": directory,
                    "NOAH_DATA_DIR": str(root / "noah"), "NOAH_CONFIG_PATH": str(root / "noah-config.json"),
                    "N8N_HOST": "127.0.0.1", "N8N_LISTEN_ADDRESS": "127.0.0.1", "N8N_PORT": str(port),
                    "N8N_PROTOCOL": "http", "N8N_SECURE_COOKIE": "false", "N8N_DIAGNOSTICS_ENABLED": "false",
                    "N8N_VERSION_NOTIFICATIONS_ENABLED": "false", "N8N_TEMPLATES_ENABLED": "false",
                    "N8N_RUNNERS_ENABLED": "false"})
        os.environ.update({key: env[key] for key in ("NOAH_DATA_DIR", "NOAH_CONFIG_PATH")})
        with (root / "server.log").open("wb") as log:
            process = subprocess.Popen([executable, "start"], cwd=root, env=env,
                                       stdout=log, stderr=subprocess.STDOUT)
            try:
                _exercise(base, root, process)
            except (RuntimeError, OSError) as exc:
                print(f"FAIL: {exc}", file=sys.stderr)
                return 1
            finally:
                _stop(process)
        try:
            _check_cli_import(executable, root, env)
        except (RuntimeError, OSError, ValueError) as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
