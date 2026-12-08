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
  android: '/builtin-models/robot-expressive.glb',
  'aria-3d': '/builtin-models/aria-vrm1.vrm',
  'anime-girl': '/builtin-models/sample-a.vrm',
  'anime-boy': '/builtin-models/sample-c.vrm',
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
let clipCtrl = null;
let glbRig = null;
let vrmRig = null;
let fallbackRig = null;
let vrmLookTarget = null;
let groundShadow = null;
let rimLight = null;
let keyLight = null;
let fillLight = null;
let loadNonce = 0;
let loadedModelUrl = '';
let pendingModelUrl = '';
let pendingLoadPromise = null;
let lastRenderStepMs = performance.now();
const proceduralTextures = [];

const _tmpQ1 = new THREE.Quaternion();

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
    const maxDpr = (window.innerWidth || 200) <= 280 ? 1.5 : 2.0;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, maxDpr));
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
    camera.position.set(0, 1.44, 2.25);
    camera.lookAt(0, 1.44, 0);

    const hemi = new THREE.HemisphereLight(0xf8fafc, 0x1e293b, 1.50);
    scene.add(hemi);

    keyLight = new THREE.DirectionalLight(0xfff8f0, 2.05);
    keyLight.position.set(1.25, 2.15, 2.35);
    scene.add(keyLight);

    fillLight = new THREE.DirectionalLight(0xbae6fd, 0.96);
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

function clearModel() {
  loadedModelUrl = '';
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
  fallbackRig = null;
  if (vrmLookTarget && scene) {
    try { scene.remove(vrmLookTarget); } catch (_e) {}
  }
  vrmLookTarget = null;
  if (scene && Array.isArray(scene.children)) {
    for (let i = scene.children.length - 1; i >= 0; i -= 1) {
      const ch = scene.children[i];
      if (!ch || ch.isLight || ch.isCamera) continue;
      scene.remove(ch);
      disposeObject(ch);
    }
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
        if (/(mouthopen|jawopen|jaw_open|viseme_aa|mth_a|^aa$|^oh$|^ah$)/.test(kl)) entry.mouthIdx.push(idx);
        if (/(eyeblink|blink)/.test(kl)) entry.blinkIdx.push(idx);
        if (/(smile|happy|mouthsmile|fcl_all_joy|joy)/.test(kl)) entry.smileIdx.push(idx);
        if (/(surprise|shock|wide|fcl_all_surprised)/.test(kl)) entry.surpriseIdx.push(idx);
        if (/(frown|brow|focus|squint)/.test(kl)) entry.browIdx.push(idx);
        if (/angry/.test(kl)) entry.angryIdx.push(idx);
        if (/sad/.test(kl)) entry.sadIdx.push(idx);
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

  return {
    bones,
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
  const isCompactCreature = (height < size.x * 1.15 && !currentVrm && !(glbRig && glbRig.isHumanoidRig));
  const { headPos, chestPos } = findExternalFocusPoint(obj);

  let targetX = center.x;
  let targetY = center.y;
  let radius = Math.max(size.x, size.y, size.z) * 0.54;
  let radiusX = size.x * 0.52;

  if (isCompactCreature) {
    // Для питомцев (кот, дракон) показываем всю фигурку в любом режиме, приближая в portrait
    const padFactor = state.cameraMode === 'full' ? 0.62 : (state.cameraMode === 'bust' ? 0.56 : 0.48);
    targetY = center.y;
    radius = Math.max(size.y, size.x * 0.8) * padFactor;
    radiusX = size.x * padFactor;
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

function buildClipController(animations, animMixer) {
  if (!animations || !animations.length || !animMixer) return null;
  const byRole = {};
  const matchers = [
    ['idle', /(?:^|\|)(flying_idle|idle|breath|stand)/i],
    ['walk', /(?:^|\|)(walking|walk|running|run|fast_flying)/i],
    ['wave', /(?:^|\|)(wave|hi|greet)/i],
    ['dance', /(?:^|\|)(dance|celebrate)/i],
    ['yes', /(?:^|\|)(yes|nod)/i],
    ['no', /(?:^|\|)(no)/i],
    ['thumbs', /(?:^|\|)(thumbsup|thumbs_up|jump)/i],
    ['sit', /(?:^|\|)(sitting|sit|sleep)/i],
  ];
  for (const clip of animations) {
    if (!clip || (clip.duration || 0) < 0.25) continue;
    const nm = String(clip.name || '');
    for (const [role, re] of matchers) {
      if (!byRole[role] && re.test(nm) && clipHasRealMotion(clip)) {
        const act = animMixer.clipAction(clip);
        if (role === 'wave' || role === 'thumbs' || role === 'yes' || role === 'no') {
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
    // Выбираем любой ненулевой клип кроме Death/Hit
    for (const clip of animations) {
      const nm = String(clip.name || '').toLowerCase();
      if (!/(death|hit|die)/.test(nm) && clipHasRealMotion(clip)) {
        const act = animMixer.clipAction(clip);
        act.setLoop(THREE.LoopRepeat, Infinity);
        byRole.idle = act;
        break;
      }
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
      if (next === ctrl.currentAction) {
        if (oneshotDur > 0.0) next.reset().play();
        return;
      }
      const prev = ctrl.currentAction;
      next.enabled = true;
      next.reset();
      next.setEffectiveTimeScale(1.0);
      next.setEffectiveWeight(1.0);
      next.play();
      if (prev && prev !== next) {
        prev.crossFadeTo(next, fadeS, true);
      }
      ctrl.currentAction = next;
      ctrl.currentRole = role;
    },
  };
  byRole.idle.play();
  return ctrl;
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
    if (Math.abs(d.x) > 0.42 || d.y > -0.58) return true;
  }
  return false;
}

async function loadExternalModel(url, _kindHint = 'auto') {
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
    };
  }
  const myNonce = ++loadNonce;
  pendingModelUrl = normUrl;
  const runPromise = (async () => {
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    try {
      const gltf = await loader.loadAsync(normUrl);
      if (myNonce !== loadNonce) {
        disposeObject(gltf.scene);
        return { ok: false, cancelled: true };
      }
      clearModel();
      const vrm = gltf.userData && gltf.userData.vrm ? gltf.userData.vrm : null;
      if (vrm) {
        try {
          VRMUtils.removeUnnecessaryVertices(gltf.scene);
          if (typeof VRMUtils.combineSkeletons === 'function') {
            VRMUtils.combineSkeletons(gltf.scene);
          } else if (typeof VRMUtils.removeUnnecessaryJoints === 'function') {
            VRMUtils.removeUnnecessaryJoints(gltf.scene);
          }
          VRMUtils.rotateVRM0(vrm);
        } catch (_e) {}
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
        const rawAnims = gltf.animations || [];
        let usedMixer = false;
        if (rawAnims.length > 0) {
          mixer = new THREE.AnimationMixer(activeRoot);
          clipCtrl = buildClipController(rawAnims, mixer);
          if (clipCtrl) {
            mixer.update(0.016);
            usedMixer = true;
          } else {
            mixer.stopAllAction();
            mixer = null;
          }
        }
        glbRig = bindGlbSkeleton(activeRoot, !usedMixer);
        // Отключаем mixer только у гуманоидов, у которых анимация реально оставляет T-позу
        if (mixer && glbRig.isHumanoidRig && armsLookStuckInTPose(glbRig, activeRoot)) {
          mixer.stopAllAction();
          mixer = null;
          clipCtrl = null;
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
      scene.add(groundShadow);

      fitCameraToObject(activeRoot);
      updateTriangleCount();
      return {
        ok: true,
        mode: state.mode,
        triangles: state.triangles,
        hasBones: Boolean((glbRig && glbRig.hasBones) || (vrmRig && vrmRig.hasBones)),
        autoRigged: Boolean(glbRig && glbRig.autoRigged),
        clips: clipCtrl ? Object.keys(clipCtrl.actions) : [],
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
  const hex = STATE_HEX[state.aiState] || STATE_HEX.idle;
  if (rimLight) rimLight.color.setHex(hex);
  if (fallbackRig) {
    fallbackRig.matCore.color.setHex(hex);
    fallbackRig.matCore.emissive.setHex(hex);
    fallbackRig.ringMat.emissive.setHex(hex);
  }
}

function activeActionEnvelope(nowS) {
  if (!state.actionName || nowS >= state.actionUntil) {
    return { name: '', env: 0.0, phase: 0.0 };
  }
  const dur = Math.max(0.2, state.actionDuration);
  const elapsed = dur - (state.actionUntil - nowS);
  const t = Math.max(0.0, Math.min(1.0, elapsed / dur));
  return { name: state.actionName, env: Math.sin(t * Math.PI), phase: t };
}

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

  const breathArm = breathCycle * 0.04;
  let armLFwd = 0.08 + breathArm * 0.35 + Math.sin(nowS * 0.85) * 0.04 + poseWaveA * 0.08 - strideL * 0.60;
  let armLOut = 0.05 + breathArm * 0.35 + poseWaveA * 0.05;
  let armLYaw = 0.10 + poseWaveA * 0.08;
  let foreLFlex = 0.32 + Math.sin(nowS * 0.88 - 0.5) * 0.06 + poseWaveA * 0.22;
  let handLWave = Math.sin(nowS * 1.05 - 1.0) * 0.09;

  let armRFwd = 0.08 + breathArm * 0.35 + Math.cos(nowS * 0.78 + 0.6) * 0.04 + poseWaveB * 0.08 - strideR * 0.60;
  let armROut = 0.05 + breathArm * 0.35 + poseWaveB * 0.05;
  let armRYaw = 0.10 + poseWaveB * 0.08;
  let foreRFlex = 0.34 + Math.cos(nowS * 0.82 - 0.5) * 0.06 + poseWaveB * 0.22;
  let handRWave = Math.cos(nowS * 1.0 - 1.0) * 0.09;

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
    armRFwd = 0.52 * tk + Math.sin(nowS * 0.85) * 0.03;
    armROut = -0.06 * tk;
    armRYaw = -0.34 * tk;
    foreRFlex = 1.42 * tk + Math.sin(nowS * 1.05 - 0.4) * 0.04;
    handRWave = 0.22;
    armLFwd = 0.26; armLOut = -0.04; armLYaw = -0.38; foreLFlex = 0.92; handLWave = -0.08;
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
    if (actInfo.name === 'wave') {
      armRFwd = 0.48 * e; armROut = 1.08 * e;
      foreRFlex = (1.18 + 0.32 * Math.sin(nowS * 10.0)) * e;
      handRWave = Math.sin(nowS * 10.0 - 0.3) * 0.45 * e;
    } else if (actInfo.name === 'celebrate') {
      armLFwd = 0.36 * e; armRFwd = 0.36 * e; armLOut = 1.12 * e; armROut = 1.12 * e;
      foreLFlex = (0.72 + 0.22 * Math.sin(nowS * 8.5)) * e;
      foreRFlex = (0.72 + 0.22 * Math.cos(nowS * 8.5)) * e;
    } else if (actInfo.name === 'stretch') {
      armLFwd = 0.32 * e; armRFwd = 0.32 * e; armLOut = 0.92 * e; armROut = 0.92 * e;
      foreLFlex = 0.38; foreRFlex = 0.38;
    }
  }

  if (nodTap > 0.02) {
    armRFwd += nodTap * 0.22; armROut += nodTap * 0.14; foreRFlex += nodTap * 0.45;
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

  const headPitch = swayX
    + (isThink ? -0.075 : (isListen ? 0.045 : 0.0))
    + wFocused * 0.05 - wAlert * 0.065
    - (actInfo.name === 'stretch' ? actInfo.env * 0.12 : 0);
  const headYaw = swayY + (pointerActive ? state.lookX * 0.12 : 0.0);
  const headRoll = wCurious * 0.20
    + (isThink ? -0.07 + Math.sin(nowS * 0.77) * 0.024 : Math.sin(nowS * 0.59) * 0.032)
    + (wHappy * Math.sin(nowS * 2.5) * 0.06);

  if (bones.neck) applyWorldPoseDelta(bones.neck, headPitch * 0.36, headYaw * 0.38, headRoll * 0.35);
  if (bones.head) applyWorldPoseDelta(bones.head, headPitch * 0.74, headYaw * 0.78, headRoll * 0.72);
  if (bones.jaw) applyWorldPoseDelta(bones.jaw, state.mouth * 0.30, 0, 0);
}

function stepLiveness(nowS, dt) {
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

  const emoBlend = Math.min(1.0, dt * 8.5);
  for (const key of ['neutral', 'happy', 'curious', 'focused', 'alert']) {
    const target = state.emotion === key ? 1.0 : 0.0;
    state.emoWeights[key] += (target - state.emoWeights[key]) * emoBlend;
  }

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

  if (state.nodImpulse > 0.001) state.nodImpulse = Math.max(0.0, state.nodImpulse - dt * 2.8);
  if (state.petImpulse > 0.001) state.petImpulse = Math.max(0.0, state.petImpulse - dt * 1.4);
  state.beatLevel += (state.beatTarget - state.beatLevel) * Math.min(1.0, dt * 16.0);
  state.beatTarget = Math.max(0.0, state.beatTarget - dt * 2.5);
  if (state.sleeping) state.blink = Math.max(state.blink, 0.90);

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

  const syllableEnv = Math.max(
    0.10,
    0.58 + 0.28 * Math.sin(nowS * 14.5) + 0.18 * Math.sin(nowS * 23.1) + 0.14 * Math.cos(nowS * 8.9),
  );
  const targetMouth = state.speaking ? Math.max(0.14, Math.min(1.0, state.speakLevel * syllableEnv)) : 0.0;
  state.mouth += (targetMouth - state.mouth) * Math.min(1.0, dt * 22.0);
  const targetWidth = state.speaking ? (0.48 + 0.45 * Math.sin(nowS * 11.2 + 0.7)) : 0.5;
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

  const swayY = (Math.sin(nowS * 0.63) * 0.042 + Math.cos(nowS * 1.07) * 0.016)
    + state.lookX * (pointerActive ? 0.28 : 0.09) + beatRoll * 0.8;
  const swayX = (Math.sin(nowS * 1.03) * 0.016 + Math.cos(nowS * 0.49) * 0.008)
    - state.lookY * (pointerActive ? 0.22 : 0.06) + speakNod + nodAngle + beatBob + sleepTilt;

  const actInfo = activeActionEnvelope(nowS);

  if (state.moveSpeed > 0.04) {
    const pxSpeed = Math.max(40.0, Number(state.movePxPerSec) || 68.0);
    state.walkCycle += dt * (pxSpeed / 115.0) * Math.PI * 2.0;
  }

  if (fallbackRig) {
    fallbackRig.core.position.y = 1.25 + Math.sin(nowS * 2.0) * 0.03 + state.mouth * 0.04;
    fallbackRig.ring.rotation.x = Math.sin(nowS * 1.2) * 0.45 - state.lookY * 0.35;
    fallbackRig.ring.rotation.y = nowS * 0.85 + state.lookX * 0.45;
    return;
  }

  if (currentVrm) {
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
        1.44 + THREE.MathUtils.clamp(state.lookY * 0.65, -0.7, 0.7),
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
    if (mixer && clipCtrl) {
      // Переключение клипа в реальном времени по состоянию/движению/действию
      let desired = 'idle';
      if (nowS < clipCtrl.oneshotUntil && clipCtrl.currentRole) {
        desired = clipCtrl.currentRole;
      } else if (state.moveSpeed > 0.08 && clipCtrl.actions.walk) {
        desired = 'walk';
      } else if (state.beatLevel > 0.25 && clipCtrl.actions.dance) {
        desired = 'dance';
      } else if (state.sleeping && clipCtrl.actions.sit) {
        desired = 'sit';
      } else if (state.aiState === 'thinking' && clipCtrl.actions.sit) {
        desired = 'sit';
      } else if (actInfo.env > 0.1) {
        if (actInfo.name === 'wave' && clipCtrl.actions.wave) desired = 'wave';
        else if (actInfo.name === 'celebrate' && clipCtrl.actions.dance) desired = 'dance';
        else if (actInfo.name === 'stretch' && clipCtrl.actions.thumbs) desired = 'thumbs';
      }
      if (desired !== clipCtrl.currentRole && nowS >= clipCtrl.oneshotUntil) {
        clipCtrl.play(desired, 0.24, 0.0);
      }

      mixer.update(dt);
      if (glbRig && glbRig.bones) {
        if (glbRig.bones.neck) applyWorldPoseDelta(glbRig.bones.neck, swayX * 0.28, swayY * 0.30, 0);
        if (glbRig.bones.head) applyWorldPoseDelta(glbRig.bones.head, swayX * 0.58, swayY * 0.72, 0);
        if (glbRig.bones.jaw) applyWorldPoseDelta(glbRig.bones.jaw, state.mouth * 0.30, 0, 0);
      }
      const moveYaw = state.moveSpeed > 0.05 ? THREE.MathUtils.clamp(state.moveVx * 0.55, -0.65, 0.65) : 0.0;
      activeRoot.rotation.y = state.baseRootRotY + state.orbitYaw + moveYaw;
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
      const surpVal = Math.max(
        (state.emoWeights.alert || 0) * 0.75,
        (state.emoWeights.curious || 0) * 0.45,
        state.speaking ? state.mouth * 0.55 : 0.0,
      );
      const browVal = (state.emoWeights.focused || 0) * 0.65;
      const angryVal = state.aiState === 'error' ? 0.55 : 0.0;
      const sadVal = state.sleeping ? 0.35 : 0.0;
      for (const mt of glbRig.morphTargets) {
        for (const i of mt.mouthIdx) mt.influences[i] = state.mouth;
        for (const i of mt.blinkIdx) mt.influences[i] = state.blink;
        for (const i of mt.smileIdx) mt.influences[i] = smileVal;
        for (const i of (mt.surpriseIdx || [])) mt.influences[i] = surpVal;
        for (const i of (mt.browIdx || [])) mt.influences[i] = browVal;
        for (const i of (mt.angryIdx || [])) mt.influences[i] = angryVal;
        for (const i of (mt.sadIdx || [])) mt.influences[i] = sadVal;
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
  lastRenderStepMs = nowMs;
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
  if (activeRoot && !fallbackRig) {
    fitCameraToObject(activeRoot);
  }
});

window.NoahAvatarAPI = {
  hasWebGL() {
    return Boolean(state.webgl);
  },
  captureFrame() {
    if (!renderer || !canvas) return '';
    try {
      const nowMs = performance.now();
      if (!state.paused && nowMs - lastRenderStepMs > 28) {
        lastRenderStepMs = nowMs;
        const rawDt = Math.min(0.05, Math.max(0.004, (nowMs - prevTime) / 1000));
        prevTime = nowMs;
        smoothDt = smoothDt * 0.65 + rawDt * 0.35;
        stepLiveness(nowMs / 1000, smoothDt);
      }
      renderer.render(scene, camera);
      const url = canvas.toDataURL('image/webp', 0.90);
      if (url && url.startsWith('data:image/webp')) return url;
      return canvas.toDataURL('image/png');
    } catch (_e) {
      return '';
    }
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
    state.emotion = (emotion && Object.prototype.hasOwnProperty.call(EMOTION_MAP, emotion))
      ? emotion
      : 'neutral';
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
    if (clipCtrl && (clipCtrl.actions.thumbs || clipCtrl.actions.dance)) {
      clipCtrl.play(clipCtrl.actions.thumbs ? 'thumbs' : 'dance', 0.2, 2.0);
    }
    applyAccentColor();
  },
  setSleeping(sleeping = false) {
    state.sleeping = Boolean(sleeping);
    if (!state.sleeping && state.blink > 0.8) state.blink = 0.0;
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
    if (clipCtrl && clipCtrl.actions.yes) {
      clipCtrl.play('yes', 0.16, 1.3);
    }
  },
  triggerAction(name, duration = 2.0) {
    const act = String(name || 'wave').trim().toLowerCase();
    if (act === 'nod') {
      window.NoahAvatarAPI.triggerNod();
      return;
    }
    const dur = Math.max(0.6, Math.min(6.0, Number(duration) || 2.0));
    state.actionName = act;
    state.actionDuration = dur;
    state.actionUntil = performance.now() / 1000 + dur;
    if (clipCtrl) {
      if (act === 'wave' && clipCtrl.actions.wave) clipCtrl.play('wave', 0.2, dur);
      else if (act === 'celebrate' && clipCtrl.actions.dance) clipCtrl.play('dance', 0.2, dur);
      else if (act === 'stretch' && clipCtrl.actions.thumbs) clipCtrl.play('thumbs', 0.2, dur);
    }
  },
  setOrbit(yawDelta = 0, pitchDelta = 0) {
    state.orbitTargetYaw += Number(yawDelta) || 0;
    state.orbitTargetPitch = THREE.MathUtils.clamp(state.orbitTargetPitch + (Number(pitchDelta) || 0), -0.45, 0.45);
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
    if (activeRoot && !fallbackRig) {
      fitCameraToObject(activeRoot);
    }
  },
  async setStyle(style, modelUrl = '') {
    state.style = String(style || 'android');
    if (!state.webgl) return { ok: false, error: 'WebGL unavailable' };
    const resolvedUrl = modelUrl || BUILTIN_MODEL_URLS[state.style] || '';
    if (resolvedUrl) {
      return await loadExternalModel(resolvedUrl, resolvedUrl.endsWith('.vrm') ? 'vrm' : 'glb');
    }
    loadNonce += 1;
    pendingModelUrl = '';
    pendingLoadPromise = null;
    buildFallbackBeacon();
    applyAccentColor();
    return { ok: true, mode: 'fallback', style: state.style };
  },
  getStats() {
    const bonesMap = (glbRig && glbRig.bones) || (vrmRig && vrmRig.bones) || {};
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
      bonesCount: Math.max(Object.keys(bonesMap).length, glbRig ? (glbRig.allBonesCount || 0) : 0),
      hasBones: Boolean(
        (glbRig && glbRig.hasBones)
        || (vrmRig && vrmRig.hasBones),
      ),
      autoRigged: Boolean(glbRig && glbRig.autoRigged),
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
  requestAnimationFrame(animate);
}
