"""Тест сборки exe (требование №13, подготовка инфраструктуры).

PyInstaller не установлен в тест-окружении — проверяется структура
скрипта build_exe.py: проверка окружения, очистка, ключевые шаги
сборки и связь с runtime-манифестом. Сборку проверяем на ПК.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_exe.py"


def test_build_script_exists_and_parses():
    assert SCRIPT.is_file(), "scripts/build_exe.py не найден"
    out = subprocess.run(
        [sys.executable, "-m", "py_compile", str(SCRIPT)],
        capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_build_script_structure():
    text = SCRIPT.read_text(encoding="utf-8")
    # ключевые элементы сборки (LGPLv3-совместимый onedir + исключение GPL av)
    assert "--onedir" in text and "--name" in text and "Noah" in text
    assert "--exclude-module" in text and '"av"' in text
    assert "Noah Personal Non-Commercial License" in text
    assert "LICENSES" in text
    assert "run_noah.py" in text
    assert "build_manifest" in text  # runtime-манифест
    assert "PyInstaller" in text
    assert "--clean" in text
    # v0.34.8: версионная метка + проверка целостности
    assert "--version-file" in text
    assert "целостность" in text
    assert "ProductVersion" in text
    assert "--console" in text


def test_build_clean_mode_works():
    """--clean должен работать без PyInstaller (чистка артефактов)."""
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "--clean"],
        capture_output=True, text=True, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr
    assert "Очищено" in out.stdout


def test_build_without_pyinstaller_is_honest():
    """Без PyInstaller — честный отчёт, не ложный успех."""
    out = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True, text=True, cwd=str(ROOT))
    # либо готов (если PyInstaller установлен), либо честная причина
    assert "Сборка готова" in out.stdout or "PyInstaller не установлен" in out.stdout


def test_prepare_release_script():
    """v0.34.7 (пункт 7/13): скрипт подготовки релиза коммерческого продукта."""
    from pathlib import Path as _P
    script = _P(ROOT) / "scripts" / "prepare_release.py"
    assert script.is_file()
    text = script.read_text(encoding="utf-8")
    # ключевые элементы
    for token in ("_check_tree", "_actions_summary", "_skills_summary",
                  "_icons_summary", "build_report", "downloads.json",
                  "hwprobe.json"):
        assert token in text, f"нет {token}"


def test_prepare_release_runs_check():
    """v0.34.7: скрипт --check запускается и проверяет чистоту."""
    import subprocess
    import sys
    out = subprocess.run(
        [sys.executable, "scripts/prepare_release.py", "--check"],
        capture_output=True, text=True, cwd=str(ROOT), timeout=60)
    assert out.returncode == 0, out.stderr
    assert "Проверка готовности релиза" in out.stdout


def test_installer_assets_disclaimer_and_prefs_integration(tmp_path, monkeypatch):
    """Инсталлятор (24-bit BMP, отказ от ответственности, пути/профили) + фиксы frozen/remote."""
    import json
    from PIL import Image
    from noah import __version__
    from noah import config as cfgmod
    from noah import firstrun as fr
    from noah.actions import system as sys_act
    from noah.remote.relay_client import verify_tunnel_client_auth
    from scripts import build_exe as be

    # 1. Ассеты графического установщика (баннеры + RU/EN лицензия + ISS страницы)
    bdir = tmp_path / "inst_build"
    assets = be.generate_installer_assets(build_dir=bdir, version_str=__version__)
    for key in ("banner", "small", "license_ru", "license_en"):
        assert assets[key].is_file(), f"missing {key}"

    im_b = Image.open(assets["banner"])
    assert im_b.format == "BMP" and im_b.mode == "RGB"
    im_s = Image.open(assets["small"])
    assert im_s.format == "BMP" and im_s.mode == "RGB"

    ru_txt = assets["license_ru"].read_text(encoding="utf-8-sig")
    en_txt = assets["license_en"].read_text(encoding="utf-8-sig")
    assert "НЕ НЕСУТ ОТВЕТСТВЕННОСТИ" in ru_txt
    assert "BEAR NO RESPONSIBILITY" in en_txt

    iss_path = be.write_installer_script(__version__)
    try:
        iss_body = iss_path.read_text(encoding="utf-8-sig")
        for token in (
            f"Noah-Setup-v{__version__}",
            "LicenseAcceptedRadio.Checked := False",
            "function ShouldSkipPage(PageID: Integer): Boolean",
            "Result := WizardSilent and",
            "ModelsDirPage",
            "ProfilePage",
            "UxOptionsPage",
            "UxOptionsPage.Values[0]",
            "installer_prefs.json",
            "wizard_banner.bmp",
            "wizard_small.bmp",
            "AddBackslash(WizardDirValue)",
        ):
            assert token in iss_body, f"В ISS не найден {token}"
        assert "UxOptionsPage.Checked" not in iss_body
        uninstall = iss_body.split("[UninstallDelete]", 1)[1].split("[Run]", 1)[0]
        assert r'Type: files; Name: "{commonappdata}\Noah\installer_prefs.json"' in uninstall
        # {app} нельзя разворачивать в InitializeWizard() до выбора каталога (Runtime error)
        init_wiz = iss_body.split("procedure InitializeWizard();", 1)[1].split("procedure CurPageChanged(", 1)[0]
        assert "{app}" not in init_wiz, "ExpandConstant('{app}') внутри InitializeWizard вызовет Runtime error"
    finally:
        be._clean_artifacts()

    # 2. Втягивание installer_prefs.json в config.py и профили firstrun
    from noah import paths as paths_mod
    from noah import modelstore as ms_mod
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("NOAH_DATA_DIR", raising=False)
    app_dir = tmp_path / "app"
    data_dir = tmp_path / "appdata"
    app_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    custom_models = tmp_path / "D_Models"
    custom_models.mkdir(parents=True, exist_ok=True)
    (app_dir / "installer_prefs.json").write_text(
        json.dumps({
            "disclaimer_accepted": True,
            "disclaimer_version": f"v{__version__}",
            "models_dir": str(custom_models),
            "setup_profile": "lite",
            "show_avatar": False,
            "remote_enabled": True,
            "auto_adapt_whitelist": True,
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(paths_mod, "_config_override", None)
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(cfgmod, "BASE_DIR", app_dir)
    monkeypatch.setattr(cfgmod, "RESOURCE_DIR", app_dir)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(cfgmod, "_DEFAULT_CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(cfgmod, "app_data_dir", lambda: data_dir)
    monkeypatch.setattr(ms_mod, "app_data_dir", lambda: data_dir)

    loaded = cfgmod.load()
    assert loaded["legal"]["disclaimer_accepted"] is True
    assert loaded["brains"]["setup_profile"] == "lite"
    assert loaded["brains"]["models_dir"] == str(custom_models)
    assert loaded["ui"]["show_avatar"] is False

    # The bundled template must not swallow the installer choices.
    (app_dir / "config.default.json").write_text(json.dumps({
        "brains": {"models_dir": "bundled-path", "setup_profile": "recommended"},
        "ui": {"show_avatar": True},
    }), encoding="utf-8")
    loaded = cfgmod.load()
    assert loaded["brains"]["models_dir"] == str(custom_models)
    assert loaded["brains"]["setup_profile"] == "lite"
    assert loaded["ui"]["show_avatar"] is False

    # An upgrade fills absent preferences, never overwrites saved user values.
    (data_dir / "config.json").write_text(json.dumps({
        "brains": {"models_dir": "user-path"}, "remote": {"enabled": False},
    }), encoding="utf-8")
    loaded = cfgmod.load()
    assert loaded["brains"]["models_dir"] == "user-path"
    assert loaded["remote"]["enabled"] is False
    assert loaded["ui"]["show_avatar"] is False

    # Explicitly isolated profiles must not inherit machine installer options.
    override = tmp_path / "isolated-config.json"
    override.write_text('{"brains": {"models_dir": "isolated"}}', encoding="utf-8")
    monkeypatch.setenv("NOAH_CONFIG_PATH", str(override))
    loaded = cfgmod.load()
    assert loaded["brains"]["models_dir"] == "isolated"
    assert loaded["ui"]["show_avatar"] == cfgmod.DEFAULTS["ui"]["show_avatar"]
    assert not loaded["legal"]["disclaimer_accepted"]
    monkeypatch.delenv("NOAH_CONFIG_PATH")

    # Профиль manual отключает автозагрузку
    monkeypatch.setattr(cfgmod, "load", lambda: {"brains": {"setup_profile": "manual"}})
    assert fr.needs_auto_provision() is False

    # План уважает setup_profile="lite" и сохранённый models_dir
    monkeypatch.setattr(cfgmod, "load", lambda: {"brains": {"setup_profile": "lite", "models_dir": str(custom_models)}})
    monkeypatch.setattr(fr.hwprobe, "probe", lambda: {"ram_gb": 32, "cpu_cores": 12, "gpus": [{"vram_gb": 12}], "disk_free_gb": 100})
    plan = fr.build_full_stack_plan()
    assert plan["setup_profile"] == "lite"
    assert str(custom_models) == plan["models_dir"]

    # 3. Query param fallback device_id для trusted_devices (WebView/iframe)
    ok_q, code_q, _ = verify_tunnel_client_auth(
        path="/",
        local_token="tok1",
        headers={"X-Noah-Token": "tok1"},
        query="token=tok1&device_id=pixel-8",
        trusted_devices=["pixel-8"],
    )
    assert ok_q and code_q == 200
    bad_q, code_b, _ = verify_tunnel_client_auth(
        path="/",
        local_token="tok1",
        headers={"X-Noah-Token": "tok1"},
        query="token=tok1&device_id=stranger",
        trusted_devices=["pixel-8"],
    )
    assert not bad_q and code_b == 403

    # 4. _resource_file предпочитает RESOURCE_DIR (frozen _MEIPASS)
    res_dir = tmp_path / "meipass"
    (res_dir / "assets").mkdir(parents=True, exist_ok=True)
    calc_res = res_dir / "assets" / "calculator.html"
    calc_res.write_text("<html>calc</html>", encoding="utf-8")
    monkeypatch.setattr(sys_act, "RESOURCE_DIR", res_dir)
    monkeypatch.setattr(sys_act, "BASE_DIR", tmp_path / "ro_base")
    assert sys_act._resource_file("assets", "calculator.html") == calc_res

    # 5. CLI --version у run_noah.py
    ver_out = subprocess.run(
        [sys.executable, str(ROOT / "run_noah.py"), "--version"],
        capture_output=True, text=True, cwd=str(ROOT), timeout=30,
    )
    assert ver_out.returncode == 0
    assert __version__ in ver_out.stdout



def test_release_defaults_do_not_pin_source_machine_models():
    from noah.config import DEFAULTS
    from scripts.prepare_release import sanitize_commercial_config

    source = {'brains': {'models_dir': '/source/models', 'route_mode': 'cloud_first',
                         'local': {'provider': 'ollama', 'model': 'source-only'},
                         'roles': {'chat': 'source-only'},
                         'task_models': {'chat': {'local_model': 'source-only'}}}}
    result = sanitize_commercial_config(source)
    assert result['brains'] == DEFAULTS['brains']
    assert result['brains']['local']['model'] == 'auto'
    assert source['brains']['local']['model'] == 'source-only'


def test_runtime_smoke_rejects_incomplete_packaged_catalog(tmp_path, monkeypatch):
    import importlib
    import noah
    import run_noah

    monkeypatch.setattr(noah, 'RESOURCE_DIR', tmp_path)
    monkeypatch.setattr(importlib, 'import_module', lambda name: None)
    for resource in ('Noah.png', 'assets/calculator.html', 'assets/sound_samples/tone_440hz.wav',
                     'noah/ui/web3d/index.html'):
        file = tmp_path / resource
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    folder = tmp_path / 'docs' / 'skills' / 'example'
    folder.mkdir(parents=True)
    manifest = folder.parent / 'MANIFEST.md'
    manifest.write_text('- **example**\n', encoding='utf-8')
    report = tmp_path / "smoke.txt"
    # A PyInstaller windowed process does not have a standard output stream.
    with monkeypatch.context() as patch:
        patch.setattr(run_noah.sys, "stdout", None)
        result = run_noah._run_smoke_check(report)
    assert result == 1
    assert "Bundled skill catalog does not match" in report.read_text(encoding="utf-8")
    (folder / 'SKILL.md').write_text('---\nname: example\ndescription: test\n---\nBody', encoding='utf-8')
    assert run_noah._run_smoke_check(report) == 0
    assert report.read_text(encoding="utf-8").startswith("SMOKE OK:")
    from noah import native_core

    with monkeypatch.context() as patch:
        patch.setenv("NOAH_SMOKE_REQUIRE_NATIVE", "1")
        patch.setattr(native_core, "native_status", lambda: {})
        assert run_noah._run_smoke_check(report) == 1
        assert "required ABI symbols did not load" in report.read_text(encoding="utf-8")
        patch.setattr(native_core, "native_status", lambda: dict.fromkeys(
            ("io_loaded", "index_loaded", "game_loaded", "text_loaded",
             "index_fuzzy_ratio_batch_loaded"), True))
        patch.setattr(native_core, "fuzzy_ratio_batch", lambda *_: [1.0, 5 / 6, 0.0])
        assert run_noah._run_smoke_check(report) == 0
        assert "Native C++ modules and fuzzy search: OK" in report.read_text(encoding="utf-8")

    import qrcode

    def unavailable(_value):
        raise ImportError("fixture-private-detail")

    monkeypatch.setattr(qrcode, "make", unavailable)
    assert run_noah._run_smoke_check(report) == 1
    text = report.read_text(encoding="utf-8")
    assert "QR rendering failed: ImportError" in text and "fixture-private-detail" not in text


def test_windows_and_source_release_ignore_build_machine_config(tmp_path, monkeypatch):
    import json
    import zipfile
    from scripts import build_exe, prepare_release

    (tmp_path / 'config.json').write_text(json.dumps({'user_name': 'PRIVATE_FIXTURE',
        'paths': {'data_dir': '/PRIVATE_FIXTURE'}, 'unrecognized': 'PRIVATE_FIXTURE'}), encoding='utf-8')
    package = tmp_path / 'noah'
    package.mkdir()
    (package / 'known.py').write_text('# source', encoding='utf-8')
    (package / 'local-notes.txt').write_text('PRIVATE_FIXTURE', encoding='utf-8')
    docs = tmp_path / 'docs'
    docs.mkdir()
    (docs / 'REPOSITORY_SECURITY.md').write_text('PRIVATE_FIXTURE', encoding='utf-8')
    monkeypatch.setattr(build_exe, 'ROOT', tmp_path)
    monkeypatch.setattr(prepare_release, 'ROOT', tmp_path)
    monkeypatch.setattr(prepare_release, '_tracked_paths', lambda: {'noah/known.py', 'config.json', 'docs/REPOSITORY_SECURITY.md'})
    config = build_exe._write_sanitized_default_config(tmp_path / 'generated.json')
    assert 'PRIVATE_FIXTURE' not in config.read_text(encoding='utf-8')
    archive, _, _ = prepare_release.pack_portable_release(tmp_path / 'out')
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        assert any(name.endswith('/known.py') for name in names)
        assert not any(name.endswith(('/local-notes.txt', '/REPOSITORY_SECURITY.md')) for name in names)
        configs = [name for name in names if name.endswith('/config.json')]
        assert len(configs) == 1 and b'PRIVATE_FIXTURE' not in zf.read(configs[0])


def test_windows_installer_rejects_excluded_native_media_before_compiling(tmp_path, monkeypatch):
    from scripts import build_exe

    monkeypatch.setattr(build_exe, 'ROOT', tmp_path)
    bundle = tmp_path / 'dist' / 'Noah'
    native = bundle / '_internal' / 'PySide6'
    native.mkdir(parents=True)
    (bundle / 'Noah.exe').touch()
    (native / 'Qt6Core.dll').touch()
    codec = native / 'avcodec-61.dll'
    codec.touch()
    iss = tmp_path / 'Noah.iss'
    iss.touch()
    monkeypatch.setattr(build_exe, 'find_iscc', lambda: pytest.fail('compiler must not start'))
    assert build_exe._excluded_media_files(bundle) == [codec]
    ok, message, setup = build_exe.compile_installer(iss, require=True)
    assert not ok and setup is None and 'медиабиблиотеки' in message
    assert codec.exists()

    assert build_exe._strip_excluded_media(bundle) == 1
    assert not codec.exists() and (native / 'Qt6Core.dll').is_file()
    assert build_exe._strip_excluded_media(bundle) == 0


def test_native_packaging_requires_explicit_complete_bundle(tmp_path):
    import os

    import pytest

    from scripts import build_exe as be

    with pytest.raises(ValueError, match='noah_native_io.dll'):
        be._native_binary_arguments(tmp_path)
    for name in be._NATIVE_DLL_NAMES:
        (tmp_path / name).write_bytes(b'dll fixture')
    (tmp_path / 'unrelated.dll').touch()
    args = be._native_binary_arguments(tmp_path)
    assert args[::2] == ['--add-binary'] * 4
    assert args[1::2] == [f'{tmp_path / name}{os.pathsep}native/build' for name in be._NATIVE_DLL_NAMES]
