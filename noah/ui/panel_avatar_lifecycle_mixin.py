"""Panel avatar lifecycle feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from .avatar import Avatar

from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from . import avatar_lib as alib

from noah import config as cfgmod

from noah import i18n as i18nmod

from noah import journal

import os

from noah import supervisor as supervisor_mod

import threading

from noah.ui import tooltips as ui_tooltips
import logging
log = logging.getLogger("noah.ui.panel")

class _PanelAvatarLifecycleMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""
