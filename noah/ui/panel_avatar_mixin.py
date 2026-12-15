"""Panel mixin for avatar setup, preview, gallery and runtime controls."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from .avatar import Avatar

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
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

from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

from . import avatar_lib as alib

from noah import config as cfgmod

import threading

from noah.ui import tooltips as ui_tooltips

class _PanelAvatarMixin:
    """Avatar page behavior; Panel owns UI wiring and shares state across features."""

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
            "border: 1px solid rgba(56, 189, 248, 0.34); border-radius: 18px; }"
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
        self.avp_arch_lbl.setStyleSheet("font-size: 11px; color: #38bdf8;")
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

    def _ensure_avatar_preview(self) -> None:
        if not hasattr(self, "_avp_stage_lay"):
            return
        if self._avp_preview is None:
            rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto")
            cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait")
            prev = Avatar(size=220, fps=24, parent=self._avp_stage_box,
                          renderer=rend, embedded=True, camera_mode=cam)
            if hasattr(prev, "archetypeDetected"):
                try:
                    prev.archetypeDetected.connect(self._on_preview_archetype_detected)
                except Exception:
                    pass
            self._avp_stage_lay.addWidget(prev, 0, Qt.AlignCenter)
            self._avp_preview = prev
            ms = getattr(self, "_mood_snapshot", None)
            if isinstance(ms, dict) and ms.get("mood") and hasattr(prev, "set_mood"):
                try:
                    prev.set_mood(str(ms["mood"]))
                except Exception:
                    pass
            prev.show()
            on_page = (getattr(self, "stack", None) is not None and self.stack.currentIndex() == self.PAGE_AVATAR)
            if hasattr(prev, "set_paused"):
                prev.set_paused(not on_page)

    def _format_archetype_summary(info: dict) -> str:
        if not isinstance(info, dict) or not info:
            return "Тип: авто-определение 3D-модели"
        lbl = str(info.get("archetypeLabelRu") or info.get("archetype_label") or info.get("archetype") or "3D-модель")
        mouth_raw = str(info.get("mouthSource") or info.get("mouth_source") or "")
        mouth_map = {
            "vrm-expr": "VRM-мимика и речь",
            "morph": "морф-липсинк",
            "jaw-bone": "кость челюсти",
            "expressive-fallback": "авто-мимика",
            "pulse": "пульс-анимация",
        }
        parts = [lbl]
        if mouth_raw:
            parts.append(mouth_map.get(mouth_raw, mouth_raw))
        fingers = int(info.get("fingerCount") or 0)
        if fingers > 0:
            parts.append(f"пальцы: {fingers}")
        springs = int(info.get("springCount") or 0)
        if springs > 0:
            parts.append(f"физика: {springs}")
        if info.get("hasRoboArm"):
            parts.append("манипулятор")
        return " · ".join(parts)

    def _on_preview_archetype_detected(self, info: dict) -> None:
        if hasattr(self, "avp_arch_lbl"):
            self.avp_arch_lbl.setText(self._format_archetype_summary(info))

    def _sync_avatar_preview(self) -> None:
        prev = getattr(self, "_avp_preview", None)
        if prev is None:
            return
        on_page = (getattr(self, "stack", None) is not None and self.stack.currentIndex() == self.PAGE_AVATAR)
        if hasattr(prev, "set_paused"):
            prev.set_paused(not on_page)
        cur = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
        if cur and (alib.is_builtin(cur) or alib.style_ready(cur)):
            prev.set_style(cur)
        rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto")
        if prev._renderer_pref != rend:
            prev.set_renderer(rend)
        cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait")
        prev.set_camera_mode(cam)
        if hasattr(self, "avp_status_lbl"):
            name = alib.MODELS.get(cur, {}).get("name", cur)
            rmode = prev.renderer_mode()
            self.avp_status_lbl.setText(
                f"Активен: {name} · профиль «{getattr(self, '_profile_v', 'default')}» · рендер {rmode}"
            )
        if hasattr(self, "avp_arch_lbl"):
            info = prev.archetype_info() if hasattr(prev, "archetype_info") else alib.inspect_model_metadata(
                alib.resolve_3d_model_path(cur), style_hint=cur
            )
            self.avp_arch_lbl.setText(self._format_archetype_summary(info))

    def _refresh_avatar_page(self) -> None:
        if not hasattr(self, "_avp_grid"):
            return
        self._ensure_avatar_preview()
        self._sync_avatar_preview()
        if hasattr(self, "avp_size_slider"):
            cur_sz = int(self.cfg.get("ui", {}).get("avatar_size", 150) or 150)
            self.avp_size_slider.blockSignals(True)
            self.avp_size_slider.setValue(max(90, min(280, cur_sz)))
            self.avp_size_slider.blockSignals(False)
            self.avp_size_val.setText(f"{self.avp_size_slider.value()} px")
        if hasattr(self, "avp_cam_cmb"):
            cur_cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait")
            idx = self.avp_cam_cmb.findData(cur_cam)
            if idx >= 0:
                self.avp_cam_cmb.blockSignals(True)
                self.avp_cam_cmb.setCurrentIndex(idx)
                self.avp_cam_cmb.blockSignals(False)
        if hasattr(self, "avp_rend_cmb"):
            cur_r = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto")
            idx = self.avp_rend_cmb.findData(cur_r)
            if idx >= 0:
                self.avp_rend_cmb.blockSignals(True)
                self.avp_rend_cmb.setCurrentIndex(idx)
                self.avp_rend_cmb.blockSignals(False)
        if hasattr(self, "avp_cb_show"):
            self.avp_cb_show.blockSignals(True)
            self.avp_cb_show.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
            self.avp_cb_show.blockSignals(False)
        if hasattr(self, "avp_cb_roam"):
            self.avp_cb_roam.blockSignals(True)
            self.avp_cb_roam.setChecked(bool(self.cfg.get("ui", {}).get("avatar_roaming", True)))
            self.avp_cb_roam.blockSignals(False)
        if hasattr(self, "avp_cb_perch"):
            self.avp_cb_perch.blockSignals(True)
            self.avp_cb_perch.setChecked(bool(self.cfg.get("ui", {}).get("avatar_perch", True)))
            self.avp_cb_perch.blockSignals(False)
        self._rebuild_avatar_gallery()
        self._relayout_avatar_page()
        QTimer.singleShot(0, self._relayout_avatar_page)

    def _avatar_avail_width(self) -> int:
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) is not None else 0
        return max(320, self.width() - side - 72)

    def _relayout_avatar_page(self) -> None:
        box = getattr(self, "_avp_top_box", None)
        prev_card = getattr(self, "_avp_prev_card", None)
        if box is None or prev_card is None:
            return
        avail = self._avatar_avail_width()
        stacked = avail < 760
        want_dir = QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight
        if box.direction() != want_dir:
            box.setDirection(want_dir)
            if stacked:
                prev_card.setMinimumWidth(0)
                prev_card.setMaximumWidth(16777215)
            else:
                prev_card.setMinimumWidth(256)
                prev_card.setMaximumWidth(296)
        ctrl_card = getattr(self, "_avp_ctrl_card", None)
        top_host = getattr(self, "_avp_top_host", None)
        if ctrl_card is not None:
            ctrl_w = avail if stacked else max(320, avail - 296 - 14 - 44)
            inner_w = max(240, ctrl_w - 32)
            lay_c = ctrl_card.layout()
            if lay_c is not None:
                h_sum = 86
                for i in range(lay_c.count()):
                    it = lay_c.itemAt(i)
                    if it is None:
                        continue
                    ih = it.heightForWidth(inner_w) if it.hasHeightForWidth() else it.sizeHint().height()
                    h_sum += max(0, ih) + 10
                ctrl_min = max(400, h_sum)
                ctrl_card.setMinimumHeight(ctrl_min)
                if top_host is not None:
                    top_host.setMinimumHeight((400 + ctrl_min + 14) if stacked else ctrl_min)
                    top_host.updateGeometry()
                lay_c.invalidate()
                lay_c.activate()
        box.invalidate()
        box.activate()
        pg_w = top_host.parentWidget() if top_host is not None else box.parentWidget()
        if pg_w is not None:
            sc = pg_w.parentWidget()
            if sc is not None and isinstance(sc.parentWidget(), _AdaptiveScrollArea):
                sc.parentWidget()._fit_content_width()
            elif pg_w.layout() is not None:
                pg_w.layout().invalidate()
                pg_w.layout().activate()
                pg_w.updateGeometry()

    def _relayout_avatar_gallery(self, force: bool = False) -> None:
        grid = getattr(self, "_avp_grid", None)
        cards = getattr(self, "_avp_cards", None)
        if grid is None or not cards:
            return
        host = getattr(self, "_avp_grid_host", None)
        avail = host.width() if (host is not None and host.width() > 80) else (self._avatar_avail_width() - 40)
        cols = 4 if avail >= 1060 else (3 if avail >= 740 else (2 if avail >= 470 else 1))
        if not force and grid.property("cols") == cols:
            return
        grid.setProperty("cols", cols)
        while grid.count():
            grid.takeAt(0)
        for idx, card in enumerate(cards):
            grid.addWidget(card, idx // cols, idx % cols)
        for c in range(4):
            grid.setColumnStretch(c, 1 if c < cols else 0)

    def _set_avatar_gallery_cat(self, cat_id: str) -> None:
        self._avp_cat = cat_id
        for cid, btn in getattr(self, "_avp_cat_btns", {}).items():
            btn.setChecked(cid == cat_id)
        self._rebuild_avatar_gallery()

    def _rebuild_avatar_gallery(self) -> None:
        if not hasattr(self, "_avp_grid"):
            return
        self._avp_cards = []
        self._avp_grid.setProperty("cols", None)
        while self._avp_grid.count():
            item = self._avp_grid.takeAt(0)
            wdg = item.widget()
            if wdg is not None:
                wdg.deleteLater()

        q = self.avp_search.text().strip().lower() if hasattr(self, "avp_search") else ""
        ready_only = bool(self.avp_cb_ready_only.isChecked()) if hasattr(self, "avp_cb_ready_only") else False
        cat = getattr(self, "_avp_cat", "all")
        active_st = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))

        rows = []
        for m in alib.list_models():
            grp = str(m.get("ui_group") or ("builtin" if m.get("builtin") else "casual"))
            if cat != "all" and grp != cat:
                continue
            if ready_only and not m.get("ready"):
                continue
            if q:
                hay = f"{m.get('name', '')} {m.get('style', '')} {m.get('desc', '')}".lower()
                if q not in hay:
                    continue
            rows.append(m)

        if not rows:
            empty = QLabel("По выбранным фильтрам персонажей не найдено.")
            empty.setObjectName("pageSub")
            self._avp_grid.addWidget(empty, 0, 0)
            return
        for idx, m in enumerate(rows):
            st = str(m["style"])
            is_act = (st == active_st)
            is_ready = bool(m.get("ready"))
            is_model = bool(m.get("model_ready"))
            is_rigged = bool(m.get("rigged"))
            is_builtin = bool(m.get("builtin"))
            is_custom = bool(m.get("custom"))

            card = QFrame()
            card.setObjectName("cardActive" if is_act else "card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(6)

            hdr = QHBoxLayout()
            hdr.setSpacing(10)
            thumb = QLabel()
            thumb.setFixedSize(46, 46)
            thumb.setAlignment(Qt.AlignCenter)
            pp = alib.portrait_path(st)
            pm_ok = False
            if pp is not None:
                try:
                    pm = QPixmap(str(pp))
                    if not pm.isNull():
                        sz = 46
                        sc = pm.scaled(sz, sz, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                        rounded = QPixmap(sz, sz)
                        rounded.fill(Qt.transparent)
                        p_th = QPainter(rounded)
                        p_th.setRenderHint(QPainter.Antialiasing, True)
                        clip = QPainterPath()
                        clip.addRoundedRect(QRectF(0.5, 0.5, sz - 1.0, sz - 1.0), 12.0, 12.0)
                        p_th.setClipPath(clip)
                        ox = (sz - sc.width()) // 2
                        oy = (sz - sc.height()) // 2
                        p_th.drawPixmap(ox, oy, sc)
                        p_th.setClipping(False)
                        p_th.setPen(QPen(QColor("#22d3ee" if is_act else "#334155"), 1.4 if is_act else 1.0))
                        p_th.drawPath(clip)
                        p_th.end()
                        thumb.setPixmap(rounded)
                        pm_ok = True
                except Exception:
                    pm_ok = False
            if not pm_ok:
                if st == "android":
                    thumb.setText("BOT")
                    thumb.setStyleSheet(
                        "background: qradialgradient(cx:0.5,cy:0.5,radius:0.65, stop:0 #67e8f9, stop:0.55 #0284c7, stop:1 #0f172a); "
                        "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 23px;"
                    )
                elif st == "aria-3d":
                    thumb.setText("VRM")
                    thumb.setStyleSheet(
                        "background: qradialgradient(cx:0.5,cy:0.5,radius:0.65, stop:0 #38bdf8, stop:0.55 #4f46e5, stop:1 #0f172a); "
                        "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 23px;"
                    )
                else:
                    thumb.setText("3D" if is_model else ("IMG" if is_ready else "CC0"))
                    thumb.setStyleSheet(
                        "background: rgba(6, 182, 212, 0.16); color: #a5f3fc; "
                        "font-weight: 700; font-size: 12px; border-radius: 10px;"
                    )
            hdr.addWidget(thumb)

            title_box = QVBoxLayout()
            title_box.setSpacing(2)
            t_lbl = QLabel(str(m.get("name", st)))
            t_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #ffffff;")
            t_lbl.setWordWrap(True)
            badge_txt = str(m.get("ui_badge") or ("Встроенный" if is_builtin else "CC0 3D"))
            if is_act:
                badge_txt += " · ★ Активен"
            elif not is_builtin and not is_custom:
                if is_model and is_rigged:
                    badge_txt += " · ✓ 3D + Скелет"
                elif is_model:
                    badge_txt += " · ✓ 3D (авто-кости)"
                elif is_ready:
                    badge_txt += " · Только превью (без 3D)"
            elif is_ready:
                badge_txt += " · ✓ Готов"
            b_lbl = QLabel(badge_txt)
            b_lbl.setStyleSheet("font-size: 11px; color: #38bdf8;" if is_act or is_ready else "font-size: 11px; color: #94a3b8;")
            title_box.addWidget(t_lbl)
            title_box.addWidget(b_lbl)
            hdr.addLayout(title_box, 1)
            cl.addLayout(hdr)

            desc_lbl = QLabel(str(m.get("desc", "")))
            desc_lbl.setObjectName("pageSub")
            desc_lbl.setWordWrap(True)
            desc_lbl.setMinimumHeight(32)
            cl.addWidget(desc_lbl)

            _src_url = str(m.get("source_url") or m.get("opensource_url") or m.get("page") or m.get("url") or "").strip()
            _src_name = str(m.get("source") or "").strip()
            if _src_url or _src_name:
                _src_txt = f"{_src_name} · {_src_url}" if (_src_name and _src_url) else (_src_url or _src_name)
                src_lbl = QLabel(_src_txt)
                src_lbl.setStyleSheet("font-size: 10px; color: #7dd3fc;")
                src_lbl.setWordWrap(True)
                src_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                cl.addWidget(src_lbl)
                card.setToolTip(f"{m.get('name', st)}\nИсточник: {_src_txt}\nЛицензия: {m.get('license', '—')}\n{m.get('desc', '')}")
            else:
                card.setToolTip(f"{m.get('name', st)}\n{m.get('desc', '')}")

            act_row = QHBoxLayout()
            act_row.setSpacing(6)
            if is_act:
                if not is_builtin and not is_custom and not is_model:
                    btn = QPushButton("⬇ Скачать 3D")
                    btn.setObjectName("ghost")
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.clicked.connect(lambda _=False, s=st: self._avatar_install(explicit_style=s))
                else:
                    btn = QPushButton("✓ Выбран сейчас")
                    btn.setObjectName("ghost")
                    btn.setEnabled(False)
            elif is_builtin or is_custom or is_model:
                btn = QPushButton("Выбрать")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, s=st: self._select_avatar_style(s))
            else:
                btn = QPushButton("Скачать 3D и выбрать")
                btn.setObjectName("ghost")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, s=st: self._avatar_install(explicit_style=s))
            act_row.addWidget(btn, 1)
            if not is_builtin and not is_custom and is_model and not is_rigged:
                b_up = QPushButton("⟳")
                b_up.setObjectName("miniGhost")
                b_up.setFixedWidth(34)
                b_up.setCursor(Qt.PointingHandCursor)
                b_up.setToolTip("Проверить и скачать версию со скелетом (rigged)")
                b_up.clicked.connect(lambda _=False, s=st: self._avatar_install(explicit_style=s))
                act_row.addWidget(b_up)

            if m.get("custom"):
                b_del = QPushButton("✕")
                b_del.setObjectName("danger")
                b_del.setFixedWidth(34)
                b_del.setCursor(Qt.PointingHandCursor)
                b_del.setToolTip("Удалить импортированный файл")
                b_del.clicked.connect(lambda _=False, s=st: self._avatar_remove_custom(s))
                act_row.addWidget(b_del)

            cl.addLayout(act_row)
            self._avp_cards.append(card)
        self._relayout_avatar_gallery(force=True)
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                ui_tooltips.apply_tooltips_to_tree(self._avp_grid_host, page_title="Персонаж и 3D-аватар")
            except Exception:
                pass

    def _select_avatar_style(self, style: str) -> None:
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
        if hasattr(self, "cmb_avatar_style"):
            idx = self.cmb_avatar_style.findData(style)
            if idx >= 0:
                self.cmb_avatar_style.blockSignals(True)
                self.cmb_avatar_style.setCurrentIndex(idx)
                self.cmb_avatar_style.blockSignals(False)
        if self.avatar is not None:
            self.avatar.set_style(style)
        self._update_avatar_lib_label()
        self._sync_avatar_preview()
        self._rebuild_avatar_gallery()

    def _avatar_remove_custom(self, style: str) -> None:
        if alib.remove_custom(style):
            cur = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
            if cur == style:
                self._select_avatar_style("android")
            else:
                self._refresh_avatar_combo()
                self._sync_avatar_preview()
                self._rebuild_avatar_gallery()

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
