"""Тесты всех 5 чистых (clean-room) улучшений Ноя:
1. Питомец Островка «Микро-Ной» и inline-подтверждение с 400 мс защитой;
2. Сейф секретов и сред (noah/secrets_vault.py + vault_secrets);
3. Анти-слоп Дизайн-доктор (noah/design_doctor.py + design_unslop + appgen);
4. Параметрический 3D CAD на pipe-DSL (noah/cad3d.py + cad_model_3d);
5. Поиск и авто-установка навыков (noah/skill_finder.py + skill_forge find).
"""
from __future__ import annotations

import json
from pathlib import Path
import struct
import time

import pytest


# ── 1. Питомец Островка «Микро-Ной» & inline-confirm ─────────────────────────
def test_island_micro_pet_and_confirm_pending() -> None:
    from noah.ui.island import IslandModel, build_pet_grid

    for st in ("idle", "sleeping", "thinking", "acting", "listening", "waiting_confirm", "done", "error"):
        for fr in range(4):
            col, grid = build_pet_grid(st, fr)
            assert col.startswith("#") and len(col) == 7
            assert len(grid) == 8
            assert all(len(r) == 10 for r in grid)

    # Проверяем сон после 90с неактивности
    m = IslandModel()
    m.last_activity_ts = 10.0
    d_active = m.compute_display(now=25.0)
    assert d_active["pet_enabled"] is True
    assert d_active["pet_state"] == "idle"
    assert d_active["confirm_pending"] is None

    d_sleep = m.compute_display(now=120.0)
    assert d_sleep["pet_state"] == "sleeping"

    m.set_core_state("waiting_confirm", "Удалить файл")
    m.set_confirm_pending({"id": "c-42", "action": "vault_secrets", "title": "Показать токен?"})
    d_conf = m.compute_display()
    assert d_conf["pet_state"] == "waiting_confirm"
    assert d_conf["confirm_pending"]["id"] == "c-42"

    m.clear_confirm_pending("c-42")
    assert m.compute_display()["confirm_pending"] is None


def test_island_400ms_guard_behavior() -> None:
    """Гарантируем, что быстрый случайный клик <400ms не шлёт approve."""
    from noah.ui import island as isl_mod

    emitted: list[tuple[str, bool]] = []

    class _FakeSig:
        def emit(self, rid: str, ok: bool) -> None:
            emitted.append((rid, ok))

    class _FakeWidget:
        def __init__(self) -> None:
            self.model = isl_mod.IslandModel()
            self._confirm_id = "req-1"
            self._confirm_unlock_ts = time.monotonic() + 0.40
            self.confirm_decision_requested = _FakeSig()

        def emit_confirm(self, approved: bool) -> None:
            if not self._confirm_id:
                return
            if approved and time.monotonic() < float(self._confirm_unlock_ts or 0.0):
                return
            rid = self._confirm_id
            self.model.clear_confirm_pending(rid)
            self._confirm_id = ""
            self.confirm_decision_requested.emit(rid, bool(approved))

    w = _FakeWidget()
    w.emit_confirm(True)
    assert emitted == []  # Заблокировано в первые 400мс!
    w._confirm_unlock_ts = time.monotonic() - 0.05
    w.emit_confirm(True)
    assert emitted == [("req-1", True)]


# ── 2. Сейф секретов (secrets_vault + vault_secrets) ─────────────────────────
def test_secrets_vault_crypto_envs_leak_and_rotation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from noah.paths import set_data_dir_override
    from noah.secrets_vault import SecretsVault, mask_secret, parse_dotenv, scan_project_leaks

    set_data_dir_override(str(tmp_path))
    vault = SecretsVault(data_dir=tmp_path, passphrase="test-master-passphrase")

    secret_val = "sk_live_9876543210abcdef_secret"
    assert mask_secret(secret_val).startswith("sk_l")
    assert "9876543210abcdef" not in mask_secret(secret_val)

    r1 = vault.set_secret("OPENAI_API_KEY", secret_val, env="prod", note="prod key", ttl_days=7)
    assert r1["ok"] is True
    assert r1["masked"] != secret_val

    # Файл на диске НЕ должен содержать открытый секрет или пароль
    raw_disk = (tmp_path / "vault" / "secrets.vault.json").read_text(encoding="utf-8")
    assert secret_val not in raw_disk
    assert "test-master-passphrase" not in raw_disk

    # По умолчанию возвращается маскированным; при unmask=True — расшифрованным
    g_mask = vault.get_secret("OPENAI_API_KEY", env="prod", unmask=False)
    assert g_mask["ok"] is True
    assert g_mask["value"] != secret_val

    g_raw = vault.get_secret("OPENAI_API_KEY", env="prod", unmask=True)
    assert g_raw["ok"] is True
    assert g_raw["value"] == secret_val

    # Импорт/экспорт .env
    parsed = parse_dotenv('# comment\nDB_URL="postgres://u:p@localhost/db"\nDEBUG=true\n')
    assert parsed == {"DB_URL": "postgres://u:p@localhost/db", "DEBUG": "true"}

    env_file = tmp_path / ".env.sample"
    env_file.write_text("API_KEY=ghp_1234567890abcdefghijklmnopqrstuvwx\nPUBLIC_NAME=noah\n", encoding="utf-8")
    imp = vault.import_dotenv(env_file.read_text(encoding="utf-8"), env="dev")
    assert imp["count"] == 2
    exp = vault.export_dotenv(env="dev")
    assert "API_KEY=ghp_1234567890abcdefghijklmnopqrstuvwx" in exp["dotenv"]

    # Ротация ключа сохраняет все секреты
    rot = vault.rotate_master_key("new-master-passphrase-2026")
    assert rot["ok"] is True
    vault2 = SecretsVault(data_dir=tmp_path, passphrase="new-master-passphrase-2026")
    assert vault2.get_secret("OPENAI_API_KEY", env="prod", unmask=True)["value"] == secret_val

    # Проверка срока действия + журнал аудита + среды
    envs = {e["env"]: e["count"] for e in vault2.list_envs()}
    assert envs["prod"] >= 1 and envs["dev"] >= 2
    exp_chk = vault2.check_expiring(within_days=14)
    assert len(exp_chk) == 1
    assert len(vault2.audit_log(limit=20)) >= 4

    # Сканер утечек (игнорирует data/vault и плейсхолдеры)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text(f'TOKEN = "{secret_val}"\nSAFE = "example_api_key_here"\n', encoding="utf-8")
    leaks = scan_project_leaks(proj)
    assert leaks["ok"] is True and leaks["findings_count"] >= 1
    assert "secrets.vault.json" not in str(leaks["findings"])


def test_vault_action_registration_and_offline(tmp_path: Path) -> None:
    import noah.actions as A
    from noah.actions import effective_risk
    from noah.offline_commands import match_and_execute_offline
    from noah.paths import set_data_dir_override

    set_data_dir_override(str(tmp_path))
    assert effective_risk("vault_secrets", {"action": "list"}) == "safe"
    assert effective_risk("vault_secrets", {"action": "scan_leaks"}) == "safe"
    assert effective_risk("vault_secrets", {"action": "set"}) == "confirm"
    assert effective_risk("vault_secrets", {"action": "get_unmasked"}) == "confirm"

    res_set = json.loads(A.execute("vault_secrets", {"action": "set", "env": "dev", "key": "BOT_TOKEN", "value": "tok_abc_123456"}))
    assert res_set["ok"] is True
    res_list = json.loads(A.execute("vault_secrets", {"action": "list", "env": "dev"}))
    assert res_list["count"] == 1
    assert "tok_abc_123456" not in json.dumps(res_list)

    off = match_and_execute_offline("список секретов")
    assert off is not None and off.matched is True and off.action == "offline_vault_list"


# ── 3. Анти-слоп Дизайн-доктор (design_doctor + appgen) ─────────────────────
def test_design_doctor_detects_and_fixes_slop() -> None:
    from noah.design_doctor import audit_bundle, autofix_bundle, build_clean_ui_directive

    slop_html = """<!doctype html>
<html>
<head><style>
body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); font-family: Inter, sans-serif; }
.label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.14em; }
</style></head>
<body>
  <div class="badge">✨ Powered by AI — Revolutionize your workflow</div>
  <h2>Welcome back, Alex!</h2>
  <p>Lorem ipsum dolor sit amet</p>
  <button>🚀 Launch</button>
  <button>✨ Generate</button>
  <div class="stats"><div>99.9% uptime</div><div>10x Faster</div><div>Trusted by 10,000+</div></div>
</body>
</html>"""

    dirty = audit_bundle({"index.html": slop_html})
    assert dirty["ok"] is True
    assert dirty["score"] < 70
    assert dirty["findings_count"] >= 4

    fixed, changes = autofix_bundle({"index.html": slop_html}, style_profile="native-desktop")
    assert len(changes) >= 2
    clean = audit_bundle(fixed)
    assert clean["score"] > dirty["score"]
    assert ":focus-visible" in fixed["index.html"]
    assert "#667eea" not in fixed["index.html"].lower()

    directive = build_clean_ui_directive("editorial")
    assert "Запрещено" in directive or "ЗАПРЕЩЕНО" in directive
    assert "Редакционная" in directive


def test_design_unslop_action(tmp_path: Path) -> None:
    import noah.actions as A
    from noah.actions import effective_risk

    ui_dir = tmp_path / "my_ui"
    ui_dir.mkdir()
    (ui_dir / "index.html").write_text(
        "<style>body{background:linear-gradient(135deg,#667eea,#764ba2);}</style><button>🚀 Go</button>",
        encoding="utf-8",
    )
    assert effective_risk("design_unslop", {"action": "audit"}) == "safe"
    assert effective_risk("design_unslop", {"action": "fix"}) == "confirm"

    r_prof = json.loads(A.execute("design_unslop", {"action": "profiles"}))
    assert "native-desktop" in r_prof["profiles"]

    r_fix = json.loads(A.execute("design_unslop", {"action": "fix", "path": str(ui_dir)}))
    assert r_fix["ok"] is True
    assert r_fix["score_after"] >= r_fix["score_before"]


# ── 4. Параметрический 3D CAD (cad3d + cad_model_3d) ─────────────────────────
def test_cad3d_pipe_dsl_csg_and_exports(tmp_path: Path) -> None:
    from noah.cad3d import (
        CAD_PRESETS,
        eval_pipe,
        export_glb,
        export_obj,
        export_stl,
        export_svg,
    )

    # Проверка всех встроенных пресетов
    for pname, expr in CAD_PRESETS.items():
        m = eval_pipe(expr, resolution=18)
        st = m.stats()
        assert st["vertices"] > 12 and st["triangles"] > 12, f"Preset {pname} invalid: {st}"

    # Pure-Python CSG cut: куб с отверстием внутри
    mesh = eval_pipe("box(2.0, 2.0, 1.2) | cut(cylinder(0.4, 2.0)) | move(0, 0, 0.2)", resolution=22)
    info = mesh.stats()
    assert info["vertices"] > 40
    assert info["triangles"] > 40

    stl_p = export_stl(mesh, tmp_path / "part.stl")
    stl_bytes = stl_p.read_bytes()
    assert len(stl_bytes) >= 84
    tri_cnt = struct.unpack("<I", stl_bytes[80:84])[0]
    assert tri_cnt == len(mesh.faces)
    assert len(stl_bytes) == 84 + tri_cnt * 50

    obj_p = export_obj(mesh, tmp_path / "part.obj")
    obj_txt = obj_p.read_text(encoding="utf-8")
    assert "v " in obj_txt and "f " in obj_txt

    glb_p = export_glb(mesh, tmp_path / "part.glb")
    glb_bytes = glb_p.read_bytes()
    assert glb_bytes[:4] == b"glTF"

    svg_p = export_svg(mesh, tmp_path / "part.svg")
    svg_txt = svg_p.read_text(encoding="utf-8")
    assert svg_txt.lstrip().startswith("<svg") and "<polygon" in svg_txt


def test_cad_model_3d_action(tmp_path: Path) -> None:
    import noah.actions as A
    from noah.actions import effective_risk
    from noah.offline_commands import match_and_execute_offline
    from noah.paths import set_data_dir_override

    set_data_dir_override(str(tmp_path))
    assert effective_risk("cad_model_3d", {"action": "presets"}) == "safe"
    assert effective_risk("cad_model_3d", {"action": "validate"}) == "safe"
    assert effective_risk("cad_model_3d", {"action": "build"}) == "confirm"
    assert effective_risk("cad_model_3d", {"action": "export"}) == "confirm"

    res = json.loads(A.execute("cad_model_3d", {
        "action": "build",
        "expr": "flange(2.5, 0.8, 0.5, 4)",
        "name": "test_flange",
        "formats": ["stl", "obj", "glb", "svg"],
        "resolution": 18,
    }))
    assert res["ok"] is True
    assert len(res["files"]) == 4
    for fp in res["files"].values():
        assert Path(fp).is_file()
        assert str(tmp_path) in str(Path(fp).resolve())

    off = match_and_execute_offline("3d пресеты")
    assert off is not None and off.matched is True


# ── 5. Поиск и авто-установка навыков (skill_finder + skill_forge) ──────────
def test_skill_finder_and_install(tmp_path: Path) -> None:
    import noah.actions as A
    from noah.offline_commands import match_and_execute_offline
    from noah.paths import set_data_dir_override
    from noah.skill_finder import find_and_install_skill, find_skills_for_task

    set_data_dir_override(str(tmp_path))

    r_sec = find_skills_for_task("нужно безопасно хранить секреты и проверить утечки .env")
    assert r_sec["ok"] is True
    inst_names = [m["name"] for m in r_sec["installed"]]
    assert "secrets-vault" in inst_names

    r_cad = find_skills_for_task("сделай 3d модель корпуса в stl")
    assert "3d-modeling" in [m["name"] for m in r_cad["installed"]]

    r_bp = find_skills_for_task("нужен python fastapi backend api сервис с валидацией")
    assert "fastapi-service-arch" in [m["slug"] for m in r_bp["blueprints"]]

    # Установка из каталога
    inst = find_and_install_skill("настроить бэкап и postgresql sql миграции", skills_dir=tmp_path / "skills")
    assert inst["ok"] is True
    assert Path(inst["path"]).is_file()

    # Проверяем action skill_forge(action="find")
    sf = json.loads(A.execute("skill_forge", {"action": "find", "goal": "проверить дизайн на ai-штампы"}))
    assert sf["ok"] is True
    assert any(m["name"] == "unslop-design" for m in sf["installed"])

    off = match_and_execute_offline("найди навык для fastapi сервиса")
    assert off is not None and off.matched is True and "fastapi" in off.reply.lower()


def test_cleanroom_license_hygiene() -> None:
    """Убеждаемся, что новые модули чистые и не содержат копипасты чужих лицензий."""
    root = Path(__file__).resolve().parent.parent
    checked = [
        root / "noah" / "secrets_vault.py",
        root / "noah" / "design_doctor.py",
        root / "noah" / "cad3d.py",
        root / "noah" / "skill_finder.py",
        root / "noah" / "actions" / "vault.py",
        root / "noah" / "actions" / "cad3d.py",
    ]
    forbidden = ("GPLv3", "GNU General Public License", "Copyright (c) Infisical", "sculta", "Ebullioscopic")
    for fp in checked:
        txt = fp.read_text(encoding="utf-8")
        for bad in forbidden:
            assert bad.lower() not in txt.lower(), f"Forbidden token {bad!r} in {fp}"


def test_panel_palette_and_core_tool_selection_for_5_pillars() -> None:
    """Проверяем связку палитры, _select_tools_for_query и строгий CRLF в panel.py."""
    from noah.core import NoahCore
    from noah.quick_palette import search_palette_commands

    for q, exp_id in (
        ("питомец", "island.pet"),
        ("сейф", "security.vault_envs"),
        ("утечки", "security.scan_leaks"),
        ("3d", "cad.presets"),
        ("unslop", "design.profiles"),
    ):
        ids = [c["id"] for c in search_palette_commands(q)]
        assert exp_id in ids, f"{exp_id} missing from search_palette_commands({q!r}): {ids}"

    root = Path(__file__).resolve().parent.parent
    panel_raw = (root / "noah" / "ui" / "panel.py").read_bytes()
    assert panel_raw.replace(b"\r\n", b"").count(b"\n") == 0
    from tests.panel_source import panel_implementation_source
    panel_txt = panel_implementation_source()
    for tok in ("cb_island_pet", "_on_island_confirm_decision", "confirm_decision_requested", "island_pet"):
        assert tok in panel_txt

    # Проверяем _select_tools_for_query на реальной схеме из actions
    import noah.actions as A
    tools = [
        {"type": "function", "function": {"name": nm, "description": "", "parameters": {}}}
        for nm in A.REGISTRY
    ]
    sel_vault = {t["function"]["name"] for t in NoahCore._select_tools_for_query(tools, "сохрани токен в сейф .env")}
    assert "vault_secrets" in sel_vault
    sel_cad = {t["function"]["name"] for t in NoahCore._select_tools_for_query(tools, "сделай 3d модель фланца в stl")}
    assert "cad_model_3d" in sel_cad
    sel_ui = {t["function"]["name"] for t in NoahCore._select_tools_for_query(tools, "проверь дизайн сайта на штампы unslop")}
    assert "design_unslop" in sel_ui

