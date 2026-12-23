"""Тесты noah/personas.py — карточки персонажей SillyTavern (v0.37.0).

Только stdlib: тест сам собирает PNG с чанком chara, без Pillow.
"""
from __future__ import annotations

import base64
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.personas as ps


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "PERSONAS_DIR", tmp_path / "personas")
    yield


def _v2_card(name="Akira"):
    return {"spec": "chara_card_v2", "spec_version": "2.0",
            "data": {"name": name,
                     "description": "Дружелюбный хакер-энтузиаст.",
                     "personality": "энергичный, остроумный",
                     "scenario": "живёт внутри ПК",
                     "first_mes": "Привет! Я Акира.",
                     "mes_example": "<START>\n{{user}}: привет\n{{char}}: о, привет!",
                     "creator": "тест"}}


def _png_with_chara(obj: dict, key: str = "chara") -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + ctype + data
                + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    payload = base64.b64encode(json.dumps(obj).encode("utf-8"))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"tEXt", key.encode("latin-1") + b"\x00" + payload)
            + chunk(b"IEND", b""))


def test_import_json_v2(tmp_path):
    f = tmp_path / "akira.json"
    f.write_text(json.dumps(_v2_card()), encoding="utf-8")
    res = ps.import_card(str(f))
    assert res["slug"] == "akira"
    assert res["name"] == "Akira"
    rows = ps.list_personas()
    assert len(rows) == 1
    assert rows[0]["active"] is False          # импорт не включает карточку
    assert ps.active_slug() == ""


def test_import_v1_flat(tmp_path):
    f = tmp_path / "flat.json"
    f.write_text(json.dumps({"name": "Neo", "description": "тест"}),
                 encoding="utf-8")
    res = ps.import_card(str(f))
    assert res["name"] == "Neo"


def test_import_png_card(tmp_path):
    f = tmp_path / "card.png"
    f.write_bytes(_png_with_chara(_v2_card("PngHero")))
    assert ps.import_card(str(f))["name"] == "PngHero"


def test_import_png_ccv3(tmp_path):
    f = tmp_path / "card3.png"
    f.write_bytes(_png_with_chara(_v2_card("V3Hero"), key="ccv3"))
    assert ps.import_card(str(f))["name"] == "V3Hero"


def test_import_rejects_non_card(tmp_path):
    f = tmp_path / "nope.json"
    f.write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="нет карточки"):
        ps.import_card(str(f))


def test_import_rejects_missing():
    with pytest.raises(RuntimeError, match="не найден"):
        ps.import_card(str(Path("нет") / "такого.json"))


def test_set_active_by_name_and_slug(tmp_path):
    f = tmp_path / "akira.json"
    f.write_text(json.dumps(_v2_card()), encoding="utf-8")
    ps.import_card(str(f))
    assert ps.set_active("Akira") is True      # по имени
    assert ps.active_slug() == "akira"
    ps.off()
    assert ps.set_active("akira") is True      # по slug
    assert ps.active_slug() == "akira"


def test_set_active_unknown():
    assert ps.set_active("нет-такой") is False
    assert ps.active_slug() == ""


def test_persona_block_fast_and_full(tmp_path):
    f = tmp_path / "akira.json"
    f.write_text(json.dumps(_v2_card()), encoding="utf-8")
    ps.import_card(str(f))
    assert ps.persona_block() is None          # личность не включена
    ps.set_active("Akira")
    fast = ps.persona_block(fast=True)
    assert "Akira" in fast
    assert "энергичный, остроумный" in fast
    assert "НЕ отменяет" in fast               # правила главнее карточки
    full = ps.persona_block(fast=False)
    assert "Описание: " in full
    assert "Примеры диалога" in full


def test_off_and_delete(tmp_path):
    f = tmp_path / "akira.json"
    f.write_text(json.dumps(_v2_card()), encoding="utf-8")
    ps.import_card(str(f))
    assert ps.set_active("Akira") is True
    assert ps.off() is True
    assert ps.off() is False                   # сбрасывать уже нечего
    assert ps.delete_persona("Akira") is True
    assert ps.list_personas() == []
    assert ps.delete_persona("Akira") is False


def test_caps_long_fields(tmp_path):
    card = _v2_card("Long")
    card["data"]["description"] = "x" * 9000
    f = tmp_path / "long.json"
    f.write_text(json.dumps(card), encoding="utf-8")
    ps.import_card(str(f))
    assert len(ps.get("long")["description"]) == 4000   # честная обрезка


def test_slug_for_russian_name(tmp_path):
    card = _v2_card("Акира")
    f = tmp_path / "ru.json"
    f.write_text(json.dumps(card), encoding="utf-8")
    res = ps.import_card(str(f))
    assert res["slug"].startswith("persona-")   # ascii-slug с номером


def test_actions_registered():
    try:
        from noah.actions import REGISTRY
    except Exception:
        pytest.skip("полный реестр действий недоступен в этой среде")
    for name in ("persona_list", "persona_set", "persona_off",
                 "persona_import", "persona_delete"):
        assert name in REGISTRY
    assert REGISTRY["persona_set"].risk == "safe"
    assert REGISTRY["persona_import"].risk == "confirm"


def test_core_persona_bus_prompt_and_cache_isolation(tmp_path, monkeypatch):
    """Интеграция SillyTavern в NoahCore: шина, промпт, quick-reply, кэш и защита."""
    import sys as _sys
    from pathlib import Path as _Path
    tests_dir = str(_Path(__file__).resolve().parent)
    if tests_dir not in _sys.path:
        _sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core
    from noah.core import _process_bus_message

    core, bus, _cfgmod = _make_core(tmp_path, monkeypatch)

    card_path = tmp_path / "sherlock.json"
    card_path.write_text(json.dumps(_v2_card("Шерлок")), encoding="utf-8")

    # 1. Гость (unverified) не может импортировать/переключать личность
    _process_bus_message(core, bus, {
        "type": "persona.import", "path": str(card_path),
        "origin": "panel", "channel": "telegram", "sender_id": "stranger-999",
    })
    res_denied = [m for m in bus.sent if m.get("type") == "persona.result"][-1]
    assert res_denied["ok"] is False

    # 2. Владелец импортирует и включает карточку
    bus.sent.clear()
    _process_bus_message(core, bus, {
        "type": "persona.import", "path": str(card_path), "origin": "panel",
    })
    res_imp = [m for m in bus.sent if m.get("type") == "persona.result"][-1]
    assert res_imp["ok"] is True
    assert any(m.get("type") == "persona.list" and len(m["items"]) == 1 for m in bus.sent)

    slug = [m for m in bus.sent if m.get("type") == "persona.list"][-1]["items"][0]["slug"]
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "persona.set", "slug": slug, "origin": "panel"})
    assert ps.active_slug() == slug

    # 3. При активной личности быстрые ответы выключены, промпт содержит блок личности
    seen_prompts = []

    class _FakeBrain:
        name = "test-persona-brain"
        model = "test-persona"
        supports_tools = False

        def label(self):
            return "test-persona-brain"

        def chat(self, messages, tools=None, on_delta=None, **_kw):
            seen_prompts.append(messages[0]["content"])
            return (f"Элементарно ({len(seen_prompts)})!", [])

    core._router.local = _FakeBrain()
    core._router.cloud = None
    # "привет" обычно ловится _quick_reply, но при активной личности идёт в мозг!
    _process_bus_message(core, bus, {"type": "chat.user", "text": "привет", "origin": "panel"})
    assert len(seen_prompts) == 1
    assert "ЛИЧНОСТЬ" in seen_prompts[0] and "Шерлок" in seen_prompts[0]
    first_reply = [m for m in bus.sent if m.get("type") == "chat.assistant"][-1]["text"]
    assert "Элементарно (1)!" in first_reply

    # Тот же текст после нового хода меняет контекст: кэш нельзя использовать.
    _process_bus_message(core, bus, {"type": "chat.user", "text": "привет", "origin": "panel"})
    assert len(seen_prompts) == 2

    # 4. Сброс личности очищает кэш и возвращает обычного Ноя на тот же запрос «привет»
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "persona.off", "origin": "panel"})
    assert ps.active_slug() == ""
    _process_bus_message(core, bus, {"type": "chat.user", "text": "привет", "origin": "panel"})
    # _quick_reply отвечает сам без вызова _FakeBrain (или точно не отдаёт старый кэш Шерлока)
    second_reply = [m for m in bus.sent if m.get("type") == "chat.assistant"][-1]["text"]
    assert "Элементарно (1)!" not in second_reply
    assert len(seen_prompts) == 2

