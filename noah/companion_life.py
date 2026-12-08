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
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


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
            energy=max(0, min(100, int(d.get("energy", 82)))),
            warmth=max(0, min(100, int(d.get("warmth", 78)))),
            focus=max(0, min(100, int(d.get("focus", 76)))),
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

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "CompanionLifeConfig":
        d = raw if isinstance(raw, dict) else {}
        return cls(
            enabled=bool(d.get("enabled", True)),
            quiet_start_hour=max(0, min(23, int(d.get("quiet_start_hour", 23) or 23))),
            quiet_end_hour=max(0, min(23, int(d.get("quiet_end_hour", 8) or 8))),
            min_cooldown_min=max(5, min(720, int(d.get("min_cooldown_min", 45) or 45))),
            break_interval_min=max(15, min(480, int(d.get("break_interval_min", 90) or 90))),
            daily_limit=max(1, min(30, int(d.get("daily_limit", 6) or 6))),
            allow_sound=bool(d.get("allow_sound", False)),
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
            "session_start_ts": ts,
            "last_break_ts": ts,
            "dnd_until_ts": 0.0,
            "history": [],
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
                    if not isinstance(base.get("history"), list):
                        base["history"] = []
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
            if minutes <= 0:
                self._state["dnd_until_ts"] = 0.0
            else:
                self._state["dnd_until_ts"] = ts + int(minutes) * 60.0
            self._save_state()
        return self.status(now_ts=ts)

    def reset_today(self, now_ts: float | None = None) -> dict[str, Any]:
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            self._state["day"] = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            self._state["count_today"] = 0
            self._state["done_today"] = []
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
            return {
                "enabled": bool(self._config.enabled),
                "quiet_now": is_quiet_hour(
                    hour, self._config.quiet_start_hour, self._config.quiet_end_hour
                ),
                "dnd_active": dnd_until > ts,
                "dnd_remaining_min": max(0, int((dnd_until - ts) // 60)) if dnd_until > ts else 0,
                "count_today": int(self._state.get("count_today", 0) or 0),
                "daily_limit": int(self._config.daily_limit),
                "cooldown_min": int(self._config.min_cooldown_min),
                "break_interval_min": int(self._config.break_interval_min),
                "last_kind": str(self._state.get("last_kind") or ""),
                "last_event_ts": float(self._state.get("last_event_ts", 0.0) or 0.0),
                "history": list(self._state.get("history") or [])[-10:],
                "config": asdict(self._config),
            }

    def evaluate(
        self,
        *,
        now_ts: float | None = None,
        local_hour: int | None = None,
        metrics: dict[str, Any] | None = None,
        fullscreen_active: bool = False,
        game_active: bool = False,
        pending_reminders: int = 0,
        user_busy: bool = False,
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
            last_kind = str(self._state.get("last_kind") or "")
            candidate: dict[str, Any] | None = None

            # 1. Важная забота о системе (RAM/Диск/CPU)
            m = metrics if isinstance(metrics, dict) else {}
            ram_pct = m.get("ram_pct")
            disk_free_gb = m.get("disk_free_gb")
            cpu_pct = m.get("cpu_pct")
            if disk_free_gb is not None and float(disk_free_gb) < 4.0 and last_kind != "disk_low":
                candidate = {
                    "kind": "disk_low",
                    "title": "Мало места на диске",
                    "text": f"Свободно всего {float(disk_free_gb):.1f} ГБ — могу проверить временные файлы и загрузки.",
                    "emotion": "alert",
                }
            elif ram_pct is not None and float(ram_pct) >= 92.0 and last_kind != "ram_high":
                candidate = {
                    "kind": "ram_high",
                    "title": "Высокая загрузка памяти",
                    "text": f"Оперативная память занята на {float(ram_pct):.0f}% — при желании подскажу, что нагружает систему.",
                    "emotion": "curious",
                }
            elif cpu_pct is not None and float(cpu_pct) >= 95.0 and last_kind != "cpu_high":
                candidate = {
                    "kind": "cpu_high",
                    "title": "Пиковая нагрузка процессора",
                    "text": f"Процессор загружен на {float(cpu_pct):.0f}%. Если это не фоновая сборка, могу посмотреть процессы.",
                    "emotion": "focused",
                }

            # 2. Утреннее приветствие (один раз в день)
            if candidate is None and 8 <= hour <= 11 and "morning_greeting" not in done_today:
                rem_note = (
                    f" На сегодня есть активных напоминаний: {int(pending_reminders)}."
                    if int(pending_reminders or 0) > 0
                    else " День свободен, готов помогать по первому слову."
                )
                candidate = {
                    "kind": "morning_greeting",
                    "title": "Доброе утро!",
                    "text": f"Я на посту и готов к работе.{rem_note}",
                    "emotion": "happy",
                    "once_per_day": True,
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
                }
                self._state["last_break_ts"] = ts

            # 4. Вечерняя спокойная сводка (один раз в день)
            if candidate is None and 19 <= hour <= 22 and "evening_wrap" not in done_today:
                rem_part = (
                    f" Осталось активных напоминаний: {int(pending_reminders)}."
                    if int(pending_reminders or 0) > 0
                    else " Открытых напоминаний на вечер не осталось."
                )
                candidate = {
                    "kind": "evening_wrap",
                    "title": "Вечерняя сводка",
                    "text": f"Рабочий день подходит к концу.{rem_part}",
                    "emotion": "happy",
                    "once_per_day": True,
                }

            # 5. Принудительный мягкий check-in (например, по ручному запросу «как дела/проверь обстановку»)
            if candidate is None and force:
                candidate = {
                    "kind": "gentle_checkin",
                    "title": "Ной рядом",
                    "text": "Всё работает штатно. Могу помочь с заметками, музыкой, переводом с экрана или системными задачами.",
                    "emotion": "happy",
                }

            if candidate is None:
                return None

            kind = str(candidate["kind"])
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
                cpu = float(metrics.get("cpu_pct") or 0.0)
                ram = float(metrics.get("ram_pct") or 0.0)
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

