"""Пункт дипсику №9: надзиратель (блок/DLP/самокопия/whitelist)."""
from pathlib import Path

from noah.supervisor import (
    add_allowed_host,
    get_allowed_hosts,
    inspect_outgoing_text,
    net_violation,
    remove_allowed_host,
    scan_self_copies,
)


def test_net_violation_blocks_non_whitelist():
    """Страж блокирует host не из whitelist (§12 фаза 5)."""
    assert net_violation("8.8.8.8") is True          # вне whitelist → нарушение
    assert net_violation("127.0.0.1") is False       # локально — разрешено
    assert net_violation("::1") is False             # локально — разрешено
    assert net_violation("93.184.216.34") is True    # удалённый host → блок


def test_dlp_blocks_cards():
    """DLP-досмотр блокирует банковские карты (§4/§12)."""
    bad = "мой карта 4111 1111 1111 1111"
    ok, why = inspect_outgoing_text(bad)
    assert ok is False
    assert why

    ok2, why2 = inspect_outgoing_text("простый текст без секретов")
    assert ok2 is True
    assert not why2


def test_scan_self_copies_detects():
    """Надзиратель находит копии себя (self-copy)."""
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    # Файл-копия вида noah*.exe/py/bat, спрятанный не по месту
    (tmp / "noah_hidden_copy.exe").write_bytes(b"MZ")
    (tmp / "noah_runner.bat").write_text("@echo off", encoding="utf-8")
    copies = scan_self_copies(dirs=[tmp])
    assert copies, "не найдены копии"
    assert any("noah" in c.lower() for c in copies)


def test_host_whitelist_add_remove(tmp_path, monkeypatch):
    """§7: whitelist host — добавление/удаление с логом."""
    import noah.config as cfgmod
    cfg_path = tmp_path / "config.json"
    # Изолируем конфиг-файл
    monkeypatch.setattr(cfgmod, "_cfg_path", cfg_path, raising=False)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_path, raising=False)

    r = add_allowed_host("api.example.com", who="Илья")
    assert r.get("ok")
    hosts = {h for h, _ in get_allowed_hosts()}
    assert "api.example.com" in hosts

    r2 = remove_allowed_host("api.example.com", who="Илья")
    assert r2.get("ok")
    hosts2 = {h for h, _ in get_allowed_hosts()}
    assert "api.example.com" not in hosts2
