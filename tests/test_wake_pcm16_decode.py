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
