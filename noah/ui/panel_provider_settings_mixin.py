""" Panelprovidersettingsmixin feature mixin."""
from __future__ import annotations

from noah.ui.panel_components import _KeyTestWorker, _ModelPickWorker
from PySide6.QtWidgets import QLineEdit, QPushButton, QComboBox, QMessageBox
from noah.ui.panel_helpers import requests
import json
import threading


class _PanelProviderSettingsMixin:
    """Panel implementation for this runtime concern."""

    def _refresh_models(self) -> None:
        cur_txt = self.cb_model.currentText().strip() if hasattr(self, "cb_model") else ""
        self.cb_model.blockSignals(True)
        try:
            self.cb_model.clear()
            self.cb_model.addItem("auto")
            seen = {"auto"}
            # Локальные GGUF-модели из каталога / modelstore
            try:
                from noah import modelstore
                for st in modelstore.installed_models():
                    if st.model_id not in seen:
                        seen.add(st.model_id)
                        self.cb_model.addItem(st.model_id)
                if "bonsai-2.5-27b-q2" not in seen:
                    seen.add("bonsai-2.5-27b-q2")
                    self.cb_model.addItem("bonsai-2.5-27b-q2")
            except Exception:
                pass
            base = self.ed_base_url.text().rstrip("/")
            try:
                r = requests.get(f"{base}/api/tags", timeout=3)
                for m in r.json().get("models", []):
                    name = str(m.get("name", "")).strip()
                    if name and name not in seen:
                        seen.add(name)
                        self.cb_model.addItem(name)
            except Exception:
                pass
            try:
                r2 = requests.get(f"{base}/v1/models", timeout=3)
                for m in r2.json().get("data", []):
                    name = str(m.get("id", "")).strip()
                    if name and name not in seen:
                        seen.add(name)
                        self.cb_model.addItem(name)
            except Exception:
                pass
            if cur_txt:
                idx = self.cb_model.findText(cur_txt)
                if idx >= 0:
                    self.cb_model.setCurrentIndex(idx)
                else:
                    self.cb_model.setEditText(cur_txt)
            if hasattr(self, "chat_model_cb"):
                self.chat_model_cb.blockSignals(True)
                try:
                    chat_cur = self.chat_model_cb.currentText().strip()
                    self.chat_model_cb.clear()
                    for i in range(self.cb_model.count()):
                        it_m = self.cb_model.itemText(i).strip()
                        if it_m and self.chat_model_cb.findText(it_m) < 0:
                            self.chat_model_cb.addItem(it_m)
                    pick_m = chat_cur or cur_txt
                    if pick_m and self.chat_model_cb.findText(pick_m) >= 0:
                        self.chat_model_cb.setCurrentText(pick_m)
                    elif self.chat_model_cb.count() > 0:
                        self.chat_model_cb.setCurrentIndex(0)
                finally:
                    self.chat_model_cb.blockSignals(False)
        finally:
            self.cb_model.blockSignals(False)

    @staticmethod
    def _autostrip(edit: QLineEdit) -> None:
        """Убирает пробелы в начале/конце ключа сразу после правки —
        случайный хвостовой пробел больше не ломает проверку."""
        edit.editingFinished.connect(lambda: edit.setText(edit.text().strip()))

    def _sync_model_default(self, provider: str, model_edit: QLineEdit) -> None:
        """При смене провайдера подставляет его модель по умолчанию — но только
        если поле пустое или в нём модель другого пресета (ничего не затирает)."""
        try:
            from noah.brains.openai_cloud import PRESETS
            known = {str(p.get("default_model", "")) for p in PRESETS.values()} | {"bonsai-2.5-27b-q2"}
            cur = model_edit.text().strip()
            if str(provider) == "llamacpp":
                if not cur or cur in known:
                    model_edit.setText("bonsai-2.5-27b-q2")
                return
            preset = PRESETS.get(str(provider))
            if not preset:
                return
            if not cur or cur in known:
                model_edit.setText(str(preset["default_model"]))
        except Exception:
            pass

    def _mk_test_btn(self, tag: str, provider_w: QComboBox, key_w: QLineEdit,
                     model_w: QLineEdit, base_w: QLineEdit | None = None) -> QPushButton:
        """Кнопка «Проверить» — тестирует текущие значения полей (до сохранения)."""
        btn = QPushButton("Проверить")
        btn.setObjectName("ghost")
        btn.setToolTip("Короткий запрос к API: живой ли ключ. Ной сам опознаёт платформу "
                       "по виду ключа и сам подбирает модель, если сервер её не знает")
        if not hasattr(self, "_test_fix_targets"):
            self._test_fix_targets: dict[str, tuple] = {}
        self._test_fix_targets[tag] = (provider_w, model_w)

        def go() -> None:
            base = base_w.text() if base_w is not None else \
                str(self.cfg["brains"]["cloud"].get("base_url", ""))
            self._run_key_test(tag, provider_w.currentText(), key_w.text(),
                               model_w.text(), base, btn)

        btn.clicked.connect(go)
        self._test_btns[tag] = btn
        return btn

    def _mk_pick_btn(self, tag: str, provider_w: QComboBox, key_w: QLineEdit,
                     model_w: QLineEdit, base_w: QLineEdit | None = None) -> QPushButton:
        """Кнопка «Подобрать модель» — спрашивает у API список моделей (GET /models)
        и подставляет бесплатную (flash / :free / llama)."""
        btn = QPushButton("Подобрать")
        btn.setObjectName("ghost")
        btn.setToolTip("Спросить у API список моделей и подставить бесплатную "
                       "(flash / :free / llama) — имя модели выбирать на сайте не нужно")

        def go() -> None:
            base = base_w.text() if base_w is not None else \
                str(self.cfg["brains"]["cloud"].get("base_url", ""))
            btn.setEnabled(False)
            btn.setText("ищу…")
            worker = _ModelPickWorker(tag, provider_w.currentText(),
                                      key_w.text().strip(), base)
            self._test_workers.append(worker)
            worker.done.connect(
                lambda rep, mw=model_w, b=btn: self._pick_done(rep, mw, b))
            threading.Thread(target=worker.run, daemon=True).start()

        btn.clicked.connect(go)
        return btn

    def _pick_done(self, report: str, model_w: QLineEdit, btn: QPushButton) -> None:
        btn.setEnabled(True)
        btn.setText("Подобрать")
        kind, model, info = (report.split("|", 2) + [""] * 2)[:3]
        if model:
            model_w.setText(model)
        if kind == "ok":
            QMessageBox.information(
                self, "Подбор модели",
                f"Подобрал бесплатную модель: {model}\n({info})\n\n"
                "Настройки сохраняются автоматически.")
        else:
            QMessageBox.warning(
                self, "Подбор модели",
                f"Подставил бесплатную из встроенного списка: {model}\n"
                f"({info})\n\nНастройки сохраняются автоматически.")

    def _run_key_test(self, tag: str, provider: str, api_key: str,
                      model: str, base_url: str, btn: QPushButton) -> None:
        btn.setEnabled(False)
        btn.setText("идёт…")
        worker = _KeyTestWorker(tag, provider, api_key, model, base_url)
        self._test_workers.append(worker)          # держим ссылку — не даст собрать GC
        worker.done.connect(lambda t, report, b=btn: self._test_done(t, report, b))
        threading.Thread(target=worker.run, daemon=True).start()

    def _test_done(self, tag: str, report: str, btn: QPushButton) -> None:
        btn.setEnabled(True)
        btn.setText("Проверить")
        parts = report.split("|", 2)
        kind = parts[0] if parts else "err"
        msg = parts[1] if len(parts) > 1 else ""
        fix_s = parts[2] if len(parts) > 2 else "{}"
        fixed = ""
        try:
            fix = json.loads(fix_s) if fix_s else {}
        except Exception:
            fix = {}
        if isinstance(fix, dict) and fix.get("provider"):
            targets = (self._test_fix_targets.get(tag)
                       if hasattr(self, "_test_fix_targets") else None)
            if targets:
                provider_w, model_w = targets
                provider_w.setCurrentText(str(fix["provider"]))
                if fix.get("model"):
                    model_w.setText(str(fix["model"]))
                fixed = ("\n\nПоля «Провайдер» и «Модель» обновлены автоматически — "
                         "настройки сохранятся и применятся автоматически.")
        if kind == "ok":
            QMessageBox.information(self, "Проверка ключа", msg + fixed)
        else:
            QMessageBox.warning(self, "Проверка ключа", msg + fixed)
