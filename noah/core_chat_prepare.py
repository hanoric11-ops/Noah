"""Pre-model shortcuts, user tone, and answer-cache preparation."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChatPreparation:
    messages: list[dict]
    query_user: str
    want_lang: str
    cache_key: str
    early_response: Any = None


def prepare_chat_turn(
    self: Any,
    messages: list[dict],
    scope_profile: str | None,
    scope_tier: str | None,
    has_attachments: bool,
    bypass_cache: bool,
    *,
    bus: Any,
    quick_reply: Callable[..., Any],
    app_data_dir: Callable[..., Any],
    hashlib_module: Any,
) -> ChatPreparation:
    """Resolve local responses and prepare scoped cache identity before model I/O."""
    def _early(response: Any) -> ChatPreparation:
        return ChatPreparation(
            messages=messages,
            query_user=query_user,
            want_lang=want_lang,
            cache_key="",
            early_response=response,
        )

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
        quick = quick_reply(query_user, has_prev_assistant=_has_prev_asst)
        if quick:
            return _early({"role": "assistant", "content": quick})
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
                return _early({"role": "assistant", "content": off_res.reply})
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
    _ctx_sig = hashlib_module.sha256(
        str(_prev_ctx[-1].get("content", "")).encode("utf-8", errors="ignore")
    ).hexdigest()[:12] if _prev_ctx else "root"
    _u_hash = hashlib_module.sha256(last_user.encode("utf-8", errors="ignore")).hexdigest()[:16] if last_user else ""
    cache_key = (
        f"{prof_val}::m={_cache_model}::p={_persona_slug}::c={len(_prev_ctx)}:{_ctx_sig}::{_u_hash}"
        if (last_user and not has_attachments and not bypass_cache)
        else ""
    )
    if cache_key:
        cached = self._answer_cache_get(cache_key)
        if cached is not None:
            return _early({"role": "assistant", "content": cached})

    return ChatPreparation(
        messages=messages,
        query_user=query_user,
        want_lang=want_lang,
        cache_key=cache_key,
    )
