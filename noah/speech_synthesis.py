"""Улучшенный синтез речи для Ноя — интонация, паузы и ударения.

v0.30.8 «Честный конвейер»: TTS НЕ понимает ни SSML-теги
(<emphasis>, <pitch>), ни маркеры [pause=100] — они раньше либо
выпадали из речи, либо читались вслух по буквам («пауза сто»).
Теперь все улучшения делаются ЖИВОЙ ПУНКТУАЦИЕЙ (запятые и точки —
естественные паузы), а живость даёт сам движок с исправленной
просодией (см. noah/voice_engine.py) и noah/voice_human.py.

Функции сохраняют прежние имена и сигнатуры — все вызовы в проекте
работают как раньше, но отдают безопасный для синтеза текст.
v0.36.4: рот один — Blue TTS v3; правило «только живой текст с обычной
пунктуацией» остаётся тем же.
"""

import re

from noah.voice_human import ensure_one_language, humanize_punctuation


def normalize_typography_for_speech(text: str) -> str:
    """Типографские символы → живая пунктуация для TTS.

    — (тире), … (многоточие), « » (кавычки), → (стрелка) и прочие
    значки синтезатор не озвучивает — превращаем их в запятые и пробелы:
    запятая = короткая дыхательная пауза, как в человеческой речи.
    """
    if not text:
        return text
    return humanize_punctuation(text)


def add_pauses(text: str) -> str:
    """Паузы через пунктуацию: гарантируем пробел после знаков — так G2P
    получает раздельные токены — синтезатор делает естественные паузы.

    Маркеры [pause=NN] больше НЕ ставятся: синтезатор читал их вслух.
    """
    if not text:
        return text
    t = str(text)
    t = re.sub(r"\s*,\s*", ", ", t)
    t = re.sub(r"\s*([.!?])\s*", r"\1 ", t)
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


def add_emphasis(text: str) -> str:
    """Ударения важных слов.

    v0.30.8: SSML <emphasis> синтез не понимает — функция оставлена для
    совместимости и больше ничего не вставляет. Реальные ударения ставит
    noah/accents.py (знак «+», который с v0.30.8 понимает встроенный G2P)
    и словарь voice.accents в config.json.
    """
    return text


def add_pitch_tone(text: str) -> str:
    """Интонация вопросов.

    v0.30.8: SSML <pitch> синтез не понимает — функция оставлена для
    совместимости и больше ничего не вставляет. Интонацию ведёт сам
    синтез через стиль-вектор (исправлен в voice_engine.py: строка
    стиля теперь соответствует длине фразы).
    """
    return text


def enhance_speech(text: str) -> str:
    """Основная функция улучшения речи — комбинирует все элементы.

    Порядок: типографика → паузы. Возвращает текст БЕЗ маркеров и
    тегов — только живой текст, который синтезатор озвучивает целиком.
    """
    if not text or not isinstance(text, str):
        return text
    t = normalize_typography_for_speech(text.strip())
    t = ensure_one_language(t, "ru")
    t = add_pauses(t)
    t = add_emphasis(t)
    t = add_pitch_tone(t)
    return t


def format_weather_response(text: str) -> str:
    """Форматирует ответ о погоде без лишних пояснений, но сохраняя температуру."""

    if not text or not isinstance(text, str):
        return text

    # Убираем источники и основные пояснения
    result = text.strip()

    # Удаляем стандартные пояснения
    patterns_to_remove = [
        r'Погода в .*?:',
        r'Текущая погода.*?:',
        r'Прогноз на .*?:'
    ]

    for pattern in patterns_to_remove:
        result = re.sub(pattern, '', result, flags=re.IGNORECASE)

    # Убираем "источник: wttr.in" и другие пояснения
    result = re.sub(r'(источник|по умолчанию|бесплатный|без ключей).*', '', result, flags=re.IGNORECASE)

    # Убираем лишние строки с источниками в скобках
    result = re.sub(r'\([^)]*wttr\.in[^)]*\)', '', result, flags=re.IGNORECASE)

    # Убираем "в запросе ушло только название города"
    result = re.sub(r'в запросе ушло только название города', '', result, flags=re.IGNORECASE)

    # Оставляем температуру и основную информацию о погоде
    result = re.sub(r'ощущается как \d+(?:\.\d+)?(?:\s*°C|\s*градус[аоы])', '', result, flags=re.IGNORECASE)
    result = re.sub(r'влажность \d+%\.?', '', result, flags=re.IGNORECASE)

    # °C → «градусов», м/с → «метров в секунду» — TTS
    # нормально произносит только слова, не символы и единицы измерения
    result = re.sub(r'(\d+(?:\.\d+)?)\s*°C', r'\1 градусов', result, flags=re.IGNORECASE)
    result = re.sub(r'(\d+(?:\.\d+)?)\s*м/с', r'\1 метров в секунду', result, flags=re.IGNORECASE)
    # Очищаем от лишних пробелов и запятых
    result = re.sub(r'\s+', ' ', result).strip()

    # Убираем возможные лишние запятые и точки в начале/конце
    result = re.sub(r'^,\s*', '', result)   # запятая в начале
    result = re.sub(r',\s*$', '', result)   # запятая в конце

    # Убираем осиротевшие знаки препинания после удаления фраз
    result = re.sub(r'\s*,\s*-\s*,', ',', result)   # ", - ," → ","
    result = re.sub(r'\s*,\s*-\s*$', '', result)    # ", -" в конце
    result = re.sub(r'^\s*-\s*[,]?', '', result)    # "- ," в начале
    result = re.sub(r' {2,}', ' ', result).strip()

    return result if result else text  # Возвращаем исходный, если пусто


def add_speech_features(text: str) -> str:
    """Добавляет все функции синтеза речи (совместимость со старыми вызовами)."""

    if not text or not isinstance(text, str):
        return text

    # Сначала форматируем погоду
    processed_text = format_weather_response(text)

    # Затем добавляем человеческие элементы
    enhanced = enhance_speech(processed_text)

    return enhanced


# Тестирование функций
if __name__ == "__main__":
    test_texts = [
        "Привет, как дела?",
        "Сегодня хорошая погода. Погода в Москве 25 градусов.",
        "Посмотри на экран и скажи что ты видишь.",
        "Важно сделать это сейчас, потому что это очень важно.",
        "Нужен Wi-Fi — пароль в Windows…",
    ]

    for text in test_texts:
        print(f"Исходный: {text}")
        print(f"Улучшенный: {add_speech_features(text)}")
        print("-" * 50)
