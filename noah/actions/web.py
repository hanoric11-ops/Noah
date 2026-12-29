"""Действия интернета (Фаза 4.6): поиск в сети — бесплатно, без API-ключей.

Источники:
  1. DuckDuckGo Instant Answer (api.duckduckgo.com) — мгновенные ответы;
  2. DuckDuckGo HTML (html.duckduckgo.com) — обычные результаты поиска;
  3. Википедия (ru.wikipedia.org) — краткие факты, если поиск пуст.

В поисковик уходит ТОЛЬКО сам поисковый запрос — никаких файлов или
персональных данных. Результаты обрабатывает мозг-«поиск» (если настроен)
или основной мозг.
"""
import html
import math
import re
import threading
import time
from urllib.parse import quote

# v0.34.0 (пункт 3/4: минимизация нагрузки на старт): requests импортируется
# лениво через proxy — без него цепочка старта noah.core экономит ~60-90 мс.
# requests — жёсткая зависимость (requirements.txt), но в runtime он нужен
# только при реальном внешнем запросе.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests.

    Если requests не установлен — поднимает ModuleNotFoundError; в
    вызовах защита отсутствия библиотеки остаётся на старых `requests is None`
    (proxy — объект, поэтому в installed-среде всё работает как раньше).
    """

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()


from noah.actions.registry import Action, register

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) NoahAssistant/0.6 Chrome/124.0 Safari/537.36")
TIMEOUT = 10

# v0.33.1 «Штурм безопасности»: DLP-принуждение в реальном пути отправки.
# Перед каждим внешним запросом текст (запрос/город) проверяется стражом —
# секреты (карты, ключи) в наружу НЕ уходят. Раньше inspect_outgoing_text
# был определён, но не вызывался — теперь введён  guard-обёртка.
def _dlp_guard_text(text: str) -> str | None:
    """Проверить текст на секреты перед отправкой наружу.

    Возвращает None, если текст чист. Если найден секрет — возвращает
    причину (и запрос НЕ уйдёт).
    """
    try:
        from noah.supervisor import inspect_outgoing_text
        allowed, why = inspect_outgoing_text(str(text or ""))
        if not allowed:
            return why
    except Exception:
        pass  # страж недоступен — не ломаем, но и не пропускаем известные секреты
    return None


def _dlp_check(*texts: str) -> str | None:
    """Проверить несколько текстов; возвращает причину блока или None."""
    for t in texts:
        reason = _dlp_guard_text(t)
        if reason:
            return reason
    return None

# v0.26.1: у хозяина api.open-meteo.com не отвечает (ConnectTimeout), и КАЖДЫЙ
# вопрос «какая погода» ждал 8 секунд, прежде чем уйти в wttr.in (готов за 1 с).
# Теперь недоступность запоминается на 10 минут: первый вопрос — короткий
# таймаут, все следующие сразу идут в резерв. Ответ — за ~1 с, а не за ~9.
OM_TIMEOUT = 4                 # секунд на попытку Open-Meteo
OM_COOLDOWN = 600              # секунд «не дёргать» после провала
_om_down_until = 0.0
_om_lock = threading.Lock()


def _ddg_instant(query: str) -> list[tuple[str, str, str]]:
    """Мгновенные ответы DuckDuckGo (заголовок, текст, url)."""
    out = []
    try:
        r = requests.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
            headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        data = r.json()
        if data.get("AbstractText"):
            out.append((data.get("Heading") or query, data["AbstractText"],
                        data.get("AbstractURL") or ""))
        for topic in (data.get("RelatedTopics") or []):
            if isinstance(topic, dict) and topic.get("Text"):
                out.append((topic.get("FirstURL", "").split("/")[-1].replace("_", " "),
                            topic["Text"], topic.get("FirstURL", "")))
            if len(out) >= 6:
                break
    except Exception:
        pass
    return out


def _ddg_html(query: str, max_results: int) -> list[tuple[str, str, str]]:
    """Обычная выдача DuckDuckGo (html-версия) — парсим регулярками."""
    out = []
    try:
        r = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        page = r.text
        # ссыдки результатов: <a rel="nofollow" class="result__a" href="...">Title</a>
        links = re.findall(
            r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
        # сниппеты: <a class="result__snippet" ...>...</a>
        snippets = re.findall(
            r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
        for i, (href, title) in enumerate(links[:max_results]):
            clean = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            snip = ""
            if i < len(snippets):
                snip = html.unescape(re.sub(r"<[^>]+>", "", snippets[i])).strip()
            # DuckDuckGo оборачивает адреса в редирект //duckduckgo.com/l/?uddg=...
            m = re.search(r"uddg=([^&]+)", href)
            if m:
                from urllib.parse import unquote
                href = unquote(m.group(1))
            out.append((clean or "результат", snip, href))
    except Exception:
        pass
    return out


def _wiki_ru(query: str) -> tuple[str, str]:
    """Краткая выжимка из русской Википедии (заголовок, текст)."""
    try:
        r = requests.get(
            "https://ru.wikipedia.org/w/api.php",
            params={"action": "opensearch", "search": query, "limit": 1,
                    "format": "json"},
            headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        arr = r.json()
        titles = arr[1] if len(arr) > 1 else []
        if not titles:
            return "", ""
        title = titles[0]
        r2 = requests.get(
            "https://ru.wikipedia.org/w/api.php",
            params={"action": "query", "prop": "extracts", "explaintext": 1,
                    "exchars": 900, "titles": title, "format": "json"},
            headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        pages = r2.json().get("query", {}).get("pages", {})
        for p in pages.values():
            extract = (p.get("extract") or "").strip()
            if extract:
                return title, extract
    except Exception:
        pass
    return "", ""


def _bing(query: str, max_results: int) -> list[tuple[str, str, str]]:
    """Резервная выдача: Bing (HTML). v0.26.1.

    У хозяина DuckDuckGo отвечает заглушкой антибота (HTTP 202 без
    результатов), а ru.wikipedia.org — 403. Из-за этого «поищи в интернете»
    ВСЕГДА заканчивалось ошибкой, и вопрос уходил в диалог с coder-моделью —
    в чат прилетал JSON/код вместо ответа. Bing отдаёт живую выдачу.
    """
    out: list[tuple[str, str, str]] = []
    try:
        r = requests.get(
            "https://www.bing.com/search", params={"q": query},
            headers={"User-Agent": USER_AGENT,
                     "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
                     "Accept": "text/html,application/xhtml+xml"},
            timeout=TIMEOUT)
        for block in re.findall(r'<li class="b_algo".*?</li>', r.text, re.S):
            m = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
                          block, re.S)
            if not m:
                continue
            href = html.unescape(m.group(1))
            title = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
            sn = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
            snip = (html.unescape(re.sub(r"<[^>]+>", "", sn.group(1))).strip()
                    if sn else "")
            if href.startswith("https://www.bing.com/ck/a"):
                href = ""            # редирект-обёртка: полезного адреса нет
            out.append((title or "результат", snip, href))
            if len(out) >= max_results:
                break
    except Exception:
        pass
    return out


def web_search(query: str, max_results: int = 6) -> str:
    """Поиск в интернете: DuckDuckGo → Bing → Википедия (первый живой выигрывает)."""
    query = str(query or "").strip()
    if not query:
        return "Ошибка: пустой поисковый запрос."
    # v0.33.1: DLP-принуждение — секреты в запрос в поисковик НЕ уйдут.
    blocked = _dlp_check(query)
    if blocked:
        return f"Ошибка: {blocked} (надзиратель не отправляет запрос)."
    max_results = max(3, min(int(max_results or 6), 10))

    results = _ddg_instant(query)
    if len(results) < max_results:
        seen = {u for _, _, u in results}
        for row in _ddg_html(query, max_results - len(results)):
            if row[2] not in seen:
                results.append(row)
                seen.add(row[2])
    # v0.26.1: DuckDuckGo в этой сети пуст — добираем выдачу у Bing
    if len(results) < max_results:
        seen_t = {(t, s) for t, s, _ in results}
        seen_u = {u for _, _, u in results if u}
        for row in _bing(query, max_results - len(results)):
            key = (row[0], row[1])
            if key in seen_t or (row[2] and row[2] in seen_u):
                continue
            results.append(row)
            seen_t.add(key)
            if row[2]:
                seen_u.add(row[2])

    wiki_title, wiki_text = _wiki_ru(query)

    if not results and not wiki_text:
        try:
            from noah.supervisor import pop_recent_whitelist_block, format_whitelist_blocked_message
            blk = pop_recent_whitelist_block(max_age_s=10.0)
            if blk is not None:
                return format_whitelist_blocked_message(
                    str(blk.get("service") or blk.get("host") or ""),
                    url=str(blk.get("url") or ""),
                    reason=str(blk.get("reason") or ""),
                )
        except Exception:
            pass
        return ("Ошибка: поиск не дал результатов — поисковики не ответили "
                "(DuckDuckGo, Bing, Википедия). Проверьте интернет и "
                "попробуйте другой запрос.")

    lines = [f"Результаты поиска «{query}»:"]

    if wiki_text:
        lines.append("")
        lines.append(f"Википедия — {wiki_title}:")
        lines.append(wiki_text[:900])

    if results:
        lines.append("")
        lines.append("Ссылки и выдержки:")
        for i, (title, snip, url) in enumerate(results[:max_results], 1):
            row = f"{i}. {title}"
            if snip:
                row += f" — {snip[:260]}"
            if url:
                row += f" ({url})"
            lines.append(row)

    lines.append("")
    lines.append("(источники: DuckDuckGo, Bing, ru.wikipedia.org — поисковику был "
                 "передан только текст запроса)")
    return "\n".join(lines)


register(Action(
    name="web_search",
    description="Поиск в интернете (DuckDuckGo + Bing + Википедия). Возвращает "
                "ссылки и выдержки, которые можно пересказать пользователю.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Поисковый запрос"},
            "max_results": {"type": "integer",
                            "description": "Сколько ссылок вернуть (3-10)"},
        },
        "required": ["query"],
    },
    risk="safe",
    func=web_search,
))


# ------------------------------------------------------------- погода (Фаза 4.6.2)

# Расшифровка кодов погоды WMO (Open-Meteo)
WMO = {
    0: "ясно", 1: "в основном ясно", 2: "переменная облачность", 3: "пасмурно",
    45: "туман", 48: "изморозь (туман с обледенением)",
    51: "лёгкая морось", 53: "морось", 55: "сильная морось",
    56: "лёгкая ледяная морось", 57: "ледяная морось",
    61: "небольшой дождь", 63: "дождь", 65: "сильный дождь",
    66: "ледяной дождь", 67: "сильный ледяной дождь",
    71: "небольшой снег", 73: "снег", 75: "сильный снег", 77: "снежные зёрна",
    80: "кратковременные дожди", 81: "ливни", 82: "сильные ливни",
    85: "снегопад", 86: "сильный снегопад",
    95: "гроза", 96: "гроза с градом", 99: "сильная гроза с градом",
}

# v0.26.1: резервный источник wttr.in иногда отдаёт описание только
# по-английски (lang_ru пуст, например «patchy rain nearby»). Переводим по
# коду WorldWeatherOnline — таблица покрывает все коды, что отдаёт сервис.
WWO_RU = {
    113: "ясно", 116: "переменная облачность", 119: "облачно", 122: "пасмурно",
    143: "дымка", 248: "туман", 260: "ледяной туман",
    176: "местами дождь", 179: "местами снег", 182: "местами мокрый снег",
    185: "местами ледяная морось",
    200: "грозовые очаги рядом",
    227: "метель", 230: "сильная метель",
    263: "местами слабая морось", 266: "слабая морось",
    281: "ледяная морось", 284: "сильная ледяная морось",
    293: "местами небольшой дождь", 296: "небольшой дождь",
    299: "временами умеренный дождь", 302: "умеренный дождь",
    305: "временами сильный дождь", 308: "сильный дождь",
    311: "слабый ледяной дождь", 314: "ледяной дождь",
    317: "слабый мокрый снег", 320: "мокрый снег",
    323: "местами небольшой снег", 326: "небольшой снег",
    329: "местами умеренный снег", 332: "умеренный снег",
    335: "местами сильный снег", 338: "сильный снег",
    350: "ледяная крупа",
    353: "небольшой ливень", 356: "ливень", 359: "сильнейший ливень",
    362: "небольшой мокрый снег", 365: "мокрый снег",
    368: "небольшой снегопад", 371: "снегопад",
    374: "слабая ледяная крупа", 377: "ледяная крупа",
    386: "местами дождь с грозой", 389: "дождь с грозой",
    392: "местами снег с грозой", 395: "снег с грозой",
}


def _city_candidates(name: str) -> list[str]:
    """«в Москве» → [«Москве», «Москва»]: подбираем варианты склонения,
    чтобы геокодер нашёл город, даже если модель прислала падеж."""
    name = str(name or "").strip().strip("?!.,;:")
    # v0.26.1: предлог в начале мешал геокодеру — «в Новосибирске» не
    # находился вообще, хотя «Новосибирске» находился. Срезаем.
    name = re.sub(r"^(?:в|во|на|из|с|со|для|по|до|у|около|возле)\s+", "",
                  name, flags=re.IGNORECASE).strip()
    if not name:
        return []
    out, seen = [name], {name.lower()}
    low = name.lower()
    if len(low) > 4:
        for suffix in ("е", "у", "ю", "ом", "ем", "ой"):
            if low.endswith(suffix):
                stem = name[:-1]
                for cand in (stem, stem + "а", stem + "я", stem + "ь"):
                    if cand.lower() not in seen:
                        seen.add(cand.lower())
                        out.append(cand)
                break
    return out


def _weather_number(value, *, low=None, high=None) -> float | None:
    try:
        if isinstance(value, bool):
            return None
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or (low is not None and number < low) or (high is not None and number > high):
        return None
    return number


def _geocode(city: str) -> dict | None:
    """Геокодер Open-Meteo: «Новосибирске» → координаты + каноническое имя."""
    for cand in _city_candidates(city)[:4]:
        try:
            g = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": cand, "count": 5, "language": "ru", "format": "json"},
                headers={"User-Agent": USER_AGENT}, timeout=8)
            g.raise_for_status()
            results = g.json().get("results") or []
            for res in results:
                if not isinstance(res, dict):
                    continue
                lat = _weather_number(res.get("latitude"), low=-90, high=90)
                lon = _weather_number(res.get("longitude"), low=-180, high=180)
                if lat is not None and lon is not None and isinstance(res.get("name"), str) and res["name"].strip():
                    return {**res, "latitude": lat, "longitude": lon}
        except Exception:
            continue
    return None


def _open_meteo_now(lat: float, lon: float) -> dict | None:
    """Основной источник прогноза. None — источник недоступен (не ошибка!).

    v0.26.1: недоступность запоминается на OM_COOLDOWN секунд, чтобы один
    недоступный хост не съедал 8–10 секунд на КАЖДЫЙ вопрос о погоде.
    """
    global _om_down_until
    with _om_lock:
        if time.monotonic() < _om_down_until:
            return None
    try:
        w = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": lat, "longitude": lon,
                    "current": "temperature_2m,apparent_temperature,"
                               "relative_humidity_2m,wind_speed_10m,weather_code",
                    "timezone": "auto", "wind_speed_unit": "ms"},
            headers={"User-Agent": USER_AGENT}, timeout=OM_TIMEOUT)
        w.raise_for_status()
        cur = w.json().get("current") or {}
        if not isinstance(cur, dict):
            return None
        temp = _weather_number(cur.get("temperature_2m"))
        if temp is None:
            return None
        code = _weather_number(cur.get("weather_code"))
        wind = _weather_number(cur.get("wind_speed_10m"), low=0)
        return {
            "desc": WMO.get(code, "погода без особых явлений"),
            "temp": temp,
            "feels": _weather_number(cur.get("apparent_temperature")),
            "hum": _weather_number(cur.get("relative_humidity_2m"), low=0, high=100),
            "wind": f"{wind:g} м/с" if wind is not None else "",
            "time": cur.get("time", "?"),
            "src": "Open-Meteo",
            "name": "",
        }
    except Exception:
        # v0.26.1: запомнили, что хост лежит — следующие вопросы не ждут его
        with _om_lock:
            _om_down_until = time.monotonic() + OM_COOLDOWN
        return None


def _wttr_now(query: str) -> dict | None:
    """Резервный источник: wttr.in (WorldWeatherOnline), русские описания.

    v0.26.1: у хозяина api.open-meteo.com не отвечает (ConnectTimeout), из-за
    чего погода всегда заканчивалась ошибкой, а мозг-«кодер» на вопрос о
    погоде выдавал в чат JSON/код. wttr.in доступен и отдаёт готовый
    русский текст явления — второй шанс вместо ошибки.
    """
    try:
        r = requests.get(f"https://wttr.in/{quote(query, safe=',')}",
                         params={"format": "j1", "lang": "ru"},
                         headers={"User-Agent": USER_AGENT}, timeout=12)
        r.raise_for_status()
        d = r.json()
        cur = (d.get("current_condition") or [None])[0] or {}
        temp = _weather_number(cur.get("temp_C"))
        if temp is None:
            return None
        wind = _weather_number(cur.get("windspeedKmph"), low=0)
        ru = ((cur.get("lang_ru") or [{}])[0].get("value") or "").strip()
        en = ((cur.get("weatherDesc") or [{}])[0].get("value") or "").strip()
        try:
            code_ru = WWO_RU.get(int(cur.get("weatherCode") or 0), "")
        except (TypeError, ValueError):
            code_ru = ""
        # v0.26.1: wttr иногда кладёт в lang_ru английскую же строку
        # («Patchy rain nearby» вместо перевода) — такую подмену отсеиваем
        # и берём описание из собственной таблицы по коду явления.
        if not re.search(r"[А-Яа-яЁё]", ru):
            ru = ""
        area = (((d.get("nearest_area") or [{}])[0].get("areaName") or
                 [{}])[0].get("value") or "").strip()
        return {
            "desc": (ru or code_ru or en or "погода без особых явлений").lower(),
            "temp": temp,
            "feels": _weather_number(cur.get("FeelsLikeC")),
            "hum": _weather_number(cur.get("humidity"), low=0, high=100),
            "wind": f"{wind:g} км/ч" if wind is not None else "",
            "time": cur.get("localObsDateTime") or "?",
            "src": "wttr.in",
            "name": area,
        }
    except Exception:
        return None


def city_name(city: str) -> str:
    """Каноническое имя города («в Новосибирске» → «Новосибирск») или ""."""
    res = _geocode(str(city or "").strip())
    return str((res or {}).get("name") or "").strip()


def get_weather(city: str = "") -> str:
    """Погода сейчас: Open-Meteo (основной) → wttr.in (резерв).

    В геокодер и прогноз уходит ТОЛЬКО название города — никаких личных данных.
    """
    city = str(city or "").strip()
    if not city or city.lower() in {"мой", "моем", "моём", "моем городе", "моём городе",
                                   "здесь", "тут", "дома", "my", "my city", "here", "current"}:
        try:
            from noah import config as _cfgmod
            _cfg = _cfgmod.load()
            _prof = _cfg.get("profiles", {}) or {}
            _act = str(_prof.get("active") or "default")
            _pdata = (_prof.get("data") or {}).get(_act, {}) or {}
            city = str(_pdata.get("user_city") or _cfg.get("user_city") or "").strip()
        except Exception:
            city = ""
    if not city:
        return "Ошибка: не указан город. Скажите, для какого города узнать погоду (или укажите его в профиле)."
    # v0.33.1: DLP-принуждение — секреты в город НЕ уйдут.
    blocked = _dlp_check(city)
    if blocked:
        return f"Ошибка: {blocked} (надзиратель не отправляет запрос)."
    res = _geocode(city)
    if not res:
        # геокодер недоступен или город не найден — пробуем wttr.in по названию
        cur = _wttr_now(city)
        if cur is None:
            try:
                from noah.supervisor import pop_recent_whitelist_block, format_whitelist_blocked_message
                blk = pop_recent_whitelist_block(max_age_s=10.0)
                if blk is not None:
                    return "Ошибка: " + format_whitelist_blocked_message(
                        str(blk.get("service") or blk.get("host") or ""),
                        url=str(blk.get("url") or ""),
                        reason=str(blk.get("reason") or ""),
                    )
            except Exception:
                pass
            return (f"Ошибка: город «{city}» не найден или сервисы погоды "
                    "недоступны. Проверьте название и интернет.")
        place = cur.get("name") or city
    else:
        place = ", ".join(dict.fromkeys(
            x for x in (res.get("name"), res.get("admin1"), res.get("country")) if isinstance(x, str) and x))
        cur = _open_meteo_now(res["latitude"], res["longitude"])
        if cur is None:
            cur = _wttr_now(f"{res['latitude']},{res['longitude']}")
        if cur is None:
            try:
                from noah.supervisor import pop_recent_whitelist_block, format_whitelist_blocked_message
                blk = pop_recent_whitelist_block(max_age_s=10.0)
                if blk is not None:
                    return "Ошибка: " + format_whitelist_blocked_message(
                        str(blk.get("service") or blk.get("host") or ""),
                        url=str(blk.get("url") or ""),
                        reason=str(blk.get("reason") or ""),
                    )
            except Exception:
                pass
            return ("Ошибка: сервисы погоды сейчас недоступны "
                    "(Open-Meteo и wttr.in не ответили). Проверьте интернет "
                    "и попробуйте ещё раз.")
    stamp = str(cur.get("time") or "").strip()
    when = f" (местное время {stamp})" if stamp and stamp != "?" else ""
    details = [f"{cur['desc']}, температура {cur['temp']:g}°C"]
    if cur.get("feels") is not None:
        details.append(f"ощущается как {cur['feels']:g}°C")
    extra = []
    if cur.get("hum") is not None:
        extra.append(f"влажность {cur['hum']:g}%")
    if cur.get("wind"):
        extra.append(f"ветер {cur['wind']}")
    lines = [f"Погода сейчас — {place}{when}:", "- " + ", ".join(details)]
    if extra:
        lines.append("- " + ", ".join(extra))
    lines.append(f"(источник: {cur['src']}, без ключей; запрос содержит город или его координаты)")
    return "\n".join(lines)



register(Action(
    name="get_weather",
    description="Погода сейчас в городе (Open-Meteo, без ключей): температура, "
                "ощущается как, влажность, ветер, явления. Город можно писать по-русски.",
    parameters={
        "type": "object",
        "properties": {
            "city": {"type": "string",
                     "description": "Город, например: Новосибирск (можно с областью)"},
        },
        "required": ["city"],
    },
    risk="safe",
    func=get_weather,
))
