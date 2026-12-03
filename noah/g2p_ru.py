"""Встроенный русскоязычный G2P (текст → IPA в стандарте BlueV3 / polyg2p).

Работает без внешних зависимостей и выдает фонемный ряд, полностью
совместимый с моделью Blue TTS v3 (`BlueV3-onnx` / `polyg2p`):
  • согласные: r/rʲ (не ɾ), ʂ/ʐ (не ʃ/ʒ), ɫ/lʲ (не ʎ), мягкие с ʲ
    (tʲ, dʲ, kʲ, ɡʲ, nʲ, xʲ — без посторонних ʈ/ɟ/c/ɲ/χ);
  • гласные: ударные a/o/u/e/i/ɨ (не ɑ/ɔ), предударное аканье ɐ,
    заударное ə, безударное иканье ɪ, безударное у/ю → ʊ,
    йотированные (е, ё, ю, я) в начале слова, после гласных и ь/ъ → j;
  • русская фонология: оглушение на конце слова и ассимиляция по
    глухости/звонкости, твёрдые ж/ш/ц, мягкие ч/щ, -ого/-его → v,
    -ться/-тся → ʦːə, клитики (и/в/с/на/не/...) без знака ударения ˈ,
    встроенный словарь ударений + суффиксальная эвристика;
  • поддержка явного ударения «+» (из noah/accents.py и voice.accents)
    и стандартного знака ударения U+0301 перед/после гласной.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

# Символы пауз/пунктуации, гарантированно присутствующие в vocab.json BlueV3
_PUNCT = {
    ".": ".", ",": ",", "!": "!", "?": "?", ";": ";", ":": ":",
    "-": "-", "—": ",", "–": ",", "…": "…",
    "«": '"', "»": '"', "“": '"', "”": '"',
    '"': '"', "'": "'", "(": "(", ")": ")",
}

# Согласные в алфавите BlueV3 / polyg2p: (твёрдый, мягкий)
_CONSONANTS = {
    "б": ("b", "bʲ"),
    "в": ("v", "vʲ"),
    "г": ("ɡ", "ɡʲ"),
    "д": ("d", "dʲ"),
    "ж": ("ʐ", "ʐ"),       # всегда твёрдый
    "з": ("z", "zʲ"),
    "к": ("k", "kʲ"),
    "л": ("ɫ", "lʲ"),
    "м": ("m", "mʲ"),
    "н": ("n", "nʲ"),
    "п": ("p", "pʲ"),
    "р": ("r", "rʲ"),
    "с": ("s", "sʲ"),
    "т": ("t", "tʲ"),
    "ф": ("f", "fʲ"),
    "х": ("x", "xʲ"),
    "ц": ("ʦ", "ʦ"),       # всегда твёрдый
    "ш": ("ʂ", "ʂ"),       # всегда твёрдый
    "щ": ("ɕː", "ɕː"),     # всегда мягкий
    "ч": ("ʧ", "ʧ"),       # всегда мягкий (в BlueV3/polyg2p без ʲ)
}

_ALWAYS_HARD = set("жшц")
_ALWAYS_SOFT = set("чщ")
_SOFT_VOWELS = set("еёюия")
_HARD_VOWELS = set("аоуыэ")
_IOTATED = {"е": "e", "ё": "o", "ю": "u", "я": "a"}
_ALL_VOWELS = set("аеёиоуыэюя")

# Оглушение / озвончение шумных
_DEVOICE = {"б": "п", "в": "ф", "г": "к", "д": "т", "ж": "ш", "з": "с"}
_VOICE = {"п": "б", "ф": "в", "к": "г", "т": "д", "ш": "ж", "с": "з"}
_VOICELESS = set("пфктшсхцчщ")
# Для озвончения перед звонким (сонорные и 'в' не озвончают предыдущий глухой)
_VOICED_OBSTRUENTS = set("бгджз")

# Ударные гласные в IPA BlueV3
_VOWEL_STRESSED = {
    "а": "a", "о": "o", "у": "u", "э": "e",
    "и": "i", "е": "e", "я": "a", "ё": "o",
    "ю": "u", "ы": "ɨ",
}

# Клитики (служебные односложные/безударные слова — без ударения ˈ)
_CLITICS = {
    "и", "а", "но", "да", "в", "во", "с", "со", "к", "ко", "о", "об", "обо",
    "у", "на", "по", "за", "до", "от", "ото", "из", "изо", "под", "подо",
    "над", "надо", "при", "про", "для", "без", "не", "ни", "бы", "ли", "же",
    "б", "ль", "ж", "ну", "вон", "вот", "уж", "ведь",
}

# Короткие слова на -ого/-его, где «г» НЕ переходит в «в»
_OGO_KEEP_G = {
    "много", "немного", "дорого", "недорого", "строго", "нестрого",
    "убого", "полого", "логово", "острого",
}

# Непроизносимые сочетания согласных (подстроки → фонетическая форма)
_CLUSTER_FIXES = (
    ("здравств", "здраств"),
    ("солнц", "сонц"),
    ("сердц", "серц"),
    ("праздн", "празн"),
    ("поздн", "позн"),
    ("честн", "чесн"),
    ("известн", "извесн"),
    ("местн", "месн"),
    ("радостн", "радосн"),
    ("грустн", "грусн"),
    ("устн", "усн"),
    ("лестн", "лесн"),
    ("счаст", "щаст"),
    ("несчаст", "нещаст"),
    ("пожалуйст", "пожалуст"),
    ("чувств", "чуств"),
)

# Встроенный словарь точных ударений: слово -> индекс ударной буквы (0-based)
# Покрывает частую лексику, диалоги, диагностику, числа и служебные слова.
def _parse_stress_dict(items: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for marked in items:
        idx = marked.find("+")
        if idx < 0:
            continue
        plain = marked.replace("+", "")
        # + стоит перед ударной гласной -> её индекс в plain равен idx
        if 0 <= idx < len(plain):
            out[plain] = idx
    return out


_STRESS_WORDS = _parse_stress_dict([
    # Диагностика, система, приветствия, частые слова Ноя
    "прив+ет", "здр+авствуйте", "здр+авствуй", "пок+а", "спас+ибо", "пож+алуйста",
    "хорош+о", "отл+ично", "прекр+асно", "норм+ально", "пон+ятно",
    "пров+ерка", "пров+ерить", "провер+яю", "провер+яет",
    "г+олос", "г+олоса", "г+олосом", "+уши", "гот+овы", "гот+ов",
    "гот+ово", "гот+ова", "сег+одня", "вчер+а", "з+автра", "сейч+ас", "пот+ом",
    "всегд+а", "никогд+а", "иногд+а", "об+ычно", "б+ыстро",
    "м+едленно", "гр+омко", "т+ихо", "молч+ать",
    "говор+ить", "говор+ю", "говор+ишь", "говор+ит", "говор+им", "говор+ите",
    "говор+ят", "говор+ил", "говор+ила", "говор+или", "говор+и",
    "сказ+ать", "скаж+и", "скаж+у", "ск+ажет",
    "сл+ышу", "сл+ышно", "сл+ушаю", "сл+ушать",
    "п+ользователь", "п+ользователя", "п+ользователю", "п+ользователем",
    "п+ользователе", "п+ользователи", "п+ользователей", "п+ользователям",
    "п+ользоваться", "п+ользуюсь", "п+ользуется", "исп+ользовать",
    "исп+ользую", "исп+ользует", "исп+ользуя",
    "т+очно", "т+очный", "т+очная", "т+очное", "т+очные", "точн+ее", "т+очность",
    "ср+ок", "ср+ока", "ср+оку", "ср+оком", "ср+оки", "ср+оков", "ср+очно",
    "микроф+он", "дин+амик", "дин+амики", "на+ушники",
    "компь+ютер", "сист+ема", "прогр+амма", "настр+ойки", "настр+ойка",
    "мод+ель", "мод+ели", "ош+ибка", "ош+ибки", "пробл+ема", "пробл+емы",
    "напомин+ание", "нап+омни", "нап+омнить", "вр+емя", "пог+ода", "дел+а",
    "раб+ота", "раб+отает", "сообщ+ение", "сообщ+аю", "письм+о", "п+исьма",
    "отв+ет", "отв+еты", "вопр+ос", "вопр+осы", "ком+анда", "ком+анды",
    "кн+опка", "экр+ан", "п+апка", "п+апки", "докум+ент", "ф+айл", "ф+айлы",
    "информ+ация", "интерн+ет", "серв+ер", "пар+оль", "акк+аунт",
    "пр+офиль", "п+амять", "журн+ал", "бэк+ап", "зап+уск", "сп+исок", "сп+иска",
    "д+анные", "д+анных", "прилож+ение", "прилож+ения", "стр+уктура",
    "вып+олнить", "вып+олнил", "вып+олнена", "вып+олнено", "выполн+яю", "выполн+яет",
    "запуст+ить", "зап+ущен", "откр+ыть", "откр+ой", "закр+ыть", "закр+ой",
    "включ+ить", "включ+и", "в+ыключить", "в+ыключи",
    "найт+и", "найд+и", "показ+ать", "покаж+и", "посмотр+еть",
    "посмотр+и", "запис+ать", "запиш+и", "удал+ить", "удал+и", "удал+яю",
    "доб+авить", "доб+авь", "сохран+ить", "сохран+и", "сохран+яю",
    "скач+ать", "скач+ай", "загруз+ить", "загруж+аю", "загр+узка",
    "установ+ить", "установ+и", "обнов+ить", "обнов+и", "перезапуст+ить",
    "подключ+ить", "подключ+аю", "подключ+ено", "подключ+аюсь",
    "подожд+и", "подожд+ать", "начин+аю", "нач+ать", "законч+ить",
    "заверш+ить", "заверш+аю", "прод+олжить", "продолж+аю",
    "мин+ута", "мин+ут", "мин+уты", "сек+унда",
    "сек+унд", "сек+унды", "час+а", "час+ов", "нед+еля", "м+есяц", "г+ода",
    "кот+орый", "кот+орая", "кот+орое", "кот+орые", "кот+орого", "ког+о",
    "чег+о", "ничег+о", "никог+о", "всег+о", "эт+ого", "т+ого", "сво+его",
    "мо+его", "тво+его", "к+аждый", "к+аждая", "к+аждое", "друг+ой",
    "друг+ая", "друг+ое", "друг+ие", "так+ой", "так+ая", "так+ое", "так+ие",
    "как+ой", "как+ая", "как+ое", "как+ие", "больш+ой", "больш+ая", "м+аленький",
    "н+овый", "н+овая", "н+овое", "ст+арый", "хор+оший", "хор+ошая", "хор+ошее",
    "плох+ой", "плох+ая", "плох+ое", "гл+авный", "в+ажный", "н+ужный",
    "н+ужно", "н+адо", "м+ожно", "нельз+я", "кон+ечно",
    "почт+и", "ск+олько", "почем+у", "зач+ем", "когд+а", "тогд+а",
    "потом+у", "по+этому", "чт+обы", "+если",
    "хот+я", "челов+ек", "л+юди", "друз+ья", "молод+ец",
    "молок+о", "соб+ака", "пост+авь", "пост+авить", "подп+исан", "комп+ания",
    "комп+анией", "москв+а", "москв+е", "москв+у", "росс+ия", "р+усский",
    "англ+ийский", "м+узыка", "м+узыку", "ф+ильмы", "+игры",
    "включ+аю", "выключ+аю", "чит+аю", "пиш+у", "д+умаю",
    "зн+аю", "поним+аю", "поним+ает", "пом+очь", "помог+у", "помог+и", "помог+аю",
    "спр+ашивай", "спрос+ить", "спрос+и", "ищ+у", "жив+ёт",
    "раб+отать", "сд+елать", "сд+елал", "сд+елано", "сд+елаю", "сд+елаешь",
    "сд+елает", "сд+елаем", "сд+елают", "пров+ерь", "пров+ерьте",
    "отпр+авить", "отпр+авь", "отпр+авьте", "отправл+яю",
    "подгот+овить", "подгот+овь",
    "поздравл+яю", "пр+ойден", "пр+ойдена", "пр+ойдено", "пр+ойдены",
    "удов+ольствие", "удов+ольствием", "п+овод", "п+оводу",
    "с+ервер", "с+ерверу", "с+ервера", "телегр+ам", "гитх+аб", "в+индовс",
    "мог+у",
    "м+ожет", "м+ожешь", "хоч+у", "х+очет", "хот+ел", "хот+еть",
    "б+удет", "б+уду", "б+ыло", "б+ыли", "был+а", "нр+авится", "нр+авятся",
    "в+ечер", "в+ечером", "вечер+ам", "св+язи", "звон+ит", "догов+ор", "звон+ю",
    "катал+ог", "кварт+ал", "докум+енты", "конт+акты", "конт+акт",
    "зам+етка", "зам+етки", "зад+ача", "зад+ачи", "про+ект", "про+екты",
    "н+авыки", "д+ействие", "д+ействия", "диал+ог", "диал+оги",
    "соб+ытие", "соб+ытия", "уведомл+ение", "уведомл+ения",
    # Числительные (для _num_word в voice_engine)
    "од+ин", "одн+а", "одн+о", "одинн+адцать", "двен+адцать", "трин+адцать",
    "чет+ырнадцать", "пятн+адцать", "шестн+адцать",
    "семн+адцать", "восемн+адцать", "девятн+адцать", "дв+адцать",
    "тр+идцать", "с+орок", "пятьдес+ят", "шестьдес+ят", "с+емьдесят",
    "в+осемьдесят", "девян+осто", "дв+ести", "тр+иста", "чет+ыреста",
    "пятьс+от", "шестьс+от", "семьс+от", "восемьс+от", "девятьс+от",
    "т+ысяча", "т+ысячи", "т+ысяч", "милли+он", "милли+она", "милли+онов",
    "п+ервый", "втор+ой", "тр+етий", "четв+ёртый", "п+ятый",
    "шест+ой", "седьм+ой", "восьм+ой", "дев+ятый", "дес+ятый",
])


class RuG2P:
    """Текст → (IPA-строка в словаре BlueV3, множество неизвестных символов)."""

    def __init__(self, vocab_path: str | Path | None = None):
        self.vocab: set[str] | None = None
        if vocab_path:
            cfg = json.loads(Path(vocab_path).read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                raw_v = cfg.get("char_to_id") or cfg.get("vocab") or cfg.get("char_map") or {}
                if isinstance(raw_v, dict):
                    self.vocab = set(raw_v.keys())

    def phonemize(self, text: str) -> tuple[str, set]:
        # Сохраняем ударения U+0301 (комбинирующий акут), если пришли извне
        raw = unicodedata.normalize("NFC", str(text or ""))
        raw = raw.lower()
        # Преобразуем комбинирующее ударение U+0301 (например «за́мок» или «замо́к») в «+» перед гласной
        raw = _combining_acute_to_plus(raw)
        raw = _strip_other_diacritics(raw)

        tokens = _tokenize(raw)
        ipa_parts: list[str] = []
        # Собираем слова по порядку (для межсловного оглушения/озвончения предлогов в/с/к)
        word_items: list[tuple[str, str, int | None]] = []  # ("word", text, stress) или ("raw", sym, None)
        buf = ""
        stress_pos: int | None = None

        def _flush() -> None:
            nonlocal buf, stress_pos
            if buf:
                word_items.append(("word", buf, stress_pos))
            buf, stress_pos = "", None

        for tok in tokens:
            if tok == "+":
                if stress_pos is None:
                    stress_pos = len(buf)
                continue
            if tok == " ":
                _flush()
                if not word_items or word_items[-1] != ("raw", " ", None):
                    word_items.append(("raw", " ", None))
                continue
            if tok in _PUNCT:
                _flush()
                if word_items and word_items[-1] == ("raw", " ", None):
                    word_items.pop()
                word_items.append(("raw", _PUNCT[tok], None))
                continue
            buf += tok
        _flush()

        # Межсловная ассимиляция однобуквенных предлогов (в срок -> f srˈok, с братом -> z brˈatəm)
        for idx, (kind, val, sp) in enumerate(word_items):
            if kind == "raw":
                ipa_parts.append(val)
                continue
            # Ищем следующее слово через пробел (без знака препинания)
            nxt_first = ""
            if idx + 2 < len(word_items) and word_items[idx + 1] == ("raw", " ", None) and word_items[idx + 2][0] == "word":
                nxt_w = word_items[idx + 2][1]
                nxt_first = nxt_w[:1]
            if val == "в" and nxt_first in _VOICELESS:
                ipa_parts.append("f")
            elif val == "с" and nxt_first in _VOICED_OBSTRUENTS:
                ipa_parts.append("z")
            elif val == "к" and nxt_first in _VOICED_OBSTRUENTS:
                ipa_parts.append("ɡ")
            else:
                ipa_parts.append(self._word_to_ipa(val, sp))

        ipa = "".join(ipa_parts).strip()
        oov = {c for c in ipa if self.vocab and c not in self.vocab and c != " "}
        return ipa, oov

    def _word_to_ipa(self, word: str, forced_stress: int | None = None) -> str:
        if not word:
            return ""

        # Специальные цельнословные формы
        low = word
        if low in ("что", "чтобы", "чтоб"):
            return "ʂto" if low == "что" else ("ʂtˈobɨ" if low == "чтобы" else "ʂtop")
        if low == "конечно":
            return "kɐnʲˈeʂnə"
        if low == "скучно":
            return "skˈuʂnə"
        if low == "и":
            return "i"

        chars = list(low)
        # Если в слове нет ни одной кириллической буквы (например, латиница проскочила),
        # оставляем как есть, чтобы её обработал словарный fallback или транслит.
        if not any("а" <= c <= "я" or c == "ё" for c in chars):
            return low

        # Шаг 1: позиция ударной гласной
        stress_idx = self._resolve_stress(low, chars, forced_stress)

        # Шаг 2: фонологическая нормализация слова (кластеры, -ого/-его, -ться/-тся)
        # Проводится по оригинальным индексам осторожно — переносим маркер ударения
        marked_chars: list[tuple[str, bool]] = [
            (c, (stress_idx is not None and i == stress_idx))
            for i, c in enumerate(chars)
        ]
        marked_chars = _apply_phonetic_rewrites(low, marked_chars)

        # Шаг 3: ассимиляция по глухости/звонкости и оглушение в конце
        marked_chars = _apply_voicing(marked_chars)

        # Определяем индекс ударной гласной в преобразованном списке
        new_stress_idx: int | None = None
        for idx, (_c, is_str) in enumerate(marked_chars):
            if is_str:
                new_stress_idx = idx
                break

        # Шаг 4: побуквенный перевод в IPA BlueV3
        w_chars = [c for c, _ in marked_chars]
        n = len(w_chars)
        out: list[str] = []
        i = 0
        while i < n:
            ch = w_chars[i]

            if ch in ("ь", "ъ"):
                i += 1
                continue

            if ch == "й":
                out.append("j")
                i += 1
                continue

            # Согласные сч / зч → ɕː
            if ch in ("с", "з") and i + 1 < n and w_chars[i + 1] == "ч":
                out.append("ɕː")
                i += 2
                continue

            # дж → ʤ
            if ch == "д" and i + 1 < n and w_chars[i + 1] == "ж":
                out.append("ʤ")
                i += 2
                continue

            # тч / дч → ʧː (отчёт, лётчик)
            if ch in ("т", "д") and i + 1 < n and w_chars[i + 1] == "ч":
                out.append("ʧː")
                i += 2
                continue

            # Сочетание тс / дс / тц → ʦː (если подряд д/т и с/ц)
            if ch in ("т", "д") and i + 1 < n and w_chars[i + 1] in ("с", "ц"):
                # Проверяем, это окончание -ться/-тся или стык
                out.append("ʦː" if (i + 2 < n and w_chars[i + 2] in ("я", "ь")) else "ʦ")
                if i + 2 < n and w_chars[i + 2] == "ь" and i + 3 < n and w_chars[i + 3] == "с":
                    i += 4
                else:
                    i += 2
                continue

            # Схлопывание одинаковых согласных подряд (кроме щ/ч/ц), чтобы не заикаться
            if ch in _CONSONANTS and i + 1 < n and w_chars[i + 1] == ch and ch not in ("щ", "ч", "ц"):
                i += 1
                continue

            if ch in _CONSONANTS:
                soft = self._is_soft(w_chars, i)
                # ж, ш, ц всегда твёрдые; ч, щ всегда мягкие (в IPA BlueV3 без ʲ)
                if ch in _ALWAYS_HARD:
                    soft = False
                elif ch in _ALWAYS_SOFT:
                    soft = False
                out.append(_CONSONANTS[ch][1] if soft else _CONSONANTS[ch][0])
                i += 1
                continue

            # Гласные
            if ch in _ALL_VOWELS:
                is_stressed = (new_stress_idx is not None and i == new_stress_idx)
                # Проверяем, нужно ли j перед йотированной гласной (е, ё, ю, я)
                needs_j = False
                if ch in _IOTATED:
                    if i == 0:
                        needs_j = True
                    else:
                        prev = w_chars[i - 1]
                        if prev in _ALL_VOWELS or prev in ("ь", "ъ", "й"):
                            needs_j = True

                if needs_j and not (i > 0 and w_chars[i - 1] == "й"):
                    out.append("j")

                # После всегда твёрдых (ж, ш, ц) гласные и→ɨ, е→э, ю→у, я→а
                after_hard_sib = (i > 0 and w_chars[i - 1] in _ALWAYS_HARD)

                if is_stressed:
                    out.append("ˈ")
                    if after_hard_sib and ch == "и":
                        out.append("ɨ")
                    elif after_hard_sib and ch == "е":
                        out.append("e")
                    elif ch == "ё":
                        out.append("o")
                    else:
                        out.append(_VOWEL_STRESSED[ch])
                else:
                    out.append(_unstressed_vowel(ch, i, w_chars, new_stress_idx, after_hard_sib))
                i += 1
                continue

            i += 1

        return "".join(out)

    @staticmethod
    def _resolve_stress(word: str, chars: list[str], forced_stress: int | None) -> int | None:
        # 1. Явное ударение «+» (из config/accents)
        if forced_stress is not None and 0 <= forced_stress < len(chars) and chars[forced_stress] in _ALL_VOWELS:
            return forced_stress
        # 2. Буква «ё» всегда ударная
        for i, c in enumerate(chars):
            if c == "ё":
                return i
        # 3. Служебные клитики (предлоги, союзы, частицы) не несут ударения
        if word in _CLITICS:
            return None
        # 4. Встроенный словарь точных ударений
        if word in _STRESS_WORDS:
            return _STRESS_WORDS[word]
        # 5. Морфологическая + позиционная эвристика
        return _guess_stress_smart(word, chars)

    @staticmethod
    def _is_soft(chars: list[str], i: int) -> bool:
        ch = chars[i]
        if ch in _ALWAYS_HARD or ch in _ALWAYS_SOFT:
            return False
        if i + 1 < len(chars):
            nxt = chars[i + 1]
            if nxt in _SOFT_VOWELS or nxt == "ь":
                return True
            if nxt in _HARD_VOWELS or nxt == "ъ":
                return False
            # Ассимилятивное смягчение перед мягким зубным/согласным для с/з/н/д/т (напр. жизнь, здесь, песня)
            if ch in ("с", "з", "н") and nxt in ("т", "д", "н", "л", "с", "з"):
                if i + 2 < len(chars) and (chars[i + 2] in _SOFT_VOWELS or chars[i + 2] == "ь"):
                    return True
            if ch == "з" and nxt == "д" and i + 2 < len(chars) and chars[i + 2] == "ь":
                return True
        return False

    __call__ = phonemize

    def accentuate(self, text: str) -> str:
        return text

    def phonemize_accented(self, accent_text: str) -> tuple[str, set]:
        return self.phonemize(accent_text)


def _unstressed_vowel(ch: str, idx: int, w_chars: list[str],
                      stress_idx: int | None, after_hard_sib: bool) -> str:
    # Определяем количество гласных до ударения (1-й предударный vs остальные)
    pretonic_1 = False
    if stress_idx is not None and idx < stress_idx:
        vowels_between = sum(1 for k in range(idx + 1, stress_idx) if w_chars[k] in _ALL_VOWELS)
        pretonic_1 = (vowels_between == 0)

    is_initial = (idx == 0)
    is_final = (idx == len(w_chars) - 1)

    if after_hard_sib:
        if ch in ("и", "ы"):
            return "ɨ"
        if ch in ("а", "о"):
            return "ɐ" if (pretonic_1 or is_initial) else "ə"
        if ch in ("е", "э"):
            return "ɨ" if not is_final else "ə"
        if ch in ("у", "ю"):
            return "ʊ"
        return "ə"

    if ch in ("а", "о"):
        return "ɐ" if (pretonic_1 or is_initial) else "ə"
    if ch in ("у", "ю"):
        return "ʊ"
    if ch == "ы":
        return "ɨ"
    if ch == "э":
        return "ɪ"
    if ch == "и":
        return "ɪ"
    if ch == "е":
        if is_final and idx > 0 and w_chars[idx - 1] not in _ALL_VOWELS:
            # На конце слов (здравствуйте, в городе, в окне) -е ближе к ɪ/e
            return "ɪ"
        return "ɪ"
    if ch == "я":
        if is_final:
            # После гласной на конце (хорошая → -jə), после согласной (имя/время → -ə/-ɪ)
            return "ə" if (idx > 0 and w_chars[idx - 1] in _ALL_VOWELS) else "ə"
        return "ɪ"
    return "ə"


def _guess_stress_smart(word: str, chars: list[str]) -> int | None:
    vowels = [(i, c) for i, c in enumerate(chars) if c in _ALL_VOWELS]
    if not vowels:
        return None
    n = len(vowels)
    if n == 1:
        return vowels[0][0]

    # 0. Корень «польз-» («пользователь», «использование»): ударение на «о» в «польз»
    pos_polz = word.find("польз")
    if pos_polz >= 0 and pos_polz + 1 < len(chars) and chars[pos_polz + 1] == "о":
        return pos_polz + 1

    # Точные морфемные шаблоны (в порядке специфичности)
    # 1. Глаголы на -овать/-евать/-ировать/-изировать
    for suf, offset_from_end in (
        ("изировать", 2), ("оваться", 2), ("еваться", 2),
        ("овать", 1), ("евать", 1), ("ировать", 3),
        ("ться", 1),
    ):
        if word.endswith(suf) and n >= 2:
            if suf == "ировать":
                # «программировать» → на и (предпоследняя основа: -ир-)
                idx_v = max(0, n - 3)
                return vowels[idx_v][0]
            if suf == "ться":
                return vowels[-2][0]
            return vowels[max(0, n - offset_from_end)][0]

    # 2. Суффиксы с фиксированным местом ударения
    for suf in ("ение", "ения", "ению", "ением", "ении", "ений",
                "ание", "ания", "анию", "анием", "ании", "аний",
                "ость", "ости", "остью", "остей",
                "тель", "тельство", "щик", "чик", "очек", "ечек"):
        if word.endswith(suf) and n >= 2:
            if suf.startswith(("ени", "ани")):
                return vowels[max(0, n - 3)][0]  # напомИнание, подключЕния
            if suf.startswith("ост"):
                return vowels[max(0, n - 2)][0]
            if suf in ("тель", "щик", "чик"):
                return vowels[max(0, n - 2)][0]

    # 3. Окончания прилагательных/причастий -ый/-ий/-ая/-ое/-ые/-ого/-его
    for suf in ("ого", "его", "ому", "ему", "ыми", "ими", "ых", "их", "ый", "ий", "ая", "яя", "ое", "ее", "ые", "ие"):
        if word.endswith(suf) and n >= 3:
            # Для 3+ гласных у прилагательных ударение обычно перед окончанием
            end_vowels = 2 if suf in ("ого", "его", "ому", "ему", "ыми", "ими", "ая", "яя", "ое", "ее", "ые", "ие") else 1
            return vowels[max(0, n - end_vowels - 1)][0]

    # 4. Глаголы на -ить/-ать/-ять/-еть (2+ слога): чаще на последний слог (-ить/-ать)
    if word.endswith(("ить", "ать", "ять", "еть")) and n >= 2:
        if word.endswith("ить"):
            return vowels[-1][0]
        return vowels[-1][0] if n == 2 else vowels[-2][0]

    # 5. Окончания на -ой/-ей (большой, домой, прямой) для 2 слогов — обычно 2-й слог
    if n == 2 and word.endswith(("ой", "ать", "ить", "еть", "уть", "ёт", "ит")):
        return vowels[1][0]

    if n == 2:
        # 2 слога: если оканчивается на согласную или -а/-о/-ы/-и в глаголах/сущ.:
        return vowels[0][0]

    # 3+ слогов: предпоследняя гласная
    return vowels[-2][0]


def _apply_phonetic_rewrites(word: str, items: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    # 0. «сегодня» / «сегодняшний» (г → в)
    if word.startswith("сегодн") and len(items) >= 3 and items[2][0] == "г":
        items[2] = ("в", False)

    # 1. -ого / -его на конце (кого, хорошего → -ово/-ево)
    if (word.endswith(("ого", "его"))
            and len(word) >= 4
            and word not in _OGO_KEEP_G
            and sum(1 for c, _ in items if c in _ALL_VOWELS) >= 2):
        # Меняем букву 'г' (на индексе -2) на 'в'
        if len(items) >= 3 and items[-2][0] == "г":
            items[-2] = ("в", False)

    # 2. Окончания -ться / -тся → цца (в нашем IPA → ʦːə)
    if len(items) >= 4 and word.endswith("ться"):
        # Заменяем 'т','с','ь' на 'т','с' (дальше правило т+с+я → ʦː)
        items = items[:-4] + [("т", False), ("с", False), items[-1]]
    elif len(items) >= 3 and word.endswith("тся"):
        # В _word_to_ipa т+с уже идёт как ʦː (если следующая я)
        pass

    # 3. Упрощение непроизносимых согласных (здравствуйте, солнце, сердце, пожалуйста...)
    plain = "".join(c for c, _ in items)
    for src, dst in _CLUSTER_FIXES:
        pos = plain.find(src)
        if pos >= 0:
            prefix = items[:pos]
            # Берём ударения из диапазона (в кластере только согласные, кроме 'пожалуйст')
            mid = []
            # Совпадение гласных сохраняется в том же порядке
            src_vowels = [it for it in items[pos:pos + len(src)] if it[0] in _ALL_VOWELS]
            vi = 0
            for ch in dst:
                if ch in _ALL_VOWELS and vi < len(src_vowels):
                    mid.append((ch, src_vowels[vi][1]))
                    vi += 1
                else:
                    mid.append((ch, False))
            items = prefix + mid + items[pos + len(src):]
            plain = "".join(c for c, _ in items)

    return items


def _apply_voicing(items: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    n = len(items)
    if n <= 1:
        return items
    out = list(items)

    # 1. Оглушение конечного шумного (учитываем конечный 'ь': поставь → постав' → постафь)
    last_idx = n - 1
    if last_idx > 0 and out[last_idx][0] == "ь":
        last_idx -= 1
    if out[last_idx][0] in _DEVOICE:
        out[last_idx] = (_DEVOICE[out[last_idx][0]], out[last_idx][1])

    # 2. Регрессивная ассимиляция (проход справа налево по парам согласных)
    for i in range(n - 2, -1, -1):
        c_cur, s_cur = out[i]
        # Пропускаем ь между согласными (просьба)
        nxt_idx = i + 1
        if out[nxt_idx][0] == "ь" and nxt_idx + 1 < n:
            nxt_idx += 1
        c_nxt = out[nxt_idx][0]
        if c_cur in _DEVOICE and c_nxt in _VOICELESS:
            out[i] = (_DEVOICE[c_cur], s_cur)
        elif c_cur in _VOICE and c_nxt in _VOICED_OBSTRUENTS:
            out[i] = (_VOICE[c_cur], s_cur)

    return out


def _combining_acute_to_plus(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch == "\u0301" and out and out[-1] in _ALL_VOWELS:
            v = out.pop()
            out.append("+")
            out.append(v)
        else:
            out.append(ch)
    return "".join(out)


def _strip_other_diacritics(text: str) -> str:
    # Сохраняем 'й' и 'ё' неразложенными (NFC), убираем только случайные combining-метки
    res: list[str] = []
    for ch in text:
        if ch in ("й", "ё"):
            res.append(ch)
        else:
            for sub in unicodedata.normalize("NFD", ch):
                if not unicodedata.combining(sub):
                    res.append(sub)
    return "".join(res)


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    buf: list[str] = []
    for ch in text:
        if ch.isalpha() or ch in "ёйьъ":
            buf.append(ch)
        elif ch == " ":
            if buf:
                tokens.append("".join(buf))
                buf = []
            tokens.append(" ")
        else:
            if buf:
                tokens.append("".join(buf))
                buf = []
            tokens.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens
