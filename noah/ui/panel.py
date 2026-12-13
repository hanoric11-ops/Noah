"""Окно-панель Ной 5.0 — «Командный центр» в дизайне KIRA.

Дизайн-токены (палитра, радиусы, шрифты, свечения) извлечены из оригинального
app.asar Киры и воспроизведены на PySide6:

  • безрамочное окно с собственной шапкой: логотип-сфера, «Глобальный поиск»
    (Ctrl+K, ищет по диалогам, действиям и разделам), кнопки окна;
  • левый сайдбар с разделами НОЙ / ЗНАНИЯ / ДЕЙСТВИЯ / НАСТРОЙКА;
  • КОМАНДНЫЙ ЦЕНТР — приветствие-«герой», 4 карточки статистики, система
    (CPU/RAM/аптайм), карточка зрения с настоящим переключателем, «что Ной
    о тебе знает», последние диалоги/напоминания/действия, дорожная карта,
    правая колонка: состояние, быстрые действия, последние диалоги;
  • ДИАЛОГ — история диалогов + чат с бабблами в палитре KIRA;
  • НАПОМИНАНИЯ, ПАМЯТЬ, ДЕЙСТВИЯ, НАСТРОЙКИ, ЖУРНАЛ — как раньше,
    но в новом оформлении.

Трей, аватар и подтверждения — как в Фазах 2–4.
"""
import html
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)
from PySide6.QtGui import (
    QFont, QIcon, QPixmap, QPainter, QColor, QRadialGradient, QShortcut,
    QKeySequence, QDesktopServices, QCursor, QPainterPath, QPen,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

# Встроенные векторные SVG-иконки линейного стиля (без внешних ресурсов).
# Возвращает QIcon или None.
from noah.ui import icons as _icons
from noah.ui import tooltips as ui_tooltips
def _qicon(name: str):
    return _icons.qicon(name)


# Ленивый импорт requests — UI стартует быстрее.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests."""

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()
import psutil
from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__
from noah import config as cfgmod
from noah import backup as backupmod
from noah import i18n as i18nmod
from noah import ipc as ipcmod
from noah import voice as voicemod
# v0.36.4: голос Ной — свой движок: Blue TTS v3 (рот, процессор, студийное
# качество) + GigaAM-v3 (уши, ONNX; whisper — честный запасной). Сервер
# Voicebox выведен из тракта — модуль не импортируется, сервер сам не
# поднимается, видеопамять — только мозгу.
from noah import voice_engine as ve  # noqa: E402  — свой движок речи (v0.20.0)
from noah import hardware as hwmod
from noah import journal  # v0.9.17: чёрный ящик — панель тоже пишет шаги
from noah import support as supportmod  # поддержка ПО и отчёты разработчику
from noah import supervisor as supervisor_mod  # v0.33: белый список host в настройках
from noah.supervisor import ALLOWED_HOSTS
from noah.bus import BusClient
from noah.personal import PREF_CATEGORIES, WIZARD_STEPS
from .avatar import Avatar
from . import avatar_lib as alib

# ФИКС (ночной чек-ап pyflakes): раньше в трёх except-блоках звали log,
# которого в модуле нет — обработчик ошибок сам падал с NameError
# (ровно тот же класс бага, что убивал студию в v0.9.12).
log = logging.getLogger("noah.ui.panel")

STATE_LABELS = {
    "idle": "Я онлайн и готов",
    "thinking": "Думаю…",
    "acting": "Выполняю действие…",
    "waiting_confirm": "Жду вашего подтверждения",
}

RISK_LABELS = {"safe": "безопасно", "confirm": "с подтверждением",
               "динамический": "зависит от ситуации"}

# ============================================================ цветовые токены
# Spatial Obsidian & Cyan-Indigo 2026 — чистый воздух, стеклянные поверхности,
# ледяной циан и глубокий индиго вместо устаревшей фиолетовой темы.
BG0 = "#070b12"        # --bg-0   космический обсидиан (шапка, док, борта)
BG1 = "#0b111d"        # --bg-1   глубокий фон окна
BG2 = "#111927"        # --bg-2   поля ввода, попапы, меню
BG3 = "#172235"        # --bg-3   поверхности карточек, пилюли, ховеры
ACCENT = "#06b6d4"     # --accent (электрик-циан — основной акцент)
ACCENT_LIGHT = "#38bdf8"  # ледяной циан для акцентов и ховеров
ACCENT_2 = "#4f46e5"   # глубокий индиго для градиентов
ACCENT_TEXT = "#a5f3fc"
# Дополнительные акценты для статусов и интерактивности
OK_GREEN = "#34d399"       # успешно / вкл
WARN_AMBER = "#fbbf24"     # ожидание / предупреждение
ERR_RED = "#f87171"        # ошибка / выкл
TEXT0 = "#f1f5f9"
TEXT1 = "#cbd5e1"
TEXT2 = "#64748b"
BORDER = "rgba(56, 189, 248, 0.14)"
BORDER_STRONG = "rgba(34, 211, 238, 0.42)"

# Шаблон темы 2026: токены @...@ заменяются на значения выше.
_QSS_TEMPLATE = """
* { outline: none; }
QWidget { color: @TEXT0@; font-size: 14px; background: transparent;
         font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', 'Noto Sans', 'DejaVu Sans', sans-serif; }
QMainWindow { background: @BG1@; }
QLabel { background: transparent; }

/* ---------- шапка окна (52px glass command bar) ---------- */
QFrame#titlebar { background: rgba(7, 11, 18, 0.94); border: none; border-bottom: 1px solid @BORDER@; }
QLabel#brand { font-size: 15px; font-weight: 800; letter-spacing: 3px; color: @ACCENT_TEXT@; }
QLabel#brandSub { color: @TEXT2@; font-size: 12px; font-weight: 500; }
QLineEdit#search { background: rgba(17, 25, 39, 0.90); border: 1px solid @BORDER@; border-radius: 14px;
                   padding: 7px 16px; color: @TEXT0@; font-size: 13px; }
QLineEdit#search:focus { border: 1px solid @ACCENT@; background: #142033; }
QPushButton#guardBadge { background: rgba(52, 211, 153, 0.10);
                         border: 1px solid rgba(52, 211, 153, 0.28);
                         border-radius: 12px; padding: 5px 12px;
                         color: #6ee7b7; font-size: 11px; font-weight: 700; }
QPushButton#guardBadge:hover { background: rgba(52, 211, 153, 0.20);
                               border: 1px solid rgba(52, 211, 153, 0.52); color: #ffffff; }
QPushButton#guardBadgeWarn { background: rgba(251, 191, 36, 0.14);
                             border: 1px solid rgba(251, 191, 36, 0.36);
                             border-radius: 12px; padding: 5px 12px;
                             color: #fde68a; font-size: 11px; font-weight: 700; }
QPushButton#guardBadgeWarn:hover { background: rgba(251, 191, 36, 0.26); color: #ffffff; }
QPushButton#wbtn { background: transparent; border: none; border-radius: 10px;
                   padding: 5px 12px; color: @TEXT1@; font-size: 13px; font-weight: 600; }
QPushButton#wbtn:hover { background: rgba(56, 189, 248, 0.12); color: #ffffff; }
QPushButton#wbtnClose { background: transparent; border: none; border-radius: 10px;
                        padding: 5px 10px; color: @TEXT1@; font-size: 13px; font-weight: 600; }
QPushButton#wbtnClose:hover { background: #e81123; color: #ffffff; }
QPushButton#viewer_open_btn, QPushButton#help_mode_btn {
    background: rgba(23, 34, 53, 0.85); border: 1px solid @BORDER@;
    border-radius: 10px; padding: 3px 6px; color: @TEXT1@;
    font-size: 13px; font-weight: 700;
}
QPushButton#viewer_open_btn:hover, QPushButton#help_mode_btn:hover {
    background: rgba(56, 189, 248, 0.16); border: 1px solid @BORDER_STRONG@; color: #ffffff;
}
QPushButton#help_mode_btn:checked {
    background: rgba(6, 182, 212, 0.28); border: 1px solid @ACCENT_LIGHT@; color: #ffffff;
}
QListWidget#searchPop { background: @BG2@; border: 1px solid @BORDER_STRONG@;
                        border-radius: 12px; color: @TEXT0@; }

/* ---------- левый navigation rail ---------- */
QFrame#sidebar { background: rgba(9, 14, 24, 0.92); border: none; border-right: 1px solid @BORDER@; }
QLabel#navGroup { color: @TEXT2@; font-size: 10px; font-weight: 700;
                  letter-spacing: 0.6px; padding: 12px 8px 4px 12px; }
QPushButton#nav { background: transparent; color: @TEXT1@; text-align: left;
                  padding: 10px 14px; border-radius: 12px; border: 1px solid transparent;
                  font-weight: 600; font-size: 14px; }
QPushButton#nav:hover { background: rgba(56, 189, 248, 0.09); color: #ffffff;
                        border: 1px solid @BORDER@; }
QPushButton#nav:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                          stop:0 rgba(6, 182, 212, 0.22), stop:1 rgba(79, 70, 229, 0.14));
                          border: 1px solid @BORDER_STRONG@;
                          border-left: 3px solid @ACCENT_LIGHT@; color: #ffffff; }
QPushButton#nav:checked:disabled { color: @TEXT0@; }
QLabel#miniState { color: @TEXT2@; font-size: 11px; }

/* ---------- нижний стеклянный Command Dock ---------- */
QFrame#commandDock { background: rgba(8, 12, 22, 0.94); border: none;
                     border-top: 1px solid rgba(56, 189, 248, 0.22); }
QPushButton#dockBtn { background: rgba(23, 34, 53, 0.85); color: @TEXT1@;
                      border: 1px solid @BORDER@; border-radius: 11px;
                      padding: 6px 12px; font-size: 12px; font-weight: 600; }
QPushButton#dockBtn:hover { background: rgba(6, 182, 212, 0.18);
                          border: 1px solid @BORDER_STRONG@; color: #ffffff; }
QPushButton#dockBtn:checked { background: rgba(6, 182, 212, 0.24);
                            border: 1px solid @ACCENT_LIGHT@; color: #ffffff; }
QLabel#dockPill { background: rgba(23, 34, 53, 0.72); border: 1px solid @BORDER@;
                  border-radius: 10px; padding: 4px 10px; color: @TEXT1@;
                  font-size: 11px; font-weight: 600; }

/* ---------- акцентные чипы и быстрые кнопки ---------- */
QLabel#iconChip { background: rgba(6, 182, 212, 0.14); border: 1px solid @BORDER@;
                  border-radius: 12px; color: @ACCENT_TEXT@; font-size: 16px; }
QPushButton#chipBtn { background: rgba(17, 25, 39, 0.92); color: @TEXT1@; border: 1px solid @BORDER@;
                      border-radius: 12px; padding: 6px 6px; font-size: 11px;
                      font-weight: 600; text-align: left; }
QPushButton#chipBtn:hover { background: rgba(6, 182, 212, 0.16);
                          border: 1px solid @BORDER_STRONG@; color: #ffffff; }
QPushButton#chipBtn:checked { background: rgba(6, 182, 212, 0.24);
                            border: 1px solid @ACCENT_LIGHT@; color: #ffffff; }
QLabel#glowDot { color: #34d399; font-size: 12px; background: transparent; }

/* ---------- кнопки ---------- */
QPushButton { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
              stop:0 @ACCENT@, stop:1 @ACCENT_2@); color: #ffffff; border: none;
              border-radius: 11px; padding: 9px 18px; font-weight: 600; }
QPushButton:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 @ACCENT_LIGHT@, stop:1 @ACCENT@); }
QPushButton:pressed { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:1 @ACCENT_2@, stop:0 @ACCENT@); }
QPushButton:disabled { background: #141c2c; color: @TEXT2@; }
QPushButton#ghost { background: rgba(23, 34, 53, 0.85); border: 1px solid @BORDER@; color: @TEXT1@;
                    border-radius: 11px; }
QPushButton#ghost:hover { border: 1px solid @BORDER_STRONG@; color: #ffffff;
                          background: rgba(6, 182, 212, 0.12); }
QPushButton#ghost:pressed { background: rgba(6, 182, 212, 0.22); }
QPushButton#ghost:checked { border: 1px solid @ACCENT_LIGHT@; color: #ffffff;
                            background: rgba(6, 182, 212, 0.22); }
QPushButton#miniGhost { background: rgba(23, 34, 53, 0.85); border: 1px solid @BORDER@; color: @TEXT1@;
                        border-radius: 9px; padding: 4px 11px; font-size: 12px;
                        font-weight: 600; }
QPushButton#miniGhost:hover { border: 1px solid @BORDER_STRONG@; color: #ffffff;
                              background: rgba(6, 182, 212, 0.14); }
QPushButton#miniGhost:checked { border: 1px solid @ACCENT_LIGHT@; color: #ffffff;
                                background: rgba(6, 182, 212, 0.24); }
QPushButton#danger { background: rgba(239, 68, 68, 0.12);
                     border: 1px solid rgba(239, 68, 68, 0.30); color: #fca5a5;
                     border-radius: 11px; }
QPushButton#danger:hover { background: rgba(239, 68, 68, 0.22); color: #ffffff; }

/* ---------- Bento карточки ---------- */
QFrame#card { background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
              stop:0 rgba(21, 31, 49, 0.90), stop:1 rgba(13, 20, 33, 0.94));
              border: 1px solid @BORDER@; border-radius: 16px; }
QFrame#card:hover { border: 1px solid @BORDER_STRONG@;
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(26, 39, 61, 0.96), stop:1 rgba(16, 25, 42, 0.96)); }
QFrame#heroCard { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                  stop:0 rgba(6, 182, 212, 0.22), stop:0.52 rgba(21, 31, 52, 0.94),
                  stop:1 rgba(79, 70, 229, 0.26));
                  border: 1px solid rgba(56, 189, 248, 0.38); border-radius: 18px; }
QFrame#cardActive { background: rgba(6, 182, 212, 0.14); border: 2px solid @ACCENT@;
                    border-radius: 16px; }
QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: @BG3@; }
QSlider::sub-page:horizontal { border-radius: 3px; background: @ACCENT@; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -5px 0; border-radius: 8px;
                             background: #ffffff; border: 2px solid @ACCENT@; }
QLabel#heroTitle { font-size: 25px; font-weight: 800; color: #ffffff; }
QLabel#heroSub { color: @TEXT1@; font-size: 13px; }
QLabel#page { font-size: 24px; font-weight: 800; color: #ffffff; }
QLabel#pageSub { color: @TEXT2@; font-size: 13px; }
QLabel#statValue { font-size: 25px; font-weight: 800; color: #ffffff; }
QLabel#statLabel { color: @TEXT2@; font-size: 12px; }
QLabel#groupTitle { color: #7dd3fc; font-size: 11px; font-weight: 700;
                    letter-spacing: 1.6px; }
QLabel#chip { background: rgba(6, 182, 212, 0.14); border: 1px solid @BORDER@;
              border-radius: 10px; padding: 5px 12px; color: @ACCENT_TEXT@;
              font-size: 12px; font-weight: 600; }
QFrame#prefCell { background: rgba(6, 182, 212, 0.07); border: 1px solid @BORDER@;
                  border-radius: 11px; }
QFrame#prefCell:hover { border: 1px solid @BORDER_STRONG@; }
QLabel#miniLog { color: @TEXT2@; font-family: 'Cascadia Code', 'Consolas', monospace;
                 font-size: 11px; }
QLabel#sysLine { color: @TEXT1@; font-size: 13px; }
QLabel#dot { color: #34d399; font-size: 12px; }

/* ---------- прогресс-бары ---------- */
QProgressBar { background: rgba(56, 189, 248, 0.12); border: none;
               border-radius: 6px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { border-radius: 6px;
                      background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                      stop:0 @ACCENT@, stop:1 @ACCENT_2@); }

/* ---------- поля ввода и списки ---------- */
QTextBrowser, QPlainTextEdit {
    background: @BG2@; border: 1px solid @BORDER@; border-radius: 12px;
    padding: 10px 14px; color: @TEXT0@; selection-background-color: rgba(6, 182, 212, 0.36);
}
QLineEdit, QComboBox {
    background: @BG2@; border: 1px solid @BORDER@; border-radius: 11px;
    padding: 5px 12px; color: @TEXT0@; selection-background-color: rgba(6, 182, 212, 0.36);
}
QComboBox {
    padding: 6px 30px 6px 12px; min-height: 20px;
}
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right; width: 26px;
    border-left: 1px solid @BORDER@; border-top-right-radius: 11px;
    border-bottom-right-radius: 11px; background: rgba(6, 182, 212, 0.10);
}
QComboBox::down-arrow { width: 12px; height: 12px; @CHEVRON_ARROW@ }
QComboBox QLineEdit {
    border: none; background: transparent; padding: 0px; border-radius: 0px;
}

QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextBrowser:focus {
    border: 1px solid @ACCENT@; background: #142033; }
QComboBox QAbstractItemView { background: @BG2@; color: @TEXT0@; border: 1px solid @BORDER_STRONG@;
    border-radius: 11px; selection-background-color: rgba(6, 182, 212, 0.32);
    padding: 6px 6px; outline: none; }
QComboBox QAbstractItemView::item { padding: 7px 12px; min-height: 24px; border-radius: 7px; }
QListWidget { background: transparent; border: none; color: @TEXT1@; }
QListWidget::item { padding: 9px 12px; border-radius: 10px; margin: 1px 2px; }

QListWidget::item:hover { background: rgba(56, 189, 248, 0.10); color: @TEXT0@; }
QListWidget::item:selected { background: rgba(6, 182, 212, 0.22); color: #ffffff; }
QListWidget::indicator { width: 16px; height: 16px; border-radius: 5px;
                         border: 1px solid rgba(56, 189, 248, 0.45); background: @BG2@; }
QListWidget::indicator:hover { border: 1px solid @ACCENT@; }
QListWidget::indicator:checked { background: @ACCENT@; border-color: @ACCENT@;
                                 @CHECK_IMG@ }
QTreeView { background: @BG2@; alternate-background-color: rgba(255, 255, 255, 0.03);
            border: 1px solid @BORDER@; border-radius: 12px; color: @TEXT0@; }
QTreeView::item { padding: 4px 6px; }
QTreeView::item:hover { background: rgba(56, 189, 248, 0.12); color: @TEXT0@; }
QTreeView::item:selected { background: rgba(6, 182, 212, 0.24); color: #ffffff; }
QHeaderView::section { background: @BG3@; color: @TEXT1@; border: none;
                       border-right: 1px solid @BORDER@; padding: 5px 8px; }

/* ---------- настройки ---------- */
QGroupBox { background: rgba(17, 25, 39, 0.80); border: 1px solid @BORDER@;
            border-radius: 16px; margin-top: 16px; padding: 14px 10px 10px 10px; }
QGroupBox::title { color: @TEXT1@; subcontrol-origin: margin; left: 16px; padding: 0 6px;
                   font-weight: 600; }
QCheckBox { color: @TEXT1@; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px;
                       border: 1px solid rgba(56, 189, 248, 0.45); background: @BG2@; }

QCheckBox::indicator:hover { border: 1px solid @ACCENT@; }
QCheckBox::indicator:checked { background: @ACCENT@; border-color: @ACCENT@;
                                @CHECK_IMG@ }

/* ---------- служебные ---------- */
QMenu { background: @BG2@; border: 1px solid @BORDER_STRONG@; border-radius: 12px;
        color: @TEXT0@; padding: 6px; }
QMenu::item { padding: 8px 24px; border-radius: 8px; }
QMenu::item:hover { background: rgba(56, 189, 248, 0.12); }
QMenu::item:selected { background: rgba(6, 182, 212, 0.32); }
QMessageBox { background: @BG2@; }
QMessageBox QLabel { color: @TEXT0@; }
QToolTip { background: @BG2@; color: @TEXT0@; border: 1px solid @BORDER_STRONG@;
           padding: 8px 12px; border-radius: 9px; font-size: 12px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(56, 189, 248, 0.24);
                              border-radius: 5px; min-height: 40px;
                              border: 2px solid transparent; }
QScrollBar::handle:vertical:hover { background: rgba(56, 189, 248, 0.48); }
QScrollBar::handle:vertical:pressed { background: rgba(6, 182, 212, 0.65); }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(56, 189, 248, 0.24);
                                border-radius: 5px; min-width: 40px;
                                border: 2px solid transparent; }
QScrollBar::handle:horizontal:hover { background: rgba(56, 189, 248, 0.48); }
QScrollBar::handle:horizontal:pressed { background: rgba(6, 182, 212, 0.65); }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

/* ---------- верхние подвкладки и вкладки настроек ---------- */
QFrame#subtabBar { background: rgba(11, 17, 29, 0.85); border-bottom: 1px solid @BORDER@; }
QPushButton#subtab { background: transparent; color: @TEXT2@; border: 1px solid transparent;
                     border-radius: 10px; padding: 6px 14px; font-weight: 600; font-size: 13px; }
QPushButton#subtab:hover { background: rgba(56, 189, 248, 0.14); color: @TEXT0@; }
QPushButton#subtab:checked { background: rgba(6, 182, 212, 0.22); color: #ffffff;
                           border: 1px solid rgba(56, 189, 248, 0.48); }
QTabWidget#settingsTabs::pane { border: 1px solid @BORDER@; border-radius: 14px;
                               background: rgba(17, 25, 39, 0.50); top: -1px; }
QTabWidget#settingsTabs QTabBar::tab { background: rgba(23, 34, 53, 0.72); color: @TEXT2@;
                                       border: 1px solid @BORDER@; border-bottom: none;
                                       border-top-left-radius: 11px; border-top-right-radius: 11px;
                                       padding: 8px 16px; margin-right: 4px; font-weight: 600; }
QTabWidget#settingsTabs QTabBar::tab:hover { color: @TEXT0@; background: rgba(56, 189, 248, 0.16); }
QTabWidget#settingsTabs QTabBar::tab:selected { color: #ffffff; background: rgba(6, 182, 212, 0.28);
                                              border-color: @ACCENT@; }

/* ---------- живые элементы интерфейса (статус-пилюля, быстрый старт, печать) ---------- */
QPushButton#headerStatusPill { background: rgba(52, 211, 153, 0.12);
                               border: 1px solid rgba(52, 211, 153, 0.32);
                               border-radius: 12px; padding: 5px 12px;
                               color: #6ee7b7; font-size: 11px; font-weight: 700; }
QPushButton#headerStatusPill:hover { background: rgba(52, 211, 153, 0.22);
                                     border: 1px solid rgba(52, 211, 153, 0.56); color: #ffffff; }
QPushButton#heroChipBtn { background: rgba(15, 23, 42, 0.78); color: @ACCENT_TEXT@;
                          border: 1px solid rgba(56, 189, 248, 0.26); border-radius: 12px;
                          padding: 6px 13px; font-size: 12px; font-weight: 600; }
QPushButton#heroChipBtn:hover { background: rgba(6, 182, 212, 0.24);
                                border: 1px solid @ACCENT_LIGHT@; color: #ffffff; }
QFrame#chatTypingBar { background: rgba(6, 182, 212, 0.10);
                       border: 1px solid rgba(56, 189, 248, 0.28);
                       border-radius: 11px; }
QLabel#chatTypingLabel { color: @ACCENT_TEXT@; font-size: 12px; font-weight: 600; }
QFrame#proactiveCard { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                       stop:0 rgba(56, 189, 248, 0.14), stop:0.55 rgba(18, 28, 48, 0.94),
                       stop:1 rgba(139, 92, 246, 0.18));
                       border: 1px solid rgba(56, 189, 248, 0.36); border-radius: 16px; }
QFrame#chatFollowupsBar { background: rgba(15, 23, 42, 0.72);
                          border: 1px solid rgba(56, 189, 248, 0.22);
                          border-radius: 12px; }
"""


def make_qss(scale: int = 100) -> str:
    """Тема KIRA с масштабом: все px-размеры умножаются на scale/100.

    v0.9.0: «подгонять экран под себя» — масштаб интерфейса 90–130 %.
    """
    k = max(0.8, min(1.4, (scale or 100) / 100.0))
    chk_path, chv_path = _icons.qss_icon_paths()
    chk_rule = f"image: url({chk_path});" if chk_path else "image: none;"
    chv_rule = f"image: url({chv_path});" if chv_path else "image: none;"
    qss = (_QSS_TEMPLATE
           .replace("@CHECK_IMG@", chk_rule)
           .replace("@CHEVRON_ARROW@", chv_rule)
           .replace("@BG0_@", BG0[1:])          # для альфы шапки #f2 + BG0
           .replace("@BG0@", BG0).replace("@BG1@", BG1).replace("@BG2@", BG2)
           .replace("@BG3@", BG3).replace("@ACCENT@", ACCENT).replace("@ACCENT_2@", ACCENT_2)
           .replace("@ACCENT_LIGHT@", ACCENT_LIGHT)
           .replace("@ACCENT_TEXT@", ACCENT_TEXT).replace("@TEXT0@", TEXT0)
           .replace("@TEXT1@", TEXT1).replace("@TEXT2@", TEXT2)
           .replace("@BORDER@", BORDER).replace("@BORDER_STRONG@", BORDER_STRONG))
    if abs(k - 1.0) < 0.01:
        return qss

    def _px(m: "re.Match[str]") -> str:
        return f"{max(1, round(int(m.group(1)) * k))}px"

    import re as _re
    return _re.sub(r"(\d+)px", _px, qss)


QSS = make_qss(100)


# ------------------------------------------------------------------ helpers
def sphere_pixmap(d: int) -> QPixmap:
    """Квантовая бирюзово-индиговая сфера-эмблема Ной."""
    d = max(10, int(d))
    pm = QPixmap(d, d)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QRadialGradient(QPoint(int(d * 0.34), int(d * 0.28)), int(d * 0.78))
    g.setColorAt(0.0, QColor("#e0f2fe"))
    g.setColorAt(0.32, QColor("#22d3ee"))
    g.setColorAt(0.72, QColor("#4f46e5"))
    g.setColorAt(1.0, QColor("#0f172a"))
    p.setBrush(g)
    p.setPen(QPen(QColor(103, 232, 249, 140), max(1.0, d * 0.04)))
    p.drawEllipse(1, 1, d - 2, d - 2)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 190))
    p.drawEllipse(int(d * 0.22), int(d * 0.16), int(d * 0.18), int(d * 0.11))
    p.end()
    return pm


def make_tray_icon() -> QIcon:
    return QIcon(sphere_pixmap(128))


def greet_word() -> str:
    h = time.localtime().tm_hour
    if 5 <= h < 12:
        return "Доброе утро"
    if 12 <= h < 17:
        return "Добрый день"
    if 17 <= h < 23:
        return "Добрый вечер"
    return "Доброй ночи"


def _ht_code(pos: QPoint, w: int, h: int, maximized: bool) -> int:
    """WM_NCHITTEST-код для безрамочного окна: края и углы для ресайза."""
    m = 8   # v0.9.1: зона захвата шире — 6px было мелко для мыши
    if not maximized:
        left, right = pos.x() <= m, pos.x() >= w - m
        top, bottom = pos.y() <= m, pos.y() >= h - m
        if top and left:
            return 13
        if top and right:
            return 14
        if bottom and left:
            return 16
        if bottom and right:
            return 17
        if left:
            return 10
        if right:
            return 11
        if top:
            return 12
        if bottom:
            return 15
    return 0


_EDGE_M = 8   # запасная зона ресайза мышью (если HT-путь не сработал)


def _edge_flags(pos: QPoint, w: int, h: int) -> str:
    """Какие края под курсором: подстрока из 'ltrb' (left/top/right/bottom)."""
    e = ""
    if pos.x() <= _EDGE_M:
        e += "l"
    if pos.x() >= w - _EDGE_M:
        e += "r"
    if pos.y() <= _EDGE_M:
        e += "t"
    if pos.y() >= h - _EDGE_M:
        e += "b"
    return e


class FlowLayout(QLayout):
    """Раскладка с ПЕРЕНОСОМ строк (v0.9.3).

    Раньше длинные ряды (чипы «что Ной знает», быстрые папки проводника,
    ряды кнопок) жили в QHBoxLayout — их общая минимальная ширина была
    огромной, окно не могло сузиться, и содержимое обрезалось («разделы
    прячутся»). FlowLayout переносит элементы на новую строку, поэтому
    минимальная ширина равна самому широкому элементу — разделы плавно
    перестраиваются по свободному месту окна, ничего не пропадает.
    """

    def __init__(self, parent=None, margin: int = 0, spacing: int = 8) -> None:
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items: list = []

    # --- служебное -------------------------------------------------------
    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def addLayout(self, lay) -> None:  # noqa: N802
        self.addChildLayout(lay)   # иначе под-раскладка не получит родителя и схлопнется в 0×0
        self._items.append(lay)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def invalidate(self) -> None:
        super().invalidate()

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(Qt.Horizontal)

    # --- геометрия -------------------------------------------------------
    def _do_layout(self, rect, apply: bool):
        m = self.contentsMargins()
        left = rect.x() + m.left()
        x = left
        y = rect.y() + m.top()
        line_h = 0
        right = rect.right() - m.right()
        avail = max(40, right - left + 1)
        for it in self._items:
            sh = it.sizeHint()
            base_w = sh.width()
            _iw = it.widget() if hasattr(it, "widget") else None
            if _iw is not None and isinstance(_iw, QComboBox):
                base_w += 68
            w = min(base_w, avail)
            h = it.heightForWidth(w) if it.hasHeightForWidth() else sh.height()
            nx = x + w
            if nx - 1 > right and x > left:        # не влез — новая строка
                x = left
                y += line_h + self._spacing
                line_h = 0
                nx = x + w
            if apply:
                it.setGeometry(QRect(QPoint(x, y), QSize(w, h)))
            x = nx + self._spacing
            line_h = max(line_h, h)
        return y + line_h + m.bottom() - rect.y()

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, True)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        # v0.9.3: берём ИМЕННО minimumSize (для переносящихся QLabel он мал),
        # а не sizeHint (полная ширина текста) — иначе минимум карточки-героя
        # снова выталкивал контент за пределы узкого окна
        m = self.contentsMargins()
        w = h = 0
        for it in self._items:
            s = it.minimumSize()
            if s.width() <= 0 or s.height() <= 0:
                s = it.sizeHint()
            w = max(w, min(s.width(), 220))
            h = max(h, s.height())
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def heightForWidth(self, w) -> int:  # noqa: N802
        m = self.contentsMargins()
        return self._do_layout(QRect(0, 0, w, 0), False) + m.top() + m.bottom()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True


class _AdaptiveScrollArea(QScrollArea):
    """QScrollArea, прижимающий ширину контента к ширине viewport без обрезки справа."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def _fit_content_width(self) -> None:
        try:
            w = self.widget()
            vp = self.viewport()
            if w is None or vp is None:
                return
            vw = vp.width()
            if vw > 40:
                w.setMinimumWidth(vw)
                w.setMaximumWidth(vw)
                lay = w.layout()
                if lay is not None:
                    lay.invalidate()
                    lay.activate()
                w.updateGeometry()
                need_h = max(
                    vp.height(),
                    lay.heightForWidth(vw) if (lay is not None and lay.hasHeightForWidth()) else 0,
                    w.minimumSizeHint().height(),
                )
                if w.width() != vw or w.height() < need_h:
                    w.resize(vw, need_h)
        except RuntimeError:
            pass

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_content_width()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_content_width)


class Backdrop(QWidget):
    """Фон окна: глубокий космический обсидиан + тонкое циан-индиговое северное сияние."""

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(BG1))
        g1 = QRadialGradient(QPoint(int(r.width() * 0.82), int(r.height() * 0.04)),
                             max(240, int(r.width() * 0.58)))
        g1.setColorAt(0.0, QColor(6, 182, 212, 34))
        g1.setColorAt(1.0, QColor(6, 182, 212, 0))
        p.fillRect(r, g1)
        g2 = QRadialGradient(QPoint(int(r.width() * 0.08), int(r.height() * 0.96)),
                             max(200, int(r.width() * 0.48)))
        g2.setColorAt(0.0, QColor(79, 70, 229, 38))
        g2.setColorAt(1.0, QColor(79, 70, 229, 0))
        p.fillRect(r, g2)
        p.end()


class CursorGlow(QWidget):
    """Мягкий фоновый отсвет рядом с курсором в циан-индиговой палитре Ной."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._d = 320
        self.setFixedSize(self._d, self._d)
        self._target = QPoint(0, 0)
        self._has_target = False
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def retarget(self, gpos: QPoint) -> None:
        p = self.parentWidget().mapFromGlobal(gpos)
        self._target = QPoint(p.x() - self._d // 2, p.y() - self._d // 2)
        if not self._has_target:
            self._has_target = True
            self.move(self._target)
            self.show()
            self.raise_()
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        cur = self.pos()
        nxt = cur + (self._target - cur) * 0.3
        if (nxt - self._target).manhattanLength() <= 2:
            nxt = self._target
            self._timer.stop()
        self.move(nxt)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QRadialGradient(QPoint(self._d // 2, self._d // 2), self._d // 2)
        g.setColorAt(0.0, QColor(34, 211, 238, 28))
        g.setColorAt(0.45, QColor(79, 70, 229, 14))
        g.setColorAt(1.0, QColor(79, 70, 229, 0))
        p.fillRect(self.rect(), g)
        p.end()


class NotificationBubble(QWidget):
    """v0.9.2 «облачко у аватара» — разговорное уведомление (просьба хозяина).

    • всплывает У АВАТАРА, как облачко в комиксе, и ВИСИТ, пока сам не
      закроешь крестиком на краю облачка (никаких авто-скрытий);
    • живёт ОТДЕЛЬНЫМ окном: панель может быть свёрнута в трей — облачко
      всё равно на экране (раньше напоминание «просто пропадало»);
    • несколько уведомлений собираются стопкой (максимум 4, старые уходят);
    • облачко можно перетащить мышью, если оно заслоняет что-то важное;
    • v0.9.4: напоминание ОЗВУЧИВАЕТСЯ голосом (Speaker), а закрывается
      крестиком ИЛИ фразой «закрой напоминание» (голосом/в чате — ядро
      шлёт notify.close_all, панель тут же убирает облачка).
    """

    MAX_BUBBLES = 4
    _stack: list["NotificationBubble"] = []   # живые облачка (снизу вверх)

    def __init__(self, title: str, text: str, anchor: QPoint | None = None):
        super().__init__(None)     # топ-уровень: не прячется вместе с панелью
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._anchor = QPoint(anchor) if anchor is not None else None
        self._w = 330
        self._drag_off: QPoint | None = None

        body = QWidget(self)
        body.setObjectName("bubbleBody")
        bv = QVBoxLayout(body)
        bv.setContentsMargins(16, 12, 40, 26)   # справа место под крестик, снизу под хвостик
        bv.setSpacing(4)
        self.lab_title = QLabel(str(title or "").strip())
        self.lab_title.setStyleSheet(
            "color:#e9e4ff; font-weight:700; font-size:14px; background:transparent;")
        self.lab_title.setWordWrap(True)
        self.lab_text = QLabel(text)
        self.lab_text.setStyleSheet(
            f"color:{TEXT1}; font-size:13px; background:transparent;")
        self.lab_text.setWordWrap(True)
        bv.addWidget(self.lab_title)
        if text and text != title:
            bv.addWidget(self.lab_text)

        self.btn_close = QPushButton("✕", body)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setToolTip("Закрыть (облачко висит, пока сам не закроешь)")
        self.btn_close.setStyleSheet(
            "QPushButton { color:#a5f3fc; background:rgba(6,182,212,0.16); "
            "border:1px solid rgba(56,189,248,0.38); border-radius:13px; font-size:12px; }"
            "QPushButton:hover { background:rgba(6,182,212,0.40); color:#ffffff; }")
        self.btn_close.clicked.connect(self.close)

        self.setFixedWidth(self._w)
        body.setFixedWidth(self._w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(body)
        self.body = body

    # ---------------------------------------------------------------- показ
    @classmethod
    def show_notification(cls, title: str, text: str,
                          anchor: QPoint | None = None) -> "NotificationBubble":
        b = cls(title, text, anchor)
        cls._stack.append(b)
        # стопка: максимум MAX_BUBBLES, лишние (старые) закрываем
        while len(cls._stack) > cls.MAX_BUBBLES:
            old = cls._stack.pop(0)
            try:
                old.close()
            except Exception:
                pass
        b.show()                       # позиция — в showEvent (нужен размер)
        return b

    @classmethod
    def close_all(cls) -> None:
        for b in list(cls._stack):
            try:
                b.close()
            except Exception:
                pass
        cls._stack.clear()

    @classmethod
    def bubbles(cls) -> list["NotificationBubble"]:
        return list(cls._stack)

    # ------------------------------------------------------------ геометрия
    def _tail_point(self) -> QPoint:
        """Точка экрана, к которой тянется хвостик (аватар или угол)."""
        return self._anchor

    def _place(self) -> None:
        h = self.sizeHint().height()
        self.resize(self._w, max(84, h))
        scr = None
        try:
            from PySide6.QtWidgets import QApplication
            scr = QApplication.screenAt(self._anchor) if self._anchor else None
            if scr is None:
                scr = QApplication.primaryScreen()
            geo = scr.availableGeometry()
        except Exception:
            geo = None
        # стопка: каждое следующее облачко — НАД предыдущим (не перекрываются)
        try:
            idx = NotificationBubble._stack.index(self)
        except ValueError:
            idx = 0
        shift = idx * (self.height() + 8)
        if self._anchor is not None and geo is not None:
            # облачко слева от аватара, хвостик — к его верхней части
            x = self._anchor.x() - self._w - 14
            y = self._anchor.y() + 26 - shift
            x = max(geo.left() + 8, min(x, geo.right() - self._w - 8))
            y = max(geo.top() + 8, min(y, geo.bottom() - self.height() - 8))
        elif geo is not None:
            x = geo.right() - self._w - 20
            y = geo.bottom() - self.height() - 48 - shift
            y = max(geo.top() + 8, y)
        else:
            x, y = 100, 100
        self.move(x, y)
        self.btn_close.move(self._w - 32, 8)
        self.raise_()

    def showEvent(self, event) -> None:  # noqa: N802
        self._place()
        super().showEvent(event)

    def _restack(self) -> None:
        """После закрытия одного облачка остальные уплотняются вниз."""
        for b in self._stack:
            b._place()

    # ------------------------------------------------------------ поведение
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_off = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_off is not None:
            self.move(event.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_off = None

    def closeEvent(self, event) -> None:  # noqa: N802
        if self in NotificationBubble._stack:
            NotificationBubble._stack.remove(self)
            self._restack()
        super().closeEvent(event)

    # ------------------------------------------------------------ отрисовка
    def paintEvent(self, event) -> None:  # noqa: N802
        """Скруглённое облачко с хвостиком к аватару — Spatial Obsidian & Cyan."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        body = QRectF(0.5, 0.5, self._w - 1, self.height() - 22)
        path = QPainterPath()
        path.addRoundedRect(body, 14, 14)
        # хвостик вправо-вниз — к аватару (или просто вниз, если якоря нет)
        tip_x, tip_y = self._w - 46, self.height() - 2
        tail = QPainterPath()
        tail.moveTo(self._w - 78, self.height() - 24)
        tail.lineTo(tip_x, tip_y)
        tail.lineTo(self._w - 40, self.height() - 20)
        tail.closeSubpath()
        for pp in (path, tail):
            p.fillPath(pp, QColor(BG2))
        p.setPen(QPen(QColor(34, 211, 238, 96), 1.2))
        p.drawPath(path)
        p.drawLine(QPointF(self._w - 78, self.height() - 24),
                   QPointF(tip_x, tip_y))
        p.drawLine(QPointF(tip_x, tip_y),
                   QPointF(self._w - 40, self.height() - 20))
        p.end()


class TitleBar(QFrame):
    """Шапка окна Spatial Shell: эмблема-сфера, центрированный глобальный поиск, Страж, окна."""

    def __init__(self, panel: "Panel"):
        super().__init__(panel)
        self.setObjectName("titlebar")
        self.setFixedHeight(52)
        self.panel = panel

        h = QHBoxLayout(self)
        h.setContentsMargins(16, 8, 12, 8)
        h.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(sphere_pixmap(26))
        logo.setFixedSize(26, 26)
        h.addWidget(logo)
        brand = QLabel(APP_NAME.upper())
        brand.setObjectName("brand")
        h.addWidget(brand)
        sub = QLabel("AI OS")
        sub.setObjectName("brandSub")
        self.sub = sub
        h.addWidget(sub)
        h.addStretch(1)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("⌘  Быстрый поиск по Ною…      Ctrl+K")
        self.search.setMinimumWidth(180)
        self.search.setMaximumWidth(440)
        self.search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.search.returnPressed.connect(self._on_search_go)
        self.search.installEventFilter(self)
        h.addWidget(self.search, 1)

        try:
            _n_hosts = len(supervisor_mod.get_allowed_hosts())
        except Exception:
            _n_hosts = 0
        self.status_pill = QPushButton("● Готов")
        self.status_pill.setObjectName("headerStatusPill")
        self.status_pill.setCursor(Qt.PointingHandCursor)
        self.status_pill.setToolTip("Текущее состояние Ноя (клик откроет Диалог)")
        self.status_pill.clicked.connect(lambda: panel._switch_page(panel.PAGE_CHAT))
        h.addWidget(self.status_pill)

        self.guard_btn = QPushButton(f"Страж: {_n_hosts}")
        self.guard_btn.setObjectName("guardBadge")
        _g_ic = _qicon("shield")
        if _g_ic is not None:
            self.guard_btn.setIcon(_g_ic)
            self.guard_btn.setIconSize(QSize(14, 14))
        self.guard_btn.setCursor(Qt.PointingHandCursor)
        self.guard_btn.setToolTip("Открыть раздел «Безопасность» и белые списки Стража")
        self.guard_btn.clicked.connect(lambda: panel._switch_page(panel.PAGE_SECURITY))
        h.addWidget(self.guard_btn)

        self.viewer_btn = QPushButton("")
        self.viewer_btn.setObjectName("viewer_open_btn")
        _v_ic = _qicon("eye")
        if _v_ic is not None:
            self.viewer_btn.setIcon(_v_ic)
            self.viewer_btn.setIconSize(QSize(15, 15))
        else:
            self.viewer_btn.setText("👁")
        self.viewer_btn.setCursor(Qt.PointingHandCursor)
        self.viewer_btn.setFixedSize(34, 30)
        self.viewer_btn.setToolTip(
            "Интерактивный просмотр отчётов, Diff и визуальная разметка скриншота (Ctrl+Shift+V)"
        )
        self.viewer_btn.clicked.connect(lambda: panel._open_review_viewer())
        h.addWidget(self.viewer_btn)

        self.help_btn = QPushButton("?")
        self.help_btn.setObjectName("help_mode_btn")
        self.help_btn.setCheckable(True)
        self.help_btn.setCursor(Qt.PointingHandCursor)
        self.help_btn.setFixedSize(32, 30)
        self.help_btn.setToolTip(
            "Режим подсказок по экрану: клик по любой кнопке объяснит её (Ctrl+Shift+/)"
        )
        self.help_btn.clicked.connect(panel._toggle_help_mode)
        h.addWidget(self.help_btn)

        h.addStretch(1)

        for text, cb, name in (("—", panel.showMinimized, "wbtn"),
                               ("□", panel._toggle_maximize, "wbtn"),
                               ("✕", panel._on_title_close, "wbtnClose")):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(36, 30)
            b.clicked.connect(cb)
            h.addWidget(b)

        self.popup = QListWidget(self)
        self.popup.setObjectName("searchPop")
        self.popup.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.popup.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.popup.setFocusPolicy(Qt.NoFocus)
        self.popup.hide()
        self.popup.itemClicked.connect(self._on_pick)

    # ---- ресайз-края: курсор и перетаскивание окна за шапку
    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if obj is self.search and ev.type() == ev.Type.FocusOut:
            QTimer.singleShot(220, self.popup.hide)
        return super().eventFilter(obj, ev)

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:  # noqa: N802
        self.panel._toggle_maximize()

    def resizeEvent(self, ev) -> None:  # noqa: N802
        super().resizeEvent(ev)
        if getattr(self, "sub", None) is not None:
            self.sub.setVisible(self.width() >= 900)

    # ---- поиск
    def _matches(self, query: str) -> list[tuple[str, str, object]]:
        q = query.strip().lower()
        out: list[tuple[str, str, object]] = []
        if not q:
            return out
        p = self.panel
        seen: set[str] = set()

        def add(kind: str, title: str, data: object) -> None:
            key = kind + str(data)
            if key in seen:
                return
            seen.add(key)
            icons = {"Диалог": "chat", "Действие": "zap", "Раздел": "list"}
            out.append((f"{kind}: {title}", icons.get(kind, "info"), (kind, data)))

        for sid, it in p._sessions.items():
            title = it.get("title", "Диалог")
            if q in title.lower():
                add("Диалог", title, sid)
        for a in p._actions_cache:
            name = a.get("name", "")
            if q in name.lower() or q in a.get("description", "").lower():
                add("Действие", f"{name} — {a.get('description', '')[:40]}", name)
        for idx, label in p.PAGE_LABELS:
            if q in label.lower():
                add("Раздел", label, idx)
        return out[:8]

    def _on_search(self, text: str) -> None:
        found = self._matches(text)
        if not found:
            self.popup.clear()
            self.popup.hide()
            return
        self.popup.clear()
        for title, icon_name, payload in found:
            ic = _qicon(icon_name)
            row = QListWidgetItem(ic, title) if ic is not None else QListWidgetItem(title)
            row.setData(Qt.UserRole, payload)
            self.popup.addItem(row)
        self.popup.setFixedWidth(460)
        self.popup.setFixedHeight(min(8, self.popup.count()) * 38 + 14)
        pos = self.search.mapToGlobal(QPoint(0, self.search.height() + 6))
        self.popup.move(pos)
        self.popup.show()

    def _on_search_go(self) -> None:
        if self.popup.count() > 0:
            self._pick(self.popup.item(0))
        else:
            text = self.search.text().strip()
            if text:  # не нашли — спросим Ной прямо
                self.search.clear()
                self.popup.hide()
                self.panel._ask_from_search(text)

    def _on_pick(self, item: QListWidgetItem) -> None:
        self._pick(item)

    def _pick(self, item: QListWidgetItem) -> None:
        kind, data = item.data(Qt.UserRole)
        self.search.clear()
        self.popup.hide()
        p = self.panel
        if kind == "Диалог":
            p._open_session_by_id(data)
        elif kind == "Действие":
            p._switch_page(p.PAGE_ACTIONS)
        else:
            p._switch_page(int(data))


class _WheelGuard(QObject):
    """Глушит колесо мыши на выпадающих списках: значение меняется только
    кликом. Иначе при прокрутке страницы настроек случайно слетает модель."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Wheel:
            return True
        return super().eventFilter(obj, event)


def _fit_combo_popup(combo, min_width: int = 0) -> None:
    """Настраивает ширину выпадающего списка QComboBox так, чтобы пункты не обрезались слева/справа."""
    try:
        if not combo.isEditable():
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(14)
        view = combo.view()
        if view is not None:
            view.setTextElideMode(Qt.ElideNone)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            try:
                fm = combo.fontMetrics()
                max_w = max(
                    (fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())),
                    default=120,
                )
            except Exception:
                max_w = 180
            target_w = max(int(min_width or 0), int(combo.width() or 0), min(max_w + 64, 480))
            view.setMinimumWidth(target_w)
        if min_width > 0:
            combo.setMinimumWidth(int(min_width))
    except Exception:
        pass


def _no_wheel(combo) -> None:
    """Подключает глушитель колеса к комбобоксу и его выпадающему списку."""
    guard = _WheelGuard(combo)
    combo.installEventFilter(guard)
    try:
        combo.view().installEventFilter(guard)
    except Exception:
        pass
    _fit_combo_popup(combo)


class _KeyTestWorker(QObject):
    """Фоновая проверка API-ключа (кнопка «Проверить» в настройках).

    Работает в обычном потоке Python, результат возвращает сигналом —
    QMessageBox показывается только в GUI-потоке. Если Ной сам опознал
    платформу/модель и починил поля — в третьей части отчёта приходит fix.
    """
    done = Signal(str, str)  # tag, "kind|отчёт|fix_json"

    def __init__(self, tag: str, provider: str, api_key: str,
                 model: str = "", base_url: str = ""):
        super().__init__()
        self.tag, self.provider = tag, provider
        self.api_key, self.model, self.base_url = api_key, model, base_url

    def run(self) -> None:
        if str(self.provider or "").strip().lower() == "llamacpp":
            try:
                from noah import llama_server
                from noah.brains.llamacpp import LlamaCppProvider
                base = (self.base_url or "").strip() or f"http://127.0.0.1:{llama_server.DEFAULT_SELFDEV_PORT}"
                p = LlamaCppProvider(base_url=base, model=self.model or "auto", role=self.tag or "main")
                models = p._get_available_models()
                b = llama_server.find_server_binary()
                if models:
                    self.done.emit(self.tag, f"ok|Локальный llama-server на {base} доступен. Модели: {', '.join(models[:4])}|{{}}")
                elif b is not None:
                    fl = llama_server.detect_flavor(b)
                    self.done.emit(self.tag, f"ok|Бинарник llama-server найден ({fl}: {b.name}). Сервер запустится автоматически при обращении роли «{self.tag}».|{{}}")
                else:
                    self.done.emit(self.tag, "warn|llama-server не скачан. Нажмите «Скачать PrismML» в разделе «Локальный мозг» или используйте Ollama.|{}")
            except Exception as exc:
                self.done.emit(self.tag, f"err|Ошибка проверки llama.cpp: {exc}|{{}}")
            return
        from noah.brains.openai_cloud import test_connection
        kind, msg, fix = test_connection(self.provider, self.api_key,
                                         self.model, self.base_url)
        try:
            fix_s = json.dumps(fix or {}, ensure_ascii=False)
        except Exception:
            fix_s = "{}"
        self.done.emit(self.tag, f"{kind}|{msg}|{fix_s}")


class _ModelPickWorker(QObject):
    """Фоновый подбор модели: спрашивает у API список моделей (GET /models)
    и подставляет бесплатную (flash / :free / llama). Кнопка «Подобрать»."""
    done = Signal(str, str)  # tag, "kind|модель|инфо"

    def __init__(self, tag: str, provider: str, api_key: str, base_url: str = ""):
        super().__init__()
        self.tag, self.provider = tag, provider
        self.api_key, self.base_url = api_key, base_url

    def run(self) -> None:
        if str(self.provider or "").strip().lower() == "llamacpp":
            try:
                from noah import modelstore
                inst = modelstore.installed_models()
                if inst:
                    m = inst[0].model_id
                    self.done.emit(self.tag, f"ok|{m}|установлена локальная GGUF-модель ({len(inst)} шт.)")
                    return
                rec = modelstore.recommend()
                m = rec[0][0].id if rec else "bonsai-2.5-27b-q2"
                self.done.emit(self.tag, f"ok|{m}|рекомендованная GGUF-модель (до 8 ГБ VRAM / RAM offload)")
            except Exception as exc:
                self.done.emit(self.tag, f"warn|bonsai-2.5-27b-q2|локальный подбор ({exc})")
            return
        from noah.brains.openai_cloud import (fetch_models, pick_free_model,
                                              PRESETS, FREE_MODEL_CHAINS)
        ids, err = fetch_models(self.provider, self.api_key, self.base_url)
        if ids:
            m = pick_free_model(ids, self.provider) or ""
            self.done.emit(self.tag, f"ok|{m}|в списке API — {len(ids)} моделей")
            return
        m = (FREE_MODEL_CHAINS.get(self.provider)
             or [PRESETS.get(self.provider, {}).get("default_model", "")])[0]
        self.done.emit(self.tag,
                       f"warn|{m}|список моделей получить не удалось ({err}); "
                       "подставил бесплатную из встроенного списка")


class BusBridge(QObject):
    got = Signal(object)


class Panel(QMainWindow):
    PAGE_HOME, PAGE_CHAT, PAGE_REMIND, PAGE_MEMORY, PAGE_ACTIONS, PAGE_SETTINGS, PAGE_LOG = range(7)
    # v0.9.0 «Личный Ной»: новые личные разделы
    PAGE_USERS, PAGE_CONTACTS, PAGE_SKILLS, PAGE_PROJECTS, PAGE_FILES = range(7, 12)
    # v0.33.13: «Разум» — память, идеи, модули саморазвития
    PAGE_MIND = 12
    # 7 специализированных разделов (Студия, Генератор, Архитектура, Безопасность, Авто+Офис, Поиск+Агенты, Разум PRO)
    PAGE_STUDIO, PAGE_APPGEN, PAGE_ARCHMAP, PAGE_SECURITY = range(13, 17)
    PAGE_AUTOMATION, PAGE_SEARCH_AGENTS, PAGE_MIND_PRO, PAGE_AVATAR = range(17, 21)
    PAGE_SUPPORT = 21
    PAGE_LABELS = [(0, "Командный центр"), (1, "Диалог"), (2, "Напоминания"),
                   (3, "Память"), (4, "Действия"), (5, "Настройки"), (6, "Журнал"),
                   (7, "Пользователи"), (8, "Контакты"), (9, "Навыки"),
                   (10, "Проекты"), (11, "Проводник"), (12, "Разум"),
                   (13, "Студия"), (14, "Приложения"), (15, "Архитектура"),
                   (16, "Безопасность"), (17, "Авто и Офис"),
                   (18, "Поиск и Агенты"), (19, "Разум PRO"),
                   (20, "Персонаж"), (21, "Поддержка")]

    # v0.9.4 «Говорящий Ной»: голос из аудио-потока → GUI (Qt сам переносит
    # сигнал в поток интерфейса — трогать виджеты из потока звука нельзя)
    voice_text = Signal(str)
    voice_partial = Signal(str)
    voice_error = Signal(str)
    # v0.9.14 «закон загрузок»: события загрузок из фоновых потоков
    # (start/progress/done/error) → полоска в панели + сообщения в чат
    dl_event = Signal(object)
    # v0.13.1 «Живой отклик»: результаты фоновых перечиток (аудио-устройства,
    # голоса Voicebox) приезжают в GUI-поток сигналами — запуск панели больше
    # НЕ ждёт ни PortAudio (с USB-микрофоном это 10–15 с), ни HTTP-проб сервера
    audio_devices_ready = Signal(object)      # (список вывода, список ввода)
    hw_status_ready = Signal(str)             # строка статуса железа/VRAM из фона
    engine_setup_ready = Signal(str)          # итог скачивания PrismML/llama-server из фона
    voice_mouth_busy = Signal(bool)           # рот говорит/замолчал → анимация аватара
    voice_avatar_emotion = Signal(str)        # эмоция VoiceDirector → мимика 3D-аватара
    avatar_install_done = Signal(object)      # (style, name, portrait_ok, model_ok, sprites_ok, last_err)
    autoprovision_done = Signal(object)       # итог фонового автоподбора/загрузки моделей
    raise_requested = Signal()                # IPC single-instance: поднять главное окно
    dictation_ready = Signal(object)          # итог голосовой диктовки
    dictation_error = Signal(str)             # ошибка диктовки

    def __init__(self, port: int):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — командный центр")
        self.cfg = cfgmod.load()
        frameless = bool(self.cfg.get("ui", {}).get("frameless", True))
        self._frameless = frameless
        if frameless:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
        # v0.9.0: масштаб интерфейса из настроек (90–130 %)
        self._ui_scale = 100
        self._was_maximized = bool(((self.cfg.get("ui") or {}).get("window") or {}).get("max"))
        try:
            self._ui_scale = max(80, min(140, int(self.cfg.get("ui", {}).get("scale", 100))))
        except Exception:
            self._ui_scale = 100
        self.setStyleSheet(make_qss(self._ui_scale))
        # v0.9.3: минимум окна зависит от масштаба — читаем масштаб ДО геометрии
        self._restore_geometry()
        # v0.9.4 «Говорящий Ной»: рот (озвучка напоминаний) — создаём сразу.
        # v0.12.0 «Один голос»: весь голос — Voicebox (Chatterbox, клонированные
        # голоса хозяина + Whisper для ушей). Никакого torch/pip в процессе.
        self.speaker = voicemod.Speaker(
            # v0.9.6 «Голос слышен»: если голос не прозвучал — честный тост
            # с причиной, а не тихое молчание (закон остаётся в силе);
            # v0.9.8: устройство вывода из Настроек (None = дефолт Windows)
            voice_name=str(self.cfg.get("voice", {}).get("tts_voice", "maya") or "maya"),
            on_fail=lambda reason: self.voice_error.emit(str(reason)),
            on_notice=lambda note: self.voice_error.emit(str(note)),
            output_device=self.cfg.get("ui", {}).get("audio_output_device"),
            # v0.30.0 «Голос и уши из интерфейса»: событие «рот заговорил»
            # → ядро глушит будилку (анти-эхо); «рот закончил» → ядро
            # открывает уши без имени на followup_s (как у Алисы).
            on_start=self._speaker_started,
            on_idle=self._speaker_idle,
            on_emotion=self._speaker_emotion)
        self._listener = None
        self._voice_setup_busy = False
        # v0.20.0: движок речи собирается сразу в фоне (рот для озвучки
        # ответов/напоминаний, уши для «Говорить»); докачка Blue TTS и
        # ушей GigaAM идёт в том же фоне — панель не ждёт ни секунды
        threading.Thread(target=lambda: ve.ENGINE.build(self.cfg),
                         daemon=True, name="noah-engine-build").start()
        self._dl_last = 0.0        # троттлинг прогресс-событий загрузок
        self.voice_text.connect(self._voice_final)
        self.voice_partial.connect(self._voice_partial_gui)
        self.voice_error.connect(self._voice_error_gui)
        self.dl_event.connect(self._dl_event_gui)
        # v0.13.1: фоновые перечитки применяются только в GUI-потоке
        self.audio_devices_ready.connect(self._apply_audio_devices)
        self.hw_status_ready.connect(self._apply_hw_status)
        self.engine_setup_ready.connect(self._on_engine_setup_ready)
        self.voice_mouth_busy.connect(self._on_mouth_busy)
        self.dictation_ready.connect(self._on_dictation_ready)
        self.dictation_error.connect(self._on_dictation_error)
        self.voice_avatar_emotion.connect(self._on_avatar_emotion_gui)
        self.avatar_install_done.connect(self._avatar_install_done_ui)
        self.autoprovision_done.connect(self._on_autoprovision_done)
        self.raise_requested.connect(self._raise_panel)
        self._ipc_raise = None
        try:
            self._ipc_raise = ipcmod.IpcRaiseServer(on_raise=self.raise_requested.emit)
            self._ipc_raise.start()
        except Exception:
            self._ipc_raise = None
        self._audio_enum_started = False        # перечисление — ровно один раз

        self.bridge = BusBridge()
        self.bridge.got.connect(self._on_bus)
        self.bus = BusClient(f"ws://127.0.0.1:{port}", origin="ui",
                             on_message=self.bridge.got.emit)
        self.bus.start()

        self.avatar: Avatar | None = None
        self.island = None
        self._dictation_mgr = None
        self._translator_popup = None
        self._quick_palette = None
        self._home_widgets_cache: dict = {}
        self._home_widgets_mode = "tasks"
        self._proactive_current_event: dict | None = None
        self._mood_snapshot: dict = {}
        self._really_quit = False
        self._t0 = time.time()
        self._sessions: dict[str, dict] = {}
        self._current_session = ""
        self._actions_cache: list[dict] = []
        self._reminders_cache: list[dict] = []
        self._log_tail: list[str] = []
        self._screen_changes_hour = 0
        # v0.8.0: стриминг ответа и плавающий баннер уведомлений
        self._bubbles: list[str] = []        # html-пузыри текущего диалога
        self._chat_records: list[dict] = []  # структурированные записи для перерисовки trace/cards
        self._expanded_traces: set[str] = set()
        self._stream_text: str | None = None # печатаемый сейчас ответ
        self._await_stream = False           # ждём ли стриминг после отправки
        self._voice_stream_active = False    # потоковая озвучка по предложениям
        self._voice_stream_pos = 0           # сколько символов уже отдано в рот
        self._voice_stream_spoken = False    # ушла ли в рот хотя бы одна фраза
        self._flush_pending = False          # throttle-флаг _flush_chat_now
        self._banner: QFrame | None = None
        self._i18n_bindings: list[tuple[object, str, str]] = []
        self._sec_leftover_paths: list[str] = []
        self._sec_leftover_items: list[dict] = []
        self._last_artifact_path = ""
        self._help_controller = None
        self._review_viewer = None
        self._archmap_svg_path = ""
        self._appgen_last_url = ""
        self._appgen_last_entry = ""
        self._appgen_last_dir = ""
        self._regen_answers: list[str] = []
        self._regen_variant_num = 1
        self._seen_chat_rids: list[str] = []
        self._mp_script_path = ""
        self._auto_office_url = ""
        # Фаза 5 «Профили»: кто сейчас за компьютером
        self._profile_v = str(self.cfg.get("profiles", {}).get("active") or "default")
        self._profiles_known = [str(k) for k in
                                (self.cfg.get("profiles", {}).get("known") or ["default"])]
        self._profile_asked = False
        # v0.9.0 «Личный Ной»: личные кэши, анкета, сайдбар
        self._prefs_cache: list[dict] = []
        self._contacts_cache: list[dict] = []
        self._skills_cache: list[dict] = []
        self._system_skills_cache: list[dict] = []
        self._projects_cache: list[dict] = []
        self._files_cache: list[dict] = []
        self._files_status: dict = {}
        self._wizard_shown = False
        # v0.30.1 «Бар загрузки»: стартовый подъём данных — полоса видна,
        # пока панель ждет первых ответов ядра (stats/sessions/actions/
        # reminders). Раньше полоса показывалась ТОЛЬКО при первой
        # загрузке голосовой модели — с готовыми файлами Ной стартовал
        # мгновенно и бар вообще не показывался (жалоба #4).
        self._boot_pending = 0
        self._boot_done = False
        self._pending_attachments: list[dict] = []
        self._sidebar_collapsed = False
        self._sidebar_user_choice = False    # пользователь сам выбрал режим
        # v0.9.1: запасной ресайз мышью (края/углы) и свет у курсора
        self._resize_edges = ""
        self._resize_geo = None
        self._resize_start = QPoint(0, 0)
        self._sessions_refresh = QTimer(self)
        self._sessions_refresh.setSingleShot(True)
        self._sessions_refresh.setInterval(900)
        self._sessions_refresh.timeout.connect(
            lambda: self.bus.send({"type": "memory.sessions"}))

        self._build_ui()
        self._build_tray()
        self._build_banner()

        # событийный сбор истории буфера обмена (без опроса — только сигналы Qt)
        # Debounce 120 мс снимает гонку Win32 OpenClipboard («qt.qpa.mime: Retrying to obtain clipboard.»)
        self._clip_last = ""
        self._clip_debounce = QTimer(self)
        self._clip_debounce.setSingleShot(True)
        self._clip_debounce.setInterval(120)
        self._clip_debounce.timeout.connect(self._flush_clip_event)
        self._clip = None
        try:
            self._clip = QApplication.clipboard()
            self._clip.dataChanged.connect(self._on_clip)
        except Exception:
            self._clip = None

        # живые показатели — только пока открыт Командный центр (экономно)
        self._home_timer = QTimer(self)
        self._home_timer.setInterval(4000)
        self._home_timer.timeout.connect(self._refresh_home)
        self._home_timer.start()
        # v0.30.2 «Датчики точнее»: cpu_percent(interval=None) считает
        # дельту с момента последнего вызова. При опросе раз в 4 с
        # окно слишком длинное — сглаживает пики, датчик показывает
        # меньше, чем в диспетчере задач. Отдельный таймер в 500 мс
        # keeps delta window short — значение обновляется чаще и точнее.
        self._cpu_last = 0.0
        self._sensor_disk_seq = 0
        self._sensor_timer = QTimer(self)
        self._sensor_timer.setInterval(1500)
        self._sensor_timer.timeout.connect(self._sensor_tick)
        self._sensor_timer.start()

        # v0.9.1: тихая синхронизация напоминаний раз в 30 секунд, пока открыт
        # их раздел — что бы ни случилось с шиной, раздел сам восстанавливается
        self._rem_sync_timer = QTimer(self)
        self._rem_sync_timer.setInterval(30000)
        self._rem_sync_timer.timeout.connect(self._reminders_soft_sync)
        self._rem_sync_timer.start()

        if self.cfg.get("ui", {}).get("show_avatar", True):
            self._show_avatar(True)
        if self.cfg.get("ui", {}).get("island_enabled", True):
            self._show_island(True)

        self._island_media_timer = QTimer(self)
        self._island_media_timer.setInterval(12000)
        self._island_media_timer.timeout.connect(self._island_media_tick)
        self._island_media_timer.start()

        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(
            self._focus_search)
        QShortcut(QKeySequence("Ctrl+1"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_HOME))
        QShortcut(QKeySequence("Ctrl+2"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_CHAT))
        QShortcut(QKeySequence("Ctrl+3"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_FILES))
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_SETTINGS))
        QShortcut(QKeySequence("Ctrl+Shift+M"), self).activated.connect(
            self._speak_clicked)
        QShortcut(QKeySequence("Ctrl+Shift+D"), self).activated.connect(
            lambda: self._dictate_clicked("active_window"))
        QShortcut(QKeySequence("Ctrl+Shift+T"), self).activated.connect(
            lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru")))
        QShortcut(QKeySequence("Ctrl+Shift+Space"), self).activated.connect(
            self._open_quick_palette)
        QShortcut(QKeySequence("Alt+Space"), self).activated.connect(
            self._open_quick_palette)
        QShortcut(QKeySequence("Ctrl+/"), self).activated.connect(
            self._open_shortcut_cheatsheet)
        QShortcut(QKeySequence("Ctrl+Shift+/"), self).activated.connect(
            self._toggle_help_mode)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self).activated.connect(
            lambda: self._open_review_viewer())
        # v0.30.1: стартовый бар загрузки — показываем, пока поднимаются
        # данные ядра. Четыре этапа: stats → sessions → actions → reminders.
        # Решётка таймера: если ядро не ответило за 15 с — закрываем бар
        # честно (с ошибкой), чтобы не висеть вечно на «загрузке».
        self._boot_pending = 4
        self._dl_emit("start", title="Ной запускается", p=0.0,
                      note="Подключаюсь к ядру и поднимаю данные…")
        self._boot_timer = QTimer(self)
        self._boot_timer.setSingleShot(True)
        self._boot_timer.setInterval(15000)
        self._boot_timer.timeout.connect(self._boot_force_done)
        self._boot_timer.start()
        QTimer.singleShot(400, lambda: self.bus.send({"type": "stats.get"}))
        QTimer.singleShot(700, lambda: self.bus.send({"type": "memory.sessions"}))
        QTimer.singleShot(900, lambda: self.bus.send({"type": "actions.list"}))
        QTimer.singleShot(1100, lambda: self.bus.send({"type": "reminders.list"}))
        QTimer.singleShot(1200, lambda: self.bus.send({"type": "persona.list"}))
        QTimer.singleShot(1350, lambda: self.bus.send({"type": "home.action", "action": "snapshot"}))
        QTimer.singleShot(1500, lambda: self.bus.send({"type": "companion_life.action", "action": "status"}))
        # v0.17.0: начальное состояние кнопки «Уши» — из config (ядро пришлёт
        # точное состояние voice.wake_state, если шина уже живая)
        self._set_ears_state(bool(self.cfg.get("voice", {}).get("wake_enabled", True)))
        try:
            self._apply_ui_language(i18nmod.get_language(self.cfg))
        except Exception:
            pass

    # ================================================== рамка: ресайз и путь
    def nativeEvent(self, eventType, message):  # noqa: N802
        """Windows: края окна тянутся мышью, шапка — за пустое место (HT-коды)."""
        if self._frameless and str(eventType) == "windows_generic_MSG":
            try:
                import ctypes  # noqa: F401  ФИКС: c_short звался без ctypes
                import ctypes.wintypes as wt
                msg = wt.MSG.from_address(int(message))
                if msg.message == 0x0084:  # WM_NCHITTEST
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    pos = self.mapFromGlobal(QPoint(x, y))
                    code = _ht_code(pos, self.width(), self.height(), self.isMaximized())
                    if code:
                        return True, code
                    if pos.y() <= self.titlebar.height():
                        child = self.titlebar.childAt(self.titlebar.mapFrom(self, pos))
                        if child is None:
                            return True, 2  # HTCAPTION — тянуть окно
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    # ---------- v0.9.1: запасной ресайз мышью за края и углы ----------
    # Хозяин: «изменить его, потянув мышью за уголки или края интерфейса».
    # На Windows края тянет HT-путь выше. Этот фильтр — страховка: если
    # событие пришло как ОБЫЧНЫЙ щелчок (HT-путь не сработал), тянем сами.
    # Конфликта нет по построению: при работающем HT-пути до Qt они не доходят.
    _EDGE_CURSORS = {
        "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
        "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
        "lt": Qt.SizeFDiagCursor, "rb": Qt.SizeFDiagCursor,
        "tr": Qt.SizeBDiagCursor, "lb": Qt.SizeBDiagCursor,
    }

    def _install_resize_fallback(self, obj) -> None:
        obj.setMouseTracking(True)
        obj.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if obj in (getattr(self, "chat_view", None), getattr(self, "input", None), getattr(self, "_chat_panel", None)):
            et = ev.type()
            if et in (QEvent.DragEnter, QEvent.DragMove):
                md = ev.mimeData() if hasattr(ev, "mimeData") else None
                if md is not None and md.hasUrls():
                    ev.acceptProposedAction()
                    return True
            elif et == QEvent.Drop:
                md = ev.mimeData() if hasattr(ev, "mimeData") else None
                if md is not None and md.hasUrls():
                    paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]
                    if paths:
                        self._add_attachments(paths)
                    ev.acceptProposedAction()
                    return True
            elif et == QEvent.KeyPress and obj is getattr(self, "input", None):
                if (ev.modifiers() & Qt.ControlModifier) and ev.key() == Qt.Key_V:
                    try:
                        cb = QApplication.clipboard()
                        md = cb.mimeData() if cb is not None else None
                        if md is not None and md.hasImage() and not md.hasText():
                            img = cb.image()
                            if not img.isNull():
                                from noah.paths import app_data_dir
                                att_dir = app_data_dir() / "attachments"
                                att_dir.mkdir(parents=True, exist_ok=True)
                                fpath = att_dir / f"paste_{int(time.time() * 1000)}.png"
                                if img.save(str(fpath), "PNG"):
                                    self._add_attachments([str(fpath)])
                                    return True
                        if md is not None and md.hasUrls() and not md.hasText():
                            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]
                            if paths:
                                self._add_attachments(paths)
                                return True
                    except Exception:
                        pass
        if (self._frameless and not self.isMaximized()
                and obj in (self.centralWidget(), getattr(self, "titlebar", None))):
            t = ev.type()
            if t == QEvent.MouseMove:
                if self._resize_edges:
                    self._apply_resize(ev.globalPosition().toPoint())
                    return True
                e = _edge_flags(ev.position().toPoint(), obj.width(), obj.height())
                obj.setCursor(self._EDGE_CURSORS.get(e, Qt.ArrowCursor))
                return False
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                e = _edge_flags(ev.position().toPoint(), obj.width(), obj.height())
                if e:
                    self._resize_edges = e
                    self._resize_geo = self.geometry()
                    self._resize_start = ev.globalPosition().toPoint()
                    return True
            if t == QEvent.MouseButtonRelease and self._resize_edges:
                self._resize_edges = ""
                self._resize_geo = None
                obj.setCursor(Qt.ArrowCursor)
                return True
            if t == QEvent.Leave and not self._resize_edges:
                obj.setCursor(Qt.ArrowCursor)
                return False
        return super().eventFilter(obj, ev)

    def _apply_resize(self, gpos: QPoint) -> None:
        """Тянем край/угол: пересчитываем геометрию окна."""
        e = self._resize_edges
        g = QRect(self._resize_geo)
        dx = gpos.x() - self._resize_start.x()
        dy = gpos.y() - self._resize_start.y()
        minw, minh = self.minimumWidth(), self.minimumHeight()
        if "r" in e:
            g.setRight(max(g.left() + minw, g.right() + dx))
        if "b" in e:
            g.setBottom(max(g.top() + minh, g.bottom() + dy))
        if "l" in e:
            new_left = g.left() + dx
            if g.right() - new_left + 1 < minw:
                new_left = g.right() - minw + 1
            g.setLeft(new_left)
        if "t" in e:
            new_top = g.top() + dy
            if g.bottom() - new_top + 1 < minh:
                new_top = g.bottom() - minh + 1
            g.setTop(new_top)
        self.setGeometry(g)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _on_title_close(self) -> None:
        self.close()

    def _restore_geometry(self) -> None:
        geo = self.cfg.get("ui", {}).get("window") or {}
        try:
            w, h = int(geo.get("w", 1240)), int(geo.get("h", 800))
        except Exception:
            w, h = 1240, 800
        # v0.8.0 «масштабирование»: окно никогда не больше экрана — раньше при
        # маленьком мониторе терялась часть интерфейса
        try:
            scr = self.screen().availableGeometry()
            w = min(w, int(scr.width() * 0.96))
            h = min(h, int(scr.height() * 0.94))
        except Exception:
            pass
        self.resize(w, h)
        if geo.get("max"):
            self.setWindowState(Qt.WindowMaximized)
        # v0.9.3: минимальный размер растёт вместе с масштабом интерфейса —
        # при 125% контента физически больше, и жёсткий минимум 860px
        # снова приводил к обрезанию разделов
        sc = max(0.8, float(getattr(self, "_ui_scale", 100)) / 100.0)
        self.setMinimumSize(int(860 * sc), int(560 * sc))

    def _remember_geometry(self) -> None:
        """Запомнить размер окна при закрытии.

        ФИКС v0.9.18 (повторное «знакомство» при перезапуске): раньше здесь
        сохранялась УСТАРЕВШАЯ копия self.cfg из момента старта панели — и
        она затирала всё, что ядро записало на диск за это время (в т.ч.
        флаг wizard_done анкеты). Теперь берём СВЕЖИЙ конфиг с диска,
        дописываем только геометрию окна и сохраняем.
        """
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["window"] = {
                "w": self.width(), "h": self.height(), "max": self.isMaximized()}
            cfgmod.save(fresh)
        except Exception:
            pass

    def _focus_search(self) -> None:
        self.titlebar.search.setFocus()
        self.titlebar.search.selectAll()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # v0.9.2: НИ ОДИН раздел больше не прячется при изменении размера
        # (просьба хозяина: «проверь все разделы, чтобы так не делали»).
        # v0.9.3: перестроение по свободному месту для ВСЕХ сеток Главной —
        # карточки статистики, «память+система» и нижняя сетка плавно
        # меняют раскладку вместо того, чтобы обрезаться.
        if getattr(self, "_home_outer_box", None) is not None:
            self._reflow_home_outer()
        if getattr(self, "_stat_grid", None) is not None:
            self._reflow_home_grids()
        if getattr(self, "_avp_grid", None) is not None:
            self._relayout_avatar_page()
            self._relayout_avatar_gallery()
        if getattr(self, "_mem_stat_grid", None) is not None:
            self._reflow_memory_grids()
        if getattr(self, "chat_split", None) is not None:
            self._relayout_chat_split()
        if getattr(self, "_banner", None) is not None and self._banner.isVisible():
            self._banner.move(self._banner_x(self._banner.width()), self._banner_y())

    def _reflow_home_outer(self) -> None:
        box = getattr(self, "_home_outer_box", None)
        right = getattr(self, "_home_right", None)
        left = getattr(self, "_home_left", None)
        if box is None or right is None:
            return
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) is not None else 0
        avail = max(0, self.width() - side - 36)
        stacked = avail < 600
        want_dir = QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight
        if box.direction() != want_dir:
            box.setDirection(want_dir)
            if stacked:
                right.setMinimumWidth(0)
                right.setMaximumWidth(16777215)
                right.setMinimumHeight(136)
                right.setMaximumHeight(215)
                if left is not None:
                    left.setMinimumWidth(0)
                    left.setMinimumHeight(260)
            else:
                right.setMinimumWidth(274)
                right.setMaximumWidth(356)
                right.setMinimumHeight(0)
                right.setMaximumHeight(16777215)
                if left is not None:
                    left.setMinimumWidth(280)
                    left.setMinimumHeight(0)

    def _home_est_viewport(self) -> int:
        """Сколько ширины реально доступно центральной колонке Главной."""
        side = self._sidebar_widget.width() \
            if getattr(self, "_sidebar_widget", None) is not None else 0
        box = getattr(self, "_home_outer_box", None)
        stacked = (box is not None and box.direction() == QBoxLayout.TopToBottom)
        right = 0 if stacked else (
            self._home_right.width() if getattr(self, "_home_right", None) is not None else 0
        )
        return max(0, self.width() - side - right - 64)

    def _grid_set_cols(self, grid: QGridLayout, widgets: list, cols: int,
                       stretch_rows: bool = True) -> None:
        """Переложить карточки в сетке на cols колонок (без скрытий)."""
        if grid.property("cols") == cols:
            return
        grid.setProperty("cols", cols)
        while grid.count():
            grid.takeAt(0)
        for i, w in enumerate(widgets):
            grid.addWidget(w, i // cols, i % cols)
        nrows = (len(widgets) + cols - 1) // cols
        for r in range(nrows):
            grid.setRowStretch(r, 1 if stretch_rows else 0)
        for c in range(max(4, cols)):
            grid.setColumnStretch(c, 1 if c < cols else 0)

    def _reflow_home_grids(self) -> None:
        """Главная подстраивает раскладку под свободное место окна:
        • 4 карточки статистики — в ряд на широком, 2×2 на узком, столбик на очень узком;
        • «Память + Система» — рядом или стопкой;
        • нижняя сетка (диалоги/напоминания/действия/карта) — 2×2 или стопкой.
        Пороги считаются по ФАКТИЧЕСКИМ минимумам карточек, поэтому работают
        при любом масштабе интерфейса (90–125%). Гистерезис ±16 px, чтобы
        раскладка не дёргалась на границе."""
        est = self._home_est_viewport()

        def minw(wdg) -> int:
            return wdg.minimumSizeHint().width()

        # --- карточки статистики (атрибут _stat_wide ждут смоук-тесты: True = 4-в-ряд)
        cards = self._stat_cards
        need4 = sum(minw(c) for c in cards) + 3 * 12 + 8
        half = (max(minw(cards[0]) + minw(cards[2]),
                    minw(cards[1]) + minw(cards[3])) + 12 + 8)
        if self._stat_wide is None:
            wide = est >= need4
        else:
            wide = self._stat_wide
            if wide and est < need4 - 16:
                wide = False
            elif not wide and est >= need4 + 16:
                wide = True
        if wide != self._stat_wide:
            self._stat_wide = wide
        cols = 4 if wide else (2 if est >= half else 1)
        self._grid_set_cols(self._stat_grid, cards, cols, stretch_rows=False)
        # --- память + система
        row2_need = sum(minw(c) for c in self._row2_cards) + 12 + 8
        self._grid_set_cols(self._row2_grid, self._row2_cards,
                            2 if est >= row2_need else 1)
        # --- живые виджеты Командного центра (Медиа / Задачи / Погода)
        hw_cards = getattr(self, "_home_widgets_cards", [])
        if hw_cards and hasattr(self, "_home_widgets_grid"):
            hw_need3 = sum(minw(c) for c in hw_cards) + 2 * 12 + 8
            self._grid_set_cols(self._home_widgets_grid, hw_cards,
                                3 if est >= hw_need3 else 1, stretch_rows=False)
        # --- нижняя сетка (col0 = диалоги+действия, col1 = напоминания+карта)
        g2 = self._grid2_cards
        g2_need = (max(minw(g2[0]) + minw(g2[2]),
                       minw(g2[1]) + minw(g2[3])) + 12 + 8)
        self._grid_set_cols(self._grid2, g2, 2 if est >= g2_need else 1)

    def _reflow_stat_cards(self) -> None:
        """Совместимость: старое имя метода перестроения карточек."""
        self._reflow_home_grids()

    # ================================================== каркас
    def _build_ui(self) -> None:
        central = Backdrop()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.titlebar = TitleBar(self)
        v.addWidget(self.titlebar)
        # v0.9.14 «закон загрузок»: полоска видна на ЛЮБОЙ странице —
        # хозяин всегда видит, что Ной качает и сколько осталось
        v.addWidget(self._build_dl_strip())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())
        right_shell = QWidget()
        rv_shell = QVBoxLayout(right_shell)
        rv_shell.setContentsMargins(0, 0, 0, 0)
        rv_shell.setSpacing(0)
        rv_shell.addWidget(self._build_stack(), 1)
        rv_shell.addWidget(self._build_command_dock())
        body.addWidget(right_shell, 1)
        v.addLayout(body, 1)
        if self._frameless:
            grip = QSizeGrip(central)
            grip.setFixedSize(14, 14)
            v.addWidget(grip, 0, Qt.AlignBottom | Qt.AlignRight)
            # v0.9.1: запасной ресайз мышью — фильтр на фоне и шапке
            self._install_resize_fallback(central)
            self._install_resize_fallback(self.titlebar)
        # v0.9.1: «свет рядом с курсором» (наш вариант, отключается в настройках).
        # Курсор опрашиваем таймером — события мыши над дочерними виджетами
        # не доходят до фона, а опрос 25 раз в секунду дешевле фильтра на всё приложение.
        self.glow = None
        self._glow_timer2 = None
        if bool(self.cfg.get("ui", {}).get("cursor_glow", True)):
            self.glow = CursorGlow(central)
            self.glow.hide()
            self._glow_timer2 = QTimer(self)
            self._glow_timer2.setInterval(100)  # v0.30.2: 40мс→100мс — 25→10 кадр/с, меньше нагрузка на ЦП
            self._glow_timer2.timeout.connect(self._glow_follow_cursor)
            self._glow_timer2.start()
        self.setCentralWidget(central)
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                ui_tooltips.apply_panel_tooltips(self)
            except Exception:
                pass

    def _glow_follow_cursor(self) -> None:
        g = self.glow
        if g is None or not self.isVisible() or not self.isActiveWindow():
            return
        gp = QCursor.pos()
        lp = self.mapFromGlobal(gp)
        if not self.rect().contains(lp):
            return
        g.retarget(gp)

    def _reminders_soft_sync(self) -> None:
        """v0.9.1: пока открыт раздел «Напоминания» — тихо сверяем список."""
        if (getattr(self, "stack", None) is not None
                and self.stack.currentIndex() == self.PAGE_REMIND):
            self.bus.send({"type": "reminders.list"})
            self.bus.send({"type": "notifications.list"})

    # ---------------------------------------------------------------- сайдбар (Navigation Rail)
    def _build_sidebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("sidebar")
        self._sidebar_widget = bar
        self._sidebar_width_full = 252
        self._sidebar_width_mini = 68
        bar.setFixedWidth(self._sidebar_width_full)
        v = QVBoxLayout(bar)
        v.setContentsMargins(12, 14, 12, 12)
        v.setSpacing(6)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(sphere_pixmap(34))
        self._side_logo = logo
        head.addWidget(logo)
        cols = QVBoxLayout()
        cols.setSpacing(0)
        t = QLabel(APP_NAME.upper())
        t.setObjectName("brand")
        self._side_brand = t
        sub = QLabel(f"v{__version__}")
        sub.setObjectName("brandSub")
        self._side_sub = sub
        cols.addWidget(t)
        cols.addWidget(sub)
        head.addLayout(cols)
        v.addLayout(head)
        v.addSpacing(4)

        self.nav_buttons: list[QPushButton] = []
        nav_scroll = QScrollArea()
        self._nav_scroll = nav_scroll
        nav_scroll.setObjectName("navScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        nav_scroll.setMinimumHeight(96)
        nav_content = QWidget()
        nv = QVBoxLayout(nav_content)
        nv.setContentsMargins(0, 0, 0, 0)
        nv.setSpacing(4)
        # Полный каталог 22 подстраниц (контракт для поиска и тестов)
        _ALL_GROUPS_SPEC = (
            ("НОЙ", ((0, "home", "Командный центр"), (1, "chat", "Диалог"))),
            ("ЛИЧНОЕ", ((7, "users", "Пользователи"), (20, "sparkle", "Персонаж"),
                        (3, "memory", "Память"), (8, "contact", "Контакты"))),
            ("ИНСТРУМЕНТЫ", ((2, "clock", "Напоминания"), (9, "puzzle", "Навыки"),
                             (10, "folder", "Проекты"), (11, "folder", "Проводник"),
                             (4, "zap", "Действия"))),
            ("СТУДИЯ И PRO", ((13, "image", "Студия"), (14, "code", "Приложения"),
                              (15, "globe", "Архитектура"), (16, "shield", "Безопасность"),
                              (17, "play", "Авто и Офис"), (18, "search", "Поиск и Агенты"),
                              (19, "sparkle", "Разум PRO"))),
            ("СИСТЕМА", ((6, "journal", "Журнал"), (5, "settings", "Настройки"),
                          (12, "brain", "Разум"), (21, "lifebuoy", "Поддержка"))),
        )
        # Понятные 8 хабов в боковом рельсе + подвкладки сверху справа
        self._hub_subpages: dict[int, list[tuple[int, str, str]]] = {
            0: [(0, "home", "Командный центр")],
            1: [(1, "chat", "Диалог")],
            2: [(2, "clock", "Напоминания"), (3, "memory", "Память"),
                (8, "contact", "Контакты"), (7, "users", "Пользователи")],
            20: [(20, "sparkle", "Персонаж"), (13, "image", "Студия"),
                 (14, "code", "Приложения")],
            9: [(9, "puzzle", "Навыки"), (4, "zap", "Действия"),
                (17, "play", "Авто и Офис"), (18, "search", "Поиск и Агенты"),
                (10, "folder", "Проекты"), (11, "folder", "Проводник")],
            12: [(12, "brain", "Разум"), (19, "sparkle", "Разум PRO"),
                 (16, "shield", "Безопасность"), (15, "globe", "Архитектура")],
            5: [(5, "settings", "Настройки")],
            6: [(6, "journal", "Журнал"), (21, "lifebuoy", "Поддержка")],
        }
        self._page_to_hub: dict[int, int] = {}
        for _hid, _subs in self._hub_subpages.items():
            for _pid, _pic, _plbl in _subs:
                self._page_to_hub[_pid] = _hid

        groups = (
            ("НОЙ", ((0, "home", "Командный центр"), (1, "chat", "Диалог"),
                     (2, "clock", "Память и Дела"))),
            ("ТВОРЧЕСТВО И ИНСТРУМЕНТЫ", ((20, "sparkle", "Персонаж и Студия"),
                                         (9, "puzzle", "Инструменты"),
                                         (12, "brain", "Разум и Щит"))),
            ("СИСТЕМА", ((5, "settings", "Настройки"), (6, "journal", "Система"))),
        )
        self._all_groups_spec = _ALL_GROUPS_SPEC
        self._nav_group_labels: list[QLabel] = []
        for group, items in groups:
            cap = QLabel(group)
            cap.setObjectName("navGroup")
            nv.addWidget(cap)
            self._nav_group_labels.append(cap)
            for idx, icon, name in items:
                b = QPushButton(name)
                b.setObjectName("nav")
                b.setCheckable(True)
                b.setChecked(idx == 0)
                b.setProperty("page", idx)
                b.setProperty("icon", icon)
                b.setProperty("label", name)
                b.setProperty("hub_label", name)
                b.setCursor(Qt.PointingHandCursor)
                b.setToolTip(name)
                _ic = _qicon(icon)
                if _ic is not None:
                    b.setIcon(_ic)
                    b.setIconSize(QSize(20, 20))
                b.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
                nv.addWidget(b)
                self.nav_buttons.append(b)
        nv.addStretch(1)
        nav_scroll.setWidget(nav_content)
        v.addWidget(nav_scroll, 1)

        # Компактный переключатель профиля и кнопка сворачивания внизу левого рельса
        self.profile_btn = QPushButton(f"Профиль: {self._profile_v}")
        self.profile_btn.setObjectName("ghost")
        _prof_ic = _qicon("users")
        if _prof_ic is not None:
            self.profile_btn.setIcon(_prof_ic)
            self.profile_btn.setIconSize(QSize(16, 16))
        self.profile_btn.setCursor(Qt.PointingHandCursor)
        self.profile_btn.setToolTip("Кто сейчас за компьютером. У каждого профиля свои "
                                    "диалоги, память и напоминания. Переключение также "
                                    "работает фразой «я Имя» в диалоге.\n"
                                    "Создавать/редактировать/удалять — раздел «Пользователи».")
        self.profile_btn.clicked.connect(self._profile_menu)
        v.addWidget(self.profile_btn)

        collapse = QPushButton("◂")
        collapse.setObjectName("miniGhost")
        collapse.setCursor(Qt.PointingHandCursor)
        collapse.setFixedHeight(28)
        collapse.setToolTip("Свернуть меню (узкий режим) — кнопки останутся иконками")
        collapse.clicked.connect(self._toggle_sidebar)
        self._side_collapse_btn = collapse
        v.addWidget(collapse)

        # «огонёк» — мягкая пульсация (1 раз в 1,2 с, почти не тратит CPU)
        self._glow_timer = QTimer(self)
        self._glow_timer.setInterval(1200)
        self._glow_timer.timeout.connect(self._pulse_glow)
        self._glow_on = False
        self._glow_timer.start()
        return bar

    def _build_command_dock(self) -> QWidget:
        """Нижний стеклянный Command Dock: живая телеметрия ядра + быстрые голосовые/экранные команды."""
        dock = QFrame()
        dock.setObjectName("commandDock")
        self._command_dock = dock
        lay = FlowLayout(dock, margin=8, spacing=8)

        # Левый телеметрический блок (живая связь / зрение / мозг)
        status_wrap = QWidget()
        sh = QHBoxLayout(status_wrap)
        sh.setContentsMargins(6, 2, 6, 2)
        sh.setSpacing(6)
        self.glow_dot = QLabel("●")
        self.glow_dot.setObjectName("glowDot")
        self.glow_dot.setFixedWidth(12)
        sh.addWidget(self.glow_dot)
        self.status_label = QLabel("Подключение…")
        self.status_label.setObjectName("dockPill")
        sh.addWidget(self.status_label)
        self.vision_label = QLabel("зрение: …")
        self.vision_label.setObjectName("dockPill")
        sh.addWidget(self.vision_label)
        self.brain_label = QLabel("мозг: …")
        self.brain_label.setObjectName("dockPill")
        sh.addWidget(self.brain_label)
        self._side_small_labels = [self.status_label, self.vision_label, self.brain_label]
        lay.addWidget(status_wrap)

        # Быстрые команды дока (всегда на виду внизу, даже если левое меню свёрнуто)
        speak = QPushButton("Говорить")
        speak.setObjectName("dockBtn")
        _ic_mic = _qicon("mic")
        if _ic_mic is not None:
            speak.setIcon(_ic_mic)
            speak.setIconSize(QSize(15, 15))
        speak.setCursor(Qt.PointingHandCursor)
        speak.setToolTip("Нажмите и скажите фразу — она уйдёт в диалог. "
                         "«Закрой это напоминание» тоже работает. "
                         "Включается галочкой «Голосовой ввод» в Настройках.")
        speak.clicked.connect(self._speak_clicked)
        self._side_speak = speak
        lay.addWidget(speak)

        ears = QPushButton("Уши: вкл")
        ears.setObjectName("dockBtn")
        _ic_vol = _qicon("volume")
        if _ic_vol is not None:
            ears.setIcon(_ic_vol)
            ears.setIconSize(QSize(15, 15))
        ears.setCursor(Qt.PointingHandCursor)
        ears.setToolTip("Будилка «Ной»: Ной постоянно слушает микрофон и реагирует "
                        "на своё имя.\nСказали «Ной» — уши открыты, дальше говорите "
                        "команду; пауза до 5 секунд — он подождёт.\nКоманда появит"
                        "ся в диалоге, ответ прозвучит голосом. Всё локально.")
        ears.clicked.connect(self._ears_clicked)
        self._side_ears = ears
        lay.addWidget(ears)

        dictate = QPushButton("Диктовка")
        dictate.setObjectName("dockBtn")
        _ic_dic = _qicon("journal")
        if _ic_dic is not None:
            dictate.setIcon(_ic_dic)
            dictate.setIconSize(QSize(15, 15))
        dictate.setCursor(Qt.PointingHandCursor)
        dictate.setToolTip("Голосовой ввод (Ctrl+Shift+D): нажал → продиктовал → нажал снова, и текст вставится в активное окно.")
        dictate.clicked.connect(lambda: self._dictate_clicked("active_window"))
        self._side_dictate = dictate
        self._reg_i18n(dictate, "dock.dictate", "text")
        lay.addWidget(dictate)

        tr_scr = QPushButton("Перевод")
        tr_scr.setObjectName("dockBtn")
        _ic_tr = _qicon("globe")
        if _ic_tr is not None:
            tr_scr.setIcon(_ic_tr)
            tr_scr.setIconSize(QSize(15, 15))
        tr_scr.setCursor(Qt.PointingHandCursor)
        tr_scr.setToolTip("Снять экран, распознать текст (OCR) и перевести на язык интерфейса (Ctrl+Shift+T).")
        tr_scr.clicked.connect(lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru")))
        self._side_translate = tr_scr
        self._reg_i18n(tr_scr, "dock.translate", "text")
        lay.addWidget(tr_scr)

        pal_btn = QPushButton("Палитра")
        pal_btn.setObjectName("dockBtn")
        _ic_pal = _qicon("zap")
        if _ic_pal is not None:
            pal_btn.setIcon(_ic_pal)
            pal_btn.setIconSize(QSize(15, 15))
        pal_btn.setCursor(Qt.PointingHandCursor)
        pal_btn.setToolTip("Быстрая палитра команд Ноя (Ctrl+Shift+Space / Alt+Space).")
        pal_btn.clicked.connect(self._open_quick_palette)
        self._side_palette = pal_btn
        self._reg_i18n(pal_btn, "dock.palette", "text")
        lay.addWidget(pal_btn)
        return dock

    def _pulse_glow(self) -> None:
        """Огонёк: точка и рамка логотипа мягко «дышат»."""
        self._glow_on = not self._glow_on
        if getattr(self, "glow_dot", None) is not None:
            self.glow_dot.setStyleSheet(
                f"color:{ACCENT_LIGHT if self._glow_on else '#34d399'}; font-size:12px;")
        if getattr(self, "_side_logo", None) is not None:
            eff = self._side_logo.graphicsEffect()
            if eff is None:
                from PySide6.QtWidgets import QGraphicsDropShadowEffect
                eff = QGraphicsDropShadowEffect(self)
                eff.setBlurRadius(18)
                eff.setColor(QColor(ACCENT))
                self._side_logo.setGraphicsEffect(eff)
            try:
                eff.setBlurRadius(18 if self._glow_on else 6)
            except Exception:
                pass

    def _toggle_sidebar(self) -> None:
        self._sidebar_user_choice = True
        self._set_sidebar_collapsed(not self._sidebar_collapsed)

    def _set_sidebar_collapsed(self, collapsed: bool) -> None:
        self._sidebar_collapsed = collapsed
        bar = getattr(self, "_sidebar_widget", None)
        if bar is None:
            return
        bar.setFixedWidth(self._sidebar_width_mini if collapsed
                          else self._sidebar_width_full)
        for b in self.nav_buttons:
            label = str(b.property("label") or "")
            b.setText("" if collapsed else label)
            b.setToolTip(label if collapsed else "")
        nav_scroll = getattr(self, "_nav_scroll", None)
        if nav_scroll is not None:
            nav_scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarAlwaysOff if collapsed else Qt.ScrollBarAsNeeded)
        for lab in self._nav_group_labels:
            lab.setVisible(not collapsed)
        self._side_brand.setVisible(not collapsed)
        self._side_sub.setVisible(not collapsed)
        _lang_cur = getattr(self, "_ui_lang", "ru")
        _prof_tip = i18nmod.tr("btn.profile_prefix", _lang_cur, profile=self._profile_v)
        _uic = _qicon("users")
        if collapsed:
            self.profile_btn.setIcon(_uic if _uic is not None else QIcon())
            self.profile_btn.setText("" if _uic is not None else "👤")
            self.profile_btn.setToolTip(_prof_tip)
        else:
            self.profile_btn.setIcon(_uic if _uic is not None else QIcon())
            self.profile_btn.setIconSize(QSize(16, 16))
            self.profile_btn.setText(_prof_tip)
        self._side_collapse_btn.setText("▸" if collapsed else "◂")
        self._side_collapse_btn.setToolTip(
            i18nmod.tr("side.expand" if collapsed else "side.collapse", _lang_cur))
        if getattr(self, "_banner", None) is not None and self._banner.isVisible():
            self._banner.move(self._banner_x(self._banner.width()), self._banner_y())

    # ==================================================== ГОЛОС (Фаза 6, v0.9.4)
    def _speak_clicked(self) -> None:
        """Кнопка «Говорить» — режим рации: нажал → сказал → само отправилось.

        Если голосовой ввод был выключен — автоматически включаем его в 1 клик,
        сохраняем настройку и сразу готовим локальные уши (GigaAM-v3 / faster-whisper).
        """
        if self._listener is not None and self._listener.listening:
            self._listener.stop()
            self._speak_state(False)
            return
        if self._voice_setup_busy:
            self._toast(APP_NAME, "Секунду — ещё готовлю голос…", 2500)
            return
        if not bool(self.cfg.get("ui", {}).get("voice_input", False)):
            try:
                self.cfg.setdefault("ui", {})["voice_input"] = True
                if hasattr(self, "cb_voice_in"):
                    self.cb_voice_in.blockSignals(True)
                    self.cb_voice_in.setChecked(True)
                    self.cb_voice_in.blockSignals(False)
                fresh = cfgmod.load()
                fresh.setdefault("ui", {})["voice_input"] = True
                cfgmod.save(fresh)
                self._toast(
                    APP_NAME,
                    i18nmod.tr("voice.enabled_auto", getattr(self, "_ui_lang", "ru")),
                    5000,
                )
            except Exception:
                pass
        self._voice_setup_busy = True
        self._side_speak.setText("…")
        threading.Thread(target=self._voice_setup, daemon=True,
                         name="noah-voice-setup").start()

    def _ears_clicked(self) -> None:
        """v0.17.0: кнопка «Уши» — включить/выключить будилку «Ной"."""
        enabled = not bool(self.cfg.get("voice", {}).get("wake_enabled", True))
        self.cfg.setdefault("voice", {})["wake_enabled"] = enabled
        self._set_ears_state(enabled)
        self.bus.send({"type": "voice.wake_toggle", "enabled": enabled})
        self._toast(APP_NAME,
                    "Уши включены: скажите «Ной» — и я слушаю."
                    if enabled else "Уши выключены — слушаю только по кнопке «Говорить».",
                    4000)

    def _set_ears_state(self, enabled: bool) -> None:
        btn = getattr(self, "_side_ears", None)
        if btn is not None:
            lang = getattr(self, "_ui_lang", "ru")
            txt = i18nmod.tr("btn.ears_on" if enabled else "btn.ears_off", lang)
            btn.setText(txt.replace("👂", "").strip())

    def _ensure_dictation_mgr(self):
        if getattr(self, "_dictation_mgr", None) is None:
            from noah.dictation import DictationManager
            self._dictation_mgr = DictationManager(
                on_result=lambda res: self.dictation_ready.emit(res),
                on_error=lambda err: self.dictation_error.emit(str(err)),
                input_device=self.cfg.get("ui", {}).get("audio_input_device"),
            )
        return self._dictation_mgr

    def _dictate_clicked(self, target: str = "active_window") -> None:
        """Переключить голосовой ввод текста (диктовка в активное окно или чат)."""
        mgr = self._ensure_dictation_mgr()
        if mgr.active:
            res = mgr.stop()
            if hasattr(self, "_side_dictate"):
                _ic_d = _qicon("journal")
                if _ic_d is not None:
                    self._side_dictate.setIcon(_ic_d)
                self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
            if hasattr(self, "dictate_chat_btn"):
                _ic_m = _qicon("mic")
                self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
                self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
            if self.island is not None:
                try:
                    self.island.model.set_core_state("idle")
                    self.island.refresh_display()
                except Exception:
                    pass
            self._toast(APP_NAME, str(res.get("message") or "Распознаю диктовку…"), 3000)
            return

        def _prep_and_start() -> None:
            try:
                ve.ENGINE.build(self.cfg)
                st = mgr.start(target=target, input_device=self.cfg.get("ui", {}).get("audio_input_device"))
                if not st.get("ok"):
                    self.dictation_error.emit(str(st.get("error") or "Микрофон недоступен."))
            except Exception as exc:
                self.dictation_error.emit(f"Ошибка старта диктовки: {exc}")

        if hasattr(self, "_side_dictate"):
            _ic_s = _qicon("stop")
            if _ic_s is not None:
                self._side_dictate.setIcon(_ic_s)
            self._side_dictate.setText(i18nmod.tr("btn.stop", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_s2 = _qicon("stop")
            self.dictate_chat_btn.setIcon(_ic_s2 if _ic_s2 is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_s2 is not None else "⏹")
        if self.island is not None:
            try:
                _dict_txt = i18nmod.tr("status.listening", getattr(self, "_ui_lang", "ru"))
                self.island.model.set_core_state("listening", _dict_txt)
                self.island.refresh_display()
            except Exception:
                pass
        threading.Thread(target=_prep_and_start, daemon=True, name="noah-dictation-start").start()

    def _on_dictation_ready(self, res: dict) -> None:
        if hasattr(self, "_side_dictate"):
            _ic_d = _qicon("journal")
            if _ic_d is not None:
                self._side_dictate.setIcon(_ic_d)
            self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_m = _qicon("mic")
            self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
        if self.island is not None:
            try:
                self.island.model.set_core_state("idle")
                self.island.refresh_display()
            except Exception:
                pass
        txt = str((res or {}).get("text") or "").strip()
        if not txt:
            return
        if (res or {}).get("target") == "chat" and hasattr(self, "input"):
            cur = self.input.text().strip()
            self.input.setText(f"{cur} {txt}".strip() if cur else txt)
            self.input.setFocus()
            self._switch_page(self.PAGE_CHAT)
            return
        msg = str((res or {}).get("message") or "Текст продиктован.")
        self._toast(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")), f"{msg}\n{txt[:140]}", 5000)

    def _on_dictation_error(self, err: str) -> None:
        if hasattr(self, "_side_dictate"):
            _ic_d = _qicon("journal")
            if _ic_d is not None:
                self._side_dictate.setIcon(_ic_d)
            self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_m = _qicon("mic")
            self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
        if self.island is not None:
            try:
                self.island.model.set_core_state("idle")
                self.island.refresh_display()
            except Exception:
                pass
        if err:
            self._toast(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")), err, 5000)

    def _translate_screen_clicked(self, target_lang: str = "ru", choose_region: bool = False) -> None:
        """Снять экран (или выделенную область) без окна Ноя, распознать OCR и перевести."""
        lang = str(target_lang or "ru")

        def _dispatch_capture(region=None) -> None:
            was_vis = self.isVisible()
            pop = getattr(self, "_translator_popup", None)
            pop_vis = bool(pop is not None and pop.isVisible())
            if pop_vis:
                pop.hide()
            if was_vis:
                self.setWindowOpacity(0.0)
                QApplication.processEvents()

            def _do_grab() -> None:
                msg: dict = {
                    "type": "translator.action",
                    "action": "capture_translate",
                    "target_lang": lang,
                }
                if region:
                    msg["region"] = list(region)
                self.bus.send(msg)
                if was_vis:
                    QTimer.singleShot(450, lambda: self.setWindowOpacity(1.0))
                self._show_banner("Экранный переводчик", "Распознаю текст и перевожу…", 3500)

            QTimer.singleShot(140, _do_grab)

        if choose_region:
            pop = getattr(self, "_translator_popup", None)
            if pop is not None and pop.isVisible():
                pop.hide()
            try:
                from noah.screen_translator import select_screen_region_async

                def _on_reg(reg) -> None:
                    if reg is not None:
                        _dispatch_capture(reg)
                    elif pop is not None:
                        pop.show()

                self._snip_overlay = select_screen_region_async(_on_reg)
                return
            except Exception as exc:
                log.debug("region snip unavailable: %s", exc)
        _dispatch_capture(None)

    def _voice_setup(self) -> None:
        """Подготовка ушей в фоне: наш движок faster-whisper → старт слушания.

        v0.23.0: полоса загрузки и окно-баннер показываются ТОЛЬКО когда
        модель ушей реально не готова (первый запуск). Жалоба хозяина:
        «файлы уже загружены — повторно показывать окно смысла нет» —
        теперь при готовых ушах нажатие «Говорить» молча включает
        микрофон, без полосы «Готовлю уши…» каждый раз.
        """
        try:
            ve.ENGINE.build(self.cfg)
            if ve.ENGINE.ears is None:
                raise RuntimeError("движок ушей не собрался")
            # полоса — только для НАСТОЯЩЕЙ подготовки (модель не готова:
            # первый запуск или качается/загружается с диска)
            need_strip = not bool(ve.ENGINE.ears.ready)
            if need_strip:
                self._dl_emit("start", title="Уши Ной", p=0.0,
                              note="Готовлю уши (faster-whisper; в первый "
                                   "раз скачается модель — это один раз)…")
            self._listener = voicemod.Listener(
                on_text=self.voice_text.emit,
                on_partial=self.voice_partial.emit,
                on_error=lambda e: self.voice_error.emit(str(e)),
                # v0.30.0: ИМЯ устройства — главный ключ (индексы PortAudio
                # переезжают); индекс как запасной.
                input_device=(self._selected_input_device_name()
                              or self._selected_input_device())
                if hasattr(self, "cmb_audio_in") else
                self.cfg.get("ui", {}).get("audio_input_device_name")
                or self.cfg.get("ui", {}).get("audio_input_device"))
            self._listener.start()
            if need_strip:
                self._dl_emit("done", note="Уши готовы — можно говорить.")
            QTimer.singleShot(0, lambda: self._speak_state(True))
        except Exception as e:
            self._dl_emit("error", note=f"Голосовой ввод не запустился: {e}")
            log.warning("Голосовой ввод не запустился: %s", e)
            self.voice_error.emit(str(e))
            QTimer.singleShot(0, lambda: self._speak_state(False))
        finally:
            self._voice_setup_busy = False

    def _voice_final(self, text: str) -> None:
        """Финальная фраза (пришла сигналом из аудио-потока)."""
        text = (text or "").strip()
        # режим рации: одна фраза за нажатие — микрофон глохнет сам
        if self._listener is not None and self._listener.listening:
            self._listener.stop()
        self._speak_state(False)
        if not text:
            return
        self.input.setText(text)
        # v0.30.0: канал «voice» — ответ на голосовой вопрос озвучивается
        self._send(channel="voice")

    def _voice_partial_gui(self, text: str) -> None:
        self.input.setPlaceholderText(f"🎤 {text}")

    def _voice_error_gui(self, text: str) -> None:
        # v0.9.17: голосовые ошибки/замечания — в чёрный ящик и авто-поддержку
        msg_s = str(text or "")[:300]
        low = msg_s.lower()
        is_err = any(k in low for k in (
            "ошиб", "сбой", "не удал", "fail", "error", "exception",
            "отсутств", "не найден", "not found", "timeout", "нет микрофон",
        ))
        try:
            if is_err:
                journal.error("голос", "ошибка голосовой подсистемы", msg_s)
            else:
                journal.log("панель", "голос: " + msg_s[:200])
        except Exception:
            pass
        self._speak_state(False)
        self._toast(APP_NAME, f"Голос: {text}", 6000)

    # ============================================ ЗАКОН ЗАГРУЗОК (v0.9.14)
    # Хозяин: «опять нет окна что идет загрузка, нет полоски с ней, в чате
    # не понятно загружается ли она… мы будем много загружать данных извне».
    # С этого момента ЛЮБАЯ загрузка в Ной обязана:
    #   1) показать полоску в панели (видна на любой странице, под шапкой);
    #   2) написать начало и итог в ЧАТ (⬇/✔/✖) — история не теряется;
    #   3) никогда не выбрасывать прогресс (никаких progress=lambda: None).
    def _build_dl_strip(self) -> QFrame:
        """Полоса загрузки под шапкой: заголовок + полоска + счётчик МБ."""
        fr = QFrame()
        fr.setObjectName("dlStrip")
        fr.setStyleSheet(
            "QFrame#dlStrip { background: rgba(6,182,212,0.14); "
            "border-bottom: 1px solid rgba(56,189,248,0.32); }")
        h = QHBoxLayout(fr)
        h.setContentsMargins(16, 7, 16, 7)
        h.setSpacing(10)
        self.dl_icon = QLabel("⬇")
        self.dl_icon.setStyleSheet(
            "font-size: 15px; background: transparent; border: none;")
        self.dl_title = QLabel("Загрузка…")
        self.dl_title.setStyleSheet(
            f"font-weight: 600; color: {TEXT1}; background: transparent; "
            "border: none;")
        self.dl_bar = QProgressBar()
        self.dl_bar.setRange(0, 100)
        self.dl_bar.setValue(0)
        self.dl_bar.setTextVisible(False)
        self.dl_bar.setFixedHeight(10)
        self.dl_note = QLabel("")
        self.dl_note.setStyleSheet(
            f"color: {TEXT2}; background: transparent; border: none;")
        h.addWidget(self.dl_icon)
        h.addWidget(self.dl_title)
        h.addWidget(self.dl_bar, 1)
        h.addWidget(self.dl_note)
        fr.hide()
        self.dl_strip = fr
        self._dl_hide_timer = QTimer(self)
        self._dl_hide_timer.setSingleShot(True)
        self._dl_hide_timer.timeout.connect(fr.hide)
        return fr

    def _dl_emit(self, kind: str, title: str = "", p=None,
                 note: str = "") -> None:
        """Единая точка «сообщить о загрузке» — из любого потока.

        kind: start | progress | done | error; p — доля 0..1 (None/−1 —
        «сколько займёт неизвестно», полоска становится «занятой»).
        Прогресс троттлится (0,25 с), чтобы не забить очередь событий.
        """
        try:
            if kind == "progress":
                now = time.monotonic()
                if now - self._dl_last < 0.25:
                    return
                self._dl_last = now
            # kind == "log" не троттлится: это редкие честные строки установщика
            # (причины ошибок!), гасить их как «шторм прогресса» нельзя
            if kind == "error":
                # v0.9.17: любая ошибка загрузки — в чёрный ящик (кроме тех,
                # что уже записал dlman/studio — тут дубликаты не страшны:
                # журнал важнее чистоты)
                journal.error("панель", "ошибка загрузки", str(note)[:200])
            self.dl_event.emit({"kind": str(kind), "title": str(title),
                                "p": p, "note": str(note)})
        except Exception:
            pass

    def _dl_event_gui(self, ev: dict) -> None:
        """Показ загрузки: полоска + баннер + честная история в чате.

        v0.9.18: появился kind="log" — строки установщика (pip: Collecting…
        / Причина: … / Проверки пройдены) теперь попадают И В ЧАТ, а не
        только в одну строку полосы. Отчёт хозяина: «причина не вышла
        в диалоге» — причина писалась только в полосу и затиралась
        следующей строкой; чат её не видел никогда."""
        kind = str(ev.get("kind", ""))
        title = str(ev.get("title", ""))
        note = str(ev.get("note", ""))
        p = ev.get("p")
        strip = getattr(self, "dl_strip", None)
        if strip is None:
            return
        if kind == "start":
            if title:
                self.dl_title.setText(title)
            self.dl_icon.setText("⬇")
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(0)
            self.dl_note.setText(note)
            strip.show()
            self._dl_hide_timer.stop()
            if note:
                self._append_bubble("noah", f"⬇ {note}")
            if title != "Ной запускается":
                self._show_banner("Ной — загрузка", note or title, 7000)
        elif kind == "progress":
            try:
                pv = float(p)
            except (TypeError, ValueError):
                pv = -1.0
            if pv < 0:
                self.dl_bar.setRange(0, 0)      # размер неизвестен — «занята»
            else:
                self.dl_bar.setRange(0, 100)
                self.dl_bar.setValue(max(0, min(100, int(pv * 100))))
            if note:
                self.dl_note.setText(note)
        elif kind == "log":
            # v0.9.18: строка установщика — в полосу И В ЧАТ (без троттлинга).
            # Так «Причина: …» и «Полный журнал: …» видны в диалоге даже
            # если полоса уже закрыта, и история остаётся в чате.
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", "🛠 " + note)
        elif kind == "done":
            self.dl_icon.setText("✔")
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(100)
            if title:
                self.dl_title.setText(title)
            elif self.dl_title.text() == "Ной запускается":
                self.dl_title.setText("Ной готов")
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", f"✔ {note}")
            if getattr(self, "_banner", None) is not None and self._banner_title.text() == "Ной — загрузка":
                self._banner.hide()
            self._dl_hide_timer.start(2200 if self.dl_title.text() == "Ной готов" else 6000)
        elif kind == "error":
            self.dl_icon.setText("✖")
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", f"✖ {note}")
            if getattr(self, "_banner", None) is not None and self._banner_title.text() == "Ной — загрузка":
                self._banner.hide()
            self._dl_hide_timer.start(12000)

    # ------------------------------------------------ v0.20.0: голос Ной
    # Рот — Blue TTS v3 (процессор, ONNX, студийное качество), уши —
    # GigaAM-v3 (быстрые) + faster-whisper (запасной). Сервер Voicebox
    # выведен из тракта: ни установки, ни прогрева, ни клонов.

    def _fill_voice_combo(self) -> None:
        """Голоса рта Ной — Blue TTS v3 (v0.36.4: движок один).

        Kokoro удалён из проекта полностью, поэтому список голосов больше
        не зависит от «движка»: всегда 15 голосов Blue TTS v3. Старый
        голос Kokoro в config.json (sveta/dima/…) просто не находится в
        списке — панель честно встаёт на голос по умолчанию.
        """
        voices = getattr(ve, "BLUE_VOICES", {})
        default = str(getattr(ve, "DEFAULT_BLUE_VOICE", "maya") or "maya")
        self._voice_ids = []
        self.cmb_voice.blockSignals(True)
        self.cmb_voice.clear()
        for vid, info in voices.items():
            self.cmb_voice.addItem(info["label"])
            self._voice_ids.append(vid)
        saved = str(self.cfg.get("voice", {}).get("tts_voice", default)
                    or default).strip().lower()
        if saved in self._voice_ids:
            self.cmb_voice.setCurrentIndex(self._voice_ids.index(saved))
        self.cmb_voice.blockSignals(False)
        try:
            self.cmb_voice.currentIndexChanged.connect(self._voice_changed)
        except Exception:
            pass

    def _voice_changed(self, idx: int) -> None:
        """Смена голоса: сохраняем, применяем к следующим фразам и
        ПРЕДЗАГРУЗКА голосового model для нового голоса.

        v0.30.1 «Голос 部分 работает» (#5): раньше ensure_async() качал
        ТОЛЬКО стартовый голос (dmitri). При переключении на irina/ruslan/
        denis первая фраза падала в ensure() ВНУТРИ блокировки синтеза —
        либо качала 63 МБ под блоком (длинная пауза), либо качок падал
        (не доступен) и голос молчал. Теперь смена голоса СРАЗУ запускает
        фоновую докачку нового голоса — «Послушать» работает сразу.
        """
        ids = getattr(self, "_voice_ids", [])
        if not (0 <= idx < len(ids)):
            return
        vid = ids[idx]
        self.cfg.setdefault("voice", {})["tts_voice"] = vid
        _prof_v = self.cfg.setdefault("profiles", {})
        _act_v = str(_prof_v.get("active") or getattr(self, "_profile_v", "default") or "default")
        _prof_v.setdefault("data", {}).setdefault(_act_v, {})["tts_voice"] = vid
        try:
            cfgmod.save(self.cfg)
        except Exception:
            pass
        # панель — отдельный процесс (режим исходников): её движок — здесь
        try:
            if ve.ENGINE.mouth is not None:
                ve.ENGINE.mouth.set_voice(vid)
                # v0.30.1: фоновая докачка нового голоса — готов к первой
                # фразе без внезапной паузы/ошибки (см. #5)
                ve.ENGINE.mouth.ensure_async()
        except Exception:
            pass
        if self.speaker is not None:
            self.speaker.voice_name = vid
        self._update_voice_status()

    def _update_voice_status(self) -> None:
        """Честный статус голоса: что готово, что докачается, сколько памяти."""
        try:
            line = ve.ENGINE.status_line()
        except Exception:
            line = "движок речи ещё не собран"
        _is_blue = (isinstance(getattr(ve.ENGINE, "mouth", None), ve.BlueMouth)
                    if hasattr(ve, "BlueMouth") else False)
        if _is_blue:
            prov = getattr(ve.ENGINE.mouth, "_active_provider", "CPUExecutionProvider")
            if prov in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                extra = (f"Blue TTS v3 работает на видеокарте ({prov}, 44.1 кГц). "
                         "Голос применяется к следующим фразам.")
            else:
                extra = ("Blue TTS v3 работает на процессоре (ONNX Runtime int8, 44.1 кГц): "
                         "видеопамять остаётся мозгу. Голос применяется к следующим фразам.")
        else:
            extra = "Голос применяется к следующим фразам."
        # v0.30.0: телеметрия ушей в интерфейсе — сколько распознано и
        # сколько отброшено валидатором (кнопка «Говорить» в этом процессе;
        # телеметрия будилки идёт в журнал панели через voice.wake_status).
        try:
            st = ve.EARS_STATS
            extra += (f" Уши (кнопка «Говорить»): принято {st['accepted']}, "
                      f"отброшено {st['rejected']}.")
        except Exception:
            pass
        vcfg = self.cfg.get("voice", {}) if isinstance(self.cfg.get("voice"), dict) else {}
        stt_dev = str(vcfg.get("stt_device", "auto") or "auto")
        tts_dev = str(vcfg.get("tts_device", "auto") or "auto")
        wake = "будилка вкл" if bool(vcfg.get("wake_enabled", True)) \
            else "будилка выкл"
        extra += f" Устройства: уши={stt_dev}, речь={tts_dev}. {wake}."
        hwline = ""
        try:
            hwline = hwmod.voice_mode_line() + "."
        except Exception:
            pass
        self.lbl_voice_status.setText(f"{line}. {extra} {hwline}")

    def _selected_num_gpu(self) -> int:
        """Текущее значение brains.local.num_gpu из виджета (-1=авто, 0=CPU, N>0=слои)."""
        if not hasattr(self, "cmb_num_gpu"):
            return -1
        idx = self.cmb_num_gpu.currentIndex()
        txt = self.cmb_num_gpu.currentText().strip()
        if idx >= 0 and txt == self.cmb_num_gpu.itemText(idx):
            data = self.cmb_num_gpu.itemData(idx)
            if data is not None:
                return int(data)
        m = re.search(r"-?\d+", txt)
        if m:
            try:
                return max(-1, min(999, int(m.group(0))))
            except ValueError:
                return -1
        return -1

    def _apply_hw_status(self, line: str) -> None:
        if hasattr(self, "lbl_hw_status"):
            self.lbl_hw_status.setText(str(line or ""))
        if hasattr(self, "lbl_voice_status"):
            try:
                self._update_voice_status()
            except Exception:
                pass

    def _on_engine_setup_ready(self, msg: str) -> None:
        if hasattr(self, "btn_setup_prismml"):
            self.btn_setup_prismml.setEnabled(True)
            self.btn_setup_prismml.setText("Скачать PrismML")
        self._refresh_hw_status(force=False)
        self._toast(APP_NAME, str(msg or "Готово."), 7000)

    def _setup_prismml_clicked(self) -> None:
        if hasattr(self, "btn_setup_prismml"):
            self.btn_setup_prismml.setEnabled(False)
            self.btn_setup_prismml.setText("Качаю…")

        def _job():
            try:
                from noah.actions.models import models_setup_engine
                res = models_setup_engine(force=True)
            except Exception as exc:
                res = f"Ошибка установки PrismML: {exc}"
            self.engine_setup_ready.emit(res)

        threading.Thread(target=_job, daemon=True, name="noah-prismml-setup").start()

    def _refresh_hw_status(self, force: bool = False) -> None:
        """Обновить строку о текущем железе (GPU/VRAM/CPU/ускорители) в Настройках."""
        if not hasattr(self, "lbl_hw_status"):
            return
        if force:
            self.lbl_hw_status.setText("Проверяю видеокарту, VRAM и ускорители…")

            def _job():
                try:
                    line = hwmod.hardware_status_line(force=True)
                except Exception:
                    try:
                        line = hwmod.voice_mode_line()
                    except Exception:
                        line = "данные о железе недоступны"
                self.hw_status_ready.emit(line)

            threading.Thread(target=_job, daemon=True, name="noah-hw-refresh").start()
            return
        try:
            line = hwmod.hardware_status_line(force=False)
        except Exception:
            try:
                line = hwmod.voice_mode_line()
            except Exception:
                line = "данные о железе недоступны"
        self.lbl_hw_status.setText(line)

    def _voice_test(self) -> None:
        """«Послушать» — тестовая фраза выбранным голосом."""
        ids = getattr(self, "_voice_ids", [])
        idx = self.cmb_voice.currentIndex()
        vid = ids[idx] if 0 <= idx < len(ids) else str(
            getattr(ve, "DEFAULT_BLUE_VOICE", "maya") or "maya")
        self.speaker.voice_name = vid
        if hasattr(self, "cmb_audio_out"):
            self.speaker.output_device = self._selected_output_device()
        _vdict = getattr(ve, "BLUE_VOICES", {})
        label = _vdict.get(vid, {}).get("label", vid).split(" — ")[0]
        self.speaker.say(f"Привет! Голос {label} на связи. "
                         f"Напоминания и ответы теперь звучат ровно и чисто.",
                         force=True)

    def _voice_diag(self) -> None:
        """v0.30.0: «Диагностика» — окно диагностики голоса (check_voice.py).

        Запускается В ПОДПРОЦЕССЕ: окно диагностики живёт своей жизнью
        (живой уровень микрофона, кнопка прогона, отчёт в voice_report.txt),
        а панель при этом не блокируется. Скрипт сам подставит путь и
        запустится — импорт окна в процессе панели не нужен.
        """
        try:
            import shutil as _sh
            import subprocess
            import sys
            script = BASE_DIR / "check_voice.py"
            py_exe = (
                (_sh.which("python") or _sh.which("py") or _sh.which("python3") or "")
                if getattr(sys, "frozen", False)
                else sys.executable
            )
            if not script.is_file() or not py_exe:
                # Внутри собранного Noah.exe показываем быструю встроенную диагностику голоса
                try:
                    info = ve.ENGINE.status_line()
                except Exception:
                    info = "Голосовой движок инициализируется."
                self._toast(APP_NAME, f"Диагностика голоса: {info}", 7000)
                journal.log("панель", "голос: встроенная диагностика", info)
                return
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x08000000      # CREATE_NO_WINDOW
            try:
                subprocess.Popen([py_exe, str(script), "--gui"],
                                 cwd=str(BASE_DIR), **kwargs)
                journal.log("панель", "голос: диагностика запущена в окне")
            except Exception as e:
                self.voice_error.emit(f"Диагностика не запустилась: {e}")
        except Exception as e:                              # noqa: BLE001
            self.voice_error.emit(f"Диагностика не запустилась: {e}")


    def _fill_audio_devices(self) -> None:
        """«Устройство вывода»: сразу дефолт Windows, полный список — из фона."""
        self._audio_out_ids = [None]   # «По умолчанию (Windows)»
        self._audio_out_names = [""]
        self.cmb_audio_out.clear()
        self.cmb_audio_out.addItem("По умолчанию (Windows)")
        self._audio_enum_start()

    def _fill_audio_in_devices(self) -> None:
        """«Микрофон»: сразу дефолт Windows, полный список — из фона."""
        self._audio_in_ids = [None]
        self._audio_in_names = [""]
        self.cmb_audio_in.clear()
        self.cmb_audio_in.addItem("По умолчанию (Windows)")
        self._audio_enum_start()

    def _audio_enum_start(self) -> None:
        """ОДНА фоновая перечитка на оба списка (повторные вызовы — no-op)."""
        if getattr(self, "_audio_enum_started", False):
            return
        self._audio_enum_started = True

        def _job():
            out = voicemod.list_output_devices()
            inp = voicemod.list_input_devices()
            self.audio_devices_ready.emit((out, inp))

        threading.Thread(target=_job, daemon=True,
                         name="noah-audio-enum").start()

    def _apply_audio_devices(self, payload: object) -> None:
        """GUI-сторона: заполнить оба списка найденными устройствами."""
        try:
            out, inp = payload
        except Exception:
            out, inp = [], []
        self._audio_out_ids = [None]
        self._audio_out_names = [""]
        self.cmb_audio_out.clear()
        self.cmb_audio_out.addItem("По умолчанию (Windows)")
        for idx, name, ch, api in (out or []):
            self.cmb_audio_out.addItem(voicemod.device_label(idx, name, ch, api))
            self._audio_out_ids.append(idx)
            self._audio_out_names.append(str(name))
        saved = self.cfg.get("ui", {}).get("audio_output_device")
        if saved is not None and saved in self._audio_out_ids:
            self.cmb_audio_out.setCurrentIndex(self._audio_out_ids.index(saved))
        self._audio_in_ids = [None]
        self._audio_in_names = [""]
        self.cmb_audio_in.clear()
        self.cmb_audio_in.addItem("По умолчанию (Windows)")
        for idx, name, ch, api in (inp or []):
            self.cmb_audio_in.addItem(voicemod.device_label(idx, name, ch, api))
            self._audio_in_ids.append(idx)
            self._audio_in_names.append(str(name))
        saved_in = self.cfg.get("ui", {}).get("audio_input_device")
        if saved_in is not None and saved_in in self._audio_in_ids:
            self.cmb_audio_in.setCurrentIndex(self._audio_in_ids.index(saved_in))

    def _selected_output_device(self):
        """Индекс выбранного устройства вывода или None (дефолт Windows)."""
        try:
            return self._audio_out_ids[self.cmb_audio_out.currentIndex()]
        except Exception:
            return None

    def _selected_output_device_name(self) -> str:
        """ИМЯ выбранного устройства вывода (ключ — индексы переезжают)."""
        try:
            return self._audio_out_names[self.cmb_audio_out.currentIndex()] or ""
        except Exception:
            return ""

    def _selected_input_device(self):
        try:
            return self._audio_in_ids[self.cmb_audio_in.currentIndex()]
        except Exception:
            return None

    def _selected_input_device_name(self) -> str:
        """ИМЯ выбранного микрофона (ключ — индексы переезжают)."""
        try:
            return self._audio_in_names[self.cmb_audio_in.currentIndex()] or ""
        except Exception:
            return ""

    def _audio_test(self) -> None:
        """«Тест звука» — играем зашитый в архив эталонный тон на выбранном
        устройстве. Это ЗВУК БЕЗ голосового движка — если не слышно,
        проблема точно в Windows/громкости, а не в Ной.
        """
        sample = RESOURCE_DIR / "assets" / "sound_samples" / "tone_440hz.wav"
        if not sample.exists():
            sample = BASE_DIR / "assets" / "sound_samples" / "tone_440hz.wav"
        if not sample.exists():
            self.voice_error.emit("Файл сэмпла не найден — переустановите Ной "
                                  "(поверх, конфиг сохранится).")
            return
        dev = self._selected_output_device()
        try:
            _, dname = voicemod._resolve_output(dev)
            self.voice_error.emit(f"Тест: играю тон 440 Гц на «{dname or 'дефолт'}»")
        except Exception:
            pass
        threading.Thread(target=self._audio_test_bg, args=(sample, dev),
                         daemon=True, name="noah-audio-test").start()

    def _audio_test_bg(self, sample, dev) -> None:
        try:
            voicemod.play_wav(sample, device=dev, volume=1.0)
        except Exception as e:
            log.warning("Тест звука не удался: %s", e)
            self.voice_error.emit(f"Тест звука не удался: {type(e).__name__}: {e}")

    def _quick_chat(self, text: str) -> None:
        """Отправить фразу в диалог от имени пользователя (кнопки Настроек)."""
        self._switch_page(self.PAGE_CHAT)
        self.input.setText(text)
        self._send()

    # ------------------------------------------------- v0.9.5: бэкапы
    def _backup_now(self) -> None:
        """«Создать бэкап сейчас» — снапшот конфига и баз в backups/."""
        try:
            root = backupmod.resolve_backup_root()
            z = backupmod.create_backup(root, tag="manual",
                                        version=__version__)
            backupmod.rotate(root)
            self._toast(APP_NAME, f"Бэкап создан: {z.name}", 6000)
            self.cmb_backup.blockSignals(True)
            self.cmb_backup.clear()
            self.cmb_backup.addItems([b["name"] for b in
                                      backupmod.list_backups(root)[:10]])
            self.cmb_backup.blockSignals(False)
        except Exception as e:
            QMessageBox(self).critical(self, APP_NAME, f"Бэкап не удался: {e}")

    def _backup_restore(self) -> None:
        """«Восстановить» — помечаем бэкап; разложится при следующем запуске."""
        name = self.cmb_backup.currentText()
        if not name:
            self._toast(APP_NAME, "Бэкапов пока нет — создайте хотя бы один.", 5000)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(f"Восстановить бэкап «{name}»?\n\nТекущие config.json и базы "
                    "будут заменены файлами из бэкапа при СЛЕДУЮЩЕМ запуске Ной "
                    "(до открытия баз — даже сломанная база не помешает). "
                    "Сейчас Ной можно закрыть кнопкой «Выйти и восстановить».")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return
        root = backupmod.resolve_backup_root()
        if not backupmod.request_restore(root, name):
            QMessageBox(self).critical(self, APP_NAME,
                                       "Бэкап не найден в папке backups/.")
            return
        self._toast(APP_NAME, "Пометка поставлена. Восстановление — при "
                              "следующем запуске Ной.", 7000)

    def _speak_state(self, listening: bool) -> None:
        btn = getattr(self, "_side_speak", None)
        code = getattr(self, "_ui_lang", "ru")
        if btn is not None:
            if listening:
                _ic_st = _qicon("stop")
                if _ic_st is not None:
                    btn.setIcon(_ic_st)
                btn.setText(i18nmod.tr("btn.stop", code))
                btn.setToolTip("Слушаю… скажите фразу — она уйдёт в диалог. "
                               "Повторное нажатие — стоп.")
            else:
                _ic_mc = _qicon("mic")
                if _ic_mc is not None:
                    btn.setIcon(_ic_mc)
                btn.setText(i18nmod.tr("btn.speak", code))
                btn.setToolTip("Нажмите и скажите фразу — уйдёт в диалог. "
                               "«Закрой это напоминание» тоже работает.")
        if listening:
            self._switch_page(self.PAGE_CHAT)
            self.input.setFocus()
        else:
            self.input.setPlaceholderText(i18nmod.tr("chat.placeholder", code))

    # ================================================== ПРОФИЛИ (Фаза 5)
    def _profile_menu(self) -> None:
        """Меню кнопки «Профиль»: список известных + «Новый профиль…»."""
        menu = QMenu(self)
        for name in self._profiles_known[:8]:
            act = menu.addAction(("●  " if name == self._profile_v else "○  ") + name)
            act.triggered.connect(
                lambda _=False, n=name: self.bus.send({"type": "profile.switch", "name": n}))
        menu.addSeparator()
        menu.addAction("＋ Новый профиль…").triggered.connect(self._profile_create)
        menu.exec(self.profile_btn.mapToGlobal(
            QPoint(0, -menu.sizeHint().height() - 6)))

    def _profile_create(self) -> None:
        name, ok = QInputDialog.getText(
            self, "Новый профиль",
            "Имя человека (например, Аня):\n\nУ профиля будут свои диалоги, память "
            "и напоминания. Переключаться можно и фразой в диалоге: «я Аня».")
        if ok and name.strip():
            self.bus.send({"type": "profile.switch", "name": name.strip()[:40]})

    def _set_profile(self, name, known=None, user_name="") -> None:
        """Обновляет кнопки/чипы после смены профиля (или при старте)."""
        if name:
            self._profile_v = str(name)
        if known:
            self._profiles_known = [str(k) for k in known]
        # панель хранит свой cfg — синхронизируем активный профиль для сохранений
        prof = self.cfg.setdefault("profiles", {})
        prof["active"] = self._profile_v
        prof.setdefault("data", {}).setdefault(self._profile_v, {})
        if user_name:
            prof["data"][self._profile_v]["user_name"] = str(user_name)
        if getattr(self, "_sidebar_collapsed", False):
            self.profile_btn.setToolTip(f"Профиль: {self._profile_v}")
        else:
            self.profile_btn.setText(f"Профиль: {self._profile_v}")
        if getattr(self, "clear_btn", None) is not None:
            self.clear_btn.setText(f"Стереть диалоги профиля «{self._profile_v}»")
            self.clear_btn.adjustSize()
        nm = str(user_name or prof["data"][self._profile_v].get("user_name") or "")
        if not nm and self._profile_v != "default":
            nm = self._profile_v
        self.hero_title.setText(f"{greet_word()}{', ' + nm if nm else ''}")
        self._update_know_chips()

    def _maybe_ask_profile(self, msg: dict) -> None:
        """«Кто за компьютером?» при запуске — если включено в Настройках."""
        if self._profile_asked:
            return
        if not bool(self.cfg.get("profiles", {}).get("ask_on_start", False)):
            return
        known = [str(k) for k in (msg.get("profiles_known") or self._profiles_known) if str(k)]
        if not known:
            return
        self._profile_asked = True
        box = QMessageBox(self)
        box.setWindowTitle("Кто за компьютером?")
        box.setIcon(QMessageBox.Question)
        box.setText("Кто сейчас за компьютером?")
        box.setInformativeText("У каждого профиля свои диалоги, память и напоминания.")
        buttons = []
        for name in known[:6]:
            b = box.addButton(name, QMessageBox.ActionRole)
            buttons.append((name, b))
        other = box.addButton("Другой…", QMessageBox.ActionRole)
        box.addButton("Пропустить", QMessageBox.ActionRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is other:
            self._profile_create()
            return
        for name, b in buttons:
            if b is clicked:
                self.bus.send({"type": "profile.switch", "name": name})
                return

    # ================================================== v0.9.0 АНКЕТА-ЗНАКОМСТВО
    def _maybe_offer_wizard(self) -> None:
        """Анкета при первом запуске профиля: последовательные вопросы."""
        if self._wizard_shown:
            return
        if not bool(self.cfg.get("profiles", {}).get("wizard_on_start", True)):
            return
        data = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(self._profile_v, {}) or {}
        if data.get("wizard_done"):
            return
        # не показываем, если профиль уже наполнен (имя и предпочтения есть)
        if data.get("user_name") and self._prefs_cache:
            return
        self._run_wizard()

    def _run_wizard(self, force: bool = False) -> None:
        """Знакомство v0.9.1: ТРИ окна вместо четырнадцати и без дублей.

        Хозяин: «знакомство уж слишком большее, питомцы, еда, прочее можно
        убрать… остальные окна можно скомпоновать в 2-3 окна». Теперь:
        1) имя + город, 2) вкусы (кино/игры/музыка), 3) дело (работа/интересы).
        Дубли лечились здесь же: раньше имя и город спрашивались дважды,
        потому что в списке категорий они тоже сидели.
        """
        self._wizard_shown = True
        wiz = QDialog(self)
        wiz.setWindowTitle("Давайте познакомимся")
        wiz.setModal(True)
        wiz.setMinimumSize(560, 420)
        stack = QStackedWidget(wiz)
        v0 = QVBoxLayout(wiz)
        v0.setContentsMargins(0, 0, 0, 0)
        v0.addWidget(stack)

        fields: list[tuple[str, QLineEdit]] = []

        def _page(title: str, sub: str, tri: list[tuple[str, str, str]]) -> QWidget:
            pg = QWidget()
            pv = QVBoxLayout(pg)
            pv.setContentsMargins(28, 22, 28, 18)
            pv.setSpacing(8)
            big = QLabel(title)
            big.setObjectName("page")
            big.setWordWrap(True)
            pv.addWidget(big)
            s = QLabel(sub)
            s.setObjectName("pageSub")
            s.setWordWrap(True)
            pv.addWidget(s)
            for key, ftitle, ph in tri:
                lab = QLabel(ftitle)
                lab.setObjectName("navGroup")
                pv.addSpacing(4)
                pv.addWidget(lab)
                ed = QLineEdit()
                ed.setPlaceholderText(ph)
                ed.setMinimumHeight(36)
                pv.addWidget(ed)
                fields.append((key, ed))
            pv.addStretch(1)
            return pg

        for title, sub, tri in WIZARD_STEPS:
            stack.addWidget(_page(title, sub, tri))

        nav = QHBoxLayout()
        nav.setContentsMargins(28, 0, 28, 16)
        self._wiz_result = QLabel("")
        self._wiz_result.setObjectName("pageSub")
        nav.addWidget(self._wiz_result, 1)
        dots = QLabel("")
        dots.setObjectName("pageSub")
        nav.addWidget(dots)
        nav.addSpacing(12)
        b_skip = QPushButton("Пропустить всё")
        b_skip.setObjectName("ghost")
        b_skip.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_skip)
        b_back = QPushButton("← Назад")
        b_back.setObjectName("ghost")
        b_back.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_back)
        b_next = QPushButton("Далее  →")
        b_next.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_next)
        v0.addLayout(nav)

        def _show(i: int) -> None:
            stack.setCurrentIndex(max(0, min(i, stack.count() - 1)))
            cur = stack.currentIndex()
            b_back.setEnabled(cur > 0)
            last = cur == stack.count() - 1
            b_next.setText("Завершить ✨" if last else "Далее  →")
            dots.setText("·  ".join("●" if k == cur else "○"
                                    for k in range(stack.count())))

        def _next() -> None:
            # значения остаются в полях страниц — считаем всё в конце (_finish)
            if stack.currentIndex() == stack.count() - 1:
                _finish(False)
            else:
                _show(stack.currentIndex() + 1)

        def _finish(skipped: bool) -> None:
            prefs: dict[str, list[str]] = {}
            name_val = ""
            city_val = ""
            for key, ed in fields:
                val = ed.text().strip()
                if not val:
                    continue
                if key == "имя":
                    name_val = val
                elif key == "город":
                    city_val = val
                else:
                    prefs[key] = [p.strip() for p in re.split(r"[,;]", val) if p.strip()]
            if name_val or city_val or prefs:
                self.bus.send({"type": "wizard.save", "name": name_val,
                               "city": city_val, "prefs": prefs})
                self._wiz_result.setText("Сохраняю…")
                wiz.accept()
            else:
                if skipped:
                    self.bus.send({"type": "wizard.save", "name": "", "city": "",
                                   "prefs": {}})
                    wiz.accept()
                else:
                    wiz.reject()

        b_next.clicked.connect(_next)
        b_back.clicked.connect(lambda: _show(stack.currentIndex() - 1))
        b_skip.clicked.connect(lambda: _finish(True))
        _show(0)
        wiz.exec()

    # ================================================== ПОМОЩЬ ПО КЛЮЧАМ
    def _key_help_dialog(self) -> None:
        """«Как получить бесплатный ключ» — пошагово, с кликабельными ссылками."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Как получить бесплатный API-ключ")
        dlg.resize(640, 520)
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setHtml(
            "<h3>Бесплатные ключи — за две минуты</h3>"
            "<p><b>Вариант 1 · BigModel (open.bigmodel.cn) — лучший для GLM</b><br>"
            "1. Откройте <a href='https://open.bigmodel.cn'>open.bigmodel.cn</a> и "
            "зарегистрируйтесь (номер телефона).<br>"
            "2. Слева «API Keys» → "
            "<a href='https://open.bigmodel.cn/usercenter/apikeys'>usercenter/apikeys</a> "
            "→ создать ключ. ВАЖНО: это обычный раздел API, НЕ «GLM Coding Plan» — "
            "ключи Coding Plan с обычным API не работают (отсюда и «код 1113»).<br>"
            "3. Скопируйте ключ (32 знака) → в Ное: провайдер «glm_bigmodel», вставьте "
            "ключ → «Проверить». Модели glm-4.7-flash и glm-4.5-flash там бесплатны — "
            "«Подобрать» найдёт их сама.</p>"
            "<p><b>Вариант 2 · OpenRouter</b><br>"
            "1. Войдите на <a href='https://openrouter.ai'>openrouter.ai</a> → "
            "<a href='https://openrouter.ai/settings/keys'>Settings → Keys</a> → Create Key.<br>"
            "2. Ключ sk-or-… вставьте в Ное, провайдер «openrouter». Бесплатная модель — "
            "z-ai/glm-4.5-air:free (кнопка «Подобрать» подставит сама).</p>"
            "<p><b>Вариант 3 · Groq — самый щедрый бесплатный лимит</b><br>"
            "1. <a href='https://console.groq.com/keys'>console.groq.com/keys</a> → "
            "Create API Key (ключ gsk_…).<br>"
            "2. Провайдер «groq» — модель подберётся сама.</p>"
            "<p><b>Почему «код 1113 / недостаточно баланса»?</b> Ваш ключ создан в разделе "
            "GLM Coding Plan (подписка для программирования) — эти ключи обслуживают только "
            "Claude Code и подобные инструменты, а не обычный API. Создайте ключ в обычном "
            "разделе (вариант 1) — и всё заработает бесплатно.</p>"
        )
        v.addWidget(tb, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Понятно")
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        v.addLayout(row)
        dlg.exec()

    def _build_stack(self) -> QWidget:
        wrap = QWidget()
        wv = QVBoxLayout(wrap)
        wv.setContentsMargins(0, 0, 0, 0)
        wv.setSpacing(0)

        self._subtab_bar = QFrame()
        self._subtab_bar.setObjectName("subtabBar")
        self._subtab_layout = QHBoxLayout(self._subtab_bar)
        self._subtab_layout.setContentsMargins(18, 8, 18, 8)
        self._subtab_layout.setSpacing(6)
        self._subtab_buttons: list[QPushButton] = []
        self._subtab_cur_hub: int | None = None
        self._subtab_bar.hide()
        wv.addWidget(self._subtab_bar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._home_page())       # 0
        self.stack.addWidget(self._chat_page())       # 1
        self.stack.addWidget(self._remind_page())     # 2
        self.stack.addWidget(self._memory_page())     # 3
        self.stack.addWidget(self._actions_page())    # 4
        self.stack.addWidget(self._settings_page())   # 5
        self.stack.addWidget(self._log_page())        # 6
        # v0.9.0 «Личный Ной»: новые личные разделы
        self.stack.addWidget(self._users_page())      # 7
        self.stack.addWidget(self._contacts_page())   # 8
        self.stack.addWidget(self._skills_page())     # 9
        self.stack.addWidget(self._projects_page())   # 10
        self.stack.addWidget(self._files_page())      # 11
        self.stack.addWidget(self._mind_page())       # 12 «Разум»
        self.stack.addWidget(self._studio_page())     # 13 «Студия»
        self.stack.addWidget(self._appgen_page())     # 14 «Приложения»
        self.stack.addWidget(self._archmap_page())    # 15 «Архитектура»
        self.stack.addWidget(self._security_page())   # 16 «Безопасность»
        self.stack.addWidget(self._automation_page()) # 17 «Авто и Офис»
        self.stack.addWidget(self._search_agents_page())  # 18 «Поиск и Агенты»
        self.stack.addWidget(self._mind_pro_page())   # 19 «Разум PRO»
        self.stack.addWidget(self._avatar_page())     # 20 «Персонаж»
        self.stack.addWidget(self._support_page())    # 21 «Поддержка»
        wv.addWidget(self.stack, 1)
        return wrap

    def _refresh_subtab_bar(self, idx: int) -> None:
        if not hasattr(self, "_subtab_bar"):
            return
        hub_map = getattr(self, "_page_to_hub", {})
        subs_map = getattr(self, "_hub_subpages", {})
        hub = hub_map.get(idx, idx)
        subs = subs_map.get(hub) or []
        if len(subs) <= 1:
            self._subtab_bar.hide()
            return
        if self._subtab_cur_hub != hub:
            self._subtab_cur_hub = hub
            while self._subtab_layout.count():
                item = self._subtab_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            self._subtab_buttons = []
            for pid, picon, plbl in subs:
                sb = QPushButton(plbl)
                sb.setObjectName("subtab")
                sb.setCheckable(True)
                sb.setProperty("page", pid)
                sb.setCursor(Qt.PointingHandCursor)
                _ic = _qicon(picon)
                if _ic is not None:
                    sb.setIcon(_ic)
                    sb.setIconSize(QSize(15, 15))
                sb.clicked.connect(lambda _=False, i=pid: self._switch_page(i))
                self._subtab_layout.addWidget(sb)
                self._subtab_buttons.append(sb)
            self._subtab_layout.addStretch(1)
        for sb in self._subtab_buttons:
            sb.setChecked(int(sb.property("page") or 0) == idx)
        self._subtab_layout.activate()
        self._subtab_bar.updateGeometry()
        self._subtab_bar.show()
        self._subtab_bar.update()

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        hub = getattr(self, "_page_to_hub", {}).get(idx, idx)
        for b in self.nav_buttons:
            b.setChecked(int(b.property("page") or 0) == hub)
        self._refresh_subtab_bar(idx)
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused"):
            prev.set_paused(idx != self.PAGE_AVATAR)
        if idx == self.PAGE_HOME:
            self.bus.send({"type": "stats.get"})
            self.bus.send({"type": "home.action", "action": "snapshot"})
            self._refresh_home()
            self._reflow_home_outer()
            self._reflow_home_grids()
        elif idx == self.PAGE_REMIND:
            self.bus.send({"type": "reminders.list"})
            self.bus.send({"type": "notifications.list"})
        elif idx == self.PAGE_ACTIONS:
            self.bus.send({"type": "actions.list"})
        elif idx == self.PAGE_LOG:
            if hasattr(self, "log_view") and not self.log_view.toPlainText().strip():
                self._load_journal_into_view()
        elif idx == self.PAGE_CHAT:
            self._sessions_refresh.start()
        elif idx == self.PAGE_USERS:
            self._refresh_users()
        elif idx == self.PAGE_CONTACTS:
            self.bus.send({"type": "personal.list", "kind": "contacts"})
        elif idx == self.PAGE_SKILLS:
            self.bus.send({"type": "personal.list", "kind": "skills"})
            self.bus.send({"type": "skills.plugins"})
            self._load_system_skills()
        elif idx == self.PAGE_PROJECTS:
            self.bus.send({"type": "personal.list", "kind": "projects"})
        elif idx == self.PAGE_MEMORY:
            self.bus.send({"type": "personal.list", "kind": "prefs"})
            self.bus.send({"type": "mind.action", "action": "what_i_know"})
            self.bus.send({"type": "stats.get"})
            self._reflow_memory_grids()
        elif idx == self.PAGE_FILES:
            self.bus.send({"type": "files.status"})
            if self.files_search.text().strip():
                self.bus.send({"type": "files.search",
                               "query": self.files_search.text().strip(),
                               "current_dir": self.fs_address.text().strip()})
        elif idx == self.PAGE_MIND:
            self._refresh_mind()
        elif idx == self.PAGE_STUDIO:
            self.bus.send({"type": "studio.action", "action": "status"})
        elif idx == self.PAGE_APPGEN:
            self.bus.send({"type": "appgen.action", "action": "list"})
        elif idx == self.PAGE_ARCHMAP:
            self.bus.send({"type": "archmap.action", "action": "status"})
        elif idx == self.PAGE_SECURITY:
            self.bus.send({"type": "security.action", "action": "status"})
        elif idx == self.PAGE_AUTOMATION:
            self.bus.send({"type": "automation.action", "action": "status"})
        elif idx == self.PAGE_SEARCH_AGENTS:
            self.bus.send({"type": "search_agents.action", "action": "browser_status"})
        elif idx == self.PAGE_MIND_PRO:
            self.bus.send({"type": "mind_pro.action", "action": "status"})
        elif idx == self.PAGE_AVATAR:
            self._refresh_avatar_page()
        elif idx == self.PAGE_SUPPORT:
            self._refresh_support_page()
        elif idx == self.PAGE_SETTINGS:
            self.bus.send({"type": "relay.status"})
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                _ptitle = dict(getattr(self, "PAGE_LABELS", ()) or ()).get(idx, "")
                ui_tooltips.apply_tooltips_to_tree(self.stack.widget(idx), page_title=str(_ptitle))
                if getattr(self, "_subtab_bar", None) is not None:
                    ui_tooltips.apply_tooltips_to_tree(self._subtab_bar, page_title=str(_ptitle))
            except Exception:
                pass

    # ================================================================== ГЛАВНАЯ
    def _card(self) -> QFrame:
        c = QFrame()
        c.setObjectName("card")
        return c

    def _card_title(self, text: str, key: str = "") -> QLabel:
        lab = QLabel(text.upper())
        lab.setObjectName("groupTitle")
        if key:
            self._reg_i18n(lab, key, "text")
        return lab

    def _stat_card(self, icon: str, title: str,
                   page: int | None = None, title_key: str = "") -> tuple[QFrame, QLabel]:
        """Карточка статистики. v0.9.1: page → карточка кликабельная
        («кликабельность в командном центре» — просьба хозяина)."""
        c = self._card()
        if page is not None:
            c = self._clickable(c, page)
        h = QHBoxLayout(c)
        h.setContentsMargins(16, 14, 16, 14)
        h.setSpacing(12)
        chip = QLabel()
        chip.setObjectName("iconChip")
        _ic = _qicon(icon)
        if _ic is not None:
            chip.setPixmap(_ic.pixmap(22, 22))
        else:
            chip.setText(icon)
        chip.setFixedSize(40, 40)
        chip.setAlignment(Qt.AlignCenter)
        h.addWidget(chip)
        col = QVBoxLayout()
        col.setSpacing(0)
        val = QLabel("0")
        val.setObjectName("statValue")
        cap = QLabel(title)
        cap.setObjectName("statLabel")
        cap.setWordWrap(True)
        if title_key:
            self._reg_i18n(cap, title_key, "text")
        col.addWidget(val)
        col.addWidget(cap)
        h.addLayout(col, 1)
        return c, val

    def _clickable(self, card: QFrame, page: int) -> QFrame:
        """Делает карточку кликабельной: щелчок открывает раздел."""
        card.setCursor(Qt.PointingHandCursor)
        card.setToolTip("Открыть раздел")
        card.mousePressEvent = lambda ev: (
            self._switch_page(page) if ev.button() == Qt.LeftButton else None)
        return card

    def _home_page(self) -> QWidget:
        w = QWidget()
        outer = QBoxLayout(QBoxLayout.LeftToRight, w)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(14)
        self._home_outer_box = outer

        # ---------------- центральная колонка (прокручиваемая)
        scroll = _AdaptiveScrollArea()
        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(2, 0, 8, 2)
        cv.setSpacing(14)

        # герой
        hero = self._card()
        hero.setObjectName("heroCard")
        hero_box = QVBoxLayout(hero)
        hero_box.setContentsMargins(20, 18, 20, 16)
        hero_box.setSpacing(12)
        # v0.9.3: FlowLayout — на узком окне кнопка «＋ Диалог» переносится
        # под текст, ничего не обрезается
        hv = FlowLayout(margin=0, spacing=16)
        logo = QLabel()
        logo.setPixmap(sphere_pixmap(52))
        hv.addWidget(logo)
        hcol = QVBoxLayout()
        hcol.setSpacing(2)
        _h_prof = self.cfg.get("profiles", {}) or {}
        _h_act = str(_h_prof.get("active") or getattr(self, "_profile_v", "default") or "default")
        name = str(((_h_prof.get("data") or {}).get(_h_act, {}) or {}).get("user_name")
                   or self.cfg.get("user_name") or "").strip()
        self.hero_title = QLabel(f"{greet_word()}{', ' + name if name else ''}")
        self.hero_title.setObjectName("heroTitle")
        self.hero_title.setWordWrap(True)
        self.hero_sub = QLabel("Все системы в норме. Чем займёмся?")
        self.hero_sub.setObjectName("heroSub")
        self.hero_sub.setWordWrap(True)
        self._reg_i18n(self.hero_sub, "home.hero_sub", "text")
        hcol.addWidget(self.hero_title)
        hcol.addWidget(self.hero_sub)
        hv.addLayout(hcol)
        self.hero_model_chip = QLabel("модель: auto")
        self.hero_model_chip.setObjectName("chip")
        self.hero_model_chip.setToolTip("Активный локальный/облачный мозг Ноя")
        hv.addWidget(self.hero_model_chip)
        start_btn = QPushButton("Новый диалог")
        _st_ic = _qicon("message")
        if _st_ic is not None:
            start_btn.setIcon(_st_ic)
            start_btn.setIconSize(QSize(16, 16))
        start_btn.setToolTip("Начать новый диалог")
        start_btn.setCursor(Qt.PointingHandCursor)
        start_btn.setFixedHeight(40)
        start_btn.clicked.connect(self._new_session)
        self._reg_i18n(start_btn, "home.new_chat", "text")
        hv.addWidget(start_btn)
        hero_box.addLayout(hv)

        qflow = FlowLayout(margin=0, spacing=8)
        for q_lbl, q_key, q_prompt, q_tip in (
            ("⚡ Сводка дня", "home.chip_summary", "Сделай краткую сводку моего дня, активных задач и ближайших напоминаний.", "Быстро получить обзор задач, заметок и напоминаний"),
            ("💻 Состояние ПК", "home.chip_pc", "Проверь загрузку процессора, оперативной памяти и свободное место на диске.", "Проверить ресурсы системы одним кликом"),
            ("👁 Что на экране?", "home.chip_screen", "Посмотри на экран и расскажи, что там сейчас открыто.", "Локальный анализ экрана зрением Ноя"),
            ("📝 План дел", "home.chip_plan", "Помоги составить чёткий план дел на сегодня по приоритетам.", "Быстро спланировать задачи на день"),
        ):
            qb = QPushButton(q_lbl)
            qb.setObjectName("heroChipBtn")
            qb.setCursor(Qt.PointingHandCursor)
            qb.setToolTip(q_tip)
            qb.clicked.connect(lambda _=False, pr=q_prompt: self._quick_ask_prompt(pr))
            self._reg_i18n(qb, q_key, "text")
            qflow.addWidget(qb)
        hero_box.addLayout(qflow)
        cv.addWidget(hero)

        # Проактивная забота Ноя — живой пульс, настроение и 1-клик подсказки
        pro_card = self._card()
        pro_card.setObjectName("proactiveCard")
        pv = QVBoxLayout(pro_card)
        pv.setContentsMargins(18, 13, 18, 13)
        pv.setSpacing(8)
        phead = FlowLayout(margin=0, spacing=8)
        phead.addWidget(self._card_title("Проактивный Ной", "home.proactive_title"))
        self.proactive_mood_chip = QLabel("настроение: спокойное · 82%")
        self.proactive_mood_chip.setObjectName("chip")
        self.proactive_mood_chip.setToolTip("Текущее настроение и уровень энергии компаньона Ноя")
        phead.addWidget(self.proactive_mood_chip)
        self.proactive_budget_chip = QLabel("импульсы: 0/6")
        self.proactive_budget_chip.setObjectName("chip")
        self.proactive_budget_chip.setToolTip("Сколько бережных проактивных подсказок уже было сегодня и дневной лимит")
        phead.addWidget(self.proactive_budget_chip)
        self.proactive_refresh_btn = QPushButton("✦ Предложить сейчас")
        self.proactive_refresh_btn.setObjectName("miniGhost")
        self.proactive_refresh_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_refresh_btn.setFixedHeight(28)
        self.proactive_refresh_btn.setToolTip("Попросить Ноя оценить обстановку и предложить полезный шаг прямо сейчас")
        self.proactive_refresh_btn.clicked.connect(
            lambda: self.bus.send({"type": "companion_life.action", "action": "pulse_now", "force": True})
        )
        self._reg_i18n(self.proactive_refresh_btn, "home.proactive_suggest", "text")
        phead.addWidget(self.proactive_refresh_btn)
        self._proactive_dnd_active = False
        self.proactive_dnd_btn = QPushButton("Пауза 1ч")
        _dnd_ic = _qicon("moon")
        if _dnd_ic is not None:
            self.proactive_dnd_btn.setIcon(_dnd_ic)
            self.proactive_dnd_btn.setIconSize(QSize(13, 13))
        self.proactive_dnd_btn.setObjectName("miniGhost")
        self.proactive_dnd_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_dnd_btn.setFixedHeight(28)
        self.proactive_dnd_btn.setToolTip("Включить бережный тихий режим (без фоновых подсказок) на 60 минут")
        self.proactive_dnd_btn.clicked.connect(self._on_proactive_dnd_clicked)
        self._reg_i18n(self.proactive_dnd_btn, "home.proactive_dnd", "text")
        phead.addWidget(self.proactive_dnd_btn)
        pv.addLayout(phead)

        pbody = QVBoxLayout()
        pbody.setContentsMargins(0, 0, 0, 0)
        pbody.setSpacing(6)
        self.proactive_hint_title = QLabel("Наблюдаю за обстановкой")
        self.proactive_hint_title.setWordWrap(True)
        self.proactive_hint_title.setStyleSheet("font-weight:700; color:#e0f2fe; font-size:13px;")
        self._reg_i18n(self.proactive_hint_title, "home.proactive_idle_t", "text")
        self.proactive_hint_lbl = QLabel("В фоне бережно слежу за нагрузкой ПК, задачами и временем отдыха — вне игр и тихих часов.")
        self.proactive_hint_lbl.setObjectName("statLabel")
        self.proactive_hint_lbl.setWordWrap(True)
        self._reg_i18n(self.proactive_hint_lbl, "home.proactive_idle_d", "text")
        pbody.addWidget(self.proactive_hint_title)
        pbody.addWidget(self.proactive_hint_lbl)
        pacts = FlowLayout(margin=0, spacing=8)
        self.proactive_act_btn = QPushButton("✦ Выполнить")
        self.proactive_act_btn.setObjectName("heroChipBtn")
        self.proactive_act_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_act_btn.setVisible(False)
        self.proactive_act_btn.clicked.connect(self._on_home_proactive_act_clicked)
        self._reg_i18n(self.proactive_act_btn, "home.proactive_act", "text")
        pacts.addWidget(self.proactive_act_btn)
        self.proactive_dismiss_btn = QPushButton("✕ Не сейчас")
        self.proactive_dismiss_btn.setObjectName("miniGhost")
        self.proactive_dismiss_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_dismiss_btn.setFixedHeight(28)
        self.proactive_dismiss_btn.setToolTip("Скрыть текущую подсказку и учесть, чтобы не предлагать подобное лишний раз")
        self.proactive_dismiss_btn.setVisible(False)
        self.proactive_dismiss_btn.clicked.connect(self._on_home_proactive_dismiss_clicked)
        self._reg_i18n(self.proactive_dismiss_btn, "home.proactive_dismiss", "text")
        pacts.addWidget(self.proactive_dismiss_btn)
        pbody.addLayout(pacts)
        pv.addLayout(pbody)
        cv.addWidget(pro_card)

        # 4 карточки статистики (v0.9.2: перестраиваются 4-в-ряд / 2×2, не прячутся)
        self._stat_grid = QGridLayout()
        self._stat_grid.setSpacing(12)
        self.card_dialogs, self.val_dialogs = self._stat_card("chat", "диалогов", self.PAGE_CHAT, "home.stat_dialogs")
        self.card_messages, self.val_messages = self._stat_card("inbox", "сообщений", self.PAGE_MEMORY, "home.stat_messages")
        self.card_reminders, self.val_reminders = self._stat_card("clock", "напоминаний", self.PAGE_REMIND, "home.stat_reminders")
        self.card_actions, self.val_actions = self._stat_card("zap", "умений", self.PAGE_ACTIONS, "home.stat_actions")
        self._stat_cards = [self.card_dialogs, self.card_messages,
                            self.card_reminders, self.card_actions]
        for col, card in enumerate(self._stat_cards):
            self._stat_grid.addWidget(card, 0, col)
        self._stat_wide = None
        cv.addLayout(self._stat_grid)

        # память + система (v0.9.3: сетка — на узком окне карточки
        # встают стопкой, а не обрезаются)
        row2 = QGridLayout()
        row2.setSpacing(12)
        row2.setProperty("cols", 2)
        self._row2_grid = row2
        mem_card = self._clickable(self._card(), self.PAGE_MEMORY)
        mv = QVBoxLayout(mem_card)
        mv.setContentsMargins(16, 14, 16, 14)
        mv.setSpacing(4)
        mv.addWidget(self._card_title("Память"))
        mh = QHBoxLayout()
        mchip = QLabel()
        mchip.setObjectName("iconChip")
        _mic = _qicon("brain")
        if _mic is not None:
            mchip.setPixmap(_mic.pixmap(22, 22))
        else:
            mchip.setText("B")
        mchip.setFixedSize(40, 40)
        mchip.setAlignment(Qt.AlignCenter)
        mh.addWidget(mchip)
        mcol = QVBoxLayout()
        mcol.setSpacing(0)
        self.val_memory = QLabel("0")
        self.val_memory.setObjectName("statValue")
        self.mem_label = QLabel("записей · 0 смен экрана")
        self.mem_label.setObjectName("statLabel")
        self.mem_label.setWordWrap(True)
        mcol.addWidget(self.val_memory)
        mcol.addWidget(self.mem_label)
        mh.addLayout(mcol, 1)
        mv.addLayout(mh)
        row2.addWidget(mem_card, 0, 0)

        sys_card = self._clickable(self._card(), self.PAGE_SETTINGS)
        sv = QVBoxLayout(sys_card)
        sv.setContentsMargins(16, 14, 16, 14)
        sv.setSpacing(6)
        sv.addWidget(self._card_title("Система"))
        # v0.9.3: FlowLayout — блоки CPU/RAM/аптайм переносятся, минимум
        # ширины карточки становится маленьким (раньше строка требовала ~390px
        # и обрезалась на узком окне)
        srow = FlowLayout(spacing=14)

        def sys_block(chip_text: str, value_text: str, caption: str, icon_name: str = ""):
            chip = QLabel()
            chip.setObjectName("iconChip")
            _sic = _qicon(icon_name) if icon_name else None
            if _sic is not None:
                chip.setPixmap(_sic.pixmap(20, 20))
            else:
                chip.setText(chip_text)
            chip.setFixedSize(40, 40)
            chip.setAlignment(Qt.AlignCenter)
            srow.addWidget(chip)
            colv = QVBoxLayout()
            colv.setSpacing(0)
            val = QLabel(value_text)
            val.setObjectName("statValue")
            cap2 = QLabel(caption)
            cap2.setObjectName("statLabel")
            colv.addWidget(val)
            colv.addWidget(cap2)
            srow.addLayout(colv)
            return val

        self.sys_cpu = sys_block("⚙", "0%", "CPU", "settings")
        self.sys_uptime = sys_block("◷", "0 ч", "аптайм", "clock")
        sv.addLayout(srow)
        self.sys_ram_lab = QLabel("RAM: —")
        self.sys_ram_lab.setObjectName("statLabel")
        self.sys_ram_lab.setWordWrap(True)
        self.sys_ram_lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        sv.addWidget(self.sys_ram_lab)
        self.sys_gpu_lab = QLabel("GPU: проверяю…")
        self.sys_gpu_lab.setObjectName("statLabel")
        self.sys_gpu_lab.setWordWrap(True)
        sv.addWidget(self.sys_gpu_lab)
        self.sys_disk_lab = QLabel("Диск: проверяю…")
        self.sys_disk_lab.setObjectName("statLabel")
        self.sys_disk_lab.setWordWrap(True)
        sv.addWidget(self.sys_disk_lab)
        self.sys_mood_lab = QLabel("Система работает ровно — ресурсов с запасом.")
        self.sys_mood_lab.setObjectName("sysLine")
        self.sys_mood_lab.setWordWrap(True)
        sv.addWidget(self.sys_mood_lab)
        scl_row = QHBoxLayout()
        scl_row.setContentsMargins(0, 2, 0, 0)
        scl_row.setSpacing(6)
        self.sys_cleanup_lab = QLabel("Временные: не проверялись")
        self.sys_cleanup_lab.setObjectName("statLabel")
        self.sys_cleanup_lab.setWordWrap(True)
        self.sys_cleanup_lab.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.btn_home_cleanup = QPushButton("Проверить")
        self.btn_home_cleanup.setObjectName("miniGhost")
        self.btn_home_cleanup.setCursor(Qt.PointingHandCursor)
        self.btn_home_cleanup.setFixedHeight(26)
        self.btn_home_cleanup.setToolTip("Подсчитать размер временных файлов и crash-логов (ничего не удаляет)")
        self.btn_home_cleanup.clicked.connect(self._home_cleanup_clicked)
        scl_row.addWidget(self.sys_cleanup_lab, 1)
        scl_row.addWidget(self.btn_home_cleanup, 0, Qt.AlignTop)
        sv.addLayout(scl_row)
        sv.addStretch(1)
        row2.addWidget(sys_card, 0, 1)
        self._row2_cards = [mem_card, sys_card]
        cv.addLayout(row2)

        # зрение
        vis_card = self._clickable(self._card(), self.PAGE_SETTINGS)
        vh = QHBoxLayout(vis_card)
        vh.setContentsMargins(16, 14, 16, 14)
        vh.setSpacing(12)
        vchip = QLabel()
        vchip.setObjectName("iconChip")
        _vic = _qicon("eye")
        if _vic is not None:
            vchip.setPixmap(_vic.pixmap(26, 26))
        else:
            vchip.setText("E")
        vchip.setFixedSize(38, 38)
        vchip.setAlignment(Qt.AlignCenter)
        vh.addWidget(vchip)
        vcol = QVBoxLayout()
        vcol.setSpacing(1)
        self.vision_state = QLabel("Зрение подключается…")
        self.vision_state.setObjectName("heroSub")
        self.vision_state.setWordWrap(True)
        self.vision_state.setStyleSheet("font-weight:700; color:#ffffff;")
        vdesc = QLabel("Включите — и можно спросить «что тут на экране?» в любой момент. Всё распознаётся локально.")
        vdesc.setObjectName("statLabel")
        vdesc.setWordWrap(True)
        vcol.addWidget(self.vision_state)
        vcol.addWidget(vdesc)
        vh.addLayout(vcol, 1)
        self.vision_toggle = QPushButton("Вкл")
        self.vision_toggle.setObjectName("ghost")
        self.vision_toggle.setToolTip("Включить/выключить зрение — Ной будет посматривать на экран и сможет ответить на вопрос «что тут на экране?»")
        self.vision_toggle.setCursor(Qt.PointingHandCursor)
        self.vision_toggle.setFixedWidth(78)
        self.vision_toggle.clicked.connect(self._toggle_vision)
        vh.addWidget(self.vision_toggle)
        cv.addWidget(vis_card)

        # что Ной знает
        know_card = self._clickable(self._card(), self.PAGE_MEMORY)
        kv = QVBoxLayout(know_card)
        kv.setContentsMargins(16, 14, 16, 14)
        kv.setSpacing(8)
        khead = FlowLayout(spacing=8)
        khead.addWidget(self._card_title("Что Ной о тебе знает"))
        edit_btn = QPushButton("Изменить  →")
        edit_btn.setObjectName("miniGhost")
        edit_btn.setCursor(Qt.PointingHandCursor)
        edit_btn.setFixedHeight(30)
        edit_btn.clicked.connect(lambda: self._switch_page(self.PAGE_MEMORY))
        khead.addWidget(edit_btn)
        kv.addLayout(khead)
        self.know_chips = FlowLayout(spacing=8)
        self._update_know_chips()
        kv.addLayout(self.know_chips)
        cv.addWidget(know_card)

        # Блок 1: живые виджеты Командного центра (Медиа / Задачи & Заметки / Погода)
        hw_grid = QGridLayout()
        hw_grid.setSpacing(12)
        hw_grid.setProperty("cols", 3)
        self._home_widgets_grid = hw_grid

        media_card = self._card()
        mdv = QVBoxLayout(media_card)
        mdv.setContentsMargins(16, 14, 16, 14)
        mdv.setSpacing(6)
        mhead = QHBoxLayout()
        mhead.addWidget(self._card_title("Сейчас играет"))
        mhead.addStretch(1)
        self.btn_home_media_refresh = QPushButton()
        _mr_ic = _qicon("refresh")
        if _mr_ic is not None:
            self.btn_home_media_refresh.setIcon(_mr_ic)
            self.btn_home_media_refresh.setIconSize(QSize(13, 13))
        else:
            self.btn_home_media_refresh.setText("↻")
        self.btn_home_media_refresh.setObjectName("miniGhost")
        self.btn_home_media_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_home_media_refresh.setFixedSize(28, 26)
        self.btn_home_media_refresh.setToolTip("Обновить статус плеера")
        self.btn_home_media_refresh.clicked.connect(
            lambda: self.bus.send({"type": "home.action", "action": "media", "force": True}))
        mhead.addWidget(self.btn_home_media_refresh)
        mdv.addLayout(mhead)
        self.home_media_title = QLabel("Сейчас ничего не играет")
        self.home_media_title.setObjectName("sysLine")
        self.home_media_title.setWordWrap(True)
        self.home_media_title.setStyleSheet("font-weight:700; color:#f1f5f9;")
        mdv.addWidget(self.home_media_title)
        self.home_media_meta = QLabel("Системный медиа-контроль готов")
        self.home_media_meta.setObjectName("statLabel")
        self.home_media_meta.setWordWrap(True)
        mdv.addWidget(self.home_media_meta, 1)
        mctrl = QHBoxLayout()
        mctrl.setSpacing(6)
        self.btn_home_media_prev = QPushButton()
        _prv_ic = _qicon("skip-back")
        if _prv_ic is not None:
            self.btn_home_media_prev.setIcon(_prv_ic)
            self.btn_home_media_prev.setIconSize(QSize(13, 13))
        else:
            self.btn_home_media_prev.setText("<<")
        self.btn_home_media_play = QPushButton("Пауза / Старт")
        _pl_ic = _qicon("play")
        if _pl_ic is not None:
            self.btn_home_media_play.setIcon(_pl_ic)
            self.btn_home_media_play.setIconSize(QSize(13, 13))
        self.btn_home_media_next = QPushButton()
        _nxt_ic = _qicon("skip-next")
        if _nxt_ic is not None:
            self.btn_home_media_next.setIcon(_nxt_ic)
            self.btn_home_media_next.setIconSize(QSize(13, 13))
        else:
            self.btn_home_media_next.setText(">>")
        for mb, cmd in (
            (self.btn_home_media_prev, "prev"),
            (self.btn_home_media_play, "play_pause"),
            (self.btn_home_media_next, "next"),
        ):
            mb.setObjectName("miniGhost")
            mb.setCursor(Qt.PointingHandCursor)
            mb.setFixedHeight(28)
            if mb is not self.btn_home_media_play:
                mb.setFixedWidth(34)
                mb.setStyleSheet("padding: 0px;")
            mb.clicked.connect(
                lambda _chk=False, c=cmd: self.bus.send({"type": "home.action", "action": "media", "command": c}))
        mctrl.addWidget(self.btn_home_media_prev)
        mctrl.addWidget(self.btn_home_media_play, 1)
        mctrl.addWidget(self.btn_home_media_next)
        mdv.addLayout(mctrl)
        hw_grid.addWidget(media_card, 0, 0)

        tasks_card = self._card()
        tkv = QVBoxLayout(tasks_card)
        tkv.setContentsMargins(16, 14, 16, 14)
        tkv.setSpacing(6)
        thead = QHBoxLayout()
        thead.setSpacing(6)
        thead.addWidget(self._card_title("Задачи"))
        self.home_tasks_badge = QLabel("0 из 0")
        self.home_tasks_badge.setObjectName("chip")
        thead.addWidget(self.home_tasks_badge)
        thead.addStretch(1)
        self.btn_hw_tab_tasks = QPushButton("Список")
        self.btn_hw_tab_notes = QPushButton("Заметки")
        self.btn_hw_tab_parked = QPushButton("Отложено")
        for tb, mode_k in (
            (self.btn_hw_tab_tasks, "tasks"),
            (self.btn_hw_tab_notes, "notes"),
            (self.btn_hw_tab_parked, "parked"),
        ):
            tb.setObjectName("miniGhost")
            tb.setCheckable(True)
            tb.setCursor(Qt.PointingHandCursor)
            tb.setFixedHeight(26)
            tb.clicked.connect(lambda _chk=False, mk=mode_k: self._home_widgets_switch_mode(mk))
            thead.addWidget(tb)
        self.btn_hw_tab_tasks.setChecked(True)
        tkv.addLayout(thead)

        tinp = QHBoxLayout()
        tinp.setSpacing(6)
        self.home_task_input = QLineEdit()
        self.home_task_input.setMinimumWidth(0)
        self.home_task_input.setPlaceholderText("Новая задача…")
        self.home_task_input.returnPressed.connect(self._home_widgets_submit)
        self.btn_home_task_add = QPushButton()
        _ta_ic = _qicon("plus")
        if _ta_ic is not None:
            self.btn_home_task_add.setIcon(_ta_ic)
            self.btn_home_task_add.setIconSize(QSize(14, 14))
        else:
            self.btn_home_task_add.setText("+")
        self.btn_home_task_add.setObjectName("miniGhost")
        self.btn_home_task_add.setCursor(Qt.PointingHandCursor)
        self.btn_home_task_add.setFixedSize(30, 28)
        self.btn_home_task_add.setStyleSheet("padding: 0px;")
        self.btn_home_task_add.clicked.connect(self._home_widgets_submit)
        self.btn_home_task_clear = QPushButton("Очист.")
        self.btn_home_task_clear.setObjectName("miniGhost")
        self.btn_home_task_clear.setCursor(Qt.PointingHandCursor)
        self.btn_home_task_clear.setFixedHeight(28)
        self.btn_home_task_clear.setToolTip("Убрать выполненные задачи")
        self.btn_home_task_clear.clicked.connect(self._home_widgets_clear_done)
        tinp.addWidget(self.home_task_input, 1)
        tinp.addWidget(self.btn_home_task_add)
        tinp.addWidget(self.btn_home_task_clear)
        tkv.addLayout(tinp)

        self.home_widgets_list_layout = QVBoxLayout()
        self.home_widgets_list_layout.setContentsMargins(0, 2, 0, 0)
        self.home_widgets_list_layout.setSpacing(4)
        self.home_widgets_empty_lab = QLabel("Пока пусто — добавьте задачу или заметку.")
        self.home_widgets_empty_lab.setObjectName("statLabel")
        self.home_widgets_empty_lab.setWordWrap(True)
        self.home_widgets_list_layout.addWidget(self.home_widgets_empty_lab)
        tkv.addLayout(self.home_widgets_list_layout)
        tkv.addStretch(1)
        hw_grid.addWidget(tasks_card, 0, 1)

        weather_card = self._card()
        wv = QVBoxLayout(weather_card)
        wv.setContentsMargins(16, 14, 16, 14)
        wv.setSpacing(6)
        whead = QHBoxLayout()
        whead.addWidget(self._card_title("Погода"))
        whead.addStretch(1)
        self.btn_home_weather_refresh = QPushButton()
        _wr_ic = _qicon("refresh")
        if _wr_ic is not None:
            self.btn_home_weather_refresh.setIcon(_wr_ic)
            self.btn_home_weather_refresh.setIconSize(QSize(13, 13))
        else:
            self.btn_home_weather_refresh.setText("↻")
        self.btn_home_weather_refresh.setObjectName("miniGhost")
        self.btn_home_weather_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_home_weather_refresh.setFixedSize(28, 26)
        self.btn_home_weather_refresh.setToolTip("Запросить погоду для выбранного города")
        self.btn_home_weather_refresh.clicked.connect(self._home_weather_refresh)
        whead.addWidget(self.btn_home_weather_refresh)
        wv.addLayout(whead)
        self.home_weather_city = QLineEdit()
        self.home_weather_city.setMinimumWidth(0)
        self.home_weather_city.setPlaceholderText("Город (например, Москва)")
        _w_prof = self.cfg.get("profiles", {}) or {}
        _w_act = str(_w_prof.get("active") or "default")
        _w_city = str(((_w_prof.get("data") or {}).get(_w_act, {}) or {}).get("user_city")
                      or self.cfg.get("user_city") or "").strip()
        if _w_city:
            self.home_weather_city.setText(_w_city)
        self.home_weather_city.returnPressed.connect(self._home_weather_refresh)
        wv.addWidget(self.home_weather_city)
        self.home_weather_lab = QLabel("Укажите город или нажмите ↻ для прогноза.")
        self.home_weather_lab.setObjectName("sysLine")
        self.home_weather_lab.setWordWrap(True)
        self.home_weather_lab.setAlignment(Qt.AlignTop)
        wv.addWidget(self.home_weather_lab, 1)
        hw_grid.addWidget(weather_card, 0, 2)

        self._home_widgets_cards = [media_card, tasks_card, weather_card]
        for hwc in self._home_widgets_cards:
            hwc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        cv.addLayout(hw_grid)

        # 2х2: диалоги / напоминания / действия / дорожная карта
        # (v0.9.3: перестраивается 2×2 ↔ стопка по свободному месту)
        grid2 = QGridLayout()
        grid2.setSpacing(12)
        grid2.setProperty("cols", 2)
        self._grid2 = grid2
        d_card = self._clickable(self._card(), self.PAGE_CHAT)
        dv = QVBoxLayout(d_card)
        dv.setContentsMargins(16, 14, 16, 14)
        dv.setSpacing(6)
        dhead = QHBoxLayout()
        dhead.addWidget(self._card_title("Диалоги"))
        dhead.addStretch(1)
        all_btn = QPushButton("Все  →")
        all_btn.setObjectName("miniGhost")
        all_btn.setCursor(Qt.PointingHandCursor)
        all_btn.setFixedHeight(28)
        all_btn.clicked.connect(lambda: self._switch_page(self.PAGE_CHAT))
        dhead.addWidget(all_btn)
        dv.addLayout(dhead)
        self.home_recent = QListWidget()
        self.home_recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.home_recent.setTextElideMode(Qt.ElideRight)
        self.home_recent.itemClicked.connect(self._on_recent_clicked)
        dv.addWidget(self.home_recent, 1)
        grid2.addWidget(d_card, 0, 0)

        r_card = self._clickable(self._card(), self.PAGE_REMIND)
        rv2 = QVBoxLayout(r_card)
        rv2.setContentsMargins(16, 14, 16, 14)
        rv2.setSpacing(6)
        rhead = QHBoxLayout()
        rhead.addWidget(self._card_title("Напоминания"))
        rhead.addStretch(1)
        self.btn_home_rem_done = QPushButton("✓ Выполнено")
        self.btn_home_rem_done.setObjectName("miniGhost")
        self.btn_home_rem_done.setCursor(Qt.PointingHandCursor)
        self.btn_home_rem_done.setFixedHeight(26)
        self.btn_home_rem_done.setToolTip("Отметить ближайшее напоминание выполненным")
        self.btn_home_rem_done.clicked.connect(self._home_reminder_done_clicked)
        self.btn_home_rem_done.hide()
        rhead.addWidget(self.btn_home_rem_done)
        rv2.addLayout(rhead)
        self.home_remind = QLabel("Пока ничего не запланировано.")
        self.home_remind.setObjectName("sysLine")
        self.home_remind.setWordWrap(True)
        self.home_remind.setAlignment(Qt.AlignTop)
        rv2.addWidget(self.home_remind, 1)
        grid2.addWidget(r_card, 0, 1)

        a_card = self._clickable(self._card(), self.PAGE_LOG)
        av2 = QVBoxLayout(a_card)
        av2.setContentsMargins(16, 14, 16, 14)
        av2.setSpacing(6)
        ahead = QHBoxLayout()
        ahead.addWidget(self._card_title("Действия"))
        ahead.addStretch(1)
        aj = QPushButton("Журнал  →")
        aj.setObjectName("miniGhost")
        aj.setCursor(Qt.PointingHandCursor)
        aj.setFixedHeight(28)
        aj.clicked.connect(lambda: self._switch_page(self.PAGE_LOG))
        ahead.addWidget(aj)
        av2.addLayout(ahead)
        self.home_log = QLabel("—")
        self.home_log.setObjectName("miniLog")
        self.home_log.setWordWrap(True)
        self.home_log.setAlignment(Qt.AlignTop)
        av2.addWidget(self.home_log, 1)
        grid2.addWidget(a_card, 1, 0)

        rd_card = self._clickable(self._card(), self.PAGE_MIND)
        rdv = QVBoxLayout(rd_card)
        rdv.setContentsMargins(16, 14, 16, 14)
        rdv.setSpacing(6)
        rdv.addWidget(self._card_title("Дорожная карта"))
        self.home_road = QLabel(
            f"✓ v{__version__} · Голос (TTS/STT) и живой 3D-аватар VRM/GLB\n"
            "✓ Надзиратель — белый список сети, socket-guard и DLP\n"
            "✓ Разум и Саморазвитие — граф знаний, пул агентов, песочница\n"
            "• Умения — Плагины, Офис, Студия, Приложения, Мобильный пульт")
        self.home_road.setObjectName("sysLine")
        self.home_road.setWordWrap(True)
        self.home_road.setAlignment(Qt.AlignTop)
        rdv.addWidget(self.home_road, 1)
        grid2.addWidget(rd_card, 1, 1)
        grid2.setRowStretch(0, 1)
        grid2.setRowStretch(1, 1)
        self._grid2_cards = [d_card, r_card, a_card, rd_card]
        self._home_tiles = {
            "dialogs": self.card_dialogs,
            "messages": self.card_messages,
            "reminders": self.card_reminders,
            "actions": self.card_actions,
            "memory": mem_card,
            "system": sys_card,
            "vision": vis_card,
            "knowledge": know_card,
            "recent_dialogs": d_card,
            "recent_reminders": r_card,
            "recent_actions": a_card,
            "roadmap": rd_card,
        }
        cv.addLayout(grid2, 1)

        scroll.setWidget(content)
        scroll.setMinimumWidth(280)
        self._home_left = scroll
        outer.addWidget(scroll, 1)

        # ---------------- правая колонка (в прокрутке: на низком окне
        # кнопки «Быстрые действия» не сжимаются и не обрезаются)
        right_scroll = _AdaptiveScrollArea()
        right_scroll.setMinimumWidth(274)
        right_scroll.setMaximumWidth(356)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 2, 0)
        rv.setSpacing(12)

        st_card = self._card()
        stv = QVBoxLayout(st_card)
        stv.setContentsMargins(16, 14, 16, 14)
        stv.setSpacing(8)
        stv.addWidget(self._card_title("Состояние"))
        self.rc_state = QLabel("● Ной в сети")
        self.rc_state.setObjectName("sysLine")
        self.rc_state.setStyleSheet("color:#34d399; font-weight:600;")
        stv.addWidget(self.rc_state)
        self.rc_cpu_bar = QProgressBar()
        self.rc_cpu_bar.setTextVisible(False)   # проценты — в подписи рядом, не в полосе
        self.rc_cpu_lab = QLabel("CPU  0%")
        self.rc_cpu_lab.setObjectName("sysLine")
        self.rc_ram_bar = QProgressBar()
        self.rc_ram_bar.setTextVisible(False)   # иначе цифра рисуется внутри 10px полосы и режется
        self.rc_ram_lab = QLabel("RAM")
        self.rc_ram_lab.setObjectName("sysLine")
        for wdg in (self.rc_cpu_lab, self.rc_cpu_bar, self.rc_ram_lab, self.rc_ram_bar):
            stv.addWidget(wdg)
        rv.addWidget(st_card)

        qa_card = self._card()
        qav = QVBoxLayout(qa_card)
        qav.setContentsMargins(16, 14, 16, 14)
        qav.setSpacing(8)
        qav.addWidget(self._card_title("Быстрые действия", "home.quick_actions"))
        qgrid = QGridLayout()
        qgrid.setSpacing(8)
        quick = (("chat", "Новый чат", self._new_session),
                 ("camera", "Скриншот", lambda: self.bus.send({"type": "quick.run", "name": "take_screenshot"})),
                 ("eye", "Зрение", self._toggle_vision),
                 ("lock", "Блокировка", lambda: self.bus.send({"type": "quick.run", "name": "lock_screen"})),
                 ("moon", "Сон", self._sleep_confirm),
                 ("globe", "Браузер", lambda: self.bus.send({"type": "quick.run", "name": "start_program", "args": {"program": "браузер"}})),
                 ("refresh", "n8n потоки", lambda: self.bus.send({"type": "quick.run", "name": "n8n", "args": {"action": "workflows"}})),
                 ("search", "Вакансии", lambda: self.bus.send({"type": "quick.run", "name": "job_search", "args": {"action": "status"}})),
                 ("shield", "Здоровье", lambda: self.bus.send({"type": "quick.run", "name": "cleanup_status"})),
                 ("journal", "Журнал", lambda: self._switch_page(self.PAGE_LOG)),
                 ("translate", "Перевод", lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))),
                 ("dictate", "Диктовка", lambda: self._dictate_clicked("active_window")),
                 ("code", "Создать код", lambda: self._switch_page(self.PAGE_APPGEN)),
                 ("sparkle", "Студия", lambda: self._switch_page(self.PAGE_STUDIO)))
        for i, (icon, label, cb) in enumerate(quick):
            b = QPushButton(label)
            b.setObjectName("chipBtn")
            b.setMinimumHeight(34)
            b.setCursor(Qt.PointingHandCursor)
            _ic = _qicon(icon)
            if _ic is not None:
                b.setIcon(_ic)
                b.setIconSize(QSize(15, 15))
            b.clicked.connect(cb)
            qgrid.addWidget(b, i // 2, i % 2)
        qav.addLayout(qgrid)
        self.home_quick_out = QLabel("")
        self.home_quick_out.setTextFormat(Qt.PlainText)
        self.home_quick_out.setObjectName("miniLog")
        self.home_quick_out.setWordWrap(True)
        self.home_quick_out.hide()
        qav.addWidget(self.home_quick_out)
        rv.addWidget(qa_card)

        rec_card = self._card()
        recv = QVBoxLayout(rec_card)
        recv.setContentsMargins(16, 14, 16, 14)
        recv.setSpacing(6)
        recv.addWidget(self._card_title("Недавние диалоги", "home.recent_chats"))
        self.recent_list = QListWidget()
        self.recent_list.setMinimumHeight(110)
        self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.setTextElideMode(Qt.ElideRight)
        self.recent_list.itemClicked.connect(self._on_recent_clicked)
        recv.addWidget(self.recent_list, 1)
        rv.addWidget(rec_card, 1)

        right_scroll.setWidget(right)
        outer.addWidget(right_scroll)   # ширина плавает 240–300, сама не прячется
        self._home_right = right_scroll
        return w

    def _update_know_chips(self) -> None:
        # noah-fix-295-unbound: значения по умолчанию — при пустом профиле
        # функция падала: UnboundLocalError: local variable 'name'
        name = ""
        # v0.9.3: чипы ПЕРЕИСПОЛЬЗУЮТСЯ (setText вместо deleteLater+создание):
        # раньше свежесозданные QLabel до активации раскладки рисовались
        # дефолтными 640×480 — стопка полупрозрачных плашек заливала карточку
        olds: list[QLabel] = []
        while self.know_chips.count():
            item = self.know_chips.takeAt(0)
            widget = item.widget()
            if widget:
                w = widget  # теперь тип уже известен как QLabel (не None)
                w.hide()
                olds.append(w)
        name = (self.cfg.get("profiles", {}).get("data", {}).get(
            self._profile_v, {}).get("user_name", "").strip()
            or self.cfg.get("user_name", "").strip())
        st = getattr(self, "_stats_cache", {}) or {}
        prefs_n = len(self._prefs_cache)
        chips = [f"Профиль: {self._profile_v}",
                 f"Имя: {name or 'не сказано'}",
                 f"Мозг: {self._brain_name}",
                 f"Зрение: {'вкл' if self._ss_watching_val else 'выкл'}",
                 f"Вкусов: {prefs_n}",
                 f"Контактов: {st.get('contacts_count', 0)}",
                 f"Навыков: {st.get('skills_count', 0)}",
                 f"Проектов: {st.get('projects_count', 0)}",
                 f"В индексе: {st.get('files_indexed', 0)}"]
        for text in chips:
            if olds:
                lab = olds.pop(0)
                lab.setText(text)
                self.know_chips.addWidget(lab)
                lab.show()
            else:
                lab = QLabel(text)
                lab.setObjectName("chip")
                self.know_chips.addWidget(lab)
        for w in olds:
            w.deleteLater()
        # немедленная активация раскладки карточки — без вспышки старой геометрии
        pw = self.know_chips.parentWidget()
        if pw is not None and pw.layout() is not None:
            pw.layout().activate()
        # (FlowLayout — растяжка не нужна, чипы переносятся сами)

    def _toggle_vision(self) -> None:
        cfg = cfgmod.load()
        ss = cfg.setdefault("screensense", {})
        ss["enabled"] = not bool(ss.get("enabled", True))
        cfgmod.save(cfg)
        self.bus.send({"type": "config.updated"})
        self.vision_state.setText("Переключаю зрение…")
        QTimer.singleShot(500, lambda: self.bus.send({"type": "stats.get"}))
        QTimer.singleShot(1200, lambda: self.bus.send({"type": "stats.get"}))

    def _sleep_confirm(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Сон компьютера")
        box.setIcon(QMessageBox.Question)
        box.setText("Усыпить компьютер сейчас?")
        yes = box.addButton("Усыпить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "quick.run", "name": "sleep_pc"})

    def _sensor_tick(self) -> None:
        """v0.30.2: короткий опрос CPU — пропускаем при скрытом окне для экономии idle CPU."""
        try:
            if not self.isVisible() or self.isMinimized():
                return
            self._cpu_last = psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def _update_sensors(self) -> None:
        """v0.30.1: сенсоры нагрузки (CPU/RAM/аптайм) обновляются ВСЕГДА,
        независимо от текущей страницы. Раньше _refresh_home ранним
        возвратом на PAGE_HOME пропускал обновление на других страницах —
        датчик показывал 0%/—, хотя система отаботка шла Normal.

        v0.30.2: CPU берём из _cpu_last (обновлённого таймером 500 мс),
        а не из прямого вызова cpu_percent — окно дельты короткое.
        """
        try:
            cpu = self._cpu_last if hasattr(self, "_cpu_last") else 0.0
            if cpu <= 0.0:
                cpu = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            self.rc_cpu_bar.setValue(int(cpu))
            self.rc_cpu_lab.setText(f"CPU  {cpu:.0f}%")
            self.rc_ram_bar.setValue(int(mem.percent))
            _used_g = mem.used / (2**30)
            _tot_g = mem.total / (2**30)
            self.rc_ram_lab.setText(
                f"RAM  {mem.percent:.0f}% · {_used_g:.1f} из {_tot_g:.1f} ГБ")
            self.sys_cpu.setText(f"{cpu:.0f}%")
            self.sys_ram_lab.setText(f"{_used_g:.1f}/{_tot_g:.1f} ГБ")
            disk_seq = int(getattr(self, "_sensor_disk_seq", 0))
            self._sensor_disk_seq = (disk_seq + 1) % 5
            if disk_seq == 0:
                try:
                    import shutil as _sh
                    du = _sh.disk_usage(os.path.abspath(os.sep))
                    if hasattr(self, "sys_disk_lab"):
                        free_g = du.free / (1024 ** 3)
                        tot_g = du.total / (1024 ** 3)
                        self.sys_disk_lab.setText(f"Диск: свободно {free_g:.0f} из {tot_g:.0f} ГБ")
                except Exception:
                    pass
            try:
                up = time.time() - psutil.boot_time()
                self.sys_uptime.setText(f"{up / 3600:.1f} ч")
            except Exception:
                pass
            if self.island is not None and not getattr(self.island, "_user_hidden", False):
                try:
                    self.island.model.set_system_hint(f"CPU {cpu:.0f}% · {time.strftime('%H:%M')}")
                    if getattr(self.island, "_expanded", False) and str(getattr(self.island.model, "active_tab", "")) == "stats":
                        try:
                            from noah.island_tools import get_telemetry_sampler
                            tel = get_telemetry_sampler().sample(include_gpu=True, include_disk=True)
                            self.island.model.set_telemetry(tel)
                        except Exception:
                            pass
                    self.island.refresh_display()
                except Exception:
                    pass
        except Exception:
            pass

    def _boot_tick(self, step: str = "") -> None:
        """v0.30.1: отсчёт стартовой загрузки — каждый ответ ядра на
        начальный запрос приближает готовность. Потом полоска закрывается.
        """
        if self._boot_done or self._boot_pending <= 0:
            return
        self._boot_pending -= 1
        frac = 1.0 - self._boot_pending / 4.0
        self._dl_emit("progress", p=frac,
                      note=f"Данные ядра: {'%d/4' % (4 - self._boot_pending)}"
                           if step else "")
        if self._boot_pending <= 0:
            self._boot_done = True
            self._dl_emit("done", note="Готов — данные Ной подняты.")
            QTimer.singleShot(800, self._maybe_start_autoprovision)

    def _boot_force_done(self) -> None:
        """v0.30.1: таймаут стартового бара — ядро не ответило за 15 с."""
        if self._boot_done:
            return
        self._boot_pending = 0
        self._boot_done = True
        self._dl_emit("error", note="Ядро не ответило на стартовый запрос — "
                     "проверяйте, запущена ли служба Ной.")

    def _refresh_home(self) -> None:
        # сенсоры нагрузки — ВСЕГДА (независимо от страницы, см. #8)
        self._update_sensors()
        if not self.isVisible() or self.stack.currentIndex() != self.PAGE_HOME:
            return
        self.bus.send({"type": "stats.get"})
        self.bus.send({"type": "home.action", "action": "snapshot"})

    def _home_widgets_switch_mode(self, mode: str) -> None:
        self._home_widgets_mode = mode if mode in ("tasks", "notes", "parked") else "tasks"
        if hasattr(self, "btn_hw_tab_tasks"):
            self.btn_hw_tab_tasks.setChecked(self._home_widgets_mode == "tasks")
        if hasattr(self, "btn_hw_tab_notes"):
            self.btn_hw_tab_notes.setChecked(self._home_widgets_mode == "notes")
        if hasattr(self, "btn_hw_tab_parked"):
            self.btn_hw_tab_parked.setChecked(self._home_widgets_mode == "parked")
        if hasattr(self, "home_task_input"):
            _phs = {
                "tasks": "Новая задача…",
                "notes": "Новая заметка или покупка…",
                "parked": "Отложить задачу (Park & Resume)…",
            }
            self.home_task_input.setPlaceholderText(_phs[self._home_widgets_mode])
        if hasattr(self, "btn_home_task_clear"):
            self.btn_home_task_clear.setVisible(self._home_widgets_mode == "tasks")
        self._render_home_widgets_list()

    def _home_widgets_submit(self) -> None:
        if not hasattr(self, "home_task_input"):
            return
        txt = self.home_task_input.text().strip()
        if not txt:
            return
        self.home_task_input.clear()
        if self._home_widgets_mode == "notes":
            self.bus.send({"type": "home.action", "action": "note_add", "text": txt})
        elif self._home_widgets_mode == "parked":
            self.bus.send({"type": "home.action", "action": "park_task", "title": txt})
        else:
            self.bus.send({"type": "home.action", "action": "task_add", "title": txt})

    def _home_widgets_clear_done(self) -> None:
        self.bus.send({"type": "home.action", "action": "tasks_clear_done"})

    def _home_weather_refresh(self) -> None:
        city = self.home_weather_city.text().strip() if hasattr(self, "home_weather_city") else ""
        if hasattr(self, "home_weather_lab"):
            self.home_weather_lab.setText("Обновляю погоду…")
        self.bus.send({"type": "home.action", "action": "weather", "city": city, "force": True})

    def _home_cleanup_clicked(self) -> None:
        if hasattr(self, "sys_cleanup_lab"):
            self.sys_cleanup_lab.setText("Проверяю временные папки…")
        self.bus.send({"type": "home.action", "action": "cleanup_scan"})

    def _home_reminder_done_clicked(self) -> None:
        items = sorted(self._reminders_cache or [], key=lambda r: float(r.get("due_ts") or 0.0))
        if not items:
            return
        rid = items[0].get("id")
        if rid is not None:
            self.bus.send({"type": "home.action", "action": "reminder_done", "id": int(rid)})

    def _render_home_widgets_list(self) -> None:
        lay = getattr(self, "home_widgets_list_layout", None)
        if lay is None:
            return
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        cache = getattr(self, "_home_widgets_cache", {}) or {}
        if hasattr(self, "home_tasks_badge"):
            self.home_tasks_badge.setText(str(cache.get("tasks_summary") or "0 из 0"))

        mode = getattr(self, "_home_widgets_mode", "tasks")
        if mode == "parked":
            items = list(cache.get("parked") or [])
            if not items:
                lbl = QLabel("Отложенных задач пока нет — добавьте выше (Park & Resume).")
                lbl.setObjectName("statLabel")
                lbl.setWordWrap(True)
                lay.addWidget(lbl)
                return
            for entry in items[:6]:
                eid = str(entry.get("id") or "")
                title = str(entry.get("title") or "")
                st = str(entry.get("status") or "parked")
                row_w = QWidget()
                row_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
                rh = QHBoxLayout(row_w)
                rh.setContentsMargins(0, 0, 0, 0)
                rh.setSpacing(6)
                lbl = QLabel(("✓ " if st == "resumed" else "⏸ ") + title)
                lbl.setTextFormat(Qt.PlainText)
                lbl.setObjectName("sysLine")
                lbl.setWordWrap(True)
                lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
                if st == "resumed":
                    lbl.setStyleSheet("color: #34d399;")
                lbl.setToolTip(str(entry.get("context") or entry.get("note") or title))
                btn_res = QPushButton()
                _r_ic = _qicon("play")
                if _r_ic is not None:
                    btn_res.setIcon(_r_ic)
                    btn_res.setIconSize(QSize(11, 11))
                else:
                    btn_res.setText(">")
                btn_res.setObjectName("miniGhost")
                btn_res.setCursor(Qt.PointingHandCursor)
                btn_res.setFixedSize(24, 22)
                btn_res.setStyleSheet("padding: 0px;")
                btn_res.setToolTip("Возобновить задачу (Resume)")
                btn_res.clicked.connect(
                    lambda _c=False, item_id=eid: self.bus.send({"type": "home.action", "action": "resume_task", "id": item_id})
                )
                btn_del = QPushButton()
                _d_ic = _qicon("close")
                if _d_ic is not None:
                    btn_del.setIcon(_d_ic)
                    btn_del.setIconSize(QSize(11, 11))
                else:
                    btn_del.setText("×")
                btn_del.setObjectName("miniGhost")
                btn_del.setCursor(Qt.PointingHandCursor)
                btn_del.setFixedSize(22, 22)
                btn_del.setStyleSheet("padding: 0px;")
                btn_del.setToolTip("Удалить")
                btn_del.clicked.connect(
                    lambda _c=False, item_id=eid: self.bus.send({"type": "home.action", "action": "delete_parked", "id": item_id})
                )
                rh.addWidget(lbl, 1)
                rh.addWidget(btn_res, 0, Qt.AlignTop)
                rh.addWidget(btn_del, 0, Qt.AlignTop)
                lay.addWidget(row_w)
            QTimer.singleShot(0, lambda: getattr(self, "_home_left", None) is not None and self._home_left._fit_content_width())
            return

        items = list(cache.get("notes" if mode == "notes" else "tasks") or [])
        if not items:
            lbl = QLabel("Заметок пока нет." if mode == "notes" else "Задач пока нет — добавьте выше.")
            lbl.setObjectName("statLabel")
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
            QTimer.singleShot(0, lambda: getattr(self, "_home_left", None) is not None and self._home_left._fit_content_width())
            return

        for entry in items[:6]:
            eid = str(entry.get("id") or "")
            label = str(entry.get("text" if mode == "notes" else "title") or "")
            done = bool(entry.get("done"))
            row_w = QWidget()
            row_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            rh = QHBoxLayout(row_w)
            rh.setContentsMargins(0, 0, 0, 0)
            rh.setSpacing(6)
            cb = QCheckBox("")
            cb.setChecked(done)
            cb.setFixedSize(20, 20)
            cb.setCursor(Qt.PointingHandCursor)
            txt_lbl = QLabel(label)
            txt_lbl.setTextFormat(Qt.PlainText)
            txt_lbl.setWordWrap(True)
            txt_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            txt_lbl.setCursor(Qt.PointingHandCursor)
            txt_lbl.setObjectName("sysLine")
            if done:
                txt_lbl.setStyleSheet("color: #7e88ad; text-decoration: line-through;")
            txt_lbl.mousePressEvent = lambda _e, box=cb: box.toggle()
            toggle_act = "note_toggle" if mode == "notes" else "task_toggle"
            del_act = "note_delete" if mode == "notes" else "task_delete"
            cb.toggled.connect(
                lambda _c=False, act=toggle_act, item_id=eid: self.bus.send({"type": "home.action", "action": act, "id": item_id})
            )
            btn_del = QPushButton()
            _td_ic = _qicon("close")
            if _td_ic is not None:
                btn_del.setIcon(_td_ic)
                btn_del.setIconSize(QSize(11, 11))
            else:
                btn_del.setText("×")
            btn_del.setObjectName("miniGhost")
            btn_del.setCursor(Qt.PointingHandCursor)
            btn_del.setFixedSize(22, 22)
            btn_del.setStyleSheet("padding: 0px;")
            btn_del.setToolTip("Удалить")
            btn_del.clicked.connect(
                lambda _c=False, act=del_act, item_id=eid: self.bus.send({"type": "home.action", "action": act, "id": item_id})
            )
            rh.addWidget(cb, 0, Qt.AlignTop)
            rh.addWidget(txt_lbl, 1)
            rh.addWidget(btn_del, 0, Qt.AlignTop)
            lay.addWidget(row_w)
        def _refit_home_cards():
            lay.invalidate()
            lay.activate()
            cards = getattr(self, "_home_widgets_cards", []) or []
            if len(cards) > 1:
                tc = cards[1]
                if tc.layout() is not None:
                    tc.layout().invalidate()
                    tc.layout().activate()
                tc.updateGeometry()
            hg = getattr(self, "_home_widgets_grid", None)
            if hg is not None and cards:
                cols = int(hg.property("cols") or 1)
                while hg.count():
                    hg.takeAt(0)
                for idx, card in enumerate(cards):
                    hg.addWidget(card, idx // max(1, cols), idx % max(1, cols))
                hg.invalidate()
                hg.activate()
            if getattr(self, "_home_left", None) is not None:
                c = self._home_left.widget()
                if c is not None and c.layout() is not None:
                    c.layout().invalidate()
                    c.layout().activate()
                self._home_left._fit_content_width()
        _refit_home_cards()
        QTimer.singleShot(0, _refit_home_cards)

    def _apply_home_widgets(self, msg: dict) -> None:
        cache = dict(getattr(self, "_home_widgets_cache", {}) or {})
        for k in ("tasks", "notes", "parked", "tasks_done", "tasks_total", "tasks_summary", "notes_total", "parked_total"):
            if k in msg:
                cache[k] = msg[k]
        if isinstance(msg.get("media"), dict):
            cache["media"] = dict(msg["media"])
        if isinstance(msg.get("weather"), dict):
            cache["weather"] = dict(msg["weather"])
        if isinstance(msg.get("system"), dict):
            cache["system"] = dict(msg["system"])
        if isinstance(msg.get("cleanup"), dict):
            cache["cleanup"] = dict(msg["cleanup"])
        self._home_widgets_cache = cache

        if msg.get("action") in ("resume_task", "resume_parked") and msg.get("ok") and msg.get("summary"):
            try:
                self._toast("Park & Resume", str(msg["summary"]), 5000)
            except Exception:
                pass

        if any(k in msg for k in ("tasks", "notes", "parked", "tasks_summary")):
            self._render_home_widgets_list()

        media = cache.get("media")
        if isinstance(media, dict):
            if hasattr(self, "home_media_title"):
                title = str(media.get("title") or "").strip()
                artist = str(media.get("artist") or "").strip()
                if title and artist:
                    self.home_media_title.setText(f"{artist} — {title}")
                elif title:
                    self.home_media_title.setText(title)
                else:
                    self.home_media_title.setText(str(media.get("status_text") or "Сейчас ничего не играет"))
            if hasattr(self, "home_media_meta"):
                app_s = str(media.get("source_app") or "").strip()
                st_word = "Играет" if media.get("playing") else ("На паузе" if media.get("title") else "Ожидание")
                err_s = str(msg.get("error") or media.get("error") or "").strip()
                if msg.get("action") == "media" and msg.get("ok") is False and err_s:
                    meta = err_s[:120]
                else:
                    meta = f"{st_word}" + (f" · {app_s}" if app_s else "")
                self.home_media_meta.setText(meta)
            if self.island is not None:
                try:
                    self.island.model.set_media(media)
                    self.island.refresh_display()
                except Exception:
                    pass

        act_name = str(msg.get("action") or "")
        if act_name == "reminder_done" and msg.get("ok"):
            self.bus.send({"type": "reminders.list"})
        elif act_name == "keep_awake" and self.island is None and msg.get("summary"):
            self._toast(APP_NAME, str(msg["summary"]), 3000)

        if self.island is not None:
            try:
                if act_name == "volume_step":
                    if msg.get("ok", True) and msg.get("level") is not None:
                        self.island.model.push_hud(
                            "🔊", f"Громкость {int(msg['level'])}%", "Колесо мыши по Островку",
                            ttl_sec=2.0, accent="#38BDF8",
                        )
                    else:
                        error = str(msg.get("error") or msg.get("message") or "Не удалось изменить громкость.")
                        self.island.model.push_hud(
                            "⚠", "Громкость", error[:52],
                            ttl_sec=2.2, accent="#F59E0B",
                        )
                    self.island.refresh_display()
                elif act_name == "brightness_step" and msg.get("level") is not None:
                    if msg.get("ok", True):
                        self.island.model.push_hud(
                            "☀", f"Яркость {int(msg['level'])}%", "Колесо справа / Shift+колесо",
                            ttl_sec=2.0, accent="#FBBF24",
                        )
                    else:
                        self.island.model.push_hud(
                            "⚠", "Яркость", str(msg.get("error") or "Недоступно")[:52],
                            ttl_sec=2.2, accent="#F59E0B",
                        )
                    self.island.refresh_display()
                elif act_name == "keep_awake":
                    self.island.model.set_keep_awake(
                        bool(msg.get("enabled")),
                        str(msg.get("remaining_str") or ""),
                    )
                elif act_name in ("offline_keep_awake_on", "offline_keep_awake_off"):
                    self.island.model.set_keep_awake(
                        act_name == "offline_keep_awake_on",
                        str(msg.get("remaining_str") or ""),
                    )
                elif act_name == "app_mixer_set" and msg.get("ok") and not isinstance(msg.get("sessions"), list):
                    self.bus.send({"type": "home.action", "action": "app_mixer_list"})

                if isinstance(msg.get("shelf"), list):
                    self.island.model.set_shelf_items(msg["shelf"])
                if isinstance(msg.get("timers"), list):
                    self.island.model.sync_timers(
                        msg["timers"],
                        finished=msg.get("finished") if isinstance(msg.get("finished"), list) else None,
                    )
                elif isinstance(msg.get("finished"), list):
                    self.island.model.notify_finished_timers(msg["finished"])
                if isinstance(msg.get("telemetry"), dict):
                    self.island.model.set_telemetry(msg["telemetry"])
                if isinstance(msg.get("sessions"), list):
                    self.island.model.set_audio_sessions(msg["sessions"])
                if isinstance(msg.get("clipboard_items"), list):
                    self.island.model.set_clipboard_items(msg["clipboard_items"])
                if isinstance(msg.get("hud"), dict):
                    hd = msg["hud"]
                    self.island.model.push_hud(
                        str(hd.get("badge") or "✦"),
                        str(hd.get("title") or "Ной"),
                        str(hd.get("text") or ""),
                        ttl_sec=float(hd.get("ttl_sec") or 2.4),
                        accent=str(hd.get("accent") or "#38BDF8"),
                    )
                self.island.refresh_display()
            except Exception:
                pass

        weather = cache.get("weather")
        if isinstance(weather, dict) and hasattr(self, "home_weather_lab"):
            self.home_weather_lab.setText(str(weather.get("summary") or "Укажите город или нажмите ↻."))
            w_city = str(weather.get("city") or "").strip()
            if w_city and hasattr(self, "home_weather_city") and not self.home_weather_city.text().strip():
                self.home_weather_city.setText(w_city)

        sys_m = cache.get("system")
        if isinstance(sys_m, dict):
            if hasattr(self, "sys_gpu_lab"):
                gname = sys_m.get("gpu_name")
                gutil = sys_m.get("gpu_util_pct")
                vused = sys_m.get("gpu_vram_used_gb")
                vtot = sys_m.get("gpu_vram_total_gb")
                if gname:
                    util_txt = f" · {gutil:.0f}%" if gutil is not None else ""
                    vram_txt = f" · VRAM {vused:.1f}/{vtot:.1f} ГБ" if (vused is not None and vtot) else ""
                    self.sys_gpu_lab.setText(f"GPU: {gname}{util_txt}{vram_txt}")
                else:
                    self.sys_gpu_lab.setText("GPU: встроенная графика / режим CPU")
            if hasattr(self, "sys_disk_lab") and sys_m.get("disk_free_gb") is not None:
                d_free = float(sys_m.get("disk_free_gb") or 0.0)
                d_tot = sys_m.get("disk_total_gb")
                if d_tot is not None:
                    self.sys_disk_lab.setText(f"Диск: свободно {d_free:.0f} из {float(d_tot):.0f} ГБ")
                else:
                    self.sys_disk_lab.setText(f"Диск: свободно {d_free:.0f} ГБ")
            if hasattr(self, "sys_mood_lab") and sys_m.get("mood_line"):
                self.sys_mood_lab.setText(str(sys_m.get("mood_line")))

        cleanup = cache.get("cleanup")
        if isinstance(cleanup, dict) and hasattr(self, "sys_cleanup_lab"):
            self.sys_cleanup_lab.setText(str(cleanup.get("summary") or ""))

    def _apply_translator_result(self, msg: dict) -> None:
        try:
            if getattr(self, "_translator_popup", None) is None:
                from noah.screen_translator import create_translation_popup
                pop = create_translation_popup()
                pop.refresh_requested.connect(lambda l: self._translate_screen_clicked(l, choose_region=False))
                if hasattr(pop, "region_requested"):
                    pop.region_requested.connect(lambda l: self._translate_screen_clicked(l, choose_region=True))
                pop.speak_requested.connect(
                    lambda t: self.speaker.say(t, force=True) if (self.speaker is not None and t) else None
                )
                self._translator_popup = pop
            self._translator_popup.set_result(msg)
        except Exception as exc:
            txt = str(msg.get("translated_text") or msg.get("source_text") or msg.get("error") or "")
            if txt:
                self._show_banner("Экранный переводчик", txt[:320], 9000)
            log.debug("translator popup fallback: %s", exc)

    def _open_quick_palette(self) -> None:
        try:
            if getattr(self, "_quick_palette", None) is None:
                from noah.quick_palette import create_quick_palette_widget
                self._quick_palette = create_quick_palette_widget(self._execute_palette_cmd)
            self._quick_palette.open_centered()
        except Exception as exc:
            log.debug("quick palette error: %s", exc)
            self._focus_search()

    def _execute_palette_cmd(self, cmd: dict) -> None:
        cid = str(cmd.get("id") or "")
        payload = cmd.get("payload") if isinstance(cmd.get("payload"), dict) else {}
        if cid and cid not in ("calc.result", "chat.ask"):
            self.bus.send({"type": "palette.action", "action": "record", "command_id": cid})
        kind = str(payload.get("kind") or "")
        if kind == "copy":
            txt = str(payload.get("text") or "")
            if txt:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(txt)
                    self._toast("Палитра команд", f"Скопировано: {txt}", 3000)
            return
        if kind == "nav":
            attr = str(payload.get("page") or "")
            idx = getattr(self, attr, None)
            if isinstance(idx, int):
                self._switch_page(idx)
            return
        if kind == "ui":
            uc = str(payload.get("cmd") or "")
            if uc == "dictate":
                self._dictate_clicked("active_window")
            elif uc == "translate_screen":
                self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))
            elif uc == "open_viewer":
                self._open_review_viewer()
            elif uc == "shortcut_cheatsheet":
                self._open_shortcut_cheatsheet()
            elif uc == "help_mode":
                self._toggle_help_mode()
            elif uc == "island_pin":
                if self.island is None:
                    self._show_island(True)
                    if self.island is not None:
                        if hasattr(self, "cb_island"):
                            self.cb_island.blockSignals(True)
                            self.cb_island.setChecked(True)
                            self.cb_island.blockSignals(False)
                        self._on_island_settings_changed({"island_enabled": True})
                if self.island is not None:
                    self.island._toggle_pin()
            elif uc == "island_minimal":
                if self.island is None:
                    self._show_island(True)
                    if self.island is not None and hasattr(self, "cb_island"):
                        self.cb_island.blockSignals(True)
                        self.cb_island.setChecked(True)
                        self.cb_island.blockSignals(False)
                if self.island is not None:
                    nxt = not bool(self.island.model.minimal_mode)
                    self.island.model.set_minimal_mode(nxt)
                    self._on_island_settings_changed({"island_enabled": True, "island_minimal": nxt})
                    self.island.refresh_display()
            elif uc == "island_pet":
                if self.island is None:
                    self._show_island(True)
                    if self.island is not None and hasattr(self, "cb_island"):
                        self.cb_island.blockSignals(True)
                        self.cb_island.setChecked(True)
                        self.cb_island.blockSignals(False)
                if self.island is not None:
                    nxt = not bool(self.island.model.pet_enabled)
                    self.island.model.set_pet_enabled(nxt)
                    self._on_island_settings_changed({"island_enabled": True, "island_pet": nxt})
                    self.island.refresh_display()
            elif uc == "color_picker":
                self._island_pick_color()
            return
        if kind == "action":
            self.bus.send({
                "type": "quick.run",
                "name": str(payload.get("name") or ""),
                "args": dict(payload.get("args") or {}),
            })
            return
        if kind == "bus":
            bmsg = dict(payload.get("msg") or {})
            if bmsg:
                if bmsg.get("type") == "teach.action" and not bmsg.get("lang"):
                    bmsg["lang"] = getattr(self, "_ui_lang", "ru")
                self.bus.send(bmsg)
            return
        if kind == "chat":
            qtxt = str(payload.get("text") or "").strip()
            if qtxt:
                self._switch_page(self.PAGE_CHAT)
                if hasattr(self, "input") and self.input is not None:
                    self.input.setText(qtxt)
                    self._send()
                elif hasattr(self, "chat_in"):
                    self.chat_in.setPlainText(qtxt)
                    self._send()

    def _send_review_to_chat(self, text: str, attachments: list[str] | None = None) -> None:
        self._switch_page(self.PAGE_CHAT)
        if attachments:
            self._add_attachments([str(p) for p in attachments if p])
        qtxt = str(text or "").strip()
        if qtxt and hasattr(self, "input") and self.input is not None:
            self.input.setText(qtxt)
            self._send()
        elif attachments:
            self._send()

    def _open_review_viewer(
        self,
        path: str | Path | None = None,
        image_path: str | Path | None = None,
    ) -> None:
        try:
            from noah.ui.artifact_viewer import InteractiveReviewViewer
            target_path = path or (self._last_artifact_path or None)
            dlg = InteractiveReviewViewer(
                self,
                initial_path=target_path,
                initial_image=image_path,
                on_send_to_chat=self._send_review_to_chat,
            )
            self._review_viewer = dlg
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
        except Exception as exc:
            log.debug("review viewer open error: %s", exc)
            self._toast("Просмотрщик", f"Не удалось открыть просмотрщик: {exc}", 4000)

    def _open_shortcut_cheatsheet(self) -> None:
        try:
            from noah.ui.artifact_viewer import ShortcutCheatsheetDialog
            dlg = ShortcutCheatsheetDialog(self)
            dlg.exec()
        except Exception as exc:
            log.debug("shortcut cheatsheet error: %s", exc)

    def _toggle_help_mode(self) -> None:
        try:
            from noah.ui.artifact_viewer import ScreenHelpController
            if self._help_controller is None:
                self._help_controller = ScreenHelpController(
                    self,
                    toggle_button=getattr(self.titlebar, "help_btn", None),
                )
            active = self._help_controller.toggle()
            if active:
                self._toast(
                    "Режим подсказок",
                    "Кликните по любому элементу окна, чтобы узнать зачем он (Esc — выход).",
                    4500,
                )
        except Exception as exc:
            log.debug("help mode error: %s", exc)

    @property
    def _ss_watching_val(self) -> bool:
        return bool(getattr(self, "_ss_watching_v", False))

    @property
    def _ss_interval_val(self) -> int:
        return int(getattr(self, "_ss_interval_v", 20))

    @property
    def _brain_name(self) -> str:
        return str(getattr(self, "_brain_v", "подключение…"))

    # ================================================================== ДИАЛОГ
    def _chat_page(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        # v0.9.2: история диалогов больше НЕ прячется на узком окне —
        # плавно сжимается до 168 px и возвращается до 260
        side.setMinimumWidth(168)
        side.setMaximumWidth(260)
        self.chat_side = side
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 14, 12, 12)
        sv.setSpacing(8)
        new_btn = QPushButton("Новый диалог")
        _nb_ic = _qicon("message")
        if _nb_ic is not None:
            new_btn.setIcon(_nb_ic)
            new_btn.setIconSize(QSize(16, 16))
        new_btn.setCursor(Qt.PointingHandCursor)
        new_btn.clicked.connect(self._new_session)
        self._reg_i18n(new_btn, "chat.new_btn", "text")
        sv.addWidget(new_btn)
        cap = QLabel("ИСТОРИЯ ДИАЛОГОВ")
        cap.setObjectName("navGroup")
        self._reg_i18n(cap, "chat.history_group", "text")
        sv.addWidget(cap)
        self.sessions_list = QListWidget()
        self.sessions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sessions_list.setTextElideMode(Qt.ElideRight)
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        # v0.19.0: правый клик по диалогу — меню «Удалить диалог»
        self.sessions_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sessions_list.customContextMenuRequested.connect(self._session_menu)
        sv.addWidget(self.sessions_list, 1)
        # v0.19.0: удалить ВСЕ диалоги — сдержанная опасная кнопка с подтверждением
        del_all_btn = QPushButton("Удалить все диалоги")
        del_all_btn.setObjectName("danger")
        del_all_btn.setStyleSheet("padding: 7px 12px; font-size: 12px;")
        del_all_btn.setCursor(Qt.PointingHandCursor)
        del_all_btn.setToolTip("Стереть ВСЮ историю диалогов этого профиля.\n"
                               "Сначала спросим подтверждение — действие\n"
                               "необратимо (диалоги других профилей не трогаем).")
        del_all_btn.clicked.connect(self._delete_all_sessions)
        self._reg_i18n(del_all_btn, "chat.delete_all", "text")
        sv.addWidget(del_all_btn)
        h.addWidget(side)

        chatw = QWidget()
        self._chat_panel = chatw
        chatw.setAcceptDrops(True)
        chatw.installEventFilter(self)
        cv = QVBoxLayout(chatw)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(10)

        # Open-WebUI UX: верхняя панель выбора модели, безлимита, режима агента, ветки и артефакта
        top_bar = FlowLayout(margin=0, spacing=8)
        self.chat_model_cb = QComboBox()
        self.chat_model_cb.setMinimumWidth(130)
        self.chat_model_cb.setToolTip("Быстрое переключение активной модели прямо в диалоге")
        self.chat_model_cb.addItem("auto")
        _no_wheel(self.chat_model_cb)
        self.chat_model_cb.currentTextChanged.connect(self._on_chat_model_picked)
        top_bar.addWidget(self.chat_model_cb)

        self.chat_unlimited_cb = QCheckBox("Безлимит")
        self.chat_unlimited_cb.setToolTip("Разрешить тяжёлые модели и длинную генерацию без жёстких ограничений")
        _unlim_init = bool(((self.cfg.get("brains") or {}).get("unlimited_heavy_mode", False)))
        self.chat_unlimited_cb.setChecked(_unlim_init)
        self.chat_unlimited_cb.toggled.connect(self._on_chat_unlimited_toggled)
        self._reg_i18n(self.chat_unlimited_cb, "chat.unlimited", "text")
        top_bar.addWidget(self.chat_unlimited_cb)

        self.agent_mode_cb = QCheckBox("Агент-планировщик")
        self.agent_mode_cb.setToolTip("Запускать Planner + AgentPool для многошаговых задач")
        self._reg_i18n(self.agent_mode_cb, "chat.agent_mode", "text")
        top_bar.addWidget(self.agent_mode_cb)

        self.regen_btn = QPushButton("Вариант")
        self.regen_btn.setObjectName("ghost")
        _rg_ic = _qicon("refresh")
        if _rg_ic is not None:
            self.regen_btn.setIcon(_rg_ic)
            self.regen_btn.setIconSize(QSize(14, 14))
        self.regen_btn.setCursor(Qt.PointingHandCursor)
        self.regen_btn.setToolTip("Сгенерировать альтернативный вариант ответа (ветка диалога)")
        self.regen_btn.clicked.connect(self._regen_last_prompt)
        self._reg_i18n(self.regen_btn, "chat.regen", "text")
        top_bar.addWidget(self.regen_btn)

        self.artifact_toggle_btn = QPushButton("Артефакт")
        self.artifact_toggle_btn.setObjectName("ghost")
        _ar_ic = _qicon("code")
        if _ar_ic is not None:
            self.artifact_toggle_btn.setIcon(_ar_ic)
            self.artifact_toggle_btn.setIconSize(QSize(14, 14))
        self.artifact_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.artifact_toggle_btn.setToolTip("Показать/скрыть панель превью кода, HTML, SVG или диаграмм")
        self.artifact_toggle_btn.clicked.connect(self._toggle_artifact_panel)
        self._reg_i18n(self.artifact_toggle_btn, "chat.artifact", "text")
        top_bar.addWidget(self.artifact_toggle_btn)

        self.copy_last_btn = QPushButton("Копировать")
        self.copy_last_btn.setObjectName("ghost")
        _cp_ic = _qicon("copy")
        if _cp_ic is not None:
            self.copy_last_btn.setIcon(_cp_ic)
            self.copy_last_btn.setIconSize(QSize(14, 14))
        self.copy_last_btn.setCursor(Qt.PointingHandCursor)
        self.copy_last_btn.setToolTip("Скопировать последний ответ Ноя в буфер обмена")
        self.copy_last_btn.clicked.connect(self._copy_last_reply)
        self._reg_i18n(self.copy_last_btn, "chat.copy", "text")
        top_bar.addWidget(self.copy_last_btn)
        cv.addLayout(top_bar)

        chat_split = QSplitter(Qt.Horizontal)
        self.chat_split = chat_split
        self.chat_view = QTextBrowser()
        self.chat_view.setMinimumWidth(260)
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setOpenLinks(False)
        self.chat_view.anchorClicked.connect(self._on_chat_anchor_clicked)
        self.chat_view.setAcceptDrops(True)
        self.chat_view.installEventFilter(self)
        self.chat_view.setStyleSheet(
            f"background:rgba(9,14,24,0.84); border:1px solid {BORDER}; border-radius:14px; padding:8px;")
        chat_split.addWidget(self.chat_view)

        self.artifact_panel = QFrame()
        self.artifact_panel.setObjectName("card")
        self.artifact_panel.setMinimumWidth(220)
        apv = QVBoxLayout(self.artifact_panel)
        apv.setContentsMargins(10, 10, 10, 10)
        apv.setSpacing(6)
        ap_head = QHBoxLayout()
        ap_head.addWidget(self._card_title("Артефакт ответа", "chat.artifact_title"))
        ap_head.addStretch(1)
        b_art_open = QPushButton("В браузер")
        b_art_open.setObjectName("ghost")
        b_art_open.setCursor(Qt.PointingHandCursor)
        b_art_open.clicked.connect(self._open_artifact_in_browser)
        self._reg_i18n(b_art_open, "chat.artifact_browser", "text")
        ap_head.addWidget(b_art_open)
        apv.addLayout(ap_head)
        self.artifact_view = QTextBrowser()
        self.artifact_view.setOpenExternalLinks(False)
        self.artifact_view.setOpenLinks(False)
        self.artifact_view.setStyleSheet(
            f"background:#070b12; border:1px solid {BORDER}; border-radius:10px; padding:8px;")
        apv.addWidget(self.artifact_view, 1)
        self.artifact_panel.setVisible(False)
        self._last_artifact_raw = ""
        self._last_user_prompt = ""
        chat_split.addWidget(self.artifact_panel)
        chat_split.setSizes([720, 320])
        cv.addWidget(chat_split, 1)

        self.attach_bar = QFrame()
        self.attach_bar.setStyleSheet(
            "background:rgba(6,182,212,0.12); border:1px solid rgba(56,189,248,0.32); border-radius:10px;")
        ab_lay = QHBoxLayout(self.attach_bar)
        ab_lay.setContentsMargins(10, 5, 8, 5)
        ab_lay.setSpacing(8)
        self.attach_lbl = QLabel("")
        self.attach_lbl.setWordWrap(True)
        self.attach_lbl.setStyleSheet("border:none; background:transparent;")
        self.attach_clear_btn = QPushButton()
        _ac_ic = _qicon("close")
        if _ac_ic is not None:
            self.attach_clear_btn.setIcon(_ac_ic)
            self.attach_clear_btn.setIconSize(QSize(12, 12))
        else:
            self.attach_clear_btn.setText("✕")
        self.attach_clear_btn.setObjectName("ghost")
        self.attach_clear_btn.setCursor(Qt.PointingHandCursor)
        self.attach_clear_btn.setFixedSize(26, 26)
        self.attach_clear_btn.setStyleSheet("padding: 0px;")
        self.attach_clear_btn.setToolTip("Убрать прикреплённые файлы")
        self.attach_clear_btn.clicked.connect(self._clear_attachments)
        ab_lay.addWidget(self.attach_lbl, 1)
        ab_lay.addWidget(self.attach_clear_btn, 0)
        self.attach_bar.setVisible(False)
        cv.addWidget(self.attach_bar)

        self.chat_followups_bar = QFrame()
        self.chat_followups_bar.setObjectName("chatFollowupsBar")
        cf_lay = QHBoxLayout(self.chat_followups_bar)
        cf_lay.setContentsMargins(10, 6, 8, 6)
        cf_lay.setSpacing(8)
        cf_lbl = QLabel("✦ Дальше:")
        cf_lbl.setStyleSheet("color:#7dd3fc; font-size:11px; font-weight:700; border:none; background:transparent;")
        cf_lay.addWidget(cf_lbl, 0)
        self.chat_followups_flow = FlowLayout(margin=0, spacing=6)
        cf_lay.addLayout(self.chat_followups_flow, 1)
        self._followup_buttons: list[QPushButton] = []
        cf_close = QPushButton()
        _cfc_ic = _qicon("close")
        if _cfc_ic is not None:
            cf_close.setIcon(_cfc_ic)
            cf_close.setIconSize(QSize(12, 12))
        else:
            cf_close.setText("✕")
        cf_close.setObjectName("ghost")
        cf_close.setCursor(Qt.PointingHandCursor)
        cf_close.setFixedSize(24, 24)
        cf_close.setStyleSheet("padding: 0px;")
        cf_close.setToolTip("Скрыть предложенные продолжения")
        cf_close.clicked.connect(lambda: self.chat_followups_bar.setVisible(False))
        cf_lay.addWidget(cf_close, 0)
        self.chat_followups_bar.setVisible(False)
        cv.addWidget(self.chat_followups_bar)

        self.chat_typing_bar = QFrame()
        self.chat_typing_bar.setObjectName("chatTypingBar")
        ct_lay = QHBoxLayout(self.chat_typing_bar)
        ct_lay.setContentsMargins(12, 5, 12, 5)
        ct_lay.setSpacing(8)
        self.chat_typing_lbl = QLabel("✦ Ной обдумывает ответ…")
        self.chat_typing_lbl.setObjectName("chatTypingLabel")
        ct_lay.addWidget(self.chat_typing_lbl, 1)
        self.chat_typing_bar.setVisible(False)
        cv.addWidget(self.chat_typing_bar)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.attach_btn = QPushButton()
        _at_ic = _qicon("paperclip")
        if _at_ic is not None:
            self.attach_btn.setIcon(_at_ic)
            self.attach_btn.setIconSize(QSize(18, 18))
        else:
            self.attach_btn.setText("📎")
        self.attach_btn.setObjectName("ghost")
        self.attach_btn.setCursor(Qt.PointingHandCursor)
        self.attach_btn.setFixedSize(44, 42)
        self.attach_btn.setStyleSheet("padding: 0px;")
        self.attach_btn.setToolTip("Прикрепить файл, документ или изображение (можно также перетащить или вставить Ctrl+V)")
        self.attach_btn.clicked.connect(self._attach_files_clicked)
        self.dictate_chat_btn = QPushButton()
        _dc_ic = _qicon("mic")
        if _dc_ic is not None:
            self.dictate_chat_btn.setIcon(_dc_ic)
            self.dictate_chat_btn.setIconSize(QSize(18, 18))
        else:
            self.dictate_chat_btn.setText("📝")
        self.dictate_chat_btn.setObjectName("ghost")
        self.dictate_chat_btn.setCursor(Qt.PointingHandCursor)
        self.dictate_chat_btn.setFixedSize(44, 42)
        self.dictate_chat_btn.setStyleSheet("padding: 0px;")
        self.dictate_chat_btn.setToolTip("Надиктовать текст в поле ввода (Ctrl+Shift+D для вставки в любое окно)")
        self.dictate_chat_btn.clicked.connect(lambda: self._dictate_clicked("chat"))
        self.input = QLineEdit()
        self.input.setMinimumWidth(140)
        self.input.setPlaceholderText("Команды /, агенты @, или файл (Ctrl+V) — Enter отправит")
        self.input.setFixedHeight(42)
        self.input.setAcceptDrops(True)
        self.input.installEventFilter(self)
        self.input.returnPressed.connect(self._send)
        _slash_comp = QCompleter(
            ["/agent ", "/план ", "/код ", "/схема ", "/стиль ",
             "@researcher ", "@coder ", "@planner ", "@reviewer ", "@executor "],
            self.input,
        )
        _slash_comp.setCaseSensitivity(Qt.CaseInsensitive)
        _slash_comp.setCompletionMode(QCompleter.PopupCompletion)
        self.input.setCompleter(_slash_comp)
        self.send_btn = QPushButton(i18nmod.tr("btn.send", getattr(self, "_ui_lang", "ru")))
        _sn_ic = _qicon("send")
        if _sn_ic is not None:
            self.send_btn.setIcon(_sn_ic)
            self.send_btn.setIconSize(QSize(15, 15))
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.setMinimumWidth(96)
        self.send_btn.setFixedHeight(42)
        self.send_btn.setStyleSheet("padding: 8px 12px;")
        self.send_btn.clicked.connect(lambda _=False: self._send())
        self.cancel_btn = QPushButton(i18nmod.tr("btn.stop", getattr(self, "_ui_lang", "ru")))
        _cn_ic = _qicon("stop")
        if _cn_ic is not None:
            self.cancel_btn.setIcon(_cn_ic)
            self.cancel_btn.setIconSize(QSize(14, 14))
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setMinimumWidth(78)
        self.cancel_btn.setFixedHeight(42)
        self.cancel_btn.setStyleSheet("padding: 8px 10px;")
        self.cancel_btn.setToolTip("Остановить текущую генерацию ответа и речь")
        self.cancel_btn.clicked.connect(self._cancel_chat)
        self.cancel_btn.setVisible(False)
        row.addWidget(self.attach_btn)
        row.addWidget(self.dictate_chat_btn)
        row.addWidget(self.input, 1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.send_btn)
        cv.addLayout(row)

        self._append_bubble("noah",
                            f"Привет! Я — Ной, ваш живой ассистент (v{__version__}).\n"
                            "Могу, например:\n"
                            "• «что на экране?» — я посмотрю и расскажу (локально)\n"
                            "• «открой калькулятор» / «запусти браузер»\n"
                            "• «сколько места на диске?» / «какая батарея?»\n"
                            "• «напомни через час позвонить в сервис»",
                            brain="система")
        h.addWidget(chatw, 1)
        return w

    # ================================================================== НАПОМИНАНИЯ
    def _remind_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)

        cap = QLabel("Напоминания")
        cap.setObjectName("page")
        v.addWidget(cap)
        self.remind_result = QLabel("Напоминание можно написать ОДНОЙ строкой — время Ной поймёт сам.")
        self.remind_result.setObjectName("pageSub")
        self.remind_result.setWordWrap(True)
        v.addWidget(self.remind_result)

        self.remind_list = QListWidget()
        self.remind_list.setWordWrap(True)
        self.remind_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.remind_list.setTextElideMode(Qt.ElideNone)
        v.addWidget(self.remind_list, 2)

        arch_cap = QLabel("·  АРХИВ УВЕДОМЛЕНИЙ — ОБЩИЙ ДЛЯ ВСЕХ ПРОФИЛЕЙ")
        arch_cap.setObjectName("navGroup")
        self._reg_i18n(arch_cap, "remind.arch_group", "text")
        v.addWidget(arch_cap)
        self.notify_list = QListWidget()
        self.notify_list.setWordWrap(True)
        self.notify_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.notify_list.setTextElideMode(Qt.ElideNone)
        self.notify_list.setToolTip("Здесь остаётся каждое сработавшее напоминание — "
                                    "видно обоим, кто сидит за компьютером")
        v.addWidget(self.notify_list, 1)

        form = self._card()
        fv = QHBoxLayout(form)
        fv.setContentsMargins(14, 12, 14, 12)
        fv.setSpacing(8)
        # v0.9.2: ОДНА строка — хозяин: «если ИИ отрабатывает и понимает время,
        # вторая строка лишняя». Пишем как в чате: «напомни через 5 мин таблетки».
        self.rem_text = QLineEdit()
        self.rem_text.setPlaceholderText(
            "Одной строкой: напомни через 5 мин выпить таблетки · маме позвонить в 18:30 · завтра полить цветы")
        self._reg_i18n(self.rem_text, "remind.ph", "placeholder")
        self.rem_text.setFixedHeight(38)
        self.rem_text.returnPressed.connect(self._add_reminder_clicked)
        add_btn = QPushButton("Добавить")
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.clicked.connect(self._add_reminder_clicked)
        self._reg_i18n(add_btn, "remind.add", "text")
        del_btn = QPushButton("Удалить выбранное")
        del_btn.setObjectName("danger")
        del_btn.setCursor(Qt.PointingHandCursor)
        del_btn.clicked.connect(self._remove_reminder_clicked)
        self._reg_i18n(del_btn, "remind.del", "text")
        fv.addWidget(self.rem_text, 1)
        fv.addWidget(add_btn)
        fv.addWidget(del_btn)
        v.addWidget(form)

        arch_row = QHBoxLayout()
        self.arch_result = QLabel("Сработавшие напоминания остаются здесь, даже если панель была закрыта.")
        self.arch_result.setObjectName("pageSub")
        self.arch_result.setWordWrap(True)
        clear_arch_btn = QPushButton("Очистить архив")
        clear_arch_btn.setObjectName("ghost")
        clear_arch_btn.setCursor(Qt.PointingHandCursor)
        clear_arch_btn.setToolTip("Удалить все записи из архива уведомлений (для всех профилей)")
        clear_arch_btn.clicked.connect(
            lambda: self.bus.send({"type": "notifications.clear"}))
        self._reg_i18n(clear_arch_btn, "remind.clear_arch", "text")
        arch_row.addWidget(self.arch_result, 1)
        arch_row.addWidget(clear_arch_btn)
        v.addLayout(arch_row)
        return w

    def _add_reminder_clicked(self) -> None:
        """v0.9.2: одна строка — время Ной понимает сам (поле «когда» убрано).

        Время проверяем СРАЗУ на стороне панели: непонятное время ловим
        локально и показываем подсказку, при успехе сразу «Сохраняю…» и
        свежий список — без перезапуска и без ожидания ядра."""
        text = self.rem_text.text().strip()
        when = None
        if not text:
            self.remind_result.setText(
                "Напишите напоминание одной строкой — время прямо в тексте: "
                "«напомни через 5 мин выпить таблетки», «маме позвонить в 18:30», "
                "«завтра полить цветы».")
            return
        # мгновенная локальная проверка (модуль чистый python, импортируем спокойно)
        try:
            from noah.reminders import parse_due, parse_reminder_input
            t2, w2 = parse_reminder_input(text)
            if w2 and parse_due(w2) is not None:
                text, when = t2, w2
        except Exception:
            pass  # проверка не удалась — ядро ответит своей диагностикой
        if when is None:
            self.remind_result.setText(
                "Время не понял. Пишите время прямо в строке: «напомни через 5 мин "
                "выпить таблетки», «маме позвонить в 18:30», «завтра полить цветы», "
                "«через 30 секунд включить музыку», «27.10 18:00 сдать отчёт».")
            return
        self.bus.send({"type": "reminders.add", "text": text, "when": when})
        self.remind_result.setText("Сохраняю…")
        self.rem_text.clear()
        # подстраховка: список придёт от ядра, но попросим ещё раз
        self.bus.send({"type": "reminders.list"})

    def _remove_reminder_clicked(self) -> None:
        item = self.remind_list.currentItem()
        if item is None:
            self.remind_result.setText("Выберите напоминание в списке для удаления.")
            return
        rid = item.data(Qt.UserRole)
        if rid:
            self.bus.send({"type": "reminders.remove", "id": rid})

    def _fill_reminders(self, items: list[dict]) -> None:
        self._reminders_cache = items
        self.remind_list.clear()
        if not items:
            self.remind_result.setText("Активных напоминаний нет. Добавьте ниже — я не забуду.")
        else:
            for r in items:
                when = time.strftime("%d.%m.%Y %H:%M", time.localtime(r.get("due_ts", 0)))
                row = QListWidgetItem(f"№{r['id']} · {when} — {r.get('text', '')}")
                _ic = _qicon("clock")
                if _ic is not None:
                    row.setIcon(_ic)
                row.setData(Qt.UserRole, r.get("id"))
                self.remind_list.addItem(row)
            self.remind_result.setText(f"Активных напоминаний: {len(items)}.")
        near = sorted(items, key=lambda r: r.get("due_ts", 0))[:3]
        if hasattr(self, "btn_home_rem_done"):
            self.btn_home_rem_done.setVisible(bool(near))
        if near:
            lines = [f"{time.strftime('%d.%m %H:%M', time.localtime(r.get('due_ts', 0)))} — {r.get('text', '')}"
                     for r in near]
            self.home_remind.setText("\n".join(lines))
        else:
            self.home_remind.setText("Пока ничего не запланировано.")
        if self.island is not None:
            try:
                self.island.model.set_reminders(items)
                self.island.refresh_display()
            except Exception:
                pass

    def _fill_notifications(self, items: list[dict]) -> None:
        """Архив уведомлений — общий для всех профилей (v0.8.0)."""
        self.notify_list.clear()
        if not items:
            self.arch_result.setText(
                "Архив пуст. Когда время напоминания придёт, оно появится здесь "
                "и в баннере, и в трее — ничего больше не «просто пропадёт».")
            return
        for n in items:
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(n.get("ts", 0)))
            who = f" · {n['profile']}" if n.get("profile") else ""
            row = QListWidgetItem(f"{when}{who} — {n.get('text', '')}")
            _ic = _qicon("clock")
            if _ic is not None:
                row.setIcon(_ic)
            row.setData(Qt.UserRole, n.get("id"))
            self.notify_list.addItem(row)
        self.arch_result.setText(f"Уведомлений в архиве: {len(items)} (общий для всех профилей).")

    # ================================================================== ПАМЯТЬ
    def _memory_page(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)

        scroll = _AdaptiveScrollArea()
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)

        cap = QLabel("Память")
        cap.setObjectName("page")
        cap.setWordWrap(True)
        v.addWidget(cap)
        sub = QLabel("Ной помнит диалоги и предпочтения в локальных базах SQLite — они "
                     "никогда не покидают ваш компьютер. Здесь видно, сколько накопилось, "
                     "что Ной знает о вас, и можно всё стереть одним движением.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "memory.sub", "text")
        v.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(12)
        self._mem_stat_grid = grid
        self.card_mem_d, self.val_mem_d = self._stat_card("chat", "диалогов", title_key="home.stat_dialogs")
        self.card_mem_m, self.val_mem_m = self._stat_card("inbox", "сообщений", title_key="home.stat_messages")
        self.card_screen, self.val_screen = self._stat_card("eye", "заметил смен экрана")
        self._mem_stat_cards = [self.card_mem_d, self.card_mem_m, self.card_screen]
        grid.addWidget(self.card_mem_d, 0, 0)
        grid.addWidget(self.card_mem_m, 0, 1)
        grid.addWidget(self.card_screen, 0, 2)
        v.addLayout(grid)

        # ---------------------------------------------------------- v0.9.0: предпочтения
        prefs_card = self._card()
        pv = QVBoxLayout(prefs_card)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(8)
        phead = FlowLayout(margin=0, spacing=8)
        phead.addWidget(self._card_title("Что я о тебе знаю — по категориям", "memory.prefs_title"))
        b_wiz = QPushButton("Пройти анкету заново")
        b_wiz.setObjectName("ghost")
        b_wiz.setCursor(Qt.PointingHandCursor)
        b_wiz.clicked.connect(lambda: self._run_wizard(force=True))
        self._reg_i18n(b_wiz, "memory.rewizard", "text")
        phead.addWidget(b_wiz)
        pv.addLayout(phead)
        self.prefs_grid = QGridLayout()
        self.prefs_grid.setSpacing(8)
        self._pref_cells: list[QWidget] = []
        pv.addLayout(self.prefs_grid)
        self.prefs_result = QLabel("Заполняется из анкеты и живых фраз: «я люблю пиццу», "
                                   "«мой любимый фильм — …».")
        self.prefs_result.setObjectName("pageSub")
        self.prefs_result.setWordWrap(True)
        pv.addWidget(self.prefs_result)
        prow = FlowLayout(margin=0, spacing=8)
        b_pref_add = QPushButton("Добавить")
        _pa_ic = _qicon("plus")
        if _pa_ic is not None:
            b_pref_add.setIcon(_pa_ic)
            b_pref_add.setIconSize(QSize(14, 14))
        b_pref_add.setObjectName("ghost")
        b_pref_add.setCursor(Qt.PointingHandCursor)
        b_pref_add.clicked.connect(self._pref_add_clicked)
        self._reg_i18n(b_pref_add, "remind.add", "text")
        b_pref_del = QPushButton("Удалить выбранное")
        b_pref_del.setObjectName("danger")
        b_pref_del.setCursor(Qt.PointingHandCursor)
        b_pref_del.clicked.connect(self._pref_delete_clicked)
        self._reg_i18n(b_pref_del, "remind.del", "text")
        prow.addWidget(b_pref_add)
        prow.addWidget(b_pref_del)
        pv.addLayout(prow)
        v.addWidget(prefs_card)

        # ---- Блок 9: Единый редактор фактов памяти «Что Ной знает» + Ночной дайджест ----
        facts_card = self._card()
        fv = QVBoxLayout(facts_card)
        fv.setContentsMargins(16, 14, 16, 14)
        fv.setSpacing(8)
        fhead = FlowLayout(margin=0, spacing=8)
        fhead.addWidget(self._card_title("Факты памяти и Ночной дайджест", "memory.facts_title"))
        self.btn_mem_digest = QPushButton("🌙 Собрать дайджест")
        self.btn_mem_digest.setObjectName("ghost")
        self.btn_mem_digest.setCursor(Qt.PointingHandCursor)
        self.btn_mem_digest.clicked.connect(
            lambda: self.bus.send({"type": "mind.action", "action": "daily_digest", "hours": 24})
        )
        self._reg_i18n(self.btn_mem_digest, "memory.digest", "text")
        self.btn_mem_facts_refresh = QPushButton("↻ Обновить факты")
        self.btn_mem_facts_refresh.setObjectName("ghost")
        self.btn_mem_facts_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_mem_facts_refresh.clicked.connect(
            lambda: self.bus.send({"type": "mind.action", "action": "what_i_know"})
        )
        self._reg_i18n(self.btn_mem_facts_refresh, "memory.refresh_facts", "text")
        self.btn_mem_fact_edit = QPushButton("✎ Править")
        self.btn_mem_fact_edit.setObjectName("ghost")
        self.btn_mem_fact_edit.setCursor(Qt.PointingHandCursor)
        self.btn_mem_fact_edit.clicked.connect(self._mem_fact_edit_clicked)
        self._reg_i18n(self.btn_mem_fact_edit, "memory.edit_fact", "text")
        self.btn_mem_fact_del = QPushButton("✕ Забыть")
        self.btn_mem_fact_del.setObjectName("danger")
        self.btn_mem_fact_del.setCursor(Qt.PointingHandCursor)
        self.btn_mem_fact_del.clicked.connect(self._mem_fact_del_clicked)
        self._reg_i18n(self.btn_mem_fact_del, "memory.forget_fact", "text")
        fhead.addWidget(self.btn_mem_digest)
        fhead.addWidget(self.btn_mem_facts_refresh)
        fhead.addWidget(self.btn_mem_fact_edit)
        fhead.addWidget(self.btn_mem_fact_del)
        fv.addLayout(fhead)

        self.mem_facts_list = QListWidget()
        self.mem_facts_list.setWordWrap(True)
        self.mem_facts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mem_facts_list.setTextElideMode(Qt.ElideNone)
        self.mem_facts_list.setMaximumHeight(165)
        fv.addWidget(self.mem_facts_list)

        self.mem_digest_lab = QLabel(
            "Нажмите «Собрать дайджест», чтобы увидеть сводку новых фактов, "
            "отложенных задач (Park & Resume) и напоминаний за последние 24 часа."
        )
        self.mem_digest_lab.setObjectName("pageSub")
        self.mem_digest_lab.setWordWrap(True)
        fv.addWidget(self.mem_digest_lab)
        v.addWidget(facts_card)

        self.clear_btn = QPushButton(f"Стереть диалоги профиля «{self._profile_v}»")
        self.clear_btn.setObjectName("danger")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setMinimumWidth(320)
        self.clear_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.clear_btn.setToolTip("Удалит только диалоги текущего профиля — "
                                  "диалоги и память других людей останутся на месте")
        self.clear_btn.clicked.connect(self._clear_memory)
        v.addWidget(self.clear_btn)
        self.mem_clear_note = QLabel(
            "Удаление касается ТОЛЬКО активного профиля: у каждого своя память, "
            "чужие диалоги не пострадают.")
        self.mem_clear_note.setObjectName("pageSub")
        self.mem_clear_note.setWordWrap(True)
        v.addWidget(self.mem_clear_note)
        v.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        return w

    def _reflow_memory_grids(self) -> None:
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) is not None else 0
        avail = max(240, self.width() - side - 64)
        if getattr(self, "_mem_stat_grid", None) is not None and getattr(self, "_mem_stat_cards", None):
            cols = 3 if avail >= 620 else (2 if avail >= 400 else 1)
            self._grid_set_cols(self._mem_stat_grid, self._mem_stat_cards, cols, stretch_rows=False)
        if getattr(self, "prefs_grid", None) is not None and getattr(self, "_pref_cells", None):
            pcols = 3 if avail >= 720 else (2 if avail >= 450 else 1)
            self._grid_set_cols(self.prefs_grid, self._pref_cells, pcols, stretch_rows=False)
        if getattr(self, "clear_btn", None) is not None:
            self.clear_btn.setMinimumWidth(min(320, max(160, avail - 40)))

    def _fill_prefs(self, items: list[dict]) -> None:
        """Категории предпочтений: кино, игры, музыка, еда, работа, интересы…"""
        self._prefs_cache = items
        self._pref_cells = []
        self.prefs_grid.setProperty("cols", None)
        # чистим сетку без призраков (скрываем и открепляем до deleteLater)
        while self.prefs_grid.count():
            it = self.prefs_grid.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        groups: dict[str, list[dict]] = {}
        for it in items:
            groups.setdefault(it.get("category", "прочее"), []).append(it)
        if not items:
            self.prefs_grid.invalidate()
            self.prefs_result.setText(
                "Пока пусто. Пройдите анкету («Пройти анкету заново») или просто "
                "говорите в чате: «я люблю пиццу», «мой любимый фильм — Матрица».")
            return
        pref_icon_map = {
            "кино": "film",
            "игры": "zap",
            "музыка": "volume-up",
            "еда": "coffee",
            "работа": "code",
            "режим": "clock",
            "интересы": "sparkle",
            "люди": "users",
            "характер": "star",
            "места": "globe",
        }
        ordered_cats = list(PREF_CATEGORIES)
        known_cats = {c[0] for c in PREF_CATEGORIES}
        for extra_cat in groups:
            if extra_cat not in known_cats:
                ordered_cats.append((extra_cat, "📌", str(extra_cat).capitalize()))
        for cat, _icon, title in ordered_cats:
            vals = groups.get(cat)
            if not vals:
                continue
            cell = QFrame()
            cell.setObjectName("prefCell")
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(10, 8, 10, 8)
            cv.setSpacing(3)
            head_row = QHBoxLayout()
            head_row.setContentsMargins(0, 0, 0, 0)
            head_row.setSpacing(6)
            ic_lbl = QLabel()
            ic_lbl.setFixedSize(15, 15)
            ic_lbl.setStyleSheet("background: transparent;")
            _pic = _qicon(pref_icon_map.get(cat, "star"))
            if _pic is not None:
                ic_lbl.setPixmap(_pic.pixmap(14, 14))
                head_row.addWidget(ic_lbl, 0, Qt.AlignVCenter)
            cap2 = QLabel(str(title))
            cap2.setWordWrap(True)
            cap2.setStyleSheet(f"color:{ACCENT_TEXT}; font-weight:700; font-size:12px;"
                               "background: transparent;")
            head_row.addWidget(cap2, 1)
            cv.addLayout(head_row)
            for it_ in vals[:5]:
                lab = QLabel(f"• {it_['value']}")
                lab.setWordWrap(True)
                lab.setStyleSheet(f"color:{TEXT1}; font-size:12px; background: transparent;")
                cv.addWidget(lab)
            if len(vals) > 5:
                more = QLabel(f"…и ещё {len(vals) - 5}")
                more.setStyleSheet(f"color:{TEXT2}; font-size:11px; background: transparent;")
                cv.addWidget(more)
            self._pref_cells.append(cell)
        self._reflow_memory_grids()
        self.prefs_grid.invalidate()
        self.prefs_grid.activate()
        self.prefs_result.setText(
            f"Предпочтений: {len(items)} в {len(groups)} категориях. Это приватные данные "
            f"профиля «{self._profile_v}» — хранятся только на этом компьютере.")

    def _pref_add_clicked(self) -> None:
        cats = [c[0] for c in PREF_CATEGORIES]
        cat, ok = QInputDialog.getItem(
            self, "Добавить предпочтение", "Категория:", cats, 6, False)
        if not ok:
            return
        val, ok = QInputDialog.getText(
            self, "Добавить предпочтение", f"Что записать в «{cat}»:")
        if ok and val.strip():
            self.bus.send({"type": "prefs.add", "category": cat, "value": val.strip()})

    def _pref_delete_clicked(self) -> None:
        # удаление через диалог выбора значения (сетка — только просмотр)
        if not self._prefs_cache:
            self.prefs_result.setText("Пока нечего удалять — список предпочтений пуст.")
            return
        rows = [f"[{it['category']}] {it['value']}" for it in self._prefs_cache]
        val, ok = QInputDialog.getItem(
            self, "Удалить предпочтение", "Что удалить:", rows, 0, False)
        if not ok:
            return
        idx = rows.index(val)
        self.bus.send({"type": "prefs.delete", "id": self._prefs_cache[idx]["id"]})

    def _mem_fill_facts(self, items: list[dict]) -> None:
        lst = getattr(self, "mem_facts_list", None)
        if lst is None:
            return
        lst.clear()
        self._mem_facts_cache = list(items or [])
        for it in self._mem_facts_cache[:80]:
            nid = it.get("id")
            topic = f"[{it['topic']}] " if it.get("topic") else ""
            txt = str(it.get("content") or "").strip()
            row = QListWidgetItem(f"#{nid} · {topic}{txt[:280]}")
            row.setToolTip(txt)
            row.setData(Qt.UserRole, nid)
            row.setData(Qt.UserRole + 1, txt)
            lst.addItem(row)

    def _mem_fact_edit_clicked(self) -> None:
        lst = getattr(self, "mem_facts_list", None)
        item = lst.currentItem() if lst is not None else None
        if item is None:
            return
        nid = item.data(Qt.UserRole)
        cur_txt = str(item.data(Qt.UserRole + 1) or "")
        new_txt, ok = QInputDialog.getText(
            self, "Редактировать факт памяти", f"Факт #{nid}:", text=cur_txt
        )
        if ok and new_txt.strip() and nid is not None:
            self.bus.send({"type": "mind.action", "action": "edit", "id": int(nid), "content": new_txt.strip()})

    def _mem_fact_del_clicked(self) -> None:
        lst = getattr(self, "mem_facts_list", None)
        item = lst.currentItem() if lst is not None else None
        if item is None:
            return
        nid = item.data(Qt.UserRole)
        if nid is not None:
            self.bus.send({"type": "mind.action", "action": "forget", "id": int(nid)})

    def _clear_memory(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Очистка памяти")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Стереть диалоги профиля «{self._profile_v}»?")
        box.setInformativeText(
            "Будут удалены только беседы ЭТОГО профиля — история и память других "
            "профилей останутся на месте. Это необратимо.")
        yes = box.addButton("Стереть", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "memory.clear"})
            self._clear_chat()
            self._append_bubble("noah", "Память этого профиля очищена. Начнём с чистого листа!", brain="система")
            self.bus.send({"type": "stats.get"})

    # ================================================================== РАЗУМ
    def _mind_page(self) -> QWidget:
        # см. также 7 новых страниц ниже (_studio_page .. _mind_pro_page)
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)

        cap = QLabel("Разум")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Разум Ной — память, идеи и модули саморазвития. Ной сам "
                     "запоминает факты о вас, придумывает идеи и может запускать "
                     "модули самоанализа. Всё локально, в SQLite data/mind/.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "mind.sub", "text")
        v.addWidget(sub)

        # ---------------- статус разума
        status_card = self._card()
        sv = QVBoxLayout(status_card)
        sv.setContentsMargins(16, 14, 16, 14)
        sv.setSpacing(6)
        sv.addWidget(self._card_title("Состояние разума", "mind.status_title"))
        self.mind_status_v = QLabel("Загрузка…")
        self.mind_status_v.setObjectName("heroSub")
        self.mind_status_v.setWordWrap(True)
        sv.addWidget(self.mind_status_v)
        srow = QHBoxLayout()
        b_evolve = QPushButton("Саморазвитие: —")
        b_evolve.setObjectName("ghost")
        b_evolve.setCursor(Qt.PointingHandCursor)
        b_evolve.setToolTip("Включить/выключить циклы самоанализа (раз в 30 минут)")
        b_evolve.clicked.connect(self._mind_toggle_evolve)
        b_review = QPushButton("Проверить себя")
        b_review.setObjectName("ghost")
        b_review.setCursor(Qt.PointingHandCursor)
        b_review.setToolTip("Запустить цикл самоанализа прямо сейчас")
        b_review.clicked.connect(self._mind_review)
        self._reg_i18n(b_review, "mind.review_btn", "text")
        srow.addWidget(b_evolve)
        srow.addWidget(b_review)
        srow.addStretch(1)
        sv.addLayout(srow)
        self.mind_evolve_btn = b_evolve
        v.addWidget(status_card)

        # ---------------- память (факты)
        mem_card = self._card()
        mv = QVBoxLayout(mem_card)
        mv.setContentsMargins(16, 14, 16, 14)
        mv.setSpacing(8)
        mhead = QHBoxLayout()
        mhead.addWidget(self._card_title("Память — факты и размышления"))
        mhead.addStretch(1)
        b_remember = QPushButton("＋ Запомнить факт")
        b_remember.setObjectName("ghost")
        b_remember.setCursor(Qt.PointingHandCursor)
        b_remember.clicked.connect(self._mind_add_note)
        mhead.addWidget(b_remember)
        mv.addLayout(mhead)
        self.mind_notes_v = QLabel("Загрузка…")
        self.mind_notes_v.setObjectName("pageSub")
        self.mind_notes_v.setWordWrap(True)
        mv.addWidget(self.mind_notes_v)
        self.mind_notes_list = QListWidget()
        self.mind_notes_list.setObjectName("mindList")
        self.mind_notes_list.setWordWrap(True)
        self.mind_notes_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mind_notes_list.setMinimumHeight(140)
        mv.addWidget(self.mind_notes_list, 1)
        mnrow = QHBoxLayout()
        self.mind_note_text = QLineEdit()
        self.mind_note_text.setPlaceholderText("Факт, который Ной должен запомнить…")
        mnrow.addWidget(self.mind_note_text, 1)
        b_note_add = QPushButton("Запомнить")
        b_note_add.setObjectName("ghost")
        b_note_add.setCursor(Qt.PointingHandCursor)
        b_note_add.clicked.connect(self._mind_add_note)
        mnrow.addWidget(b_note_add)
        mv.addLayout(mnrow)
        b_note_del = QPushButton("Удалить выбранный факт")
        b_note_del.setObjectName("danger")
        b_note_del.setCursor(Qt.PointingHandCursor)
        b_note_del.clicked.connect(self._mind_del_note)
        mv.addWidget(b_note_del)
        v.addWidget(mem_card)

        # ---------------- идеи
        ide_card = self._card()
        iv = QVBoxLayout(ide_card)
        iv.setContentsMargins(16, 14, 16, 14)
        iv.setSpacing(8)
        iv.addWidget(self._card_title("Идеи — что Ной придумал"))
        self.mind_ideas_v = QLabel("Загрузка…")
        self.mind_ideas_v.setObjectName("pageSub")
        self.mind_ideas_v.setWordWrap(True)
        iv.addWidget(self.mind_ideas_v)
        self.mind_ideas_list = QListWidget()
        self.mind_ideas_list.setObjectName("mindList")
        self.mind_ideas_list.setWordWrap(True)
        self.mind_ideas_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mind_ideas_list.setMinimumHeight(120)
        iv.addWidget(self.mind_ideas_list, 1)
        irow = QHBoxLayout()
        self.mind_idea_text = QLineEdit()
        self.mind_idea_text.setPlaceholderText("Идея (Ной придумывает автоматически и по вашей просьбе)…")
        irow.addWidget(self.mind_idea_text, 1)
        b_idea_add = QPushButton("＋ Сказать идею")
        b_idea_add.setObjectName("ghost")
        b_idea_add.setCursor(Qt.PointingHandCursor)
        b_idea_add.clicked.connect(self._mind_add_idea)
        irow.addWidget(b_idea_add)
        iv.addLayout(irow)
        iroww = QHBoxLayout()
        b_idea_approve = QPushButton("Одобрить выбранную")
        b_idea_approve.setObjectName("ghost")
        b_idea_approve.setCursor(Qt.PointingHandCursor)
        b_idea_approve.clicked.connect(self._mind_approve_idea)
        b_idea_done = QPushButton("Выполнено")
        b_idea_done.setObjectName("ghost")
        b_idea_done.setCursor(Qt.PointingHandCursor)
        b_idea_done.clicked.connect(self._mind_done_idea)
        b_idea_reject = QPushButton("Отклонить")
        b_idea_reject.setObjectName("danger")
        b_idea_reject.setCursor(Qt.PointingHandCursor)
        b_idea_reject.clicked.connect(self._mind_reject_idea)
        iroww.addWidget(b_idea_approve)
        iroww.addWidget(b_idea_done)
        iroww.addWidget(b_idea_reject)
        iv.addLayout(iroww)
        v.addWidget(ide_card)

        # ---------------- модули
        mod_card = self._card()
        odv = QVBoxLayout(mod_card)
        odv.setContentsMargins(16, 14, 16, 14)
        odv.setSpacing(8)
        odv.addWidget(self._card_title("Модули саморазвития"))
        self.mind_modules_v = QLabel("Загрузка…")
        self.mind_modules_v.setObjectName("pageSub")
        self.mind_modules_v.setWordWrap(True)
        odv.addWidget(self.mind_modules_v)
        self.mind_modules_list = QListWidget()
        self.mind_modules_list.setObjectName("mindList")
        odv.addWidget(self.mind_modules_list, 1)
        mrow = QHBoxLayout()
        b_mod_run = QPushButton("Запустить выбранный модуль")
        b_mod_run.setObjectName("ghost")
        b_mod_run.setCursor(Qt.PointingHandCursor)
        b_mod_run.clicked.connect(self._mind_run_module)
        mrow.addWidget(b_mod_run)
        mrow.addStretch(1)
        odv.addLayout(mrow)
        self.mind_mod_result = QLabel("")
        self.mind_mod_result.setObjectName("pageSub")
        self.mind_mod_result.setWordWrap(True)
        odv.addWidget(self.mind_mod_result)
        v.addWidget(mod_card)

        # ---------------- граф знаний (v0.33.27 + Блок 3 интерактивный холст)
        gr_card = self._card()
        gv = QVBoxLayout(gr_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(8)
        ghead = FlowLayout(margin=0, spacing=8)
        _g_title = self._card_title("Граф знаний — связи между сущностями")
        ghead.addWidget(_g_title)
        b_gsync = QPushButton("↻ Синхронизировать из памяти")
        b_gsync.setObjectName("ghost")
        b_gsync.setCursor(Qt.PointingHandCursor)
        b_gsync.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_gsync.clicked.connect(self._mind_graph_sync)
        ghead.addWidget(b_gsync)
        b_gstat = QPushButton("Статистика")
        b_gstat.setObjectName("ghost")
        b_gstat.setCursor(Qt.PointingHandCursor)
        b_gstat.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_gstat.clicked.connect(self._mind_graph_stats)
        ghead.addWidget(b_gstat)
        gv.addLayout(ghead)
        self.mind_graph_text = QLineEdit()
        self.mind_graph_text.setPlaceholderText("Сущность: например «Пользователь» или «Ной»")
        self.mind_graph_text.setFixedHeight(38)
        gv.addWidget(self.mind_graph_text)
        grow = QHBoxLayout()
        b_gfind = QPushButton("Найти в графе")
        b_gfind.setObjectName("ghost")
        b_gfind.setCursor(Qt.PointingHandCursor)
        b_gfind.clicked.connect(self._mind_graph_find)
        grow.addWidget(b_gfind)
        grow.addStretch(1)
        gv.addLayout(grow)
        try:
            from noah.knowledge_graph_view import create_knowledge_graph_canvas
            self.mind_graph_canvas = create_knowledge_graph_canvas(gr_card)
            self.mind_graph_canvas.nodeSelected.connect(self._on_graph_node_selected)
            gv.addWidget(self.mind_graph_canvas)
        except Exception:
            self.mind_graph_canvas = None
        self.mind_graph_v = QLabel("Граф знаний: вызовите статистику или поищите сущность.")
        self.mind_graph_v.setObjectName("pageSub")
        self.mind_graph_v.setWordWrap(True)
        gv.addWidget(self.mind_graph_v)
        v.addWidget(gr_card)

        # ---------------- пул агентов, метрики IPW и MCP
        ag_card = self._card()
        agv = QVBoxLayout(ag_card)
        agv.setContentsMargins(16, 14, 16, 14)
        agv.setSpacing(8)
        ahead = QHBoxLayout()
        ahead.addWidget(self._card_title("Пул агентов, IPW и MCP (Мозг v2)"))
        ahead.addStretch(1)
        b_ag_ref = QPushButton("↻ Обновить пул")
        b_ag_ref.setObjectName("ghost")
        b_ag_ref.setCursor(Qt.PointingHandCursor)
        b_ag_ref.clicked.connect(self._refresh_agents_pool)
        ahead.addWidget(b_ag_ref)
        agv.addLayout(ahead)
        self.mind_agents_v = QLabel("Пул агентов: загрузка статуса, IPW и MCP…")
        self.mind_agents_v.setObjectName("pageSub")
        self.mind_agents_v.setWordWrap(True)
        agv.addWidget(self.mind_agents_v)
        self.mind_agents_list = QListWidget()
        self.mind_agents_list.setObjectName("mindList")
        agv.addWidget(self.mind_agents_list, 1)
        self.mind_agent_goal = QLineEdit()
        self.mind_agent_goal.setPlaceholderText("Сложная задача для планировщика и под-агентов…")
        self.mind_agent_goal.setFixedHeight(38)
        agv.addWidget(self.mind_agent_goal)
        agrow = FlowLayout(margin=0, spacing=8)
        b_ag_plan = QPushButton("Составить план")
        b_ag_plan.setObjectName("ghost")
        b_ag_plan.setCursor(Qt.PointingHandCursor)
        b_ag_plan.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_ag_plan.clicked.connect(self._agents_plan_clicked)
        b_ag_run = QPushButton("▶ Запустить пул")
        b_ag_run.setObjectName("ghost")
        b_ag_run.setCursor(Qt.PointingHandCursor)
        b_ag_run.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_ag_run.clicked.connect(self._agents_run_clicked)
        b_ag_cancel = QPushButton("Отменить задачу")
        b_ag_cancel.setObjectName("danger")
        b_ag_cancel.setCursor(Qt.PointingHandCursor)
        b_ag_cancel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_ag_cancel.clicked.connect(self._agents_cancel_clicked)
        agrow.addWidget(b_ag_plan)
        agrow.addWidget(b_ag_run)
        agrow.addWidget(b_ag_cancel)
        agv.addLayout(agrow)
        v.addWidget(ag_card)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        # запоминаем элементы для обновления
        self._mind_cache = {}
        return w

    # -------------------------------------------------------------- работа разума
    def _refresh_mind(self) -> None:
        self.bus.send({"type": "mind.status"})
        self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
        self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
        self.bus.send({"type": "mind.list", "kind": "modules"})
        self.bus.send({"type": "mind.action", "action": "graph_stats"})
        self.bus.send({"type": "mind.action", "action": "graph_snapshot"})
        self.bus.send({"type": "agents.status"})

    def _refresh_agents_pool(self) -> None:
        self.bus.send({"type": "agents.status"})

    def _agents_plan_clicked(self) -> None:
        goal = self.mind_agent_goal.text().strip()
        if not goal:
            self._toast(APP_NAME, "Сначала введите цель задачи для планировщика.", 4000)
            return
        self.bus.send({"type": "agents.plan", "goal": goal})

    def _agents_run_clicked(self) -> None:
        goal = self.mind_agent_goal.text().strip()
        if not goal:
            self._toast(APP_NAME, "Сначала введите цель задачи для пула агентов.", 4000)
            return
        self.bus.send({"type": "agents.run", "goal": goal})

    def _agents_cancel_clicked(self) -> None:
        it = self.mind_agents_list.currentItem()
        tid = str(it.data(Qt.UserRole) or "") if it else ""
        if not tid:
            self._toast(APP_NAME, "Выберите задачу в списке пула агентов.", 4000)
            return
        self.bus.send({"type": "agents.cancel", "task_id": tid})

    def _fill_agents_pool(self, pool: dict, ipw: dict | None = None, mcp: dict | None = None) -> None:
        counts = (pool or {}).get("counts") or {}
        ipw_d = ipw or {}
        vram = ipw_d.get("vram") or {}
        mcp_d = mcp or {}
        vram_txt = (
            f"{vram.get('used_gb', 0)}/{vram.get('budget_gb', 5.5)} ГБ ({vram.get('status', '?')})"
            if vram.get("gpu_present") else f"лимит {vram.get('budget_gb', 5.5)} ГБ (CPU/облако)"
        )
        self.mind_agents_v.setText(
            f"Задач: {counts.get('total', 0)} (в работе: {counts.get('running', 0)}, "
            f"подтв.: {counts.get('waiting_confirm', 0)}, готово: {counts.get('done', 0)}) · "
            f"IPW: {ipw_d.get('avg_tps', 0)} tok/с (индекс {ipw_d.get('avg_ipw', 0)}) · "
            f"VRAM: {vram_txt} · MCP: {mcp_d.get('tools_count', 0)} инстр."
        )
        self.mind_agents_list.clear()
        for t in (pool or {}).get("tasks") or []:
            tid = str(t.get("task_id") or "?")
            st = str(t.get("status") or "?")
            goal = str(t.get("goal") or "")[:75]
            steps = t.get("steps") or []
            roles = " → ".join(str(s.get("role") or "?") for s in steps)
            item = QListWidgetItem(f"{tid} [{st}] {goal}  ({roles})")
            item.setData(Qt.UserRole, tid)
            self.mind_agents_list.addItem(item)

    # ================================================================== ЭТАП 3: 7 ТЯЖЁЛЫХ РАЗДЕЛОВ UI
    def _reg_i18n(self, widget, key: str, kind: str = "text"):
        """Зарегистрировать виджет для живой смены языка через _apply_ui_language."""
        if not hasattr(self, "_i18n_bindings") or self._i18n_bindings is None:
            self._i18n_bindings = []
        self._i18n_bindings.append((widget, key, kind))
        return widget

    def _reg_form_row(self, fl_obj: QFormLayout, label_txt: str, field, key: str = ""):
        """Добавить строку в QFormLayout с локализуемым QLabel слева."""
        lbl = QLabel(label_txt)
        fl_obj.addRow(lbl, field)
        if key:
            self._reg_i18n(lbl, key, "text")
        return lbl

    def _browse_into(self, line_edit: QLineEdit, mode: str = "file",
                     caption: str = "Выбор пути", filt: str = "All Files (*)") -> None:
        """Открыть диалог выбора файла или папки и записать путь в QLineEdit."""
        start_dir = line_edit.text().strip() or str(Path.home())
        if mode == "dir":
            chosen = QFileDialog.getExistingDirectory(self, caption, start_dir)
        else:
            chosen, _ = QFileDialog.getOpenFileName(self, caption, start_dir, filt)
        if chosen:
            line_edit.setText(chosen)

    def _wrap_scroll_page(self, title: str, subtitle: str,
                          title_key: str = "", sub_key: str = ""):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)
        scroll = _AdaptiveScrollArea()
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)
        cap = QLabel(title)
        cap.setObjectName("page")
        cap.setWordWrap(True)
        if title_key:
            self._reg_i18n(cap, title_key, "text")
        v.addWidget(cap)
        sub = QLabel(subtitle)
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        if sub_key:
            self._reg_i18n(sub, sub_key, "text")
        v.addWidget(sub)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        return w, v

    def _studio_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Студия (картинки, видео, книги)",
            "Генерация изображений, видео, фильмов, текстов и многоглавых книг (.md/.docx/.pdf/.fb2) "
            "с автовыгрузкой VRAM под тяжёлые движки ComfyUI и MoneyPrinterTurbo.",
            title_key="studio.title",
            sub_key="studio.sub",
        )
        c1 = self._card()
        cv1 = QVBoxLayout(c1)
        cv1.setContentsMargins(16, 14, 16, 14)
        cv1.setSpacing(8)
        cv1.addWidget(self._card_title("Создать медиа или книгу"))
        self.studio_prompt = QLineEdit()
        self.studio_prompt.setPlaceholderText("Промпт / тема книги, фильма, текста или ролика…")
        self._reg_i18n(self.studio_prompt, "studio.prompt_ph", "placeholder")
        cv1.addWidget(self.studio_prompt)
        r1 = QHBoxLayout()
        self.studio_book_title = QLineEdit()
        self.studio_book_title.setPlaceholderText("Название книги (для экспорта книги)")
        self.studio_book_title.setMinimumWidth(180)
        self._reg_i18n(self.studio_book_title, "studio.title_ph", "placeholder")
        self.studio_chapters_lbl = QLabel("Глав:")
        self.studio_chapters_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(self.studio_chapters_lbl, "studio.chapters_lbl", "text")
        self.studio_chapters = QSpinBox()
        self.studio_chapters.setRange(1, 20)
        self.studio_chapters.setValue(3)
        self.studio_chapters.setMinimumWidth(68)
        self.studio_chapters.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.studio_book_fmt = QComboBox()
        self.studio_book_fmt.addItems(["md", "docx", "pdf", "fb2"])
        self.studio_book_fmt.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.studio_book_fmt.setMinimumWidth(82)
        self.studio_book_fmt.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _no_wheel(self.studio_book_fmt)
        r1.addWidget(self.studio_book_title, 2)
        r1.addWidget(self.studio_chapters_lbl)
        r1.addWidget(self.studio_chapters)
        r1.addWidget(self.studio_book_fmt)
        cv1.addLayout(r1)
        r2 = FlowLayout(margin=0, spacing=8)
        self._studio_action_btns: list[QPushButton] = []
        for lbl, key, act in (
            ("🎨 Картинка", "studio.image", "image"),
            ("🎬 Видео", "studio.video", "video"),
            ("🎞 Фильм", "studio.movie", "movie"),
            ("📝 Текст", "studio.text", "text"),
            ("📚 Книга", "studio.book", "book"),
            ("↻ Галерея и движки", "", "status"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            if key:
                self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._studio_send(a))
            r2.addWidget(b)
            if act in ("image", "video", "movie", "text", "book"):
                self._studio_action_btns.append(b)
        b_comfy = QPushButton("▶ ComfyUI")
        b_comfy.setObjectName("ghost")
        b_comfy.setCursor(Qt.PointingHandCursor)
        b_comfy.clicked.connect(lambda: self._studio_send_engine("comfyui", "start"))
        r2.addWidget(b_comfy)
        b_comfy_inst = QPushButton("⬇ Установить ComfyUI")
        b_comfy_inst.setObjectName("ghost")
        b_comfy_inst.setCursor(Qt.PointingHandCursor)
        b_comfy_inst.setToolTip("Установить ComfyUI в папку движков Студии (git clone + pip)")
        b_comfy_inst.clicked.connect(lambda: self._studio_send_engine("comfyui", "install"))
        r2.addWidget(b_comfy_inst)
        b_mp = QPushButton("▶ MoneyPrinter")
        b_mp.setObjectName("ghost")
        b_mp.setCursor(Qt.PointingHandCursor)
        b_mp.clicked.connect(lambda: self._studio_send_engine("moneyprinter", "start"))
        r2.addWidget(b_mp)
        b_mp_inst = QPushButton("⬇ Установить MoneyPrinter")
        b_mp_inst.setObjectName("ghost")
        b_mp_inst.setCursor(Qt.PointingHandCursor)
        b_mp_inst.setToolTip("Установить MoneyPrinterTurbo в папку движков Студии (git clone + pip)")
        b_mp_inst.clicked.connect(lambda: self._studio_send_engine("moneyprinter", "install"))
        r2.addWidget(b_mp_inst)
        self._studio_action_btns.extend([b_comfy, b_comfy_inst, b_mp, b_mp_inst])
        cv1.addLayout(r2)
        self.studio_prog = QProgressBar()
        self.studio_prog.setRange(0, 100)
        self.studio_prog.setValue(0)
        self.studio_prog.setTextVisible(False)
        self.studio_prog.hide()
        cv1.addWidget(self.studio_prog)
        self.studio_out = QPlainTextEdit()
        self.studio_out.setReadOnly(True)
        self.studio_out.setMinimumHeight(140)
        cv1.addWidget(self.studio_out)
        gal_row = QHBoxLayout()
        gal_lbl = QLabel("Локальная галерея (двойной клик откроет файл):")
        gal_lbl.setObjectName("pageSub")
        self._reg_i18n(gal_lbl, "studio.gallery", "text")
        gal_row.addWidget(gal_lbl, 1)
        b_gal_open = QPushButton("📂 Открыть файл")
        b_gal_open.setObjectName("ghost")
        b_gal_open.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_gal_open, "btn.open", "text")
        b_gal_open.clicked.connect(self._studio_open_selected)
        gal_row.addWidget(b_gal_open)
        cv1.addLayout(gal_row)
        self.studio_gallery_list = QListWidget()
        self.studio_gallery_list.setMinimumHeight(120)
        self.studio_gallery_list.itemDoubleClicked.connect(lambda _it: self._studio_open_selected())
        cv1.addWidget(self.studio_gallery_list)
        v.addWidget(c1)
        v.addStretch(1)
        return w

    def _studio_set_busy(self, busy: bool) -> None:
        for b in getattr(self, "_studio_action_btns", []) or []:
            try:
                b.setEnabled(not busy)
            except Exception:
                pass

    def _studio_send_engine(self, engine: str, sub: str = "start") -> None:
        self._studio_set_busy(True)
        if hasattr(self, "studio_prog"):
            self.studio_prog.setValue(10)
            self.studio_prog.show()
        if hasattr(self, "studio_out"):
            verb = "Устанавливаю" if sub == "install" else "Запускаю"
            self.studio_out.setPlainText(f"{verb} движок {engine}…")
        self.bus.send({
            "type": "studio.action",
            "action": "engine",
            "sub": sub,
            "engine": engine,
        })

    def _studio_open_selected(self) -> None:
        lst = getattr(self, "studio_gallery_list", None)
        if lst is None or lst.currentItem() is None:
            self._toast(APP_NAME, "Выберите файл в галерее Студии.", 3000)
            return
        it = lst.currentItem()
        p = str(it.data(Qt.UserRole) or "").strip()
        if not p:
            txt = it.text()
            if "(" in txt and txt.endswith(")"):
                p = txt.rsplit("(", 1)[-1][:-1].strip()
        if p and p.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(p))
        elif p and Path(p).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        elif p:
            self.bus.send({"type": "studio.action", "action": "open", "path": p})

    def _studio_send(self, action: str) -> None:
        if action in ("image", "video", "movie", "text", "book", "engine"):
            self._studio_set_busy(True)
        if hasattr(self, "studio_prog"):
            if action in ("image", "video", "movie", "text", "book", "engine"):
                self.studio_prog.setValue(8)
                self.studio_prog.show()
            else:
                self.studio_prog.hide()
        if hasattr(self, "studio_out") and action != "status":
            self.studio_out.setPlainText("Выполняю запрос в Студии…")
        ch = int(self.studio_chapters.value()) if hasattr(self, "studio_chapters") else 3
        prompt_val = self.studio_prompt.text().strip()
        self.bus.send({
            "type": "studio.action",
            "action": action,
            "prompt": prompt_val,
            "script": prompt_val,
            "title": self.studio_book_title.text().strip(),
            "chapters": ch,
            "fmt": self.studio_book_fmt.currentText(),
        })

    def _appgen_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Генератор приложений (Appgen)",
            "Full-stack генерация через LLM + двухфазное код-ревью, окно прогресса, "
            "живой раннер с логами, автоисправление ошибок, темы и ветки дизайна.",
            title_key="appgen.title",
            sub_key="appgen.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Проект и управление"))
        r_in = FlowLayout(margin=0, spacing=8)
        self.appgen_name = QLineEdit()
        self.appgen_name.setPlaceholderText("Имя приложения (пусто — придумаю сам из описания)")
        self.appgen_name.setMinimumWidth(240)
        self._reg_i18n(self.appgen_name, "appgen.name_ph", "placeholder")
        self.appgen_kind = QComboBox()
        self.appgen_kind.addItems(["web", "fullstack", "python"])
        _no_wheel(self.appgen_kind)
        self.appgen_tpl = QComboBox()
        self.appgen_tpl.addItems(["default", "landing", "dashboard", "portfolio", "tool", "store"])
        _no_wheel(self.appgen_tpl)
        self.appgen_theme = QComboBox()
        self.appgen_theme.addItems(["ocean", "emerald", "sunset", "dark", "light"])
        _no_wheel(self.appgen_theme)
        r_in.addWidget(self.appgen_name)
        r_in.addWidget(self.appgen_kind)
        r_in.addWidget(self.appgen_tpl)
        r_in.addWidget(self.appgen_theme)
        cv.addLayout(r_in)
        self.appgen_desc = QLineEdit()
        self.appgen_desc.setPlaceholderText("ТЗ / описание: что должно делать приложение…")
        self._reg_i18n(self.appgen_desc, "appgen.prompt_ph", "placeholder")
        cv.addWidget(self.appgen_desc)
        self.appgen_design_query = QLineEdit()
        self.appgen_design_query.setPlaceholderText(
            "UI/UX Pro Max запрос (напр. fintech dark glassmorphism dashboard, необязательно)…"
        )
        cv.addWidget(self.appgen_design_query)
        self.appgen_prog = QProgressBar()
        self.appgen_prog.setRange(0, 100)
        self.appgen_prog.setValue(0)
        self.appgen_prog.setTextVisible(False)
        cv.addWidget(self.appgen_prog)
        rb = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("⚡ Создать", "appgen.generate", "generate"),
            ("▶ Запустить", "appgen.start", "start"),
            ("■ Стоп", "appgen.stop", "stop"),
            ("🎨 Применить тему", "", "style"),
            ("✨ UI/UX Дизайн", "", "ui_ux_design"),
            ("📜 Логи", "", "logs"),
            ("🛠 Исправить ошибку", "", "autofix"),
            ("🌿 Сохранить ветку", "", "branch"),
            ("↻ Список", "appgen.list", "list"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            if key:
                self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._appgen_send(a))
            rb.addWidget(b)
        self.appgen_open_url_btn = QPushButton("🌐 Открыть в браузере")
        self.appgen_open_url_btn.setObjectName("ghost")
        self.appgen_open_url_btn.setCursor(Qt.PointingHandCursor)
        self.appgen_open_url_btn.setEnabled(False)
        self.appgen_open_url_btn.clicked.connect(self._appgen_open_url)
        rb.addWidget(self.appgen_open_url_btn)
        b_app_dir = QPushButton("📂 Папка")
        b_app_dir.setObjectName("ghost")
        b_app_dir.setCursor(Qt.PointingHandCursor)
        b_app_dir.setToolTip("Открыть папку с созданными приложениями")
        b_app_dir.clicked.connect(self._appgen_open_folder)
        rb.addWidget(b_app_dir)
        cv.addLayout(rb)
        apps_hdr = QLabel("Созданные приложения (клик — выбрать, двойной клик — запустить):")
        apps_hdr.setObjectName("pageSub")
        cv.addWidget(apps_hdr)
        self.appgen_apps_list = QListWidget()
        self.appgen_apps_list.setMinimumHeight(92)
        self.appgen_apps_list.setMaximumHeight(130)
        self.appgen_apps_list.setStyleSheet(
            f"QListWidget {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}"
        )
        self.appgen_apps_list.itemClicked.connect(self._appgen_select_item)
        self.appgen_apps_list.itemDoubleClicked.connect(
            lambda it: (self._appgen_select_item(it), self._appgen_send("start"))
        )
        cv.addWidget(self.appgen_apps_list)
        self.appgen_out = QPlainTextEdit()
        self.appgen_out.setReadOnly(True)
        self.appgen_out.setMinimumHeight(180)
        cv.addWidget(self.appgen_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _appgen_select_item(self, it) -> None:
        if it is None:
            return
        slug = str(it.data(Qt.UserRole) or it.text().split(" ", 1)[0]).strip()
        self.appgen_name.setText(slug)
        self._appgen_last_url = ""
        try:
            from noah.actions.appgen import _path
            app_dir = _path(slug)
            self._appgen_last_dir = app_dir
            idx = os.path.join(app_dir, "index.html")
            if os.path.isfile(idx):
                self._appgen_last_entry = idx
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(True)
            else:
                self._appgen_last_entry = ""
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(False)
        except Exception:
            pass

    def _appgen_open_url(self) -> None:
        url = str(getattr(self, "_appgen_last_url", "") or "").strip()
        if url:
            QDesktopServices.openUrl(QUrl(url))
            return
        entry = str(getattr(self, "_appgen_last_entry", "") or "").strip()
        if entry and Path(entry).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(entry))
            return
        slug = self.appgen_name.text().strip()
        if slug:
            try:
                from noah.actions.appgen import _path
                idx = os.path.join(_path(slug), "index.html")
                if os.path.isfile(idx):
                    QDesktopServices.openUrl(QUrl.fromLocalFile(idx))
                    return
            except Exception:
                pass
        self._toast(APP_NAME, "Сначала создайте или запустите приложение.", 3000)

    def _appgen_open_folder(self) -> None:
        try:
            from noah.actions.appgen import _apps_dir, _path
            slug = self.appgen_name.text().strip()
            target = _path(slug) if (slug and os.path.isdir(_path(slug))) else _apps_dir()
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть папку: {exc}", 3000)

    def _appgen_send(self, action: str) -> None:
        slug = self.appgen_name.text().strip()
        if action in ("start", "stop", "logs", "autofix", "style", "branch", "files") and not slug:
            if hasattr(self, "appgen_out"):
                self.appgen_out.setPlainText("Сначала выберите приложение из списка или введите его имя.")
            return
        if hasattr(self, "appgen_prog") and action == "generate":
            self.appgen_prog.setValue(5)
        if hasattr(self, "appgen_out") and action not in ("list", "logs"):
            self.appgen_out.setPlainText("Выполняю операцию…")
        msg = {
            "type": "appgen.action",
            "action": action,
            "name": slug,
            "slug": slug,
            "description": self.appgen_desc.text().strip(),
            "design_query": (
                self.appgen_design_query.text().strip()
                if hasattr(self, "appgen_design_query") else ""
            ),
            "kind": self.appgen_kind.currentText(),
            "template": self.appgen_tpl.currentText(),
            "theme": self.appgen_theme.currentText() if hasattr(self, "appgen_theme") else "ocean",
        }
        if action == "branch":
            msg["sub"] = "save"
            msg["branch"] = "variant-1"
        self.bus.send(msg)

    def _archmap_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Карта архитектуры (Archmap)",
            "Построение графа зависимостей проекта или текстового описания в SVG, PNG "
            "и интерактивный оффлайновый HTML-просмотрщик с zoom/pan и инспектором.",
            title_key="archmap.title",
            sub_key="archmap.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        repo_row = QHBoxLayout()
        self.archmap_repo = QLineEdit()
        self.archmap_repo.setPlaceholderText("Путь к локальной папке или GitHub URL (пусто — пакет Ноя)")
        self._reg_i18n(self.archmap_repo, "archmap.root_ph", "placeholder")
        b_repo_browse = QPushButton("📁 Обзор…")
        b_repo_browse.setObjectName("ghost")
        b_repo_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_repo_browse, "btn.browse", "text")
        b_repo_browse.clicked.connect(
            lambda: self._browse_into(self.archmap_repo, mode="dir", caption="Выберите папку проекта")
        )
        repo_row.addWidget(self.archmap_repo, 1)
        repo_row.addWidget(b_repo_browse)
        cv.addLayout(repo_row)
        self.archmap_desc = QLineEdit()
        self.archmap_desc.setPlaceholderText("Или описание: Gateway -> Auth -> Postgres; Worker -> Redis")
        cv.addWidget(self.archmap_desc)
        r = FlowLayout(margin=0, spacing=8)
        b_gen = QPushButton("🗺 Построить (SVG + HTML)")
        b_gen.setObjectName("ghost")
        b_gen.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_gen, "archmap.build", "text")
        b_gen.clicked.connect(self._archmap_build_clicked)
        b_svg = QPushButton("🖼 Открыть SVG")
        b_svg.setObjectName("ghost")
        b_svg.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_svg, "archmap.svg", "text")
        b_svg.clicked.connect(self._open_archmap_svg)
        b_open = QPushButton("🌐 Открыть HTML-карту")
        b_open.setObjectName("ghost")
        b_open.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_open, "archmap.html", "text")
        b_open.clicked.connect(self._open_archmap_html)
        r.addWidget(b_gen)
        r.addWidget(b_svg)
        r.addWidget(b_open)
        cv.addLayout(r)
        self._archmap_html_path = ""
        self._archmap_svg_path = ""
        self.archmap_out = QPlainTextEdit()
        self.archmap_out.setReadOnly(True)
        self.archmap_out.setMinimumHeight(180)
        cv.addWidget(self.archmap_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _archmap_build_clicked(self) -> None:
        if hasattr(self, "archmap_out"):
            self.archmap_out.setPlainText("Строю карту архитектуры…")
        self.bus.send({
            "type": "archmap.action",
            "action": "generate",
            "fmt": "svg",
            "repo_path": self.archmap_repo.text().strip(),
            "description": self.archmap_desc.text().strip(),
        })

    def _open_archmap_html(self) -> None:
        p = str(getattr(self, "_archmap_html_path", "") or "")
        if p and Path(p).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            self._toast(APP_NAME, "Сначала постройте карту архитектуры.", 4000)

    def _open_archmap_svg(self) -> None:
        p = str(getattr(self, "_archmap_svg_path", "") or "")
        if p and Path(p).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            self._toast(APP_NAME, "Сначала постройте карту архитектуры (SVG).", 4000)

    def _security_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Безопасность, Песочница и Обслуживание",
            "Единый центр: статус Надзирателя (DLP + whitelist + автоадаптация), Песочница, "
            "аудит кода, URL и файлов, скан хвостов/карантин, бэкапы ОС и игровых сейвов.",
            title_key="security.title",
            sub_key="security.sub",
        )
        # Живая панель Надзирателя и сетевого белого списка
        g_card = self._card()
        gv = QVBoxLayout(g_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(8)
        gv.addWidget(self._card_title("🛡 Надзиратель и сетевой белый список"))
        self.lbl_sec_guard_status = QLabel("Загрузка статуса Надзирателя…")
        self.lbl_sec_guard_status.setObjectName("heroSub")
        self.lbl_sec_guard_status.setWordWrap(True)
        gv.addWidget(self.lbl_sec_guard_status)

        g_top = FlowLayout(margin=0, spacing=8)
        self.cb_sec_auto_adapt = QCheckBox("Автоадаптация белых списков (безопасные сервисы из настроек)")
        try:
            self.cb_sec_auto_adapt.setChecked(supervisor_mod.is_auto_adapt_enabled())
        except Exception:
            self.cb_sec_auto_adapt.setChecked(True)
        self.cb_sec_auto_adapt.toggled.connect(self._sec_auto_adapt_toggled)
        g_top.addWidget(self.cb_sec_auto_adapt)
        self.cb_sec_allow_safe_sites = QCheckBox("Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)")
        try:
            self.cb_sec_allow_safe_sites.setChecked(supervisor_mod.is_allow_all_safe_sites())
        except Exception:
            self.cb_sec_allow_safe_sites.setChecked(False)
        self.cb_sec_allow_safe_sites.toggled.connect(self._sec_allow_safe_toggled)
        g_top.addWidget(self.cb_sec_allow_safe_sites)
        btn_adapt_now = QPushButton("⚡ Адаптировать сейчас")
        btn_adapt_now.setObjectName("ghost")
        btn_adapt_now.setCursor(Qt.PointingHandCursor)
        btn_adapt_now.clicked.connect(self._adapt_hosts_clicked)
        g_top.addWidget(btn_adapt_now)
        btn_blocks = QPushButton("🚫 Блокировки")
        btn_blocks.setObjectName("ghost")
        btn_blocks.setCursor(Qt.PointingHandCursor)
        btn_blocks.clicked.connect(self._show_whitelist_blocks)
        g_top.addWidget(btn_blocks)
        btn_ext_links = QPushButton("🔗 Ссылки (HF / GitHub / 3D)")
        btn_ext_links.setObjectName("ghost")
        btn_ext_links.setCursor(Qt.PointingHandCursor)
        btn_ext_links.clicked.connect(self._show_external_links_clicked)
        g_top.addWidget(btn_ext_links)
        gv.addLayout(g_top)

        g_cand = QHBoxLayout()
        self.ed_sec_host = QLineEdit()
        self.ed_sec_host.setPlaceholderText("Домен или URL для проверки / добавления (например: api.groq.com)")
        self.ed_sec_host.setMinimumWidth(180)
        g_cand.addWidget(self.ed_sec_host, 1)
        btn_assess = QPushButton("🔎 Проверить домен")
        btn_assess.setObjectName("ghost")
        btn_assess.setCursor(Qt.PointingHandCursor)
        btn_assess.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_assess.clicked.connect(self._sec_assess_host_clicked)
        g_cand.addWidget(btn_assess)
        btn_sec_add = QPushButton("➕ Добавить в whitelist")
        btn_sec_add.setCursor(Qt.PointingHandCursor)
        btn_sec_add.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_sec_add.clicked.connect(self._sec_add_host_clicked)
        g_cand.addWidget(btn_sec_add)
        gv.addLayout(g_cand)
        v.addWidget(g_card)

        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        url_row = QHBoxLayout()
        self.ed_sec_url = QLineEdit()
        self.ed_sec_url.setPlaceholderText("URL или домен для аудита безопасности (https://…)")
        self.ed_sec_url.setMinimumWidth(180)
        self._reg_i18n(self.ed_sec_url, "security.url_ph", "placeholder")
        b_url_chk = QPushButton("🌐 Проверить URL")
        b_url_chk.setObjectName("ghost")
        b_url_chk.setCursor(Qt.PointingHandCursor)
        b_url_chk.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_url_chk, "security.audit_url", "text")
        b_url_chk.clicked.connect(lambda: self.bus.send({
            "type": "security.action", "action": "audit_url",
            "url": self.ed_sec_url.text().strip(),
        }))
        url_row.addWidget(self.ed_sec_url, 1)
        url_row.addWidget(b_url_chk)
        cv.addLayout(url_row)

        file_row = QHBoxLayout()
        self.ed_sec_audit_path = QLineEdit()
        self.ed_sec_audit_path.setPlaceholderText("Путь к файлу или архиву для анализа…")
        self.ed_sec_audit_path.setMinimumWidth(180)
        self._reg_i18n(self.ed_sec_audit_path, "security.file_ph", "placeholder")
        b_sec_browse = QPushButton("📁 Обзор…")
        b_sec_browse.setObjectName("ghost")
        b_sec_browse.setCursor(Qt.PointingHandCursor)
        b_sec_browse.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_sec_browse, "btn.browse", "text")
        b_sec_browse.clicked.connect(
            lambda: self._browse_into(self.ed_sec_audit_path, mode="file", caption="Файл для аудита")
        )
        b_file_chk = QPushButton("🧪 Проверить файл")
        b_file_chk.setObjectName("ghost")
        b_file_chk.setCursor(Qt.PointingHandCursor)
        b_file_chk.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_file_chk, "security.audit_file", "text")
        b_file_chk.clicked.connect(lambda: self.bus.send({
            "type": "security.action", "action": "audit_file",
            "path": self.ed_sec_audit_path.text().strip(),
        }))
        file_row.addWidget(self.ed_sec_audit_path, 1)
        file_row.addWidget(b_sec_browse)
        file_row.addWidget(b_file_chk)
        cv.addLayout(file_row)

        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("🛡 Статус защиты", "security.status", "status"),
            ("⚡ Отчёт адаптации", "security.adapt", "adapt_whitelist"),
            ("🔍 Аудит кода", "security.audit", "audit"),
            ("🧹 Скан хвостов", "security.leftovers", "leftovers_scan"),
            ("💾 Бэкап ОС", "security.backup", "os_backup"),
            ("🎮 Сейвы игр", "security.saves", "game_saves"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "security.action", "action": a,
            }))
            r.addWidget(b)
        b_game_coach = QPushButton("🎯 Игровой коуч")
        b_game_coach.setObjectName("ghost")
        b_game_coach.setCursor(Qt.PointingHandCursor)
        b_game_coach.setToolTip("Определить игру, снять экран и дать честную подсказку.")
        b_game_coach.clicked.connect(lambda: self.bus.send({
            "type": "game_coach.action", "action": "coach",
        }))
        r.addWidget(b_game_coach)

        b_bug_hunters = QPushButton("🐞 Охотники за багами")
        b_bug_hunters.setObjectName("ghost")
        b_bug_hunters.setCursor(Qt.PointingHandCursor)
        b_bug_hunters.setToolTip(
            "Запустить 3 параллельных read-only охотников за багами и собрать HTML-отчёт."
        )
        b_bug_hunters.clicked.connect(lambda: self.bus.send({
            "type": "security.action",
            "action": "bug_hunters",
            "path": self.ed_sec_audit_path.text().strip() or ".",
            "count": 3,
        }))
        r.addWidget(b_bug_hunters)

        self.btn_sec_open_artifact = QPushButton("📊 Открыть HTML-отчёт")
        self.btn_sec_open_artifact.setObjectName("ghost")
        self.btn_sec_open_artifact.setCursor(Qt.PointingHandCursor)
        self.btn_sec_open_artifact.setEnabled(False)
        self.btn_sec_open_artifact.setToolTip(
            "Открыть последний HTML-отчёт в интерактивном просмотрщике с комментариями."
        )
        self.btn_sec_open_artifact.clicked.connect(
            lambda: self._open_review_viewer(self._last_artifact_path or None)
        )
        r.addWidget(self.btn_sec_open_artifact)
        self.btn_sec_clean_leftovers = QPushButton("♻️ Убрать найденные в карантин")
        self.btn_sec_clean_leftovers.setObjectName("ghost")
        self.btn_sec_clean_leftovers.setCursor(Qt.PointingHandCursor)
        self.btn_sec_clean_leftovers.setEnabled(False)
        self._reg_i18n(self.btn_sec_clean_leftovers, "security.leftovers_clean", "text")
        self.btn_sec_clean_leftovers.clicked.connect(self._sec_clean_leftovers_clicked)
        r.addWidget(self.btn_sec_clean_leftovers)
        for lbl, comp, act in (
            ("🔬 Инспекция System Informer", "system_informer", "inspect"),
            ("🚀 Запустить System Informer", "system_informer", "start"),
            ("⚙ Winhance советы", "winhance", "advise"),
            ("🛠 Запустить Winhance", "winhance", "start"),
        ):
            bc = QPushButton(lbl)
            bc.setObjectName("ghost")
            bc.setCursor(Qt.PointingHandCursor)
            bc.clicked.connect(lambda _=False, cp=comp, a=act: self.bus.send({
                "type": "companion.action",
                "companion": cp,
                "action": a,
                "target": "security",
            }))
            r.addWidget(bc)
        cv.addLayout(r)
        self.security_out = QPlainTextEdit()
        self.security_out.setReadOnly(True)
        self.security_out.setMinimumHeight(220)
        self.security_out.setPlaceholderText(
            "Здесь появится отчёт Надзирателя, проверка доменов, журнал заблокированных запросов или аудит кода…"
        )
        cv.addWidget(self.security_out)

        self.sec_leftovers_box = QWidget()
        self.sec_leftovers_box.setVisible(False)
        lo_box = QVBoxLayout(self.sec_leftovers_box)
        lo_box.setContentsMargins(0, 6, 0, 0)
        lo_box.setSpacing(6)
        lo_hdr = FlowLayout(margin=0, spacing=8)
        self.lbl_sec_leftovers_hdr = QLabel("Кандидаты в карантин (отметьте галочкой нужные папки):")
        self.lbl_sec_leftovers_hdr.setObjectName("pageSub")
        self.lbl_sec_leftovers_hdr.setWordWrap(True)
        lo_hdr.addWidget(self.lbl_sec_leftovers_hdr)
        self.btn_sec_leftovers_all = QPushButton("☑ Выбрать все")
        self.btn_sec_leftovers_all.setObjectName("ghost")
        self.btn_sec_leftovers_all.setCursor(Qt.PointingHandCursor)
        self.btn_sec_leftovers_all.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_sec_leftovers_all.clicked.connect(lambda: self._sec_leftovers_select_all(True))
        lo_hdr.addWidget(self.btn_sec_leftovers_all)
        self.btn_sec_leftovers_none = QPushButton("☐ Снять все")
        self.btn_sec_leftovers_none.setObjectName("ghost")
        self.btn_sec_leftovers_none.setCursor(Qt.PointingHandCursor)
        self.btn_sec_leftovers_none.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_sec_leftovers_none.clicked.connect(lambda: self._sec_leftovers_select_all(False))
        lo_hdr.addWidget(self.btn_sec_leftovers_none)
        lo_box.addLayout(lo_hdr)
        self.sec_leftovers_list = QListWidget()
        self.sec_leftovers_list.setObjectName("leftoversList")
        self.sec_leftovers_list.setMinimumHeight(180)
        self.sec_leftovers_list.setMaximumHeight(320)
        self.sec_leftovers_list.setWordWrap(True)
        self.sec_leftovers_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sec_leftovers_list.setStyleSheet(
            f"QListWidget {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}"
        )
        self.sec_leftovers_list.itemChanged.connect(self._sec_leftovers_selection_changed)
        lo_box.addWidget(self.sec_leftovers_list)
        self.lbl_sec_leftovers_summary = QLabel("")
        self.lbl_sec_leftovers_summary.setObjectName("pageSub")
        self.lbl_sec_leftovers_summary.setWordWrap(True)
        lo_box.addWidget(self.lbl_sec_leftovers_summary)
        cv.addWidget(self.sec_leftovers_box)
        v.addWidget(c)

        hx_card = self._card()
        hxv = QVBoxLayout(hx_card)
        hxv.setContentsMargins(16, 14, 16, 14)
        hxv.setSpacing(8)
        hxv.addWidget(self._card_title("🧬 NeMo Helix: Guardrails, Agent Hardener, Compass & Evals"))
        self.ed_helix_input = QLineEdit()
        self.ed_helix_input.setPlaceholderText("Текст/промпт для проверки Guardrails, PII-скана или Prompt Master…")
        hxv.addWidget(self.ed_helix_input)
        hx_row = FlowLayout(margin=0, spacing=8)
        for lbl, act in (
            ("🧬 Статус Helix", "status"),
            ("⚔ Hardener (War-Game)", "harden"),
            ("🧭 Compass (Трейсы)", "compass"),
            ("📊 Evals (Closed-Book)", "eval"),
            ("✍ Eval Author", "author_eval"),
            ("🔍 PII/Secret Скан", "pii_scan"),
            ("🛡 Проверить Guardrail", "guardrail"),
            ("✨ Prompt Master", "prompt_master"),
        ):
            bhx = QPushButton(lbl)
            bhx.setObjectName("ghost")
            bhx.setCursor(Qt.PointingHandCursor)
            bhx.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "helix.action",
                "action": a,
                "text": self.ed_helix_input.text().strip(),
                "prompt": self.ed_helix_input.text().strip(),
                "target": self.ed_helix_input.text().strip(),
            }))
            hx_row.addWidget(bhx)
        hxv.addLayout(hx_row)
        v.addWidget(hx_card)

        v.addStretch(1)
        return w

    @staticmethod
    def _sec_fmt_bytes(num: int) -> str:
        val = float(max(0, int(num or 0)))
        for unit in ("Б", "КБ", "МБ", "ГБ"):
            if val < 1024 or unit == "ГБ":
                return f"{val:.1f} {unit}" if unit in ("МБ", "ГБ") else f"{int(val)} {unit}"
            val /= 1024.0
        return f"{int(val)} Б"

    def _sec_leftovers_select_all(self, checked: bool) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        if lst is None:
            return
        state = Qt.Checked if checked else Qt.Unchecked
        lst.blockSignals(True)
        try:
            for i in range(lst.count()):
                it = lst.item(i)
                if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                    it.setCheckState(state)
        finally:
            lst.blockSignals(False)
        self._sec_leftovers_update_summary()

    def _sec_leftovers_selection_changed(self, _item=None) -> None:
        self._sec_leftovers_update_summary()

    def _sec_leftovers_update_summary(self) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        lbl = getattr(self, "lbl_sec_leftovers_summary", None)
        if lst is None or lbl is None:
            return
        total_dirs = 0
        checked_dirs = 0
        total_bytes = 0
        checked_bytes = 0
        for i in range(lst.count()):
            it = lst.item(i)
            if it is None or not (it.flags() & Qt.ItemIsUserCheckable):
                continue
            sz = int(it.data(Qt.UserRole + 1) or 0)
            total_dirs += 1
            total_bytes += sz
            if it.checkState() == Qt.Checked:
                checked_dirs += 1
                checked_bytes += sz
        lbl.setText(
            f"Отмечено к переносу в карантин: {checked_dirs} из {total_dirs} папок "
            f"({self._sec_fmt_bytes(checked_bytes)} из {self._sec_fmt_bytes(total_bytes)})."
        )

    def _sec_leftovers_populate(self, items: list[dict]) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        box = getattr(self, "sec_leftovers_box", None)
        if lst is None or box is None:
            return
        lst.blockSignals(True)
        try:
            lst.clear()
            for entry in items or []:
                if not isinstance(entry, dict):
                    continue
                kind = str(entry.get("kind") or "dir")
                path = str(entry.get("path") or "").strip()
                name = str(entry.get("name") or (Path(path).name if path else "?"))
                if kind == "dir" and path:
                    sz = int(entry.get("size") or 0)
                    files = int(entry.get("files") or 0)
                    age = int(entry.get("age_days") or 0)
                    meta = (
                        f"{self._sec_fmt_bytes(sz)} · {files} ф. · {age} дн."
                        if (sz > 0 or files > 0 or age > 0)
                        else "папка-хвост"
                    )
                    li = QListWidgetItem(f"{name} — {meta}  ·  {path}")
                    li.setFlags((li.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled) & ~Qt.ItemIsSelectable)
                    li.setCheckState(Qt.Unchecked)
                    li.setData(Qt.UserRole, path)
                    li.setData(Qt.UserRole + 1, sz)
                    li.setToolTip(path)
                    lst.addItem(li)
                elif kind == "registry" and path:
                    li = QListWidgetItem(f"[реестр, только отчёт] {name}  ·  {path}")
                    li.setFlags(Qt.ItemIsEnabled)
                    li.setToolTip(path)
                    lst.addItem(li)
        finally:
            lst.blockSignals(False)
        box.setVisible(lst.count() > 0)
        self._sec_leftovers_update_summary()

    def _sec_clean_leftovers_clicked(self) -> None:
        all_paths = list(getattr(self, "_sec_leftover_paths", []) or [])
        if not all_paths:
            self._toast(APP_NAME, "Сначала запустите скан хвостов программ.", 3000)
            return
        lst = getattr(self, "sec_leftovers_list", None)
        if lst is not None and lst.count() > 0:
            paths = []
            for i in range(lst.count()):
                it = lst.item(i)
                if it is not None and (it.flags() & Qt.ItemIsUserCheckable) and it.checkState() == Qt.Checked:
                    p = str(it.data(Qt.UserRole) or "").strip()
                    if p:
                        paths.append(p)
            if not paths:
                self._toast(
                    APP_NAME,
                    "Отметьте галочками хотя бы одну папку в списке кандидатов выше.",
                    4500,
                )
                return
        else:
            paths = all_paths
        preview_names = [Path(p).name for p in paths[:8]]
        tail_more = f"\n…и ещё {len(paths) - 8}" if len(paths) > 8 else ""
        reply = QMessageBox.question(
            self,
            "Карантинная очистка",
            f"Перенести выбранные папки-хвосты ({len(paths)}) в архив-карантин?\n\n"
            + "\n".join(f"• {nm}" for nm in preview_names)
            + tail_more,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.bus.send({
                "type": "security.action",
                "action": "leftovers_clean",
                "paths": paths,
            })

    def _automation_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Автоматизация (n8n) и Веб-офис (Univer)",
            "Автообнаружение и запуск n8n, локальный движок правил «Триггер → Действие» "
            "и локальный табличный/текстовый веб-редактор Univer.",
            title_key="automation.title",
            sub_key="automation.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        r_rule = FlowLayout(margin=0, spacing=8)
        self.auto_rule_name = QLineEdit()
        self.auto_rule_name.setPlaceholderText("Имя правила или ID воркфлоу")
        self.auto_rule_name.setMinimumWidth(240)
        self._reg_i18n(self.auto_rule_name, "automation.name_ph", "placeholder")
        self.auto_rule_trig = QComboBox()
        self.auto_rule_trig.addItems(["manual", "webhook", "schedule"])
        self.auto_rule_trig.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.auto_rule_trig.setMinimumWidth(130)
        self.auto_rule_trig.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _no_wheel(self.auto_rule_trig)
        self.auto_rule_act = QLineEdit()
        self.auto_rule_act.setPlaceholderText("Действие Ноя (напр. brain_ipw)")
        self.auto_rule_act.setMinimumWidth(240)
        self._reg_i18n(self.auto_rule_act, "automation.act_ph", "placeholder")
        r_rule.addWidget(self.auto_rule_name)
        r_rule.addWidget(self.auto_rule_trig)
        r_rule.addWidget(self.auto_rule_act)
        cv.addLayout(r_rule)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("↻ Статус n8n", "automation.status", "status"),
            ("▶ Запустить n8n", "automation.setup", "setup"),
            ("📋 Правила", "automation.rules", "rules"),
            ("🔗 Воркфлоу", "automation.workflows", "workflows"),
            ("➕ Добавить правило", "automation.add_rule", "add_rule"),
            ("🗑 Удалить правило", "automation.del_rule", "delete_rule"),
            ("▶ Выполнить правило", "automation.trig_rule", "trigger_rule"),
            ("📊 Веб-офис (Univer)", "automation.office_url", "office_url"),
            ("📂 Файлы офиса", "automation.office_list", "office_list"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "automation.action",
                "action": a,
                "name": self.auto_rule_name.text().strip(),
                "trigger": self.auto_rule_trig.currentText() if hasattr(self, "auto_rule_trig") else "manual",
                "action_name": self.auto_rule_act.text().strip() or "brain_ipw",
            }))
            r.addWidget(b)
        b_n8n_cfg = QPushButton("⚙ Настроить n8n")
        b_n8n_cfg.setObjectName("ghost")
        b_n8n_cfg.setCursor(Qt.PointingHandCursor)
        b_n8n_cfg.setToolTip("Указать URL внешнего/локального сервера n8n и API-ключ")
        b_n8n_cfg.clicked.connect(lambda: self._open_n8n_setup_dialog())
        r.addWidget(b_n8n_cfg)
        cv.addLayout(r)
        self.automation_out = QPlainTextEdit()
        self.automation_out.setReadOnly(True)
        self.automation_out.setMinimumHeight(200)
        cv.addWidget(self.automation_out)
        v.addWidget(c)

        # Блок 4: Визуальный конструктор многошаговых сценариев (Workflow Builder)
        wf_card = self._card()
        wfv = QVBoxLayout(wf_card)
        wfv.setContentsMargins(16, 14, 16, 14)
        wfv.setSpacing(8)
        wfv.addWidget(self._card_title("Визуальный конструктор сценариев (Workflow Builder)"))
        wf_row = FlowLayout(margin=0, spacing=8)
        self.wf_tpl_cmb = QComboBox()
        self.wf_tpl_cmb.addItem("Шаблон: Контроль здоровья ПК", "system_health_watch")
        self.wf_tpl_cmb.addItem("Шаблон: Сводка дня и Companion Life", "companion_pulse")
        self.wf_tpl_cmb.addItem("Шаблон: Быстрый аудит проекта", "dev_quick_audit")
        self.wf_tpl_cmb.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.wf_tpl_cmb.setMinimumWidth(240)
        self.wf_tpl_cmb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        _no_wheel(self.wf_tpl_cmb)
        wf_row.addWidget(self.wf_tpl_cmb)
        for lbl, wact in (
            ("➕ Из шаблона", "wf_create_template"),
            ("➕ Добавить шаг", "wf_add_step"),
            ("▶ Запустить цепочку", "wf_run"),
            ("↻ Список", "wf_list"),
            ("📜 История", "wf_history"),
            ("📤 Экспорт в n8n", "wf_export_n8n"),
            ("🗑 Удалить сценарий", "wf_delete"),
        ):
            wb = QPushButton(lbl)
            wb.setObjectName("ghost")
            wb.setCursor(Qt.PointingHandCursor)
            wb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            wb.clicked.connect(lambda _=False, a=wact: self.bus.send({
                "type": "automation.action",
                "action": a,
                "name": (
                    self.auto_rule_name.text().strip()
                    or (
                        getattr(self, "_active_wf_name", "")
                        if a in ("wf_add_step", "wf_run", "wf_export_n8n", "wf_delete")
                        else ""
                    )
                ),
                "template_id": str(self.wf_tpl_cmb.currentData() or "system_health_watch"),
                "action_name": self.auto_rule_act.text().strip() or "brain_ipw",
                "step_title": self.auto_rule_act.text().strip() or "Шаг",
            }))
            wf_row.addWidget(wb)
        wfv.addLayout(wf_row)
        try:
            from noah.workflow_builder import create_workflow_canvas
            self.wf_canvas = create_workflow_canvas(wf_card)
            wfv.addWidget(self.wf_canvas)
        except Exception:
            self.wf_canvas = None
        v.addWidget(wf_card)

        # ---- Блок 11: Канбан-доска идей и сценариев (workflows.json) ----
        kb_card = self._card()
        kbv = QVBoxLayout(kb_card)
        kbv.setContentsMargins(16, 14, 16, 14)
        kbv.setSpacing(8)
        kbv.addWidget(self._card_title("Канбан-доска: Идея → План → В работе → Готово"))
        kb_ctrl = FlowLayout(margin=0, spacing=8)
        self.kb_title_ed = QLineEdit()
        self.kb_title_ed.setPlaceholderText("Новая идея или задача для доски…")
        self.kb_title_ed.setMinimumWidth(220)
        self.kb_col_cmb = QComboBox()
        for col_k, col_lbl in (("idea", "Идея"), ("plan", "План"), ("doing", "В работе"), ("done", "Готово")):
            self.kb_col_cmb.addItem(col_lbl, col_k)
        _no_wheel(self.kb_col_cmb)
        btn_kb_add = QPushButton("＋ Карточка")
        btn_kb_add.setObjectName("primary")
        btn_kb_add.setCursor(Qt.PointingHandCursor)
        btn_kb_add.clicked.connect(self._kanban_add_clicked)
        btn_kb_move = QPushButton("↪ Перенести в колонку")
        btn_kb_move.setObjectName("ghost")
        btn_kb_move.setCursor(Qt.PointingHandCursor)
        btn_kb_move.clicked.connect(self._kanban_move_clicked)
        btn_kb_del = QPushButton("✕ Удалить")
        btn_kb_del.setObjectName("danger")
        btn_kb_del.setCursor(Qt.PointingHandCursor)
        btn_kb_del.clicked.connect(self._kanban_del_clicked)
        btn_kb_ref = QPushButton("↻ Обновить")
        btn_kb_ref.setObjectName("ghost")
        btn_kb_ref.setCursor(Qt.PointingHandCursor)
        btn_kb_ref.clicked.connect(lambda: self.bus.send({"type": "automation.action", "action": "wf_kanban_board"}))
        kb_ctrl.addWidget(self.kb_title_ed)
        kb_ctrl.addWidget(self.kb_col_cmb)
        kb_ctrl.addWidget(btn_kb_add)
        kb_ctrl.addWidget(btn_kb_move)
        kb_ctrl.addWidget(btn_kb_del)
        kb_ctrl.addWidget(btn_kb_ref)
        kbv.addLayout(kb_ctrl)

        kb_cols_row = QHBoxLayout()
        kb_cols_row.setSpacing(8)
        self._kanban_lists: dict[str, QListWidget] = {}
        for col_k, col_lbl in (("idea", "💡 Идея"), ("plan", "🗺 План"), ("doing", "⚙ В работе"), ("done", "✅ Готово")):
            col_box = QVBoxLayout()
            col_box.setSpacing(4)
            col_box.addWidget(QLabel(col_lbl))
            lst = QListWidget()
            lst.setMaximumHeight(130)
            lst.itemClicked.connect(lambda _it, ck=col_k: self._kanban_select_col(ck))
            self._kanban_lists[col_k] = lst
            col_box.addWidget(lst)
            kb_cols_row.addLayout(col_box, 1)
        kbv.addLayout(kb_cols_row)
        self._kanban_active_col = "idea"
        v.addWidget(kb_card)
        v.addStretch(1)
        return w

    def _kanban_select_col(self, col_k: str) -> None:
        self._kanban_active_col = str(col_k or "idea")

    def _kanban_selected_card_id(self) -> str:
        lists = getattr(self, "_kanban_lists", {}) or {}
        act_col = getattr(self, "_kanban_active_col", "idea")
        ordered = [act_col] + [k for k in lists if k != act_col]
        for ck in ordered:
            lst = lists.get(ck)
            if lst is not None and lst.currentItem() is not None:
                cid = str(lst.currentItem().data(Qt.UserRole) or "")
                if cid:
                    return cid
        return ""

    def _kanban_add_clicked(self) -> None:
        ttl = self.kb_title_ed.text().strip() if hasattr(self, "kb_title_ed") else ""
        if not ttl:
            return
        col = str(self.kb_col_cmb.currentData() or "idea")
        self.kb_title_ed.clear()
        self.bus.send({"type": "automation.action", "action": "wf_kanban_add", "title": ttl, "column": col})

    def _kanban_move_clicked(self) -> None:
        cid = self._kanban_selected_card_id()
        if not cid:
            return
        col = str(self.kb_col_cmb.currentData() or "plan")
        self.bus.send({"type": "automation.action", "action": "wf_kanban_move", "card_id": cid, "column": col})

    def _kanban_del_clicked(self) -> None:
        cid = self._kanban_selected_card_id()
        if not cid:
            return
        self.bus.send({"type": "automation.action", "action": "wf_kanban_delete", "card_id": cid})

    def _fill_kanban_board(self, kb: dict) -> None:
        lists = getattr(self, "_kanban_lists", {}) or {}
        cols = kb.get("columns") if isinstance(kb, dict) else {}
        if not isinstance(cols, dict):
            return
        for ck, lst in lists.items():
            lst.clear()
            for card in (cols.get(ck) or [])[:30]:
                it = QListWidgetItem(str(card.get("title") or ""))
                it.setData(Qt.UserRole, str(card.get("id") or ""))
                lst.addItem(it)

    def _search_agents_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Умный поиск (FTS5 + DeepDoc) и Агенты-руки",
            "Полнотекстовый FTS5-поиск по файлам, индексация DOCX/PDF/MD в RAG, "
            "автономный браузер Browser-use, автообнаружение CLI, GUI OCR и SkillForge.",
            title_key="search_agents.title",
            sub_key="search_agents.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        self.sa_query = QLineEdit()
        self.sa_query.setPlaceholderText("Запрос для FTS5-поиска или задача для браузер-агента…")
        self._reg_i18n(self.sa_query, "search_agents.query_ph", "placeholder")
        cv.addWidget(self.sa_query)
        doc_row = QHBoxLayout()
        self.sa_doc_path = QLineEdit()
        self.sa_doc_path.setPlaceholderText("Путь к документу (.md, .txt, .docx, .pdf) для DeepDoc RAG…")
        self._reg_i18n(self.sa_doc_path, "search_agents.doc_ph", "placeholder")
        b_sa_browse = QPushButton("📄 Файл…")
        b_sa_browse.setObjectName("ghost")
        b_sa_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_sa_browse, "btn.browse", "text")
        b_sa_browse.clicked.connect(lambda: self._browse_into(
            self.sa_doc_path, mode="file", caption="Документ для индексации",
            filt="Documents (*.md *.txt *.docx *.pdf *.py);;All Files (*)",
        ))
        b_sa_folder = QPushButton("📁 Папка…")
        b_sa_folder.setObjectName("ghost")
        b_sa_folder.setCursor(Qt.PointingHandCursor)
        b_sa_folder.clicked.connect(lambda: self._browse_into(
            self.sa_doc_path, mode="dir", caption="Папка проекта или документов для RAG / Code-агента",
        ))
        doc_row.addWidget(self.sa_doc_path, 1)
        doc_row.addWidget(b_sa_browse)
        doc_row.addWidget(b_sa_folder)
        cv.addLayout(doc_row)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("🔎 FTS5 поиск", "search_agents.fts", "fts_search"),
            ("📑 В RAG (DeepDoc)", "search_agents.ingest", "ingest_doc"),
            ("📁 Добавить папку в RAG", "search_agents.rag_add", "rag_add_folder"),
            ("↻ Обновить папки RAG", "search_agents.rag_sync", "rag_sync"),
            ("📋 Папки RAG", "search_agents.rag_list", "rag_list"),
            ("🗑 Убрать папку RAG", "search_agents.rag_remove", "rag_remove"),
            ("📚 Поиск по папкам RAG", "search_agents.rag_query", "rag_query"),
            ("🧭 Code-агент: обзор", "search_agents.code_inspect", "code_inspect"),
            ("📝 Code-агент: план", "search_agents.code_plan", "code_plan"),
            ("🧪 Code-агент: проверки", "search_agents.code_check", "code_check"),
            ("🚀 Запустить в браузере", "search_agents.browser_run", "browser_search"),
            ("🌐 Browser статус", "search_agents.browser", "browser_status"),
            ("⬇ Установить Browser-use", "search_agents.browser_install", "browser_install"),
            ("⌨ CLI утилиты", "search_agents.cli", "cli_discover"),
            ("👁 GUI снимок", "search_agents.gui", "gui_observe"),
            ("✨ Предложить навык", "search_agents.skill", "skill_suggest"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._run_search_agent_action(a))
            r.addWidget(b)
        for lbl, comp, act in (
            ("🎭 SillyTavern мост", "sillytavern", "bridge_config"),
            ("🔄 Карточки ST⇄Ной", "sillytavern", "sync_cards"),
            ("🐍 Ouroboros статус", "ouroboros", "status"),
            ("📦 Песочница Ouroboros", "ouroboros", "prepare_workspace"),
        ):
            bc = QPushButton(lbl)
            bc.setObjectName("ghost")
            bc.setCursor(Qt.PointingHandCursor)
            bc.clicked.connect(lambda _=False, cp=comp, a=act: self.bus.send({
                "type": "companion.action",
                "companion": cp,
                "action": a,
                "target": "search_agents",
                "prompt": self.sa_query.text().strip(),
                "workspace": self.sa_doc_path.text().strip(),
            }))
            r.addWidget(bc)
        cv.addLayout(r)
        self.search_agents_out = QPlainTextEdit()
        self.search_agents_out.setReadOnly(True)
        self.search_agents_out.setMinimumHeight(210)
        cv.addWidget(self.search_agents_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _run_search_agent_action(self, act: str) -> None:
        if hasattr(self, "search_agents_out"):
            if act == "browser_install":
                self.search_agents_out.setPlainText(
                    "⏳ Устанавливаю browser-use и Chromium-движок в отдельную среду\n"
                    "(при первом запуске это может занять 1–2 минуты — пожалуйста, подождите)..."
                )
            elif act == "browser_search":
                self.search_agents_out.setPlainText(
                    "⏳ Запускаю автономный браузер (browser-use) и выполняю задачу..."
                )
            elif act == "browser_status":
                self.search_agents_out.setPlainText("⏳ Проверяю статус browser-use...")
        doc_path = self.sa_doc_path.text().strip()
        q_txt = self.sa_query.text().strip()
        if act in ("rag_query", "rag_add_folder", "rag_remove"):
            resolved_path = doc_path
        else:
            resolved_path = doc_path or q_txt
        self.bus.send({
            "type": "search_agents.action",
            "action": act,
            "query": q_txt,
            "path": resolved_path,
        })

    def _mind_pro_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Разум PRO: Мозги, Безлимит, Дообучение и Код-ревью",
            "Адаптивный роутинг под тип задачи, выгрузка LLM из VRAM для Студии, "
            "безлимитный режим, QLoRA/Unsloth датасет + журнал и двухфазное код-ревью.",
            title_key="mind_pro.title",
            sub_key="mind_pro.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        top_flags = FlowLayout(margin=0, spacing=12)
        self.mp_unlimited = QCheckBox("Безлимитный режим тяжёлых операций (unlimited_heavy_mode)")
        self.mp_unlimited.setChecked(bool(((self.cfg.get("brains") or {}).get("unlimited_heavy_mode", False))))
        self._reg_i18n(self.mp_unlimited, "mind_pro.unlimited", "text")
        self.mp_unlimited.toggled.connect(self._on_mp_unlimited_toggled)
        top_flags.addWidget(self.mp_unlimited)
        self.mp_review_use_llm = QCheckBox("LLM-глубина Code Review")
        self._reg_i18n(self.mp_review_use_llm, "mind_pro.use_llm", "text")
        top_flags.addWidget(self.mp_review_use_llm)
        cv.addLayout(top_flags)
        file_row = QHBoxLayout()
        self.mp_review_path = QLineEdit()
        self.mp_review_path.setPlaceholderText("Путь к .py/.js файлу для код-ревью или скрипту train_unsloth.py…")
        self._reg_i18n(self.mp_review_path, "mind_pro.file_ph", "placeholder")
        b_mp_browse = QPushButton("📄 Обзор…")
        b_mp_browse.setObjectName("ghost")
        b_mp_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_mp_browse, "btn.browse", "text")
        b_mp_browse.clicked.connect(lambda: self._browse_into(
            self.mp_review_path, mode="file", caption="Файл для Code Review / обучения",
            filt="Code & Scripts (*.py *.js *.ts *.java *.json);;All Files (*)",
        ))
        file_row.addWidget(self.mp_review_path, 1)
        file_row.addWidget(b_mp_browse)
        cv.addLayout(file_row)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act, dry in (
            ("↻ Статус мозгов и GPU", "mind_pro.status", "status", False),
            ("🧹 Освободить VRAM", "mind_pro.release_vram", "release_vram", False),
            ("📦 Экспорт QLoRA + журнал", "mind_pro.ft_prepare", "finetune_prepare", False),
            ("🧪 Пробный прогон QLoRA", "mind_pro.ft_dry", "finetune_launch", True),
            ("🚀 Запустить QLoRA/Unsloth", "mind_pro.ft_launch", "finetune_launch", False),
            ("🔬 Код-ревью файла", "mind_pro.code_review", "code_review", False),
            ("🧠 Консолидировать память", "mind_pro.consolidate", "consolidate", False),
            ("🛡 Чекпоинты", "mind_pro.checkpoints", "checkpoints", False),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act, dr=dry: self.bus.send({
                "type": "mind_pro.action",
                "action": a,
                "path": self.mp_review_path.text().strip(),
                "script_path": (
                    self.mp_review_path.text().strip()
                    if (
                        self.mp_review_path.text().strip().endswith(".py")
                        and (
                            any(tok in Path(self.mp_review_path.text().strip()).name.lower()
                                for tok in ("train", "qlora", "unsloth", "finetune"))
                            or not getattr(self, "_mp_script_path", "")
                        )
                    )
                    else str(getattr(self, "_mp_script_path", "") or "")
                ),
                "dry_run": dr,
                "use_llm": self.mp_review_use_llm.isChecked() if hasattr(self, "mp_review_use_llm") else False,
                "unlimited": self.mp_unlimited.isChecked(),
            }))
            r.addWidget(b)
        cv.addLayout(r)
        self.mind_pro_out = QPlainTextEdit()
        self.mind_pro_out.setReadOnly(True)
        self.mind_pro_out.setMinimumHeight(175)
        cv.addWidget(self.mind_pro_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _avatar_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Персонаж и 3D-аватар",
            "5 встроенных живых 3D-персонажей (VRM / GLB), опциональные онлайн-модели "
            "(VRoid / Grab3D CC0), настройка размера и ракурса, тест мимики и речи, импорт .vrm / .glb.",
            title_key="avatar.title",
            sub_key="avatar.sub",
        )
        # ── Верхний ряд: Живой предпросмотр + Управление и тест живости ──
        top_host = QWidget()
        top_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._avp_top_host = top_host
        top_row = QBoxLayout(QBoxLayout.LeftToRight, top_host)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(14)
        self._avp_top_box = top_row

        # Левая карточка: живая сцена предпросмотра
        prev_card = self._card()
        prev_card.setMinimumWidth(256)
        prev_card.setMaximumWidth(296)
        prev_card.setMinimumHeight(400)
        self._avp_prev_card = prev_card
        pv = QVBoxLayout(prev_card)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(10)
        pv.addWidget(self._card_title("Живой предпросмотр", "avatar.preview_title"))

        self._avp_stage_box = QFrame()
        self._avp_stage_box.setFixedSize(252, 252)
        self._avp_stage_box.setStyleSheet(
            "QFrame { background: qradialgradient(cx:0.5, cy:0.42, radius:0.65, "
            "stop:0 #0e1e36, stop:0.62 #0b1220, stop:1 #06090f); "
            "border: 1px solid rgba(56, 189, 248, 0.34); border-radius: 18px; }"
        )
        stage_lay = QVBoxLayout(self._avp_stage_box)
        stage_lay.setContentsMargins(14, 14, 14, 14)
        stage_lay.setAlignment(Qt.AlignCenter)
        self._avp_stage_lay = stage_lay
        self._avp_preview = None
        pv.addWidget(self._avp_stage_box, 0, Qt.AlignHCenter)

        self.avp_status_lbl = QLabel("Активен: Ной (Кибер-Андроид Core)")
        self.avp_status_lbl.setObjectName("pageSub")
        self.avp_status_lbl.setWordWrap(True)
        self.avp_status_lbl.setAlignment(Qt.AlignCenter)
        pv.addWidget(self.avp_status_lbl)

        self.avp_arch_lbl = QLabel("Архетип: авто-определение 3D-модели")
        self.avp_arch_lbl.setWordWrap(True)
        self.avp_arch_lbl.setAlignment(Qt.AlignCenter)
        self.avp_arch_lbl.setStyleSheet("font-size: 11px; color: #38bdf8;")
        pv.addWidget(self.avp_arch_lbl)

        btn_reset_orbit = QPushButton("↺ Сбросить ракурс 3D")
        btn_reset_orbit.setObjectName("miniGhost")
        btn_reset_orbit.setCursor(Qt.PointingHandCursor)
        btn_reset_orbit.setToolTip("Вернуть камеру предпросмотра в исходный ракурс (или двойной клик по модели)")
        btn_reset_orbit.clicked.connect(self._avatar_reset_orbit)
        self._reg_i18n(btn_reset_orbit, "avatar.reset_orbit", "text")
        pv.addWidget(btn_reset_orbit, 0, Qt.AlignHCenter)
        pv.addStretch(1)
        top_row.addWidget(prev_card, 0, Qt.AlignTop)

        # Правая карточка: Параметры + Тест мимики + Импорт
        ctrl_card = self._card()
        ctrl_card.setMinimumWidth(0)
        ctrl_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._avp_ctrl_card = ctrl_card
        cv = QVBoxLayout(ctrl_card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(10)
        cv.addWidget(self._card_title("Параметры отображения и живость", "avatar.params_title"))

        form = QFormLayout()
        form.setSpacing(10)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)

        # Размер на экране (90..280 px)
        sz_row = QHBoxLayout()
        sz_row.setSpacing(8)
        cur_sz = int(self.cfg.get("ui", {}).get("avatar_size", 150) or 150)
        self.avp_size_slider = QSlider(Qt.Horizontal)
        self.avp_size_slider.setMinimumWidth(80)
        self.avp_size_slider.setRange(90, 280)
        self.avp_size_slider.setValue(max(90, min(280, cur_sz)))
        self.avp_size_val = QLabel(f"{self.avp_size_slider.value()} px")
        self.avp_size_val.setFixedWidth(56)
        self.avp_size_slider.valueChanged.connect(self._on_avatar_size_changed)
        sz_row.addWidget(self.avp_size_slider, 1)
        sz_row.addWidget(self.avp_size_val)
        self._reg_form_row(form, "Размер на экране:", sz_row, "avatar.lbl_size")

        # Ракурс камеры 3D
        self.avp_cam_cmb = QComboBox()
        self.avp_cam_cmb.setMinimumWidth(0)
        self.avp_cam_cmb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for clbl, cmode in (("Портрет (крупно)", "portrait"),
                            ("По пояс", "bust"),
                            ("В полный рост", "full")):
            self.avp_cam_cmb.addItem(clbl, cmode)
        _no_wheel(self.avp_cam_cmb)
        cur_cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait").lower()
        cidx = self.avp_cam_cmb.findData(cur_cam)
        self.avp_cam_cmb.setCurrentIndex(cidx if cidx >= 0 else 0)
        self.avp_cam_cmb.currentIndexChanged.connect(
            lambda _i: self._on_avatar_camera_changed(str(self.avp_cam_cmb.currentData() or "portrait"))
        )
        self._reg_form_row(form, "Ракурс 3D-камеры:", self.avp_cam_cmb, "avatar.lbl_cam")

        # Режим рендера (синхронизируется с Настройками)
        self.avp_rend_cmb = QComboBox()
        self.avp_rend_cmb.setMinimumWidth(0)
        self.avp_rend_cmb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for rlbl, rval in (
            ("Авто (3D WebEngine + 2D откат)", "auto"),
            ("Живой 3D (WebEngine + Three.js / VRM)", "web3d"),
            ("Лёгкий 2D (QPainter)", "qpainter"),
        ):
            self.avp_rend_cmb.addItem(rlbl, rval)
        _no_wheel(self.avp_rend_cmb)
        cur_r = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto").lower()
        ridx = self.avp_rend_cmb.findData(cur_r)
        self.avp_rend_cmb.setCurrentIndex(ridx if ridx >= 0 else 0)
        self.avp_rend_cmb.currentIndexChanged.connect(self._on_avatar_page_renderer_changed)
        self._reg_form_row(form, "Движок рендера:", self.avp_rend_cmb, "avatar.lbl_rend")

        # Поверх окон + прогулка по экрану + сброс позиции (переносится на узких окнах)
        vis_host = QWidget()
        vis_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        vis_row = FlowLayout(vis_host, margin=0, spacing=8)
        self.avp_cb_show = QCheckBox("Показывать поверх всех окон")
        self.avp_cb_show.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
        self.avp_cb_show.toggled.connect(self._on_avatar_page_show_toggled)
        self.avp_cb_roam = QCheckBox("Гулять по экрану")
        self.avp_cb_roam.setChecked(bool(self.cfg.get("ui", {}).get("avatar_roaming", True)))
        self.avp_cb_roam.toggled.connect(self._on_avatar_roaming_toggled)
        self.avp_cb_perch = QCheckBox("Садиться на окна")
        self.avp_cb_perch.setChecked(bool(self.cfg.get("ui", {}).get("avatar_perch", True)))
        self.avp_cb_perch.setToolTip("Во время прогулки аватар может присаживаться на верхнюю кромку открытых окон.")
        self.avp_cb_perch.toggled.connect(self._on_avatar_perching_toggled)
        btn_reset_pos = QPushButton("⌖ Сбросить место")
        btn_reset_pos.setObjectName("miniGhost")
        btn_reset_pos.setCursor(Qt.PointingHandCursor)
        btn_reset_pos.clicked.connect(self._avatar_reset_position)
        vis_row.addWidget(self.avp_cb_show)
        vis_row.addWidget(self.avp_cb_roam)
        vis_row.addWidget(self.avp_cb_perch)
        vis_row.addWidget(btn_reset_pos)
        form.addRow("Оверлей:", vis_host)
        cv.addLayout(form)

        # Тест состояний и эмоций
        _tst_lbl = QLabel("Проверка состояний и мимики:")
        _tst_lbl.setWordWrap(True)
        cv.addWidget(_tst_lbl)
        state_flow = FlowLayout(margin=0, spacing=6)
        for slbl, sval in (
            ("Покой", "idle"),
            ("Слушает", "listening"),
            ("Думает", "thinking"),
            ("Действует", "acting"),
            ("Ждёт ответа", "waiting_confirm"),
            ("Ошибка", "error"),
        ):
            sb = QPushButton(slbl)
            sb.setObjectName("miniGhost")
            sb.setCursor(Qt.PointingHandCursor)
            sb.clicked.connect(lambda _=False, st=sval: self._avatar_test_state(st))
            state_flow.addWidget(sb)
        cv.addLayout(state_flow)

        emo_flow = FlowLayout(margin=0, spacing=6)
        for elbl, eval_s in (
            ("Нейтрально", "neutral"),
            ("Радость", "happy"),
            ("Любопытство", "curious"),
            ("Фокус", "focused"),
            ("Тревога", "alert"),
        ):
            eb = QPushButton(elbl)
            eb.setObjectName("miniGhost")
            eb.setCursor(Qt.PointingHandCursor)
            eb.clicked.connect(lambda _=False, em=eval_s: self._avatar_test_emotion(em))
            emo_flow.addWidget(eb)
        b_talk = QPushButton("🗣 Тест липсинка (3 с)")
        b_talk.setObjectName("miniGhost")
        b_talk.setCursor(Qt.PointingHandCursor)
        b_talk.clicked.connect(self._avatar_test_speech)
        emo_flow.addWidget(b_talk)
        b_nod = QPushButton("👋 Кивок")
        b_nod.setObjectName("miniGhost")
        b_nod.setCursor(Qt.PointingHandCursor)
        b_nod.clicked.connect(self._avatar_test_nod)
        emo_flow.addWidget(b_nod)
        for albl, aname in (
            ("🖐 Помахать", "wave"),
            ("🪑 Сесть / Встать", "sit_toggle"),
            ("🙇 Поклон", "bow"),
            ("🤔 Подумать", "think"),
            ("💃 Танец", "dance"),
            ("👀 Осмотреться", "look_around"),
            ("🤲 Презентация", "present"),
            ("🎉 Радость!", "celebrate"),
            ("🧘 Потянуться", "stretch"),
            ("🙅 Нет", "shake"),
        ):
            ab = QPushButton(albl)
            ab.setObjectName("miniGhost")
            ab.setCursor(Qt.PointingHandCursor)
            ab.clicked.connect(lambda _=False, act=aname: self._avatar_test_action(act))
            emo_flow.addWidget(ab)
        b_sleep = QPushButton("😴 Сон")
        b_sleep.setObjectName("miniGhost")
        b_sleep.setCursor(Qt.PointingHandCursor)
        b_sleep.clicked.connect(self._avatar_test_sleep)
        emo_flow.addWidget(b_sleep)
        cv.addLayout(emo_flow)

        # Кнопки импорта своих моделей
        imp_row = FlowLayout(margin=0, spacing=8)
        b_imp = QPushButton("＋ Импорт .vrm / .glb / .obj…")
        b_imp.setObjectName("ghost")
        b_imp.setCursor(Qt.PointingHandCursor)
        b_imp.clicked.connect(self._avatar_import_vrm)
        b_scan = QPushButton("📁 Папка с моделями…")
        b_scan.setObjectName("ghost")
        b_scan.setCursor(Qt.PointingHandCursor)
        b_scan.clicked.connect(self._avatar_scan_folder)
        b_spr = QPushButton("🎨 Сгенерировать спрайты 2D")
        b_spr.setObjectName("ghost")
        b_spr.setCursor(Qt.PointingHandCursor)
        b_spr.setToolTip("Создать PNG-спрайты из текущей GLB-модели через render_sprites (нужен trimesh)")
        b_spr.clicked.connect(self._avatar_render_sprites_cur)
        b_src_3d = QPushButton("🔗 Источники 3D")
        b_src_3d.setObjectName("ghost")
        b_src_3d.setCursor(Qt.PointingHandCursor)
        b_src_3d.setToolTip("Показать проверенные ссылки на 3D-модели проекта (Grab3D, GitHub vrm-samples, Quaternius, Poly.pizza, VRoid Hub)")
        b_src_3d.clicked.connect(self._show_3d_sources_dialog)
        for btn_x in (b_imp, b_scan, b_spr, b_src_3d):
            imp_row.addWidget(btn_x)
        cv.addLayout(imp_row)
        cv.addStretch(1)
        top_row.addWidget(ctrl_card, 1)
        v.addWidget(top_host)

        # ── Нижняя карточка: Галерея персонажей с фильтрами ──
        gal_card = self._card()
        gv = QVBoxLayout(gal_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(10)
        _gal_cap = self._card_title("Галерея персонажей (встроенные, Grab3D CC0 и свои файлы)")
        _gal_cap.setWordWrap(True)
        gv.addWidget(_gal_cap)

        filter_row = FlowLayout(margin=0, spacing=8)
        self.avp_search = QLineEdit()
        self.avp_search.setMinimumWidth(200)
        self.avp_search.setPlaceholderText("Поиск персонажа по имени или описанию…")
        self.avp_search.textChanged.connect(lambda _t: self._rebuild_avatar_gallery())
        self.avp_cb_ready_only = QCheckBox("Только готовые")
        self.avp_cb_ready_only.toggled.connect(lambda _b: self._rebuild_avatar_gallery())
        filter_row.addWidget(self.avp_search)
        filter_row.addWidget(self.avp_cb_ready_only)
        gv.addLayout(filter_row)

        self._avp_cat = "all"
        self._avp_cat_btns: dict[str, QPushButton] = {}
        cat_flow = FlowLayout(margin=0, spacing=6)
        for cat_id, cat_name in alib.GALLERY_CATEGORIES:
            cb = QPushButton(cat_name)
            cb.setObjectName("chipBtn")
            cb.setCheckable(True)
            cb.setChecked(cat_id == "all")
            cb.setCursor(Qt.PointingHandCursor)
            cb.clicked.connect(lambda _=False, cid=cat_id: self._set_avatar_gallery_cat(cid))
            self._avp_cat_btns[cat_id] = cb
            cat_flow.addWidget(cb)
        gv.addLayout(cat_flow)

        self._avp_grid_host = QWidget()
        self._avp_grid = QGridLayout(self._avp_grid_host)
        self._avp_grid.setContentsMargins(0, 4, 0, 0)
        self._avp_grid.setSpacing(10)
        self._avp_cards: list[QWidget] = []
        gv.addWidget(self._avp_grid_host)
        v.addWidget(gal_card)
        v.addStretch(1)
        return w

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

    def _relayout_avatar_gallery(self, force: bool = False) -> None:
        grid = getattr(self, "_avp_grid", None)
        cards = getattr(self, "_avp_cards", None)
        if grid is None or not cards:
            return
        host = getattr(self, "_avp_grid_host", None)
        avail = host.width() if (host is not None and host.width() > 80) else (self._avatar_avail_width() - 40)
        cols = 4 if avail >= 1060 else (3 if avail >= 740 else (2 if avail >= 470 else 1))
        if not force and grid.property("cols") == cols:
            return
        grid.setProperty("cols", cols)
        while grid.count():
            grid.takeAt(0)
        for idx, card in enumerate(cards):
            grid.addWidget(card, idx // cols, idx % cols)
        for c in range(4):
            grid.setColumnStretch(c, 1 if c < cols else 0)

    def _set_avatar_gallery_cat(self, cat_id: str) -> None:
        self._avp_cat = cat_id
        for cid, btn in getattr(self, "_avp_cat_btns", {}).items():
            btn.setChecked(cid == cat_id)
        self._rebuild_avatar_gallery()

    def _rebuild_avatar_gallery(self) -> None:
        if not hasattr(self, "_avp_grid"):
            return
        self._avp_cards = []
        self._avp_grid.setProperty("cols", None)
        while self._avp_grid.count():
            item = self._avp_grid.takeAt(0)
            wdg = item.widget()
            if wdg is not None:
                wdg.deleteLater()

        q = self.avp_search.text().strip().lower() if hasattr(self, "avp_search") else ""
        ready_only = bool(self.avp_cb_ready_only.isChecked()) if hasattr(self, "avp_cb_ready_only") else False
        cat = getattr(self, "_avp_cat", "all")
        active_st = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))

        rows = []
        for m in alib.list_models():
            grp = str(m.get("ui_group") or ("builtin" if m.get("builtin") else "casual"))
            if cat != "all" and grp != cat:
                continue
            if ready_only and not m.get("ready"):
                continue
            if q:
                hay = f"{m.get('name', '')} {m.get('style', '')} {m.get('desc', '')}".lower()
                if q not in hay:
                    continue
            rows.append(m)

        if not rows:
            empty = QLabel("По выбранным фильтрам персонажей не найдено.")
            empty.setObjectName("pageSub")
            self._avp_grid.addWidget(empty, 0, 0)
            return
        for idx, m in enumerate(rows):
            st = str(m["style"])
            is_act = (st == active_st)
            is_ready = bool(m.get("ready"))
            is_model = bool(m.get("model_ready"))
            is_rigged = bool(m.get("rigged"))
            is_builtin = bool(m.get("builtin"))
            is_custom = bool(m.get("custom"))

            card = QFrame()
            card.setObjectName("cardActive" if is_act else "card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(6)

            hdr = QHBoxLayout()
            hdr.setSpacing(10)
            thumb = QLabel()
            thumb.setFixedSize(46, 46)
            thumb.setAlignment(Qt.AlignCenter)
            pp = alib.portrait_path(st)
            pm_ok = False
            if pp is not None:
                try:
                    pm = QPixmap(str(pp))
                    if not pm.isNull():
                        sz = 46
                        sc = pm.scaled(sz, sz, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                        rounded = QPixmap(sz, sz)
                        rounded.fill(Qt.transparent)
                        p_th = QPainter(rounded)
                        p_th.setRenderHint(QPainter.Antialiasing, True)
                        clip = QPainterPath()
                        clip.addRoundedRect(QRectF(0.5, 0.5, sz - 1.0, sz - 1.0), 12.0, 12.0)
                        p_th.setClipPath(clip)
                        ox = (sz - sc.width()) // 2
                        oy = (sz - sc.height()) // 2
                        p_th.drawPixmap(ox, oy, sc)
                        p_th.setClipping(False)
                        p_th.setPen(QPen(QColor("#22d3ee" if is_act else "#334155"), 1.4 if is_act else 1.0))
                        p_th.drawPath(clip)
                        p_th.end()
                        thumb.setPixmap(rounded)
                        pm_ok = True
                except Exception:
                    pm_ok = False
            if not pm_ok:
                if st == "android":
                    thumb.setText("BOT")
                    thumb.setStyleSheet(
                        "background: qradialgradient(cx:0.5,cy:0.5,radius:0.65, stop:0 #67e8f9, stop:0.55 #0284c7, stop:1 #0f172a); "
                        "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 23px;"
                    )
                elif st == "aria-3d":
                    thumb.setText("VRM")
                    thumb.setStyleSheet(
                        "background: qradialgradient(cx:0.5,cy:0.5,radius:0.65, stop:0 #38bdf8, stop:0.55 #4f46e5, stop:1 #0f172a); "
                        "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 23px;"
                    )
                else:
                    thumb.setText("3D" if is_model else ("IMG" if is_ready else "CC0"))
                    thumb.setStyleSheet(
                        "background: rgba(6, 182, 212, 0.16); color: #a5f3fc; "
                        "font-weight: 700; font-size: 12px; border-radius: 10px;"
                    )
            hdr.addWidget(thumb)

            title_box = QVBoxLayout()
            title_box.setSpacing(2)
            t_lbl = QLabel(str(m.get("name", st)))
            t_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #ffffff;")
            t_lbl.setWordWrap(True)
            badge_txt = str(m.get("ui_badge") or ("Встроенный" if is_builtin else "CC0 3D"))
            if is_act:
                badge_txt += " · ★ Активен"
            elif not is_builtin and not is_custom:
                if is_model and is_rigged:
                    badge_txt += " · ✓ 3D + Скелет"
                elif is_model:
                    badge_txt += " · ✓ 3D (авто-кости)"
                elif is_ready:
                    badge_txt += " · Только превью (без 3D)"
            elif is_ready:
                badge_txt += " · ✓ Готов"
            b_lbl = QLabel(badge_txt)
            b_lbl.setStyleSheet("font-size: 11px; color: #38bdf8;" if is_act or is_ready else "font-size: 11px; color: #94a3b8;")
            title_box.addWidget(t_lbl)
            title_box.addWidget(b_lbl)
            hdr.addLayout(title_box, 1)
            cl.addLayout(hdr)

            desc_lbl = QLabel(str(m.get("desc", "")))
            desc_lbl.setObjectName("pageSub")
            desc_lbl.setWordWrap(True)
            desc_lbl.setMinimumHeight(32)
            cl.addWidget(desc_lbl)

            _src_url = str(m.get("source_url") or m.get("opensource_url") or m.get("page") or m.get("url") or "").strip()
            _src_name = str(m.get("source") or "").strip()
            if _src_url or _src_name:
                _src_txt = f"{_src_name} · {_src_url}" if (_src_name and _src_url) else (_src_url or _src_name)
                src_lbl = QLabel(_src_txt)
                src_lbl.setStyleSheet("font-size: 10px; color: #7dd3fc;")
                src_lbl.setWordWrap(True)
                src_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                cl.addWidget(src_lbl)
                card.setToolTip(f"{m.get('name', st)}\nИсточник: {_src_txt}\nЛицензия: {m.get('license', '—')}\n{m.get('desc', '')}")
            else:
                card.setToolTip(f"{m.get('name', st)}\n{m.get('desc', '')}")

            act_row = QHBoxLayout()
            act_row.setSpacing(6)
            if is_act:
                if not is_builtin and not is_custom and not is_model:
                    btn = QPushButton("⬇ Скачать 3D")
                    btn.setObjectName("ghost")
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.clicked.connect(lambda _=False, s=st: self._avatar_install(explicit_style=s))
                else:
                    btn = QPushButton("✓ Выбран сейчас")
                    btn.setObjectName("ghost")
                    btn.setEnabled(False)
            elif is_builtin or is_custom or is_model:
                btn = QPushButton("Выбрать")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, s=st: self._select_avatar_style(s))
            else:
                btn = QPushButton("Скачать 3D и выбрать")
                btn.setObjectName("ghost")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, s=st: self._avatar_install(explicit_style=s))
            act_row.addWidget(btn, 1)
            if not is_builtin and not is_custom and is_model and not is_rigged:
                b_up = QPushButton("⟳")
                b_up.setObjectName("miniGhost")
                b_up.setFixedWidth(34)
                b_up.setCursor(Qt.PointingHandCursor)
                b_up.setToolTip("Проверить и скачать версию со скелетом (rigged)")
                b_up.clicked.connect(lambda _=False, s=st: self._avatar_install(explicit_style=s))
                act_row.addWidget(b_up)

            if m.get("custom"):
                b_del = QPushButton("✕")
                b_del.setObjectName("danger")
                b_del.setFixedWidth(34)
                b_del.setCursor(Qt.PointingHandCursor)
                b_del.setToolTip("Удалить импортированный файл")
                b_del.clicked.connect(lambda _=False, s=st: self._avatar_remove_custom(s))
                act_row.addWidget(b_del)

            cl.addLayout(act_row)
            self._avp_cards.append(card)
        self._relayout_avatar_gallery(force=True)
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                ui_tooltips.apply_tooltips_to_tree(self._avp_grid_host, page_title="Персонаж и 3D-аватар")
            except Exception:
                pass

    def _select_avatar_style(self, style: str) -> None:
        alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
        try:
            fresh = cfgmod.load()
            alib.bind_profile_avatar(fresh, getattr(self, "_profile_v", None), style)
            cfgmod.save(fresh)
        except Exception:
            pass
        try:
            alib.set_active(style)
        except Exception:
            pass
        if hasattr(self, "cmb_avatar_style"):
            idx = self.cmb_avatar_style.findData(style)
            if idx >= 0:
                self.cmb_avatar_style.blockSignals(True)
                self.cmb_avatar_style.setCurrentIndex(idx)
                self.cmb_avatar_style.blockSignals(False)
        if self.avatar is not None:
            self.avatar.set_style(style)
        self._update_avatar_lib_label()
        self._sync_avatar_preview()
        self._rebuild_avatar_gallery()

    def _avatar_remove_custom(self, style: str) -> None:
        if alib.remove_custom(style):
            cur = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
            if cur == style:
                self._select_avatar_style("android")
            else:
                self._refresh_avatar_combo()
                self._sync_avatar_preview()
                self._rebuild_avatar_gallery()

    def _on_avatar_size_changed(self, size: int) -> None:
        sz = max(80, min(360, int(size or 150)))
        self.cfg.setdefault("ui", {})["avatar_size"] = sz
        if hasattr(self, "avp_size_slider"):
            self.avp_size_slider.blockSignals(True)
            self.avp_size_slider.setValue(max(90, min(280, sz)))
            self.avp_size_slider.blockSignals(False)
        if hasattr(self, "avp_size_val"):
            self.avp_size_val.setText(f"{sz} px")
        if self.avatar is not None and hasattr(self.avatar, "set_size"):
            self.avatar.set_size(sz)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_size"] = sz
            cfgmod.save(fresh)
        except Exception:
            pass

    def _on_avatar_camera_changed(self, mode: str) -> None:
        m = str(mode or "portrait").strip().lower()
        if m not in ("portrait", "bust", "full"):
            m = "portrait"
        self.cfg.setdefault("ui", {})["avatar_camera"] = m
        if hasattr(self, "avp_cam_cmb"):
            idx = self.avp_cam_cmb.findData(m)
            if idx >= 0:
                self.avp_cam_cmb.blockSignals(True)
                self.avp_cam_cmb.setCurrentIndex(idx)
                self.avp_cam_cmb.blockSignals(False)
        if self.avatar is not None and hasattr(self.avatar, "set_camera_mode"):
            self.avatar.set_camera_mode(m)
        if getattr(self, "_avp_preview", None) is not None:
            self._avp_preview.set_camera_mode(m)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_camera"] = m
            cfgmod.save(fresh)
        except Exception:
            pass

    def _on_avatar_page_renderer_changed(self, _idx: int) -> None:
        if not hasattr(self, "avp_rend_cmb"):
            return
        rend = str(self.avp_rend_cmb.currentData() or "auto")
        if hasattr(self, "cmb_avatar_renderer"):
            ridx = self.cmb_avatar_renderer.findData(rend)
            if ridx >= 0:
                self.cmb_avatar_renderer.setCurrentIndex(ridx)
                return
        self.cfg.setdefault("ui", {})["avatar_renderer"] = rend
        if self.avatar is not None:
            self.avatar.set_renderer(rend)
        self._sync_avatar_preview()

    def _on_avatar_page_show_toggled(self, checked: bool) -> None:
        if hasattr(self, "cb_avatar"):
            self.cb_avatar.setChecked(bool(checked))
        else:
            self._show_avatar(bool(checked))

    def _on_avatar_roaming_toggled(self, checked: bool) -> None:
        val = bool(checked)
        self.cfg.setdefault("ui", {})["avatar_roaming"] = val
        if self.avatar is not None and hasattr(self.avatar, "set_roaming"):
            self.avatar.set_roaming(val)
        if hasattr(self, "avp_cb_roam"):
            self.avp_cb_roam.blockSignals(True)
            self.avp_cb_roam.setChecked(val)
            self.avp_cb_roam.blockSignals(False)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_roaming"] = val
            cfgmod.save(fresh)
        except Exception:
            pass

    def _on_avatar_perching_toggled(self, checked: bool) -> None:
        val = bool(checked)
        self.cfg.setdefault("ui", {})["avatar_perch"] = val
        if self.avatar is not None and hasattr(self.avatar, "set_perching"):
            self.avatar.set_perching(val)
        if hasattr(self, "avp_cb_perch"):
            self.avp_cb_perch.blockSignals(True)
            self.avp_cb_perch.setChecked(val)
            self.avp_cb_perch.blockSignals(False)
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_perch"] = val
            cfgmod.save(fresh)
        except Exception:
            pass

    def _avatar_reset_position(self) -> None:
        try:
            from noah.ui.avatar import POS_FILE
            if POS_FILE.exists():
                POS_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        if self.avatar is not None:
            self.avatar.place_default()
        self._toast(APP_NAME, "Позиция аватара сброшена в правый нижний угол.", 4000)

    def _avatar_test_state(self, st: str) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None:
                w.set_state(st)

    def _avatar_test_emotion(self, em: str) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None:
                w.set_emotion(em, duration_s=4.5)

    def _avatar_test_speech(self) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None:
                w.set_speaking(True, 0.85)
                if hasattr(w, "set_emotion"):
                    w.set_emotion("happy", duration_s=3.0)
        QTimer.singleShot(2800, lambda: [
            w.set_speaking(False)
            for w in (self.avatar, getattr(self, "_avp_preview", None))
            if w is not None
        ])

    def _avatar_test_nod(self) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None and hasattr(w, "trigger_nod"):
                w.trigger_nod()

    def _avatar_test_action(self, name: str) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None and hasattr(w, "trigger_action"):
                w.trigger_action(name)

    def _avatar_test_sleep(self) -> None:
        for w in (self.avatar, getattr(self, "_avp_preview", None)):
            if w is not None and hasattr(w, "set_sleep"):
                w.set_sleep(not bool(getattr(w, "_sleeping", False)))

    def _avatar_reset_orbit(self) -> None:
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "reset_orbit"):
            prev.reset_orbit()
            if hasattr(prev, "trigger_nod"):
                prev.trigger_nod()

    def _avatar_scan_folder(self) -> None:
        try:
            folder = QFileDialog.getExistingDirectory(self, "Папка с 3D-моделями (.vrm / .glb / .gltf / .obj)", str(Path.home()))
        except Exception:
            folder = ""
        if not folder:
            return
        try:
            added = alib.scan_folder(folder)
            self._refresh_avatar_combo()
            self._refresh_avatar_page()
            self._toast(APP_NAME, f"Найдено и подключено моделей: {len(added)}.", 5000)
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось просканировать папку: {exc}", 6000)

    def _avatar_render_sprites_cur(self) -> None:
        cur = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
        if alib.is_builtin(cur):
            self._toast(APP_NAME, "Встроенные 3D-персонажи не нуждаются в спрайтах.", 5000)
            return
        mp = alib.resolve_3d_model_path(cur) or alib.model_path(cur)
        if mp is None:
            self._toast(APP_NAME, "Сначала скачайте или импортируйте 3D-модель.", 5000)
            return
        disp_name = alib.MODELS.get(cur, {}).get("name", cur)

        def _work():
            ok = alib.run_render_sprites(style=cur, model_path=mp)
            self.avatar_install_done.emit((cur, disp_name, alib.portrait_ready(cur), True, ok, ""))

        threading.Thread(target=_work, daemon=True, name="avatar-render-sprites").start()
        self._toast(APP_NAME, f"Генерирую спрайты для «{disp_name}» в фоне…", 5000)

    def _show_3d_sources_dialog(self) -> None:
        try:
            sources = alib.get_3d_source_links()
            lines = ["Проверенные источники 3D-моделей, используемых в проекте:", ""]
            for s in sources:
                lines.append(f"• {s['title']}\n  {s['url']} — {s['where']}")
            QMessageBox.information(self, "Источники 3D-моделей Ноя", "\n".join(lines))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть список источников 3D: {exc}", 5000)

    # ============================================================== ПОДДЕРЖКА ПО
    def _support_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Поддержка ПО и отчёты разработчику",
            f"Автоматический сбор и отправка журналов сбоев и ошибок (включая голос, "
            f"мозги, 3D-персонажа и все разделы), а также форма прямого обращения "
            f"на почту разработчика: {supportmod.SUPPORT_EMAIL}.",
            title_key="support.title",
            sub_key="support.sub",
        )
        # Карточка 1: Канал доставки и авто-отчёты
        c_cfg = self._card()
        cv1 = QVBoxLayout(c_cfg)
        cv1.setContentsMargins(16, 14, 16, 14)
        cv1.setSpacing(8)
        cv1.addWidget(self._card_title(f"Канал доставки ({supportmod.SUPPORT_EMAIL}) и авто-отчёты"))

        row_tr = QHBoxLayout()
        row_tr.setSpacing(8)
        self.sup_transport_lbl = QLabel("Определяю настроенную почту…")
        self.sup_transport_lbl.setWordWrap(True)
        self.sup_transport_lbl.setObjectName("subtitle")
        row_tr.addWidget(self.sup_transport_lbl, 1)
        b_mail_cfg = QPushButton("⚙ Настроить почту")
        b_mail_cfg.setObjectName("ghost")
        b_mail_cfg.setCursor(Qt.PointingHandCursor)
        b_mail_cfg.clicked.connect(lambda: self._switch_page(self.PAGE_SETTINGS))
        self._reg_i18n(b_mail_cfg, "support.mail_cfg", "text")
        row_tr.addWidget(b_mail_cfg)
        cv1.addLayout(row_tr)

        s_cfg = supportmod.support_settings(self.cfg)
        self.sup_auto_cb = QCheckBox(
            f"Автоматически отправлять отчёт о сбоях на {supportmod.SUPPORT_EMAIL}"
        )
        self.sup_auto_cb.setChecked(bool(s_cfg.get("auto_send_errors", True)))
        cv1.addWidget(self.sup_auto_cb)

        self.sup_logs_cb = QCheckBox(
            "Прикладывать санитизированный журнал, crash-логи и параметры ПК"
        )
        self.sup_logs_cb.setChecked(bool(s_cfg.get("include_logs", True)))
        cv1.addWidget(self.sup_logs_cb)
        _sup_logs_note = QLabel(
            "Пароли, токены, API-ключи и номера карт автоматически вырезаются перед отправкой."
        )
        _sup_logs_note.setObjectName("pageSub")
        _sup_logs_note.setWordWrap(True)
        cv1.addWidget(_sup_logs_note)

        row_cnt = QHBoxLayout()
        row_cnt.setSpacing(8)
        self.sup_contact_ed = QLineEdit()
        self.sup_contact_ed.setText(str(s_cfg.get("sender_contact") or ""))
        self.sup_contact_ed.setPlaceholderText("Ваш email или Telegram для обратного ответа (необязательно)…")
        row_cnt.addWidget(self.sup_contact_ed, 1)
        b_save_sup = QPushButton("💾 Сохранить")
        b_save_sup.setObjectName("ghost")
        b_save_sup.setCursor(Qt.PointingHandCursor)
        b_save_sup.clicked.connect(self._support_save_settings)
        row_cnt.addWidget(b_save_sup)
        cv1.addLayout(row_cnt)
        v.addWidget(c_cfg)

        # Карточка 2: Написать письмо в поддержку
        c_mail = self._card()
        cv2 = QVBoxLayout(c_mail)
        cv2.setContentsMargins(16, 14, 16, 14)
        cv2.setSpacing(8)
        cv2.addWidget(self._card_title(f"Написать письмо разработчику ({supportmod.SUPPORT_EMAIL})"))

        row_meta = QHBoxLayout()
        row_meta.setSpacing(8)
        self.sup_cat_cb = QComboBox()
        self.sup_cat_cb.addItems([
            "Ошибка в разделе",
            "Сбой или зависание",
            "Голос и микрофон",
            "Модели и GPU",
            "3D-персонаж",
            "Предложение по улучшению",
            "Другое",
        ])
        self.sup_cat_cb.setMinimumWidth(190)
        _no_wheel(self.sup_cat_cb)
        row_meta.addWidget(self.sup_cat_cb)
        self.sup_subject_ed = QLineEdit()
        self.sup_subject_ed.setPlaceholderText("Тема письма (например: Ошибка при запуске голоса / модели)…")
        row_meta.addWidget(self.sup_subject_ed, 1)
        cv2.addLayout(row_meta)

        self.sup_body_ed = QPlainTextEdit()
        self.sup_body_ed.setPlaceholderText(
            "Опишите, что произошло, что вы нажимали перед ошибкой и какой результат ожидали…"
        )
        self.sup_body_ed.setMinimumHeight(110)
        cv2.addWidget(self.sup_body_ed)

        self.sup_attach_diag_cb = QCheckBox(
            "Приложить диагностический пакет (ошибки, журнал и параметры ПК)"
        )
        self.sup_attach_diag_cb.setChecked(True)
        cv2.addWidget(self.sup_attach_diag_cb)

        btns = FlowLayout(margin=0, spacing=8)
        b_send = QPushButton(f"✉ Отправить на {supportmod.SUPPORT_EMAIL}")
        b_send.setObjectName("accent")
        b_send.setCursor(Qt.PointingHandCursor)
        b_send.clicked.connect(self._support_send_letter)
        btns.addWidget(b_send)

        b_mailto = QPushButton("🌐 Открыть в почтовике (mailto:)")
        b_mailto.setObjectName("ghost")
        b_mailto.setCursor(Qt.PointingHandCursor)
        b_mailto.clicked.connect(self._support_open_mailto)
        self._reg_i18n(b_mailto, "support.mailto", "text")
        btns.addWidget(b_mailto)

        b_prev = QPushButton("👁 Предпросмотр лога")
        b_prev.setObjectName("ghost")
        b_prev.setCursor(Qt.PointingHandCursor)
        b_prev.clicked.connect(self._support_preview_diag)
        self._reg_i18n(b_prev, "support.preview", "text")
        btns.addWidget(b_prev)

        b_copy = QPushButton("📋 Скопировать отчёт")
        b_copy.setObjectName("ghost")
        b_copy.setCursor(Qt.PointingHandCursor)
        b_copy.clicked.connect(self._support_copy_diag)
        self._reg_i18n(b_copy, "support.copy", "text")
        btns.addWidget(b_copy)
        cv2.addLayout(btns)

        self.sup_status_lbl = QLabel("")
        self.sup_status_lbl.setWordWrap(True)
        self.sup_status_lbl.setObjectName("subtitle")
        cv2.addWidget(self.sup_status_lbl)

        self.sup_preview_out = QPlainTextEdit()
        self.sup_preview_out.setReadOnly(True)
        self.sup_preview_out.setMinimumHeight(140)
        self.sup_preview_out.setPlaceholderText(
            "Здесь отображается собираемый диагностический пакет или текст выбранного отчёта…"
        )
        cv2.addWidget(self.sup_preview_out)
        v.addWidget(c_mail)

        # Карточка 3: Журнал авто-отчётов и писем
        c_hist = self._card()
        cv3 = QVBoxLayout(c_hist)
        cv3.setContentsMargins(16, 14, 16, 14)
        cv3.setSpacing(8)
        cv3.addWidget(self._card_title("История отчётов об ошибках и обращений"))

        hbtns = FlowLayout(margin=0, spacing=8)
        for lbl, slot in (
            ("↻ Обновить", self._refresh_support_page),
            ("📤 Доотправить очередь", self._support_flush_outbox),
            ("🧪 Проверить фиксацию ошибки", self._support_test_error),
            ("🗑 Очистить историю", self._support_clear_history),
        ):
            hb = QPushButton(lbl)
            hb.setObjectName("ghost")
            hb.setCursor(Qt.PointingHandCursor)
            hb.clicked.connect(slot)
            hbtns.addWidget(hb)
        cv3.addLayout(hbtns)

        self.sup_history_list = QListWidget()
        self.sup_history_list.setMinimumHeight(160)
        self.sup_history_list.itemClicked.connect(self._support_history_clicked)
        cv3.addWidget(self.sup_history_list)
        v.addWidget(c_hist)

        v.addStretch(1)
        return w

    def _refresh_support_page(self) -> None:
        self.cfg = cfgmod.load()
        self._apply_support_status({
            "settings": supportmod.support_settings(self.cfg),
            "transport": supportmod.detect_transport_status(self.cfg),
            "history": supportmod.list_history(60),
        })
        self.bus.send({"type": "support.status"})

    def _apply_support_status(self, payload: dict) -> None:
        s_cfg = payload.get("settings") or {}
        if hasattr(self, "sup_auto_cb") and "auto_send_errors" in s_cfg:
            self.sup_auto_cb.blockSignals(True)
            self.sup_auto_cb.setChecked(bool(s_cfg.get("auto_send_errors", True)))
            self.sup_auto_cb.blockSignals(False)
        if hasattr(self, "sup_logs_cb") and "include_logs" in s_cfg:
            self.sup_logs_cb.blockSignals(True)
            self.sup_logs_cb.setChecked(bool(s_cfg.get("include_logs", True)))
            self.sup_logs_cb.blockSignals(False)
        if hasattr(self, "sup_contact_ed") and "sender_contact" in s_cfg:
            if not self.sup_contact_ed.hasFocus():
                self.sup_contact_ed.setText(str(s_cfg.get("sender_contact") or ""))
        tr = payload.get("transport") or {}
        if hasattr(self, "sup_transport_lbl") and tr:
            state = "✔ Автоотправка активна" if tr.get("ready") else "ℹ Резервный режим (mailto: + локальная очередь)"
            self.sup_transport_lbl.setText(f"{state} — {tr.get('label', '')}")
        if hasattr(self, "sup_history_list") and "history" in payload:
            self.sup_history_list.clear()
            _st_map = {
                "sent_smtp": "✔ Отправлено SMTP",
                "sent_gmail": "✔ Отправлено Gmail",
                "mailto_opened": "🌐 Открыто mailto",
                "queued_outbox": "⏳ В очереди",
                "error": "⚠ Ошибка отправки",
            }
            for it in payload.get("history") or []:
                st_lbl = _st_map.get(str(it.get("status") or ""), str(it.get("status") or "?"))
                line = (
                    f"[{it.get('ts', '?')}] {st_lbl} | {it.get('category', '')} | "
                    f"{it.get('subject', '')} — {it.get('info', '')}"
                )
                item = QListWidgetItem(line)
                item.setData(Qt.UserRole, str(it.get("report_file") or ""))
                self.sup_history_list.addItem(item)

    def _support_save_settings(self) -> None:
        self.bus.send({
            "type": "support.save_settings",
            "auto_send_errors": self.sup_auto_cb.isChecked(),
            "include_logs": self.sup_logs_cb.isChecked(),
            "sender_contact": self.sup_contact_ed.text().strip(),
        })
        self._toast(APP_NAME, "Настройки поддержки сохранены.", 3500)

    def _support_send_letter(self) -> None:
        subj = self.sup_subject_ed.text().strip()
        body = self.sup_body_ed.toPlainText().strip()
        if not subj and not body:
            self._toast(APP_NAME, "Напишите тему или текст обращения перед отправкой.", 4500)
            return
        cat = self.sup_cat_cb.currentText()
        if hasattr(self, "sup_status_lbl"):
            self.sup_status_lbl.setText(f"Отправляю обращение на {supportmod.SUPPORT_EMAIL}…")
        self.bus.send({
            "type": "support.send",
            "category": cat,
            "subject": subj or f"[Ной] {cat}",
            "message": body,
            "include_diag": self.sup_attach_diag_cb.isChecked(),
            "contact": self.sup_contact_ed.text().strip(),
            "open_mailto": True,
        })

    def _support_open_mailto(self) -> None:
        cat = self.sup_cat_cb.currentText()
        subj = self.sup_subject_ed.text().strip() or f"[Ной v{__version__}] {cat}"
        body = self.sup_body_ed.toPlainText().strip()
        if self.sup_attach_diag_cb.isChecked():
            pkg = supportmod.collect_diagnostic_package(
                category=cat,
                summary=body or subj,
                contact=self.sup_contact_ed.text().strip(),
            )
            self.sup_preview_out.setPlainText(pkg)
            full_text = pkg
        else:
            full_text = supportmod.sanitize_report_text(body, self.cfg)
        url = supportmod.compose_mailto_url(subj, full_text)
        QDesktopServices.openUrl(QUrl(url))
        self._toast(APP_NAME, f"Открываю почтовый клиент для {supportmod.SUPPORT_EMAIL}.", 4500)

    def _support_preview_diag(self) -> None:
        self.bus.send({
            "type": "support.preview",
            "category": self.sup_cat_cb.currentText(),
            "subject": self.sup_subject_ed.text().strip(),
            "message": self.sup_body_ed.toPlainText().strip(),
            "contact": self.sup_contact_ed.text().strip(),
        })

    def _support_copy_diag(self) -> None:
        txt = self.sup_preview_out.toPlainText().strip()
        if not txt:
            txt = supportmod.collect_diagnostic_package(
                category=self.sup_cat_cb.currentText(),
                summary=self.sup_body_ed.toPlainText().strip() or self.sup_subject_ed.text().strip(),
                contact=self.sup_contact_ed.text().strip(),
            )
            self.sup_preview_out.setPlainText(txt)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(txt)
        self._toast(APP_NAME, "Диагностический отчёт скопирован в буфер обмена.", 3500)

    def _support_flush_outbox(self) -> None:
        self.bus.send({"type": "support.flush"})

    def _support_test_error(self) -> None:
        journal.error("проверка_поддержки", "тестовая фиксация сбоя пользователем", "проверка тракта Поддержки ПО")
        QTimer.singleShot(400, self._refresh_support_page)
        self._toast(APP_NAME, f"Тестовая ошибка зафиксирована (цель: {supportmod.SUPPORT_EMAIL}).", 5000)

    def _support_clear_history(self) -> None:
        self.bus.send({"type": "support.clear"})

    def _support_history_clicked(self, item: QListWidgetItem) -> None:
        rf = str(item.data(Qt.UserRole) or "").strip()
        if rf and Path(rf).is_file():
            try:
                self.sup_preview_out.setPlainText(Path(rf).read_text(encoding="utf-8", errors="replace"))
            except Exception as exc:
                self.sup_preview_out.setPlainText(f"Не удалось прочитать файл отчёта: {exc}")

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

    # ================================================================== ДЕЙСТВИЯ
    def _actions_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Действия — все умения Ной")
        cap.setObjectName("page")
        self._reg_i18n(cap, "actions.title", "text")
        v.addWidget(cap)
        sub = QLabel("Каждое действие помечено уровнем риска: «безопасно» выполняется сразу, "
                     "«с подтверждением» — только после вашего разрешения. Вы можете задать "
                     "индивидуальное правило для любого действия ниже.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "actions.sub", "text")
        v.addWidget(sub)
        self._build_os_control_autonomy(v)
        self.actions_filter = QLineEdit()
        self.actions_filter.setPlaceholderText("Поиск действия по названию или описанию (например: job, models, appgen, exo)…")
        self.actions_filter.setClearButtonEnabled(True)
        self.actions_filter.textChanged.connect(self._filter_actions_list)
        self._reg_i18n(self.actions_filter, "actions.filter_ph", "placeholder")
        v.addWidget(self.actions_filter)
        self.actions_list = QListWidget()
        self.actions_list.setWordWrap(True)
        self.actions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.actions_list.currentItemChanged.connect(self._on_action_selected)
        v.addWidget(self.actions_list, 1)

        prow = QHBoxLayout()
        prow.setSpacing(8)
        plab = QLabel("Правило для выбранного:")
        plab.setObjectName("pageSub")
        self._reg_i18n(plab, "actions.rule_lbl", "text")
        self.cmb_action_policy = QComboBox()
        self.cmb_action_policy.addItem("По умолчанию (auto)", "auto")
        self.cmb_action_policy.addItem("Всегда разрешать (safe)", "safe")
        self.cmb_action_policy.addItem("Всегда спрашивать (confirm)", "confirm")
        self.cmb_action_policy.addItem("Запретить (deny)", "deny")
        _no_wheel(self.cmb_action_policy)
        b_apply = QPushButton("Применить правило")
        b_apply.setCursor(Qt.PointingHandCursor)
        b_apply.clicked.connect(self._apply_action_policy)
        self._reg_i18n(b_apply, "actions.rule_apply", "text")
        prow.addWidget(plab)
        prow.addWidget(self.cmb_action_policy, 1)
        prow.addWidget(b_apply)
        v.addLayout(prow)
        return w

    def _build_os_control_autonomy(self, parent_layout) -> None:
        """Expose only catalogued low-risk reversible OS operations as opt-in autonomy."""
        group = QGroupBox("Ограниченная автономность управления ОС")
        layout = QVBoxLayout(group)
        layout.setSpacing(6)
        description = QLabel(
            "Автоматически могут выполняться только явно отмеченные обратимые операции "
            "текущего пользователя без повышения прав. Инвентаризация, статусы защиты "
            "и остальные операции всегда требуют отдельного подтверждения. "
            "Mind/EvolutionEngine эти полномочия не получают."
        )
        description.setWordWrap(True)
        description.setObjectName("pageSub")
        layout.addWidget(description)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Режим:"))
        self.cmb_os_control_autonomy = QComboBox()
        self.cmb_os_control_autonomy.addItem("Только отдельные подтверждения", "confirm_only")
        self.cmb_os_control_autonomy.addItem("Ограниченный — разрешённые ниже операции", "bounded")
        _no_wheel(self.cmb_os_control_autonomy)
        mode_row.addWidget(self.cmb_os_control_autonomy, 1)
        layout.addLayout(mode_row)

        try:
            from noah.actions.os_control import auto_allowlist_options
            options = auto_allowlist_options()
        except Exception:
            options = ()
        current_cfg = getattr(self, "cfg", {})
        os_cfg = current_cfg.get("os_control") if isinstance(current_cfg, dict) else {}
        if not isinstance(os_cfg, dict):
            os_cfg = {}
        configured = os_cfg.get("auto_allowlist") or []
        configured_ids = (
            {str(item).strip() for item in configured}
            if isinstance(configured, (list, tuple, set)) else set()
        )
        valid_ids = {spec.operation_id for spec in options}

        self.os_control_allowlist_checkboxes = {}
        for spec in options:
            checkbox = QCheckBox(f"{spec.title} ({spec.operation_id})")
            checkbox.setChecked(spec.operation_id in configured_ids)
            checkbox.setToolTip(
                f"Область: {spec.scope}. Права: {spec.required_privilege}. "
                "Подтверждение нельзя заменить общим правилом для действия."
            )
            self.os_control_allowlist_checkboxes[spec.operation_id] = checkbox
            layout.addWidget(checkbox)
        if not valid_ids:
            unavailable = QLabel("Нет операций, подходящих для автономного режима.")
            unavailable.setObjectName("pageSub")
            layout.addWidget(unavailable)

        save_button = QPushButton("Сохранить полномочия ОС")
        save_button.setCursor(Qt.PointingHandCursor)
        save_button.clicked.connect(self._apply_os_control_autonomy)
        layout.addWidget(save_button)
        parent_layout.addWidget(group)

        mode = str(os_cfg.get("autonomy_mode") or "confirm_only").strip().lower()
        if mode not in {"bounded", "confirm_only"}:
            mode = "confirm_only"
        mode_index = self.cmb_os_control_autonomy.findData(mode)
        if mode_index >= 0:
            self.cmb_os_control_autonomy.setCurrentIndex(mode_index)

    def _apply_os_control_autonomy(self) -> None:
        mode = str(self.cmb_os_control_autonomy.currentData() or "confirm_only")
        if mode not in {"bounded", "confirm_only"}:
            mode = "confirm_only"
        try:
            from noah.actions.os_control import configure_autonomy_policy
        except Exception:
            self._toast(APP_NAME, "Каталог полномочий ОС недоступен; настройки не изменены.", 5000)
            return
        checkboxes = getattr(self, "os_control_allowlist_checkboxes", {})
        selected_ids = [
            operation_id
            for operation_id, checkbox in checkboxes.items()
            if checkbox.isChecked()
        ]

        try:
            cfg = cfgmod.load()
        except Exception:
            cfg = None
        if not isinstance(cfg, dict):
            self._toast(APP_NAME, "Не удалось прочитать настройки; полномочия ОС не изменены.", 5000)
            return
        try:
            cfg = configure_autonomy_policy(cfg, mode, selected_ids)
        except Exception:
            self._toast(APP_NAME, "Не удалось проверить разрешённые операции; полномочия ОС не изменены.", 5000)
            return
        try:
            cfgmod.save(cfg)
        except Exception:
            self._toast(APP_NAME, "Не удалось сохранить настройки; полномочия ОС не обновлены.", 5000)
            return
        self.cfg = cfg
        self.bus.send({"type": "config.updated"})
        self.bus.send({"type": "actions.list"})
        self._toast(APP_NAME, "Ограниченные полномочия ОС сохранены.", 4000)

    def _on_action_selected(self, cur, _prev=None) -> None:
        if cur is None:
            return
        name = str(cur.data(Qt.UserRole) or "")
        if not name:
            return
        pol = str(((self.cfg.get("actions") or {}).get("overrides") or {}).get(name, "auto") or "auto")
        idx = self.cmb_action_policy.findData(pol)
        if idx >= 0:
            self.cmb_action_policy.setCurrentIndex(idx)

    def _apply_action_policy(self) -> None:
        it = self.actions_list.currentItem()
        if it is None:
            self._toast(APP_NAME, "Сначала выберите действие в списке.", 4000)
            return
        name = str(it.data(Qt.UserRole) or "")
        if not name:
            return
        pol = str(self.cmb_action_policy.currentData() or "auto")
        if pol == "safe" and bool(it.data(Qt.UserRole + 1)):
            self._toast(APP_NAME, "Для этого действия общий safe не снимает проверку каждой операции.", 5000)
            return
        cfg = cfgmod.load()
        ov = cfg.setdefault("actions", {}).setdefault("overrides", {})
        if pol == "auto":
            ov.pop(name, None)
        else:
            ov[name] = pol
        cfgmod.save(cfg)
        self.cfg = cfg
        self.bus.send({"type": "config.updated"})
        self.bus.send({"type": "actions.list"})
        self._toast(APP_NAME, f"Правило для «{name}»: {self.cmb_action_policy.currentText()}", 4000)

    def _filter_actions_list(self, _text: str = "") -> None:
        self._fill_actions(list(getattr(self, "_actions_cache", []) or []))

    def _fill_actions(self, items: list[dict]) -> None:
        self._actions_cache = items
        q = str(self.actions_filter.text() if hasattr(self, "actions_filter") else "").strip().lower()
        cur_name = ""
        if self.actions_list.currentItem() is not None:
            cur_name = str(self.actions_list.currentItem().data(Qt.UserRole) or "")
        self.actions_list.clear()
        risk_colors = {"safe": "#34d399", "confirm": "#fbbf24", "динамический": "#8fd7ff", "deny": "#fca5a5"}
        pol_labels = {"safe": "правило: разрешено всегда",
                      "confirm": "правило: спрашивать всегда",
                      "deny": "правило: запрещено"}
        overrides = ((self.cfg.get("actions") or {}).get("overrides") or {})
        reselect = None
        for a in items:
            name = str(a.get("name") or "")
            desc_s = str(a.get("description") or "")
            if q and q not in name.lower() and q not in desc_s.lower():
                continue
            risk = a.get("risk", "динамический")
            pol = str(a.get("policy") or overrides.get(name, "auto") or "auto")
            policy_locked = bool(a.get("policy_locked", False))
            disp_risk = pol if pol in ("safe", "confirm", "deny") else risk
            color = risk_colors.get(disp_risk, "#d8cff2")
            badge = f" · [{pol_labels[pol]}]" if pol in pol_labels else ""
            title = f"{name}   ·   {RISK_LABELS.get(risk, risk)}{badge}"
            row = QListWidgetItem(f"{title}\n   {a.get('description', '')}")
            row.setData(Qt.UserRole, name)
            row.setData(Qt.UserRole + 1, policy_locked)
            row.setForeground(QColor(color))
            row.setToolTip(
                f"Действие: {name}\n"
                f"Риск: {RISK_LABELS.get(risk, risk)} · Политика: {pol}\n"
                + ("Ограничение: общий safe не понижает риск операции.\n" if policy_locked else "")
                + f"Что делает: {desc_s or 'Встроенное умение Ноя.'}"
            )
            self.actions_list.addItem(row)
            if name == cur_name:
                reselect = row
        if reselect is not None:
            self.actions_list.setCurrentItem(reselect)

    # ================================================================== НАСТРОЙКИ
    def _settings_page(self) -> QWidget:
        self._test_btns: dict[str, QPushButton] = {}
        self._test_workers: list[_KeyTestWorker] = []
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(10)

        # v0.35.0 (чекап): простой режим настроек — показываем только
        # основное, второстепенное — за «Подробно». Чтобы раздел не
        # захлёстнул пользователя кучей полей.
        self._settings_extra: list = []
        _simple_row = QHBoxLayout()
        self.cb_settings_simple = QCheckBox("Простые настройки — только основное")
        self.cb_settings_simple.setChecked(True)
        self.cb_settings_simple.setToolTip(
            "В простом режиме скрываются продвинутые параметры (профили, специалисты, "
            "бэкапы и whitelist host). Вкладка «Островок, Обучение и Мобильный» доступна всегда.")
        self.cb_settings_simple.toggled.connect(self._toggle_settings_simple)
        self._reg_i18n(self.cb_settings_simple, "settings.simple_mode", "text")
        _simple_row.addWidget(self.cb_settings_simple)
        _simple_row.addStretch(1)
        v.addLayout(_simple_row)

        self._settings_tabs = QTabWidget()
        self._settings_tabs.setObjectName("settingsTabs")

        def _mk_settings_tab():
            sc = _AdaptiveScrollArea()
            cnt = QWidget()
            lay = QVBoxLayout(cnt)
            lay.setContentsMargins(12, 12, 12, 12)
            lay.setSpacing(10)
            sc.setWidget(cnt)
            return sc, cnt, lay

        _t0_sc, _t0_cnt, iv_main = _mk_settings_tab()
        _t1_sc, _t1_cnt, iv_isl = _mk_settings_tab()
        _t2_sc, _t2_cnt, iv_voice = _mk_settings_tab()
        _t3_sc, _t3_cnt, iv_sys = _mk_settings_tab()
        iv = iv_main  # для совместимости создания секций; ниже раскладываем по вкладкам
        _spec_boxes: list = []

        gb_me = QGroupBox("Знакомство")
        self._reg_i18n(gb_me, "settings.gb.me", "title")
        flm = QFormLayout(gb_me)
        _prof = self.cfg.get("profiles", {})
        _prof_data = (_prof.get("data") or {}).get(str(_prof.get("active") or "default")) or {}
        _pname = str(_prof_data.get("user_name") or self.cfg.get("user_name", ""))
        self.ed_user_name = QLineEdit(_pname)
        self.ed_user_name.setPlaceholderText("Как к вам обращаться (например, Илья)")
        self._reg_i18n(self.ed_user_name, "settings.ph.user_name", "placeholder")
        self._reg_form_row(flm, "Ваше имя:", self.ed_user_name, "settings.lbl.user_name")
        iv.addWidget(gb_me)

        # Фаза 5 «Профили»: для нескольких людей за одним ПК
        gb_prof = QGroupBox("Профили — если за компьютером сидят несколько людей")
        self._reg_i18n(gb_prof, "settings.gb.prof", "title")
        flp = QFormLayout(gb_prof)
        self.cb_profile = QComboBox()
        self.cb_profile.addItems(self._profiles_known or ["default"])
        self.cb_profile.setCurrentText(self._profile_v)
        _no_wheel(self.cb_profile)
        self.btn_profile_switch = QPushButton("Переключить")
        self.btn_profile_switch.setObjectName("ghost")
        self.btn_profile_switch.setCursor(Qt.PointingHandCursor)
        self.btn_profile_switch.clicked.connect(lambda: self.bus.send(
            {"type": "profile.switch", "name": self.cb_profile.currentText()}))
        prow = QHBoxLayout()
        prow.addWidget(self.cb_profile, 1)
        prow.addWidget(self.btn_profile_switch)
        flp.addRow("Активный профиль:", prow)
        self.cb_ask_profile = QCheckBox("При запуске спрашивать, кто за компьютером")
        self.cb_ask_profile.setChecked(bool(_prof.get("ask_on_start", False)))
        flp.addRow(self.cb_ask_profile)
        self.cb_wizard = QCheckBox("Анкета-знакомство при первом запуске профиля "
                                   "(вопросы о вкусах — для рекомендаций)")
        self.cb_wizard.setChecked(bool(_prof.get("wizard_on_start", True)))
        flp.addRow(self.cb_wizard)
        prof_hint = QLabel(
            "У каждого профиля СВОИ диалоги, память, напоминания, имя и город — "
            "знания и привычки не перемешаются. Переключать можно прямо в диалоге: "
            "«я Аня», «меня зовут Аня», «профиль Аня», или кнопкой «Профиль» в меню "
            "слева, или вопросом «кто за компьютером?». Напоминания срабатывают "
            "только у активного профиля.")
        prof_hint.setObjectName("pageSub")
        prof_hint.setWordWrap(True)
        flp.addRow(prof_hint)
        iv.addWidget(gb_prof)
        self._settings_extra.append(gb_prof)

        gb_local = QGroupBox("Локальный мозг (Ollama / llama.cpp PrismML) — основной")
        self._reg_i18n(gb_local, "settings.gb.local", "title")
        fl = QFormLayout(gb_local)
        self.cmb_local_provider = QComboBox()
        self.cmb_local_provider.addItems(["ollama", "llamacpp"])
        self.cmb_local_provider.setCurrentText(str(self.cfg["brains"]["local"].get("provider", "ollama")))
        _no_wheel(self.cmb_local_provider)
        self.cmb_local_provider.setToolTip(
            "ollama — внешний сервис Ollama; llamacpp — встроенный адаптивный llama-server "
            "(поддержка обычных GGUF и Ternary-Bonsai-2.5-27B Q2_0 с оффлоадом в RAM).")
        self._reg_form_row(fl, "Движок локально:", self.cmb_local_provider, "settings.lbl.local_engine")
        self.cmb_local_flavor = QComboBox()
        self.cmb_local_flavor.addItems(["auto", "prismml", "stock"])
        self.cmb_local_flavor.setCurrentText(str(self.cfg["brains"]["local"].get("flavor", "auto")))
        _no_wheel(self.cmb_local_flavor)
        self.cmb_local_flavor.setToolTip(
            "auto — предпочитает форк PrismML-Eng/llama.cpp (если есть) и совместим со стоковым; "
            "prismml — форк PrismML с быстрым Q2_0/MTP; stock — стандартный llama.cpp.")
        _flav_row = QHBoxLayout()
        _flav_row.addWidget(self.cmb_local_flavor, 1)
        self.btn_setup_prismml = QPushButton("Скачать PrismML")
        self.btn_setup_prismml.setObjectName("ghost")
        self.btn_setup_prismml.setCursor(Qt.PointingHandCursor)
        self.btn_setup_prismml.setToolTip(
            "Скачать прекомпилированный адаптивный бинарник PrismML-Eng/llama.cpp "
            "(CUDA 12.4 / Vulkan / CPU под Windows или Linux)")
        self.btn_setup_prismml.clicked.connect(self._setup_prismml_clicked)
        self._reg_i18n(self.btn_setup_prismml, "settings.btn.prismml", "text")
        _flav_row.addWidget(self.btn_setup_prismml, 0)
        self._reg_form_row(fl, "Сборка llama.cpp:", _flav_row, "settings.lbl.local_flavor")
        self.ed_vram_cap = QLineEdit(str(self.cfg["brains"].get("vram_cap_gb", 8.0)))
        self.ed_vram_cap.setPlaceholderText("8.0 (лимит VRAM на массовых ПК с оффлоадом в RAM)")
        self._reg_form_row(fl, "Потолок VRAM (ГБ):", self.ed_vram_cap, "settings.lbl.vram_cap")
        self.ed_base_url = QLineEdit(self.cfg["brains"]["local"]["base_url"])

        def _sync_local_base_url(prov: str) -> None:
            p_low = str(prov or "").strip().lower()
            cur = self.ed_base_url.text().strip()
            ollama_defs = {"", "http://localhost:11434", "http://127.0.0.1:11434"}
            llama_defs = {"", "http://127.0.0.1:8080/v1", "http://localhost:8080/v1", "http://127.0.0.1:8080"}
            if p_low == "llamacpp" and cur.rstrip("/") in ollama_defs:
                self.ed_base_url.setText("http://127.0.0.1:8080/v1")
            elif p_low == "ollama" and cur.rstrip("/") in llama_defs:
                self.ed_base_url.setText("http://localhost:11434")

        self.cmb_local_provider.currentTextChanged.connect(_sync_local_base_url)
        _sync_local_base_url(self.cmb_local_provider.currentText())
        self.cb_model = QComboBox()
        self.cb_model.setEditable(True)
        _no_wheel(self.cb_model)
        self.ed_num_ctx = QLineEdit(str(self.cfg["brains"]["local"].get("num_ctx", 8192)))
        self._reg_form_row(fl, "Адрес сервера:", self.ed_base_url, "settings.lbl.server_url")
        row = QHBoxLayout()
        self.refresh_btn = QPushButton("Обновить список")
        self.refresh_btn.setObjectName("ghost")
        self.refresh_btn.clicked.connect(self._refresh_models)
        self._reg_i18n(self.refresh_btn, "settings.btn.refresh_list", "text")
        row.addWidget(self.cb_model, 1)
        row.addWidget(self.refresh_btn)
        self._reg_form_row(fl, "Модель:", row, "settings.lbl.model")
        # подсказка: модели зрения не годятся для диалога (зацикливаются)
        self.local_model_hint = QLabel("")
        self.local_model_hint.setObjectName("pageSub")
        self.local_model_hint.setWordWrap(True)
        fl.addRow(self.local_model_hint)
        self.lbl_model_sources = QLabel(
            "Источники моделей и движка: "
            "HuggingFace (https://huggingface.co/Qwen · bartowski · prism-ml/Ternary-Bonsai-2.5-27B-GGUF · "
            "notmax123/BlueV3-onnx · istupakov/gigaam-v3-onnx · https://hf-mirror.com) · "
            "GitHub (https://github.com/PrismML-Eng/llama.cpp · https://github.com/ggml-org/llama.cpp · "
            "https://github.com/hanoric11-ops/Noah)"
        )
        self.lbl_model_sources.setObjectName("pageSub")
        self.lbl_model_sources.setWordWrap(True)
        self.lbl_model_sources.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.lbl_model_sources.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_model_sources.setToolTip(
            "Прямые проверенные источники локальных моделей (HuggingFace + hf-mirror) и движков llama.cpp (GitHub). "
            "Полная карта ссылок (HF / GitHub / 3D) также доступна в разделе «Безопасность»."
        )
        fl.addRow("Источники моделей:", self.lbl_model_sources)

        def _local_model_hint_update(text: str) -> None:
            t = str(text or "").lower()
            if any(v in t for v in ("moondream", "llava", "minicpm-v", "bakllava")):
                self.local_model_hint.setText(
                    f"⚠ «{text}» — модель ЗРЕНИЯ: она описывает картинки, но почти не умеет "
                    "вести диалог (зацикливается, выдаёт бессвязный текст). Для разговоров "
                    "поставьте чат-модель: ollama pull qwen3:4b (2,6 ГБ) — и выберите её здесь. "
                    "Moondream оставьте для «Модели зрения» ниже.")
                self.local_model_hint.setStyleSheet("color:#fbbf24;")
            else:
                self.local_model_hint.setText("")
                self.local_model_hint.setStyleSheet("")

        self.cb_model.currentTextChanged.connect(_local_model_hint_update)
        _local_model_hint_update(self.cb_model.currentText())
        self.ed_num_predict = QLineEdit(str(self.cfg["brains"]["local"].get("num_predict", 3072)))
        self.ed_num_predict.setPlaceholderText("3072 (или до 16384) — предел длины ответа. Больше — длинные ответы не обрываются")
        self._reg_form_row(fl, "Контекст (num_ctx):", self.ed_num_ctx, "settings.lbl.num_ctx")
        self._reg_form_row(fl, "Максимум ответа (токены):", self.ed_num_predict, "settings.lbl.num_predict")
        # Выбор слоёв GPU (brains.local.num_gpu) для Ollama и llama.cpp
        self.cmb_num_gpu = QComboBox()
        self.cmb_num_gpu.setEditable(True)
        _no_wheel(self.cmb_num_gpu)
        for _lbl_g, _val_g in (
            ("Авто (GPU если есть, -1)", -1),
            ("Только процессор (CPU, 0)", 0),
            ("Частично (16 слоёв на GPU)", 16),
            ("Много (24 слоя на GPU)", 24),
            ("Максимум на GPU (все слои, 99)", 99),
        ):
            self.cmb_num_gpu.addItem(_lbl_g, _val_g)
        try:
            _cur_ng = int(self.cfg["brains"]["local"].get("num_gpu", -1))
        except (TypeError, ValueError):
            _cur_ng = -1
        _ng_idx = self.cmb_num_gpu.findData(_cur_ng)
        if _ng_idx >= 0:
            self.cmb_num_gpu.setCurrentIndex(_ng_idx)
        else:
            self.cmb_num_gpu.setCurrentText(str(_cur_ng))
        self.cmb_num_gpu.setToolTip(
            "Сколько слоёв локальной модели переносить на видеокарту:\n"
            "• -1 (Авто) — движок сам решает по видеопамяти;\n"
            "• 0 — только процессор (экономит всю видеопамять);\n"
            "• 16 / 24 / 99 — принудительно (можно ввести своё число).")
        self._reg_form_row(fl, "Слои на видеокарте (num_gpu):", self.cmb_num_gpu, "settings.lbl.num_gpu")
        _hw_row = QHBoxLayout()
        self.lbl_hw_status = QLabel("")
        self.lbl_hw_status.setObjectName("pageSub")
        self.lbl_hw_status.setWordWrap(True)
        self.btn_hw_refresh = QPushButton("Обновить")
        self.btn_hw_refresh.setObjectName("ghost")
        self.btn_hw_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_hw_refresh.setToolTip("Перепроверить видеокарту, свободную VRAM и ускорители")
        self.btn_hw_refresh.clicked.connect(lambda: self._refresh_hw_status(force=True))
        self._reg_i18n(self.btn_hw_refresh, "btn.refresh", "text")
        _hw_row.addWidget(self.lbl_hw_status, 1)
        _hw_row.addWidget(self.btn_hw_refresh, 0)
        self._reg_form_row(fl, "Железо и VRAM:", _hw_row, "settings.lbl.hw_vram")
        self._refresh_hw_status(force=False)
        self.cmb_setup_profile = QComboBox()
        _no_wheel(self.cmb_setup_profile)
        for _prof_lbl, _prof_val in (
            ("Умный автоподбор под ваш ПК (рекомендуется)", "recommended"),
            ("Лёгкий режим (CPU / до 2.6 ГБ)", "lite"),
            ("Максимальное качество (16+ ГБ RAM / GPU)", "performance"),
            ("Ручной / только облако (без автозагрузки)", "manual"),
        ):
            self.cmb_setup_profile.addItem(_prof_lbl, _prof_val)
        _cur_sp = str(self.cfg["brains"].get("setup_profile", "recommended") or "recommended").strip().lower()
        _sp_idx = self.cmb_setup_profile.findData(_cur_sp)
        self.cmb_setup_profile.setCurrentIndex(_sp_idx if _sp_idx >= 0 else 0)
        self.cmb_setup_profile.setToolTip(
            "Профиль подбора локальных ИИ-моделей при первом запуске или переподборе."
        )
        self._reg_form_row(fl, "Профиль моделей ИИ:", self.cmb_setup_profile, "settings.lbl.setup_profile")

        _mdir_row = QHBoxLayout()
        self.ed_models_dir = QLineEdit(str(self.cfg["brains"].get("models_dir", "") or ""))
        self.ed_models_dir.setPlaceholderText("Автовыбор лучшего диска (или укажите свой путь, например D:\\Noah\\models)")
        self.btn_models_dir_browse = QPushButton("Обзор…")
        self.btn_models_dir_browse.setObjectName("ghost")
        self.btn_models_dir_browse.setCursor(Qt.PointingHandCursor)

        def _pick_models_dir() -> None:
            start_dir = self.ed_models_dir.text().strip() or str(Path.home())
            chosen = QFileDialog.getExistingDirectory(self, "Папка для хранения моделей ИИ", start_dir)
            if chosen:
                self.ed_models_dir.setText(chosen)

        self.btn_models_dir_browse.clicked.connect(_pick_models_dir)
        self._reg_i18n(self.btn_models_dir_browse, "btn.browse", "text")
        _mdir_row.addWidget(self.ed_models_dir, 1)
        _mdir_row.addWidget(self.btn_models_dir_browse, 0)
        self._reg_form_row(fl, "Папка моделей ИИ:", _mdir_row, "settings.lbl.models_dir")

        _prov_row = QHBoxLayout()
        self.lbl_storage_dir = QLabel(self._format_storage_label())
        self.lbl_storage_dir.setObjectName("pageSub")
        self.lbl_storage_dir.setWordWrap(True)
        self.btn_autoprovision = QPushButton("Подобрать и скачать всё")
        self.btn_autoprovision.setObjectName("ghost")
        self.btn_autoprovision.setCursor(Qt.PointingHandCursor)
        self.btn_autoprovision.setToolTip(
            "Проверить ресурсы ПК и диски, выбрать оптимальный диск и автоматически "
            "скачать локальную модель чата, модель зрения (VLM) и движок llama-server"
        )
        self.btn_autoprovision.clicked.connect(lambda: self._maybe_start_autoprovision(manual=True))
        self._reg_i18n(self.btn_autoprovision, "settings.btn.autoprovision", "text")
        _prov_row.addWidget(self.lbl_storage_dir, 1)
        _prov_row.addWidget(self.btn_autoprovision, 0)
        self._reg_form_row(fl, "Хранилище и комплект:", _prov_row, "settings.lbl.storage")
        # v0.8.0 «Скорость»: без размышлений и с коротким контекстом
        self.cb_fast = QCheckBox("Быстрый режим: без размышлений, короткий контекст — ответ за 1–3 с")
        self.cb_fast.setChecked(bool(self.cfg["brains"]["local"].get("fast", True)))
        self._reg_i18n(self.cb_fast, "settings.cb.fast", "text")
        fl.addRow(self.cb_fast)
        fast_hint = QLabel(
            "Быстрый режим отключает скрытые «размышления» qwen3 (они съедали до 80% времени), "
            "сокращает контекст и подкачивает модель в память заранее (прогрев при старте). "
            "Ответы приходят потоково — первые слова видны уже через секунду. "
            "Для скорости 1–3 с на процессоре поставьте qwen3:4b (ollama pull qwen3:4b): "
            "модели 7b–8b физически не могут отвечать за 3 секунды на процессоре.")
        fast_hint.setObjectName("pageSub")
        fast_hint.setWordWrap(True)
        fl.addRow(fast_hint)
        iv.addWidget(gb_local)

        gb_cloud = QGroupBox("Облачный мозг (ускорение, бесплатный тариф)")
        self._reg_i18n(gb_cloud, "settings.gb.cloud", "title")
        flc = QFormLayout(gb_cloud)
        self.cb_cloud_on = QCheckBox("Включить облако (нужен бесплатный API-ключ)")
        self.cb_cloud_on.setChecked(bool(self.cfg["brains"]["cloud"].get("enabled")))
        self._reg_i18n(self.cb_cloud_on, "settings.cb.cloud_on", "text")
        self.cmb_provider = QComboBox()
        self.cmb_provider.addItems(["groq", "openrouter", "glm", "glm_bigmodel"])
        self.cmb_provider.setCurrentText(self.cfg["brains"]["cloud"].get("provider", "groq"))
        _no_wheel(self.cmb_provider)
        self.ed_api_key = QLineEdit(self.cfg["brains"]["cloud"].get("api_key", ""))
        self.ed_api_key.setPlaceholderText("Вставьте ключ (хранится только на вашем ПК)")
        self._autostrip(self.ed_api_key)
        self.ed_cloud_model = QLineEdit(self.cfg["brains"]["cloud"].get("model", ""))
        self.cmb_provider.currentTextChanged.connect(
            lambda p: self._sync_model_default(p, self.ed_cloud_model))
        self._sync_model_default(self.cmb_provider.currentText(), self.ed_cloud_model)
        flc.addRow(self.cb_cloud_on)
        self._reg_form_row(flc, "Провайдер:", self.cmb_provider, "settings.lbl.provider")
        cloud_key_row = QHBoxLayout()
        cloud_key_row.addWidget(self.ed_api_key, 1)
        cloud_key_row.addWidget(self._mk_test_btn(
            "cloud", self.cmb_provider, self.ed_api_key, self.ed_cloud_model))
        self._reg_form_row(flc, "API-ключ:", cloud_key_row, "settings.lbl.api_key")
        cloud_model_row = QHBoxLayout()
        cloud_model_row.addWidget(self.ed_cloud_model, 1)
        cloud_model_row.addWidget(self._mk_pick_btn(
            "cloud", self.cmb_provider, self.ed_api_key, self.ed_cloud_model))
        self._reg_form_row(flc, "Модель:", cloud_model_row, "settings.lbl.model")
        cloud_hint = QLabel(
            "Ной сам опознаёт платформу по виду ключа (gsk_… — Groq, sk-or-… — OpenRouter, "
            "32 шестнадцатеричных знака — bigmodel.cn, «32 знака.хвост» — Z.ai) и при ошибке "
            "сам перебирает бесплатные модели и родственный эндпоинт. Кнопка «Подобрать» "
            "спрашивает у API список моделей и подставляет бесплатную. Если видите «код 1113 / "
            "недостаточно баланса» — ключ создан в разделе GLM Coding Plan (там ключи "
            "НЕ работают с обычным API): создайте ключ в разделе обычного API (z.ai → API Keys) "
            "или возьмите его на open.bigmodel.cn.")
        cloud_hint.setObjectName("pageSub")
        cloud_hint.setWordWrap(True)
        flc.addRow(cloud_hint)
        key_help_row = QHBoxLayout()
        self.btn_key_help = QPushButton("Как получить бесплатный ключ")
        self.btn_key_help.setObjectName("ghost")
        self.btn_key_help.setCursor(Qt.PointingHandCursor)
        self.btn_key_help.setToolTip("Пошаговая инструкция: где именно создавать ключ, "
                                     "чтобы GLM-flash работал бесплатно (и почему бывает код 1113)")
        self.btn_key_help.clicked.connect(self._key_help_dialog)
        self._reg_i18n(self.btn_key_help, "settings.btn.key_help", "text")
        key_help_row.addWidget(self.btn_key_help)
        key_help_row.addStretch(1)
        flc.addRow(key_help_row)
        iv.addWidget(gb_cloud)

        # мозги-специалисты (Фаза 4.6 «Три мозга») — поиск и саморазвитие
        spec_cfg = self.cfg["brains"].get("specialists", {})
        self._spec_widgets: dict[str, dict] = {}
        spec_roles = (
            ("search", "Поиск в интернете",
             "Обрабатывает результаты «поищи в интернете». Например: glm-4.5-flash, z-ai/glm-4.5-air:free или локальная GGUF (llamacpp)"),
            ("selfdev", "Саморазвитие",
             "Разбирает отчёты «проверь себя». Например: bonsai-2.5-27b-q2 (llamacpp), glm-4.5-flash или z-ai/glm-4.5-air:free"),
        )
        for role, title, hint in spec_roles:
            sc = spec_cfg.get(role, {})
            gb = QGroupBox(f"Мозг-специалист: {title}")
            self._reg_i18n(gb, f"settings.gb.spec_{role}", "title")
            fls2 = QFormLayout(gb)
            cb_on = QCheckBox("Включить этого специалиста")
            cb_on.setChecked(bool(sc.get("enabled", False)))
            fls2.addRow(cb_on)
            cmb = QComboBox()
            cmb.addItems(["llamacpp", "glm", "glm_bigmodel", "openrouter", "groq"])
            cmb.setCurrentText(str(sc.get("provider", "glm")))
            _no_wheel(cmb)
            fls2.addRow("Провайдер:", cmb)
            ed_key = QLineEdit(str(sc.get("api_key", "")))
            ed_key.setPlaceholderText("API-ключ (для облака) или пусто для локального llamacpp")
            self._autostrip(ed_key)
            ed_model = QLineEdit(str(sc.get("model", "")))
            ed_model.setPlaceholderText(hint)
            cmb.currentTextChanged.connect(
                lambda p, w=ed_model: self._sync_model_default(p, w))
            self._sync_model_default(cmb.currentText(), ed_model)
            ed_base = QLineEdit(str(sc.get("base_url", "")))
            ed_base.setPlaceholderText("Свой адрес (например http://127.0.0.1:8081 для отдельного llama-server)")
            key_row = QHBoxLayout()
            key_row.addWidget(ed_key, 1)
            key_row.addWidget(self._mk_test_btn(role, cmb, ed_key, ed_model, ed_base))
            fls2.addRow("API-ключ:", key_row)
            model_row = QHBoxLayout()
            model_row.addWidget(ed_model, 1)
            model_row.addWidget(self._mk_pick_btn(role, cmb, ed_key, ed_model, ed_base))
            fls2.addRow("Модель:", model_row)
            fls2.addRow("Свой адрес:", ed_base)
            hl = QLabel("Модель выбирать на сайте не нужно — Ной подберёт её сам: по виду ключа "
                        "опознаёт платформу (gsk_… — Groq, sk-or-… — OpenRouter, 32 знака — "
                        "bigmodel.cn), кнопкой «Подобрать» спрашивает у API список моделей, а при "
                        "ошибке сам перебирает бесплатные (glm-4.7-flash, glm-4.5-flash — бесплатны). "
                        "Ключ хранится только на вашем ПК; если специалист выключен или сбойнул — "
                        "роль подхватит основной мозг.")
            hl.setObjectName("pageSub")
            hl.setWordWrap(True)
            fls2.addRow(hl)
            iv.addWidget(gb)
            _spec_boxes.append(gb)
            self._settings_extra.append(gb)
            self._spec_widgets[role] = {"enabled": cb_on, "provider": cmb,
                                        "key": ed_key, "model": ed_model,
                                        "base_url": ed_base}

        gb_route = QGroupBox("Маршрутизация, поведение и безопасность")
        self._reg_i18n(gb_route, "settings.gb.route", "title")
        flr = QFormLayout(gb_route)
        self.cmb_route = QComboBox()
        self.cmb_route.addItems(["local_first", "cloud_first", "local_only"])
        self.cmb_route.setCurrentText(self.cfg["brains"].get("route_mode", "local_first"))
        _no_wheel(self.cmb_route)
        self._reg_form_row(flr, "Режим:", self.cmb_route, "settings.lbl.route_mode")
        _hx_cfg = self.cfg.get("helix", {}) or {}
        _hx_sw = _hx_cfg.get("switchyard", {}) or {}
        self.cmb_helix_guardrails = QComboBox()
        for _glbl, _gval in (
            ("Стандартный (блокировка инъекций в каналах и гостях)", "standard"),
            ("Строгий (строгая фильтрация jailbreak и PII)", "strict"),
            ("Выкл (только базовый Надзиратель)", "off"),
        ):
            self.cmb_helix_guardrails.addItem(_glbl, _gval)
        _gidx = self.cmb_helix_guardrails.findData(str(_hx_cfg.get("guardrails_mode", "standard")))
        self.cmb_helix_guardrails.setCurrentIndex(_gidx if _gidx >= 0 else 0)
        _no_wheel(self.cmb_helix_guardrails)
        flr.addRow("NeMo Guardrails:", self.cmb_helix_guardrails)
        self.cmb_helix_switchyard = QComboBox()
        for _slbl, _sval in (
            ("Выкл (классический роутер Ноя)", "off"),
            ("capability_router (сложное → сильная, простое → быстрая)", "capability_router"),
            ("stage_router (сначала быстрая → эскалация по уверенности)", "stage_router"),
            ("random_routing (A/B распределение 80/20)", "random_routing"),
        ):
            self.cmb_helix_switchyard.addItem(_slbl, _sval)
        _cur_sw = str(_hx_sw.get("strategy", "capability_router")) if _hx_sw.get("enabled") else "off"
        _sidx = self.cmb_helix_switchyard.findData(_cur_sw)
        self.cmb_helix_switchyard.setCurrentIndex(_sidx if _sidx >= 0 else 0)
        _no_wheel(self.cmb_helix_switchyard)
        flr.addRow("NeMo Switchyard:", self.cmb_helix_switchyard)
        self.cb_confirm_all = QCheckBox("Подтверждать ВСЕ действия (включая чтение)")
        self.cb_confirm_all.setChecked(bool(self.cfg.get("actions", {}).get("confirm_all")))
        self._reg_i18n(self.cb_confirm_all, "settings.cb.confirm_all", "text")
        flr.addRow(self.cb_confirm_all)
        self.cb_privacy = QCheckBox("Блокировать облако, если в сообщении есть номер карты")
        self.cb_privacy.setChecked(bool(self.cfg.get("privacy", {}).get("block_cloud_on_card_numbers", True)))
        self._reg_i18n(self.cb_privacy, "settings.cb.privacy", "text")
        flr.addRow(self.cb_privacy)
        self.cb_auto_adapt = QCheckBox("Автоадаптация белых списков (безопасные API из настроек)")
        try:
            _aa_def = bool((self.cfg.get("security") or {}).get("auto_adapt_whitelist", supervisor_mod.is_auto_adapt_enabled()))
        except Exception:
            _aa_def = True
        self.cb_auto_adapt.setChecked(_aa_def)
        self._reg_i18n(self.cb_auto_adapt, "settings.cb.auto_adapt", "text")
        flr.addRow(self.cb_auto_adapt)
        self.cb_allow_safe_sites = QCheckBox("Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)")
        try:
            _as_def = bool((self.cfg.get("security") or {}).get("allow_all_safe_sites", supervisor_mod.is_allow_all_safe_sites()))
        except Exception:
            _as_def = False
        self.cb_allow_safe_sites.setChecked(_as_def)
        self._reg_i18n(self.cb_allow_safe_sites, "settings.cb.allow_safe_sites", "text")
        flr.addRow(self.cb_allow_safe_sites)
        _guard_simple_row = QHBoxLayout()
        self.lbl_guard_summary = QLabel("🛡 Страж активен")
        self.lbl_guard_summary.setObjectName("pageSub")
        self.lbl_guard_summary.setWordWrap(True)
        btn_open_guard = QPushButton("Белые списки →")
        btn_open_guard.setObjectName("miniGhost")
        btn_open_guard.setCursor(Qt.PointingHandCursor)
        btn_open_guard.clicked.connect(lambda: self._switch_page(self.PAGE_SECURITY))
        self._reg_i18n(btn_open_guard, "settings.btn.open_guard", "text")
        _guard_simple_row.addWidget(self.lbl_guard_summary, 1)
        _guard_simple_row.addWidget(btn_open_guard)
        self._reg_form_row(flr, "Сетевой щит:", _guard_simple_row, "settings.lbl.net_shield")
        iv.addWidget(gb_route)

        # Саморазвитие: приоритет фонового анализа при работе ПК + ночной режим
        _mcfg = self.cfg.get("mind", {})
        gb_selfdev = QGroupBox("Саморазвитие (приоритет фона при работе ПК + ночной режим)")
        self._reg_i18n(gb_selfdev, "settings.gb.selfdev", "title")
        flsd = QFormLayout(gb_selfdev)
        self.cmb_selfdev_mode = QComboBox()
        for _sm_lbl, _sm_val in (
            ("Фон (приоритет при простое ПК), ночью дополнительно", "background_first"),
            ("Только в фоне при работе ПК (ночь отключена)", "background_only"),
            ("Только ночью (23:00–07:00)", "night_only"),
        ):
            self.cmb_selfdev_mode.addItem(_sm_lbl, _sm_val)
        _cur_sm = str(_mcfg.get("selfdev_mode", "background_first"))
        _sm_idx = self.cmb_selfdev_mode.findData(_cur_sm)
        self.cmb_selfdev_mode.setCurrentIndex(_sm_idx if _sm_idx >= 0 else 0)
        _no_wheel(self.cmb_selfdev_mode)
        flsd.addRow("Режим самоанализа:", self.cmb_selfdev_mode)
        self.ed_selfdev_idle = QLineEdit(str(_mcfg.get("idle_wait_sec", 180)))
        self.ed_selfdev_idle.setPlaceholderText("180 — секунд тишины в чате перед фоновым запуском")
        flsd.addRow("Пауза простоя, с:", self.ed_selfdev_idle)
        self.ed_selfdev_port = QLineEdit(str(self.cfg["brains"]["local"].get("selfdev_port", 8081)))
        self.ed_selfdev_port.setPlaceholderText("8081 — отдельный порт локального llama-server для selfdev")
        flsd.addRow("Порт selfdev llama.cpp:", self.ed_selfdev_port)
        sd_hint = QLabel(
            "Компьютер не обязан работать всю ночь: по умолчанию Ной запускает "
            "самоанализ в фоне во время обычной работы ПК (когда вы не пишете в чат) "
            "и, если ПК остался включён ночью, делает дополнительный прогон 23:00–07:00.")
        sd_hint.setObjectName("pageSub")
        sd_hint.setWordWrap(True)
        flsd.addRow(sd_hint)
        iv.addWidget(gb_selfdev)
        self._settings_extra.append(gb_selfdev)

        # Учёт активности требует отдельного явного согласия пользователя.
        _usage_cfg = _mcfg.get("usage_patterns") or {}
        if not isinstance(_usage_cfg, dict):
            _usage_cfg = {}
        gb_usage = QGroupBox("Учёт активности (отдельное согласие, по умолчанию выключен)")
        fl_usage = QFormLayout(gb_usage)
        self.cb_usage_enabled = QCheckBox(
            "Даю согласие на локальный учёт использования Noah и приложений"
        )
        self.cb_usage_enabled.setChecked(bool(_usage_cfg.get("enabled", False)))
        self.cb_usage_enabled.setToolTip(
            "Без этого согласия новые данные не собираются."
        )
        fl_usage.addRow(self.cb_usage_enabled)

        self.cb_usage_paused = QCheckBox(
            "Пауза: временно прекратить новый сбор, сохранив уже собранные сводки"
        )
        self.cb_usage_paused.setChecked(bool(_usage_cfg.get("paused", False)))
        fl_usage.addRow(self.cb_usage_paused)

        self.cb_usage_monitor_apps = QCheckBox(
            "Учитывать активные приложения (имя процесса и активное время)"
        )
        self.cb_usage_monitor_apps.setChecked(
            bool(_usage_cfg.get("monitor_os_apps", True))
        )
        fl_usage.addRow(self.cb_usage_monitor_apps)

        _excluded_apps = _usage_cfg.get("excluded_apps", [])
        if isinstance(_excluded_apps, str):
            _excluded_apps = _excluded_apps.split(",")
        if not isinstance(_excluded_apps, (list, tuple, set)):
            _excluded_apps = []
        self.ed_usage_excluded_apps = QLineEdit(
            ", ".join(str(app).strip() for app in _excluded_apps if str(app).strip())
        )
        self.ed_usage_excluded_apps.setPlaceholderText(
            "например: firefox.exe, chrome.exe, code"
        )
        self.ed_usage_excluded_apps.setToolTip(
            "Имена процессов через запятую; исключения влияют на новый учёт приложений, "
            "а сохранённую историю не удаляют."
        )
        fl_usage.addRow("Не учитывать приложения:", self.ed_usage_excluded_apps)

        self.sp_usage_idle = QSpinBox()
        self.sp_usage_idle.setRange(30, 3600)
        self.sp_usage_idle.setSuffix(" с")
        try:
            self.sp_usage_idle.setValue(
                max(30, min(3600, int(_usage_cfg.get("idle_after_seconds", 120))))
            )
        except (TypeError, ValueError, OverflowError):
            self.sp_usage_idle.setValue(120)
        fl_usage.addRow("Порог простоя:", self.sp_usage_idle)

        self.sp_usage_retention = QSpinBox()
        self.sp_usage_retention.setRange(7, 365)
        self.sp_usage_retention.setSuffix(" дней")
        try:
            self.sp_usage_retention.setValue(
                max(7, min(365, int(_usage_cfg.get("retention_days", 90))))
            )
        except (TypeError, ValueError, OverflowError):
            self.sp_usage_retention.setValue(90)
        fl_usage.addRow("Срок хранения:", self.sp_usage_retention)

        _usage_hint = QLabel(
            "Сохраняются только ID используемых функций Noah и, если включено, "
            "имя foreground-процесса с грубой оценкой активного времени. Не читаются "
            "заголовки окон, сайты/URL, нажатия клавиш, файлы, переписки, буфер обмена "
            "или снимки экрана. Данные хранятся отдельно для каждого профиля; анализ "
            "агрегатов выполняется только локальной моделью. Пауза оставляет историю; "
            "отключение согласия прекращает новый сбор и анализ, а сохранённая история "
            "остаётся до срока хранения или ручного удаления."
        )
        _usage_hint.setObjectName("pageSub")
        _usage_hint.setWordWrap(True)
        fl_usage.addRow(_usage_hint)

        self.lbl_usage_status = QLabel("")
        self.lbl_usage_status.setObjectName("pageSub")
        self.lbl_usage_status.setWordWrap(True)
        fl_usage.addRow(self.lbl_usage_status)

        self.btn_usage_clear = QPushButton("Удалить сохранённые данные…")
        self.btn_usage_clear.setObjectName("ghost")
        self.btn_usage_clear.setCursor(Qt.PointingHandCursor)
        self.btn_usage_clear.clicked.connect(self._usage_clear_clicked)
        fl_usage.addRow("Удаление:", self.btn_usage_clear)

        def _refresh_usage_status(*_args) -> None:
            if not self.cb_usage_enabled.isChecked():
                status = "Статус: согласие выключено — новые данные не собираются."
            elif self.cb_usage_paused.isChecked():
                status = "Статус: пауза — сохранённая история остаётся доступна локальному анализу."
            elif self.cb_usage_monitor_apps.isChecked():
                status = "Статус: сбор включён — учитываются функции Noah и активные приложения."
            else:
                status = "Статус: сбор включён — учитываются только ID функций Noah."
            self.lbl_usage_status.setText(status)

        self.cb_usage_enabled.toggled.connect(_refresh_usage_status)
        self.cb_usage_paused.toggled.connect(_refresh_usage_status)
        self.cb_usage_monitor_apps.toggled.connect(_refresh_usage_status)
        _refresh_usage_status()
        iv.addWidget(gb_usage)

        # Интеграции: Почта IMAP/SMTP (Яндекс, Mail.ru, Gmail, несколько ящиков) и VirusTotal API
        _ecfg = self.cfg.get("email", {})
        _sec_vt = (self.cfg.get("security", {}) or {}).get("virustotal", {}) or {}
        gb_integ = QGroupBox("Почта (IMAP / SMTP — Яндекс, Mail.ru, Gmail, несколько ящиков) и безопасность")
        self._reg_i18n(gb_integ, "settings.gb.integ", "title")
        flin = QFormLayout(gb_integ)
        self.cb_email_on = QCheckBox("Включить почту (стандартный IMAP/SMTP для чтения и отправки писем)")
        self.cb_email_on.setChecked(bool(_ecfg.get("enabled", True)))
        flin.addRow(self.cb_email_on)

        self._email_accounts_data: list[dict] = [
            dict(a) for a in (_ecfg.get("accounts") or []) if isinstance(a, dict)
        ]
        if not self._email_accounts_data and (_ecfg.get("address") or _ecfg.get("password")):
            self._email_accounts_data.append({
                "id": str(_ecfg.get("address") or _ecfg.get("preset") or "yandex"),
                "preset": str(_ecfg.get("preset") or "yandex"),
                "address": str(_ecfg.get("address") or ""),
                "password": str(_ecfg.get("password") or ""),
                "imap_host": str(_ecfg.get("imap_host") or "imap.yandex.ru"),
                "imap_port": int(_ecfg.get("imap_port") or 993),
                "smtp_host": str(_ecfg.get("smtp_host") or "smtp.yandex.ru"),
                "smtp_port": int(_ecfg.get("smtp_port") or 465),
                "use_ssl": bool(_ecfg.get("use_ssl", True)),
            })

        _acc_row = QHBoxLayout()
        self.cmb_email_accounts = QComboBox()
        _no_wheel(self.cmb_email_accounts)
        _btn_acc_add = QPushButton("＋ Добавить ящик")
        _btn_acc_add.setObjectName("miniGhost")
        _btn_acc_add.setCursor(Qt.PointingHandCursor)
        _btn_acc_del = QPushButton("🗑")
        _btn_acc_del.setObjectName("miniGhost")
        _btn_acc_del.setCursor(Qt.PointingHandCursor)
        _btn_acc_del.setToolTip("Удалить выбранный почтовый ящик")
        _acc_row.addWidget(self.cmb_email_accounts, 1)
        _acc_row.addWidget(_btn_acc_add)
        _acc_row.addWidget(_btn_acc_del)
        flin.addRow("Почтовые ящики:", _acc_row)

        self.cmb_email_preset = QComboBox()
        self.cmb_email_preset.addItems(["yandex", "mailru", "gmail", "custom"])
        self.cmb_email_preset.setCurrentText(str(_ecfg.get("preset", "yandex")))
        _no_wheel(self.cmb_email_preset)
        flin.addRow("Почтовый сервис:", self.cmb_email_preset)
        self.ed_email_addr = QLineEdit(str(_ecfg.get("address", "")))
        self.ed_email_addr.setPlaceholderText("user@yandex.ru / user@gmail.com")
        flin.addRow("Email (логин):", self.ed_email_addr)
        self.ed_email_pass = QLineEdit(str(_ecfg.get("password", "")))
        self.ed_email_pass.setEchoMode(QLineEdit.Password)
        self.ed_email_pass.setPlaceholderText("Пароль приложения (Яндекс ID / Google App Password)")
        flin.addRow("Пароль приложения:", self.ed_email_pass)
        self.ed_email_imap = QLineEdit(str(_ecfg.get("imap_host", "imap.yandex.ru")))
        self.ed_email_smtp = QLineEdit(str(_ecfg.get("smtp_host", "smtp.yandex.ru")))
        flin.addRow("IMAP-сервер:", self.ed_email_imap)
        flin.addRow("SMTP-сервер:", self.ed_email_smtp)

        def _refresh_mail_accounts_combo(select_idx: int = 0) -> None:
            self.cmb_email_accounts.blockSignals(True)
            self.cmb_email_accounts.clear()
            if not self._email_accounts_data:
                self.cmb_email_accounts.addItem("(основной ящик)", -1)
            else:
                for i, acc in enumerate(self._email_accounts_data):
                    addr = str(acc.get("address") or "(новый ящик)")
                    pr = str(acc.get("preset") or "custom")
                    self.cmb_email_accounts.addItem(f"[{pr}] {addr}", i)
                if 0 <= select_idx < len(self._email_accounts_data):
                    self.cmb_email_accounts.setCurrentIndex(select_idx)
            self.cmb_email_accounts.blockSignals(False)

        def _load_mail_account_fields(idx: int) -> None:
            if not (0 <= idx < len(self._email_accounts_data)):
                return
            acc = self._email_accounts_data[idx]
            self.cmb_email_preset.blockSignals(True)
            self.cmb_email_preset.setCurrentText(str(acc.get("preset") or "yandex"))
            self.cmb_email_preset.blockSignals(False)
            self.ed_email_addr.setText(str(acc.get("address") or ""))
            self.ed_email_pass.setText(str(acc.get("password") or ""))
            self.ed_email_imap.setText(str(acc.get("imap_host") or "imap.yandex.ru"))
            self.ed_email_smtp.setText(str(acc.get("smtp_host") or "smtp.yandex.ru"))

        def _on_mail_account_selected(combo_idx: int) -> None:
            data_idx = self.cmb_email_accounts.itemData(combo_idx)
            if isinstance(data_idx, int) and data_idx >= 0:
                _load_mail_account_fields(data_idx)

        def _add_mail_account() -> None:
            cur_addr = self.ed_email_addr.text().strip()
            cur_pass = self.ed_email_pass.text()
            cur_preset = self.cmb_email_preset.currentText().strip() or "yandex"
            if cur_addr or cur_pass:
                entry = {
                    "id": cur_addr or f"acc-{len(self._email_accounts_data) + 1}",
                    "preset": cur_preset,
                    "address": cur_addr,
                    "password": cur_pass,
                    "imap_host": self.ed_email_imap.text().strip() or "imap.yandex.ru",
                    "imap_port": 993,
                    "smtp_host": self.ed_email_smtp.text().strip() or "smtp.yandex.ru",
                    "smtp_port": 465,
                    "use_ssl": True,
                }
                existing = next((i for i, a in enumerate(self._email_accounts_data)
                                 if str(a.get("address") or "").lower() == cur_addr.lower() and cur_addr), None)
                if existing is not None:
                    self._email_accounts_data[existing] = entry
                else:
                    self._email_accounts_data.append(entry)
            new_idx = len(self._email_accounts_data)
            self._email_accounts_data.append({
                "id": f"gmail-{new_idx + 1}",
                "preset": "gmail",
                "address": "",
                "password": "",
                "imap_host": "imap.gmail.com",
                "imap_port": 993,
                "smtp_host": "smtp.gmail.com",
                "smtp_port": 465,
                "use_ssl": True,
            })
            _refresh_mail_accounts_combo(new_idx)
            _load_mail_account_fields(new_idx)

        def _del_mail_account() -> None:
            idx = self.cmb_email_accounts.currentData()
            if isinstance(idx, int) and 0 <= idx < len(self._email_accounts_data):
                self._email_accounts_data.pop(idx)
                _refresh_mail_accounts_combo(max(0, idx - 1))
                if self._email_accounts_data:
                    _load_mail_account_fields(max(0, idx - 1))
                else:
                    self.ed_email_addr.clear()
                    self.ed_email_pass.clear()
                self._save_settings(silent=True)

        _refresh_mail_accounts_combo(0)
        self.cmb_email_accounts.currentIndexChanged.connect(_on_mail_account_selected)
        _btn_acc_add.clicked.connect(_add_mail_account)
        _btn_acc_del.clicked.connect(_del_mail_account)

        def _apply_mail_preset(pr: str) -> None:
            if pr == "yandex":
                self.ed_email_imap.setText("imap.yandex.ru")
                self.ed_email_smtp.setText("smtp.yandex.ru")
                self.ed_email_addr.setPlaceholderText("user@yandex.ru")
            elif pr == "mailru":
                self.ed_email_imap.setText("imap.mail.ru")
                self.ed_email_smtp.setText("smtp.mail.ru")
                self.ed_email_addr.setPlaceholderText("user@mail.ru")
            elif pr == "gmail":
                self.ed_email_imap.setText("imap.gmail.com")
                self.ed_email_smtp.setText("smtp.gmail.com")
                self.ed_email_addr.setPlaceholderText("user@gmail.com")

        self.cmb_email_preset.currentTextChanged.connect(_apply_mail_preset)
        self.ed_vt_key = QLineEdit(str(_sec_vt.get("api_key", "")))
        self.ed_vt_key.setEchoMode(QLineEdit.Password)
        self.ed_vt_key.setPlaceholderText("Необязательный API-ключ VirusTotal (только для проверки SHA-256 хэшей)")
        self._autostrip(self.ed_vt_key)
        flin.addRow("VirusTotal API-ключ:", self.ed_vt_key)
        integ_hint = QLabel(
            "Пароль приложения хранится только локально в config.json. Отправка писем "
            "всегда требует подтверждения и проходит DLP-проверку на секреты/карты. "
            "Ключи Telegram, Discord, Gmail и VirusTotal полностью сохраняются.")
        integ_hint.setObjectName("pageSub")
        integ_hint.setWordWrap(True)
        flin.addRow(integ_hint)
        iv.addWidget(gb_integ)
        self._settings_extra.append(gb_integ)

        ss = self.cfg.get("screensense", {})
        gb_ss = QGroupBox("Зрение — Ной видит ваш экран (всё локально, никуда не уходит)")
        self._reg_i18n(gb_ss, "settings.gb.ss", "title")
        fls = QFormLayout(gb_ss)
        self.cb_ss_on = QCheckBox("Следить за экраном (лёгкие карликовые снимки, без нагрузки)")
        self.cb_ss_on.setChecked(bool(ss.get("enabled", True)))
        self._reg_i18n(self.cb_ss_on, "settings.cb.ss_on", "text")
        fls.addRow(self.cb_ss_on)
        self.ed_ss_interval = QLineEdit(str(ss.get("watch_interval_sec", 20)))
        self.ed_ss_interval.setPlaceholderText("секунд между «взглядами» (не меньше 5)")
        self._reg_form_row(fls, "Период взгляда, с:", self.ed_ss_interval, "settings.lbl.ss_interval")
        self.cb_vision_on = QCheckBox("Понимать экран локальной моделью зрения (GGUF VLM / Ollama)")
        self.cb_vision_on.setChecked(bool(ss.get("vision_enabled", True)))
        self._reg_i18n(self.cb_vision_on, "settings.cb.vision_on", "text")
        fls.addRow(self.cb_vision_on)
        self.cb_vision_model = QComboBox()
        self.cb_vision_model.setEditable(True)
        self.cb_vision_model.addItems([
            "auto",
            "qwen25-vl-3b-vision",
            "smolvlm-500m-vision",
            "moondream",
            "llava:7b",
            "minicpm-v",
            "llava:13b",
        ])
        self.cb_vision_model.setCurrentText(str(ss.get("vision_model", "auto")))
        _no_wheel(self.cb_vision_model)
        self._reg_form_row(fls, "Модель зрения:", self.cb_vision_model, "settings.lbl.vision_model")
        hint = QLabel("По умолчанию «auto»: Ной сам подбирает под ваше железо локальную VLM-модель "
                      "(SmolVLM 500M или Qwen2.5-VL 3B) через встроенный llama-server — без Ollama. "
                      "Пока модель не скачана, автоматически работает локальный OCR.")
        hint.setObjectName("pageSub")
        hint.setWordWrap(True)
        fls.addRow(hint)
        iv.addWidget(gb_ss)
        self._settings_extra.append(gb_ss)

        # v0.30.5 «Голос и уши — полный набор»: движок речи, будилка,
        # уши и громкость — всё в одном месте, без перезапуска.
        vcfg = self.cfg.get("voice", {})
        gb_voice = QGroupBox("Голос и уши (рот + будилка + распознавание)")
        self._reg_i18n(gb_voice, "settings.gb.voice", "title")
        flv = QFormLayout(gb_voice)
        # Движок речи (v0.36.4): ОДИН — Blue TTS v3, студийное качество.
        # Kokoro удалён из проекта полностью (требование хозяина), поэтому
        # выбора движка больше нет: вместо выпадающего списка — честная
        # надпись, что именно говорит, и кнопка «Послушать» ниже.
        self.cmb_tts_engine = None            # совместимость: старый код панели
        self.lbl_tts_engine = QLabel(
            "Blue TTS v3 — студийное качество (99M, 44.1 кГц, MOS 4.43/5).\n"
            "Работает локально на выбранном устройстве (GPU CUDA/DirectML или процессор int8).\n"
            "Это единственный движок речи — Kokoro удалён из проекта.")
        self.lbl_tts_engine.setWordWrap(True)
        self.lbl_tts_engine.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._reg_form_row(flv, "Движок речи:", self.lbl_tts_engine, "settings.lbl.tts_engine")
        # Устройства ушей (STT) и речи (TTS)
        self.cmb_stt_device = QComboBox()
        _no_wheel(self.cmb_stt_device)
        for _lbl_sd, _val_sd in (
            ("Авто (GPU если есть, иначе CPU)", "auto"),
            ("Процессор (CPU)", "cpu"),
            ("Видеокарта NVIDIA (CUDA)", "cuda"),
            ("Видеокарта Windows (DirectML)", "dml"),
        ):
            self.cmb_stt_device.addItem(_lbl_sd, _val_sd)
        _cur_sd = str(vcfg.get("stt_device", "auto") or "auto").strip().lower()
        _sd_idx = self.cmb_stt_device.findData(_cur_sd)
        self.cmb_stt_device.setCurrentIndex(_sd_idx if _sd_idx >= 0 else 0)
        self.cmb_stt_device.setToolTip(
            "Где считать распознавание речи:\n"
            "• auto — GPU (CUDA для Whisper/GigaAM, DirectML для GigaAM) или CPU;\n"
            "• cpu — всегда на процессоре (экономит видеопамять для LLM);\n"
            "• cuda / dml — принудительно на видеокарте с откатом на CPU при ошибке.")
        self._reg_form_row(flv, "Устройство ушей (STT):", self.cmb_stt_device, "settings.lbl.stt_dev")

        self.cmb_tts_device = QComboBox()
        _no_wheel(self.cmb_tts_device)
        for _lbl_td, _val_td in (
            ("Авто (GPU CUDA/DirectML, иначе CPU int8)", "auto"),
            ("Процессор (CPU int8, экономит VRAM)", "cpu"),
            ("Видеокарта NVIDIA (CUDA, fp32)", "cuda"),
            ("Видеокарта Windows (DirectML, fp32)", "dml"),
        ):
            self.cmb_tts_device.addItem(_lbl_td, _val_td)
        _cur_td = str(vcfg.get("tts_device", "auto") or "auto").strip().lower()
        _td_idx = self.cmb_tts_device.findData(_cur_td)
        self.cmb_tts_device.setCurrentIndex(_td_idx if _td_idx >= 0 else 0)
        self.cmb_tts_device.setToolTip(
            "Где синтезировать голос Blue TTS v3:\n"
            "• auto — CUDA / DirectML если доступны, иначе быстрый CPU int8;\n"
            "• cpu — процессор int8 (не занимает видеопамять мозга);\n"
            "• cuda / dml — видеокарта (максимальная скорость синтеза, fp32).")
        self._reg_form_row(flv, "Устройство речи (TTS):", self.cmb_tts_device, "settings.lbl.tts_dev")
        # Будилка
        self.cb_wake = QCheckBox("Будилка «Ной» — постоянное слушание микрофона")
        self.cb_wake.setChecked(bool(vcfg.get("wake_enabled", True)))
        self.cb_wake.setToolTip(
            "Ной постоянно слушает микрофон и реагирует на имя «Ной».\n"
            "Сказали «Ной» — уши открываются, дальше говорите команду.\n"
            "Все локально, звук не уходит с компьютера.")
        self._reg_i18n(self.cb_wake, "settings.cb.wake", "text")
        flv.addRow(self.cb_wake)
        self.ed_wake_word = QLineEdit(str(vcfg.get("wake_word", "ной") or "ной"))
        self.ed_wake_word.setPlaceholderText("Ной")
        self.ed_wake_word.setToolTip(
            "Имя-будильник. Можно любое слово: «Ной», «Алиса», «Компьютер».")
        self._reg_form_row(flv, "Имя-будильник:", self.ed_wake_word, "settings.lbl.wake_word")
        self.ed_silence = QLineEdit(str(vcfg.get("silence_finish_s", 2.0)))
        self.ed_silence.setToolTip(
            "Пауза, которая завершает команду (как у Алисы — 1.5–2 с).\n"
            "Чем меньше — быстрее ответ, но длинные фразы могут рубиться.")
        self._reg_form_row(flv, "Пауза конца команды, с:", self.ed_silence, "settings.lbl.silence")
        self.ed_followup = QLineEdit(str(vcfg.get("followup_s", 8.0)))
        self.ed_followup.setToolTip(
            "Сколько секунд после ответа Ноя можно спросить БЕЗ имени\n"
            "(как у Алисы: спросил — ответила — сразу уточняешь).")
        self._reg_form_row(flv, "Без имени после ответа, с:", self.ed_followup, "settings.lbl.followup")
        # Уши (STT)
        self.cmb_stt_model = QComboBox()
        self.cmb_stt_model.setEditable(True)
        _no_wheel(self.cmb_stt_model)
        self.cmb_stt_model.addItems(["auto", "tiny", "base", "small", "medium", "large-v3"])
        _sm = str(vcfg.get("stt_model", "auto") or "auto").strip().lower()
        if _sm not in ("auto", "tiny", "base", "small", "medium", "large-v3"):
            _sm = "auto"
        self.cmb_stt_model.setCurrentText(_sm)
        self.cmb_stt_model.setToolTip(
            "Модель ушей (faster-whisper). «auto» — выбирает сам:\n"
            "small (≥8 ГБ ОЗУ) или base. tiny/base — быстрее, но менее точно.\n"
            "GigaAM-v3 (Сбер) используется автоматически, если файлы на диске.")
        self._reg_form_row(flv, "Модель ушей:", self.cmb_stt_model, "settings.lbl.stt_model")
        self.cb_stt_gigaam = QCheckBox("Быстрые уши GigaAM-v3 (Сбер, ONNX — 16–30× быстрее whisper)")
        self.cb_stt_gigaam.setChecked(bool(vcfg.get("stt_gigaam", True)))
        self.cb_stt_gigaam.setToolTip(
            "GigaAM-v3 распознаёт за 0.1–0.2 с (whisper — 2–3 с).\n"
            "Файлы модели качаются отдельно; если их нет — Ной работает на whisper.")
        self._reg_i18n(self.cb_stt_gigaam, "settings.cb.gigaam", "text")
        flv.addRow(self.cb_stt_gigaam)
        # Громкость
        self.ed_app_vol = QLineEdit(str(vcfg.get("app_volume", 1.0)))
        self.ed_app_vol.setToolTip(
            "Громкость приложения в микшере Windows (0.0–1.0).\n"
            "Если Ной тих в системе — поднимите до 1.0.")
        self._reg_form_row(flv, "Громкость приложения:", self.ed_app_vol, "settings.lbl.app_vol")
        self.ed_voice_vol = QLineEdit(str(vcfg.get("volume", 1.0)))
        self.ed_voice_vol.setToolTip(
            "Громкость голоса Ноя (0.0–1.0). 1.0 — максимальная.")
        self._reg_form_row(flv, "Громкость голоса:", self.ed_voice_vol, "settings.lbl.voice_vol")
        # v0.30.6: скорость речи — человечный голос должен говорить
        # в естественном темпе, а не ровно и монотонно
        self.ed_voice_speed = QLineEdit(str(vcfg.get("voice_speed", 0.94)))
        self.ed_voice_speed.setToolTip(
            "Скорость речи Ноя (0.7–1.4).\n"
            "0.94 — спокойный естественный темп. 0.8 — медленнее;\n"
            "1.1–1.3 — быстрее, бодрее. Blue TTS v3 делает паузы на\n"
            "предложениях и запятых; эта настройка тонко регулирует темп.")
        self._reg_form_row(flv, "Скорость речи:", self.ed_voice_speed, "settings.lbl.voice_speed")
        # Stage 1.7: опциональный внешний OpenAI-совместимый сервер Speaches (мультиязычный TTS/STT)
        _sp = vcfg.get("speaches") if isinstance(vcfg.get("speaches"), dict) else {}
        self.cb_speaches_on = QCheckBox("Speaches OpenAI TTS/STT сервер (мультиязычные голоса)")
        self.cb_speaches_on.setChecked(bool(_sp.get("enabled", False)))
        self.cb_speaches_on.setToolTip(
            "Если запущен локальный сервер Speaches (http://127.0.0.1:8000), "
            "мультиязычная речь идёт через /v1/audio/speech с автооткатом на Blue TTS v3.")
        self._reg_i18n(self.cb_speaches_on, "settings.cb.speaches_on", "text")
        flv.addRow(self.cb_speaches_on)
        self.ed_speaches_url = QLineEdit(str(_sp.get("base_url") or "http://127.0.0.1:8000"))
        self.ed_speaches_url.setPlaceholderText("http://127.0.0.1:8000")
        flv.addRow("Speaches URL:", self.ed_speaches_url)
        _sp_row = QHBoxLayout()
        self.ed_speaches_model = QLineEdit(str(_sp.get("tts_model") or "speaches-ai/Kokoro-82M-v1.0-ONNX"))
        self.ed_speaches_model.setPlaceholderText("speaches-ai/Kokoro-82M-v1.0-ONNX")
        self.ed_speaches_voice = QLineEdit(str(_sp.get("tts_voice") or "af_heart"))
        self.ed_speaches_voice.setPlaceholderText("af_heart")
        _sp_row.addWidget(self.ed_speaches_model, 2)
        _sp_row.addWidget(self.ed_speaches_voice, 1)
        flv.addRow("Speaches модель / голос:", _sp_row)
        _vdiag_row = FlowLayout(margin=0, spacing=8)
        self.btn_qwen3_check = QPushButton("🎙 Qwen3-TTS: проверка / клон")
        self.btn_qwen3_check.setObjectName("ghost")
        self.btn_qwen3_check.setCursor(Qt.PointingHandCursor)
        self.btn_qwen3_check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_qwen3_check.setToolTip(
            "Проверить готовность Qwen3-TTS 0.6B / qwentts.cpp и профили клонирования голоса."
        )
        self.btn_qwen3_check.clicked.connect(
            lambda: self.bus.send({"type": "voice.qwen3_status"})
        )
        self.btn_qwen3_install = QPushButton("⬇ Qwen3-TTS")
        self.btn_qwen3_install.setObjectName("ghost")
        self.btn_qwen3_install.setCursor(Qt.PointingHandCursor)
        self.btn_qwen3_install.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_qwen3_install.setToolTip("Установить опциональный Python-бэкенд qwen-tts для клонирования и VoiceDesign.")
        self.btn_qwen3_install.clicked.connect(
            lambda: self.bus.send({"type": "voice.qwen3_install"})
        )
        self.btn_voice_latency = QPushButton("⏱ Замер задержки речи")
        self.btn_voice_latency.setObjectName("ghost")
        self.btn_voice_latency.setCursor(Qt.PointingHandCursor)
        self.btn_voice_latency.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_voice_latency.setToolTip(
            "Показать задержки голосового цикла (STT -> LLM TTFT -> первый звук TTS)."
        )
        self.btn_voice_latency.clicked.connect(
            lambda: self.bus.send({"type": "voice.latency_report"})
        )
        _vdiag_row.addWidget(self.btn_qwen3_check)
        _vdiag_row.addWidget(self.btn_qwen3_install)
        _vdiag_row.addWidget(self.btn_voice_latency)
        flv.addRow("Студия и задержки:", _vdiag_row)
        iv.addWidget(gb_voice)

        gb_ui = QGroupBox("Облик и поведение")
        self._reg_i18n(gb_ui, "settings.gb.ui", "title")
        flu = QFormLayout(gb_ui)
        # Stage 1.7: язык интерфейса и речи (привязан к активному профилю)
        self.cmb_ui_lang = QComboBox()
        _no_wheel(self.cmb_ui_lang)
        for _lcode, _linfo in i18nmod.SUPPORTED_LANGUAGES.items():
            self.cmb_ui_lang.addItem(f"{_linfo['native']} ({_lcode})", _lcode)
        _cur_lang = i18nmod.get_language(self.cfg)
        _lidx = self.cmb_ui_lang.findData(_cur_lang)
        self.cmb_ui_lang.setCurrentIndex(_lidx if _lidx >= 0 else 0)
        self.cmb_ui_lang.setToolTip(
            "Язык интерфейса, ответов модели, распознавания и синтеза речи.\n"
            "Привязывается к текущему профилю пользователя.")
        self.cmb_ui_lang.currentIndexChanged.connect(
            lambda _i=0: self._on_ui_lang_combo_changed()
        )
        self._reg_form_row(flu, "Язык / Language:", self.cmb_ui_lang, "settings.lbl.ui_lang")
        # v0.9.0: масштаб интерфейса — подгонять экран под себя
        self.cmb_scale = QComboBox()
        self.cmb_scale.addItems(["90 %", "100 %", "110 %", "125 %"])
        _scale_now = int(self.cfg.get("ui", {}).get("scale", 100))
        self.cmb_scale.setCurrentIndex({90: 0, 100: 1, 110: 2, 125: 3}.get(_scale_now, 1))
        _no_wheel(self.cmb_scale)
        self.cmb_scale.setToolTip("Масштаб интерфейса: крупнее текст и кнопки — для "
                                  "удобства, мельче — чтобы всё влезало. Применяется сразу.")
        self._reg_form_row(flu, "Масштаб интерфейса:", self.cmb_scale, "settings.lbl.scale")
        self.cb_avatar = QCheckBox("Показывать эмблему-аватар поверх всех окон")
        self.cb_avatar.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
        self.cb_avatar.toggled.connect(self._show_avatar)
        self._reg_i18n(self.cb_avatar, "settings.cb.avatar", "text")
        flu.addRow(self.cb_avatar)
        self.cb_avatar_pin = QCheckBox("Эмблема запоминает своё место на экране")
        self.cb_avatar_pin.setChecked(bool(self.cfg.get("ui", {}).get("avatar_pin_pos", True)))
        self._reg_i18n(self.cb_avatar_pin, "settings.cb.avatar_pin", "text")
        flu.addRow(self.cb_avatar_pin)
        # v0.36.4 «Библиотека аватаров»: не один самурай, а ВЫБОР из
        # каталога Grab3D (CC0 1.0) — с ним хоть самурай, хоть андроид,
        # хоть рыцарь, эльф, пират, робот… Список строится по
        # noah/ui/avatar_lib.py; выбор помнится в ui.avatar_style и в
        # манифесте библиотеки (data/avatars/manifest.json).
        self.cmb_avatar_style = QComboBox()
        _no_wheel(self.cmb_avatar_style)
        self.cmb_avatar_style.setMaxVisibleItems(18)
        for _m in alib.list_models():
            _mark = "" if _m.get("ready") else " — не установлен"
            self.cmb_avatar_style.addItem(f"{_m['name']}{_mark}", _m["style"])
        _style = str(self.cfg.get("ui", {}).get("avatar_style", "android"))
        _idx = self.cmb_avatar_style.findData(_style)
        if _idx >= 0:
            self.cmb_avatar_style.setCurrentIndex(_idx)
        self.cmb_avatar_style.currentIndexChanged.connect(self._avatar_style_changed)
        self._reg_form_row(flu, "Аватар (библиотека):", self.cmb_avatar_style, "settings.lbl.avatar_lib")
        self.cmb_avatar_style.setToolTip(
            "Библиотека Grab3D — 3D-модели персонажей под CC0 1.0 "
            "(общественное достояние, без регистрации и без указания автора). "
            "Выбрали модель — нажмите «Установить выбранный аватар»: Ной "
            "скачает портрет (мгновенно) и модель GLB (12–29 МБ) для спрайтов.")
        self.lbl_avatar_lib = QLabel("")
        self.lbl_avatar_lib.setWordWrap(True)
        flu.addRow(self.lbl_avatar_lib)
        _avatar_row = FlowLayout(margin=0, spacing=8)
        self.btn_avatar_install = QPushButton("Установить выбранный аватар")
        self.btn_avatar_install.setObjectName("ghost")
        self.btn_avatar_install.setCursor(Qt.PointingHandCursor)
        self.btn_avatar_install.clicked.connect(lambda _=False: self._avatar_install())
        self._reg_i18n(self.btn_avatar_install, "settings.btn.avatar_install", "text")
        _avatar_row.addWidget(self.btn_avatar_install)
        self.btn_avatar_import_vrm = QPushButton("Импорт .vrm / .glb…")
        self.btn_avatar_import_vrm.setObjectName("ghost")
        self.btn_avatar_import_vrm.setCursor(Qt.PointingHandCursor)
        self.btn_avatar_import_vrm.setToolTip(
            "Импортировать свою 3D-модель (.vrm, .glb, .gltf, .obj, .fbx) для живого 3D-аватара."
        )
        self.btn_avatar_import_vrm.clicked.connect(self._avatar_import_vrm)
        self._reg_i18n(self.btn_avatar_import_vrm, "settings.btn.avatar_import", "text")
        _avatar_row.addWidget(self.btn_avatar_import_vrm)
        self._reg_form_row(flu, "Библиотека:", _avatar_row, "settings.lbl.library")
        self.cmb_avatar_renderer = QComboBox()
        self.cmb_avatar_renderer.setMinimumWidth(0)
        self.cmb_avatar_renderer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        _no_wheel(self.cmb_avatar_renderer)
        for _rlbl, _rval in (
            ("Авто (3D WebEngine + QPainter откат)", "auto"),
            ("Живой 3D (WebEngine + Three.js / VRM)", "web3d"),
            ("Лёгкий 2D (QPainter)", "qpainter"),
        ):
            self.cmb_avatar_renderer.addItem(_rlbl, _rval)
        _cur_rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto").strip().lower()
        _ridx = self.cmb_avatar_renderer.findData(_cur_rend)
        self.cmb_avatar_renderer.setCurrentIndex(_ridx if _ridx >= 0 else 0)
        self.cmb_avatar_renderer.currentIndexChanged.connect(self._avatar_renderer_changed)
        self._reg_form_row(flu, "Рендер аватара:", self.cmb_avatar_renderer, "settings.lbl.avatar_renderer")
        _btn_open_studio = QPushButton("🎭 Открыть Студию персонажа и галерею (40+ моделей)…")
        _btn_open_studio.setObjectName("ghost")
        _btn_open_studio.setCursor(Qt.PointingHandCursor)
        _btn_open_studio.clicked.connect(lambda: self._switch_page(self.PAGE_AVATAR))
        self._reg_i18n(_btn_open_studio, "settings.btn.open_studio", "text")
        flu.addRow("", _btn_open_studio)
        # совместимость со старым кодом/тестами: кнопка «Самурай» — это
        # установка выбранной модели (раньше проект знал только самурая)
        self.btn_samurai = self.btn_avatar_install
        try:
            self._update_avatar_lib_label()
        except Exception:
            pass
        # Карточка личности / персонажа
        _pers_row = QHBoxLayout()
        self.cmb_persona = QComboBox()
        _no_wheel(self.cmb_persona)
        self.cmb_persona.setToolTip(
            "Карточка личности (JSON/PNG chara_card): меняет характер, "
            "тон и манеру диалога Ноя, не отменяя правил безопасности и действий.")
        self.cmb_persona.currentIndexChanged.connect(self._persona_changed)
        _pers_row.addWidget(self.cmb_persona, 1)
        self.btn_persona_import = QPushButton("Импорт…")
        self.btn_persona_import.setObjectName("ghost")
        self.btn_persona_import.setCursor(Qt.PointingHandCursor)
        self.btn_persona_import.setToolTip("Импортировать карточку персонажа (.json или .png)")
        self.btn_persona_import.clicked.connect(self._persona_import)
        self._reg_i18n(self.btn_persona_import, "settings.btn.persona_import", "text")
        _pers_row.addWidget(self.btn_persona_import)
        self.btn_persona_off = QPushButton("Сбросить")
        self.btn_persona_off.setObjectName("ghost")
        self.btn_persona_off.setCursor(Qt.PointingHandCursor)
        self.btn_persona_off.clicked.connect(self._persona_off)
        self._reg_i18n(self.btn_persona_off, "settings.btn.persona_reset", "text")
        _pers_row.addWidget(self.btn_persona_off)
        self._reg_form_row(flu, "Личность (персонаж):", _pers_row, "settings.lbl.persona")
        try:
            self._refresh_persona_combo()
        except Exception:
            pass
        # v0.9.1: свет рядом с курсором (наш вариант огонька, как у Киры)
        self.cb_glow = QCheckBox("Мягкое свечение рядом с курсором (наш фирменный «огонёк»)")
        self.cb_glow.setChecked(bool(self.cfg.get("ui", {}).get("cursor_glow", True)))
        self.cb_glow.setToolTip("Светлое пятно в фиолете Ной мягко едет за курсором.")
        self._reg_i18n(self.cb_glow, "settings.cb.glow", "text")
        flu.addRow(self.cb_glow)
        # v0.9.2: облачко уведомления у аватара (висит до закрытия)
        self.cb_bubble = QCheckBox("Уведомления облачком у аватара — висят, пока сам не закроешь (✕)")
        self.cb_bubble.setChecked(bool(self.cfg.get("ui", {}).get("notify_bubble", True)))
        self.cb_bubble.setToolTip("Облачко появляется у аватара даже когда панель свёрнута в трей. "
                                  "Закрыть можно крестиком или голосом — «закрой напоминание» "
                                  "(кнопка «Говорить» уже работает).")
        self._reg_i18n(self.cb_bubble, "settings.cb.bubble", "text")
        flu.addRow(self.cb_bubble)
        # v0.36.4 «Говорящий Ной»: всё локально (Blue TTS v3 + GigaAM/whisper)
        self.cb_voice_rem = QCheckBox("Озвучивать напоминания голосом (локальный синтез речи, без интернета)")
        self.cb_voice_rem.setChecked(bool(self.cfg.get("ui", {}).get("voice_reminders", True)))
        self.cb_voice_rem.setToolTip("Сработавшее напоминание Ной произнесёт вслух локальным "
                                     "голосом Blue TTS v3 — работает даже когда панель свёрнута в трей.")
        self._reg_i18n(self.cb_voice_rem, "settings.cb.voice_rem", "text")
        flu.addRow(self.cb_voice_rem)
        self.cb_voice_in = QCheckBox("Голосовой ввод — кнопка «Говорить» (локальное распознавание речи)")
        self.cb_voice_in.setChecked(bool(self.cfg.get("ui", {}).get("voice_input", False)))
        self.cb_voice_in.setToolTip("Нажали «Говорить» — говорите фразу, она уйдёт в диалог. "
                                    "Распознавание локальное (GigaAM-v3 / faster-whisper). "
                                    "«Закрой это напоминание» закрывает облачко без клавиатуры.")
        self._reg_i18n(self.cb_voice_in, "settings.cb.voice_in", "text")
        flu.addRow(self.cb_voice_in)
        # v0.36.4 «Студийный голос»: рот — Blue TTS v3 (15 голосов,
        # процессор), уши — GigaAM-v3 (быстрые) + whisper (запасной).
        # Установка не нужна: модели докачиваются сами (один раз).
        _vrow = QHBoxLayout()
        self.cmb_voice = QComboBox()
        _no_wheel(self.cmb_voice)
        self.cmb_voice.setToolTip("Голос Ной — Blue TTS v3 (ONNX Runtime,\n"
                                  "локально, 44.1 кГц, 15 голосов).\n"
                                  "Смена — с следующей фразы.")
        self.btn_voice_test = QPushButton("Послушать")
        self.btn_voice_test.setToolTip("Произнести тестовую фразу выбранным голосом")
        self.btn_voice_test.clicked.connect(self._voice_test)
        self._reg_i18n(self.btn_voice_test, "settings.btn.voice_listen", "text")
        # Полная проверка голосового тракта «уши → модель → речь» в отдельном окне
        # с живым уровнем микрофона (как Noah_VoiceDiag.bat, но прямо из панели).
        self.btn_voice_diag = QPushButton("Диагностика")
        self.btn_voice_diag.setToolTip("Открыть окно диагностики голоса: "
                                       "микрофон, уши, рот, отчёт в файл")
        self.btn_voice_diag.clicked.connect(self._voice_diag)
        self._reg_i18n(self.btn_voice_diag, "settings.btn.voice_diag", "text")
        _vrow.addWidget(self.cmb_voice, 1)
        _vrow.addWidget(self.btn_voice_test, 0)
        _vrow.addWidget(self.btn_voice_diag, 0)
        self._reg_form_row(flu, "Голос:", _vrow, "settings.lbl.voice")
        self.lbl_voice_status = QLabel()
        self.lbl_voice_status.setObjectName("pageSub")
        self.lbl_voice_status.setWordWrap(True)
        flu.addRow(self.lbl_voice_status)
        self._fill_voice_combo()
        self._update_voice_status()
        # v0.9.8 «Голос хозяина»: выбор устройства вывода и микрофона из тех,
        # что подключены к системе (а не только дефолт Windows), и кнопка
        # «Тест звука», которая играет ЗАШИТЫЕ в архив сэмплы — гарантия,
        # что владелец хоть что-то услышит независимо от голосового движка.
        self.cmb_audio_out = QComboBox()
        self._audio_out_ids: list = []
        self._fill_audio_devices()
        self.cmb_audio_out.setToolTip("Куда Ной говорит. «По умолчанию (Windows)» —\n"
                                      "то устройство, что стоит в Windows «По умолчанию».\n"
                                      "Если у вас несколько динамиков/наушников/HDMI —\n"
                                      "выберите тот, на котором точно есть звук.")
        _no_wheel(self.cmb_audio_out)
        _abtn = QPushButton("Тест звука")
        _abtn.setToolTip("Проиграть ЭТАЛОННЫЙ звук (тон 440 Гц) на выбранном\n"
                         "устройстве. Если не слышно — проблема НЕ в Ной,\n"
                         "а в Windows/громкости/устройстве. Сэмплы зашиты\n"
                         "в архив — голосовой движок для теста не нужен.")
        _abtn.clicked.connect(self._audio_test)
        self._reg_i18n(_abtn, "settings.btn.audio_test", "text")
        _arow = QHBoxLayout()
        _arow.addWidget(self.cmb_audio_out, 1)
        _arow.addWidget(_abtn, 0)
        self._reg_form_row(flu, "Устройство вывода:", _arow, "settings.lbl.audio_out")
        self.cmb_audio_in = QComboBox()
        self._audio_in_ids: list = []
        self._fill_audio_in_devices()
        self.cmb_audio_in.setToolTip("Откуда Ной слушает (микрофон). «По умолчанию\n"
                                     "(Windows)» — тот, что стоит в системе.")
        _no_wheel(self.cmb_audio_in)
        self._reg_form_row(flu, "Микрофон:", self.cmb_audio_in, "settings.lbl.audio_in")
        # Создаём видимую карточку «Островок, Обучение и Мобильный пульт»
        gb_island_teach = QGroupBox("Плавающий Островок, Обучение (Teach Me) и Мобильный пульт")
        self._reg_i18n(gb_island_teach, "settings.gb.island", "title")
        fit = QFormLayout(gb_island_teach)
        self.cb_island = QCheckBox("Показывать плавающий Островок Ноя сверху экрана")
        self.cb_island.setChecked(bool(self.cfg.get("ui", {}).get("island_enabled", True)))
        self.cb_island.setToolTip("Компактная капсула поверх окон: вкладки Обзор/Полка/Таймеры/ПК/Буфер, микшер, пипетка и PairDrop.")
        self._reg_i18n(self.cb_island, "settings.cb.island", "text")
        fit.addRow(self.cb_island)

        self.cb_island_minimal = QCheckBox("Минималистичный режим Островка (узкая капсула в покое)")
        self.cb_island_minimal.setChecked(bool(self.cfg.get("ui", {}).get("island_minimal", False)))
        self._reg_i18n(self.cb_island_minimal, "settings.cb.island_min", "text")
        fit.addRow(self.cb_island_minimal)

        self.cb_island_pet = QCheckBox("Питомец «Микро-Ной» в Островке (реагирует на работу и подтверждения)")
        self.cb_island_pet.setChecked(bool(self.cfg.get("ui", {}).get("island_pet", True)))
        self._reg_i18n(self.cb_island_pet, "settings.cb.island_pet", "text")
        fit.addRow(self.cb_island_pet)

        self.cb_island_fs_hide = QCheckBox("Автоскрывать Островок в полноэкранных играх и видео")
        self.cb_island_fs_hide.setChecked(bool(self.cfg.get("ui", {}).get("island_auto_hide_fs", True)))
        self._reg_i18n(self.cb_island_fs_hide, "settings.cb.island_fs_hide", "text")
        fit.addRow(self.cb_island_fs_hide)

        self.cmb_island_screen = QComboBox()
        _no_wheel(self.cmb_island_screen)
        self.cmb_island_screen.addItem("Основной экран", "primary")
        self.cmb_island_screen.addItem("Экран под курсором (мульти-монитор)", "cursor")
        _ism = str(self.cfg.get("ui", {}).get("island_screen_mode") or "primary")
        _idx_sm = self.cmb_island_screen.findData(_ism)
        self.cmb_island_screen.setCurrentIndex(_idx_sm if _idx_sm >= 0 else 0)
        self._reg_form_row(fit, "Экран Островка:", self.cmb_island_screen, "settings.lbl.island_screen")

        _isl_btns = FlowLayout(margin=0, spacing=8)
        btn_isl_raise = QPushButton("✦ Показать / поднять Островок сейчас")
        btn_isl_raise.setObjectName("ghost")
        btn_isl_raise.setCursor(Qt.PointingHandCursor)
        btn_isl_raise.clicked.connect(lambda: (self.cb_island.setChecked(True), self._show_island(True)))
        self._reg_i18n(btn_isl_raise, "settings.btn.island_raise", "text")
        _isl_btns.addWidget(btn_isl_raise)

        self.cmb_teach_recipe = QComboBox()
        self.cmb_teach_recipe.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        _no_wheel(self.cmb_teach_recipe)
        for _tid, _tlbl in (
            ("first_run", "Знакомство с Ноем за 5 шагов"),
            ("island_pro", "Островок Ноя Pro (колесо, PairDrop, Pomodoro)"),
            ("pairdrop_mobile", "Пульт на телефоне и PairDrop"),
            ("workflow_builder", "Конструктор сценариев и Канбан"),
        ):
            self.cmb_teach_recipe.addItem(_tlbl, _tid)
        _isl_btns.addWidget(self.cmb_teach_recipe)

        btn_teach_go = QPushButton("✨ Запустить обучение (прожектор)")
        btn_teach_go.setObjectName("primary")
        btn_teach_go.setCursor(Qt.PointingHandCursor)
        btn_teach_go.clicked.connect(
            lambda: self.bus.send({
                "type": "teach.action",
                "action": "start",
                "recipe": str(self.cmb_teach_recipe.currentData() or "first_run"),
                "lang": getattr(self, "_ui_lang", "ru"),
            })
        )
        self._reg_i18n(btn_teach_go, "settings.btn.teach_start", "text")
        _isl_btns.addWidget(btn_teach_go)

        btn_mob_open = QPushButton("📱 Открыть мобильный пульт (LAN / QR)")
        btn_mob_open.setObjectName("ghost")
        btn_mob_open.setCursor(Qt.PointingHandCursor)
        btn_mob_open.clicked.connect(self._open_mobile_remote_clicked)
        self._reg_i18n(btn_mob_open, "settings.btn.mobile_open", "text")
        _isl_btns.addWidget(btn_mob_open)
        self._reg_form_row(fit, "Быстрые действия:", _isl_btns, "settings.lbl.island_actions")

        self.lbl_mobile_lan = QLabel("")
        self.lbl_mobile_lan.setObjectName("pageSub")
        self.lbl_mobile_lan.setWordWrap(True)
        try:
            from noah.remote import DEFAULT_PORT, lan_ip_candidates
            _rp = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
            _lip = lan_ip_candidates()[0]
            self.lbl_mobile_lan.setText(f"Локальный адрес пульта для телефона в одной Wi-Fi сети: http://{_lip}:{_rp}/")
        except Exception:
            pass
        fit.addRow(self.lbl_mobile_lan)
        iv_isl.addWidget(gb_island_teach)

        self.cb_tray = QCheckBox("Сворачивать в трей при закрытии панели (Ной продолжает работать)")
        self.cb_tray.setChecked(bool(self.cfg.get("ui", {}).get("close_to_tray", True)))
        self._reg_i18n(self.cb_tray, "settings.cb.tray", "text")
        flu.addRow(self.cb_tray)
        self.cb_weather_auto = QCheckBox("Загружать погоду на Главной автоматически при запуске")
        self.cb_weather_auto.setChecked(bool(self.cfg.get("ui", {}).get("home_weather_auto", False)))
        self._reg_i18n(self.cb_weather_auto, "settings.cb.weather_auto", "text")
        flu.addRow(self.cb_weather_auto)
        self.cb_companion_life = QCheckBox("Companion Life — бережная фоновая забота (тихие часы, пауза в играх)")
        self.cb_companion_life.setChecked(bool((self.cfg.get("companion_life") or {}).get("enabled", True)))
        self.cb_companion_life.setToolTip("Мягкие редкие уведомления (утро/вечер, отдых для глаз, перегруз ОЗУ/диска) строго вне игр и тихих часов.")
        self._reg_i18n(self.cb_companion_life, "settings.cb.companion_life", "text")
        flu.addRow(self.cb_companion_life)
        self.cb_proactive_followups = QCheckBox("Проактивные подсказки следующего шага в чате")
        self.cb_proactive_followups.setChecked(bool((self.cfg.get("companion_life") or {}).get("proactive_chat_followups", True)))
        self.cb_proactive_followups.setToolTip("Показывать 2–3 контекстных чипа продолжения под ответом Ноя.")
        self._reg_i18n(self.cb_proactive_followups, "settings.cb.proactive_followups", "text")
        flu.addRow(self.cb_proactive_followups)
        self.cb_proactive_avatar = QCheckBox("Живая инициатива аватара в простое (маячок и лёгкие жесты)")
        self.cb_proactive_avatar.setChecked(bool((self.cfg.get("companion_life") or {}).get("proactive_avatar_initiative", True)))
        self.cb_proactive_avatar.setToolTip("Аватар мягко подсвечивает маячок при советах Ноя и делает редкие живые жесты в простое.")
        self._reg_i18n(self.cb_proactive_avatar, "settings.cb.proactive_avatar", "text")
        flu.addRow(self.cb_proactive_avatar)
        self.cb_autostart = QCheckBox("Запускать Ной вместе с системой (скрыто, в трее)")
        try:
            from noah.actions.system import autostart_enabled
            self.cb_autostart.setChecked(autostart_enabled())
        except Exception:
            self.cb_autostart.setChecked(False)
        self._reg_i18n(self.cb_autostart, "settings.cb.autostart", "text")
        flu.addRow(self.cb_autostart)
        iv_isl.addWidget(gb_ui)

        # v0.9.0: проводник — файловый индекс
        _fcfg = self.cfg.get("files", {})
        gb_files = QGroupBox("Проводник — мгновенный поиск файлов (локально, без нагрузки)")
        self._reg_i18n(gb_files, "settings.gb.files", "title")
        flf = QFormLayout(gb_files)
        self.cb_index = QCheckBox("Строить индекс файлов в фоне (Рабочий стол, Загрузки, "
                                  "Документы, Игры и ваши папки)")
        self.cb_index.setChecked(bool(_fcfg.get("index_enabled", True)))
        flf.addRow(self.cb_index)
        self.ed_index_roots = QLineEdit(", ".join(str(r) for r in (_fcfg.get("index_roots") or [])))
        self.ed_index_roots.setPlaceholderText("Доп. папки через запятую, например: D:\\Игры, E:\\Работа")
        flf.addRow("Свои папки:", self.ed_index_roots)
        files_hint = QLabel(
            "Индекс строится в фоне с паузами — система не нагружается. Поиск «найди файл "
            "отчёт» в чате и раздел «Проводник» отвечают мгновенно, локальный мозг не тратится "
            "на перебор диска. Ничего не отправляется в интернет.")
        files_hint.setObjectName("pageSub")
        files_hint.setWordWrap(True)
        flf.addRow(files_hint)
        iv.addWidget(gb_files)

        # v0.9.5 «Надзиратель»: статус стража (правила — в коде, отключать их
        # из настроек НЕЛЬЗЯ — это и есть неприкосновенный блок)
        gb_super = QGroupBox("Надзиратель — внутренняя служба безопасности (всегда на страже)")
        self._reg_i18n(gb_super, "settings.gb.super", "title")
        fsv = QFormLayout(gb_super)
        _sv_rep = (f"Следит за собой в этом процессе (PID {os.getpid()}): белый список "
                   f"сети ({len(ALLOWED_HOSTS)} адресов), "
                   "досмотр исходящего текста, поиск копий себя. Журнал — data/supervisor.db. "
                   "Правила живут в коде (noah/supervisor.py) и НЕ меняются из настроек — "
                   "Ной не сможет их обойти правкой конфига.")
        _sv_hint = QLabel(_sv_rep)
        _sv_hint.setObjectName("pageSub")
        _sv_hint.setWordWrap(True)
        fsv.addRow(_sv_hint)
        _sv_row = QHBoxLayout()
        btn_sv_report = QPushButton("Отчёт надзирателя в чат")
        btn_sv_report.setToolTip("Надзиратель напишет в диалог: нарушения, копии, журнал")
        btn_sv_report.clicked.connect(
            lambda: self._quick_chat("отчёт надзирателя"))
        _sv_row.addWidget(btn_sv_report, 1)
        fsv.addRow(_sv_row)
        _sec_row = QHBoxLayout()
        self.ed_sec_check = QLineEdit()
        self.ed_sec_check.setPlaceholderText("URL (https://github.com/...) или путь к файлу")
        btn_sec_url = QPushButton("Проверить URL")
        btn_sec_url.setCursor(Qt.PointingHandCursor)
        btn_sec_url.clicked.connect(self._security_check_url_clicked)
        btn_sec_file = QPushButton("Реверс-аудит файла")
        btn_sec_file.setCursor(Qt.PointingHandCursor)
        btn_sec_file.clicked.connect(self._security_reverse_audit_clicked)
        _sec_row.addWidget(self.ed_sec_check, 1)
        _sec_row.addWidget(btn_sec_url)
        _sec_row.addWidget(btn_sec_file)
        fsv.addRow("Быстрая проверка:", _sec_row)
        self.lbl_sec_check = QLabel("")
        self.lbl_sec_check.setObjectName("pageSub")
        self.lbl_sec_check.setWordWrap(True)
        fsv.addRow(self.lbl_sec_check)
        iv.addWidget(gb_super)

        # v0.9.5 «Бэкапы»: авто-снапшот при каждом обновлении + вручную
        gb_bak = QGroupBox("Бэкапы — страховка после каждого обновления")
        self._reg_i18n(gb_bak, "settings.gb.bak", "title")
        fbk = QFormLayout(gb_bak)
        _bak_root = backupmod.resolve_backup_root()
        _bak_list = backupmod.list_backups(_bak_root)
        _bak_names = [b["name"] for b in _bak_list[:10]]
        _bak_keep = int((self.cfg.get("backup", {}) or {}).get("keep", 5) or 5)
        self.cmb_backup = QComboBox()
        self.cmb_backup.addItems(_bak_names)
        _no_wheel(self.cmb_backup)
        self.cmb_backup.setToolTip(f"Последние бэкапы (хранятся {_bak_keep}). Обновление Ной "
                                   "снимает бэкап автоматически при первом запуске.")
        fbk.addRow("Последние бэкапы:", self.cmb_backup)
        _bak_row = QHBoxLayout()
        btn_bak_new = QPushButton("Создать бэкап сейчас")
        btn_bak_new.setToolTip("Снимок config.json и всех баз (диалоги, напоминания, "
                               "личное) в папку backups/")
        btn_bak_new.clicked.connect(self._backup_now)
        btn_bak_restore = QPushButton("Восстановить")
        btn_bak_restore.setToolTip("Файлы бэкапа лягут на место при следующем запуске Ной")
        btn_bak_restore.clicked.connect(self._backup_restore)
        _bak_row.addWidget(btn_bak_new, 1)
        _bak_row.addWidget(btn_bak_restore, 1)
        fbk.addRow(_bak_row)
        _bak_hint = QLabel(f"Бэкап создаётся автоматически при каждом обновлении (храним "
                           f"{_bak_keep} шт., сейчас в backups/ — {len(_bak_list)}). "
                           f"Восстановление произойдёт при следующем запуске Ной, до открытия "
                           f"баз — даже сломанная база не помешает откату.")
        _bak_hint.setObjectName("pageSub")
        _bak_hint.setWordWrap(True)
        fbk.addRow(_bak_hint)
        iv.addWidget(gb_bak)
        self._settings_extra.append(gb_bak)

        # Удалённый доступ вне дома через минимальный VPS-релей
        gb_relay = QGroupBox("Удалённый доступ вне дома (VPS-релей)")
        self._reg_i18n(gb_relay, "settings.gb.relay", "title")
        frl = QFormLayout(gb_relay)
        _rcfg = ((self.cfg.get("remote") or {}).get("relay") or {})
        self.cb_relay_on = QCheckBox("Включить исходящий VPS-туннель (без белого IP)")
        self.cb_relay_on.setChecked(bool(_rcfg.get("enabled", False)))
        frl.addRow(self.cb_relay_on)
        self.ed_relay_url = QLineEdit(str(_rcfg.get("url") or ""))
        self.ed_relay_url.setPlaceholderText("<домен-релея> или wss://<домен-релея>/ws/pc")
        frl.addRow("Адрес релея:", self.ed_relay_url)
        self.ed_relay_secret = QLineEdit(str(_rcfg.get("secret") or ""))
        self.ed_relay_secret.setEchoMode(QLineEdit.Password)
        self.ed_relay_secret.setPlaceholderText("NOAH_RELAY_SECRET")
        frl.addRow("Секрет релея:", self.ed_relay_secret)
        self.ed_relay_client_key = QLineEdit(str(_rcfg.get("client_key") or ""))
        self.ed_relay_client_key.setEchoMode(QLineEdit.Password)
        self.ed_relay_client_key.setPlaceholderText("X-Relay-Key (необязательно)")
        frl.addRow("Ключ клиента релея:", self.ed_relay_client_key)
        _rl_row = FlowLayout(margin=0, spacing=8)
        self.ed_relay_node = QLineEdit(str(_rcfg.get("node_id") or "default"))
        self.ed_relay_node.setPlaceholderText("default")
        self.ed_relay_node.setMinimumWidth(180)
        btn_relay_conn = QPushButton("Разрешить хост и подключить")
        btn_relay_conn.setCursor(Qt.PointingHandCursor)
        btn_relay_conn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_relay_conn.clicked.connect(self._relay_reconnect_clicked)
        btn_pair_mobile = QPushButton("Конфиг для телефона")
        btn_pair_mobile.setCursor(Qt.PointingHandCursor)
        btn_pair_mobile.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_pair_mobile.clicked.connect(self._copy_mobile_pairing_clicked)
        _rl_row.addWidget(self.ed_relay_node)
        _rl_row.addWidget(btn_relay_conn)
        _rl_row.addWidget(btn_pair_mobile)
        frl.addRow("ID узла / запуск:", _rl_row)
        self.lbl_relay_status = QLabel("Статус релея: выключен (резерв — Telegram Bot API).")
        self.lbl_relay_status.setObjectName("pageSub")
        self.lbl_relay_status.setWordWrap(True)
        frl.addRow(self.lbl_relay_status)
        iv.addWidget(gb_relay)
        self._settings_extra.append(gb_relay)

        # Панель белого списка сетевых host.
        # Базовые host защищены в коде; пользователь может добавить/убрать host —
        # каждое изменение логируется.
        gb_hosts = QGroupBox("Белый список сетевых host — Страж")
        self._reg_i18n(gb_hosts, "settings.gb.hosts", "title")
        fhl = QFormLayout(gb_hosts)
        _hosts = supervisor_mod.get_allowed_hosts()
        _base_names = {x for x, _y in supervisor_mod.ALLOWED_HOSTS}
        _base = [h for h, _w in _hosts if h in _base_names]
        _extra = [h for h, _w in _hosts if h not in _base_names]
        _hosts_txt = "\n".join(f"{h} — {w}" if w else h for h, w in _hosts)
        _hf_row = QHBoxLayout()
        self.ed_host_filter = QLineEdit()
        self.ed_host_filter.setPlaceholderText("Фильтр по домену (github, openai, hh.ru…)")
        self.ed_host_filter.setClearButtonEnabled(True)
        self.ed_host_filter.textChanged.connect(self._filter_hosts_view)
        btn_host_adapt = QPushButton("⚡ Автоадаптация")
        btn_host_adapt.setObjectName("miniGhost")
        btn_host_adapt.setCursor(Qt.PointingHandCursor)
        btn_host_adapt.clicked.connect(self._adapt_hosts_clicked)
        _hf_row.addWidget(self.ed_host_filter, 1)
        _hf_row.addWidget(btn_host_adapt)
        fhl.addRow("Поиск / адаптация:", _hf_row)
        self.ed_hosts = QPlainTextEdit(_hosts_txt)
        self.ed_hosts.setReadOnly(True)
        self.ed_hosts.setMaximumHeight(140)
        fhl.addRow("Текущий whitelist (только чтение):", self.ed_hosts)
        self.lbl_hosts_hint = QLabel(
            f"Адреса, куда Ной может иметь дело: {len(_base)} базовых (код, не меняются) "
            f"+ {len(_extra)} адаптировано/добавлено. Любое добавление логируется в "
            "data/supervisor.db и journal.log (кто/когда/host)."
        )
        self.lbl_hosts_hint.setObjectName("pageSub")
        self.lbl_hosts_hint.setWordWrap(True)
        fhl.addRow(self.lbl_hosts_hint)
        _h_row1 = QHBoxLayout()
        self.ed_host_add = QLineEdit()
        self.ed_host_add.setPlaceholderText("host, например: my-api.example.com")
        btn_host_add = QPushButton("Добавить host")
        btn_host_add.setCursor(Qt.PointingHandCursor)
        btn_host_add.clicked.connect(self._host_add_clicked)
        _h_row1.addWidget(self.ed_host_add, 1)
        _h_row1.addWidget(btn_host_add)
        fhl.addRow("Добавить host:", _h_row1)
        _h_row2 = QHBoxLayout()
        self.ed_host_remove = QLineEdit()
        self.ed_host_remove.setPlaceholderText("host для удаления из добавленного")
        btn_host_remove = QPushButton("Убрать host")
        btn_host_remove.setCursor(Qt.PointingHandCursor)
        btn_host_remove.clicked.connect(self._host_remove_clicked)
        _h_row2.addWidget(self.ed_host_remove, 1)
        _h_row2.addWidget(btn_host_remove)
        fhl.addRow("Убрать host (только добавленные):", _h_row2)
        iv.addWidget(gb_hosts)
        self._settings_extra.append(gb_hosts)

        self.lbl_settings_saved = QLabel("Изменения сохраняются и применяются автоматически.")
        self.lbl_settings_saved.setObjectName("pageSub")
        self.lbl_settings_saved.setWordWrap(True)
        self._reg_i18n(self.lbl_settings_saved, "settings.saved_hint", "text")

        # Распределяем группы по 4 вкладкам для наглядности (без бесконечной ленты)
        for _g_mv in (gb_voice, gb_ss):
            iv.removeWidget(_g_mv)
            iv_voice.addWidget(_g_mv)
        if _g_mv is not None and gb_ss in self._settings_extra:
            self._settings_extra.remove(gb_ss)

        for _g_mv in (gb_relay,):
            iv.removeWidget(_g_mv)
            iv_isl.addWidget(_g_mv)
            if _g_mv in self._settings_extra:
                self._settings_extra.remove(_g_mv)

        for _g_mv in (*_spec_boxes, gb_selfdev, gb_usage, gb_integ, gb_files, gb_super, gb_bak, gb_hosts):
            iv.removeWidget(_g_mv)
            iv_sys.addWidget(_g_mv)

        for _tl in (iv_main, iv_isl, iv_voice, iv_sys):
            _tl.addStretch(1)
        for _cnt in (_t0_cnt, _t1_cnt, _t2_cnt, _t3_cnt):
            for _fl_w in _cnt.findChildren(QFormLayout):
                _fl_w.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
                _fl_w.setRowWrapPolicy(QFormLayout.WrapLongRows)
            for _cmb_w in _cnt.findChildren(QComboBox):
                if _cmb_w.sizeAdjustPolicy() != QComboBox.AdjustToContents:
                    _cmb_w.setMinimumWidth(0)
                    _cmb_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._settings_tabs.addTab(_t0_sc, "Основные и Мозг")
        self._settings_tabs.addTab(_t1_sc, "Островок, Обучение и Мобильный")
        self._settings_tabs.addTab(_t2_sc, "Голос и Зрение")
        self._settings_tabs.addTab(_t3_sc, "Ядро, Файлы и Защита")
        self._settings_tabs.currentChanged.connect(self._fit_active_settings_tab)
        self._reg_i18n(self._settings_tabs, "settings.tab.main", "tab:0")
        self._reg_i18n(self._settings_tabs, "settings.tab.island", "tab:1")
        self._reg_i18n(self._settings_tabs, "settings.tab.voice", "tab:2")
        self._reg_i18n(self._settings_tabs, "settings.tab.sys", "tab:3")
        v.addWidget(self._settings_tabs, 1)
        v.addWidget(self.lbl_settings_saved)

        # Простой режим при старте действительно скрывает расширенные блоки
        self._toggle_settings_simple(self.cb_settings_simple.isChecked())
        try:
            self._refresh_hosts_ui()
        except Exception:
            pass

        # Автосохранение всех настроек с задержкой 500 мс (без лишней кнопки)
        self._settings_autosave = QTimer(self)
        self._settings_autosave.setSingleShot(True)
        self._settings_autosave.setInterval(500)
        self._settings_autosave.timeout.connect(lambda: self._save_settings(silent=True))
        self._bind_settings_autosave()
        return w

    def _bind_settings_autosave(self) -> None:
        """Подключить автосохранение ко всем виджетам настроек."""
        edits = [
            self.ed_user_name, self.ed_vram_cap, self.ed_base_url, self.ed_num_ctx,
            self.ed_num_predict, self.ed_api_key, self.ed_cloud_model,
            self.ed_selfdev_idle, self.ed_selfdev_port,
            self.ed_usage_excluded_apps,
            self.ed_email_addr, self.ed_email_pass, self.ed_email_imap, self.ed_email_smtp,
            self.ed_vt_key,
            self.ed_ss_interval, self.ed_wake_word, self.ed_silence,
            self.ed_followup, self.ed_app_vol, self.ed_voice_vol,
            self.ed_voice_speed, self.ed_index_roots,
            self.ed_speaches_url, self.ed_speaches_model, self.ed_speaches_voice,
            self.ed_relay_url, self.ed_relay_secret, self.ed_relay_client_key, self.ed_relay_node,
        ]
        for w in self._spec_widgets.values():
            edits.extend([w["key"], w["model"], w["base_url"]])
        for ed in edits:
            ed.textChanged.connect(self._schedule_settings_save)

        checks = [
            self.cb_ask_profile, self.cb_wizard, self.cb_fast, self.cb_cloud_on,
            self.cb_usage_enabled, self.cb_usage_paused, self.cb_usage_monitor_apps,
            self.cb_email_on,
            self.cb_confirm_all, self.cb_privacy, self.cb_auto_adapt, self.cb_allow_safe_sites, self.cb_ss_on, self.cb_vision_on,
            self.cb_wake, self.cb_stt_gigaam, self.cb_speaches_on, self.cb_relay_on,
            self.cb_avatar, self.cb_avatar_pin,
            self.cb_glow, self.cb_bubble, self.cb_voice_rem, self.cb_voice_in,
            self.cb_tray, self.cb_island, self.cb_island_minimal, self.cb_island_pet,
            self.cb_island_fs_hide, self.cb_weather_auto, self.cb_companion_life,
            self.cb_proactive_followups, self.cb_proactive_avatar,
            self.cb_autostart, self.cb_index,
        ]
        for w in self._spec_widgets.values():
            checks.append(w["enabled"])
        for cb in checks:
            cb.toggled.connect(self._schedule_settings_save)

        combos = [
            self.cmb_local_provider, self.cmb_local_flavor,
            self.cb_model, self.cmb_num_gpu, self.cmb_provider, self.cmb_route,
            self.cmb_helix_guardrails, self.cmb_helix_switchyard,
            self.cmb_selfdev_mode, self.cmb_email_preset,
            self.cb_vision_model, self.cmb_stt_model,
            self.cmb_stt_device, self.cmb_tts_device, self.cmb_ui_lang, self.cmb_scale,
            self.cmb_avatar_style, self.cmb_island_screen, self.cmb_voice, self.cmb_audio_out,
            self.cmb_audio_in,
        ]
        for w in self._spec_widgets.values():
            combos.append(w["provider"])
        for cmb in combos:
            cmb.currentIndexChanged.connect(self._schedule_settings_save)
            if cmb.isEditable():
                cmb.editTextChanged.connect(self._schedule_settings_save)
        for spin in (self.sp_usage_idle, self.sp_usage_retention):
            spin.valueChanged.connect(self._schedule_settings_save)

    def _schedule_settings_save(self, *_args) -> None:
        if hasattr(self, "_settings_autosave"):
            self._settings_autosave.start()

    def _usage_clear_clicked(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Удалить данные активности")
        box.setIcon(QMessageBox.Warning)
        box.setText(
            "Удалить сохранённые сводки активности и выводы текущего профиля?"
        )
        box.setInformativeText(
            "Это действие нельзя отменить. Согласие и настройки не меняются; "
            "если учёт включён, новый сбор продолжится после удаления."
        )
        delete_button = box.addButton("Удалить данные", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is not delete_button:
            return
        if hasattr(self, "lbl_usage_status"):
            self.lbl_usage_status.setText("Удаляю данные активности текущего профиля…")
        if not self.bus.send({"type": "usage.clear"}):
            if hasattr(self, "lbl_usage_status"):
                self.lbl_usage_status.setText(
                    "Не удалось отправить запрос ядру. Повторите попытку."
                )

    # ================================================================== ЖУРНАЛ
    def _log_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Журнал действий")
        cap.setObjectName("page")
        v.addWidget(cap)
        # v0.9.17: чёрный ящик на виду — путь, открыть папку, показать в окне
        self._journal_path = journal.path()
        _jlbl = QLabel(f"Чёрный ящик: {self._journal_path} — при любом сбое "
                       f"этот файл и отчёты data/crash_*.log можно прислать, "
                       f"и причина будет видна.")
        _jlbl.setObjectName("pageSub")
        _jlbl.setWordWrap(True)
        v.addWidget(_jlbl)
        _jrow = FlowLayout(margin=0, spacing=8)
        btn_j_open = QPushButton("Открыть папку журналов")
        btn_j_open.setCursor(Qt.PointingHandCursor)
        btn_j_open.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_j_open.clicked.connect(self._open_journal_folder)
        btn_j_show = QPushButton("Показать журнал в этом окне")
        btn_j_show.setCursor(Qt.PointingHandCursor)
        btn_j_show.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_j_show.clicked.connect(self._load_journal_into_view)
        _jrow.addWidget(btn_j_show)
        _jrow.addWidget(btn_j_open)
        v.addLayout(_jrow)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet(
            "font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px;")
        self.log_view.setPlaceholderText("Здесь появится журнал всех действий Ной с результатами…")
        v.addWidget(self.log_view)
        return w

    def _open_journal_folder(self) -> None:
        """Открыть папку с журналом и crash-отчётами (для отправки в диагностику)."""
        try:
            journal.log("панель", "пользователь открыл папку журналов")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._journal_path.parent)))
        except Exception as e:
            journal.error("панель", "не удалось открыть папку журналов", exc=e)

    def _load_journal_into_view(self) -> None:
        """Показать последние 200 строк журнала прямо на этой странице."""
        try:
            self.log_view.setPlainText(journal.tail(200))
        except Exception as e:
            self.log_view.setPlainText(f"журнал недоступен: {e}")

    # ================================================== v0.9.0 ПОЛЬЗОВАТЕЛИ
    def _page_scroll(self, inner: QWidget) -> QWidget:
        """Обёртка-прокрутка: ничего не теряется на маленьких окнах."""
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(inner)
        return sc

    def _users_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Пользователи")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Кто бывает за этим компьютером. У каждого профиля — свои диалоги, "
                     "память, предпочтения, контакты, навыки и напоминания. Создавайте, "
                     "редактируйте и удаляйте профили здесь; быстро переключиться — кнопка "
                     "«Профиль» внизу меню или фразой «я Имя» в диалоге.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Профили на этом ПК"))
        self.users_list = QListWidget()
        self.users_list.setWordWrap(True)
        self.users_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.users_list.setTextElideMode(Qt.ElideNone)
        self.users_list.itemDoubleClicked.connect(lambda _it: self._user_edit())
        cv.addWidget(self.users_list, 1)
        # v0.9.3: ряд кнопок переносится (FlowLayout) — на узком окне
        # кнопки уходят на вторую строку вместо обрезания
        row = FlowLayout(spacing=8)
        b_new = QPushButton("Создать")
        _nu_ic = _qicon("plus")
        if _nu_ic is not None:
            b_new.setIcon(_nu_ic)
            b_new.setIconSize(QSize(14, 14))
        b_new.setCursor(Qt.PointingHandCursor)
        b_new.clicked.connect(self._profile_create)
        b_edit = QPushButton("Редактировать")
        b_edit.setObjectName("ghost")
        b_edit.setCursor(Qt.PointingHandCursor)
        b_edit.clicked.connect(self._user_edit)
        b_switch = QPushButton("Сделать активным")
        b_switch.setObjectName("ghost")
        b_switch.setCursor(Qt.PointingHandCursor)
        b_switch.clicked.connect(self._user_switch)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._user_delete)
        for b in (b_new, b_edit, b_switch, b_del):
            row.addWidget(b)
        cv.addLayout(row)
        v.addWidget(card, 1)

        urow = QHBoxLayout()
        self.users_result = QLabel("Дважды щёлкните по профилю, чтобы отредактировать.")
        self.users_result.setObjectName("pageSub")
        self.users_result.setWordWrap(True)
        urow.addWidget(self.users_result, 1)
        b_wiz = QPushButton("Анкета знакомства")
        b_wiz.setObjectName("ghost")
        b_wiz.setToolTip("Пройти анкету заново для активного профиля — Ной уточнит имя, город и вкусы")
        b_wiz.setCursor(Qt.PointingHandCursor)
        b_wiz.clicked.connect(lambda: self._run_wizard(force=True))
        urow.addWidget(b_wiz)
        v.addLayout(urow)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _scroll_page(self, inner: QWidget) -> QWidget:
        """Обернуть страницу в прозрачную прокрутку: вместо сжатия/обрезания
        содержимого на невысоком окне появляется вертикальная прокрутка
        (v0.9.3 — «разделы не должны прятаться»)."""
        sa = _AdaptiveScrollArea()
        sa.setObjectName("pageScroll")
        sa.setWidget(inner)
        return sa

    def _refresh_users(self) -> None:
        lst = self.users_list
        lst.clear()
        _uic = _qicon("users")
        for name in self._profiles_known:
            d = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(name, {}) or {}
            nm = str(d.get("user_name") or "")
            mark = "● " if name == self._profile_v else "○ "
            title = f"{mark}{name}" + (f"  —  {nm}" if nm and nm != name else "")
            item = QListWidgetItem(title if _uic is not None else f"● {title}")
            if _uic is not None:
                item.setIcon(_uic)
            item.setData(Qt.UserRole, name)
            if name == self._profile_v:
                item.setToolTip("Активный профиль — сейчас работает он")
            lst.addItem(item)
        self.users_result.setText(
            f"Активен профиль «{self._profile_v}». Всего профилей: {len(self._profiles_known)}.")

    def _current_user(self) -> str:
        it = self.users_list.currentItem()
        return str(it.data(Qt.UserRole)) if it else self._profile_v

    def _user_edit(self) -> None:
        name = self._current_user()
        d = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(name, {}) or {}
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Профиль «{name}»")
        form = QFormLayout(dlg)
        ed_name = QLineEdit(name)
        ed_user = QLineEdit(str(d.get("user_name") or ""))
        ed_user.setPlaceholderText("Как зовут человека (для обращений)")
        ed_city = QLineEdit(str(d.get("user_city") or ""))
        ed_city.setPlaceholderText("Город (для погоды)")
        form.addRow("Имя профиля:", ed_name)
        form.addRow("Имя человека:", ed_user)
        form.addRow("Город:", ed_city)
        row = QHBoxLayout()
        ok = QPushButton("Сохранить")
        ok.setCursor(Qt.PointingHandCursor)
        cancel = QPushButton("Отмена")
        cancel.setObjectName("ghost")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(dlg.reject)
        ok.clicked.connect(dlg.accept)
        row.addWidget(ok)
        row.addWidget(cancel)
        form.addRow(row)
        if dlg.exec() != QDialog.Accepted:
            return
        new_name = ed_name.text().strip()[:40]
        if not new_name:
            self.users_result.setText("Имя профиля не может быть пустым.")
            return
        self.bus.send({"type": "profiles.edit", "old": name, "new": new_name,
                       "user_name": ed_user.text().strip(), "user_city": ed_city.text().strip()})

    def _user_switch(self) -> None:
        name = self._current_user()
        if name == self._profile_v:
            self.users_result.setText(f"Профиль «{name}» уже активен.")
            return
        self.bus.send({"type": "profile.switch", "name": name})

    def _user_delete(self) -> None:
        name = self._current_user()
        box = QMessageBox(self)
        box.setWindowTitle("Удалить профиль")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Удалить профиль «{name}»?")
        box.setInformativeText(
            "Будут удалены ЕГО диалоги, напоминания, предпочтения, контакты, навыки и "
            "проекты. Диалоги и данные других профилей останутся на месте. Это необратимо.")
        yes = box.addButton("Удалить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "profiles.delete", "name": name})

    # ================================================== v0.9.0 КОНТАКТЫ
    def _contacts_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 14)
        v.setSpacing(12)
        cap = QLabel("Контакты")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Личная книга контактов профиля. Выгрузка в vCard (.vcf) — формат, "
                     "который понимают Android, iPhone и Outlook: перешлите файл на телефон "
                     "(мессенджером, кабелем, облаком) и откройте его там — контакты добавятся "
                     "в телефонную книгу. Файл с телефона можно так же вернуть сюда.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Телефонная книга"))
        self.contacts_list = QListWidget()
        self.contacts_list.setWordWrap(True)
        self.contacts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.contacts_list.setTextElideMode(Qt.ElideNone)
        self.contacts_list.itemDoubleClicked.connect(lambda _it: self._contact_edit())
        cv.addWidget(self.contacts_list, 1)
        v.addWidget(card, 1)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self.ct_name = QLineEdit()
        self.ct_name.setPlaceholderText("Имя (например, Ирина)")
        self.ct_phone = QLineEdit()
        self.ct_phone.setPlaceholderText("Телефон 8-913-…")
        self.ct_email = QLineEdit()
        self.ct_email.setPlaceholderText("Почта (необязательно)")
        self.ct_note = QLineEdit()
        self.ct_note.setPlaceholderText("Заметка (необязательно)")
        fv.addRow("Имя:", self.ct_name)
        fv.addRow("Телефон:", self.ct_phone)
        fv.addRow("Почта:", self.ct_email)
        fv.addRow("Заметка:", self.ct_note)
        row = FlowLayout(margin=0, spacing=8)
        b_add = QPushButton("Добавить / сохранить")
        b_add.setToolTip("Добавить контакт; при правке или совпадении имени — контакт обновится")
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._contact_add_clicked)
        b_edit = QPushButton("Изменить")
        b_edit.setObjectName("ghost")
        b_edit.setToolTip("Изменить выбранный контакт из книги")
        b_edit.setCursor(Qt.PointingHandCursor)
        b_edit.clicked.connect(self._contact_edit)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._contact_delete)
        row.addWidget(b_add)
        row.addWidget(b_edit)
        row.addWidget(b_del)
        fv.addRow(row)
        v.addWidget(form)

        self.contacts_result = QLabel("Подсказка: «добавь контакт Ирина 8-913-…» работает и в чате.")
        self.contacts_result.setObjectName("pageSub")
        self.contacts_result.setWordWrap(True)
        v.addWidget(self.contacts_result)
        # v0.9.3: кнопки выгрузки — в переносящемся ряду (FlowLayout),
        # чтобы на узком окне уходили на новую строку, а не обрезались
        brow = FlowLayout(spacing=8)
        b_vcf = QPushButton("⇪ На телефон (vCard)")
        b_vcf.setCursor(Qt.PointingHandCursor)
        b_vcf.setToolTip("Выгрузить контакты в .vcf (формат Android/iPhone/Outlook) и открыть папку с файлом")
        b_vcf.clicked.connect(lambda: self.bus.send(
            {"type": "contacts.export", "format": "vcf"}))
        b_json = QPushButton("Копия (JSON)")
        b_json.setObjectName("ghost")
        b_json.setToolTip("Резервная копия всех контактов в JSON-файл")
        b_json.setCursor(Qt.PointingHandCursor)
        b_json.clicked.connect(lambda: self.bus.send(
            {"type": "contacts.export", "format": "json"}))
        b_imp = QPushButton("⇩ Импорт из файла…")
        b_imp.setObjectName("ghost")
        b_imp.setCursor(Qt.PointingHandCursor)
        b_imp.clicked.connect(self._contact_import)
        for b in (b_vcf, b_json, b_imp):
            brow.addWidget(b)
        v.addLayout(brow)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _fill_contacts(self, items: list[dict]) -> None:
        self._contacts_cache = items
        self.contacts_list.clear()
        _cic = _qicon("contact")
        for c in items:
            line = c.get("name", "")
            if c.get("phone"):
                line += f"  ·  {c['phone']}"
            if c.get("email"):
                line += f"  ·  {c['email']}"
            if c.get("note"):
                line += f"  ({c['note']})"
            it = QListWidgetItem(line if _cic is not None else f"• {line}")
            if _cic is not None:
                it.setIcon(_cic)
            it.setToolTip(line)
            it.setData(Qt.UserRole, c.get("id"))
            self.contacts_list.addItem(it)
        if not items:
            self.contacts_result.setText(
                "Контактов пока нет — добавьте ниже, фразой в чате или импортом .vcf с телефона.")
        else:
            self.contacts_result.setText(f"Контактов в книге: {len(items)} "
                                         "(это личная книга активного профиля).")

    def _contact_add_clicked(self) -> None:
        name = self.ct_name.text().strip()
        if not name:
            self.contacts_result.setText("Введите хотя бы имя контакта.")
            return
        payload: dict = {
            "type": "contacts.add",
            "name": name,
            "phone": self.ct_phone.text().strip(),
            "email": self.ct_email.text().strip(),
            "note": self.ct_note.text().strip(),
        }
        edit_id = getattr(self, "_editing_contact_id", None)
        if edit_id:
            payload["id"] = int(edit_id)
        self.bus.send(payload)
        self._editing_contact_id = None
        for e in (self.ct_name, self.ct_phone, self.ct_email, self.ct_note):
            e.clear()

    def _contact_current(self) -> dict | None:
        it = self.contacts_list.currentItem()
        if it is None:
            return None
        cid = int(it.data(Qt.UserRole) or 0)
        return next((c for c in self._contacts_cache if int(c.get("id", 0)) == cid), None)

    def _contact_edit(self) -> None:
        c = self._contact_current()
        if not c:
            self.contacts_result.setText("Выберите контакт в списке.")
            return
        self._editing_contact_id = int(c.get("id") or 0) or None
        self.ct_name.setText(c.get("name", ""))
        self.ct_phone.setText(c.get("phone", ""))
        self.ct_email.setText(c.get("email", ""))
        self.ct_note.setText(c.get("note", ""))
        self.contacts_result.setText(
            "Данные контакта — в форме ниже. Нажмите «Добавить / сохранить», "
            "чтобы сохранить изменения (в том числе при смене имени).")

    def _contact_delete(self) -> None:
        c = self._contact_current()
        if not c:
            self.contacts_result.setText("Выберите контакт в списке для удаления.")
            return
        cid = c.get("id")
        if getattr(self, "_editing_contact_id", None) == cid:
            self._editing_contact_id = None
            for e in (self.ct_name, self.ct_phone, self.ct_email, self.ct_note):
                e.clear()
        self.bus.send({"type": "contacts.delete", "id": cid})

    def _contact_import(self) -> None:
        path, _f = QFileDialog.getOpenFileName(
            self, "Импорт контактов", "", "Контакты (*.vcf *.json);;Все файлы (*)")
        if path:
            self.bus.send({"type": "contacts.import", "path": path})

    # ================================================== v0.9.0 НАВЫКИ
    def _skills_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Навыки")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Навык — это цепочка шагов: открыть программу/папку, сказать фразу, "
                     "поискать в интернете, поставить напоминание. Создавайте навыки здесь — "
                     "или попросите в чате: «создай навык: утром открыть погоду и напомнить "
                     "про таблетки» — Ной соберёт его сам. Запуск: «запусти навык Имя».")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Мои навыки"))
        self.skills_list = QListWidget()
        self.skills_list.setWordWrap(True)
        self.skills_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cv.addWidget(self.skills_list, 1)
        row = QHBoxLayout()
        b_run = QPushButton("▶ Запустить")
        b_run.setCursor(Qt.PointingHandCursor)
        b_run.clicked.connect(self._skill_run_clicked)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._skill_delete)
        row.addWidget(b_run)
        row.addWidget(b_del)
        row.addStretch(1)
        cv.addLayout(row)
        v.addWidget(card, 1)

        # v0.32.4 / v0.38.1: системные навыки SKILL.md — каталогизированы по категориям,
        # предназначениям, поиску и сортировке (read-only: тело не выполняется, только показываем).
        scard = self._card()
        scv = QVBoxLayout(scard)
        scv.setContentsMargins(16, 14, 16, 14)
        scv.setSpacing(8)
        scv.addWidget(self._card_title("Системные навыки (SKILL.md) — каталог"))

        sfilt = FlowLayout(margin=0, spacing=8)
        self.skills_sys_search = QLineEdit()
        self.skills_sys_search.setPlaceholderText("Поиск по навыкам (название, тема, инструмент)…")
        self.skills_sys_search.setMinimumWidth(220)
        self.skills_sys_search.textChanged.connect(self._apply_system_skills_filter)
        self.skills_sys_cat = QComboBox()
        _no_wheel(self.skills_sys_cat)
        self.skills_sys_cat.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.skills_sys_cat.addItem("Все категории", "")
        self.skills_sys_cat.currentIndexChanged.connect(self._apply_system_skills_filter)
        self.skills_sys_purpose = QComboBox()
        _no_wheel(self.skills_sys_purpose)
        self.skills_sys_purpose.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.skills_sys_purpose.addItem("Все назначения", "")
        self.skills_sys_purpose.currentIndexChanged.connect(self._apply_system_skills_filter)
        self.skills_sys_sort = QComboBox()
        _no_wheel(self.skills_sys_sort)
        self.skills_sys_sort.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.skills_sys_sort.setMinimumWidth(220)
        self.skills_sys_sort.addItem("Сортировка: по категориям", "category")
        self.skills_sys_sort.addItem("Сортировка: по названию (А–Я)", "title")
        self.skills_sys_sort.addItem("Сортировка: по назначению", "purpose")
        self.skills_sys_sort.currentIndexChanged.connect(self._apply_system_skills_filter)
        for _fw in (self.skills_sys_search, self.skills_sys_cat, self.skills_sys_purpose, self.skills_sys_sort):
            sfilt.addWidget(_fw)
        scv.addLayout(sfilt)

        self.system_skills_list = QListWidget()
        self.system_skills_list.setMinimumHeight(240)
        self.system_skills_list.setWordWrap(True)
        self.system_skills_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.system_skills_list.setUniformItemSizes(False)
        self.system_skills_list.itemClicked.connect(lambda _it: self._show_system_skill())
        scv.addWidget(self.system_skills_list, 1)
        b_refresh = QPushButton("↻ Обновить")
        b_refresh.setObjectName("ghost")
        b_refresh.setCursor(Qt.PointingHandCursor)
        b_refresh.clicked.connect(self._load_system_skills)
        b_hotplug = QPushButton("↻ Перечитать плагины")
        b_hotplug.setObjectName("ghost")
        b_hotplug.setCursor(Qt.PointingHandCursor)
        b_hotplug.clicked.connect(self._reload_skills_hotplug)
        b_refresh.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_hotplug.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_show = QPushButton("Показать инструкции")
        b_show.setCursor(Qt.PointingHandCursor)
        b_show.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_show.clicked.connect(self._show_system_skill)
        srow = FlowLayout(margin=0, spacing=8)
        srow.addWidget(b_refresh)
        srow.addWidget(b_hotplug)
        srow.addWidget(b_show)
        scv.addLayout(srow)
        self.system_skills_status = QLabel("")
        self.system_skills_status.setObjectName("pageSub")
        self.system_skills_status.setWordWrap(True)
        scv.addWidget(self.system_skills_status)
        self.system_skills_body_scroll = QScrollArea()
        self.system_skills_body_scroll.setWidgetResizable(True)
        self.system_skills_body_scroll.setMaximumHeight(240)
        self.system_skills_body_scroll.setVisible(False)
        self.system_skills_body = QLabel("")
        self.system_skills_body.setObjectName("pageSub")
        self.system_skills_body.setWordWrap(True)
        self.system_skills_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.system_skills_body.setVisible(False)
        self.system_skills_body_scroll.setWidget(self.system_skills_body)
        scv.addWidget(self.system_skills_body_scroll)
        v.addWidget(scard)

        # Кликабельные плагины (hot-plug без перезапуска)
        pcard = self._card()
        pv = QVBoxLayout(pcard)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(8)
        pv.addWidget(self._card_title("Плагины (hot-plug, без перезапуска)"))
        self.plugins_list = QListWidget()
        self.plugins_list.setMinimumHeight(130)
        self.plugins_list.setWordWrap(True)
        self.plugins_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plugins_list.itemClicked.connect(self._on_plugin_clicked)
        self.plugins_list.itemDoubleClicked.connect(lambda _it: self._plugin_toggle_clicked())
        pv.addWidget(self.plugins_list, 1)
        prow = FlowLayout(spacing=8)
        self.btn_plugin_toggle = QPushButton("Вкл / Выкл")
        self.btn_plugin_toggle.setObjectName("ghost")
        self.btn_plugin_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_plugin_toggle.clicked.connect(self._plugin_toggle_clicked)
        self.btn_plugin_install = QPushButton("＋ Подключить плагин…")
        self.btn_plugin_install.setObjectName("ghost")
        self.btn_plugin_install.setCursor(Qt.PointingHandCursor)
        self.btn_plugin_install.clicked.connect(self._plugin_install_clicked)
        self.btn_plugin_uninstall = QPushButton("Удалить плагин")
        self.btn_plugin_uninstall.setObjectName("danger")
        self.btn_plugin_uninstall.setCursor(Qt.PointingHandCursor)
        self.btn_plugin_uninstall.clicked.connect(self._plugin_uninstall_clicked)
        b_plug_ref = QPushButton("↻ Обновить")
        b_plug_ref.setObjectName("ghost")
        b_plug_ref.setCursor(Qt.PointingHandCursor)
        b_plug_ref.clicked.connect(self._reload_skills_hotplug)
        for _pb in (self.btn_plugin_toggle, self.btn_plugin_install, self.btn_plugin_uninstall, b_plug_ref):
            prow.addWidget(_pb)
        pv.addLayout(prow)
        self.plugins_detail = QLabel("Нажмите на плагин в списке, чтобы увидеть его описание, навыки и переключить статус.")
        self.plugins_detail.setObjectName("pageSub")
        self.plugins_detail.setWordWrap(True)
        pv.addWidget(self.plugins_detail)
        v.addWidget(pcard)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self.sk_name = QLineEdit()
        self.sk_name.setPlaceholderText("Имя навыка (например, «Утро»)")
        self.sk_steps = QPlainTextEdit()
        self.sk_steps.setPlaceholderText(
            "По одной строке на шаг:\n"
            "открыть: C:\\Games\nоткрыть: хром\nсказать: Доброе утро!\n"
            "поиск: новости сегодня\nнапомнить: выпить таблетки | 18:30")
        self.sk_steps.setFixedHeight(132)
        fv.addRow("Имя:", self.sk_name)
        fv.addRow("Шаги:", self.sk_steps)
        row2 = QHBoxLayout()
        b_add = QPushButton("Создать навык")
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._skill_add_clicked)
        row2.addWidget(b_add)
        row2.addStretch(1)
        fv.addRow(row2)
        v.addWidget(form)
        self.skills_result = QLabel("")
        self.skills_result.setObjectName("pageSub")
        self.skills_result.setWordWrap(True)
        v.addWidget(self.skills_result)
        QTimer.singleShot(0, self._load_system_skills)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _fill_skills(self, items: list[dict]) -> None:
        self._skills_cache = items
        self.skills_list.clear()
        for s in items:
            steps = (s.get("steps") or [])[:5]
            prev = " → ".join(
                str(st.get("target") or st.get("text") or st.get("query") or "?") for st in steps)
            who = "Ной" if s.get("author") == "Ной" else "вы"
            it = QListWidgetItem(f"🧩  {s.get('name', '?')}  ({who})\n     {prev}")
            it.setData(Qt.UserRole, s.get("id"))
            self.skills_list.addItem(it)
        if not items:
            self.skills_result.setText(
                "Навыков ещё нет — создайте первый ниже или попросите Ной в чате.")
        else:
            self.skills_result.setText(
                f"Навыков: {len(items)}. Запуск из чата: «запусти навык Имя».")

    def _skill_add_clicked(self) -> None:
        name = self.sk_name.text().strip()
        steps_raw = self.sk_steps.toPlainText().strip()
        if not name or not steps_raw:
            self.skills_result.setText("Нужны имя навыка и хотя бы один шаг.")
            return
        self.bus.send({"type": "skills.add", "name": name, "steps": steps_raw,
                       "author": "вы"})
        self.sk_name.clear()
        self.sk_steps.clear()
        self.skills_result.setText(f"Навык «{name}» отправлен — он появится в списке.")

    def _skill_current(self) -> dict | None:
        it = self.skills_list.currentItem()
        if it is None:
            return None
        sid = int(it.data(Qt.UserRole) or 0)
        return next((s for s in self._skills_cache if int(s.get("id", 0)) == sid), None)

    def _skill_run_clicked(self) -> None:
        s = self._skill_current()
        if s:
            self.bus.send({"type": "skills.run", "id": s.get("id")})

    def _skill_delete(self) -> None:
        s = self._skill_current()
        if s:
            self.bus.send({"type": "skills.delete", "id": s.get("id")})

    # ---------------- v0.32.4: системные навыки SKILL.md
    def _reload_skills_hotplug(self) -> None:
        """Hot-plug перезагрузка навыков и плагинов через шину."""
        self.bus.send({"type": "skills.reload"})
        self._load_system_skills()

    def _fill_plugins(self, items: list[dict], total: int | None = None) -> None:
        """Заполнить список hot-plug плагинов в разделе Навыки."""
        lst = getattr(self, "plugins_list", None)
        if lst is None or not isinstance(lst.count(), int):
            self._plugins_cache = [dict(x) for x in (items or [])]
            return
        cur_name = ""
        if lst.currentItem() is not None:
            cur_name = str(lst.currentItem().data(Qt.UserRole) or "")
        lbl = getattr(self, "plugins_detail", None)
        cur_detail = lbl.text() if lbl is not None else ""
        if cur_name == "" and cur_detail.startswith("Сначала выберите плагин") and (
            [(str(p.get("name") or ""), bool(p.get("enabled", True))) for p in getattr(self, "_plugins_cache", [])]
            == [(str(p.get("name") or ""), bool(p.get("enabled", True))) for p in (items or [])]
        ):
            return
        self._plugins_cache = [dict(x) for x in (items or [])]
        lst.clear()
        reselect = None
        for pl in self._plugins_cache:
            name = str(pl.get("name") or "?")
            ver = str(pl.get("version") or "1.0.0")
            enabled = bool(pl.get("enabled", True))
            badge = "🟢 ВКЛ" if enabled else "⚪ ВЫКЛ"
            desc = str(pl.get("description") or "").strip()
            sks = ", ".join(str(s) for s in (pl.get("skills") or []))
            line = f"{badge}  {name}  (v{ver})"
            if desc:
                line += f"\n     {desc}"
            if sks:
                line += f"\n     Навыки: {sks}"
            it = QListWidgetItem(line)
            it.setData(Qt.UserRole, name)
            it.setToolTip(f"{name} v{ver} — {'включён' if enabled else 'выключен'}")
            lst.addItem(it)
            if name == cur_name:
                reselect = it
        if reselect is not None:
            lst.setCurrentItem(reselect)
            self._on_plugin_clicked(reselect)
        elif lst.count() > 0:
            lst.setCurrentRow(0)
            self._on_plugin_clicked(lst.item(0))
        else:
            lbl = getattr(self, "plugins_detail", None)
            if lbl is not None and not lbl.text().startswith("Сначала выберите плагин"):
                lbl.setText("Пользовательских плагинов (plugin.json) пока нет — подключите папку кнопкой выше.")

    def _plugin_current(self) -> dict | None:
        lst = getattr(self, "plugins_list", None)
        if lst is None:
            return None
        it = lst.currentItem()
        if it is None:
            return None
        name = str(it.data(Qt.UserRole) or "")
        return next((p for p in getattr(self, "_plugins_cache", []) if str(p.get("name") or "") == name), None)

    def _on_plugin_clicked(self, item: QListWidgetItem | None = None) -> None:
        name = str(item.data(Qt.UserRole) or "") if item is not None else ""
        pl = next((p for p in getattr(self, "_plugins_cache", []) if str(p.get("name") or "") == name), None)
        if pl is None:
            pl = self._plugin_current()
        lbl = getattr(self, "plugins_detail", None)
        if pl is None or lbl is None:
            return
        st = "включён" if pl.get("enabled", True) else "отключён"
        sks = ", ".join(str(s) for s in (pl.get("skills") or [])) or "—"
        lbl.setText(f"Плагин «{pl.get('name')}» v{pl.get('version', '1.0.0')} [{st}] · "
                    f"Навыки: {sks} · {pl.get('description') or ''} ({pl.get('path') or ''})")

    def _plugin_toggle_clicked(self) -> None:
        pl = self._plugin_current()
        if not pl:
            if hasattr(self, "plugins_detail"):
                self.plugins_detail.setText("Сначала выберите плагин в списке.")
            return
        new_state = not bool(pl.get("enabled", True))
        self.bus.send({"type": "skills.toggle", "name": pl.get("name"), "enabled": new_state})

    def _plugin_install_clicked(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку плагина (с plugin.json или SKILL.md)")
        if d:
            self.bus.send({"type": "skills.install", "path": d})

    def _plugin_uninstall_clicked(self) -> None:
        pl = self._plugin_current()
        if not pl:
            if hasattr(self, "plugins_detail"):
                self.plugins_detail.setText("Сначала выберите плагин для удаления.")
            return
        self.bus.send({"type": "skills.uninstall", "name": pl.get("name")})

    def _load_system_skills(self) -> None:
        """Системные навыки SKILL.md — читаем реестр напрямую и раскладываем по категориям."""
        status_lbl = getattr(self, "system_skills_status", None) or self.skills_result
        try:
            from noah.skills import SkillRegistry
            reg = SkillRegistry()
            items = reg.list_skills()
            cats = reg.categories_summary()
            purps = reg.purposes_summary()
            try:
                self._fill_plugins(reg.list_plugins(), total=len(items))
            except Exception:
                pass
        except Exception as exc:
            self.system_skills_list.clear()
            self.system_skills_body.setVisible(False)
            if hasattr(self, "system_skills_body_scroll"):
                self.system_skills_body_scroll.setVisible(False)
            status_lbl.setText(f"Системные навыки недоступны: {exc}")
            return

        self._system_skills_cache = items
        if hasattr(self, "skills_sys_cat"):
            cur_cat = str(self.skills_sys_cat.currentData() or "")
            self.skills_sys_cat.blockSignals(True)
            self.skills_sys_cat.clear()
            self.skills_sys_cat.addItem(f"Все категории ({len(items)})", "")
            for c in cats:
                if int(c.get("count") or 0) > 0:
                    self.skills_sys_cat.addItem(
                        f"{c.get('icon', '')} {c['label']} ({c['count']})".strip(),
                        c["id"],
                    )
            idx_c = self.skills_sys_cat.findData(cur_cat)
            self.skills_sys_cat.setCurrentIndex(idx_c if idx_c >= 0 else 0)
            self.skills_sys_cat.blockSignals(False)
            _fit_combo_popup(self.skills_sys_cat, min_width=190)

        if hasattr(self, "skills_sys_purpose"):
            cur_p = str(self.skills_sys_purpose.currentData() or "")
            self.skills_sys_purpose.blockSignals(True)
            self.skills_sys_purpose.clear()
            self.skills_sys_purpose.addItem("Все назначения", "")
            for p in purps:
                if int(p.get("count") or 0) > 0:
                    self.skills_sys_purpose.addItem(f"{p['label']} ({p['count']})", p["id"])
            idx_p = self.skills_sys_purpose.findData(cur_p)
            self.skills_sys_purpose.setCurrentIndex(idx_p if idx_p >= 0 else 0)
            self.skills_sys_purpose.blockSignals(False)
            _fit_combo_popup(self.skills_sys_purpose, min_width=240)

        if hasattr(self, "skills_sys_sort"):
            _fit_combo_popup(self.skills_sys_sort, min_width=210)

        self._apply_system_skills_filter()

    def _apply_system_skills_filter(self, *_args) -> None:
        status_lbl = getattr(self, "system_skills_status", None) or self.skills_result
        items = list(getattr(self, "_system_skills_cache", []) or [])
        cat = str(self.skills_sys_cat.currentData() or "") if hasattr(self, "skills_sys_cat") else ""
        purp = str(self.skills_sys_purpose.currentData() or "") if hasattr(self, "skills_sys_purpose") else ""
        q = self.skills_sys_search.text().strip().lower() if hasattr(self, "skills_sys_search") else ""
        sort_by = str(self.skills_sys_sort.currentData() or "category") if hasattr(self, "skills_sys_sort") else "category"

        filtered = []
        for s in items:
            if cat and s.get("category") != cat:
                continue
            if purp and s.get("purpose") != purp:
                continue
            if q:
                hay = " ".join(
                    str(s.get(k) or "") for k in ("name", "title", "description", "category_label", "purpose_label")
                ).lower()
                if q not in hay:
                    continue
            filtered.append(s)

        if sort_by == "title":
            filtered.sort(key=lambda s: str(s.get("title") or s.get("name") or "").lower())
        elif sort_by == "purpose":
            filtered.sort(key=lambda s: (str(s.get("purpose_label") or ""), str(s.get("title") or s.get("name") or "").lower()))
        else:
            try:
                from noah.skills import SKILL_CATEGORIES
                order = {row[0]: i for i, row in enumerate(SKILL_CATEGORIES)}
            except Exception:
                order = {}
            filtered.sort(key=lambda s: (
                order.get(str(s.get("category") or ""), 99),
                str(s.get("title") or s.get("name") or "").lower(),
            ))

        self.system_skills_list.clear()
        last_cat = None
        grouped = (sort_by == "category" and not cat and len(filtered) > 0)
        for s in filtered:
            if grouped and s.get("category") != last_cat:
                last_cat = s.get("category")
                cat_cnt = sum(1 for x in filtered if x.get("category") == last_cat)
                hdr = QListWidgetItem(
                    f"── {s.get('category_icon', '📁')} {str(s.get('category_label') or last_cat).upper()} ({cat_cnt}) ──"
                )
                hdr.setFlags(Qt.NoItemFlags)
                hdr.setData(Qt.UserRole, "")
                self.system_skills_list.addItem(hdr)
            _title = str(s.get("title") or s.get("name", "?"))
            _desc = str(s.get("description", "") or "")
            _cat_badge = f"{s.get('category_icon', '📘')} {s.get('category_label', '')}".strip()
            _purp_badge = str(s.get("purpose_label") or "")
            _meta = f"[{_cat_badge} · {_purp_badge}]" if (_cat_badge and _purp_badge) else ""
            it = QListWidgetItem(f"{s.get('category_icon', '📘')}  {_title}   {_meta}\n     {_desc}")
            it.setData(Qt.UserRole, s.get("name"))
            it.setToolTip(f"{s.get('name', '')} · {_cat_badge} · {_purp_badge}\n{_desc}")
            self.system_skills_list.addItem(it)

        if not items:
            status_lbl.setText("Системных навыков (SKILL.md) нет.")
        elif not filtered:
            status_lbl.setText("По выбранным фильтрам навыки не найдены. Сбросьте поиск или категорию.")
        else:
            status_lbl.setText(
                f"Показано системных навыков (SKILL.md): {len(filtered)} из {len(items)}. "
                "Кликните по навыку, чтобы открыть инструкции."
            )

    def _show_system_skill(self) -> None:
        it = self.system_skills_list.currentItem()
        if it is None:
            return
        name = str(it.data(Qt.UserRole) or "").strip()
        if not name:
            return
        try:
            from noah.skills import SkillRegistry
            reg = SkillRegistry()
            sk = reg.get_skill(name)
        except Exception as exc:
            self.system_skills_body.setText(f"Ошибка: {exc}")
            self.system_skills_body.setVisible(True)
            if hasattr(self, "system_skills_body_scroll"):
                self.system_skills_body_scroll.setVisible(True)
            return
        if not sk:
            self.system_skills_body.setText(f"Навык «{name}» не найден.")
            self.system_skills_body.setVisible(True)
            if hasattr(self, "system_skills_body_scroll"):
                self.system_skills_body_scroll.setVisible(True)
            return
        _title = str(sk.get("title") or sk["name"])
        _cat = str(sk.get("category_label") or "")
        _purp = str(sk.get("purpose_label") or "")
        self.system_skills_body.setText(
            f"{_title} ({sk['name']})\n"
            + (f"Категория: {_cat} · Назначение: {_purp}\n" if _cat or _purp else "")
            + f"{sk['description']}\n\n"
            + f"Инструкции:\n{sk['body']}"
        )
        self.system_skills_body.setVisible(True)
        if hasattr(self, "system_skills_body_scroll"):
            self.system_skills_body_scroll.setVisible(True)

    # ================================================== v0.9.0 ПРОЕКТЫ
    def _projects_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Проекты")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Раздел для разработчиков: добавьте папки с кодом или рабочие каталоги — "
                     "и открывайте их одной кнопкой или фразой «открой проект Имя». Ной открывает "
                     "папку мгновенно, без обхода диска. Также работают «мои проекты» в чате.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Мои проекты"))
        self.projects_list = QListWidget()
        self.projects_list.itemDoubleClicked.connect(lambda _it: self._project_open())
        cv.addWidget(self.projects_list, 1)
        row = QHBoxLayout()
        b_open = QPushButton("📂 Открыть папку")
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(self._project_open)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._project_delete)
        row.addWidget(b_open)
        row.addWidget(b_del)
        row.addStretch(1)
        cv.addLayout(row)
        v.addWidget(card, 1)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self.pr_name = QLineEdit()
        self.pr_name.setPlaceholderText("Имя проекта (например, «Ной»)")
        prow = QHBoxLayout()
        self.pr_path = QLineEdit()
        self.pr_path.setPlaceholderText("Путь к папке: C:\\projects\\noah")
        b_pick = QPushButton("Выбрать…")
        b_pick.setObjectName("ghost")
        b_pick.setCursor(Qt.PointingHandCursor)
        b_pick.clicked.connect(self._project_pick)
        prow.addWidget(self.pr_path, 1)
        prow.addWidget(b_pick)
        self.pr_note = QLineEdit()
        self.pr_note.setPlaceholderText("Заметка (необязательно)")
        fv.addRow("Имя:", self.pr_name)
        fv.addRow("Путь:", prow)
        fv.addRow("Заметка:", self.pr_note)
        row2 = QHBoxLayout()
        b_add = QPushButton("Добавить проект")
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._project_add_clicked)
        row2.addWidget(b_add)
        row2.addStretch(1)
        fv.addRow(row2)
        v.addWidget(form)
        self.projects_result = QLabel("")
        self.projects_result.setObjectName("pageSub")
        self.projects_result.setWordWrap(True)
        v.addWidget(self.projects_result)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _fill_projects(self, items: list[dict]) -> None:
        self._projects_cache = items
        self.projects_list.clear()
        for p in items:
            exists = "✓" if Path(str(p.get("path", ""))).exists() else "?"
            it = QListWidgetItem(f"  {p.get('name', '?')}  —  {p.get('path', '')}  [{exists}]")
            _ic = _qicon("folder")
            if _ic is not None:
                it.setIcon(_ic)
            it.setData(Qt.UserRole, p.get("id"))
            it.setToolTip(str(p.get("note") or ""))
            self.projects_list.addItem(it)
        if not items:
            self.projects_result.setText("Проектов нет — добавьте первый ниже.")
        else:
            self.projects_result.setText(
                f"Проектов: {len(items)}. [✓] папка на месте, [?] путь не найден. "
                "Двойной щелчок — открыть.")

    def _project_pick(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка проекта")
        if d:
            self.pr_path.setText(d)
            if not self.pr_name.text().strip():
                self.pr_name.setText(Path(d).name)

    def _project_add_clicked(self) -> None:
        name = self.pr_name.text().strip()
        path = self.pr_path.text().strip()
        if not name or not path:
            self.projects_result.setText("Нужны имя проекта и путь к папке.")
            return
        self.bus.send({"type": "projects.add", "name": name, "path": path,
                       "note": self.pr_note.text().strip()})
        self.pr_name.clear()
        self.pr_path.clear()
        self.pr_note.clear()
        self.projects_result.setText(f"Проект «{name}» отправлен.")

    def _project_current(self) -> dict | None:
        it = self.projects_list.currentItem()
        if it is None:
            return None
        pid = int(it.data(Qt.UserRole) or 0)
        return next((p for p in self._projects_cache if int(p.get("id", 0)) == pid), None)

    def _project_open(self) -> None:
        p = self._project_current()
        if p:
            self.bus.send({"type": "projects.open", "id": p.get("id")})

    def _project_delete(self) -> None:
        p = self._project_current()
        if p:
            self.bus.send({"type": "projects.delete", "id": p.get("id")})

    # ================================================== v0.9.1 ФАЙЛЫ (проводник)
    def _files_page(self) -> QWidget:
        """Проводник как в Кире: один раздел — и ВЕСЬ компьютер видно сразу.

        Слева — быстрый поиск по индексу, справа — живое дерево всей системы:
        диски, папки, файлы. Открывается мгновенно (модель подгружает папки
        в фоне), двойной щелчок открывает файл системной программой.
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 16)
        v.setSpacing(10)
        cap = QLabel("Проводник — весь компьютер в одном разделе")
        cap.setObjectName("page")
        cap.setWordWrap(True)
        v.addWidget(cap)

        # ---------- быстрые папки: один щелчок — и вы на месте ----------
        # v0.9.3: FlowLayout — чипы переносятся на новую строку на узком
        # окне (раньше 7 чипов в один ряд требовали ~1090px и обрезались)
        chips = FlowLayout(spacing=6)
        chips.addWidget(self._card_title("быстрый переход"))
        self._fs_chips: list[QPushButton] = []
        quick = [
            ("🖥 Всё", ""), ("📄 Рабочий стол", "Desktop"),
            ("⬇ Загрузки", "Downloads"), ("📄 Документы", "Documents"),
            ("🖼 Картинки", "Pictures"), ("🎵 Музыка", "Music"),
            ("🎬 Видео", "Videos"),
        ]
        for label, kind in quick:
            b = QPushButton(label)
            b.setObjectName("miniGhost")
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(30)
            b.clicked.connect(lambda _=False, k=kind: self._fs_goto(k))
            chips.addWidget(b)
            self._fs_chips.append(b)
        v.addLayout(chips)

        # ---------- сплиттер: поиск слева, дерево системы справа ----------
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(6)
        split.setChildrenCollapsible(False)

        # левая колонка: индексный поиск
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        self.files_search = QLineEdit()
        self.files_search.setPlaceholderText(
            "Поиск по индексу: «отчёт», «паспорт»… Enter")
        self.files_search.setFixedHeight(38)
        self.files_search.setClearButtonEnabled(True)
        self.files_search.returnPressed.connect(self._files_search_clicked)
        lv.addWidget(self.files_search)
        self.files_list = QListWidget()
        self.files_list.setWordWrap(True)
        self.files_list.setTextElideMode(Qt.ElideNone)
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.files_list.itemDoubleClicked.connect(lambda _it: self._files_open(False))
        lv.addWidget(self.files_list, 1)
        lrow = FlowLayout(spacing=6)
        b_open = QPushButton("Открыть")
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(lambda: self._files_open(False))
        b_show = QPushButton("В папке")
        b_show.setObjectName("ghost")
        b_show.setCursor(Qt.PointingHandCursor)
        b_show.clicked.connect(lambda: self._files_open(True))
        b_rescan = QPushButton("⟳ Индекс")
        b_rescan.setObjectName("ghost")
        b_rescan.setCursor(Qt.PointingHandCursor)
        b_rescan.setToolTip("Пересканировать папки (Рабочий стол, Загрузки, Документы, "
                            "Игры и ваши папки). Всё локально, в фоне, без нагрузки.")
        b_rescan.clicked.connect(self._files_rescan_clicked)
        lrow.addWidget(b_open)
        lrow.addWidget(b_show)
        lrow.addWidget(b_rescan)
        lv.addLayout(lrow)
        self.files_result = QLabel("")
        self.files_result.setObjectName("pageSub")
        self.files_result.setWordWrap(True)
        lv.addWidget(self.files_result)
        # v0.9.3: минимальные ширины снижены (260/310 вместо 280/380) —
        # сплиттер помещается даже в минимальное окно 860px, ничего не обрезается
        left.setMinimumWidth(260)

        # правая колонка: живое дерево файловой системы
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        arow = QHBoxLayout()
        b_up = QPushButton("↑  Вверх")
        b_up.setObjectName("miniGhost")
        b_up.setCursor(Qt.PointingHandCursor)
        b_up.setFixedHeight(38)
        b_up.clicked.connect(self._fs_up)
        arow.addWidget(b_up)
        self.fs_address = QLineEdit()
        self.fs_address.setPlaceholderText(
            "Путь — например C:\\Users — Enter, чтобы перейти")
        self.fs_address.setFixedHeight(38)
        self.fs_address.returnPressed.connect(self._fs_go_address)
        arow.addWidget(self.fs_address, 1)
        rv.addLayout(arow)
        self.fs_model = QFileSystemModel(self)
        self.fs_model.setRootPath("")
        # показываем всё, включая скрытые системные — как обычный проводник
        self.fs_model.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot
                                | QDir.System | QDir.Drives)
        self.fs_tree = QTreeView()
        self.fs_tree.setModel(self.fs_model)
        self.fs_tree.setHeaderHidden(False)
        self.fs_tree.setAlternatingRowColors(True)
        self.fs_tree.setAnimated(True)
        self.fs_tree.setSortingEnabled(True)
        self.fs_tree.sortByColumn(0, Qt.AscendingOrder)
        self.fs_tree.header().resizeSection(0, 260)
        self.fs_tree.header().setStretchLastSection(True)
        self.fs_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.fs_tree.clicked.connect(self._fs_tree_clicked)
        self.fs_tree.doubleClicked.connect(self._fs_tree_double)
        rv.addWidget(self.fs_tree, 1)
        right.setMinimumWidth(310)

        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([380, 600])
        v.addWidget(split, 1)

        self.files_status_label = QLabel("Индекс подключается…")
        self.files_status_label.setObjectName("pageSub")
        self.files_status_label.setWordWrap(True)
        v.addWidget(self.files_status_label)

        # стартовая точка: «Всё» (диски) — как просил хозяин, вся система сразу
        QTimer.singleShot(0, lambda: self._fs_goto(""))
        return w

    # ------------------------------------------------------------ проводник
    def _fs_set_root(self, path: str, expand: bool = True) -> None:
        """Перейти в папку: дерево, адресная строка, раскрытие."""
        p = Path(path) if path else None
        if p is not None and not p.exists():
            self.files_result.setText(f"Папки нет на диске: {path}")
            return
        idx = self.fs_model.setRootPath(str(p) if p else "")
        self.fs_tree.setRootIndex(idx)
        self.fs_address.setText(str(p) if p else "")
        if p is not None and expand:
            self.fs_tree.expand(idx)
            self.fs_tree.scrollTo(idx, QTreeView.PositionAtTop)

    def _fs_quick_dir(self, kind: str) -> str:
        """Системная папка по короткому имени (Рабочий стол, Загрузки…)."""
        mp = {
            "Desktop": QStandardPaths.DesktopLocation,
            "Downloads": QStandardPaths.DownloadLocation,
            "Documents": QStandardPaths.DocumentsLocation,
            "Pictures": QStandardPaths.PicturesLocation,
            "Music": QStandardPaths.MusicLocation,
            "Videos": QStandardPaths.MoviesLocation,
        }
        if kind in mp:
            return QStandardPaths.writableLocation(mp[kind])
        return ""

    def _fs_goto(self, kind: str) -> None:
        """Чип быстрого перехода. "" = «Всё» — диски и корни системы."""
        self._fs_set_root(self._fs_quick_dir(kind) if kind else "")

    def _fs_up(self) -> None:
        cur = self.fs_address.text().strip()
        if not cur:
            return
        p = Path(cur).parent
        self._fs_set_root(str(p) if str(p) != cur else "")

    def _fs_go_address(self) -> None:
        t = self.fs_address.text().strip().strip('"')
        if t:
            self._fs_set_root(t)

    def _fs_tree_clicked(self, idx) -> None:
        self.fs_address.setText(self.fs_model.filePath(idx))

    def _fs_tree_double(self, idx) -> None:
        """Двойной щелчок: папка раскрывается сама, файл — открываем."""
        try:
            if self.fs_model.isDir(idx):
                self._fs_set_root(self.fs_model.filePath(idx))
            else:
                self.bus.send({"type": "files.open",
                               "path": self.fs_model.filePath(idx)})
        except Exception:
            pass

    # ------------------------------------------------------------ поиск по индексу
    def _files_rescan_clicked(self) -> None:
        self.files_result.setText("Обновляю файловый индекс в фоне…")
        if hasattr(self, "_files_status") and isinstance(self._files_status, dict):
            self._files_status["scanning"] = True
            self._update_files_status()
        self.bus.send({"type": "files.rescan"})

    def _files_search_clicked(self) -> None:
        q = self.files_search.text().strip()
        self._smart_tried = False          # новый запрос — умный догон снова доступен
        if q:
            self.bus.send({"type": "files.search", "query": q,
                           "current_dir": self.fs_address.text().strip()})

    def _fill_files(self, items: list[dict], status: dict | None = None,
                    smart: bool = False, smart_query: str = "") -> None:
        self._files_cache = items
        if status:
            self._files_status = status
        self._update_files_status()
        self.files_list.clear()
        for f in items:
            size = f.get("size") or 0
            human = (f"{size / (2**20):.1f} МБ" if size > 2**20
                     else f"{size / 1024:.0f} КБ" if size > 1024 else f"{size} Б")
            it = QListWidgetItem(f"📄  {f.get('name', '?')}   —   {f.get('dir', '')}   ({human})")
            it.setData(Qt.UserRole, f.get("path"))
            self.files_list.addItem(it)
        q = self.files_search.text().strip()
        if smart and smart_query:
            if items:
                self.files_result.setText(
                    f"Мозг подсказал вариант «{smart_query}» — нашлось: {len(items)}. "
                    "Двойной щелчок — открыть.")
            else:
                self.files_result.setText(
                    "Даже мозг не нашёл похожего имени. Уточните запрос или «⟳ Индекс», "
                    "если файл появился недавно.")
        elif not items and q:
            # v0.9.2: пусто? Мозг (локальный или облачный) подсказывает,
            # как ещё мог называться файл — транслит, перевод, синонимы.
            if not getattr(self, "_smart_tried", False):
                self._smart_tried = True
                self.files_result.setText("Точного имени нет — думаю с мозгом, как ещё мог "
                                          "называться файл…")
                self.bus.send({"type": "files.smart_search", "query": q,
                               "current_dir": self.fs_address.text().strip()})
            else:
                self.files_result.setText("Ничего не нашлось. Уточните имя или обновите индекс.")
        elif items:
            self.files_result.setText(f"Найдено: {len(items)}. Двойной щелчок — открыть.")

    def _update_files_status(self) -> None:
        st = self._files_status or {}
        n = int(st.get("files", 0))
        scan = "идёт сканирование…" if st.get("scanning") else "индекс готов"
        self.files_status_label.setText(
            f"В индексе: {n} файлов · {scan}. Поиск слева отвечает мгновенно, локальный "
            "мозг не тратится. В чате тоже работает: «найди файл отчёт», "
            "«открой файл договор».")

    def _files_open(self, show_dir: bool) -> None:
        it = self.files_list.currentItem()
        if it is None:
            return
        path = str(it.data(Qt.UserRole) or "")
        if not path:
            return
        if show_dir:
            self.bus.send({"type": "files.open", "path": str(Path(path).parent)})
        else:
            self.bus.send({"type": "files.open", "path": path})

    # ================================================================== ТРЕЙ
    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        self.tray.setToolTip(f"{APP_NAME} — живой ассистент")
        menu = QMenu()
        act_open = menu.addAction("Открыть панель")
        act_open.triggered.connect(self._raise_panel)
        self.act_avatar = menu.addAction("Эмблема: показывать")
        self.act_avatar.setCheckable(True)
        self.act_avatar.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
        self.act_avatar.toggled.connect(self._toggle_avatar_from_tray)
        self.act_island = menu.addAction("Островок сверху: показывать")
        self.act_island.setCheckable(True)
        self.act_island.setChecked(bool(self.cfg.get("ui", {}).get("island_enabled", True)))
        self.act_island.toggled.connect(self._toggle_island_from_tray)
        menu.addSeparator()
        act_quit = menu.addAction("Выход")
        act_quit.triggered.connect(self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self._raise_panel()

    def _toggle_avatar_from_tray(self, show: bool) -> None:
        self.cb_avatar.setChecked(show)

    def _toggle_island_from_tray(self, show: bool) -> None:
        val = bool(show)
        if hasattr(self, "cb_island"):
            self.cb_island.blockSignals(True)
            self.cb_island.setChecked(val)
            self.cb_island.blockSignals(False)
        self._show_island(val)
        self._on_island_settings_changed({"island_enabled": val})

    def _on_clip(self) -> None:
        """Новое копирование (Ctrl+C) — событие с лёгким debounce против гонок OpenClipboard."""
        try:
            if not self.cfg.get("ui", {}).get("clip_history", True):
                return
            if self._clip is None:
                return
            deb = getattr(self, "_clip_debounce", None)
            if deb is not None:
                deb.start()
                return
            self._flush_clip_event()
        except Exception:
            pass

    def _flush_clip_event(self) -> None:
        """Прочитать текстовый буфер после отпускания OpenClipboard сторонним приложением."""
        try:
            if not self.cfg.get("ui", {}).get("clip_history", True):
                return
            if self._clip is None:
                return
            md = self._clip.mimeData() if hasattr(self._clip, "mimeData") else None
            if md is not None and hasattr(md, "hasText") and not md.hasText():
                return
            text = self._clip.text()
            if text and text != self._clip_last:
                self._clip_last = text
                self.bus.send({"type": "clip.copied", "text": text})
                if self.island is not None and hasattr(self.island.model, "prepend_clipboard_text"):
                    self.island.model.prepend_clipboard_text(text)
                    self.island.refresh_display()
        except Exception:
            pass

    def _toast(self, title: str, text: str, msecs: int = 8000) -> None:
        if self.tray is not None:
            self.tray.showMessage(title, text, QSystemTrayIcon.Information, msecs)

    # ================================================== БАННЕР УВЕДОМЛЕНИЙ (v0.8.0)
    def _build_banner(self) -> None:
        """Плавающая плашка в углу окна: уведомление видно, даже если
        Windows скрыл сообщение в трее (раньше напоминание «просто пропало»)."""
        b = QFrame(self)
        b.setStyleSheet(
            f"QFrame {{ background: {BG2}; border: 1px solid {BORDER_STRONG}; "
            f"border-radius: 12px; }}")
        bv = QVBoxLayout(b)
        bv.setContentsMargins(14, 10, 14, 12)
        bv.setSpacing(4)
        self._banner_title = QLabel("Ной")
        self._banner_title.setStyleSheet(
            "font-weight: 700; font-size: 14px; color: #ffffff; background: transparent; border: none;")
        self._banner_text = QLabel("")
        self._banner_text.setWordWrap(True)
        self._banner_text.setStyleSheet(
            f"color: {TEXT1}; font-size: 13px; background: transparent; border: none;")
        bv.addWidget(self._banner_title)
        bv.addWidget(self._banner_text)
        self._banner = b
        b.hide()
        self._banner_timer = QTimer(self)
        self._banner_timer.setSingleShot(True)
        self._banner_timer.timeout.connect(b.hide)

    def _show_banner(self, title: str, text: str, msecs: int = 12000) -> None:
        if self._banner is None:
            return
        self._banner_title.setText(title)
        self._banner_text.setText(text)
        w = min(430, max(300, self.width() - 90))
        self._banner.resize(w, self._banner.sizeHint().height())
        self._banner.move(self._banner_x(w), self._banner_y())
        self._banner.show()
        self._banner.raise_()
        self._banner_timer.start(msecs)

    def _banner_x(self, w: int | None = None) -> int:
        """X баннера: при узком окне уходим влево от сайдбара-иконок."""
        w = w if w is not None else (self._banner.width() if self._banner else 300)
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) else 0
        return max(side + 8, self.width() - w - 18)

    def _banner_y(self) -> int:
        return self.titlebar.height() + 12

    # ================================================================== ЧАТ
    @staticmethod
    def _esc(text: str) -> str:
        raw = str(text or "")
        # Open-WebUI UX: стильное отображение тройных code-блоков ```lang ... ``` + инлайн-код + жирный
        def _fmt_inline(seg: str) -> str:
            out: list[str] = []
            for idx_p, chunk in enumerate(re.split(r"(`[^`\n]+`)", seg)):
                if idx_p % 2 == 1 and len(chunk) >= 2:
                    code_txt = html.escape(chunk[1:-1])
                    out.append(
                        f'<code style="background:#0c192c;color:#67e8f9;'
                        f'border:1px solid rgba(56,189,248,0.22);border-radius:4px;'
                        f'padding:1px 5px;font-family:Consolas,monospace;font-size:12px;">'
                        f'{code_txt}</code>'
                    )
                else:
                    esc = html.escape(chunk)
                    esc = re.sub(
                        r"\*\*([^*\n]{1,160}?)\*\*",
                        r'<b style="color:#ffffff;">\1</b>',
                        esc,
                    )
                    out.append(esc.replace("\n", "<br>"))
            return "".join(out)

        parts: list[str] = []
        pos = 0
        for m in re.finditer(r"```([a-zA-Z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*?)```", raw):
            if m.start() > pos:
                parts.append(_fmt_inline(raw[pos:m.start()]))
            lang = html.escape(m.group(1) or "code")
            code_body = html.escape(m.group(2).rstrip())
            parts.append(
                f'<div style="margin:7px 0;background:#070b12;border:1px solid rgba(56,189,248,0.22);'
                f'border-radius:10px;padding:9px 11px;">'
                f'<div style="color:#7dd3fc;font-size:10px;font-weight:700;letter-spacing:0.6px;margin-bottom:4px;">{lang}</div>'
                f'<pre style="margin:0;white-space:pre-wrap;font-family:Consolas,monospace;'
                f'font-size:12px;color:#e2e8f0;">{code_body}</pre></div>'
            )
            pos = m.end()
        if pos < len(raw):
            parts.append(_fmt_inline(raw[pos:]))
        return "".join(parts)

    @staticmethod
    def _hhmm(ts: float | None) -> str:
        # v0.30.1: если ts не передан (живые сообщения в чате) — берём
        # ОСНОВНОЕ ВРЕМЯ, а не 0.0. Раньше в пропущенных ts доставалось
        # time.localtime(0.0) = 00:00 для EVERY сообщения в диалоге.
        t = ts if ts is not None else time.time()
        return time.strftime("%H:%M", time.localtime(t))

    def _bubble_html(self, who: str, text: str, brain: str = "",
                     ts: float | None = None, trace: dict | None = None,
                     trace_id: str = "", cards: list[dict] | None = None) -> str:
        t = self._hhmm(ts)
        vw = 600
        if hasattr(self, "chat_view") and self.chat_view is not None:
            try:
                vw = int(self.chat_view.viewport().width() or self.chat_view.width() or 600)
            except Exception:
                vw = 600
        side_gap = 12 if vw < 420 else 36
        if who == "user":
            meta = f'<span style="color:#bae6fd;font-size:11px;font-weight:700;">Вы · {t}</span>'
            body = (f'<div style="margin:7px 4px 7px {side_gap}px; padding:12px 16px; '
                    f'background-color:#0c233a; '
                    f'border:1px solid rgba(56,189,248,0.40); '
                    f'border-radius:16px 16px 4px 16px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}</div>')
        elif who == "stream":
            # живой ответ: текст появляется по мере генерации (v0.8.0)
            meta = (f'<span style="color:#38bdf8;font-size:11px;font-weight:600;">Ной · {t} · печатает…</span>')
            body = (f'<div style="margin:7px {side_gap}px 7px 4px; padding:12px 16px; '
                    f'background-color:#0b1322; '
                    f'border:1px solid rgba(6,182,212,0.32); border-left:3px solid {ACCENT}; '
                    f'border-radius:16px 16px 16px 4px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}<span style="color:{ACCENT_TEXT};"> ▍</span></div>')
        else:
            meta_extra = f" · {html.escape(brain)}" if brain else ""
            meta = f'<span style="color:{TEXT2};font-size:11px;font-weight:600;">Ной · {t}{meta_extra}</span>'
            trace_html = ""
            cards_html = ""
            try:
                from noah.chat_cards import (
                    build_thought_timeline,
                    extract_smart_cards,
                    render_smart_cards_html,
                    render_thought_timeline_html,
                )
                if trace_id and isinstance(trace, dict):
                    tl = build_thought_timeline(trace, trace_id)
                    if tl:
                        expanded = trace_id in getattr(self, "_expanded_traces", set())
                        trace_html = render_thought_timeline_html(tl, expanded=expanded)
                use_cards = cards if cards is not None else extract_smart_cards(text, trace)
                if use_cards:
                    cards_html = render_smart_cards_html(use_cards)
            except Exception:
                pass
            body = (f'<div style="margin:7px {side_gap}px 7px 4px; padding:12px 16px; '
                    f'background-color:#0b1322; '
                    f'border:1px solid rgba(56,189,248,0.20); border-left:3px solid {ACCENT_2}; '
                    f'border-radius:16px 16px 16px 4px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}{trace_html}{cards_html}</div>')
        return body

    def _rebuild_chat_bubbles(self) -> None:
        self._bubbles = [
            self._bubble_html(
                rec["who"],
                rec["text"],
                rec.get("brain", ""),
                rec.get("ts"),
                trace=rec.get("trace"),
                trace_id=rec.get("trace_id", ""),
                cards=rec.get("cards"),
            )
            for rec in getattr(self, "_chat_records", [])
        ]

    def _on_chat_anchor_clicked(self, url: QUrl) -> None:
        try:
            scheme = str(url.scheme() or "").lower()
            host = str(url.host() or "").lower()
            try:
                path = str(url.path(QUrl.FullyEncoded) or "").lstrip("/")
            except Exception:
                path = str(url.path() or "").lstrip("/")
            if scheme == "noah":
                if host == "trace" and path:
                    exp = getattr(self, "_expanded_traces", set())
                    if path in exp:
                        exp.remove(path)
                    else:
                        exp.add(path)
                    self._expanded_traces = exp
                    self._rebuild_chat_bubbles()
                    self._flush_chat()
                    return
                if host == "nav":
                    page_map = {
                        "home": getattr(self, "PAGE_HOME", 0),
                        "chat": getattr(self, "PAGE_CHAT", 1),
                        "remind": getattr(self, "PAGE_REMIND", 2),
                        "memory": getattr(self, "PAGE_MEMORY", 3),
                        "actions": getattr(self, "PAGE_ACTIONS", 4),
                        "settings": getattr(self, "PAGE_SETTINGS", 5),
                        "mind": getattr(self, "PAGE_MIND", 12),
                        "studio": getattr(self, "PAGE_STUDIO", 13),
                        "appgen": getattr(self, "PAGE_APPGEN", 14),
                        "security": getattr(self, "PAGE_SECURITY", 16),
                        "automation": getattr(self, "PAGE_AUTOMATION", 17),
                        "avatar": getattr(self, "PAGE_AVATAR", 20),
                    }
                    if path in page_map and hasattr(self, "_switch_page"):
                        self._switch_page(int(page_map[path]))
                    return
                if host == "open" and path:
                    from urllib.parse import unquote as _unq
                    raw_p = _unq(path)
                    cand = Path(raw_p).expanduser()
                    if ".." in cand.parts:
                        return
                    if not cand.is_absolute():
                        from noah.paths import app_data_dir
                        cand = (BASE_DIR / raw_p) if (BASE_DIR / raw_p).exists() else (app_data_dir() / raw_p)
                    if cand.exists():
                        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cand.resolve())))
                    return
        except Exception as exc:
            log.debug("chat anchor click error: %s", exc)

    def _append_bubble(self, who: str, text: str, brain: str = "", ts: float | None = None,
                       trace: dict | None = None, cards: list[dict] | None = None) -> None:
        if not hasattr(self, "_chat_records"):
            self._chat_records = []
        trace_id = f"tr-{len(self._chat_records) + 1}-{int((ts or time.time()) * 100) % 100000}" if trace else ""
        rec = {
            "who": who,
            "text": text,
            "brain": brain,
            "ts": ts,
            "trace": trace,
            "trace_id": trace_id,
            "cards": cards,
        }
        self._chat_records.append(rec)
        self._bubbles.append(
            self._bubble_html(who, text, brain, ts, trace=trace, trace_id=trace_id, cards=cards)
        )
        self._flush_chat()

    def _flush_chat(self) -> None:
        parts = list(self._bubbles)
        if self._stream_text is not None:
            parts.append(self._bubble_html("stream", self._stream_text or "…"))
        if parts:
            self.chat_view.setHtml("".join(parts))
        else:
            self.chat_view.clear()
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _flush_chat_now(self) -> None:
        """v0.30.4: throttled flush — обнуляем флаг, собираем HTML.
        Вызывается QTimer.singleShot из _on_bus при потоковом дельте.
        """
        self._flush_pending = False
        self._flush_chat()

    def _clear_chat(self) -> None:
        self._bubbles = []
        self._chat_records = []
        self._expanded_traces = set()
        self._stream_text = None
        self._await_stream = False
        self._active_chat_rid = ""
        self._last_user_prompt = ""
        self._regen_answers = []
        self._regen_variant_num = 1
        self._voice_stream_active = False
        self._voice_stream_pos = 0
        self._voice_stream_spoken = False
        self._flush_pending = False
        self.chat_view.clear()
        self._set_chat_followups([])
        self._last_artifact_raw = ""
        if hasattr(self, "artifact_view") and self.artifact_view is not None:
            self.artifact_view.clear()
        if hasattr(self, "artifact_panel") and self.artifact_panel is not None:
            self.artifact_panel.setVisible(False)

    def _attach_files_clicked(self) -> None:
        try:
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Прикрепить файлы к сообщению",
                str(Path.home()),
                "Поддерживаемые (*.png *.jpg *.jpeg *.webp *.bmp *.txt *.md *.pdf *.docx *.xlsx *.pptx *.csv *.json *.py *.js *.log);;Все файлы (*)",
            )
        except Exception:
            paths = []
        if paths:
            self._add_attachments(paths)

    def _add_attachments(self, paths: list[str]) -> None:
        existing = {a.get("path") for a in self._pending_attachments}
        for raw in paths:
            p_str = str(raw or "").strip()
            if not p_str or p_str in existing:
                continue
            p = Path(p_str)
            if not p.is_file():
                continue
            self._pending_attachments.append({"path": str(p), "name": p.name})
            existing.add(str(p))
            if len(self._pending_attachments) >= 6:
                break
        self._refresh_attach_bar()

    def _clear_attachments(self) -> None:
        self._pending_attachments.clear()
        self._refresh_attach_bar()

    def _refresh_attach_bar(self) -> None:
        if not hasattr(self, "attach_bar"):
            return
        if not self._pending_attachments:
            self.attach_bar.setVisible(False)
            self.attach_lbl.setText("")
            return
        names = ", ".join(a.get("name", "файл") for a in self._pending_attachments)
        self.attach_lbl.setText(f"Прикреплено ({len(self._pending_attachments)}): {names}")
        self.attach_bar.setVisible(True)

    def _send(self, channel: str | None = None) -> None:
        text = self.input.text().strip()
        atts = list(getattr(self, "_pending_attachments", []) or [])
        if not text and not atts:
            return
        self.input.clear()
        self._clear_attachments()
        self._set_chat_followups([])
        req_text = text or "Проанализируй прикреплённые файлы."
        self._last_user_prompt = req_text
        self._regen_answers = []
        self._regen_variant_num = 1
        att_note = f"📎 {', '.join(a.get('name', 'файл') for a in atts)}" if atts else ""
        bubble_text = f"{text}\n[{att_note}]".strip() if (text and att_note) else (text or f"[{att_note}]")
        self._append_bubble("user", bubble_text, ts=time.time())
        rid = f"ui-{time.time_ns()}"
        self._active_chat_rid = rid
        self._stream_text = None
        self._await_stream = True
        self._voice_stream_active = (str(channel or "") == "voice")
        self._voice_stream_pos = 0
        self._voice_stream_spoken = False
        self._set_status("thinking", "отправлен запрос…")
        # v0.30.0: канал «voice» — ядро проставляет его в ответе, и панель
        # озвучивает ответ (рот). У руки/чата канала нет — только текст.
        msg: dict = {
            "type": "chat.user",
            "text": req_text,
            "rid": rid,
        }
        cur_sid = str(getattr(self, "_current_session", "") or "").strip()
        if cur_sid:
            msg["session"] = cur_sid
        if hasattr(self, "agent_mode_cb") and self.agent_mode_cb.isChecked():
            msg["agent_mode"] = True
        if atts:
            msg["attachments"] = atts
        if channel:
            msg["channel"] = channel
        self.bus.send(msg)
        self._switch_page(self.PAGE_CHAT)

    def _on_chat_model_picked(self, model_name: str) -> None:
        m = str(model_name or "").strip()
        if m:
            self.bus.send({"type": "chat.model_switch", "model": "" if m == "auto" else m})

    def _on_chat_unlimited_toggled(self, val: bool) -> None:
        self.bus.send({"type": "chat.model_switch", "unlimited": bool(val)})
        if hasattr(self, "mp_unlimited") and self.mp_unlimited.isChecked() != bool(val):
            self.mp_unlimited.blockSignals(True)
            self.mp_unlimited.setChecked(bool(val))
            self.mp_unlimited.blockSignals(False)

    def _on_mp_unlimited_toggled(self, val: bool) -> None:
        self.bus.send({"type": "mind_pro.action", "action": "unlimited_toggle", "unlimited": bool(val)})
        if hasattr(self, "chat_unlimited_cb") and self.chat_unlimited_cb.isChecked() != bool(val):
            self.chat_unlimited_cb.blockSignals(True)
            self.chat_unlimited_cb.setChecked(bool(val))
            self.chat_unlimited_cb.blockSignals(False)

    def _regen_last_prompt(self) -> None:
        q = str(getattr(self, "_last_user_prompt", "") or "").strip()
        if not q:
            self._toast(APP_NAME, "Сначала отправьте вопрос в чат.", 3000)
            return
        prev = list(getattr(self, "_regen_answers", []) or [])
        variant = max(2, len(prev) + 1)
        self._regen_variant_num = variant
        rid = f"regen-{time.time_ns()}"
        self._active_chat_rid = rid
        self._await_stream = True
        self._stream_text = None
        self._set_status("thinking", f"генерирую альтернативный вариант №{variant}…")
        pkt: dict = {
            "type": "chat.regen",
            "text": q,
            "previous_answers": prev[-4:],
            "variant": variant,
            "rid": rid,
            "agent_mode": bool(hasattr(self, "agent_mode_cb") and self.agent_mode_cb.isChecked()),
        }
        cur_sid = str(getattr(self, "_current_session", "") or "").strip()
        if cur_sid:
            pkt["session"] = cur_sid
        self.bus.send(pkt)

    def _relayout_chat_split(self) -> None:
        sp = getattr(self, "chat_split", None)
        ap = getattr(self, "artifact_panel", None)
        ap_vis = ap.isVisible() if (ap is not None and hasattr(ap, "isVisible")) else bool(getattr(ap, "visible", False))
        if sp is None or ap is None or not ap_vis:
            return
        sp_w = sp.width() if hasattr(sp, "width") else 0
        self_w = self.width() if hasattr(self, "width") else 0
        if not isinstance(sp_w, (int, float)) or not isinstance(self_w, (int, float)):
            return
        w = sp_w if sp_w > 0 else max(300, self_w - 480)
        want_ori = Qt.Vertical if w < 620 else Qt.Horizontal
        if sp.orientation() != want_ori:
            sp.setOrientation(want_ori)
            if want_ori == Qt.Vertical:
                sp.setSizes([320, 220])
            else:
                sp.setSizes([720, 320])
            if getattr(self, "_chat_records", None):
                self._rebuild_chat_bubbles()
                self._flush_chat()

    def _toggle_artifact_panel(self) -> None:
        if hasattr(self, "artifact_panel"):
            self.artifact_panel.setVisible(not self.artifact_panel.isVisible())
            self._relayout_chat_split()
            if getattr(self, "_chat_records", None):
                self._rebuild_chat_bubbles()
                self._flush_chat()

    def _quick_ask_prompt(self, prompt: str) -> None:
        """Отправить быстрый сценарий с Главной сразу в диалог."""
        q = str(prompt or "").strip()
        if not q or not hasattr(self, "input"):
            return
        self.input.setText(q)
        self._send()

    def _copy_last_reply(self) -> None:
        """Скопировать последний ответ Ноя в буфер обмена."""
        last_txt = ""
        for rec in reversed(getattr(self, "_chat_records", []) or []):
            if str(rec.get("who") or "") == "noah" and str(rec.get("text") or "").strip():
                last_txt = str(rec.get("text") or "").strip()
                break
        if not last_txt:
            self._toast(APP_NAME, "Ответов для копирования пока нет.", 2600)
            return
        try:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(last_txt)
            self._toast(APP_NAME, "Последний ответ Ноя скопирован.", 2600)
        except Exception as exc:
            log.debug("copy_last_reply error: %s", exc)

    def _set_chat_followups(self, items: list | None) -> None:
        """Показать или скрыть контекстные проактивные кнопки продолжения диалога."""
        if not hasattr(self, "chat_followups_bar") or not hasattr(self, "chat_followups_flow"):
            return
        for btn in getattr(self, "_followup_buttons", []) or []:
            try:
                btn.hide()
                btn.deleteLater()
            except Exception:
                pass
        self._followup_buttons = []
        while self.chat_followups_flow.count():
            it = self.chat_followups_flow.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.deleteLater()

        allowed = bool(((self.cfg.get("companion_life") or {}).get("proactive_chat_followups", True)))
        clean = [x for x in (items or []) if isinstance(x, dict) and x.get("label") and x.get("prompt")]
        if not allowed or not clean:
            self.chat_followups_bar.setVisible(False)
            return

        for entry in clean[:3]:
            lbl = str(entry["label"])[:28]
            pr = str(entry["prompt"])
            b = QPushButton(lbl)
            b.setObjectName("heroChipBtn")
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(pr[:180])
            b.clicked.connect(lambda _=False, prompt=pr: self._quick_ask_prompt(prompt))
            self.chat_followups_flow.addWidget(b)
            self._followup_buttons.append(b)
        self.chat_followups_bar.setVisible(True)

    def _apply_mood_state(self, mood_state: dict | None) -> None:
        """Синхронизировать живое настроение компаньона на Главной, Островке и Аватаре."""
        if not isinstance(mood_state, dict) or not mood_state:
            return
        self._mood_snapshot = dict(mood_state)
        mood = str(mood_state.get("mood") or "calm").strip().lower() or "calm"
        energy = int(mood_state.get("energy", 82) or 82)
        ru_mood = {
            "calm": "спокойное",
            "cheerful": "бодрое",
            "focused": "собранное",
            "empathetic": "бережное",
            "tired": "уставшее",
        }.get(mood, "спокойное")
        if hasattr(self, "proactive_mood_chip"):
            self.proactive_mood_chip.setText(f"настроение: {ru_mood} · {energy}%")
        for av_w in (self.avatar, getattr(self, "_avp_preview", None)):
            if av_w is not None and hasattr(av_w, "set_mood"):
                try:
                    av_w.set_mood(mood)
                except Exception:
                    pass
        if self.island is not None and hasattr(self.island.model, "set_mood"):
            try:
                self.island.model.set_mood(mood)
            except Exception:
                pass

    def _on_proactive_dnd_clicked(self) -> None:
        mins = 0 if getattr(self, "_proactive_dnd_active", False) else 60
        self.bus.send({"type": "companion_life.action", "action": "set_dnd", "minutes": mins})

    def _on_home_proactive_dismiss_clicked(self) -> None:
        ev = getattr(self, "_proactive_current_event", None) or {}
        kind = str(ev.get("kind") or "")
        self._proactive_current_event = None
        if hasattr(self, "proactive_act_btn"):
            self.proactive_act_btn.setVisible(False)
        if hasattr(self, "proactive_dismiss_btn"):
            self.proactive_dismiss_btn.setVisible(False)
        if hasattr(self, "proactive_hint_title"):
            self.proactive_hint_title.setText("Наблюдаю за обстановкой")
        if hasattr(self, "proactive_hint_lbl"):
            self.proactive_hint_lbl.setText("Понял, не отвлекаю. Если понадобится помощь — я всегда рядом.")
        if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
            try:
                self.avatar.clear_proactive_hint()
            except Exception:
                pass
        if hasattr(self, "proactive_dismiss_btn"):
            self.proactive_dismiss_btn.setVisible(False)
        if self.island is not None and hasattr(self.island, "model"):
            try:
                self.island.model.clear_proactive_event()
                self.island.refresh_display()
            except Exception:
                pass
        if kind:
            try:
                self.bus.send({"type": "companion_life.action", "action": "feedback", "kind": kind, "accepted": False})
            except Exception:
                pass

    def _apply_proactive_event(self, ev: dict | None, status: dict | None = None) -> None:
        """Обновить карточку «Проактивный Ной» на Главной по живому импульсу или статусу."""
        if not hasattr(self, "proactive_hint_title"):
            return
        if isinstance(status, dict):
            cnt = int(status.get("count_today", 0) or 0)
            lim = int(status.get("daily_limit", 6) or 6)
            if hasattr(self, "proactive_budget_chip"):
                self.proactive_budget_chip.setText(f"импульсы: {cnt}/{lim}")
            dnd_on = bool(status.get("dnd_active", False))
            self._proactive_dnd_active = dnd_on
            if hasattr(self, "proactive_dnd_btn"):
                if dnd_on:
                    mins = int(status.get("dnd_remaining_min", 0) or 0)
                    _sun_ic = _qicon("sun-up")
                    if _sun_ic is not None:
                        self.proactive_dnd_btn.setIcon(_sun_ic)
                        self.proactive_dnd_btn.setIconSize(QSize(13, 13))
                    self.proactive_dnd_btn.setText("Включить снова")
                    self.proactive_dnd_btn.setToolTip(f"Снять тихий режим (осталось ~{mins} мин)")
                else:
                    _moon_ic = _qicon("moon")
                    if _moon_ic is not None:
                        self.proactive_dnd_btn.setIcon(_moon_ic)
                        self.proactive_dnd_btn.setIconSize(QSize(13, 13))
                    self.proactive_dnd_btn.setText("Пауза 1ч")
                    self.proactive_dnd_btn.setToolTip("Включить бережный тихий режим (без фоновых подсказок) на 60 минут")
        if isinstance(ev, dict) and (ev.get("title") or ev.get("text")):
            self._proactive_current_event = dict(ev)
            self.proactive_hint_title.setText(str(ev.get("title") or "Совет Ноя"))
            self.proactive_hint_lbl.setText(str(ev.get("text") or ""))
            sact = ev.get("suggested_action") if isinstance(ev.get("suggested_action"), dict) else None
            if hasattr(self, "proactive_act_btn"):
                if sact and sact.get("label"):
                    self.proactive_act_btn.setText(f"✦ {str(sact['label'])[:22]}")
                    self.proactive_act_btn.setVisible(True)
                else:
                    self.proactive_act_btn.setVisible(False)
            if hasattr(self, "proactive_dismiss_btn"):
                self.proactive_dismiss_btn.setVisible(bool(ev.get("kind")))
            return
        if isinstance(status, dict):
            if status.get("dnd_active"):
                mins = int(status.get("dnd_remaining_min", 0) or 0)
                self.proactive_hint_title.setText("Тихий режим активен")
                self.proactive_hint_lbl.setText(f"Фоновые подсказки на паузе ещё ~{mins} мин. Можно нажать «Предложить сейчас» в любой момент.")
                if hasattr(self, "proactive_act_btn"):
                    self.proactive_act_btn.setVisible(False)
                if hasattr(self, "proactive_dismiss_btn"):
                    self.proactive_dismiss_btn.setVisible(False)
            elif status.get("quiet_now"):
                self.proactive_hint_title.setText("Ночные тихие часы")
                self.proactive_hint_lbl.setText("Не беспокою вас лишний раз до утра, но всегда на связи в чате.")
            elif isinstance(status.get("last_event"), dict) and status["last_event"].get("title"):
                last_ev = dict(status["last_event"])
                self._proactive_current_event = last_ev
                self.proactive_hint_title.setText(str(last_ev.get("title") or "Совет Ноя"))
                self.proactive_hint_lbl.setText(str(last_ev.get("text") or ""))
                sact = last_ev.get("suggested_action") if isinstance(last_ev.get("suggested_action"), dict) else None
                if hasattr(self, "proactive_act_btn"):
                    if sact and sact.get("label"):
                        self.proactive_act_btn.setText(f"✦ {str(sact['label'])[:22]}")
                        self.proactive_act_btn.setVisible(True)
                    else:
                        self.proactive_act_btn.setVisible(False)
                if hasattr(self, "proactive_dismiss_btn"):
                    self.proactive_dismiss_btn.setVisible(bool(last_ev.get("kind")))

    def _execute_proactive_action(self, action: dict | None) -> None:
        """Выполнить 1-клик действие из проактивного импульса и отправить положительный фидбэк."""
        if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
            try:
                self.avatar.clear_proactive_hint()
            except Exception:
                pass
        if not isinstance(action, dict) or not action:
            self._raise_panel()
            return
        kind = str(action.get("_kind") or (self._proactive_current_event or {}).get("kind") or "")
        if kind:
            try:
                self.bus.send({"type": "companion_life.action", "action": "feedback", "kind": kind, "accepted": True})
            except Exception:
                pass
        atype = str(action.get("action_type") or "").strip().lower()
        payload = action.get("payload") if isinstance(action.get("payload"), dict) else {}
        if atype == "chat_prompt" and payload.get("prompt"):
            self._raise_panel()
            self._quick_ask_prompt(str(payload["prompt"]))
            return
        if atype == "pomodoro_start":
            mins = int(payload.get("minutes", 25) or 25)
            lbl = str(payload.get("label") or "").strip()
            if not lbl:
                try:
                    from noah.ui.island import _island_pack
                    lbl = _island_pack(getattr(self, "_ui_lang", "ru"))["menu"]["focus_lbl"]
                except Exception:
                    lbl = "Фокус"
            if self.island is None and bool((self.cfg.get("ui") or {}).get("island_enabled", True)):
                self._show_island(True)
            if self.island is not None:
                self.island.model.start_pomodoro(minutes=mins, label=lbl)
                self.island.refresh_display()
            else:
                self.bus.send({
                    "type": "home.action",
                    "action": "timer_start",
                    "minutes": mins,
                    "label": lbl,
                })
            self._toast(APP_NAME, f"Фокус-таймер на {mins} мин запущен.", 3000)
            return
        if atype == "switch_page":
            p_key = str(payload.get("page") or "").strip().lower()
            page_map = {
                "home": getattr(self, "PAGE_HOME", 0),
                "chat": getattr(self, "PAGE_CHAT", 1),
                "remind": getattr(self, "PAGE_REMIND", 2),
                "memory": getattr(self, "PAGE_MEMORY", 3),
                "actions": getattr(self, "PAGE_ACTIONS", 4),
                "settings": getattr(self, "PAGE_SETTINGS", 5),
                "mind": getattr(self, "PAGE_MIND", 12),
                "studio": getattr(self, "PAGE_STUDIO", 13),
                "appgen": getattr(self, "PAGE_APPGEN", 14),
                "security": getattr(self, "PAGE_SECURITY", 16),
                "automation": getattr(self, "PAGE_AUTOMATION", 17),
                "avatar": getattr(self, "PAGE_AVATAR", 20),
            }
            self._raise_panel()
            self._switch_page(int(page_map.get(p_key, getattr(self, "PAGE_HOME", 0))))
            return
        if atype == "home_action":
            act_name = str(payload.get("action") or "snapshot")
            self.bus.send({"type": "home.action", "action": act_name})
            self._raise_panel()
            self._switch_page(self.PAGE_HOME)
            return
        self._raise_panel()

    def _on_home_proactive_act_clicked(self) -> None:
        ev = getattr(self, "_proactive_current_event", None) or {}
        act = dict(ev.get("suggested_action")) if isinstance(ev.get("suggested_action"), dict) else {}
        if ev.get("kind"):
            act.setdefault("_kind", str(ev["kind"]))
        self._execute_proactive_action(act)

    def _on_avatar_proactive_clicked(self) -> None:
        hint = getattr(self.avatar, "_proactive_hint", None) if self.avatar is not None else None
        act = dict(hint.get("action")) if isinstance(hint, dict) and isinstance(hint.get("action"), dict) else None
        if act:
            self._execute_proactive_action(act)
        else:
            if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
                self.avatar.clear_proactive_hint()
            self._raise_panel()

    def _on_island_proactive_dismissed(self, kind: str) -> None:
        self._proactive_current_event = None
        if hasattr(self, "proactive_act_btn"):
            self.proactive_act_btn.setVisible(False)
        if hasattr(self, "proactive_dismiss_btn"):
            self.proactive_dismiss_btn.setVisible(False)
        _lang = getattr(self, "_ui_lang", "ru")
        if hasattr(self, "proactive_hint_title"):
            self.proactive_hint_title.setText(i18nmod.tr("home.proactive_idle_t", _lang))
        if hasattr(self, "proactive_hint_lbl"):
            _idle_d = (
                "Понял, не отвлекаю. Если понадобится помощь — я всегда рядом."
                if _lang == "ru"
                else i18nmod.tr("home.proactive_idle_d", _lang)
            )
            self.proactive_hint_lbl.setText(_idle_d)
        if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
            try:
                self.avatar.clear_proactive_hint()
            except Exception:
                pass
        if kind:
            self.bus.send({"type": "companion_life.action", "action": "feedback", "kind": kind, "accepted": False})

    def _update_artifact_from_text(self, text: str) -> None:
        if not hasattr(self, "artifact_view"):
            return
        raw = str(text or "")
        m = re.search(r"```([a-zA-Z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*?)```", raw)
        art = ""
        if m:
            art = m.group(2).strip()
        elif re.search(r"<svg[\s>][\s\S]*?</svg>|<!doctype\s+html|<html[\s>][\s\S]*?</html>", raw, re.I):
            art = raw
        if not art:
            return
        self._last_artifact_raw = art
        if "<html" in art.lower() or "<svg" in art.lower():
            self.artifact_view.setHtml(art)
        else:
            self.artifact_view.setPlainText(art)
        self.artifact_panel.setVisible(True)
        self._relayout_chat_split()

    def _open_artifact_in_browser(self) -> None:
        raw = str(getattr(self, "_last_artifact_raw", "") or "").strip()
        if not raw:
            self._toast(APP_NAME, "Артефакт пока пуст.", 3000)
            return
        import tempfile
        ext = ".html" if ("<html" in raw.lower() or "<svg" in raw.lower()) else ".txt"
        tmp = Path(tempfile.gettempdir()) / f"noah_artifact{ext}"
        tmp.write_text(raw, encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(tmp)))

    def _cancel_chat(self) -> None:
        self._await_stream = False
        self._stream_text = None
        self._active_chat_rid = ""
        self._voice_stream_active = False
        self._voice_stream_pos = 0
        self._voice_stream_spoken = False
        self._flush_pending = False
        if self.speaker is not None:
            try:
                self.speaker.stop()
            except Exception:
                pass
        try:
            ve.ENGINE.mouth_busy.clear()
        except Exception:
            pass
        self.bus.send({"type": "chat.cancel"})
        self._set_status("idle")
        self._flush_chat()

    def _ask_from_search(self, text: str) -> None:
        """Глобальный поиск не нашёл совпадений — спросим Ной этим текстом."""
        q = str(text or "").strip()
        if not q:
            return
        if hasattr(self, "input") and self.input is not None:
            self._quick_ask_prompt(q)
            return
        self._set_chat_followups([])
        self._last_user_prompt = q
        self._regen_answers = []
        self._regen_variant_num = 1
        self._append_bubble("user", q, ts=time.time())
        rid = f"ui-{time.time_ns()}"
        self._active_chat_rid = rid
        self._stream_text = None
        self._await_stream = True
        self._set_status("thinking", "отправлен запрос…")
        pkt: dict = {"type": "chat.user", "text": q, "rid": rid}
        cur_sid = str(getattr(self, "_current_session", "") or "").strip()
        if cur_sid:
            pkt["session"] = cur_sid
        if hasattr(self, "agent_mode_cb") and self.agent_mode_cb.isChecked():
            pkt["agent_mode"] = True
        self.bus.send(pkt)
        self._switch_page(self.PAGE_CHAT)

    def _open_session_by_id(self, sid: str) -> None:
        if not sid:
            return
        self._clear_chat()
        self._current_session = sid
        self._set_status("idle")
        self.bus.send({"type": "chat.open_session", "session": sid, "switch": True})
        self._switch_page(self.PAGE_CHAT)

    def _new_session(self) -> None:
        self.bus.send({"type": "chat.new_session"})
        self._clear_chat()
        self._current_session = ""
        self._set_status("idle")
        self._append_bubble("noah", "Начинаем новый диалог. Чем могу помочь?", brain="система")
        self._switch_page(self.PAGE_CHAT)
        self._sessions_refresh.start()

    def _session_menu(self, pos) -> None:
        """v0.19.0: правый клик по диалогу в истории — «Удалить диалог»."""
        item = self.sessions_list.itemAt(pos)
        if item is None:
            return
        sid = item.data(Qt.UserRole)
        if not sid:
            return
        m = QMenu(self.sessions_list)
        act_del = m.addAction("🗑  Удалить диалог")
        chosen = m.exec(self.sessions_list.mapToGlobal(pos))
        if chosen is not act_del:
            return
        answer = QMessageBox.question(
            self, APP_NAME,
            "Удалить этот диалог целиком? Восстановить нельзя.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.bus.send({"type": "memory.session.delete", "session": sid})
        if sid == self._current_session:
            self._clear_chat()
            self._current_session = ""
        self._sessions_refresh.start()

    def _delete_all_sessions(self) -> None:
        """v0.19.0: удалить ВСЕ диалоги активного профиля (с подтверждением)."""
        n = len(getattr(self, "_sessions", {}) or {})
        answer = QMessageBox.question(
            self, APP_NAME,
            f"Удалить ВСЕ диалоги этого профиля?\n\n"
            f"Сейчас в истории: {n} диалог(ов). Будут стёрты все сообщения —\n"
            "восстановить нельзя. Диалоги других профилей не тронем.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.bus.send({"type": "memory.clear"})
        self._clear_chat()
        self._current_session = ""
        self._append_bubble(
            "noah",
            "Все диалоги удалены. Начинаем с чистого листа — чем займёмся?",
            brain="система")
        self._sessions_refresh.start()

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if not sid or sid == self._current_session:
            return
        self._open_session_by_id(sid)

    def _on_recent_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if sid:
            self._open_session_by_id(sid)

    def _render_history(self, items: list[dict]) -> None:
        self._clear_chat()
        self._last_user_prompt = ""
        self._regen_answers = []
        self._regen_variant_num = 1
        if not items:
            self._append_bubble("noah", "(в этом диалоге пока нет сообщений)", brain="система")
            return
        for m in items:
            role = m.get("role", "assistant")
            txt = str(m.get("content", "") or "")
            if role == "user" and txt.strip():
                self._last_user_prompt = txt.strip()
                self._regen_answers = []
            elif role == "assistant" and txt.strip() and self._last_user_prompt:
                self._regen_answers.append(txt.strip())
            self._append_bubble(role, txt, m.get("brain") or "", m.get("ts"))

    def _fill_sessions(self, items: list[dict], current: str) -> None:
        self._current_session = current or self._current_session
        self._sessions = {it["session"]: it for it in items}
        self.sessions_list.blockSignals(True)
        self.recent_list.blockSignals(True)
        self.home_recent.blockSignals(True)
        self.sessions_list.clear()
        self.recent_list.clear()
        self.home_recent.clear()
        for i, it in enumerate(items):
            title = it.get("title", "Диалог")
            mark = "● " if it["session"] == self._current_session else ""
            when = time.strftime("%d.%m %H:%M", time.localtime(it.get("started", time.time())))
            row = QListWidgetItem(f"{mark}{title}\n   {when} · сообщений: {it.get('messages', 0)}")
            row.setData(Qt.UserRole, it["session"])
            row.setToolTip(title)
            self.sessions_list.addItem(row)
            if i < 5:
                short = f"{title[:40]}\n   {when}" if len(title) > 40 else f"{title}\n   {when}"
                mini = QListWidgetItem(short)
                mini.setData(Qt.UserRole, it["session"])
                self.recent_list.addItem(mini)
                mini2 = QListWidgetItem(short)
                mini2.setData(Qt.UserRole, it["session"])
                self.home_recent.addItem(mini2)
        for wdg in (self.sessions_list, self.recent_list, self.home_recent):
            wdg.blockSignals(False)

    def _pump_voice_stream(self) -> None:
        """Отправлять в Speaker законченные предложения прямо во время стриминга LLM."""
        if not getattr(self, "_voice_stream_active", False):
            return
        if self.speaker is None or str(self.cfg.get("voice", {}).get("engine", "auto")) == "off":
            return
        buf = self._stream_text or ""
        while True:
            chunk, new_pos = voicemod.next_voice_stream_step(buf, self._voice_stream_pos)
            if new_pos <= self._voice_stream_pos:
                break
            self._voice_stream_pos = new_pos
            if chunk and voicemod.clean_for_speech(chunk):
                self._voice_stream_spoken = True
                self.speaker.say(chunk, force=True)

    # ================================================================== ШИНА
    def _on_bus(self, msg: dict) -> None:
        mtype = msg.get("type")
        if mtype == "chat.assistant":
            rid = str(msg.get("rid") or "").strip()
            if rid:
                seen = getattr(self, "_seen_chat_rids", [])
                if rid in seen:
                    return
                seen.append(rid)
                if len(seen) > 80:
                    del seen[:-40]
                self._seen_chat_rids = seen
            msg_session = str(msg.get("session") or "").strip()
            cur_session = str(getattr(self, "_current_session", "") or "").strip()
            active_rid = str(getattr(self, "_active_chat_rid", "") or "")
            stale_session = bool(cur_session and msg_session and msg_session != cur_session)
            stale_ui_rid = bool(rid.startswith(("ui-", "regen-")) and active_rid != rid)
            if stale_session or stale_ui_rid:
                self._sessions_refresh.start()
                return
            if not cur_session and msg_session:
                self._current_session = msg_session
            if active_rid and rid == active_rid:
                self._active_chat_rid = ""
            final_text = str(msg.get("text", "") or "")
            prev_stream = self._stream_text or ""
            streamed_pos = int(getattr(self, "_voice_stream_pos", 0) or 0)
            was_voice_stream = bool(getattr(self, "_voice_stream_active", False))
            was_spoken = bool(getattr(self, "_voice_stream_spoken", False))
            self._stream_text = None
            self._await_stream = False
            self._voice_stream_active = False
            self._voice_stream_pos = 0
            self._voice_stream_spoken = False
            self._flush_pending = False
            is_ok = bool(msg.get("ok", True)) and not bool(msg.get("cancelled", False))
            if not final_text.strip():
                if msg.get("cancelled"):
                    final_text = "Генерация остановлена пользователем."
                elif not is_ok:
                    final_text = str(msg.get("error") or "Не удалось получить ответ.")
            if msg.get("branch"):
                if not hasattr(self, "_regen_answers"):
                    self._regen_answers = []
                if is_ok and final_text.strip():
                    self._regen_answers.append(final_text.strip())
                brain_lbl = str(msg.get("brain") or f"вариант №{msg.get('variant') or len(self._regen_answers) + 1}")
            else:
                if is_ok and final_text.strip():
                    self._regen_answers = [final_text.strip()]
                brain_lbl = str(msg.get("brain", "") or "")
            self._append_bubble("noah", final_text, brain_lbl,
                               ts=msg.get("ts"), trace=msg.get("trace"),
                               cards=msg.get("cards"))
            if is_ok:
                self._update_artifact_from_text(final_text)
            self._set_status("idle")
            if msg.get("mood_state"):
                self._apply_mood_state(msg.get("mood_state"))
            if msg.get("followups"):
                self._set_chat_followups(msg.get("followups") or [])
            else:
                self._set_chat_followups([])
            if self.avatar is not None:
                if hasattr(self.avatar, "react_to_reply"):
                    self.avatar.react_to_reply(final_text, ok=is_ok)
                elif hasattr(self.avatar, "set_emotion"):
                    self.avatar.set_emotion("happy", duration_s=2.5)
            self._sessions_refresh.start()
            # v0.17.0 канальность: голосовые запросы — озвучиваем; чат — только
            # текст. При потоковой озвучке дочитываем только оставшийся хвост.
            if str(msg.get("channel") or "") == "voice" and self.speaker is not None \
                    and str(self.cfg.get("voice", {}).get("engine", "auto")) != "off":
                prefix_ok = (
                    was_voice_stream
                    and 0 < streamed_pos <= len(final_text)
                    and prev_stream[:min(24, streamed_pos)] == final_text[:min(24, streamed_pos)]
                )
                if was_voice_stream and not prefix_ok and streamed_pos > 0:
                    self.speaker.stop()
                to_speak = final_text[streamed_pos:].strip() if prefix_ok else final_text
                cleaned = voicemod.clean_for_speech(to_speak) if to_speak else ""
                if cleaned:
                    self.speaker.say(to_speak, force=True)
                elif not (prefix_ok and was_spoken) and final_text.strip():
                    self.speaker.say("Готово, детали показал на экране.", force=True)
        elif mtype == "chat.user_echo":
            # v0.17.0: голосовая команда будилки — показать в диалоге и включить поток
            echo_txt = str(msg.get("text", "") or "")
            if echo_txt.strip():
                self._last_user_prompt = echo_txt.strip()
                self._regen_answers = []
                self._regen_variant_num = 1
            self._active_chat_rid = str(msg.get("rid") or "")
            self._stream_text = None
            self._append_bubble("user", echo_txt)
            self._set_status("thinking", "слушаю → думаю…")
            self._await_stream = True
            self._voice_stream_active = True
            self._voice_stream_pos = 0
            self._voice_stream_spoken = False
        elif mtype == "voice.wake_status":
            # статус будилки: в журнал панели и в подсказку поля ввода
            txt = str(msg.get("text", ""))
            self._log_tail.append(f"👂 [{time.strftime('%H:%M:%S')}] {txt}")
            self._log_tail = self._log_tail[-7:]
            self.home_log.setText("\n".join(self._log_tail))
        elif mtype == "voice.wake_state":
            # v0.30.0: реальное состояние будилки от ядра (может не совпадать
            # с конфигом, если микрофон не открылся) — кнопка и конфиг
            # в памяти подстраиваются под факт.
            enabled = bool(msg.get("enabled"))
            self._set_ears_state(enabled)
            try:
                self.cfg.setdefault("voice", {})["wake_enabled"] = enabled
            except Exception:
                pass
            if self.island is not None:
                try:
                    self.island.model.wake_enabled = enabled
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "voice.partial":
            # живой текст команды: хозяин видит, ЧТО Ной расслышал
            pt = str(msg.get("text", "") or "")
            self.input.setPlaceholderText(f"🎤 {pt}" if pt else "Спросите что угодно…")
            if self.avatar is not None and pt:
                self.avatar.set_state("listening")
            if self.island is not None:
                try:
                    self.island.model.set_voice_partial(pt)
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "voice.speak":
            # прямая реплика Ной голосом (подтверждения будилки)
            if self.speaker is not None:
                self.speaker.say(str(msg.get("text", "")), force=True)
        elif mtype == "voice.latency_report":
            rep = str(msg.get("report") or "Замеров задержки пока нет.")
            self._toast(APP_NAME, rep, 7000)
            self._show_banner("Задержка голоса", rep.replace("\n", " "), 7000)
        elif mtype == "voice.qwen3_status":
            setup = msg.get("setup") or {}
            profs = msg.get("profiles") or []
            txt = str(setup.get("summary") or "Статус Qwen3-TTS получен.")
            if profs:
                txt += f" Профилей клона: {len(profs)}."
            self._toast(APP_NAME, txt, 8000)
            self._show_banner("Qwen3-TTS", txt, 8000)
        elif mtype == "voice.qwen3_install":
            setup = msg.get("setup") or {}
            if msg.get("ok"):
                txt = str(msg.get("note") or setup.get("summary") or "Установка Qwen3-TTS завершена.")
            else:
                txt = str(msg.get("error") or msg.get("output") or "Не удалось установить qwen-tts.")
            self._toast(APP_NAME, txt, 9000)
            self._show_banner("Установка Qwen3-TTS", txt, 9000)
        elif mtype == "voice.stop":
            self._voice_stream_active = False
            self._voice_stream_pos = 0
            self._voice_stream_spoken = False
            if self.speaker is not None:
                try:
                    self.speaker.stop()
                except Exception:
                    pass
            try:
                ve.ENGINE.mouth_busy.clear()
            except Exception:
                pass
            if self.avatar is not None and hasattr(self.avatar, "set_speaking"):
                self.avatar.set_speaking(False)
            if self.island is not None:
                try:
                    self.island.model.set_speaking(False, 0.0)
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "chat.delta":
            # v0.8.0: живой ответ — текст появляется по мере генерации
            # v0.30.4: delta приходит как ИНКРЕМЕНТ (новый кусок),
            # а не полный текст — копим его в поток. Также откладываем
            # _flush_chat на 80 мс: иначе каждый токен пересобирает
            # ВСЕ HTML-пузырьки диалога (O(n²) для длинного ответа).
            if not self._await_stream:
                return
            d_sid = str(msg.get("session") or "").strip()
            cur_sid = str(getattr(self, "_current_session", "") or "").strip()
            if cur_sid and d_sid and d_sid != cur_sid:
                return
            d_rid = str(msg.get("rid") or "").strip()
            active_rid = str(getattr(self, "_active_chat_rid", "") or "")
            if d_rid.startswith(("ui-", "regen-")) and active_rid != d_rid:
                return
            if msg.get("reset"):
                self._stream_text = ""
                if self._voice_stream_pos > 0 and self.speaker is not None:
                    self.speaker.stop()
                self._voice_stream_pos = 0
                self._voice_stream_spoken = False
            else:
                delta = str(msg.get("text", ""))
                self._stream_text = (self._stream_text or "") + delta
                self._pump_voice_stream()
            if not getattr(self, "_flush_pending", False):
                self._flush_pending = True
                QTimer.singleShot(80, self._flush_chat_now)
        elif mtype == "chat.status":
            self._set_status(msg.get("state", "idle"), msg.get("detail", ""), tool_name=str(msg.get("tool_name") or ""))
        elif mtype == "action.confirm_request":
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
        elif mtype == "notify.show":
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
        elif mtype == "notify.close_all":
            # v0.9.4: «закрой (это) напоминание» — голосом или в чате;
            # ядро поняло само, без мозга — убираем облачка с экрана
            NotificationBubble.close_all()
            if self.island is not None:
                try:
                    self.island.model.clear_alert()
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "notifications.list":
            self._fill_notifications(msg.get("items") or [])
        elif mtype == "action.executed":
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
        elif mtype == "memory.sessions":
            self._fill_sessions(msg.get("items") or [], msg.get("current") or "")
            self._boot_tick("sessions")
        elif mtype == "memory.history":
            self._render_history(msg.get("items") or [])
        elif mtype == "stats":
            if self.status_label.text().startswith("Подключение"):
                self._set_status("idle")
            self._apply_stats(msg)
            self._boot_tick("stats")
        elif mtype == "actions.list":
            self._fill_actions(msg.get("items") or [])
            self._boot_tick("actions")
        elif mtype == "reminders.list":
            self._fill_reminders(msg.get("items") or [])
            self._boot_tick("reminders")
        elif mtype == "reminders.result":
            self.remind_result.setText(msg.get("message", ""))
            self._sessions_refresh.start()
            # v0.9.1: после любого результата просим свежий список ещё раз —
            # раздел всегда показывает правду, даже если одно сообщение потерялось
            self.bus.send({"type": "reminders.list"})
        elif mtype == "screen.changed":
            self._screen_changes_hour += 1
            self._update_vision_label()
        elif mtype == "core.info":
            models = [str(m or "").strip() for m in (msg.get("models") or []) if str(m or "").strip()]
            lm = str(msg.get("local_model") or "").strip()
            if models:
                cur = self.cb_model.currentText()
                self.cb_model.blockSignals(True)
                self.cb_model.clear()
                self.cb_model.addItems(models)
                if lm and lm in models:
                    self.cb_model.setCurrentText(lm)
                elif cur in models:
                    self.cb_model.setCurrentText(cur)
                self.cb_model.blockSignals(False)
            elif lm and hasattr(self, "cb_model"):
                self.cb_model.blockSignals(True)
                if self.cb_model.findText(lm) < 0:
                    self.cb_model.addItem(lm)
                self.cb_model.setCurrentText(lm)
                self.cb_model.blockSignals(False)
            self._brain_v = lm or "?"
            self.brain_label.setText(
                f"мозг: {lm or '?'} · режим {msg.get('route_mode') or '?'}")
            if hasattr(self, "hero_model_chip"):
                self.hero_model_chip.setText(f"модель: {self._brain_v}")
            if hasattr(self, "chat_model_cb"):
                self.chat_model_cb.blockSignals(True)
                if models:
                    cur_chat = self.chat_model_cb.currentText()
                    self.chat_model_cb.clear()
                    self.chat_model_cb.addItem("auto")
                    for m_it in models:
                        if m_it != "auto" and self.chat_model_cb.findText(m_it) < 0:
                            self.chat_model_cb.addItem(m_it)
                    if lm and self.chat_model_cb.findText(lm) < 0:
                        self.chat_model_cb.addItem(lm)
                    if lm:
                        self.chat_model_cb.setCurrentText(lm)
                    elif cur_chat and self.chat_model_cb.findText(cur_chat) >= 0:
                        self.chat_model_cb.setCurrentText(cur_chat)
                else:
                    if lm and self.chat_model_cb.findText(lm) < 0:
                        self.chat_model_cb.addItem(lm)
                    if lm:
                        self.chat_model_cb.setCurrentText(lm)
                self.chat_model_cb.blockSignals(False)
            if "unlimited_heavy_mode" in msg:
                _unlim = bool(msg.get("unlimited_heavy_mode"))
                if hasattr(self, "chat_unlimited_cb"):
                    self.chat_unlimited_cb.blockSignals(True)
                    self.chat_unlimited_cb.setChecked(_unlim)
                    self.chat_unlimited_cb.blockSignals(False)
                if hasattr(self, "mp_unlimited"):
                    self.mp_unlimited.blockSignals(True)
                    self.mp_unlimited.setChecked(_unlim)
                    self.mp_unlimited.blockSignals(False)
            if self.status_label.text().startswith("Подключение"):
                self._set_status("idle")
            if msg.get("profile"):
                self._set_profile(msg.get("profile"), msg.get("profiles_known"),
                                  msg.get("user_name") or "")
            self._sessions_refresh.start()
            # Фаза 5: «кто за компьютером?» при запуске (если включено)
            QTimer.singleShot(200, lambda: self._maybe_ask_profile(msg))
            # v0.9.0: анкета-знакомство при первом запуске профиля
            QTimer.singleShot(400, lambda: self.bus.send(
                {"type": "personal.list", "kind": "prefs"}))
            QTimer.singleShot(600, self._maybe_offer_wizard)
        elif mtype == "profile.changed":
            self.cfg = cfgmod.load()   # v0.9.18: конфиг пишется ядром — перечитываем
            self._set_profile(msg.get("profile"), msg.get("known"),
                              msg.get("user_name") or "")
            # Синхронизируем поля настроек и список пользователей
            if hasattr(self, "cb_profile"):
                self.cb_profile.blockSignals(True)
                self.cb_profile.clear()
                self.cb_profile.addItems(self._profiles_known or ["default"])
                self.cb_profile.setCurrentText(self._profile_v)
                self.cb_profile.blockSignals(False)
            if hasattr(self, "ed_user_name"):
                self.ed_user_name.blockSignals(True)
                _pd = ((self.cfg.get("profiles") or {}).get("data") or {}).get(self._profile_v) or {}
                self.ed_user_name.setText(str(_pd.get("user_name") or msg.get("user_name") or ""))
                self.ed_user_name.blockSignals(False)
            # Stage 1.7: привязка языка / голоса / аватара к переключённому профилю
            _pd_bind = ((self.cfg.get("profiles") or {}).get("data") or {}).get(self._profile_v) or {}
            _p_lang = i18nmod.normalize_lang(msg.get("language") or _pd_bind.get("language") or i18nmod.get_language(self.cfg))
            _p_voice = str(msg.get("tts_voice") or _pd_bind.get("tts_voice") or (self.cfg.get("voice") or {}).get("tts_voice") or "maya")
            _p_avatar = str(msg.get("avatar_style") or _pd_bind.get("avatar_style") or (self.cfg.get("ui") or {}).get("avatar_style") or "android")
            if hasattr(self, "cmb_ui_lang"):
                _lidx = self.cmb_ui_lang.findData(_p_lang)
                if _lidx >= 0:
                    self.cmb_ui_lang.blockSignals(True)
                    self.cmb_ui_lang.setCurrentIndex(_lidx)
                    self.cmb_ui_lang.blockSignals(False)
            if hasattr(self, "cmb_voice") and _p_voice in getattr(self, "_voice_ids", []):
                self.cmb_voice.blockSignals(True)
                self.cmb_voice.setCurrentIndex(self._voice_ids.index(_p_voice))
                self.cmb_voice.blockSignals(False)
            if self.speaker is not None:
                self.speaker.voice_name = _p_voice
            if hasattr(self, "cmb_avatar_style"):
                _aidx = self.cmb_avatar_style.findData(_p_avatar)
                if _aidx >= 0:
                    self.cmb_avatar_style.blockSignals(True)
                    self.cmb_avatar_style.setCurrentIndex(_aidx)
                    self.cmb_avatar_style.blockSignals(False)
            if (
                self.avatar is not None
                and getattr(self.avatar, "_style", None) != _p_avatar
                and (alib.is_builtin(_p_avatar) or alib.style_ready(_p_avatar))
            ):
                self.avatar.set_style(_p_avatar)
            try:
                ve.ENGINE.reconfigure(self.cfg)
            except Exception:
                pass
            self._apply_ui_language(_p_lang)
            if hasattr(self, "home_weather_city"):
                _p_city = str(_pd_bind.get("user_city") or self.cfg.get("user_city") or "").strip()
                self.home_weather_city.setText(_p_city)
            self._sync_avatar_preview()
            self._rebuild_avatar_gallery()
            try:
                self.bus.send({"type": "home.action", "action": "snapshot"})
            except Exception:
                pass
            self._update_avatar_lib_label()
            self._refresh_users()
            # v0.8.0 «конфиденциальность»: чужой диалог не остаётся на экране —
            # при смене профиля чат очищается, у каждого свои сообщения
            self._clear_chat()
            self._current_session = ""
            self._append_bubble(
                "noah",
                f"Профиль «{msg.get('profile')}» активен. Это его личный диалог: сообщения, "
                "память и напоминания других профилей скрыты. Чем займёмся?",
                brain="система")
            self._current_session = ""
            if msg.get("is_new"):
                self._toast(APP_NAME, f"Создала профиль «{msg.get('profile')}» — "
                                      "свои диалоги, память и напоминания. Переключение: "
                                      "фразой «я Имя» или кнопкой «Профиль» слева.", 6000)
            self._sessions_refresh.start()
            self.bus.send({"type": "stats.get"})
            self.bus.send({"type": "home.action", "action": "snapshot"})
            self.bus.send({"type": "reminders.list"})
            self.bus.send({"type": "notifications.list"})
            # v0.9.0: личные данные другого профиля — обновляем все разделы
            self._editing_contact_id = None
            if hasattr(self, "mem_facts_list"):
                self.mem_facts_list.clear()
            self._mem_facts_cache = []
            if hasattr(self, "mem_digest_lab"):
                self.mem_digest_lab.setText("Дайджест ещё не собирался. Нажмите «🌙 Дайджест дня».")
            self.bus.send({"type": "personal.list", "kind": "prefs"})
            self.bus.send({"type": "personal.list", "kind": "contacts"})
            self.bus.send({"type": "personal.list", "kind": "skills"})
            self.bus.send({"type": "personal.list", "kind": "projects"})
            self.bus.send({"type": "mind.action", "action": "what_i_know"})
            self._wizard_shown = False
            QTimer.singleShot(700, self._maybe_offer_wizard)

        # ============================================== v0.9.0 «Личный Ной»
        elif mtype == "personal.list":
            kind = str(msg.get("kind", ""))
            items = msg.get("items") or []
            if kind == "prefs":
                self._fill_prefs(items)
                self._update_know_chips()
            elif kind == "contacts":
                self._fill_contacts(items)
            elif kind == "skills":
                self._fill_skills(items)
            elif kind == "projects":
                self._fill_projects(items)
        elif mtype == "personal.result":
            ok = bool(msg.get("ok"))
            kind = str(msg.get("kind", ""))
            text = str(msg.get("message", ""))
            if kind == "contacts":
                self.contacts_result.setText(text)
            if self.tray is not None:
                self._toast("Ной — контакты" if kind == "contacts" else "Ной", text, 6000)
        elif mtype == "persona.list":
            self._refresh_persona_combo(
                items=msg.get("items") or [],
                active=str(msg.get("active") or ""),
            )
        elif mtype == "persona.result":
            text = str(msg.get("message", "") or "")
            if text and self.tray is not None:
                self._toast("Ной — личность", text, 5000)
        elif mtype == "profiles.edited":
            ok = bool(msg.get("ok"))
            if ok:
                self.cfg = cfgmod.load()
                if msg.get("known"):
                    self._profiles_known = [str(k) for k in msg["known"]]
                active_p = str(msg.get("active") or (self.cfg.get("profiles") or {}).get("active") or self._profile_v)
                uname = str(msg.get("user_name") or "")
                self._set_profile(active_p, self._profiles_known, uname)
                if hasattr(self, "cb_profile"):
                    self.cb_profile.blockSignals(True)
                    self.cb_profile.clear()
                    self.cb_profile.addItems(self._profiles_known or ["default"])
                    self.cb_profile.setCurrentText(self._profile_v)
                    self.cb_profile.blockSignals(False)
                if hasattr(self, "ed_user_name"):
                    self.ed_user_name.blockSignals(True)
                    _pd = ((self.cfg.get("profiles") or {}).get("data") or {}).get(self._profile_v) or {}
                    self.ed_user_name.setText(str(_pd.get("user_name") or uname))
                    self.ed_user_name.blockSignals(False)
                self._refresh_users()
                self.bus.send({"type": "stats.get"})
                self._toast(APP_NAME, str(msg.get("message", "Профиль обновлён")), 5000)
            else:
                self.users_result.setText(str(msg.get("message", "")))
        elif mtype == "profiles.deleted":
            ok = bool(msg.get("ok"))
            self.cfg = cfgmod.load()
            if msg.get("known"):
                self._profiles_known = [str(k) for k in msg["known"]]
            if msg.get("active"):
                self._set_profile(msg.get("active"), self._profiles_known,
                                  msg.get("user_name") or "")
            if hasattr(self, "cb_profile"):
                self.cb_profile.blockSignals(True)
                self.cb_profile.clear()
                self.cb_profile.addItems(self._profiles_known or ["default"])
                self.cb_profile.setCurrentText(self._profile_v)
                self.cb_profile.blockSignals(False)
            self._refresh_users()
            if ok:
                if msg.get("was_active"):
                    self._editing_contact_id = None
                    self._clear_chat()
                    self._current_session = ""
                    if hasattr(self, "mem_facts_list"):
                        self.mem_facts_list.clear()
                    self._mem_facts_cache = []
                    if hasattr(self, "mem_digest_lab"):
                        self.mem_digest_lab.setText(
                            "Дайджест ещё не собирался. Нажмите «🌙 Дайджест дня».")
                    self._sessions_refresh.start()
                    self.bus.send({"type": "stats.get"})
                    self.bus.send({"type": "home.action", "action": "snapshot"})
                    self.bus.send({"type": "reminders.list"})
                    self.bus.send({"type": "notifications.list"})
                    self.bus.send({"type": "personal.list", "kind": "prefs"})
                    self.bus.send({"type": "personal.list", "kind": "contacts"})
                    self.bus.send({"type": "personal.list", "kind": "skills"})
                    self.bus.send({"type": "personal.list", "kind": "projects"})
                    self.bus.send({"type": "mind.action", "action": "what_i_know"})
                self._toast(APP_NAME, str(msg.get("message", "Профиль удалён")), 6000)
            else:
                self.users_result.setText(str(msg.get("message", "")))
        elif mtype == "wizard.saved":
            if msg.get("ok"):
                # v0.9.18: ядро только что записало wizard_done в config.json —
                # перечитываем, чтобы локальная копия панели не оказалась старше
                self.cfg = cfgmod.load()
                n = int(msg.get("prefs_saved", 0))
                self._toast(APP_NAME,
                            f"Анкета сохранена: предпочтений записано {n}. "
                            "Смотреть: раздел «Память».", 6000)
                self._update_know_chips()
                self.bus.send({"type": "stats.get"})
        elif mtype == "files.results":
            self._fill_files(msg.get("items") or [], msg.get("status"),
                             smart=bool(msg.get("smart")),
                             smart_query=str(msg.get("smart_query", "")))
        elif mtype == "files.status":
            self._files_status = msg.get("status") or {}
            self._update_files_status()

        # ============================================== v0.33.13 «Разум»
        elif mtype == "mind.status":
            if not msg.get("ok"):
                self.mind_status_v.setText(str(msg.get("message") or "Разум недоступен"))
                return
            data = msg.get("data") or {}
            _mem = data.get("memory") or {}
            self.mind_status_v.setText(
                f"Память: {_mem.get('notes', 0)} фактов, "
                f"{_mem.get('reflections', 0)} размышлений; "
                f"модулей: {len(data.get('modules') or [])}. "
                f"{str(data.get('evolution') or '').strip()}")
            evolve = data.get("evolve")
            if evolve is not None:
                self._mind_set_evolve(bool(evolve))
        elif mtype == "mind.list":
            kind = str(msg.get("kind", ""))
            if not msg.get("ok"):
                if kind == "notes":
                    self._fill_mind_notes([])
                elif kind == "ideas":
                    self._fill_mind_ideas([])
                elif kind == "modules":
                    self._fill_mind_modules([])
                return
            items = msg.get("items") or []
            if kind in ("notes", "memory"):
                self._fill_mind_notes(items)
                self._mem_fill_facts(items)
            elif kind == "ideas":
                self._fill_mind_ideas(items)
            elif kind == "modules":
                self._fill_mind_modules(items)
        elif mtype == "mind.result":
            action = str(msg.get("action", ""))
            ok = bool(msg.get("ok"))
            result = msg.get("result") or {}
            note = str(result.get("message") or "")
            if not ok:
                self._toast(APP_NAME, f"Разум ({action}): {note or 'не выполнено'}", 6000)
                return
            if action in ("remember", "idea_add"):
                # свежее состояние после добавления
                self.bus.send({"type": "mind.status"})
                self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
                self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
            elif action in ("forget", "edit", "approve_idea", "done_idea", "reject_idea"):
                self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
                self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
            elif action == "what_i_know":
                self._mem_fill_facts(result.get("notes") or [])
            elif action == "daily_digest":
                md = str(result.get("markdown") or note or "Дайджест собран.")
                if hasattr(self, "mem_digest_lab"):
                    self.mem_digest_lab.setText(md)
                self._show_banner("Ночной дайджест Ноя", md[:240], 7000)
            elif action == "review_now":
                txt = str(result.get("text") or note or "Обзор разума завершён.")
                try:
                    from noah.mind.evolution import format_review_summary
                    banner_txt = format_review_summary(txt, max_len=240)
                except Exception:
                    banner_txt = txt[:240].rsplit(" ", 1)[0] + "…" if len(txt) > 240 else txt
                self.mind_mod_result.setText(txt)
                self._show_banner("Разум — самоанализ завершён", banner_txt, 8000)
                self.bus.send({"type": "mind.status"})
                self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
                self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
                self.bus.send({"type": "mind.action", "action": "graph_stats"})
            elif action == "run_module":
                txt = str(result.get("text") or note or "Модуль выполнен.")
                try:
                    from noah.mind.evolution import format_review_summary
                    banner_txt = format_review_summary(txt, max_len=240)
                except Exception:
                    banner_txt = txt[:240].rsplit(" ", 1)[0] + "…" if len(txt) > 240 else txt
                self.mind_mod_result.setText(txt)
                self._show_banner("Разум — модуль выполнен", banner_txt, 8000)
                if str(result.get("status", "")) != "started":
                    self.bus.send({"type": "mind.status"})
                    self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
            elif action in ("evolve_on", "evolve_off"):
                self._mind_set_evolve(bool(result.get("evolve")))
            elif action == "graph_stats":
                n_nodes = int(result.get("nodes", 0) or 0)
                n_edges = int(result.get("edges", 0) or 0)
                if n_nodes == 0:
                    self.mind_graph_v.setText(
                        "Граф знаний пока пуст (вершин 0, связей 0) — расскажите о себе "
                        "в диалоге («Меня зовут…», «Я люблю…», «Проект X использует Python»), "
                        "и связи появятся автоматически.")
                else:
                    self.mind_graph_v.setText(
                        f"Граф знаний: вершин {n_nodes}, связей {n_edges}.")
            elif action in ("graph_snapshot", "graph_sync"):
                snap = result.get("snapshot") or {}
                if getattr(self, "mind_graph_canvas", None) is not None:
                    self.mind_graph_canvas.set_graph(snap)
                st_g = snap.get("stats") or {}
                synced = snap.get("synced") or {}
                n_all = int(st_g.get("total_nodes", 0) or 0)
                e_all = int(st_g.get("total_edges", 0) or 0)
                n_sh = int(st_g.get("shown_nodes", 0) or 0)
                e_sh = int(st_g.get("shown_edges", 0) or 0)
                add_e = int(synced.get("added_edges", 0) or 0)
                if n_all == 0:
                    self.mind_graph_v.setText(
                        "Граф знаний пока пуст — расскажите о себе или нажмите «↻ Синхронизировать из памяти»."
                    )
                else:
                    suffix = f" (+новых связей: {add_e})" if action == "graph_sync" and add_e > 0 else ""
                    self.mind_graph_v.setText(
                        f"Граф знаний: вершин {n_all}, связей {e_all} (показано {n_sh}/{e_sh}){suffix}. Клик по узлу покажет детали."
                    )
            elif action == "graph_query":
                node = result.get("node") or {}
                nm_sel = str(node.get("name") or "")
                if nm_sel and getattr(self, "mind_graph_canvas", None) is not None:
                    self.mind_graph_canvas.set_selected(nm_sel)
                links = [f"{l.get('relation', '?')} → {l.get('to', '?')}"
                         for l in node.get("links", [])]
                inbound = [f"{l.get('from', '?')} → {l.get('relation', '?')}"
                           for l in node.get("inbound", [])]
                lines = [f"Сущность «{nm_sel}»:"]
                lines += ["· " + l for l in links]
                lines += ["· " + l for l in inbound]
                self.mind_graph_v.setText("\n".join(lines))
            if note:
                self._toast(APP_NAME, f"Разум ({action}): {note}", 5000)
        elif mtype == "agents.status":
            if msg.get("ok"):
                self._fill_agents_pool(
                    msg.get("pool") or {},
                    msg.get("ipw") or {},
                    msg.get("mcp") or {},
                )
        elif mtype == "agents.result":
            action = str(msg.get("action", ""))
            if not msg.get("ok"):
                self._toast(APP_NAME, f"Пул агентов ({action}): {msg.get('message') or 'ошибка'}", 6000)
            else:
                task = msg.get("task") or {}
                tid = task.get("task_id", "?")
                self._toast(APP_NAME, f"Пул агентов ({action}): {tid} [{task.get('status', '?')}]", 5000)
                self.bus.send({"type": "agents.status"})
        elif mtype == "ipw.status":
            if msg.get("ok"):
                self.mind_agents_v.setText(str(msg.get("report") or ""))
        elif mtype == "mcp.list":
            if msg.get("ok"):
                self._toast(APP_NAME, str(msg.get("summary") or "MCP готов"), 4000)
        elif mtype == "skills.plugins":
            items = msg.get("items") or []
            total = int(msg.get("total_skills") or 0)
            lbl = getattr(self, "system_skills_status", None)
            if lbl is not None:
                lbl.setText(f"Системные навыки: {total} шт., плагинов: {len(items)}.")
            if hasattr(self, "plugins_list"):
                self._fill_plugins(items, total=total)
        elif mtype == "skills.hotplug_result":
            self._load_system_skills()
            note = str(msg.get("message") or "Навыки обновлены")
            if hasattr(self, "plugins_detail") and note:
                self.plugins_detail.setText(note)
            self._toast(APP_NAME, note, 4000)
        elif mtype == "core.result":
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
        elif mtype == "studio.progress":
            if hasattr(self, "studio_prog"):
                self.studio_prog.setValue(int(msg.get("pct") or 0))
                self.studio_prog.show()
            if hasattr(self, "studio_out") and msg.get("note"):
                self.studio_out.appendPlainText(str(msg.get("note")))
        elif mtype == "studio.result":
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
        elif mtype == "appgen.progress":
            if hasattr(self, "appgen_prog"):
                self.appgen_prog.setValue(int(msg.get("pct") or 0))
            if hasattr(self, "appgen_out") and msg.get("note"):
                self.appgen_out.appendPlainText(str(msg.get("note")))
        elif mtype == "appgen.result":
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
                self._appgen_last_url = str(msg.get("url") or "")
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(True)
                if msg.get("action") == "start":
                    QDesktopServices.openUrl(QUrl(self._appgen_last_url))
        elif mtype == "archmap.result":
            if msg.get("html_path"):
                self._archmap_html_path = str(msg.get("html_path"))
            if msg.get("svg_path"):
                self._archmap_svg_path = str(msg.get("svg_path"))
            if hasattr(self, "archmap_out"):
                self.archmap_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "security.result":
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
        elif mtype == "helix.result":
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "automation.result":
            if hasattr(self, "automation_out"):
                self.automation_out.setPlainText(str(msg.get("message") or ""))
            if msg.get("active_workflow") is not None or msg.get("action", "").startswith("wf_"):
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
        elif mtype == "search_agents.result":
            if hasattr(self, "search_agents_out"):
                self.search_agents_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "companion.result":
            txt = str(msg.get("message") or "")
            tgt = str(msg.get("target") or "")
            if tgt == "security" and hasattr(self, "security_out"):
                self.security_out.setPlainText(txt)
            elif tgt == "search_agents" and hasattr(self, "search_agents_out"):
                self.search_agents_out.setPlainText(txt)
            else:
                self._toast(APP_NAME, txt[:220] or "Статус компаньонов обновлён.", 6000)
        elif mtype == "mind_pro.result":
            if msg.get("script_path"):
                self._mp_script_path = str(msg.get("script_path"))
            if hasattr(self, "mind_pro_out"):
                self.mind_pro_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "relay.status":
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
        elif mtype == "usage.clear_result":
            status_text = str(msg.get("message") or "")
            if hasattr(self, "lbl_usage_status") and status_text:
                self.lbl_usage_status.setText(status_text)
            if msg.get("ok"):
                self._toast(APP_NAME, status_text or "Данные активности удалены.", 5000)
            else:
                self._toast(APP_NAME, status_text or "Не удалось удалить данные активности.", 6000)
        elif mtype == "config.updated":
            if msg.get("from") == "core":
                try:
                    self.cfg = cfgmod.load()
                    self._refresh_hosts_ui()
                except Exception:
                    pass
        elif mtype == "support.status":
            self._apply_support_status(msg)
        elif mtype == "support.preview":
            if hasattr(self, "sup_preview_out"):
                self.sup_preview_out.setPlainText(str(msg.get("text") or ""))
        elif mtype == "support.sent":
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
        elif mtype == "support.flush_result":
            info_txt = str(msg.get("message") or "")
            if hasattr(self, "sup_status_lbl") and info_txt:
                self.sup_status_lbl.setText(info_txt)
            self._apply_support_status(msg)
            if info_txt:
                self._toast(APP_NAME, info_txt, 5000)
        elif mtype == "home.widgets":
            self._apply_home_widgets(msg)
        elif mtype == "translator.result":
            self._apply_translator_result(msg)
        elif mtype == "game_coach.result":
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
        elif mtype == "teach.state":
            self._apply_teach_state(msg)
        elif mtype == "audio.beat":
            if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
                self.avatar.set_audio_beat(float(msg.get("level") or 0.0))
        elif mtype == "dictation.result":
            _dmsg = str(msg.get("message") or msg.get("error") or "").strip()
            if _dmsg:
                self._toast("Диктовка", _dmsg, 4000)
        elif mtype in ("companion_life.pulse", "companion_life.result"):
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

    def _apply_stats(self, msg: dict) -> None:
        self.val_dialogs.setText(str(msg.get("sessions", 0)))
        self.val_messages.setText(str(msg.get("messages", 0)))
        self.val_reminders.setText(str(msg.get("reminders_active", 0)))
        self.val_actions.setText(str(msg.get("actions_count", 0)))
        self.val_mem_d.setText(str(msg.get("sessions", 0)))
        self.val_mem_m.setText(str(msg.get("messages", 0)))
        if msg.get("mood_state"):
            self._apply_mood_state(msg.get("mood_state"))
        self._stats_cache = dict(msg)
        if msg.get("profile"):
            self._set_profile(msg.get("profile"), msg.get("profiles_known"),
                              msg.get("user_name") or "")
        sc = msg.get("screen") or {}
        self._ss_watching_v = bool(sc.get("watching"))
        self._ss_interval_v = int(sc.get("interval_sec", 20))
        self._screen_changes_hour = int(sc.get("changes_per_hour", 0))
        self._brain_v = str(msg.get("brain") or getattr(self, "_brain_v", "?"))
        self.val_screen.setText(str(sc.get("total_changes", 0)))
        self.val_memory.setText(str(msg.get("messages", 0)))
        self.mem_label.setText(f"сообщений · {self._screen_changes_hour} смен экрана за час")
        self._update_vision_label()
        self._update_know_chips()

    def _update_vision_label(self) -> None:
        if self._ss_watching_val:
            watching = (f"Зрение включено — взгляд каждые {self._ss_interval_val} с")
            self.vision_state.setText(watching)
            self.vision_toggle.setText("Выкл")
            self.vision_label.setText(
                f"вижу экран · взгляд каждые {self._ss_interval_val} с · изменений за час: {self._screen_changes_hour}")
        else:
            self.vision_state.setText("Зрение выключено")
            self.vision_toggle.setText("Вкл")
            self.vision_label.setText("зрение: выключено")
        self._update_know_chips()

    def _set_status(self, state: str, detail: str = "", tool_name: str = "") -> None:
        code = getattr(self, "_ui_lang", "ru")
        _st_keys = {
            "idle": "status.ready",
            "thinking": "status.thinking",
            "listening": "status.listening",
            "speaking": "status.speaking",
            "offline": "status.offline",
        }
        if state in _st_keys:
            label = i18nmod.tr(_st_keys[state], code)
        else:
            label = STATE_LABELS.get(state, state)
        self._last_status_state = state
        self.status_label.setText(label)
        busy = state in ("thinking", "acting", "streaming")
        if hasattr(self, "cancel_btn"):
            self.cancel_btn.setVisible(busy)
        if hasattr(self, "chat_typing_bar"):
            self.chat_typing_bar.setVisible(busy)
            if busy and hasattr(self, "chat_typing_lbl"):
                note_txt = f"✦ {label}" + (f" · {detail}" if detail else "")
                self.chat_typing_lbl.setText(note_txt[:110])
        if hasattr(self, "titlebar") and hasattr(self.titlebar, "status_pill"):
            _pill_style = {
                "idle": ("#6ee7b7", "rgba(52, 211, 153, 0.12)", "rgba(52, 211, 153, 0.34)"),
                "thinking": ("#c7d2fe", "rgba(129, 140, 248, 0.16)", "rgba(129, 140, 248, 0.42)"),
                "acting": ("#fde68a", "rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.42)"),
                "listening": ("#6ee7b7", "rgba(16, 185, 129, 0.18)", "rgba(16, 185, 129, 0.45)"),
                "speaking": ("#a5f3fc", "rgba(6, 182, 212, 0.18)", "rgba(56, 189, 248, 0.45)"),
                "waiting_confirm": ("#fbcfe8", "rgba(244, 114, 182, 0.18)", "rgba(244, 114, 182, 0.45)"),
                "offline": ("#fca5a5", "rgba(239, 68, 68, 0.16)", "rgba(239, 68, 68, 0.40)"),
            }.get(state, ("#a5f3fc", "rgba(6, 182, 212, 0.14)", "rgba(56, 189, 248, 0.36)"))
            self.titlebar.status_pill.setText(f"● {label}" if state == "idle" else f"◌ {label}")
            self.titlebar.status_pill.setStyleSheet(
                f"background: {_pill_style[1]}; border: 1px solid {_pill_style[2]}; "
                f"border-radius: 12px; padding: 5px 12px; color: {_pill_style[0]}; "
                "font-size: 11px; font-weight: 700;"
            )
            if detail:
                self.titlebar.status_pill.setToolTip(f"{label} — {detail}")
        if state == "idle":
            self.rc_state.setText("● Ной в сети")
            self.rc_state.setStyleSheet("color:#34d399; font-weight:600;")
        else:
            self.rc_state.setText(f"● {label}")
            self.rc_state.setStyleSheet("color:#38bdf8; font-weight:600;")
        if detail:
            self.status_label.setToolTip(detail)
        if self.avatar:
            self.avatar.set_state(state)
        if self.island is not None:
            try:
                self.island.model.set_core_state(state, detail, tool_name=tool_name)
                self.island.refresh_display()
            except Exception:
                pass

    def _on_island_confirm_decision(self, req_id: str, approved: bool) -> None:
        if not hasattr(self, "_island_confirm_decisions"):
            self._island_confirm_decisions = {}
        self._island_confirm_decisions[str(req_id)] = bool(approved)
        self.bus.send({
            "type": "action.confirm_response",
            "id": req_id,
            "approved": bool(approved),
            "remember": False,
        })
        ab = getattr(self, "_active_confirm_box", None)
        if ab and ab[0] == str(req_id) and ab[1] is not None:
            try:
                ab[1].done(1 if approved else 0)
            except Exception:
                pass

    def _confirm_dialog(self, msg: dict) -> None:
        details = "\n".join(str(d) for d in msg.get("details", []))
        req_id = str(msg.get("id") or "")
        if self.avatar is not None and hasattr(self.avatar, "set_state"):
            self.avatar.set_state("waiting_confirm")
            if hasattr(self.avatar, "set_emotion"):
                self.avatar.set_emotion("curious", duration_s=8.0)
        box = QMessageBox(self)
        if hasattr(box, "setWindowModality") and hasattr(Qt, "WindowModal"):
            box.setWindowModality(Qt.WindowModal)
        box.setWindowTitle("Ной просит подтверждение")
        box.setIcon(QMessageBox.Question)
        box.setText(str(msg.get("title", "Разрешить действие?")))
        box.setInformativeText(details)
        cb_rem = QCheckBox("Запомнить мой выбор для этого действия")
        cb_rem.setVisible(bool(msg.get("allow_remember", True)))
        box.setCheckBox(cb_rem)
        yes = box.addButton("Разрешить", QMessageBox.YesRole)
        box.addButton("Запретить", QMessageBox.NoRole)
        self._active_confirm_box = (req_id, box)
        try:
            box.exec()
        finally:
            self._active_confirm_box = None
            if self.avatar is not None and hasattr(self.avatar, "set_state"):
                self.avatar.set_state("idle")
        decided = getattr(self, "_island_confirm_decisions", {})
        if req_id in decided:
            decided.pop(req_id, None)
            return
        self.bus.send({
            "type": "action.confirm_response",
            "id": msg.get("id"),
            "approved": box.clickedButton() is yes,
            "remember": cb_rem.isChecked(),
        })

    # ================================================================== НАСТРОЙКИ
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

    # ---------------------------------------------------------------- ключ: проверка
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
            ext = supervisor_mod.get_project_external_links()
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

    def _fit_active_settings_tab(self, *_args) -> None:
        tabs = getattr(self, "_settings_tabs", None)
        if tabs is None:
            return
        cur = tabs.currentWidget()
        if isinstance(cur, _AdaptiveScrollArea):
            QTimer.singleShot(0, cur._fit_content_width)

    def _toggle_settings_simple(self, checked: bool) -> None:
        """v0.35.0 (чекап): простой режим — только основное."""
        for _w in getattr(self, "_settings_extra", []):
            _w.setVisible(not bool(checked))
        self._fit_active_settings_tab()

    def _save_settings(self, silent: bool = False) -> None:
        # ФИКС v0.9.18: сохраняем В СВЕЖИЙ конфиг с диска — устаревшая копия
        # self.cfg затирала флаг wizard_done и прочие записи ядра (тот же
        # класс ошибки, что и в _remember_geometry)
        import copy as _copy
        cfg = cfgmod.load()
        prev_cfg = _copy.deepcopy(cfg)
        self.cfg = cfg
        # Фаза 5: имя и город хранятся в данных АКТИВНОГО профиля
        _prof = cfg.setdefault("profiles", {})
        _active = str(_prof.get("active") or "default")
        _entry = _prof.setdefault("data", {}).setdefault(_active, {})
        _entry["user_name"] = self.ed_user_name.text().strip()
        cfg["user_name"] = self.ed_user_name.text().strip()   # совместимость со старыми версиями
        _prof["ask_on_start"] = self.cb_ask_profile.isChecked()
        _prof["wizard_on_start"] = self.cb_wizard.isChecked()
        cfg["brains"]["local"]["provider"] = self.cmb_local_provider.currentText().strip() or "ollama"
        cfg["brains"]["local"]["flavor"] = self.cmb_local_flavor.currentText().strip() or "auto"
        try:
            cfg["brains"]["vram_cap_gb"] = max(2.0, min(64.0, float(self.ed_vram_cap.text().replace(",", "."))))
        except ValueError:
            pass
        try:
            _sp = int(self.ed_selfdev_port.text())
            if 1024 <= _sp <= 65535:
                cfg["brains"]["local"]["selfdev_port"] = _sp
        except ValueError:
            pass
        cfg["brains"]["local"]["base_url"] = self.ed_base_url.text().strip() or "http://localhost:11434"
        model = self.cb_model.currentText().strip() or "auto"
        cfg["brains"]["local"]["preferred_model"] = model
        # v0.35.0 (чекап): llamacpp-провайдер (авто-модель без Ollama)
        # читает local.model — сохраняем оба ключа
        cfg["brains"]["local"]["model"] = model
        try:
            cfg["brains"]["local"]["num_ctx"] = int(self.ed_num_ctx.text())
        except ValueError:
            pass
        try:
            np_ = int(self.ed_num_predict.text())
            cfg["brains"]["local"]["num_predict"] = np_ if np_ > 0 else 3072
        except ValueError:
            pass
        if hasattr(self, "cmb_setup_profile"):
            cfg["brains"]["setup_profile"] = str(self.cmb_setup_profile.currentData() or "recommended")
        if hasattr(self, "ed_models_dir"):
            cfg["brains"]["models_dir"] = self.ed_models_dir.text().strip()
        cfg["brains"]["local"]["num_gpu"] = self._selected_num_gpu()
        cfg["brains"]["local"]["fast"] = self.cb_fast.isChecked()
        cfg["brains"]["cloud"]["enabled"] = self.cb_cloud_on.isChecked()
        cfg["brains"]["cloud"]["provider"] = self.cmb_provider.currentText()
        cfg["brains"]["cloud"]["api_key"] = self.ed_api_key.text().strip()
        cfg["brains"]["cloud"]["model"] = self.ed_cloud_model.text().strip()
        cfg["brains"]["route_mode"] = self.cmb_route.currentText()
        _hx = cfg.setdefault("helix", {})
        if hasattr(self, "cmb_helix_guardrails"):
            _gval = str(self.cmb_helix_guardrails.currentData() or "standard")
            _hx["guardrails_mode"] = _gval
            _hx["block_jailbreaks"] = (_gval != "off")
        if hasattr(self, "cmb_helix_switchyard"):
            _sval = str(self.cmb_helix_switchyard.currentData() or "off")
            _sw = _hx.setdefault("switchyard", {})
            if _sval == "off":
                _sw["enabled"] = False
            else:
                _sw["enabled"] = True
                _sw["strategy"] = _sval
        cfg["brains"]["specialists"] = {
            role: {
                "enabled": w["enabled"].isChecked(),
                "provider": w["provider"].currentText(),
                "api_key": w["key"].text().strip(),
                "model": w["model"].text().strip(),
                "base_url": w["base_url"].text().strip(),
            }
            for role, w in self._spec_widgets.items()
        }
        _mind = cfg.setdefault("mind", {})
        _mind["selfdev_mode"] = str(self.cmb_selfdev_mode.currentData() or "background_first")
        try:
            _mind["idle_wait_sec"] = max(15, int(self.ed_selfdev_idle.text()))
        except ValueError:
            pass
        _usage = _mind.setdefault("usage_patterns", {})
        if not isinstance(_usage, dict):
            _usage = {}
            _mind["usage_patterns"] = _usage
        _usage.update({
            "enabled": self.cb_usage_enabled.isChecked(),
            "paused": self.cb_usage_paused.isChecked(),
            "monitor_os_apps": self.cb_usage_monitor_apps.isChecked(),
            "idle_after_seconds": self.sp_usage_idle.value(),
            "retention_days": self.sp_usage_retention.value(),
        })
        try:
            from noah.selfdev_protocol import normalise_app_exclusions
            _usage["excluded_apps"] = list(normalise_app_exclusions(
                self.ed_usage_excluded_apps.text().split(",")
            ))
        except Exception:
            _usage["excluded_apps"] = []
        _em = cfg.setdefault("email", {})
        _em["enabled"] = self.cb_email_on.isChecked()
        _em["preset"] = self.cmb_email_preset.currentText().strip() or "yandex"
        _em["address"] = self.ed_email_addr.text().strip()
        _em["password"] = self.ed_email_pass.text()
        _em["imap_host"] = self.ed_email_imap.text().strip() or "imap.yandex.ru"
        _em["smtp_host"] = self.ed_email_smtp.text().strip() or "smtp.yandex.ru"
        if hasattr(self, "_email_accounts_data"):
            cur_idx = (
                self.cmb_email_accounts.currentData()
                if hasattr(self, "cmb_email_accounts") else None
            )
            cur_entry = {
                "id": _em["address"] or _em["preset"],
                "preset": _em["preset"],
                "address": _em["address"],
                "password": _em["password"],
                "imap_host": _em["imap_host"],
                "imap_port": 993,
                "smtp_host": _em["smtp_host"],
                "smtp_port": 465,
                "use_ssl": True,
            }
            if isinstance(cur_idx, int) and 0 <= cur_idx < len(self._email_accounts_data):
                self._email_accounts_data[cur_idx] = cur_entry
            elif _em["address"] or _em["password"]:
                matched = next((i for i, a in enumerate(self._email_accounts_data)
                                if str(a.get("address") or "").lower() == _em["address"].lower()), None)
                if matched is not None:
                    self._email_accounts_data[matched] = cur_entry
                else:
                    self._email_accounts_data.append(cur_entry)
            _em["accounts"] = [dict(a) for a in self._email_accounts_data if a.get("address") or a.get("password")]
            _em["active_account"] = _em["address"]
            if hasattr(self, "cmb_email_accounts") and isinstance(cur_idx, int) and 0 <= cur_idx < len(self._email_accounts_data):
                self.cmb_email_accounts.setItemText(cur_idx, f"[{_em['preset']}] {_em['address'] or '(новый ящик)'}")
        _sec = cfg.setdefault("security", {})
        _vt = _sec.setdefault("virustotal", {})
        _vt["api_key"] = self.ed_vt_key.text().strip()
        if hasattr(self, "cb_auto_adapt"):
            _aa_val = bool(self.cb_auto_adapt.isChecked())
            _prev_aa = bool(_sec.get("auto_adapt_whitelist", True))
            _sec["auto_adapt_whitelist"] = _aa_val
            if _aa_val != _prev_aa:
                try:
                    supervisor_mod.set_auto_adapt_enabled(_aa_val, who="settings_save")
                except Exception:
                    pass
        if hasattr(self, "cb_allow_safe_sites"):
            _as_val = bool(self.cb_allow_safe_sites.isChecked())
            _prev_as = bool(_sec.get("allow_all_safe_sites", False))
            _sec["allow_all_safe_sites"] = _as_val
            if _as_val != _prev_as:
                try:
                    supervisor_mod.set_allow_all_safe_sites(_as_val, who="settings_save")
                except Exception:
                    pass
        try:
            supervisor_mod.adapt_whitelist_from_config(cfg, who="settings_save")
            self._refresh_hosts_ui()
        except Exception:
            pass
        cfg["actions"]["confirm_all"] = self.cb_confirm_all.isChecked()
        cfg["privacy"]["block_cloud_on_card_numbers"] = self.cb_privacy.isChecked()
        try:
            interval = max(5, int(self.ed_ss_interval.text()))
        except ValueError:
            interval = 20
        _ss = cfg.setdefault("screensense", {})
        if not isinstance(_ss, dict):
            _ss = {}
            cfg["screensense"] = _ss
        _ss.update({
            "enabled": self.cb_ss_on.isChecked(),
            "watch_interval_sec": interval,
            "vision_enabled": self.cb_vision_on.isChecked(),
            "vision_model": self.cb_vision_model.currentText().strip() or "auto",
        })
        cfg["ui"]["show_avatar"] = self.cb_avatar.isChecked()
        cfg["ui"]["avatar_pin_pos"] = self.cb_avatar_pin.isChecked()
        _sel_avatar = str(self.cmb_avatar_style.currentData() or "android")
        cfg["ui"]["avatar_style"] = _sel_avatar
        if hasattr(self, "cmb_avatar_renderer"):
            cfg["ui"]["avatar_renderer"] = str(self.cmb_avatar_renderer.currentData() or "auto")
        if hasattr(self, "avp_size_slider"):
            cfg["ui"]["avatar_size"] = int(self.avp_size_slider.value())
        if hasattr(self, "avp_cam_cmb"):
            cfg["ui"]["avatar_camera"] = str(self.avp_cam_cmb.currentData() or "portrait")
        _sel_lang = i18nmod.normalize_lang(
            str(self.cmb_ui_lang.currentData() or "ru")
            if hasattr(self, "cmb_ui_lang") else "ru"
        )
        cfg["ui"]["language"] = _sel_lang
        _entry["avatar_style"] = _sel_avatar
        _entry["language"] = _sel_lang
        cfg["ui"]["close_to_tray"] = self.cb_tray.isChecked()
        if hasattr(self, "cb_island"):
            cfg["ui"]["island_enabled"] = self.cb_island.isChecked()
        if hasattr(self, "cb_island_minimal"):
            cfg["ui"]["island_minimal"] = self.cb_island_minimal.isChecked()
        if hasattr(self, "cb_island_pet"):
            cfg["ui"]["island_pet"] = self.cb_island_pet.isChecked()
            if self.island is not None:
                self.island.model.set_pet_enabled(bool(cfg["ui"]["island_pet"]))
                self.island.refresh_display()
        if hasattr(self, "cb_island_fs_hide"):
            cfg["ui"]["island_auto_hide_fs"] = self.cb_island_fs_hide.isChecked()
        if hasattr(self, "cmb_island_screen"):
            cfg["ui"]["island_screen_mode"] = str(self.cmb_island_screen.currentData() or "primary")
        if hasattr(self, "cb_weather_auto"):
            cfg["ui"]["home_weather_auto"] = self.cb_weather_auto.isChecked()
        if hasattr(self, "cb_companion_life"):
            cfg.setdefault("companion_life", {})["enabled"] = self.cb_companion_life.isChecked()
        if hasattr(self, "cb_proactive_followups"):
            cfg.setdefault("companion_life", {})["proactive_chat_followups"] = self.cb_proactive_followups.isChecked()
        if hasattr(self, "cb_proactive_avatar"):
            _pa = self.cb_proactive_avatar.isChecked()
            cfg.setdefault("companion_life", {})["proactive_avatar_initiative"] = _pa
            if self.avatar is not None and hasattr(self.avatar, "set_proactive_initiative"):
                self.avatar.set_proactive_initiative(_pa)
        cfg["ui"]["cursor_glow"] = self.cb_glow.isChecked()
        cfg["ui"]["notify_bubble"] = self.cb_bubble.isChecked()
        # v0.9.4: голос — рот и уши (применяем сразу, без перезапуска)
        cfg["ui"]["voice_reminders"] = self.cb_voice_rem.isChecked()
        cfg["ui"]["voice_input"] = self.cb_voice_in.isChecked()
        # v0.30.5: полный набор настроек голоса и ушей
        _v = cfg.setdefault("voice", {})
        # v0.36.4: движок один — всегда bluetts (в config.json больше не
        # остаётся «kokoro», даже если он был сохранён раньше)
        _v["tts_engine"] = "bluetts"
        _v["wake_enabled"] = self.cb_wake.isChecked()
        _v["wake_word"] = self.ed_wake_word.text().strip() or "ной"
        try:
            _v["silence_finish_s"] = max(0.5, float(self.ed_silence.text()))
        except ValueError:
            pass
        try:
            _v["followup_s"] = max(0.0, min(60.0, float(self.ed_followup.text())))
        except ValueError:
            pass
        _v["stt_model"] = self.cmb_stt_model.currentText().strip() or "auto"
        _v["stt_device"] = str(self.cmb_stt_device.currentData() or "auto")
        _v["tts_device"] = str(self.cmb_tts_device.currentData() or "auto")
        _v["stt_gigaam"] = self.cb_stt_gigaam.isChecked()
        _v["language"] = _sel_lang
        if hasattr(self, "cb_speaches_on"):
            _sp_prev = _v.get("speaches") if isinstance(_v.get("speaches"), dict) else {}
            _v["speaches"] = {
                "enabled": self.cb_speaches_on.isChecked(),
                "base_url": self.ed_speaches_url.text().strip() or "http://127.0.0.1:8000",
                "api_key": str(_sp_prev.get("api_key") or ""),
                "tts_model": self.ed_speaches_model.text().strip() or "speaches-ai/Kokoro-82M-v1.0-ONNX",
                "tts_voice": self.ed_speaches_voice.text().strip() or "af_heart",
                "stt_model": str(_sp_prev.get("stt_model") or "Systran/faster-whisper-small"),
                "use_for_stt": bool(_sp_prev.get("use_for_stt", False)),
            }
        try:
            _v["app_volume"] = max(0.0, min(1.0, float(self.ed_app_vol.text())))
        except ValueError:
            pass
        try:
            _v["volume"] = max(0.0, min(1.0, float(self.ed_voice_vol.text())))
        except ValueError:
            pass
        try:
            _v["voice_speed"] = max(0.7, min(1.4, float(self.ed_voice_speed.text())))
        except ValueError:
            pass
        # Применяем громкость сразу
        if self.speaker is not None:
            try:
                self.speaker.volume = float(_v.get("volume", 1.0))
                self.speaker.app_volume = float(_v.get("app_volume", 1.0))
            except Exception:
                pass
        # Применяем движок речи и выбранные устройства (GPU/CPU) сразу
        _mouth_reloaded = False
        try:
            if ve.ENGINE.ears is not None or ve.ENGINE.mouth is not None:
                _reconf = ve.ENGINE.reconfigure(cfg)
                _mouth_reloaded = bool(_reconf.get("mouth_changed"))
        except Exception:
            try:
                if ve.ENGINE.mouth is not None and hasattr(ve.ENGINE.mouth, "set_speed"):
                    ve.ENGINE.mouth.set_speed(float(_v.get("voice_speed", 1.0)))
            except Exception:
                pass
        # v0.36.4: выбранный голос — id голоса Blue TTS (voice.tts_voice)
        try:
            idx = self.cmb_voice.currentIndex()
            ids = getattr(self, "_voice_ids", [])
            if 0 <= idx < len(ids):
                cfg.setdefault("voice", {})["tts_voice"] = ids[idx]
                _entry["tts_voice"] = ids[idx]
                self.speaker.voice_name = ids[idx]
                if ve.ENGINE.mouth is not None:
                    ve.ENGINE.mouth.set_voice(ids[idx])
        except Exception:
            pass
        self._apply_ui_language(_sel_lang)
        self._update_voice_status()
        self._refresh_hw_status(force=False)
        self._update_storage_label()
        if _mouth_reloaded:
            try:
                QTimer.singleShot(1200, self._update_voice_status)
            except Exception:
                pass
        if self.speaker is not None:
            # v0.30.0 ФИКС: раньше рот отключался ВСЕГДА, когда снималась
            # галочка «Озвучивать напоминания» — и голосовые ответы тоже
            # молчали. Галочка воротит ОЗВУЧИВАНИЕ напоминаний (проверка
            # отдельно в notify.show), а рот остаётся включенным, пока
            # не выключен сам голос (voice.engine = "off").
            self.speaker.enabled = (str(self.cfg.get("voice", {}).get("engine", "auto"))
                                    != "off")
        # v0.9.8: выбранные устройства вывода и микрофона (применяем сразу)
        try:
            cfg["ui"]["audio_output_device"] = self._selected_output_device()
            self.speaker.output_device = cfg["ui"]["audio_output_device"]
            cfg["ui"]["audio_input_device"] = self._selected_input_device()
            # v0.30.0: ИМЯ устройства — главный ключ (индексы PortAudio
            # переезжают при смене набора устройств). Имя уходит в конфиг,
            # и ядро берёт микрофон ПО ИМЕНИ для будилки.
            cfg["ui"]["audio_output_device_name"] = self._selected_output_device_name()
            cfg["ui"]["audio_input_device_name"] = self._selected_input_device_name()
        except Exception:
            pass
        if not self.cb_voice_in.isChecked() and self._listener is not None \
                and self._listener.listening:
            self._listener.stop()
            self._speak_state(False)
        # v0.9.0: масштаб интерфейса + проводник (индекс файлов)
        cfg["ui"]["scale"] = {0: 90, 1: 100, 2: 110, 3: 125}.get(
            self.cmb_scale.currentIndex(), 100)
        cfg["files"] = {
            "index_enabled": self.cb_index.isChecked(),
            "index_roots": [p.strip() for p in self.ed_index_roots.text().split(",")
                            if p.strip()],
            "index_max_files": 0 if int((cfg.get("files", {}) or {}).get("index_max_files", 0) or 0) in (0, 40000, 80000)
                               else int((cfg.get("files", {}) or {}).get("index_max_files", 0)),
            "index_depth": int((cfg.get("files", {}) or {}).get("index_depth", 16) or 16),
            "index_exclude": (cfg.get("files", {}) or {}).get("index_exclude", []),
        }
        if hasattr(self, "cb_relay_on"):
            _rem = cfg.setdefault("remote", {})
            _rel = _rem.setdefault("relay", {})
            _rel["enabled"] = bool(self.cb_relay_on.isChecked())
            _rel["url"] = self.ed_relay_url.text().strip()
            _rel["secret"] = self.ed_relay_secret.text().strip()
            _rel["client_key"] = self.ed_relay_client_key.text().strip()
            _rel["node_id"] = self.ed_relay_node.text().strip() or "default"
        cfg_changed = (cfg != prev_cfg)
        if cfg_changed:
            cfgmod.save(cfg)
            self.bus.send({"type": "config.updated"})
        elif silent:
            return
        _pd = cfg.get("profiles", {}).get("data", {}).get(_active, {})
        _nm = str(_pd.get("user_name") or "")
        self.hero_title.setText(
            f"{greet_word()}{', ' + _nm if _nm else ''}")
        if getattr(self, "_sidebar_collapsed", False):
            self.profile_btn.setToolTip(f"Профиль: {self._profile_v}")
        else:
            self.profile_btn.setText(f"Профиль: {self._profile_v}")
        self._update_know_chips()
        # v0.9.0: масштаб применяем сразу (перезапуск не нужен).
        # v0.9.1: перерисовку оборачиваем в setUpdatesEnabled(False/True) —
        # хозяин жаловался, что после смены масштаба окно «зависало»:
        # теперь кадр пересобирается один раз, без промежуточных перерисовок.
        try:
            new_scale = int(cfg.get("ui", {}).get("scale", 100))
            if new_scale != self._ui_scale:
                self._ui_scale = new_scale
                self.setUpdatesEnabled(False)
                self.setStyleSheet(make_qss(new_scale))
                # v0.9.3: минимум окна растёт вместе с масштабом
                sc = max(0.8, float(new_scale) / 100.0)
                self.setMinimumSize(int(860 * sc), int(560 * sc))
                QApplication.processEvents()
                self.setUpdatesEnabled(True)
                self.update()
        except Exception:
            pass
        # свет у курсора — включается/выключается сразу, без перезапуска
        try:
            want_glow = bool(cfg.get("ui", {}).get("cursor_glow", True))
            if want_glow and self.glow is None:
                cw = self.centralWidget()
                if cw is not None:
                    self.glow = CursorGlow(cw)
                    self.glow.hide()
                    if self._glow_timer2 is None:
                        self._glow_timer2 = QTimer(self)
                        self._glow_timer2.setInterval(100)
                        self._glow_timer2.timeout.connect(self._glow_follow_cursor)
                    self._glow_timer2.start()
            elif not want_glow and self.glow is not None:
                if self._glow_timer2 is not None:
                    self._glow_timer2.stop()
                self.glow.hide()
                self.glow.deleteLater()
                self.glow = None
        except Exception:
            pass

        try:
            if hasattr(self, "cb_island"):
                self._show_island(bool(cfg.get("ui", {}).get("island_enabled", True)))
            if self.island is not None:
                ui_d = cfg.get("ui") or {}
                self.island.model.set_minimal_mode(bool(ui_d.get("island_minimal", False)))
                self.island.model.set_pet_enabled(bool(ui_d.get("island_pet", True)))
                self.island.model.auto_hide_fullscreen = bool(ui_d.get("island_auto_hide_fs", True))
                self.island.model.set_screen_mode(str(ui_d.get("island_screen_mode") or "primary"))
                self.island.place_default()
                self.island.refresh_display()
        except Exception:
            pass

        extra = ""
        modal = False
        try:
            from noah.actions.system import autostart_enabled, setup_autostart
            want = self.cb_autostart.isChecked()
            if want != autostart_enabled():
                res = setup_autostart(want)
                extra = f" Автозапуск: {res}"
                modal = not silent
        except Exception as e:
            extra = f" Автозапуск: не удалось изменить ({e})"
            modal = not silent
        if hasattr(self, "lbl_settings_saved"):
            self.lbl_settings_saved.setText(
                f"Сохранено автоматически в {time.strftime('%H:%M:%S')}." + extra)
        if modal:
            QMessageBox.information(self, "Ной", "Настройки сохранены и отправлены ядру." + extra)
        elif not silent:
            self._toast(APP_NAME, "Настройки сохранены и отправлены ядру." + extra, 4000)
        # v0.9.1: напоминания и архив сразу актуальны (без перезапуска)
        self.bus.send({"type": "reminders.list"})
        self.bus.send({"type": "notifications.list"})

    # ================================================================== АВАТАР / ВЫХОД
    def _bubble_anchor(self) -> QPoint | None:
        """Точка экрана, у которой показывать облачко: аватар (если виден)
        или правый нижний угол экрана."""
        try:
            if self.avatar is not None and self.avatar.isVisible():
                return self.avatar.mapToGlobal(QPoint(self.avatar.width() - 1, 30))
        except Exception:
            pass
        return None

    def _avatar_style_changed(self, _idx: int) -> None:
        """v0.36.4: выбрать аватар из библиотеки Grab3D в реальности.

        Выбранная модель без файлов не притворяется рабочей: аватар
        остаётся прежним, а панель честно говорит «нажмите Установить».
        """
        style = str(self.cmb_avatar_style.currentData() or "android")
        if not alib.is_builtin(style) and not alib.style_ready(style):
            name = alib.MODELS.get(style, {}).get("name", style)
            self._toast(APP_NAME,
                        f"Модель «{name}» ещё не скачана — нажмите "
                        "«Установить выбранный аватар». Пока показываю прежний.",
                        8000)
            self._update_avatar_lib_label()
            return
        if self.avatar is not None:
            if not self.avatar.set_style(style):
                self._toast(APP_NAME,
                            f"Аватар «{style}» не готов — нужны спрайты, 3D-модель или "
                            "портрет. Нажмите «Установить выбранный аватар».", 8000)
                _cur = str(self.avatar._style)
                _idx2 = self.cmb_avatar_style.findData(_cur)
                if _idx2 >= 0:
                    self.cmb_avatar_style.blockSignals(True)
                    self.cmb_avatar_style.setCurrentIndex(_idx2)
                    self.cmb_avatar_style.blockSignals(False)
                return
        alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
        try:
            fresh = cfgmod.load()
            alib.bind_profile_avatar(fresh, getattr(self, "_profile_v", None), style)
            cfgmod.save(fresh)
        except Exception:
            pass
        try:
            alib.set_active(style)
        except Exception:
            pass
        self._update_avatar_lib_label()
        self._sync_avatar_preview()
        self._rebuild_avatar_gallery()

    def _avatar_renderer_changed(self, _idx: int) -> None:
        if not hasattr(self, "cmb_avatar_renderer"):
            return
        rend = str(self.cmb_avatar_renderer.currentData() or "auto").strip().lower()
        self.cfg.setdefault("ui", {})["avatar_renderer"] = rend
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["avatar_renderer"] = rend
            cfgmod.save(fresh)
        except Exception:
            pass
        if self.avatar is not None and hasattr(self.avatar, "set_renderer"):
            actual = self.avatar.set_renderer(rend)
            self._toast(APP_NAME, f"Рендер аватара: {actual} (выбрано {rend}).", 5000)
        if hasattr(self, "avp_rend_cmb"):
            ridx = self.avp_rend_cmb.findData(rend)
            if ridx >= 0:
                self.avp_rend_cmb.blockSignals(True)
                self.avp_rend_cmb.setCurrentIndex(ridx)
                self.avp_rend_cmb.blockSignals(False)
        self._sync_avatar_preview()
        self._update_avatar_lib_label()

    def _avatar_import_vrm(self) -> None:
        """Импортировать собственную 3D-модель (.vrm / .glb / .gltf / .obj / .fbx)."""
        try:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Импорт 3D-аватара (.vrm / .glb / .gltf / .obj)",
                str(Path.home()),
                "3D-аватары (*.vrm *.glb *.gltf *.obj *.fbx);;Все файлы (*)",
            )
        except Exception:
            path = ""
        if not path:
            return
        try:
            info = alib.register_custom(path)
            style = str(info["style"])
            alib.set_active(style)
            alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
            try:
                fresh = cfgmod.load()
                alib.bind_profile_avatar(fresh, getattr(self, "_profile_v", None), style)
                cfgmod.save(fresh)
            except Exception:
                pass
            self._refresh_avatar_combo(select_style=style)
            if self.avatar is not None:
                self.avatar.set_style(style)
            self._update_avatar_lib_label()
            self._sync_avatar_preview()
            self._rebuild_avatar_gallery()
            self._toast(APP_NAME, f"3D-модель «{style}» ({info['format'].upper()}) подключена к профилю.", 6000)
        except Exception as exc:
            self._toast(APP_NAME, f"Импорт модели не удался: {exc}", 7000)

    def _on_ui_lang_combo_changed(self) -> None:
        """Мгновенно применить выбранный язык интерфейса без ожидания таймера автосохранения."""
        if not hasattr(self, "cmb_ui_lang") or self.cmb_ui_lang is None:
            return
        code = i18nmod.normalize_lang(
            str(self.cmb_ui_lang.currentData() or "ru"), default="ru"
        )
        try:
            self.cfg.setdefault("ui", {})["language"] = code
        except Exception:
            pass
        if code != getattr(self, "_ui_lang", "ru"):
            self._apply_ui_language(code)

    def _apply_ui_language(self, lang: str) -> None:
        """Применить локализацию интерфейса (все 7 языков из STRINGS) на лету."""
        code = i18nmod.normalize_lang(lang, default="ru")
        self._ui_lang = code
        try:
            self.setWindowTitle(i18nmod.tr("app.title", code))
        except Exception:
            pass
        page_i18n_keys = {
            0: "nav.home",
            1: "nav.chat",
            2: "nav.remind",
            3: "nav.memory",
            4: "nav.tools",
            5: "nav.settings",
            6: "nav.journal",
            7: "nav.profiles",
            8: "nav.contacts",
            9: "nav.skills",
            10: "nav.projects",
            11: "nav.files",
            12: "nav.mind",
            13: "nav.studio",
            14: "nav.appgen",
            15: "nav.archmap",
            16: "nav.security",
            17: "nav.automation",
            18: "nav.search_agents",
            19: "nav.mind_pro",
            20: "nav.avatar",
            21: "nav.support",
        }
        for b in getattr(self, "nav_buttons", []) or []:
            try:
                pidx = int(b.property("page") or 0)
                hub_lbl = str(b.property("hub_label") or "")
                key = page_i18n_keys.get(pidx, "")
                lbl = hub_lbl if (code == "ru" and hub_lbl) else (i18nmod.tr(key, code) if key else hub_lbl)
                if lbl:
                    b.setProperty("label", lbl)
                    b.setToolTip(lbl)
                    if not getattr(self, "_sidebar_collapsed", False):
                        b.setText(lbl)
            except Exception:
                pass
        for sb in getattr(self, "_subtab_buttons", []) or []:
            try:
                pidx = int(sb.property("page") or 0)
                key = page_i18n_keys.get(pidx, "")
                lbl = i18nmod.tr(key, code) if key else ""
                if lbl:
                    sb.setText(lbl)
            except Exception:
                pass
        if hasattr(self, "stack") and self.stack is not None:
            for pidx, key in page_i18n_keys.items():
                if pidx == 0:
                    continue
                try:
                    pg = self.stack.widget(pidx)
                    if pg is not None:
                        cap = pg.findChild(QLabel, "page")
                        if cap is not None:
                            cap.setText(i18nmod.tr(key, code))
                except Exception:
                    pass
        if code == "ru":
            for g_lbl, g_txt in zip(getattr(self, "_nav_group_labels", []) or [],
                                    ("· НОЙ", "· ТВОРЧЕСТВО И ИНСТРУМЕНТЫ", "· СИСТЕМА")):
                try:
                    g_lbl.setText(g_txt)
                except Exception:
                    pass
        else:
            _group_keys = ("nav.group.noah", "nav.group.pro", "nav.group.system")
            for g_lbl, g_key in zip(getattr(self, "_nav_group_labels", []) or [], _group_keys):
                try:
                    g_lbl.setText(i18nmod.tr(g_key, code))
                except Exception:
                    pass
        if hasattr(self, "titlebar"):
            try:
                if hasattr(self.titlebar, "sub"):
                    self.titlebar.sub.setText(i18nmod.tr("title.sub", code))
                if hasattr(self.titlebar, "search"):
                    self.titlebar.search.setPlaceholderText(i18nmod.tr("title.search", code))
                if hasattr(self.titlebar, "guard_btn"):
                    _hn = len(supervisor_mod.get_allowed_hosts())
                    _gtxt = i18nmod.tr("guard.chip", code, n=_hn).replace("🛡", "").strip()
                    self.titlebar.guard_btn.setText(_gtxt)
                    self.titlebar.guard_btn.setToolTip(i18nmod.tr("guard.chip_tip", code))
            except Exception:
                pass
        if hasattr(self, "_side_speak") and self._side_speak is not None:
            try:
                if not getattr(self, "_sidebar_collapsed", False):
                    self._side_speak.setText(i18nmod.tr("btn.speak", code))
            except Exception:
                pass
        if hasattr(self, "input") and self.input is not None:
            try:
                self.input.setPlaceholderText(i18nmod.tr("chat.placeholder", code))
            except Exception:
                pass
        if hasattr(self, "send_btn") and self.send_btn is not None:
            try:
                self.send_btn.setText(i18nmod.tr("btn.send", code))
                self.send_btn.adjustSize()
            except Exception:
                pass
        if hasattr(self, "cancel_btn") and self.cancel_btn is not None:
            try:
                self.cancel_btn.setText(i18nmod.tr("btn.stop", code))
            except Exception:
                pass
        if hasattr(self, "_side_ears") and self._side_ears is not None:
            try:
                self._set_ears_state(bool(self.cfg.get("voice", {}).get("wake_enabled", True)))
            except Exception:
                pass
        if hasattr(self, "profile_btn") and self.profile_btn is not None:
            try:
                _ptip = i18nmod.tr("btn.profile_prefix", code, profile=self._profile_v).replace("👤", "").strip()
                self.profile_btn.setToolTip(_ptip)
                if not getattr(self, "_sidebar_collapsed", False):
                    self.profile_btn.setText(_ptip)
            except Exception:
                pass
        if hasattr(self, "_side_collapse_btn") and self._side_collapse_btn is not None:
            try:
                _c = bool(getattr(self, "_sidebar_collapsed", False))
                self._side_collapse_btn.setToolTip(
                    i18nmod.tr("side.expand" if _c else "side.collapse", code))
            except Exception:
                pass
        for wdg, key, kind in getattr(self, "_i18n_bindings", []) or []:
            if wdg is None or not key:
                continue
            try:
                val = i18nmod.tr(key, code)
                if kind == "placeholder" and hasattr(wdg, "setPlaceholderText"):
                    wdg.setPlaceholderText(val)
                elif kind == "tooltip" and hasattr(wdg, "setToolTip"):
                    wdg.setToolTip(val)
                elif kind == "title" and hasattr(wdg, "setTitle"):
                    wdg.setTitle(val)
                elif kind.startswith("tab:") and hasattr(wdg, "setTabText"):
                    _tidx = int(kind.split(":", 1)[1])
                    wdg.setTabText(_tidx, val)
                elif kind.startswith("combo:") and hasattr(wdg, "setItemText"):
                    _cidx = int(kind.split(":", 1)[1])
                    wdg.setItemText(_cidx, val)
                elif kind == "text" and hasattr(wdg, "setText"):
                    wdg.setText(val)
            except Exception:
                pass
        if hasattr(self, "cmb_teach_recipe") and self.cmb_teach_recipe is not None:
            try:
                from noah.teach_overlay import localized_recipe_title
                for _ri in range(self.cmb_teach_recipe.count()):
                    _rid = str(self.cmb_teach_recipe.itemData(_ri) or "")
                    if _rid:
                        self.cmb_teach_recipe.setItemText(_ri, localized_recipe_title(_rid, code))
            except Exception:
                pass
        if getattr(self, "island", None) is not None and hasattr(self.island, "set_language"):
            try:
                self.island.set_language(code)
            except Exception:
                pass
        if getattr(self, "_teach_overlay", None) is not None and hasattr(self._teach_overlay, "set_language"):
            try:
                self._teach_overlay.set_language(code)
            except Exception:
                pass
        if hasattr(self, "_last_status_state"):
            try:
                self._set_status(self._last_status_state)
            except Exception:
                pass
        if code == "ru":
            try:
                ui_tooltips.apply_panel_tooltips(self)
            except Exception:
                pass
        else:
            try:
                ui_tooltips.clear_auto_tooltips(self)
            except Exception:
                pass

    def _update_avatar_lib_label(self) -> None:
        """Строка о библиотеке: сколько моделей, что у выбранной есть."""
        try:
            style = str(self.cmb_avatar_style.currentData() or "android")
            ready, total = alib.installed_count()
            rend_mode = (
                self.avatar.renderer_mode()
                if (self.avatar is not None and hasattr(self.avatar, "renderer_mode"))
                else ("web3d" if alib.web3d_ready() else "qpainter")
            )
            if alib.is_builtin(style):
                desc = alib.MODELS.get(style, {}).get("desc", "")
                self.lbl_avatar_lib.setText(
                    f"Встроенный аватар ({style}): {desc} "
                    f"Рендер сейчас: {rend_mode}. В библиотеке {total} моделей, готово {ready}."
                )
                return
            m = alib.MODELS.get(style, {})
            parts = [f"{m.get('name', style)} — {m.get('desc', '')}".strip()]
            have = []
            if alib.portrait_ready(style):
                have.append("портрет")
            mp = alib.resolve_3d_model_path(style) or alib.model_path(style)
            if mp is not None:
                have.append(f"3D {mp.suffix.upper().lstrip('.')}")
            if alib.sprites_ready(style):
                have.append("спрайты состояний")
            parts.append("установлено: " + (", ".join(have) if have else "ничего"))
            parts.append(f"рендер: {rend_mode}")
            if m.get("license"):
                parts.append(f"лицензия {m.get('license', 'CC0 1.0')}")
            parts.append(f"в библиотеке {total} моделей, готово {ready}")
            self.lbl_avatar_lib.setText(". ".join(parts) + ".")
        except Exception:
            pass

    def _refresh_avatar_combo(self, select_style: str | None = None) -> None:
        """Обновить список моделей в выпадающем списке аватара (без « — не установлен» для готовых)."""
        if not hasattr(self, "cmb_avatar_style"):
            return
        cur = select_style or str(
            self.cmb_avatar_style.currentData()
            or self.cfg.get("ui", {}).get("avatar_style", "android")
        )
        self.cmb_avatar_style.blockSignals(True)
        try:
            self.cmb_avatar_style.clear()
            for _m in alib.list_models():
                _mark = "" if _m.get("ready") else " — не установлен"
                self.cmb_avatar_style.addItem(f"{_m['name']}{_mark}", _m["style"])
            idx = self.cmb_avatar_style.findData(cur)
            if idx >= 0:
                self.cmb_avatar_style.setCurrentIndex(idx)
        finally:
            self.cmb_avatar_style.blockSignals(False)

    def _avatar_install(self, explicit_style: str | None = None) -> None:
        """Скачать выбранную опциональную модель каталога (VRoid / Quaternius / Grab3D CC0).

        В фоновом потоке: 3D-модель, портрет и генерация спрайтов состояний;
        результат возвращается в Qt-поток строго через сигнал avatar_install_done.
        """
        style = str(explicit_style or self.cmb_avatar_style.currentData() or "android")
        if alib.is_builtin(style):
            self._toast(APP_NAME, "Встроенный 3D-персонаж уже готов — скачивание не требуется.",
                        5000)
            return
        is_os_model = style in alib.ONLINE_OPENSOURCE_MODELS
        if not is_os_model and not alib.is_grab3d_style(style):
            self._toast(APP_NAME, f"Модели «{style}» нет в каталоге для скачивания.", 6000)
            return
        spec = alib.MODELS.get(style, {})
        name = str(spec.get("name", style))
        lic = str(spec.get("license") or "CC0 1.0")
        self.btn_avatar_install.setEnabled(False)
        self.btn_avatar_install.setText("Скачиваю…")
        try:
            self._show_banner(
                APP_NAME,
                f"Аватар «{name}»: скачиваю 3D-модель ({lic})…",
                15000,
            )
        except Exception:
            pass

        def _worker() -> None:
            portrait_ok = False
            model_ok = False
            sprites_ok = False
            last_err = ""
            try:
                if is_os_model:
                    if not alib.model_ready(style):
                        try:
                            alib.download_model(
                                style,
                                on_done=lambda k, ok, note: None,
                            )
                        except Exception as _me:          # noqa: BLE001
                            last_err = f"{type(_me).__name__}: {_me}"
                    model_ok = alib.model_ready(style)
                    if model_ok and not alib.portrait_ready(style):
                        try:
                            alib.download_portrait(style)
                        except Exception:
                            pass
                    portrait_ok = alib.portrait_ready(style)
                else:
                    try:
                        alib.download_portrait(style)
                        portrait_ok = alib.portrait_ready(style)
                    except Exception as _pe:                  # noqa: BLE001
                        last_err = f"{type(_pe).__name__}: {_pe}"
                    if not alib.model_ready(style):
                        for variant in ("rigged", "light", "glb"):
                            try:
                                alib.download_model(style, variant,
                                                    only_variant=True,
                                                    on_done=lambda k, ok, note: None)
                                if alib.model_ready(style):
                                    model_ok = True
                                    break
                            except Exception as _me:          # noqa: BLE001
                                last_err = f"{type(_me).__name__}: {_me}"
                    else:
                        model_ok = True
                        if not alib.model_has_skeleton(style):
                            try:
                                alib.download_model(style, "rigged",
                                                    force=True, only_variant=True,
                                                    on_done=lambda k, ok, note: None)
                            except Exception as _me:          # noqa: BLE001
                                last_err = f"{type(_me).__name__}: {_me}"
                if model_ok:
                    try:
                        sprites_ok = alib.run_render_sprites(style=style)
                    except Exception:
                        sprites_ok = False
            except Exception as e:                        # noqa: BLE001
                last_err = f"{type(e).__name__}: {e}"
            self.avatar_install_done.emit(
                (style, name, portrait_ok, model_ok, sprites_ok, last_err)
            )

        threading.Thread(target=_worker, daemon=True,
                         name="avatar-install").start()

    def _avatar_install_done(self, style: str, name: str, portrait_ok: bool,
                             model_ok: bool, last_err: str) -> None:
        """Совместимая обёртка — переадресует итог установки аватара через Qt-сигнал."""
        self.avatar_install_done.emit(
            (style, name, portrait_ok, model_ok, bool(alib.sprites_ready(style)), last_err)
        )

    def _avatar_install_done_ui(self, payload: object) -> None:
        """Итог установки аватара — строго в GUI-потоке Qt."""
        try:
            style, name, portrait_ok, model_ok, sprites_ok, last_err = payload
        except Exception:
            return
        try:
            self.btn_avatar_install.setEnabled(True)
            self.btn_avatar_install.setText("Установить выбранный аватар")
        except Exception:
            pass
        if not (portrait_ok or model_ok):
            self._toast(APP_NAME,
                        f"Модель «{name}» не скачалась — проверьте интернет "
                        + (f"({last_err[:90]})" if last_err else ""), 9000)
            return
        try:
            alib.set_active(style)
        except Exception:
            pass
        try:
            fresh_cfg = cfgmod.load()
            fresh_cfg.setdefault("ui", {})["avatar_style"] = style
            alib.bind_profile_avatar(fresh_cfg, getattr(self, "_profile_v", None), style)
            cfgmod.save(fresh_cfg)
            self.cfg = fresh_cfg
        except Exception:
            self.cfg.setdefault("ui", {})["avatar_style"] = style
            alib.bind_profile_avatar(self.cfg, getattr(self, "_profile_v", None), style)
        self._refresh_avatar_combo(select_style=style)
        if self.avatar is not None:
            self.avatar.set_style(style)
        self._update_avatar_lib_label()
        self._sync_avatar_preview()
        self._rebuild_avatar_gallery()
        lic = str(alib.MODELS.get(style, {}).get("license") or "CC0 1.0")
        if sprites_ok:
            self._toast(APP_NAME,
                        f"Аватар «{name}» готов полностью: портрет, модель и "
                        f"спрайты состояний ({lic}).", 9000)
        else:
            why = ("портрет и 3D-модель" if (portrait_ok and model_ok)
                   else ("портрет (превью)" if portrait_ok else "3D-модель"))
            self._toast(APP_NAME,
                        f"Аватар «{name}» установлен ({lic}): {why}. Спрайты "
                        "состояний не сделаны — нужны trimesh и Pillow "
                        "(pip install trimesh Pillow).", 11000)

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

    def _open_n8n_setup_dialog(self, detail: str = "") -> None:
        """Дружественное окно настройки n8n вместо красной ошибки при недоступном сервисе."""
        try:
            from noah.actions import n8n as _n8n_mod
        except Exception:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Подключение n8n")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        info = QLabel(
            str(detail or "").strip()
            or "Локальный сервис n8n сейчас не отвечает. Укажите адрес и API-ключ, "
               "либо запустите n8n (например: npx n8n или Docker)."
        )
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        cur_cfg = (cfgmod.load().get("n8n") or {})
        ed_url = QLineEdit(str(cur_cfg.get("base_url") or "http://127.0.0.1:5678"))
        ed_key = QLineEdit(str(cur_cfg.get("api_key") or ""))
        ed_key.setEchoMode(QLineEdit.Password)
        ed_key.setPlaceholderText("необязательно для локального n8n без авторизации")
        form.addRow("Адрес n8n (URL):", ed_url)
        form.addRow("API-ключ:", ed_key)
        lay.addLayout(form)
        status_lbl = QLabel("")
        status_lbl.setWordWrap(True)
        lay.addWidget(status_lbl)
        btns = QHBoxLayout()
        btn_test = QPushButton("Проверить и сохранить")
        btn_close = QPushButton("Закрыть")
        btn_close.setObjectName("ghost")
        btns.addStretch(1)
        btns.addWidget(btn_test)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        def _save_and_test() -> None:
            url = ed_url.text().strip() or "http://127.0.0.1:5678"
            key = ed_key.text().strip()
            saved = _n8n_mod.save_config(base_url=url, api_key=key)
            self.cfg = cfgmod.load()
            self.bus.send({"type": "config.updated"})
            alive = _n8n_mod._ping(saved)
            if alive:
                status_lbl.setText("✔ Подключено к n8n и сохранено.")
                self._toast(APP_NAME, "n8n подключён и сохранён.", 4000)
                dlg.accept()
                self.bus.send({"type": "quick.run", "name": "n8n", "args": {"action": "workflows"}})
            else:
                msg_txt = _n8n_mod._unavailable_message(saved)
                status_lbl.setText(f"Настройки сохранены. {msg_txt}")

        btn_test.clicked.connect(_save_and_test)
        btn_close.clicked.connect(dlg.reject)
        dlg.exec()

    def _speaker_started(self) -> None:
        try:
            self.voice_mouth_busy.emit(True)
        except Exception:
            pass
        self.bus.send({"type": "voice.mouth_start"})

    def _speaker_idle(self) -> None:
        try:
            self.voice_mouth_busy.emit(False)
        except Exception:
            pass
        self.bus.send({"type": "voice.mouth_end"})

    def _on_mouth_busy(self, busy: bool) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_speaking"):
            self.avatar.set_speaking(bool(busy))
            if busy and getattr(self.avatar, "emotion", "") == "neutral":
                if hasattr(self.avatar, "set_emotion"):
                    self.avatar.set_emotion("happy", duration_s=2.8)
        if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
            self.avatar.set_audio_beat(0.55 if busy else 0.0)
        if self.island is not None:
            try:
                self.island.model.set_speaking(bool(busy), 0.72 if busy else 0.0)
                self.island.refresh_display()
            except Exception:
                pass

    def _apply_teach_state(self, msg: dict) -> None:
        """Показать или обновить оверлей пошагового обучения Teach Me + живой фокус на UI."""
        try:
            active = bool(msg.get("active"))
            ov = getattr(self, "_teach_overlay", None)
            if not active:
                if getattr(self, "_teach_expanded_island", False) and self.island is not None:
                    self._teach_expanded_island = False
                    try:
                        if not self.island.model.pinned and hasattr(self.island, "_set_expanded"):
                            self.island._set_expanded(False)
                    except Exception:
                        pass
                if ov is not None:
                    ov.apply_state(msg)
                return
            lang = str(msg.get("lang") or getattr(self, "_ui_lang", "ru") or "ru")
            if ov is None:
                from noah.teach_overlay import create_spotlight_overlay
                ov = create_spotlight_overlay()
                ov.next_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "next", "lang": getattr(self, "_ui_lang", "ru")})
                )
                ov.prev_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "prev", "lang": getattr(self, "_ui_lang", "ru")})
                )
                ov.close_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "stop"})
                )
                self._teach_overlay = ov
            if hasattr(ov, "set_language"):
                ov.set_language(lang)

            cur = dict(msg.get("current") or {})
            step_id = str(cur.get("step_id") or "")
            hint = str(cur.get("target_hint") or "")
            island_tab = str(cur.get("island_tab") or "").strip()
            expand_island = bool(cur.get("expand_island"))

            def _global_rect(w):
                if w is None or not hasattr(w, "isVisible") or not w.isVisible():
                    return None
                try:
                    tl = w.mapToGlobal(QPoint(0, 0))
                    return [int(tl.x()), int(tl.y()), max(40, int(w.width())), max(32, int(w.height()))]
                except Exception:
                    return None

            if hint == "island" or expand_island or island_tab:
                if self.island is None:
                    self._show_island(True)
                isl = self.island
                if isl is not None:
                    try:
                        if island_tab and hasattr(isl, "set_active_tab"):
                            isl.set_active_tab(island_tab)
                        elif island_tab and hasattr(isl.model, "set_active_tab"):
                            isl.model.set_active_tab(island_tab)
                        if expand_island and not getattr(isl, "_expanded", False):
                            self._teach_expanded_island = True
                            if hasattr(isl, "_set_expanded"):
                                isl._set_expanded(True)
                        elif hasattr(isl, "refresh_display"):
                            isl.refresh_display()
                        isl.show()
                        isl.raise_()
                        live_r = _global_rect(isl)
                        if live_r is not None:
                            cur["rect"] = live_r
                    except Exception:
                        pass
            else:
                if getattr(self, "_teach_expanded_island", False) and self.island is not None:
                    self._teach_expanded_island = False
                    try:
                        if not self.island.model.pinned and hasattr(self.island, "_set_expanded"):
                            self.island._set_expanded(False)
                    except Exception:
                        pass
                if self.isVisible():
                    target_w = None
                    try:
                        if step_id == "chat" or hint == "chat_input":
                            self._switch_page(self.PAGE_CHAT)
                            target_w = getattr(self, "input", None)
                        elif step_id == "memory":
                            self._switch_page(self.PAGE_MEMORY)
                            target_w = getattr(self, "sidebar", None)
                        elif step_id in ("settings_island", "qr"):
                            self._switch_page(self.PAGE_SETTINGS)
                            if hasattr(self, "_settings_tabs") and self._settings_tabs is not None:
                                self._settings_tabs.setCurrentIndex(1)
                                target_w = self._settings_tabs
                        elif step_id in ("canvas", "kanban") and hasattr(self, "PAGE_AUTOMATION"):
                            self._switch_page(self.PAGE_AUTOMATION)
                            target_w = getattr(self, "stack", None)
                        elif hint == "sidebar":
                            target_w = getattr(self, "sidebar", None)
                        elif hint == "center":
                            target_w = getattr(self, "stack", None)
                    except Exception:
                        target_w = None
                    live_r = _global_rect(target_w)
                    if live_r is not None:
                        cur["rect"] = live_r

            msg_for_ov = dict(msg)
            msg_for_ov["lang"] = lang
            msg_for_ov["current"] = cur
            ov.apply_state(msg_for_ov)
            try:
                ov.raise_()
            except Exception:
                pass
        except Exception as exc:
            log.debug("teach overlay error: %s", exc)

    def _speaker_emotion(self, emotion: str) -> None:
        try:
            self.voice_avatar_emotion.emit(str(emotion or "neutral"))
        except Exception:
            pass

    def _on_avatar_emotion_gui(self, emotion: str) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_emotion"):
            self.avatar.set_emotion(str(emotion or "neutral"), duration_s=3.5)

    def _refresh_persona_combo(self, items: list | None = None,
                               active: str | None = None) -> None:
        if not hasattr(self, "cmb_persona"):
            return
        if items is None or active is None:
            try:
                from noah import personas as _personas_mod
                items = _personas_mod.list_personas()
                active = _personas_mod.active_slug()
            except Exception:
                items = items or []
                active = active or ""
        self.cmb_persona.blockSignals(True)
        try:
            self.cmb_persona.clear()
            self.cmb_persona.addItem("По умолчанию (обычный Ной)", "")
            for it in items:
                slug = str(it.get("slug") or "")
                name = str(it.get("name") or slug)
                if slug:
                    self.cmb_persona.addItem(name, slug)
            idx = self.cmb_persona.findData(str(active or ""))
            self.cmb_persona.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cmb_persona.blockSignals(False)

    def _persona_changed(self, _idx: int) -> None:
        if not hasattr(self, "cmb_persona"):
            return
        slug = str(self.cmb_persona.currentData() or "").strip()
        if slug:
            self.bus.send({"type": "persona.set", "slug": slug})
        else:
            self.bus.send({"type": "persona.off"})

    def _persona_import(self) -> None:
        try:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Импорт карточки персонажа",
                str(Path.home()),
                "Карточки персонажей (*.json *.png);;Все файлы (*)",
            )
        except Exception:
            path = ""
        if path:
            self.bus.send({"type": "persona.import", "path": path})

    def _persona_off(self) -> None:
        self.bus.send({"type": "persona.off"})

    def _samurai_install(self) -> None:
        """Совместимость: старое имя кнопки — установка выбранной модели."""
        self._avatar_install()

    def _show_avatar(self, show: bool) -> None:
        # Гарантия одного окна-аватара на экране (чистим любые осиротевшие копии)
        try:
            for w in list(QApplication.topLevelWidgets()):
                if isinstance(w, Avatar) and w is not self.avatar:
                    w.hide()
                    w.close()
                    w.deleteLater()
        except Exception:
            pass
        if show and self.avatar is None:
            size = int(self.cfg.get("ui", {}).get("avatar_size", 150))
            fps = int(self.cfg.get("ui", {}).get("avatar_fps", 20))
            rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto")
            cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait")
            roam = bool(self.cfg.get("ui", {}).get("avatar_roaming", True))
            perch = bool(self.cfg.get("ui", {}).get("avatar_perch", True))
            _cfg_style = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
            self.avatar = Avatar(
                size=size,
                fps=fps,
                renderer=rend,
                camera_mode=cam,
                roaming=roam,
                perching=perch,
                style=_cfg_style,
            )
            if self.avatar._style != _cfg_style and (not alib.is_builtin(_cfg_style) or _cfg_style != "android"):
                try:
                    from noah import journal
                    journal.log("аватар",
                                f"аватар «{_cfg_style}» в конфиге, но файлов "
                                "нет (ни портрета, ни спрайтов) — оставляю "
                                "встроенного андроида")
                except Exception:
                    pass
            self.avatar.openPanelRequested.connect(self._raise_panel)
            self.avatar.openGalleryRequested.connect(lambda: (self._raise_panel(), self._switch_page(self.PAGE_AVATAR)))
            self.avatar.sizeChanged.connect(self._on_avatar_size_changed)
            self.avatar.cameraModeChanged.connect(self._on_avatar_camera_changed)
            self.avatar.roamingChanged.connect(self._on_avatar_roaming_toggled)
            if hasattr(self.avatar, "perchingChanged"):
                self.avatar.perchingChanged.connect(self._on_avatar_perching_toggled)
            if hasattr(self.avatar, "proactiveClicked"):
                self.avatar.proactiveClicked.connect(self._on_avatar_proactive_clicked)
            if hasattr(self.avatar, "set_proactive_initiative"):
                _pa = bool((self.cfg.get("companion_life") or {}).get("proactive_avatar_initiative", True))
                self.avatar.set_proactive_initiative(_pa)
            if getattr(self, "_mood_snapshot", None) and hasattr(self.avatar, "set_mood"):
                self.avatar.set_mood(str(self._mood_snapshot.get("mood") or "calm"))
            self.avatar.hideRequested.connect(self.avatar.hide)
            self.avatar.quitRequested.connect(self._quit_app)
            self.avatar.place_default()
            self.avatar.show()
        elif not show and self.avatar is not None:
            try:
                self.avatar.shutdown_web3d()
            except Exception:
                pass
            self.avatar.close()
            self.avatar = None
        if hasattr(self, "avp_cb_show"):
            self.avp_cb_show.blockSignals(True)
            self.avp_cb_show.setChecked(bool(show))
            self.avp_cb_show.blockSignals(False)

    def _show_island(self, show: bool) -> None:
        """Показать или скрыть плавающий Островок Ноя сверху экрана."""
        try:
            if show and self.island is None:
                from noah.ui.island import create_island_widget
                isl = create_island_widget()
                isl.open_panel_requested.connect(self._raise_panel)
                if hasattr(isl, "chat_focus_requested"):
                    isl.chat_focus_requested.connect(self._focus_chat_from_island)
                isl.mic_toggle_requested.connect(self._ears_clicked)
                isl.media_command_requested.connect(
                    lambda cmd: self.bus.send({"type": "home.action", "action": "media", "command": cmd})
                )
                isl.reminder_done_requested.connect(
                    lambda rid: self.bus.send({"type": "home.action", "action": "reminder_done", "id": int(rid)})
                )
                isl.hide_requested.connect(self._hide_island_from_widget)
                if hasattr(isl, "proactive_action_requested"):
                    isl.proactive_action_requested.connect(self._execute_proactive_action)
                if hasattr(isl, "proactive_dismissed"):
                    isl.proactive_dismissed.connect(self._on_island_proactive_dismissed)
                if getattr(self, "_mood_snapshot", None) and hasattr(isl.model, "set_mood"):
                    isl.model.set_mood(str(self._mood_snapshot.get("mood") or "calm"))
                isl.files_dropped.connect(
                    lambda paths: self.bus.send({"type": "home.action", "action": "shelf_add", "paths": list(paths)})
                )
                isl.volume_step_requested.connect(
                    lambda step: self.bus.send({"type": "home.action", "action": "volume_step", "delta": int(step)})
                )
                isl.brightness_step_requested.connect(
                    lambda step: self.bus.send({"type": "home.action", "action": "brightness_step", "delta": int(step)})
                )
                isl.pomodoro_toggle_requested.connect(self._toggle_island_pomodoro)
                isl.shelf_clear_requested.connect(
                    lambda: self.bus.send({"type": "home.action", "action": "shelf_clear"})
                )
                if hasattr(isl, "shelf_remove_requested"):
                    isl.shelf_remove_requested.connect(
                        lambda name: self.bus.send({"type": "home.action", "action": "shelf_remove", "name": str(name)})
                    )
                if hasattr(isl, "keep_awake_toggled"):
                    isl.keep_awake_toggled.connect(
                        lambda en, mins: self.bus.send({
                            "type": "home.action",
                            "action": "keep_awake",
                            "enabled": bool(en),
                            "duration_min": int(mins or 0),
                        })
                    )
                if hasattr(isl, "clipboard_refresh_requested"):
                    isl.clipboard_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "clipboard_list"})
                    )
                if hasattr(isl, "shelf_refresh_requested"):
                    isl.shelf_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "shelf_list"})
                    )
                if hasattr(isl, "timers_refresh_requested"):
                    isl.timers_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "timers_list"})
                    )
                if hasattr(isl, "clipboard_copy_requested"):
                    isl.clipboard_copy_requested.connect(
                        lambda txt: self.bus.send({"type": "home.action", "action": "clipboard_copy", "text": str(txt)})
                    )
                if hasattr(isl, "app_mixer_refresh_requested"):
                    isl.app_mixer_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "app_mixer_list"})
                    )
                if hasattr(isl, "app_volume_requested"):
                    isl.app_volume_requested.connect(
                        lambda app, lvl, muted: self.bus.send({
                            "type": "home.action",
                            "action": "app_mixer_set",
                            "app_name": str(app),
                            "level": int(lvl) if lvl is not None else None,
                            "muted": muted,
                        })
                    )
                if hasattr(isl, "color_pick_requested"):
                    isl.color_pick_requested.connect(self._island_pick_color)
                if hasattr(isl, "screen_translate_requested"):
                    isl.screen_translate_requested.connect(
                        lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))
                    )
                if hasattr(isl, "dictation_toggle_requested"):
                    isl.dictation_toggle_requested.connect(lambda: self._dictate_clicked("active_window"))
                if hasattr(isl, "park_current_requested"):
                    isl.park_current_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "park_current"})
                    )
                if hasattr(isl, "open_pairdrop_requested"):
                    isl.open_pairdrop_requested.connect(self._open_mobile_remote_clicked)
                if hasattr(isl, "lock_screen_requested"):
                    isl.lock_screen_requested.connect(
                        lambda: self.bus.send({"type": "quick.run", "name": "lock_screen"})
                    )
                if hasattr(isl, "open_palette_requested"):
                    isl.open_palette_requested.connect(self._open_quick_palette)
                if hasattr(isl, "confirm_decision_requested"):
                    isl.confirm_decision_requested.connect(self._on_island_confirm_decision)
                if hasattr(isl, "timer_action_requested"):
                    isl.timer_action_requested.connect(self._on_island_timer_action)
                if hasattr(isl, "settings_changed"):
                    isl.settings_changed.connect(self._on_island_settings_changed)

                ui_cfg = self.cfg.get("ui") or {}
                isl.model.wake_enabled = bool(self.cfg.get("voice", {}).get("wake_enabled", True))
                isl.model.set_minimal_mode(bool(ui_cfg.get("island_minimal", False)))
                isl.model.set_pet_enabled(bool(ui_cfg.get("island_pet", True)))
                isl.model.auto_hide_fullscreen = bool(ui_cfg.get("island_auto_hide_fs", True))
                isl.model.set_screen_mode(str(ui_cfg.get("island_screen_mode") or "primary"))
                isl.model.set_pinned(bool(ui_cfg.get("island_pinned", False)))
                try:
                    from noah.island_tools import get_keep_awake_controller
                    ka = get_keep_awake_controller().status()
                    isl.model.set_keep_awake(bool(ka.get("enabled")), str(ka.get("remaining_str") or ""))
                except Exception:
                    pass
                if self._reminders_cache:
                    isl.model.set_reminders(self._reminders_cache)
                if isinstance(getattr(self, "_home_widgets_cache", None), dict) and self._home_widgets_cache.get("media"):
                    isl.model.set_media(self._home_widgets_cache["media"])
                if hasattr(isl, "set_language"):
                    isl.set_language(getattr(self, "_ui_lang", "ru"))
                isl.place_default()
                isl.refresh_display()
                if isl.model.pinned:
                    isl._set_expanded(True)
                isl.show()
                self.island = isl
                self.bus.send({"type": "home.action", "action": "shelf_list"})
                self.bus.send({"type": "home.action", "action": "clipboard_list"})
                self.bus.send({"type": "home.action", "action": "telemetry_sample"})
                self.bus.send({"type": "home.action", "action": "timers_list"})
            elif show and self.island is not None:
                if hasattr(self.island, "set_user_hidden"):
                    self.island.set_user_hidden(False)
                self.island.place_default()
                self.island.show()
                self.island.raise_()
                self.island.refresh_display()
            elif not show and self.island is not None:
                try:
                    self.island.close()
                except Exception:
                    pass
                self.island = None
        except Exception as exc:
            log.debug("island toggle error: %s", exc)
            self.island = None
        if hasattr(self, "act_island"):
            self.act_island.blockSignals(True)
            self.act_island.setChecked(bool(show))
            self.act_island.blockSignals(False)

    def _focus_chat_from_island(self) -> None:
        """Поднять окно Ноя прямо на страницу диалога и поставить фокус на ввод."""
        try:
            self._raise_panel()
            self._switch_page(self.PAGE_CHAT)
            if hasattr(self, "input"):
                self.input.setFocus()
        except Exception as exc:
            log.debug("focus chat from island error: %s", exc)

    def _toggle_island_pomodoro(self) -> None:
        if self.island is None:
            return
        snap = self.island.model.pomodoro_snapshot()
        if not snap.get("active"):
            try:
                from noah.ui.island import _island_pack
                lbl = _island_pack(getattr(self, "_ui_lang", "ru"))["menu"]["focus_lbl"]
            except Exception:
                lbl = "Фокус"
            self.island.model.start_pomodoro(minutes=25, label=lbl)
        elif snap.get("paused"):
            self.island.model.resume_pomodoro()
        else:
            self.island.model.pause_pomodoro()
        self.island.refresh_display()

    def _on_island_timer_action(self, action: str, data: dict) -> None:
        """Синхронизировать действия таймеров Островка с core TimerManager."""
        if not isinstance(data, dict):
            data = {}
        act = str(action or "").strip().lower()
        if act == "start":
            self.bus.send({
                "type": "home.action",
                "action": "timer_start",
                "id": str(data.get("id") or ""),
                "minutes": data.get("minutes", 5),
                "label": str(data.get("label") or "Таймер"),
            })
        elif act == "toggle":
            tid = str(data.get("timer_id") or data.get("id") or "")
            if tid:
                self.bus.send({"type": "home.action", "action": "timer_toggle", "id": tid})
        elif act == "remove":
            tid = str(data.get("timer_id") or data.get("id") or "")
            if tid:
                self.bus.send({"type": "home.action", "action": "timer_delete", "id": tid})

    def _hide_island_from_widget(self) -> None:
        if hasattr(self, "cb_island"):
            self.cb_island.blockSignals(True)
            self.cb_island.setChecked(False)
            self.cb_island.blockSignals(False)
        self._show_island(False)
        self._on_island_settings_changed({"island_enabled": False})

    def _island_pick_color(self) -> None:
        """Захватить HEX/RGB цвета пикселя под курсором (clean-room пипетка)."""
        try:
            from noah.island_tools import pick_screen_color
            info = pick_screen_color(copy_to_clipboard=True)
            if info.get("ok"):
                hex_c = str(info.get("hex") or "#38BDF8")
                rgb_c = str(info.get("rgb") or "")
                if self.island is not None:
                    self.island.model.set_last_color(info)
                    self.island.model.push_hud(
                        "🎨",
                        f"Цвет {hex_c}",
                        f"{rgb_c} · скопировано в буфер",
                        ttl_sec=4.0,
                        accent=hex_c,
                    )
                    self.island.refresh_display()
                self._toast("Пипетка Ноя", f"{hex_c} ({rgb_c}) скопирован в буфер.", 3500)
            elif self.island is not None:
                self.island.model.push_hud("🎨", "Пипетка недоступна", str(info.get("error") or ""), ttl_sec=2.5, accent="#F59E0B")
                self.island.refresh_display()
        except Exception as exc:
            log.debug("color picker error: %s", exc)

    def _on_island_settings_changed(self, patch: dict) -> None:
        """Синхронизировать быстрые настройки из контекстного меню Островка в конфиг и контролы."""
        if not isinstance(patch, dict):
            return
        try:
            ui_d = self.cfg.setdefault("ui", {})
            for k, v in patch.items():
                ui_d[k] = v
            if "island_minimal" in patch and hasattr(self, "cb_island_minimal"):
                self.cb_island_minimal.blockSignals(True)
                self.cb_island_minimal.setChecked(bool(patch["island_minimal"]))
                self.cb_island_minimal.blockSignals(False)
            if "island_pet" in patch and hasattr(self, "cb_island_pet"):
                self.cb_island_pet.blockSignals(True)
                self.cb_island_pet.setChecked(bool(patch["island_pet"]))
                self.cb_island_pet.blockSignals(False)
            if "island_auto_hide_fs" in patch and hasattr(self, "cb_island_fs_hide"):
                self.cb_island_fs_hide.blockSignals(True)
                self.cb_island_fs_hide.setChecked(bool(patch["island_auto_hide_fs"]))
                self.cb_island_fs_hide.blockSignals(False)
            if "island_screen_mode" in patch and hasattr(self, "cmb_island_screen"):
                idx = self.cmb_island_screen.findData(str(patch["island_screen_mode"]))
                if idx >= 0:
                    self.cmb_island_screen.blockSignals(True)
                    self.cmb_island_screen.setCurrentIndex(idx)
                    self.cmb_island_screen.blockSignals(False)
            from noah import config as cfgmod
            fresh = cfgmod.load()
            fresh.setdefault("ui", {}).update(patch)
            cfgmod.save(fresh)
        except Exception as exc:
            log.debug("island settings sync error: %s", exc)

    def _island_media_tick(self) -> None:
        """Редкий тихий опрос статуса плеера, полки и таймеров, пока Островок видим на экране."""
        try:
            if self.island is not None and self.island.isVisible():
                self.bus.send({"type": "home.action", "action": "media", "force": True})
                expanded = bool(getattr(self.island, "_expanded", False))
                tab = str(getattr(self.island.model, "active_tab", "home") or "home")
                if expanded and tab == "shelf":
                    self.bus.send({"type": "home.action", "action": "shelf_list"})
                if (expanded and tab == "timers") or bool(getattr(self.island.model, "timers", None)):
                    self.bus.send({"type": "home.action", "action": "timers_list"})
        except Exception:
            pass

    def _set_idle_timers_active(self, active: bool) -> None:
        """При свёрнутом/скрытом окне останавливать высокочастотные таймеры экономии ради."""
        for tname in ("_sensor_timer", "_glow_timer2", "_glow_timer", "_home_timer"):
            t = getattr(self, tname, None)
            if t is None:
                continue
            try:
                if active and not t.isActive():
                    if tname == "_glow_timer2" and getattr(self, "glow", None) is None:
                        continue
                    t.start()
                elif not active and t.isActive():
                    t.stop()
            except Exception:
                pass

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.WindowStateChange:
            if not self.isMinimized() and self.isVisible():
                self._was_maximized = self.isMaximized()
                self._set_idle_timers_active(True)
            elif self.isMinimized():
                self._set_idle_timers_active(False)
            self._sync_avatar_overlap()
        elif event.type() in (QEvent.WindowActivate, QEvent.WindowDeactivate):
            self._sync_avatar_overlap()
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        self._set_idle_timers_active(not self.isMinimized())
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused") and getattr(self, "stack", None) is not None:
            prev.set_paused(self.stack.currentIndex() != self.PAGE_AVATAR)
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._set_idle_timers_active(False)
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused"):
            prev.set_paused(True)
        self._sync_avatar_overlap()
        super().hideEvent(event)

    def _sync_avatar_overlap(self) -> None:
        """Держать десктопного 3D-персонажа видимым поверх окна без автоскрытия.

        В режиме прозрачности кликов (по умолчанию) мышь проходит сквозь персонажа,
        так что он может спокойно жить поверх угла окна и оставаться на месте
        при активации панели.
        """
        av = getattr(self, "avatar", None)
        if av is None:
            return
        try:
            self._avatar_auto_hidden = False
            if bool(self.cfg.get("ui", {}).get("show_avatar", True)):
                if not av.isVisible():
                    av.show()
                av.raise_()
        except Exception:
            pass

    def _raise_panel(self) -> None:
        if getattr(self, "_was_maximized", False) or self.isMaximized():
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._sessions_refresh.start()

    def _quit_app(self) -> None:
        self._really_quit = True
        try:
            if getattr(self, "_ipc_raise", None) is not None:
                self._ipc_raise.stop()
        except Exception:
            pass
        self.bus.stop()
        NotificationBubble.close_all()
        if getattr(self, "_avp_preview", None) is not None:
            try:
                self._avp_preview.shutdown_web3d()
            except Exception:
                pass
        if self.avatar:
            try:
                self.avatar.shutdown_web3d()
            except Exception:
                pass
            self.avatar.close()
            self.avatar = None
        if self.island:
            try:
                self.island.close()
            except Exception:
                pass
            self.island = None
        if getattr(self, "_translator_popup", None) is not None:
            try:
                self._translator_popup.close()
            except Exception:
                pass
            self._translator_popup = None
        if getattr(self, "_quick_palette", None) is not None:
            try:
                self._quick_palette.close()
            except Exception:
                pass
            self._quick_palette = None
        if getattr(self, "_dictation_mgr", None) is not None:
            try:
                self._dictation_mgr.stop()
            except Exception:
                pass
        if getattr(self, "_help_controller", None) is not None:
            try:
                self._help_controller.deactivate()
            except Exception:
                pass
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._remember_geometry()
        if getattr(self, "_help_controller", None) is not None:
            try:
                self._help_controller.deactivate()
            except Exception:
                pass
        if self._really_quit or not self.cb_tray.isChecked() or self.tray is None:
            try:
                if getattr(self, "_ipc_raise", None) is not None:
                    self._ipc_raise.stop()
            except Exception:
                pass
            # v0.9.4: тихо останавливаем голос (уши и рот)
            try:
                if self._listener is not None:
                    self._listener.stop()
            except Exception:
                pass
            try:
                self.speaker.stop()
            except Exception:
                pass
            self.bus.stop()
            if getattr(self, "_avp_preview", None) is not None:
                try:
                    self._avp_preview.shutdown_web3d()
                except Exception:
                    pass
            if self.avatar:
                try:
                    self.avatar.shutdown_web3d()
                except Exception:
                    pass
                self.avatar.close()
            if self.island:
                try:
                    self.island.close()
                except Exception:
                    pass
                self.island = None
            if getattr(self, "_translator_popup", None) is not None:
                try:
                    self._translator_popup.close()
                except Exception:
                    pass
                self._translator_popup = None
            if getattr(self, "_dictation_mgr", None) is not None:
                try:
                    self._dictation_mgr.stop()
                except Exception:
                    pass
            super().closeEvent(event)
            return
        event.ignore()
        self.hide()
        self._toast(APP_NAME, "Я свёрнут в трей и продолжаю работать. Кликните по иконке, чтобы открыть панель.", 4000)


def run_app(port: int, start_hidden: bool = False) -> int:
    # v0.9.17: панель — тоже под присмотром чёрного ящика (в dev-режиме это
    # отдельный процесс; в exe hook уже стоит — установка идемпотентна)
    try:
        journal.install_excepthook()
        journal.log("панель", "интерфейс запускается…")
    except Exception:
        pass
    # QtWebEngine требует AA_ShareOpenGLContexts до создания QApplication и
    # мягких GPU-флагов, чтобы две WebGL-сцены не роняли драйвер на Windows.
    try:
        QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    except Exception:
        pass
    if not os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS"):
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
            "--disable-gpu-sandbox --ignore-gpu-blocklist --enable-webgl"
        )
    if sys.platform == "win32" and "QT_LOGGING_RULES" not in os.environ:
        os.environ["QT_LOGGING_RULES"] = "qt.qpa.window=false"
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    try:
        app.setWindowIcon(QIcon(str(__import__("pathlib").Path(__file__).resolve().parent.parent.parent / "Noah.png")))
    except Exception:
        pass
    try:
        panel = Panel(port)
    except Exception as _exc:            # v0.36.2: окно не собралось
        # Два раза подряд (иконки, whitelist host) панель падала ВНУТРИ
        # конструктора — хозяин видел только «ФАТАЛЬНО: запуск Ной.exe»
        # с трейсбеком без объяснения. Теперь причина названа человеческим
        # языком, а Ной честно продолжает работать в консольном режиме
        # (ядро и голос уже подняты) — вместо полного отказа запуска.
        detail = f"{type(_exc).__name__}: {_exc}"
        try:
            journal.error("панель", "интерфейс не собрался", detail=detail,
                          exc=_exc)
        except Exception:
            pass
        print("Панель не открылась: " + detail)
        print("Ной продолжает работать в консольном режиме. Пришлите "
              "этот текст в чат — файл data\\crash\\crash_*.log уже создан.")
        return 2
    if start_hidden:
        panel.hide()
    else:
        panel.show()
    try:
        journal.log("панель", "интерфейс готов")
    except Exception:
        pass
    rc = app.exec()
    try:
        journal.close_native_faulthandler()
    except Exception:
        pass
    return rc

