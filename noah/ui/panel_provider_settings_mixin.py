""" Panelprovidersettingsmixin feature mixin."""
from __future__ import annotations

from noah.ui.panel_components import _KeyTestWorker, _ModelPickWorker
from PySide6.QtWidgets import QLineEdit, QPushButton, QComboBox, QMessageBox
import json
import threading


class _PanelProviderSettingsMixin:
    """Panel implementation for this runtime concern."""

    def _refresh_models(self) -> None:
        from PySide6.QtCore import QTimer
        from noah.brains.local_catalog import discover_local_endpoint

        engine = self.cmb_local_provider.currentText()
        base = self.ed_base_url.text().strip()
        model = self.cb_model.currentText().strip()
        job = object()
        self._local_model_refresh = job
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setToolTip("Запрос списка у выбранного сервера…")
        result = []

        def fetch():
            try:
                result.append((*discover_local_endpoint(engine, base, model), ""))
            except (ValueError, OSError) as exc:
                result.append((base, None, str(exc) if isinstance(exc, ValueError) else ""))

        def finish():
            if self._local_model_refresh is not job:
                return
            if not result:
                QTimer.singleShot(100, self, finish)
                return
            self.refresh_btn.setEnabled(True)
            if (self.cmb_local_provider.currentText(), self.ed_base_url.text().strip()) != (engine, base):
                return
            found_base, models, error = result[0]
            self.refresh_btn.setToolTip(
                (error or f"{engine}: сервер не ответил") if models is None
                else f"{engine}: моделей на сервере — {len(models)}")
            current = self.cb_model.currentText().strip() or "auto"
            previous = current
            blocked = self.cb_model.blockSignals(True)
            try:
                self.cb_model.clear()
                self.cb_model.addItems(["auto", *(models or [])])
                if (engine == "llamacpp" and models and current == model
                        and current not in models and (current == "auto" or found_base != base)):
                    current = models[0] if len(models) == 1 else "auto"
                self.cb_model.setCurrentText(current)
            finally:
                self.cb_model.blockSignals(blocked)
            if models and found_base and found_base != base:
                self.ed_base_url.setText(found_base)
            elif engine == "llamacpp" and current != previous:
                self._schedule_settings_save()

        threading.Thread(target=fetch, daemon=True).start()
        QTimer.singleShot(100, self, finish)

    def _show_local_recommendations(self) -> None:
        from concurrent.futures import Future
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtWidgets import QFileDialog, QInputDialog
        from noah.brains.llmfit import (discover_executable, inspect_local_models, installed_choice_ids,
                                        report_text, selectable_model_ids)

        executable = discover_executable()
        if executable is None:
            reply = QMessageBox.question(
                self, "llmfit не найден",
                "Для расчётной скорости нужен llmfit 1.1.26. Ной ищет его рядом с программой, "
                "в папке tools и в PATH. Можно указать llmfit вручную; это не файл модели GGUF.\n\n"
                "Выбрать llmfit вручную? «Нет» откроет список моделей сервера без расчёта скорости.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                path, _ = QFileDialog.getOpenFileName(self, "Выберите llmfit 1.1.26 (не файл модели)")
                executable = path or None
        if executable is not None and QMessageBox.question(
            self, "Запуск llmfit",
            f"Запустить llmfit?\n{executable}\n\n"
            "Запускайте только доверенный файл: это не песочница. llmfit проверяет железо "
            "и может обращаться к серверам моделей. Ной ничего не скачивает и не меняет модель.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            executable = None

        def selection():
            return (self.cmb_local_provider.currentText(), self.ed_base_url.text().strip(),
                    self.cb_model.currentText().strip())

        selected = selection()
        button = self.btn_local_recommendations
        button.setEnabled(False)
        result = Future()

        def fetch():
            try:
                result.set_result(inspect_local_models(str(executable) if executable else None, *selected))
            except Exception as exc:
                result.set_exception(exc)

        def finish():
            if not result.done():
                QTimer.singleShot(100, self, finish)
                return
            button.setEnabled(True)
            if selection() != selected:
                return
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Рекомендации для этого ПК")
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            report = result.result() if result.exception() is None else None
            dialog.setText(report_text(report, selected[0]) if report is not None else
                           "Не удалось получить рекомендации. Текущая модель не изменена.")
            dialog.setStandardButtons(QMessageBox.StandardButton.Close)
            candidates = installed_choice_ids(selected[0], report) if report is not None else ()
            probe_models = selectable_model_ids(selected[0], report) if report is not None else ()
            probe_btn = select_btn = None
            if candidates:
                select_btn = dialog.addButton("Выбрать установленную модель…", QMessageBox.ButtonRole.ActionRole)
            if probe_models:
                probe_btn = dialog.addButton("Проверить запуск", QMessageBox.ButtonRole.ActionRole)
            dialog.exec()
            clicked = dialog.clickedButton()
            if clicked is None or selection() != selected or clicked not in (select_btn, probe_btn):
                return
            models = candidates if clicked is select_btn else probe_models
            chosen = models[0]
            if len(models) > 1 or clicked is select_btn:
                chosen, accepted = QInputDialog.getItem(self, "Локальные модели", "Точный ID модели:",
                                                       list(models), 0, False)
                if not accepted or chosen not in models or selection() != selected:
                    return
            if clicked is probe_btn:
                self._run_recommended_model_probe(report.endpoint, chosen, selection, selected)
                return
            self.ed_base_url.setText(report.endpoint)
            self.cb_model.setCurrentText(chosen)
            self._schedule_settings_save()

        threading.Thread(target=fetch, daemon=True).start()
        QTimer.singleShot(100, self, finish)

    def _run_recommended_model_probe(self, endpoint, model_id, selection, selected) -> None:
        from concurrent.futures import Future
        from PySide6.QtCore import Qt, QTimer
        from noah.brains.local_model_probe import probe_llamacpp, probe_ollama

        confirm = QMessageBox(self)
        confirm.setWindowTitle("Проверить запуск модели")
        confirm.setTextFormat(Qt.TextFormat.PlainText)
        confirm.setText(f"Отправить короткий тестовый запрос модели «{model_id}»?\n"
                        "Сервер может загрузить модель в память. Выбор Ноя не изменится.")
        confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        confirm.setDefaultButton(QMessageBox.StandardButton.No)
        if confirm.exec() != QMessageBox.StandardButton.Yes or selection() != selected:
            return
        button = self.btn_local_recommendations
        button.setEnabled(False)
        result = Future()

        def fetch():
            try:
                probe = probe_ollama if selected[0] == "ollama" else probe_llamacpp
                result.set_result(probe(endpoint, model_id))
            except Exception as exc:
                result.set_exception(exc)

        def finish():
            if not result.done():
                QTimer.singleShot(100, self, finish)
                return
            button.setEnabled(True)
            if selection() == selected:
                ok = result.exception() is None and result.result()
                QMessageBox.information(self, "Проверка локальной модели",
                    "Модель ответила на тестовый запрос. Текущая модель не изменена." if ok else
                    "Ответ выбранной модели не подтверждён. Текущая модель не изменена.")

        threading.Thread(target=fetch, daemon=True).start()
        QTimer.singleShot(100, self, finish)

    def _choose_local_context(self) -> None:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QInputDialog
        from noah.brains.local_context import context_presets, detect_context

        def selection():
            return (self.cmb_local_provider.currentText(), self.ed_base_url.text().strip(),
                    self.cb_model.currentText().strip())

        selected = selection()
        self.btn_detect_context.setEnabled(False)
        result = []

        def fetch():
            try:
                result.append(detect_context(*selected))
            except (OSError, ValueError, AttributeError, TypeError):
                result.append((None, None))

        def finish():
            if not result:
                QTimer.singleShot(100, self, finish)
                return
            self.btn_detect_context.setEnabled(True)
            if selection() != selected:
                return
            maximum, running = result[0]
            presets = context_presets(maximum)
            lines = [f"Лимит модели: {maximum:,} токенов.".replace(",", " ") if maximum else
                     "Лимит модели не подтверждён. Ниже стандартные варианты, а не гарантия совместимости."]
            if running:
                lines.append(f"Текущий контекст сервера: {running} токенов на слот.")
            lines.append("Больший контекст требует больше RAM/VRAM.")
            if selected[0] == "llamacpp":
                lines.append("Для уже запущенного llama.cpp размер меняется после перезапуска сервера с новым контекстом.")
            if not maximum and selected[2].lower() in ("", "auto"):
                lines.append("Чтобы определить лимит, выберите конкретную модель и повторите запрос.")
            current = self.ed_num_ctx.text().strip()
            labels = [str(value) for value in presets]
            default = labels.index(current) if current in labels else max(
                (index for index, value in enumerate(presets) if value <= 4096), default=0)
            picked, ok = QInputDialog.getItem(self, "Размер контекста", "\n".join(lines), labels, default, False)
            if ok and selection() == selected:
                self.ed_num_ctx.setText(picked)

        threading.Thread(target=fetch, daemon=True).start()
        QTimer.singleShot(100, self, finish)

    def _local_engine_changed(self, _engine: str) -> None:
        self.cb_model.clear()
        self.cb_model.addItem("auto")
        self._refresh_models()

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
