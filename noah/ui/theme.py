"""Тема интерфейса Noah (KIRA): цветовые токены, QSS-шаблон, make_qss.

Вынесено из ``noah.ui.panel``: страницы настроек и другие модули UI
будут переиспользовать тему без импортного цикла через панель.
"""
from __future__ import annotations

from noah.ui import icons as _icons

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
