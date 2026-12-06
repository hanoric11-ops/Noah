import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const STATE_HEX = {
  idle: 0x9b6bff,
  listening: 0x06b6d4,
  thinking: 0x3b82f6,
  acting: 0x10b981,
  waiting_confirm: 0xf59e0b,
  error: 0xef4444,
};

const EMOTION_MAP = {
  neutral: {},
  happy: { happy: 0.85 },
  curious: { surprised: 0.45 },
  focused: { relaxed: 0.35 },
  alert: { surprised: 0.72 },
};

const canvas = document.getElementById('stage');
const state = {
  ready: false,
  webgl: false,
  error: '',
  mode: 'builtin',        // builtin | vrm | glb
  style: 'android',
  aiState: 'idle',
  emotion: 'neutral',
  speaking: false,
  speakLevel: 0.0,
  mouth: 0.0,
  blink: 0.0,
  nextBlinkAt: 2.2,
  lookX: 0.0,
  lookY: 0.0,
  nextSaccadeAt: 1.4,
  frameCount: 0,
  fps: 0,
  lastFpsTs: performance.now(),
  triangles: 0,
};

let renderer = null;
let scene = null;
let camera = null;
let activeRoot = null;
let currentVrm = null;
let mixer = null;
let builtinRig = null;
let glbRig = null;
let rimLight = null;
let keyLight = null;
let vrmArmsRelaxed = false;
const proceduralTextures = [];

function initThree() {
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: true,
      powerPreference: 'high-performance',
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth || 200, window.innerHeight || 200, false);
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;

    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(
      26,
      Math.max(1, window.innerWidth) / Math.max(1, window.innerHeight),
      0.08,
      50,
    );
    camera.position.set(0, 1.35, 1.06);
    camera.lookAt(0, 1.30, 0);

    const hemi = new THREE.HemisphereLight(0xeef2ff, 0x161428, 1.25);
    scene.add(hemi);

    keyLight = new THREE.DirectionalLight(0xfff7ed, 1.85);
    keyLight.position.set(1.1, 2.0, 2.2);
    scene.add(keyLight);

    const fill = new THREE.DirectionalLight(0x93c5fd, 0.72);
    fill.position.set(-1.6, 1.3, 1.2);
    scene.add(fill);

    rimLight = new THREE.PointLight(STATE_HEX.idle, 1.6, 5.0);
    rimLight.position.set(0, 1.55, -0.75);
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
    g.addColorStop(0.0, '#f7dfd5');
    g.addColorStop(0.55, '#efd1c4');
    g.addColorStop(1.0, '#e3bfb0');
  } else {
    g.addColorStop(0.0, '#eaeff5');
    g.addColorStop(0.55, '#dce4ee');
    g.addColorStop(1.0, '#cdd7e5');
  }
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 256, 256);

  // Мягкий естественный румянец / микротекстура кожи
  const cheek = ctx.createRadialGradient(128, 145, 6, 128, 145, 75);
  cheek.addColorStop(0.0, femalePreset ? 'rgba(235, 132, 130, 0.16)' : 'rgba(148, 163, 184, 0.10)');
  cheek.addColorStop(1.0, 'rgba(0,0,0,0)');
  ctx.fillStyle = cheek;
  ctx.fillRect(0, 0, 256, 256);

  for (let i = 0; i < 900; i += 1) {
    const x = (Math.sin(i * 12.9898) * 43758.5453) % 1;
    const y = (Math.sin(i * 78.233) * 19341.123) % 1;
    ctx.fillStyle = (i % 2 === 0) ? 'rgba(255,255,255,0.03)' : 'rgba(15,23,42,0.025)';
    ctx.fillRect(Math.abs(x) * 256, Math.abs(y) * 256, 2, 2);
  }
  const map = new THREE.CanvasTexture(c);
  map.colorSpace = THREE.SRGBColorSpace;
  proceduralTextures.push(map);
  return map;
}

function makeIrisTexture(hexColor) {
  const c = document.createElement('canvas');
  c.width = 128;
  c.height = 128;
  const ctx = c.getContext('2d');
  const cx = 64;
  const cy = 64;

  ctx.fillStyle = '#f8fafc';
  ctx.fillRect(0, 0, 128, 128);

  const col = new THREE.Color(hexColor);
  const r = Math.round(col.r * 255);
  const g = Math.round(col.g * 255);
  const b = Math.round(col.b * 255);

  // Лимб и градиент радужки
  const grad = ctx.createRadialGradient(cx, cy, 10, cx, cy, 46);
  grad.addColorStop(0.0, `rgb(${Math.min(255, r + 55)},${Math.min(255, g + 55)},${Math.min(255, b + 55)})`);
  grad.addColorStop(0.65, `rgb(${r},${g},${b})`);
  grad.addColorStop(0.92, `rgb(${Math.max(0, r - 80)},${Math.max(0, g - 80)},${Math.max(0, b - 80)})`);
  grad.addColorStop(1.0, '#0f172a');
  ctx.beginPath();
  ctx.arc(cx, cy, 46, 0, Math.PI * 2);
  ctx.fillStyle = grad;
  ctx.fill();

  // Волокна радужки
  ctx.strokeStyle = 'rgba(255,255,255,0.22)';
  ctx.lineWidth = 1.2;
  for (let i = 0; i < 28; i += 1) {
    const ang = (i / 28) * Math.PI * 2;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(ang) * 14, cy + Math.sin(ang) * 14);
    ctx.lineTo(cx + Math.cos(ang) * 42, cy + Math.sin(ang) * 42);
    ctx.stroke();
  }

  // Зрачок и блик
  ctx.beginPath();
  ctx.arc(cx, cy, 18, 0, Math.PI * 2);
  ctx.fillStyle = '#090d16';
  ctx.fill();

  ctx.beginPath();
  ctx.arc(cx - 10, cy - 10, 5.5, 0, Math.PI * 2);
  ctx.fillStyle = 'rgba(255,255,255,0.88)';
  ctx.fill();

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
  tex.repeat.set(3, 3);
  tex.colorSpace = THREE.SRGBColorSpace;
  proceduralTextures.push(tex);
  return tex;
}

function disposeObject(obj) {
  if (!obj) return;
  obj.traverse((child) => {
    if (child.geometry) {
      child.geometry.dispose();
    }
    if (child.material) {
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      for (const m of mats) {
        if (m && typeof m.dispose === 'function') m.dispose();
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
  const fabricMap = makeFabricTexture(
    femalePreset ? '#27203d' : '#1b2234',
    femalePreset ? 'rgba(139, 92, 246, 0.14)' : 'rgba(56, 189, 248, 0.12)',
  );

  const shellMat = new THREE.MeshPhysicalMaterial({
    map: fabricMap,
    color: femalePreset ? 0x352c52 : 0x242e44,
    roughness: femalePreset ? 0.52 : 0.36,
    metalness: femalePreset ? 0.18 : 0.48,
    clearcoat: femalePreset ? 0.15 : 0.35,
    clearcoatRoughness: 0.4,
  });
  const trimMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x5b4b8a : 0x334155,
    roughness: 0.32,
    metalness: 0.65,
  });
  const glowMat = new THREE.MeshBasicMaterial({
    color: STATE_HEX[state.aiState] || STATE_HEX.idle,
  });
  const skinMat = new THREE.MeshPhysicalMaterial({
    map: skinMap,
    roughness: femalePreset ? 0.48 : 0.42,
    metalness: femalePreset ? 0.02 : 0.08,
    clearcoat: 0.12,
    clearcoatRoughness: 0.65,
  });

  // Торс / грудная клетка и воротник
  const chestGroup = new THREE.Group();
  bodyGroup.add(chestGroup);

  const torso = new THREE.Mesh(
    new THREE.CylinderGeometry(femalePreset ? 0.145 : 0.185, femalePreset ? 0.125 : 0.15, 0.36, 32),
    shellMat,
  );
  torso.position.set(0, 0.98, 0);
  torso.scale.set(1.08, 1.0, 0.72);
  chestGroup.add(torso);

  // Плечи и верхние части рук в естественной стойке
  const shoulderGeo = new THREE.SphereGeometry(femalePreset ? 0.056 : 0.068, 20, 16);
  const armGeo = new THREE.CapsuleGeometry(femalePreset ? 0.042 : 0.052, 0.24, 8, 16);

  const armPivotL = new THREE.Group();
  armPivotL.position.set(femalePreset ? -0.175 : -0.215, 1.11, 0);
  const shL = new THREE.Mesh(shoulderGeo, shellMat);
  const armL = new THREE.Mesh(armGeo, shellMat);
  armL.position.set(-0.012, -0.16, 0.01);
  armL.rotation.z = 0.06;
  armPivotL.add(shL, armL);

  const armPivotR = new THREE.Group();
  armPivotR.position.set(femalePreset ? 0.175 : 0.215, 1.11, 0);
  const shR = new THREE.Mesh(shoulderGeo, shellMat);
  const armR = new THREE.Mesh(armGeo, shellMat);
  armR.position.set(0.012, -0.16, 0.01);
  armR.rotation.z = -0.06;
  armPivotR.add(shR, armR);
  chestGroup.add(armPivotL, armPivotR);

  // Нагрудная светящаяся полоса / эмблема (деликатная)
  const chestCore = new THREE.Mesh(new THREE.RingGeometry(0.020, 0.030, 28), glowMat);
  chestCore.position.set(0, 1.04, femalePreset ? 0.112 : 0.138);
  chestGroup.add(chestCore);

  // Воротник и ключицы
  const collar = new THREE.Mesh(new THREE.TorusGeometry(0.092, 0.016, 12, 32), trimMat);
  collar.rotation.x = Math.PI / 2 + 0.12;
  collar.position.set(0, 1.145, 0.006);
  chestGroup.add(collar);

  // Шея с мягким переходом
  const neck = new THREE.Mesh(
    new THREE.CylinderGeometry(femalePreset ? 0.046 : 0.055, femalePreset ? 0.054 : 0.064, 0.12, 24),
    skinMat,
  );
  neck.position.set(0, 1.195, -0.005);
  chestGroup.add(neck);

  // Голова (пропорциональный скульптурный овал + челюсть + уши + нос + веки + губы)
  const head = new THREE.Group();
  head.position.set(0, 1.355, 0);
  bodyGroup.add(head);

  const cranium = new THREE.Mesh(
    new THREE.SphereGeometry(femalePreset ? 0.145 : 0.152, 36, 28),
    skinMat,
  );
  cranium.scale.set(0.86, 1.06, 0.94);
  head.add(cranium);

  // Скульптурный подбородок / нижняя челюсть
  const jawGroup = new THREE.Group();
  jawGroup.position.set(0, -0.045, 0.028);
  head.add(jawGroup);
  const chin = new THREE.Mesh(
    new THREE.SphereGeometry(femalePreset ? 0.072 : 0.080, 24, 20),
    skinMat,
  );
  chin.scale.set(0.95, 0.88, 1.05);
  chin.position.set(0, -0.035, 0.036);
  jawGroup.add(chin);

  // Аккуратные уши
  const earGeo = new THREE.SphereGeometry(0.026, 14, 14);
  const earL = new THREE.Mesh(earGeo, skinMat);
  earL.scale.set(0.45, 1.25, 0.72);
  earL.position.set(-0.126, -0.005, -0.01);
  const earR = new THREE.Mesh(earGeo, skinMat);
  earR.scale.set(0.45, 1.25, 0.72);
  earR.position.set(0.126, -0.005, -0.01);
  head.add(earL, earR);

  // Аккуратный нос
  const nose = new THREE.Mesh(
    new THREE.ConeGeometry(femalePreset ? 0.015 : 0.018, 0.042, 14),
    skinMat,
  );
  nose.rotation.x = 0.35;
  nose.position.set(0, -0.012, 0.138);
  head.add(nose);

  // Причёска / аккуратная шапочка волос или корпус CyberLife
  const hairMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x3b2a66 : 0x1e293b,
    roughness: femalePreset ? 0.55 : 0.34,
    metalness: femalePreset ? 0.14 : 0.42,
  });
  const cap = new THREE.Mesh(
    new THREE.SphereGeometry(femalePreset ? 0.154 : 0.158, 36, 22, 0, Math.PI * 2, 0, Math.PI * 0.58),
    hairMat,
  );
  cap.scale.set(0.88, 1.05, 0.96);
  cap.position.set(0, 0.016, -0.008);
  cap.rotation.x = -0.22;
  head.add(cap);

  if (femalePreset) {
    const strandGeo = new THREE.CapsuleGeometry(0.038, 0.21, 8, 14);
    const leftHair = new THREE.Mesh(strandGeo, hairMat);
    leftHair.position.set(-0.128, -0.05, -0.02);
    leftHair.rotation.z = 0.12;
    const rightHair = new THREE.Mesh(strandGeo, hairMat);
    rightHair.position.set(0.128, -0.05, -0.02);
    rightHair.rotation.z = -0.12;
    const backHair = new THREE.Mesh(new THREE.SphereGeometry(0.145, 24, 18), hairMat);
    backHair.scale.set(0.9, 1.25, 0.68);
    backHair.position.set(0, -0.04, -0.055);
    head.add(leftHair, rightHair, backHair);
  } else {
    // Деликатный висковый LED-индикатор RK900 (плотно на виске, без кольца над головой)
    const templeLed = new THREE.Mesh(new THREE.TorusGeometry(0.016, 0.0035, 8, 24), glowMat);
    templeLed.position.set(0.126, 0.025, 0.045);
    templeLed.rotation.y = Math.PI / 2 - 0.25;
    head.add(templeLed);
  }

  // Глаза с радужкой + веки для естественного моргания
  const irisHex = femalePreset ? 0x8b5cf6 : 0x0ea5e9;
  const irisMap = makeIrisTexture(irisHex);
  const eyeMat = new THREE.MeshStandardMaterial({
    map: irisMap,
    roughness: 0.14,
    metalness: 0.05,
  });
  const lidMat = skinMat;
  const browMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x2e1f4d : 0x1e293b,
    roughness: 0.65,
  });

  const makeEye = (xOffset) => {
    const grp = new THREE.Group();
    grp.position.set(xOffset, 0.016, 0.122);
    const eyeball = new THREE.Mesh(new THREE.SphereGeometry(0.021, 20, 20), eyeMat);
    eyeball.rotation.y = -Math.PI / 2;
    const topLid = new THREE.Mesh(
      new THREE.SphereGeometry(0.0228, 18, 12, 0, Math.PI * 2, 0, Math.PI * 0.52),
      lidMat,
    );
    topLid.rotation.x = -0.95; // приоткрыто
    const botLid = new THREE.Mesh(
      new THREE.SphereGeometry(0.0224, 18, 10, 0, Math.PI * 2, Math.PI * 0.52, Math.PI * 0.45),
      lidMat,
    );
    botLid.rotation.x = 0.22;
    grp.add(eyeball, topLid, botLid);
    head.add(grp);

    const brow = new THREE.Mesh(new THREE.CapsuleGeometry(0.0042, 0.036, 4, 10), browMat);
    brow.rotation.z = Math.PI / 2;
    brow.position.set(xOffset, 0.048, 0.126);
    head.add(brow);
    return { grp, eyeball, topLid, brow };
  };

  const eyeL = makeEye(-0.047);
  const eyeR = makeEye(0.047);

  // Реалистичные губы (верхняя/нижняя)
  const lipMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0xb95f75 : 0x94797d,
    roughness: 0.42,
    metalness: 0.04,
  });
  const lipTop = new THREE.Mesh(new THREE.CapsuleGeometry(0.005, 0.032, 6, 12), lipMat);
  lipTop.rotation.z = Math.PI / 2;
  lipTop.position.set(0, -0.059, 0.126);
  head.add(lipTop);

  const lipBot = new THREE.Mesh(new THREE.CapsuleGeometry(0.0052, 0.028, 6, 12), lipMat);
  lipBot.rotation.z = Math.PI / 2;
  lipBot.position.set(0, -0.023, 0.095);
  jawGroup.add(lipBot);

  activeRoot = root;
  scene.add(root);
  camera.position.set(0, 1.34, 1.06);
  camera.lookAt(0, 1.29, 0);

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
    eyeL,
    eyeR,
    lipTop,
    lipBot,
    femalePreset,
  };
  updateTriangleCount();
}

function bindGlbSkeleton(root) {
  const bones = {};
  const morphTargets = [];

  const matchBone = (name) => {
    const n = String(name || '').toLowerCase().replace(/^mixamorig[:_]?/, '');
    if (/^(head|headtop)$/.test(n) || (n.includes('head') && !n.includes('end'))) return 'head';
    if (n.includes('neck')) return 'neck';
    if (/^spine2|upperchest|chest/.test(n)) return 'chest';
    if (/^spine1|^spine$/.test(n)) return 'spine';
    if (n.includes('jaw')) return 'jaw';
    if ((n.includes('left') || n.endsWith('_l') || n.endsWith('.l')) && (n.includes('upperarm') || n === 'leftarm' || n.includes('arm_l'))) return 'armL';
    if ((n.includes('right') || n.endsWith('_r') || n.endsWith('.r')) && (n.includes('upperarm') || n === 'rightarm' || n.includes('arm_r'))) return 'armR';
    if ((n.includes('left') || n.endsWith('_l') || n.endsWith('.l')) && n.includes('forearm')) return 'foreL';
    if ((n.includes('right') || n.endsWith('_r') || n.endsWith('.r')) && n.includes('forearm')) return 'foreR';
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

  // Если у GLB-модели есть кости рук и нет проигрываемой анимации — мягко опустим из T-pose
  if (!mixer) {
    if (bones.armL && Math.abs(bones.armL.baseRotZ) < 0.25) {
      bones.armL.baseRotZ += 1.05;
      bones.armL.node.rotation.z = bones.armL.baseRotZ;
    }
    if (bones.armR && Math.abs(bones.armR.baseRotZ) < 0.25) {
      bones.armR.baseRotZ -= 1.05;
      bones.armR.node.rotation.z = bones.armR.baseRotZ;
    }
    if (bones.foreL) {
      bones.foreL.baseRotZ += 0.14;
      bones.foreL.node.rotation.z = bones.foreL.baseRotZ;
    }
    if (bones.foreR) {
      bones.foreR.baseRotZ -= 0.14;
      bones.foreR.node.rotation.z = bones.foreR.baseRotZ;
    }
  }

  return {
    bones,
    morphTargets,
    hasBones: Object.keys(bones).length > 0,
    baseY: root.position.y,
  };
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

function fitCameraToObject(obj) {
  const box = new THREE.Box3().setFromObject(obj);
  if (box.isEmpty()) return;
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  // Если полноразмерная фигура (>1.0 м) — фокусируемся на портрете (голова и плечи)
  const h = Math.max(0.2, size.y);
  const targetY = h > 1.0 ? box.min.y + h * 0.80 : center.y;
  const radius = h > 1.0 ? h * 0.30 : Math.max(size.x, size.y, size.z) * 0.68;
  const dist = Math.max(0.58, radius / Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)) * 1.15);
  camera.position.set(center.x, targetY + 0.02, center.z + dist);
  camera.lookAt(center.x, targetY, center.z);
}

async function loadExternalModel(url, kindHint = 'auto') {
  if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  try {
    const gltf = await loader.loadAsync(url);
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
    } else {
      activeRoot = gltf.scene;
      state.mode = kindHint === 'vrm' ? 'glb' : 'glb';
      if (gltf.animations && gltf.animations.length > 0) {
        mixer = new THREE.AnimationMixer(activeRoot);
        const clip = gltf.animations[0];
        mixer.clipAction(clip).play();
      }
      glbRig = bindGlbSkeleton(activeRoot);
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
  if (builtinRig) builtinRig.glowMat.color.setHex(hex);
}

function stepLiveness(nowS, dt) {
  // Моргание каждые 2.8–4.8 с
  if (nowS >= state.nextBlinkAt) {
    const ph = nowS - state.nextBlinkAt;
    if (ph < 0.14) {
      state.blink = Math.sin((ph / 0.14) * Math.PI);
    } else {
      state.blink = 0.0;
      state.nextBlinkAt = nowS + 2.8 + (Math.sin(nowS * 3.17) + 1.0) * 0.9;
    }
  } else {
    state.blink = Math.max(0.0, state.blink - dt * 10);
  }

  // Саккады взгляда
  if (nowS >= state.nextSaccadeAt) {
    state.lookX = Math.sin(nowS * 2.13) * 0.35;
    state.lookY = Math.cos(nowS * 1.71) * 0.20;
    state.nextSaccadeAt = nowS + 1.2 + (Math.cos(nowS * 1.37) + 1.0) * 0.8;
  }

  // Липсинк
  const targetMouth = state.speaking
    ? Math.max(0.16, Math.min(1.0, state.speakLevel * (0.62 + 0.38 * Math.sin(nowS * 18.0))))
    : 0.0;
  state.mouth += (targetMouth - state.mouth) * Math.min(1.0, dt * 18.0);

  const breath = Math.sin(nowS * 1.9) * 0.006;
  const speakNod = state.speaking ? Math.sin(nowS * 5.8) * 0.025 * state.speakLevel : 0.0;
  const swayY = Math.sin(nowS * 0.72) * 0.042 + state.lookX * 0.065;
  const swayX = Math.sin(nowS * 1.15) * 0.018 + state.lookY * 0.04 + speakNod;

  if (builtinRig) {
    builtinRig.bodyGroup.position.y = breath;
    builtinRig.chestGroup.scale.set(1.0 + Math.sin(nowS * 1.9) * 0.008, 1.0, 1.0 + Math.sin(nowS * 1.9) * 0.012);
    builtinRig.armPivotL.rotation.z = Math.sin(nowS * 1.9) * 0.02;
    builtinRig.armPivotR.rotation.z = -Math.sin(nowS * 1.9) * 0.02;

    builtinRig.head.rotation.y = swayY;
    builtinRig.head.rotation.x = swayX + (state.aiState === 'thinking' ? -0.05 : 0.0);
    builtinRig.head.rotation.z = state.emotion === 'curious' ? 0.08 : Math.sin(nowS * 0.65) * 0.02;

    // Веки и взгляд
    const lidRot = -0.95 + state.blink * 0.92;
    builtinRig.eyeL.topLid.rotation.x = lidRot;
    builtinRig.eyeR.topLid.rotation.x = lidRot;
    builtinRig.eyeL.eyeball.rotation.y = -Math.PI / 2 - state.lookX * 0.14;
    builtinRig.eyeR.eyeball.rotation.y = -Math.PI / 2 - state.lookX * 0.14;
    builtinRig.eyeL.eyeball.rotation.x = state.lookY * 0.10;
    builtinRig.eyeR.eyeball.rotation.x = state.lookY * 0.10;

    // Брови реагируют на эмоции
    const browLift = state.emotion === 'curious' ? 0.007 : (state.emotion === 'happy' ? 0.004 : 0.0);
    builtinRig.eyeL.brow.position.y = 0.048 + browLift;
    builtinRig.eyeR.brow.position.y = 0.048 + browLift;

    // Челюсть и губы при речи
    builtinRig.jawGroup.rotation.x = state.mouth * 0.22;
    builtinRig.jawGroup.position.y = -0.045 - state.mouth * 0.008;
    const smileY = state.emotion === 'happy' ? 0.0035 : 0.0;
    builtinRig.lipTop.position.y = -0.059 + smileY;
  } else if (currentVrm) {
    const em = currentVrm.expressionManager;
    if (em) {
      em.setValue('blink', state.blink);
      em.setValue('aa', state.mouth);
      em.setValue('ou', state.mouth * 0.30);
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
        headBone.rotation.z = state.emotion === 'curious' ? 0.08 : 0.0;
      }
      const spineBone = hum.getNormalizedBoneNode('spine');
      if (spineBone) {
        spineBone.rotation.x = Math.sin(nowS * 1.9) * 0.015;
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
        b.head.node.rotation.z = b.head.baseRotZ + (state.emotion === 'curious' ? 0.08 : Math.sin(nowS * 0.65) * 0.02);
      }
      if (b.neck) {
        b.neck.node.rotation.y = b.neck.baseRotY + swayY * 0.35;
      }
      if (b.spine) {
        b.spine.node.rotation.x = b.spine.baseRotX + Math.sin(nowS * 1.9) * 0.015;
      }
      if (b.chest) {
        b.chest.node.rotation.x = b.chest.baseRotX + Math.sin(nowS * 1.9) * 0.012;
      }
      if (b.armL) {
        b.armL.node.rotation.z = b.armL.baseRotZ + Math.sin(nowS * 1.9) * 0.018;
      }
      if (b.armR) {
        b.armR.node.rotation.z = b.armR.baseRotZ - Math.sin(nowS * 1.9) * 0.018;
      }
      if (b.jaw) {
        b.jaw.node.rotation.x = b.jaw.baseRotX + state.mouth * 0.20;
      }
    } else if (!mixer) {
      activeRoot.position.y = (glbRig ? glbRig.baseY : 0) + breath * 0.6;
    }
    if (glbRig && glbRig.morphTargets.length) {
      const smileVal = state.emotion === 'happy' ? 0.75 : 0.0;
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
  async setStyle(style, modelUrl = '') {
    state.style = String(style || 'android');
    if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
    if (modelUrl) {
      return await loadExternalModel(modelUrl, style.endsWith('.vrm') || modelUrl.endsWith('.vrm') ? 'vrm' : 'glb');
    }
    buildBuiltinAndroid(state.style === 'aria-3d');
    return { ok: true, mode: 'builtin', style: state.style };
  },
  getStats() {
    return {
      ready: state.ready,
      webgl: state.webgl,
      error: state.error,
      mode: state.mode,
      style: state.style,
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
  if (initModel) {
    loadExternalModel(initModel).then(() => applyAccentColor());
  } else {
    buildBuiltinAndroid(initStyle === 'aria-3d');
    applyAccentColor();
  }
  requestAnimationFrame(animate);
}
