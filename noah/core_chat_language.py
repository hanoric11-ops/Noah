"""Language guards and lightweight conversational replies for chat."""
from __future__ import annotations

import re
from typing import Any, Callable


CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]+")


def user_asked_cjk(user_text: str) -> bool:
    """True when the user explicitly requested a Chinese, Japanese, or Korean reply."""
    q_low = str(user_text or "").lower().replace("ё", "е")
    return any(k in q_low for k in (
        "китайск", "японск", "корейск", "иероглиф",
        "chinese", "japanese", "korean", "kanji", "hanzi",
    ))


def needs_russian_retry(
    reply: str,
    user_text: str,
    want_lang: str = "ru",
    *,
    cjk_regex: Any = None,
    user_asked_cjk_fn: Callable[[str], bool] | None = None,
    regex_module: Any = re,
) -> bool:
    """Detect a CJK or English-only answer where the requested mode is Russian."""
    if str(want_lang or "ru").lower() != "ru":
        return False
    s = str(reply or "").strip()
    if not s:
        return False
    q = str(user_text or "")
    q_low = q.lower().replace("ё", "е")
    active_cjk_regex = cjk_regex if cjk_regex is not None else CJK_RE
    if active_cjk_regex.search(s):
        asked_cjk = user_asked_cjk_fn or user_asked_cjk
        return not asked_cjk(q)
    # Keep an explicitly requested translation or non-Russian response intact.
    if any(k in q_low for k in (
        "на английск", "по-английски", "in english",
        "на немецк", "по-немецки", "in german",
        "на французск", "по-французски", "in french",
        "на испанск", "по-испански", "in spanish",
        "на итальянск", "по-итальянски", "in italian",
        "на китайск", "по-китайски", "in chinese",
        "на японск", "по-японски", "in japanese",
        "на корейск", "по-корейски", "in korean",
        "на латын", "translate", "переведи", "перевод",
    )):
        return False
    # Do not retry when the user wrote the whole query in Latin characters.
    q_cyr = len(regex_module.findall(r"[а-яА-ЯёЁ]", q))
    q_lat = len(regex_module.findall(r"[A-Za-z]", q))
    if q_cyr == 0 and q_lat >= 4:
        return False
    # Ignore fenced and inline code: programming-language syntax stays as written.
    s_plain = regex_module.sub(r"```[\s\S]*?```|`[^`\n]+`", " ", s)
    cyr = len(regex_module.findall(r"[а-яА-ЯёЁ]", s_plain))
    lat = len(regex_module.findall(r"[A-Za-z]", s_plain))
    return cyr < 8 and lat >= 20


def quick_reply(
    text: str,
    has_prev_assistant: bool = False,
    *,
    regex_module: Any = re,
) -> str | None:
    """Answer simple greetings and confirmations without calling the model."""
    raw = (text or "").strip().lower().replace("ё", "е")
    if not raw:
        return None
    t = regex_module.sub(r"[,!?;:—–\-.\"'«»]+", " ", raw)
    t = regex_module.sub(r"\s+", " ", t).strip()
    if not t:
        return None
    # Greeting + "how are you?"
    if t in ("привет как дела", "привет нои как дела", "привет ной как дела", "привет как ты",
             "здравствуй как дела", "здравствуйте как дела",
             "хай как дела", "приветствую как дела"):
        return "Привет! Всё отлично, готов помочь. Что сделаем?"
    # Greeting
    if t in ("привет", "привет нои", "привет ной", "здравствуй", "здравствуй нои", "здравствуй ной",
             "здравствуйте", "хай", "хей", "приветствую",
             "добрый день", "добрый вечер", "доброе утро",
             "доброго утра", "доброго дня", "доброго вечера"):
        return "Привет! Я Ной — готов помочь: задайте вопрос, попросите вспомнить что-либо или выполнить действие."
    # Thanks
    if t in ("спасибо", "спасибо большое", "благодарствую"):
        return "Всегда пожалуйста! Если что-то ещё понадобится — обращайтесь."
    # Reactions in the middle of a conversation should reach the model.
    if t in ("хорошо", "хорош", "отлично", "great", "супер", "класс"):
        if has_prev_assistant:
            return None
        return "Всегда пожалуйста! Если что-то ещё понадобится — обращайтесь."
    # Farewells
    if t in ("пока", "до свидания", "до встречи", "бай", "увидимся"):
        return "До встречи! Я здесь, когда понадоблюсь."
    # Short questions about status
    if t in ("как дела", "как ты", "как сам", "что нового", "что происходит"):
        return "Всё в порядке — готов к работе. Задайте вопрос или попросите что-то сделать."
    if t in ("что умеешь", "какие функции", "что ты умеешь"):
        return "Я могу разговаривать, запоминать, напоминать, искать информацию, управлять программами и файлами — спросите, что вам нужно."
    if t in ("как тебя зовут", "кто ты"):
        return "Я Ной — личный ИИ-помощник, работающий локально на вашем компьютере."
    # In an active turn short replies answer the previous assistant message.
    if has_prev_assistant:
        return None
    if t in ("да", "ок", "окей", "верно", "так", "ага", "угу"):
        return "Понял."
    if t in ("нет", "нет не нужно", "не надо"):
        return "Хорошо, как вы пожелаете."
    return None
