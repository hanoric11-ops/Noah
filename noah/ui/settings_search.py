"""Language-independent matching for the Settings section navigator."""

import re
import unicodedata


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold().replace("ё", "е"))


def settings_match(query: str, *labels: str) -> bool:
    """Match all query words, allowing prefixes and ignoring punctuation."""
    terms = _words(query)
    words = _words(" ".join(labels))
    return bool(terms) and all(any(word.startswith(term) for word in words) for term in terms)
