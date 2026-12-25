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
import math
import tempfile
import re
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


def _capture_region(region: object) -> tuple[int, int, int, int] | None:
    if not isinstance(region, (list, tuple)) or len(region) != 4 or any(isinstance(v, bool) for v in region):
        return None
    try:
        values = [float(v) for v in region]
        if not all(math.isfinite(v) and abs(v) <= 32768 for v in values):
            return None
        x, y, width, height = map(round, values)
        if width <= 0 or height <= 0 or width * height > 64_000_000:
            return None
        return x, y, width, height
    except (TypeError, ValueError, OverflowError):
        return None


def capture_screen_region(
    region: tuple[int, int, int, int] | list[int] | None = None,
    out_dir: Path | str | None = None,
) -> tuple[Path | None, str]:
    """Снять экран или область (x, y, w, h) в PNG/JPEG-файл."""
    reg_box = _capture_region(region)
    if region is not None and reg_box is None:
        return None, "Некорректная область экрана; снимок не сделан."
    target_dir = Path(out_dir) if out_dir is not None else (app_data_dir() / "screen")
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / "translator_latest.png"
    img = None
    try:
        from PIL import ImageGrab
        if reg_box is not None:
            rx, ry, rw, rh = reg_box
            img = ImageGrab.grab(bbox=(rx, ry, rx + rw, ry + rh))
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
                    tmp.unlink(missing_ok=True)
                    proc = subprocess.run([exe, *cmd[1:]], capture_output=True, timeout=12, check=False)
                    if proc.returncode == 0 and tmp.is_file():
                        from PIL import Image
                        with Image.open(tmp) as captured:
                            img = captured.convert("RGB")
                        break
                except Exception:
                    pass
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        if img is not None and reg_box is not None:
            rx, ry, rw, rh = reg_box
            if rx < 0 or ry < 0 or rx + rw > img.width or ry + rh > img.height:
                return None, "Не удалось сопоставить область со снимком экрана."
            img = img.crop((rx, ry, rx + rw, ry + rh))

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


def _clean_ocr_text(text: str) -> str:
    """Убрать одиночный графический шум иконы/рамок из сырого OCR."""
    lines = []
    for raw in str(text or "").splitlines():
        s = re.sub(r"\s+", " ", raw).strip()
        if not s:
            continue
        # Отбрасываем одиночные нечитаемые глифы вроде «|», «[ ]», «_ -», сохраняя любые письма мира (CJK/арабский/и др.)
        alnum = [ch for ch in s if ch.isalnum()]
        if not alnum:
            continue
        if len(s) <= 2 and len(alnum) <= 1 and not s[0].isdigit() and ord(alnum[0]) < 0x3000:
            continue
        lines.append(s)
    return "\n".join(lines).strip()


def _is_already_target_language(src: str, lang: str) -> bool:
    """Проверить, не написан ли распознанный текст уже на целевом языке."""
    letters = [c for c in src if c.isalpha()]
    if len(letters) < 6:
        return False
    if lang == "ru":
        return all(re.fullmatch(r"[а-яёА-ЯЁ]", c) for c in letters)
    if lang == "zh":
        return all("\u4e00" <= c <= "\u9fff" for c in letters)
    if lang == "ja":
        return (any("\u3040" <= c <= "\u30ff" for c in letters)
                and all("\u3040" <= c <= "\u30ff" or "\u4e00" <= c <= "\u9fff" for c in letters))
    return False  # Latin script alone cannot distinguish English from other languages.


def translate_text(
    text: str,
    target_lang: str = "ru",
    *,
    router=None,
) -> dict:
    """Перевести текст на target_lang через переданный router (мозг Ноя)."""
    src = str(text or "").strip("\r\n")
    lang = normalize_target_lang(target_lang)
    lang_ru = _LANG_NAMES.get(lang, lang)
    if not src.strip():
        return {
            "ok": False,
            "source_text": "",
            "translated_text": "",
            "target_lang": lang,
            "error": "Текст для перевода пуст.",
        }

    if _is_already_target_language(src, lang):
        return {
            "ok": True,
            "source_text": src,
            "translated_text": src,
            "target_lang": lang,
            "model": "ocr-native (уже на нужном языке)",
            "error": "",
        }

    if router is None:
        return {
            "ok": False,
            "source_text": src,
            "translated_text": "",
            "target_lang": lang,
            "error": "Мозг Ноя не передан — показан исходный распознанный текст.",
        }

    if len(src) > 1800:
        return {"ok": False, "source_text": src, "translated_text": "", "target_lang": lang,
                "error": "Текст превышает 1800 символов. Выберите меньшую область или разделите текст."}
    sys_msg = (
        f"Ты — точный переводчик. Переводи на {lang_ru} язык. "
        "Сохраняй числа, код и структуру строк. Не придумывай слова, не повторяй строки, "
        "не добавляй пояснений. Если отдельные строки уже на целевом языке — оставь их как есть."
    )
    prompt = f"Переведи на {lang_ru} язык:\n\n{src}"
    try:
        import inspect as _insp
        _chat_fn = router.chat
        _sig = _insp.signature(_chat_fn)
        _params = _sig.parameters
        _accepts_kw = any(p.kind == _insp.Parameter.VAR_KEYWORD for p in _params.values())
        _kw: dict = {"tools": None, "task_profile": "simple"}
        if _accepts_kw or "unlimited" in _params:
            _kw["unlimited"] = False
        if _accepts_kw or "temperature" in _params:
            _kw["temperature"] = 0.15
        _msgs = (
            [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}]
            if (_accepts_kw or "temperature" in _params or "unlimited" in _params)
            else [{"role": "user", "content": prompt}]
        )
        reply, _tools, model_label = _chat_fn(_msgs, **_kw)
        translated = str(reply or "").strip()
        if not translated or translated.lower().startswith(("ошибка", "error:", "(no response", "не удалось подключ")):
            return {
                "ok": False,
                "source_text": src,
                "translated_text": "",
                "target_lang": lang,
                "error": translated or "Модель вернула пустой перевод.",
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

    retained_path = ""
    ocr_text = ""
    if image_path:
        cap_path = Path(image_path)
        cap_err = "" if cap_path.is_file() else f"Файл не найден: {image_path}"
        if not cap_err:
            retained_path = str(cap_path)
            ocr_text = extract_ocr_text(cap_path, data_dir=ddir, config=config)
    else:
        try:
            ddir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="translator-", dir=ddir) as workspace:
                cap_path, cap_err = capture_screen_region(region=region, out_dir=workspace)
                if cap_path is not None and not cap_err:
                    ocr_text = extract_ocr_text(cap_path, data_dir=ddir, config=config)
        except OSError as exc:
            cap_path, cap_err = None, f"Ошибка работы со снимком: {type(exc).__name__}."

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

    ocr_text = _clean_ocr_text(ocr_text)
    if not ocr_text:
        return {
            "ok": False,
            "source_text": "",
            "translated_text": "",
            "target_lang": lang,
            "image_path": retained_path,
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
        "image_path": retained_path,
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "error": str(tr.get("error") or ""),
        "ts": int(time.time()),
    }
    with _HISTORY_LOCK:
        _HISTORY.appendleft(dict(result))
    return result


def translation_history() -> list[dict]:
    with _HISTORY_LOCK:
        return [dict(item) for item in _HISTORY]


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
        region_requested = Signal(str)
        speak_requested = Signal(str)

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._drag_pos = None
            self.setWindowFlags(
                Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setMinimumSize(500, 340)
            self.resize(560, 400)

            root = QVBoxLayout(self)
            root.setContentsMargins(16, 14, 16, 14)
            root.setSpacing(8)

            head = QHBoxLayout()
            title = QLabel("🌐 Экранный переводчик Ноя")
            title.setStyleSheet("color: #f1f5f9; font-weight: 700; font-size: 13px; background: transparent;")
            self._cmb_lang = QComboBox()
            for code, label in (("ru", "Русский"), ("en", "English"), ("de", "Deutsch"), ("es", "Español"), ("zh", "中文")):
                self._cmb_lang.addItem(label, code)
            self._cmb_lang.setStyleSheet(
                "QComboBox { background: rgba(15,23,42,0.92); color: #e2e8f0; "
                "border: 1px solid rgba(56,189,248,0.28); border-radius: 8px; padding: 4px 10px; font-size: 12px; }"
                "QComboBox QAbstractItemView { background: #0b111d; color: #f1f5f9; "
                "border: 1px solid rgba(56,189,248,0.36); selection-background-color: #0284c7; }"
            )
            self._btn_region = QPushButton("✂ Область")
            self._btn_region.setToolTip("Выделить область на экране мышкой для быстрого точного перевода")
            self._btn_again = QPushButton("↻ Весь экран")
            self._btn_copy = QPushButton("Копировать")
            self._btn_speak = QPushButton("🔊 Озвучить")
            self._btn_close = QPushButton("✕")
            self._btn_close.setFixedWidth(28)
            for b in (self._btn_region, self._btn_again, self._btn_copy, self._btn_speak, self._btn_close):
                b.setCursor(Qt.PointingHandCursor)
                b.setStyleSheet(
                    "QPushButton { background: rgba(23,34,53,0.85); color: #e2e8f0; "
                    "border: 1px solid rgba(56,189,248,0.24); border-radius: 8px; padding: 4px 9px; font-size: 12px; }"
                    "QPushButton:hover { background: rgba(6,182,212,0.34); border-color: #38bdf8; color: #ffffff; }"
                )

            self._btn_region.clicked.connect(
                lambda: self.region_requested.emit(str(self._cmb_lang.currentData() or "ru"))
            )
            self._btn_again.clicked.connect(
                lambda: self.refresh_requested.emit(str(self._cmb_lang.currentData() or "ru"))
            )
            self._btn_copy.clicked.connect(self._copy_translation)
            self._btn_speak.clicked.connect(lambda: self.speak_requested.emit(self._out_edit.toPlainText().strip()))
            self._btn_close.clicked.connect(self.hide)

            head.addWidget(title, 1)
            head.addWidget(self._cmb_lang)
            head.addWidget(self._btn_region)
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
                    "QPlainTextEdit { background: rgba(9,14,24,0.90); color: #f1f5f9; "
                    "border: 1px solid rgba(56,189,248,0.22); border-radius: 10px; padding: 8px; font-size: 13px; }"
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
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(txt)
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
            p.fillPath(path, QColor(8, 13, 24, 242))
            p.setPen(QPen(QColor(56, 189, 248, 165), 1.3))
            p.drawPath(path)

    return _TranslationPopup(parent)


def select_screen_region_async(on_selected) -> object:
    """Открыть полупрозрачный оверлей выбора прямоугольника экрана мышью.

    on_selected(region_or_none): вызывается с [x, y, w, h] в физических px (или None при Esc).
    """
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
    from PySide6.QtWidgets import QWidget

    class _SnipOverlay(QWidget):
        def __init__(self, cb) -> None:
            super().__init__(None)
            self._cb = cb
            self._origin: QPoint | None = None
            self._current: QPoint | None = None
            self._done = False
            self.setWindowFlags(
                Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            if hasattr(self, "setFocusPolicy") and hasattr(Qt, "StrongFocus"):
                self.setFocusPolicy(Qt.StrongFocus)
            self.setCursor(Qt.CrossCursor)
            scr = QGuiApplication.primaryScreen()
            geom = scr.virtualGeometry() if scr else QRect(0, 0, 1920, 1080)
            self._dpr = float(scr.devicePixelRatio()) if scr else 1.0
            self.setGeometry(geom)

        def keyPressEvent(self, event) -> None:  # noqa: N802
            if event.key() == Qt.Key_Escape:
                self._finish(None)

        def mousePressEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.RightButton:
                self._finish(None)
                return
            if event.button() == Qt.LeftButton:
                self._origin = event.position().toPoint()
                self._current = self._origin
                self.update()

        def mouseMoveEvent(self, event) -> None:  # noqa: N802
            if self._origin is not None:
                self._current = event.position().toPoint()
                self.update()

        def mouseReleaseEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton and self._origin is not None:
                self._current = event.position().toPoint()
                rect = QRect(self._origin, self._current).normalized()
                if rect.width() >= 14 and rect.height() >= 14:
                    g = self.geometry()
                    dpr = self._dpr
                    reg = [
                        int((g.x() + rect.x()) * dpr),
                        int((g.y() + rect.y()) * dpr),
                        int(rect.width() * dpr),
                        int(rect.height() * dpr),
                    ]
                    self._finish(reg)
                else:
                    self._finish(None)

        def _finish(self, region) -> None:
            if self._done:
                return
            self._done = True
            self.hide()
            self.deleteLater()
            if callable(self._cb):
                self._cb(region)

        def paintEvent(self, event) -> None:  # noqa: N802
            p = QPainter(self)
            p.fillRect(self.rect(), QColor(6, 10, 22, 120))
            if self._origin is not None and self._current is not None:
                rect = QRect(self._origin, self._current).normalized()
                p.setCompositionMode(QPainter.CompositionMode_Clear)
                p.fillRect(rect, Qt.transparent)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                p.setPen(QPen(QColor("#38bdf8"), 2))
                p.drawRect(rect)
                p.setPen(QColor("#f1f5f9"))
                p.drawText(rect.x() + 6, max(18, rect.y() - 6),
                           f"{rect.width()} × {rect.height()} (отпустите для перевода)")
            else:
                p.setPen(QColor("#f1f5f9"))
                p.drawText(36, 46, "Выделите мышью область для перевода  ·  Esc / ПКМ — отмена")

    ov = _SnipOverlay(on_selected)
    try:
        screens = QGuiApplication.screens()
    except Exception:
        screens = []
    if len(screens) > 1:
        ov.show()
    else:
        ov.showFullScreen()
    ov.raise_()
    ov.activateWindow()
    try:
        ov.setFocus()
    except Exception:
        pass
    return ov

