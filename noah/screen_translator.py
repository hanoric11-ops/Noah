"""Экранный переводчик Ноя — clean-room (Блок 2).

Конвейер:
  1. Захват экрана или указанной прямоугольной области (x, y, w, h)
     через PIL.ImageGrab / Linux grim / gnome-screenshot / scrot;
  2. Локальный OCR (переиспользует noah.screensense.ScreenWatcher._ocr:
     Windows WinRT OCR / Linux tesseract);
  3. Перевод распознанного текста через маршрутизатор Ноя (локальный/облачный мозг)
     с честной диагностикой, если текст не найден или мозг не подключён;
  4. Опциональное полупрозрачное всплывающее окно результата create_translation_popup().
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from noah.paths import app_data_dir

log = logging.getLogger("noah.screen_translator")

_LANG_NAMES = {
    "ru": "русский",
    "en": "английский",
    "de": "немецкий",
    "fr": "французский",
    "es": "испанский",
    "zh": "китайский",
    "ja": "японский",
    "uk": "украинский",
}

_HISTORY_LOCK = threading.Lock()
_HISTORY: deque[dict] = deque(maxlen=25)


def normalize_target_lang(lang: str | None) -> str:
    s = str(lang or "ru").strip().lower()
    aliases = {
        "русский": "ru", "rus": "ru",
        "английский": "en", "english": "en", "eng": "en",
        "немецкий": "de", "german": "de", "deu": "de",
        "французский": "fr", "french": "fr", "fra": "fr",
        "испанский": "es", "spanish": "es", "spa": "es",
        "китайский": "zh", "chinese": "zh", "chi": "zh",
        "японский": "ja", "japanese": "ja", "jpn": "ja",
        "украинский": "uk", "ukrainian": "uk",
    }
    return aliases.get(s, s if s in _LANG_NAMES else "ru")


def capture_screen_region(
    region: tuple[int, int, int, int] | list[int] | None = None,
    out_dir: Path | str | None = None,
) -> tuple[Path | None, str]:
    """Снять экран или область (x, y, w, h) в PNG/JPEG-файл."""
    target_dir = Path(out_dir) if out_dir is not None else (app_data_dir() / "screen")
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / "translator_latest.png"

    img = None
    try:
        from PIL import ImageGrab
        if region and len(region) == 4:
            x, y, w, h = [int(v) for v in region]
            if w > 0 and h > 0:
                img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        if img is None:
            img = ImageGrab.grab()
    except Exception:
        img = None

    if img is None and sys.platform.startswith("linux"):
        tmp = target_dir / "_tmp_tr_cap.png"
        for cmd in (["grim", str(tmp)], ["gnome-screenshot", "-f", str(tmp)], ["scrot", str(tmp)]):
            exe = shutil.which(cmd[0])
            if exe:
                try:
                    subprocess.run([exe, *cmd[1:]], capture_output=True, timeout=12, check=False)
                    if tmp.is_file():
                        from PIL import Image
                        img = Image.open(tmp).convert("RGB")
                        break
                except Exception:
                    pass
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        if img is not None and region and len(region) == 4:
            x, y, w, h = [int(v) for v in region]
            if w > 0 and h > 0:
                img = img.crop((max(0, x), max(0, y), max(1, x + w), max(1, y + h)))

    if img is None:
        return None, "Не удалось получить снимок экрана (нет дисплея или доступа к захвату)."

    try:
        img.convert("RGB").save(out_path, "PNG")
        return out_path, ""
    except Exception as exc:
        return None, f"Ошибка сохранения снимка: {exc}"


def extract_ocr_text(img_path: Path | str, data_dir: Path | str | None = None, config: dict | None = None) -> str:
    """Извлечь текст из изображения через локальный OCR ScreenWatcher."""
    p = Path(img_path)
    if not p.is_file():
        return ""
    try:
        from noah.screensense import ScreenWatcher
        watcher = ScreenWatcher(config or {}, Path(data_dir) if data_dir is not None else app_data_dir())
        return str(watcher._ocr(p) or "").strip()
    except Exception as exc:
        log.warning("OCR screen_translator failed: %s", exc)
        return ""


def translate_text(
    text: str,
    target_lang: str = "ru",
    *,
    router=None,
) -> dict:
    """Перевести текст на target_lang через переданный router (мозг Ноя)."""
    src = str(text or "").strip()
    lang = normalize_target_lang(target_lang)
    lang_ru = _LANG_NAMES.get(lang, lang)
    if not src:
        return {
            "ok": False,
            "source_text": "",
            "translated_text": "",
            "target_lang": lang,
            "error": "Текст для перевода пуст.",
        }

    if router is None:
        return {
            "ok": False,
            "source_text": src,
            "translated_text": "",
            "target_lang": lang,
            "error": "Мозг Ноя не передан — показан исходный распознанный текст.",
        }

    prompt = (
        f"Переведи следующий текст на {lang_ru} язык максимально точно и естественно. "
        "Сохрани структуру строк, числа, код и имена. Верни ТОЛЬКО перевод без вступлений и комментариев.\n\n"
        f"{src[:3500]}"
    )
    try:
        reply, _tools, model_label = router.chat(
            [{"role": "user", "content": prompt}],
            tools=None,
            task_profile="simple",
        )
        translated = str(reply or "").strip()
        if not translated:
            return {
                "ok": False,
                "source_text": src,
                "translated_text": "",
                "target_lang": lang,
                "error": "Модель вернула пустой перевод.",
            }
        return {
            "ok": True,
            "source_text": src,
            "translated_text": translated,
            "target_lang": lang,
            "model": str(model_label or ""),
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "source_text": src,
            "translated_text": "",
            "target_lang": lang,
            "error": f"Ошибка перевода ({type(exc).__name__}): {exc}",
        }


def translate_screen(
    *,
    target_lang: str = "ru",
    region: tuple[int, int, int, int] | list[int] | None = None,
    image_path: str | Path | None = None,
    router=None,
    config: dict | None = None,
    data_dir: Path | str | None = None,
) -> dict:
    """Полный сценарий: снимок экрана/области → OCR → перевод → запись в историю."""
    t0 = time.monotonic()
    lang = normalize_target_lang(target_lang)
    ddir = Path(data_dir) if data_dir is not None else app_data_dir()

    if image_path:
        cap_path = Path(image_path)
        cap_err = "" if cap_path.is_file() else f"Файл не найден: {image_path}"
    else:
        cap_path, cap_err = capture_screen_region(region=region, out_dir=ddir / "screen")

    if cap_path is None or cap_err:
        return {
            "ok": False,
            "source_text": "",
            "translated_text": "",
            "target_lang": lang,
            "image_path": "",
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "error": cap_err or "Снимок экрана не получен.",
        }

    ocr_text = extract_ocr_text(cap_path, data_dir=ddir, config=config)
    if not ocr_text:
        return {
            "ok": False,
            "source_text": "",
            "translated_text": "",
            "target_lang": lang,
            "image_path": str(cap_path),
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "error": "На снимке не найден читаемый текст (локальный OCR вернул пустоту).",
        }

    tr = translate_text(ocr_text, target_lang=lang, router=router)
    result = {
        "ok": bool(tr.get("ok")),
        "source_text": ocr_text,
        "translated_text": str(tr.get("translated_text") or ""),
        "target_lang": lang,
        "model": str(tr.get("model") or ""),
        "image_path": str(cap_path),
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "error": str(tr.get("error") or ""),
        "ts": int(time.time()),
    }
    with _HISTORY_LOCK:
        _HISTORY.appendleft(dict(result))
    return result


def translation_history() -> list[dict]:
    with _HISTORY_LOCK:
        return list(_HISTORY)


def clear_translation_history() -> None:
    with _HISTORY_LOCK:
        _HISTORY.clear()


def create_translation_popup(parent=None):
    """Создать всплывающее окно экранного переводчика (ленивый импорт Qt)."""
    from PySide6.QtCore import QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QHBoxLayout,
        QLabel,
        QPlainTextEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    class _TranslationPopup(QWidget):
        refresh_requested = Signal(str)
        speak_requested = Signal(str)

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._drag_pos = None
            self.setWindowFlags(
                Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setMinimumSize(460, 320)
            self.resize(520, 380)

            root = QVBoxLayout(self)
            root.setContentsMargins(16, 14, 16, 14)
            root.setSpacing(8)

            head = QHBoxLayout()
            title = QLabel("🌐 Экранный переводчик Ноя")
            title.setStyleSheet("color: #F4F6FF; font-weight: 700; font-size: 13px; background: transparent;")
            self._cmb_lang = QComboBox()
            for code, label in (("ru", "Русский"), ("en", "English"), ("de", "Deutsch"), ("es", "Español"), ("zh", "中文")):
                self._cmb_lang.addItem(label, code)
            self._btn_again = QPushButton("↻ Переснять")
            self._btn_copy = QPushButton("Копировать")
            self._btn_speak = QPushButton("🔊 Озвучить")
            self._btn_close = QPushButton("✕")
            self._btn_close.setFixedWidth(28)
            for b in (self._btn_again, self._btn_copy, self._btn_speak, self._btn_close):
                b.setCursor(Qt.PointingHandCursor)
                b.setStyleSheet(
                    "QPushButton { background: rgba(255,255,255,0.08); color: #E8ECFF; "
                    "border: 1px solid rgba(255,255,255,0.16); border-radius: 8px; padding: 4px 9px; font-size: 12px; }"
                    "QPushButton:hover { background: rgba(124,92,255,0.4); border-color: #9D86FF; }"
                )

            self._btn_again.clicked.connect(
                lambda: self.refresh_requested.emit(str(self._cmb_lang.currentData() or "ru"))
            )
            self._btn_copy.clicked.connect(self._copy_translation)
            self._btn_speak.clicked.connect(lambda: self.speak_requested.emit(self._out_edit.toPlainText().strip()))
            self._btn_close.clicked.connect(self.hide)

            head.addWidget(title, 1)
            head.addWidget(self._cmb_lang)
            head.addWidget(self._btn_again)
            head.addWidget(self._btn_close)
            root.addLayout(head)

            self._status_lbl = QLabel("Готов к переводу экрана.")
            self._status_lbl.setStyleSheet("color: #A5B0D6; font-size: 11px; background: transparent;")
            root.addWidget(self._status_lbl)

            self._src_edit = QPlainTextEdit()
            self._src_edit.setReadOnly(True)
            self._src_edit.setPlaceholderText("Распознанный текст (OCR)…")
            self._src_edit.setMaximumHeight(95)

            self._out_edit = QPlainTextEdit()
            self._out_edit.setReadOnly(True)
            self._out_edit.setPlaceholderText("Перевод появится здесь…")

            for ed in (self._src_edit, self._out_edit):
                ed.setStyleSheet(
                    "QPlainTextEdit { background: rgba(18,22,42,0.88); color: #F4F6FF; "
                    "border: 1px solid rgba(255,255,255,0.12); border-radius: 10px; padding: 6px; font-size: 13px; }"
                )
            root.addWidget(self._src_edit)
            root.addWidget(self._out_edit, 1)

            foot = QHBoxLayout()
            foot.addStretch(1)
            foot.addWidget(self._btn_copy)
            foot.addWidget(self._btn_speak)
            root.addLayout(foot)

        def set_result(self, res: dict) -> None:
            lang = str(res.get("target_lang") or "ru")
            idx = self._cmb_lang.findData(lang)
            if idx >= 0:
                self._cmb_lang.setCurrentIndex(idx)
            self._src_edit.setPlainText(str(res.get("source_text") or ""))
            if res.get("ok"):
                self._out_edit.setPlainText(str(res.get("translated_text") or ""))
                ms = int(res.get("elapsed_ms") or 0)
                self._status_lbl.setText(f"Готово за {ms} мс · {res.get('model') or 'мозг Ноя'}")
            else:
                self._out_edit.setPlainText(str(res.get("error") or res.get("source_text") or ""))
                self._status_lbl.setText(str(res.get("error") or "Не удалось перевести"))
            self.show()
            self.raise_()

        def _copy_translation(self) -> None:
            txt = self._out_edit.toPlainText().strip() or self._src_edit.toPlainText().strip()
            if txt:
                QApplication.clipboard().setText(txt)
                self._status_lbl.setText("Перевод скопирован в буфер обмена.")

        def mousePressEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton:
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()

        def mouseMoveEvent(self, event) -> None:  # noqa: N802
            if self._drag_pos is not None and (event.buttons() & Qt.LeftButton):
                self.move(event.globalPosition().toPoint() - self._drag_pos)
                event.accept()

        def mouseReleaseEvent(self, event) -> None:  # noqa: N802
            self._drag_pos = None

        def paintEvent(self, event) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
            path = QPainterPath()
            path.addRoundedRect(rect, 16.0, 16.0)
            p.fillPath(path, QColor(13, 16, 33, 240))
            p.setPen(QPen(QColor(124, 92, 255, 170), 1.3))
            p.drawPath(path)

    return _TranslationPopup(parent)
