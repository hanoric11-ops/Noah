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
import tempfile

from noah.config import load as _load_cfg
from noah.actions import Action, register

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


def _check_deps() -> str | None:
    """Проверка наличия browser-use и Playwright. None — всё есть."""
    import importlib.util
    if importlib.util.find_spec("browser_use") is None:
        return ("Библиотека browser-use не установлена. Установите на ПК: "
                "`pip install browser-use playwright` и затем "
                "`playwright install chromium`. Тогда Ной сможет работать "
                "с интернетом в отдельном headless-браузере.")
    if importlib.util.find_spec("playwright") is None:
        return ("Playwright не установлен. Запустите: "
                "`pip install playwright` и `playwright install chromium`.")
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
                "Скратите задачу или увеличите timeout в config.json → browser_use.")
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
    cfg = _cfg()
    if requests is not None:
        try:
            r = requests.get(cfg["llm_base"].rstrip("/") + "/models",
                             timeout=5)
            ok = r.status_code < 500
        except Exception:
            ok = False
        if not ok:
            return (f"Библиотека browser-use установлена, но локальный LLM "
                    f"не отвечает на {cfg['llm_base']}. Запустите Ollama "
                    f"(напр., `ollama serve`) с моделью {cfg['model']}, "
                    "или укажите другой llm_base_url в конфиге.")
    return (f"browser-use готов. Браузер headless={cfg['headless']}, "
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
    import subprocess
    import sys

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

    cmds = [
        [sys.executable, "-m", "pip", "install", "--quiet", "browser-use", "playwright"],
        [sys.executable, "-m", "playwright", "install", "chromium"],
    ]
    logs: list[str] = []
    for cmd in cmds:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                shell=False,
            )
            out_tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-350:]
            if proc.returncode != 0:
                return f"Ошибка установки ({' '.join(cmd[-2:])}): код {proc.returncode}\n{out_tail}"
            logs.append(f"OK: {' '.join(cmd[2:])}")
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
