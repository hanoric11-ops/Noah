"""Python-обёртка C++20 Native Core со строгим 100% Python fallback.

Пытается загрузить скомпилированные библиотеки из ``native/build/``:
  • ``noah_native_io.{dll,so}`` — PCM16LE decode/decimation/resampling/RMS/VAD,
    AEC subtract, сигнатура хоткеев;
  • ``noah_native_index.{dll,so}`` — рекурсивный подсчёт файлов, FNV-1a и
    необязательный UTF-8 prefilter нечёткого поиска;
  • ``noah_game_layer.{dll,so}`` — сглаживание координат оверлея/аватара и зажим к экрану.

Если бинарники ещё не собраны или выставлен ``NOAH_DISABLE_NATIVE=1``,
каждая функция автоматически выполняется на чистом Python без потери точности.
"""
from __future__ import annotations

import array
import ctypes
import math
import operator
import os
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
_NATIVE_BUILD = _ROOT / "native" / "build"
_IGNORED_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "build", "dist"}
_NATIVE_ABI_VERSION = 20260701
# Measured backend crossovers differ by kernel; keep normal wake chunks native
# and route oversized buffers through NumPy when it is already loaded.
_NATIVE_PCM_DECODE_MAX_SAMPLES = 12_288
_NATIVE_PCM_DECIMATE_MAX_SAMPLES = 16_384
_RMS_NATIVE_MAX_SAMPLES = 12_288
_RMS_NUMPY_MIN_SAMPLES = 64
_NATIVE_ABI_CONTRACTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "noah_native_io": (
        "noah_io_abi_version",
        (
            "noah_io_rms_i16",
            "noah_io_vad_active_i16",
            "noah_io_aec_subtract_i16",
            "noah_io_hotkey_signature",
        ),
    ),
    "noah_native_index": (
        "noah_index_abi_version",
        ("noah_index_fast_fnv1a", "noah_index_count_files"),
    ),
    "noah_game_layer": (
        "noah_game_abi_version",
        (
            "noah_game_layer_probe",
            "noah_game_smooth_pos",
            "noah_game_clamp_frame",
        ),
    ),
}


def _ext() -> str:
    if sys.platform.startswith("win"):
        return ".dll"
    if sys.platform == "darwin":
        return ".dylib"
    return ".so"


def _load_lib(stem: str) -> ctypes.CDLL | None:
    if os.environ.get("NOAH_DISABLE_NATIVE", "").strip() in ("1", "true", "yes"):
        return None
    contract = _NATIVE_ABI_CONTRACTS.get(stem)
    if contract is None:
        return None
    abi_symbol, required_symbols = contract
    ext = _ext()
    for cand in (
        _NATIVE_BUILD / f"{stem}{ext}",
        _NATIVE_BUILD / "Release" / f"{stem}{ext}",
        _NATIVE_BUILD / f"lib{stem}{ext}",
    ):
        if not cand.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(cand))
            abi_fn = getattr(lib, abi_symbol, None)
            if abi_fn is None:
                continue
            abi_fn.restype = ctypes.c_int32
            if int(abi_fn()) != _NATIVE_ABI_VERSION:
                continue
            if any(getattr(lib, symbol, None) is None for symbol in required_symbols):
                continue
            return lib
        except Exception:
            # A stale, partial, or unloadable optional library must never
            # prevent importing Noah; callers retain their Python fallback.
            continue
    return None


class _NativeRegistry:
    def __init__(self) -> None:
        self.io = None
        self.io_rms_pcm16le = None
        self.io_pcm16le_to_float32_with_rms = None
        self.io_pcm16le_decimate_to_float32_with_rms = None
        self.io_pcm16le_resample_linear_to_float32_with_rms = None
        self.index = None
        self.index_fuzzy_prefilter = None
        self.game = None
        self.reload()

    def reload(self) -> None:
        self.io_rms_pcm16le = None
        self.io_pcm16le_to_float32_with_rms = None
        self.io_pcm16le_decimate_to_float32_with_rms = None
        self.io_pcm16le_resample_linear_to_float32_with_rms = None
        self.index_fuzzy_prefilter = None
        self.io = _load_lib("noah_native_io")
        if self.io is not None:
            self.io.noah_io_abi_version.restype = ctypes.c_int32
            self.io.noah_io_rms_i16.argtypes = [ctypes.POINTER(ctypes.c_int16), ctypes.c_int32]
            self.io.noah_io_rms_i16.restype = ctypes.c_double
            self.io_rms_pcm16le = getattr(self.io, "noah_io_rms_pcm16le", None)
            if self.io_rms_pcm16le is not None:
                self.io_rms_pcm16le.argtypes = [
                    ctypes.POINTER(ctypes.c_uint8), ctypes.c_int32,
                ]
                self.io_rms_pcm16le.restype = ctypes.c_double
            self.io_pcm16le_to_float32_with_rms = getattr(
                self.io, "noah_io_pcm16le_to_float32_with_rms", None,
            )
            if self.io_pcm16le_to_float32_with_rms is not None:
                self.io_pcm16le_to_float32_with_rms.argtypes = [
                    ctypes.POINTER(ctypes.c_uint8), ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_float), ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_double),
                ]
                self.io_pcm16le_to_float32_with_rms.restype = ctypes.c_int32
            self.io_pcm16le_decimate_to_float32_with_rms = getattr(
                self.io, "noah_io_pcm16le_decimate_to_float32_with_rms", None,
            )
            if self.io_pcm16le_decimate_to_float32_with_rms is not None:
                self.io_pcm16le_decimate_to_float32_with_rms.argtypes = [
                    ctypes.POINTER(ctypes.c_uint8), ctypes.c_int32, ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_float), ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_double),
                ]
                self.io_pcm16le_decimate_to_float32_with_rms.restype = ctypes.c_int32
            self.io_pcm16le_resample_linear_to_float32_with_rms = getattr(
                self.io, "noah_io_pcm16le_resample_linear_to_float32_with_rms", None,
            )
            if self.io_pcm16le_resample_linear_to_float32_with_rms is not None:
                self.io_pcm16le_resample_linear_to_float32_with_rms.argtypes = [
                    ctypes.POINTER(ctypes.c_uint8), ctypes.c_int32, ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_float), ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_double),
                ]
                self.io_pcm16le_resample_linear_to_float32_with_rms.restype = ctypes.c_int32
            self.io.noah_io_vad_active_i16.argtypes = [
                ctypes.POINTER(ctypes.c_int16), ctypes.c_int32, ctypes.c_double,
            ]
            self.io.noah_io_vad_active_i16.restype = ctypes.c_int32
            self.io.noah_io_aec_subtract_i16.argtypes = [
                ctypes.POINTER(ctypes.c_int16),
                ctypes.POINTER(ctypes.c_int16),
                ctypes.POINTER(ctypes.c_int16),
                ctypes.c_int32,
                ctypes.c_double,
            ]
            self.io.noah_io_aec_subtract_i16.restype = None
            self.io.noah_io_hotkey_signature.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
            self.io.noah_io_hotkey_signature.restype = ctypes.c_uint64

        self.index = _load_lib("noah_native_index")
        if self.index is not None:
            self.index.noah_index_abi_version.restype = ctypes.c_int32
            self.index.noah_index_fast_fnv1a.argtypes = [ctypes.c_char_p, ctypes.c_int32]
            self.index.noah_index_fast_fnv1a.restype = ctypes.c_uint64
            self.index.noah_index_count_files.argtypes = [ctypes.c_char_p, ctypes.c_int32]
            self.index.noah_index_count_files.restype = ctypes.c_int64
            self.index_fuzzy_prefilter = getattr(
                self.index, "noah_index_fuzzy_prefilter_utf8", None,
            )
            if self.index_fuzzy_prefilter is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                uint8_ptr = ctypes.POINTER(ctypes.c_uint8)
                self.index_fuzzy_prefilter.argtypes = [
                    uint8_ptr, ctypes.c_int32,
                    uint8_ptr, ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                    ctypes.c_double, ctypes.c_double,
                    uint8_ptr, ctypes.c_int32,
                ]
                self.index_fuzzy_prefilter.restype = ctypes.c_int32

        self.game = _load_lib("noah_game_layer")
        if self.game is not None:
            self.game.noah_game_abi_version.restype = ctypes.c_int32
            self.game.noah_game_layer_probe.restype = ctypes.c_int32
            self.game.noah_game_smooth_pos.argtypes = [
                ctypes.c_double, ctypes.c_double,
                ctypes.c_double, ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
            ]
            self.game.noah_game_smooth_pos.restype = None
            self.game.noah_game_clamp_frame.argtypes = [
                ctypes.c_int32, ctypes.c_int32,
                ctypes.c_int32, ctypes.c_int32,
                ctypes.c_int32, ctypes.c_int32,
                ctypes.POINTER(ctypes.c_int32),
                ctypes.POINTER(ctypes.c_int32),
            ]
            self.game.noah_game_clamp_frame.restype = None


_NAT = _NativeRegistry()


def reload_native() -> dict[str, bool]:
    _NAT.reload()
    return native_status()


def native_status() -> dict[str, Any]:
    return {
        "io_loaded": _NAT.io is not None,
        "io_pcm16le_loaded": _NAT.io_rms_pcm16le is not None,
        "io_pcm16le_decode_loaded": _NAT.io_pcm16le_to_float32_with_rms is not None,
        "io_pcm16le_decimate_loaded": _NAT.io_pcm16le_decimate_to_float32_with_rms is not None,
        "io_pcm16le_resample_loaded": _NAT.io_pcm16le_resample_linear_to_float32_with_rms is not None,
        "index_loaded": _NAT.index is not None,
        "index_fuzzy_prefilter_loaded": _NAT.index_fuzzy_prefilter is not None,
        "game_loaded": _NAT.game is not None,
        "build_dir": str(_NATIVE_BUILD),
    }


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


def fast_fnv1a(data: bytes | str) -> int:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    if _NAT.index is not None:
        return int(_NAT.index.noah_index_fast_fnv1a(raw, len(raw)))
    h = 14695981039346656037
    for b in raw:
        h ^= b
        h = (h * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h


def fuzzy_upper_bound_mask(
    query: str,
    candidates: list[str] | tuple[str, ...],
    *,
    min_length_ratio: float = 0.62,
    min_ratio: float = 0.72,
) -> list[bool] | None:
    """Optionally prefilter fuzzy candidates via Native Core.

    The returned booleans are the length and multiset upper-bound checks used
    by ``SequenceMatcher``. ``None`` means the optional ABI operation is absent
    or could not safely process the input; callers should use their Python
    fallback. This deliberately does not replace the exact ratio calculation.
    """
    native_fn = _NAT.index_fuzzy_prefilter
    if native_fn is None:
        return None
    if not candidates:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        output = (ctypes.c_uint8 * len(candidates))()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.POINTER(ctypes.c_uint8)),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.POINTER(ctypes.c_uint8)),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            float(min_length_ratio),
            float(min_ratio),
            output,
            len(candidates),
        ))
        if written != len(candidates):
            return None
        return [bool(value) for value in output]
    except Exception:
        # Any encoding/ctypes/native issue should leave the Python path intact.
        return None


def count_files_fast(root: str | Path, max_depth: int = 0) -> int:
    p = Path(root)
    if not p.is_dir():
        return -1
    if _NAT.index is not None:
        try:
            root_utf8 = str(p).encode("utf-8")
        except UnicodeEncodeError:
            # POSIX permits filenames that are not valid UTF-8; the Python
            # filesystem walker can still enumerate them via surrogateescape.
            root_utf8 = None
        if root_utf8 is not None:
            try:
                res = int(_NAT.index.noah_index_count_files(
                    root_utf8, int(max_depth),
                ))
                if res >= 0:
                    return res
            except (OverflowError, TypeError, ValueError):
                pass
    total = 0
    # os.walk appends each child directory to the supplied root. Count path
    # components without resolving/stat'ing every directory; unlimited walks
    # do not need depth calculation at all.
    base_depth = len(p.parts) if max_depth > 0 else 0
    for cur_root, dirs, files in os.walk(p):
        if max_depth > 0 and len(Path(cur_root).parts) - base_depth >= max_depth:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in _IGNORED_DIRS]
        total += len(files)
    return total


def smooth_pos(
    cur_x: float,
    cur_y: float,
    target_x: float,
    target_y: float,
    alpha: float = 0.25,
) -> tuple[float, float]:
    a = max(0.0, min(1.0, float(alpha)))
    if _NAT.game is not None:
        ox = ctypes.c_double()
        oy = ctypes.c_double()
        _NAT.game.noah_game_smooth_pos(
            float(cur_x), float(cur_y),
            float(target_x), float(target_y),
            a, ctypes.byref(ox), ctypes.byref(oy),
        )
        return float(ox.value), float(oy.value)
    return cur_x + (target_x - cur_x) * a, cur_y + (target_y - cur_y) * a


def clamp_frame(
    x: int,
    y: int,
    w: int,
    h: int,
    scr_w: int,
    scr_h: int,
) -> tuple[int, int]:
    if _NAT.game is not None:
        ox = ctypes.c_int32()
        oy = ctypes.c_int32()
        _NAT.game.noah_game_clamp_frame(
            int(x), int(y), int(w), int(h), int(scr_w), int(scr_h),
            ctypes.byref(ox), ctypes.byref(oy),
        )
        return int(ox.value), int(oy.value)
    mx = max(0, int(scr_w) - int(w))
    my = max(0, int(scr_h) - int(h))
    return max(0, min(mx, int(x))), max(0, min(my, int(y)))
