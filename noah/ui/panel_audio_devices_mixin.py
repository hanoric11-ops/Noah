"""Panel audio-device enumeration and selection helpers."""
from __future__ import annotations

from noah import BASE_DIR, RESOURCE_DIR
import logging
import threading
from noah import voice as voicemod

log = logging.getLogger("noah.ui.panel")


class _PanelAudioDevicesMixin:
    """Enumerate input/output devices and run a selected-device test."""

    def _fill_audio_devices(self) -> None:
        """«Устройство вывода»: сразу дефолт Windows, полный список — из фона."""
        self._audio_out_ids = [None]   # «По умолчанию (Windows)»
        self._audio_out_names = [""]
        self.cmb_audio_out.clear()
        self.cmb_audio_out.addItem("По умолчанию (Windows)")
        self._audio_enum_start()

    def _fill_audio_in_devices(self) -> None:
        """«Микрофон»: сразу дефолт Windows, полный список — из фона."""
        self._audio_in_ids = [None]
        self._audio_in_names = [""]
        self.cmb_audio_in.clear()
        self.cmb_audio_in.addItem("По умолчанию (Windows)")
        self._audio_enum_start()

    def _audio_enum_start(self) -> None:
        """ОДНА фоновая перечитка на оба списка (повторные вызовы — no-op)."""
        if getattr(self, "_audio_enum_started", False):
            return
        self._audio_enum_started = True

        def _job():
            out = voicemod.list_output_devices()
            inp = voicemod.list_input_devices()
            self.audio_devices_ready.emit((out, inp))

        threading.Thread(target=_job, daemon=True,
                         name="noah-audio-enum").start()

    def _apply_audio_devices(self, payload: object) -> None:
        """GUI-сторона: заполнить оба списка найденными устройствами."""
        try:
            out, inp = payload
        except Exception:
            out, inp = [], []
        self._audio_out_ids = [None]
        self._audio_out_names = [""]
        self.cmb_audio_out.clear()
        self.cmb_audio_out.addItem("По умолчанию (Windows)")
        for idx, name, ch, api in (out or []):
            self.cmb_audio_out.addItem(voicemod.device_label(idx, name, ch, api))
            self._audio_out_ids.append(idx)
            self._audio_out_names.append(str(name))
        saved = self.cfg.get("ui", {}).get("audio_output_device")
        if saved is not None and saved in self._audio_out_ids:
            self.cmb_audio_out.setCurrentIndex(self._audio_out_ids.index(saved))
        self._audio_in_ids = [None]
        self._audio_in_names = [""]
        self.cmb_audio_in.clear()
        self.cmb_audio_in.addItem("По умолчанию (Windows)")
        for idx, name, ch, api in (inp or []):
            self.cmb_audio_in.addItem(voicemod.device_label(idx, name, ch, api))
            self._audio_in_ids.append(idx)
            self._audio_in_names.append(str(name))
        saved_in = self.cfg.get("ui", {}).get("audio_input_device")
        if saved_in is not None and saved_in in self._audio_in_ids:
            self.cmb_audio_in.setCurrentIndex(self._audio_in_ids.index(saved_in))

    def _selected_output_device(self):
        """Индекс выбранного устройства вывода или None (дефолт Windows)."""
        try:
            return self._audio_out_ids[self.cmb_audio_out.currentIndex()]
        except Exception:
            return None

    def _selected_output_device_name(self) -> str:
        """ИМЯ выбранного устройства вывода (ключ — индексы переезжают)."""
        try:
            return self._audio_out_names[self.cmb_audio_out.currentIndex()] or ""
        except Exception:
            return ""

    def _selected_input_device(self):
        try:
            return self._audio_in_ids[self.cmb_audio_in.currentIndex()]
        except Exception:
            return None

    def _selected_input_device_name(self) -> str:
        """ИМЯ выбранного микрофона (ключ — индексы переезжают)."""
        try:
            return self._audio_in_names[self.cmb_audio_in.currentIndex()] or ""
        except Exception:
            return ""

    def _audio_test(self) -> None:
        """«Тест звука» — играем зашитый в архив эталонный тон на выбранном
        устройстве. Это ЗВУК БЕЗ голосового движка — если не слышно,
        проблема точно в Windows/громкости, а не в Ной.
        """
        sample = RESOURCE_DIR / "assets" / "sound_samples" / "tone_440hz.wav"
        if not sample.exists():
            sample = BASE_DIR / "assets" / "sound_samples" / "tone_440hz.wav"
        if not sample.exists():
            self.voice_error.emit("Файл сэмпла не найден — переустановите Ной "
                                  "(поверх, конфиг сохранится).")
            return
        dev = self._selected_output_device()
        try:
            _, dname = voicemod._resolve_output(dev)
            self.voice_error.emit(f"Тест: играю тон 440 Гц на «{dname or 'дефолт'}»")
        except Exception:
            pass
        threading.Thread(target=self._audio_test_bg, args=(sample, dev),
                         daemon=True, name="noah-audio-test").start()

    def _audio_test_bg(self, sample, dev) -> None:
        try:
            voicemod.play_wav(sample, device=dev, volume=1.0)
        except Exception as e:
            log.warning("Тест звука не удался: %s", e)
            self.voice_error.emit(f"Тест звука не удался: {type(e).__name__}: {e}")
