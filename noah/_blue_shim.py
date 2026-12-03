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
import math
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Style:
    ttl: np.ndarray
    dp: np.ndarray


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


def load_onnx(path: str, opts=None, providers: list[str] | None = None):
    import onnxruntime as ort

    return ort.InferenceSession(
        str(path),
        sess_options=opts,
        providers=providers or ["CPUExecutionProvider"],
    )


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

    Поддерживает три реальных формата словарей BlueV3 / Supertonic:
      1) обёрнутый dict ``{"vocab": {"a": 1, ...}, ...}`` (формат BlueV3-onnx);
      2) плоский dict ``{"a": 1, ...}`` или ``{"indexer": [...]}``;
      3) список codepoint-индексов ``[-1, 0, ...]`` (формат unicode_indexer).
    """

    def __init__(self, vocab_path: str | Path) -> None:
        raw = json.loads(Path(vocab_path).read_text(encoding="utf-8"))
        self._indexer: list[int] | None = None
        self._char_map: dict[str, int] | None = None
        self.lang2id: dict[str, int] = {}

        source = raw
        if isinstance(raw, dict):
            if isinstance(raw.get("lang2id"), dict):
                for lk, lv in raw["lang2id"].items():
                    iv = _as_int(lv, -1)
                    if iv >= 0:
                        self.lang2id[str(lk).lower()] = iv
            # В BlueV3 vocab.json словарь символов лежит под ключом "vocab"
            for key in ("vocab", "char_map", "tokens", "symbols", "indexer", "unicode_indexer"):
                sub = raw.get(key)
                if isinstance(sub, (dict, list)):
                    source = sub
                    break

        if isinstance(source, list):
            self._indexer = [_as_int(x, -1) for x in source]
        elif isinstance(source, dict):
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

    def _lookup_char(self, ch: str) -> int:
        assert self._char_map is not None
        if ch in self._char_map:
            return self._char_map[ch]
        nfkd = unicodedata.normalize("NFKD", ch)
        if nfkd in self._char_map:
            return self._char_map[nfkd]
        for sub_ch in nfkd:
            if sub_ch in self._char_map:
                return self._char_map[sub_ch]
        for fallback in ("<unk>", "<pad>", " "):
            if fallback in self._char_map:
                return self._char_map[fallback]
        return 0

    def __call__(self, texts: list[str], langs: list[str] | None = None,
                 **kwargs) -> tuple[np.ndarray, np.ndarray]:
        encoded: list[list[int]] = []
        for t in texts:
            s = str(t or "")
            ids: list[int] = []
            if self._indexer is not None:
                n = len(self._indexer)
                for ch in unicodedata.normalize("NFKD", s):
                    cp = ord(ch)
                    val = self._indexer[cp] if 0 <= cp < n else -1
                    ids.append(val if val >= 0 else 0)
            else:
                for ch in s:
                    ids.append(self._lookup_char(ch))
            if not ids:
                ids = [0]
            encoded.append(ids)

        bsz = len(encoded)
        max_len = max(len(x) for x in encoded)
        text_ids = np.zeros((bsz, max_len), dtype=np.int64)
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
    for i, p in enumerate(voice_style_paths):
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        t = _extract_style_array(data["style_ttl"])
        d = _extract_style_array(data["style_dp"])
        ttl_arr[i] = t[0] if t.ndim == ttl_arr.ndim and t.shape[0] == 1 else t
        dp_arr[i] = d[0] if d.ndim == dp_arr.ndim and d.shape[0] == 1 else d
    return Style(ttl=ttl_arr, dp=dp_arr)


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
            feed[name] = _cast_dtype(available[name], str(inp.type))
        else:
            # Резервный безопасный тензор, если граф ожидает редкий опциональный вход
            feed[name] = _zeros_for_input(inp, bsz)
    return sess.run(None, feed)


def _fit_uncond(arr: np.ndarray | None, target_shape: tuple[int, ...]) -> np.ndarray:
    if arr is None:
        return np.zeros(target_shape, dtype=np.float32)
    a = np.asarray(arr, dtype=np.float32)
    if a.shape == target_shape:
        return a
    if a.ndim == len(target_shape):
        try:
            # Если совпадает всё кроме батча
            if a.shape[1:] == target_shape[1:]:
                return np.broadcast_to(a[:1], target_shape).astype(np.float32)
            # Если совпадает всё кроме длины по последней оси (text_emb)
            if a.shape[:-1] == target_shape[:-1] and a.shape[-1] > 0:
                reps = (target_shape[-1] + a.shape[-1] - 1) // a.shape[-1]
                tiled = np.tile(a, (1,) * (a.ndim - 1) + (reps,))
                slices = tuple(slice(0, s) for s in target_shape)
                return tiled[slices].astype(np.float32)
        except Exception:
            pass
    return np.zeros(target_shape, dtype=np.float32)


class TextToSpeech:
    """Чистая ORT+NumPy реализация конвейера Blue TTS v3 / Supertonic."""

    def __init__(self, cfgs: dict, text_processor: UnicodeProcessor,
                 dp_ort, text_enc_ort, vector_est_ort, vocoder_ort,
                 g2p=None) -> None:
        self.cfgs = cfgs if isinstance(cfgs, dict) else {}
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
        self.ldim = _as_int(ae.get("ldim"), 24)

    def _sample_noisy_latent(self, dur: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        bsz = len(dur)
        wav_len_max = float(np.max(dur)) * self.sample_rate
        wav_lengths = (dur * self.sample_rate).astype(np.int64)
        chunk_size = max(1, self.base_chunk_size * self.chunk_compress_factor)
        latent_len = max(1, int((wav_len_max + chunk_size - 1) // chunk_size))
        latent_dim = max(1, self.ldim * self.chunk_compress_factor)
        noisy = np.random.normal(0.0, 1.0, (bsz, latent_dim, latent_len)).astype(np.float32)
        latent_lengths = np.maximum(1, (wav_lengths + chunk_size - 1) // chunk_size)
        latent_mask = _length_to_mask(latent_lengths, max_len=latent_len)
        noisy = noisy * latent_mask
        return noisy, latent_mask

    def _infer_one(self, text: str, style: Style, lang: str = "en",
                   total_step: int = 8, speed: float = 1.0,
                   cfg_scale: float = 4.0) -> tuple[np.ndarray, int]:
        text_ids, text_mask = self.text_processor([text], [lang])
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
        dur = np.asarray(dur_out, dtype=np.float32).reshape(bsz) / speed_val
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

        xt, latent_mask = self._sample_noisy_latent(dur)
        total_step_arr = np.full((bsz,), float(total_step), dtype=np.float32)

        uncond_cfg = self.cfgs.get("_uncond") or {}
        uncond_ttl = _fit_uncond(uncond_cfg.get("style_ttl"), style.ttl.shape)
        uncond_text = _fit_uncond(uncond_cfg.get("text_emb"), text_emb.shape)
        uncond_mask = np.zeros_like(text_mask, dtype=np.float32)

        use_cfg = float(cfg_scale or 1.0) > 1.01
        steps = max(1, int(total_step))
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
            }
            out_cond = np.asarray(
                _run_matching(self.vector_est_ort, cond_in, bsz=bsz)[0], dtype=np.float32
            )
            if use_cfg:
                uncond_in = {
                    "noisy_latent": xt,
                    "latent": xt,
                    "x": xt,
                    "text_emb": uncond_text,
                    "cond": uncond_text,
                    "style_ttl": uncond_ttl,
                    "style": uncond_ttl,
                    "latent_mask": latent_mask,
                    "text_mask": uncond_mask,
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
            xt = xt * latent_mask

        voc_in = {
            "latent": xt,
            "noisy_latent": xt,
            "mel": xt,
            "x": xt,
        }
        wav = np.asarray(
            _run_matching(self.vocoder_ort, voc_in, bsz=bsz)[0], dtype=np.float32
        ).reshape(-1)
        target_len = int(math.ceil(float(dur[0]) * self.sample_rate))
        if target_len > 0 and wav.size > target_len:
            wav = wav[:target_len]
        return wav, self.sample_rate

    def __call__(self, text: str, lang: str = "en", style: Style | None = None,
                 total_step: int = 8, speed: float = 1.0, cfg_scale: float = 4.0,
                 silence_duration: float = 0.3, text_is_phonemes: bool = True,
                 **kwargs) -> tuple[np.ndarray, int]:
        if style is None:
            raise ValueError("style обязателен для синтеза Blue TTS")
        parts = [p.strip() for p in str(text or "").split("\n") if p.strip()] or [str(text or "")]
        chunks: list[np.ndarray] = []
        sil = np.zeros(
            max(0, int(float(silence_duration or 0.0) * self.sample_rate)), dtype=np.float32
        )
        sr = self.sample_rate
        for idx, part in enumerate(parts):
            wav, sr = self._infer_one(
                part, style=style, lang=lang, total_step=total_step,
                speed=speed, cfg_scale=cfg_scale,
            )
            chunks.append(wav)
            if idx < len(parts) - 1 and sil.size:
                chunks.append(sil)
        out = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
        return out.astype(np.float32), int(sr)
