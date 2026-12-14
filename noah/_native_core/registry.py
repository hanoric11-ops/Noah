"""Shared Native Core ABI loader and process-wide library registry."""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_NATIVE_BUILD = _ROOT / "native" / "build"

_IGNORED_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "build", "dist"}
_NATIVE_ABI_VERSION = 20260701
# Measured backend crossovers differ by kernel. PCM decode+RMS shows a
# repeatable native win through 16,384 samples; beyond that, crossover results
# vary more by run and host, so keep the automatic dispatch conservative.
_NATIVE_PCM_DECODE_MAX_SAMPLES = 16_384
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
    "noah_native_text": (
        "noah_text_abi_version",
        ("noah_text_dialogue_tokens_utf8",),
    ),
}

def _load_lib(stem: str, *, build_dir: Path | None = None) -> ctypes.CDLL | None:
    if os.environ.get("NOAH_DISABLE_NATIVE", "").strip() in ("1", "true", "yes"):
        return None
    contract = _NATIVE_ABI_CONTRACTS.get(stem)
    if contract is None:
        return None
    abi_symbol, required_symbols = contract
    ext = _ext()
    native_build = _NATIVE_BUILD if build_dir is None else build_dir
    for cand in (
        native_build / f"{stem}{ext}",
        native_build / "Release" / f"{stem}{ext}",
        native_build / f"lib{stem}{ext}",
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

def _ext() -> str:
    if sys.platform.startswith("win"):
        return ".dll"
    if sys.platform == "darwin":
        return ".dylib"
    return ".so"

class _NativeRegistry:
    def __init__(self) -> None:
        self.io = None
        self.io_rms_pcm16le = None
        self.io_pcm16le_to_float32_with_rms = None
        self.io_pcm16le_decimate_to_float32_with_rms = None
        self.io_pcm16le_resample_linear_to_float32_with_rms = None
        self.index = None
        self.index_fuzzy_prefilter = None
        self.index_fuzzy_ratio = None
        self.index_fuzzy_ratio_batch = None
        self.index_fuzzy_score_batch = None
        self.index_fuzzy_score_rows = None
        self.index_fuzzy_match_rows = None
        self.index_name_match_bonus_batch = None
        self.index_score_search_rows = None
        self.index_score_search_rows_topk = None
        self.index_prepare_rows = None
        self.game = None
        self.text = None
        self.text_extract_words = None
        self.text_normalize_lower = None
        self.text_swap_layout = None
        self.text_ru_to_lat = None
        self.text_lat_to_ru = None
        self.text_expand_file_query = None
        self.reload()

    def reload(self) -> None:
        self.io_rms_pcm16le = None
        self.io_pcm16le_to_float32_with_rms = None
        self.io_pcm16le_decimate_to_float32_with_rms = None
        self.io_pcm16le_resample_linear_to_float32_with_rms = None
        self.index_fuzzy_prefilter = None
        self.index_fuzzy_ratio = None
        self.index_fuzzy_ratio_batch = None
        self.index_fuzzy_score_batch = None
        self.index_fuzzy_score_rows = None
        self.index_fuzzy_match_rows = None
        self.index_name_match_bonus_batch = None
        self.index_score_search_rows = None
        self.index_score_search_rows_topk = None
        self.index_prepare_rows = None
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
            self.index_fuzzy_ratio = getattr(
                self.index, "noah_index_fuzzy_ratio_utf8", None,
            )
            if self.index_fuzzy_ratio is not None:
                self.index_fuzzy_ratio.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.index_fuzzy_ratio.restype = ctypes.c_double
            self.index_fuzzy_ratio_batch = getattr(
                self.index, "noah_index_fuzzy_ratio_batch_utf8", None,
            )
            if self.index_fuzzy_ratio_batch is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                double_ptr = ctypes.POINTER(ctypes.c_double)
                self.index_fuzzy_ratio_batch.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                    double_ptr, ctypes.c_int32,
                ]
                self.index_fuzzy_ratio_batch.restype = ctypes.c_int32
            self.index_fuzzy_score_batch = getattr(
                self.index, "noah_index_fuzzy_score_batch_utf8", None,
            )
            if self.index_fuzzy_score_batch is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                double_ptr = ctypes.POINTER(ctypes.c_double)
                self.index_fuzzy_score_batch.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                    ctypes.c_double, ctypes.c_double,
                    double_ptr, ctypes.c_int32,
                ]
                self.index_fuzzy_score_batch.restype = ctypes.c_int32

            self.index_fuzzy_score_rows = getattr(
                self.index, "noah_index_fuzzy_score_rows_utf8", None,
            )
            if self.index_fuzzy_score_rows is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                double_ptr = ctypes.POINTER(ctypes.c_double)
                self.index_fuzzy_score_rows.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr,
                    ctypes.c_int32,
                    ctypes.c_double, ctypes.c_double,
                    double_ptr, ctypes.c_int32,
                ]
                self.index_fuzzy_score_rows.restype = ctypes.c_int32

            self.index_fuzzy_match_rows = getattr(
                self.index, "noah_index_fuzzy_match_rows_utf8", None,
            )
            if self.index_fuzzy_match_rows is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                double_ptr = ctypes.POINTER(ctypes.c_double)
                self.index_fuzzy_match_rows.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr,
                    ctypes.c_int32,
                    ctypes.c_double, ctypes.c_double,
                    ctypes.c_int32,
                    int32_ptr, ctypes.c_int32,
                    int32_ptr,
                ]
                self.index_fuzzy_match_rows.restype = ctypes.c_int32

            self.index_name_match_bonus_batch = getattr(
                self.index, "noah_index_name_match_bonus_batch_utf8", None,
            )
            if self.index_name_match_bonus_batch is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                self.index_name_match_bonus_batch.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                    int32_ptr, ctypes.c_int32,
                ]
                self.index_name_match_bonus_batch.restype = ctypes.c_int32

            self.index_score_search_rows = getattr(
                self.index, "noah_index_score_search_rows_utf8", None,
            )
            if self.index_score_search_rows is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                self.index_score_search_rows.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                    ctypes.c_int32,
                    int32_ptr, ctypes.c_int32,
                ]
                self.index_score_search_rows.restype = ctypes.c_int32

            self.index_score_search_rows_topk = getattr(
                self.index, "noah_index_score_search_rows_topk_utf8", None,
            )
            if self.index_score_search_rows_topk is not None:
                int32_ptr = ctypes.POINTER(ctypes.c_int32)
                self.index_score_search_rows_topk.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                    ctypes.c_int32,
                    ctypes.c_int32,
                    int32_ptr, int32_ptr, ctypes.c_int32,
                ]
                self.index_score_search_rows_topk.restype = ctypes.c_int32

            self.index_prepare_rows = getattr(
                self.index, "noah_index_prepare_rows_utf8", None,
            )
            if self.index_prepare_rows is not None:
                self.index_prepare_rows.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_int32), ctypes.c_int32,
                ]
                self.index_prepare_rows.restype = ctypes.c_int32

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

        self.text = _load_lib("noah_native_text")
        self.text_extract_words = None
        self.text_normalize_lower = None
        self.text_swap_layout = None
        self.text_ru_to_lat = None
        self.text_lat_to_ru = None
        self.text_expand_file_query = None
        if self.text is not None:
            self.text.noah_text_abi_version.restype = ctypes.c_int32
            self.text.noah_text_dialogue_tokens_utf8.argtypes = [
                ctypes.c_char_p, ctypes.c_int32,
                ctypes.c_char_p, ctypes.c_int32,
            ]
            self.text.noah_text_dialogue_tokens_utf8.restype = ctypes.c_int32
            self.text_extract_words = getattr(self.text, "noah_text_extract_words_utf8", None)
            if self.text_extract_words is not None:
                self.text_extract_words.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.text_extract_words.restype = ctypes.c_int32
            self.text_normalize_lower = getattr(self.text, "noah_text_normalize_lower_utf8", None)
            if self.text_normalize_lower is not None:
                self.text_normalize_lower.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.text_normalize_lower.restype = ctypes.c_int32
            self.text_swap_layout = getattr(self.text, "noah_text_swap_layout_utf8", None)
            if self.text_swap_layout is not None:
                self.text_swap_layout.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.text_swap_layout.restype = ctypes.c_int32
            self.text_ru_to_lat = getattr(self.text, "noah_text_ru_to_lat_utf8", None)
            if self.text_ru_to_lat is not None:
                self.text_ru_to_lat.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.text_ru_to_lat.restype = ctypes.c_int32
            self.text_lat_to_ru = getattr(self.text, "noah_text_lat_to_ru_utf8", None)
            if self.text_lat_to_ru is not None:
                self.text_lat_to_ru.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.text_lat_to_ru.restype = ctypes.c_int32
            self.text_expand_file_query = getattr(self.text, "noah_text_expand_file_query_utf8", None)
            if self.text_expand_file_query is not None:
                self.text_expand_file_query.argtypes = [
                    ctypes.c_char_p, ctypes.c_int32,
                    ctypes.c_char_p, ctypes.c_int32,
                ]
                self.text_expand_file_query.restype = ctypes.c_int32

_NAT = _NativeRegistry()

def native_status() -> dict[str, Any]:
    return {
        "io_loaded": _NAT.io is not None,
        "io_pcm16le_loaded": _NAT.io_rms_pcm16le is not None,
        "io_pcm16le_decode_loaded": _NAT.io_pcm16le_to_float32_with_rms is not None,
        "io_pcm16le_decimate_loaded": _NAT.io_pcm16le_decimate_to_float32_with_rms is not None,
        "io_pcm16le_resample_loaded": _NAT.io_pcm16le_resample_linear_to_float32_with_rms is not None,
        "index_loaded": _NAT.index is not None,
        "index_fuzzy_prefilter_loaded": _NAT.index_fuzzy_prefilter is not None,
        "index_fuzzy_ratio_loaded": _NAT.index_fuzzy_ratio is not None,
        "index_fuzzy_ratio_batch_loaded": getattr(_NAT, 'index_fuzzy_ratio_batch', None) is not None,
        "index_fuzzy_score_batch_loaded": getattr(_NAT, 'index_fuzzy_score_batch', None) is not None,
        "index_fuzzy_score_rows_loaded": getattr(_NAT, 'index_fuzzy_score_rows', None) is not None,
        "index_fuzzy_match_rows_loaded": getattr(_NAT, 'index_fuzzy_match_rows', None) is not None,
        "index_name_match_bonus_batch_loaded": getattr(_NAT, 'index_name_match_bonus_batch', None) is not None,
        "index_score_search_rows_loaded": getattr(_NAT, 'index_score_search_rows', None) is not None,
        "index_score_search_rows_topk_loaded": getattr(_NAT, 'index_score_search_rows_topk', None) is not None,
        "index_prepare_rows_loaded": getattr(_NAT, 'index_prepare_rows', None) is not None,
        "game_loaded": _NAT.game is not None,
        "text_loaded": _NAT.text is not None,
        "text_extract_words_loaded": _NAT.text_extract_words is not None,
        "text_normalize_lower_loaded": _NAT.text_normalize_lower is not None,
        "text_swap_layout_loaded": getattr(_NAT, 'text_swap_layout', None) is not None,
        "text_ru_to_lat_loaded": getattr(_NAT, 'text_ru_to_lat', None) is not None,
        "text_lat_to_ru_loaded": getattr(_NAT, 'text_lat_to_ru', None) is not None,
        "text_expand_file_query_loaded": getattr(_NAT, 'text_expand_file_query', None) is not None,
        "build_dir": str(_NATIVE_BUILD),
    }
