import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const STATE_PALETTE = {
  idle:            { primary: 0x22d3ee, secondary: 0x7c3aed, accent: 0x67e8f9 },
  listening:       { primary: 0x38bdf8, secondary: 0x06b6d4, accent: 0xa5f3fc },
  thinking:        { primary: 0xa78bfa, secondary: 0x6d28d9, accent: 0x38bdf8 },
  acting:          { primary: 0xf59e0b, secondary: 0xea580c, accent: 0xfde68a },
  waiting_confirm: { primary: 0xf472b6, secondary: 0x9333ea, accent: 0xfbcfe8 },
  error:           { primary: 0xef4444, secondary: 0x991b1b, accent: 0xfca5a5 },
};

const STATE_HEX = {
  idle: 0x22d3ee,
  listening: 0x38bdf8,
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
  orbitYaw: 0.0,
  orbitPitch: 0.0,
  orbitTargetYaw: 0.0,
  orbitTargetPitch: 0.0,
  orbitHoldUntil: 0.0,
  baseRootRotY: 0.0,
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
let vrmRig = null;
let groundShadow = null;
let rimLight = null;
let keyLight = null;
let fillLight = null;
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
    camera.position.set(0, 1.15, 2.35);
    camera.lookAt(0, 1.15, 0);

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
  g.addColorStop(0.0, 'rgba(6, 8, 18, 0.56)');
  g.addColorStop(0.45, 'rgba(10, 12, 26, 0.30)');
  g.addColorStop(0.80, 'rgba(14, 18, 38, 0.10)');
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
    opacity: 0.85,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(0.92, 0.92), mat);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.set(0, 0.002, 0);
  return mesh;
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
  if (groundShadow) {
    scene.remove(groundShadow);
    disposeObject(groundShadow);
    groundShadow = null;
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
  vrmRig = null;
}

// ═══════════════════════════════════════════════════════════════════════════
// ВСТРОЕННАЯ СФЕРА НОЯ В СТИЛЕ J.A.R.V.I.S. (Core + Astral)
// ═══════════════════════════════════════════════════════════════════════════

const SPHERE_PLASMA_VERT = `
  uniform float uTime;
  uniform float uSpeak;
  uniform float uThink;
  varying vec3 vNormalDir;
  varying vec3 vViewDir;
  varying vec3 vObjPos;

  void main() {
    vObjPos = position;
    float w1 = sin(position.x * 16.0 + uTime * 2.6) * cos(position.y * 14.0 - uTime * 1.9);
    float w2 = sin(position.z * 18.0 - uTime * 3.1) * cos(position.x * 11.0 + uTime * 2.2);
    float disp = (w1 * 0.6 + w2 * 0.4) * (0.004 + uSpeak * 0.015 + uThink * 0.006);
    vec3 displaced = position + normal * disp;
    vec4 mvPos = modelViewMatrix * vec4(displaced, 1.0);
    vNormalDir = normalize(normalMatrix * normal);
    vViewDir = normalize(-mvPos.xyz);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const SPHERE_PLASMA_FRAG = `
  uniform float uTime;
  uniform float uSpeak;
  uniform float uThink;
  uniform float uPulse;
  uniform vec3 uColorA;
  uniform vec3 uColorB;
  uniform vec3 uColorC;
  varying vec3 vNormalDir;
  varying vec3 vViewDir;
  varying vec3 vObjPos;

  float harmonicField(vec3 p, float t) {
    float a = sin(p.x * 14.0 + t * 1.8) * cos(p.y * 13.0 - t * 1.3) * sin(p.z * 15.0 + t * 1.1);
    float b = sin(p.y * 23.0 - t * 2.7 + p.x * 9.0) * cos(p.z * 21.0 + t * 2.1);
    float c = cos(length(p.xy) * 26.0 - t * 3.2) * 0.5 + 0.5;
    return a * 0.48 + b * 0.34 + (c - 0.5) * 0.30;
  }

  void main() {
    vec3 p = normalize(vObjPos);
    float speed = 1.0 + uThink * 1.1 + uSpeak * 1.5;
    float f1 = harmonicField(p, uTime * speed);
    float f2 = harmonicField(p * 1.7 + vec3(0.4, -0.7, 0.3), -uTime * speed * 0.75);
    float filament = smoothstep(0.08, 0.52, abs(f1 + f2 * 0.65));
    float ridge = pow(max(0.0, 1.0 - abs(f1 - f2) * 2.4), 3.0);

    float ndotv = max(0.0, dot(normalize(vNormalDir), normalize(vViewDir)));
    float fresnel = pow(1.0 - ndotv, 2.1);

    float latScan = pow(0.5 + 0.5 * sin(p.y * 24.0 - uTime * (2.5 + uSpeak * 6.0)), 6.0);

    vec3 col = mix(uColorB, uColorA, clamp(0.45 + f1 * 0.9, 0.0, 1.0));
    col = mix(col, uColorC, clamp(ridge * 0.75 + uSpeak * 0.35 + latScan * 0.25, 0.0, 1.0));
    col += uColorC * fresnel * (0.55 + uPulse * 0.45);

    float alpha = clamp(0.28 + fresnel * 0.62 + ridge * 0.34 + filament * 0.18 + uSpeak * 0.22 + latScan * 0.14, 0.22, 0.94);
    vec3 safeRgb = clamp(col, 0.0, 1.0) * alpha;
    gl_FragColor = vec4(safeRgb, alpha);
  }
`;

const SPHERE_PARTICLE_VERT = `
  uniform float uTime;
  uniform float uSpeak;
  uniform float uThink;
  uniform float uPixelRatio;
  attribute float aPhase;
  attribute float aSpeed;
  attribute float aSize;
  attribute float aMix;
  varying float vAlpha;
  varying float vMix;

  void main() {
    float t = uTime * aSpeed * (1.0 + uThink * 1.3 + uSpeak * 1.1);
    float cs = cos(t);
    float sn = sin(t);
    vec3 p = position;
    vec3 rotP = vec3(p.x * cs - p.z * sn, p.y + sin(t * 1.6 + aPhase) * 0.016, p.x * sn + p.z * cs);
    float burst = 1.0 + uSpeak * (0.14 + 0.10 * sin(uTime * 15.0 + aPhase * 3.0)) + uThink * 0.04;
    rotP *= burst;
    vec4 mvPos = modelViewMatrix * vec4(rotP, 1.0);
    gl_Position = projectionMatrix * mvPos;
    float sz = aSize * uPixelRatio * (1.0 + uSpeak * 0.48) * (2.2 / max(0.8, -mvPos.z));
    gl_PointSize = clamp(sz, 1.5, 18.0);
    vAlpha = clamp(0.45 + 0.45 * sin(uTime * 2.2 + aPhase) + uSpeak * 0.25, 0.20, 0.96);
    vMix = aMix;
  }
`;

const SPHERE_PARTICLE_FRAG = `
  uniform vec3 uColorA;
  uniform vec3 uColorB;
  uniform vec3 uColorC;
  varying float vAlpha;
  varying float vMix;

  void main() {
    vec2 uv = gl_PointCoord - vec2(0.5);
    float d = length(uv) * 2.0;
    if (d > 1.0) discard;
    float falloff = pow(1.0 - d, 2.0);
    vec3 col = mix(uColorA, uColorB, vMix);
    col = mix(col, uColorC, smoothstep(0.0, 0.35, 1.0 - d) * 0.55);
    float a = clamp(falloff * vAlpha, 0.0, 0.95);
    gl_FragColor = vec4(clamp(col, 0.0, 1.0) * a, a);
  }
`;

function makeOrbitArcGroup(radius, tube, arcSpans, mat, ticksCount = 0, tickMat = null) {
  const grp = new THREE.Group();
  for (const [startDeg, lenDeg] of arcSpans) {
    const startRad = THREE.MathUtils.degToRad(startDeg);
    const lenRad = THREE.MathUtils.degToRad(lenDeg);
    const arc = new THREE.Mesh(
      new THREE.TorusGeometry(radius, tube, 10, 48, lenRad),
      mat,
    );
    arc.rotation.z = startRad;
    grp.add(arc);
  }
  if (ticksCount > 0 && tickMat) {
    const tickGeo = new THREE.BoxGeometry(tube * 2.1, tube * 5.2, tube * 1.4);
    for (let i = 0; i < ticksCount; i += 1) {
      const ang = (i / ticksCount) * Math.PI * 2;
      const tick = new THREE.Mesh(tickGeo, tickMat);
      tick.position.set(Math.cos(ang) * radius, Math.sin(ang) * radius, 0);
      tick.rotation.z = ang + Math.PI / 2;
      grp.add(tick);
    }
  }
  return grp;
}

function buildBuiltinSphere(astralPreset = false) {
  clearModel();
  state.baseRootRotY = 0.0;
  state.orbitYaw = 0.0;
  state.orbitPitch = 0.0;
  state.orbitTargetYaw = 0.0;
  state.orbitTargetPitch = 0.0;
  state.orbitHoldUntil = 0.0;
  const root = new THREE.Group();
  const coreGroup = new THREE.Group();
  coreGroup.position.set(0, 1.15, 0);
  root.add(coreGroup);

  const pal = STATE_PALETTE[state.aiState] || STATE_PALETTE.idle;
  const colPrimary = astralPreset ? new THREE.Color(0xa78bfa) : new THREE.Color(pal.primary);
  const colSecondary = astralPreset ? new THREE.Color(0xf472b6) : new THREE.Color(pal.secondary);
  const colAccent = astralPreset ? new THREE.Color(0x67e8f9) : new THREE.Color(pal.accent);

  // 1) Сердечник — сияющее квантовое ядро и гранёный кристалл
  const kernelMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colPrimary,
    emissiveIntensity: 1.8,
    roughness: 0.15,
    metalness: 0.2,
    transparent: true,
    opacity: 0.92,
  });
  const kernel = new THREE.Mesh(new THREE.OctahedronGeometry(0.056, 2), kernelMat);
  coreGroup.add(kernel);

  const innerCrystalGeo = new THREE.IcosahedronGeometry(0.118, 1);
  const innerCrystalMat = new THREE.MeshPhysicalMaterial({
    color: astralPreset ? 0x3b1f6e : 0x0c243d,
    emissive: colSecondary,
    emissiveIntensity: 0.45,
    roughness: 0.12,
    metalness: 0.65,
    clearcoat: 1.0,
    transparent: true,
    opacity: 0.52,
  });
  const innerCrystal = new THREE.Mesh(innerCrystalGeo, innerCrystalMat);
  coreGroup.add(innerCrystal);

  const innerEdgesMat = new THREE.LineBasicMaterial({
    color: colAccent,
    transparent: true,
    opacity: 0.72,
  });
  const innerEdges = new THREE.LineSegments(new THREE.EdgesGeometry(innerCrystalGeo), innerEdgesMat);
  innerCrystal.add(innerEdges);

  // 2) Плазменная сфера с живым процедурным шейдером Джарвиса под Ноя
  const plasmaUniforms = {
    uTime: { value: 0 },
    uSpeak: { value: 0 },
    uThink: { value: 0 },
    uPulse: { value: 0.5 },
    uColorA: { value: colPrimary.clone() },
    uColorB: { value: colSecondary.clone() },
    uColorC: { value: colAccent.clone() },
  };
  const plasmaMat = new THREE.ShaderMaterial({
    uniforms: plasmaUniforms,
    vertexShader: SPHERE_PLASMA_VERT,
    fragmentShader: SPHERE_PLASMA_FRAG,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const plasmaSphere = new THREE.Mesh(new THREE.SphereGeometry(0.195, 56, 40), plasmaMat);
  coreGroup.add(plasmaSphere);

  // 3) Геодезическая голографическая решётка вокруг плазмы
  const cageGeo = new THREE.IcosahedronGeometry(0.242, 2);
  const cageMat = new THREE.LineBasicMaterial({
    color: colPrimary,
    transparent: true,
    opacity: 0.28,
  });
  const cageLines = new THREE.LineSegments(new THREE.EdgesGeometry(cageGeo), cageMat);
  cageGeo.dispose();
  coreGroup.add(cageLines);

  // 4) Рой из 420 объёмных нейро-частиц
  const pCount = 420;
  const pPos = new Float32Array(pCount * 3);
  const pPhase = new Float32Array(pCount);
  const pSpeed = new Float32Array(pCount);
  const pSize = new Float32Array(pCount);
  const pMix = new Float32Array(pCount);
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < pCount; i += 1) {
    const yNorm = 1 - (i / (pCount - 1)) * 2;
    const rHor = Math.sqrt(Math.max(0, 1 - yNorm * yNorm));
    const theta = goldenAngle * i;
    const shellR = 0.145 + ((i * 37) % 100) / 100 * 0.21;
    pPos[i * 3 + 0] = Math.cos(theta) * rHor * shellR;
    pPos[i * 3 + 1] = yNorm * shellR;
    pPos[i * 3 + 2] = Math.sin(theta) * rHor * shellR;
    pPhase[i] = (i * 0.71) % (Math.PI * 2);
    pSpeed[i] = ((i % 2 === 0) ? 1 : -1) * (0.24 + ((i * 19) % 40) / 100);
    pSize[i] = 2.6 + ((i * 13) % 35) / 10;
    pMix[i] = ((i * 29) % 100) / 100;
  }
  const pGeo = new THREE.BufferGeometry();
  pGeo.setAttribute('position', new THREE.BufferAttribute(pPos, 3));
  pGeo.setAttribute('aPhase', new THREE.BufferAttribute(pPhase, 1));
  pGeo.setAttribute('aSpeed', new THREE.BufferAttribute(pSpeed, 1));
  pGeo.setAttribute('aSize', new THREE.BufferAttribute(pSize, 1));
  pGeo.setAttribute('aMix', new THREE.BufferAttribute(pMix, 1));
  const particleUniforms = {
    uTime: { value: 0 },
    uSpeak: { value: 0 },
    uThink: { value: 0 },
    uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 2) },
    uColorA: { value: colPrimary.clone() },
    uColorB: { value: colSecondary.clone() },
    uColorC: { value: colAccent.clone() },
  };
  const particleMat = new THREE.ShaderMaterial({
    uniforms: particleUniforms,
    vertexShader: SPHERE_PARTICLE_VERT,
    fragmentShader: SPHERE_PARTICLE_FRAG,
    transparent: true,
    depthWrite: false,
    toneMapped: false,
  });
  const particleCloud = new THREE.Points(pGeo, particleMat);
  coreGroup.add(particleCloud);

  // 5) Экваториальный 48-сегментный голосовой эквалайзер
  const eqRingGroup = new THREE.Group();
  const eqBars = [];
  const eqCount = 48;
  const eqBarGeo = new THREE.BoxGeometry(0.0055, 0.018, 0.0055);
  const eqBarMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colPrimary,
    emissiveIntensity: 1.5,
    roughness: 0.2,
    metalness: 0.1,
    transparent: true,
    opacity: 0.88,
  });
  const eqRadius = 0.285;
  for (let i = 0; i < eqCount; i += 1) {
    const ang = (i / eqCount) * Math.PI * 2;
    const barHolder = new THREE.Group();
    barHolder.rotation.z = ang;
    const bar = new THREE.Mesh(eqBarGeo, eqBarMat);
    bar.position.set(eqRadius, 0, 0);
    bar.rotation.z = Math.PI / 2;
    barHolder.add(bar);
    eqRingGroup.add(barHolder);
    eqBars.push({ bar, angle: ang, baseR: eqRadius });
  }
  eqRingGroup.rotation.x = 0.24;
  coreGroup.add(eqRingGroup);

  // 6) 4 прецизионных HUD-гироскопа и спутники
  const hudPrimaryMat = new THREE.MeshStandardMaterial({
    color: colPrimary,
    emissive: colPrimary,
    emissiveIntensity: 1.15,
    roughness: 0.22,
    metalness: 0.45,
    transparent: true,
    opacity: 0.86,
  });
  const hudSecondaryMat = new THREE.MeshStandardMaterial({
    color: colSecondary,
    emissive: colSecondary,
    emissiveIntensity: 1.0,
    roughness: 0.24,
    metalness: 0.4,
    transparent: true,
    opacity: 0.76,
  });
  const hudAccentMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colAccent,
    emissiveIntensity: 1.4,
    roughness: 0.18,
    metalness: 0.25,
    transparent: true,
    opacity: 0.90,
  });

  const ringA = makeOrbitArcGroup(
    0.318, 0.0042,
    [[12, 138], [192, 138]],
    hudPrimaryMat, 24, hudAccentMat,
  );
  ringA.rotation.set(0.45, 0.22, 0.0);
  const satA1 = new THREE.Mesh(new THREE.OctahedronGeometry(0.011, 0), hudAccentMat);
  satA1.position.set(0.318, 0, 0);
  const satA2 = new THREE.Mesh(new THREE.OctahedronGeometry(0.011, 0), hudAccentMat);
  satA2.position.set(-0.318, 0, 0);
  ringA.add(satA1, satA2);
  coreGroup.add(ringA);

  const ringB = makeOrbitArcGroup(
    0.356, 0.0036,
    [[0, 95], [120, 95], [240, 95]],
    hudSecondaryMat, 12, hudPrimaryMat,
  );
  ringB.rotation.set(-0.68, 0.55, 0.32);
  const satB = new THREE.Mesh(new THREE.SphereGeometry(0.0095, 12, 12), hudAccentMat);
  satB.position.set(0, 0.356, 0);
  ringB.add(satB);
  coreGroup.add(ringB);

  const ringC = makeOrbitArcGroup(
    0.388, 0.0028,
    [[25, 62], [115, 62], [205, 62], [295, 62]],
    hudAccentMat, 0, null,
  );
  ringC.rotation.set(0.82, -0.45, 0.15);
  coreGroup.add(ringC);

  // Внешний прицельный ореол HUD, следящий за курсором
  const reticleRing = makeOrbitArcGroup(
    0.415, 0.0024,
    [[18, 54], [108, 54], [198, 54], [288, 54]],
    hudPrimaryMat, 8, hudAccentMat,
  );
  coreGroup.add(reticleRing);

  // Декоративные энергетические дуги меридиана (у Арии — двойной перекрёстный обруч)
  const meridianA = new THREE.Mesh(
    new THREE.TorusGeometry(astralPreset ? 0.272 : 0.262, 0.0026, 8, 56, Math.PI * 1.15),
    hudSecondaryMat,
  );
  meridianA.rotation.y = Math.PI / 2;
  coreGroup.add(meridianA);

  activeRoot = root;
  scene.add(root);
  applyBuiltinCamera();

  state.mode = 'builtin';
  state.style = astralPreset ? 'aria-3d' : 'android';
  builtinRig = {
    isSphere: true,
    astralPreset,
    coreGroup,
    kernel,
    kernelMat,
    innerCrystal,
    innerCrystalMat,
    innerEdgesMat,
    plasmaSphere,
    plasmaUniforms,
    cageLines,
    cageMat,
    particleCloud,
    particleUniforms,
    eqRingGroup,
    eqBars,
    eqBarMat,
    ringA,
    ringB,
    ringC,
    reticleRing,
    meridianA,
    hudPrimaryMat,
    hudSecondaryMat,
    hudAccentMat,
  };
  updateTriangleCount();
}

// Совместимый псевдоним
function buildBuiltinAndroid(astralPreset = false) {
  return buildBuiltinSphere(astralPreset);
}

function applyBuiltinCamera() {
  if (!camera) return;
  if (state.cameraMode === 'full') {
    camera.position.set(0, 1.15, 3.22);
    camera.lookAt(0, 1.15, 0);
  } else if (state.cameraMode === 'bust') {
    camera.position.set(0, 1.15, 2.74);
    camera.lookAt(0, 1.15, 0);
  } else {
    // portrait: вся сфера и 4 орбитальных кольца полностью в кадре с запасом по краям
    camera.position.set(0, 1.15, 2.36);
    camera.lookAt(0, 1.15, 0);
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// УНИВЕРСАЛЬНАЯ КИНЕМАТИКА КОСТЕЙ + АВТО-РИГГИНГ СТАТИЧЕСКИХ HUMANOID GLB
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

const _tmpQ1 = new THREE.Quaternion();
const _tmpQ2 = new THREE.Quaternion();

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
  bone.parent.getWorldQuaternion(parentWorldQ);
  bone.getWorldQuaternion(boneWorldQ);
  const newWorldQ = qWorldDelta.multiply(boneWorldQ);
  bone.quaternion.copy(parentWorldQ.invert().multiply(newWorldQ)).normalize();
}

function relaxHumanoidArms(bones, root) {
  if (!bones || !root) return;
  root.updateMatrixWorld(true);
  const torsoCenterX = 0.0;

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

    const side = Math.abs(pArm.x - torsoCenterX) > 0.02
      ? Math.sign(pArm.x - torsoCenterX)
      : fallbackSide;

    // Если рука торчит в сторону (T/A-поза: боковое отклонение > ~16°), плавно опускаем её вдоль тела
    if (Math.abs(dir.x) > 0.24 || dir.y > -0.82) {
      const targetUpper = new THREE.Vector3(side * 0.16, -0.96, 0.11).normalize();
      orientBoneSegmentWorld(armNode, child, targetUpper, root);
    }

    // Естественный мягкий сгиб в локте вперёд и чуть внутрь, чтобы руки не висели палками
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
          if (fDir.dot(targetFore) < 0.96) {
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
  const raw = String(name || '').toLowerCase();
  const n = raw
    .replace(/^mixamorig[:_]?/, '')
    .replace(/^bip01[\s_]?/, '')
    .replace(/^j_bip_[clr]_/, (m) => (m.includes('_l_') ? 'left_' : (m.includes('_r_') ? 'right_' : '')))
    .replace(/^def[-_]/, '')
    .replace(/^cc_base_/, '');

  const isL = /(^|[._:\-\s])(l|left)([._:\-\s]|$)/.test(n)
    || n.startsWith('l_') || n.endsWith('_l') || n.endsWith('.l') || n.includes('left');
  const isR = /(^|[._:\-\s])(r|right)([._:\-\s]|$)/.test(n)
    || n.startsWith('r_') || n.endsWith('_r') || n.endsWith('.r') || n.includes('right');

  if (n.includes('finger') || n.includes('thumb') || n.includes('index') || n.includes('middle')
      || n.includes('ring') || n.includes('pinky') || n.includes('toe')) {
    return null;
  }

  if (/^(head|headtop|head_joint)$/.test(n) || (n.includes('head') && !n.includes('end') && !n.includes('top'))) return 'head';
  if (n.includes('neck')) return 'neck';
  if (n.includes('jaw')) return 'jaw';
  if (/^(spine2|spine02|upperchest|chest|torso|ribcage)/.test(n) || n.includes('upperchest') || n.includes('chest')) return 'chest';
  if (/^(spine1|spine01|spine)$/.test(n) || (n.includes('spine') && !n.includes('2'))) return 'spine';
  if ((n === 'hips' || n === 'pelvis' || n === 'root_hips' || n.includes('pelvis')) && !isL && !isR) return 'hips';

  if (isL && (n.includes('clavicle') || (n.includes('shoulder') && !n.includes('upper')))) return 'shoulderL';
  if (isR && (n.includes('clavicle') || (n.includes('shoulder') && !n.includes('upper')))) return 'shoulderR';

  if (isL && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm') || n.includes('elbow'))) return 'foreL';
  if (isR && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm') || n.includes('elbow'))) return 'foreR';

  if (isL && (n.includes('hand') || n.includes('wrist'))) return 'handL';
  if (isR && (n.includes('hand') || n.includes('wrist'))) return 'handR';

  if (isL && (n.includes('upperarm') || n.includes('upper_arm') || n.includes('bicep') || n === 'leftarm' || n === 'l_arm' || /(^|[._:\-\s])(arm_l|arm\.l|left_arm)$/.test(n))) return 'armL';
  if (isR && (n.includes('upperarm') || n.includes('upper_arm') || n.includes('bicep') || n === 'rightarm' || n === 'r_arm' || /(^|[._:\-\s])(arm_r|arm\.r|right_arm)$/.test(n))) return 'armR';

  if (isL && (n.includes('upleg') || n.includes('up_leg') || n.includes('thigh') || n.includes('upperleg') || n.includes('upper_leg'))) return 'thighL';
  if (isR && (n.includes('upleg') || n.includes('up_leg') || n.includes('thigh') || n.includes('upperleg') || n.includes('upper_leg'))) return 'thighR';

  if (isL && (n.includes('shin') || n.includes('calf') || n.includes('lowerleg') || n.includes('lower_leg') || n.includes('knee') || n === 'leftleg' || n === 'l_leg' || /(^|[._:\-\s])(leg_l|leg\.l|left_leg)$/.test(n))) return 'shinL';
  if (isR && (n.includes('shin') || n.includes('calf') || n.includes('lowerleg') || n.includes('lower_leg') || n.includes('knee') || n === 'rightleg' || n === 'r_leg' || /(^|[._:\-\s])(leg_r|leg\.r|right_leg)$/.test(n))) return 'shinR';

  if (isL && (n.includes('foot') || n.includes('ankle'))) return 'footL';
  if (isR && (n.includes('foot') || n.includes('ankle'))) return 'footR';

  return null;
}

function bindGlbSkeleton(root, relaxPose = true) {
  const rawBones = {};
  const morphTargets = [];

  root.traverse((obj) => {
    if (obj.isBone) {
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

  // Сперва расслабляем Т/А-позу в 3D-пространстве, затем фиксируем базовые кватернионы и мировые оси
  const tempMap = {};
  for (const [role, node] of Object.entries(rawBones)) {
    tempMap[role] = { node };
  }
  if (relaxPose && !mixer && Object.keys(rawBones).length > 0) {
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

  return {
    bones,
    morphTargets,
    hasBones: Object.keys(bones).length > 0,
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
  const vx = bx - ax;
  const vy = by - ay;
  const vz = bz - az;
  const wx = px - ax;
  const wy = py - ay;
  const wz = pz - az;
  const lenSq = vx * vx + vy * vy + vz * vz;
  if (lenSq < 1e-8) {
    return { dSq: wx * wx + wy * wy + wz * wz, t: 0.0 };
  }
  const t = Math.max(0.0, Math.min(1.0, (wx * vx + wy * vy + wz * vz) / lenSq));
  const cx = ax + t * vx - px;
  const cy = ay + t * vy - py;
  const cz = az + t * vz - pz;
  return { dSq: cx * cx + cy * cy + cz * cz, t };
}

/**
 * Автоматический процедурный скелет для статических человекоподобных .glb без костей:
 * анализирует геометрию (плечи, локти, кисти, колени, торс, голова) и переводит Mesh -> SkinnedMesh.
 */
function autoRigStaticHumanoid(root) {
  if (!root) return false;
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  if (box.isEmpty()) return false;
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  const H = size.y;
  if (H < 0.4 || H < Math.max(size.x, size.z) * 0.85) {
    return false;
  }

  const meshes = [];
  let totalVerts = 0;
  root.traverse((obj) => {
    if (obj.isMesh && !obj.isSkinnedMesh && obj.geometry && obj.geometry.attributes?.position) {
      meshes.push(obj);
      totalVerts += obj.geometry.attributes.position.count;
    }
  });
  if (!meshes.length || totalVerts < 120) return false;

  // Сбор выборки вершин в мировых координатах (после normalizeExternalRoot: minY ≈ 0, maxY ≈ H)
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
  let minArmX = 0;
  let maxArmX = 0;
  for (const [x, y] of samplePts) {
    const yn = (y - minY) / H;
    if (yn >= 0.36 && yn <= 0.86) {
      if (x < minArmX) minArmX = x;
      if (x > maxArmX) maxArmX = x;
    }
  }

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

    const outerYs = [];
    const outerZs = [];
    const outerXs = [];
    const shYs = [];
    const shZs = [];
    for (const [x, y, z] of samplePts) {
      const yn = (y - minY) / H;
      const sx = x * sideSign;
      if (sx > Math.max(shX * 1.15, reachX * 0.76) && yn >= 0.34 && yn <= 0.88) {
        outerXs.push(x);
        outerYs.push(y);
        outerZs.push(z);
      }
      if (sx >= shX * 0.82 && sx <= shX * 1.35 && yn >= 0.72 && yn <= 0.86 && Math.abs(z) < 0.16 * H) {
        shYs.push(y);
        shZs.push(z);
      }
    }

    const shoulder = new THREE.Vector3(
      sideSign * shX,
      medianSorted(shYs, minY + 0.795 * H),
      medianSorted(shZs, 0.0),
    );
    const hand = new THREE.Vector3(
      medianSorted(outerXs, sideSign * reachX * 0.90),
      medianSorted(outerYs, minY + 0.50 * H),
      medianSorted(outerZs, 0.02 * H),
    );
    const midX = (shoulder.x + hand.x) * 0.5;
    const midY = (shoulder.y + hand.y) * 0.5;
    const midZ = (shoulder.z + hand.z) * 0.5;

    const elbXs = [];
    const elbYs = [];
    const elbZs = [];
    for (const [x, y, z] of samplePts) {
      if (x * sideSign <= shX * 0.98) continue;
      const dx = x - midX;
      const dy = y - midY;
      const dz = z - midZ;
      if (dx * dx + dy * dy + dz * dz < (0.12 * H) ** 2) {
        elbXs.push(x);
        elbYs.push(y);
        elbZs.push(z);
      }
    }
    const elbow = new THREE.Vector3(
      0.5 * midX + 0.5 * medianSorted(elbXs, midX),
      0.5 * midY + 0.5 * medianSorted(elbYs, midY),
      0.5 * midZ + 0.5 * medianSorted(elbZs, midZ),
    );
    return { shoulder, elbow, hand };
  };

  // Определяем левую и правую руку по знаку X в мировой системе
  const armNeg = detectArmChain(-1, Math.abs(minArmX));
  const armPos = detectArmChain(+1, Math.abs(maxArmX));

  // Ноги и центр головы
  const legLXs = [];
  const legRXs = [];
  const legZs = [];
  const headZs = [];
  const chestZs = [];
  for (const [x, y, z] of samplePts) {
    const yn = (y - minY) / H;
    if (yn >= 0.08 && yn <= 0.44) {
      if (x < -0.015 * H) legLXs.push(x);
      else if (x > 0.015 * H) legRXs.push(x);
      legZs.push(z);
    } else if (yn >= 0.85) {
      headZs.push(z);
    } else if (yn >= 0.68 && yn <= 0.78 && Math.abs(x) < shX) {
      chestZs.push(z);
    }
  }

  const legXL = THREE.MathUtils.clamp(medianSorted(legLXs, -0.075 * H), -0.14 * H, -0.04 * H);
  const legXR = THREE.MathUtils.clamp(medianSorted(legRXs, 0.075 * H), 0.04 * H, 0.14 * H);
  const legZ = medianSorted(legZs, 0.0);
  const chestZ = medianSorted(chestZs, 0.0);
  const headZ = medianSorted(headZs, 0.0);

  const hipsY = minY + 0.50 * H;
  const waistY = minY + 0.60 * H;
  const chestY = minY + 0.72 * H;
  const neckY = minY + 0.808 * H;
  const headBaseY = minY + 0.842 * H;
  const kneeY = minY + 0.27 * H;
  const ankleY = minY + 0.055 * H;

  // Создаём 19-костный скелет: индексы 0..18
  const boneNames = [
    'Hips',         // 0
    'Spine',        // 1
    'Chest',        // 2
    'Neck',         // 3
    'Head',         // 4
    'LeftShoulder', // 5 (+X в мировой системе перед лицом персонажа)
    'LeftArm',      // 6
    'LeftForeArm',  // 7
    'LeftHand',     // 8
    'RightShoulder',// 9 (-X)
    'RightArm',     // 10
    'RightForeArm', // 11
    'RightHand',    // 12
    'LeftUpLeg',    // 13 (+X)
    'LeftLeg',      // 14
    'LeftFoot',     // 15
    'RightUpLeg',   // 16 (-X)
    'RightLeg',     // 17
    'RightFoot',    // 18
  ];
  const bones = boneNames.map((nm) => {
    const b = new THREE.Bone();
    b.name = nm;
    return b;
  });

  const worldPositions = [
    new THREE.Vector3(0, hipsY, legZ * 0.5),                                  // 0 Hips
    new THREE.Vector3(0, waistY, chestZ * 0.6),                               // 1 Spine
    new THREE.Vector3(0, chestY, chestZ),                                     // 2 Chest
    new THREE.Vector3(0, neckY, (chestZ + headZ) * 0.5),                      // 3 Neck
    new THREE.Vector3(0, headBaseY, headZ),                                   // 4 Head
    new THREE.Vector3(armPos.shoulder.x * 0.45, chestY + 0.055 * H, armPos.shoulder.z * 0.5), // 5 LeftShoulder (+X)
    armPos.shoulder.clone(),                                                  // 6 LeftArm (+X)
    armPos.elbow.clone(),                                                     // 7 LeftForeArm (+X)
    armPos.hand.clone(),                                                      // 8 LeftHand (+X)
    new THREE.Vector3(armNeg.shoulder.x * 0.45, chestY + 0.055 * H, armNeg.shoulder.z * 0.5), // 9 RightShoulder (-X)
    armNeg.shoulder.clone(),                                                  // 10 RightArm (-X)
    armNeg.elbow.clone(),                                                     // 11 RightForeArm (-X)
    armNeg.hand.clone(),                                                      // 12 RightHand (-X)
    new THREE.Vector3(legXR, hipsY - 0.025 * H, legZ),                        // 13 LeftUpLeg (+X)
    new THREE.Vector3(legXR, kneeY, legZ),                                    // 14 LeftLeg (+X)
    new THREE.Vector3(legXR, ankleY, legZ),                                   // 15 LeftFoot (+X)
    new THREE.Vector3(legXL, hipsY - 0.025 * H, legZ),                        // 16 RightUpLeg (-X)
    new THREE.Vector3(legXL, kneeY, legZ),                                    // 17 RightLeg (-X)
    new THREE.Vector3(legXL, ankleY, legZ),                                   // 18 RightFoot (-X)
  ];

  const parentIdx = [-1, 0, 1, 2, 3, 2, 5, 6, 7, 2, 9, 10, 11, 0, 13, 14, 0, 16, 17];
  root.add(bones[0]);
  for (let i = 1; i < bones.length; i += 1) {
    bones[parentIdx[i]].add(bones[i]);
  }

  // Ставим локальные позиции костей строго по обратным матрицам родителей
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
    const w = new Float32Array(19);

    // 1) Проверка принадлежности руки в 3D (не цепляет торс и колчан/меч за спиной!)
    let armHandled = false;
    const checkSideArm = (armChain, shIdx, upperIdx, foreIdx, handIdx, sideSign) => {
      const sx = vx * sideSign;
      const shAbsX = Math.abs(armChain.shoulder.x);
      if (sx <= shAbsX * 0.78) return false;
      const minArmY = Math.min(armChain.hand.y, armChain.elbow.y, armChain.shoulder.y) - 0.11 * H;
      const maxArmY = armChain.shoulder.y + 0.11 * H;
      if (vy < minArmY || vy > maxArmY) return false;

      const s1 = distToSegment3DSq(
        vx, vy, vz,
        armChain.shoulder.x, armChain.shoulder.y, armChain.shoulder.z,
        armChain.elbow.x, armChain.elbow.y, armChain.elbow.z,
      );
      const s2 = distToSegment3DSq(
        vx, vy, vz,
        armChain.elbow.x, armChain.elbow.y, armChain.elbow.z,
        armChain.hand.x, armChain.hand.y, armChain.hand.z,
      );
      const useSecond = s2.dSq < s1.dSq;
      const bestDSq = useSecond ? s2.dSq : s1.dSq;
      if (bestDSq > armRadSq) return false;

      const dist = Math.sqrt(bestDSq);
      const tTotal = useSecond ? (0.5 + 0.5 * s2.t) : (0.5 * s1.t);
      const dxOut = sx - shAbsX;
      const armMask = smoothstep(-0.022 * H, 0.032 * H, dxOut)
        * (1.0 - smoothstep(armRad * 0.65, armRad, dist));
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

    if (vx >= 0) {
      armHandled = checkSideArm(armPos, 5, 6, 7, 8, 1);
    } else {
      armHandled = checkSideArm(armNeg, 9, 10, 11, 12, -1);
    }

    if (!armHandled) {
      if (yn >= 0.48) {
        // Голова / Шея / Грудь / Поясница / Таз
        const wHead = smoothstep(0.818, 0.865, yn);
        const wNeck = smoothstep(0.775, 0.812, yn) * (1.0 - wHead);
        const wChest = smoothstep(0.625, 0.725, yn) * (1.0 - smoothstep(0.785, 0.835, yn));
        const wSpine = smoothstep(0.525, 0.605, yn) * (1.0 - smoothstep(0.645, 0.725, yn));
        const wHips = 1.0 - smoothstep(0.525, 0.615, yn);

        w[4] += wHead;
        w[3] += wNeck;
        w[2] += wChest;
        w[1] += wSpine;
        w[0] += wHips;
      } else {
        // Ноги + центральный шов плаща/туники (при |x| < 0.03*H привязка к тазу)
        const sidePos = smoothstep(-0.038 * H, 0.038 * H, vx);
        const sideNeg = 1.0 - sidePos;
        const centerSkirt = (1.0 - smoothstep(0.015 * H, 0.055 * H, Math.abs(vx)))
          * smoothstep(0.28, 0.48, yn) * 0.45;

        const wHipTop = smoothstep(0.415, 0.49, yn);
        const wFoot = 1.0 - smoothstep(0.055, 0.105, yn);
        const wShin = smoothstep(0.055, 0.105, yn) * (1.0 - smoothstep(0.245, 0.305, yn));
        const wThigh = Math.max(0.0, (1.0 - wHipTop) * (1.0 - wFoot - wShin));

        w[0] += wHipTop + centerSkirt;
        const legScale = Math.max(0.0, 1.0 - wHipTop - centerSkirt);
        w[13] += legScale * sidePos * wThigh;
        w[14] += legScale * sidePos * wShin;
        w[15] += legScale * sidePos * wFoot;
        w[16] += legScale * sideNeg * wThigh;
        w[17] += legScale * sideNeg * wShin;
        w[18] += legScale * sideNeg * wFoot;
      }
    }

    // Отбираем 4 самые сильные кости и нормируем сумму весов строго до 1.0
    const bestIdx = [0, 0, 0, 0];
    const bestVal = [0, 0, 0, 0];
    for (let bi = 0; bi < 19; bi += 1) {
      const val = w[bi];
      if (val <= 1e-4) continue;
      for (let slot = 0; slot < 4; slot += 1) {
        if (val > bestVal[slot]) {
          for (let sh = 3; sh > slot; sh -= 1) {
            bestVal[sh] = bestVal[sh - 1];
            bestIdx[sh] = bestIdx[sh - 1];
          }
          bestVal[slot] = val;
          bestIdx[slot] = bi;
          break;
        }
      }
    }
    const sum = bestVal[0] + bestVal[1] + bestVal[2] + bestVal[3];
    if (sum <= 1e-6) {
      return [[0, 0, 0, 0], [1, 0, 0, 0]];
    }
    return [
      bestIdx,
      [bestVal[0] / sum, bestVal[1] / sum, bestVal[2] / sum, bestVal[3] / sum],
    ];
  };

  // Заменяем обычные Mesh на SkinnedMesh и привязываем к общему скелету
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
      skinIndices[o + 0] = idxs[0];
      skinIndices[o + 1] = idxs[1];
      skinIndices[o + 2] = idxs[2];
      skinIndices[o + 3] = idxs[3];
      skinWeights[o + 0] = wts[0];
      skinWeights[o + 1] = wts[1];
      skinWeights[o + 2] = wts[2];
      skinWeights[o + 3] = wts[3];
    }

    geom.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(skinIndices, 4));
    geom.setAttribute('skinWeight', new THREE.Float32BufferAttribute(skinWeights, 4));

    const skinned = new THREE.SkinnedMesh(geom, oldMesh.material);
    skinned.name = oldMesh.name;
    skinned.position.copy(oldMesh.position);
    skinned.rotation.copy(oldMesh.rotation);
    skinned.quaternion.copy(oldMesh.quaternion);
    skinned.scale.copy(oldMesh.scale);
    skinned.castShadow = oldMesh.castShadow;
    skinned.receiveShadow = oldMesh.receiveShadow;
    skinned.visible = oldMesh.visible;
    skinned.frustumCulled = false;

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
    }
    skinned.updateMatrixWorld(true);
    skinned.bind(skeleton, skinned.matrixWorld.clone());
    if (oldMesh.geometry && oldMesh.geometry !== geom) {
      oldMesh.geometry.dispose();
    }
  }

  return true;
}

function bindVrmBones(vrm) {
  if (!vrm || !vrm.humanoid) return null;
  const hum = vrm.humanoid;
  const mapping = {
    hips: 'hips',
    spine: 'spine',
    chest: 'upperChest',
    neck: 'neck',
    head: 'head',
    jaw: 'jaw',
    shoulderL: 'leftShoulder',
    shoulderR: 'rightShoulder',
    armL: 'leftUpperArm',
    armR: 'rightUpperArm',
    foreL: 'leftLowerArm',
    foreR: 'rightLowerArm',
    handL: 'leftHand',
    handR: 'rightHand',
    thighL: 'leftUpperLeg',
    thighR: 'rightUpperLeg',
    shinL: 'leftLowerLeg',
    shinR: 'rightLowerLeg',
    footL: 'leftFoot',
    footR: 'rightFoot',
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
  return { bones, hasBones: Object.keys(bones).length > 0 };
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
      // fallback below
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
    targetY = box.min.y + height * 0.50;
    radius = Math.max(size.x * 0.62, height * 0.54);
  } else if (state.cameraMode === 'bust') {
    targetY = chestPos ? chestPos.y - height * 0.02 : (box.min.y + height * 0.66);
    radius = height * 0.30;
    if (headPos) targetX = headPos.x;
  } else {
    if (headPos) {
      targetX = headPos.x;
      targetY = headPos.y + height * 0.028;
      radius = Math.max(0.20, height * 0.17);
    } else {
      targetY = box.min.y + height * 0.84;
      radius = height * 0.18;
    }
  }

  const halfFov = THREE.MathUtils.degToRad(camera.fov * 0.5);
  const dist = Math.max(0.45, (radius / Math.tan(halfFov)) * 1.18);
  camera.position.set(targetX, targetY + height * 0.012, center.z + dist);
  camera.lookAt(targetX, targetY, center.z);
}

function pickEmbeddedIdleClip(animations) {
  if (!animations || !animations.length) return null;
  for (const clip of animations) {
    if (!clip || (clip.duration || 0) < 0.35) continue;
    const nm = String(clip.name || '').toLowerCase();
    if (/(idle|breath|stand|wait|pose_idle)/.test(nm)) {
      return clip;
    }
  }
  return null;
}

async function loadExternalModel(url, _kindHint = 'auto') {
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
      vrmRig = bindVrmBones(vrm);
    } else {
      activeRoot = gltf.scene;
      state.mode = 'glb';
      normalizeExternalRoot(activeRoot);
      const idleClip = pickEmbeddedIdleClip(gltf.animations);
      if (idleClip) {
        mixer = new THREE.AnimationMixer(activeRoot);
        mixer.clipAction(idleClip).play();
      }
      glbRig = bindGlbSkeleton(activeRoot, true);
      if (!glbRig.hasBones) {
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
    }

    scene.add(activeRoot);
    state.baseRootRotY = activeRoot.rotation.y || 0.0;
    state.orbitYaw = 0.0;
    state.orbitPitch = 0.0;
    state.orbitTargetYaw = 0.0;
    state.orbitTargetPitch = 0.0;
    state.orbitHoldUntil = 0.0;
    groundShadow = createGroundShadow();
    scene.add(groundShadow);

    fitCameraToObject(activeRoot);
    updateTriangleCount();
    return {
      ok: true,
      mode: state.mode,
      triangles: state.triangles,
      hasBones: Boolean((glbRig && glbRig.hasBones) || (vrmRig && vrmRig.hasBones)),
      autoRigged: Boolean(glbRig && glbRig.autoRigged),
    };
  } catch (err) {
    state.error = String(err || 'Model load error');
    buildBuiltinSphere(state.style === 'aria-3d');
    return { ok: false, error: state.error };
  }
}

function applyAccentColor() {
  const pal = STATE_PALETTE[state.aiState] || STATE_PALETTE.idle;
  const hex = STATE_HEX[state.aiState] || STATE_HEX.idle;
  if (rimLight) rimLight.color.setHex(hex);
  if (builtinRig && builtinRig.isSphere) {
    const isAstral = Boolean(builtinRig.astralPreset);
    const pCol = (isAstral && state.aiState === 'idle') ? 0xa78bfa : pal.primary;
    const sCol = (isAstral && state.aiState === 'idle') ? 0xf472b6 : pal.secondary;
    const aCol = (isAstral && state.aiState === 'idle') ? 0x67e8f9 : pal.accent;

    builtinRig.plasmaUniforms.uColorA.value.setHex(pCol);
    builtinRig.plasmaUniforms.uColorB.value.setHex(sCol);
    builtinRig.plasmaUniforms.uColorC.value.setHex(aCol);
    builtinRig.particleUniforms.uColorA.value.setHex(pCol);
    builtinRig.particleUniforms.uColorB.value.setHex(sCol);
    builtinRig.particleUniforms.uColorC.value.setHex(aCol);

    builtinRig.kernelMat.color.setHex(aCol);
    builtinRig.kernelMat.emissive.setHex(pCol);
    builtinRig.innerCrystalMat.emissive.setHex(sCol);
    builtinRig.innerEdgesMat.color.setHex(aCol);
    builtinRig.cageMat.color.setHex(pCol);
    builtinRig.eqBarMat.color.setHex(aCol);
    builtinRig.eqBarMat.emissive.setHex(pCol);
    builtinRig.hudPrimaryMat.color.setHex(pCol);
    builtinRig.hudPrimaryMat.emissive.setHex(pCol);
    builtinRig.hudSecondaryMat.color.setHex(sCol);
    builtinRig.hudSecondaryMat.emissive.setHex(sCol);
    builtinRig.hudAccentMat.color.setHex(aCol);
    builtinRig.hudAccentMat.emissive.setHex(aCol);
  }
}

function stepSphereRig(nowS, pointerActive) {
  const rig = builtinRig;
  if (!rig || !rig.isSphere) return;

  const isThink = state.aiState === 'thinking' ? 1.0 : 0.0;
  const isAct = state.aiState === 'acting' ? 1.0 : 0.0;
  const isListen = state.aiState === 'listening' ? 1.0 : 0.0;
  const isHappy = state.emotion === 'happy' ? 1.0 : 0.0;
  const isCurious = state.emotion === 'curious' ? 1.0 : 0.0;
  const speedMult = 1.0 + isThink * 0.85 + isAct * 1.15 + (state.speaking ? 0.55 : 0.0);

  const floatY = Math.sin(nowS * 1.45) * 0.014 + Math.cos(nowS * 0.72) * 0.006 + isHappy * 0.012;
  const nodScale = 1.0 + Math.sin(state.nodImpulse * Math.PI) * 0.075;
  const breathScale = 1.0 + Math.sin(nowS * 1.8) * 0.016 + state.mouth * 0.065 + isListen * 0.025;

  rig.coreGroup.position.y = 1.15 + floatY;
  rig.coreGroup.scale.setScalar(nodScale);
  rig.coreGroup.rotation.y = state.orbitYaw;
  rig.coreGroup.rotation.x = state.orbitPitch;

  // Плазменный шейдер и частицы
  rig.plasmaUniforms.uTime.value = nowS;
  rig.plasmaUniforms.uSpeak.value = state.mouth;
  rig.plasmaUniforms.uThink.value = isThink * 0.8 + isAct * 1.0;
  rig.plasmaUniforms.uPulse.value = 0.5 + 0.5 * Math.sin(nowS * 3.1) + state.nodImpulse * 0.5;
  rig.plasmaSphere.scale.setScalar(breathScale);
  rig.plasmaSphere.rotation.y = nowS * 0.35 * speedMult;
  rig.plasmaSphere.rotation.x = Math.sin(nowS * 0.42) * 0.18;

  rig.particleUniforms.uTime.value = nowS;
  rig.particleUniforms.uSpeak.value = state.mouth;
  rig.particleUniforms.uThink.value = isThink * 0.9 + isAct * 1.1;

  // Внутренний кристаллический сердечник
  rig.kernel.rotation.y = -nowS * 0.95 * speedMult;
  rig.kernel.rotation.x = nowS * 0.62 * speedMult;
  rig.kernel.scale.setScalar(1.0 + state.mouth * 0.38 + Math.sin(nowS * 4.5) * 0.08);
  rig.kernelMat.emissiveIntensity = 1.45 + state.mouth * 1.35 + Math.sin(nowS * 3.6) * 0.35;

  rig.innerCrystal.rotation.y = nowS * 0.48 * speedMult;
  rig.innerCrystal.rotation.z = Math.sin(nowS * 0.55) * 0.32;

  // Геодезическая оболочка
  rig.cageLines.rotation.y = -nowS * 0.22 * speedMult;
  rig.cageLines.rotation.x = Math.cos(nowS * 0.31) * 0.25;
  rig.cageLines.scale.setScalar(1.0 + state.mouth * 0.075 + isListen * 0.035);
  rig.cageMat.opacity = 0.22 + state.mouth * 0.28 + isThink * 0.15 + state.nodImpulse * 0.2;

  // Эквалайзер из 48 лучей вокруг сферы
  const lookYaw = state.lookX * (pointerActive ? 0.32 : 0.12);
  const lookPitch = state.lookY * (pointerActive ? 0.24 : 0.09);
  rig.eqRingGroup.rotation.y = lookYaw * 0.65 + Math.sin(nowS * 0.45) * 0.12;
  rig.eqRingGroup.rotation.x = 0.22 - lookPitch * 0.55 + isCurious * 0.16;
  rig.eqRingGroup.rotation.z = nowS * 0.18 * speedMult;

  for (let i = 0; i < rig.eqBars.length; i += 1) {
    const eb = rig.eqBars[i];
    const hWave = (
      0.55
      + 0.35 * Math.sin(nowS * 12.0 + eb.angle * 5.0)
      + 0.28 * Math.cos(nowS * 19.0 - eb.angle * 3.0)
      + 0.18 * Math.sin(nowS * 7.5 + eb.angle * 8.0)
    );
    const idleRipple = 0.28 + 0.16 * Math.sin(nowS * 2.4 + eb.angle * 4.0);
    const amp = state.speaking
      ? Math.max(0.35, idleRipple + state.mouth * 2.55 * Math.max(0.15, hWave))
      : (isListen ? 0.45 + 0.30 * Math.max(0.0, Math.sin(nowS * 4.2 - eb.angle)) : idleRipple);
    eb.bar.scale.y = amp;
    eb.bar.position.x = eb.baseR + (amp - 1.0) * 0.009;
  }

  // Гироскопические HUD-кольца
  rig.ringA.rotation.z = nowS * 0.58 * speedMult;
  rig.ringA.rotation.x = 0.48 - lookPitch * 0.45 + Math.sin(nowS * 0.6) * 0.14;
  rig.ringA.rotation.y = lookYaw * 0.55 + Math.cos(nowS * 0.4) * 0.18;

  rig.ringB.rotation.z = -nowS * 0.74 * speedMult;
  rig.ringB.rotation.x = -0.68 + Math.sin(nowS * 0.52) * 0.22 + isCurious * 0.22;
  rig.ringB.rotation.y = 0.42 + Math.cos(nowS * 0.48) * 0.24;

  rig.ringC.rotation.z = nowS * 0.42 * speedMult;
  rig.ringC.rotation.y = -0.45 + lookYaw * 0.75;
  rig.ringC.rotation.x = 0.80 - lookPitch * 0.65;

  rig.reticleRing.rotation.z = -nowS * 0.25 + (pointerActive ? state.lookX * 0.35 : 0);
  rig.reticleRing.rotation.y = lookYaw * 0.85;
  rig.reticleRing.rotation.x = -lookPitch * 0.85;

  rig.meridianA.rotation.x = nowS * 0.66 * speedMult;
  rig.meridianA.rotation.y = Math.PI / 2 + Math.sin(nowS * 0.5) * 0.3;
}

/**
 * Процедурная генерация живых движений человека/андроида по суставам:
 * ноги прочно стоят на земле (компенсация колен и стоп), грудь дышит,
 * руки естественным образом жестикулируют при разговоре и думают в thinking-режиме.
 */
function stepHumanoidBones(bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ) {
  if (!bones) return;
  const isThink = state.aiState === 'thinking';
  const isListen = state.aiState === 'listening';
  const isActing = state.aiState === 'acting';
  const isConfirm = state.aiState === 'waiting_confirm';
  const isHappy = state.emotion === 'happy';
  const isCurious = state.emotion === 'curious';
  const sp = state.speaking ? Math.max(0.2, state.speakLevel) : 0.0;
  const nodTap = Math.sin(state.nodImpulse * Math.PI) * state.nodImpulse;

  // 1) Центр тяжести и перенос веса (без отрыва стоп от пола!)
  const shiftPhase = nowS * (isActing ? 0.95 : 0.52);
  const weightShift = Math.sin(shiftPhase) * 0.011 + Math.cos(nowS * 0.27) * 0.004;
  const kneeBounce = Math.abs(Math.sin(shiftPhase)) * 0.022 + (isHappy ? Math.abs(Math.sin(nowS * 2.8)) * 0.025 : 0.0);

  if (bones.hips) {
    bones.hips.node.position.x = bones.hips.basePos.x + weightShift;
    bones.hips.node.position.y = bones.hips.basePos.y - kneeBounce * 0.08;
    applyWorldPoseDelta(
      bones.hips,
      isListen ? 0.025 : (isActing ? 0.035 : 0.0),
      Math.sin(shiftPhase) * 0.045 + torsoTurnY * 0.22,
      Math.sin(shiftPhase) * 0.028,
    );
  }

  // Лёгкий перенос веса на ноги с компенсацией стоп, чтобы подошвы оставались на полу (y=0)
  const legBendL = 0.03 + Math.max(0, Math.sin(shiftPhase)) * 0.045 + kneeBounce * 0.4;
  const legBendR = 0.03 + Math.max(0, -Math.sin(shiftPhase)) * 0.045 + kneeBounce * 0.4;
  if (bones.thighL) applyWorldPoseDelta(bones.thighL, -legBendL * 0.5, 0.03, 0.02);
  if (bones.shinL) applyWorldPoseDelta(bones.shinL, legBendL, 0, 0);
  if (bones.footL) applyWorldPoseDelta(bones.footL, -legBendL * 0.5, 0, 0);

  if (bones.thighR) applyWorldPoseDelta(bones.thighR, -legBendR * 0.5, -0.03, -0.02);
  if (bones.shinR) applyWorldPoseDelta(bones.shinR, legBendR, 0, 0);
  if (bones.footR) applyWorldPoseDelta(bones.footR, -legBendR * 0.5, 0, 0);

  // 2) Позвоночник и грудная клетка (дыхание и осанка)
  const leanFwd = isListen ? 0.055 : (isActing ? 0.045 : (isThink ? -0.025 : 0.0)) + sp * 0.025;
  if (bones.spine) {
    applyWorldPoseDelta(
      bones.spine,
      breathCycle * 0.022 + leanFwd * 0.55,
      torsoTurnY * 0.38 - Math.sin(shiftPhase) * 0.03,
      torsoTiltZ * 0.45 - Math.sin(shiftPhase) * 0.022,
    );
  }
  if (bones.chest) {
    applyWorldPoseDelta(
      bones.chest,
      breathCycle * 0.034 + leanFwd * 0.45,
      torsoTurnY * 0.45 + (sp > 0 ? Math.sin(nowS * 1.9) * 0.045 * sp : 0),
      torsoTiltZ * 0.55,
    );
  }

  // 3) Плечи, руки, локти и кисти — выразительные живые жесты
  // Левая рука (+X стороны) и правая рука (-X стороны): в мировой системе +X влево для персонажа ->
  // поднятие руки вперёд = поворот вокруг -X? Нет: по правилу правой руки вокруг +X палец вдоль -Y поворачивается в -Z (назад),
  // поэтому поворот вокруг +X с ОТРИЦАТЕЛЬНЫМ углом выносит руку ВПЕРЁД (+Z)!
  // Проверяется однозначно: (0, -1, 0) rotated around (+1, 0, 0) by -theta -> (0, -cos, +sin)!
  // А отведение в сторону (+X для левой руки): вокруг +Z с ПОЛОЖИТЕЛЬНЫМ углом: (0, -1, 0) rot +Z by +theta -> (+sin, -cos, 0)!
  const breathArm = breathCycle * 0.045;
  const idleDriftL = Math.sin(nowS * 0.85) * 0.045;
  const idleDriftR = Math.cos(nowS * 0.78) * 0.045;

  // Базовое расслабление
  let armLFwd = 0.06 + breathArm * 0.4 + idleDriftL;
  let armLOut = 0.04 + breathArm * 0.5;
  let armLYaw = 0.05;
  let foreLFlex = 0.24 + Math.sin(nowS * 0.9) * 0.05;
  let handLWave = Math.sin(nowS * 1.1) * 0.06;

  let armRFwd = 0.06 + breathArm * 0.4 + idleDriftR;
  let armROut = 0.04 + breathArm * 0.5;
  let armRYaw = 0.05;
  let foreRFlex = 0.24 + Math.cos(nowS * 0.85) * 0.05;
  let handRWave = Math.cos(nowS * 1.05) * 0.06;

  if (sp > 0.05) {
    // Разговорная жестикуляция: поочерёдное подчёркивание фраз руками и кистями
    const gL = Math.sin(nowS * 2.8) * 0.5 + 0.5;
    const gR = Math.cos(nowS * 2.3 + 0.8) * 0.5 + 0.5;
    armLFwd += sp * (0.18 + 0.16 * gL);
    armLOut += sp * (0.08 + 0.09 * Math.sin(nowS * 1.9));
    armLYaw += sp * (0.16 * Math.sin(nowS * 2.1));
    foreLFlex += sp * (0.48 + 0.30 * gL);
    handLWave += sp * (0.28 * Math.sin(nowS * 4.2));

    armRFwd += sp * (0.20 + 0.18 * gR);
    armROut += sp * (0.08 + 0.09 * Math.cos(nowS * 1.7));
    armRYaw += sp * (0.16 * Math.cos(nowS * 2.0));
    foreRFlex += sp * (0.52 + 0.32 * gR);
    handRWave += sp * (0.30 * Math.cos(nowS * 4.5));
  } else if (isThink) {
    // Задумчивая поза: правая рука поднимается ближе к груди/подбородку, левая чуть согнута
    armRFwd = 0.48 + Math.sin(nowS * 0.9) * 0.04;
    armROut = -0.10;
    armRYaw = -0.28;
    foreRFlex = 1.28 + Math.sin(nowS * 1.1) * 0.05;
    handRWave = 0.18;

    armLFwd = 0.18;
    armLOut = -0.02;
    armLYaw = -0.22;
    foreLFlex = 0.62;
  } else if (isListen) {
    armLFwd = 0.12 + breathArm * 0.3;
    armRFwd = 0.12 + breathArm * 0.3;
    foreLFlex = 0.36;
    foreRFlex = 0.36;
  } else if (isActing || isConfirm) {
    armLFwd = 0.22 + Math.sin(nowS * 2.1) * 0.08;
    armRFwd = 0.22 + Math.cos(nowS * 2.1) * 0.08;
    armLOut = 0.10;
    armROut = 0.10;
    foreLFlex = 0.54 + Math.sin(nowS * 2.4) * 0.10;
    foreRFlex = 0.54 + Math.cos(nowS * 2.4) * 0.10;
  }

  if (nodTap > 0.02) {
    // Дружелюбный лёгкий жест рукой при клике
    armRFwd += nodTap * 0.24;
    armROut += nodTap * 0.18;
    foreRFlex += nodTap * 0.48;
  }

  if (bones.shoulderL) applyWorldPoseDelta(bones.shoulderL, 0, 0, breathCycle * 0.028 + sp * 0.03);
  if (bones.shoulderR) applyWorldPoseDelta(bones.shoulderR, 0, 0, -breathCycle * 0.028 - sp * 0.03);

  if (bones.armL) applyWorldPoseDelta(bones.armL, -armLFwd, armLYaw, armLOut);
  if (bones.foreL) applyWorldPoseDelta(bones.foreL, -foreLFlex, 0.08, -0.05);
  if (bones.handL) applyWorldPoseDelta(bones.handL, -handLWave * 0.4, handLWave * 0.5, handLWave);

  if (bones.armR) applyWorldPoseDelta(bones.armR, -armRFwd, -armRYaw, -armROut);
  if (bones.foreR) applyWorldPoseDelta(bones.foreR, -foreRFlex, -0.08, 0.05);
  if (bones.handR) applyWorldPoseDelta(bones.handR, -handRWave * 0.4, -handRWave * 0.5, -handRWave);

  // 4) Шея, голова и челюсть
  const headPitch = swayX + (isThink ? -0.07 : (isListen ? 0.04 : (state.emotion === 'focused' ? 0.035 : 0.0)));
  const headYaw = swayY + (pointerActive ? state.lookX * 0.12 : 0.0);
  const headRoll = isCurious
    ? 0.11 + Math.sin(nowS * 0.8) * 0.015
    : (isThink ? -0.065 + Math.sin(nowS * 0.77) * 0.022 : Math.sin(nowS * 0.59) * 0.028);

  if (bones.neck) {
    applyWorldPoseDelta(bones.neck, headPitch * 0.35, headYaw * 0.38, headRoll * 0.35);
  }
  if (bones.head) {
    applyWorldPoseDelta(bones.head, headPitch * 0.72, headYaw * 0.78, headRoll * 0.72);
  }
  if (bones.jaw) {
    applyWorldPoseDelta(bones.jaw, state.mouth * 0.24, 0, 0);
  }
}

function stepLiveness(nowS, dt) {
  // Двухфазное моргание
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

  // Саккады и слежение за курсором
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

  if (nowS >= state.orbitHoldUntil) {
    const decay = Math.max(0.0, 1.0 - dt * 3.0);
    state.orbitTargetYaw *= decay;
    state.orbitTargetPitch *= decay;
    if (Math.abs(state.orbitTargetYaw) < 0.002) state.orbitTargetYaw = 0.0;
    if (Math.abs(state.orbitTargetPitch) < 0.002) state.orbitTargetPitch = 0.0;
  }
  state.orbitYaw += (state.orbitTargetYaw - state.orbitYaw) * Math.min(1.0, dt * 12.0);
  state.orbitPitch += (state.orbitTargetPitch - state.orbitPitch) * Math.min(1.0, dt * 12.0);
  const nodAngle = Math.sin(state.nodImpulse * Math.PI * 2.0) * state.nodImpulse * 0.15;

  // Многочастотный слоговый липсинк
  const syllableEnv = Math.max(
    0.08,
    0.58 + 0.26 * Math.sin(nowS * 14.5) + 0.18 * Math.sin(nowS * 23.1) + 0.12 * Math.cos(nowS * 8.9),
  );
  const targetMouth = state.speaking
    ? Math.max(0.10, Math.min(1.0, state.speakLevel * syllableEnv))
    : 0.0;
  state.mouth += (targetMouth - state.mouth) * Math.min(1.0, dt * 20.0);

  const breathCycle = Math.sin(nowS * 1.65) * 0.72 + Math.sin(nowS * 0.67) * 0.28;
  const torsoTurnY = Math.sin(nowS * 0.47) * 0.032 + state.lookX * (pointerActive ? 0.055 : 0.018);
  const torsoTiltZ = Math.sin(nowS * 0.37) * 0.018;

  const speakNod = state.speaking
    ? (Math.sin(nowS * 5.2) * 0.026 + Math.cos(nowS * 2.9) * 0.016) * state.speakLevel
    : (state.aiState === 'listening' ? Math.sin(nowS * 2.4) * 0.009 : 0.0);
  const swayY = (Math.sin(nowS * 0.63) * 0.042 + Math.cos(nowS * 1.07) * 0.016)
    + state.lookX * (pointerActive ? 0.22 : 0.09);
  const swayX = (Math.sin(nowS * 1.03) * 0.016 + Math.cos(nowS * 0.49) * 0.008)
    + state.lookY * (pointerActive ? 0.15 : 0.052) + speakNod + nodAngle;

  if (builtinRig && builtinRig.isSphere) {
    stepSphereRig(nowS, pointerActive);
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
    if (vrmRig && vrmRig.hasBones) {
      stepHumanoidBones(vrmRig.bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ);
    }
    if (activeRoot) {
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw;
      activeRoot.rotation.x = state.orbitPitch * 0.45;
    }
    currentVrm.update(dt);
  } else if (activeRoot) {
    if (mixer) {
      mixer.update(dt);
      // Поверх embedded idle-клипа мягко добавляем живой поворот головы/взгляда
      if (glbRig && glbRig.bones && glbRig.bones.head) {
        applyWorldPoseDelta(glbRig.bones.head, swayX * 0.5, swayY * 0.7, 0);
      }
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw;
      activeRoot.rotation.x = state.orbitPitch * 0.45;
    } else if (glbRig && glbRig.hasBones) {
      stepHumanoidBones(glbRig.bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ);
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw;
      activeRoot.rotation.x = state.orbitPitch * 0.45;
    } else {
      // Fallback для не-гуманоидных объектов (без отрыва от земли)
      const bx = glbRig ? (glbRig.baseX || 0) : 0;
      const by = glbRig ? (glbRig.baseY || 0) : 0;
      const brotY = glbRig ? (glbRig.baseRotY || 0) : 0;
      activeRoot.position.x = bx + Math.sin(nowS * 0.41) * 0.008;
      activeRoot.position.y = by;
      activeRoot.rotation.y = brotY + swayY * 0.65 + torsoTurnY * 0.55 + state.orbitYaw;
      activeRoot.rotation.x = swayX * 0.32 + state.orbitPitch * 0.45;
      activeRoot.rotation.z = torsoTiltZ * 0.65;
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
  setOrbit(yawDelta = 0, pitchDelta = 0) {
    state.orbitTargetYaw += Number(yawDelta) || 0;
    state.orbitTargetPitch = THREE.MathUtils.clamp(
      state.orbitTargetPitch + (Number(pitchDelta) || 0),
      -0.45,
      0.45,
    );
    state.orbitHoldUntil = performance.now() / 1000 + 3.5;
  },
  resetOrbit() {
    state.orbitTargetYaw = 0.0;
    state.orbitTargetPitch = 0.0;
    state.orbitHoldUntil = 0.0;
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
    buildBuiltinSphere(state.style === 'aria-3d');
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
      hasBones: Boolean(
        (builtinRig && builtinRig.isSphere)
        || (glbRig && glbRig.hasBones)
        || (vrmRig && vrmRig.hasBones),
      ),
      autoRigged: Boolean(glbRig && glbRig.autoRigged),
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
    buildBuiltinSphere(initStyle === 'aria-3d');
    applyAccentColor();
  }
  requestAnimationFrame(animate);
}
