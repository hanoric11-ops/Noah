"""Тест сборки exe (требование №13, подготовка инфраструктуры).

PyInstaller не установлен в тест-окружении — проверяется структура
скрипта build_exe.py: проверка окружения, очистка, ключевые шаги
сборки и связь с runtime-манифестом. Сборку проверяем на ПК.
"""
import subprocess
import sys
from pathlib import Path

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
    # ключевые элементы сборки
    assert "--onefile" in text and "--name" in text and "Noah" in text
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
    assert "Проверка личных следов" in out.stdout
