"""Stable Python facade for the optional C++20 Native Core.

The shared ABI registry and audio, index, and game-layer implementations live
in private domain modules. Applications should keep importing this module so
its public API, fallback behavior, and C ABI compatibility remain centralized.
"""
from __future__ import annotations

import ctypes
from typing import Any

from ._native_core import registry as _registry

_ROOT = _registry._ROOT
_NATIVE_BUILD = _registry._NATIVE_BUILD
_IGNORED_DIRS = _registry._IGNORED_DIRS
_NATIVE_ABI_VERSION = _registry._NATIVE_ABI_VERSION
_NATIVE_PCM_DECODE_MAX_SAMPLES = _registry._NATIVE_PCM_DECODE_MAX_SAMPLES
_NATIVE_PCM_DECIMATE_MAX_SAMPLES = _registry._NATIVE_PCM_DECIMATE_MAX_SAMPLES
_RMS_NATIVE_MAX_SAMPLES = _registry._RMS_NATIVE_MAX_SAMPLES
_RMS_NUMPY_MIN_SAMPLES = _registry._RMS_NUMPY_MIN_SAMPLES
_NATIVE_ABI_CONTRACTS = _registry._NATIVE_ABI_CONTRACTS
_NativeRegistry = _registry._NativeRegistry
_NAT = _registry._NAT
_ext = _registry._ext


def _load_lib(stem: str) -> ctypes.CDLL | None:
    """Compatibility hook that honors the facade's current build directory."""
    return _registry._load_lib(stem, build_dir=_NATIVE_BUILD)


def reload_native() -> dict[str, bool]:
    # Mirror facade-level overrides used by embedders and ABI compatibility tests.
    _registry._NATIVE_BUILD = _NATIVE_BUILD
    _registry._NATIVE_ABI_CONTRACTS = _NATIVE_ABI_CONTRACTS
    _NAT.reload()
    return native_status()


def native_status() -> dict[str, Any]:
    status = _registry.native_status()
    status["build_dir"] = str(_NATIVE_BUILD)
    return status


from ._native_core import audio as _audio, game as _game, index as _index, text as _text  # noqa: E402

_ctypes_i16_array = _audio._ctypes_i16_array
_numpy_rms_pcm16le_if_loaded = _audio._numpy_rms_pcm16le_if_loaded
rms_i16 = _audio.rms_i16
rms_pcm16le = _audio.rms_pcm16le
pcm16le_to_float32_with_rms = _audio.pcm16le_to_float32_with_rms
pcm16le_decimate_to_float32_with_rms = _audio.pcm16le_decimate_to_float32_with_rms
pcm16le_resample_linear_to_float32_with_rms = _audio.pcm16le_resample_linear_to_float32_with_rms
vad_active_i16 = _audio.vad_active_i16
aec_subtract_i16 = _audio.aec_subtract_i16
smooth_pos = _game.smooth_pos
clamp_frame = _game.clamp_frame
fast_fnv1a = _index.fast_fnv1a
fuzzy_upper_bound_mask = _index.fuzzy_upper_bound_mask
fuzzy_ratio = _index.fuzzy_ratio
fuzzy_ratio_batch = _index.fuzzy_ratio_batch
fuzzy_score_batch = _index.fuzzy_score_batch
fuzzy_score_rows = _index.fuzzy_score_rows
fuzzy_match_rows = _index.fuzzy_match_rows
name_match_bonus_batch = _index.name_match_bonus_batch
score_search_rows = _index.score_search_rows
score_search_rows_topk = _index.score_search_rows_topk
prepare_index_rows = _index.prepare_index_rows
count_files_fast = _index.count_files_fast
dialogue_tokens_native = _text.dialogue_tokens_native
extract_words_native = _text.extract_words_native
normalize_lower_native = _text.normalize_lower_native
swap_layout_native = _text.swap_layout_native
ru_to_lat_native = _text.ru_to_lat_native
lat_to_ru_native = _text.lat_to_ru_native
expand_file_query_native = _text.expand_file_query_native
