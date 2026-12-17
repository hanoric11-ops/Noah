"""Регрессионные тесты исправлений безопасности и лицензионного комплаенса."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_archmap_safe_extract_zip_blocks_zip_slip_symlink_and_bomb(tmp_path):
    from noah.actions.archmap import _safe_extract_zip

    # 1. Path traversal / Zip Slip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("repo/../../evil.txt", "pwn")
    buf.seek(0)
    with zipfile.ZipFile(buf, "r") as zf:
        with pytest.raises(ValueError, match="Path traversal|Опасный путь|Выход"):
            _safe_extract_zip(zf, str(tmp_path / "out1"))
    assert not (tmp_path / "evil.txt").exists()

    # 2. Absolute path
    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, "w") as zf:
        zf.writestr("/etc/passwd", "x")
    buf2.seek(0)
    with zipfile.ZipFile(buf2, "r") as zf:
        with pytest.raises(ValueError, match="Опасный путь"):
            _safe_extract_zip(zf, str(tmp_path / "out2"))

    # 3. Symlink entry
    buf3 = io.BytesIO()
    with zipfile.ZipFile(buf3, "w") as zf:
        zi = zipfile.ZipInfo("repo/sym")
        zi.external_attr = (0o120777 << 16)
        zf.writestr(zi, "/etc/passwd")
    buf3.seek(0)
    with zipfile.ZipFile(buf3, "r") as zf:
        with pytest.raises(ValueError, match="Символьная ссылка"):
            _safe_extract_zip(zf, str(tmp_path / "out3"))

    # 4. File count limit (zip bomb guard)
    buf4 = io.BytesIO()
    with zipfile.ZipFile(buf4, "w") as zf:
        for i in range(6):
            zf.writestr(f"repo/f{i}.txt", "ok")
    buf4.seek(0)
    with zipfile.ZipFile(buf4, "r") as zf:
        with pytest.raises(ValueError, match="слишком много файлов"):
            _safe_extract_zip(zf, str(tmp_path / "out4"), max_files=5)

    # 5. Valid archive extracts cleanly inside destination
    buf5 = io.BytesIO()
    with zipfile.ZipFile(buf5, "w") as zf:
        zf.writestr("repo/src/main.py", "print('ok')\n")
    buf5.seek(0)
    dest5 = tmp_path / "out5"
    with zipfile.ZipFile(buf5, "r") as zf:
        _safe_extract_zip(zf, str(dest5))
    assert (dest5 / "repo" / "src" / "main.py").read_text(encoding="utf-8") == "print('ok')\n"


def test_remote_appframe_sandbox_and_scoped_ptok_isolation(tmp_path, monkeypatch):
    import requests
    from noah.actions import appgen
    from noah.remote import RemoteServer, _derive_app_preview_token, _html_page
    from noah.remote.relay_client import verify_tunnel_client_auth

    master_tok = "master-secret-token-123"
    ptok = _derive_app_preview_token(master_tok)
    assert ptok and ptok != master_tok

    html = _html_page(master_tok)
    assert 'id="appFrame"' in html
    assert 'sandbox="allow-scripts allow-forms allow-modals"' in html
    assert "allow-same-origin" not in html
    assert "allow-top-navigation" not in html
    assert f"const APP_TOKEN = {json.dumps(ptok)}" in html
    assert "?ptok=" in html

    # verify_tunnel_client_auth: ptok only valid on /app/
    ok_app, code_app, _ = verify_tunnel_client_auth(
        path="/app/demo/index.html",
        query=f"ptok={ptok}",
        headers={},
        local_token=master_tok,
    )
    assert ok_app and code_app == 200
    for denied in ("/api/status", "/api/chat", "/v1/models", "/"):
        ok_d, code_d, _ = verify_tunnel_client_auth(
            path=denied,
            query=f"ptok={ptok}",
            headers={},
            local_token=master_tok,
        )
        assert not ok_d and code_d == 401

    # Scoped Noah API keys may traverse the relay on the exact OpenAI routes,
    # while the local server still performs its own authentication afterwards.
    from noah import api_keys
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "private_api_keys.json")
    relay_key_data = api_keys.create_key(
        "relay client", scopes=["models:read", "chat:complete"], models=["noah-local"]
    )
    relay_key = relay_key_data["key"]
    relay_key_id = relay_key_data["id"]
    api_headers = {"Authorization": f"Bearer {relay_key}"}
    ok_models, code_models, _ = verify_tunnel_client_auth(
        path="/v1/models", method="GET", query="", headers=api_headers,
        local_token=master_tok, trusted_devices=["only-phone"],
    )
    assert ok_models and code_models == 200
    ok_chat, code_chat, _ = verify_tunnel_client_auth(
        path="/v1/chat/completions", method="POST", query="", headers=api_headers,
        local_token=master_tok, trusted_devices=["only-phone"],
    )
    assert ok_chat and code_chat == 200
    scoped_path = f"/k/{relay_key_id}/v1/chat/completions"
    ok_scoped, code_scoped, _ = verify_tunnel_client_auth(
        path=scoped_path, method="POST", query="", headers=api_headers,
        local_token=master_tok, trusted_devices=["only-phone"],
    )
    assert ok_scoped and code_scoped == 200
    bad_scoped, code_bad_scoped, _ = verify_tunnel_client_auth(
        path=f"/k/{'0' * 32}/v1/chat/completions", method="POST", query="",
        headers=api_headers, local_token=master_tok,
    )
    assert not bad_scoped and code_bad_scoped == 401
    for path, method in (("/api/status", "GET"), ("/v1/chat/completions", "GET"),
                         ("/v1/models", "POST")):
        ok_api, code_api, _ = verify_tunnel_client_auth(
            path=path, method=method, query="", headers=api_headers,
            local_token=master_tok,
        )
        assert not ok_api and code_api == 401

    # Live RemoteServer check with real app files
    apps_root = tmp_path / "apps"
    demo = apps_root / "demo"
    demo.mkdir(parents=True)
    (demo / "index.html").write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="style.css"></head>'
        '<body><script src="app.js"></script></body></html>',
        encoding="utf-8",
    )
    (demo / "style.css").write_text("body{color:#fff}", encoding="utf-8")
    (demo / "app.js").write_text("console.log('ok');", encoding="utf-8")
    monkeypatch.setattr(appgen, "_apps_dir", lambda: str(apps_root))

    srv = RemoteServer(port=0, token=master_tok, relay_cfg={"enabled": False})
    monkeypatch.setattr(srv.state, "start", lambda: None)
    monkeypatch.setattr(srv.state, "stop", lambda: None)
    srv.start()
    try:
        base = f"http://127.0.0.1:{srv.port}"
        # ptok on /api/* must be rejected
        assert requests.get(f"{base}/api/status?ptok={ptok}", timeout=5).status_code == 401
        assert requests.post(f"{base}/api/chat?ptok={ptok}", json={"text": "hi"}, timeout=5).status_code == 401

        # ptok on /app/ succeeds, injects ptok into relative assets, sets security headers, omits master cookie
        r_idx = requests.get(f"{base}/app/demo/index.html?ptok={ptok}", timeout=5)
        assert r_idx.status_code == 200
        assert f"style.css?ptok={ptok}" in r_idx.text
        assert f"app.js?ptok={ptok}" in r_idx.text
        assert r_idx.headers.get("X-Content-Type-Options") == "nosniff"
        assert r_idx.headers.get("Referrer-Policy") == "no-referrer"
        assert "Content-Security-Policy" in r_idx.headers
        assert "noah_tok=" not in (r_idx.headers.get("Set-Cookie") or "")

        r_css = requests.get(f"{base}/app/demo/style.css?ptok={ptok}", timeout=5)
        assert r_css.status_code == 200 and "color:#fff" in r_css.text

        # Legacy ?token= + SameSite=Strict cookie flow stays intact
        sess = requests.Session()
        r_tok = sess.get(f"{base}/app/demo/index.html?token={master_tok}", timeout=5)
        assert r_tok.status_code == 200
        assert "noah_tok=" in (r_tok.headers.get("Set-Cookie") or "")
        assert "SameSite=Strict" in (r_tok.headers.get("Set-Cookie") or "")
        assert sess.get(f"{base}/app/demo/style.css", timeout=5).status_code == 200
    finally:
        srv.stop()


def test_android_manifest_and_webview_hardening():
    manifest = (ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert 'android:allowBackup="false"' in manifest

    activity = (
        ROOT / "android" / "app" / "src" / "main" / "java" / "ru" / "noah" / "mobile" / "MainActivity.java"
    ).read_text(encoding="utf-8")
    assert "setAllowFileAccess(false)" in activity
    assert "handler.proceed()" not in activity
    assert "handler.cancel()" in activity


def test_license_compliance_and_no_tracked_runtime():
    # Self-hosted Windows runners may check the worktree out under a different
    # service-account SID. Trust only this repository for this read-only query,
    # and tolerate localized/non-UTF8 Git diagnostics without losing the rc.
    out = subprocess.run(
        ["git", "-c", f"safe.directory={ROOT.resolve()}", "ls-files", "runtime/"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(ROOT), timeout=15,
    )
    assert out.returncode == 0, f"git ls-files failed: {out.stderr[:300]}"
    assert out.stdout.strip() == "", f"runtime/ must not be tracked in Git: {out.stdout[:200]}"
    assert "runtime/" in (ROOT / ".gitignore").read_text(encoding="utf-8")

    licenses_dir = ROOT / "LICENSES"
    for fname in (
        "Apache-2.0.txt",
        "LGPL-3.0.txt",
        "GPL-3.0.txt",
        "MIT.txt",
        "BSD-3-Clause.txt",
        "MPL-2.0.txt",
        "PSF-2.0.txt",
        "K-Dense-MIT-Notice.txt",
        "NVIDIA-NeMo-Helix-Notice.txt",
        "dev-3.0-Notice.txt",
        "VRM-Public-License-1.0-Notice.txt",
        "VRoid-AvatarSample-Notice.txt",
    ):
        p = licenses_dir / fname
        assert p.is_file() and p.stat().st_size > 100, f"missing or empty license file: {p}"

    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "**fpdf2** — **GNU Lesser General Public License v3 (LGPL-3.0-only)**" in notices
    assert "**certifi** — **Mozilla Public License 2.0 (MPL-2.0)**" in notices
    assert "**BlueTTS (`blue-onnx`)** — MIT License" in notices
    assert "**RUAccent (`ruaccent`)** — MIT License" in notices
    assert "VRoid Studio Sample Model License" in notices
    assert "не является CC0" in notices
    assert "не включены" in notices

    # Bundled risky VRoid Sample binaries and derived previews must NOT ship out of the box
    models_dir = ROOT / "noah" / "ui" / "web3d" / "models"
    for forbidden in (
        models_dir / "sample-a.vrm",
        models_dir / "sample-c.vrm",
        models_dir / "previews" / "anime-girl.png",
        models_dir / "previews" / "anime-boy.png",
    ):
        assert not forbidden.exists(), f"VRoid Sample asset must not be bundled out of the box: {forbidden}"

    # LICENSE must permit personal non-commercial modification while requiring Noah attribution
    lic_txt = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "модификацию" in lic_txt and "modify the source code" in lic_txt
    assert "https://github.com/hanoric11-ops/Noah" in lic_txt
    assert "@hanoric1" in lic_txt
    assert "Copyright (c) 2026 Noah" in lic_txt
    assert "SaaS" in lic_txt and "категорически запрещается" in lic_txt

    from scripts import build_exe as be
    cmd, _, _ = be.prepare_build_inputs()
    assert "--onedir" in cmd and "--onefile" not in cmd
    idx_ex = [i for i, v in enumerate(cmd) if v == "--exclude-module"]
    assert any(cmd[i + 1] == "av" for i in idx_ex if i + 1 < len(cmd))
    assert any("LICENSES" in v for v in cmd)
    be._clean_artifacts()


def test_optional_vroid_avatars_downloaded_only_on_user_choice(tmp_path, monkeypatch):
    """VRoid Sample модели не встроены из коробки и скачиваются Ноем только по выбору пользователя."""
    import ast
    import shutil
    import threading
    from noah import dlman
    from noah.actions.avatar import avatar_select
    from noah.ui import avatar_lib as alib

    av_dir = tmp_path / "avatars"
    av_dir.mkdir(parents=True)
    monkeypatch.setattr(alib, "AVATARS_DIR", av_dir)
    monkeypatch.setattr(alib, "MANIFEST_FILE", av_dir / "manifest.json")

    for style in ("anime-girl", "anime-boy"):
        assert not alib.is_builtin(style)
        assert style in alib.ONLINE_OPENSOURCE_MODELS
        assert not alib.model_ready(style)
        assert not alib.style_ready(style)

    # Without install=True, selecting does not touch network or files
    msg_no = avatar_select("anime-girl", install=False)
    assert "ещё не скачана" in msg_no
    assert not alib.model_ready("anime-girl")

    # Simulate user-triggered download via dlman -> VRM copied from aria-vrm1.vrm
    sample_vrm = ROOT / "noah" / "ui" / "web3d" / "models" / "aria-vrm1.vrm"
    fetched: list[str] = []

    def _fake_download(key, url, dst, **_kw):
        fetched.append(url)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample_vrm, dst)
        return dst

    monkeypatch.setattr(dlman, "download", _fake_download)
    msg_ok = avatar_select("anime-girl", install=True)
    assert "активирован" in msg_ok
    assert fetched == [alib.ONLINE_OPENSOURCE_MODELS["anime-girl"]["url"]]
    assert alib.model_ready("anime-girl")
    assert alib.resolve_3d_model_path("anime-girl") == av_dir / "anime-girl.vrm"
    assert alib.active_style() == "anime-girl"

    # Extract and execute real ControlPanel._avatar_install without needing libGL.so.1
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    tree = ast.parse(panel_src)
    fn_node = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_avatar_install":
            fn_node = node
            break
    assert fn_node is not None
    mod_ast = ast.Module(body=[fn_node], type_ignores=[])
    ast.fix_missing_locations(mod_ast)

    class _Btn:
        def setEnabled(self, _v): pass
        def setText(self, _t): pass

    class _Sig:
        def __init__(self):
            self.payloads = []
        def emit(self, p):
            self.payloads.append(p)

    class _FakeThread:
        def __init__(self, target, daemon=True, name=""):
            self._target = target
        def start(self):
            self._target()

    monkeypatch.setattr(threading, "Thread", _FakeThread)
    monkeypatch.setattr(alib, "run_render_sprites", lambda **_kw: False)

    ns = {"alib": alib, "APP_NAME": "Noah", "threading": threading}
    exec(compile(mod_ast, "noah/ui/panel.py", "exec"), ns)
    avatar_install_fn = ns["_avatar_install"]

    fake_panel = type("P", (), {})()
    fake_panel.btn_avatar_install = _Btn()
    fake_panel.avatar_install_done = _Sig()
    fake_panel._toast = lambda *_a: None
    fake_panel._show_banner = lambda *_a: None
    avatar_install_fn(fake_panel, explicit_style="anime-boy")
    assert len(fake_panel.avatar_install_done.payloads) == 1
    st, _nm, _p_ok, m_ok, _s_ok, err = fake_panel.avatar_install_done.payloads[0]
    assert st == "anime-boy" and m_ok is True and err == ""
    assert alib.model_ready("anime-boy")


def test_voice_engine_av_stub_allows_faster_whisper_without_av(tmp_path):
    """Проверка импорта faster_whisper в изолированной среде без PyAV (av)."""
    fake_pkg = tmp_path / "faster_whisper"
    fake_pkg.mkdir()
    (fake_pkg / "__init__.py").write_text(
        "import av\nWhisperModel = object\n",
        encoding="utf-8",
    )
    code = (
        f"import sys; sys.path.insert(0, {str(tmp_path)!r}); "
        "import noah.voice_engine as ve; "
        "assert ve.faster_whisper is not None; "
        "assert hasattr(sys.modules['av'], 'error')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, cwd=str(ROOT), timeout=30,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout

