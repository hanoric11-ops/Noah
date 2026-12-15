""" Panelvoicecontrolsmixin feature mixin."""
from __future__ import annotations

import logging

log = logging.getLogger("noah.ui.panel")

from noah.ui.theme import TEXT1, TEXT2
from noah import APP_NAME, BASE_DIR, RESOURCE_DIR
from noah.ui.panel_helpers import _qicon
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QProgressBar, QFrame
from PySide6.QtGui import QIcon
from PySide6.QtCore import QTimer
from noah import config as cfgmod
from noah import hardware as hwmod
from noah import i18n as i18nmod
from noah import journal
import re
import sys
import threading
import time
from noah import voice_engine as ve
from noah import voice as voicemod


class _PanelVoiceControlsMixin:
    """Panel methods for voicecontrols controls."""

    def _speak_clicked(self) -> None:
        """Кнопка «Говорить» — режим рации: нажал → сказал → само отправилось.

        Если голосовой ввод был выключен — автоматически включаем его в 1 клик,
        сохраняем настройку и сразу готовим локальные уши (GigaAM-v3 / faster-whisper).
        """
        if self._listener is not None and self._listener.listening:
            self._listener.stop()
            self._speak_state(False)
            return
        if self._voice_setup_busy:
            self._toast(APP_NAME, "Секунду — ещё готовлю голос…", 2500)
            return
        if not bool(self.cfg.get("ui", {}).get("voice_input", False)):
            try:
                self.cfg.setdefault("ui", {})["voice_input"] = True
                if hasattr(self, "cb_voice_in"):
                    self.cb_voice_in.blockSignals(True)
                    self.cb_voice_in.setChecked(True)
                    self.cb_voice_in.blockSignals(False)
                fresh = cfgmod.load()
                fresh.setdefault("ui", {})["voice_input"] = True
                cfgmod.save(fresh)
                self._toast(
                    APP_NAME,
                    i18nmod.tr("voice.enabled_auto", getattr(self, "_ui_lang", "ru")),
                    5000,
                )
            except Exception:
                pass
        self._voice_setup_busy = True
        self._side_speak.setText("…")
        threading.Thread(target=self._voice_setup, daemon=True,
                         name="noah-voice-setup").start()

    def _ears_clicked(self) -> None:
        """v0.17.0: кнопка «Уши» — включить/выключить будилку «Ной"."""
        enabled = not bool(self.cfg.get("voice", {}).get("wake_enabled", True))
        self.cfg.setdefault("voice", {})["wake_enabled"] = enabled
        self._set_ears_state(enabled)
        self.bus.send({"type": "voice.wake_toggle", "enabled": enabled})
        self._toast(APP_NAME,
                    "Уши включены: скажите «Ной» — и я слушаю."
                    if enabled else "Уши выключены — слушаю только по кнопке «Говорить».",
                    4000)

    def _set_ears_state(self, enabled: bool) -> None:
        btn = getattr(self, "_side_ears", None)
        if btn is not None:
            lang = getattr(self, "_ui_lang", "ru")
            txt = i18nmod.tr("btn.ears_on" if enabled else "btn.ears_off", lang)
            btn.setText(txt.replace("👂", "").strip())

    def _ensure_dictation_mgr(self):
        if getattr(self, "_dictation_mgr", None) is None:
            from noah.dictation import DictationManager
            self._dictation_mgr = DictationManager(
                on_result=lambda res: self.dictation_ready.emit(res),
                on_error=lambda err: self.dictation_error.emit(str(err)),
                input_device=self.cfg.get("ui", {}).get("audio_input_device"),
            )
        return self._dictation_mgr

    def _dictate_clicked(self, target: str = "active_window") -> None:
        """Переключить голосовой ввод текста (диктовка в активное окно или чат)."""
        mgr = self._ensure_dictation_mgr()
        if mgr.active:
            res = mgr.stop()
            if hasattr(self, "_side_dictate"):
                _ic_d = _qicon("journal")
                if _ic_d is not None:
                    self._side_dictate.setIcon(_ic_d)
                self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
            if hasattr(self, "dictate_chat_btn"):
                _ic_m = _qicon("mic")
                self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
                self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
            if self.island is not None:
                try:
                    self.island.model.set_core_state("idle")
                    self.island.refresh_display()
                except Exception:
                    pass
            self._toast(APP_NAME, str(res.get("message") or "Распознаю диктовку…"), 3000)
            return

        def _prep_and_start() -> None:
            try:
                ve.ENGINE.build(self.cfg)
                st = mgr.start(target=target, input_device=self.cfg.get("ui", {}).get("audio_input_device"))
                if not st.get("ok"):
                    self.dictation_error.emit(str(st.get("error") or "Микрофон недоступен."))
            except Exception as exc:
                self.dictation_error.emit(f"Ошибка старта диктовки: {exc}")

        if hasattr(self, "_side_dictate"):
            _ic_s = _qicon("stop")
            if _ic_s is not None:
                self._side_dictate.setIcon(_ic_s)
            self._side_dictate.setText(i18nmod.tr("btn.stop", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_s2 = _qicon("stop")
            self.dictate_chat_btn.setIcon(_ic_s2 if _ic_s2 is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_s2 is not None else "⏹")
        if self.island is not None:
            try:
                _dict_txt = i18nmod.tr("status.listening", getattr(self, "_ui_lang", "ru"))
                self.island.model.set_core_state("listening", _dict_txt)
                self.island.refresh_display()
            except Exception:
                pass
        threading.Thread(target=_prep_and_start, daemon=True, name="noah-dictation-start").start()

    def _on_dictation_ready(self, res: dict) -> None:
        if hasattr(self, "_side_dictate"):
            _ic_d = _qicon("journal")
            if _ic_d is not None:
                self._side_dictate.setIcon(_ic_d)
            self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_m = _qicon("mic")
            self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
        if self.island is not None:
            try:
                self.island.model.set_core_state("idle")
                self.island.refresh_display()
            except Exception:
                pass
        txt = str((res or {}).get("text") or "").strip()
        if not txt:
            return
        if (res or {}).get("target") == "chat" and hasattr(self, "input"):
            cur = self.input.text().strip()
            self.input.setText(f"{cur} {txt}".strip() if cur else txt)
            self.input.setFocus()
            self._switch_page(self.PAGE_CHAT)
            return
        msg = str((res or {}).get("message") or "Текст продиктован.")
        self._toast(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")), f"{msg}\n{txt[:140]}", 5000)

    def _on_dictation_error(self, err: str) -> None:
        if hasattr(self, "_side_dictate"):
            _ic_d = _qicon("journal")
            if _ic_d is not None:
                self._side_dictate.setIcon(_ic_d)
            self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_m = _qicon("mic")
            self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
        if self.island is not None:
            try:
                self.island.model.set_core_state("idle")
                self.island.refresh_display()
            except Exception:
                pass
        if err:
            self._toast(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")), err, 5000)

    def _translate_screen_clicked(self, target_lang: str = "ru", choose_region: bool = False) -> None:
        """Снять экран (или выделенную область) без окна Ноя, распознать OCR и перевести."""
        lang = str(target_lang or "ru")

        def _dispatch_capture(region=None) -> None:
            was_vis = self.isVisible()
            pop = getattr(self, "_translator_popup", None)
            pop_vis = bool(pop is not None and pop.isVisible())
            if pop_vis:
                pop.hide()
            if was_vis:
                self.setWindowOpacity(0.0)
                QApplication.processEvents()

            def _do_grab() -> None:
                msg: dict = {
                    "type": "translator.action",
                    "action": "capture_translate",
                    "target_lang": lang,
                }
                if region:
                    msg["region"] = list(region)
                self.bus.send(msg)
                if was_vis:
                    QTimer.singleShot(450, lambda: self.setWindowOpacity(1.0))
                self._show_banner("Экранный переводчик", "Распознаю текст и перевожу…", 3500)

            QTimer.singleShot(140, _do_grab)

        if choose_region:
            pop = getattr(self, "_translator_popup", None)
            if pop is not None and pop.isVisible():
                pop.hide()
            try:
                from noah.screen_translator import select_screen_region_async

                def _on_reg(reg) -> None:
                    if reg is not None:
                        _dispatch_capture(reg)
                    elif pop is not None:
                        pop.show()

                self._snip_overlay = select_screen_region_async(_on_reg)
                return
            except Exception as exc:
                log.debug("region snip unavailable: %s", exc)
        _dispatch_capture(None)

    def _voice_setup(self) -> None:
        """Подготовка ушей в фоне: наш движок faster-whisper → старт слушания.

        v0.23.0: полоса загрузки и окно-баннер показываются ТОЛЬКО когда
        модель ушей реально не готова (первый запуск). Жалоба хозяина:
        «файлы уже загружены — повторно показывать окно смысла нет» —
        теперь при готовых ушах нажатие «Говорить» молча включает
        микрофон, без полосы «Готовлю уши…» каждый раз.
        """
        try:
            ve.ENGINE.build(self.cfg)
            if ve.ENGINE.ears is None:
                raise RuntimeError("движок ушей не собрался")
            # полоса — только для НАСТОЯЩЕЙ подготовки (модель не готова:
            # первый запуск или качается/загружается с диска)
            need_strip = not bool(ve.ENGINE.ears.ready)
            if need_strip:
                self._dl_emit("start", title="Уши Ной", p=0.0,
                              note="Готовлю уши (faster-whisper; в первый "
                                   "раз скачается модель — это один раз)…")
            self._listener = voicemod.Listener(
                on_text=self.voice_text.emit,
                on_partial=self.voice_partial.emit,
                on_error=lambda e: self.voice_error.emit(str(e)),
                # v0.30.0: ИМЯ устройства — главный ключ (индексы PortAudio
                # переезжают); индекс как запасной.
                input_device=(self._selected_input_device_name()
                              or self._selected_input_device())
                if hasattr(self, "cmb_audio_in") else
                self.cfg.get("ui", {}).get("audio_input_device_name")
                or self.cfg.get("ui", {}).get("audio_input_device"))
            self._listener.start()
            if need_strip:
                self._dl_emit("done", note="Уши готовы — можно говорить.")
            QTimer.singleShot(0, lambda: self._speak_state(True))
        except Exception as e:
            self._dl_emit("error", note=f"Голосовой ввод не запустился: {e}")
            log.warning("Голосовой ввод не запустился: %s", e)
            self.voice_error.emit(str(e))
            QTimer.singleShot(0, lambda: self._speak_state(False))
        finally:
            self._voice_setup_busy = False

    def _voice_final(self, text: str) -> None:
        """Финальная фраза (пришла сигналом из аудио-потока)."""
        text = (text or "").strip()
        # режим рации: одна фраза за нажатие — микрофон глохнет сам
        if self._listener is not None and self._listener.listening:
            self._listener.stop()
        self._speak_state(False)
        if not text:
            return
        self.input.setText(text)
        # v0.30.0: канал «voice» — ответ на голосовой вопрос озвучивается
        self._send(channel="voice")

    def _voice_partial_gui(self, text: str) -> None:
        self.input.setPlaceholderText(f"🎤 {text}")

    def _voice_error_gui(self, text: str) -> None:
        # v0.9.17: голосовые ошибки/замечания — в чёрный ящик и авто-поддержку
        msg_s = str(text or "")[:300]
        low = msg_s.lower()
        is_err = any(k in low for k in (
            "ошиб", "сбой", "не удал", "fail", "error", "exception",
            "отсутств", "не найден", "not found", "timeout", "нет микрофон",
        ))
        try:
            if is_err:
                journal.error("голос", "ошибка голосовой подсистемы", msg_s)
            else:
                journal.log("панель", "голос: " + msg_s[:200])
        except Exception:
            pass
        self._speak_state(False)
        self._toast(APP_NAME, f"Голос: {text}", 6000)

    def _build_dl_strip(self) -> QFrame:
        """Полоса загрузки под шапкой: заголовок + полоска + счётчик МБ."""
        fr = QFrame()
        fr.setObjectName("dlStrip")
        fr.setStyleSheet(
            "QFrame#dlStrip { background: rgba(6,182,212,0.14); "
            "border-bottom: 1px solid rgba(56,189,248,0.32); }")
        h = QHBoxLayout(fr)
        h.setContentsMargins(16, 7, 16, 7)
        h.setSpacing(10)
        self.dl_icon = QLabel("⬇")
        self.dl_icon.setStyleSheet(
            "font-size: 15px; background: transparent; border: none;")
        self.dl_title = QLabel("Загрузка…")
        self.dl_title.setStyleSheet(
            f"font-weight: 600; color: {TEXT1}; background: transparent; "
            "border: none;")
        self.dl_bar = QProgressBar()
        self.dl_bar.setRange(0, 100)
        self.dl_bar.setValue(0)
        self.dl_bar.setTextVisible(False)
        self.dl_bar.setFixedHeight(10)
        self.dl_note = QLabel("")
        self.dl_note.setStyleSheet(
            f"color: {TEXT2}; background: transparent; border: none;")
        h.addWidget(self.dl_icon)
        h.addWidget(self.dl_title)
        h.addWidget(self.dl_bar, 1)
        h.addWidget(self.dl_note)
        fr.hide()
        self.dl_strip = fr
        self._dl_hide_timer = QTimer(self)
        self._dl_hide_timer.setSingleShot(True)
        self._dl_hide_timer.timeout.connect(fr.hide)
        return fr

    def _dl_emit(self, kind: str, title: str = "", p=None,
                 note: str = "") -> None:
        """Единая точка «сообщить о загрузке» — из любого потока.

        kind: start | progress | done | error; p — доля 0..1 (None/−1 —
        «сколько займёт неизвестно», полоска становится «занятой»).
        Прогресс троттлится (0,25 с), чтобы не забить очередь событий.
        """
        try:
            if kind == "progress":
                now = time.monotonic()
                if now - self._dl_last < 0.25:
                    return
                self._dl_last = now
            # kind == "log" не троттлится: это редкие честные строки установщика
            # (причины ошибок!), гасить их как «шторм прогресса» нельзя
            if kind == "error":
                # v0.9.17: любая ошибка загрузки — в чёрный ящик (кроме тех,
                # что уже записал dlman/studio — тут дубликаты не страшны:
                # журнал важнее чистоты)
                journal.error("панель", "ошибка загрузки", str(note)[:200])
            self.dl_event.emit({"kind": str(kind), "title": str(title),
                                "p": p, "note": str(note)})
        except Exception:
            pass

    def _dl_event_gui(self, ev: dict) -> None:
        """Показ загрузки: полоска + баннер + честная история в чате.

        v0.9.18: появился kind="log" — строки установщика (pip: Collecting…
        / Причина: … / Проверки пройдены) теперь попадают И В ЧАТ, а не
        только в одну строку полосы. Отчёт хозяина: «причина не вышла
        в диалоге» — причина писалась только в полосу и затиралась
        следующей строкой; чат её не видел никогда."""
        kind = str(ev.get("kind", ""))
        title = str(ev.get("title", ""))
        note = str(ev.get("note", ""))
        p = ev.get("p")
        strip = getattr(self, "dl_strip", None)
        if strip is None:
            return
        if kind == "start":
            if title:
                self.dl_title.setText(title)
            self.dl_icon.setText("⬇")
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(0)
            self.dl_note.setText(note)
            strip.show()
            self._dl_hide_timer.stop()
            if note:
                self._append_bubble("noah", f"⬇ {note}")
            if title != "Ной запускается":
                self._show_banner("Ной — загрузка", note or title, 7000)
        elif kind == "progress":
            try:
                pv = float(p)
            except (TypeError, ValueError):
                pv = -1.0
            if pv < 0:
                self.dl_bar.setRange(0, 0)      # размер неизвестен — «занята»
            else:
                self.dl_bar.setRange(0, 100)
                self.dl_bar.setValue(max(0, min(100, int(pv * 100))))
            if note:
                self.dl_note.setText(note)
        elif kind == "log":
            # v0.9.18: строка установщика — в полосу И В ЧАТ (без троттлинга).
            # Так «Причина: …» и «Полный журнал: …» видны в диалоге даже
            # если полоса уже закрыта, и история остаётся в чате.
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", "🛠 " + note)
        elif kind == "done":
            self.dl_icon.setText("✔")
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(100)
            if title:
                self.dl_title.setText(title)
            elif self.dl_title.text() == "Ной запускается":
                self.dl_title.setText("Ной готов")
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", f"✔ {note}")
            if getattr(self, "_banner", None) is not None and self._banner_title.text() == "Ной — загрузка":
                self._banner.hide()
            self._dl_hide_timer.start(2200 if self.dl_title.text() == "Ной готов" else 6000)
        elif kind == "error":
            self.dl_icon.setText("✖")
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", f"✖ {note}")
            if getattr(self, "_banner", None) is not None and self._banner_title.text() == "Ной — загрузка":
                self._banner.hide()
            self._dl_hide_timer.start(12000)

    def _fill_voice_combo(self) -> None:
        """Голоса рта Ной — Blue TTS v3 (v0.36.4: движок один).

        Kokoro удалён из проекта полностью, поэтому список голосов больше
        не зависит от «движка»: всегда 15 голосов Blue TTS v3. Старый
        голос Kokoro в config.json (sveta/dima/…) просто не находится в
        списке — панель честно встаёт на голос по умолчанию.
        """
        voices = getattr(ve, "BLUE_VOICES", {})
        default = str(getattr(ve, "DEFAULT_BLUE_VOICE", "maya") or "maya")
        self._voice_ids = []
        self.cmb_voice.blockSignals(True)
        self.cmb_voice.clear()
        for vid, info in voices.items():
            self.cmb_voice.addItem(info["label"])
            self._voice_ids.append(vid)
        saved = str(self.cfg.get("voice", {}).get("tts_voice", default)
                    or default).strip().lower()
        if saved in self._voice_ids:
            self.cmb_voice.setCurrentIndex(self._voice_ids.index(saved))
        self.cmb_voice.blockSignals(False)
        try:
            self.cmb_voice.currentIndexChanged.connect(self._voice_changed)
        except Exception:
            pass

    def _voice_changed(self, idx: int) -> None:
        """Смена голоса: сохраняем, применяем к следующим фразам и
        ПРЕДЗАГРУЗКА голосового model для нового голоса.

        v0.30.1 «Голос 部分 работает» (#5): раньше ensure_async() качал
        ТОЛЬКО стартовый голос (dmitri). При переключении на irina/ruslan/
        denis первая фраза падала в ensure() ВНУТРИ блокировки синтеза —
        либо качала 63 МБ под блоком (длинная пауза), либо качок падал
        (не доступен) и голос молчал. Теперь смена голоса СРАЗУ запускает
        фоновую докачку нового голоса — «Послушать» работает сразу.
        """
        ids = getattr(self, "_voice_ids", [])
        if not (0 <= idx < len(ids)):
            return
        vid = ids[idx]
        self.cfg.setdefault("voice", {})["tts_voice"] = vid
        _prof_v = self.cfg.setdefault("profiles", {})
        _act_v = str(_prof_v.get("active") or getattr(self, "_profile_v", "default") or "default")
        _prof_v.setdefault("data", {}).setdefault(_act_v, {})["tts_voice"] = vid
        try:
            cfgmod.save(self.cfg)
        except Exception:
            pass
        # панель — отдельный процесс (режим исходников): её движок — здесь
        try:
            if ve.ENGINE.mouth is not None:
                ve.ENGINE.mouth.set_voice(vid)
                # v0.30.1: фоновая докачка нового голоса — готов к первой
                # фразе без внезапной паузы/ошибки (см. #5)
                ve.ENGINE.mouth.ensure_async()
        except Exception:
            pass
        if self.speaker is not None:
            self.speaker.voice_name = vid
        self._update_voice_status()

    def _update_voice_status(self) -> None:
        """Честный статус голоса: что готово, что докачается, сколько памяти."""
        try:
            line = ve.ENGINE.status_line()
        except Exception:
            line = "движок речи ещё не собран"
        _is_blue = (isinstance(getattr(ve.ENGINE, "mouth", None), ve.BlueMouth)
                    if hasattr(ve, "BlueMouth") else False)
        if _is_blue:
            prov = getattr(ve.ENGINE.mouth, "_active_provider", "CPUExecutionProvider")
            if prov in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                extra = (f"Blue TTS v3 работает на видеокарте ({prov}, 44.1 кГц). "
                         "Голос применяется к следующим фразам.")
            else:
                extra = ("Blue TTS v3 работает на процессоре (ONNX Runtime int8, 44.1 кГц): "
                         "видеопамять остаётся мозгу. Голос применяется к следующим фразам.")
        else:
            extra = "Голос применяется к следующим фразам."
        # v0.30.0: телеметрия ушей в интерфейсе — сколько распознано и
        # сколько отброшено валидатором (кнопка «Говорить» в этом процессе;
        # телеметрия будилки идёт в журнал панели через voice.wake_status).
        try:
            st = ve.EARS_STATS
            extra += (f" Уши (кнопка «Говорить»): принято {st['accepted']}, "
                      f"отброшено {st['rejected']}.")
        except Exception:
            pass
        vcfg = self.cfg.get("voice", {}) if isinstance(self.cfg.get("voice"), dict) else {}
        stt_dev = str(vcfg.get("stt_device", "auto") or "auto")
        tts_dev = str(vcfg.get("tts_device", "auto") or "auto")
        wake = "будилка вкл" if bool(vcfg.get("wake_enabled", True)) \
            else "будилка выкл"
        extra += f" Устройства: уши={stt_dev}, речь={tts_dev}. {wake}."
        hwline = ""
        try:
            hwline = hwmod.voice_mode_line() + "."
        except Exception:
            pass
        self.lbl_voice_status.setText(f"{line}. {extra} {hwline}")

    def _selected_num_gpu(self) -> int:
        """Текущее значение brains.local.num_gpu из виджета (-1=авто, 0=CPU, N>0=слои)."""
        if not hasattr(self, "cmb_num_gpu"):
            return -1
        idx = self.cmb_num_gpu.currentIndex()
        txt = self.cmb_num_gpu.currentText().strip()
        if idx >= 0 and txt == self.cmb_num_gpu.itemText(idx):
            data = self.cmb_num_gpu.itemData(idx)
            if data is not None:
                return int(data)
        m = re.search(r"-?\d+", txt)
        if m:
            try:
                return max(-1, min(999, int(m.group(0))))
            except ValueError:
                return -1
        return -1

    def _apply_hw_status(self, line: str) -> None:
        if hasattr(self, "lbl_hw_status"):
            self.lbl_hw_status.setText(str(line or ""))
        if hasattr(self, "lbl_voice_status"):
            try:
                self._update_voice_status()
            except Exception:
                pass

    def _on_engine_setup_ready(self, msg: str) -> None:
        if hasattr(self, "btn_setup_prismml"):
            self.btn_setup_prismml.setEnabled(True)
            self.btn_setup_prismml.setText("Скачать PrismML")
        self._refresh_hw_status(force=False)
        self._toast(APP_NAME, str(msg or "Готово."), 7000)

    def _setup_prismml_clicked(self) -> None:
        if hasattr(self, "btn_setup_prismml"):
            self.btn_setup_prismml.setEnabled(False)
            self.btn_setup_prismml.setText("Качаю…")

        def _job():
            try:
                from noah.actions.models import models_setup_engine
                res = models_setup_engine(force=True)
            except Exception as exc:
                res = f"Ошибка установки PrismML: {exc}"
            self.engine_setup_ready.emit(res)

        threading.Thread(target=_job, daemon=True, name="noah-prismml-setup").start()

    def _refresh_hw_status(self, force: bool = False) -> None:
        """Обновить строку о текущем железе (GPU/VRAM/CPU/ускорители) в Настройках."""
        if not hasattr(self, "lbl_hw_status"):
            return
        if force:
            self.lbl_hw_status.setText("Проверяю видеокарту, VRAM и ускорители…")

            def _job():
                try:
                    line = hwmod.hardware_status_line(force=True)
                except Exception:
                    try:
                        line = hwmod.voice_mode_line()
                    except Exception:
                        line = "данные о железе недоступны"
                self.hw_status_ready.emit(line)

            threading.Thread(target=_job, daemon=True, name="noah-hw-refresh").start()
            return
        try:
            line = hwmod.hardware_status_line(force=False)
        except Exception:
            try:
                line = hwmod.voice_mode_line()
            except Exception:
                line = "данные о железе недоступны"
        self.lbl_hw_status.setText(line)

    def _voice_test(self) -> None:
        """«Послушать» — тестовая фраза выбранным голосом."""
        ids = getattr(self, "_voice_ids", [])
        idx = self.cmb_voice.currentIndex()
        vid = ids[idx] if 0 <= idx < len(ids) else str(
            getattr(ve, "DEFAULT_BLUE_VOICE", "maya") or "maya")
        self.speaker.voice_name = vid
        if hasattr(self, "cmb_audio_out"):
            self.speaker.output_device = self._selected_output_device()
        _vdict = getattr(ve, "BLUE_VOICES", {})
        label = _vdict.get(vid, {}).get("label", vid).split(" — ")[0]
        self.speaker.say(f"Привет! Голос {label} на связи. "
                         f"Напоминания и ответы теперь звучат ровно и чисто.",
                         force=True)

    def _voice_diag(self) -> None:
        """v0.30.0: «Диагностика» — окно диагностики голоса (check_voice.py).

        Запускается В ПОДПРОЦЕССЕ: окно диагностики живёт своей жизнью
        (живой уровень микрофона, кнопка прогона, отчёт в voice_report.txt),
        а панель при этом не блокируется. Скрипт сам подставит путь и
        запустится — импорт окна в процессе панели не нужен.
        """
        try:
            import shutil as _sh
            import subprocess
            import sys
            script = BASE_DIR / "check_voice.py"
            py_exe = (
                (_sh.which("python") or _sh.which("py") or _sh.which("python3") or "")
                if getattr(sys, "frozen", False)
                else sys.executable
            )
            if not script.is_file() or not py_exe:
                # Внутри собранного Noah.exe показываем быструю встроенную диагностику голоса
                try:
                    info = ve.ENGINE.status_line()
                except Exception:
                    info = "Голосовой движок инициализируется."
                self._toast(APP_NAME, f"Диагностика голоса: {info}", 7000)
                journal.log("панель", "голос: встроенная диагностика", info)
                return
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x08000000      # CREATE_NO_WINDOW
            try:
                subprocess.Popen([py_exe, str(script), "--gui"],
                                 cwd=str(BASE_DIR), **kwargs)
                journal.log("панель", "голос: диагностика запущена в окне")
            except Exception as e:
                self.voice_error.emit(f"Диагностика не запустилась: {e}")
        except Exception as e:                              # noqa: BLE001
            self.voice_error.emit(f"Диагностика не запустилась: {e}")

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
