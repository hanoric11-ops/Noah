# Noah — Ассистент с голосовым интерфейсом

## Что такое Noah?

Noah — это модульная система искусственного интеллекта с голосовым интерфейсом, работающая локально на базе LlamaCpp и Ollama API.

## Архитектура

```
noah/
├── __init__.py       # Основной модуль системы
├── config.json       # Конфигурация моделей и сервисов
├── core.py           # Ядро системы (NoahCore)
├── web.py            # HTTP API (включая weather_response)
├── bus.py            # WebSocket message bus (BusClient)
├── brains/           # Модули AI: llamacpp, ollama_local, openai_cloud
├── ui/               # Графический интерфейс
├── actions/          # Действия (clip, reminders, vision, etc.)
└── ...other modules...
```

## Конфигурация

### Базовая конфигурация (config.json)

```json
{
    "brains": {
        "local": {
            "enabled": true,
            "provider": "llamacpp",
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen3.5:9b"
        }
    },
    "voice": {
        "stt_engine": "gigaam",  # GigaAM-v3 int8
        "tts_engine": "piper"
    }
}
```

## Основные компоненты

### NoahCore (core.py)

Основной класс для взаимодействия с системой:

```python
from noah.core import NoahCore

noah = NoahCore()
weather = noah.weather('Москва', 'сейчас', data)
# weather использует исправленную функцию из web.py
```

### BusClient (bus.py)

WebSocket message bus для межмодульной коммуникации:

```python
from noah.bus import BusClient

bus = BusClient()
await bus.connect()
```

### Модули мозга (brains/)

- **llamacpp.py** — локальный inference через llama.cpp
- **ollama_local.py** — интеграция с Ollama API
- **openai_cloud.py** — облачный OpenAI интерфейс

## Исправления (см. CHANGES.md)

См. файл `CHANGES.md` для подробной информации о последних исправлениях:
- Убраны технические метаданные из ответов погоды
- Заменена модель мозга на доступную `qwen3.5:9b`
- Исправлены импорты модулей (BusClient, NoahCore)

## Тестирование

### Финальная проверка

```python
import sys
sys.path.insert(0, r'C:\ProgramData\Noah')
from noah.core import NoahCore
from noah.bus import BusClient
from noah import config

# Проверка импортов
nc = NoahCore()
print(f'NoahCore: {nc.name}')
print(f'Model: {config.brains.local.model}')

# Тест погоды
result = nc.weather('Москва', 'сейчас', {
    'desc': 'ясно', 'temp': 18, 'feels': 20, 
    'hum': 50, 'wind': 'умеренный'
})
print(f'Weather response:\n{result}')
```

### Проверка без технической информации

```python
assert 'Open-Meteo' not in result
assert 'API' not in result
```

## Структура проекта

- `noah/` — основной код проекта
- `actions/` — модули действий (clip, vision, reminders, system)
- `brains/` — AI модели и провайдеры
- `ui/` — графический интерфейс
- `config.json` — конфигурация системы

## Тестовые скрипты

Все тестовые файлы находятся внутри проекта:
- `noah/final_verification.py` — финальная проверка исправлений
- `noah/full_test.py` — комплексное тестирование

Никаких временных файлов в домашней директории!
