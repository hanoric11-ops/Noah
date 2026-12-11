"""Действия browser-use (решение 28.11.2026): интернет/поиск в отдельном
браузере, БЕЗ личного браузера пользователя и без беспокойства.

Интеграция с `browser-use/browser-use` — библиотека, которая управляет
браузером через Playwright и обходит веб-сайты по задаче на естественном
языке (прочитать страницу, найти информацию, заполнить форму).

Ключевое требование хозяина: работать с интернетом **в отдельном браузере
и не беспокоить пользователя**:
  • браузер запускается headless (без окна на экране);
  • используется изолированный временный профиль (temp profile) —
    не личный профиль Chrome/Edge/Firefox пользователя;
  • cookies и сессия пользователя не читаются;
  •动作 в браузере ограничены задачей (максимум шагов, таймаут).

Безопасность:
  • действие `browser_search` — risk=confirm (заходит в интернет и может
    совершать действия на сайте), поэтому требует подтверждения;
  • supervisor разрешает localhost (браузер общается с локальным LLM);
    внешние хосты браузера не контролируются Noah-процессом напрямую —
    поэтому действие всегда подтверждается и логируется в журнал.

Если browser-use / Playwright / браузер не установлены — честный пропуск
с инструкцией, не ошибка. Настройки в config.json → "browser_use".
"""
import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from noah.config import load as _load_cfg
from noah.actions.registry import Action, register
from noah.paths import app_data_dir

# v0.34.0 (пункт 3/4: минимизация нагрузки на старт): requests импортируется
# лениво через proxy — без него цепочка старта noah.core экономит ~60-90 мс.
# requests — жёсткая зависимость (requirements.txt), но в runtime он нужен
# только при реальном внешнем запросе.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests.

    Если requests не установлен — поднимает ModuleNotFoundError; в
    вызовах защита отсутствия библиотеки остаётся на старых `requests is None`
    (proxy — объект, поэтому в installed-среде всё работает как раньше).
    """

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()



def _cfg() -> dict:
    cfg = _load_cfg() or {}
    sec = cfg.get("browser_use") or {}
    local = ((cfg.get("brains") or {}).get("local") or {})
    default_base = "http://127.0.0.1:11434/v1"
    default_model = "qwen3.5:9b"
    if str(local.get("provider", "")).lower() == "llamacpp":
        port = int(local.get("port") or 8080)
        default_base = f"http://127.0.0.1:{port}/v1"
        default_model = str(local.get("model") or "Qwen3-4B-Q4_K_M.gguf")
    return {
        "llm_base": str(sec.get("llm_base_url") or default_base),
        "model": str(sec.get("model") or default_model),
        "headless": bool(sec.get("headless", True)),
        "max_steps": int(sec.get("max_steps") or 15),
        "timeout": int(sec.get("timeout") or 120),
    }


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _browser_venv_dir() -> Path:
    return Path(app_data_dir()) / "browser_venv"


def _venv_python(venv_dir: Path | None = None) -> Path:
    vd = venv_dir or _browser_venv_dir()
    if os.name == "nt":
        return vd / "Scripts" / "python.exe"
    return vd / "bin" / "python"


def _venv_has_packages(venv_dir: Path | None = None) -> bool:
    vd = venv_dir or _browser_venv_dir()
    py = _venv_python(vd)
    if not py.is_file():
        return False
    sp_cands = [vd / "Lib" / "site-packages"]
    sp_cands.extend(vd.glob("lib/python*/site-packages"))
    for sp in sp_cands:
        if (sp / "browser_use").is_dir() and (sp / "playwright").is_dir():
            return True
    return False


def _is_real_python_exe(p: str | None) -> bool:
    if not p:
        return False
    low = str(p).lower().replace("/", "\\")
    if "windowsapps\\python" in low:
        return False
    return Path(p).is_file()


def _find_system_python() -> str | None:
    """Найти реальный системный Python (устойчиво и из frozen Noah.exe)."""
    if not _is_frozen() and _is_real_python_exe(sys.executable):
        return sys.executable
    for name in ("python3", "python"):
        w = shutil.which(name)
        if _is_real_python_exe(w):
            return str(w)
    py_launcher = shutil.which("py")
    if py_launcher:
        try:
            r = subprocess.run(
                [py_launcher, "-3", "-c", "import sys; print(sys.executable)"],
                capture_output=True, text=True, timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            cand = (r.stdout or "").strip().splitlines()[-1].strip() if r.returncode == 0 else ""
            if _is_real_python_exe(cand):
                return cand
        except Exception:
            pass
    if os.name == "nt":
        roots = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path("C:/"),
        ]
        for root in roots:
            if not str(root) or not root.is_dir():
                continue
            for cand in sorted(root.glob("Python3*/python.exe"), reverse=True):
                if _is_real_python_exe(str(cand)):
                    return str(cand)
    return None


def _resolve_runtime() -> tuple[str, str | None]:
    """Определить доступный runtime для browser-use: ('inproc'|'venv'|'missing', python_exe)."""
    has_bu = importlib.util.find_spec("browser_use") is not None
    has_pw = importlib.util.find_spec("playwright") is not None
    if has_bu and has_pw:
        return "inproc", sys.executable
    vd = _browser_venv_dir()
    if _venv_has_packages(vd):
        return "venv", str(_venv_python(vd))
    return "missing", None


def _check_deps() -> str | None:
    """Проверка наличия browser-use и Playwright. None — всё готово."""
    mode, _ = _resolve_runtime()
    if mode in ("inproc", "venv"):
        return None
    has_bu = importlib.util.find_spec("browser_use") is not None
    has_pw = importlib.util.find_spec("playwright") is not None
    if not has_bu:
        if _is_frozen():
            return (
                "Библиотека browser-use не установлена в автономном окружении. "
                "Нажмите «⬇ Установить Browser-use» в разделе «Поиск и Агенты» — "
                "Ной автоматически создаст изолированное окружение data/browser_venv "
                "и установит browser-use + Playwright + Chromium."
            )
        return (
            "Библиотека browser-use не установлена. Нажмите «⬇ Установить Browser-use» "
            "или выполните на ПК: `pip install browser-use playwright` и затем "
            "`playwright install chromium`. Тогда Ной сможет работать "
            "с интернетом в отдельном headless-браузере."
        )
    if not has_pw:
        return (
            "Playwright не установлен. Нажмите «⬇ Установить Browser-use» или запустите: "
            "`pip install playwright` и `playwright install chromium`."
        )
    return None


def _build_llm(cfg: dict):
    """LLM для agent — локальный Ollama через OpenAI-совместимый интерфейс.

    browser-use поддерживает ChatOpenAI-совместимые модели. Если конфиг
    указывает облачный адрес (например, https://api.groq.com/...), тоже
    подходит. Локальный Ollama даёт приватность и работу без ключей.
    """
    from browser_use.llm import ChatOpenAI
    return ChatOpenAI(model=cfg["model"], base_url=cfg["llm_base"],
                      api_key="local")


def _run_async(coro, timeout: int):
    """Запуск async-короутина с таймаутом (asyncio.wait_for)."""
    async def _wrap():
        return await asyncio.wait_for(coro, timeout=timeout)
    return asyncio.run(_wrap())


_VENV_WORKER_CODE = r"""
import asyncio, json, sys, tempfile
payload = json.loads(sys.stdin.read() or "{}")
task = str(payload.get("task") or "")
cfg = payload.get("cfg") or {}
from browser_use import Agent, Browser
from browser_use.llm import ChatOpenAI

llm = ChatOpenAI(model=cfg.get("model", "qwen3.5:9b"),
                 base_url=cfg.get("llm_base", "http://127.0.0.1:11434/v1"),
                 api_key="local")
profile_dir = tempfile.mkdtemp(prefix="noah_bu_")

async def _do():
    browser = Browser(headless=bool(cfg.get("headless", True)), user_data_dir=profile_dir)
    agent = Agent(task=task, llm=llm, browser=browser, max_steps=int(cfg.get("max_steps", 15)))
    return await asyncio.wait_for(agent.run(), timeout=int(cfg.get("timeout", 120)))

try:
    res = asyncio.run(_do())
    final = ""
    try:
        if hasattr(res, "final_result"):
            final = str(res.final_result() or "")
    except Exception:
        pass
    if not final:
        final = str(res)
    print(json.dumps({"ok": True, "final": final}, ensure_ascii=False))
except Exception as exc:
    print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
"""


# --------------------------------------------------------------- поиск в браузере

def browser_search(task: str) -> str:
    """Веб-задача в отдельном headless-браузере (без личного браузера).

    task — задача на естественном языке: «найти стоимость квартиры в ...»,
    «прочитать новости на сайте ...», «найти, как сделать ...».
    Браузер запускается без окна, в изолированном профиле; личный профиль
    пользователя и cookies не тронуты.
    """
    problem = _check_deps()
    if problem:
        return problem

    cfg = _cfg()
    task = str(task or "").strip()
    if not task:
        return "Ошибка: пустая задача для браузера."
    # v0.33.1: DLP-принуждение — секреты в задачу браузера НЕ уйдут.
    try:
        from noah.actions.web import _dlp_check
        blocked = _dlp_check(task)
        if blocked:
            return f"Ошибка: {blocked} (надзиратель не отправляет задачу)."
    except Exception:
        pass

    mode, runtime_py = _resolve_runtime()
    if mode == "venv" and runtime_py:
        try:
            proc = subprocess.run(
                [runtime_py, "-c", _VENV_WORKER_CODE],
                input=json.dumps({"task": task, "cfg": cfg}, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=int(cfg["timeout"]) + 30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
            data = json.loads(lines[-1]) if lines else {}
            if data.get("ok"):
                final = str(data.get("final") or "")
                return (f"Результат задачи в отдельном браузере:\n\n{final}\n\n"
                        f"(браузер был headless в изолированном профиле; личный браузер "
                        f"и cookies пользователя не тронуты — шагов: до {cfg['max_steps']})")
            err_txt = str(data.get("error") or proc.stderr or f"код {proc.returncode}")
            return (f"Ошибка выполнения задачи в браузере: {err_txt}. "
                    "Проверьте, что запущен локальный LLM или облачный адрес в config.json.")
        except subprocess.TimeoutExpired:
            return (f"Браузер не уложился в лимит {cfg['timeout']} с. "
                    "Сократите задачу или увеличьте timeout в config.json → browser_use.")
        except Exception as e:
            return f"Ошибка запуска изолированного браузера: {e}"

    try:
        from browser_use import Agent, Browser
    except Exception as e:
        return f"Ошибка импортирования browser-use: {e}"

    llm = _build_llm(cfg)
    profile_dir = tempfile.mkdtemp(prefix="noah_bu_")  # изолированный профиль

    async def _do():
        # headless=True — нет окна на экране (не беспокоит пользователя)
        browser = Browser(headless=cfg["headless"],
                          user_data_dir=profile_dir)
        agent = Agent(
            task=task,
            llm=llm,
            browser=browser,
            max_steps=cfg["max_steps"],
        )
        result = await agent.run()
        return result

    try:
        result = _run_async(_do(), cfg["timeout"])
    except asyncio.TimeoutError:
        return (f"Браузер не уложился в лимит {cfg['timeout']} с. "
                "Сократите задачу или увеличьте timeout в config.json → browser_use.")
    except Exception as e:
        try:
            from noah.supervisor import find_whitelist_block_in_exception
            blk = find_whitelist_block_in_exception(e)
            if blk is not None:
                return str(blk)
        except Exception:
            pass
        return (f"Ошибка выполнения задачи в браузере: {e}. "
                "Проверьте, что запущен локальный LLM (Ollama) с моделью "
                f"{cfg['model']} или укажите облачный адрес в config.json.")

    # Извлечем итог из результата agent (разные версии — финально)
    final = ""
    try:
        if hasattr(result, "final_result"):
            final = str(result.final_result() or "")
    except Exception:
        pass
    if not final:
        final = str(result)

    return (f"Результат задачи в отдельном браузере:\n\n{final}\n\n"
            f"(браузер был headless в изолированном профиле; личный браузер "
            f"и cookies пользователя не тронуты — шагов: до {cfg['max_steps']})")


def browser_available() -> str:
    """Проверка: можно ли использовать browser-use (читать без выполнения)."""
    problem = _check_deps()
    if problem:
        return f"browser-use недоступен: {problem}"
    mode, py_exe = _resolve_runtime()
    env_note = "встроенное окружение" if mode == "inproc" else f"изолированный venv ({py_exe})"
    cfg = _cfg()
    if requests is not None:
        try:
            r = requests.get(cfg["llm_base"].rstrip("/") + "/models",
                             timeout=5)
            ok = r.status_code < 500
        except Exception:
            ok = False
        if not ok:
            return (f"Библиотека browser-use установлена ({env_note}), но локальный LLM "
                    f"не отвечает на {cfg['llm_base']}. Запустите локальный движок "
                    f"с моделью {cfg['model']} или укажите другой llm_base_url в конфиге.")
    return (f"browser-use готов ({env_note}). Браузер headless={cfg['headless']}, "
            f"LLM {cfg['model']} на {cfg['llm_base']}, "
            f"максимум шагов {cfg['max_steps']}. Личный браузер не используется.")


# ----------------------------------------------------------- регистрация действий

register(Action(
    name="browser_search",
    description="Работа с интернетом в отдельном headless-браузере (без "
                "личного браузера и без беспокойства): задача на естественном "
                "языке — поиск, чтение страницы, сбор информации. Требует "
                "подтверждения.",
    parameters={
        "type": "object",
        "properties": {
            "task": {"type": "string",
                     "description": "Задача на естественном языке, например: "
                                     "«найти цены на ноутбуки Dell в Москве»"},
        },
        "required": ["task"],
    },
    risk="confirm",
    func=browser_search,
    details_fn=lambda a: [f"Задача: {str(a.get('task', ''))[:120]}"],
))

register(Action(
    name="browser_status",
    description="Проверка доступности browser-use (библиотека, Playwright, "
                "браузер, локальный LLM) — только чтение.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=browser_available,
))


def browser_install() -> str:
    """Установить browser-use + Playwright + Chromium в 1 клик (confirm)."""
    already = _check_deps()
    if already is None:
        return "browser-use и Playwright уже установлены. Проверьте browser_status."

    try:
        from noah.supervisor import guard_outbound_url
        for check_u, svc_name in (
            ("https://pypi.org", "PyPI (browser-use)"),
            ("https://playwright.azureedge.net", "Playwright Chromium"),
        ):
            wl_ok, wl_msg = guard_outbound_url(check_u, service=svc_name)
            if not wl_ok:
                return wl_msg
    except ImportError:
        pass

    logs: list[str] = []
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not _is_frozen():
        cmds = [
            [sys.executable, "-m", "pip", "install", "--quiet", "browser-use", "playwright"],
            [sys.executable, "-m", "playwright", "install", "chromium"],
        ]
    else:
        venv_dir = _browser_venv_dir()
        venv_py = _venv_python(venv_dir)
        uv_exe = shutil.which("uv")
        sys_py = _find_system_python()
        cmds = []
        use_uv_pip = False
        if not venv_py.is_file():
            if sys_py:
                cmds.append([sys_py, "-m", "venv", str(venv_dir)])
            elif uv_exe:
                cmds.append([uv_exe, "venv", str(venv_dir)])
                use_uv_pip = True
            else:
                return (
                    "Не найден Python 3.11+ или менеджер uv для установки автономного браузера из Noah.exe.\n"
                    "Установите Python (например: `winget install Python.Python.3.12` или с сайта python.org, "
                    "отметив 'Add Python to PATH') и затем нажмите «⬇ Установить Browser-use» ещё раз — "
                    f"Ной создаст изолированное окружение в {venv_dir}."
                )
        if use_uv_pip and uv_exe:
            cmds.append([uv_exe, "pip", "install", "--python", str(venv_py), "browser-use", "playwright"])
        else:
            cmds.append([str(venv_py), "-m", "pip", "install", "--quiet", "browser-use", "playwright"])
        cmds.append([str(venv_py), "-m", "playwright", "install", "chromium"])

    for cmd in cmds:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=360,
                shell=False,
                creationflags=cflags,
            )
            out_tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-350:]
            if proc.returncode != 0:
                return f"Ошибка установки ({' '.join(cmd[-2:])}): код {proc.returncode}\n{out_tail}"
            logs.append(f"OK: {' '.join(cmd[-3:])}")
        except Exception as exc:
            return f"Ошибка запуска установщика browser-use: {type(exc).__name__}: {exc}"
    return "browser-use и Chromium установлены:\n" + "\n".join(logs)


register(Action(
    name="browser_install",
    description="Установить в 1 клик browser-use, Playwright и headless Chromium (требует подтверждения).",
    parameters={"type": "object", "properties": {}},
    risk="confirm",
    func=browser_install,
))
