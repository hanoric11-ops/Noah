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
