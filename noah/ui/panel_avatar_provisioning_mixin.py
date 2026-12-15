"""Avatar storage checks and automatic provisioning workflow."""
from __future__ import annotations

from noah import APP_NAME
from noah import config as cfgmod
import os


class _PanelAvatarProvisioningMixin:
    """Manage avatar asset provisioning and storage state."""

    def _format_storage_label(self) -> str:
        """Краткое описание папки/диска хранения моделей и доступного свободного места."""
        try:
            from noah import modelstore
            mdir = modelstore.models_dir()
            cands = modelstore.discover_storage_candidates()
            cur = next((c for c in cands if str(c.get("path")) == str(mdir)), None)
            if cur is None and cands:
                cur = next((c for c in cands if c.get("is_default")), cands[0])
            free_txt = f"{cur['free_gb']:.1f} ГБ свободно" if cur else ""
            drv_txt = f" · найдено дисков: {len(cands)}" if len(cands) > 1 else ""
            inst = modelstore.installed_models()
            vis_cnt = sum(
                1 for s in inst
                if getattr(modelstore.model(s.model_id), "role_hint", getattr(s, "role_hint", "main")) == "vision"
            )
            chat_cnt = len(inst) - vis_cnt
            return (
                f"Папка моделей: {mdir}"
                + (f" ({free_txt}{drv_txt})" if free_txt else "")
                + f"\nУстановлено GGUF: чат {chat_cnt}, зрение {vis_cnt}."
            )
        except Exception:
            return "Папка моделей: data/models"

    def _update_storage_label(self) -> None:
        if hasattr(self, "lbl_storage_dir"):
            self.lbl_storage_dir.setText(self._format_storage_label())

    def _maybe_start_autoprovision(self, manual: bool = False) -> None:
        """Автоматически проверить железо/диски и доустановить недостающие локальные модели."""
        if not manual and (
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")
        ):
            return
        if getattr(self, "_autoprovision_running", False):
            if manual:
                self._toast(APP_NAME, "Автоподбор и загрузка моделей уже идут в фоне.", 4000)
            return
        try:
            from noah import firstrun as _fr
            if not manual and not _fr.needs_auto_provision():
                self._update_storage_label()
                return
        except Exception:
            return
        self._autoprovision_running = True
        if hasattr(self, "btn_autoprovision"):
            self.btn_autoprovision.setEnabled(False)
            self.btn_autoprovision.setText("Идёт подбор…")
        self._dl_emit(
            "start",
            title="Настройка локального ИИ",
            p=0.0,
            note="Определяю диски, видеокарту и оптимальные локальные модели…",
        )

        def _prog(frac: float, note: str) -> None:
            self._dl_emit("progress", p=frac, note=note)

        def _done(res: dict) -> None:
            self.autoprovision_done.emit(res)

        try:
            from noah import firstrun as _fr
            th = _fr.auto_provision_async(progress=_prog, on_done=_done, force=manual)
            if th is None and not manual:
                self._autoprovision_running = False
                if hasattr(self, "btn_autoprovision"):
                    self.btn_autoprovision.setEnabled(True)
                    self.btn_autoprovision.setText("Подобрать и скачать всё")
                self._dl_emit("done", note="Автоподбор локальных моделей уже выполнен или идёт в ядре.")
        except Exception as exc:
            self.autoprovision_done.emit({"ok": False, "error": str(exc)})

    def _on_autoprovision_done(self, res: object) -> None:
        self._autoprovision_running = False
        if hasattr(self, "btn_autoprovision"):
            self.btn_autoprovision.setEnabled(True)
            self.btn_autoprovision.setText("Подобрать и скачать всё")
        data = res if isinstance(res, dict) else {}
        if data.get("skipped"):
            self._dl_emit("done", note="Локальные модели уже подбираются / готовы.")
            return
        try:
            self.cfg = cfgmod.load()
        except Exception:
            pass
        self._update_storage_label()
        self._refresh_hw_status(force=False)
        try:
            self._refresh_models()
        except Exception:
            pass
        if data.get("error"):
            err = str(data.get("error"))
            self._dl_emit("error", note=f"Автоподбор завершился с ошибкой: {err}")
            self._append_bubble("noah", f"⚠ Ошибка автоматической подготовки моделей: {err}")
            return
        chat_id = str(data.get("chat_model") or "")
        vis_id = str(data.get("vision_model") or "")
        mdir = str(data.get("models_dir") or "")
        errors = data.get("errors") or []
        parts = []
        if chat_id:
            parts.append(f"чат: {chat_id}")
        if vis_id:
            parts.append(f"зрение: {vis_id}")
        summary = ", ".join(parts) if parts else "готово"
        if errors:
            self._dl_emit("error", note=f"Подготовка завершена с замечаниями ({summary}): {errors[0]}")
            self._append_bubble(
                "noah",
                f"⚠ Локальный ИИ настроен частично ({summary}, папка {mdir}): {'; '.join(map(str, errors))}",
            )
        else:
            self._dl_emit("done", note=f"Локальный ИИ готов ({summary})")
            self._append_bubble(
                "noah",
                f"✔ Автонастройка завершена ({summary}). Модели сохранены в: {mdir}.",
            )
        # Синхронизируем виджеты настроек и ядро с новой конфигурацией (без лишнего автосохранения)
        try:
            loc = (self.cfg.get("brains") or {}).get("local") or {}
            if hasattr(self, "cmb_local_provider") and loc.get("provider"):
                self.cmb_local_provider.blockSignals(True)
                try:
                    self.cmb_local_provider.setCurrentText(str(loc.get("provider")))
                finally:
                    self.cmb_local_provider.blockSignals(False)
            _mval = str(loc.get("model") or loc.get("preferred_model") or "").strip()
            if hasattr(self, "cb_model") and _mval:
                self.cb_model.blockSignals(True)
                try:
                    idx = self.cb_model.findText(_mval)
                    if idx >= 0:
                        self.cb_model.setCurrentIndex(idx)
                    else:
                        self.cb_model.setCurrentText(_mval)
                finally:
                    self.cb_model.blockSignals(False)
            ss = self.cfg.get("screensense") or {}
            if hasattr(self, "cb_vision_model") and ss.get("vision_model"):
                self.cb_vision_model.blockSignals(True)
                try:
                    self.cb_vision_model.setCurrentText(str(ss.get("vision_model")))
                finally:
                    self.cb_vision_model.blockSignals(False)
            if hasattr(self, "_settings_autosave") and self._settings_autosave.isActive():
                self._settings_autosave.stop()
        except Exception:
            pass
        if data.get("installed"):
            self.bus.send({"type": "config.updated"})

    def _samurai_install(self) -> None:
        """Совместимость: старое имя кнопки — установка выбранной модели."""
        self._avatar_install()
