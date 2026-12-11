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
