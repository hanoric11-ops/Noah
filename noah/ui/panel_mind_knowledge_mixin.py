""" Panelmindknowledgemixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from PySide6.QtWidgets import QMessageBox, QListWidgetItem
from PySide6.QtCore import Qt


class _PanelMindKnowledgeMixin:
    """Panel methods for knowledge and Mind."""

    def _mind_graph_stats(self) -> None:
        self.bus.send({"type": "mind.action", "action": "graph_stats"})
        self.bus.send({"type": "mind.action", "action": "graph_snapshot"})

    def _mind_graph_sync(self) -> None:
        self.mind_graph_v.setText("Синхронизирую память, проекты и предпочтения в граф…")
        self.bus.send({"type": "mind.action", "action": "graph_sync"})

    def _on_graph_node_selected(self, name: str) -> None:
        nm = str(name or "").strip()
        if not nm:
            return
        if hasattr(self, "mind_graph_text"):
            self.mind_graph_text.setText(nm)
        self.bus.send({"type": "mind.action", "action": "graph_query", "name": nm})

    def _mind_graph_find(self) -> None:
        name = self.mind_graph_text.text().strip()
        if not name:
            self.bus.send({"type": "mind.action", "action": "graph_snapshot"})
            return
        if getattr(self, "mind_graph_canvas", None) is not None:
            self.mind_graph_canvas.set_selected(name)
        self.bus.send({"type": "mind.action", "action": "graph_query",
                       "name": name})
        self.bus.send({"type": "mind.action", "action": "graph_snapshot", "query": name})

    def _fill_mind_notes(self, items: list) -> None:
        self.mind_notes_list.clear()
        for it in items or []:
            nid = it.get("id")
            topic = (it.get("topic") or "").strip()
            text = str(it.get("content") or "").strip()
            label = f"#{nid} · {text[:240]}" + (f"  ({topic})" if topic else "")
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, nid)
            self.mind_notes_list.addItem(item)
        self.mind_notes_v.setText(
            f"Записано фактов: {len(items or [])}. "
            "«Запомни …» в диалоге — самый быстрый способ добавить факт.")

    def _fill_mind_ideas(self, items: list) -> None:
        self.mind_ideas_list.clear()
        for it in items or []:
            nid = it.get("id")
            title = str(it.get("title") or "").strip()
            status = (it.get("status") or "new").strip()
            label = f"#{nid} · [{status}] {title[:240]}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, nid)
            self.mind_ideas_list.addItem(item)
        if items:
            states = {}
            for it in items:
                st = (it.get("status") or "new").strip()
                states[st] = states.get(st, 0) + 1
            desc = ", ".join(f"{k}: {v}" for k, v in sorted(states.items()))
            self.mind_ideas_v.setText(f"Всего идей: {len(items)} ({desc}).")
        else:
            self.mind_ideas_v.setText(
                "Идей пока нет. Ной придумывает их в циклах самоанализа — "
                "или вы можете предложить свою.")

    def _fill_mind_modules(self, items: list) -> None:
        self.mind_modules_list.clear()
        for it in items or []:
            name = str(it.get("name") or "").strip()
            desc = str(it.get("description") or "").strip()
            item = QListWidgetItem(f"🧩 {name} — {desc[:80]}" if desc else f"🧩 {name}")
            item.setData(Qt.UserRole, name)
            self.mind_modules_list.addItem(item)
        self.mind_modules_v.setText(
            f"Модулей: {len(items or [])}. Запуск — по подтверждению; "
            "результат появится здесь и в чате.")

    def _mind_set_evolve(self, on: bool) -> None:
        self.mind_evolve_btn.setText("Саморазвитие: вкл" if on else "Саморазвитие: выкл")

    def _mind_toggle_evolve(self) -> None:
        on = self.mind_evolve_btn.text().startswith("Саморазвитие: выкл")
        self.bus.send({"type": "mind.action", "action": "evolve_on" if on else "evolve_off"})

    def _mind_review(self) -> None:
        self.mind_mod_result.setText("Провожу самоанализ… подождите несколько секунд.")
        self.bus.send({"type": "mind.action", "action": "review_now"})

    def _mind_add_note(self) -> None:
        text = self.mind_note_text.text().strip()
        if not text:
            self._toast(APP_NAME, "Сначала напишите факт для запоминания.", 4000)
            return
        self.bus.send({"type": "mind.action", "action": "remember", "content": text})
        self.mind_note_text.clear()

    def _mind_del_note(self) -> None:
        item = self.mind_notes_list.currentItem()
        if item is None:
            self._toast(APP_NAME, "Сначала выберите факт для удаления.", 4000)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Удалить факт")
        box.setIcon(QMessageBox.Warning)
        box.setText("Удалить выбранный факт из памяти разума?")
        box.setInformativeText("Факт перестанет попадать в контекст Ноя. Это необратимо.")
        yes = box.addButton("Удалить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "mind.action", "action": "forget",
                           "id": item.data(Qt.UserRole)})

    def _mind_add_idea(self) -> None:
        text = self.mind_idea_text.text().strip()
        if not text:
            self._toast(APP_NAME, "Сначала напишите идею.", 4000)
            return
        self.bus.send({"type": "mind.action", "action": "idea_add", "title": text})
        self.mind_idea_text.clear()

    def _mind_approve_idea(self) -> None:
        item = self.mind_ideas_list.currentItem()
        if item is None:
            self._toast(APP_NAME, "Сначала выберите идею.", 4000)
            return
        self.bus.send({"type": "mind.action", "action": "approve_idea",
                       "id": item.data(Qt.UserRole)})

    def _mind_done_idea(self) -> None:
        item = self.mind_ideas_list.currentItem()
        if item is None:
            self._toast(APP_NAME, "Сначала выберите идею.", 4000)
            return
        self.bus.send({"type": "mind.action", "action": "done_idea",
                       "id": item.data(Qt.UserRole)})

    def _mind_reject_idea(self) -> None:
        item = self.mind_ideas_list.currentItem()
        if item is None:
            self._toast(APP_NAME, "Сначала выберите идею.", 4000)
            return
        self.bus.send({"type": "mind.action", "action": "reject_idea",
                       "id": item.data(Qt.UserRole)})

    def _mind_run_module(self) -> None:
        item = self.mind_modules_list.currentItem()
        if item is None:
            self._toast(APP_NAME, "Сначала выберите модуль.", 4000)
            return
        name = item.data(Qt.UserRole)
        box = QMessageBox(self)
        box.setWindowTitle("Запуск модуля")
        box.setIcon(QMessageBox.Information)
        box.setText(f"Запустить модуль «{name}»?")
        box.setInformativeText("Модуль самоанализа запустится в фоне; результат появится "
                               "в этом разделе и в чате.")
        yes = box.addButton("Запустить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.mind_mod_result.setText(f"Выполняю модуль «{name}»… подождите.")
            self.bus.send({"type": "mind.action", "action": "run_module",
                           "name": name, "confirmed": True})
