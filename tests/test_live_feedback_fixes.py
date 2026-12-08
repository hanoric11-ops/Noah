"""Регрессионные тесты исправлений по живому фидбэку (Блоки 1–4)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_block1_builtin_avatars_and_roaming_contracts():
    from noah.ui import avatar_lib as alib

    models = {m["style"]: m for m in alib.list_models()}
    for key in ("android", "aria-3d", "anime-girl", "anime-boy"):
        assert key in models, f"Встроенный аватар {key} отсутствует"
        assert models[key]["ready"] is True
        assert alib.is_builtin(key) is True
    assert "Сфера" in models["android"]["name"]
    assert "Мира" in models["anime-girl"]["name"]
    assert "Кай" in models["anime-boy"]["name"]

    av_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    assert "def _draw_anime_2d(" in av_src
    assert "self._push_web3d_moving(dx_total / dist_total, -dy_total / dist_total, cur_px_s)" in av_src
    assert "def _push_web3d_moving(self, vx: float, vy: float, px_per_sec: float = 0.0)" in av_src
    assert 'if self._style in ("anime-girl", "anime-boy"):' in av_src


def test_block1_web3d_all_4_builtins_and_walking_sync():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js не установлен")

    script = r"""
import fs from 'node:fs';
import vm from 'node:vm';
import * as THREE from './noah/ui/web3d/vendor/three.module.js';

const rawSrc = fs.readFileSync('./noah/ui/web3d/scene.js', 'utf8')
  .replace(/import \* as THREE from .*?;/, '')
  .replace(/import \{ GLTFLoader \} from .*?;/, '')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, '');

class MockWebGLRenderer {
  constructor() { this.outputColorSpace = ''; this.toneMapping = 0; this.toneMappingExposure = 1; }
  setPixelRatio() {} setSize() {} setClearColor() {} render() {}
}
const MockTHREE = Object.create(THREE);
MockTHREE.WebGLRenderer = MockWebGLRenderer;
MockTHREE.PMREMGenerator = class {
  compileEquirectangularShader() {}
  fromScene() { return { texture: new THREE.Texture() }; }
  dispose() {}
};

const ctx = vm.createContext({
  THREE: MockTHREE,
  GLTFLoader: class { register() {} },
  VRMLoaderPlugin: class {},
  VRMUtils: { deepDispose() {}, removeUnnecessaryVertices() {}, removeUnnecessaryJoints() {}, rotateVRM0() {} },
  document: {
    body: { classList: { add: () => {} } },
    getElementById: () => ({ width: 320, height: 320, style: {} }),
    createElement: () => ({ width: 256, height: 256, getContext: () => ({
      fillStyle: '', strokeStyle: '', lineWidth: 1,
      save: () => {}, restore: () => {}, translate: () => {}, scale: () => {},
      createLinearGradient: () => ({ addColorStop: () => {} }),
      createRadialGradient: () => ({ addColorStop: () => {} }),
      fillRect: () => {}, beginPath: () => {}, arc: () => {},
      fill: () => {}, moveTo: () => {}, lineTo: () => {}, stroke: () => {},
    }) }),
  },
  window: {
    devicePixelRatio: 1, innerWidth: 320, innerHeight: 320,
    location: { search: '?style=android' },
    addEventListener: () => {},
  },
  performance: { now: () => 1000 },
  requestAnimationFrame: () => {},
  URLSearchParams, console, Math, Number, String, Boolean, Object, Array, Float32Array, Uint16Array,
});
vm.runInContext(rawSrc, ctx, { filename: 'scene.js' });

const out = {};
for (const style of ['android', 'aria-3d', 'anime-girl', 'anime-boy']) {
  out[style] = vm.runInContext(`(() => {
    window.NoahAvatarAPI.setStyle('${style}');
    window.NoahAvatarAPI.setState('speaking');
    window.NoahAvatarAPI.setEmotion('happy');
    window.NoahAvatarAPI.setMoving(0.9, 0.1, 72);
    stepLiveness(1.0, 0.016);
    stepLiveness(1.25, 0.016);
    const s = window.NoahAvatarAPI.getStats();
    return {
      isNoahSphere: Boolean(builtinRig && builtinRig.isNoahSphere),
      isAnime: Boolean(builtinRig && builtinRig.isAnime),
      isAria: Boolean(builtinRig && builtinRig.isAria),
      hasBones: s.hasBones,
      bonesCount: s.bonesCount,
      moving: s.moving,
      walkCycle: Number(state.walkCycle.toFixed(3)),
    };
  })()`, ctx);
}
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    rep = json.loads(r.stdout.strip().splitlines()[-1])
    assert rep["android"]["isNoahSphere"] is True and rep["android"]["hasBones"] is True
    assert rep["aria-3d"]["isAria"] is True and rep["aria-3d"]["hasBones"] is True
    assert rep["anime-girl"]["isAnime"] is True and rep["anime-girl"]["bonesCount"] >= 19
    assert rep["anime-boy"]["isAnime"] is True and rep["anime-boy"]["bonesCount"] >= 19
    assert all(rep[s]["moving"] is True for s in rep)
    assert rep["anime-girl"]["walkCycle"] > 0.0


def test_block2_barge_in_noise_filter_and_tool_routing():
    from noah.actions import get_tools_schema
    from noah.core import NoahCore
    from noah.voice import Speaker
    from noah.wake import _has_speech_energy, is_barge_in_stop

    assert is_barge_in_stop("стоп") is True
    assert is_barge_in_stop("стоп алиса стоп") is True
    assert is_barge_in_stop("Ной хватит пожалуйста") is True
    assert is_barge_in_stop("расскажи историю про стоп кран в поезде который долго едет") is False

    # Стационарный монотонный шум (вентилятор) должен отбрасываться без запуска STT
    t = np.linspace(0, 1.5, 24000, dtype=np.float32)
    steady_hum = 0.008 * np.sin(2 * np.pi * 60.0 * t)
    assert _has_speech_energy(steady_hum) is False

    # Речеподобная слоговая модуляция (паузы + всплески) должна пропускаться в STT
    speech_like = np.zeros_like(t)
    speech_like[4000:9000] = 0.09 * np.sin(2 * np.pi * 220.0 * t[4000:9000])
    speech_like[12000:18000] = 0.07 * np.sin(2 * np.pi * 180.0 * t[12000:18000])
    assert _has_speech_energy(speech_like) is True

    # Speaker.stop сразу очищает очередь и ставит abort/stop
    sp = Speaker()
    sp._q.put(("фраза", False))
    sp.stop()
    assert sp._stop_evt.is_set() and sp._abort.is_set()
    assert sp._q.empty()

    # Обычный разговорный текст не включает office / shell / powershell
    tools = get_tools_schema()
    casual = NoahCore._select_tools_for_query(tools, "же работа! как настроение сегодня?")
    names = {(x.get("function") or {}).get("name") for x in (casual or [])}
    assert "office" not in names
    assert "run_shell" not in names
    assert "run_powershell" not in names


def test_block3_ocr_preprocess_and_translator_cyrillic_shortcut(tmp_path):
    from PIL import Image, ImageDraw

    from noah.screen_translator import translate_text
    from noah.screensense import ScreenWatcher

    # Тёмная тема: чёрный фон + яркий текст -> после _prepare_ocr_image должен стать светлым фоном + увеличенным
    dark_img = tmp_path / "dark_ui.png"
    im = Image.new("RGB", (400, 120), (14, 16, 30))
    draw = ImageDraw.Draw(im)
    draw.text((20, 40), "Hello Screen Translator", fill=(240, 245, 255))
    im.save(dark_img)

    prep_path, is_tmp = ScreenWatcher._prepare_ocr_image(dark_img)
    assert is_tmp is True and prep_path.is_file()
    with Image.open(prep_path) as pim:
        assert pim.width >= 600  # 2x Lanczos апскейл с 400 -> 800
        corners = [pim.getpixel((5, 5)), pim.getpixel((pim.width - 5, 5))]
        assert min(corners) > 180  # фон инвертирован в светлый для WinRT/Tesseract OCR
    prep_path.unlink(missing_ok=True)

    # Если OCR-текст уже русский (>75% кириллицы), LLM НЕ должна вызываться (мгновенный возврат)
    called = {"count": 0}

    class _FailIfCalledRouter:
        def chat(self, *args, **kwargs):
            called["count"] += 1
            raise AssertionError("LLM не должна вызываться для чисто русского текста при target_lang='ru'")

    res = translate_text("Командный центр Ноя\nСистемные напоминания\nДиалоги и память",
                         target_lang="ru", router=_FailIfCalledRouter())
    assert res["ok"] is True
    assert called["count"] == 0
    assert "ocr-native" in res["model"]


def test_block4_island_fullscreen_guard_panel_tabs_and_teach():
    from noah.teach_overlay import BUILTIN_TEACH_RECIPES
    from noah.ui.window_perch import DesktopWindow, ScreenBounds, is_fullscreen_app_active

    sb = ScreenBounds(0, 0, 1920, 1080)
    # Собственное полноэкранное/крупное окно Ноя или NoahIsland НЕ должно скрывать Островок
    only_noah = [DesktopWindow(1, "Ной — персональный ассистент", 0, 0, 1920, 1080, True)]
    assert is_fullscreen_app_active(only_noah, sb) is False

    # Настоящая полноэкранная сторонняя игра/видео скрывает Островок
    game = [DesktopWindow(2, "Cyberpunk 2077", 0, 0, 1920, 1080, True)]
    assert is_fullscreen_app_active(game, sb) is True

    # Вызов без аргументов в Linux/Windows не должен кидать TypeError
    assert isinstance(is_fullscreen_app_active([], sb), bool)

    panel_src = (ROOT / "noah" / "ui" / "panel.py").read_bytes().decode("utf-8")
    assert "_toggle_ears_clicked" not in panel_src
    assert "isl.mic_toggle_requested.connect(self._ears_clicked)" in panel_src
    assert 'self._settings_tabs.addTab(_t1_sc, "Островок, Обучение и Мобильный")' in panel_src
    assert "self._subtab_bar = QFrame()" in panel_src
    assert "self._sensor_timer.setInterval(1500)" in panel_src

    # Teach Me шаги ссылаются на реальные разделы/вкладки
    pairdrop_txt = " ".join(s.instruction for s in BUILTIN_TEACH_RECIPES["pairdrop_mobile"]["steps"])
    assert "Островок, Обучение и Мобильный" in pairdrop_txt
