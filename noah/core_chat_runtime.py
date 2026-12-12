"""Runtime orchestration for Noah's model-backed chat turns."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from noah.core_chat_prepare import prepare_chat_turn
from noah.core_chat_tools import run_tool_rounds


def run_chat_turn(
    self: Any,
    messages: list[dict],
    scope_profile: str | None = None,
    scope_tier: str | None = None,
    has_attachments: bool = False,
    bypass_cache: bool = False,
    temperature: float | None = None,
    bus_rid: str | None = None,
    bus_session: str | None = None,
    *,
    quick_reply: Callable[..., Any],
    needs_russian_retry: Callable[..., Any],
    user_asked_cjk: Callable[..., Any],
    cjk_regex: Any,
    app_data_dir: Callable[..., Any],
    journal_log: Callable[..., Any],
    hashlib_module: Any,
    time_module: Any,
) -> str | dict:
    """Execute shortcuts, model/tool rounds, tracing and response recovery."""
    _needs_russian_retry = needs_russian_retry
    _user_asked_cjk = user_asked_cjk
    _CJK_RE_CORE = cjk_regex
    time = time_module
    bus = getattr(self, "_bus", None)

    # v0.32.0 «Скорость как у Алисы»: быстрый путь для простых фраз
    # (приветствие, благодарность, подтверждение) — без вызова мозга,
    # мгновенный ответ. Также кеш повторных ответов.
    prepared = prepare_chat_turn(
        self,
        messages,
        scope_profile,
        scope_tier,
        has_attachments,
        bypass_cache,
        bus=bus,
        quick_reply=quick_reply,
        app_data_dir=app_data_dir,
        hashlib_module=hashlib_module,
    )
    if prepared.early_response is not None:
        return prepared.early_response
    messages = prepared.messages
    query_user = prepared.query_user
    want_lang = prepared.want_lang
    cache_key = prepared.cache_key

    _first_tok_marked = [False]
    try:
        from noah.voice_director import get_latency_profiler as _get_lp
        _lp = _get_lp()
        _lp.mark("llm_start")
    except Exception:
        _lp = None

    def _on_delta(chunk: str | None) -> None:
        if chunk and not _first_tok_marked[0] and _lp is not None:
            _first_tok_marked[0] = True
            try:
                _lp.mark("llm_first_token")
            except Exception:
                pass
        if bus is None:
            return
        try:
            if chunk is None:
                # сброс потока (tool_calls обнаружены) — панель чистит
                pkt_d: dict = {"type": "chat.delta", "text": "", "reset": True}
                if bus_rid:
                    pkt_d["rid"] = str(bus_rid)
                if bus_session:
                    pkt_d["session"] = str(bus_session)
                bus.send(pkt_d)
            elif chunk:
                pkt_d = {"type": "chat.delta", "text": str(chunk)}
                if bus_rid:
                    pkt_d["rid"] = str(bus_rid)
                if bus_session:
                    pkt_d["session"] = str(bus_session)
                bus.send(pkt_d)
        except Exception:
            pass

    _trace_t0 = time.perf_counter()
    _trace_tools: list[dict] = []
    _trace_provider = ""
    _trace_model = ""
    _trace_prof = self._detect_task_profile(query_user)

    def _record_helix_trace(*, status: str, resp_text: str = "", err: str = "", flags: list[str] | None = None) -> None:
        try:
            hcfg = (self._config or {}).get("helix") or {}
            if not hcfg.get("trace_enabled", True):
                return
            from noah.helix.traces import get_trace_recorder
            get_trace_recorder().record(
                channel="chat",
                tier=str(scope_tier or "owner"),
                profile=str(scope_profile or getattr(self, "_profile", "default")),
                task_profile=_trace_prof,
                model=_trace_model or "",
                provider=_trace_provider or "",
                latency_ms=(time.perf_counter() - _trace_t0) * 1000.0,
                prompt_text=query_user[:800],
                response_text=resp_text,
                tool_calls=_trace_tools,
                guardrail_flags=flags or [],
                status=status,
                error_detail=err,
            )
        except Exception:
            pass

    try:
        tools = self._tools_schema or None
        _allowed_names = None
        if scope_tier == "unverified":
            _allowed_names = {"web_search", "get_weather", "list_skills"}
        elif scope_tier == "verified":
            _allowed_names = {"web_search", "get_weather", "list_skills", "job_search"}
        if tools and _allowed_names is not None:
            tools = [t for t in tools if (t.get("function") or {}).get("name") in _allowed_names] or None
        elif tools:
            tools = self._select_tools_for_query(tools, query_user, has_attachments=has_attachments)
        # v0.33.25 «Адаптивный мозг» (§6): если в конфиге заданы
        # routes, переключаем модель под задачу (код→llama3,
        # сложное→qwen, простое→glm). Без routes — без изменений.
        if getattr(self._router, "routes", None):
            try:
                self._router.route_task(query_user)
            except Exception:
                pass
        _cancel_ev = getattr(self, "_chat_cancel_event", None)
        import inspect as _insp
        _sig_params = _insp.signature(self._router.chat).parameters
        _chat_kw = {"cancel_event": _cancel_ev} if (
            _cancel_ev is not None and "cancel_event" in _sig_params
        ) else {}
        if "task_profile" in _sig_params:
            _chat_kw["task_profile"] = _trace_prof
        if "unlimited" in _sig_params:
            _chat_kw["unlimited"] = bool(
                ((self._config.get("brains") or {}).get("unlimited_heavy_mode", False))
            )
        if temperature is not None and "temperature" in _sig_params:
            _chat_kw["temperature"] = float(temperature)
        response = self._router.chat(
            messages=messages,
            tools=tools,
            role="main",
            on_delta=_on_delta,
            **_chat_kw,
        )
        text_response = response[0]
        tcs = response[1] if len(response) > 1 else []
        _trace_provider = str(response[2] if len(response) > 2 else "")
        try:
            _trace_model = str(self._router.info().get("chat_model") or self._router.info().get("local_model") or "")
        except Exception:
            _trace_model = ""

        # исполнение действий, которые вызвал мозг (максимум 3 круга)
        _tool_result = run_tool_rounds(
            self,
            messages,
            tools,
            text_response,
            tcs,
            _allowed_names=_allowed_names,
            scope_profile=scope_profile,
            scope_tier=scope_tier,
            bus=bus,
            _cancel_ev=_cancel_ev,
            _chat_kw=_chat_kw,
            _on_delta=_on_delta,
            _trace_tools=_trace_tools,
            journal_log=journal_log,
        )
        if _tool_result.cancelled_response is not None:
            return _tool_result.cancelled_response
        text_response = _tool_result.text_response
        tcs = _tool_result.tool_calls

        # Языковая защита: при языке "ru" переводим свалившийся английский/китайский ответ,
        # при другом языке очищаем случайные CJK-артефакты (если пользователь не просил CJK)
        if (text_response and _needs_russian_retry(text_response, query_user, want_lang)
                and not (_cancel_ev is not None and _cancel_ev.is_set())):
            try:
                _on_delta(None)
                fix_msgs = [
                    {
                        "role": "system",
                        "content": (
                            "Ты отвечаешь пользователю СТРОГО ТОЛЬКО НА РУССКОМ ЯЗЫКЕ (кириллицей). "
                            "Перепиши следующий черновик ответа на живом, понятном русском языке. "
                            "Нельзя оставлять китайские иероглифы или целые фразы на английском."
                        ),
                    },
                    {"role": "user", "content": f"Вопрос пользователя: {query_user[:300]}\n\nЧерновик ответа: {text_response[:1500]}"},
                ]
                fixed_resp = self._router.chat(
                    messages=fix_msgs,
                    tools=None,
                    role="main",
                    on_delta=_on_delta,
                    **_chat_kw,
                )
                if fixed_resp and str(fixed_resp[0] or "").strip():
                    text_response = str(fixed_resp[0])
            except Exception:
                pass
        if want_lang != "zh" and not _user_asked_cjk(query_user) and text_response and _CJK_RE_CORE.search(text_response):
            _fallback_msg = (
                "Готов помочь — уточните запрос по-русски."
                if want_lang == "ru"
                else "Ready to help — please clarify your request."
            )
            text_response = _CJK_RE_CORE.sub("", text_response).strip() or _fallback_msg

        if not str(text_response or "").strip():
            _record_helix_trace(status="error", err="empty_model_response")
            return {
                "role": "assistant",
                "content": "Модель вернула пустой ответ. Попробуйте переформулировать запрос или нажать «Вариант».",
                "ok": False,
            }

        if cache_key and text_response and not _trace_tools and not tcs:
            self._answer_cache_put(cache_key, text_response)
        _record_helix_trace(status="ok", resp_text=str(text_response or ""))
        _ret_msg: dict = {"role": "assistant", "content": text_response}
        if _trace_tools or _trace_model:
            _ret_msg["trace"] = {
                "tools": list(_trace_tools),
                "elapsed_ms": round((time.perf_counter() - _trace_t0) * 1000.0, 1),
                "provider": _trace_provider,
                "model": _trace_model,
                "profile": _trace_prof,
            }
        return _ret_msg
    except Exception as exc:
        _record_helix_trace(status="error", err=f"{type(exc).__name__}: {exc}")
        if type(exc).__name__ == "GenerationCancelled":
            return {"role": "assistant",
                    "content": "Генерация остановлена пользователем.",
                    "cancelled": True}
        try:
            from noah.supervisor import find_whitelist_block_in_exception
            blk = find_whitelist_block_in_exception(exc)
            if blk is not None:
                return {"role": "assistant", "content": str(blk)}
        except Exception:
            pass
        _exc_str = str(exc)
        if "не внесён в белые списки" in _exc_str.lower() or "not in the guardian whitelist" in _exc_str.lower():
            return {"role": "assistant", "content": _exc_str}
        error_msg = f"Ошибка ядра при обращении к мозгу: {type(exc).__name__}: {exc}"
        if self._journal_file:
            journal_log("ядро", "error_router_chat", detail=error_msg, level="e")
        # v0.29.6: хозяин должен видеть ПРИЧИНУ молчания прямо в чате.
        _s = str(exc)
        _low = _s.lower()
        hint = ""
        if "ни один мозг" in _low:
            hint = ("\n\nВключите мозг в настройках: локальный (Ollama) или "
                    "облачный провайдер, затем задайте вопрос снова.")
        elif "переполнен" in _low or "context" in _low and "переполн" in _low:
            # v0.32.0: контекст переполнен — автопродолжение не удалось.
            # Показываем причину и рекомендации, чтобы пользователь
            # мог продолжить без потери процесса.
            cur_ctx = 0
            cur_pred = 0
            try:
                cur_ctx = int(self._config.get("brains", {}).get("local", {}).get("num_ctx", 4096))
                cur_pred = int(self._config.get("brains", {}).get("local", {}).get("num_predict", 16384))
            except Exception:
                pass
            hint = (
                "\n\n**Контекст переполнен** — модель физически не может "
                "принять весь диалог. Автопродолжение не удалось.\n\n"
                f"Текущие значения: контекст (num_ctx) = {cur_ctx}, "
                f"лимит ответа (num_predict) = {cur_pred}.\n\n"
                "**Что сделать, чтобы продолжить:**\n"
                "1. **Увеличьте контекст** — в Настройки → Локальный мозг → "
                "«Контекст (num_ctx)» поставьте 32768 или 65536.\n"
                "2. **Используйте «Новый диалог»** — очистит контекст, и "
                "Ной продолжит с чистого листа (старые факты остаются в "
                "долговременной памяти).\n"
                "3. **Разбейте задачу** — если пишите книгу или большой код, "
                "давайте Нойу по частям: «напиши следующую главу», "
                "«продолжи код с того места, где оборвался».\n"
                "4. **Включите сжатие контекста** — Ной автоматически "
                "суммирует старые сообщения, но при очень длинном диалоге "
                "может не хватить места — новый диалог решает это."
            )
        elif any(k in _low for k in ("connection", "refused", "отказано",
                                     "max retries", "timed out", "timeout",
                                     "11434", "failed to establish")):
            hint = ("\n\nПохоже, локальный мозг (Ollama) не запущен. "
                    "Откройте программу Ollama и проверьте модель командой "
                    "`ollama list` (нужна qwen3.5:9b), затем задайте вопрос снова.")
        return {"role": "assistant", "content": f"[ОШИБКА] {error_msg[:500]}{hint}", "ok": False}
