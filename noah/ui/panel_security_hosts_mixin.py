""" Panelsecurityhostsmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from noah import config as cfgmod
from noah import i18n as i18nmod
from noah import supervisor as supervisor_mod


class _PanelSecurityHostsMixin:
    """Panel implementation for this runtime concern."""

    def _host_add_clicked(self) -> None:
        host = (self.ed_host_add.text() or "").strip()
        if not host:
            return
        who = str(((self.cfg.get("profiles", {}) or {})
                   .get("data", {}) or {})
                  .get(str((self.cfg.get("profiles", {}) or {})
                           .get("active", "default")), {})
                  .get("user_name", "")) or ""
        self.bus.send({"type": "supervisor.host_add", "host": host, "who": who})

    def _relay_reconnect_clicked(self) -> None:
        raw_url = (self.ed_relay_url.text() or "").strip() if hasattr(self, "ed_relay_url") else ""
        if raw_url:
            try:
                from noah.remote.relay_client import extract_relay_host
                host = extract_relay_host(raw_url)
                if host:
                    self.bus.send({"type": "supervisor.host_add", "host": host, "who": "owner_relay"})
            except Exception:
                pass
        self._save_settings(silent=True)
        self.bus.send({"type": "relay.reconnect"})

    def _open_mobile_remote_clicked(self) -> None:
        """Открыть локальный адрес мобильного пульта в браузере и скопировать noah://connect."""
        self._copy_mobile_pairing_clicked()
        try:
            from noah.remote import DEFAULT_PORT, lan_ip_candidates
            rport = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
            lan_ip = lan_ip_candidates()[0]
            url = f"http://{lan_ip}:{rport}/"
            if hasattr(self, "lbl_mobile_lan"):
                self.lbl_mobile_lan.setText(
                    f"Мобильный пульт: {url} (ссылка noah://connect скопирована в буфер обмена)"
                )
            QDesktopServices.openUrl(QUrl(url))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть пульт: {exc}", 5000)

    def _mobile_pairing_request(self, action: str, *, screen: bool = False, control: bool = False) -> dict:
        import requests
        from noah.hub import _token_path
        from noah.remote import effective_remote_port
        token = _token_path().read_text(encoding="utf-8").strip()
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(
                f"http://127.0.0.1:{effective_remote_port(self.cfg)}/api/mobile-pairing/{action}",
                headers={"X-Noah-Token": token}, json={"control": True} if control else {"screen": True} if screen else {}, timeout=2, allow_redirects=False,
            )
            return response.json()

    def _show_mobile_pairing_qr(self, *, screen: bool = False, control: bool = False) -> None:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout
        try:
            from io import BytesIO
            import qrcode
            if control:
                from PySide6.QtWidgets import QMessageBox
                if QMessageBox.question(self, "Разрешить управление ПК?",
                        "Телефон сможет видеть экран, нажимать кнопки мыши и вводить текст на ПК до 10 минут. Разрешить?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                result = self._mobile_pairing_request("issue", control=True)
            elif screen:
                result = self._mobile_pairing_request("issue", screen=True)
            else:
                result = self._mobile_pairing_request("issue")
            if not result.get("ok"):
                self._toast(APP_NAME, str(result.get("error") or "Не удалось создать QR."), 5000)
                return
            image = BytesIO()
            qrcode.make(result["uri"], box_size=5, border=4).save(image, format="PNG")
            pix = QPixmap()
            if not pix.loadFromData(image.getvalue(), "PNG"):
                raise ValueError("QR image unavailable")
        except Exception:
            self._toast(APP_NAME, "QR недоступен. Проверьте, что мобильный пульт запущен и установлен пакет qrcode.", 5000)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Подключить телефон к Ною")
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(9)
        dialog.setMinimumWidth(390)
        if result.get("control"):
            title, permission = "Управление ПК · до 10 минут", "Экран, мышь и клавиатура после подключения."
        elif result.get("screen"):
            title, permission = "Просмотр экрана · до 10 минут", "Только прямой эфир первого монитора, без управления."
        else:
            title, permission = "Подключение телефона", "Чат и файлы. Экран и управление не разрешены."
        heading = QLabel(title)
        heading.setObjectName("groupTitle")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        scope = QLabel(permission)
        scope.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scope.setWordWrap(True)
        layout.addWidget(scope)
        intro = QLabel("На телефоне: NoahMobile → «Сканировать QR». Для первого подключения нужна общая локальная сеть.")
        intro.setObjectName("pageSub")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        qr = QLabel()
        qr.setAccessibleName("Одноразовый QR подключения к Ною")
        qr.setPixmap(pix)
        qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(qr)
        counter = QLabel()
        counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(counter)
        hint = QLabel(("После сопряжения чат и файлы доступны через настроенный HTTPS-релей. "
                       if result.get("via_relay") else "Этот код подключает телефон только в локальной сети. ")
                      + "Не пересылайте и не сохраняйте QR.")
        hint.setObjectName("pageSub")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        close = QPushButton("Закрыть")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        from time import monotonic
        deadline = monotonic() + int(result.get("expires_in") or 120)
        timer = QTimer(dialog)
        timer.setInterval(250)

        def update():
            import math
            remaining = max(0, math.ceil(deadline - monotonic()))
            counter.setText(f"Одноразовый код · осталось {remaining} сек." if remaining else "Код истёк. Откройте окно снова.")
            if not remaining:
                qr.clear()
                timer.stop()

        timer.timeout.connect(update)
        update()
        timer.start()
        dialog.exec()

    def _revoke_mobile_screen(self) -> None:
        try:
            ok = self._mobile_pairing_request("revoke-screen").get("ok")
        except Exception:
            ok = False
        self._toast(APP_NAME, "Просмотр экрана отключён." if ok else "Не удалось отключить просмотр экрана.", 5000)

    def _revoke_mobile_pairing(self) -> None:
        try:
            result = self._mobile_pairing_request("revoke")
            text = "QR-подключения телефонов отключены." if result.get("ok") else "Не удалось отключить телефоны."
        except Exception:
            text = "Не удалось отключить телефоны: мобильный пульт недоступен."
        self._toast(APP_NAME, text, 5000)

    def _copy_mobile_pairing_clicked(self) -> None:
        self._save_settings(silent=True)
        try:
            from noah.remote import DEFAULT_PORT, build_mobile_connect_uri, lan_ip_candidates
            rport = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
            uri = build_mobile_connect_uri(
                port=rport,
                relay_url=(self.ed_relay_url.text() or "").strip() if hasattr(self, "ed_relay_url") else "",
                relay_key=(self.ed_relay_client_key.text() or "").strip() if hasattr(self, "ed_relay_client_key") else "",
                node_id=(self.ed_relay_node.text() or "").strip() if hasattr(self, "ed_relay_node") else "default",
            )
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(uri)
            lan_ip = lan_ip_candidates()[0]
            if hasattr(self, "lbl_relay_status"):
                self.lbl_relay_status.setText(
                    f"Ссылка noah://connect скопирована в буфер (LAN: {lan_ip}:{rport}). "
                    "В приложении NoahMobile нажмите «Вставить конфиг с ПК»."
                )
        except Exception as exc:
            if hasattr(self, "lbl_relay_status"):
                self.lbl_relay_status.setText(f"Не удалось собрать конфиг для телефона: {exc}")

    def _host_remove_clicked(self) -> None:
        host = (self.ed_host_remove.text() or "").strip()
        if not host:
            return
        who = str(((self.cfg.get("profiles", {}) or {})
                   .get("data", {}) or {})
                  .get(str((self.cfg.get("profiles", {}) or {})
                           .get("active", "default")), {})
                  .get("user_name", "")) or ""
        self.bus.send({"type": "supervisor.host_remove", "host": host, "who": who})

    def _filter_hosts_view(self, query: str = "") -> None:
        if not hasattr(self, "ed_hosts"):
            return
        try:
            _hosts = supervisor_mod.get_allowed_hosts()
            q = (query or "").strip().lower()
            if q:
                _hosts = [(h, w) for h, w in _hosts if q in str(h).lower() or q in str(w).lower()]
            self.ed_hosts.setPlainText(
                "\n".join(f"{h} — {w}" if w else str(h) for h, w in _hosts)
            )
        except Exception:
            pass

    def _refresh_hosts_ui(self) -> None:
        try:
            _hosts = supervisor_mod.get_allowed_hosts()
            _wl = supervisor_mod.verify_whitelist_integrity()
            _auto_on = supervisor_mod.is_auto_adapt_enabled()
            _safe_all = supervisor_mod.is_allow_all_safe_sites()
            _locked = supervisor_mod.is_whitelist_locked()
            _q = (self.ed_host_filter.text() if hasattr(self, "ed_host_filter") else "")
            self._filter_hosts_view(_q)
            if hasattr(self, "lbl_hosts_hint"):
                self.lbl_hosts_hint.setText(
                    f"Адреса, куда Ной может иметь дело: {_wl.get('base_count', 0)} базовых + "
                    f"{_wl.get('auto_count', 0)} автоадаптировано + {_wl.get('extra_count', 0)} добавлено. "
                    "Любое изменение логируется в data/supervisor.db и journal.log."
                )
            if hasattr(self, "lbl_guard_summary"):
                self.lbl_guard_summary.setText(
                    f"🛡 {'Строгий режим' if _locked else 'Активен'} · "
                    f"{len(_hosts)} доменов · автоадаптация {'ВКЛ' if _auto_on else 'ВЫКЛ'} · "
                    f"безопасные сайты {'ВКЛ' if _safe_all else 'по списку'}"
                )
            if hasattr(self, "lbl_sec_guard_status"):
                self.lbl_sec_guard_status.setText(
                    f"Режим: {'ЗАБЛОКИРОВАН (строгий)' if _locked else 'Активен'} | "
                    f"Автоадаптация: {'ВКЛ' if _auto_on else 'ВЫКЛ'} | "
                    f"Все безопасные сайты: {'ВКЛ' if _safe_all else 'ВЫКЛ'} | "
                    f"Доменов всего: {len(_hosts)} (база: {_wl.get('base_count', 0)}, "
                    f"авто: {_wl.get('auto_count', 0)}, свои: {_wl.get('extra_count', 0)})"
                )
            for _cb in (getattr(self, "cb_auto_adapt", None), getattr(self, "cb_sec_auto_adapt", None)):
                if _cb is not None:
                    _cb.blockSignals(True)
                    _cb.setChecked(_auto_on)
                    _cb.blockSignals(False)
            for _cb2 in (getattr(self, "cb_allow_safe_sites", None), getattr(self, "cb_sec_allow_safe_sites", None)):
                if _cb2 is not None:
                    _cb2.blockSignals(True)
                    _cb2.setChecked(_safe_all)
                    _cb2.blockSignals(False)
            if hasattr(self, "titlebar") and hasattr(self.titlebar, "guard_btn"):
                lang = getattr(self, "_ui_lang", "ru")
                self.titlebar.guard_btn.setText(i18nmod.tr("guard.chip", lang, n=len(_hosts)))
                self.titlebar.guard_btn.setObjectName("guardBadgeWarn" if _locked else "guardBadge")
                self.titlebar.guard_btn.style().unpolish(self.titlebar.guard_btn)
                self.titlebar.guard_btn.style().polish(self.titlebar.guard_btn)
        except Exception:
            pass

    def _adapt_hosts_clicked(self) -> None:
        try:
            rep = supervisor_mod.adapt_whitelist_from_config(cfgmod.load(), who="panel_adapt")
            self._refresh_hosts_ui()
            summary = str(rep.get("summary") or "Адаптация завершена.")
            if hasattr(self, "security_out"):
                lines = [summary]
                for it in rep.get("added") or []:
                    lines.append(f"  + {it.get('host')} ({it.get('reason')}, доверие {it.get('score')}/100)")
                for it in rep.get("rejected") or []:
                    lines.append(f"  ✖ {it.get('host')} — отклонено ({it.get('reason')})")
                self.security_out.setPlainText("\n".join(lines))
            self._toast(APP_NAME, summary, 5000)
        except Exception as exc:
            self._toast(APP_NAME, f"Ошибка автоадаптации: {exc}", 5000)

    def _sec_auto_adapt_toggled(self, checked: bool) -> None:
        try:
            r = supervisor_mod.set_auto_adapt_enabled(bool(checked), who="security_panel")
            if r.get("ok") and checked:
                supervisor_mod.adapt_whitelist_from_config(cfgmod.load(), who="security_panel")
            self._refresh_hosts_ui()
            self.bus.send({"type": "supervisor.set_auto_adapt", "enabled": bool(checked), "who": "security_panel"})
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось изменить автоадаптацию: {exc}", 4000)

    def _sec_allow_safe_toggled(self, checked: bool) -> None:
        try:
            supervisor_mod.set_allow_all_safe_sites(bool(checked), who="security_panel")
            self._refresh_hosts_ui()
            self.bus.send({"type": "supervisor.set_allow_all_safe", "enabled": bool(checked), "who": "security_panel"})
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось изменить режим безопасных сайтов: {exc}", 4000)

    def _show_external_links_clicked(self) -> None:
        try:
            from noah.ext_links import get_project_external_links as _get_ext_links
            ext = _get_ext_links()
            lines = [
                f"Проверенные источники моделей и 3D-ассетов (всего: {ext['total']}, "
                f"все в белом списке: {'ДА' if ext['all_whitelisted'] else 'ЕСТЬ БЛОКИРОВКИ'}):",
                "",
                "── HuggingFace (LLM, Vision, речь и зеркала) ──",
            ]
            for it in ext.get("huggingface") or []:
                lines.append(f"  • {it['title']}: {it['url']}")
            lines.append("")
            lines.append("── GitHub (движки, код проекта и 3D-коллекции) ──")
            for it in ext.get("github") or []:
                lines.append(f"  • {it['title']}: {it['url']}")
            lines.append("")
            lines.append("── 3D-модели и Web3D-каталоги (аватары и сцены) ──")
            for it in ext.get("models_3d") or []:
                lines.append(f"  • {it['title']} — {it['url']} ({it.get('where', '')})")
            if hasattr(self, "security_out"):
                self.security_out.setPlainText("\n".join(lines))
            self.bus.send({"type": "security.action", "action": "external_links"})
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось собрать ссылки проекта: {exc}", 4000)

    def _sec_assess_host_clicked(self) -> None:
        target = (self.ed_sec_host.text() or "").strip() if hasattr(self, "ed_sec_host") else ""
        if not target:
            if hasattr(self, "security_out"):
                self.security_out.setPlainText("Введите домен или URL для оценки безопасности Надзирателем.")
            return
        try:
            v = supervisor_mod.assess_host_safety(target)
            already = supervisor_mod.is_host_allowed(v.get("host") or target)
            _is_ok = bool(v.get("allowed", v.get("safe")))
            lines = [
                f"Проверка домена: {v.get('host') or target}",
                f"Статус в whitelist: {'УЖЕ РАЗРЕШЁН' if already else 'НЕ В СПИСКЕ'}",
                f"Вердикт Надзирателя: {'✅ БЕЗОПАСЕН' if _is_ok else '⛔ ЗАБЛОКИРОВАН'} (доверие: {v.get('score', 0)}/100)",
                f"Причина: {v.get('reason', '—')}",
            ]
            if v.get("warnings"):
                lines.append("Предупреждения: " + "; ".join(str(x) for x in v.get("warnings")))
            if hasattr(self, "security_out"):
                self.security_out.setPlainText("\n".join(lines))
        except Exception as exc:
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(f"Ошибка проверки домена: {exc}")

    def _sec_add_host_clicked(self) -> None:
        target = (self.ed_sec_host.text() or "").strip() if hasattr(self, "ed_sec_host") else ""
        if not target:
            return
        try:
            v = supervisor_mod.assess_host_safety(target)
            clean = str(v.get("host") or target)
            if not v.get("allowed", v.get("safe")):
                if hasattr(self, "security_out"):
                    self.security_out.setPlainText(
                        f"Отказ: домен «{clean}» отклонён Надзирателем ({v.get('reason')})."
                    )
                self._toast(APP_NAME, f"Небезопасный домен отклонён: {v.get('reason')}", 5000)
                return
            self.bus.send({"type": "supervisor.host_add", "host": clean, "who": "security_panel"})
            self.ed_sec_host.clear()
        except Exception as exc:
            self._toast(APP_NAME, f"Ошибка добавления домена: {exc}", 5000)

    def _show_whitelist_blocks(self) -> None:
        try:
            blocks = supervisor_mod.get_recent_whitelist_blocks(25)
            if not blocks:
                txt = "Заблокированных обращений по белому списку за эту сессию не зафиксировано."
            else:
                lines = [f"Недавние блокировки по белому списку ({len(blocks)}):"]
                for b in blocks:
                    lines.append(
                        f"• [{b.get('channel') or 'сеть'}] {b.get('service') or b.get('host') or b.get('url')} — "
                        f"{b.get('reason') or 'не внесён в белые списки'}"
                    )
                txt = "\n".join(lines)
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(txt)
        except Exception as exc:
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(f"Ошибка чтения журнала блокировок: {exc}")

    def _security_check_url_clicked(self) -> None:
        val = (self.ed_sec_check.text() or "").strip() if hasattr(self, "ed_sec_check") else ""
        if not val:
            if hasattr(self, "lbl_sec_check"):
                self.lbl_sec_check.setText("Введите URL для быстрой проверки (без сетевого запроса).")
            return
        try:
            from noah.actions.security_audit import check_url
            out = check_url(val, online=False)
        except Exception as exc:
            out = f"Ошибка проверки URL: {exc}"
        if hasattr(self, "lbl_sec_check"):
            self.lbl_sec_check.setText(out)

    def _security_reverse_audit_clicked(self) -> None:
        val = (self.ed_sec_check.text() or "").strip() if hasattr(self, "ed_sec_check") else ""
        if not val:
            if hasattr(self, "lbl_sec_check"):
                self.lbl_sec_check.setText("Укажите путь к файлу для статического реверс-аудита.")
            return
        try:
            from noah.actions.security_audit import reverse_audit
            out = reverse_audit(val)
        except Exception as exc:
            out = f"Ошибка реверс-аудита: {exc}"
        if hasattr(self, "lbl_sec_check"):
            self.lbl_sec_check.setText(out)
