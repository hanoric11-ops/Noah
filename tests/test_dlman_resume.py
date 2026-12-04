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

