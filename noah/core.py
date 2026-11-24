"""Ядро системы Noah: обработка сообщений, роутинг действий, работа с памятью."""
import copy
import sqlite3
import threading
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
from noah.actions.vision import whats_on_screen

# v0.29.0 «Разум Ouroboros»: память, саморазвитие, модули по запросу.
# Импорт защищён: даже если Разум сломается, ядро продолжит работать.
try:
    from noah.mind import Mind
except Exception:                                       # pragma: no cover
    Mind = None                                         # type: ignore[assignment]


class NoahCore:
    """Основной класс ядра системы Noah."""
    
    def __init__(self, port=None):
        self._config = load_config()
        self._profile = self._get_active_profile()
        self._memory = Memory(
            str(self._config["memory"]["db_path"]),
            profile=self._profile
        )
        self._handlers: dict[str, Callable] = {}
        self._journal_path = (Path(self._config.get("paths", {}).get("data") or 
                                  Path(__file__).resolve().parent.parent / "data") / "journal.log")
        self._cliplog_path = (Path(self._config.get("paths", {}).get("data") or
                                    Path(__file__).resolve().parent.parent / "data") / "cliplog.db")
        self._journal_file = self._journal_path
        self._router = Router()
        self._port = port

        # v0.29.0 «Разум Ouroboros»: долговременная память, саморазвитие,
        # модули по запросу. Данные — рядом с журналом ядра (та же папка
        # data/, как у journal.log/cliplog.db); шину (п.1.3) не трогаем.
        self._mind = None
        if Mind is not None \
                and bool(self._config.get("mind", {}).get("enabled", True)):
            try:
                self._mind = Mind(
                    data_dir=self._journal_path.parent,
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
        journal_file = Path(__file__).resolve().parent.parent / "data" / "journal.log"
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
        """Получить активный профиль пользователя."""
        profiles = self._config.get("profiles", {})
        active_name = str(profiles.get("active", "default"))
        if active_name in profiles.get("data", {}):
            user_data = profiles["data"][active_name]
            return f"{user_data.get('user_name', '')}_{active_name}" or active_name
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
        """Вызов к мозгу через Router.chat()."""
        try:
            response = self._router.chat(
                messages=messages,
                tools=None,
                role="main",
                on_delta=None
            )
            text_response = response[0]
            return {"role": "assistant", "content": text_response}
        except Exception as exc:
            error_msg = f"Ошибка ядра при обращении к мозгу: {type(exc).__name__}: {exc}"
            if self._journal_file:
                journal_log("ядро", "error_router_chat", detail=error_msg, level="e")
            return {"role": "assistant", "content": f"[ОШИБКА] {error_msg[:500]}"}
    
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

    def handle_message(self, message: dict) -> None:
        """Обработка входящих сообщений от шины."""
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
                    chat_msgs = [{"role": "user", "content": content}] + [
                        {"role": m["role"], "content": m["content"]}
                        for m in reversed(raw_msgs)
                    ][:self._config["memory"]["context_messages"]]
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
                        db_path = self._config.get("paths", {}).get("data") or str(Path(__file__).resolve().parent.parent / "data")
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
            
        except Exception as exc:
            error_msg = f"Ошибка ядра при обработке: {type(exc).__name__}: {exc}"
            if self._journal_file:
                journal_log("ядро", "handle_message_error", detail=error_msg, level="e")
            result = {"role": "assistant", 
                      "content": f"[ОШИБКА] Не удалось обработать сообщение: {str(exc)[:500]}"}
            
            self._memory.add("user", message.get("content", ""))
            self._memory.add("assistant", result["content"], brain="main")
    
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


def main():
    """Тестирование ядра."""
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


if __name__ == "__main__":
    main()
