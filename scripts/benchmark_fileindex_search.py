#!/usr/bin/env python3
"""Profile FileIndex name search against a synthetic SQLite index.

This isolates direct lookup and the difflib fallback without scanning user
folders. The database is generated under a temporary directory and removed on
exit. Use ``--profile`` to inspect expensive fuzzy-search calls.
"""
from __future__ import annotations

import argparse
import cProfile
import io
import pstats
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAX_ROWS = 100_000
DEFAULT_QUERY = "qzvornotfoundword"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50_000,
                        help="synthetic index row count (default: 50000)")
    parser.add_argument("--scope", choices=("outside", "inside", "mixed"), default="outside",
                        help="whether synthetic rows are in the configured search roots")
    parser.add_argument("--query", default=DEFAULT_QUERY,
                        help="alphabetic query with no direct match (default: %(default)s)")
    parser.add_argument("--iterations", type=int, default=1,
                        help="queries per timed batch (default: 1)")
    parser.add_argument("--repeats", type=int, default=5,
                        help="independent timed batches; report median (default: 5)")
    parser.add_argument("--warmup", type=int, default=1,
                        help="untimed queries before measurement (default: 1)")
    parser.add_argument("--profile", action="store_true",
                        help="print top cProfile entries for one query")
    return parser


def _median_ms(
    index, query: str, *, iterations: int, repeats: int, warmup: int,
) -> tuple[float, int]:
    def run() -> list[dict]:
        return index.search(query, limit=10)

    for _ in range(warmup):
        run()
    samples: list[float] = []
    result_count = 0
    for _ in range(repeats):
        started = time.perf_counter_ns()
        for _ in range(iterations):
            results = run()
        samples.append((time.perf_counter_ns() - started) / iterations / 1_000_000.0)
        result_count = len(results)
    return statistics.median(samples), result_count


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.rows < 1 or args.rows > MAX_ROWS:
        parser.error(f"--rows must be between 1 and {MAX_ROWS}")
    if args.iterations < 1 or args.repeats < 1 or args.warmup < 0:
        parser.error("iterations/repeats must be positive and warmup cannot be negative")
    query = str(args.query or "").strip().lower()
    if len(query) < 3 or not query.isalpha():
        parser.error("--query must be alphabetic and at least three characters long")

    try:
        from noah.fileindex import FileIndex
    except ImportError as exc:
        print(f"Cannot import FileIndex: {exc}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="noah-fileindex-search-") as temp_dir:
        base = Path(temp_dir)
        roots = [base / f"allowed-{n:02d}" for n in range(10)]
        index = FileIndex(base / "search.db", cfg={"index_enabled": False, "index_roots": roots})
        try:
            rows = []
            for row_id in range(args.rows):
                name = f"documento_{row_id:06d}.txt"
                allowed = args.scope == "inside" or (args.scope == "mixed" and row_id % 2 == 0)
                root = roots[row_id % len(roots)] if allowed else base / "outside"
                parent = str(root / f"docs-{row_id % 100:03d}")
                rows.append((
                    f"{parent}/{name}", name, name.lower(), ".txt",
                    parent, parent.lower(), 128, float(row_id),
                ))
            index._conn.executemany(
                "INSERT INTO files (path, name, name_low, ext, dir, dir_low, size, mtime) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            index._conn.commit()

            median_ms, result_count = _median_ms(
                index, query,
                iterations=args.iterations,
                repeats=args.repeats,
                warmup=args.warmup,
            )
            print("FileIndex fuzzy name-search benchmark (synthetic SQLite data)")
            print(
                f"rows={args.rows}, scope={args.scope}, query={query!r}, results={result_count}, "
                f"iterations/repeat={args.iterations}, repeats={args.repeats}, "
                f"warmup={args.warmup}"
            )
            print(f"median_search_ms={median_ms:.3f}")

            if args.profile:
                profiler = cProfile.Profile()
                profiler.enable()
                index.search(query, limit=10)
                profiler.disable()
                stats = pstats.Stats(profiler, stream=io.StringIO()).sort_stats("cumulative")
                stats.print_stats(20)
                print("\nSearch cProfile (top 20 by cumulative time):")
                print(stats.stream.getvalue())
            print("Informational only: synthetic timings are not a CI threshold.")
        finally:
            index.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
