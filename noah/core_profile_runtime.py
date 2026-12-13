"""Profile resolution, bindings, switching, editing, and deletion."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def profiles_known(core: Any) -> list[str]:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    try:
        return [str(k) for k in (self._config.get("profiles", {})
                                 .get("known") or ["default"])]
    except Exception:
        return ["default"]


def profile_user_name(core: Any) -> str:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    try:
        data = (self._config.get("profiles", {}).get("data", {}) or {})
        return str(data.get(self._profile, {}).get("user_name", "") or "")
    except Exception:
        return ""


def get_active_profile(core: Any) -> str:
    """Resolve the profile ID configured as active, preserving its stored value."""
    self = core
    profiles = self._config.get("profiles", {})
    active_name = str(profiles.get("active", "default"))
    return active_name


def active_language(core: Any) -> str:
    """Resolve the active profile language, falling back to the voice setting."""
    self = core
    try:
        from noah.i18n import get_language
        return get_language(self._config, profile=self._profile)
    except Exception:
        return str(((self._config.get("voice") or {}).get("language") or "ru")).strip() or "ru"


def profile_bindings(core: Any, name: str | None = None) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    pname = str(name or self._profile or "default").strip() or "default"
    profs = self._config.setdefault("profiles", {})
    entry = profs.setdefault("data", {}).setdefault(pname, {})
    ui = self._config.setdefault("ui", {})
    voice = self._config.setdefault("voice", {})
    return {
        "avatar_style": str(entry.get("avatar_style") or ui.get("avatar_style") or "android"),
        "tts_voice": str(entry.get("tts_voice") or voice.get("tts_voice") or "maya"),
        "language": str(entry.get("language") or ui.get("language") or voice.get("language") or "ru"),
    }


def save_active_profile_bindings(core: Any) -> None:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    profs = self._config.setdefault("profiles", {})
    pname = str(profs.get("active") or self._profile or "default").strip() or "default"
    entry = profs.setdefault("data", {}).setdefault(pname, {})
    ui = self._config.setdefault("ui", {})
    voice = self._config.setdefault("voice", {})
    if ui.get("avatar_style"):
        entry["avatar_style"] = str(ui["avatar_style"])
    if voice.get("tts_voice"):
        entry["tts_voice"] = str(voice["tts_voice"])
    lang = str(ui.get("language") or voice.get("language") or "ru").strip() or "ru"
    entry["language"] = lang
    ui["language"] = lang
    voice["language"] = lang


def apply_profile_bindings(core: Any, name: str) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    profs = self._config.setdefault("profiles", {})
    entry = profs.setdefault("data", {}).setdefault(name, {})
    ui = self._config.setdefault("ui", {})
    voice = self._config.setdefault("voice", {})
    avatar_style = str(entry.get("avatar_style") or ui.get("avatar_style") or "android")
    tts_voice = str(entry.get("tts_voice") or voice.get("tts_voice") or "maya")
    language = str(entry.get("language") or ui.get("language") or voice.get("language") or "ru")
    entry.setdefault("avatar_style", avatar_style)
    entry.setdefault("tts_voice", tts_voice)
    entry.setdefault("language", language)
    ui["avatar_style"] = avatar_style
    ui["language"] = language
    voice["tts_voice"] = tts_voice
    voice["language"] = language
    if getattr(self, "voice", None) is not None:
        try:
            self.voice.on_config_updated(self._config)
        except Exception:
            pass
    try:
        from noah import voice_engine as _ve
        _ve.ENGINE.reconfigure(self._config)
    except Exception:
        pass
    return {"avatar_style": avatar_style, "tts_voice": tts_voice, "language": language}


def reopen_stores(
    core: Any,
    profile: str,
    *,
    personal_store_factory: Callable[..., Any],
    reminder_store_factory: Callable[..., Any],
) -> None:
    """Rebind profile-scoped stores and memory integrations after a switch."""
    self = core
    old_profile = str(getattr(self, "_profile", "default") or "default")
    new_profile = str(profile or "default")
    if old_profile != new_profile:
        evolution_core = getattr(self, "_selfdev_evolution", None)
        if evolution_core is not None:
            try:
                if evolution_core.suspend(force=True) is False:
                    return
            except Exception:
                return
    self._profile = new_profile
    if getattr(self, "_selfdev_usage", None) is not None:
        try:
            self._selfdev_usage.set_profile(self._profile)
        except Exception:
            pass
    try:
        self._memory.profile = self._profile
        if old_profile != self._profile:
            self._memory.new_session()
    except Exception:
        pass
    try:
        if self._personal is not None:
            self._personal.close()
        self._personal = personal_store_factory(
            str(self._personal_path),
            profile=self._profile,
        )
    except Exception:
        pass
    try:
        if self._reminders is not None:
            self._reminders.close()
        self._reminders = reminder_store_factory(
            str(self._reminders_path),
            profile=self._profile,
        )
    except Exception:
        pass
    try:
        from noah.actions import reminders as action_reminders
        action_reminders.set_active_profile(self._profile)
    except Exception:
        pass
    if self._mind is not None:
        try:
            if hasattr(self._mind, "set_profile"):
                self._mind.set_profile(self._profile)
            else:
                self._mind.profile = self._profile
            if hasattr(self._mind, "set_dialogue_memory"):
                self._mind.set_dialogue_memory(self._memory)
        except Exception:
            pass
    if getattr(self, "_scoped_mem", None) is not None:
        try:
            self._scoped_mem.set_default_profile(
                self._profile,
                default_memory=self._memory,
                default_mind=self._mind,
            )
        except Exception:
            pass


def switch_profile(core: Any, name: str, *, journal_log: Callable[..., Any]) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    try:
        name = str(name or "").strip()
        current_profile = str(getattr(self, "_profile", "default") or "default")
        if name != current_profile:
            evolution_core = getattr(self, "_selfdev_evolution", None)
            if evolution_core is not None:
                try:
                    if evolution_core.suspend(force=True) is False:
                        return {"profile": current_profile, "known": self._profiles_known(),
                                "user_name": self._profile_user_name(), "is_new": False,
                                **self._profile_bindings()}
                except Exception:
                    return {"profile": current_profile, "known": self._profiles_known(),
                            "user_name": self._profile_user_name(), "is_new": False,
                            **self._profile_bindings()}
        prof = self._config.setdefault("profiles", {})
        known = prof.setdefault("known", ["default"])
        is_new = bool(name) and name not in known
        if name and name not in known:
            known.append(name)
        data = prof.setdefault("data", {})
        data.setdefault(name, {})
        prof["active"] = name
        # переоткрыть магазины под новым профилем
        self._reopen_stores(name)
        bindings = self._apply_profile_bindings(name)
        from noah.config import save as _save
        _save(self._config)
        journal_log("ядро", "profile_switched",
                    detail=f"профиль → {name!r} (было {self._profile!r}, "
                           f"lang={bindings.get('language')}, voice={bindings.get('tts_voice')}, "
                           f"avatar={bindings.get('avatar_style')})")
        return {"profile": name, "known": self._profiles_known(),
                "user_name": self._profile_user_name(), "is_new": is_new, **bindings}
    except Exception as exc:
        journal_log("ядро", "profile_switch_error",
                    detail=f"{type(exc).__name__}: {exc}", level="e")
        return {"profile": self._profile, "known": self._profiles_known(),
                "user_name": self._profile_user_name(), "is_new": False,
                **self._profile_bindings()}


def edit_profile(core: Any, message: dict, *, journal_log: Callable[..., Any]) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    try:
        old = str(message.get("old", "") or "")
        new = str(message.get("new", "") or "").strip()
        if not new:
            return {"ok": False, "known": self._profiles_known(),
                    "message": "Имя профиля не может быть пустым."}
        if old != new and getattr(getattr(self, "_mind", None), "profile", None) == old:
            evolution_core = getattr(self, "_selfdev_evolution", None)
            if evolution_core is not None:
                try:
                    if evolution_core.suspend(force=True) is False:
                        return {"ok": False, "known": self._profiles_known(),
                                "message": "Не удалось безопасно остановить ядро саморазвития."}
                except Exception:
                    return {"ok": False, "known": self._profiles_known(),
                            "message": "Не удалось безопасно остановить ядро саморазвития."}
        prof = self._config.setdefault("profiles", {})
        known = prof.setdefault("known", [])
        data = prof.setdefault("data", {})
        if old in known:
            known.remove(old)
        if new not in known:
            known.append(new)
        if old in data and old != new:
            data[new] = data.pop(old)
        else:
            data.setdefault(new, {})
        entry = data.setdefault(new, {})
        if "user_name" in message:
            entry["user_name"] = str(message.get("user_name") or "").strip()
        if "user_city" in message:
            entry["user_city"] = str(message.get("user_city") or "").strip()
        if "avatar_style" in message and message.get("avatar_style"):
            entry["avatar_style"] = str(message.get("avatar_style")).strip()
        if "tts_voice" in message and message.get("tts_voice"):
            entry["tts_voice"] = str(message.get("tts_voice")).strip()
        if "language" in message and message.get("language"):
            from noah.i18n import normalize_lang as _nl
            entry["language"] = _nl(str(message.get("language")))
        is_active = (str(prof.get("active", "")) == old or str(prof.get("active", "")) == new)
        if str(prof.get("active", "")) == old:
            prof["active"] = new
        if is_active:
            self._profile = new
            if "user_name" in message:
                self._config["user_name"] = entry.get("user_name", "")
            if "user_city" in message:
                self._config["user_city"] = entry.get("user_city", "")
            self._apply_profile_bindings(new)
        from noah.config import save as _save
        _save(self._config)
        if self._memory is not None and old != new:
            try:
                self._memory.rename_profile(old, new)
            except Exception:
                pass
        if self._personal is not None and old != new:
            try:
                self._personal.rename_profile(old, new)
            except Exception:
                pass
        if self._reminders is not None and old != new:
            try:
                self._reminders.rename_profile(old, new)
            except Exception:
                pass
        if getattr(self, "_mind", None) is not None and old != new:
            try:
                rename_mind_profile = getattr(self._mind, "rename_profile", None)
                if callable(rename_mind_profile):
                    if not rename_mind_profile(old, new):
                        journal_log(
                            "ядро", "selfdev_profile_rename_warning",
                            detail="часть истории саморазвития не удалось переместить",
                            level="w",
                        )
                else:
                    self._mind.knowledge.rename_profile(old, new)
            except Exception:
                pass
        if old != new:
            try:
                if (getattr(self, "_selfdev_usage", None) is not None
                        and not self._selfdev_usage.rename_profile(old, new)):
                    journal_log("ядро", "selfdev_profile_rename_error",
                                detail="не удалось перенести агрегаты профиля саморазвития",
                                level="w")
            except Exception:
                pass
            try:
                from noah.home_widgets import HomeWidgetsStore
                HomeWidgetsStore.rename_profile(
                    getattr(self, "_home_widgets_dir", None), old, new
                )
            except Exception:
                pass
        if is_active and old != new:
            self._reopen_stores(new)
        return {"ok": True, "known": self._profiles_known(),
                "active": prof.get("active", new),
                "user_name": entry.get("user_name", ""),
                "user_city": entry.get("user_city", ""),
                "message": (f"Профиль «{new}» обновлён."
                            if old == new else f"Профиль переименован в «{new}».")}
    except Exception as exc:
        journal_log("ядро", "profile_edit_error",
                    detail=f"{type(exc).__name__}: {exc}", level="e")
        return {"ok": False, "known": self._profiles_known(),
                "message": f"Ошибка: {exc}"}


def delete_profile(core: Any, name: str, *, journal_log: Callable[..., Any]) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    try:
        name = str(name or "").strip()
        prof = self._config.setdefault("profiles", {})
        known = prof.setdefault("known", [])
        if name not in known:
            return {"ok": False, "known": self._profiles_known(),
                    "active": prof.get("active", "default"),
                    "message": "Профиль не найден."}
        if (
            str(prof.get("active", "")) == name
            and getattr(getattr(self, "_mind", None), "profile", None) == name
        ):
            evolution_core = getattr(self, "_selfdev_evolution", None)
            if evolution_core is not None:
                try:
                    if evolution_core.suspend(force=True) is False:
                        return {"ok": False, "known": self._profiles_known(),
                                "active": prof.get("active", "default"),
                                "message": "Не удалось безопасно остановить ядро саморазвития."}
                except Exception:
                    return {"ok": False, "known": self._profiles_known(),
                            "active": prof.get("active", "default"),
                            "message": "Не удалось безопасно остановить ядро саморазвития."}
        known.remove(name)
        data = prof.setdefault("data", {})
        data.pop(name, None)
        if not known:
            known.append("default")
        was_active = (str(prof.get("active", "")) == name)
        if was_active:
            new_active = known[0] if known else "default"
            prof["active"] = new_active
            data.setdefault(new_active, {})
        else:
            new_active = str(prof.get("active", "") or (known[0] if known else "default"))
        if getattr(self, "_selfdev_usage", None) is not None:
            try:
                if not self._selfdev_usage.delete_profile(name):
                    journal_log("ядро", "selfdev_profile_delete_error",
                                detail="не удалось удалить агрегаты удаляемого профиля",
                                level="w")
            except Exception:
                pass
        if self._memory is not None:
            try:
                self._memory.delete_profile(name)
            except Exception:
                pass
        if self._personal is not None:
            try:
                self._personal.delete_profile(name)
            except Exception:
                pass
        if self._reminders is not None:
            try:
                self._reminders.delete_profile(name)
            except Exception:
                pass
        if getattr(self, "_mind", None) is not None:
            try:
                delete_mind_profile = getattr(self._mind, "delete_profile", None)
                if callable(delete_mind_profile):
                    if not delete_mind_profile(name):
                        journal_log(
                            "ядро", "selfdev_profile_delete_warning",
                            detail="часть файлов саморазвития профиля не удалена",
                            level="w",
                        )
                else:
                    self._mind.knowledge.delete_profile(name)
            except Exception:
                pass
        try:
            from noah.home_widgets import HomeWidgetsStore
            HomeWidgetsStore.delete_profile(
                getattr(self, "_home_widgets_dir", None), name
            )
        except Exception:
            pass
        bindings: dict = {}
        if was_active:
            self._reopen_stores(new_active)
            bindings = self._apply_profile_bindings(new_active)
        from noah.config import save as _save
        _save(self._config)
        return {"ok": True, "known": self._profiles_known(),
                "active": prof.get("active", new_active),
                "was_active": was_active,
                "user_name": self._profile_user_name(),
                **bindings,
                "message": f"Профиль «{name}» удалён."}
    except Exception as exc:
        journal_log("ядро", "profile_delete_error",
                    detail=f"{type(exc).__name__}: {exc}", level="e")
        return {"ok": False, "known": self._profiles_known(),
                "active": self._profile,
                "message": f"Ошибка: {exc}"}
