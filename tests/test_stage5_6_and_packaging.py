"""Тесты Этапов 5–6, frozen .exe ресурсов и коммерческой упаковки."""
from __future__ import annotations

import ast
import hashlib
import hmac
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_version_sync():
    from noah import __version__

    vtxt = (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()
    assert vtxt == __version__
    gradle_txt = (ROOT / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
    assert 'versionName rootProject.file("VERSION.txt")' in gradle_txt
    assert (ROOT / "android" / "VERSION.txt").read_text(encoding="utf-8").strip() == "1.0.1"


def test_frozen_config_and_skills_resolution(tmp_path, monkeypatch):
    from noah import config as cfgmod
    from noah import paths as pathsmod
    from noah import skills as skillsmod

    res_dir = tmp_path / "meipass"
    ro_dir = tmp_path / "program_files"
    data_dir = tmp_path / "appdata"
    (res_dir / "docs" / "skills" / "frozen-skill").mkdir(parents=True)
    (res_dir / "docs" / "skills" / "frozen-skill" / "SKILL.md").write_text(
        "---\nname: frozen-skill\ndescription: Навык из _MEIPASS\n---\nИнструкция.\n",
        encoding="utf-8",
    )
    (res_dir / "config.default.json").write_text(
        json.dumps({"hub_port": 8799, "user_name": ""}, ensure_ascii=False),
        encoding="utf-8",
    )

    monkeypatch.setattr(cfgmod, "BASE_DIR", ro_dir)
    monkeypatch.setattr(cfgmod, "RESOURCE_DIR", res_dir)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", ro_dir / "config.json")
    monkeypatch.setattr(cfgmod, "_DEFAULT_CONFIG_PATH", ro_dir / "config.json")
    monkeypatch.setattr(cfgmod, "app_data_dir", lambda: data_dir)

    loaded = cfgmod.load()
    assert loaded["hub_port"] == 8799

    monkeypatch.setattr(skillsmod, "BASE_DIR", ro_dir)
    monkeypatch.setattr(skillsmod, "RESOURCE_DIR", res_dir)
    monkeypatch.setattr(pathsmod, "app_data_dir", lambda: data_dir)
    reg = skillsmod.SkillRegistry()
    sk = reg.get_skill("frozen-skill")
    assert sk is not None and sk["description"] == "Навык из _MEIPASS"


def test_build_exe_dry_run_and_vsversioninfo():
    from noah import __version__
    from scripts import build_exe as be

    ver_txt = be._render_vs_version_info(__version__)
    ast.parse(ver_txt)
    assert "ProductVersion" in ver_txt
    parts = [int(x) for x in __version__.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    assert f"({parts[0]}, {parts[1]}, {parts[2]}, 0)" in ver_txt

    cmd, ver_file, cfg_default = be.prepare_build_inputs(console=False)
    try:
        assert "--windowed" in cmd
        assert "--icon" in cmd
        assert any(arg.endswith(f"docs/skills{be.os.pathsep}docs/skills") for arg in cmd)
        assert not any(arg.endswith(f"docs/skills{be.os.pathsep}.") for arg in cmd)
        assert ver_file.is_file()
        assert cfg_default.is_file()
        cfg = json.loads(cfg_default.read_text(encoding="utf-8"))
        assert cfg["brains"]["cloud"]["api_key"] == ""
        assert cfg["user_name"] == ""
        assert cfg["profiles"]["known"] == ["default"]

        iss = be.write_installer_script(__version__)
        assert iss.is_file()
        iss_body = iss.read_text(encoding="utf-8")
        assert f"Noah-Setup-v{__version__}" in iss_body
        assert "PrivilegesRequired=lowest" in iss_body

        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_exe.py"), "--dry-run"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(ROOT),
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        assert "Dry-run сборки готов" in proc.stdout
    finally:
        be._clean_artifacts()


def test_prepare_release_sanitize_and_pack(tmp_path):
    from scripts import prepare_release as pr

    dirty = {
        "user_name": "СекретныйИван",
        "user_city": "Москва",
        "brains": {
            "models_dir": "D:\\Private\\Models",
            "cloud": {"api_key": "sk-secret-1234567890123456"},
        },
        "profiles": {
            "active": "ivan",
            "known": ["default", "ivan"],
            "data": {"ivan": {"user_name": "Иван", "user_city": "Москва"}},
        },
        "telegram": {"bot_token": "12345:secret_token", "chat_id": "999999"},
    }
    clean = pr.sanitize_commercial_config(dirty)
    assert clean["user_name"] == ""
    assert clean["user_city"] == ""
    assert clean["brains"]["models_dir"] == ""
    assert clean["brains"]["cloud"]["api_key"] == ""
    assert clean["telegram"]["bot_token"] == ""
    assert clean["telegram"]["chat_id"] == ""
    assert clean["profiles"]["known"] == ["default"]

    zpath, sums_path, cnt = pr.pack_portable_release(out_dir=tmp_path)
    assert zpath.is_file() and sums_path.is_file()
    assert cnt >= 200
    expected_sha = hashlib.sha256(zpath.read_bytes()).hexdigest()
    assert expected_sha in sums_path.read_text(encoding="utf-8")

    with zipfile.ZipFile(zpath, "r") as zf:
        names = zf.namelist()
        cfg_entries = [n for n in names if n.endswith("/config.json")]
        assert len(cfg_entries) == 1
        assert any(n.endswith("/docs/skills/ai-job-search/SKILL.md") for n in names)
        assert not any("/.git/" in n or "/data/" in n or n.endswith(".pyc") for n in names)
        assert not any(n.endswith("downloads.json") or n.endswith("hwprobe.json") for n in names)


def test_payments_and_appgen_store(tmp_path):
    from noah.actions import execute
    from noah.paths import set_data_dir_override
    from noah.payments import create_platega_order, payment_widget_html, verify_platega_webhook

    set_data_dir_override(str(tmp_path))

    bad_amt = create_platega_order("Подписка", -5)
    assert not bad_amt["ok"]

    bad_dlp = create_platega_order("Ключ sk-1234567890abcdefghijklmnop", 100)
    assert not bad_dlp["ok"]

    order = create_platega_order("<Pro> Доступ", 1490.5, order_id="inv_42", currency="RUB", merchant_id="m_1")
    assert order["ok"]
    assert "https://platega.com/pay?" in order["checkout_url"]
    widget = payment_widget_html(order)
    assert "&lt;Pro&gt;" in widget and "<Pro>" not in widget

    secret = "whsec_test_key_123"
    body = {"order_id": "inv_42", "status": "paid"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    assert verify_platega_webhook(body, sig, secret)
    assert verify_platega_webhook(raw, f"sha256={sig}", secret)
    assert not verify_platega_webhook(raw, "0" * 64, secret)
    assert not verify_platega_webhook(body, sig, "wrong_secret")

    out_store = execute("appgen_generate", {"name": "ShopDemo", "kind": "web", "template": "store"})
    assert "шаблон: store" in out_store
    idx_html = (tmp_path / "apps" / "shopdemo" / "index.html").read_text(encoding="utf-8")
    assert "platega-checkout" in idx_html

    snip = execute("appgen_payment_snippet", {"title": "Курс Python", "amount": 2500})
    assert "https://platega.com/pay?" in snip


def test_model_optimizer_plan_and_quantize_guard(tmp_path, monkeypatch):
    from noah import model_optimizer as mo
    from noah.actions import execute
    from noah.paths import set_data_dir_override

    set_data_dir_override(str(tmp_path))

    rec_4b = mo.recommend_quant_for_vram(params_b=4.0, vram_gb=5.5, ctx=4096)
    assert rec_4b["fits_full_gpu"] is True
    assert rec_4b["recommended"]["quant"] in ("Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0")
    assert rec_4b["recommended"]["total_vram_gb"] <= 5.5

    rec_27b = mo.recommend_quant_for_vram(params_b=27.0, vram_gb=5.5, ctx=4096)
    assert rec_27b["fits_full_gpu"] is False
    assert rec_27b["recommended"]["quant"] == "Q2_K"
    assert 15 <= rec_27b["est_gpu_offload_pct"] < 100

    plan_msg = execute("models_quant_plan", {"params_b": 4.0, "vram_gb": 5.5})
    assert "План квантования GGUF" in plan_msg

    ok_trav, msg_trav = mo.quantize_gguf("../escape.gguf", quant="Q4_K_M")
    assert not ok_trav and ".." in msg_trav

    models_d = tmp_path / "models"
    models_d.mkdir(parents=True, exist_ok=True)
    src_gguf = models_d / "demo.gguf"
    src_gguf.write_bytes(b"GGUF")
    monkeypatch.setattr(mo, "_allowed_models_roots", lambda: [models_d.resolve()])
    monkeypatch.setattr(mo, "find_quantize_binary", lambda: None)
    ok_nobin, msg_nobin = mo.quantize_gguf(str(src_gguf), quant="Q4_K_M")
    assert not ok_nobin and "llama-quantize" in msg_nobin

    fake_bin = tmp_path / "llama-quantize"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(mo, "find_quantize_binary", lambda: fake_bin)

    def _fake_run(cmd, **_kwargs):
        Path(cmd[2]).write_bytes(b"GGUF_Q4")
        return subprocess.CompletedProcess(cmd, 0, stdout="done", stderr="")

    monkeypatch.setattr(mo.subprocess, "run", _fake_run)
    msg_act = execute("models_quantize", {"input_path": str(src_gguf), "quant": "Q4_K_M"})
    assert "Квантование Q4_K_M готово" in msg_act
    assert (models_d / "demo-Q4_K_M.gguf").is_file()


def test_exo_cluster_security_and_dispatch(monkeypatch):
    import requests
    from noah import exo_cluster as exo
    from noah.actions import execute

    monkeypatch.setattr(
        exo,
        "load_config",
        lambda: {"brains": {"exo": {"enabled": True, "nodes": ["http://127.0.0.1:52415"]}}},
    )

    assert exo.is_safe_exo_url("http://127.0.0.1:52415")
    assert exo.is_safe_exo_url("http://192.168.1.40:52415")
    assert not exo.is_safe_exo_url("https://evil.example.org/v1")
    assert not exo.is_safe_exo_url("file:///etc/passwd")
    assert not exo.is_safe_exo_url("http://user:secret@127.0.0.1:52415")
    assert not exo.is_safe_exo_url("http://127.0.0.1:52415/?token=secret")
    assert not exo.is_safe_exo_url("http://127.0.0.1:99999")
    assert not exo.is_safe_exo_url("https://exo-node.local:52415")
    assert not exo.is_safe_exo_url("https://allowed-public-host.example:52415")

    class _FakeResp:
        def __init__(self, code, data):
            self.status_code = code
            self._data = data
            self.content = json.dumps(data).encode("utf-8")
            self.text = json.dumps(data)
            self.headers = {"Content-Length": str(len(self.content))}

        def iter_content(self, chunk_size=65536):
            yield self.content

        def close(self):
            pass

        def json(self):
            return self._data

    monkeypatch.setattr(
        requests,
        "get",
        lambda url, timeout=0.8, allow_redirects=True, headers=None, stream=False: _FakeResp(200, {"data": [{"id": "qwen3-4b-exo"}]}),
    )
    monkeypatch.setattr(
        requests,
        "post",
        lambda url, json=None, timeout=30.0, allow_redirects=True, headers=None, stream=False: _FakeResp(
            200, {"choices": [{"message": {"content": "Ответ от LAN-кластера"}}]}
        ),
    )

    st_msg = execute("exo_status", {})
    assert "онлайн 1 из 1" in st_msg and "qwen3-4b-exo" in st_msg

    # DLP блокирует отправку карточного номера / ключа
    ok_dlp, msg_dlp = exo.dispatch_exo_task("карта 4276 3800 1234 5678")
    assert not ok_dlp and "DLP" in msg_dlp

    out_msg = execute("exo_dispatch", {"prompt": "Посчитай 2+2"})
    assert "Ответ от LAN-кластера" in out_msg


def test_exo_disabled_fails_closed_without_network(monkeypatch):
    import requests
    from noah import exo_cluster as exo

    monkeypatch.setattr(
        exo,
        "load_config",
        lambda: {"brains": {"exo": {"enabled": False, "nodes": ["http://192.168.1.40:52415"]}}},
    )

    def _unexpected_request(*_args, **_kwargs):
        raise AssertionError("disabled Exo must not make network requests")

    monkeypatch.setattr(requests, "get", _unexpected_request)
    monkeypatch.setattr(requests, "post", _unexpected_request)
    assert exo.configured_exo_nodes() == []
    assert exo.probe_exo_cluster() == {"enabled": False, "total": 0, "online": 0, "nodes": []}
    ok, message = exo.dispatch_exo_task("hello")
    assert not ok and "выключен" in message


def test_exo_remote_nodes_require_https_and_bearer_auth(monkeypatch):
    import requests
    from noah import exo_cluster as exo

    cfg = {
        "brains": {
            "exo": {
                "enabled": True,
                "nodes": ["http://192.168.1.40:52415"],
                "api_key": "",
            }
        }
    }
    monkeypatch.setattr(exo, "load_config", lambda: cfg)
    assert exo.configured_exo_nodes() == []
    ok, message = exo.dispatch_exo_task("hello", node="http://192.168.1.40:52415")
    assert not ok and "HTTPS" in message

    cfg["brains"]["exo"]["nodes"] = ["https://192.168.1.40:52415"]
    cfg["brains"]["exo"]["api_key"] = "node-secret"
    assert exo.configured_exo_nodes() == ["https://192.168.1.40:52415"]
    ok, message = exo.dispatch_exo_task(
        "hello", node="https://192.168.1.41:52415"
    )
    assert not ok and "настроенный список" in message
    captured = {}

    class _Response:
        status_code = 200
        content = b'{"choices":[{"message":{"content":"ok"}}]}'
        text = "ok"
        headers = {"Content-Length": str(len(content))}

        def iter_content(self, chunk_size=65536):
            yield self.content

        def close(self):
            pass

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ok"}}]}

    def _post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(requests, "post", _post)
    ok, result = exo.dispatch_exo_task("hello", node="https://192.168.1.40:52415")
    assert ok and result.endswith("ok")
    assert captured["allow_redirects"] is False
    assert captured["headers"] == {"Authorization": "Bearer node-secret"}


def test_exo_response_body_is_bounded_and_closed():
    from noah import exo_cluster as exo

    class _OversizedResponse:
        headers = {"Content-Length": str(exo.MAX_EXO_RESPONSE_BYTES + 1)}
        closed = False

        def iter_content(self, chunk_size=65536):
            raise AssertionError("oversized Content-Length must be rejected before reading")

        def close(self):
            self.closed = True

    response = _OversizedResponse()
    try:
        exo._read_response_bounded(response)
    except ValueError as exc:
        assert "limit" in str(exc)
    else:
        raise AssertionError("oversized response should be rejected")
    assert response.closed


def test_panel_actions_filter_and_quick_tiles():
    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    assert "self.actions_filter" in src
    assert "def _filter_actions_list" in src
    assert '"name": "job_search", "args": {"action": "status"}' in src
    assert '"name": "cleanup_status"' in src
