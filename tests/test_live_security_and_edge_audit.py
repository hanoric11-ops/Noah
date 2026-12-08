"""Регрессионные тесты по результатам живого аудита безопасности и пограничных случаев."""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _http_json(url: str, *, method: str = "GET", headers: dict | None = None, payload: dict | None = None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}
        return int(e.code), data


def test_remote_strict_confirm_and_bad_types(tmp_path, monkeypatch):
    import noah.paths as pmod
    import noah.remote as rem
    from noah.remote import RemoteServer, _strict_bool

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    pmod.set_data_dir_override(str(tmp_path))
    try:
        assert _strict_bool("false") is False
        assert _strict_bool("0") is False
        assert _strict_bool("no") is False
        assert _strict_bool("off") is False
        assert _strict_bool("") is False
        assert _strict_bool([]) is False
        assert _strict_bool("true") is True
        assert _strict_bool(True) is True

        tok = "audit_strict_tok_123"
        srv = RemoteServer(port=0, bus_url="ws://127.0.0.1:1", token=tok)
        srv.start()
        try:
            base = f"http://127.0.0.1:{srv.port}"
            hdr = {"X-Noah-Token": tok}

            # 1. Строковый "false"/"0"/"no" не обходит подтверждение опасных действий
            for bad_conf in ("false", "0", "no", "", []):
                code, data = _http_json(
                    f"{base}/api/action",
                    method="POST",
                    headers=hdr,
                    payload={"name": "sandbox_python", "args": {"code": "print('PWNED')"}, "confirmed": bad_conf},
                )
                assert code == 200
                txt = str(data.get("result") or "")
                assert "PWNED" not in txt
                assert "подтвержд" in txt.lower()

            # 2. Не-dict args, плохой seq/total, плохой sync_wait_s -> чистый HTTP 400 вместо падения сокета
            c1, d1 = _http_json(
                f"{base}/api/action",
                method="POST",
                headers=hdr,
                payload={"name": "sandbox_python", "args": ["bad"], "confirmed": False},
            )
            assert c1 == 400 and d1.get("ok") is False

            c2, d2 = _http_json(
                f"{base}/api/share/chunk",
                method="POST",
                headers=hdr,
                payload={"upload_id": "u1", "name": "a.txt", "seq": "abc", "total": 1, "data_b64": "YQ=="},
            )
            assert c2 == 400 and d2.get("ok") is False

            c3, d3 = _http_json(
                f"{base}/api/heavy",
                method="POST",
                headers=hdr,
                payload={"kind": "app", "prompt": "x", "sync_wait_s": "not_float"},
            )
            assert c3 == 400 and d3.get("ok") is False

            # 3. PairDrop отклоняет Windows-зарезервированные имена и null-byte
            for bad_name in ("CON.txt", "NUL", "COM1.md", "evil\x00.txt"):
                c4, d4 = _http_json(
                    f"{base}/api/share/upload",
                    method="POST",
                    headers=hdr,
                    payload={"name": bad_name, "text": "payload"},
                )
                assert c4 == 400 and d4.get("ok") is False

            # 4. Office save -> open по возвращённому пути работает, а traversal вне office/ блокируется
            c5, d5 = _http_json(
                f"{base}/api/office/save",
                method="POST",
                headers=hdr,
                payload={"name": "audit_doc.txt", "text": "Обычная заметка"},
            )
            assert c5 == 200 and d5.get("ok") is True
            c6, d6 = _http_json(
                f"{base}/api/office/open?path=" + urllib.parse.quote(str(d5["path"])),
                headers=hdr,
            )
            assert c6 == 200 and d6.get("ok") is True and "Обычная заметка" in str(d6.get("text"))
            c7, d7 = _http_json(
                f"{base}/api/office/open?path=" + urllib.parse.quote("/etc/passwd"),
                headers=hdr,
            )
            assert c7 == 200 and d7.get("ok") is False

            # 5. В HTML PWA нет сырой инъекции trigger через innerHTML
            assert "sp.innerHTML = '<span>'" not in rem._html_page(tok)
        finally:
            srv.stop()
    finally:
        pmod.set_data_dir_override(None)


def test_files_forbidden_write_resolves_dotdot_and_rename_guard(tmp_path):
    from noah.actions import files as fl

    assert fl._is_forbidden_write(Path("/tmp/../etc/passwd")) is True
    assert fl._is_forbidden_write(Path("C:\\Users\\user\\..\\..\\Windows\\System32\\evil.dll")) is True
    res = fl.write_text_file("/tmp/../etc/noah_probe_forbidden.txt", "evil")
    assert "запрет" in res.lower()

    f = tmp_path / "sample.txt"
    f.write_text("ok", encoding="utf-8")
    for bad in ("", ".", "..", "a/b.txt", "a\\b.txt", "a\x00b.txt"):
        out = fl.rename_file(str(f), bad)
        assert "некоррект" in out.lower() or "слэш" in out.lower()
    assert f.exists()


def test_companion_life_handles_clock_rollback(tmp_path):
    from noah.companion_life import CompanionLifeConfig, CompanionLifeEngine

    eng = CompanionLifeEngine(
        tmp_path,
        profile="rollback_tester",
        config=CompanionLifeConfig(
            enabled=True,
            break_interval_min=60,
            min_cooldown_min=5,
            daily_limit=10,
            quiet_start_hour=23,
            quiet_end_hour=7,
        ),
    )
    # Имитируем состояние из "будущего" (перевод часов назад / утренний тест)
    eng._state["last_break_ts"] = datetime(2026, 12, 8, 18, 0, 0).timestamp()
    t1 = datetime(2026, 12, 8, 9, 15, 0).timestamp()
    eng.evaluate(now_ts=t1, local_hour=9)
    t2 = t1 + 130 * 60
    ev = eng.evaluate(now_ts=t2, local_hour=11)
    assert ev is not None and ev["kind"] == "break_reminder"


def test_supervisor_resolved_ips_respects_timeout():
    from noah import supervisor as sup

    t0 = time.monotonic()
    ips = sup.resolved_allowed_ips(timeout_s=0.6)
    elapsed = time.monotonic() - t0
    assert "127.0.0.1" in ips and "::1" in ips
    assert elapsed < 3.0
