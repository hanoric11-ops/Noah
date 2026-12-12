"""Runtime orchestration for Noah's model-backed chat turns."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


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
    _quick_reply = quick_reply
    _needs_russian_retry = needs_russian_retry
    _user_asked_cjk = user_asked_cjk
    _CJK_RE_CORE = cjk_regex
    hashlib = hashlib_module
    time = time_module
    bus = getattr(self, "_bus", None)

    # v0.32.0 «Скорость как у Алисы»: быстрый путь для простых фраз
    # (приветствие, благодарность, подтверждение) — без вызова мозга,
    # мгновенный ответ. Также кеш повторных ответов.
    last_user = ""
    last_user_idx = -1
    for idx_m in range(len(messages) - 1, -1, -1):
        if messages[idx_m].get("role") == "user":
            last_user = str(messages[idx_m].get("content", "") or "").strip().lower()
            last_user_idx = idx_m
            break
    query_user = last_user
    if has_attachments:
        if "\n\n[прикреплённые файлы]\n" in query_user:
            query_user = query_user.split("\n\n[прикреплённые файлы]\n", 1)[0].strip()
        elif query_user.startswith("проанализируй прикреплённые файлы:\n\n"):
            query_user = "проанализируй прикреплённые файлы."
    want_lang = self._active_language()
    # Простые фразы — быстрый ответ без мозга (отключено при активной карточке
    # личности, вложениях и не-русском языке, чтобы вложения всегда анализировались).
    try:
        from noah import personas as _personas_mod
        _persona_slug = _personas_mod.active_slug() or ""
    except Exception:
        _persona_slug = ""
    _has_prev_asst = any(
        m.get("role") == "assistant"
        for m in (messages[:last_user_idx] if last_user_idx > 0 else [])
    )
    if not bypass_cache and want_lang == "ru" and query_user and len(query_user) < 40 and not _persona_slug and not has_attachments:
        quick = _quick_reply(query_user, has_prev_assistant=_has_prev_asst)
        if quick:
            return {"role": "assistant", "content": quick}
    if not bypass_cache and scope_tier in (None, "owner") and query_user and not _persona_slug and not has_attachments:
        try:
            from noah.offline_commands import match_and_execute_offline
            from noah.home_widgets import HomeWidgetsStore
            _hw_store = HomeWidgetsStore(
                data_dir=getattr(self, "_home_widgets_dir", None),
                profile=str(scope_profile or getattr(self, "_profile", "default") or "default"),
            )
            off_res = match_and_execute_offline(
                query_user,
                has_attachments=has_attachments,
                persona_slug=_persona_slug,
                park_fn=lambda title: _hw_store.park_task(title),
                resume_fn=lambda: _hw_store.resume_task(),
            )
            if off_res is not None and off_res.matched:
                if bus is not None and off_res.hud:
                    try:
                        payload = {
                            "type": "home.widgets",
                            "action": off_res.action,
                            "hud": off_res.hud,
                        }
                        if off_res.action in ("offline_keep_awake_on", "offline_keep_awake_off"):
                            payload["enabled"] = (off_res.action == "offline_keep_awake_on")
                        elif off_res.action in ("offline_park_task", "offline_resume_task"):
                            payload.update(_hw_store.snapshot())
                        elif off_res.action == "offline_timer_start":
                            from noah.island_tools import get_timer_manager
                            active_t, _ = get_timer_manager().snapshot()
                            payload["timers"] = active_t
                        elif off_res.action.startswith("offline_media_") or off_res.action == "offline_now_playing":
                            from noah.media_control import get_media_status
                            payload["media"] = get_media_status(force=False)
                        elif off_res.action in ("offline_app_mute", "offline_app_volume"):
                            from noah.media_control import list_app_audio_sessions
                            payload["sessions"] = list_app_audio_sessions()
                        bus.send(payload)
                    except Exception:
                        pass
                return {"role": "assistant", "content": off_res.reply}
        except Exception:
            pass
    # Обновить настроение/тон компаньона по живому сообщению (только владелец)
    if scope_tier in (None, "owner") and query_user and not _persona_slug:
        try:
            from noah.companion_life import CompanionLifeEngine
            _cl_cfg = (self._config.get("companion_life") if isinstance(getattr(self, "_config", None), dict) else None)
            _cl_dir = getattr(self, "_home_widgets_dir", None) or app_data_dir()
            _cl_eng = CompanionLifeEngine(
                _cl_dir,
                profile=str(scope_profile or getattr(self, "_profile", "default") or "default"),
                config=_cl_cfg,
            )
            _cached_metrics = getattr(self, "_last_proactive_metrics", None)
            _mood_res = _cl_eng.update_mood_from_interaction(query_user, metrics=_cached_metrics)
            _hint = str(_mood_res.get("empathy_hint") or "").strip() or _cl_eng.prompt_tone_hint(query_user)
            if _hint and messages and isinstance(messages[0], dict) and messages[0].get("role") == "system":
                messages = list(messages)
                messages[0] = {**messages[0], "content": f"{messages[0].get('content', '')}\n[Тон ответа: {_hint}]"}
        except Exception:
            pass
    # Кеш ответов (последние 100 вопросов, TTL 5 мин, изолирован по профилю, личности, модели и предыдущему ходу)
    prof_val = scope_profile or getattr(self, "_profile", "default") or "default"
    try:
        _rinfo = self._router.info() if hasattr(self._router, "info") else {}
    except Exception:
        _rinfo = {}
    _cache_model = str((_rinfo or {}).get("chat_model") or (_rinfo or {}).get("local_model") or "")
    _dial_hist = [m for m in messages if m.get("role") in ("user", "assistant")]
    _prev_ctx = _dial_hist[:-1]
    while (
        len(_prev_ctx) >= 2
        and _prev_ctx[-1].get("role") == "assistant"
        and _prev_ctx[-2].get("role") == "user"
        and str(_prev_ctx[-2].get("content", "") or "").strip().lower() == last_user
    ):
        _prev_ctx = _prev_ctx[:-2]
    _ctx_sig = hashlib.sha256(
        str(_prev_ctx[-1].get("content", "")).encode("utf-8", errors="ignore")
    ).hexdigest()[:12] if _prev_ctx else "root"
    _u_hash = hashlib.sha256(last_user.encode("utf-8", errors="ignore")).hexdigest()[:16] if last_user else ""
    cache_key = (
        f"{prof_val}::m={_cache_model}::p={_persona_slug}::c={len(_prev_ctx)}:{_ctx_sig}::{_u_hash}"
        if (last_user and not has_attachments and not bypass_cache)
        else ""
    )
    if cache_key:
        cached = self._answer_cache_get(cache_key)
        if cached is not None:
            return {"role": "assistant", "content": cached}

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
        rounds = 0
        denied_in_turn: set[str] = set()
        unconfirmed_in_turn: set[str] = set()
        wl_blocked_notes: list[str] = []
        while tcs and self._action_execute is not None and rounds < 3:
            if _cancel_ev is not None and _cancel_ev.is_set():
                return {"role": "assistant",
                        "content": "Генерация остановлена пользователем.",
                        "cancelled": True}
            rounds += 1
            tool_results = []
            for tc in tcs:
                name = str(tc.get("name") or "")
                args = tc.get("args") or {}
                if not name:
                    continue
                if _allowed_names is not None and name not in _allowed_names:
                    out = f"Инструмент «{name}» недоступен для уровня «{scope_tier}»."
                    journal_log("ядро", "tool_denied", detail=f"{name}:{scope_tier}")
                    tool_results.append({
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or "call_0"),
                        "content": out,
                    })
                    continue
                if name in denied_in_turn:
                    out = (f"Пользователь уже отклонил действие «{name}» в этом запросе. "
                           "НЕ вызывай его повторно, кратко сообщи об отмене.")
                    tool_results.append({
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or "call_0"),
                        "content": out,
                    })
                    continue
                try:
                    from noah.actions import effective_risk
                    risk = effective_risk(name, args, self._config)
                except Exception:
                    try:
                        from noah.actions import REGISTRY
                        act = REGISTRY.get(name)
                        risk = act.risk_for(args) if act is not None else "safe"
                    except Exception:
                        risk = "safe"
                if risk == "deny":
                    denied_in_turn.add(name)
                    out = (f"Действие «{name}» запрещено настройками разрешений пользователя.")
                    journal_log("ядро", "tool_denied_policy", detail=name)
                elif risk == "confirm":
                    approved = self._request_confirm_via_bus(name, args)
                    if approved is True:
                        unconfirmed_in_turn.discard(name)
                        if bus is not None:
                            try:
                                bus.send({"type": "chat.status", "state": "acting", "tool_name": name, "detail": f"выполняю {name}…"})
                            except Exception:
                                pass
                        out = str(self._action_execute(name, args))
                        journal_log("ядро", "tool_call_confirmed", detail=name)
                    elif approved is False:
                        unconfirmed_in_turn.discard(name)
                        denied_in_turn.add(name)
                        out = (f"Пользователь отклонил действие «{name}». "
                               "Не запрашивай его повторно.")
                        journal_log("ядро", "tool_confirm_denied", detail=name)
                    else:
                        unconfirmed_in_turn.add(name)
                        out = (f"Действие «{name}» требует подтверждения пользователя. "
                               "Не выполняй его молча: спроси разрешение и "
                               "дождись согласия человека.")
                        journal_log("ядро", "tool_confirm_needed", detail=name)
                elif name == "job_search" and scope_profile:
                    if bus is not None:
                        try:
                            bus.send({"type": "chat.status", "state": "acting", "tool_name": name, "detail": f"выполняю {name}…"})
                        except Exception:
                            pass
                    _scoped_args = dict(args)
                    if scope_tier in ("verified", "unverified") or not _scoped_args.get("profile"):
                        _scoped_args["profile"] = scope_profile
                    out = str(self._action_execute(name, _scoped_args))
                    journal_log("ядро", "tool_call", detail=f"{name}:{scope_tier or 'owner'}")
                else:
                    if bus is not None:
                        try:
                            bus.send({"type": "chat.status", "state": "acting", "tool_name": name, "detail": f"выполняю {name}…"})
                        except Exception:
                            pass
                    out = str(self._action_execute(name, args))
                    journal_log("ядро", "tool_call", detail=name)
                if bus is not None and name in ("keep_awake", "island_timer", "teach_me_guide", "music_control", "app_volume_mixer"):
                    try:
                        if name == "keep_awake":
                            from noah.island_tools import get_keep_awake_controller
                            bus.send({"type": "home.widgets", "action": "keep_awake", **get_keep_awake_controller().status()})
                        elif name == "island_timer":
                            from noah.island_tools import get_timer_manager
                            active_t, finished_t = get_timer_manager().snapshot()
                            bus.send({"type": "home.widgets", "action": "timers_list", "timers": active_t, "finished": finished_t})
                        elif name == "teach_me_guide":
                            from noah.teach_overlay import get_teach_engine
                            bus.send({"type": "teach.state", "action": "sync", **get_teach_engine().snapshot()})
                        elif name == "music_control":
                            from noah.media_control import get_media_status
                            bus.send({"type": "home.widgets", "action": "media", "media": get_media_status(force=False)})
                        elif name == "app_volume_mixer":
                            from noah.media_control import list_app_audio_sessions
                            bus.send({"type": "home.widgets", "action": "app_mixer_list", "sessions": list_app_audio_sessions()})
                    except Exception:
                        pass
                _out_l = out.lower()
                _tc_ok = not any(m in _out_l for m in ("ошибка", "недоступ", "отклон", "запрещ", "не внесён в белые списки"))
                _trace_tools.append({"name": name, "ok": _tc_ok, "error": "" if _tc_ok else out[:160]})
                if "не внесён в белые списки" in _out_l or "not in the guardian whitelist" in _out_l:
                    wl_blocked_notes.append(out)
                tool_results.append({
                    "role": "tool",
                    "tool_call_id": str(tc.get("id") or "call_0"),
                    "content": out,
                })
            if not tool_results:
                break
            messages = messages + [
                {"role": "assistant",
                 "content": text_response or "выполнить действие",
                 "tool_calls": tcs},
            ] + tool_results
            if _cancel_ev is not None and _cancel_ev.is_set():
                return {"role": "assistant",
                        "content": "Генерация остановлена пользователем.",
                        "cancelled": True}
            if bus is not None:
                try:
                    bus.send({"type": "chat.status", "state": "thinking", "detail": "анализирую результат…"})
                except Exception:
                    pass
            _on_delta(None)
            response = self._router.chat(
                messages=messages,
                tools=tools,
                role="main",
                on_delta=_on_delta,
                **_chat_kw,
            )
            text_response = response[0]
            tcs = response[1] if len(response) > 1 else []
            # Если модель упорно вызывает уже отклонённое действие — выходим без повторных диалогов
            if tcs and all(str(tc.get("name") or "") in denied_in_turn for tc in tcs):
                tcs = []
                if not (text_response or "").strip():
                    text_response = "Хорошо, действие отменено."

        if wl_blocked_notes:
            _tr_l = (text_response or "").lower()
            if "белые списк" not in _tr_l and "whitelist" not in _tr_l:
                text_response = ((text_response or "").strip() + ("\n\n" if (text_response or "").strip() else "") + wl_blocked_notes[-1])

        if tcs:
            # Если цикл завершился по лимиту 3 шагов (а не из-за неподтверждённых действий),
            # просим модель подвести итог пользователю по уже собранным результатам.
            _need_confirm_tcs = [
                tc for tc in tcs
                if str(tc.get("name") or "") in unconfirmed_in_turn
            ]
            _other_tcs = [
                tc for tc in tcs
                if str(tc.get("name") or "") not in unconfirmed_in_turn
                and str(tc.get("name") or "") not in denied_in_turn
            ]
            if rounds >= 3 and _other_tcs and not (_cancel_ev is not None and _cancel_ev.is_set()):
                try:
                    _on_delta(None)
                    _synth_msgs = messages + [{
                        "role": "system",
                        "content": (
                            "Достигнут лимит шагов инструментов. Ответь пользователю итоговым текстом "
                            "на основе уже полученных результатов действий, без вызова новых инструментов."
                        ),
                    }]
                    _synth_resp = self._router.chat(
                        messages=_synth_msgs,
                        tools=None,
                        role="main",
                        on_delta=_on_delta,
                        **_chat_kw,
                    )
                    if _synth_resp and str(_synth_resp[0] or "").strip():
                        text_response = str(_synth_resp[0])
                except Exception:
                    pass
                tcs = _need_confirm_tcs
            if tcs:
                confirm_names = sorted({
                    str(tc.get("name") or "?") for tc in tcs
                    if tc.get("name") and str(tc.get("name") or "") in unconfirmed_in_turn
                })
                other_names = sorted({
                    str(tc.get("name") or "?") for tc in tcs
                    if tc.get("name")
                    and str(tc.get("name") or "") not in unconfirmed_in_turn
                    and str(tc.get("name") or "") not in denied_in_turn
                })
                if confirm_names:
                    text_response = (
                        (text_response or "").strip()
                        + ("\n" if (text_response or "").strip() else "")
                        + f"[Ной] Не выполнил действие(я): {', '.join(confirm_names)} — требуется подтверждение пользователя."
                    )
                elif other_names and not str(text_response or "").strip():
                    text_response = (
                        f"[Ной] Достигнут лимит шагов инструментов ({', '.join(other_names)}). "
                        "Уточните запрос, чтобы продолжить."
                    )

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
