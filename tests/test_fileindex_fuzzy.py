"""Regression coverage for the bounded FileIndex fuzzy matcher."""
from __future__ import annotations


def test_fuzzy_scan_uses_quick_ratio_upper_bound_before_full_match(tmp_path, monkeypatch):
    # This test validates the Python fallback path (native disabled).
    monkeypatch.setenv("NOAH_DISABLE_NATIVE", "1")
    from noah import native_core
    native_core.reload_native()

    from noah import fileindex

    index = fileindex.FileIndex(tmp_path / "files.db", cfg={"index_enabled": False, "index_roots": ["/synthetic"]})
    good_path = "/synthetic/qzvornotfounded.txt"
    far_path = "/synthetic/documento_000001.txt"
    rows = []
    for path, name in (
        (good_path, "qzvornotfounded.txt"),
        (far_path, "documento_000001.txt"),
    ):
        parent = "/synthetic"
        rows.append((path, name, name.lower(), ".txt", parent, parent, 12, 1.0))
    index._conn.executemany(
        "INSERT INTO files (path, name, name_low, ext, dir, dir_low, size, mtime) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    index._conn.commit()

    original_ratio = fileindex.difflib.SequenceMatcher.ratio
    ratio_candidates: list[str] = []

    def _record_ratio_call(matcher):
        ratio_candidates.append(matcher.b)
        return original_ratio(matcher)

    monkeypatch.setattr(
        fileindex.difflib.SequenceMatcher, "ratio", _record_ratio_call,
    )
    try:
        matches = index._fuzzy_scan("qzvornotfoundword", limit=10)
        assert [row[0] for row in matches] == [good_path]
        # The similar candidate reaches the exact matcher; the unrelated one
        # is safely rejected by quick_ratio(), an upper bound on ratio().
        assert ratio_candidates == ["qzvornotfounded"]
    finally:
        index.close()
        monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
        native_core.reload_native()


def test_fuzzy_scan_native_path_matches_python_inside_scope(tmp_path, monkeypatch):
    import pytest

    from noah import fileindex, native_core

    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    if not native_core.reload_native().get("index_fuzzy_match_rows_loaded"):
        pytest.skip("C++ fuzzy row matcher not built")

    root = tmp_path / "reports"
    other = tmp_path / "reports-old"
    index = fileindex.FileIndex(tmp_path / "files.db", cfg={"index_enabled": False, "index_roots": [str(root)]})
    query = "отчетдоговру"
    good_name = "отчетдоговору.txt"
    good_path = str(root / good_name)
    original = native_core.fuzzy_match_rows
    native_results = []

    def record_call(*args, **kwargs):
        result = original(*args, **kwargs)
        native_results.append((args[1], result))
        return result

    monkeypatch.setattr(native_core, "fuzzy_match_rows", record_call)
    try:
        rows = [(str(folder / name), name, name, ".txt", str(folder), str(folder).lower(), 12, 1.0)
                for folder, name in ((root, good_name), (root, "календарь.txt"), (other, good_name))]
        index._conn.executemany(
            "INSERT INTO files (path, name, name_low, ext, dir, dir_low, size, mtime) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows,
        )
        index._conn.commit()
        accelerated = index._fuzzy_scan(query, limit=10)
        assert [row[0] for row in accelerated] == [good_path]
        assert sum(names.count(good_name) for names, _ in native_results) == 1
        assert any(result and not result.get("fallback_needed") and result.get("indices")
                   for _, result in native_results)

        with monkeypatch.context() as fallback:
            fallback.setenv("NOAH_DISABLE_NATIVE", "1")
            native_core.reload_native()
            assert index._fuzzy_scan(query, limit=10) == accelerated
    finally:
        index.close()
        native_core.reload_native()
