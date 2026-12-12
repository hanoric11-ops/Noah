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
from noah.core_bus import (
    _KNOWN_TYPES,
    _chat_model_label,
    _core_info_payload,
    _is_stop_command,
    dispatch_bus_message as _dispatch_bus_message_impl,
    process_bus_message as _process_bus_message_impl,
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




_CJK_RE_CORE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]+")


def _save_action_override_to_config(name: str, approved: bool) -> dict:
    """Сохранить политику подтверждения действия ('safe' / 'deny') в config.json."""
    cfg = load_config()
    cfg.setdefault("actions", {}).setdefault("overrides", {})[str(name)] = "safe" if approved else "deny"
    save_config(cfg)
    return cfg





def _user_asked_cjk(user_text: str) -> bool:
    """True, если пользователь явно просил китайский/японский/корейский ответ."""
    q_low = str(user_text or "").lower().replace("ё", "е")
    return any(k in q_low for k in (
        "китайск", "японск", "корейск", "иероглиф",
        "chinese", "japanese", "korean", "kanji", "hanzi",
    ))


def _needs_russian_retry(reply: str, user_text: str, want_lang: str = "ru") -> bool:
    """True, если ответ при ru-режиме уехал в китайский или чистый английский."""
    if str(want_lang or "ru").lower() != "ru":
        return False
    s = str(reply or "").strip()
    if not s:
        return False
    q = str(user_text or "")
    q_low = q.lower().replace("ё", "е")
    if _CJK_RE_CORE.search(s):
        return not _user_asked_cjk(q)
    # Не трогаем, если пользователь сам попросил перевод или ответ на другом языке
    if any(k in q_low for k in (
        "на английск", "по-английски", "in english",
        "на немецк", "по-немецки", "in german",
        "на французск", "по-французски", "in french",
        "на испанск", "по-испански", "in spanish",
        "на итальянск", "по-итальянски", "in italian",
        "на китайск", "по-китайски", "in chinese",
        "на японск", "по-японски", "in japanese",
        "на корейск", "по-корейски", "in korean",
        "на латын", "translate", "переведи", "перевод",
    )):
        return False
    # Не трогаем, если пользователь сам написал вопрос полностью на латинице
    q_cyr = len(re.findall(r"[а-яА-ЯёЁ]", q))
    q_lat = len(re.findall(r"[A-Za-z]", q))
    if q_cyr == 0 and q_lat >= 4:
        return False
    # Игнорируем fenced code blocks и инлайн-код (код обязан оставаться на языке программирования)
    s_plain = re.sub(r"```[\s\S]*?```|`[^`\n]+`", " ", s)
    cyr = len(re.findall(r"[а-яА-ЯёЁ]", s_plain))
    lat = len(re.findall(r"[A-Za-z]", s_plain))
    if cyr < 8 and lat >= 20:
        return True
    return False


def _quick_reply(text: str, has_prev_assistant: bool = False) -> str | None:
    """v0.32.0 «Скорость как у Алисы»: быстрый ответ без вызова мозга.

    Простые фразы (приветствие, благодарность, подтверждение, короткие
    вопросы о состояниях) обрабатываются напрямую — мгновенный ответ,
    как у голосовых помощников. Возвращает None, если фраза требует мозга.
    """
    raw = (text or "").strip().lower().replace("ё", "е")
    if not raw:
        return None
    t = re.sub(r"[,!?;:—–\-.\"'«»]+", " ", raw)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return None
    # Приветствие + «как дела»
    if t in ("привет как дела", "привет нои как дела", "привет ной как дела", "привет как ты",
             "здравствуй как дела", "здравствуйте как дела",
             "хай как дела", "приветствую как дела"):
        return "Привет! Всё отлично, готов помочь. Что сделаем?"
    # Приветствие
    if t in ("привет", "привет нои", "привет ной", "здравствуй", "здравствуй нои", "здравствуй ной",
             "здравствуйте", "хай", "хей", "приветствую",
             "добрый день", "добрый вечер", "доброе утро",
             "доброго утра", "доброго дня", "доброго вечера"):
        return "Привет! Я Ной — готов помочь: задайте вопрос, попросите вспомнить что-либо или выполнить действие."
    # Благодарность
    if t in ("спасибо", "спасибо большое", "благодарствую"):
        return "Всегда пожалуйста! Если что-то ещё понадобится — обращайтесь."
    # Оценочные/поддерживающие реплики — в середине живого диалога передаём в мозг
    if t in ("хорошо", "хорош", "отлично", "great", "супер", "класс"):
        if has_prev_assistant:
            return None
        return "Всегда пожалуйста! Если что-то ещё понадобится — обращайтесь."
    # Прощание
    if t in ("пока", "до свидания", "до встречи", "бай", "увидимся"):
        return "До встречи! Я здесь, когда понадоблюсь."
    # Краткие вопросы о состоянии
    if t in ("как дела", "как ты", "как сам", "что нового", "что происходит"):
        return "Всё в порядке — готов к работе. Задайте вопрос или попросите что-то сделать."
    if t in ("что умеешь", "какие функции", "что ты умеешь"):
        return "Я могу разговаривать, запоминать, напоминать, искать информацию, управлять программами и файлами — спросите, что вам нужно."
    if t in ("как тебя зовут", "кто ты"):
        return "Я Ной — личный ИИ-помощник, работающий локально на вашем компьютере."
    # Короткие подтверждения и отказы: в активном диалоге (после реплики ассистента)
    # это ответ на предыдущий вопрос Ноя — его нельзя перехватывать заглушкой «Понял.»
    if has_prev_assistant:
        return None
    if t in ("да", "ок", "окей", "верно", "так", "ага", "угу"):
        return "Понял."
    if t in ("нет", "нет не нужно", "не надо"):
        return "Хорошо, как вы пожелаете."
    return None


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

        v0.33.3: ядро САМО подключается к шине (аудит п.1.3). Раньше
        NoahCore.start() только сообщал порт, а обрабатывал сообщения только
        serve_forever — если ядро запускалось через start(), handle_message()
        никто не вызывал. Теперь start() создаёт BusClient, стартует его и
        пускает фоновый цикл обработки сообщений (_process_bus_message),
        так что ядро отвечает на шину независимо от способа запуска.
        """
        import os
        import threading as _threading

        if self._port is None:
            from noah.config import load as load_config
            cfg = load_config()
            self._port = cfg.get("websocket", {}).get("port", 8765)

        # Подготовка пути к сокету, если указан
        if socket_path:
            os.makedirs(os.path.dirname(socket_path), exist_ok=True)

        print(f"[NoahCore] Ядро Noah запущено. Порт: {self._port}")
        print(f"[NoahCore] Путь к WebSocket: ws://{bind_address}:{self._port}")

        # v0.33.3: самоподключение к шине (аудит п.1.3).
        if getattr(self, "_bus", None) is None:
            try:
                from noah.bus import BusClient
                import queue as _queue

                inbox: "_queue.Queue[dict]" = _queue.Queue()

                def _on_msg(m: dict) -> None:
                    self._on_bus_early(m)
                    inbox.put(m)

                bus = BusClient(f"ws://{bind_address}:{self._port}",
                                origin="core", on_message=_on_msg)
                bus.start()
                self._bus = bus
                self._inbox = inbox
                self._serve_thread = _threading.Thread(
                    target=self._serve_loop, daemon=True, name="noah-core-serve")
                self._serve_thread.start()
                journal_log("ядро", "start_bus_connected",
                            detail=f"ядро подключилось к шине ws://{bind_address}:{self._port}")
                print(f"[NoahCore] Подключено к шине ws://{bind_address}:{self._port}")
            except RuntimeError as _no_ws:
                journal_log("ядро", "start_no_websockets",
                            detail=str(_no_ws), level="e")
                print(f"[NoahCore] {_CORE_BUS_HINT}")
            except Exception as exc:
                journal_log("ядро", "start_bus_error",
                            detail=f"{type(exc).__name__}: {exc}", level="e")
                print(f"[NoahCore] Ошибка подключения к шине: {exc}")

    def _serve_loop(self) -> None:
        """Фоновый цикл ядра: сообщения из шины -> обработка -> ответ."""
        import queue as _queue
        import time as _time

        bus = getattr(self, "_bus", None)
        if bus is None:
            return
        last_announce = _time.time()
        last_rem_poll = 0.0
        last_life_poll = _time.time()
        try:
            while not getattr(self, "_stopped", False):
                inbox = getattr(self, "_inbox", None)
                if inbox is None:
                    break
                message = None
                try:
                    message = inbox.get(timeout=0.4)
                except _queue.Empty:
                    pass
                if getattr(self, "_stopped", False):
                    break
                if message is not None:
                    try:
                        _dispatch_bus_message(self, bus, message)
                    except Exception:
                        journal_log("ядро", "serve_message_error",
                                    detail="ошибка обработки сообщения ядра",
                                    level="e")
                if getattr(self, "_stopped", False):
                    break
                now = _time.time()
                if now - last_rem_poll >= 1.0:
                    last_rem_poll = now
                    self._poll_due_reminders(bus)
                if now - last_life_poll >= 60.0:
                    last_life_poll = now
                    self._poll_companion_life(bus)
                    self._poll_workflows(bus)
                if now - last_announce >= 30.0:
                    last_announce = now
                    try:
                        bus.send(_core_info_payload(self))
                    except Exception:
                        pass
        except Exception:
            pass

    def _track_action_usage(self, executor):
        """Считать только ID вызванной функции, не arguments/result/content."""
        if not callable(executor) or getattr(self, "_selfdev_usage", None) is None:
            return executor

        def _tracked(name, args):
            try:
                return executor(name, args)
            finally:
                usage_core = getattr(self, "_selfdev_usage", None)
                if usage_core is not None:
                    try:
                        usage_core.record_usage("noah_function", str(name or ""))
                    except Exception:
                        pass

        return _tracked

    def _configure_usage_runtime(self, cfg: dict) -> None:
        """Apply consent, pause, exclusions and TTL to the active worker/Mind."""
        mind_cfg = cfg.get("mind") or {}
        if not isinstance(mind_cfg, dict):
            mind_cfg = {}
        usage_cfg = mind_cfg.get("usage_patterns") or {}
        if not isinstance(usage_cfg, dict):
            usage_cfg = {}
        enabled = bool(mind_cfg.get("enabled", True)
                       and usage_cfg.get("enabled", False))
        paused = bool(usage_cfg.get("paused", False))
        monitor_os = bool(usage_cfg.get("monitor_os_apps", True))

        def _setting_int(key: str, default: int, low: int, high: int) -> int:
            try:
                value = int(usage_cfg.get(key, default) or default)
            except (TypeError, ValueError, OverflowError):
                value = default
            return max(low, min(high, value))

        idle_after = _setting_int("idle_after_seconds", 120, 30, 3600)
        retention_days = _setting_int("retention_days", 90, 7, 365)
        excluded_apps = usage_cfg.get("excluded_apps", [])
        mind = getattr(self, "_mind", None)
        evolution = getattr(mind, "evolution", None) if mind is not None else None
        update_usage = getattr(evolution, "configure_usage_patterns", None)

        def _configure_mind_usage(provider) -> None:
            if not callable(update_usage):
                return
            try:
                update_usage(
                    enabled=enabled,
                    retention_days=retention_days,
                    usage_provider=provider,
                )
            except Exception as exc:
                journal_log("ядро", "selfdev_mind_config_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")

        # Revoke analysis consent before waiting on the worker IPC. That stops
        # an in-flight self-analysis from starting a new usage-derived request.
        if not enabled:
            _configure_mind_usage(None)

        client = getattr(self, "_selfdev_usage", None)
        try:
            if client is None:
                from noah.selfdev_core import SelfDevCoreClient
                data_dir = getattr(self, "_usage_data_dir", None) or app_data_dir()
                client = SelfDevCoreClient(
                    data_dir,
                    getattr(self, "_profile", "default"),
                    enabled=enabled,
                    paused=paused,
                    monitor_os=monitor_os,
                    idle_after_seconds=idle_after,
                    retention_days=retention_days,
                    excluded_apps=excluded_apps,
                )
                self._selfdev_usage = client
                if enabled and monitor_os and not paused and not client.start():
                    journal_log("ядро", "selfdev_worker_start_error",
                                detail="worker не запустился; учёт активности пока остановлен",
                                level="w")
            else:
                configure = getattr(client, "configure", None)
                if callable(configure) and not configure(
                    enabled=enabled,
                    paused=paused,
                    monitor_os=monitor_os,
                    idle_after_seconds=idle_after,
                    retention_days=retention_days,
                    excluded_apps=excluded_apps,
                ):
                    journal_log("ядро", "selfdev_worker_config_error",
                                detail="не удалось применить параметры учёта активности",
                                level="w")
        except Exception as exc:
            journal_log("ядро", "selfdev_worker_config_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
            client = getattr(self, "_selfdev_usage", None)

        if enabled:
            _configure_mind_usage(
                getattr(client, "summary", None) if client is not None else None
            )

    def _clear_usage_data(self) -> tuple[bool, int]:
        """Erase active-profile aggregates and reflections as one guarded operation."""
        mind = getattr(self, "_mind", None)
        evolution = getattr(mind, "evolution", None) if mind is not None else None
        busy_lock = getattr(evolution, "_busy", None)
        acquired = False
        if busy_lock is not None:
            try:
                acquired = busy_lock.acquire(timeout=30.0)
            except TypeError:
                acquired = busy_lock.acquire(False)
            if not acquired:
                return False, 0
        try:
            client = getattr(self, "_selfdev_usage", None)
            try:
                aggregates_cleared = bool(client is not None and client.clear())
            except Exception as exc:
                journal_log("ядро", "selfdev_aggregates_clear_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
                aggregates_cleared = False
            reflections_cleared = 0
            knowledge = getattr(mind, "knowledge", None) if mind is not None else None
            temporary_knowledge = None
            if knowledge is None:
                try:
                    memory_db = (
                        Path(getattr(self, "_usage_data_dir", None) or app_data_dir())
                        / "mind" / "memory.db"
                    )
                    memory_profile = str(getattr(self, "_profile", "default") or "default")
                    if memory_db.is_file():
                        from noah.mind.memory import KnowledgeStore
                        temporary_knowledge = KnowledgeStore(
                            memory_db, profile=memory_profile,
                        )
                        knowledge = temporary_knowledge
                except Exception as exc:
                    journal_log("ядро", "selfdev_reflections_open_error",
                                detail=f"{type(exc).__name__}: {exc}", level="w")
                    aggregates_cleared = False
            clear_reflections = getattr(knowledge, "clear_usage_reflections", None)
            if callable(clear_reflections):
                try:
                    reflections_cleared = int(
                        clear_reflections(profile=getattr(self, "_profile", None)) or 0
                    )
                except Exception as exc:
                    journal_log("ядро", "selfdev_reflections_clear_error",
                                detail=f"{type(exc).__name__}: {exc}", level="w")
                    aggregates_cleared = False
            if temporary_knowledge is not None:
                try:
                    temporary_knowledge.close()
                except Exception as exc:
                    journal_log("ядро", "selfdev_reflections_close_error",
                                detail=f"{type(exc).__name__}: {exc}", level="w")
                    aggregates_cleared = False
            return aggregates_cleared, reflections_cleared
        finally:
            if acquired:
                try:
                    busy_lock.release()
                except RuntimeError:
                    pass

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
        if not isinstance(m, dict):
            return
        mtype = str(m.get("type", "") or "")
        if mtype == "chat.cancel":
            self.cancel_chat()
        elif mtype == "action.confirm_response":
            self._resolve_confirm_response(m)

    def _resolve_confirm_response(self, msg: dict) -> bool:
        req_id = str(msg.get("id") or "")
        if not req_id:
            return False
        with self._confirm_lock:
            entry = self._pending_confirms.get(req_id)
        if entry is None:
            return False
        entry["approved"] = bool(msg.get("approved"))
        entry["remember"] = bool(msg.get("remember"))
        entry["event"].set()
        return True

    def list_pending_confirms(self) -> list[dict]:
        """Текущие действия, ожидающие подтверждения (для телефона и Telegram)."""
        with self._confirm_lock:
            out = []
            for rid, entry in self._pending_confirms.items():
                if entry.get("approved") is not None:
                    continue
                out.append({
                    "id": rid,
                    "action": str(entry.get("action") or ""),
                    "args": str(entry.get("args") or ""),
                    "ts": float(entry.get("ts") or 0.0),
                })
            return out

    def _save_action_override(self, name: str, policy: str) -> None:
        """Сохранить решение пользователя по действию («safe» / «deny») в config.json."""
        if not name or policy not in ("safe", "deny"):
            return
        try:
            cfg = load_config()
            cfg.setdefault("actions", {}).setdefault("overrides", {})[str(name)] = policy
            save_config(cfg)
            self._config = cfg
            bus = getattr(self, "_bus", None)
            if bus is not None:
                items = []
                overrides = (cfg.get("actions") or {}).get("overrides") or {}
                for a in (self._actions_registry() or []):
                    risk = a.risk_for({}) if hasattr(a, "risk_for") else a.risk
                    items.append({
                        "name": a.name,
                        "description": a.description,
                        "risk": risk if isinstance(risk, str) else "динамический",
                        "policy": str(overrides.get(a.name, "auto") or "auto"),
                    })
                bus.send({"type": "actions.list", "items": items})
                bus.send({"type": "config.updated", "from": "core"})
        except Exception:
            pass

    def _request_confirm_via_bus(self, name: str, args: dict) -> bool | None:
        """Запросить подтверждение опасного действия у подключённой панели/консоли."""
        bus = getattr(self, "_bus", None)
        if bus is None or not getattr(self, "_ui_bus_seen", False):
            return None
        import json as _json
        import uuid as _uuid
        req_id = f"conf_{_uuid.uuid4().hex[:8]}"
        ev = threading.Event()
        args_preview = _json.dumps(args or {}, ensure_ascii=False)[:280]
        entry = {
            "event": ev,
            "approved": None,
            "remember": False,
            "action": str(name),
            "args": args_preview,
            "ts": time.time(),
        }
        with self._confirm_lock:
            self._pending_confirms[req_id] = entry
        try:
            bus.send({"type": "chat.status", "state": "waiting_confirm",
                      "detail": f"жду подтверждения: {name}"})
            bus.send({
                "type": "action.confirm_request",
                "id": req_id,
                "action": str(name),
                "title": f"Разрешить действие «{name}»?",
                "details": [f"Действие: {name}", f"Параметры: {args_preview}"],
            })
            timeout_s = float(getattr(self, "_confirm_timeout_s", 45.0) or 45.0)
            deadline = time.time() + timeout_s
            while not ev.is_set():
                if self._chat_cancel_event.is_set() or time.time() >= deadline:
                    break
                ev.wait(timeout=0.15)
            approved = entry.get("approved")
            if entry.get("remember") and approved is not None:
                self._save_action_override(str(name), "safe" if approved else "deny")
            return approved
        except Exception:
            return None
        finally:
            with self._confirm_lock:
                self._pending_confirms.pop(req_id, None)

    def cancel_chat(self) -> None:
        """Немедленно прервать текущую генерацию ответа мозга."""
        self._chat_seq += 1
        self._chat_cancel_event.set()
        with self._confirm_lock:
            pending = list(self._pending_confirms.values())
        for entry in pending:
            if entry.get("approved") is None:
                entry["approved"] = False
            entry["event"].set()

    def reload_runtime_config(self) -> None:
        """Перечитать config.json и применить на лету (мозги, зрение, индекс, голос)."""
        cfg = load_config()
        self._config = cfg
        try:
            self._configure_usage_runtime(cfg)
        except Exception as exc:
            journal_log("ядро", "selfdev_worker_config_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
        try:
            self._router = Router(
                cfg.get("brains"),
                cfg.get("privacy"),
                helix_cfg=cfg.get("helix"),
            )
        except Exception as exc:
            journal_log("ядро", "router_reload_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
        try:
            _br_rc = (cfg.get("brains") or {})
            _loc_rc = (_br_rc.get("local") or {}) if isinstance(_br_rc, dict) else {}
            _rm_rc = str((_br_rc.get("route_mode") if isinstance(_br_rc, dict) else None) or "local_first").strip().lower()
            if _rm_rc != "cloud_first" or _loc_rc.get("preload_on_start") is True:
                from noah import llama_server as _ls
                reconf = _ls.reconfigure_for_config()
                if not reconf.get("restarted"):
                    _ls.ensure_for_config()
        except Exception:
            pass
        # Зрение / ScreenWatcher
        ss = cfg.get("screensense", {}) or {}
        if getattr(self, "_screenwatcher", None) is not None:
            try:
                self._screenwatcher.interval = max(5, int(ss.get("watch_interval_sec", 20)))
                self._screenwatcher.cfg = ss
                want_ss = bool(ss.get("enabled", True))
                self._screenwatcher.enabled = want_ss
                alive = bool(self._screenwatcher._thread and self._screenwatcher._thread.is_alive())
                if want_ss and not alive:
                    try:
                        from noah.actions.vision import set_watcher
                        set_watcher(self._screenwatcher)
                    except Exception:
                        pass
                    self._screenwatcher.start()
                elif not want_ss and alive:
                    self._screenwatcher.stop()
                    try:
                        from noah.actions.vision import set_watcher
                        set_watcher(None)
                    except Exception:
                        pass
            except Exception as exc:
                journal_log("ядро", "screensense_reload_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
        # Проводник / FileIndex
        if getattr(self, "_fileindex", None) is not None:
            try:
                fcfg = cfg.get("files", {}) or {}
                if bool(fcfg.get("index_enabled", True)):
                    self._fileindex.reconfigure(fcfg)
                else:
                    self._fileindex.cfg = fcfg
                    self._fileindex.stop()
            except Exception as exc:
                journal_log("ядро", "fileindex_reload_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
        # Привязка языка / голоса / аватара к активному профилю
        try:
            self._save_active_profile_bindings()
        except Exception:
            pass
        if getattr(self, "voice", None) is not None:
            try:
                self.voice.on_config_updated(cfg)
            except Exception:
                pass
        try:
            from noah import voice_engine as _ve
            _ve.ENGINE.reconfigure(cfg)
        except Exception:
            pass

    def _stats_payload(self) -> dict:
        """Собрать единую статистику состояния ядра для панели и чипов Главной."""
        _st = self._memory.stats() if self._memory is not None else {}
        _rm = self._reminders.pending(limit=1000) if self._reminders else []
        _acts = len(self._tools_schema) if self._tools_schema else 0
        _contacts_n = _skills_n = _projects_n = _files_n = 0
        if self._personal is not None:
            try:
                _contacts_n = len(self._personal.contacts_list(profile=self._profile))
                _skills_n = len(self._personal.skills_list(profile=self._profile))
                _projects_n = len(self._personal.projects_list(profile=self._profile))
            except Exception:
                pass
        if getattr(self, "_fileindex", None) is not None:
            try:
                _files_n = int((self._fileindex.status() or {}).get("files", 0))
            except Exception:
                pass
        _ssw = self._screenwatcher
        if _ssw is not None and _ssw._thread is not None and _ssw._thread.is_alive():
            _ch = [t for t in _ssw._events if (time.time() - t) < 3600]
            _sc = {"watching": True,
                   "interval_sec": _ssw.interval,
                   "changes_per_hour": len(_ch),
                   "total_changes": _ssw._total_changes}
        else:
            _sc = {"watching": False,
                   "interval_sec": int((self._config.get("screensense", {}) or {})
                                       .get("watch_interval_sec", 20)),
                   "changes_per_hour": 0,
                   "total_changes": int(getattr(_ssw, "_total_changes", 0) or 0)}
        _mood_snap: dict = {}
        try:
            from noah import DATA_DIR as _data_dir
            from noah.companion_life import CompanionLifeEngine
            _cl_cfg = self._config.get("companion_life") if isinstance(self._config, dict) else None
            _mood_snap = CompanionLifeEngine(_data_dir, profile=self._profile, config=_cl_cfg).mood_snapshot()
        except Exception:
            _mood_snap = {}
        return {
            "type": "stats",
            "sessions": _st.get("sessions", 0),
            "messages": _st.get("messages", 0),
            "reminders_active": len(_rm),
            "actions_count": _acts,
            "contacts_count": _contacts_n,
            "skills_count": _skills_n,
            "projects_count": _projects_n,
            "files_indexed": _files_n,
            "profile": self._profile,
            "profiles_known": self._profiles_known(),
            "user_name": self._profile_user_name(),
            "screen": _sc,
            "brain": _chat_model_label(self),
            "mood_state": _mood_snap,
        }

    def _active_profile(self) -> str:
        """Безопасный алиас активного профиля пользователя."""
        try:
            return self._get_active_profile()
        except Exception:
            return str(getattr(self, "_profile", "default") or "default")

    def _collect_proactive_context(self) -> dict:
        """Собрать срез обстановки для проактивной заботы (ПК, задачи, экран, привычки, полноэкран)."""
        from noah import DATA_DIR as _data_dir

        prof = self._active_profile()
        fullscreen_active = False
        try:
            from noah.ui.window_perch import (
                ScreenBounds,
                enumerate_desktop_windows,
                is_fullscreen_app_active,
            )
            wins = enumerate_desktop_windows()
            if wins:
                max_r = max(w.right for w in wins)
                max_b = max(w.bottom for w in wins)
                min_l = min(w.left for w in wins)
                min_t = min(w.top for w in wins)
                if max_r - min_l >= 800 and max_b - min_t >= 600:
                    fullscreen_active = is_fullscreen_app_active(
                        wins, ScreenBounds(min_l, min_t, max_r, max_b)
                    )
        except Exception:
            pass

        metrics = None
        try:
            from noah.home_widgets import collect_system_metrics
            metrics = collect_system_metrics()
            self._last_proactive_metrics = metrics
        except Exception:
            pass

        pending_cnt = 0
        upcoming_reminder = None
        try:
            if getattr(self, "_reminders", None) is not None:
                pend_items = self._reminders.pending(limit=20) or []
                pending_cnt = len(pend_items)
                if pend_items and isinstance(pend_items[0], dict):
                    upcoming_reminder = dict(pend_items[0])
        except Exception:
            pass

        open_tasks = 0
        top_task_title = ""
        parked_title = ""
        try:
            from noah.home_widgets import HomeWidgetsStore
            hw = HomeWidgetsStore(_data_dir, profile=prof).snapshot()
            open_tasks = max(0, int(hw.get("tasks_total", 0) or 0) - int(hw.get("tasks_done", 0) or 0))
            for tk in (hw.get("tasks") or []):
                if isinstance(tk, dict) and not tk.get("done") and tk.get("title"):
                    top_task_title = str(tk.get("title") or "")
                    break
            for pk in (hw.get("parked") or []):
                if isinstance(pk, dict) and str(pk.get("status") or "parked") == "parked" and pk.get("title"):
                    parked_title = str(pk.get("title") or "")
                    break
        except Exception:
            pass

        screen_activity = None
        try:
            if getattr(self, "_screenwatcher", None) is not None and hasattr(self._screenwatcher, "activity_profile"):
                screen_activity = self._screenwatcher.activity_profile()
        except Exception:
            pass

        peak_hour = None
        try:
            if getattr(self, "_syswatch", None) is not None and hasattr(self._syswatch, "habits_report"):
                hr = self._syswatch.habits_report(prof)
                hrs = hr.get("hours") or {}
                if int(hr.get("total", 0) or 0) >= 5 and hrs:
                    peak_hour = int(max(hrs.items(), key=lambda kv: kv[1])[0])
        except Exception:
            pass

        uname = ""
        try:
            uname = str(self._profile_user_name() or "")
        except Exception:
            uname = ""

        return {
            "metrics": metrics,
            "fullscreen_active": fullscreen_active,
            "pending_reminders": pending_cnt,
            "upcoming_reminder": upcoming_reminder,
            "open_tasks": open_tasks,
            "top_task_title": top_task_title,
            "parked_title": parked_title,
            "screen_activity": screen_activity,
            "peak_hour": peak_hour,
            "user_name": uname,
            "user_busy": bool(getattr(self, "_chat_busy", False)),
        }

    def _poll_due_reminders(self, bus) -> None:
        """Проверить наступившие напоминания, занести в архив и отправить уведомление."""
        if self._reminders is None or bus is None:
            return
        try:
            due_items = self._reminders.due()
        except Exception:
            return
        if not due_items:
            return
        for r in due_items:
            rid = r.get("id")
            rtext = str(r.get("text", "") or "").strip()
            rprof = str(r.get("profile", "") or "")
            try:
                self._reminders.mark_done(int(rid))
            except Exception:
                pass
            try:
                self._reminders.notify("Напоминание", rtext, profile=rprof)
            except Exception:
                pass
            journal_log("напоминания", "triggered", detail=f"#{rid}: {rtext[:80]}")
            bus.send({
                "type": "notify.show",
                "title": "Напоминание",
                "text": rtext,
                "id": rid,
                "profile": rprof,
            })
        try:
            bus.send({"type": "reminders.list",
                      "items": self._reminders.pending(limit=30)})
            bus.send({"type": "notifications.list",
                      "items": self._reminders.notifications(limit=60)})
            bus.send(self._stats_payload())
        except Exception:
            pass

    def _poll_companion_life(self, bus) -> None:
        """Фоновая бережная оценка обстановки (Companion Life) с учётом полноэкранных приложений."""
        if bus is None or os.environ.get("PYTEST_CURRENT_TEST"):
            return
        try:
            cfg = getattr(self, "_config", None) or {}
            life_cfg = cfg.get("companion_life") if isinstance(cfg, dict) else {}
            if not isinstance(life_cfg, dict) or not bool(life_cfg.get("enabled", True)):
                return

            from noah import DATA_DIR as _data_dir
            from noah.companion_life import CompanionLifeEngine
            engine = CompanionLifeEngine(
                _data_dir,
                profile=self._active_profile(),
                config=life_cfg,
            )
            ctx = self._collect_proactive_context()
            ev = engine.evaluate(
                metrics=ctx.get("metrics"),
                fullscreen_active=bool(ctx.get("fullscreen_active", False)),
                pending_reminders=int(ctx.get("pending_reminders", 0) or 0),
                upcoming_reminder=ctx.get("upcoming_reminder"),
                user_busy=bool(ctx.get("user_busy", False)),
                open_tasks=int(ctx.get("open_tasks", 0) or 0),
                top_task_title=str(ctx.get("top_task_title") or ""),
                parked_title=str(ctx.get("parked_title") or ""),
                screen_activity=ctx.get("screen_activity"),
                peak_hour=ctx.get("peak_hour"),
                user_name=str(ctx.get("user_name") or ""),
                force=False,
            )
            if ev:
                journal_log("жизнь", "companion_pulse", detail=f"{ev.get('kind')}: {ev.get('title')}")
                bus.send({
                    "type": "companion_life.pulse",
                    "event": ev,
                    "mood_state": engine.mood_snapshot(),
                    "status": engine.status(),
                })
            # Фоновый проактивный самоанализ (если пользователь включил evolve и сейчас не занят)
            if (
                not ctx.get("user_busy")
                and not ctx.get("fullscreen_active")
                and getattr(self, "_mind", None) is not None
                and hasattr(self._mind, "evolution")
                and not getattr(self, "_proactive_evo_running", False)
            ):
                evo = self._mind.evolution
                if evo.evolve_enabled():
                    self._proactive_evo_running = True

                    def _bg_evo() -> None:
                        try:
                            res = evo.pulse(user_busy=bool(getattr(self, "_chat_busy", False)))
                            if isinstance(res, dict) and bus is not None:
                                journal_log("разум", "proactive_evolution_pulse", detail=str(res.get("mode") or "bg"))
                                new_cnt = int(res.get("new_ideas_count", 0) or 0)
                                idea_ttl = str(res.get("latest_idea_title") or "").strip()
                                st_cur = engine.status()
                                if (
                                    new_cnt > 0
                                    and not st_cur.get("quiet_now")
                                    and not st_cur.get("dnd_active")
                                ):
                                    ev_idea = {
                                        "kind": "selfdev_idea",
                                        "title": f"Новая идея саморазвития ({new_cnt})" if new_cnt > 1 else "Новая идея саморазвития",
                                        "text": (
                                            f"В фоновом самоанализе родилась идея: «{idea_ttl}»."
                                            if idea_ttl
                                            else "Фоновый самоанализ подготовил предложения по улучшению в разделе «Разум»."
                                        ),
                                        "emotion": "curious",
                                        "ts": time.time(),
                                        "suggested_action": {
                                            "label": "Открыть Разум",
                                            "action_type": "switch_page",
                                            "payload": {"page": "mind"},
                                        },
                                    }
                                    bus.send({
                                        "type": "companion_life.pulse",
                                        "event": ev_idea,
                                        "mood_state": engine.mood_snapshot(),
                                        "status": st_cur,
                                    })
                        except Exception:
                            pass
                        finally:
                            self._proactive_evo_running = False

                    threading.Thread(target=_bg_evo, daemon=True, name="noah-proactive-evo").start()
        except Exception:
            pass

    def _poll_workflows(self, bus) -> None:
        """Тихий неблокирующий опрос триггеров локальных сценариев (WorkflowEngine) раз в минуту."""
        if bus is None or os.environ.get("PYTEST_CURRENT_TEST"):
            return
        if getattr(self, "_workflows_polling", False):
            return
        self._workflows_polling = True

        def _run_wf_poll() -> None:
            try:
                from noah import DATA_DIR as _data_dir
                from noah.workflow_builder import WorkflowEngine

                eng = WorkflowEngine(_data_dir)
                wfs = eng.list_workflows()
                if not wfs:
                    return
                metrics = None
                try:
                    from noah.home_widgets import collect_system_metrics
                    metrics = collect_system_metrics()
                except Exception:
                    pass
                runs = eng.poll_triggers(metrics=metrics)
                for r in runs:
                    journal_log("сценарии", "workflow_triggered", detail=f"{r.get('wf_name')}: ok={r.get('ok')}")
                    bus.send({
                        "type": "automation.result",
                        "ok": bool(r.get("ok")),
                        "action": "wf_trigger",
                        "message": f"Авто-сценарий «{r.get('wf_name')}» ({r.get('trigger')}): шагов {r.get('steps_done')}.",
                        "workflows": eng.list_workflows(),
                        "last_run": r,
                    })
            except Exception:
                pass
            finally:
                self._workflows_polling = False

        threading.Thread(target=_run_wf_poll, daemon=True, name="noah-workflows-poll").start()

    def _supervisor_report_text(self) -> str:
        """Сформировать честный отчёт Надзирателя (безопасность, сеть, бэкапы)."""
        lines = ["🛡 **Отчёт Надзирателя Ной**"]
        if self._supervisor is not None:
            try:
                rep = self._supervisor.report()
                lines.append(
                    f"• Служба Надзирателя: {'активна' if rep.get('running') else 'в режиме ожидания'} "
                    f"(PID {rep.get('pid')}, проверок: {rep.get('samples', 0)})"
                )
                viols = rep.get("violations") or []
                copies = rep.get("copies") or []
                lines.append(f"• Нарушения сети: {len(viols)}")
                lines.append(f"• Посторонние копии: {len(copies)}")
                evs = rep.get("events") or []
                if evs:
                    lines.append("• Последние события:")
                    for ev in evs[:5]:
                        ts_s = time.strftime("%d.%m %H:%M", time.localtime(float(ev.get("ts") or 0)))
                        lines.append(f"  — [{ts_s}] {ev.get('kind')}: {ev.get('detail')}")
            except Exception as exc:
                lines.append(f"• Статус Надзирателя: ошибка чтения ({exc})")
        else:
            lines.append("• Служба Надзирателя: не инициализирована")
        try:
            from noah.supervisor import get_allowed_hosts
            hosts = get_allowed_hosts()
            lines.append(f"• Белый список доменов: {len(hosts)} хост(ов)")
        except Exception:
            pass
        try:
            from noah.backup import list_backups, resolve_backup_root
            bks = list_backups(resolve_backup_root())
            if bks:
                lines.append(f"• Резервные копии: {len(bks)} (последняя: {bks[0]['name']}, {bks[0]['size_kb']} КБ)")
            else:
                lines.append("• Резервные копии: пока не создавались")
        except Exception:
            pass
        dlp = bool((self._config.get("privacy") or {}).get("block_cloud_on_card_numbers", True))
        lines.append(f"• DLP-защита (блокировка отправки карт в облако): {'вкл' if dlp else 'выкл'}")
        return "\n".join(lines)
    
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
        result = []
        for msg in raw_msgs:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if isinstance(content, list):
                content = "".join(
                    (item["text"] if isinstance(item, dict) else str(item))
                    for item in content
                    if isinstance(item, dict) or isinstance(item, str)
                )
            result.append({"role": role, "content": content})
        return result
    
    def _summarize_history(self, msgs: list[dict]) -> str:
        """Сжатие старой истории диалога в compact блок для контекста."""
        if not msgs:
            return ""
        try:
            from noah.context_manager import summarize_turns
            return summarize_turns(msgs, max_lines=30, max_chars=1800)
        except Exception:
            lines = ["Сжатый итог предыдущего диалога (детали — в долговременной памяти Ной):"]
            max_lines = 30
            for i, m in enumerate(msgs):
                if i >= max_lines:
                    remaining = len(msgs) - i
                    lines.append(f"- … и ещё {remaining} предыдущих сообщений (в долговременной памяти)")
                    break
                role = m.get("role", "?")
                content = str(m.get("content", "")).strip()
                first = content[:60].replace("\n", " ")
                if len(content) > 60:
                    first += "…"
                label = "пользователь" if role == "user" else "Ной"
                lines.append(f"- {label}: {first}")
            return "\n".join(lines)

    # v0.32.0: кеш ответов для скорости (последние 100, TTL 5 мин)
    _ANSWER_CACHE_MAX = 100
    _ANSWER_CACHE_TTL = 300

    def _answer_cache_get(self, key: str) -> str | None:
        """Получить кешированный ответ (если не истек TTL)."""
        cache = getattr(self, "_answer_cache", None)
        if not cache:
            return None
        entry = cache.get(key)
        if not entry:
            return None
        ts, text = entry
        if time.time() - ts > self._ANSWER_CACHE_TTL:
            cache.pop(key, None)
            return None
        return text

    def _answer_cache_put(self, key: str, text: str) -> None:
        """Записать ответ в кеш (простые ответы, ограничение размера)."""
        if not key or not text:
            return
        cache = getattr(self, "_answer_cache", None)
        if cache is None:
            cache = {}
            self._answer_cache = cache
        cache[key] = (time.time(), text)
        # Ограничиваем размер: удаляем старые
        if len(cache) > self._ANSWER_CACHE_MAX:
            sorted_keys = sorted(cache.keys(),
                                 key=lambda k: cache[k][0])
            for old_key in sorted_keys[:len(cache) - self._ANSWER_CACHE_MAX]:
                cache.pop(old_key, None)

    def _clear_answer_cache(self) -> None:
        cache = getattr(self, "_answer_cache", None)
        if isinstance(cache, dict):
            cache.clear()

    _BASE_TOOLS = frozenset({
        "whats_on_screen", "take_screenshot", "get_weather", "web_search",
        "files", "reminders", "start_program", "open_url", "system",
        "set_volume", "clipboard", "agent_plan",
    })

    @classmethod
    def _select_tools_for_query(cls, tools: list[dict] | None, query: str,
                                has_attachments: bool = False) -> list[dict] | None:
        """Оставить компактный релевантный набор инструментов вместо всех 109 сразу.

        4096-контекст локальной модели не переполняется, а модель не путает
        обычный диалог с вызовом office / shell / Minecraft.
        """
        if not tools:
            return tools
        raw_q = str(query or "")
        if len(raw_q) > 1600:
            raw_q = raw_q[:1200] + "\n" + raw_q[-400:]
        low = raw_q.lower().replace("ё", "е")
        is_game = any(k in low for k in ("игр", "майнкрафт", "minecraft", "game", "игровой мост"))
        game_tools = {"game_connect", "game_command", "game_status", "game_disconnect"}
        filtered = tools if is_game else [
            t for t in tools if (t.get("function") or {}).get("name") not in game_tools
        ]
        if len(filtered) <= 22:
            return filtered
        keep = set(cls._BASE_TOOLS)
        if has_attachments:
            keep.update({"office", "analyze_code", "files"})
        # Офисные документы и shell подключаем только по явному намерению, чтобы
        # 7B-модель не дёргала office confirm на разговорных репликах.
        if any(k in low for k in (
            "word", "docx", "excel", "xlsx", "pptx", "pdf", "таблиц",
            "документ", "презентац", "ворд", "эксель", "отчет", "отчёт",
            "office", "офис",
        )):
            keep.add("office")
        if any(k in low for k in (
            "терминал", "консол", "powershell", "cmd", "bash", "shell",
            "скрипт", "выполни команд", "запусти команд", "пинг", "ping",
            "ipconfig", "netstat", "реестр",
        )):
            keep.update({"run_shell", "run_powershell"})
        # Игры включаются ТОЛЬКО по явному запросу
        if is_game:
            keep.update(game_tools)
            keep.add("game_coach")
        if any(k in low for k in ("игр", "сейв", "сохранен", "game_saves", "коуч")):
            keep.update({"game_saves", "game_coach"})
        if any(k in low for k in ("экран", "монитор", "скрин", "вид", "окн", "процесс", "сет", "соединен", "закрой", "блокир", "сон", "кофе", "не спи", "корзин", "клик", "нажми", "тема", "обои", "акцент", "панел", "реестр", "персонал", "автозапуск", "автостарт", "перевод", "переведи", "translate", "палитр", "быстрая команд", "яркость", "подсветк", "обуч", "гид", "покажи как", "teach", "таймер", "остров", "компьютер", "пк", "выключ", "перезагруз", "спящ", "screen", "lock", "sleep")):
            keep.update({"screen_events", "list_connections", "close_process", "lock_screen", "sleep_pc", "empty_recycle_bin", "gui_agent", "setup_autostart", "os_personalize", "os_backup", "system_informer", "translate_screen", "quick_command", "game_coach", "set_brightness", "teach_me_guide", "keep_awake", "island_timer"})
        if any(k in low for k in ("громк", "звук", "микшер", "тише", "громче", "mute", "заглуш", "volume", "sound", "audio")):
            keep.update({"set_volume", "app_volume_mixer", "music_control"})
        if any(k in low for k in ("почт", "письм", "mail", "gmail", "email", "яндекс", "ящик", "отправ")):
            keep.update({"mail", "gmail"})
        if any(k in low for k in ("телеграм", "telegram", "дискорд", "discord", "мессендж", "шлюз", "сообщени", "a2a")):
            keep.update({"telegram", "discord", "gateway_status", "gateway_dispatch", "a2a_send"})
        if any(k in low for k in ("синхрон", "перенос", "бандл", "bundle", "exo", "кластер", "узел", "распредел", "другой пк")):
            keep.update({"sync_status", "sync_prepare_bundle", "exo_status", "exo_dispatch"})
        _prog_create = any(
            v in low for v in (
                "созда", "напиш", "сдела", "разработ", "собер", "постро",
                "генерир", "сгенер", "наброс", "create", "write", "build", "make", "develop", "generate",
            )
        ) and any(
            t in low for t in (
                "програм", "утилит", "калькулятор", "трекер", "бот", "парсер",
                "генератор", "конвертер", "инструмент", "модуль", "program",
                "utility", "calculator", "software", "app",
            )
        )
        if _prog_create or any(k in low for k in ("код", "скрипт", "python", "питон", "провер", "вирус", "ссылк", "url", "безопас", "песочниц", "навык", "skill", "mcp", "cli", "наук", "научн", "пакет", "библиотек", "аудит", "надзирател", "страж", "guard", "whitelist", "белый спис", "белые спис", "белых спис", "белом спис", "белым спис", "ревью", "gate", "архитект", "карта", "баг", "охот", "подбер", "установ")):
            keep.update({"analyze_code", "bug_hunters", "code_review_gate", "code_action", "code_agent", "sandbox_run", "sandbox_python", "sandbox_list", "sandbox_files", "sandbox_status", "sandbox_verify_patch", "check_url", "reverse_audit", "codebase_security_audit", "supervisor_guard_status", "supervisor_adapt_whitelist", "list_skills", "skill_forge", "mcp_bridge", "cli_hands", "sci_packages", "archmap_status", "archmap_generate", "helix_status", "helix_pii_scan", "helix_guardrail_check", "helix_harden_audit", "vault_secrets"})
        if any(k in low for k in ("helix", "хеликс", "немо", "nemo", "compass", "компас", "eval", "оцен", "метрик", "harden", "редтим", "redteam", "war-game", "джейлбрейк", "jailbreak", "инъекц", "промпт", "prompt", "pii", "утечк", "секрет", "сейф", "env", ".env", "парол", "токен", "ключ", "vault", "аноним", "обезлич", "трейс", "trace", "синтез", "датасет", "switchyard", "гардрейл", "guardrail", "bleu", "f1")):
            keep.update({"helix_status", "helix_pii_scan", "helix_guardrail_check", "helix_compass_analyze", "helix_eval_run", "helix_harden_audit", "helix_prompt_master", "helix_synth_dataset", "vault_secrets"})
        if _prog_create or any(k in low for k in ("приложен", "сайт", "веб", "витрин", "дизайн", "интерфейс", "ui_ux", "ui/ux", "appgen", "верст", "макет", "платеж", "оплат", "фикс", "исправ", "логи", "журнал", "штамп", "slop", "unslop", "красив")):
            keep.update({"ui_ux_design", "design_unslop", "appgen_generate", "appgen_list", "appgen_status", "appgen_autofix", "appgen_branch", "appgen_files", "appgen_inspect", "appgen_iterate", "appgen_logs", "appgen_open", "appgen_payment_snippet", "appgen_rollback", "appgen_stop", "appgen_style"})
        if any(k in low for k in ("картинк", "рису", "изображ", "фото", "видео", "ролик", "музык", "книг", "рассказ", "галере", "истори", "стил", "голос", "озвуч", "студ", "comfy", "moneyprinter", "tts", "клон", "трек", "плеер", "песн", "диктов", "draw", "image", "picture", "video", "music", "song")):
            keep.update({"studio_generate_image", "studio_text", "studio_video", "studio_movie", "studio_status", "studio_book", "studio_engine", "studio_gallery", "studio_history", "studio_style_list", "studio_style_delete", "studio_style_save", "voice_studio", "music_now_playing", "music_control", "music_search_play", "voice_dictation", "app_volume_mixer"})
        if any(k in low for k in ("аватар", "3d", "vrm", "glb", "gltf", "stl", "obj", "cad", "чертёж", "чертеж", "фланец", "шестерн", "болт", "корпус", "кружк", "печат", "спрайт", "рендер", "персонаж", "личност", "роль", "персон", "импорт")):
            keep.update({"avatar_list", "avatar_select", "avatar_add_file", "avatar_add_folder", "avatar_remove", "avatar_render", "cad_model_3d", "persona_list", "persona_set", "persona_off", "persona_import", "persona_delete"})
        if any(k in low for k in ("компан", "system_informer", "system informer", "informer", "sillytavern", "таверн", "ouroboros", "ороборос", "ураборос", "winhance", "винханс", "твик", "утилита windows", "настроен", "парк", "отлож")):
            keep.update({"system_informer", "sillytavern", "ouroboros", "winhance", "companion_life_status", "companion_mood", "park_resume"})
        if any(k in low for k in ("чист", "диск", "место", "дубликат", "мусор", "хвост", "удален", "краш", "сбо", "дамп", "crash", "ваканс", "работ", "резюме", "hh", "n8n", "браузер", "browser", "playwright", "хромиум", "chromium", "воркфлоу", "сценари", "цепочк", "триггер", "автомат", "канбан", "kanban", "доск", "clean", "disk")):
            keep.update({"cleanup_status", "cleanup_report", "cleanup_disk_top", "cleanup_duplicates", "cleanup_temp", "cleanup_leftovers_scan", "cleanup_leftovers_clean", "cleanup_crash", "job_search", "n8n", "workflow_builder", "workflow_kanban", "browser_search", "browser_status", "browser_install"})
        if any(k in low for k in ("модел", "оллам", "ollama", "gguf", "llamacpp", "llama.cpp", "мозг", "brain", "vram", "видеопамят", "квантов", "quant", "дообуч", "обучен", "finetune", "маршрут", "роут", "движок", "нейросет", "выгруз", "освобод", "мастер")):
            keep.update({"models_status", "models_recommend", "models_install", "models_select", "models_quant_plan", "models_quantize", "models_remove", "models_set_route", "models_setup_engine", "models_wizard", "brain_info", "brain_ipw", "brain_route", "brain_adaptive_status", "brain_finetune_check", "brain_finetune_plan", "brain_finetune_prepare", "brain_finetune_run", "brain_release_vram"})
        if any(k in low for k in ("rag", "раг", "папк", "документ", "индекс", "цитат", "разум", "память", "запомн", "иде", "саморазвит", "самоанализ", "граф", "связ", "сущност", "дайджест", "итог", "обо мне", "помни", "факт", "привыч")):
            keep.update({"mind", "knowledge_graph", "folder_rag", "daily_digest"})
        if any(k in low for k in ("не беспоко", "тихие час", "пауза", "отдохн", "перерыв", "передыш", "companion", "забот", "жизн")):
            keep.update({"companion_life_status", "companion_mood", "park_resume"})
        if any(k in low for k in ("бэкап", "откат", "резерв", "backup", "rollback", "восстанов", "restore")):
            keep.update({"noah_backup", "os_backup", "game_saves", "appgen_rollback"})

        selected = [t for t in filtered if (t.get("function") or {}).get("name") in keep]
        return selected or filtered[:22]

    def _extract_attachments_context(self, attachments: list | None, question: str = "") -> tuple[str, list[str]]:
        """Прочитать прикреплённые в чате файлы (текст/офис/код/изображения)."""
        if not attachments:
            return "", []
        blocks: list[str] = []
        labels: list[str] = []
        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
        text_exts = {
            ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml",
            ".html", ".htm", ".css", ".js", ".ts", ".jsx", ".tsx", ".py",
            ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".sql",
            ".ini", ".cfg", ".conf", ".toml", ".log", ".bat", ".sh", ".ps1",
        }
        office_exts = {".docx", ".xlsx", ".xlsm", ".pptx", ".pdf"}
        for raw in list(attachments)[:6]:
            if isinstance(raw, dict):
                p_str = str(raw.get("path") or "").strip()
                name = str(raw.get("name") or (Path(p_str).name if p_str else "файл"))
            else:
                p_str = str(raw or "").strip()
                name = Path(p_str).name if p_str else "файл"
            if not p_str:
                continue
            p = Path(p_str).expanduser()
            labels.append(name)
            if not p.is_file():
                blocks.append(f"Вложение «{name}»: файл не найден ({p_str}).")
                continue
            ext = p.suffix.lower()
            try:
                file_size = int(p.stat().st_size)
            except Exception:
                file_size = 0
            if ext in img_exts:
                try:
                    from noah.screensense import ScreenWatcher
                    watcher = getattr(self, "_screenwatcher", None) or ScreenWatcher(self._config, app_data_dir())
                    desc = watcher.describe_image(p, question=question)
                except Exception as exc:
                    desc = f"Не удалось проанализировать изображение: {exc}"
                blocks.append(f"Вложенное изображение «{name}» ({p}):\n{desc}")
            elif ext in office_exts:
                try:
                    from noah.actions.office import read_office
                    txt = str(read_office(str(p), max_chars=9000) or "")
                except Exception as exc:
                    txt = f"Не удалось прочитать документ: {exc}"
                blocks.append(f"Содержимое документа «{name}» ({p}):\n{txt[:9000]}")
            elif ext in text_exts or file_size <= 512_000:
                try:
                    with p.open("rb") as fh:
                        raw_head = fh.read(65_536)
                except Exception:
                    raw_head = b""
                is_binary = False
                if ext not in text_exts and raw_head:
                    head_probe = raw_head[:2048]
                    if b"\x00" in raw_head[:4096]:
                        is_binary = True
                    else:
                        ctrl_cnt = sum(1 for b in head_probe if b < 32 and b not in (9, 10, 13))
                        if head_probe and (ctrl_cnt / len(head_probe)) > 0.10:
                            is_binary = True
                if is_binary:
                    blocks.append(f"Вложен бинарный файл «{name}» ({p}, {file_size} байт).")
                    continue
                txt = ""
                for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
                    try:
                        txt = raw_head.decode(enc)
                        break
                    except Exception:
                        continue
                if txt:
                    blocks.append(f"Содержимое файла «{name}» ({p}):\n{txt[:9000]}")
                else:
                    blocks.append(f"Вложен бинарный файл «{name}» ({p}, {file_size} байт).")
            else:
                blocks.append(f"Вложен крупный файл «{name}» ({p}, {file_size} байт).")
        return "\n\n".join(blocks), labels

    @staticmethod
    def _detect_task_profile(text: str) -> str:
        """Определить профиль задачи для адаптивной маршрутизации Stage 3.1."""
        raw_t = str(text or "")
        if len(raw_t) > 1800:
            raw_t = raw_t[:1400] + "\n" + raw_t[-400:]
        low = raw_t.lower().replace("ё", "е")
        if any(k in low for k in ("приложен", "fullstack", "веб-сайт", "appgen", "лендинг")):
            return "appgen"
        if any(k in low for k in ("картинк", "нарисуй", "сгенерируй видео", "книг", "комикс", "studio", "comfyui")):
            return "studio"
        if any(k in low for k in ("документ", "pdf", "docx", "поиск по файлам", "rag", "таблиц")):
            return "rag"
        if any(k in low for k in ("план", "декомпоз", "архитектур", "агент", "схема")):
            return "planner"
        if any(k in low for k in ("код", "python", "скрипт", "функци", "баг", "ошибк", "рефактор", "review")) or (
            any(v in low for v in ("созда", "напиш", "сдела", "разработ", "собер", "генерир", "create", "write", "build"))
            and any(t in low for t in ("програм", "утилит", "калькулятор", "трекер", "бот", "парсер", "program", "utility", "calculator", "app"))
        ):
            return "code"
        return "chat"

    @staticmethod
    def _should_use_agent_pool(text: str, message: dict | None = None) -> tuple[bool, str]:
        """Определить, требует ли запрос декомпозиции через Planner + AgentPool."""
        raw = str(text or "").strip()
        if not raw:
            return False, ""
        msg = message or {}
        if bool(msg.get("agent_mode")):
            return True, raw
        low = raw.lower().replace("ё", "е")
        for prefix in ("/agent ", "/план ", "агент:", "план-задача:", "agent:"):
            if low.startswith(prefix):
                return True, raw[len(prefix):].strip()
        # Авто-триггер только на явных многошаговых цепочках из 2+ разных глаголов действий
        multi_triggers = (
            "спланируй и выполни",
            "декомпозируй",
            "проанализируй и посчитай",
            "исследуй и проверь",
        )
        if any(tr in low for tr in multi_triggers):
            return True, raw
        return False, ""

    def _run_agent_pool_in_chat(self, goal: str, *, profile: str = "default",
                                tier: str = "owner") -> str | None:
        """Выполнить многошаговую задачу через Planner + AgentPool прямо из чата."""
        pool = getattr(self, "_agent_pool", None)
        if pool is None or not goal:
            return None
        try:
            from noah.agents import AgentBudget
            task = pool.run_task(
                goal,
                profile=profile,
                tier=tier,
                budget=AgentBudget(max_steps=8, allow_confirm_actions=False),
                use_llm=True,
            )
            bus = getattr(self, "_bus", None)
            if bus is not None:
                try:
                    bus.send({"type": "agents.status", "ok": True,
                              "pool": pool.status_snapshot(limit=12)})
                except Exception:
                    pass
            lines = [f"**План выполнен ({task.task_id}, статус: {task.status})**"]
            done_steps = []
            for st in task.steps:
                mark = "✓" if st.status == "done" else ("⏳" if st.status == "waiting_confirm" else "•")
                lines.append(f"{mark} `[{st.role}]` {st.goal} — {st.status}")
                if st.status == "done" and st.output:
                    done_steps.append(f"{st.goal}: {st.output[:120]}")
            if task.final_answer:
                lines.append("\n" + task.final_answer)
            # Авто-предложение нового навыка при >=2 успешных шагах
            if len(done_steps) >= 2:
                try:
                    from noah.skill_forge import SkillForge
                    ok_s, draft, _err = SkillForge().suggest_from_session([goal] + done_steps)
                    if ok_s and draft is not None:
                        lines.append(
                            f"\n💡 *Можно сохранить как переиспользуемый навык `{draft.slug}` "
                            f"во вкладке Поиск и агенты → SkillForge.*"
                        )
                except Exception:
                    pass
            return "\n".join(lines)
        except Exception:
            return None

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
        """Быстрые команды чата для обещанных разделов UI (Проекты, Навыки, Файлы).

        Исключает галлюцинации LLM на коротких прямых командах:
        «открой проект …», «мои проекты», «запусти навык …», «мои навыки»,
        «найди файл …», «открой файл …».
        """
        import difflib
        import re as _re
        raw = str(text or "").strip()
        if not raw:
            return None
        low = _re.sub(r"\s+", " ", raw.lower().replace("ё", "е")).strip()

        # 1) Мои проекты
        if _re.fullmatch(
            r"(?:покажи\s+)?(?:мои\s+проекты|список\s+проектов|какие\s+(?:у\s+меня\s+)?проекты)\s*[?.!]*",
            low,
        ):
            if self._personal is None:
                return "Раздел проектов сейчас недоступен."
            items = self._personal.projects_list(profile=self._profile)
            if not items:
                return ("Сохранённых проектов пока нет. Добавьте папку в разделе "
                        "«Проекты» — и сможете открывать её фразой «открой проект Имя».")
            lines = [f"Ваши проекты ({len(items)}):"]
            for p in items[:20]:
                mark = "✓" if Path(str(p.get("path", ""))).exists() else "?"
                lines.append(f"• {p.get('name', '?')} — {p.get('path', '')} [{mark}]")
            lines.append("Открыть: «открой проект Имя».")
            return "\n".join(lines)

        # 2) Открой проект [имя] (в т.ч. «открой proect» / «да, открой проект ...»)
        m_proj = _re.fullmatch(
            r"(?:ну\s+)?(?:пожалуйста\s+)?(?:да[,!\s]+)?(?:открой|открыть)\s+"
            r"(?:мой\s+)?(?:проект|proect|project)(?:\s+(.+?))?\s*[.!?]*",
            low,
        )
        if m_proj and not _re.search(r"\bи\s+(?:проверь|напиши|сделай|создай|перескажи|объясни)\b", low):
            if self._personal is None:
                return "Раздел проектов сейчас недоступен."
            items = self._personal.projects_list(profile=self._profile)
            q_orig = (m_proj.group(1) or "").strip(" «»\"'")
            # очищаем хвост вроде «proect»/«проект» если дублируется
            q = _re.sub(r"^(?:проект|proect|project)\s+", "", q_orig).strip()
            if not items:
                return ("Проектов пока нет. Откройте раздел «Проекты» и добавьте папку проекта — "
                        "после этого фраза «открой проект Имя» откроет её сразу.")
            proj = None
            if q:
                proj = self._personal.projects_find(q, profile=self._profile)
                if proj is None:
                    # нечёткий подбор по имени проекта (опечатки/латиница)
                    names = [str(p.get("name", "")) for p in items]
                    close = difflib.get_close_matches(q, [n.lower() for n in names], n=1, cutoff=0.5)
                    if close:
                        proj = next((p for p in items if str(p.get("name", "")).lower() == close[0]), None)
                    elif q in ("proect", "project") and len(items) == 1:
                        proj = items[0]
            elif len(items) == 1:
                proj = items[0]
            else:
                names_txt = ", ".join(str(p.get("name", "?")) for p in items[:10])
                return f"У вас несколько проектов: {names_txt}. Напишите: «открой проект <имя>»."

            if proj is None:
                names_txt = ", ".join(str(p.get("name", "?")) for p in items[:10])
                return f"Проект «{q or q_orig}» не найден. Сохранённые проекты: {names_txt}."
            path = str(proj.get("path", "") or "")
            if path and Path(path).exists():
                self._open_path(path)
                return f"Открыл папку проекта «{proj.get('name', '?')}»: {path}"
            return f"Проект «{proj.get('name', '?')}» есть в списке, но путь на диске не найден: {path}"

        # 3) Мои навыки / Запусти навык <имя>
        if _re.fullmatch(
            r"(?:покажи\s+)?(?:мои\s+навыки|список\s+навыков|какие\s+(?:у\s+меня\s+)?навыки)\s*[?.!]*",
            low,
        ):
            if self._personal is None:
                return "Раздел навыков сейчас недоступен."
            items = self._personal.skills_list(profile=self._profile)
            if not items:
                return ("Пользовательских навыков пока нет. Создайте навык в разделе «Навыки» — "
                        "затем запускайте его командой «запусти навык Имя».")
            lines = [f"Ваши навыки ({len(items)}):"]
            for s in items[:20]:
                lines.append(f"• {s.get('name', '?')} (#{s.get('id', '?')})")
            lines.append("Запуск: «запусти навык Имя».")
            return "\n".join(lines)

        m_skill = _re.fullmatch(
            r"(?:ну\s+)?(?:пожалуйста\s+)?(?:запусти(?:ть)?|выполни(?:ть)?)\s+навык\s+(.+?)\s*[.!?]*",
            low,
        )
        if m_skill:
            if self._personal is None:
                return "Раздел навыков сейчас недоступен."
            q = m_skill.group(1).strip(" «»\"'")
            sk = self._personal.skills_find(q, profile=self._profile)
            if sk is None:
                items = self._personal.skills_list(profile=self._profile)
                known = ", ".join(str(s.get("name", "?")) for s in items[:10]) or "пока нет"
                return f"Навык «{q}» не найден. Доступные навыки: {known}."
            logs = self._run_skill_steps(sk)
            return f"Навык «{sk.get('name', q)}» выполнен: " + ("; ".join(logs) if logs else "готово.")

        # 4) Найди / Открой файл <имя>
        m_file = _re.fullmatch(
            r"(?:ну\s+)?(?:пожалуйста\s+)?(найди|найти|поищи|открой|открыть)\s+файл\s+([^,\n]{1,80}?)\s*[.!?]*",
            low,
        )
        if m_file and not _re.search(
            r"\bи\s+(?:прочитай|перескажи|проверь|удали|скопируй|переименуй|объясни|дополни|исправь|отредактируй|переведи|посчитай)\b",
            low,
        ):
            verb = m_file.group(1)
            q = m_file.group(2).strip(" «»\"'")
            if not q:
                return None
            idx = self._get_fileindex()
            items = idx.search(q, limit=10)
            if not items:
                st = idx.status() or {}
                note = " Индекс ещё строится в фоне." if st.get("scanning") else ""
                return f"Файл по запросу «{q}» в индексе не найден (проиндексировано файлов: {st.get('files', 0)}).{note}"
            if verb in ("открой", "открыть"):
                top = items[0]
                p = str(top.get("path", "") or "")
                if p and Path(p).exists():
                    self._open_path(p)
                    return f"Открыл файл: {p}"
                return f"Нашёл запись «{top.get('name', q)}» ({p}), но файл больше не существует на диске."
            lines = [f"Нашёл по запросу «{q}» ({len(items)}):"]
            for it in items[:8]:
                lines.append(f"• {it.get('name', '?')} — {it.get('path', '')}")
            return "\n".join(lines)

        # 5) Закрыть облачко уведомления / напоминания («закрой это напоминание»)
        if _re.fullmatch(
            r"(?:ну\s+)?(?:пожалуйста\s+)?(?:закрой|убери|скрой|спрячь)\s+"
            r"(?:это\s+|все\s+|всё\s+)?(?:напоминани[ея]|уведомлени[ея]|облачко|баннер)\s*[.!?]*",
            low,
        ):
            bus = getattr(self, "_bus", None)
            if bus is not None:
                try:
                    bus.send({"type": "notify.close_all"})
                except Exception:
                    pass
            return "Закрыл уведомление на экране."

        return None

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

            elif msg_type == "mind" and isinstance(content, dict):
                if scope is not None and scope.tier == "unverified":
                    result = {"status": "denied",
                              "message": "Команды Разума недоступны в гостевом режиме."}
                elif is_default_owner or scoped_mgr is None:
                    if self._mind is None:
                        result = {"status": "error", "message": "Разум недоступен"}
                    else:
                        try:
                            result = self._mind.mind_action(
                                str(content.get("action", "status")),
                                **{k: v for k, v in content.items() if k != "action"})
                        except Exception as exc:
                            result = {"status": "error", "message": str(exc)[:300]}
                else:
                    act_name = str(content.get("action", "status")).lower()
                    if act_name in ("evolve_on", "evolve_off", "approve_idea",
                                    "reject_idea", "done_idea", "run_module", "review_now"):
                        result = {"status": "denied",
                                  "message": "Управление саморазвитием доступно только владельцу."}
                    else:
                        u_mind = scoped_mgr.get_mind(scope)
                        if u_mind is None:
                            result = {"status": "error", "message": "Разум недоступен"}
                        else:
                            try:
                                result = u_mind.mind_action(
                                    act_name,
                                    **{k: v for k, v in content.items() if k != "action"})
                            except Exception as exc:
                                result = {"status": "error", "message": str(exc)[:300]}
                
                if is_default_owner or scoped_mgr is None:
                    self._memory.add("mind_call",
                                     f"{content.get('action', 'status')}({content.get('id', '')})",
                                     brain="mind")
                elif scope is not None and scope.can_write_long_term:
                    scoped_mgr.record_turn(
                        scope, "mind_call",
                        f"{content.get('action', 'status')}({content.get('id', '')})",
                        brain="mind",
                    )
            
            elif msg_type == "tool" and isinstance(content, dict):
                tool_name = str(content.get("name", "") or "")
                tool_args = dict(content.get("arguments", {}) or {})
                _denied_tool = False
                if scope is not None and scope.tier == "unverified":
                    if tool_name not in {"web_search", "get_weather", "list_skills"}:
                        _denied_tool = True
                        result = {"status": "denied",
                                  "message": "Инструмент недоступен в гостевом режиме."}
                elif scope is not None and scope.tier == "verified":
                    if tool_name not in {"web_search", "get_weather", "list_skills", "job_search"}:
                        _denied_tool = True
                        result = {"status": "denied",
                                  "message": "Инструмент доступен только владельцу."}
                    elif tool_name == "job_search":
                        tool_args["profile"] = scope.profile

                if not _denied_tool:
                    if tool_name == "job_search" and scope is not None and not tool_args.get("profile"):
                        tool_args["profile"] = scope.profile
                    if tool_name in self._handlers:
                        result = self._handlers[tool_name](**tool_args)
                    elif self._action_execute is not None:
                        # v0.29.8: прямые tool-запросы шины (панель) идут в
                        # реестр действий — раньше всё падало в «Неизвестный
                        # инструмент», и панель не могла выполнить НИЧЕГО.
                        out = str(self._action_execute(tool_name, tool_args))
                        if out.startswith("Неизвестное действие"):
                            result = {"status": "error", "message": out}
                        else:
                            result = {"status": "ok", "result": out}
                    else:
                        result = {"status": "error", "message": f"Неизвестный инструмент: {tool_name}"}

                if is_default_owner or scoped_mgr is None:
                    self._memory.add(
                        "tool_call",
                        f"{tool_name}(arguments={tool_args})",
                        brain="main"
                    )
                    self._memory.add("tool_response", str(result), brain="main")
                elif scope is not None and scope.can_write_long_term:
                    scoped_mgr.record_turn(scope, "tool_call", f"{tool_name}(arguments={tool_args})", brain="main")
                    scoped_mgr.record_turn(scope, "tool_response", str(result), brain="main")
            
            elif msg_type in ("vision", "file", "clipboard", "supervisor.host_add", "supervisor.host_remove") and scope is not None and scope.tier != "owner":
                result = {"status": "denied",
                          "message": f"Операция «{msg_type}» доступна только владельцу."}

            elif msg_type == "vision":
                image_path = content.get("image_path", "")
                prompt_vision = content.get("prompt", "")
                
                result = ""
                if image_path:
                    try:
                        result = whats_on_screen(prompt_vision or "Опиши изображение:")
                    except Exception as exc:
                        if self._journal_file:
                            journal_log("ядро", "error_router_vision", 
                                       detail=f"Ошибка vision: {exc}", level="e")
                        result = "[ОШИБКА] Модель зрения недоступна или произошла ошибка."
                
                self._memory.add("vision_prompt", prompt_vision)
                self._memory.add("vision_result", result, brain="main")
            
            elif msg_type == "file":
                file_action = content.get("action", "")
                file_path = content.get("path", "")
                
                if file_action == "find_first":
                    try:
                        p = Path(file_path)
                        first_file = next(p.iterdir(), None)
                        result = {
                            "status": "ok" if first_file else "empty",
                            "path": str(first_file) if first_file else None,
                            "name": first_file.name if first_file else None
                        }
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)}
                
                elif file_action == "search":
                    search_text = content.get("text", "")
                    limit = content.get("limit", 10)
                    try:
                        idx = self._get_fileindex()
                        files = idx.search(search_text, limit=limit)
                        result = {
                            "status": "ok",
                            "files": [{"path": f["path"], "name": f.get("name", "")} for f in files],
                            "count": len(files)
                        }
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)}
                
                elif file_action == "read":
                    try:
                        path = Path(file_path)
                        content_text = path.read_text(encoding="utf-8")[:5000]
                        result = {
                            "status": "ok",
                            "content": content_text,
                            "path": str(path)
                        }
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)}
                
                elif file_action == "write":
                    p = Path(file_path)
                    try:
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(content.get("text", ""), encoding="utf-8")
                        result = {"status": "ok", "path": str(p)}
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)}
                
                elif file_action == "copy_path":
                    source = content.get("source", "")
                    dest = content.get("dest", "")
                    try:
                        Path(source).replace(Path(dest))
                        result = {"status": "ok", "copied": str(source)}
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)}
                
                elif file_action == "list_dir":
                    try:
                        p = Path(file_path)
                        entries = []
                        for item in p.iterdir():
                            stat = item.stat()
                            entries.append({
                                "name": item.name,
                                "path": str(item),
                                "size": stat.st_size,
                                "is_dir": item.is_dir(),
                                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                            })
                        result = {"status": "ok", "entries": entries}
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)}
                
                else:
                    result = {"status": "unknown_action", "action": file_action}
            
            elif msg_type == "clipboard":
                store = ClipStore(str(self._cliplog_path))
                
                action = content.get("action", "")
                
                if action == "recent":
                    limit = content.get("limit", 10)
                    clips = store.recent(limit=int(limit))
                    result = {"status": "ok", "clips": clips}
                
                elif action == "restore_previous":
                    before_text = content.get("before", "")
                    prev = store.previous(before_text)
                    if prev:
                        store.add(prev["text"])
                        self._memory.add(
                            "clipboard_restore",
                            "Восстановлен текст из истории клипборда",
                            brain="main"
                        )
                        result = {"status": "ok", "restored": prev}
                    else:
                        result = {"status": "empty"}
                
                elif action == "add":
                    text = content.get("text", "")
                    if store.add(text):
                        result = {"status": "added"}
                    else:
                        result = {"status": "ignored"}
                
                else:
                    result = {"status": "unknown_action"}

            # Изменения whitelist host — через Надзирателя, с аудитом (кто/когда/host/действие).
            # host/who могут идти как на верхнем уровне, так и в content.
            elif msg_type in ("supervisor.host_add", "supervisor.host_remove"):
                if isinstance(content, dict):
                    host = str(content.get("host", "") or "")
                    who = str(content.get("who", message.get("who", "")) or "")
                else:
                    host = str(message.get("host", "") or "")
                    who = str(message.get("who", "") or "")
                if self._supervisor is None:
                    result = {"status": "error", "message": "Страж недоступен"}
                else:
                    try:
                        from noah.supervisor import (add_allowed_host,
                                                      get_allowed_hosts,
                                                      remove_allowed_host,
                                                      verify_whitelist_integrity)
                        if msg_type == "supervisor.host_add":
                            r = add_allowed_host(host, who=who)
                        else:
                            r = remove_allowed_host(host, who=who)
                        result = {"status": "ok" if r.get("ok") else "error",
                                  "message": r.get("error", ""),
                                  "host": host,
                                  "hosts": get_allowed_hosts(),
                                  "integrity": verify_whitelist_integrity()}
                    except Exception as exc:
                        result = {"status": "error",
                                  "message": f"{type(exc).__name__}: {exc}"}
                    self._memory.add("supervisor_host_change",
                                     f"{msg_type} host={host} by={who}",
                                     brain="mind")

            elif msg_type == "supervisor.adapt":
                try:
                    from noah.supervisor import (
                        adapt_whitelist_from_config,
                        get_allowed_hosts,
                        get_recent_whitelist_blocks,
                        verify_whitelist_integrity,
                    )
                    rep = adapt_whitelist_from_config(who=str(message.get("who") or "panel_adapt"))
                    result = {
                        "status": "ok" if rep.get("ok") else "error",
                        "message": rep.get("summary", ""),
                        "report": rep,
                        "hosts": get_allowed_hosts(),
                        "integrity": verify_whitelist_integrity(),
                        "recent_blocks": get_recent_whitelist_blocks(15),
                    }
                except Exception as exc:
                    result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

            elif msg_type == "supervisor.set_auto_adapt":
                try:
                    from noah.supervisor import (
                        adapt_whitelist_from_config,
                        get_allowed_hosts,
                        set_auto_adapt_enabled,
                        verify_whitelist_integrity,
                    )
                    enabled = bool(message.get("enabled", True))
                    r = set_auto_adapt_enabled(enabled, who=str(message.get("who") or "panel"))
                    rep = adapt_whitelist_from_config(who="auto_adapt_enable") if (r.get("ok") and enabled) else None
                    result = {
                        "status": "ok" if r.get("ok") else "error",
                        "message": (rep.get("summary") if rep else r.get("error", "")),
                        "auto_adapt": bool(enabled and r.get("ok")),
                        "hosts": get_allowed_hosts(),
                        "integrity": verify_whitelist_integrity(),
                    }
                except Exception as exc:
                    result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

            elif msg_type == "supervisor.set_allow_all_safe":
                try:
                    from noah.supervisor import (
                        get_allowed_hosts,
                        set_allow_all_safe_sites,
                        verify_whitelist_integrity,
                    )
                    enabled = bool(message.get("enabled", False))
                    r = set_allow_all_safe_sites(enabled, who=str(message.get("who") or "panel"))
                    result = {
                        "status": "ok" if r.get("ok") else "error",
                        "message": (
                            "Доступ ко всем безопасным сайтам включён (фишинг и опасные зоны по-прежнему блокируются)."
                            if (enabled and r.get("ok"))
                            else (r.get("error") or "Доступ ограничен белым списком и доверенными семействами.")
                        ),
                        "allow_all_safe_sites": bool(enabled and r.get("ok")),
                        "hosts": get_allowed_hosts(),
                        "integrity": verify_whitelist_integrity(),
                    }
                except Exception as exc:
                    result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

            elif msg_type == "supervisor.assess_host":
                try:
                    from noah.supervisor import assess_host_safety
                    target = str(message.get("host") or content or "").strip()
                    v = assess_host_safety(target)
                    result = {"status": "ok", "verdict": v}
                except Exception as exc:
                    result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

            else:
                result = {"role": "assistant",
                         "content": f"Тип сообщения не поддерживается: {msg_type}"}
            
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
        try:
            return [str(k) for k in (self._config.get("profiles", {})
                                     .get("known") or ["default"])]
        except Exception:
            return ["default"]

    def _profile_user_name(self) -> str:
        try:
            data = (self._config.get("profiles", {}).get("data", {}) or {})
            return str(data.get(self._profile, {}).get("user_name", "") or "")
        except Exception:
            return ""

    def _actions_registry(self) -> list:
        try:
            from noah.actions import REGISTRY
            return list(REGISTRY.values())
        except Exception:
            return []

    def _save_wizard(self, message: dict) -> bool:
        """Анкета-знакомство: имя/город → профиль, предпочтения → память.

        v0.30.1: раньше wizard.save не обрабатывался в ядре — знакомство
        не запоминалось, профиль не ставился. Теперь: имя/город записываются
        в config profiles.data[active], wizard_done ставится, предпочтения
        идут в PersonalStore (prefs), и возвращается ok.
        """
        try:
            name = str(message.get("name", "") or "").strip()
            city = str(message.get("city", "") or "").strip()
            prefs = message.get("prefs") or {}
            prof = self._config.setdefault("profiles", {})
            data = prof.setdefault("data", {}).setdefault(self._profile, {})
            data["user_name"] = name
            data["user_city"] = city
            data["wizard_done"] = True
            # глобальные user_name/user_city (для мозга и погоды)
            self._config["user_name"] = name
            self._config["user_city"] = city
            from noah.config import save as _save
            _save(self._config)
            # предпочтения → PersonalStore
            n = 0
            if prefs and self._personal is not None:
                for cat, vals in prefs.items():
                    for v in vals:
                        try:
                            self._personal.prefs_add(str(cat), str(v),
                                                     profile=self._profile)
                            self._sync_pref_to_mind(str(cat), str(v))
                            n += 1
                        except Exception:
                            pass
            message["_prefs_saved"] = n
            journal_log("ядро", "wizard_saved",
                        detail=f"профиль {self._profile!r} имя={name!r} "
                               f"город={city!r} предпочтений={n}")
            return True
        except Exception as exc:
            journal_log("ядро", "wizard_save_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")
            return False

    def _personal_list(self, kind: str) -> list[dict]:
        if self._personal is None:
            return []
        try:
            if kind == "prefs":
                return self._personal.prefs_list(profile=self._profile)
            if kind == "contacts":
                return self._personal.contacts_list(profile=self._profile)
            if kind == "skills":
                return self._personal.skills_list(profile=self._profile)
            if kind == "projects":
                return self._personal.projects_list(profile=self._profile)
        except Exception as exc:
            journal_log("ядро", "personal_list_error",
                        detail=f"{kind}: {type(exc).__name__}: {exc}",
                        level="e")
        return []

    def _personal_mutate(self, action: str, message: dict) -> dict:
        """Изменение личных данных (предпочтения/контакты/навыки/проекты)."""
        if self._personal is None:
            return {"ok": False, "kind": action,
                    "message": "личная база не доступна"}
        try:
            if action == "prefs.add":
                _pcat = str(message.get("category", ""))
                _pval = str(message.get("value", ""))
                self._personal.prefs_add(_pcat, _pval,
                                         profile=self._profile)
                self._sync_pref_to_mind(_pcat, _pval)
                return {"ok": True, "kind": "prefs",
                        "message": "Предпочтение добавлено."}
            if action == "prefs.delete":
                ok = self._personal.prefs_delete(int(message.get("id", 0)),
                                                 profile=self._profile)
                return {"ok": bool(ok), "kind": "prefs",
                        "message": "Предпочтение удалено." if ok
                                   else "Не удалось удалить."}
            if action == "contacts.add":
                raw_cid = message.get("id")
                cid = int(raw_cid) if raw_cid else None
                saved_id = self._personal.contacts_add(
                    str(message.get("name", "")),
                    str(message.get("phone", "")),
                    str(message.get("email", "")),
                    str(message.get("note", "")),
                    profile=self._profile,
                    item_id=cid,
                )
                return {"ok": saved_id > 0, "kind": "contacts", "id": saved_id,
                        "message": ("Контакт обновлён." if cid else "Контакт добавлен.")
                        if saved_id > 0 else "Укажите имя контакта."}
            if action == "contacts.delete":
                ok = self._personal.contacts_delete(int(message.get("id", 0)),
                                                    profile=self._profile)
                return {"ok": bool(ok), "kind": "contacts",
                        "message": "Контакт удалён." if ok
                                   else "Не удалось удалить."}
            if action == "contacts.import":
                imp_path = str(message.get("path", "") or "").strip()
                if imp_path.lower().endswith(".json"):
                    n = self._personal.contacts_import_json(imp_path, profile=self._profile)
                else:
                    n = self._personal.contacts_import_vcf(imp_path, profile=self._profile)
                return {"ok": n > 0, "kind": "contacts",
                        "message": f"Импортировано контактов: {n}."}
            if action == "contacts.export":
                fmt = str(message.get("format", "vcf") or "vcf").strip().lower()
                if fmt not in ("vcf", "json"):
                    fmt = "vcf"
                exp_dir = app_data_dir() / "exports"
                exp_dir.mkdir(parents=True, exist_ok=True)
                target = exp_dir / f"contacts_{self._profile}.{fmt}"
                if fmt == "json":
                    n, out_p = self._personal.contacts_export_json(target, profile=self._profile)
                else:
                    n, out_p = self._personal.contacts_export_vcf(target, profile=self._profile)
                return {"ok": True, "kind": "contacts", "path": str(out_p),
                        "message": f"Экспортировано контактов: {n} → {out_p}"}
            if action == "skills.add":
                self._personal.skills_add(str(message.get("name", "")),
                                          self._parse_steps(message.get("steps")),
                                          str(message.get("author", "вы")),
                                          profile=self._profile)
                return {"ok": True, "kind": "skills",
                        "message": "Навык сохранён."}
            if action == "skills.delete":
                ok = self._personal.skills_delete(int(message.get("id", 0)),
                                                  profile=self._profile)
                return {"ok": bool(ok), "kind": "skills",
                        "message": "Навык удалён." if ok
                                   else "Не удалось удалить."}
            if action == "skills.run":
                sk = self._personal.skills_find(str(message.get("id", "")),
                                                profile=self._profile)
                if not sk:
                    return {"ok": False, "kind": "skills",
                            "message": "Навык не найден."}
                step_logs = self._run_skill_steps(sk)
                summary = "; ".join(step_logs) if step_logs else "шагов нет"
                return {"ok": True, "kind": "skills", "skill": sk,
                        "message": f"Навык «{sk.get('name')}» выполнен: {summary[:220]}"}
            if action == "projects.add":
                self._personal.projects_add(str(message.get("name", "")),
                                            str(message.get("path", "")),
                                            str(message.get("note", "")),
                                            profile=self._profile)
                return {"ok": True, "kind": "projects",
                        "message": "Проект добавлен."}
            if action == "projects.delete":
                ok = self._personal.projects_delete(int(message.get("id", 0)),
                                                    profile=self._profile)
                return {"ok": bool(ok), "kind": "projects",
                        "message": "Проект удалён." if ok
                                   else "Не удалось удалить."}
            if action == "projects.open":
                p = self._personal.projects_find(str(message.get("id", "")),
                                                 profile=self._profile)
                if p:
                    self._open_path(str(p.get("path", "")))
                    return {"ok": True, "kind": "projects",
                            "message": f"Открыт проект «{p.get('name')}»."}
                return {"ok": False, "kind": "projects",
                        "message": "Проект не найден."}
        except Exception as exc:
            journal_log("ядро", "personal_mutate_error",
                        detail=f"{action}: {type(exc).__name__}: {exc}",
                        level="e")
            return {"ok": False, "kind": action,
                    "message": f"Ошибка: {exc}"}

    def _run_skill_steps(self, sk: dict) -> list[str]:
        """Исполнить шаги пользовательского навыка (открыть/сказать/поиск/напомнить)."""
        logs: list[str] = []
        bus = getattr(self, "_bus", None)
        raw_steps = sk.get("steps") or []
        if isinstance(raw_steps, str):
            step_list = self._parse_steps(raw_steps)
        elif isinstance(raw_steps, list):
            step_list = raw_steps
        else:
            step_list = []
        for st in step_list:
            if isinstance(st, str):
                raw = st.strip()
            elif isinstance(st, dict):
                raw = str(st.get("text") or st.get("target") or "").strip()
            else:
                continue
            if not raw:
                continue
            head, sep, tail = raw.partition(":")
            cmd = head.strip().lower() if sep else ""
            arg = tail.strip() if sep else raw
            try:
                if cmd in ("открыть", "open", "запустить", "run"):
                    if arg.startswith(("http://", "https://")) and self._action_execute:
                        res = self._action_execute("open_url", {"url": arg})
                    elif self._action_execute:
                        res = self._action_execute("start_program", {"program": arg})
                    else:
                        self._open_path(arg)
                        res = f"открыто: {arg}"
                    logs.append(str(res)[:80])
                elif cmd in ("сказать", "say", "озвучить"):
                    if bus is not None:
                        bus.send({"type": "voice.speak", "text": arg})
                    logs.append(f"сказано: {arg[:40]}")
                elif cmd in ("поиск", "найти", "search") and self._action_execute:
                    res = self._action_execute("web_search", {"query": arg})
                    logs.append(str(res)[:80])
                elif cmd in ("напомнить", "напоминание", "remind"):
                    rtxt, _, rwhen = arg.partition("|")
                    if self._reminders is not None and rtxt.strip():
                        from noah.reminders import parse_due, parse_reminder_input
                        if rwhen.strip():
                            ts = parse_due(rwhen.strip())
                            clean_txt = rtxt.strip()
                        else:
                            clean_txt, expr = parse_reminder_input(arg)
                            ts = parse_due(expr) if expr else None
                        if ts is not None:
                            self._reminders.add(clean_txt, ts)
                            logs.append(f"напоминание: {clean_txt[:40]}")
                        else:
                            logs.append(f"не понял время: {arg[:40]}")
                else:
                    if self._action_execute:
                        res = self._action_execute("start_program", {"program": raw})
                        logs.append(str(res)[:80])
            except Exception as exc:
                logs.append(f"ошибка ({raw[:30]}): {exc}")
        return logs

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
        if self._reminders is None:
            return {"ok": False, "message": "напоминания не доступны"}
        try:
            if action == "reminders.add":
                text = str(message.get("text", "") or "").strip()
                if not text:
                    return {"ok": False, "message": "Укажите текст напоминания."}
                when = message.get("when", "")
                due_ts = self._parse_when(when)
                if due_ts is None:
                    return {"ok": False, "message": "Не удалось распознать время."}
                rid = self._reminders.add(text, due_ts)
                return {"ok": True, "id": rid,
                        "message": f"Напоминание #{rid} поставлено."}
            if action == "reminders.remove":
                rid = int(message.get("id", 0) or 0)
                ok = self._reminders.delete(rid)
                return {"ok": bool(ok),
                        "message": "Напоминание удалено." if ok
                                   else "Не удалось удалить."}
        except Exception as exc:
            journal_log("ядро", "reminder_mutate_error",
                        detail=f"{action}: {type(exc).__name__}: {exc}",
                        level="e")
            return {"ok": False, "message": f"Ошибка: {exc}"}
        return {"ok": False, "message": "неизвестное действие"}

    def _home_action(self, message: dict) -> dict:
        """Обработка виджетов Командного центра и Островка (Блок 1)."""
        from noah.home_widgets import (
            HomeWidgetsStore,
            build_home_snapshot,
            collect_system_metrics,
            get_home_weather,
            scan_cleanup_summary,
        )
        from noah.media_control import get_media_status, send_media_command

        act = str(message.get("action") or "snapshot").strip().lower()
        prof = str(getattr(self, "_profile", "default") or "default")
        store = HomeWidgetsStore(
            data_dir=getattr(self, "_home_widgets_dir", None),
            profile=prof,
        )
        ui_cfg = (self._config.get("ui") or {}) if isinstance(getattr(self, "_config", None), dict) else {}
        weather_auto = bool(ui_cfg.get("home_weather_auto", False))
        city = str(message.get("city") or "").strip()

        if act in ("snapshot", "refresh"):
            res = build_home_snapshot(
                store=store,
                profile=prof,
                city=city,
                weather_force=bool(message.get("weather_force", False)),
                weather_auto=weather_auto,
                cleanup_force=bool(message.get("cleanup_force", False)),
                include_system=bool(message.get("include_system", True)),
                config=getattr(self, "_config", None),
            )
            res["action"] = act
            return res

        if act == "task_add":
            r = store.add_task(str(message.get("title") or ""))
            return {"action": act, **r}
        if act == "task_toggle":
            r = store.toggle_task(str(message.get("id") or ""))
            return {"action": act, **r}
        if act == "task_delete":
            r = store.delete_task(str(message.get("id") or ""))
            return {"action": act, **r}
        if act == "tasks_clear_done":
            r = store.clear_done_tasks()
            return {"action": act, **r}

        if act == "note_add":
            r = store.add_note(
                str(message.get("text") or ""),
                category=str(message.get("category") or "note"),
            )
            return {"action": act, **r}
        if act == "note_toggle":
            r = store.toggle_note(str(message.get("id") or ""))
            return {"action": act, **r}
        if act == "note_delete":
            r = store.delete_note(str(message.get("id") or ""))
            return {"action": act, **r}

        if act == "media":
            cmd = str(message.get("command") or "").strip()
            if not cmd:
                st = get_media_status(force=bool(message.get("force", True)))
                return {"ok": bool(st.get("ok", True)), "action": act, "media": st}
            mr = send_media_command(cmd)
            if not mr.get("media"):
                mr["media"] = get_media_status(force=False)
            return {"action": act, **mr}

        if act == "weather":
            w = get_home_weather(
                city=city,
                force=bool(message.get("force", True)),
                auto_fetch=True,
                config=getattr(self, "_config", None),
            )
            return {"ok": bool(w.get("ok")), "action": act, "weather": w}

        if act == "cleanup_scan":
            cl = scan_cleanup_summary(force=True)
            sys_m = collect_system_metrics()
            return {"ok": bool(cl.get("ok")), "action": act, "cleanup": cl, "system": sys_m}

        if act == "system":
            return {"ok": True, "action": act, "system": collect_system_metrics()}

        if act == "reminder_done":
            if self._reminders is None:
                return {"ok": False, "action": act, "message": "Напоминания недоступны."}
            rid_raw = message.get("id")
            if rid_raw is None or rid_raw == "":
                rid = None
            else:
                try:
                    rid = int(rid_raw)
                except (TypeError, ValueError):
                    return {"ok": False, "action": act, "message": "Неверный ID напоминания."}
            if rid is None:
                pending = self._reminders.pending(limit=1)
                if not pending:
                    return {"ok": False, "action": act, "message": "Активных напоминаний нет."}
                rid = int(pending[0]["id"])
            item = self._reminders.get(rid)
            if item is None:
                return {"ok": False, "action": act, "reminder_id": rid, "message": "Напоминание не найдено."}
            self._reminders.mark_done(rid)
            return {
                "ok": True,
                "action": act,
                "reminder_id": rid,
                "message": f"Напоминание #{rid} отмечено выполненным.",
            }

        if act in ("shelf_add", "shelf_list", "shelf_clear", "shelf_remove"):
            from noah.remote import _share_dir, list_shared_files, remove_shared_file, stage_file_to_share

            def _host_shelf() -> list[dict]:
                sdir = _share_dir()
                out_s: list[dict] = []
                for it in list_shared_files():
                    d = dict(it)
                    nm = str(d.get("name") or "")
                    if nm and not d.get("path"):
                        cand = sdir / nm
                        if cand.is_file():
                            d["path"] = str(cand)
                    out_s.append(d)
                return out_s

            if act == "shelf_add":
                raw_paths = message.get("paths")
                if raw_paths is None:
                    raw_paths = [message.get("path")] if message.get("path") else []
                elif isinstance(raw_paths, (str, Path)):
                    raw_paths = [raw_paths]
                added, errors = [], []
                for p in raw_paths:
                    sr = stage_file_to_share(p)
                    if sr.get("ok"):
                        added.append(sr)
                    else:
                        errors.append(str(sr.get("error") or p))
                return {
                    "ok": bool(added) or not errors,
                    "action": act,
                    "added": added,
                    "errors": errors,
                    "shelf": _host_shelf(),
                }

            if act == "shelf_list":
                return {"ok": True, "action": act, "shelf": _host_shelf()}

            name = str(message.get("name") or "").strip()
            if act == "shelf_remove":
                r = remove_shared_file(name) if name else {"ok": False, "error": "Укажите имя файла"}
                return {"ok": bool(r.get("ok")), "action": act, **r, "shelf": _host_shelf()}
            if name:
                r = remove_shared_file(name)
                return {"ok": bool(r.get("ok")), "action": act, **r, "shelf": _host_shelf()}
            removed = 0
            for it in list_shared_files():
                if remove_shared_file(str(it.get("name") or "")).get("ok"):
                    removed += 1
            return {"ok": True, "action": act, "removed": removed, "shelf": _host_shelf()}

        if act == "volume_step":
            from noah.media_control import adjust_volume
            try:
                delta = int(message.get("delta", 0) or 0)
            except (TypeError, ValueError):
                return {"ok": False, "action": act, "error": "Некорректный шаг громкости."}
            res = adjust_volume(delta)
            return {"action": act, **res}

        if act == "brightness_step":
            from noah.media_control import adjust_brightness
            try:
                delta = int(message.get("delta", 0) or 0)
            except (TypeError, ValueError):
                return {"ok": False, "action": act, "error": "Некорректный шаг яркости."}
            res = adjust_brightness(delta)
            return {"action": act, **res}

        if act == "app_mixer_list":
            from noah.media_control import list_app_audio_sessions
            return {"ok": True, "action": act, "sessions": list_app_audio_sessions()}

        if act == "app_mixer_set":
            from noah.media_control import list_app_audio_sessions, set_app_volume
            res = set_app_volume(
                str(message.get("app_name") or ""),
                level_pct=message.get("level"),
                muted=message.get("muted"),
            )
            if res.get("ok"):
                res["sessions"] = list_app_audio_sessions()
            return {"action": act, **res}

        if act == "park_task":
            r = store.park_task(
                str(message.get("title") or ""),
                context=str(message.get("context") or ""),
                active_window=str(message.get("active_window") or ""),
                open_apps=message.get("open_apps"),
                note=str(message.get("note") or ""),
            )
            return {"action": act, **r}

        if act in ("resume_task", "resume_parked"):
            r = store.resume_task(str(message.get("id") or ""))
            out = {"action": act, **r}
            if r.get("ok"):
                it = r.get("item") if isinstance(r.get("item"), dict) else {}
                out["hud"] = {
                    "badge": "▶",
                    "title": "Возврат к задаче",
                    "text": str(it.get("title") or r.get("summary") or "")[:64],
                }
            return out

        if act == "delete_parked":
            r = store.delete_parked(str(message.get("id") or ""))
            return {"action": act, **r}

        if act == "park_list":
            return {"ok": True, "action": act, "parked": store.list_parked()}

        if act == "keep_awake":
            from noah.island_tools import get_keep_awake_controller
            ctrl = get_keep_awake_controller()
            try:
                mins = max(0, int(message.get("duration_min") or 0))
            except (TypeError, ValueError):
                mins = 0
            if message.get("toggle"):
                res = ctrl.toggle(duration_min=mins, keep_display=True)
            elif message.get("enabled") is True:
                res = ctrl.enable(duration_min=mins, keep_display=True)
            elif message.get("enabled") is False:
                res = ctrl.disable()
            else:
                res = ctrl.status()
            return {
                "action": act,
                **res,
                "hud": {
                    "badge": "☕" if res.get("enabled") else "🌙",
                    "title": "Не спать: ВКЛ" if res.get("enabled") else "Не спать: ВЫКЛ",
                    "text": str(res.get("summary") or "")[:64],
                    "accent": "#F59E0B" if res.get("enabled") else "#64748B",
                },
            }

        if act == "telemetry_sample":
            from noah.island_tools import get_telemetry_sampler
            tel = get_telemetry_sampler().sample(include_gpu=bool(message.get("include_gpu", True)))
            return {"ok": True, "action": act, "telemetry": tel}

        if act == "clipboard_list":
            try:
                limit = max(1, min(25, int(message.get("limit") or 15)))
            except (TypeError, ValueError):
                limit = 15
            cpath = getattr(self, "_cliplog_path", None)
            if not cpath:
                from noah.paths import app_data_dir as _app_dd
                cpath = _app_dd() / "cliplog.db"
            items: list[dict] = []
            try:
                st = ClipStore(str(cpath))
                items = st.recent(limit=limit)
                st.close()
            except Exception:
                items = []
            return {"ok": True, "action": act, "clipboard_items": items}

        if act == "clipboard_copy":
            from noah.actions.clip import _clipboard_write
            txt = str(message.get("text") or "")
            if not txt:
                return {"ok": False, "action": act, "error": "Пустой текст."}
            msg_out = _clipboard_write(txt)
            ok_clip = not str(msg_out or "").lower().startswith(("ошибка", "не удалось", "недоступ"))
            return {
                "ok": ok_clip,
                "action": act,
                "message": msg_out,
                "hud": {"badge": "📋", "title": "В буфере обмена" if ok_clip else "Ошибка буфера", "text": txt.replace("\n", " ")[:48], "accent": "#10B981" if ok_clip else "#EF4444"},
            }

        if act in ("timers_list", "timer_start", "timer_toggle", "timer_delete"):
            from noah.island_tools import get_timer_manager
            tmgr = get_timer_manager()
            if act == "timer_start":
                import math as _math
                raw_min = message.get("minutes")
                if isinstance(raw_min, bool):
                    return {"ok": False, "action": act, "error": "Некорректная длительность таймера."}
                try:
                    mins_f = 5.0 if raw_min is None else float(raw_min)
                except (TypeError, ValueError):
                    return {"ok": False, "action": act, "error": "Некорректная длительность таймера."}
                if not _math.isfinite(mins_f):
                    return {"ok": False, "action": act, "error": "Некорректная длительность таймера."}
                if mins_f <= 0:
                    mins_f = 1.0
                tid_arg = str(message.get("id") or message.get("timer_id") or "").strip() or None
                tm = tmgr.start_timer(
                    minutes=mins_f,
                    label=str(message.get("label") or "Таймер"),
                    timer_id=tid_arg,
                )
                active, _ = tmgr.snapshot()
                return {"ok": True, "action": act, "timer": tm, "timers": active}
            if act == "timer_toggle":
                tid_arg = str(message.get("id") or message.get("timer_id") or "").strip()
                tm = tmgr.toggle_timer(tid_arg)
                active, _ = tmgr.snapshot()
                return {"ok": tm is not None, "action": act, "timer": tm, "timers": active}
            if act == "timer_delete":
                tid_arg = str(message.get("id") or message.get("timer_id") or "").strip()
                ok_d = tmgr.remove_timer(tid_arg)
                active, _ = tmgr.snapshot()
                return {"ok": ok_d, "action": act, "timers": active}
            active, finished = tmgr.snapshot()
            return {"ok": True, "action": act, "timers": active, "finished": finished}

        if act == "park_current":
            active_win = ""
            open_apps: list[str] = []
            try:
                from noah.ui.window_perch import enumerate_desktop_windows
                wins = enumerate_desktop_windows(
                    exclude_titles=("Ной", "Noah", "NoahIsland", "Noah Avatar", "Аватар Ной"),
                )
                titles = [str(getattr(w, "title", "") or "").strip() for w in wins if str(getattr(w, "title", "") or "").strip()]
                if titles:
                    active_win = titles[0][:140]
                    open_apps = titles[:6]
            except Exception:
                pass
            title = str(message.get("title") or active_win or f"Контекст от {time.strftime('%H:%M')}")
            r = store.park_task(
                title,
                context="Быстрая парковка из Островка Ноя",
                active_window=active_win,
                open_apps=open_apps,
            )
            out = {"action": act, **r}
            if r.get("ok"):
                out["hud"] = {
                    "badge": "📌",
                    "title": "Окно запарковано",
                    "text": title[:54],
                    "accent": "#38BDF8",
                }
            return out

        if act == "avatar_beat":
            import math as _math
            from noah.avatar_effects import compute_audio_beat
            pcm = message.get("pcm")
            if isinstance(pcm, (bytes, bytearray, memoryview)):
                lvl = compute_audio_beat(bytes(pcm))
            else:
                try:
                    raw_l = float(message.get("level") or 0.0)
                    lvl = max(0.0, min(1.0, raw_l)) if _math.isfinite(raw_l) else 0.0
                except Exception:
                    lvl = 0.0
            return {"ok": True, "action": act, "beat_level": lvl}

        return {"ok": False, "action": act, "message": f"Неизвестное действие Главной: {act}"}

    @staticmethod
    def _parse_when(when) -> float | None:
        """«18:30», «+30s», «+30m», «+2h», ISO → unix timestamp."""
        import re as _re
        w = str(when or "").strip()
        if not w:
            return None
        now = time.time()
        m = _re.fullmatch(r"\+(\d+)([smhd])", w)
        if m:
            n = int(m.group(1))
            mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
            return now + n * mult
        try:
            from noah.reminders import parse_due
            parsed = parse_due(w)
            if parsed is not None:
                return parsed
        except Exception:
            pass
        m = _re.fullmatch(r"(\d{1,2}):(\d{2})", w)
        if m:
            hh, mm = int(m.group(1)), int(m.group(2))
            lt = time.localtime(now)
            ts = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hh, mm, 0,
                              lt.tm_wday, lt.tm_yday, lt.tm_isdst))
            return ts if ts > now else ts + 86400
        try:
            return float(w)
        except (TypeError, ValueError):
            return None

    def _active_language(self) -> str:
        """Вернуть активный язык для текущего профиля (noah.i18n.get_language)."""
        try:
            from noah.i18n import get_language
            return get_language(self._config, profile=self._profile)
        except Exception:
            return str(((self._config.get("voice") or {}).get("language") or "ru")).strip() or "ru"

    def _profile_bindings(self, name: str | None = None) -> dict:
        """Прочитать/нормализовать привязки профиля: avatar_style, tts_voice, language."""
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

    def _save_active_profile_bindings(self) -> None:
        """Сохранить текущие ui.avatar_style / voice.tts_voice / language в активный профиль."""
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

    def _apply_profile_bindings(self, name: str) -> dict:
        """Применить avatar_style / tts_voice / language при переключении на профиль `name`."""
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

    def _switch_profile(self, name: str) -> dict:
        """Сменить активный профиль — память/напоминания/голос/язык/аватар следуют за ним."""
        try:
            name = str(name or "").strip()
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

    def switch_profile(self, name: str) -> str:
        """Удобная текстовая обёртка переключения профиля (для мостов/ботов)."""
        r = self._switch_profile(name)
        return f"Активный профиль: {r.get('profile')} (язык {r.get('language', 'ru')})"

    def _reopen_stores(self, profile: str) -> None:
        """Переоткрыть memory/personal/reminders под новым профилем."""
        old_profile = str(getattr(self, "_profile", "default") or "default")
        self._profile = str(profile or "default")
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
            self._personal = PersonalStore(str(self._personal_path),
                                           profile=self._profile)
        except Exception:
            pass
        try:
            if self._reminders is not None:
                self._reminders.close()
            self._reminders = ReminderStore(str(self._reminders_path),
                                            profile=self._profile)
        except Exception:
            pass
        try:
            from noah.actions import reminders as _act_rem
            _act_rem.set_active_profile(self._profile)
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

    def _edit_profile(self, message: dict) -> dict:
        try:
            old = str(message.get("old", "") or "")
            new = str(message.get("new", "") or "").strip()
            if not new:
                return {"ok": False, "known": self._profiles_known(),
                        "message": "Имя профиля не может быть пустым."}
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

    def _delete_profile(self, name: str) -> dict:
        try:
            name = str(name or "").strip()
            prof = self._config.setdefault("profiles", {})
            known = prof.setdefault("known", [])
            if name not in known:
                return {"ok": False, "known": self._profiles_known(),
                        "active": prof.get("active", "default"),
                        "message": "Профиль не найден."}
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
        if getattr(self, "_fileindex", None) is None:
            self._fileindex = FileIndex(
                app_data_dir() / "fileindex.db",
                cfg=self._config.get("files"),
            )
            try:
                from noah.actions.files import set_file_index
                set_file_index(self._fileindex)
            except Exception:
                pass
        return self._fileindex

    def _files_action(self, action: str, message: dict) -> dict:
        try:
            idx = self._get_fileindex()
            if action == "files.status":
                return {"status": idx.status()}
            if action == "files.rescan":
                idx.rescan(rebuild=True)
                return {"status": idx.status(), "items": []}
            if action == "files.search":
                q = str(message.get("query", "") or "")
                cdir = str(message.get("current_dir", "") or "").strip()
                if cdir and hasattr(idx, "scan_folder"):
                    idx.scan_folder(cdir, max_depth=2, limit_files=400)
                files = idx.search(q, limit=50)
                return {"items": [{"path": f["path"], "name": f.get("name", ""),
                                   "dir": f.get("dir", ""), "size": f.get("size", 0)}
                                  for f in files],
                        "status": idx.status(), "smart": False}
            if action == "files.smart_search":
                q = str(message.get("query", "") or "")
                cdir = str(message.get("current_dir", "") or "").strip()
                if cdir and hasattr(idx, "scan_folder"):
                    idx.scan_folder(cdir, max_depth=2, limit_files=400)
                files = idx.smart_search(q, limit=50) if hasattr(idx, "smart_search") \
                    else idx.search(q, limit=50)
                return {"items": [{"path": f["path"], "name": f.get("name", ""),
                                   "dir": f.get("dir", ""), "size": f.get("size", 0)}
                                  for f in files],
                        "status": idx.status(), "smart": True,
                        "smart_query": q}
            if action == "files.open":
                p = str(message.get("path", "") or "")
                self._open_path(p)
                return {"status": {"opened": p}, "items": []}
        except Exception as exc:
            journal_log("ядро", "files_action_error",
                        detail=f"{action}: {type(exc).__name__}: {exc}",
                        level="e")
            return {"items": [], "status": {"error": str(exc)},
                    "smart": False}
        return {"items": [], "status": {}, "smart": False}

    @staticmethod
    def _open_path(path: str) -> None:
        """Открыть файл/папку системным средством (без блокировки панели)."""
        import os as _os
        import subprocess
        from pathlib import Path as _Path
        try:
            if not path:
                return
            p = _Path(path)
            if not p.exists():
                return
            if p.is_dir():
                if _os.name == "nt":
                    subprocess.Popen(["explorer", str(p)],
                                     creationflags=0x08000000)
                else:
                    subprocess.Popen(["xdg-open", str(p)])
            else:
                if _os.name == "nt":
                    _os.startfile(str(p))  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(["xdg-open", str(p)])
        except Exception:
            pass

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


class VoiceService:
    """Постоянные уши (будилка «Ной») в службе ядра — v0.30.0 «Голос и уши
    из интерфейса».

    Всё, что связано с голосом и ушами из интерфейса, живёт в ядре:
      • «👂 Уши» (voice.wake_toggle) — вкл/выкл постоянного слушания;
      • voice.mouth_start / voice.mouth_end — анти-эхо и follow-up
        «как у Алисы»: рот говорит — будилка глухая; рот закончил —
        ушки открываются без имени на voice.followup_s;
      • voice.wake_status / voice.partial / voice.speak — статус, живой
        текст команды и честные реплики в панель;
      • config.updated — перезапуск будилки, если изменились её настройки
        или выбранный микрофон.

    Команда из будилки шлётся в шину как chat.user с channel «voice» —
    именно этот канал панель озвучивает в ответе. Движок речи собирается
    В ПОТРЕБИТЕЛЬСКОМ процессе (каждый процесс — сам, см. noah/voice.py:
    «Панель — отдельный процесс от ядра; каждый собирает движок сам»).
    """

    def __init__(self, cfg: dict, send, local_dispatch=None) -> None:
        self._cfg = cfg
        self._send = send
        self._local_dispatch = local_dispatch
        self._wake = None           # WakeListener
        self._lock = threading.Lock()
        self._busy = False          # старт ушей в фоне — не блокировать цикл
        self._want = False         # чего хочет хозяин (вкл/выкл) — на случай
                                   # быстрой отмены в ходе открытия микрофона
        self._built = False        # движок речи собран в этом процессе

    # ------------------------------------------------------------ настройки
    @staticmethod
    def _sig(cfg: dict) -> tuple:
        """Фирменный хэш настроек ушей — перезапуск только при реальных изменениях ушей."""
        v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
        ui = cfg.get("ui", {}) if isinstance(cfg.get("ui"), dict) else {}
        keys = ("wake_enabled", "wake_word", "silence_finish_s", "max_record_s",
                "followup_s", "min_command_chars", "min_voice_rms",
                "vad_noise_factor", "stt_model", "stt_device", "stt_gigaam",
                "stt_fallback", "language")
        sig = tuple((k, str(v.get(k))) for k in keys)
        sig += (str(ui.get("audio_input_device")),
                str(ui.get("audio_input_device_name")),
                str(ui.get("language")))
        return sig

    @staticmethod
    def _tts_sig(cfg: dict) -> tuple:
        v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
        return (
            str(v.get("tts_voice")),
            str(v.get("tts_device")),
            str(v.get("voice_speed")),
        )

    def _voice_cfg(self) -> dict:
        v = self._cfg.get("voice", {})
        return v if isinstance(v, dict) else {}

    def _input_device(self):
        """Микрофон для будилки: ИМЯ — главный ключ (индексы PortAudio
        переезжают при смене набора устройств), индекс — запасной."""
        ui = self._cfg.get("ui", {}) or {}
        name = str(ui.get("audio_input_device_name") or "").strip()
        if name:
            return name
        dev = ui.get("audio_input_device")
        return None if dev in (None, "", -1) else dev

    # -------------------------------------------------------------- движок
    def _ensure_engine(self) -> bool:
        """Собрать движок речи в ПОТРЕБИТЕЛЬСКОМ процессе (каждый — сам)."""
        if self._built:
            return True
        try:
            from noah import voice_engine as ve
            ve.ENGINE.build(self._cfg)
            self._built = True
            journal_log("ядро", "voice_engine_ready",
                        detail=ve.ENGINE.status_line())
            return True
        except Exception as e:                                # noqa: BLE001
            journal_log("ядро", "voice_engine_error",
                        detail=f"{type(e).__name__}: {e}", level="e")
            return False

    # ------------------------------------------------------------ будилка
    def start_wake(self, background: bool = True) -> None:
        """Включить постоянные уши (из фона, если background=True)."""
        with self._lock:
            if self._wake is not None:
                return
            if self._busy:
                return
            self._want = True
            if not background:
                self._do_start_wake()
                return
            self._busy = True
        threading.Thread(target=self._do_start_wake, daemon=True,
                         name="noah-wake-start").start()

    def _do_start_wake(self) -> None:
        try:
            with self._lock:
                self._busy = True
            if not self._ensure_engine():
                self._fail_wake("Движок ушей не собран — перезапустите Ной.")
                return
            try:
                from noah.wake import WakeListener
            except Exception as e:                            # noqa: BLE001
                self._fail_wake(f"будилка недоступна: {e}")
                return
            try:
                wake = WakeListener(
                    on_command=self._on_command,
                    on_status=self._on_status,
                    on_partial=self._on_partial,
                    input_device=self._input_device(),
                    cfg=self._cfg,
                    on_barge_in=self._on_barge_in)
                if not wake.start():
                    self._fail_wake("микрофон не открылся — уши не включились "
                                    "(проверьте выбор микрофона в Настройках)")
                    return
            except Exception as e:                            # noqa: BLE001
                self._fail_wake(f"уши не поднялись: {e}")
                return
            with self._lock:
                # отмена в ходе старта (выключили быстрее, чем открыли микрофон)
                if not self._want:
                    try:
                        wake.stop()
                    except Exception:                         # noqa: BLE001
                        pass
                    return
                self._wake = wake
            word = str(self._voice_cfg().get("wake_word", "ной") or "ной")
            journal_log("ядро", "voice_wake_started", detail=f"будилка «{word}»")
            self._send({"type": "voice.wake_state", "enabled": True})
            self._send({"type": "voice.wake_status",
                        "text": f"Уши включены — слушаю имя «{word}»."})
        finally:
            with self._lock:
                self._busy = False

    def _fail_wake(self, reason: str) -> None:
        journal_log("ядро", "voice_wake_error", detail=reason, level="e")
        self._send({"type": "voice.wake_status", "text": reason})
        self._send({"type": "voice.wake_state", "enabled": False})

    def stop_wake(self) -> None:
        with self._lock:
            self._want = False
            wake = self._wake
            self._wake = None
        if wake is not None:
            try:
                wake.stop()
            except Exception:                                 # noqa: BLE001
                pass
            journal_log("ядро", "voice_wake_stopped")

    def on_wake_toggle(self, enabled: bool) -> None:
        """voice.wake_toggle из панели («👂 Уши»)."""
        if enabled:
            self.start_wake()
        else:
            self.stop_wake()
            self._send({"type": "voice.wake_state", "enabled": False})
            self._send({"type": "voice.wake_status",
                        "text": "Уши выключены — слушаю только по кнопке «Говорить»."})

    def on_mouth_state(self, busy: bool) -> None:
        """voice.mouth_start / voice.mouth_end от панели — анти-эхо и
        follow-up: рот говорит → будилка глухая; рот закончил → уши без
        имени на voice.followup_s (как у Алисы)."""
        with self._lock:
            wake = self._wake
        if wake is None:
            return
        try:
            wake.set_muted(busy)
            if not busy:
                wake.open_followup()
        except Exception as e:                                # noqa: BLE001
            journal_log("ядро", "voice_mouth_state_error",
                        detail=f"{type(e).__name__}: {e}", level="e")

    def on_config_updated(self, cfg_override: dict | None = None) -> None:
        """config.updated — перезапустить будилку ТОЛЬКО если изменились настройки ушей."""
        if isinstance(cfg_override, dict):
            new = cfg_override
        else:
            try:
                from noah import config as cfgmod
                new = cfgmod.load()
            except Exception:                                 # noqa: BLE001
                return
        ears_changed = (self._sig(new) != self._sig(self._cfg))
        tts_changed = (self._tts_sig(new) != self._tts_sig(self._cfg))
        self._cfg = new
        if (ears_changed or tts_changed) and self._built:
            try:
                from noah import voice_engine as ve
                ve.ENGINE.reconfigure(new)
            except Exception as exc:                         # noqa: BLE001
                journal_log("ядро", "voice_reconfigure_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
        if not ears_changed:
            return
        with self._lock:
            running = self._wake is not None
        if not bool(self._voice_cfg().get("wake_enabled", True)):
            if running:
                self.stop_wake()
                self._send({"type": "voice.wake_state", "enabled": False})
            return
        # будилка включена: перезапускаем (так же включает и после
        # выключения — настройки вернули «вкл» в конфиге)
        if running:
            with self._lock:
                wake = self._wake
                self._wake = None
            if wake is not None:
                try:
                    wake.stop()
                except Exception:                             # noqa: BLE001
                    pass
                journal_log("ядро", "voice_wake_restart",
                            detail="настройки ушей изменились")
        self.start_wake()

    def _on_barge_in(self, text: str = "") -> None:
        """Экстренная остановка речи и ответа при голосовой команде «Стоп»."""
        try:
            from noah import voice_engine as ve
            ve.ENGINE.mouth_busy.clear()
        except Exception:
            pass
        try:
            self._send({"type": "voice.stop"})
        except Exception:
            pass
        cancel_msg = {"type": "chat.cancel"}
        try:
            if self._local_dispatch is not None:
                self._local_dispatch(cancel_msg)
            else:
                self._send(cancel_msg)
        except Exception:
            pass

    # ------------------------------------------------------------ команда
    def _on_command(self, text: str) -> None:
        """Команда от будилки — в диалог и в мозг (с каналом «voice»)."""
        text = str(text or "").strip()
        if not text:
            # имя услышано, а команда не прошла валидатор — честная фраза,
            # как у Алисы («повторите»), вместо выдумки или молчания.
            self._send({"type": "voice.speak",
                        "text": "Не расслышал — повторите, пожалуйста."})
            return
        word = str(self._voice_cfg().get("wake_word", "ной") or "ной")
        if _is_stop_command(text, wake_word=word):
            self._on_barge_in(text)
            try:
                self._send({"type": "chat.user_echo", "text": text})
                self._send({"type": "chat.status", "state": "idle", "detail": "остановлен"})
            except Exception:
                pass
            return
        try:
            self._send({"type": "chat.user_echo", "text": text})
        except Exception:                                     # noqa: BLE001
            pass
        # v0.30.7: лог для отслеживания — команда уходит в мозг?
        try:
            from noah import journal
            journal.log("голос", f"команда в мозг: «{text[:60]}»")
        except Exception:
            pass
        cmd_msg = {"type": "chat.user", "text": text, "channel": "voice"}
        try:
            # v0.38: hub не возвращает пакеты отправителю (if client is ws: continue),
            # поэтому команда от ядрового VoiceService должна идти напрямую в локальный inbox!
            if self._local_dispatch is not None:
                self._local_dispatch(cmd_msg)
            else:
                self._send(cmd_msg)
        except Exception as _e:
            try:
                from noah import journal
                journal.log("голос", f"ошибка отправки chat.user: {_e}")
            except Exception:
                pass
        self.open_followup()

    def open_followup(self) -> None:
        """«как у Алисы»: после команды — уши без имени на followup_s."""
        with self._lock:
            wake = self._wake
        if wake is not None:
            try:
                wake.open_followup()
            except Exception:                                 # noqa: BLE001
                pass

    def _on_status(self, text: str) -> None:
        extra = ""
        try:
            from noah import voice_engine as ve
            st = ve.EARS_STATS
            extra = (f" · уши: принято {st['accepted']}, "
                     f"отброшено {st['rejected']}")
        except Exception:                                     # noqa: BLE001
            pass
        self._send({"type": "voice.wake_status",
                    "text": str(text)[:200] + extra})

    def _on_partial(self, text: str) -> None:
        self._send({"type": "voice.partial", "text": str(text or "")[:200]})

    def shutdown(self) -> None:
        self.stop_wake()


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
    """Служба ядра: живёт, слушает шину и отвечает на вопросы (v0.29.6).

    Код возврата: 0 — работа завершена (закрыт лаунчером), 2 — подключиться
    к шине не удалось (нет библиотеки websockets или шина не поднялась).
    """
    from noah.bus import BusClient

    if port is None or int(port) <= 0:
        port = int(load_config().get("hub_port", 8765))

    # Шина обязана слушать ДО подключения: лаунчер поднимает хаб на долю
    # секунды раньше нас, но если шина не поднялась вовсе (например, в том
    # процессе нет библиотеки websockets) — служба честно сообщает об этом
    # и завершается, а не висит в вечных переподключениях без следа.
    listening = False
    import socket as _socket
    for _ in range(24):
        with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as _s:
            _s.settimeout(0.4)
            if _s.connect_ex(("127.0.0.1", int(port))) == 0:
                listening = True
                break
        time.sleep(0.25)
    if not listening:
        print(f"[NoahCore] Шина на порту {port} не поднялась — служба ядра "
              "завершается (см. data/boot/hub.log).")
        journal_log("ядро", "serve_no_bus",
                    detail=f"шина ws://127.0.0.1:{port} не поднялась", level="e")
        return 2

    try:
        from noah import __version__ as _NOAH_VER
        from noah import backup as _bk
        _bk_root = _bk.resolve_backup_root()
        _bk.apply_pending(_bk_root)
        _bk_cfg = load_config()
        _bk_keep = int((_bk_cfg.get("backup") or {}).get("keep", _bk.MAX_AUTO_KEEP))
        _bk.ensure_version_backup(_bk_root, _NOAH_VER, keep=_bk_keep)
    except Exception:
        pass

    core = NoahCore(int(port))
    # Авто-подхват уже установленных локальных GGUF (или оптимального диска),
    # если config всё ещё указывает на отключённую Ollama/gemma3:4b-it-qat
    try:
        from noah import firstrun as _fr_boot, modelstore as _ms_boot
        _loc_boot = ((core._config.get("brains") or {}).get("local") or {})
        if (
            _loc_boot.get("enabled", True)
            and str(_loc_boot.get("provider") or "").lower() == "ollama"
            and not _fr_boot._ollama_reachable(0.25)
        ):
            _chat_inst = [
                s for s in _ms_boot.installed_models()
                if getattr(_ms_boot.model(s.model_id), "role_hint", getattr(s, "role_hint", "main")) != "vision"
            ]
            if _chat_inst:
                _ms_boot.select(_chat_inst[0].model_id)
                core.reload_runtime_config()
    except Exception:
        pass
    # Локальная модель может запускаться без Ollama: встроенный llama.cpp сервер
    # (noah/llama_server.py) стартует автоматически в фоне, без блокировки.
    # При cloud_first (если preload_on_start не включён явно) не загружаем 10+ ГБ
    # модель в ОЗУ/VRAM на старте — запустится по первому локальному запросу.
    _llama_starting_bg = False
    _brains_boot = (core._config.get("brains") or {}) if hasattr(core, "_config") else {}
    _loc_boot_cfg = (_brains_boot.get("local") or {}) if isinstance(_brains_boot, dict) else {}
    _route_boot = str((_brains_boot.get("route_mode") if isinstance(_brains_boot, dict) else None) or "local_first").strip().lower()
    _preload_boot = _loc_boot_cfg.get("preload_on_start") if isinstance(_loc_boot_cfg, dict) else None
    if _route_boot == "cloud_first" and _preload_boot is not True:
        journal_log("ядро", "llama_server",
                    detail="route_mode=cloud_first — отложенный запуск llama.cpp до первого запроса")
    else:
        def _boot_llama_delayed() -> None:
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                time.sleep(3.0)
            try:
                from noah.llama_server import ensure_for_config as _ensure_llama
                _llama_info = _ensure_llama()
                if _llama_info.get("started"):
                    journal_log("ядро", "llama_server",
                                detail=f"llama.cpp сервер: {_llama_info.get('reason')} "
                                       f"(порт {_llama_info.get('port')})")
            except Exception as _le:
                journal_log("ядро", "llama_server_error",
                            detail=f"{type(_le).__name__}: {_le}", level="w")

        _llama_starting_bg = True
        if os.environ.get("PYTEST_CURRENT_TEST"):
            _boot_llama_delayed()
        else:
            threading.Thread(target=_boot_llama_delayed, daemon=True,
                             name="noah-llama-boot").start()
    _loc_prov = str(_loc_boot_cfg.get("provider") or "").strip().lower() if isinstance(_loc_boot_cfg, dict) else ""
    if not _llama_starting_bg and _loc_prov != "llamacpp" and getattr(core, "_router", None) is not None:
        try:
            core._router.warmup_async(delay_s=2.0)
        except Exception:
            pass
    # Фоновые службы (надзиратель, наблюдатель, контроль нагрузки) в адаптивном режиме.
    try:
        from noah.bgops import get_bgops as _get_bgops
        _bgops = _get_bgops(supervisor=getattr(core, "_supervisor", None),
                            syswatch=getattr(core, "_syswatch", None))
        _bgops.start()
        core._bgops = _bgops
    except Exception as _be:
        journal_log("ядро", "bgops_error",
                    detail=f"{type(_be).__name__}: {_be}", level="w")
    inbox: "queue.Queue[dict]" = queue.Queue()

    def _on_bus_msg(m: dict) -> None:
        core._on_bus_early(m)
        inbox.put(m)

    bus = BusClient(f"ws://127.0.0.1:{int(port)}", origin="core",
                    on_message=_on_bus_msg)

    try:
        bus.start()
        core._bus = bus
    except RuntimeError as _no_ws:
        print(f"[NoahCore] {_CORE_BUS_HINT}")
        journal_log("ядро", "serve_no_websockets", detail=str(_no_ws), level="e")
        return 2

    # v0.30.0 «Голос и уши из интерфейса»: голосовой тракт (будилка,
    # анти-эхо, follow-up) живёт в службе ядра — уши работают сразу
    # после старта и не зависят от открытой панели.
    voice = VoiceService(core._config, bus.send, local_dispatch=inbox.put)
    core.voice = voice

    label = _chat_model_label(core)
    journal_log("ядро", "serve_started",
                detail=f"служба ядра отвечает на шине ws://127.0.0.1:{port} "
                       f"(мозг: {label})")
    bus.send(_core_info_payload(core, include_profile=True))
    print(f"[NoahCore] Служба ядра на шине ws://127.0.0.1:{port} (мозг: {label})")

    # уши поднимаются С ядром, если в конфиге включена будилка
    if bool(core._config.get("voice", {}).get("wake_enabled", True)):
        journal_log("ядро", "voice_wake_autostart",
                    detail="voice.wake_enabled — поднимаю будилку")
        voice.start_wake()

    # v0.30.4: запускаем менеджер задач (системный наблюдатель, надзиратель,
    # пульс саморазвития + Stage 1 фоновый опрос мессенджеров/почты)
    if core._tasks is not None:
        try:
            if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOAH_SKIP_GATEWAY_DAEMON")):
                from noah.gateway import GatewayDaemon, get_gateway
                def _on_gateway_notice(ev: dict) -> None:
                    try:
                        bus.send({
                            "type": "notify.show",
                            "title": str(ev.get("title") or f"Канал {ev.get('channel', '')}"),
                            "text": str(ev.get("text") or ""),
                            "channel": str(ev.get("channel") or ""),
                        })
                    except Exception:
                        pass
                core._tasks.gateway_daemon = GatewayDaemon(
                    gateway=get_gateway(data_dir=app_data_dir()),
                    core=core,
                    on_notice=_on_gateway_notice,
                )
            core._tasks.start(version=core._config.get("_version", ""))
            journal_log("ядро", "tasks_started",
                        detail="менеджер задач запущен (systemwatch, "
                               "supervisor, selfdev, gateway)")
        except Exception as exc:
            journal_log("ядро", "tasks_start_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")

    # v0.30.5: запускаем Наблюдатель экрана (зрение) и подключаем к
    # действиям зрения — раньше ScreenWatcher создавался только формально,
    # но не стартовал, поэтому «что на экране?» всегда отвечало «не активировано».
    if core._screenwatcher is not None:
        try:
            from noah.actions.vision import set_watcher
            set_watcher(core._screenwatcher)
            core._screenwatcher.start()
            journal_log("ядро", "screensense_started",
                        detail=f"наблюдатель экрана запущен (каждые "
                               f"{core._screenwatcher.interval} с)")
        except Exception as exc:
            journal_log("ядро", "screensense_start_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")

    # Фоновый автоподбор и загрузка моделей под железо (если панель не перехватила)
    if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")):
        def _headless_autoprovision_check() -> None:
            time.sleep(6.0)
            try:
                from noah import firstrun as _fr
                if _fr.is_provision_running() or not _fr.needs_auto_provision():
                    return
                def _on_core_prov_done(res: dict) -> None:
                    if not (isinstance(res, dict) and res.get("skipped")):
                        try:
                            inbox.put({"type": "config.updated"})
                        except Exception:
                            pass
                _fr.auto_provision_async(on_done=_on_core_prov_done)
            except Exception as exc:
                journal_log("ядро", "autoprovision_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
        threading.Thread(
            target=_headless_autoprovision_check,
            daemon=True,
            name="noah-core-autoprovision",
        ).start()

    # Запускаем фоновый файловый индекс (Проводник) при включённой опции
    if getattr(core, "_fileindex", None) is not None and bool((core._config.get("files") or {}).get("index_enabled", True)):
        try:
            core._fileindex.start()
            journal_log("ядро", "fileindex_started",
                        detail="фоновый индекс файлов запущен")
        except Exception as exc:
            journal_log("ядро", "fileindex_start_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")

    # Stage 1 (п. 1.3): автостарт RemoteServer (локальный веб-пульт и телефон) по умолчанию
    remote_srv = None
    _rcfg = dict((core._config.get("remote") or {}))
    if bool(_rcfg.get("enabled", True)) and not (
        os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOAH_SKIP_REMOTE")
    ):
        try:
            from noah.hub import _TOKEN as _HUB_TOKEN
            from noah.remote import DEFAULT_PORT as _REM_DEF_PORT, RemoteServer
            _rport = int(_rcfg.get("port") or _REM_DEF_PORT)
            remote_srv = RemoteServer(
                port=_rport,
                bus_url=f"ws://127.0.0.1:{int(port)}",
                token=_HUB_TOKEN,
            )
            _r_msg = remote_srv.start()
            core._remote_srv = remote_srv
            journal_log("ядро", "remote_started", detail=_r_msg)
        except Exception as _re:
            journal_log("ядро", "remote_start_error",
                        detail=f"{type(_re).__name__}: {_re}", level="w")

    # Stage 1 (п. 1.1): все службы ядра живы — сбрасываем счётчик аварийных стартов
    try:
        from noah import backup as _bk
        _bk.mark_boot_healthy(_bk.resolve_backup_root())
    except Exception:
        pass

    try:
        # core.info повторяется раз в 30 секунд: панель или консоль могут
        # подключиться к шине позже службы, и объявка «ядро на связи: мозг …»
        # должна до них всё-таки дойти.
        last_announce = time.time()
        last_rem_poll = 0.0
        while True:
            message = None
            try:
                message = inbox.get(timeout=1.0)
            except queue.Empty:
                pass
            if message is not None:
                try:
                    _dispatch_bus_message(core, bus, message)
                except Exception:
                    journal_log("ядро", "serve_message_error",
                                detail="ошибка обработки сообщения службы ядра",
                                level="e")
            now = time.time()
            if now - last_rem_poll >= 1.0:
                last_rem_poll = now
                core._poll_due_reminders(bus)
            if now - last_announce >= 30.0:
                last_announce = now
                bus.send(_core_info_payload(core))
    except KeyboardInterrupt:
        pass
    finally:
        try:
            voice.shutdown()
        except Exception:
            pass
        try:
            if core._tasks is not None:
                core._tasks.stop()
        except Exception:
            pass
        try:
            if core._screenwatcher is not None:
                from noah.actions.vision import set_watcher
                set_watcher(None)
                core._screenwatcher.stop()
        except Exception:
            pass
        try:
            if remote_srv is not None:
                remote_srv.stop()
        except Exception:
            pass
        try:
            core.stop()
        except Exception:
            pass
        try:
            bus.stop()
        except Exception:
            pass
    return 0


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
