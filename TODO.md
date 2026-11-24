# План восстановления Noah v0.26.1

## Состояние (на 2026-11-21)
- Branch: main
- Последние изменения: удалены check_voice.py и noah/voicebox.py
- Изменённые файлы: config.json, data/*.db, noah/**/*.py
- Задача: запустить через exe

## Этап 0: Предварительные проверки
### Шаг 0.1
**Восстановить удалённые файлы из git**
`powershell
git checkout HEAD -- check_voice.py noah/voicebox.py
`
**Проверить статус изменений**
`powershell
git status --short
Test-Path check_voice.py; Test-Path noah/voicebox.py
`

### Шаг 0.2
**Восстановить VERSION.txt и README.md из HEAD**
`powershell
git checkout HEAD -- VERSION.txt README.md
Test-Path VERSION.txt; Test-Path README.md
Get-Content VERSION.txt | Select-Object -First 3
`

### Шаг 0.3
**Проверить зависимости в config.json**
`powershell
# Проверить, что все пакеты из config.json установлены:
python -c "import json; c=json.load(open('config.json')); print(c.get('packages',{}))"
pip list | Select-String -Pattern "(pyside6|ollama|silero|piper)"
`

## Этап 1: Запуск тестирования (Python)

### Шаг 1.1
**Тестирование базовых модулей**
`powershell
# Простой импорт noah.core
python -c "from noah import core; print('core OK')"
# Тест UI panel
python noah/ui/panel.py
`

### Шаг 1.2
**Тестирование Ollama brains**
`powershell
python noah/brains/ollama_local.py & Start-Sleep -Seconds 5
`

### Шаг 1.3
**Тестирование voice (STT/TTS)**
`powershell
# Проверить STT через gigaam или Silero:
python noah/stt_gigaam.py
# Проверить TTS:
python noah/speech_synthesis.py
`

### Шаг 1.4
**Полный тест run_noah.py**
`powershell
python run_noah.py --dry-run
`

## Этап 2: Исправление конфигурации (если нужны правки)

### Шаг 2.1
**Проверить данные в data/*.db**
`powershell
# SQLite3 для проверки целостности БД
python -c "import sqlite3; conn=sqlite3.connect('data/selfdev_heartbeat.json'); print(conn)"
# Или проверить через noah/config.py
python -c "from noah import config; print(config.data_dir)"
`

### Шаг 2.2
**Восстановить data если повреждены**
`powershell
# Если БД повреждена, восстановить из бэкапа:
Copy-Item "backups\noah_backup_v0.26.1_update_20261110_0153.zip" -Destination "." -Force
python -c "import zipfile; zipfile.ZipFile('noah_backup_v0.26.1_update_20261110_0153.zip','r').extractall('.')"
`

## Этап 3: Подготовка для конвертации в exe (PyInstaller)

### Шаг 3.1
**Создать spec.py файл**
`powershell
pyinstaller --name="Noah" --onedir --hidden-import="noah.core" spec.py
# Или использовать PySide6 с включением PyQt6:
pyinstaller --name="Noah.exe" 
    --windowed 
    --add-data "noah;noah" 
    --datas "config.json,data" 
    --spec-exclude-errors=warning 
    noah/main.py
`

### Шаг 3.2
**Собрать exe файл**
`powershell
pyinstaller.spec --distpath dist/
# Проверить результат:
Test-Path "dist\Noah.exe"
Get-ChildItem "dist\Noah.exe"
`

## Этап 4: Портирование на C++ (долгосрочная цель)

### Шаг 4.1
**Выбор стека для C++ версии**
- UI: Qt6 C++/QML
- STT: WebRTC-VAD + Kaldi/K2 или Silero (C++)
- TTS: Piper C++, VITS C++
- Brain: llama-cpp-python > llama.cpp C++
- WebSocket шина: async-rpc

### Шаг 4.2
**Создать архитектуру C++ проекта**
`
noah-cpp/
+-- src/
¦   +-- core/          # Ядро (websocket handler, state machine)
¦   +-- ui/             # Qt6 UI/QML
¦   +-- voice/          # STT/TTS компоненты
¦   +-- brain/          # LLM inference через llama.cpp
¦   L-- filesystem/     # Мониторинг файлов, автовизуализация
+-- include/            # Header файлы
+-- cmake/              # CMakeLists.txt
+-- deps/               # Зависимости (llama-cpp, piper)
L-- tests/
`

### Шаг 4.3
**План конвертации модулей по приоритету**
1. **core.py > core.h/cpp**: WebSocket шина, state machine (высокий приоритет)
2. **voice.py > voice.h/cpp**: STT Silero + TTS Piper (C++ bindings уже есть)
3. **brain/ollama_local.py > brain.h/cpp**: llama.cpp C++ API
4. **ui/panel.py > panel.ui**: Qt6 QML UI

### Шаг 4.4
**Интеграционные тесты для C++**
- Unit тесты на каждую компоненту
- Integration test: полный цикл (файл > STT > LLM > TTS > UI)

## Этап 5: Документация и релиз

### Шаг 5.1
**Создать CHANGELOG.md**
### Шаг 5.2
**Подготовить релиз пакетов PyPI/npm/gitlab**

## Итоговый чек-лист запуска exe

[ ] Шаг 0.1: git checkout удалённых файлов (check_voice.py, voicebox.py)
[ ] Шаг 0.2: git restore VERSION.txt README.md
[ ] Шаг 0.3: pip check + тест импорта noah.core
[ ] Шаг 1.1-1.4: Все тесты Python проходят без ошибок
[ ] Шаг 2.x: data/*.db целые (или восстановлены из бэкапа)
[ ] Шаг 3.x: PyInstaller.spec создан, exe собран в dist/Noah.exe
[ ] Шаг 3.x: exe запускается на чистой машине и работает

## Приоритет сейчас: выполнить шаги Этапа 0-3 для запуска Python exe.
