import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const STATE_HEX = {
  idle: 0x38bdf8,
  listening: 0x22d3ee,
  thinking: 0xa78bfa,
  acting: 0xf59e0b,
  waiting_confirm: 0xf472b6,
  error: 0xef4444,
};

const EMOTION_MAP = {
  neutral: {},
  happy: { happy: 0.85 },
  curious: { surprised: 0.42 },
  focused: { relaxed: 0.36 },
  alert: { surprised: 0.68 },
};

const canvas = document.getElementById('stage');
const state = {
  ready: false,
  webgl: false,
  error: '',
  paused: false,
  mode: 'builtin',        // builtin | vrm | glb
  style: 'android',
  cameraMode: 'portrait', // portrait | bust | full
  aiState: 'idle',
  emotion: 'neutral',
  speaking: false,
  speakLevel: 0.0,
  mouth: 0.0,
  blink: 0.0,
  nextBlinkAt: 2.2,
  doubleBlinkPending: false,
  lookX: 0.0,
  lookY: 0.0,
  pointerX: 0.0,
  pointerY: 0.0,
  pointerUntil: 0.0,
  nodImpulse: 0.0,
  nextSaccadeAt: 1.4,
  frameCount: 0,
  fps: 0,
  lastFpsTs: performance.now(),
  triangles: 0,
};

let renderer = null;
let scene = null;
let camera = null;
let envRT = null;
let activeRoot = null;
let currentVrm = null;
let mixer = null;
let builtinRig = null;
let glbRig = null;
let rimLight = null;
let keyLight = null;
let fillLight = null;
let vrmArmsRelaxed = false;
let loadNonce = 0;
const proceduralTextures = [];

function buildStudioEnvMap(glRenderer) {
  try {
    const pmrem = new THREE.PMREMGenerator(glRenderer);
    pmrem.compileEquirectangularShader();
    const envScene = new THREE.Scene();
    envScene.background = new THREE.Color(0x1b1e34);

    const panelTop = new THREE.Mesh(
      new THREE.PlaneGeometry(6, 6),
      new THREE.MeshBasicMaterial({ color: 0xfff8f0, side: THREE.DoubleSide }),
    );
    panelTop.position.set(0, 3.2, 1.0);
    panelTop.rotation.x = Math.PI / 2;
    envScene.add(panelTop);

    const panelCool = new THREE.Mesh(
      new THREE.PlaneGeometry(4, 5),
      new THREE.MeshBasicMaterial({ color: 0x93c5fd, side: THREE.DoubleSide }),
    );
    panelCool.position.set(-3.2, 1.2, 1.5);
    panelCool.lookAt(0, 1.2, 0);
    envScene.add(panelCool);

    const panelWarm = new THREE.Mesh(
      new THREE.PlaneGeometry(4, 5),
      new THREE.MeshBasicMaterial({ color: 0xfde68a, side: THREE.DoubleSide }),
    );
    panelWarm.position.set(3.2, 1.5, 2.0);
    panelWarm.lookAt(0, 1.2, 0);
    envScene.add(panelWarm);

    const panelBack = new THREE.Mesh(
      new THREE.PlaneGeometry(5, 4),
      new THREE.MeshBasicMaterial({ color: 0x7c3aed, side: THREE.DoubleSide }),
    );
    panelBack.position.set(0, 2.0, -3.5);
    panelBack.lookAt(0, 1.3, 0);
    envScene.add(panelBack);

    const rt = pmrem.fromScene(envScene, 0.04);
    pmrem.dispose();
    return rt;
  } catch (_e) {
    return null;
  }
}

function initThree() {
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      premultipliedAlpha: true,
      antialias: true,
      powerPreference: 'high-performance',
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth || 200, window.innerHeight || 200, false);
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;

    scene = new THREE.Scene();
    scene.background = null;
    envRT = buildStudioEnvMap(renderer);
    if (envRT && envRT.texture) {
      scene.environment = envRT.texture;
    }

    camera = new THREE.PerspectiveCamera(
      24,
      Math.max(1, window.innerWidth) / Math.max(1, window.innerHeight),
      0.06,
      40,
    );
    camera.position.set(0.02, 1.29, 1.42);
    camera.lookAt(0, 1.25, 0);

    const hemi = new THREE.HemisphereLight(0xf5f7ff, 0x221d3a, 1.42);
    scene.add(hemi);

    keyLight = new THREE.DirectionalLight(0xfff8f0, 1.95);
    keyLight.position.set(1.25, 2.15, 2.35);
    scene.add(keyLight);

    fillLight = new THREE.DirectionalLight(0xa5d8ff, 0.92);
    fillLight.position.set(-1.7, 1.35, 1.45);
    scene.add(fillLight);

    rimLight = new THREE.PointLight(STATE_HEX.idle, 1.9, 5.5);
    rimLight.position.set(0.25, 1.56, -0.82);
    scene.add(rimLight);

    state.webgl = true;
    state.ready = true;
    return true;
  } catch (err) {
    state.webgl = false;
    state.ready = false;
    state.error = String(err || 'WebGL init failed');
    window.__NOAH_WEBGL_ERROR__ = state.error;
    return false;
  }
}

function makeSkinTextures(femalePreset) {
  const c = document.createElement('canvas');
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext('2d');
  const g = ctx.createLinearGradient(0, 0, 0, 256);
  if (femalePreset) {
    g.addColorStop(0.0, '#fdece5');
    g.addColorStop(0.55, '#f7ddd2');
    g.addColorStop(1.0, '#ecc7b9');
  } else {
    g.addColorStop(0.0, '#f5ede7');
    g.addColorStop(0.55, '#eedfd6');
    g.addColorStop(1.0, '#e0cbc0');
  }
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 256, 256);

  const cheek = ctx.createRadialGradient(128, 148, 8, 128, 148, 76);
  cheek.addColorStop(0.0, femalePreset ? 'rgba(244, 132, 144, 0.20)' : 'rgba(218, 148, 138, 0.10)');
  cheek.addColorStop(1.0, 'rgba(0,0,0,0)');
  ctx.fillStyle = cheek;
  ctx.fillRect(0, 0, 256, 256);

  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  proceduralTextures.push(map);
  return map;
}

function makeIrisTexture(hexColor) {
  const c = document.createElement('canvas');
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext('2d');
  const cx = 128;
  const cy = 128;

  // Чистая склера по периметру
  const sclera = ctx.createRadialGradient(cx, cy, 24, cx, cy, 128);
  sclera.addColorStop(0.0, '#ffffff');
  sclera.addColorStop(0.60, '#f8fafc');
  sclera.addColorStop(1.0, '#dbe4f0');
  ctx.fillStyle = sclera;
  ctx.fillRect(0, 0, 256, 256);

  const col = new THREE.Color(hexColor);
  const r = Math.round(col.r * 255);
  const g = Math.round(col.g * 255);
  const b = Math.round(col.b * 255);

  // Компенсация equirectangular проекции SphereGeometry (u = 2*v):
  // сжимаем по X в 2 раза на текстуре, чтобы на сфере радужка стала круглой!
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(0.5, 1.0);

  const irisR = 48;
  const grad = ctx.createRadialGradient(0, 0, 10, 0, 0, irisR);
  grad.addColorStop(0.0, `rgb(${Math.min(255, r + 80)},${Math.min(255, g + 80)},${Math.min(255, b + 80)})`);
  grad.addColorStop(0.56, `rgb(${r},${g},${b})`);
  grad.addColorStop(0.88, `rgb(${Math.max(0, r - 75)},${Math.max(0, g - 75)},${Math.max(0, b - 75)})`);
  grad.addColorStop(1.0, '#09101d');
  ctx.beginPath();
  ctx.arc(0, 0, irisR, 0, Math.PI * 2);
  ctx.fillStyle = grad;
  ctx.fill();

  ctx.strokeStyle = 'rgba(255,255,255,0.28)';
  ctx.lineWidth = 1.6;
  for (let i = 0; i < 32; i += 1) {
    const ang = (i / 32) * Math.PI * 2;
    ctx.beginPath();
    ctx.moveTo(Math.cos(ang) * 15, Math.sin(ang) * 15);
    ctx.lineTo(Math.cos(ang) * (irisR - 2), Math.sin(ang) * (irisR - 2));
    ctx.stroke();
  }

  ctx.beginPath();
  ctx.arc(0, 0, 18, 0, Math.PI * 2);
  ctx.fillStyle = '#060911';
  ctx.fill();

  ctx.beginPath();
  ctx.arc(-10, -11, 6.8, 0, Math.PI * 2);
  ctx.fillStyle = 'rgba(255,255,255,0.95)';
  ctx.fill();

  ctx.beginPath();
  ctx.arc(9, 10, 3.0, 0, Math.PI * 2);
  ctx.fillStyle = 'rgba(255,255,255,0.62)';
  ctx.fill();
  ctx.restore();

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  proceduralTextures.push(tex);
  return tex;
}

function makeFabricTexture(baseHex, accentHex) {
  const c = document.createElement('canvas');
  c.width = 128;
  c.height = 128;
  const ctx = c.getContext('2d');
  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, 128, 128);
  ctx.strokeStyle = accentHex;
  ctx.lineWidth = 1;
  for (let y = 0; y < 128; y += 6) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(128, y);
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(4, 4);
  tex.colorSpace = THREE.SRGBColorSpace;
  proceduralTextures.push(tex);
  return tex;
}

function smoothstep(edge0, edge1, x) {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

/**
 * Скульптурная голова: мягкие черты лица, вогнутые глазницы,
 * плавный нос без резких углов и гармоничный подбородок.
 */
function createSculptedHeadGeo(femalePreset) {
  const geo = new THREE.SphereGeometry(0.145, 60, 48);
  const pos = geo.attributes.position;

  for (let i = 0; i < pos.count; i += 1) {
    let x = pos.getX(i);
    let y = pos.getY(i);
    let z = pos.getZ(i);

    x *= femalePreset ? 0.83 : 0.87;
    y *= femalePreset ? 0.99 : 1.04;
    z *= 0.94;

    if (y < 0.015) {
      const k = smoothstep(0.015, -0.145, y);
      const narrow = 1.0 - k * (femalePreset ? 0.34 : 0.24);
      x *= narrow;
      if (z > 0.0) {
        const chinBell = Math.exp(-((x / 0.048) ** 2) - (((y + 0.112) / 0.042) ** 2));
        z += chinBell * (femalePreset ? 0.012 : 0.016);
      }
    }

    if (z > 0.03) {
      // Вогнутые глазницы
      for (const side of [-1, 1]) {
        const ox = (x - side * 0.041) / 0.025;
        const oy = (y - 0.012) / 0.018;
        const r2 = ox * ox + oy * oy;
        if (r2 < 3.2) {
          z -= 0.020 * Math.exp(-r2 * 1.45);
        }
      }

      // Надбровные дуги
      const browEnv = Math.exp(-((x / 0.075) ** 2) - (((y - 0.038) / 0.015) ** 2));
      z += browEnv * (femalePreset ? 0.003 : 0.007);

      // Скулы
      for (const side of [-1, 1]) {
        const cx = (x - side * 0.056) / 0.030;
        const cy = (y + 0.022) / 0.026;
        z += 0.008 * Math.exp(-(cx * cx + cy * cy));
      }

      // Плавный скульптурный нос (smoothstep сверху и снизу — без ступенек)
      const bridgeW = Math.exp(-((x / 0.014) ** 2));
      const bridgeEnv = smoothstep(-0.036, -0.016, y) * (1.0 - smoothstep(0.006, 0.032, y));
      z += bridgeW * bridgeEnv * (femalePreset ? 0.017 : 0.021);

      const tipBell = Math.exp(-((x / 0.015) ** 2) - (((y + 0.021) / 0.014) ** 2));
      z += tipBell * (femalePreset ? 0.012 : 0.015);

      for (const side of [-1, 1]) {
        const nx = (x - side * 0.013) / 0.010;
        const ny = (y + 0.024) / 0.010;
        z += 0.005 * Math.exp(-(nx * nx + ny * ny));
      }
    }

    pos.setXYZ(i, x, y, z);
  }
  geo.computeVertexNormals();
  return geo;
}

/**
 * Плавный скульптурный бюст/плечи с покатыми плечами (мужской атлетичный / женский изящный).
 */
function createSculptedTorsoGeo(femalePreset) {
  const geo = new THREE.SphereGeometry(1.0, 44, 32);
  const pos = geo.attributes.position;
  const rx = femalePreset ? 0.175 : 0.218;
  const ry = 0.205;
  const rz = femalePreset ? 0.106 : 0.114;

  for (let i = 0; i < pos.count; i += 1) {
    const ux = pos.getX(i);
    const uy = pos.getY(i);
    const uz = pos.getZ(i);

    let x = ux * rx;
    let y = uy * ry;
    let z = uz * rz;

    if (uy > 0) {
      const shoulderFlat = Math.pow(uy, 1.38);
      x *= 1.0 - shoulderFlat * (femalePreset ? 0.44 : 0.34);
      z *= 1.0 - shoulderFlat * 0.36;
      y -= Math.abs(ux) * (femalePreset ? 0.036 : 0.026) * smoothstep(0.18, 0.92, uy);
    } else {
      x *= 1.0 - (-uy) * (femalePreset ? 0.24 : 0.18);
      z *= 1.0 - (-uy) * (femalePreset ? 0.16 : 0.24);
      y = Math.max(-0.18, y);
    }
    if (!femalePreset && uz > 0) {
      z *= 0.80;
    }
    pos.setXYZ(i, x, y, z);
  }
  geo.computeVertexNormals();
  return geo;
}

function makeStrand(points, radius, mat, radialSegments = 10, taperTip = false) {
  const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(p[0], p[1], p[2])));
  const geo = new THREE.TubeGeometry(curve, 22, radius, radialSegments, false);
  if (taperTip) {
    const pos = geo.attributes.position;
    const rings = 23;
    const vertsPerRing = radialSegments + 1;
    for (let r = 0; r < rings; r += 1) {
      const t = r / (rings - 1);
      // Плавное сужение кончика пряди в последнюю треть длины
      const scale = t < 0.45 ? 1.0 : Math.max(0.18, 1.0 - Math.pow((t - 0.45) / 0.55, 1.4) * 0.82);
      const centerPt = curve.getPointAt(t);
      for (let v = 0; v < vertsPerRing; v += 1) {
        const idx = r * vertsPerRing + v;
        if (idx >= pos.count) continue;
        pos.setXYZ(
          idx,
          centerPt.x + (pos.getX(idx) - centerPt.x) * scale,
          centerPt.y + (pos.getY(idx) - centerPt.y) * scale,
          centerPt.z + (pos.getZ(idx) - centerPt.z) * scale,
        );
      }
    }
    geo.computeVertexNormals();
  }
  return new THREE.Mesh(geo, mat);
}

function disposeObject(obj) {
  if (!obj) return;
  const texKeys = [
    'map', 'normalMap', 'roughnessMap', 'metalnessMap',
    'emissiveMap', 'aoMap', 'alphaMap', 'lightMap',
    'bumpMap', 'displacementMap', 'specularMap',
  ];
  obj.traverse((child) => {
    if (child.geometry) {
      child.geometry.dispose();
    }
    if (child.material) {
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      for (const m of mats) {
        if (!m) continue;
        for (const tk of texKeys) {
          const tex = m[tk];
          if (tex && typeof tex.dispose === 'function') {
            tex.dispose();
          }
        }
        if (typeof m.dispose === 'function') m.dispose();
      }
    }
  });
}

function clearModel() {
  while (proceduralTextures.length > 0) {
    const t = proceduralTextures.pop();
    if (t && typeof t.dispose === 'function') t.dispose();
  }
  if (mixer) {
    mixer.stopAllAction();
    mixer = null;
  }
  if (currentVrm) {
    try {
      VRMUtils.deepDispose(currentVrm.scene);
    } catch (_e) {
      disposeObject(currentVrm.scene);
    }
    if (activeRoot) scene.remove(activeRoot);
    currentVrm = null;
    activeRoot = null;
  } else if (activeRoot) {
    scene.remove(activeRoot);
    disposeObject(activeRoot);
    activeRoot = null;
  }
  builtinRig = null;
  glbRig = null;
  vrmArmsRelaxed = false;
}

function buildBuiltinAndroid(femalePreset = false) {
  clearModel();
  const root = new THREE.Group();
  const bodyGroup = new THREE.Group();
  root.add(bodyGroup);

  const skinMap = makeSkinTextures(femalePreset);
  const jacketFabric = makeFabricTexture(
    femalePreset ? '#483a78' : '#e4eaf2',
    femalePreset ? 'rgba(196, 181, 253, 0.16)' : 'rgba(56, 189, 248, 0.12)',
  );

  // RK900 — светлый бело-платиновый кибер-пиджак с тёмным воротником; Ария — элегантный сиренево-фиолетовый жакет
  const jacketMat = new THREE.MeshPhysicalMaterial({
    map: jacketFabric,
    color: femalePreset ? 0x524285 : 0xf1f5f9,
    roughness: femalePreset ? 0.44 : 0.34,
    metalness: femalePreset ? 0.16 : 0.14,
    clearcoat: 0.24,
    clearcoatRoughness: 0.42,
  });
  const lapelMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x6f5ca8 : 0x1e293b,
    roughness: 0.34,
    metalness: 0.38,
  });
  const shirtMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x1e1633 : 0x0f172a,
    roughness: 0.52,
    metalness: 0.16,
  });
  const tieMat = new THREE.MeshPhysicalMaterial({
    color: femalePreset ? 0x7c3aed : 0x1d4ed8,
    roughness: 0.35,
    metalness: 0.22,
    clearcoat: 0.20,
  });
  const trimMetalMat = new THREE.MeshStandardMaterial({
    color: 0xcbd5e1,
    roughness: 0.25,
    metalness: 0.78,
  });
  const glowMat = new THREE.MeshStandardMaterial({
    color: STATE_HEX[state.aiState] || STATE_HEX.idle,
    emissive: STATE_HEX[state.aiState] || STATE_HEX.idle,
    emissiveIntensity: 1.45,
    roughness: 0.25,
    metalness: 0.1,
  });
  const skinMat = new THREE.MeshPhysicalMaterial({
    map: skinMap,
    roughness: femalePreset ? 0.45 : 0.43,
    metalness: 0.02,
    clearcoat: 0.08,
    clearcoatRoughness: 0.70,
  });

  // ── Торс / Плавный скульптурный бюст и костюм ───────────
  const chestGroup = new THREE.Group();
  bodyGroup.add(chestGroup);

  const torso = new THREE.Mesh(createSculptedTorsoGeo(femalePreset), jacketMat);
  torso.position.set(0, 0.99, 0);
  chestGroup.add(torso);

  // Ровный воротник-стойка (открыт спереди)
  const collar = new THREE.Mesh(
    new THREE.CylinderGeometry(0.066, 0.075, 0.056, 32, 1, true, 0.44, Math.PI * 2 - 0.88),
    lapelMat,
  );
  collar.position.set(0, 1.158, 0.001);
  collar.material.side = THREE.DoubleSide;
  chestGroup.add(collar);

  // Светящаяся тонкая окантовка CyberLife по краю воротника
  const collarGlow = new THREE.Mesh(
    new THREE.CylinderGeometry(0.067, 0.068, 0.004, 32, 1, true, 0.46, Math.PI * 2 - 0.92),
    glowMat,
  );
  collarGlow.position.set(0, 1.184, 0.001);
  collarGlow.material.side = THREE.DoubleSide;
  chestGroup.add(collarGlow);

  // Чёткий V-вырез, тёмная внутренняя манишка и центральный галстук (у RK900)
  const seamZ = femalePreset ? 0.098 : 0.094;
  const trimL = makeStrand([
    [-0.032, 1.142, seamZ - 0.034],
    [-0.022, 1.062, seamZ + 0.008],
    [-0.002, 0.960, seamZ + 0.006],
  ], 0.0055, lapelMat, 8);
  const trimR = makeStrand([
    [0.032, 1.142, seamZ - 0.034],
    [0.022, 1.062, seamZ + 0.008],
    [0.002, 0.960, seamZ + 0.006],
  ], 0.0055, lapelMat, 8);
  chestGroup.add(trimL, trimR);

  // Внутренняя тёмная манишка / топ в глубине V-выреза
  const vest = makeStrand([
    [0.0, 1.142, seamZ - 0.036],
    [0.0, 1.066, seamZ - 0.003],
    [0.0, 0.985, seamZ - 0.004],
  ], femalePreset ? 0.024 : 0.026, shirtMat, 10, true);
  vest.scale.set(1.0, 1.0, 0.35);
  chestGroup.add(vest);

  if (!femalePreset) {
    // Фирменный синий галстук RK900 + металлический зажим
    const tie = makeStrand([
      [0.0, 1.142, seamZ - 0.030],
      [0.0, 1.072, seamZ + 0.003],
      [0.0, 0.992, seamZ + 0.002],
    ], 0.0105, tieMat, 8, true);
    tie.scale.set(1.0, 1.0, 0.45);
    const tieClip = new THREE.Mesh(new THREE.BoxGeometry(0.018, 0.0032, 0.006), trimMetalMat);
    tieClip.position.set(0.001, 1.052, seamZ + 0.006);
    // Голубые кибер-линии на плечах куртки RK900
    const shoulderPipeL = makeStrand([
      [-0.072, 1.148, 0.015],
      [-0.132, 1.116, 0.008],
      [-0.168, 1.078, 0.002],
    ], 0.0024, glowMat, 6);
    const shoulderPipeR = makeStrand([
      [0.072, 1.148, 0.015],
      [0.132, 1.116, 0.008],
      [0.168, 1.078, 0.002],
    ], 0.0024, glowMat, 6);
    chestGroup.add(tie, tieClip, shoulderPipeL, shoulderPipeR);
  } else {
    // Изящный тонкий кибер-чокер Арии
    const choker = new THREE.Mesh(
      new THREE.TorusGeometry(0.047, 0.0032, 8, 28),
      lapelMat,
    );
    choker.position.set(0, 1.196, -0.002);
    choker.rotation.x = Math.PI / 2 + 0.06;
    const chokerGem = new THREE.Mesh(new THREE.OctahedronGeometry(0.0068, 0), glowMat);
    chokerGem.position.set(0, 1.193, 0.045);
    chestGroup.add(choker, chokerGem);
  }

  // Светящаяся нагрудная эмблема: равнобедренный треугольник CyberLife (у RK900) или кристалл-ромб (у Арии)
  const badge = new THREE.Mesh(
    femalePreset ? new THREE.RingGeometry(0.012, 0.019, 4) : new THREE.RingGeometry(0.013, 0.020, 3),
    glowMat,
  );
  if (!femalePreset) {
    badge.position.set(0.082, 1.060, 0.095);
    badge.rotation.z = -Math.PI / 2;
    badge.rotation.y = 0.30;
    badge.rotation.x = -0.22;
    // Микро-полоска индекса RK900 под треугольником на груди
    const rkStripe = new THREE.Mesh(new THREE.BoxGeometry(0.028, 0.0034, 0.003), glowMat);
    rkStripe.position.set(0.082, 1.036, 0.098);
    rkStripe.rotation.y = 0.30;
    rkStripe.rotation.x = -0.18;
    chestGroup.add(rkStripe);
  } else {
    badge.position.set(0, 1.055, 0.114);
    badge.rotation.z = Math.PI / 4;
    badge.rotation.x = -0.15;
  }
  chestGroup.add(badge);

  // Руки, утопленные в плечевой пояс пиджака без выпирающих шаров
  const armGeo = new THREE.CapsuleGeometry(femalePreset ? 0.038 : 0.046, 0.25, 8, 16);

  const armPivotL = new THREE.Group();
  armPivotL.position.set(femalePreset ? -0.126 : -0.156, 1.066, 0);
  const armL = new THREE.Mesh(armGeo, jacketMat);
  armL.position.set(-0.022, -0.138, 0.002);
  armL.rotation.z = -0.16;
  armL.scale.set(0.92, 1.0, 0.82);
  armPivotL.add(armL);

  const armPivotR = new THREE.Group();
  armPivotR.position.set(femalePreset ? 0.126 : 0.156, 1.066, 0);
  const armR = new THREE.Mesh(armGeo, jacketMat);
  armR.position.set(0.022, -0.138, 0.002);
  armR.rotation.z = 0.16;
  armR.scale.set(0.92, 1.0, 0.82);
  armPivotR.add(armR);
  chestGroup.add(armPivotL, armPivotR);

  // ── Шея ─────────────────────────────────────────────────
  const neck = new THREE.Mesh(
    new THREE.CylinderGeometry(femalePreset ? 0.042 : 0.050, femalePreset ? 0.050 : 0.058, 0.135, 28),
    skinMat,
  );
  neck.position.set(0, 1.202, -0.005);
  chestGroup.add(neck);

  // ── Скульптурная голова ──────────────────────────────────
  const head = new THREE.Group();
  head.position.set(0, 1.355, 0);
  bodyGroup.add(head);

  const craniumGeo = createSculptedHeadGeo(femalePreset);
  const cranium = new THREE.Mesh(craniumGeo, skinMat);
  head.add(cranium);

  // Уши
  const earGeo = new THREE.SphereGeometry(0.023, 14, 14);
  const earL = new THREE.Mesh(earGeo, skinMat);
  earL.scale.set(0.40, 1.14, 0.70);
  earL.position.set(femalePreset ? -0.118 : -0.124, -0.006, -0.012);
  const earR = new THREE.Mesh(earGeo, skinMat);
  earR.scale.set(0.40, 1.14, 0.70);
  earR.position.set(femalePreset ? 0.118 : 0.124, -0.006, -0.012);
  head.add(earL, earR);

  // ── Объёмная причёска с хорошим зазором над черепом ──────
  const hairMat = new THREE.MeshPhysicalMaterial({
    color: femalePreset ? 0x452d7c : 0x3b2a22,
    roughness: femalePreset ? 0.34 : 0.40,
    metalness: 0.08,
    clearcoat: 0.28,
    clearcoatRoughness: 0.44,
  });

  // Основа волос сидит НАД поверхностью черепа без Z-fighting
  const hairCap = new THREE.Mesh(
    new THREE.SphereGeometry(0.155, 36, 20, 0, Math.PI * 2, 0, Math.PI * 0.46),
    hairMat,
  );
  hairCap.scale.set(femalePreset ? 0.87 : 0.90, 1.04, 0.96);
  hairCap.position.set(0, 0.018, -0.018);
  hairCap.rotation.x = femalePreset ? -0.44 : -0.36;
  head.add(hairCap);

  const hairBack = new THREE.Mesh(new THREE.SphereGeometry(0.136, 24, 18), hairMat);
  hairBack.scale.set(femalePreset ? 0.86 : 0.84, femalePreset ? 1.24 : 0.92, 0.65);
  hairBack.position.set(0, femalePreset ? -0.025 : 0.006, -0.072);
  head.add(hairBack);

  let earDropL = null;
  let earDropR = null;
  if (femalePreset) {
    // Ария: шелковистая укладка с мягкой V-образной чёлкой и спадающими на плечи локонами
    const sweepL = makeStrand([
      [-0.01, 0.152, 0.056],
      [-0.076, 0.118, 0.098],
      [-0.120, 0.050, 0.078],
      [-0.126, -0.055, 0.042],
      [-0.106, -0.195, 0.018],
    ], 0.022, hairMat, 10, true);
    const sweepR = makeStrand([
      [0.01, 0.152, 0.056],
      [0.076, 0.118, 0.098],
      [0.120, 0.050, 0.078],
      [0.126, -0.055, 0.042],
      [0.106, -0.195, 0.018],
    ], 0.022, hairMat, 10, true);
    const frontLockL = makeStrand([
      [-0.088, 0.075, 0.078],
      [-0.104, -0.040, 0.068],
      [-0.092, -0.165, 0.048],
    ], 0.013, hairMat, 8, true);
    const frontLockR = makeStrand([
      [0.088, 0.075, 0.078],
      [0.104, -0.040, 0.068],
      [0.092, -0.165, 0.048],
    ], 0.013, hairMat, 8, true);
    const bangCenter = makeStrand([
      [-0.018, 0.146, 0.088],
      [0.022, 0.106, 0.122],
      [0.078, 0.068, 0.112],
    ], 0.018, hairMat, 10, true);
    const bangLeft = makeStrand([
      [-0.010, 0.146, 0.088],
      [-0.056, 0.104, 0.116],
      [-0.098, 0.062, 0.102],
    ], 0.016, hairMat, 10, true);
    const lockBackL = makeStrand([
      [-0.095, 0.085, -0.04],
      [-0.120, -0.05, -0.06],
      [-0.102, -0.215, -0.045],
    ], 0.028, hairMat, 10, true);
    const lockBackR = makeStrand([
      [0.095, 0.085, -0.04],
      [0.120, -0.05, -0.06],
      [0.102, -0.215, -0.045],
    ], 0.028, hairMat, 10, true);
    head.add(sweepL, sweepR, frontLockL, frontLockR, bangCenter, bangLeft, lockBackL, lockBackR);

    const headband = new THREE.Mesh(
      new THREE.TorusGeometry(0.142, 0.005, 10, 32, Math.PI * 1.02),
      lapelMat,
    );
    headband.position.set(0, 0.045, -0.004);
    head.add(headband);

    // Светящиеся кристаллы по краям кибер-ободка и изящные серьги-капли Арии
    for (const side of [-1, 1]) {
      const nodeGem = new THREE.Mesh(new THREE.OctahedronGeometry(0.0085, 0), glowMat);
      nodeGem.position.set(side * 0.132, 0.045, 0.036);
      head.add(nodeGem);
    }
    earDropL = new THREE.Mesh(new THREE.OctahedronGeometry(0.0068, 0), glowMat);
    earDropL.scale.set(0.75, 1.55, 0.75);
    earDropL.position.set(-0.120, -0.034, -0.006);
    earDropR = new THREE.Mesh(new THREE.OctahedronGeometry(0.0068, 0), glowMat);
    earDropR.scale.set(0.75, 1.55, 0.75);
    earDropR.position.set(0.120, -0.034, -0.006);
    head.add(earDropL, earDropR);
  } else {
    // Коннор RK900: каштановая укладка на боковой пробор + фирменная прядь на правый бок лба
    const crownCrest = new THREE.Mesh(new THREE.SphereGeometry(0.124, 28, 18), hairMat);
    crownCrest.scale.set(0.95, 0.56, 1.08);
    crownCrest.position.set(0.010, 0.116, 0.006);
    crownCrest.rotation.z = -0.10;
    crownCrest.rotation.x = 0.08;
    head.add(crownCrest);

    const sideWaveR = makeStrand([
      [-0.032, 0.148, 0.072],
      [0.032, 0.128, 0.104],
      [0.095, 0.092, 0.078],
    ], 0.022, hairMat, 10, true);
    sideWaveR.scale.set(1.0, 0.72, 1.0);
    const sideWaveL = makeStrand([
      [-0.038, 0.144, 0.074],
      [-0.082, 0.116, 0.090],
      [-0.116, 0.072, 0.060],
    ], 0.019, hairMat, 10, true);
    sideWaveL.scale.set(1.0, 0.72, 1.0);
    // Фирменная чуть спадающая прядь Коннора над правым глазом (налево для зрителя / направо на лице)
    const connorStrand = makeStrand([
      [0.014, 0.142, 0.086],
      [0.036, 0.098, 0.118],
      [0.056, 0.060, 0.122],
    ], 0.010, hairMat, 8, true);
    connorStrand.scale.set(1.0, 0.86, 0.78);
    head.add(sideWaveR, sideWaveL, connorStrand);

    const templeHairL = makeStrand([
      [-0.116, 0.082, 0.044],
      [-0.123, 0.038, 0.022],
      [-0.120, -0.002, 0.006],
    ], 0.011, hairMat, 8, true);
    const templeHairR = makeStrand([
      [0.116, 0.082, 0.044],
      [0.123, 0.038, 0.022],
      [0.120, -0.002, 0.006],
    ], 0.011, hairMat, 8, true);
    head.add(templeHairL, templeHairR);

    // Фирменное LED-кольцо CyberLife на правом виске
    const templeLed = new THREE.Mesh(new THREE.TorusGeometry(0.011, 0.0030, 10, 28), glowMat);
    templeLed.position.set(0.111, 0.034, 0.062);
    templeLed.rotation.y = Math.PI / 2 - 0.56;
    head.add(templeLed);
  }

  // ── Живые миндалевидные глаза в глазницах + Веки + Брови ───
  const irisHex = femalePreset ? 0x8b5cf6 : 0x38bdf8;
  const irisMap = makeIrisTexture(irisHex);
  const eyeMat = new THREE.MeshPhysicalMaterial({
    map: irisMap,
    roughness: 0.08,
    metalness: 0.02,
    clearcoat: 1.0,
    clearcoatRoughness: 0.05,
  });
  const lidMat = skinMat;
  const browMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x33225c : 0x261c17,
    roughness: 0.62,
  });
  const lashMat = new THREE.MeshStandardMaterial({
    color: 0x0d101b,
    roughness: 0.55,
  });

  const makeEye = (xOffset) => {
    const grp = new THREE.Group();
    grp.position.set(xOffset, 0.012, 0.112);
    grp.scale.set(1.12, 0.92, 0.88);
    const eyeball = new THREE.Mesh(new THREE.SphereGeometry(0.0172, 24, 24), eyeMat);
    eyeball.rotation.y = -Math.PI / 2;

    // Ясный, энергичный разрез век (золотая середина: не выпученные и не сонные)
    const topLid = new THREE.Mesh(
      new THREE.SphereGeometry(0.0188, 20, 14, 0, Math.PI * 2, 0, Math.PI * 0.52),
      lidMat,
    );
    topLid.rotation.x = -0.52;

    const botLid = new THREE.Mesh(
      new THREE.SphereGeometry(0.0185, 20, 12, 0, Math.PI * 2, Math.PI * 0.50, Math.PI * 0.48),
      lidMat,
    );
    botLid.rotation.x = 0.24;

    grp.add(eyeball, topLid, botLid);

    if (femalePreset) {
      const lash = makeStrand([
        [-0.015, 0.005, 0.012],
        [0.0, 0.010, 0.017],
        [0.015, 0.006, 0.011],
      ], 0.0020, lashMat, 6, true);
      grp.add(lash);
    }

    head.add(grp);

    const sign = Math.sign(xOffset) || 1;
    const brow = makeStrand([
      [xOffset - sign * 0.017, 0.036, 0.128],
      [xOffset, femalePreset ? 0.041 : 0.039, 0.134],
      [xOffset + sign * 0.019, 0.037, 0.125],
    ], femalePreset ? 0.0029 : 0.0040, browMat, 8, true);
    head.add(brow);
    return { grp, eyeball, topLid, brow };
  };

  const eyeL = makeEye(-0.041);
  const eyeR = makeEye(0.041);

  // ── Рот (внутренняя полость + мягкие губы НАД кожей) ─────
  const mouthCavity = new THREE.Mesh(
    new THREE.SphereGeometry(0.015, 16, 12),
    new THREE.MeshBasicMaterial({ color: 0x1a0c12 }),
  );
  mouthCavity.scale.set(1.15, 0.38, 0.35);
  mouthCavity.position.set(0, -0.064, 0.121);
  head.add(mouthCavity);

  const jawGroup = new THREE.Group();
  jawGroup.position.set(0, -0.046, 0.032);
  head.add(jawGroup);

  const lipMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0xc86b82 : 0xb88b86,
    roughness: 0.42,
    metalness: 0.02,
  });
  const lipTop = makeStrand([
    [-0.021, -0.059, 0.125],
    [-0.007, -0.059, 0.135],
    [0.0, -0.061, 0.136],
    [0.007, -0.059, 0.135],
    [0.021, -0.059, 0.125],
  ], femalePreset ? 0.0033 : 0.0030, lipMat, 8, true);
  head.add(lipTop);

  const lipBot = makeStrand([
    [-0.018, -0.019, 0.094],
    [0.0, -0.022, 0.104],
    [0.018, -0.019, 0.094],
  ], femalePreset ? 0.0037 : 0.0034, lipMat, 8, true);
  jawGroup.add(lipBot);

  // Парящие светящиеся орбитальные микро-индикаторы состояния
  const auraRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.28, 0.0022, 8, 56, Math.PI * 0.65),
    glowMat,
  );
  auraRing.position.set(0, 1.18, -0.05);
  auraRing.rotation.x = Math.PI * 0.42;
  bodyGroup.add(auraRing);

  const auraOrb = new THREE.Mesh(new THREE.SphereGeometry(0.009, 12, 12), glowMat);
  auraOrb.position.set(0.26, 1.24, -0.02);
  bodyGroup.add(auraOrb);

  activeRoot = root;
  scene.add(root);
  applyBuiltinCamera();

  state.mode = 'builtin';
  state.style = femalePreset ? 'aria-3d' : 'android';
  builtinRig = {
    bodyGroup,
    chestGroup,
    armPivotL,
    armPivotR,
    head,
    jawGroup,
    glowMat,
    auraRing,
    auraOrb,
    eyeL,
    eyeR,
    lipTop,
    lipBot,
    earDropL,
    earDropR,
    femalePreset,
  };
  updateTriangleCount();
}

function applyBuiltinCamera() {
  if (!camera) return;
  if (state.cameraMode === 'full') {
    camera.position.set(0.02, 1.12, 1.76);
    camera.lookAt(0, 1.10, 0);
  } else if (state.cameraMode === 'bust') {
    camera.position.set(0.02, 1.23, 1.54);
    camera.lookAt(0, 1.19, 0);
  } else {
    // portrait: целиком макушка с причёской с запасом воздуха + лицо + воротник и значок
    camera.position.set(0.02, 1.30, 1.48);
    camera.lookAt(0, 1.25, 0);
  }
}

function bindGlbSkeleton(root) {
  const bones = {};
  const morphTargets = [];

  const isLeft = (n) => /(^|[._:\-\s])(l|left)([._:\-\s]|$)/.test(n) || n.includes('left') || n.endsWith('_l') || n.endsWith('.l');
  const isRight = (n) => /(^|[._:\-\s])(r|right)([._:\-\s]|$)/.test(n) || n.includes('right') || n.endsWith('_r') || n.endsWith('.r');

  const matchBone = (name) => {
    const n = String(name || '').toLowerCase().replace(/^mixamorig[:_]?/, '').replace(/^bip01[\s_]?/, '');
    if (/^(head|headtop|head_joint)$/.test(n) || (n.includes('head') && !n.includes('end') && !n.includes('top'))) return 'head';
    if (n.includes('neck')) return 'neck';
    if (/^(spine2|upperchest|chest|torso|ribcage)/.test(n) || n.includes('upperchest') || n.includes('chest')) return 'chest';
    if (/^(spine1|spine01|spine)$/.test(n) || (n.includes('spine') && !n.includes('2'))) return 'spine';
    if (n.includes('jaw')) return 'jaw';
    if (isLeft(n) && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm'))) return 'foreL';
    if (isRight(n) && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm'))) return 'foreR';
    if (isLeft(n) && (n.includes('upperarm') || n.includes('upper_arm') || n === 'leftarm' || /(^|[._:\-\s])(arm_l|arm\.l|l_arm)$/.test(n))) return 'armL';
    if (isRight(n) && (n.includes('upperarm') || n.includes('upper_arm') || n === 'rightarm' || /(^|[._:\-\s])(arm_r|arm\.r|r_arm)$/.test(n))) return 'armR';
    return null;
  };

  root.traverse((obj) => {
    if (obj.isBone) {
      const role = matchBone(obj.name);
      if (role && !bones[role]) {
        bones[role] = {
          node: obj,
          baseRotX: obj.rotation.x,
          baseRotY: obj.rotation.y,
          baseRotZ: obj.rotation.z,
        };
      }
    }
    if (obj.isMesh && obj.morphTargetDictionary && obj.morphTargetInfluences) {
      const dict = obj.morphTargetDictionary;
      const entry = {
        influences: obj.morphTargetInfluences,
        mouthIdx: [],
        blinkIdx: [],
        smileIdx: [],
      };
      for (const [k, idx] of Object.entries(dict)) {
        const kl = k.toLowerCase();
        if (/(mouthopen|jawopen|viseme_aa|mth_a|^aa$)/.test(kl)) entry.mouthIdx.push(idx);
        if (/(eyeblink|blink)/.test(kl)) entry.blinkIdx.push(idx);
        if (/(smile|happy|mouthsmile|fcl_all_joy)/.test(kl)) entry.smileIdx.push(idx);
      }
      if (entry.mouthIdx.length || entry.blinkIdx.length || entry.smileIdx.length) {
        morphTargets.push(entry);
      }
    }
  });

  if (!mixer) {
    // Мягко опускаем руки из Т/А-позы вниз, проверяя реальное смещение дочерней кисти/предплечья по Y
    const relaxArm = (armBone, signFallback) => {
      if (!armBone || !armBone.node) return;
      const node = armBone.node;
      if (Math.abs(armBone.baseRotZ) >= 0.35) return;
      const child = node.children && node.children[0];
      if (child) {
        const curZ = node.rotation.z;
        const pPlus = new THREE.Vector3();
        const pMinus = new THREE.Vector3();
        node.rotation.z = curZ + 0.95;
        root.updateMatrixWorld(true);
        child.getWorldPosition(pPlus);
        node.rotation.z = curZ - 0.95;
        root.updateMatrixWorld(true);
        child.getWorldPosition(pMinus);
        armBone.baseRotZ = pPlus.y <= pMinus.y ? (curZ + 0.95) : (curZ - 0.95);
        node.rotation.z = armBone.baseRotZ;
      } else {
        armBone.baseRotZ += signFallback * 0.95;
        node.rotation.z = armBone.baseRotZ;
      }
    };
    relaxArm(bones.armL, 1);
    relaxArm(bones.armR, -1);
    if (bones.foreL) {
      bones.foreL.baseRotZ += 0.12;
      bones.foreL.node.rotation.z = bones.foreL.baseRotZ;
    }
    if (bones.foreR) {
      bones.foreR.baseRotZ -= 0.12;
      bones.foreR.node.rotation.z = bones.foreR.baseRotZ;
    }
  }

  return {
    bones,
    morphTargets,
    hasBones: Object.keys(bones).length > 0,
    baseX: root.position.x,
    baseY: root.position.y,
    baseZ: root.position.z,
    baseRotY: root.rotation.y,
  };
}

function normalizeExternalRoot(obj) {
  if (!obj) return;
  obj.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(obj);
  if (box.isEmpty()) return;
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  const rawH = Math.max(0.01, size.y);
  const targetH = 1.65;
  const scaleFactor = targetH / rawH;
  if (Math.abs(scaleFactor - 1.0) > 0.02) {
    obj.scale.multiplyScalar(scaleFactor);
  }
  obj.updateMatrixWorld(true);
  box.setFromObject(obj);
  box.getCenter(center);
  obj.position.x -= center.x;
  obj.position.z -= center.z;
  obj.position.y -= box.min.y;
  obj.updateMatrixWorld(true);
}

function updateTriangleCount() {
  let tris = 0;
  if (activeRoot) {
    activeRoot.traverse((obj) => {
      if (obj.isMesh && obj.geometry) {
        const g = obj.geometry;
        if (g.index) tris += Math.floor(g.index.count / 3);
        else if (g.attributes?.position) tris += Math.floor(g.attributes.position.count / 3);
      }
    });
  }
  state.triangles = tris;
}

function findExternalFocusPoint(obj) {
  let headPos = null;
  let chestPos = null;
  if (currentVrm && currentVrm.humanoid) {
    try {
      const hb = currentVrm.humanoid.getNormalizedBoneNode('head');
      if (hb) headPos = new THREE.Vector3().setFromMatrixPosition(hb.matrixWorld);
      const cb = currentVrm.humanoid.getNormalizedBoneNode('upperChest')
        || currentVrm.humanoid.getNormalizedBoneNode('chest')
        || currentVrm.humanoid.getNormalizedBoneNode('spine');
      if (cb) chestPos = new THREE.Vector3().setFromMatrixPosition(cb.matrixWorld);
    } catch (_e) {
      // fallback ниже
    }
  }
  if (!headPos && glbRig && glbRig.bones) {
    if (glbRig.bones.head?.node) {
      headPos = new THREE.Vector3().setFromMatrixPosition(glbRig.bones.head.node.matrixWorld);
    }
    if (glbRig.bones.chest?.node) {
      chestPos = new THREE.Vector3().setFromMatrixPosition(glbRig.bones.chest.node.matrixWorld);
    }
  }
  return { headPos, chestPos };
}

function fitCameraToObject(obj) {
  if (!obj || !camera) return;
  if (state.mode === 'builtin') {
    applyBuiltinCamera();
    return;
  }

  obj.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(obj);
  if (box.isEmpty()) return;
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  const height = Math.max(0.2, size.y);
  const { headPos, chestPos } = findExternalFocusPoint(obj);

  let targetX = center.x;
  let targetY = center.y;
  let radius = Math.max(size.x, size.y, size.z) * 0.56;

  if (state.cameraMode === 'full') {
    targetY = center.y;
    radius = Math.max(size.x * 0.65, height * 0.55);
  } else if (state.cameraMode === 'bust') {
    targetY = chestPos ? chestPos.y + height * 0.05 : (box.min.y + height * 0.68);
    radius = height * 0.29;
    if (headPos) targetX = headPos.x;
  } else {
    if (headPos) {
      targetX = headPos.x;
      targetY = headPos.y + height * 0.025;
      radius = Math.max(0.20, height * 0.165);
    } else {
      targetY = box.min.y + height * 0.84;
      radius = height * 0.175;
    }
  }

  const halfFov = THREE.MathUtils.degToRad(camera.fov * 0.5);
  const dist = Math.max(0.45, (radius / Math.tan(halfFov)) * 1.18);
  camera.position.set(targetX, targetY + height * 0.012, center.z + dist);
  camera.lookAt(targetX, targetY, center.z);
}

async function loadExternalModel(url, kindHint = 'auto') {
  if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
  const myNonce = ++loadNonce;
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  try {
    const gltf = await loader.loadAsync(url);
    if (myNonce !== loadNonce) {
      disposeObject(gltf.scene);
      return { ok: false, cancelled: true };
    }
    clearModel();
    const vrm = gltf.userData && gltf.userData.vrm ? gltf.userData.vrm : null;
    if (vrm) {
      try {
        VRMUtils.removeUnnecessaryVertices(gltf.scene);
        VRMUtils.removeUnnecessaryJoints(gltf.scene);
        VRMUtils.rotateVRM0(vrm);
      } catch (_e) {
        // не критично
      }
      currentVrm = vrm;
      activeRoot = vrm.scene;
      state.mode = 'vrm';
      normalizeExternalRoot(activeRoot);
    } else {
      activeRoot = gltf.scene;
      state.mode = 'glb';
      if (gltf.animations && gltf.animations.length > 0) {
        mixer = new THREE.AnimationMixer(activeRoot);
        const clip = gltf.animations[0];
        mixer.clipAction(clip).play();
      }
      glbRig = bindGlbSkeleton(activeRoot);
      normalizeExternalRoot(activeRoot);
      glbRig.baseX = activeRoot.position.x;
      glbRig.baseY = activeRoot.position.y;
      glbRig.baseZ = activeRoot.position.z;
      glbRig.baseRotY = activeRoot.rotation.y;
    }
    scene.add(activeRoot);
    fitCameraToObject(activeRoot);
    updateTriangleCount();
    return { ok: true, mode: state.mode, triangles: state.triangles };
  } catch (err) {
    state.error = String(err || 'Model load error');
    buildBuiltinAndroid(state.style === 'aria-3d');
    return { ok: false, error: state.error };
  }
}

function applyAccentColor() {
  const hex = STATE_HEX[state.aiState] || STATE_HEX.idle;
  if (rimLight) rimLight.color.setHex(hex);
  if (builtinRig) {
    builtinRig.glowMat.color.setHex(hex);
    if (builtinRig.glowMat.emissive) {
      builtinRig.glowMat.emissive.setHex(hex);
    }
  }
}

function stepLiveness(nowS, dt) {
  // Естественное двухфазное моргание (изредка — живое двойное моргание)
  if (nowS >= state.nextBlinkAt) {
    const ph = nowS - state.nextBlinkAt;
    if (ph < 0.13) {
      state.blink = Math.sin((ph / 0.13) * Math.PI);
    } else if (state.doubleBlinkPending && ph >= 0.22 && ph < 0.34) {
      state.blink = Math.sin(((ph - 0.22) / 0.12) * Math.PI);
    } else if (!state.doubleBlinkPending || ph >= 0.34) {
      state.blink = 0.0;
      const roll = Math.abs(Math.sin(nowS * 3.17));
      state.doubleBlinkPending = !state.doubleBlinkPending && roll > 0.72;
      state.nextBlinkAt = nowS + 2.4 + roll * 2.1;
    } else {
      state.blink = 0.0;
    }
  } else {
    state.blink = Math.max(0.0, state.blink - dt * 11);
  }

  // Микросаккады и плавное слежение за курсором
  const pointerActive = nowS < state.pointerUntil;
  if (!pointerActive && nowS >= state.nextSaccadeAt) {
    if (state.aiState === 'thinking') {
      state.lookX = 0.42 * (Math.sin(nowS * 0.91) >= 0 ? 1 : -1);
      state.lookY = 0.24 + Math.cos(nowS * 1.1) * 0.08;
    } else {
      state.lookX = Math.sin(nowS * 2.13) * 0.30 + Math.cos(nowS * 3.47) * 0.10;
      state.lookY = Math.cos(nowS * 1.71) * 0.14;
    }
    state.nextSaccadeAt = nowS + 0.95 + (Math.cos(nowS * 1.37) + 1.0) * 0.85;
  } else if (pointerActive) {
    state.lookX += (state.pointerX - state.lookX) * Math.min(1.0, dt * 8.5);
    state.lookY += (state.pointerY - state.lookY) * Math.min(1.0, dt * 8.5);
  }

  if (state.nodImpulse > 0.001) {
    state.nodImpulse = Math.max(0.0, state.nodImpulse - dt * 2.8);
  }
  const nodAngle = Math.sin(state.nodImpulse * Math.PI * 2.0) * state.nodImpulse * 0.15;

  // Многочастотный слоговый липсинк без монотонной синусоиды
  const syllableEnv = Math.max(
    0.08,
    0.58 + 0.26 * Math.sin(nowS * 14.5) + 0.18 * Math.sin(nowS * 23.1) + 0.12 * Math.cos(nowS * 8.9),
  );
  const targetMouth = state.speaking
    ? Math.max(0.10, Math.min(1.0, state.speakLevel * syllableEnv))
    : 0.0;
  state.mouth += (targetMouth - state.mouth) * Math.min(1.0, dt * 20.0);

  // Органическое многочастотное дыхание + мягкий перенос веса корпуса (без маятника)
  const breathCycle = Math.sin(nowS * 1.65) * 0.72 + Math.sin(nowS * 0.67) * 0.28;
  const breath = breathCycle * 0.0062;
  const weightShiftX = Math.sin(nowS * 0.41) * 0.0085 + Math.cos(nowS * 0.23) * 0.0045;
  const torsoTurnY = Math.sin(nowS * 0.47) * 0.026 + state.lookX * (pointerActive ? 0.045 : 0.015);
  const torsoTiltZ = Math.sin(nowS * 0.37) * 0.016;

  const speakNod = state.speaking
    ? (Math.sin(nowS * 5.2) * 0.022 + Math.cos(nowS * 2.9) * 0.014) * state.speakLevel
    : (state.aiState === 'listening' ? Math.sin(nowS * 2.4) * 0.007 : 0.0);
  const swayY = (Math.sin(nowS * 0.63) * 0.030 + Math.cos(nowS * 1.07) * 0.012)
    + state.lookX * (pointerActive ? 0.19 : 0.082);
  const swayX = (Math.sin(nowS * 1.03) * 0.013 + Math.cos(nowS * 0.49) * 0.006)
    + state.lookY * (pointerActive ? 0.13 : 0.048) + speakNod + nodAngle;

  if (builtinRig) {
    builtinRig.bodyGroup.position.y = breath;
    builtinRig.bodyGroup.position.x = weightShiftX;
    builtinRig.chestGroup.rotation.y = torsoTurnY;
    builtinRig.chestGroup.rotation.z = torsoTiltZ;
    builtinRig.chestGroup.scale.set(
      1.0 + breathCycle * 0.0085,
      1.0 + breathCycle * 0.004,
      1.0 + breathCycle * 0.014,
    );

    // Мягкая живая асимметричная реакция плеч при дыхании и речи
    const gestureL = state.speaking ? Math.sin(nowS * 2.6) * 0.028 * state.speakLevel : 0.0;
    const gestureR = state.speaking ? Math.cos(nowS * 2.1) * 0.024 * state.speakLevel : 0.0;
    builtinRig.armPivotL.rotation.z = breathCycle * 0.018 + gestureL;
    builtinRig.armPivotR.rotation.z = -breathCycle * 0.018 - gestureR;
    builtinRig.armPivotL.rotation.x = state.speaking ? -Math.abs(Math.sin(nowS * 1.8)) * 0.032 : 0.0;
    builtinRig.armPivotR.rotation.x = state.speaking ? -Math.abs(Math.cos(nowS * 1.6)) * 0.028 : 0.0;

    builtinRig.head.position.x = weightShiftX * 0.4;
    builtinRig.head.rotation.y = swayY;
    builtinRig.head.rotation.x = swayX + (state.aiState === 'thinking' ? -0.052 : (state.emotion === 'focused' ? 0.032 : (state.aiState === 'listening' ? 0.024 : 0.0)));
    builtinRig.head.rotation.z = state.emotion === 'curious'
      ? 0.088 + Math.sin(nowS * 0.8) * 0.015
      : (state.aiState === 'thinking'
        ? -0.048 + Math.sin(nowS * 0.77) * 0.024
        : (state.aiState === 'listening' ? 0.028 + Math.sin(nowS * 0.61) * 0.014 : Math.sin(nowS * 0.59) * 0.022));

    if (builtinRig.earDropL && builtinRig.earDropR) {
      builtinRig.earDropL.rotation.z = -builtinRig.head.rotation.z * 0.55;
      builtinRig.earDropR.rotation.z = -builtinRig.head.rotation.z * 0.55;
    }

    if (builtinRig.glowMat && typeof builtinRig.glowMat.emissiveIntensity === 'number') {
      const glowFreq = state.aiState === 'thinking' ? 5.2 : (state.speaking ? 8.2 : 2.1);
      builtinRig.glowMat.emissiveIntensity = 1.2 + 0.58 * (0.5 + 0.5 * Math.sin(nowS * glowFreq)) + state.mouth * 0.95;
    }
    if (builtinRig.auraRing) {
      const orbitSpeed = state.aiState === 'thinking' ? 1.45 : (state.aiState === 'acting' ? 2.1 : 0.48);
      builtinRig.auraRing.rotation.z = nowS * orbitSpeed;
      builtinRig.auraRing.rotation.y = Math.sin(nowS * 0.7) * 0.25;
    }
    if (builtinRig.auraOrb) {
      const orbSpd = state.aiState === 'thinking' ? 1.85 : 0.68;
      builtinRig.auraOrb.position.x = Math.cos(nowS * orbSpd) * 0.25;
      builtinRig.auraOrb.position.z = Math.sin(nowS * orbSpd) * 0.14 - 0.03;
      builtinRig.auraOrb.position.y = 1.24 + Math.sin(nowS * 1.9) * 0.035;
    }

    // Прищур при улыбке / раздумьях + живой взгляд
    const squint = state.emotion === 'happy' ? 0.10 : (state.aiState === 'thinking' ? 0.09 : 0.0);
    const lidRot = -0.52 + squint + state.blink * (0.90 - squint);
    builtinRig.eyeL.topLid.rotation.x = lidRot;
    builtinRig.eyeR.topLid.rotation.x = lidRot;
    builtinRig.eyeL.eyeball.rotation.y = -Math.PI / 2 - state.lookX * 0.19;
    builtinRig.eyeR.eyeball.rotation.y = -Math.PI / 2 - state.lookX * 0.19;
    builtinRig.eyeL.eyeball.rotation.x = state.lookY * 0.13;
    builtinRig.eyeR.eyeball.rotation.x = state.lookY * 0.13;

    const speakBrow = state.speaking ? Math.sin(nowS * 4.4) * 0.0022 * state.speakLevel : Math.sin(nowS * 0.9) * 0.0008;
    const bL = (state.emotion === 'curious' ? 0.003 : (state.emotion === 'happy' ? 0.005 : (state.emotion === 'alert' ? 0.0075 : (state.aiState === 'thinking' ? -0.0025 : 0.0)))) + speakBrow;
    const bR = (state.emotion === 'curious' ? 0.0095 : (state.aiState === 'thinking' ? 0.003 : bL)) + speakBrow * 0.8;
    builtinRig.eyeL.brow.position.y = bL;
    builtinRig.eyeR.brow.position.y = bR;

    builtinRig.jawGroup.rotation.x = state.mouth * 0.26;
    builtinRig.jawGroup.position.y = -0.046 - state.mouth * 0.0075;
    const smileY = state.emotion === 'happy' ? 0.0042 : (state.speaking ? 0.0012 : 0.0006);
    builtinRig.lipTop.position.y = smileY;
  } else if (currentVrm) {
    const em = currentVrm.expressionManager;
    if (em) {
      em.setValue('blink', state.blink);
      em.setValue('aa', state.mouth);
      em.setValue('ou', state.mouth * 0.34);
      em.setValue('ih', state.speaking ? state.mouth * 0.22 : 0.0);
      const preset = EMOTION_MAP[state.emotion] || {};
      for (const k of ['happy', 'surprised', 'relaxed', 'angry', 'sad']) {
        em.setValue(k, preset[k] || 0.0);
      }
    }
    const hum = currentVrm.humanoid;
    if (hum) {
      if (!vrmArmsRelaxed) {
        const lArm = hum.getNormalizedBoneNode('leftUpperArm');
        const rArm = hum.getNormalizedBoneNode('rightUpperArm');
        if (lArm && Math.abs(lArm.rotation.z) < 0.15) lArm.rotation.z = 1.08;
        if (rArm && Math.abs(rArm.rotation.z) < 0.15) rArm.rotation.z = -1.08;
        vrmArmsRelaxed = true;
      }
      const headBone = hum.getNormalizedBoneNode('head');
      if (headBone) {
        headBone.rotation.y = swayY;
        headBone.rotation.x = swayX;
        headBone.rotation.z = state.emotion === 'curious' ? 0.08 : torsoTiltZ;
      }
      const spineBone = hum.getNormalizedBoneNode('spine');
      if (spineBone) {
        spineBone.rotation.x = breathCycle * 0.015;
        spineBone.rotation.y = torsoTurnY * 0.6;
      }
    }
    currentVrm.update(dt);
  } else if (activeRoot) {
    if (mixer) mixer.update(dt);
    if (glbRig && glbRig.hasBones && !mixer) {
      const b = glbRig.bones;
      if (b.head) {
        b.head.node.rotation.y = b.head.baseRotY + swayY;
        b.head.node.rotation.x = b.head.baseRotX + swayX + (state.aiState === 'thinking' ? -0.05 : 0.0);
        b.head.node.rotation.z = b.head.baseRotZ + (state.emotion === 'curious' ? 0.08 : Math.sin(nowS * 0.59) * 0.022);
      }
      if (b.neck) {
        b.neck.node.rotation.y = b.neck.baseRotY + swayY * 0.35;
      }
      if (b.spine) {
        b.spine.node.rotation.x = b.spine.baseRotX + breathCycle * 0.015;
        b.spine.node.rotation.y = b.spine.baseRotY + torsoTurnY * 0.5;
      }
      if (b.chest) {
        b.chest.node.rotation.x = b.chest.baseRotX + breathCycle * 0.012;
      }
      if (b.armL) {
        b.armL.node.rotation.z = b.armL.baseRotZ + breathCycle * 0.018;
      }
      if (b.armR) {
        b.armR.node.rotation.z = b.armR.baseRotZ - breathCycle * 0.018;
      }
      if (b.jaw) {
        b.jaw.node.rotation.x = b.jaw.baseRotX + state.mouth * 0.22;
      }
    } else if (!mixer) {
      const bx = glbRig ? (glbRig.baseX || 0) : 0;
      const by = glbRig ? (glbRig.baseY || 0) : 0;
      const brotY = glbRig ? (glbRig.baseRotY || 0) : 0;
      activeRoot.position.x = bx + weightShiftX * 0.8;
      activeRoot.position.y = by + breath * 1.1 + (state.speaking ? Math.abs(Math.sin(nowS * 6.0)) * 0.008 * state.speakLevel : 0);
      activeRoot.rotation.y = brotY + swayY * 0.72 + torsoTurnY * 0.65;
      activeRoot.rotation.x = swayX * 0.42 + (state.aiState === 'thinking' ? -0.04 : 0);
      activeRoot.rotation.z = torsoTiltZ * 0.85;
    }
    if (glbRig && glbRig.morphTargets.length) {
      const smileVal = state.emotion === 'happy' ? 0.78 : 0.0;
      for (const mt of glbRig.morphTargets) {
        for (const i of mt.mouthIdx) mt.influences[i] = state.mouth;
        for (const i of mt.blinkIdx) mt.influences[i] = state.blink;
        for (const i of mt.smileIdx) mt.influences[i] = smileVal;
      }
    }
  }
}

let prevTime = performance.now();
function animate(nowMs) {
  if (state.paused) return;
  requestAnimationFrame(animate);
  if (!state.webgl || !renderer) return;
  const dt = Math.min(0.08, Math.max(0.001, (nowMs - prevTime) / 1000));
  prevTime = nowMs;

  stepLiveness(nowMs / 1000, dt);
  renderer.render(scene, camera);

  state.frameCount += 1;
  if (nowMs - state.lastFpsTs >= 1000) {
    state.fps = Math.round((state.frameCount * 1000) / (nowMs - state.lastFpsTs));
    state.frameCount = 0;
    state.lastFpsTs = nowMs;
  }
}

window.addEventListener('resize', () => {
  if (!renderer || !camera) return;
  const w = Math.max(1, window.innerWidth);
  const h = Math.max(1, window.innerHeight);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h, false);
});

window.NoahAvatarAPI = {
  hasWebGL() {
    return Boolean(state.webgl);
  },
  setPaused(paused) {
    const next = Boolean(paused);
    if (state.paused === next) return;
    state.paused = next;
    if (!next) {
      prevTime = performance.now();
      requestAnimationFrame(animate);
    }
  },
  setState(nextState) {
    if (nextState && STATE_HEX[nextState]) {
      state.aiState = nextState;
      applyAccentColor();
    }
  },
  setEmotion(emotion) {
    if (emotion && Object.prototype.hasOwnProperty.call(EMOTION_MAP, emotion)) {
      state.emotion = emotion;
    } else {
      state.emotion = 'neutral';
    }
  },
  setSpeaking(speaking, level = 0.65) {
    state.speaking = Boolean(speaking);
    state.speakLevel = state.speaking ? Math.max(0.15, Math.min(1.0, Number(level) || 0.65)) : 0.0;
  },
  setPointer(nx, ny) {
    state.pointerX = Math.max(-1.0, Math.min(1.0, Number(nx) || 0.0));
    state.pointerY = Math.max(-1.0, Math.min(1.0, Number(ny) || 0.0));
    state.pointerUntil = performance.now() / 1000 + 2.0;
  },
  triggerNod() {
    state.nodImpulse = 1.0;
  },
  setCameraMode(mode) {
    const m = String(mode || 'portrait').toLowerCase();
    state.cameraMode = (m === 'full' || m === 'bust' || m === 'portrait') ? m : 'portrait';
    if (state.mode === 'builtin') {
      applyBuiltinCamera();
    } else if (activeRoot) {
      fitCameraToObject(activeRoot);
    }
  },
  async setStyle(style, modelUrl = '') {
    state.style = String(style || 'android');
    if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
    if (modelUrl) {
      return await loadExternalModel(modelUrl, style.endsWith('.vrm') || modelUrl.endsWith('.vrm') ? 'vrm' : 'glb');
    }
    loadNonce += 1;
    buildBuiltinAndroid(state.style === 'aria-3d');
    applyAccentColor();
    return { ok: true, mode: 'builtin', style: state.style };
  },
  getStats() {
    return {
      ready: state.ready,
      webgl: state.webgl,
      error: state.error,
      mode: state.mode,
      style: state.style,
      cameraMode: state.cameraMode,
      aiState: state.aiState,
      emotion: state.emotion,
      speaking: state.speaking,
      mouth: Number(state.mouth.toFixed(3)),
      fps: state.fps,
      triangles: state.triangles,
    };
  },
};

if (initThree()) {
  const params = new URLSearchParams(window.location.search);
  const initStyle = params.get('style') || 'android';
  const initModel = params.get('model') || '';
  const initCam = params.get('cam') || 'portrait';
  const initBg = params.get('bg') || '';
  if (initBg === 'stage' && document.body) {
    document.body.classList.add('stage-bg');
  }
  if (initCam === 'full' || initCam === 'bust' || initCam === 'portrait') {
    state.cameraMode = initCam;
  }
  if (initModel) {
    loadExternalModel(initModel).then(() => applyAccentColor());
  } else {
    buildBuiltinAndroid(initStyle === 'aria-3d');
    applyAccentColor();
  }
  requestAnimationFrame(animate);
}
