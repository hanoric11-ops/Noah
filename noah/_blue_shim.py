"""Встроенный ONNX-адаптер Blue TTS v3 (fallback без пакета ``blue_onnx``).

Зачем нужен: на PyPI пакет ``blue-onnx`` требует Python >= 3.12, хотя сами
графы BlueV3 работают через стандартный ``onnxruntime`` + ``numpy`` даже
на Python 3.10 / 3.11 (см. ``voice_report.txt``).

Когда ``import blue_onnx`` доступен — ``BlueMouth`` использует его.
Если ``blue_onnx`` отсутствует, но есть ``onnxruntime`` и ``numpy``,
``BlueMouth`` подключает этот модуль с совместимым API:
``load_onnx``, ``load_cfgs``, ``UnicodeProcessor``, ``load_voice_style``,
``TextToSpeech``.
"""
from __future__ import annotations

import json
import os
import platform
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np


_LANG_TAG_RE = re.compile(r"</?\w+>")
_EMOJI_RE = re.compile(
    "[\U0001f600-\U0001f64f\U0001f300-\U0001f5ff\U0001f680-\U0001f6ff\U0001f700-\U0001f77f"
    "\U0001f780-\U0001f7ff\U0001f800-\U0001f8ff\U0001f900-\U0001f9ff\U0001fa00-\U0001fa6f"
    "\U0001fa70-\U0001faff☀-⛿✀-➿\U0001f1e6-\U0001f1ff]+",
    flags=re.UNICODE,
)
_AFFRICATE_LIGATURES = (
    (re.compile(r"t͡s|ts(?=[^\w]|$)", re.I), "ʦ"),
    (re.compile(r"t͡ʃ|tʃ", re.I), "ʧ"),
    (re.compile(r"d͡ʒ|dʒ", re.I), "ʤ"),
    (re.compile(r"d͡z|dz", re.I), "ʣ"),
)
_TERMINAL_RE = re.compile(r"[.!?;:,'\"')\]}…。」』】〉》›»]$")
_IPA_REPLACEMENTS = {
    "“": '"', "”": '"', "‘": "'", "’": "'", "´": "'", "`": "'",
    "–": "-", "‑": "-", "—": "-", "_": " ",
    "[": " ", "]": " ", "|": " ", "^": " ", "$": " ",
    "/": " ", "\\": " ", "#": " ", "…": "...",
}
_RELEASE_REPLACEMENTS = {
    "“": '"', "”": '"', "‘": "'", "’": "'", "´": "'", "`": "'",
    "–": "-", "‑": "-", "—": "-", "_": " ",
    "[": " ", "]": " ", "|": " ", "^": " ", "$": " ",
}


@dataclass
class Style:
    ttl: np.ndarray
    dp: np.ndarray
    model: str | None = None
    speed_scale: list[dict[str, float] | None] | None = None


def _as_int(val, default: int) -> int:
    if isinstance(val, bool) or isinstance(val, (dict, list, tuple, set)) or val is None:
        return default
    if isinstance(val, (int, float)):
        return int(val)
    if isinstance(val, str):
        try:
            return int(float(val.strip()))
        except ValueError:
            return default
    return default


def _parse_speed_scale(val) -> dict[str, float] | None:
    if not isinstance(val, dict):
        return None
    out: dict[str, float] = {}
    for k, v in val.items():
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if np.isfinite(f) and f > 0.0:
            out[str(k)] = f
    return out or None


def _speed_divisor(speed: float, scales: list | None, langs: list[str]) -> float | np.ndarray:
    divs = []
    for i, lg in enumerate(langs):
        factor = 1.0
        if scales and i < len(scales) and isinstance(scales[i], dict):
            sc = scales[i]
            f = sc.get(lg)
            if f is None and isinstance(lg, str):
                f = sc.get(lg.lower().split("-")[0])
            if f is not None:
                factor = float(f)
        divs.append(max(float(speed) * factor, 1e-6))
    if not divs:
        return max(float(speed), 1e-6)
    if all(d == divs[0] for d in divs):
        return divs[0]
    return np.asarray(divs, dtype=np.float32)


def _int8_beneficial() -> bool:
    machine = platform.machine().lower()
    system = platform.system().lower()
    if machine in ("x86_64", "amd64", "x64", "i686", "x86"):
        return True
    return machine in ("aarch64", "arm64") and system != "darwin"


_DLL_DIR_HANDLES: list = []
_CUDA_PROBE_DONE = False
_CUDA_PROBE_OK: bool | None = None
_CUDA_PROBE_LOGGED = False


def _register_cuda_dll_dirs() -> None:
    """Добавить папки с CUDA/cuDNN DLL в PATH / add_dll_directory на Windows."""
    if os.name != "nt":
        return
    import sys as _sys
    import sysconfig as _syscfg

    cand_dirs: list[Path] = []
    cuda_env = str(os.environ.get("CUDA_PATH") or os.environ.get("CUDA_HOME") or "").strip()
    if cuda_env:
        cand_dirs.append(Path(cuda_env) / "bin")

    # Папки pip-пакетов (nvidia-cublas-cu12, nvidia-cudnn-cu12, torch/lib)
    for sp_key in ("purelib", "platlib"):
        try:
            sp = Path(_syscfg.get_path(sp_key) or "")
            if sp.is_dir():
                cand_dirs.append(sp / "torch" / "lib")
                nv = sp / "nvidia"
                if nv.is_dir():
                    for sub in nv.iterdir():
                        b = sub / "bin"
                        if b.is_dir():
                            cand_dirs.append(b)
        except Exception:
            pass

    # Собственный cudart / PrismML bin в папке Ноя (там может лежать cublasLt64_12.dll)
    try:
        from noah.paths import app_data_dir
        ad = app_data_dir()
        cand_dirs.extend([ad / "bin" / "prismml", ad / "bin"])
    except Exception:
        pass
    try:
        base = (
            Path(_sys.executable).resolve().parent
            if getattr(_sys, "frozen", False)
            else Path(__file__).resolve().parent.parent
        )
        cand_dirs.extend([base / "bin" / "prismml", base / "bin"])
    except Exception:
        pass

    cur_path = os.environ.get("PATH", "")
    path_parts = [p for p in cur_path.split(os.pathsep) if p]
    for d in cand_dirs:
        try:
            if not d.is_dir():
                continue
            ds = str(d.resolve())
            if hasattr(os, "add_dll_directory"):
                try:
                    _DLL_DIR_HANDLES.append(os.add_dll_directory(ds))
                except OSError:
                    pass
            if ds not in path_parts:
                path_parts.insert(0, ds)
        except Exception:
            continue
    os.environ["PATH"] = os.pathsep.join(path_parts)


def _cuda_ort_runtime_ready(ort_mod) -> bool:
    """Проверить без C++-спама ORT, реально ли грузятся CUDA/cuDNN DLL."""
    global _CUDA_PROBE_DONE, _CUDA_PROBE_OK, _CUDA_PROBE_LOGGED
    if _CUDA_PROBE_DONE and _CUDA_PROBE_OK is not None:
        return _CUDA_PROBE_OK

    _register_cuda_dll_dirs()

    # Если установлен официальный helper onnxruntime.preload_dlls — вызовем мягко
    preload = getattr(ort_mod, "preload_dlls", None)
    if callable(preload):
        try:
            preload(cuda=True, cudnn=True)
        except Exception:
            pass

    ort_file = getattr(ort_mod, "__file__", None)
    if not ort_file:
        # Mock / stub onnxruntime в unit-тестах
        return True
    capi_dir = Path(ort_file).resolve().parent / "capi"
    cuda_lib = capi_dir / (
        "onnxruntime_providers_cuda.dll" if os.name == "nt"
        else ("libonnxruntime_providers_cuda.dylib" if platform.system() == "Darwin"
              else "libonnxruntime_providers_cuda.so")
    )
    if not cuda_lib.is_file():
        return True

    ok = True
    try:
        import ctypes
        if os.name == "nt":
            # onnxruntime_providers_cuda.dll не грузится без cublasLt64_12.dll + cudnn64_9.dll/8.dll
            ctypes.WinDLL(str(cuda_lib))
        else:
            ctypes.CDLL(str(cuda_lib))
    except OSError as exc:
        ok = False
        if not _CUDA_PROBE_LOGGED:
            _CUDA_PROBE_LOGGED = True
            try:
                from noah import journal
                journal.log(
                    "голос",
                    "CUDA для ONNX Runtime недоступна (нет системных CUDA/cuDNN DLL) "
                    "— использую DirectML/CPU без ошибок",
                    str(exc)[:120],
                )
            except Exception:
                pass
    _CUDA_PROBE_DONE = True
    _CUDA_PROBE_OK = ok
    return ok


def select_ort_providers(device: str = "auto") -> list[str]:
    """Выбрать оптимальный список ONNX Runtime провайдеров (GPU → CPU fallback).

    Порядок для `device="auto"`:
      1. `CUDAExecutionProvider` (если доступен в onnxruntime и его CUDA/cuDNN DLL загружаются);
      2. `DmlExecutionProvider` (DirectML на Windows для NVIDIA/AMD/Intel);
      3. `CPUExecutionProvider`.
    """
    dev = str(device or "auto").strip().lower()
    if dev == "cpu":
        return ["CPUExecutionProvider"]
    try:
        import onnxruntime as ort
        avail = set(ort.get_available_providers())
    except Exception:
        ort = None
        avail = set()
    if dev == "cuda":
        if "CUDAExecutionProvider" in avail and (ort is None or _cuda_ort_runtime_ready(ort)):
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        if "DmlExecutionProvider" in avail:
            return ["DmlExecutionProvider", "CPUExecutionProvider"]
        return ["CPUExecutionProvider"]
    if dev in ("dml", "directml"):
        return ["DmlExecutionProvider", "CPUExecutionProvider"] if "DmlExecutionProvider" in avail else ["CPUExecutionProvider"]
    # auto
    if "CUDAExecutionProvider" in avail and (ort is None or _cuda_ort_runtime_ready(ort)):
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    if "DmlExecutionProvider" in avail:
        return ["DmlExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


def _uses_gpu_provider(providers: list[str] | None) -> bool:
    return bool(providers) and any(
        p in ("CUDAExecutionProvider", "DmlExecutionProvider", "ROCMExecutionProvider", "CoreMLExecutionProvider")
        for p in providers
    )


def resolve_vector_estimator_path(onnx_dir: str | Path, providers: list[str] | None = None) -> Path:
    """Путь к ``vector_estimator``: на GPU оставляет fp32 (dynamic-int8 граф
    ориентирован на CPU), на x86/ARM64 CPU использует (или 1 раз создаёт)
    dynamic-int8 копию ``vector_estimator.int8.onnx`` (~2x быстрее на CPU).
    """
    od = Path(onnx_dir)
    fp32 = od / "vector_estimator.onnx"
    if _uses_gpu_provider(providers):
        return fp32
    prec = (os.environ.get("BLUE_ONNX_PRECISION") or "auto").strip().lower()
    if prec == "fp32" or (prec == "auto" and not _int8_beneficial()):
        return fp32
    int8 = od / "vector_estimator.int8.onnx"
    if int8.is_file() and int8.stat().st_size > 1_000_000:
        return int8
    if not fp32.is_file():
        return fp32
    try:
        from onnxruntime.quantization import QuantType, quantize_dynamic
    except Exception:
        return fp32
    tmp = od / f"vector_estimator.int8.onnx.tmp{os.getpid()}"
    try:
        quantize_dynamic(
            str(fp32),
            str(tmp),
            op_types_to_quantize=["MatMul", "Gemm"],
            weight_type=QuantType.QInt8,
            per_channel=True,
            reduce_range=True,
            extra_options={"MatMulConstBOnly": True},
        )
        os.replace(tmp, int8)
        return int8
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return fp32


def load_onnx(path: str, opts=None, providers: list[str] | None = None):
    import onnxruntime as ort

    provs = list(providers or ["CPUExecutionProvider"])
    sess_opts = opts
    if sess_opts is None:
        sess_opts = ort.SessionOptions()
        try:
            sess_opts.log_severity_level = 3
        except Exception:
            pass
    for _k in ("session.intra_op.allow_spinning", "session.inter_op.allow_spinning"):
        try:
            sess_opts.add_session_config_entry(_k, "0")
        except Exception:
            pass
    if "DmlExecutionProvider" in provs:
        # DirectML в ONNX Runtime требует отключённый mem_pattern
        try:
            sess_opts.enable_mem_pattern = False
        except Exception:
            pass
    try:
        return ort.InferenceSession(str(path), sess_options=sess_opts, providers=provs)
    except Exception:
        if provs != ["CPUExecutionProvider"]:
            return ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
        raise


def load_cfgs(onnx_dir: str | Path) -> dict:
    od = Path(onnx_dir)
    cfgs: dict = {}
    tts_json = od / "tts.json"
    if tts_json.is_file():
        loaded = json.loads(tts_json.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            cfgs = loaded
    cfgs["_onnx_dir"] = str(od)
    stats_p = od / "stats.npz"
    if stats_p.is_file():
        try:
            with np.load(stats_p) as z:
                cfgs["_stats"] = {k: np.asarray(z[k], dtype=np.float32) for k in z.files}
        except Exception:
            pass
    uncond_p = od / "uncond.npz"
    if uncond_p.is_file():
        try:
            with np.load(uncond_p) as z:
                cfgs["_uncond"] = {k: np.asarray(z[k], dtype=np.float32) for k in z.files}
        except Exception:
            pass
    return cfgs


class UnicodeProcessor:
    """Кодировщик IPA/текста по ``vocab.json``.

    Поддерживает все реальные форматы словарей BlueTTS / BlueV3 / Supertonic:
      1) ``{"pad_id": 0, "char_to_id": {...}, "lang_tag": {...}}`` (BlueV3-onnx);
      2) обёрнутый dict ``{"vocab": {"a": 1, ...}, ...}``;
      3) плоский dict ``{"a": 1, ...}`` или codepoint-словарь ``{"97": 14, ...}``;
      4) список codepoint-индексов ``[-1, 0, ...]`` (формат unicode_indexer).
    """

    def __init__(self, vocab_path: str | Path) -> None:
        raw = json.loads(Path(vocab_path).read_text(encoding="utf-8"))
        self._indexer: list[int] | None = None
        self._codepoint_map: dict[int, int] | None = None
        self._char_map: dict[str, int] | None = None
        self.pad_id: int = 0
        self.lang2id: dict[str, int] = {}
        self.lang_tag: dict | None = None
        self.release: bool = False

        source = raw
        if isinstance(raw, dict):
            self.pad_id = max(0, _as_int(raw.get("pad_id"), 0))
            lt = raw.get("lang_tag")
            if isinstance(lt, dict):
                self.lang_tag = lt
            elif isinstance(lt, (list, tuple)) and len(lt) >= 3:
                self.lang_tag = {"open": str(lt[0]), "close": str(lt[1]), "slash": str(lt[2])}
            if isinstance(raw.get("lang2id"), dict):
                for lk, lv in raw["lang2id"].items():
                    iv = _as_int(lv, -1)
                    if iv >= 0:
                        self.lang2id[str(lk).lower()] = iv
            for key in ("char_to_id", "vocab", "char_map", "tokens", "symbols",
                        "indexer", "unicode_indexer"):
                sub = raw.get(key)
                if isinstance(sub, (dict, list)):
                    source = sub
                    break

        if isinstance(source, list):
            self._indexer = [_as_int(x, -1) for x in source]
        elif isinstance(source, dict):
            if source and all(isinstance(k, str) and k.isdigit() for k in source.keys()):
                self._codepoint_map = {
                    int(k): _as_int(v, self.pad_id) for k, v in source.items()
                }
            else:
                cmap: dict[str, int] = {}
                for k, v in source.items():
                    iv = _as_int(v, -999999)
                    if iv != -999999:
                        cmap[str(k)] = iv
                if not cmap:
                    raise ValueError("Словарь vocab.json не содержит числовых токенов")
                self._char_map = cmap
        else:
            raise ValueError(f"Неподдерживаемый формат vocab.json: {type(raw).__name__}")

    def _normalize_ipa(self, text: str, lang: str, *, affricate_ligatures: bool = False,
                       release_mode: bool = False) -> str:
        text = _LANG_TAG_RE.sub(" ", str(text or ""))
        # NFD, а не NFKD: NFKD портит модификаторы вроде ʰ / ʲ
        text = unicodedata.normalize("NFD", text.strip())
        text = _EMOJI_RE.sub("", text)
        repl = _RELEASE_REPLACEMENTS if release_mode else _IPA_REPLACEMENTS
        for k, v in repl.items():
            text = text.replace(k, v)
        text = re.sub(r"[♥☆♡©]", "", text)
        for p in (",", ".", "!", "?", ";", ":", "'"):
            text = text.replace(f" {p}", p)
        for q in ('""', "''", "``"):
            while q in text:
                text = text.replace(q, q[0])
        if release_mode and lang == "he":
            text = text.replace("r", "ʁ").replace("g", "ɡ")
        if release_mode or affricate_ligatures:
            for pat, lig in _AFFRICATE_LIGATURES:
                text = pat.sub(lig, text)
            if lang == "he":
                text = text.replace("ʦ", "ts")
        text = re.sub(r"\s+", " ", text).strip()
        if text and not _TERMINAL_RE.search(text):
            text += "."
        return text

    def _lookup_char(self, ch: str) -> int:
        if self._char_map is not None:
            if ch in self._char_map:
                return self._char_map[ch]
            nfd = unicodedata.normalize("NFD", ch)
            if nfd in self._char_map:
                return self._char_map[nfd]
            for fallback in ("<unk>", "<pad>"):
                if fallback in self._char_map:
                    return self._char_map[fallback]
            return self.pad_id
        if self._codepoint_map is not None:
            return self._codepoint_map.get(ord(ch), self.pad_id)
        return self.pad_id

    def __call__(self, texts: list[str], langs: list[str] | None = None,
                 affricate_ligatures: bool = False, lang_tags: bool = False,
                 **kwargs) -> tuple[np.ndarray, np.ndarray]:
        lang_list = list(langs) if langs else ["en"] * len(texts)
        encoded: list[list[int]] = []
        use_release_tags = bool(self.release and self.lang_tag and self._char_map is not None)

        for t, lg in zip(texts, lang_list):
            if self._indexer is not None:
                norm = unicodedata.normalize("NFKD", str(t or ""))
                n = len(self._indexer)
                ids = [self._indexer[ord(ch)] if 0 <= ord(ch) < n and self._indexer[ord(ch)] >= 0 else self.pad_id
                       for ch in norm]
            elif use_release_tags:
                clean = self._normalize_ipa(str(t or ""), lg, affricate_ligatures=True, release_mode=True)
                code = re.sub(r"[^a-z]", "", str(lg or "en").lower().split("-")[0]) or "en"
                o = str(self.lang_tag.get("open", "<"))
                c = str(self.lang_tag.get("close", ">"))
                s = str(self.lang_tag.get("slash", "/"))
                head = [self._lookup_char(ch) for ch in (o + code + c)]
                body = [self._lookup_char(ch) for ch in clean]
                tail = [self._lookup_char(ch) for ch in (o + s + code + c)]
                ids = head + body + tail
            else:
                clean = self._normalize_ipa(str(t or ""), lg, affricate_ligatures=affricate_ligatures, release_mode=False)
                if lang_tags:
                    code = re.sub(r"[^a-z]", "", str(lg or "en").lower().split("-")[0]) or "en"
                    clean = f"<{code}>{clean}</{code}>"
                ids = [self._lookup_char(ch) for ch in clean]

            if not ids:
                ids = [self.pad_id]
            encoded.append(ids)

        bsz = len(encoded)
        max_len = max(len(x) for x in encoded)
        text_ids = np.full((bsz, max_len), self.pad_id, dtype=np.int64)
        text_mask = np.zeros((bsz, 1, max_len), dtype=np.float32)
        for i, seq in enumerate(encoded):
            ln = len(seq)
            text_ids[i, :ln] = np.asarray(seq, dtype=np.int64)
            text_mask[i, 0, :ln] = 1.0
        return text_ids, text_mask


def _extract_style_array(entry) -> np.ndarray:
    if isinstance(entry, dict):
        arr = np.asarray(entry["data"], dtype=np.float32)
        dims = entry.get("dims")
        if isinstance(dims, list) and dims:
            shape = tuple(_as_int(d, 1) for d in dims)
            if int(np.prod(shape)) == int(arr.size):
                arr = arr.reshape(shape)
        return arr
    return np.asarray(entry, dtype=np.float32)


def load_voice_style(voice_style_paths: list[str]) -> Style:
    bsz = len(voice_style_paths)
    first = json.loads(Path(voice_style_paths[0]).read_text(encoding="utf-8"))
    t0 = _extract_style_array(first["style_ttl"])
    d0 = _extract_style_array(first["style_dp"])
    t_tail = t0.shape[1:] if t0.ndim >= 2 else t0.shape
    d_tail = d0.shape[1:] if d0.ndim >= 2 else d0.shape
    ttl_arr = np.zeros((bsz, *t_tail), dtype=np.float32)
    dp_arr = np.zeros((bsz, *d_tail), dtype=np.float32)
    tags = set()
    speed_scales = []
    for i, p in enumerate(voice_style_paths):
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        tags.add(data.get("model"))
        speed_scales.append(_parse_speed_scale(data.get("speed_scale")))
        t = _extract_style_array(data["style_ttl"])
        d = _extract_style_array(data["style_dp"])
        ttl_arr[i] = t[0] if t.ndim == ttl_arr.ndim and t.shape[0] == 1 else t
        dp_arr[i] = d[0] if d.ndim == dp_arr.ndim and d.shape[0] == 1 else d
    model_tag = tags.pop() if len(tags) == 1 else None
    return Style(
        ttl=ttl_arr,
        dp=dp_arr,
        model=model_tag,
        speed_scale=speed_scales if any(speed_scales) else None,
    )


def _length_to_mask(lengths: np.ndarray, max_len: int | None = None) -> np.ndarray:
    m = int(max_len if max_len is not None else np.max(lengths))
    m = max(1, m)
    ids = np.arange(0, m, dtype=lengths.dtype)[None, :]
    mask = (ids < lengths[:, None]).astype(np.float32)
    return mask[:, None, :]


def _cast_dtype(arr: np.ndarray, ort_type: str) -> np.ndarray:
    if "int64" in ort_type and arr.dtype != np.int64:
        return arr.astype(np.int64)
    if "int32" in ort_type and arr.dtype != np.int32:
        return arr.astype(np.int32)
    if "bool" in ort_type and arr.dtype != np.bool_:
        return arr.astype(bool)
    if "float16" in ort_type and arr.dtype != np.float16:
        return arr.astype(np.float16)
    if "float" in ort_type and arr.dtype != np.float32:
        return arr.astype(np.float32)
    return arr


def _zeros_for_input(inp, bsz: int) -> np.ndarray:
    shape = []
    for i, dim in enumerate(getattr(inp, "shape", ()) or ()):
        if isinstance(dim, int) and dim > 0:
            shape.append(dim)
        else:
            shape.append(bsz if i == 0 else 1)
    ot = str(getattr(inp, "type", "tensor(float)"))
    if "int64" in ot:
        dt = np.int64
    elif "int32" in ot:
        dt = np.int32
    elif "bool" in ot:
        dt = bool
    else:
        dt = np.float32
    return np.zeros(tuple(shape), dtype=dt)


def _run_matching(sess, available: dict[str, np.ndarray], bsz: int = 1):
    feed: dict[str, np.ndarray] = {}
    for inp in sess.get_inputs():
        name = inp.name
        if name in available:
            arr = _cast_dtype(available[name], str(inp.type))
            ishape = getattr(inp, "shape", None)
            if ishape is not None:
                if len(ishape) == 0 and arr.ndim == 1 and arr.size == 1:
                    arr = arr.reshape(())
                elif len(ishape) == 1 and arr.ndim == 0:
                    arr = arr.reshape((1,))
            feed[name] = arr
        else:
            feed[name] = _zeros_for_input(inp, bsz)
    return sess.run(None, feed)


_SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


def _chunk_text(text: str, max_len: int = 200) -> list[str]:
    """Разбить текст на предложения и короткие интонационные фрагменты (<= max_len),
    чтобы внимание flow-matching не заикалось на длинных абзацах и границах точек.
    """
    out: list[str] = []
    for para in re.split(r"\n+", str(text or "").strip()):
        para = para.strip()
        if not para:
            continue
        cur = ""
        for sent in _SENT_SPLIT_RE.split(para):
            sent = sent.strip()
            if not sent:
                continue
            pieces = [sent] if len(sent) <= max_len else _split_long_sentence(sent, max_len)
            for p in pieces:
                if not cur:
                    cur = p
                elif len(cur) + 1 + len(p) <= max_len:
                    cur = f"{cur} {p}"
                else:
                    out.append(cur)
                    cur = p
        if cur:
            out.append(cur)
    return out or [str(text or "").strip()]


def _split_long_sentence(s: str, max_len: int) -> list[str]:
    pieces: list[str] = []
    rest = s.strip()
    while len(rest) > max_len:
        cut = -1
        lo = max_len // 4
        for sep in (",", ";", ":"):
            pos = rest.rfind(sep, lo, max_len)
            if pos > cut:
                cut = pos + 1
        if cut <= 0:
            pos = rest.rfind(" ", lo, max_len)
            cut = pos if pos > 0 else max_len
        part = rest[:cut].strip()
        if part:
            pieces.append(part)
        rest = rest[cut:].strip()
    if rest:
        pieces.append(rest)
    return pieces


def _apply_edge_fade(wav: np.ndarray, sr: int, ms: float = 2.0) -> np.ndarray:
    n = min(int(sr * ms / 1000.0), wav.size // 4)
    if n <= 1:
        return wav
    w = wav.copy()
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    w[:n] *= ramp
    w[-n:] *= ramp[::-1]
    return w


def _broadcast_uncond(arr: np.ndarray | None, bsz: int) -> np.ndarray | None:
    if arr is None:
        return None
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim >= 2 and a.shape[0] != bsz:
        return np.broadcast_to(a[:1], (bsz, *a.shape[1:])).astype(np.float32)
    return a


class TextToSpeech:
    """Чистая ORT+NumPy реализация конвейера Blue TTS v3 / Supertonic."""

    def __init__(self, cfgs: dict, text_processor: UnicodeProcessor,
                 dp_ort, text_enc_ort, vector_est_ort, vocoder_ort,
                 g2p=None) -> None:
        self.cfgs = cfgs if isinstance(cfgs, dict) else {}
        self.release = self.cfgs.get("blue_release") if isinstance(self.cfgs.get("blue_release"), dict) else None
        self.text_processor = text_processor
        self.dp_ort = dp_ort
        self.text_enc_ort = text_enc_ort
        self.vector_est_ort = vector_est_ort
        self.vocoder_ort = vocoder_ort
        self.g2p = g2p

        ae = self.cfgs.get("ae")
        if not isinstance(ae, dict):
            ae = {}
        ttl = self.cfgs.get("ttl")
        if not isinstance(ttl, dict):
            ttl = {}
        self.sample_rate = _as_int(ae.get("sample_rate"), 44100)
        self.base_chunk_size = _as_int(ae.get("base_chunk_size"), 512)
        self.chunk_compress_factor = _as_int(
            ttl.get("chunk_compress_factor", ae.get("chunk_compress_factor")), 6)
        self.ldim = _as_int(
            ttl.get("latent_dim", ae.get("latent_dim", ae.get("ldim"))), 24)
        self.affricate_ligatures = bool(self.cfgs.get("affricate_ligatures", False))
        self.lang_tags = bool(self.cfgs.get("lang_tags", False))

        if self.release:
            inf = self.release.get("inference")
            if isinstance(inf, dict) and inf.get("lang_tags"):
                if getattr(self.text_processor, "lang_tag", None) is None:
                    cmap = getattr(self.text_processor, "_char_map", None) or {}
                    if all(ch in cmap for ch in ("<", ">", "/")):
                        self.text_processor.lang_tag = {"open": "<", "close": ">", "slash": "/"}
                if getattr(self.text_processor, "lang_tag", None) is not None:
                    self.text_processor.release = True

        self._vf_inputs = {i.name for i in self.vector_est_ort.get_inputs()}
        voc_inputs = self.vocoder_ort.get_inputs()
        voc_shape = voc_inputs[0].shape if voc_inputs else ()
        self._vocoder_in_channels = (
            voc_shape[1] if len(voc_shape) > 1 and isinstance(voc_shape[1], int) else None
        )

        # stats.npz: mean, std, normalizer_scale (для голых vocoder без VocoderWithStats)
        stats = self.cfgs.get("_stats") if isinstance(self.cfgs.get("_stats"), dict) else {}
        if "mean" in stats and "std" in stats:
            self._latent_mean: np.ndarray | None = np.asarray(stats["mean"], dtype=np.float32).reshape(1, -1, 1)
            self._latent_std: np.ndarray | None = np.asarray(stats["std"], dtype=np.float32).reshape(1, -1, 1)
            ns = stats.get("normalizer_scale")
            self._normalizer_scale = float(np.asarray(ns).reshape(-1)[0]) if ns is not None else 1.0
            if not self._normalizer_scale:
                self._normalizer_scale = 1.0
        else:
            self._latent_mean = None
            self._latent_std = None
            self._normalizer_scale = 1.0

        # uncond.npz: u_text, u_ref (или fallback text_emb, style_ttl)
        uncond = self.cfgs.get("_uncond") if isinstance(self.cfgs.get("_uncond"), dict) else {}
        self._u_text = uncond.get("u_text") if "u_text" in uncond else uncond.get("text_emb")
        self._u_ref = uncond.get("u_ref") if "u_ref" in uncond else uncond.get("style_ttl")

    def _prepare_vocoder_latent(self, xt: np.ndarray) -> np.ndarray:
        if self._vocoder_in_channels != self.ldim:
            return xt
        if self._latent_mean is None or self._latent_std is None:
            raise RuntimeError(
                f"Vocoder ожидает {self.ldim} каналов, но stats.npz с mean/std не найден"
            )
        z = xt / self._normalizer_scale
        if self._latent_std.shape[1] == z.shape[1] and self._latent_mean.shape[1] == z.shape[1]:
            z = z * self._latent_std + self._latent_mean
            bsz, _, t = z.shape
            z = z.reshape(bsz, self.ldim, self.chunk_compress_factor, t)
            return z.transpose(0, 1, 3, 2).reshape(bsz, self.ldim, t * self.chunk_compress_factor)
        bsz, _, t = z.shape
        z = z.reshape(bsz, self.ldim, self.chunk_compress_factor, t)
        z = z.transpose(0, 1, 3, 2).reshape(bsz, self.ldim, t * self.chunk_compress_factor)
        if self._latent_std.shape[1] == self.ldim and self._latent_mean.shape[1] == self.ldim:
            z = z * self._latent_std + self._latent_mean
        return z

    def _sample_noisy_latent(self, dur: np.ndarray, seed: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        bsz = len(dur)
        frame_len = max(1, self.base_chunk_size * self.chunk_compress_factor)
        wav_lengths = (dur * self.sample_rate).astype(np.int64)
        latent_len = max(1, (int(float(np.max(dur)) * self.sample_rate) + frame_len - 1) // frame_len)
        latent_dim = max(1, self.ldim * self.chunk_compress_factor)
        # Фиксированный seed устраняет случайные скачки интонации/тембра между фразами
        rng = np.random.default_rng(int(seed) if seed is not None else 20260404)
        noisy = rng.normal(0.0, 1.0, (bsz, latent_dim, latent_len)).astype(np.float32)
        latent_lengths = np.maximum(1, (wav_lengths + frame_len - 1) // frame_len)
        latent_mask = _length_to_mask(latent_lengths, max_len=latent_len)
        noisy = noisy * latent_mask
        return noisy, latent_mask

    def _infer_one(self, text: str, style: Style, lang: str = "en",
                   total_step: int = 8, speed: float = 1.0,
                   cfg_scale: float = 4.0, seed: int | None = None) -> tuple[np.ndarray, int]:
        text_ids, text_mask = self.text_processor(
            [text], [lang],
            affricate_ligatures=self.affricate_ligatures,
            lang_tags=self.lang_tags,
        )
        bsz = text_ids.shape[0]
        lid = 0
        if hasattr(self.text_processor, "lang2id"):
            lid = int(self.text_processor.lang2id.get(str(lang or "en").lower(), 0))
        lang_arr = np.full((bsz,), lid, dtype=np.int64)
        speed_val = max(0.3, float(speed or 1.0))
        speed_arr = np.full((bsz,), speed_val, dtype=np.float32)

        dp_in = {
            "text_ids": text_ids,
            "input_ids": text_ids,
            "style_dp": style.dp,
            "style": style.dp,
            "text_mask": text_mask,
            "mask": text_mask,
            "lang_id": lang_arr,
            "lang_ids": lang_arr,
            "lang": lang_arr,
            "speed": speed_arr,
        }
        dur_out = _run_matching(self.dp_ort, dp_in, bsz=bsz)[0]
        div = _speed_divisor(speed_val, getattr(style, "speed_scale", None), [lang] * bsz)
        dur = np.asarray(dur_out, dtype=np.float32).reshape(bsz) / div
        dur = np.maximum(dur, 0.15)

        enc_in = {
            "text_ids": text_ids,
            "input_ids": text_ids,
            "style_ttl": style.ttl,
            "style": style.ttl,
            "text_mask": text_mask,
            "mask": text_mask,
            "lang_id": lang_arr,
            "lang_ids": lang_arr,
            "lang": lang_arr,
        }
        text_emb = _run_matching(self.text_enc_ort, enc_in, bsz=bsz)[0]

        xt, latent_mask = self._sample_noisy_latent(dur, seed=seed)
        total_step_arr = np.full((bsz,), float(total_step), dtype=np.float32)

        has_cfg_input = "cfg_scale" in self._vf_inputs
        u_text_b = _broadcast_uncond(self._u_text, bsz)
        u_ref_b = _broadcast_uncond(self._u_ref, bsz)
        use_cfg = (
            not has_cfg_input
            and float(cfg_scale or 1.0) != 1.0
            and u_text_b is not None
            and u_ref_b is not None
        )
        # ВАЖНО: маска для uncond — единица длиной 1, а НЕ нули (нули дают NaN в softmax!)
        u_text_mask = np.ones((bsz, 1, 1), dtype=np.float32) if use_cfg else None

        steps = max(1, int(total_step))
        cfg_arr = np.array([float(cfg_scale)], dtype=np.float32)
        for step in range(steps):
            cur_arr = np.full((bsz,), float(step), dtype=np.float32)
            cond_in = {
                "noisy_latent": xt,
                "latent": xt,
                "x": xt,
                "text_emb": text_emb,
                "cond": text_emb,
                "style_ttl": style.ttl,
                "style": style.ttl,
                "latent_mask": latent_mask,
                "text_mask": text_mask,
                "current_step": cur_arr,
                "step": cur_arr,
                "total_step": total_step_arr,
                "total_steps": total_step_arr,
                "steps": total_step_arr,
                "cfg_scale": cfg_arr,
            }
            out_cond = np.asarray(
                _run_matching(self.vector_est_ort, cond_in, bsz=bsz)[0], dtype=np.float32
            )
            if use_cfg:
                uncond_in = {
                    "noisy_latent": xt,
                    "latent": xt,
                    "x": xt,
                    "text_emb": u_text_b,
                    "cond": u_text_b,
                    "style_ttl": u_ref_b,
                    "style": u_ref_b,
                    "latent_mask": latent_mask,
                    "text_mask": u_text_mask,
                    "current_step": cur_arr,
                    "step": cur_arr,
                    "total_step": total_step_arr,
                    "total_steps": total_step_arr,
                    "steps": total_step_arr,
                }
                out_uncond = np.asarray(
                    _run_matching(self.vector_est_ort, uncond_in, bsz=bsz)[0], dtype=np.float32
                )
                xt = out_uncond + float(cfg_scale) * (out_cond - out_uncond)
            else:
                xt = out_cond

        voc_lat = self._prepare_vocoder_latent(xt)
        voc_in = {
            "latent": voc_lat,
            "noisy_latent": voc_lat,
            "mel": voc_lat,
            "x": voc_lat,
        }
        wav = np.asarray(
            _run_matching(self.vocoder_ort, voc_in, bsz=bsz)[0], dtype=np.float32
        )
        frame_len = self.base_chunk_size * self.chunk_compress_factor
        inf_cfg = (self.release or {}).get("inference", {}) if isinstance(self.release, dict) else {}
        trim = bool(inf_cfg.get("trim_edges", True)) if isinstance(inf_cfg, dict) else True
        if trim and wav.shape[-1] > 2 * frame_len:
            wav = wav[..., frame_len:-frame_len]
        if wav.ndim == 3 and wav.shape[1] == 1:
            wav = wav[:, 0, :]
        wav = wav.reshape(-1)
        if not np.isfinite(wav).all():
            wav = np.nan_to_num(wav, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
        return wav, self.sample_rate

    def __call__(self, text: str, lang: str = "en", style: Style | None = None,
                 total_step: int = 8, speed: float = 1.0, cfg_scale: float = 4.0,
                 silence_duration: float = 0.12, text_is_phonemes: bool = True,
                 seed: int | None = None, **kwargs) -> tuple[np.ndarray, int]:
        if style is None:
            raise ValueError("style обязателен для синтеза Blue TTS")
        parts = _chunk_text(str(text or ""), max_len=360)
        chunks: list[np.ndarray] = []
        sil = np.zeros(
            max(0, int(float(silence_duration or 0.0) * self.sample_rate)), dtype=np.float32
        )
        sr = self.sample_rate
        for idx, part in enumerate(parts):
            wav, sr = self._infer_one(
                part, style=style, lang=lang, total_step=total_step,
                speed=speed, cfg_scale=cfg_scale, seed=seed,
            )
            wav = _apply_edge_fade(wav, int(sr), ms=4.0)
            chunks.append(wav)
            if idx < len(parts) - 1 and sil.size:
                chunks.append(sil)
        out = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
        return out.astype(np.float32), int(sr)
