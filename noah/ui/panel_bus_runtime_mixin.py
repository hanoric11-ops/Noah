"""Panel bus runtime feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

from PySide6.QtGui import (
    QFont, QIcon, QPixmap, QPainter, QColor, QRadialGradient, QShortcut,
    QKeySequence, QDesktopServices, QCursor, QPainterPath, QPen,
)

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)

from noah.ui import icons as _icons

from . import avatar_lib as alib

from noah import config as cfgmod

from noah import i18n as i18nmod

import json

from noah.ui.theme import (
    ACCENT,
    ACCENT_2,
    ACCENT_LIGHT,
    ACCENT_TEXT,
    BG0,
    BG1,
    BG2,
    BG3,
    BORDER,
    BORDER_STRONG,
    ERR_RED,
    OK_GREEN,
    QSS,
    TEXT0,
    TEXT1,
    TEXT2,
    WARN_AMBER,
    _QSS_TEMPLATE,
    make_qss,
)

from noah import supervisor as supervisor_mod

import threading

import time

from noah import voice_engine as ve

from noah import voice as voicemod

class _PanelBusRuntimeMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""








    def _fit_active_settings_tab(self, *_args) -> None:
        tabs = getattr(self, "_settings_tabs", None)
        if tabs is None:
            return
        cur = tabs.currentWidget()
        if isinstance(cur, _AdaptiveScrollArea):
            QTimer.singleShot(0, cur._fit_content_width)

    def _toggle_settings_simple(self, checked: bool) -> None:
        """v0.35.0 (чекап): простой режим — только основное."""
        self._settings_revealed = None
        for _w in getattr(self, "_settings_extra", []):
            _w.setVisible(not bool(checked))
        self._fit_active_settings_tab()

    def _mail_account_from_fields(self, previous: dict) -> dict:
        preset = self.cmb_email_preset.currentText().strip() or "yandex"
        address = self.ed_email_addr.text().strip()
        return {
            **previous,
            "id": previous.get("id") or address or preset,
            "preset": preset,
            "address": address,
            "password": self.ed_email_pass.text(),
            "imap_host": self.ed_email_imap.text().strip() or "imap.yandex.ru",
            "imap_port": self.sp_email_imap_port.value(),
            "smtp_host": self.ed_email_smtp.text().strip() or "smtp.yandex.ru",
            "smtp_port": self.sp_email_smtp_port.value(),
            "smtp_tls_mode": self.cmb_email_smtp_tls.currentData() or previous.get("smtp_tls_mode") or "auto",
            "use_ssl": self.cb_email_imap_ssl.isChecked(),
        }

    def _save_settings(self, silent: bool = False) -> None:
        # ФИКС v0.9.18: сохраняем В СВЕЖИЙ конфиг с диска — устаревшая копия
        # self.cfg затирала флаг wizard_done и прочие записи ядра (тот же
        # класс ошибки, что и в _remember_geometry)
        import copy as _copy
        cfg = cfgmod.load()
        prev_cfg = _copy.deepcopy(cfg)
        self.cfg = cfg
        # Фаза 5: имя и город хранятся в данных АКТИВНОГО профиля
        _prof = cfg.setdefault("profiles", {})
        _active = str(_prof.get("active") or "default")
        _entry = _prof.setdefault("data", {}).setdefault(_active, {})
        _entry["user_name"] = self.ed_user_name.text().strip()
        cfg["user_name"] = self.ed_user_name.text().strip()   # совместимость со старыми версиями
        _prof["ask_on_start"] = self.cb_ask_profile.isChecked()
        _prof["wizard_on_start"] = self.cb_wizard.isChecked()
        cfg["brains"]["local"]["provider"] = self.cmb_local_provider.currentText().strip() or "ollama"
        _exo_cfg = cfg.setdefault("brains", {}).setdefault("exo", {})
        _exo_cfg["enabled"] = self.cb_exo_enabled.isChecked()
        _exo_cfg["nodes"] = [
            node.strip().rstrip("/")
            for node in self.ed_exo_nodes.text().split(",")
            if node.strip()
        ]
        _exo_cfg["api_key"] = self.ed_exo_api_key.text().strip()
        cfg["brains"]["local"]["flavor"] = self.cmb_local_flavor.currentText().strip() or "auto"
        try:
            cfg["brains"]["vram_cap_gb"] = max(2.0, min(64.0, float(self.ed_vram_cap.text().replace(",", "."))))
        except ValueError:
            pass
        try:
            _sp = int(self.ed_selfdev_port.text())
            if 1024 <= _sp <= 65535:
                cfg["brains"]["local"]["selfdev_port"] = _sp
        except ValueError:
            pass
        cfg["brains"]["local"]["base_url"] = self.ed_base_url.text().strip() or "http://localhost:11434"
        model = self.cb_model.currentText().strip() or "auto"
        cfg["brains"]["local"]["preferred_model"] = model
        # v0.35.0 (чекап): llamacpp-провайдер (авто-модель без Ollama)
        # читает local.model — сохраняем оба ключа
        cfg["brains"]["local"]["model"] = model
        try:
            cfg["brains"]["local"]["num_ctx"] = int(self.ed_num_ctx.text())
        except ValueError:
            pass
        try:
            np_ = int(self.ed_num_predict.text())
            cfg["brains"]["local"]["num_predict"] = np_ if np_ > 0 else 3072
        except ValueError:
            pass
        if hasattr(self, "cmb_setup_profile"):
            cfg["brains"]["setup_profile"] = str(self.cmb_setup_profile.currentData() or "recommended")
        if hasattr(self, "ed_models_dir"):
            cfg["brains"]["models_dir"] = self.ed_models_dir.text().strip()
        cfg["brains"]["local"]["num_gpu"] = self._selected_num_gpu()
        cfg["brains"]["local"]["fast"] = self.cb_fast.isChecked()
        cfg["brains"]["cloud"]["enabled"] = self.cb_cloud_on.isChecked()
        cfg["brains"]["cloud"]["provider"] = self.cmb_provider.currentText()
        cfg["brains"]["cloud"]["api_key"] = self.ed_api_key.text().strip()
        cfg["brains"]["cloud"]["model"] = self.ed_cloud_model.text().strip()
        cfg["brains"]["route_mode"] = self.cmb_route.currentText()
        _hx = cfg.setdefault("helix", {})
        if hasattr(self, "cmb_helix_guardrails"):
            _gval = str(self.cmb_helix_guardrails.currentData() or "standard")
            _hx["guardrails_mode"] = _gval
            _hx["block_jailbreaks"] = (_gval != "off")
        if hasattr(self, "cmb_helix_switchyard"):
            _sval = str(self.cmb_helix_switchyard.currentData() or "off")
            _sw = _hx.setdefault("switchyard", {})
            if _sval == "off":
                _sw["enabled"] = False
            else:
                _sw["enabled"] = True
                _sw["strategy"] = _sval
        cfg["brains"]["specialists"] = {
            role: {
                "enabled": w["enabled"].isChecked(),
                "provider": w["provider"].currentText(),
                "api_key": w["key"].text().strip(),
                "model": w["model"].text().strip(),
                "base_url": w["base_url"].text().strip(),
            }
            for role, w in self._spec_widgets.items()
        }
        _mind = cfg.setdefault("mind", {})
        _mind["selfdev_mode"] = str(self.cmb_selfdev_mode.currentData() or "background_first")
        try:
            _mind["idle_wait_sec"] = max(15, int(self.ed_selfdev_idle.text()))
        except ValueError:
            pass
        _usage = _mind.setdefault("usage_patterns", {})
        if not isinstance(_usage, dict):
            _usage = {}
            _mind["usage_patterns"] = _usage
        _usage.update({
            "enabled": self.cb_usage_enabled.isChecked(),
            "paused": self.cb_usage_paused.isChecked(),
            "monitor_os_apps": self.cb_usage_monitor_apps.isChecked(),
            "idle_after_seconds": self.sp_usage_idle.value(),
            "retention_days": self.sp_usage_retention.value(),
        })
        try:
            from noah.selfdev_protocol import normalise_app_exclusions
            _usage["excluded_apps"] = list(normalise_app_exclusions(
                self.ed_usage_excluded_apps.text().split(",")
            ))
        except Exception:
            _usage["excluded_apps"] = []
        _em = cfg.setdefault("email", {})
        _em["enabled"] = self.cb_email_on.isChecked()
        fields = self._mail_account_from_fields({})
        _em.update({k: v for k, v in fields.items() if k != "id"})
        if hasattr(self, "_email_accounts_data"):
            cur_idx = self.cmb_email_accounts.currentData()
            if not isinstance(cur_idx, int) or not 0 <= cur_idx < len(self._email_accounts_data):
                cur_idx = next((i for i, a in enumerate(self._email_accounts_data)
                                if fields["address"] and str(a.get("address") or "").lower() == fields["address"].lower()), None)
            if cur_idx is not None:
                self._email_accounts_data[cur_idx] = self._mail_account_from_fields(self._email_accounts_data[cur_idx])
            elif fields["address"] or fields["password"]:
                self._email_accounts_data.append(fields)
            _em["accounts"] = [dict(a) for a in self._email_accounts_data if a.get("address") or a.get("password")]
            selected = self._email_accounts_data[cur_idx] if cur_idx is not None else fields
            _em["active_account"] = selected["id"] if selected.get("address") or selected.get("password") else ""
            if hasattr(self, "cmb_email_accounts") and isinstance(cur_idx, int) and 0 <= cur_idx < len(self._email_accounts_data):
                self.cmb_email_accounts.setItemText(cur_idx, f"[{_em['preset']}] {_em['address'] or '(новый ящик)'}")
        _sec = cfg.setdefault("security", {})
        _vt = _sec.setdefault("virustotal", {})
        _vt["api_key"] = self.ed_vt_key.text().strip()
        if hasattr(self, "cb_auto_adapt"):
            _aa_val = bool(self.cb_auto_adapt.isChecked())
            _prev_aa = bool(_sec.get("auto_adapt_whitelist", True))
            _sec["auto_adapt_whitelist"] = _aa_val
            if _aa_val != _prev_aa:
                try:
                    supervisor_mod.set_auto_adapt_enabled(_aa_val, who="settings_save")
                except Exception:
                    pass
        if hasattr(self, "cb_allow_safe_sites"):
            _as_val = bool(self.cb_allow_safe_sites.isChecked())
            _prev_as = bool(_sec.get("allow_all_safe_sites", False))
            _sec["allow_all_safe_sites"] = _as_val
            if _as_val != _prev_as:
                try:
                    supervisor_mod.set_allow_all_safe_sites(_as_val, who="settings_save")
                except Exception:
                    pass
        try:
            supervisor_mod.adapt_whitelist_from_config(cfg, who="settings_save")
            self._refresh_hosts_ui()
        except Exception:
            pass
        cfg["actions"]["confirm_all"] = self.cb_confirm_all.isChecked()
        cfg["privacy"]["block_cloud_on_card_numbers"] = self.cb_privacy.isChecked()
        try:
            interval = max(5, int(self.ed_ss_interval.text()))
        except ValueError:
            interval = 20
        _ss = cfg.setdefault("screensense", {})
        if not isinstance(_ss, dict):
            _ss = {}
            cfg["screensense"] = _ss
        _ss.update({
            "enabled": self.cb_ss_on.isChecked(),
            "watch_interval_sec": interval,
            "vision_enabled": self.cb_vision_on.isChecked(),
            "vision_model": self.cb_vision_model.currentText().strip() or "auto",
        })
        cfg["ui"]["show_avatar"] = self.cb_avatar.isChecked()
        cfg["ui"]["avatar_pin_pos"] = self.cb_avatar_pin.isChecked()
        _sel_avatar = str(self.cmb_avatar_style.currentData() or "android")
        cfg["ui"]["avatar_style"] = _sel_avatar
        if hasattr(self, "cmb_avatar_renderer"):
            cfg["ui"]["avatar_renderer"] = str(self.cmb_avatar_renderer.currentData() or "auto")
        if hasattr(self, "avp_size_slider"):
            cfg["ui"]["avatar_size"] = int(self.avp_size_slider.value())
        if hasattr(self, "avp_cam_cmb"):
            cfg["ui"]["avatar_camera"] = str(self.avp_cam_cmb.currentData() or "portrait")
        _sel_lang = i18nmod.normalize_lang(
            str(self.cmb_ui_lang.currentData() or "ru")
            if hasattr(self, "cmb_ui_lang") else "ru"
        )
        cfg["ui"]["language"] = _sel_lang
        _entry["avatar_style"] = _sel_avatar
        _entry["language"] = _sel_lang
        cfg["ui"]["close_to_tray"] = self.cb_tray.isChecked()
        if hasattr(self, "cb_island"):
            cfg["ui"]["island_enabled"] = self.cb_island.isChecked()
        if hasattr(self, "cb_island_minimal"):
            cfg["ui"]["island_minimal"] = self.cb_island_minimal.isChecked()
        if hasattr(self, "cb_island_pet"):
            cfg["ui"]["island_pet"] = self.cb_island_pet.isChecked()
            if self.island is not None:
                self.island.model.set_pet_enabled(bool(cfg["ui"]["island_pet"]))
                self.island.refresh_display()
        if hasattr(self, "cb_island_fs_hide"):
            cfg["ui"]["island_auto_hide_fs"] = self.cb_island_fs_hide.isChecked()
        if hasattr(self, "cmb_island_screen"):
            cfg["ui"]["island_screen_mode"] = str(self.cmb_island_screen.currentData() or "primary")
        if hasattr(self, "cb_weather_auto"):
            cfg["ui"]["home_weather_auto"] = self.cb_weather_auto.isChecked()
        if hasattr(self, "cb_companion_life"):
            cfg.setdefault("companion_life", {})["enabled"] = self.cb_companion_life.isChecked()
        if hasattr(self, "cb_proactive_followups"):
            cfg.setdefault("companion_life", {})["proactive_chat_followups"] = self.cb_proactive_followups.isChecked()
        if hasattr(self, "cb_proactive_avatar"):
            _pa = self.cb_proactive_avatar.isChecked()
            cfg.setdefault("companion_life", {})["proactive_avatar_initiative"] = _pa
            if self.avatar is not None and hasattr(self.avatar, "set_proactive_initiative"):
                self.avatar.set_proactive_initiative(_pa)
        cfg["ui"]["cursor_glow"] = self.cb_glow.isChecked()
        if hasattr(self, "cb_aurora_motion"):
            cfg["ui"]["aurora_motion"] = self.cb_aurora_motion.isChecked()
        if hasattr(self, "sl_aurora_artwork"):
            cfg["ui"]["aurora_artwork"] = self.sl_aurora_artwork.value()
        cfg["ui"]["notify_bubble"] = self.cb_bubble.isChecked()
        # v0.9.4: голос — рот и уши (применяем сразу, без перезапуска)
        cfg["ui"]["voice_reminders"] = self.cb_voice_rem.isChecked()
        cfg["ui"]["voice_input"] = self.cb_voice_in.isChecked()
        # v0.30.5: полный набор настроек голоса и ушей
        _v = cfg.setdefault("voice", {})
        # v0.36.4: движок один — всегда bluetts (в config.json больше не
        # остаётся «kokoro», даже если он был сохранён раньше)
        _v["tts_engine"] = "bluetts"
        _v["wake_enabled"] = self.cb_wake.isChecked()
        _v["wake_word"] = self.ed_wake_word.text().strip() or "ной"
        try:
            _v["silence_finish_s"] = max(0.5, float(self.ed_silence.text()))
        except ValueError:
            pass
        try:
            _v["followup_s"] = max(0.0, min(60.0, float(self.ed_followup.text())))
        except ValueError:
            pass
        _v["stt_model"] = self.cmb_stt_model.currentText().strip() or "auto"
        _v["stt_device"] = str(self.cmb_stt_device.currentData() or "auto")
        _v["tts_device"] = str(self.cmb_tts_device.currentData() or "auto")
        _v["stt_gigaam"] = self.cb_stt_gigaam.isChecked()
        _v["language"] = _sel_lang
        if hasattr(self, "cb_speaches_on"):
            _sp_prev = _v.get("speaches") if isinstance(_v.get("speaches"), dict) else {}
            _v["speaches"] = {
                "enabled": self.cb_speaches_on.isChecked(),
                "base_url": self.ed_speaches_url.text().strip() or "http://127.0.0.1:8000",
                "api_key": str(_sp_prev.get("api_key") or ""),
                "tts_model": self.ed_speaches_model.text().strip() or "speaches-ai/Kokoro-82M-v1.0-ONNX",
                "tts_voice": self.ed_speaches_voice.text().strip() or "af_heart",
                "stt_model": str(_sp_prev.get("stt_model") or "Systran/faster-whisper-small"),
                "use_for_stt": bool(_sp_prev.get("use_for_stt", False)),
            }
        try:
            _v["app_volume"] = max(0.0, min(1.0, float(self.ed_app_vol.text())))
        except ValueError:
            pass
        try:
            _v["volume"] = max(0.0, min(1.0, float(self.ed_voice_vol.text())))
        except ValueError:
            pass
        try:
            _v["voice_speed"] = max(0.7, min(1.4, float(self.ed_voice_speed.text())))
        except ValueError:
            pass
        # Применяем громкость сразу
        if self.speaker is not None:
            try:
                self.speaker.volume = float(_v.get("volume", 1.0))
                self.speaker.app_volume = float(_v.get("app_volume", 1.0))
            except Exception:
                pass
        # Применяем движок речи и выбранные устройства (GPU/CPU) сразу
        _mouth_reloaded = False
        try:
            if ve.ENGINE.ears is not None or ve.ENGINE.mouth is not None:
                _reconf = ve.ENGINE.reconfigure(cfg)
                _mouth_reloaded = bool(_reconf.get("mouth_changed"))
        except Exception:
            try:
                if ve.ENGINE.mouth is not None and hasattr(ve.ENGINE.mouth, "set_speed"):
                    ve.ENGINE.mouth.set_speed(float(_v.get("voice_speed", 1.0)))
            except Exception:
                pass
        # v0.36.4: выбранный голос — id голоса Blue TTS (voice.tts_voice)
        try:
            idx = self.cmb_voice.currentIndex()
            ids = getattr(self, "_voice_ids", [])
            if 0 <= idx < len(ids):
                cfg.setdefault("voice", {})["tts_voice"] = ids[idx]
                _entry["tts_voice"] = ids[idx]
                self.speaker.voice_name = ids[idx]
                if ve.ENGINE.mouth is not None:
                    ve.ENGINE.mouth.set_voice(ids[idx])
        except Exception:
            pass
        self._apply_ui_language(_sel_lang)
        self._update_voice_status()
        self._refresh_hw_status(force=False)
        self._update_storage_label()
        if _mouth_reloaded:
            try:
                QTimer.singleShot(1200, self._update_voice_status)
            except Exception:
                pass
        if self.speaker is not None:
            # v0.30.0 ФИКС: раньше рот отключался ВСЕГДА, когда снималась
            # галочка «Озвучивать напоминания» — и голосовые ответы тоже
            # молчали. Галочка воротит ОЗВУЧИВАНИЕ напоминаний (проверка
            # отдельно в notify.show), а рот остаётся включенным, пока
            # не выключен сам голос (voice.engine = "off").
            self.speaker.enabled = (str(self.cfg.get("voice", {}).get("engine", "auto"))
                                    != "off")
        # v0.9.8: выбранные устройства вывода и микрофона (применяем сразу)
        try:
            cfg["ui"]["audio_output_device"] = self._selected_output_device()
            self.speaker.output_device = cfg["ui"]["audio_output_device"]
            cfg["ui"]["audio_input_device"] = self._selected_input_device()
            # v0.30.0: ИМЯ устройства — главный ключ (индексы PortAudio
            # переезжают при смене набора устройств). Имя уходит в конфиг,
            # и ядро берёт микрофон ПО ИМЕНИ для будилки.
            cfg["ui"]["audio_output_device_name"] = self._selected_output_device_name()
            cfg["ui"]["audio_input_device_name"] = self._selected_input_device_name()
        except Exception:
            pass
        if not self.cb_voice_in.isChecked() and self._listener is not None \
                and self._listener.listening:
            self._listener.stop()
            self._speak_state(False)
        # v0.9.0: масштаб интерфейса + проводник (индекс файлов)
        cfg["ui"]["scale"] = self.cmb_scale.currentData() or self._ui_scale
        cfg["files"] = {
            "index_enabled": self.cb_index.isChecked(),
            "index_roots": [p.strip() for p in self.ed_index_roots.text().split(",")
                            if p.strip()],
            "index_max_files": 0 if int((cfg.get("files", {}) or {}).get("index_max_files", 0) or 0) in (0, 40000, 80000)
                               else int((cfg.get("files", {}) or {}).get("index_max_files", 0)),
            "index_depth": int((cfg.get("files", {}) or {}).get("index_depth", 16) or 16),
            "index_exclude": (cfg.get("files", {}) or {}).get("index_exclude", []),
        }
        if hasattr(self, "cb_relay_on"):
            _rem = cfg.setdefault("remote", {})
            _rel = _rem.setdefault("relay", {})
            _rel["enabled"] = bool(self.cb_relay_on.isChecked())
            _rel["url"] = self.ed_relay_url.text().strip()
            _rel["secret"] = self.ed_relay_secret.text().strip()
            _rel["client_key"] = self.ed_relay_client_key.text().strip()
            _rel["node_id"] = self.ed_relay_node.text().strip() or "default"
        if hasattr(self, "cb_settings_simple"):
            cfg["ui"]["settings_simple"] = self.cb_settings_simple.isChecked()
        # A delayed save from another tab must not reactivate paused capture.
        if cfg["privacy"].get("pause_restore"):
            cfg["voice"]["wake_enabled"] = False
            cfg["ui"]["voice_input"] = False
            cfg["screensense"]["enabled"] = False
        cfg_changed = (cfg != prev_cfg)
        if cfg_changed:
            cfgmod.save(cfg)
            self.bus.send({"type": "config.updated"})
        elif silent:
            return
        _pd = cfg.get("profiles", {}).get("data", {}).get(_active, {})
        _nm = str(_pd.get("user_name") or "")
        self.hero_title.setText(
            f"{greet_word()}{', ' + _nm if _nm else ''}")
        if getattr(self, "_sidebar_collapsed", False):
            self.profile_btn.setToolTip(f"Профиль: {self._profile_v}")
        else:
            self.profile_btn.setText(f"Профиль: {self._profile_v}")
        self._update_know_chips()
        # v0.9.0: масштаб применяем сразу (перезапуск не нужен).
        # v0.9.1: перерисовку оборачиваем в setUpdatesEnabled(False/True) —
        # хозяин жаловался, что после смены масштаба окно «зависало»:
        # теперь кадр пересобирается один раз, без промежуточных перерисовок.
        try:
            new_scale = int(cfg.get("ui", {}).get("scale", 100))
            if new_scale != self._ui_scale:
                self._ui_scale = new_scale
                self.setUpdatesEnabled(False)
                self.setStyleSheet(make_qss(new_scale))
                chat_panel = getattr(self, "_chat_panel", None)
                if chat_panel is not None:
                    self._reflow_aurora_chat_actions(chat_panel.width())
                    self._resize_aurora_composer()
                    self._refresh_attach_bar()
                titlebar = getattr(self, "titlebar", None)
                if titlebar is not None:
                    titlebar.set_aurora_landing(titlebar.utility_bar.isHidden())
                # v0.9.3: минимум окна растёт вместе с масштабом
                sc = max(0.8, float(new_scale) / 100.0)
                self.setMinimumSize(int(860 * sc), int(560 * sc))
                QApplication.processEvents()
                self.setUpdatesEnabled(True)
                self.update()
        except Exception:
            pass
        backdrop = getattr(self, "_aurora_backdrop", None)
        if backdrop is not None:
            backdrop.set_scene_strength(cfg.get("ui", {}).get("aurora_artwork", 100))
            backdrop.set_ambient_motion(bool(cfg.get("ui", {}).get("aurora_motion", True)))
        # свет у курсора — включается/выключается сразу, без перезапуска
        try:
            want_glow = bool(cfg.get("ui", {}).get("cursor_glow", True))
            if want_glow and self.glow is None:
                cw = self.centralWidget()
                if cw is not None:
                    self.glow = CursorGlow(cw)
                    self.glow.hide()
                    if self._glow_timer2 is None:
                        self._glow_timer2 = QTimer(self)
                        self._glow_timer2.setInterval(100)
                        self._glow_timer2.timeout.connect(self._glow_follow_cursor)
                    self._glow_timer2.start()
            elif not want_glow and self.glow is not None:
                if self._glow_timer2 is not None:
                    self._glow_timer2.stop()
                self.glow.hide()
                self.glow.deleteLater()
                self.glow = None
        except Exception:
            pass

        try:
            if hasattr(self, "cb_island"):
                self._show_island(bool(cfg.get("ui", {}).get("island_enabled", True)))
            if self.island is not None:
                ui_d = cfg.get("ui") or {}
                self.island.model.set_minimal_mode(bool(ui_d.get("island_minimal", False)))
                self.island.model.set_pet_enabled(bool(ui_d.get("island_pet", True)))
                self.island.model.auto_hide_fullscreen = bool(ui_d.get("island_auto_hide_fs", True))
                self.island.model.set_screen_mode(str(ui_d.get("island_screen_mode") or "primary"))
                self.island.place_default()
                self.island.refresh_display()
        except Exception:
            pass

        extra = ""
        modal = False
        try:
            from noah.actions.system import autostart_enabled, setup_autostart
            want = self.cb_autostart.isChecked()
            if want != autostart_enabled():
                res = setup_autostart(want)
                extra = f" Автозапуск: {res}"
                modal = not silent
        except Exception as e:
            extra = f" Автозапуск: не удалось изменить ({e})"
            modal = not silent
        if hasattr(self, "lbl_settings_saved"):
            self.lbl_settings_saved.setText(
                f"Сохранено автоматически в {time.strftime('%H:%M:%S')}." + extra)
        if modal:
            QMessageBox.information(self, "Ной", "Настройки сохранены и отправлены ядру." + extra)
        elif not silent:
            self._toast(APP_NAME, "Настройки сохранены и отправлены ядру." + extra, 4000)
        # v0.9.1: напоминания и архив сразу актуальны (без перезапуска)
        self.bus.send({"type": "reminders.list"})
        self.bus.send({"type": "notifications.list"})
