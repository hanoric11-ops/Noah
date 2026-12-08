import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const STATE_PALETTE = {
  idle:            { primary: 0x22d3ee, secondary: 0x3b82f6, accent: 0x67e8f9 },
  listening:       { primary: 0x38bdf8, secondary: 0x06b6d4, accent: 0xa5f3fc },
  thinking:        { primary: 0xa78bfa, secondary: 0x6d28d9, accent: 0x38bdf8 },
  acting:          { primary: 0xf59e0b, secondary: 0xea580c, accent: 0xfde68a },
  waiting_confirm: { primary: 0xf472b6, secondary: 0x9333ea, accent: 0xfbcfe8 },
  error:           { primary: 0xef4444, secondary: 0x991b1b, accent: 0xfca5a5 },
};

const ARIA_PALETTE = {
  idle:            { primary: 0xc084fc, secondary: 0xf472b6, accent: 0x67e8f9 },
  listening:       { primary: 0x67e8f9, secondary: 0xa855f7, accent: 0xfbcfe8 },
  thinking:        { primary: 0x818cf8, secondary: 0x7e22ce, accent: 0xe879f9 },
  acting:          { primary: 0xfbbf24, secondary: 0xf472b6, accent: 0xfef08a },
  waiting_confirm: { primary: 0xf472b6, secondary: 0xc026d3, accent: 0xfde047 },
  error:           { primary: 0xf43f5e, secondary: 0x881337, accent: 0xfda4af },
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
  mode: 'builtin',        // builtin | vrm | glb
  style: 'android',
  cameraMode: 'portrait', // portrait | bust | full
  aiState: 'idle',
  emotion: 'neutral',
  emoWeights: { neutral: 1.0, happy: 0.0, curious: 0.0, focused: 0.0, alert: 0.0 },
  speaking: false,
  speakLevel: 0.0,
  mouth: 0.0,
  mouthWidth: 0.5,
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
  beatTarget: 0.0,
  beatLevel: 0.0,
  petImpulse: 0.0,
  sleeping: false,
  actionName: '',
  actionUntil: 0.0,
  actionDuration: 1.8,
  nextAutoActionAt: 14.0,
  moveVx: 0.0,
  moveVy: 0.0,
  moveSpeed: 0.0,
  movePxPerSec: 0.0,
  walkCycle: 0.0,
  idlePoseIdx: 0,
  nextPoseAt: 7.5,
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
let vrmLookTarget = null;
let groundShadow = null;
let rimLight = null;
let keyLight = null;
let fillLight = null;
let loadNonce = 0;
const proceduralTextures = [];

// Общие временные буферы для устранения лишних аллокаций в render loop
const _tmpQ1 = new THREE.Quaternion();
const _tmpQ2 = new THREE.Quaternion();
const _tmpColor = new THREE.Color();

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
    const maxDpr = (window.innerWidth || 200) <= 280 ? 1.5 : 2.0;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, maxDpr));
    renderer.setSize(window.innerWidth || 200, window.innerHeight || 200, false);
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.14;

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

    const hemi = new THREE.HemisphereLight(0xf5f7ff, 0x221d3a, 1.45);
    scene.add(hemi);

    keyLight = new THREE.DirectionalLight(0xfff8f0, 1.98);
    keyLight.position.set(1.25, 2.15, 2.35);
    scene.add(keyLight);

    fillLight = new THREE.DirectionalLight(0xa5d8ff, 0.94);
    fillLight.position.set(-1.7, 1.35, 1.45);
    scene.add(fillLight);

    rimLight = new THREE.PointLight(STATE_HEX.idle, 1.95, 5.5);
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
  if (vrmLookTarget && scene) {
    try { scene.remove(vrmLookTarget); } catch (_e) {}
  }
  vrmLookTarget = null;
}

// ═══════════════════════════════════════════════════════════════════════════
// ШЕЙДЕРЫ ПЛАЗМЫ И ЧАСТИЦ (для реактора Ноя и ядра Арии)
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
    float disp = (w1 * 0.6 + w2 * 0.4) * (0.004 + uSpeak * 0.014 + uThink * 0.006);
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

function createPlasmaCoreAssembly(colPrimary, colSecondary, colAccent, scale = 1.0, ringRad = 0.285) {
  const group = new THREE.Group();
  const kernelMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colPrimary,
    emissiveIntensity: 1.75,
    roughness: 0.15,
    metalness: 0.2,
    transparent: true,
    opacity: 0.92,
  });
  const kernel = new THREE.Mesh(new THREE.OctahedronGeometry(0.052 * scale, 2), kernelMat);
  group.add(kernel);

  const innerCrystalGeo = new THREE.IcosahedronGeometry(0.105 * scale, 1);
  const innerCrystalMat = new THREE.MeshPhysicalMaterial({
    color: 0x0f2544,
    emissive: colSecondary,
    emissiveIntensity: 0.45,
    roughness: 0.12,
    metalness: 0.65,
    clearcoat: 1.0,
    transparent: true,
    opacity: 0.50,
  });
  const innerCrystal = new THREE.Mesh(innerCrystalGeo, innerCrystalMat);
  group.add(innerCrystal);

  const innerEdgesMat = new THREE.LineBasicMaterial({
    color: colAccent,
    transparent: true,
    opacity: 0.70,
  });
  const innerEdges = new THREE.LineSegments(new THREE.EdgesGeometry(innerCrystalGeo), innerEdgesMat);
  innerCrystal.add(innerEdges);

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
  const plasmaSphere = new THREE.Mesh(new THREE.SphereGeometry(0.185 * scale, 48, 36), plasmaMat);
  group.add(plasmaSphere);

  const cageGeo = new THREE.IcosahedronGeometry(0.228 * scale, 2);
  const cageMat = new THREE.LineBasicMaterial({
    color: colPrimary,
    transparent: true,
    opacity: 0.26,
  });
  const cageLines = new THREE.LineSegments(new THREE.EdgesGeometry(cageGeo), cageMat);
  cageGeo.dispose();
  group.add(cageLines);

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
    const shellR = (0.14 + ((i * 37) % 100) / 100 * 0.20) * scale;
    pPos[i * 3 + 0] = Math.cos(theta) * rHor * shellR;
    pPos[i * 3 + 1] = yNorm * shellR;
    pPos[i * 3 + 2] = Math.sin(theta) * rHor * shellR;
    pPhase[i] = (i * 0.71) % (Math.PI * 2);
    pSpeed[i] = ((i % 2 === 0) ? 1 : -1) * (0.24 + ((i * 19) % 40) / 100);
    pSize[i] = 2.4 + ((i * 13) % 35) / 10;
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
    uPixelRatio: { value: Math.min(window.devicePixelRatio || 1, 1.5) },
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
  group.add(particleCloud);

  // 48-полосный голосовой эквалайзер
  const eqRingGroup = new THREE.Group();
  const eqBars = [];
  const eqCount = 48;
  const eqBarGeo = new THREE.BoxGeometry(0.0052 * scale, 0.017 * scale, 0.0052 * scale);
  const eqBarMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colPrimary,
    emissiveIntensity: 1.45,
    roughness: 0.2,
    metalness: 0.1,
    transparent: true,
    opacity: 0.88,
  });
  for (let i = 0; i < eqCount; i += 1) {
    const ang = (i / eqCount) * Math.PI * 2;
    const barHolder = new THREE.Group();
    barHolder.rotation.z = ang;
    const bar = new THREE.Mesh(eqBarGeo, eqBarMat);
    bar.position.set(ringRad, 0, 0);
    bar.rotation.z = Math.PI / 2;
    barHolder.add(bar);
    eqRingGroup.add(barHolder);
    eqBars.push({ bar, angle: ang, baseR: ringRad });
  }
  group.add(eqRingGroup);

  return {
    group,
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
  };
}

/**
 * Выразительный блок 3D-лица: глаза со зрачками и веками, подвижные брови,
 * 8-сегментный рот (верхние/нижние губы + уголки) и светящаяся полость.
 */
function createExpressiveFaceAssembly({
  eyeColor = 0x67e8f9,
  browColor = 0x38bdf8,
  mouthColor = 0x22d3ee,
  cheekColor = 0xf472b6,
  lidColor = 0x16203a,
  eyeSep = 0.052,
  eyeScaleX = 1.0,
  eyeScaleY = 1.0,
  mouthWidth = 0.068,
  almond = false,
}) {
  const faceGroup = new THREE.Group();

  const scleraMat = new THREE.MeshStandardMaterial({
    color: 0xeefbff,
    emissive: eyeColor,
    emissiveIntensity: 0.72,
    roughness: 0.12,
    metalness: 0.08,
  });
  const irisMat = new THREE.MeshStandardMaterial({
    color: eyeColor,
    emissive: eyeColor,
    emissiveIntensity: 1.50,
    roughness: 0.10,
  });
  const pupilMat = new THREE.MeshBasicMaterial({ color: 0x050918 });
  const glintMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const lidMat = new THREE.MeshStandardMaterial({
    color: lidColor,
    emissive: browColor,
    emissiveIntensity: 0.35,
    roughness: 0.28,
    metalness: 0.35,
  });
  const botLidMat = new THREE.MeshStandardMaterial({
    color: lidColor,
    emissive: eyeColor,
    emissiveIntensity: 0.22,
    roughness: 0.32,
    transparent: true,
    opacity: 0.55,
  });

  const makeEye = (side) => {
    const g = new THREE.Group();
    g.position.set(side * eyeSep, 0.018, 0.0);
    if (almond) {
      g.rotation.z = side * -0.11;
    }

    const sclera = new THREE.Mesh(
      new THREE.SphereGeometry(0.0215, 24, 18),
      scleraMat,
    );
    sclera.scale.set(1.06 * eyeScaleX, 0.94 * eyeScaleY, 0.38);
    g.add(sclera);

    const pupilGroup = new THREE.Group();
    pupilGroup.position.set(0, 0, 0.0082);
    const iris = new THREE.Mesh(new THREE.CircleGeometry(0.0124, 24), irisMat);
    iris.scale.set(eyeScaleX * 0.96, eyeScaleY * 0.96, 1);
    const pupil = new THREE.Mesh(new THREE.CircleGeometry(0.0068, 18), pupilMat);
    pupil.position.z = 0.0012;
    const glint = new THREE.Mesh(new THREE.CircleGeometry(0.0033, 12), glintMat);
    glint.position.set(0.0044, 0.0048, 0.0024);
    const glintSmall = new THREE.Mesh(new THREE.CircleGeometry(0.0016, 10), glintMat);
    glintSmall.position.set(-0.0032, -0.0035, 0.0024);
    pupilGroup.add(iris, pupil, glint, glintSmall);
    g.add(pupilGroup);

    // Изящная изогнутая дуга-веко вместо чёрного прямоугольника
    const topLid = new THREE.Mesh(
      new THREE.TorusGeometry(0.0225 * eyeScaleX, 0.0020, 8, 22, Math.PI * 0.92),
      lidMat,
    );
    topLid.rotation.z = Math.PI * 0.04;
    topLid.scale.set(1.0, 0.78 * eyeScaleY, 0.65);
    topLid.position.set(0, 0.003 * eyeScaleY, 0.0088);
    g.add(topLid);

    const botLid = new THREE.Mesh(
      new THREE.TorusGeometry(0.0215 * eyeScaleX, 0.0014, 8, 20, Math.PI * 0.86),
      botLidMat,
    );
    botLid.rotation.z = Math.PI * 1.07;
    botLid.scale.set(1.0, 0.72 * eyeScaleY, 0.65);
    botLid.position.set(0, -0.003 * eyeScaleY, 0.0086);
    g.add(botLid);

    faceGroup.add(g);
    return { group: g, sclera, pupilGroup, iris, pupil, topLid, botLid };
  };

  const eyeL = makeEye(1);
  const eyeR = makeEye(-1);

  // Брови
  const browMat = new THREE.MeshStandardMaterial({
    color: browColor,
    emissive: browColor,
    emissiveIntensity: 1.35,
    roughness: 0.2,
  });
  const makeBrow = (side) => {
    const b = new THREE.Mesh(new THREE.CapsuleGeometry(0.0032, 0.036, 4, 12), browMat);
    b.rotation.z = Math.PI / 2;
    b.position.set(side * eyeSep, 0.052, 0.010);
    faceGroup.add(b);
    return b;
  };
  const browL = makeBrow(1);
  const browR = makeBrow(-1);

  // Лёгкий румянец для эмоции happy
  const cheekMat = new THREE.MeshBasicMaterial({
    color: cheekColor,
    transparent: true,
    opacity: 0.0,
  });
  const cheekGeo = new THREE.CircleGeometry(0.017, 16);
  const cheekL = new THREE.Mesh(cheekGeo, cheekMat);
  cheekL.position.set(eyeSep * 1.15, -0.012, 0.006);
  const cheekR = new THREE.Mesh(cheekGeo, cheekMat);
  cheekR.position.set(-eyeSep * 1.15, -0.012, 0.006);
  faceGroup.add(cheekL, cheekR);

  // Рот: светящаяся полость (видна только при открытии!) + плавные сегменты верхней и нижней губ
  const mouthGroup = new THREE.Group();
  mouthGroup.position.set(0, -0.043, 0.011);
  faceGroup.add(mouthGroup);

  const cavityMat = new THREE.MeshBasicMaterial({
    color: 0x0d0a1f,
    transparent: true,
    opacity: 0.0,
  });
  const cavity = new THREE.Mesh(new THREE.CircleGeometry(0.019, 22), cavityMat);
  cavity.scale.set(1.0, 0.05, 1.0);
  cavity.position.z = -0.0012;
  cavity.visible = false;
  mouthGroup.add(cavity);

  const lipMat = new THREE.MeshStandardMaterial({
    color: mouthColor,
    emissive: mouthColor,
    emissiveIntensity: 1.45,
    roughness: 0.18,
  });
  const topSegs = [];
  const botSegs = [];
  const segCount = 5;
  const segGeo = new THREE.SphereGeometry(0.0030, 12, 10);
  for (let i = 0; i < segCount; i += 1) {
    const tMesh = new THREE.Mesh(segGeo, lipMat);
    const bMesh = new THREE.Mesh(segGeo, lipMat);
    mouthGroup.add(tMesh, bMesh);
    topSegs.push(tMesh);
    botSegs.push(bMesh);
  }

  return {
    faceGroup,
    eyeL,
    eyeR,
    browL,
    browR,
    cheekMat,
    mouthGroup,
    cavity,
    cavityMat,
    lipMat,
    topSegs,
    botSegs,
    eyeScaleX,
    eyeScaleY,
    eyeSep,
    mouthWidth,
  };
}

function updateExpressiveFace(face, nowS, lookX, lookY, blinkVal, mouthOpen, mouthWidthMod, weights) {
  if (!face) return;
  const wHappy = weights.happy || 0;
  const wCurious = weights.curious || 0;
  const wFocused = weights.focused || 0;
  const wAlert = weights.alert || 0;

  // 1) Движение зрачков по всему экрану (lookX: + вправо зрителя; lookY: + вверх)
  const px = THREE.MathUtils.clamp(lookX, -1, 1) * 0.0092;
  const py = THREE.MathUtils.clamp(lookY, -1, 1) * 0.0072;
  face.eyeL.pupilGroup.position.x = px;
  face.eyeL.pupilGroup.position.y = py;
  face.eyeR.pupilGroup.position.x = px;
  face.eyeR.pupilGroup.position.y = py;

  // Размер и раскрытие глаза при моргании + эмоциях
  const eyeZoom = 1.0 + wAlert * 0.20 + wCurious * 0.10 - wFocused * 0.14;
  const blinkSquash = Math.max(0.07, 1.0 - blinkVal * 0.92);
  const openScaleY = 0.94 * face.eyeScaleY * eyeZoom * blinkSquash * (1.0 - wHappy * 0.14);
  face.eyeL.sclera.scale.y = openScaleY;
  face.eyeR.sclera.scale.y = openScaleY;

  const pupilVisible = blinkVal < 0.72;
  face.eyeL.pupilGroup.visible = pupilVisible;
  face.eyeR.pupilGroup.visible = pupilVisible;
  face.eyeL.pupilGroup.scale.set(1.0, Math.max(0.15, blinkSquash), 1.0);
  face.eyeR.pupilGroup.scale.set(1.0, Math.max(0.15, blinkSquash), 1.0);
  face.eyeL.pupil.scale.setScalar(1.0 + wCurious * 0.16 - wAlert * 0.16);
  face.eyeR.pupil.scale.setScalar(1.0 + wCurious * 0.16 - wAlert * 0.16);

  // Плавный изгиб ресничных век-дуг (при открытых глазах изящно облегают контур глаза)
  const lidScaleY = (0.78 - blinkVal * 0.68 - wFocused * 0.16 + wAlert * 0.14) * face.eyeScaleY * eyeZoom;
  const lidCenterY = (0.003 - blinkVal * 0.005) * face.eyeScaleY;
  face.eyeL.topLid.scale.y = Math.max(0.08, lidScaleY);
  face.eyeR.topLid.scale.y = Math.max(0.08, lidScaleY);
  face.eyeL.topLid.position.y = lidCenterY;
  face.eyeR.topLid.position.y = lidCenterY;

  const botLidY = (-0.003 + wHappy * 0.004 + blinkVal * 0.004) * face.eyeScaleY;
  const botLidScale = (0.72 - wHappy * 0.25 - blinkVal * 0.55) * face.eyeScaleY;
  face.eyeL.botLid.position.y = botLidY;
  face.eyeR.botLid.position.y = botLidY;
  face.eyeL.botLid.scale.y = Math.max(0.08, botLidScale);
  face.eyeR.botLid.scale.y = Math.max(0.08, botLidScale);

  // 2) Брови (независимо левая/правая)
  const baseBrowY = 0.050;
  const browYL = baseBrowY + wHappy * 0.006 + wCurious * 0.012 - wFocused * 0.009 + wAlert * 0.014;
  const browYR = baseBrowY + wHappy * 0.006 - wCurious * 0.005 - wFocused * 0.009 + wAlert * 0.014;
  face.browL.position.y = browYL;
  face.browR.position.y = browYR;

  const tiltL = Math.PI / 2 + wHappy * 0.14 + wCurious * 0.16 - wFocused * 0.24 + wAlert * 0.12;
  const tiltR = Math.PI / 2 - wHappy * 0.14 + wCurious * 0.10 + wFocused * 0.24 - wAlert * 0.12;
  face.browL.rotation.z = tiltL;
  face.browR.rotation.z = tiltR;

  // Румянец при радости
  face.cheekMat.opacity = wHappy * 0.42;

  // 3) Плавный непрерывный контур губ + скрытая в покое полость рта
  const openAmt = THREE.MathUtils.clamp(mouthOpen + wAlert * 0.42 + wCurious * 0.06, 0.0, 1.15);
  const spread = face.mouthWidth * (0.86 + mouthWidthMod * 0.22 + wHappy * 0.24 - wAlert * 0.26 - wFocused * 0.14);
  const cornerSmile = wHappy * 0.020 + wCurious * 0.006 - wFocused * 0.003 - wAlert * 0.005;

  const cavShow = openAmt > 0.055;
  face.cavity.visible = cavShow;
  if (face.cavityMat) {
    face.cavityMat.opacity = cavShow ? THREE.MathUtils.clamp((openAmt - 0.05) * 1.45, 0.0, 0.82) : 0.0;
  }
  face.cavity.scale.set(
    THREE.MathUtils.clamp((spread / 0.068) * 0.92, 0.42, 1.15),
    THREE.MathUtils.clamp(openAmt * 0.95, 0.04, 1.10),
    1.0,
  );

  const nSeg = face.topSegs.length;
  for (let i = 0; i < nSeg; i += 1) {
    const u = (i / (nSeg - 1)) * 2.0 - 1.0; // -1 .. +1
    const arch = 1.0 - u * u;               // центр=1, края=0
    const x = u * spread * 0.50;
    const smileLift = (1.0 - arch) * cornerSmile + wHappy * 0.002;
    const speakArchTop = arch * openAmt * 0.015;
    const speakDropBot = arch * openAmt * 0.026;

    const restGap = openAmt > 0.05 ? 0.0018 : 0.0005;
    const topY = smileLift + speakArchTop + arch * restGap;
    const botY = smileLift - speakDropBot - arch * restGap;

    const ts = face.topSegs[i];
    const bs = face.botSegs[i];
    ts.position.set(x, topY, 0.002);
    bs.position.set(x, botY, 0.002);

    const taper = 0.72 + 0.36 * arch;
    const sx = (spread / nSeg) * 2.25;
    ts.scale.set(sx, (0.58 + openAmt * 0.20) * taper, 0.55);
    bs.scale.set(sx, (0.62 + openAmt * 0.28) * taper, 0.55);
    ts.rotation.z = -u * (cornerSmile * 16.0 + openAmt * 0.42);
    bs.rotation.z = -u * (cornerSmile * 16.0 - openAmt * 0.55);
  }
  face.lipMat.emissiveIntensity = 1.35 + openAmt * 0.85 + wHappy * 0.40;
}

/**
 * НОЙ ('android') — Модернизированная Квантовая Сфера в стиле Джарвиса:
 * кристалл-сердечник, живое плазменное ядро с шейдером, стеклянная
 * Fresnel-оболочка, геодезическая сетка, 480 нейрочастиц, 48-лучевой
 * эквалайзер и 5 прецизионных гиро-орбит со спутниками.
 */
function buildBuiltinNoahSphere() {
  clearModel();
  state.baseRootRotY = 0.0;
  state.orbitYaw = 0.0;
  state.orbitPitch = 0.0;
  state.orbitTargetYaw = 0.0;
  state.orbitTargetPitch = 0.0;
  state.orbitHoldUntil = 0.0;

  const root = new THREE.Group();
  const pal = STATE_PALETTE[state.aiState] || STATE_PALETTE.idle;
  const colPrimary = new THREE.Color(pal.primary);
  const colSecondary = new THREE.Color(pal.secondary);
  const colAccent = new THREE.Color(pal.accent);

  const coreGroup = new THREE.Group();
  coreGroup.position.set(0, 1.15, 0);
  root.add(coreGroup);

  const coreAsm = createPlasmaCoreAssembly(colPrimary, colSecondary, colAccent, 1.0, 0.285);
  coreGroup.add(coreAsm.group);

  // Дополнительный орбитальный поток микро-частиц (итого 480 частиц)
  const extraCount = 60;
  const extraGeo = new THREE.BufferGeometry();
  const ePos = new Float32Array(extraCount * 3);
  for (let i = 0; i < extraCount; i += 1) {
    const t = (i / extraCount) * Math.PI * 2;
    const r = 0.255 + (i % 5) * 0.025;
    ePos[i * 3 + 0] = Math.cos(t) * r;
    ePos[i * 3 + 1] = Math.sin(t * 2.0) * 0.14;
    ePos[i * 3 + 2] = Math.sin(t) * r;
  }
  extraGeo.setAttribute('position', new THREE.BufferAttribute(ePos, 3));
  const extraMat = new THREE.PointsMaterial({
    color: colAccent,
    size: 0.012,
    transparent: true,
    opacity: 0.85,
  });
  const extraOrbitParticles = new THREE.Points(extraGeo, extraMat);
  coreGroup.add(extraOrbitParticles);

  // Стеклянная сфера поверх плазмы (Fresnel-ореол и отражения студии)
  const glassMat = new THREE.MeshPhysicalMaterial({
    color: 0x09162d,
    emissive: colSecondary,
    emissiveIntensity: 0.20,
    roughness: 0.06,
    metalness: 0.18,
    clearcoat: 1.0,
    clearcoatRoughness: 0.08,
    transparent: true,
    opacity: 0.26,
  });
  const glassShell = new THREE.Mesh(new THREE.SphereGeometry(0.214, 36, 28), glassMat);
  coreGroup.add(glassShell);

  const hudPrimaryMat = new THREE.MeshStandardMaterial({
    color: colPrimary,
    emissive: colPrimary,
    emissiveIntensity: 1.25,
    roughness: 0.20,
    metalness: 0.48,
    transparent: true,
    opacity: 0.88,
  });
  const hudSecondaryMat = new THREE.MeshStandardMaterial({
    color: colSecondary,
    emissive: colSecondary,
    emissiveIntensity: 1.08,
    roughness: 0.24,
    metalness: 0.42,
    transparent: true,
    opacity: 0.80,
  });
  const hudAccentMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colAccent,
    emissiveIntensity: 1.48,
    roughness: 0.16,
    metalness: 0.28,
    transparent: true,
    opacity: 0.92,
  });

  // 4 прецизионных HUD-гироскопа + меридианы + спутники
  const ringA = makeOrbitArcGroup(
    0.322, 0.0044,
    [[10, 140], [190, 140]],
    hudPrimaryMat, 24, hudAccentMat,
  );
  ringA.rotation.set(0.42, 0.24, 0.0);
  const satA1 = new THREE.Mesh(new THREE.OctahedronGeometry(0.012, 0), hudAccentMat);
  satA1.position.set(0.322, 0, 0);
  const satA2 = new THREE.Mesh(new THREE.OctahedronGeometry(0.012, 0), hudAccentMat);
  satA2.position.set(-0.322, 0, 0);
  ringA.add(satA1, satA2);
  coreGroup.add(ringA);

  const ringB = makeOrbitArcGroup(
    0.360, 0.0036,
    [[0, 96], [120, 96], [240, 96]],
    hudSecondaryMat, 12, hudPrimaryMat,
  );
  ringB.rotation.set(-0.66, 0.54, 0.30);
  const satB = new THREE.Mesh(new THREE.SphereGeometry(0.010, 12, 12), hudAccentMat);
  satB.position.set(0, 0.360, 0);
  ringB.add(satB);
  coreGroup.add(ringB);

  const ringC = makeOrbitArcGroup(
    0.394, 0.0028,
    [[22, 64], [112, 64], [202, 64], [292, 64]],
    hudAccentMat, 8, hudPrimaryMat,
  );
  ringC.rotation.set(0.84, -0.45, 0.18);
  coreGroup.add(ringC);

  const reticleRing = makeOrbitArcGroup(
    0.425, 0.0024,
    [[18, 54], [108, 54], [198, 54], [288, 54]],
    hudPrimaryMat, 12, hudAccentMat,
  );
  coreGroup.add(reticleRing);

  const meridianA = new THREE.Mesh(
    new THREE.TorusGeometry(0.268, 0.0028, 8, 56, Math.PI * 1.25),
    hudSecondaryMat,
  );
  meridianA.rotation.y = Math.PI / 2;
  const meridianB = new THREE.Mesh(
    new THREE.TorusGeometry(0.278, 0.0022, 8, 56, Math.PI * 0.95),
    hudAccentMat,
  );
  meridianB.rotation.set(Math.PI / 3, -Math.PI / 4, 0.25);
  coreGroup.add(meridianA, meridianB);

  activeRoot = root;
  scene.add(root);
  groundShadow = createGroundShadow();
  scene.add(groundShadow);

  state.mode = 'builtin';
  state.style = 'android';
  builtinRig = {
    isSphere: true,
    isNoahSphere: true,
    astralPreset: false,
    root,
    coreGroup,
    glassShell,
    glassMat,
    extraOrbitParticles,
    extraMat,
    ringA,
    ringB,
    ringC,
    reticleRing,
    meridianA,
    meridianB,
    hudPrimaryMat,
    hudSecondaryMat,
    hudAccentMat,
    ...coreAsm,
  };
  applyBuiltinCamera();
  updateTriangleCount();
}

/**
 * АНИМЕ-ПЕРСОНАЖИ ('anime-girl' «Мира», 'anime-boy' «Кай») — в духе Stella/Astra:
 * оригинальные встроенные 24-костные персонажи с живыми аниме-глазами,
 * двойными бликами, румянцем, липсинком и пружинной физикой волос/одежды.
 */
function buildBuiltinAnimeCharacter(variant = 'girl') {
  clearModel();
  state.baseRootRotY = 0.0;
  state.orbitYaw = 0.0;
  state.orbitPitch = 0.0;
  state.orbitTargetYaw = 0.0;
  state.orbitTargetPitch = 0.0;
  state.orbitHoldUntil = 0.0;

  const isGirl = variant !== 'boy';
  const root = new THREE.Group();
  const pal = STATE_PALETTE[state.aiState] || STATE_PALETTE.idle;

  const skinMat = new THREE.MeshPhysicalMaterial({
    color: isGirl ? 0xffe4d6 : 0xf7dacb,
    roughness: 0.56,
    metalness: 0.02,
    clearcoat: 0.14,
  });
  const hairMat = new THREE.MeshPhysicalMaterial({
    color: isGirl ? 0xf6c7e2 : 0x3b4868,
    roughness: 0.34,
    metalness: 0.08,
    clearcoat: 0.45,
    clearcoatRoughness: 0.25,
  });
  const hairTipMat = new THREE.MeshPhysicalMaterial({
    color: isGirl ? 0xa78bfa : 0x67e8f9,
    emissive: isGirl ? 0x7c3aed : 0x0284c7,
    emissiveIntensity: 0.18,
    roughness: 0.32,
    clearcoat: 0.5,
  });
  const topMat = new THREE.MeshStandardMaterial({
    color: isGirl ? 0xf8fafc : 0xe2e8f0,
    roughness: 0.58,
    metalness: 0.05,
  });
  const outerClothMat = new THREE.MeshStandardMaterial({
    color: isGirl ? 0x261f47 : 0x161f33,
    roughness: 0.46,
    metalness: 0.14,
  });
  const accentMat = new THREE.MeshStandardMaterial({
    color: isGirl ? 0xf472b6 : pal.primary,
    emissive: isGirl ? 0xec4899 : pal.primary,
    emissiveIntensity: 0.85,
    roughness: 0.24,
  });
  const skirtOrPantsMat = new THREE.MeshStandardMaterial({
    color: isGirl ? 0x31245b : 0x1e293b,
    roughness: 0.52,
    metalness: 0.08,
  });
  const shoeMat = new THREE.MeshStandardMaterial({
    color: isGirl ? 0x1f1938 : 0x0f172a,
    roughness: 0.42,
    metalness: 0.18,
  });

  const hips = new THREE.Group();
  hips.position.set(0, isGirl ? 0.83 : 0.87, 0);
  root.add(hips);

  const pelvisMesh = new THREE.Mesh(
    new THREE.SphereGeometry(isGirl ? 0.105 : 0.108, 18, 14),
    skirtOrPantsMat,
  );
  pelvisMesh.scale.set(1.05, 0.72, 0.84);
  hips.add(pelvisMesh);

  let skirtGroup = null;
  let scarfTail = null;
  if (isGirl) {
    skirtGroup = new THREE.Group();
    skirtGroup.position.set(0, 0.02, 0);
    hips.add(skirtGroup);
    const skirtMain = new THREE.Mesh(
      new THREE.CylinderGeometry(0.095, 0.175, 0.22, 24, 1, true),
      new THREE.MeshStandardMaterial({
        color: 0x31245b,
        roughness: 0.50,
        side: THREE.DoubleSide,
      }),
    );
    skirtMain.position.y = -0.10;
    skirtGroup.add(skirtMain);
    const skirtTrim = new THREE.Mesh(
      new THREE.TorusGeometry(0.172, 0.006, 8, 28),
      accentMat,
    );
    skirtTrim.rotation.x = Math.PI / 2;
    skirtTrim.position.y = -0.205;
    skirtGroup.add(skirtTrim);
    for (let p = 0; p < 12; p += 1) {
      const ang = (p / 12) * Math.PI * 2;
      const pleat = new THREE.Mesh(new THREE.BoxGeometry(0.026, 0.21, 0.012), outerClothMat);
      pleat.position.set(Math.sin(ang) * 0.132, -0.10, Math.cos(ang) * 0.132);
      pleat.rotation.y = ang;
      pleat.rotation.x = -0.32;
      skirtGroup.add(pleat);
    }
  } else {
    const belt = new THREE.Mesh(new THREE.CylinderGeometry(0.104, 0.104, 0.032, 18), outerClothMat);
    belt.scale.set(1.04, 1.0, 0.80);
    belt.position.y = 0.04;
    hips.add(belt);
    const buckle = new THREE.Mesh(new THREE.BoxGeometry(0.042, 0.028, 0.016), accentMat);
    buckle.position.set(0, 0.04, 0.088);
    hips.add(buckle);
  }

  const spine = new THREE.Group();
  spine.position.set(0, 0.06, 0);
  hips.add(spine);
  const waistMesh = new THREE.Mesh(
    new THREE.CylinderGeometry(isGirl ? 0.078 : 0.096, isGirl ? 0.086 : 0.098, 0.15, 16),
    topMat,
  );
  waistMesh.scale.set(1.0, 1.0, 0.78);
  waistMesh.position.y = 0.07;
  spine.add(waistMesh);

  const chest = new THREE.Group();
  chest.position.set(0, 0.145, 0);
  spine.add(chest);

  const torsoW = isGirl ? 0.104 : 0.134;
  const torsoMesh = new THREE.Mesh(
    new THREE.CylinderGeometry(torsoW, isGirl ? 0.080 : 0.098, 0.21, 18),
    isGirl ? topMat : outerClothMat,
  );
  torsoMesh.scale.set(1.04, 1.0, 0.74);
  torsoMesh.position.y = 0.10;
  chest.add(torsoMesh);

  if (isGirl) {
    const sailorCollar = new THREE.Mesh(
      new THREE.CylinderGeometry(0.114, 0.102, 0.068, 18),
      outerClothMat,
    );
    sailorCollar.scale.set(1.06, 1.0, 0.82);
    sailorCollar.position.set(0, 0.18, -0.005);
    chest.add(sailorCollar);
    const bowCenter = new THREE.Mesh(new THREE.SphereGeometry(0.016, 12, 10), accentMat);
    bowCenter.position.set(0, 0.148, 0.088);
    chest.add(bowCenter);
    for (const bs of [1, -1]) {
      const wingBow = new THREE.Mesh(new THREE.ConeGeometry(0.024, 0.042, 8), accentMat);
      wingBow.rotation.z = bs * (Math.PI / 2 - 0.18);
      wingBow.position.set(bs * 0.028, 0.148, 0.086);
      chest.add(wingBow);
    }
  } else {
    const shirtFront = new THREE.Mesh(new THREE.BoxGeometry(0.072, 0.20, 0.032), topMat);
    shirtFront.position.set(0, 0.105, 0.082);
    chest.add(shirtFront);
    const pendant = new THREE.Mesh(new THREE.OctahedronGeometry(0.014, 0), accentMat);
    pendant.position.set(0, 0.145, 0.104);
    chest.add(pendant);
    const scarfRing = new THREE.Mesh(new THREE.TorusGeometry(0.078, 0.022, 10, 22), outerClothMat);
    scarfRing.rotation.x = Math.PI / 2 - 0.12;
    scarfRing.position.set(0, 0.205, 0.006);
    chest.add(scarfRing);
    scarfTail = new THREE.Group();
    scarfTail.position.set(0.046, 0.195, 0.068);
    const scarfCloth = new THREE.Mesh(new THREE.BoxGeometry(0.044, 0.18, 0.016), accentMat);
    scarfCloth.position.y = -0.085;
    scarfTail.add(scarfCloth);
    chest.add(scarfTail);
  }

  const neck = new THREE.Group();
  neck.position.set(0, 0.215, 0);
  chest.add(neck);
  const neckMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.030, 0.036, 0.075, 14), skinMat);
  neckMesh.position.y = 0.032;
  neck.add(neckMesh);

  const head = new THREE.Group();
  head.position.set(0, 0.075, 0);
  neck.add(head);

  const cranium = new THREE.Mesh(new THREE.SphereGeometry(0.126, 28, 24), skinMat);
  cranium.scale.set(0.98, 1.04, 0.96);
  cranium.position.y = 0.108;
  head.add(cranium);
  const chinMesh = new THREE.Mesh(new THREE.SphereGeometry(0.080, 18, 14), skinMat);
  chinMesh.scale.set(0.95, 0.85, 0.88);
  chinMesh.position.set(0, 0.056, 0.018);
  head.add(chinMesh);
  const nose = new THREE.Mesh(new THREE.ConeGeometry(0.008, 0.016, 8), skinMat);
  nose.rotation.x = Math.PI / 2 - 0.25;
  nose.position.set(0, 0.090, 0.124);
  head.add(nose);

  const face = createExpressiveFaceAssembly({
    eyeColor: isGirl ? 0xc084fc : 0x38bdf8,
    browColor: isGirl ? 0x7e4d82 : 0x263147,
    mouthColor: isGirl ? 0xf472b6 : 0xe07a7a,
    cheekColor: 0xfb7185,
    lidColor: isGirl ? 0x4c1d95 : 0x1e293b,
    eyeSep: 0.044,
    eyeScaleX: isGirl ? 1.24 : 1.12,
    eyeScaleY: isGirl ? 1.30 : 1.08,
    mouthWidth: isGirl ? 0.048 : 0.054,
    almond: true,
  });
  face.faceGroup.position.set(0, 0.095, 0.118);
  head.add(face.faceGroup);

  const hairCap = new THREE.Mesh(new THREE.SphereGeometry(0.133, 24, 20), hairMat);
  hairCap.scale.set(1.03, 1.06, 1.04);
  hairCap.position.set(0, 0.120, -0.010);
  head.add(hairCap);

  const hairBack = new THREE.Mesh(
    new THREE.SphereGeometry(0.136, 22, 18, 0, Math.PI * 2, 0.2, Math.PI * 0.72),
    hairMat,
  );
  hairBack.position.set(0, 0.112, -0.025);
  head.add(hairBack);

  const hairFront = new THREE.Group();
  hairFront.position.set(0, 0.18, 0.095);
  head.add(hairFront);
  const bangCount = isGirl ? 6 : 7;
  for (let i = 0; i < bangCount; i += 1) {
    const u = (i / (bangCount - 1)) * 2.0 - 1.0;
    const strand = new THREE.Mesh(
      new THREE.ConeGeometry(isGirl ? 0.024 : 0.022, isGirl ? 0.088 : 0.095, 8),
      i % 3 === 0 ? hairTipMat : hairMat,
    );
    strand.rotation.x = Math.PI - 0.18;
    strand.rotation.z = u * 0.22;
    strand.position.set(u * 0.085, -0.028 + Math.abs(u) * 0.008, 0.022 - Math.abs(u) * 0.020);
    hairFront.add(strand);
  }

  let hairL = null;
  let hairR = null;
  if (isGirl) {
    const makeTwinTail = (side) => {
      const piv = new THREE.Group();
      piv.position.set(side * 0.126, 0.165, -0.028);
      head.add(piv);
      const ribbon = new THREE.Mesh(new THREE.TorusGeometry(0.020, 0.006, 8, 16), accentMat);
      piv.add(ribbon);
      const seg1 = new THREE.Mesh(new THREE.ConeGeometry(0.040, 0.22, 12), hairMat);
      seg1.rotation.x = Math.PI;
      seg1.position.set(side * 0.024, -0.10, -0.012);
      seg1.rotation.z = side * 0.18;
      piv.add(seg1);
      const seg2 = new THREE.Mesh(new THREE.ConeGeometry(0.028, 0.18, 10), hairTipMat);
      seg2.rotation.x = Math.PI;
      seg2.position.set(side * 0.044, -0.24, -0.022);
      seg2.rotation.z = side * 0.12;
      piv.add(seg2);
      return piv;
    };
    hairL = makeTwinTail(1);
    hairR = makeTwinTail(-1);

    for (const side of [1, -1]) {
      const ear = new THREE.Mesh(new THREE.ConeGeometry(0.028, 0.056, 6), outerClothMat);
      ear.position.set(side * 0.088, 0.245, 0.0);
      ear.rotation.z = side * -0.35;
      head.add(ear);
      const earInner = new THREE.Mesh(new THREE.ConeGeometry(0.016, 0.036, 6), accentMat);
      earInner.position.set(side * 0.088, 0.242, 0.012);
      earInner.rotation.z = side * -0.35;
      head.add(earInner);
    }
  } else {
    for (const side of [1, -1]) {
      const sLock = new THREE.Mesh(new THREE.ConeGeometry(0.024, 0.115, 8), hairMat);
      sLock.rotation.x = Math.PI - 0.10;
      sLock.rotation.z = side * 0.16;
      sLock.position.set(side * 0.118, 0.095, 0.042);
      head.add(sLock);
    }
    const ahoge = new THREE.Mesh(new THREE.ConeGeometry(0.016, 0.068, 8), hairTipMat);
    ahoge.position.set(0.02, 0.258, -0.01);
    ahoge.rotation.z = -0.32;
    head.add(ahoge);
  }

  const buildCharArm = (side) => {
    const sh = new THREE.Group();
    sh.position.set(side * (isGirl ? 0.112 : 0.142), 0.185, 0);
    chest.add(sh);
    const arm = new THREE.Group();
    arm.position.set(side * 0.015, -0.008, 0);
    sh.add(arm);
    const sleeveMat = isGirl ? topMat : outerClothMat;
    const upperM = new THREE.Mesh(new THREE.CylinderGeometry(isGirl ? 0.026 : 0.032, isGirl ? 0.022 : 0.028, 0.20, 12), sleeveMat);
    upperM.position.y = -0.10;
    arm.add(upperM);
    const fore = new THREE.Group();
    fore.position.set(0, -0.20, 0);
    arm.add(fore);
    const foreMat = isGirl ? skinMat : outerClothMat;
    const foreM = new THREE.Mesh(new THREE.CylinderGeometry(isGirl ? 0.021 : 0.027, isGirl ? 0.017 : 0.021, 0.19, 12), foreMat);
    foreM.position.y = -0.095;
    fore.add(foreM);
    const hand = new THREE.Group();
    hand.position.set(0, -0.19, 0);
    fore.add(hand);
    const palm = new THREE.Mesh(new THREE.SphereGeometry(0.022, 12, 10), skinMat);
    palm.scale.set(0.85, 1.35, 0.55);
    palm.position.y = -0.024;
    hand.add(palm);
    return { sh, arm, fore, hand };
  };
  const armLParts = buildCharArm(1);
  const armRParts = buildCharArm(-1);

  const buildCharLeg = (side) => {
    const thigh = new THREE.Group();
    thigh.position.set(side * (isGirl ? 0.056 : 0.068), -0.02, 0);
    hips.add(thigh);
    const thighM = new THREE.Mesh(
      new THREE.CylinderGeometry(isGirl ? 0.038 : 0.044, isGirl ? 0.030 : 0.036, 0.35, 14),
      isGirl ? skinMat : skirtOrPantsMat,
    );
    thighM.position.y = -0.175;
    thigh.add(thighM);
    const shin = new THREE.Group();
    shin.position.set(0, -0.35, 0);
    thigh.add(shin);
    const shinM = new THREE.Mesh(
      new THREE.CylinderGeometry(isGirl ? 0.030 : 0.036, isGirl ? 0.023 : 0.028, 0.36, 14),
      isGirl ? outerClothMat : skirtOrPantsMat,
    );
    shinM.position.y = -0.18;
    shin.add(shinM);
    const foot = new THREE.Group();
    foot.position.set(0, -0.37, 0);
    shin.add(foot);
    const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.056, 0.045, 0.115), shoeMat);
    shoe.position.set(0, -0.025, 0.022);
    foot.add(shoe);
    const sole = new THREE.Mesh(new THREE.BoxGeometry(0.060, 0.014, 0.120), isGirl ? accentMat : topMat);
    sole.position.set(0, -0.050, 0.022);
    foot.add(sole);
    return { thigh, shin, foot };
  };
  const legLParts = buildCharLeg(1);
  const legRParts = buildCharLeg(-1);

  activeRoot = root;
  scene.add(root);
  root.updateMatrixWorld(true);

  const bones = {
    hips: createWorldAlignedAxes(hips, hips.quaternion),
    spine: createWorldAlignedAxes(spine, spine.quaternion),
    chest: createWorldAlignedAxes(chest, chest.quaternion),
    neck: createWorldAlignedAxes(neck, neck.quaternion),
    head: createWorldAlignedAxes(head, head.quaternion),
    shoulderL: createWorldAlignedAxes(armLParts.sh, armLParts.sh.quaternion),
    armL: createWorldAlignedAxes(armLParts.arm, armLParts.arm.quaternion),
    foreL: createWorldAlignedAxes(armLParts.fore, armLParts.fore.quaternion),
    handL: createWorldAlignedAxes(armLParts.hand, armLParts.hand.quaternion),
    shoulderR: createWorldAlignedAxes(armRParts.sh, armRParts.sh.quaternion),
    armR: createWorldAlignedAxes(armRParts.arm, armRParts.arm.quaternion),
    foreR: createWorldAlignedAxes(armRParts.fore, armRParts.fore.quaternion),
    handR: createWorldAlignedAxes(armRParts.hand, armRParts.hand.quaternion),
    thighL: createWorldAlignedAxes(legLParts.thigh, legLParts.thigh.quaternion),
    shinL: createWorldAlignedAxes(legLParts.shin, legLParts.shin.quaternion),
    footL: createWorldAlignedAxes(legLParts.foot, legLParts.foot.quaternion),
    thighR: createWorldAlignedAxes(legRParts.thigh, legRParts.thigh.quaternion),
    shinR: createWorldAlignedAxes(legRParts.shin, legRParts.shin.quaternion),
    footR: createWorldAlignedAxes(legRParts.foot, legRParts.foot.quaternion),
  };

  groundShadow = createGroundShadow();
  scene.add(groundShadow);

  state.mode = 'builtin';
  state.style = isGirl ? 'anime-girl' : 'anime-boy';
  builtinRig = {
    isSphere: false,
    isAnime: true,
    animeVariant: variant,
    astralPreset: false,
    root,
    bones,
    face,
    accentMat,
    hairFront,
    hairL,
    hairR,
    skirtGroup,
    scarfTail,
  };
  applyBuiltinCamera();
  updateTriangleCount();
}

/**
 * АРИЯ ('aria-3d') — Парящий Астральный Оракул с короной, 4 сочленёнными
 * крыльями-лепестками, 4 гироскопами и нежным светящимся 3D-лицом.
 */
function buildBuiltinAria() {
  clearModel();
  state.baseRootRotY = 0.0;
  state.orbitYaw = 0.0;
  state.orbitPitch = 0.0;
  state.orbitTargetYaw = 0.0;
  state.orbitTargetPitch = 0.0;
  state.orbitHoldUntil = 0.0;

  const root = new THREE.Group();
  const pal = ARIA_PALETTE[state.aiState] || ARIA_PALETTE.idle;
  const colPrimary = new THREE.Color(pal.primary);
  const colSecondary = new THREE.Color(pal.secondary);
  const colAccent = new THREE.Color(pal.accent);

  const coreGroup = new THREE.Group();
  coreGroup.position.set(0, 1.18, 0);
  root.add(coreGroup);

  const coreAsm = createPlasmaCoreAssembly(colPrimary, colSecondary, colAccent, 0.88, 0.275);
  coreAsm.eqRingGroup.position.set(0, 0, -0.055);
  coreGroup.add(coreAsm.group);

  // Внешняя жемчужно-хрустальная оболочка под лицо Арии
  const shellMat = new THREE.MeshPhysicalMaterial({
    color: 0x261347,
    emissive: colSecondary,
    emissiveIntensity: 0.24,
    roughness: 0.08,
    metalness: 0.15,
    clearcoat: 1.0,
    transparent: true,
    opacity: 0.34,
  });
  const glassOrb = new THREE.Mesh(new THREE.SphereGeometry(0.198, 32, 24), shellMat);
  coreGroup.add(glassOrb);

  // Ажурная диадема-корона над сферой
  const hudPrimaryMat = new THREE.MeshStandardMaterial({
    color: colPrimary,
    emissive: colPrimary,
    emissiveIntensity: 1.25,
    roughness: 0.2,
    metalness: 0.45,
    transparent: true,
    opacity: 0.90,
  });
  const hudSecondaryMat = new THREE.MeshStandardMaterial({
    color: colSecondary,
    emissive: colSecondary,
    emissiveIntensity: 1.15,
    roughness: 0.22,
    metalness: 0.4,
    transparent: true,
    opacity: 0.85,
  });
  const hudAccentMat = new THREE.MeshStandardMaterial({
    color: colAccent,
    emissive: colAccent,
    emissiveIntensity: 1.45,
    roughness: 0.16,
    metalness: 0.3,
    transparent: true,
    opacity: 0.92,
  });

  const crown = new THREE.Group();
  crown.position.set(0, 0.202, 0);
  coreGroup.add(crown);
  const tiaraArch = new THREE.Mesh(
    new THREE.TorusGeometry(0.112, 0.0045, 8, 28, Math.PI * 0.92),
    hudAccentMat,
  );
  tiaraArch.rotation.z = Math.PI * 0.04;
  tiaraArch.position.set(0, -0.015, 0.03);
  crown.add(tiaraArch);
  for (let i = -2; i <= 2; i += 1) {
    const spike = new THREE.Mesh(
      new THREE.OctahedronGeometry(i === 0 ? 0.021 : 0.014, 0),
      i === 0 ? hudAccentMat : hudSecondaryMat,
    );
    spike.scale.set(0.62, 1.75 - Math.abs(i) * 0.28, 0.62);
    spike.position.set(i * 0.032, 0.018 - Math.abs(i) * 0.006, -Math.abs(i) * 0.010);
    spike.rotation.z = -i * 0.18;
    crown.add(spike);
  }

  // Боковые кристаллы-серёжки на ободе
  for (const side of [1, -1]) {
    const earGem = new THREE.Mesh(new THREE.OctahedronGeometry(0.018, 0), hudAccentMat);
    earGem.scale.set(0.55, 1.5, 0.65);
    earGem.position.set(side * 0.198, 0.005, 0.01);
    coreGroup.add(earGem);
  }

  // 4 сочленённых веерообразных крыла-лепестка (левые и правые, отведены назад за силуэт)
  const makeWing = (side, upper) => {
    const rootPivot = new THREE.Group();
    rootPivot.position.set(side * 0.185, upper ? 0.055 : -0.052, -0.078);
    coreGroup.add(rootPivot);

    const bladeGeo = new THREE.OctahedronGeometry(0.095, 1);
    const blade = new THREE.Mesh(bladeGeo, upper ? hudPrimaryMat : hudSecondaryMat);
    blade.scale.set(1.38, 0.34, 0.12);
    blade.position.set(side * 0.115, 0, 0);
    rootPivot.add(blade);

    const subFeather = new THREE.Mesh(new THREE.OctahedronGeometry(0.072, 1), hudSecondaryMat);
    subFeather.scale.set(1.20, 0.24, 0.10);
    subFeather.position.set(side * 0.095, upper ? 0.028 : -0.028, -0.010);
    subFeather.rotation.z = side * (upper ? 0.22 : -0.22);
    rootPivot.add(subFeather);

    const tipPivot = new THREE.Group();
    tipPivot.position.set(side * 0.215, 0, 0);
    rootPivot.add(tipPivot);
    const tip = new THREE.Mesh(new THREE.OctahedronGeometry(0.074, 0), hudAccentMat);
    tip.scale.set(1.42, 0.22, 0.10);
    tip.position.set(side * 0.098, 0, 0);
    tipPivot.add(tip);

    return { rootPivot, tipPivot, side, upper };
  };
  const wings = [
    makeWing(1, true),
    makeWing(1, false),
    makeWing(-1, true),
    makeWing(-1, false),
  ];

  // Грациозный астральный шлейф снизу (кристальный воротник + плавная светящаяся мантия)
  const tailPivot1 = new THREE.Group();
  tailPivot1.position.set(0, -0.20, -0.01);
  coreGroup.add(tailPivot1);
  const collarRing = new THREE.Mesh(new THREE.TorusGeometry(0.088, 0.008, 10, 26), hudAccentMat);
  collarRing.rotation.x = Math.PI / 2 - 0.12;
  tailPivot1.add(collarRing);
  const dressRing1 = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.128, 0.22, 24, 1, true), shellMat);
  dressRing1.position.y = -0.11;
  tailPivot1.add(dressRing1);

  const tailPivot2 = new THREE.Group();
  tailPivot2.position.set(0, -0.22, 0);
  tailPivot1.add(tailPivot2);
  const dressRing2 = new THREE.Mesh(new THREE.ConeGeometry(0.135, 0.26, 24, 1, true), shellMat);
  dressRing2.rotation.x = Math.PI;
  dressRing2.position.y = -0.14;
  tailPivot2.add(dressRing2);

  // Живое голографическое 3D-лицо Арии
  const face = createExpressiveFaceAssembly({
    eyeColor: 0x67e8f9,
    browColor: 0xf472b6,
    mouthColor: 0xfbcfe8,
    cheekColor: 0xf472b6,
    lidColor: 0x2a1454,
    eyeSep: 0.064,
    eyeScaleX: 1.22,
    eyeScaleY: 1.15,
    mouthWidth: 0.074,
    almond: true,
  });
  face.faceGroup.position.set(0, 0.008, 0.196);
  coreGroup.add(face.faceGroup);

  // Астральные HUD-кольца (аккуратно обрамляют портрет, не перекрывают лицо)
  const ringA = makeOrbitArcGroup(0.305, 0.0034, [[12, 138], [192, 138]], hudPrimaryMat, 24, hudAccentMat);
  ringA.position.z = -0.04;
  ringA.rotation.set(0.45, 0.22, 0.0);
  coreGroup.add(ringA);

  const ringB = makeOrbitArcGroup(0.342, 0.0030, [[0, 95], [120, 95], [240, 95]], hudSecondaryMat, 12, hudPrimaryMat);
  ringB.position.z = -0.05;
  ringB.rotation.set(-0.68, 0.55, 0.32);
  coreGroup.add(ringB);

  const ringC = makeOrbitArcGroup(0.376, 0.0024, [[25, 62], [115, 62], [205, 62], [295, 62]], hudAccentMat, 0, null);
  ringC.position.z = -0.06;
  ringC.rotation.set(0.82, -0.45, 0.15);
  coreGroup.add(ringC);

  const reticleRing = makeOrbitArcGroup(0.404, 0.0020, [[18, 54], [108, 54], [198, 54], [288, 54]], hudPrimaryMat, 8, hudAccentMat);
  reticleRing.position.z = -0.07;
  coreGroup.add(reticleRing);

  activeRoot = root;
  scene.add(root);

  state.mode = 'builtin';
  state.style = 'aria-3d';
  builtinRig = {
    isSphere: true,
    isAria: true,
    astralPreset: true,
    root,
    coreGroup,
    shellMat,
    crown,
    wings,
    tailPivot1,
    tailPivot2,
    face,
    ringA,
    ringB,
    ringC,
    reticleRing,
    hudPrimaryMat,
    hudSecondaryMat,
    hudAccentMat,
    ...coreAsm,
  };
  applyBuiltinCamera();
  updateTriangleCount();
}

function buildBuiltinSphere(preset = false) {
  if (preset === true || preset === 'aria-3d') {
    buildBuiltinAria();
  } else if (preset === 'anime-girl') {
    buildBuiltinAnimeCharacter('girl');
  } else if (preset === 'anime-boy') {
    buildBuiltinAnimeCharacter('boy');
  } else {
    buildBuiltinNoahSphere();
  }
}

function buildBuiltinAndroid(astralPreset = false) {
  return buildBuiltinSphere(astralPreset);
}

function applyBuiltinCamera() {
  if (!camera) return;
  if (builtinRig && builtinRig.isAnime) {
    const isGirl = builtinRig.animeVariant !== 'boy';
    if (state.cameraMode === 'full') {
      camera.position.set(0, 0.88, 3.85);
      camera.lookAt(0, 0.86, 0);
    } else if (state.cameraMode === 'bust') {
      camera.position.set(0, isGirl ? 1.24 : 1.28, 2.38);
      camera.lookAt(0, isGirl ? 1.20 : 1.24, 0);
    } else {
      camera.position.set(0, isGirl ? 1.46 : 1.50, 2.08);
      camera.lookAt(0, isGirl ? 1.43 : 1.47, 0);
    }
    return;
  }
  if (builtinRig && builtinRig.isNoahSphere) {
    if (state.cameraMode === 'full') {
      camera.position.set(0, 1.15, 3.22);
      camera.lookAt(0, 1.15, 0);
    } else if (state.cameraMode === 'bust') {
      camera.position.set(0, 1.15, 2.74);
      camera.lookAt(0, 1.15, 0);
    } else {
      camera.position.set(0, 1.15, 2.36);
      camera.lookAt(0, 1.15, 0);
    }
    return;
  }
  // Ария
  if (state.cameraMode === 'full') {
    camera.position.set(0, 1.04, 3.25);
    camera.lookAt(0, 1.00, 0);
  } else if (state.cameraMode === 'bust') {
    camera.position.set(0, 1.16, 2.82);
    camera.lookAt(0, 1.13, 0);
  } else {
    camera.position.set(0, 1.19, 2.55);
    camera.lookAt(0, 1.17, 0);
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
      || n.includes('ring') || n.includes('pinky') || n.includes('twist') || n.includes('helper')) {
    return null;
  }

  if (/^(head|headtop|head_joint|head_01)$/.test(n) || (n.includes('head') && !n.includes('end') && !n.includes('top'))) return 'head';
  if (n.includes('neck')) return 'neck';
  if (n.includes('jaw') || n.includes('chin')) return 'jaw';
  if (/^(spine2|spine02|spine_02|spine_03|upperchest|chest|torso|ribcage)/.test(n) || n.includes('upperchest') || n.includes('chest')) return 'chest';
  if (/^(spine1|spine01|spine_01|spine)$/.test(n) || (n.includes('spine') && !n.includes('2') && !n.includes('3'))) return 'spine';
  if ((n === 'hips' || n === 'pelvis' || n === 'root_hips' || n.includes('pelvis')) && !isL && !isR) return 'hips';

  if (isL && (n.includes('clavicle') || (n.includes('shoulder') && !n.includes('upper')))) return 'shoulderL';
  if (isR && (n.includes('clavicle') || (n.includes('shoulder') && !n.includes('upper')))) return 'shoulderR';

  if (isL && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm') || n.includes('elbow'))) return 'foreL';
  if (isR && (n.includes('forearm') || n.includes('lowerarm') || n.includes('lower_arm') || n.includes('elbow'))) return 'foreR';

  if (isL && (n.includes('hand') || n.includes('wrist'))) return 'handL';
  if (isR && (n.includes('hand') || n.includes('wrist'))) return 'handR';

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
        surpriseIdx: [],
        browIdx: [],
      };
      for (const [k, idx] of Object.entries(dict)) {
        const kl = k.toLowerCase();
        if (/(mouthopen|jawopen|jaw_open|viseme_aa|mth_a|^aa$|^oh$|^ah$)/.test(kl)) entry.mouthIdx.push(idx);
        if (/(eyeblink|blink)/.test(kl)) entry.blinkIdx.push(idx);
        if (/(smile|happy|mouthsmile|fcl_all_joy|joy)/.test(kl)) entry.smileIdx.push(idx);
        if (/(surprise|shock|wide|fcl_all_surprised)/.test(kl)) entry.surpriseIdx.push(idx);
        if (/(frown|brow|angry|focus|squint)/.test(kl)) entry.browIdx.push(idx);
      }
      if (entry.mouthIdx.length || entry.blinkIdx.length || entry.smileIdx.length
          || entry.surpriseIdx.length || entry.browIdx.length) {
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
 * Расширенный 22-костный процедурный скелет для статических человекоподобных .glb:
 * добавлены подвижная нижняя челюсть (Jaw для липсинка), носки стоп (Toes для переката шага),
 * гибкий торс, ключицы, локти и кисти.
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
  if (H < 0.35 || H < size.x * 0.35 || H < size.z * 0.40) {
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
  const torsoXsNeg = [];
  const torsoXsPos = [];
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

  const armNeg = detectArmChain(-1, Math.abs(minArmX));
  const armPos = detectArmChain(+1, Math.abs(maxArmX));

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
  const jawY = minY + 0.878 * H;
  const kneeY = minY + 0.27 * H;
  const ankleY = minY + 0.055 * H;

  // 22-костный скелет: индексы 0..21
  const boneNames = [
    'Hips',         // 0
    'Spine',        // 1
    'Chest',        // 2
    'Neck',         // 3
    'Head',         // 4
    'LeftShoulder', // 5 (+X)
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
    'Jaw',          // 19 (нижняя челюсть)
    'LeftToes',     // 20
    'RightToes',    // 21
  ];
  const bones = boneNames.map((nm) => {
    const b = new THREE.Bone();
    b.name = nm;
    return b;
  });

  const worldPositions = [
    new THREE.Vector3(0, hipsY, legZ * 0.5),
    new THREE.Vector3(0, waistY, chestZ * 0.6),
    new THREE.Vector3(0, chestY, chestZ),
    new THREE.Vector3(0, neckY, (chestZ + headZ) * 0.5),
    new THREE.Vector3(0, headBaseY, headZ),
    new THREE.Vector3(armPos.shoulder.x * 0.45, chestY + 0.055 * H, armPos.shoulder.z * 0.5),
    armPos.shoulder.clone(),
    armPos.elbow.clone(),
    armPos.hand.clone(),
    new THREE.Vector3(armNeg.shoulder.x * 0.45, chestY + 0.055 * H, armNeg.shoulder.z * 0.5),
    armNeg.shoulder.clone(),
    armNeg.elbow.clone(),
    armNeg.hand.clone(),
    new THREE.Vector3(legXR, hipsY - 0.025 * H, legZ),
    new THREE.Vector3(legXR, kneeY, legZ),
    new THREE.Vector3(legXR, ankleY, legZ),
    new THREE.Vector3(legXL, hipsY - 0.025 * H, legZ),
    new THREE.Vector3(legXL, kneeY, legZ),
    new THREE.Vector3(legXL, ankleY, legZ),
    new THREE.Vector3(0, jawY, headZ + 0.028 * H),
    new THREE.Vector3(legXR, minY + 0.018 * H, legZ + 0.048 * H),
    new THREE.Vector3(legXL, minY + 0.018 * H, legZ + 0.048 * H),
  ];

  const parentIdx = [-1, 0, 1, 2, 3, 2, 5, 6, 7, 2, 9, 10, 11, 0, 13, 14, 0, 16, 17, 4, 15, 18];
  root.add(bones[0]);
  for (let i = 1; i < bones.length; i += 1) {
    bones[parentIdx[i]].add(bones[i]);
  }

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
        const wHeadRaw = smoothstep(0.818, 0.865, yn);
        const isLowerJaw = (yn >= 0.840 && yn <= 0.895 && vz > headZ + 0.008 * H && Math.abs(vx) < 0.055 * H);
        const wJaw = isLowerJaw
          ? wHeadRaw * smoothstep(0.895, 0.868, yn) * smoothstep(0.835, 0.858, yn) * 0.72
          : 0.0;
        const wHead = Math.max(0.0, wHeadRaw - wJaw);
        const wNeck = smoothstep(0.775, 0.812, yn) * (1.0 - wHeadRaw);
        const wChest = smoothstep(0.625, 0.725, yn) * (1.0 - smoothstep(0.785, 0.835, yn));
        const wSpine = smoothstep(0.525, 0.605, yn) * (1.0 - smoothstep(0.645, 0.725, yn));
        const wHips = 1.0 - smoothstep(0.525, 0.615, yn);

        w[4] += wHead;
        w[19] += wJaw;
        w[3] += wNeck;
        w[2] += wChest;
        w[1] += wSpine;
        w[0] += wHips;
      } else {
        const sidePos = smoothstep(-0.038 * H, 0.038 * H, vx);
        const sideNeg = 1.0 - sidePos;
        const centerSkirt = (1.0 - smoothstep(0.015 * H, 0.055 * H, Math.abs(vx)))
          * smoothstep(0.28, 0.48, yn) * 0.45;

        const wHipTop = smoothstep(0.415, 0.49, yn);
        const wFootBase = 1.0 - smoothstep(0.055, 0.105, yn);
        const toeMask = vz > legZ + 0.032 * H ? smoothstep(legZ + 0.025 * H, legZ + 0.065 * H, vz) * 0.75 : 0.0;
        const wToes = wFootBase * toeMask;
        const wFoot = Math.max(0.0, wFootBase - wToes);
        const wShin = smoothstep(0.055, 0.105, yn) * (1.0 - smoothstep(0.245, 0.305, yn));
        const wThigh = Math.max(0.0, (1.0 - wHipTop) * (1.0 - wFootBase - wShin));

        w[0] += wHipTop + centerSkirt;
        const legScale = Math.max(0.0, 1.0 - wHipTop - centerSkirt);
        w[13] += legScale * sidePos * wThigh;
        w[14] += legScale * sidePos * wShin;
        w[15] += legScale * sidePos * wFoot;
        w[20] += legScale * sidePos * wToes;
        w[16] += legScale * sideNeg * wThigh;
        w[17] += legScale * sideNeg * wShin;
        w[18] += legScale * sideNeg * wFoot;
        w[21] += legScale * sideNeg * wToes;
      }
    }

    const bestIdx = [0, 0, 0, 0];
    const bestVal = [0, 0, 0, 0];
    for (let bi = 0; bi < 22; bi += 1) {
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
    toeL: 'leftToes',
    toeR: 'rightToes',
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
  let radiusX = size.x * 0.52;

  if (state.cameraMode === 'full') {
    targetY = box.min.y + height * 0.50;
    radius = Math.max(size.x * 0.58, height * 0.54);
    radiusX = size.x * 0.56;
  } else if (state.cameraMode === 'bust') {
    targetY = chestPos ? chestPos.y - height * 0.01 : (box.min.y + height * 0.66);
    radius = height * 0.31;
    radiusX = Math.min(size.x * 0.45, height * 0.34);
    if (headPos) targetX = headPos.x;
  } else {
    if (headPos) {
      targetX = headPos.x;
      targetY = headPos.y + height * 0.022;
      radius = Math.max(0.22, height * 0.20);
      radiusX = radius * 0.96;
    } else {
      targetY = box.min.y + height * 0.82;
      radius = height * 0.21;
      radiusX = radius * 0.96;
    }
  }

  const aspect = Math.max(0.45, Number(camera.aspect) || 1.0);
  const tanHalfV = Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5));
  const tanHalfH = Math.max(0.05, tanHalfV * aspect);
  const distV = radius / tanHalfV;
  const distH = radiusX / tanHalfH;
  const dist = Math.max(0.48, Math.max(distV, distH) * 1.22);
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

function clipHasRealMotion(clip) {
  if (!clip || !Array.isArray(clip.tracks) || clip.tracks.length === 0) return false;
  for (const tr of clip.tracks) {
    if (!tr || !tr.values || !tr.values.length) continue;
    const vs = tr.getValueSize ? tr.getValueSize() : 3;
    const count = Math.floor(tr.values.length / Math.max(1, vs));
    if (count < 2) continue;
    let maxDelta = 0;
    for (let c = 0; c < vs; c += 1) {
      let minV = tr.values[c];
      let maxV = minV;
      for (let k = 1; k < count; k += 1) {
        const v = tr.values[k * vs + c];
        if (v < minV) minV = v;
        if (v > maxV) maxV = v;
      }
      if (maxV - minV > maxDelta) maxDelta = maxV - minV;
    }
    if (maxDelta > 0.028) return true;
  }
  return false;
}

function armsLookStuckInTPose(rig, root) {
  if (!rig || !rig.bones || !root) return false;
  root.updateMatrixWorld(true);
  const pA = new THREE.Vector3();
  const pB = new THREE.Vector3();
  for (const [armK, childK] of [['armL', 'foreL'], ['armR', 'foreR']]) {
    const arm = rig.bones[armK]?.node;
    const child = rig.bones[childK]?.node || arm?.children?.[0];
    if (!arm || !child) continue;
    arm.getWorldPosition(pA);
    child.getWorldPosition(pB);
    const d = pB.sub(pA);
    if (d.lengthSq() < 1e-6) continue;
    d.normalize();
    if (Math.abs(d.x) > 0.42 || d.y > -0.58) {
      return true;
    }
  }
  return false;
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
      if (vrm.lookAt) {
        try {
          vrmLookTarget = new THREE.Object3D();
          vrmLookTarget.position.set(0, 1.48, 1.8);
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
      const idleClip = pickEmbeddedIdleClip(gltf.animations);
      const useMixer = Boolean(idleClip && clipHasRealMotion(idleClip));
      if (useMixer) {
        mixer = new THREE.AnimationMixer(activeRoot);
        const action = mixer.clipAction(idleClip);
        action.play();
        mixer.update(0.016);
      }
      glbRig = bindGlbSkeleton(activeRoot, !useMixer);
      if (mixer && (!glbRig.hasBones || armsLookStuckInTPose(glbRig, activeRoot))) {
        mixer.stopAllAction();
        mixer = null;
        glbRig = bindGlbSkeleton(activeRoot, true);
      }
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
  const isAria = Boolean(builtinRig && builtinRig.isAria);
  const srcPal = (isAria ? ARIA_PALETTE : STATE_PALETTE)[state.aiState]
    || (isAria ? ARIA_PALETTE.idle : STATE_PALETTE.idle);
  const hex = srcPal.primary || STATE_HEX[state.aiState] || STATE_HEX.idle;
  if (rimLight) rimLight.color.setHex(hex);
  if (!builtinRig) return;

  let pCol = srcPal.primary;
  const sCol = srcPal.secondary;
  let aCol = srcPal.accent;
  if (state.emotion === 'happy' && state.aiState === 'idle') {
    aCol = isAria ? 0xfde047 : 0x6ee7b7;
  } else if (state.emotion === 'alert') {
    pCol = 0xf43f5e;
  }

  if (builtinRig.isAnime && builtinRig.accentMat) {
    const accHex = builtinRig.animeVariant === 'boy' ? pCol : (state.aiState === 'idle' ? 0xf472b6 : pCol);
    builtinRig.accentMat.color.setHex(accHex);
    builtinRig.accentMat.emissive.setHex(accHex);
  }
  if (!builtinRig.isSphere) return;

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

  if (builtinRig.isNoahSphere) {
    builtinRig.hudPrimaryMat.color.setHex(pCol);
    builtinRig.hudPrimaryMat.emissive.setHex(pCol);
    builtinRig.hudSecondaryMat.color.setHex(sCol);
    builtinRig.hudSecondaryMat.emissive.setHex(sCol);
    builtinRig.hudAccentMat.color.setHex(aCol);
    builtinRig.hudAccentMat.emissive.setHex(aCol);
    builtinRig.glassMat.emissive.setHex(sCol);
    builtinRig.extraMat.color.setHex(aCol);
  }
  if (builtinRig.isAria) {
    builtinRig.hudPrimaryMat.color.setHex(pCol);
    builtinRig.hudPrimaryMat.emissive.setHex(pCol);
    builtinRig.hudSecondaryMat.color.setHex(sCol);
    builtinRig.hudSecondaryMat.emissive.setHex(sCol);
    builtinRig.hudAccentMat.color.setHex(aCol);
    builtinRig.hudAccentMat.emissive.setHex(aCol);
    builtinRig.shellMat.emissive.setHex(sCol);
  }
}

function activeActionEnvelope(nowS) {
  if (!state.actionName || nowS >= state.actionUntil) {
    return { name: '', env: 0.0, phase: 0.0 };
  }
  const dur = Math.max(0.2, state.actionDuration);
  const elapsed = dur - (state.actionUntil - nowS);
  const t = Math.max(0.0, Math.min(1.0, elapsed / dur));
  const env = Math.sin(t * Math.PI);
  return { name: state.actionName, env, phase: t };
}

function stepReactorEq(rig, nowS, speedMult, isThink, isAct, isListen) {
  rig.plasmaUniforms.uTime.value = nowS;
  rig.plasmaUniforms.uSpeak.value = state.mouth;
  rig.plasmaUniforms.uThink.value = isThink * 0.8 + isAct * 1.0;
  rig.plasmaUniforms.uPulse.value = 0.5 + 0.5 * Math.sin(nowS * 3.1) + state.nodImpulse * 0.5;
  rig.plasmaSphere.rotation.y = nowS * 0.35 * speedMult;
  rig.plasmaSphere.rotation.x = Math.sin(nowS * 0.42) * 0.18;

  rig.particleUniforms.uTime.value = nowS;
  rig.particleUniforms.uSpeak.value = state.mouth;
  rig.particleUniforms.uThink.value = isThink * 0.9 + isAct * 1.1;

  rig.kernel.rotation.y = -nowS * 0.95 * speedMult;
  rig.kernel.rotation.x = nowS * 0.62 * speedMult;
  rig.kernel.scale.setScalar(1.0 + state.mouth * 0.38 + Math.sin(nowS * 4.5) * 0.08);
  rig.kernelMat.emissiveIntensity = 1.45 + state.mouth * 1.35 + Math.sin(nowS * 3.6) * 0.35;

  rig.innerCrystal.rotation.y = nowS * 0.48 * speedMult;
  rig.innerCrystal.rotation.z = Math.sin(nowS * 0.55) * 0.32;

  rig.cageLines.rotation.y = -nowS * 0.22 * speedMult;
  rig.cageLines.rotation.x = Math.cos(nowS * 0.31) * 0.25;
  rig.cageLines.scale.setScalar(1.0 + state.mouth * 0.075 + isListen * 0.035);
  rig.cageMat.opacity = 0.22 + state.mouth * 0.28 + isThink * 0.15 + state.nodImpulse * 0.2;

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
      ? Math.max(0.35, idleRipple + state.mouth * 2.45 * Math.max(0.15, hWave))
      : (isListen ? 0.45 + 0.30 * Math.max(0.0, Math.sin(nowS * 4.2 - eb.angle)) : idleRipple);
    eb.bar.scale.y = amp;
    eb.bar.position.x = eb.baseR + (amp - 1.0) * 0.008;
  }
}

function stepBuiltinAriaRig(nowS, pointerActive, swayX, swayY, actInfo) {
  const rig = builtinRig;
  if (!rig || !rig.isAria) return;

  const isThink = state.aiState === 'thinking' ? 1.0 : 0.0;
  const isAct = state.aiState === 'acting' ? 1.0 : 0.0;
  const isListen = state.aiState === 'listening' ? 1.0 : 0.0;
  const wHappy = state.emoWeights.happy || 0;
  const wCurious = state.emoWeights.curious || 0;
  const wAlert = state.emoWeights.alert || 0;
  const speedMult = 1.0 + isThink * 0.8 + isAct * 1.1 + (state.speaking ? 0.55 : 0.0);

  stepReactorEq(rig, nowS, speedMult, isThink, isAct, isListen);

  const floatY = Math.sin(nowS * 1.65) * 0.018 + Math.cos(nowS * 0.85) * 0.007
    + wHappy * Math.abs(Math.sin(nowS * 3.4)) * 0.016;
  const moveYaw = state.moveSpeed > 0.05 ? THREE.MathUtils.clamp(state.moveVx * 0.42, -0.5, 0.5) : 0.0;
  const moveTilt = state.moveSpeed > 0.05 ? state.moveSpeed * 0.12 : 0.0;

  rig.coreGroup.position.y = 1.18 + floatY;
  rig.coreGroup.position.x = Math.sin(nowS * 0.7) * 0.010;
  rig.coreGroup.rotation.y = swayY * 0.92 + state.orbitYaw + moveYaw;
  rig.coreGroup.rotation.x = swayX * 0.95 + state.orbitPitch + moveTilt;
  rig.coreGroup.rotation.z = wCurious * 0.16 - state.moveVx * 0.08 + Math.sin(nowS * 0.62) * 0.03;

  // Выразительное 3D-лицо Арии
  updateExpressiveFace(
    rig.face,
    nowS,
    state.lookX,
    state.lookY,
    state.blink,
    state.mouth,
    state.mouthWidth,
    state.emoWeights,
  );

  // Живые сочленённые крылья Арии
  const flapBase = Math.sin(nowS * (2.6 + state.moveSpeed * 3.5 + wHappy * 2.0)) * (0.14 + state.mouth * 0.12 + wHappy * 0.15);
  const spreadWing = wHappy * 0.25 + wAlert * 0.30 - isThink * 0.28 + (actInfo.name === 'celebrate' ? actInfo.env * 0.42 : 0);
  for (const w of rig.wings) {
    const upperOffset = w.upper ? 0.24 : -0.22;
    const flap = flapBase + (w.upper ? 0.06 : -0.05) * Math.cos(nowS * 3.1);
    const waveTip = (actInfo.name === 'wave' && w.side > 0) ? Math.sin(nowS * 12.0) * actInfo.env * 0.45 : 0;
    w.rootPivot.rotation.z = w.side * (upperOffset + flap + spreadWing + waveTip);
    w.rootPivot.rotation.y = -w.side * (0.28 - spreadWing * 0.35 + flap * 0.5);
    w.tipPivot.rotation.z = w.side * (flap * 0.85 + 0.12);
  }

  // Корона и шлейф
  rig.crown.rotation.y = Math.sin(nowS * 0.9) * 0.12;
  rig.crown.position.y = 0.202 + wAlert * 0.018 + Math.sin(nowS * 2.2) * 0.005;
  rig.tailPivot1.rotation.x = 0.08 + Math.sin(nowS * 1.4) * 0.06 + moveTilt * 1.5;
  rig.tailPivot1.rotation.z = Math.cos(nowS * 0.9) * 0.06 - state.moveVx * 0.12;
  rig.tailPivot2.rotation.x = 0.10 + Math.sin(nowS * 1.4 - 0.8) * 0.09;

  // HUD гироскопы
  const lookYaw = state.lookX * (pointerActive ? 0.34 : 0.12);
  const lookPitch = state.lookY * (pointerActive ? 0.26 : 0.09);
  rig.ringA.rotation.z = nowS * 0.58 * speedMult;
  rig.ringA.rotation.x = 0.48 - lookPitch * 0.45 + Math.sin(nowS * 0.6) * 0.14;
  rig.ringA.rotation.y = lookYaw * 0.55 + Math.cos(nowS * 0.4) * 0.18;

  rig.ringB.rotation.z = -nowS * 0.74 * speedMult;
  rig.ringB.rotation.x = -0.68 + Math.sin(nowS * 0.52) * 0.22 + wCurious * 0.22;
  rig.ringB.rotation.y = 0.42 + Math.cos(nowS * 0.48) * 0.24;

  rig.ringC.rotation.z = nowS * 0.42 * speedMult;
  rig.ringC.rotation.y = -0.45 + lookYaw * 0.75;
  rig.ringC.rotation.x = 0.80 - lookPitch * 0.65;

  rig.reticleRing.rotation.z = -nowS * 0.25 + (pointerActive ? state.lookX * 0.35 : 0);
  rig.reticleRing.rotation.y = lookYaw * 0.85;
  rig.reticleRing.rotation.x = -lookPitch * 0.85;

  rig.eqRingGroup.rotation.y = lookYaw * 0.65;
  rig.eqRingGroup.rotation.x = 0.22 - lookPitch * 0.55;
  rig.eqRingGroup.rotation.z = nowS * 0.18 * speedMult;
}

function stepBuiltinNoahSphereRig(nowS, pointerActive, swayX, swayY, actInfo) {
  const rig = builtinRig;
  if (!rig || !rig.isNoahSphere) return;

  const isThink = state.aiState === 'thinking' ? 1.0 : 0.0;
  const isAct = state.aiState === 'acting' ? 1.0 : 0.0;
  const isListen = state.aiState === 'listening' ? 1.0 : 0.0;
  const wHappy = state.emoWeights.happy || 0;
  const wCurious = state.emoWeights.curious || 0;
  const wAlert = state.emoWeights.alert || 0;
  const beatDance = state.beatLevel > 0.03 ? state.beatLevel : 0.0;
  const speedMult = 1.0 + isThink * 0.9 + isAct * 1.2 + (state.speaking ? 0.6 : 0.0) + beatDance * 0.7;

  stepReactorEq(rig, nowS, speedMult, isThink, isAct, isListen);

  const floatY = Math.sin(nowS * 1.45) * 0.016 + Math.cos(nowS * 0.72) * 0.006
    + wHappy * Math.abs(Math.sin(nowS * 3.1)) * 0.014
    + beatDance * Math.sin(nowS * 9.8) * 0.014;
  const moveYaw = state.moveSpeed > 0.05 ? THREE.MathUtils.clamp(state.moveVx * 0.35, -0.45, 0.45) : 0.0;
  const moveTilt = state.moveSpeed > 0.05 ? state.moveSpeed * 0.10 : 0.0;

  rig.coreGroup.position.y = 1.15 + floatY;
  rig.coreGroup.position.x = Math.sin(nowS * 0.62) * 0.008;
  rig.coreGroup.rotation.y = swayY * 0.65 + state.orbitYaw + moveYaw;
  rig.coreGroup.rotation.x = swayX * 0.60 + state.orbitPitch + moveTilt;
  rig.coreGroup.rotation.z = wCurious * 0.12 - state.moveVx * 0.07 + Math.sin(nowS * 0.55) * 0.025;

  const pulseScale = 1.0 + state.mouth * 0.055 + state.nodImpulse * 0.05 + beatDance * 0.04;
  rig.glassShell.scale.setScalar(pulseScale);
  rig.glassMat.emissiveIntensity = 0.18 + state.mouth * 0.25 + isThink * 0.18 + wAlert * 0.22;

  rig.extraOrbitParticles.rotation.y = nowS * 0.45 * speedMult;
  rig.extraOrbitParticles.rotation.z = Math.sin(nowS * 0.7) * 0.22;

  const lookYaw = state.lookX * (pointerActive ? 0.42 : 0.12);
  const lookPitch = state.lookY * (pointerActive ? 0.32 : 0.09);

  rig.ringA.rotation.z = nowS * 0.62 * speedMult + (actInfo.name === 'celebrate' ? actInfo.env * 2.4 : 0);
  rig.ringA.rotation.x = 0.42 - lookPitch * 0.45 + Math.sin(nowS * 0.58) * 0.14;
  rig.ringA.rotation.y = 0.24 + lookYaw * 0.55 + Math.cos(nowS * 0.44) * 0.18;

  rig.ringB.rotation.z = -nowS * 0.78 * speedMult;
  rig.ringB.rotation.x = -0.66 + Math.sin(nowS * 0.48) * 0.20 + wCurious * 0.24;
  rig.ringB.rotation.y = 0.54 + Math.cos(nowS * 0.42) * 0.24;

  rig.ringC.rotation.z = nowS * 0.46 * speedMult;
  rig.ringC.rotation.y = -0.45 + lookYaw * 0.75;
  rig.ringC.rotation.x = 0.84 - lookPitch * 0.65;

  rig.reticleRing.rotation.z = -nowS * 0.28 + (pointerActive ? state.lookX * 0.38 : 0);
  rig.reticleRing.rotation.y = lookYaw * 0.90;
  rig.reticleRing.rotation.x = -lookPitch * 0.90;

  rig.meridianA.rotation.z = nowS * 0.28 * speedMult;
  rig.meridianB.rotation.x = Math.PI / 3 + nowS * 0.34 * speedMult;

  rig.eqRingGroup.rotation.y = lookYaw * 0.70;
  rig.eqRingGroup.rotation.x = 0.24 - lookPitch * 0.58;
  rig.eqRingGroup.rotation.z = nowS * 0.20 * speedMult;
}

function stepAnimeSprings(rig, nowS, walkAmt, walkPhase) {
  if (!rig || !rig.isAnime) return;
  const wHappy = state.emoWeights.happy || 0;
  const swayWind = Math.sin(nowS * 1.9) * 0.045 + Math.cos(nowS * 1.1) * 0.025;
  const walkSwing = walkAmt * Math.sin(walkPhase - 0.55) * 0.18;
  const headInertia = -state.lookX * 0.08;

  if (rig.hairFront) {
    rig.hairFront.rotation.x = Math.sin(nowS * 2.2) * 0.03 + walkAmt * 0.08;
    rig.hairFront.rotation.z = swayWind * 0.35 + headInertia * 0.4;
  }
  if (rig.hairL) {
    rig.hairL.rotation.z = 0.08 + swayWind + wHappy * 0.06 * Math.sin(nowS * 5.0) + walkAmt * 0.10 + headInertia * 0.5;
    rig.hairL.rotation.x = 0.06 + Math.abs(walkSwing) * 0.45;
  }
  if (rig.hairR) {
    rig.hairR.rotation.z = -0.08 - swayWind - wHappy * 0.06 * Math.cos(nowS * 5.0) - walkAmt * 0.10 + headInertia * 0.5;
    rig.hairR.rotation.x = 0.06 + Math.abs(walkSwing) * 0.45;
  }
  if (rig.skirtGroup) {
    rig.skirtGroup.rotation.z = walkAmt * Math.sin(walkPhase) * 0.06 + swayWind * 0.35;
    rig.skirtGroup.rotation.x = walkAmt * 0.05;
  }
  if (rig.scarfTail) {
    rig.scarfTail.rotation.x = -0.10 - walkAmt * 0.28 - Math.abs(swayWind) * 0.8;
    rig.scarfTail.rotation.z = swayWind * 1.4 - state.moveVx * 0.22;
  }
}

/**
 * Процедурная генерация живых, пластичных движений для гуманоидов
 * (включая anime-girl, anime-boy, VRM и модели Grab3D):
 *   • синхронный шаг по скорости перемещения окна (`state.walkCycle`),
 *   • сменяемые естественные позы покоя с переносом веса тела,
 *   • многосуставный принцип overlapping action (плечо → локоть → кисть → корпус → голова),
 *   • выразительный язык тела на эмоциях и речи вместо жёсткого «поднятия рук вверх».
 */
function stepHumanoidBones(bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo = { name: '', env: 0, phase: 0 }) {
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
  const nodTap = Math.sin(state.nodImpulse * Math.PI) * state.nodImpulse;
  const walkAmt = Math.min(1.0, state.moveSpeed);
  const walkPhase = state.walkCycle;

  // Сменяемые естественные позы покоя (плавный цикл ~9 секунд)
  const poseWaveA = Math.max(0, Math.sin(nowS * 0.36));
  const poseWaveB = Math.max(0, -Math.sin(nowS * 0.36));
  const shiftPhase = nowS * (isActing ? 0.90 : 0.52);
  const weightShift = Math.sin(shiftPhase) * 0.015 + Math.cos(nowS * 0.27) * 0.005;
  const kneeBounce = Math.abs(Math.sin(shiftPhase)) * 0.018
    + wHappy * Math.abs(Math.sin(nowS * 3.0)) * 0.026
    + (actInfo.name === 'celebrate' ? Math.abs(Math.sin(actInfo.phase * Math.PI * 2)) * 0.045 : 0);

  if (bones.hips) {
    bones.hips.node.position.x = bones.hips.basePos.x + weightShift * (1.0 - walkAmt * 0.5);
    bones.hips.node.position.y = bones.hips.basePos.y - kneeBounce * 0.07 + walkAmt * Math.abs(Math.sin(walkPhase)) * 0.020;
    applyWorldPoseDelta(
      bones.hips,
      (isListen ? 0.022 : (isActing ? 0.032 : 0.0)) + walkAmt * 0.035,
      Math.sin(shiftPhase) * 0.055 + torsoTurnY * 0.28 + walkAmt * Math.sin(walkPhase) * 0.08,
      Math.sin(shiftPhase) * 0.032 + walkAmt * Math.cos(walkPhase) * 0.035,
    );
  }

  // Ноги и носки: шаг синхронизирован с движением по экрану
  const strideL = walkAmt * Math.sin(walkPhase) * 0.32;
  const strideR = walkAmt * Math.sin(walkPhase + Math.PI) * 0.32;
  const legBendL = 0.04 + Math.max(0, Math.sin(shiftPhase)) * 0.048 + kneeBounce * 0.36 + Math.max(0, -strideL) * 0.72;
  const legBendR = 0.04 + Math.max(0, -Math.sin(shiftPhase)) * 0.048 + kneeBounce * 0.36 + Math.max(0, -strideR) * 0.72;

  if (bones.thighL) applyWorldPoseDelta(bones.thighL, -legBendL * 0.5 - strideL, 0.035, 0.022);
  if (bones.shinL) applyWorldPoseDelta(bones.shinL, legBendL, 0, 0);
  if (bones.footL) applyWorldPoseDelta(bones.footL, -legBendL * 0.45 + strideL * 0.38, 0, 0);
  if (bones.toeL) applyWorldPoseDelta(bones.toeL, walkAmt * Math.max(0, strideL) * 0.32, 0, 0);

  if (bones.thighR) applyWorldPoseDelta(bones.thighR, -legBendR * 0.5 - strideR, -0.035, -0.022);
  if (bones.shinR) applyWorldPoseDelta(bones.shinR, legBendR, 0, 0);
  if (bones.footR) applyWorldPoseDelta(bones.footR, -legBendR * 0.45 + strideR * 0.38, 0, 0);
  if (bones.toeR) applyWorldPoseDelta(bones.toeR, walkAmt * Math.max(0, strideR) * 0.32, 0, 0);

  // Позвоночник и грудная клетка (естественная осанка, контр-повороты, наклон на эмоциях)
  const leanFwd = (isListen ? 0.06 : (isActing ? 0.045 : (isThink ? -0.022 : 0.0)))
    + wFocused * 0.055 - wAlert * 0.045 + sp * 0.025 + walkAmt * 0.048;
  if (bones.spine) {
    applyWorldPoseDelta(
      bones.spine,
      breathCycle * 0.024 + leanFwd * 0.52 - (actInfo.name === 'stretch' ? actInfo.env * 0.14 : 0),
      torsoTurnY * 0.38 - Math.sin(shiftPhase) * 0.04 - walkAmt * Math.sin(walkPhase) * 0.06,
      torsoTiltZ * 0.45 - Math.sin(shiftPhase) * 0.026 + (poseWaveA - poseWaveB) * 0.025,
    );
  }
  if (bones.chest) {
    applyWorldPoseDelta(
      bones.chest,
      breathCycle * 0.036 + leanFwd * 0.48 - (actInfo.name === 'stretch' ? actInfo.env * 0.12 : 0) + wHappy * 0.03 * Math.sin(nowS * 2.8),
      torsoTurnY * 0.45 + (sp > 0 ? Math.sin(nowS * 1.9) * 0.055 * sp : Math.sin(nowS * 0.42) * 0.03),
      torsoTiltZ * 0.55 + wCurious * 0.065 + wHappy * Math.sin(nowS * 2.2) * 0.04,
    );
  }

  // Живая многосуставная работа рук с запаздыванием фаз (shoulder -> arm -> forearm -> hand)
  const breathArm = breathCycle * 0.04;
  const idleDriftL = Math.sin(nowS * 0.85) * 0.04 + poseWaveA * 0.08;
  const idleDriftR = Math.cos(nowS * 0.78 + 0.6) * 0.04 + poseWaveB * 0.08;

  // Базовая расслабленная стойка: руки мягко согнуты в локтях, слегка у корпуса (без Т-позы и палок)
  let armLFwd = 0.08 + breathArm * 0.35 + idleDriftL - strideL * 0.60;
  let armLOut = 0.05 + breathArm * 0.35 + poseWaveA * 0.05;
  let armLYaw = 0.10 + poseWaveA * 0.08;
  let foreLFlex = 0.32 + Math.sin(nowS * 0.88 - 0.5) * 0.06 + poseWaveA * 0.22;
  let handLWave = Math.sin(nowS * 1.05 - 1.0) * 0.09;

  let armRFwd = 0.08 + breathArm * 0.35 + idleDriftR - strideR * 0.60;
  let armROut = 0.05 + breathArm * 0.35 + poseWaveB * 0.05;
  let armRYaw = 0.10 + poseWaveB * 0.08;
  let foreRFlex = 0.34 + Math.cos(nowS * 0.82 - 0.5) * 0.06 + poseWaveB * 0.22;
  let handRWave = Math.cos(nowS * 1.0 - 1.0) * 0.09;

  // Асимметричная речь с мягкой жестикуляцией у груди/плеч (overlapping action)
  if (sp > 0.05) {
    const waveR = Math.sin(nowS * 3.1) * 0.5 + 0.5;
    const waveL = Math.sin(nowS * 2.4 + 1.3) * 0.5 + 0.5;
    armRFwd += sp * (0.28 + 0.20 * waveR);
    armROut += sp * (0.14 + 0.08 * Math.sin(nowS * 2.1));
    armRYaw -= sp * (0.12 + 0.16 * Math.sin(nowS * 1.8));
    foreRFlex += sp * (0.68 + 0.26 * Math.sin(nowS * 3.1 - 0.45));
    handRWave += sp * (0.34 * Math.sin(nowS * 4.4 - 0.8));

    armLFwd += sp * (0.14 + 0.14 * waveL);
    armLOut += sp * (0.06 + 0.06 * Math.cos(nowS * 1.6));
    armLYaw += sp * (0.10 * Math.cos(nowS * 1.9));
    foreLFlex += sp * (0.48 + 0.22 * Math.sin(nowS * 2.4 + 0.8));
    handLWave += sp * (0.24 * Math.cos(nowS * 3.8));
  } else if (isThink || actInfo.name === 'think') {
    const tk = actInfo.name === 'think' ? Math.max(0.75, actInfo.env) : 1.0;
    // Задумчивый жест: правая рука к подбородку, левая поддерживает под локоть
    armRFwd = 0.52 * tk + Math.sin(nowS * 0.85) * 0.03;
    armROut = -0.06 * tk;
    armRYaw = -0.34 * tk;
    foreRFlex = 1.42 * tk + Math.sin(nowS * 1.05 - 0.4) * 0.04;
    handRWave = 0.22;

    armLFwd = 0.26;
    armLOut = -0.04;
    armLYaw = -0.38;
    foreLFlex = 0.92;
    handLWave = -0.08;
  } else if (isListen) {
    // Внимательное слушание: корпус чуть вперёд, спокойные руки у поясницы
    armLFwd = 0.14 + breathArm * 0.3;
    armRFwd = 0.14 + breathArm * 0.3;
    armLYaw = -0.14;
    armRYaw = -0.14;
    foreLFlex = 0.48;
    foreRFlex = 0.48;
  } else if (isActing || isConfirm) {
    armLFwd = 0.28 + Math.sin(nowS * 2.0) * 0.07;
    armRFwd = 0.28 + Math.cos(nowS * 2.0) * 0.07;
    armLOut = 0.12;
    armROut = 0.12;
    foreLFlex = 0.72 + Math.sin(nowS * 2.2 - 0.3) * 0.10;
    foreRFlex = 0.72 + Math.cos(nowS * 2.2 - 0.3) * 0.10;
  } else if (wHappy > 0.25) {
    // Живая радостная асимметрия (левая рука у бедра/груди, правая приветливо согнута, а не просто «подняты палки»)
    armLFwd += wHappy * 0.14;
    armLOut += wHappy * 0.16;
    armLYaw -= wHappy * 0.18;
    foreLFlex += wHappy * 0.68;
    handLWave += wHappy * 0.20 * Math.sin(nowS * 3.4);

    armRFwd += wHappy * (0.28 + 0.08 * Math.sin(nowS * 3.0));
    armROut += wHappy * 0.24;
    armRYaw -= wHappy * 0.15;
    foreRFlex += wHappy * (0.86 + 0.12 * Math.sin(nowS * 3.0 - 0.4));
    handRWave += wHappy * 0.28 * Math.sin(nowS * 4.2);
  } else if (wCurious > 0.25) {
    // Любопытство: рука приподнята к лицу согнутым локтем, наклон головы
    armRFwd += wCurious * 0.36;
    armRYaw -= wCurious * 0.26;
    foreRFlex += wCurious * 0.98;
    handRWave += wCurious * 0.22;
    armLFwd += wCurious * 0.10;
    foreLFlex += wCurious * 0.35;
  } else if (wFocused > 0.25) {
    // Собранность: руки мягко сведены спереди
    armLFwd += wFocused * 0.20;
    armRFwd += wFocused * 0.20;
    armLYaw -= wFocused * 0.24;
    armRYaw -= wFocused * 0.24;
    foreLFlex += wFocused * 0.72;
    foreRFlex += wFocused * 0.72;
  } else if (wAlert > 0.25) {
    // Настороженность: локти согнуты, ладони наготове на уровне груди
    armLFwd += wAlert * 0.24;
    armRFwd += wAlert * 0.24;
    armLOut += wAlert * 0.18;
    armROut += wAlert * 0.18;
    foreLFlex += wAlert * 0.85;
    foreRFlex += wAlert * 0.85;
  }

  // Разовые яркие действия-анимации
  if (actInfo.env > 0.01) {
    const e = actInfo.env;
    if (actInfo.name === 'wave') {
      armRFwd = 0.48 * e;
      armROut = 1.08 * e;
      foreRFlex = (1.18 + 0.32 * Math.sin(nowS * 10.0)) * e;
      handRWave = Math.sin(nowS * 10.0 - 0.3) * 0.45 * e;
    } else if (actInfo.name === 'celebrate') {
      armLFwd = 0.36 * e;
      armRFwd = 0.36 * e;
      armLOut = 1.12 * e;
      armROut = 1.12 * e;
      foreLFlex = (0.72 + 0.22 * Math.sin(nowS * 8.5)) * e;
      foreRFlex = (0.72 + 0.22 * Math.cos(nowS * 8.5)) * e;
    } else if (actInfo.name === 'stretch') {
      armLFwd = 0.32 * e;
      armRFwd = 0.32 * e;
      armLOut = 0.92 * e;
      armROut = 0.92 * e;
      foreLFlex = 0.38;
      foreRFlex = 0.38;
    }
  }

  if (nodTap > 0.02) {
    armRFwd += nodTap * 0.22;
    armROut += nodTap * 0.14;
    foreRFlex += nodTap * 0.45;
  }

  const shLiftL = breathCycle * 0.024 + sp * 0.025 + wHappy * 0.035 + wAlert * 0.055;
  const shLiftR = breathCycle * 0.024 + sp * 0.032 + wHappy * 0.045 + wAlert * 0.055;
  if (bones.shoulderL) applyWorldPoseDelta(bones.shoulderL, 0, 0, shLiftL);
  if (bones.shoulderR) applyWorldPoseDelta(bones.shoulderR, 0, 0, -shLiftR);

  if (bones.armL) applyWorldPoseDelta(bones.armL, -armLFwd, armLYaw, armLOut);
  if (bones.foreL) applyWorldPoseDelta(bones.foreL, -foreLFlex, 0.10, -0.05);
  if (bones.handL) applyWorldPoseDelta(bones.handL, -handLWave * 0.35, handLWave * 0.55, handLWave);

  if (bones.armR) applyWorldPoseDelta(bones.armR, -armRFwd, -armRYaw, -armROut);
  if (bones.foreR) applyWorldPoseDelta(bones.foreR, -foreRFlex, -0.10, 0.05);
  if (bones.handR) applyWorldPoseDelta(bones.handR, -handRWave * 0.35, -handRWave * 0.55, -handRWave);

  // Шея, голова и челюсть
  const headPitch = swayX
    + (isThink ? -0.075 : (isListen ? 0.045 : 0.0))
    + wFocused * 0.05
    - wAlert * 0.065
    - (actInfo.name === 'stretch' ? actInfo.env * 0.12 : 0);
  const headYaw = swayY + (pointerActive ? state.lookX * 0.12 : 0.0);
  const headRoll = wCurious * 0.20
    + (isThink ? -0.07 + Math.sin(nowS * 0.77) * 0.024 : Math.sin(nowS * 0.59) * 0.032)
    + (wHappy * Math.sin(nowS * 2.5) * 0.06);

  if (bones.neck) {
    applyWorldPoseDelta(bones.neck, headPitch * 0.36, headYaw * 0.38, headRoll * 0.35);
  }
  if (bones.head) {
    applyWorldPoseDelta(bones.head, headPitch * 0.74, headYaw * 0.78, headRoll * 0.72);
  }
  if (bones.jaw) {
    applyWorldPoseDelta(bones.jaw, state.mouth * 0.30, 0, 0);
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

  // Плавное сглаживание весов эмоций
  const emoBlend = Math.min(1.0, dt * 8.5);
  for (const key of ['neutral', 'happy', 'curious', 'focused', 'alert']) {
    const target = state.emotion === key ? 1.0 : 0.0;
    state.emoWeights[key] += (target - state.emoWeights[key]) * emoBlend;
  }

  // Автономные живые микро-действия при долгом покое
  if (state.aiState === 'idle' && !state.speaking && nowS >= state.nextAutoActionAt && nowS >= state.actionUntil) {
    const pick = Math.abs(Math.sin(nowS * 1.7)) > 0.5 ? 'stretch' : 'nod';
    if (pick === 'nod') {
      state.nodImpulse = 0.85;
    } else {
      state.actionName = 'stretch';
      state.actionDuration = 2.4;
      state.actionUntil = nowS + 2.4;
    }
    state.nextAutoActionAt = nowS + 18.0 + Math.abs(Math.cos(nowS * 0.9)) * 12.0;
  }

  // Саккады и полноэкранное слежение за курсором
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
    state.lookX += (state.pointerX - state.lookX) * Math.min(1.0, dt * 10.5);
    state.lookY += (state.pointerY - state.lookY) * Math.min(1.0, dt * 10.5);
  }

  if (state.nodImpulse > 0.001) {
    state.nodImpulse = Math.max(0.0, state.nodImpulse - dt * 2.8);
  }
  if (state.petImpulse > 0.001) {
    state.petImpulse = Math.max(0.0, state.petImpulse - dt * 1.4);
  }
  state.beatLevel += (state.beatTarget - state.beatLevel) * Math.min(1.0, dt * 16.0);
  state.beatTarget = Math.max(0.0, state.beatTarget - dt * 2.5);
  if (state.sleeping) {
    state.blink = Math.max(state.blink, 0.90);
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

  // Многочастотный слоговый липсинк (открытие рта + ширина гласных)
  const syllableEnv = Math.max(
    0.10,
    0.58 + 0.28 * Math.sin(nowS * 14.5) + 0.18 * Math.sin(nowS * 23.1) + 0.14 * Math.cos(nowS * 8.9),
  );
  const targetMouth = state.speaking
    ? Math.max(0.14, Math.min(1.0, state.speakLevel * syllableEnv))
    : 0.0;
  state.mouth += (targetMouth - state.mouth) * Math.min(1.0, dt * 22.0);
  const targetWidth = state.speaking
    ? (0.48 + 0.45 * Math.sin(nowS * 11.2 + 0.7))
    : 0.5;
  state.mouthWidth += (targetWidth - state.mouthWidth) * Math.min(1.0, dt * 14.0);

  const breathCycle = Math.sin(nowS * (state.sleeping ? 0.95 : 1.65)) * 0.72 + Math.sin(nowS * 0.67) * 0.28;
  const beatDance = state.beatLevel > 0.03 ? state.beatLevel : 0.0;
  const beatBob = beatDance * Math.sin(nowS * 9.8) * 0.085;
  const beatRoll = beatDance * Math.sin(nowS * 4.9) * 0.075;
  const petTilt = state.petImpulse * Math.sin(nowS * 6.5) * 0.10;
  const sleepTilt = state.sleeping ? 0.14 : 0.0;
  const torsoTurnY = Math.sin(nowS * 0.47) * 0.032 + state.lookX * (pointerActive ? 0.065 : 0.020) + beatRoll * 0.6;
  const torsoTiltZ = Math.sin(nowS * 0.37) * 0.018 + beatRoll + petTilt * 0.4;

  const speakNod = state.speaking
    ? (Math.sin(nowS * 5.2) * 0.028 + Math.cos(nowS * 2.9) * 0.016) * state.speakLevel
    : (state.aiState === 'listening' ? Math.sin(nowS * 2.4) * 0.009 : 0.0);

  // ОСИ ПОВОРОТА:
  // swayY (yaw вокруг +Y): +lookX поворачивает лицо вправо к курсору
  // swayX (pitch вокруг +X): МИНУС от +lookY (курсор вверху => отрицательный rx => лицо поднимается ВВЕРХ!)
  const swayY = (Math.sin(nowS * 0.63) * 0.042 + Math.cos(nowS * 1.07) * 0.016)
    + state.lookX * (pointerActive ? 0.28 : 0.09) + beatRoll * 0.8;
  const swayX = (Math.sin(nowS * 1.03) * 0.016 + Math.cos(nowS * 0.49) * 0.008)
    - state.lookY * (pointerActive ? 0.22 : 0.06) + speakNod + nodAngle + beatBob + sleepTilt;

  const actInfo = activeActionEnvelope(nowS);

  // Синхронизированный со скоростью окна счётчик шага (`stridePx ≈ 115 px/шаг`)
  if (state.moveSpeed > 0.04) {
    const pxSpeed = Math.max(40.0, Number(state.movePxPerSec) || 68.0);
    state.walkCycle += dt * (pxSpeed / 115.0) * Math.PI * 2.0;
  }

  if (builtinRig && builtinRig.isNoahSphere) {
    stepBuiltinNoahSphereRig(nowS, pointerActive, swayX, swayY, actInfo);
  } else if (builtinRig && builtinRig.isAria) {
    stepBuiltinAriaRig(nowS, pointerActive, swayX, swayY, actInfo);
  } else if (builtinRig && builtinRig.isAnime) {
    stepHumanoidBones(builtinRig.bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo);
    stepAnimeSprings(builtinRig, nowS, Math.min(1.0, state.moveSpeed), state.walkCycle);
    updateExpressiveFace(
      builtinRig.face,
      nowS,
      state.lookX,
      state.lookY,
      state.blink,
      state.mouth,
      state.mouthWidth,
      state.emoWeights,
    );
    const moveYaw = state.moveSpeed > 0.05 ? THREE.MathUtils.clamp(state.moveVx * 0.45, -0.52, 0.52) : 0.0;
    activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + moveYaw;
    activeRoot.rotation.x = state.orbitPitch * 0.45;
  } else if (currentVrm) {
    const em = currentVrm.expressionManager;
    if (em) {
      em.setValue('blink', state.blink);
      const vAa = state.mouth * Math.max(0.2, 1.0 - Math.abs(state.mouthWidth - 0.5) * 1.1);
      const vIh = state.speaking ? state.mouth * Math.max(0.0, (state.mouthWidth - 0.45) * 1.3) : 0.0;
      const vOu = state.speaking ? state.mouth * Math.max(0.0, (0.55 - state.mouthWidth) * 1.3) : 0.0;
      em.setValue('aa', vAa);
      em.setValue('ih', vIh);
      em.setValue('ou', vOu);
      em.setValue('oh', state.mouth * 0.42);
      em.setValue('ee', vIh * 0.55);
      em.setValue('happy', (state.emoWeights.happy || 0) * (EMOTION_MAP.happy.happy || 0.88));
      em.setValue('surprised', Math.max(
        (state.emoWeights.curious || 0) * 0.44,
        (state.emoWeights.alert || 0) * 0.72,
      ));
      em.setValue('relaxed', (state.emoWeights.focused || 0) * 0.42);
      em.setValue('angry', 0.0);
      em.setValue('sad', 0.0);
    }
    if (vrmLookTarget && currentVrm.lookAt) {
      vrmLookTarget.position.set(
        THREE.MathUtils.clamp(state.lookX * 0.95, -1.2, 1.2),
        1.44 + THREE.MathUtils.clamp(-state.lookY * 0.65, -0.7, 0.7),
        1.8,
      );
    }
    if (vrmRig && vrmRig.hasBones) {
      stepHumanoidBones(vrmRig.bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo);
    }
    if (activeRoot) {
      const moveYaw = state.moveSpeed > 0.05 ? THREE.MathUtils.clamp(state.moveVx * 0.55, -0.65, 0.65) : 0.0;
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + moveYaw;
      activeRoot.rotation.x = state.orbitPitch * 0.45;
    }
    currentVrm.update(dt);
  } else if (activeRoot) {
    if (mixer) {
      mixer.update(dt);
      if (glbRig && glbRig.bones) {
        if (glbRig.bones.neck) {
          applyWorldPoseDelta(glbRig.bones.neck, swayX * 0.25, swayY * 0.28, 0);
        }
        if (glbRig.bones.head) {
          applyWorldPoseDelta(glbRig.bones.head, swayX * 0.55, swayY * 0.72, 0);
        }
        if (glbRig.bones.jaw) {
          applyWorldPoseDelta(glbRig.bones.jaw, state.mouth * 0.30, 0, 0);
        }
      }
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw;
      activeRoot.rotation.x = THREE.MathUtils.clamp(state.orbitPitch * 0.35, -0.14, 0.14);
    } else if (glbRig && glbRig.hasBones) {
      stepHumanoidBones(glbRig.bones, nowS, pointerActive, breathCycle, swayX, swayY, torsoTurnY, torsoTiltZ, actInfo);
      const moveYaw = state.moveSpeed > 0.05 ? THREE.MathUtils.clamp(state.moveVx * 0.55, -0.65, 0.65) : 0.0;
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + moveYaw;
      activeRoot.rotation.x = THREE.MathUtils.clamp(state.orbitPitch * 0.38, -0.16, 0.16);
    } else {
      const bx = glbRig ? (glbRig.baseX || 0) : 0;
      const by = glbRig ? (glbRig.baseY || 0) : 0;
      const brotY = glbRig ? (glbRig.baseRotY || 0) : 0;
      activeRoot.position.x = bx + Math.sin(nowS * 0.41) * 0.008;
      activeRoot.position.y = by + Math.sin(nowS * 1.45) * 0.004;
      activeRoot.rotation.y = brotY + swayY * 0.72 + torsoTurnY * 0.55 + state.orbitYaw;
      activeRoot.rotation.x = THREE.MathUtils.clamp(swayX * 0.32 + state.orbitPitch * 0.32, -0.14, 0.14);
      activeRoot.rotation.z = torsoTiltZ * 0.65;
    }

    if (glbRig && glbRig.morphTargets.length) {
      const smileVal = (state.emoWeights.happy || 0) * 0.85;
      const surpVal = Math.max((state.emoWeights.alert || 0) * 0.75, (state.emoWeights.curious || 0) * 0.40);
      const browVal = (state.emoWeights.focused || 0) * 0.65;
      for (const mt of glbRig.morphTargets) {
        for (const i of mt.mouthIdx) mt.influences[i] = state.mouth;
        for (const i of mt.blinkIdx) mt.influences[i] = state.blink;
        for (const i of mt.smileIdx) mt.influences[i] = smileVal;
        for (const i of (mt.surpriseIdx || [])) mt.influences[i] = surpVal;
        for (const i of (mt.browIdx || [])) mt.influences[i] = browVal;
      }
    }
  }
}

let prevTime = performance.now();
let smoothDt = 0.016;
function animate(nowMs) {
  if (state.paused) return;
  requestAnimationFrame(animate);
  if (!state.webgl || !renderer) return;
  const rawDt = Math.min(0.05, Math.max(0.002, (nowMs - prevTime) / 1000));
  prevTime = nowMs;
  smoothDt = smoothDt * 0.65 + rawDt * 0.35;

  stepLiveness(nowMs / 1000, smoothDt);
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
  if (state.mode !== 'builtin' && activeRoot) {
    fitCameraToObject(activeRoot);
  }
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
    applyAccentColor();
  },
  setSpeaking(speaking, level = 0.65) {
    state.speaking = Boolean(speaking);
    state.speakLevel = state.speaking ? Math.max(0.18, Math.min(1.0, Number(level) || 0.68)) : 0.0;
  },
  setBeat(level = 0.0) {
    state.beatTarget = Math.max(0.0, Math.min(1.0, Number(level) || 0.0));
  },
  triggerPet() {
    state.petImpulse = 1.0;
    state.emotion = 'happy';
    state.sleeping = false;
    applyAccentColor();
  },
  setSleeping(sleeping = false) {
    state.sleeping = Boolean(sleeping);
    if (!state.sleeping && state.blink > 0.8) {
      state.blink = 0.0;
    }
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
  },
  triggerNod() {
    state.nodImpulse = 1.0;
  },
  triggerAction(name, duration = 2.0) {
    const act = String(name || 'wave').trim().toLowerCase();
    if (act === 'nod') {
      state.nodImpulse = 1.0;
      return;
    }
    state.actionName = act;
    state.actionDuration = Math.max(0.6, Math.min(6.0, Number(duration) || 2.0));
    state.actionUntil = performance.now() / 1000 + state.actionDuration;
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
    buildBuiltinSphere(state.style);
    applyAccentColor();
    return { ok: true, mode: 'builtin', style: state.style };
  },
  getStats() {
    const bonesMap = (builtinRig && builtinRig.bones)
      || (glbRig && glbRig.bones)
      || (vrmRig && vrmRig.bones)
      || {};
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
      beatLevel: Number(state.beatLevel.toFixed(3)),
      sleeping: state.sleeping,
      mouth: Number(state.mouth.toFixed(3)),
      fps: state.fps,
      triangles: state.triangles,
      bonesCount: Object.keys(bonesMap).length,
      hasBones: Boolean(
        (builtinRig && (builtinRig.isSphere || (builtinRig.bones && Object.keys(builtinRig.bones).length > 0)))
        || (glbRig && glbRig.hasBones)
        || (vrmRig && vrmRig.hasBones),
      ),
      autoRigged: Boolean(glbRig && glbRig.autoRigged),
      moving: state.moveSpeed > 0.05,
      action: state.actionName,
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
    buildBuiltinSphere(initStyle);
    applyAccentColor();
  }
  requestAnimationFrame(animate);
}
