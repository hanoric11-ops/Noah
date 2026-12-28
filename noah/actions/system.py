"""Действия Ной: программы, процессы, Shell/PowerShell, система (Windows + Linux).

Безопасность:
  • run_shell / run_powershell и close_process — риск confirm (всегда спрашивают);
  • start_program — safe без аргументов, но confirm, если переданы аргументы;
  • кроссплатформенно работает на Windows (PowerShell/Win32/pycaw) и Linux
    (bash/XDG/PipeWire-PulseAudio/systemd).
"""
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from noah import BASE_DIR, DATA_DIR, RESOURCE_DIR


def _resource_file(*parts: str) -> Path:
    """Путь к встроенному ресурсу (сначала _MEIPASS / RESOURCE_DIR, затем BASE_DIR)."""
    cand_res = RESOURCE_DIR.joinpath(*parts)
    if cand_res.exists():
        return cand_res
    return BASE_DIR.joinpath(*parts)
from noah.actions.registry import Action, register
from noah.actions.files import _norm, _fmt_size

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None


def _is_windows() -> bool:
    return sys.platform == "win32"


def _ps_error() -> str:
    return "Это действие предназначено для Windows (на Linux используйте run_shell или кроссплатформенные команды)."


# ---------------------------------------------------------------- запуск программ

# Частые просьбы: «открой калькулятор» — модель может прислать что угодно
# («калькулятор», «ms-calculator:», «Calculator») — приводим к системным именам.
_PROGRAM_ALIASES = {
    "калькулятор": "calc", "calculator": "calc", "ms-calculator": "calc",
    "mscalculator": "calc", "windows calculator": "calc",
    "блокнот": "notepad", "note pad": "notepad",
    "паинт": "mspaint", "paint": "mspaint", "mspaint": "mspaint",
    "диспетчер задач": "taskmgr", "task manager": "taskmgr", "taskmgr": "taskmgr",
    "терминал": "cmd", "командная строка": "cmd", "cmd": "cmd",
    "проводник": "explorer", "explorer": "explorer", "мои файлы": "explorer",
    "этот компьютер": "explorer", "мой компьютер": "explorer",
    "панель управления": "control", "control panel": "control",
    # браузеры и популярные программы — чтобы «открой хром» работало без мозга
    "хром": "chrome", "хромиум": "chrome", "google chrome": "chrome",
    "браузер": "browser", "browser": "browser", "интернет": "browser",
    "фаерфокс": "firefox", "файрфокс": "firefox", "мозилла": "firefox",
    "эдж": "msedge", "edge": "msedge", "мсэдж": "msedge",
    "опера": "opera", "оперу": "opera",
    "телеграм": "telegram", "телеграмм": "telegram", "телегу": "telegram",
    "стим": "steam", "яндекс браузер": "yandex", "яндекс.браузер": "yandex",
}

# Программы, которые Ной умеет запускать и проверять сам (быстрый путь «открой X»)
KNOWN_PROGRAMS = {
    "calc", "notepad", "mspaint", "taskmgr", "cmd", "explorer", "control",
    "browser", "chrome", "firefox", "msedge", "opera", "telegram", "steam", "yandex",
}

# Браузеры: если конкретный не установлен — открываем браузер по умолчанию
# («открой браузер» ищет системный браузер по умолчанию, никогда about:blank)
_BROWSER_NAMES = {"browser", "chrome", "firefox", "msedge", "opera", "yandex"}

# Типичные места установки популярных программ (Windows), которых нет в PATH
_COMMON_EXE_PATHS = {
    "chrome": [r"{pf}\Google\Chrome\Application\chrome.exe",
               r"{lf}\Google\Chrome\Application\chrome.exe"],
    "firefox": [r"{pf}\Mozilla Firefox\firefox.exe"],
    "msedge": [r"{pf}\Microsoft\Edge\Application\msedge.exe",
               r"{pf86}\Microsoft\Edge\Application\msedge.exe"],
    "opera": [r"{lf}\Programs\Opera\opera.exe", r"{pf}\Opera\opera.exe"],
    "telegram": [r"{lf}\Telegram Desktop\Telegram.exe",
                 r"{appdata}\Telegram Desktop\Telegram.exe"],
    "steam": [r"{pf86}\Steam\steam.exe", r"{pf}\Steam\steam.exe"],
    "yandex": [r"{lf}\Yandex\YandexBrowser\Application\browser.exe"],
}


def _expand_win_path(tmpl: str) -> str:
    env = os.environ
    return tmpl.format(
        pf=env.get("ProgramFiles", r"C:\Program Files"),
        pf86=env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        lf=env.get("LOCALAPPDATA", ""),
        appdata=env.get("APPDATA", ""),
    )


def _norm_program_name(program: str) -> str:
    """«ms-calculator:» / «Калькулятор» / «calc.exe» → каноническое имя."""
    name = str(program or "").strip().strip("\"'").lower()
    # «scheme:что-то» или «name:» — отрезаем схему/двоеточие (ms-calculator: и т.п.)
    if name.endswith(":"):
        name = name[:-1]
    elif "://" in name:
        name = name.split("://", 1)[1]
    if name.endswith(".exe"):
        name = name[:-4]
    return _PROGRAM_ALIASES.get(name, name)


# Типичные имена программ на Linux (X11/Wayland)
_LINUX_PROGRAM_CANDIDATES = {
    "calc": ["gnome-calculator", "kcalc", "galculator", "mate-calculator", "xfce4-calculator", "xcalc"],
    "notepad": ["gedit", "kate", "mousepad", "xed", "leafpad", "pluma", "nano"],
    "mspaint": ["kolourpaint", "pinta", "drawing", "gimp", "krita"],
    "taskmgr": ["gnome-system-monitor", "plasma-systemmonitor", "ksysguard", "xfce4-taskmanager", "htop"],
    "cmd": ["x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "kitty", "alacritty", "xterm"],
    "explorer": ["xdg-open", "nautilus", "dolphin", "thunar", "nemo", "pcmanfm"],
    "control": ["gnome-control-center", "systemsettings", "xfce4-settings-manager"],
    "chrome": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
    "firefox": ["firefox", "firefox-esr"],
    "msedge": ["microsoft-edge", "microsoft-edge-stable"],
    "opera": ["opera"],
    "telegram": ["telegram-desktop", "Telegram"],
    "steam": ["steam"],
    "yandex": ["yandex-browser", "yandex-browser-stable"],
}


def _find_default_browser() -> Path | None:
    """Найти реальный исполняемый файл браузера по умолчанию (без about:blank).

    На Windows проверяет UserChoice для https в реестре, затем известные
    браузеры (Edge/Chrome/Yandex/Firefox/Opera). На Linux — xdg-open или
    установленные бинарники.
    """
    if _is_windows():
        try:
            import winreg  # type: ignore[import-not-found]
            prog_id = ""
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
                ) as k:
                    prog_id, _ = winreg.QueryValueEx(k, "ProgId")
            except OSError:
                prog_id = ""
            reg_keys = []
            if prog_id:
                reg_keys.append((winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\shell\open\command"))
                reg_keys.append((winreg.HKEY_CURRENT_USER, rf"Software\Classes\{prog_id}\shell\open\command"))
            reg_keys.append((winreg.HKEY_CLASSES_ROOT, r"http\shell\open\command"))
            for root, subkey in reg_keys:
                try:
                    with winreg.OpenKey(root, subkey) as k:
                        cmd, _ = winreg.QueryValueEx(k, "")
                    if not cmd:
                        continue
                    parts = shlex.split(str(cmd), posix=False)
                    for part in parts:
                        cleaned = part.strip("\"'")
                        if cleaned.lower().endswith(".exe") and Path(cleaned).is_file():
                            return Path(cleaned)
                    m = re.search(r'([A-Za-z]:\\[^"]*?\.exe)', str(cmd), re.IGNORECASE)
                    if m and Path(m.group(1)).is_file():
                        return Path(m.group(1))
                except OSError:
                    continue
        except Exception:
            pass
        for cand_name in ("msedge", "chrome", "yandex", "firefox", "opera"):
            p = _resolve_program(cand_name)
            if p is not None:
                return p
        return None
    for cand_name in ("chrome", "firefox", "msedge", "yandex", "opera"):
        p = _resolve_program(cand_name)
        if p is not None:
            return p
    w = shutil_which("xdg-open")
    return Path(w) if w else None


def _resolve_program(program: str) -> Path | None:
    """Ищет программу: путь / имя в PATH / папка Windows или Linux-кандидаты."""
    name = _norm_program_name(program)
    if name == "browser":
        return _find_default_browser()
    p = _norm(program)
    if p.is_file():
        return p
    which = shutil_which(str(name)) or shutil_which(str(program))
    if which:
        return Path(which)
    if _is_windows():
        for tmpl in _COMMON_EXE_PATHS.get(name, []):
            cand = Path(_expand_win_path(tmpl))
            if cand.is_file():
                return cand
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        lfw = os.environ.get("LOCALAPPDATA", "")
        for base in (pf, pf86, lfw):
            if not base:
                continue
            cand = Path(base) / str(name) / f"{name}.exe"
            if cand.is_file():
                return cand
    else:
        for cand_bin in _LINUX_PROGRAM_CANDIDATES.get(name, []):
            w = shutil_which(cand_bin)
            if w:
                return Path(w)
    return None


def shutil_which(name: str) -> str | None:
    from shutil import which
    try:
        return which(name)
    except Exception:
        return None


def is_process_running(name: str) -> tuple[bool, list[int]]:
    """Проверка по «диспетчеру задач»: реально ли запущен процесс с таким именем.

    Возвращает (запущен ли, список PID). Сначала psutil, без него — tasklist.
    Нужна, чтобы отвечать «уже открыт» только по-честному, а не по памяти мозга.
    """
    target = str(name or "").strip().lower().removesuffix(".exe")
    if not target:
        return False, []
    if psutil is not None:
        pids: list[int] = []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                pname = (p.info.get("name") or "").lower().removesuffix(".exe")
                if pname == target:
                    pids.append(int(p.info.get("pid") or 0))
            except Exception:
                continue
        pids = [p for p in pids if p]
        if pids:
            return True, pids
        return False, []
    if _is_windows():
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {target}.exe", "/NH", "/FO", "CSV"],
                capture_output=True, text=True, timeout=10)
            found: list[int] = []
            for line in (out.stdout or "").splitlines():
                parts = [x.strip().strip('"') for x in line.split(",")]
                if len(parts) >= 2 and parts[0].lower().startswith(target):
                    try:
                        found.append(int(parts[1]))
                    except ValueError:
                        pass
            return bool(found), found
        except Exception:
            return False, []
    else:
        pgrep = shutil_which("pgrep")
        if pgrep:
            try:
                out = subprocess.run([pgrep, "-x", target], capture_output=True, text=True, timeout=5)
                found = [int(x) for x in (out.stdout or "").split() if x.isdigit()]
                return bool(found), found
            except Exception:
                pass
    return False, []


def _launch_calc() -> str | None:
    """Запуск калькулятора на Windows или Linux (или встроенный HTML в браузере)."""
    if not _is_windows():
        exe = _resolve_program("calc")
        if exe is not None:
            try:
                subprocess.Popen([str(exe)])
                return f"Калькулятор запущен ({exe.name})."
            except Exception:
                pass
        html_calc = _resource_file("assets", "calculator.html")
        if html_calc.exists():
            try:
                webbrowser.open(html_calc.as_uri())
                return "Открыл встроенный калькулятор в браузере."
            except Exception:
                pass
        return None
    appid = ""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-StartApps | Where-Object { $_.Name -match "
             "'(?i)калькулятор|calculator' } | Select-Object -First 1 "
             "-ExpandProperty AppID"],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        appid = (out.stdout or "").strip()
    except Exception:
        appid = ""
    if appid:
        try:
            subprocess.Popen(["explorer.exe", f"shell:appsFolder\\{appid}"])
            return "Калькулятор запущен (приложение Windows из меню «Пуск»)."
        except Exception:
            pass
    wcalc = shutil_which("calc.exe")
    if wcalc:
        try:
            subprocess.Popen([wcalc])
            return "Калькулятор запущен (calc.exe)."
        except Exception:
            pass
    html_calc = _resource_file("assets", "calculator.html")
    if html_calc.exists():
        try:
            startfile = getattr(os, "startfile", None)
            if startfile is not None:
                startfile(str(html_calc))
            else:
                import webbrowser
                webbrowser.open(html_calc.as_uri())
            return ("Приложение «Калькулятор» в этой Windows не установлено — "
                    "открыл встроенный калькулятор в браузере. Если хотите обычный: "
                    "Microsoft Store → набрать «Калькулятор» → Установить, после "
                    "этого фраза «открой калькулятор» заработает напрямую.")
        except Exception:
            pass
    return ("Приложение «Калькулятор» не установлено — поэтому Windows показывала "
            "ошибку «Вам потребуется новое приложение…ms-calculator». Установите "
            "«Калькулятор» из Microsoft Store, либо скажите «открой калькулятор в "
            "браузере» — открою встроенный.")


def _open_folder(path: Path) -> str:
    """Открывает ПАПКУ в проводнике (Windows) или файловом менеджере."""
    p = Path(path)
    try:
        startfile = getattr(os, "startfile", None)
        if startfile is not None:
            startfile(str(p))
            return f"Папка открыта: {p}"
        subprocess.Popen(["xdg-open", str(p)])
        return f"Папка открыта: {p}"
    except Exception as e:
        return f"Не удалось открыть папку «{p}»: {e}"


def _win_drive_guess(raw: str) -> str:
    """«C/games», «c\\games», «c:/games» → «C:\\games» (хозяин пишет как попало)."""
    t = str(raw or "").strip().strip("\"'")
    m = re.match(r"^([a-zа-яё])[:]?[\\/](.*)$", t, re.IGNORECASE)
    if not m:
        return t
    drive, rest = m.group(1).upper(), m.group(2).replace("/", "\\").strip("\\")
    return f"{drive}:\\{rest}" if rest else f"{drive}:\\"


def start_program(program: str, arguments: str = "") -> str:
    """Запустить программу по имени или пути; папка откроется в проводнике."""
    raw = str(program or "").strip()
    name = _norm_program_name(raw)
    # калькулятор — особый случай: calc.exe в современных Windows часто лишь
    # заглушка, запускаем по-настоящему (UWP → calc.exe → встроенный в браузере)
    if name == "calc":
        res = _launch_calc()
        if res is not None:
            return res
    # пути с любыми слэшами приводим к/windows-виду («C/games» → «C:\games»)
    candidate = _win_drive_guess(raw) if re.match(r"^[a-zа-яё]:?[\\/]", raw, re.IGNORECASE) else raw
    cpath = Path(candidate)
    if cpath.is_dir():
        return _open_folder(cpath)
    exe = _resolve_program(raw)
    if exe is None:
        # браузера нет — ищем системный браузер по умолчанию и запускаем напрямую
        # (НИКОГДА не вызываем os.startfile("about:blank"), т.к. Windows Store
        # ругается на незарегистрированный протокол «about»)
        if name in _BROWSER_NAMES:
            fallback_browser = _find_default_browser()
            if fallback_browser is not None:
                exe = fallback_browser
            else:
                try:
                    if webbrowser.open("https://duckduckgo.com"):
                        return "Открыл браузер по умолчанию."
                except Exception:
                    pass
    if exe is None:
        # ссылка на приложение магазина («ms-calculator:») — но НЕ дисковый путь
        if (":" in raw and not re.match(r"^[a-zа-яё]:[\\/]", raw, re.IGNORECASE)
                and not cpath.exists() and not Path(raw).exists()):
            return (f"«{raw}» — это ссылка на приложение из магазина Windows, "
                    "а оно не установлено. Откройте Microsoft Store и установите "
                    "его (например, «Калькулятор» от Microsoft), либо назовите "
                    "путь к .exe — запущу напрямую.")
        looks_like_path = bool(re.search(r"[\\/]", raw)) or re.match(
            r"^[a-zа-яё]:", raw, re.IGNORECASE)
        if looks_like_path:
            return (f"Пути «{candidate}» нет на диске. Проверьте, как он пишется; "
                    f"если нужно — скажите «создай папку {candidate}», и я её создам "
                    "и открою.")
        return (f"Программа «{program}» не найдена: ни файла, ни в PATH, ни в Program Files. "
                "Уточните полный путь к .exe и попробуйте снова.")
    argv = [str(exe)]
    args = str(arguments or "").strip()
    if args:
        try:
            argv += shlex.split(args, posix=False)
        except ValueError:
            argv += args.split()
    try:
        if name in _BROWSER_NAMES and not args and exe.name.lower() == "xdg-open":
            argv = [str(exe), "https://duckduckgo.com"]
        proc = subprocess.Popen(argv, cwd=str(exe.parent))
        return f"Программа запущена: {exe.name} (PID {proc.pid})."
    except Exception as e:
        return f"Не удалось запустить «{program}»: {e}"


def start_program_risk(args: dict) -> str:
    """Без аргументов запуск безопасен; с аргументами — требует подтверждения."""
    return "confirm" if str((args or {}).get("arguments") or "").strip() else "safe"


def start_program_details(args: dict) -> list[str]:
    rows = [f"Программа: {args.get('program', '')}"]
    exe = _resolve_program(str(args.get("program", "")))
    rows.append(f"Найдена как: {exe}" if exe else "Файл не найден — запуск окончится ошибкой")
    if str(args.get("arguments") or "").strip():
        rows.append(f"Аргументы: {args['arguments']}")
    return rows


# ---------------------------------------------------------------- соединения

def list_connections(limit: int = 30) -> str:
    """Активные сетевые соединения компьютера (кто с кем говорит сейчас)."""
    if psutil is None:
        return ("Библиотека psutil недоступна. В собранном Ной.exe библиотеки "
                "зашиты; из исходников поставьте библиотеки из requirements.txt "
                "вашим менеджером пакетов.")
    try:
        cons = psutil.net_connections(kind="inet")
    except Exception as e:
        return (f"Не удалось получить соединения ({e.__class__.__name__}). "
                "На части систем нужны права администратора.")
    rows = []
    for c in cons:
        if c.status != psutil.CONN_ESTABLISHED or not c.raddr:
            continue
        name = ""
        try:
            if c.pid:
                name = psutil.Process(c.pid).name()
        except Exception:
            pass
        rows.append(f"{name or 'процесс ?'} (PID {c.pid or '?'}) — "
                    f"{c.laddr.ip if c.laddr else '?'}:{c.laddr.port if c.laddr else '?'} "
                    f"→ {c.raddr.ip}:{c.raddr.port}")
    if not rows:
        return "Активных соединений (ESTABLISHED) сейчас нет — тишина в сети."
    limit = max(5, min(int(limit or 30), 100))
    shown = rows[:limit]
    extra = f"\n…и ещё {len(rows) - len(shown)} соединений." if len(rows) > limit else ""
    return (f"Активные соединения ({len(rows)} шт., только установленные):\n"
            + "\n".join(f"  - {r}" for r in shown) + extra)


# ---------------------------------------------------------------- процессы

def list_processes(limit: int = 25) -> str:
    """Список запущенных процессов (самые прожорливые по памяти)."""
    if psutil is None:
        return ("Библиотека psutil недоступна. В собранном Ной.exe библиотеки "
                "зашиты; из исходников поставьте библиотеки из requirements.txt "
                "вашим менеджером пакетов.")
    limit = max(5, min(int(limit or 25), 100))
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            info = p.info
            mem = info["memory_info"].rss if info.get("memory_info") else 0
            procs.append((info["pid"], info["name"] or "?", mem))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda x: x[2], reverse=True)
    total = len(procs)
    lines = [f"Процессов всего: {total}. Топ-{min(limit, total)} по памяти:"]
    for pid, name, mem in procs[:limit]:
        lines.append(f"  PID {pid:>7} — {name} — {_fmt_size(mem)}")
    return "\n".join(lines)


def _find_processes(pid: int | None, name: str | None):
    found = []
    if pid:
        try:
            found.append(psutil.Process(int(pid)))
        except (psutil.NoSuchProcess, ValueError):
            pass
    elif name and psutil is not None:
        target = str(name).lower().removesuffix(".exe")
        for p in psutil.process_iter(["pid", "name"]):
            try:
                pname = (p.info["name"] or "").lower().removesuffix(".exe")
                if pname == target:
                    found.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    return found


def close_process(pid: int = 0, name: str = "") -> str:
    """Завершить процесс по PID или имени (сначала мягко, затем жёстко)."""
    if psutil is None:
        return "Библиотека psutil недоступна."
    targets = _find_processes(int(pid) if pid else None, name)
    if not targets:
        return f"Процесс не найден: PID={pid or '-'} имя={name or '-'}. Посмотри список через list_processes."
    closed, failed = [], []
    for p in targets:
        try:
            pname = p.name()
            p.terminate()
            try:
                p.wait(timeout=4)
            except psutil.TimeoutExpired:
                p.kill()
                p.wait(timeout=4)
            closed.append(f"{pname} (PID {p.pid})")
        except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
            failed.append(f"PID {p.pid}: {e}")
    parts = []
    if closed:
        parts.append("Завершены: " + ", ".join(closed))
    if failed:
        parts.append("Не удалось: " + "; ".join(failed))
    return ". ".join(parts) if parts else "Ничего не сделано."


def close_process_details(args: dict) -> list[str]:
    pid, name = args.get("pid") or 0, str(args.get("name") or "")
    rows = [f"Цель: {'PID ' + str(pid) if pid else 'имя ' + name}"]
    if psutil is not None:
        found = _find_processes(int(pid) if pid else None, name)
        rows.append("Найдены процессы: " + (", ".join(f"{p.pid}" for p in found) if found else "не найдены"))
    rows.append("Процесс будет закрыт (несохранённые данные могут пропасть)")
    return rows


# ---------------------------------------------------------------- PowerShell

def run_powershell(command: str, timeout: int = 60) -> str:
    """Выполнить команду PowerShell и вернуть вывод."""
    if not _is_windows():
        return _ps_error()
    cmd = str(command or "").strip()
    if not cmd:
        return "Ошибка: пустая команда."
    timeout = max(5, min(int(timeout or 60), 300))
    full = "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + cmd
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", full],
            capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"Ошибка: команда не завершилась за {timeout} с и была остановлена."
    except FileNotFoundError:
        return "Ошибка: PowerShell не найден в системе."

    def _dec(b: bytes) -> str:
        for enc in ("utf-8", "cp1251", "cp866"):
            try:
                return b.decode(enc)
            except UnicodeDecodeError:
                continue
        return b.decode("utf-8", errors="replace")

    out, err = _dec(r.stdout).strip(), _dec(r.stderr).strip()
    if len(out) > 4000:
        out = out[:4000] + " …(обрезано)"
    parts = []
    if out:
        parts.append(out)
    if err:
        parts.append("ОШИБКИ:\n" + err[:2000])
    if not parts:
        parts.append("(команда выполнена, вывод пуст)" if r.returncode == 0
                     else f"(команда завершилась с кодом {r.returncode})")
    return "\n".join(parts)


def run_powershell_details(args: dict) -> list[str]:
    return ["Команда PowerShell:", str(args.get("command", ""))[:600]]


def run_shell(command: str, timeout: int = 60) -> str:
    """Выполнить команду системной оболочки (Windows PowerShell или Linux bash)."""
    if _is_windows():
        return run_powershell(command, timeout=timeout)
    cmd = str(command or "").strip()
    if not cmd:
        return "Ошибка: пустая команда."
    timeout = max(5, min(int(timeout or 60), 300))
    shell_bin = shutil_which("bash") or "/bin/sh"
    try:
        r = subprocess.run([shell_bin, "-lc", cmd], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"Ошибка: команда не завершилась за {timeout} с и была оставлена."
    except Exception as e:
        return f"Ошибка запуска shell: {e}"
    out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
    err = (r.stderr or b"").decode("utf-8", errors="replace").strip()
    if len(out) > 4000:
        out = out[:4000] + " …(обрезано)"
    parts = []
    if out:
        parts.append(out)
    if err:
        parts.append("ОШИБКИ:\n" + err[:2000])
    if not parts:
        parts.append("(команда выполнена, вывод пуст)" if r.returncode == 0
                     else f"(команда завершилась с кодом {r.returncode})")
    return "\n".join(parts)


def run_shell_details(args: dict) -> list[str]:
    kind = "PowerShell" if _is_windows() else "bash"
    return [f"Команда {kind}:", str(args.get("command", ""))[:600]]


# ---------------------------------------------------------------- скриншот

def take_screenshot(save_path: str = "") -> str:
    """Сделать снимок всего экрана и сохранить в PNG (Windows и Linux)."""
    if save_path:
        p = _norm(save_path)
        if p.suffix.lower() != ".png":
            p = p.with_suffix(".png")
    else:
        folder = DATA_DIR / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / f"shot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        p = p.with_name(f"{p.stem}_{datetime.now().strftime('%H%M%S')}{p.suffix}")

    if not _is_windows():
        # Linux / POSIX: mss+Pillow (X11), либо grim (Wayland) / gnome-screenshot / scrot / import
        try:
            import mss
            from PIL import Image
            with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                mon = sct.monitors[0] if len(sct.monitors) > 0 else sct.monitors[1]
                raw = sct.grab(mon)
                img = Image.frombytes("RGB", raw.size, raw.rgb)
                img.save(str(p), format="PNG")
                return f"Скриншот сохранён: {p} ({raw.width}x{raw.height}, {_fmt_size(p.stat().st_size)})"
        except Exception:
            pass
        for tool_cmd in (
            ("grim", [str(p)]),
            ("gnome-screenshot", ["-f", str(p)]),
            ("scrot", [str(p)]),
            ("import", ["-window", "root", str(p)]),
        ):
            exe = shutil_which(tool_cmd[0])
            if exe:
                try:
                    subprocess.run([exe, *tool_cmd[1]], capture_output=True, timeout=20)
                    if p.exists():
                        return f"Скриншот сохранён ({tool_cmd[0]}): {p} ({_fmt_size(p.stat().st_size)})"
                except Exception:
                    pass
        return ("Не удалось сделать скриншот на Linux: установите mss+Pillow (для X11) "
                "или grim / gnome-screenshot / scrot (для Wayland/X11).")
    if _is_windows():
        try:
            import mss
            from PIL import Image
            with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                mon = sct.monitors[0]
                raw = sct.grab(mon)
                Image.frombytes("RGB", raw.size, raw.rgb).save(str(p), "PNG")
                if p.exists():
                    return f"Скриншот сохранён: {p} ({raw.width}x{raw.height}, {_fmt_size(p.stat().st_size)})"
        except Exception:
            pass
    script = (
        "Add-Type -TypeDefinition 'using System.Runtime.InteropServices;"
        "public static class Dpi { [DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware(); }'; "
        "[void][Dpi]::SetProcessDPIAware(); "
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
        "$g=[System.Drawing.Graphics]::FromImage($bmp); "
        f"$g.CopyFromScreen($b.Left,$b.Top,0,0,$bmp.Size); "
        f"$bmp.Save('{str(p).replace(chr(39), chr(39)*2)}',[System.Drawing.Imaging.ImageFormat]::Png); "
        "Write-Output \"$($b.Width)x$($b.Height)\""
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, timeout=30,
        )
        size = r.stdout.decode("utf-8", errors="replace").strip() or "?x?"
        if Path(p).exists():
            return f"Скриншот сохранён: {p} ({size}, {_fmt_size(Path(p).stat().st_size)})"
        return f"Ошибка: файл не создан. {r.stderr.decode('utf-8', errors='replace')[:300]}"
    except Exception as e:
        return f"Ошибка скриншота: {e}"


# ---------------------------------------------------------------- браузер и буфер

def open_url(url: str) -> str:
    """Открыть ссылку в браузере по умолчанию (с проверкой белых списков)."""
    u = str(url or "").strip()
    if not u:
        return "Ошибка: пустой адрес."
    if not u.lower().startswith(("http://", "https://", "file://")):
        u = "https://" + u
    if u.lower().startswith(("http://", "https://")):
        try:
            from noah.supervisor import guard_outbound_url
            ok_wl, msg_wl = guard_outbound_url(u)
            if not ok_wl:
                return msg_wl
        except Exception:
            pass
    try:
        ok = webbrowser.open(u)
        return f"Открыл в браузере: {u}" if ok else f"Не удалось открыть: {u}"
    except Exception as e:
        return f"Ошибка открытия ссылки: {e}"


def _ps_run(cmd: str, timeout: int = 20) -> str:
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
        capture_output=True, timeout=timeout,
    )
    return r.stdout.decode("utf-8", errors="replace").strip()


# ---------------------------------------------------------------- громкость и система

def set_volume(level: int) -> str:
    """Установить общую громкость системы (0–100, Windows и Linux)."""
    try:
        level = max(0, min(100, int(level)))
    except (TypeError, ValueError):
        return "Ошибка: уровень громкости должен быть числом 0–100."
    if not _is_windows():
        wpctl = shutil_which("wpctl")
        if wpctl:
            try:
                subprocess.run([wpctl, "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], capture_output=True, timeout=5)
                r = subprocess.run([wpctl, "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level / 100.0:.2f}"], capture_output=True, timeout=5)
                if r.returncode == 0:
                    return f"Громкость установлена на {level}% (PipeWire)."
            except Exception:
                pass
        pactl = shutil_which("pactl")
        if pactl:
            try:
                subprocess.run([pactl, "set-sink-mute", "@DEFAULT_SINK@", "0"], capture_output=True, timeout=5)
                r = subprocess.run([pactl, "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"], capture_output=True, timeout=5)
                if r.returncode == 0:
                    return f"Громкость установлена на {level}% (PulseAudio)."
            except Exception:
                pass
        amixer = shutil_which("amixer")
        if amixer:
            try:
                r = subprocess.run([amixer, "-D", "pulse", "sset", "Master", f"{level}%", "unmute"], capture_output=True, timeout=5)
                if r.returncode != 0:
                    r = subprocess.run([amixer, "sset", "Master", f"{level}%"], capture_output=True, timeout=5)
                if r.returncode == 0:
                    return f"Громкость установлена на {level}% (ALSA)."
            except Exception:
                pass
        return ("Не удалось управлять громкостью на Linux: не найдены wpctl (PipeWire), "
                "pactl (PulseAudio) или amixer (ALSA).")
    try:  # pycaw — только Windows, ленивый импорт
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        device = AudioUtilities.GetSpeakers()
        # pycaw's current AudioDevice exposes EndpointVolume directly;
        # retain the Activate path for older IMMDevice versions.
        volume = getattr(device, "EndpointVolume", None)
        if volume is None:
            interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
        volume.SetMasterVolumeLevelScalar(level / 100.0, None)
        muted = volume.GetMute()
        if muted:
            volume.SetMute(False, None)
        return (f"Громкость установлена на {level}%"
                + (" (снято беззвучие)" if muted else "") + ".")
    except ImportError:
        return ("Не удалось управлять громкостью: нет библиотеки pycaw. "
                "В собранном Ной.exe библиотеки зашиты — если запускаете "
                "из исходников, поставьте библиотеки из requirements.txt "
                "в окружение (.venv) вашим менеджером пакетов.")
    except Exception as e:
        return f"Ошибка управления громкостью: {e}"


def battery_status() -> str:
    """Состояние батареи (на ПК без батареи — сообщит об этом)."""
    if psutil is None:
        return "Библиотека psutil недоступна."
    try:
        bat = psutil.sensors_battery()
    except (AttributeError, NotImplementedError):
        bat = None
    if bat is None:
        return "Батарея не найдена — похоже, это стационарный компьютер."
    state = "от сети (заряжается)" if bat.power_plugged else "от батареи"
    return f"Заряд: {round(bat.percent)}%. Питание: {state}."


def network_info() -> str:
    """Имя компьютера, IP-адреса и счётчики трафика."""
    lines = [f"Имя компьютера: {socket.gethostname()}"]
    if psutil is not None:
        try:
            for iface, addrs in psutil.net_if_addrs().items():
                if iface.lower().startswith(("lo", "loopback")):
                    continue
                for a in addrs:
                    if a.family == socket.AF_INET:
                        lines.append(f"  {iface}: {a.address}")
            io = psutil.net_io_counters()
            lines.append(f"Трафик за всё время: отправлено {_fmt_size(io.bytes_sent)}, "
                         f"получено {_fmt_size(io.bytes_recv)}")
        except Exception as e:
            lines.append(f"(ошибка чтения сети: {e})")
    else:
        lines.append("(psutil недоступна — детали сети пропущены)")
    return "\n".join(lines)


def empty_recycle_bin() -> str:
    """Очистить корзину (Windows и Linux XDG Trash, необратимо)."""
    if not _is_windows():
        gio = shutil_which("gio")
        if gio:
            try:
                r = subprocess.run([gio, "trash", "--empty"], capture_output=True, timeout=30)
                if r.returncode == 0:
                    return "Корзина Linux очищена (gio trash)."
            except Exception:
                pass
        trash_root = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "Trash"
        removed = 0
        for sub in ("files", "info"):
            d = trash_root / sub
            if d.is_dir():
                for entry in d.iterdir():
                    try:
                        if entry.is_dir() and not entry.is_symlink():
                            shutil.rmtree(entry, ignore_errors=True)
                        else:
                            entry.unlink(missing_ok=True)
                        removed += 1
                    except Exception:
                        pass
        return f"Корзина Linux очищена (удалено объектов: {removed})." if removed else "Корзина Linux уже пуста."
    try:
        out = _ps_run("Clear-RecycleBin -Force -ErrorAction SilentlyContinue; Write-Output OK", timeout=60)
        return "Корзина очищена." if "OK" in out else "Корзина очищена (с предупреждениями)."
    except Exception as e:
        return f"Ошибка очистки корзины: {e}"


# ---------------------------------------------------------------- автозапуск

def _startup_dir() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def autostart_bat_path() -> Path:
    return _startup_dir() / "noah_autostart.bat"


def _find_pythonw() -> str | None:
    candidates = [
        # v0.13.0: установленный Ной несёт СВОЙ скрытый Python в runtime\
        BASE_DIR / "runtime" / "pythonw.exe",
        Path(sys.executable).with_name("pythonw.exe"),
        BASE_DIR / ".venv" / "Scripts" / "pythonw.exe",
        BASE_DIR / "venv" / "Scripts" / "pythonw.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def autostart_desktop_path() -> Path:
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_home / "autostart" / "noah.desktop"


def _find_linux_python() -> str:
    for cand in (
        BASE_DIR / ".venv" / "bin" / "python3",
        BASE_DIR / ".venv" / "bin" / "python",
        BASE_DIR / "venv" / "bin" / "python3",
    ):
        if cand.is_file():
            return str(cand)
    return sys.executable or "python3"


def autostart_enabled() -> bool:
    if _is_windows():
        return autostart_bat_path().exists()
    return autostart_desktop_path().exists()


def setup_autostart(enable: bool = True) -> str:
    """Включить/выключить автозапуск Ной вместе с ОС (Windows Startup или Linux XDG autostart)."""
    if not _is_windows():
        desktop = autostart_desktop_path()
        if not enable:
            if desktop.exists():
                desktop.unlink()
                return "Автозапуск Ной в Linux выключен."
            return "Автозапуск и так был выключен."
        desktop.parent.mkdir(parents=True, exist_ok=True)
        py = _find_linux_python()
        icon = _resource_file("Noah.png")
        exec_line = (
            f"\"{sys.executable}\" --hidden"
            if getattr(sys, "frozen", False)
            else f"\"{py}\" \"{BASE_DIR / 'run_noah.py'}\" --hidden"
        )
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Noah AI Assistant\n"
            "Name[ru]=Ной — локальный ИИ-ассистент\n"
            f"Exec={exec_line}\n"
            f"Path={BASE_DIR}\n"
            + (f"Icon={icon}\n" if icon.exists() else "")
            + "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        desktop.write_text(content, encoding="utf-8")
        return f"Автозапуск Ной в Linux включён ({desktop})."
    bat = autostart_bat_path()
    if not enable:
        if bat.exists():
            bat.unlink()
            return "Автозапуск Ной выключен."
        return "Автозапуск и так был выключен."
    # v0.11.1: автозапуск больше не требует install.bat (его больше нет).
    # Собранный Ной.exe стартует сам себя (--hidden); запуск из исходников —
    # через pythonw.exe из окружения .venv (создаётся один раз руками).
    bat.parent.mkdir(parents=True, exist_ok=True)
    if getattr(sys, "frozen", False):
        content = f"@echo off\r\nstart \"\" \"{sys.executable}\" --hidden\r\n"
        bat.write_text(content, encoding="utf-8")
        return (f"Автозапуск включён: Ной.exe будет стартовать скрыто "
                f"при входе в Windows ({bat}).")
    pyw = _find_pythonw()
    if pyw is None:
        return ("Ошибка: не найден pythonw.exe (скрытый Python). Если Ной "
                "установлен установщиком — он повреждён, установите Ной "
                "заново. Если вы запускаете из исходников — создайте "
                "окружение .venv и поставьте requirements.txt вашим "
                "менеджером пакетов, после этого автозапуск включится.")
    content = (
        "@echo off\r\n"
        f"cd /d \"{BASE_DIR}\"\r\n"
        f"start \"\" \"{pyw}\" \"{BASE_DIR / 'run_noah.py'}\" --hidden\r\n"
    )
    bat.write_text(content, encoding="utf-8")
    return f"Автозапуск включён: Ной будет стартовать скрыто при входе в Windows ({bat})."


def setup_autostart_details(args: dict) -> list[str]:
    enable = bool(args.get("enable", True))
    target = autostart_bat_path() if _is_windows() else autostart_desktop_path()
    if enable:
        return ["Ной будет автоматически запускаться (скрыто, в трее) при входе в систему.",
                f"Файл автозапуска: {target}"]
    return ["Файл автозапуска будет удалён, Ной перестанет стартовать сам."]


# ---------------------------------------------------------------- регистрация

register(Action(
    name="start_program",
    description="Запустить программу по имени (например «notepad», «chrome») или полному пути к .exe.",
    parameters={
        "type": "object",
        "properties": {
            "program": {"type": "string", "description": "Имя или путь к программе"},
            "arguments": {"type": "string", "description": "Аргументы командной строки (опционально)"},
        },
        "required": ["program"],
    },
    risk=start_program_risk,
    func=start_program,
    details_fn=start_program_details,
))

# ---------------------------------------------------------------- единый фасад `system` (v0.34.0)
# v0.34.0 «Оптимизация количества»: системная информация объединена в
# ОДНО действие `system` (ранее — 6 отдельных: system_info, disk_space,
# current_time, battery_status, network_info, list_processes).

def system(action: str = "status", limit: int = 0) -> str:
    """Единый фасад системной информации (под-действия, все safe).

      status   — сведения о системе (ОС, процессор, память);
      disk     — свободное место на дисках;
      time     — текущие дата и время;
      battery  — заряд батареи;
      network  — активные сетевые соединения;
      processes— список процессов (по limit).
    """
    from noah.actions.files import disk_space, current_time, system_info
    a = str(action or "status").strip().lower()
    if a in ("status", "system_info"):
        return system_info()
    if a == "disk":
        return disk_space()
    if a in ("time", "current_time"):
        return current_time()
    if a == "battery":
        return battery_status()
    if a == "network":
        return network_info()
    if a in ("processes", "list_processes"):
        return list_processes(limit=limit or 20)
    return (f"Система: неизвестное под-действие «{a}». "
            "Доступны: status, disk, time, battery, network, processes.")


register(Action(
    name="system",
    description="Системная информация: сведения, место на дисках, время, "
                "батарея, сеть, процессы.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status/disk/time/battery/network/processes.", "default": "status"},
            "limit": {"type": "integer", "description": "Лимит процессов."},
        },
        "required": [],
    },
    risk="safe",
    func=system,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'status')}"],
))

register(Action(
    name="close_process",
    description="Завершить процесс по PID или точному имени (например chrome.exe). Требует подтверждения.",
    parameters={
        "type": "object",
        "properties": {
            "pid": {"type": "integer", "description": "PID процесса (или используйте name)"},
            "name": {"type": "string", "description": "Точное имя процесса, напр. notepad.exe"},
        },
    },
    risk="confirm",
    func=close_process,
    details_fn=close_process_details,
))

register(Action(
    name="run_powershell",
    description="Выполнить команду PowerShell на ПК пользователя. Для настроек системы, сервиса, реестра и всего остального.",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Команда PowerShell"},
            "timeout": {"type": "integer", "description": "Таймаут в секундах (по умолчанию 60)"},
        },
        "required": ["command"],
    },
    risk="confirm",
    func=run_powershell,
    details_fn=run_powershell_details,
))

register(Action(
    name="take_screenshot",
    description="Сделать снимок всего экрана и сохранить в PNG.",
    parameters={
        "type": "object",
        "properties": {
            "save_path": {"type": "string", "description": "Куда сохранить (опционально; по умолчанию в папку Ной)"},
        },
    },
    risk="safe",
    func=take_screenshot,
))

register(Action(
    name="open_url",
    description="Открыть ссылку в браузере по умолчанию.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Адрес сайта"},
        },
        "required": ["url"],
    },
    risk="safe",
    func=open_url,
))

register(Action(
    name="set_volume",
    description="Установить общую громкость системы в процентах (0–100, Windows/Linux).",
    parameters={
        "type": "object",
        "properties": {
            "level": {"type": "integer", "description": "Уровень 0–100"},
        },
        "required": ["level"],
    },
    risk="safe",
    func=set_volume,
))

register(Action(
    name="empty_recycle_bin",
    description="Очистить корзину (Windows или Linux Trash, необратимо).",
    parameters={"type": "object", "properties": {}},
    risk="confirm",
    func=empty_recycle_bin,
))

register(Action(
    name="setup_autostart",
    description="Включить или выключить автозапуск Ной вместе с ОС (Windows Startup или Linux XDG autostart).",
    parameters={
        "type": "object",
        "properties": {
            "enable": {"type": "boolean", "description": "true — включить, false — выключить"},
        },
        "required": ["enable"],
    },
    risk="confirm",
    func=setup_autostart,
    details_fn=setup_autostart_details,
))

register(Action(
    name="run_shell",
    description="Выполнить команду системной оболочки (PowerShell на Windows, bash на Linux/macOS).",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "Команда оболочки"},
            "timeout": {"type": "integer", "description": "Таймаут в секундах (5–300)"},
        },
        "required": ["command"],
    },
    risk="confirm",
    func=run_shell,
    details_fn=run_shell_details,
))

# ------------------------------------------------- экран и питание (Фаза 4)

def lock_screen() -> str:
    """Заблокировать экран (Windows Win+L или Linux loginctl/xdg-screensaver)."""
    if not _is_windows():
        for cmd in (
            ("loginctl", ["lock-session"]),
            ("xdg-screensaver", ["lock"]),
            ("dm-tool", ["lock"]),
            ("gnome-screensaver-command", ["-l"]),
        ):
            exe = shutil_which(cmd[0])
            if exe:
                try:
                    r = subprocess.run([exe, *cmd[1]], capture_output=True, timeout=10)
                    if r.returncode == 0:
                        return f"Экран заблокирован ({cmd[0]})."
                except Exception:
                    pass
        return "Не удалось заблокировать экран на Linux: не найдены loginctl/xdg-screensaver/dm-tool."
    try:
        subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"],
                       capture_output=True, timeout=10)
        return "Экран заблокирован."
    except Exception as e:
        return f"Ошибка блокировки экрана: {e}"


def sleep_pc() -> str:
    """Усыпить компьютер (ждущий режим, Windows или Linux systemd)."""
    if not _is_windows():
        for cmd in (
            ("systemctl", ["suspend"]),
            ("loginctl", ["suspend"]),
        ):
            exe = shutil_which(cmd[0])
            if exe:
                try:
                    subprocess.Popen([exe, *cmd[1]])
                    return f"Укладываю компьютер спать ({cmd[0]} suspend)."
                except Exception:
                    pass
        return "Не удалось перевести Linux в сон: не найдены systemctl или loginctl."
    try:
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState 0,1,0"])
        return "Укладываю компьютер спать."
    except Exception as e:
        return f"Ошибка перехода в сон: {e}"


def sleep_pc_details(args: dict) -> list[str]:
    return ["Компьютер перейдёт в ждущий режим (сна) прямо сейчас.",
            "Работа программ сохранится, но экран и железо уснут."]


register(Action(
    name="lock_screen",
    description="Заблокировать экран (Win+L на Windows или блокировка сессии Linux).",
    parameters={"type": "object", "properties": {}},
    risk="confirm",
    func=lock_screen,
))

register(Action(
    name="sleep_pc",
    description="Усыпить компьютер (ждущий режим).",
    parameters={"type": "object", "properties": {}},
    risk="confirm",
    func=sleep_pc,
    details_fn=sleep_pc_details,
))

register(Action(
    name="list_connections",
    description="Активные сетевые соединения компьютера: какой процесс с каким "
                "адресом связан прямо сейчас (ответ на «что у меня ходит в сеть»).",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Сколько строк показать (5-100)"},
        },
    },
    risk="safe",
    func=list_connections,
))


# ------------------------------------------------- бэкапы и откат Ноя

def noah_backup(action: str = "list", name: str = "", tag: str = "") -> str:
    """Управление бэкапами и откатом Ноя: list | status | create | restore."""
    from noah import __version__, backup as bak

    act = str(action or "list").strip().lower()
    root = bak.resolve_backup_root()
    if act in ("list", "status"):
        items = bak.list_backups(root)
        bh = bak.get_boot_health(root)
        lines = [
            f"Корень бэкапов Ноя: {root}",
            f"Аварийных запусков подряд: {bh.get('consecutive_failures', 0)} · "
            f"последний автооткат: {bh.get('last_auto_rollback') or 'нет'}",
        ]
        if not items:
            lines.append("Сохранённых бэкапов пока нет.")
        else:
            lines.append(f"Бэкапов: {len(items)} (лимит авторотации: {bak.MAX_AUTO_KEEP}):")
            for idx, it in enumerate(items[:10], 1):
                sz = round(int(it.get("size") or 0) / (1024 * 1024), 2)
                lines.append(f"  {idx}. {it['name']} ({sz} МБ)")
        return "\n".join(lines)
    if act == "create":
        p = bak.create_backup(root, tag=str(tag or "manual"), version=__version__)
        bak.rotate(root, keep=bak.MAX_AUTO_KEEP)
        return f"Бэкап Ноя создан: {p.name} (в {p.parent})."
    if act in ("restore", "rollback"):
        items = bak.list_backups(root)
        target = str(name or "").strip()
        if not target or target in ("latest", "last", "последний"):
            for it in items:
                zp = bak.backups_dir(root) / str(it.get("name") or "")
                if zp.is_file() and bak.is_valid_backup(zp):
                    target = str(it["name"])
                    break
        if not target:
            return "Не найден ни один валидный бэкап Ноя для отката."
        if not bak.request_restore(root, target):
            return f"Не удалось запланировать откат: бэкап «{target}» не найден или повреждён."
        return (
            f"Откат к бэкапу «{target}» запланирован ({bak.MARKER}) и "
            "автоматически применится при следующем старте Ноя ДО открытия базы данных."
        )
    return "Неизвестное action для noah_backup. Используйте: list, status, create, restore."


register(Action(
    name="noah_backup",
    description="Бэкапы и откат данных/настроек Ноя: action='list'|'status'|'create'|'restore', "
                "необязательно name='<архив.zip>' или 'latest'.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "status", "create", "restore"]},
            "name": {"type": "string", "description": "Имя zip-бэкапа или 'latest'"},
            "tag": {"type": "string", "description": "Метка для нового бэкапа (при action='create')"},
        },
        "required": ["action"],
    },
    risk=lambda args: "safe" if str((args or {}).get("action") or "list").strip().lower() in ("list", "status") else "confirm",
    func=noah_backup,
))


# ------------------------------------------------- Надзиратель / Guard

def supervisor_guard_status(use_guard: bool = False, limit: int = 20) -> str:
    """Проверить состояние Надзирателя, изолированного процесса, прав ROOT и прогнать отчёт через роль guard."""
    from noah.paths import app_data_dir
    from noah.supervisor import Supervisor, guard_review_events, verify_whitelist_integrity
    from noah.supervisor_worker import SupervisorIpcClient

    dd = app_data_dir()
    client = SupervisorIpcClient.from_data_dir(dd)
    ipc_status = None
    if client is not None:
        try:
            res = client.status()
            if res.get("ok"):
                ipc_status = res.get("status")
        except Exception:
            ipc_status = None

    sup = Supervisor(data_dir=dd)
    try:
        events = sup.events(limit=max(1, min(100, int(limit or 20))))
        wl = verify_whitelist_integrity()
    finally:
        sup.close()

    router = None
    if use_guard:
        try:
            from noah.brains import Router
            from noah.config import load as _load_cfg
            cfg = _load_cfg() or {}
            router = Router(brains_cfg=cfg.get("brains") or {})
        except Exception:
            router = None

    review = guard_review_events(events, router=router)

    svc_info: dict = {}
    try:
        from scripts.install_service import service_status
        svc_info = service_status(dd)
    except Exception:
        svc_info = {}

    lines = [
        f"Надзиратель · Базовый whitelist: {wl['base_count']} хостов "
        f"(extra: {wl['extra_count']}, lock_whitelist={wl['locked']})",
        "Изолированный worker (IPC): "
        + (f"активен (PID {ipc_status.get('pid')}, порт {ipc_status.get('ipc_port')})"
           if ipc_status else "не запущен"),
    ]
    if svc_info:
        lines.append(
            f"Права ROOT/Админ: {'да' if svc_info.get('is_admin') else 'нет'} · "
            f"Служба ({svc_info.get('service_name')}): "
            f"{'установлена' if svc_info.get('service_registered') else 'не установлена'}"
        )
    lines.append(
        f"Аудит ({review['source']}, риск: {review['risk_level']}): {review['summary']}"
    )
    if review.get("recommendations"):
        lines.append("Рекомендации: " + " ".join(review["recommendations"]))
    return "\n".join(lines)


register(Action(
    name="supervisor_guard_status",
    description="Проверить статус Надзирателя, изолированного worker IPC, прав ROOT/службы "
                "и прогнать аудит журнала через роль guard.",
    parameters={
        "type": "object",
        "properties": {
            "use_guard": {"type": "boolean", "description": "Привлекать ли LLM-роль guard при наличии"},
            "limit": {"type": "integer", "description": "Сколько последних событий анализировать (1–100)"},
        },
    },
    risk="safe",
    func=supervisor_guard_status,
))


def supervisor_adapt_whitelist(action: str = "adapt", host: str = "") -> str:
    """Автоматическая адаптация и проверка белых списков Надзирателя."""
    from noah.supervisor import (
        adapt_whitelist_from_config,
        add_allowed_host,
        assess_host_safety,
        get_allowed_hosts,
        get_recent_whitelist_blocks,
        remove_allowed_host,
        verify_whitelist_integrity,
    )

    act = str(action or "adapt").strip().lower()
    target = str(host or "").strip()
    if act == "check":
        if not target:
            return "Укажите домен или URL в параметре host для проверки."
        v = assess_host_safety(target)
        mark = "МОЖНО" if v["allowed"] else ("НУЖНО ОДОБРЕНИЕ" if v["decision"] == "unknown" else "НЕЛЬЗЯ")
        return (
            f"Оценка сервиса {v['host']}: {mark} (доверие {v['score']}/100, "
            f"категория={v['category']}). {v['reason']}"
        )
    if act == "add":
        if not target:
            return "Укажите домен в параметре host для добавления."
        r = add_allowed_host(target, who="action")
        return f"Сервис {target} добавлен в белый список." if r.get("ok") else f"Отказ: {r.get('error')}"
    if act == "remove":
        if not target:
            return "Укажите домен в параметре host для удаления."
        r = remove_allowed_host(target, who="action")
        return f"Сервис {target} удалён из добавленных белых списков." if r.get("ok") else f"Отказ: {r.get('error')}"
    if act == "status":
        wl = verify_whitelist_integrity()
        hosts = get_allowed_hosts()
        blocks = get_recent_whitelist_blocks(5)
        lines = [
            f"Белые списки Надзирателя: всего {len(hosts)} "
            f"(базовых={wl['base_count']}, автоадаптация={wl['auto_count']}, своих={wl['extra_count']}), "
            f"автоадаптация={'вкл' if wl.get('auto_adapt') else 'выкл'}, "
            f"блокировка={wl.get('locked')}.",
        ]
        if blocks:
            lines.append("Недавние блокировки:")
            for b in blocks:
                lines.append(f"  • {b.get('service') or b.get('host')} — {b.get('reason') or 'вне белого списка'}")
        return "\n".join(lines)

    res = adapt_whitelist_from_config(who="action_adapt")
    lines = [str(res.get("summary") or "")]
    for item in res.get("added") or []:
        lines.append(f"  + {item.get('host')} ({item.get('reason')}, {item.get('score')}/100)")
    for item in res.get("rejected") or []:
        lines.append(f"  ✖ {item.get('host')} — отклонено ({item.get('reason')})")
    return "\n".join(lines)


def _whitelist_risk(args: dict) -> str:
    act = str((args or {}).get("action", "adapt") or "adapt").strip().lower()
    return "confirm" if act in ("add", "remove") else "safe"


register(Action(
    name="supervisor_adapt_whitelist",
    description="Автоматическая адаптация и диагностика белых списков Надзирателя "
                "(action: adapt | status | check | add | remove).",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "adapt / status / check / add / remove", "default": "adapt"},
            "host": {"type": "string", "description": "Домен или URL для check / add / remove"},
        },
    },
    risk=_whitelist_risk,
    func=supervisor_adapt_whitelist,
))


def keep_awake(action: str = "status", duration_min: int = 0) -> str:
    """Кофе-режим Ноя: не давать компьютеру и экрану засыпать без сторонних утилит."""
    from noah.island_tools import get_keep_awake_controller

    ctrl = get_keep_awake_controller()
    act = str(action or "status").strip().lower()
    try:
        mins = max(0, int(duration_min or 0))
    except (TypeError, ValueError):
        mins = 0
    if act in ("on", "enable", "start", "вкл", "включить"):
        res = ctrl.enable(duration_min=mins, keep_display=True)
        return str(res.get("summary") or "Кофе-режим включён.")
    if act in ("off", "disable", "stop", "выкл", "выключить"):
        res = ctrl.disable()
        return str(res.get("summary") or "Кофе-режим выключен.")
    if act in ("toggle", "переключить"):
        res = ctrl.toggle(duration_min=mins, keep_display=True)
        return str(res.get("summary") or "Кофе-режим переключён.")
    res = ctrl.status()
    return str(res.get("summary") or "Режим «Не спать» выключен.")


register(Action(
    name="keep_awake",
    description="Кофе-режим (Не спать): запретить или разрешить авто-сон ПК и экрана "
                "(action: status | on | off | toggle, duration_min: 0 = бессрочно).",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status / on / off / toggle", "default": "status"},
            "duration_min": {"type": "integer", "description": "Длительность в минутах (0 = без лимита)", "default": 0},
        },
        "required": [],
    },
    risk="safe",
    func=keep_awake,
))


def island_timer(action: str = "list", minutes: int = 25, label: str = "Фокус", timer_id: str = "") -> str:
    """Управление мульти-таймерами Островка Ноя: list | start | toggle | remove | clear."""
    from noah.island_tools import get_timer_manager

    mgr = get_timer_manager()
    act = str(action or "list").strip().lower()
    if act in ("start", "add", "new", "старт"):
        try:
            mins = max(1, min(1440, int(minutes or 25)))
        except (TypeError, ValueError):
            mins = 25
        tm = mgr.start_timer(minutes=mins, label=str(label or "Таймер"))
        return f"Таймер «{tm['label']}» запущен на {tm['remaining_str']} (id={tm['id']})."
    if act in ("toggle", "pause", "resume", "пауза"):
        tid = str(timer_id or "").strip()
        if not tid:
            active, _ = mgr.snapshot(consume_finished=False)
            if not active:
                return "Активных таймеров сейчас нет."
            tid = active[0]["id"]
        change = {"pause": mgr.pause_timer, "пауза": mgr.pause_timer, "resume": mgr.resume_timer}
        tm = change.get(act, mgr.toggle_timer)(tid)
        if tm is None:
            return f"Таймер {tid} не найден."
        state = "на паузе" if tm["paused"] else "идёт"
        return f"Таймер «{tm['label']}» ({tm['remaining_str']}) теперь {state}."
    if act in ("remove", "delete", "stop", "удалить"):
        tid = str(timer_id or "").strip()
        if not tid:
            return "Укажите timer_id для удаления таймера."
        return "Таймер удалён." if mgr.remove_timer(tid) else f"Таймер {tid} не найден."
    if act in ("clear", "reset", "очистить"):
        cnt = mgr.clear_timers()
        return f"Очищено таймеров: {cnt}."

    active, finished = mgr.snapshot(consume_finished=False)
    if not active and not finished:
        return "Активных таймеров Островка нет."
    lines = [f"Активные таймеры ({len(active)}):"]
    for t in active:
        st = "пауза" if t["paused"] else "идёт"
        lines.append(f"  • [{t['id']}] {t['label']} — {t['remaining_str']} ({st}, {int(t['progress'] * 100)}%)")
    if finished:
        lines.append("Завершены: " + ", ".join(str(f["label"]) for f in finished))
    return "\n".join(lines)


register(Action(
    name="island_timer",
    description="Мульти-таймеры Островка Ноя: запустить, поставить на паузу, показать список или удалить "
                "(action: list | start | toggle | remove | clear).",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "list / start / toggle / remove / clear", "default": "list"},
            "minutes": {"type": "integer", "description": "Длительность в минутах", "default": 25},
            "label": {"type": "string", "description": "Название таймера", "default": "Фокус"},
            "timer_id": {"type": "string", "description": "ID таймера для toggle / remove", "default": ""},
        },
        "required": [],
    },
    risk="safe",
    func=island_timer,
))


