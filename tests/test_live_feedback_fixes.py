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
    for key in ("android", "aria-3d", "seed-san", "cat-cc0", "dragon-cc0"):
        assert key in models, f"Встроенный аватар {key} отсутствует"
        assert models[key]["ready"] is True
        assert alib.is_builtin(key) is True
        assert alib.portrait_path(key) is not None
    assert "Robot" in models["android"]["name"] or "Ной" in models["android"]["name"]
    for opt_key, label in (("anime-girl", "Мира"), ("anime-boy", "Кай")):
        assert opt_key in models and opt_key in alib.ONLINE_OPENSOURCE_MODELS
        assert alib.is_builtin(opt_key) is False
        assert label in models[opt_key]["name"]

    av_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    assert "def _draw_portrait_2d(" in av_src
    assert "self._push_web3d_moving(dx_total / dist_total, -dy_total / dist_total, cur_px_s)" in av_src
    assert "def _push_web3d_moving(self, vx: float, vy: float, px_per_sec: float = 0.0)" in av_src


def test_block1_web3d_all_4_builtins_and_walking_sync():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js не установлен")

    script = r"""
import { registerHooks } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { pathToFileURL } from 'node:url';

const root = path.resolve('./noah/ui/web3d');
const vendor = path.join(root, 'vendor');
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'three') return { url: pathToFileURL(path.join(vendor, 'three.module.js')).href, shortCircuit: true };
    if (specifier.startsWith('three/addons/')) return { url: pathToFileURL(path.join(vendor, 'jsm', specifier.slice('three/addons/'.length))).href, shortCircuit: true };
    if (specifier === '@pixiv/three-vrm') return { url: pathToFileURL(path.join(vendor, 'three-vrm.module.min.js')).href, shortCircuit: true };
    return nextResolve(specifier, context);
  },
});

const THREE = await import('three');
const { GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js');
const ThreeVRM = await import('@pixiv/three-vrm');

const fake2d = {
  createRadialGradient() { return { addColorStop() {} }; },
  createLinearGradient() { return { addColorStop() {} }; },
  fillRect() {}, clearRect() {}, beginPath() {}, arc() {}, fill() {}, stroke() {},
};
const fakeCanvas = {
  width: 320, height: 320, style: {}, clientWidth: 320, clientHeight: 320,
  addEventListener() {},
  getContext(k) { return k === '2d' ? fake2d : {}; },
  toDataURL() { return ''; },
};
globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.location = { search: '?style=android' };
globalThis.document = {
  body: { classList: { add() {} }, appendChild() {}, style: {} },
  getElementById: () => fakeCanvas,
  createElement: (t) => t === 'canvas' ? { ...fakeCanvas, style: {} } : { style: {}, classList: { add() {} }, addEventListener() {}, appendChild() {} },
};
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {};
globalThis.innerWidth = 320; globalThis.innerHeight = 320; globalThis.devicePixelRatio = 1;
globalThis.addEventListener = () => {}; globalThis.removeEventListener = () => {};
globalThis.createImageBitmap = async () => ({ width: 16, height: 16, close() {} });

globalThis.__THREE__ = {
  ...THREE,
  WebGLRenderer: class {
    constructor(o) { this.domElement = o.canvas || fakeCanvas; this.shadowMap = {}; this.outputColorSpace = THREE.SRGBColorSpace; }
    setPixelRatio() {} setSize() {} setDrawingBufferSize() {} setClearColor() {} render() {} dispose() {} getContext() { return {}; }
  },
  PMREMGenerator: class { fromScene() { return { texture: new THREE.Texture() }; } dispose() {} },
};
globalThis.__ADDONS__ = { GLTFLoader };
globalThis.__THREE_VRM__ = ThreeVRM;

GLTFLoader.prototype.loadAsync = async function(url) {
  let u = String(url);
  if (u.startsWith('/builtin-models/')) u = 'models/' + u.slice('/builtin-models/'.length);
  else u = u.replace(/^\.?\//, '');
  const fp = path.join(root, u);
  const buf = fs.readFileSync(fp);
  return await this.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), path.dirname(fp) + '/');
};

const rawSrc = fs.readFileSync(path.join(root, 'scene.js'), 'utf8')
  .replace(/import \* as THREE from .*?;/, 'const THREE = globalThis.__THREE__;')
  .replace(/import \{ GLTFLoader \} from .*?;/, 'const { GLTFLoader } = globalThis.__ADDONS__;')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, 'const { VRMLoaderPlugin, VRMUtils } = globalThis.__THREE_VRM__;')
  + '\nglobalThis.__WALK_PROBE__ = () => ({ state, stepLiveness });\n';

vm.runInThisContext(rawSrc, { filename: 'scene.js' });
const api = globalThis.window.NoahAvatarAPI;
const probe = globalThis.__WALK_PROBE__;

const out = {};
for (const style of ['android', 'aria-3d', 'seed-san', 'cat-cc0', 'dragon-cc0']) {
  await api.setStyle(style);
  api.setState('speaking');
  api.setEmotion('happy');
  api.setMoving(0.9, 0.1, 72);
  probe().stepLiveness(1.0, 0.016);
  probe().stepLiveness(1.25, 0.016);
  const s = api.getStats();
  out[style] = {
    mode: s.mode,
    subtype: s.subtype,
    clips: s.clips,
    hasBones: s.hasBones,
    bonesCount: s.bonesCount,
    moving: s.moving,
    walkCycle: Number(probe().state.walkCycle.toFixed(3)),
    tris: s.triangles,
  };
}
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    rep = json.loads(r.stdout.strip().splitlines()[-1])
    assert rep["android"]["mode"] == "glb" and rep["android"]["subtype"] == "aurora_companion"
    assert "walk" in rep["android"]["clips"]
    for k in ("aria-3d", "seed-san"):
        assert rep[k]["mode"] == "vrm" and rep[k]["bonesCount"] >= 19
    assert rep["cat-cc0"]["mode"] == "glb" and rep["dragon-cc0"]["mode"] == "glb"
    assert all(rep[s]["moving"] is True and rep[s]["tris"] > 1000 for s in rep)
    assert rep["aria-3d"]["walkCycle"] > 0.0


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

    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert "_toggle_ears_clicked" not in panel_src
    assert "isl.mic_toggle_requested.connect(self._ears_clicked)" in panel_src
    assert 'self._settings_tabs.addTab(_t1_sc, "Островок, Обучение и Мобильный")' in panel_src
    assert "self._subtab_bar = QFrame()" in panel_src
    assert "self._sensor_timer.setInterval(1500)" in panel_src

    # Teach Me шаги ссылаются на реальные разделы/вкладки
    pairdrop_txt = " ".join(s.instruction for s in BUILTIN_TEACH_RECIPES["pairdrop_mobile"]["steps"])
    assert "Островок, Обучение и Мобильный" in pairdrop_txt
