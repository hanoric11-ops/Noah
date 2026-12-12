#!/usr/bin/env python3
"""Opt-in parity/performance benchmark for Native Core filesystem counting.

Builds a temporary Unicode-named tree with nested and ignored directories,
checks native/Python parity at several depth limits, then times the complete
Python wrapper path. It never scans user directories or retains benchmark data.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAX_ENTRIES = 1_000_000
IGNORED_DIRS = (
    ".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "build", "dist",
)
DEPTHS = (0, 1, 2)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directories", type=int, default=24,
                        help="number of first-level directories (default: 24)")
    parser.add_argument("--files-per-directory", type=int, default=64,
                        help="files at first level (default: 64)")
    parser.add_argument("--nested-files-per-directory", type=int, default=16,
                        help="files one level deeper (default: 16)")
    parser.add_argument("--deep-files-per-directory", type=int, default=8,
                        help="files two levels deeper (default: 8)")
    parser.add_argument("--iterations", type=int, default=5,
                        help="timed calls per batch (default: 5)")
    parser.add_argument("--repeats", type=int, default=7,
                        help="independent batches; report median (default: 7)")
    parser.add_argument("--warmup", type=int, default=2,
                        help="untimed calls per mode/depth (default: 2)")
    return parser


def _make_tree(
    root: Path,
    *,
    directories: int,
    files_per_directory: int,
    nested_files_per_directory: int,
    deep_files_per_directory: int,
) -> None:
    root.mkdir(parents=True)
    for ignored in IGNORED_DIRS:
        ignored_dir = root / ignored
        ignored_dir.mkdir()
        (ignored_dir / "must-not-count.txt").write_bytes(b"ignored")

    for directory_index in range(directories):
        top = root / f"папка-{directory_index:04d}"
        top.mkdir()
        nested = top / "вложенная"
        nested.mkdir()
        deep = nested / "глубокая"
        deep.mkdir()

        for file_index in range(files_per_directory):
            (top / f"файл-{file_index:04d}.dat").write_bytes(b"x")
        for file_index in range(nested_files_per_directory):
            (nested / f"вложенный-{file_index:04d}.dat").write_bytes(b"x")
        for file_index in range(deep_files_per_directory):
            (deep / f"глубокий-{file_index:04d}.dat").write_bytes(b"x")


def _set_native_enabled(native_core, enabled: bool) -> dict:
    if enabled:
        os.environ.pop("NOAH_DISABLE_NATIVE", None)
    else:
        os.environ["NOAH_DISABLE_NATIVE"] = "1"
    return native_core.reload_native()


def _median_us_per_call(
    native_core,
    root: Path,
    max_depth: int,
    *,
    iterations: int,
    repeats: int,
    warmup: int,
) -> float:
    count = lambda: native_core.count_files_fast(root, max_depth=max_depth)
    for _ in range(warmup):
        count()

    batch_times: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        for _ in range(iterations):
            count()
        batch_times.append((time.perf_counter_ns() - started) / iterations / 1_000.0)
    return statistics.median(batch_times)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.directories < 1 or min(
        args.files_per_directory,
        args.nested_files_per_directory,
        args.deep_files_per_directory,
    ) < 0:
        parser.error("directories must be positive; file counts cannot be negative")
    if args.iterations < 1 or args.repeats < 1 or args.warmup < 0:
        parser.error("iterations/repeats must be positive and warmup cannot be negative")

    expected_files = args.directories * (
        args.files_per_directory
        + args.nested_files_per_directory
        + args.deep_files_per_directory
    )
    generated_entries = expected_files + 3 * args.directories + 2 * len(IGNORED_DIRS)
    if generated_entries > MAX_ENTRIES:
        parser.error(f"generated filesystem entries cannot exceed {MAX_ENTRIES}")

    try:
        from noah import native_core
    except ImportError as exc:
        print(f"Cannot import Native Core wrapper: {exc}", file=sys.stderr)
        return 2

    original_disable = os.environ.get("NOAH_DISABLE_NATIVE")
    try:
        native_status = _set_native_enabled(native_core, True)
        if not native_status.get("index_loaded"):
            print(
                "Native index is unavailable. Build it with `make -C native` or "
                "`cmake -S native -B native/build` and `cmake --build native/build`.",
                file=sys.stderr,
            )
            return 2

        with tempfile.TemporaryDirectory(prefix="noah-native-index-") as temp_dir:
            root = Path(temp_dir) / "проверка-индекса"
            _make_tree(
                root,
                directories=args.directories,
                files_per_directory=args.files_per_directory,
                nested_files_per_directory=args.nested_files_per_directory,
                deep_files_per_directory=args.deep_files_per_directory,
            )

            expected_by_depth = {
                0: expected_files,
                1: args.directories * args.files_per_directory,
                2: args.directories * (
                    args.files_per_directory + args.nested_files_per_directory
                ),
            }
            for depth in DEPTHS:
                _set_native_enabled(native_core, True)
                native_count = native_core.count_files_fast(root, max_depth=depth)
                _set_native_enabled(native_core, False)
                python_count = native_core.count_files_fast(root, max_depth=depth)
                expected_count = expected_by_depth[depth]
                if native_count != expected_count or python_count != expected_count:
                    raise RuntimeError(
                        f"count parity failed at max_depth={depth}: "
                        f"native={native_count}, fallback={python_count}, "
                        f"expected={expected_count}"
                    )

            print("Native Core file index (median; full wrapper path)")
            print(
                f"files={expected_files}, directories={args.directories}, "
                f"iterations/repeat={args.iterations}, repeats={args.repeats}, "
                f"warmup={args.warmup}"
            )
            print("max_depth  counted_files  native_us/call  fallback_us/call  speedup")
            print("(max_depth=0 means unlimited)")
            for depth in DEPTHS:
                _set_native_enabled(native_core, True)
                native_us = _median_us_per_call(
                    native_core, root, depth,
                    iterations=args.iterations, repeats=args.repeats, warmup=args.warmup,
                )
                _set_native_enabled(native_core, False)
                fallback_us = _median_us_per_call(
                    native_core, root, depth,
                    iterations=args.iterations, repeats=args.repeats, warmup=args.warmup,
                )
                counted = expected_by_depth[depth]
                speedup = fallback_us / native_us if native_us > 0 else float("inf")
                print(
                    f"{depth:9d}  {counted:13d}  {native_us:14.3f}  "
                    f"{fallback_us:16.3f}  {speedup:7.2f}x"
                )
        print("Informational only: timings vary by host; no performance threshold is enforced.")
        return 0
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        if original_disable is None:
            os.environ.pop("NOAH_DISABLE_NATIVE", None)
        else:
            os.environ["NOAH_DISABLE_NATIVE"] = original_disable
        native_core.reload_native()


if __name__ == "__main__":
    raise SystemExit(main())
