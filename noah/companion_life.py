"""Companion Life — фоновая проактивная забота Ноя с анти-спам бюджетом (clean-room).

В отличие от назойливых всплывающих помощников, Companion Life:
  • соблюдает тихие часы (по умолчанию 23:00–08:00);
  • полностью замолкает во время полноэкранной игры, фильма или DND;
  • держит строгий дневной бюджет (default: до 6 мягких импульсов/сутки) и
    кулдаун (default: минимум 45 минут между событиями);
  • подстраивается под живые метрики ПК (RAM/CPU/диск), длительность работы
    и число активных напоминаний;
  • не повторяет один и тот же тип импульса подряд и не включает голос без запроса.
"""
from __future__ import annotations

import json
import math
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


def _safe_int(val: Any, default: int) -> int:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
        if not math.isfinite(num):
            return default
        return int(round(num))
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
        if not math.isfinite(num):
            return default
        return num
    except (TypeError, ValueError, OverflowError):
        return default


@dataclass
class MoodState:
    """Живое состояние настроения компаньона Ноя (clean-room, Блок 9)."""
    energy: int = 82
    warmth: int = 78
    focus: int = 76
    mood: str = "calm"          # calm | cheerful | focused | empathetic | tired
    last_tone: str = "neutral"  # neutral | positive | stressed | urgent | playful

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "MoodState":
        d = raw if isinstance(raw, dict) else {}
        return cls(
            energy=max(0, min(100, _safe_int(d.get("energy"), 82))),
            warmth=max(0, min(100, _safe_int(d.get("warmth"), 78))),
            focus=max(0, min(100, _safe_int(d.get("focus"), 76))),
            mood=str(d.get("mood") or "calm"),
            last_tone=str(d.get("last_tone") or "neutral"),
        )


_STRESS_CUES = (
    "устал", "выгор", "бесит", "достал", "сломалось", "не работает", "паника",
    "блин", "чёрт", "черт", "ужас", "кошмар", "ненавижу", "тяжело", "стресс",
    "ошибка", "задолбал", "exhausted", "frustrated", "broken", "stressed",
)
_URGENT_CUES = (
    "срочно", "быстрее", "немедленно", "горит", "дедлайн", "прямо сейчас",
    "asap", "urgent", "hurry",
)
_POSITIVE_CUES = (
    "спасибо", "супер", "круто", "отлично", "класс", "ура", "молодец",
    "получилось", "кайф", "люблю", "прекрасно", "thanks", "awesome", "great",
)
_PLAYFUL_CUES = (
    "хаха", "ахах", "лол", "ржу", "шутк", "прикол", "хех", "lol", "haha", ":)", "))",
)


def detect_user_tone(text: str) -> dict[str, Any]:
    """Определить эмоциональный тон короткого сообщения пользователя (без ML)."""
    raw = str(text or "").strip()
    low = raw.lower().replace("ё", "е")
    if not low:
        return {"tone": "neutral", "confidence": 0.3, "empathy_hint": ""}

    if any(k in low for k in _STRESS_CUES):
        return {
            "tone": "stressed",
            "confidence": 0.78,
            "empathy_hint": "Пользователь выглядит уставшим или раздражённым: отвечай спокойно, бережно и сразу к делу без лишней воды.",
        }
    if any(k in low for k in _URGENT_CUES) or raw.count("!") >= 2:
        return {
            "tone": "urgent",
            "confidence": 0.72,
            "empathy_hint": "Запрос срочный: дай максимально короткий и чёткий шаг без длинного вступления.",
        }
    if any(k in low for k in _PLAYFUL_CUES):
        return {
            "tone": "playful",
            "confidence": 0.7,
            "empathy_hint": "Лёгкий дружелюбный тон: можно ответить тепло и с мягким юмором.",
        }
    if any(k in low for k in _POSITIVE_CUES):
        return {
            "tone": "positive",
            "confidence": 0.75,
            "empathy_hint": "Пользователь в хорошем настроении: поддержи позитивный и тёплый контакт.",
        }
    return {"tone": "neutral", "confidence": 0.5, "empathy_hint": ""}


@dataclass
class CompanionLifeConfig:
    enabled: bool = True
    quiet_start_hour: int = 23
    quiet_end_hour: int = 8
    min_cooldown_min: int = 45
    break_interval_min: int = 90
    daily_limit: int = 6
    allow_sound: bool = False
    proactive_chat_followups: bool = True
    proactive_avatar_initiative: bool = True
    proactive_screen_care: bool = True
    proactive_task_care: bool = True

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "CompanionLifeConfig":
        d = raw if isinstance(raw, dict) else {}
        return cls(
            enabled=bool(d.get("enabled", True)),
            quiet_start_hour=max(0, min(23, _safe_int(d.get("quiet_start_hour"), 23))),
            quiet_end_hour=max(0, min(23, _safe_int(d.get("quiet_end_hour"), 8))),
            min_cooldown_min=max(5, min(720, _safe_int(d.get("min_cooldown_min"), 45))),
            break_interval_min=max(15, min(480, _safe_int(d.get("break_interval_min"), 90))),
            daily_limit=max(1, min(30, _safe_int(d.get("daily_limit"), 6))),
            allow_sound=bool(d.get("allow_sound", False)),
            proactive_chat_followups=bool(d.get("proactive_chat_followups", True)),
            proactive_avatar_initiative=bool(d.get("proactive_avatar_initiative", True)),
            proactive_screen_care=bool(d.get("proactive_screen_care", True)),
            proactive_task_care=bool(d.get("proactive_task_care", True)),
        )


def is_quiet_hour(hour: int, start_hour: int, end_hour: int) -> bool:
    """Проверить тихие часы (поддерживает переход через полночь, напр. 23..8)."""
    h = int(hour) % 24
    s = int(start_hour) % 24
    e = int(end_hour) % 24
    if s == e:
        return False
    if s < e:
        return s <= h < e
    return h >= s or h < e


class CompanionLifeEngine:
    """Потокобезопасный локальный планировщик фоновых импульсов Ноя."""

    def __init__(
        self,
        data_dir: str | Path,
        profile: str = "default",
        config: CompanionLifeConfig | dict[str, Any] | None = None,
    ) -> None:
        self._dir = Path(data_dir)
        self._profile = str(profile or "default").strip() or "default"
        safe_prof = "".join(c if c.isalnum() or c in "-_" else "_" for c in self._profile)
        fname = "companion_life.json" if safe_prof == "default" else f"companion_life_{safe_prof}.json"
        self._path = self._dir / fname
        self._lock = threading.Lock()
        self._config = (
            config
            if isinstance(config, CompanionLifeConfig)
            else CompanionLifeConfig.from_dict(config)
        )
        self._state = self._load_state()

    def _default_state(self, now_ts: float | None = None) -> dict[str, Any]:
        ts = float(now_ts if now_ts is not None else time.time())
        day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        return {
            "day": day,
            "count_today": 0,
            "last_event_ts": 0.0,
            "last_kind": "",
            "done_today": [],
            "reminded_ids": [],
            "session_start_ts": ts,
            "last_break_ts": ts,
            "dnd_until_ts": 0.0,
            "history": [],
            "feedback": {},
            "mood_state": asdict(MoodState()),
        }

    def _load_state(self) -> dict[str, Any]:
        try:
            if self._path.is_file():
                data = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    base = self._default_state()
                    base.update(data)
                    if not isinstance(base.get("done_today"), list):
                        base["done_today"] = []
                    if not isinstance(base.get("reminded_ids"), list):
                        base["reminded_ids"] = []
                    if not isinstance(base.get("history"), list):
                        base["history"] = []
                    if not isinstance(base.get("feedback"), dict):
                        base["feedback"] = {}
                    return base
        except Exception:
            pass
        return self._default_state()

    def _save_state(self) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(self._state, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _rollover_if_needed(self, now_ts: float) -> None:
        day = datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d")
        if self._state.get("day") != day:
            self._state["day"] = day
            self._state["count_today"] = 0
            self._state["done_today"] = []
            self._state["reminded_ids"] = []
            self._state["last_break_ts"] = now_ts

    def update_config(self, raw: dict[str, Any] | CompanionLifeConfig) -> None:
        with self._lock:
            self._config = (
                raw
                if isinstance(raw, CompanionLifeConfig)
                else CompanionLifeConfig.from_dict(raw)
            )

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            self._config.enabled = bool(enabled)
        return self.status()

    def set_dnd(self, minutes: int, now_ts: float | None = None) -> dict[str, Any]:
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            mins_dnd = _safe_int(minutes, 0)
            if mins_dnd <= 0:
                self._state["dnd_until_ts"] = 0.0
            else:
                self._state["dnd_until_ts"] = ts + mins_dnd * 60.0
            self._save_state()
        return self.status(now_ts=ts)

    def reset_today(self, now_ts: float | None = None) -> dict[str, Any]:
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            self._state["day"] = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            self._state["count_today"] = 0
            self._state["done_today"] = []
            self._state["reminded_ids"] = []
            self._state["last_event_ts"] = 0.0
            self._state["last_break_ts"] = ts
            self._save_state()
        return self.status(now_ts=ts)

    def status(self, now_ts: float | None = None) -> dict[str, Any]:
        ts = float(now_ts if now_ts is not None else time.time())
        hour = datetime.fromtimestamp(ts).hour
        with self._lock:
            self._rollover_if_needed(ts)
            dnd_until = float(self._state.get("dnd_until_ts", 0.0) or 0.0)
            hist = list(self._state.get("history") or [])[-10:]
            last_ev = dict(hist[-1]) if hist else None
            ms = MoodState.from_dict(self._state.get("mood_state"))
            return {
                "enabled": bool(self._config.enabled),
                "quiet_now": is_quiet_hour(
                    hour, self._config.quiet_start_hour, self._config.quiet_end_hour
                ),
                "dnd_active": dnd_until > ts,
                "dnd_remaining_min": max(0, int((dnd_until - ts) // 60)) if dnd_until > ts else 0,
                "count_today": int(self._state.get("count_today", 0) or 0),
                "daily_limit": int(self._config.daily_limit),
                "remaining_today": max(
                    0, int(self._config.daily_limit) - int(self._state.get("count_today", 0) or 0)
                ),
                "cooldown_min": int(self._config.min_cooldown_min),
                "break_interval_min": int(self._config.break_interval_min),
                "last_kind": str(self._state.get("last_kind") or ""),
                "last_event_ts": float(self._state.get("last_event_ts", 0.0) or 0.0),
                "last_event": last_ev,
                "history": hist,
                "mood_state": asdict(ms),
                "feedback": dict(self._state.get("feedback") or {}),
                "config": asdict(self._config),
            }

    def record_feedback(
        self,
        kind: str,
        accepted: bool,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Зафиксировать реакцию пользователя на проактивное предложение для адаптации частоты."""
        k = str(kind or "").strip()
        ts = float(now_ts if now_ts is not None else time.time())
        if not k:
            return self.status(now_ts=ts)
        with self._lock:
            fb = dict(self._state.get("feedback") or {})
            entry = dict(fb.get(k) or {"accepted": 0, "dismissed": 0, "last_ts": 0.0})
            if accepted:
                entry["accepted"] = int(entry.get("accepted", 0) or 0) + 1
                entry["dismissed_streak"] = 0
                entry["muted_until"] = 0.0
            else:
                entry["dismissed"] = int(entry.get("dismissed", 0) or 0) + 1
                entry["dismissed_streak"] = int(entry.get("dismissed_streak", 0) or 0) + 1
                if entry["dismissed_streak"] >= 2:
                    entry["muted_until"] = ts + 48.0 * 3600.0
            entry["last_ts"] = ts
            fb[k] = entry
            self._state["feedback"] = fb
            self._save_state()
        return self.status(now_ts=ts)

    def _is_kind_muted_unlocked(self, kind: str, ts: float) -> bool:
        fb = self._state.get("feedback") or {}
        entry = fb.get(kind) if isinstance(fb, dict) else None
        if not isinstance(entry, dict):
            return False
        muted_until = float(entry.get("muted_until", 0.0) or 0.0)
        if muted_until > ts:
            return True
        streak = int(entry.get("dismissed_streak", 0) or 0)
        last_ts = float(entry.get("last_ts", 0.0) or 0.0)
        # Если пользователь дважды подряд отклонил необязательный тип, ставим паузу на 48ч
        return streak >= 2 and (ts - last_ts) < 48.0 * 3600.0

    def evaluate(
        self,
        *,
        now_ts: float | None = None,
        local_hour: int | None = None,
        metrics: dict[str, Any] | None = None,
        fullscreen_active: bool = False,
        game_active: bool = False,
        pending_reminders: int = 0,
        upcoming_reminder: dict[str, Any] | None = None,
        user_busy: bool = False,
        open_tasks: int = 0,
        top_task_title: str = "",
        parked_title: str = "",
        screen_activity: dict[str, Any] | None = None,
        peak_hour: int | None = None,
        user_name: str = "",
        force: bool = False,
    ) -> dict[str, Any] | None:
        """Оценить текущий контекст и при уместности вернуть проактивное событие."""
        ts = float(now_ts if now_ts is not None else time.time())
        hour = int(local_hour) % 24 if local_hour is not None else datetime.fromtimestamp(ts).hour

        with self._lock:
            self._rollover_if_needed(ts)

            if not self._config.enabled and not force:
                return None
            if float(self._state.get("dnd_until_ts", 0.0) or 0.0) > ts and not force:
                return None
            if (fullscreen_active or game_active or user_busy) and not force:
                return None
            if (
                is_quiet_hour(hour, self._config.quiet_start_hour, self._config.quiet_end_hour)
                and not force
            ):
                return None

            count_today = int(self._state.get("count_today", 0) or 0)
            if count_today >= self._config.daily_limit and not force:
                return None

            last_ts = float(self._state.get("last_event_ts", 0.0) or 0.0)
            if last_ts > 0 and (ts - last_ts) < self._config.min_cooldown_min * 60.0 and not force:
                return None

            done_today = set(self._state.get("done_today") or [])
            reminded_ids = set(str(x) for x in (self._state.get("reminded_ids") or []))
            last_kind = str(self._state.get("last_kind") or "")
            candidate: dict[str, Any] | None = None
            clean_user = str(user_name or "").strip()
            if clean_user.lower() in ("user", "default", "пользователь"):
                clean_user = ""
            clean_top_task = str(top_task_title or "").strip()
            mark_reminded_id: str = ""

            # 1. Важная забота о системе (RAM/Диск/CPU)
            m = metrics if isinstance(metrics, dict) else {}
            ram_pct = _safe_float(m.get("ram_pct"), None)
            disk_free_gb = _safe_float(m.get("disk_free_gb"), None)
            cpu_pct = _safe_float(m.get("cpu_pct"), None)
            if disk_free_gb is not None and disk_free_gb < 4.0 and last_kind != "disk_low":
                candidate = {
                    "kind": "disk_low",
                    "title": "Мало места на диске",
                    "text": f"Свободно всего {disk_free_gb:.1f} ГБ — могу проверить временные файлы и загрузки.",
                    "emotion": "alert",
                    "suggested_action": {
                        "label": "Проверить очистку",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Проверь временные файлы и подскажи, что можно безопасно очистить на диске."},
                    },
                }
            elif ram_pct is not None and ram_pct >= 92.0 and last_kind != "ram_high":
                candidate = {
                    "kind": "ram_high",
                    "title": "Высокая загрузка памяти",
                    "text": f"Оперативная память занята на {ram_pct:.0f}% — при желании подскажу, что нагружает систему.",
                    "emotion": "curious",
                    "suggested_action": {
                        "label": "Топ процессов",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Покажи топ процессов по потреблению ОЗУ и CPU прямо сейчас."},
                    },
                }
            elif cpu_pct is not None and cpu_pct >= 95.0 and last_kind != "cpu_high":
                candidate = {
                    "kind": "cpu_high",
                    "title": "Пиковая нагрузка процессора",
                    "text": f"Процессор загружен на {cpu_pct:.0f}%. Если это не фоновая сборка, могу посмотреть процессы.",
                    "emotion": "focused",
                    "suggested_action": {
                        "label": "Кто грузит ЦП?",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Какие процессы сейчас сильнее всего нагружают процессор?"},
                    },
                }

            # 1б. Скорое напоминание (за 3–35 минут до срока, без повторов для того же ID)
            if (
                candidate is None
                and self._config.proactive_task_care
                and isinstance(upcoming_reminder, dict)
                and not self._is_kind_muted_unlocked("reminder_soon", ts)
            ):
                rid = str(upcoming_reminder.get("id") or upcoming_reminder.get("text") or "").strip()
                rtxt = str(upcoming_reminder.get("text") or "").strip()
                due_ts = _safe_float(upcoming_reminder.get("due_ts"), 0.0) or 0.0
                delta_s = due_ts - ts
                if rid and rtxt and rid not in reminded_ids and 180.0 <= delta_s <= 35.0 * 60.0:
                    mins_left = max(1, int(round(delta_s / 60.0)))
                    mark_reminded_id = rid
                    candidate = {
                        "kind": "reminder_soon",
                        "title": f"Скоро через {mins_left} мин",
                        "text": f"Напоминание «{rtxt[:110]}» запланировано примерно через {mins_left} мин. Помочь подготовиться?",
                        "emotion": "curious",
                        "suggested_action": {
                            "label": "Открыть напоминания",
                            "action_type": "switch_page",
                            "payload": {"page": "remind"},
                        },
                    }

            # 2. Утреннее приветствие (один раз в день)
            if candidate is None and 8 <= hour <= 11 and "morning_greeting" not in done_today:
                rem_note = (
                    f" На сегодня есть активных напоминаний: {int(pending_reminders)}."
                    if int(pending_reminders or 0) > 0
                    else " День свободен, готов помогать по первому слову."
                )
                task_note = (
                    f" В списке дел сейчас задач: {int(open_tasks)}."
                    if int(open_tasks or 0) > 0
                    else ""
                )
                if clean_top_task:
                    task_note += f" Главная в фокусе: «{clean_top_task[:80]}»."
                morning_title = f"Доброе утро, {clean_user}!" if clean_user else "Доброе утро!"
                candidate = {
                    "kind": "morning_greeting",
                    "title": morning_title,
                    "text": f"Я на посту и готов к работе.{rem_note}{task_note}",
                    "emotion": "happy",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Сводка дня",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Сделай краткую утреннюю сводку моих задач, напоминаний и приоритетов на сегодня."},
                    },
                }

            # 3. Перерыв для глаз/разминки при долгой непрерывной сессии
            last_break = float(self._state.get("last_break_ts", ts) or ts)
            if last_break > ts:
                # Симуляция времени или перевод системных часов назад
                last_break = ts
                self._state["last_break_ts"] = ts
            if (
                candidate is None
                and (ts - last_break) >= self._config.break_interval_min * 60.0
                and last_kind != "break_reminder"
            ):
                mins = int((ts - last_break) // 60)
                candidate = {
                    "kind": "break_reminder",
                    "title": "Короткая передышка",
                    "text": f"Вы за компьютером уже около {mins} мин — самое время сделать глоток воды и отвести взгляд от экрана.",
                    "emotion": "happy",
                    "suggested_action": {
                        "label": "Таймер 5 мин",
                        "action_type": "pomodoro_start",
                        "payload": {"minutes": 5, "label": "Перерыв"},
                    },
                }
                self._state["last_break_ts"] = ts

            # 4. Вечерняя спокойная сводка (один раз в день)
            if candidate is None and 19 <= hour <= 22 and "evening_wrap" not in done_today:
                rem_part = (
                    f" Осталось активных напоминаний: {int(pending_reminders)}."
                    if int(pending_reminders or 0) > 0
                    else " Открытых напоминаний на вечер не осталось."
                )
                task_part = (
                    f" Незавершённых задач: {int(open_tasks)}."
                    if int(open_tasks or 0) > 0
                    else ""
                )
                evening_prefix = f"{clean_user}, рабочий день подходит к концу." if clean_user else "Рабочий день подходит к концу."
                candidate = {
                    "kind": "evening_wrap",
                    "title": "Вечерняя сводка",
                    "text": f"{evening_prefix}{rem_part}{task_part}",
                    "emotion": "happy",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Итоги дня",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Помоги подвести итоги дня и перенести незавершённые дела на завтра."},
                    },
                }

            # 5. Расширенная проактивная забота: отложенные задачи, напоминания, экран, привычки
            clean_parked = str(parked_title or "").strip()
            if (
                candidate is None
                and self._config.proactive_task_care
                and clean_parked
                and "parked_resume" not in done_today
                and last_kind != "parked_resume"
                and not self._is_kind_muted_unlocked("parked_resume", ts)
            ):
                candidate = {
                    "kind": "parked_resume",
                    "title": "Отложенная задача ждёт",
                    "text": f"Вы отложили задачу «{clean_parked}» — можем быстро вернуться к ней с того же места.",
                    "emotion": "curious",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Вернуться к задаче",
                        "action_type": "home_action",
                        "payload": {"action": "resume_parked"},
                    },
                }

            if (
                candidate is None
                and self._config.proactive_task_care
                and int(pending_reminders or 0) >= 3
                and "reminders_pileup" not in done_today
                and not self._is_kind_muted_unlocked("reminders_pileup", ts)
            ):
                candidate = {
                    "kind": "reminders_pileup",
                    "title": f"Накопилось напоминаний ({int(pending_reminders)})",
                    "text": "Могу помочь разобрать открытые напоминания по важности или перенести неактуальные.",
                    "emotion": "focused",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Открыть напоминания",
                        "action_type": "switch_page",
                        "payload": {"page": "remind"},
                    },
                }

            sa = screen_activity if isinstance(screen_activity, dict) else {}
            sa_state = str(sa.get("state") or "")
            if (
                candidate is None
                and self._config.proactive_screen_care
                and sa_state in ("stagnant", "burst")
                and last_kind != "screen_focus_care"
                and not self._is_kind_muted_unlocked("screen_focus_care", ts)
            ):
                if sa_state == "burst":
                    candidate = {
                        "kind": "screen_focus_care",
                        "title": "Много переключений на экране",
                        "text": "Заметил частую смену окон — подсказать, что на экране, или включить фокус-таймер на 25 минут?",
                        "emotion": "curious",
                        "suggested_action": {
                            "label": "Фокус 25 мин",
                            "action_type": "pomodoro_start",
                            "payload": {"minutes": 25, "label": "Глубокий фокус"},
                        },
                    }
                else:
                    mins_stag = int(sa.get("stagnant_min") or 45)
                    candidate = {
                        "kind": "screen_focus_care",
                        "title": "Долгое чтение с экрана",
                        "text": f"Экран почти не менялся около {mins_stag} мин — могу кратко пересказать страницу или напомнить про отдых для глаз.",
                        "emotion": "happy",
                        "suggested_action": {
                            "label": "Что на экране?",
                            "action_type": "chat_prompt",
                            "payload": {"prompt": "Посмотри на экран и кратко резюмируй самое важное."},
                        },
                    }

            peak_h_int = _safe_int(peak_hour, -1) if peak_hour is not None else -1
            if (
                candidate is None
                and peak_h_int >= 0
                and hour == (peak_h_int % 24)
                and "peak_hour_ritual" not in done_today
                and not self._is_kind_muted_unlocked("peak_hour_ritual", ts)
            ):
                candidate = {
                    "kind": "peak_hour_ritual",
                    "title": "Ваш продуктивный час",
                    "text": f"По вашим привычкам около {hour:02d}:00 вы активнее всего — отличный момент закрыть главную задачу.",
                    "emotion": "happy",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Старт Pomodoro",
                        "action_type": "pomodoro_start",
                        "payload": {"minutes": 25, "label": "Пик фокуса"},
                    },
                }

            if (
                candidate is None
                and self._config.proactive_task_care
                and int(open_tasks or 0) >= 2
                and "tasks_digest" not in done_today
                and not self._is_kind_muted_unlocked("tasks_digest", ts)
            ):
                focus_hint = (
                    f" Например, начать с «{clean_top_task[:80]}»?"
                    if clean_top_task
                    else ""
                )
                candidate = {
                    "kind": "tasks_digest",
                    "title": f"В плане дел: {int(open_tasks)}",
                    "text": f"Хотите, я расставлю открытые задачи по срочности и предложу первый шаг?{focus_hint}",
                    "emotion": "curious",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Приоритеты задач",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Помоги расставить мои текущие задачи по приоритетам и предложи, с чего начать."},
                    },
                }

            # 5б. Бережная забота перед тихим часом (поздний вечер)
            pre_quiet_hour = (self._config.quiet_start_hour - 1) % 24
            if (
                candidate is None
                and self._config.proactive_task_care
                and hour in (22, pre_quiet_hour)
                and "late_night_care" not in done_today
                and last_kind != "late_night_care"
                and not self._is_kind_muted_unlocked("late_night_care", ts)
            ):
                name_part = f"{clean_user}, " if clean_user else ""
                candidate = {
                    "kind": "late_night_care",
                    "title": "Бережный финал дня",
                    "text": f"{name_part}уже поздний час — могу бережно перенести оставшиеся задачи на завтра, чтобы спокойно отдохнуть.",
                    "emotion": "happy",
                    "once_per_day": True,
                    "suggested_action": {
                        "label": "Закрыть дела на сегодня",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Помоги спокойно завершить рабочий день и зафиксировать короткий план на завтра."},
                    },
                }

            # 6. Принудительный мягкий check-in (например, по ручному запросу «что предложишь сейчас?»)
            if candidate is None and force:
                extra = []
                if int(open_tasks or 0) > 0:
                    extra.append(f"открытых задач: {int(open_tasks)}")
                if int(pending_reminders or 0) > 0:
                    extra.append(f"напоминаний: {int(pending_reminders)}")
                tail = (" Сейчас у нас " + ", ".join(extra) + ".") if extra else ""
                if clean_top_task:
                    tail += f" Первая задача: «{clean_top_task[:75]}»."
                candidate = {
                    "kind": "gentle_checkin",
                    "title": "Ной рядом",
                    "text": f"Всё работает штатно.{tail} Могу помочь с планом, файлами, экраном или фокус-сессией.",
                    "emotion": "happy",
                    "suggested_action": {
                        "label": "План на сейчас",
                        "action_type": "chat_prompt",
                        "payload": {"prompt": "Подскажи, чем сейчас полезнее всего заняться с учётом моих задач и времени суток."},
                    },
                }

            if candidate is None:
                return None

            kind = str(candidate["kind"])
            if mark_reminded_id and mark_reminded_id not in reminded_ids:
                reminded_ids.add(mark_reminded_id)
                self._state["reminded_ids"] = sorted(reminded_ids)[-100:]
            if candidate.pop("once_per_day", False):
                if kind not in done_today:
                    done_today.add(kind)
                    self._state["done_today"] = sorted(done_today)

            event = {
                **candidate,
                "ts": ts,
                "silent": not bool(self._config.allow_sound),
            }
            self._state["count_today"] = count_today + 1
            self._state["last_event_ts"] = ts
            self._state["last_kind"] = kind
            hist = list(self._state.get("history") or [])
            hist.append({
                "kind": kind,
                "title": event["title"],
                "text": event["text"],
                "emotion": event.get("emotion", "happy"),
                "suggested_action": event.get("suggested_action"),
                "ts": ts,
            })
            self._state["history"] = hist[-30:]
            self._save_state()
            return event

    # ── Mood / Tone engine (Блок 9) ──────────────────────────────────────
    def mood_snapshot(self) -> dict[str, Any]:
        with self._lock:
            ms = MoodState.from_dict(self._state.get("mood_state"))
            return asdict(ms)

    def update_mood_from_interaction(
        self,
        text: str = "",
        *,
        tone: str | None = None,
        metrics: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        detected = {"tone": tone, "empathy_hint": ""} if tone else detect_user_tone(text)
        t = str(detected.get("tone") or "neutral")
        with self._lock:
            ms = MoodState.from_dict(self._state.get("mood_state"))
            ms.last_tone = t
            if t == "positive":
                ms.warmth = min(100, ms.warmth + 4)
                ms.energy = min(100, ms.energy + 3)
                ms.mood = "cheerful"
            elif t == "playful":
                ms.warmth = min(100, ms.warmth + 3)
                ms.mood = "cheerful"
            elif t == "stressed":
                ms.warmth = min(100, ms.warmth + 5)
                ms.focus = min(100, ms.focus + 4)
                ms.mood = "empathetic"
            elif t == "urgent":
                ms.focus = min(100, ms.focus + 8)
                ms.mood = "focused"
            else:
                ms.mood = "calm"

            if isinstance(metrics, dict):
                cpu = _safe_float(metrics.get("cpu_pct"), 0.0) or 0.0
                ram = _safe_float(metrics.get("ram_pct"), 0.0) or 0.0
                if cpu >= 90.0 or ram >= 90.0:
                    ms.energy = max(25, ms.energy - 5)
                    if ms.mood == "calm":
                        ms.mood = "tired"

            d = asdict(ms)
            self._state["mood_state"] = d
            self._save_state()
            return {**d, "empathy_hint": str(detected.get("empathy_hint") or "")}

    def prompt_tone_hint(self, text: str = "") -> str:
        """Вернуть короткую деликатную подсказку тона для системного промпта."""
        det = detect_user_tone(text)
        hint = str(det.get("empathy_hint") or "").strip()
        if hint:
            return hint
        ms = self.mood_snapshot()
        if ms.get("mood") == "empathetic":
            return "Держи мягкий, поддерживающий и спокойный тон."
        if ms.get("mood") == "focused":
            return "Отвечай кратко, по делу и структурированно."
        return ""


def build_chat_followups(
    user_text: str,
    assistant_text: str = "",
    *,
    max_items: int = 3,
) -> list[dict[str, str]]:
    """Подобрать 2–3 умных проактивных следующих шага по теме диалога (без вызова LLM)."""
    ut = str(user_text or "").strip()
    at = str(assistant_text or "").strip()
    if not ut and not at:
        return []
    combined = f"{ut}\n{at}".lower().replace("ё", "е")

    items: list[dict[str, str]] = []

    def _add(label: str, prompt: str) -> None:
        if any(x["label"] == label for x in items):
            return
        items.append({"label": label, "prompt": prompt})

    has_code = (
        "```" in at
        or any(k in combined for k in (
            "python", "javascript", "typescript", "sql", "bash", "код",
            "функц", "скрипт", "ошибк", "traceback", "класс", "баг", "тест",
        ))
    )
    has_sys = any(k in combined for k in (
        "процесс", "память", "озу", "ram", "cpu", "диск", "gpu", "видеокарт", "система", "тормоз",
    ))
    has_tasks = any(k in combined for k in (
        "задач", "план", "список", "напомин", "дедлайн", "срок", "приоритет", "будильник",
    ))
    has_screen = any(k in combined for k in (
        "экран", "окно", "скрин", "переведи", "на экране",
    ))
    has_research = len(at) >= 380 or any(k in combined for k in (
        "сравн", "объясн", "анализ", "исслед", "источн", "обзор", "документ",
    ))

    if has_code:
        _add("🧪 Написать тесты", "Напиши для этого чистые автотесты и проверь граничные случаи.")
        _add("🔍 Проверить риски", "Проверь этот код на скрытые баги, уязвимости и крайние случаи.")
        _add("✨ Упростить", "Покажи более короткий и понятный вариант реализации.")
    elif has_sys:
        _add("📊 Топ процессов", "Покажи, какие процессы сейчас больше всего нагружают CPU и память.")
        _add("🧹 Проверить очистку", "Проверь временные файлы и скажи, что можно безопасно очистить.")
        _add("🛡 Отчёт Надзирателя", "Покажи краткую сводку безопасности и стабильности системы.")
    elif has_tasks:
        _add("📝 В список задач", "Добавь ключевые пункты из этого ответа в мой список задач на Главной.")
        _add("⏰ Поставить напоминание", "Поставь напоминание по самому важному шагу на ближайшее удобное время.")
        _add("🎯 Первый шаг", "Выдели самый простой и быстрый первый шаг прямо на 10 минут.")
    elif has_screen:
        _add("🌐 Перевести текст", "Переведи ключевой текст с экрана на русский язык.")
        _add("📌 Выписать главное", "Собери короткие тезисы из того, что сейчас на экране.")
    elif has_research:
        _add("⚡ Кратко в 3 пунктах", "Сожми ответ до 3 главных тезисов для быстрого чтения.")
        _add("📋 План действий", "Преврати это в пошаговый чеклист действий.")
        _add("🔎 Примеры", "Приведи 2–3 практических примера по этой теме.")
    else:
        _add("💡 Продолжи глубже", "Развей эту мысль подробнее и предложи конкретные варианты.")
        _add("⚡ Кратко тезисами", "Сформулируй это максимально коротко в виде 3 пунктов.")
        _add("📋 Превратить в план", "Составь краткий план следующих шагов по этому вопросу.")

    return items[:max(1, int(max_items or 3))]


