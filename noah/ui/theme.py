"""Тема интерфейса Noah (Aurora): цветовые токены, QSS-шаблон, make_qss.

Вынесено из ``noah.ui.panel``: страницы настроек и другие модули UI
будут переиспользовать тему без импортного цикла через панель.
"""
from __future__ import annotations

import re

from noah.ui import icons as _icons

# ============================================================ цветовые токены
# Aurora: сливовые поверхности, светлая лаванда и тёплые нейтральные цвета.
BG0 = "#120c19"        # --bg-0   тёмная слива (шапка, док, борта)
BG1 = "#160f20"        # --bg-1   глубокий фон окна
BG2 = "#21172d"        # --bg-2   поля ввода, попапы, меню
BG3 = "#2b2038"        # --bg-3   поверхности карточек, пилюли, ховеры
ACCENT = "#a86fd0"     # --accent (сиреневый — основной акцент)
ACCENT_LIGHT = "#d8aff4"  # светлая лаванда для акцентов и ховеров
ACCENT_2 = "#7950a2"   # фиолетовый для градиентов
ACCENT_TEXT = "#efdcff"
# Дополнительные акценты для статусов и интерактивности
OK_GREEN = "#34d399"       # успешно / вкл
WARN_AMBER = "#fbbf24"     # ожидание / предупреждение
ERR_RED = "#f87171"        # ошибка / выкл
TEXT0 = "#f8effb"
TEXT1 = "#e9dbf1"
TEXT2 = "#ad9cb8"
BORDER = "rgba(216, 175, 244, 0.24)"
BORDER_STRONG = "rgba(196, 154, 227, 0.42)"
SURFACE_GLASS = (
    "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
    "stop:0 rgba(43, 32, 56, 0.82), stop:1 rgba(35, 25, 47, 0.80))"
)

_BODY_FAMILIES = ("Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", "Liberation Sans")
_DISPLAY_FAMILIES = ("Georgia", "Noto Serif", "DejaVu Serif", "Liberation Serif")
# Cyrillic letters used in Russian, Ukrainian and Kazakh, in addition to Latin.
_UI_GLYPHS = "AaÉñÄЁёЄєІіЇїҐґӘәҒғҚқҢңӨөҰұҮүҺһ"


def aurora_font_families() -> tuple[str, str]:
    """Select installed UI faces with Latin and Cyrillic coverage.

    The stylesheet is also imported by non-GUI processes and Qt-free tests.
    Do not touch the platform font database unless a GUI application exists.
    """
    try:
        from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics, QGuiApplication
        if not isinstance(QGuiApplication.instance(), QGuiApplication):
            return "sans-serif", "serif"
        installed = {name.casefold(): name for name in QFontDatabase.families()}

        def select(candidates, fallback):
            for candidate in candidates:
                family = installed.get(candidate.casefold())
                if family is not None:
                    metrics = QFontMetrics(QFont(family))
                    if all(metrics.inFontUcs4(ord(char)) for char in _UI_GLYPHS):
                        return family
            return fallback

        return select(_BODY_FAMILIES, "sans-serif"), select(_DISPLAY_FAMILIES, "serif")
    except (ImportError, AttributeError, RuntimeError, TypeError):
        return "sans-serif", "serif"


# Шаблон темы 2026: токены @...@ заменяются на значения выше.
_QSS_TEMPLATE = """
* { outline: none; }
QWidget { color: @TEXT0@; font-size: 14px; background: transparent;
         font-family: '@BODY_FONT@'; }
QMainWindow { background: @BG1@; }
QLabel { background: transparent; }

/* ---------- шапка окна (52px glass command bar) ---------- */
QFrame#titlebar { background: rgba(18, 12, 25, 0.94); border: none; border-bottom: 1px solid @BORDER@; }
QLabel#brand { font-size: 15px; font-weight: 800; letter-spacing: 3px; color: @ACCENT_TEXT@; }
QLabel#brandSub { color: @TEXT2@; font-size: 12px; font-weight: 500; }
QLineEdit#search { background: rgba(33, 23, 45, 0.90); border: 1px solid @BORDER@; border-radius: 14px;
                   padding: 7px 16px; color: @TEXT0@; font-size: 13px; }
QLineEdit#search:focus { border: 1px solid @ACCENT@; background: #30213e; }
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
QPushButton#wbtn:hover { background: rgba(216, 175, 244, 0.12); color: #ffffff; }
QPushButton#wbtnClose { background: transparent; border: none; border-radius: 10px;
                        padding: 5px 10px; color: @TEXT1@; font-size: 13px; font-weight: 600; }
QPushButton#wbtnClose:hover { background: #e81123; color: #ffffff; }
QPushButton#viewer_open_btn, QPushButton#help_mode_btn {
    background: rgba(43, 32, 56, 0.85); border: 1px solid @BORDER@;
    border-radius: 10px; padding: 3px 6px; color: @TEXT1@;
    font-size: 13px; font-weight: 700;
}
QPushButton#viewer_open_btn:hover, QPushButton#help_mode_btn:hover {
    background: rgba(216, 175, 244, 0.16); border: 1px solid @BORDER_STRONG@; color: #ffffff;
}
QPushButton#help_mode_btn:checked {
    background: rgba(168, 111, 208, 0.28); border: 1px solid @ACCENT_LIGHT@; color: #ffffff;
}
QListWidget#searchPop { background: @BG2@; border: 1px solid @BORDER_STRONG@;
                        border-radius: 12px; color: @TEXT0@; }
QListWidget#searchPop::item { padding: 7px 10px; border-radius: 7px; }
QListWidget#searchPop::item:selected { background: #533b67; color: #ffffff; }
QListWidget#searchPop::item:hover:!selected { background: #352745; }

/* ---------- левый navigation rail ---------- */
QFrame#sidebar { background: rgba(22, 15, 32, 0.92); border: none; border-right: 1px solid @BORDER@; }
QLabel#navGroup { color: @TEXT2@; font-size: 10px; font-weight: 700;
                  letter-spacing: 0.6px; padding: 12px 8px 4px 12px; }
QPushButton#nav { background: transparent; color: @TEXT1@; text-align: left;
                  padding: 10px 14px; border-radius: 12px; border: 1px solid transparent;
                  font-weight: 600; font-size: 14px; }
QPushButton#nav:hover { background: rgba(216, 175, 244, 0.09); color: #ffffff;
                        border: 1px solid @BORDER@; }
QPushButton#nav:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                          stop:0 rgba(168, 111, 208, 0.22), stop:1 rgba(121, 80, 162, 0.14));
                          border: 1px solid @BORDER_STRONG@;
                          border-left: 3px solid @ACCENT_LIGHT@; color: #ffffff; }
QPushButton#nav:checked:disabled { color: @TEXT0@; }
QLabel#miniState { color: @TEXT2@; font-size: 11px; }

/* ---------- нижний стеклянный Command Dock ---------- */
QFrame#commandDock { background: rgba(18, 12, 25, 0.94); border: none;
                     border-top: 1px solid rgba(216, 175, 244, 0.22); }
QPushButton#dockBtn { background: rgba(43, 32, 56, 0.85); color: @TEXT1@;
                      border: 1px solid @BORDER@; border-radius: 11px;
                      padding: 6px 12px; font-size: 12px; font-weight: 600; }
QPushButton#dockBtn:hover { background: rgba(168, 111, 208, 0.18);
                          border: 1px solid @BORDER_STRONG@; color: #ffffff; }
QPushButton#dockBtn:checked { background: rgba(168, 111, 208, 0.24);
                            border: 1px solid @ACCENT_LIGHT@; color: #ffffff; }
QLabel#dockPill { background: rgba(43, 32, 56, 0.72); border: 1px solid @BORDER@;
                  border-radius: 10px; padding: 4px 10px; color: @TEXT1@;
                  font-size: 11px; font-weight: 600; }

/* ---------- акцентные чипы и быстрые кнопки ---------- */
QLabel#iconChip { background: rgba(168, 111, 208, 0.14); border: 1px solid @BORDER@;
                  border-radius: 12px; color: @ACCENT_TEXT@; font-size: 16px; }
QPushButton#chipBtn { background: rgba(33, 23, 45, 0.92); color: @TEXT1@; border: 1px solid @BORDER@;
                      border-radius: 12px; padding: 6px 6px; font-size: 11px;
                      font-weight: 600; text-align: left; }
QPushButton#chipBtn:hover { background: rgba(168, 111, 208, 0.16);
                          border: 1px solid @BORDER_STRONG@; color: #ffffff; }
QPushButton#chipBtn:checked { background: rgba(168, 111, 208, 0.24);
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
QPushButton:disabled { background: #2a2132; color: @TEXT2@; }
QPushButton#ghost { background: rgba(43, 32, 56, 0.85); border: 1px solid @BORDER@; color: @TEXT1@;
                    border-radius: 11px; }
QPushButton#ghost:hover { border: 1px solid @BORDER_STRONG@; color: #ffffff;
                          background: rgba(168, 111, 208, 0.12); }
QPushButton#ghost:pressed { background: rgba(168, 111, 208, 0.22); }
QPushButton#ghost:checked { border: 1px solid @ACCENT_LIGHT@; color: #ffffff;
                            background: rgba(168, 111, 208, 0.22); }
QPushButton#miniGhost { background: rgba(43, 32, 56, 0.85); border: 1px solid @BORDER@; color: @TEXT1@;
                        border-radius: 9px; padding: 4px 11px; font-size: 12px;
                        font-weight: 600; }
QPushButton#miniGhost:hover { border: 1px solid @BORDER_STRONG@; color: #ffffff;
                              background: rgba(168, 111, 208, 0.14); }
QPushButton#miniGhost:checked { border: 1px solid @ACCENT_LIGHT@; color: #ffffff;
                                background: rgba(168, 111, 208, 0.24); }
QPushButton#danger { background: rgba(239, 68, 68, 0.12);
                     border: 1px solid rgba(239, 68, 68, 0.30); color: #fca5a5;
                     border-radius: 11px; }
QPushButton#danger:hover { background: rgba(239, 68, 68, 0.22); color: #ffffff; }

/* ---------- Bento карточки ---------- */
QFrame#card { background: @SURFACE_GLASS@;
              border: 1px solid @BORDER@; border-radius: 19px; }
QFrame#card:hover { border: 1px solid @BORDER_STRONG@;
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(55, 39, 71, 0.96), stop:1 rgba(40, 28, 53, 0.96)); }
QFrame#heroCard { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                  stop:0 rgba(168, 111, 208, 0.22), stop:0.52 rgba(43, 32, 56, 0.94),
                  stop:1 rgba(121, 80, 162, 0.26));
                  border: 1px solid rgba(216, 175, 244, 0.38); border-radius: 18px; }
QFrame#cardActive { background: rgba(168, 111, 208, 0.14); border: 2px solid @ACCENT@;
                    border-radius: 16px; }
QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: @BG3@; }
QSlider::sub-page:horizontal { border-radius: 3px; background: @ACCENT@; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -5px 0; border-radius: 8px;
                             background: #ffffff; border: 2px solid @ACCENT@; }
QLabel#heroTitle { font-size: 25px; font-weight: 800; color: #ffffff; }
QLabel#heroSub { color: @TEXT1@; font-size: 13px; }
QLabel#page { font-family: '@DISPLAY_FONT@'; font-size: 30px; font-weight: 400; color: @TEXT0@; }
QLabel#pageSub { color: @TEXT2@; font-size: 13px; }
QLabel#statValue { font-size: 25px; font-weight: 800; color: #ffffff; }
QLabel#statLabel { color: @TEXT2@; font-size: 12px; }
QLabel#groupTitle { color: #dbc0ee; font-size: 11px; font-weight: 700;
                    letter-spacing: 1.6px; }
QLabel#chip { background: rgba(168, 111, 208, 0.14); border: 1px solid @BORDER@;
              border-radius: 10px; padding: 5px 12px; color: @ACCENT_TEXT@;
              font-size: 12px; font-weight: 600; }
QFrame#prefCell { background: rgba(168, 111, 208, 0.07); border: 1px solid @BORDER@;
                  border-radius: 11px; }
QFrame#prefCell:hover { border: 1px solid @BORDER_STRONG@; }
QLabel#miniLog { color: @TEXT2@; font-family: 'Cascadia Code', 'Consolas', monospace;
                 font-size: 11px; }
QLabel#sysLine { color: @TEXT1@; font-size: 13px; }
QLabel#dot { color: #34d399; font-size: 12px; }

/* ---------- прогресс-бары ---------- */
QProgressBar { background: rgba(216, 175, 244, 0.12); border: none;
               border-radius: 6px; min-height: 10px; max-height: 10px; }
QProgressBar::chunk { border-radius: 6px;
                      background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                      stop:0 @ACCENT@, stop:1 @ACCENT_2@); }

QFrame#auroraHistory, QFrame#auroraToolGroup {
    background: rgba(43, 32, 56, 0.72); border: none; border-radius: 22px;
}
QPushButton#auroraTool {
    background: rgba(70, 53, 94, 0.45); border: 1px solid transparent;
    border-radius: 17px; color: @TEXT0@; padding: 10px 14px; text-align: left;
}
QPushButton#auroraPinEditor { background: rgba(70, 53, 94, 0.65); color: @TEXT0@;
    border: 1px solid @BORDER@; border-radius: 13px; padding: 7px 27px 7px 11px; }
QPushButton#auroraPinEditor:hover { background: #49345b; }
QPushButton#auroraPinEditor:focus, QPushButton#auroraTool:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraPinEditor::menu-indicator {
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 13px; height: 13px; right: 7px; @CHEVRON_ARROW@
}
QLabel#auroraHistoryHeading { color: @TEXT2@; font-size: 10px; font-weight: 700;
    padding: 0 0 0 3px; }
QLabel#auroraHistoryCount { background: #40304f; color: @TEXT1@;
    border-radius: 8px; padding: 3px 7px; font-size: 11px; }
QLabel#auroraToolCount {
    background: rgba(113, 77, 146, 0.48); color: @TEXT0@;
    border-radius: 12px; padding: 6px 12px;
}
QPushButton#auroraTool:checked { background: rgba(113, 77, 146, 0.48); color: @TEXT0@; }
QPushButton#auroraQuick {
    color: @TEXT1@; background: rgba(22, 15, 33, 150);
    border: 1px solid @BORDER@; border-radius: 13px; padding: 7px 13px;
}
QPushButton#auroraQuick:hover, QPushButton#auroraQuick:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraStarter {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #49345b, stop:1 #2e223e);
    border: 1px solid transparent; border-radius: 18px; padding: 12px 17px;
    min-height: 32px; text-align: left; color: @TEXT0@;
}
QPushButton#auroraStarter:hover { background: #534067; }
QPushButton#auroraStarter:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraChatControl {
    background: rgba(43, 32, 56, 0.82); color: @TEXT1@;
    border: 1px solid transparent; border-radius: 14px;
    padding: 4px 12px; text-align: center;
}
QPushButton#auroraChatControl:checked { background: #49345b; color: @TEXT0@; }
QPushButton#auroraChatControl:hover:hover { background: #382846; color: @TEXT0@; }
QPushButton#auroraChatControl:focus:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraChatControl[auroraCompact="true"] { padding: 0; }
QPushButton#auroraFileNav { background: #2b2038; color: @TEXT1@;
    border: 1px solid @BORDER@; border-radius: 9px; padding: 0; }
QPushButton#auroraFileNav:hover { background: #49345b; }
QPushButton#auroraFileNav:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraFileNav:disabled { background: transparent; color: @TEXT2@; }
QPushButton#auroraExport, QPushButton#auroraFilePlaces { background: rgba(70, 53, 94, 0.60); color: @TEXT0@;
    border: 1px solid transparent; border-radius: 13px; padding: 6px 22px 6px 12px; }
QPushButton#auroraExport:hover, QPushButton#auroraFilePlaces:hover { background: #49345b; }
QPushButton#auroraExport:focus, QPushButton#auroraFilePlaces:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraExport::menu-indicator, QPushButton#auroraFilePlaces::menu-indicator {
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 13px; height: 13px; right: 6px; @CHEVRON_ARROW@
}
QFrame#auroraDock { background: #24192f; border: 1px solid @BORDER@; border-radius: 34px; }
QFrame#auroraDock QToolButton {
    background: transparent; color: @TEXT1@; border: 1px solid transparent;
    border-radius: 21px; padding: 7px 12px;
}
QFrame#auroraDock QToolButton:checked { background: #40304f; color: @TEXT0@; }
QFrame#auroraDock QToolButton:hover, QFrame#auroraDock QToolButton:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraTool:hover, QPushButton#auroraTool:focus {
    border-color: @ACCENT_LIGHT@; background: rgba(70, 53, 94, 0.80);
}

QLabel#auroraGreeting { color: @TEXT0@; font-family: '@DISPLAY_FONT@'; font-size: 56px; font-weight: 400; }
QLabel#auroraWelcomeHint { color: @TEXT1@; font-size: 15px; }
QLabel#auroraEmptyTitle { color: @TEXT0@; font-family: '@DISPLAY_FONT@'; font-size: 28px; }
QPushButton#auroraLatest {
    background: #40304f; color: @TEXT0@; border: 1px solid @BORDER_STRONG@;
    border-radius: 18px; padding: 0px; font-size: 18px;
}
QPushButton#auroraLatest:hover, QPushButton#auroraLatest:focus {
    background: #523b67; border-color: @ACCENT_LIGHT@;
}
QPushButton#auroraCategory {
    background: transparent; color: @TEXT1@; border: 1px solid transparent;
    border-radius: 12px; padding: 6px 12px;
}
QPushButton#auroraCategory:checked { background: #40304f; color: @TEXT0@; }
QPushButton#auroraCategory:hover, QPushButton#auroraCategory:focus { border-color: @ACCENT_LIGHT@; }
QGroupBox[auroraSettingTarget="true"] { border-color: @ACCENT_LIGHT@; }

QCheckBox#auroraFileScope { color: @TEXT1@; padding: 0 4px; }
QCheckBox#auroraFileScope:disabled { color: @TEXT2@; }
QFrame#auroraReminderComposer, QStackedWidget#auroraReminderCards {
    background: rgba(43, 32, 56, 0.76); border-radius: 14px; }
QDialog#auroraReminderEditor { background: #1b1424; }
QLabel#auroraReminderEditorHeading { color: @TEXT0@; font-family: Georgia, "Times New Roman", serif;
    font-size: 23px; }
QDateTimeEdit#auroraReminderDate { color: @TEXT0@; background: #261c31;
    border: 1px solid @BORDER@; border-radius: 10px; padding: 7px 10px; }
QDateTimeEdit#auroraReminderDate::drop-down { subcontrol-origin: padding;
    subcontrol-position: center right; width: 30px; border: none; }
QDateTimeEdit#auroraReminderDate::down-arrow { width: 13px; height: 13px; @CHEVRON_ARROW@ }
QPushButton#auroraReminderPreset { background: #2b2038; color: @TEXT1@;
    border: 1px solid @BORDER@; border-radius: 12px; padding: 3px 10px; }
QPushButton#auroraReminderPreset:hover { background: #49345b; }
QPushButton#auroraReminderPreset:focus { border-color: @ACCENT_LIGHT@; }
QDateTimeEdit#auroraReminderDate:focus { border-color: @ACCENT_LIGHT@; }
QLabel#auroraReminderPreview { color: @ACCENT_LIGHT@; background: transparent; }
QPushButton#auroraReminderDelete { background: rgba(239, 68, 68, 0.12);
    color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.38); }
QPushButton#auroraReminderDelete:disabled { background: #21192a; color: @TEXT2@;
    border: 1px solid @BORDER@; }
QListWidget#auroraReminderList { background: transparent; border: none; }
QListWidget#auroraReminderList::item { padding: 7px 12px; margin: 3px 5px; border-radius: 10px; }
QListWidget#auroraReminderList::item:selected { background: #49345b; color: @TEXT0@; }
QLabel#auroraFileStateTitle { background: transparent; color: @TEXT0@;
    font-family: Georgia, "Times New Roman", serif; font-size: 23px; }
QStackedWidget#auroraFileSearchPane, QTreeView#auroraFileTree {
    background: rgba(43, 32, 56, 0.70); border: 1px solid transparent; border-radius: 15px;
}
QListWidget#auroraFileResults { background: transparent; border: none; padding: 3px; }
QFrame#auroraArtifact { background: rgba(43, 32, 56, 0.85); border: none; border-radius: 19px; }
QTextBrowser#auroraArtifactView { background: rgba(18, 12, 25, 0.68); border: none;
    border-radius: 11px; padding: 8px; }
QTextBrowser#auroraTranscript { background: transparent; border: none; padding: 0; }

/* Shared glass composer, used on landing and in the dialog. */
QFrame#auroraComposer {
    background: rgba(70, 53, 94, 178);
    border: 1px solid rgba(216, 175, 244, 0.34);
    border-radius: 23px;
}
QFrame#auroraComposer QLineEdit, QFrame#auroraComposer QLineEdit:focus {
    background: transparent; border: none; color: @TEXT0@; padding: 8px 12px;
}
QPushButton#auroraSend {
    background: @ACCENT_LIGHT@; color: #422d56; border-radius: 18px; padding: 0 12px;
}
QPushButton#auroraAttachment {
    background: rgba(70, 53, 94, 0.68); color: @TEXT0@;
    border: 1px solid transparent; border-radius: 12px; padding: 5px 9px;
}
QPushButton#auroraAttachment:hover { background: #534067; }
QPushButton#auroraAttachment:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraAttachment[missing="true"] { color: #ffc8a0; background: #4a2e37; }
QLabel#auroraAttachmentWarning { color: #ffc8a0; font-size: 12px; padding: 2px 3px; }
QPushButton#auroraSmallClose {
    background: rgba(70, 53, 94, 0.58); color: @TEXT1@;
    border: 1px solid transparent; border-radius: 9px; padding: 0;
}
QPushButton#auroraSmallClose:hover { background: #49345b; }
QPushButton#auroraSmallClose:focus { border-color: @ACCENT_LIGHT@; }
QPushButton#auroraSend:hover { background: @ACCENT_TEXT@; }
QPushButton#auroraSend:focus { border: 2px solid white; }

/* ---------- поля ввода и списки ---------- */
QTextBrowser, QPlainTextEdit {
    background: @BG2@; border: 1px solid @BORDER@; border-radius: 12px;
    padding: 10px 14px; color: @TEXT0@; selection-background-color: rgba(168, 111, 208, 0.36);
}
QLineEdit, QComboBox {
    background: @BG2@; border: 1px solid @BORDER@; border-radius: 11px;
    padding: 5px 12px; color: @TEXT0@; selection-background-color: rgba(168, 111, 208, 0.36);
}
QComboBox {
    padding: 6px 30px 6px 12px; min-height: 20px;
}
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right; width: 26px;
    border-left: 1px solid @BORDER@; border-top-right-radius: 11px;
    border-bottom-right-radius: 11px; background: rgba(168, 111, 208, 0.10);
}
QComboBox::down-arrow { width: 12px; height: 12px; @CHEVRON_ARROW@ }
QComboBox QLineEdit {
    border: none; background: transparent; padding: 0px; border-radius: 0px;
}

QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextBrowser:focus {
    border: 1px solid @ACCENT@; background: #30213e; }
QComboBox QAbstractItemView { background: @BG2@; color: @TEXT0@; border: 1px solid @BORDER_STRONG@;
    border-radius: 11px; selection-background-color: rgba(168, 111, 208, 0.32);
    padding: 6px 6px; outline: none; }
QComboBox QAbstractItemView::item { padding: 7px 12px; min-height: 24px; border-radius: 7px; }
QListWidget { background: transparent; border: none; color: @TEXT1@; }
QListWidget::item { padding: 9px 12px; border-radius: 10px; margin: 1px 2px; }

QListWidget::item:hover { background: rgba(216, 175, 244, 0.10); color: @TEXT0@; }
QListWidget::item:selected { background: rgba(168, 111, 208, 0.22); color: #ffffff; }
QListWidget::indicator { width: 16px; height: 16px; border-radius: 5px;
                         border: 1px solid rgba(216, 175, 244, 0.45); background: @BG2@; }
QListWidget::indicator:hover { border: 1px solid @ACCENT@; }
QListWidget::indicator:checked { background: @ACCENT@; border-color: @ACCENT@;
                                 @CHECK_IMG@ }
QTreeView { background: @BG2@; alternate-background-color: rgba(255, 255, 255, 0.03);
            border: 1px solid @BORDER@; border-radius: 12px; color: @TEXT0@; }
QTreeView::item { padding: 4px 6px; }
QTreeView::item:hover { background: rgba(216, 175, 244, 0.12); color: @TEXT0@; }
QTreeView::item:selected { background: rgba(168, 111, 208, 0.24); color: #ffffff; }
QHeaderView::section { background: @BG3@; color: @TEXT1@; border: none;
                       border-right: 1px solid @BORDER@; padding: 5px 8px; }

/* ---------- настройки ---------- */
QGroupBox { background: @SURFACE_GLASS@;
             border: 1px solid @BORDER@; border-radius: 19px; margin-top: 16px; padding: 14px 10px 10px 10px; }
QGroupBox::title { color: @TEXT1@; subcontrol-origin: margin; left: 16px; padding: 0 6px;
                   font-weight: 600; }
QCheckBox { color: @TEXT1@; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 5px;
                       border: 1px solid rgba(216, 175, 244, 0.45); background: @BG2@; }

QCheckBox::indicator:hover { border: 1px solid @ACCENT@; }
QCheckBox::indicator:checked { background: @ACCENT@; border-color: @ACCENT@;
                                @CHECK_IMG@ }

/* ---------- служебные ---------- */
QMenu { background: @BG2@; border: 1px solid @BORDER_STRONG@; border-radius: 12px;
        color: @TEXT0@; padding: 6px; }
QMenu::item { padding: 8px 24px; border-radius: 8px; }
QMenu::item:hover { background: rgba(216, 175, 244, 0.12); }
QMenu::item:selected { background: rgba(168, 111, 208, 0.32); }
QMessageBox { background: @BG2@; }
QMessageBox QLabel { color: @TEXT0@; }
QToolTip { background: @BG2@; color: @TEXT0@; border: 1px solid @BORDER_STRONG@;
           padding: 8px 12px; border-radius: 9px; font-size: 12px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(216, 175, 244, 0.24);
                              border-radius: 5px; min-height: 40px;
                              border: 2px solid transparent; }
QScrollBar::handle:vertical:hover { background: rgba(216, 175, 244, 0.48); }
QScrollBar::handle:vertical:pressed { background: rgba(168, 111, 208, 0.65); }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(216, 175, 244, 0.24);
                                border-radius: 5px; min-width: 40px;
                                border: 2px solid transparent; }
QScrollBar::handle:horizontal:hover { background: rgba(216, 175, 244, 0.48); }
QScrollBar::handle:horizontal:pressed { background: rgba(168, 111, 208, 0.65); }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

/* ---------- верхние подвкладки и вкладки настроек ---------- */
QFrame#subtabBar { background: rgba(22, 15, 32, 0.85); border-bottom: 1px solid @BORDER@; }
QPushButton#subtab { background: transparent; color: @TEXT2@; border: 1px solid transparent;
                     border-radius: 10px; padding: 6px 14px; font-weight: 600; font-size: 13px; }
QPushButton#subtab:hover { background: rgba(216, 175, 244, 0.14); color: @TEXT0@; }
QPushButton#subtab:checked { background: rgba(168, 111, 208, 0.22); color: #ffffff;
                           border: 1px solid rgba(216, 175, 244, 0.48); }
QTabWidget#settingsTabs::pane { border: 1px solid @BORDER@; border-radius: 14px;
                               background: rgba(33, 23, 45, 0.18); top: -1px; }
QTabWidget#settingsTabs QTabBar::tab { background: rgba(43, 32, 56, 0.72); color: @TEXT2@;
                                       border: 1px solid @BORDER@; border-bottom: none;
                                       border-top-left-radius: 11px; border-top-right-radius: 11px;
                                       padding: 8px 16px; margin-right: 4px; font-weight: 600; }
QTabWidget#settingsTabs QTabBar::tab:hover { color: @TEXT0@; background: rgba(216, 175, 244, 0.16); }
QTabWidget#settingsTabs QTabBar::tab:selected { color: #ffffff; background: rgba(168, 111, 208, 0.28);
                                              border-color: @ACCENT@; }

/* ---------- живые элементы интерфейса (статус-пилюля, быстрый старт, печать) ---------- */
QPushButton#headerStatusPill { background: rgba(52, 211, 153, 0.12);
                               border: 1px solid rgba(52, 211, 153, 0.32);
                               border-radius: 12px; padding: 5px 12px;
                               color: #6ee7b7; font-size: 11px; font-weight: 700; }
QPushButton#headerStatusPill:hover { background: rgba(52, 211, 153, 0.22);
                                     border: 1px solid rgba(52, 211, 153, 0.56); color: #ffffff; }
QPushButton#heroChipBtn { background: rgba(33, 23, 45, 0.78); color: @ACCENT_TEXT@;
                          border: 1px solid rgba(216, 175, 244, 0.26); border-radius: 12px;
                          padding: 6px 13px; font-size: 12px; font-weight: 600; }
QPushButton#heroChipBtn:hover { background: rgba(168, 111, 208, 0.24);
                                border: 1px solid @ACCENT_LIGHT@; color: #ffffff; }
QFrame#chatTypingBar { background: rgba(168, 111, 208, 0.10);
                       border: 1px solid rgba(216, 175, 244, 0.28);
                       border-radius: 11px; }
QLabel#chatTypingLabel { color: @ACCENT_TEXT@; font-size: 12px; font-weight: 600; }
QFrame#proactiveCard { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                       stop:0 rgba(216, 175, 244, 0.14), stop:0.55 rgba(38, 26, 51, 0.94),
                       stop:1 rgba(139, 92, 246, 0.18));
                       border: 1px solid rgba(216, 175, 244, 0.36); border-radius: 16px; }
QLabel#auroraFollowupHeading { color: @TEXT2@; font-size: 12px; font-weight: 700; }
QFrame#chatFollowupsBar { background: rgba(33, 23, 45, 0.72);
                          border: 1px solid rgba(216, 175, 244, 0.22);
                          border-radius: 12px; }
"""


def make_qss(scale: int = 100) -> str:
    """Тема Aurora с масштабом: все px-размеры умножаются на scale/100.

    v0.9.0: «подгонять экран под себя» — масштаб интерфейса 90–130 %.
    """
    k = max(0.8, min(1.4, (scale or 100) / 100.0))
    chk_path, chv_path = _icons.qss_icon_paths()
    chk_rule = f"image: url({chk_path});" if chk_path else "image: none;"
    chv_rule = f"image: url({chv_path});" if chv_path else "image: none;"
    body, display = aurora_font_families()
    qss = (_QSS_TEMPLATE
           .replace("@BODY_FONT@", body).replace("@DISPLAY_FONT@", display)
           .replace("@CHECK_IMG@", chk_rule)
           .replace("@CHEVRON_ARROW@", chv_rule)
           .replace("@BG0_@", BG0[1:])          # для альфы шапки #f2 + BG0
           .replace("@BG0@", BG0).replace("@BG1@", BG1).replace("@BG2@", BG2)
           .replace("@BG3@", BG3).replace("@ACCENT@", ACCENT).replace("@ACCENT_2@", ACCENT_2)
           .replace("@ACCENT_LIGHT@", ACCENT_LIGHT)
           .replace("@ACCENT_TEXT@", ACCENT_TEXT).replace("@TEXT0@", TEXT0)
           .replace("@TEXT1@", TEXT1).replace("@TEXT2@", TEXT2)
           .replace("@BORDER@", BORDER).replace("@BORDER_STRONG@", BORDER_STRONG)
           .replace("@SURFACE_GLASS@", SURFACE_GLASS))
    if abs(k - 1.0) < 0.01:
        return qss

    def _px(m: "re.Match[str]") -> str:
        return f"{max(1, round(int(m.group(1)) * k))}px"

    return re.sub(r"(\d+)px", _px, qss)


QSS = make_qss(100)
