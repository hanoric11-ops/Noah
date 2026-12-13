"""Parity tests for the optional C++ fuzzy ratio in the native index core."""
from __future__ import annotations

import difflib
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
        if not st.get("index_loaded"):
            pytest.skip("no compiler and no prebuilt index native library")


def test_native_fuzzy_ratio_matches_python_for_short_strings(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_fuzzy_ratio_loaded"):
        pytest.skip("index fuzzy ratio native symbol not loaded")

    cases = [
        ("", ""),
        ("a", ""),
        ("", "b"),
        ("hello", "hello"),
        ("hello", "helo"),
        ("report", "raport"),
        ("договор", "договора"),
        ("invoice", "invioce"),
        ("kira", "kira"),
        ("test_file.txt", "testfile.txt"),
        ("длинноеслово", "длинноеслова"),
        ("windows", "widnows"),
        ("привет", "превет"),
        ("readme.md", "readm.md"),
        ("config.json", "confg.json"),
        ("налоговая_декларация.pdf", "налоговая декларация.pdf"),
    ]
    for a, b in cases:
        native = nc.fuzzy_ratio(a, b)
        py = difflib.SequenceMatcher(None, a, b).ratio()
        assert native is not None
        assert abs(native - py) < 1e-9, (a, b, native, py)

    # Fallback when disabled.
    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    st2 = nc.reload_native()
    assert st2.get("index_fuzzy_ratio_loaded") is False
    assert nc.fuzzy_ratio("abc", "abc") is None

    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_fuzzy_ratio_batch_parity_and_fallback(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_fuzzy_ratio_batch_loaded"):
        pytest.skip("index fuzzy ratio batch native symbol not loaded")

    query = "raport"
    candidates = ["report.pdf", "invoice_2024.docx", "dogovor.docx", "raport", "something", ""]
    ratios = nc.fuzzy_ratio_batch(query, candidates)
    assert ratios is not None
    assert len(ratios) == len(candidates)
    for cand, got in zip(candidates, ratios):
        expected = difflib.SequenceMatcher(None, query, cand).ratio()
        assert abs(got - expected) < 1e-9, (cand, got, expected)

    assert nc.fuzzy_ratio_batch("abc", []) == []

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.fuzzy_ratio_batch("abc", ["abc"]) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()
