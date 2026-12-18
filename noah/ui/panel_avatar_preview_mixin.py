""" Panelavatarpreviewmixin feature mixin."""
from __future__ import annotations

from .avatar import Avatar
from PySide6.QtWidgets import QBoxLayout
from PySide6.QtCore import Qt, QTimer
from noah.ui.panel_components import _AdaptiveScrollArea
from . import avatar_lib as alib


class _PanelAvatarPreviewMixin:
    """Panel implementation for avatar page composition."""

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

    @staticmethod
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
