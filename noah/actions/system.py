"""Действия Ной: программы, процессы, PowerShell, система. Фаза 2 «Руки».

Безопасность:
  • run_powershell и close_process — риск confirm (всегда спрашивают);
  • start_program — safe без аргументов, но confirm, если переданы аргументы;
  • действия, доступные только на Windows, честно сообщают об этом на других ОС.
"""
import os
import re
import shlex
import socket
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from noah import BASE_DIR, DATA_DIR
from noah.actions import Action, register
from noah.actions.files import _norm, _fmt_size

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None


def _is_windows() -> bool:
    return sys.platform == "win32"


def _ps_error() -> str:
    return "Это действие доступно только на Windows (здесь другая операционная система)."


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
    "браузер": "chrome", "browser": "chrome",
    "фаерфокс": "firefox", "файрфокс": "firefox", "мозилла": "firefox",
    "эдж": "msedge", "edge": "msedge", "мсэдж": "msedge",
    "опера": "opera", "оперу": "opera",
    "телеграм": "telegram", "телеграмм": "telegram", "телегу": "telegram",
    "стим": "steam", "яндекс браузер": "yandex", "яндекс.браузер": "yandex",
}

# Программы, которые Ной умеет запускать и проверять сам (быстрый путь «открой X»)
KNOWN_PROGRAMS = {
    "calc", "notepad", "mspaint", "taskmgr", "cmd", "explorer", "control",
    "chrome", "firefox", "msedge", "opera", "telegram", "steam", "yandex",
}

# Браузеры: если конкретный не установлен — открываем браузер по умолчанию
# («открой браузер» больше не выдаёт «chrome.exe не найден», а просто открывает)
_BROWSER_NAMES = {"chrome", "firefox", "msedge", "opera", "yandex"}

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


def _resolve_program(program: str) -> Path | None:
    """Ищет программу: путь / имя в PATH / типичная папка Windows."""
    name = _norm_program_name(program)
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
    return False, []


def _launch_calc() -> str | None:
    """Запуск калькулятора на Windows по-настоящему.

    В современных Windows calc.exe — лишь заглушка со ссылкой ms-calculator:
    если приложение «Калькулятор» из Microsoft Store удалено, пользователь
    видит системную ошибку «Вам потребуется новое приложение…». Поэтому:
      1) ищем калькулятор в меню «Пуск» (Get-StartApps) и запускаем по AppID;
      2) пробуем классический calc.exe;
      3) ничего не нашли — открываем встроенный HTML-калькулятор в браузере
         и честно объясняем, как вернуть обычный.
    Вне Windows возвращает None (пойдёт в общий путь запуска).
    """
    if not _is_windows():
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
    html_calc = BASE_DIR / "assets" / "calculator.html"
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
        # браузера нет — открываем браузер по умолчанию, а не ругаемся
        if name in _BROWSER_NAMES:
            try:
                startfile = getattr(os, "startfile", None)
                if startfile is not None:
                    startfile("https://ya.ru")
                else:
                    webbrowser.open("https://ya.ru")
                return (f"«{raw}» не установлен — открыл браузер по умолчанию "
                        "(Windows сам выберет, какой у вас есть).")
            except Exception:
                pass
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
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", full],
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


# ---------------------------------------------------------------- скриншот

def take_screenshot(save_path: str = "") -> str:
    """Сделать снимок всего экрана и сохранить в PNG."""
    if not _is_windows():
        return _ps_error()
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
    script = (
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
    """Открыть ссылку в браузере по умолчанию."""
    u = str(url or "").strip()
    if not u:
        return "Ошибка: пустой адрес."
    if not u.lower().startswith(("http://", "https://", "file://")):
        u = "https://" + u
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


def read_clipboard(max_chars: int = 4000) -> str:
    """Прочитать текст из буфера обмена."""
    if not _is_windows():
        return _ps_error()
    try:
        text = _ps_run("Get-Clipboard -Format Text | Out-String")
        text = text.strip("\r\n ")
        if not text:
            return "(буфер обмена пуст)"
        return text[:max(200, min(int(max_chars or 4000), 20000))]
    except Exception as e:
        return f"Ошибка чтения буфера: {e}"


def write_clipboard(text: str) -> str:
    """Положить текст в буфер обмена."""
    if not _is_windows():
        return _ps_error()
    safe = str(text or "").replace("'", "''")
    try:
        _ps_run(f"Set-Clipboard -Value '{safe}'")
        return f"Текст ({len(str(text or ''))} символов) помещён в буфер обмена."
    except Exception as e:
        return f"Ошибка записи в буфер: {e}"


def write_clipboard_details(args: dict) -> list[str]:
    t = str(args.get("text", ""))
    return [f"В буфер обмена будет помещено: «{t[:200]}»"]


# ---------------------------------------------------------------- громкость и система

def set_volume(level: int) -> str:
    """Установить общую громкость Windows (0–100)."""
    if not _is_windows():
        return _ps_error()
    try:
        level = max(0, min(100, int(level)))
    except (TypeError, ValueError):
        return "Ошибка: уровень громкости должен быть числом 0–100."
    try:  # pycaw — только Windows, ленивый импорт
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        device = AudioUtilities.GetSpeakers()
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
    """Очистить корзину Windows (необратимо)."""
    if not _is_windows():
        return _ps_error()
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


def autostart_enabled() -> bool:
    return autostart_bat_path().exists() if _is_windows() else False


def setup_autostart(enable: bool = True) -> str:
    """Включить/выключить автозапуск Ной вместе с Windows (скрыто, в трее)."""
    if not _is_windows():
        return _ps_error()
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
    if enable:
        return ["Ной будет автоматически запускаться (скрыто, в трее) при входе в Windows.",
                f"Файл автозапуска: {autostart_bat_path()}"]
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

register(Action(
    name="list_processes",
    description="Показать запущенные процессы (PID, имя, память) — самые прожорливые.",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Сколько показать (по умолчанию 25)"},
        },
    },
    risk="safe",
    func=list_processes,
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
    description="Установить общую громкость Windows в процентах (0–100).",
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
    name="read_clipboard",
    description="Прочитать текст из буфера обмена.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=read_clipboard,
))

register(Action(
    name="write_clipboard",
    description="Поместить текст в буфер обмена.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Текст для буфера"},
        },
        "required": ["text"],
    },
    risk="confirm",
    func=write_clipboard,
    details_fn=write_clipboard_details,
))

register(Action(
    name="battery_status",
    description="Узнать заряд батареи и источник питания.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=battery_status,
))

register(Action(
    name="network_info",
    description="Имя компьютера, IP-адреса, сетевые интерфейсы и трафик.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=network_info,
))

register(Action(
    name="empty_recycle_bin",
    description="Очистить корзину Windows (необратимо).",
    parameters={"type": "object", "properties": {}},
    risk="confirm",
    func=empty_recycle_bin,
))

register(Action(
    name="setup_autostart",
    description="Включить или выключить автозапуск Ной вместе с Windows (скрыто, в трее).",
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

# ------------------------------------------------- экран и питание (Фаза 4)

def lock_screen() -> str:
    """Заблокировать экран Windows (пользователь останется в системе)."""
    if not _is_windows():
        return _ps_error()
    try:
        subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"],
                       capture_output=True, timeout=10)
        return "Экран заблокирован."
    except Exception as e:
        return f"Ошибка блокировки экрана: {e}"


def sleep_pc() -> str:
    """Усыпить компьютер (ждущий режим)."""
    if not _is_windows():
        return _ps_error()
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
    description="Заблокировать экран Windows (Win+L).",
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
