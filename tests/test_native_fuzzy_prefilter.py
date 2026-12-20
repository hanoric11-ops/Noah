"""Native UTF-8 fuzzy-prefilter parity and compatibility tests."""
from __future__ import annotations

import difflib
import random

import pytest


def _python_upper_bound(
    query: str, candidate: str, *, min_length_ratio: float, min_ratio: float,
) -> bool:
    matcher = difflib.SequenceMatcher(None, query, candidate)
    return (
        matcher.real_quick_ratio() >= min_length_ratio
        and matcher.quick_ratio() >= min_ratio
    )


def test_native_fuzzy_prefilter_matches_python_upper_bound_for_unicode():
    from noah import native_core

    status = native_core.reload_native()
    if not status.get("index_fuzzy_prefilter_loaded"):
        pytest.skip("native fuzzy prefilter is not built")

    cases = (
        (
            "qzvornotfoundword",
            ["qzvornotfounded", "documento_000001.txt", "", "qzvornotfoundword"],
        ),
        ("ёлка", ["елка", "ёлками", "елочки", "ёлка", "кукла"]),
        ("aaaa", ["aaaaa", "aaab", "bbbb", "a" * 12]),
        ("", ["", "abc", "яя"]),
        ("ÅЖ汉🙂e\u0301", ["ÅЖ汉🙂e\u0301", "e\u0301🙂汉ЖÅ", "åж汉🙂é"]),
    )
    thresholds = ((0.62, 0.72), (0.0, 0.0), (0.0, 0.9), (1.0, 0.5))
    for query, candidates in cases:
        for min_length_ratio, min_ratio in thresholds:
            actual = native_core.fuzzy_upper_bound_mask(
                query, candidates,
                min_length_ratio=min_length_ratio,
                min_ratio=min_ratio,
            )
            expected = [
                _python_upper_bound(
                    query, candidate,
                    min_length_ratio=min_length_ratio,
                    min_ratio=min_ratio,
                )
                for candidate in candidates
            ]
            assert actual == expected

    rng = random.Random(20261202)
    alphabet = "aAbBxyz019_åÅёж漢字🙂e\u0301"
    for _ in range(32):
        query = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 36)))
        candidates = [
            "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 36)))
            for _ in range(64)
        ]
        actual = native_core.fuzzy_upper_bound_mask(query, candidates)
        expected = [
            _python_upper_bound(
                query, candidate, min_length_ratio=0.62, min_ratio=0.72,
            )
            for candidate in candidates
        ]
        assert actual == expected


def test_native_c_abi_rejects_invalid_utf8_and_offsets():
    import ctypes

    from noah import native_core

    if not native_core.native_status().get("index_fuzzy_prefilter_loaded"):
        pytest.skip("native fuzzy prefilter is not built")
    native_fn = native_core._NAT.index_fuzzy_prefilter
    query_buffer = ctypes.create_string_buffer(b"\xff", 2)
    candidate_buffer = ctypes.create_string_buffer(b"valid", 6)
    query_ptr = ctypes.cast(query_buffer, ctypes.POINTER(ctypes.c_uint8))
    candidates_ptr = ctypes.cast(candidate_buffer, ctypes.POINTER(ctypes.c_uint8))
    offsets = (ctypes.c_int32 * 1)(0)
    lengths = (ctypes.c_int32 * 1)(5)
    output = (ctypes.c_uint8 * 1)()

    assert native_fn(
        query_ptr, 1, candidates_ptr, 5, offsets, lengths, 1,
        0.62, 0.72, output, 1,
    ) == -1

    valid_query = ctypes.create_string_buffer(b"query", 6)
    offsets[0] = 4
    assert native_fn(
        ctypes.cast(valid_query, ctypes.POINTER(ctypes.c_uint8)), 5,
        candidates_ptr, 5, offsets, lengths, 1,
        0.62, 0.72, output, 1,
    ) == -1


def test_fileindex_native_batches_match_python_fallback(tmp_path, monkeypatch):
    from noah import fileindex, native_core

    if not native_core.native_status().get("index_fuzzy_prefilter_loaded"):
        pytest.skip("native fuzzy prefilter is not built")

    index = fileindex.FileIndex(tmp_path / "fuzzy.db", cfg={"index_enabled": False, "index_roots": ["/synthetic"]})
    rows = []
    names = (
        "documento_000001.txt",
        "zzzzzzzzzzzzzzzz.txt",
        "documento_000002.txt",
        "qzvornotfounded.txt",
    )
    for row_id, name in enumerate(names):
        path = f"/synthetic/{row_id:04d}/{name}"
        parent = f"/synthetic/{row_id:04d}"
        rows.append((path, name, name.lower(), ".txt", parent, parent.lower(), 12, 1.0))
    index._conn.executemany(
        "INSERT INTO files (path, name, name_low, ext, dir, dir_low, size, mtime) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    index._conn.commit()

    native_match_rows = native_core.fuzzy_match_rows
    native_prefilter = native_core.fuzzy_upper_bound_mask
    native_calls: list[list[str]] = []

    def _record_match_rows(query, candidates, *args, **kwargs):
        native_calls.append(list(candidates))
        return native_match_rows(query, candidates, *args, **kwargs)

    def _record_prefilter(query, candidates, **kwargs):
        native_calls.append(list(candidates))
        return native_prefilter(query, candidates, **kwargs)

    # _fuzzy_scan prefers the native match-rows fast path and only reaches
    # the upper-bound prefilter in its fallback chain, so record both.
    monkeypatch.setattr(native_core, "fuzzy_match_rows", _record_match_rows)
    monkeypatch.setattr(native_core, "fuzzy_upper_bound_mask", _record_prefilter)
    try:
        native_matches = index._fuzzy_scan("qzvornotfoundword", limit=1)
        assert native_calls, "later native batches should be exercised"
        assert [row[0] for row in native_matches] == [rows[-1][0]]

        # Disable every optional native fuzzy op to force the Python path.
        for attr in (
            "index_fuzzy_match_rows", "index_fuzzy_score_rows",
            "index_fuzzy_prefilter", "index_fuzzy_ratio",
            "index_fuzzy_ratio_batch", "index_fuzzy_score_batch",
        ):
            monkeypatch.setattr(native_core._NAT, attr, None)
        fallback_matches = index._fuzzy_scan("qzvornotfoundword", limit=1)
        assert native_matches == fallback_matches
    finally:
        index.close()


def test_invalid_surrogate_uses_optional_python_fallback():
    from noah import native_core

    assert native_core.fuzzy_upper_bound_mask("\ud800", ["valid"]) is None


def test_old_compatible_index_library_may_omit_optional_prefilter(tmp_path, monkeypatch):
    from noah import native_core

    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    monkeypatch.setattr(native_core, "_NATIVE_BUILD", tmp_path)
    binary = tmp_path / f"noah_native_index{native_core._ext()}"
    binary.touch()
    abi_symbol, required_symbols = native_core._NATIVE_ABI_CONTRACTS["noah_native_index"]

    class _Function:
        restype = None
        argtypes = None

        def __init__(self, result=0):
            self.result = result

        def __call__(self, *_args):
            return self.result

    class _LegacyIndex:
        pass

    legacy = _LegacyIndex()
    setattr(legacy, abi_symbol, _Function(native_core._NATIVE_ABI_VERSION))
    for symbol in required_symbols:
        setattr(legacy, symbol, _Function())
    monkeypatch.setattr(native_core.ctypes, "CDLL", lambda _path: legacy)

    loaded = native_core._load_lib("noah_native_index")
    assert loaded is legacy
    assert getattr(loaded, "noah_index_fuzzy_prefilter_utf8", None) is None
