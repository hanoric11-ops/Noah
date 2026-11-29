"""Регрессия v0.36.3 по журналу хозяина 30.11.2026 (02:00–02:04).

Четыре отдельные болячки, все видны в одном логе:

1. «нагрузка в простое выше цели: CPU 405.6 % (цель 0–3 %)» —
   loadguard мерил psutil.Process() БЕЗ pid, то есть первый процесс в
   системе, а не Ной; цифры были бессмысленными (405 % «в простое»).
2. «kokoro: голос «sveta» готов» десятки раз за минуту — каждый build()
   заново запускал прогрев всех голосов (ядро + панель — независимо).
3. «Контекст переполнен — автопродолжение не удалось» на «что ты умеешь» —
   num_predict 16384 при окне num_ctx 4096: ответ физически не влезает.
4. «фрагмент 1.4 с — текст пуст (nsp 0.0, alp 0.0)» каждую секунду —
   журнал спамился, а причина не читалась.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ---------------------------------------------------------------- loadguard
def test_loadguard_measures_own_process(monkeypatch):
    """CPU считается для ЭТОГО процесса (и с учётом числа ядер)."""
    import noah.loadguard as lg

    class _FakeProc:
        def __init__(self, pid):
            self.pid = pid
            self.calls = 0

        def cpu_percent(self, interval=None):
            self.calls += 1
            return 200.0            # процесс съел два ядра целиком

        def memory_info(self):
            class _M:
                rss = 512 * 1024 * 1024
            return _M()

    seen = {}

    class _FakePs:
        @staticmethod
        def Process(pid=None):
            seen["pid"] = pid
            return _FakeProc(pid)

        @staticmethod
        def cpu_count(logical=True):
            return 4

    monkeypatch.setattr(lg, "_psutil", lambda: _FakePs)
    monkeypatch.setattr(lg.time, "sleep", lambda *_: None)
    out = lg.sample(0.2)

    assert seen["pid"] == os.getpid(), "мерим не свой процесс"
    assert out["source"] == "psutil"
    assert out["cores"] == 4
    # 200 % на 4 ядрах = половина машины
    assert 49.0 <= out["cpu_pct"] <= 51.0


def test_loadguard_never_raises_without_psutil(monkeypatch):
    import noah.loadguard as lg
    monkeypatch.setattr(lg, "_psutil", lambda: None)
    monkeypatch.setattr(lg.time, "sleep", lambda *_: None)
    out = lg.sample(0.2)
    assert out["source"] == "process_time"
    assert "cpu_pct" in out


# ------------------------------------------------------------ прогрев голоса
def test_voice_warm_is_single(monkeypatch):
    """ensure_async не плодит потоки прогрева: голоса греются один раз.

    v0.36.4: Kokoro удалён, поэтому проверяем BlueMouth (единственный рот
    Ной). Смысл теста прежний: повторный прогрев не запускает поток заново.
    """
    import noah.voice_engine as ve

    started: list[str] = []
    threads: list[str] = []

    class _FakeMouth:
        ready = False
        _failed = ""
        _warmed = False
        voice = "maya"
        _voice = "maya"

        def ensure(self, voice=None):
            started.append(voice or "maya")

        def ensure_async(self, all_voices=True):
            return ve.BlueMouth.ensure_async(self, all_voices)

    def _thread_factory(target=None, daemon=None, name=None):
        threads.append(name or "")
        return _RunNow(target)

    # флаг прогрева — свежий для этого теста (иначе он один на процесс)
    monkeypatch.setattr(ve, "_WARM_STARTED", ve.threading.Event())
    monkeypatch.setattr(ve.threading, "Thread", _thread_factory)

    fake = _FakeMouth()
    fake.ensure_async(all_voices=False)
    n_first = len(started)
    fake.ensure_async(all_voices=False)
    fake.ensure_async(all_voices=False)
    assert n_first >= 1, "прогрев вообще не запустился"
    assert len(started) == n_first, "повторный вызов снова запустил прогрев"
    assert len(threads) == 1, f"потоков прогрева больше одного: {threads}"


class _RunNow:
    """Поток-заглушка: выполняет задачу сразу, как настоящий, но без гонок."""

    def __init__(self, target=None):
        self._target = target

    def start(self):
        if self._target:
            self._target()

    def is_alive(self):
        return False


def test_build_is_idempotent(monkeypatch):
    """Повторный ENGINE.build не пересобирает уши/рот и не греет голоса заново."""
    import noah.voice_engine as ve

    eng = ve.Engine()
    calls = {"mouth": 0}

    class _Mouth:
        ready = True
        _failed = None

        def ensure_async(self, all_voices=True):
            calls["mouth"] += 1

    eng.ears = object()
    eng.mouth = _Mouth()
    eng.build({"voice": {}})
    eng.build({"voice": {}})
    assert calls["mouth"] == 0, "повторный build снова запустил прогрев"


# ------------------------------------------------------- контекст модели
def test_num_predict_fits_context():
    """Ответ всегда влезает в окно: иначе «контекст переполнен»."""
    from noah.brains.ollama_local import OllamaProvider

    brain = OllamaProvider(base_url="http://127.0.0.1:11434",
                        model="qwen3:4b", num_ctx=4096, num_predict=16384,
                        fast=False)
    brain._resolved_model = "qwen3:4b"
    payload = brain._build_payload([{"role": "user", "content": "привет"}],
                                   None, False)
    opts = payload["options"]
    assert opts["num_ctx"] == 4096
    assert opts["num_predict"] <= int(4096 * 0.75), \
        f"ответ {opts['num_predict']} токенов не влезает в окно {opts['num_ctx']}"


def test_default_config_context_is_sane():
    """Дефолты не должны давать «ответ больше окна» из коробки."""
    from noah import config
    local = config.DEFAULTS["brains"]["local"]
    assert local["num_predict"] <= int(local["num_ctx"] * 0.75)


# ------------------------------------------------------------ журнал будилки
def test_wake_empty_fragments_are_summarised(monkeypatch):
    """Пустые фрагменты пишутся сводкой, а не строкой на каждую секунду."""
    import noah.wake as wake

    logged: list[str] = []
    monkeypatch.setattr(wake.journal, "log",
                        lambda where, action, detail="", level="i":
                        logged.append(f"{action} {detail}"))

    w = wake.WakeListener.__new__(wake.WakeListener)   # без микрофона
    w._empty_frags = 0
    w._empty_frag_s = 0.0
    w._nsp_seen = []
    w._alp_seen = []
    w._t_empty_log = 0.0

    for _ in range(5):
        w._empty_frags += 1
        w._empty_frag_s += 1.4
        w._nsp_seen.append(0.0)
        w._alp_seen.append(0.0)
    w._flush_empty_frags()

    assert len(logged) == 1, f"сводка должна быть одна строка, а не {len(logged)}"
    assert "фрагменты без текста: 5" in logged[0]
    # подсказка про «звук есть, а текста нет» — именно этот случай в логе
    assert "микрофон тихий" in logged[0] or "язык" in logged[0]
    assert w._empty_frags == 0
