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
import copy
import queue
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Any

from noah.brains import Router
from noah.config import load as load_config
from noah.journal import log as journal_log
from noah.memory import Memory
from noah.cliplog import ClipStore
from noah.fileindex import FileIndex
from noah.web import weather_response
from noah.paths import app_data_dir
from noah.actions.vision import whats_on_screen

# v0.29.0 «Разум Ouroboros»: память, саморазвитие, модули по запросу.
# Импорт защищён: даже если Разум сломается, ядро продолжит работать.
try:
    from noah.mind import Mind
except Exception:                                       # pragma: no cover
    Mind = None                                         # type: ignore[assignment]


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


class NoahCore:
    """Основной класс ядра системы Noah."""
    
    def __init__(self, port=None):
        self._config = load_config()
        # v0.30.0: config paths.data_dir — переопределение папки данных.
        # Применяем ДО первого app_data_dir() и пересваиваем noah.DATA_DIR
        # (у потребителей from noah import DATA_DIR — увидят новую папку).
        _cfg_data = str(self._config.get("paths", {}).get("data_dir") or "").strip()
        if _cfg_data:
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
        self._memory = Memory(
            str(_mem_path),
            profile=self._profile
        )
        self._handlers: dict[str, Callable] = {}
        # v0.30.0 «Пути данных — один источник правды» (аудит п.1.4):
        # папка данных ОДНА — из noah/paths.py::app_data_dir (data/ рядом
        # с программой, иначе общая C:/ProgramData/Noah). Раньше тут была
        # несуществующая секцию config["paths"] с откатом на data/ рядом
        # с кодом — данные могли расползаться по двум папкам.
        _data_dir = app_data_dir()
        self._journal_path = _data_dir / "journal.log"
        self._cliplog_path = _data_dir / "cliplog.db"
        self._journal_file = self._journal_path
        self._router = Router()
        self._port = port

        # v0.29.0 «Разум Ouroboros»: долговременная память, саморазвитие,
        # модули по запросу. Данные Разума — в data/mind/ (как в
        # noah/mind/memory.py: «Хранилище: SQLite data/mind/memory.db»).
        # v0.30.0: раньше передавался data/ разом с журналом, и базы
        # Разума (notes/note_versions/reflections) делили файл с памятью
        # диалогов (messages) — теперь Разум в своей подпапке.
        self._mind = None
        if Mind is not None \
                and bool(self._config.get("mind", {}).get("enabled", True)):
            try:
                _migrate_mind_db(app_data_dir())
                self._mind = Mind(
                    data_dir=app_data_dir() / "mind",
                    profile=self._profile,
                    cfg=self._config,
                )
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
            self._action_execute = _action_execute
            self._tools_schema = _tools_schema_fn()
        except Exception as exc:
            journal_log("ядро", "actions_registry_error",
                        detail=f"{type(exc).__name__}: {exc}", level="e")

    def start(self, bind_address: str = "127.0.0.1", socket_path: str | None = None) -> None:
        """Запустить ядро системы Noah и подготовить к работе.
        
        Аргументы:
            bind_address: IP-адрес для вебсокета (по умолчанию 127.0.0.1)
            socket_path: путь к файловому сокету WebSocket (опционально)
        """
        import os
        
        if self._port is None:
            from noah.config import load as load_config
            cfg = load_config()
            self._port = cfg.get("websocket", {}).get("port", 8765)
        
        # Подготовка пути к сокету, если указан
        if socket_path:
            os.makedirs(os.path.dirname(socket_path), exist_ok=True)
        
        print(f"[NoahCore] Ядро Noah запущено. Порт: {self._port}")
        print(f"[NoahCore] Путь к WebSocket: ws://{bind_address}:{self._port}")
    
    def stop(self) -> None:
        """Остановить ядро Noah."""
        import os
        journal_file = app_data_dir() / "journal.log"
        if self._mind is not None:
            try:
                self._mind.close()
            except Exception:
                pass
            self._mind = None
        if self._journal_file:
            journal_log("ядро", "core_stopped")
        print("[NoahCore] Ядро Noah остановлено.")
    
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
        if active_name in profiles.get("data", {}):
            user_data = profiles["data"][active_name]
            name = str(user_data.get("user_name", "") or "").strip()
            return f"{name}_{active_name}" if name else active_name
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
    
    def _do_chat(self, messages: list[dict]) -> str | dict:
        """Вызов к мозгу через Router.chat().

        v0.29.8 «Руки подключены»: мозгу передаются СХЕМЫ ДЕЙСТВИЙ (tools)
        — раньше передавался tools=None, и модель физически не могла вызвать
        ни напоминание, ни поиск, ни открытие программы. Если модель вернула
        вызовы действий, они исполняются реестром noah.actions и результат
        уходит модели обратно (до 3 кругов). Действия с риском «confirm»
        из чата НЕ исполняются молча: модель получает просьбу подтвердить,
        хозяин решает сам (безопасность Фазы 2 сохранена).
        """
        try:
            tools = self._tools_schema or None
            response = self._router.chat(
                messages=messages,
                tools=tools,
                role="main",
                on_delta=None
            )
            text_response = response[0]
            tcs = response[1] if len(response) > 1 else []

            # исполнение действий, которые вызвал мозг (максимум 3 круга)
            rounds = 0
            while tcs and self._action_execute is not None and rounds < 3:
                rounds += 1
                tool_results = []
                for tc in tcs:
                    name = str(tc.get("name") or "")
                    args = tc.get("args") or {}
                    if not name:
                        continue
                    try:
                        from noah.actions import REGISTRY
                        act = REGISTRY.get(name)
                        risk = act.risk_for(args) if act is not None else "safe"
                    except Exception:
                        risk = "safe"
                    if risk == "confirm":
                        out = (f"Действие «{name}» требует подтверждения хозяина. "
                               "Не выполняй его молча: спроси разрешение и "
                               "дождись согласия человека.")
                        journal_log("ядро", "tool_confirm_needed", detail=name)
                    else:
                        out = str(self._action_execute(name, args))
                        journal_log("ядро", "tool_call", detail=name)
                    tool_results.append({
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or "call_0"),
                        "content": out,
                    })
                if not tool_results:
                    break
                messages = messages + [
                    {"role": "assistant", "content": text_response,
                     "tool_calls": tcs},
                ] + tool_results
                response = self._router.chat(
                    messages=messages,
                    tools=tools,
                    role="main",
                    on_delta=None
                )
                text_response = response[0]
                tcs = response[1] if len(response) > 1 else []

            if tcs:
                # модель три круга настаивала на вызове — не молчим: честно
                # сообщаем, что действие требует подтверждения хозяина
                names = ", ".join(sorted({str(tc.get("name") or "?") for tc in tcs if tc.get("name")}))
                if names:
                    text_response = ((text_response or "").strip()
                                     + ("\n" if (text_response or "").strip() else "")
                                     + f"[Ной] Не выполнил действие(я): {names} — требуется подтверждение хозяина.")

            return {"role": "assistant", "content": text_response}
        except Exception as exc:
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
            elif any(k in _low for k in ("connection", "refused", "отказано",
                                         "max retries", "timed out", "timeout",
                                         "11434", "failed to establish")):
                hint = ("\n\nПохоже, локальный мозг (Ollama) не запущен. "
                        "Откройте программу Ollama и проверьте модель командой "
                        "`ollama list` (нужна qwen3.5:9b), затем задайте вопрос снова.")
            return {"role": "assistant", "content": f"[ОШИБКА] {error_msg[:500]}{hint}"}
    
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
        msg_type = message.get("type", "")
        content = message.get("content", "")
        
        try:
            # Дефолтное значение для обработки ответа
            result = ""
            if msg_type == "chat":
                # v0.29.0: быстрые пути Разума — до мозга (как арифметика).
                # «запомни …», «что ты помнишь», «проверь себя», «включи
                # саморазвитие», «запусти модуль …» отвечают мгновенно и
                # локально, мозг не тратится.
                mind_reply = self._mind_preprocess(str(content or ""))
                if mind_reply:
                    result = {"role": "assistant", "content": mind_reply}
                    self._memory.add("user", content)
                    self._memory.add("assistant", mind_reply, brain="mind")
                else:
                    raw_msgs = self._memory.context(limit=self._config["memory"]["context_messages"])
                    # v0.29.8: история уходит мозгу В ХРОНОЛОГИЧЕСКОМ ПОРЯДКЕ
                    # (старое→новое), новый вопрос — ПОСЛЕДНИМ сообщением.
                    # Раньше history разворачивалась (reversed) и новый вопрос
                    # стоял ПЕРВЫМ: модель видела диалог задом наперёд и путалась
                    # в контексте («о чём мы говорили?»).
                    history = [
                        {"role": m["role"], "content": m["content"]}
                        for m in raw_msgs
                    ][-self._config["memory"]["context_messages"] - 1:]
                    chat_msgs = history + [{"role": "user", "content": content}]
                    # v0.29.0: долговременные факты о хозяине — в контекст,
                    # чтобы мозг помнил то, что Ной запомнил раньше.
                    kn = self._mind_context(str(content or ""))
                    if kn:
                        chat_msgs.insert(0, {"role": "system", "content": kn})
                    
                    response = self._do_chat(chat_msgs)
                    
                    if isinstance(response, str):
                        response = {"role": "assistant", "content": response}
                    
                    result = response
                    self._memory.add("user", content)
                    self._memory.add("assistant", response.get("content", ""), 
                                   brain="main")
            
            elif msg_type == "mind" and isinstance(content, dict):
                # v0.29.0: прямые команды Разума от интерфейса/шины:
                # {type: "mind", content: {action: "digest" | "ideas" | ...}}
                if self._mind is None:
                    result = {"status": "error", "message": "Разум недоступен"}
                else:
                    try:
                        result = self._mind.mind_action(
                            str(content.get("action", "status")),
                            **{k: v for k, v in content.items() if k != "action"})
                    except Exception as exc:
                        result = {"status": "error", "message": str(exc)[:300]}
                
                self._memory.add("mind_call",
                                 f"{content.get('action', 'status')}({content.get('id', '')})",
                                 brain="mind")
            
            elif msg_type == "tool" and isinstance(content, dict):
                tool_name = content.get("name", "")
                tool_args = content.get("arguments", {})
                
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
                
                self._memory.add(
                    "tool_call",
                    f"{tool_name}(arguments={tool_args})",
                    brain="main"
                )
                self._memory.add("tool_response", str(result), brain="main")
            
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
                        from pathlib import Path as P
                        db_path = str(app_data_dir())
                        idx = FileIndex(P(db_path) / "fileindex.db")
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
            
            else:
                result = {"role": "assistant", 
                         "content": f"Тип сообщения не поддерживается: {msg_type}"}
            
            response = result if isinstance(result, dict) else {"status": "unknown"}
            response_text = response.get("content", str(result)) if isinstance(response, dict) else str(result)
            self._memory.add(
                "response",
                response_text,
                brain="main"
            )
            return result

        except Exception as exc:
            error_msg = f"Ошибка ядра при обработке: {type(exc).__name__}: {exc}"
            if self._journal_file:
                journal_log("ядро", "handle_message_error", detail=error_msg, level="e")
            result = {"role": "assistant", 
                      "content": f"[ОШИБКА] Не удалось обработать сообщение: {str(exc)[:500]}"}
            
            self._memory.add("user", message.get("content", ""))
            self._memory.add("assistant", result["content"], brain="main")
            return result
    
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
        self._router = Router()
    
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

    def __init__(self, cfg: dict, send) -> None:
        self._cfg = cfg
        self._send = send
        self._wake = None           # WakeListener
        self._lock = threading.Lock()
        self._busy = False          # старт ушей в фоне — не блокировать цикл
        self._want = False         # чего хочет хозяин (вкл/выкл) — на случай
                                   # быстрой отмены в ходе открытия микрофона
        self._built = False        # движок речи собран в этом процессе

    # ------------------------------------------------------------ настройки
    @staticmethod
    def _sig(cfg: dict) -> tuple:
        """Фирменный хэш настроек ушей — перезапуск только при изменениях."""
        v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
        ui = cfg.get("ui", {}) if isinstance(cfg.get("ui"), dict) else {}
        keys = ("wake_enabled", "wake_word", "silence_finish_s", "max_record_s",
                "followup_s", "min_command_chars", "min_voice_rms",
                "vad_noise_factor", "stt_model", "stt_device", "stt_gigaam",
                "stt_fallback")
        sig = tuple((k, str(v.get(k))) for k in keys)
        sig += (str(ui.get("audio_input_device")),
                str(ui.get("audio_input_device_name")))
        return sig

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
                    cfg=self._cfg)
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

    def on_config_updated(self) -> None:
        """config.updated — перезапустить будилку, если изменились
        её настройки или выбранный микрофон."""
        try:
            from noah import config as cfgmod
            new = cfgmod.load()
        except Exception:                                     # noqa: BLE001
            return
        if self._sig(new) == self._sig(self._cfg):
            self._cfg = new
            return
        self._cfg = new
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
        try:
            self._send({"type": "chat.user_echo", "text": text})
        except Exception:                                     # noqa: BLE001
            pass
        self._send({"type": "chat.user", "text": text, "channel": "voice"})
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

# Типы сообщений, которые служба ядра обрабатывает. Всё прочее (эхо наших
# ответов chat.assistant, core.result, служебные сообщения шины) — молча
# игнорируется: иначе ответ, вернувшийся от шины обратно, обрабатывался бы
# как новый вопрос, и служба зациклилась бы сама на себе.
_KNOWN_TYPES = frozenset((
    "chat.user", "chat", "chat.new_session",
    "mind", "tool", "vision", "file", "clipboard",
    # v0.30.0 «Голос и уши из интерфейса»: голосовой тракт управляется
    # из панели — ядро слушает эти сообщения (см. VoiceService).
    "voice.wake_toggle", "voice.mouth_start", "voice.mouth_end",
    "config.updated",
))


def _chat_model_label(core: "NoahCore") -> str:
    """Имя модели, которая реально отвечает в чате (для core.info)."""
    try:
        info = core._router.info()
        return str(info.get("chat_model") or info.get("local_model") or "?")
    except Exception:
        return "?"


def _process_bus_message(core: "NoahCore", bus, message: dict) -> None:
    """Один шаг службы: сообщение из шины -> обработка -> ответ в шину.

    Протокол — тот же, на котором сидят панель и консоль (noah/console.py):
      вопрос   {type: "chat.user", text: …}   и старое  {type: "chat", content: …}
      статусы  {type: "chat.status", state: "thinking", detail: …}
      ответ    {type: "chat.assistant", text: …}
      объявка  {type: "core.info", local_model: …}
    Прочие известные типы (mind/tool/vision/file/clipboard) обрабатываются
    ядром как раньше, результат уходит в шину как core.result.
    """
    msg_type = str(message.get("type", ""))
    if msg_type not in _KNOWN_TYPES:
        return
    # защита от собственного эха (шина развешивает сообщения всем клиентам)
    if str(message.get("origin", "")) == "core":
        return

    # ---- v0.30.0: голосовой тракт из интерфейса (см. VoiceService) ----
    if msg_type == "voice.wake_toggle":
        core.voice.on_wake_toggle(bool(message.get("enabled")))
        return
    if msg_type in ("voice.mouth_start", "voice.mouth_end"):
        core.voice.on_mouth_state(msg_type == "voice.mouth_start")
        return
    if msg_type == "config.updated":
        core.voice.on_config_updated()
        return

    if msg_type in ("chat.user", "chat"):
        text = str(message.get("text", message.get("content", "")) or "").strip()
        if not text:
            return
        bus.send({"type": "chat.status", "state": "thinking",
                  "detail": "спрашиваю локальный мозг…"})
        result = core.handle_message({"type": "chat", "content": text})
        if isinstance(result, dict):
            answer = result.get("content", "")
        else:
            answer = "" if result is None else str(result)
        # v0.30.0: канал «voice» проходит через ядро — панель озвучивает
        # ответы на голосовые вопросы (рот в процессе панели).
        bus.send({"type": "chat.assistant", "text": str(answer), "brain": "main",
                  "channel": message.get("channel")})
        return

    if msg_type == "chat.new_session":
        try:
            core._memory.new_session()
        except Exception:
            pass
        bus.send({"type": "chat.status", "state": "idle",
                  "detail": "новый диалог начат"})
        return

    # mind / tool / vision / file / clipboard — прежняя обработка ядра
    result = core.handle_message(message)
    if isinstance(result, dict):
        bus.send({"type": "core.result", "request_type": msg_type,
                  "result": result})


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

    core = NoahCore(int(port))
    inbox: "queue.Queue[dict]" = queue.Queue()
    bus = BusClient(f"ws://127.0.0.1:{int(port)}", origin="core",
                    on_message=inbox.put)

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
    voice = VoiceService(core._config, bus.send)
    core.voice = voice

    label = _chat_model_label(core)
    journal_log("ядро", "serve_started",
                detail=f"служба ядра отвечает на шине ws://127.0.0.1:{port} "
                       f"(мозг: {label})")
    bus.send({"type": "core.info", "local_model": label})
    print(f"[NoahCore] Служба ядра на шине ws://127.0.0.1:{port} (мозг: {label})")

    # уши поднимаются С ядром, если в конфиге включена будилка
    if bool(core._config.get("voice", {}).get("wake_enabled", True)):
        journal_log("ядро", "voice_wake_autostart",
                    detail="voice.wake_enabled — поднимаю будилку")
        voice.start_wake()

    try:
        # core.info повторяется раз в 30 секунд: панель или консоль могут
        # подключиться к шине позже службы, и объявка «ядро на связи: мозг …»
        # должна до них всё-таки дойти.
        last_announce = time.time()
        while True:
            message = None
            try:
                message = inbox.get(timeout=1.0)
            except queue.Empty:
                pass
            if message is not None:
                try:
                    _process_bus_message(core, bus, message)
                except Exception:
                    journal_log("ядро", "serve_message_error",
                                detail="ошибка обработки сообщения службы ядра",
                                level="e")
            if time.time() - last_announce >= 30.0:
                last_announce = time.time()
                bus.send({"type": "core.info",
                          "local_model": _chat_model_label(core)})
    except KeyboardInterrupt:
        pass
    finally:
        try:
            voice.shutdown()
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
