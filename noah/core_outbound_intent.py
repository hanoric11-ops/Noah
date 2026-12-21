"""Conservative current-turn gate for messaging and Telegram file tools.

This is not an approval and does not inspect model messages, fetched pages, or
history. Users can rephrase as an explicit command or use a dedicated UI.
"""
from __future__ import annotations

import re
import unicodedata

_SEND = re.compile(
    r"^(?:(?:ной|пожалуйста|please|noah)[,\s:]+)*"
    r"(?:отправь(?:те)?|пошли(?:те)?|перешли(?:те)?|"
    r"send|forward|email)\s+\S"
)
_NEGATED = re.compile(
    r"\b(?:не\s+(?:отправляй\w*|отправь\w*|пересылай\w*|загружай\w*|публикуй\w*)|"
    r"без\s+(?:отправки|загрузки|публикации)|(?:do not|don't|never)\s+(?:send|forward|upload|post)|"
    r"without\s+(?:sending|uploading))\b"
)
_FILE = re.compile(
    r"\b(?:файл\w*|документ\w*|вложени\w*|фото\w*|картинк\w*|изображени\w*|"
    r"скриншот\w*|files?|documents?|attachments?|photos?|images?|screenshots?)\b"
)
_DRAFT = re.compile(r"\b(?:черновик\w*|набросок\w*|draft|пример письма|шаблон письма)\b")
_MESSAGE_CHANNELS = frozenset(('telegram', 'discord', 'gmail', 'mail'))


def outbound_intent_required(name: str, args: dict) -> bool:
    operation = str(args.get('action', '')).strip().lower()
    return (name in _MESSAGE_CHANNELS and operation == 'send') or (
        name == 'telegram' and operation == 'send_file')


def user_requested_outbound(query: str, *, file: bool = False) -> bool:
    text = unicodedata.normalize('NFKC', str(query or '')).casefold().strip()
    if not text or len(text) > 16_000 or _NEGATED.search(text) or _DRAFT.search(text):
        return False
    if not _SEND.match(text):
        return False
    return not file or bool(_FILE.search(text))


_DOWNLOAD = re.compile(
    r"^(?:(?:ной|пожалуйста|please|noah)[,\s:]+)*"
    r"(?:скачай(?:те)?|download|загрузи(?:те)?\s+файл\s+по\s+ссылке|"
    r"сохрани(?:те)?\s+файл\s+по\s+ссылке)\s+\S"
)
_NO_DOWNLOAD = re.compile(
    r"\b(?:не\s+(?:скачивай\w*|скачай\w*|сохраняй\w*)|без\s+скачивания|"
    r"(?:do not|don't|never)\s+download|without\s+downloading)\b"
)


def user_requested_download(query: str) -> bool:
    text = unicodedata.normalize('NFKC', str(query or '')).casefold().strip()
    return bool(text and len(text) <= 16_000 and _DOWNLOAD.match(text) and not _NO_DOWNLOAD.search(text))
