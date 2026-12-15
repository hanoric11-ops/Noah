"""Провайдер для локального llama.cpp сервера (в т.ч. форк PrismML / Ternary-Bonsai).

Работает через OpenAI-совместимый эндпоинт `llama-server` (по умолчанию
http://127.0.0.1:8080/v1 или http://127.0.0.1:8081/v1 для роли selfdev).
API-ключ не требуется (`requires_api_key = False`), облачные маршруты и
списки моделей Groq/OpenRouter никогда не вызываются.
"""
from __future__ import annotations

import json
import logging
import os
import time
from urllib.parse import urlparse

from noah.brains.ollama_local import FallbackNeeded, GenerationCancelled, strip_think
from noah.brains.openai_cloud import OpenAICompatProvider, ROLE_LABELS


class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests."""

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()

log = logging.getLogger("noah.brain.llamacpp")


class LlamaCppProvider(OpenAICompatProvider):
    """Локальный OpenAI-совместимый провайдер поверх llama-server."""

    name = "llamacpp"
    supports_streaming = True
    requires_api_key = False

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8080/v1",
        model: str = "Qwen3-4B-Q4_K_M.gguf",
        provider: str = "llamacpp",
        role: str = "",
        temperature: float = 0.7,
        max_tokens: int | None = None,
        timeout_s: int | None = None,
    ) -> None:
        super().__init__(
            provider=provider,
            api_key="",
            model=model,
            base_url=base_url,
            role=role,
        )
        self.temperature = float(temperature if temperature is not None else 0.7)
        self.max_tokens = int(max_tokens) if max_tokens else None
        self.timeout_s = int(timeout_s) if timeout_s else (240 if role == "selfdev" else 120)
        self._resolved_model: str | None = None

    def _effective_model(self) -> str:
        """Разрешить модель при 'auto'/пустом значении через /models или локальный GGUF."""
        req = str(self.model or "").strip()
        if req and req.lower() != "auto":
            return req
        if self._resolved_model:
            return self._resolved_model
        avail = self._get_available_models()
        if avail:
            self._resolved_model = avail[0]
            return avail[0]
        try:
            from noah.modelstore import model_path_for_selected
            mp = model_path_for_selected()
            if mp is not None:
                self._resolved_model = mp.stem
                return self._resolved_model
        except Exception:
            pass
        return req or "local-gguf"

    def label(self) -> str:
        """Короткое имя провайдера для логов и UI."""
        role = ROLE_LABELS.get(self.role)
        mname = self._effective_model()
        return (
            f"{role} · llama.cpp · {mname}"
            if role
            else f"локально · llama.cpp · {mname}"
        )

    def _headers(self) -> dict:
        return {"Content-Type": "application/json"}

    def warmup(self) -> None:
        """Прогреть llama.cpp-сервер коротким пингом при старте (без падений)."""
        try:
            url = f"{self.base_url.rstrip('/')}/chat/completions"
            requests.post(
                url,
                json={
                    "model": self._effective_model(),
                    "messages": [{"role": "user", "content": "пинг"}],
                    "max_tokens": 1,
                    "stream": False,
                },
                timeout=(5, 30),
            )
            log.info("llama.cpp %s прогрет", self._effective_model())
        except Exception as e:
            log.debug("Прогрев llama.cpp не удался (не страшно): %s", e)

    def _sampling_overrides(self) -> dict:
        """Рекомендуемые параметры сэмплинга из каталога моделей (напр. Ternary-Bonsai)."""
        try:
            from noah.modelstore import spec_for_model
            spec = spec_for_model(self._effective_model())
            if spec is None:
                return {}
            out: dict = {}
            if spec.recommended_temp is not None and self.role == "selfdev":
                out["temperature"] = spec.recommended_temp
            if spec.recommended_top_p is not None:
                out["top_p"] = spec.recommended_top_p
            if spec.recommended_top_k is not None:
                out["top_k"] = spec.recommended_top_k
            return out
        except Exception:
            return {}

    def _stream_chat(self, url: str, payload: dict, on_delta,
                     cancel_event=None) -> tuple[str, list[dict]]:
        payload = dict(payload)
        payload["stream"] = True
        try:
            r = requests.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=(8, self.timeout_s),
                stream=True,
            )
        except requests.exceptions.RequestException as e:
            raise FallbackNeeded(f"Локальный llama.cpp сервер недоступен: {e.__class__.__name__}")
        if r.status_code != 200:
            err_txt = (r.text or "")[:300]
            if r.status_code == 400 and payload.get("tools"):
                log.warning(
                    "llama.cpp HTTP 400 при стриме с tools (%s) — повторяю без tools",
                    err_txt[:140],
                )
                no_tools = dict(payload)
                no_tools.pop("tools", None)
                return self._stream_chat(url, no_tools, on_delta, cancel_event=cancel_event)
            raise FallbackNeeded(f"llama.cpp HTTP {r.status_code}: {err_txt[:200]}")
        r.encoding = "utf-8"

        parts: list[str] = []
        tcs_raw: dict[int, dict] = {}
        cancelled_stream = False
        try:
            for raw_item in r.iter_lines(decode_unicode=False):
                if cancel_event is not None and cancel_event.is_set():
                    raise GenerationCancelled("Остановлено пользователем")
                if not raw_item:
                    continue
                raw_line = raw_item.decode("utf-8", errors="replace") if isinstance(raw_item, (bytes, bytearray)) else str(raw_item)
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                data_s = line[5:].strip()
                if data_s == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_s)
                except Exception:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                if delta.get("tool_calls"):
                    if not cancelled_stream:
                        cancelled_stream = True
                        if on_delta is not None:
                            try:
                                on_delta(None)
                            except Exception:
                                pass
                txt = delta.get("content")
                if txt:
                    parts.append(txt)
                    if on_delta is not None and not cancelled_stream:
                        try:
                            on_delta(txt)
                        except Exception:
                            pass
                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0) or 0)
                    slot = tcs_raw.setdefault(idx, {"id": tc.get("id") or f"call_{idx}", "name": "", "args": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        slot["args"] += str(fn["arguments"])
        finally:
            try:
                r.close()
            except Exception:
                pass

        content = strip_think("".join(parts))
        tcs: list[dict] = []
        for idx in sorted(tcs_raw):
            slot = tcs_raw[idx]
            if not slot["name"]:
                continue
            try:
                args = json.loads(slot["args"]) if slot["args"] else {}
            except Exception:
                args = {}
            tcs.append({"id": slot["id"], "name": slot["name"], "args": args})
        if not content and not tcs:
            raise FallbackNeeded("Пустой ответ локального llama.cpp")
        return content, tcs

    def _maybe_lazy_start_server(self, cancel_event=None) -> bool:
        """Лениво поднять локальный llama-server, если он был отложен (напр. при cloud_first)."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        if self.role not in ("", "main"):
            return False
        try:
            parsed = urlparse(self.base_url)
            host = (parsed.hostname or "").lower()
            port = int(parsed.port or 8080)
        except Exception:
            return False
        if host not in ("127.0.0.1", "localhost"):
            return False
        try:
            from noah import llama_ops
            if not llama_ops.OPS:
                return False
            if llama_ops.is_up(port, timeout=0.4):
                return True
            info = llama_ops.ensure_for_config()
            if not info.get("started"):
                return False
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    return False
                if llama_ops.is_up(int(info.get("port") or port), timeout=0.4):
                    return True
                time.sleep(0.35)
        except Exception:
            return False
        return False

    def chat(self, messages: list[dict], tools: list[dict] | None,
             on_delta=None, cancel_event=None,
             temperature: float | None = None) -> tuple[str, list[dict]]:
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Остановлено пользователем")

        url = f"{self.base_url.rstrip('/')}/chat/completions"
        temp_val = float(self.temperature if temperature is None else temperature)
        payload: dict = {
            "model": self._effective_model(),
            "messages": self._convert_messages(messages),
            "temperature": temp_val,
            "stream": False,
        }
        payload.update(self._sampling_overrides())
        if temperature is not None:
            payload["temperature"] = temp_val
        if self.max_tokens:
            payload["max_tokens"] = self.max_tokens
        if tools:
            payload["tools"] = tools

        if on_delta is not None:
            try:
                return self._stream_chat(url, payload, on_delta, cancel_event=cancel_event)
            except FallbackNeeded as e:
                if "недоступ" in str(e).lower() and self._maybe_lazy_start_server(cancel_event=cancel_event):
                    return self._stream_chat(url, payload, on_delta, cancel_event=cancel_event)
                raise

        try:
            r = requests.post(
                url,
                headers=self._headers(),
                json=payload,
                timeout=(8, self.timeout_s),
            )
        except requests.exceptions.RequestException as e:
            if self._maybe_lazy_start_server(cancel_event=cancel_event):
                try:
                    r = requests.post(
                        url,
                        headers=self._headers(),
                        json=payload,
                        timeout=(8, self.timeout_s),
                    )
                except requests.exceptions.RequestException as e2:
                    raise FallbackNeeded(f"Локальный llama.cpp сервер недоступен: {e2.__class__.__name__}")
            else:
                raise FallbackNeeded(f"Локальный llama.cpp сервер недоступен: {e.__class__.__name__}")
        if r.status_code != 200:
            err_txt = (r.text or "")[:300]
            if r.status_code == 400 and tools:
                log.warning(
                    "llama.cpp HTTP 400 с tools (%s) — повторяю запрос без tools",
                    err_txt[:140],
                )
                return self.chat(
                    messages,
                    tools=None,
                    on_delta=on_delta,
                    cancel_event=cancel_event,
                    temperature=temperature,
                )
            raise FallbackNeeded(f"llama.cpp HTTP {r.status_code}: {err_txt[:200]}")
        try:
            return self._parse_ok(r)
        except FallbackNeeded as e:
            raise FallbackNeeded(str(e).replace("Облако", "llama.cpp"))

    def _model_exists(self, model_name: str) -> bool:
        """Проверяет наличие модели на сервере llama.cpp."""
        return model_name in self._get_available_models()

    def _get_available_models(self) -> list[str]:
        """Получает список доступных моделей с сервера llama.cpp (OpenAI data[] или models[])."""
        try:
            response = requests.get(
                f"{self.base_url.rstrip('/')}/models",
                timeout=5,
            )
            if response.status_code == 200:
                models_data = response.json()
                out: list[str] = []
                for item in models_data.get("data") or []:
                    if isinstance(item, dict) and item.get("id"):
                        out.append(str(item["id"]))
                for item in models_data.get("models") or []:
                    if isinstance(item, dict) and item.get("name"):
                        out.append(str(item["name"]))
                return out
            log.warning("Не удалось получить список моделей: HTTP %s", response.status_code)
            return []
        except Exception as e:
            log.warning("Ошибка при получении списка моделей: %s", e)
            return []
