""" Panelavatarpagemixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from noah.ui.panel_helpers import FlowLayout, _no_wheel
from pathlib import Path
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QComboBox, QFormLayout, QMessageBox, QFrame, QFileDialog, QSizePolicy, QSlider
from PySide6.QtCore import Qt, QTimer
from . import avatar_lib as alib
from noah import config as cfgmod
import threading


class _PanelAvatarPageMixin:
    """Panel implementation for avatar page composition."""

    def _avatar_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Персонаж и 3D-аватар",
            "5 встроенных живых 3D-персонажей (VRM / GLB), опциональные онлайн-модели "
            "(VRoid / Grab3D CC0), настройка размера и ракурса, тест мимики и речи, импорт .vrm / .glb.",
            title_key="avatar.title",
            sub_key="avatar.sub",
        )
        # ── Верхний ряд: Живой предпросмотр + Управление и тест живости ──
        top_host = QWidget()
        top_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._avp_top_host = top_host
        top_row = QBoxLayout(QBoxLayout.LeftToRight, top_host)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(14)
        self._avp_top_box = top_row

        # Левая карточка: живая сцена предпросмотра
        prev_card = self._card()
        prev_card.setMinimumWidth(256)
        prev_card.setMaximumWidth(296)
        prev_card.setMinimumHeight(400)
        self._avp_prev_card = prev_card
        pv = QVBoxLayout(prev_card)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(10)
        pv.addWidget(self._card_title("Живой предпросмотр", "avatar.preview_title"))

        self._avp_stage_box = QFrame()
        self._avp_stage_box.setFixedSize(252, 252)
        self._avp_stage_box.setStyleSheet(
            "QFrame { background: qradialgradient(cx:0.5, cy:0.42, radius:0.65, "
            "stop:0 #0e1e36, stop:0.62 #0b1220, stop:1 #06090f); "
            "border: 1px solid rgba(216, 175, 244, 0.34); border-radius: 18px; }"
        )
        stage_lay = QVBoxLayout(self._avp_stage_box)
        stage_lay.setContentsMargins(14, 14, 14, 14)
        stage_lay.setAlignment(Qt.AlignCenter)
        self._avp_stage_lay = stage_lay
        self._avp_preview = None
        pv.addWidget(self._avp_stage_box, 0, Qt.AlignHCenter)

        self.avp_status_lbl = QLabel("Активен: Ной (Кибер-Андроид Core)")
        self.avp_status_lbl.setObjectName("pageSub")
        self.avp_status_lbl.setWordWrap(True)
        self.avp_status_lbl.setAlignment(Qt.AlignCenter)
        pv.addWidget(self.avp_status_lbl)

        self.avp_arch_lbl = QLabel("Архетип: авто-определение 3D-модели")
        self.avp_arch_lbl.setWordWrap(True)
        self.avp_arch_lbl.setAlignment(Qt.AlignCenter)
        self.avp_arch_lbl.setStyleSheet("font-size: 11px; color: #d8aff4;")
        pv.addWidget(self.avp_arch_lbl)

        btn_reset_orbit = QPushButton("↺ Сбросить ракурс 3D")
        btn_reset_orbit.setObjectName("miniGhost")
        btn_reset_orbit.setCursor(Qt.PointingHandCursor)
        btn_reset_orbit.setToolTip("Вернуть камеру предпросмотра в исходный ракурс (или двойной клик по модели)")
        btn_reset_orbit.clicked.connect(self._avatar_reset_orbit)
        self._reg_i18n(btn_reset_orbit, "avatar.reset_orbit", "text")
        pv.addWidget(btn_reset_orbit, 0, Qt.AlignHCenter)
        pv.addStretch(1)
        top_row.addWidget(prev_card, 0, Qt.AlignTop)

        # Правая карточка: Параметры + Тест мимики + Импорт
        ctrl_card = self._card()
        ctrl_card.setMinimumWidth(0)
        ctrl_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._avp_ctrl_card = ctrl_card
        cv = QVBoxLayout(ctrl_card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(10)
        cv.addWidget(self._card_title("Параметры отображения и живость", "avatar.params_title"))

        form = QFormLayout()
        form.setSpacing(10)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)

        # Размер на экране (90..280 px)
        sz_row = QHBoxLayout()
        sz_row.setSpacing(8)
        cur_sz = int(self.cfg.get("ui", {}).get("avatar_size", 150) or 150)
        self.avp_size_slider = QSlider(Qt.Horizontal)
        self.avp_size_slider.setMinimumWidth(80)
        self.avp_size_slider.setRange(90, 280)
        self.avp_size_slider.setValue(max(90, min(280, cur_sz)))
        self.avp_size_val = QLabel(f"{self.avp_size_slider.value()} px")
        self.avp_size_val.setFixedWidth(56)
        self.avp_size_slider.valueChanged.connect(self._on_avatar_size_changed)
        sz_row.addWidget(self.avp_size_slider, 1)
        sz_row.addWidget(self.avp_size_val)
        self._reg_form_row(form, "Размер на экране:", sz_row, "avatar.lbl_size")

        # Ракурс камеры 3D
        self.avp_cam_cmb = QComboBox()
        self.avp_cam_cmb.setMinimumWidth(0)
        self.avp_cam_cmb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for clbl, cmode in (("Портрет (крупно)", "portrait"),
                            ("По пояс", "bust"),
                            ("В полный рост", "full")):
            self.avp_cam_cmb.addItem(clbl, cmode)
        _no_wheel(self.avp_cam_cmb)
        cur_cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait").lower()
        cidx = self.avp_cam_cmb.findData(cur_cam)
        self.avp_cam_cmb.setCurrentIndex(cidx if cidx >= 0 else 0)
        self.avp_cam_cmb.currentIndexChanged.connect(
            lambda _i: self._on_avatar_camera_changed(str(self.avp_cam_cmb.currentData() or "portrait"))
        )
        self._reg_form_row(form, "Ракурс 3D-камеры:", self.avp_cam_cmb, "avatar.lbl_cam")

        # Режим рендера (синхронизируется с Настройками)
        self.avp_rend_cmb = QComboBox()
        self.avp_rend_cmb.setMinimumWidth(0)
        self.avp_rend_cmb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for rlbl, rval in (
            ("Авто (3D WebEngine + 2D откат)", "auto"),
            ("Живой 3D (WebEngine + Three.js / VRM)", "web3d"),
            ("Лёгкий 2D (QPainter)", "qpainter"),
        ):
            self.avp_rend_cmb.addItem(rlbl, rval)
        _no_wheel(self.avp_rend_cmb)
        cur_r = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto").lower()
        ridx = self.avp_rend_cmb.findData(cur_r)
        self.avp_rend_cmb.setCurrentIndex(ridx if ridx >= 0 else 0)
        self.avp_rend_cmb.currentIndexChanged.connect(self._on_avatar_page_renderer_changed)
        self._reg_form_row(form, "Движок рендера:", self.avp_rend_cmb, "avatar.lbl_rend")

        # Поверх окон + прогулка по экрану + сброс позиции (переносится на узких окнах)
        vis_host = QWidget()
        vis_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        vis_row = FlowLayout(vis_host, margin=0, spacing=8)
        self.avp_cb_show = QCheckBox("Показывать поверх всех окон")
        self.avp_cb_show.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
        self.avp_cb_show.toggled.connect(self._on_avatar_page_show_toggled)
        self.avp_cb_roam = QCheckBox("Гулять по экрану")
        self.avp_cb_roam.setChecked(bool(self.cfg.get("ui", {}).get("avatar_roaming", True)))
        self.avp_cb_roam.toggled.connect(self._on_avatar_roaming_toggled)
        self.avp_cb_perch = QCheckBox("Садиться на окна")
        self.avp_cb_perch.setChecked(bool(self.cfg.get("ui", {}).get("avatar_perch", True)))
        self.avp_cb_perch.setToolTip("Во время прогулки аватар может присаживаться на верхнюю кромку открытых окон.")
        self.avp_cb_perch.toggled.connect(self._on_avatar_perching_toggled)
        btn_reset_pos = QPushButton("⌖ Сбросить место")
        btn_reset_pos.setObjectName("miniGhost")
        btn_reset_pos.setCursor(Qt.PointingHandCursor)
        btn_reset_pos.clicked.connect(self._avatar_reset_position)
        vis_row.addWidget(self.avp_cb_show)
        vis_row.addWidget(self.avp_cb_roam)
        vis_row.addWidget(self.avp_cb_perch)
        vis_row.addWidget(btn_reset_pos)
        form.addRow("Оверлей:", vis_host)
        cv.addLayout(form)

        # Тест состояний и эмоций
        _tst_lbl = QLabel("Проверка состояний и мимики:")
        _tst_lbl.setWordWrap(True)
        cv.addWidget(_tst_lbl)
        state_flow = FlowLayout(margin=0, spacing=6)
        for slbl, sval in (
            ("Покой", "idle"),
            ("Слушает", "listening"),
            ("Думает", "thinking"),
            ("Действует", "acting"),
            ("Ждёт ответа", "waiting_confirm"),
            ("Ошибка", "error"),
        ):
            sb = QPushButton(slbl)
            sb.setObjectName("miniGhost")
            sb.setCursor(Qt.PointingHandCursor)
            sb.clicked.connect(lambda _=False, st=sval: self._avatar_test_state(st))
            state_flow.addWidget(sb)
        cv.addLayout(state_flow)

        emo_flow = FlowLayout(margin=0, spacing=6)
        for elbl, eval_s in (
            ("Нейтрально", "neutral"),
            ("Радость", "happy"),
            ("Любопытство", "curious"),
            ("Фокус", "focused"),
            ("Тревога", "alert"),
        ):
            eb = QPushButton(elbl)
            eb.setObjectName("miniGhost")
            eb.setCursor(Qt.PointingHandCursor)
            eb.clicked.connect(lambda _=False, em=eval_s: self._avatar_test_emotion(em))
            emo_flow.addWidget(eb)
        b_talk = QPushButton("🗣 Тест липсинка (3 с)")
        b_talk.setObjectName("miniGhost")
        b_talk.setCursor(Qt.PointingHandCursor)
        b_talk.clicked.connect(self._avatar_test_speech)
        emo_flow.addWidget(b_talk)
        b_nod = QPushButton("👋 Кивок")
        b_nod.setObjectName("miniGhost")
        b_nod.setCursor(Qt.PointingHandCursor)
        b_nod.clicked.connect(self._avatar_test_nod)
        emo_flow.addWidget(b_nod)
        for albl, aname in (
            ("🖐 Помахать", "wave"),
            ("🪑 Сесть / Встать", "sit_toggle"),
            ("🙇 Поклон", "bow"),
            ("🤔 Подумать", "think"),
            ("💃 Танец", "dance"),
            ("👀 Осмотреться", "look_around"),
            ("🤲 Презентация", "present"),
            ("🎉 Радость!", "celebrate"),
            ("🧘 Потянуться", "stretch"),
            ("🙅 Нет", "shake"),
        ):
            ab = QPushButton(albl)
            ab.setObjectName("miniGhost")
            ab.setCursor(Qt.PointingHandCursor)
            ab.clicked.connect(lambda _=False, act=aname: self._avatar_test_action(act))
            emo_flow.addWidget(ab)
        b_sleep = QPushButton("😴 Сон")
        b_sleep.setObjectName("miniGhost")
        b_sleep.setCursor(Qt.PointingHandCursor)
        b_sleep.clicked.connect(self._avatar_test_sleep)
        emo_flow.addWidget(b_sleep)
        cv.addLayout(emo_flow)

        # Кнопки импорта своих моделей
        imp_row = FlowLayout(margin=0, spacing=8)
        b_imp = QPushButton("＋ Импорт .vrm / .glb / .obj…")
        b_imp.setObjectName("ghost")
        b_imp.setCursor(Qt.PointingHandCursor)
        b_imp.clicked.connect(self._avatar_import_vrm)
        b_scan = QPushButton("📁 Папка с моделями…")
        b_scan.setObjectName("ghost")
        b_scan.setCursor(Qt.PointingHandCursor)
        b_scan.clicked.connect(self._avatar_scan_folder)
        b_spr = QPushButton("🎨 Сгенерировать спрайты 2D")
        b_spr.setObjectName("ghost")
        b_spr.setCursor(Qt.PointingHandCursor)
        b_spr.setToolTip("Создать PNG-спрайты из текущей GLB-модели через render_sprites (нужен trimesh)")
        b_spr.clicked.connect(self._avatar_render_sprites_cur)
        b_src_3d = QPushButton("🔗 Источники 3D")
        b_src_3d.setObjectName("ghost")
        b_src_3d.setCursor(Qt.PointingHandCursor)
        b_src_3d.setToolTip("Показать проверенные ссылки на 3D-модели проекта (Grab3D, GitHub vrm-samples, Quaternius, Poly.pizza, VRoid Hub)")
        b_src_3d.clicked.connect(self._show_3d_sources_dialog)
        for btn_x in (b_imp, b_scan, b_spr, b_src_3d):
            imp_row.addWidget(btn_x)
        cv.addLayout(imp_row)
        cv.addStretch(1)
        top_row.addWidget(ctrl_card, 1)
        v.addWidget(top_host)

        # ── Нижняя карточка: Галерея персонажей с фильтрами ──
        gal_card = self._card()
        gv = QVBoxLayout(gal_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(10)
        _gal_cap = self._card_title("Галерея персонажей (встроенные, Grab3D CC0 и свои файлы)")
        _gal_cap.setWordWrap(True)
        gv.addWidget(_gal_cap)

        filter_row = FlowLayout(margin=0, spacing=8)
        self.avp_search = QLineEdit()
        self.avp_search.setMinimumWidth(200)
        self.avp_search.setPlaceholderText("Поиск персонажа по имени или описанию…")
        self.avp_search.textChanged.connect(lambda _t: self._rebuild_avatar_gallery())
        self.avp_cb_ready_only = QCheckBox("Только готовые")
        self.avp_cb_ready_only.toggled.connect(lambda _b: self._rebuild_avatar_gallery())
        filter_row.addWidget(self.avp_search)
        filter_row.addWidget(self.avp_cb_ready_only)
        gv.addLayout(filter_row)

        self._avp_cat = "all"
        self._avp_cat_btns: dict[str, QPushButton] = {}
        cat_flow = FlowLayout(margin=0, spacing=6)
        for cat_id, cat_name in alib.GALLERY_CATEGORIES:
            cb = QPushButton(cat_name)
            cb.setObjectName("chipBtn")
            cb.setCheckable(True)
            cb.setChecked(cat_id == "all")
            cb.setCursor(Qt.PointingHandCursor)
            cb.clicked.connect(lambda _=False, cid=cat_id: self._set_avatar_gallery_cat(cid))
            self._avp_cat_btns[cat_id] = cb
            cat_flow.addWidget(cb)
        gv.addLayout(cat_flow)

        self._avp_grid_host = QWidget()
        self._avp_grid = QGridLayout(self._avp_grid_host)
        self._avp_grid.setContentsMargins(0, 4, 0, 0)
        self._avp_grid.setSpacing(10)
        self._avp_cards: list[QWidget] = []
        gv.addWidget(self._avp_grid_host)
        v.addWidget(gal_card)
        v.addStretch(1)
        return w

    def _on_avatar_size_changed(self, size: int) -> None:
        sz = max(80, min(360, int(size or 150)))
        self.cfg.setdefault("ui", {})["avatar_size"] = sz
        if hasattr(self, "avp_size_slider"):
            self.avp_size_slider.blockSignals(True)
            self.avp_size_slider.setValue(max(90, min(280, sz)))
            self.avp_size_slider.blockSignals(False)
        if hasattr(self, "avp_size_val"):
            self.avp_size_val.setText(f"{sz} px")
        if self.avatar is not None and hasattr(self.avatar, "set_size"):
            self.avatar.set_size(sz)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_size"] = sz
            cfgmod.save(fresh)
        except Exception:
            pass

    def _on_avatar_camera_changed(self, mode: str) -> None:
        m = str(mode or "portrait").strip().lower()
        if m not in ("portrait", "bust", "full"):
            m = "portrait"
        self.cfg.setdefault("ui", {})["avatar_camera"] = m
        if hasattr(self, "avp_cam_cmb"):
            idx = self.avp_cam_cmb.findData(m)
            if idx >= 0:
                self.avp_cam_cmb.blockSignals(True)
                self.avp_cam_cmb.setCurrentIndex(idx)
                self.avp_cam_cmb.blockSignals(False)
        if self.avatar is not None and hasattr(self.avatar, "set_camera_mode"):
            self.avatar.set_camera_mode(m)
        if getattr(self, "_avp_preview", None) is not None:
            self._avp_preview.set_camera_mode(m)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_camera"] = m
            cfgmod.save(fresh)
        except Exception:
            pass

    def _on_avatar_page_renderer_changed(self, _idx: int) -> None:
        if not hasattr(self, "avp_rend_cmb"):
            return
        rend = str(self.avp_rend_cmb.currentData() or "auto")
        if hasattr(self, "cmb_avatar_renderer"):
            ridx = self.cmb_avatar_renderer.findData(rend)
            if ridx >= 0:
                self.cmb_avatar_renderer.setCurrentIndex(ridx)
                return
        self.cfg.setdefault("ui", {})["avatar_renderer"] = rend
        if self.avatar is not None:
            self.avatar.set_renderer(rend)
        self._sync_avatar_preview()

    def _on_avatar_page_show_toggled(self, checked: bool) -> None:
        if hasattr(self, "cb_avatar"):
            self.cb_avatar.setChecked(bool(checked))
        else:
            self._show_avatar(bool(checked))

    def _on_avatar_roaming_toggled(self, checked: bool) -> None:
        val = bool(checked)
        self.cfg.setdefault("ui", {})["avatar_roaming"] = val
        if self.avatar is not None and hasattr(self.avatar, "set_roaming"):
            self.avatar.set_roaming(val)
        if hasattr(self, "avp_cb_roam"):
            self.avp_cb_roam.blockSignals(True)
            self.avp_cb_roam.setChecked(val)
            self.avp_cb_roam.blockSignals(False)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_roaming"] = val
            cfgmod.save(fresh)
        except Exception:
            pass

    def _on_avatar_perching_toggled(self, checked: bool) -> None:
        val = bool(checked)
        self.cfg.setdefault("ui", {})["avatar_perch"] = val
        if self.avatar is not None and hasattr(self.avatar, "set_perching"):
            self.avatar.set_perching(val)
        if hasattr(self, "avp_cb_perch"):
            self.avp_cb_perch.blockSignals(True)
            self.avp_cb_perch.setChecked(val)
            self.avp_cb_perch.blockSignals(False)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_perch"] = val
            cfgmod.save(fresh)
        except Exception:
            pass

    def _avatar_reset_position(self) -> None:
        try:
            from noah.ui.avatar import POS_FILE
            if POS_FILE.exists():
                POS_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        if self.avatar is not None:
            self.avatar.place_default()
        self._toast(APP_NAME, "Позиция аватара сброшена в правый нижний угол.", 4000)

    def _avatar_test_state(self, st: str) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None:
                w.set_state(st)

    def _avatar_test_emotion(self, em: str) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None:
                w.set_emotion(em, duration_s=4.5)

    def _avatar_test_speech(self) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None:
                w.set_speaking(True, 0.85)
                if hasattr(w, "set_emotion"):
                    w.set_emotion("happy", duration_s=3.0)
        QTimer.singleShot(2800, lambda: [
            w.set_speaking(False)
            for w in (self.avatar, getattr(self, "_avp_preview", None))
            if w is not None
        ])

    def _avatar_test_nod(self) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None and hasattr(w, "trigger_nod"):
                w.trigger_nod()

    def _avatar_test_action(self, name: str) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None and hasattr(w, "trigger_action"):
                w.trigger_action(name)

    def _avatar_test_sleep(self) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None and hasattr(w, "set_sleep"):
                w.set_sleep(not bool(getattr(w, "_sleeping", False)))

    def _avatar_reset_orbit(self) -> None:
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "reset_orbit"):
            prev.reset_orbit()
            if hasattr(prev, "trigger_nod"):
                prev.trigger_nod()

    def _avatar_scan_folder(self) -> None:
        try:
            folder = QFileDialog.getExistingDirectory(self, "Папка с 3D-моделями (.vrm / .glb / .gltf / .obj)", str(Path.home()))
        except Exception:
            folder = ""
        if not folder:
            return
        try:
            added = alib.scan_folder(folder)
            self._refresh_avatar_combo()
            self._refresh_avatar_page()
            self._toast(APP_NAME, f"Найдено и подключено моделей: {len(added)}.", 5000)
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось просканировать папку: {exc}", 6000)

    def _avatar_render_sprites_cur(self) -> None:
        cur = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
        if alib.is_builtin(cur):
            self._toast(APP_NAME, "Встроенные 3D-персонажи не нуждаются в спрайтах.", 5000)
            return
        mp = alib.resolve_3d_model_path(cur) or alib.model_path(cur)
        if mp is None:
            self._toast(APP_NAME, "Сначала скачайте или импортируйте 3D-модель.", 5000)
            return
        disp_name = alib.MODELS.get(cur, {}).get("name", cur)

        def _work():
            ok = alib.run_render_sprites(style=cur, model_path=mp)
            self.avatar_install_done.emit((cur, disp_name, alib.portrait_ready(cur), True, ok, ""))

        threading.Thread(target=_work, daemon=True, name="avatar-render-sprites").start()
        self._toast(APP_NAME, f"Генерирую спрайты для «{disp_name}» в фоне…", 5000)

    def _show_3d_sources_dialog(self) -> None:
        try:
            sources = alib.get_3d_source_links()
            lines = ["Проверенные источники 3D-моделей, используемых в проекте:", ""]
            for s in sources:
                lines.append(f"• {s['title']}\n  {s['url']} — {s['where']}")
            QMessageBox.information(self, "Источники 3D-моделей Ноя", "\n".join(lines))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть список источников 3D: {exc}", 5000)
