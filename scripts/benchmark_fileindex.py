#!/usr/bin/env python3
"""Profile FileIndex scanning on a disposable, synthetic filesystem tree.

Measures first indexing, unchanged rescans, metadata changes, and prune. The
benchmark never scans user folders and removes its temporary tree/database.
Optional cProfile output helps distinguish Python traversal work from SQLite/FTS
batching. Scan throttling sleeps are disabled only for this benchmark so the
reported timings reflect work rather than deliberate background idling.
"""
from __future__ import annotations

import argparse
import cProfile
import os
import pstats
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAX_ENTRIES = 200_000
IGNORED_DIRS = (".git", ".venv", "node_modules")
TEXT_BODY = (
    "Noah local file index benchmark. Unicode search text: отчёт, задача, "
    "проект и заметка.\n"
).encode("utf-8")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directories", type=int, default=24,
                        help="number of first-level directories (default: 24)")
    parser.add_argument("--files-per-directory", type=int, default=64,
                        help="text files at first level (default: 64)")
    parser.add_argument("--nested-files-per-directory", type=int, default=16,
                        help="text files one level deeper (default: 16)")
    parser.add_argument("--deep-files-per-directory", type=int, default=8,
                        help="text files two levels deeper (default: 8)")
    parser.add_argument("--changed-files", type=int, default=32,
                        help="files whose mtime is advanced before each changed scan (default: 32)")
    parser.add_argument("--prune-files", type=int, default=16,
                        help="files removed before the prune scan (default: 16)")
    parser.add_argument("--repeats", type=int, default=5,
                        help="independent batches for repeated scans (default: 5)")
    parser.add_argument("--warmup", type=int, default=1,
                        help="untimed repeated scans before measurement (default: 1)")
    parser.add_argument("--profile", action="store_true",
                        help="print top cProfile entries for a cold full scan")
    return parser


def _make_tree(
    root: Path,
    *,
    directories: int,
    files_per_directory: int,
    nested_files_per_directory: int,
    deep_files_per_directory: int,
) -> list[Path]:
    root.mkdir(parents=True)
    for ignored in IGNORED_DIRS:
        ignored_dir = root / ignored
        ignored_dir.mkdir()
        (ignored_dir / "ignored.txt").write_bytes(TEXT_BODY)

    files: list[Path] = []
    for directory_index in range(directories):
        top = root / f"папка-{directory_index:04d}"
        nested = top / "вложенная"
        deep = nested / "глубокая"
        deep.mkdir(parents=True)

        for level_dir, count, prefix in (
            (top, files_per_directory, "файл"),
            (nested, nested_files_per_directory, "вложенный"),
            (deep, deep_files_per_directory, "глубокий"),
        ):
            for file_index in range(count):
                path = level_dir / f"{prefix}-{file_index:04d}.txt"
                path.write_bytes(TEXT_BODY)
                files.append(path)
    return files


def _measure_scan(index, *, prune: bool = False) -> float:
    started = time.perf_counter_ns()
    index._scan_all(prune=prune)
    return (time.perf_counter_ns() - started) / 1_000_000.0


def _advance_mtimes(paths: list[Path]) -> None:
    for path in paths:
        try:
            previous = path.stat().st_mtime
            updated = max(time.time(), previous + 2.0) + 2.0
            os.utime(path, (updated, updated))
        except OSError as exc:
            raise RuntimeError(f"could not update benchmark file {path.name}: {exc}") from exc


def _median_repeated_scan(
    index,
    *,
    repeats: int,
    warmup: int,
    changed_paths: list[Path] | None = None,
) -> float:
    def run() -> float:
        if changed_paths:
            _advance_mtimes(changed_paths)
        return _measure_scan(index)

    for _ in range(warmup):
        run()
    samples = [run() for _ in range(repeats)]
    return statistics.median(samples)


def _new_index(fileindex, db_path: Path, root: Path):
    return fileindex.FileIndex(
        db_path,
        cfg={
            "index_enabled": False,
            "index_roots": [str(root)],
            "index_depth": 16,
            "index_max_files": 0,
        },
    )


def _expected_files(args) -> int:
    return args.directories * (
        args.files_per_directory
        + args.nested_files_per_directory
        + args.deep_files_per_directory
    )


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    file_counts = (
        args.files_per_directory,
        args.nested_files_per_directory,
        args.deep_files_per_directory,
        args.changed_files,
        args.prune_files,
    )
    if args.directories < 1 or min(file_counts) < 0:
        parser.error("directories must be positive; file counts cannot be negative")
    if args.repeats < 1 or args.warmup < 0:
        parser.error("repeats must be positive and warmup cannot be negative")

    expected = _expected_files(args)
    generated_entries = expected + 3 * args.directories + 2 * len(IGNORED_DIRS)
    if generated_entries > MAX_ENTRIES:
        parser.error(f"generated filesystem entries cannot exceed {MAX_ENTRIES}")

    try:
        from noah import fileindex
    except ImportError as exc:
        print(f"Cannot import FileIndex: {exc}", file=sys.stderr)
        return 2

    original_pause = fileindex.SCAN_PAUSE_S
    fileindex.SCAN_PAUSE_S = 0.0
    try:
        with tempfile.TemporaryDirectory(prefix="noah-fileindex-bench-") as temp_dir:
            temp_root = Path(temp_dir)
            root = temp_root / "проверка-индекса"
            files = _make_tree(
                root,
                directories=args.directories,
                files_per_directory=args.files_per_directory,
                nested_files_per_directory=args.nested_files_per_directory,
                deep_files_per_directory=args.deep_files_per_directory,
            )
            if len(files) != expected:
                raise RuntimeError(f"tree fixture mismatch: made {len(files)}, expected {expected}")

            index = _new_index(fileindex, temp_root / "fileindex.db", root)
            try:
                initial_ms = _measure_scan(index)
                if index._total() != expected:
                    raise RuntimeError(
                        f"initial index count mismatch: {index._total()} != {expected}"
                    )

                unchanged_ms = _median_repeated_scan(
                    index, repeats=args.repeats, warmup=args.warmup,
                )
                changed_paths = files[:min(args.changed_files, len(files))]
                changed_ms = _median_repeated_scan(
                    index,
                    repeats=args.repeats,
                    warmup=args.warmup,
                    changed_paths=changed_paths,
                )
                if index._total() != expected:
                    raise RuntimeError("changed-file rescan unexpectedly changed row count")

                print("FileIndex scan benchmark (temporary Unicode tree; scan throttling disabled)")
                print(
                    f"files={expected}, directories={args.directories}, "
                    f"FTS5={index._has_fts5}, repeats={args.repeats}, warmup={args.warmup}"
                )
                print("stage                         median_ms  files_indexed")
                print(f"first scan                    {initial_ms:9.3f}  {expected:13d}")
                print(f"unchanged rescan               {unchanged_ms:9.3f}  {expected:13d}")
                print(
                    f"changed rescan ({len(changed_paths)} files)    "
                    f"{changed_ms:9.3f}  {expected:13d}"
                )

                if args.profile:
                    profile_index = _new_index(
                        fileindex, temp_root / "profile.db", root,
                    )
                    try:
                        profiler = cProfile.Profile()
                        profiler.enable()
                        _measure_scan(profile_index)
                        profiler.disable()
                        print("\nCold-scan cProfile (top 25 by cumulative time):")
                        pstats.Stats(profiler, stream=sys.stdout).strip_dirs().sort_stats(
                            "cumulative",
                        ).print_stats(25)
                    finally:
                        profile_index.close()

                prune_count = min(args.prune_files, len(files))
                removed_paths = files[-prune_count:] if prune_count else []
                for path in removed_paths:
                    path.unlink()
                prune_ms = _measure_scan(index, prune=True)
                expected_after_prune = expected - len(removed_paths)
                if index._total() != expected_after_prune:
                    raise RuntimeError(
                        f"prune count mismatch: {index._total()} != {expected_after_prune}"
                    )
                print(
                    f"prune ({len(removed_paths)} files removed)       "
                    f"{prune_ms:9.3f}  {expected_after_prune:13d}"
                )
                print("Informational only: synthetic timings are not a CI threshold.")
            finally:
                index.close()
        return 0
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        fileindex.SCAN_PAUSE_S = original_pause


if __name__ == "__main__":
    raise SystemExit(main())
