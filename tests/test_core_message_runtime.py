"""Tests for complete user-requested file reads in non-chat messages."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace


def test_file_read_returns_content_beyond_legacy_five_thousand_character_cap(tmp_path):
    from noah.core_message_runtime import process_non_chat_message

    expected = "complete-file-content " * 600
    path = tmp_path / "large.txt"
    path.write_text(expected, encoding="utf-8")

    result = process_non_chat_message(
        SimpleNamespace(),
        {"type": "file"},
        "file",
        {"action": "read", "path": str(path)},
        None,
        None,
        True,
        journal_log=lambda *_args, **_kwargs: None,
        path_class=Path,
        datetime_module=datetime,
        clip_store_class=object,
        screen_reader=lambda *_args, **_kwargs: "",
    )

    assert result["status"] == "ok"
    assert result["content"] == expected
    assert len(result["content"]) > 5_000
