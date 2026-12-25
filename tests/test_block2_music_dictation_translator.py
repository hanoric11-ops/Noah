"""Тесты Блока 2: музыкальные сервисы, голосовой ввод текста (диктовка) и экранный переводчик."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah import dictation as dct
from noah import media_control as mc
from noah import screen_translator as st
from noah import supervisor as sup
from noah.actions import REGISTRY, music as music_act
from noah.core import _KNOWN_TYPES, NoahCore, _process_bus_message
from noah.skills import SkillRegistry


class _FakeBus:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, msg: dict) -> None:
        self.sent.append(dict(msg))


def test_music_actions_now_playing_control_and_search(monkeypatch):
    for name in ("music_now_playing", "music_control", "music_search_play", "voice_dictation", "translate_screen"):
        assert name in REGISTRY

    monkeypatch.setattr(
        mc,
        "get_media_status",
        lambda **_kw: {
            "ok": True,
            "playing": True,
            "title": "Группа крови",
            "artist": "Кино",
            "source_app": "Yandex.Music",
        },
    )
    now_str = music_act.music_now_playing()
    assert "Играет: Кино — Группа крови" in now_str
    assert "Yandex.Music" in now_str

    monkeypatch.setattr(
        mc,
        "send_media_command",
        lambda cmd: {
            "ok": True,
            "command": cmd,
            "media": {"title": "Пачка сигарет", "artist": "Кино"},
        },
    )
    ctrl_res = music_act.music_control(command="next")
    assert "next" in ctrl_res and "Пачка сигарет" in ctrl_res

    opened: list[str] = []
    from noah.actions import system as sysact
    monkeypatch.setattr(sysact, "open_url", lambda u: (opened.append(u), f"Открыл: {u}")[1])

    res_ya = music_act.music_search_play(query="lo-fi beats", service="яндекс")
    assert "[yandex]" in res_ya and "music.yandex.ru/search?text=lo-fi+beats" in opened[-1]

    res_sp = music_act.music_search_play(query="synthwave", service="спотифай")
    assert "[spotify]" in res_sp and "open.spotify.com/search/synthwave" in opened[-1]

    empty_res = music_act.music_search_play(query="")
    assert "Укажите" in empty_res

    for host in ("music.yandex.ru", "music.youtube.com", "open.spotify.com", "vk.com", "soundcloud.com"):
        assert sup.is_host_allowed(host)


def test_dictation_formatting_clipboard_and_manager(monkeypatch):
    raw = "привет запятая как твои дела вопросительный знак новая строка всё отлично восклицательный знак"
    cleaned = dct.clean_dictation_text(raw)
    assert cleaned == "Привет, как твои дела?\nВсё отлично!"

    copied_vals: list[str] = []
    pasted_calls: list[bool] = []
    monkeypatch.setattr(dct, "set_clipboard_text", lambda text: (copied_vals.append(text), True)[1])
    monkeypatch.setattr(dct, "_send_ctrl_v", lambda: (pasted_calls.append(True), True)[1])

    ins = dct.insert_text_into_active_window("Привет мир.", paste_mode="clipboard_paste")
    assert ins["ok"] and ins["copied"] and ins["pasted"]
    assert copied_vals[-1] == "Привет мир." and len(pasted_calls) == 1

    mgr = dct.DictationManager()
    res_chat = mgr.process_recognized_text("запомни этот текст точка", target="chat")
    assert res_chat["ok"] and res_chat["target"] == "chat"
    assert res_chat["text"] == "Запомни этот текст."
    assert len(mgr.history()) == 1
    assert mgr.status()["last"]["text"] == "Запомни этот текст."


def test_screen_translator_ocr_and_router(tmp_path, monkeypatch):
    st.clear_translation_history()
    assert st.normalize_target_lang("английский") == "en"
    assert st.normalize_target_lang("русский") == "ru"

    img_file = tmp_path / "screen.png"
    img_file.write_bytes(b"fake_png")

    monkeypatch.setattr(st, "extract_ocr_text", lambda _p, **_kw: "System update required.\nPress OK to continue.")

    class _FakeRouter:
        def chat(self, messages, **_kw):
            assert "русский" in messages[0]["content"]
            return "Требуется обновление системы.\nНажмите OK для продолжения.", [], "local-test"

    res = st.translate_screen(
        target_lang="ru",
        image_path=str(img_file),
        router=_FakeRouter(),
        data_dir=tmp_path,
    )
    assert res["ok"] is True
    assert "Требуется обновление системы." in res["translated_text"]
    assert res["model"] == "local-test"
    assert len(st.translation_history()) == 1

    no_router = st.translate_text("Hello world", target_lang="ru", router=None)
    assert no_router["ok"] is False and no_router["source_text"] == "Hello world"


def test_block2_bus_and_skills_integration(tmp_path, monkeypatch):
    assert "translator.action" in _KNOWN_TYPES
    assert "dictation.action" in _KNOWN_TYPES

    reg = SkillRegistry()
    names = {s["name"] for s in reg.list_skills()}
    for skill_name in ("music-services", "voice-dictation", "screen-translator"):
        assert skill_name in names

    core = NoahCore.__new__(NoahCore)
    core._config = {}
    core._router = type(
        "_R",
        (),
        {"chat": lambda _s, msgs, **_kw: ("Переведённый текст", [], "fake-llm")},
    )()
    bus = _FakeBus()

    img = tmp_path / "shot.png"
    img.write_bytes(b"fake")
    monkeypatch.setattr(st, "extract_ocr_text", lambda _p, **_kw: "Translated text")

    _process_bus_message(
        core,
        bus,
        {"type": "translator.action", "action": "capture_translate", "target_lang": "ru", "image_path": str(img)},
    )
    assert bus.sent[-1]["type"] == "translator.result"
    assert bus.sent[-1]["ok"] is True
    assert bus.sent[-1]["translated_text"] == "Переведённый текст"

    bus.sent.clear()
    _process_bus_message(
        core,
        bus,
        {"type": "dictation.action", "action": "format_text", "text": "тест запятая два точка"},
    )
    assert bus.sent[-1]["type"] == "dictation.result"
    assert bus.sent[-1]["ok"] is True
    assert bus.sent[-1]["text"] == "Тест, два."


def test_translator_keeps_simultaneous_capture_files_separate_and_disposable(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from PIL import Image, ImageGrab

    barrier = Barrier(2, timeout=5)
    captures = []
    monkeypatch.setattr(st, 'app_data_dir', lambda: tmp_path)
    st.clear_translation_history()

    def grab(*, bbox):
        captures.append(bbox)
        return Image.new('RGB', (10, 10), (bbox[0], 0, 0))

    def ocr(path, **_):
        barrier.wait()
        with Image.open(path) as img:
            return 'Open settings' if img.getpixel((0, 0))[0] == 10 else 'Close settings'

    class Router:
        def chat(self, messages, **_):
            return ('Откройте настройки' if 'Open settings' in messages[-1]['content'] else 'Закройте настройки', [], 'fixture')

    monkeypatch.setattr(ImageGrab, 'grab', grab)
    monkeypatch.setattr(st, 'extract_ocr_text', ocr)
    assert not st.translate_screen(region=[0, 0, .1, 10])['ok']
    assert not captures
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(st.translate_screen, region=[x, 0, 10, 10], router=Router()) for x in (10, 20)]
        opened, closed = [future.result(timeout=8) for future in pending]
    assert opened['translated_text'] == 'Откройте настройки'
    assert closed['translated_text'] == 'Закройте настройки'
    assert not opened['image_path'] and not closed['image_path']
    assert len(st.translation_history()) == 2 and not list(tmp_path.iterdir())
    st.clear_translation_history()


def test_text_translation_preserves_structure_and_does_not_guess_english_or_clip():
    sent = []

    def chat(messages, **_):
        sent.append(messages[-1]['content'])
        return 'The update is ready.', [], 'fixture'

    router = SimpleNamespace(chat=chat)
    raw = 'La mise à jour est prête.\n    42\n    !'
    assert st.translate_text(raw, target_lang='en', router=router)['ok']
    assert sent[0].endswith(raw)
    assert not st.translate_text('Bonjour ' * 300, target_lang='en', router=router)['ok']
    assert len(sent) == 1
    assert not st.translate_text('你好世界，这是中文测试内容。', target_lang='ja')['ok']


def test_dictation_session_routes_result_once_and_rejects_restart_until_delivered(monkeypatch):
    import noah.voice as voice

    listeners = []
    results, errors, inserts = [], [], []

    class Listener:
        def __init__(self, on_text, on_error, **_):
            self.text, self.error = on_text, on_error
            listeners.append(self)

        def start(self):
            if len(listeners) == 1:
                self.error('Device unavailable')
                return False
            return True

        def stop(self):
            pass

    monkeypatch.setattr(voice, 'Listener', Listener)
    monkeypatch.setattr(dct, 'insert_text_into_active_window',
                        lambda text, paste_mode: inserts.append((text, paste_mode)) or {'ok': True})
    manager = dct.DictationManager(on_result=results.append, on_error=errors.append)
    assert not manager.start('typo')['ok'] and not listeners
    assert manager.start('chat')['error'] == 'Device unavailable'
    assert manager.start('chat')['active']
    assert manager.stop()['was_active']
    assert manager.status()['state'] == 'recognizing'
    assert manager.start('clipboard')['busy']
    assert len(listeners) == 2
    listeners[1].text('первая фраза точка')
    listeners[1].text('duplicate')
    assert [(r['target'], r['text']) for r in results] == [('chat', 'Первая фраза.')]
    assert not inserts and not errors
    assert manager.start('clipboard')['active']
    assert manager.stop()['ok']
    listeners[1].text('stale result')
    listeners[2].text('вторая фраза точка')
    assert inserts == [('Вторая фраза.', 'clipboard_only')]
    assert manager.status()['state'] == 'idle' and manager.status()['history_count'] == 2
