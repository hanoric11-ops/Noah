"""Провайдер локального мозга: Ollama (основной мозг Ной).

v0.8.0 «Скорость»: хозяин ждал по 30 секунд. Что изменилось:
  • fast-режим: короткий контекст (num_ctx ≤ 4096), короткий ответ, отключённый
    режим размышления qwen3 («think": false + мягкий переключатель /no_think) —
    скрытые «размышления» съедали до 80% времени;
  • СТРИМИНГ: токены показываются в панели по мере генерации — первые слова
    видны через 1–2 секунды, а не после всего ответа;
  • warmup(): модель прогревается одним пустым запросом при старте, чтобы
    первая настоящая реплика не ждала загрузки весов с диска.
"""
import json
import logging
import re
import threading
import time
from collections import Counter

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


log = logging.getLogger("noah.brain.ollama")

from noah import journal  # noqa: E402

_THINK_RE = re.compile(r"<think>.*?</think>", re.S)

# Маркеры моделей ЗРЕНИЯ (описывают картинки, но почти не умеют диалог):
# их нельзя выбирать для разговоров — они «зацикливаются» и выдают кашу.
VISION_MODEL_MARKERS = ("moondream", "llava", "minicpm-v", "bakllava", "cogvlm")

# Модели с режимом размышления: им можно передавать "think": false (Ollama
# поддерживает этот параметр; старые версии его просто игнорируют).
THINKING_MODEL_MARKERS = ("qwen3", "qwq", "deepseek-r1", "openthinker", "granite3-dense", "glm-4")

# Зацикливание текста: одна и та же короткая фраза повторяется много раз подряд
# («коллава колава колава…» — реальный сбой moondream у хозяина).
_REPEAT_RE = re.compile(r"(\S{2,60}?)(?:[\s,.;:!?—–\-]+\1){8,}", re.IGNORECASE)


def looks_like_garbage(text: str) -> bool:
    """Распознаёт бессвязные ответы модели: бесконечные повторы слов/фраз.

    Такие ответы не показываем и не пишем в память — они портят контекст
    всех последующих реплик. Ной вместо этого честно скажет, что модели
    нужна замена, и попробует следующий мозг.
    """
    t = (text or "").strip()
    if len(t) < 30:
        return False
    if _REPEAT_RE.search(t[:4000]):
        return True
    words = [w.lower().strip(".,!?;:\"'()«»…-–—") for w in t.split()]
    words = [w for w in words if w]
    if len(words) >= 20:
        cnt = Counter(words)
        tops = [n for _w, n in cnt.most_common(3)]
        # «коллава колава…» — одно слово в половине текста
        if tops[0] >= max(10, 0.45 * len(words)):
            return True
        # чередование двух форм («коллава колава»)
        if sum(tops[:2]) >= max(14, 0.65 * len(words)):
            return True
        # повтор короткой фразы («я не знаю я не знаю…»)
        if sum(tops) >= max(15, 0.75 * len(words)):
            return True
    return False


def strip_think(text: str) -> str:
    return _THINK_RE.sub("", text or "").strip()


# v0.30.7: qwen3 с think:false выдаёт рассуждения как обычный текст
# (без ных тегов): «Хорошо, пользователь спрашивает…», «Нужно перечислить…».
# Strip таких мета-ответов — оставляем только реальный ответ.
#
# Стратегия: убираем начальные предложения, содержащие маркеры рассуждения,
# пока не встретится предложение, которое выглядит как прямой ответ.

_REASONING_PREFIXES = (
    "хорошо, пользователь",
    "хорошо, мне нужно",
    "хорошо, я должен",
    "итак, пользователь",
    "пользователь спрашивает",
    "пользователь просит",
    "пользователь хочет",
    "я должен ответить",
    "мне нужно ответить",
    "thinking process:",
    "размышления:",
    "the user asks",
    "the user wants",
    "we need to answer",
    "let's think",
)


def strip_reasoning(text: str) -> str:
    """Удалить явные мета-рассуждения (CoT-утечки от 3-го лица) из начала ответа.

    Не удаляет обычную разговорную речь вроде «Давайте разберёмся»,
    «Сначала откройте…», «Нужно проверить…», «Хорошо, вот шаги:».
    """
    t = (text or "").strip()
    if not t:
        return t

    sentences = re.split(r'(?<=[.!?])\s+', t)
    if not sentences:
        return t

    kept = []
    stripping = True
    for sent in sentences:
        sent_clean = sent.strip()
        sent_lower = sent_clean.lower()
        if stripping and any(sent_lower.startswith(mk) for mk in _REASONING_PREFIXES):
            continue
        if stripping and len(sent_clean) < 4:
            continue
        stripping = False
        kept.append(sent)

    result = " ".join(kept).strip()
    if result:
        return result

    if sentences:
        return sentences[-1].strip()
    return t


class FallbackNeeded(Exception):
    """Провайдер не смог дать полезный ответ — нужно попробовать следующий."""


class GenerationCancelled(Exception):
    """Генерация остановлена пользователем."""


# ---------------------------------------------------- v0.17.0: сам поднимаю
_OllamaBootLock = threading.Lock()
_OllamaBooted = False


def _try_boot_ollama(base_url: str = "http://localhost:11434") -> bool:
    """Ollama не отвечает — запускаю её САМ (одна попытка за сессию).

    Реальный случай хозяина: «текст который написал в чат не выполнил» —
    служба мозга просто не была запущена. Ной стартует её скрыто (без окон),
    ждёт до 8 с и честно пишет в чёрный ящик. Никаких установок — только
    запуск уже установленной программы."""
    global _OllamaBooted
    with _OllamaBootLock:
        if _OllamaBooted:
            return False
        _OllamaBooted = True
    import os
    import subprocess
    import sys as _sys
    no_window = 0x08000000 if _sys.platform == "win32" else 0
    candidates = ["ollama.exe" if _sys.platform == "win32" else "ollama"]
    if _sys.platform == "win32":
        la = os.environ.get("LOCALAPPDATA", "")
        if la:
            candidates.append(os.path.join(la, "Programs", "Ollama", "ollama.exe"))
    proc = None
    for exe in candidates:
        try:
            proc = subprocess.Popen(
                [exe, "serve"], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=no_window)
            break
        except Exception:                                 # noqa: BLE001
            proc = None
    if proc is None:
        journal.log("мозг", "Ollama не отвечает, а сама не нашлась — "
                            "запустите Ollama и повторите вопрос")
        return False
    for _ in range(16):                                   # до 8 секунд
        try:
            requests.get(f"{(base_url or '').rstrip('/')}/api/tags", timeout=1.5)
            journal.log("мозг", "Ollama не отвечала — запустил её сам, "
                                "повторяю вопрос")
            return True
        except Exception:                                 # noqa: BLE001
            time.sleep(0.5)
    journal.log("мозг", "Ollama запущена, но ещё греется — повторите вопрос "
                        "через полминуты")
    return False


class OllamaProvider:
    name = "local"
    supports_streaming = True  
    def __init__(self, base_url: str, model: str, num_ctx: int = 8192,
                 temperature: float = 0.7, keep_alive: str = "15m",
                 num_predict: int = 512, fast: bool = True,
                 num_gpu: int | None = None):
        self.base_url = (base_url or "http://localhost:11434").rstrip("/")
        self.requested_model = model or "auto"
        self.num_ctx = int(num_ctx or 8192)
        self.temperature = float(temperature or 0.7)
        # Сколько модель держится в видеопамяти после ответа (нагрузка в простое).
        # "15m" — выгрузить через 15 минут; "5m" — быстрее; "keep" — держать всегда.
        self.keep_alive = str(keep_alive or "15m")
        # Предел длины ответа: без него модель-зрение может «зациклиться»
        # и генерировать кашу минутами (реальный случай у хозяина).
        self.num_predict = int(num_predict or 512)
        # v0.8.0 «Скорость»: без размышлений, короткий контекст и ответ.
        self.fast = bool(fast)
        self.num_gpu = int(num_gpu) if num_gpu is not None else None
        self._resolved_model: str | None = None
        # возможности моделей по данным самого Ollama (/api/show) — «сама
        # определяет модель по api»: не надо угадывать, умеет ли модель tools
        self._caps: dict[str, list[str]] = {}
        self._tools_ok: bool | None = None   # None — пока неизвестно

    # ---------- служебное ----------
    def label(self) -> str:
        return f"локально · {self.model()}"

    def model(self) -> str:
        return self._resolved_model or self.requested_model

    def _is_thinking_model(self) -> bool:
        m = self.model().lower()
        return any(v in m for v in THINKING_MODEL_MARKERS)

    def list_models(self) -> list[str]:
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=5)
            r.raise_for_status()
            return [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
        except Exception:
            return []

    def pull_model(self, name: str, on_progress=None,
                   cancelled=None) -> tuple[bool, str]:
        """Скачивает модель через Ollama (POST /api/pull) со стримом прогресса.

        v0.27.0 «Кнопка Установить»: хозяин не копирует команды в PowerShell —
        Ной качает модель сам, но только по нажатию кнопки и после согласия.
        Ничего не скачивается «в фоне» и без спроса.

        on_progress(status, percent, done, total) — вызывается по мере загрузки
        (percent=0 и total=0, если Ollama не сообщает размер блока).
        cancelled — threading.Event: пока установлен, загрузка прерывается.
        Возврат: (успех, сообщение для человека).
        """
        name = str(name or "").strip()
        if not name:
            return False, "не указана модель"

        def _open():
            r0 = requests.post(f"{self.base_url}/api/pull",
                               json={"model": name, "stream": True},
                               stream=True, timeout=(10, 300))
            r0.encoding = "utf-8"
            return r0

        try:
            r = _open()
        except Exception as e:                                  # noqa: BLE001
            log.warning("Скачивание %s: Ollama не отвечает (%s)", name, e)
            # Ollama могла быть просто не запущена — поднимаю сама (как в чате)
            if not _try_boot_ollama(self.base_url):
                return False, "Ollama не отвечает — запустите её и повторите"
            try:
                r = _open()
            except Exception as e2:                             # noqa: BLE001
                return False, f"Ollama не отвечает: {e2}"
        if r.status_code != 200:
            body = (r.text or "")[:200]
            try:
                r.close()
            except Exception:
                pass
            return False, f"Ollama: HTTP {r.status_code}: {body}"
        journal.log("мозг", f"скачиваю модель {name} (по кнопке хозяина)")
        r.encoding = "utf-8"
        try:
            for raw in r.iter_lines(decode_unicode=True):
                if cancelled is not None and cancelled.is_set():
                    return False, "скачивание отменено"
                if not raw:
                    continue
                try:
                    chunk = json.loads(raw)
                except ValueError:
                    continue
                err = chunk.get("error")
                if err:
                    return False, str(err)
                status = str(chunk.get("status") or "")
                total = int(chunk.get("total") or 0)
                done = int(chunk.get("completed") or 0)
                pct = int(done * 100 / total) if total > 0 else 0
                if on_progress is not None:
                    try:
                        on_progress(status, pct, done, total)
                    except Exception:                           # noqa: BLE001
                        pass
                if status == "success":
                    journal.log("мозг", f"модель {name} установлена")
                    return True, f"модель {name} установлена"
            if cancelled is not None and cancelled.is_set():
                return False, "скачивание отменено"
            journal.log("мозг", f"модель {name} установлена")
            return True, f"модель {name} установлена"
        except Exception as e:                                  # noqa: BLE001
            log.warning("Скачивание %s прервалось: %s", name, e)
            return False, f"загрузка прервалась: {e}"
        finally:
            try:
                r.close()
            except Exception:
                pass

    def model_capabilities(self, model: str) -> list[str]:
        """Спрашивает у Ollama возможности модели (tools, vision, …) — с кэшем."""
        if model not in self._caps:
            try:
                r = requests.post(f"{self.base_url}/api/show",
                                  json={"model": model}, timeout=8)
                r.raise_for_status()
                self._caps[model] = list(r.json().get("capabilities") or [])
            except Exception:
                self._caps[model] = []
        return self._caps[model]

    def resolve_model(self) -> str:
        """Выбирает конкретную модель: preferred → лучшая с tools → приоритет семейств."""
        self._resolved_model = None
        if self.requested_model != "auto":
            self._resolved_model = self.requested_model
            self._tools_ok = "tools" in self.model_capabilities(self.requested_model) \
                if self._caps.get(self.requested_model) else self._tools_ok
            return self._resolved_model
        models = self.list_models()
        if not models:
            raise FallbackNeeded("Ollama не отвечает или моделей нет (ollama list)")
        prefs = ["qwen", "gemma", "llama", "mistral"]
        # приоритет моделям, которые умеют вызывать действия (tools) —
        # именно их неспособность раньше ломала запросы погоды и действий
        with_tools = [m for m in models if "tools" in self.model_capabilities(m)]
        candidates = with_tools or models
        # модели зрения не годятся для диалога — в auto-режиме обходим их
        # (если кроме них ничего нет, используем что есть)
        chat_candidates = [m for m in candidates
                           if not any(v in m.lower() for v in VISION_MODEL_MARKERS)]
        if chat_candidates:
            candidates = chat_candidates
        for pref in prefs:
            for m in candidates:
                if pref in m.lower():
                    self._resolved_model = m
                    self._tools_ok = bool(with_tools) and m in with_tools
                    return m
        self._resolved_model = candidates[0]
        self._tools_ok = bool(with_tools) and self._resolved_model in with_tools
        return self._resolved_model

    # ---------- формат сообщений ----------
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
        system_parts = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                system_parts.append(self._norm_content(m.get("content", "")))
            elif role == "user":
                out.append({"role": "user", "content": self._norm_content(m.get("content", ""))})
            elif role == "assistant":
                entry = {"role": "assistant", "content": self._norm_content(m.get("content", ""))}
                tcs = m.get("tool_calls") or []
                if tcs:
                    entry["tool_calls"] = [
                        {"function": {"name": tc["name"], "arguments": tc.get("args") or {}}}
                        for tc in tcs
                    ]
                out.append(entry)
            elif role == "tool":
                out.append({"role": "tool", "content": self._norm_content(m.get("content", ""))})
        # Strict chat templates (including Qwen3.5) accept one leading system message.
        if system_parts:
            out.insert(0, {"role": "system", "content": "\n\n".join(system_parts)})
        return out

    # ---------- основной вызов ----------
    def _post(self, payload: dict, timeout=(10, 600)):
        try:
            return requests.post(f"{self.base_url}/api/chat", json=payload,
                                 timeout=timeout)
        except requests.exceptions.ConnectionError:
            if _try_boot_ollama(self.base_url):
                try:                                      # одна повторная попытка
                    return requests.post(f"{self.base_url}/api/chat",
                                         json=payload, timeout=timeout)
                except requests.exceptions.ConnectionError:
                    pass
            raise FallbackNeeded(f"Ollama не запущена ({self.base_url})")
        except requests.exceptions.Timeout:
            raise FallbackNeeded("Ollama отвечает слишком долго")

    def _build_payload(self, messages: list[dict], tools: list[dict] | None,
                       stream: bool, temperature: float | None = None) -> dict:
        if self._resolved_model is None:
            self.resolve_model()
        # v0.30.7: контекст — ровно то, что пользователь поставил в настройках.
        # Не ограничиваем 4096 — если хозяин ставит 16384, контекст должен
        # быть 16384. Только проверяем, что контекст ≥ num_predict, иначе
        # Ollama не выдаст больше токенов ответа, чем контекст window.
        num_ctx = self.num_ctx
        if self.fast and self.num_predict > num_ctx:
            num_ctx = self.num_predict + 4096
        temp_val = float(self.temperature if temperature is None else temperature)
        options = {"temperature": temp_val, "num_ctx": max(512, num_ctx)}
        if self.num_gpu is not None and self.num_gpu >= 0:
            options["num_gpu"] = self.num_gpu
        if self.num_predict > 0:
            # v0.30.7: точное значение из настроек — без перехлёста.
            # v0.36.3: но ответ ОБЯЗАН влезать в окно. Дефолт «окно 4096 /
            # ответ 16384» — это «контекст переполнен» на любом длинном
            # ответе (модель упирается в окно и обрывается). Держим ответ
            # не больше 3/4 окна: остальное — сам вопрос и история.
            limit = max(256, int(options["num_ctx"] * 0.75))
            options["num_predict"] = min(self.num_predict, limit)
        # v0.32.0: stop-токены УБРАННЫ — «\n\n» обрёзки обрывают ответ
        # на первом абзаце (жалобы: «ответ всегда неполный, прерывается»).
        # Модель и так заканчивает на точке естественно; ограничивает ответ
        # num_predict, а не стоп-токены.
        conv = self._convert_messages(messages)
        # qwen3: мягкое отключение размышлений (/no_think в system) — модель
        # перестаёт писать скрытый <think>…</think> (десятки секунд впустую)
        if self.fast and self._is_thinking_model() and conv:
            for m in conv:
                if m.get("role") == "system":
                    sc = str(m.get("content") or "")
                    if "/no_think" not in sc:
                        m["content"] = sc.rstrip() + "\n/no_think"
                    break
        payload = {
            "model": self.model(),
            "messages": conv,
            "stream": bool(stream),
            "options": options,
            "keep_alive": self.keep_alive,
        }
        if self.fast and self._is_thinking_model():
            payload["think"] = False
        use_tools = bool(tools) and self._tools_ok is not False
        if use_tools:
            payload["tools"] = tools
        return payload

    def warmup(self) -> None:
        """Прогрев при старте: веса модели поднимаются в память заранее,
        чтобы первая реплика хозяина не ждала загрузку с диска."""
        try:
            if self.requested_model == "auto":
                self.resolve_model()
            opts = {
                "num_ctx": max(512, min(int(self.num_ctx or 2048), 2048)),
                "num_predict": 1,
            }
            if self.num_gpu is not None and self.num_gpu >= 0:
                opts["num_gpu"] = self.num_gpu
            msg = "пинг /no_think" if (self.fast and self._is_thinking_model()) else "пинг"
            payload = {
                "model": self.model(),
                "messages": [{"role": "user", "content": msg}],
                "stream": False,
                "options": opts,
                "keep_alive": self.keep_alive,
            }
            if self.fast and self._is_thinking_model():
                payload["think"] = False
            self._post(payload, timeout=(4, 60))
            log.info("Модель %s прогрета (в памяти)", self.model())
        except Exception as e:
            log.info("Прогрев не удался (не страшно): %s", e)

    def _parse_msg(self, msg: dict, allowed_names: set[str] | None = None) -> tuple[str, list[dict]]:
        content = strip_reasoning(strip_think(msg.get("content") or ""))
        tcs = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function", {})
            raw_args = fn.get("arguments")
            if isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args)
                except Exception:
                    parsed_args = {}
            else:
                parsed_args = raw_args
            tcs.append({
                "id": f"call_{i}",
                "name": fn.get("name", ""),
                "args": parsed_args if isinstance(parsed_args, dict) else {},
            })
        if not tcs and content and (allowed_names is None or allowed_names):
            # v0.26.1: coder-модели (qwen2.5-coder — модель хозяина) не отдают
            # нативный function-calling в Ollama: вместо tool_calls они ПИШУТ
            # JSON-вызов в текст ответа, и он прилетал в чат как «код»
            # (жалоба: «при уточнении погоды он выдаёт код»). Разбираем сами.
            content, tcs = self._json_tool_calls(content, allowed_names=allowed_names)
        return content, [tc for tc in tcs if tc["name"]]

    @staticmethod
    def _json_tool_calls(
        content: str,
        allowed_names: set[str] | None = None,
    ) -> tuple[str, list[dict]]:
        """Текст-ответ как JSON-вызов → настоящий tool_call (иначе как было).

        Понимает форматы coder-моделей:
          {"name": "get_weather", "arguments": {...}}
          {"name": "get_weather", "parameters": {...}}
          {"function": {"name": ..., "arguments": "…json…"}}
          [{...}, {...}] — несколько вызовов, с ```json-обёрткой или без.
        Если передан allowed_names, отсеивает неизвестные имена — чтобы
        пользовательские примеры JSON с ключами "name"/"parameters" не
        превращались в фейковые вызовы инструментов.
        """
        if allowed_names is not None and not allowed_names:
            return content, []
        text = (content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text).strip()
        if not text or text[0] not in "[{":
            return content, []
        try:
            data = json.loads(text)
        except Exception:                       # noqa: BLE001 — это просто текст
            return content, []
        items = data if isinstance(data, list) else [data]
        out: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                return content, []
            fn = it.get("function") if isinstance(it.get("function"), dict) else it
            name = str(fn.get("name") or it.get("tool") or "").strip()
            if allowed_names is not None and name not in allowed_names:
                return content, []
            args = fn.get("arguments", fn.get("parameters", it.get("args", {})))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:               # noqa: BLE001
                    args = {}
            if name and isinstance(args, dict):
                out.append({"id": f"call_{len(out)}", "name": name, "args": args})
        if not out:
            return content, []
        return "", out

    def _check_garbage(self, content: str, tcs: list[dict]) -> None:
        # бессвязный поток повторов («коллава колава…») — не показываем и
        # не запоминаем: пусть отвечает следующий мозг
        if content and not tcs and looks_like_garbage(content):
            self._garbage_streak = getattr(self, "_garbage_streak", 0) + 1
            raise FallbackNeeded(
                f"Модель {self.model()} выдала бессвязный текст (зациклилась). "
                "Обычно это модель зрения (moondream, llava) — она описывает "
                "картинки, но не умеет разговаривать. Поставьте чат-модель: "
                "ollama pull qwen2.5:3b — и выберите её в Настройках.")
        self._garbage_streak = 0

    def _post_stream(self, payload: dict, on_delta,
                     _no_continue: bool = False,
                     cancel_event=None) -> tuple[str, list[dict]]:
        """Потоковый вызов: каждый кусочек ответа сразу уходит в панель.

        Если модель решит вызвать действие (tool_calls) — все накопленные
        дельты отменяются (on_delta(None)), чтобы в чате не осталось мусора.
        """
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Остановлено пользователем")
        try:
            r = requests.post(f"{self.base_url}/api/chat", json=payload,
                              stream=True, timeout=(10, 300))
        except requests.exceptions.ConnectionError:
            if _try_boot_ollama(self.base_url):
                try:                                      # одна повторная попытка
                    r = requests.post(f"{self.base_url}/api/chat", json=payload,
                                      stream=True, timeout=(10, 300))
                except requests.exceptions.ConnectionError:
                    raise FallbackNeeded(
                        f"Ollama не запущена ({self.base_url})")
            else:
                raise FallbackNeeded(f"Ollama не запущена ({self.base_url})")
        except requests.exceptions.Timeout:
            raise FallbackNeeded("Ollama отвечает слишком долго")
        if r.status_code != 200:
            err_body = (r.text or "")[:300]
            try:
                r.close()
            except Exception:
                pass
            if r.status_code == 400 and payload.get("tools") and "tool" in err_body.lower():
                self._tools_ok = False
                log.warning("Модель %s не поддерживает tools в потоке — повтор без них", self.model())
                no_tools_pl = dict(payload)
                no_tools_pl.pop("tools", None)
                return self._post_stream(no_tools_pl, on_delta, _no_continue=_no_continue, cancel_event=cancel_event)
            raise FallbackNeeded(
                f"Ollama: HTTP {r.status_code}: {err_body[:200]}")
        content_parts: list[str] = []
        tcs: list[dict] = []
        cancelled = False
        done_reason = ""
        _allowed_names = {
            str((t.get("function") or {}).get("name") or "")
            for t in (payload.get("tools") or [])
            if isinstance(t, dict)
        }
        try:
            for line in r.iter_lines():
                if cancel_event is not None and cancel_event.is_set():
                    raise GenerationCancelled("Остановлено пользователем")
                if not line:
                    continue
                try:
                    chunk = json.loads(line.decode("utf-8", "ignore"))
                except Exception:
                    continue
                msg = chunk.get("message") or {}
                if msg.get("tool_calls"):
                    parsed = self._parse_msg(msg, allowed_names=_allowed_names)
                    tcs = parsed[1]
                    if not cancelled:
                        cancelled = True
                        try:
                            on_delta(None)
                        except Exception:
                            pass
                    continue
                piece = msg.get("content") or ""
                if piece:
                    content_parts.append(piece)
                    if not cancelled:
                        # v0.30.4: передаём только НОВЫЙ кусок (инкремент),
                        # а не полный накопленный текст. Раньше на каждый
                        # токлен срабатывал _flush_chat в панели, который
                        # пересобирает ВСЕ HTML-пузырьки диалога — для
                        # длинного ответа это O(n²) и тормозит поток.
                        try:
                            on_delta(piece)
                        except Exception:
                            pass
                done_reason = chunk.get("done_reason") or done_reason
                if chunk.get("done"):
                    break
        finally:
            try:
                r.close()
            except Exception:
                pass
        content = strip_reasoning(strip_think("".join(content_parts)))
        if not tcs and content and _allowed_names:
            # v0.26.1: тот же JSON-вызов, но пришедший в потоке: в чате он уже
            # начал печататься — отменяем дельты и превращаем его в действие.
            content, tcs = self._json_tool_calls(content, allowed_names=_allowed_names)
            if tcs and not cancelled:
                cancelled = True
                try:
                    on_delta(None)
                except Exception:                     # noqa: BLE001
                    pass
        if not content and not tcs:
            raise FallbackNeeded("Пустой ответ модели (возможно, включён режим размышления)")
        if not tcs:
            self._check_garbage(content, tcs)
        # v0.32.0: автопродолжение — если обрыв по лимиту токенов (done_reason
        # == "length"), продолжаем ответ, пока модель не закончит или не
        # достигнет предела продолжений. Длинные задачи (книги, код,
        # саморазвитие) не обрываются на полуслове.
        if not tcs and done_reason == "length" and not _no_continue:
            content, _continued = self._continue_truncated(
                content, payload, on_delta, cancelled, cancel_event=cancel_event)
            if not _continued:
                raise FallbackNeeded(
                    "Контекст переполнен — автопродолжение не удалось. "
                    "Увеличьте num_ctx в настройках мозга.")
        return content, tcs

    def _continue_truncated(self, content: str, payload: dict,
                            on_delta, cancelled: bool,
                            cancel_event=None) -> tuple[str, bool]:
        """Автопродолжение ответа, обрывшегося по лимиту токенов.

        Сохраняет исходные system и последние user-сообщения, чтобы модель
        не теряла контекст запроса при автопродолжении.
        """
        max_rounds = getattr(self, "_continue_max", 4)
        base_msgs = [
            m for m in (payload.get("messages") or [])
            if isinstance(m, dict) and m.get("role") in ("system", "user")
        ][-4:]
        continued = False
        for _ in range(max_rounds):
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("Остановлено пользователем")
            cont_payload = dict(payload)
            cont_payload["stream"] = True
            cont_payload.pop("tools", None)   # продолжение — без вызовов действий
            cont_payload.pop("think", None)
            cont_payload["messages"] = base_msgs + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": "Продолжи ответ с того места, где он оборвался. Не повторяй уже написанное, сразу продолжи мысль."},
            ]
            try:
                sub_content, sub_tcs = self._post_stream(
                    cont_payload, on_delta, _no_continue=True, cancel_event=cancel_event)
            except GenerationCancelled:
                raise
            except FallbackNeeded:
                break
            if not sub_tcs and not sub_content:
                break
            if not sub_tcs:
                content = content + sub_content
                continued = True
                if len(sub_content) < 10:
                    break
            else:
                break
        return content, continued

    def chat_for_api(self, messages: list[dict], *, temperature=None, max_tokens=None) -> str:
        """Run a non-streaming API request without the assistant's chat heuristics."""
        model = self.requested_model
        if not model or model.lower() == "auto":
            raise ValueError("An explicit Ollama model is required")
        payload = {"model": model, "messages": self._convert_messages(messages), "stream": False}
        options = {}
        if temperature is not None:
            options["temperature"] = float(temperature)
        if max_tokens is not None:
            options["num_predict"] = min(max(1, int(max_tokens)), 32768)
        if options:
            payload["options"] = options
        def request_message(request_payload):
            response = self._post(request_payload, timeout=(5, 80))
            if response.status_code != 200:
                # Do not expose upstream bodies; they may contain user data or paths.
                raise FallbackNeeded(f"Ollama HTTP {response.status_code}")
            message = response.json().get("message") or {}
            if message.get("tool_calls"):
                raise FallbackNeeded("Ollama returned tool calls for a text request")
            return message

        message = request_message(payload)
        content = str(message.get("content") or "")
        if not content.strip() and str(message.get("thinking") or "").strip():
            # Short compatibility probes can spend their budget on reasoning alone.
            # Retry just once with the same model and limit, without returning reasoning.
            message = request_message({**payload, "think": False})
            content = str(message.get("content") or "")
        if not content.strip():
            raise FallbackNeeded("Ollama returned no text")
        return content

    def chat(self, messages: list[dict], tools: list[dict] | None,
             on_delta=None, cancel_event=None,
             temperature: float | None = None) -> tuple[str, list[dict]]:
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Остановлено пользователем")
        use_tools = bool(tools) and self._tools_ok is not False
        if on_delta is not None:
            try:
                payload = self._build_payload(messages, tools, stream=True, temperature=temperature)
                r0 = self._post_stream(payload, on_delta, cancel_event=cancel_event)
                if use_tools and self._tools_ok is None:
                    self._tools_ok = True
                return r0
            except GenerationCancelled:
                raise
            except FallbackNeeded as e:
                if any(k in str(e) for k in ("HTTP", "Пустой", "бессвязн", "переполн")):
                    raise
                log.warning("Стриминг не удался (%s) — повторяю без потока", e)
        payload = self._build_payload(messages, tools, stream=False, temperature=temperature)
        _allowed_names = {
            str((t.get("function") or {}).get("name") or "")
            for t in (payload.get("tools") or [])
            if isinstance(t, dict)
        }
        r = self._post(payload)
        if r.status_code != 200:
            body = (r.text or "")[:300]
            if "think" in payload and "think" in body.lower():
                payload.pop("think", None)
                r = self._post(payload)
                if r.status_code == 200:
                    msg = r.json().get("message", {})
                    return self._parse_msg(msg, allowed_names=_allowed_names)
            if use_tools and "tool" in body.lower():
                self._tools_ok = False
                log.warning("Модель %s не поддерживает tools — повтор без них", self.model())
                payload.pop("tools", None)
                _allowed_names = set()
                r = self._post(payload)
                if r.status_code != 200:
                    raise FallbackNeeded(
                        f"Ollama: HTTP {r.status_code}: {(r.text or '')[:200]}")
            else:
                raise FallbackNeeded(f"Ollama: HTTP {r.status_code}: {body}")
        elif use_tools:
            self._tools_ok = True
        resp = r.json()
        msg = resp.get("message", {})
        done_reason = resp.get("done_reason", "")
        content, tcs = self._parse_msg(msg, allowed_names=_allowed_names)
        if not content and not tcs:
            raise FallbackNeeded("Пустой ответ модели (возможно, включён режим размышления)")
        self._check_garbage(content, tcs)
        if not tcs and done_reason == "length":
            content, _continued = self._continue_truncated(
                content, payload, None, False, cancel_event=cancel_event)
            if not _continued:
                raise FallbackNeeded(
                    "Контекст переполнен — автопродолжение не удалось. "
                    "Увеличьте num_ctx в настройках мозга.")
        return content, tcs
