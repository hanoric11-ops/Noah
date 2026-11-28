"""Улучшенный синтез речи для Ноя - добавляет интонацию, паузы и ударения.

Этот модуль улучшает человеческую речь с помощью:
- Пausation (пауз)
- Интонации
- Ударений 
- Стилистических элементов

Форматы фраз:
- Паузы: [pause=100] - пауза в миллисекундах
- Интонация: <pitch rate="90">текст</pitch> - изменение высоты и темпа
- Ударения: <emphasis level="strong">текст</emphasis> - выделение

Смешивание стилей для более человеческого звучания.
"""

import re


def normalize_typography_for_speech(text: str) -> str:
    """Типографские символы → паузы и логическая структура для TTS.

    Kokoro не умеет озвучивать —, «», …, ·, →. Вместо того чтобы
    пропускать их или читать weird — превращаем в паузы, как делает человек
    в речи: пауза = логическое разделение, долгая пауза = раздумье.
    """
    if not text:
        return text
    t = text

    # « » — кавычки: легкая пауза вокруг цитаты (логическое разделение)
    t = t.replace('«', '[pause=80]').replace('»', '[pause=80]')

    # … (многоточие) — долгая пауза: раздумье, неуверенность
    t = t.replace('…', '[pause=350]')
    # то же для три точки «...»
    t = re.sub(r'\.{3,}', '[pause=350]', t)

    # — (тире em-dash) — логическая пауза: разделение частей высказывания
    t = t.replace('—', '[pause=150]')
    # – (en-dash) — более короткая пауза
    t = t.replace('–', '[pause=100]')

    # · (межусловие) — короткая пауза
    t = t.replace('·', '[pause=100]')

    # → (стрелка) — пауза + логическое разделение (как «то есть»/«и»)
    t = t.replace('→', '[pause=200]')

    # ⚠ и т.п. технические — превращаем в короткую паузу
    t = re.sub(r'[⚠❗❤★☆●○▲△▼▽■□⬛⬜⚡]', '[pause=120]', t)

    # °C — температура: число + «градусов» (Kokoro не прочитает °)
    t = re.sub(r'(\d+(?:\.\d+)?)\s*°\s*C', r'\1 градусов', t, flags=re.IGNORECASE)
    # м/с — скорость: число + «метров в секунду»
    t = re.sub(r'(\d+(?:\.\d+)?)\s*м/с', r'\1 метров в секунду', t, flags=re.IGNORECASE)

    return t


def add_pauses(text: str) -> str:
    """Добавляет паузы в текст для более естественного звучания."""
    
    # Упрощаем логику пауз - меньше пауз, более естественные
    result = text
    
    # Добавляем паузу после запятой (но не слишком часто)
    result = re.sub(r',\s*(?![^,]*,[^,]*,) ', ', [pause=100] ', result)
    
    # Добавляем паузу перед знаками препинания в конце предложений
    result = re.sub(r'([.!?]+)\s*', r'\1[pause=200] ', result)
    
    return result


def add_emphasis(text: str) -> str:
    """Добавляет ударения в важные слова."""
    # Упрощаем список слов для ударений - только самые необходимые
    emphasis_words = [
        'важно', 'особенно', 'нужно', 'сейчас', 
        'просто', 'очень', 'много', 'мало',
        'только', 'все', 'никогда', 'всегда',
        'пожалуйста', 'спасибо', 'хорошо', 'отлично'
    ]
    
    result = text
    for word in emphasis_words:
        # Ищем слово с границами (только полные слова)
        pattern = r'\b(' + re.escape(word) + r')\b'
        if re.search(pattern, result, re.IGNORECASE):
            result = re.sub(
                pattern,
                f'<emphasis level="strong">\\1</emphasis>',
                result,
                flags=re.IGNORECASE
            )
    
    return result


def add_pitch_tone(text: str) -> str:
    """Добавляет интонацию для более живого звучания."""
    # Упрощаем интонации - только самые важные слова
    phrases = [
        ('как', '105'),
        ('что', '105'), 
        ('почему', '110'),
        ('важно', '112'),
        ('сегодня', '107'),
        ('завтра', '106'),
        ('сейчас', '109')
    ]
    
    result = text
    for phrase, rate in phrases:
        pattern = r'\b(' + re.escape(phrase) + r')\b'
        if re.search(pattern, result, re.IGNORECASE):
            result = re.sub(
                pattern,
                f'<pitch rate="{rate}">\\1</pitch>',
                result,
                flags=re.IGNORECASE
            )
    
    return result


def enhance_speech(text: str) -> str:
    """Основная функция улучшения речи - комбинирует все элементы."""
    
    if not text or not isinstance(text, str):
        return text
    
    # Нормализуем текст
    text = text.strip()
    
    # Сначала типографские символы → паузы (логическое разделение)
    text = normalize_typography_for_speech(text)
    # Добавляем паузы (но не слишком много)
    enhanced_text = add_pauses(text)
    
    # Добавляем ударения  
    enhanced_text = add_emphasis(enhanced_text)
    
    # Добавляем интонацию
    enhanced_text = add_pitch_tone(enhanced_text)
    
    return enhanced_text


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
    # Убираем "ощущается как" и влажность, но сохраняем температуру
    result = re.sub(r'ощущается как \d+(?:\.\d+)?(?:\s*°C|\s*градус[аоы])', '', result, flags=re.IGNORECASE)
    
    # Убираем влажность
    result = re.sub(r'влажность \d+%\.?', '', result, flags=re.IGNORECASE)

    # v0.26.2: °C → «градусов», м/с → «метров в секунду» — TTS (Kokoro)
    # нормально произносит только слова, не символы и единицы измерения
    result = re.sub(r'(\d+(?:\.\d+)?)\s*°C', r'\1 градусов', result, flags=re.IGNORECASE)
    result = re.sub(r'(\d+(?:\.\d+)?)\s*м/с', r'\1 метров в секунду', result, flags=re.IGNORECASE)    
    # Очищаем от лишних пробелов и запятых
    result = re.sub(r'\s+', ' ', result).strip()
    
    # Убираем возможные лишние запятые и точки в начале/конце
    result = re.sub(r'^,\s*', '', result)  # Убираем запятую в начале
    result = re.sub(r',\s*$', '', result)   # Убираем запятую в конце
    
    # Убираем осиротевшие знаки препинания после удаления фраз
    # (напр., "ощущается как 3°C" удалён, но осталась ", - ,")
    result = re.sub(r'\s*,\s*-\s*,', ',', result)   # ", - ," → ","
    result = re.sub(r'\s*,\s*-\s*$', '', result)     # ", -" в конце
    result = re.sub(r'^\s*-\s*[,]?', '', result)     # "- ," в начале
    result = re.sub(r' {2,}', ' ', result).strip()
    
    return result if result else text  # Возвращаем исходный, если пусто


def add_speech_features(text: str) -> str:
    """Добавляет все возможные функции синтеза речи."""
    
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
        "Важно сделать это сейчас, потому что это очень важно."
    ]
    
    for text in test_texts:
        print(f"Исходный: {text}")
        print(f"Улучшенный: {add_speech_features(text)}")
        print("-" * 50)