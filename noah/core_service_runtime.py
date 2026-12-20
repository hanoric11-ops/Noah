"""Lifecycle adapters for in-process and headless Noah core services."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def start_core_service(
    core: Any,
    bind_address: str = "127.0.0.1",
    socket_path: str | None = None,
    *,
    journal_log_fn: Callable[..., Any],
    core_bus_hint: str,
) -> None:
    """Connect an in-process NoahCore instance to the bus and start its loop."""
    self = core
    import os
    import threading as _threading

    if self._port is None:
        from noah.config import load as load_config
        cfg = load_config()
        self._port = cfg.get("websocket", {}).get("port", 8765)

    if socket_path:
        os.makedirs(os.path.dirname(socket_path), exist_ok=True)

    print(f"[NoahCore] Ядро Noah запущено. Порт: {self._port}")
    print(f"[NoahCore] Путь к WebSocket: ws://{bind_address}:{self._port}")

    if getattr(self, "_bus", None) is None:
        try:
            from noah.bus import BusClient
            import queue as _queue

            inbox: "_queue.Queue[dict]" = _queue.Queue()

            def _on_msg(message: dict) -> None:
                self._on_bus_early(message)
                inbox.put(message)

            bus = BusClient(
                f"ws://{bind_address}:{self._port}",
                origin="core",
                on_message=_on_msg,
            )
            bus.start()
            self._bus = bus
            self._inbox = inbox
            self._serve_thread = _threading.Thread(
                target=self._serve_loop,
                daemon=True,
                name="noah-core-serve",
            )
            self._serve_thread.start()
            journal_log_fn(
                "ядро",
                "start_bus_connected",
                detail=f"ядро подключилось к шине ws://{bind_address}:{self._port}",
            )
            print(f"[NoahCore] Подключено к шине ws://{bind_address}:{self._port}")
        except RuntimeError as no_websockets:
            journal_log_fn(
                "ядро",
                "start_no_websockets",
                detail=str(no_websockets),
                level="e",
            )
            print(f"[NoahCore] {core_bus_hint}")
        except Exception as exc:
            journal_log_fn(
                "ядро",
                "start_bus_error",
                detail=f"{type(exc).__name__}: {exc}",
                level="e",
            )
            print(f"[NoahCore] Ошибка подключения к шине: {exc}")


def run_core_service_loop(
    core: Any,
    *,
    journal_log_fn: Callable[..., Any],
    dispatch_bus_message: Callable[..., Any],
    core_info_payload: Callable[..., Any],
) -> None:
    """Run the in-process bus loop until the core is stopped."""
    self = core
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
                    dispatch_bus_message(self, bus, message)
                except Exception:
                    journal_log_fn(
                        "ядро",
                        "serve_message_error",
                        detail="ошибка обработки сообщения ядра",
                        level="e",
                    )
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
                    bus.send(core_info_payload(self))
                except Exception:
                    pass
    except Exception:
        pass


def serve_forever(
    port: int | None,
    *,
    core_factory: Callable[[int], Any],
    voice_service_factory: Callable[..., Any],
    load_config_fn: Callable[..., Any],
    journal_log_fn: Callable[..., Any],
    app_data_dir: Callable[..., Any],
    chat_model_label: Callable[..., Any],
    core_info_payload: Callable[..., Any],
    dispatch_bus_message: Callable[..., Any],
    core_bus_hint: str,
    os_module: Any,
    queue_module: Any,
    time_module: Any,
    threading_module: Any,
) -> int:
    """Start the service, connect it to the bus, and own its service loop.

    Runtime dependencies are passed as ports so ``noah.core`` can preserve its
    historical monkeypatch seams without creating an import back-edge.
    """
    NoahCore = core_factory
    VoiceService = voice_service_factory
    load_config = load_config_fn
    journal_log = journal_log_fn
    _chat_model_label = chat_model_label
    _core_info_payload = core_info_payload
    _dispatch_bus_message = dispatch_bus_message
    _CORE_BUS_HINT = core_bus_hint
    os = os_module
    queue = queue_module
    time = time_module
    threading = threading_module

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
                from noah.brains.llamacpp import LlamaCppProvider

                router = getattr(core, "_router", None)
                provider = getattr(router, "local", None)
                _llama_info = _ensure_llama()
                models = _llama_info.get("discovered_models")
                if (models and isinstance(provider, LlamaCppProvider)
                        and router is getattr(core, "_router", None)):
                    provider.base_url = _llama_info["base_url"]
                    if provider.model not in models:
                        provider.model = models[0] if len(models) == 1 else "auto"
                    provider._resolved_model = None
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
        try:
            km = getattr(core, "_kernel_manager", None)
            if km is not None:
                km.register_component("bus", bus, kind="component", process_isolated=False,
                                      entrypoint="noah.bus:BusClient", protocol="ws-bus")
        except Exception:
            pass
    except RuntimeError as _no_ws:
        print(f"[NoahCore] {_CORE_BUS_HINT}")
        journal_log("ядро", "serve_no_websockets", detail=str(_no_ws), level="e")
        return 2

    # v0.30.0 «Голос и уши из интерфейса»: голосовой тракт (будилка,
    # анти-эхо, follow-up) живёт в службе ядра — уши работают сразу
    # после старта и не зависят от открытой панели.
    voice = VoiceService(core._config, bus.send, local_dispatch=inbox.put)
    core.voice = voice
    try:
        km = getattr(core, "_kernel_manager", None)
        if km is not None:
            from noah.cores.adapters import ReadOnlyHandleAdapter
            km.register_adapter(ReadOnlyHandleAdapter(
                "voice", voice, kind="voice", process_isolated=False,
                entrypoint="noah.core_voice_runtime:VoiceService", protocol="internal",
            ))
    except Exception:
        pass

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
                try:
                    km = getattr(core, "_kernel_manager", None)
                    if km is not None:
                        km.register("gateway", core._tasks.gateway_daemon, kind="gateway", process_isolated=False,
                                    entrypoint="noah.gateway:GatewayDaemon", protocol="internal")
                except Exception:
                    pass
            core._tasks.start(version=core._config.get("_version", ""))
            try:
                km = getattr(core, "_kernel_manager", None)
                if km is not None:
                    km.register_component("tasks", core._tasks, kind="component", process_isolated=False,
                                          entrypoint="noah.tasks:TaskManager", protocol="internal")
            except Exception:
                pass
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
            try:
                km = getattr(core, "_kernel_manager", None)
                if km is not None:
                    km.register_component("screenwatcher", core._screenwatcher, kind="component", process_isolated=False,
                                          entrypoint="noah.vision:ScreenWatcher", protocol="internal")
            except Exception:
                pass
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
            if remote_srv.listening:
                core._remote_srv = remote_srv
                journal_log("ядро", "remote_started", detail=_r_msg)
            else:
                journal_log("ядро", "remote_start_error", detail=_r_msg, level="w")
                remote_srv = None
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
