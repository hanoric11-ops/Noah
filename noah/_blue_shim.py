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
        cfgs = json.loads(tts_json.read_text(encoding="utf-8"))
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
    """Кодировщик IPA/текста по ``vocab.json`` (поддерживает list и dict)."""

    def __init__(self, vocab_path: str | Path) -> None:
        raw = json.loads(Path(vocab_path).read_text(encoding="utf-8"))
        self._indexer: list[int] | None = None
        self._char_map: dict[str, int] | None = None
        if isinstance(raw, list):
            self._indexer = [int(x) for x in raw]
        elif isinstance(raw, dict):
            self._char_map = {str(k): int(v) for k, v in raw.items()}
        else:
            raise ValueError(f"Неподдерживаемый формат vocab.json: {type(raw).__name__}")

    def __call__(self, texts: list[str], langs: list[str] | None = None,
                 **kwargs) -> tuple[np.ndarray, np.ndarray]:
        normed = [unicodedata.normalize("NFKD", str(t or "")) for t in texts]
        encoded: list[list[int]] = []
        for t in normed:
            ids: list[int] = []
            if self._indexer is not None:
                n = len(self._indexer)
                for ch in t:
                    cp = ord(ch)
                    val = self._indexer[cp] if 0 <= cp < n else -1
                    ids.append(val if val >= 0 else 0)
            else:
                assert self._char_map is not None
                for ch in t:
                    if ch in self._char_map:
                        ids.append(self._char_map[ch])
                    elif " " in self._char_map:
                        ids.append(self._char_map[" "])
                    else:
                        ids.append(0)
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


def load_voice_style(voice_style_paths: list[str]) -> Style:
    bsz = len(voice_style_paths)
    first = json.loads(Path(voice_style_paths[0]).read_text(encoding="utf-8"))
    ttl_dims = tuple(int(d) for d in first["style_ttl"]["dims"])
    dp_dims = tuple(int(d) for d in first["style_dp"]["dims"])
    ttl_arr = np.zeros((bsz, *ttl_dims[1:]), dtype=np.float32)
    dp_arr = np.zeros((bsz, *dp_dims[1:]), dtype=np.float32)
    for i, p in enumerate(voice_style_paths):
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        t = np.asarray(data["style_ttl"]["data"], dtype=np.float32).reshape(ttl_dims)
        d = np.asarray(data["style_dp"]["data"], dtype=np.float32).reshape(dp_dims)
        ttl_arr[i] = t[0] if t.shape[0] == 1 else t
        dp_arr[i] = d[0] if d.shape[0] == 1 else d
    return Style(ttl=ttl_arr, dp=dp_arr)


def _length_to_mask(lengths: np.ndarray, max_len: int | None = None) -> np.ndarray:
    m = int(max_len if max_len is not None else np.max(lengths))
    m = max(1, m)
    ids = np.arange(0, m, dtype=lengths.dtype)[None, :]
    mask = (ids < lengths[:, None]).astype(np.float32)
    return mask[:, None, :]


def _run_matching(sess, available: dict[str, np.ndarray]):
    feed: dict[str, np.ndarray] = {}
    for inp in sess.get_inputs():
        name = inp.name
        if name not in available:
            continue
        arr = available[name]
        # Согласование dtype (int64/int32/float32/float16) с графом ONNX
        if "int64" in inp.type and arr.dtype != np.int64:
            arr = arr.astype(np.int64)
        elif "int32" in inp.type and arr.dtype != np.int32:
            arr = arr.astype(np.int32)
        elif "float" in inp.type and arr.dtype != np.float32:
            arr = arr.astype(np.float32)
        feed[name] = arr
    return sess.run(None, feed)


class TextToSpeech:
    """Чистая ORT+NumPy реализация конвейера Blue TTS v3 / Supertonic."""

    def __init__(self, cfgs: dict, text_processor: UnicodeProcessor,
                 dp_ort, text_enc_ort, vector_est_ort, vocoder_ort,
                 g2p=None) -> None:
        self.cfgs = cfgs or {}
        self.text_processor = text_processor
        self.dp_ort = dp_ort
        self.text_enc_ort = text_enc_ort
        self.vector_est_ort = vector_est_ort
        self.vocoder_ort = vocoder_ort
        self.g2p = g2p

        ae = self.cfgs.get("ae", {}) or {}
        ttl = self.cfgs.get("ttl", {}) or {}
        self.sample_rate = int(ae.get("sample_rate", 44100))
        self.base_chunk_size = int(ae.get("base_chunk_size", 512))
        self.chunk_compress_factor = int(
            ttl.get("chunk_compress_factor", ae.get("chunk_compress_factor", 6)))
        self.ldim = int(ae.get("ldim", 24))

    def _sample_noisy_latent(self, dur: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        bsz = len(dur)
        wav_len_max = float(np.max(dur)) * self.sample_rate
        wav_lengths = (dur * self.sample_rate).astype(np.int64)
        chunk_size = self.base_chunk_size * self.chunk_compress_factor
        latent_len = max(1, int((wav_len_max + chunk_size - 1) // chunk_size))
        latent_dim = self.ldim * self.chunk_compress_factor
        noisy = np.random.normal(0.0, 1.0, (bsz, latent_dim, latent_len)).astype(np.float32)
        latent_lengths = np.maximum(1, (wav_lengths + chunk_size - 1) // chunk_size)
        latent_mask = _length_to_mask(latent_lengths, max_len=latent_len)
        noisy = noisy * latent_mask
        return noisy, latent_mask

    def _infer_one(self, text: str, style: Style, total_step: int = 8,
                   speed: float = 1.0, cfg_scale: float = 4.0) -> tuple[np.ndarray, int]:
        text_ids, text_mask = self.text_processor([text])
        bsz = text_ids.shape[0]
        dp_in = {
            "text_ids": text_ids,
            "style_dp": style.dp,
            "text_mask": text_mask,
        }
        dur_out = _run_matching(self.dp_ort, dp_in)[0]
        dur = np.asarray(dur_out, dtype=np.float32).reshape(bsz) / max(0.3, float(speed))
        dur = np.maximum(dur, 0.15)

        enc_in = {
            "text_ids": text_ids,
            "style_ttl": style.ttl,
            "text_mask": text_mask,
        }
        text_emb = _run_matching(self.text_enc_ort, enc_in)[0]

        xt, latent_mask = self._sample_noisy_latent(dur)
        total_step_arr = np.full((bsz,), float(total_step), dtype=np.float32)

        uncond_cfg = self.cfgs.get("_uncond") or {}
        uncond_ttl = uncond_cfg.get("style_ttl")
        if uncond_ttl is None:
            uncond_ttl = np.zeros_like(style.ttl, dtype=np.float32)
        elif uncond_ttl.shape != style.ttl.shape:
            uncond_ttl = np.broadcast_to(uncond_ttl, style.ttl.shape).astype(np.float32)
        uncond_text = uncond_cfg.get("text_emb")
        if uncond_text is None:
            uncond_text = np.zeros_like(text_emb, dtype=np.float32)
        elif uncond_text.shape != text_emb.shape:
            uncond_text = np.zeros_like(text_emb, dtype=np.float32)
        uncond_mask = np.zeros_like(text_mask, dtype=np.float32)

        use_cfg = float(cfg_scale or 1.0) > 1.01
        steps = max(1, int(total_step))
        for step in range(steps):
            cur_arr = np.full((bsz,), float(step), dtype=np.float32)
            cond_in = {
                "noisy_latent": xt,
                "latent": xt,
                "text_emb": text_emb,
                "style_ttl": style.ttl,
                "latent_mask": latent_mask,
                "text_mask": text_mask,
                "current_step": cur_arr,
                "total_step": total_step_arr,
            }
            out_cond = np.asarray(_run_matching(self.vector_est_ort, cond_in)[0], dtype=np.float32)
            if use_cfg:
                uncond_in = {
                    "noisy_latent": xt,
                    "latent": xt,
                    "text_emb": uncond_text,
                    "style_ttl": uncond_ttl,
                    "latent_mask": latent_mask,
                    "text_mask": uncond_mask,
                    "current_step": cur_arr,
                    "total_step": total_step_arr,
                }
                out_uncond = np.asarray(
                    _run_matching(self.vector_est_ort, uncond_in)[0], dtype=np.float32
                )
                xt = out_uncond + float(cfg_scale) * (out_cond - out_uncond)
            else:
                xt = out_cond
            xt = xt * latent_mask

        voc_in = {
            "latent": xt,
            "noisy_latent": xt,
            "mel": xt,
        }
        wav = np.asarray(_run_matching(self.vocoder_ort, voc_in)[0], dtype=np.float32).reshape(-1)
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
        # Разбиваем слишком длинный текст мягко и соединяем с паузой
        parts = [p.strip() for p in str(text or "").split("\n") if p.strip()] or [str(text or "")]
        chunks: list[np.ndarray] = []
        sil = np.zeros(max(0, int(float(silence_duration or 0.0) * self.sample_rate)), dtype=np.float32)
        sr = self.sample_rate
        for idx, part in enumerate(parts):
            wav, sr = self._infer_one(
                part, style=style, total_step=total_step, speed=speed, cfg_scale=cfg_scale
            )
            chunks.append(wav)
            if idx < len(parts) - 1 and sil.size:
                chunks.append(sil)
        out = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
        return out.astype(np.float32), int(sr)
