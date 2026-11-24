# Аудит проекта Noah — сборка v0.29.1 (24.11.2026)

Автоматический аудит noah_audit.py (только чтение): компиляция, импорты,
ресурсы, мусор, дубликаты, секреты. Папка пакета: 27 файлов, 14 python.

Примечание: пункты 2 и 3 — НЕ ошибки кода, а особенности сборки:
«битые импорты» — необязательные библиотеки (sounddevice, faster_whisper,
PySide6), которые ставятся на ПК отдельно и импортируются лениво с
try/except; «отсутствующие ресурсы» — модели Пайпера и база памяти,
создаваемые/скачиваемые при первом запуске.

## 1. Синтаксические ошибки (0)
Эти файлы не скомпилируются — критично, чинить первыми.
Проблем не найдено.

## 2. Битые импорты (нет ни в проекте, ни среди установленных пакетов) (11)

- check_voice.py:101: import faster_whisper
- check_voice.py:186: import sounddevice
- check_voice.py:210: import sounddevice
- check_voice.py:338: import faster_whisper
- noah/wake.py:150: import sounddevice
- noah/wake.py:259: import sounddevice
- noah/wake.py:253: import sounddevice
- noah/voice_engine.py:65: import faster_whisper
- noah/ui/voice_diag.py:28: from PySide6.QtCore import ...
- noah/ui/voice_diag.py:29: from PySide6.QtWidgets import ...
- noah/ui/voice_diag.py:74: import sounddevice

## 3. Отсутствующие ресурсы (пути из кода/конфигов, которых нет на диске) (5)
Проверить: файл нужен для работы ИИ или путь изменился.

- noah/config.py: "data/memory.db"
- noah/voice_engine.py: "ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx"
- noah/voice_engine.py: "ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx"
- noah/voice_engine.py: "ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium.onnx"
- noah/voice_engine.py: "ru/ru_RU/denis/medium/ru_RU-denis-medium.onnx"

## 4. Мусорные файлы (бэкапы/копии/временные) (0)
Скрипт ничего не удаляет: решение о удалении — за владельцем.
Проблем не найдено.

## 5. Пустые файлы (0 байт) (0)
Проблем не найдено.

## 6. Дубликаты по содержимому (sha256) (0)
Оставить один экземпляр, остальные — кандидаты на удаление.
Проблем не найдено.

## 7. Модули без импортеров и без __main__ (кандидаты в мёртвые) (0)
Проверить вручную перед удалением: могут запускаться извне.
Проблем не найдено.

## 8. Секреты, зашитые в коде (0)
Перенести в переменные окружения.
Проблем не найдено.

## 9. Хардкод лимитов вне config.yaml (0)
Инвариант 7: все пороги читаются из YAML.
Проблем не найдено.

## 10. except с pass/continue (риск обхода fail-closed) (9)
Инвариант 1: исключение в цепочке решения = BLOCK.

- noah/config.py
- noah/core.py
- noah/tasks.py
- noah/ui/voice_diag.py
- noah/mind/memory.py
- noah/mind/modules.py
- noah/mind/evolution.py
- noah/mind/selftest.py
- noah/mind/__init__.py

## 11. Вызовы брокера вне исполнителя/адаптера (0)
Инвариант 5: единственная точка ордера.
Проблем не найдено.

## Точки входа (__main__): 3

- check_voice
- noah.core
- noah.mind.selftest
