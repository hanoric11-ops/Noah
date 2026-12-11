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
import ipaddress
import logging
import re
import threading
import time
from urllib.parse import urlsplit

from noah.brains.ollama_local import OllamaProvider, FallbackNeeded, GenerationCancelled
from noah.brains.llamacpp import LlamaCppProvider
from noah.brains.openai_cloud import OpenAICompatProvider

log = logging.getLogger("noah.router")

# 13–19 цифр, допускаются пробелы и дефисы между группами
_CARD_RE = re.compile(r"(?:\d[ -]?){13,19}\d")

ROLES = ("search", "selfdev", "planner", "guard")
TASK_PROFILES = ("chat", "code", "appgen", "studio", "rag", "planner", "selfdev", "guard")


class BrainError(Exception):
    """Ни один мозг не смог ответить."""


class Router:
    def __init__(self, brains_cfg: dict | None = None, privacy_cfg: dict | None = None,
                 helix_cfg: dict | None = None):
        self.route_mode = (brains_cfg or {}).get("route_mode", "local_first")
        self.privacy_block_cards = bool((privacy_cfg or {}).get("block_cloud_on_card_numbers", True))
        self.unlimited_heavy_mode = bool((brains_cfg or {}).get("unlimited_heavy_mode", False))
        self.switchyard_cfg: dict = dict((helix_cfg or {}).get("switchyard") or {})
        if not self.switchyard_cfg and isinstance((brains_cfg or {}).get("switchyard"), dict):
            self.switchyard_cfg = dict((brains_cfg or {}).get("switchyard") or {})

        local_cfg = (brains_cfg or {}).get("local", {})
        cloud_cfg = (brains_cfg or {}).get("cloud", {})
        self._local_cfg = local_cfg
        self.task_models: dict[str, dict] = {
            str(k).lower(): dict(v)
            for k, v in ((brains_cfg or {}).get("task_models") or {}).items()
            if isinstance(v, dict)
        }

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
                    num_predict=local_cfg.get("num_predict", 3072),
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

    def model_for_task(self, text: str, task_profile: str = "",
                       unlimited: bool | None = None) -> dict:
        """Адаптивный выбор модели для задачи с учётом бюджета VRAM (или без лимита)."""
        task = self.classify_task(text)
        base_model = self._model_of(self.local) or ""
        unlim = self.unlimited_heavy_mode if unlimited is None else bool(unlimited)
        if task_profile:
            tm = self.task_models.get(str(task_profile).lower()) or {}
            tm_local = str(tm.get("local_model") or "").strip()
            if tm.get("mode") == "local" and tm_local:
                return {"task": task, "profile": task_profile, "model": tm_local,
                        "source": "task_models", "unlimited": unlim}
        try:
            from noah.ipw import get_tracker
            rec = get_tracker().recommend_model(
                task_type=task,
                routes=self.routes,
                local_model=base_model,
                budget_gb=getattr(self, "vram_budget_gb", 5.5),
                unlimited=unlim,
            )
            if rec.get("source") in ("ipw_vram_guard", "unlimited"):
                return rec
        except Exception:
            pass
        model = self.routes.get(task, "")
        if model:
            return {"task": task, "model": model, "source": "routes", "unlimited": unlim}
        return {"task": task, "model": base_model, "source": "local", "unlimited": unlim}

    def select_adaptive_backend(self, task_profile: str = "chat", query: str = "",
                                unlimited: bool | None = None) -> dict:
        """Вернуть адаптивную рекомендацию бэкенда для заданного профиля задачи."""
        from noah.ipw import recommend_model_for_task
        unlim = self.unlimited_heavy_mode if unlimited is None else bool(unlimited)
        installed: list[str] = []
        try:
            if self.local and hasattr(self.local, "list_models"):
                installed = list(self.local.list_models() or [])
        except Exception:
            installed = []
        return recommend_model_for_task(
            task_profile,
            query=query,
            cfg={"brains": self._brains_cfg},
            installed_models=installed,
            unlimited=unlim,
        )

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
            "unlimited_heavy_mode": self.unlimited_heavy_mode,
            "local_model": self._model_of(self.local),
            # v0.27.0: какая модель реально отвечает в чате (роль main)
            "chat_model": self._model_of(self._local_for_role("main")),
            "roles": {role: model for role, model in self.role_models.items()},
            "routes": dict(self.routes),
            "task_models": dict(self.task_models),
            "task_profiles": list(TASK_PROFILES),
            "vram_budget_gb": getattr(self, "vram_budget_gb", 5.5),
            "ipw": ipw_summary,
            "cloud_enabled": self.cloud is not None,
            "cloud_model": self.cloud.model if self.cloud else None,
            "specialists": {role: (p.model if p else None)
                            for role, p in self.specialists.items()},
            "switchyard": dict(getattr(self, "switchyard_cfg", None) or {}),
        }

    def switchyard_decide(self, query: str, task_profile: str = "chat"):
        """Выбрать модель по стратегиям NeMo Switchyard (random_routing / stage_router / capability_router)."""
        from noah.helix.switchyard import choose_route

        sw = getattr(self, "switchyard_cfg", None) or {}
        cap_m = str(sw.get("capable_model") or (self.cloud.model if self.cloud else "") or self._model_of(self.local) or "")
        eff_m = str(sw.get("efficient_model") or self._model_of(self.local) or cap_m)
        return choose_route(
            query,
            capable_model=cap_m,
            efficient_model=eff_m,
            strategy=str(sw.get("strategy") or "capability_router"),
            strong_probability=float(sw.get("strong_probability", 0.8) or 0.8),
            confidence_threshold=float(sw.get("confidence_threshold", 0.65) or 0.65),
            task_profile=task_profile,
        )

    def _local_for_role(self, role: str, task_profile: str = "",
                        unlimited: bool = False) -> OllamaProvider | LlamaCppProvider | None:
        """Локальный мозг для роли/профиля задачи: отдельная модель (Ollama или llama.cpp)."""
        base = self.local
        if base is None:
            return None
        tm = self.task_models.get(str(task_profile or role).lower()) or {}
        model = str(tm.get("local_model") or "").strip() if tm.get("mode") in ("local", "auto") else ""
        if not model:
            model = self.role_models.get(task_profile or role, "") or self.role_models.get(role, "")
        if (not model or model.lower() == "auto" or model == self._model_of(base)) and not unlimited:
            return base
        eff_model = model if (model and model.lower() != "auto") else (self._model_of(base) or "auto")
        cache_key = f"{task_profile or role}:{eff_model}:{'u' if unlimited else 'std'}"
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
                        model=eff_model,
                        role=task_profile or role,
                        temperature=float(lc.get("temperature", 0.7) or 0.7),
                        max_tokens=16384 if unlimited else (int(lc.get("num_predict") or 0) or None),
                        timeout_s=360 if unlimited else None,
                    )
                else:
                    num_ctx = max(16384, int(lc.get("num_ctx", 8192) or 8192)) if unlimited else lc.get("num_ctx", 8192)
                    num_pred = max(8192, int(lc.get("num_predict", 3072) or 3072)) if unlimited else int(lc.get("num_predict") or 3072)
                    prov = OllamaProvider(
                        base_url=lc.get("base_url", "http://localhost:11434"),
                        model=eff_model,
                        num_ctx=num_ctx,
                        temperature=lc.get("temperature", 0.7),
                        keep_alive=lc.get("keep_alive", "1h"),
                        num_predict=num_pred,
                        fast=False if unlimited else bool(lc.get("fast", True)),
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

    @staticmethod
    def _is_loopback_provider(provider) -> bool:
        """Разрешить для чувствительных данных только endpoint текущего устройства."""
        try:
            parsed = urlsplit(str(getattr(provider, "base_url", "") or "").strip())
            host = str(parsed.hostname or "").casefold()
            if parsed.scheme.lower() not in ("http", "https") or not host:
                return False
            if host == "localhost" or host.endswith(".localhost"):
                return True
            return ipaddress.ip_address(host).is_loopback
        except (TypeError, ValueError):
            return False

    def _cloud_for_profile(self, task_profile: str):
        """Облачный провайдер для профиля задачи (если задан отдельный provider/model)."""
        if not task_profile:
            return self.cloud
        tm = self.task_models.get(str(task_profile).lower()) or {}
        if tm.get("mode") != "cloud":
            return self.cloud
        cloud_cfg = self._brains_cfg.get("cloud") or {}
        prov_name = str(tm.get("cloud_provider") or cloud_cfg.get("provider") or "").strip()
        mod_name = str(tm.get("cloud_model") or cloud_cfg.get("model") or "").strip()
        api_key = str(cloud_cfg.get("api_key") or "").strip()
        if not api_key and self.cloud is None:
            return None
        if self.cloud is not None and (not prov_name or prov_name == self.cloud.provider) and (not mod_name or mod_name == self.cloud.model):
            return self.cloud
        if api_key and prov_name:
            try:
                return OpenAICompatProvider(
                    provider=prov_name,
                    api_key=api_key,
                    model=mod_name,
                    base_url=str(cloud_cfg.get("base_url") or ""),
                    role=task_profile,
                )
            except Exception:
                return self.cloud
        return self.cloud

    def _order(self, force_local: bool, local: OllamaProvider | None = None,
               task_profile: str = "") -> list:
        local = local if local is not None else self.local
        cloud = None if force_local else self._cloud_for_profile(task_profile)
        tm = self.task_models.get(str(task_profile or "").lower()) or {}
        tm_mode = str(tm.get("mode") or "auto").lower()
        if tm_mode == "cloud" and cloud is not None:
            order = [cloud, local]
        elif tm_mode == "local" and local is not None:
            order = [local, cloud] if self.route_mode != "local_only" else [local]
        elif self.route_mode == "cloud_first":
            order = [cloud, local]
        elif self.route_mode == "local_only":
            order = [local]
        else:  # local_first
            order = [local, cloud]
        return [p for p in order if p is not None]

    # ---------- основной вызов ----------
    def chat(self, messages: list[dict], tools: list[dict] | None,
             role: str = "main", on_delta=None,
             cancel_event=None, task_profile: str = "",
             unlimited: bool | None = None,
             temperature: float | None = None,
             local_only: bool = False) -> tuple[str, list[dict], str]:
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled("Остановлено пользователем")
        last_user = next((m for m in reversed(messages) if m.get("role") == "user"), {})
        user_text = str(last_user.get("content", ""))
        # Sensitive aggregates (e.g. opt-in desktop usage) can request a strict
        # local-only path; cloud specialists and cloud fallbacks are then excluded.
        force_local = bool(local_only) or (
            self.privacy_block_cards and self.has_card_data(user_text)
        )

        prof = str(task_profile or "").strip().lower()
        is_heavy = prof in ("code", "appgen", "studio", "rag", "planner", "selfdev") or role in ("selfdev", "planner")
        unlim = (self.unlimited_heavy_mode and is_heavy) if unlimited is None else bool(unlimited)

        # Локальная модель для роли/профиля (без лимита при unlim=True)
        local = self._local_for_role(role, task_profile=prof, unlimited=unlim)

        # специалист по роли идёт первым; локальный llama.cpp-специалист работает даже в local_only / при блокировке облака
        spec = self.specialists.get(role) if role != "main" else None
        spec_is_local = bool(spec is not None and not getattr(spec, "requires_api_key", True))
        order: list = []
        if spec is not None and (spec_is_local or (not force_local and self.route_mode != "local_only")):
            order.append(spec)
        base_order = self._order(force_local, local, task_profile=prof)
        sw_cfg = getattr(self, "switchyard_cfg", None) or {}
        sw_decision = None
        if bool(sw_cfg.get("enabled")) and role == "main" and len(base_order) >= 1:
            try:
                sw_decision = self.switchyard_decide(user_text, task_profile=prof or "chat")
                if sw_decision.tier == "capable" and not force_local and self.route_mode != "local_only" and self.cloud is not None:
                    base_order = [self.cloud] + [p for p in base_order if p is not self.cloud]
                elif sw_decision.tier == "efficient" and local is not None:
                    base_order = [local] + [p for p in base_order if p is not local]
            except Exception:
                sw_decision = None
        order += base_order
        if local_only:
            order = [p for p in order if self._is_loopback_provider(p)]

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
                _sig_p = {}
                try:
                    _sig_p = _insp.signature(provider.chat).parameters
                except Exception:
                    pass
                _kw = {}
                if "cancel_event" in _sig_p:
                    _kw["cancel_event"] = cancel_event
                if temperature is not None and "temperature" in _sig_p:
                    _kw["temperature"] = temperature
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
                # Каскадная эскалация NeMo Switchyard stage_router: при низкой уверенности ответа эскалируем к capable
                if (
                    sw_decision is not None
                    and sw_decision.escalate_if_low_confidence
                    and sw_decision.tier == "efficient"
                    and not tcs
                    and not force_local
                    and self.route_mode != "local_only"
                    and self.cloud is not None
                    and provider is not self.cloud
                ):
                    try:
                        from noah.helix.switchyard import should_escalate_stage
                        esc, _conf = should_escalate_stage(
                            user_text,
                            content,
                            confidence_threshold=float(sw_cfg.get("confidence_threshold", 0.65) or 0.65),
                        )
                        if esc:
                            import inspect as _insp2
                            _cloud_sig = {}
                            try:
                                _cloud_sig = _insp2.signature(self.cloud.chat).parameters
                            except Exception:
                                pass
                            _ckw = {}
                            if "cancel_event" in _cloud_sig:
                                _ckw["cancel_event"] = cancel_event
                            if temperature is not None and "temperature" in _cloud_sig:
                                _ckw["temperature"] = temperature
                            cap_content, cap_tcs = self.cloud.chat(messages, tools, **_ckw)
                            if str(cap_content or "").strip() or cap_tcs:
                                return cap_content, cap_tcs, f"{self.cloud.label()} (switchyard:escalated)"
                    except Exception:
                        pass
                return content, tcs, provider.label()
            except GenerationCancelled:
                raise
            except FallbackNeeded as e:
                errors.append(f"{provider.label()}: {e}")
                log.warning("Фолбэк: %s", e)
            except Exception as e:
                try:
                    from noah.supervisor import find_whitelist_block_in_exception
                    blk = find_whitelist_block_in_exception(e)
                    if blk is not None:
                        errors.append(f"{provider.label()}: {blk}")
                        log.warning("Блок белого списка у %s: %s", provider.label(), blk)
                        continue
                except Exception:
                    pass
                errors.append(f"{provider.label()}: {e.__class__.__name__}: {e}")
                log.exception("Ошибка провайдера %s", provider.label())
        if errors and all("не внесён в белые списки" in str(er).lower() or "not in the guardian whitelist" in str(er).lower() for er in errors):
            from noah.supervisor import WhitelistBlockedError
            raise WhitelistBlockedError(reason=errors[0])
        hint = ""
        if local_only:
            hint = " (для этого запроса облачные модели отключены)"
        elif force_local:
            hint = " (сообщение содержит конфиденциальные данные — облако заблокировано защитой)"
        raise BrainError("Не удалось получить ответ: " + " | ".join(errors) + hint)
