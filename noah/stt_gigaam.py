"""Уши GigaAM-v3 (Sber) на ONNX Runtime — второй движок распознавания Ноя.

Зачем (v0.26.0): у faster-whisper-small на этом ПК короткая команда
разбирается 2.2–2.6 с — в живом диалоге это заметная пауза после того,
как хозяин договорил. GigaAM-v3 в int8 на том же процессоре тратит
0.07–0.16 с (замер 09.11: в 16–30 раз быстрее) и на длинных фразах
точнее (3 из 3 дословно против 1 из 3 у whisper-small).

Как это работает БЕЗ torch и БЕЗ pip:
  • веса — уже сконвертированный в ONNX int8 файл (v3_ctc.int8.onnx,
    225 МБ) лежит в speech/gigaam/ рядом с остальными моделями речи;
  • признаки считаем сами на numpy — ровно те, что ждёт сеть:
      16 кГц, окно 320 (20 мс), шаг 160 (10 мс), 64 мел-бина,
      mel_scale=htk, norm=None, hann periodic, |STFT|², log(clamp 1e-9);
  • декодируем CTC жадно по словарю v3_vocab.txt (0 — пробел, 33 — blank).

Честные ограничения:
  • GigaAM не понимает initial_prompt (это CTC, а не seq2seq): подсказку
    «Ной» она не получает и слышит имя как «но й» / «ноль». Будилка
    принимает эти варианты (см. wake._WAKE_ALIASES);
  • пунктуации и цифр прописью в v3_ctc нет (вариант v3_e2e_ctc их даёт,
    но имя путает чаще — оставлен как альтернатива файлом).

Лицензии: модель — MIT (Sber), ONNX-конверсия — MIT (istupakov),
onnxruntime — MIT, numpy — BSD. Всё считается локально.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

SR = 16000
N_FFT = 320          # 20 мс
WIN = 320
HOP = 160            # 10 мс
N_MELS = 64

_FB = None           # мел-фильтры считаются один раз на процесс
_WIN = None


def _hz2mel(f):
    import numpy as np
    return 2595.0 * np.log10(1.0 + f / 700.0)


def _mel2hz(m):
    return 700.0 * (10.0 ** (m / 2595.0) - 1.0)


def _mel_fb():
    """Матрица мел-фильтров как torchaudio.melscale_fbanks(norm=None, htk)."""
    global _FB
    if _FB is not None:
        return _FB
    import numpy as np
    n_freqs = N_FFT // 2 + 1
    all_f = np.linspace(0.0, SR / 2.0, n_freqs)
    lo = float(_hz2mel(np.array([0.0]))[0])
    hi = float(_hz2mel(np.array([SR / 2.0]))[0])
    f_pts = _mel2hz(np.linspace(lo, hi, N_MELS + 2))
    fb = np.zeros((N_MELS, n_freqs), dtype=np.float32)
    for i in range(N_MELS):
        left, center, right = f_pts[i], f_pts[i + 1], f_pts[i + 2]
        down = (all_f - left) / (center - left)
        up = (right - all_f) / (right - center)
        fb[i] = np.maximum(0.0, np.minimum(down, up))
    _FB = fb
    return fb


def _hann():
    global _WIN
    if _WIN is None:
        import numpy as np
        _WIN = np.hanning(WIN + 1)[:-1].astype(np.float32)   # periodic, как torch
    return _WIN


def log_mel(audio):
    """float32 16 кГц моно → (кадры, 64) лог-мел, как в обучении GigaAM."""
    import numpy as np
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    if x.size < WIN:
        x = np.pad(x, (0, WIN - x.size))
    n_frames = 1 + (x.size - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n_frames)[:, None]
    power = np.abs(np.fft.rfft(x[idx] * _hann(), n=N_FFT, axis=1)) ** 2
    mel = power @ _mel_fb().T
    return np.log(np.clip(mel, 1e-9, 1e9)).astype(np.float32)


class GigaAMError(RuntimeError):
    """Уши GigaAM не смогли (нет модели/библиотеки) — честная причина."""


class GigaAMEars:
    """GigaAM-v3 CTC int8 на ONNX Runtime.

    transcribe(audio16k) → {"text", "no_speech_prob", "avg_logprob", "seconds"}.
    Метрики считаются по кадрам: no_speech_prob — доля «пустых» (blank)
    кадров, avg_logprob — средний логарифм вероятности выбранного символа
    на речевых кадрах. Диапазоны те же, что у faster-whisper, поэтому
    будилка (wake.confident: nsp ≤ 0.55, alp ≥ -1.0) работает без правок.
    """

    MODEL_NAME = "v3_ctc.int8.onnx"
    VOCAB_NAME = "v3_vocab.txt"

    def __init__(self, model_dir: "str | Path", threads: int = 0, device: str = "auto") -> None:
        self._dir = Path(model_dir)
        self._threads = int(threads or 0)
        self._device = str(device or "auto").strip().lower()
        self._lock = threading.Lock()      # одна транскрипция за раз
        self._sess = None
        self._vocab: list[str] | None = None
        self._blank = 33
        self._failed: str | None = None
        self._ready = False
        self._load_s = 0.0
        self._provider = "CPUExecutionProvider"

    # ------------------------------------------------------------- статус
    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def failed(self) -> str | None:
        return self._failed

    def present(self) -> bool:
        """Файлы модели уже на диске? (без загрузки в память)"""
        return ((self._dir / self.MODEL_NAME).is_file()
                and (self._dir / self.VOCAB_NAME).is_file())

    # ------------------------------------------------------------- загрузка
    def _load_vocab(self) -> tuple[list[str], int]:
        """v3_vocab.txt: строки вида «▁ 0», «а 1», ..., «<blk> 33»."""
        items: dict[int, str] = {}
        for line in (self._dir / self.VOCAB_NAME).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            sym, idx = line.rsplit(" ", 1)
            items[int(idx)] = " " if sym == "▁" else sym
        vocab = [items[i] for i in range(max(items) + 1)]
        blank = vocab.index("<blk>") if "<blk>" in vocab else len(vocab) - 1
        return vocab, blank

    def _ensure(self) -> None:
        if self._failed:
            raise GigaAMError(self._failed)
        if self._sess is not None:
            return
        with self._lock:
            if self._sess is not None:
                return
            try:
                import onnxruntime as ort
            except Exception as e:                        # noqa: BLE001
                self._failed = (f"нет onnxruntime — он уже внутри сборки Ной: "
                                f"переустановите Ной. {e}")
                raise GigaAMError(self._failed) from e
            if not self.present():
                self._failed = (f"нет модели GigaAM в {self._dir} "
                                f"(нужны {self.MODEL_NAME} и {self.VOCAB_NAME})")
                raise GigaAMError(self._failed)
            t0 = time.time()
            def _make_so() -> "ort.SessionOptions":
                opt = ort.SessionOptions()
                # Не занимаем все ядра и отключаем idle spin-waiting ONNX Runtime
                opt.intra_op_num_threads = self._threads or min(4, max(2, (os.cpu_count() or 4) // 2))
                opt.inter_op_num_threads = 1
                try:
                    opt.log_severity_level = 3
                except Exception:
                    pass
                for _k in ("session.intra_op.allow_spinning", "session.inter_op.allow_spinning"):
                    try:
                        opt.add_session_config_entry(_k, "0")
                    except Exception:
                        pass
                return opt
            so = _make_so()
            try:
                from noah._blue_shim import select_ort_providers
                provs = select_ort_providers(self._device)
            except Exception:
                provs = ["CPUExecutionProvider"]
            if "DmlExecutionProvider" in provs:
                try:
                    so.enable_mem_pattern = False
                except Exception:
                    pass
            try:
                try:
                    self._sess = ort.InferenceSession(
                        str(self._dir / self.MODEL_NAME), sess_options=so,
                        providers=provs)
                except Exception:
                    if provs != ["CPUExecutionProvider"]:
                        so_cpu = _make_so()
                        self._sess = ort.InferenceSession(
                            str(self._dir / self.MODEL_NAME), sess_options=so_cpu,
                            providers=["CPUExecutionProvider"])
                    else:
                        raise
                try:
                    used = self._sess.get_providers()
                    if used:
                        self._provider = used[0]
                except Exception:
                    pass
                self._vocab, self._blank = self._load_vocab()
            except Exception as e:                        # noqa: BLE001
                self._failed = f"GigaAM не загрузилась: {e}"
                raise GigaAMError(self._failed) from e
            self._load_s = time.time() - t0
            self._ready = True

    def unload(self) -> None:
        with self._lock:
            self._sess = None
            self._ready = False

    # ----------------------------------------------------------- распознать
    def _decode(self, logp) -> str:
        out: list[str] = []
        prev = -1
        for i in logp.argmax(axis=-1):
            i = int(i)
            if i != prev and i != self._blank and i < len(self._vocab):
                out.append(self._vocab[i])
            prev = i
        text = "".join(out).replace("▁", " ")
        return " ".join(text.split())

    def transcribe(self, audio) -> dict:
        """audio — float32, 16 кГц, моно. Возвращает текст + уверенность."""
        import numpy as np
        self._ensure()
        x = np.asarray(audio, dtype=np.float32).reshape(-1)
        if x.size < int(SR * 0.1):                # короче 100 мс — не речь
            return {"text": "", "no_speech_prob": 1.0,
                    "avg_logprob": -9.0, "seconds": round(x.size / SR, 2)}
        feats = log_mel(x)
        with self._lock:
            t0 = time.time()
            out = self._sess.run(None, {
                "features": np.ascontiguousarray(feats.T[None, ...]),
                "feature_lengths": np.array([feats.shape[0]], dtype=np.int64),
            })
            dt = time.time() - t0
        logp = np.asarray(out[0])[0]              # (кадры, классы)
        ids = logp.argmax(axis=-1)
        speech = ids != self._blank
        best = np.exp(logp[np.arange(ids.size), ids])
        nsp = float(1.0 - speech.mean()) if ids.size else 1.0
        alp = (float(np.log(np.clip(best[speech], 1e-6, 1.0)).mean())
               if bool(speech.any()) else -9.0)
        text = self._decode(logp)
        # Коррекция доли blank для короткой чёткой речи (но не для шума/пустых всплесков)
        if text and alp > -0.40 and float(speech.mean()) >= 0.18:
            nsp = min(nsp, 0.55)
        return {"text": text,
                "no_speech_prob": round(nsp, 3),
                "avg_logprob": round(alp, 3),
                "seconds": round(x.size / SR, 2),
                "asr_seconds": round(dt, 3)}

