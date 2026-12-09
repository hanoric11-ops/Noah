"""Облачный провайдер Ной: любые OpenAI-совместимые API.

Используется как ускоритель и как «мозг-специалист» (поиск, саморазвитие).
Бесплатные тарифы:
  Groq        — https://console.groq.com   (быстрый, щедрый бесплатный лимит)
  OpenRouter  — https://openrouter.ai      (модели с пометкой :free,
                                             например z-ai/glm-4.5-air:free)
  GLM (Zhipu) — https://open.bigmodel.cn  (модель glm-4.5-flash — бесплатная)
  Z.ai (мировая) — https://z.ai           (glm-4.5-flash бесплатна,
                                             старшие — очень дёшево)
Любой свой OpenAI-совместимый адрес можно задать через base_url.

v0.30.8 — починка облака (аудит ветки):
  • chain автопочинки пересобирается ПОСЛЕ каждой смены провайдера —
    раньше Ной мог уйти на опознанный по ключу эндпоинт, а затем
    «перебор бесплатных моделей» уводил его ОБРАТНО на чужой;
  • каждая связка «провайдер + модель» пробуется один раз за запрос
    (set tried) — без повторных трат лимита;
  • при сбое сервера (HTTP 5xx) — одна повторная попытка той же связкой
    с паузой 1,5 с, раньше сразу FallbackNeeded;
  • в запросе явно stream: false — некоторые OpenAI-совместимые серверы
    по умолчанию шлют SSE-поток, и Ной получал «неожиданный ответ»;
  • в assistant-сообщениях content всегда строка (пустая строка вместо
    null) — часть серверов отклоняет null с tool_calls (как и в ядре в
    v0.30.4);
  • strip_think импортируется мягко — старые сборки без него не падают.
"""
import json
import logging
import re
import time

# v0.34.0 (пункт 3/4: минимизация нагрузки на старт): requests импортируется
# лениво через proxy — без него цепочка старта noah.core экономит ~60 мс.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests."""

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()


try:  # мягкий импорт: старые сборки без strip_think продолжают работать
    from noah.brains.ollama_local import strip_think, FallbackNeeded, GenerationCancelled
except ImportError:  # pragma: no cover
    from noah.brains.ollama_local import FallbackNeeded

    class GenerationCancelled(Exception):
        pass

    def strip_think(text: str) -> str:
        return text

log = logging.getLogger("noah.brain.cloud")

PRESETS = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        # на OpenRouter имена моделей вида «владелец/модель» — бесплатная GLM:
        "default_model": "z-ai/glm-4.5-air:free",
    },
    # GLM от Zhipu/Z.ai — OpenAI-совместимые платформы (есть бесплатные модели):
    # по состоянию на конец 2026 бесплатны glm-4.7-flash и glm-4.5-flash (текст)
    # и glm-4.6v-flash (мультилатентная). Проверяется кнопкой «Подобрать».
    "glm": {
        "base_url": "https://api.z.ai/api/paas/v4",
        "default_model": "glm-4.7-flash",
    },
    "glm_bigmodel": {
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4.7-flash",
    },
}

# Цепочки бесплатных моделей для автоподбора: первая — основная, остальные —
# запасные (если на аккаунте закончился лимит или модель исчезла).
FREE_MODEL_CHAINS = {
    "groq": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    "openrouter": ["z-ai/glm-4.5-air:free"],
    "glm": ["glm-4.7-flash", "glm-4.5-flash"],
    "glm_bigmodel": ["glm-4.7-flash", "glm-4.5-flash"],
}

PROV_TITLES = {
    "groq": "Groq (console.groq.com)",
    "openrouter": "OpenRouter (openrouter.ai)",
    "glm": "Z.ai (api.z.ai)",
    "glm_bigmodel": "BigModel (open.bigmodel.cn)",
}

# Где именно создавать ключ — ссылки для кнопки «Как получить бесплатный ключ»
KEY_URLS = {
    "glm_bigmodel_site": "https://open.bigmodel.cn",
    "glm_bigmodel_keys": "https://open.bigmodel.cn/usercenter/apikeys",
    "glm_site": "https://z.ai",
    "glm_keys": "https://z.ai/manage-apikey/apikey-list",
    "openrouter_keys": "https://openrouter.ai/settings/keys",
    "groq_keys": "https://console.groq.com/keys",
}

# Как опознать платформу по виду ключа: gsk_… — Groq, sk-or-… — OpenRouter,
# «32 шестнадцатеричных.ещё-кусок» — ключ Z.ai, ровно 32 знака — bigmodel.cn.
_KEY_SHAPES = (
    ("groq", re.compile(r"^gsk_")),
    ("openrouter", re.compile(r"^sk-or-")),
    ("glm", re.compile(r"^[0-9a-fA-F]{32}\.[0-9a-zA-Z]{8,}$")),
    ("glm_bigmodel", re.compile(r"^[0-9a-fA-F]{32}$")),
)


def detect_provider(api_key: str) -> str | None:
    """Определяет платформу по виду API-ключа (или None, если не похоже)."""
    k = (api_key or "").strip()
    if not k:
        return None
    for prov, rx in _KEY_SHAPES:
        if rx.match(k):
            return prov
    return None

# OpenRouter просит (рекомендует) заголовки-идентификацию — без них часть
# запросов ловит 403 от фильтра
_EXTRA_HEADERS = {
    "openrouter": {"HTTP-Referer": "https://localhost/noah", "X-Title": "Noah"},
}

ROLE_LABELS = {"search": "поиск", "selfdev": "саморазвитие"}

# частые HTTP-статусы при неправильной связке «ключ/платформа/модель»
_HINT_PROVIDER = ("Проверьте, что провайдер совпадает с платформой ключа: "
                  "ключ с z.ai — провайдер «glm», ключ с open.bigmodel.cn — "
                  "«glm_bigmodel», ключ с openrouter.ai — «openrouter». "
                  "Ной опознаёт платформу по виду ключа и пробует сам.")

# серверное «кончился баланс/пакет» (bigmodel код 1113, англ./кит. формулировки)
_BALANCE_RE = re.compile(
    r"1113|insufficient|balance|resource\s*package|余额|充值", re.IGNORECASE)
_HINT_1113 = (
    "На этом аккаунте закончился бесплатный лимит/пакет (код 1113). Что делать:\n"
    "• убедитесь, что ключ создан в разделе обычного API (Z.ai → z.ai/manage-apikey/apikey-list), "
    "а НЕ в разделе «GLM Coding Plan» — ключи Coding Plan с обычным API НЕ работают;\n"
    "• или возьмите ключ на open.bigmodel.cn (провайдер «glm_bigmodel») — там бесплатные "
    "модели flash (glm-4.7-flash, glm-4.5-flash) и glm-4.6v-flash;\n"
    "• или используйте OpenRouter (z-ai/glm-4.5-air:free) / Groq — щедрые бесплатные лимиты.\n"
    "Пошаговая инструкция — кнопка «Как получить бесплатный ключ» в Настройках.")


def _ping(provider: str, api_key: str, model: str,
          base_url: str = "") -> tuple[int, str, str]:
    """Короткий запрос chat/completions. Возвращает (статус, тело, url); -1 = сеть."""
    preset = PRESETS.get(provider, PRESETS["groq"])
    url = ((base_url or "").strip() or preset["base_url"]).rstrip("/") \
        + "/chat/completions"
    try:
        from noah.supervisor import guard_outbound_url
        wl_ok, wl_msg = guard_outbound_url(url, service=f"{provider} ({url})")
        if not wl_ok:
            return -2, wl_msg, url
    except Exception:
        pass
    try:
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {api_key}",
                     "Content-Type": "application/json",
                     **_EXTRA_HEADERS.get(provider, {})},
            json={"model": model,
                  "messages": [{"role": "user", "content": "ping"}],
                  "max_tokens": 8,
                  "stream": False},
            timeout=25,
        )
        return r.status_code, (r.text or "")[:300], url
    except requests.exceptions.RequestException as e:
        try:
            from noah.supervisor import find_whitelist_block_in_exception
            blk = find_whitelist_block_in_exception(e)
            if blk is not None:
                return -2, str(blk), url
        except Exception:
            pass
        return -1, e.__class__.__name__, url


def fetch_models(provider: str, api_key: str,
                 base_url: str = "") -> tuple[list[str] | None, str]:
    """Спрашивает у провайдера список моделей (GET /models).

    Возвращает (список id | None, человекочитаемая ошибка)."""
    preset = PRESETS.get(provider, PRESETS["groq"])
    url = ((base_url or "").strip() or preset["base_url"]).rstrip("/") + "/models"
    try:
        from noah.supervisor import guard_outbound_url
        wl_ok, wl_msg = guard_outbound_url(url, service=f"{provider} ({url})")
        if not wl_ok:
            return None, wl_msg
    except Exception:
        pass
    try:
        r = requests.get(
            url,
            headers={"Authorization": f"Bearer {(api_key or '').strip()}",
                     **_EXTRA_HEADERS.get(provider, {})},
            timeout=15,
        )
    except requests.exceptions.RequestException as e:
        return None, f"нет связи ({e.__class__.__name__})"
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}: {(r.text or '')[:120]}"
    try:
        data = r.json().get("data") or []
    except Exception:
        return None, "неожиданный формат ответа"
    ids = sorted({str(m.get("id")) for m in data if m.get("id")})
    if not ids:
        return None, "список моделей пуст"
    return ids, ""


# предпочтительные бесплатные модели при автоподборе
_PICK_PREFS = {
    "groq": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    "openrouter": ["z-ai/glm-4.5-air:free"],
    "glm": ["glm-4.7-flash", "glm-4.5-flash"],
    "glm_bigmodel": ["glm-4.7-flash", "glm-4.5-flash"],
}


def pick_free_model(models: list[str] | None, provider: str) -> str | None:
    """Выбирает из списка моделей API лучшую бесплатную для провайдера."""
    models = [str(m) for m in (models or []) if m]
    if not models:
        return None
    low = [m.lower() for m in models]
    for pref in _PICK_PREFS.get(provider, []):
        for m, l in zip(models, low):
            if l == pref:
                return m
    if provider == "openrouter":
        for m, l in zip(models, low):
            if l.endswith(":free") and "z-ai" in l:
                return m
        for m, l in zip(models, low):
            if l.endswith(":free"):
                return m
    if provider in ("glm", "glm_bigmodel"):
        for m, l in zip(models, low):
            if "flash" in l:
                return m
    return models[0]


def _repair_candidates(provider: str, used_model: str) -> list[tuple[str, str]]:
    """Кандидаты для автопочинки: другие бесплатные модели + родственный эндпоинт."""
    out: list[tuple[str, str]] = []
    for m in FREE_MODEL_CHAINS.get(provider, []):
        out.append((provider, m))
    if provider == "glm":
        sibling = "glm_bigmodel"
    elif provider == "glm_bigmodel":
        sibling = "glm"
    else:
        sibling = None
    if sibling:
        for m in FREE_MODEL_CHAINS.get(sibling, []):
            out.append((sibling, m))
    return [(p, m) for p, m in out if m != used_model]


def test_connection(provider: str, api_key: str, model: str = "",
                    base_url: str = "") -> tuple[str, str, dict | None]:
    """Проверка связки «ключ + модель» с автопочинкой.

    Возвращает (kind, отчёт для человека, fix), kind: ok | nokey | net | err.
    fix = {"provider": …, "model": …} — что Ной подобрал сам и подставил
    в поля настроек (пользователю остаётся нажать «Сохранить»).
    Порядок самопочинки:
      1. ключ опознаётся по виду (gsk_…, sk-or-…, 32 знака) — если выбранный
         провайдер не совпал, пробуем опознанного;
      2. при «недостаточно баланса» (429/1113) перебираем бесплатные модели
         и родственный GLM-эндпоинт;
      3. при «неизвестная модель» (1211/404) спрашиваем у API список моделей
         (GET /models) и подставляем бесплатную.
    """
    key = (api_key or "").strip()
    if not key:
        return ("nokey", "Ключ не вставлен. Вставьте API-ключ в поле «API-ключ» "
                "и нажмите «Проверить» ещё раз.", None)
    preset = PRESETS.get(provider, PRESETS["groq"])
    model = (model or "").strip() or preset["default_model"]
    detected = detect_provider(key)

    status, body, url = _ping(provider, key, model, base_url)
    if status == 200:
        return ("ok", f"Ключ и модель работают: {provider} · {model}. "
                "Можно включать специалиста и сохранять настройки.", None)
    if status == -2:
        return ("net", body, None)
    if status == -1:
        return ("net", f"Не удалось связаться с {url} ({body}). "
                "Проверьте интернет или поле «Свой адрес».", None)

    # --- 1) ключ явно от другой платформы: пробуем опознанную
    if status in (401, 403) and detected and detected != provider \
            and detected in PRESETS:
        st2, body2, _u2 = _ping(detected, key, PRESETS[detected]["default_model"])
        if st2 == 200:
            m2 = PRESETS[detected]["default_model"]
            return ("ok",
                    f"Ключ опознан автоматически: по виду это ключ «{PROV_TITLES[detected]}», "
                    f"а выбран был провайдер «{provider}». Проверил как "
                    f"{detected} · {m2} — всё работает. Поля обновлены, "
                    "осталось нажать «Сохранить настройки».",
                    {"provider": detected, "model": m2})

    # --- 2) «недостаточно баланса/пакета» или простой 429: перебор бесплатных
    if status == 429:
        is_balance = bool(_BALANCE_RE.search(body))
        for prov, m in _repair_candidates(provider, model)[:4]:
            st2, body2, _u2 = _ping(prov, key, m, base_url if prov == provider else "")
            if st2 == 200:
                how = "родственный бесплатный эндпоинт" if prov != provider \
                    else "другая бесплатная модель"
                return ("ok",
                        f"Сработала автоподстановка: {prov} · {m} ({how}). "
                        f"Поля обновлены — нажмите «Сохранить настройки».",
                        {"provider": prov, "model": m})
        if is_balance and provider in ("glm", "glm_bigmodel"):
            return ("err", _HINT_1113 + f"\nОтвет сервера: {body}", None)
        return ("err", "Лимит запросов бесплатного тарифа (HTTP 429). "
                "Подождите немного и повторите, либо смените провайдера. "
                f"Ответ сервера: {body}", None)

    # --- 3) сервер не знает модель: спрашиваем список моделей у API
    if (status == 400 and "1211" in body) or status == 404:
        ids, ferr = fetch_models(provider, key, base_url)
        if ids:
            m = pick_free_model(ids, provider)
            if m:
                st2, body2, _u2 = _ping(provider, key, m, base_url)
                if st2 == 200:
                    return ("ok",
                            f"Модель «{model}» серверу неизвестна, но я спросил у API "
                            f"список (там {len(ids)} моделей) и подобрал бесплатную: "
                            f"{provider} · {m}. Поля обновлены — нажмите «Сохранить настройки».",
                            {"provider": provider, "model": m})
                return ("err", f"Модель «{model}» сервер не знает. По API доступны, "
                        f"например: {', '.join(ids[:8])}. Подставил «{m}», но сервер "
                        f"ответил HTTP {st2}: {body2}", None)
        return ("err", f"Сервер не знает модель «{model}» (код 1211), а список "
                f"моделей получить не удалось ({ferr}). Проверьте имя: например, "
                "glm-4.7-flash, glm-4.5-flash или z-ai/glm-4.5-air:free.", None)

    # --- 4) обычные ошибки: честные подсказки
    if status in (401, 403):
        extra = ""
        if provider == "openrouter":
            extra = (" На OpenRouter имена моделей пишутся как «владелец/модель»: "
                     "бесплатная GLM называется z-ai/glm-4.5-air:free — проверьте поле «Модель».")
        if detected and detected != provider:
            extra += (f" Кстати, по виду ваш ключ похож на «{PROV_TITLES[detected]}» "
                      f"— выберите провайдера «{detected}» и проверьте снова.")
        return ("err", f"Ключ не принят (HTTP {status}). Самая частая "
                f"причина — ключ от другой платформы. {_HINT_PROVIDER}{extra} "
                "Также проверьте, что в ключе нет пробелов или лишних строк. "
                f"Ответ сервера: {body}", None)
    return ("err", f"HTTP {status}: {body}", None)


class OpenAICompatProvider:
    name = "cloud"
    # v0.30.8: облако отвечает цельным ответом (стриминг не реализован) —
    # маршрутизатор по этому флагу не передаёт ему on_delta.
    supports_streaming = False
    # Некоторые подклассы (например LlamaCppProvider) работают с
    # OpenAI-совместимым локальным API, который не требует ключа.
    # Подкласс должен переопределить этот атрибут в False, чтобы в
    # chat() пропустить проверку на наличие API-ключа.
    requires_api_key = True

    def __init__(self, provider: str, api_key: str, model: str = "",
                 base_url: str = "", role: str = ""):
        preset = PRESETS.get(provider, PRESETS["groq"])
        self.provider = provider
        # явный base_url побеждает пресет — так подключается любой свой API
        self.base_url = (base_url or preset["base_url"]).rstrip("/")
        self.model = model or preset["default_model"]
        self.api_key = (api_key or "").strip()
        self.role = role

    def label(self) -> str:
        role = ROLE_LABELS.get(self.role)
        return f"{role} · {self.model}" if role else f"облако · {self.model}"

    def _headers(self) -> dict:
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        h.update(_EXTRA_HEADERS.get(self.provider, {}))
        return h

    @staticmethod
    def _norm_content(val) -> str:
        if val is None:
            return ""
        if isinstance(val, list):
            parts = []
            for blk in val:
                if isinstance(blk, dict):
                    t = blk.get("text") or blk.get("content") or ""
                    if t:
                        parts.append(str(t))
                elif isinstance(blk, str) and blk:
                    parts.append(blk)
            return "\n".join(parts)
        return str(val)

    def _convert_messages(self, messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                out.append({"role": "system", "content": self._norm_content(m.get("content", ""))})
            elif role == "user":
                out.append({"role": "user", "content": self._norm_content(m.get("content", ""))})
            elif role == "assistant":
                tcs = m.get("tool_calls") or []
                # v0.30.8: content — ВСЕГДА строка (не null): часть
                # OpenAI-совместимых серверов отклоняет null с tool_calls
                entry = {"role": "assistant", "content": self._norm_content(m.get("content", ""))}
                if tcs:
                    entry["tool_calls"] = [
                        {
                            "id": tc.get("id") or f"call_{i}",
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc.get("args") or {}, ensure_ascii=False),
                            },
                        }
                        for i, tc in enumerate(tcs)
                    ]
                out.append(entry)
            elif role == "tool":
                out.append({
                    "role": "tool",
                    "tool_call_id": m.get("tool_call_id") or "call_0",
                    "content": self._norm_content(m.get("content", "")),
                })
        return out

    def _switch_provider(self, prov: str, base_url: str = "") -> None:
        preset = PRESETS.get(prov)
        if not preset:
            return
        self.provider = prov
        # явный base_url пользователя сохраняем, иначе — адрес пресета
        self.base_url = (base_url or preset["base_url"]).rstrip("/")

    def _parse_ok(self, r) -> tuple[str, list[dict]]:
        try:
            msg = r.json()["choices"][0]["message"]
        except Exception:
            raise FallbackNeeded("Облако вернуло неожиданный ответ")
        content = strip_think(msg.get("content") or "")
        tcs = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            args_raw = fn.get("arguments")
            if isinstance(args_raw, str):
                try:
                    args = json.loads(args_raw)
                except Exception:
                    args = {}
            else:
                args = args_raw or {}
            tcs.append({"id": tc.get("id") or "call_0", "name": fn.get("name", ""), "args": args})
        tcs = [tc for tc in tcs if tc["name"]]
        if not content and not tcs:
            raise FallbackNeeded("Пустой ответ облака")
        return content, tcs

    def chat(self, messages: list[dict], tools: list[dict] | None,
             on_delta=None, cancel_event=None,
             temperature: float | None = None):
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Остановлено пользователем")
        # Подклассы, работающие без ключа (например локальный llama.cpp),
        # переопределяют requires_api_key = False — проверка пропускается.
        if self.requires_api_key and not self.api_key:
            raise FallbackNeeded("Не задан API-ключ облака")
        detected = detect_provider(self.api_key)
        last_err = ""
        tried: set[tuple[str, str]] = set()   # v0.30.8: связку пробуем один раз
        retried_without_tools = False
        cur_tools = tools
        temp_val = float(0.7 if temperature is None else temperature)
        for round_no in range(6):
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("Остановлено пользователем")
            # v0.30.8: кандидаты пересобираются каждый круг от ТЕКУЩЕГО
            # провайдера. Раньше после смены провайдера по виду ключа
            # «перебор» уводил Ной обратно на чужой эндпоинт.
            chain = _repair_candidates(self.provider, self.model)
            tried.add((self.provider, self.model))
            payload = {
                "model": self.model,
                "messages": self._convert_messages(messages),
                "temperature": temp_val,
                # v0.30.8: явно просим цельный JSON-ответ — часть серверов
                # по умолчанию шлёт SSE-поток, и парсер ловил «неожиданный ответ»
                "stream": False,
            }
            if cur_tools:
                payload["tools"] = cur_tools
            try:
                from noah.supervisor import guard_outbound_url, WhitelistBlockedError, find_whitelist_block_in_exception
                wl_ok, wl_msg = guard_outbound_url(self.base_url, service=f"{self.provider} ({self.base_url})")
                if not wl_ok:
                    raise WhitelistBlockedError(host=self.base_url, url=self.base_url, service=self.base_url, reason=wl_msg)
                r = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                    timeout=(10, 120),
                )
            except WhitelistBlockedError:
                raise
            except requests.exceptions.RequestException as e:
                blk = find_whitelist_block_in_exception(e)
                if blk is not None:
                    raise blk from e
                raise FallbackNeeded(f"Облако недоступно: {e.__class__.__name__}")
            if r.status_code == 200:
                return self._parse_ok(r)
            text = r.text or ""
            last_err = f"HTTP {r.status_code}: {text[:200]}"
            log.info("Облако %s: %s (модель %s)", self.provider, last_err, self.model)
            # Если сервер отклонил запрос 400 из-за tools — повторяем без tools
            if r.status_code == 400 and cur_tools and not retried_without_tools:
                retried_without_tools = True
                cur_tools = None
                continue
            # v0.30.8: сбой самого сервера (5xx) — одна повторная попытка
            # той же связкой с короткой паузой (раньше сразу FallbackNeeded)
            if r.status_code >= 500 and round_no < 5:
                time.sleep(1.5)
                continue
            # ключ от другой платформы — один раз переключаемся на опознанную
            if r.status_code in (401, 403) and round_no == 0 \
                    and detected and detected != self.provider and detected in PRESETS:
                self._switch_provider(detected)
                self.model = PRESETS[detected]["default_model"]
                continue
            # неизвестная модель — спрашиваем у API список и берём бесплатную
            if r.status_code in (400, 404):
                ids, _ferr = fetch_models(self.provider, self.api_key, self.base_url)
                m = pick_free_model(ids, self.provider)
                if m and m != self.model:
                    self.model = m
                    continue
            # лимит/баланс/сбой модели — перебираем бесплатные модели и эндпоинты
            if r.status_code in (429, 400, 404):
                nxt = None
                for prov, m in chain:
                    if (prov, m) not in tried:
                        nxt = (prov, m)
                        break
                if nxt is None:
                    raise FallbackNeeded(f"Облако: {last_err}")
                self._switch_provider(nxt[0])
                self.model = nxt[1]
                continue
            raise FallbackNeeded(f"Облако: {last_err}")
        raise FallbackNeeded(f"Облако: {last_err}")
