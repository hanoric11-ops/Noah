"""Native Core audio kernels and exact Python fallbacks."""
from __future__ import annotations

import array
import ctypes
import math
import operator
import sys

from .registry import (
    _NAT,
    _NATIVE_PCM_DECODE_MAX_SAMPLES,
    _NATIVE_PCM_DECIMATE_MAX_SAMPLES,
    _RMS_NATIVE_MAX_SAMPLES,
    _RMS_NUMPY_MIN_SAMPLES,
)

def _ctypes_i16_array(
    values: list[int] | tuple[int, ...],
    count: int | None = None,
):
    """Build a native int16 buffer without per-sample ctypes argument packing."""
    n = len(values) if count is None else count
    if n <= 0:
        return (ctypes.c_int16 * 0)()
    source = values if n == len(values) else values[:n]
    try:
        packed = array.array("h", source)
    except (OverflowError, TypeError, ValueError):
        packed = None
    if packed is not None and packed.itemsize == ctypes.sizeof(ctypes.c_int16):
        return (ctypes.c_int16 * n).from_buffer(packed)
    # Preserve ctypes' existing coercion/wrapping for out-of-range or unusual
    # int-convertible inputs; the fast path covers the normal signed-PCM16 case.
    return (ctypes.c_int16 * n)(*[int(source[i]) for i in range(n)])

def rms_i16(samples: list[int] | tuple[int, ...]) -> float:
    n = len(samples)
    if n == 0:
        return 0.0
    if _NAT.io is not None:
        arr = _ctypes_i16_array(samples)
        return float(_NAT.io.noah_io_rms_i16(arr, n))
    # PCM16 squares and their realistic frame sums fit exactly in Python ints;
    # avoid two int-to-float conversions per sample in the fallback loop.
    acc = sum(sample * sample for sample in map(int, samples))
    return math.sqrt(acc / n)

def _numpy_rms_pcm16le_if_loaded(
    raw: bytes,
    byte_count: int,
    count: int,
) -> float | None:
    """Use the vectorized RMS fallback without importing NumPy on audio callbacks."""
    np = sys.modules.get("numpy")
    if np is None:
        return None
    try:
        samples = np.frombuffer(raw[:byte_count], dtype="<i2")
        squares = np.square(samples, dtype=np.int32)
        sum_squares = int(np.sum(squares, dtype=np.uint64))
        return math.sqrt(sum_squares / count)
    except Exception:
        return None

def rms_pcm16le(data: bytes | bytearray | memoryview) -> float:
    """RMS for little-endian PCM16 without a Python sample list."""
    raw = data if isinstance(data, bytes) else bytes(data)
    byte_count = len(raw) - (len(raw) % 2)
    if byte_count <= 0:
        return 0.0
    count = byte_count // 2
    if count >= _RMS_NUMPY_MIN_SAMPLES and (
        _NAT.io_rms_pcm16le is None or count > _RMS_NATIVE_MAX_SAMPLES
    ):
        numpy_rms = _numpy_rms_pcm16le_if_loaded(raw, byte_count, count)
        if numpy_rms is not None:
            return numpy_rms
    if _NAT.io_rms_pcm16le is not None and byte_count <= 0x7FFFFFFF:
        ptr = ctypes.cast(ctypes.c_char_p(raw), ctypes.POINTER(ctypes.c_uint8))
        return float(_NAT.io_rms_pcm16le(ptr, byte_count))
    import struct
    acc = sum(float(sample) * float(sample)
              for (sample,) in struct.iter_unpack("<h", raw[:byte_count]))
    return math.sqrt(acc / count)

def pcm16le_to_float32_with_rms(
    data: bytes | bytearray | memoryview,
):
    """Decode PCM16LE to normalized float32 and return RMS in int16 units.

    The native path combines conversion and RMS in one pass for ordinary wake
    frames. Very large arrays use NumPy's vectorized fallback when it benchmarks
    faster; both paths ignore an odd trailing byte.
    """
    import numpy as np

    raw = data if isinstance(data, bytes) else bytes(data)
    byte_count = len(raw) - (len(raw) % 2)
    count = byte_count // 2
    if count <= 0:
        return np.empty(0, dtype=np.float32), 0.0

    if (_NAT.io_pcm16le_to_float32_with_rms is not None
            and byte_count <= 0x7FFFFFFF
            and count <= _NATIVE_PCM_DECODE_MAX_SAMPLES):
        output = np.empty(count, dtype=np.float32)
        rms = ctypes.c_double()
        source = ctypes.cast(ctypes.c_char_p(raw), ctypes.POINTER(ctypes.c_uint8))
        written = _NAT.io_pcm16le_to_float32_with_rms(
            source, byte_count,
            output.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), count,
            ctypes.byref(rms),
        )
        if written == count:
            return output, float(rms.value)

    output = np.frombuffer(raw[:byte_count], dtype="<i2").astype(np.float32) / 32768.0
    frame_rms = (
        float(np.sqrt(np.mean(output * output)) * 32768.0)
        if output.size else 0.0
    )
    return output, frame_rms

def pcm16le_decimate_to_float32_with_rms(
    data: bytes | bytearray | memoryview,
    step: int,
):
    """Decode every ``step``-th PCM16LE sample and return its float32 frame/RMS.

    This is intended for integer-ratio downsampling (for example, 48 kHz to
    16 kHz). The native implementation selects samples and computes RMS in one
    pass for normal frames; large outputs use NumPy when its vectorized path is
    faster. An odd final byte is ignored.
    """
    import numpy as np

    stride = operator.index(step)
    if stride <= 0:
        raise ValueError("step must be a positive integer")
    if stride == 1:
        return pcm16le_to_float32_with_rms(data)

    raw = data if isinstance(data, bytes) else bytes(data)
    byte_count = len(raw) - (len(raw) % 2)
    sample_count = byte_count // 2
    output_count = (sample_count + stride - 1) // stride
    if output_count <= 0:
        return np.empty(0, dtype=np.float32), 0.0

    if (_NAT.io_pcm16le_decimate_to_float32_with_rms is not None
            and byte_count <= 0x7FFFFFFF and stride <= 0x7FFFFFFF
            and output_count <= _NATIVE_PCM_DECIMATE_MAX_SAMPLES):
        output = np.empty(output_count, dtype=np.float32)
        rms = ctypes.c_double()
        source = ctypes.cast(ctypes.c_char_p(raw), ctypes.POINTER(ctypes.c_uint8))
        written = _NAT.io_pcm16le_decimate_to_float32_with_rms(
            source, byte_count, stride,
            output.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), output_count,
            ctypes.byref(rms),
        )
        if written == output_count:
            return output, float(rms.value)

    selected = np.frombuffer(raw[:byte_count], dtype="<i2")[::stride]
    output = selected.astype(np.float32) / 32768.0
    frame_rms = float(np.sqrt(np.mean(output * output)) * 32768.0)
    return output, frame_rms

def pcm16le_resample_linear_to_float32_with_rms(
    data: bytes | bytearray | memoryview,
    source_rate: int,
    target_rate: int = 16000,
):
    """Linearly resample PCM16LE to float32 and report RMS in int16 units.

    Output sizing follows ``round(sample_count * target_rate / source_rate)``
    and interpolation uses evenly spaced endpoints, matching WakeListener's
    NumPy implementation. Older native libraries retain the NumPy fallback.
    """
    import numpy as np

    source_hz = operator.index(source_rate)
    target_hz = operator.index(target_rate)
    if source_hz <= 0 or target_hz <= 0:
        raise ValueError("sample rates must be positive integers")

    raw = data if isinstance(data, bytes) else bytes(data)
    byte_count = len(raw) - (len(raw) % 2)
    sample_count = byte_count // 2
    if sample_count <= 0:
        return np.empty(0, dtype=np.float32), 0.0
    if source_hz == target_hz:
        return pcm16le_to_float32_with_rms(raw[:byte_count])

    output_count = max(1, int(round(sample_count * target_hz / float(source_hz))))
    if (_NAT.io_pcm16le_resample_linear_to_float32_with_rms is not None
            and byte_count <= 0x7FFFFFFF and output_count <= 0x7FFFFFFF):
        output = np.empty(output_count, dtype=np.float32)
        rms = ctypes.c_double()
        source = ctypes.cast(ctypes.c_char_p(raw), ctypes.POINTER(ctypes.c_uint8))
        written = _NAT.io_pcm16le_resample_linear_to_float32_with_rms(
            source, byte_count, output_count,
            output.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), output_count,
            ctypes.byref(rms),
        )
        if written == output_count:
            return output, float(rms.value)

    source = np.frombuffer(raw[:byte_count], dtype="<i2").astype(np.float32) / 32768.0
    target_x = np.linspace(0, sample_count - 1, output_count)
    output = np.interp(target_x, np.arange(sample_count), source).astype(np.float32)
    frame_rms = float(np.sqrt(np.mean(output * output)) * 32768.0)
    return output, frame_rms

def vad_active_i16(samples: list[int] | tuple[int, ...], threshold_rms: float = 350.0) -> bool:
    if not samples:
        return False
    if _NAT.io is not None:
        n = len(samples)
        arr = _ctypes_i16_array(samples)
        return bool(_NAT.io.noah_io_vad_active_i16(arr, n, float(threshold_rms)))
    return rms_i16(samples) >= float(threshold_rms)

def aec_subtract_i16(
    mic: list[int] | tuple[int, ...],
    ref: list[int] | tuple[int, ...],
    gain: float = 0.85,
) -> list[int]:
    n = min(len(mic), len(ref))
    if n <= 0:
        return []
    g = max(0.0, min(2.0, float(gain)))
    if _NAT.io is not None:
        a_m = _ctypes_i16_array(mic, n)
        a_r = _ctypes_i16_array(ref, n)
        a_o = (ctypes.c_int16 * n)()
        _NAT.io.noah_io_aec_subtract_i16(a_m, a_r, a_o, n, g)
        try:
            # ctypes' per-index access dominates this wrapper after the native
            # subtract; materialize the output list through the buffer protocol.
            return memoryview(a_o).cast("B").cast("h").tolist()
        except Exception:
            # Keep the existing conversion for interpreters without this view.
            return [int(a_o[i]) for i in range(n)]
    out: list[int] = []
    for i in range(n):
        v = int(round(max(-32768.0, min(32767.0, float(mic[i]) - g * float(ref[i])))))
        out.append(v)
    return out
