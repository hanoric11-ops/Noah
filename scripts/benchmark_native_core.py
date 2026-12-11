#!/usr/bin/env python3
"""Opt-in benchmark of Native Core PCM16LE decode plus RMS.

Measures the full Python wrapper path, including ctypes/NumPy allocation. It
checks native/fallback output parity before timing. It does not access audio
devices or change system volume.
"""
from __future__ import annotations

import argparse
import math
import os
import statistics
import struct
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_SAMPLE_COUNTS = (160, 320, 640, 1600)
MAX_SAMPLE_COUNT = 1_000_000


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sample-counts",
        type=int,
        nargs="+",
        default=list(DEFAULT_SAMPLE_COUNTS),
        metavar="N",
        help="PCM16 samples per frame (default: 160 320 640 1600 at 16 kHz)",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=5000,
        help="measured calls per repeat (default: 5000)",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=7,
        help="independent timed batches; report their median (default: 7)",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=200,
        help="untimed calls per mode and frame size (default: 200)",
    )
    return parser


def _make_pcm16le(sample_count: int) -> bytes:
    """Return a deterministic, non-constant PCM frame without timed setup."""
    samples = (((index * 97 + 12345) & 0xFFFF) - 32768
               for index in range(sample_count))
    return struct.pack(f"<{sample_count}h", *samples)


def _set_native_enabled(native_core, enabled: bool) -> dict:
    if enabled:
        os.environ.pop("NOAH_DISABLE_NATIVE", None)
    else:
        os.environ["NOAH_DISABLE_NATIVE"] = "1"
    return native_core.reload_native()


def _median_ns_per_call(
    decode: Callable[[bytes], object],
    frame: bytes,
    *,
    iterations: int,
    repeats: int,
    warmup: int,
) -> float:
    for _ in range(warmup):
        decode(frame)

    batch_times: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        for _ in range(iterations):
            decode(frame)
        batch_times.append((time.perf_counter_ns() - started) / iterations)
    return statistics.median(batch_times)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.iterations < 1:
        parser.error("--iterations must be at least 1")
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if args.warmup < 0:
        parser.error("--warmup cannot be negative")
    if any(count < 1 or count > MAX_SAMPLE_COUNT for count in args.sample_counts):
        parser.error(f"sample counts must be between 1 and {MAX_SAMPLE_COUNT}")

    try:
        import numpy as np
        from noah import native_core
    except ImportError as exc:
        print(
            f"Native Core benchmark requires NumPy in the active Python environment: {exc}",
            file=sys.stderr,
        )
        return 2

    original_disable = os.environ.get("NOAH_DISABLE_NATIVE")
    rows: list[tuple[int, float, float]] = []
    try:
        native_status = _set_native_enabled(native_core, True)
        if not native_status.get("io_pcm16le_decode_loaded"):
            raise RuntimeError(
                "Native PCM16LE decoder is unavailable. Build Native Core first, "
                "for example: cmake -S native -B native/build "
                "-DCMAKE_BUILD_TYPE=Release && cmake --build native/build --config Release"
            )

        for sample_count in args.sample_counts:
            frame = _make_pcm16le(sample_count)
            native_audio, native_rms = native_core.pcm16le_to_float32_with_rms(frame)

            _set_native_enabled(native_core, False)
            python_audio, python_rms = native_core.pcm16le_to_float32_with_rms(frame)
            if not np.array_equal(native_audio, python_audio):
                raise RuntimeError(f"PCM decode parity failed for {sample_count} samples")
            if not math.isclose(native_rms, python_rms, rel_tol=0.0, abs_tol=0.002):
                raise RuntimeError(f"RMS parity failed for {sample_count} samples")

            _set_native_enabled(native_core, True)
            native_ns = _median_ns_per_call(
                native_core.pcm16le_to_float32_with_rms,
                frame,
                iterations=args.iterations,
                repeats=args.repeats,
                warmup=args.warmup,
            )
            _set_native_enabled(native_core, False)
            python_ns = _median_ns_per_call(
                native_core.pcm16le_to_float32_with_rms,
                frame,
                iterations=args.iterations,
                repeats=args.repeats,
                warmup=args.warmup,
            )
            rows.append((sample_count, native_ns, python_ns))

        print("Native Core PCM16LE decode + RMS (median; full wrapper path)")
        print(f"iterations/repeat={args.iterations}, repeats={args.repeats}, warmup={args.warmup}")
        print("samples  frame_ms  native_us/call  fallback_us/call  speedup")
        for sample_count, native_ns, python_ns in rows:
            frame_ms = sample_count / 16.0  # 16 kHz input
            speedup = python_ns / native_ns if native_ns else math.inf
            print(
                f"{sample_count:7d}  {frame_ms:8.2f}  "
                f"{native_ns / 1000:14.3f}  {python_ns / 1000:16.3f}  "
                f"{speedup:6.2f}x"
            )
        print("Informational only: timings vary by host; no performance threshold is enforced.")
        return 0
    except Exception as exc:
        print(f"Native Core benchmark failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if original_disable is None:
            os.environ.pop("NOAH_DISABLE_NATIVE", None)
        else:
            os.environ["NOAH_DISABLE_NATIVE"] = original_disable
        native_core.reload_native()


if __name__ == "__main__":
    raise SystemExit(main())
