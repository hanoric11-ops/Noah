import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

// ═══════════════════════════════════════════════════════════════════════════
// NOAH Web3D Avatar Engine (v2.0 — 100% Open-Source VRM / GLB Runtime)
// Поддерживает:
//   • VRM 0.x / VRM 1.0 (Pixiv, VirtualCast Seed-san, VRoid Samples)
//   • Skinned GLB с библиотекой скелетных клипов (RobotExpressive, Quaternius)
//   • Статические humanoid GLB (авто-риггинг 22 костей)
//   • Offscreen frame capture (captureFrame) для Windows DWM/ANGLE fallback
// ═══════════════════════════════════════════════════════════════════════════

const BUILTIN_MODEL_URLS = {
  android: '/builtin-models/aurora-companion.glb',
  'aria-3d': '/builtin-models/aria-vrm1.vrm',
  'seed-san': '/builtin-models/seed-san.vrm',
  'cat-cc0': '/builtin-models/avatar-cat.glb',
  'dragon-cc0': '/builtin-models/avatar-dragon.glb',
};

const STATE_HEX = {
  idle: 0x38bdf8,
  listening: 0x06b6d4,
  thinking: 0x818cf8,
  acting: 0xf59e0b,
  waiting_confirm: 0xf472b6,
  error: 0xef4444,
};

const EMOTION_MAP = {
  neutral: {},
  happy: { happy: 0.88 },
  curious: { surprised: 0.44 },
  focused: { relaxed: 0.42 },
  alert: { surprised: 0.72 },
};

const canvas = document.getElementById('stage');
const state = {
  ready: false,
  webgl: false,
  error: '',
  paused: false,
  blitMode: false,
  vrmHeadY: 1.44,
  mode: 'vrm',            // vrm | glb | fallback
  style: 'android',
  cameraMode: 'portrait', // portrait | bust | full
  bgMode: 'transparent',  // transparent | stage
  aiState: 'idle',
  emotion: 'neutral',
  emoWeights: { neutral: 1.0, happy: 0.0, curious: 0.0, focused: 0.0, alert: 0.0 },
  speaking: false,
  speakLevel: 0.0,
  mouth: 0.0,
  mouthWidth: 0.5,
  blink: 0.0,
  nextBlinkAt: 2.2,
  blinkDurationOverride: 0,
  doubleBlinkPending: false,
  lookX: 0.0,
  lookY: 0.0,
  pointerX: 0.0,
  pointerY: 0.0,
  pointerUntil: 0.0,
  orbitYaw: 0.0,
  orbitPitch: 0.0,
  orbitTargetYaw: 0.0,
  orbitTargetPitch: 0.0,
  orbitHoldUntil: 0.0,
  baseRootRotY: 0.0,
  nodImpulse: 0.0,
  shakeImpulse: 0.0,
  beatTarget: 0.0,
  beatLevel: 0.0,
  petImpulse: 0.0,
  tapImpulse: 0.0,
  proactivePulse: 0.0,
  hasProactiveHint: false,
  mood: 'calm',
  hovered: false,
  sleeping: false,
  sleepMotionUntil: 0,
  sitting: false,
  perched: false,
  sitTransitionAt: -1.0,
  sitTransitionTarget: false,
  actionName: '',
  actionUntil: 0.0,
  actionDuration: 1.8,
  nextAutoActionAt: 14.0,
  idlePoseVariant: 0,
  nextIdleVariantAt: 9.0,
  saccadeX: 0.0,
  saccadeY: 0.0,
  auraCenterY: 1.25,
  auraRadius: 0.58,
  moveVx: 0.0,
  moveVy: 0.0,
  moveSpeed: 0.0,
  movePxPerSec: 0.0,
  walkCycle: 0.0,
  nextSaccadeAt: 1.4,
  frameCount: 0,
  fps: 0,
  lastFpsTs: performance.now(),
  triangles: 0,
  archetype: 'humanoid',
  subtype: 'human_vrm',
  archetypeLabelRu: 'Гуманоид',
  archetypeConfidence: 0.9,
  mouthSource: 'none',
  faceCapabilities: {},
};

let renderer = null;
let scene = null;
let camera = null;
let envRT = null;
let activeRoot = null;
let currentVrm = null;
let mixer = null;
let clipCtrl = null;
let glbRig = null;
let vrmRig = null;
let creatureRig = null;
let faceRig = null;
let auroraRig = null;
let secondarySprings = [];
let roboArmRig = null;
let modelArchetype = null;
let fallbackRig = null;
let vrmLookTarget = null;
let groundShadow = null;
let ambientAura = null;
let hemiLight = null;
let rimLight = null;
let keyLight = null;
let fillLight = null;
let auraFrameCounter = 0;
let loadNonce = 0;
let loadedModelUrl = '';
let pendingModelUrl = '';
let pendingLoadPromise = null;
let lastRenderStepMs = performance.now();
let frameDirty = true;
let encodedFrame = '';
let lastActivityMs = performance.now();
let lastPoseNowS = -1.0;
const poseCur = {};
const proceduralTextures = [];

const _tmpQ1 = new THREE.Quaternion();
const _targetRimColor = new THREE.Color(STATE_HEX.idle);
const _warmPetColor = new THREE.Color(0xfbbf24);
const _proactiveHintColor = new THREE.Color(0x38bdf8);

function buildStudioEnvMap(glRenderer) {
  try {
    const pmrem = new THREE.PMREMGenerator(glRenderer);
    pmrem.compileEquirectangularShader();
    const envScene = new THREE.Scene();
    envScene.background = new THREE.Color(0x161f33);

    const panelTop = new THREE.Mesh(
      new THREE.PlaneGeometry(6, 6),
      new THREE.MeshBasicMaterial({ color: 0xfff8f0, side: THREE.DoubleSide }),
    );
    panelTop.position.set(0, 3.2, 1.0);
    panelTop.rotation.x = Math.PI / 2;
    envScene.add(panelTop);

    const panelCool = new THREE.Mesh(
      new THREE.PlaneGeometry(4, 5),
      new THREE.MeshBasicMaterial({ color: 0x7dd3fc, side: THREE.DoubleSide }),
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
      new THREE.MeshBasicMaterial({ color: 0x6366f1, side: THREE.DoubleSide }),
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

function resizeDrawingBuffer(width, height) {
  // Bound fragment work on large/high-DPI previews. CSS dimensions and the
  // camera aspect stay unchanged, and the buffer is only resized on demand.
  const deviceDpr = window.devicePixelRatio || 1;
  const maxDpr = width <= 280 ? 1.25 : 1.5;
  const budgetDpr = Math.sqrt(1_500_000 / (width * height));
  renderer.setDrawingBufferSize(width, height, Math.min(deviceDpr, maxDpr, budgetDpr));
  frameDirty = true;
}

function initThree() {
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      premultipliedAlpha: true,
      preserveDrawingBuffer: true,
      antialias: true,
      powerPreference: 'high-performance',
    });
    resizeDrawingBuffer(window.innerWidth || 200, window.innerHeight || 200);
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 0.94;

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
    camera.position.set(0, 1.44, 2.25);
    camera.lookAt(0, 1.44, 0);

    hemiLight = new THREE.HemisphereLight(0xf1f5f9, 0x334155, 0.88);
    scene.add(hemiLight);

    keyLight = new THREE.DirectionalLight(0xfff7ed, 1.38);
    keyLight.position.set(1.25, 2.15, 2.35);
    scene.add(keyLight);

    fillLight = new THREE.DirectionalLight(0xbae6fd, 0.56);
    fillLight.position.set(-1.7, 1.35, 1.45);
    scene.add(fillLight);

    rimLight = new THREE.PointLight(STATE_HEX.idle, 1.25, 5.5);
    rimLight.position.set(0.25, 1.56, -0.82);
    scene.add(rimLight);

    ambientAura = createAmbientAura();
    if (ambientAura) {
      hemiLight.add(ambientAura);
    }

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

function smoothstep(edge0, edge1, x) {
  if (edge1 === edge0) return x >= edge1 ? 1.0 : 0.0;
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

function makeContactShadowTexture() {
  const c = document.createElement('canvas');
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(128, 128, 8, 128, 128, 124);
  g.addColorStop(0.0, 'rgba(6, 10, 22, 0.52)');
  g.addColorStop(0.45, 'rgba(10, 14, 30, 0.26)');
  g.addColorStop(0.80, 'rgba(14, 20, 42, 0.08)');
  g.addColorStop(1.0, 'rgba(0, 0, 0, 0.0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 256, 256);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  proceduralTextures.push(tex);
  return tex;
}

function createGroundShadow() {
  const tex = makeContactShadowTexture();
  const mat = new THREE.MeshBasicMaterial({
    map: tex,
    transparent: true,
    depthWrite: false,
    opacity: state.bgMode === 'stage' ? 0.85 : 0.0,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(0.92, 0.92), mat);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.set(0, 0.002, 0);
  mesh.visible = state.bgMode === 'stage';
  return mesh;
}

function makeAuraParticleTexture() {
  try {
    const c = document.createElement('canvas');
    if (!c || typeof c.getContext !== 'function') return null;
    c.width = 64;
    c.height = 64;
    const ctx = c.getContext('2d');
    if (!ctx || typeof ctx.createRadialGradient !== 'function') return null;
    const g = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
    g.addColorStop(0.0, 'rgba(255, 255, 255, 0.95)');
    g.addColorStop(0.32, 'rgba(255, 255, 255, 0.45)');
    g.addColorStop(0.75, 'rgba(255, 255, 255, 0.10)');
    g.addColorStop(1.0, 'rgba(255, 255, 255, 0.0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 64, 64);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    return tex;
  } catch (_e) {
    return null;
  }
}

function createAmbientAura() {
  try {
    if (typeof THREE.Points !== 'function' || typeof THREE.PointsMaterial !== 'function') return null;
    const count = 20;
    const positions = new Float32Array(count * 3);
    const seeds = [];
    for (let i = 0; i < count; i += 1) {
      const ang = (i / count) * Math.PI * 2;
      const rad = 0.42 + (i % 5) * 0.08;
      const yOff = ((i % 7) - 3) * 0.14;
      positions[i * 3] = Math.cos(ang) * rad;
      positions[i * 3 + 1] = 1.25 + yOff;
      positions[i * 3 + 2] = Math.sin(ang) * rad - 0.12;
      seeds.push({
        ang,
        rad,
        yOff,
        speed: 0.35 + (i % 4) * 0.14,
        bobFreq: 0.8 + (i % 6) * 0.23,
        phase: i * 1.17,
      });
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const tex = makeAuraParticleTexture();
    const mat = new THREE.PointsMaterial({
      color: STATE_HEX.idle,
      size: 0.068,
      map: tex || null,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
      sizeAttenuation: true,
      blending: THREE.AdditiveBlending,
    });
    const pts = new THREE.Points(geom, mat);
    pts.userData.seeds = seeds;
    pts.frustumCulled = false;
    return pts;
  } catch (_e) {
    return null;
  }
}

function stepAmbientAura(dt, nowS) {
  if (!ambientAura || !ambientAura.geometry || !ambientAura.material) return;
  const posAttr = ambientAura.geometry.getAttribute('position');
  const seeds = ambientAura.userData && ambientAura.userData.seeds;
  if (!posAttr || !seeds) return;

  const isThink = state.aiState === 'thinking';
  const isAct = state.aiState === 'acting';
  const isListen = state.aiState === 'listening';
  const sp = state.speaking ? Math.max(0.18, state.speakLevel) : 0.0;
  const excitement = Math.min(1.5, (state.petImpulse || 0) * 1.2 + (state.tapImpulse || 0) * 0.9 + (state.emoWeights.happy || 0) * 0.5 + (state.beatLevel || 0) * 0.8);
  const speedMul = state.sleeping ? 0.25 : (isThink ? 1.85 : (isAct ? 2.1 : (1.0 + sp * 0.9 + excitement * 0.7)));

  const baseCY = Number(state.auraCenterY) || 1.25;
  const baseR = Number(state.auraRadius) || 0.55;
  const arr = posAttr.array;

  auraFrameCounter = (auraFrameCounter + 1) & 1;
  const highActivity = state.speaking || state.hovered || state.beatLevel > 0.02 || isAct || isThink;
  if (highActivity || auraFrameCounter === 0) {
    for (let i = 0; i < seeds.length; i += 1) {
      const s = seeds[i];
      const t = nowS * s.speed * speedMul + s.phase;
      const radPulse = 1.0 + Math.sin(nowS * 2.1 + s.phase) * 0.10 + sp * 0.14 + (state.beatLevel || 0) * 0.18 - (state.hovered ? 0.12 : 0.0);
      const orbitR = baseR * (0.78 + (s.rad - 0.42) * 1.35) * radPulse;
      const rise = ((state.petImpulse || 0) + (state.tapImpulse || 0)) * 0.14 * ((i % 3) * 0.4 + 0.5);
      const yLift = isThink ? 0.24 : (state.sleeping ? -0.18 : 0.0);
      arr[i * 3] = Math.cos(t) * orbitR;
      arr[i * 3 + 1] = baseCY + s.yOff * (baseR * 1.45) + yLift + Math.sin(nowS * s.bobFreq + s.phase) * 0.075 + rise;
      arr[i * 3 + 2] = Math.sin(t) * orbitR - 0.08;
    }
    posAttr.needsUpdate = true;
  }

  const hex = state.sleeping ? 0x6366f1 : (STATE_HEX[state.aiState] || STATE_HEX.idle);
  _targetRimColor.setHex(auroraRig && state.aiState === 'idle' ? 0xc095ff : hex);
  const warmMix = Math.min(0.82, (state.petImpulse || 0) * 0.75 + (state.tapImpulse || 0) * 0.65);
  if (warmMix > 0.02) {
    _targetRimColor.lerp(_warmPetColor, warmMix);
  }
  const proBeacon = state.hasProactiveHint
    ? (0.48 + 0.32 * (0.5 + 0.5 * Math.sin(nowS * 3.2)))
    : Math.min(0.85, state.proactivePulse || 0);
  if (proBeacon > 0.04) {
    _targetRimColor.lerp(_proactiveHintColor, Math.min(0.70, proBeacon));
  }
  const k = Math.min(1.0, Math.max(0.05, (dt || 0.016) * 5.0));
  if (ambientAura.material.color && typeof ambientAura.material.color.lerp === 'function') {
    ambientAura.material.color.lerp(_targetRimColor, k);
  }
  const targetOp = state.sleeping
    ? 0.14
    : Math.min(0.90, (isListen || isThink || isAct ? 0.56 : 0.34) + sp * 0.24 + excitement * 0.28 + (state.hovered ? 0.16 : 0.0) + proBeacon * 0.25);
  ambientAura.material.opacity += (targetOp - ambientAura.material.opacity) * k;
  const targetSize = (0.055 + sp * 0.026 + excitement * 0.032 + (state.hovered ? 0.014 : 0.0) + proBeacon * 0.020) * Math.max(0.65, Math.min(1.35, baseR / 0.55));
  ambientAura.material.size += (targetSize - ambientAura.material.size) * k;
}

function disposeObject(obj) {
  if (!obj) return;
  const texKeys = [
    'map', 'normalMap', 'roughnessMap', 'metalnessMap',
    'emissiveMap', 'aoMap', 'alphaMap', 'lightMap',
    'bumpMap', 'displacementMap', 'specularMap',
  ];
  obj.traverse((child) => {
    if (child.geometry) child.geometry.dispose();
    if (child.material) {
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      for (const m of mats) {
        if (!m) continue;
        for (const tk of texKeys) {
          const tex = m[tk];
          if (tex && typeof tex.dispose === 'function') tex.dispose();
        }
        if (typeof m.dispose === 'function') m.dispose();
      }
    }
  });
}

// Generate the same ellipse segments once, instead of evaluating sine and
// cosine inside every visor fragment. Keep squared distances through the glow.
const auroraEyeSegments = Array.from({ length: 24 }, (_, i) => {
  const angle = 1.5707963 + (0.14 - 1.5707963) * (i + 1) / 24;
  return `{
    vec2 next = vec2(${(0.091 * Math.cos(angle)).toFixed(10)}, rise * ${Math.sin(angle).toFixed(10)});
    vec2 segment = next - previous;
    vec2 delta = p - previous;
    float closest = clamp(dot(delta, segment) / dot(segment, segment), 0.0, 1.0);
    vec2 residual = delta - closest * segment;
    distanceSq = min(distanceSq, dot(residual, residual));
    previous = next;
  }`;
}).join('\n');

function attachAuroraBlink(material) {
  const closure = { value: 0 };
  if (material.emissiveMap) {
    const screen = material.emissiveMap;
    screen.wrapS = screen.wrapT = THREE.ClampToEdgeWrapping;
    screen.repeat.set(1, 1);
    screen.offset.set(0, 0);
    screen.needsUpdate = true;
  }
  if (material.userData.eyeDisplay !== 'aurora-single-curve-v1' || !material.emissiveMap) return closure;
  material.onBeforeCompile = shader => {
    const display = `
      uniform float auroraBlink;
      float auroraEyeDistanceSq(vec2 p, float rise) {
        // No visible glow beyond this distance from the ellipse bounds.
        vec2 gap = max(max(vec2(0.0, -p.y), p - vec2(0.091, rise)), vec2(0.0));
        if (dot(gap, gap) > 0.0625) return 0.0625;
        float distanceSq = 1.0;
        vec2 previous = vec2(0.0, rise);
        ${auroraEyeSegments}
        return distanceSq;
      }
    `;
    shader.uniforms.auroraBlink = closure;
    shader.fragmentShader = display + shader.fragmentShader.replace(
      '#include <emissivemap_fragment>',
      `#ifdef USE_EMISSIVEMAP
        vec2 glass = vec2((vEmissiveMapUv.x - 0.5) * 1.10, (0.5 - vEmissiveMapUv.y) * 0.76);
        vec2 p = vec2(abs(abs(glass.x) - 0.202), glass.y + 0.092);
        float blink = smoothstep(0.0, 1.0, auroraBlink);
        float aa = clamp(max(fwidth(glass.x), fwidth(glass.y)) * 0.44, 0.001, 0.009);
        float dSq = auroraEyeDistanceSq(p, mix(0.074, 0.003, blink));
        float width = 0.0065 + aa;
        float core = exp(-0.5 * dSq / (width * width));
        float glow = exp(-0.5 * dSq / (0.021 * 0.021));
        float haze = exp(-0.5 * dSq / (0.041 * 0.041));
        vec3 phosphor = vec3(0.62, 0.37, 0.95) * core
                     + vec3(0.081, 0.033, 0.175) * glow
                     + vec3(0.015, 0.006, 0.036) * haze;
        totalEmissiveRadiance *= phosphor * mix(1.0, 0.61, blink);
      #endif`
    );
  };
  material.customProgramCacheKey = () => 'aurora-one-arc-v2';
  material.needsUpdate = true;
  return closure;
}

function bindAuroraCompanion(root) {
  const hover = root.getObjectByName('AuroraHover');
  const gaze = root.getObjectByName('AuroraGaze');
  const eyes = ['AuroraEyeLeft', 'AuroraEyeRight'].map(name => root.getObjectByName(name));
  const visor = root.getObjectByName('AuroraVisor');
  const core = root.getObjectByName('AuroraCoreLight');
  if (!gaze || eyes.some(eye => !eye) || !core?.material || !visor?.material) return null;

  const lighting = new THREE.Group();
  lighting.name = 'Aurora studio: violet key and peach rim';
  const lavender = new THREE.DirectionalLight(0xc0a8ff, 2.3);
  lavender.position.set(-2.0, 2.9, -0.85);
  const sunset = new THREE.DirectionalLight(0xff9a74, 3.45);
  sunset.position.set(2.35, 0.38, -0.38);
  const overhead = new THREE.DirectionalLight(0xe0caff, 0.85);
  overhead.position.set(-0.55, 3.15, 2.1);
  overhead.target.position.y = 0.81;
  if (renderer?.shadowMap) {
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    overhead.castShadow = true;
    const shadowSize = window.innerWidth <= 480 ? 512 : 1024;
    overhead.shadow.mapSize.set(shadowSize, shadowSize);
    Object.assign(overhead.shadow.camera, { left: -1.2, right: 1.2, top: 1.3, bottom: -1.25, near: 0.45, far: 6.4 });
    overhead.shadow.camera.updateProjectionMatrix();
    overhead.shadow.normalBias = 0.008;
    overhead.shadow.bias = -0.00025;
    overhead.shadow.intensity = 0.70;
    root.traverse(obj => {
      if (!obj.isMesh || obj.material?.transparent) return;
      // Tiny trim, pins and emissive facets do not contribute a useful
      // silhouette to a 512px map. Keep them in the main color pass.
      obj.castShadow = /ceramic.helmet|floating.capsule|tapered.fin|ceramic.audio.cover|neck.spindle|shoulder.socket/i.test(obj.name);
      obj.receiveShadow = obj !== visor;
    });
  }
  const chestLight = new THREE.PointLight(0xffad78, 0.20, 0.60, 2);
  const lowerRim = new THREE.PointLight(0xffaa80, 0.69, 2.15, 2);
  lowerRim.position.set(.86, .18, -.13);
  const violetRim = new THREE.PointLight(0xa781ff, .43, 2.2, 2);
  violetRim.position.set(-.86, .71, -.28);
  lighting.add(lavender, sunset, overhead, overhead.target, chestLight, lowerRim, violetRim);
  visor.material.envMapIntensity = 0.45;
  const blink = attachAuroraBlink(visor.material);

  const glowTexture = makeAuraParticleTexture();
  if (glowTexture) proceduralTextures.push(glowTexture);
  const glows = [];
  if (glowTexture) {
    for (const [tint, opacity, x, y, w, h] of [
      [0x9e62ff, 0.48, -0.12, 1.18, 1.85, 2.08],
      [0xff8051, 0.32, 0.29, 0.86, 1.27, 1.77],
    ]) {
      const glow = new THREE.Sprite(new THREE.SpriteMaterial({
        map: glowTexture, color: tint, opacity, transparent: true, depthWrite: false, toneMapped: false,
      }));
      glow.position.set(x, y, -0.64);
      glow.scale.set(w, h, 1);
      lighting.add(glow);
      glows.push(glow);
    }
  }
  scene.add(lighting);
  return { hover, gaze, eyes, core, visor, blink, lighting, overhead, chestLight, glows,
           coreWorld: new THREE.Vector3(), corePulse: 0, baseGlow: core.material.emissiveIntensity };
}

function stepAuroraCompanion(nowS, dt) {
  if (!auroraRig) return;
  const { gaze, eyes, core, visor, blink, chestLight, coreWorld, baseGlow, glows } = auroraRig;
  blink.value = THREE.MathUtils.clamp(state.sleeping ? 1 : state.blink, 0, 1);
  for (const eye of eyes) eye.scale.y = 1 - 0.92 * blink.value;
  visor.material.emissiveIntensity = (state.sleeping ? 1.42 : 2.25) * (1 + 0.20 * state.proactivePulse);
  const ease = 1 - Math.exp(-10 * dt);
  const speech = state.speaking ? Math.sin(nowS * 8) * state.speakLevel * 0.065 : 0;
  gaze.rotation.x += (speech - state.lookY * 0.14 - gaze.rotation.x) * ease;
  gaze.rotation.y += (state.lookX * 0.20 - gaze.rotation.y) * ease;
  // Filter syllable-sized peaks and carry the light with the chassis, even
  // when a gesture pitches or rolls the chest away from the viewer.
  const mouth = THREE.MathUtils.clamp(state.mouth, 0, 1);
  auroraRig.corePulse += (mouth - auroraRig.corePulse) * (1 - Math.exp(-(mouth > auroraRig.corePulse ? 18 : 10) * dt));
  const pulse = auroraRig.corePulse;
  const resting = state.sleeping ? .56 : state.sitting ? .84 : 1;
  core.material.emissiveIntensity = baseGlow * (resting + pulse * 1.55 + state.proactivePulse * .55
                                                + Math.sin(nowS * (state.sleeping ? 1.6 : 2.5)) * .09);
  coreWorld.set(0, 0, .17);
  chestLight.position.copy(core.localToWorld(coreWorld));
  chestLight.intensity = .17 * resting + pulse * .18;
  if (groundShadow && auroraRig.hover) {
    // The wider, fainter footprint is a cue that the chassis is higher.
    // Keep it on the floor and use the authored hover height, not camera tilt.
    const height = THREE.MathUtils.clamp(auroraRig.hover.position.y, -.11, .07);
    const spread = 1 + height * 2.2;
    const blend = 1 - Math.exp(-12 * dt);
    groundShadow.scale.x += (1.25 * spread - groundShadow.scale.x) * blend;
    groundShadow.scale.y += (1.02 * spread - groundShadow.scale.y) * blend;
    groundShadow.material.opacity += (.62 - 2.1 * height - groundShadow.material.opacity) * blend;
    groundShadow.position.x = activeRoot.position.x - .055 - height * .35;
    groundShadow.position.z = activeRoot.position.z - .035;
  }
  if (glows.length) {
    glows[0].material.opacity = .48 + .04 * Math.sin(nowS * 1.25);
    glows[1].material.opacity = .32 + .06 * state.mouth;
  }
}

function clearModel() {
  frameDirty = true;
  loadedModelUrl = '';
  lastPoseNowS = -1.0;
  for (const k of Object.keys(poseCur)) delete poseCur[k];
  while (proceduralTextures.length > 0) {
    const t = proceduralTextures.pop();
    if (t && typeof t.dispose === 'function') t.dispose();
  }
  if (mixer) {
    mixer.stopAllAction();
    mixer = null;
  }
  clipCtrl = null;
  if (groundShadow) {
    if (scene) scene.remove(groundShadow);
    disposeObject(groundShadow);
    groundShadow = null;
  }
  if (currentVrm) {
    try {
      VRMUtils.deepDispose(currentVrm.scene);
    } catch (_e) {
      disposeObject(currentVrm.scene);
    }
    if (activeRoot && scene) scene.remove(activeRoot);
    currentVrm = null;
    activeRoot = null;
  } else if (activeRoot) {
    if (scene) scene.remove(activeRoot);
    disposeObject(activeRoot);
    activeRoot = null;
  }
  glbRig = null;
  vrmRig = null;
  creatureRig = null;
  faceRig = null;
  if (auroraRig) {
    if (scene) scene.remove(auroraRig.lighting);
    for (const glow of auroraRig.glows) glow.material.dispose();
    auroraRig.overhead.shadow.dispose();
    if (renderer?.shadowMap) renderer.shadowMap.enabled = false;
  }
  auroraRig = null;
  secondarySprings = [];
  roboArmRig = null;
  modelArchetype = null;
  fallbackRig = null;
  state.sitting = false;
  state.perched = false;
  state.sitTransitionAt = -1.0;
  state.sitTransitionTarget = false;
  state.shakeImpulse = 0.0;
  state.hovered = false;
  state.mouthSource = 'none';
  state.faceCapabilities = {};
  if (vrmLookTarget && scene) {
    try { scene.remove(vrmLookTarget); } catch (_e) {}
  }
  vrmLookTarget = null;
  if (scene && Array.isArray(scene.children)) {
    for (let i = scene.children.length - 1; i >= 0; i -= 1) {
      const ch = scene.children[i];
      if (!ch || ch.isLight || ch.isCamera || ch === ambientAura) continue;
      scene.remove(ch);
      disposeObject(ch);
    }
  }
}

function parseObjToSceneGroup(objText) {
  const group = new THREE.Group();
  const vs = [];
  const vts = [];
  const vns = [];
  let curName = 'ObjMesh';
  let posOut = [];
  let uvOut = [];
  let normOut = [];
  let hasNorm = false;

  const flushMesh = () => {
    if (!posOut.length) return;
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.Float32BufferAttribute(posOut, 3));
    if (uvOut.length === (posOut.length / 3) * 2) {
      geom.setAttribute('uv', new THREE.Float32BufferAttribute(uvOut, 2));
    }
    if (hasNorm && normOut.length === posOut.length) {
      geom.setAttribute('normal', new THREE.Float32BufferAttribute(normOut, 3));
    } else {
      geom.computeVertexNormals();
    }
    const mat = new THREE.MeshStandardMaterial({
      color: 0xdbeafe,
      roughness: 0.45,
      metalness: 0.12,
    });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.name = curName;
    group.add(mesh);
    posOut = [];
    uvOut = [];
    normOut = [];
    hasNorm = false;
  };

  const resolveIdx = (raw, len) => {
    const idx = parseInt(raw, 10);
    if (Number.isNaN(idx) || idx === 0) return -1;
    return idx > 0 ? idx - 1 : len + idx;
  };

  const lines = String(objText || '').split(/\r?\n/);
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const parts = line.split(/\s+/);
    const cmd = parts[0];
    if (cmd === 'v' && parts.length >= 4) {
      vs.push([parseFloat(parts[1]) || 0, parseFloat(parts[2]) || 0, parseFloat(parts[3]) || 0]);
    } else if (cmd === 'vt' && parts.length >= 3) {
      vts.push([parseFloat(parts[1]) || 0, parseFloat(parts[2]) || 0]);
    } else if (cmd === 'vn' && parts.length >= 4) {
      vns.push([parseFloat(parts[1]) || 0, parseFloat(parts[2]) || 0, parseFloat(parts[3]) || 0]);
    } else if ((cmd === 'o' || cmd === 'g') && parts.length >= 2) {
      flushMesh();
      curName = parts.slice(1).join('_') || 'ObjMesh';
    } else if (cmd === 'f' && parts.length >= 4) {
      const poly = parts.slice(1).map((tok) => {
        const seg = tok.split('/');
        return {
          vi: resolveIdx(seg[0], vs.length),
          ti: seg.length > 1 && seg[1] !== '' ? resolveIdx(seg[1], vts.length) : -1,
          ni: seg.length > 2 && seg[2] !== '' ? resolveIdx(seg[2], vns.length) : -1,
        };
      });
      for (let i = 1; i + 1 < poly.length; i += 1) {
        const tri = [poly[0], poly[i], poly[i + 1]];
        for (const vert of tri) {
          const p = vs[vert.vi] || [0, 0, 0];
          posOut.push(p[0], p[1], p[2]);
          if (vert.ti >= 0 && vts[vert.ti]) {
            uvOut.push(vts[vert.ti][0], vts[vert.ti][1]);
          } else {
            uvOut.push(0, 0);
          }
          if (vert.ni >= 0 && vns[vert.ni]) {
            normOut.push(vns[vert.ni][0], vns[vert.ni][1], vns[vert.ni][2]);
            hasNorm = true;
          } else {
            normOut.push(0, 1, 0);
          }
        }
      }
    }
  }
  flushMesh();
  return group;
}

function tokenizeModelNames(strs) {
  const tokens = new Set();
  for (const raw of strs || []) {
    const s = String(raw || '')
      .replace(/([a-z])([A-Z])/g, '$1 $2')
      .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
      .toLowerCase();
    for (const part of s.split(/[^a-z0-9а-яё]+/i)) {
      if (part && part.length >= 2) tokens.add(part);
    }
  }
  return tokens;
}

function classifyLoadedModel(root, ctx = {}) {
  const vrm = ctx.vrm || null;
  const animations = ctx.animations || [];
  const urlHint = String(ctx.url || '').split('?')[0].split('/').pop() || '';
  const nameStrings = [urlHint, ctx.styleHint || ''];
  const boneNames = [];
  const clipNames = animations.map((a) => String(a && a.name ? a.name : ''));
  nameStrings.push(...clipNames);

  const humanoidRoles = new Set();
  let bonesTotal = 0;
  let wingBoneCount = 0;
  let tailBoneCount = 0;
  let earBoneCount = 0;
  let quadLegHints = 0;
  let jawBoneFound = false;

  const meshes = [];
  let totalVerts = 0;
  if (root) {
    root.updateMatrixWorld(true);
    root.traverse((obj) => {
      if (obj.name) nameStrings.push(obj.name);
      if (obj.isBone) {
        bonesTotal += 1;
        boneNames.push(obj.name);
        const role = matchBoneRole(obj.name);
        if (role) humanoidRoles.add(role);
        const bn = String(obj.name || '').toLowerCase();
        if (/(wing|feather|pinion)/.test(bn)) wingBoneCount += 1;
        if (/(tail|хвост)/.test(bn) && !/(hair|pony|pig|twin|coat|ribbon|dress|skirt)/.test(bn)) tailBoneCount += 1;
        if (/(^|[._\-\s])ear([._\-\s0-9lr]|$)|ear_[lr]|ear[lr]/.test(bn)) earBoneCount += 1;
        if (/(jaw|mandible|beak|snout)/.test(bn)) jawBoneFound = true;
        if (/(paw|hoof|hind|frontleg|backleg|foreleg|leg_fl|leg_fr|leg_bl|leg_br)/.test(bn)) quadLegHints += 1;
      }
      if (obj.isMesh) {
        if (obj.material) {
          const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const m of mats) {
            if (m && m.name) nameStrings.push(m.name);
          }
        }
        if (obj.geometry?.attributes?.position) {
          meshes.push(obj);
          totalVerts += obj.geometry.attributes.position.count;
        }
      }
    });
  }

  const tokens = tokenizeModelNames(nameStrings);
  const hasAny = (list) => list.some((k) => tokens.has(k));
  const hasSub = (re) => nameStrings.some((s) => re.test(String(s || '').toLowerCase()));

  // Геометрический анализ формы
  const box = root ? new THREE.Box3().setFromObject(root) : new THREE.Box3();
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  if (!box.isEmpty()) {
    box.getSize(size);
    box.getCenter(center);
  }
  const sx = Math.max(1e-4, size.x), sy = Math.max(1e-4, size.y), sz = Math.max(1e-4, size.z);
  const minAxis = Math.min(sx, sy, sz);
  const maxAxis = Math.max(sx, sy, sz);
  const cubicRatio = maxAxis / Math.max(1e-4, minAxis);
  const aspectYX = sy / Math.max(1e-4, Math.max(sx, sz));
  const aspectXZ = Math.max(sx, sz) / sy;

  let cv = 1.0;
  let shellRatio = 0.0;
  let humanoidSilhouetteScore = 0.0;
  let quadFootClusters = 0;

  if (meshes.length && totalVerts >= 24) {
    const pts = [];
    const stride = Math.max(1, Math.floor(totalVerts / 8000));
    const vW = new THREE.Vector3();
    for (const m of meshes) {
      const pos = m.geometry.attributes.position;
      const matW = m.matrixWorld;
      for (let i = 0; i < pos.count; i += stride) {
        vW.set(pos.getX(i), pos.getY(i), pos.getZ(i)).applyMatrix4(matW);
        pts.push([vW.x, vW.y, vW.z]);
      }
    }
    const nPts = pts.length;
    if (nPts >= 16) {
      const radii = new Float64Array(nPts);
      let sumR = 0;
      for (let i = 0; i < nPts; i += 1) {
        const dx = pts[i][0] - center.x;
        const dy = pts[i][1] - center.y;
        const dz = pts[i][2] - center.z;
        const r = Math.sqrt(dx * dx + dy * dy + dz * dz);
        radii[i] = r;
        sumR += r;
      }
      const meanR = sumR / nPts;
      let varR = 0;
      let inShell = 0;
      for (let i = 0; i < nPts; i += 1) {
        const d = radii[i] - meanR;
        varR += d * d;
        if (meanR > 1e-4 && Math.abs(d) <= meanR * 0.16) inShell += 1;
      }
      const stdR = Math.sqrt(varR / nPts);
      cv = meanR > 1e-4 ? stdR / meanR : 1.0;
      shellRatio = inShell / nPts;

      // Силуэтный профиль по Y
      const minY = box.min.y;
      const headXs = [], shXs = [], waistXs = [], legL = [], legR = [];
      let qPP = 0, qPN = 0, qNP = 0, qNN = 0;
      for (let i = 0; i < nPts; i += 1) {
        const x = pts[i][0] - center.x;
        const y = pts[i][1];
        const z = pts[i][2] - center.z;
        const yn = (y - minY) / sy;
        if (yn >= 0.85) headXs.push(Math.abs(x));
        else if (yn >= 0.66 && yn <= 0.82) shXs.push(Math.abs(x));
        else if (yn >= 0.44 && yn <= 0.58) waistXs.push(Math.abs(x));
        else if (yn <= 0.42) {
          if (x < -0.02 * sx) legL.push(x);
          else if (x > 0.02 * sx) legR.push(x);
        }
        if (yn <= 0.22) {
          if (x > 0.04 * sx && z > 0.04 * sz) qPP += 1;
          else if (x > 0.04 * sx && z < -0.04 * sz) qPN += 1;
          else if (x < -0.04 * sx && z > 0.04 * sz) qNP += 1;
          else if (x < -0.04 * sx && z < -0.04 * sz) qNN += 1;
        }
      }
      const minQ = Math.max(2, nPts * 0.008);
      quadFootClusters = (qPP >= minQ ? 1 : 0) + (qPN >= minQ ? 1 : 0) + (qNP >= minQ ? 1 : 0) + (qNN >= minQ ? 1 : 0);
      const maxArr = (arr) => arr.length ? arr.reduce((a, b) => (b > a ? b : a), 0) : 0;
      const wHead = maxArr(headXs);
      const wSh = maxArr(shXs);
      const wWaist = maxArr(waistXs);
      if (sy >= 0.35 && aspectYX >= 1.05 && legL.length >= 4 && legR.length >= 4 && wSh > 1e-4) {
        if (wHead > 0 && wHead <= wSh * 0.90) humanoidSilhouetteScore += 0.45;
        if (wWaist > 0 && wWaist <= wSh * 0.92) humanoidSilhouetteScore += 0.25;
        humanoidSilhouetteScore += 0.30;
      }
    }
  }

  const isSpherical = Boolean(bonesTotal <= 2 && cubicRatio <= 1.28 && cv <= 0.145 && shellRatio >= 0.78);

  const felineTok = hasAny(['cat', 'kitten', 'kitty', 'neko', 'feline', 'tiger', 'lion', 'leopard', 'lynx', 'panther', 'puma', 'кот', 'кошка']);
  const canineTok = hasAny(['dog', 'puppy', 'shiba', 'corgi', 'wolf', 'fox', 'hound', 'husky', 'canine', 'собака', 'волк', 'лиса']);
  const birdTok = hasAny(['bird', 'owl', 'eagle', 'crow', 'raven', 'parrot', 'duck', 'penguin', 'hawk', 'seagull', 'dove', 'птица', 'сова', 'ворон']);
  const aquaTok = hasAny(['fish', 'shark', 'whale', 'dolphin', 'octopus', 'squid', 'turtle', 'jellyfish', 'рыба', 'акула', 'кит']);
  const otherAnimalTok = hasAny(['horse', 'deer', 'bear', 'rabbit', 'bunny', 'panda', 'fox', 'frog', 'monkey', 'pet', 'animal', 'quadruped', 'животное', 'питомец']);
  const dragonTok = hasAny(['dragon', 'wyvern', 'drake', 'дракон']);
  const fantasyTok = dragonTok || hasAny(['griffin', 'gryphon', 'phoenix', 'pegasus', 'unicorn', 'demon', 'angel', 'fairy', 'pixie', 'monster', 'creature', 'golem', 'slime', 'ghost', 'spirit', 'goblin', 'orc', 'imp', 'tentacle', 'фэнтези', 'монстр', 'дух', 'слайм']);
  const sphereTok = hasAny(['sphere', 'orb', 'ball', 'globe', 'planet', 'eyeball', 'marble', 'шар', 'сфера']);
  const robotTok = hasAny(['robot', 'android', 'cyborg', 'mech', 'mecha', 'bot', 'робот', 'андроид', 'киборг']);
  const vehicleTok = hasAny(['car', 'truck', 'ship', 'spaceship', 'plane', 'drone', 'tank', 'bike', 'boat', 'машина', 'дрон', 'корабль']);
  const propTok = hasAny(['chair', 'table', 'cup', 'mug', 'sword', 'weapon', 'gun', 'book', 'crystal', 'gem', 'box', 'cube', 'monitor', 'laptop', 'lamp', 'tree', 'flower', 'rock', 'totem', 'prop', 'furniture', 'bottle', 'vase', 'телефон', 'кристалл', 'меч', 'предмет', 'кружка', 'лампа']);
  const humanTok = hasAny(['human', 'humanoid', 'biped', 'man', 'woman', 'girl', 'boy', 'person', 'character', 'samurai', 'knight', 'ninja', 'pirate', 'soldier', 'hero', 'astronaut', 'avatar', 'anime', 'vroid', 'человек', 'гуманоид', 'девушка', 'парень']);

  const isHumanoidRig = Boolean(vrm || humanoidRoles.size >= 5);
  const hasWings = wingBoneCount >= 2 || hasSub(/wing|крыл/);
  const hasTail = tailBoneCount >= 1 || hasAny(['tail', 'хвост']);
  const hasEars = earBoneCount >= 2;
  const hasFourLegs = quadLegHints >= 2 || (!isSpherical && cv > 0.19 && quadFootClusters === 4 && !isHumanoidRig && aspectXZ >= 0.85 && sy < 1.25 && humanoidSilhouetteScore < 0.35);

  let archetype = 'object';
  let subtype = 'object_static';
  let labelRu = 'Предмет / Объект';
  let confidence = 0.72;
  let shouldAutoRigHumanoid = false;
  let cameraProfile = 'centered';

  if (vrm) {
    archetype = 'humanoid';
    subtype = 'human_vrm';
    labelRu = hasWings ? 'Гуманоид (VRM с крыльями)' : 'Гуманоид (VRM)';
    confidence = 0.98;
    cameraProfile = 'humanoid';
  } else if (isHumanoidRig && !(dragonTok || (hasWings && fantasyTok))) {
    archetype = 'humanoid';
    subtype = robotTok ? 'robot_humanoid' : 'human_rigged';
    labelRu = robotTok ? 'Гуманоид-робот' : 'Гуманоид (со скелетом)';
    confidence = 0.94;
    cameraProfile = 'humanoid';
  } else if (isSpherical || (sphereTok && bonesTotal <= 2 && !humanTok && !propTok)) {
    archetype = 'sphere';
    if (hasAny(['eye', 'eyeball'])) {
      subtype = 'eyeball';
      labelRu = 'Шар (сфера-глаз)';
    } else if (hasAny(['planet', 'globe', 'earth', 'moon'])) {
      subtype = 'planet_ball';
      labelRu = 'Шар (планета / глобус)';
    } else {
      subtype = 'energy_orb';
      labelRu = 'Шар / Сфера';
    }
    confidence = isSpherical ? 0.93 : 0.80;
    cameraProfile = 'centered';
  } else if (dragonTok || (fantasyTok && !humanTok) || (hasWings && !birdTok && !isHumanoidRig)) {
    archetype = 'fantasy';
    if (dragonTok) {
      subtype = 'dragon';
      labelRu = 'Фэнтези-существо (дракон)';
    } else if (hasAny(['slime', 'ghost', 'spirit', 'слайм', 'дух'])) {
      subtype = 'slime_spirit';
      labelRu = 'Фэнтези (дух / слайм)';
    } else if (hasWings) {
      subtype = 'winged_creature';
      labelRu = 'Фэнтези (крылатое существо)';
    } else {
      subtype = 'fantasy_biped';
      labelRu = 'Фэнтези-существо';
    }
    confidence = 0.90;
    cameraProfile = 'compact';
  } else if (felineTok || canineTok || birdTok || aquaTok || otherAnimalTok || (hasFourLegs && !propTok && !vehicleTok) || ((hasTail || hasEars || jawBoneFound) && !isHumanoidRig && !propTok)) {
    archetype = 'animal';
    if (felineTok) {
      subtype = 'feline';
      labelRu = 'Животное (кошачье)';
    } else if (canineTok) {
      subtype = 'canine';
      labelRu = 'Животное (псовое)';
    } else if (birdTok || (hasWings && bonesTotal > 0)) {
      subtype = 'bird';
      labelRu = 'Животное (птица)';
    } else if (aquaTok) {
      subtype = 'aquatic';
      labelRu = 'Животное (водное)';
    } else {
      subtype = 'quadruped';
      labelRu = 'Животное (питомец)';
    }
    confidence = (felineTok || canineTok || birdTok || aquaTok) ? 0.92 : 0.78;
    cameraProfile = 'compact';
  } else if (!propTok && !vehicleTok && (humanTok || (!isSpherical && humanoidSilhouetteScore >= 0.70 && aspectYX >= 1.1))) {
    archetype = 'humanoid';
    subtype = robotTok ? 'robot_humanoid' : 'human_static';
    labelRu = 'Гуманоид (авто-скелет)';
    confidence = humanTok ? 0.86 : 0.76;
    shouldAutoRigHumanoid = bonesTotal === 0;
    cameraProfile = 'humanoid';
  } else {
    archetype = 'object';
    if (vehicleTok) {
      subtype = 'vehicle';
      labelRu = 'Предмет (техника / транспорт)';
    } else if (hasAny(['crystal', 'gem', 'totem', 'artifact', 'кристалл'])) {
      subtype = 'crystal_totem';
      labelRu = 'Предмет (артефакт / кристалл)';
    } else {
      subtype = 'prop_device';
      labelRu = 'Предмет / Объект';
    }
    confidence = (propTok || vehicleTok) ? 0.86 : 0.70;
    cameraProfile = 'centered';
  }

  return {
    archetype,
    subtype,
    labelRu,
    confidence: Number(confidence.toFixed(2)),
    hasWings,
    hasTail,
    hasEars,
    hasFourLegs,
    isSpherical,
    shouldAutoRigHumanoid,
    cameraProfile,
    features: {
      sphericity: Number((1.0 - Math.min(1.0, cv)).toFixed(3)),
      cv: Number(cv.toFixed(3)),
      shellRatio: Number(shellRatio.toFixed(3)),
      aspectXZ: Number(aspectXZ.toFixed(2)),
      aspectYX: Number(aspectYX.toFixed(2)),
      boneCount: bonesTotal,
      humanoidBones: humanoidRoles.size,
      wingBones: wingBoneCount,
      tailBones: tailBoneCount,
    },
  };
}

function buildFaceRig(root, vrmObj, bones, _archInfo) {
  const vrmExpr = {
    aa: [], ih: [], ou: [], ee: [], oh: [],
    blink: [], blinkL: [], blinkR: [],
    happy: [], surprised: [], relaxed: [], angry: [], sad: [],
  };
  let hasVrmMouth = false;
  if (vrmObj && vrmObj.expressionManager) {
    const em = vrmObj.expressionManager;
    const exprNames = em.expressionMap ? Object.keys(em.expressionMap) : [
      'aa', 'ih', 'ou', 'ee', 'oh', 'blink', 'blinkLeft', 'blinkRight',
      'happy', 'surprised', 'relaxed', 'angry', 'sad',
    ];
    for (const key of exprNames) {
      const kl = String(key || '').toLowerCase();
      if (/^(aa|a|ah|mouth_?a|mouth_?open|jaw_?open|open)$/.test(kl)) { vrmExpr.aa.push(key); hasVrmMouth = true; }
      else if (/^(ih|i|mouth_?i)$/.test(kl)) { vrmExpr.ih.push(key); hasVrmMouth = true; }
      else if (/^(ou|u|mouth_?u|pucker|funnel)$/.test(kl)) { vrmExpr.ou.push(key); hasVrmMouth = true; }
      else if (/^(ee|e|mouth_?e)$/.test(kl)) { vrmExpr.ee.push(key); hasVrmMouth = true; }
      else if (/^(oh|o|mouth_?o)$/.test(kl)) { vrmExpr.oh.push(key); hasVrmMouth = true; }
      else if (/^blink$/.test(kl)) vrmExpr.blink.push(key);
      else if (/blink.*l/.test(kl)) vrmExpr.blinkL.push(key);
      else if (/blink.*r/.test(kl)) vrmExpr.blinkR.push(key);
      else if (/^(happy|joy|fun|smile)$/.test(kl)) vrmExpr.happy.push(key);
      else if (/^(surprised|surprise)$/.test(kl)) vrmExpr.surprised.push(key);
      else if (/^(relaxed|relax)$/.test(kl)) vrmExpr.relaxed.push(key);
      else if (/^angry$/.test(kl)) vrmExpr.angry.push(key);
      else if (/^sad$/.test(kl)) vrmExpr.sad.push(key);
    }
  }

  const morphGroups = [];
  let morphMouthCount = 0;
  let morphBlinkCount = 0;
  let morphBrowCount = 0;
  let morphEmotionCount = 0;
  let jawMeshNode = null;

  if (root && !(vrmObj && vrmObj.expressionManager && hasVrmMouth)) {
    root.traverse((obj) => {
      if (!obj.isMesh) return;
      const mn = String(obj.name || '').toLowerCase();
      if (!jawMeshNode && /(jaw|mandible|lower_?beak|lower_?lip|lower_?jaw|chin)/.test(mn) && !/upper/.test(mn)) {
        jawMeshNode = {
          node: obj,
          baseRotX: obj.rotation.x,
          basePosY: obj.position.y,
        };
      }
      if (obj.morphTargetDictionary && obj.morphTargetInfluences) {
        const dict = obj.morphTargetDictionary;
        const entry = {
          influences: obj.morphTargetInfluences,
          mouthOpenIdx: [],
          mouthWideIdx: [],
          mouthRoundIdx: [],
          mouthConsIdx: [],
          blinkIdx: [],
          blinkLIdx: [],
          blinkRIdx: [],
          eyeWideIdx: [],
          eyeSquintIdx: [],
          browUpIdx: [],
          browDownIdx: [],
          smileIdx: [],
          frownIdx: [],
          cheekIdx: [],
          surpriseIdx: [],
          angryIdx: [],
          sadIdx: [],
        };
        for (const [k, idx] of Object.entries(dict)) {
          const kl = String(k || '').toLowerCase();
          if (/(mouth_?open|mouse_?open|jaw_?open|jawopen|open_?mouth|jaw_?drop|viseme_aa|v_aa|mth_a|fcl_mth_a|lip_a|mouth_a|^aa$|^ah$|рот|челюст|あ)/.test(kl)) {
            entry.mouthOpenIdx.push(idx);
          } else if (/(viseme_ih|viseme_ee|v_ih|v_e|mth_i|mth_e|fcl_mth_i|fcl_mth_e|lip_i|lip_e|mouth_wide|^ih$|^ee$|い|え)/.test(kl)) {
            entry.mouthWideIdx.push(idx);
          } else if (/(viseme_ou|viseme_oh|viseme_oo|v_ou|v_oh|mth_u|mth_o|fcl_mth_u|fcl_mth_o|lip_u|lip_o|mouthfunnel|mouthpucker|mouth_funnel|mouth_pucker|^ou$|^oh$|う|お)/.test(kl)) {
            entry.mouthRoundIdx.push(idx);
          } else if (/(viseme_pp|viseme_ff|viseme_th|viseme_dd|viseme_kk|viseme_ch|viseme_ss|viseme_nn|viseme_rr)/.test(kl)) {
            entry.mouthConsIdx.push(idx);
          }

          if (/(eyeblink|eye_?close|fcl_eye_close|blink)/.test(kl)) {
            if (/(left|_l$|\.l|_l_)/.test(kl)) entry.blinkLIdx.push(idx);
            else if (/(right|_r$|\.r|_r_)/.test(kl)) entry.blinkRIdx.push(idx);
            else entry.blinkIdx.push(idx);
          }
          if (/eyewide|eye_?open/.test(kl)) entry.eyeWideIdx.push(idx);
          if (/eyesquint|eye_?smile/.test(kl)) entry.eyeSquintIdx.push(idx);
          if (/brow.*up|fcl_brw_fun|fcl_brw_surprised/.test(kl)) entry.browUpIdx.push(idx);
          else if (/brow.*down|frown|squint|fcl_brw_angry|fcl_brw_sorrow/.test(kl)) entry.browDownIdx.push(idx);
          if (/(^smile$|mouthsmile|fcl_all_joy|face_happy|^joy$|улыб)/.test(kl)) entry.smileIdx.push(idx);
          if (/(mouthfrown|fcl_mth_sorrow|fcl_all_sorrow)/.test(kl)) entry.frownIdx.push(idx);
          if (/^cheek/.test(kl)) entry.cheekIdx.push(idx);
          if (/(^surprise|shock|fcl_all_surprised|face_surprise)/.test(kl)) entry.surpriseIdx.push(idx);
          if (/(^angry|fcl_all_angry|face_angry)/.test(kl)) entry.angryIdx.push(idx);
          if (/(^sad|sorrow|face_sad)/.test(kl)) entry.sadIdx.push(idx);
        }
        const mCnt = entry.mouthOpenIdx.length + entry.mouthWideIdx.length + entry.mouthRoundIdx.length + entry.mouthConsIdx.length;
        const bCnt = entry.blinkIdx.length + entry.blinkLIdx.length + entry.blinkRIdx.length;
        const brCnt = entry.browUpIdx.length + entry.browDownIdx.length;
        const eCnt = entry.smileIdx.length + entry.surpriseIdx.length + entry.angryIdx.length + entry.sadIdx.length;
        if (mCnt + bCnt + brCnt + eCnt + entry.eyeWideIdx.length + entry.eyeSquintIdx.length + entry.cheekIdx.length > 0) {
          morphGroups.push(entry);
          morphMouthCount += mCnt;
          morphBlinkCount += bCnt;
          morphBrowCount += brCnt;
          morphEmotionCount += eCnt;
        }
      }
    });
  }

  // Кость челюсти (из bones.jaw или прямым поиском)
  let jawBoneRec = bones && bones.jaw ? bones.jaw : null;
  if (!jawBoneRec && root) {
    let rawJaw = null;
    root.traverse((obj) => {
      if (!rawJaw && obj.isBone) {
        const bn = String(obj.name || '').toLowerCase();
        if (/(jaw|mandible|lower_?jaw|chin|lower_?beak|snout_lower)/.test(bn) && !/upper/.test(bn)) {
          rawJaw = obj;
        }
      }
    });
    if (rawJaw) {
      jawBoneRec = createWorldAlignedAxes(rawJaw, rawJaw.quaternion);
      if (bones) bones.jaw = jawBoneRec;
    }
  }

  // Автоопределение знака поворота челюсти вниз
  let jawOpenSign = 1.0;
  if (jawBoneRec && jawBoneRec.node) {
    const pJaw = new THREE.Vector3();
    const pHead = new THREE.Vector3();
    jawBoneRec.node.getWorldPosition(pJaw);
    if (bones && bones.head && bones.head.node) {
      bones.head.node.getWorldPosition(pHead);
      const dz = pJaw.z - pHead.z;
      if (dz < -0.005) jawOpenSign = -1.0;
    }
  }

  let mouthSource = 'none';
  if (hasVrmMouth) mouthSource = 'vrm-expr';
  else if (morphMouthCount > 0) mouthSource = 'morph';
  else if (jawBoneRec) mouthSource = (glbRig && glbRig.autoRigged) ? 'jaw-autorig' : 'jaw-bone';
  else if (jawMeshNode) mouthSource = 'jaw-mesh';
  else if (morphEmotionCount > 0) mouthSource = 'expressive-fallback';
  else mouthSource = 'pulse';

  const caps = {
    vrmMouth: hasVrmMouth,
    morphMouth: morphMouthCount,
    jawBone: Boolean(jawBoneRec),
    jawMesh: Boolean(jawMeshNode),
    jawDriver: jawBoneRec ? 'bone' : (jawMeshNode ? 'mesh' : ((hasVrmMouth || morphMouthCount > 0) ? 'viseme' : 'head')),
    blinkMorphs: morphBlinkCount + (vrmExpr.blink.length ? 1 : 0),
    browMorphs: morphBrowCount,
    emotionMorphs: morphEmotionCount + (vrmExpr.happy.length ? 1 : 0),
  };
  state.mouthSource = mouthSource;
  state.faceCapabilities = caps;

  return {
    vrmExpr,
    hasVrmMouth,
    morphGroups,
    jawBone: jawBoneRec,
    jawOpenSign,
    jawMesh: jawMeshNode,
    mouthSource,
    caps,
  };
}

function bindFingerBones(root, vrmObj) {
  const fingers = { L: [], R: [] };
  if (!root) return fingers;
  root.updateMatrixWorld(true);

  const registerFinger = (node, side, digit, phalanx) => {
    if (!node) return;
    const wQ = new THREE.Quaternion();
    node.getWorldQuaternion(wQ);
    const invWQ = wQ.clone().invert();
    const pSelf = new THREE.Vector3();
    node.getWorldPosition(pSelf);
    const pChild = new THREE.Vector3();
    let fDir = new THREE.Vector3(0, -1, 0);
    if (node.children && node.children.length > 0) {
      node.children[0].getWorldPosition(pChild);
      const d = pChild.sub(pSelf);
      if (d.lengthSq() > 1e-7) fDir = d.normalize();
    } else if (node.parent) {
      const pPar = new THREE.Vector3();
      node.parent.getWorldPosition(pPar);
      const d = pSelf.clone().sub(pPar);
      if (d.lengthSq() > 1e-7) fDir = d.normalize();
    }
    const sideSign = side === 'L' ? 1 : -1;
    // Инвариантное направление «внутрь ладони» после relaxHumanoidArms: строго к телу (-sideSign по X)
    const palmInward = digit === 'thumb'
      ? new THREE.Vector3(-sideSign * 0.78, 0, -0.62).normalize()
      : new THREE.Vector3(-sideSign, 0, 0.06).normalize();
    let bendWorld = new THREE.Vector3().crossVectors(fDir, palmInward);
    if (bendWorld.lengthSq() < 1e-5) {
      bendWorld = new THREE.Vector3(0, 0, -sideSign);
    } else {
      bendWorld.normalize();
    }
    const localBendAxis = bendWorld.applyQuaternion(invWQ).normalize();
    fingers[side].push({
      node,
      baseQuat: node.quaternion.clone(),
      localBendAxis,
      digit,
      phalanx,
    });
  };

  if (vrmObj && vrmObj.humanoid) {
    const hum = vrmObj.humanoid;
    const digits = ['Thumb', 'Index', 'Middle', 'Ring', 'Little'];
    const phalanges = ['Metacarpal', 'Proximal', 'Intermediate', 'Distal'];
    for (const [sideKey, sideLabel] of [['left', 'L'], ['right', 'R']]) {
      for (const dName of digits) {
        const dLow = dName === 'Little' ? 'pinky' : dName.toLowerCase();
        for (let pi = 0; pi < phalanges.length; pi += 1) {
          const ph = phalanges[pi];
          if (dName !== 'Thumb' && ph === 'Metacarpal') continue;
          const boneKey = `${sideKey}${dName}${ph}`;
          const node = hum.getNormalizedBoneNode(boneKey);
          if (node) registerFinger(node, sideLabel, dLow, Math.max(1, pi));
        }
      }
    }
    return fingers;
  }

  root.traverse((obj) => {
    if (!obj.isBone) return;
    const orig = String(obj.name || '');
    const bn = orig.toLowerCase();
    if (bn.includes('twist') || bn.includes('helper') || bn.endsWith('_end')) return;
    let digit = '';
    if (bn.includes('thumb')) digit = 'thumb';
    else if (bn.includes('index')) digit = 'index';
    else if (bn.includes('middle')) digit = 'middle';
    else if (bn.includes('ring')) digit = 'ring';
    else if (bn.includes('pinky') || bn.includes('little')) digit = 'pinky';
    if (!digit) return;
    const camelL = /[a-z0-9]L([._\s\-0-9]|$)/.test(orig) || /^L[A-Z_]/.test(orig);
    const camelR = /[a-z0-9]R([._\s\-0-9]|$)/.test(orig) || /^R[A-Z_]/.test(orig);
    const isL = camelL || /(^|[._:\-\s])(l|left)([._:\-\s0-9]|$)/.test(bn) || bn.startsWith('l_') || bn.endsWith('_l') || bn.endsWith('.l') || bn.includes('left');
    const isR = camelR || /(^|[._:\-\s])(r|right)([._:\-\s0-9]|$)/.test(bn) || bn.startsWith('r_') || bn.endsWith('_r') || bn.endsWith('.r') || bn.includes('right');
    const side = isL && !isR ? 'L' : (isR && !isL ? 'R' : '');
    if (!side) return;
    let phalanx = 1;
    if (/(3|distal|tip)/.test(bn)) phalanx = 3;
    else if (/(2|inter)/.test(bn)) phalanx = 2;
    registerFinger(obj, side, digit, phalanx);
  });
  return fingers;
}

function bindCreatureRig(root, existingBones, _archInfo) {
  if (!root) return null;
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  const center = new THREE.Vector3();
  if (!box.isEmpty()) box.getCenter(center);

  const depthOf = (n) => {
    let d = 0, p = n;
    while (p && p !== root) { d += 1; p = p.parent; }
    return d;
  };

  const tailRaw = [];
  const wingLRaw = [];
  const wingRRaw = [];
  const earLRaw = [];
  const earRRaw = [];
  const legNodes = [];
  let headNode = (existingBones && existingBones.head && existingBones.head.node) || null;
  let neckNode = (existingBones && existingBones.neck && existingBones.neck.node) || null;
  let bodyNode = (existingBones && (existingBones.chest || existingBones.spine || existingBones.hips)?.node) || null;

  root.traverse((obj) => {
    if (!obj.isBone) return;
    const bn = String(obj.name || '').toLowerCase();
    const isL = /(^|[._:\-\s])(l|left)([._:\-\s0-9]|$)|_l$|l$/.test(bn) || bn.includes('left');
    const isR = /(^|[._:\-\s])(r|right)([._:\-\s0-9]|$)|_r$|r$/.test(bn) || bn.includes('right');
    if (/tail|хвост/.test(bn) && !/(hair|pony|pig|twin|coat|ribbon|dress|skirt)/.test(bn)) {
      tailRaw.push({ node: obj, d: depthOf(obj) });
    } else if (/wing|feather|pinion|крыл/.test(bn)) {
      if (isL && !isR) wingLRaw.push({ node: obj, d: depthOf(obj) });
      else if (isR && !isL) wingRRaw.push({ node: obj, d: depthOf(obj) });
      else {
        const wp = new THREE.Vector3();
        obj.getWorldPosition(wp);
        if (wp.x >= center.x) wingLRaw.push({ node: obj, d: depthOf(obj) });
        else wingRRaw.push({ node: obj, d: depthOf(obj) });
      }
    } else if (/(^|[._\-\s])ear([._\-\s0-9lr]|$)|ear[lr]/.test(bn)) {
      if (isL) earLRaw.push({ node: obj, d: depthOf(obj) });
      else if (isR) earRRaw.push({ node: obj, d: depthOf(obj) });
    } else if (/leg|paw|hoof|thigh|shin|foot/.test(bn)) {
      legNodes.push(obj);
    } else if (!headNode && /head/.test(bn)) {
      headNode = obj;
    } else if (!neckNode && /neck/.test(bn)) {
      neckNode = obj;
    } else if (!bodyNode && /(body|torso|spine|chest|root)/.test(bn)) {
      bodyNode = obj;
    }
  });

  tailRaw.sort((a, b) => a.d - b.d);
  wingLRaw.sort((a, b) => a.d - b.d);
  wingRRaw.sort((a, b) => a.d - b.d);
  earLRaw.sort((a, b) => a.d - b.d);
  earRRaw.sort((a, b) => a.d - b.d);

  const mkRec = (node) => node ? createWorldAlignedAxes(node, node.quaternion) : null;
  const quadLegs = {};
  for (const ln of legNodes) {
    const bn = String(ln.name || '').toLowerCase();
    const wp = new THREE.Vector3();
    ln.getWorldPosition(wp);
    const isFront = /front|fore|fl|fr/.test(bn) || (!/back|hind|bl|br/.test(bn) && wp.z >= center.z);
    const isLeft = /(l|left)$|_l_|left/.test(bn) || wp.x >= center.x;
    const key = (isFront ? 'f' : 'b') + (isLeft ? 'l' : 'r');
    if (!quadLegs[key]) quadLegs[key] = mkRec(ln);
  }

  return {
    tailChain: tailRaw.map((r) => mkRec(r.node)),
    wingLChain: wingLRaw.map((r) => mkRec(r.node)),
    wingRChain: wingRRaw.map((r) => mkRec(r.node)),
    earL: earLRaw.length ? mkRec(earLRaw[0].node) : null,
    earR: earRRaw.length ? mkRec(earRRaw[0].node) : null,
    quadLegs,
    head: mkRec(headNode),
    neck: mkRec(neckNode),
    body: mkRec(bodyNode),
    basePos: root.position.clone(),
    baseScale: root.scale.clone(),
    baseRotY: root.rotation.y,
  };
}

function bindSecondarySprings(root, primaryBones, fingers, cRig, vrmObj) {
  const out = [];
  if (!root) return out;
  const occupied = new Set();
  if (primaryBones) {
    for (const r of Object.values(primaryBones)) {
      if (r && r.node) occupied.add(r.node);
    }
  }
  if (fingers) {
    for (const arr of [fingers.L, fingers.R]) {
      for (const f of arr || []) {
        if (f && f.node) occupied.add(f.node);
      }
    }
  }
  if (cRig) {
    for (const k of ['tailChain', 'wingLChain', 'wingRChain']) {
      for (const s of cRig[k] || []) {
        if (s && s.node) occupied.add(s.node);
      }
    }
    for (const k of ['earL', 'earR', 'head', 'neck', 'body']) {
      if (cRig[k] && cRig[k].node) occupied.add(cRig[k].node);
    }
    for (const s of Object.values(cRig.quadLegs || {})) {
      if (s && s.node) occupied.add(s.node);
    }
  }
  if (vrmObj && vrmObj.springBoneManager && vrmObj.springBoneManager.joints) {
    for (const j of vrmObj.springBoneManager.joints) {
      if (j && j.bone) occupied.add(j.bone);
    }
  }

  root.updateMatrixWorld(true);
  const reSec = /(hair|ponytail|pigtail|twintail|ahoge|bangs|ribbon|scarf|cape|cloak|skirt|dress|coat|antenna|feather|tie|bag_?rope|wire)/i;
  root.traverse((obj) => {
    if (out.length >= 24) return;
    if (!obj.isBone || occupied.has(obj)) return;
    const nm = String(obj.name || '');
    if (!reSec.test(nm) || /_end$/i.test(nm) || /^robo_.*(shoulder|arm|forearm|hand|f_|thumb)/i.test(nm)) return;
    let depth = 0;
    let p = obj.parent;
    while (p && p.isBone && reSec.test(String(p.name || ''))) {
      depth += 1;
      p = p.parent;
    }
    out.push({
      rec: createWorldAlignedAxes(obj, obj.quaternion),
      depth: Math.min(4, depth),
      phaseOffset: out.length * 0.73,
      angleX: 0.0,
      angleZ: 0.0,
      velX: 0.0,
      velZ: 0.0,
    });
  });
  return out;
}

function bindRoboManipulator(root) {
  if (!root) return null;
  let shoulder = null;
  let upper = null;
  let fore = null;
  let hand = null;
  root.traverse((obj) => {
    if (!obj.isBone) return;
    const n = String(obj.name || '').toLowerCase();
    if (!n.startsWith('robo_')) return;
    if (n.includes('shoulder') && !shoulder) shoulder = obj;
    else if (n.includes('upper_arm') && !upper) upper = obj;
    else if (n.includes('forearm') && !fore) fore = obj;
    else if (n.includes('hand') && !hand) hand = obj;
  });
  if (!upper && !fore && !hand) return null;
  root.updateMatrixWorld(true);
  return {
    shoulder: shoulder ? createWorldAlignedAxes(shoulder, shoulder.quaternion) : null,
    upper: upper ? createWorldAlignedAxes(upper, upper.quaternion) : null,
    fore: fore ? createWorldAlignedAxes(fore, fore.quaternion) : null,
    hand: hand ? createWorldAlignedAxes(hand, hand.quaternion) : null,
  };
}

function stepSecondarySprings(dt, nowS) {
  if (!secondarySprings || secondarySprings.length === 0) return;
  const h = Math.min(0.033, Math.max(0.002, dt || 0.016));
  const walkAmt = Math.min(1.0, state.moveSpeed);
  const beatBoost = state.beatLevel * 0.14;
  const stiffness = 36.0;
  const damping = 7.4;

  for (const sp of secondarySprings) {
    const gain = 1.0 + sp.depth * 0.25;
    const breezeZ = Math.sin(nowS * 1.45 + sp.phaseOffset) * 0.028 * gain;
    const breezeX = Math.cos(nowS * 1.12 + sp.phaseOffset * 0.7) * 0.022 * gain;
    const inertiaX = -walkAmt * 0.10 * gain + Math.sin(state.walkCycle) * walkAmt * 0.055 * gain;
    const inertiaZ = -state.moveVx * 0.12 * gain + Math.sin(nowS * 6.2 + sp.phaseOffset) * beatBoost * gain;
    const targetX = THREE.MathUtils.clamp(breezeX + inertiaX, -0.34, 0.34);
    const targetZ = THREE.MathUtils.clamp(breezeZ + inertiaZ, -0.34, 0.34);

    const accX = stiffness * (targetX - sp.angleX) - damping * sp.velX;
    const accZ = stiffness * (targetZ - sp.angleZ) - damping * sp.velZ;
    sp.velX += accX * h;
    sp.velZ += accZ * h;
    sp.angleX = THREE.MathUtils.clamp(sp.angleX + sp.velX * h, -0.38, 0.38);
    sp.angleZ = THREE.MathUtils.clamp(sp.angleZ + sp.velZ * h, -0.38, 0.38);
    applyWorldPoseDelta(sp.rec, sp.angleX, 0, sp.angleZ);
  }
}

function stepRoboManipulator(nowS, actInfo) {
  if (!roboArmRig) return;
  const isThink = state.aiState === 'thinking';
  const isAct = state.aiState === 'acting' || (actInfo && actInfo.env > 0.1);
  const waveEnv = (actInfo && (actInfo.name === 'wave' || actInfo.name === 'celebrate')) ? actInfo.env : 0.0;
  const scanFreq = isThink ? 2.1 : (isAct ? 2.6 : 0.85);
  const scanYaw = Math.sin(nowS * scanFreq) * (isThink ? 0.22 : (isAct ? 0.26 : 0.08));
  const liftPitch = (isThink ? -0.18 : 0.0) - waveEnv * 0.35 + Math.cos(nowS * 1.15) * 0.05;

  if (roboArmRig.shoulder) {
    applyWorldPoseDelta(roboArmRig.shoulder, liftPitch * 0.35, scanYaw * 0.6, Math.sin(nowS * 0.9) * 0.04);
  }
  if (roboArmRig.upper) {
    applyWorldPoseDelta(roboArmRig.upper, liftPitch * 0.75, scanYaw * 0.35, waveEnv * 0.22);
  }
  if (roboArmRig.fore) {
    applyWorldPoseDelta(roboArmRig.fore, -0.25 + Math.sin(nowS * 1.4) * 0.10 - waveEnv * 0.28, 0, 0);
  }
  if (roboArmRig.hand) {
    applyWorldPoseDelta(roboArmRig.hand, Math.cos(nowS * 2.1) * 0.14, Math.sin(nowS * 1.8) * 0.20, 0);
  }
}

function stepVrmSpringWind(nowS) {
  if (!currentVrm || !currentVrm.springBoneManager || !currentVrm.springBoneManager.joints) return;
  const walkAmt = Math.min(1.0, state.moveSpeed);
  const windAmp = 0.045 + walkAmt * 0.14 + state.beatLevel * 0.09;
  const wx = Math.sin(nowS * 1.35) * windAmp - state.moveVx * 0.12;
  const wz = Math.cos(nowS * 1.05) * windAmp * 0.6 - walkAmt * 0.16;

  for (const j of currentVrm.springBoneManager.joints) {
    const s = j && j.settings;
    if (!s || !s.gravityDir || (s.gravityPower || 0) <= 0.01) continue;
    if (!j._baseGravityDir) {
      j._baseGravityDir = s.gravityDir.clone();
    }
    s.gravityDir.set(
      j._baseGravityDir.x + wx,
      j._baseGravityDir.y,
      j._baseGravityDir.z + wz,
    ).normalize();
  }
}

/**
 * Минимальный аварийный индикатор — используется ТОЛЬКО если файл модели
 * отсутствует на диске или вызвано в тестовой среде без файла модели.
 */
function buildFallbackBeacon() {
  clearModel();
  const root = new THREE.Group();
  const hex = STATE_HEX[state.aiState] || STATE_HEX.idle;
  const matCore = new THREE.MeshStandardMaterial({
    color: hex,
    emissive: hex,
    emissiveIntensity: 0.95,
    roughness: 0.25,
    metalness: 0.45,
  });
  const core = new THREE.Mesh(new THREE.SphereGeometry(0.14, 28, 20), matCore);
  core.position.set(0, 1.25, 0);
  root.add(core);

  const ringMat = new THREE.MeshStandardMaterial({
    color: 0xe0f2fe,
    emissive: hex,
    emissiveIntensity: 1.1,
    roughness: 0.2,
  });
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.24, 0.008, 10, 48), ringMat);
  ring.position.set(0, 1.25, 0);
  root.add(ring);

  activeRoot = root;
  scene.add(root);
  state.mode = 'fallback';
  fallbackRig = { root, core, ring, matCore, ringMat };
  camera.position.set(0, 1.25, 1.9);
  camera.lookAt(0, 1.25, 0);
  updateTriangleCount();
}

// ═══════════════════════════════════════════════════════════════════════════
// КИНЕМАТИКА КОСТЕЙ + КОНТРОЛЛЕР КЛИПОВ GLB + АВТО-РИГГИНГ
// ═══════════════════════════════════════════════════════════════════════════

function createWorldAlignedAxes(bone, baseQuat) {
  const worldQ = new THREE.Quaternion();
  bone.getWorldQuaternion(worldQ);
  const invWorldQ = worldQ.invert();
  return {
    node: bone,
    baseQuat: (baseQuat ? baseQuat.clone() : bone.quaternion.clone()),
    basePos: bone.position.clone(),
    axisX: new THREE.Vector3(1, 0, 0).applyQuaternion(invWorldQ).normalize(),
    axisY: new THREE.Vector3(0, 1, 0).applyQuaternion(invWorldQ).normalize(),
    axisZ: new THREE.Vector3(0, 0, 1).applyQuaternion(invWorldQ).normalize(),
  };
}

function applyWorldPoseDelta(boneRec, rx, ry, rz) {
  if (!boneRec || !boneRec.node) return;
  const q = boneRec.node.quaternion;
  q.copy(boneRec.baseQuat);
  if (Math.abs(ry) > 1e-5) {
    _tmpQ1.setFromAxisAngle(boneRec.axisY, ry);
    q.multiply(_tmpQ1);
  }
  if (Math.abs(rx) > 1e-5) {
    _tmpQ1.setFromAxisAngle(boneRec.axisX, rx);
    q.multiply(_tmpQ1);
  }
  if (Math.abs(rz) > 1e-5) {
    _tmpQ1.setFromAxisAngle(boneRec.axisZ, rz);
    q.multiply(_tmpQ1);
  }
}

function setMixerAdditiveDelta(boneRec, rx, ry, rz) {
  if (!boneRec || !boneRec.node) return;
  const qAdd = new THREE.Quaternion();
  if (Math.abs(ry) > 1e-5) {
    _tmpQ1.setFromAxisAngle(boneRec.axisY, ry);
    qAdd.multiply(_tmpQ1);
  }
  if (Math.abs(rx) > 1e-5) {
    _tmpQ1.setFromAxisAngle(boneRec.axisX, rx);
    qAdd.multiply(_tmpQ1);
  }
  if (Math.abs(rz) > 1e-5) {
    _tmpQ1.setFromAxisAngle(boneRec.axisZ, rz);
    qAdd.multiply(_tmpQ1);
  }
  boneRec.node.quaternion.multiply(qAdd);
  // Several independent fallback layers may target the same joint in one frame
  // (for example, a seated sway plus a crouch gesture). Track their composed
  // rotation so the next frame can remove the complete additive stack.
  if (boneRec._prevAddQ) boneRec._prevAddQ.multiply(qAdd);
  else boneRec._prevAddQ = qAdd.clone();
}

function undoMixerAdditives(bonesMap) {
  if (!bonesMap) return;
  for (const b of Object.values(bonesMap)) {
    if (b && b.node && b._prevAddQ) {
      b.node.quaternion.multiply(b._prevAddQ.clone().invert());
      b._prevAddQ = null;
    }
  }
}

function orientBoneSegmentWorld(bone, childTargetNode, targetWorldDir, root) {
  if (!bone || !bone.parent) return;
  const child = childTargetNode || (bone.children && bone.children[0]);
  if (!child) return;
  root.updateMatrixWorld(true);
  const pBone = new THREE.Vector3();
  const pChild = new THREE.Vector3();
  bone.getWorldPosition(pBone);
  child.getWorldPosition(pChild);
  const curDir = pChild.sub(pBone);
  if (curDir.lengthSq() < 1e-6) return;
  curDir.normalize();
  const tDir = targetWorldDir.clone().normalize();
  const dot = THREE.MathUtils.clamp(curDir.dot(tDir), -1.0, 1.0);
  if (dot > 0.996) return;

  const qWorldDelta = new THREE.Quaternion().setFromUnitVectors(curDir, tDir);
  const parentWorldQ = new THREE.Quaternion();
  const boneWorldQ = new THREE.Quaternion();
  bone.parent.updateMatrixWorld(true);
  bone.parent.getWorldQuaternion(parentWorldQ);
  bone.getWorldQuaternion(boneWorldQ);
  const newWorldQ = qWorldDelta.multiply(boneWorldQ);
  bone.quaternion.copy(parentWorldQ.invert().multiply(newWorldQ)).normalize();
  bone.updateMatrixWorld(true);
}

function relaxHumanoidArms(bones, root) {
  if (!bones || !root) return;
  root.updateMatrixWorld(true);

  const relaxOneArm = (armRec, foreRec, handRec, fallbackSide) => {
    if (!armRec || !armRec.node) return;
    const armNode = armRec.node;
    const child = (foreRec && foreRec.node) || (armNode.children && armNode.children[0]);
    if (!child) return;

    const pArm = new THREE.Vector3();
    const pChild = new THREE.Vector3();
    armNode.getWorldPosition(pArm);
    child.getWorldPosition(pChild);
    const dir = pChild.clone().sub(pArm);
    const len = dir.length();
    if (len < 1e-4) return;
    dir.divideScalar(len);

    const side = Math.abs(pArm.x) > 0.02 ? Math.sign(pArm.x) : fallbackSide;
    if (Math.abs(dir.x) > 0.22 || dir.y > -0.78) {
      const targetUpper = new THREE.Vector3(side * 0.16, -0.96, 0.11).normalize();
      orientBoneSegmentWorld(armNode, child, targetUpper, root);
    }

    if (foreRec && foreRec.node) {
      const foreNode = foreRec.node;
      const fChild = (handRec && handRec.node) || (foreNode.children && foreNode.children[0]);
      if (fChild) {
        root.updateMatrixWorld(true);
        const pFore = new THREE.Vector3();
        const pHand = new THREE.Vector3();
        foreNode.getWorldPosition(pFore);
        fChild.getWorldPosition(pHand);
        const fDir = pHand.sub(pFore);
        if (fDir.lengthSq() > 1e-6) {
          fDir.normalize();
          const targetFore = new THREE.Vector3(side * 0.04, -0.88, 0.44).normalize();
          if (fDir.dot(targetFore) < 0.95) {
            orientBoneSegmentWorld(foreNode, fChild, targetFore, root);
          }
        }
      }
    }
  };

  relaxOneArm(bones.armL, bones.foreL, bones.handL, 1);
  relaxOneArm(bones.armR, bones.foreR, bones.handR, -1);
  root.updateMatrixWorld(true);
}

function matchBoneRole(name) {
  const orig = String(name || '');
  const raw = orig.toLowerCase();
  const n = raw
    .replace(/^mixamorig[:_]?/, '')
    .replace(/^bip01[\s_]?/, '')
    .replace(/^j_bip_[clr]_/, (m) => (m.includes('_l_') ? 'left_' : (m.includes('_r_') ? 'right_' : '')))
    .replace(/^def[-_]/, '')
    .replace(/^cc_base_/, '');

  const camelL = /[a-z0-9]L([._\s\-]|$)/.test(orig) || /^L[A-Z_]/.test(orig);
  const camelR = /[a-z0-9]R([._\s\-]|$)/.test(orig) || /^R[A-Z_]/.test(orig);
  const isL = camelL || /(^|[._:\-\s])(l|left)([._:\-\s0-9]|$)/.test(n)
    || n.startsWith('l_') || n.endsWith('_l') || n.endsWith('.l') || n.includes('left');
  const isR = camelR || /(^|[._:\-\s])(r|right)([._:\-\s0-9]|$)/.test(n)
    || n.startsWith('r_') || n.endsWith('_r') || n.endsWith('.r') || n.includes('right');

  if (n.includes('finger') || n.includes('thumb') || n.includes('index') || n.includes('middle')
      || n.includes('ring') || n.includes('pinky') || n.includes('twist') || n.includes('helper')
      || n.endsWith('_end')) {
    return null;
  }

  if (/^(head|headtop|head_joint|head_01)$/.test(n) || (n.includes('head') && !n.includes('end') && !n.includes('top'))) return 'head';
  if (n.includes('neck')) return 'neck';
  if (n.includes('jaw') || n.includes('chin')) return 'jaw';
  if (/^(spine2|spine02|spine_02|spine_03|upperchest|chest|torso|ribcage)/.test(n) || n.includes('upperchest') || n.includes('chest')) return 'chest';
  if (/^(spine1|spine01|spine_01|spine|abdomen)/.test(n) || (n.includes('spine') && !n.includes('2') && !n.includes('3'))) return 'spine';
  if ((n === 'hips' || n === 'pelvis' || n === 'root_hips' || n.includes('pelvis')) && !isL && !isR) return 'hips';

  if (isL && (n.includes('clavicle') || (n.includes('shoulder') && !n.includes('upper')))) return 'shoulderL';
  if (isR && (n.includes('clavicle') || (n.includes('shoulder') && !n.includes('upper')))) return 'shoulderR';
  if (isL && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm') || n.includes('elbow'))) return 'foreL';
  if (isR && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm') || n.includes('elbow'))) return 'foreR';
  if (isL && (n.includes('hand') || n.includes('wrist') || n.includes('palm'))) return 'handL';
  if (isR && (n.includes('hand') || n.includes('wrist') || n.includes('palm'))) return 'handR';
  if (isL && (n.includes('upperarm') || n.includes('upper_arm') || n.includes('bicep') || n === 'leftarm' || n === 'l_arm' || /(^|[._:\-\s])(arm_l|arm\.l|left_arm|arm_01_l)$/.test(n))) return 'armL';
  if (isR && (n.includes('upperarm') || n.includes('upper_arm') || n.includes('bicep') || n === 'rightarm' || n === 'r_arm' || /(^|[._:\-\s])(arm_r|arm\.r|right_arm|arm_01_r)$/.test(n))) return 'armR';
  if (isL && (n.includes('upleg') || n.includes('up_leg') || n.includes('thigh') || n.includes('upperleg') || n.includes('upper_leg'))) return 'thighL';
  if (isR && (n.includes('upleg') || n.includes('up_leg') || n.includes('thigh') || n.includes('upperleg') || n.includes('upper_leg'))) return 'thighR';
  if (isL && (n.includes('shin') || n.includes('calf') || n.includes('lowerleg') || n.includes('lower_leg') || n.includes('knee') || n === 'leftleg' || n === 'l_leg' || /(^|[._:\-\s])(leg_l|leg\.l|left_leg)$/.test(n))) return 'shinL';
  if (isR && (n.includes('shin') || n.includes('calf') || n.includes('lowerleg') || n.includes('lower_leg') || n.includes('knee') || n === 'rightleg' || n === 'r_leg' || /(^|[._:\-\s])(leg_r|leg\.r|right_leg)$/.test(n))) return 'shinR';
  if (isL && (n.includes('toe') || n.includes('ball'))) return 'toeL';
  if (isR && (n.includes('toe') || n.includes('ball'))) return 'toeR';
  if (isL && (n.includes('foot') || n.includes('ankle'))) return 'footL';
  if (isR && (n.includes('foot') || n.includes('ankle'))) return 'footR';

  return null;
}

function bindGlbSkeleton(root, relaxPose = true) {
  const rawBones = {};
  const allBonesCount = { count: 0 };
  const morphTargets = [];

  root.traverse((obj) => {
    if (obj.isBone) {
      allBonesCount.count += 1;
      const role = matchBoneRole(obj.name);
      if (role && !rawBones[role]) {
        rawBones[role] = obj;
      }
    }
    if (obj.isMesh && obj.morphTargetDictionary && obj.morphTargetInfluences) {
      const dict = obj.morphTargetDictionary;
      const entry = {
        influences: obj.morphTargetInfluences,
        mouthIdx: [],
        blinkIdx: [],
        smileIdx: [],
        surpriseIdx: [],
        browIdx: [],
        angryIdx: [],
        sadIdx: [],
      };
      for (const [k, idx] of Object.entries(dict)) {
        const kl = k.toLowerCase();
        if (/(mouth_?open|mouse_?open|jaw_?open|jawopen|viseme_aa|mth_a|fcl_mth_a|lip_a|^aa$|^oh$|^ah$)/.test(kl)) entry.mouthIdx.push(idx);
        if (/(eyeblink|eye_?close|fcl_eye_close|blink)/.test(kl)) entry.blinkIdx.push(idx);
        if (/(smile|happy|mouthsmile|fcl_all_joy|joy)/.test(kl)) entry.smileIdx.push(idx);
        if (/(surprise|shock|wide|fcl_all_surprised)/.test(kl)) entry.surpriseIdx.push(idx);
        if (/(frown|brow|focus|squint)/.test(kl)) entry.browIdx.push(idx);
        if (/angry/.test(kl)) entry.angryIdx.push(idx);
        if (/sad|sorrow/.test(kl)) entry.sadIdx.push(idx);
      }
      if (entry.mouthIdx.length || entry.blinkIdx.length || entry.smileIdx.length
          || entry.surpriseIdx.length || entry.browIdx.length || entry.angryIdx.length || entry.sadIdx.length) {
        morphTargets.push(entry);
      }
    }
  });

  if (!rawBones.armL && rawBones.shoulderL) {
    rawBones.armL = rawBones.shoulderL;
    delete rawBones.shoulderL;
  }
  if (!rawBones.armR && rawBones.shoulderR) {
    rawBones.armR = rawBones.shoulderR;
    delete rawBones.shoulderR;
  }

  const tempMap = {};
  for (const [role, node] of Object.entries(rawBones)) {
    tempMap[role] = { node };
  }
  if (relaxPose && Object.keys(rawBones).length > 0) {
    relaxHumanoidArms(tempMap, root);
  }

  root.updateMatrixWorld(true);
  const bones = {};
  for (const [role, node] of Object.entries(rawBones)) {
    bones[role] = createWorldAlignedAxes(node, node.quaternion);
    bones[role].baseRotX = node.rotation.x;
    bones[role].baseRotY = node.rotation.y;
    bones[role].baseRotZ = node.rotation.z;
  }
  const fingers = bindFingerBones(root, null);

  return {
    bones,
    fingers,
    morphTargets,
    allBonesCount: allBonesCount.count,
    hasBones: Object.keys(bones).length > 0 || allBonesCount.count > 0,
    isHumanoidRig: Object.keys(bones).length >= 5,
    autoRigged: false,
    baseX: root.position.x,
    baseY: root.position.y,
    baseZ: root.position.z,
    baseRotY: root.rotation.y,
  };
}

function medianSorted(arr, fallback) {
  if (!arr || arr.length === 0) return fallback;
  const sorted = arr.slice().sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length * 0.5)];
}

function distToSegment3DSq(px, py, pz, ax, ay, az, bx, by, bz) {
  const vx = bx - ax, vy = by - ay, vz = bz - az;
  const wx = px - ax, wy = py - ay, wz = pz - az;
  const lenSq = vx * vx + vy * vy + vz * vz;
  if (lenSq < 1e-8) return { dSq: wx * wx + wy * wy + wz * wz, t: 0.0 };
  const t = Math.max(0.0, Math.min(1.0, (wx * vx + wy * vy + wz * vz) / lenSq));
  const cx = ax + t * vx - px, cy = ay + t * vy - py, cz = az + t * vz - pz;
  return { dSq: cx * cx + cy * cy + cz * cz, t };
}

function autoRigStaticHumanoid(root) {
  if (!root) return false;
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  if (box.isEmpty()) return false;
  const size = new THREE.Vector3();
  box.getSize(size);
  const H = size.y;
  if (H < 0.35 || H < size.x * 0.35 || H < size.z * 0.40) return false;

  const meshes = [];
  let totalVerts = 0;
  root.traverse((obj) => {
    if (obj.isMesh && !obj.isSkinnedMesh && !(obj.userData && obj.userData.__autoRigged) && obj.geometry?.attributes?.position) {
      meshes.push(obj);
      totalVerts += obj.geometry.attributes.position.count;
    }
  });
  if (!meshes.length || totalVerts < 120) return false;

  const samplePts = [];
  const stride = Math.max(1, Math.floor(totalVerts / 14000));
  const tmpV = new THREE.Vector3();
  for (const m of meshes) {
    const pos = m.geometry.attributes.position;
    const matW = m.matrixWorld;
    for (let i = 0; i < pos.count; i += stride) {
      tmpV.set(pos.getX(i), pos.getY(i), pos.getZ(i)).applyMatrix4(matW);
      samplePts.push([tmpV.x, tmpV.y, tmpV.z]);
    }
  }

  const minY = box.min.y;
  const torsoXsNeg = [], torsoXsPos = [];
  for (const [x, y] of samplePts) {
    const yn = (y - minY) / H;
    if (yn >= 0.36 && yn <= 0.86) {
      if (x < 0) torsoXsNeg.push(Math.abs(x));
      if (x > 0) torsoXsPos.push(x);
    }
  }
  const pct97 = (arr) => {
    if (!arr.length) return 0;
    const s = arr.slice().sort((a, b) => a - b);
    return s[Math.min(s.length - 1, Math.floor(s.length * 0.97))];
  };
  const minArmX = -Math.min(pct97(torsoXsNeg), 0.56 * H);
  const maxArmX = Math.min(pct97(torsoXsPos), 0.56 * H);
  const armReach = Math.max(Math.abs(minArmX), Math.abs(maxArmX));
  const shX = armReach > 0.19 * H
    ? Math.max(0.088 * H, Math.min(0.145 * H, armReach * 0.36))
    : 0.105 * H;

  const detectArmChain = (sideSign, reachX) => {
    if (reachX <= 0.18 * H) {
      return {
        shoulder: new THREE.Vector3(sideSign * 0.105 * H, minY + 0.79 * H, 0.0),
        elbow: new THREE.Vector3(sideSign * 0.135 * H, minY + 0.61 * H, -0.01 * H),
        hand: new THREE.Vector3(sideSign * 0.148 * H, minY + 0.45 * H, 0.02 * H),
      };
    }
    const outerYs = [], outerZs = [], outerXs = [], shYs = [], shZs = [];
    for (const [x, y, z] of samplePts) {
      const yn = (y - minY) / H;
      const sx = x * sideSign;
      if (sx > Math.max(shX * 1.15, reachX * 0.76) && yn >= 0.34 && yn <= 0.88) {
        outerXs.push(x); outerYs.push(y); outerZs.push(z);
      }
      if (sx >= shX * 0.82 && sx <= shX * 1.35 && yn >= 0.72 && yn <= 0.86 && Math.abs(z) < 0.16 * H) {
        shYs.push(y); shZs.push(z);
      }
    }
    const shoulder = new THREE.Vector3(sideSign * shX, medianSorted(shYs, minY + 0.795 * H), medianSorted(shZs, 0.0));
    const hand = new THREE.Vector3(medianSorted(outerXs, sideSign * reachX * 0.90), medianSorted(outerYs, minY + 0.50 * H), medianSorted(outerZs, 0.02 * H));
    const midX = (shoulder.x + hand.x) * 0.5, midY = (shoulder.y + hand.y) * 0.5, midZ = (shoulder.z + hand.z) * 0.5;
    const elbXs = [], elbYs = [], elbZs = [];
    for (const [x, y, z] of samplePts) {
      if (x * sideSign <= shX * 0.98) continue;
      const dx = x - midX, dy = y - midY, dz = z - midZ;
      if (dx * dx + dy * dy + dz * dz < (0.12 * H) ** 2) {
        elbXs.push(x); elbYs.push(y); elbZs.push(z);
      }
    }
    return {
      shoulder,
      elbow: new THREE.Vector3(0.5 * midX + 0.5 * medianSorted(elbXs, midX), 0.5 * midY + 0.5 * medianSorted(elbYs, midY), 0.5 * midZ + 0.5 * medianSorted(elbZs, midZ)),
      hand,
    };
  };

  const armNeg = detectArmChain(-1, Math.abs(minArmX));
  const armPos = detectArmChain(+1, Math.abs(maxArmX));

  const legLXs = [], legRXs = [], legZs = [], headZs = [], chestZs = [];
  for (const [x, y, z] of samplePts) {
    const yn = (y - minY) / H;
    if (yn >= 0.08 && yn <= 0.44) {
      if (x < -0.015 * H) legLXs.push(x);
      else if (x > 0.015 * H) legRXs.push(x);
      legZs.push(z);
    } else if (yn >= 0.85) headZs.push(z);
    else if (yn >= 0.68 && yn <= 0.78 && Math.abs(x) < shX) chestZs.push(z);
  }

  const legXL = THREE.MathUtils.clamp(medianSorted(legLXs, -0.075 * H), -0.14 * H, -0.04 * H);
  const legXR = THREE.MathUtils.clamp(medianSorted(legRXs, 0.075 * H), 0.04 * H, 0.14 * H);
  const legZ = medianSorted(legZs, 0.0), chestZ = medianSorted(chestZs, 0.0), headZ = medianSorted(headZs, 0.0);

  const hipsY = minY + 0.50 * H, waistY = minY + 0.60 * H, chestY = minY + 0.72 * H;
  const neckY = minY + 0.808 * H, headBaseY = minY + 0.842 * H, jawY = minY + 0.878 * H;
  const kneeY = minY + 0.27 * H, ankleY = minY + 0.055 * H;

  const boneNames = [
    'Hips', 'Spine', 'Chest', 'Neck', 'Head',
    'LeftShoulder', 'LeftArm', 'LeftForeArm', 'LeftHand',
    'RightShoulder', 'RightArm', 'RightForeArm', 'RightHand',
    'LeftUpLeg', 'LeftLeg', 'LeftFoot', 'RightUpLeg', 'RightLeg', 'RightFoot',
    'Jaw', 'LeftToes', 'RightToes',
  ];
  const bones = boneNames.map((nm) => { const b = new THREE.Bone(); b.name = nm; return b; });
  const worldPositions = [
    new THREE.Vector3(0, hipsY, legZ * 0.5),
    new THREE.Vector3(0, waistY, chestZ * 0.6),
    new THREE.Vector3(0, chestY, chestZ),
    new THREE.Vector3(0, neckY, (chestZ + headZ) * 0.5),
    new THREE.Vector3(0, headBaseY, headZ),
    new THREE.Vector3(armPos.shoulder.x * 0.45, chestY + 0.055 * H, armPos.shoulder.z * 0.5),
    armPos.shoulder.clone(), armPos.elbow.clone(), armPos.hand.clone(),
    new THREE.Vector3(armNeg.shoulder.x * 0.45, chestY + 0.055 * H, armNeg.shoulder.z * 0.5),
    armNeg.shoulder.clone(), armNeg.elbow.clone(), armNeg.hand.clone(),
    new THREE.Vector3(legXR, hipsY - 0.025 * H, legZ), new THREE.Vector3(legXR, kneeY, legZ), new THREE.Vector3(legXR, ankleY, legZ),
    new THREE.Vector3(legXL, hipsY - 0.025 * H, legZ), new THREE.Vector3(legXL, kneeY, legZ), new THREE.Vector3(legXL, ankleY, legZ),
    new THREE.Vector3(0, jawY, headZ + 0.028 * H),
    new THREE.Vector3(legXR, minY + 0.018 * H, legZ + 0.048 * H),
    new THREE.Vector3(legXL, minY + 0.018 * H, legZ + 0.048 * H),
  ];

  const parentIdx = [-1, 0, 1, 2, 3, 2, 5, 6, 7, 2, 9, 10, 11, 0, 13, 14, 0, 16, 17, 4, 15, 18];
  root.add(bones[0]);
  for (let i = 1; i < bones.length; i += 1) bones[parentIdx[i]].add(bones[i]);

  const invMat = new THREE.Matrix4();
  const localPos = new THREE.Vector3();
  root.updateMatrixWorld(true);
  for (let i = 0; i < bones.length; i += 1) {
    const parentObj = i === 0 ? root : bones[parentIdx[i]];
    parentObj.updateMatrixWorld(true);
    invMat.copy(parentObj.matrixWorld).invert();
    localPos.copy(worldPositions[i]).applyMatrix4(invMat);
    bones[i].position.copy(localPos);
    bones[i].updateMatrixWorld(true);
  }

  const skeleton = new THREE.Skeleton(bones);
  root.updateMatrixWorld(true);
  skeleton.calculateInverses();

  const armRad = 0.098 * H;
  const armRadSq = armRad * armRad;
  const computeVertexWeights = (vx, vy, vz) => {
    const yn = (vy - minY) / H;
    const w = new Float32Array(22);
    const checkSideArm = (armChain, shIdx, upperIdx, foreIdx, handIdx, sideSign) => {
      const sx = vx * sideSign;
      const shAbsX = Math.abs(armChain.shoulder.x);
      if (sx <= shAbsX * 0.78) return false;
      const minArmY = Math.min(armChain.hand.y, armChain.elbow.y, armChain.shoulder.y) - 0.11 * H;
      const maxArmY = armChain.shoulder.y + 0.11 * H;
      if (vy < minArmY || vy > maxArmY) return false;
      const s1 = distToSegment3DSq(vx, vy, vz, armChain.shoulder.x, armChain.shoulder.y, armChain.shoulder.z, armChain.elbow.x, armChain.elbow.y, armChain.elbow.z);
      const s2 = distToSegment3DSq(vx, vy, vz, armChain.elbow.x, armChain.elbow.y, armChain.elbow.z, armChain.hand.x, armChain.hand.y, armChain.hand.z);
      const useSecond = s2.dSq < s1.dSq;
      const bestDSq = useSecond ? s2.dSq : s1.dSq;
      if (bestDSq > armRadSq) return false;
      const dist = Math.sqrt(bestDSq);
      const tTotal = useSecond ? (0.5 + 0.5 * s2.t) : (0.5 * s1.t);
      const dxOut = sx - shAbsX;
      const armMask = smoothstep(-0.022 * H, 0.032 * H, dxOut) * (1.0 - smoothstep(armRad * 0.65, armRad, dist));
      if (armMask <= 0.01) return false;
      const wUpper = 1.0 - smoothstep(0.42, 0.58, tTotal);
      const wHand = smoothstep(0.80, 0.93, tTotal);
      const wFore = Math.max(0.0, 1.0 - wUpper - wHand);
      const wSh = (1.0 - smoothstep(0.0, 0.25, tTotal)) * 0.35;
      w[shIdx] += (1.0 - armMask) * 0.45 + armMask * wSh;
      w[2] += (1.0 - armMask) * 0.55;
      w[upperIdx] += armMask * Math.max(0.0, wUpper - wSh * 0.5);
      w[foreIdx] += armMask * wFore;
      w[handIdx] += armMask * wHand;
      return true;
    };
    const armHandled = vx >= 0 ? checkSideArm(armPos, 5, 6, 7, 8, 1) : checkSideArm(armNeg, 9, 10, 11, 12, -1);
    if (!armHandled) {
      if (yn >= 0.48) {
        const wHeadRaw = smoothstep(0.818, 0.865, yn);
        const isLowerJaw = (yn >= 0.840 && yn <= 0.895 && vz > headZ + 0.008 * H && Math.abs(vx) < 0.055 * H);
        const wJaw = isLowerJaw ? wHeadRaw * smoothstep(0.895, 0.868, yn) * smoothstep(0.835, 0.858, yn) * 0.72 : 0.0;
        const wHead = Math.max(0.0, wHeadRaw - wJaw);
        const wNeck = smoothstep(0.775, 0.812, yn) * (1.0 - wHeadRaw);
        const wChest = smoothstep(0.625, 0.725, yn) * (1.0 - smoothstep(0.785, 0.835, yn));
        const wSpine = smoothstep(0.525, 0.605, yn) * (1.0 - smoothstep(0.645, 0.725, yn));
        const wHips = 1.0 - smoothstep(0.525, 0.615, yn);
        w[4] += wHead; w[19] += wJaw; w[3] += wNeck; w[2] += wChest; w[1] += wSpine; w[0] += wHips;
      } else {
        const sidePos = smoothstep(-0.038 * H, 0.038 * H, vx);
        const sideNeg = 1.0 - sidePos;
        const centerSkirt = (1.0 - smoothstep(0.015 * H, 0.055 * H, Math.abs(vx))) * smoothstep(0.28, 0.48, yn) * 0.45;
        const wHipTop = smoothstep(0.415, 0.49, yn);
        const wFootBase = 1.0 - smoothstep(0.055, 0.105, yn);
        const toeMask = vz > legZ + 0.032 * H ? smoothstep(legZ + 0.025 * H, legZ + 0.065 * H, vz) * 0.75 : 0.0;
        const wToes = wFootBase * toeMask;
        const wFoot = Math.max(0.0, wFootBase - wToes);
        const wShin = smoothstep(0.055, 0.105, yn) * (1.0 - smoothstep(0.245, 0.305, yn));
        const wThigh = Math.max(0.0, (1.0 - wHipTop) * (1.0 - wFootBase - wShin));
        w[0] += wHipTop + centerSkirt;
        const legScale = Math.max(0.0, 1.0 - wHipTop - centerSkirt);
        w[13] += legScale * sidePos * wThigh; w[14] += legScale * sidePos * wShin;
        w[15] += legScale * sidePos * wFoot; w[20] += legScale * sidePos * wToes;
        w[16] += legScale * sideNeg * wThigh; w[17] += legScale * sideNeg * wShin;
        w[18] += legScale * sideNeg * wFoot; w[21] += legScale * sideNeg * wToes;
      }
    }
    const bestIdx = [0, 0, 0, 0], bestVal = [0, 0, 0, 0];
    for (let bi = 0; bi < 22; bi += 1) {
      const val = w[bi];
      if (val <= 1e-4) continue;
      for (let slot = 0; slot < 4; slot += 1) {
        if (val > bestVal[slot]) {
          for (let sh = 3; sh > slot; sh -= 1) {
            bestVal[sh] = bestVal[sh - 1]; bestIdx[sh] = bestIdx[sh - 1];
          }
          bestVal[slot] = val; bestIdx[slot] = bi; break;
        }
      }
    }
    const sum = bestVal[0] + bestVal[1] + bestVal[2] + bestVal[3];
    if (sum <= 1e-6) return [[0, 0, 0, 0], [1, 0, 0, 0]];
    return [bestIdx, [bestVal[0] / sum, bestVal[1] / sum, bestVal[2] / sum, bestVal[3] / sum]];
  };

  for (const oldMesh of meshes) {
    const geom = oldMesh.geometry.clone();
    const posAttr = geom.attributes.position;
    const count = posAttr.count;
    const skinIndices = new Uint16Array(count * 4);
    const skinWeights = new Float32Array(count * 4);
    const matW = oldMesh.matrixWorld;
    const vW = new THREE.Vector3();
    for (let i = 0; i < count; i += 1) {
      vW.set(posAttr.getX(i), posAttr.getY(i), posAttr.getZ(i)).applyMatrix4(matW);
      const [idxs, wts] = computeVertexWeights(vW.x, vW.y, vW.z);
      const o = i * 4;
      skinIndices[o] = idxs[0]; skinIndices[o + 1] = idxs[1]; skinIndices[o + 2] = idxs[2]; skinIndices[o + 3] = idxs[3];
      skinWeights[o] = wts[0]; skinWeights[o + 1] = wts[1]; skinWeights[o + 2] = wts[2]; skinWeights[o + 3] = wts[3];
    }
    geom.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(skinIndices, 4));
    geom.setAttribute('skinWeight', new THREE.Float32BufferAttribute(skinWeights, 4));

    const skinned = new THREE.SkinnedMesh(geom, oldMesh.material);
    skinned.name = oldMesh.name;
    skinned.userData = Object.assign({}, oldMesh.userData || {}, { __autoRigged: true });
    skinned.position.copy(oldMesh.position);
    skinned.rotation.copy(oldMesh.rotation);
    skinned.quaternion.copy(oldMesh.quaternion);
    skinned.scale.copy(oldMesh.scale);
    skinned.frustumCulled = false;

    while (oldMesh.children && oldMesh.children.length > 0) {
      skinned.add(oldMesh.children[0]);
    }
    const parent = oldMesh.parent;
    if (parent) {
      const idx = parent.children.indexOf(oldMesh);
      if (idx >= 0) {
        parent.children[idx] = skinned;
        skinned.parent = parent;
        oldMesh.parent = null;
      } else {
        parent.remove(oldMesh);
        parent.add(skinned);
      }
    } else if (oldMesh === root && scene) {
      const idx = scene.children.indexOf(oldMesh);
      if (idx >= 0) scene.children[idx] = skinned;
      skinned.parent = scene;
      oldMesh.parent = null;
    }
    skinned.updateMatrixWorld(true);
    skinned.bind(skeleton, skinned.matrixWorld.clone());
    if (oldMesh.geometry && oldMesh.geometry !== geom) oldMesh.geometry.dispose();
  }
  return true;
}

function bindVrmBones(vrm) {
  if (!vrm || !vrm.humanoid) return null;
  const hum = vrm.humanoid;
  const mapping = {
    hips: 'hips', spine: 'spine', chest: 'upperChest', neck: 'neck', head: 'head', jaw: 'jaw',
    shoulderL: 'leftShoulder', shoulderR: 'rightShoulder',
    armL: 'leftUpperArm', armR: 'rightUpperArm', foreL: 'leftLowerArm', foreR: 'rightLowerArm',
    handL: 'leftHand', handR: 'rightHand',
    thighL: 'leftUpperLeg', thighR: 'rightUpperLeg', shinL: 'leftLowerLeg', shinR: 'rightLowerLeg',
    footL: 'leftFoot', footR: 'rightFoot', toeL: 'leftToes', toeR: 'rightToes',
  };
  const raw = {};
  for (const [role, vrmKey] of Object.entries(mapping)) {
    let node = hum.getNormalizedBoneNode(vrmKey);
    if (!node && role === 'chest') node = hum.getNormalizedBoneNode('chest');
    if (node) raw[role] = { node };
  }
  relaxHumanoidArms(raw, vrm.scene);
  vrm.scene.updateMatrixWorld(true);
  const bones = {};
  for (const [role, rec] of Object.entries(raw)) {
    bones[role] = createWorldAlignedAxes(rec.node, rec.node.quaternion);
  }
  const fingers = bindFingerBones(vrm.scene, vrm);
  return { bones, fingers, hasBones: Object.keys(bones).length > 0 };
}

function normalizeExternalRoot(obj) {
  if (!obj) return;
  obj.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(obj);
  if (box.isEmpty()) return;
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  const maxDim = Math.max(0.05, size.y, size.x * 0.75, size.z * 0.75);
  const targetH = 1.65;
  const scaleFactor = targetH / maxDim;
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

function findExternalFocusPoint(_obj) {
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
    } catch (_e) {}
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
  obj.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(obj);
  if (box.isEmpty()) return;
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  const height = Math.max(0.2, size.y);
  const arch = modelArchetype ? modelArchetype.archetype : (
    (height < size.x * 1.15 && !currentVrm && !(glbRig && glbRig.isHumanoidRig)) ? 'animal' : 'humanoid'
  );
  const camProf = modelArchetype ? modelArchetype.cameraProfile : (arch === 'humanoid' ? 'humanoid' : 'compact');
  const { headPos, chestPos } = findExternalFocusPoint(obj);

  let targetX = center.x;
  let targetY = center.y;
  let radius = Math.max(size.x, size.y, size.z) * 0.54;
  let radiusX = size.x * 0.52;

  if (auroraRig) {
    const framing = state.cameraMode === 'bust' ? 0.38 : (state.cameraMode === 'full' ? 0.55 : 0.50);
    targetY = center.y + (state.cameraMode === 'bust' ? height * 0.14 : 0);
    radius = height * framing;
    radiusX = Math.max(size.x, size.z) * 0.54;
  } else if (camProf === 'centered' || arch === 'sphere' || arch === 'object') {
    const padFactor = state.cameraMode === 'full' ? 0.65 : (state.cameraMode === 'bust' ? 0.58 : 0.50);
    targetY = center.y;
    radius = Math.max(size.x, size.y, size.z) * padFactor;
    radiusX = Math.max(size.x, size.z) * padFactor;
  } else if (camProf === 'compact' || arch === 'animal' || arch === 'fantasy') {
    const padFactor = state.cameraMode === 'full' ? 0.64 : (state.cameraMode === 'bust' ? 0.56 : 0.46);
    targetY = center.y;
    radius = Math.max(size.y, size.x * 0.85, size.z * 0.72) * padFactor;
    radiusX = Math.max(size.x, size.z * 0.8) * padFactor;
    if (state.cameraMode === 'portrait' && headPos) {
      targetY = center.y * 0.45 + headPos.y * 0.55;
    }
  } else if (state.cameraMode === 'full') {
    targetY = box.min.y + height * 0.50;
    radius = Math.max(size.x * 0.55, height * 0.53);
    radiusX = size.x * 0.54;
  } else if (state.cameraMode === 'bust') {
    targetY = chestPos ? chestPos.y + height * 0.02 : (box.min.y + height * 0.68);
    radius = height * 0.30;
    radiusX = Math.min(size.x * 0.44, height * 0.33);
    if (headPos) targetX = headPos.x;
  } else if (headPos) {
    targetX = headPos.x;
    targetY = headPos.y + height * 0.035;
    radius = Math.max(0.22, height * 0.19);
    radiusX = radius * 0.96;
  } else {
    targetY = box.min.y + height * 0.80;
    radius = height * 0.22;
    radiusX = radius * 0.96;
  }

  const aspect = Math.max(0.45, Number(camera.aspect) || 1.0);
  const tanHalfV = Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5));
  const tanHalfH = Math.max(0.05, tanHalfV * aspect);
  const distV = radius / tanHalfV;
  const distH = radiusX / tanHalfH;
  const dist = Math.max(0.55, Math.max(distV, distH) * 1.24);
  state.auraCenterY = targetY;
  state.auraRadius = Math.max(0.28, Math.min(1.15, radius * 1.45));
  camera.position.set(targetX, targetY + height * 0.010, center.z + dist);
  camera.lookAt(targetX, targetY, center.z);
}

function clipHasRealMotion(clip) {
  if (!clip || !Array.isArray(clip.tracks) || clip.tracks.length === 0) return false;
  for (const tr of clip.tracks) {
    if (!tr || !tr.values || !tr.values.length) continue;
    const vs = tr.getValueSize ? tr.getValueSize() : 3;
    const count = Math.floor(tr.values.length / Math.max(1, vs));
    if (count < 2) continue;
    let maxDelta = 0;
    for (let c = 0; c < vs; c += 1) {
      let minV = tr.values[c], maxV = minV;
      for (let k = 1; k < count; k += 1) {
        const v = tr.values[k * vs + c];
        if (v < minV) minV = v;
        if (v > maxV) maxV = v;
      }
      if (maxV - minV > maxDelta) maxDelta = maxV - minV;
    }
    if (maxDelta > 0.020) return true;
  }
  return false;
}

function buildClipController(animations, animMixer, authoredAurora = false) {
  if (!animations || !animations.length || !animMixer) return null;
  const byRole = {};
  const token = '(?:^|[|:/_.\\s-])';
  const end = '(?:$|[|:/_.\\s-])';
  const matchers = [
    ['idle', new RegExp(`${token}(flying[ _-]?idle|idle|breath|stand)${end}`, 'i')],
    ['walk', new RegExp(`${token}(walking|walk|running|run|fast[ _-]?flying)${end}`, 'i')],
    ['wave', new RegExp(`${token}(wave|hi|greet)${end}`, 'i')],
    ['dance', new RegExp(`${token}(dance|celebrate)${end}`, 'i')],
    ['yes', new RegExp(`${token}(yes|nod)${end}`, 'i')],
    ['no', new RegExp(`${token}(no|shake[ _-]?head)${end}`, 'i')],
    ['thumbs', new RegExp(`${token}(thumbs?[ _-]?up|thumbsup)${end}`, 'i')],
    ['sit', new RegExp(`${token}(sitting|sit)${end}`, 'i')],
    ['sleep', new RegExp(`${token}(sleep|sleeping|lie[ _-]?down)${end}`, 'i')],
    ['bite', new RegExp(`${token}(bite[ _-]?front|bite|talk|speak|chatter)${end}`, 'i')],
    ['bow', new RegExp(`${token}(bow|bowing)${end}`, 'i')],
    ['think', new RegExp(`${token}(think|thinking|ponder)${end}`, 'i')],
    ['stretch', new RegExp(`${token}(stretch|stretching|yawn)${end}`, 'i')],
    ['look_around', new RegExp(`${token}(look[ _-]?around|lookaround|glance[ _-]?around)${end}`, 'i')],
    ['present', new RegExp(`${token}(present|presenting|point|showcase)${end}`, 'i')],
    ['crouch', new RegExp(`${token}(crouch|crouching|kneel|kneeling)${end}`, 'i')],
  ];
  for (const clip of animations) {
    if (!clip || (clip.duration || 0) < 0.25) continue;
    const nm = String(clip.name || '');
    for (const [role, re] of matchers) {
      if (!byRole[role] && re.test(nm) && clipHasRealMotion(clip)) {
        const act = animMixer.clipAction(clip);
        // Short "sit" clips are commonly transition moves, not idles: play them once and hold the landed pose.
        const oneShot = ['wave', 'thumbs', 'yes', 'no', 'bow', 'think', 'stretch', 'look_around', 'present', 'crouch'].includes(role)
          || (role === 'sit' && (clip.duration || 0) <= 1.2)
          || (authoredAurora && role === 'sleep');
        if (oneShot) {
          act.setLoop(THREE.LoopOnce, 1);
          act.clampWhenFinished = true;
        } else {
          act.setLoop(THREE.LoopRepeat, Infinity);
        }
        byRole[role] = act;
      }
    }
  }
  if (!byRole.idle) {
    // Never use locomotion or a one-shot gesture as the idle loop. If a pack
    // has no named neutral clip, use an unclassified continuous clip if present;
    // otherwise let procedural posing run without a mixer controller.
    const viable = animations.filter((clip) => clip && (clip.duration || 0) >= 0.25 && clipHasRealMotion(clip));
    const excludedIdle = /(death|hit|die|walk|run|fly|dance|celebrat|wave|greet|nod|yes|no|thumb|jump|sit|sleep|bow|think|stretch|crouch|kneel|attack|punch|kick)/i;
    const fallback = viable.find((clip) => !excludedIdle.test(String(clip.name || '')));
    if (fallback) {
      const act = animMixer.clipAction(fallback);
      act.setLoop(THREE.LoopRepeat, Infinity);
      byRole.idle = act;
    }
  }
  if (!byRole.idle) return null;

  const ctrl = {
    actions: byRole,
    currentRole: 'idle',
    currentAction: byRole.idle,
    oneshotUntil: 0.0,
    play(role, fadeS = 0.24, oneshotDur = 0.0) {
      const next = byRole[role] || byRole.idle;
      if (!next) return;
      if (oneshotDur > 0.0) {
        ctrl.oneshotUntil = performance.now() / 1000 + oneshotDur;
      }
      const repeat = next === ctrl.currentAction;
      if (repeat && oneshotDur <= 0.0) return;
      // Aurora's authored gestures should reach their ending pose at the
      // requested deadline, not freeze early or be cut off by that deadline.
      const scale = authoredAurora && oneshotDur > 0.0
        ? next.getClip().duration / oneshotDur
        : 1.0;
      if (repeat && !authoredAurora) {
        next.reset().play();
        return;
      }
      const prev = ctrl.currentAction;
      next.enabled = true;
      next.reset();
      next.setEffectiveTimeScale(scale);
      next.setEffectiveWeight(1.0);
      next.play();
      if (prev && prev !== next) {
        prev.crossFadeTo(next, fadeS, !authoredAurora);
      }
      ctrl.currentAction = next;
      ctrl.currentRole = role;
    },
  };
  byRole.idle.play();
  return ctrl;
}

function buildProceduralSitClip(root, rig) {
  if (!root || !rig || !rig.isHumanoidRig || !rig.bones) return null;
  const bones = rig.bones;
  const required = ['hips', 'thighL', 'thighR', 'shinL', 'shinR'];
  if (!required.every((role) => bones[role] && bones[role].node && bones[role].node.name)) return null;
  const times = [0.0, 0.22, 0.55, 0.92, 1.40];
  const blend = [0.0, 0.18, 0.76, 1.0, 1.0];
  const angles = {
    hips: [-0.055, 0, 0],
    thighL: [-1.02, 0.045, 0.018],
    thighR: [-1.02, -0.045, -0.018],
    shinL: [1.20, 0, 0],
    shinR: [1.20, 0, 0],
    footL: [0.10, 0, 0],
    footR: [0.10, 0, 0],
    spine: [-0.035, 0, 0],
    chest: [-0.025, 0, 0],
    armL: [-0.20, 0, 0],
    armR: [-0.20, 0, 0],
    foreL: [-0.60, 0, 0],
    foreR: [-0.60, 0, 0],
  };
  const tracks = [];
  const usedNames = new Set();
  for (const [role, target] of Object.entries(angles)) {
    const rec = bones[role];
    if (!rec || !rec.node || usedNames.has(rec.node.name)) continue;
    usedNames.add(rec.node.name);
    const values = [];
    for (const amount of blend) {
      const q = rec.baseQuat ? rec.baseQuat.clone() : rec.node.quaternion.clone();
      const axes = [rec.axisX, rec.axisY, rec.axisZ];
      const order = [1, 0, 2];
      for (const axisIndex of order) {
        const radians = target[axisIndex] * amount;
        if (!axes[axisIndex] || Math.abs(radians) < 1e-5) continue;
        q.multiply(new THREE.Quaternion().setFromAxisAngle(axes[axisIndex], radians));
      }
      values.push(q.x, q.y, q.z, q.w);
    }
    tracks.push(new THREE.QuaternionKeyframeTrack(`${rec.node.name}.quaternion`, times, values));
    if (role === 'hips') {
      const box = new THREE.Box3().setFromObject(root);
      const height = Math.max(0.5, box.max.y - box.min.y);
      const drop = Math.max(0.04, Math.min(0.12, height * 0.07));
      const base = rec.basePos || rec.node.position;
      const positions = [];
      for (const amount of blend) positions.push(base.x, base.y - drop * amount, base.z);
      tracks.push(new THREE.VectorKeyframeTrack(`${rec.node.name}.position`, times, positions));
    }
  }
  if (tracks.length < 6) return null;
  return new THREE.AnimationClip('Noah_Auto_Sit', 1.40, tracks);
}

function armsLookStuckInTPose(rig, root) {
  if (!rig || !rig.bones || !root) return false;
  root.updateMatrixWorld(true);
  const pA = new THREE.Vector3(), pB = new THREE.Vector3();
  for (const [armK, childK] of [['armL', 'foreL'], ['armR', 'foreR']]) {
    const arm = rig.bones[armK]?.node;
    const child = rig.bones[childK]?.node || arm?.children?.[0];
    if (!arm || !child) continue;
    arm.getWorldPosition(pA);
    child.getWorldPosition(pB);
    const d = pB.sub(pA);
    if (d.lengthSq() < 1e-6) continue;
    d.normalize();
    if (Math.abs(d.x) > 0.68 || d.y > -0.48) return true;
  }
  return false;
}

async function loadExternalModel(url, kindHint = 'auto') {
  if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
  const normUrl = String(url || '');
  if (normUrl && pendingModelUrl === normUrl && pendingLoadPromise) {
    return await pendingLoadPromise;
  }
  if (normUrl && loadedModelUrl === normUrl && activeRoot && !fallbackRig) {
    fitCameraToObject(activeRoot);
    applyAccentColor();
    return {
      ok: true,
      reused: true,
      mode: state.mode,
      triangles: state.triangles,
      hasBones: Boolean((glbRig && glbRig.hasBones) || (vrmRig && vrmRig.hasBones)),
      autoRigged: Boolean(glbRig && glbRig.autoRigged),
      clips: clipCtrl ? Object.keys(clipCtrl.actions) : [],
      archetype: state.archetype,
      subtype: state.subtype,
      archetypeLabelRu: state.archetypeLabelRu,
      confidence: state.archetypeConfidence,
      mouthSource: state.mouthSource,
      faceCapabilities: state.faceCapabilities,
    };
  }
  const myNonce = ++loadNonce;
  pendingModelUrl = normUrl;
  const runPromise = (async () => {
    try {
      const cleanPath = normUrl.split('?')[0].split('#')[0].toLowerCase();
      const isObj = cleanPath.endsWith('.obj') || String(kindHint || '').toLowerCase() === 'obj';

      if (isObj) {
        const resp = await fetch(normUrl);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const objText = await resp.text();
        if (myNonce !== loadNonce) return { ok: false, cancelled: true };
        clearModel();
        activeRoot = parseObjToSceneGroup(objText);
        state.mode = 'obj';
        normalizeExternalRoot(activeRoot);
        modelArchetype = classifyLoadedModel(activeRoot, { url: normUrl, styleHint: kindHint });
        state.archetype = modelArchetype.archetype;
        state.subtype = modelArchetype.subtype;
        state.archetypeLabelRu = modelArchetype.labelRu;
        state.archetypeConfidence = modelArchetype.confidence;

        glbRig = bindGlbSkeleton(activeRoot, true);
        if (!glbRig.hasBones && modelArchetype.shouldAutoRigHumanoid) {
          const riggedOk = autoRigStaticHumanoid(activeRoot);
          if (riggedOk) {
            glbRig = bindGlbSkeleton(activeRoot, true);
            glbRig.autoRigged = true;
          }
        }
        glbRig.baseX = activeRoot.position.x;
        glbRig.baseY = activeRoot.position.y;
        glbRig.baseZ = activeRoot.position.z;
        glbRig.baseRotY = activeRoot.rotation.y;
        creatureRig = bindCreatureRig(activeRoot, glbRig.bones, modelArchetype);
        faceRig = buildFaceRig(activeRoot, null, glbRig.bones, modelArchetype);
        secondarySprings = bindSecondarySprings(
          activeRoot,
          glbRig ? glbRig.bones : null,
          glbRig ? glbRig.fingers : null,
          creatureRig,
          null,
        );
        roboArmRig = bindRoboManipulator(activeRoot);
      } else {
        const loader = new GLTFLoader();
        loader.register((parser) => new VRMLoaderPlugin(parser));
        const gltf = await loader.loadAsync(normUrl);
        if (myNonce !== loadNonce) {
          disposeObject(gltf.scene);
          return { ok: false, cancelled: true };
        }
        clearModel();
        const vrm = gltf.userData && gltf.userData.vrm ? gltf.userData.vrm : null;
        if (vrm) {
          try {
            VRMUtils.rotateVRM0(vrm);
          } catch (_e) {}
          currentVrm = vrm;
          activeRoot = vrm.scene;
          state.mode = 'vrm';
          normalizeExternalRoot(activeRoot);
          // Калибровка envMapIntensity на VRM MToon, чтобы кожа, глаза и светлая одежда не выгорали в белый
          activeRoot.traverse((obj) => {
            if (!obj.isMesh || !obj.material) return;
            const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
            for (const mat of mats) {
              if (!mat) continue;
              if (typeof mat.envMapIntensity === 'number') {
                mat.envMapIntensity = Math.min(mat.envMapIntensity, 0.22);
              }
            }
          });
          modelArchetype = classifyLoadedModel(activeRoot, { url: normUrl, vrm, animations: gltf.animations || [], styleHint: kindHint });
          state.archetype = modelArchetype.archetype;
          state.subtype = modelArchetype.subtype;
          state.archetypeLabelRu = modelArchetype.labelRu;
          state.archetypeConfidence = modelArchetype.confidence;

          vrmRig = bindVrmBones(vrm);
          const fp = findExternalFocusPoint(activeRoot);
          state.vrmHeadY = (fp && fp.headPos) ? Number(fp.headPos.y) || 1.44 : 1.44;
          if (modelArchetype.hasWings || modelArchetype.hasTail || modelArchetype.hasEars) {
            creatureRig = bindCreatureRig(activeRoot, vrmRig ? vrmRig.bones : null, modelArchetype);
          }
          faceRig = buildFaceRig(activeRoot, vrm, vrmRig ? vrmRig.bones : null, modelArchetype);
          secondarySprings = bindSecondarySprings(
            activeRoot,
            vrmRig ? vrmRig.bones : null,
            vrmRig ? vrmRig.fingers : null,
            creatureRig,
            vrm,
          );
          roboArmRig = bindRoboManipulator(activeRoot);
          if (vrm.lookAt) {
            try {
              vrmLookTarget = new THREE.Object3D();
              vrmLookTarget.position.set(0, state.vrmHeadY, 1.8);
              scene.add(vrmLookTarget);
              vrm.lookAt.target = vrmLookTarget;
            } catch (_e) {
              vrmLookTarget = null;
            }
          }
        } else {
          activeRoot = gltf.scene;
          state.mode = 'glb';
          normalizeExternalRoot(activeRoot);
          const rawAnims = gltf.animations || [];
          modelArchetype = classifyLoadedModel(activeRoot, { url: normUrl, animations: rawAnims, styleHint: kindHint });
          if (cleanPath.endsWith(BUILTIN_MODEL_URLS.android)) {
            auroraRig = bindAuroraCompanion(activeRoot);
            if (auroraRig) {
              Object.assign(modelArchetype, {
                archetype: 'object', subtype: 'aurora_companion', labelRu: 'Парящий робот Aurora',
                confidence: 1, shouldAutoRigHumanoid: false, cameraProfile: 'compact',
              });
            }
          }
          state.archetype = modelArchetype.archetype;
          state.subtype = modelArchetype.subtype;
          state.archetypeLabelRu = modelArchetype.labelRu;
          state.archetypeConfidence = modelArchetype.confidence;

          let usedMixer = false;
          if (rawAnims.length > 0) {
            mixer = new THREE.AnimationMixer(activeRoot);
            clipCtrl = buildClipController(rawAnims, mixer, Boolean(auroraRig));
            if (clipCtrl) {
              mixer.update(0.016);
              usedMixer = true;
            } else {
              mixer.stopAllAction();
              mixer = null;
            }
          }
          glbRig = bindGlbSkeleton(activeRoot, !usedMixer);
          if (mixer && glbRig.isHumanoidRig && (!clipCtrl || Object.keys(clipCtrl.actions).length < 3) && armsLookStuckInTPose(glbRig, activeRoot)) {
            mixer.stopAllAction();
            mixer = null;
            clipCtrl = null;
            glbRig = bindGlbSkeleton(activeRoot, true);
          }
          if (mixer && clipCtrl && glbRig.isHumanoidRig && !clipCtrl.actions.sit) {
            const generatedSitClip = buildProceduralSitClip(activeRoot, glbRig);
            if (generatedSitClip) {
              const sitAction = mixer.clipAction(generatedSitClip);
              sitAction.setLoop(THREE.LoopOnce, 1);
              sitAction.clampWhenFinished = true;
              clipCtrl.actions.sit = sitAction;
              glbRig.autoSitClip = true;
            }
          }
          if (!glbRig.hasBones && modelArchetype.shouldAutoRigHumanoid) {
            const riggedOk = autoRigStaticHumanoid(activeRoot);
            if (riggedOk) {
              glbRig = bindGlbSkeleton(activeRoot, true);
              glbRig.autoRigged = true;
            }
          }
          glbRig.baseX = activeRoot.position.x;
          glbRig.baseY = activeRoot.position.y;
          glbRig.baseZ = activeRoot.position.z;
          glbRig.baseRotY = activeRoot.rotation.y;
          if (modelArchetype.archetype !== 'humanoid' || modelArchetype.hasWings || modelArchetype.hasTail || modelArchetype.hasEars) {
            creatureRig = bindCreatureRig(activeRoot, glbRig.bones, modelArchetype);
          }
          if (auroraRig) {
            state.mouthSource = 'core-pulse';
            state.faceCapabilities = { displayBlink: true, speechCore: true, emissiveVisor: true };
          } else {
            faceRig = buildFaceRig(activeRoot, null, glbRig.bones, modelArchetype);
          }
          secondarySprings = bindSecondarySprings(
            activeRoot,
            glbRig.bones,
            glbRig.fingers,
            creatureRig,
            null,
          );
          roboArmRig = bindRoboManipulator(activeRoot);
        }
      }

      if (myNonce !== loadNonce) {
        clearModel();
        return { ok: false, cancelled: true };
      }
      scene.add(activeRoot);
      loadedModelUrl = normUrl;
      state.baseRootRotY = activeRoot.rotation.y || 0.0;
      state.orbitYaw = 0.0;
      state.orbitPitch = 0.0;
      state.orbitTargetYaw = 0.0;
      state.orbitTargetPitch = 0.0;
      state.orbitHoldUntil = 0.0;
      groundShadow = createGroundShadow();
      if (auroraRig) {
        groundShadow.visible = true;
        groundShadow.material.opacity = 0.62;
        groundShadow.position.y = -0.10;
        groundShadow.scale.set(1.25, 1.02, 1);
      }
      scene.add(groundShadow);

      fitCameraToObject(activeRoot);
      if (renderer) {
        renderer.toneMappingExposure = currentVrm ? 0.88 : 0.96;
      }
      updateTriangleCount();
      return {
        ok: true,
        mode: state.mode,
        triangles: state.triangles,
        hasBones: Boolean((glbRig && glbRig.hasBones) || (vrmRig && vrmRig.hasBones)),
        autoRigged: Boolean(glbRig && glbRig.autoRigged),
        clips: clipCtrl ? Object.keys(clipCtrl.actions) : [],
        archetype: state.archetype,
        subtype: state.subtype,
        archetypeLabelRu: state.archetypeLabelRu,
        confidence: state.archetypeConfidence,
        mouthSource: state.mouthSource,
        faceCapabilities: state.faceCapabilities,
      };
    } catch (err) {
      state.error = String(err || 'Model load error');
      buildFallbackBeacon();
      return { ok: false, error: state.error };
    }
  })();
  pendingLoadPromise = runPromise;
  try {
    return await runPromise;
  } finally {
    if (pendingLoadPromise === runPromise) {
      pendingLoadPromise = null;
      if (pendingModelUrl === normUrl) pendingModelUrl = '';
    }
  }
}

function applyAccentColor() {
  frameDirty = true;
  const hex = state.sleeping ? 0x6366f1 : (STATE_HEX[state.aiState] || STATE_HEX.idle);
  if (_targetRimColor && typeof _targetRimColor.setHex === 'function') {
    _targetRimColor.setHex(hex);
  }
  if (rimLight && rimLight.color && typeof rimLight.color.setHex === 'function' && lastPoseNowS < 0) {
    rimLight.color.setHex(hex);
  }
  if (fallbackRig) {
    fallbackRig.matCore.color.setHex(hex);
    fallbackRig.matCore.emissive.setHex(hex);
    fallbackRig.ringMat.emissive.setHex(hex);
  }
}

// Model-aware motion tuning: preserve the same intent but adapt its scale to the
// avatar's construction. Deliberately does not infer gender from appearance; the
// rig's actual proportions/joints and declared archetype do the adaptation.
function getModelMotionProfile(arch = modelArchetype) {
  const subtype = String((arch && arch.subtype) || state.subtype || '').toLowerCase();
  const archetype = String((arch && arch.archetype) || state.archetype || 'humanoid').toLowerCase();
  const mechanical = subtype.includes('robot') || subtype.includes('android') || subtype.includes('mech');
  const fantastical = archetype === 'fantasy';
  const features = (arch && arch.features) || {};
  // Geometry-derived scaling gives tall/slender and broad/compact rigs subtly
  // different reach and idle cadence without guessing sex or changing anatomy.
  const aspectYX = THREE.MathUtils.clamp(Number(features.aspectYX) || 2.2, 1.0, 4.0);
  const aspectXZ = THREE.MathUtils.clamp(Number(features.aspectXZ) || 0.42, 0.12, 1.2);
  const statureGain = THREE.MathUtils.clamp(1.0 + (aspectYX - 2.2) * 0.035, 0.92, 1.08);
  const buildGain = THREE.MathUtils.clamp(1.0 + (0.42 - aspectXZ) * 0.08, 0.94, 1.06);
  const appendageCount = Number(Boolean(arch && arch.hasWings))
    + Number(Boolean(arch && arch.hasTail)) + Number(Boolean(arch && arch.hasEars));
  return {
    mechanical,
    statureGain,
    buildGain,
    breath: mechanical ? 0.28 : (archetype === 'animal' ? 0.84 : 1.0),
    gesture: (mechanical ? 0.76 : (fantastical ? 1.08 : 1.0)) * statureGain * buildGain,
    idle: (mechanical ? 0.68 : (fantastical ? 1.12 : 1.0)) / statureGain,
    appendage: (mechanical ? 0.72 : 1.0) * (appendageCount > 0 ? 1.0 : 0.92),
  };
}

function getMoodProfile(mood = 'calm') {
  switch (String(mood || 'calm').toLowerCase()) {
    case 'cheerful':
      return {
        smile: 0.22,
        browUp: 0.10,
        browDown: 0.0,
        lidBias: 0.0,
        breathSpeed: 1.18,
        breathAmp: 1.14,
        swayMul: 1.22,
        headRoll: 0.04,
        warmMix: 0.22,
        blinkDur: 0.12,
      };
    case 'focused':
      return {
        smile: 0.0,
        browUp: 0.0,
        browDown: 0.20,
        lidBias: 0.06,
        breathSpeed: 0.88,
        breathAmp: 0.82,
        swayMul: 0.56,
        headRoll: 0.0,
        warmMix: 0.0,
        blinkDur: 0.13,
      };
    case 'empathetic':
      return {
        smile: 0.12,
        browUp: 0.08,
        browDown: 0.0,
        lidBias: 0.02,
        breathSpeed: 0.84,
        breathAmp: 0.96,
        swayMul: 0.90,
        headRoll: 0.075,
        warmMix: 0.28,
        blinkDur: 0.145,
      };
    case 'tired':
      return {
        smile: 0.0,
        browUp: 0.0,
        browDown: 0.06,
        lidBias: 0.15,
        breathSpeed: 0.70,
        breathAmp: 1.12,
        swayMul: 0.65,
        headRoll: -0.03,
        warmMix: 0.06,
        blinkDur: 0.185,
      };
    default:
      return {
        smile: 0.0,
        browUp: 0.0,
        browDown: 0.0,
        lidBias: 0.0,
        breathSpeed: 1.0,
        breathAmp: 1.0,
        swayMul: 1.0,
        headRoll: 0.0,
        warmMix: 0.0,
        blinkDur: 0.13,
      };
  }
}

function stepDynamicLighting(dt, nowS) {
  if (!rimLight || !rimLight.color || typeof rimLight.color.lerp !== 'function') return;
  const moodP = getMoodProfile(state.mood);
  const hex = state.sleeping ? 0x6366f1 : (STATE_HEX[state.aiState] || STATE_HEX.idle);
  _targetRimColor.setHex(hex);
  const warmMix = Math.min(0.80, (state.petImpulse || 0) * 0.65 + (state.tapImpulse || 0) * 0.55 + moodP.warmMix);
  if (warmMix > 0.04) {
    _targetRimColor.lerp(_warmPetColor, warmMix);
  }
  const proPulse = state.hasProactiveHint
    ? (0.42 + 0.34 * (0.5 + 0.5 * Math.sin(nowS * 3.1)))
    : Math.min(0.65, (state.proactivePulse || 0) * 0.65);
  if (proPulse > 0.04) {
    _targetRimColor.lerp(_proactiveHintColor, Math.min(0.65, proPulse));
  }
  const k = Math.min(1.0, Math.max(0.05, (dt || 0.016) * 6.0));
  rimLight.color.lerp(_targetRimColor, k);

  const isVrmModel = Boolean(currentVrm);
  const keyScale = auroraRig ? 0.46 : (isVrmModel ? 0.62 : 0.86);
  const rimScale = isVrmModel ? 0.68 : 0.88;
  const pulse = (state.speaking ? state.mouth * 0.35 : 0.0)
    + state.beatLevel * 0.55
    + (state.hovered ? 0.22 : 0.0)
    + state.petImpulse * 0.32
    + (state.tapImpulse || 0) * 0.38
    + proPulse * 0.34;
  const breathLight = Math.sin(nowS * 1.4 * moodP.breathSpeed) * 0.06;
  const tiredScale = state.mood === 'tired' ? 0.86 : 1.0;
  const targetRimInt = (state.sleeping
    ? 0.90 + breathLight * 0.4
    : Math.min(2.3, (1.28 + pulse + breathLight) * tiredScale)) * rimScale;
  rimLight.intensity += (targetRimInt - rimLight.intensity) * k;

  if (keyLight) {
    const targetKey = (state.sleeping ? 0.92 : ((state.hovered || state.hasProactiveHint ? 1.56 : 1.44) * (state.mood === 'tired' ? 0.92 : 1.0))) * keyScale;
    keyLight.intensity += (targetKey - keyLight.intensity) * k;
  }
  if (hemiLight) {
    const targetHemi = (auroraRig ? 0.58 : (isVrmModel ? 0.58 : 0.88)) * (state.sleeping ? 0.78 : 1.0);
    hemiLight.intensity += (targetHemi - hemiLight.intensity) * k;
  }
  if (fillLight) {
    const targetFill = auroraRig ? 0.36 : (isVrmModel ? 0.32 : 0.54);
    fillLight.intensity += (targetFill - fillLight.intensity) * k;
  }
}

function activeActionEnvelope(nowS) {
  if (!state.actionName || nowS >= state.actionUntil) {
    return { name: '', env: 0.0, phase: 0.0 };
  }
  const dur = Math.max(0.2, state.actionDuration);
  const elapsed = dur - (state.actionUntil - nowS);
  const t = Math.max(0.0, Math.min(1.0, elapsed / dur));
  const env = Math.min(smoothstep(0.0, 0.16, t), 1.0 - smoothstep(0.82, 1.0, t));
  return { name: state.actionName, env, phase: t };
}

function dampingAlpha(dt, speed, snap = false) {
  if (snap) return 1.0;
  // Exponential damping keeps response consistent across refresh rates. Clamp
  // long gaps so a resumed tab does not produce a one-frame pose snap.
  const safeDt = Math.min(0.1, Math.max(0.0, Number(dt) || 0.0));
  return 1.0 - Math.exp(-Math.max(0.0, Number(speed) || 0.0) * safeDt);
}

function smoothPoseVal(key, target, dt, speed = 10.0, snap = false) {
  if (snap || poseCur[key] === undefined) {
    poseCur[key] = target;
    return target;
  }
  poseCur[key] += (target - poseCur[key]) * dampingAlpha(dt, speed);
  return poseCur[key];
}

function setSittingState(sitting) {
  const next = Boolean(sitting);
  if (state.sitting !== next) {
    state.sitTransitionAt = performance.now() / 1000;
    state.sitTransitionTarget = next;
    for (const key of ['sitBlend', 'mixerSeatedBlend', 'mixerSitDrop', 'perchBlend', 'mixerPerchBlend']) {
      if (poseCur[key] === undefined) poseCur[key] = 0.0;
    }
  }
  state.sitting = next;
  if (!next) state.perched = false;
}

function sitTransitionAge(nowS) {
  return state.sitTransitionAt < 0 ? Infinity : Math.max(0.0, nowS - state.sitTransitionAt);
}

function sitTransitionLead(nowS) {
  const age = sitTransitionAge(nowS);
  if (age > 0.55) return 0.0;
  // Both lowering into a seat and rising from it begin with a small forward weight transfer.
  return (1.0 - smoothstep(0.03, 0.30, age)) * 0.050;
}

function sitTransitionBounce(nowS) {
  const age = sitTransitionAge(nowS);
  if (age > 1.8) return 0.0;
  const direction = state.sitTransitionTarget ? -1.0 : 1.0;
  return direction * Math.exp(-age * 3.6) * Math.sin(age * 11.5) * 0.020;
}

const _fingerQ = new THREE.Quaternion();

function stepFingerArticulation(fingers, nowS, sp, poseMode, wHappy, actInfo, dt = 0.0, snapPose = false) {
  if (!fingers) return;
  const stepSide = (list, sideSign) => {
    if (!list || !list.length) return;
    let baseCurl = 0.28;
    let thumbCurl = 0.16;
    let spreadGain = 1.0;

    if (poseMode === 'open' || (actInfo && (actInfo.name === 'wave' || actInfo.name === 'present'))) {
      baseCurl = 0.04;
      thumbCurl = 0.03;
      spreadGain = 0.3;
    } else if (poseMode === 'think') {
      baseCurl = 0.58;
      thumbCurl = 0.28;
    } else if (poseMode === 'thumbs') {
      baseCurl = 0.76;
      thumbCurl = -0.12;
      spreadGain = 0.45;
    } else if (poseMode === 'sit') {
      baseCurl = 0.36;
      thumbCurl = 0.20;
    } else if (poseMode === 'celebrate' || (actInfo && actInfo.name === 'celebrate')) {
      baseCurl = 0.16 + 0.16 * Math.abs(Math.sin(nowS * 6.5));
      thumbCurl = 0.12;
    } else if (sp > 0.08) {
      const gesturePulse = Math.sin(nowS * 3.4 + (sideSign > 0 ? 0.8 : 0.0)) * 0.5 + 0.5;
      baseCurl = 0.14 + gesturePulse * 0.28;
      thumbCurl = 0.10 + gesturePulse * 0.12;
    } else if (wHappy > 0.35) {
      baseCurl = 0.18;
      thumbCurl = 0.12;
    }

    const breathTap = Math.sin(nowS * 1.45 + (sideSign > 0 ? 0.5 : 0.0)) * 0.025;
    for (const f of list) {
      const dMul = f.digit === 'thumb'
        ? 0.65
        : (f.digit === 'index' ? 0.80 : (f.digit === 'middle' ? 0.96 : (f.digit === 'ring' ? 1.12 : 1.24)));
      const phMul = f.phalanx === 1 ? 0.95 : (f.phalanx === 2 ? 1.12 : 0.88);
      const rawAngle = (f.digit === 'thumb' ? thumbCurl : baseCurl * dMul * spreadGain + breathTap) * phMul;
      const targetAngle = THREE.MathUtils.clamp(rawAngle, -0.08, 1.18);
      const side = sideSign > 0 ? 'L' : 'R';
      const angle = smoothPoseVal(
        `finger:${side}:${f.digit}:${f.phalanx}`,
        targetAngle,
        dt,
        13.0,
        snapPose,
      );
      _fingerQ.setFromAxisAngle(f.localBendAxis, angle);
      f.node.quaternion.copy(f.baseQuat).multiply(_fingerQ);
    }
  };
  stepSide(fingers.L, 1);
  stepSide(fingers.R, -1);
}

function seatedLegMotion(nowS) {
  // A loose shared pendulum arc with a soft side-to-side lag and slowly changing activity, not mirrored metronome kicks.
  const phaseL = nowS * 1.42 + 0.38;
  const phaseR = nowS * 1.34 + 0.95;
  const gateL = 0.22 + 0.78 * (0.5 + 0.5 * Math.sin(nowS * 0.34 + 0.65));
  const gateR = 0.28 + 0.72 * (0.5 + 0.5 * Math.sin(nowS * 0.29 + 2.05));
  return {
    swingL: gateL * (0.13 * Math.sin(phaseL) + 0.024 * Math.sin(phaseL * 2.05 + 0.35)),
    swingR: gateR * (0.11 * Math.sin(phaseR) + 0.019 * Math.sin(phaseR * 1.92 + 0.75)),
    footL: gateL * (0.065 * Math.sin(phaseL - 0.48) + 0.012 * Math.sin(phaseL * 2.05 - 0.35)),
    footR: gateR * (0.056 * Math.sin(phaseR - 0.43) + 0.010 * Math.sin(phaseR * 1.92 + 0.18)),
  };
}

function stepMixerSeatedLegs(bones, nowS, dt, proceduralSeat = false) {
  if (!bones) return { sitBlend: 0.0, perchBlend: 0.0, seatSway: 0.0, proceduralSeat: false };
  const transitionDt = Math.min(Math.max(0.0, dt), 0.08);
  const sitBlend = smoothPoseVal('mixerSeatedBlend', state.sitting ? 1.0 : 0.0, transitionDt, state.sitting ? 4.6 : 6.0, false);
  const perchBlend = smoothPoseVal('mixerPerchBlend', (state.sitting && state.perched) ? 1.0 : 0.0, transitionDt, 4.0, false);
  const seatSway = Math.sin(nowS * 0.47 + 0.55) * 0.011 * sitBlend;
  if (sitBlend <= 0.001) return { sitBlend, perchBlend, seatSway, proceduralSeat: Boolean(proceduralSeat) };

  const leg = seatedLegMotion(nowS);
  // Models with an animation mixer but no sitting clip still need a real seated
  // base pose; additive joint bends layer over their current idle/walk skeleton.
  if (proceduralSeat) {
    const thighAngle = -(1.02 - 0.18 * perchBlend) * sitBlend;
    const shinAngle = (1.20 - 0.20 * perchBlend) * sitBlend;
    if (bones.hips) setMixerAdditiveDelta(bones.hips, -0.055 * sitBlend, 0, 0);
    // A slight mirrored inward turn keeps the knees closer together, while
    // independent side sway prevents the pose from looking rigid or crossed.
    if (bones.thighL) setMixerAdditiveDelta(bones.thighL, thighAngle, 0.045 * sitBlend, 0.018 * sitBlend);
    if (bones.thighR) setMixerAdditiveDelta(bones.thighR, thighAngle, -0.045 * sitBlend, -0.018 * sitBlend);
    if (bones.shinL) setMixerAdditiveDelta(bones.shinL, shinAngle, 0, 0);
    if (bones.shinR) setMixerAdditiveDelta(bones.shinR, shinAngle, 0, 0);
    if (bones.footL) setMixerAdditiveDelta(bones.footL, 0.10 * sitBlend, 0, 0);
    if (bones.footR) setMixerAdditiveDelta(bones.footR, 0.10 * sitBlend, 0, 0);
  }
  // Ordinary seated idles keep a restrained foot fidget; perching lets the lower legs swing more freely.
  const legActivity = sitBlend * (0.28 + 0.72 * perchBlend);
  if (bones.hips) setMixerAdditiveDelta(
    bones.hips,
    (leg.swingL + leg.swingR) * 0.035 * legActivity,
    Math.sin(nowS * 0.39) * 0.008 * sitBlend,
    seatSway,
  );
  if (bones.thighL) setMixerAdditiveDelta(bones.thighL, -leg.swingL * 0.12 * legActivity, 0, 0);
  if (bones.shinL) setMixerAdditiveDelta(bones.shinL, leg.swingL * legActivity, 0, 0);
  if (bones.footL) setMixerAdditiveDelta(bones.footL, leg.footL * legActivity, 0, 0);
  if (bones.toeL) setMixerAdditiveDelta(bones.toeL, leg.footL * 0.28 * legActivity, 0, 0);

  if (bones.thighR) setMixerAdditiveDelta(bones.thighR, -leg.swingR * 0.12 * legActivity, 0, 0);
  if (bones.shinR) setMixerAdditiveDelta(bones.shinR, leg.swingR * legActivity, 0, 0);
  if (bones.footR) setMixerAdditiveDelta(bones.footR, leg.footR * legActivity, 0, 0);
  if (bones.toeR) setMixerAdditiveDelta(bones.toeR, leg.footR * 0.28 * legActivity, 0, 0);
  return { sitBlend, perchBlend, seatSway, proceduralSeat: Boolean(proceduralSeat) };
}

function getMixerImpulseFallbacks(nodImpulse, shakeImpulse, actions = {}, currentRole = '') {
  const authoredNodActive = Boolean(actions.yes && currentRole === 'yes');
  const authoredShakeActive = Boolean(actions.no && currentRole === 'no');
  return {
    nod: authoredNodActive ? 0.0 : Math.sin(nodImpulse * Math.PI * 2.0) * nodImpulse * 0.15,
    shake: authoredShakeActive ? 0.0 : Math.sin(shakeImpulse * Math.PI * 4.0) * shakeImpulse * 0.30,
  };
}

function applyMixerGestureFallback(bones, actInfo, actions = {}, motionProfile = { gesture: 1.0 }) {
  const name = String((actInfo && actInfo.name) || '');
  const env = THREE.MathUtils.clamp(Number(actInfo && actInfo.env) || 0.0, 0.0, 1.0);
  const phase = THREE.MathUtils.clamp(Number(actInfo && actInfo.phase) || 0.0, 0.0, 1.0);
  const gesture = THREE.MathUtils.clamp(Number(motionProfile && motionProfile.gesture) || 1.0, 0.65, 1.25);
  const waveEnv = name === 'wave' && !actions.wave ? env : 0.0;
  const waveLift = waveEnv * Math.min(smoothstep(0.0, 0.22, phase), 1.0 - smoothstep(0.76, 1.0, phase));
  const waveSwing = smoothstep(0.18, 0.30, phase) * (1.0 - smoothstep(0.72, 0.84, phase));
  const waveWrist = Math.sin((phase - 0.22) * Math.PI * 5.2 - 0.55) * waveSwing;
  const stretchEnv = name === 'stretch' && !actions.stretch ? env : 0.0;
  const stretchLift = stretchEnv * Math.min(smoothstep(0.0, 0.22, phase), 1.0 - smoothstep(0.82, 1.0, phase));
  const thumbsEnv = name === 'thumbs' && !actions.thumbs ? env : 0.0;
  const thumbsLift = thumbsEnv * Math.min(smoothstep(0.0, 0.18, phase), 1.0 - smoothstep(0.82, 1.0, phase));
  const crouchEnv = name === 'crouch' && !actions.crouch ? env : 0.0;
  const crouchLift = crouchEnv * Math.min(smoothstep(0.0, 0.20, phase), 1.0 - smoothstep(0.80, 1.0, phase));

  if (bones && waveLift > 0.005) {
    if (bones.armR) setMixerAdditiveDelta(bones.armR, -0.58 * waveLift * gesture, 0.14 * waveLift, -0.98 * waveLift * gesture);
    if (bones.foreR) setMixerAdditiveDelta(bones.foreR, -(1.28 + 0.24 * waveWrist) * waveLift * gesture, 0, 0);
    if (bones.handR) setMixerAdditiveDelta(bones.handR, 0, waveWrist * 0.36 * waveLift, 0);
    if (bones.armL) setMixerAdditiveDelta(bones.armL, 0.025 * waveLift, 0, -0.03 * waveLift);
  }
  if (bones && stretchLift > 0.005) {
    if (bones.armL) setMixerAdditiveDelta(bones.armL, -0.45 * stretchLift * gesture, 0, -1.05 * stretchLift * gesture);
    if (bones.armR) setMixerAdditiveDelta(bones.armR, -0.45 * stretchLift * gesture, 0, 1.05 * stretchLift * gesture);
    if (bones.foreL) setMixerAdditiveDelta(bones.foreL, -0.34 * stretchLift * gesture, 0, 0);
    if (bones.foreR) setMixerAdditiveDelta(bones.foreR, -0.34 * stretchLift * gesture, 0, 0);
  }
  if (bones && thumbsLift > 0.005) {
    if (bones.armR) setMixerAdditiveDelta(bones.armR, -0.34 * thumbsLift * gesture, 0.08 * thumbsLift, -0.62 * thumbsLift * gesture);
    if (bones.foreR) setMixerAdditiveDelta(bones.foreR, -0.96 * thumbsLift * gesture, 0, 0);
    if (bones.handR) setMixerAdditiveDelta(bones.handR, 0.12 * thumbsLift, 0, 0);
  }
  if (bones && crouchLift > 0.005) {
    if (bones.hips) setMixerAdditiveDelta(bones.hips, 0.18 * crouchLift, 0, 0);
    if (bones.thighL) setMixerAdditiveDelta(bones.thighL, -0.42 * crouchLift * gesture, 0, 0.025 * crouchLift);
    if (bones.thighR) setMixerAdditiveDelta(bones.thighR, -0.42 * crouchLift * gesture, 0, -0.025 * crouchLift);
    if (bones.shinL) setMixerAdditiveDelta(bones.shinL, 0.66 * crouchLift * gesture, 0, 0);
    if (bones.shinR) setMixerAdditiveDelta(bones.shinR, 0.66 * crouchLift * gesture, 0, 0);
    if (bones.spine) setMixerAdditiveDelta(bones.spine, -0.10 * crouchLift, 0, 0);
  }
  return { waveLift, waveSwing, stretchLift, thumbsLift, crouchLift };
}

function stepHumanoidBones(bones, fingers, nowS, dt, snapPose, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo = { name: '', env: 0, phase: 0 }) {
  if (!bones) return;
  const isThink = state.aiState === 'thinking';
  const isListen = state.aiState === 'listening';
  const isActing = state.aiState === 'acting';
  const isConfirm = state.aiState === 'waiting_confirm';
  const wHappy = state.emoWeights.happy || 0;
  const wCurious = state.emoWeights.curious || 0;
  const wFocused = state.emoWeights.focused || 0;
  const wAlert = state.emoWeights.alert || 0;
  const sp = state.speaking ? Math.max(0.22, state.speakLevel) : 0.0;
  const motionStyle = getModelMotionProfile(modelArchetype);
  const nodTap = Math.sin(state.nodImpulse * Math.PI) * state.nodImpulse;
  const walkAmt = Math.min(1.0, state.moveSpeed);
  const walkPhase = state.walkCycle;

  let rawSitTarget = state.sitting ? 1.0 : 0.0;
  if (actInfo.name === 'sit' && actInfo.env > 0.01) {
    rawSitTarget = Math.max(rawSitTarget, actInfo.env);
  }
  const sitTransitionDt = Math.min(Math.max(0.0, dt), 0.08);
  const sitBlend = smoothPoseVal('sitBlend', rawSitTarget, sitTransitionDt, rawSitTarget > 0.001 ? 4.6 : 6.0, false);
  const perchBlend = smoothPoseVal('perchBlend', (state.perched && state.sitting) ? 1.0 : 0.0, sitTransitionDt, 3.8, false);
  const sitSettle = sitTransitionBounce(nowS);
  const sitLead = sitTransitionLead(nowS);
  const seatSway = Math.sin(nowS * 0.47 + 0.55) * 0.010 * sitBlend;
  const seatYaw = Math.sin(nowS * 0.39 + 0.2) * 0.012 * sitBlend;
  const seatRoll = Math.sin(nowS * 0.41 + 0.95) * 0.009 * sitBlend;
  const legMotion = seatedLegMotion(nowS);
  const legActivity = sitBlend * (0.28 + 0.72 * perchBlend);
  const crouchBlend = smoothPoseVal(
    'crouchBlend',
    actInfo.name === 'crouch' ? actInfo.env : 0.0,
    dt,
    6.5,
    snapPose,
  );
  const standFactor = Math.max(0.0, 1.0 - Math.max(sitBlend, crouchBlend));
  const walkEff = walkAmt * standFactor;
  const wavePhase = actInfo.name === 'wave' ? THREE.MathUtils.clamp(actInfo.phase, 0.0, 1.0) : 0.0;
  const waveAnticipation = actInfo.name === 'wave'
    ? Math.sin(Math.PI * Math.min(1.0, wavePhase / 0.24)) * (1.0 - smoothstep(0.20, 0.32, wavePhase))
    : 0.0;
  const waveFollowThrough = actInfo.name === 'wave'
    ? smoothstep(0.70, 0.84, wavePhase) * (1.0 - smoothstep(0.96, 1.0, wavePhase))
    : 0.0;
  const waveCounterSway = -waveAnticipation * 0.022
    + waveFollowThrough * Math.sin((wavePhase - 0.70) * Math.PI * 3.0) * 0.012;

  const poseWaveA = Math.max(0, Math.sin(nowS * 0.36));
  const poseWaveB = Math.max(0, -Math.sin(nowS * 0.36));
  const habitShiftTarget = state.idlePoseVariant === 1 ? -0.022 : (state.idlePoseVariant === 2 ? 0.022 : 0.0);
  const habitTiltTarget = state.idlePoseVariant === 3 ? 0.048 : (state.idlePoseVariant === 1 ? -0.035 : 0.0);
  const habitShift = smoothPoseVal('habitShift', habitShiftTarget * standFactor, dt, 2.2, snapPose);
  const habitRoll = smoothPoseVal('habitRoll', habitTiltTarget, dt, 2.4, snapPose);
  const tapBounce = Math.sin((state.tapImpulse || 0) * Math.PI) * (state.tapImpulse || 0) * 0.032 * standFactor;
  const shiftPhase = nowS * (isActing ? 0.90 : 0.52) * motionStyle.idle;
  const weightShift = (Math.sin(shiftPhase) * 0.015 + Math.cos(nowS * 0.27 * motionStyle.idle) * 0.005) * standFactor
    + habitShift + walkEff * Math.cos(walkPhase) * 0.014 + waveCounterSway;
  const kneeBounce = (Math.abs(Math.sin(shiftPhase)) * 0.018
    + wHappy * Math.abs(Math.sin(nowS * 3.0)) * 0.026
    + (actInfo.name === 'celebrate' ? Math.abs(Math.sin(actInfo.phase * Math.PI * 2)) * 0.045 : 0)
    + (actInfo.name === 'dance' ? Math.abs(Math.sin(actInfo.phase * Math.PI * 4)) * 0.048 : 0)) * standFactor;

  // Двухфазная походка: мах (swing) vs опора (stance)
  const strideSinL = Math.sin(walkPhase);
  const strideSinR = Math.sin(walkPhase + Math.PI);
  const swingL = Math.max(0.0, strideSinL);
  const swingR = Math.max(0.0, strideSinR);
  const stanceL = Math.max(0.0, -strideSinL);
  const stanceR = Math.max(0.0, -strideSinR);

  const strideL = walkEff * strideSinL * 0.36;
  const strideR = walkEff * strideSinR * 0.36;
  const standKneeL = (0.04 + Math.max(0, Math.sin(shiftPhase)) * 0.045 + kneeBounce * 0.36) * standFactor
    + walkEff * (swingL * 0.68 + stanceL * 0.14);
  const standKneeR = (0.04 + Math.max(0, -Math.sin(shiftPhase)) * 0.045 + kneeBounce * 0.36) * standFactor
    + walkEff * (swingR * 0.68 + stanceR * 0.14);

  const legDrop = sitBlend * 0.36 + crouchBlend * 0.28;
  const walkBounceY = walkEff * Math.abs(Math.sin(walkPhase)) * 0.022;
  if (bones.hips) {
    bones.hips.node.position.x = bones.hips.basePos.x + weightShift * (1.0 - walkEff * 0.35) + seatSway;
    bones.hips.node.position.y = bones.hips.basePos.y - kneeBounce * 0.07 + walkBounceY + tapBounce - legDrop + sitSettle;
    const hipsPitch = (isListen ? 0.022 : (isActing ? 0.032 : 0.0)) * standFactor
      + walkEff * 0.038 - sitBlend * 0.08 + crouchBlend * 0.18 + sitSettle * 0.36 - sitLead * 0.18
      + (actInfo.name === 'bow' ? actInfo.env * 0.22 : 0);
    const hipsYaw = Math.sin(shiftPhase) * 0.055 * standFactor + torsoTurnY * 0.28 + seatYaw
      + walkEff * strideSinL * 0.10 - waveCounterSway * 0.70
      + (actInfo.name === 'dance' ? actInfo.env * Math.sin(nowS * 6.0) * 0.12 : 0);
    const hipsRoll = Math.sin(shiftPhase) * 0.032 * standFactor + habitShift * 0.45 + walkEff * Math.cos(walkPhase) * 0.042
      + seatRoll + waveCounterSway * 0.45
      + (actInfo.name === 'dance' ? actInfo.env * Math.cos(nowS * 6.0) * 0.06 : 0);
    applyWorldPoseDelta(bones.hips, hipsPitch, hipsYaw, hipsRoll);
  }

  // Ноги с анатомическими пределами и смешением сидения/приседа/свешивания на окне
  const perchKickL = legMotion.swingL * legActivity;
  const perchKickR = legMotion.swingR * legActivity;
  const shinSitAngle = 1.42 - perchBlend * 0.38;
  const thighPitchL = THREE.MathUtils.clamp(
    -standKneeL * 0.48 - strideL - sitBlend * 1.32 - crouchBlend * 1.18 - perchKickL * 0.12,
    -1.75,
    0.45,
  );
  const shinPitchL = THREE.MathUtils.clamp(standKneeL + sitBlend * shinSitAngle + crouchBlend * 1.65 + perchKickL, 0.02, 2.05);
  const footPitchL = THREE.MathUtils.clamp(
    -standKneeL * 0.40 + strideL * 0.36 - swingL * walkEff * 0.14 + sitBlend * 0.12 + perchBlend * 0.18
      + (legMotion.footL * legActivity + perchKickL * 0.35) - crouchBlend * 0.42,
    -0.65,
    0.65,
  );

  const thighPitchR = THREE.MathUtils.clamp(
    -standKneeR * 0.48 - strideR - sitBlend * 1.32 - crouchBlend * 1.18 - perchKickR * 0.12,
    -1.75,
    0.45,
  );
  const shinPitchR = THREE.MathUtils.clamp(standKneeR + sitBlend * shinSitAngle + crouchBlend * 1.65 + perchKickR, 0.02, 2.05);
  const footPitchR = THREE.MathUtils.clamp(
    -standKneeR * 0.40 + strideR * 0.36 - swingR * walkEff * 0.14 + sitBlend * 0.12 + perchBlend * 0.18
      + (legMotion.footR * legActivity + perchKickR * 0.35) - crouchBlend * 0.42,
    -0.65,
    0.65,
  );

  // Keep knees gently aligned inward while seated; avoid the wide-legged default pose.
  if (bones.thighL) applyWorldPoseDelta(bones.thighL, thighPitchL, 0.035 + sitBlend * 0.06, 0.022 + sitBlend * 0.025);
  if (bones.shinL) applyWorldPoseDelta(bones.shinL, shinPitchL, 0, 0);
  if (bones.footL) applyWorldPoseDelta(bones.footL, footPitchL, 0, 0);
  if (bones.toeL) applyWorldPoseDelta(bones.toeL, walkEff * stanceL * 0.36 + legMotion.footL * legActivity * 0.22, 0, 0);

  if (bones.thighR) applyWorldPoseDelta(bones.thighR, thighPitchR, -0.035 - sitBlend * 0.06, -0.022 - sitBlend * 0.025);
  if (bones.shinR) applyWorldPoseDelta(bones.shinR, shinPitchR, 0, 0);
  if (bones.footR) applyWorldPoseDelta(bones.footR, footPitchR, 0, 0);
  if (bones.toeR) applyWorldPoseDelta(bones.toeR, walkEff * stanceR * 0.36 + legMotion.footR * legActivity * 0.22, 0, 0);

  const bowPitch = actInfo.name === 'bow' ? actInfo.env * 0.48 : 0.0;
  const leanFwd = (isListen ? 0.06 : (isActing ? 0.045 : (isThink ? -0.022 : 0.0)))
    + wFocused * 0.055 - wAlert * 0.045 + sp * 0.025 + walkEff * 0.052 + bowPitch
    + crouchBlend * 0.18 - sitBlend * 0.04 + sitLead * 0.90
    - waveAnticipation * 0.010 + waveFollowThrough * 0.006;
  const lookAroundYaw = actInfo.name === 'look_around' ? actInfo.env * Math.sin(actInfo.phase * Math.PI * 2.0) * 0.24 : 0.0;

  if (bones.spine) {
    applyWorldPoseDelta(
      bones.spine,
      THREE.MathUtils.clamp(breathCycle * 0.024 + leanFwd * 0.52 - (actInfo.name === 'stretch' ? actInfo.env * 0.14 : 0)
        + waveCounterSway * 0.22 - sitSettle * 0.24 + seatSway * 0.18, -0.35, 0.65),
      torsoTurnY * 0.38 - Math.sin(shiftPhase) * 0.04 * standFactor - walkEff * strideSinL * 0.08
        + lookAroundYaw * 0.45 + seatYaw * 0.24,
      torsoTiltZ * 0.45 - Math.sin(shiftPhase) * 0.026 * standFactor + (poseWaveA - poseWaveB) * 0.025
        + seatRoll * 0.42,
    );
  }
  if (bones.chest) {
    applyWorldPoseDelta(
      bones.chest,
      THREE.MathUtils.clamp(breathCycle * 0.036 + leanFwd * 0.48 - (actInfo.name === 'stretch' ? actInfo.env * 0.12 : 0)
        + wHappy * 0.03 * Math.sin(nowS * 2.8) + waveCounterSway * 0.32 - sitSettle * 0.34 + seatSway * 0.14, -0.35, 0.65),
      torsoTurnY * 0.45 + (sp > 0 ? Math.sin(nowS * 1.9) * 0.055 * sp : Math.sin(nowS * 0.42) * 0.03)
        - walkEff * strideSinL * 0.06 + lookAroundYaw * 0.55 + seatYaw * 0.18,
      torsoTiltZ * 0.55 + wCurious * 0.065 + wHappy * Math.sin(nowS * 2.2) * 0.04
        + seatRoll * 0.26,
    );
  }

  const breathArm = breathCycle * 0.04 * motionStyle.breath;
  let armLFwd = 0.08 + breathArm * 0.35 + Math.sin(nowS * 0.85) * 0.04 + poseWaveA * 0.08 - strideL * 0.64;
  let armLOut = 0.05 + breathArm * 0.35 + poseWaveA * 0.05;
  let armLYaw = 0.10 + poseWaveA * 0.08;
  let foreLFlex = 0.32 + Math.sin(nowS * 0.88 - 0.5) * 0.06 + poseWaveA * 0.22 + Math.max(0, -strideL) * 0.24;
  let handLWave = Math.sin(nowS * 1.05 - 1.0) * 0.09;

  let armRFwd = 0.08 + breathArm * 0.35 + Math.cos(nowS * 0.78 + 0.6) * 0.04 + poseWaveB * 0.08 - strideR * 0.64;
  let armROut = 0.05 + breathArm * 0.35 + poseWaveB * 0.05;
  let armRYaw = 0.10 + poseWaveB * 0.08;
  let foreRFlex = 0.34 + Math.cos(nowS * 0.82 - 0.5) * 0.06 + poseWaveB * 0.22 + Math.max(0, -strideR) * 0.24;
  let handRWave = Math.cos(nowS * 1.0 - 1.0) * 0.09;

  let fingerMode = 'idle';

  if (sitBlend > 0.25 && sp <= 0.05 && actInfo.env <= 0.05) {
    // Руки естественно покоятся на коленях или опираются на край окна при сидении
    const pB = perchBlend;
    const armFTarget = 0.26 * (1 - pB) + (-0.06) * pB;
    const armOTarget = 0.04 * (1 - pB) + 0.20 * pB;
    const armYTarget = -0.20 * (1 - pB) + 0.04 * pB;
    const foreTarget = 0.86 * (1 - pB) + 0.28 * pB;
    armLFwd = armLFwd * (1 - sitBlend) + armFTarget * sitBlend;
    armLOut = armLOut * (1 - sitBlend) + armOTarget * sitBlend;
    armLYaw = armLYaw * (1 - sitBlend) + armYTarget * sitBlend;
    foreLFlex = foreLFlex * (1 - sitBlend) + foreTarget * sitBlend;
    armRFwd = armRFwd * (1 - sitBlend) + armFTarget * sitBlend;
    armROut = armROut * (1 - sitBlend) + armOTarget * sitBlend;
    armRYaw = armRYaw * (1 - sitBlend) + armYTarget * sitBlend;
    foreRFlex = foreRFlex * (1 - sitBlend) + foreTarget * sitBlend;
    fingerMode = pB > 0.4 ? 'open' : 'sit';
  }

  if (sp > 0.05) {
    // Плавная асимметричная жестикуляция при разговоре (правая рука ведёт акцент, левая естественно балансирует)
    const cadA = Math.sin(nowS * 2.15) * 0.5 + 0.5;
    const cadB = Math.sin(nowS * 1.45 + 0.85) * 0.5 + 0.5;
    const phrasePulse = Math.max(0.0, Math.sin(nowS * 0.92 + 0.3)) * 0.55 + 0.45;
    const conversationalGain = motionStyle.gesture;
    armRFwd += sp * conversationalGain * (0.24 + 0.18 * cadA * phrasePulse);
    armROut += sp * conversationalGain * (0.14 + 0.09 * Math.sin(nowS * 1.75));
    armRYaw -= sp * conversationalGain * (0.14 + 0.14 * Math.sin(nowS * 1.4));
    foreRFlex += sp * conversationalGain * (0.64 + 0.24 * Math.sin(nowS * 2.25 - 0.35) * phrasePulse);
    handRWave += sp * conversationalGain * (0.28 * Math.sin(nowS * 3.3 - 0.6));

    armLFwd += sp * conversationalGain * (0.14 + 0.12 * cadB);
    armLOut += sp * conversationalGain * (0.08 + 0.06 * Math.cos(nowS * 1.35));
    armLYaw += sp * conversationalGain * (0.10 * Math.cos(nowS * 1.55));
    foreLFlex += sp * conversationalGain * (0.46 + 0.18 * Math.sin(nowS * 1.85 + 0.9));
    handLWave += sp * conversationalGain * (0.20 * Math.cos(nowS * 2.9));
    fingerMode = 'speak';
  } else if (isThink || actInfo.name === 'think') {
    const tk = actInfo.name === 'think' ? Math.max(0.75, actInfo.env) : 1.0;
    armRFwd = 0.52 * tk + Math.sin(nowS * 0.85) * 0.03;
    armROut = -0.06 * tk;
    armRYaw = -0.34 * tk;
    foreRFlex = 1.42 * tk + Math.sin(nowS * 1.05 - 0.4) * 0.04;
    handRWave = 0.22;
    armLFwd = 0.26; armLOut = -0.04; armLYaw = -0.38; foreLFlex = 0.92; handLWave = -0.08;
    fingerMode = 'think';
  } else if (isListen) {
    armLFwd = 0.14 + breathArm * 0.3; armRFwd = 0.14 + breathArm * 0.3;
    armLYaw = -0.14; armRYaw = -0.14; foreLFlex = 0.48; foreRFlex = 0.48;
  } else if (isActing || isConfirm) {
    armLFwd = 0.28 + Math.sin(nowS * 2.0) * 0.07; armRFwd = 0.28 + Math.cos(nowS * 2.0) * 0.07;
    armLOut = 0.12; armROut = 0.12;
    foreLFlex = 0.72 + Math.sin(nowS * 2.2 - 0.3) * 0.10; foreRFlex = 0.72 + Math.cos(nowS * 2.2 - 0.3) * 0.10;
  } else if (wHappy > 0.25) {
    armLFwd += wHappy * 0.14; armLOut += wHappy * 0.16; armLYaw -= wHappy * 0.18;
    foreLFlex += wHappy * 0.68; handLWave += wHappy * 0.20 * Math.sin(nowS * 3.4);
    armRFwd += wHappy * (0.28 + 0.08 * Math.sin(nowS * 3.0)); armROut += wHappy * 0.24; armRYaw -= wHappy * 0.15;
    foreRFlex += wHappy * (0.86 + 0.12 * Math.sin(nowS * 3.0 - 0.4)); handRWave += wHappy * 0.28 * Math.sin(nowS * 4.2);
  } else if (wCurious > 0.25) {
    armRFwd += wCurious * 0.36; armRYaw -= wCurious * 0.26; foreRFlex += wCurious * 0.98; handRWave += wCurious * 0.22;
    armLFwd += wCurious * 0.10; foreLFlex += wCurious * 0.35;
  } else if (wFocused > 0.25) {
    armLFwd += wFocused * 0.20; armRFwd += wFocused * 0.20; armLYaw -= wFocused * 0.24; armRYaw -= wFocused * 0.24;
    foreLFlex += wFocused * 0.72; foreRFlex += wFocused * 0.72;
  } else if (wAlert > 0.25) {
    armLFwd += wAlert * 0.24; armRFwd += wAlert * 0.24; armLOut += wAlert * 0.18; armROut += wAlert * 0.18;
    foreLFlex += wAlert * 0.85; foreRFlex += wAlert * 0.85;
  }

  if (actInfo.env > 0.01) {
    const e = actInfo.env;
    const t = actInfo.phase;
    if (actInfo.name === 'wave') {
      // 3-фазный мах: поднятие -> координированный мах предплечьем и запястьем -> плавное опускание
      const liftEnv = Math.min(smoothstep(0.0, 0.22, t), 1.0 - smoothstep(0.76, 1.0, t));
      const swingGate = smoothstep(0.18, 0.30, t) * (1.0 - smoothstep(0.72, 0.84, t));
      const osc = Math.sin((t - 0.22) * Math.PI * 5.2);
      const oscLag = Math.sin((t - 0.22) * Math.PI * 5.2 - 0.55);
      armRFwd = armRFwd * (1 - liftEnv) + 0.58 * liftEnv;
      armROut = armROut * (1 - liftEnv) + (0.98 + 0.08 * osc * swingGate) * liftEnv;
      armRYaw = armRYaw * (1 - liftEnv) + 0.14 * liftEnv;
      foreRFlex = foreRFlex * (1 - liftEnv) + (1.28 + 0.24 * osc * swingGate) * liftEnv;
      handRWave = (0.14 + 0.36 * oscLag * swingGate) * liftEnv;
      fingerMode = 'open';
    } else if (actInfo.name === 'thumbs') {
      // Make a readable fist while extending the thumb, including on raw VRM rigs.
      armRFwd = armRFwd * (1.0 - e) + 0.40 * e;
      armROut = armROut * (1.0 - e) + 0.30 * e;
      armRYaw = armRYaw * (1.0 - e) - 0.24 * e;
      foreRFlex = foreRFlex * (1.0 - e) + 0.92 * e;
      handRWave = handRWave * (1.0 - e) - 0.36 * e;
      fingerMode = 'thumbs';
    } else if (actInfo.name === 'celebrate') {
      armLFwd = 0.42 * e; armRFwd = 0.42 * e; armLOut = 1.25 * e; armROut = 1.25 * e;
      foreLFlex = (0.62 + 0.24 * Math.sin(nowS * 8.5)) * e;
      foreRFlex = (0.62 + 0.24 * Math.cos(nowS * 8.5)) * e;
      fingerMode = 'celebrate';
    } else if (actInfo.name === 'stretch') {
      armLFwd = 0.45 * e; armRFwd = 0.45 * e; armLOut = 1.05 * e; armROut = 1.05 * e;
      foreLFlex = 0.34; foreRFlex = 0.34;
      fingerMode = 'open';
    } else if (actInfo.name === 'bow') {
      armRFwd = 0.46 * e; armRYaw = -0.35 * e; foreRFlex = 1.18 * e;
      armLFwd = 0.14 * e; foreLFlex = 0.38 * e;
      fingerMode = 'open';
    } else if (actInfo.name === 'present') {
      armRFwd = 0.52 * e; armROut = 0.42 * e; armRYaw = 0.22 * e;
      foreRFlex = 0.56 * e; handRWave = 0.22 * e;
      fingerMode = 'open';
    } else if (actInfo.name === 'dance') {
      const beat = Math.sin(t * Math.PI * 4.0);
      armLFwd = 0.32 + 0.28 * beat * e;
      armRFwd = 0.32 - 0.28 * beat * e;
      armLOut = 0.42 * e + Math.abs(beat) * 0.25 * e;
      armROut = 0.42 * e + Math.abs(beat) * 0.25 * e;
      foreLFlex = 0.85 + 0.35 * beat * e;
      foreRFlex = 0.85 - 0.35 * beat * e;
      fingerMode = 'celebrate';
    } else if (actInfo.name === 'look_around') {
      armRFwd = 0.24 * e; foreRFlex = 0.72 * e;
    }
  }

  if (nodTap > 0.02) {
    armRFwd += nodTap * 0.22; armROut += nodTap * 0.14; foreRFlex += nodTap * 0.45;
  }

  // Анатомические ограничения суставов + плавное сглаживание по dt
  const clampArm = (fwd, out, yaw, fore, hand) => [
    THREE.MathUtils.clamp(fwd, -0.55, 2.35),
    THREE.MathUtils.clamp(out, -0.22, 2.15),
    THREE.MathUtils.clamp(yaw, -0.95, 0.95),
    THREE.MathUtils.clamp(fore, 0.08, 2.42),
    THREE.MathUtils.clamp(hand, -0.75, 0.75),
  ];
  const [cLFwd, cLOut, cLYaw, cLFore, cLHand] = clampArm(armLFwd, armLOut, armLYaw, foreLFlex, handLWave);
  const [cRFwd, cROut, cRYaw, cRFore, cRHand] = clampArm(armRFwd, armROut, armRYaw, foreRFlex, handRWave);

  const sLFwd = smoothPoseVal('armLFwd', cLFwd, dt, 8.8, snapPose);
  const sLOut = smoothPoseVal('armLOut', cLOut, dt, 8.8, snapPose);
  const sLYaw = smoothPoseVal('armLYaw', cLYaw, dt, 8.8, snapPose);
  const sLFore = smoothPoseVal('foreLFlex', cLFore, dt, 10.2, snapPose);
  const sLHand = smoothPoseVal('handLWave', cLHand, dt, 11.5, snapPose);

  const sRFwd = smoothPoseVal('armRFwd', cRFwd, dt, 8.8, snapPose);
  const sROut = smoothPoseVal('armROut', cROut, dt, 8.8, snapPose);
  const sRYaw = smoothPoseVal('armRYaw', cRYaw, dt, 8.8, snapPose);
  const sRFore = smoothPoseVal('foreRFlex', cRFore, dt, 10.2, snapPose);
  const sRHand = smoothPoseVal('handRWave', cRHand, dt, 11.5, snapPose);

  // Сопряжённая ключица реагирует на подъём руки выше груди
  const shAutoL = Math.max(0.0, sLFwd - 0.35) * 0.14 + Math.max(0.0, sLOut - 0.30) * 0.18;
  const shAutoR = Math.max(0.0, sRFwd - 0.35) * 0.14 + Math.max(0.0, sROut - 0.30) * 0.18;
  const shLiftL = breathCycle * 0.024 + sp * 0.025 + wHappy * 0.035 + wAlert * 0.055 + shAutoL;
  const shLiftR = breathCycle * 0.024 + sp * 0.032 + wHappy * 0.045 + wAlert * 0.055 + shAutoR;
  if (bones.shoulderL) applyWorldPoseDelta(bones.shoulderL, -sLFwd * 0.08, 0, shLiftL);
  if (bones.shoulderR) applyWorldPoseDelta(bones.shoulderR, -sRFwd * 0.08, 0, -shLiftR);

  if (bones.armL) applyWorldPoseDelta(bones.armL, -sLFwd, sLYaw, sLOut);
  if (bones.foreL) applyWorldPoseDelta(bones.foreL, -sLFore, 0.10, -0.05);
  if (bones.handL) applyWorldPoseDelta(bones.handL, -sLHand * 0.35, sLHand * 0.55, sLHand);

  if (bones.armR) applyWorldPoseDelta(bones.armR, -sRFwd, -sRYaw, -sROut);
  if (bones.foreR) applyWorldPoseDelta(bones.foreR, -sRFore, -0.10, 0.05);
  if (bones.handR) applyWorldPoseDelta(bones.handR, -sRHand * 0.35, -sRHand * 0.55, -sRHand);

  stepFingerArticulation(fingers, nowS, sp, fingerMode, wHappy, actInfo, dt, snapPose);

  const shakeWave = (actInfo.name === 'shake' ? actInfo.env * Math.sin(actInfo.phase * Math.PI * 4.0) * 0.34 : 0.0)
    + Math.sin(state.shakeImpulse * Math.PI * 4.0) * state.shakeImpulse * 0.30;
  const petRoll = state.petImpulse * Math.sin(nowS * 5.2) * 0.14;
  const tapNod = Math.sin((state.tapImpulse || 0) * Math.PI * 1.4) * (state.tapImpulse || 0) * 0.14;
  const hoverBlend = smoothPoseVal('hoverBlend', state.hovered ? 1.0 : 0.0, dt, 6.5, snapPose);
  const proBlend = smoothPoseVal('proactiveBlend', state.hasProactiveHint ? 1.0 : 0.0, dt, 4.5, snapPose);
  const moodP = getMoodProfile(state.mood);
  const hoverAttentive = hoverBlend * 0.036 + proBlend * (0.024 + Math.sin(nowS * 2.2) * 0.014);
  const sleepBob = state.sleeping ? (0.14 + Math.sin(nowS * 0.85) * 0.045) : 0.0;
  const tiredDroop = state.mood === 'tired' ? 0.045 : 0.0;

  const headPitch = swayX
    + (isThink ? -0.075 : (isListen ? 0.045 : 0.0))
    + wFocused * 0.05 - wAlert * 0.065
    - (actInfo.name === 'stretch' ? actInfo.env * 0.12 : 0)
    + bowPitch * 0.25 + tapNod + hoverAttentive + sleepBob + tiredDroop
    + sitSettle * 0.24 - sitLead * 0.14 + Math.sin(nowS * 0.47 + 1.2) * 0.004 * sitBlend
    - waveAnticipation * 0.010 + waveFollowThrough * 0.008;
  // swayY already contains pointer gaze; adding lookX again double-counted the
  // head turn (and VRM look-at already steers the eyes independently).
  const headYaw = swayY
    + (actInfo.name === 'look_around' ? actInfo.env * Math.sin(actInfo.phase * Math.PI * 2.0) * 0.36 : 0.0)
    + shakeWave;
  const headRoll = wCurious * 0.20 + habitRoll + moodP.headRoll
    + (isThink ? -0.07 + Math.sin(nowS * 0.77) * 0.024 : Math.sin(nowS * 0.59) * 0.032)
    + (wHappy * Math.sin(nowS * 2.5) * 0.06)
    + hoverBlend * 0.045 * Math.sin(nowS * 0.9)
    + proBlend * 0.075 * Math.sin(nowS * 1.4)
    + petRoll + shakeWave * 0.12 + waveCounterSway * 0.28 + seatRoll * 0.30;

  if (bones.neck) applyWorldPoseDelta(bones.neck, headPitch * 0.36, headYaw * 0.38, headRoll * 0.35);
  if (bones.head) applyWorldPoseDelta(bones.head, headPitch * 0.74, headYaw * 0.78, headRoll * 0.72);
}

function stepCreatureBehavior(cRig, arch, nowS, pointerActive, breathCycle, swayX, swayY, actInfo) {
  if (!cRig) return;
  const sp = state.speaking ? Math.max(0.22, state.speakLevel) : 0.0;
  const moodP = getMoodProfile(state.mood);
  const motionStyle = getModelMotionProfile(arch);
  const tapK = state.tapImpulse || 0;
  const proK = state.hasProactiveHint ? 1.0 : 0.0;
  const happyBoost = (1.0 + (state.emoWeights.happy || 0) * 1.4 + state.petImpulse * 2.2 + tapK * 1.6 + proK * 0.35)
    * (state.mood === 'cheerful' ? 1.18 : (state.mood === 'tired' ? 0.72 : 1.0));
  const walkAmt = Math.min(1.0, state.moveSpeed);
  const walkPhase = state.walkCycle;

  // Хвост (волна по цепочке костей)
  if (cRig.tailChain && cRig.tailChain.length) {
    const tailFreq = (2.6 * happyBoost + sp * 1.4 + (state.hovered ? 0.9 : 0.0)) * motionStyle.appendage;
    const tailAmp = (0.22 + (state.emoWeights.happy || 0) * 0.24 + state.petImpulse * 0.26 + tapK * 0.22
      + (state.hovered ? 0.08 : 0.0) + proK * 0.09) * motionStyle.appendage;
    cRig.tailChain.forEach((seg, idx) => {
      if (!seg) return;
      const phase = nowS * tailFreq - idx * 0.58;
      const falloff = 1.0 + idx * 0.18;
      applyWorldPoseDelta(
        seg,
        Math.sin(phase * 0.5) * 0.08 * falloff,
        Math.sin(phase) * tailAmp * falloff,
        Math.cos(phase) * 0.08 * falloff,
      );
    });
  }

  // Крылья (драконы, птицы, феи)
  const wingBaseFreq = (arch && arch.subtype === 'bird') ? 3.2 : 1.7;
  const wingFreq = (wingBaseFreq + walkAmt * 2.8 + (actInfo.name === 'celebrate' ? 2.6 : 0.0) + sp * 0.6 + tapK * 2.2)
    * (state.mood === 'tired' ? 0.78 : 1.0) * motionStyle.appendage;
  const wingAmp = (0.24 + walkAmt * 0.22 + (actInfo.name === 'celebrate' ? actInfo.env * 0.32 : 0.0) + tapK * 0.20 + proK * 0.06) * motionStyle.appendage;
  if (cRig.wingLChain && cRig.wingLChain.length) {
    cRig.wingLChain.forEach((seg, idx) => {
      if (!seg) return;
      const ph = nowS * wingFreq - idx * 0.42;
      applyWorldPoseDelta(seg, Math.cos(ph) * 0.06, 0, Math.sin(ph) * wingAmp * (1.0 + idx * 0.14));
    });
  }
  if (cRig.wingRChain && cRig.wingRChain.length) {
    cRig.wingRChain.forEach((seg, idx) => {
      if (!seg) return;
      const ph = nowS * wingFreq - idx * 0.42;
      applyWorldPoseDelta(seg, Math.cos(ph) * 0.06, 0, -Math.sin(ph) * wingAmp * (1.0 + idx * 0.14));
    });
  }

  // Ушки животных
  if (cRig.earL || cRig.earR) {
    const earTwitch = (state.aiState === 'listening' ? 0.14 : 0.05) + (state.emoWeights.curious || 0) * 0.18
      + sp * 0.08 + tapK * 0.16 + proK * 0.14 + (state.hovered ? 0.08 : 0.0);
    const twitchL = Math.max(0, Math.sin(nowS * 3.1)) * earTwitch;
    const twitchR = Math.max(0, Math.cos(nowS * 2.7)) * earTwitch;
    if (cRig.earL) applyWorldPoseDelta(cRig.earL, twitchL, 0, twitchL * 0.6);
    if (cRig.earR) applyWorldPoseDelta(cRig.earR, twitchR, 0, -twitchR * 0.6);
  }

  // Четвероногие лапы (диагональная рысь)
  const ql = cRig.quadLegs || {};
  if (ql.fl || ql.fr || ql.bl || ql.br) {
    const trot = walkAmt * 0.42;
    const sA = Math.sin(walkPhase) * trot;
    const sB = Math.sin(walkPhase + Math.PI) * trot;
    if (ql.fl) applyWorldPoseDelta(ql.fl, sA, 0, 0);
    if (ql.br) applyWorldPoseDelta(ql.br, sA, 0, 0);
    if (ql.fr) applyWorldPoseDelta(ql.fr, sB, 0, 0);
    if (ql.bl) applyWorldPoseDelta(ql.bl, sB, 0, 0);
  }

  // Голова/шея существ (если не управляются миксером или для доводки взгляда)
  const crShake = (actInfo.name === 'shake' ? actInfo.env * Math.sin(actInfo.phase * Math.PI * 4.0) * 0.34 : 0.0)
    + Math.sin(state.shakeImpulse * Math.PI * 4.0) * state.shakeImpulse * 0.30;
  if (!mixer && cRig.head) {
    const sitDrop = state.sitting ? 0.12 : 0.0;
    const sleepNodC = state.sleeping ? 0.16 : 0.0;
    const tapBobC = Math.sin(tapK * Math.PI) * tapK * 0.12;
    applyWorldPoseDelta(
      cRig.head,
      swayX * 0.85 + sitDrop + sleepNodC + tapBobC + (actInfo.name === 'bow' ? actInfo.env * 0.25 : 0),
      swayY * 0.90 + (pointerActive ? state.lookX * 0.18 : 0.0) + crShake,
      (state.emoWeights.curious || 0) * 0.20 + moodP.headRoll + proK * 0.08 * Math.sin(nowS * 1.4) + state.petImpulse * Math.sin(nowS * 5.0) * 0.14,
    );
  }
  if (!mixer && cRig.neck) {
    applyWorldPoseDelta(cRig.neck, swayX * 0.35 + breathCycle * 0.04, swayY * 0.35 + crShake * 0.35, 0);
  }

  // Специфика сфер, духов и предметов
  if (activeRoot && arch) {
    if (arch.archetype === 'sphere') {
      const hover = Math.sin(nowS * 1.9 * moodP.breathSpeed) * 0.038 + (state.speaking ? state.mouth * 0.022 : 0.0) + tapK * 0.035;
      const pulse = 1.0 + breathCycle * 0.022 + (state.speaking ? state.mouth * 0.045 : 0.0) + state.beatLevel * 0.055 + proK * 0.022 * Math.sin(nowS * 3.0);
      activeRoot.position.y = (cRig.basePos ? cRig.basePos.y : 0) + hover;
      if (cRig.baseScale) {
        activeRoot.scale.set(cRig.baseScale.x * pulse, cRig.baseScale.y * pulse, cRig.baseScale.z * pulse);
      }
      activeRoot.rotation.y = (state.baseRootRotY || 0) + state.orbitYaw + state.moveYaw + swayY * 1.15;
      activeRoot.rotation.x = THREE.MathUtils.clamp(swayX * 0.65 + state.orbitPitch * 0.45, -0.35, 0.35);
      activeRoot.rotation.z = Math.sin(nowS * 0.8) * 0.05 + moodP.headRoll * 0.5;
    } else if (arch.subtype === 'slime_spirit') {
      const squash = 1.0 + Math.sin(nowS * 3.2 * moodP.breathSpeed) * 0.045 + (state.speaking ? state.mouth * 0.06 : 0.0) + tapK * 0.09;
      const invSq = 1.0 / Math.sqrt(Math.max(0.7, squash));
      if (cRig.baseScale) {
        activeRoot.scale.set(cRig.baseScale.x * invSq, cRig.baseScale.y * squash, cRig.baseScale.z * invSq);
      }
    } else if (arch.archetype === 'object') {
      const hover = (arch.subtype === 'crystal_totem' ? Math.sin(nowS * 1.6) * 0.032 : Math.sin(nowS * 1.4) * 0.008)
        + (state.speaking ? state.mouth * 0.014 : 0.0) + tapK * 0.028;
      activeRoot.position.y = (cRig.basePos ? cRig.basePos.y : 0) + hover;
      activeRoot.rotation.y = (state.baseRootRotY || 0) + state.orbitYaw + state.moveYaw + swayY * 0.72;
      activeRoot.rotation.x = THREE.MathUtils.clamp(swayX * 0.32 + state.orbitPitch * 0.32, -0.18, 0.18);
    }
  }
}

function stepFaceExpression(nowS) {
  if (auroraRig) return;
  if (!faceRig && activeRoot) {
    const bonesMap = (vrmRig && vrmRig.bones) || (glbRig && glbRig.bones) || null;
    faceRig = buildFaceRig(activeRoot, currentVrm, bonesMap, modelArchetype);
  }
  if (!faceRig) return;

  const sp = state.speaking;
  const mouthOpen = sp ? Math.max(0.0, Math.min(1.0, state.mouth)) : 0.0;
  const moodP = getMoodProfile(state.mood);
  const wHappy = state.emoWeights.happy || 0;
  const wCurious = state.emoWeights.curious || 0;
  const wFocused = state.emoWeights.focused || 0;
  const wAlert = state.emoWeights.alert || 0;

  // Нормализованный несуммирующий микшер гласных (сумма строго <= 0.76 * mouthOpen, челюсть не вылезает за подбородок)
  let vAa = 0.0, vIh = 0.0, vOu = 0.0, vOh = 0.0, vEe = 0.0, vCons = 0.0;
  if (sp && mouthOpen > 0.02) {
    const cyc = (nowS * 5.8) % 5.0;
    const slotW = (idx) => {
      const dist = Math.min(Math.abs(cyc - idx), 5.0 - Math.abs(cyc - idx));
      return dist < 1.15 ? 0.5 * (1.0 + Math.cos((dist / 1.15) * Math.PI)) : 0.0;
    };
    const wWidth = Math.max(0.0, Math.min(1.0, state.mouthWidth || 0.5));
    let rA = slotW(0) + 0.35;
    let rI = slotW(1) * (0.45 + wWidth * 0.75);
    let rO = slotW(2) * (0.65 + (1.0 - wWidth) * 0.55);
    let rE = slotW(3) * (0.45 + wWidth * 0.65);
    let rU = slotW(4) * (0.40 + (1.0 - wWidth) * 0.60);
    const total = Math.max(1e-4, rA + rI + rO + rE + rU);
    const budget = Math.min(0.76, mouthOpen * 0.78);
    vAa = (rA / total) * budget;
    vIh = (rI / total) * budget;
    vOh = (rO / total) * budget;
    vEe = (rE / total) * budget;
    vOu = (rU / total) * budget;
    vCons = Math.min(0.28, mouthOpen * Math.max(0.0, Math.sin(nowS * 16.0)) * 0.32);
  }

  // При речи приглушаем эмоции вроде happy/relaxed (VRoid Fcl_ALL_Joy закрывает глаза и смещает рот!)
  const exprDuck = sp ? Math.max(0.10, 1.0 - mouthOpen * 0.88) : 1.0;
  const speechBrowAccent = sp ? Math.max(0.0, mouthOpen - 0.38) * 0.18 : 0.0;
  const proFriendly = state.hasProactiveHint ? (0.08 + 0.04 * Math.sin(nowS * 2.2)) : 0.0;

  const rawSmile = Math.max(
    wHappy * (EMOTION_MAP.happy.happy || 0.72),
    state.petImpulse * 0.65,
    (state.tapImpulse || 0) * 0.45,
    state.hovered ? 0.10 : 0.0,
    Math.min(0.08, moodP.smile),
    proFriendly,
  );
  const smileVal = Math.min(currentVrm ? 0.68 : 0.85, rawSmile * exprDuck);
  const surpVal = Math.min(0.78, Math.max(
    wCurious * 0.42,
    wAlert * 0.66,
    (state.tapImpulse || 0) * 0.18,
    speechBrowAccent * 0.50,
    (faceRig.mouthSource === 'expressive-fallback' && sp) ? mouthOpen * 0.30 : 0.0,
  ) * (sp ? 0.75 : 1.0));
  const relaxedVal = currentVrm
    ? Math.min(0.28, Math.max(wFocused * 0.24, state.petImpulse * 0.30) * exprDuck)
    : Math.min(0.50, Math.max(wFocused * 0.40, state.petImpulse * 0.48, state.mood === 'empathetic' ? 0.18 : 0.0) * exprDuck);
  const angryVal = (state.aiState === 'error' ? 0.52 : 0.0) * exprDuck;
  const sadVal = (state.sleeping ? 0.25 : (state.mood === 'tired' ? 0.12 : 0.0)) * exprDuck;

  const downLidBias = state.lookY < -0.20 ? Math.min(0.08, (-state.lookY - 0.20) * 0.12) : 0.0;
  const focusLidBias = wFocused * 0.06 + Math.min(0.05, moodP.lidBias) + (state.petImpulse > 0.25 ? state.petImpulse * 0.28 : 0.0);
  const effectiveBlink = state.sleeping
    ? Math.max(state.blink, 0.94)
    : Math.min(1.0, Math.max(state.blink, downLidBias + focusLidBias));

  const useVrmExprOnly = Boolean(currentVrm && currentVrm.expressionManager && faceRig.hasVrmMouth);
  if (currentVrm && currentVrm.expressionManager) {
    const em = currentVrm.expressionManager;
    for (const k of faceRig.vrmExpr.blink) em.setValue(k, effectiveBlink);
    for (const k of faceRig.vrmExpr.blinkL) em.setValue(k, effectiveBlink);
    for (const k of faceRig.vrmExpr.blinkR) em.setValue(k, effectiveBlink);
    for (const k of faceRig.vrmExpr.aa) em.setValue(k, vAa);
    for (const k of faceRig.vrmExpr.ih) em.setValue(k, vIh);
    for (const k of faceRig.vrmExpr.ou) em.setValue(k, vOu);
    for (const k of faceRig.vrmExpr.oh) em.setValue(k, vOh);
    for (const k of faceRig.vrmExpr.ee) em.setValue(k, vEe);
    for (const k of faceRig.vrmExpr.happy) em.setValue(k, smileVal);
    for (const k of faceRig.vrmExpr.surprised) em.setValue(k, surpVal);
    for (const k of faceRig.vrmExpr.relaxed) em.setValue(k, relaxedVal);
    for (const k of faceRig.vrmExpr.angry) em.setValue(k, angryVal);
    for (const k of faceRig.vrmExpr.sad) em.setValue(k, sadVal);
  }

  let hasMorphMouth = false;
  if (!useVrmExprOnly) {
    for (const mt of faceRig.morphGroups) {
      if (mt.mouthOpenIdx.length || mt.mouthWideIdx.length || mt.mouthRoundIdx.length) {
        hasMorphMouth = true;
      }
      for (const i of mt.mouthOpenIdx) mt.influences[i] = Math.min(0.85, vAa);
      for (const i of mt.mouthWideIdx) mt.influences[i] = Math.min(0.85, vIh + vEe * 0.55);
      for (const i of mt.mouthRoundIdx) mt.influences[i] = Math.min(0.85, vOu + vOh * 0.72);
      for (const i of mt.mouthConsIdx) mt.influences[i] = Math.min(0.55, vCons);
      for (const i of mt.blinkIdx) mt.influences[i] = effectiveBlink;
      for (const i of mt.blinkLIdx) mt.influences[i] = effectiveBlink;
      for (const i of mt.blinkRIdx) mt.influences[i] = effectiveBlink;
      for (const i of mt.eyeWideIdx) mt.influences[i] = Math.min(0.75, surpVal * 0.75);
      for (const i of mt.eyeSquintIdx) mt.influences[i] = Math.min(0.50, smileVal * 0.50);
      for (const i of mt.browUpIdx) mt.influences[i] = Math.min(0.75, surpVal * 0.65 + wCurious * 0.35 + moodP.browUp + speechBrowAccent);
      for (const i of mt.browDownIdx) mt.influences[i] = Math.min(0.65, wFocused * 0.45 + angryVal * 0.50 + moodP.browDown);
      for (const i of mt.smileIdx) mt.influences[i] = smileVal;
      for (const i of mt.frownIdx) mt.influences[i] = sadVal;
      for (const i of mt.cheekIdx) mt.influences[i] = smileVal * 0.40;
      for (const i of mt.surpriseIdx) mt.influences[i] = surpVal;
      for (const i of mt.angryIdx) mt.influences[i] = angryVal;
      for (const i of mt.sadIdx) mt.influences[i] = sadVal;
    }
  }

  // Дублируем виземы небольшой физической артикуляцией челюсти, если риг даёт такой контроллер.
  // Сама челюсть сильнее работает на открытых гласных; согласные оставляют рот почти закрытым.
  const jawVowelDrive = Math.max(
    mouthOpen * 0.48,
    Math.min(1.0, vAa * 1.18 + vOh * 0.78 + vOu * 0.58),
  );
  const jawOpenDrive = state.speaking ? jawVowelDrive : 0.0;
  const hasMorphArticulation = useVrmExprOnly || hasMorphMouth;
  const jawGain = hasMorphArticulation ? 0.14 : 0.30;
  const alertJaw = wAlert > 0.3 ? wAlert * 0.04 : 0.0;
  if (faceRig.jawBone) {
    const jawAngle = faceRig.jawOpenSign * Math.min(0.34, jawOpenDrive * jawGain + alertJaw);
    if (mixer) {
      // Сохраняем клиповую позу кости и добавляем челюсть поверх неё.
      setMixerAdditiveDelta(faceRig.jawBone, jawAngle, 0, 0);
    } else {
      applyWorldPoseDelta(faceRig.jawBone, jawAngle, 0, 0);
    }
  } else if (faceRig.jawMesh && faceRig.jawMesh.node) {
    const meshGain = hasMorphArticulation ? 0.08 : 0.24;
    faceRig.jawMesh.node.rotation.x = faceRig.jawMesh.baseRotX + jawOpenDrive * meshGain + alertJaw * 0.5;
  }
}

function stepLiveness(nowS, dt, elapsed = dt) {
  const snapPose = lastPoseNowS < 0.0 || Math.abs(nowS - lastPoseNowS) > 0.25;
  lastPoseNowS = nowS;
  const moodP = getMoodProfile(state.mood);
  const bDur = state.blinkDurationOverride || moodP.blinkDur || 0.13;

  if (state.sleeping) {
    state.blink = 1;
  } else if (nowS >= state.nextBlinkAt) {
    const ph = nowS - state.nextBlinkAt;
    if (ph < bDur) {
      state.blink = Math.sin((ph / bDur) * Math.PI);
    } else if (state.doubleBlinkPending && ph >= (bDur + 0.09) && ph < (bDur + 0.21)) {
      state.blink = Math.sin(((ph - (bDur + 0.09)) / 0.12) * Math.PI);
    } else if (!state.doubleBlinkPending || ph >= (bDur + 0.21)) {
      state.blink = 0.0;
      state.blinkDurationOverride = 0;
      // Event-level variation avoids a clockwork blink loop without introducing
      // per-frame randomness or disturbing expression transitions.
      const tired = state.mood === 'tired';
      state.doubleBlinkPending = Math.random() < (tired ? 0.10 : 0.18);
      const minGap = tired ? 2.1 : 2.6;
      const maxGap = tired ? 4.0 : 5.8;
      state.nextBlinkAt = nowS + minGap + Math.random() * (maxGap - minGap);
    } else {
      state.blink = 0.0;
    }
  } else {
    state.blink = Math.max(0.0, state.blink - dt * 11);
  }

  const emoBlend = dampingAlpha(dt, 8.5, snapPose);
  for (const key of ['neutral', 'happy', 'curious', 'focused', 'alert']) {
    const target = state.emotion === key ? 1.0 : 0.0;
    state.emoWeights[key] += (target - state.emoWeights[key]) * emoBlend;
  }

  if (state.aiState === 'idle' && !state.sleeping && !state.speaking && !state.sitting && nowS >= state.nextAutoActionAt && nowS >= state.actionUntil) {
    const roll = Math.random();
    if (state.hasProactiveHint) {
      state.nodImpulse = 0.78;
      state.nextAutoActionAt = nowS + 10.5 + Math.random() * 4.0;
    } else {
      if (roll < 0.35) {
        state.nodImpulse = 0.85;
      } else if (roll < 0.70) {
        state.actionName = 'stretch';
        state.actionDuration = 2.4;
        state.actionUntil = nowS + 2.4;
      } else {
        state.actionName = 'look_around';
        state.actionDuration = 2.6;
        state.actionUntil = nowS + 2.6;
      }
      // Long, varied pauses avoid a metronomic pet-like loop; proactive cues keep
      // their existing independent path and are never suppressed by this timer.
      state.nextAutoActionAt = nowS + 18.0 + Math.random() * 12.0;
    }
  }

  if (nowS >= state.nextIdleVariantAt) {
    state.idlePoseVariant = Math.floor(Math.random() * 4);
    state.nextIdleVariantAt = nowS + 8.5 + Math.random() * 5.0;
  }

  const pointerActive = nowS < state.pointerUntil;
  if (!pointerActive && nowS >= state.nextSaccadeAt) {
    if (state.aiState === 'thinking') {
      state.saccadeX = (Math.random() < 0.5 ? -1 : 1) * (0.26 + Math.random() * 0.18);
      state.saccadeY = 0.13 + Math.random() * 0.16;
    } else if (state.speaking || state.aiState === 'listening' || state.hasProactiveHint) {
      // Keep attention near the conversation partner, with occasional small
      // off-axis glances instead of a perfectly fixed stare.
      const glance = Math.random() < 0.22;
      state.saccadeX = (Math.random() * 2.0 - 1.0) * (glance ? 0.16 : 0.075);
      state.saccadeY = (Math.random() * 2.0 - 1.0) * (glance ? 0.09 : 0.035);
    } else {
      state.saccadeX = (Math.random() * 2.0 - 1.0) * 0.34 * moodP.swayMul;
      state.saccadeY = (Math.random() * 2.0 - 1.0) * 0.16;
    }
    const attentive = state.speaking || state.aiState === 'listening' || state.hasProactiveHint;
    state.nextSaccadeAt = nowS + (attentive ? 1.0 : 0.85) + Math.random() * (attentive ? 1.45 : 2.0);
  }
  if (pointerActive) {
    const ptrBlend = dampingAlpha(dt, 10.5, snapPose);
    state.lookX += (state.pointerX - state.lookX) * ptrBlend;
    state.lookY += (state.pointerY - state.lookY) * ptrBlend;
  } else {
    const sacBlend = dampingAlpha(dt, 13.5, snapPose);
    state.lookX += (state.saccadeX - state.lookX) * sacBlend;
    state.lookY += (state.saccadeY - state.lookY) * sacBlend;
  }

  if (state.nodImpulse > 0.001) state.nodImpulse = Math.max(0.0, state.nodImpulse - dt * 2.8);
  if (state.shakeImpulse > 0.001) state.shakeImpulse = Math.max(0.0, state.shakeImpulse - dt * 2.1);
  if (state.petImpulse > 0.001) state.petImpulse = Math.max(0.0, state.petImpulse - dt * 1.4);
  if (state.tapImpulse > 0.001) state.tapImpulse = Math.max(0.0, state.tapImpulse - dt * 1.9);
  if (state.proactivePulse > 0.001) state.proactivePulse = Math.max(0.0, state.proactivePulse - dt * 0.55);
  state.beatLevel += (state.beatTarget - state.beatLevel) * dampingAlpha(dt, 16.0);
  state.beatTarget = Math.max(0.0, state.beatTarget - dt * 2.5);

  if (nowS >= state.orbitHoldUntil) {
    const decay = 1.0 - dampingAlpha(dt, 3.0);
    state.orbitTargetYaw *= decay;
    state.orbitTargetPitch *= decay;
    if (Math.abs(state.orbitTargetYaw) < 0.002) state.orbitTargetYaw = 0.0;
    if (Math.abs(state.orbitTargetPitch) < 0.002) state.orbitTargetPitch = 0.0;
  }
  state.orbitYaw += (state.orbitTargetYaw - state.orbitYaw) * dampingAlpha(dt, 12.0);
  state.orbitPitch += (state.orbitTargetPitch - state.orbitPitch) * dampingAlpha(dt, 12.0);
  const nodAngle = Math.sin(state.nodImpulse * Math.PI * 2.0) * state.nodImpulse * 0.15;

  // Естественное речевое дыхание с короткими паузами вдоха каждые ~3.8 с
  const phraseMod = nowS % 3.8;
  const phraseBreathGate = phraseMod > 3.58 ? 0.12 : 1.0;
  const syllableEnv = Math.max(
    0.14,
    (0.60 + 0.24 * Math.sin(nowS * 13.8) + 0.16 * Math.sin(nowS * 21.7) + 0.12 * Math.cos(nowS * 8.4))
      * phraseBreathGate,
  );
  const targetMouth = state.speaking ? Math.max(0.08, Math.min(1.0, state.speakLevel * syllableEnv)) : 0.0;
  const mouthBlend = dampingAlpha(dt, 22.0, snapPose);
  state.mouth += (targetMouth - state.mouth) * mouthBlend;
  const targetWidth = state.speaking ? (0.48 + 0.45 * Math.sin(nowS * 11.2 + 0.7)) : 0.5;
  state.mouthWidth += (targetWidth - state.mouthWidth) * dampingAlpha(dt, 14.0, snapPose);

  const breathRate = state.sleeping ? 0.95 : (1.65 * moodP.breathSpeed);
  const breathCycle = (Math.sin(nowS * breathRate) * 0.72 + Math.sin(nowS * 0.67 * moodP.breathSpeed) * 0.28)
    * moodP.breathAmp;
  const beatDance = state.beatLevel > 0.03 ? state.beatLevel : 0.0;
  const beatBob = beatDance * Math.sin(nowS * 9.8) * 0.085;
  const beatRoll = beatDance * Math.sin(nowS * 4.9) * 0.075;
  const petTilt = state.petImpulse * Math.sin(nowS * 6.5) * 0.10;
  const sleepTilt = state.sleeping ? 0.14 : 0.0;
  const torsoTurnY = Math.sin(nowS * 0.47) * 0.032 * moodP.swayMul + state.lookX * (pointerActive ? 0.065 : 0.020) + beatRoll * 0.6;
  const torsoTiltZ = Math.sin(nowS * 0.37) * 0.018 * moodP.swayMul + beatRoll + petTilt * 0.4;

  // Речь слегка вовлекает шею и череп: мягкий фразовый кивок следует за открытием рта,
  // вместо одинакового резкого покачивания на каждом кадре.
  const speechOpenPulse = state.speaking ? smoothstep(0.22, 0.88, state.mouth) : 0.0;
  const speakNod = state.speaking
    ? (Math.sin(nowS * 4.1 + 0.35) * 0.008
      + Math.cos(nowS * 1.75 + 0.6) * 0.006
      + speechOpenPulse * 0.018) * state.speakLevel
    : (state.aiState === 'listening' ? Math.sin(nowS * 2.4) * 0.009 : 0.0);

  const swayY = (Math.sin(nowS * 0.63) * 0.042 + Math.cos(nowS * 1.07) * 0.016) * moodP.swayMul
    + state.lookX * (pointerActive ? 0.28 : 0.09) + beatRoll * 0.8;
  const swayX = (Math.sin(nowS * 1.03) * 0.016 + Math.cos(nowS * 0.49) * 0.008) * moodP.swayMul
    - state.lookY * (pointerActive ? 0.22 : 0.06) + speakNod + nodAngle + beatBob + sleepTilt;

  const actInfo = activeActionEnvelope(nowS);

  if (state.moveSpeed > 0.04) {
    const pxSpeed = Math.max(40.0, Number(state.movePxPerSec) || 68.0);
    state.walkCycle += dt * (pxSpeed / 115.0) * Math.PI * 2.0;
  }
  const moveYawTarget = state.moveSpeed > 0.05
    ? THREE.MathUtils.clamp(state.moveVx * 0.55, -0.65, 0.65)
    : 0.0;
  state.moveYaw = smoothPoseVal('moveYaw', moveYawTarget, dt, 6.0, snapPose);

  if (fallbackRig) {
    fallbackRig.core.position.y = 1.25 + Math.sin(nowS * 2.0) * 0.03 + state.mouth * 0.04;
    fallbackRig.ring.rotation.x = Math.sin(nowS * 1.2) * 0.45 - state.lookY * 0.35;
    fallbackRig.ring.rotation.y = nowS * 0.85 + state.lookX * 0.45;
    stepDynamicLighting(dt, nowS);
    stepAmbientAura(dt, nowS);
    return;
  }

  if (currentVrm) {
    if (vrmLookTarget && currentVrm.lookAt) {
      vrmLookTarget.position.set(
        THREE.MathUtils.clamp(state.lookX * 0.95, -1.2, 1.2),
        (state.vrmHeadY || 1.44) + THREE.MathUtils.clamp(state.lookY * 0.65, -0.7, 0.7),
        1.8,
      );
    }
    if (vrmRig && vrmRig.hasBones) {
      stepHumanoidBones(vrmRig.bones, vrmRig.fingers, nowS, dt, snapPose, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo);
    }
    if (creatureRig) {
      stepCreatureBehavior(creatureRig, modelArchetype, nowS, pointerActive, breathCycle, swayX, swayY, actInfo);
    }
    stepSecondarySprings(dt, nowS);
    stepRoboManipulator(nowS, actInfo);
    stepVrmSpringWind(nowS);
    stepFaceExpression(nowS);
    if (activeRoot) {
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + state.moveYaw;
      activeRoot.rotation.x = state.orbitPitch * 0.45;
    }
    currentVrm.update(dt);
  } else if (activeRoot) {
    if (mixer && clipCtrl) {
      let desired = 'idle';
      if (state.sleeping) {
        desired = clipCtrl.actions.sleep ? 'sleep' : (clipCtrl.actions.sit ? 'sit' : 'idle');
      } else if (nowS < clipCtrl.oneshotUntil && clipCtrl.currentRole) {
        desired = clipCtrl.currentRole;
      } else if (state.moveSpeed > 0.08 && clipCtrl.actions.walk) {
        desired = 'walk';
      } else if (state.sitting && clipCtrl.actions.sit) {
        desired = 'sit';
      } else if (state.beatLevel > 0.25 && clipCtrl.actions.dance) {
        desired = 'dance';
      } else if (state.aiState === 'thinking' && clipCtrl.actions.think) {
        desired = 'think';
      } else if (state.speaking && clipCtrl.actions.bite && modelArchetype && modelArchetype.archetype !== 'humanoid') {
        desired = 'bite';
      } else if (actInfo.env > 0.1) {
        if (actInfo.name === 'wave' && clipCtrl.actions.wave) desired = 'wave';
        else if ((actInfo.name === 'celebrate' || actInfo.name === 'dance') && clipCtrl.actions.dance) desired = 'dance';
        else if (actInfo.name === 'sit' && clipCtrl.actions.sit) desired = 'sit';
        else if (actInfo.name === 'stretch' && clipCtrl.actions.stretch) desired = 'stretch';
        else if (actInfo.name === 'thumbs' && clipCtrl.actions.thumbs) desired = 'thumbs';
        else if (actInfo.name === 'shake' && clipCtrl.actions.no) desired = 'no';
        else if (['bow', 'think', 'look_around', 'present', 'crouch'].includes(actInfo.name) && clipCtrl.actions[actInfo.name]) desired = actInfo.name;
      }
      if (desired !== clipCtrl.currentRole && (nowS >= clipCtrl.oneshotUntil || state.sleeping)) {
        clipCtrl.play(desired, 0.24, 0.0);
      }

      if (glbRig && glbRig.bones) undoMixerAdditives(glbRig.bones);
      const useElapsed = auroraRig || state.sleeping || nowS < state.sleepMotionUntil;
      mixer.update(useElapsed ? Math.min(.12, elapsed) : dt);
      const seatMotion = (glbRig && glbRig.isHumanoidRig)
        ? stepMixerSeatedLegs(glbRig.bones, nowS, dt, !clipCtrl.actions.sit)
        : { sitBlend: 0.0, perchBlend: 0.0, seatSway: 0.0, proceduralSeat: false };
      const mixerImpulseFallback = getMixerImpulseFallbacks(
        state.nodImpulse,
        state.shakeImpulse,
        clipCtrl.actions,
        clipCtrl.currentRole,
      );
      const sitSettle = sitTransitionBounce(nowS);
      const sitLead = sitTransitionLead(nowS);
      const bowEnvMix = (actInfo.name === 'bow' && !clipCtrl.actions.bow) ? actInfo.env : 0.0;
      const waveEnvMix = (actInfo.name === 'wave' && !clipCtrl.actions.wave) ? actInfo.env : 0.0;
      const stretchEnvMix = (actInfo.name === 'stretch' && !clipCtrl.actions.stretch) ? actInfo.env : 0.0;
      const lookEnvMix = (actInfo.name === 'look_around' && !clipCtrl.actions.look_around)
        ? actInfo.env * Math.sin(actInfo.phase * Math.PI * 2.0) * 0.44
        : 0.0;
      const shakeEnvMix = ((actInfo.name === 'shake' && !clipCtrl.actions.no)
        ? actInfo.env * Math.sin(actInfo.phase * Math.PI * 4.0) * 0.34
        : 0.0) + mixerImpulseFallback.shake;
      const presEnvMix = (actInfo.name === 'present' && !clipCtrl.actions.present) ? actInfo.env : 0.0;
      const thinkEnvMix = (actInfo.name === 'think' && !clipCtrl.actions.think) ? actInfo.env : 0.0;
      const mixerMotionProfile = getModelMotionProfile(modelArchetype);
      const gestureFallback = applyMixerGestureFallback(glbRig && glbRig.bones, actInfo, clipCtrl.actions, mixerMotionProfile);
      const waveLift = gestureFallback.waveLift;
      const stretchLift = gestureFallback.stretchLift;
      const thumbsLift = gestureFallback.thumbsLift;
      const crouchLift = gestureFallback.crouchLift;
      const idleBreath = Math.sin(breathCycle) * 0.012 * mixerMotionProfile.breath;
      const idleSway = Math.sin(nowS * 0.63 + 0.4) * 0.008 * mixerMotionProfile.idle;
      const speechNod = state.speaking
        ? (Math.sin(nowS * 5.1) + 0.28 * Math.sin(nowS * 8.7 + 0.8))
          * 0.018 * Math.max(0.22, state.speakLevel) * mixerMotionProfile.gesture
        : 0.0;

      if (glbRig && glbRig.bones) {

        if (bowEnvMix > 0.005 || waveEnvMix > 0.005 || stretchLift > 0.005 || thumbsLift > 0.005 || crouchLift > 0.005
          || presEnvMix > 0.005 || seatMotion.sitBlend > 0.005
          || Math.abs(sitSettle) > 0.005 || sitLead > 0.005 || Math.abs(idleBreath) > 0.001
          || Math.abs(speechNod) > 0.001) {
          if (glbRig.bones.spine) {
            setMixerAdditiveDelta(
              glbRig.bones.spine,
              bowEnvMix * 0.34 + presEnvMix * 0.08 - sitSettle * 0.18 + seatMotion.seatSway * 0.22 + sitLead * 0.40
                - (seatMotion.proceduralSeat ? seatMotion.sitBlend * 0.035 : 0.0) + idleBreath * 0.38,
              presEnvMix * 0.14 + idleSway * 0.18,
              -seatMotion.seatSway * 0.22,
            );
          }
          if (glbRig.bones.chest) {
            setMixerAdditiveDelta(
              glbRig.bones.chest,
              bowEnvMix * 0.22 - sitSettle * 0.28 + seatMotion.seatSway * 0.16 + sitLead * 0.52
                - (seatMotion.proceduralSeat ? seatMotion.sitBlend * 0.025 : 0.0) + idleBreath * 0.62 + speechNod * 0.36
                + stretchLift * 0.08 - crouchLift * 0.04,
              presEnvMix * 0.08 + idleSway * 0.24,
              seatMotion.seatSway * 0.18,
            );
          }
        }
        if (presEnvMix > 0.005) {
          if (glbRig.bones.armR) setMixerAdditiveDelta(glbRig.bones.armR, -presEnvMix * 0.48, -presEnvMix * 0.20, -presEnvMix * 0.32);
          if (glbRig.bones.foreR) setMixerAdditiveDelta(glbRig.bones.foreR, -presEnvMix * 0.42, 0, 0);
        }
        const addPitch = swayX - nodAngle + mixerImpulseFallback.nod
          - bowEnvMix * 0.10 - thinkEnvMix * 0.06 + (state.sleeping ? 0.12 : 0.0)
          + seatMotion.seatSway * 0.26 + sitSettle * 0.14 - sitLead * 0.12 + speechNod;
        const addYaw = swayY + lookEnvMix + shakeEnvMix
          + Math.sin(nowS * 0.36 + 0.3) * 0.007 * seatMotion.sitBlend;
        const addRoll = thinkEnvMix * -0.14 + (state.emoWeights.curious || 0) * 0.14
          + state.petImpulse * Math.sin(nowS * 5.0) * 0.12 + seatMotion.seatSway * 0.42;
        if (glbRig.bones.neck) setMixerAdditiveDelta(glbRig.bones.neck, addPitch * 0.30, addYaw * 0.32, addRoll * 0.30);
        if (glbRig.bones.head) setMixerAdditiveDelta(glbRig.bones.head, addPitch * 0.65, addYaw * 0.72, addRoll * 0.65);
      }
      if (!clipCtrl.actions.sit) {
        const sitTransitionDt = Math.min(Math.max(0.0, dt), 0.08);
        const sitDrop = smoothPoseVal(
          'mixerSitDrop',
          state.sitting ? 1.0 : 0.0,
          sitTransitionDt,
          state.sitting ? 8.0 : 9.0,
          false,
        );
        const baseY = (glbRig && glbRig.baseY !== undefined) ? glbRig.baseY : ((creatureRig && creatureRig.basePos) ? creatureRig.basePos.y : 0);
        activeRoot.position.y = baseY - sitDrop * 0.10 + sitSettle;
      }
      if (creatureRig) {
        stepCreatureBehavior(creatureRig, modelArchetype, nowS, pointerActive, breathCycle, swayX, swayY, actInfo);
      }
      stepSecondarySprings(dt, nowS);
      stepRoboManipulator(nowS, actInfo);
      stepFaceExpression(nowS);
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + state.moveYaw;
      activeRoot.rotation.x = THREE.MathUtils.clamp(state.orbitPitch * 0.35, -0.14, 0.14);
    } else if (glbRig && glbRig.isHumanoidRig) {
      stepHumanoidBones(glbRig.bones, glbRig.fingers, nowS, dt, snapPose, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo);
      if (creatureRig) {
        stepCreatureBehavior(creatureRig, modelArchetype, nowS, pointerActive, breathCycle, swayX, swayY, actInfo);
      }
      stepSecondarySprings(dt, nowS);
      stepRoboManipulator(nowS, actInfo);
      stepFaceExpression(nowS);
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + state.moveYaw;
      activeRoot.rotation.x = THREE.MathUtils.clamp(state.orbitPitch * 0.38, -0.16, 0.16);
    } else if (creatureRig) {
      stepCreatureBehavior(creatureRig, modelArchetype, nowS, pointerActive, breathCycle, swayX, swayY, actInfo);
      stepSecondarySprings(dt, nowS);
      stepFaceExpression(nowS);
      if (!(modelArchetype && (modelArchetype.archetype === 'sphere' || modelArchetype.archetype === 'object'))) {
          activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + state.moveYaw;
        activeRoot.rotation.x = THREE.MathUtils.clamp(state.orbitPitch * 0.38, -0.16, 0.16);
      }
    } else {
      const bx = glbRig ? (glbRig.baseX || 0) : 0;
      const by = glbRig ? (glbRig.baseY || 0) : 0;
      const brotY = glbRig ? (glbRig.baseRotY || 0) : 0;
      activeRoot.position.x = bx + Math.sin(nowS * 0.41) * 0.008;
      activeRoot.position.y = by + Math.sin(nowS * 1.45) * 0.004;
      activeRoot.rotation.y = brotY + swayY * 0.72 + torsoTurnY * 0.55 + state.orbitYaw;
      activeRoot.rotation.x = THREE.MathUtils.clamp(swayX * 0.32 + state.orbitPitch * 0.32, -0.14, 0.14);
      activeRoot.rotation.z = torsoTiltZ * 0.65;
      stepSecondarySprings(dt, nowS);
      stepFaceExpression(nowS);
    }
  }
  stepAuroraCompanion(nowS, dt);
  stepDynamicLighting(dt, nowS);
  stepAmbientAura(dt, nowS);
}

let prevTime = performance.now();
let smoothDt = 0.016;
let animationFrame = null;
function canAnimate() {
  return !state.paused && !state.blitMode && !document.hidden;
}
function scheduleAnimationFrame() {
  if (animationFrame === null && canAnimate()) {
    animationFrame = requestAnimationFrame(animate);
  }
}
function syncAnimationFrame() {
  if (!canAnimate()) {
    state.fps = 0;
    if (animationFrame !== null) cancelAnimationFrame(animationFrame);
    animationFrame = null;
    return;
  }
  prevTime = performance.now();
  state.frameCount = 0;
  state.lastFpsTs = prevTime;
  scheduleAnimationFrame();
}
function _markActive() {
  lastActivityMs = performance.now();
}
function setSleepingState(sleeping) {
  const next = Boolean(sleeping);
  if (state.sleeping === next) return;
  const nowS = performance.now() / 1000;
  state.sleeping = next;
  // Keep entry and wake-up at the active cadence for every avatar type.
  state.sleepMotionUntil = nowS + 1.6;
  state.doubleBlinkPending = false;
  state.blinkDurationOverride = 0;
  if (next) {
    if (clipCtrl) clipCtrl.oneshotUntil = 0;
    state.actionUntil = 0;
    state.actionName = '';
  } else {
    state.blink = 0;
    state.nextBlinkAt = nowS + .9;
    state.nextAutoActionAt = Math.max(state.nextAutoActionAt, nowS + 4);
  }
  _markActive();
}
function _targetIdleFrameMs(nowMs) {
  const nowS = nowMs / 1000;
  if (nowS < state.sleepMotionUntil) return 0;
  if (state.sleeping) {
    // Settled sleep still breathes. At 60 Hz this allows a frame on every
    // other refresh, but inspection and direct input stay at full cadence.
    return state.hovered || state.speaking || nowS < state.orbitHoldUntil ? 0 : 32;
  }
  const activeMode = state.speaking
    || state.moving
    || state.moveSpeed > 0.01
    || state.hovered
    || (state.aiState && state.aiState !== 'idle')
    || (state.beatLevel > 0.02)
    || (nowS < state.actionUntil)
    || (nowS >= state.nextBlinkAt && nowS < state.nextBlinkAt + (state.blinkDurationOverride || 0.4))
    || (nowS < state.orbitHoldUntil)
    || (state.nodImpulse > 0.01)
    || (state.shakeImpulse > 0.01)
    || (state.petImpulse > 0.01)
    || (state.tapImpulse > 0.01)
    || (state.proactivePulse > 0.02)
    || Boolean(state.hasProactiveHint)
    || (nowMs - lastActivityMs) < 1600;
  return activeMode ? 0 : ((nowS < state.pointerUntil) ? 31 : 45);
}
function drawScene() {
  renderer.render(scene, camera);
  frameDirty = false;
  encodedFrame = '';
}
function stepAndDraw(nowMs) {
  lastRenderStepMs = nowMs;
  const elapsed = Math.max(.002, (nowMs - prevTime) / 1000);
  prevTime = nowMs;
  smoothDt = smoothDt * .76 + Math.min(.05, elapsed) * .24;
  stepLiveness(nowMs / 1000, smoothDt, elapsed);
  drawScene();
}
function animate(nowMs) {
  animationFrame = null;
  if (!canAnimate()) return;
  scheduleAnimationFrame();
  if (!state.webgl || !renderer) return;
  const minInterval = _targetIdleFrameMs(nowMs);
  if (minInterval > 0 && (nowMs - lastRenderStepMs) < minInterval) {
    return;
  }
  stepAndDraw(nowMs);

  state.frameCount += 1;
  if (nowMs - state.lastFpsTs >= 1000) {
    state.fps = Math.round((state.frameCount * 1000) / (nowMs - state.lastFpsTs));
    state.frameCount = 0;
    state.lastFpsTs = nowMs;
  }
}

document.addEventListener?.('visibilitychange', syncAnimationFrame);

window.addEventListener('resize', () => {
  if (!renderer || !camera) return;
  const w = Math.max(1, window.innerWidth);
  const h = Math.max(1, window.innerHeight);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  resizeDrawingBuffer(w, h);
  if (activeRoot && !fallbackRig) {
    fitCameraToObject(activeRoot);
  }
});

window.NoahAvatarAPI = {
  hasWebGL() {
    return Boolean(state.webgl);
  },
  setBlitMode(enabled) {
    const next = Boolean(enabled);
    if (state.blitMode === next) return;
    state.blitMode = next;
    prevTime = performance.now();
    syncAnimationFrame();
  },
  captureFrame() {
    if (!renderer || !canvas) return '';
    try {
      const nowMs = performance.now();
      if (!state.paused && (state.blitMode || (!document.hidden && nowMs - lastRenderStepMs >= 14))) {
        stepAndDraw(nowMs);
      } else if (frameDirty) {
        // preserveDrawingBuffer lets repeated screenshots reuse an intact
        // frame; redraw only after a resize or scene/material invalidation.
        drawScene();
      }
      if (!encodedFrame) {
        const url = canvas.toDataURL('image/webp', 0.86);
        encodedFrame = url?.startsWith('data:image/webp') ? url : canvas.toDataURL('image/png');
      }
      return encodedFrame;
    } catch (_e) {
      return '';
    }
  },
  setPaused(paused) {
    const next = Boolean(paused);
    if (state.paused === next) return;
    state.paused = next;
    syncAnimationFrame();
  },
  setState(nextState) {
    if (nextState && STATE_HEX[nextState]) {
      state.aiState = nextState;
      _markActive();
      applyAccentColor();
    }
  },
  setEmotion(emotion) {
    state.emotion = (emotion && Object.prototype.hasOwnProperty.call(EMOTION_MAP, emotion))
      ? emotion
      : 'neutral';
    _markActive();
    applyAccentColor();
  },
  setSpeaking(speaking, level = 0.65) {
    state.speaking = Boolean(speaking);
    state.speakLevel = state.speaking ? Math.max(0.18, Math.min(1.0, Number(level) || 0.68)) : 0.0;
    _markActive();
  },
  setBeat(level = 0.0) {
    state.beatTarget = Math.max(0.0, Math.min(1.0, Number(level) || 0.0));
    if (state.beatTarget > 0.01) _markActive();
  },
  triggerPet() {
    state.petImpulse = 1.0;
    state.emotion = 'happy';
    setSleepingState(false);
    _markActive();
    if (clipCtrl && (clipCtrl.actions.thumbs || clipCtrl.actions.dance)) {
      clipCtrl.play(clipCtrl.actions.thumbs ? 'thumbs' : 'dance', 0.2, 2.0);
    }
    applyAccentColor();
  },
  triggerTap() {
    state.tapImpulse = 1.0;
    state.nodImpulse = Math.max(state.nodImpulse, 0.85);
    setSleepingState(false);
    _markActive();
    if (clipCtrl && (clipCtrl.actions.wave || clipCtrl.actions.thumbs || clipCtrl.actions.yes)) {
      const k = clipCtrl.actions.wave ? 'wave' : (clipCtrl.actions.thumbs ? 'thumbs' : 'yes');
      clipCtrl.play(k, 0.18, 1.5);
    }
    applyAccentColor();
  },
  setSleeping(sleeping = false) {
    setSleepingState(sleeping);
  },
  setSitting(sitting = false) {
    setSittingState(sitting);
    _markActive();
  },
  setPerched(perched = false) {
    const next = Boolean(perched);
    if (state.perched !== next && next) {
      for (const key of ['perchBlend', 'mixerPerchBlend']) {
        if (poseCur[key] === undefined) poseCur[key] = 0.0;
      }
    }
    state.perched = next;
    setSittingState(next);
    _markActive();
  },
  setPointer(nx, ny) {
    state.pointerX = Math.max(-1.0, Math.min(1.0, Number(nx) || 0.0));
    state.pointerY = Math.max(-1.0, Math.min(1.0, Number(ny) || 0.0));
    state.pointerUntil = performance.now() / 1000 + 2.8;
  },
  setMoving(vx = 0, vy = 0, pxPerSec = 0) {
    const x = Math.max(-1.0, Math.min(1.0, Number(vx) || 0.0));
    const y = Math.max(-1.0, Math.min(1.0, Number(vy) || 0.0));
    state.moveVx = x;
    state.moveVy = y;
    state.moveSpeed = Math.min(1.0, Math.hypot(x, y));
    state.movePxPerSec = Math.max(0.0, Number(pxPerSec) || 0.0);
    _markActive();
  },
  triggerBlink(duration = 0.18) {
    if (!state.ready || state.sleeping || state.paused || state.blitMode) return false;
    state.nextBlinkAt = performance.now() / 1000;
    state.blinkDurationOverride = THREE.MathUtils.clamp(Number(duration) || 0.18, 0.12, 0.85);
    state.doubleBlinkPending = false;
    _markActive();
    return true;
  },
  triggerNod() {
    state.nodImpulse = 1.0;
    _markActive();
    if (clipCtrl && clipCtrl.actions.yes) {
      clipCtrl.play('yes', 0.16, 1.3);
    }
  },
  triggerShake() {
    state.shakeImpulse = 1.0;
    _markActive();
    if (clipCtrl && clipCtrl.actions.no) {
      clipCtrl.play('no', 0.16, 1.4);
    }
  },
  setHovered(hovered = false) {
    state.hovered = Boolean(hovered);
    _markActive();
  },
  setMood(mood = 'calm') {
    const m = String(mood || 'calm').trim().toLowerCase();
    state.mood = m || 'calm';
    _markActive();
  },
  triggerProactiveCue(kind = 'wave', holdHint = true) {
    state.proactivePulse = 1.0;
    state.hasProactiveHint = Boolean(holdHint);
    setSleepingState(false);
    _markActive();
    const act = String(kind || 'wave').trim().toLowerCase();
    if (act === 'nod' || act === 'wave' || act === 'celebrate') {
      window.NoahAvatarAPI.triggerAction(act, 2.0);
    }
  },
  clearProactiveHint() {
    state.hasProactiveHint = false;
    state.proactivePulse = 0.0;
    _markActive();
  },
  triggerAction(name, duration = 2.0) {
    let act = String(name || 'wave').trim().toLowerCase();
    const authoredAurora = auroraRig && modelArchetype?.subtype === 'aurora_companion';
    if (authoredAurora && act === 'nod') act = 'yes';
    if (authoredAurora && act === 'shake') act = 'no';
    if (act === 'nod') {
      window.NoahAvatarAPI.triggerNod();
      return;
    }
    if (act === 'shake' || (act === 'no' && !authoredAurora)) {
      window.NoahAvatarAPI.triggerShake();
      return;
    }
    if (act === 'sit_toggle') {
      window.NoahAvatarAPI.setSitting(!state.sitting);
      return;
    }
    if (act === 'stand' || act === 'stand_up') {
      setSittingState(false);
      state.actionName = '';
      state.actionUntil = 0.0;
      _markActive();
      return;
    }
    const dur = Math.max(0.6, Math.min(8.0, Number(duration) || 2.0));
    state.actionName = act;
    state.actionDuration = dur;
    state.actionUntil = performance.now() / 1000 + dur;
    _markActive();
    if (clipCtrl) {
      if (act === 'wave' && clipCtrl.actions.wave) clipCtrl.play('wave', 0.2, dur);
      else if ((act === 'celebrate' || act === 'dance') && clipCtrl.actions.dance) clipCtrl.play('dance', 0.2, dur);
      else if (act === 'sit' && clipCtrl.actions.sit) clipCtrl.play('sit', 0.24, dur);
      else if (act === 'stretch' && clipCtrl.actions.stretch) clipCtrl.play('stretch', 0.2, dur);
      else if (act === 'stretch' && clipCtrl.actions.thumbs) clipCtrl.play('thumbs', 0.2, dur);
      else if ((['bow', 'think', 'look_around', 'present', 'crouch'].includes(act) || (authoredAurora && ['yes', 'no'].includes(act))) && clipCtrl.actions[act]) clipCtrl.play(act, 0.2, dur);
    }
  },
  setOrbit(yawDelta = 0, pitchDelta = 0) {
    state.orbitTargetYaw += Number(yawDelta) || 0;
    state.orbitTargetPitch = THREE.MathUtils.clamp(state.orbitTargetPitch + (Number(pitchDelta) || 0), -0.45, 0.45);
    state.orbitHoldUntil = performance.now() / 1000 + 3.5;
    _markActive();
  },
  resetOrbit() {
    state.orbitTargetYaw = 0.0;
    state.orbitTargetPitch = 0.0;
    state.orbitHoldUntil = 0.0;
    _markActive();
  },
  setCameraMode(mode) {
    const m = String(mode || 'portrait').toLowerCase();
    state.cameraMode = (m === 'full' || m === 'bust' || m === 'portrait') ? m : 'portrait';
    if (activeRoot && !fallbackRig) {
      fitCameraToObject(activeRoot);
    }
  },
  async setStyle(style, modelUrl = '') {
    state.style = String(style || 'android');
    if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
    const resolvedUrl = modelUrl || BUILTIN_MODEL_URLS[state.style] || '';
    if (resolvedUrl) {
      const low = resolvedUrl.split('?')[0].toLowerCase();
      const hint = low.endsWith('.vrm') ? 'vrm' : (low.endsWith('.obj') ? 'obj' : 'glb');
      return await loadExternalModel(resolvedUrl, hint);
    }
    loadNonce += 1;
    pendingModelUrl = '';
    pendingLoadPromise = null;
    buildFallbackBeacon();
    applyAccentColor();
    return { ok: true, mode: 'fallback', style: state.style };
  },
  getStats() {
    const rig = (vrmRig && vrmRig.bones) ? vrmRig : glbRig;
    const bonesMap = (rig && rig.bones) || {};
    const fingerCount = rig && rig.fingers
      ? ((rig.fingers.L ? rig.fingers.L.length : 0) + (rig.fingers.R ? rig.fingers.R.length : 0))
      : 0;
    return {
      ready: state.ready,
      blink: state.blink,
      renderWidth: canvas?.width || 0,
      renderHeight: canvas?.height || 0,
      webgl: state.webgl,
      error: state.error,
      mode: state.mode,
      style: state.style,
      cameraMode: state.cameraMode,
      aiState: state.aiState,
      emotion: state.emotion,
      mood: state.mood,
      hasProactiveHint: Boolean(state.hasProactiveHint),
      proactivePulse: Number((state.proactivePulse || 0).toFixed(3)),
      speaking: state.speaking,
      beatLevel: Number(state.beatLevel.toFixed(3)),
      sleeping: state.sleeping,
      sitting: state.sitting,
      perched: state.perched,
      mouth: Number(state.mouth.toFixed(3)),
      mouthSource: state.mouthSource,
      faceCapabilities: state.faceCapabilities,
      archetype: state.archetype,
      subtype: state.subtype,
      archetypeLabelRu: state.archetypeLabelRu,
      archetypeConfidence: state.archetypeConfidence,
      motionProfile: getModelMotionProfile(modelArchetype),
      fps: state.fps,
      triangles: state.triangles,
      bonesCount: Math.max(Object.keys(bonesMap).length, glbRig ? (glbRig.allBonesCount || 0) : 0),
      fingerCount,
      springCount: (secondarySprings ? secondarySprings.length : 0)
        + (currentVrm && currentVrm.springBoneManager && currentVrm.springBoneManager.joints
          ? (currentVrm.springBoneManager.joints.size ?? currentVrm.springBoneManager.joints.length ?? 0)
          : 0),
      hasRoboArm: Boolean(roboArmRig),
      hasBones: Boolean(
        (glbRig && glbRig.hasBones)
        || (vrmRig && vrmRig.hasBones),
      ),
      autoRigged: Boolean(glbRig && glbRig.autoRigged),
      autoSitClip: Boolean(glbRig && glbRig.autoSitClip),
      moving: state.moveSpeed > 0.05,
      action: state.actionName,
      clips: clipCtrl ? Object.keys(clipCtrl.actions) : [],
    };
  },
};

if (initThree()) {
  const params = new URLSearchParams(window.location.search);
  const initStyle = params.get('style') || 'android';
  const initModel = params.get('model') || '';
  const initCam = params.get('cam') || 'portrait';
  const initBg = params.get('bg') || '';
  state.style = initStyle;
  state.bgMode = initBg === 'stage' ? 'stage' : 'transparent';
  if (initBg === 'stage' && document.body) {
    document.body.classList.add('stage-bg');
  }
  if (initCam === 'full' || initCam === 'bust' || initCam === 'portrait') {
    state.cameraMode = initCam;
  }
  const bootUrl = initModel || BUILTIN_MODEL_URLS[initStyle] || BUILTIN_MODEL_URLS.android;
  if (bootUrl) {
    loadExternalModel(bootUrl).then(() => applyAccentColor());
  } else {
    buildFallbackBeacon();
    applyAccentColor();
  }
  scheduleAnimationFrame();
}
