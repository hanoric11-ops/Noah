"""Voice dictation and screen translation interactions."""
from __future__ import annotations

import logging

from noah import APP_NAME
from noah.ui.panel_helpers import _qicon
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtCore import QTimer
from noah import i18n as i18nmod
import threading
from noah import voice_engine as ve

log = logging.getLogger("noah.ui.panel")


class _PanelDictationMixin:
    """Capture dictated speech and translate visible screen content."""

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
        if getattr(self, "_dictation_start_pending", False):
            return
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

        if mgr.status()["state"] in {"recognizing", "delivering"}:
            self._toast(APP_NAME, "Предыдущая диктовка ещё распознаётся.", 3000)
            return
        self._dictation_start_pending = True

        def _prep_and_start() -> None:
            try:
                ve.ENGINE.build(self.cfg)
                st = mgr.start(target=target, input_device=self.cfg.get("ui", {}).get("audio_input_device"))
                if not st.get("ok"):
                    self.dictation_error.emit(str(st.get("error") or "Микрофон недоступен."))
            except Exception as exc:
                self.dictation_error.emit(f"Ошибка старта диктовки: {exc}")
            finally:
                self._dictation_start_pending = False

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
