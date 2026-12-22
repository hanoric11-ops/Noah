""" Panelbusactionnotificationhandlersmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from noah.ui.panel_components import NotificationBubble
from PySide6.QtWidgets import QListWidgetItem
from PySide6.QtCore import QTimer
from noah.ui.panel_helpers import _qicon
from noah.ui import icons as _icons
import time


class _PanelBusActionNotificationHandlersMixin:
    """Own bus handlers for action notifications."""

    def _handle_bus_action_confirm_request(self, msg: dict, mtype: str) -> None:
        if not self.isVisible() and self.tray is not None:
            self._toast("Ной ждёт подтверждения", str(msg.get("title", "")), 5000)
        if self.island is not None:
            try:
                self.island.model.set_core_state("waiting_confirm", str(msg.get("title") or ""))
                self.island.model.set_confirm_pending({
                    "id": str(msg.get("id") or ""),
                    "action": str(msg.get("action") or ""),
                    "title": str(msg.get("title") or "Разрешить действие?"),
                })
                self.island.refresh_display()
            except Exception:
                pass
        self._confirm_dialog(msg)
        if self.island is not None:
            try:
                self.island.model.clear_confirm_pending(str(msg.get("id") or ""))
                self.island.model.set_core_state(getattr(self, "_last_status_state", "idle"))
                self.island.refresh_display()
            except Exception:
                pass

    def _handle_bus_notify_show(self, msg: dict, mtype: str) -> None:
        profile = msg.get("profile")
        active = getattr(self, "_profile_v", None) or (self.cfg.get("profiles") or {}).get("active") or "default"
        if profile and profile != active:
            return
        text = str(msg.get("text", ""))
        title = str(msg.get("title", "Ной"))
        self._show_banner(title, text)          # плашка в окне — точно видна
        if self.tray is not None:
            self._toast(title, text)             # и в трее тоже
        if self.island is not None:
            try:
                self.island.model.push_alert(title, text, ttl_sec=12.0)
                self.island.refresh_display()
            except Exception:
                pass
        # v0.9.2: облачко у аватара — висит до закрытия, работает даже
        # когда панель свёрнута в трей (просьба хозяина)
        if bool(self.cfg.get("ui", {}).get("notify_bubble", True)):
            NotificationBubble.show_notification(title, text, self._bubble_anchor())
        # v0.9.4: сработавшее напоминание ОЗВУЧАЕТСЯ голосом (локально)
        if bool(self.cfg.get("ui", {}).get("voice_reminders", True)) \
                and self.speaker is not None:
            self.speaker.say(text if "напоминан" in title.lower()
                             else f"{title}. {text}")
        item = QListWidgetItem(f"{time.strftime('%d.%m %H:%M')} — {text}")
        _ic = _qicon("bell") if _icons.has_icon("bell") else _qicon("info")
        if _ic is not None:
            item.setIcon(_ic)
        self.notify_list.insertItem(0, item)

    def _handle_bus_notify_close_all(self, msg: dict, mtype: str) -> None:
        NotificationBubble.close_all()
        if self.island is not None:
            try:
                self.island.model.clear_alert()
                self.island.refresh_display()
            except Exception:
                pass

    def _handle_bus_notifications_list(self, msg: dict, mtype: str) -> None:
        if self._reminder_profile_matches(msg):
            self._fill_notifications(msg.get("items") or [])

    def _handle_bus_action_executed(self, msg: dict, mtype: str) -> None:
        ok = "✔" if msg.get("ok") else "✖"
        args = "; ".join(f"{k}={v}" for k, v in (msg.get("args") or {}).items())
        res_txt = str(msg.get("result", "") or "")
        act_name = str(msg.get("action") or "")
        is_n8n_offline = (
            act_name == "n8n"
            and any(tok in res_txt.lower() for tok in (
                "не подключён", "не запущен", "не отвечает",
                "не удалось соединиться", "не удалось достучаться",
            ))
        )
        badge = "⚙" if is_n8n_offline else ok
        line = f"{badge} [{time.strftime('%H:%M:%S')}] {act_name} {args} → {res_txt}"
        self.log_view.appendPlainText(line)
        self._log_tail.append(line)
        self._log_tail = self._log_tail[-7:]
        self.home_log.setText("\n".join(self._log_tail))
        if is_n8n_offline:
            short_n8n = "n8n не подключён — нужна настройка URL и API-ключа (или запуск n8n)."
            self._toast(APP_NAME, short_n8n, 5000)
            self._show_banner("n8n — подключение", short_n8n, 7000)
            if msg.get("quick"):
                QTimer.singleShot(50, lambda d=res_txt: self._open_n8n_setup_dialog(d))
        elif msg.get("quick") or not msg.get("ok"):
            toast_result = res_txt if len(res_txt) <= 150 else f"{res_txt[:150]}… (полный результат в журнале)"
            banner_result = res_txt if len(res_txt) <= 180 else f"{res_txt[:180]}…"
            self._toast(APP_NAME, f"{ok} {act_name}: {toast_result}", 5000)
            self._show_banner("Быстрое действие", f"{ok} {banner_result}", 6000)
        if msg.get("quick") and hasattr(self, "home_quick_out"):
            self.home_quick_out.setText(f"{badge} {act_name}: {res_txt}")
            self.home_quick_out.show()
