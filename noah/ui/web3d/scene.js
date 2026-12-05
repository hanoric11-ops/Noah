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
let rimLight = null;
let haloRing = null;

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

    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(
      28,
      Math.max(1, window.innerWidth) / Math.max(1, window.innerHeight),
      0.1,
      50,
    );
    camera.position.set(0, 1.38, 1.68);
    camera.lookAt(0, 1.32, 0);

    const hemi = new THREE.HemisphereLight(0xdbeafe, 0x1e1b4b, 1.15);
    scene.add(hemi);

    const key = new THREE.DirectionalLight(0xffffff, 1.65);
    key.position.set(1.2, 2.2, 2.0);
    scene.add(key);

    const fill = new THREE.DirectionalLight(0xa78bfa, 0.7);
    fill.position.set(-1.5, 1.4, 1.1);
    scene.add(fill);

    rimLight = new THREE.PointLight(STATE_HEX.idle, 1.4, 6.0);
    rimLight.position.set(0, 1.6, -0.8);
    scene.add(rimLight);

    const haloGeo = new THREE.TorusGeometry(0.42, 0.008, 12, 64);
    const haloMat = new THREE.MeshBasicMaterial({
      color: STATE_HEX.idle,
      transparent: true,
      opacity: 0.48,
    });
    haloRing = new THREE.Mesh(haloGeo, haloMat);
    haloRing.position.set(0, 1.34, -0.22);
    scene.add(haloRing);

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
}

function buildBuiltinAndroid(femalePreset = false) {
  clearModel();
  const root = new THREE.Group();
  const bodyGroup = new THREE.Group();
  root.add(bodyGroup);

  const shellMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x2a243e : 0x1e2536,
    roughness: femalePreset ? 0.34 : 0.28,
    metalness: femalePreset ? 0.35 : 0.62,
  });
  const trimMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0x6d5acd : 0x334155,
    roughness: 0.35,
    metalness: 0.55,
  });
  const glowMat = new THREE.MeshBasicMaterial({ color: STATE_HEX[state.aiState] || STATE_HEX.idle });
  const skinMat = new THREE.MeshStandardMaterial({
    color: femalePreset ? 0xf6dfd4 : 0xdbe4ef,
    roughness: 0.45,
    metalness: femalePreset ? 0.05 : 0.14,
  });

  // Торс / плечи
  const torso = new THREE.Mesh(
    new THREE.CylinderGeometry(femalePreset ? 0.16 : 0.2, femalePreset ? 0.14 : 0.16, 0.42, 28),
    shellMat,
  );
  torso.position.set(0, 0.96, 0);
  bodyGroup.add(torso);

  const chestCore = new THREE.Mesh(new THREE.RingGeometry(0.028, 0.044, 24), glowMat);
  chestCore.position.set(0, 1.03, femalePreset ? 0.155 : 0.185);
  bodyGroup.add(chestCore);

  // Воротник
  const collar = new THREE.Mesh(new THREE.TorusGeometry(0.11, 0.022, 12, 32), trimMat);
  collar.rotation.x = Math.PI / 2;
  collar.position.set(0, 1.15, 0);
  bodyGroup.add(collar);

  // Шея
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.065, 0.11, 20), trimMat);
  neck.position.set(0, 1.19, 0);
  bodyGroup.add(neck);

  // Голова
  const head = new THREE.Group();
  head.position.set(0, 1.38, 0);
  bodyGroup.add(head);

  const cranium = new THREE.Mesh(
    new THREE.SphereGeometry(femalePreset ? 0.17 : 0.175, 32, 24),
    skinMat,
  );
  cranium.scale.set(0.92, 1.08, 0.96);
  head.add(cranium);

  // Шлем / причёска
  const cap = new THREE.Mesh(
    new THREE.SphereGeometry(femalePreset ? 0.182 : 0.185, 32, 20, 0, Math.PI * 2, 0, Math.PI * 0.62),
    femalePreset
      ? new THREE.MeshStandardMaterial({ color: 0x3b2c66, roughness: 0.42, metalness: 0.2 })
      : shellMat,
  );
  cap.position.y = 0.012;
  cap.rotation.x = -0.18;
  head.add(cap);

  if (femalePreset) {
    // Боковые пряди волос для силуэта женского аватара Airi
    const strandGeo = new THREE.CapsuleGeometry(0.045, 0.22, 8, 12);
    const hairMat = new THREE.MeshStandardMaterial({ color: 0x45327a, roughness: 0.42, metalness: 0.18 });
    const leftHair = new THREE.Mesh(strandGeo, hairMat);
    leftHair.position.set(-0.145, -0.06, -0.02);
    leftHair.rotation.z = 0.14;
    const rightHair = new THREE.Mesh(strandGeo, hairMat);
    rightHair.position.set(0.145, -0.06, -0.02);
    rightHair.rotation.z = -0.14;
    head.add(leftHair, rightHair);
  } else {
    // LED-кольцо CyberLife RK900 на правом виске
    const templeLed = new THREE.Mesh(new THREE.TorusGeometry(0.024, 0.005, 8, 24), glowMat);
    templeLed.position.set(0.158, 0.025, 0.045);
    templeLed.rotation.y = Math.PI / 2 - 0.22;
    head.add(templeLed);
  }

  // Глаза + веки
  const eyeGroupL = new THREE.Group();
  const eyeGroupR = new THREE.Group();
  eyeGroupL.position.set(-0.058, 0.016, 0.156);
  eyeGroupR.position.set(0.058, 0.016, 0.156);
  head.add(eyeGroupL, eyeGroupR);

  const eyeColor = femalePreset ? 0x8b5cf6 : 0x22d3ee;
  const eyeMat = new THREE.MeshBasicMaterial({ color: eyeColor });
  const pupilMat = new THREE.MeshBasicMaterial({ color: 0x0f172a });

  const makeEye = (grp) => {
    const iris = new THREE.Mesh(new THREE.SphereGeometry(0.021, 16, 16), eyeMat);
    iris.scale.set(1.0, 1.0, 0.55);
    const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.011, 12, 12), pupilMat);
    pupil.position.z = 0.009;
    grp.add(iris, pupil);
    return { grp, iris, pupil };
  };
  const eyeL = makeEye(eyeGroupL);
  const eyeR = makeEye(eyeGroupR);

  // Рот (липсинк + улыбка)
  const mouthMat = new THREE.MeshBasicMaterial({
    color: femalePreset ? 0xd946ef : 0x38bdf8,
  });
  const mouthMesh = new THREE.Mesh(new THREE.CapsuleGeometry(0.007, 0.044, 6, 12), mouthMat);
  mouthMesh.rotation.z = Math.PI / 2;
  mouthMesh.position.set(0, -0.068, 0.158);
  head.add(mouthMesh);

  activeRoot = root;
  scene.add(root);
  camera.position.set(0, 1.34, 1.15);
  camera.lookAt(0, 1.30, 0);

  state.mode = 'builtin';
  state.style = femalePreset ? 'aria-3d' : 'android';
  builtinRig = {
    bodyGroup,
    head,
    glowMat,
    eyeL,
    eyeR,
    mouthMesh,
    mouthMat,
    femalePreset,
  };
  updateTriangleCount();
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

  // Если полноразмерная фигура (>1.1 м) — фокусируемся на портрете (верхняя треть + голова)
  const h = Math.max(0.2, size.y);
  const targetY = h > 1.0 ? box.min.y + h * 0.78 : center.y;
  const radius = h > 1.0 ? h * 0.34 : Math.max(size.x, size.y, size.z) * 0.72;
  const dist = Math.max(0.65, radius / Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)) * 1.18);
  camera.position.set(center.x, targetY + 0.03, center.z + dist);
  camera.lookAt(center.x, targetY, center.z);
  if (haloRing) {
    haloRing.position.set(center.x, targetY, center.z - 0.35);
    haloRing.scale.setScalar(Math.max(0.6, radius * 1.5));
  }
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
  if (haloRing) haloRing.material.color.setHex(hex);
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
    ? Math.max(0.18, Math.min(1.0, state.speakLevel * (0.65 + 0.35 * Math.sin(nowS * 19.0))))
    : 0.0;
  state.mouth += (targetMouth - state.mouth) * Math.min(1.0, dt * 18.0);

  const breath = Math.sin(nowS * 2.1) * 0.008;
  const swayY = Math.sin(nowS * 0.95) * 0.055 + state.lookX * 0.08;
  const swayX = Math.sin(nowS * 1.35) * 0.025 + state.lookY * 0.05;

  if (haloRing) {
    haloRing.rotation.z = nowS * (state.aiState === 'thinking' ? 1.8 : 0.45);
    const pulse = state.speaking ? 0.55 + state.mouth * 0.35 : 0.42;
    haloRing.material.opacity = pulse;
  }

  if (builtinRig) {
    builtinRig.bodyGroup.position.y = breath;
    builtinRig.head.rotation.y = swayY;
    builtinRig.head.rotation.x = swayX + (state.aiState === 'thinking' ? -0.06 : 0.0);
    builtinRig.head.rotation.z = state.emotion === 'curious' ? 0.09 : 0.0;

    const blinkScaleY = Math.max(0.08, 1.0 - state.blink * 0.92);
    builtinRig.eyeL.grp.scale.y = blinkScaleY;
    builtinRig.eyeR.grp.scale.y = blinkScaleY;
    builtinRig.eyeL.pupil.position.x = state.lookX * 0.008;
    builtinRig.eyeR.pupil.position.x = state.lookX * 0.008;

    const mScale = 1.0 + state.mouth * 2.4;
    builtinRig.mouthMesh.scale.set(mScale, 1.0 + state.mouth * 0.35, 1.0);
    builtinRig.mouthMesh.position.y = -0.068 + (state.emotion === 'happy' ? 0.005 : 0.0);
  } else if (currentVrm) {
    const em = currentVrm.expressionManager;
    if (em) {
      em.setValue('blink', state.blink);
      em.setValue('aa', state.mouth);
      em.setValue('ou', state.mouth * 0.35);
      const preset = EMOTION_MAP[state.emotion] || {};
      for (const k of ['happy', 'surprised', 'relaxed', 'angry', 'sad']) {
        em.setValue(k, preset[k] || 0.0);
      }
    }
    const hum = currentVrm.humanoid;
    if (hum) {
      const headBone = hum.getNormalizedBoneNode('head');
      if (headBone) {
        headBone.rotation.y = swayY;
        headBone.rotation.x = swayX;
        headBone.rotation.z = state.emotion === 'curious' ? 0.1 : 0.0;
      }
      const spineBone = hum.getNormalizedBoneNode('spine');
      if (spineBone) {
        spineBone.rotation.x = Math.sin(nowS * 2.0) * 0.015;
      }
    }
    currentVrm.update(dt);
  } else if (activeRoot) {
    activeRoot.position.y = breath;
    activeRoot.rotation.y = swayY * 1.4;
    if (mixer) mixer.update(dt);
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
