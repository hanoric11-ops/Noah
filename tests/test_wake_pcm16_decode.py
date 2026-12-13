"""Tests for PCM16 frame decoding in the always-on wake listener."""
from __future__ import annotations

import struct


def test_wake_16khz_decode_matches_pcm_and_reports_rms():
    import numpy as np

    from noah import native_core
    from noah.wake import WakeListener

    listener = WakeListener.__new__(WakeListener)
    listener._rate = 16000
    samples = [-32768, -1200, -1, 0, 1, 1200, 32767]
    raw = struct.pack("<7h", *samples) + b"\x7f"

    audio, rms = listener._decode_frame(raw)

    expected = np.asarray(samples, dtype=np.float32) / 32768.0
    assert audio.dtype == np.float32
    assert np.array_equal(audio, expected)
    assert abs(rms - native_core.rms_pcm16le(raw)) < 0.002


def test_vectorized_native_pcm_sums_match_numpy_for_full_range_samples():
    import numpy as np

    from noah import native_core

    status = native_core.reload_native()
    if not (
        status.get("io_pcm16le_decode_loaded")
        and status.get("io_pcm16le_decimate_loaded")
    ):
        import pytest

        pytest.skip("native PCM decode kernels are not built")

    sample_count = 8000
    pattern = (-32768, -30001, -1, 0, 1, 12345, 32767)
    samples = (pattern * (sample_count // len(pattern) + 1))[:sample_count]
    raw = struct.pack(f"<{len(samples)}h", *samples)
    decoded, decoded_rms = native_core.pcm16le_to_float32_with_rms(raw)
    expected = np.asarray(samples, dtype=np.float32) / 32768.0
    expected_rms = float(np.sqrt(np.mean(expected * expected)) * 32768.0)
    assert np.array_equal(decoded, expected)
    assert abs(decoded_rms - expected_rms) < 0.002
    assert abs(native_core.rms_pcm16le(raw) - expected_rms) < 0.002

    decimated_sample_count = sample_count * 3 - 1
    input_samples = (
        pattern * (decimated_sample_count // len(pattern) + 1)
    )[:decimated_sample_count]
    raw_input = struct.pack(f"<{len(input_samples)}h", *input_samples)
    decimated, decimated_rms = native_core.pcm16le_decimate_to_float32_with_rms(
        raw_input, step=3,
    )
    expected_decimated = (np.asarray(input_samples, dtype=np.float32) / 32768.0)[::3]
    expected_decimated_rms = float(
        np.sqrt(np.mean(expected_decimated * expected_decimated)) * 32768.0
    )
    assert np.array_equal(decimated, expected_decimated)
    assert abs(decimated_rms - expected_decimated_rms) < 0.002


def test_pcm_decode_uses_native_at_configured_sample_limit(monkeypatch):
    import pytest

    from noah import native_core

    native_calls = []

    def _unexpected_native_call(*_args):
        native_calls.append(True)
        raise AssertionError("configured PCM decode limit should use Native Core")

    monkeypatch.setattr(
        native_core._NAT,
        "io_pcm16le_to_float32_with_rms",
        _unexpected_native_call,
    )
    sample_count = native_core._NATIVE_PCM_DECODE_MAX_SAMPLES
    with pytest.raises(AssertionError, match="configured PCM decode limit"):
        native_core.pcm16le_to_float32_with_rms(b"\x01\x00" * sample_count)
    assert native_calls == [True]


def test_oversized_pcm_frames_use_numpy_instead_of_scalar_native_kernels(monkeypatch):
    import numpy as np

    from noah import native_core

    def _unexpected_native_call(*_args):
        raise AssertionError("oversized PCM frame should use the NumPy path")

    decode_count = native_core._NATIVE_PCM_DECODE_MAX_SAMPLES + 1
    monkeypatch.setattr(
        native_core._NAT,
        "io_pcm16le_to_float32_with_rms",
        _unexpected_native_call,
    )
    decode_raw = b"\x01\x00" * decode_count
    decoded, decoded_rms = native_core.pcm16le_to_float32_with_rms(decode_raw)
    expected = np.full(decode_count, 1.0 / 32768.0, dtype=np.float32)
    assert np.array_equal(decoded, expected)
    assert abs(decoded_rms - 1.0) < 0.002

    rms_count = native_core._RMS_NATIVE_MAX_SAMPLES + 1
    monkeypatch.setattr(
        native_core._NAT, "io_rms_pcm16le", _unexpected_native_call,
    )
    assert abs(native_core.rms_pcm16le(b"\x01\x00" * rms_count) - 1.0) < 0.002

    decimate_count = native_core._NATIVE_PCM_DECIMATE_MAX_SAMPLES + 1
    monkeypatch.setattr(
        native_core._NAT,
        "io_pcm16le_decimate_to_float32_with_rms",
        _unexpected_native_call,
    )
    input_samples = decimate_count * 2 - 1
    decimated, decimated_rms = native_core.pcm16le_decimate_to_float32_with_rms(
        b"\x01\x00" * input_samples,
        step=2,
    )
    assert np.array_equal(
        decimated, np.full(decimate_count, 1.0 / 32768.0, dtype=np.float32),
    )
    assert abs(decimated_rms - 1.0) < 0.002


def test_pcm_rms_keeps_stdlib_fallback_when_numpy_is_not_loaded(monkeypatch):
    import sys

    from noah import native_core

    monkeypatch.setitem(sys.modules, "numpy", None)
    monkeypatch.setattr(native_core._NAT, "io_rms_pcm16le", None)
    assert abs(native_core.rms_pcm16le(b"\x01\x00" * 128) - 1.0) < 0.002


def test_wake_non_16khz_integer_ratio_decode_keeps_resampling_semantics():
    import numpy as np

    from noah.wake import WakeListener

    listener = WakeListener.__new__(WakeListener)
    samples = np.arange(-240, 240, dtype=np.int16)
    raw = samples.astype("<i2").tobytes() + b"\x7f"

    for rate, step in ((32000, 2), (48000, 3), (96000, 6)):
        listener._rate = rate
        audio, rms = listener._decode_frame(raw)

        expected = (samples.astype(np.float32) / 32768.0)[::step]
        expected_rms = float(np.sqrt(np.mean(expected * expected)) * 32768.0)
        assert np.array_equal(audio, expected)
        assert abs(rms - expected_rms) < 0.002


def test_wake_linear_resampling_contract_across_sample_rates():
    import os

    import numpy as np

    from noah import native_core
    from noah.wake import WakeListener

    listener = WakeListener.__new__(WakeListener)
    cases = []
    for rate, sample_count in ((8000, 160), (11025, 221), (22050, 441), (44100, 882)):
        indices = np.arange(sample_count, dtype=np.int32)
        samples = (((indices * 97 + 12345) & 0xFFFF) - 32768).astype(np.int16)
        raw = samples.astype("<i2").tobytes() + b"\x7f"
        source = samples.astype(np.float32) / 32768.0
        output_count = max(1, int(round(sample_count * 16000 / float(rate))))
        positions = np.linspace(0, sample_count - 1, output_count)
        expected = np.interp(positions, np.arange(sample_count), source).astype(np.float32)
        expected_rms = float(np.sqrt(np.mean(expected * expected)) * 32768.0)
        cases.append((rate, raw, expected, expected_rms))

    native_results = []
    python_results = []
    old_disable = os.environ.get("NOAH_DISABLE_NATIVE")
    try:
        os.environ.pop("NOAH_DISABLE_NATIVE", None)
        native_core.reload_native()
        for rate, raw, _expected, _expected_rms in cases:
            listener._rate = rate
            native_results.append(listener._decode_frame(raw))

        os.environ["NOAH_DISABLE_NATIVE"] = "1"
        native_core.reload_native()
        for rate, raw, _expected, _expected_rms in cases:
            listener._rate = rate
            python_results.append(listener._decode_frame(raw))
    finally:
        if old_disable is None:
            os.environ.pop("NOAH_DISABLE_NATIVE", None)
        else:
            os.environ["NOAH_DISABLE_NATIVE"] = old_disable
        native_core.reload_native()

    for case, native_result, python_result in zip(cases, native_results, python_results):
        rate, _raw, expected, expected_rms = case
        native_audio, native_rms = native_result
        python_audio, python_rms = python_result
        assert np.allclose(native_audio, expected, rtol=0.0, atol=1e-7), rate
        assert abs(native_rms - expected_rms) < 0.002, rate
        assert np.array_equal(python_audio, expected), rate
        assert python_rms == expected_rms, rate
