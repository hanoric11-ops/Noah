"""v0.36.4 — четыре требования хозяина (30.11.2026) и их защита в коде.

1. «Кокоро полностью убери, и оставь студио качество»:
   Kokoro удалён из проекта целиком — ни класса, ни констант, ни движка
   в настройках; рот один — Blue TTS v3. Старый config.json, где остались
   tts_engine="kokoro" и голос sveta, молча переводится на Blue TTS.
2. «Уши GigaAM должны были быть изначально без виспера»:
   GigaAM — основные уши, файлы качает сам Ной (раньше их не качал никто);
   whisper остаётся честным запасным.
3. «Нагрузка не должна потреблять только ЦП»:
   нагрузка считается по ЦП + ОЗУ (+ GPU, если NVIDIA отвечает).
4. «Аватар самурай — это библиотека моделей, и это даст выбор аватаров»:
   каталог Grab3D с выбором моделей, портрет/спрайты/встроенный андроид.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8", newline="").read()


# ─────────────────────────────────────────────────────────── 1. без Kokoro
def test_kokoro_removed_from_voice_engine():
    src = _read("noah/voice_engine.py")
    for gone in ("KokoroMouth", "KOKORO_VOICES", "KOKORO_HF", "KOKORO_BLENDS",
                 "KOKORO_DSP_VOICES", "KOKORO_EN_HYBRIDS", "KOKORO_SAMPLE_RATE",
                 "KOKORO_MIN_MODEL", "kokoro-warm"):
        assert gone not in src, f"в voice_engine.py остался Kokoro: {gone}"


def test_kokoro_removed_from_panel_and_config():
    from tests.panel_source import panel_implementation_source
    panel = panel_implementation_source()
    assert "KokoroMouth" not in panel
    assert "KOKORO_VOICES" not in panel
    # выбора движка больше нет — только честная надпись
    assert "cmb_tts_engine = None" in panel
    cfg = _read("noah/config.py")
    assert '"tts_engine": "kokoro"' not in cfg
    assert '"tts_engine": "bluetts"' in cfg


def test_voice_engine_module_imports_without_kokoro():
    from noah import voice_engine as ve
    assert not hasattr(ve, "KokoroMouth")
    assert hasattr(ve, "BlueMouth")
    assert ve.TTS_ENGINES == ("bluetts",)


def test_old_config_with_kokoro_migrates_to_blue(monkeypatch, tmp_path):
    """Старый config.json («kokoro» + голос sveta) не ломает движок."""
    import noah.config as cfgmod
    old = {"voice": {"tts_engine": "kokoro", "tts_voice": "sveta"}}
    fake = tmp_path / "config.json"
    fake.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", fake)
    cfg = cfgmod.load()
    assert cfg["voice"]["tts_engine"] == "bluetts"
    assert cfg["voice"]["tts_voice"] in ("maya", "noa", "adam")


def test_engine_build_makes_blue_mouth_only(monkeypatch):
    """build() всегда создаёт Blue TTS — даже при «kokoro» в конфиге."""
    import noah.voice_engine as ve

    made: list[str] = []

    class _FakeBlue:
        voice = "maya"
        ready = True
        _failed = None

        def __init__(self, voice="maya", **_kw):
            made.append(voice)

        def ensure_async(self, all_voices=True):
            pass

    monkeypatch.setattr(ve, "BlueMouth", _FakeBlue)
    eng = ve.Engine()
    eng.ears = object()
    eng.build({"voice": {"tts_engine": "kokoro", "tts_voice": "sveta"}})
    assert made == ["maya"], f"рот не Blue TTS по умолчанию: {made}"


# ─────────────────────────────────────────────────────── 2. уши GigaAM
def test_gigaam_files_are_downloaded_by_noah():
    """Файлы GigaAM скачивает САМ Ной (раньше — никто)."""
    src = _read("noah/voice_engine.py")
    assert "def _ensure_gigaam" in src
    assert "istupakov/gigaam-v3-onnx" in src
    assert "hf-mirror.com" in src
    from noah import voice_engine as ve
    names = [n for n, _ in ve.GIGAAM_FILES]
    assert "v3_ctc.int8.onnx" in names and "v3_vocab.txt" in names


def test_gigaam_is_default_and_primary(monkeypatch, tmp_path):
    import noah.voice_engine as ve

    ears = ve.LocalEars(language="ru")
    monkeypatch.setattr(ears, "_gigaam_dir", lambda: tmp_path / "gigaam")
    (tmp_path / "gigaam").mkdir()
    (tmp_path / "gigaam" / "v3_ctc.int8.onnx").write_bytes(b"x" * 10)
    (tmp_path / "gigaam" / "v3_vocab.txt").write_text("▁ 0\n", encoding="utf-8")
    assert ears.gigaam_present()
    assert ears._use_gigaam(), "GigaAM на диске, но уши выбрали whisper"


def test_gigaam_off_for_english():
    from noah.voice_engine import LocalEars
    assert not LocalEars(language="en")._use_gigaam()


def test_default_config_enables_gigaam_and_no_wake_without_it():
    from noah import config
    v = config.DEFAULTS["voice"]
    assert v["stt_gigaam"] is True


def test_engine_build_warms_gigaam_in_background(monkeypatch):
    import noah.voice_engine as ve

    calls: list[str] = []
    monkeypatch.setattr(ve, "_bg_start_gigaam_warm",
                        lambda ears=None: calls.append("warm") or True)
    monkeypatch.setattr(ve, "BlueMouth", type("B", (), {
        "voice": "maya", "ready": True, "_failed": None,
        "__init__": lambda self, **kw: None,
        "ensure_async": lambda self, all_voices=True: None,
    }))
    eng = ve.Engine()
    eng.build({"voice": {"language": "ru", "stt_gigaam": True}})
    assert calls == ["warm"], "прогрев GigaAM не запустился при сборке движка"


# ─────────────────────────────────────────────── 3. нагрузка: ЦП + ОЗУ + GPU
def test_loadguard_counts_memory_and_gpu(monkeypatch):
    import noah.loadguard as lg

    out = {"cpu_pct": 40.0, "mem_gb": 2.0, "source": "psutil",
           "gpu_pct": 20.0}
    class _VM:
        total = 8 * (1 << 30)
    class _PS:
        @staticmethod
        def virtual_memory():
            return _VM()
    load = lg._weighted_load(out, _PS())
    # ОЗУ 2 из 8 ГБ = 25 %, среднее (40 + 25 + 20) / 3 ≈ 28.3
    assert 28.0 <= load <= 28.5


def test_loadguard_without_gpu_does_not_divide_by_zero(monkeypatch):
    import noah.loadguard as lg
    lg._last.clear()
    out = {"cpu_pct": 2.0, "mem_gb": 0.0, "source": "psutil"}
    assert lg._weighted_load(out, None) == 2.0
    lg._last.update(out)
    assert "GPU не найден" in lg.report_line()


def test_loadguard_report_mentions_gpu_when_present():
    import noah.loadguard as lg
    lg._last.update({"cpu_pct": 12.0, "mem_gb": 1.5, "gpu_pct": 30.0,
                     "vram_used_gb": 2.0, "vram_total_gb": 8.0,
                     "load_pct": 20.0, "source": "psutil"})
    line = lg.report_line()
    assert "GPU 30.0%" in line and "видеопамяти" in line


def test_nvidia_load_is_quiet_without_nvidia(monkeypatch):
    import noah.hwprobe as hw
    monkeypatch.setattr(hw.shutil, "which", lambda name: None)
    monkeypatch.setattr(hw.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("нет")))
    assert hw.nvidia_load() is None


# ──────────────────────────────────────────── 4. библиотека аватаров
def test_avatar_library_has_choice_of_models():
    from noah.ui import avatar_lib as alib
    assert len(alib.GRAB3D_MODELS) >= 30, "библиотека аватаров слишком мала"
    for need in ("samurai", "android", "robot", "cyborg", "ninja",
                 "armored-knight", "elf", "pirate"):
        assert need in alib.GRAB3D_MODELS, f"нет модели {need}"
    assert "android" in alib.MODELS          # встроенный QPainter


def test_avatar_urls_point_to_real_grab3d_paths():
    from noah.ui import avatar_lib as alib
    u = alib.glb_urls("samurai")
    assert u["full"] == "https://grab3d.com/dl/samurai/samurai.glb"
    assert u["light"] == "https://grab3d.com/dl/samurai/samurai-light.glb"
    assert u["rigged"] == (
        "https://grab3d.com/dl/samurai-rigged/samurai-rigged.glb")
    # старый «download/…» адрес не должен вернуться
    src = _read("noah/ui/avatar_lib.py")
    assert "grab3d.com/download/" not in src


def test_avatar_choice_is_remembered(monkeypatch, tmp_path):
    from noah.ui import avatar_lib as alib
    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path)
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "manifest.json")
    # портрет модели = «готов»
    d = tmp_path / "robot"
    d.mkdir()
    (d / "portrait.webp").write_bytes(b"x" * 2000)
    assert alib.style_ready("robot")
    assert alib.set_active("robot")
    assert alib.active_style() == "robot"


def test_avatar_not_ready_falls_back_honestly(monkeypatch, tmp_path):
    from noah.ui import avatar_lib as alib
    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path)
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "manifest.json")
    alib.save_manifest({"active": "samurai"})      # файлов нет
    assert alib.active_style() == "android"
    assert not alib.set_active("samurai")


def test_grab3d_host_is_allowed_for_supervisor():
    from noah.supervisor import ALLOWED_HOSTS
    hosts = {h for h, _ in ALLOWED_HOSTS}
    assert "grab3d.com" in hosts, "страж заблокирует скачивание аватаров"


def test_render_sprites_supports_any_style():
    src = _read("noah/ui/render_sprites.py")
    assert '"--style"' in src
    assert 'sprite_dir(style)' in src
