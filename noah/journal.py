"""Чёрный ящик Ной (v0.9.17) — ЖУРНАЛ ВСЕХ ДЕЙСТВИЙ СИСТЕМЫ.

Просьба хозяина: «пусть в случае ошибок выводит журнал действий, которые
производились в системе, из-за чего произошёл сбой (условно говоря, как
было в bat, где всё отображалось в терминале), чтобы я мог его прислать,
и мы уже могли понять, в чём проблема».

Что это значит на практике — «закон журнала» (действует навсегда):

  1) КАЖДЫЙ значимый шаг Ной пишется в журнал: запуск, шина, ядро,
     сообщение от хозяина (БЕЗ текста — приватность!), загрузки, установка
     студии/пайпера, pip с его кодом возврата, голос, синтез, сбои;
  2) журнал ЖИВЁТ НА ДИСКЕ: data/journal.log РЯДОМ С ПРОГРАММОЙ — в папке
     проекта (для собранного exe — рядом с самим exe), один и тот же для
     exe и bat (урок v0.9.13), а не только в памяти; если папка программы
     не записываема (read-only диск) — общая папка C:/ProgramData/Noah;
  3) при СБОЕ пишется отчёт data/crash/crash_ГГГГММДД_ЧЧММСС.log (в той
     же папке, что и журнал): шапка
     (версия/режим/Python/система) + ПОСЛЕДНИЕ ~200 ДЕЙСТВИЙ + полный
     трейсбек + ссылки на остальные журналы (pip-install.log и др.);
  4) в терминале — ЭХО каждой строки (как было в bat): если Ной запущен
     из консоли/bat, всё видно ЖИВЬЁМ; в windowed-exe stderr нет — эхо
     тихо отключается, всё по-прежнему пишется на диск;
  5) журнал доступен БЕЗ лазанья по папкам: чат-команда
     «покажи журнал» присылает последние строки прямо в диалог.

Приватность (столп проекта): в журнал НЕ пишется текст сообщений
хозяина, содержимое экрана, имена файлов из его запросов — только
ДЛИНЫ/счётчики и служебные детали (URL моделей, коды возврата, пути
папок данных).

Техника: потокобезопасно (замок), межпроцессно (аппенд-режим — голосовой
подпроцесс пишет в тот же файл), файл ротируется (~0,8 МБ → хвост 2000
строк), отчётов о сбоях храним 5 последних. Ни одна запись не может
уронить Ной: всё в try/except.
"""
from __future__ import annotations

import os
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- настройки

_MAX_RING = 400            # последних действий в памяти (для crash-отчёта)
_MAX_FILE_BYTES = 800_000  # ротация journal.log (≈0,8 МБ)
_KEEP_TAIL_LINES = 2000    # сколько строк оставлять при ротации
_KEEP_CRASH = 5            # сколько последних crash-отчётов хранить
_DETAIL_MAX = 400          # обрезка детали в одной строке

_lock = threading.Lock()
_ring: list[str] = []
_startup_done = False
_echo_override: "bool | None" = None   # для тестов; None = «как получится»


# ---------------------------------------------------------------- пути/режим

# Решение «где лежит журнал» принимается ВСЁГДА в noah/paths.py
# (app_data_dir, v0.30.0 «Пути данных — один источник правды»): папка
# data/ РЯДОМ С ПРОГРАММОЙ (папка проекта или exe), если записать
# туда нельзя — общая папка данных C:/ProgramData/Noah.
_local_base_cache: "Path | None" = None
_local_base_done = False


def _local_base() -> "Path | None":
    """data/ рядом с программой — ЕДИНИЙ источник правды (noah.paths).

    v0.30.0: логика перенесена в noah/paths.py::app_data_dir — здесь
    только ленивый импорт и кеширование (нет циклов: paths лёгкий).
    """
    global _local_base_cache, _local_base_done
    if not _local_base_done:
        _local_base_done = True
        try:
            from noah.paths import app_data_dir  # noqa: PLC0415
            _local_base_cache = app_data_dir()
        except Exception:
            _local_base_cache = None
    return _local_base_cache


def path() -> Path:
    """Файл журнала: data/journal.log рядом с программой; если папка
    программы не записываема — data/journal.log в C:/ProgramData/Noah."""
    base = _local_base()
    if base is None:
        from noah.paths import data_root  # лениво: нет циклов, paths лёгкий
        base = data_root()
    p = base / "journal.log"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return p


def crash_dir() -> Path:
    """Папка crash-отчётов: data/crash рядом с программой (или общая)."""
    base = _local_base()
    if base is None:
        from noah.paths import data_root  # noqa: PLC0415
        base = data_root()
    p = base / "crash"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return p


def mode_str() -> str:
    """Режим запуска: «exe» (собранный Ной.exe) или «исходники» (bat/python)."""
    return "exe" if getattr(sys, "frozen", False) else "исходники"


def _echo_enabled() -> bool:
    """Эхо в терминал: как в bat. В windowed-exe stderr нет — отключаемся."""
    if _echo_override is not None:
        return _echo_override
    return sys.stderr is not None


def set_echo(enabled: bool) -> None:
    """Принудительно включить/выключить эхо (для тестов и --console)."""
    global _echo_override
    _echo_override = bool(enabled)


# ---------------------------------------------------------------- запись

def _fmt(level: str, where: str, action: str, detail: str) -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    base = f"{ts} [{level}] {where}: {action}"
    if detail:
        d = " ".join(str(detail).split())
        if len(d) > _DETAIL_MAX:
            d = d[:_DETAIL_MAX] + "…"
        base += f" — {d}"
    return base


def _rotate_if_big() -> None:
    """journal.log разросся — оставляем свежий хвост (файл всегда читаем)."""
    try:
        p = path()
        if p.stat().st_size <= _MAX_FILE_BYTES:
            return
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        keep = lines[-_KEEP_TAIL_LINES:]
        tmp = p.with_suffix(".log.tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass


def _append(line: str) -> None:
    """Одна строка на диск (аппенд, флеш) + в кольцо памяти + эхо."""
    try:
        with _lock:
            _ring.append(line)
            if len(_ring) > _MAX_RING:
                del _ring[:len(_ring) - _MAX_RING]
            try:
                with open(path(), "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception:
                pass
            _rotate_if_big()
    except Exception:
        pass
    if _echo_enabled():
        try:
            print(line, file=sys.stderr, flush=True)
        except Exception:
            pass


# Хук Поддержки: noah.support регистрирует СЕБЯ (модуль) при импорте —
# разрыв импортного цикла journal <-> support (журнал больше не импортирует support).
# Хранится модуль, а не функция, чтобы monkeypatch атрибута report_runtime_error работал.
_SUPPORT_HOOK = None


def _notify_support(where: str, action: str, detail: str = "", exc=None, is_crash: bool = False) -> None:
    """Автоматически отправить сбой/ошибку в Поддержку ПО (не блокирует основной поток)."""
    if (os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("CI")
            or "pytest" in sys.modules):
        return
    mod = _SUPPORT_HOOK
    if mod is None:
        return
    try:
        mod.report_runtime_error(
            where=str(where or "система"),
            action=str(action or ""),
            detail=str(detail or ""),
            exc=exc,
            is_crash=is_crash,
        )
    except Exception:
        pass


def log(where: str, action: str, detail: str = "", level: str = "i") -> None:
    """Записать действие. where — подсистема («ядро», «студия», «pip»…),
    action — что происходило, detail — детали (длины/коды/пути, НЕ приватное)."""
    _append(_fmt(level, str(where), str(action), str(detail or "")))
    if str(level).lower() == "e":
        _notify_support(str(where), str(action), str(detail or ""))


def error(where: str, action: str, detail: str = "", exc=None) -> None:
    """Записать ОШИБКУ (уровень «!») — то, что хозяин потом увидит в чате."""
    d = str(detail or "")
    if exc is not None:
        d = f"{d} | {type(exc).__name__}: {exc}".strip(" |")
    _append(_fmt("!", str(where), str(action), d))
    _notify_support(
        str(where),
        str(action),
        d,
        exc=exc,
        is_crash=(str(where or "").strip().lower() == "сбой"),
    )


def startup(version: str = "", port: int | None = None) -> None:
    """Шапка сеанса: версия, режим, Python, система, папка данных, порт."""
    global _startup_done
    if _startup_done:
        return
    _startup_done = True
    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    try:
        sysname = f"{os.name} / {sys.platform}"
    except Exception:
        sysname = "?"
    try:
        from noah.paths import data_root  # noqa: PLC0415
        data = str(data_root())
    except Exception:
        data = "?"
    head = (f"{'─' * 20} Ной v{version or '?'}, запуск "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}, "
            f"режим {mode_str()}, Python {py}, {sysname} ──────")
    _append(head)
    _append(_fmt("i", "запуск", f"папка данных: {data}", ""))
    _append(_fmt("i", "запуск", f"журнал: {path()}", ""))
    if port is not None:
        _append(_fmt("i", "запуск", f"шина ws://127.0.0.1:{port}", ""))


def recent(n: int = 200) -> list[str]:
    """Последние n действий из памяти (для crash-отчёта)."""
    with _lock:
        return list(_ring[-max(1, int(n)):])


def tail(n: int = 80) -> str:
    """Последние n строк журнала С ДИСКА — для чат-команды «покажи журнал»."""
    try:
        lines = path().read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return ("Журнала пока нет — Ной ещё ни разу не записывал действия "
                "на этом компьютере.")
    if not lines:
        return "Журнал пуст."
    n = max(1, int(n))
    shown = [l for l in lines[-n:] if l.strip()]
    extra = ""
    crashes = crash_files()
    if crashes:
        extra = (f"\nОтчёты о сбоях (последний: {crashes[-1].name}) — "
                 "скажите «пришли отчёт о сбое», и я пришлю его целиком.")
    return ("Журнал действий (" + str(path()) + "), последние строки:\n"
            + "\n".join(shown) + extra)


# ---------------------------------------------------------------- сбой

def crash_files() -> list[Path]:
    """Список crash-отчётов, старые первыми (последний — crashes[-1])."""
    try:
        return sorted(crash_dir().glob("crash_*.log"))
    except Exception:
        return []


def crash_report(where: str, exc=None, note: str = "") -> Path:
    """Отчёт о сбое: шапка + ПОСЛЕДНИЕ ДЕЙСТВИЯ + трейсбек + прочие журналы.

    Это ровно то, что просил хозяин: файл, который можно ПРИСЛАТЬ, и по
    которому видно, какие действия вели к сбою. Возвращает путь к файлу.
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    p = crash_dir() / f"crash_{stamp}.log"
    try:
        py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        blocks: list[str] = [
            "ОТЧЁТ О СБОЕ НОЙ",
            f"{'=' * 62}",
            f"Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Версия Ной: {__import__('noah').__version__}",
            f"Режим: {mode_str()}    Python: {py}",
            f"Где: {where}" + (f"    ({note})" if note else ""),
        ]
        try:
            blocks.append(f"Журнал и папка данных: {path().parent}")
        except Exception:
            pass
        try:
            from noah.paths import data_root  # noqa: PLC0415
            blocks.append(f"Общая папка данных (большие файлы): {data_root()}")
        except Exception:
            pass
        blocks += ["", f"── ПОСЛЕДНИЕ ДЕЙСТВИЯ (журнал, последние {len(recent(200))}) ──"]
        acts = recent(200)
        blocks += acts if acts else ["(журнал пуст)"]
        blocks += ["", "── ТРЕССБЕК ──"]
        if exc is not None:
            try:
                blocks.append("".join(
                    traceback.format_exception(type(exc), exc,
                                               exc.__traceback__)).rstrip())
            except Exception:
                blocks.append(f"{type(exc).__name__}: {exc}")
        else:
            blocks.append("(трейсбека нет — сбой зафиксирован вручную)")
        blocks += ["", "── ДРУГИЕ ЖУРНАЛЫ (можно прислать тоже) ──"]
        try:
            from noah.paths import data_root  # noqa: PLC0415
            dr = data_root()
            for name in ("pip-install.log", "paths.log", "downloads.json"):
                f = dr / name
                blocks.append(f"  {f} — {'ЕСТЬ' if f.exists() else 'нет'}")
            lf = crash_files()
            blocks.append(f"  всего отчётов о сбоях: {len(lf)} (храню { _KEEP_CRASH})")
        except Exception:
            pass
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    except Exception:
        return p
    # ротация crash-отчётов: храним последние _KEEP_CRASH
    try:
        olds = crash_files()
        for old in olds[:-_KEEP_CRASH] if len(olds) > _KEEP_CRASH else []:
            old.unlink(missing_ok=True)
    except Exception:
        pass
    try:
        error("сбой", "создан отчёт о сбое", str(p))
    except Exception:
        pass
    return p


def _popup(title: str, text: str) -> None:
    """Окно с сообщением о сбое ТОЛЬКО на Windows (у хозяина exe)."""
    if (os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("CI")
            or os.environ.get("NOAH_NO_POPUP")
            or "pytest" in sys.modules):
        return
    try:
        if sys.platform == "win32":
            import ctypes  # noqa: PLC0415
            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)  # MB_ICONERROR
    except Exception:
        pass


def _do_hook(exc_type, exc_value, exc_tb) -> None:
    try:
        error("сбой", "необработанное исключение",
              detail=f"{exc_type.__name__}: {exc_value}", exc=exc_value)
        rep = crash_report("необработанное исключение", exc=exc_value)
        if _echo_enabled():
            try:
                print(f"СБОЙ Ной — отчёт: {rep}", file=sys.stderr, flush=True)
            except Exception:
                pass
    except Exception:
        pass


_FAULT_FH = None
_FAULT_PATH: Path | None = None


def _collect_previous_native_crash() -> None:
    """Если прошлый запуск упал нативным крашем (segfault/0xC0000005), перенести дамп в crash_*.log."""
    try:
        cdir = crash_dir()
        nf = cdir / "native_fatal.log"
        if not nf.is_file():
            return
        raw = nf.read_text(encoding="utf-8", errors="replace").strip()
        if raw:
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            dst = cdir / f"crash_{stamp}_native.log"
            dst.write_text(
                f"=== АВТООТЧЁТ О НАТИВНОМ СБОЕ НОЯ (Qt/WebEngine/CUDA/C++) ===\n"
                f"Время фиксации: {datetime.now().isoformat(timespec='seconds')}\n"
                f"Стек потоков на момент падения:\n\n{raw}\n\n"
                f"=== Хвост журнала ===\n" + "\n".join(tail(60)),
                encoding="utf-8",
            )
            error("сбой", "зафиксирован нативный краш прошлого запуска", str(dst))
        nf.unlink(missing_ok=True)
    except Exception:
        pass


def close_native_faulthandler() -> None:
    """Штатно закрыть faulthandler при чистом завершении (не оставляя ложного дампа)."""
    global _FAULT_FH, _FAULT_PATH
    try:
        import faulthandler
        faulthandler.disable()
    except Exception:
        pass
    try:
        if _FAULT_FH is not None:
            _FAULT_FH.flush()
            _FAULT_FH.close()
    except Exception:
        pass
    _FAULT_FH = None
    try:
        if _FAULT_PATH is not None and _FAULT_PATH.is_file():
            if not _FAULT_PATH.read_text(encoding="utf-8", errors="replace").strip():
                _FAULT_PATH.unlink(missing_ok=True)
    except Exception:
        pass
    _FAULT_PATH = None


def install_excepthook() -> None:
    """Ловим ЛЮБОЕ необработанное исключение (главный поток и потоки) + нативные краши:
    журнал → crash-отчёт → эхо. Окно с путём к отчёту показывает только
    фатальный обработчик запуска (run_noah), чтобы не заспамить хозяина."""
    global _FAULT_FH, _FAULT_PATH

    if not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules:
        _collect_previous_native_crash()
        try:
            import faulthandler
            nf = crash_dir() / "native_fatal.log"
            _FAULT_FH = open(nf, "w", encoding="utf-8", buffering=1)
            _FAULT_PATH = nf
            faulthandler.enable(file=_FAULT_FH, all_threads=True)
        except Exception:
            pass

    def _sys_hook(t, v, tb):
        _do_hook(t, v, tb)
        # прежнее поведение Python (печать трейсбека в stderr) сохраняем
        try:
            sys.__excepthook__(t, v, tb)
        except Exception:
            pass

    sys.excepthook = _sys_hook
    try:
        if hasattr(threading, "excepthook"):
            def _th_hook(a):
                _do_hook(a.exc_type, a.exc_value, a.exc_traceback)
            threading.excepthook = _th_hook
    except Exception:
        pass


def fatal_and_report(where: str, exc: BaseException, version: str = "",
                     note: str = "", show_popup: bool = False) -> Path:
    """ФАТАЛЬНЫЙ сбой запуска/работы: журнал → crash-отчёт → окно хозяину.

    Окно (только Windows) говорит, ЧТО сломалось и ГДЕ отчёт — хозяин
    присылает файл, и причина становится видна (как просил хозяин).
    """
    try:
        error("сбой", f"ФАТАЛЬНО: {where}",
              detail=f"{type(exc).__name__}: {exc}", exc=exc)
        rep = crash_report(where, exc=exc, note=note)
    except Exception:
        rep = path()
    if show_popup:
        text = (f"Ной не смог продолжить работу.\n\nЧто сломалось: "
                f"{where}\nПричина: {type(exc).__name__}: {exc}\n\n"
                f"Журнал действий и отчёт о сбое:\n{rep}\n\n"
                f"Пришлите этот файл — по нему будет видно, из-за чего "
                f"произошёл сбой.")
        _popup("Ной — сбой (журнал готов)", text)
    return rep
