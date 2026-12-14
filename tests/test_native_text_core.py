"""Parity tests for the optional C++ text native core (dialogue tokens / words)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ensure_built() -> None:
    import pytest

    build_dir = ROOT / "native" / "build"
    if shutil.which("cmake"):
        if not (build_dir / "CMakeCache.txt").is_file():
            cfg = subprocess.run(
                ["cmake", "-S", str(ROOT / "native"), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert cfg.returncode == 0, f"cmake configure failed:\n{cfg.stdout}\n{cfg.stderr}"
        res = subprocess.run(
            ["cmake", "--build", str(build_dir), "--config", "Release", "--parallel"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res.returncode == 0, f"native build failed:\n{res.stdout}\n{res.stderr}"
    elif shutil.which("make"):
        res = subprocess.run(
            ["make", "-j4", "-C", str(ROOT / "native")],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res.returncode == 0, f"native build failed:\n{res.stdout}\n{res.stderr}"
    else:
        import noah.native_core as nc

        st = nc.reload_native()
        if not st.get("text_loaded"):
            pytest.skip("no compiler and no prebuilt text native library")


def test_native_dialogue_tokens_and_words_parity(monkeypatch):
    import pytest

    _ensure_built()

    import noah.native_core as nc
    from noah.memory import _dialogue_tokens_py
    from noah.mind.memory import _words_py

    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("text_loaded"):
        pytest.skip("text native library not loaded")

    dialogue_cases = [
        "",
        "привет мир",
        "Привет, мир! Это тест Ноя.",
        "ёжик ещё всё ЕЩЁ ВСЁ",
        "как что это для или при про без над под",
        "hello world this is a test for you and me",
        "a b c ab cd ef",
        "длинноеслово проверка стемминга",
        "Mixed русский and English 123 числа",
        "Ной, запомни: у меня проект Noah на Python и C++",
        "   ... !!! ??? ",
        "слово " * 200,
        "Привет Ёжик Ещё Всё",
        "token1 token2 token3 token1 token2",
        "Kelvin test",
        "hello-world test_case foo.bar",
    ]
    for text in dialogue_cases:
        native = nc.dialogue_tokens_native(text)
        assert native == _dialogue_tokens_py(text), text

    if st.get("text_extract_words_loaded"):
        word_cases = [
            "",
            "Привет, мир! Это тест Ноя.",
            "ёжик ёлка ЁЖИК",
            "hello world 123",
            "abc-def_ghi.jkl",
            "один два два три",
            "Kelvin test",
            "İstanbul",
            "Straße",
            "Ärger Ökonom Über",
            "Mixed Русский English 123",
            "a b ab",
            "   ... !!! ",
            "Ёёёё",
            "A" * 200,
        ]
        for text in word_cases:
            native = nc.extract_words_native(text)
            assert native == _words_py(text), text

    # Fallback path must keep identical behavior.
    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    st2 = nc.reload_native()
    assert st2.get("text_loaded") is False
    for text in dialogue_cases[:6]:
        # memory._dialogue_tokens() uses native when available; with native
        # disabled it must follow the Python fallback.
        from noah.memory import _dialogue_tokens

        assert _dialogue_tokens(text) == _dialogue_tokens_py(text)
    from noah.mind.memory import _words

    for text in ["Привет, мир!", "ёжик ёлка", "Kelvin test"]:
        assert _words(text) == _words_py(text)

    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_normalize_lower_utf8(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("text_normalize_lower_loaded"):
        pytest.skip("text normalize lower native symbol not loaded")

    cases = [
        ("", ""),
        ("Hello World", "hello world"),
        ("ПРИВЕТ Ёжик", "привет ежик"),
        ("Test Тест 123", "test тест 123"),
        ("ёжик ЁЖИК", "ежик ежик"),
        ("ABC def", "abc def"),
    ]
    for inp, expected in cases:
        got = nc.normalize_lower_native(inp)
        assert got == expected, (inp, got, expected)

    # non-Russian unicode should ask for Python fallback
    assert nc.normalize_lower_native("Ärger") is None
    assert nc.normalize_lower_native("über") is None

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.normalize_lower_native("ABC") is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_fileindex_translit_and_layout_parity(monkeypatch):
    import pytest
    import noah.native_core as nc
    from noah.fileindex import _swap_layout_py, _ru_to_lat_py, _lat_to_ru_py

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not (st.get("text_swap_layout_loaded") and st.get("text_ru_to_lat_loaded") and st.get("text_lat_to_ru_loaded")):
        pytest.skip("fileindex text transform native symbols not loaded")

    cases = [
        "",
        "hello",
        "привет",
        "КИРА",
        "ёжик",
        "Ёжик",
        "RIBF",
        "Ghbdtn",
        "rbhf",
        "кира",
        "test.txt",
        "Договор 2024",
        "йцукенгшщзхъфывапролджэячсмитьбюё",
        "qwertyuiop[]asdfghjkl;'zxcvbnm,.`",
        "123 !@#",
        "смета_q1",
        "photo",
        "фото",
        "Hello World",
        "schet schuka yozhik zhuk chay",
    ]
    for s in cases:
        assert nc.swap_layout_native(s) == _swap_layout_py(s), ("swap", s)
        assert nc.ru_to_lat_native(s) == _ru_to_lat_py(s), ("ru2lat", s)
        assert nc.lat_to_ru_native(s) == _lat_to_ru_py(s), ("lat2ru", s)

    # non-Russian unicode should fallback to Python
    assert nc.swap_layout_native("Ärger") is None
    assert nc.ru_to_lat_native("über") is None
    assert nc.lat_to_ru_native("naïve") is None

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.swap_layout_native("abc") is None
    assert nc.ru_to_lat_native("abc") is None
    assert nc.lat_to_ru_native("abc") is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_expand_file_query_parity(monkeypatch):
    import pytest
    import noah.native_core as nc
    from noah.fileindex import expand_query_py

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("text_expand_file_query_loaded"):
        pytest.skip("expand file query native symbol not loaded")

    cases = [
        "", "a", "ab", "кира", "kira", "dogovor", "договоры", "ribf",
        "отчёт за март", "KIRA", "Привет Мир", "schet", "report",
        "договор 2024", "my_file%", "  hello  world  ", "ёжик", "Фото",
        "invoice_2024", "тест", "ssh ключ", "resume.pdf", "ДОГОВОРЫ",
        "папка проектов", "file-name_v2",
    ]
    for s in cases:
        got = nc.expand_file_query_native(s)
        expected = expand_query_py(s)
        assert got == expected, (s, got, expected)

    # non-Russian unicode should fallback to Python
    assert nc.expand_file_query_native("Ärger") is None

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.expand_file_query_native("abc") is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()
