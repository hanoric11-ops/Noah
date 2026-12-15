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


# Ленивый импорт requests — UI стартует быстрее.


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



from noah.ui.theme import (
    ACCENT,
    ACCENT_2,
    ACCENT_LIGHT,
    ACCENT_TEXT,
    BG0,
    BG1,
    BG2,
    BG3,
    BORDER,
    BORDER_STRONG,
    ERR_RED,
    OK_GREEN,
    QSS,
    TEXT0,
    TEXT1,
    TEXT2,
    WARN_AMBER,
    _QSS_TEMPLATE,
    make_qss,
)



# ------------------------------------------------------------------ helpers
from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)
from noah.ui.panel_window_mixin import _PanelWindowMixin
from noah.ui.panel_lifecycle_mixin import _PanelLifecycleMixin
from noah.ui.panel_accounts_mixin import _PanelAccountsMixin
from noah.ui.panel_files_mixin import _PanelFilesMixin
from noah.ui.panel_support_mixin import _PanelSupportMixin
from noah.ui.panel_knowledge_mixin import _PanelKnowledgeMixin
from noah.ui.panel_mind_knowledge_mixin import _PanelMindKnowledgeMixin
from noah.ui.panel_skills_mixin import _PanelSkillsMixin
from noah.ui.panel_avatar_page_mixin import _PanelAvatarPageMixin
from noah.ui.panel_avatar_preview_mixin import _PanelAvatarPreviewMixin
from noah.ui.panel_avatar_gallery_mixin import _PanelAvatarGalleryMixin
from noah.ui.panel_avatar_mixin import _PanelAvatarMixin
from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)
from noah.ui.panel_shell_controls_mixin import _PanelShellControlsMixin
from noah.ui.panel_voice_controls_mixin import _PanelVoiceControlsMixin
from noah.ui.panel_profile_controls_mixin import _PanelProfileControlsMixin
from noah.ui.panel_controls_mixin import _PanelControlsMixin
from noah.ui.panel_home_dashboard_mixin import _PanelHomeDashboardMixin
from noah.ui.panel_home_widgets_mixin import _PanelHomeWidgetsMixin
from noah.ui.panel_navigation_home_mixin import _PanelNavigationHomeMixin
from noah.ui.panel_memory_mixin import _PanelMemoryMixin
from noah.ui.panel_studio_mixin import _PanelStudioMixin
from noah.ui.panel_tools_pages_mixin import _PanelToolsPagesMixin
from noah.ui.panel_content_mixin import _PanelContentMixin
from noah.ui.panel_settings_sections_mixin import _PanelSettingsSectionsMixin
from noah.ui.panel_settings_core_mixin import _PanelSettingsCoreMixin
from noah.ui.panel_settings_mixin import _PanelSettingsMixin
from noah.ui.panel_notifications_mixin import _PanelNotificationsMixin
from noah.ui.panel_chat_render_mixin import _PanelChatRenderMixin
from noah.ui.panel_chat_input_mixin import _PanelChatInputMixin
from noah.ui.panel_proactive_mixin import _PanelProactiveMixin
from noah.ui.panel_sessions_mixin import _PanelSessionsMixin
from noah.ui.panel_bus_message_handlers_mixin import _PanelBusMessageHandlersMixin
from noah.ui.panel_bus_dispatch_mixin import _PanelBusDispatchMixin
from noah.ui.panel_provider_settings_mixin import _PanelProviderSettingsMixin
from noah.ui.panel_security_hosts_mixin import _PanelSecurityHostsMixin
from noah.ui.panel_bus_runtime_mixin import _PanelBusRuntimeMixin
from noah.ui.panel_avatar_setup_mixin import _PanelAvatarSetupMixin
from noah.ui.panel_avatar_persona_mixin import _PanelAvatarPersonaMixin
from noah.ui.panel_island_lifecycle_mixin import _PanelIslandLifecycleMixin
from noah.ui.panel_avatar_lifecycle_mixin import _PanelAvatarLifecycleMixin


























class Panel(_PanelLifecycleMixin, _PanelBusMessageHandlersMixin, _PanelSettingsCoreMixin, _PanelSettingsSectionsMixin, _PanelChatRenderMixin, _PanelChatInputMixin, _PanelProactiveMixin, _PanelSessionsMixin, _PanelAvatarPageMixin, _PanelAvatarPreviewMixin, _PanelAvatarGalleryMixin, _PanelAvatarSetupMixin, _PanelAvatarPersonaMixin, _PanelIslandLifecycleMixin, _PanelShellControlsMixin, _PanelVoiceControlsMixin, _PanelProfileControlsMixin, _PanelHomeDashboardMixin, _PanelHomeWidgetsMixin, _PanelBusDispatchMixin, _PanelProviderSettingsMixin, _PanelSecurityHostsMixin, _PanelMemoryMixin, _PanelStudioMixin, _PanelToolsPagesMixin, _PanelNavigationHomeMixin, _PanelContentMixin, _PanelSettingsMixin, _PanelNotificationsMixin, _PanelBusRuntimeMixin, _PanelMindKnowledgeMixin, _PanelSkillsMixin, _PanelSupportMixin, _PanelFilesMixin, _PanelAccountsMixin, _PanelWindowMixin, QMainWindow):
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
        self._initialize_panel(port)

    # ================================================== рамка: ресайз и путь
    # ================================================== каркас



    # ---------------------------------------------------------------- сайдбар (Navigation Rail)





    # ==================================================== ГОЛОС (Фаза 6, v0.9.4)












    # ============================================ ЗАКОН ЗАГРУЗОК (v0.9.14)
    # Хозяин: «опять нет окна что идет загрузка, нет полоски с ней, в чате
    # не понятно загружается ли она… мы будем много загружать данных извне».
    # С этого момента ЛЮБАЯ загрузка в Ной обязана:
    #   1) показать полоску в панели (видна на любой странице, под шапкой);
    #   2) написать начало и итог в ЧАТ (⬇/✔/✖) — история не теряется;
    #   3) никогда не выбрасывать прогресс (никаких progress=lambda: None).



    # ------------------------------------------------ v0.20.0: голос Ной
    # Рот — Blue TTS v3 (процессор, ONNX, студийное качество), уши —
    # GigaAM-v3 (быстрые) + faster-whisper (запасной). Сервер Voicebox
    # выведен из тракта: ни установки, ни прогрева, ни клонов.























    # ------------------------------------------------- v0.9.5: бэкапы



    # ================================================== ПРОФИЛИ (Фаза 5)




    # ================================================== v0.9.0 АНКЕТА-ЗНАКОМСТВО


    # ================================================== ПОМОЩЬ ПО КЛЮЧАМ




    # ================================================================== ГЛАВНАЯ





        # (FlowLayout — растяжка не нужна, чипы переносятся сами)


























    # ================================================================== ДИАЛОГ

    # ================================================================== НАПОМИНАНИЯ





    # ================================================================== ПАМЯТЬ









    # ================================================================== РАЗУМ

    # -------------------------------------------------------------- работа разума






    # ================================================================== ЭТАП 3: 7 ТЯЖЁЛЫХ РАЗДЕЛОВ UI

































































    # ============================================================== ПОДДЕРЖКА ПО





























    # ================================================================== ДЕЙСТВИЯ







    # ================================================================== НАСТРОЙКИ




    # ================================================================== ЖУРНАЛ



    # ================================================== v0.9.0 ПОЛЬЗОВАТЕЛИ








    # ================================================== v0.9.0 КОНТАКТЫ







    # ================================================== v0.9.0 НАВЫКИ






    # ---------------- v0.32.4: системные навыки SKILL.md










    # ================================================== v0.9.0 ПРОЕКТЫ







    # ================================================== v0.9.1 ФАЙЛЫ (проводник)

    # ------------------------------------------------------------ проводник







    # ------------------------------------------------------------ поиск по индексу





    # ================================================================== ТРЕЙ







    # ================================================== БАННЕР УВЕДОМЛЕНИЙ (v0.8.0)




    # ================================================================== ЧАТ












































    # ================================================================== ШИНА






    # ================================================================== НАСТРОЙКИ

    # ---------------------------------------------------------------- ключ: проверка


























    # ================================================================== АВАТАР / ВЫХОД













































def run_app(port: int, start_hidden: bool = False) -> int:
    """Compatibility facade for the Qt panel application bootstrap."""
    from noah.ui.panel_runner import run_panel_app
    return run_panel_app(port, start_hidden, panel_class=Panel)

