"""Разум Ной — фасад интеграции подсистем памяти, саморазвития и модулей.

Локально и приватно на устройстве пользователя:

  • ПАМЯТЬ            → noah/mind/memory.py: долговременные факты с версиями,
                        летопись размышлений, сохраняется между запусками;
  • САМОРАЗВИТИЕ      → noah/mind/evolution.py: циклы самоанализа (роль
                        selfdev), отчёты с датой, бэклог идей, предложения
                        (код не переписывается автоматически без подтверждения);
  • МОДУЛИ ПО ЗАПРОСУ → noah/mind/modules.py: встроенные + манифесты,
                        запуск по фразе, в фоне, с тайм-аутом.

Быстрые пути Разума (phrase shortcuts) проверяются до вызова модели в
NoahCore.handle_message:
  «запомни …» / «что ты помнишь» / «проверь себя» / «что ты надумал» /
  «включи саморазвитие» / «выключи саморазвитие» / «запусти модуль …» /
  «результат модуля» / «идеи» / «принять идею N» / «отклонить идею N».

Разум никогда не бросает исключения наружу и не трогает шину,
пути данных и блок Надзирателя.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import threading
from pathlib import Path

try:
    from noah import BASE_DIR
except Exception:                       # pragma: no cover — прямой запуск
    BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from noah.paths import data_root
except Exception:                       # pragma: no cover
    def data_root() -> Path:
        return Path(__file__).resolve().parent.parent.parent / "data"

try:
    from noah.journal import log as _jlog
except Exception:                       # pragma: no cover
    def _jlog(*a, **k):
        pass

from noah.mind.memory import KnowledgeStore
from noah.mind.knowledge import SemanticLayer
from noah.mind.evolution import EvolutionEngine
from noah.mind.modules import ModuleRegistry

_EVOLUTION_ARTIFACTS = (
    "evolution_state.json", "recovery_state.json", "ideas.db",
    "ideas.db-wal", "ideas.db-shm", "ideas.db-journal",
    "reviews", "proposals", "checkpoints",
)


class Mind:
    """Фасад Разума: память + саморазвитие + модули по запросу."""

    def __init__(self, data_dir: str | Path | None = None,
                 profile: str = "default", cfg: dict | None = None,
                 version: str = "", usage_provider=None):
        cfg = dict(cfg or {})
        mcfg = dict(cfg.get("mind") or {})
        usage_cfg = dict(mcfg.get("usage_patterns") or {})
        usage_patterns_enabled = bool(usage_cfg.get("enabled", False))
        if not usage_patterns_enabled:
            usage_provider = None
        root = Path(data_dir) if data_dir else Path(data_root()) / "mind"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.dir = root.resolve(strict=True)
        self.profile = str(profile or "default").strip() or "default"
        self._evolution_cfg = mcfg
        self._version = str(version or "")
        self._usage_provider = usage_provider
        self._usage_patterns_enabled = usage_patterns_enabled
        self._evolution_core = None
        self.knowledge = KnowledgeStore(self.dir / "memory.db", profile=self.profile)
        self.semantic = SemanticLayer(self.knowledge, profile=self.profile)
        self.evolution = self._create_evolution()
        self.modules = ModuleRegistry(
            root, base_dir=BASE_DIR,
            modules_dir=(mcfg.get("modules_dir") or None),
            store=self.knowledge)
        self._brain_lock = threading.Lock()
        self._evolution_control_lock = threading.RLock()
        self._router = None
        self._router_sig: str = ""
        self._pending_confirm: str | None = None
        self._dialogue_mem = None

    def _evolution_dir_for(self, profile: str) -> Path:
        """Use legacy Mind storage only for default; isolate named profiles."""
        if profile == "default":
            return self.dir
        profiles_root = self.dir / "profiles"
        profiles_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        root_info = profiles_root.lstat()
        if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
            raise PermissionError("Mind profile storage must be a private directory")
        profiles_resolved = profiles_root.resolve(strict=True)
        if profiles_resolved.parent != self.dir:
            raise PermissionError("Mind profile storage escaped its root")
        if os.name != "nt":
            try:
                os.chmod(profiles_root, 0o700)
            except OSError:
                pass
        digest = hashlib.sha256(profile.encode("utf-8")).hexdigest()
        target = profiles_root / digest
        try:
            target_info = target.lstat()
        except FileNotFoundError:
            return target
        if not stat.S_ISDIR(target_info.st_mode) or stat.S_ISLNK(target_info.st_mode):
            raise PermissionError("Mind profile workspace must be a private directory")
        if target.resolve(strict=True).parent != profiles_resolved:
            raise PermissionError("Mind profile workspace escaped its root")
        return target

    @classmethod
    def _private_tree_is_safe(cls, path: Path) -> bool:
        """Reject links, special files, and multiply-linked files before cleanup/move."""
        try:
            info = path.lstat()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if stat.S_ISLNK(info.st_mode):
            return False
        if stat.S_ISDIR(info.st_mode):
            try:
                return all(cls._private_tree_is_safe(child) for child in path.iterdir())
            except OSError:
                return False
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1

    def _ensure_profile_workspace(self, path: Path) -> bool:
        try:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = path.lstat()
            resolved = path.resolve(strict=True)
            root = self.dir.resolve(strict=True)
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                return False
            resolved.relative_to(root)
            if os.name != "nt":
                os.chmod(path, 0o700)
            return True
        except (OSError, RuntimeError, ValueError):
            return False

    def _move_evolution_profile_data(self, old: str, new: str) -> bool:
        if old == new:
            return True
        try:
            old_dir = self._evolution_dir_for(old)
            new_dir = self._evolution_dir_for(new)
        except (OSError, RuntimeError, TypeError, ValueError, PermissionError):
            return False
        if old == "default" or new == "default":
            source_root = old_dir
            destination_root = new_dir
            if not self._ensure_profile_workspace(destination_root):
                return False
            success = True
            for name in _EVOLUTION_ARTIFACTS:
                source = source_root / name
                destination = destination_root / name
                if not os.path.lexists(source):
                    continue
                if os.path.lexists(destination) or not self._private_tree_is_safe(source):
                    success = False
                    continue
                try:
                    os.replace(source, destination)
                except OSError:
                    success = False
            if old != "default" and os.path.lexists(old_dir):
                try:
                    if self._private_tree_is_safe(old_dir) and not any(old_dir.iterdir()):
                        old_dir.rmdir()
                except OSError:
                    success = False
            return success
        if not os.path.lexists(old_dir):
            return True
        if os.path.lexists(new_dir) or not self._private_tree_is_safe(old_dir):
            return False
        try:
            if not self._ensure_profile_workspace(new_dir.parent):
                return False
            os.replace(old_dir, new_dir)
            return True
        except OSError:
            return False

    def _remove_evolution_profile_data(self, profile: str) -> bool:
        try:
            directory = self._evolution_dir_for(profile)
        except (OSError, RuntimeError, TypeError, ValueError, PermissionError):
            return False
        targets = (
            [directory / name for name in _EVOLUTION_ARTIFACTS]
            if profile == "default" else [directory]
        )
        success = True
        for target in targets:
            if not os.path.lexists(target):
                continue
            if not self._private_tree_is_safe(target):
                success = False
                continue
            try:
                info = target.lstat()
                if stat.S_ISDIR(info.st_mode):
                    shutil.rmtree(target)
                else:
                    target.unlink()
            except OSError:
                success = False
        return success

    def _create_evolution(self) -> EvolutionEngine:
        return EvolutionEngine(
            self._evolution_dir_for(self.profile),
            knowledge=self.knowledge,
            brain=self._ask_brain,
            cfg=self._evolution_cfg,
            version=self._version,
            base_dir=BASE_DIR,
            usage_provider=self._usage_provider,
            usage_patterns_enabled=self._usage_patterns_enabled,
            brain_local_only=True,
        )

    def _usage_patterns_for_child(self, *, limit: int = 20) -> list[dict]:
        if not self._usage_patterns_enabled or self._usage_provider is None:
            return []
        try:
            rows = self.evolution._collect_usage_patterns()
        except Exception:
            return []
        return rows[:max(0, min(20, int(limit)))] if isinstance(rows, list) else []

    def set_evolution_core(self, client) -> bool:
        """Attach the profile-bound process client; never silently fall back."""
        self._evolution_core = client
        if client is None:
            return True
        try:
            client.set_usage_provider(self._usage_patterns_for_child)
            return bool(client.configure_usage(
                enabled=self._usage_patterns_enabled,
                retention_days=self.evolution._usage_retention_days,
                usage_provider=self._usage_patterns_for_child,
            ))
        except Exception:
            return False

    def configure_usage_patterns(
        self,
        *,
        enabled: bool,
        retention_days: int,
        usage_provider,
    ) -> bool:
        """Apply usage consent to the local facade and isolated evolution core."""
        self._usage_patterns_enabled = bool(enabled)
        self._usage_provider = usage_provider if enabled else None
        self.evolution.configure_usage_patterns(
            enabled=enabled,
            retention_days=retention_days,
            usage_provider=self._usage_provider,
        )
        client = self._evolution_core
        if client is None:
            return True
        try:
            return bool(client.configure_usage(
                enabled=enabled,
                retention_days=retention_days,
                usage_provider=self._usage_patterns_for_child if enabled else None,
            ))
        except Exception:
            return False

    def _set_evolve(self, enabled: bool) -> dict:
        """Persist scheduler state and stop an in-flight child cycle on disable."""
        with self._evolution_control_lock:
            state = self.evolution.set_evolve(bool(enabled))
            client = self._evolution_core
            if enabled and client is not None:
                try:
                    state["worker_ready"] = bool(client.start())
                    if not state["worker_ready"]:
                        _jlog(
                            "разум", "evolution_worker_start_error",
                            detail="саморазвитие включено, но отдельное ядро не прошло handshake",
                            level="w",
                        )
                except Exception as exc:
                    state["worker_ready"] = False
                    _jlog(
                        "разум", "evolution_worker_start_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w",
                    )
            elif not enabled and client is not None:
                try:
                    if client.suspend(force=True) is False:
                        _jlog(
                            "разум", "evolution_worker_stop_error",
                            detail="не удалось остановить отдельное ядро после отключения саморазвития",
                            level="w",
                        )
                except Exception as exc:
                    _jlog(
                        "разум", "evolution_worker_stop_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w",
                    )
            return state

    def set_dialogue_memory(self, mem) -> None:
        """Привязать историю диалогов (noah.memory.Memory) для поиска и консолидации."""
        self._dialogue_mem = mem

    def set_profile(self, profile: str) -> None:
        """Переключить Mind и саморазвитие на отдельное пространство профиля."""
        prof = str(profile or "default").strip() or "default"
        if prof == self.profile:
            return
        client = self._evolution_core
        if client is not None:
            try:
                if client.suspend(force=True) is False:
                    return
            except Exception:
                return
        old_evolution = self.evolution
        try:
            old_evolution.close()
        except Exception:
            pass
        self.profile = prof
        self.knowledge.profile = prof
        self.semantic.profile = prof
        self.evolution = self._create_evolution()
        if client is not None:
            try:
                client.set_profile(prof)
                client.configure_usage(
                    enabled=self._usage_patterns_enabled,
                    retention_days=self.evolution._usage_retention_days,
                    usage_provider=self._usage_patterns_for_child
                    if self._usage_patterns_enabled else None,
                )
            except Exception:
                # The primary Mind remains available, but self-development
                # calls fail closed when its dedicated process is unavailable.
                pass

    def rename_profile(self, old: str, new: str) -> bool:
        """Rename scoped knowledge and move only that profile's selfdev files."""
        old_profile = str(old or "default").strip() or "default"
        new_profile = str(new or "default").strip() or "default"
        if not old_profile or not new_profile:
            return False
        is_active = self.profile == old_profile
        client = self._evolution_core
        if is_active:
            if client is not None:
                try:
                    if client.suspend(force=True) is False:
                        return False
                except Exception:
                    return False
            try:
                self.evolution.close()
            except Exception:
                pass
        moved = self._move_evolution_profile_data(old_profile, new_profile)
        try:
            self.knowledge.rename_profile(old_profile, new_profile)
        except Exception:
            return False
        if is_active and moved:
            self.set_profile(new_profile)
        return moved

    def delete_profile(self, profile: str) -> bool:
        """Delete one profile's selfdev files and profile-scoped knowledge."""
        target = str(profile or "default").strip() or "default"
        is_active = self.profile == target
        client = self._evolution_core
        if is_active:
            if client is not None:
                try:
                    if client.suspend(force=True) is False:
                        return False
                except Exception:
                    return False
            try:
                self.evolution.close()
            except Exception:
                pass
        try:
            self.knowledge.delete_profile(target)
        except Exception:
            return False
        return self._remove_evolution_profile_data(target)

    def reset_router(self) -> None:
        """Сбросить кэш маршрутизатора (после смены настроек мозгов)."""
        with self._brain_lock:
            self._router = None
            self._router_sig = ""

    def mark_user_activity(self, ts: float | None = None) -> None:
        """Сообщить локальному фасаду и отдельному selfdev-ядру о диалоге."""
        try:
            self.evolution.mark_user_activity(ts=ts)
        except Exception:
            pass
        if self._evolution_core is not None:
            try:
                self._evolution_core.mark_user_activity(ts=ts)
            except Exception:
                pass

    def _review_now(self, trigger: str, *, background: bool = True) -> str:
        """Route cycle execution to the child whenever one is attached."""
        client = self._evolution_core
        if client is None:
            return self.evolution.review_now(trigger=trigger, background=background)
        try:
            result = client.review(trigger, background=background)
        except Exception:
            result = None
        if result is None:
            return (
                "Ядро саморазвития временно недоступно; обычная работа Ноя "
                "продолжается, самоанализ в основном ядре не запускается."
            )
        error = str(result.get("error") or "") if isinstance(result, dict) else ""
        if error == "busy":
            return "Самоанализ уже идёт — подождите немного, потом скажите «что ты надумал»."
        if error:
            return "Ядро саморазвития отклонило запрос; цикл не запускался."
        if background:
            return (
                "Принято — отдельное ядро саморазвития проводит анализ. "
                "Это займёт немного времени: потом скажите «что ты надумал», "
                "отчёт сохранится в памяти."
            )
        text = result.get("text") if isinstance(result, dict) else None
        return str(text or "Самоанализ не завершён: ответ ядра пуст.")

    # ------------------------------------------------------------ мозг (роль selfdev)
    def _ask_brain(self, system: str, user: str, *,
                   local_only: bool = False) -> str | None:
        """Вызов selfdev; при анализе desktop-агрегатов принудительно исключает облако."""
        import json as _json
        _cfg: dict = {}
        try:
            from noah.config import load as load_config
            _cfg = load_config() or {}
        except Exception:
            _cfg = {}

        brains_cfg = _cfg.get("brains") or {}
        privacy_cfg = _cfg.get("privacy") or {}
        try:
            sig = _json.dumps({"brains": brains_cfg, "privacy": privacy_cfg}, sort_keys=True, ensure_ascii=False)
        except Exception:
            sig = ""

        with self._brain_lock:
            router = self._router
            same = bool(router is not None and (not sig or sig == self._router_sig))
        if not same:
            try:
                from noah.brains import Router
                router = Router(brains_cfg, privacy_cfg)
                with self._brain_lock:
                    self._router = router
                    self._router_sig = sig
            except Exception as exc:
                _jlog("разум", "router_init_error",
                      detail=f"{type(exc).__name__}: {exc}", level="e")
                return None

        try:
            prep = getattr(router, "prepare_role_server", None)
            if callable(prep):
                prep("selfdev", cfg=_cfg)
        except Exception as exc:
            _jlog("разум", "selfdev_server_warn",
                  detail=f"{type(exc).__name__}: {exc}", level="w")

        try:
            chat_kwargs = {"tools": None, "role": "selfdev", "on_delta": None}
            if local_only:
                chat_kwargs["local_only"] = True
            content, _tcs, _label = router.chat(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                **chat_kwargs)
            return content
        except Exception as exc:
            _jlog("разум", "brain_error",
                  detail=f"{type(exc).__name__}: {exc}", level="e")
            return None

    # ------------------------------------------------------------ быстрые пути
    def preprocess(self, text: str) -> str | None:
        """Быстрые ответы Разума до мозга; None — пусть отвечает мозг."""
        t = str(text or "").strip()
        low = t.lower().strip(" !.?…")
        if not low:
            return None

        # 1) «запомни(, что) …» / «помни, что …»
        m = re.match(r"^(?:ной[,!\s]+)?(?:ну\s+)?(?:пожалуйста\s+)?"
                     r"(?:запомни(?:,?\s*что)?|помни(?:,?\s*что)?|запиши(?:\s+в\s+память)?(?:,?\s*что)?)[,:\s]+(.+)$",
                     t, flags=re.IGNORECASE)
        if m:
            content = m.group(1).strip().rstrip(" .")
            if content:
                nid = self.knowledge.remember(content, source="пользователь", importance=2)
                if nid:
                    try:
                        self.semantic.index_note(nid, content, source="пользователь")
                        self.semantic.cognify(content, source="пользователь", store_note=False, note_id=nid)
                    except Exception:
                        pass
                    return (f"Запомнил в постоянную память: «{content[:160]}». "
                            "Переживёт любой перезапуск.")
                return "С этим уже знаком — вторую копию в память не кладу."

        # 2) саморазвитие вкл/выкл/статус
        if re.search(r"(?:включи|запусти|включить)\s+(?:режим\s+)?саморазвит", low):
            state = self._set_evolve(True)
            if state.get("worker_ready") is False:
                return (
                    "Саморазвитие включено, но отдельное ядро пока недоступно. "
                    "Я не буду запускать цикл в основном процессе; повторная попытка "
                    "произойдёт автоматически."
                )
            return ("Саморазвитие включено: буду раз в час тихо оглядывать себя "
                    "и собирать идеи. Код сам не правлю — каждое изменение "
                    "сначала показываю вам.")
        if re.search(r"(?:выключи|останови|отключи)\s+(?:режим\s+)?саморазвит", low):
            self._set_evolve(False)
            return "Саморазвитие выключено. Память и модули по запросу продолжат работать."
        if re.search(r"(?:статус|состояние)\s+(?:саморазвит|разума)", low) \
                or low in ("статус разума", "как ты развиваешься"):
            return self.evolution.status_summary()

        # 3) самоанализ
        if re.search(r"(проверь|проверьте)\s+(себя|себя,?\s*ноя|себя\s*ноя)", low) \
                or low in ("самоанализ", "отчёт о развитии", "самообследование") \
                or re.search(r"(?:сделай|запусти)\s+самоанализ", low):
            return self._review_now(trigger="пользователь", background=True)

        # 4) результат самоанализа
        if low in ("что ты надумал", "что надумал", "результат самоанализа",
                   "результаты самоанализа", "последний отчёт") \
                or re.search(r"(?:что)\s+(?:ты\s+)?надума(?:л|ешь)", low):
            return self.evolution.last_report()

        # 5) идеи: список / принять / отклонить / сделано
        m_app = re.search(r"(?:приня(?:ть|л)|одобри(?:ть|л)?)\s+(?:идею|предложение)\s*№?\s*(\d+)", low)
        if m_app:
            num = int(m_app.group(1))
            res = self.evolution.idea_approve(num, by="пользователь")
            if res.get("status") == "ok":
                return (f"Идея №{num} одобрена: файл-предложение готов в "
                        "data/mind/proposals. Код сам не правлю — реализуем "
                        "вместе на обслуживании.")
            return f"Идеи №{num} нет — посмотрите список: скажите «идеи»."
        m_rej = re.search(r"(?:отклони(?:ть|л)?|нет)\s+(?:идею|предложение)\s*№?\s*(\d+)", low)
        if m_rej:
            num = int(m_rej.group(1))
            return ("Идея отклонена, в бэклоге помечена."
                    if self.evolution.idea_reject(num)
                    else f"Идеи №{num} не нашлось.")
        if re.search(r"идея\s*№?\s*(\d+)\s+сделана", low) or \
                re.search(r"(?:сделано|выполнено)\s+идея\s*№?\s*(\d+)", low):
            num = int(re.search(r"№?\s*(\d+)", low).group(1))
            return ("Поздравляю нас: идея закрыта."
                    if self.evolution.idea_done(num)
                    else f"Идеи №{num} не нашлось.")
        if low in ("идеи", "список идей", "что ты хочешь улучшить", "бэклог"):
            items = self.evolution.ideas(limit=8)
            if not items:
                return ("Бэклог улучшений пуст. Включите саморазвитие — и "
                        "после самоанализа идеи появятся здесь.")
            lines = ["Мой бэклог улучшений (новая — жду вашего решения):"]
            for it in items:
                mark = {"новая": "•", "одобрена": "✔", "отклонена": "✗",
                        "сделана": "★"}.get(it["status"], "•")
                lines.append(f"{mark} №{it['id']} [{it['status']}] "
                             f"{it['title'][:80]}")
            lines.append("Одобрить: «принять идею N», отклонить: «отклонить идею N».")
            return "\n".join(lines)

        # 6) модули по запросу
        m = re.match(r"^(?:запусти(?:ть)?|выполни(?:ть)?)\s+модуль\s+(.+)$", low)
        if m:
            name = m.group(1).strip(" «»\"")
            confirmed = low.startswith("подтверждаю") or "подтверждаю" in low
            res = self.modules.run_async(name, confirmed=confirmed)
            if res.get("status") == "started":
                return res["message"]
            return res.get("message", "Модуль не запустился.")
        if low.startswith("подтверждаю") and self._pending_confirm:
            name = self._pending_confirm
            self._pending_confirm = None
            res = self.modules.run_async(name, confirmed=True)
            return res.get("message", "Запускаю.")
        if low in ("результат модуля", "результаты модуля"):
            return self.modules.last_result()
        mod = self.modules.find_by_phrase(low)
        if mod is not None and re.search(
                r"(провер|покажи|запусти|диагност|здоров|сводк)", low):
            res = self.modules.run_async(mod["name"],
                                         confirmed="подтверждаю" in low)
            if res.get("status") == "need_confirm":
                self._pending_confirm = mod["name"]
            return res.get("message", "Запускаю модуль.")

        # 7) «что ты помнишь» — ТОЛЬКО общие запросы о всей памяти, не предметные вопросы
        if re.fullmatch(
            r"(?:ной[,!\s]+)?(?:что\s+(?:ты\s+)?(?:помнишь|знаешь)(?:\s+(?:про\s+меня|обо\s+мне))?|"
            r"моя\s+память|твоя\s+память|покажи\s+память|что\s+помнишь)",
            low,
        ):
            return self.knowledge.digest()

        # 8) «найди в диалогах …» / «что мы обсуждали про …»
        m_dlg = re.match(
            r"^(?:ной[,!\s]+)?(?:найди|поищи|вспомни)\s+в\s+диалог[аеиух]*\s+(?:про\s+|о\s+|об\s+)?(.+)$",
            low,
        ) or re.match(
            r"^(?:ной[,!\s]+)?что\s+мы\s+(?:обсуждали|говорили)\s+(?:про|о|об)\s+(.+?)[\s?!.]*$",
            low,
        )
        if m_dlg and self._dialogue_mem is not None:
            q_str = m_dlg.group(1).strip()
            hits = self._dialogue_mem.search_dialogues(q_str, limit=6)
            if not hits:
                return f"В прошлых диалогах этого профиля упоминаний «{q_str}» не нашлось."
            lines = [f"Нашла в прошлых диалогах по запросу «{q_str}»:"]
            for h in hits:
                who = "Вы" if h.get("role") == "user" else "Ной"
                lines.append(f"• [{who}] {str(h.get('content') or '')[:140]}")
            return "\n".join(lines)

        return None

    # ------------------------------------------------------------ контекст мозга
    def context_block(self, user_text: str, top_k: int | None = None) -> str | None:
        """Блок «Память Ной» для контекста диалога (короткий, релевантный).

        Объединяет семантический поиск по долговременной памяти,
        multi-hop граф знаний и активную карточку-личность.
        """
        try:
            k = int(top_k or 6)
            sem = self.semantic.context_block(user_text, top_k=k)
            graph = self.knowledge.graph_context(user_text)
            if sem:
                parts = [sem]
                if graph and graph not in sem:
                    parts.append(graph)
            else:
                parts = [self.knowledge.context_block(user_text, top_k=k)]
                if graph:
                    parts.append(graph)
            # v0.37.0: активная карточка-личность — в тот же блок контекста;
            # карточки нет — блок не меняется ни на символ.
            try:
                from noah import personas as _personas
                persona = _personas.persona_block()
                if persona:
                    parts.append(persona)
            except Exception:
                pass
            return "\n\n".join(p for p in parts if p) or None
        except Exception:
            return None

    def cognify_turn(self, user_text: str) -> dict | None:
        """Авто-извлечение триплетов/фактов из реплики пользователя (если явные)."""
        try:
            from noah.mind.knowledge import extract_knowledge_triplets
            txt = str(user_text or "").strip()
            if len(txt) < 10:
                return None
            triplets = extract_knowledge_triplets(txt)
            if not triplets:
                return None
            return self.semantic.cognify(txt, source="диалог", store_note=True)
        except Exception:
            return None

    # ------------------------------------------------------------ пульс задач
    def pulse(self, *, user_busy: bool = False) -> dict | None:
        """Сигнал планировщика; цикл выполняет отдельное selfdev-ядро."""
        try:
            client = self._evolution_core
            if client is None:
                if not self.evolution.evolve_enabled():
                    return None
                return self.evolution.pulse(user_busy=bool(user_busy))
            with self._evolution_control_lock:
                if not self.evolution.evolve_enabled():
                    return None
                return client.pulse(user_busy=bool(user_busy), wait=False)
        except Exception:
            return None

    # ------------------------------------------------------------ API для ядра/UI
    def mind_action(self, action: str = "status", **kw) -> dict:
        """Команды Разума: msg_type 'mind' в шине / tool-обработчик 'mind'."""
        a = str(action or "status").lower()
        try:
            if a == "remember":
                txt = str(kw.get("content", ""))
                nid = self.knowledge.remember(txt,
                                              topic=kw.get("topic"),
                                              kind=kw.get("kind", "факт"),
                                              importance=int(kw.get("importance", 1)),
                                              source=str(kw.get("source", "ядро")))
                if nid:
                    self.semantic.index_note(nid, txt, source=str(kw.get("source", "ядро")))
                    self.semantic.cognify(txt, source=str(kw.get("source", "ядро")), store_note=False, note_id=nid)
                return {"status": "ok", "id": nid} if nid else \
                    {"status": "ignored", "message": "пусто или дубликат"}
            if a == "cognify":
                return self.semantic.cognify(
                    str(kw.get("text", "")),
                    source=str(kw.get("source", "диалог")),
                    topic=kw.get("topic"),
                    importance=int(kw.get("importance", 1)),
                    store_note=bool(kw.get("store_note", True)),
                )
            if a == "ingest_doc":
                return self.semantic.ingest_document(
                    str(kw.get("path", "")),
                    source=str(kw.get("source", "")),
                    topic=kw.get("topic"),
                )
            if a == "semantic_search":
                res = self.semantic.retrieve(
                    str(kw.get("query", "")),
                    top_k=int(kw.get("top_k", 6)),
                    hops=int(kw.get("hops", 2)),
                )
                return {"status": "ok", **res}
            if a == "graph_traverse":
                seeds = kw.get("seeds") or [str(kw.get("name", ""))]
                if isinstance(seeds, str):
                    seeds = [seeds]
                paths = self.semantic.traverse_graph(
                    [str(s) for s in seeds if str(s).strip()],
                    hops=int(kw.get("hops", 2)),
                    max_paths=int(kw.get("max_paths", 12)),
                )
                return {"status": "ok", "paths": paths}
            if a == "search":
                return {"status": "ok",
                        "items": self.knowledge.search(str(kw.get("query", "")),
                                                       top_k=int(kw.get("top_k", 6)))}
            if a == "digest":
                return {"status": "ok", "text": self.knowledge.digest()}
            if a == "forget":
                return {"status": "ok" if self.knowledge.forget(int(kw["id"]))
                        else "not_found"}
            if a == "edit":
                nid = int(kw["id"])
                new_txt = str(kw.get("content", ""))
                ok = self.knowledge.edit(nid, new_txt)
                if ok and new_txt.strip():
                    self.semantic.index_note(nid, new_txt, source=str(kw.get("source", "правка")))
                return {"status": "ok" if ok else "not_found"}
            if a == "history":
                return {"status": "ok", "items": self.knowledge.history(int(kw["id"]))}
            if a == "reflections":
                return {"status": "ok",
                        "items": self.knowledge.reflections(int(kw.get("limit", 10)))}
            if a == "reflection_add":
                nid = self.knowledge.add_reflection(
                    str(kw.get("kind", "mobile_usage")),
                    str(kw.get("title", "отчёт")),
                    str(kw.get("body", "")),
                    profile=self.profile)
                return {"status": "ok", "id": nid} if nid else \
                    {"status": "ignored", "message": "пустой размышление"}
            if a == "remember_mobile":
                # привычки телефонного использования → общая память
                nid = self.knowledge.remember(
                    str(kw.get("content", "")),
                    topic=kw.get("topic"), kind=kw.get("kind", "привычка"),
                    importance=int(kw.get("importance", 2)),
                    source=str(kw.get("source", "самосовершенствование")))
                return {"status": "ok", "id": nid} if nid else \
                    {"status": "ignored", "message": "пусто или дубликат"}
            if a == "graph_link":
                ok = self.knowledge.graph_link(str(kw.get("src", "")),
                                               str(kw.get("dst", "")),
                                               str(kw.get("relation", "связь")))
                return {"status": "ok"} if ok else {
                    "status": "ignored", "message": "пустая сущность — связь не создана"}
            if a == "graph_query":
                node = self.knowledge.graph_node(str(kw.get("name", "")))
                return {"status": "ok", "node": node} if node else \
                    {"status": "not_found", "message": "сущность не найдена в графе знаний"}
            if a == "graph_stats":
                st = self.knowledge.graph_stats()
                if not st.get("nodes"):
                    try:
                        for n in (self.knowledge.notes(limit=60) or []):
                            txt = str(n.get("content") or "").strip()
                            if txt:
                                self.semantic.cognify(
                                    txt,
                                    source=str(n.get("source") or "память"),
                                    store_note=False,
                                    note_id=int(n.get("id") or 0),
                                )
                        st = self.knowledge.graph_stats()
                    except Exception:
                        pass
                return {"status": "ok", **st}
            if a == "graph_export":
                return {"status": "ok", "graph": self.knowledge.graph_export()}
            if a == "graph_import":
                added = self.knowledge.graph_import(kw.get("graph") or {})
                return {"status": "ok", "added": added}
            if a == "review_now":
                bg = bool(kw.get("background", not bool(kw.get("sync", False))))
                return {"status": "ok",
                        "text": self._review_now(trigger="ядро", background=bg)}
            if a == "review_status":
                return {"status": "ok", "text": self.evolution.status_summary(),
                        "last_report": self.evolution.last_report()}
            if a in ("evolve_on", "evolve_off"):
                st = self._set_evolve(a == "evolve_on")
                result = {"status": "ok", "evolve": bool(st.get("evolve"))}
                if "worker_ready" in st:
                    result["worker_ready"] = bool(st["worker_ready"])
                return result
            if a == "ideas":
                return {"status": "ok",
                        "items": self.evolution.ideas(status=kw.get("status"))}
            if a == "idea_add":
                nid = self.evolution.idea_add(str(kw.get("title", "")),
                                              str(kw.get("detail", "")),
                                              origin=str(kw.get("origin", "пользователь")))
                return {"status": "ok", "id": nid} if nid else {"status": "ignored"}
            if a == "approve_idea":
                return self.evolution.idea_approve(int(kw["id"]), by="ядро")
            if a == "reject_idea":
                return {"status": "ok" if self.evolution.idea_reject(int(kw["id"]))
                        else "not_found"}
            if a == "done_idea":
                return {"status": "ok" if self.evolution.idea_done(
                            int(kw["id"]), str(kw.get("note", ""))) else "not_found"}
            if a == "modules":
                return {"status": "ok", "items": self.modules.list_modules()}
            if a == "run_module":
                if kw.get("sync"):
                    return self.modules.run(str(kw.get("name", "")),
                                            confirmed=bool(kw.get("confirmed")))
                return self.modules.run_async(str(kw.get("name", "")),
                                              confirmed=bool(kw.get("confirmed")))
            if a == "module_result":
                return {"status": "ok", "text": self.modules.last_result()}
            if a == "consolidate":
                from noah.mind.memory import MemoryConsolidator
                cons = MemoryConsolidator()
                return cons.consolidate(
                    self.knowledge,
                    dialogue_memory=self._dialogue_mem,
                    brain=(self._ask_brain if kw.get("use_brain") else None),
                )
            if a == "daily_digest":
                from noah.mind.memory import MemoryConsolidator
                cons = MemoryConsolidator()
                return cons.build_daily_digest(
                    self.knowledge,
                    parked_tasks=kw.get("parked_tasks"),
                    reminders=kw.get("reminders"),
                    hours=int(kw.get("hours", 24) or 24),
                )
            if a == "what_i_know":
                lim = max(10, min(300, int(kw.get("limit", 100) or 100)))
                return {
                    "status": "ok",
                    "notes": self.knowledge.notes(limit=lim),
                    "graph": self.knowledge.graph_stats(),
                    "reflections": self.knowledge.reflections(limit=10),
                }
            if a == "dialogue_search":
                q = str(kw.get("query", "")).strip()
                if not self._dialogue_mem:
                    return {"status": "ok", "items": [], "message": "Диалоговая БД не привязана."}
                items = self._dialogue_mem.search_dialogues(q, limit=int(kw.get("limit", 12)))
                return {"status": "ok", "items": items}
            if a == "checkpoints":
                return {"status": "ok", "items": self.evolution.list_checkpoints(limit=int(kw.get("limit", 20)))}
            if a == "checkpoint_create":
                cp = self.evolution.create_checkpoint(
                    label=str(kw.get("label", "manual")),
                    files=kw.get("files"),
                )
                return {"status": "ok", "checkpoint": cp}
            if a == "rollback_checkpoint":
                return self.evolution.rollback_checkpoint(str(kw["checkpoint_id"]))
            if a == "recovery_status":
                return {"status": "ok", "recovery": self.evolution.recovery.load()}
            if a == "triad_verify":
                patch_files = kw.get("patch_files") or {}
                if kw.get("run_sandbox", True):
                    return self.evolution.propose_and_verify_patch(
                        title=str(kw.get("title", "patch")),
                        patch_files=patch_files,
                        description=str(kw.get("description", "")),
                        test_targets=kw.get("test_targets"),
                    )
                from noah.mind.evolution import triad_review
                return {"status": "ok", "triad": triad_review(patch_files, brain=(self._ask_brain if kw.get("use_brain") else None))}
            if a == "status":
                return {"status": "ok",
                        "evolve": self.evolution.evolve_enabled(),
                        "memory": self.knowledge.stats(),
                        "evolution": self.evolution.status_summary(),
                        "checkpoints": len(self.evolution.list_checkpoints(limit=50)),
                        "modules": [m["name"] for m in self.modules.list_modules()]}
            return {"status": "unknown_action", "action": a}
        except KeyError as exc:
            return {"status": "error", "message": f"нет аргумента {exc}"}
        except Exception as exc:                     # noqa: BLE001 — не падаем
            return {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

    def status_summary(self) -> str:
        try:
            st = self.knowledge.stats()
            return (f"Разум Ной активен: память {st['notes']} фактов, "
                    f"{st['reflections']} размышлений; "
                    + self.evolution.status_summary())
        except Exception:
            return "Разум Ной активен (память ещё не читалась)."

    def close(self) -> None:
        client = self._evolution_core
        if client is not None:
            try:
                client.suspend(force=True)
            except Exception:
                pass
        try:
            self.evolution.close()
        except Exception:
            pass
        try:
            self.knowledge.close()
        except Exception:
            pass
