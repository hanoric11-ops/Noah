"""Compatibility gates for optional Native Core shared libraries."""
from __future__ import annotations


class _StubFunction:
    def __init__(self, result: int = 0) -> None:
        self.result = result
        self.restype = None

    def __call__(self, *_args):
        return self.result


def _stub_library(abi_symbol: str, required_symbols: tuple[str, ...], version: int,
                  *, omit: str | None = None):
    class _Library:
        pass

    lib = _Library()
    setattr(lib, abi_symbol, _StubFunction(version))
    for symbol in required_symbols:
        if symbol != omit:
            setattr(lib, symbol, _StubFunction())
    return lib


def test_native_core_facade_preserves_domain_api_and_shared_registry():
    from noah import native_core
    from noah._native_core import audio, game, index, registry

    assert native_core._NAT is registry._NAT
    assert native_core._ctypes_i16_array is audio._ctypes_i16_array
    assert native_core._numpy_rms_pcm16le_if_loaded is audio._numpy_rms_pcm16le_if_loaded
    assert native_core.rms_i16 is audio.rms_i16
    assert native_core.rms_pcm16le is audio.rms_pcm16le
    assert native_core.pcm16le_to_float32_with_rms is audio.pcm16le_to_float32_with_rms
    assert native_core.pcm16le_decimate_to_float32_with_rms is audio.pcm16le_decimate_to_float32_with_rms
    assert native_core.pcm16le_resample_linear_to_float32_with_rms is audio.pcm16le_resample_linear_to_float32_with_rms
    assert native_core.vad_active_i16 is audio.vad_active_i16
    assert native_core.aec_subtract_i16 is audio.aec_subtract_i16
    assert native_core.fast_fnv1a is index.fast_fnv1a
    assert native_core.fuzzy_upper_bound_mask is index.fuzzy_upper_bound_mask
    assert native_core.count_files_fast is index.count_files_fast
    assert native_core.smooth_pos is game.smooth_pos
    assert native_core.clamp_frame is game.clamp_frame


def test_native_i16_buffer_preserves_ctypes_coercion():
    from noah import native_core

    assert list(native_core._ctypes_i16_array([0, -1, 32767, -32768])) == [
        0, -1, 32767, -32768,
    ]
    assert list(native_core._ctypes_i16_array([32768, -32769])) == [-32768, 32767]
    assert list(native_core._ctypes_i16_array([1.9, -2.9])) == [1, -2]
    assert list(native_core._ctypes_i16_array((10, 20, 30), count=2)) == [10, 20]


def test_rms_i16_python_fallback_matches_signed_pcm16_reference(monkeypatch):
    import math

    from noah import native_core

    samples = [-32768, -1234, -1, 0, 1, 2345, 32767] * 64
    monkeypatch.setattr(native_core._NAT, "io", None)
    expected = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
    assert native_core.rms_i16(samples) == expected
    assert native_core.rms_i16(tuple(samples)) == expected


def test_python_file_count_fallback_preserves_relative_walk_depth(tmp_path, monkeypatch):
    from pathlib import Path

    from noah import native_core

    root = tmp_path / "tree"
    (root / "alpha" / "nested" / "deep").mkdir(parents=True)
    (root / "beta").mkdir()
    (root / ".git").mkdir()
    (root / "alpha" / "node_modules").mkdir()
    for path in (
        root / "root.txt",
        root / "alpha" / "one.txt",
        root / "alpha" / "nested" / "two.txt",
        root / "alpha" / "nested" / "deep" / "three.txt",
        root / "beta" / "four.txt",
        root / ".git" / "ignored.txt",
        root / "alpha" / "node_modules" / "ignored.txt",
    ):
        path.write_text("x", encoding="utf-8")

    monkeypatch.setattr(native_core._NAT, "index", None)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "placeholder").mkdir()
    scan_roots = [root, Path("placeholder") / ".." / root.name]
    try:
        link = tmp_path / "tree-link"
        link.symlink_to(root, target_is_directory=True)
        scan_roots.append(link)
    except (OSError, NotImplementedError):
        pass  # Symlink creation may require elevated privileges on Windows.

    expected_by_depth = {0: 5, 1: 3, 2: 4, 3: 5}
    for scan_root in scan_roots:
        for depth, expected in expected_by_depth.items():
            assert native_core.count_files_fast(scan_root, max_depth=depth) == expected


def test_native_file_count_falls_back_for_non_utf8_posix_paths(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    import pytest
    from noah import native_core

    if os.name == "nt":
        pytest.skip("Windows paths are Unicode; POSIX-only surrogateescape case")

    root_bytes = os.fsencode(tmp_path) + b"/invalid_\xff_name"
    os.mkdir(root_bytes)
    with open(root_bytes + b"/item.txt", "wb") as stream:
        stream.write(b"x")
    root = Path(os.fsdecode(root_bytes))

    class _UnexpectedNativeCall:
        def noah_index_count_files(self, *_args):
            pytest.fail("non-UTF-8 paths must use the Python fallback")

    monkeypatch.setattr(native_core._NAT, "index", _UnexpectedNativeCall())
    assert native_core.count_files_fast(root) == 1


def test_native_loader_requires_matching_abi_and_core_entrypoints(tmp_path, monkeypatch):
    from noah import native_core

    monkeypatch.delenv("NOAH_DISABLE_NATIVE", raising=False)
    monkeypatch.setattr(native_core, "_NATIVE_BUILD", tmp_path)
    binary = tmp_path / f"noah_native_io{native_core._ext()}"
    binary.touch()

    abi_symbol, required_symbols = native_core._NATIVE_ABI_CONTRACTS["noah_native_io"]
    expected_version = native_core._NATIVE_ABI_VERSION

    incompatible = _stub_library(
        abi_symbol, required_symbols, expected_version - 1,
    )
    monkeypatch.setattr(native_core.ctypes, "CDLL", lambda _path: incompatible)
    assert native_core._load_lib("noah_native_io") is None

    incomplete = _stub_library(
        abi_symbol, required_symbols, expected_version, omit=required_symbols[0],
    )
    monkeypatch.setattr(native_core.ctypes, "CDLL", lambda _path: incomplete)
    assert native_core._load_lib("noah_native_io") is None

    compatible = _stub_library(abi_symbol, required_symbols, expected_version)
    monkeypatch.setattr(native_core.ctypes, "CDLL", lambda _path: compatible)
    assert native_core._load_lib("noah_native_io") is compatible
