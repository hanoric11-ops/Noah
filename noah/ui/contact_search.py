"""Local contact-book filtering, including loosely formatted phone numbers."""
import re
import unicodedata

from noah.ui.settings_search import catalog_search_text


def _digits(text: str) -> str:
    return "".join(str(unicodedata.decimal(char)) for char in text if char.isdecimal())


def filter_contacts(items: list[dict], query: str, *, newest: bool = False) -> list[dict]:
    folded = catalog_search_text(query.strip())
    number = _digits(folded) if re.fullmatch(r"[\d\s+().-]+", folded) else ""
    terms = folded.split()
    def matches_term(term: str, fields: list[str], phone: str) -> bool:
        return any(term in field for field in fields) or (term.isdecimal() and _digits(term) in phone)

    matches = []
    for item in items:
        fields = [catalog_search_text(str(item.get(key) or "")) for key in ("name", "phone", "email", "note")]
        phone = _digits(fields[1])
        if not terms or (number and number in phone) or all(
            matches_term(term, fields, phone) for term in terms
        ):
            matches.append(item)
    return sorted(matches, key=(lambda item: int(item.get("id") or 0)), reverse=True) if newest else sorted(
        matches, key=lambda item: catalog_search_text(str(item.get("name") or "")))
