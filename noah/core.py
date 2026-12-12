"""Ядро системы Noah: обработка сообщений, роутинг действий, работа с памятью.

v0.29.6 «Ядро отвечает на шине»: раньше `python -m noah.core` выполнял
одноразовый тестовый скрипт — обрабатывал одно захардкоженное сообщение
«в никуда», печатал результат в несуществующую консоль и завершался.
В режиме исходников (bat) панель посылала вопрос в шину сообщений, а
слушателя-ответчика не существовало вовсе: Ной открывался, но молчал на
любой вопрос. Теперь модуль при запуске поднимает ПОЛНОЦЕННУЮ СЛУЖБУ
ЯДРА: подключается к шине, объявляет себя (core.info — «ядро на связи:
мозг …») и отвечает на chat.user / chat сообщением chat.assistant —
ровно тот протокол, которого ждут панель и консольный режим
(noah/console.py). Прежнее одноразовое поведение доступно флагом
--selftest.
"""
import hashlib
import os
import queue
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from noah.brains import Router
from noah.config import load as load_config, save as save_config
from noah.journal import log as journal_log
from noah.memory import Memory
from noah.cliplog import ClipStore
from noah.personal import PersonalStore
from noah.reminders import ReminderStore
from noah.fileindex import FileIndex
from noah.web import weather_response
from noah.paths import app_data_dir
from noah.actions.vision import whats_on_screen
from noah.core_chat import process_chat_turn
from noah.core_chat_language import (
    CJK_RE as _CJK_RE_CORE,
    needs_russian_retry as _needs_russian_retry_impl,
    quick_reply as _quick_reply_impl,
    user_asked_cjk as _user_asked_cjk,
)
from noah.core_chat_cache import (
    answer_cache_get,
    answer_cache_put,
    clear_answer_cache,
)
from noah.core_chat_context import (
    extract_attachments_context,
    get_context_messages,
    summarize_history,
)
from noah.core_chat_runtime import run_chat_turn
from noah.core_config_runtime import apply_runtime_config
from noah.core_status_runtime import stats_payload, supervisor_report_text
from noah.core_chat_routing import (
    BASE_TOOLS,
    detect_task_profile,
    run_agent_pool_in_chat,
    select_tools_for_query,
    should_use_agent_pool,
)
from noah.core_message_runtime import process_non_chat_message
from noah.core_home_runtime import dispatch_home_action
from noah.core_personal_runtime import (
    personal_chat_fast,
    personal_list,
    personal_mutate,
    run_skill_steps,
    save_wizard,
)
from noah.core_background_runtime import (
    collect_proactive_context,
    poll_companion_life,
    poll_workflows,
)
from noah.core_reminder_runtime import (
    mutate_reminder,
    parse_reminder_time,
    poll_due_reminders,
)
from noah.core_usage_runtime import (
    clear_usage_data,
    configure_usage_runtime,
    track_action_usage,
)
from noah.core_confirmation_runtime import (
    cancel_chat as _cancel_chat_runtime,
    handle_early_bus_message as _handle_early_bus_message_runtime,
    list_pending_confirms as _list_pending_confirms_runtime,
    request_confirm_via_bus as _request_confirm_via_bus_runtime,
    resolve_confirm_response as _resolve_confirm_response_runtime,
    save_action_override as _save_action_override_runtime,
)
from noah.core_file_runtime import (
    files_action as _files_action_runtime,
    get_fileindex as _get_fileindex_runtime,
    open_path as _open_path_runtime,
)
from noah.core_profile_runtime import (
    apply_profile_bindings,
    delete_profile,
    edit_profile,
    profile_bindings,
    profile_user_name,
    profiles_known,
    reopen_stores as _reopen_stores_runtime,
    save_active_profile_bindings,
    switch_profile,
)
from noah.core_bus import (
    _KNOWN_TYPES,
    _chat_model_label,
    _core_info_payload,
    _is_stop_command,
    dispatch_bus_message as _dispatch_bus_message_impl,
    process_bus_message as _process_bus_message_impl,
)
from noah.core_voice_runtime import VoiceService as _VoiceServiceRuntime
from noah.core_service_runtime import (
    run_core_service_loop as _run_core_service_loop,
    serve_forever as _serve_forever_runtime,
    start_core_service as _start_core_service,
)

# Модуль «Разум»: долговременная память, саморазвитие, модули по запросу.
# Импорт защищён: даже если Разум сломается, ядро продолжит работать.
try:
    from noah.mind import Mind
except Exception:                                       # pragma: no cover
    Mind = None                                         # type: ignore[assignment]

# Системные навыки SKILL.md.
try:
    from noah.skills import SkillRegistry
except Exception:                                       # pragma: no cover
    SkillRegistry = None                                # type: ignore[assignment]


def _migrate_mind_db(data_dir) -> None:
    """v0.30.0: Разум — в data/mind/memory.db, память диалогов — в
    data/memory.db. Раньше Разум делил файл с памятью (data/memory.db
    содержал и messages, и notes/note_versions/reflections). Если старый
    объединённый файл есть, а новый Разума ещё нет — переносим таблицы
    Разума один раз (старыя память диалогов остаётся на месте).
    """
    try:
        import sqlite3 as _sq
        from pathlib import Path as _P
        old_db = _P(data_dir) / "memory.db"
        new_db = _P(data_dir) / "mind" / "memory.db"
        if not old_db.is_file() or new_db.is_file():
            return
        old_conn = _sq.connect(str(old_db))
        tables = {r[0] for r in old_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        mind_tables = {"notes", "note_versions", "reflections"} & tables
        if not mind_tables:
            old_conn.close()
            return
        new_db.parent.mkdir(parents=True, exist_ok=True)
        new_conn = _sq.connect(str(new_db))
        # присоединяем старую базу к новой — чтобы INSERT..SELECT увидел
        # старые таблицы (два отдельных соединения не видят друг друга).
        new_conn.execute("ATTACH DATABASE ? AS olddb", (str(old_db),))
        for t in sorted(mind_tables):
            info = old_conn.execute(f"PRAGMA table_info({t})").fetchall()
            # (cid, name, type, notnull, dflt_value, pk)
            col_defs = []
            col_names = []
            for _cid, name, ctype, _nn, _dflt, pk in info:
                q = '"' + str(name).replace('"', '""') + '"'
                col_names.append(q)
                pk_part = " PRIMARY KEY" if pk else ""
                col_defs.append(f"{q} {ctype or 'TEXT'}{pk_part}")
            if not col_defs:
                continue
            new_conn.execute(f"CREATE TABLE {t} ({', '.join(col_defs)})")
            new_conn.execute(f"INSERT INTO {t} SELECT * FROM olddb.{t}")
        new_conn.commit()
        old_conn.close()
        new_conn.close()
        journal_log("ядро", "mind_db_migrated",
                    detail=f"Разум → {new_db} (таблицы: {sorted(mind_tables)})")
    except Exception:
        pass



def _save_action_override_to_config(name: str, approved: bool) -> dict:
    """Сохранить политику подтверждения действия ('safe' / 'deny') в config.json."""
    cfg = load_config()
    cfg.setdefault("actions", {}).setdefault("overrides", {})[str(name)] = "safe" if approved else "deny"
    save_config(cfg)
    return cfg


def _needs_russian_retry(reply: str, user_text: str, want_lang: str = "ru") -> bool:
    """Compatibility facade for the extracted Russian-language guard."""
    return _needs_russian_retry_impl(
        reply,
        user_text,
        want_lang,
        cjk_regex=_CJK_RE_CORE,
        user_asked_cjk_fn=_user_asked_cjk,
        regex_module=re,
    )


def _quick_reply(text: str, has_prev_assistant: bool = False) -> str | None:
    """Compatibility facade for the extracted lightweight chat replies."""
    return _quick_reply_impl(
        text, has_prev_assistant, regex_module=re,
    )


class NoahCore:
    """Основной класс ядра системы Noah."""
    
    def __init__(self, port=None):
        self._config = load_config()
        # v0.30.0: config paths.data_dir — переопределение папки данных.
        # Применяем ДО первого app_data_dir() и пересваиваем noah.DATA_DIR
        # (у потребителей from noah import DATA_DIR — увидят новую папку).
        _cfg_data = str(self._config.get("paths", {}).get("data_dir") or "").strip()
        if _cfg_data and not os.environ.get("NOAH_DATA_DIR"):
            from noah.paths import set_data_dir_override
            set_data_dir_override(_cfg_data)
            import noah as _noah_mod
            _noah_mod.DATA_DIR = app_data_dir()
        self._profile = self._get_active_profile()
        # v0.30.0: db_path из конфига — относительный путь. Раньше он
        # трактовался как data/memory.db относительно РАБОЧЕЙ ПАПКИ
        # (запуск из другой папки — база в другом месте). Теперь
        # относительная часть считается против ЕДИНОЙ папки данных
        # app_data_dir() — данных больше не расползается.
        _mem_db = str(self._config["memory"]["db_path"] or "memory.db")
        _mem_path = Path(_mem_db)
        if not _mem_path.is_absolute():
            # обратная совместимость: старый конфиг вёл "data/memory.db"
            # (относительно РАБОЧЕЙ ПАПКИ). Теперь папка данных — одна
            # (app_data_dir), "data/memory.db" уже живёт внутри неё —
            # убираем дублирующий "data/", чтобы не было data/data/memory.db.
            _parts = _mem_path.parts
            if len(_parts) > 1 and _parts[0] == "data":
                _mem_path = Path(*_parts[1:])
            _mem_path = app_data_dir() / _mem_path
        self._memory_db_path = _mem_path
        self._memory = Memory(
            str(_mem_path),
            profile=self._profile
        )
        # v0.30.0 «Пути данных — один источник правды» (аудит п.1.4):
        # папка данных ОДНА — из noah/paths.py::app_data_dir.
        _data_dir = app_data_dir()
        self._usage_data_dir = _data_dir
        self._selfdev_usage = None
        self._configure_usage_runtime(self._config)
        # v0.30.1 «Интерфейс работает»: PersonalStore (предпочтения/контакты/
        # навыки/проекты) и ReminderStore (напоминания) — как память диалогов,
        # принадлежат профилю. Раньше ядро их совсем не открывало — панель
        # просила personal.list / reminders.list, а ответа не было.
        # Пути к БД ОПРЕДЕЛЯЮТСЯ ДО открытия магазинов.
        self._personal_path = _data_dir / "personal.db"
        self._reminders_path = _data_dir / "reminders.db"
        try:
            self._personal = PersonalStore(str(self._personal_path),
                                           profile=self._profile)
        except Exception as exc:
            journal_log("ядро", "personal_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")
            self._personal = None
        try:
            self._reminders = ReminderStore(str(self._reminders_path),
                                            profile=self._profile)
        except Exception as exc:
            journal_log("ядро", "reminders_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")
            self._reminders = None
        self._handlers: dict[str, Callable] = {}
        # v0.30.0 «Пути данных — один источник правды» (аудит п.1.4):
        # папка данных ОДНА — из noah/paths.py::app_data_dir (data/ рядом
        # с программой, иначе общая C:/ProgramData/Noah).
        self._journal_path = _data_dir / "journal.log"
        self._cliplog_path = _data_dir / "cliplog.db"
        self._journal_file = self._journal_path
        self._router = Router(
            self._config.get("brains"),
            self._config.get("privacy"),
            helix_cfg=self._config.get("helix"),
        )
        self._port = port

        # Модуль «Разум»: долговременная память, саморазвитие,
        # модули по запросу. Данные Разума — в data/mind/.
        self._mind = None
        if Mind is not None \
                and bool(self._config.get("mind", {}).get("enabled", True)):
            try:
                _migrate_mind_db(app_data_dir())
                self._mind = Mind(
                    data_dir=app_data_dir() / "mind",
                    profile=self._profile,
                    cfg=self._config,
                    # Только активный профиль получает свой opt-in summary;
                    # scoped-гостевые Mind без этого провайдера остаются отделены.
                    usage_provider=(
                        getattr(self._selfdev_usage, "summary", None)
                        if self._selfdev_usage is not None else None
                    ),
                )
                self._mind.set_dialogue_memory(self._memory)
                try:
                    from noah.mind.evolution import UpdateRecovery
                    self._recovery_startup = UpdateRecovery(self._mind.evolution).startup_begin_boot()
                except Exception:
                    self._recovery_startup = None
            except Exception as exc:
                if self._journal_file:
                    journal_log("ядро", "mind_init_error",
                                detail=f"{type(exc).__name__}: {exc}", level="e")
                self._mind = None

        # Разум доступен и как tool-обработчик (имя "mind"): ядро вызывает
        # его через msg_type "tool" {name: "mind", arguments: {action: ...}}
        # и через msg_type "mind" {action: ...}.
        if self._mind is not None:
            self.register_handler("mind", self._handle_mind_tool)

        # Контекстный компрессор и попользовательская изоляция памяти
        # (ScopedMemoryManager поверх Memory + Mind + access_tiers).
        self._context_compressor = None
        self._scoped_mem = None
        try:
            from noah.context_manager import ContextCompressor
            self._context_compressor = ContextCompressor()
        except Exception:
            pass
        try:
            from noah.user_isolation import ScopedMemoryManager
            self._scoped_mem = ScopedMemoryManager(
                memory_db_path=self._memory_db_path,
                mind_dir=(app_data_dir() / "mind") if self._mind is not None else None,
                default_profile=self._profile,
                default_memory=self._memory,
                default_mind=self._mind,
                cfg=self._config,
            )
        except Exception:
            pass

        # Формальный MCP-мост + планировщик/пул под-агентов
        self._mcp_bridge = None
        self._agent_pool = None
        try:
            from noah.mcp_bridge import get_mcp_bridge
            self._mcp_bridge = get_mcp_bridge()
        except Exception:
            pass
        try:
            from noah.agents import get_agent_pool
            self._agent_pool = get_agent_pool()
            self._agent_pool.bind(
                router=self._router,
                mind=self._mind,
                mcp_bridge=self._mcp_bridge,
                scoped_mem=self._scoped_mem,
            )
        except Exception:
            pass

        # Системные навыки SKILL.md.
        self._skills = None
        if SkillRegistry is not None:
            try:
                self._skills = SkillRegistry()
            except Exception as exc:
                if self._journal_file:
                    journal_log("ядро", "skills_init_error",
                                detail=f"{type(exc).__name__}: {exc}", level="e")
                self._skills = None

        # v0.29.8 «Руки подключены»: реестр действий noah.actions
        # (напоминания, файлы, система, поиск, погода, буфер, зрение)
        # нигде не подключался к службе ядра: на ЛЮБОЙ tool-запрос панель
        # получала «Неизвестный инструмент», и Ной не выполнял команды —
        # только разговаривал. Теперь каждый tool-запрос идёт в реестр
        # действий, а мозг получает схемы действий (tools) — модель может
        # сама вызывать их (function calling). Импорт защищён: без реестра
        # ядро продолжает отвечать в чате, как раньше.
        self._action_execute = None
        self._tools_schema: list[dict] = []
        try:
            from noah.actions import execute as _action_execute
            from noah.actions import get_tools_schema as _tools_schema_fn
            self._action_execute = self._track_action_usage(_action_execute)
            self._tools_schema = _tools_schema_fn()
        except Exception as exc:
            journal_log("ядро", "actions_registry_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")

        # v0.30.4 «Задачи подключены»: TaskManager (4 параллельные задачи
        # по закону хозяина) определялся, но НИКОГДА не создавался —
        # SystemWatcher (мониторинг CPU/RAM/сети), Supervisor (белый
        # список сети + DLP) и пульс саморазвития (selfdev) жили как
        # мёртвый код. Теперь ядро создаёт все три и передаёт в
        # TaskManager, который запускает их и следит за живучестью.
        self._supervisor = None
        self._supervisor_proc = None
        self._supervisor_ipc = None
        self._syswatch = None
        self._tasks = None
        self._screenwatcher = None
        try:
            from noah.supervisor import Supervisor, adapt_whitelist_from_config
            self._supervisor = Supervisor(data_dir=_data_dir)
            self._supervisor_ipc = self._connect_isolated_supervisor(_data_dir)
            try:
                adapt_whitelist_from_config(self._config, who="core_startup")
            except Exception:
                pass
        except Exception as exc:
            journal_log("ядро", "supervisor_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")
        try:
            from noah.systemwatch import SystemWatcher
            self._syswatch = SystemWatcher(data_dir=_data_dir)
        except Exception as exc:
            journal_log("ядро", "systemwatch_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")
        try:
            from noah.tasks import TaskManager
            self._tasks = TaskManager(
                supervisor=self._supervisor,
                systemwatch=self._syswatch,
                data_dir=_data_dir,
                mind=self._mind,
            )
        except Exception as exc:
            journal_log("ядро", "taskmanager_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")
        # v0.30.5: запускаем Наблюдатель экрана (зрение) — раньше он никогда
        # не создавался в ядре, поэтому «что на экране?» и журнал изменений
        # всегда говорили «не активировано». Теперь при старте ядра
        # ScreenWatcher запускается и подхватывается действиями зрения.
        try:
            from noah.screensense import ScreenWatcher
            self._screenwatcher = ScreenWatcher(
                cfg=self._config,
                data_dir=_data_dir,
                on_change=lambda ts, diff: (
                    self._bus.send({
                        "type": "screen.changed",
                        "ts": ts, "diff": round(diff, 1),
                    }) if getattr(self, "_bus", None) is not None else None
                ),
            )
        except Exception as exc:
            journal_log("ядро", "screensense_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")

        self._fileindex = None
        try:
            self._fileindex = FileIndex(
                _data_dir / "fileindex.db",
                cfg=self._config.get("files"),
            )
            try:
                from noah.actions.files import set_file_index
                set_file_index(self._fileindex)
            except Exception:
                pass
        except Exception as exc:
            journal_log("ядро", "fileindex_init_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")

        self._chat_cancel_event = threading.Event()
        self._chat_lock = threading.Lock()
        self._chat_seq = 0
        self._stopped = False
        self._bus_workers_lock = threading.Lock()
        self._bus_workers: set[threading.Thread] = set()
        self._confirm_lock = threading.Lock()
        self._pending_confirms: dict[str, dict] = {}
        self._ui_bus_seen = False
        self._confirm_timeout_s = 45.0
        if self._mind is not None:
            try:
                from noah.mind.evolution import UpdateRecovery
                UpdateRecovery(self._mind.evolution).confirm_boot_ok()
            except Exception:
                pass

    def start(self, bind_address: str = "127.0.0.1", socket_path: str | None = None) -> None:
        """Запустить ядро системы Noah и подготовить к работе.

        Аргументы:
            bind_address: IP-адрес для вебсокета (по умолчанию 127.0.0.1)
            socket_path: путь к файловому сокету WebSocket (опционально)

        Ядро само подключается к шине и запускает фоновый цикл обработки
        сообщений; реализация находится в ``noah.core_service_runtime``.
        """
        return _start_core_service(
            self,
            bind_address,
            socket_path,
            journal_log_fn=journal_log,
            core_bus_hint=_CORE_BUS_HINT,
        )

    def _serve_loop(self) -> None:
        """Фоновый цикл ядра: сообщения из шины -> обработка -> ответ."""
        return _run_core_service_loop(
            self,
            journal_log_fn=journal_log,
            dispatch_bus_message=_dispatch_bus_message,
            core_info_payload=_core_info_payload,
        )

    def _track_action_usage(self, executor):
        """Считать только ID вызванной функции, не arguments/result/content."""
        return track_action_usage(self, executor)

    def _configure_usage_runtime(self, cfg: dict) -> None:
        """Apply consent, pause, exclusions and TTL to the active worker/Mind."""
        return configure_usage_runtime(
            self, cfg, app_data_dir=app_data_dir, journal_log=journal_log,
        )

    def _clear_usage_data(self) -> tuple[bool, int]:
        """Erase active-profile aggregates and reflections as one guarded operation."""
        return clear_usage_data(
            self, path_class=Path, app_data_dir=app_data_dir, journal_log=journal_log,
        )

    def _connect_isolated_supervisor(self, data_dir: Path, *, spawn_if_missing: bool | None = None):
        """Подключиться к изолированному supervisor_worker по IPC (и при необходимости запустить его)."""
        try:
            from noah.supervisor_worker import SupervisorIpcClient, spawn_isolated_supervisor
            client = SupervisorIpcClient.from_data_dir(data_dir)
            if client is not None:
                try:
                    if client.ping().get("ok"):
                        return client
                except Exception:
                    pass
            if spawn_if_missing is None:
                sup_cfg = (self._config.get("supervisor") or {}) if isinstance(self._config, dict) else {}
                allow_spawn = bool(sup_cfg.get("isolated_worker", True))
                in_test = bool(os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOAH_NO_ISOLATED_SUPERVISOR"))
                spawn_if_missing = allow_spawn and not in_test
            if spawn_if_missing:
                strict = bool(((self._config.get("security") or {}) if isinstance(self._config, dict) else {}).get("lock_whitelist", False))
                self._supervisor_proc = spawn_isolated_supervisor(
                    data_dir,
                    interval=float(((self._config.get("supervisor") or {}) if isinstance(self._config, dict) else {}).get("sample_interval", 20) or 20),
                    core_pid=os.getpid(),
                    strict=strict,
                )
                return SupervisorIpcClient.from_data_dir(data_dir)
        except Exception:
            pass
        return None

    def stop(self) -> None:
        """Остановить ядро Noah."""
        self._stopped = True
        try:
            self.cancel_chat()
        except Exception:
            pass
        # v0.33.3: сначала останавливаем шину и будим _serve_loop, ждём потоки,
        # и только потом закрываем SQLite-хранилища (иначе гонка write/execute vs close).
        inbox = getattr(self, "_inbox", None)
        if inbox is not None:
            try:
                inbox.put_nowait(None)
            except Exception:
                pass
        if getattr(self, "_bus", None) is not None:
            try:
                self._bus.stop()
            except Exception:
                pass
            self._bus = None
        serve_th = getattr(self, "_serve_thread", None)
        if serve_th is not None and serve_th is not threading.current_thread():
            try:
                serve_th.join(timeout=3.0)
            except Exception:
                pass
        self._inbox = None
        workers_lock = getattr(self, "_bus_workers_lock", None)
        workers_set = getattr(self, "_bus_workers", None)
        if workers_lock is not None and workers_set is not None:
            with workers_lock:
                pending = list(workers_set)
            deadline = time.time() + 2.0
            for th in pending:
                rem = max(0.0, deadline - time.time())
                if rem <= 0.0:
                    break
                try:
                    th.join(timeout=rem)
                except Exception:
                    pass
        if getattr(self, "_supervisor_proc", None) is not None:
            try:
                if self._supervisor_proc.poll() is None:
                    self._supervisor_proc.terminate()
            except Exception:
                pass
            self._supervisor_proc = None
        if getattr(self, "_selfdev_usage", None) is not None:
            try:
                self._selfdev_usage.close()
            except Exception:
                pass
            self._selfdev_usage = None
        for _store in (getattr(self, "_personal", None),
                       getattr(self, "_reminders", None)):
            if _store is not None:
                try:
                    _store.close()
                except Exception:
                    pass
        if getattr(self, "_scoped_mem", None) is not None:
            try:
                self._scoped_mem.close_all()
            except Exception:
                pass
            self._scoped_mem = None
        if self._mind is not None:
            try:
                self._mind.close()
            except Exception:
                pass
            self._mind = None
        try:
            from noah.helix.traces import close_all_trace_recorders
            close_all_trace_recorders()
        except Exception:
            pass
        if getattr(self, "_fileindex", None) is not None:
            try:
                self._fileindex.stop()
            except Exception:
                pass
        if getattr(self, "_screenwatcher", None) is not None:
            try:
                self._screenwatcher.stop()
            except Exception:
                pass
        if self._journal_file:
            journal_log("ядро", "core_stopped")
        print("[NoahCore] Ядро Noah остановлено.")

    def _on_bus_early(self, m: dict) -> None:
        """Ранний перехват отмены и ответа подтверждения до очереди serve_loop."""
        return _handle_early_bus_message_runtime(self, m)

    def _resolve_confirm_response(self, msg: dict) -> bool:
        """Compatibility facade for resolving a pending confirmation."""
        return _resolve_confirm_response_runtime(self, msg)

    def list_pending_confirms(self) -> list[dict]:
        """Текущие действия, ожидающие подтверждения (для телефона и Telegram)."""
        return _list_pending_confirms_runtime(self)

    def _save_action_override(self, name: str, policy: str) -> None:
        """Сохранить решение пользователя по действию («safe» / «deny») в config.json."""
        return _save_action_override_runtime(
            self,
            name,
            policy,
            load_config_fn=load_config,
            save_config_fn=save_config,
        )

    def _request_confirm_via_bus(self, name: str, args: dict) -> bool | None:
        """Запросить подтверждение опасного действия у подключённой панели/консоли."""
        return _request_confirm_via_bus_runtime(
            self,
            name,
            args,
            threading_module=threading,
            time_module=time,
        )

    def cancel_chat(self) -> None:
        """Немедленно прервать текущую генерацию ответа мозга."""
        return _cancel_chat_runtime(self)

    def reload_runtime_config(self) -> None:
        """Перечитать config.json и применить на лету (мозги, зрение, индекс, голос)."""
        return apply_runtime_config(
            self,
            load_config=load_config,
            router_factory=Router,
            journal_log=journal_log,
        )

    def _stats_payload(self) -> dict:
        """Собрать единую статистику состояния ядра для панели и чипов Главной."""
        return stats_payload(
            self, time_module=time, chat_model_label=_chat_model_label,
        )

    def _active_profile(self) -> str:
        """Безопасный алиас активного профиля пользователя."""
        try:
            return self._get_active_profile()
        except Exception:
            return str(getattr(self, "_profile", "default") or "default")

    def _collect_proactive_context(self) -> dict:
        """Собрать срез обстановки для проактивной заботы (ПК, задачи, экран, привычки, полноэкран)."""
        def _fullscreen_probe() -> bool:
            try:
                from noah.ui.window_perch import (
                    ScreenBounds,
                    enumerate_desktop_windows,
                    is_fullscreen_app_active,
                )
                wins = enumerate_desktop_windows()
                if not wins:
                    return False
                max_r = max(w.right for w in wins)
                max_b = max(w.bottom for w in wins)
                min_l = min(w.left for w in wins)
                min_t = min(w.top for w in wins)
                if max_r - min_l >= 800 and max_b - min_t >= 600:
                    return bool(is_fullscreen_app_active(
                        wins, ScreenBounds(min_l, min_t, max_r, max_b)
                    ))
            except Exception:
                pass
            return False

        return collect_proactive_context(self, fullscreen_probe=_fullscreen_probe)

    def _poll_due_reminders(self, bus) -> None:
        """Проверить наступившие напоминания, занести в архив и отправить уведомление."""
        return poll_due_reminders(self, bus, journal_log=journal_log)

    def _poll_companion_life(self, bus) -> None:
        """Фоновая бережная оценка обстановки (Companion Life) с учётом полноэкранных приложений."""
        return poll_companion_life(
            self,
            bus,
            journal_log=journal_log,
            os_module=os,
            threading_module=threading,
            time_module=time,
        )

    def _poll_workflows(self, bus) -> None:
        """Тихий неблокирующий опрос триггеров локальных сценариев (WorkflowEngine) раз в минуту."""
        return poll_workflows(
            self, bus, journal_log=journal_log, os_module=os,
            threading_module=threading,
        )

    def _supervisor_report_text(self) -> str:
        """Сформировать честный отчёт Надзирателя (безопасность, сеть, бэкапы)."""
        return supervisor_report_text(self, time_module=time)

    def _get_active_profile(self) -> str:
        """Получить активный профиль пользователя.

        v0.29.8: пустое имя больше не даёт профиль «_default» с лишним
        подчёркиванием (f-строка всегда непуста, поэтому старый запасной
        вариант «or active_name» никогда не срабатывал). История диалогов
        и напоминания снова попадают в профиль «default», а не в мусорный
        «_default», который не совпадает ни с одним профилем из config.json.
        """
        profiles = self._config.get("profiles", {})
        active_name = str(profiles.get("active", "default"))
        # v0.30.1: профиль — это ИМЯ профиля из config (active), а не
        # «имя_актив». Раньше возвращалось f"{name}_{active_name}" — и
        # память диалогов клалась под личным именем профиля, а панель смотрела в
        # profiles.data["default"] и в memory.sessions под своим ключом —
        # профили не сходились, знакомство не запоминалось. Теперь имя
        # хозяина живёт В config (user_name), а ключ памяти — active.
        return active_name
    
    def _get_context_messages(self, raw_msgs) -> list[dict]:
        """Преобразует сырые сообщения в формат контекста для модели."""
        return get_context_messages(raw_msgs)

    def _summarize_history(self, msgs: list[dict]) -> str:
        """Сжатие старой истории диалога в compact блок для контекста."""
        return summarize_history(msgs)

    # v0.32.0: кеш ответов для скорости (последние 100, TTL 5 мин)
    _ANSWER_CACHE_MAX = 100
    _ANSWER_CACHE_TTL = 300

    def _answer_cache_get(self, key: str) -> str | None:
        """Получить кешированный ответ (если не истек TTL)."""
        return answer_cache_get(
            self, key, ttl=self._ANSWER_CACHE_TTL, time_module=time,
        )

    def _answer_cache_put(self, key: str, text: str) -> None:
        """Записать ответ в кеш (простые ответы, ограничение размера)."""
        return answer_cache_put(
            self,
            key,
            text,
            cache_max=self._ANSWER_CACHE_MAX,
            time_module=time,
        )

    def _clear_answer_cache(self) -> None:
        return clear_answer_cache(self)

    _BASE_TOOLS = BASE_TOOLS

    @classmethod
    def _select_tools_for_query(cls, tools: list[dict] | None, query: str,
                                has_attachments: bool = False) -> list[dict] | None:
        """Оставить компактный релевантный набор инструментов вместо всех 109 сразу.

        4096-контекст локальной модели не переполняется, а модель не путает
        обычный диалог с вызовом office / shell / Minecraft.
        """
        return select_tools_for_query(
            tools, query, has_attachments, base_tools=cls._BASE_TOOLS,
        )

    def _extract_attachments_context(self, attachments: list | None, question: str = "") -> tuple[str, list[str]]:
        """Прочитать прикреплённые в чате файлы (текст/офис/код/изображения)."""
        return extract_attachments_context(
            self, attachments, question=question,
            path_class=Path, app_data_dir=app_data_dir,
        )

    @staticmethod
    def _detect_task_profile(text: str) -> str:
        """Определить профиль задачи для адаптивной маршрутизации Stage 3.1."""
        return detect_task_profile(text)

    @staticmethod
    def _should_use_agent_pool(text: str, message: dict | None = None) -> tuple[bool, str]:
        """Определить, требует ли запрос декомпозиции через Planner + AgentPool."""
        return should_use_agent_pool(text, message)

    def _run_agent_pool_in_chat(self, goal: str, *, profile: str = "default",
                                tier: str = "owner") -> str | None:
        """Выполнить многошаговую задачу через Planner + AgentPool прямо из чата."""
        return run_agent_pool_in_chat(self, goal, profile=profile, tier=tier)

    def _do_chat(self, messages: list[dict], scope_profile: str | None = None,
                 scope_tier: str | None = None, has_attachments: bool = False,
                 bypass_cache: bool = False, temperature: float | None = None,
                 bus_rid: str | None = None, bus_session: str | None = None) -> str | dict:
        """Вызов к мозгу через Router.chat().

        v0.29.8 «Руки подключены»: мозгу передаются СХЕМЫ ДЕЙСТВИЙ (tools)
        — раньше передавался tools=None, и модель физически не могла вызвать
        ни напоминание, ни поиск, ни открытие программы. Если модель вернула
        вызовы действий, они исполняются реестром noah.actions и результат
        уходит модели обратно (до 3 кругов). Действия с риском «confirm»
        из чата НЕ исполняются молча: модель получает просьбу подтвердить,
        пользователь решает сам (безопасность Фазы 2 сохранена).

        v0.30.2 «Меньше нагрузки, стабильный ответ»: потоковые дельты
        передаются в панель (chat.delta), чтобы ответ появлялся по частям —
        не казалось, что модель «прервалась» посередине.
        """
        return run_chat_turn(
            self,
            messages,
            scope_profile=scope_profile,
            scope_tier=scope_tier,
            has_attachments=has_attachments,
            bypass_cache=bypass_cache,
            temperature=temperature,
            bus_rid=bus_rid,
            bus_session=bus_session,
            quick_reply=_quick_reply,
            needs_russian_retry=_needs_russian_retry,
            user_asked_cjk=_user_asked_cjk,
            cjk_regex=_CJK_RE_CORE,
            app_data_dir=app_data_dir,
            journal_log=journal_log,
            hashlib_module=hashlib,
            time_module=time,
        )

    # ------------------------------------------------------ v0.29.0: Разум
    def _mind_preprocess(self, text: str) -> str | None:
        """Быстрые ответы Разума до мозга (память/саморазвитие/модули)."""
        if self._mind is None:
            return None
        try:
            return self._mind.preprocess(text)
        except Exception as exc:
            if self._journal_file:
                journal_log("ядро", "mind_preprocess_error",
                            detail=f"{type(exc).__name__}: {exc}", level="e")
            return None

    def _mind_context(self, text: str) -> str | None:
        """Блок «Память Ной» для контекста мозга (долговременные факты)."""
        if self._mind is None:
            return None
        try:
            return self._mind.context_block(text)
        except Exception:
            return None

    def _sync_pref_to_mind(self, category: str, value: str) -> None:
        """Синхронизировать предпочтение/привычку из PersonalStore в долговременную память Mind."""
        if getattr(self, "_mind", None) is None:
            return
        cat = str(category or "").strip()
        val = str(value or "").strip()
        if not val:
            return
        try:
            note_txt = f"{cat}: {val}" if cat else val
            nid = self._mind.knowledge.remember(
                note_txt,
                topic=cat or None,
                kind="привычка" if cat == "привычки" else "предпочтение",
                importance=2,
                source="личные_данные",
            )
            if nid:
                try:
                    self._mind.semantic.index_note(
                        nid, note_txt, source="личные_данные", topic=cat or None,
                    )
                    self._mind.semantic.cognify(
                        val, source="личные_данные", topic=cat or None,
                        store_note=False, note_id=nid,
                    )
                except Exception:
                    pass
        except Exception:
            pass

    def _skills_context(self, text: str) -> str | None:
        """Блок системных навыков SKILL.md для контекста мозга.

        v0.32.2: релевантные навыки подкладываются в диалог как
        system-сообщение, чтобы мозг знал, что есть, и мог вызвать
        list_skills для полных инструкций.
        """
        if SkillRegistry is None or self._skills is None:
            return None
        try:
            return self._skills.context_block(text)
        except Exception:
            return None

    def _personal_chat_fast(self, text: str) -> str | None:
        'Быстрые команды чата для обещанных разделов UI (Проекты, Навыки, Файлы).\n\nИсключает галлюцинации LLM на коротких прямых командах:\n«открой проект …», «мои проекты», «запусти навык …», «мои навыки»,\n«найди файл …», «открой файл …».'
        return personal_chat_fast(self, text, path_class=Path)

    def _handle_mind_tool(self, action: str = "status", **kwargs) -> dict:
        """Tool-обработчик "mind": единая точка команд Разума."""
        if self._mind is None:
            return {"status": "error", "message": "Разум недоступен"}
        return self._mind.mind_action(action, **kwargs)

    def handle_message(self, message: dict) -> dict:
        """Обработка входящих сообщений от шины.

        v0.29.6: возвращает результат обработки (раньше результат терялся —
        только писался в память, и служба ядра не могла отправить его
        обратно в шину). Прежние вызовы, игнорировавшие возвращаемое
        значение, продолжают работать как раньше.
        """
        if getattr(self, "_stopped", False):
            return {"ok": False, "stopped": True}
        msg_type = message.get("type", "")
        content = message.get("content", "")
        if msg_type == "chat":
            if content is None:
                content = ""
            elif isinstance(content, list):
                _parts = []
                for _blk in content:
                    if isinstance(_blk, dict):
                        _t = _blk.get("text") or _blk.get("content") or ""
                        if _t:
                            _parts.append(str(_t))
                    elif isinstance(_blk, str) and _blk:
                        _parts.append(_blk)
                content = "\n".join(_parts)
            elif not isinstance(content, str):
                content = str(content)
        # При обработке сообщения фоновые службы переходят в активный режим.
        self._set_bg_active(True)
        scope = None
        scoped_mgr = getattr(self, "_scoped_mem", None)
        is_default_owner = True

        try:
            # Дефолтное значение для обработки ответа
            result = ""
            try:
                from noah.user_isolation import resolve_memory_scope
                scope = resolve_memory_scope(
                    message,
                    default_profile=getattr(self, "_profile", "default"),
                    data_dir=app_data_dir(),
                )
            except Exception:
                scope = None

            is_default_owner = (
                scope is None
                or (scope.tier == "owner" and scope.profile == getattr(self, "_profile", "default"))
            )

            pinned_sid: str | None = None
            _mem_obj = getattr(self, "_memory", None)
            if msg_type == "chat":
                result, _chat_early_return = process_chat_turn(
                    self,
                    message,
                    content,
                    scope=scope,
                    scoped_mgr=scoped_mgr,
                    is_default_owner=is_default_owner,
                    pinned_sid=pinned_sid,
                    memory=_mem_obj,
                    journal_log=journal_log,
                )
                if _chat_early_return:
                    return result

            else:
                result = process_non_chat_message(
                    self,
                    message,
                    msg_type,
                    content,
                    scope,
                    scoped_mgr,
                    is_default_owner,
                    journal_log=journal_log,
                    path_class=Path,
                    datetime_module=datetime,
                    clip_store_class=ClipStore,
                    screen_reader=whats_on_screen,
                )
            response = result if isinstance(result, dict) else {"status": "unknown"}
            response_text = response.get("content", str(result)) if isinstance(response, dict) else str(result)
            if msg_type != "chat":
                if is_default_owner or scoped_mgr is None:
                    self._memory.add(
                        "response",
                        response_text,
                        brain="main"
                    )
                elif scope is not None and scope.can_write_long_term:
                    scoped_mgr.record_turn(scope, "response", response_text, brain="main")
            return result

        except Exception as exc:
            error_msg = f"Ошибка ядра при обработке: {type(exc).__name__}: {exc}"
            if self._journal_file:
                journal_log("ядро", "handle_message_error", detail=error_msg, level="e")
            return {"role": "assistant",
                    "ok": False,
                    "content": f"[ОШИБКА] Не удалось обработать сообщение: {str(exc)[:500]}"}
        finally:
            if _mem_obj is not None and hasattr(_mem_obj, "unpin"):
                try:
                    _mem_obj.unpin()
                except Exception:
                    pass
            self._set_bg_active(False)
    
    # ========================================== v0.30.1 «Интерфейс работает»
    # Вспомогательные методы для запросов панели (история, профиль, память,
    # напоминания, действия, файлы). Раньше эти запросы не обрабатывались
    # вовсе — интерфейс получал пустоту.

    def _set_bg_active(self, active: bool) -> None:
        """Переключить фоновые службы в активный/фоновый режим.

        Не бросает — если bgops не запущен, просто игнорируем (функция
        не критична для обработки сообщения).
        """
        try:
            from noah.bgops import get_bgops
            get_bgops(supervisor=getattr(self, "_supervisor", None),
                      syswatch=getattr(self, "_syswatch", None)).set_active(active)
        except Exception:
            pass

    def _profiles_known(self) -> list[str]:
        return profiles_known(self)

    def _profile_user_name(self) -> str:
        return profile_user_name(self)

    def _actions_registry(self) -> list:
        try:
            from noah.actions import REGISTRY
            return list(REGISTRY.values())
        except Exception:
            return []

    def _save_wizard(self, message: dict) -> bool:
        'Анкета-знакомство: имя/город → профиль, предпочтения → память.\n\nv0.30.1: раньше wizard.save не обрабатывался в ядре — знакомство\nне запоминалось, профиль не ставился. Теперь: имя/город записываются\nв config profiles.data[active], wizard_done ставится, предпочтения\nидут в PersonalStore (prefs), и возвращается ok.'
        return save_wizard(self, message, journal_log=journal_log)

    def _personal_list(self, kind: str) -> list[dict]:
        return personal_list(self, kind, journal_log=journal_log)

    def _personal_mutate(self, action: str, message: dict) -> dict:
        'Изменение личных данных (предпочтения/контакты/навыки/проекты).'
        return personal_mutate(self, action, message, app_data_dir=app_data_dir, journal_log=journal_log)

    def _run_skill_steps(self, sk: dict) -> list[str]:
        """Исполнить шаги пользовательского навыка (открыть/сказать/поиск/напомнить)."""
        return run_skill_steps(self, sk)


    @staticmethod
    def _parse_steps(raw) -> list[dict]:
        """Текст steps («шаг1\nшаг2») → [{text/target}, …]."""
        steps = []
        for line in str(raw or "").splitlines():
            line = line.strip()
            if line:
                steps.append({"text": line, "target": line})
        return steps

    def _reminder_mutate(self, action: str, message: dict) -> dict:
        """Compatibility facade for reminder add/remove operations."""
        return mutate_reminder(self, action, message, journal_log=journal_log)

    def _home_action(self, message: dict) -> dict:
        """Compatibility facade for the modular home-action router."""
        def _enumerate_desktop_windows(**kwargs):
            from noah.ui.window_perch import enumerate_desktop_windows
            return enumerate_desktop_windows(**kwargs)

        return dispatch_home_action(
            self,
            message,
            path_class=Path,
            clip_store_class=ClipStore,
            time_module=time,
            enumerate_desktop_windows=_enumerate_desktop_windows,
        )
    @staticmethod
    def _parse_when(when) -> float | None:
        """«18:30», «+30s», «+30m», «+2h», ISO → unix timestamp."""
        return parse_reminder_time(when, time_module=time)

    def _active_language(self) -> str:
        """Вернуть активный язык для текущего профиля (noah.i18n.get_language)."""
        try:
            from noah.i18n import get_language
            return get_language(self._config, profile=self._profile)
        except Exception:
            return str(((self._config.get("voice") or {}).get("language") or "ru")).strip() or "ru"

    def _profile_bindings(self, name: str | None = None) -> dict:
        'Прочитать/нормализовать привязки профиля: avatar_style, tts_voice, language.'
        return profile_bindings(self, name)

    def _save_active_profile_bindings(self) -> None:
        'Сохранить текущие ui.avatar_style / voice.tts_voice / language в активный профиль.'
        return save_active_profile_bindings(self)

    def _apply_profile_bindings(self, name: str) -> dict:
        'Применить avatar_style / tts_voice / language при переключении на профиль `name`.'
        return apply_profile_bindings(self, name)

    def _switch_profile(self, name: str) -> dict:
        'Сменить активный профиль — память/напоминания/голос/язык/аватар следуют за ним.'
        return switch_profile(self, name, journal_log=journal_log)

    def switch_profile(self, name: str) -> str:
        """Удобная текстовая обёртка переключения профиля (для мостов/ботов)."""
        r = self._switch_profile(name)
        return f"Активный профиль: {r.get('profile')} (язык {r.get('language', 'ru')})"

    def _reopen_stores(self, profile: str) -> None:
        """Переоткрыть memory/personal/reminders под новым профилем."""
        return _reopen_stores_runtime(
            self,
            profile,
            personal_store_factory=PersonalStore,
            reminder_store_factory=ReminderStore,
        )

    def _edit_profile(self, message: dict) -> dict:
        return edit_profile(self, message, journal_log=journal_log)

    def _delete_profile(self, name: str) -> dict:
        return delete_profile(self, name, journal_log=journal_log)

    def _quick_run(self, name: str, args: dict | None = None) -> dict:
        """Быстрое действие из панели (скриншот, блокировка, сон, браузер, n8n…)."""
        act_args = dict(args or {})
        try:
            from noah.actions import effective_risk, execute as _exec
            if effective_risk(str(name), act_args, self._config) == "deny":
                return {"ok": False, "action": str(name), "args": act_args,
                        "quick": True,
                        "result": f"Действие «{name}» запрещено настройками разрешений."}
            result = _exec(str(name), act_args)
            res_s = str(result)
            _low_res = res_s.lower()
            ok = not (
                res_s.startswith((
                    "Неизвестное действие", "Ошибка выполнения", "Неверные параметры",
                    "Не удалось ", "Ошибка:", "Пути «",
                ))
                or "не найдена:" in _low_res
                or "не установлен" in _low_res
            )
            return {"ok": ok, "action": str(name), "args": act_args,
                    "quick": True, "result": res_s[:300]}
        except Exception as exc:
            return {"ok": False, "action": str(name), "args": act_args,
                    "quick": True, "result": f"Ошибка: {exc}"}

    def _get_fileindex(self):
        """Compatibility facade for lazy FileIndex initialization."""
        return _get_fileindex_runtime(
            self,
            file_index_factory=FileIndex,
            app_data_dir=app_data_dir,
        )

    def _files_action(self, action: str, message: dict) -> dict:
        """Compatibility facade for FileIndex-backed bus actions."""
        return _files_action_runtime(
            self,
            action,
            message,
            journal_log=journal_log,
        )

    @staticmethod
    def _open_path(path: str) -> None:
        """Открыть файл/папку системным средством (без блокировки панели)."""
        return _open_path_runtime(path)

    def register_handler(self, name: str, handler: Callable) -> None:
        """Регистрация обработчиков действий."""
        self._handlers[name] = handler
    
    def weather(self, place: str, when: str | None = None, data: dict | None = None) -> str | None:
        """Погода (совместимость с другими модулями)."""
        return weather_response(place=place, when=when, data=data)


class BrainManager:
    """Управление мозгами (локальными/облачными)."""
    
    def __init__(self, config=None):
        self._config = load_config() if config is None else config
        self._router = Router(
            self._config.get("brains"),
            self._config.get("privacy"),
            helix_cfg=self._config.get("helix"),
        )
    
    def get_model_for_role(self, role: str) -> str:
        """Получить модель для конкретной роли."""
        roles_config = self._config["brains"].get("roles", {})
        
        if not roles_config.get(role):
            return self._config["brains"]["local"].get("model", "")
        
        return roles_config[role]
    
    def should_use_cloud(self) -> bool:
        """Проверить, следует ли использовать облачные модели."""
        return self._config["brains"]["cloud"].get("enabled", False)


class VoiceService(_VoiceServiceRuntime):
    """Compatibility facade preserving ``noah.core`` patch points."""

    def __init__(self, cfg: dict, send, local_dispatch=None) -> None:
        super().__init__(
            cfg,
            send,
            local_dispatch=local_dispatch,
            threading_provider=lambda: threading,
            journal_log_fn=lambda *args, **kwargs: journal_log(*args, **kwargs),
            stop_command_matcher=lambda *args, **kwargs: _is_stop_command(*args, **kwargs),
        )



# ============================================ v0.29.6: служба ядра на шине
_CORE_BUS_HINT = (
    "Библиотека websockets недоступна — служба ядра не может подключиться к "
    "шине сообщений. Из исходников поставьте библиотеки из requirements.txt "
    "вашим менеджером пакетов (например: pip install websockets requests)."
)

def _process_bus_message(core: "NoahCore", bus, message: dict) -> None:
    """Compatibility facade for the bus adapter's existing core entry point."""
    _process_bus_message_impl(
        core,
        bus,
        message,
        known_types=_KNOWN_TYPES,
        is_stop_command=_is_stop_command,
        core_info_payload=_core_info_payload,
        app_data_dir=app_data_dir,
        journal_log=journal_log,
        load_config=load_config,
    )


def _dispatch_bus_message(core: "NoahCore", bus, message: dict) -> None:
    """Keep bus-loop dispatch injectable through the historical core module."""
    _dispatch_bus_message_impl(
        core,
        bus,
        message,
        process_message=_process_bus_message,
        journal_log=journal_log,
    )


def serve_forever(port: int) -> int:
    """Run the core bus service until shutdown.

    Return 0 after normal shutdown or 2 when the message bus is unavailable.
    The runtime lives in ``noah.core_service_runtime``; this facade keeps the
    historical ``noah.core`` dependency patch points intact.
    """
    return _serve_forever_runtime(
        port,
        core_factory=NoahCore,
        voice_service_factory=VoiceService,
        load_config_fn=load_config,
        journal_log_fn=journal_log,
        app_data_dir=app_data_dir,
        chat_model_label=_chat_model_label,
        core_info_payload=_core_info_payload,
        dispatch_bus_message=_dispatch_bus_message,
        core_bus_hint=_CORE_BUS_HINT,
        os_module=os,
        queue_module=queue,
        time_module=time,
        threading_module=threading,
    )


def _selftest() -> None:
    """Прежний одноразовый тест ядра: python -m noah.core --selftest."""
    core = NoahCore()

    print(f"Активный профиль: {core._profile}")
    print(f"Путь к памяти: {core._memory.db_path}")
    if core._mind is not None:
        print(f"Разум Ной: {core._mind.status_summary()}")

    # Тест обработки сообщения
    test_msg = {
        "type": "chat",
        "content": "Привет, я тестовое сообщение от Ной."
    }
    core.handle_message(test_msg)
    print(f"Контекст памяти: {len(core._memory.context())} сообщений")


def main() -> None:
    """v0.29.6: `python -m noah.core` — СЛУЖБА ЯДРА на шине, а не тест.

    Прежнее одноразовое поведение (тест обработки одного сообщения)
    доступно флагом --selftest — им пользуются проверки и диагностика.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Служба ядра Ной")
    parser.add_argument("--port", type=int, default=None,
                        help="порт шины (по умолчанию — из config.json)")
    parser.add_argument("--selftest", action="store_true",
                        help="одноразовый тест обработки, без шины")
    args = parser.parse_args()

    if args.selftest:
        _selftest()
        return

    port = args.port
    if port is None:
        port = int(load_config().get("hub_port", 8765))
    raise SystemExit(serve_forever(port))


if __name__ == "__main__":
    main()
