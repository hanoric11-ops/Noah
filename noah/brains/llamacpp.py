"""Провайдер для llama.cpp сервера.

Этот провайдер использует OpenAI‑совместимый эндпоинт, который предоставляется
llama.cpp (см. https://github.com/ggerganov/llama.cpp).  Для работы нужно
запустить сервер по адресу ``http://127.0.0.1:8080`` (по умолчанию), а затем
вызывать его через ``/chat/completions``.  В отличие от локального Ollama
провайдера, здесь ключа не требуется – а значит, в ``api_key`` передаём пустую
строку.

Параметры:
  * ``base_url`` – базовый URL сервера, например ``http://127.0.0.1:8080/v1``.
  * ``model`` – название модели в формате, который понимает llama.cpp.
  * ``provider`` – можно задать произвольную строку; она используется только для
    логирования и в сообщениях об ошибках.

Пример использования в config.json:
```json
"cloud": {
    "enabled": true,
    "provider": "llamacpp",
    "api_key": "",
    "model": "qwen2.5-coder-14b-16k",
    "base_url": "http://127.0.0.1:8080/v1"
}
```
"""

from noah.brains.openai_cloud import OpenAICompatProvider, ROLE_LABELS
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

import logging

log = logging.getLogger("noah.brain.llamacpp")


class LlamaCppProvider(OpenAICompatProvider):
    """Провайдер, работающий с OpenAI‑совместимым API llama.cpp.

    Локальный сервер llama.cpp не требует API-ключа, поэтому
    ``requires_api_key`` переопределён в ``False`` — иначе унаследованный
    ``chat()`` из ``OpenAICompatProvider`` сразу бросал бы
    ``FallbackNeeded("Не задан API-ключ облака")``.
    """

    name = "llamacpp"
    supports_streaming = True
    # Локальный сервер llama.cpp не требует авторизации.
    requires_api_key = False

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8080/v1",
        model: str = "qwen2.5-coder-14b-16k",
        provider: str = "llamacpp",
    ) -> None:
        # ``api_key`` оставляем пустым – сервер llama.cpp не требует авторизации.
        super().__init__(provider=provider, api_key="", model=model, base_url=base_url)

    def label(self) -> str:
        """Короткое имя провайдера для логов (локально, а не «облако»)."""
        role = ROLE_LABELS.get(self.role)
        return (
            f"{role} · llama.cpp · {self.model}"
            if role
            else f"локально · llama.cpp · {self.model}"
        )

    def warmup(self) -> None:
        """Прогреть llama.cpp-сервер коротким пингом при старте (без падений)."""
        try:
            url = f"{self.base_url.rstrip('/')}/chat/completions"
            requests.post(
                url,
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": "пинг"}],
                    "max_tokens": 1,
                    "stream": False,
                },
                timeout=(5, 30),
            )
            log.info("llama.cpp %s прогрет", self.model)
        except Exception as e:
            log.debug("Прогрев llama.cpp не удался (не страшно): %s", e)

    def _model_exists(self, model_name: str) -> bool:
        """Проверяет наличие модели на сервере llama.cpp."""
        try:
            # Получаем список моделей с сервера
            response = requests.get(
                f"{self.base_url}/models",
                timeout=5
            )
            if response.status_code == 200:
                models_data = response.json()
                # Ищем модель в списке доступных моделей
                available_models = [model_info.get("name") for model_info in models_data.get("models", [])]
                return model_name in available_models
            else:
                log.warning(f"Не удалось получить список моделей: HTTP {response.status_code}")
                return False
        except Exception as e:
            log.warning(f"Ошибка при проверке модели {model_name}: {e}")
            return False

    def _get_available_models(self) -> list[str]:
        """Получает список доступных моделей с сервера llama.cpp."""
        try:
            response = requests.get(
                f"{self.base_url}/models",
                timeout=5
            )
            if response.status_code == 200:
                models_data = response.json()
                return [model_info.get("name") for model_info in models_data.get("models", [])]
            else:
                log.warning(f"Не удалось получить список моделей: HTTP {response.status_code}")
                return []
        except Exception as e:
            log.warning(f"Ошибка при получении списка моделей: {e}")
            return []
