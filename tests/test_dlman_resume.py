"""Тесты докачки HTTP Range и повторов в менеджере загрузок noah/dlman.py."""
from __future__ import annotations

import http.client
import io
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

import pytest

from noah import dlman
from noah.paths import set_data_dir_override


class _FakeResp:
    def __init__(self, body: bytes, *, status: int = 200, headers: dict[str, str] | None = None):
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = dict(headers or {})

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_dlman_range_resume_after_partial_drop(tmp_path: Path, monkeypatch):
    """Обрыв середины потока сохраняет .part и докачивает с Range: bytes=<offset>-."""
    set_data_dir_override(str(tmp_path))
    payload = b"0123456789ABCDEF" * 16
    total = len(payload)
    seen_ranges: list[str | None] = []
    calls = {"n": 0}

    def fake_urlopen(req, timeout=120):
        calls["n"] += 1
        seen_ranges.append(req.headers.get("Range"))
        if calls["n"] == 1:
            # Отдаём только первые 64 байта при Content-Length=256 (имитация обрыва)
            return _FakeResp(payload[:64], status=200, headers={"Content-Length": str(total)})
        # Второй запрос должен прийти с Range: bytes=64-
        return _FakeResp(
            payload[64:],
            status=206,
            headers={
                "Content-Length": str(total - 64),
                "Content-Range": f"bytes 64-{total - 1}/{total}",
            },
        )

    monkeypatch.setattr(dlman, "urlopen", fake_urlopen)
    monkeypatch.setattr(dlman.time, "sleep", lambda _s: None)

    dst = tmp_path / "model.gguf"
    seen_progress: list[tuple[float, str]] = []
    out = dlman.download(
        "test:resume",
        "https://example.test/m.gguf",
        dst,
        min_size=100,
        progress=lambda p, n: seen_progress.append((p, n)),
    )
    assert out == dst
    assert seen_progress and seen_progress[-1][0] == 1.0
    assert dst.read_bytes() == payload
    assert not dst.with_name("model.gguf.part").exists()
    assert seen_ranges == [None, "bytes=64-"]
    assert dlman.entry("test:resume")["status"] == "done"


def test_dlman_416_already_complete_finalizes_part(tmp_path: Path, monkeypatch):
    """Если .part уже равен общему размеру и сервер ответил 416 — финализируем без перекачки."""
    set_data_dir_override(str(tmp_path))
    payload = b"COMPLETE_DATA_BLOCK"
    dst = tmp_path / "done.gguf"
    part = dst.with_name("done.gguf.part")
    part.write_bytes(payload)

    def fake_urlopen(req, timeout=120):
        hdrs = Message()
        hdrs["Content-Range"] = f"bytes */{len(payload)}"
        raise HTTPError(req.full_url, 416, "Range Not Satisfiable", hdrs, None)

    monkeypatch.setattr(dlman, "urlopen", fake_urlopen)
    out = dlman.download("test:416", "https://example.test/d.gguf", dst, min_size=5)
    assert out.read_bytes() == payload
    assert not part.exists()


def test_dlman_404_cleans_part_and_raises(tmp_path: Path, monkeypatch):
    """Постоянная ошибка 404 удаляет .part и бросает RuntimeError."""
    set_data_dir_override(str(tmp_path))
    dst = tmp_path / "missing.gguf"
    part = dst.with_name("missing.gguf.part")
    part.write_bytes(b"stale")

    def fake_urlopen(req, timeout=120):
        raise HTTPError(req.full_url, 404, "Not Found", Message(), None)

    monkeypatch.setattr(dlman, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError, match="не удалось скачать"):
        dlman.download("test:404", "https://example.test/x.gguf", dst, min_size=5)
    assert not part.exists()
    assert dlman.entry("test:404")["status"] == "error"


def test_dlman_incomplete_read_retries_with_range(tmp_path: Path, monkeypatch):
    """Исключение http.client.IncompleteRead сохраняет .part и докачивается через Range."""
    set_data_dir_override(str(tmp_path))
    payload = b"ABCD" * 32
    total = len(payload)
    calls = {"n": 0}

    class _DropResp:
        status = 200
        headers = {"Content-Length": str(total)}

        def __init__(self):
            self._once = False

        def read(self, _n: int = -1) -> bytes:
            if not self._once:
                self._once = True
                return payload[:32]
            raise http.client.IncompleteRead(payload[:32], total - 32)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            return _DropResp()
        assert req.headers.get("Range") == "bytes=32-"
        return _FakeResp(
            payload[32:],
            status=206,
            headers={"Content-Length": str(total - 32), "Content-Range": f"bytes 32-{total - 1}/{total}"},
        )

    monkeypatch.setattr(dlman, "urlopen", fake_urlopen)
    monkeypatch.setattr(dlman.time, "sleep", lambda _s: None)

    dst = tmp_path / "inc.gguf"
    out = dlman.download("test:inc", "https://example.test/inc.gguf", dst, min_size=64)
    assert out.read_bytes() == payload



def test_required_scan_happens_before_release(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    try:
        out = tmp_path / 'project.zip'
        monkeypatch.setattr(dlman, 'urlopen', lambda *a, **k: _FakeResp(b'fixture'))
        def blocked(path):
            assert path.name == 'project.zip.part'
            assert path.read_bytes() == b'fixture'
            assert not out.exists()
            raise RuntimeError('scan rejected')
        monkeypatch.setattr('noah.web_read_safety.require_local_scan', blocked)
        with pytest.raises(RuntimeError, match='scan rejected'):
            dlman.download('test:scan', 'https://example.test/project.zip', out,
                           scan_required=True, public_read=True)
        assert not out.exists()
        assert not out.with_suffix('.zip.part').exists()
    finally:
        set_data_dir_override(None)


def test_public_download_rejects_oversize_header_without_opening_output(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    try:
        out = tmp_path / 'too-large.zip'
        response = _FakeResp(b'fixture', headers={'Content-Length': str(257 * (1 << 20))})
        monkeypatch.setattr(dlman, 'urlopen', lambda *a, **k: response)
        with pytest.raises(RuntimeError, match='256 МиБ'):
            dlman.download('test:large', 'https://example.test/project.zip', out,
                           public_read=True, scan_required=True)
        assert not out.exists()
        assert not out.with_suffix('.zip.part').exists()
    finally:
        set_data_dir_override(None)


def test_expected_digest_checked_before_scan_and_release(tmp_path, monkeypatch):
    import hashlib
    set_data_dir_override(str(tmp_path))
    try:
        payload = b'fixture archive bytes'
        digest = hashlib.sha256(payload).hexdigest()
        dst = tmp_path / 'payload.zip'
        calls = []
        monkeypatch.setattr(dlman, 'urlopen', lambda *a, **k: _FakeResp(payload))
        monkeypatch.setattr('noah.web_read_safety.require_local_scan', lambda part: calls.append(part.read_bytes()))
        opts = {'scan_required': True, 'public_read': True, 'max_retries': 1}
        with pytest.raises(RuntimeError, match='SHA-256 не совпала'):
            dlman.download('test:digest', 'https://example.test/payload.zip', dst, expected_sha256='0' * 64, **opts)
        assert not dst.exists() and not dst.with_suffix('.zip.part').exists() and not calls
        assert dlman.download('test:digest', 'https://example.test/payload.zip', dst,
                              expected_sha256=digest.upper(), **opts).read_bytes() == payload
        assert calls == [payload]
        dst.write_bytes(b'changed on disk')
        with pytest.raises(RuntimeError, match='SHA-256 не совпала'):
            dlman.download('test:digest', 'https://example.test/payload.zip', dst, expected_sha256=digest, **opts)
        assert calls == [payload]
    finally:
        set_data_dir_override(None)


def test_digest_validation_precedes_local_side_effects(tmp_path):
    dst = tmp_path / 'not_created' / 'out.zip'
    with pytest.raises(ValueError, match='64'):
        dlman.download('test:invalid-digest', 'https://example.test/out.zip', dst, expected_sha256='invalid')
    assert not dst.parent.exists()
