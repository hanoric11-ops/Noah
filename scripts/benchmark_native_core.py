#!/usr/bin/env python3
"""Opt-in benchmark of Native Core PCM16LE decode, decimation, and resampling.

Measures Python-facing native paths and NumPy fallbacks, including the cached
WakeListener resampler. It checks output parity before timing. It does not
access audio devices or change system volume.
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
        help="output samples per 16 kHz frame (default: 160 320 640 1600)",
    )
    parser.add_argument(
        "--decimation-steps",
        type=int,
        nargs="+",
        default=[2, 3],
        metavar="STEP",
        help="input-to-16 kHz integer decimation ratios (default: 2 3)",
    )
    parser.add_argument(
        "--linear-resample-rates",
        type=int,
        nargs="+",
        default=[8000, 11025, 22050, 44100],
        metavar="HZ",
        help="source rates for linear resampling (default: 8000 11025 22050 44100)",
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
    parser.add_argument(
        "--measure-native-crossover",
        action="store_true",
        help=(
            "force native decode, RMS, and decimation kernels at every selected "
            "size, then compare with the NumPy fallback beyond normal dispatch limits"
        ),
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


def _wake_numpy_linear_resample(listener, frame: bytes, source_rate: int, np):
    """Measure the existing cached WakeListener NumPy fallback path."""
    source = listener._to_float(frame)
    audio = listener._resample(source, source_rate, 16000)
    rms = float(np.sqrt(np.mean(audio * audio)) * 32768.0) if len(audio) else 0.0
    return audio, rms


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
    if any(step < 2 for step in args.decimation_steps):
        parser.error("--decimation-steps values must be at least 2")
    if any(count * step > MAX_SAMPLE_COUNT
           for count in args.sample_counts for step in args.decimation_steps):
        parser.error(f"decimated source frames must not exceed {MAX_SAMPLE_COUNT} samples")
    if any(
        rate <= 0 or rate == 16000 or (rate > 16000 and rate % 16000 == 0)
        for rate in args.linear_resample_rates
    ):
        parser.error(
            "--linear-resample-rates must be positive, exclude 16000, and leave "
            "integer multiples above 16000 to --decimation-steps"
        )
    if any(round(count * rate / 16000) > MAX_SAMPLE_COUNT
           for count in args.sample_counts for rate in args.linear_resample_rates):
        parser.error(f"linearly resampled source frames must not exceed {MAX_SAMPLE_COUNT} samples")

    try:
        import numpy as np
        from noah import native_core
        from noah.wake import WakeListener
    except ImportError as exc:
        print(
            f"Native Core benchmark requires NumPy in the active Python environment: {exc}",
            file=sys.stderr,
        )
        return 2

    original_disable = os.environ.get("NOAH_DISABLE_NATIVE")
    audio_module = None
    original_dispatch_limits: dict[str, int] = {}
    rows: list[tuple[int, float, float | None]] = []
    rms_rows: list[tuple[int, float, float | None]] = []
    decimation_rows: list[tuple[int, int, float, float | None]] = []
    resample_rows: list[tuple[int, int, int, float, float]] = []
    try:
        native_status = _set_native_enabled(native_core, True)
        if not native_status.get("io_pcm16le_decode_loaded"):
            raise RuntimeError(
                "Native PCM16LE decoder is unavailable. Build Native Core first, "
                "for example: cmake -S native -B native/build "
                "-DCMAKE_BUILD_TYPE=Release && cmake --build native/build --config Release"
            )
        if not native_status.get("io_pcm16le_decimate_loaded"):
            raise RuntimeError("Native PCM16LE decimator is unavailable; rebuild Native Core")
        if not native_status.get("io_pcm16le_resample_loaded"):
            raise RuntimeError("Native PCM16LE resampler is unavailable; rebuild Native Core")
        has_native_rms = bool(native_status.get("io_pcm16le_loaded"))

        if args.measure_native_crossover:
            from noah._native_core import audio as audio_module

            for limit_name in (
                "_NATIVE_PCM_DECODE_MAX_SAMPLES",
                "_NATIVE_PCM_DECIMATE_MAX_SAMPLES",
                "_RMS_NATIVE_MAX_SAMPLES",
            ):
                original_dispatch_limits[limit_name] = getattr(audio_module, limit_name)
                setattr(audio_module, limit_name, MAX_SAMPLE_COUNT)

        for sample_count in args.sample_counts:
            frame = _make_pcm16le(sample_count)
            if has_native_rms:
                _set_native_enabled(native_core, True)
                native_rms_only = native_core.rms_pcm16le(frame)
                _set_native_enabled(native_core, False)
                python_rms_only = native_core.rms_pcm16le(frame)
                if not math.isclose(
                    native_rms_only, python_rms_only, rel_tol=0.0, abs_tol=0.002,
                ):
                    raise RuntimeError(f"PCM RMS parity failed for {sample_count} samples")

                _set_native_enabled(native_core, True)
                native_ns = _median_ns_per_call(
                    native_core.rms_pcm16le,
                    frame,
                    iterations=args.iterations,
                    repeats=args.repeats,
                    warmup=args.warmup,
                )
                if (not args.measure_native_crossover
                        and sample_count > native_core._RMS_NATIVE_MAX_SAMPLES):
                    python_ns = None
                else:
                    _set_native_enabled(native_core, False)
                    python_ns = _median_ns_per_call(
                        native_core.rms_pcm16le,
                        frame,
                        iterations=args.iterations,
                        repeats=args.repeats,
                        warmup=args.warmup,
                    )
                rms_rows.append((sample_count, native_ns, python_ns))

            _set_native_enabled(native_core, True)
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
            if (not args.measure_native_crossover
                    and sample_count > native_core._NATIVE_PCM_DECODE_MAX_SAMPLES):
                python_ns = None
            else:
                _set_native_enabled(native_core, False)
                python_ns = _median_ns_per_call(
                    native_core.pcm16le_to_float32_with_rms,
                    frame,
                    iterations=args.iterations,
                    repeats=args.repeats,
                    warmup=args.warmup,
                )
            rows.append((sample_count, native_ns, python_ns))

        for output_samples in args.sample_counts:
            for step in args.decimation_steps:
                frame = _make_pcm16le(output_samples * step)
                _set_native_enabled(native_core, True)
                native_decode = lambda data, stride=step: (
                    native_core.pcm16le_decimate_to_float32_with_rms(data, stride)
                )
                native_audio, native_rms = native_decode(frame)

                _set_native_enabled(native_core, False)
                python_decode = lambda data, stride=step: (
                    native_core.pcm16le_decimate_to_float32_with_rms(data, stride)
                )
                python_audio, python_rms = python_decode(frame)
                if not np.array_equal(native_audio, python_audio):
                    raise RuntimeError(
                        f"PCM decimation parity failed for step={step}, "
                        f"output_samples={output_samples}"
                    )
                if not math.isclose(native_rms, python_rms, rel_tol=0.0, abs_tol=0.002):
                    raise RuntimeError(
                        f"Decimated RMS parity failed for step={step}, "
                        f"output_samples={output_samples}"
                    )

                _set_native_enabled(native_core, True)
                native_ns = _median_ns_per_call(
                    native_decode,
                    frame,
                    iterations=args.iterations,
                    repeats=args.repeats,
                    warmup=args.warmup,
                )
                if (not args.measure_native_crossover
                        and output_samples > native_core._NATIVE_PCM_DECIMATE_MAX_SAMPLES):
                    python_ns = None
                else:
                    _set_native_enabled(native_core, False)
                    python_ns = _median_ns_per_call(
                        python_decode,
                        frame,
                        iterations=args.iterations,
                        repeats=args.repeats,
                        warmup=args.warmup,
                    )
                decimation_rows.append((output_samples, step, native_ns, python_ns))

        for requested_output_samples in args.sample_counts:
            for source_rate in args.linear_resample_rates:
                source_samples = max(
                    1, int(round(requested_output_samples * source_rate / 16000)),
                )
                frame = _make_pcm16le(source_samples)
                _set_native_enabled(native_core, True)
                native_resample = lambda data, rate=source_rate: (
                    native_core.pcm16le_resample_linear_to_float32_with_rms(
                        data, rate, 16000,
                    )
                )
                native_audio, native_rms = native_resample(frame)
                actual_output_samples = len(native_audio)

                _set_native_enabled(native_core, False)
                fallback_listener = WakeListener.__new__(WakeListener)
                python_resample = lambda data, rate=source_rate, listener=fallback_listener: (
                    _wake_numpy_linear_resample(listener, data, rate, np)
                )
                python_audio, python_rms = python_resample(frame)
                if not np.allclose(native_audio, python_audio, rtol=0.0, atol=1e-7):
                    raise RuntimeError(
                        f"Linear resample parity failed for {source_rate} Hz, "
                        f"{source_samples} input samples"
                    )
                if not math.isclose(native_rms, python_rms, rel_tol=0.0, abs_tol=0.002):
                    raise RuntimeError(
                        f"Resampled RMS parity failed for {source_rate} Hz, "
                        f"{source_samples} input samples"
                    )

                _set_native_enabled(native_core, True)
                native_ns = _median_ns_per_call(
                    native_resample,
                    frame,
                    iterations=args.iterations,
                    repeats=args.repeats,
                    warmup=args.warmup,
                )
                _set_native_enabled(native_core, False)
                python_ns = _median_ns_per_call(
                    python_resample,
                    frame,
                    iterations=args.iterations,
                    repeats=args.repeats,
                    warmup=args.warmup,
                )
                resample_rows.append((
                    source_rate, source_samples, actual_output_samples,
                    native_ns, python_ns,
                ))

        benchmark_mode = (
            "forced C++ crossover" if args.measure_native_crossover
            else "native-enabled wrapper"
        )
        print(f"Native Core PCM16LE decode + RMS (median; {benchmark_mode})")
        print(f"iterations/repeat={args.iterations}, repeats={args.repeats}, warmup={args.warmup}")
        print(
            "Auto dispatch: decode uses NumPy above "
            f"{native_core._NATIVE_PCM_DECODE_MAX_SAMPLES} samples, decimation above "
            f"{native_core._NATIVE_PCM_DECIMATE_MAX_SAMPLES}, RMS above "
            f"{native_core._RMS_NATIVE_MAX_SAMPLES} when NumPy is loaded "
            f"(fallback from {native_core._RMS_NUMPY_MIN_SAMPLES})"
        )
        if args.measure_native_crossover:
            print(
                "Crossover mode: native decode/RMS/decimation are forced at every "
                "selected size; fallback timings disable Native Core."
            )
        print("samples  frame_ms  selected_path  selected_us/call  fallback_us/call  speedup")
        for sample_count, auto_ns, fallback_ns in rows:
            frame_ms = sample_count / 16.0  # 16 kHz input
            selected_path = (
                "C++ forced" if args.measure_native_crossover else
                "NumPy" if sample_count > native_core._NATIVE_PCM_DECODE_MAX_SAMPLES
                else "C++"
            )
            fallback_us = (
                "same NumPy" if fallback_ns is None else f"{fallback_ns / 1000:.3f}"
            )
            speedup = (
                "n/a" if fallback_ns is None
                else f"{fallback_ns / auto_ns:.2f}x" if auto_ns else "inf"
            )
            print(
                f"{sample_count:7d}  {frame_ms:8.2f}  {selected_path:>13}  "
                f"{auto_ns / 1000:16.3f}  {fallback_us:>16}  {speedup:>7}"
            )

        if rms_rows:
            print(f"\nNative Core PCM16LE RMS-only (median; {benchmark_mode})")
            print("samples  selected_path  selected_us/call  fallback_us/call  speedup")
            for sample_count, auto_ns, fallback_ns in rms_rows:
                selected_path = (
                    "C++ forced" if args.measure_native_crossover else
                    "NumPy" if sample_count > native_core._RMS_NATIVE_MAX_SAMPLES
                    else "C++"
                )
                fallback_us = (
                    "same NumPy" if fallback_ns is None else f"{fallback_ns / 1000:.3f}"
                )
                speedup = (
                    "n/a" if fallback_ns is None
                    else f"{fallback_ns / auto_ns:.2f}x" if auto_ns else "inf"
                )
                print(
                    f"{sample_count:7d}  {selected_path:>13}  {auto_ns / 1000:16.3f}  "
                    f"{fallback_us:>16}  {speedup:>7}"
                )

        print("\nNative Core integer-ratio PCM16LE decimation to 16 kHz")
        print("out_samples  input_khz  frame_ms  selected_path  selected_us/call  fallback_us/call  speedup")
        for output_samples, step, auto_ns, fallback_ns in decimation_rows:
            frame_ms = output_samples / 16.0
            selected_path = (
                "C++ forced" if args.measure_native_crossover else
                "NumPy" if output_samples > native_core._NATIVE_PCM_DECIMATE_MAX_SAMPLES
                else "C++"
            )
            fallback_us = (
                "same NumPy" if fallback_ns is None else f"{fallback_ns / 1000:.3f}"
            )
            speedup = (
                "n/a" if fallback_ns is None
                else f"{fallback_ns / auto_ns:.2f}x" if auto_ns else "inf"
            )
            print(
                f"{output_samples:11d}  {16 * step:9d}  {frame_ms:8.2f}  "
                f"{selected_path:>13}  {auto_ns / 1000:16.3f}  "
                f"{fallback_us:>16}  {speedup:>7}"
            )

        print("\nNative Core linear PCM16LE resampling to 16 kHz")
        print("input_khz  in_samples  out_samples  frame_ms  native_us/call  fallback_us/call  speedup")
        for source_rate, source_samples, output_samples, native_ns, python_ns in resample_rows:
            frame_ms = output_samples / 16.0
            speedup = python_ns / native_ns if native_ns else math.inf
            print(
                f"{source_rate / 1000:9.2f}  {source_samples:10d}  {output_samples:11d}  "
                f"{frame_ms:8.2f}  {native_ns / 1000:14.3f}  "
                f"{python_ns / 1000:16.3f}  {speedup:6.2f}x"
            )
        print("Informational only: timings vary by host; no performance threshold is enforced.")
        return 0
    except Exception as exc:
        print(f"Native Core benchmark failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if audio_module is not None:
            for limit_name, limit_value in original_dispatch_limits.items():
                setattr(audio_module, limit_name, limit_value)
        if original_disable is None:
            os.environ.pop("NOAH_DISABLE_NATIVE", None)
        else:
            os.environ["NOAH_DISABLE_NATIVE"] = original_disable
        native_core.reload_native()


if __name__ == "__main__":
    raise SystemExit(main())
