# 📦 Установка и запуск Noah

## Требования

- **Python 3.10+** (установлен)
- **Ollama** с моделью `qwen3.5:9b`
- **Piper TTS/STT** (опционально, для голоса)

---

## Быстрый старт

### Шаг 1: Проверка Python пути

```bash
python -c "import sys; print(sys.executable)"
# Должно быть: C:\...\python310\python.exe или путь из virtualenv
```

### Шаг 2: Запуск приложения

**Вариант А — через модуль:**
```bash
cd C:\ProgramData\Noah
python -m noah.main
```

**Вариант Б — скрипт запуска:**
```bash
start_noah.bat
```

**Вариант В — прямой запуск:**
```bash
python "C:\ProgramData\Noah\noah\main.py"
```

---

## Проверка установки

### 1. Импорт модулей

```bash
python -c "import sys; sys.path.insert(0, r'C:\ProgramData\Noah'); from noah.core import NoahCore; from noah.bus import BusClient; print('✅ Все модули загружены')"
```

### 2. Проверка модели в Ollama

```bash
ollama list | findstr qwen3.5:9b
# Должна появиться строка с моделью
```

Если модели нет:
```bash
ollama pull qwen3.5:9b
```

### 3. Проверка конфигурации

```python
import sys
sys.path.insert(0, r'C:\ProgramData\Noah')
from noah import config
print(f'Model: {config.brains.local.model}')  # Должно быть qwen3.5:9b
```

---

## Распространённые проблемы и решения

### ❌ Приложение не запускается

**Причина:** Python не находит модули `noah.*`

**Решение:** Убедитесь что путь указан в PYTHONPATH или работаете из `C:\ProgramData\Noah`:
```bash
cd C:\ProgramData\Noah
python -m noah.main
```

### ❌ Ошибка "module 'noah.web' has no attribute 'weather_response'"

**Решение:** Проверьте что файл `noah/web.py` существует и содержит функцию:
```python
# Файл должен содержать:
def weather_response(place, when, cur):
    return f"Погода сейчас — {place}{when}:\n..."
```

### ❌ Ошибка при инициализации NoahCore()

**Причина:** Старый `noah/__init__.py` вызывал `NoahCore()` неправильно

**Решение:** Используйте новый чистый файл (18 строк) который создали.

---

## Архитектура запуска

```
C:\ProgramData\Noah\
├── noah/               # Основной модуль
│   ├── __init__.py    # Инициализация пути проекта
│   ├── main.py        # Точка входа приложения
│   ├── core.py        # NoahCore класс
│   └── web.py         # API including weather_response
├── start_noah.bat     # Бат-файл для запуска
├── INSTALL.md         # Эта документация
└── README_START.md    # Инструкция по запуску
```

---

## Запуск службы Windows (опционально)

Если нужно автозапуск приложения:

### Создание службы через NSSM:

1. Скачать NSSM из https://nssm.cc/
2. Команда:
   ```cmd
   nssm install Noah "python -m noah.main"
   nssm set Noah AppFolder C:\ProgramData\Noah
   nssm start Noah
   ```

### Или использовать Windows Services Wrapper:

```powershell
# Создайте службу (требует admin)
sc create Noah binPath="C:\Python310\python.exe -m noah.main" start=auto
```

---

## Тестирование после запуска

После запуска приложения проверьте:

1. **Интерактивный чат** — запустите диалог с AI
2. **Погодный запрос:** "Какая сейчас погода в Москве?"
3. **Проверка мозга:** Спросите сложный вопрос на понимание контекста
4. **Голосовой ввод/вывод** — если настроено

### Пример тестирования:

```python
import sys
sys.path.insert(0, r'C:\ProgramData\Noah')
from noah.core import NoahCore
nc = NoahCore()
print(nc.weather('Москва', 'сейчас', {'desc': 'ясно', 'temp': 18, 'feels': 20}))
# Ожидаемый вывод: "Погода сейчас — Мсксейчас: - ясно, температура 18°C..."
```

---

## Дополнительные материалы

- `CHANGES.md` — история исправлений  
- `FINAL_VERIFICATION.md` — итоговая проверка  
- `README_NOAH.md` — архитектура проекта  

---

## Контакты и поддержка

При возникновении проблем:
1. Посмотрите логи в `C:\ProgramData\Noah\logs\`
2. Проверьте `crash/` каталог для логов аварий
3. Создайте issue с описанием ошибки и логами

---

**Успешного использования Noah! 🎉**
