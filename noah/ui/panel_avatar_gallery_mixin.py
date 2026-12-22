""" Panelavatargallerymixin feature mixin."""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame
from PySide6.QtGui import QPixmap, QPainter, QColor, QPainterPath, QPen
from PySide6.QtCore import Qt, QRectF
from . import avatar_lib as alib
from noah import config as cfgmod
from noah.ui import tooltips as ui_tooltips


class _PanelAvatarGalleryMixin:
    """Panel implementation for avatar page composition."""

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
                        p_th.setPen(QPen(QColor("#c49ae3" if is_act else "#53435f"), 1.4 if is_act else 1.0))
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
                        "background: qradialgradient(cx:0.5,cy:0.5,radius:0.65, stop:0 #e4c5fb, stop:0.55 #925abb, stop:1 #21172d); "
                        "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 23px;"
                    )
                elif st == "aria-3d":
                    thumb.setText("VRM")
                    thumb.setStyleSheet(
                        "background: qradialgradient(cx:0.5,cy:0.5,radius:0.65, stop:0 #d8aff4, stop:0.55 #7950a2, stop:1 #21172d); "
                        "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 23px;"
                    )
                else:
                    thumb.setText("3D" if is_model else ("IMG" if is_ready else "CC0"))
                    thumb.setStyleSheet(
                        "background: rgba(168, 111, 208, 0.16); color: #efdcff; "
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
            b_lbl.setStyleSheet("font-size: 11px; color: #d8aff4;" if is_act or is_ready else "font-size: 11px; color: #b5a4c0;")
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
                src_lbl.setStyleSheet("font-size: 10px; color: #dbc0ee;")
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
