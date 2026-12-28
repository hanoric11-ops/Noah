"""Плавающий «Островок» Ноя (clean-room, Блок 1 + Блок 8 Pro + Noah Island Studio).

Полностью оригинальная кроссплатформенная реализация Ноя на Python/PySide6
без сторонних лицензируемых компонентов или внешних SDK:
  1. IslandModel — чистая Python-модель приоритета состояний, Полки файлов (Shelf),
     Pomodoro + мульти-таймеров + секундомера, Keep Awake, телеметрии, буфера обмена,
     микшера приложений, режима прикрепления (Pin), компактного/минимального режима
     и автоскрытия в полноэкранном режиме (работает и тестируется без Qt/libGL).
  2. NoahIsland(QWidget) — компактная стеклянная капсула поверх окон у верхнего
     края экрана (ленивая сборка Qt-класса):
     - Пять вкладок хаба: Обзор/Плеер, Полка (drag-in & drag-out), Таймеры,
       ПК & Микшер (sparklines + микшер приложений + Keep Awake), Буфер обмена;
     - Drag & Drop файлов на Островок и обратное перетаскивание наружу (QDrag);
     - Колесо мыши по Островку: громкость, яркость (справа / Shift) и смена вкладок (Ctrl);
     - Пипетка цвета экрана (HEX/RGB), голосовой ввод/диктовка, перевод экрана, быстрый созвон;
     - Мульти-мониторное размещение (Основной экран / Следовать за курсором);
     - Автоскрытие при полноэкранных играх и видео.
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field

from noah.island_tools import TIMER_PRESETS, TIMER_PRESET_KEYS, TimerManager, detect_meeting_url, fmt_bytes, fmt_duration


def _fmt_mmss(seconds: float) -> str:
    sec = max(0, int(round(float(seconds))))
    return f"{sec // 60:02d}:{sec % 60:02d}"


ISLAND_TABS: tuple[tuple[str, str, str], ...] = (
    ("home", "✦", "Обзор"),
    ("shelf", "🗂", "Полка"),
    ("timers", "⏱", "Таймеры"),
    ("stats", "📊", "ПК"),
    ("clipboard", "📋", "Буфер"),
)
_TAB_IDS = tuple(t[0] for t in ISLAND_TABS)
_TAB_ICON_NAMES: dict[str, str] = {
    "home": "sparkle",
    "shelf": "shelf",
    "timers": "timer",
    "stats": "chart",
    "clipboard": "clipboard",
}

_ISLAND_I18N: dict[str, dict] = {
    "ru": {
        "tabs": {"home": "Обзор", "shelf": "Полка", "timers": "Таймеры", "stats": "ПК", "clipboard": "Буфер"},
        "hint_idle": "Наведите на иконку для подсказки · Колесо: громкость / справа — яркость / Ctrl — вкладки",
        "tips": {
            "pin": "Закрепить / открепить Островок раскрытым (Pin)",
            "mic": "Включить или выключить голосовой микрофон («Уши»)",
            "open": "Открыть главное окно Ноя",
            "tab_home": "Вкладка «Обзор»: состояние Ноя, медиаплеер и быстрые действия",
            "tab_shelf": "Вкладка «Полка»: перетаскивание файлов сюда, наружу и на телефон (PairDrop)",
            "tab_timers": "Вкладка «Таймеры»: пресеты 5/15/25/45 мин, свои таймеры и секундомер",
            "tab_stats": "Вкладка «ПК и Микшер»: графики CPU/RAM/GPU, яркость и громкость программ",
            "tab_clipboard": "Вкладка «Буфер»: локальная история скопированных фрагментов",
            "chat": "Быстро написать Ною — открыть диалог с фокусом на ввод",
            "pomo": "Pomodoro — запустить / поставить на паузу фокус-сессию 25 мин",
            "awake": "Кофе-режим — не давать экрану и компьютеру уснуть",
            "color": "Пипетка — захватить HEX/RGB цвет пикселя под курсором",
            "dictate": "Диктовка — надиктовать текст голосом в активное окно",
            "translate": "Перевод экрана — распознать (OCR) и перевести текст с экрана",
            "help": "Показать или скрыть шпаргалку по всем иконкам Островка",
            "hide": "Скрыть Островок (или закрыть активную подсказку)",
            "prev": "Предыдущий трек",
            "play": "Пауза / воспроизвести медиа",
            "next": "Следующий трек",
            "stop": "Остановить медиаплеер",
            "park": "Запарковать текущее окно и контекст в Park & Resume",
            "palette": "Открыть быструю палитру команд (Ctrl+K)",
            "pairdrop": "Открыть мобильный пульт и обмен файлами PairDrop (QR)",
            "vol_dn": "Уменьшить системную громкость на 5%",
            "vol_up": "Увеличить системную громкость на 5%",
            "sh_add": "Выбрать файлы с диска на Полку Ноя",
            "sh_pair": "Открыть мобильный пульт PairDrop",
            "sh_clear": "Очистить все файлы с Полки",
            "tmr_add": "Запустить свой таймер на указанное число минут",
            "sw_tog": "Старт / пауза секундомера",
            "sw_rst": "Сбросить секундомер в 00:00",
            "lock": "Заблокировать экран ПК",
            "bri_dn": "Уменьшить яркость экрана на 5%",
            "bri_up": "Увеличить яркость экрана на 5%",
            "mix_ref": "Обновить список программ в аудиомикшере",
            "clip_ref": "Обновить историю буфера обмена",
            "done": "Отметить напоминание выполненным",
            "proactive": "Выполнить предложенное Ноем действие",
            "meeting": "Открыть ссылку видеозвонка в 1 клик",
        },
        "legend": [
            ("mic", "Уши"), ("chat", "Чат"), ("pomodoro", "Pomodoro"), ("coffee", "Кофе"),
            ("pipette", "Пипетка"), ("dictate", "Диктовка"), ("translate", "Перевод"), ("pin", "Закрепить"),
            ("park", "Парковка"), ("command", "Палитра"), ("phone", "PairDrop"), ("close", "Скрыть"),
        ],
        "txt": {
            "media_idle": "Медиаплеер готов · крутите колесо для громкости",
            "shelf_hint": "Перетащите файл сюда или потяните строку из списка наружу:",
            "shelf_empty": "Полка пуста — бросьте сюда файл или нажмите «Файл»",
            "timers_empty": "Нет активных таймеров — выберите пресет 5м / 15м / 25м / 45м",
            "tmr_ph": "Название…",
            "sw_lbl": "Секундомер: {t}",
            "sw_run": " (идёт)",
            "mixer_empty": "Нажмите обновить, чтобы загрузить аудиопотоки программ",
            "clip_hint": "Локальная история буфера (клик — скопировать обратно):",
            "clip_empty": "История буфера пуста — скопируйте текст (Ctrl+C)",
            "park_btn": "Запарковать",
            "palette_btn": "Палитра",
            "pairdrop_btn": "PairDrop",
            "sh_add_btn": "Файл",
            "sh_pair_btn": "Пульт",
            "clip_ref_btn": "Обновить",
            "meeting_btn": "Войти",
            "proactive_btn": "Выполнить",
            "confirm_yes": "Разрешить",
            "confirm_no": "Отклонить",
            "ready_title": "Ной · Готов",
            "ready_sub_on": "Уши включены · Кинь файл, крути колесо или раскрой вкладки хаба",
            "ready_sub_off": "Уши выключены · Кинь файл, крути колесо или раскрой вкладки хаба",
            "min_suf": "м",
            "tmr_preset_tip": "Запустить таймер «{label}» на {min} мин",
            "stats_idle": "CPU — · RAM — · Сеть —",
            "spark_empty": "Сбор телеметрии CPU / RAM / GPU…",
            "mixer_tip": "Клик — убавить громкость приложения на 15%; двойной клик — Mute/Unmute",
            "net_unit": "КБ/с",
            "sh_open": "Открыть файл",
            "sh_copy": "Копировать путь",
            "sh_rem": "Убрать с Полки",
            "hide_proactive": "Закрыть подсказку",
            "drop_hud_t": "Отпустите для Полки",
            "drop_hud_s": "Файлы будут готовы для PairDrop",
            "wait_conf_t": "Жду подтверждения",
            "wait_conf_s": "Откройте панель для выбора",
            "notif_t": "Уведомление",
            "sys_act": "Системное действие",
            "listen_t": "Слушаю",
            "listen_s": "Слушаю команду…",
            "think_t": "Думаю…",
            "act_pref": "Выполняю: {tool}",
            "act_t": "Выполняю…",
            "speak_t": "Отвечаю голосом",
            "speak_s": "Озвучиваю ответ",
            "work_s": "Работаю над запросом",
            "paused_tag": " (пауза)",
            "pomo_sub": "Фокус-сессия · {pct}%",
            "tmr_sub": "Активных таймеров: {cnt} · {pct}%",
            "music_def": "Музыка",
            "media_sub": "Сейчас играет",
            "shelf_t": "Полка: {cnt} файл(ов)",
            "shelf_s": "Последний: {name} · Готово к отправке и drag-out",
            "rem_soon": "скоро",
            "rem_s": "Напоминание: {text}",
            "pro_def": "Совет Ноя",
            "clip_copied": "Скопировано в буфер",
            "meeting_open": "Открываю созвон",
            "confirm_def": "Разрешить действие?",
            "sh_add_title": "Добавить файлы на Полку Ноя",
            "pomo_done_t": "🍅 Фокус завершён",
            "pomo_done_s": "Сессия «{label}» окончена — пора сделать перерыв!",
            "tmr_done_t": "⏱ Таймер завершён",
            "tmr_done_s": "«{label}» — время вышло!",
            "caps_on": "Caps Lock ВКЛ",
            "caps_off": "Caps Lock ВЫКЛ",
            "caps_sub": "Состояние регистра клавиатуры",
            "batt_t": "Заряд {pct}%",
            "batt_s": "Рекомендуется подключить питание",
            "shelf_item_tip": "Потяните мышкой наружу (Drag-out) или кликните дважды для открытия",
            "timer_item_tip": "Клик — пауза/продолжить · Двойной клик — удалить",
        },
        "menu": {
            "ask": "Спросить Ноя",
            "panel": "Открыть панель Ноя",
            "palette": "Быстрая палитра команд",
            "ears_off": "Выключить уши",
            "ears_on": "Включить уши",
            "unpin": "Открепить Островок",
            "pin": "Закрепить раскрытым",
            "minimal": "Минималистичный режим",
            "pet": "Питомец «Микро-Ной» в капсуле",
            "screen": "Экран Островка",
            "scr_primary": "Основной монитор",
            "scr_cursor": "Следовать за курсором",
            "fs_hide": "Автоскрытие в играх / видео",
            "awake_off": "Выключить «Не спать»",
            "awake_on": "Кофе: Не усыплять ПК",
            "color": "Пипетка цвета (HEX)",
            "translate": "Перевести экран (OCR)",
            "dictate": "Голосовая диктовка",
            "pomo_menu": "Фокус и Таймеры",
            "focus_25": "Фокус 25 мин",
            "sprint_45": "Спринт 45 мин",
            "break_5": "Перерыв 5 мин",
            "tmr_5": "Быстрый таймер 5 мин",
            "tmr_15": "Быстрый таймер 15 мин",
            "resume": "Продолжить",
            "pause": "Пауза",
            "reset_pomo": "Сбросить Pomodoro",
            "clear_shelf": "Очистить полку файлов",
            "hide": "Скрыть Островок",
            "focus_lbl": "Фокус",
            "sprint_lbl": "Спринт",
            "break_lbl": "Перерыв",
            "short_lbl": "Короткий",
        },
    },
    "en": {
        "tabs": {"home": "Home", "shelf": "Shelf", "timers": "Timers", "stats": "PC", "clipboard": "Clip"},
        "hint_idle": "Hover any icon for details · Wheel: volume / right side — brightness / Ctrl — tabs",
        "tips": {
            "pin": "Pin / unpin Island expanded",
            "mic": "Toggle microphone listening (Ears)",
            "open": "Open main Noah window",
            "tab_home": "Home tab: live status, media player, and quick actions",
            "tab_shelf": "Shelf tab: drop files in, drag out to apps, or send via PairDrop",
            "tab_timers": "Timers tab: 5/15/25/45m presets, custom timers & stopwatch",
            "tab_stats": "PC & Mixer tab: CPU/RAM/GPU graphs, brightness & per-app volume",
            "tab_clipboard": "Clipboard tab: local clipboard history (click to copy)",
            "chat": "Quick chat — open Noah dialog focused on input",
            "pomo": "Pomodoro — start / pause 25m focus timer",
            "awake": "Keep Awake (Coffee mode) — prevent screen & PC sleep",
            "color": "Eyedropper — pick HEX/RGB pixel color under cursor",
            "dictate": "Voice dictation into active window",
            "translate": "Screen translator — OCR & translate text on screen",
            "help": "Show or hide icon legend inside the Island",
            "hide": "Hide Island (or dismiss active hint)",
            "prev": "Previous track",
            "play": "Play / Pause media",
            "next": "Next track",
            "stop": "Stop media playback",
            "park": "Park current window & context in Park & Resume",
            "palette": "Open Quick Command Palette (Ctrl+K)",
            "pairdrop": "Open Mobile Remote & PairDrop file share (QR)",
            "vol_dn": "Decrease system volume by 5%",
            "vol_up": "Increase system volume by 5%",
            "sh_add": "Pick files onto the Noah Shelf",
            "sh_pair": "Open PairDrop mobile remote",
            "sh_clear": "Clear all files from Shelf",
            "tmr_add": "Start custom countdown timer",
            "sw_tog": "Start / pause stopwatch",
            "sw_rst": "Reset stopwatch to 00:00",
            "lock": "Lock screen",
            "bri_dn": "Decrease brightness by 5%",
            "bri_up": "Increase brightness by 5%",
            "mix_ref": "Refresh per-app audio mixer",
            "clip_ref": "Refresh clipboard history",
            "done": "Mark reminder done",
            "proactive": "Run Noah's suggested action",
            "meeting": "Join meeting URL in 1 click",
        },
        "legend": [
            ("mic", "Ears"), ("chat", "Chat"), ("pomodoro", "Pomodoro"), ("coffee", "Awake"),
            ("pipette", "Color"), ("dictate", "Dictate"), ("translate", "Translate"), ("pin", "Pin"),
            ("park", "Park"), ("command", "Palette"), ("phone", "PairDrop"), ("close", "Hide"),
        ],
        "txt": {
            "media_idle": "Media player ready · scroll wheel for volume",
            "shelf_hint": "Drop files here or drag any item out to another app:",
            "shelf_empty": "Shelf is empty — drop a file here or click File",
            "timers_empty": "No active timers — pick 5m / 15m / 25m / 45m preset",
            "tmr_ph": "Label…",
            "sw_lbl": "Stopwatch: {t}",
            "sw_run": " (running)",
            "mixer_empty": "Click refresh to load active app audio sessions",
            "clip_hint": "Local clipboard history (click to copy back):",
            "clip_empty": "Clipboard history is empty — copy text (Ctrl+C)",
            "park_btn": "Park Window",
            "palette_btn": "Palette",
            "pairdrop_btn": "PairDrop",
            "sh_add_btn": "File",
            "sh_pair_btn": "Remote",
            "clip_ref_btn": "Refresh",
            "meeting_btn": "Join",
            "proactive_btn": "Run",
            "confirm_yes": "Allow",
            "confirm_no": "Deny",
            "ready_title": "Noah · Ready",
            "ready_sub_on": "Ears ON · Drop a file, scroll wheel, or switch hub tabs",
            "ready_sub_off": "Ears OFF · Drop a file, scroll wheel, or switch hub tabs",
            "min_suf": "m",
            "tmr_preset_tip": "Start «{label}» timer for {min} min",
            "stats_idle": "CPU — · RAM — · Net —",
            "spark_empty": "Collecting CPU / RAM / GPU telemetry…",
            "mixer_tip": "Click — lower app volume by 15%; double click — Mute/Unmute",
            "net_unit": "KB/s",
            "sh_open": "Open file",
            "sh_copy": "Copy path",
            "sh_rem": "Remove from Shelf",
            "hide_proactive": "Dismiss suggestion",
            "drop_hud_t": "Drop onto Shelf",
            "drop_hud_s": "Files will be ready for PairDrop",
            "wait_conf_t": "Approval needed",
            "wait_conf_s": "Open panel or choose below",
            "notif_t": "Notification",
            "sys_act": "System action",
            "listen_t": "Listening",
            "listen_s": "Listening for command…",
            "think_t": "Thinking…",
            "act_pref": "Running: {tool}",
            "act_t": "Running…",
            "speak_t": "Speaking",
            "speak_s": "Speaking reply",
            "work_s": "Working on request",
            "paused_tag": " (paused)",
            "pomo_sub": "Focus session · {pct}%",
            "tmr_sub": "Active timers: {cnt} · {pct}%",
            "music_def": "Music",
            "media_sub": "Now playing",
            "shelf_t": "Shelf: {cnt} file(s)",
            "shelf_s": "Latest: {name} · Ready to share & drag-out",
            "rem_soon": "soon",
            "rem_s": "Reminder: {text}",
            "pro_def": "Noah Tip",
            "clip_copied": "Copied to clipboard",
            "meeting_open": "Opening meeting",
            "confirm_def": "Allow action?",
            "sh_add_title": "Add files to Noah Shelf",
            "pomo_done_t": "🍅 Focus complete",
            "pomo_done_s": "Session «{label}» finished — time for a break!",
            "tmr_done_t": "⏱ Timer finished",
            "tmr_done_s": "«{label}» — time is up!",
            "caps_on": "Caps Lock ON",
            "caps_off": "Caps Lock OFF",
            "caps_sub": "Keyboard case state",
            "batt_t": "Battery {pct}%",
            "batt_s": "Plug in charger recommended",
            "shelf_item_tip": "Drag out to share with apps or double-click to open",
            "timer_item_tip": "Click — pause/resume · Double-click — delete",
        },
        "menu": {
            "ask": "Ask Noah",
            "panel": "Open Noah Panel",
            "palette": "Quick Command Palette",
            "ears_off": "Turn Ears Off",
            "ears_on": "Turn Ears On",
            "unpin": "Unpin Island",
            "pin": "Pin Expanded",
            "minimal": "Minimal Mode",
            "pet": "Micro-Noah Pet",
            "screen": "Island Display",
            "scr_primary": "Primary Monitor",
            "scr_cursor": "Follow Cursor Monitor",
            "fs_hide": "Auto-hide in Games / Fullscreen",
            "awake_off": "Disable Keep Awake",
            "awake_on": "Coffee: Keep PC Awake",
            "color": "Color Picker (HEX)",
            "translate": "Translate Screen (OCR)",
            "dictate": "Voice Dictation",
            "pomo_menu": "Focus & Timers",
            "focus_25": "Focus 25 min",
            "sprint_45": "Sprint 45 min",
            "break_5": "Break 5 min",
            "tmr_5": "Quick Timer 5 min",
            "tmr_15": "Quick Timer 15 min",
            "resume": "Resume",
            "pause": "Pause",
            "reset_pomo": "Reset Pomodoro",
            "clear_shelf": "Clear File Shelf",
            "hide": "Hide Island",
            "focus_lbl": "Focus",
            "sprint_lbl": "Sprint",
            "break_lbl": "Break",
            "short_lbl": "Short",
        },
    },
    "de": {
        "tabs": {"home": "Start", "shelf": "Ablage", "timers": "Timer", "stats": "PC", "clipboard": "Ablage+"},
        "hint_idle": "Symbol berühren für Hinweise · Mausrad: Lautstärke / rechts — Helligkeit / Strg — Tabs",
        "tips": {
            "pin": "Insel anheften / lösen", "mic": "Mikrofon umschalten", "open": "Noah öffnen",
            "tab_home": "Start-Tab: Live-Status, Mediaplayer & Schnellaktionen",
            "tab_shelf": "Ablage-Tab: Dateien ablegen, herausziehen oder über PairDrop senden",
            "tab_timers": "Timer-Tab: 5/15/25/45-Min-Vorlagen, eigene Timer & Stoppuhr",
            "tab_stats": "PC & Mixer-Tab: CPU/RAM/GPU-Graphen, Helligkeit & App-Lautstärke",
            "tab_clipboard": "Zwischenablage-Tab: lokale Verlaufsliste (Klick kopiert)",
            "chat": "Schnellchat mit Noah", "pomo": "Pomodoro 25 Min", "awake": "Wach-Modus (Kaffee)",
            "color": "Farbpipette (HEX/RGB)", "dictate": "Sprachdiktat", "translate": "Bildschirm übersetzen (OCR)",
            "help": "Symbollegende zeigen/verbergen", "hide": "Insel ausblenden",
            "prev": "Vorheriger Titel", "play": "Wiedergabe / Pause", "next": "Nächster Titel", "stop": "Medien stoppen",
            "park": "Aktuelles Fenster in Park & Resume merken", "palette": "Befehlspalette öffnen (Ctrl+K)",
            "pairdrop": "Mobil-Fernbedienung & PairDrop (QR)", "vol_dn": "Lautstärke -5%", "vol_up": "Lautstärke +5%",
            "sh_add": "Dateien zur Ablage hinzufügen", "sh_pair": "PairDrop öffnen", "sh_clear": "Ablage leeren",
            "tmr_add": "Eigenen Timer starten", "sw_tog": "Stoppuhr Start / Pause", "sw_rst": "Stoppuhr zurücksetzen",
            "lock": "Bildschirm sperren", "bri_dn": "Helligkeit -5%", "bri_up": "Helligkeit +5%",
            "mix_ref": "Audio-Mixer aktualisieren", "clip_ref": "Zwischenablage aktualisieren",
            "done": "Erinnerung erledigen", "proactive": "Vorschlag ausführen", "meeting": "Meeting-Link öffnen",
        },
        "legend": [("mic", "Ohren"), ("chat", "Chat"), ("pomodoro", "Fokus"), ("coffee", "Wach"), ("pipette", "Farbe"), ("dictate", "Diktat"), ("translate", "Übers."), ("pin", "Pin"), ("park", "Parken"), ("command", "Palette"), ("phone", "Mobil"), ("close", "Schl.")],
        "txt": {
            "media_idle": "Mediaplayer bereit · Mausrad für Lautstärke", "shelf_hint": "Dateien ablegen oder in Programme ziehen:",
            "shelf_empty": "Ablage leer — Datei hierher ziehen", "timers_empty": "Keine aktiven Timer", "tmr_ph": "Name…",
            "sw_lbl": "Stoppuhr: {t}", "sw_run": " (läuft)", "mixer_empty": "Aktualisieren für Audio-Mixer",
            "clip_hint": "Lokale Zwischenablage (Klick kopiert):", "clip_empty": "Zwischenablage leer",
            "park_btn": "Parken", "palette_btn": "Palette", "pairdrop_btn": "PairDrop", "sh_add_btn": "Datei",
            "sh_pair_btn": "Mobil", "clip_ref_btn": "Aktualis.", "meeting_btn": "Beitreten", "proactive_btn": "Start",
            "confirm_yes": "Erlauben", "confirm_no": "Ablehnen", "ready_title": "Noah · Bereit",
            "ready_sub_on": "Ohren EIN · Datei ablegen oder Tabs öffnen", "ready_sub_off": "Ohren AUS · Datei ablegen oder Tabs öffnen",
            "min_suf": "m", "tmr_preset_tip": "Timer «{label}» auf {min} Min starten",
            "stats_idle": "CPU — · RAM — · Netz —", "spark_empty": "Sammle CPU / RAM / GPU-Telemetrie…",
            "mixer_tip": "Klick — App-Lautstärke -15%; Doppelklick — Stumm/Ein", "net_unit": "KB/s",
            "sh_open": "Datei öffnen", "sh_copy": "Pfad kopieren", "sh_rem": "Aus Ablage entfernen",
            "hide_proactive": "Hinweis schließen", "drop_hud_t": "Auf Ablage ablegen", "drop_hud_s": "Bereit für PairDrop",
            "wait_conf_t": "Bestätigung nötig", "wait_conf_s": "Unten wählen oder Panel öffnen",
            "notif_t": "Hinweis", "sys_act": "Systemaktion", "listen_t": "Höre zu", "listen_s": "Warte auf Befehl…",
            "think_t": "Denke nach…", "act_pref": "Führe aus: {tool}", "act_t": "Führe aus…",
            "speak_t": "Spreche", "speak_s": "Antworte per Sprache", "work_s": "Bearbeite Anfrage",
            "paused_tag": " (Pause)", "pomo_sub": "Fokus-Session · {pct}%", "tmr_sub": "Aktive Timer: {cnt} · {pct}%",
            "music_def": "Musik", "media_sub": "Läuft gerade", "shelf_t": "Ablage: {cnt} Datei(en)",
            "shelf_s": "Zuletzt: {name} · Bereit zum Teilen", "rem_soon": "bald", "rem_s": "Erinnerung: {text}", "pro_def": "Noah-Tipp",
            "clip_copied": "In Zwischenablage kopiert", "meeting_open": "Meeting wird geöffnet", "confirm_def": "Aktion erlauben?",
            "sh_add_title": "Dateien zur Ablage hinzufügen", "pomo_done_t": "🍅 Fokus abgeschlossen",
            "pomo_done_s": "Sitzung «{label}» beendet — Zeit für eine Pause!", "tmr_done_t": "⏱ Timer abgelaufen",
            "tmr_done_s": "«{label}» — Zeit ist um!", "caps_on": "Caps Lock EIN", "caps_off": "Caps Lock AUS",
            "caps_sub": "Umschaltstatus", "batt_t": "Akku {pct}%", "batt_s": "Ladegerät anschließen empfohlen",
            "shelf_item_tip": "Nach außen ziehen (Drag-out) oder doppelklicken zum Öffnen",
            "timer_item_tip": "Klick — Pause/Fortsetzen · Doppelklick — Löschen",
        },
        "menu": {"ask": "Noah fragen", "panel": "Noah-Panel öffnen", "palette": "Befehlspalette", "ears_off": "Ohren aus", "ears_on": "Ohren ein", "unpin": "Insel lösen", "pin": "Insel anheften", "minimal": "Minimalmodus", "pet": "Micro-Noah Haustier", "screen": "Insel-Monitor", "scr_primary": "Hauptmonitor", "scr_cursor": "Mauszeiger folgen", "fs_hide": "In Vollbild/Spielen ausblenden", "awake_off": "Wach-Modus aus", "awake_on": "Kaffee: PC wach halten", "color": "Farbpipette (HEX)", "translate": "Bildschirm übersetzen", "dictate": "Sprachdiktat", "pomo_menu": "Fokus & Timer", "focus_25": "Fokus 25 Min", "sprint_45": "Sprint 45 Min", "break_5": "Pause 5 Min", "tmr_5": "Timer 5 Min", "tmr_15": "Timer 15 Min", "resume": "Fortsetzen", "pause": "Pause", "reset_pomo": "Pomodoro zurücksetzen", "clear_shelf": "Ablage leeren", "hide": "Insel ausblenden", "focus_lbl": "Fokus", "sprint_lbl": "Sprint", "break_lbl": "Pause", "short_lbl": "Kurz"},
    },
    "fr": {
        "tabs": {"home": "Accueil", "shelf": "Étagère", "timers": "Chrono", "stats": "PC", "clipboard": "Presse"},
        "hint_idle": "Survolez une icône pour l'aide · Molette : volume / droite : luminosité / Ctrl : onglets",
        "tips": {
            "pin": "Épingler / détacher l'îlot", "mic": "Activer / couper le micro", "open": "Ouvrir Noah",
            "tab_home": "Onglet Accueil : statut en direct, média & actions rapides",
            "tab_shelf": "Onglet Étagère : déposer, glisser-sortir ou partager via PairDrop",
            "tab_timers": "Onglet Chrono : préréglages 5/15/25/45m, minuteurs & chronomètre",
            "tab_stats": "Onglet PC & Mixeur : graphes CPU/RAM/GPU, luminosité & volume par app",
            "tab_clipboard": "Onglet Presse-papiers : historique local (clic pour copier)",
            "chat": "Chat rapide avec Noah", "pomo": "Pomodoro 25 min", "awake": "Mode café (Rester éveillé)",
            "color": "Pipette couleur (HEX/RGB)", "dictate": "Dictée vocale", "translate": "Traduire l'écran (OCR)",
            "help": "Afficher la légende des icônes", "hide": "Masquer l'îlot",
            "prev": "Piste précédente", "play": "Lecture / Pause", "next": "Piste suivante", "stop": "Arrêter le média",
            "park": "Parquer la fenêtre dans Park & Resume", "palette": "Ouvrir la palette rapide (Ctrl+K)",
            "pairdrop": "Télécommande mobile & PairDrop (QR)", "vol_dn": "Volume -5%", "vol_up": "Volume +5%",
            "sh_add": "Ajouter des fichiers à l'Étagère", "sh_pair": "Ouvrir PairDrop", "sh_clear": "Vider l'Étagère",
            "tmr_add": "Démarrer un minuteur personnalisé", "sw_tog": "Chrono Marche / Pause", "sw_rst": "Réinitialiser le chrono",
            "lock": "Verrouiller l'écran", "bri_dn": "Luminosité -5%", "bri_up": "Luminosité +5%",
            "mix_ref": "Actualiser le mixeur audio", "clip_ref": "Actualiser le presse-papiers",
            "done": "Marquer terminé", "proactive": "Exécuter l'action suggérée", "meeting": "Rejoindre la réunion",
        },
        "legend": [("mic", "Oreilles"), ("chat", "Chat"), ("pomodoro", "Focus"), ("coffee", "Café"), ("pipette", "Couleur"), ("dictate", "Dictée"), ("translate", "Trad."), ("pin", "Épingle"), ("park", "Parquer"), ("command", "Palette"), ("phone", "Mobile"), ("close", "Fermer")],
        "txt": {
            "media_idle": "Lecteur prêt · molette pour le volume", "shelf_hint": "Déposez un fichier ou glissez-le vers une app :",
            "shelf_empty": "Étagère vide — déposez un fichier", "timers_empty": "Aucun minuteur actif", "tmr_ph": "Nom…",
            "sw_lbl": "Chrono : {t}", "sw_run": " (en cours)", "mixer_empty": "Actualiser pour charger le mixeur audio",
            "clip_hint": "Historique presse-papiers (clic pour copier) :", "clip_empty": "Historique vide",
            "park_btn": "Parquer", "palette_btn": "Palette", "pairdrop_btn": "PairDrop", "sh_add_btn": "Fichier",
            "sh_pair_btn": "Mobile", "clip_ref_btn": "Actualiser", "meeting_btn": "Rejoindre", "proactive_btn": "Lancer",
            "confirm_yes": "Autoriser", "confirm_no": "Refuser", "ready_title": "Noah · Prêt",
            "ready_sub_on": "Oreilles ON · Déposez un fichier ou explorez les onglets", "ready_sub_off": "Oreilles OFF · Déposez un fichier ou explorez les onglets",
            "min_suf": "m", "tmr_preset_tip": "Démarrer «{label}» pour {min} min",
            "stats_idle": "CPU — · RAM — · Réseau —", "spark_empty": "Collecte CPU / RAM / GPU…",
            "mixer_tip": "Clic — volume app -15% ; double-clic — Muet/Son", "net_unit": "Ko/s",
            "sh_open": "Ouvrir le fichier", "sh_copy": "Copier le chemin", "sh_rem": "Retirer de l'Étagère",
            "hide_proactive": "Fermer la suggestion", "drop_hud_t": "Déposer sur l'Étagère", "drop_hud_s": "Prêt pour PairDrop",
            "wait_conf_t": "Validation requise", "wait_conf_s": "Choisir ci-dessous ou ouvrir le panneau",
            "notif_t": "Notification", "sys_act": "Action système", "listen_t": "Écoute", "listen_s": "À l'écoute…",
            "think_t": "Réflexion…", "act_pref": "Exécution : {tool}", "act_t": "Exécution…",
            "speak_t": "Parle", "speak_s": "Réponse vocale", "work_s": "Traitement en cours",
            "paused_tag": " (pause)", "pomo_sub": "Session focus · {pct}%", "tmr_sub": "Minuteurs actifs : {cnt} · {pct}%",
            "music_def": "Musique", "media_sub": "Lecture en cours", "shelf_t": "Étagère : {cnt} fichier(s)",
            "shelf_s": "Dernier : {name} · Prêt à partager", "rem_soon": "bientôt", "rem_s": "Rappel : {text}", "pro_def": "Conseil Noah",
            "clip_copied": "Copié dans le presse-papiers", "meeting_open": "Ouverture de la réunion", "confirm_def": "Autoriser l'action ?",
            "sh_add_title": "Ajouter des fichiers à l'Étagère", "pomo_done_t": "🍅 Focus terminé",
            "pomo_done_s": "Session «{label}» terminée — place à la pause !", "tmr_done_t": "⏱ Minuteur terminé",
            "tmr_done_s": "«{label}» — temps écoulé !", "caps_on": "Verr. Maj ACTIF", "caps_off": "Verr. Maj INACTIF",
            "caps_sub": "État du clavier", "batt_t": "Batterie {pct}%", "batt_s": "Branchement recommandé",
            "shelf_item_tip": "Glisser vers l'extérieur ou double-cliquer pour ouvrir",
            "timer_item_tip": "Clic — pause/reprise · Double-clic — supprimer",
        },
        "menu": {"ask": "Demander à Noah", "panel": "Ouvrir le panneau Noah", "palette": "Palette rapide", "ears_off": "Couper le micro", "ears_on": "Activer le micro", "unpin": "Détacher l'îlot", "pin": "Épingler ouvert", "minimal": "Mode minimal", "pet": "Compagnon Micro-Noah", "screen": "Écran de l'îlot", "scr_primary": "Écran principal", "scr_cursor": "Suivre le curseur", "fs_hide": "Masquer en plein écran / jeu", "awake_off": "Désactiver Rester éveillé", "awake_on": "Café : Garder PC éveillé", "color": "Pipette couleur (HEX)", "translate": "Traduire l'écran (OCR)", "dictate": "Dictée vocale", "pomo_menu": "Focus & Minuteurs", "focus_25": "Focus 25 min", "sprint_45": "Sprint 45 min", "break_5": "Pause 5 min", "tmr_5": "Minuteur 5 min", "tmr_15": "Minuteur 15 min", "resume": "Reprendre", "pause": "Pause", "reset_pomo": "Réinitialiser Pomodoro", "clear_shelf": "Vider l'étagère", "hide": "Masquer l'îlot", "focus_lbl": "Focus", "sprint_lbl": "Sprint", "break_lbl": "Pause", "short_lbl": "Court"},
    },
    "es": {
        "tabs": {"home": "Inicio", "shelf": "Estante", "timers": "Reloj", "stats": "PC", "clipboard": "Porta"},
        "hint_idle": "Pasa el cursor por un icono · Rueda: volumen / derecha: brillo / Ctrl: pestañas",
        "tips": {
            "pin": "Fijar o soltar la Isla", "mic": "Activar o silenciar micrófono", "open": "Abrir ventana de Noah",
            "tab_home": "Inicio: estado en vivo, reproductor y acciones rápidas",
            "tab_shelf": "Estante: suelta archivos, arrástralos fuera o envía por PairDrop",
            "tab_timers": "Reloj: preajustes 5/15/25/45m, temporizadores y cronómetro",
            "tab_stats": "PC y Mezclador: gráficos CPU/RAM/GPU, brillo y volumen por app",
            "tab_clipboard": "Portapapeles: historial local (clic para copiar)",
            "chat": "Chat rápido con Noah", "pomo": "Pomodoro 25 min", "awake": "Modo café (No suspender)",
            "color": "Cuentagotas (HEX/RGB)", "dictate": "Dictado por voz", "translate": "Traducir pantalla (OCR)",
            "help": "Mostrar guía de iconos", "hide": "Ocultar Isla",
            "prev": "Pista anterior", "play": "Reproducir / Pausar", "next": "Siguiente pista", "stop": "Detener audio",
            "park": "Aparcar ventana en Park & Resume", "palette": "Abrir paleta rápida (Ctrl+K)",
            "pairdrop": "Mando móvil y PairDrop (QR)", "vol_dn": "Bajar volumen 5%", "vol_up": "Subir volumen 5%",
            "sh_add": "Añadir archivos al Estante", "sh_pair": "Abrir PairDrop", "sh_clear": "Vaciar Estante",
            "tmr_add": "Iniciar temporizador propio", "sw_tog": "Cronómetro Iniciar / Pausar", "sw_rst": "Reiniciar cronómetro",
            "lock": "Bloquear pantalla", "bri_dn": "Bajar brillo 5%", "bri_up": "Subir brillo 5%",
            "mix_ref": "Actualizar mezclador de audio", "clip_ref": "Actualizar portapapeles",
            "done": "Marcar completado", "proactive": "Ejecutar sugerencia", "meeting": "Unirse a la reunión",
        },
        "legend": [("mic", "Oídos"), ("chat", "Chat"), ("pomodoro", "Foco"), ("coffee", "Café"), ("pipette", "Color"), ("dictate", "Dictado"), ("translate", "Trad."), ("pin", "Fijar"), ("park", "Aparcar"), ("command", "Paleta"), ("phone", "Móvil"), ("close", "Cerrar")],
        "txt": {
            "media_idle": "Reproductor listo · rueda para volumen", "shelf_hint": "Suelta un archivo o arrástralo fuera:",
            "shelf_empty": "Estante vacío — suelta un archivo", "timers_empty": "Sin temporizadores activos", "tmr_ph": "Nombre…",
            "sw_lbl": "Cronómetro: {t}", "sw_run": " (activo)", "mixer_empty": "Pulsa actualizar para ver apps",
            "clip_hint": "Historial del portapapeles (clic para copiar):", "clip_empty": "Historial vacío",
            "park_btn": "Aparcar", "palette_btn": "Paleta", "pairdrop_btn": "PairDrop", "sh_add_btn": "Archivo",
            "sh_pair_btn": "Móvil", "clip_ref_btn": "Actualizar", "meeting_btn": "Unirse", "proactive_btn": "Ejecutar",
            "confirm_yes": "Permitir", "confirm_no": "Denegar", "ready_title": "Noah · Listo",
            "ready_sub_on": "Oídos ON · Suelta un archivo o explora las pestañas", "ready_sub_off": "Oídos OFF · Suelta un archivo o explora las pestañas",
            "min_suf": "m", "tmr_preset_tip": "Iniciar «{label}» de {min} min",
            "stats_idle": "CPU — · RAM — · Red —", "spark_empty": "Recopilando CPU / RAM / GPU…",
            "mixer_tip": "Clic — bajar volumen -15%; doble clic — Silenciar", "net_unit": "KB/s",
            "sh_open": "Abrir archivo", "sh_copy": "Copiar ruta", "sh_rem": "Quitar del Estante",
            "hide_proactive": "Cerrar sugerencia", "drop_hud_t": "Soltar en Estante", "drop_hud_s": "Listo para PairDrop",
            "wait_conf_t": "Confirmación", "wait_conf_s": "Elige abajo o abre el panel",
            "notif_t": "Aviso", "sys_act": "Acción del sistema", "listen_t": "Escuchando", "listen_s": "Escuchando comando…",
            "think_t": "Pensando…", "act_pref": "Ejecutando: {tool}", "act_t": "Ejecutando…",
            "speak_t": "Hablando", "speak_s": "Respondiendo por voz", "work_s": "Trabajando en ello",
            "paused_tag": " (pausa)", "pomo_sub": "Sesión de foco · {pct}%", "tmr_sub": "Temporizadores activos: {cnt} · {pct}%",
            "music_def": "Música", "media_sub": "Reproduciendo", "shelf_t": "Estante: {cnt} archivo(s)",
            "shelf_s": "Último: {name} · Listo para enviar", "rem_soon": "pronto", "rem_s": "Recordatorio: {text}", "pro_def": "Consejo Noah",
            "clip_copied": "Copiado al portapapeles", "meeting_open": "Abriendo reunión", "confirm_def": "¿Permitir acción?",
            "sh_add_title": "Añadir archivos al Estante", "pomo_done_t": "🍅 Foco completado",
            "pomo_done_s": "Sesión «{label}» finalizada — ¡toca descanso!", "tmr_done_t": "⏱ Temporizador listo",
            "tmr_done_s": "«{label}» — ¡tiempo terminado!", "caps_on": "Bloq Mayús ON", "caps_off": "Bloq Mayús OFF",
            "caps_sub": "Estado del teclado", "batt_t": "Batería {pct}%", "batt_s": "Se recomienda conectar cargador",
            "shelf_item_tip": "Arrastra fuera o haz doble clic para abrir",
            "timer_item_tip": "Clic — pausar/reanudar · Doble clic — eliminar",
        },
        "menu": {"ask": "Preguntar a Noah", "panel": "Abrir panel de Noah", "palette": "Paleta rápida", "ears_off": "Apagar oídos", "ears_on": "Encender oídos", "unpin": "Soltar Isla", "pin": "Fijar expandida", "minimal": "Modo mínimo", "pet": "Mascota Micro-Noah", "screen": "Pantalla de Isla", "scr_primary": "Monitor principal", "scr_cursor": "Seguir al cursor", "fs_hide": "Auto-ocultar en juegos", "awake_off": "Desactivar No suspender", "awake_on": "Café: No suspender PC", "color": "Cuentagotas (HEX)", "translate": "Traducir pantalla (OCR)", "dictate": "Dictado por voz", "pomo_menu": "Foco y Temporizadores", "focus_25": "Foco 25 min", "sprint_45": "Sprint 45 min", "break_5": "Descanso 5 min", "tmr_5": "Temporizador 5 min", "tmr_15": "Temporizador 15 min", "resume": "Reanudar", "pause": "Pausa", "reset_pomo": "Reiniciar Pomodoro", "clear_shelf": "Vaciar estante", "hide": "Ocultar Isla", "focus_lbl": "Foco", "sprint_lbl": "Sprint", "break_lbl": "Descanso", "short_lbl": "Corto"},
    },
    "uk": {
        "tabs": {"home": "Огляд", "shelf": "Полиця", "timers": "Таймери", "stats": "ПК", "clipboard": "Буфер"},
        "hint_idle": "Наведіть на іконку для підказки · Колесо: гучність / справа — яскравість / Ctrl — вкладки",
        "tips": {
            "pin": "Закріпити / відкріпити Острівець", "mic": "Увімкнути або вимкнути мікрофон", "open": "Відкрити головне вікно Ноя",
            "tab_home": "Огляд: стан Ноя, медіаплеєр та швидкі дії",
            "tab_shelf": "Полиця: перетягування файлів сюди, назовні та на телефон (PairDrop)",
            "tab_timers": "Таймери: пресети 5/15/25/45 хв, свої таймери та секундомір",
            "tab_stats": "ПК та Мікшер: графіки CPU/RAM/GPU, яскравість та гучність програм",
            "tab_clipboard": "Буфер: локальна історія скопійованого",
            "chat": "Швидкий чат з Ноєм", "pomo": "Pomodoro фокус-таймер 25 хв", "awake": "Кава-режим (не засинати)",
            "color": "Піпетка кольору екрана", "dictate": "Голосове диктування", "translate": "Перекласти текст з екрана",
            "help": "Показати підказку по іконках", "hide": "Сховати Острівець",
            "prev": "Попередній трек", "play": "Пауза / відтворити", "next": "Наступний трек", "stop": "Зупинити медіа",
            "park": "Запаркувати вікно в Park & Resume", "palette": "Швидка палітра команд (Ctrl+K)",
            "pairdrop": "Мобільний пульт та PairDrop (QR)", "vol_dn": "Зменшити гучність на 5%", "vol_up": "Збільшити гучність на 5%",
            "sh_add": "Вибрати файли на Полицю", "sh_pair": "Відкрити PairDrop", "sh_clear": "Очистити Полицю",
            "tmr_add": "Запустити свій таймер", "sw_tog": "Старт / пауза секундоміра", "sw_rst": "Скинути секундомір",
            "lock": "Заблокувати екран", "bri_dn": "Зменшити яскравість на 5%", "bri_up": "Збільшити яскравість на 5%",
            "mix_ref": "Оновити аудіомікшер", "clip_ref": "Оновити історію буфера",
            "done": "Позначити виконаним", "proactive": "Виконати дію Ноя", "meeting": "Увійти на дзвінок",
        },
        "legend": [("mic", "Вуха"), ("chat", "Чат"), ("pomodoro", "Фокус"), ("coffee", "Кава"), ("pipette", "Піпетка"), ("dictate", "Дикт."), ("translate", "Перекл."), ("pin", "Закріп."), ("park", "Парк."), ("command", "Палітра"), ("phone", "Пульт"), ("close", "Схов.")],
        "txt": {
            "media_idle": "Медіаплеєр готовий · крутіть колесо для гучності", "shelf_hint": "Перетягніть файл сюди або назовні:",
            "shelf_empty": "Полиця порожня — киньте файл сюди", "timers_empty": "Немає активних таймерів", "tmr_ph": "Назва…",
            "sw_lbl": "Секундомір: {t}", "sw_run": " (іде)", "mixer_empty": "Натисніть оновити для мікшера",
            "clip_hint": "Локальна історія буфера (клік — копіювати):", "clip_empty": "Історія буфера порожня",
            "park_btn": "Запаркувати", "palette_btn": "Палітра", "pairdrop_btn": "PairDrop", "sh_add_btn": "Файл",
            "sh_pair_btn": "Пульт", "clip_ref_btn": "Оновити", "meeting_btn": "Увійти", "proactive_btn": "Виконати",
            "confirm_yes": "Дозволити", "confirm_no": "Відхилити", "ready_title": "Ной · Готовий",
            "ready_sub_on": "Вуха увімкнено · Киньте файл чи відкрийте вкладки", "ready_sub_off": "Вуха вимкнено · Киньте файл чи відкрийте вкладки",
            "min_suf": "хв", "tmr_preset_tip": "Запустити «{label}» на {min} хв",
            "stats_idle": "CPU — · RAM — · Мережа —", "spark_empty": "Збір телеметрії CPU / RAM / GPU…",
            "mixer_tip": "Клік — тихіше на 15%; подвійний клік — Mute/Unmute", "net_unit": "КБ/с",
            "sh_open": "Відкрити файл", "sh_copy": "Копіювати шлях", "sh_rem": "Прибрати з Полиці",
            "hide_proactive": "Закрити підказку", "drop_hud_t": "Відпустіть для Полиці", "drop_hud_s": "Готово для PairDrop",
            "wait_conf_t": "Чекаю підтвердження", "wait_conf_s": "Оберіть нижче або в панелі",
            "notif_t": "Сповіщення", "sys_act": "Системна дія", "listen_t": "Слухаю", "listen_s": "Слухаю команду…",
            "think_t": "Думаю…", "act_pref": "Виконую: {tool}", "act_t": "Виконую…",
            "speak_t": "Відповідаю", "speak_s": "Озвучую відповідь", "work_s": "Працюю над запитом",
            "paused_tag": " (пауза)", "pomo_sub": "Фокус-сесія · {pct}%", "tmr_sub": "Активних таймерів: {cnt} · {pct}%",
            "music_def": "Музика", "media_sub": "Зараз грає", "shelf_t": "Полиця: {cnt} файл(ів)",
            "shelf_s": "Останній: {name} · Готово до надсилання", "rem_soon": "скоро", "rem_s": "Нагадування: {text}", "pro_def": "Порада Ноя",
            "clip_copied": "Скопійовано в буфер", "meeting_open": "Відкриваю дзвінок", "confirm_def": "Дозволити дію?",
            "sh_add_title": "Додати файли на Полицю Ноя", "pomo_done_t": "🍅 Фокус завершено",
            "pomo_done_s": "Сесія «{label}» закінчена — час зробити перерву!", "tmr_done_t": "⏱ Таймер завершено",
            "tmr_done_s": "«{label}» — час вийшов!", "caps_on": "Caps Lock УВІМК", "caps_off": "Caps Lock ВИМК",
            "caps_sub": "Стан регістру клавіатури", "batt_t": "Заряд {pct}%", "batt_s": "Рекомендується підключити живлення",
            "shelf_item_tip": "Потягніть назовні (Drag-out) або двічі клікніть для відкриття",
            "timer_item_tip": "Клік — пауза/далі · Подвійний клік — видалити",
        },
        "menu": {"ask": "Спитати Ноя", "panel": "Відкрити панель Ноя", "palette": "Швидка палітра команд", "ears_off": "Вимкнути вуха", "ears_on": "Увімкнути вуха", "unpin": "Відкріпити Острівець", "pin": "Закріпити розкритим", "minimal": "Мінімалістичний режим", "pet": "Улюбленець «Мікро-Ной»", "screen": "Екран Острівця", "scr_primary": "Основний монітор", "scr_cursor": "Слідувати за курсором", "fs_hide": "Автоприховування в іграх", "awake_off": "Вимкнути «Не спати»", "awake_on": "Кава: Не засинати", "color": "Піпетка кольору (HEX)", "translate": "Перекласти екран (OCR)", "dictate": "Голосове диктування", "pomo_menu": "Фокус і Таймери", "focus_25": "Фокус 25 хв", "sprint_45": "Спринт 45 хв", "break_5": "Перерва 5 хв", "tmr_5": "Швидкий таймер 5 хв", "tmr_15": "Швидкий таймер 15 хв", "resume": "Продовжити", "pause": "Пауза", "reset_pomo": "Скинути Pomodoro", "clear_shelf": "Очистити полицю файлів", "hide": "Сховати Острівець", "focus_lbl": "Фокус", "sprint_lbl": "Спринт", "break_lbl": "Перерва", "short_lbl": "Короткий"},
    },
    "kk": {
        "tabs": {"home": "Шолу", "shelf": "Сөре", "timers": "Таймер", "stats": "ДК", "clipboard": "Буфер"},
        "hint_idle": "Белгішеге тінтуір апарыңыз · Дөңгелек: дыбыс / оң жақ — жарық / Ctrl — қойындылар",
        "tips": {
            "pin": "Аралшаны бекіту / босату", "mic": "Микрофонды қосу / өшіру", "open": "Ной терезесін ашу",
            "tab_home": "Шолу: Ной күйі, медиаплеер және жылдам әрекеттер",
            "tab_shelf": "Сөре: файлдарды осында тастау, сыртқа сүйреу және PairDrop",
            "tab_timers": "Таймер: 5/15/25/45 мин, өз таймеріңіз және секундомер",
            "tab_stats": "ДК & Микшер: CPU/RAM/GPU графигі, жарық және бағдарлама дыбысы",
            "tab_clipboard": "Буфер: көшірілген мәтіндер тарихы",
            "chat": "Жылдам чат", "pomo": "Pomodoro 25 мин таймер", "awake": "Кофе-режим (ұйықтатпау)",
            "color": "Түс тамшуыры", "dictate": "Дауыспен теру", "translate": "Экранды аудару",
            "help": "Белгішелер анықтамасы", "hide": "Аралшаны жасыру",
            "prev": "Алдыңғы трек", "play": "Ойнату / Кідірту", "next": "Келесі трек", "stop": "Тоқтату",
            "park": "Терезені Park & Resume ішіне сақтау", "palette": "Жылдам пәрмендер палитрасы",
            "pairdrop": "Мобильді пульт және PairDrop (QR)", "vol_dn": "Дыбысты 5% азайту", "vol_up": "Дыбысты 5% көтеру",
            "sh_add": "Сөреге файл қосу", "sh_pair": "PairDrop ашу", "sh_clear": "Сөрені тазарту",
            "tmr_add": "Таймер қосу", "sw_tog": "Секундомер Бастау / Кідірту", "sw_rst": "Секундомерді нөлдеу",
            "lock": "Экранды құлыптау", "bri_dn": "Жарықты 5% азайту", "bri_up": "Жарықты 5% арттыру",
            "mix_ref": "Аудио микшерді жаңарту", "clip_ref": "Буфер тарихын жаңарту",
            "done": "Орындалды деп белгілеу", "proactive": "Ұсынысты орындау", "meeting": "Қоңырауға кіру",
        },
        "legend": [("mic", "Құлақ"), ("chat", "Чат"), ("pomodoro", "Фокус"), ("coffee", "Кофе"), ("pipette", "Түс"), ("dictate", "Теру"), ("translate", "Аудару"), ("pin", "Бекіту"), ("park", "Сақтау"), ("command", "Палитра"), ("phone", "Пульт"), ("close", "Жабу")],
        "txt": {
            "media_idle": "Медиаплеер дайын · дыбыс үшін дөңгелекті айналдырыңыз", "shelf_hint": "Файлды осында тастаңыз немесе сыртқа сүйреңіз:",
            "shelf_empty": "Сөре бос — файл тастаңыз", "timers_empty": "Белсенді таймер жоқ", "tmr_ph": "Атауы…",
            "sw_lbl": "Секундомер: {t}", "sw_run": " (жүріп тұр)", "mixer_empty": "Аудио микшерді жүктеу үшін жаңартыңыз",
            "clip_hint": "Буфер тарихы (көшіру үшін басыңыз):", "clip_empty": "Буфер тарихы бос",
            "park_btn": "Сақтау", "palette_btn": "Палитра", "pairdrop_btn": "PairDrop", "sh_add_btn": "Файл",
            "sh_pair_btn": "Пульт", "clip_ref_btn": "Жаңарту", "meeting_btn": "Кіру", "proactive_btn": "Орындау",
            "confirm_yes": "Рұқсат ету", "confirm_no": "Бас тарту", "ready_title": "Ной · Дайын",
            "ready_sub_on": "Құлақ қосулы · Файл тастаңыз не қойындыларды ашыңыз", "ready_sub_off": "Құлақ өшірулі · Файл тастаңыз не қойындыларды ашыңыз",
            "min_suf": "м", "tmr_preset_tip": "«{label}» таймерін {min} мин іске қосу",
            "stats_idle": "CPU — · RAM — · Желі —", "spark_empty": "CPU / RAM / GPU деректері жиналуда…",
            "mixer_tip": "Басу — дыбыс -15%; қос басу — Mute/Unmute", "net_unit": "КБ/с",
            "sh_open": "Файлды ашу", "sh_copy": "Жолын көшіру", "sh_rem": "Сөреден алып тастау",
            "hide_proactive": "Кеңесті жабу", "drop_hud_t": "Сөреге тастаңыз", "drop_hud_s": "PairDrop үшін дайын",
            "wait_conf_t": "Растау қажет", "wait_conf_s": "Төменнен таңдаңыз не панельді ашыңыз",
            "notif_t": "Хабарлама", "sys_act": "Жүйелік әрекет", "listen_t": "Тыңдап тұрмын", "listen_s": "Пәрмен күтудемін…",
            "think_t": "Ойланудамын…", "act_pref": "Орындалуда: {tool}", "act_t": "Орындалуда…",
            "speak_t": "Жауап берудемін", "speak_s": "Дауыспен оқудамын", "work_s": "Сұрауды өңдеудемін",
            "paused_tag": " (кідіріс)", "pomo_sub": "Фокус-сессия · {pct}%", "tmr_sub": "Белсенді таймер: {cnt} · {pct}%",
            "music_def": "Музыка", "media_sub": "Ойнап тұр", "shelf_t": "Сөре: {cnt} файл",
            "shelf_s": "Соңғысы: {name} · Жіберуге дайын", "rem_soon": "жақында", "rem_s": "Еске салу: {text}", "pro_def": "Ной кеңесі",
            "clip_copied": "Буферге көшірілді", "meeting_open": "Қоңырауды ашу", "confirm_def": "Әрекетке рұқсат беру?",
            "sh_add_title": "Ной сөресіне файл қосу", "pomo_done_t": "🍅 Фокус аяқталды",
            "pomo_done_s": "«{label}» сессиясы бітті — үзіліс жасаңыз!", "tmr_done_t": "⏱ Таймер аяқталды",
            "tmr_done_s": "«{label}» — уақыт бітті!", "caps_on": "Caps Lock ҚОСУЛЫ", "caps_off": "Caps Lock ӨШІРУЛІ",
            "caps_sub": "Пернетақта регистрі", "batt_t": "Қуат {pct}%", "batt_s": "Қуат көзіне қосу ұсынылады",
            "shelf_item_tip": "Сыртқа сүйреңіз (Drag-out) не ашу үшін қос басыңыз",
            "timer_item_tip": "Басу — кідірту/жалғастыру · Қос басу — өшіру",
        },
        "menu": {"ask": "Нойдан сұрау", "panel": "Ной панелін ашу", "palette": "Жылдам пәрмендер", "ears_off": "Құлақты өшіру", "ears_on": "Құлақты қосу", "unpin": "Аралшаны босату", "pin": "Ашық күйде бекіту", "minimal": "Минимал режим", "pet": "Микро-Ной серігі", "screen": "Аралша экраны", "scr_primary": "Негізгі монитор", "scr_cursor": "Меңзер соңынан жүру", "fs_hide": "Ойында жасыру", "awake_off": "«Ұйықтатпау» өшіру", "awake_on": "Кофе: ДК ұйықтатпау", "color": "Түс тамшуыры (HEX)", "translate": "Экранды аудару (OCR)", "dictate": "Дауыспен теру", "pomo_menu": "Фокус және Таймер", "focus_25": "Фокус 25 мин", "sprint_45": "Спринт 45 мин", "break_5": "Үзіліс 5 мин", "tmr_5": "Жылдам таймер 5 мин", "tmr_15": "Жылдам таймер 15 мин", "resume": "Жалғастыру", "pause": "Кідірту", "reset_pomo": "Pomodoro нөлдеу", "clear_shelf": "Файл сөресін тазарту", "hide": "Аралшаны жасыру", "focus_lbl": "Фокус", "sprint_lbl": "Спринт", "break_lbl": "Үзіліс", "short_lbl": "Қысқа"},
    },
}


def _island_pack(lang: str) -> dict:
    code = str(lang or "ru").strip().lower()[:2] or "ru"
    if code not in _ISLAND_I18N:
        code = "ru"
    base_key = "ru" if code in ("ru", "uk", "kk") else "en"
    base = _ISLAND_I18N[base_key]
    raw = _ISLAND_I18N[code]
    if code == base_key:
        return raw
    return {
        "tabs": {**base["tabs"], **raw.get("tabs", {})},
        "hint_idle": raw.get("hint_idle") or base["hint_idle"],
        "tips": {**base["tips"], **raw.get("tips", {})},
        "legend": raw.get("legend") or base["legend"],
        "txt": {**base["txt"], **raw.get("txt", {})},
        "menu": {**base["menu"], **raw.get("menu", {})},
    }


def build_pet_grid(state: str = "idle", frame: int = 0) -> tuple[str, tuple[str, ...]]:
    """Оригинальный векторно-пиксельный мини-компаньон Ноя «Микро-Ной» (10x8, clean-room).

    Символы сетки: ``.`` — прозрачно, ``#`` — корпус, ``E`` — светящийся визор/глаза,
    ``!`` — акцентный маячок (подтверждение/успех/ошибка).
    """
    st = str(state or "idle").strip().lower()
    f = int(frame) & 3

    if st in ("waiting_confirm", "needs_confirm"):
        # Внимательный янтарный страж с поднятой антенной '!'
        rows = (
            "....!!....",
            "....##....",
            ".########.",
            "##E####E##",
            "##########",
            ".########.",
            "..##..##.." if (f % 2 == 0) else ".##....##.",
            "..........",
        )
        return ("#F59E0B", rows)

    if st in ("thinking", "acting", "working", "speaking"):
        # Активно работает — бегущий глаз по визору + шаг
        if f == 0:
            visor = "#EE######"
        elif f == 1:
            visor = "##EE#####"
        elif f == 2:
            visor = "#####EE##"
        else:
            visor = "######EE#"
        rows = (
            "..#....#..",
            "..######..",
            ".########.",
            f"#{visor}#"[0:10],
            "##########",
            ".########.",
            "..##..##.." if (f % 2 == 0) else ".##....##.",
            "..........",
        )
        return ("#38BDF8" if st != "speaking" else "#2DD4BF", rows)

    if st == "listening":
        # Навострённые антенны при слушании
        rows = (
            "!........!",
            ".#......#.",
            ".########.",
            "##EE##EE##",
            "##########",
            ".########.",
            "..##..##..",
            "..........",
        )
        return ("#10B981", rows)

    if st == "done":
        # Радостный прыжок
        rows = (
            "....!!....",
            "..######..",
            ".##E##E##.",
            ".########.",
            "..######..",
            "..##..##..",
            "..........",
            "..........",
        )
        return ("#22C55E", rows)

    if st == "error":
        rows = (
            "..!....!..",
            ".########.",
            "##!####!##",
            "##########",
            ".########.",
            "..##..##..",
            "..........",
            "..........",
        )
        return ("#EF4444", rows)

    if st == "sleeping":
        # Дремлет с прикрытыми глазами
        rows = (
            "........!.",
            "......!...",
            ".########.",
            "##..##..##",
            "##########",
            ".########.",
            "..######..",
            "..........",
        )
        return ("#64748B", rows)

    # idle: мягкое дыхание и моргание раз в 4 такта
    eyes = "##..##..##" if f == 3 else "##E####E##"
    rows = (
        "..#....#..",
        ".########.",
        f"{eyes}",
        "##########",
        "##########",
        ".########.",
        "..##..##..",
        "..........",
    )
    return ("#06B6D4", rows)


@dataclass
class IslandModel:
    """Приоритизатор отображаемого состояния Островка (без зависимости от Qt)."""

    core_state: str = "idle"          # idle | listening | thinking | acting | speaking | waiting_confirm | offline
    detail: str = ""
    voice_partial: str = ""
    tool_name: str = ""
    wake_enabled: bool = True
    speaking: bool = False
    audio_level: float = 0.0
    system_hint: str = ""
    mood: str = "calm"
    proactive_event: dict = field(default_factory=dict)
    proactive_expires_ts: float = 0.0
    media: dict = field(default_factory=dict)
    upcoming_reminder: dict | None = None
    alert_title: str = ""
    alert_text: str = ""
    alert_expires_ts: float = 0.0
    user_name: str = ""

    # Блок 8: Shelf (файловая полка), Pomodoro, короткий HUD, fullscreen auto-hide
    shelf_items: list[dict] = field(default_factory=list)
    pomodoro: dict = field(default_factory=lambda: {
        "active": False,
        "paused": False,
        "label": "Фокус",
        "duration_sec": 25 * 60,
        "end_ts": 0.0,
        "remaining_sec": 0.0,
    })
    hud_badge: str = ""
    hud_title: str = ""
    hud_text: str = ""
    hud_accent: str = "#38BDF8"
    hud_expires_ts: float = 0.0
    auto_hide_fullscreen: bool = True
    fullscreen_suppressed: bool = False

    # Noah Island Studio (clean-room хаб-возможности)
    active_tab: str = "home"
    pinned: bool = False
    minimal_mode: bool = False
    screen_mode: str = "primary"      # primary | cursor
    hover_to_expand: bool = True
    hover_delay_ms: int = 450
    keep_awake: bool = False
    keep_awake_until_str: str = ""
    privacy_mic_active: bool = False
    privacy_cam_active: bool = False
    telemetry: dict = field(default_factory=dict)
    audio_sessions: list[dict] = field(default_factory=list)
    clipboard_items: list[dict] = field(default_factory=list)
    last_color: dict = field(default_factory=dict)
    pet_enabled: bool = True
    confirm_pending: dict | None = None
    lang: str = "ru"
    last_activity_ts: float = field(default_factory=time.monotonic)
    _timer_mgr: TimerManager = field(default_factory=TimerManager, repr=False)
    _alerted_timer_ids: set[str] = field(default_factory=set, repr=False)

    def set_language(self, lang: str) -> None:
        code = str(lang or "ru").strip().lower()[:2] or "ru"
        self.lang = code if code in _ISLAND_I18N else "ru"

    def set_core_state(self, state: str, detail: str = "", tool_name: str = "") -> None:
        self.core_state = str(state or "idle").strip().lower() or "idle"
        self.detail = str(detail or "").strip()
        if tool_name:
            self.tool_name = str(tool_name).strip()
        elif self.core_state not in ("acting", "waiting_confirm"):
            self.tool_name = ""
        self.last_activity_ts = time.monotonic()
        if self.core_state == "idle":
            self.voice_partial = ""
            self.tool_name = ""

    def set_pet_enabled(self, enabled: bool) -> None:
        self.pet_enabled = bool(enabled)

    def set_confirm_pending(self, req: dict | None) -> None:
        if isinstance(req, dict) and req.get("id"):
            try:
                ts_val = float(req.get("ts") or time.monotonic())
                if not math.isfinite(ts_val):
                    ts_val = time.monotonic()
            except (TypeError, ValueError):
                ts_val = time.monotonic()
            self.confirm_pending = {
                "id": str(req["id"]),
                "action": str(req.get("action") or ""),
                "title": str(req.get("title") or "Разрешить действие?"),
                "ts": ts_val,
            }
            self.last_activity_ts = time.monotonic()
        else:
            self.confirm_pending = None

    def clear_confirm_pending(self, req_id: str | None = None) -> None:
        if req_id is None or (isinstance(self.confirm_pending, dict) and self.confirm_pending.get("id") == req_id):
            self.confirm_pending = None

    def set_voice_partial(self, text: str) -> None:
        self.voice_partial = str(text or "").strip()
        if self.voice_partial and self.core_state == "idle":
            self.core_state = "listening"

    def set_speaking(self, speaking: bool, level: float = 0.65) -> None:
        self.speaking = bool(speaking)
        if not self.speaking:
            self.audio_level = 0.0
        else:
            self.set_audio_level(level)

    def set_audio_level(self, level: float) -> None:
        try:
            f = float(level or 0.0)
            self.audio_level = max(0.0, min(1.0, f)) if math.isfinite(f) else 0.0
        except (TypeError, ValueError):
            self.audio_level = 0.0

    def set_system_hint(self, hint: str) -> None:
        self.system_hint = str(hint or "").strip()[:48]

    def set_mood(self, mood: str) -> None:
        self.mood = str(mood or "calm").strip().lower() or "calm"

    def set_active_tab(self, tab: str) -> str:
        t = str(tab or "home").strip().lower()
        if t in _TAB_IDS:
            self.active_tab = t
        return self.active_tab

    def cycle_tab(self, step: int = 1) -> str:
        idx = _TAB_IDS.index(self.active_tab) if self.active_tab in _TAB_IDS else 0
        nxt = (idx + (1 if step >= 0 else -1)) % len(_TAB_IDS)
        self.active_tab = _TAB_IDS[nxt]
        return self.active_tab

    def set_pinned(self, pinned: bool) -> None:
        self.pinned = bool(pinned)

    def set_minimal_mode(self, minimal: bool) -> None:
        self.minimal_mode = bool(minimal)

    def set_screen_mode(self, mode: str) -> None:
        m = str(mode or "primary").strip().lower()
        self.screen_mode = "cursor" if m == "cursor" else "primary"

    def set_keep_awake(self, enabled: bool, until_str: str = "") -> None:
        self.keep_awake = bool(enabled)
        self.keep_awake_until_str = str(until_str or "").strip()[:24] if enabled else ""

    def set_privacy_indicators(self, mic: bool | None = None, cam: bool | None = None) -> None:
        if mic is not None:
            self.privacy_mic_active = bool(mic)
        if cam is not None:
            self.privacy_cam_active = bool(cam)

    def set_telemetry(self, telemetry: dict | None) -> None:
        self.telemetry = dict(telemetry) if isinstance(telemetry, dict) else {}

    def set_audio_sessions(self, sessions: list[dict] | None) -> None:
        clean: list[dict] = []
        for s in (sessions or [])[:12]:
            if isinstance(s, dict) and s.get("name"):
                if "volume_pct" in s and s.get("volume_pct") is not None:
                    raw_v = s.get("volume_pct")
                    scale_unit = False
                elif "volume" in s and s.get("volume") is not None:
                    raw_v = s.get("volume")
                    scale_unit = True
                else:
                    raw_v = 100
                    scale_unit = False
                try:
                    vf = 100.0 if raw_v is None else float(raw_v)
                    if math.isfinite(vf) and scale_unit and 0.0 <= vf <= 1.0:
                        vf *= 100.0
                    vp = 100 if not math.isfinite(vf) else max(0, min(100, int(round(vf))))
                except (TypeError, ValueError):
                    vp = 100
                clean.append({
                    "id": s.get("id", 0),
                    "name": str(s["name"])[:48],
                    "volume_pct": vp,
                    "muted": bool(s.get("muted", False)),
                })
        self.audio_sessions = clean

    def set_clipboard_items(self, items: list[dict] | None) -> None:
        clean: list[dict] = []
        for it in (items or [])[:25]:
            if isinstance(it, dict) and it.get("text"):
                clean.append({
                    "id": it.get("id"),
                    "ts": float(it.get("ts") or 0.0),
                    "text": str(it["text"]),
                })
            elif isinstance(it, str) and it.strip():
                clean.append({"id": None, "ts": 0.0, "text": it.strip()})
        self.clipboard_items = clean

    def prepend_clipboard_text(self, text: str, ts: float | None = None) -> None:
        txt = str(text or "").strip()
        if not txt:
            return
        cur = time.time() if ts is None else float(ts)
        deduped = [it for it in self.clipboard_items if it.get("text") != txt]
        deduped.insert(0, {"id": None, "ts": cur, "text": txt})
        self.clipboard_items = deduped[:25]

    def set_last_color(self, color_info: dict | None) -> None:
        self.last_color = dict(color_info) if isinstance(color_info, dict) else {}

    def set_proactive_event(
        self,
        event: dict | None,
        ttl_sec: float = 20.0,
        now: float | None = None,
    ) -> None:
        if not isinstance(event, dict) or not (event.get("title") or event.get("text")):
            self.proactive_event = {}
            self.proactive_expires_ts = 0.0
            return
        cur = time.monotonic() if now is None else float(now)
        self.proactive_event = dict(event)
        self.proactive_expires_ts = cur + max(4.0, float(ttl_sec))

    def clear_proactive_event(self) -> None:
        self.proactive_event = {}
        self.proactive_expires_ts = 0.0

    def set_media(self, media: dict | None) -> None:
        self.media = dict(media) if isinstance(media, dict) else {}

    def set_reminders(self, items: list[dict] | None) -> None:
        if not items:
            self.upcoming_reminder = None
            return

        def _due_key(r: dict) -> float:
            try:
                v = float(r.get("due_ts") or 0.0)
                return v if math.isfinite(v) else 0.0
            except (TypeError, ValueError):
                return 0.0

        ordered = sorted((r for r in items if isinstance(r, dict)), key=_due_key)
        self.upcoming_reminder = dict(ordered[0]) if ordered else None

    def push_alert(self, title: str, text: str, ttl_sec: float = 12.0, now: float | None = None) -> None:
        cur = time.monotonic() if now is None else float(now)
        self.alert_title = str(title or "Ной").strip()
        self.alert_text = str(text or "").strip()
        self.alert_expires_ts = cur + max(2.0, float(ttl_sec))

    def clear_alert(self) -> None:
        self.alert_title = ""
        self.alert_text = ""
        self.alert_expires_ts = 0.0

    # ── HUD-импульсы (2–3 сек) ───────────────────────────────────────────
    def push_hud(
        self,
        badge: str,
        title: str,
        text: str = "",
        ttl_sec: float = 2.6,
        accent: str = "#38BDF8",
        now: float | None = None,
    ) -> None:
        cur = time.monotonic() if now is None else float(now)
        self.hud_badge = str(badge or "✦").strip()
        self.hud_title = str(title or "").strip()
        self.hud_text = str(text or "").strip()
        self.hud_accent = str(accent or "#38BDF8").strip()
        self.hud_expires_ts = cur + max(0.8, float(ttl_sec))

    def clear_hud(self) -> None:
        self.hud_title = ""
        self.hud_text = ""
        self.hud_expires_ts = 0.0

    # ── Полка файлов (PairDrop Shelf) ────────────────────────────────────
    def set_shelf_items(self, items: list[dict] | None) -> None:
        prev_paths = {
            str(it.get("name") or ""): str(it.get("path") or "")
            for it in self.shelf_items
            if isinstance(it, dict) and it.get("name") and it.get("path")
        }
        clean: list[dict] = []
        for it in (items or [])[:12]:
            if isinstance(it, dict):
                raw_p = str(it.get("path") or "").strip()
                nm = str(it.get("name") or it.get("title") or os.path.basename(raw_p)).strip()
                if not nm:
                    continue
                pth = raw_p or prev_paths.get(nm, "")
                try:
                    sz = max(0, int(it.get("size") or 0))
                except (TypeError, ValueError):
                    sz = 0
                clean.append({
                    "name": nm,
                    "size": sz,
                    "path": pth,
                })
        self.shelf_items = clean

    def add_shelf_files(self, paths_or_items: list[str | dict]) -> list[dict]:
        seen = {it.get("name") for it in self.shelf_items}
        for raw in paths_or_items or []:
            if isinstance(raw, dict):
                name = str(raw.get("name") or os.path.basename(str(raw.get("path") or ""))).strip()
                path = str(raw.get("path") or "").strip()
                try:
                    sf = float(raw.get("size") or 0)
                    size = max(0, int(round(sf))) if math.isfinite(sf) else 0
                except (TypeError, ValueError, OverflowError):
                    size = 0
            else:
                path = str(raw or "").strip()
                name = os.path.basename(path)
                try:
                    size = int(os.path.getsize(path)) if os.path.isfile(path) else 0
                except OSError:
                    size = 0
            if not name or name in seen:
                continue
            seen.add(name)
            self.shelf_items.append({"name": name, "path": path, "size": size})
            if len(self.shelf_items) >= 12:
                break
        return list(self.shelf_items)

    def remove_shelf_item(self, name: str) -> bool:
        target = str(name or "").strip()
        before = len(self.shelf_items)
        self.shelf_items = [it for it in self.shelf_items if it.get("name") != target]
        return len(self.shelf_items) < before

    def clear_shelf(self) -> None:
        self.shelf_items = []

    # ── Pomodoro Фокус-таймер ────────────────────────────────────────────
    def start_pomodoro(
        self,
        minutes: int = 25,
        label: str = "Фокус",
        now: float | None = None,
    ) -> dict:
        cur = time.monotonic() if now is None else float(now)
        try:
            mf = float(minutes)
            m_val = 25 if not math.isfinite(mf) else int(round(mf))
        except (TypeError, ValueError):
            m_val = 25
        dur = max(60, min(180 * 60, m_val * 60))
        raw_lbl = str(label or "").strip()
        if not raw_lbl or (raw_lbl == "Фокус" and self.lang != "ru"):
            raw_lbl = _island_pack(self.lang)["menu"]["focus_lbl"]
        self.pomodoro = {
            "active": True,
            "paused": False,
            "label": raw_lbl[:32],
            "duration_sec": dur,
            "end_ts": cur + dur,
            "remaining_sec": float(dur),
        }
        return self.pomodoro_snapshot(now=cur)

    def pause_pomodoro(self, now: float | None = None) -> dict:
        cur = time.monotonic() if now is None else float(now)
        if not self.pomodoro.get("active"):
            return self.pomodoro_snapshot(now=cur)
        if not self.pomodoro.get("paused"):
            rem = max(0.0, float(self.pomodoro.get("end_ts") or 0.0) - cur)
            self.pomodoro["remaining_sec"] = rem
            self.pomodoro["paused"] = True
        return self.pomodoro_snapshot(now=cur)

    def resume_pomodoro(self, now: float | None = None) -> dict:
        cur = time.monotonic() if now is None else float(now)
        if not self.pomodoro.get("active"):
            return self.pomodoro_snapshot(now=cur)
        if self.pomodoro.get("paused"):
            rem = max(1.0, float(self.pomodoro.get("remaining_sec") or 60.0))
            self.pomodoro["end_ts"] = cur + rem
            self.pomodoro["paused"] = False
        return self.pomodoro_snapshot(now=cur)

    def reset_pomodoro(self) -> dict:
        self.pomodoro = {
            "active": False,
            "paused": False,
            "label": "Фокус",
            "duration_sec": 25 * 60,
            "end_ts": 0.0,
            "remaining_sec": 0.0,
        }
        return self.pomodoro_snapshot()

    def pomodoro_snapshot(self, now: float | None = None) -> dict:
        cur = time.monotonic() if now is None else float(now)
        p = dict(self.pomodoro)
        if not p.get("active"):
            return {"active": False, "paused": False, "label": p.get("label", "Фокус"), "remaining_sec": 0, "progress": 0.0, "finished": False}
        dur = max(1.0, float(p.get("duration_sec") or 1500.0))
        if p.get("paused"):
            rem = max(0.0, float(p.get("remaining_sec") or 0.0))
        else:
            rem = max(0.0, float(p.get("end_ts") or 0.0) - cur)
        finished = (not p.get("paused")) and rem <= 0.0
        if finished:
            self.pomodoro["active"] = False
            self.pomodoro["remaining_sec"] = 0.0
            ptxt = _island_pack(self.lang)["txt"]
            self.push_alert(
                ptxt["pomo_done_t"],
                ptxt["pomo_done_s"].format(label=p.get("label", "Фокус")),
                ttl_sec=14.0,
                now=cur,
            )
            return {"active": False, "paused": False, "label": p.get("label", "Фокус"), "remaining_sec": 0, "progress": 1.0, "finished": True}
        progress = max(0.0, min(1.0, (dur - rem) / dur))
        return {
            "active": True,
            "paused": bool(p.get("paused")),
            "label": str(p.get("label") or "Фокус"),
            "remaining_sec": int(round(rem)),
            "progress": round(progress, 3),
            "finished": False,
        }

    # ── Мульти-таймеры и секундомер ──────────────────────────────────────
    def start_timer(
        self,
        minutes: float = 5.0,
        label: str = "Таймер",
        *,
        seconds: int | None = None,
        now: float | None = None,
    ) -> dict:
        return self._timer_mgr.start_timer(minutes=minutes, label=label, seconds=seconds, now=now)

    def toggle_timer(self, timer_id: str, now: float | None = None) -> dict | None:
        return self._timer_mgr.toggle_timer(timer_id, now=now)

    def remove_timer(self, timer_id: str) -> bool:
        return self._timer_mgr.remove_timer(timer_id)

    def _push_timer_finished_alert(self, fin: dict, cur: float) -> None:
        tid = str(fin.get("id") or "").strip()
        if tid and tid in self._alerted_timer_ids:
            return
        if tid:
            if len(self._alerted_timer_ids) >= 64:
                self._alerted_timer_ids.clear()
            self._alerted_timer_ids.add(tid)
        ptxt = _island_pack(self.lang)["txt"]
        self.push_alert(
            ptxt["tmr_done_t"],
            ptxt["tmr_done_s"].format(label=fin.get("label", "Таймер")),
            ttl_sec=14.0,
            now=cur,
        )

    def notify_finished_timers(self, finished: list[dict] | None, *, now: float | None = None) -> None:
        cur = time.monotonic() if now is None else float(now)
        for fin in finished or []:
            if isinstance(fin, dict):
                self._push_timer_finished_alert(fin, cur)

    def sync_timers(
        self,
        items: list[dict] | None,
        *,
        finished: list[dict] | None = None,
        now: float | None = None,
    ) -> list[dict]:
        cur = time.monotonic() if now is None else float(now)
        prev_active, prev_finished = self._timer_mgr.snapshot(now=cur)
        incoming_ids = {
            str(it.get("id") or "").strip()
            for it in (items or [])
            if isinstance(it, dict) and it.get("id")
        }
        for fin in (prev_finished if finished is None else finished):
            if isinstance(fin, dict):
                self._push_timer_finished_alert(fin, cur)
        if finished is None:  # Only legacy snapshots lack authoritative finish events.
            for pt in prev_active:
                pid = str(pt.get("id") or "")
                if pid and pid not in incoming_ids and not pt.get("paused"):
                    try:
                        rem_s = float(pt.get("remaining_sec") or 0.0)
                    except (TypeError, ValueError):
                        rem_s = 0.0
                    if rem_s <= 2.5:
                        self._push_timer_finished_alert(pt, cur)
        return self._timer_mgr.sync_from_snapshot(items, now=cur)

    def timers_snapshot(self, now: float | None = None) -> list[dict]:
        cur = time.monotonic() if now is None else float(now)
        active, finished = self._timer_mgr.snapshot(now=cur)
        for fin in finished:
            self._push_timer_finished_alert(fin, cur)
        return active

    def start_stopwatch(self, now: float | None = None) -> dict:
        return self._timer_mgr.start_stopwatch(now=now)

    def pause_stopwatch(self, now: float | None = None) -> dict:
        return self._timer_mgr.pause_stopwatch(now=now)

    def reset_stopwatch(self) -> dict:
        return self._timer_mgr.reset_stopwatch()

    def lap_stopwatch(self, now: float | None = None) -> dict:
        return self._timer_mgr.lap_stopwatch(now=now)

    def stopwatch_snapshot(self, now: float | None = None) -> dict:
        return self._timer_mgr.stopwatch_snapshot(now=now)

    def set_fullscreen_active(self, active: bool) -> None:
        self.fullscreen_suppressed = bool(active)

    def _build_right_wing(self, pomo: dict, timers: list[dict], sw: dict, shelf_cnt: int) -> str:
        parts: list[str] = []
        if self.keep_awake:
            parts.append("☕")
        if not pomo.get("active") and timers:
            parts.append(f"⏱ {timers[0]['remaining_str']}")
        elif sw.get("running"):
            parts.append(f"⏱ {sw['elapsed_str']}")
        if shelf_cnt > 0:
            parts.append(f"🗂 {shelf_cnt}")
        bp = self.telemetry.get("battery_pct")
        if bp is not None and not self.telemetry.get("battery_plugged"):
            try:
                bf = float(bp)
                if math.isfinite(bf) and int(round(bf)) <= 20:
                    parts.append(f"🪫 {max(0, int(round(bf)))}%")
            except (TypeError, ValueError):
                pass
        return " · ".join(parts[:2])

    def compute_display(self, now: float | None = None) -> dict:
        """Рассчитать текущий компактный/расширенный вид по приоритетам."""
        cur = time.monotonic() if now is None else float(now)
        pack = _island_pack(self.lang)
        ptxt = pack["txt"]
        pomo = self.pomodoro_snapshot(now=cur)
        timers = self.timers_snapshot(now=cur)
        sw = self.stopwatch_snapshot(now=cur)
        media_playing = bool(self.media.get("playing"))
        media_title = str(self.media.get("title") or "").strip()
        media_artist = str(self.media.get("artist") or "").strip()
        media_album = str(self.media.get("album") or "").strip()
        media_app = str(self.media.get("source_app") or "").strip()
        media_track = f"{media_artist} — {media_title}" if (media_artist and media_title) else (media_title or ptxt["music_def"])
        try:
            pos_s = float(self.media.get("position_sec") or 0.0)
            dur_s = float(self.media.get("duration_sec") or 0.0)
            if not math.isfinite(pos_s) or pos_s < 0.0:
                pos_s = 0.0
            if not math.isfinite(dur_s) or dur_s < 0.0:
                dur_s = 0.0
        except Exception:
            pos_s, dur_s = 0.0, 0.0
        media_progress = max(0.0, min(1.0, pos_s / dur_s)) if dur_s > 0.0 else 0.0
        media_time_str = f"{fmt_duration(pos_s)} / {fmt_duration(dur_s)}" if dur_s > 0.0 else ""
        shelf_cnt = len(self.shelf_items)
        right_wing = self._build_right_wing(pomo, timers, sw, shelf_cnt)
        meeting_url = ""
        if isinstance(self.upcoming_reminder, dict):
            meeting_url = detect_meeting_url(str(self.upcoming_reminder.get("text") or ""))

        privacy_mic = bool(self.privacy_mic_active or self.core_state == "listening" or bool(self.voice_partial))
        privacy_cam = bool(self.privacy_cam_active)

        urgent = (
            self.core_state == "waiting_confirm"
            or bool(pomo.get("finished"))
            or bool(self.alert_text and cur < float(self.alert_expires_ts or 0.0))
        )
        visible = not (self.auto_hide_fullscreen and self.fullscreen_suppressed and not urgent)

        pet_state = self.core_state
        if pet_state == "idle":
            if self.speaking:
                pet_state = "speaking"
            elif (cur - float(self.last_activity_ts or cur)) >= 90.0:
                pet_state = "sleeping"

        common_tail = {
            "active_tab": self.active_tab,
            "pinned": bool(self.pinned),
            "minimal_mode": bool(self.minimal_mode),
            "keep_awake": bool(self.keep_awake),
            "keep_awake_until_str": self.keep_awake_until_str,
            "privacy_mic": privacy_mic,
            "privacy_cam": privacy_cam,
            "right_wing": right_wing,
            "meeting_url": meeting_url,
            "timers_count": len(timers),
            "timers": timers,
            "stopwatch": sw,
            "telemetry": dict(self.telemetry),
            "audio_sessions": list(self.audio_sessions),
            "clipboard_count": len(self.clipboard_items),
            "media_progress": round(media_progress, 3),
            "media_time_str": media_time_str,
            "pet_enabled": bool(self.pet_enabled),
            "pet_state": pet_state,
            "confirm_pending": dict(self.confirm_pending) if isinstance(self.confirm_pending, dict) else None,
            "media_album": media_album,
            "media_app": media_app,
        }

        # 1. Подтверждение действия или срочное уведомление
        if self.core_state == "waiting_confirm":
            return {
                "mode": "alert",
                "badge": "⚠",
                "title": ptxt["wait_conf_t"],
                "subtitle": self.detail or ptxt["wait_conf_s"],
                "accent": "#F59E0B",
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"] if pomo["active"] else 0.0,
                "shelf_count": shelf_cnt,
                "visible": True,
                **common_tail,
            }

        if self.alert_text and cur < float(self.alert_expires_ts or 0.0):
            return {
                "mode": "alert",
                "badge": "🔔",
                "title": self.alert_title or ptxt["notif_t"],
                "subtitle": self.alert_text[:90],
                "accent": "#F59E0B",
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"] if pomo["active"] else 0.0,
                "shelf_count": shelf_cnt,
                "visible": True,
                **common_tail,
            }

        # 2. Короткий системный HUD-импульс (громкость, яркость, CapsLock, цвет пипетки, буфер)
        if self.hud_title and cur < float(self.hud_expires_ts or 0.0):
            return {
                "mode": "hud",
                "badge": self.hud_badge or "✦",
                "title": self.hud_title[:42],
                "subtitle": (self.hud_text or ptxt["sys_act"])[:80],
                "accent": self.hud_accent or "#38BDF8",
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"] if pomo["active"] else 0.0,
                "shelf_count": shelf_cnt,
                "visible": visible,
                **common_tail,
            }

        # 3. Голос / работа агента
        if self.core_state == "listening" or self.voice_partial:
            sub = self.voice_partial or self.detail or ptxt["listen_s"]
            return {
                "mode": "voice",
                "badge": "🎤",
                "title": ptxt["listen_t"],
                "subtitle": sub[:80],
                "accent": "#10B981",
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"] if pomo["active"] else 0.0,
                "shelf_count": shelf_cnt,
                "audio_bars": True,
                "audio_level": max(0.35, float(self.audio_level)),
                "shimmer": False,
                "visible": visible,
                **common_tail,
            }

        eff_work_state = self.core_state if self.core_state in ("thinking", "acting", "speaking") else ("speaking" if self.speaking else "")
        if eff_work_state in ("thinking", "acting", "speaking"):
            labels = {
                "thinking": ("🧠", ptxt["think_t"], "#818CF8"),
                "acting": ("⚙", ptxt["act_pref"].format(tool=self.tool_name) if self.tool_name else ptxt["act_t"], "#38BDF8"),
                "speaking": ("🔊", ptxt["speak_t"], "#2DD4BF"),
            }
            badge, title, accent = labels[eff_work_state]
            return {
                "mode": "working",
                "badge": badge,
                "title": title,
                "subtitle": (self.detail or (ptxt["speak_s"] if eff_work_state == "speaking" else ptxt["work_s"]))[:85],
                "accent": accent,
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"] if pomo["active"] else 0.0,
                "shelf_count": shelf_cnt,
                "audio_bars": eff_work_state == "speaking",
                "audio_level": max(0.45, float(self.audio_level)) if eff_work_state == "speaking" else 0.0,
                "shimmer": eff_work_state in ("thinking", "acting"),
                "visible": visible,
                **common_tail,
            }

        # 3.5. Проактивный импульс заботы / подсказка Ноя
        pro_active = bool(self.proactive_event) and cur < float(self.proactive_expires_ts or 0.0)
        if pro_active:
            pe = self.proactive_event
            emo = str(pe.get("emotion") or "happy")
            pro_accent = "#F59E0B" if emo == "alert" else ("#A78BFA" if emo == "curious" else "#38BDF8")
            sact = pe.get("suggested_action") if isinstance(pe.get("suggested_action"), dict) else None
            raw_sub = str(pe.get("text") or "").strip()
            sub_out = (raw_sub[:91] + "…") if len(raw_sub) > 92 else raw_sub
            return {
                "mode": "proactive",
                "badge": "✦",
                "title": str(pe.get("title") or ptxt["pro_def"])[:44],
                "subtitle": sub_out,
                "accent": pro_accent,
                "show_media_controls": False,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"] if pomo["active"] else 0.0,
                "shelf_count": shelf_cnt,
                "audio_bars": False,
                "audio_level": 0.0,
                "shimmer": True,
                "proactive_beacon": True,
                "proactive_kind": str(pe.get("kind") or ""),
                "proactive_action": sact,
                "visible": visible,
                **common_tail,
            }

        # 4. Активный Pomodoro Фокус-таймер
        if pomo["active"]:
            mmss = _fmt_mmss(pomo["remaining_sec"])
            paused_tag = ptxt["paused_tag"] if pomo["paused"] else ""
            return {
                "mode": "pomodoro",
                "badge": "🍅",
                "title": f"{mmss} · {pomo['label']}{paused_tag}",
                "subtitle": ptxt["pomo_sub"].format(pct=int(pomo["progress"] * 100)) + (f" · ♪ {media_track[:28]}" if media_playing else ""),
                "accent": "#F43F5E" if not pomo["paused"] else "#F59E0B",
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": pomo["progress"],
                "shelf_count": shelf_cnt,
                "audio_bars": media_playing,
                "audio_level": 0.42 if media_playing else 0.0,
                "shimmer": False,
                "visible": visible,
                **common_tail,
            }

        # 4.5. Именованный мульти-таймер (когда Pomodoro не запущен)
        if timers:
            top_t = timers[0]
            paused_tag = ptxt["paused_tag"] if top_t.get("paused") else ""
            return {
                "mode": "timer",
                "badge": "⏱",
                "title": f"{top_t['remaining_str']} · {top_t['label']}{paused_tag}",
                "subtitle": ptxt["tmr_sub"].format(cnt=len(timers), pct=int(top_t["progress"] * 100)),
                "accent": "#F59E0B" if top_t.get("paused") else "#38BDF8",
                "show_media_controls": media_playing,
                "reminder_id": None,
                "pomodoro_progress": float(top_t["progress"]),
                "shelf_count": shelf_cnt,
                "audio_bars": media_playing,
                "audio_level": 0.40 if media_playing else 0.0,
                "shimmer": False,
                "visible": visible,
                **common_tail,
            }

        # 5. Активный медиа-трек
        if media_playing:
            return {
                "mode": "media",
                "badge": "♪",
                "title": media_track[:46],
                "subtitle": (media_app or ptxt["media_sub"])[:60],
                "accent": "#2DD4BF",
                "show_media_controls": True,
                "reminder_id": None,
                "pomodoro_progress": 0.0,
                "shelf_count": shelf_cnt,
                "audio_bars": True,
                "audio_level": max(0.45, float(self.audio_level)),
                "shimmer": False,
                "visible": visible,
                **common_tail,
            }

        # 6. Полка файлов (Shelf) для PairDrop / быстрой отправки
        if shelf_cnt > 0:
            first_name = str(self.shelf_items[-1].get("name") or "")
            return {
                "mode": "shelf",
                "badge": "🗂",
                "title": ptxt["shelf_t"].format(cnt=shelf_cnt),
                "subtitle": ptxt["shelf_s"].format(name=first_name[:42]),
                "accent": "#60A5FA",
                "show_media_controls": False,
                "reminder_id": None,
                "pomodoro_progress": 0.0,
                "shelf_count": shelf_cnt,
                "audio_bars": False,
                "audio_level": 0.0,
                "shimmer": False,
                "visible": visible,
                **common_tail,
            }

        # 7. Ближайшее напоминание (с авто-определением ссылки на созвон)
        if isinstance(self.upcoming_reminder, dict) and self.upcoming_reminder.get("text"):
            try:
                due_ts = float(self.upcoming_reminder.get("due_ts") or 0.0)
                if not math.isfinite(due_ts) or due_ts < 0:
                    due_ts = 0.0
            except (TypeError, ValueError):
                due_ts = 0.0
            try:
                when = time.strftime("%H:%M", time.localtime(due_ts)) if due_ts > 0 else ptxt["rem_soon"]
            except (OSError, ValueError, OverflowError):
                when = ptxt["rem_soon"]
            rtext = str(self.upcoming_reminder.get("text") or "").strip()
            rid = self.upcoming_reminder.get("id")
            return {
                "mode": "reminder",
                "badge": "📹" if meeting_url else "⏰",
                "title": f"{when} · {rtext[:36]}",
                "subtitle": ptxt["rem_s"].format(text=rtext[:80]),
                "accent": "#38BDF8",
                "show_media_controls": False,
                "reminder_id": int(rid) if rid is not None else None,
                "pomodoro_progress": 0.0,
                "shelf_count": shelf_cnt,
                "audio_bars": False,
                "audio_level": 0.0,
                "shimmer": False,
                "visible": visible,
                **common_tail,
            }

        # 8. Спокойный режим
        brand = "Ной" if self.lang in ("ru", "uk", "kk") else "Noah"
        hint = str(self.system_hint or "").strip()
        if self.minimal_mode:
            idle_title = brand + (f" · {hint.split('·')[0].strip()}" if hint else "")
        else:
            idle_title = f"{brand} · {hint}" if hint else ptxt["ready_title"]
        return {
            "mode": "idle",
            "badge": "✦",
            "title": idle_title[:42],
            "subtitle": ptxt["ready_sub_on"] if self.wake_enabled else ptxt["ready_sub_off"],
            "accent": "#06B6D4",
            "show_media_controls": False,
            "reminder_id": None,
            "pomodoro_progress": 0.0,
            "shelf_count": 0,
            "audio_bars": False,
            "audio_level": 0.0,
            "shimmer": False,
            "visible": visible,
            **common_tail,
        }


def create_island_widget(parent=None):
    """Создать PySide6-виджет плавающего Островка (ленивый импорт Qt)."""
    import math
    import PySide6.QtCore as _qtcore
    from PySide6.QtCore import QMimeData, QPoint, QRectF, Qt, QTimer, QUrl, Signal
    _QEvent = getattr(_qtcore, "QEvent", None)
    _QSize = getattr(_qtcore, "QSize", None)
    from noah.ui import icons as _icons_mod
    import PySide6.QtGui as _qtgui
    _QFontMetrics = getattr(_qtgui, "QFontMetrics", None)
    _QPixmap = getattr(_qtgui, "QPixmap", None)
    from PySide6.QtGui import (
        QColor,
        QCursor,
        QDesktopServices,
        QDrag,
        QFont,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QRadialGradient,
    )
    import PySide6.QtWidgets as _qtwidgets
    _QLayout = getattr(_qtwidgets, "QLayout", None)
    _QSizePolicy = getattr(_qtwidgets, "QSizePolicy", None)
    from PySide6.QtWidgets import (
        QApplication,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMenu,
        QPushButton,
        QSpinBox,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )

    class _SparklineWidget(QWidget):
        """Лёгкий clean-room график телеметрии CPU / RAM / GPU для вкладки ПК."""

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._cpu: list[float] = []
            self._ram: list[float] = []
            self._gpu: list[float] = []
            self._empty_text: str = "Сбор телеметрии CPU / RAM / GPU…"
            self.setFixedHeight(44)
            self.setStyleSheet("background: transparent;")

        def set_empty_text(self, text: str) -> None:
            self._empty_text = str(text or "")
            self.update()

        def set_series(self, cpu: list[float], ram: list[float], gpu: list[float]) -> None:
            def _clean(arr):
                out = []
                for x in (arr or [])[-24:]:
                    try:
                        fx = float(x)
                        if math.isfinite(fx):
                            out.append(max(0.0, min(100.0, fx)))
                    except (TypeError, ValueError):
                        continue
                return out

            self._cpu = _clean(cpu)
            self._ram = _clean(ram)
            self._gpu = _clean(gpu)
            self.update()

        def paintEvent(self, event) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)

            bg = QColor(12, 19, 34, 185)
            p.setPen(QPen(QColor(56, 189, 248, 45), 1.0))
            p.setBrush(bg)
            p.drawRoundedRect(rect, 8.0, 8.0)

            # Горизонтальные направляющие (50% и 80%)
            p.setPen(QPen(QColor(148, 163, 184, 30), 1.0, Qt.DotLine))
            for frac in (0.5, 0.2):
                y_line = rect.top() + rect.height() * frac
                p.drawLine(int(rect.left() + 4), int(y_line), int(rect.right() - 4), int(y_line))

            series = (
                (self._ram, QColor("#A78BFA"), 28),
                (self._gpu, QColor("#10B981"), 32),
                (self._cpu, QColor("#38BDF8"), 52),
            )
            inner = rect.adjusted(4.0, 4.0, -4.0, -4.0)
            for vals, col, fill_alpha in series:
                if len(vals) < 2:
                    continue
                step = inner.width() / max(1, len(vals) - 1)
                line_path = QPainterPath()
                area_path = QPainterPath()
                for idx, val in enumerate(vals):
                    clamped = max(0.0, min(100.0, val)) / 100.0
                    px = inner.left() + idx * step
                    py = inner.bottom() - clamped * inner.height()
                    if idx == 0:
                        line_path.moveTo(px, py)
                        area_path.moveTo(px, inner.bottom())
                        area_path.lineTo(px, py)
                    else:
                        line_path.lineTo(px, py)
                        area_path.lineTo(px, py)
                area_path.lineTo(inner.left() + (len(vals) - 1) * step, inner.bottom())
                area_path.closeSubpath()

                fc = QColor(col)
                fc.setAlpha(fill_alpha)
                p.setPen(Qt.NoPen)
                p.setBrush(fc)
                p.drawPath(area_path)

                p.setPen(QPen(col, 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawPath(line_path)

            if not self._cpu and not self._ram:
                p.setPen(QColor("#64748B"))
                f = p.font()
                f.setPointSize(8)
                p.setFont(f)
                p.drawText(rect, Qt.AlignCenter, self._empty_text)

    class _ShelfFileList(QListWidget):
        """Список файлов Полки с поддержкой перетаскивания наружу (drag-out)."""

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self.setDragEnabled(True)
            self.setSelectionMode(QListWidget.SingleSelection)

        def startDrag(self, supported_actions) -> None:  # noqa: N802
            item = self.currentItem()
            if item is None:
                return
            fpath = str(item.data(Qt.UserRole) or "").strip()
            if not fpath or not os.path.exists(fpath):
                return
            drag = QDrag(self)
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(fpath)])
            drag.setMimeData(mime)
            drag.exec(Qt.CopyAction)

    class _NoahIslandWidget(QWidget):
        open_panel_requested = Signal()
        chat_focus_requested = Signal()
        mic_toggle_requested = Signal()
        media_command_requested = Signal(str)
        reminder_done_requested = Signal(int)
        hide_requested = Signal()
        files_dropped = Signal(list)
        volume_step_requested = Signal(int)
        brightness_step_requested = Signal(int)
        pomodoro_toggle_requested = Signal()
        shelf_clear_requested = Signal()
        proactive_action_requested = Signal(dict)
        proactive_dismissed = Signal(str)

        # Новые сигналы Noah Island Studio
        keep_awake_toggled = Signal(bool, int)
        clipboard_copy_requested = Signal(str)
        clipboard_refresh_requested = Signal()
        shelf_refresh_requested = Signal()
        timers_refresh_requested = Signal()
        app_mixer_refresh_requested = Signal()
        app_volume_requested = Signal(str, int, object)
        color_pick_requested = Signal()
        screen_translate_requested = Signal()
        dictation_toggle_requested = Signal()
        park_current_requested = Signal()
        open_pairdrop_requested = Signal()
        shelf_remove_requested = Signal(str)
        lock_screen_requested = Signal()
        open_palette_requested = Signal()
        confirm_decision_requested = Signal(str, bool)
        timer_action_requested = Signal(str, dict)
        settings_changed = Signal(dict)

        _COMPACT_W = 318
        _COMPACT_H = 38
        _MINIMAL_W = 228
        _MINIMAL_H = 34
        _EXPANDED_W = 608
        _EXPANDED_H = 264
        _LEGEND_H = 310

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self.model = IslandModel()
            self._expanded = False
            self._legend_open = False
            self._anim_t = 0.0
            self._hover_rearm_ts = 0.0
            self._hud_poll_seq = 0
            self._accent = "#06B6D4"
            self._cur_accent = QColor("#06B6D4")
            self._pomo_progress = 0.0
            self._audio_bars_on = False
            self._audio_level = 0.0
            self._shimmer_on = False
            self._proactive_beacon = False
            self._proactive_kind = ""
            self._proactive_action: dict | None = None
            self._privacy_mic = False
            self._privacy_cam = False
            self._meeting_url = ""
            self._pet_enabled = True
            self._use_pet_glyph = True
            self._pet_state = "idle"
            self._pet_frame = 0
            self._confirm_id = ""
            self._confirm_unlock_ts = 0.0
            self._wave_phase = 0.0
            self._dragging = False
            self._moved = False
            self._drag_offset = QPoint(0, 0)
            self._press_pos = QPoint(0, 0)
            self._user_offset_x = 0
            self._current_rem_id: int | None = None
            self._user_hidden = False
            self._suppressed_hidden = False
            self._last_caps: bool | None = None
            self._last_batt_bucket: int | None = None
            self._last_shelf_sig: tuple = ()
            self._last_clip_sig: tuple = ()
            self._last_mixer_sig: tuple = ()
            self._last_timers_sig: tuple = ()
            self._hover_keys: dict[int, str] = {}
            self._legend_chips: list[tuple[QLabel, QLabel, str]] = []
            self._preset_btns: list[tuple[QPushButton, int, str, str]] = []

            self.setWindowTitle("NoahIsland")
            self.setWindowFlags(
                Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint
                | Qt.Tool
                | Qt.WindowDoesNotAcceptFocus
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)
            self.setMouseTracking(True)
            self.setAcceptDrops(True)
            self.setFixedSize(self._COMPACT_W, self._COMPACT_H)

            root = QVBoxLayout(self)
            if _QLayout is not None and hasattr(root, "setSizeConstraint") and hasattr(_QLayout, "SetNoConstraint"):
                root.setSizeConstraint(_QLayout.SetNoConstraint)
            root.setContentsMargins(14, 6, 14, 8)
            root.setSpacing(5)

            # ── Компактная верхняя строка (всегда видна) ─────────────────
            top_row = QHBoxLayout()
            top_row.setContentsMargins(0, 0, 0, 0)
            top_row.setSpacing(6)

            self._badge_lbl = QLabel("✦")
            self._badge_lbl.setFixedSize(20, 20)
            self._badge_lbl.setAlignment(Qt.AlignCenter)
            f_badge = QFont()
            f_badge.setPointSize(10)
            f_badge.setBold(True)
            self._badge_lbl.setFont(f_badge)

            self._title_lbl = QLabel("Ной · Готов")
            f_title = QFont()
            f_title.setPointSize(9)
            f_title.setBold(True)
            self._title_lbl.setFont(f_title)
            self._title_lbl.setStyleSheet("color: #F4F6FF; background: transparent;")

            self._wing_lbl = QLabel("")
            self._wing_lbl.setStyleSheet(
                "color: #93C5FD; font-size: 10px; font-weight: 600; "
                "background: rgba(56,189,248,0.14); border-radius: 7px; padding: 1px 6px;"
            )
            if _QSizePolicy is not None and hasattr(self._wing_lbl, "setSizePolicy") and hasattr(_QSizePolicy, "Maximum"):
                self._wing_lbl.setSizePolicy(_QSizePolicy.Maximum, _QSizePolicy.Fixed)
            self._wing_lbl.hide()

            self._eq_spacer = QWidget(self)
            self._eq_spacer.setFixedSize(24, 18)
            self._eq_spacer.setStyleSheet("background: transparent;")
            self._eq_spacer.hide()

            self._btn_pin = QPushButton("")
            self._btn_pin.setFixedSize(22, 22)
            self._btn_pin.setCursor(Qt.PointingHandCursor)
            self._btn_pin.clicked.connect(self._toggle_pin)

            self._btn_mic = QPushButton("")
            self._btn_mic.setFixedSize(24, 22)
            self._btn_mic.setCursor(Qt.PointingHandCursor)
            self._btn_mic.clicked.connect(self.mic_toggle_requested.emit)

            self._btn_open = QPushButton("")
            self._btn_open.setFixedSize(24, 22)
            self._btn_open.setCursor(Qt.PointingHandCursor)
            self._btn_open.clicked.connect(self.open_panel_requested.emit)

            self._btn_style_small(self._btn_pin)
            self._btn_style_small(self._btn_mic)
            self._btn_style_small(self._btn_open)
            self._set_btn_svg(self._btn_pin, "pin", "#94A3B8", 13, fallback="Pin")
            self._set_btn_svg(self._btn_mic, "mic", "#34D399", 13, fallback="Mic")
            self._set_btn_svg(self._btn_open, "command", "#E2E8F0", 13, fallback="Cmd")
            self._bind_hint(self._btn_pin, "pin")
            self._bind_hint(self._btn_mic, "mic")
            self._bind_hint(self._btn_open, "open")
            self._btn_pin.hide()

            top_row.addWidget(self._badge_lbl)
            top_row.addWidget(self._title_lbl, 1)
            top_row.addWidget(self._wing_lbl)
            top_row.addWidget(self._eq_spacer)
            top_row.addWidget(self._btn_pin)
            top_row.addWidget(self._btn_mic)
            top_row.addWidget(self._btn_open)
            root.addLayout(top_row)

            # ── Расширяемый много-вкладочный хаб (self._extra_row) ──────
            self._extra_row = QWidget(self)
            extra_v = QVBoxLayout(self._extra_row)
            extra_v.setContentsMargins(0, 2, 0, 0)
            extra_v.setSpacing(5)

            # Полоса вкладок и быстрых утилит
            nav_row = QHBoxLayout()
            nav_row.setContentsMargins(0, 0, 0, 0)
            nav_row.setSpacing(4)

            self._tab_buttons: dict[str, QPushButton] = {}
            for tid, icon_ch, label_txt in ISLAND_TABS:
                tb = QPushButton(label_txt)
                tb.setFixedHeight(22)
                tb.setCursor(Qt.PointingHandCursor)
                self._set_btn_svg(tb, _TAB_ICON_NAMES.get(tid, "sparkle"), "#CBD5E1", 12, label=label_txt, fallback=icon_ch)
                tb.clicked.connect(lambda _c=False, t=tid: self.set_active_tab(t))
                self._tab_buttons[tid] = tb
                self._bind_hint(tb, f"tab_{tid}")
                nav_row.addWidget(tb)

            nav_row.addStretch(1)

            self._btn_chat = QPushButton("")
            self._btn_pomo = QPushButton("")
            self._btn_awake = QPushButton("")
            self._btn_color = QPushButton("")
            self._btn_dictate = QPushButton("")
            self._btn_translate = QPushButton("")
            self._btn_help = QPushButton("")
            self._btn_hide = QPushButton("")
            for b, iname, fb, hkey in (
                (self._btn_chat, "chat", "Chat", "chat"),
                (self._btn_pomo, "pomodoro", "25m", "pomo"),
                (self._btn_awake, "coffee", "Awake", "awake"),
                (self._btn_color, "pipette", "HEX", "color"),
                (self._btn_dictate, "dictate", "Rec", "dictate"),
                (self._btn_translate, "translate", "OCR", "translate"),
                (self._btn_help, "help", "?", "help"),
                (self._btn_hide, "close", "X", "hide"),
            ):
                b.setFixedSize(24, 22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)
                self._set_btn_svg(b, iname, "#E2E8F0", 13, fallback=fb)
                self._bind_hint(b, hkey)

            self._btn_chat.clicked.connect(self.chat_focus_requested.emit)
            self._btn_pomo.clicked.connect(self.pomodoro_toggle_requested.emit)
            self._btn_awake.clicked.connect(self._on_keep_awake_clicked)
            self._btn_color.clicked.connect(self.color_pick_requested.emit)
            self._btn_dictate.clicked.connect(self.dictation_toggle_requested.emit)
            self._btn_translate.clicked.connect(self.screen_translate_requested.emit)
            self._btn_help.clicked.connect(self._toggle_legend)
            self._btn_hide.clicked.connect(self._on_hide_clicked)

            for b in (
                self._btn_chat,
                self._btn_pomo,
                self._btn_awake,
                self._btn_color,
                self._btn_dictate,
                self._btn_translate,
                self._btn_help,
                self._btn_hide,
            ):
                nav_row.addWidget(b)
            extra_v.addLayout(nav_row)

            # Контейнер 5 вкладок
            self._tabs_stack = QStackedWidget(self._extra_row)
            self._tabs_stack.setStyleSheet("background: transparent;")

            # ── Вкладка 0: Обзор / Плеер / Напоминания / Проактив ─────────
            pg_home = QWidget()
            hv = QVBoxLayout(pg_home)
            hv.setContentsMargins(2, 2, 2, 0)
            hv.setSpacing(6)

            top_home = QHBoxLayout()
            top_home.setSpacing(6)
            self._sub_lbl = QLabel("")
            self._sub_lbl.setWordWrap(True)
            self._sub_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; background: transparent;")

            self._btn_proactive = QPushButton("Выполнить")
            self._btn_proactive.setFixedHeight(22)
            self._btn_proactive.setCursor(Qt.PointingHandCursor)
            self._btn_proactive.setStyleSheet(
                "QPushButton { background: rgba(56,189,248,0.24); color: #E0F2FE; "
                "border: 1px solid rgba(56,189,248,0.55); border-radius: 10px; "
                "font-size: 10px; font-weight: 700; padding: 0 8px; }"
                "QPushButton:hover { background: rgba(6,182,212,0.48); color: #ffffff; }"
            )
            self._set_btn_svg(self._btn_proactive, "sparkle", "#E0F2FE", 12, label="Выполнить", fallback="Выполнить")
            self._bind_hint(self._btn_proactive, "proactive")
            self._btn_proactive.clicked.connect(self._on_proactive_clicked)
            self._btn_proactive.hide()

            self._btn_meeting = QPushButton("Войти")
            self._btn_meeting.setFixedHeight(22)
            self._btn_meeting.setCursor(Qt.PointingHandCursor)
            self._btn_meeting.setStyleSheet(
                "QPushButton { background: rgba(16,185,129,0.28); color: #ECFDF5; "
                "border: 1px solid rgba(16,185,129,0.6); border-radius: 10px; "
                "font-size: 10px; font-weight: 700; padding: 0 8px; }"
                "QPushButton:hover { background: rgba(16,185,129,0.52); color: #ffffff; }"
            )
            self._set_btn_svg(self._btn_meeting, "video", "#ECFDF5", 12, label="Войти", fallback="Войти")
            self._bind_hint(self._btn_meeting, "meeting")
            self._btn_meeting.clicked.connect(self._on_meeting_join_clicked)
            self._btn_meeting.hide()

            self._btn_done = QPushButton("")
            self._btn_done.setFixedSize(24, 22)
            self._btn_done.setCursor(Qt.PointingHandCursor)
            self._btn_style_small(self._btn_done)
            self._set_btn_svg(self._btn_done, "check", "#34D399", 13, fallback="OK")
            self._bind_hint(self._btn_done, "done")
            self._btn_done.clicked.connect(self._on_done_clicked)

            top_home.addWidget(self._sub_lbl, 1)
            top_home.addWidget(self._btn_proactive)
            top_home.addWidget(self._btn_meeting)
            top_home.addWidget(self._btn_done)
            hv.addLayout(top_home)

            # Быстрое подтверждение опасного действия прямо в Островке (с 400ms защитой)
            self._confirm_bar = QFrame()
            self._confirm_bar.setStyleSheet(
                "QFrame { background: rgba(245,158,11,0.16); border: 1px solid rgba(245,158,11,0.55); border-radius: 9px; }"
            )
            cb_l = QHBoxLayout(self._confirm_bar)
            cb_l.setContentsMargins(8, 4, 8, 4)
            cb_l.setSpacing(6)
            self._confirm_lbl = QLabel("Подтвердить действие?")
            self._confirm_lbl.setStyleSheet("color: #FEF3C7; font-size: 11px; font-weight: 700; border: none; background: transparent;")
            self._btn_confirm_yes = QPushButton("Разрешить")
            self._btn_confirm_no = QPushButton("Отклонить")
            self._btn_confirm_yes.setFixedHeight(22)
            self._btn_confirm_no.setFixedHeight(22)
            self._btn_confirm_yes.setCursor(Qt.PointingHandCursor)
            self._btn_confirm_no.setCursor(Qt.PointingHandCursor)
            self._btn_confirm_yes.setStyleSheet(
                "QPushButton { background: rgba(16,185,129,0.34); color: #ECFDF5; border: 1px solid rgba(16,185,129,0.7); border-radius: 8px; font-size: 10px; font-weight: 700; padding: 0 8px; }"
                "QPushButton:hover { background: rgba(16,185,129,0.58); color: #fff; }"
            )
            self._btn_confirm_no.setStyleSheet(
                "QPushButton { background: rgba(239,68,68,0.28); color: #FEE2E2; border: 1px solid rgba(239,68,68,0.6); border-radius: 8px; font-size: 10px; font-weight: 700; padding: 0 8px; }"
                "QPushButton:hover { background: rgba(239,68,68,0.52); color: #fff; }"
            )
            self._set_btn_svg(self._btn_confirm_yes, "check", "#ECFDF5", 11, label="Разрешить", fallback="OK")
            self._set_btn_svg(self._btn_confirm_no, "close", "#FEE2E2", 11, label="Отклонить", fallback="No")
            self._btn_confirm_yes.clicked.connect(lambda: self._emit_confirm_decision(True))
            self._btn_confirm_no.clicked.connect(lambda: self._emit_confirm_decision(False))
            cb_l.addWidget(self._confirm_lbl, 1)
            cb_l.addWidget(self._btn_confirm_yes)
            cb_l.addWidget(self._btn_confirm_no)
            self._confirm_bar.hide()
            hv.addWidget(self._confirm_bar)

            # Медиа-карточка и быстрые команды
            media_card = QFrame()
            media_card.setStyleSheet(
                "QFrame { background: rgba(15,24,42,0.82); border: 1px solid rgba(56,189,248,0.18); border-radius: 10px; }"
            )
            mc_l = QHBoxLayout(media_card)
            mc_l.setContentsMargins(8, 5, 8, 5)
            mc_l.setSpacing(6)

            self._media_info_lbl = QLabel("Медиаплеер готов · крутите колесо для громкости")
            self._media_info_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
            self._btn_prev = QPushButton("")
            self._btn_play = QPushButton("")
            self._btn_next = QPushButton("")
            self._btn_stop = QPushButton("")
            for b, iname, fb, hkey in (
                (self._btn_prev, "skip-back", "<", "prev"),
                (self._btn_play, "play-pause", ">", "play"),
                (self._btn_next, "skip-next", ">|", "next"),
                (self._btn_stop, "stop", "[]", "stop"),
            ):
                b.setFixedSize(24, 22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)
                self._set_btn_svg(b, iname, "#E2E8F0", 12, fallback=fb)
                self._bind_hint(b, hkey)
            self._btn_prev.clicked.connect(lambda: self.media_command_requested.emit("prev"))
            self._btn_play.clicked.connect(lambda: self.media_command_requested.emit("play_pause"))
            self._btn_next.clicked.connect(lambda: self.media_command_requested.emit("next"))
            self._btn_stop.clicked.connect(lambda: self.media_command_requested.emit("stop"))

            mc_l.addWidget(self._media_info_lbl, 1)
            mc_l.addWidget(self._btn_prev)
            mc_l.addWidget(self._btn_play)
            mc_l.addWidget(self._btn_next)
            mc_l.addWidget(self._btn_stop)
            hv.addWidget(media_card)

            quick_row = QHBoxLayout()
            quick_row.setSpacing(5)
            self._btn_park_now = QPushButton("Запарковать")
            self._btn_palette = QPushButton("Палитра")
            self._btn_pairdrop_quick = QPushButton("PairDrop")
            self._btn_vol_dn = QPushButton("-")
            self._btn_vol_up = QPushButton("+")
            for b, iname, lbl, fb, hkey in (
                (self._btn_park_now, "park", "Запарковать", "Park", "park"),
                (self._btn_palette, "command", "Палитра", "Cmd", "palette"),
                (self._btn_pairdrop_quick, "phone", "PairDrop", "PairDrop", "pairdrop"),
                (self._btn_vol_dn, "volume-down", "-", "-", "vol_dn"),
                (self._btn_vol_up, "volume-up", "+", "+", "vol_up"),
            ):
                b.setFixedHeight(22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)
                self._set_btn_svg(b, iname, "#E2E8F0", 12, label=lbl, fallback=fb)
                self._bind_hint(b, hkey)
            self._btn_park_now.clicked.connect(self.park_current_requested.emit)
            self._btn_palette.clicked.connect(self.open_palette_requested.emit)
            self._btn_pairdrop_quick.clicked.connect(self.open_pairdrop_requested.emit)
            self._btn_vol_dn.clicked.connect(lambda: self.volume_step_requested.emit(-5))
            self._btn_vol_up.clicked.connect(lambda: self.volume_step_requested.emit(5))
            quick_row.addWidget(self._btn_park_now)
            quick_row.addWidget(self._btn_palette)
            quick_row.addWidget(self._btn_pairdrop_quick)
            quick_row.addStretch(1)
            quick_row.addWidget(self._btn_vol_dn)
            quick_row.addWidget(self._btn_vol_up)
            hv.addLayout(quick_row)
            hv.addStretch(1)
            self._tabs_stack.addWidget(pg_home)

            # ── Вкладка 1: Полка файлов (Drag-in & Drag-out + PairDrop) ──
            pg_shelf = QWidget()
            sv = QVBoxLayout(pg_shelf)
            sv.setContentsMargins(2, 2, 2, 0)
            sv.setSpacing(5)

            sh_bar = QHBoxLayout()
            sh_bar.setSpacing(5)
            self._shelf_hint = QLabel("Перетащите файл сюда или потяните строку из списка наружу:")
            self._shelf_hint.setStyleSheet("color: #94A3B8; font-size: 10px; background: transparent;")
            self._btn_sh_add = QPushButton("Файл")
            self._btn_sh_pair = QPushButton("Пульт")
            self._btn_shelf_clear = QPushButton("")
            for b, iname, lbl, fb, hkey in (
                (self._btn_sh_add, "plus", "Файл", "+ File", "sh_add"),
                (self._btn_sh_pair, "phone", "Пульт", "PairDrop", "sh_pair"),
                (self._btn_shelf_clear, "broom", "", "Clr", "sh_clear"),
            ):
                b.setFixedHeight(22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)
                self._set_btn_svg(b, iname, "#E2E8F0", 12, label=lbl, fallback=fb)
                self._bind_hint(b, hkey)
            self._btn_shelf_clear.setFixedWidth(26)
            self._btn_sh_add.clicked.connect(self._pick_shelf_files)
            self._btn_sh_pair.clicked.connect(self.open_pairdrop_requested.emit)
            self._btn_shelf_clear.clicked.connect(self.shelf_clear_requested.emit)
            sh_bar.addWidget(self._shelf_hint, 1)
            sh_bar.addWidget(self._btn_sh_add)
            sh_bar.addWidget(self._btn_sh_pair)
            sh_bar.addWidget(self._btn_shelf_clear)
            sv.addLayout(sh_bar)

            self._shelf_list = _ShelfFileList()
            self._shelf_list.setStyleSheet(
                "QListWidget { background: rgba(12,19,34,0.85); color: #E2E8F0; "
                "border: 1px solid rgba(56,189,248,0.18); border-radius: 8px; font-size: 11px; padding: 2px; }"
                "QListWidget::item { padding: 3px 6px; border-radius: 5px; }"
                "QListWidget::item:selected { background: rgba(56,189,248,0.28); }"
            )
            if hasattr(self._shelf_list, "setHorizontalScrollBarPolicy") and hasattr(Qt, "ScrollBarAlwaysOff"):
                self._shelf_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            if hasattr(self._shelf_list, "setTextElideMode") and hasattr(Qt, "ElideRight"):
                self._shelf_list.setTextElideMode(Qt.ElideRight)
            self._shelf_list.itemDoubleClicked.connect(self._open_shelf_item)
            self._shelf_list.setContextMenuPolicy(Qt.CustomContextMenu)
            self._shelf_list.customContextMenuRequested.connect(self._shelf_item_menu)
            sv.addWidget(self._shelf_list, 1)
            self._tabs_stack.addWidget(pg_shelf)

            # ── Вкладка 2: Таймеры, пресеты и секундомер ─────────────────
            pg_timers = QWidget()
            tv = QVBoxLayout(pg_timers)
            tv.setContentsMargins(2, 2, 2, 0)
            tv.setSpacing(5)

            preset_row = QHBoxLayout()
            preset_row.setSpacing(4)
            for p_idx, (p_lbl, p_min) in enumerate(TIMER_PRESETS[:4]):
                p_key = TIMER_PRESET_KEYS[p_idx] if p_idx < len(TIMER_PRESET_KEYS) else "short_lbl"
                pb = QPushButton(f"{p_min}м")
                pb.setFixedHeight(22)
                pb.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(pb)
                pb.setToolTip(f"Запустить таймер «{p_lbl}» на {p_min} мин")
                pb.clicked.connect(lambda _c=False, m=p_min, k=p_key, l=p_lbl: self._start_quick_timer(
                    m,
                    str(_island_pack(self.model.lang).get("menu", {}).get(k) or l),
                ))
                preset_row.addWidget(pb)
                self._preset_btns.append((pb, int(p_min), p_key, p_lbl))

            self._tmr_label_in = QLineEdit()
            self._tmr_label_in.setPlaceholderText("Название…")
            self._tmr_label_in.setFixedHeight(22)
            self._tmr_label_in.setStyleSheet(
                "QLineEdit { background: rgba(15,24,42,0.9); color: #F1F5F9; "
                "border: 1px solid rgba(56,189,248,0.25); border-radius: 7px; padding: 0 6px; font-size: 11px; }"
            )
            self._tmr_min_spin = QSpinBox()
            self._tmr_min_spin.setRange(1, 360)
            self._tmr_min_spin.setValue(10)
            self._tmr_min_spin.setSuffix("м")
            self._tmr_min_spin.setFixedSize(48, 22)
            if hasattr(self._tmr_min_spin, "setButtonSymbols") and hasattr(QSpinBox, "NoButtons"):
                self._tmr_min_spin.setButtonSymbols(QSpinBox.NoButtons)
            if hasattr(self._tmr_min_spin, "setAlignment") and hasattr(Qt, "AlignCenter"):
                self._tmr_min_spin.setAlignment(Qt.AlignCenter)
            self._tmr_min_spin.setStyleSheet(
                "QSpinBox { background: rgba(15,24,42,0.9); color: #F1F5F9; "
                "border: 1px solid rgba(56,189,248,0.25); border-radius: 7px; padding: 0 4px; font-size: 11px; }"
            )
            self._btn_tmr_add = QPushButton("")
            self._btn_tmr_add.setFixedSize(26, 22)
            self._btn_tmr_add.setCursor(Qt.PointingHandCursor)
            self._btn_style_small(self._btn_tmr_add)
            self._set_btn_svg(self._btn_tmr_add, "plus", "#E2E8F0", 12, fallback="+")
            self._bind_hint(self._btn_tmr_add, "tmr_add")
            self._btn_tmr_add.clicked.connect(self._start_custom_timer)
            if hasattr(self._tmr_label_in, "returnPressed"):
                self._tmr_label_in.returnPressed.connect(self._start_custom_timer)

            preset_row.addWidget(self._tmr_label_in, 1)
            preset_row.addWidget(self._tmr_min_spin)
            preset_row.addWidget(self._btn_tmr_add)
            tv.addLayout(preset_row)

            self._timers_list = QListWidget()
            self._timers_list.setStyleSheet(
                "QListWidget { background: rgba(12,19,34,0.85); color: #E2E8F0; "
                "border: 1px solid rgba(56,189,248,0.18); border-radius: 8px; font-size: 11px; padding: 2px; }"
            )
            if hasattr(self._timers_list, "setHorizontalScrollBarPolicy") and hasattr(Qt, "ScrollBarAlwaysOff"):
                self._timers_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            if hasattr(self._timers_list, "setTextElideMode") and hasattr(Qt, "ElideRight"):
                self._timers_list.setTextElideMode(Qt.ElideRight)
            self._timers_list.itemClicked.connect(self._toggle_clicked_timer)
            self._timers_list.itemDoubleClicked.connect(self._remove_clicked_timer)
            tv.addWidget(self._timers_list, 1)

            sw_row = QHBoxLayout()
            sw_row.setSpacing(5)
            self._sw_lbl = QLabel("Секундомер: 00:00")
            self._sw_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600; background: transparent;")
            self._btn_sw_tog = QPushButton("")
            self._btn_sw_rst = QPushButton("")
            for b, iname, fb, hkey in (
                (self._btn_sw_tog, "play-pause", ">", "sw_tog"),
                (self._btn_sw_rst, "reset", "0", "sw_rst"),
            ):
                b.setFixedSize(26, 22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)
                self._set_btn_svg(b, iname, "#E2E8F0", 12, fallback=fb)
                self._bind_hint(b, hkey)
            self._btn_sw_tog.clicked.connect(self._toggle_stopwatch)
            self._btn_sw_rst.clicked.connect(self._reset_stopwatch)
            sw_row.addWidget(self._sw_lbl, 1)
            sw_row.addWidget(self._btn_sw_tog)
            sw_row.addWidget(self._btn_sw_rst)
            tv.addLayout(sw_row)
            self._tabs_stack.addWidget(pg_timers)

            # ── Вкладка 3: ПК Телеметрия + Микшер приложений ─────────────
            pg_stats = QWidget()
            stv = QVBoxLayout(pg_stats)
            stv.setContentsMargins(2, 2, 2, 0)
            stv.setSpacing(5)

            stat_top = QHBoxLayout()
            stat_top.setSpacing(6)
            self._stats_lbl = QLabel("CPU — · RAM — · Сеть —")
            self._stats_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600; background: transparent;")
            self._btn_lock = QPushButton("")
            self._btn_bri_dn = QPushButton("")
            self._btn_bri_up = QPushButton("")
            self._btn_mix_ref = QPushButton("")
            for b, iname, fb, hkey in (
                (self._btn_lock, "lock", "Lock", "lock"),
                (self._btn_bri_dn, "sun-down", "B-", "bri_dn"),
                (self._btn_bri_up, "sun-up", "B+", "bri_up"),
                (self._btn_mix_ref, "refresh", "Ref", "mix_ref"),
            ):
                b.setFixedSize(26, 22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)
                self._set_btn_svg(b, iname, "#E2E8F0", 12, fallback=fb)
                self._bind_hint(b, hkey)
            self._btn_lock.clicked.connect(self.lock_screen_requested.emit)
            self._btn_bri_dn.clicked.connect(lambda: self.brightness_step_requested.emit(-5))
            self._btn_bri_up.clicked.connect(lambda: self.brightness_step_requested.emit(5))
            self._btn_mix_ref.clicked.connect(self.app_mixer_refresh_requested.emit)
            stat_top.addWidget(self._stats_lbl, 1)
            stat_top.addWidget(self._btn_bri_dn)
            stat_top.addWidget(self._btn_bri_up)
            stat_top.addWidget(self._btn_lock)
            stat_top.addWidget(self._btn_mix_ref)
            stv.addLayout(stat_top)

            self._sparkline = _SparklineWidget()
            stv.addWidget(self._sparkline)

            self._mixer_list = QListWidget()
            self._mixer_list.setStyleSheet(
                "QListWidget { background: rgba(12,19,34,0.85); color: #E2E8F0; "
                "border: 1px solid rgba(56,189,248,0.18); border-radius: 8px; font-size: 11px; padding: 2px; }"
            )
            if hasattr(self._mixer_list, "setHorizontalScrollBarPolicy") and hasattr(Qt, "ScrollBarAlwaysOff"):
                self._mixer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            if hasattr(self._mixer_list, "setTextElideMode") and hasattr(Qt, "ElideRight"):
                self._mixer_list.setTextElideMode(Qt.ElideRight)
            self._mixer_list.itemClicked.connect(self._step_mixer_app_down)
            self._mixer_list.itemDoubleClicked.connect(self._toggle_mixer_app_mute)
            self._mixer_list.setToolTip("Клик — убавить громкость приложения на 15%; двойной клик — Mute/Unmute")
            stv.addWidget(self._mixer_list, 1)
            self._tabs_stack.addWidget(pg_stats)

            # ── Вкладка 4: Буфер обмена ───────────────────────────────────
            pg_clip = QWidget()
            cv = QVBoxLayout(pg_clip)
            cv.setContentsMargins(2, 2, 2, 0)
            cv.setSpacing(5)

            clip_bar = QHBoxLayout()
            clip_bar.setSpacing(6)
            self._clip_hint = QLabel("Локальная история буфера (клик — скопировать обратно):")
            self._clip_hint.setStyleSheet("color: #94A3B8; font-size: 10px; background: transparent;")
            self._btn_clip_ref = QPushButton("Обновить")
            self._btn_clip_ref.setFixedHeight(22)
            self._btn_clip_ref.setCursor(Qt.PointingHandCursor)
            self._btn_style_small(self._btn_clip_ref)
            self._set_btn_svg(self._btn_clip_ref, "refresh", "#E2E8F0", 12, label="Обновить", fallback="Ref")
            self._bind_hint(self._btn_clip_ref, "clip_ref")
            self._btn_clip_ref.clicked.connect(self.clipboard_refresh_requested.emit)
            clip_bar.addWidget(self._clip_hint, 1)
            clip_bar.addWidget(self._btn_clip_ref)
            cv.addLayout(clip_bar)

            self._clip_list = QListWidget()
            self._clip_list.setStyleSheet(
                "QListWidget { background: rgba(12,19,34,0.85); color: #E2E8F0; "
                "border: 1px solid rgba(56,189,248,0.18); border-radius: 8px; font-size: 11px; padding: 2px; }"
                "QListWidget::item { padding: 3px 6px; border-radius: 5px; }"
                "QListWidget::item:hover { background: rgba(56,189,248,0.22); }"
            )
            if hasattr(self._clip_list, "setHorizontalScrollBarPolicy") and hasattr(Qt, "ScrollBarAlwaysOff"):
                self._clip_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            if hasattr(self._clip_list, "setTextElideMode") and hasattr(Qt, "ElideRight"):
                self._clip_list.setTextElideMode(Qt.ElideRight)
            self._clip_list.itemClicked.connect(self._copy_clicked_clip)
            cv.addWidget(self._clip_list, 1)
            self._tabs_stack.addWidget(pg_clip)

            extra_v.addWidget(self._tabs_stack, 1)

            # ── Строка живой подсказки при наведении на любую иконку ─────
            self._hover_hint_lbl = QLabel(_island_pack(self.model.lang)["hint_idle"])
            self._hover_hint_lbl.setStyleSheet(
                "QLabel { background: rgba(15,24,42,0.72); color: #93C5FD; "
                "border: 1px solid rgba(56,189,248,0.18); border-radius: 7px; "
                "font-size: 10px; padding: 2px 7px; }"
            )
            extra_v.addWidget(self._hover_hint_lbl)

            # ── Раскрываемая по «?» легенда иконок ────────────────────────
            self._legend_frame = QFrame(self._extra_row)
            self._legend_frame.setStyleSheet(
                "QFrame { background: rgba(10,17,32,0.88); "
                "border: 1px solid rgba(56,189,248,0.24); border-radius: 8px; }"
            )
            leg_v = QVBoxLayout(self._legend_frame)
            leg_v.setContentsMargins(6, 4, 6, 4)
            leg_v.setSpacing(2)
            r1 = QHBoxLayout()
            r2 = QHBoxLayout()
            r1.setSpacing(6)
            r2.setSpacing(6)
            for idx_lg, (lg_icon, lg_lbl_txt) in enumerate(_island_pack(self.model.lang)["legend"]):
                cell = QHBoxLayout()
                cell.setSpacing(3)
                ic_l = QLabel("")
                ic_l.setFixedSize(13, 13)
                ic_l.setStyleSheet("border: none; background: transparent;")
                pm = None
                try:
                    pm = _icons_mod.qpixmap(lg_icon, size=12, color="#93C5FD")
                except Exception:
                    pm = None
                if pm is not None and hasattr(ic_l, "setPixmap"):
                    ic_l.setPixmap(pm)
                tx_l = QLabel(lg_lbl_txt)
                tx_l.setStyleSheet("color: #CBD5E1; font-size: 9.5px; border: none; background: transparent;")
                cell.addWidget(ic_l)
                cell.addWidget(tx_l)
                self._legend_chips.append((ic_l, tx_l, lg_icon))
                if idx_lg < 6:
                    r1.addLayout(cell)
                else:
                    r2.addLayout(cell)
            r1.addStretch(1)
            r2.addStretch(1)
            leg_v.addLayout(r1)
            leg_v.addLayout(r2)
            self._legend_frame.hide()
            extra_v.addWidget(self._legend_frame)

            self._extra_row.hide()
            for _cw in (
                self._extra_row,
                self._tabs_stack,
                pg_home,
                pg_shelf,
                pg_timers,
                pg_stats,
                pg_clip,
                self._shelf_list,
                self._timers_list,
                self._mixer_list,
                self._clip_list,
            ):
                if hasattr(_cw, "setMinimumSize"):
                    _cw.setMinimumSize(0, 0)
            if _QSizePolicy is not None and hasattr(_QSizePolicy, "Expanding") and hasattr(_QSizePolicy, "Ignored"):
                if hasattr(self._extra_row, "setSizePolicy"):
                    self._extra_row.setSizePolicy(_QSizePolicy.Expanding, _QSizePolicy.Ignored)
                if hasattr(self._tabs_stack, "setSizePolicy"):
                    self._tabs_stack.setSizePolicy(_QSizePolicy.Expanding, _QSizePolicy.Ignored)
            root.addWidget(self._extra_row, 1)

            self._collapse_timer = QTimer(self)
            self._collapse_timer.setSingleShot(True)
            self._collapse_timer.setInterval(450)
            self._collapse_timer.timeout.connect(self._maybe_collapse)

            self._tick_timer = QTimer(self)
            self._tick_timer.setInterval(1000)
            self._tick_timer.timeout.connect(self._on_tick)
            self._tick_timer.start()

            self._anim_timer = QTimer(self)
            self._anim_timer.setInterval(20)
            self._anim_timer.timeout.connect(self._on_anim_step)

            try:
                from noah.ui.tooltips import apply_tooltips_to_tree
                apply_tooltips_to_tree(self)
            except Exception:
                pass

            self.set_language(self.model.lang)
            self.place_default()
            self.refresh_display()

        def _set_btn_svg(self, btn: QPushButton, icon_name: str, color: str = "#E2E8F0", size: int = 14, *, label: str = "", fallback: str = "") -> None:
            ic = None
            try:
                ic = _icons_mod.qicon(icon_name, size=size, color=color)
            except Exception:
                ic = None
            if ic is not None and hasattr(btn, "setIcon"):
                btn.setIcon(ic)
                if _QSize is not None and hasattr(btn, "setIconSize"):
                    btn.setIconSize(_QSize(size, size))
                btn.setText(label)
            else:
                btn.setText(f"{fallback} {label}".strip() if label else fallback)

        def _bind_hint(self, wdg, key: str) -> None:
            self._hover_keys[id(wdg)] = key
            if hasattr(wdg, "installEventFilter"):
                try:
                    wdg.installEventFilter(self)
                except Exception:
                    pass

        def _toggle_legend(self) -> None:
            self._legend_open = not self._legend_open
            self._legend_frame.setVisible(self._legend_open)
            self._set_btn_svg(
                self._btn_help,
                "help",
                "#38BDF8" if self._legend_open else "#E2E8F0",
                13,
                fallback="?",
            )
            if self._expanded:
                self.setFixedSize(self._EXPANDED_W, self._target_expanded_h())
                self.place_default()
            self._sync_anim_timer()

        def _target_expanded_h(self) -> int:
            return self._LEGEND_H if self._legend_open else self._EXPANDED_H

        def set_language(self, lang: str) -> None:
            self.model.set_language(lang)
            pack = _island_pack(self.model.lang)
            tips = pack["tips"]
            ptxt = pack["txt"]
            tab_labels = pack["tabs"]
            for tid, btn in self._tab_buttons.items():
                lbl = tab_labels.get(tid, tid)
                col = "#FFFFFF" if tid == self.model.active_tab else "#CBD5E1"
                self._set_btn_svg(btn, _TAB_ICON_NAMES.get(tid, "sparkle"), col, 12, label=lbl, fallback=lbl[:3])

            all_map = (
                (self._btn_pin, "pin"),
                (self._btn_mic, "mic"),
                (self._btn_open, "open"),
                (self._btn_chat, "chat"),
                (self._btn_pomo, "pomo"),
                (self._btn_awake, "awake"),
                (self._btn_color, "color"),
                (self._btn_dictate, "dictate"),
                (self._btn_translate, "translate"),
                (self._btn_help, "help"),
                (self._btn_hide, "hide"),
                (self._btn_prev, "prev"),
                (self._btn_play, "play"),
                (self._btn_next, "next"),
                (self._btn_stop, "stop"),
                (self._btn_park_now, "park"),
                (self._btn_palette, "palette"),
                (self._btn_pairdrop_quick, "pairdrop"),
                (self._btn_vol_dn, "vol_dn"),
                (self._btn_vol_up, "vol_up"),
                (self._btn_sh_add, "sh_add"),
                (self._btn_sh_pair, "sh_pair"),
                (self._btn_shelf_clear, "sh_clear"),
                (self._btn_tmr_add, "tmr_add"),
                (self._btn_sw_tog, "sw_tog"),
                (self._btn_sw_rst, "sw_rst"),
                (self._btn_lock, "lock"),
                (self._btn_bri_dn, "bri_dn"),
                (self._btn_bri_up, "bri_up"),
                (self._btn_mix_ref, "mix_ref"),
                (self._btn_clip_ref, "clip_ref"),
                (self._btn_done, "done"),
                (self._btn_proactive, "proactive"),
                (self._btn_meeting, "meeting"),
            )
            ru_tips = _ISLAND_I18N["en"]["tips"] if self.model.lang != "ru" else _ISLAND_I18N["ru"]["tips"]
            for wdg, k in all_map:
                t = tips.get(k) or ru_tips.get(k, "")
                if t and hasattr(wdg, "setToolTip"):
                    wdg.setToolTip(t)
                    if hasattr(wdg, "setToolTipDuration"):
                        wdg.setToolTipDuration(12000)
            for tid, btn in self._tab_buttons.items():
                tk = f"tab_{tid}"
                t = tips.get(tk) or ru_tips.get(tk, "")
                if t and hasattr(btn, "setToolTip"):
                    btn.setToolTip(t)

            self._set_btn_svg(self._btn_park_now, "park", "#E2E8F0", 12, label=ptxt["park_btn"], fallback=ptxt["park_btn"])
            self._set_btn_svg(self._btn_palette, "command", "#E2E8F0", 12, label=ptxt["palette_btn"], fallback=ptxt["palette_btn"])
            self._set_btn_svg(self._btn_pairdrop_quick, "phone", "#E2E8F0", 12, label=ptxt["pairdrop_btn"], fallback=ptxt["pairdrop_btn"])
            self._set_btn_svg(self._btn_sh_add, "plus", "#E2E8F0", 12, label=ptxt["sh_add_btn"], fallback=ptxt["sh_add_btn"])
            self._set_btn_svg(self._btn_sh_pair, "phone", "#E2E8F0", 12, label=ptxt["sh_pair_btn"], fallback=ptxt["sh_pair_btn"])
            self._set_btn_svg(self._btn_clip_ref, "refresh", "#E2E8F0", 12, label=ptxt["clip_ref_btn"], fallback=ptxt["clip_ref_btn"])
            self._set_btn_svg(self._btn_meeting, "video", "#ECFDF5", 12, label=ptxt["meeting_btn"], fallback=ptxt["meeting_btn"])
            self._set_btn_svg(self._btn_confirm_yes, "check", "#ECFDF5", 11, label=ptxt["confirm_yes"], fallback=ptxt["confirm_yes"])
            self._set_btn_svg(self._btn_confirm_no, "close", "#FEE2E2", 11, label=ptxt["confirm_no"], fallback=ptxt["confirm_no"])
            self._shelf_hint.setText(ptxt["shelf_hint"])
            self._tmr_label_in.setPlaceholderText(ptxt["tmr_ph"])
            self._tmr_min_spin.setSuffix(ptxt["min_suf"])
            self._clip_hint.setText(ptxt["clip_hint"])
            self._hover_hint_lbl.setText(pack["hint_idle"])
            self._sparkline.set_empty_text(ptxt["spark_empty"])
            if hasattr(self._mixer_list, "setToolTip"):
                self._mixer_list.setToolTip(ptxt["mixer_tip"])
            if not self.model.telemetry:
                self._stats_lbl.setText(ptxt["stats_idle"])
            pmenu = pack.get("menu", {})
            for pb, p_min, p_key, p_fallback in self._preset_btns:
                p_lbl = str(pmenu.get(p_key) or p_fallback)
                pb.setText(f"{p_min}{ptxt['min_suf']}")
                if hasattr(pb, "setToolTip"):
                    pb.setToolTip(ptxt["tmr_preset_tip"].format(label=p_lbl, min=p_min))

            for (_ic_l, tx_l, _iname), (_li, ltxt) in zip(self._legend_chips, pack["legend"]):
                tx_l.setText(ltxt)

            self._last_shelf_sig = ()
            self._last_timers_sig = ()
            self._last_mixer_sig = ()
            self._last_clip_sig = ()
            self.refresh_display()

        def eventFilter(self, obj, event):  # noqa: N802
            if _QEvent is not None and event is not None:
                et = event.type()
                key = self._hover_keys.get(id(obj))
                if key:
                    if et in (_QEvent.Enter, getattr(_QEvent, "HoverEnter", _QEvent.Enter)):
                        pack = _island_pack(self.model.lang)
                        fallback_tips = _ISLAND_I18N["en"]["tips"] if self.model.lang != "ru" else _ISLAND_I18N["ru"]["tips"]
                        hint_txt = pack["tips"].get(key) or fallback_tips.get(key) or pack["hint_idle"]
                        self._hover_hint_lbl.setText(hint_txt)
                    elif et in (_QEvent.Leave, getattr(_QEvent, "HoverLeave", _QEvent.Leave)):
                        self._hover_hint_lbl.setText(_island_pack(self.model.lang)["hint_idle"])
            try:
                return super().eventFilter(obj, event)
            except AttributeError:
                return False

        @staticmethod
        def _btn_style_small(btn: QPushButton) -> None:
            btn.setStyleSheet(
                "QPushButton { background: rgba(23,34,53,0.88); color: #f1f5f9; "
                "border: 1px solid rgba(56,189,248,0.24); border-radius: 10px; font-size: 11px; padding: 0 5px; }"
                "QPushButton:hover { background: rgba(6,182,212,0.36); border-color: #38BDF8; color: #ffffff; }"
            )

        def set_active_tab(self, tab_id: str) -> None:
            tid = self.model.set_active_tab(tab_id)
            idx = _TAB_IDS.index(tid) if tid in _TAB_IDS else 0
            self._tabs_stack.setCurrentIndex(idx)
            if tid == "clipboard":
                self.clipboard_refresh_requested.emit()
            elif tid == "shelf":
                self.shelf_refresh_requested.emit()
            elif tid == "timers":
                self.timers_refresh_requested.emit()
            elif tid == "stats":
                self.app_mixer_refresh_requested.emit()
            self.refresh_display()

        def _toggle_pin(self) -> None:
            self.model.set_pinned(not self.model.pinned)
            if self.model.pinned:
                self._collapse_timer.stop()
                self._set_expanded(True)
            else:
                self._set_expanded(False)
            self.settings_changed.emit({"island_pinned": self.model.pinned})
            self.refresh_display()

        def _on_keep_awake_clicked(self) -> None:
            want = not bool(self.model.keep_awake)
            self.keep_awake_toggled.emit(want, 0)

        def _on_meeting_join_clicked(self) -> None:
            if self._meeting_url:
                QDesktopServices.openUrl(QUrl(self._meeting_url))
                ptxt = _island_pack(self.model.lang)["txt"]
                self.model.push_hud("📹", ptxt["meeting_open"], self._meeting_url[:56], ttl_sec=2.5, accent="#10B981")
                self.refresh_display()

        def _emit_confirm_decision(self, approved: bool) -> None:
            if not self._confirm_id:
                return
            if approved and time.monotonic() < float(self._confirm_unlock_ts or 0.0):
                # Защита от случайного клика в первые 400 мс после появления запроса
                return
            rid = self._confirm_id
            self.model.clear_confirm_pending(rid)
            self._confirm_id = ""
            self.confirm_decision_requested.emit(rid, bool(approved))
            self.refresh_display()

        def _pick_shelf_files(self) -> None:
            ptxt = _island_pack(self.model.lang)["txt"]
            paths, _ = QFileDialog.getOpenFileNames(self, ptxt["sh_add_title"])
            if paths:
                self.model.add_shelf_files(paths)
                self.files_dropped.emit(paths)
                self.refresh_display()

        def _open_shelf_item(self, item: QListWidgetItem) -> None:
            fpath = str(item.data(Qt.UserRole) or "").strip()
            if fpath and os.path.exists(fpath):
                QDesktopServices.openUrl(QUrl.fromLocalFile(fpath))

        def _shelf_item_menu(self, pos) -> None:
            item = self._shelf_list.itemAt(pos)
            if item is None:
                return
            ptxt = _island_pack(self.model.lang)["txt"]
            name = str(item.data(Qt.UserRole + 1) or "")
            fpath = str(item.data(Qt.UserRole) or "")
            m = QMenu(self)
            if fpath and os.path.exists(fpath):
                m.addAction(ptxt["sh_open"], lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(fpath)))
                def _copy_shelf_path(p=fpath, nm=name, ttl=ptxt["sh_copy"]) -> None:
                    cb = QApplication.clipboard()
                    if cb is not None:
                        cb.setText(p)
                    self.model.push_hud("📋", ttl, nm, ttl_sec=1.8)
                    self.refresh_display()
                m.addAction(ptxt["sh_copy"], _copy_shelf_path)
            if name:
                m.addAction(ptxt["sh_rem"], lambda: (self.model.remove_shelf_item(name), self.shelf_remove_requested.emit(name), self.refresh_display()))
            m.exec(self._shelf_list.mapToGlobal(pos))

        def _start_quick_timer(self, minutes: int, label: str) -> None:
            tm = self.model.start_timer(minutes=minutes, label=label)
            self.model.push_hud("⏱", f"{int(minutes)}{_island_pack(self.model.lang)['txt']['min_suf']}", label, ttl_sec=2.0, accent="#38BDF8")
            self.timer_action_requested.emit("start", {"id": tm["id"], "minutes": int(minutes), "label": str(label)})
            self.refresh_display()

        def _start_custom_timer(self) -> None:
            mins = int(self._tmr_min_spin.value())
            msuf = _island_pack(self.model.lang)["txt"]["min_suf"]
            lbl = self._tmr_label_in.text().strip() or f"{mins}{msuf}"
            self._tmr_label_in.clear()
            tm = self.model.start_timer(minutes=mins, label=lbl)
            self.model.push_hud("⏱", f"{mins}{msuf}", lbl, ttl_sec=2.0, accent="#38BDF8")
            self.timer_action_requested.emit("start", {"id": tm["id"], "minutes": mins, "label": lbl})
            self.refresh_display()

        def _toggle_clicked_timer(self, item: QListWidgetItem) -> None:
            tid = str(item.data(Qt.UserRole) or "")
            if tid:
                self.model.toggle_timer(tid)
                self.timer_action_requested.emit("toggle", {"timer_id": tid})
                self.refresh_display()

        def _remove_clicked_timer(self, item: QListWidgetItem) -> None:
            tid = str(item.data(Qt.UserRole) or "")
            if tid:
                self.model.remove_timer(tid)
                self.timer_action_requested.emit("remove", {"timer_id": tid})
                self.refresh_display()

        def _toggle_stopwatch(self) -> None:
            sw = self.model.stopwatch_snapshot()
            if sw.get("running"):
                self.model.pause_stopwatch()
            else:
                self.model.start_stopwatch()
            self.refresh_display()

        def _reset_stopwatch(self) -> None:
            self.model.reset_stopwatch()
            self.refresh_display()

        def _step_mixer_app_down(self, item: QListWidgetItem) -> None:
            app_name = str(item.data(Qt.UserRole) or "")
            raw_v = item.data(Qt.UserRole + 1)
            cur_vol = 100 if raw_v is None else int(raw_v)
            if not app_name:
                return
            nxt = 100 if cur_vol <= 15 else max(0, cur_vol - 15)
            self.app_volume_requested.emit(app_name, nxt, None)

        def _toggle_mixer_app_mute(self, item: QListWidgetItem) -> None:
            app_name = str(item.data(Qt.UserRole) or "")
            raw_v = item.data(Qt.UserRole + 1)
            cur_vol = 100 if raw_v is None else int(raw_v)
            cur_muted = bool(item.data(Qt.UserRole + 2))
            if app_name:
                self.app_volume_requested.emit(app_name, cur_vol, not cur_muted)

        def _copy_clicked_clip(self, item: QListWidgetItem) -> None:
            txt = str(item.data(Qt.UserRole) or "")
            if txt:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(txt)
                self.clipboard_copy_requested.emit(txt)
                ptxt = _island_pack(self.model.lang)["txt"]
                self.model.push_hud("📋", ptxt["clip_copied"], txt.replace("\n", " ")[:48], ttl_sec=2.0, accent="#10B981")
                self.refresh_display()

        def _on_done_clicked(self) -> None:
            if self._current_rem_id is not None:
                self.reminder_done_requested.emit(int(self._current_rem_id))

        def _on_proactive_clicked(self) -> None:
            act = dict(self._proactive_action) if isinstance(self._proactive_action, dict) else {}
            if self._proactive_kind:
                act.setdefault("_kind", self._proactive_kind)
            self.model.clear_proactive_event()
            self.refresh_display()
            if act:
                self.proactive_action_requested.emit(act)
            else:
                self.chat_focus_requested.emit()

        def _on_hide_clicked(self) -> None:
            if self._proactive_beacon:
                kind = str(self._proactive_kind or "")
                self.model.clear_proactive_event()
                if not self.model.pinned:
                    self._set_expanded(False)
                self.refresh_display()
                self.proactive_dismissed.emit(kind)
                return
            self._user_hidden = True
            self.hide_requested.emit()

        def set_user_hidden(self, hidden: bool) -> None:
            self._user_hidden = bool(hidden)
            if not hidden:
                self._suppressed_hidden = False
                self.show()

        def push_proactive(self, event: dict, ttl_sec: float = 20.0) -> None:
            """Мягко показать проактивный импульс Ноя с кнопкой 1-клик действия."""
            self.model.clear_hud()
            self.model.set_proactive_event(event, ttl_sec=ttl_sec)
            self.set_active_tab("home")
            self.refresh_display()
            if not self._user_hidden and self.model.compute_display().get("visible", True):
                self._set_expanded(True)

        def push_notification(self, title: str, text: str, ttl_sec: float = 10.0) -> None:
            """Совместимый метод вызова уведомления из UI-панели."""
            self.model.push_alert(title, text, ttl_sec=ttl_sec)
            self.refresh_display()

        def show_notification(self, title: str, text: str, ttl_sec: float = 10.0) -> None:
            self.push_notification(title, text, ttl_sec=ttl_sec)

        def _target_screen(self):
            if self.model.screen_mode == "cursor":
                scr = QApplication.screenAt(QCursor.pos())
                if scr is not None:
                    return scr
            return QApplication.primaryScreen()

        def _compact_size(self) -> tuple[int, int]:
            if self.model.minimal_mode:
                return self._MINIMAL_W, self._MINIMAL_H
            return self._COMPACT_W, self._COMPACT_H

        def place_default(self) -> None:
            screen = self._target_screen()
            if screen is None:
                return
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2 + self._user_offset_x
            max_x = max(geo.x() + 12, geo.right() - self.width() - 12)
            x = max(geo.x() + 12, min(max_x, x))
            y = geo.y() + 8
            if hasattr(self, "x") and hasattr(self, "y") and self.x() == x and self.y() == y:
                return
            self.move(x, y)

        def _sync_anim_timer(self) -> None:
            target = 1.0 if self._expanded else 0.0
            in_transition = abs(self._anim_t - target) > 0.005
            color_moving = (
                abs(self._cur_accent.red() - QColor(self._accent).red()) > 2
                or abs(self._cur_accent.green() - QColor(self._accent).green()) > 2
                or abs(self._cur_accent.blue() - QColor(self._accent).blue()) > 2
            )
            need_anim = (
                in_transition
                or color_moving
                or self._audio_bars_on
                or self._shimmer_on
                or self._proactive_beacon
                or self._privacy_mic
                or (self._pet_enabled and self._pet_state in ("thinking", "acting", "listening", "waiting_confirm", "done"))
            )
            if need_anim and not self._anim_timer.isActive():
                self._anim_timer.start()
            elif not need_anim and self._anim_timer.isActive():
                self._anim_timer.stop()

        def _on_anim_step(self) -> None:
            target = 1.0 if self._expanded else 0.0
            diff = target - self._anim_t
            if abs(diff) <= 0.02:
                self._anim_t = target
            else:
                self._anim_t += diff * 0.28
            eased = 1.0 - pow(1.0 - self._anim_t, 3) if self._expanded else pow(self._anim_t, 2)
            cw, ch = self._compact_size()
            w = int(round(cw + (self._EXPANDED_W - cw) * eased))
            h = int(round(ch + (self._target_expanded_h() - ch) * eased))
            # Скрываем _extra_row ДО сжатия окна, чтобы Qt Layout на Windows
            # не удерживал минимальную высоту ~247 px (QWindowsWindow::setGeometry loop).
            want_extra = bool(self._expanded and self._anim_t >= 0.72)
            if self._extra_row.isVisible() != want_extra:
                self._extra_row.setVisible(want_extra)
            if self.width() != w or self.height() != h:
                self.setFixedSize(w, h)
                self.place_default()

            tc = QColor(self._accent)
            if (
                abs(tc.red() - self._cur_accent.red()) <= 3
                and abs(tc.green() - self._cur_accent.green()) <= 3
                and abs(tc.blue() - self._cur_accent.blue()) <= 3
            ):
                self._cur_accent = QColor(tc)
            else:
                self._cur_accent = QColor(
                    int(round(self._cur_accent.red() + (tc.red() - self._cur_accent.red()) * 0.22)),
                    int(round(self._cur_accent.green() + (tc.green() - self._cur_accent.green()) * 0.22)),
                    int(round(self._cur_accent.blue() + (tc.blue() - self._cur_accent.blue()) * 0.22)),
                )
            self._wave_phase = (self._wave_phase + 0.24) % 62.83
            self._pet_frame = int(self._wave_phase * 1.4) & 3
            self.update()
            self._sync_anim_timer()

        def _set_expanded(self, expanded: bool) -> None:
            if not expanded and self.model.pinned:
                expanded = True
            if self._expanded == expanded:
                return
            self._expanded = expanded
            if expanded:
                if self._anim_t >= 0.72:
                    self._extra_row.show()
                if self.model.active_tab == "clipboard":
                    self.clipboard_refresh_requested.emit()
                elif self.model.active_tab == "stats":
                    self.app_mixer_refresh_requested.emit()
            else:
                self._hover_rearm_ts = time.monotonic() + 0.35
                self._extra_row.hide()
            self._sync_anim_timer()
            self.update()

        def _maybe_collapse(self) -> None:
            if self.model.pinned:
                return
            if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                self._set_expanded(False)

        def _poll_system_hud(self) -> None:
            if self._user_hidden:
                return
            # 1. Fullscreen auto-hide: опрашиваем раз в 3 с (меньше Win32 EnumWindows)
            seq = int(getattr(self, "_hud_poll_seq", 0))
            self._hud_poll_seq = (seq + 1) % 3
            if bool(getattr(self.model, "auto_hide_fullscreen", True)) and seq == 0:
                try:
                    from noah.ui.window_perch import ScreenBounds, enumerate_desktop_windows, is_fullscreen_app_active
                    scr = self._target_screen()
                    sb = None
                    if scr is not None:
                        g = scr.geometry()
                        sb = ScreenBounds(int(g.x()), int(g.y()), int(g.right() + 1), int(g.bottom() + 1))
                    wins = enumerate_desktop_windows(
                        exclude_titles=("Ной", "Noah", "NoahIsland", "Noah Avatar", "Аватар Ной"),
                    )
                    self.model.set_fullscreen_active(bool(is_fullscreen_app_active(wins, sb)))
                except Exception:
                    pass
            elif not bool(getattr(self.model, "auto_hide_fullscreen", True)):
                self.model.set_fullscreen_active(False)
            # 2. Windows CapsLock HUD
            if os.name == "nt":
                try:
                    import ctypes
                    caps = bool(ctypes.windll.user32.GetKeyState(0x14) & 1)
                    if self._last_caps is not None and caps != self._last_caps:
                        ptxt = _island_pack(self.model.lang)["txt"]
                        self.model.push_hud(
                            "⇪",
                            ptxt["caps_on"] if caps else ptxt["caps_off"],
                            ptxt["caps_sub"],
                            ttl_sec=1.8,
                            accent="#F59E0B" if caps else "#64748B",
                        )
                    self._last_caps = caps
                except Exception:
                    pass
            # 3. Low battery HUD (< 15%)
            try:
                import psutil
                batt = psutil.sensors_battery()
                if batt is not None and not batt.power_plugged:
                    pct = int(batt.percent)
                    if pct <= 15 and (self._last_batt_bucket is None or self._last_batt_bucket > 15):
                        ptxt = _island_pack(self.model.lang)["txt"]
                        self.model.push_hud("🪫", ptxt["batt_t"].format(pct=pct), ptxt["batt_s"], ttl_sec=4.0, accent="#EF4444")
                    self._last_batt_bucket = pct
                elif batt is not None and batt.power_plugged:
                    self._last_batt_bucket = 100
            except Exception:
                pass
            # 4. Телеметрия на вкладке ПК (чтобы спарклайн работал и при свёрнутой главной панели)
            if self._expanded and self.model.active_tab == "stats":
                try:
                    from noah.island_tools import get_telemetry_sampler
                    self.model.set_telemetry(get_telemetry_sampler().sample())
                except Exception:
                    pass

        def _on_tick(self) -> None:
            self._poll_system_hud()
            self.refresh_display()

        def _refresh_subwidgets(self, d: dict) -> None:
            pack = _island_pack(self.model.lang)
            ptxt = pack["txt"]
            tab_labels = pack["tabs"]
            # Стили вкладок
            cur_tab = str(d.get("active_tab") or "home")
            idx = _TAB_IDS.index(cur_tab) if cur_tab in _TAB_IDS else 0
            if self._tabs_stack.currentIndex() != idx:
                self._tabs_stack.setCurrentIndex(idx)
            for tid, btn in self._tab_buttons.items():
                lbl = tab_labels.get(tid, tid)
                if tid == cur_tab:
                    btn.setStyleSheet(
                        "QPushButton { background: rgba(56,189,248,0.28); color: #ffffff; "
                        "border: 1px solid rgba(56,189,248,0.65); border-radius: 9px; "
                        "font-size: 10px; font-weight: 700; padding: 0 9px; }"
                    )
                    self._set_btn_svg(btn, _TAB_ICON_NAMES.get(tid, "sparkle"), "#FFFFFF", 12, label=lbl, fallback=lbl[:3])
                else:
                    btn.setStyleSheet(
                        "QPushButton { background: rgba(23,34,53,0.65); color: #94A3B8; "
                        "border: 1px solid rgba(255,255,255,0.08); border-radius: 9px; "
                        "font-size: 10px; padding: 0 9px; }"
                        "QPushButton:hover { color: #F1F5F9; background: rgba(56,189,248,0.18); }"
                    )
                    self._set_btn_svg(btn, _TAB_ICON_NAMES.get(tid, "sparkle"), "#CBD5E1", 12, label=lbl, fallback=lbl[:3])

            # Медиа-инфо на вкладке Обзор
            if self.model.media.get("title"):
                mt = str(self.model.media.get("title") or "")
                ma = str(self.model.media.get("artist") or "")
                track_txt = f"{ma} — {mt}" if ma else mt
                tstr = str(d.get("media_time_str") or "")
                st_txt = "▶" if self.model.media.get("playing") else "⏸"
                self._media_info_lbl.setText(f"{st_txt} {track_txt[:36]}" + (f" · {tstr}" if tstr else ""))
            else:
                self._media_info_lbl.setText(ptxt["media_idle"])

            # Полка (обновляем список только при изменении)
            shelf_sig = tuple((it.get("name"), it.get("size"), it.get("path")) for it in self.model.shelf_items)
            if shelf_sig != self._last_shelf_sig:
                self._last_shelf_sig = shelf_sig
                self._shelf_list.clear()
                if not self.model.shelf_items:
                    ph = QListWidgetItem(ptxt["shelf_empty"])
                    ph.setFlags(Qt.NoItemFlags)
                    self._shelf_list.addItem(ph)
                else:
                    for it in self.model.shelf_items:
                        sz = fmt_bytes(it.get("size") or 0)
                        row_it = QListWidgetItem(f"{it['name']} · {sz}")
                        row_it.setData(Qt.UserRole, str(it.get("path") or ""))
                        row_it.setData(Qt.UserRole + 1, str(it.get("name") or ""))
                        row_it.setToolTip(ptxt["shelf_item_tip"])
                        self._shelf_list.addItem(row_it)

            # Таймеры и секундомер
            timers_list = list(d.get("timers") or [])
            timers_sig = tuple((t["id"], t["remaining_sec"], t["paused"]) for t in timers_list)
            if timers_sig != self._last_timers_sig:
                self._last_timers_sig = timers_sig
                self._timers_list.clear()
                if not timers_list:
                    ph_t = QListWidgetItem(ptxt["timers_empty"])
                    ph_t.setFlags(Qt.NoItemFlags)
                    self._timers_list.addItem(ph_t)
                else:
                    for t in timers_list:
                        try:
                            ic_t = _icons_mod.qicon(
                                "play-pause" if t["paused"] else "timer",
                                size=13,
                                color="#FDE68A" if t["paused"] else "#38BDF8",
                            )
                        except Exception:
                            ic_t = None
                        base_t = f"{t['remaining_str']} · {t['label']} ({int(t['progress'] * 100)}%)"
                        if ic_t is not None and hasattr(QListWidgetItem, "setIcon"):
                            item_t = QListWidgetItem(base_t)
                            item_t.setIcon(ic_t)
                        else:
                            icon_s = "||" if t["paused"] else ">"
                            item_t = QListWidgetItem(f"{icon_s} {base_t}")
                        item_t.setData(Qt.UserRole, t["id"])
                        item_t.setToolTip(ptxt["timer_item_tip"])
                        self._timers_list.addItem(item_t)
            sw = d.get("stopwatch") or {}
            self._sw_lbl.setText(ptxt["sw_lbl"].format(t=sw.get("elapsed_str", "00:00")) + (ptxt["sw_run"] if sw.get("running") else ""))

            # Телеметрия & Микшер приложений
            tel = d.get("telemetry") or {}
            if tel:
                def _safe_num(val, default=0.0):
                    try:
                        f = float(default if val is None else val)
                        return f if math.isfinite(f) else float(default)
                    except (TypeError, ValueError):
                        return float(default)

                cpu_s = f"{_safe_num(tel.get('cpu_pct')):.0f}%"
                ram_s = f"{_safe_num(tel.get('ram_pct')):.0f}%"
                gpu_v = tel.get("gpu_util_pct")
                gpu_f = _safe_num(gpu_v, -1.0) if gpu_v is not None else -1.0
                gpu_s = f" · GPU {gpu_f:.0f}%" if gpu_f >= 0.0 else ""
                net_s = f" · ↓{_safe_num(tel.get('net_rx_kbps')):.0f} ↑{_safe_num(tel.get('net_tx_kbps')):.0f} {ptxt['net_unit']}"
                bp = tel.get("battery_pct")
                bat_s = ""
                if bp is not None:
                    bf = _safe_num(bp, -1.0)
                    if bf >= 0.0:
                        bat_s = f" · BAT {int(round(bf))}%"
                self._stats_lbl.setText(f"CPU {cpu_s} · RAM {ram_s}{gpu_s}{net_s}{bat_s}")
                self._sparkline.set_series(
                    tel.get("cpu_history") or [],
                    tel.get("ram_history") or [],
                    tel.get("gpu_history") or [],
                )

            mix_sig = tuple((s.get("name"), s.get("volume_pct"), s.get("muted")) for s in self.model.audio_sessions)
            if mix_sig != self._last_mixer_sig:
                self._last_mixer_sig = mix_sig
                self._mixer_list.clear()
                if not self.model.audio_sessions:
                    ph_m = QListWidgetItem(ptxt["mixer_empty"])
                    ph_m.setFlags(Qt.NoItemFlags)
                    self._mixer_list.addItem(ph_m)
                else:
                    for s in self.model.audio_sessions:
                        mu = "MUTE" if s.get("muted") else "VOL"
                        row_m = QListWidgetItem(f"[{mu}] {s['name']} · {int(s.get('volume_pct', 100))}%")
                        row_m.setData(Qt.UserRole, str(s["name"]))
                        row_m.setData(Qt.UserRole + 1, int(s.get("volume_pct", 100)))
                        row_m.setData(Qt.UserRole + 2, bool(s.get("muted", False)))
                        self._mixer_list.addItem(row_m)

            # Буфер обмена
            clip_sig = tuple(it.get("text", "")[:80] for it in self.model.clipboard_items)
            if clip_sig != self._last_clip_sig:
                self._last_clip_sig = clip_sig
                self._clip_list.clear()
                if not self.model.clipboard_items:
                    ph_c = QListWidgetItem(ptxt["clip_empty"])
                    ph_c.setFlags(Qt.NoItemFlags)
                    self._clip_list.addItem(ph_c)
                else:
                    for it in self.model.clipboard_items[:20]:
                        preview = str(it.get("text") or "").replace("\n", " ⏎ ").strip()
                        if len(preview) > 58:
                            preview = preview[:57] + "…"
                        row_c = QListWidgetItem(preview)
                        row_c.setData(Qt.UserRole, str(it.get("text") or ""))
                        self._clip_list.addItem(row_c)

        def refresh_display(self) -> None:
            d = self.model.compute_display()
            want_visible = bool(d.get("visible", True))
            if not self._user_hidden:
                if not want_visible and self.isVisible():
                    self._suppressed_hidden = True
                    self.hide()
                elif want_visible and self._suppressed_hidden:
                    self._suppressed_hidden = False
                    self.show()

            self._accent = str(d.get("accent") or "#06B6D4")
            self._pomo_progress = float(d.get("pomodoro_progress") or 0.0)
            self._audio_bars_on = bool(d.get("audio_bars"))
            self._audio_level = float(d.get("audio_level") or 0.0)
            self._shimmer_on = bool(d.get("shimmer"))
            self._proactive_beacon = bool(d.get("proactive_beacon"))
            self._proactive_kind = str(d.get("proactive_kind") or "")
            self._proactive_action = d.get("proactive_action") if isinstance(d.get("proactive_action"), dict) else None
            self._privacy_mic = bool(d.get("privacy_mic"))
            self._privacy_cam = bool(d.get("privacy_cam"))
            self._meeting_url = str(d.get("meeting_url") or "")
            self._current_rem_id = d.get("reminder_id")
            self._pet_enabled = bool(d.get("pet_enabled", True))
            self._pet_state = str(d.get("pet_state") or "idle")
            if not self._anim_timer.isActive():
                self._pet_frame = int(time.monotonic()) & 3

            conf = d.get("confirm_pending") if isinstance(d.get("confirm_pending"), dict) else None
            if conf and conf.get("id"):
                new_cid = str(conf["id"])
                if new_cid != self._confirm_id:
                    self._confirm_id = new_cid
                    self._confirm_unlock_ts = time.monotonic() + 0.40
                self._confirm_lbl.setText(str(conf.get("title") or _island_pack(self.model.lang)["txt"]["confirm_def"])[:54])
                self._confirm_bar.setVisible(True)
            else:
                self._confirm_id = ""
                self._confirm_bar.setVisible(False)

            use_pet_glyph = (
                self._pet_enabled
                and self._pomo_progress <= 0.0
                and (
                    d.get("mode") in ("idle", "working", "listening", "confirm")
                    or self.model.core_state == "waiting_confirm"
                    or bool(conf)
                )
            )
            self._use_pet_glyph = bool(use_pet_glyph)
            raw_badge = str(d.get("badge") or "✦")
            badge_pm = None
            if not use_pet_glyph:
                badge_icon_map = {
                    "🍅": "pomodoro",
                    "⏱": "timer",
                    "🗂": "shelf",
                    "🔔": "bell",
                    "🎤": "mic",
                    "🧠": "brain",
                    "⚙": "settings",
                    "🔊": "volume-up",
                    "⚠": "warning",
                    "📹": "video",
                    "📋": "clipboard",
                    "📌": "pin",
                    "🎨": "pipette",
                    "♪": "volume-up",
                    "🪫": "zap",
                    "🔋": "zap",
                }
                mode_icon_map = {
                    "pomodoro": "pomodoro",
                    "timer": "timer",
                    "shelf": "shelf",
                    "media": "volume-up",
                    "reminder": "bell",
                    "proactive": "sparkle",
                }
                b_iname = badge_icon_map.get(raw_badge) or mode_icon_map.get(str(d.get("mode") or ""))
                if b_iname:
                    try:
                        badge_pm = _icons_mod.qpixmap(b_iname, size=14, color=self._accent)
                    except Exception:
                        badge_pm = None
            if use_pet_glyph:
                if _QPixmap is not None and hasattr(self._badge_lbl, "setPixmap"):
                    self._badge_lbl.setPixmap(_QPixmap())
                self._badge_lbl.setText("")
            elif badge_pm is not None and hasattr(self._badge_lbl, "setPixmap"):
                self._badge_lbl.setText("")
                self._badge_lbl.setPixmap(badge_pm)
            else:
                if _QPixmap is not None and hasattr(self._badge_lbl, "setPixmap"):
                    self._badge_lbl.setPixmap(_QPixmap())
                self._badge_lbl.setText(raw_badge)
            self._badge_lbl.setStyleSheet(f"color: {self._accent}; background: transparent;")
            self._sub_lbl.setText(str(d.get("subtitle") or ""))

            wing = str(d.get("right_wing") or "").strip()
            wing_ui = (
                wing.replace("⏱ ", "")
                .replace("☕", "⚡")
                .replace("🗂 ", "#")
                .replace("🪫 ", "BAT ")
                .strip()
            )
            cw_now = self._EXPANDED_W if self._expanded else self._compact_size()[0]
            show_wing = bool(wing_ui) and (self._expanded or not (self.model.minimal_mode or bool(d.get("show_media_controls"))))
            self._wing_lbl.setText(wing_ui)
            self._wing_lbl.setVisible(show_wing)
            self._eq_spacer.setVisible(self._audio_bars_on)

            raw_title = str(d.get("title") or "Ной")
            if _QFontMetrics is not None and hasattr(self._title_lbl, "font") and hasattr(Qt, "ElideRight"):
                try:
                    # Вычисляем ширину top_row, свободную под заголовок (учитываем bold 700 QSS шрифт)
                    reserve = 28 + 20 + 24 + 24 + 80  # margins + badge + mic + open + spacing + bold slack
                    if self._expanded or self.model.pinned:
                        reserve += 32  # pin button
                    if self._audio_bars_on:
                        reserve += 32
                    if show_wing:
                        wing_w = (_QFontMetrics(self._wing_lbl.font()).horizontalAdvance(wing_ui) + 30) if hasattr(self._wing_lbl, "font") else 92
                        reserve += max(64, min(168, wing_w))
                    avail_tw = max(68, int((cw_now - reserve) * 0.90))
                    self._title_lbl.setText(_QFontMetrics(self._title_lbl.font()).elidedText(raw_title, Qt.ElideRight, avail_tw))
                except Exception:
                    self._title_lbl.setText(raw_title)
            else:
                self._title_lbl.setText(raw_title)

            if self._proactive_beacon and isinstance(self._proactive_action, dict):
                act_lbl = str(self._proactive_action.get("label") or _island_pack(self.model.lang)["txt"]["proactive_btn"])[:20]
                self._set_btn_svg(self._btn_proactive, "sparkle", "#E0F2FE", 12, label=act_lbl, fallback=act_lbl)
                self._btn_proactive.setVisible(True)
            else:
                self._btn_proactive.setVisible(False)

            self._btn_meeting.setVisible(bool(self._meeting_url))
            show_media = bool(d.get("show_media_controls")) or (self._expanded and not self._proactive_beacon)
            self._btn_prev.setVisible(show_media)
            self._btn_play.setVisible(show_media)
            self._btn_next.setVisible(show_media)
            self._btn_stop.setVisible(show_media)
            self._btn_done.setVisible(self._current_rem_id is not None)
            self._btn_shelf_clear.setVisible(int(d.get("shelf_count") or 0) > 0)
            self._btn_pin.setVisible(self._expanded or self.model.pinned)
            self._btn_pin.setStyleSheet(
                "QPushButton { background: rgba(56,189,248,0.34); color: #ffffff; "
                "border: 1px solid #38BDF8; border-radius: 10px; font-size: 11px; }"
                if self.model.pinned else
                "QPushButton { background: rgba(23,34,53,0.75); color: #94A3B8; "
                "border: 1px solid rgba(56,189,248,0.2); border-radius: 10px; font-size: 11px; }"
            )
            self._set_btn_svg(self._btn_pin, "pin", "#FFFFFF" if self.model.pinned else "#94A3B8", 13, fallback="Pin")
            self._btn_awake.setStyleSheet(
                "QPushButton { background: rgba(245,158,11,0.32); color: #FEF3C7; "
                "border: 1px solid rgba(245,158,11,0.7); border-radius: 10px; font-size: 11px; }"
                if self.model.keep_awake else
                "QPushButton { background: rgba(23,34,53,0.88); color: #f1f5f9; "
                "border: 1px solid rgba(56,189,248,0.24); border-radius: 10px; font-size: 11px; }"
            )
            self._set_btn_svg(self._btn_awake, "coffee", "#FDE68A" if self.model.keep_awake else "#E2E8F0", 13, fallback="Awake")
            if self._proactive_beacon:
                self._btn_hide.setToolTip(_island_pack(self.model.lang)["txt"]["hide_proactive"])
            else:
                self._btn_hide.setToolTip(_island_pack(self.model.lang)["tips"].get("hide", "Скрыть Островок"))
            self._btn_mic.setStyleSheet(
                "QPushButton { background: rgba(16,185,129,0.28); color: #ECFDF5; "
                "border: 1px solid rgba(16,185,129,0.55); border-radius: 10px; font-size: 11px; }"
                if self.model.wake_enabled else
                "QPushButton { background: rgba(255,255,255,0.08); color: #9CA3AF; "
                "border: 1px solid rgba(255,255,255,0.12); border-radius: 10px; font-size: 11px; }"
            )
            self._set_btn_svg(self._btn_mic, "mic", "#34D399" if self.model.wake_enabled else "#9CA3AF", 13, fallback="Mic")

            # Если свернут и изменён минимальный режим — обновить базовый размер и скрыть панель вкладок
            if not self._expanded and self._anim_t <= 0.02:
                self._extra_row.hide()
                cw, ch = self._compact_size()
                if self.width() != cw or self.height() != ch:
                    self.setFixedSize(cw, ch)
                    self.place_default()

            self._refresh_subwidgets(d)
            self._sync_anim_timer()
            self.update()

        def contextMenuEvent(self, event) -> None:  # noqa: N802
            m = _island_pack(self.model.lang).get("menu", _ISLAND_I18N["ru"]["menu"])
            menu = QMenu(self)
            menu.setStyleSheet(
                "QMenu { background:#0b111d; color:#f1f5f9; border:1px solid rgba(56,189,248,0.34); "
                "border-radius:10px; padding:5px; } "
                "QMenu::item { padding:6px 14px; border-radius:6px; } "
                "QMenu::item:selected { background:#0284c7; color:#ffffff; }"
            )
            menu.addAction(f"💬 {m['ask']}", self.chat_focus_requested.emit)
            menu.addAction(f"⌘ {m['panel']}", self.open_panel_requested.emit)
            menu.addAction(f"⚡ {m['palette']}", self.open_palette_requested.emit)
            menu.addAction(
                f"🎤 {m['ears_off']}" if self.model.wake_enabled else f"🎤 {m['ears_on']}",
                self.mic_toggle_requested.emit,
            )
            menu.addSeparator()
            menu.addAction(
                f"📌 {m['unpin']}" if self.model.pinned else f"📌 {m['pin']}",
                self._toggle_pin,
            )
            act_min = menu.addAction(f"▫️ {m['minimal']}")
            act_min.setCheckable(True)
            act_min.setChecked(self.model.minimal_mode)
            act_min.triggered.connect(lambda chk: (
                self.model.set_minimal_mode(bool(chk)),
                self.settings_changed.emit({"island_minimal": bool(chk)}),
                self.refresh_display(),
            ))
            act_pet = menu.addAction(f"🤖 {m['pet']}")
            act_pet.setCheckable(True)
            act_pet.setChecked(self.model.pet_enabled)
            act_pet.triggered.connect(lambda chk: (
                self.model.set_pet_enabled(bool(chk)),
                self.settings_changed.emit({"island_pet": bool(chk)}),
                self.refresh_display(),
            ))
            scr_menu = menu.addMenu(f"🖥 {m['screen']}")
            a_prim = scr_menu.addAction(m["scr_primary"])
            a_prim.setCheckable(True)
            a_prim.setChecked(self.model.screen_mode == "primary")
            a_prim.triggered.connect(lambda: (
                self.model.set_screen_mode("primary"),
                self.settings_changed.emit({"island_screen_mode": "primary"}),
                self.place_default(),
            ))
            a_cur = scr_menu.addAction(m["scr_cursor"])
            a_cur.setCheckable(True)
            a_cur.setChecked(self.model.screen_mode == "cursor")
            a_cur.triggered.connect(lambda: (
                self.model.set_screen_mode("cursor"),
                self.settings_changed.emit({"island_screen_mode": "cursor"}),
                self.place_default(),
            ))
            act_fs = menu.addAction(f"🎮 {m['fs_hide']}")
            act_fs.setCheckable(True)
            act_fs.setChecked(self.model.auto_hide_fullscreen)
            act_fs.triggered.connect(lambda chk: (
                setattr(self.model, "auto_hide_fullscreen", bool(chk)),
                self.settings_changed.emit({"island_auto_hide_fs": bool(chk)}),
                self.refresh_display(),
            ))
            menu.addSeparator()
            menu.addAction(
                f"☕ {m['awake_off']}" if self.model.keep_awake else f"☕ {m['awake_on']}",
                self._on_keep_awake_clicked,
            )
            menu.addAction(f"🎨 {m['color']}", self.color_pick_requested.emit)
            menu.addAction(f"🌐 {m['translate']}", self.screen_translate_requested.emit)
            menu.addAction(f"🎙 {m['dictate']}", self.dictation_toggle_requested.emit)
            pomo_menu = menu.addMenu(f"🍅 {m['pomo_menu']}")
            pomo_menu.addAction(m["focus_25"], lambda: (self.model.start_pomodoro(25, m["focus_lbl"]), self.refresh_display()))
            pomo_menu.addAction(m["sprint_45"], lambda: (self.model.start_pomodoro(45, m["sprint_lbl"]), self.refresh_display()))
            pomo_menu.addAction(m["break_5"], lambda: (self.model.start_pomodoro(5, m["break_lbl"]), self.refresh_display()))
            pomo_menu.addSeparator()
            pomo_menu.addAction(f"⏱ {m['tmr_5']}", lambda: self._start_quick_timer(5, m["break_lbl"]))
            pomo_menu.addAction(f"⏱ {m['tmr_15']}", lambda: self._start_quick_timer(15, m["short_lbl"]))
            snap = self.model.pomodoro_snapshot()
            if snap.get("active"):
                pomo_menu.addAction(
                    f"▶ {m['resume']}" if snap.get("paused") else f"⏸ {m['pause']}",
                    self.pomodoro_toggle_requested.emit,
                )
                pomo_menu.addAction(f"↺ {m['reset_pomo']}", lambda: (self.model.reset_pomodoro(), self.refresh_display()))
            if self.model.shelf_items:
                menu.addAction(f"🧹 {m['clear_shelf']}", self.shelf_clear_requested.emit)
            menu.addSeparator()
            menu.addAction(m["hide"], self._on_hide_clicked)
            menu.exec(event.globalPos())

        def dragEnterEvent(self, event) -> None:  # noqa: N802
            md = event.mimeData()
            if md and md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
                ptxt = _island_pack(self.model.lang)["txt"]
                self._set_expanded(True)
                self.set_active_tab("shelf")
                self.model.push_hud("🗂", ptxt["drop_hud_t"], ptxt["drop_hud_s"], ttl_sec=2.0, accent="#60A5FA")
                self.refresh_display()
                event.acceptProposedAction()
                return
            super().dragEnterEvent(event)

        def dropEvent(self, event) -> None:  # noqa: N802
            md = event.mimeData()
            if md and md.hasUrls():
                paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]
                if paths:
                    ptxt = _island_pack(self.model.lang)["txt"]
                    self.model.add_shelf_files(paths)
                    self.set_active_tab("shelf")
                    self.model.push_hud("🗂", ptxt["shelf_t"].format(cnt=len(self.model.shelf_items)), os.path.basename(paths[-1]), ttl_sec=2.8, accent="#60A5FA")
                    self.refresh_display()
                    self.files_dropped.emit(paths)
                    event.acceptProposedAction()
                    return
            super().dropEvent(event)

        def wheelEvent(self, event) -> None:  # noqa: N802
            dy = event.angleDelta().y()
            dx = event.angleDelta().x()
            if bool(event.modifiers() & Qt.ControlModifier) or (dy == 0 and dx != 0):
                delta = dy if dy != 0 else dx
                nxt = self.model.cycle_tab(-1 if delta > 0 else 1)
                self.set_active_tab(nxt)
                event.accept()
                return
            if dy == 0:
                super().wheelEvent(event)
                return
            step = 5 if dy > 0 else -5
            right_zone = event.position().x() >= (self.width() * 0.65)
            shift_held = bool(event.modifiers() & Qt.ShiftModifier)
            if right_zone or shift_held:
                self.brightness_step_requested.emit(step)
            else:
                self.volume_step_requested.emit(step)
            event.accept()

        def enterEvent(self, event) -> None:  # noqa: N802
            self._collapse_timer.stop()
            if self.model.hover_to_expand and time.monotonic() >= float(getattr(self, "_hover_rearm_ts", 0.0)):
                self._set_expanded(True)
            super().enterEvent(event)

        def leaveEvent(self, event) -> None:  # noqa: N802
            if not self.model.pinned:
                self._collapse_timer.setInterval(max(120, int(self.model.hover_delay_ms or 450)))
                self._collapse_timer.start()
            super().leaveEvent(event)

        def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton:
                self.chat_focus_requested.emit()
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        def mousePressEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton:
                self._dragging = True
                self._moved = False
                gp = event.globalPosition().toPoint()
                self._press_pos = gp
                self._drag_offset = gp - self.frameGeometry().topLeft()
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event) -> None:  # noqa: N802
            if self._dragging and (event.buttons() & Qt.LeftButton):
                gp = event.globalPosition().toPoint()
                delta = gp - self._press_pos
                if not self._moved and (abs(delta.x()) + abs(delta.y())) < 4:
                    event.accept()
                    return
                pos = gp - self._drag_offset
                screen = self._target_screen()
                if screen is not None:
                    geo = screen.availableGeometry()
                    center_x = geo.x() + (geo.width() - self.width()) // 2
                    min_x = geo.x() + 12
                    max_x = max(min_x, geo.right() - self.width() - 12)
                    min_y = geo.y() + 8
                    max_y = max(min_y, geo.bottom() - self.height() - 8)
                    nx = max(min_x, min(max_x, pos.x()))
                    ny = max(min_y, min(max_y, pos.y()))
                    self._user_offset_x = nx - center_x
                    self.move(nx, ny)
                else:
                    self.move(pos.x(), max(8, pos.y()))
                self._moved = True
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton and self._dragging:
                self._dragging = False
                if not self._moved:
                    if self.model.pinned:
                        self.model.set_pinned(False)
                        self._set_expanded(False)
                        self.settings_changed.emit({"island_pinned": False})
                        self.refresh_display()
                    else:
                        self._set_expanded(not self._expanded)
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def closeEvent(self, event) -> None:  # noqa: N802
            for t in (getattr(self, "_tick_timer", None), getattr(self, "_collapse_timer", None), getattr(self, "_anim_timer", None)):
                if t is not None:
                    try:
                        t.stop()
                    except Exception:
                        pass
            super().closeEvent(event)

        def paintEvent(self, event) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
            radius = min(rect.height() / 2.0, 19.0 + 3.0 * self._anim_t)
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)

            ac = QColor(self._cur_accent)

            # Мягкое внешнее свечение капсулы
            aura = QColor(ac)
            aura.setAlpha(46 if not self._expanded else 68)
            p.setPen(QPen(aura, 3.2))
            p.drawPath(path)

            # Глубокий стеклянный градиент корпуса
            bg_grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            bg_grad.setColorAt(0.0, QColor(14, 22, 40, 245))
            bg_grad.setColorAt(1.0, QColor(6, 10, 20, 248))
            p.fillPath(path, bg_grad)

            # Лёгкий цветной отсвет слева у бейджа
            p.save()
            p.setClipPath(path)
            spot = QRadialGradient(rect.left() + 26.0, rect.top() + 19.0, 56.0)
            sc0 = QColor(ac)
            sc0.setAlpha(58)
            sc1 = QColor(ac)
            sc1.setAlpha(0)
            spot.setColorAt(0.0, sc0)
            spot.setColorAt(1.0, sc1)
            p.fillRect(rect, spot)

            # Бегущий блик для рабочего состояния (thinking / acting)
            if self._shimmer_on:
                sweep = ((self._wave_phase * 0.08) % 1.4) - 0.2
                sx = rect.left() + rect.width() * sweep
                sh = QLinearGradient(sx - 45.0, rect.top(), sx + 45.0, rect.top())
                c_none = QColor(255, 255, 255, 0)
                c_glow = QColor(ac.red(), ac.green(), ac.blue(), 110)
                sh.setColorAt(0.0, c_none)
                sh.setColorAt(0.5, c_glow)
                sh.setColorAt(1.0, c_none)
                p.setPen(Qt.NoPen)
                p.setBrush(sh)
                p.drawRect(QRectF(rect.left(), rect.top(), rect.width(), 3.0))

            # Верхний 1px стеклянный блик
            hi = QColor(255, 255, 255, 32)
            p.setPen(QPen(hi, 1.0))
            p.drawLine(int(rect.left() + radius * 0.7), int(rect.top() + 1.0),
                       int(rect.right() - radius * 0.7), int(rect.top() + 1.0))
            p.restore()

            # Светящаяся рамка
            border_c = QColor(ac)
            border_c.setAlpha(175 if self._expanded else 145)
            p.setPen(QPen(border_c, 1.25))
            p.drawPath(path)

            # Питомец «Микро-Ной» в левом слоте бейджа (10x8 оригинальная сетка)
            if self._pet_enabled and getattr(self, "_use_pet_glyph", False) and self._badge_lbl.text() == "":
                pet_col_hex, grid = build_pet_grid(self._pet_state, self._pet_frame)
                bg_geo = self._badge_lbl.geometry()
                px_sz = 2.0
                ox = bg_geo.center().x() - (len(grid[0]) * px_sz) * 0.5
                oy = bg_geo.center().y() - (len(grid) * px_sz) * 0.5
                c_body = QColor(pet_col_hex)
                c_eye = QColor("#F8FAFC")
                c_acc = QColor("#FBBF24" if self._pet_state != "error" else "#F87171")
                p.setPen(Qt.NoPen)
                for ry, row_s in enumerate(grid):
                    for rx, ch in enumerate(row_s):
                        if ch == ".":
                            continue
                        p.setBrush(c_eye if ch == "E" else (c_acc if ch == "!" else c_body))
                        p.drawRect(QRectF(ox + rx * px_sz, oy + ry * px_sz, px_sz, px_sz))

            # Живой индикатор приватности (микрофон / камера) у бейджа
            if self._privacy_mic or self._privacy_cam:
                bg_geo = self._badge_lbl.geometry()
                pulse = 0.5 + 0.5 * math.sin(self._wave_phase * 1.1)
                dot_c = QColor("#10B981" if self._privacy_mic else "#F59E0B")
                dot_c.setAlpha(int(175 + 75 * pulse))
                p.setPen(Qt.NoPen)
                p.setBrush(dot_c)
                p.drawEllipse(QRectF(bg_geo.right() - 4.0, bg_geo.top() - 1.0, 5.5, 5.5))

            # Живое кольцо прогресса Pomodoro / Таймера вокруг бейджа
            if self._pomo_progress > 0.0:
                bg_geo = self._badge_lbl.geometry()
                ring_rect = QRectF(bg_geo).adjusted(-2.5, -2.5, 2.5, 2.5)
                ring_col = QColor(ac)
                ring_col.setAlpha(235)
                p.setPen(QPen(ring_col, 2.0, Qt.SolidLine, Qt.RoundCap))
                span = int(-round(min(1.0, self._pomo_progress) * 360 * 16))
                p.drawArc(ring_rect, 90 * 16, span)

                bar_w = max(8.0, (rect.width() - 36.0) * min(1.0, self._pomo_progress))
                bar_rect = QRectF(rect.left() + 18.0, rect.bottom() - 4.0, bar_w, 2.6)
                p.setPen(Qt.NoPen)
                p.setBrush(ring_col)
                p.drawRoundedRect(bar_rect, 1.3, 1.3)
            elif self._proactive_beacon:
                bg_geo = self._badge_lbl.geometry()
                pulse = 0.5 + 0.5 * math.sin(self._wave_phase * 0.9)
                ring_rect = QRectF(bg_geo).adjusted(-2.0 - pulse * 1.6, -2.0 - pulse * 1.6, 2.0 + pulse * 1.6, 2.0 + pulse * 1.6)
                ring_col = QColor(ac)
                ring_col.setAlpha(int(120 + 120 * pulse))
                p.setPen(QPen(ring_col, 1.8))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(ring_rect)

            # 4-полосный живой аудио-эквалайзер (при речи, слушании или музыке)
            if self._audio_bars_on and self._eq_spacer.isVisible():
                eq_g = self._eq_spacer.geometry()
                lvl = max(0.32, min(1.0, self._audio_level))
                bar_w = 2.5
                gap = 4.5
                x0 = eq_g.left() + 3.0
                cy = eq_g.center().y() + 0.5
                p.setPen(Qt.NoPen)
                for bi in range(4):
                    amp = 0.42 + 0.58 * abs(math.sin(self._wave_phase * 1.45 + bi * 1.15))
                    bh = max(3.5, eq_g.height() * 0.78 * lvl * amp)
                    bc = QColor("#FFFFFF" if bi in (1, 2) else ac.name())
                    bc.setAlpha(225)
                    p.setBrush(bc)
                    p.drawRoundedRect(QRectF(x0 + bi * gap, cy - bh * 0.5, bar_w, bh), 1.2, 1.2)

    return _NoahIslandWidget(parent)
