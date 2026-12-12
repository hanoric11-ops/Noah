"""Regression coverage for the bounded FileIndex fuzzy matcher."""
from __future__ import annotations


def test_fuzzy_scan_uses_quick_ratio_upper_bound_before_full_match(tmp_path, monkeypatch):
    from noah import fileindex

    index = fileindex.FileIndex(tmp_path / "files.db", cfg={"index_enabled": False})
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
