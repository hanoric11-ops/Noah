"""Маршрутизатор гибридного мозга Ной.

Правила роутинга (Фаза 1):
  • local_first  — локальный мозг основной, облако только если локальный не справился;
  • cloud_first  — облако для скорости, локальный — страховка;
  • local_only   — только локально (максимальная приватность).
Приватность: если сообщение похоже на банковскую карту — отправка в облако запрещена.

Фаза 4.6 «Три мозга»: помимо основного пути есть СПЕЦИАЛИСТЫ — отдельные
OpenAI-совместимые мозги по ролям:
  • search  — поиск в интернете и обобщение результатов;
  • selfdev — самоанализ, отчёты о развитии.
Если специалист не настроен или сбойнул — запрос идёт по обычному пути.
"""
import logging
import re
import threading
import time

from noah.brains.ollama_local import OllamaProvider, FallbackNeeded, GenerationCancelled
from noah.brains.llamacpp import LlamaCppProvider
from noah.brains.openai_cloud import OpenAICompatProvider

log = logging.getLogger("noah.router")

# 13–19 цифр, допускаются пробелы и дефисы между группами
_CARD_RE = re.compile(r"(?:\d[ -]?){13,19}\d")

ROLES = ("search", "selfdev", "planner")


class BrainError(Exception):
    """Ни один мозг не смог ответить."""


class Router:
    def __init__(self, brains_cfg: dict | None = None, privacy_cfg: dict | None = None):
        self.route_mode = (brains_cfg or {}).get("route_mode", "local_first")
        self.privacy_block_cards = bool((privacy_cfg or {}).get("block_cloud_on_card_numbers", True))

        local_cfg = (brains_cfg or {}).get("local", {})
        cloud_cfg = (brains_cfg or {}).get("cloud", {})
        self._local_cfg = local_cfg

        # v0.27.0 «Модели по ролям»: хозяин сам выбирает, какая модель для
        # какой работы (Настройки → Локальный мозг → Модели по ролям).
        # Пусто / "auto" — роль отвечает основной моделью.
        roles_cfg = (brains_cfg or {}).get("roles", {}) or {}
        self.role_models: dict[str, str] = {
            str(k): str(v or "").strip() for k, v in roles_cfg.items()
            if str(v or "").strip() and str(v).strip().lower() != "auto"
        }
        self._role_urls: dict[str, str] = {
            str(k): str(v or "").strip()
            for k, v in ((brains_cfg or {}).get("role_urls") or {}).items()
            if str(v or "").strip()
        }
        self._role_providers: dict[str, OllamaProvider | LlamaCppProvider] = {}
        self._brains_cfg = dict(brains_cfg or {})

        self.local: OllamaProvider | LlamaCppProvider | None = None
        if local_cfg.get("enabled", True):
            provider_type = local_cfg.get("provider", "ollama").lower()
            if provider_type == "llamacpp":
                self.local = LlamaCppProvider(
                    base_url=local_cfg.get("base_url", "http://127.0.0.1:8080/v1"),
                    model=local_cfg.get("model", "Qwen3-4B-Q4_K_M.gguf"),
                    temperature=float(local_cfg.get("temperature", 0.7) or 0.7),
                    max_tokens=int(local_cfg.get("num_predict") or 0) or None,
                )
            else:
                # Default to OllamaProvider
                self.local = OllamaProvider(
                    base_url=local_cfg.get("base_url", "http://localhost:11434"),
                    model=local_cfg.get("preferred_model", "auto"),
                    num_ctx=local_cfg.get("num_ctx", 8192),
                    temperature=local_cfg.get("temperature", 0.7),
                    keep_alive=local_cfg.get("keep_alive", "15m"),
                    num_predict=local_cfg.get("num_predict", 512),
                    fast=bool(local_cfg.get("fast", True)),
                    num_gpu=local_cfg.get("num_gpu"),
                )
        self.cloud: OpenAICompatProvider | None = None
        if cloud_cfg.get("enabled", False):
            self.cloud = OpenAICompatProvider(
                provider=cloud_cfg.get("provider", "groq"),
                api_key=cloud_cfg.get("api_key", ""),
                model=cloud_cfg.get("model", ""),
                base_url=cloud_cfg.get("base_url", ""),
            )

        # мозги-специалисты (роли: search, selfdev, planner) — облачные ИЛИ локальный llama.cpp
        self.specialists: dict[str, OpenAICompatProvider] = {}
        spec_cfg = (brains_cfg or {}).get("specialists", {})
        for role in ROLES:
            sc = spec_cfg.get(role, {})
            if not sc.get("enabled"):
                continue
            prov_name = str(sc.get("provider", "glm") or "glm").strip().lower()
            if prov_name == "llamacpp":
                try:
                    default_port = int(local_cfg.get("selfdev_port") or 8081) if role == "selfdev" else 8080
                    burl = str(sc.get("base_url") or "").strip() or f"http://127.0.0.1:{default_port}/v1"
                    smodel = str(sc.get("model") or "").strip() or str(local_cfg.get("model") or "Ternary-Bonsai-2.5-27B-Q2_0.gguf")
                    self.specialists[role] = LlamaCppProvider(
                        base_url=burl,
                        model=smodel,
                        role=role,
                    )
                except Exception:
                    log.exception("Локальный специалист %s (llamacpp) не создан", role)
            elif sc.get("api_key", "").strip():
                try:
                    self.specialists[role] = OpenAICompatProvider(
                        provider=sc.get("provider", "glm"),
                        api_key=sc.get("api_key", ""),
                        model=sc.get("model", ""),
                        base_url=sc.get("base_url", ""),
                        role=role,
                    )
                except Exception:
                    log.exception("Специалист %s не создан", role)

        # v0.33.25 «Оптимизация модели» (план §6): выбор модели по
        # типу задачи — простой→glm, сложный→qwen, код→llama3.
        # Конфиг: brains.routes = {simple: model, complex: model, code: model}.
        self.routes: dict[str, str] = {
            str(k).lower(): str(v or "").strip()
            for k, v in ((brains_cfg or {}).get("routes") or {}).items()
            if str(v or "").strip()
        }
        try:
            self.vram_budget_gb = float((brains_cfg or {}).get("vram_budget_gb", 5.5) or 5.5)
        except Exception:
            self.vram_budget_gb = 5.5

    # ---------- оптимизация: выбор модели по задаче ----------
    @staticmethod
    def classify_task(text: str) -> str:
        """Классификация задачи: 'code' / 'complex' / 'simple'."""
        t = str(text or "").lower()
        code_kw = ("код", "программ", "алгоритм", "функция", "class",
                   "def ", "python", "javascript", "провер", "рефактор",
                   "ошибк", "compile", "bug", "test", "git", "pu кодер")
        complex_kw = ("объясн", "посмотр", "анализ", "проект", "систем",
                      "архитектур", "архитектуру", "сравн",
                      "разработк", "дизайн", "план", "исслед")
        if any(k in t for k in code_kw):
            return "code"
        if any(k in t for k in complex_kw):
            return "complex"
        return "simple"

    def model_for_task(self, text: str) -> dict:
        """Адаптивный выбор модели для задачи с контролем бюджета VRAM 5–6 ГБ (IPW)."""
        task = self.classify_task(text)
        base_model = self._model_of(self.local) or ""
        try:
            from noah.ipw import get_tracker
            rec = get_tracker().recommend_model(
                task_type=task,
                routes=self.routes,
                local_model=base_model,
                budget_gb=getattr(self, "vram_budget_gb", 5.5),
            )
            if rec.get("source") == "ipw_vram_guard":
                return rec
        except Exception:
            pass
        model = self.routes.get(task, "")
        if model:
            return {"task": task, "model": model, "source": "routes"}
        return {"task": task, "model": base_model, "source": "local"}

    def route_task(self, text: str) -> str:
        """Преобразовать задачу: переключить локальную модель с учётом routes и VRAM."""
        sel = self.model_for_task(text)
        if sel["source"] not in ("routes", "ipw_vram_guard"):
            return f"Ротация: задача {sel['task']}, модель {sel['model']} (локальная)."
        cur = self._model_of(self.local) or ""
        if sel["model"] and sel["model"] != cur:
            self.reapply_model(sel["model"])
        if sel["source"] == "ipw_vram_guard":
            return (f"Ротация (VRAM-защита): задача {sel['task']} → лёгкая модель "
                    f"{sel['model']} (вместо {sel.get('downgraded_from', '?')}).")
        return (f"Ротация: задача {sel['task']} → модель "
                f"{sel['model']} (адаптивная оптимизация §6).")

    # ---------- информация для UI ----------
    def providers(self) -> list:
        return [p for p in (self.local, self.cloud) if p is not None]

    def local_models(self) -> list[str]:
        return self.local.list_models() if self.local else []

    @staticmethod
    def _model_of(provider) -> str | None:
        """Универсальное извлечение имени модели: работает и с методом, и с атрибутом-строкой."""
        if provider is None:
            return None
        m = provider.model
        return m() if callable(m) else str(m)

    def info(self) -> dict:
        ipw_summary = {}
        try:
            from noah.ipw import get_tracker
            ipw_summary = get_tracker().summary(budget_gb=getattr(self, "vram_budget_gb", 5.5))
        except Exception:
            ipw_summary = {}
        return {
            "route_mode": self.route_mode,
            "local_model": self._model_of(self.local),
            # v0.27.0: какая модель реально отвечает в чате (роль main)
            "chat_model": self._model_of(self._local_for_role("main")),
            "roles": {role: model for role, model in self.role_models.items()},
            "routes": dict(self.routes),
            "vram_budget_gb": getattr(self, "vram_budget_gb", 5.5),
            "ipw": ipw_summary,
            "cloud_enabled": self.cloud is not None,
            "cloud_model": self.cloud.model if self.cloud else None,
            "specialists": {role: (p.model if p else None)
                            for role, p in self.specialists.items()},
        }

    def _local_for_role(self, role: str) -> OllamaProvider | LlamaCppProvider | None:
        """Локальный мозг для роли: отдельная модель (Ollama или llama.cpp)."""
        base = self.local
        if base is None:
            return None
        model = self.role_models.get(role, "")
        if not model or model.lower() == "auto" or model == self._model_of(base):
            return base
        cache_key = f"{role}:{model}"
        prov = self._role_providers.get(cache_key)
        if prov is None:
            lc = self._local_cfg or {}
            try:
                if isinstance(base, LlamaCppProvider) or str(lc.get("provider", "")).lower() == "llamacpp":
                    role_port = int(lc.get("selfdev_port") or 8081) if role == "selfdev" else int(lc.get("port") or 8080)
                    burl = self._role_urls.get(role) or (
                        f"http://127.0.0.1:{role_port}/v1"
                        if role == "selfdev"
                        else str(lc.get("base_url") or "http://127.0.0.1:8080/v1")
                    )
                    prov = LlamaCppProvider(
                        base_url=burl,
                        model=model,
                        role=role,
                        temperature=float(lc.get("temperature", 0.7) or 0.7),
                        max_tokens=int(lc.get("num_predict") or 0) or None,
                    )
                else:
                    prov = OllamaProvider(
                        base_url=lc.get("base_url", "http://localhost:11434"),
                        model=model,
                        num_ctx=lc.get("num_ctx", 8192),
                        temperature=lc.get("temperature", 0.7),
                        keep_alive=lc.get("keep_alive", "1h"),
                        num_predict=lc.get("num_predict", 512),
                        fast=bool(lc.get("fast", True)),
                        num_gpu=lc.get("num_gpu"),
                    )
            except Exception:
                log.exception("Модель роли %s не создана", role)
                return base
            self._role_providers[cache_key] = prov
        return prov

    def prepare_role_server(self, role: str, cfg: dict | None = None) -> dict | None:
        """Если для роли задана локальная GGUF-модель под llama.cpp — поднять её сервер."""
        if role == "main":
            return None
        spec = self.specialists.get(role)
        if isinstance(spec, LlamaCppProvider):
            from noah.llama_server import ensure_role_server
            res = ensure_role_server(role, spec.model, cfg=cfg or {"brains": self._brains_cfg})
            if res.get("ok") and res.get("base_url"):
                spec.base_url = res["base_url"].rstrip("/")
            return res
        local_role = self._local_for_role(role)
        if isinstance(local_role, LlamaCppProvider) and local_role is not self.local:
            from noah.llama_server import ensure_role_server
            res = ensure_role_server(role, local_role.model, cfg=cfg or {"brains": self._brains_cfg})
            if res.get("ok") and res.get("base_url"):
                local_role.base_url = res["base_url"].rstrip("/")
            return res
        return None

    def reapply_model(self, preferred: str) -> None:
        if self.local:
            self.local.requested_model = preferred or "auto"
            self.local._resolved_model = None

    def warmup(self) -> None:
        """Прогрев локальной модели при старте (вес в память заранее)."""
        fn = getattr(self.local, "warmup", None)
        if callable(fn):
            fn()

    def warmup_async(self, delay_s: float = 0.0) -> threading.Thread | None:
        """Неблокирующий фоновый прогрев локального мозга при старте ядра."""
        if self.local is None or not callable(getattr(self.local, "warmup", None)):
            return None

        def _job():
            if delay_s > 0:
                time.sleep(delay_s)
            try:
                self.warmup()
            except Exception:
                pass

        t = threading.Thread(target=_job, daemon=True, name="noah-brain-warmup")
        t.start()
        return t

    # ---------- приватность ----------
    @staticmethod
    def has_card_data(text: str) -> bool:
        """Грубая, но консервативная проверка: длинные числовые последовательности."""
        return bool(text and _CARD_RE.search(text))

    def _order(self, force_local: bool, local: OllamaProvider | None = None) -> list:
        local = local if local is not None else self.local
        cloud = None if force_local else self.cloud
        if self.route_mode == "cloud_first":
            order = [cloud, local]
        elif self.route_mode == "local_only":
            order = [local]
        else:  # local_first
            order = [local, cloud]
        return [p for p in order if p is not None]

    # ---------- основной вызов ----------
    def chat(self, messages: list[dict], tools: list[dict] | None,
             role: str = "main", on_delta=None,
             cancel_event=None) -> tuple[str, list[dict], str]:
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Остановлено пользователем")
        last_user = next((m for m in reversed(messages) if m.get("role") == "user"), {})
        user_text = str(last_user.get("content", ""))
        force_local = self.privacy_block_cards and self.has_card_data(user_text)

        # v0.27.0: у роли может быть своя локальная модель (Настройки → роли)
        local = self._local_for_role(role)

        # специалист по роли идёт первым; локальный llama.cpp-специалист работает даже в local_only / при блокировке облака
        spec = self.specialists.get(role) if role != "main" else None
        spec_is_local = bool(spec is not None and not getattr(spec, "requires_api_key", True))
        order: list = []
        if spec is not None and (spec_is_local or (not force_local and self.route_mode != "local_only")):
            order.append(spec)
        order += self._order(force_local, local)

        if not order:
            raise BrainError(
                "Ни один мозг не включён. Проверьте настройки: локальный (Ollama) или облачный провайдер."
            )
        errors = []
        for provider in order:
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("Остановлено пользователем")
            t0 = time.monotonic()
            try:
                # стримим токены только с локальным мозгом (облако — цельным ответом)
                # и только если провайдер поддерживает on_delta
                import inspect as _insp
                _accepts_cancel = False
                try:
                    _accepts_cancel = "cancel_event" in _insp.signature(provider.chat).parameters
                except Exception:
                    pass
                _kw = {"cancel_event": cancel_event} if _accepts_cancel else {}
                if on_delta is not None:
                    supports_streaming = getattr(provider, 'supports_streaming', False)
                    if supports_streaming:
                        content, tcs = provider.chat(messages, tools, on_delta=on_delta, **_kw)
                    else:
                        content, tcs = provider.chat(messages, tools, **_kw)
                else:
                    content, tcs = provider.chat(messages, tools, **_kw)
                lat_s = time.monotonic() - t0
                try:
                    from noah.ipw import estimate_messages_tokens, _estimate_tokens, get_tracker
                    ptok = estimate_messages_tokens(messages)
                    ctok = _estimate_tokens(content) + (len(tcs or []) * 18)
                    get_tracker().record_inference(
                        provider=provider.label(),
                        model=str(self._model_of(provider) or "?"),
                        role=role,
                        task_type=self.classify_task(user_text),
                        prompt_tokens=ptok,
                        completion_tokens=ctok,
                        latency_s=lat_s,
                    )
                except Exception:
                    pass
                log.info("Ответ от %s", provider.label())
                return content, tcs, provider.label()
            except GenerationCancelled:
                raise
            except FallbackNeeded as e:
                errors.append(f"{provider.label()}: {e}")
                log.warning("Фолбэк: %s", e)
            except Exception as e:
                errors.append(f"{provider.label()}: {e.__class__.__name__}: {e}")
                log.exception("Ошибка провайдера %s", provider.label())
        hint = ""
        if force_local:
            hint = " (сообщение содержит конфиденциальные данные — облако заблокировано защитой)"
        raise BrainError("Не удалось получить ответ: " + " | ".join(errors) + hint)
