"""Регрессионные тесты по багам живого запуска v1.0 на Windows 10."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_avatar_2d_aria_and_android_no_invalid_qt_methods(monkeypatch):
    """Проверка краш-лупа из лога Windows: ни в одном методе 2D-аватара нет QPainterPath.quadraticCurveTo и т.п."""
    src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    for bad in ("quadraticCurveTo", "bezierCurveTo", "beginPath", "createLinearGradient"):
        assert bad not in src, f"Найден недопустимый метод Canvas API в avatar.py: {bad}"

    # Строгий stub PySide6, разрешающий только реальные методы QPainterPath
    class _StrictPath:
        def moveTo(self, *a): pass
        def lineTo(self, *a): pass
        def cubicTo(self, *a): pass
        def quadTo(self, *a): pass
        def addEllipse(self, *a): pass
        def addRect(self, *a): pass
        def addRoundedRect(self, *a): pass
        def closeSubpath(self): pass

    class _StrictPainter:
        CompositionMode_Source = 1
        CompositionMode_SourceOver = 2
        Antialiasing = 1
        SmoothPixmapTransform = 2

        def __init__(self, *_a):
            self._active = True
            self.ended = False

        def isActive(self):
            return self._active

        def setCompositionMode(self, *_a): pass
        def fillRect(self, *_a): pass
        def setRenderHint(self, *_a): pass
        def setBrush(self, *_a): pass
        def setPen(self, *_a): pass
        def drawEllipse(self, *_a): pass
        def drawArc(self, *_a): pass
        def drawPath(self, *_a): pass
        def drawRoundedRect(self, *_a): pass
        def drawLine(self, *_a): pass
        def save(self): pass
        def restore(self): pass
        def translate(self, *_a): pass
        def rotate(self, *_a): pass
        def scale(self, *_a): pass
        def setClipPath(self, *_a): pass
        def setClipping(self, *_a): pass
        def drawPixmap(self, *_a): pass

        def end(self):
            self._active = False
            self.ended = True

    class _Dummy:
        def __init__(self, *_a, **_kw): pass
        def __getattr__(self, _name):
            return _Dummy()
        def __call__(self, *_a, **_kw):
            return _Dummy()

    class _StrictQColor:
        def __init__(self, *_a): pass
        def setAlphaF(self, *_a): pass

    class _StrictGrad:
        def __init__(self, *_a): pass
        def setColorAt(self, *_a): pass

    fake_qtcore = types.ModuleType("PySide6.QtCore")
    fake_qtcore.Qt = types.SimpleNamespace(
        FramelessWindowHint=1, WindowStaysOnTopHint=2, Tool=4,
        WA_TranslucentBackground=8, WA_NoSystemBackground=16, WA_OpaquePaintEvent=32,
        NoPen=0, NoBrush=0, SolidLine=1, RoundCap=1, LeftButton=1,
        transparent=0,
    )
    fake_qtcore.QTimer = _Dummy
    fake_qtcore.QPoint = _Dummy
    fake_qtcore.QPointF = lambda *a: a
    fake_qtcore.QRectF = lambda *a: a
    fake_qtcore.Signal = lambda *a: object()

    fake_qtgui = types.ModuleType("PySide6.QtGui")
    fake_qtgui.QPainter = _StrictPainter
    fake_qtgui.QPainterPath = _StrictPath
    fake_qtgui.QColor = _StrictQColor
    fake_qtgui.QRadialGradient = _StrictGrad
    fake_qtgui.QLinearGradient = _StrictGrad
    fake_qtgui.QPen = _Dummy
    fake_qtgui.QBrush = _Dummy
    fake_qtgui.QRegion = _Dummy
    fake_qtgui.QPixmap = _Dummy

    class _BaseWidget:
        def __init__(self, *_a, **_kw): pass
        def setFixedSize(self, *_a): pass
        def setWindowFlags(self, *_a): pass
        def setAttribute(self, *_a): pass
        def setAutoFillBackground(self, *_a): pass
        def setMouseTracking(self, *_a): pass
        def width(self): return 180
        def height(self): return 180
        def rect(self): return (0, 0, 180, 180)
        def update(self): pass
        def setMask(self, *_a): pass
        def clearMask(self): pass

    fake_qtwidgets = types.ModuleType("PySide6.QtWidgets")
    fake_qtwidgets.QWidget = _BaseWidget
    fake_qtwidgets.QMenu = _Dummy
    fake_qtwidgets.QApplication = _Dummy

    fake_pyside = types.ModuleType("PySide6")
    fake_pyside.QtCore = fake_qtcore
    fake_pyside.QtGui = fake_qtgui
    fake_pyside.QtWidgets = fake_qtwidgets

    for k, mod in (
        ("PySide6", fake_pyside),
        ("PySide6.QtCore", fake_qtcore),
        ("PySide6.QtGui", fake_qtgui),
        ("PySide6.QtWidgets", fake_qtwidgets),
    ):
        monkeypatch.setitem(sys.modules, k, mod)
    prev_av = sys.modules.get("noah.ui.avatar")
    sys.modules.pop("noah.ui.avatar", None)
    try:
        import noah.ui.avatar as avmod
        av = avmod.Avatar(size=180, renderer="qpainter", embedded=True)
        for st in ("android", "aria-3d"):
            av.set_style(st)
            av.set_speaking(True, 0.7)
            av.set_emotion("happy")
            av.paintEvent(None)
    finally:
        if prev_av is not None:
            sys.modules["noah.ui.avatar"] = prev_av
        else:
            sys.modules.pop("noah.ui.avatar", None)


def test_web3d_glb_normalization_framing_and_stage_bg():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js не установлен в среде теста")

    script = r"""
import fs from 'node:fs';
import vm from 'node:vm';
import * as THREE from './noah/ui/web3d/vendor/three.module.js';

const src = fs.readFileSync('./noah/ui/web3d/scene.js', 'utf8')
  .replace(/import \* as THREE from .*?;/, '')
  .replace(/import \{ GLTFLoader \} from .*?;/, '')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, '');

class MockWebGLRenderer {
  constructor() { this.outputColorSpace = ''; this.toneMapping = 0; this.toneMappingExposure = 1; }
  setPixelRatio() {} setSize() {} setDrawingBufferSize() {} setClearColor() {} render() {}
}
const MockTHREE = { ...THREE };
MockTHREE.WebGLRenderer = MockWebGLRenderer;
MockTHREE.PMREMGenerator = class {
  compileEquirectangularShader() {}
  fromScene() { return { texture: new THREE.Texture() }; }
  dispose() {}
};

const bodyClasses = new Set();
const ctx = vm.createContext({
  THREE: MockTHREE,
  GLTFLoader: class { register() {} },
  VRMLoaderPlugin: class {},
  VRMUtils: { deepDispose() {}, removeUnnecessaryVertices() {}, removeUnnecessaryJoints() {}, rotateVRM0() {} },
  document: {
    body: { classList: { add: (c) => bodyClasses.add(c) } },
    getElementById: () => ({ width: 220, height: 220, style: {} }),
    createElement: () => ({ width: 256, height: 256, getContext: () => ({
      fillStyle: '', strokeStyle: '', lineWidth: 1,
      save: () => {}, restore: () => {}, translate: () => {}, scale: () => {},
      createLinearGradient: () => ({ addColorStop: () => {} }),
      createRadialGradient: () => ({ addColorStop: () => {} }),
      fillRect: () => {}, beginPath: () => {}, arc: () => {}, fill: () => {},
      moveTo: () => {}, lineTo: () => {}, stroke: () => {},
    }) }),
  },
  window: {
    devicePixelRatio: 1, innerWidth: 220, innerHeight: 220,
    location: { search: '?style=cyborg&bg=stage' },
    addEventListener: () => {},
  },
  performance: { now: () => 0 },
  requestAnimationFrame: () => {},
  URLSearchParams, console, Math, Number, String, Boolean, Object, Array,
});
vm.runInContext(src, ctx, { filename: 'scene.js' });

const out = vm.runInContext(`(() => {
  // 1) Статический GLB (без скелета, смещён в сторону и нестандартного масштаба)
  const staticMesh = new THREE.Mesh(new THREE.BoxGeometry(0.8, 3.3, 0.6), new THREE.MeshStandardMaterial());
  staticMesh.position.set(2.5, 4.0, -1.2);
  const staticRoot = new THREE.Group();
  staticRoot.add(staticMesh);

  clearModel();
  activeRoot = staticRoot;
  state.mode = 'glb';
  glbRig = bindGlbSkeleton(activeRoot);
  normalizeExternalRoot(activeRoot);
  glbRig.baseX = activeRoot.position.x;
  glbRig.baseY = activeRoot.position.y;
  glbRig.baseZ = activeRoot.position.z;
  glbRig.baseRotY = activeRoot.rotation.y;
  scene.add(activeRoot);
  fitCameraToObject(activeRoot);
  const boxStatic = new THREE.Box3().setFromObject(activeRoot);
  const cStatic = new THREE.Vector3();
  const sStatic = new THREE.Vector3();
  boxStatic.getCenter(cStatic);
  boxStatic.getSize(sStatic);
  state.cameraMode = 'portrait';
  fitCameraToObject(activeRoot);
  const camPortraitX = camera.position.x;
  const camPortraitZ = camera.position.z;
  state.speaking = true;
  state.speakLevel = 0.8;
  stepLiveness(1.25, 0.016);
  const rotAfterLive = activeRoot.rotation.y;

  // 2) Скелетный GLB с Mixamo/Grab3D костями в Т-позе
  const skRoot = new THREE.Group();
  const bHead = new THREE.Bone(); bHead.name = 'mixamorig:Head'; bHead.position.y = 1.5;
  const bArmL = new THREE.Bone(); bArmL.name = 'Bip01_L_UpperArm';
  const bForeL = new THREE.Bone(); bForeL.name = 'LowerArm.L'; bForeL.position.x = 0.3;
  bArmL.add(bForeL);
  const bArmR = new THREE.Bone(); bArmR.name = 'RightArm';
  const bForeR = new THREE.Bone(); bForeR.name = 'RightForeArm'; bForeR.position.x = -0.3;
  bArmR.add(bForeR);
  const body = new THREE.Mesh(new THREE.BoxGeometry(0.5, 1.6, 0.3), new THREE.MeshStandardMaterial());
  body.position.y = 0.8;
  skRoot.add(bHead, bArmL, bArmR, body);
  clearModel();
  activeRoot = skRoot;
  state.mode = 'glb';
  glbRig = bindGlbSkeleton(activeRoot);
  return {
    cStaticX: Number(cStatic.x.toFixed(3)),
    cStaticZ: Number(cStatic.z.toFixed(3)),
    minYStatic: Number(boxStatic.min.y.toFixed(3)),
    hStatic: Number(sStatic.y.toFixed(3)),
    camPortraitX: Number(camPortraitX.toFixed(3)),
    camPortraitZ: Number(camPortraitZ.toFixed(3)),
    rotAfterLive: Number(rotAfterLive.toFixed(4)),
    hasBones: glbRig.hasBones,
    boneKeys: Object.keys(glbRig.bones).sort(),
    armLRotZ: Number(bArmL.rotation.z.toFixed(3)),
    armRRotZ: Number(bArmR.rotation.z.toFixed(3)),
  };
})()`, ctx);
out.stageBg = Array.from(bodyClasses);
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    rep = json.loads(r.stdout.strip().splitlines()[-1])
    assert "stage-bg" in rep["stageBg"]
    assert abs(rep["cStaticX"]) < 0.02
    assert abs(rep["cStaticZ"]) < 0.02
    assert abs(rep["minYStatic"]) < 0.02
    assert 1.60 <= rep["hStatic"] <= 1.70
    assert abs(rep["camPortraitX"]) < 0.02
    assert rep["camPortraitZ"] < 2.3
    assert rep["rotAfterLive"] != 0.0
    assert rep["hasBones"] is True
    assert {"armL", "armR", "foreL", "foreR", "head"} <= set(rep["boneKeys"])
    assert abs(rep["armLRotZ"]) > 0.5 and abs(rep["armRRotZ"]) > 0.5


def test_chat_regen_bypasses_cache_raises_temp_and_avoids_duplicate_user(tmp_path):
    from noah.core import _process_bus_message
    from noah.memory import Memory

    calls: list[dict] = []

    class _FakeRouter:
        routes = None

        def chat(self, messages, tools=None, role="main", on_delta=None,
                 cancel_event=None, task_profile="", unlimited=None, temperature=None):
            calls.append({"messages": messages, "temperature": temperature})
            if len(calls) == 1:
                return ("Первый вариант ответа: я умею искать в интернете и ставить напоминания.", [], "main")
            return ("Второй (альтернативный) вариант: могу работать с файлами, кодом, студией и автоматизацией!", [], "main")

    class _FakeBus:
        def __init__(self):
            self.sent = []

        def send(self, m):
            self.sent.append(m)

    from noah.core import NoahCore
    import threading
    core = NoahCore.__new__(NoahCore)
    core._config = {
        "memory": {"context_messages": 14},
        "brains": {"local": {"fast": True, "model": "qwen2.5:7b"}},
        "ui": {"language": "ru"},
    }
    core._memory = Memory(tmp_path / "mem.db", profile="default")
    core._router = _FakeRouter()
    core._bus = None
    core._tools_schema = []
    core._action_execute = None
    core._journal_file = None
    core._mind = None
    core._personal = None
    core._scoped_mem = None
    core._profile = "default"
    core._context_compressor = None
    core._chat_cancel_event = threading.Event()
    core._chat_seq = 0
    core._answer_cache = {}
    core._answer_cache_lock = threading.Lock()
    core._ui_bus_seen = False
    core._skills = None
    core._stopped = False
    core._set_bg_active = lambda _v=True: None

    bus = _FakeBus()
    q = "Объясни принцип работы теплового насоса простыми словами"
    # Первый обычный вопрос (уходит в кэш!)
    _process_bus_message(core, bus, {"type": "chat.user", "text": q, "rid": "r1"})
    first = [m for m in bus.sent if m.get("type") == "chat.assistant"][-1]
    assert "Первый вариант" in first["text"]

    # Повторный вопрос с новой историей образует новый контекст кэша.
    _process_bus_message(core, bus, {"type": "chat.user", "text": q, "rid": "r2"})
    assert len(calls) == 2

    # А теперь нажали «↻ Вариант» (chat.regen) — кэш ОБХОДИТСЯ, температура повышена, ответ иной!
    _process_bus_message(core, bus, {
        "type": "chat.regen",
        "text": q,
        "previous_answers": [first["text"]],
        "variant": 2,
        "rid": "regen-2",
    })
    second = [m for m in bus.sent if m.get("type") == "chat.assistant"][-1]
    assert len(calls) == 3
    assert calls[-1]["temperature"] >= 0.85
    assert "альтернативный" in second["text"].lower()
    assert second["branch"] is True
    assert second["variant"] == 2
    assert second["brain"] == "вариант №2"
    assert second["text"] != first["text"]
    sys_txt = calls[-1]["messages"][0]["content"]
    assert "Первый вариант ответа" in sys_txt

    # И user-вопрос в памяти НЕ задублировался
    hist = core._memory.context(limit=20)
    user_msgs = [m for m in hist if m["role"] == "user" and m["content"] == q]
    assert len(user_msgs) == 2  # от r1 и r2 (regen не добавил третьего дубля)

    # Даже для quick_reply-вопроса «Что ты умеешь?» chat.regen обходит _quick_reply и идёт в LLM
    _process_bus_message(core, bus, {"type": "chat.user", "text": "Что ты умеешь?", "rid": "r3"})
    assert len(calls) == 3  # ответил _quick_reply
    _process_bus_message(core, bus, {"type": "chat.regen", "text": "Что ты умеешь?", "variant": 2, "rid": "regen-q"})
    assert len(calls) == 4  # _quick_reply обойдён!


def test_studio_appgen_n8n_and_panel_contracts(tmp_path, monkeypatch):
    from noah.core import _process_bus_message
    from noah.actions import appgen as ag_mod
    from noah.actions import n8n as n8n_mod

    class _Bus:
        def __init__(self):
            self.sent = []

        def send(self, m):
            self.sent.append(m)

    class _Core:
        _config = {"remote": {"port": 8800}}
        _mind = None

        def reload_runtime_config(self):
            pass

    bus = _Bus()
    core = _Core()

    # 1) Studio engine start when missing returns ok=False (so progressbar can hide)
    monkeypatch.setattr(
        "noah.actions.studio.discover_studio_engines",
        lambda: {
            "comfyui": {"installed": False, "running": False, "path": "", "url": "http://127.0.0.1:8188"},
            "moneyprinter": {"installed": False, "running": False, "path": "", "url": "http://127.0.0.1:8501"},
        },
    )
    _process_bus_message(core, bus, {"type": "studio.action", "action": "engine", "sub": "start", "engine": "comfyui"})
    st_res = bus.sent[-1]
    assert st_res["type"] == "studio.result"
    assert st_res["ok"] is False
    assert "Установить comfyui" in st_res["message"]

    # 2) Appgen generate with empty name does not fail with "'my-app' уже существует"
    monkeypatch.setattr(ag_mod, "_apps_dir", lambda: str(tmp_path / "apps"))
    _process_bus_message(core, bus, {
        "type": "appgen.action", "action": "generate",
        "name": "", "description": "Канбан доска", "kind": "web",
    })
    g1 = bus.sent[-1]
    assert g1["ok"] is True and g1["slug"]
    _process_bus_message(core, bus, {
        "type": "appgen.action", "action": "generate",
        "name": "", "description": "Канбан доска", "kind": "web",
    })
    g2 = bus.sent[-1]
    assert g2["ok"] is True and g2["slug"] != g1["slug"]
    assert len(g2["apps"]) == 2

    # 3) n8n automation status is human-readable, NOT raw JSON
    monkeypatch.setattr(n8n_mod, "detect_n8n", lambda: {
        "alive": False, "base_url": "http://127.0.0.1:5678",
        "has_n8n_cli": False, "has_npx": False, "has_node": False,
        "has_docker": False, "managed_running": False, "local_rules_count": 0,
    })
    _process_bus_message(core, bus, {"type": "automation.action", "action": "status"})
    n8_res = bus.sent[-1]
    assert not n8_res["message"].lstrip().startswith("{")
    assert "Сервер n8n" in n8_res["message"]
    assert "Локальный движок правил" in n8_res["message"]

    # 4) Panel UI contracts + strict CRLF
    panel_raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert panel_raw.count(b"\r\n") == panel_raw.count(b"\n")
    from tests.panel_source import panel_implementation_source
    ptxt = panel_implementation_source()
    for marker in (
        "⬇ Установить ComfyUI",
        "⬇ Установить MoneyPrinter",
        "⚙ Настроить n8n",
        "def _fit_combo_popup(",
        "_seen_chat_rids",
        "_regen_answers",
        "Созданные приложения (клик — выбрать, двойной клик — запустить):",
        "📂 Папка",
        "self.send_btn.clicked.connect(self._send_from_composer)",
        "self.input.returnPressed.connect(self._send_from_composer)",
        "elif idx == self.PAGE_SETTINGS:",
        "AdjustToMinimumContentsLengthWithIcon",
    ):
        assert marker in ptxt, f"В panel.py не найден ожидаемый маркер: {marker}"
    assert "self.send_btn.clicked.connect(self._send)" not in ptxt


def test_remote_ask_chat_ignores_chat_status_and_validates_content_length(tmp_path, monkeypatch):
    import socket
    import threading
    import http.client
    from noah.actions import appgen as ag_mod
    from noah.remote import RemoteServer
    from noah.remote.sync import start_heavy_job

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()

    srv = RemoteServer(port=port, token="tok-remote-fix")
    srv.start()
    try:
        # 1) _on_bus не разблокирует ask_chat на chat.status с тем же rid
        res_holder: dict = {}
        srv.state.bus.send = lambda _msg: None

        def _ask():
            res_holder["out"] = srv.state.ask_chat("Привет", "rid-1")

        t = threading.Thread(target=_ask, daemon=True)
        t.start()
        for _ in range(50):
            if "rid-1" in srv.state._pending:
                break
            threading.Event().wait(0.02)
        srv.state._on_bus({"type": "chat.status", "state": "thinking", "rid": "rid-1"})
        threading.Event().wait(0.05)
        assert "out" not in res_holder, "chat.status не должен разблокировать ask_chat"
        srv.state._on_bus({"type": "chat.assistant", "text": "Полный ответ", "rid": "rid-1", "brain": "main"})
        t.join(timeout=2.0)
        assert res_holder["out"]["ok"] is True
        assert res_holder["out"]["answer"] == "Полный ответ"

        # 2) Защита от отрицательного / огромного Content-Length в do_POST
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.putrequest("POST", "/api/chat")
        conn.putheader("X-Noah-Token", "tok-remote-fix")
        conn.putheader("Content-Length", "-5")
        conn.endheaders()
        resp = conn.getresponse()
        assert resp.status == 400
        conn.close()

        conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn2.putrequest("POST", "/api/chat")
        conn2.putheader("X-Noah-Token", "tok-remote-fix")
        conn2.putheader("Content-Length", str(50 * 1024 * 1024))
        conn2.endheaders()
        resp2 = conn2.getresponse()
        assert resp2.status == 413
        conn2.close()
    finally:
        srv.stop()

    # 3) Повторный start_heavy_job(kind="appgen") с пустым name не падает на коллизии имён
    monkeypatch.setattr(ag_mod, "_apps_dir", lambda: str(tmp_path / "sync_apps"))
    j1 = start_heavy_job(kind="appgen", prompt="Трекер привычек", params={"use_llm": False}, confirmed=True, sync_wait_s=5.0)
    j2 = start_heavy_job(kind="appgen", prompt="Трекер привычек", params={"use_llm": False}, confirmed=True, sync_wait_s=5.0)
    assert j1["status"] == "done" and "уже существует" not in j1["summary"].lower()
    assert j2["status"] == "done" and "уже существует" not in j2["summary"].lower()


def test_hwprobe_ram_gb_windows_fallback_without_psutil(monkeypatch):
    import builtins
    import noah.hwprobe as hp

    real_import = builtins.__import__

    def _no_psutil(name, *args, **kwargs):
        if name == "psutil":
            raise ImportError("psutil mocked missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_psutil)
    monkeypatch.setattr(hp.sys, "platform", "win32")

    class _FakeKernel32:
        @staticmethod
        def GlobalMemoryStatusEx(ptr):
            ptr._obj.ullTotalPhys = 32 * (1 << 30)
            return 1

    fake_ctypes = types.SimpleNamespace(
        Structure=__import__("ctypes").Structure,
        c_ulong=__import__("ctypes").c_ulong,
        c_ulonglong=__import__("ctypes").c_ulonglong,
        sizeof=__import__("ctypes").sizeof,
        byref=__import__("ctypes").byref,
        windll=types.SimpleNamespace(kernel32=_FakeKernel32()),
    )
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    assert hp._ram_gb() == 32.0


def test_sandbox_boot_loads_sitecustomize_with_isolated_python(tmp_path):
    """Даже при запуске python -I (где PYTHONPATH игнорируется, как при Windows ._pth),
    sandbox_python загружает sitecustomize.py через _noah_sb_boot.py и блокирует сеть."""
    import subprocess
    from noah.actions import sandbox as sb

    sb._write_network_guard_sitecustomize(str(tmp_path))
    target = tmp_path / "run.py"
    target.write_text(
        "import socket; s = socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))\n",
        encoding="utf-8",
    )
    boot = sb._write_sandbox_boot(str(tmp_path), target_script=str(target))
    env = sb._sanitized_sandbox_env(str(tmp_path), allow_network=False)
    r = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", boot],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    out = (r.stderr or "") + (r.stdout or "")
    assert r.returncode != 0
    assert "Песочница Ноя" in out or "запрещено" in out, f"got: {out!r}"

