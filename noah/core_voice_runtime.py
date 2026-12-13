"""Voice wake lifecycle and bridge from spoken commands to core messages."""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from noah.core_bus import _is_stop_command
from noah.journal import log as journal_log


class VoiceService:
    """Постоянные уши (будилка «Ной») в службе ядра — v0.30.0 «Голос и уши
    из интерфейса».

    Всё, что связано с голосом и ушами из интерфейса, живёт в ядре:
      • «👂 Уши» (voice.wake_toggle) — вкл/выкл постоянного слушания;
      • voice.mouth_start / voice.mouth_end — анти-эхо и follow-up
        «как у Алисы»: рот говорит — будилка глухая; рот закончил —
        ушки открываются без имени на voice.followup_s;
      • voice.wake_status / voice.partial / voice.speak — статус, живой
        текст команды и честные реплики в панель;
      • config.updated — перезапуск будилки, если изменились её настройки
        или выбранный микрофон.

    Команда из будилки шлётся в шину как chat.user с channel «voice» —
    именно этот канал панель озвучивает в ответе. Движок речи собирается
    В ПОТРЕБИТЕЛЬСКОМ процессе (каждый процесс — сам, см. noah/voice.py:
    «Панель — отдельный процесс от ядра; каждый собирает движок сам»).
    """

    def __init__(
        self, cfg: dict, send, local_dispatch=None, *,
        threading_provider: Callable[[], Any] | None = None,
        journal_log_fn: Callable[..., Any] | None = None,
        stop_command_matcher: Callable[..., bool] | None = None,
    ) -> None:
        self._cfg = cfg
        self._send = send
        self._local_dispatch = local_dispatch
        self._threading_provider = (
            threading_provider if threading_provider is not None else lambda: threading
        )
        self._journal_log = journal_log_fn if journal_log_fn is not None else journal_log
        self._stop_command_matcher = (
            stop_command_matcher if stop_command_matcher is not None else _is_stop_command
        )
        self._wake = None           # WakeListener
        self._lock = self._threading_provider().Lock()
        self._busy = False          # старт ушей в фоне — не блокировать цикл
        self._want = False         # чего хочет хозяин (вкл/выкл) — на случай
                                   # быстрой отмены в ходе открытия микрофона
        self._built = False        # движок речи собран в этом процессе

    # ------------------------------------------------------------ настройки
    @staticmethod
    def _sig(cfg: dict) -> tuple:
        """Фирменный хэш настроек ушей — перезапуск только при реальных изменениях ушей."""
        v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
        ui = cfg.get("ui", {}) if isinstance(cfg.get("ui"), dict) else {}
        keys = ("wake_enabled", "wake_word", "silence_finish_s", "max_record_s",
                "followup_s", "min_command_chars", "min_voice_rms",
                "vad_noise_factor", "stt_model", "stt_device", "stt_gigaam",
                "stt_fallback", "language")
        sig = tuple((k, str(v.get(k))) for k in keys)
        sig += (str(ui.get("audio_input_device")),
                str(ui.get("audio_input_device_name")),
                str(ui.get("language")))
        return sig

    @staticmethod
    def _tts_sig(cfg: dict) -> tuple:
        v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
        return (
            str(v.get("tts_voice")),
            str(v.get("tts_device")),
            str(v.get("voice_speed")),
        )

    def _voice_cfg(self) -> dict:
        v = self._cfg.get("voice", {})
        return v if isinstance(v, dict) else {}

    def _input_device(self):
        """Микрофон для будилки: ИМЯ — главный ключ (индексы PortAudio
        переезжают при смене набора устройств), индекс — запасной."""
        ui = self._cfg.get("ui", {}) or {}
        name = str(ui.get("audio_input_device_name") or "").strip()
        if name:
            return name
        dev = ui.get("audio_input_device")
        return None if dev in (None, "", -1) else dev

    def status(self) -> dict:
        """Non-secret runtime snapshot for kernel manager / diagnostics."""
        v = self._voice_cfg()
        wake = getattr(self, "_wake", None)
        return {
            "name": "voice",
            "kind": "voice",
            "running": True,  # in-process service object is alive
            "ready": bool(getattr(self, "_built", False)),
            "enabled": bool(v.get("wake_enabled", True)),
            "wake_active": bool(wake is not None),
            "wake_wanted": bool(getattr(self, "_want", False)),
            "busy": bool(getattr(self, "_busy", False)),
        }

    # -------------------------------------------------------------- движок
    def _ensure_engine(self) -> bool:
        """Собрать движок речи в ПОТРЕБИТЕЛЬСКОМ процессе (каждый — сам)."""
        if self._built:
            return True
        try:
            from noah import voice_engine as ve
            ve.ENGINE.build(self._cfg)
            self._built = True
            self._journal_log("ядро", "voice_engine_ready",
                        detail=ve.ENGINE.status_line())
            return True
        except Exception as e:                                # noqa: BLE001
            self._journal_log("ядро", "voice_engine_error",
                        detail=f"{type(e).__name__}: {e}", level="e")
            return False

    # ------------------------------------------------------------ будилка
    def start_wake(self, background: bool = True) -> None:
        """Включить постоянные уши (из фона, если background=True)."""
        with self._lock:
            if self._wake is not None:
                return
            if self._busy:
                return
            self._want = True
            if not background:
                self._do_start_wake()
                return
            self._busy = True
        self._threading_provider().Thread(target=self._do_start_wake, daemon=True,
                         name="noah-wake-start").start()

    def _do_start_wake(self) -> None:
        try:
            with self._lock:
                self._busy = True
            if not self._ensure_engine():
                self._fail_wake("Движок ушей не собран — перезапустите Ной.")
                return
            try:
                from noah.wake import WakeListener
            except Exception as e:                            # noqa: BLE001
                self._fail_wake(f"будилка недоступна: {e}")
                return
            try:
                wake = WakeListener(
                    on_command=self._on_command,
                    on_status=self._on_status,
                    on_partial=self._on_partial,
                    input_device=self._input_device(),
                    cfg=self._cfg,
                    on_barge_in=self._on_barge_in)
                if not wake.start():
                    self._fail_wake("микрофон не открылся — уши не включились "
                                    "(проверьте выбор микрофона в Настройках)")
                    return
            except Exception as e:                            # noqa: BLE001
                self._fail_wake(f"уши не поднялись: {e}")
                return
            with self._lock:
                # отмена в ходе старта (выключили быстрее, чем открыли микрофон)
                if not self._want:
                    try:
                        wake.stop()
                    except Exception:                         # noqa: BLE001
                        pass
                    return
                self._wake = wake
            word = str(self._voice_cfg().get("wake_word", "ной") or "ной")
            self._journal_log("ядро", "voice_wake_started", detail=f"будилка «{word}»")
            self._send({"type": "voice.wake_state", "enabled": True})
            self._send({"type": "voice.wake_status",
                        "text": f"Уши включены — слушаю имя «{word}»."})
        finally:
            with self._lock:
                self._busy = False

    def _fail_wake(self, reason: str) -> None:
        self._journal_log("ядро", "voice_wake_error", detail=reason, level="e")
        self._send({"type": "voice.wake_status", "text": reason})
        self._send({"type": "voice.wake_state", "enabled": False})

    def stop_wake(self) -> None:
        with self._lock:
            self._want = False
            wake = self._wake
            self._wake = None
        if wake is not None:
            try:
                wake.stop()
            except Exception:                                 # noqa: BLE001
                pass
            self._journal_log("ядро", "voice_wake_stopped")

    def on_wake_toggle(self, enabled: bool) -> None:
        """voice.wake_toggle из панели («👂 Уши»)."""
        if enabled:
            self.start_wake()
        else:
            self.stop_wake()
            self._send({"type": "voice.wake_state", "enabled": False})
            self._send({"type": "voice.wake_status",
                        "text": "Уши выключены — слушаю только по кнопке «Говорить»."})

    def on_mouth_state(self, busy: bool) -> None:
        """voice.mouth_start / voice.mouth_end от панели — анти-эхо и
        follow-up: рот говорит → будилка глухая; рот закончил → уши без
        имени на voice.followup_s (как у Алисы)."""
        with self._lock:
            wake = self._wake
        if wake is None:
            return
        try:
            wake.set_muted(busy)
            if not busy:
                wake.open_followup()
        except Exception as e:                                # noqa: BLE001
            self._journal_log("ядро", "voice_mouth_state_error",
                        detail=f"{type(e).__name__}: {e}", level="e")

    def on_config_updated(self, cfg_override: dict | None = None) -> None:
        """config.updated — перезапустить будилку ТОЛЬКО если изменились настройки ушей."""
        if isinstance(cfg_override, dict):
            new = cfg_override
        else:
            try:
                from noah import config as cfgmod
                new = cfgmod.load()
            except Exception:                                 # noqa: BLE001
                return
        ears_changed = (self._sig(new) != self._sig(self._cfg))
        tts_changed = (self._tts_sig(new) != self._tts_sig(self._cfg))
        self._cfg = new
        if (ears_changed or tts_changed) and self._built:
            try:
                from noah import voice_engine as ve
                ve.ENGINE.reconfigure(new)
            except Exception as exc:                         # noqa: BLE001
                self._journal_log("ядро", "voice_reconfigure_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
        if not ears_changed:
            return
        with self._lock:
            running = self._wake is not None
        if not bool(self._voice_cfg().get("wake_enabled", True)):
            if running:
                self.stop_wake()
                self._send({"type": "voice.wake_state", "enabled": False})
            return
        # будилка включена: перезапускаем (так же включает и после
        # выключения — настройки вернули «вкл» в конфиге)
        if running:
            with self._lock:
                wake = self._wake
                self._wake = None
            if wake is not None:
                try:
                    wake.stop()
                except Exception:                             # noqa: BLE001
                    pass
                self._journal_log("ядро", "voice_wake_restart",
                            detail="настройки ушей изменились")
        self.start_wake()

    def _on_barge_in(self, text: str = "") -> None:
        """Экстренная остановка речи и ответа при голосовой команде «Стоп»."""
        try:
            from noah import voice_engine as ve
            ve.ENGINE.mouth_busy.clear()
        except Exception:
            pass
        try:
            self._send({"type": "voice.stop"})
        except Exception:
            pass
        cancel_msg = {"type": "chat.cancel"}
        try:
            if self._local_dispatch is not None:
                self._local_dispatch(cancel_msg)
            else:
                self._send(cancel_msg)
        except Exception:
            pass

    # ------------------------------------------------------------ команда
    def _on_command(self, text: str) -> None:
        """Команда от будилки — в диалог и в мозг (с каналом «voice»)."""
        text = str(text or "").strip()
        if not text:
            # имя услышано, а команда не прошла валидатор — честная фраза,
            # как у Алисы («повторите»), вместо выдумки или молчания.
            self._send({"type": "voice.speak",
                        "text": "Не расслышал — повторите, пожалуйста."})
            return
        word = str(self._voice_cfg().get("wake_word", "ной") or "ной")
        if self._stop_command_matcher(text, wake_word=word):
            self._on_barge_in(text)
            try:
                self._send({"type": "chat.user_echo", "text": text})
                self._send({"type": "chat.status", "state": "idle", "detail": "остановлен"})
            except Exception:
                pass
            return
        try:
            self._send({"type": "chat.user_echo", "text": text})
        except Exception:                                     # noqa: BLE001
            pass
        # v0.30.7: лог для отслеживания — команда уходит в мозг?
        try:
            from noah import journal
            journal.log("голос", f"команда в мозг: «{text[:60]}»")
        except Exception:
            pass
        cmd_msg = {"type": "chat.user", "text": text, "channel": "voice"}
        try:
            # v0.38: hub не возвращает пакеты отправителю (if client is ws: continue),
            # поэтому команда от ядрового VoiceService должна идти напрямую в локальный inbox!
            if self._local_dispatch is not None:
                self._local_dispatch(cmd_msg)
            else:
                self._send(cmd_msg)
        except Exception as _e:
            try:
                from noah import journal
                journal.log("голос", f"ошибка отправки chat.user: {_e}")
            except Exception:
                pass
        self.open_followup()

    def open_followup(self) -> None:
        """«как у Алисы»: после команды — уши без имени на followup_s."""
        with self._lock:
            wake = self._wake
        if wake is not None:
            try:
                wake.open_followup()
            except Exception:                                 # noqa: BLE001
                pass

    def _on_status(self, text: str) -> None:
        extra = ""
        try:
            from noah import voice_engine as ve
            st = ve.EARS_STATS
            extra = (f" · уши: принято {st['accepted']}, "
                     f"отброшено {st['rejected']}")
        except Exception:                                     # noqa: BLE001
            pass
        self._send({"type": "voice.wake_status",
                    "text": str(text)[:200] + extra})

    def _on_partial(self, text: str) -> None:
        self._send({"type": "voice.partial", "text": str(text or "")[:200]})

    def shutdown(self) -> None:
        self.stop_wake()
