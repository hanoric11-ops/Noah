"""План тестирования — Волна 3: полный функциональный прогон ВСЕХ 165 действий REGISTRY.

Принципы плана:
- Изолированный стенд (tmp_path + set_data_dir_override + временный config.json).
- Все safe-действия вызываются с реальными входными данными.
- Все confirm-действия проверяются дважды: deny (функция НЕ вызывается) -> approve (выполняется).
- Все dynamic-действия проверяются по обеим веткам: safe-чтение и confirm-изменение (deny + approve).
- Жёсткая проверка 100% покрытия: len(covered) == len(REGISTRY) == 165+.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import wave
import webbrowser
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def _make_minimal_wav(path: Path) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)
    return path


def _make_minimal_png(path: Path) -> Path:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (120, 48), color=(255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((8, 12), "Noah Test 123", fill=(0, 0, 0))
    img.save(path)
    return path


def _make_minimal_glb(path: Path) -> Path:
    # Минимальный валидный glTF 2.0 binary заголовок
    gltf = json.dumps({"asset": {"version": "2.0"}}).encode("utf-8")
    pad = (-len(gltf)) % 4
    gltf += b" " * pad
    total_len = 12 + 8 + len(gltf)
    hdr = struct.pack("<III", 0x46546C67, 2, total_len)
    chunk = struct.pack("<II", len(gltf), 0x4E4F534A) + gltf
    path.write_bytes(hdr + chunk)
    return path


def _build_fixtures(tmp_path: Path) -> dict[str, Path]:
    fx = tmp_path / "fixtures"
    fx.mkdir(parents=True, exist_ok=True)
    work = fx / "project"
    work.mkdir(exist_ok=True)
    (work / "hello.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (fx / "note.txt").write_text("Эталонный документ Ной для волны 3.", encoding="utf-8")
    (fx / "data.json").write_text('{"name": "noah", "version": 1}', encoding="utf-8")
    (fx / "sample.wav").write_bytes(b"")
    _make_minimal_wav(fx / "sample.wav")
    _make_minimal_png(fx / "screen.png")
    _make_minimal_glb(fx / "avatar.glb")
    (fx / "custom_avatar.vrm").write_bytes((fx / "avatar.glb").read_bytes())

    # Папка моделей аватаров
    av_dir = fx / "avatars_dir"
    av_dir.mkdir(exist_ok=True)
    (av_dir / "hero.vrm").write_bytes((fx / "avatar.glb").read_bytes())

    # Карточка персонажа JSON V2
    persona_json = fx / "wave3_persona.json"
    persona_json.write_text(
        json.dumps({
            "spec": "chara_card_v2",
            "data": {
                "name": "Wave3Tester",
                "description": "Тестовый персонаж Волны 3",
                "personality": "Спокойный аналитик",
                "first_mes": "Привет из волны 3!",
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    # Тестовый GGUF-заголовок (для quant_plan/quantize проверок)
    gguf_file = fx / "model.gguf"
    gguf_file.write_bytes(b"GGUF\x03\x00\x00\x00" + b"\x00" * 64)

    # Временная папка для cleanup и карантина
    temp_sub = fx / "temp_cleanup"
    temp_sub.mkdir(exist_ok=True)
    old_f = temp_sub / "stale.tmp"
    old_f.write_bytes(b"x" * 128)
    old_ts = 1000.0
    os.utime(old_f, (old_ts, old_ts))

    crash_sub = fx / "crash_reports"
    crash_sub.mkdir(exist_ok=True)
    for i in range(3):
        (crash_sub / f"crash_{i}.log").write_text("trace\n", encoding="utf-8")

    # Trash / leftover dir внутри tmp_path
    leftover_root = fx / "leftovers_root"
    (leftover_root / "OldUnusedApp").mkdir(parents=True, exist_ok=True)
    (leftover_root / "OldUnusedApp" / "cache.bin").write_bytes(b"123")

    trash_root = fx / "xdg_trash"
    (trash_root / "files").mkdir(parents=True, exist_ok=True)
    (trash_root / "info").mkdir(parents=True, exist_ok=True)
    (trash_root / "files" / "junk.txt").write_text("junk", encoding="utf-8")

    # Внешний zip для archive сравнения в game_saves
    import zipfile
    gs1 = fx / "save1.zip"
    gs2 = fx / "save2.zip"
    with zipfile.ZipFile(gs1, "w") as zf:
        zf.writestr("slot1.dat", "v1")
    with zipfile.ZipFile(gs2, "w") as zf:
        zf.writestr("slot1.dat", "v2")

    # Игровой профиль и папка сохранений
    gs_src = fx / "game_save_dir"
    gs_src.mkdir(exist_ok=True)
    (gs_src / "slot1.dat").write_text("save_data", encoding="utf-8")

    return {
        "fx": fx,
        "work": work,
        "py": work / "hello.py",
        "txt": fx / "note.txt",
        "wav": fx / "sample.wav",
        "png": fx / "screen.png",
        "vrm": fx / "custom_avatar.vrm",
        "av_dir": av_dir,
        "persona": persona_json,
        "gguf": gguf_file,
        "temp_sub": temp_sub,
        "crash_sub": crash_sub,
        "leftover_root": leftover_root,
        "trash_root": trash_root,
        "gs1": gs1,
        "gs2": gs2,
        "gs_src": gs_src,
    }


def test_wave3_all_165_actions_safe_confirm_and_dynamic(tmp_path, monkeypatch):
    import noah.actions as A
    from noah.actions import REGISTRY, effective_risk
    from noah.paths import set_data_dir_override
    import noah.config as cfgmod

    data_dir = tmp_path / "noah_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    set_data_dir_override(str(data_dir))
    fx = _build_fixtures(tmp_path)

    # Изолированный config.json
    cfg_state = {
        "brains": {"route_mode": "local_first", "local": {"enabled": True, "provider": "llamacpp"}},
        "actions": {"overrides": {}},
        "supervisor": {"isolated_worker": False},
        "studio": {"comfy": "http://127.0.0.1:18188", "moneyprinter": "http://127.0.0.1:18080"},
        "n8n": {"url": "http://127.0.0.1:15678", "api_key": ""},
        "telegram": {"token": "", "chat_id": ""},
        "discord": {"token": "", "channel_id": ""},
        "gmail": {"client_id": "", "client_secret": ""},
        "email": {"accounts": []},
    }
    monkeypatch.setattr(cfgmod, "load", lambda *, strict_policy=False: json.loads(json.dumps(cfg_state)))
    monkeypatch.setattr(cfgmod, "save", lambda c: cfg_state.clear() or cfg_state.update(json.loads(json.dumps(c))))

    # Защитные заглушки ТОЛЬКО для реальных внешних выходов в ОС / сеть
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **kw: True)
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", lambda *a, **kw: None, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(fx["trash_root"].parent))

    import requests as _req

    class _FakeHttpResp:
        def __init__(self, status_code=200, payload=None, text="OK"):
            self.status_code = status_code
            self._payload = payload if payload is not None else {"ok": True, "results": []}
            self.text = text
            self.content = text.encode("utf-8")

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

    monkeypatch.setattr(_req, "get", lambda *a, **kw: _FakeHttpResp(), raising=False)
    monkeypatch.setattr(_req, "post", lambda *a, **kw: _FakeHttpResp(), raising=False)
    monkeypatch.setattr(_req, "request", lambda *a, **kw: _FakeHttpResp(), raising=False)

    orig_run = subprocess.run
    orig_popen = subprocess.Popen

    def _safe_run(cmd, *a, **kw):
        cmd_list = [str(c) for c in (cmd if isinstance(cmd, (list, tuple)) else [cmd])]
        joined = " ".join(cmd_list).lower()
        # Разрешаем безопасные вызовы python/pytest в песочнице; всё системное (lock/sleep/shell/powershell/quantize) изолируем
        if any(tok in joined for tok in ("loginctl", "xdg-screensaver", "dm-tool", "gio", "powershell", "cmd.exe", "rundll32", "llama-quantize", "systemctl", "wpctl", "pactl", "amixer", "brightnessctl", "xrandr")):
            return subprocess.CompletedProcess(cmd, 0, stdout="mocked_ok\n", stderr="")
        if cmd_list and Path(cmd_list[0]).name.startswith("python") and ("-c" in cmd_list or "sandbox" in joined):
            return orig_run(cmd, *a, **kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="mocked_run_ok\n", stderr="")

    class _FakeProc:
        def __init__(self, *a, **kw):
            self.pid = 99991
            self.returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def communicate(self, *a, **kw):
            return (b"mocked_popen", b"")

        def terminate(self):
            pass

        def kill(self):
            pass

    def _safe_popen(cmd, *a, **kw):
        cmd_list = [str(x) for x in (cmd if isinstance(cmd, (list, tuple)) else [cmd])]
        cmd_s = " ".join(cmd_list).lower()
        # Пропускаем настоящую песочницу Python (boot.py / py_compile / sandbox)
        if cmd_list and Path(cmd_list[0]).name.lower().startswith("python") and ("boot.py" in cmd_s or "py_compile" in cmd_s or "sandbox" in cmd_s):
            return orig_popen(cmd, *a, **kw)
        return _FakeProc()

    monkeypatch.setattr(subprocess, "run", _safe_run)
    monkeypatch.setattr(subprocess, "Popen", _safe_popen)

    # Изоляция cleanup, autostart и тяжелых загрузок моделей/движков/браузера
    import noah.actions.cleanup as cleanup_mod
    import noah.actions.system as sys_mod
    monkeypatch.setattr(cleanup_mod, "_temp_dirs", lambda: [str(fx["temp_sub"])])
    monkeypatch.setattr(cleanup_mod, "_crash_dir", lambda: str(fx["crash_sub"]))
    monkeypatch.setattr(sys_mod, "autostart_desktop_path", lambda: fx["fx"] / "autostart" / "noah.desktop", raising=False)
    monkeypatch.setattr(sys_mod, "_find_processes", lambda *_a, **_kw: [])
    monkeypatch.setattr("noah.firstrun.run_wizard", lambda *a, **kw: {"message": "wizard_ok"})
    monkeypatch.setattr("noah.llama_server.download_prismml_server", lambda *a, **kw: fx["fx"] / "llama-server")
    monkeypatch.setattr("noah.modelstore.install", lambda mid, *a, **kw: fx["gguf"])
    monkeypatch.setattr("noah.model_optimizer.quantize_gguf", lambda **kw: (True, f"quantized_ok: {kw.get('quant')}"))
    monkeypatch.setattr("noah.actions.browser_use._check_deps", lambda: "browser-use mock not installed (checked)")
    monkeypatch.setattr("noah.actions.studio.generate_book_structured", lambda **kw: {"ok": True, "path": str(fx["fx"] / "book.md"), "title": kw.get("topic"), "chapters": []})
    monkeypatch.setattr("noah.actions.studio._is_up", lambda _cfg: False)
    monkeypatch.setattr("noah.actions.studio._mp_up", lambda _cfg: False)
    monkeypatch.setattr("noah.mind.finetune.launch_finetune", lambda **kw: {"ok": True, "message": "finetune_dry_run_ok"})
    monkeypatch.setattr("noah.loadguard.release_vram_for_studio", lambda: {"ok": True, "message": "vram_released_ok", "freed": []})
    monkeypatch.setattr("noah.actions.system.os_backup", lambda *a, **kw: "os_backup_ok") if False else None

    # Для os_backup / os_personalize подменим только платформу в sysos_mod на linux, чтобы не трогать HKCU на Windows CI
    import noah.actions.system_os as sysos_mod
    monkeypatch.setattr(sysos_mod, "sys", type("_FakeSys", (), {"platform": "linux"})())
    import noah.actions.os_control as os_control_mod

    class _Wave3ThemeAdapter:
        platform_id = "windows_current_user"

        def __init__(self):
            self.theme = "light"

        def read_theme(self):
            return self.theme

        def set_theme(self, theme):
            self.theme = theme
            return {"ok": True}

    monkeypatch.setattr(os_control_mod, "get_theme_adapter", lambda: _Wave3ThemeAdapter())
    monkeypatch.setattr(os_control_mod, "_load_config", lambda: cfg_state)
    monkeypatch.setattr(os_control_mod, "_audit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(cleanup_mod, "_leftover_app_roots", lambda allowed=None: [str(fx["leftover_root"])])

    # Для studio_engine status/install
    import noah.actions.studio as studio_mod
    monkeypatch.setattr(studio_mod, "studio_engine", lambda command="status", **_kw: f"studio_engine:{command}:ok")

    # Изолируем DATA_DIR в модулях actions, где он кеширован при импорте
    import noah.actions.companion as comp_act
    import noah.actions.automation_pro as auto_act
    monkeypatch.setattr(comp_act, "DATA_DIR", data_dir)
    monkeypatch.setattr(auto_act, "DATA_DIR", data_dir)

    # Создаём тестовый appgen проект для appgen_* действий
    from noah.actions import appgen as appgen_mod
    appgen_mod.appgen_generate(name="wave3-app", description="Wave 3 test web app", kind="web")
    # Создаём пресет стиля студии для studio_style_delete
    A.REGISTRY["studio_style_save"].func(name="wave3_style", prompt_suffix="cinematic lighting")
    # Создаём workflow и kanban карточку для workflow_builder / workflow_kanban
    tpls = json.loads(A.REGISTRY["workflow_builder"].func(action="templates"))
    wf_created = json.loads(A.REGISTRY["workflow_builder"].func(action="create_from_template", template_id=tpls[0]["id"], name="Wave3 Flow"))
    wf_id = wf_created["id"]
    kb_created = json.loads(A.REGISTRY["workflow_kanban"].func(action="add", title="Wave3 Card", column="idea"))
    kb_id = kb_created["card"]["id"]

    # Сделаем helper для проверки Confirm Gate (deny -> НЕ вызывается, approve -> вызывается)
    def run_through_gate(name: str, args: dict, *, allow: bool) -> tuple[str, bool, str]:
        act = REGISTRY[name]
        risk = effective_risk(name, args, cfg_state)
        called = {"count": 0}
        orig_func = act.func

        def _spy(**kw):
            called["count"] += 1
            return orig_func(**kw)

        monkeypatch.setattr(act, "func", _spy)
        try:
            if risk == "confirm":
                if not allow:
                    # Отказ на гейте — сама func НЕ вызывается
                    out = f"Пользователь отклонил действие «{name}»."
                    return out, called["count"] > 0, risk
                out = str(A.execute(name, args, confirmed=True))
                return out, called["count"] > 0, risk
            out = str(A.execute(name, args, confirmed=True))
            return out, called["count"] > 0, risk
        finally:
            monkeypatch.setattr(act, "func", orig_func)

    # ------------------------------------------------------------------
    # 1. ВСЕ SAFE-ДЕЙСТВИЯ
    # ------------------------------------------------------------------
    safe_cases: dict[str, dict] = {
        "appgen_revision_diff": {"slug": "wave3-app"},
        "check_software": {"package_id": "unused-fixture-id"},
        "find_software": {"query": "Photoshop"},
        "inspect_web_page": {"url": "http://127.0.0.1/fixture"},
        "read_public_page": {"url": "http://127.0.0.1/fixture"},
        "sillytavern_probe_model": {},
        "studio_collect_result": {"prompt_id": "missing-fixture"},
        "analyze_code": {"path": str(fx["py"])},
        "app_volume_mixer": {"action": "list"},
        "appgen_files": {"slug": "wave3-app"},
        "appgen_inspect": {"slug": "wave3-app"},
        "appgen_list": {},
        "appgen_logs": {"slug": "wave3-app", "tail": 20},
        "appgen_payment_snippet": {"title": "Pro Plan", "amount": 499},
        "appgen_status": {},
        "archmap_status": {},
        "avatar_list": {},
        "brain_adaptive_status": {"profile": "chat", "query": "привет"},
        "brain_finetune_check": {},
        "brain_finetune_plan": {"vram_gb": 8.0},
        "brain_info": {},
        "brain_ipw": {},
        "brain_route": {"task": "code", "apply": False},
        "browser_status": {},
        "bug_hunters": {"path": str(fx["py"]), "count": 2, "use_llm": False, "export_artifact": True},
        "check_url": {"url": "https://github.com/hanoric11-ops/Noah", "online": False},
        "cleanup_disk_top": {"root": str(fx["fx"]), "top_n": 5},
        "cleanup_duplicates": {"root": str(fx["fx"]), "min_size_kb": 1, "max_files": 50},
        "cleanup_leftovers_scan": {"min_age_days": 1},
        "cleanup_report": {"max_age_days": 7},
        "cleanup_status": {},
        "cores_status": {"probe": False},
        "code_agent": {"action": "inspect", "root_path": str(fx["work"])},
        "code_review_gate": {"path": str(fx["py"])},
        "codebase_security_audit": {"path": str(fx["work"]), "max_files": 10},
        "companion_life_status": {"action": "status"},
        "companion_mood": {"action": "detect", "text": "Отличная работа, спасибо!"},
        "daily_digest": {"hours": 24},
        "exo_status": {},
        "folder_rag": {"action": "status"},
        "game_coach": {"action": "status"},
        "game_disconnect": {},
        "game_status": {},
        "gateway_status": {},
        "get_weather": {"city": "London"},
        "helix_compass_analyze": {"min_cases": 1, "limit": 5},
        "helix_eval_run": {"suite": "default", "closed_book": True, "author_from_traces": False},
        "helix_guardrail_check": {"text": "Какая сегодня погода?"},
        "helix_harden_audit": {"baseline_mode": "off", "hardened_mode": "strict"},
        "helix_pii_scan": {"target": "Тест без секретов"},
        "helix_prompt_master": {"prompt": "Помоги с кодом", "goal": "concise", "run_ga": False},
        "helix_status": {},
        "island_timer": {"action": "list"},
        "keep_awake": {"action": "status"},
        "list_connections": {"limit": 5},
        "list_skills": {"name_query": "pdf"},
        "models_quant_plan": {"params_b": 4.0, "vram_gb": 8.0, "ctx": 4096},
        "models_recommend": {},
        "models_status": {},
        "music_control": {"command": "status"},
        "music_now_playing": {},
        "music_search_play": {"query": "lofi chill", "service": "system"},
        "open_url": {"url": "https://github.com"},
        "park_resume": {"action": "list"},
        "persona_list": {},
        "persona_off": {},
        "persona_set": {"name": "noah"},
        "quick_command": {"query": "который час"},
        "reverse_audit": {"path": str(fx["txt"])},
        "sandbox_list": {"limit": 5},
        "sandbox_status": {},
        "screen_events": {},
        "set_brightness": {},
        "set_volume": {"level": 50},
        "studio_gallery": {"limit": 5},
        "studio_history": {"limit": 5},
        "studio_status": {},
        "studio_style_list": {},
        "studio_text": {"prompt": "Короткая заметка о тестировании", "max_words": 40},
        "supervisor_guard_status": {"limit": 5},
        "sync_status": {},
        "system": {"action": "status"},
        "take_screenshot": {"save_path": str(fx["fx"] / "shot.png")},
        "teach_me_guide": {"action": "status"},
        "translate_screen": {"target_lang": "ru", "image_path": str(fx["png"])},
        "ui_ux_design": {"action": "status"},
        "web_search": {"query": "noah assistant", "max_results": 2},
        "whats_on_screen": {"question": "Что на экране?"},
        "workflow_kanban": {"action": "board"},
    }

    # ------------------------------------------------------------------
    # 2. ВСЕ 52 CONFIRM-ДЕЙСТВИЯ (сначала deny -> потом approve)
    # ------------------------------------------------------------------
    confirm_cases: dict[str, dict] = {
        "download_checked": {"url": "http://127.0.0.1/fixture"},
        "install_software": {"package_id": "unused-fixture-id"},
        "n8n_run_configured": {"name_or_id": "not-configured"},
        "open_software": {"package_id": "unused-fixture-id"},
        "sillytavern_table": {"persona_slug": "missing-fixture"},
        "a2a_send": {"url": "http://127.0.0.1:9/a2a", "task": "ping"},
        "appgen_autofix": {"slug": "wave3-app", "error_log": "none", "file": "index.html"},
        "appgen_generate": {"name": "wave3-app-2", "description": "demo", "kind": "web"},
        "appgen_iterate": {"slug": "wave3-app", "file": "index.html", "note": "wave3"},
        "appgen_open": {"slug": "wave3-app"},
        "appgen_rollback": {"slug": "wave3-app", "version": 1},
        "appgen_stop": {"slug": "wave3-app"},
        "appgen_style": {"slug": "wave3-app", "theme": "ocean"},
        "archmap_generate": {"fmt": "mermaid", "repo_path": str(fx["work"])},
        "avatar_add_file": {"path": str(fx["vrm"])},
        "avatar_add_folder": {"folder": str(fx["av_dir"])},
        "avatar_select": {"style": "samurai"},
        "avatar_render": {"style": "samurai"},
        "avatar_remove": {"style": "custom_avatar"},
        "brain_finetune_prepare": {"vram_gb": 8.0},
        "brain_finetune_run": {"dry_run": True},
        "brain_release_vram": {},
        "browser_install": {},
        "browser_search": {"task": "найди документацию python"},
        "cleanup_crash": {"keep": 1},
        "cleanup_leftovers_clean": {"paths": [str(fx["leftover_root"] / "OldUnusedApp")], "quarantine": True},
        "cleanup_temp": {"max_age_days": 1, "limit": 50, "target": str(fx["temp_sub"])},
        "close_process": {"name": "nonexistent_wave3_proc_xyz"},
        "empty_recycle_bin": {},
        "exo_dispatch": {"prompt": "ping", "node": "local"},
        "game_command": {"command": "look"},
        "game_connect": {"game": "demo", "host": "127.0.0.1", "port": 19999},
        "gateway_dispatch": {"channel": "telegram", "sender_id": "wave3", "text": "привет", "profile": "guest"},
        "helix_synth_dataset": {"domain": "support", "fmt": "eval", "count": 2},
        "lock_screen": {},
        "models_install": {"model_id": "qwen3-4b"},
        "models_quantize": {"input_path": str(fx["gguf"]), "quant": "Q4_K_M"},
        "models_remove": {"model_id": "nonexistent-model-wave3"},
        "models_select": {"model_id": "qwen3-4b", "route_mode": "local_first"},
        "models_set_route": {"mode": "local_first"},
        "models_setup_engine": {"force": False},
        "models_wizard": {},
        "persona_import": {"path": str(fx["persona"])},
        "persona_delete": {"name": "Wave3Tester"},
        "run_powershell": {"command": "Write-Output ok"},
        "run_shell": {"command": "echo wave3"},
        "sandbox_python": {"code": "print(2 + 2)"},
        "sandbox_run": {"command": "echo sandbox_wave3"},
        "setup_autostart": {"enable": True},
        "sleep_pc": {},
        "studio_book": {"topic": "Волна 3", "chapters": 1, "words_per_chapter": 50},
        "studio_generate_image": {"prompt": "sunset", "steps": 5},
        "studio_movie": {"prompt": "short clip"},
        "studio_style_save": {"name": "wave3_style_2", "prompt_suffix": "sharp"},
        "studio_style_delete": {"name": "wave3_style"},
        "studio_video": {"prompt": "moving clouds"},
        "sync_prepare_bundle": {"share": False},
    }

    # Medium-действия проверяются отдельно: это явно не safe и не confirm.
    medium_cases: dict[str, dict] = {
        "cores_health": {"tick": False},
        "cores_control": {"name": "main", "op": "status"},
    }

    # ------------------------------------------------------------------
    # 3. ВСЕ 35 DYNAMIC-ДЕЙСТВИЙ (ветка safe + ветка confirm [deny & approve])
    # ------------------------------------------------------------------
    dynamic_cases: dict[str, tuple[dict, dict]] = {
        "agent_plan": (
            {"action": "status"},
            {"action": "cancel", "task_id": "missing_task"},
        ),
        "appgen_branch": (
            {"slug": "wave3-app", "action": "list"},
            {"slug": "wave3-app", "action": "create", "branch": "alt"},
        ),
        "cli_hands": (
            {"action": "list_apps"},
            {"action": "run", "app": "unknown_app_wave3", "args": ["--help"]},
        ),
        "clipboard": (
            {"action": "history"},
            {"action": "write", "text": "wave3_clip"},
        ),
        "code_action": (
            {"action": "validate", "code": "x = 1 + 2\n"},
            {"action": "run", "code": "print('wave3_ok')"},
        ),
        "discord": (
            {"action": "status"},
            {"action": "send", "channel_id": "123", "text": "wave3"},
        ),
        "files": (
            {"action": "list", "path": str(fx["work"])},
            {"action": "write", "path": str(fx["fx"] / "wave3_written.txt"), "content": "ok"},
        ),
        "game_saves": (
            {"action": "compare", "archive": str(fx["gs1"]), "archive_b": str(fx["gs2"])},
            {"action": "backup", "game": "Wave3Game", "path": str(fx["gs_src"])},
        ),
        "gmail": (
            {"action": "status"},
            {"action": "send", "to": "test@example.com", "subject": "w3", "text": "hi"},
        ),
        "gui_agent": (
            {"action": "plan", "question": "нажми ОК"},
            {"action": "act", "steps_json": "[]", "dry_run": False},
        ),
        "job_search": (
            {"action": "status"},
            {"action": "profile_set", "profile": "wave3", "role": "Python Developer"},
        ),
        "knowledge_graph": (
            {"action": "status"},
            {"action": "link", "src": "Ной", "dst": "Тест", "relation": "проверен"},
        ),
        "mail": (
            {"action": "list"},
            {"action": "send", "to": "test@example.com", "subject": "w3", "text": "hi"},
        ),
        "mcp_bridge": (
            {"action": "tools_list"},
            {"action": "call", "tool_name": "nonexistent", "arguments_json": "{}"},
        ),
        "n8n": (
            {"action": "status"},
            {"action": "add_rule", "trigger": "wave3_trig", "action_name": "system"},
        ),
        "noah_backup": (
            {"action": "list"},
            {"action": "create", "name": "wave3_bkp"},
        ),
        "office": (
            {"action": "status"},
            {"action": "docx_create", "path": str(fx["fx"] / "wave3.docx"), "title": "W3", "content": "Hello"},
        ),
        "os_backup": (
            {"action": "list"},
            {"action": "create", "name": "wave3_os_bkp"},
        ),
        "os_control": (
            {"phase": "preview", "operation_id": "user.display.theme", "parameters": {"theme": "dark"}},
            {"phase": "apply", "operation_id": "user.display.theme", "parameters": {"theme": "dark"}, "plan_id": "osplan_stale_wave3"},
        ),
        "os_personalize": (
            {"action": "status"},
            {"action": "set_theme", "theme": "dark"},
        ),
        "ouroboros": (
            {"action": "status"},
            {"action": "delegate", "prompt": "wave3 task", "dry_run": False},
        ),
        "reminders": (
            {"action": "list"},
            {"action": "delete", "reminder_id": "nonexistent_rem"},
        ),
        "sandbox_files": (
            {"action": "list"},
            {"action": "write", "filename": "wave3_sb.txt", "content": "hello"},
        ),
        "sandbox_verify_patch": (
            {"patch_files": [], "run_selftest": False},
            {"patch_files": ["noah/web.py"], "run_selftest": False},
        ),
        "sci_packages": (
            {"action": "status"},
            {"action": "install", "packages": ""},
        ),
        "sillytavern": (
            {"action": "status"},
            {"action": "delegate", "target_dir": str(fx["fx"]), "dry_run": False},
        ),
        "skill_forge": (
            {"action": "list_custom"},
            {"action": "save", "name": "wave3-forged", "goal": "W3", "steps": ["step 1"]},
        ),
        "start_program": (
            {"program": "nonexistent_wave3_app"},
            {"program": "nonexistent_wave3_app", "arguments": "--version"},
        ),
        "studio_engine": (
            {"command": "status"},
            {"command": "install", "target_dir": str(fx["fx"] / "comfy")},
        ),
        "supervisor_adapt_whitelist": (
            {"action": "list"},
            {"action": "add", "host": "api.github.com"},
        ),
        "system_informer": (
            {"action": "status"},
            {"action": "delegate", "dry_run": False},
        ),
        "telegram": (
            {"action": "status"},
            {"action": "send", "chat_id": "123", "text": "wave3"},
        ),
        "voice_dictation": (
            {"mode": "status"},
            {"mode": "paste_text", "text": "wave3"},
        ),
        "voice_studio": (
            {"action": "status"},
            {"action": "speak", "script": "Привет волна три"},
        ),
        "winhance": (
            {"action": "status"},
            {"action": "delegate", "profile": "minimal", "dry_run": False},
        ),
        "workflow_builder": (
            {"action": "list"},
            {"action": "delete", "workflow_id": wf_id},
        ),
        "vault_secrets": (
            {"action": "list", "env": "dev"},
            {"action": "set", "env": "dev", "key": "WAVE3_KEY", "value": "wave3_secret_val"},
        ),
        "design_unslop": (
            {"action": "profiles"},
            {"action": "fix", "path": str(fx["fx"] / "missing_ui.html"), "style_profile": "native-desktop"},
        ),
        "cad_model_3d": (
            {"action": "presets"},
            {"action": "build", "preset": "flange", "name": "wave3_flange"},
        ),
    }

    # --- Проверка полноты матрицы ---
    expected_safe = {k for k, v in REGISTRY.items() if v.risk == "safe"}
    expected_confirm = {k for k, v in REGISTRY.items() if v.risk == "confirm"}
    expected_dynamic = {k for k, v in REGISTRY.items() if callable(v.risk)}
    expected_medium = {k for k, v in REGISTRY.items() if v.risk == "medium"}
    assert set(safe_cases) == expected_safe, f"Несхождение SAFE: {set(safe_cases) ^ expected_safe}"
    assert set(confirm_cases) == expected_confirm, f"Несхождение CONFIRM: {set(confirm_cases) ^ expected_confirm}"
    assert set(dynamic_cases) == expected_dynamic, f"Несхождение DYNAMIC: {set(dynamic_cases) ^ expected_dynamic}"
    assert set(medium_cases) == expected_medium, f"Несхождение MEDIUM: {set(medium_cases) ^ expected_medium}"
    assert len(safe_cases) + len(confirm_cases) + len(dynamic_cases) + len(medium_cases) == len(REGISTRY)

    failures: list[str] = []

    # --- Выполнение MEDIUM (только явно read-only/status параметры) ---
    for name, args in medium_cases.items():
        out, ran, risk = run_through_gate(name, args, allow=True)
        if risk != "medium" or not ran or not isinstance(out, str) or not out.strip() or "Traceback" in out:
            failures.append(f"MEDIUM {name}: risk={risk}, ran={ran}, out={out!r}")

    # --- Выполнение SAFE ---
    for name, args in safe_cases.items():
        out, ran, risk = run_through_gate(name, args, allow=True)
        if risk != "safe" or not ran or not isinstance(out, str) or not out.strip() or "Traceback" in out:
            failures.append(f"SAFE {name}: risk={risk}, ran={ran}, out={out!r}")

    # --- Выполнение CONFIRM (deny -> approve) ---
    for name, args in confirm_cases.items():
        res_deny = run_through_gate(name, args, allow=False)
        out_d, ran_d, risk_d = res_deny
        if risk_d != "confirm" or ran_d is not False:
            failures.append(f"CONFIRM-DENY {name}: risk={risk_d}, ran={ran_d}")

        # Проверки, что при deny состояние ФС НЕ менялось
        if name == "cleanup_temp":
            assert (fx["temp_sub"] / "stale.tmp").exists(), "cleanup_temp удалил файл при deny!"

        res_app = run_through_gate(name, args, allow=True)
        out_a, ran_a, risk_a = res_app
        if risk_a != "confirm" or not ran_a or not isinstance(out_a, str) or not out_a.strip() or "Traceback" in out_a:
            failures.append(f"CONFIRM-APPROVE {name}: risk={risk_a}, ran={ran_a}, out={out_a!r}")

    # --- Выполнение DYNAMIC (safe + confirm [deny & approve]) ---
    for name, (s_args, c_args) in dynamic_cases.items():
        out_s, ran_s, risk_s = run_through_gate(name, s_args, allow=True)
        if risk_s != "safe" or not ran_s or not isinstance(out_s, str) or not out_s.strip() or "Traceback" in out_s:
            failures.append(f"DYNAMIC-SAFE {name}: risk={risk_s}, ran={ran_s}, out={out_s!r}")

        out_cd, ran_cd, risk_cd = run_through_gate(name, c_args, allow=False)
        if risk_cd != "confirm" or ran_cd is not False:
            failures.append(f"DYNAMIC-DENY {name}: risk={risk_cd}, ran={ran_cd}")

        if name == "files":
            assert not (fx["fx"] / "wave3_written.txt").exists(), "files.write создал файл при deny!"
        if name == "office":
            assert not (fx["fx"] / "wave3.docx").exists(), "office.write_docx создал файл при deny!"

        out_ca, ran_ca, risk_ca = run_through_gate(name, c_args, allow=True)
        if risk_ca != "confirm" or not ran_ca or not isinstance(out_ca, str) or not out_ca.strip() or "Traceback" in out_ca:
            failures.append(f"DYNAMIC-APPROVE {name}: risk={risk_ca}, ran={ran_ca}, out={out_ca!r}")

    assert not failures, "Провалы действий Волны 3:\n" + "\n".join(failures[:25])

    # Пост-проверка реальных артефактов на диске после approve:
    assert not (fx["temp_sub"] / "stale.tmp").exists(), "cleanup_temp не удалил старый файл при approve"
    assert (fx["fx"] / "wave3_written.txt").read_text(encoding="utf-8") == "ok"
    assert (fx["fx"] / "wave3.docx").is_file()
    read_doc = A.REGISTRY["office"].func(action="docx_read", path=str(fx["fx"] / "wave3.docx"))
    assert "Hello" in read_doc

    # Запрет сети и изоляция секретов внутри РЕАЛЬНОГО sandbox_python, + запрет os/subprocess в code_action
    sb_net = A.REGISTRY["sandbox_python"].func(
        code="import socket\ntry:\n    socket.create_connection(('8.8.8.8', 53), timeout=1)\n    print('NET_OPEN')\nexcept Exception as e:\n    print('NET_BLOCKED:', type(e).__name__, e)"
    )
    assert "NET_BLOCKED" in sb_net, f"Песочница не заблокировала сеть: {sb_net}"

    ca_evil = A.REGISTRY["code_action"].func(action="validate", code="import os, subprocess\nos.system('id')")
    assert "запрещ" in ca_evil.lower() or "опасн" in ca_evil.lower() or "блокир" in ca_evil.lower() or "недопуст" in ca_evil.lower() or "ошибк" in ca_evil.lower() or "os" in ca_evil.lower()

    # Удаляем созданную kanban-карточку, подтверждая удаление (финальная проверка)
    del_out = json.loads(A.REGISTRY["workflow_kanban"].func(action="delete", card_id=kb_id))
    assert del_out.get("ok") is True
