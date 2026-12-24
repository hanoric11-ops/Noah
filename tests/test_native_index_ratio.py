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


def test_native_fuzzy_score_batch_parity_and_fallback(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_fuzzy_score_batch_loaded"):
        pytest.skip("index fuzzy score batch native symbol not loaded")

    q = "raport"
    candidates = ["report", "report.pdf", "invoice_2024.docx", "dogovor.docx", "raport", "", "something"]
    scores = nc.fuzzy_score_batch(q, candidates, min_length_ratio=0.62, min_ratio=0.72)
    assert scores is not None
    assert len(scores) == len(candidates)
    for cand, got in zip(candidates, scores):
        py = difflib.SequenceMatcher(None, q, cand).ratio()
        # Compute the same upper bound as the production path.
        q_len = len(q)
        c_len = len(cand)
        denom = q_len + c_len
        if denom == 0:
            upper_ok = True
        else:
            len_ok = (2 * min(q_len, c_len) / denom) >= 0.62
            if not len_ok:
                upper_ok = False
            else:
                remaining = {}
                for ch in q:
                    remaining[ch] = remaining.get(ch, 0) + 1
                common = 0
                for ch in cand:
                    avail = remaining.get(ch, 0)
                    if avail:
                        common += 1
                        remaining[ch] = avail - 1
                upper_ok = (2 * common / denom) >= 0.72
        if not upper_ok:
            assert got == -2.0, (cand, got, py, "expected filtered")
        else:
            assert got >= 0.0
            assert abs(got - py) < 1e-9, (cand, got, py)

    assert nc.fuzzy_score_batch("abc", []) == []

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.fuzzy_score_batch("abc", ["abc"]) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_name_match_bonus_batch_parity(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_name_match_bonus_batch_loaded"):
        pytest.skip("index name match bonus batch symbol not loaded")

    q = "report"
    candidates = [
        "report.pdf",           # prefix
        "report",               # exact
        "my report final.pdf",  # word boundary
        "reports.txt",          # prefix
        "important_report.txt", # word boundary? underscore not space
        "something.txt",        # none
        "",                     # none
    ]
    got = nc.name_match_bonus_batch(q, candidates)
    assert got == [25, 40, 12, 25, 0, 0, 0]

    assert nc.name_match_bonus_batch("abc", []) == []

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.name_match_bonus_batch("abc", ["abc"]) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_fuzzy_score_rows_parity_and_fallback(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_fuzzy_score_rows_loaded"):
        pytest.skip("index fuzzy score rows native symbol not loaded")

    q = "report"
    name_lowers = [
        "report.txt",          # exact base match
        "raport.txt",          # fuzzy match
        "notes.txt",           # filtered
        "report",              # exact, no ext
        "my_report_final.pdf", # contains-ish but fuzzy check is on whole base
        "",                    # empty
        "договор.pdf",        # cyrillic, filtered
    ]
    exts = [".txt", ".txt", ".txt", "", ".pdf", "", ".pdf"]

    got = nc.fuzzy_score_rows(q, name_lowers, exts, min_length_ratio=0.62, min_ratio=0.72)
    assert got is not None
    assert len(got) == len(name_lowers)

    def _expected_ratio(query: str, candidate: str) -> float:
        # mirror production: compute upper bounds then exact ratio
        q_len = len(query)
        c_len = len(candidate)
        denom = q_len + c_len
        if denom == 0:
            return 1.0
        len_ok = (2 * min(q_len, c_len) / denom) >= 0.62
        if not len_ok:
            return -2.0
        remaining = {}
        for ch in query:
            remaining[ch] = remaining.get(ch, 0) + 1
        common = 0
        for ch in candidate:
            avail = remaining.get(ch, 0)
            if avail:
                common += 1
                remaining[ch] = avail - 1
        if (2 * common / denom) < 0.72:
            return -2.0
        return difflib.SequenceMatcher(None, query, candidate).ratio()

    for nl, ext, g in zip(name_lowers, exts, got):
        base = nl[: -len(ext)] if ext and nl.endswith(ext) else nl
        base_score = _expected_ratio(q, base)
        if base_score >= 0.72:
            exp = base_score
        elif base == nl:
            exp = base_score
        else:
            name_score = _expected_ratio(q, nl)
            if name_score >= 0.72:
                exp = name_score
            elif base_score >= 0.0:
                exp = base_score
            elif name_score >= 0.0:
                exp = name_score
            elif base_score == -1.0 or name_score == -1.0:
                exp = -1.0
            else:
                exp = -2.0
        if exp == -2.0:
            assert g == -2.0, (nl, ext, g, exp)
        elif exp == -1.0:
            assert g == -1.0, (nl, ext, g, exp)
        else:
            assert g >= 0.0
            assert abs(g - exp) < 1e-9, (nl, ext, g, exp)

    assert nc.fuzzy_score_rows("abc", [], []) == []
    assert nc.fuzzy_score_rows("abc", ["a"], [".txt", ".x"]) is None  # length mismatch

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.fuzzy_score_rows("abc", ["abc"], [""]) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_fuzzy_match_rows_parity_and_fallback(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_fuzzy_match_rows_loaded"):
        pytest.skip("index fuzzy match rows native symbol not loaded")

    q = "report"
    name_lowers = ["report.txt", "notes.txt", "raport.txt", "договор.pdf", "report"]
    exts = [".txt", ".txt", ".txt", ".pdf", ""]
    res = nc.fuzzy_match_rows(q, name_lowers, exts, min_length_ratio=0.62, min_ratio=0.72, limit=10)
    assert res is not None
    assert res["fallback_needed"] is False
    # indices 0 (report.txt exact base), 2 (raport fuzzy), 4 (report exact)
    assert res["indices"] == [0, 2, 4]

    # limit
    res2 = nc.fuzzy_match_rows(q, name_lowers, exts, min_length_ratio=0.62, min_ratio=0.72, limit=1)
    assert res2 is not None
    assert res2["indices"] == [0]

    assert nc.fuzzy_match_rows("abc", [], [], limit=10) == {"indices": [], "fallback_needed": False}

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.fuzzy_match_rows("abc", ["abc"], [""], limit=10) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_score_search_rows_parity_and_fallback(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_score_search_rows_loaded"):
        pytest.skip("index score search rows native symbol not loaded")

    q = "report"
    candidates = ["report", "report.txt", "my report", "other", ""]
    got = nc.score_search_rows(q, candidates, base_score=60)
    assert got == [100, 85, 72, 60, 60]

    assert nc.score_search_rows("abc", [], base_score=10) == []

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.score_search_rows("abc", ["abc"], base_score=1) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_native_score_search_rows_topk_parity_and_fallback(monkeypatch):
    import pytest
    import noah.native_core as nc

    _ensure_built()
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    st = nc.reload_native()
    if not st.get("index_score_search_rows_topk_loaded"):
        pytest.skip("index score search rows topk native symbol not loaded")

    q = "report"
    candidates = ["other", "report.txt", "my report", "report", "reports"]
    got = nc.score_search_rows_topk(q, candidates, base_score=60, top_k=3)
    assert got is not None
    # expected scores: other=60, report.txt=85(prefix), my report=72(word), report=100(exact), reports=85(prefix)
    # top3 by score desc, tie by index asc: (3,100), (1,85), (4,85)
    assert got == [(3, 100), (1, 85), (4, 85)]

    assert nc.score_search_rows_topk("abc", [], base_score=1, top_k=5) == []

    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    nc.reload_native()
    assert nc.score_search_rows_topk("abc", ["abc"], base_score=1, top_k=1) is None
    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    nc.reload_native()


def test_prepare_index_rows_parity():
    from noah.fileindex import _prepare_index_rows

    names = [
        "",
        "Report.TXT",
        "файл.txt",
        "Ёлка.MD",
        "кафé.log",  # é needs full Unicode casefold
        "\u212aK_on.txt",  # Kelvin sign lowercases to k in Python
        ".bashrc",
        "..a",
        "a..b",
        "a.b.c.d",
        "file.",
        "...",
        ".tar.gz",
        "файл.оченьдлинноерасширение",  # ext[:12] counts code points
        "İstanbul.txt",  # İ lowercases to two code points in Python
        "no_dot",
        "данные.Ёж",  # ext keeps original case
    ]
    dirs = [
        "",
        "/home/user",
        "/Дом/Документы",
        "/Дом/Ёлка",  # dir_low keeps ё (plain str.lower, no е swap)
        "/tmp/café",
        "/opt/\u212akelvin",
        "/var/log",
        "/a/b",
        "/a/b/c",
        "/x",
        "/y",
        "/z",
        "/w",
        "/v",
        "/u",
        "/t",
        "/s",
    ]
    assert len(names) == len(dirs)

    name_lows, exts, dir_lows = _prepare_index_rows(names, dirs)
    assert name_lows == [n.lower().replace("ё", "е") for n in names]
    assert exts == [os.path.splitext(n)[1][:12] for n in names]
    assert dir_lows == [d.lower() for d in dirs]
    assert _prepare_index_rows([], []) == ([], [], [])

    import pytest

    with pytest.raises(ValueError):
        _prepare_index_rows(["a"], ["b", "c"])


def test_fileindex_scan_rows_match_python_normalization(tmp_path):
    from noah import fileindex

    root = tmp_path / "docs"
    root.mkdir()
    tricky = [
        "Report.TXT", "файл.txt", "Ёлка.MD", ".bashrc", "..a", "a..b",
        "file.", "...", ".tar.gz", "файл.оченьдлинноерасширение",
        "no_dot", "кафé.log", "\u212aK_on.txt",
    ] + [f"extra_{i}.txt" for i in range(16)]  # multi-row batch coverage
    if os.name == "nt":
        # Win32 normalizes trailing dots; these names are covered by the pure normalizer.
        tricky = [name for name in tricky if not name.endswith(".")]
    for i, name in enumerate(tricky):
        (root / name).write_text(f"content {i}", encoding="utf-8")
    sub = root / "Ёлка"
    sub.mkdir()
    (sub / "inner.txt").write_text("inner", encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={"index_enabled": False, "index_roots": [str(root)]},
    )
    try:
        index._scan_all()
        query = (
            "SELECT name, name_low, ext, dir, dir_low FROM files "
            "ORDER BY dir, name"
        )
        rows = index._conn.execute(query).fetchall()
        assert len(rows) == len(tricky) + 1
        for name, name_low, ext, dir_, dir_low in rows:
            assert name_low == name.lower().replace("ё", "е"), name
            assert ext == os.path.splitext(name)[1][:12], name
            assert dir_low == dir_.lower(), dir_
        # Unchanged rescan must keep every normalized column identical.
        index._scan_all()
        rows2 = index._conn.execute(query).fetchall()
        assert rows2 == rows
    finally:
        index.close()


def test_native_batch_fuzzy_ratio_reuses_workspace_without_changing_ties():
    import random
    from noah import native_core

    _ensure_built()
    native_core.reload_native()
    rng = random.Random(2026)
    alphabet = 'abба🙂é'
    candidates = ['a' * 200 + 'b', '', 'ababa', 'babab']
    candidates += [''.join(rng.choices(alphabet, k=rng.randrange(80))) for _ in range(300)]
    for query in ('ababa', 'babab', 'a' * 205, '🙂éбаaba'):
        expected = [difflib.SequenceMatcher(None, query, s, autojunk=False).ratio() for s in candidates]
        assert native_core.fuzzy_ratio_batch(query, candidates) == expected
