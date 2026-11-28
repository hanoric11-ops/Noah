"""Живая отделка голоса Ной после синтеза (v0.31.0) — без артефактов и роботизма.

Зачем: у Kokoro-ru два известных недостатка (из карты модели):
  • приглушённый тембр — энергии в полосе 6–10 кГц заметно меньше, чем в
    живой речи, голос звучит «тёмным» и чуть синтетическим;
  • узкополосные «гребни» на ж/ш/х (артефакт фрикативов, слышен на
    большой громкости).
И общий для всех Kokoro момент: просодия детерминирована — фраза всегда
звучит одинаково ровно, как метроном.

Что здесь (всё локально, только numpy, БЕЗ scipy и новых зависимостей):

  polish(x, sr) — «живая отделка» готового аудио:
    1. дегарш   — мягкая выемка ~3.1 кГц (−1.7 дБ): гребень ж/ш/х уходит,
                  шепот и согласные не страдают;
    2. эксайтер — +2.5 дБ в полосе ~6.3–10.5 кГц: тембр становится
                  «ближе», живее, появляется «воздух»;
    3. компресс — очень лёгкая компрессия блоками по 10 мс (сила 0.3,
                  только вниз): подача ровная, как у диктора;
    4. комната  — 12 % короткой (120 мс) комнатной реверберации: уходит
                  «сухость DSP», звук «в комнате», а не «в проводе»;
    5. громкость — RMS к −16 дБ (приближение подкаст-стандарта −16 LUFS)
                  + мягкий пик-лимитер: тихо не шепчет, громко не клипует.

  join_chunks(parts, sr, gap_s, breaths) — склейка фраз с ЖИВОЙ подачей:
    паузы между фразами с джиттером 0.8–1.3 × (человек не говорит
    метрономом), микроплавные фейды на стыках (без щелчков) и редкие
    тихие вдохи между фразами. Вдох — главный признак живого человека:
    у английских паков Kokoro он «вшит» обучением, у русских почти потерян.

  make_breath(sr, dur) — сам вдох: шум → дыхательный фильтр → огибающая.

Нагрузка на систему: все операции векторные (FFT-фильтры, блочные
огибющие, ни одного цикла по сэмплам). Типичная фраза 3–5 с
обрабатывается за десятки миллисекунд на процессоре — на фоне синтеза
(Kokoro и так ~10× быстрее реального времени) это незаметно. Никаких
новых зависимостей: numpy уже в комплекте Ной.
"""

from __future__ import annotations

import numpy as np


# ------------------------------------------------------------------ фильтры
def _fft_filter(x: np.ndarray, sr: int, freq_pts: np.ndarray,
                gain_pts: np.ndarray) -> np.ndarray:
    """Один проход спектрального фильтра: кривая усиления по частотам.

    FFT-фильтрация линейна и векторна: одна rfft/irfft на всю фразу.
    Точности достаточно для мягких кривых (для узких режекторов — нет,
    поэтому выемка артефакта сделана широкой и неглубокой).
    """
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    g = np.interp(freqs, freq_pts, gain_pts).astype(np.float32)
    y = np.fft.irfft(spec * g, len(x))
    return y.astype(np.float32)


def _deharsh(x: np.ndarray, sr: int) -> np.ndarray:
    """Приглушить артефакт фрикативов ж/ш/х (узкополосный гребень ~3 кГц).

    Мягкая выемка −1.7 дБ на 3.1 кГц (переходы 2.8–3.4 кГц): гребень
    уходит в шум, разборчивость не страдает. Выемка статическая, а не
    динамическая — нулевой риск «накачки» и щелчков (динамический EQ на
    синтезированной речи часто делает хуже, чем лечит).
    """
    return _fft_filter(
        x, sr,
        np.array([0.0, 2200.0, 2800.0, 3100.0, 3400.0, 4000.0, 12000.0]),
        np.array([1.0, 1.0, 0.92, 0.82, 0.92, 1.0, 1.0]),
    )


def _exciter(x: np.ndarray, sr: int) -> np.ndarray:
    """Вернуть верх: +2.5 дБ в полосе ~6.3–10.5 кГц (тембр «ближе»)."""
    return _fft_filter(
        x, sr,
        np.array([0.0, 4200.0, 5300.0, 6300.0, 7200.0, 10500.0, 11700.0]),
        np.array([1.0, 1.0, 1.05, 1.33, 1.33, 1.30, 1.0]),
    )


def _compress(x: np.ndarray, sr: int, strength: float = 0.30) -> np.ndarray:
    """Очень лёгкая компрессия ТОЛЬКО ВНИЗ: громкие куски прижимаются.

    Огибающая по блокам 10 мс (векторно, ни цикла по сэмплам), сглаживание
    ~300 мс — без «дыхания» компрессора. Сила 0.3: 6 дБ сверху сжимаются
    примерно до 1.8 дБ — выравнивает подачу, не убивая живую динамику.
    """
    n = len(x)
    b = max(1, int(sr * 0.010))
    m = (n // b) * b
    if m < b * 4:
        return x
    xb = x[:m].reshape(-1, b).astype(np.float64)
    rms = np.sqrt((xb * xb).mean(axis=1)) + 1e-9
    target = 10.0 ** (-19.0 / 20.0)              # −19 дБ RMS на блок
    over = rms / target
    gain = np.ones_like(over)
    hot = over > 1.0
    gain[hot] = over[hot] ** (-strength)
    kernel = np.ones(30, dtype=np.float64) / 30.0   # сглаживание ~300 мс
    gain = np.convolve(gain, kernel, mode="same")
    centers = np.arange(len(gain)) * b + (b // 2)
    g = np.interp(np.arange(n), centers, gain).astype(np.float32)
    return (x * g).astype(np.float32)


def _room(x: np.ndarray, sr: int, wet: float = 0.12) -> np.ndarray:
    """12 % короткой «комнаты» (120 мс спад шума): уходит сухость DSP.

    Импульс — экспоненциально затухающий шум с ослабленной прямой волной;
    свёртка через FFT (одна на фразу). Зерно генератора фиксировано:
    обработка детерминирована, звук не «плавает» от раза к разу.
    """
    n_ir = int(sr * 0.12)
    if n_ir < 8 or len(x) < n_ir:
        return x
    rng = np.random.default_rng(20261128)
    ir = rng.standard_normal(n_ir).astype(np.float32)
    ir *= np.exp(-np.arange(n_ir, dtype=np.float32) / (sr * 0.032))
    ir[: max(1, int(sr * 0.002))] *= 0.35        # прямая волна — первой
    ir /= (np.abs(ir).max() + 1e-9)
    n = len(x) + n_ir
    y = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)[: len(x)]
    return ((1.0 - wet) * x + wet * y.astype(np.float32)).astype(np.float32)


def _loudnorm(x: np.ndarray, sr: int, target_db: float = -16.0) -> np.ndarray:
    """Громкость к −16 дБ RMS (≈ −16 LUFS) + мягкий пик-лимитер.

    Потолок усиления ×8: тишину не вытягиваем в шум пола синтеза.
    """
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) + 1e-9
    gain = float(min(10.0 ** ((target_db - 20.0 * np.log10(rms)) / 20.0), 8.0))
    y = x * np.float32(gain)
    peak = float(np.abs(y).max()) if y.size else 0.0
    if peak > 0.97:
        y = y * np.float32(0.97 / peak)
    return np.clip(y, -1.0, 1.0).astype(np.float32)


def polish(x: np.ndarray, sr: int) -> np.ndarray:
    """Живая отделка: артефакт ↓, верх ↑, компрессия, комната, громкость.

    Короткий (меньше 0.25 с) или пустой вход возвращается как есть.
    Любое исключение наверху гасится вызывающей стороной (voice_engine):
    отделка — украшение, а не условие речи.
    """
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if len(x) < int(sr * 0.25):
        return x
    x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    x = _deharsh(x, sr)
    x = _exciter(x, sr)
    x = _compress(x, sr)
    x = _room(x, sr)
    return _loudnorm(x, sr)


# ------------------------------------------------------------------ дыхание
def make_breath(sr: int, dur: float,
                rng: np.random.Generator | None = None) -> np.ndarray:
    """Тихий вдох (~0.16–0.30 с): шум → дыхательный фильтр → огибающая.

    Уровень ~ −27 дБ от речи: слышен краем уха, как настоящий вдох между
    фразами. Форма спектра — широкополосный шум с уклоном вниз (сила
    вдоха на 300–1400 Гц), огибающая — быстрый подъём, мягкий спад.
    """
    rng = rng if rng is not None else np.random.default_rng()
    n = int(sr * float(dur))
    if n < 32:
        return np.zeros(0, dtype=np.float32)
    noise = rng.standard_normal(n).astype(np.float32)
    spec = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    g = np.interp(freqs,
                  np.array([0.0, 150.0, 300.0, 1400.0, 3600.0, 12000.0]),
                  np.array([0.0, 0.5, 1.0, 0.8, 0.22, 0.0]))
    y = np.fft.irfft(spec * g, n).astype(np.float32)
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    # clip: у float32 sin(pi) может уйти чуть в минус (−9e-8) — дробная
    # степень сделала бы NaN; подрезаем ноль снизу
    env = np.clip(np.sin(np.pi * t), 0.0, None) ** 1.6   # вдох → тихий спад
    return (y * env * 0.045).astype(np.float32)


def join_chunks(parts: list, sr: int, gap_s: float,
                breaths: bool = True) -> np.ndarray:
    """Склейка фраз с живыми паузами, фейдами и редкими вдохами.

    Пауза между фразами = gap_s × случайный 0.8–1.3 (метронома нет).
    Вдох — с вероятностью ~45 % между фразами (не после каждой: человек
    дышит неровно). Стыки — микроплавные фейды 12 мс, щелчков нет.
    """
    rng = np.random.default_rng()
    fade = int(sr * 0.012)
    out: list[np.ndarray] = []
    n = len(parts)
    for i, p in enumerate(parts):
        p = np.asarray(p, dtype=np.float32).reshape(-1)
        if fade > 4 and len(p) > 2 * fade:
            env = np.ones(len(p), dtype=np.float32)
            env[:fade] = np.linspace(0.0, 1.0, fade, dtype=np.float32)
            env[-fade:] = np.linspace(1.0, 0.0, fade, dtype=np.float32)
            p = p * env
        out.append(p)
        if i < n - 1:
            gap = float(max(0.0, gap_s)) * float(rng.uniform(0.8, 1.3))
            if gap > 0.004:
                out.append(np.zeros(int(sr * gap), dtype=np.float32))
            if breaths and rng.random() < 0.45:
                b = make_breath(sr, float(rng.uniform(0.16, 0.30)), rng)
                if b.size:
                    out.append(b)
    if not out:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(out).astype(np.float32)
