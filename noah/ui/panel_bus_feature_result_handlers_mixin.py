""" Panelbusfeatureresulthandlersmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from pathlib import Path
from PySide6.QtWidgets import QListWidgetItem
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt, QTimer, QUrl


class _PanelBusFeatureResultHandlersMixin:
    """Own bus handlers for feature results."""

    def _handle_bus_core_result(self, msg: dict, mtype: str) -> None:
        rtype = str(msg.get("request_type", ""))
        res = msg.get("result") or {}
        if rtype in ("supervisor.host_add", "supervisor.host_remove") and isinstance(res, dict):
            ok = (res.get("status") == "ok")
            host = str(res.get("host") or "")
            if ok:
                if rtype == "supervisor.host_add" and hasattr(self, "ed_host_add"):
                    self.ed_host_add.clear()
                elif rtype == "supervisor.host_remove" and hasattr(self, "ed_host_remove"):
                    self.ed_host_remove.clear()
                self._refresh_hosts_ui()
                note = (f"Хост «{host}» добавлен в белый список."
                        if rtype == "supervisor.host_add"
                        else f"Хост «{host}» удалён из белого списка.")
            else:
                note = str(res.get("message") or "Операция над списком хостов не выполнена.")
            self._toast(APP_NAME, note, 5000)
        elif rtype in ("supervisor.adapt", "supervisor.set_auto_adapt") and isinstance(res, dict):
            self._refresh_hosts_ui()
            note = str(res.get("message") or "Белый список Надзирателя обновлён.")
            if hasattr(self, "security_out") and rtype == "supervisor.adapt" and res.get("report"):
                rep = res.get("report") or {}
                lines = [note]
                for it in rep.get("added") or []:
                    lines.append(f"  + {it.get('host')} ({it.get('reason')})")
                for it in rep.get("rejected") or []:
                    lines.append(f"  ✖ {it.get('host')} — {it.get('reason')}")
                self.security_out.setPlainText("\n".join(lines))
            self._toast(APP_NAME, note, 4000)

    def _handle_bus_studio_progress(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "studio_prog"):
            self.studio_prog.setValue(int(msg.get("pct") or 0))
            self.studio_prog.show()
        if hasattr(self, "studio_out") and msg.get("note"):
            self.studio_out.appendPlainText(str(msg.get("note")))

    def _handle_bus_studio_result(self, msg: dict, mtype: str) -> None:
        self._studio_set_busy(False)
        res_txt = str(msg.get("message") or "")
        low_res = res_txt.lower()
        ok_flag = bool(msg.get("ok", True)) and not any(
            m in low_res for m in (
                "не найден", "ошибка", "не доступен", "недоступен",
                "отклонил", "не установлен", "нет ни одной", "не удалось",
                "отсутствуют ноды", "не завершилась",
            )
        )
        if hasattr(self, "studio_prog"):
            if ok_flag and msg.get("action") != "status":
                self.studio_prog.setValue(100)
                QTimer.singleShot(1800, lambda: self.studio_prog.hide() if hasattr(self, "studio_prog") else None)
            else:
                self.studio_prog.setValue(0)
                self.studio_prog.hide()
        if hasattr(self, "studio_out"):
            self.studio_out.setPlainText(res_txt)
        if hasattr(self, "studio_gallery_list") and msg.get("gallery") is not None:
            self.studio_gallery_list.clear()
            for item in msg.get("gallery") or []:
                _name = str(item.get("name") or item.get("prompt") or item.get("file") or "?")
                _path = str(item.get("path") or item.get("local_path") or "")
                _label = f"[{item.get('kind')}] {_name} ({_path})" if _path else f"[{item.get('kind')}] {_name}"
                _li = QListWidgetItem(_label)
                _li.setData(Qt.UserRole, _path)
                self.studio_gallery_list.addItem(_li)

    def _handle_bus_appgen_progress(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "appgen_prog"):
            self.appgen_prog.setValue(int(msg.get("pct") or 0))
        if hasattr(self, "appgen_out") and msg.get("note"):
            self.appgen_out.appendPlainText(str(msg.get("note")))

    def _handle_bus_appgen_result(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "appgen_prog") and msg.get("action") == "generate":
            self.appgen_prog.setValue(100 if msg.get("ok", True) else 0)
        if msg.get("action") in ("generate", "stop") and not msg.get("url"):
            self._appgen_last_url = ""
            if msg.get("action") == "stop" and hasattr(self, "appgen_open_url_btn"):
                _has_idx = bool(
                    getattr(self, "_appgen_last_entry", "")
                    and Path(str(getattr(self, "_appgen_last_entry", ""))).is_file()
                )
                self.appgen_open_url_btn.setEnabled(_has_idx)
        if msg.get("action") == "start" and not msg.get("ok", True) and not msg.get("url"):
            self._appgen_last_url = ""
            if hasattr(self, "appgen_open_url_btn"):
                self.appgen_open_url_btn.setEnabled(False)
        if hasattr(self, "appgen_out"):
            self.appgen_out.setPlainText(str(msg.get("message") or ""))
        if msg.get("slug") and hasattr(self, "appgen_name") and msg.get("action") == "generate":
            self.appgen_name.setText(str(msg.get("slug") or ""))
        if msg.get("app_dir"):
            self._appgen_last_dir = str(msg.get("app_dir") or "")
        if msg.get("entry_file"):
            self._appgen_last_entry = str(msg.get("entry_file") or "")
            if hasattr(self, "appgen_open_url_btn"):
                self.appgen_open_url_btn.setEnabled(True)
        if hasattr(self, "appgen_apps_list") and msg.get("apps") is not None:
            self.appgen_apps_list.clear()
            for ap in msg.get("apps") or []:
                _s = str(ap.get("slug") or "")
                _k = str(ap.get("kind") or "web")
                _li = QListWidgetItem(f"{_s} [{_k}]")
                _li.setData(Qt.UserRole, _s)
                self.appgen_apps_list.addItem(_li)
        if msg.get("url"):
            from urllib.parse import urlsplit
            url = str(msg["url"])
            try:
                origin = urlsplit(url)
                if (origin.scheme != "http" or origin.hostname != "127.0.0.1"
                        or origin.username is not None or origin.password is not None or not origin.port
                        or origin.path not in ("", "/") or origin.query or origin.fragment
                        or origin.netloc != f"127.0.0.1:{origin.port}"):
                    return
            except ValueError:
                return
            self._appgen_last_url = url
            if hasattr(self, "appgen_open_url_btn"):
                self.appgen_open_url_btn.setEnabled(True)
            if msg.get("action") in ("start", "preview") and msg.get("ok") is True:
                QDesktopServices.openUrl(QUrl(url))

    def _handle_bus_archmap_result(self, msg: dict, mtype: str) -> None:
        if msg.get("html_path"):
            self._archmap_html_path = str(msg.get("html_path"))
        if msg.get("svg_path"):
            self._archmap_svg_path = str(msg.get("svg_path"))
        if hasattr(self, "archmap_out"):
            self.archmap_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_security_result(self, msg: dict, mtype: str) -> None:
        sec_msg = str(msg.get("message") or "")
        if hasattr(self, "security_out"):
            self.security_out.setPlainText(sec_msg)
        if msg.get("action") == "bug_hunters" and sec_msg:
            self._toast("🐞 Охотники за багами", sec_msg[:180], 6000)
            self._show_banner("🐞 Охотники за багами", sec_msg[:280], 9000)
        if msg.get("artifact_path"):
            self._last_artifact_path = str(msg.get("artifact_path"))
            if hasattr(self, "btn_sec_open_artifact"):
                self.btn_sec_open_artifact.setEnabled(True)
        if msg.get("leftover_paths") is not None or msg.get("leftover_items") is not None:
            raw_paths = [str(p) for p in (msg.get("leftover_paths") or []) if str(p)]
            raw_items = msg.get("leftover_items")
            if isinstance(raw_items, list):
                items = [dict(it) for it in raw_items if isinstance(it, dict)]
            else:
                items = [
                    {"kind": "dir", "path": p, "name": Path(p).name, "size": 0, "files": 0, "age_days": 0}
                    for p in raw_paths
                ]
            if not raw_paths and items:
                raw_paths = [str(it.get("path")) for it in items if it.get("kind") == "dir" and it.get("path")]
            self._sec_leftover_paths = raw_paths
            self._sec_leftover_items = items
            self._sec_leftovers_populate(items)
            if hasattr(self, "btn_sec_clean_leftovers"):
                self.btn_sec_clean_leftovers.setEnabled(bool(self._sec_leftover_paths))
        elif msg.get("action") == "leftovers_clean":
            cleaned = {str(p) for p in (msg.get("cleaned_paths") or []) if str(p)}
            if cleaned:
                self._sec_leftover_paths = [p for p in self._sec_leftover_paths if p not in cleaned]
                self._sec_leftover_items = [
                    it for it in getattr(self, "_sec_leftover_items", [])
                    if str(it.get("path") or "") not in cleaned
                ]
                self._sec_leftovers_populate(self._sec_leftover_items)
            else:
                self._sec_leftover_paths = []
                self._sec_leftover_items = []
                self._sec_leftovers_populate([])
            if hasattr(self, "btn_sec_clean_leftovers"):
                self.btn_sec_clean_leftovers.setEnabled(bool(self._sec_leftover_paths))

    def _handle_bus_helix_result(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "security_out"):
            self.security_out.setPlainText(str(msg.get("message") or ""))

    def _save_n8n_template(self, template: dict) -> str:
        import json
        from PySide6.QtCore import QIODevice, QSaveFile
        from PySide6.QtWidgets import QFileDialog

        filename, _ = QFileDialog.getSaveFileName(self, "Сохранить шаблон n8n", "noah-workflow.json", "JSON (*.json)")
        if not filename:
            return "Экспорт отменён: файл не сохранён."
        if Path(filename).suffix.lower() != ".json":
            return "Шаблон n8n не сохранён: укажите имя файла с расширением .json."
        try:
            data = (json.dumps(template, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
            output = QSaveFile(filename)
            if not output.open(QIODevice.WriteOnly):
                return "Не удалось открыть файл для экспорта шаблона n8n."
            if output.write(data) != len(data):
                output.cancelWriting()
                return "Не удалось записать шаблон n8n."
            if not output.commit():
                return "Не удалось сохранить шаблон n8n; исходный файл не заменён."
        except (OSError, TypeError, ValueError):
            return "Не удалось сохранить шаблон n8n."
        return f"Шаблон сохранён: {filename}\nИмпортируйте JSON в n8n и настройте узлы-заглушки перед активацией."

    def _handle_bus_automation_result(self, msg: dict, mtype: str) -> None:
        action = str(msg.get("action") or "")
        text = str(msg.get("message") or "")
        if action == "wf_export_n8n" and msg.get("ok") and isinstance(msg.get("n8n_template"), dict):
            text = self._save_n8n_template(msg["n8n_template"])
        if hasattr(self, "automation_out"):
            self.automation_out.setPlainText(text)
        if action == "wf_export_n8n":
            return  # Exporting does not change the selected workflow or canvas.
        if action == "wf_trigger":
            run = msg.get("last_run") or {}
            workflows = msg.get("workflows") or []
            selected = getattr(self, "_active_wf_name", "")
            updated = next((wf for wf in workflows if wf.get("id") == run.get("wf_id")
                            and wf.get("name") == selected), None)
            if updated is not None and getattr(self, "wf_canvas", None) is not None:
                self.wf_canvas.set_workflow(updated, run)
        elif msg.get("ok", True) and not action.startswith("wf_kanban_") and (
            msg.get("active_workflow") is not None or action in {"wf_list", "wf_delete"}
        ):
            awf = msg.get("active_workflow")
            if awf is None and isinstance(msg.get("workflows"), list) and msg["workflows"]:
                awf = msg["workflows"][0]
            if isinstance(awf, dict) and awf.get("name"):
                self._active_wf_name = str(awf.get("name") or "")
            elif msg.get("action") == "wf_delete":
                self._active_wf_name = ""
            if getattr(self, "wf_canvas", None) is not None:
                self.wf_canvas.set_workflow(awf, msg.get("last_run"))
        if isinstance(msg.get("kanban"), dict):
            self._fill_kanban_board(msg["kanban"])
        if msg.get("office_url"):
            self._auto_office_url = str(msg.get("office_url"))
            if msg.get("action") == "office_url" and msg.get("office_ready", True):
                QDesktopServices.openUrl(QUrl(self._auto_office_url))
        if str(msg.get("action") or "") == "wf_trigger" and msg.get("message"):
            wf_msg = str(msg.get("message") or "")
            self._show_banner("⚡ Авто-сценарий", wf_msg[:260], 6000)
            if getattr(self, "island", None) is not None and hasattr(self.island, "push_notification"):
                try:
                    self.island.push_notification("⚡ Авто-сценарий", wf_msg[:110], ttl_sec=6.0)
                except Exception:
                    pass

    def _handle_bus_search_agents_result(self, msg: dict, mtype: str) -> None:
        if msg.get("profile") and str(msg["profile"]) != self._profile_v:
            return
        if hasattr(self, "search_agents_out"):
            self.search_agents_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_companion_result(self, msg: dict, mtype: str) -> None:
        txt = str(msg.get("message") or "")
        tgt = str(msg.get("target") or "")
        if tgt == "security" and hasattr(self, "security_out"):
            self.security_out.setPlainText(txt)
        elif tgt == "search_agents" and hasattr(self, "search_agents_out"):
            self.search_agents_out.setPlainText(txt)
        else:
            self._toast(APP_NAME, txt[:220] or "Статус компаньонов обновлён.", 6000)

    def _handle_bus_mind_pro_result(self, msg: dict, mtype: str) -> None:
        if msg.get("script_path"):
            self._mp_script_path = str(msg.get("script_path"))
        if hasattr(self, "mind_pro_out"):
            self.mind_pro_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_relay_status(self, msg: dict, mtype: str) -> None:
        rel = msg.get("relay") or {}
        if hasattr(self, "lbl_relay_status"):
            lan_hint = ""
            try:
                from noah.remote import DEFAULT_PORT, lan_ip_candidates
                rport = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
                lan_ip = lan_ip_candidates()[0]
                lan_hint = f" · LAN-пульт: http://{lan_ip}:{rport}/"
            except Exception:
                pass
            if rel.get("connected"):
                self.lbl_relay_status.setText(
                    f"Статус релея: онлайн ({rel.get('ws_url') or ''}, запросов: {rel.get('requests_proxied', 0)}){lan_hint}."
                )
            elif rel.get("last_error"):
                self.lbl_relay_status.setText(f"Статус релея: {rel.get('last_error')}{lan_hint}")
            elif rel.get("configured"):
                self.lbl_relay_status.setText(f"Статус релея: ожидание подключения ({rel.get('ws_url') or ''}){lan_hint}.")
            else:
                self.lbl_relay_status.setText(f"Статус релея: выключен (резерв — Telegram Bot API){lan_hint}.")

    def _handle_bus_usage_clear_result(self, msg: dict, mtype: str) -> None:
        status_text = str(msg.get("message") or "")
        if hasattr(self, "lbl_usage_status") and status_text:
            self.lbl_usage_status.setText(status_text)
        if msg.get("ok"):
            self._toast(APP_NAME, status_text or "Данные активности удалены.", 5000)
        else:
            self._toast(APP_NAME, status_text or "Не удалось удалить данные активности.", 6000)

    def _handle_bus_support_status(self, msg: dict, mtype: str) -> None:
        self._apply_support_status(msg)

    def _handle_bus_support_preview(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "sup_preview_out"):
            self.sup_preview_out.setPlainText(str(msg.get("text") or ""))

    def _handle_bus_support_sent(self, msg: dict, mtype: str) -> None:
        info_txt = str(msg.get("message") or "")
        if hasattr(self, "sup_status_lbl"):
            self.sup_status_lbl.setText(info_txt)
        self._apply_support_status(msg)
        if msg.get("ok"):
            if hasattr(self, "sup_subject_ed"):
                self.sup_subject_ed.clear()
            if hasattr(self, "sup_body_ed"):
                self.sup_body_ed.clear()
        self._toast(APP_NAME, info_txt or "Обращение обработано.", 6000)

    def _handle_bus_support_flush_result(self, msg: dict, mtype: str) -> None:
        info_txt = str(msg.get("message") or "")
        if hasattr(self, "sup_status_lbl") and info_txt:
            self.sup_status_lbl.setText(info_txt)
        self._apply_support_status(msg)
        if info_txt:
            self._toast(APP_NAME, info_txt, 5000)

    def _handle_bus_home_widgets(self, msg: dict, mtype: str) -> None:
        self._apply_home_widgets(msg)

    def _handle_bus_translator_result(self, msg: dict, mtype: str) -> None:
        self._apply_translator_result(msg)

    def _handle_bus_game_coach_result(self, msg: dict, mtype: str) -> None:
        advice = str(msg.get("advice") or "")
        if not advice and msg.get("game"):
            advice = f"🎮 Определена игра: {msg.get('game')} ({msg.get('genre') or '—'})"
        if not advice:
            advice = str(msg.get("message") or msg.get("error") or "")
        if advice:
            self._show_banner("🎮 Игровой коуч", advice[:320], 6000)
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(advice)
            if getattr(self, "island", None) is not None and hasattr(self.island, "push_notification"):
                hud = msg.get("hud") if isinstance(msg.get("hud"), dict) else {}
                hud_title = str(hud.get("title") or "🎮 Игровой коуч")
                hud_text = str(hud.get("text") or advice[:96])
                hud_ttl = float(hud.get("ttl_sec") or 5.0)
                self.island.push_notification(hud_title, hud_text, ttl_sec=hud_ttl)

    def _handle_bus_teach_state(self, msg: dict, mtype: str) -> None:
        self._apply_teach_state(msg)

    def _handle_bus_companion_life_group_69(self, msg: dict, mtype: str) -> None:
        ev = msg.get("event") if isinstance(msg.get("event"), dict) else None
        st = msg.get("status") if isinstance(msg.get("status"), dict) else None
        ms = msg.get("mood_state") if isinstance(msg.get("mood_state"), dict) else (st.get("mood_state") if st else None)
        if ms:
            self._apply_mood_state(ms)
        self._apply_proactive_event(ev, st)
        if ev:
            ttl = str(ev.get("title") or APP_NAME)
            txt = str(ev.get("text") or "")
            emo = str(ev.get("emotion") or "happy")
            sact = ev.get("suggested_action") if isinstance(ev.get("suggested_action"), dict) else None
            if self.avatar is not None:
                try:
                    if hasattr(self.avatar, "set_proactive_hint"):
                        self.avatar.set_proactive_hint(ttl, txt, action=sact, emotion=emo, duration_s=18.0)
                    elif hasattr(self.avatar, "set_emotion"):
                        self.avatar.set_emotion(emo, 6.0)
                except Exception:
                    pass
            self._show_banner(ttl, txt, 9000)
            if self.island is not None:
                try:
                    if hasattr(self.island, "push_proactive"):
                        self.island.push_proactive(ev, ttl_sec=20.0)
                    elif hasattr(self.island, "show_notification"):
                        self.island.show_notification(ttl, txt)
                except Exception:
                    pass
