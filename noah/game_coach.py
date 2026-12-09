"""Игровой Companion & Screen Coaching (clean-room).

Помогает игроку без читов и вмешательства в память игры:
  • распознаёт запущенную игру по процессам/окнам (Minecraft, Dota 2, CS2,
    Cyberpunk 2077, Elden Ring, Baldur's Gate 3, Witcher 3, Factorio и др.);
  • по явному запросу снимает экран + извлекает OCR-текст интерфейса/диалога/ошибки;
  • объединяет контекст с GameBridge (если подключён) и даёт тактическую/крафтовую
    подсказку через локальный мозг или встроенную базу подсказок по жанрам;
  • ведёт трекинг игровой сессии и формирует компактную пост-игровую сводку.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class GameSignature:
    slug: str
    title: str
    genre: str
    window_hints: tuple[str, ...]
    tips: tuple[str, ...]


KNOWN_GAMES: tuple[GameSignature, ...] = (
    GameSignature(
        slug="minecraft",
        title="Minecraft",
        genre="sandbox/survival",
        window_hints=("minecraft", "javaw", "fabric", "forge", "tlauncher"),
        tips=(
            "Держите при себе ведро воды, факелы и запас еды в хотбаре.",
            "На высоте Y=-54..-59 чаще всего встречаются алмазные жилы без лишней лавы.",
        ),
    ),
    GameSignature(
        slug="dota2",
        title="Dota 2",
        genre="moba",
        window_hints=("dota 2", "dota2"),
        tips=(
            "Следите за рунами мудрости каждые 7 минут и таймерами лотосов на линии.",
            "Проверьте тайминг BKB и выкупа (Buyback) перед командным боем за Рошана.",
        ),
    ),
    GameSignature(
        slug="cs2",
        title="Counter-Strike 2",
        genre="tactical-fps",
        window_hints=("counter-strike 2", "cs2", "counter-strike"),
        tips=(
            "Синхронизируйте экономику команды: делайте общий эко или общий форс-бай.",
            "Перед выходом на точку используйте дым/флеш под тайминг напарника.",
        ),
    ),
    GameSignature(
        slug="cyberpunk2077",
        title="Cyberpunk 2077",
        genre="action-rpg",
        window_hints=("cyberpunk 2077", "cyberpunk"),
        tips=(
            "Разбирайте лишнее белое/зелёное снаряжение на компоненты для апгрейда киберимплантов.",
            "В стелсе используйте взлом камер и отвлечение через окружение перед боем.",
        ),
    ),
    GameSignature(
        slug="elden_ring",
        title="Elden Ring",
        genre="souls-like",
        window_hints=("elden ring",),
        tips=(
            "Не жалейте очки в Vigor (живучесть) на ранней стадии — это снижает цену ошибки.",
            "Если босс слишком сложен, проверьте доступные талисманы сопротивления и прах призыва.",
        ),
    ),
    GameSignature(
        slug="bg3",
        title="Baldur's Gate 3",
        genre="crpg",
        window_hints=("baldur's gate 3", "baldurs gate"),
        tips=(
            "Используйте короткий отдых между сложными схватками и проверяйте высоту перед боем.",
            "Осматривайте окружение через клавишу подсветки объектов и комбинируйте поверхности.",
        ),
    ),
    GameSignature(
        slug="witcher3",
        title="The Witcher 3",
        genre="action-rpg",
        window_hints=("witcher 3", "ведьмак 3"),
        tips=(
            "Перед охотой на сильного монстра читайте Бестиарий и наносите нужное масло на клинок.",
            "Знак Квен (Quen) помогает безопасно изучать мувсет новых противников.",
        ),
    ),
    GameSignature(
        slug="factorio",
        title="Factorio",
        genre="automation",
        window_hints=("factorio",),
        tips=(
            "Оставляйте буферный зазор вдоль главной шины (Main Bus) для расширения производства.",
            "Ставьте радары и локальные ремонтные комплекты у периметра турелей.",
        ),
    ),
)


def format_hud_advice(advice: str, game_name: str = "", max_chars: int = 96) -> dict[str, Any]:
    """Сформировать компактную 5-секундную подсказку HUD (Surface over Overlay)."""
    clean_lines = [
        ln.lstrip("•-* 🎮\t ").strip()
        for ln in str(advice or "").splitlines()
        if ln.strip() and not ln.strip().startswith("🎮 Игровой коуч")
    ]
    body = " · ".join(clean_lines) if clean_lines else str(advice or "").strip()
    if len(body) > max_chars:
        body = body[: max_chars - 1].rstrip(" ,.;:") + "…"
    title = f"🎮 {game_name}" if game_name and game_name != "Неизвестная игра" else "🎮 Игровой коуч"
    return {"title": title[:40], "text": body, "ttl_sec": 5.0}


def match_game_from_titles(titles: list[str]) -> GameSignature | None:
    """Определить известную игру по заголовкам видимых окон/процессов."""
    for raw_t in titles or []:
        low = str(raw_t or "").strip().lower()
        if not low:
            continue
        for sig in KNOWN_GAMES:
            if any(h in low for h in sig.window_hints):
                return sig
    return None


class GameCoachEngine:
    """Локальный трекер игровых сессий и screen-coaching помощник."""

    def __init__(self, data_dir: str | Path) -> None:
        self._dir = Path(data_dir)
        self._path = self._dir / "game_coach.json"
        self._lock = threading.Lock()
        self._state = self._load()

    def _default(self) -> dict[str, Any]:
        return {
            "active_game": "",
            "genre": "",
            "session_start_ts": 0.0,
            "last_tip": "",
            "sessions": [],
        }

    def _load(self) -> dict[str, Any]:
        try:
            if self._path.is_file():
                d = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    base = self._default()
                    base.update(d)
                    return base
        except Exception:
            pass
        return self._default()

    def _save(self) -> None:
        try:
            from noah.atomic_io import atomic_write_json
            self._dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self._path, self._state, indent=2)
        except Exception:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                self._path.write_text(
                    json.dumps(self._state, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

    def detect_active_game(
        self,
        window_titles: list[str] | None = None,
        *,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Определить запущенную игру из переданных заголовков или живых окон ОС."""
        import math as _math
        try:
            ts = float(now_ts if now_ts is not None else time.time())
            if not _math.isfinite(ts):
                ts = time.time()
        except (TypeError, ValueError):
            ts = time.time()
        titles = list(window_titles or [])
        if not titles:
            try:
                from noah.ui.window_perch import enumerate_desktop_windows
                titles = [w.title for w in enumerate_desktop_windows()]
            except Exception:
                titles = []

        sig = match_game_from_titles(titles)
        bridge_game = ""
        try:
            from noah.game_bridge import get_bridge
            st = get_bridge().status()
            if st.get("connected") and st.get("game"):
                bridge_game = str(st["game"])
        except Exception:
            pass

        with self._lock:
            prev_game = str(self._state.get("active_game") or "")
            detected_name = sig.title if sig else bridge_game
            detected_genre = sig.genre if sig else ("sandbox/bridge" if bridge_game else "")

            if detected_name and prev_game != detected_name:
                if prev_game and float(self._state.get("session_start_ts") or 0.0) > 0:
                    self._archive_session_locked(ts)
                self._state["active_game"] = detected_name
                self._state["genre"] = detected_genre
                self._state["session_start_ts"] = ts
                self._save()
            elif not detected_name and prev_game:
                self._archive_session_locked(ts)
                self._state["active_game"] = ""
                self._state["genre"] = ""
                self._state["session_start_ts"] = 0.0
                self._save()

            start_ts = float(self._state.get("session_start_ts") or 0.0)
            dur_min = round((ts - start_ts) / 60.0, 1) if (detected_name and start_ts > 0) else 0.0
            return {
                "detected": bool(detected_name),
                "game": detected_name,
                "slug": sig.slug if sig else bridge_game.lower(),
                "genre": detected_genre,
                "duration_min": dur_min,
                "tips": list(sig.tips) if sig else [],
                "window_count": len(titles),
            }

    def _archive_session_locked(self, end_ts: float) -> None:
        g = str(self._state.get("active_game") or "")
        st = float(self._state.get("session_start_ts") or 0.0)
        if not g or st <= 0:
            return
        dur_min = max(0.1, round((end_ts - st) / 60.0, 1))
        sessions = list(self._state.get("sessions") or [])
        sessions.append({
            "game": g,
            "genre": str(self._state.get("genre") or ""),
            "started_ts": st,
            "ended_ts": end_ts,
            "duration_min": dur_min,
        })
        self._state["sessions"] = sessions[-30:]

    def coach_from_screen(
        self,
        *,
        question: str = "",
        image_path: str = "",
        ocr_text: str | None = None,
        window_titles: list[str] | None = None,
        router: Any = None,
        game_hint: str = "",
    ) -> dict[str, Any]:
        """Собрать игровой контекст (игра + экран OCR + GameBridge) и выдать совет."""
        det = self.detect_active_game(window_titles=window_titles)
        game_name = game_hint.strip() or det.get("game") or "Неизвестная игра"

        extracted_ocr = ocr_text
        shot_path = image_path.strip()
        if extracted_ocr is None:
            if not shot_path:
                try:
                    from noah.screen_translator import capture_screen_region
                    cap_res = capture_screen_region(out_dir=self._dir / "screen")
                    cap_p = cap_res[0] if isinstance(cap_res, tuple) else cap_res
                    shot_path = str(cap_p or "")
                except Exception:
                    shot_path = ""
            if shot_path and os.path.isfile(shot_path):
                try:
                    from noah.screen_translator import extract_ocr_text
                    extracted_ocr = extract_ocr_text(shot_path)
                except Exception:
                    extracted_ocr = ""
            else:
                extracted_ocr = ""

        bridge_info = {}
        try:
            from noah.game_bridge import get_bridge
            bst = get_bridge().status()
            if bst.get("connected"):
                bridge_info = bst.get("player") or {}
        except Exception:
            bridge_info = {}

        sig = match_game_from_titles([game_name])
        fallback_tips = list(sig.tips) if sig else [
            "Проверьте ключевые ресурсы/здоровье перед следующим столкновением и сохранитесь перед сложным этапом.",
        ]

        advice = ""
        model_used = "knowledge-base"
        if router is not None and (question.strip() or extracted_ocr.strip()):
            prompt_parts = [
                f"Ты честный игровой помощник (без читов). Игра: {game_name}.",
            ]
            if bridge_info:
                prompt_parts.append(f"Состояние игрока: {json.dumps(bridge_info, ensure_ascii=False)}")
            if extracted_ocr.strip():
                prompt_parts.append(f"Текст/HUD с экрана (OCR): {extracted_ocr.strip()[:900]}")
            if question.strip():
                prompt_parts.append(f"Вопрос игрока: {question.strip()}")
            else:
                prompt_parts.append("Дай короткую и практичную подсказку по текущей игровой ситуации на 2–4 пункта.")
            try:
                import inspect as _insp
                _chat_fn = router.chat
                _sig = _insp.signature(_chat_fn)
                _params = _sig.parameters
                _accepts_kw = any(p.kind == _insp.Parameter.VAR_KEYWORD for p in _params.values())
                _kw: dict[str, Any] = {}
                if _accepts_kw or "tools" in _params:
                    _kw["tools"] = None
                if _accepts_kw or "task_profile" in _params:
                    _kw["task_profile"] = "simple"
                res_chat = _chat_fn([{"role": "user", "content": "\n".join(prompt_parts)}], **_kw)
                if isinstance(res_chat, tuple) and res_chat[0]:
                    cand_adv = str(res_chat[0]).strip()
                    if cand_adv and not cand_adv.lower().startswith(("ошибка", "error:", "(no response", "не удалось подключ")):
                        advice = cand_adv
                        model_used = str(res_chat[2] or "local-llm") if len(res_chat) > 2 else "local-llm"
            except Exception:
                advice = ""

        if not advice:
            lines = [f"🎮 Игровой коуч · {game_name}"]
            if extracted_ocr.strip():
                lines.append(f"• Замечено на экране: {extracted_ocr.strip()[:220]}")
            if bridge_info:
                lines.append(f"• GameBridge: здоровье {bridge_info.get('health', '?')}, мир {bridge_info.get('world') or '?'}")
            for tp in fallback_tips[:2]:
                lines.append(f"• {tp}")
            advice = "\n".join(lines)

        with self._lock:
            self._state["last_tip"] = advice[:600]
            self._save()

        return {
            "ok": True,
            "game": game_name,
            "detected": det.get("detected", False),
            "genre": det.get("genre", ""),
            "ocr_excerpt": extracted_ocr.strip()[:300],
            "advice": advice,
            "hud": format_hud_advice(advice, game_name),
            "model": model_used,
            "image_path": shot_path,
        }

    def session_summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active_game": self._state.get("active_game") or "",
                "genre": self._state.get("genre") or "",
                "last_tip": self._state.get("last_tip") or "",
                "sessions": list(self._state.get("sessions") or [])[-10:],
            }
