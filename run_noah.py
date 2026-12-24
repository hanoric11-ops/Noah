"""Лаунчер Ной: запускает шину, ядро и интерфейс одним кликом.

  python run_noah.py              — графический режим (панель + аватар)
  python run_noah.py --hidden     — скрытый старт (трей + аватар, панель спрятана)
  python run_noah.py --console    — консольный режим

В собранном .exe (PyInstaller) всё работает в одном процессе:
шина — фоновым потоком, ядро — в потоках, интерфейс — в главном.
Голос (v0.20.0+) — свой тракт: рот — Пайпер (процессор), уши —
faster-whisper/GigaAM; всё качается ОДИН раз через noah/dlman.py в общую
папку данных (data_root()/speech, см. noah/paths.py) и прогресс каждой
загрузки виден полосой в панели — никаких подпроцессов самого себя и pip:
pip-элиминация (директива хозяина) — ни один вызов pip в программе
не остался, легаси-цепочка «рантайм-Python → pip из колеса» удалена
целиком (отчёт хозяина 29.10: «рантайм не подготовился», код 126).

v0.9.17 «Чёрный ящик»: весь запуск пишется в журнал noah/journal.py
(data/journal.log + эхо в терминал); ЛЮБОЕ необработанное исключение →
журнал + отчёт data/crash/crash_ГГГГММДД_ЧЧММСС.log; фатальный сбой
запуска → окно на экране: что сломалось и ГДЕ отчёт — хозяин присылает
файл, и причина становится видна.

v0.29.4 «Последняя линия» (урок 25.11): если сломан сам ПАКЕТ noah
(недокачанное обновление — например, journal.py с неэкранированными
путями Windows), лаунчер раньше умирал голым трейсбеком, и хозяин
видел только «ошибка при запуска… интерфейс не запускается». Теперь
импорт пакета обёрнут: при любой ошибке импорта пишется САМОСТОЯТЕЛЬНЫЙ
отчёт data/crash/ (обычным Питоном, без пакета noah), показывается окно
с путём к отчёту и печатается понятная подсказка «обновите копию».
Сломанный запуск больше не бывает молчаливым.

v0.29.6 «Ядро отвечает на шине»: в режиме исходников ядро больше не
одноразовый тестовый скрипт — `python -m noah.core` теперь живая служба,
которая слушает шину и отвечает на вопросы (см. noah/core.py). Плюс дети
лаунчера перестали умирать молча: вывод шины и ядра пишется в
data/boot/hub.log и data/boot/core.log, после старта проверяется,
жив ли ребёнок и слушает ли шина свой порт; если ребёнок упал — пишется
отчёт data/crash/crash_*.log с хвостом его лога, строка-след в
data/boot_log.txt, печатается подсказка и показывается окно.

v0.36.6 «Устаревший lock»: сбой хозяина 02.12 — запуск отказывался с
окном «Ной уже запущен (PID 11696)», хотя Ной никто не запускал: прошлый
запуск завершился аварийно и оставил data/noah.lock, а проверка слепо
верила файлу. Теперь лаунчер проверяет, жив ли владелец lock (Windows:
OpenProcess + GetExitCodeProcess, POSIX: os.kill(pid, 0)); мёртв —
устаревший lock снимается, и Ной стартует. Живой владелец по-прежнему
честно блокирует второй запуск — но в окне объясняется, что делать,
включая случай фонового тестового запуска из python. Заодно сообщение
«runtime не совпадает с манифестом» разделено: отсутствующие файлы
(обычно антивирус/чистка диска) — подсказка Noah_FixPython.bat,
изменённые — прежнее предупреждение о возможной атаке.
"""
import argparse
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path as _Path
from traceback import format_exc as _format_exc

# v0.23.0: при запуске «runtime\python.exe run_noah.py» из другого каталога
# (ярлык установщика) папка сценария обязана быть в sys.path ДО импорта noah
sys.path.insert(0, str(_Path(__file__).resolve().parent))


def _bootstrap_report(exc: BaseException) -> None:
    """v0.29.4: отчёт о сбое ЗАПУСКА, когда сам пакет noah не импортируется.

    Работает обычным Питоном, БЕЗ пакета noah (тот как раз сломан):
    пишет data/crash/crash_*.log рядом с этим файлом, печатает трейсбек
    и на Windows показывает окно с путём к отчёту — как fatal_and_report,
    только раньше и независимее.
    """
    try:
        root = _Path(__file__).resolve().parent
        d = root / "data" / "crash"
        d.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        p = d / f"crash_{stamp}.log"
        py = (f"{sys.version_info.major}.{sys.version_info.minor}."
              f"{sys.version_info.micro}")
        blocks = [
            "ОТЧЁТ О СБОЕ ЗАПУСКА НОЙ (пакет noah не импортировался)",
            "=" * 62,
            f"Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Python: {py}    Режим: исходники (bat)",
            f"Папка запуска: {root}",
            "",
            "ЧТО ЭТО ЗНАЧИТ:",
            "пакет noah/ рядом с лаунчером сломан или обновлён не полностью",
            "(часть файлов от старой версии, часть от новой). Так бывает,",
            "если обновление скопировалось поверх с пропусками или git pull",
            "прервался на середине.",
            "",
            "ЧТО ДЕЛАТЬ:",
            "  1) Обновить копию целиком: git pull, или скачать свежий ZIP",
            "     (Code - Download ZIP) и распаковать ПОВЕРХ с заменой файлов.",
            "  2) Запустить Noah_GUI.bat снова.",
            "  3) Если не поможет — прислать этот файл в чат Ной.",
            "",
            "── ТЕХНИЧЕСКИЕ ДЕТАЛИ ──",
            _format_exc().rstrip(),
        ]
        p.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    except Exception:
        p = None  # даже диск не пишет — остаётся только печать
    try:
        print("=" * 62)
        print("НОЙ НЕ СТАРТУЕТ: пакет noah импортировался с ошибкой.")
        print(f"Причина: {type(exc).__name__}: {exc}")
        if p is not None:
            print(f"Отчёт о сбое: {p}")
            print("Пришлите этот файл в чат — по нему видна точная причина.")
        print("Чаще всего лечится обновлением копии (git pull / свежий ZIP")
        print("с заменой файлов) и повторным запуском Noah_GUI.bat.")
        print("=" * 62)
    except Exception:
        pass
    try:
        if sys.platform == "win32" and not (
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("CI")
            or os.environ.get("NOAH_NO_POPUP")
            or "pytest" in sys.modules
        ):
            import ctypes  # noqa: PLC0415
            text = ("Ной не стартует: пакет noah повреждён или обновлён "
                    "не полностью.\n\n"
                    f"Причина: {type(exc).__name__}: {exc}\n\n"
                    + (f"Отчёт о сбое:\n{p}\n\n" if p is not None else "")
                    + "Лечение: обновить копию (git pull или свежий ZIP "
                    "с заменой файлов) и запустить Noah_GUI.bat снова.")
            ctypes.windll.user32.MessageBoxW(0, text,
                                             "Ной — сбой запуска", 0x10)
    except Exception:
        pass


try:
    from noah import BASE_DIR
    from noah import __version__ as _NOAH_VERSION
    from noah import config as cfgmod
    from noah import journal
except Exception as _boot_exc:  # noqa: BLE001 — последняя линия запуска
    _bootstrap_report(_boot_exc)
    raise SystemExit(3)


def _is_packaged() -> bool:
    """v0.13.0 «Настоящий установщик»: Ной, установленный установщиком,
    несёт СВОЙ Python в папке runtime рядом с кодом — такой запуск
    приравнивается к exe: один процесс, окно отчёта при фатальном сбое,
    никаких дочерних python-процессов и консолей."""
    return (BASE_DIR / "runtime" / "python.exe").is_file()


def _spawn(args: list[str], log_name: str | None = None) -> subprocess.Popen:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    # Дети (шина, ядро) всегда стартуют ИЗ КОРНЯ ПРОЕКТА и с корнем проекта
    # в PYTHONPATH: их работа не зависит от того, откуда вызван лаунчер
    # (ярлык, другая рабочая папка) — раньше «-m noah.hub» искал пакет
    # относительно случайной текущей папки, и запуск рассыпался.
    env = dict(os.environ)
    if env.get("PYTHONPATH"):
        env["PYTHONPATH"] = str(BASE_DIR) + os.pathsep + env["PYTHONPATH"]
    else:
        env["PYTHONPATH"] = str(BASE_DIR)
    kwargs["cwd"] = str(BASE_DIR)
    kwargs["env"] = env
    # v0.29.6: вывод детей — в файл data/boot/<имя>.log. Раньше всё, что
    # ребёнок печатал (включая трейсбек последнего вздоха), пропадало в
    # несуществующую консоль CREATE_NO_WINDOW, и смерть шины/ядра была
    # немой: панель открывалась, а ответы не приходили — без единого следа.
    # Теперь трейсбек ребёнка остаётся на диске и попадает в отчёт о сбое.
    f = None
    if log_name:
        try:
            boot_dir = BASE_DIR / "data" / "boot"
            boot_dir.mkdir(parents=True, exist_ok=True)
            f = open(boot_dir / log_name, "a", encoding="utf-8",
                     errors="replace")
            f.write(f"\n===== {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} "
                    f"запуск {' '.join(args)} =====\n")
            f.flush()
            kwargs["stdout"] = f
            kwargs["stderr"] = f
        except Exception:
            f = None
    try:
        return subprocess.Popen([sys.executable] + args, **kwargs)
    finally:
        if f is not None:
            try:
                f.close()  # ребёнок уже получил свой дескриптор
            except Exception:
                pass


def _child_failed_report(kind: str, log_name: str) -> None:
    """v0.29.6: ребёнок лаунчера умер при старте — отчёт вместо тишины.

    Пишет data/crash/crash_*.log с хвостом лога ребёнка (data/boot/<log>),
    строку-след в data/boot_log.txt (файл загрузочного следа Noah_GUI.bat),
    печатает суть в окно запуска и на Windows показывает окно с путём к
    отчёту — сбой части Ной больше не молчит.
    """
    tail = ""
    try:
        p = BASE_DIR / "data" / "boot" / log_name
        if p.exists():
            tail = p.read_text(encoding="utf-8", errors="replace")[-1500:]
    except Exception:
        tail = ""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = None
    try:
        d = BASE_DIR / "data" / "crash"
        d.mkdir(parents=True, exist_ok=True)
        report_path = d / f"crash_{stamp}.log"
        blocks = [
            "ОТЧЁТ: ЧАСТЬ НОЙ НЕ СМОГЛА ЗАПУСТИТЬСЯ",
            "=" * 62,
            f"Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Что не запустилось: {kind}",
            f"Папка проекта: {BASE_DIR}",
            f"Лог ребёнка: data/boot/{log_name}",
            "",
            "ЧТО ДЕЛАТЬ:",
            "  1) Запустить Noah_FixPython.bat — он проверит и поставит",
            "     недостающие библиотеки (websockets, requests).",
            "  2) Запустить Noah_GUI.bat снова.",
            "  3) Если не поможет — прислать этот файл в чат Ной.",
            "",
            "── ХВОСТ ЛОГА РЕБЁНКА ──",
            tail.rstrip() or "(лог пуст — ребёнок умер до первой печати)",
        ]
        report_path.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    except Exception:
        pass
    crash_txt = report_path.name if report_path is not None else "data/crash/"
    try:
        print("НОЙ: не запустился " + kind + ". Отчёт: " + crash_txt)
        if tail.strip():
            print("НОЙ: хвост лога ребёнка:\n" + tail.rstrip()[-800:])
    except Exception:
        pass
    try:
        bl = BASE_DIR / "data" / "boot_log.txt"
        boot_log_name = report_path.name if report_path is not None else "data/crash"
        with open(bl, "a", encoding="utf-8", errors="replace") as f:
            log_entry = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] run_noah.py: не запустился {kind}; отчёт: {boot_log_name}\n"
            f.write(log_entry)
    except Exception:
        pass
    try:
        if sys.platform == "win32" and not (
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("CI")
            or os.environ.get("NOAH_NO_POPUP")
            or "pytest" in sys.modules
        ):
            import ctypes  # noqa: PLC0415
            text = ("Ной открылся, но часть службы не смогла запуститься.\n\n"
                    f"Что не запустилось: {kind}\n\n"
                    "Вероятные причины: нет библиотеки websockets (шина "
                    "сообщений), requests (мозг), или копия обновилась "
                    "не полностью.\n\n"
                    "Что делать:\n"
                    "  1) Запустить Noah_FixPython.bat — он проверит и "
                    "поставит недостающие библиотеки;\n"
                    "  2) запустить Noah_GUI.bat снова.\n\n"
                    + (f"Отчёт о сбое:\n{report_path}\n\n" if report_path is not None else "")
                    + "Отчёт можно прислать в чат Ной.")
            ctypes.windll.user32.MessageBoxW(0, text,
                                             "Ной — служба не запустилась",
                                             0x30)
    except Exception:
        pass


def _port_busy(port: int) -> bool:
    """Занят ли порт шины (кто-то уже слушает)."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


def _kill_bus_holders(port: int) -> None:
    """v0.20.0: убить зомби-экземпляр, держащий порт шины или старое окно панели (Windows и Linux)."""
    if sys.platform != "win32":
        import shutil as _sh
        import signal as _sig
        if not _port_busy(port):
            return
        journal.log("запуск", f"порт шины {port} занят — проверяю старый экземпляр на Linux…")
        pids: set[int] = set()
        for tool_cmd in (
            (["lsof", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"]),
            (["fuser", f"{port}/tcp"]),
        ):
            if _sh.which(tool_cmd[0]):
                try:
                    out = subprocess.run(tool_cmd, capture_output=True, text=True, timeout=10)
                    for tok in (out.stdout or "").split():
                        if tok.isdigit():
                            pids.add(int(tok))
                except Exception:
                    pass
        for pid in pids:
            if pid == os.getpid():
                continue
            try:
                os.kill(pid, _sig.SIGTERM)
                journal.log("запуск", f"завершил старый процесс на порту {port} (PID {pid})")
            except Exception:
                pass
        if pids:
            time.sleep(0.6)
        return
    pids: set[str] = set()
    my_pid = str(os.getpid())
    parent_pid = str(os.getppid()) if hasattr(os, "getppid") else ""
    safe_pids: set[str] = {my_pid, "0", "4"}
    if parent_pid:
        safe_pids.add(parent_pid)
    try:
        import psutil as _ps_anc
        _cur = _ps_anc.Process(os.getpid())
        for _ in range(12):
            _par = _cur.parent()
            if not _par:
                break
            safe_pids.add(str(_par.pid))
            _cur = _par
    except Exception:
        pass
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                             capture_output=True, text=True, timeout=15)
        for line in (out.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[-1].isdigit():
                local_hit = parts[1].endswith(f":{port}")
                listen_hit = parts[2].endswith(f":{port}") and "LISTEN" in line.upper()
                if local_hit or listen_hit:
                    pids.add(parts[-1])
    except Exception as _ne:                              # noqa: BLE001
        journal.log("запуск", f"netstat не ответил ({_ne}) — продолжаю как есть")
    # Добиваем и осиротевшие экземпляры Noah.exe / noah.ui.panel, чтобы не плодилось 2 аватара
    try:
        import psutil
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                p_id = str(proc.info.get("pid") or "")
                if not p_id or p_id in safe_pids:
                    continue
                pname = str(proc.info.get("name") or "").lower()
                if "setup" in pname:
                    continue
                cmd = " ".join(proc.info.get("cmdline") or []).lower()
                if ("noah.exe" in pname or "ной.exe" in pname
                        or "noah.ui.panel" in cmd or "noah.core" in cmd):
                    pids.add(p_id)
            except Exception:
                continue
    except Exception:
        pass
    if pids - safe_pids:
        journal.log("запуск", f"завершаю предыдущие процессы Ной ({len(pids - safe_pids)})…")
    for pid in pids:
        if pid in safe_pids:
            continue
        try:
            subprocess.run(["taskkill", "/F", "/PID", pid],
                           capture_output=True, timeout=15)
            journal.log("запуск", f"закрыл прошлый экземпляр (PID {pid})")
        except Exception as _ke:                          # noqa: BLE001
            journal.log("запуск", f"не смог закрыть PID {pid}: {_ke}")
    if pids:
        time.sleep(0.6)
    if _port_busy(port):
        journal.error("запуск",
                      f"порт {port} всё ещё занят после чистки — держит "
                      "чужая программа либо зомби выжил; шина может не подняться")


def _run_single_process(port: int, console: bool, hidden: bool) -> int:
    """Режим .exe: шина, ядро и интерфейс в одном процессе."""
    _kill_bus_holders(port)
    journal.log("запуск", "стартую шину сообщений (в потоке)…")
    from noah.hub import start_in_thread
    stop_hub = start_in_thread(port)
    time.sleep(0.5)
    # v0.29.6: честная проверка вместо optimistic-лога «шина запущена»
    if _port_busy(port):
        journal.log("запуск", "шина запущена", f"ws://127.0.0.1:{port}")
    else:
        journal.error("запуск",
                      "шина (в потоке) не поднялась — возможно, нет библиотеки "
                      "websockets; ответы будут невозможны")

    code = 0
    try:
        journal.log("запуск", "стартую ядро (гибридный мозг)…")
        # v0.30.0 «Голос и уши из интерфейса»: в однопроцессном режиме ядро
        # запускается ТАК ЖЕ, как в исходниках — живая служба на шине
        # (serve_forever). Раньше здесь был только core.start(), который
        # печатал строки и не подписывался на шине: в exe-режиме ни мозг,
        # ни уши (будилка живёт в службе ядра) не отвечали.
        import threading as _threading
        from noah.core import serve_forever as _core_serve
        _threading.Thread(target=_core_serve, args=(port,), daemon=True,
                          name="noah-core").start()
        time.sleep(0.5)
        journal.log("запуск", "ядро запущено")

        if console:
            journal.log("запуск", "стартую консольный режим…")
            from noah.console import run_console
            run_console(port)
        else:
            journal.log("запуск", "стартую интерфейс (панель)…",
                        "скрытый старт" if hidden else "")
            # Исправление: во встроенном Питоне (runtime/) нет tkinter —
            # импорт панели падал и весь запуск умирал фатальным окном
            # «что сломалось». Теперь отсутствие графики — не катастрофа:
            # Ной честно переходит в консольный режим и продолжает работать.
            try:
                from noah.ui.panel import run_app
            except ImportError as e:
                journal.log("запуск",
                            f"панель недоступна ({e}) — консольный режим")
                print(f"Графическая библиотека недоступна ({e}), "
                      "перехожу в консольный режим.")
                print("Хотите вернуть панель — запустите Noah_FixPython.bat "
                      "(поставит Питон с tkinter), затем Noah_GUI.bat.")
                from noah.console import run_console
                run_console(port)
            else:
                code = run_app(port, start_hidden=hidden) or 0
                journal.log("запуск", "интерфейс закрыт", f"код {code}")
                if code == 2:
                    # v0.36.2: окно не собралось (внутри Panel.__init__).
                    # Раньше это был фатал всего запуска: хозяин видел только
                    # «ФАТАЛЬНО: запуск Ной.exe» и трейсбек. Ядро, шина и
                    # голос уже работают — продолжаем в консольном режиме,
                    # чтобы Ной оставался на связи и мог рассказать причину.
                    journal.log("запуск",
                                "панель не собралась — консольный режим")
                    from noah.console import run_console
                    run_console(port)
    finally:
        # служба ядра (даемный поток) чистит себя сама в своем finally;
        # остановка шины ниже завершает все сокеты процесса.
        stop_hub()
    return code


def _lock_path() -> "_Path":
    """Путь к lock-файлу для защиты от повторного запуска."""
    return _Path(BASE_DIR) / "data" / "noah.lock"


def _process_alive(pid: int) -> bool:
    """v0.36.6: жив ли процесс с таким PID (для проверки lock-файла).

    Windows: os.kill(pid, 0) НЕ поддерживает «сигнал-проверку» — на
    Windows os.kill с обычным сигналом безусловно УБИВАЕТ процесс,
    поэтому только kernel32: OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)
    + GetExitCodeProcess (у живого процесса код STILL_ACTIVE = 259).
    POSIX: os.kill(pid, 0) — классическая проверка без сигнала.
    В случае сомнения считаем процесс живым: чужой/неясный lock не трогаем.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes  # noqa: PLC0415
            k32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                return False            # процесса с таким PID нет
            try:
                code = ctypes.c_ulong()
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return True         # не смогли спросить — считаем живым
                return code.value == STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:
            return True                 # в сомнении ничего не трогаем
    try:
        os.kill(pid, 0)                 # POSIX: проверка без сигнала
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                     # жив, но под другим пользователем
    except OSError:
        return True


_HELD_LOCKS: set[str] = set()
_RAISED_EXISTING: bool = False


def _acquire_single_instance(attempts: int = 3) -> "_Path | None":
    """v0.32.0: защита от повторного запуска на любой платформе.

    Требование №10: Ной должен работать как single instance.
    В Windows уже есть _kill_bus_holders (netstat + taskkill), но на
    Linux/macOS порт может быть занят чужой программой — тогда шина
    не поднимется. Lock-файл наделяет лаунчер unique-ID процесса:
    если файл существует и владеет его другой процесс — выходим
    с понятным сообщением, не запуская второй экземпляр.

    v0.36.6 «Устаревший lock» (сбой хозяина 02.12: окно «Ной уже запущен,
    PID 11696» при неработающем Ное): lock мог остаться от аварийно
    завершённого прошлого запуска (закрыли консоль, kill, сбой питания) —
    тогда владелец мёртв, и верить файлу нельзя, иначе Ной на этой машине
    больше НИКОГДА не стартует. Теперь проверяем, жив ли владелец:
    мёртв → снимаем устаревший lock и запускаемся; жив → честно
    отказываем, но в окне объясняем, что делать (включая случай
    фонового тестового запуска из python).
    """
    lp = _lock_path()
    try:
        lp.parent.mkdir(parents=True, exist_ok=True)
        # Пытаемся создать файл exclusively (atomic create).
        # Если уже есть — читаем PID владельца для сообщения.
        fd = os.open(str(lp), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        _HELD_LOCKS.add(str(lp))
        return lp
    except FileExistsError:
        owner_pid = ""
        try:
            owner_pid = lp.read_text(encoding="utf-8").strip()
        except Exception:
            pass
        try:
            opid = int(owner_pid)
        except ValueError:
            opid = 0
        if opid <= 0:
            # Пусто или мусор: либо битый lock, либо другой Ной создаёт его
            # прямо сейчас (окно между open и write). Файл свежий — чуть
            # подождём и перечитаем; старый пустой файл — устаревший.
            try:
                age = time.time() - lp.stat().st_mtime
            except Exception:
                age = 999.0
            if age < 5.0:
                time.sleep(0.5)
                try:
                    owner_pid = lp.read_text(encoding="utf-8").strip()
                    opid = int(owner_pid)
                except Exception:
                    opid = 0
        held_here = (str(lp) in _HELD_LOCKS and opid == os.getpid())
        stale = (not held_here) and (opid <= 0 or opid == os.getpid() or not _process_alive(opid))
        if stale and attempts > 1:
            journal.log("запуск",
                        f"lock-файл устарел (владелец PID {owner_pid or '?'} "
                        "не работает) — снимаю и запускаюсь")
            try:
                lp.unlink()
            except Exception:
                pass
            return _acquire_single_instance(attempts - 1)
        if stale:
            journal.error("запуск",
                          "устаревший lock-файл не удалось снять — "
                          f"удалите файл {lp} вручную и запустите Ной снова")
            if sys.platform == "win32":
                try:
                    journal._popup(
                        "Ной — устаревший lock",
                        "Прошлый запуск Ноя завершился аварийно и оставил "
                        "блокирующий файл.\n\nНе удалось снять его "
                        "автоматически:\n" + str(lp) + "\n\n"
                        "Удалите этот файл вручную и запустите Ной снова.")
                except Exception:
                    pass
            return None
        try:
            from noah import ipc as _ipc
            from noah.paths import app_data_dir as _app_data_dir
            if _ipc.try_raise_running_instance(_app_data_dir()):
                global _RAISED_EXISTING
                _RAISED_EXISTING = True
                journal.log("запуск",
                            f"поднято уже работающее окно Ноя (PID {owner_pid or '?'}) через IPC")
                return None
        except Exception:
            pass
        journal.error("запуск",
                      f"Ной уже запущен (PID {owner_pid or '?'}) — "
                      "второй экземпляр не запускается. Остановите первый "
                      "или закройте панель.")
        if sys.platform == "win32":
            try:
                journal._popup(
                    "Ной уже запущен",
                    "Уже работает другой экземпляр Ноя.\n\n"
                    f"PID: {owner_pid or '?'}\n\n"
                    "Что делать:\n"
                    "— закройте панель/трей работающего Ноя, или\n"
                    "— если это ваш фоновый тестовый запуск из python — "
                    "остановите его, или\n"
                    "— если этот PID вам не знаком, закройте зависший "
                    "процесс python/pythonw в Диспетчере задач и запустите "
                    "Ной снова.")
            except Exception:
                pass
        return None
    except OSError:
        # Не можем создать lock — пропускаем (например, read-only fs)
        return None


def _release_single_instance(lp: "_Path | None") -> None:
    """Удалить lock-файл при выходе."""
    if lp is None:
        return
    _HELD_LOCKS.discard(str(lp))
    try:
        # Только если мы владеем (PID совпадает) — не трогаем чужой
        if lp.exists():
            try:
                owner = lp.read_text(encoding="utf-8").strip()
                if owner == str(os.getpid()):
                    lp.unlink()
            except Exception:
                pass
    except Exception:
        pass


def _run_smoke_check(report: _Path | None = None) -> int:
    """Быстрая самопроверка собранного Noah.exe (импорты, ресурсы _MEIPASS, версия)."""
    import importlib
    from noah import RESOURCE_DIR

    required_mods = (
        "noah.core",
        "noah.hub",
        "noah.config",
        "noah.firstrun",
        "noah.modelstore",
        "noah.support",
        "noah.remote",
        "noah.remote.relay_client",
        "noah.ui.panel",
        "noah.ui.avatar",
    )
    missing_mods: list[str] = []
    for mod in required_mods:
        try:
            importlib.import_module(mod)
        except Exception as exc:
            missing_mods.append(f"{mod}: {exc}")

    required_res = (
        RESOURCE_DIR / "Noah.png",
        RESOURCE_DIR / "assets" / "calculator.html",
        RESOURCE_DIR / "assets" / "sound_samples" / "tone_440hz.wav",
        RESOURCE_DIR / "noah" / "ui" / "web3d" / "index.html",
    )
    missing_res = [str(p) for p in required_res if not p.exists()]
    catalog_errors = []
    try:
        import re
        from noah.actions import REGISTRY
        from noah.skills import _parse_frontmatter

        for name in ("os_control", "reminders", "list_skills"):
            if name not in REGISTRY or not callable(REGISTRY[name].func):
                catalog_errors.append(f"Missing action: {name}")
        skills_dir = RESOURCE_DIR / "docs" / "skills"
        manifest = (skills_dir / "MANIFEST.md").read_text(encoding="utf-8")
        expected = set(re.findall(r"^- \*\*([a-z0-9-]+)\*\*", manifest, re.M))
        files = {f.parent.name: f for f in skills_dir.glob("*/SKILL.md")}
        if not expected or expected != files.keys():
            catalog_errors.append("Bundled skill catalog does not match its manifest")
        for name, file in files.items():
            fields, body = _parse_frontmatter(file.read_text(encoding="utf-8"))
            if fields.get("name") != name or not fields.get("description") or not body.strip():
                catalog_errors.append(f"Invalid skill: {name}")
    except Exception as exc:
        catalog_errors.append(f"Catalog check failed: {exc}")
    qr_error = ""
    try:
        from io import BytesIO
        import qrcode

        image = BytesIO()
        qrcode.make("noah-smoke-check").save(image, format="PNG")
        if not image.getvalue().startswith(b"\x89PNG\r\n\x1a\n"):
            qr_error = "QR renderer did not produce a PNG"
    except Exception as exc:
        qr_error = f"QR rendering failed: {type(exc).__name__}"
    native_error = ""
    native_required = os.environ.get("NOAH_SMOKE_REQUIRE_NATIVE") == "1"
    if native_required:
        try:
            from noah import native_core

            required_native = ("io_loaded", "index_loaded", "game_loaded", "text_loaded",
                               "index_fuzzy_ratio_batch_loaded")
            native_status = native_core.native_status()
            if not all(native_status.get(name) for name in required_native):
                native_error = "Packaged C++ libraries or required ABI symbols did not load"
            elif native_core.fuzzy_ratio_batch("report", ["report", "reprot", "xyz"]) != [1.0, 5 / 6, 0.0]:
                native_error = "Packaged C++ fuzzy search failed the reference cases"
        except Exception as exc:
            native_error = f"Packaged C++ check failed: {type(exc).__name__}"
    failed = bool(missing_mods or missing_res or catalog_errors or qr_error or native_error)
    lines = ["SMOKE FAIL" if failed else f"SMOKE OK: Noah v{_NOAH_VERSION}"]
    if missing_mods:
        lines.append("Missing modules: " + "; ".join(missing_mods))
    if missing_res:
        lines.append("Missing resources: " + "; ".join(missing_res))
    if catalog_errors:
        lines.append("Catalog errors: " + "; ".join(catalog_errors))
    if qr_error:
        lines.append(qr_error)
    if native_error:
        lines.append(native_error)
    elif native_required:
        lines.append("Native C++ modules and fuzzy search: OK")
    text = "\n".join(lines) + "\n"
    if report is not None:
        # PyInstaller's windowed bootloader can leave sys.stdout unset even
        # when the parent has redirected output. Return evidence via a file.
        report.write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        print(text, end="")
    return int(failed)


def main() -> None:
    # Packaged builds route isolated JSONL workers through the same exe;
    # source builds invoke their modules with ``python -m``.
    if len(sys.argv) > 1 and sys.argv[1] == "--selfdev-worker":
        from noah.selfdev_worker import main as _selfdev_worker_main
        raise SystemExit(_selfdev_worker_main(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "--selfdev-evolution-worker":
        from noah.selfdev_evolution_worker import main as _evolution_worker_main
        raise SystemExit(_evolution_worker_main(sys.argv[2:]))

    parser = argparse.ArgumentParser(description="Лаунчер Ной")
    parser.add_argument("--console", action="store_true", help="консольный режим без графики")
    parser.add_argument("--hidden", action="store_true", help="скрытый старт: панель спрятана, Ной в трее")
    parser.add_argument("--version", action="store_true", help="показать версию Ной и выйти")
    parser.add_argument("--smoke-check", action="store_true", help="проверить импорты и встроенные ресурсы и выйти")
    parser.add_argument("--smoke-report", type=_Path, help="записать результат --smoke-check в UTF-8 файл")
    args = parser.parse_args()
    if args.smoke_report is not None and not args.smoke_check:
        parser.error("--smoke-report requires --smoke-check")

    if args.version:
        print(f"Noah v{_NOAH_VERSION}")
        sys.exit(0)
    if args.smoke_check:
        sys.exit(_run_smoke_check(args.smoke_report))

    # ─── v0.9.17: чёрный ящик включается ДО всего остального.
    journal.install_excepthook()
    try:
        import atexit as _atexit
        _atexit.register(journal.close_native_faulthandler)
    except Exception:
        pass
    cfg = cfgmod.load()
    port = int(cfg.get("hub_port", 8765))
    journal.startup(_NOAH_VERSION, port)

    # v0.33: проверка целостности runtime/ (манифест с SHA-256, пункт дипсику №3).
    # v0.36.6: сообщение разделено — «файлы ИЗМЕНИЛИСЬ» (возможна атака) и
    # «файлы ОТСУТСТВУЮТ» (обычно антивирус или чистка диска удалила
    # встроенный Питон): во втором случае подсказка — Noah_FixPython.bat,
    # чтобы страшное «возможна атака» не пугало при пустой папке runtime.
    try:
        from noah import runtime_check
        _rt = runtime_check.check_runtime()
        if _rt.get("created"):
            journal.log("запуск", "runtime: манифест создан (первый запуск)",
                        detail=str(_rt))
        elif not _rt.get("ok"):
            _missing = _rt.get("missing") or []
            _changed = _rt.get("changed") or []
            if _missing and not _changed:
                journal.error("запуск",
                              "runtime: часть встроенного Питона отсутствует "
                              f"(missing={_missing}) — обычно так удаляет "
                              "антивирус или чистка диска. Ной продолжит "
                              "работу на системном Питоне; встроенный "
                              "вернёт Noah_FixPython.bat")
            else:
                journal.error("запуск", "runtime: файлы runtime не совпадают "
                              "с манифестом (возможны изменения/атака)",
                              detail=f"changed={_changed} "
                                     f"missing={_missing}")
        else:
            journal.log("запуск", "runtime: проверка целостности пройдена")
    except Exception as _rt_exc:
        journal.log("запуск", "runtime: проверка пропущена (ошибка)",
                    detail=f"{type(_rt_exc).__name__}: {_rt_exc}")

    # v0.32.0: single instance — lock-файл на всех платформах
    # v0.36.6: устаревший lock (владелец мёртв) снимается автоматически
    # Stage 1: при повторном запуске поднимаем уже открытое/скрытое окно через IPC
    global _RAISED_EXISTING
    _RAISED_EXISTING = False
    lock_file = _acquire_single_instance()
    if lock_file is None:
        sys.exit(0 if _RAISED_EXISTING else 4)

    # Stage 1 (п. 1.1): применяем отложенное восстановление / автооткат при сбоях ДО открытия БД
    try:
        from noah import backup as _bk
        _bk_root = _bk.resolve_backup_root()
        _restored = _bk.apply_pending(_bk_root)
        if _restored:
            journal.log("запуск", f"применён отложенный бэкап ДО открытия БД: {_restored}")
        _rolled = _bk.maybe_rollback_on_crash_loop(_bk_root, threshold=2)
        if _rolled:
            journal.error("запуск",
                          f"выполнен автооткат к последнему валидному бэкапу после 2+ сбоев старта: {_rolled}")
        _bk.record_boot_attempt(_bk_root, _NOAH_VERSION)
        cfg = cfgmod.load()
        port = int(cfg.get("hub_port", 8765))
        _bk_keep = int((cfg.get("backup") or {}).get("keep", _bk.MAX_AUTO_KEEP))
        _ver_bk = _bk.ensure_version_backup(_bk_root, _NOAH_VERSION, keep=_bk_keep)
        if _ver_bk is not None:
            journal.log("запуск", f"создан авто-бэкап при обновлении до v{_NOAH_VERSION}: {_ver_bk.name}")
    except Exception as _bk_exc:
        journal.log("запуск", "шаг проверки/бэкапа при старте пропущен",
                    detail=f"{type(_bk_exc).__name__}: {_bk_exc}")

    try:
        _run_main(port, args, lock_file)
    finally:
        _release_single_instance(lock_file)


def _run_main(port: int, args, lock_file: "_Path | None") -> None:
    """Основная логика запуска (вынесена для try/finally с lock-файлом)."""
    if getattr(sys, "frozen", False) or _is_packaged():
        # Собранный .exe или установленный через установщик: один процесс.
        # v0.9.17: фатальный сбой запуска → отчёт + ОКНО с его путём
        # (просьба хозяина: «чтобы я мог прислать — и мы поняли проблему»).
        try:
            code = _run_single_process(port, args.console, args.hidden)
        except Exception as e:  # noqa: BLE001 — ловим всё: это последняя инстанция
            journal.fatal_and_report("запуск Ной.exe", e,
                                     version=_NOAH_VERSION,
                                     show_popup=True)
            raise SystemExit(3)
        sys.exit(code)

    journal.log("запуск", "стартую шину сообщений (отдельным процессом)…")
    _kill_bus_holders(port)          # v0.20.0: зомби-экземпляр — причина
    hub = _spawn(["-m", "noah.hub", "--port", str(port)],   # «зависает при повторном запуске»
                 log_name="hub.log")
    # v0.29.6: честная проверка — шина ОБЯЗАНА начать слушать порт. Раньше
    # «шина запущена» писалось без единой проверки: если процесс шины умирал
    # (например, нет библиотеки websockets), панель открывалась и молчала
    # на любой вопрос — без единого следа в журналах.
    bus_ok = False
    for _ in range(16):                            # до ~4 секунд
        time.sleep(0.25)
        if hub.poll() is not None:
            break
        if _port_busy(port):
            bus_ok = True
            break
    if bus_ok:
        journal.log("запуск", "шина запущена", f"ws://127.0.0.1:{port}")
    else:
        journal.error("запуск",
                      "шина сообщений НЕ поднялась — панель не сможет получать "
                      "ответы; см. data\\boot\\hub.log")
        _child_failed_report("шина сообщений (noah.hub)", "hub.log")

    journal.log("запуск", "стартую ядро (службу ответов на шине)…")
    core = _spawn(["-m", "noah.core"], log_name="core.log")
    time.sleep(1.2)
    if core.poll() is not None:
        journal.error("запуск",
                      "ядро упало сразу после старта — ответы невозможны; "
                      "см. data\\boot\\core.log")
        _child_failed_report("ядро (noah.core)", "core.log")
    else:
        journal.log("запуск", "ядро запущено")

    code = 0
    try:
        if args.console:
            from noah.console import run_console
            run_console(port)
        else:
            try:
                from noah.ui.panel import run_app
                print("Ной: открываю панель…" if not args.hidden else "Ной: стартую скрыто (трей)…")
                code = run_app(port, start_hidden=args.hidden) or 0
            except ImportError as e:
                print(f"Графическая библиотека недоступна ({e}), перехожу в консольный режим.")
                print("Хотите вернуть панель — запустите Noah_FixPython.bat (поставит Питон с tkinter), затем Noah_GUI.bat.")
                from noah.console import run_console
                run_console(port)
    finally:
        for proc in (core, hub):
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
    sys.exit(code)


if __name__ == "__main__":
    main()
