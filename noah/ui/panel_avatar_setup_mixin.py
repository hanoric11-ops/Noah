""" Panelavatarsetupmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from pathlib import Path
from PySide6.QtWidgets import QLabel, QFileDialog
from PySide6.QtCore import QPoint
from . import avatar_lib as alib
from noah import config as cfgmod
from noah import i18n as i18nmod
import os
from noah import supervisor as supervisor_mod
import threading
from noah.ui import tooltips as ui_tooltips


class _PanelAvatarSetupMixin:
    """Panel implementation for avatar/persona/island lifecycle."""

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

    def _samurai_install(self) -> None:
        """Совместимость: старое имя кнопки — установка выбранной модели."""
        self._avatar_install()
