"""Panel avatar lifecycle feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from .avatar import Avatar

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

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from . import avatar_lib as alib

from noah import config as cfgmod

from noah import i18n as i18nmod

from noah import journal

import os

from noah import supervisor as supervisor_mod

import threading

from noah.ui import tooltips as ui_tooltips
import logging
log = logging.getLogger("noah.ui.panel")

class _PanelAvatarLifecycleMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _bubble_anchor(self) -> QPoint | None:
        """Точка экрана, у которой показывать облачко: аватар (если виден)
        или правый нижний угол экрана."""
        try:
            if self.avatar is not None and self.avatar.isVisible():
                return self.avatar.mapToGlobal(QPoint(self.avatar.width() - 1, 30))
        except Exception:
            pass
        return None

    def _avatar_style_changed(self, _idx: int) -> None:
        """v0.36.4: выбрать аватар из библиотеки Grab3D в реальности.

        Выбранная модель без файлов не притворяется рабочей: аватар
        остаётся прежним, а панель честно говорит «нажмите Установить».
        """
        style = str(self.cmb_avatar_style.currentData() or "android")
        if not alib.is_builtin(style) and not alib.style_ready(style):
            name = alib.MODELS.get(style, {}).get("name", style)
            self._toast(APP_NAME,
                        f"Модель «{name}» ещё не скачана — нажмите "
                        "«Установить выбранный аватар». Пока показываю прежний.",
                        8000)
            self._update_avatar_lib_label()
            return
        if self.avatar is not None:
            if not self.avatar.set_style(style):
                self._toast(APP_NAME,
                            f"Аватар «{style}» не готов — нужны спрайты, 3D-модель или "
                            "портрет. Нажмите «Установить выбранный аватар».", 8000)
                _cur = str(self.avatar._style)
                _idx2 = self.cmb_avatar_style.findData(_cur)
                if _idx2 >= 0:
                    self.cmb_avatar_style.blockSignals(True)
                    self.cmb_avatar_style.setCurrentIndex(_idx2)
                    self.cmb_avatar_style.blockSignals(False)
                return
        alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
        try:
            fresh = cfgmod.load()
            alib.bind_profile_avatar(fresh, getattr(self, "_profile_v", None), style)
            cfgmod.save(fresh)
        except Exception:
            pass
        try:
            alib.set_active(style)
        except Exception:
            pass
        self._update_avatar_lib_label()
        self._sync_avatar_preview()
        self._rebuild_avatar_gallery()

    def _avatar_renderer_changed(self, _idx: int) -> None:
        if not hasattr(self, "cmb_avatar_renderer"):
            return
        rend = str(self.cmb_avatar_renderer.currentData() or "auto").strip().lower()
        self.cfg.setdefault("ui", {})["avatar_renderer"] = rend
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_renderer"] = rend
            cfgmod.save(fresh)
        except Exception:
            pass
        if self.avatar is not None and hasattr(self.avatar, "set_renderer"):
            actual = self.avatar.set_renderer(rend)
            self._toast(APP_NAME, f"Рендер аватара: {actual} (выбрано {rend}).", 5000)
        if hasattr(self, "avp_rend_cmb"):
            ridx = self.avp_rend_cmb.findData(rend)
            if ridx >= 0:
                self.avp_rend_cmb.blockSignals(True)
                self.avp_rend_cmb.setCurrentIndex(ridx)
                self.avp_rend_cmb.blockSignals(False)
        self._sync_avatar_preview()
        self._update_avatar_lib_label()

    def _avatar_import_vrm(self) -> None:
        """Импортировать собственную 3D-модель (.vrm / .glb / .gltf / .obj / .fbx)."""
        try:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Импорт 3D-аватара (.vrm / .glb / .gltf / .obj)",
                str(Path.home()),
                "3D-аватары (*.vrm *.glb *.gltf *.obj *.fbx);;Все файлы (*)",
            )
        except Exception:
            path = ""
        if not path:
            return
        try:
            info = alib.register_custom(path)
            style = str(info["style"])
            alib.set_active(style)
            alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
            try:
                fresh = cfgmod.load()
                alib.bind_profile_avatar(fresh, getattr(self, "_profile_v", None), style)
                cfgmod.save(fresh)
            except Exception:
                pass
            self._refresh_avatar_combo(select_style=style)
            if self.avatar is not None:
                self.avatar.set_style(style)
            self._update_avatar_lib_label()
            self._sync_avatar_preview()
            self._rebuild_avatar_gallery()
            self._toast(APP_NAME, f"3D-модель «{style}» ({info['format'].upper()}) подключена к профилю.", 6000)
        except Exception as exc:
            self._toast(APP_NAME, f"Импорт модели не удался: {exc}", 7000)

    def _on_ui_lang_combo_changed(self) -> None:
        """Мгновенно применить выбранный язык интерфейса без ожидания таймера автосохранения."""
        if not hasattr(self, "cmb_ui_lang") or self.cmb_ui_lang is None:
            return
        code = i18nmod.normalize_lang(
            str(self.cmb_ui_lang.currentData() or "ru"), default="ru"
        )
        try:
            self.cfg.setdefault("ui", {})["language"] = code
        except Exception:
            pass
        if code != getattr(self, "_ui_lang", "ru"):
            self._apply_ui_language(code)

    def _apply_ui_language(self, lang: str) -> None:
        """Применить локализацию интерфейса (все 7 языков из STRINGS) на лету."""
        code = i18nmod.normalize_lang(lang, default="ru")
        self._ui_lang = code
        try:
            self.setWindowTitle(i18nmod.tr("app.title", code))
        except Exception:
            pass
        page_i18n_keys = {
            0: "nav.home",
            1: "nav.chat",
            2: "nav.remind",
            3: "nav.memory",
            4: "nav.tools",
            5: "nav.settings",
            6: "nav.journal",
            7: "nav.profiles",
            8: "nav.contacts",
            9: "nav.skills",
            10: "nav.projects",
            11: "nav.files",
            12: "nav.mind",
            13: "nav.studio",
            14: "nav.appgen",
            15: "nav.archmap",
            16: "nav.security",
            17: "nav.automation",
            18: "nav.search_agents",
            19: "nav.mind_pro",
            20: "nav.avatar",
            21: "nav.support",
        }
        for b in getattr(self, "nav_buttons", []) or []:
            try:
                pidx = int(b.property("page") or 0)
                hub_lbl = str(b.property("hub_label") or "")
                key = page_i18n_keys.get(pidx, "")
                lbl = hub_lbl if (code == "ru" and hub_lbl) else (i18nmod.tr(key, code) if key else hub_lbl)
                if lbl:
                    b.setProperty("label", lbl)
                    b.setToolTip(lbl)
                    if not getattr(self, "_sidebar_collapsed", False):
                        b.setText(lbl)
            except Exception:
                pass
        for sb in getattr(self, "_subtab_buttons", []) or []:
            try:
                pidx = int(sb.property("page") or 0)
                key = page_i18n_keys.get(pidx, "")
                lbl = i18nmod.tr(key, code) if key else ""
                if lbl:
                    sb.setText(lbl)
            except Exception:
                pass
        if hasattr(self, "stack") and self.stack is not None:
            for pidx, key in page_i18n_keys.items():
                if pidx == 0:
                    continue
                try:
                    pg = self.stack.widget(pidx)
                    if pg is not None:
                        cap = pg.findChild(QLabel, "page")
                        if cap is not None:
                            cap.setText(i18nmod.tr(key, code))
                except Exception:
                    pass
        if code == "ru":
            for g_lbl, g_txt in zip(getattr(self, "_nav_group_labels", []) or [],
                                    ("· НОЙ", "· ТВОРЧЕСТВО И ИНСТРУМЕНТЫ", "· СИСТЕМА")):
                try:
                    g_lbl.setText(g_txt)
                except Exception:
                    pass
        else:
            _group_keys = ("nav.group.noah", "nav.group.pro", "nav.group.system")
            for g_lbl, g_key in zip(getattr(self, "_nav_group_labels", []) or [], _group_keys):
                try:
                    g_lbl.setText(i18nmod.tr(g_key, code))
                except Exception:
                    pass
        if hasattr(self, "titlebar"):
            try:
                if hasattr(self.titlebar, "sub"):
                    self.titlebar.sub.setText(i18nmod.tr("title.sub", code))
                if hasattr(self.titlebar, "search"):
                    self.titlebar.search.setPlaceholderText(i18nmod.tr("title.search", code))
                if hasattr(self.titlebar, "guard_btn"):
                    _hn = len(supervisor_mod.get_allowed_hosts())
                    _gtxt = i18nmod.tr("guard.chip", code, n=_hn).replace("🛡", "").strip()
                    self.titlebar.guard_btn.setText(_gtxt)
                    self.titlebar.guard_btn.setToolTip(i18nmod.tr("guard.chip_tip", code))
            except Exception:
                pass
        if hasattr(self, "_side_speak") and self._side_speak is not None:
            try:
                if not getattr(self, "_sidebar_collapsed", False):
                    self._side_speak.setText(i18nmod.tr("btn.speak", code))
            except Exception:
                pass
        if hasattr(self, "input") and self.input is not None:
            try:
                self.input.setPlaceholderText(i18nmod.tr("chat.placeholder", code))
            except Exception:
                pass
        if hasattr(self, "send_btn") and self.send_btn is not None:
            try:
                self.send_btn.setText(i18nmod.tr("btn.send", code))
                self.send_btn.adjustSize()
            except Exception:
                pass
        if hasattr(self, "cancel_btn") and self.cancel_btn is not None:
            try:
                self.cancel_btn.setText(i18nmod.tr("btn.stop", code))
            except Exception:
                pass
        if hasattr(self, "_side_ears") and self._side_ears is not None:
            try:
                self._set_ears_state(bool(self.cfg.get("voice", {}).get("wake_enabled", True)))
            except Exception:
                pass
        if hasattr(self, "profile_btn") and self.profile_btn is not None:
            try:
                _ptip = i18nmod.tr("btn.profile_prefix", code, profile=self._profile_v).replace("👤", "").strip()
                self.profile_btn.setToolTip(_ptip)
                if not getattr(self, "_sidebar_collapsed", False):
                    self.profile_btn.setText(_ptip)
            except Exception:
                pass
        if hasattr(self, "_side_collapse_btn") and self._side_collapse_btn is not None:
            try:
                _c = bool(getattr(self, "_sidebar_collapsed", False))
                self._side_collapse_btn.setToolTip(
                    i18nmod.tr("side.expand" if _c else "side.collapse", code))
            except Exception:
                pass
        for wdg, key, kind in getattr(self, "_i18n_bindings", []) or []:
            if wdg is None or not key:
                continue
            try:
                val = i18nmod.tr(key, code)
                if kind == "placeholder" and hasattr(wdg, "setPlaceholderText"):
                    wdg.setPlaceholderText(val)
                elif kind == "tooltip" and hasattr(wdg, "setToolTip"):
                    wdg.setToolTip(val)
                elif kind == "title" and hasattr(wdg, "setTitle"):
                    wdg.setTitle(val)
                elif kind.startswith("tab:") and hasattr(wdg, "setTabText"):
                    _tidx = int(kind.split(":", 1)[1])
                    wdg.setTabText(_tidx, val)
                elif kind.startswith("combo:") and hasattr(wdg, "setItemText"):
                    _cidx = int(kind.split(":", 1)[1])
                    wdg.setItemText(_cidx, val)
                elif kind == "text" and hasattr(wdg, "setText"):
                    wdg.setText(val)
            except Exception:
                pass
        if hasattr(self, "cmb_teach_recipe") and self.cmb_teach_recipe is not None:
            try:
                from noah.teach_overlay import localized_recipe_title
                for _ri in range(self.cmb_teach_recipe.count()):
                    _rid = str(self.cmb_teach_recipe.itemData(_ri) or "")
                    if _rid:
                        self.cmb_teach_recipe.setItemText(_ri, localized_recipe_title(_rid, code))
            except Exception:
                pass
        if getattr(self, "island", None) is not None and hasattr(self.island, "set_language"):
            try:
                self.island.set_language(code)
            except Exception:
                pass
        if getattr(self, "_teach_overlay", None) is not None and hasattr(self._teach_overlay, "set_language"):
            try:
                self._teach_overlay.set_language(code)
            except Exception:
                pass
        if hasattr(self, "_last_status_state"):
            try:
                self._set_status(self._last_status_state)
            except Exception:
                pass
        if code == "ru":
            try:
                ui_tooltips.apply_panel_tooltips(self)
            except Exception:
                pass
        else:
            try:
                ui_tooltips.clear_auto_tooltips(self)
            except Exception:
                pass

    def _update_avatar_lib_label(self) -> None:
        """Строка о библиотеке: сколько моделей, что у выбранной есть."""
        try:
            style = str(self.cmb_avatar_style.currentData() or "android")
            ready, total = alib.installed_count()
            rend_mode = (
                self.avatar.renderer_mode()
                if (self.avatar is not None and hasattr(self.avatar, "renderer_mode"))
                else ("web3d" if alib.web3d_ready() else "qpainter")
            )
            if alib.is_builtin(style):
                desc = alib.MODELS.get(style, {}).get("desc", "")
                self.lbl_avatar_lib.setText(
                    f"Встроенный аватар ({style}): {desc} "
                    f"Рендер сейчас: {rend_mode}. В библиотеке {total} моделей, готово {ready}."
                )
                return
            m = alib.MODELS.get(style, {})
            parts = [f"{m.get('name', style)} — {m.get('desc', '')}".strip()]
            have = []
            if alib.portrait_ready(style):
                have.append("портрет")
            mp = alib.resolve_3d_model_path(style) or alib.model_path(style)
            if mp is not None:
                have.append(f"3D {mp.suffix.upper().lstrip('.')}")
            if alib.sprites_ready(style):
                have.append("спрайты состояний")
            parts.append("установлено: " + (", ".join(have) if have else "ничего"))
            parts.append(f"рендер: {rend_mode}")
            if m.get("license"):
                parts.append(f"лицензия {m.get('license', 'CC0 1.0')}")
            parts.append(f"в библиотеке {total} моделей, готово {ready}")
            self.lbl_avatar_lib.setText(". ".join(parts) + ".")
        except Exception:
            pass

    def _refresh_avatar_combo(self, select_style: str | None = None) -> None:
        """Обновить список моделей в выпадающем списке аватара (без « — не установлен» для готовых)."""
        if not hasattr(self, "cmb_avatar_style"):
            return
        cur = select_style or str(
            self.cmb_avatar_style.currentData()
            or self.cfg.get("ui", {}).get("avatar_style", "android")
        )
        self.cmb_avatar_style.blockSignals(True)
        try:
            self.cmb_avatar_style.clear()
            for _m in alib.list_models():
                _mark = "" if _m.get("ready") else " — не установлен"
                self.cmb_avatar_style.addItem(f"{_m['name']}{_mark}", _m["style"])
            idx = self.cmb_avatar_style.findData(cur)
            if idx >= 0:
                self.cmb_avatar_style.setCurrentIndex(idx)
        finally:
            self.cmb_avatar_style.blockSignals(False)

    def _avatar_install(self, explicit_style: str | None = None) -> None:
        """Скачать выбранную опциональную модель каталога (VRoid / Quaternius / Grab3D CC0).

        В фоновом потоке: 3D-модель, портрет и генерация спрайтов состояний;
        результат возвращается в Qt-поток строго через сигнал avatar_install_done.
        """
        style = str(explicit_style or self.cmb_avatar_style.currentData() or "android")
        if alib.is_builtin(style):
            self._toast(APP_NAME, "Встроенный 3D-персонаж уже готов — скачивание не требуется.",
                        5000)
            return
        is_os_model = style in alib.ONLINE_OPENSOURCE_MODELS
        if not is_os_model and not alib.is_grab3d_style(style):
            self._toast(APP_NAME, f"Модели «{style}» нет в каталоге для скачивания.", 6000)
            return
        spec = alib.MODELS.get(style, {})
        name = str(spec.get("name", style))
        lic = str(spec.get("license") or "CC0 1.0")
        self.btn_avatar_install.setEnabled(False)
        self.btn_avatar_install.setText("Скачиваю…")
        try:
            self._show_banner(
                APP_NAME,
                f"Аватар «{name}»: скачиваю 3D-модель ({lic})…",
                15000,
            )
        except Exception:
            pass

        def _worker() -> None:
            portrait_ok = False
            model_ok = False
            sprites_ok = False
            last_err = ""
            try:
                if is_os_model:
                    if not alib.model_ready(style):
                        try:
                            alib.download_model(
                                style,
                                on_done=lambda k, ok, note: None,
                            )
                        except Exception as _me:          # noqa: BLE001
                            last_err = f"{type(_me).__name__}: {_me}"
                    model_ok = alib.model_ready(style)
                    if model_ok and not alib.portrait_ready(style):
                        try:
                            alib.download_portrait(style)
                        except Exception:
                            pass
                    portrait_ok = alib.portrait_ready(style)
                else:
                    try:
                        alib.download_portrait(style)
                        portrait_ok = alib.portrait_ready(style)
                    except Exception as _pe:                  # noqa: BLE001
                        last_err = f"{type(_pe).__name__}: {_pe}"
                    if not alib.model_ready(style):
                        for variant in ("rigged", "light", "glb"):
                            try:
                                alib.download_model(style, variant,
                                                    only_variant=True,
                                                    on_done=lambda k, ok, note: None)
                                if alib.model_ready(style):
                                    model_ok = True
                                    break
                            except Exception as _me:          # noqa: BLE001
                                last_err = f"{type(_me).__name__}: {_me}"
                    else:
                        model_ok = True
                        if not alib.model_has_skeleton(style):
                            try:
                                alib.download_model(style, "rigged",
                                                    force=True, only_variant=True,
                                                    on_done=lambda k, ok, note: None)
                            except Exception as _me:          # noqa: BLE001
                                last_err = f"{type(_me).__name__}: {_me}"
                if model_ok:
                    try:
                        sprites_ok = alib.run_render_sprites(style=style)
                    except Exception:
                        sprites_ok = False
            except Exception as e:                        # noqa: BLE001
                last_err = f"{type(e).__name__}: {e}"
            self.avatar_install_done.emit(
                (style, name, portrait_ok, model_ok, sprites_ok, last_err)
            )

        threading.Thread(target=_worker, daemon=True,
                         name="avatar-install").start()

    def _avatar_install_done(self, style: str, name: str, portrait_ok: bool,
                             model_ok: bool, last_err: str) -> None:
        """Совместимая обёртка — переадресует итог установки аватара через Qt-сигнал."""
        self.avatar_install_done.emit(
            (style, name, portrait_ok, model_ok, bool(alib.sprites_ready(style)), last_err)
        )

    def _avatar_install_done_ui(self, payload: object) -> None:
        """Итог установки аватара — строго в GUI-потоке Qt."""
        try:
            style, name, portrait_ok, model_ok, sprites_ok, last_err = payload
        except Exception:
            return
        try:
            self.btn_avatar_install.setEnabled(True)
            self.btn_avatar_install.setText("Установить выбранный аватар")
        except Exception:
            pass
        if not (portrait_ok or model_ok):
            self._toast(APP_NAME,
                        f"Модель «{name}» не скачалась — проверьте интернет "
                        + (f"({last_err[:90]})" if last_err else ""), 9000)
            return
        try:
            alib.set_active(style)
        except Exception:
            pass
        try:
            fresh_cfg = cfgmod.load()
            fresh_cfg.setdefault("ui", {})["avatar_style"] = style
            alib.bind_profile_avatar(fresh_cfg, getattr(self, "_profile_v", None), style)
            cfgmod.save(fresh_cfg)
            self.cfg = fresh_cfg
        except Exception:
            self.cfg.setdefault("ui", {})["avatar_style"] = style
            alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
        self._refresh_avatar_combo(select_style=style)
        if self.avatar is not None:
            self.avatar.set_style(style)
        self._update_avatar_lib_label()
        self._sync_avatar_preview()
        self._rebuild_avatar_gallery()
        lic = str(alib.MODELS.get(style, {}).get("license") or "CC0 1.0")
        if sprites_ok:
            self._toast(APP_NAME,
                        f"Аватар «{name}» готов полностью: портрет, модель и "
                        f"спрайты состояний ({lic}).", 9000)
        else:
            why = ("портрет и 3D-модель" if (portrait_ok and model_ok)
                   else ("портрет (превью)" if portrait_ok else "3D-модель"))
            self._toast(APP_NAME,
                        f"Аватар «{name}» установлен ({lic}): {why}. Спрайты "
                        "состояний не сделаны — нужны trimesh и Pillow "
                        "(pip install trimesh Pillow).", 11000)

    def _format_storage_label(self) -> str:
        """Краткое описание папки/диска хранения моделей и доступного свободного места."""
        try:
            from noah import modelstore
            mdir = modelstore.models_dir()
            cands = modelstore.discover_storage_candidates()
            cur = next((c for c in cands if str(c.get("path")) == str(mdir)), None)
            if cur is None and cands:
                cur = next((c for c in cands if c.get("is_default")), cands[0])
            free_txt = f"{cur['free_gb']:.1f} ГБ свободно" if cur else ""
            drv_txt = f" · найдено дисков: {len(cands)}" if len(cands) > 1 else ""
            inst = modelstore.installed_models()
            vis_cnt = sum(
                1 for s in inst
                if getattr(modelstore.model(s.model_id), "role_hint", getattr(s, "role_hint", "main")) == "vision"
            )
            chat_cnt = len(inst) - vis_cnt
            return (
                f"Папка моделей: {mdir}"
                + (f" ({free_txt}{drv_txt})" if free_txt else "")
                + f"\nУстановлено GGUF: чат {chat_cnt}, зрение {vis_cnt}."
            )
        except Exception:
            return "Папка моделей: data/models"

    def _update_storage_label(self) -> None:
        if hasattr(self, "lbl_storage_dir"):
            self.lbl_storage_dir.setText(self._format_storage_label())

    def _maybe_start_autoprovision(self, manual: bool = False) -> None:
        """Автоматически проверить железо/диски и доустановить недостающие локальные модели."""
        if not manual and (
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")
        ):
            return
        if getattr(self, "_autoprovision_running", False):
            if manual:
                self._toast(APP_NAME, "Автоподбор и загрузка моделей уже идут в фоне.", 4000)
            return
        try:
            from noah import firstrun as _fr
            if not manual and not _fr.needs_auto_provision():
                self._update_storage_label()
                return
        except Exception:
            return
        self._autoprovision_running = True
        if hasattr(self, "btn_autoprovision"):
            self.btn_autoprovision.setEnabled(False)
            self.btn_autoprovision.setText("Идёт подбор…")
        self._dl_emit(
            "start",
            title="Настройка локального ИИ",
            p=0.0,
            note="Определяю диски, видеокарту и оптимальные локальные модели…",
        )

        def _prog(frac: float, note: str) -> None:
            self._dl_emit("progress", p=frac, note=note)

        def _done(res: dict) -> None:
            self.autoprovision_done.emit(res)

        try:
            from noah import firstrun as _fr
            th = _fr.auto_provision_async(progress=_prog, on_done=_done, force=manual)
            if th is None and not manual:
                self._autoprovision_running = False
                if hasattr(self, "btn_autoprovision"):
                    self.btn_autoprovision.setEnabled(True)
                    self.btn_autoprovision.setText("Подобрать и скачать всё")
                self._dl_emit("done", note="Автоподбор локальных моделей уже выполнен или идёт в ядре.")
        except Exception as exc:
            self.autoprovision_done.emit({"ok": False, "error": str(exc)})

    def _on_autoprovision_done(self, res: object) -> None:
        self._autoprovision_running = False
        if hasattr(self, "btn_autoprovision"):
            self.btn_autoprovision.setEnabled(True)
            self.btn_autoprovision.setText("Подобрать и скачать всё")
        data = res if isinstance(res, dict) else {}
        if data.get("skipped"):
            self._dl_emit("done", note="Локальные модели уже подбираются / готовы.")
            return
        try:
            self.cfg = cfgmod.load()
        except Exception:
            pass
        self._update_storage_label()
        self._refresh_hw_status(force=False)
        try:
            self._refresh_models()
        except Exception:
            pass
        if data.get("error"):
            err = str(data.get("error"))
            self._dl_emit("error", note=f"Автоподбор завершился с ошибкой: {err}")
            self._append_bubble("noah", f"⚠ Ошибка автоматической подготовки моделей: {err}")
            return
        chat_id = str(data.get("chat_model") or "")
        vis_id = str(data.get("vision_model") or "")
        mdir = str(data.get("models_dir") or "")
        errors = data.get("errors") or []
        parts = []
        if chat_id:
            parts.append(f"чат: {chat_id}")
        if vis_id:
            parts.append(f"зрение: {vis_id}")
        summary = ", ".join(parts) if parts else "готово"
        if errors:
            self._dl_emit("error", note=f"Подготовка завершена с замечаниями ({summary}): {errors[0]}")
            self._append_bubble(
                "noah",
                f"⚠ Локальный ИИ настроен частично ({summary}, папка {mdir}): {'; '.join(map(str, errors))}",
            )
        else:
            self._dl_emit("done", note=f"Локальный ИИ готов ({summary})")
            self._append_bubble(
                "noah",
                f"✔ Автонастройка завершена ({summary}). Модели сохранены в: {mdir}.",
            )
        # Синхронизируем виджеты настроек и ядро с новой конфигурацией (без лишнего автосохранения)
        try:
            loc = (self.cfg.get("brains") or {}).get("local") or {}
            if hasattr(self, "cmb_local_provider") and loc.get("provider"):
                self.cmb_local_provider.blockSignals(True)
                try:
                    self.cmb_local_provider.setCurrentText(str(loc.get("provider")))
                finally:
                    self.cmb_local_provider.blockSignals(False)
            _mval = str(loc.get("model") or loc.get("preferred_model") or "").strip()
            if hasattr(self, "cb_model") and _mval:
                self.cb_model.blockSignals(True)
                try:
                    idx = self.cb_model.findText(_mval)
                    if idx >= 0:
                        self.cb_model.setCurrentIndex(idx)
                    else:
                        self.cb_model.setCurrentText(_mval)
                finally:
                    self.cb_model.blockSignals(False)
            ss = self.cfg.get("screensense") or {}
            if hasattr(self, "cb_vision_model") and ss.get("vision_model"):
                self.cb_vision_model.blockSignals(True)
                try:
                    self.cb_vision_model.setCurrentText(str(ss.get("vision_model")))
                finally:
                    self.cb_vision_model.blockSignals(False)
            if hasattr(self, "_settings_autosave") and self._settings_autosave.isActive():
                self._settings_autosave.stop()
        except Exception:
            pass
        if data.get("installed"):
            self.bus.send({"type": "config.updated"})

    def _open_n8n_setup_dialog(self, detail: str = "") -> None:
        """Дружественное окно настройки n8n вместо красной ошибки при недоступном сервисе."""
        try:
            from noah.actions import n8n as _n8n_mod
        except Exception:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Подключение n8n")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        info = QLabel(
            str(detail or "").strip()
            or "Локальный сервис n8n сейчас не отвечает. Укажите адрес и API-ключ, "
               "либо запустите n8n (например: npx n8n или Docker)."
        )
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        cur_cfg = (cfgmod.load().get("n8n") or {})
        ed_url = QLineEdit(str(cur_cfg.get("base_url") or "http://127.0.0.1:5678"))
        ed_key = QLineEdit(str(cur_cfg.get("api_key") or ""))
        ed_key.setEchoMode(QLineEdit.Password)
        ed_key.setPlaceholderText("необязательно для локального n8n без авторизации")
        form.addRow("Адрес n8n (URL):", ed_url)
        form.addRow("API-ключ:", ed_key)
        lay.addLayout(form)
        status_lbl = QLabel("")
        status_lbl.setWordWrap(True)
        lay.addWidget(status_lbl)
        btns = QHBoxLayout()
        btn_test = QPushButton("Проверить и сохранить")
        btn_close = QPushButton("Закрыть")
        btn_close.setObjectName("ghost")
        btns.addStretch(1)
        btns.addWidget(btn_test)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        def _save_and_test() -> None:
            url = ed_url.text().strip() or "http://127.0.0.1:5678"
            key = ed_key.text().strip()
            saved = _n8n_mod.save_config(base_url=url, api_key=key)
            self.cfg = cfgmod.load()
            self.bus.send({"type": "config.updated"})
            alive = _n8n_mod._ping(saved)
            if alive:
                status_lbl.setText("✔ Подключено к n8n и сохранено.")
                self._toast(APP_NAME, "n8n подключён и сохранён.", 4000)
                dlg.accept()
                self.bus.send({"type": "quick.run", "name": "n8n", "args": {"action": "workflows"}})
            else:
                msg_txt = _n8n_mod._unavailable_message(saved)
                status_lbl.setText(f"Настройки сохранены. {msg_txt}")

        btn_test.clicked.connect(_save_and_test)
        btn_close.clicked.connect(dlg.reject)
        dlg.exec()

    def _speaker_started(self) -> None:
        try:
            self.voice_mouth_busy.emit(True)
        except Exception:
            pass
        self.bus.send({"type": "voice.mouth_start"})

    def _speaker_idle(self) -> None:
        try:
            self.voice_mouth_busy.emit(False)
        except Exception:
            pass
        self.bus.send({"type": "voice.mouth_end"})

    def _on_mouth_busy(self, busy: bool) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_speaking"):
            self.avatar.set_speaking(bool(busy))
            if busy and getattr(self.avatar, "emotion", "") == "neutral":
                if hasattr(self.avatar, "set_emotion"):
                    self.avatar.set_emotion("happy", duration_s=2.8)
        if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
            self.avatar.set_audio_beat(0.55 if busy else 0.0)
        if self.island is not None:
            try:
                self.island.model.set_speaking(bool(busy), 0.72 if busy else 0.0)
                self.island.refresh_display()
            except Exception:
                pass

    def _apply_teach_state(self, msg: dict) -> None:
        """Показать или обновить оверлей пошагового обучения Teach Me + живой фокус на UI."""
        try:
            active = bool(msg.get("active"))
            ov = getattr(self, "_teach_overlay", None)
            if not active:
                if getattr(self, "_teach_expanded_island", False) and self.island is not None:
                    self._teach_expanded_island = False
                    try:
                        if not self.island.model.pinned and hasattr(self.island, "_set_expanded"):
                            self.island._set_expanded(False)
                    except Exception:
                        pass
                if ov is not None:
                    ov.apply_state(msg)
                return
            lang = str(msg.get("lang") or getattr(self, "_ui_lang", "ru") or "ru")
            if ov is None:
                from noah.teach_overlay import create_spotlight_overlay
                ov = create_spotlight_overlay()
                ov.next_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "next", "lang": getattr(self, "_ui_lang", "ru")})
                )
                ov.prev_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "prev", "lang": getattr(self, "_ui_lang", "ru")})
                )
                ov.close_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "stop"})
                )
                self._teach_overlay = ov
            if hasattr(ov, "set_language"):
                ov.set_language(lang)

            cur = dict(msg.get("current") or {})
            step_id = str(cur.get("step_id") or "")
            hint = str(cur.get("target_hint") or "")
            island_tab = str(cur.get("island_tab") or "").strip()
            expand_island = bool(cur.get("expand_island"))

            def _global_rect(w):
                if w is None or not hasattr(w, "isVisible") or not w.isVisible():
                    return None
                try:
                    tl = w.mapToGlobal(QPoint(0, 0))
                    return [int(tl.x()), int(tl.y()), max(40, int(w.width())), max(32, int(w.height()))]
                except Exception:
                    return None

            if hint == "island" or expand_island or island_tab:
                if self.island is None:
                    self._show_island(True)
                isl = self.island
                if isl is not None:
                    try:
                        if island_tab and hasattr(isl, "set_active_tab"):
                            isl.set_active_tab(island_tab)
                        elif island_tab and hasattr(isl.model, "set_active_tab"):
                            isl.model.set_active_tab(island_tab)
                        if expand_island and not getattr(isl, "_expanded", False):
                            self._teach_expanded_island = True
                            if hasattr(isl, "_set_expanded"):
                                isl._set_expanded(True)
                        elif hasattr(isl, "refresh_display"):
                            isl.refresh_display()
                        isl.show()
                        isl.raise_()
                        live_r = _global_rect(isl)
                        if live_r is not None:
                            cur["rect"] = live_r
                    except Exception:
                        pass
            else:
                if getattr(self, "_teach_expanded_island", False) and self.island is not None:
                    self._teach_expanded_island = False
                    try:
                        if not self.island.model.pinned and hasattr(self.island, "_set_expanded"):
                            self.island._set_expanded(False)
                    except Exception:
                        pass
                if self.isVisible():
                    target_w = None
                    try:
                        if step_id == "chat" or hint == "chat_input":
                            self._switch_page(self.PAGE_CHAT)
                            target_w = getattr(self, "input", None)
                        elif step_id == "memory":
                            self._switch_page(self.PAGE_MEMORY)
                            target_w = getattr(self, "sidebar", None)
                        elif step_id in ("settings_island", "qr"):
                            self._switch_page(self.PAGE_SETTINGS)
                            if hasattr(self, "_settings_tabs") and self._settings_tabs is not None:
                                self._settings_tabs.setCurrentIndex(1)
                                target_w = self._settings_tabs
                        elif step_id in ("canvas", "kanban") and hasattr(self, "PAGE_AUTOMATION"):
                            self._switch_page(self.PAGE_AUTOMATION)
                            target_w = getattr(self, "stack", None)
                        elif hint == "sidebar":
                            target_w = getattr(self, "sidebar", None)
                        elif hint == "center":
                            target_w = getattr(self, "stack", None)
                    except Exception:
                        target_w = None
                    live_r = _global_rect(target_w)
                    if live_r is not None:
                        cur["rect"] = live_r

            msg_for_ov = dict(msg)
            msg_for_ov["lang"] = lang
            msg_for_ov["current"] = cur
            ov.apply_state(msg_for_ov)
            try:
                ov.raise_()
            except Exception:
                pass
        except Exception as exc:
            log.debug("teach overlay error: %s", exc)

    def _speaker_emotion(self, emotion: str) -> None:
        try:
            self.voice_avatar_emotion.emit(str(emotion or "neutral"))
        except Exception:
            pass

    def _on_avatar_emotion_gui(self, emotion: str) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_emotion"):
            self.avatar.set_emotion(str(emotion or "neutral"), duration_s=3.5)

    def _refresh_persona_combo(self, items: list | None = None,
                               active: str | None = None) -> None:
        if not hasattr(self, "cmb_persona"):
            return
        if items is None or active is None:
            try:
                from noah import personas as _personas_mod
                items = _personas_mod.list_personas()
                active = _personas_mod.active_slug()
            except Exception:
                items = items or []
                active = active or ""
        self.cmb_persona.blockSignals(True)
        try:
            self.cmb_persona.clear()
            self.cmb_persona.addItem("По умолчанию (обычный Ной)", "")
            for it in items:
                slug = str(it.get("slug") or "")
                name = str(it.get("name") or slug)
                if slug:
                    self.cmb_persona.addItem(name, slug)
            idx = self.cmb_persona.findData(str(active or ""))
            self.cmb_persona.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cmb_persona.blockSignals(False)

    def _persona_changed(self, _idx: int) -> None:
        if not hasattr(self, "cmb_persona"):
            return
        slug = str(self.cmb_persona.currentData() or "").strip()
        if slug:
            self.bus.send({"type": "persona.set", "slug": slug})
        else:
            self.bus.send({"type": "persona.off"})

    def _persona_import(self) -> None:
        try:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Импорт карточки персонажа",
                str(Path.home()),
                "Карточки персонажей (*.json *.png);;Все файлы (*)",
            )
        except Exception:
            path = ""
        if path:
            self.bus.send({"type": "persona.import", "path": path})

    def _persona_off(self) -> None:
        self.bus.send({"type": "persona.off"})

    def _samurai_install(self) -> None:
        """Совместимость: старое имя кнопки — установка выбранной модели."""
        self._avatar_install()

    def _show_avatar(self, show: bool) -> None:
        # Гарантия одного окна-аватара на экране (чистим любые осиротевшие копии)
        try:
            for w in list(QApplication.topLevelWidgets()):
                if isinstance(w, Avatar) and w is not self.avatar:
                    w.hide()
                    w.close()
                    w.deleteLater()
        except Exception:
            pass
        if show and self.avatar is None:
            size = int(self.cfg.get("ui", {}).get("avatar_size", 150))
            fps = int(self.cfg.get("ui", {}).get("avatar_fps", 20))
            rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto")
            cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait")
            roam = bool(self.cfg.get("ui", {}).get("avatar_roaming", True))
            perch = bool(self.cfg.get("ui", {}).get("avatar_perch", True))
            _cfg_style = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
            self.avatar = Avatar(
                size=size,
                fps=fps,
                renderer=rend,
                camera_mode=cam,
                roaming=roam,
                perching=perch,
                style=_cfg_style,
            )
            if self.avatar._style != _cfg_style and (not alib.is_builtin(_cfg_style) or _cfg_style != "android"):
                try:
                    from noah import journal
                    journal.log("аватар",
                                f"аватар «{_cfg_style}» в конфиге, но файлов "
                                "нет (ни портрета, ни спрайтов) — оставляю "
                                "встроенного андроида")
                except Exception:
                    pass
            self.avatar.openPanelRequested.connect(self._raise_panel)
            self.avatar.openGalleryRequested.connect(lambda: (self._raise_panel(), self._switch_page(self.PAGE_AVATAR)))
            self.avatar.sizeChanged.connect(self._on_avatar_size_changed)
            self.avatar.cameraModeChanged.connect(self._on_avatar_camera_changed)
            self.avatar.roamingChanged.connect(self._on_avatar_roaming_toggled)
            if hasattr(self.avatar, "perchingChanged"):
                self.avatar.perchingChanged.connect(self._on_avatar_perching_toggled)
            if hasattr(self.avatar, "proactiveClicked"):
                self.avatar.proactiveClicked.connect(self._on_avatar_proactive_clicked)
            if hasattr(self.avatar, "set_proactive_initiative"):
                _pa = bool((self.cfg.get("companion_life") or {}).get("proactive_avatar_initiative", True))
                self.avatar.set_proactive_initiative(_pa)
            if getattr(self, "_mood_snapshot", None) and hasattr(self.avatar, "set_mood"):
                self.avatar.set_mood(str(self._mood_snapshot.get("mood") or "calm"))
            self.avatar.hideRequested.connect(self.avatar.hide)
            self.avatar.quitRequested.connect(self._quit_app)
            self.avatar.place_default()
            self.avatar.show()
        elif not show and self.avatar is not None:
            try:
                self.avatar.shutdown_web3d()
            except Exception:
                pass
            self.avatar.close()
            self.avatar = None
        if hasattr(self, "avp_cb_show"):
            self.avp_cb_show.blockSignals(True)
            self.avp_cb_show.setChecked(bool(show))
            self.avp_cb_show.blockSignals(False)

    def _show_island(self, show: bool) -> None:
        """Показать или скрыть плавающий Островок Ноя сверху экрана."""
        try:
            if show and self.island is None:
                from noah.ui.island import create_island_widget
                isl = create_island_widget()
                isl.open_panel_requested.connect(self._raise_panel)
                if hasattr(isl, "chat_focus_requested"):
                    isl.chat_focus_requested.connect(self._focus_chat_from_island)
                isl.mic_toggle_requested.connect(self._ears_clicked)
                isl.media_command_requested.connect(
                    lambda cmd: self.bus.send({"type": "home.action", "action": "media", "command": cmd})
                )
                isl.reminder_done_requested.connect(
                    lambda rid: self.bus.send({"type": "home.action", "action": "reminder_done", "id": int(rid)})
                )
                isl.hide_requested.connect(self._hide_island_from_widget)
                if hasattr(isl, "proactive_action_requested"):
                    isl.proactive_action_requested.connect(self._execute_proactive_action)
                if hasattr(isl, "proactive_dismissed"):
                    isl.proactive_dismissed.connect(self._on_island_proactive_dismissed)
                if getattr(self, "_mood_snapshot", None) and hasattr(isl.model, "set_mood"):
                    isl.model.set_mood(str(self._mood_snapshot.get("mood") or "calm"))
                isl.files_dropped.connect(
                    lambda paths: self.bus.send({"type": "home.action", "action": "shelf_add", "paths": list(paths)})
                )
                isl.volume_step_requested.connect(
                    lambda step: self.bus.send({"type": "home.action", "action": "volume_step", "delta": int(step)})
                )
                isl.brightness_step_requested.connect(
                    lambda step: self.bus.send({"type": "home.action", "action": "brightness_step", "delta": int(step)})
                )
                isl.pomodoro_toggle_requested.connect(self._toggle_island_pomodoro)
                isl.shelf_clear_requested.connect(
                    lambda: self.bus.send({"type": "home.action", "action": "shelf_clear"})
                )
                if hasattr(isl, "shelf_remove_requested"):
                    isl.shelf_remove_requested.connect(
                        lambda name: self.bus.send({"type": "home.action", "action": "shelf_remove", "name": str(name)})
                    )
                if hasattr(isl, "keep_awake_toggled"):
                    isl.keep_awake_toggled.connect(
                        lambda en, mins: self.bus.send({
                            "type": "home.action",
                            "action": "keep_awake",
                            "enabled": bool(en),
                            "duration_min": int(mins or 0),
                        })
                    )
                if hasattr(isl, "clipboard_refresh_requested"):
                    isl.clipboard_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "clipboard_list"})
                    )
                if hasattr(isl, "shelf_refresh_requested"):
                    isl.shelf_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "shelf_list"})
                    )
                if hasattr(isl, "timers_refresh_requested"):
                    isl.timers_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "timers_list"})
                    )
                if hasattr(isl, "clipboard_copy_requested"):
                    isl.clipboard_copy_requested.connect(
                        lambda txt: self.bus.send({"type": "home.action", "action": "clipboard_copy", "text": str(txt)})
                    )
                if hasattr(isl, "app_mixer_refresh_requested"):
                    isl.app_mixer_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "app_mixer_list"})
                    )
                if hasattr(isl, "app_volume_requested"):
                    isl.app_volume_requested.connect(
                        lambda app, lvl, muted: self.bus.send({
                            "type": "home.action",
                            "action": "app_mixer_set",
                            "app_name": str(app),
                            "level": int(lvl) if lvl is not None else None,
                            "muted": muted,
                        })
                    )
                if hasattr(isl, "color_pick_requested"):
                    isl.color_pick_requested.connect(self._island_pick_color)
                if hasattr(isl, "screen_translate_requested"):
                    isl.screen_translate_requested.connect(
                        lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))
                    )
                if hasattr(isl, "dictation_toggle_requested"):
                    isl.dictation_toggle_requested.connect(lambda: self._dictate_clicked("active_window"))
                if hasattr(isl, "park_current_requested"):
                    isl.park_current_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "park_current"})
                    )
                if hasattr(isl, "open_pairdrop_requested"):
                    isl.open_pairdrop_requested.connect(self._open_mobile_remote_clicked)
                if hasattr(isl, "lock_screen_requested"):
                    isl.lock_screen_requested.connect(
                        lambda: self.bus.send({"type": "quick.run", "name": "lock_screen"})
                    )
                if hasattr(isl, "open_palette_requested"):
                    isl.open_palette_requested.connect(self._open_quick_palette)
                if hasattr(isl, "confirm_decision_requested"):
                    isl.confirm_decision_requested.connect(self._on_island_confirm_decision)
                if hasattr(isl, "timer_action_requested"):
                    isl.timer_action_requested.connect(self._on_island_timer_action)
                if hasattr(isl, "settings_changed"):
                    isl.settings_changed.connect(self._on_island_settings_changed)

                ui_cfg = self.cfg.get("ui") or {}
                isl.model.wake_enabled = bool(self.cfg.get("voice", {}).get("wake_enabled", True))
                isl.model.set_minimal_mode(bool(ui_cfg.get("island_minimal", False)))
                isl.model.set_pet_enabled(bool(ui_cfg.get("island_pet", True)))
                isl.model.auto_hide_fullscreen = bool(ui_cfg.get("island_auto_hide_fs", True))
                isl.model.set_screen_mode(str(ui_cfg.get("island_screen_mode") or "primary"))
                isl.model.set_pinned(bool(ui_cfg.get("island_pinned", False)))
                try:
                    from noah.island_tools import get_keep_awake_controller
                    ka = get_keep_awake_controller().status()
                    isl.model.set_keep_awake(bool(ka.get("enabled")), str(ka.get("remaining_str") or ""))
                except Exception:
                    pass
                if self._reminders_cache:
                    isl.model.set_reminders(self._reminders_cache)
                if isinstance(getattr(self, "_home_widgets_cache", None), dict) and self._home_widgets_cache.get("media"):
                    isl.model.set_media(self._home_widgets_cache["media"])
                if hasattr(isl, "set_language"):
                    isl.set_language(getattr(self, "_ui_lang", "ru"))
                isl.place_default()
                isl.refresh_display()
                if isl.model.pinned:
                    isl._set_expanded(True)
                isl.show()
                self.island = isl
                self.bus.send({"type": "home.action", "action": "shelf_list"})
                self.bus.send({"type": "home.action", "action": "clipboard_list"})
                self.bus.send({"type": "home.action", "action": "telemetry_sample"})
                self.bus.send({"type": "home.action", "action": "timers_list"})
            elif show and self.island is not None:
                if hasattr(self.island, "set_user_hidden"):
                    self.island.set_user_hidden(False)
                self.island.place_default()
                self.island.show()
                self.island.raise_()
                self.island.refresh_display()
            elif not show and self.island is not None:
                try:
                    self.island.close()
                except Exception:
                    pass
                self.island = None
        except Exception as exc:
            log.debug("island toggle error: %s", exc)
            self.island = None
        if hasattr(self, "act_island"):
            self.act_island.blockSignals(True)
            self.act_island.setChecked(bool(show))
            self.act_island.blockSignals(False)

    def _focus_chat_from_island(self) -> None:
        """Поднять окно Ноя прямо на страницу диалога и поставить фокус на ввод."""
        try:
            self._raise_panel()
            self._switch_page(self.PAGE_CHAT)
            if hasattr(self, "input"):
                self.input.setFocus()
        except Exception as exc:
            log.debug("focus chat from island error: %s", exc)

    def _toggle_island_pomodoro(self) -> None:
        if self.island is None:
            return
        snap = self.island.model.pomodoro_snapshot()
        if not snap.get("active"):
            try:
                from noah.ui.island import _island_pack
                lbl = _island_pack(getattr(self, "_ui_lang", "ru"))["menu"]["focus_lbl"]
            except Exception:
                lbl = "Фокус"
            self.island.model.start_pomodoro(minutes=25, label=lbl)
        elif snap.get("paused"):
            self.island.model.resume_pomodoro()
        else:
            self.island.model.pause_pomodoro()
        self.island.refresh_display()

    def _on_island_timer_action(self, action: str, data: dict) -> None:
        """Синхронизировать действия таймеров Островка с core TimerManager."""
        if not isinstance(data, dict):
            data = {}
        act = str(action or "").strip().lower()
        if act == "start":
            self.bus.send({
                "type": "home.action",
                "action": "timer_start",
                "id": str(data.get("id") or ""),
                "minutes": data.get("minutes", 5),
                "label": str(data.get("label") or "Таймер"),
            })
        elif act == "toggle":
            tid = str(data.get("timer_id") or data.get("id") or "")
            if tid:
                self.bus.send({"type": "home.action", "action": "timer_toggle", "id": tid})
        elif act == "remove":
            tid = str(data.get("timer_id") or data.get("id") or "")
            if tid:
                self.bus.send({"type": "home.action", "action": "timer_delete", "id": tid})

    def _hide_island_from_widget(self) -> None:
        if hasattr(self, "cb_island"):
            self.cb_island.blockSignals(True)
            self.cb_island.setChecked(False)
            self.cb_island.blockSignals(False)
        self._show_island(False)
        self._on_island_settings_changed({"island_enabled": False})

    def _island_pick_color(self) -> None:
        """Захватить HEX/RGB цвета пикселя под курсором (clean-room пипетка)."""
        try:
            from noah.island_tools import pick_screen_color
            info = pick_screen_color(copy_to_clipboard=True)
            if info.get("ok"):
                hex_c = str(info.get("hex") or "#38BDF8")
                rgb_c = str(info.get("rgb") or "")
                if self.island is not None:
                    self.island.model.set_last_color(info)
                    self.island.model.push_hud(
                        "🎨",
                        f"Цвет {hex_c}",
                        f"{rgb_c} · скопировано в буфер",
                        ttl_sec=4.0,
                        accent=hex_c,
                    )
                    self.island.refresh_display()
                self._toast("Пипетка Ноя", f"{hex_c} ({rgb_c}) скопирован в буфер.", 3500)
            elif self.island is not None:
                self.island.model.push_hud("🎨", "Пипетка недоступна", str(info.get("error") or ""), ttl_sec=2.5, accent="#F59E0B")
                self.island.refresh_display()
        except Exception as exc:
            log.debug("color picker error: %s", exc)

    def _on_island_settings_changed(self, patch: dict) -> None:
        """Синхронизировать быстрые настройки из контекстного меню Островка в конфиг и контролы."""
        if not isinstance(patch, dict):
            return
        try:
            ui_d = self.cfg.setdefault("ui", {})
            for k, v in patch.items():
                ui_d[k] = v
            if "island_minimal" in patch and hasattr(self, "cb_island_minimal"):
                self.cb_island_minimal.blockSignals(True)
                self.cb_island_minimal.setChecked(bool(patch["island_minimal"]))
                self.cb_island_minimal.blockSignals(False)
            if "island_pet" in patch and hasattr(self, "cb_island_pet"):
                self.cb_island_pet.blockSignals(True)
                self.cb_island_pet.setChecked(bool(patch["island_pet"]))
                self.cb_island_pet.blockSignals(False)
            if "island_auto_hide_fs" in patch and hasattr(self, "cb_island_fs_hide"):
                self.cb_island_fs_hide.blockSignals(True)
                self.cb_island_fs_hide.setChecked(bool(patch["island_auto_hide_fs"]))
                self.cb_island_fs_hide.blockSignals(False)
            if "island_screen_mode" in patch and hasattr(self, "cmb_island_screen"):
                idx = self.cmb_island_screen.findData(str(patch["island_screen_mode"]))
                if idx >= 0:
                    self.cmb_island_screen.blockSignals(True)
                    self.cmb_island_screen.setCurrentIndex(idx)
                    self.cmb_island_screen.blockSignals(False)
            from noah import config as cfgmod
            fresh = cfgmod.load()
            fresh.setdefault("ui", {}).update(patch)
            cfgmod.save(fresh)
        except Exception as exc:
            log.debug("island settings sync error: %s", exc)

    def _island_media_tick(self) -> None:
        """Редкий тихий опрос статуса плеера, полки и таймеров, пока Островок видим на экране."""
        try:
            if self.island is not None and self.island.isVisible():
                self.bus.send({"type": "home.action", "action": "media", "force": True})
                expanded = bool(getattr(self.island, "_expanded", False))
                tab = str(getattr(self.island.model, "active_tab", "home") or "home")
                if expanded and tab == "shelf":
                    self.bus.send({"type": "home.action", "action": "shelf_list"})
                if (expanded and tab == "timers") or bool(getattr(self.island.model, "timers", None)):
                    self.bus.send({"type": "home.action", "action": "timers_list"})
        except Exception:
            pass

    def _set_idle_timers_active(self, active: bool) -> None:
        """При свёрнутом/скрытом окне останавливать высокочастотные таймеры экономии ради."""
        for tname in ("_sensor_timer", "_glow_timer2", "_glow_timer", "_home_timer"):
            t = getattr(self, tname, None)
            if t is None:
                continue
            try:
                if active and not t.isActive():
                    if tname == "_glow_timer2" and getattr(self, "glow", None) is None:
                        continue
                    t.start()
                elif not active and t.isActive():
                    t.stop()
            except Exception:
                pass

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.WindowStateChange:
            if not self.isMinimized() and self.isVisible():
                self._was_maximized = self.isMaximized()
                self._set_idle_timers_active(True)
            elif self.isMinimized():
                self._set_idle_timers_active(False)
            self._sync_avatar_overlap()
        elif event.type() in (QEvent.WindowActivate, QEvent.WindowDeactivate):
            self._sync_avatar_overlap()
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        self._set_idle_timers_active(not self.isMinimized())
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused") and getattr(self, "stack", None) is not None:
            prev.set_paused(self.stack.currentIndex() != self.PAGE_AVATAR)
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._set_idle_timers_active(False)
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused"):
            prev.set_paused(True)
        self._sync_avatar_overlap()
        super().hideEvent(event)

    def _sync_avatar_overlap(self) -> None:
        """Держать десктопного 3D-персонажа видимым поверх окна без автоскрытия.

        В режиме прозрачности кликов (по умолчанию) мышь проходит сквозь персонажа,
        так что он может спокойно жить поверх угла окна и оставаться на месте
        при активации панели.
        """
        av = getattr(self, "avatar", None)
        if av is None:
            return
        try:
            self._avatar_auto_hidden = False
            if bool(self.cfg.get("ui", {}).get("show_avatar", True)):
                if not av.isVisible():
                    av.show()
                av.raise_()
        except Exception:
            pass

    def _raise_panel(self) -> None:
        if getattr(self, "_was_maximized", False) or self.isMaximized():
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._sessions_refresh.start()

    def _quit_app(self) -> None:
        self._really_quit = True
        try:
            if getattr(self, "_ipc_raise", None) is not None:
                self._ipc_raise.stop()
        except Exception:
            pass
        self.bus.stop()
        NotificationBubble.close_all()
        if getattr(self, "_avp_preview", None) is not None:
            try:
                self._avp_preview.shutdown_web3d()
            except Exception:
                pass
        if self.avatar:
            try:
                self.avatar.shutdown_web3d()
            except Exception:
                pass
            self.avatar.close()
            self.avatar = None
        if self.island:
            try:
                self.island.close()
            except Exception:
                pass
            self.island = None
        if getattr(self, "_translator_popup", None) is not None:
            try:
                self._translator_popup.close()
            except Exception:
                pass
            self._translator_popup = None
        if getattr(self, "_quick_palette", None) is not None:
            try:
                self._quick_palette.close()
            except Exception:
                pass
            self._quick_palette = None
        if getattr(self, "_dictation_mgr", None) is not None:
            try:
                self._dictation_mgr.stop()
            except Exception:
                pass
        if getattr(self, "_help_controller", None) is not None:
            try:
                self._help_controller.deactivate()
            except Exception:
                pass
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._remember_geometry()
        if getattr(self, "_help_controller", None) is not None:
            try:
                self._help_controller.deactivate()
            except Exception:
                pass
        if self._really_quit or not self.cb_tray.isChecked() or self.tray is None:
            try:
                if getattr(self, "_ipc_raise", None) is not None:
                    self._ipc_raise.stop()
            except Exception:
                pass
            # v0.9.4: тихо останавливаем голос (уши и рот)
            try:
                if self._listener is not None:
                    self._listener.stop()
            except Exception:
                pass
            try:
                self.speaker.stop()
            except Exception:
                pass
            self.bus.stop()
            if getattr(self, "_avp_preview", None) is not None:
                try:
                    self._avp_preview.shutdown_web3d()
                except Exception:
                    pass
            if self.avatar:
                try:
                    self.avatar.shutdown_web3d()
                except Exception:
                    pass
                self.avatar.close()
            if self.island:
                try:
                    self.island.close()
                except Exception:
                    pass
                self.island = None
            if getattr(self, "_translator_popup", None) is not None:
                try:
                    self._translator_popup.close()
                except Exception:
                    pass
                self._translator_popup = None
            if getattr(self, "_dictation_mgr", None) is not None:
                try:
                    self._dictation_mgr.stop()
                except Exception:
                    pass
            super().closeEvent(event)
            return
        event.ignore()
        self.hide()
        self._toast(APP_NAME, "Я свёрнут в трей и продолжаю работать. Кликните по иконке, чтобы открыть панель.", 4000)
