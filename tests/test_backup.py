"""Пункт дипсику №9: бэкапы (лимит-5/ротация/восстановление/секреты §15)."""
import json

from noah import backup


def _make_base(tmp_path):
    base = tmp_path / "proj"
    (base / "data").mkdir(parents=True)
    # config.json с секретами (§15)
    (base / "config.json").write_text(json.dumps(
        {"api_key": "SECRET123", "security": {"api_key": "SECRET456"},
         "brains": {"vt_token": "VT-KEY"}}), encoding="utf-8")
    (base / "data" / "chat.db").write_text("chat", encoding="utf-8")
    return base


def test_backup_creates_and_lists(tmp_path):
    base = _make_base(tmp_path)
    out = backup.create_backup(base, tag="t")
    assert out.is_file()
    lst = backup.list_backups(base)
    assert any(b["name"] for b in lst)


def test_backup_sanitizes_secrets(tmp_path):
    """§15: в бэкапе config.json не содержится plaintext API-ключей."""
    base = _make_base(tmp_path)
    out = backup.create_backup(base, tag="secret")
    import zipfile
    with zipfile.ZipFile(out) as zf:
        raw = zf.read("config.json").decode("utf-8", "replace")
    assert "SECRET123" not in raw
    assert "SECRET456" not in raw
    assert "VT-KEY" not in raw
    cfg = json.loads(raw)
    # Несекретные значения остались
    assert isinstance(cfg, dict)


def test_backup_rotation_keeps_limit(tmp_path):
    """Ротация: больше MAX_AUTO_KEEP (5) не остаётся."""
    base = _make_base(tmp_path)
    for i in range(7):
        backup.create_backup(base, tag=f"b{i}")
    n = backup.rotate(base, keep=5)
    assert n <= 5
    assert len(backup.list_backups(base)) <= 5


def test_backup_restore_flow(tmp_path):
    """Восстановление: запрос → пометка → apply_pending."""
    base = _make_base(tmp_path)
    out = backup.create_backup(base, tag="restore")
    name = out.name
    ok = backup.request_restore(base, name)
    assert ok is True
    assert backup.pending_restore(base) is not None
    # Применяем на той же базе — восстановится config.json
    backup.apply_pending(base)
    assert (base / "config.json").is_file()
