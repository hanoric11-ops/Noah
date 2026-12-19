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


def test_backup_omits_device_credentials_and_cleans_lists(tmp_path):
    import zipfile

    base = _make_base(tmp_path)
    (base / 'config.json').write_text(json.dumps({'email': {'accounts': [
        {'name': 'mail', 'password': 'nested-secret'}]}}), encoding='utf-8')
    for name in ('managed_api.json', 'private_api_keys.json', 'public_api_ssh/device_ed25519'):
        path = base / 'data' / name
        path.parent.mkdir(exist_ok=True)
        path.write_text('secret fixture', encoding='utf-8')
    with zipfile.ZipFile(backup.create_backup(base)) as archive:
        assert not any('managed_api' in n or 'private_api_keys' in n or 'public_api_ssh' in n
                       for n in archive.namelist())
        assert json.loads(archive.read('config.json'))['email']['accounts'] == [{'name': 'mail', 'password': ''}]


def test_backup_includes_committed_sqlite_wal_rows(tmp_path):
    import sqlite3
    import zipfile
    from contextlib import closing

    base = _make_base(tmp_path)
    source = base / 'data' / 'memory.db'
    dest = tmp_path / 'restored.db'
    with closing(sqlite3.connect(source)) as conn:
        assert conn.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
        conn.execute('PRAGMA wal_autocheckpoint=0')
        conn.execute('CREATE TABLE records (value TEXT)')
        conn.execute('INSERT INTO records VALUES (?)', ('committed',))
        conn.commit()
        assert source.with_name('memory.db-wal').stat().st_size > 0
        with zipfile.ZipFile(backup.create_backup(base)) as archive:
            assert 'data/memory.db-wal' not in archive.namelist()
            dest.write_bytes(archive.read('data/memory.db'))
        with closing(sqlite3.connect(dest)) as restored:
            assert restored.execute('SELECT value FROM records').fetchall() == [('committed',)]
