"""Регрессионные тесты универсального Web3D-рига, архетипов, липсинка, кинематики и интеграции UI."""
from __future__ import annotations

import ast
import json
import math
import shutil
import struct
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _node_bin() -> str | None:
    return shutil.which("node") or shutil.which("nodejs")


def test_web3d_archetypes_obj_face_rig_and_kinematics_with_node():
    node = _node_bin()
    if not node:
        pytest.skip("Node.js не установлен в среде теста")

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
  toDataURL() { encodeCount++; return 'data:image/webp;base64,VEVTVA=='; },
};
let mockMs = 0;
let drawCount = 0;
let encodeCount = 0;
let nextFrameId = 0;
const pendingFrames = new Set();
const docEvents = {};
globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.location = { search: '?style=android' };
globalThis.document = {
  hidden: false,
  addEventListener: (name, callback) => { docEvents[name] = callback; },
  body: { classList: { add() {} }, appendChild() {}, style: {} },
  getElementById: () => fakeCanvas,
  createElement: (t) => t === 'canvas' ? { ...fakeCanvas, style: {} } : { style: {}, classList: { add() {} }, addEventListener() {}, appendChild() {} },
};
globalThis.requestAnimationFrame = () => { pendingFrames.add(++nextFrameId); return nextFrameId; };
globalThis.cancelAnimationFrame = id => { pendingFrames.delete(id); };
globalThis.innerWidth = 320; globalThis.innerHeight = 320; globalThis.devicePixelRatio = 1;
globalThis.addEventListener = () => {}; globalThis.removeEventListener = () => {};
globalThis.createImageBitmap = async () => ({ width: 16, height: 16, close() {} });
globalThis.performance = { now: () => mockMs };

globalThis.fetch = async (url) => {
  const clean = String(url).split('?')[0];
  if (clean === '/custom/energy_orb.obj') {
    let obj = 'o EnergyOrb\n';
    const segs = 12, rings = 8;
    for (let r = 0; r <= rings; r++) {
      const phi = Math.PI * r / rings;
      for (let s = 0; s < segs; s++) {
        const th = 2 * Math.PI * s / segs;
        obj += `v ${(Math.sin(phi)*Math.cos(th)).toFixed(4)} ${Math.cos(phi).toFixed(4)} ${(Math.sin(phi)*Math.sin(th)).toFixed(4)}\n`;
      }
    }
    for (let r = 0; r < rings; r++) {
      for (let s = 0; s < segs; s++) {
        const a = r * segs + s + 1, b = r * segs + ((s + 1) % segs) + 1;
        const c = (r + 1) * segs + s + 1, d = (r + 1) * segs + ((s + 1) % segs) + 1;
        obj += `f ${a} ${c} ${b}\nf ${b} ${c} ${d}\n`;
      }
    }
    return { ok: true, text: async () => obj };
  }
  if (clean === '/custom/desk_lamp.obj') {
    const obj = 'o DeskLamp\nv -0.2 0 -0.2\nv 0.2 0 -0.2\nv 0.2 0 0.2\nv -0.2 0 0.2\nv -0.05 0.9 -0.05\nv 0.05 0.9 -0.05\nv 0.05 0.9 0.05\nv -0.05 0.9 0.05\nf 1 2 3 4\nf 5 6 7 8\nf 1 2 6 5\nf 2 3 7 6\nf 3 4 8 7\nf 4 1 5 8\n';
    return { ok: true, text: async () => obj };
  }
  throw new Error('unexpected fetch: ' + url);
};

globalThis.__THREE__ = {
  ...THREE,
  WebGLRenderer: class {
    constructor(o) { this.domElement = o.canvas || fakeCanvas; this.shadowMap = {}; this.outputColorSpace = THREE.SRGBColorSpace; }
    setPixelRatio() {} setSize() {}
    setDrawingBufferSize(w, h, ratio) { this.domElement.width = Math.floor(w * ratio); this.domElement.height = Math.floor(h * ratio); }
    setClearColor() {} render() { drawCount++; } dispose() {} getContext() { return {}; }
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

// Keep event-timed blinks and gaze reproducible while testing animation envelopes.
let rngState = 0x13579bdf;
Math.random = () => {
  rngState = (1664525 * rngState + 1013904223) >>> 0;
  return rngState / 0x100000000;
};

const rawSrc = fs.readFileSync(path.join(root, 'scene.js'), 'utf8')
  .replace(/import \* as THREE from .*?;/, 'const THREE = globalThis.__THREE__;')
  .replace(/import \{ GLTFLoader \} from .*?;/, 'const { GLTFLoader } = globalThis.__ADDONS__;')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, 'const { VRMLoaderPlugin, VRMUtils } = globalThis.__THREE_VRM__;')
  + '\nglobalThis.__PROBE_R__ = () => ({ vrmRig, glbRig, currentVrm, activeRoot, state, poseCur, clipCtrl, faceRig, creatureRig, modelArchetype, resizeDrawingBuffer, _targetIdleFrameMs, smoothPoseVal, dampingAlpha, buildFaceRig, stepFaceExpression, stepLiveness, stepFingerArticulation, activeActionEnvelope, getModelMotionProfile, buildClipController, buildProceduralSitClip, applyMixerGestureFallback, getMixerImpulseFallbacks, createWorldAlignedAxes, setMixerAdditiveDelta, stepMixerSeatedLegs, undoMixerAdditives, setFaceRig: (next) => { faceRig = next; }, setMixerTestRig: ({ root, rig, testMixer, controller, archetype }) => { activeRoot = root; glbRig = rig; mixer = testMixer; clipCtrl = controller; modelArchetype = archetype; currentVrm = null; vrmRig = null; creatureRig = null; fallbackRig = null; roboArmRig = null; secondarySprings = []; faceRig = buildFaceRig(root, null, rig.bones, archetype); } });\n';

vm.runInThisContext(rawSrc, { filename: 'scene.js' });
const api = globalThis.window.NoahAvatarAPI;
const probe = globalThis.__PROBE_R__;
const fakeMixer = { clipAction: () => ({ setLoop() { return this; }, play() { return this; } }) };
const mappedClipRoles = Object.keys(probe().buildClipController(
  ['Rig|Idle', 'Rig|Wave', 'Rig|Bow', 'Rig|Think', 'Rig|Stretch', 'Rig|Look Around', 'Rig|Present', 'Rig|Crouch', 'Rig|Sitting', 'Rig|Sleep']
    .map((name) => ({ name, duration: 0.8, tracks: [{ values: [0, 0, 0, 1, 0, 0], getValueSize: () => 3 }] })),
  fakeMixer,
).actions);
const locomotionOnlyHasNoIdle = probe().buildClipController(
  [{ name: 'Rig|Walk', duration: 0.8, tracks: [{ values: [0, 0, 0, 1, 0, 0], getValueSize: () => 3 }] }],
  fakeMixer,
) === null;
const generatedRoot = new THREE.Group();
const mkRigBone = (name) => { const bone = new THREE.Bone(); bone.name = name; generatedRoot.add(bone); return createWorldAlignedAxes(bone, bone.quaternion); };
const generatedRig = { isHumanoidRig: true, bones: {
  hips: mkRigBone('AutoHips'), thighL: mkRigBone('AutoThighL'), thighR: mkRigBone('AutoThighR'),
  shinL: mkRigBone('AutoShinL'), shinR: mkRigBone('AutoShinR'),
} };
const generatedClip = probe().buildProceduralSitClip(generatedRoot, generatedRig);
const rejectedGeneratedSit = {
  nonHumanoid: probe().buildProceduralSitClip(generatedRoot, { ...generatedRig, isHumanoidRig: false }) === null,
  incompleteSkeleton: probe().buildProceduralSitClip(generatedRoot, { isHumanoidRig: true, bones: { hips: generatedRig.bones.hips } }) === null,
};
const generatedMixer = new THREE.AnimationMixer(generatedRoot);
const generatedAction = generatedClip ? generatedMixer.clipAction(generatedClip) : null;
if (generatedAction) { generatedAction.setLoop(THREE.LoopOnce, 1); generatedAction.clampWhenFinished = true; generatedAction.play(); generatedMixer.update(0.75); }
const generatedSitClipInfo = {
  name: generatedClip ? generatedClip.name : '',
  duration: generatedClip ? generatedClip.duration : 0,
  trackCount: generatedClip ? generatedClip.tracks.length : 0,
  thighBend: generatedRig.bones.thighL.node.quaternion.angleTo(new THREE.Quaternion()),
  shinBend: generatedRig.bones.shinR.node.quaternion.angleTo(new THREE.Quaternion()),
};

let t = 0.0;
const step = (dt, n) => { for (let i = 0; i < n; i++) { t += dt; mockMs = t * 1000; probe().stepLiveness(t, dt); } };
const makeMixerBone = () => ({
  node: { quaternion: new THREE.Quaternion() },
  axisX: new THREE.Vector3(1, 0, 0), axisY: new THREE.Vector3(0, 1, 0), axisZ: new THREE.Vector3(0, 0, 1),
});
const seatProbeBones = { hips: makeMixerBone(), thighL: makeMixerBone(), shinL: makeMixerBone() };
api.setSitting(true);
for (let i = 0; i < 60; i++) {
  probe().undoMixerAdditives(seatProbeBones);
  probe().stepMixerSeatedLegs(seatProbeBones, i * 0.02, 0.02, true);
}
const mixerSeatProbe = {
  thighBend: seatProbeBones.thighL.node.quaternion.angleTo(new THREE.Quaternion()),
  shinBend: seatProbeBones.shinL.node.quaternion.angleTo(new THREE.Quaternion()),
};
const runMixerFallbackProbe = (name, actions = {}, gesture = 1.0) => {
  const bones = Object.fromEntries(['armL', 'armR', 'foreL', 'foreR', 'handR', 'hips', 'thighL', 'thighR', 'shinL', 'shinR', 'spine'].map((role) => [role, makeMixerBone()]));
  const before = Object.fromEntries(Object.entries(bones).map(([role, rec]) => [role, rec.node.quaternion.clone()]));
  const envelope = probe().applyMixerGestureFallback(bones, { name, env: 0.96, phase: 0.5 }, actions, { gesture });
  const peakAngles = Object.fromEntries(Object.entries(bones).map(([role, rec]) => [role, before[role].angleTo(rec.node.quaternion)]));
  probe().undoMixerAdditives(bones);
  const restoreError = Math.max(...Object.entries(bones).map(([role, rec]) => before[role].angleTo(rec.node.quaternion)));
  return { envelope, peakAngles, restoreError };
};
const additiveStackBone = makeMixerBone();
const additiveStackBase = additiveStackBone.node.quaternion.clone();
probe().setMixerAdditiveDelta(additiveStackBone, 0.24, -0.13, 0.08);
probe().setMixerAdditiveDelta(additiveStackBone, -0.17, 0.09, 0.21);
const additiveStackAngle = additiveStackBase.angleTo(additiveStackBone.node.quaternion);
probe().undoMixerAdditives({ stacked: additiveStackBone });
const additiveStackRestoreError = additiveStackBase.angleTo(additiveStackBone.node.quaternion);
const mixerImpulseFallbackProbe = {
  missingClips: probe().getMixerImpulseFallbacks(0.8, 0.8, {}, 'idle'),
  authoredGestures: probe().getMixerImpulseFallbacks(0.8, 0.8, { yes: {}, no: {} }, 'yes'),
  authoredShake: probe().getMixerImpulseFallbacks(0.8, 0.8, { yes: {}, no: {} }, 'no'),
  availableButIdle: probe().getMixerImpulseFallbacks(0.8, 0.8, { yes: {}, no: {} }, 'idle'),
};
const mixerFallbackGestureProbe = {
  wave: runMixerFallbackProbe('wave'),
  stretch: runMixerFallbackProbe('stretch'),
  thumbs: runMixerFallbackProbe('thumbs'),
  crouch: runMixerFallbackProbe('crouch'),
  authoredThumbs: runMixerFallbackProbe('thumbs', { thumbs: {} }),
  authoredCrouch: runMixerFallbackProbe('crouch', { crouch: {} }),
  waveAtStart: probe().applyMixerGestureFallback({}, { name: 'wave', env: 1, phase: 0 }, {}, { gesture: 1 }),
  waveAtEnd: probe().applyMixerGestureFallback({}, { name: 'wave', env: 1, phase: 1 }, {}, { gesture: 1 }),
  stretchAtEnd: probe().applyMixerGestureFallback({}, { name: 'stretch', env: 1, phase: 1 }, {}, { gesture: 1 }),
  missingSkeleton: probe().applyMixerGestureFallback(null, { name: 'stretch', env: 1, phase: 0.5 }, {}, { gesture: 1 }),
  authoredWave: runMixerFallbackProbe('wave', { wave: {} }),
  authoredStretch: runMixerFallbackProbe('stretch', { stretch: {} }),
  androidStretch: runMixerFallbackProbe('stretch', {}, probe().getModelMotionProfile({ archetype: 'humanoid', subtype: 'robot_humanoid' }).gesture),
  fantasyStretch: runMixerFallbackProbe('stretch', {}, probe().getModelMotionProfile({ archetype: 'fantasy', subtype: 'dragon' }).gesture),
};
api.setSitting(false);
probe().undoMixerAdditives(seatProbeBones);
probe().state.sitTransitionAt = -1;
probe().state.lastPoseNowS = -1;
probe().poseCur.sitBlend = 0;
probe().poseCur.mixerSeatedBlend = 0;
probe().poseCur.mixerSitDrop = 0;
probe().poseCur.perchBlend = 0;
probe().poseCur.mixerPerchBlend = 0;

// 1. Все 5 встроенных моделей + 2 OBJ
const modelSummary = {};
for (const [st, url] of [
  // This fixture covers the original humanoid rig, not the legless default.
  ['android', '/builtin-models/robot-expressive.glb'],
  ['aria-3d', undefined],
  ['seed-san', undefined],
  ['cat-cc0', undefined],
  ['dragon-cc0', undefined],
  ['orb-obj', '/custom/energy_orb.obj'],
  ['lamp-obj', '/custom/desk_lamp.obj'],
]) {
  await api.setStyle(st, url);
  step(0.02, 20);
  const s = api.getStats();
  const p = probe();
  modelSummary[st] = {
    archetype: s.archetype,
    subtype: s.subtype,
    mouthSource: s.mouthSource,
    fingerCount: s.fingerCount,
    clips: s.clips,
    motionProfile: s.motionProfile,
    shortSitClamped: Boolean(p.clipCtrl && p.clipCtrl.actions.sit
      && p.clipCtrl.actions.sit.loop === THREE.LoopOnce && p.clipCtrl.actions.sit.clampWhenFinished),
    tailCount: p.creatureRig && p.creatureRig.tailChain ? p.creatureRig.tailChain.length : 0,
    wingCount: p.creatureRig ? (p.creatureRig.wingLChain.length + p.creatureRig.wingRChain.length) : 0,
    tallProfile: p.getModelMotionProfile({ archetype: 'humanoid', subtype: 'human_rigged', features: { aspectYX: 3.0, aspectXZ: 0.32 } }),
  };
}

// 2. Пальцы, сидение и походка на aria-3d (сырые VRM-кости)
await api.setStyle('aria-3d');
api.setSitting(false);
step(0.02, 25);
let p = probe();
const hipsStand = new THREE.Vector3();
p.currentVrm.humanoid.getRawBoneNode('hips').getWorldPosition(hipsStand);
const kneeStand = new THREE.Vector3();
p.currentVrm.humanoid.getRawBoneNode('leftLowerLeg').getWorldPosition(kneeStand);

const getRightIndexTipLocal = () => {
  const hand = p.currentVrm.humanoid.getRawBoneNode('rightHand');
  const dist = p.currentVrm.humanoid.getRawBoneNode('rightIndexDistal');
  p.activeRoot.updateMatrixWorld(true);
  const v = new THREE.Vector3();
  dist.getWorldPosition(v);
  return hand.worldToLocal(v.clone());
};
api.triggerAction('present', 2.0);
step(0.02, 20);
const tipOpen = getRightIndexTipLocal();

api.triggerAction('think', 2.0);
step(0.02, 25);
const tipThink = getRightIndexTipLocal();

api.setSitting(true);
step(0.02, 40);
const hipsSit = new THREE.Vector3();
p.currentVrm.humanoid.getRawBoneNode('hips').getWorldPosition(hipsSit);
const kneeSit = new THREE.Vector3();
p.currentVrm.humanoid.getRawBoneNode('leftLowerLeg').getWorldPosition(kneeSit);

// 3. Android (robot-expressive.glb): sit, bow, look_around, present
await api.setStyle('android', '/builtin-models/robot-expressive.glb');
step(0.02, 20);
p = probe();
const andrHipsStand = new THREE.Vector3();
p.glbRig.bones.hips.node.getWorldPosition(andrHipsStand);
api.setSitting(true);
step(0.02, 35);
const andrSitRole = p.clipCtrl.currentRole;
const andrHipsSit = new THREE.Vector3();
p.glbRig.bones.hips.node.getWorldPosition(andrHipsSit);

api.setSitting(false);
step(0.02, 30);
const worldChestUp = () => {
  p.activeRoot.updateMatrixWorld(true);
  const q = new THREE.Quaternion();
  p.glbRig.bones.chest.node.getWorldQuaternion(q);
  return new THREE.Vector3(0, 1, 0).applyQuaternion(q);
};
const worldHeadFwd = () => {
  p.activeRoot.updateMatrixWorld(true);
  const q = new THREE.Quaternion();
  p.glbRig.bones.head.node.getWorldQuaternion(q);
  return new THREE.Vector3(0, 0, 1).applyQuaternion(q);
};
const baseChestUpZ = worldChestUp().z;
api.triggerAction('bow', 2.0);
step(0.02, 30);
const bowChestUpZ = worldChestUp().z;
step(0.02, 90);
const afterBowChestUpZ = worldChestUp().z;

api.triggerAction('look_around', 2.0);
step(0.02, 25);
const lookPosX = worldHeadFwd().x;
step(0.02, 50);
const lookNegX = worldHeadFwd().x;

// 4. Синтетический GLB-меш с ARKit morphs и jawBone (с проверкой stepFaceExpression)
const synthArkitRoot = new THREE.Group();
const synthHead = new THREE.Mesh(
  new THREE.BoxGeometry(0.2, 0.2, 0.2),
  new THREE.MeshBasicMaterial(),
);
synthHead.name = 'Head_Mesh';
synthHead.morphTargetDictionary = { jawOpen: 0, eyeBlinkLeft: 1, mouthSmileLeft: 2, viseme_aa: 3, browInnerUp: 4 };
synthHead.morphTargetInfluences = [0, 0, 0, 0, 0];
synthArkitRoot.add(synthHead);
const arkitRig = probe().buildFaceRig(synthArkitRoot, null, null, { archetype: 'humanoid' });
probe().state.speaking = true;
probe().state.mouth = 0.85;
probe().state.blink = 0.7;
probe().state.emoWeights = { neutral: 0, happy: 0.9, curious: 0, focused: 0, alert: 0 };
const arkitJawOpenBefore = synthHead.morphTargetInfluences[0];
// Эмулируем один кадр через подмену faceRig на загруженной сцене
await api.setStyle('lamp-obj', '/custom/desk_lamp.obj');
const savedFace = probe().faceRig;
// Вызываем stepFaceExpression для ARKit
const arkitRes = (() => {
  const f = arkitRig;
  // Заполняем morphGroups вручную через stepFaceExpression на arkitRig невозможно без доступа, поэтому присвоим временно
  return { mouthSource: f.mouthSource, morphCount: f.morphGroups.length, mouthOpenIdx: f.morphGroups[0].mouthOpenIdx.length, smileIdx: f.morphGroups[0].smileIdx.length, blinkIdx: f.morphGroups[0].blinkLIdx.length };
})();

const synthJawRoot = new THREE.Group();
const jawParent = new THREE.Bone(); jawParent.name = 'Head';
const jawBone = new THREE.Bone(); jawBone.name = 'Jaw'; jawBone.position.set(0, -0.05, 0.08);
jawParent.add(jawBone);
synthJawRoot.add(jawParent);
const jawFaceRig = probe().buildFaceRig(synthJawRoot, null, { jaw: { node: jawBone, baseQuat: jawBone.quaternion.clone(), axisX: new THREE.Vector3(1, 0, 0), axisY: new THREE.Vector3(0, 1, 0), axisZ: new THREE.Vector3(0, 0, 1) } }, { archetype: 'animal' });
probe().state.speaking = true;
probe().state.speakLevel = 0.85;
probe().state.mouth = 0.82;
probe().state.mouthWidth = 0.62;
const jawBoneStart = jawBone.quaternion.clone();
probe().setFaceRig(jawFaceRig);
probe().stepFaceExpression(1.7);
const jawBoneAngle = jawBoneStart.angleTo(jawBone.quaternion);

const jawMorphRoot = new THREE.Group();
const jawMorphFace = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.16, 0.04), new THREE.MeshBasicMaterial());
jawMorphFace.name = 'Jaw_Morph_Face';
jawMorphFace.morphTargetDictionary = { jawOpen: 0, viseme_aa: 1 };
jawMorphFace.morphTargetInfluences = [0, 0];
jawMorphRoot.add(jawMorphFace);
const jawMorphParent = new THREE.Bone(); jawMorphParent.name = 'Head';
const jawMorphBone = new THREE.Bone(); jawMorphBone.name = 'Jaw'; jawMorphBone.position.set(0, -0.05, 0.08);
jawMorphParent.add(jawMorphBone);
jawMorphRoot.add(jawMorphParent);
const jawMorphRig = probe().buildFaceRig(jawMorphRoot, null, { jaw: { node: jawMorphBone, baseQuat: jawMorphBone.quaternion.clone(), axisX: new THREE.Vector3(1, 0, 0), axisY: new THREE.Vector3(0, 1, 0), axisZ: new THREE.Vector3(0, 0, 1) } }, { archetype: 'humanoid' });
const jawMorphStart = jawMorphBone.quaternion.clone();
probe().setFaceRig(jawMorphRig);
probe().stepFaceExpression(1.9);
const jawMorphAngle = jawMorphStart.angleTo(jawMorphBone.quaternion);
const jawMorphWeight = jawMorphFace.morphTargetInfluences[0];
probe().setFaceRig(savedFace);

// Exercise speech, locomotion and glance turns on every built-in model in the offline WebGL harness.
const motionSummary = {};
const sharedSleep = {};
function measureSleepCadence() {
  api.setSleeping(true);
  const entry = probe()._targetIdleFrameMs(mockMs);
  const deadline = probe().state.sleepMotionUntil;
  probe().state.nextAutoActionAt = t;
  step(.02, 50);
  api.setSleeping(true);
  const unchangedDeadline = probe().state.sleepMotionUntil === deadline;
  step(.02, 115);
  const settled = probe()._targetIdleFrameMs(mockMs);
  const role = probe().clipCtrl?.currentRole || null;
  const quiet = probe().state.actionName === '' && api.getStats().blink === 1;
  api.setSleeping(false);
  const waking = probe()._targetIdleFrameMs(mockMs);
  step(.02, 20);
  const awake = !api.getStats().sleeping && api.getStats().blink === 0;
  return { entry, settled, waking, unchangedDeadline, role, quiet, awake };
}
for (const st of ['android', 'aria-3d', 'seed-san', 'cat-cc0', 'dragon-cc0']) {
  await api.setStyle(st, st === 'android' ? '/builtin-models/robot-expressive.glb' : undefined);
  api.setState('idle');
  api.setSpeaking(false);
  api.setMoving(0, 0, 0);
  api.setSitting(false);
  const q = probe();
  q.state.actionName = '';
  q.state.actionUntil = 0;
  q.state.nextAutoActionAt = 10000;
  step(0.02, 8);
  const bones = (q.vrmRig && q.vrmRig.bones) || (q.glbRig && q.glbRig.bones) || {};
  const head = (bones.head && bones.head.node) || (q.creatureRig && q.creatureRig.head && q.creatureRig.head.node);
  const headStart = head ? head.quaternion.clone() : null;
  const jawTip = st === 'cat-cc0' ? q.activeRoot.getObjectByName('Head3') : null;
  const jawTipStart = jawTip ? jawTip.quaternion.clone() : null;
  api.setSpeaking(true, 0.85);
  let speechHeadDelta = 0;
  let jawClipDelta = 0;
  let mouthPeak = 0;
  for (let i = 0; i < 24; i++) {
    step(0.02, 1);
    if (head && headStart) speechHeadDelta = Math.max(speechHeadDelta, headStart.angleTo(head.quaternion));
    if (jawTip && jawTipStart) jawClipDelta = Math.max(jawClipDelta, jawTipStart.angleTo(jawTip.quaternion));
    mouthPeak = Math.max(mouthPeak, q.state.mouth);
  }
  const talkRole = q.clipCtrl ? q.clipCtrl.currentRole : 'procedural';
  api.setSpeaking(false);
  const walkStart = q.state.walkCycle;
  api.setMoving(0.78, 0.16, 82);
  step(0.02, 20);
  const walkAdvance = Math.abs(q.state.walkCycle - walkStart);
  const walkRole = q.clipCtrl ? q.clipCtrl.currentRole : 'procedural';
  api.setMoving(0, 0, 0);
  const hips = bones.hips && bones.hips.node;
  const waveStart = hips ? hips.quaternion.clone() : null;
  api.triggerAction('wave', 1.4);
  let waveHipDelta = 0;
  for (let i = 0; i < 12; i++) {
    step(0.02, 1);
    if (hips && waveStart) waveHipDelta = Math.max(waveHipDelta, waveStart.angleTo(hips.quaternion));
  }
  const lookStart = head ? head.quaternion.clone() : null;
  api.triggerAction('look_around', 1.4);
  let lookHeadDelta = 0;
  for (let i = 0; i < 25; i++) {
    step(0.02, 1);
    if (head && lookStart) lookHeadDelta = Math.max(lookHeadDelta, lookStart.angleTo(head.quaternion));
  }
  q.state.actionName = '';
  q.state.actionUntil = 0;
  if (q.clipCtrl) {
    q.clipCtrl.oneshotUntil = t;
    q.clipCtrl.currentRole = 'idle';
  }

  const seatedMotion = { supported: false };
  if ((q.vrmRig && q.vrmRig.hasBones) || (q.glbRig && q.glbRig.isHumanoidRig)) {
    const hipsNode = bones.hips && bones.hips.node;
    const readHipsY = () => {
      if (!hipsNode) return 0;
      q.activeRoot.updateMatrixWorld(true);
      const v = new THREE.Vector3();
      hipsNode.getWorldPosition(v);
      return v.y;
    };
    const measureShinRange = (frames) => {
      let minL = Infinity, maxL = -Infinity, minR = Infinity, maxR = -Infinity;
      for (let i = 0; i < frames; i++) {
        step(0.02, 1);
        const left = bones.shinL ? bones.shinL.node.rotation.x : 0;
        const right = bones.shinR ? bones.shinR.node.rotation.x : 0;
        minL = Math.min(minL, left); maxL = Math.max(maxL, left);
        minR = Math.min(minR, right); maxR = Math.max(maxR, right);
      }
      return { left: maxL - minL, right: maxR - minR };
    };

    let transitionMaxStep = 0;
    let previousHipsY = readHipsY();
    api.setSitting(true);
    for (let i = 0; i < 45; i++) {
      step(0.02, 1);
      const currentHipsY = readHipsY();
      transitionMaxStep = Math.max(transitionMaxStep, Math.abs(currentHipsY - previousHipsY));
      previousHipsY = currentHipsY;
    }
    const sitSwing = measureShinRange(140);
    api.setPerched(true);
    step(0.02, 35);
    const perchSwing = measureShinRange(140);
    api.setPerched(false);
    step(0.02, 40);
    seatedMotion.supported = true;
    seatedMotion.sitSwingLeft = Number(sitSwing.left.toFixed(4));
    seatedMotion.sitSwingRight = Number(sitSwing.right.toFixed(4));
    seatedMotion.perchSwingLeft = Number(perchSwing.left.toFixed(4));
    seatedMotion.perchSwingRight = Number(perchSwing.right.toFixed(4));
    seatedMotion.transitionMaxStep = Number(transitionMaxStep.toFixed(4));
  }

  motionSummary[st] = {
    mouthPeak: Number(mouthPeak.toFixed(3)),
    speechHeadDelta: Number(speechHeadDelta.toFixed(4)),
    talkRole,
    jawClipDelta: Number(jawClipDelta.toFixed(4)),
    walkAdvance: Number(walkAdvance.toFixed(3)),
    walkRole,
    waveHipDelta: Number(waveHipDelta.toFixed(4)),
    lookHeadDelta: Number(lookHeadDelta.toFixed(4)),
    seatedMotion,
  };
  api.setPerched(false);
  api.setSitting(false);
  api.setMoving(0, 0, 0);
  api.setSpeaking(false);
  sharedSleep[st === 'android' ? 'legacy' : st] = measureSleepCadence();
}

// The default Aurora model is mechanical, not a humanoid with invisible legs.
await api.setStyle('android');
api.setSitting(false);
api.setPerched(false);
api.setMoving(0, 0, 0);
api.setState('idle');
api.setSpeaking(false);
step(0.02, 60);
const aurora = probe();
const auroraStats = api.getStats();
sharedSleep.aurora = measureSleepCadence();
for (let i = 0; i < 4; i++) {
  api.setPaused(true); api.setPaused(false);
  api.setBlitMode(true); api.setBlitMode(false);
}
const runningQueue = pendingFrames.size;
document.hidden = true;
docEvents.visibilitychange();
const hiddenQueue = pendingFrames.size;
document.hidden = false;
docEvents.visibilitychange();
const visibleQueue = pendingFrames.size;
api.setPaused(true);
probe().resizeDrawingBuffer(2000, 1500);
const drawsBefore = drawCount;
api.captureFrame();
api.captureFrame();
const drawProbe = {
  runningQueue, hiddenQueue, visibleQueue, pausedQueue: pendingFrames.size,
  snapshotDraws: drawCount-drawsBefore, snapshotEncodes: encodeCount,
  pixels: api.getStats().renderWidth * api.getStats().renderHeight,
};
probe().resizeDrawingBuffer(320, 320);
api.setPaused(false);

const gaze = aurora.activeRoot.getObjectByName('AuroraGaze');
const eye = aurora.activeRoot.getObjectByName('AuroraEyeLeft');
const core = aurora.activeRoot.getObjectByName('AuroraCoreLight');
const arm = aurora.activeRoot.getObjectByName('AuroraArmRight');
const restGlow = core.material.emissiveIntensity;
const armRest = arm.quaternion.clone();
api.setSpeaking(true, 1.0);
api.setPointer(.8, -.6);
step(0.02, 22);
const speechGlow = core.material.emissiveIntensity;
const gazeMotion = Math.abs(gaze.rotation.x) + Math.abs(gaze.rotation.y);
api.setSpeaking(false);
api.setSleeping(true);
step(0.02, 16);
const closedEye = eye.scale.y;
const blockedBlink = api.triggerBlink(.8) === false;
api.setSleeping(false);
step(0.02, 52);
api.triggerAction('wave', 1.5);
step(0.02, 30);
const wave = armRest.angleTo(arm.quaternion);
api.setOrbit(.7, 0);
step(0.02, 22);
const orbit = aurora.activeRoot.rotation.y;
const acceptedBlink = api.triggerBlink(.8);
step(.02, 20);
const forcedBlinkPeak = api.getStats().blink;
step(.02, 23);
const forcedBlinkEnd = api.getStats().blink;
api.triggerAction('wave', 1.8);
step(.02, 10);
api.setSleeping(true);
step(.02, 10);
const interruptedForSleep = probe().clipCtrl.currentRole === 'sleep';
step(.02, 70);
const heldSleep = probe().clipCtrl.currentAction.paused;
api.setSleeping(false);
step(.02, 20);
const wokeToIdle = probe().clipCtrl.currentRole === 'idle';
api.triggerAction('wave', 2.4);
const firstWave = probe().clipCtrl.currentAction;
const slowWaveScale = firstWave.getEffectiveTimeScale();
step(.02, 30);
const slowWaveTime = firstWave.time;
api.triggerAction('wave', 1.2);
const fastWaveScale = firstWave.getEffectiveTimeScale();
const restartedWaveTime = firstWave.time;
step(.02, 66);
const waveReturnedToIdle = probe().clipCtrl.currentRole === 'idle';
const auroraProbe = { auroraStats, restGlow, speechGlow, gazeMotion, closedEye, wave, orbit,
  blockedBlink, acceptedBlink, forcedBlinkPeak, forcedBlinkEnd, interruptedForSleep, heldSleep, wokeToIdle, slowWaveScale, slowWaveTime, fastWaveScale, restartedWaveTime, waveReturnedToIdle };

const mixerFrameRoot = new THREE.Group();
const mixerFrameBones = {};
for (const role of ['hips', 'thighL', 'thighR', 'shinL', 'shinR', 'armL', 'armR', 'foreL', 'foreR', 'handR', 'spine', 'chest', 'neck', 'head']) {
  const node = new THREE.Bone(); node.name = `Frame_${role}`; mixerFrameRoot.add(node);
  mixerFrameBones[role] = createWorldAlignedAxes(node, node.quaternion);
}
const frameRig = { bones: mixerFrameBones, isHumanoidRig: true, baseY: 0, baseRotY: 0 };
const frameController = {
  actions: {}, currentRole: 'idle', oneshotUntil: 0,
  play(role) { this.currentRole = role; },
};
probe().setMixerTestRig({
  root: mixerFrameRoot,
  rig: frameRig,
  testMixer: { update() {} },
  controller: frameController,
  archetype: { archetype: 'humanoid', subtype: 'human_vrm', features: {} },
});
const runMixerFrameGesture = (name, authored = false, trackedRole = 'armR') => {
  frameController.actions = authored ? { [name]: {} } : {};
  frameController.currentRole = 'idle'; frameController.oneshotUntil = 0;
  probe().state.actionName = ''; probe().state.actionUntil = 0; probe().state.sitting = false;
  probe().state.perched = false; probe().state.sleeping = false; probe().state.speaking = false;
  probe().state.moveSpeed = 0; probe().state.nodImpulse = 0; probe().state.shakeImpulse = 0;
  probe().state.nextAutoActionAt = 1e9; probe().state.nextIdleVariantAt = 1e9; probe().state.nextSaccadeAt = 1e9;
  const tracked = mixerFrameBones[trackedRole].node;
  const base = tracked.quaternion.clone();
  let peak = 0;
  mockMs = t * 1000;
  api.triggerAction(name, 0.8);
  for (let i = 0; i < 24; i++) {
    t += 0.05; mockMs = t * 1000; probe().stepLiveness(t, 0.05);
    peak = Math.max(peak, base.angleTo(tracked.quaternion));
  }
  const settled = base.angleTo(tracked.quaternion);
  return { peak, settled, finalRole: frameController.currentRole };
};
const mixerFrameGestureProbe = {
  wave: runMixerFrameGesture('wave', false, 'armR'),
  stretch: runMixerFrameGesture('stretch', false, 'armR'),
  thumbs: runMixerFrameGesture('thumbs', false, 'armR'),
  crouch: runMixerFrameGesture('crouch', false, 'shinL'),
  bow: runMixerFrameGesture('bow', false, 'spine'),
  lookAround: runMixerFrameGesture('look_around', false, 'head'),
  present: runMixerFrameGesture('present', false, 'armR'),
  think: runMixerFrameGesture('think', false, 'head'),
  nod: runMixerFrameGesture('nod', false, 'head'),
  shake: runMixerFrameGesture('shake', false, 'head'),
  authoredWave: runMixerFrameGesture('wave', true, 'armR'),
  authoredStretch: runMixerFrameGesture('stretch', true, 'armR'),
  authoredThumbs: runMixerFrameGesture('thumbs', true, 'armR'),
  authoredCrouch: runMixerFrameGesture('crouch', true, 'shinL'),
};
const smoothingAtRate = (hz) => {
  const key = `rateProbe:${hz}`;
  delete probe().poseCur[key];
  const dt = 1 / hz;
  let value = probe().smoothPoseVal(key, 1, dt, 8, true);
  for (let i = 0; i < hz; i++) value = probe().smoothPoseVal(key, 0, dt, 8, false);
  return value;
};
const smoothingRateProbe = {
  at30: smoothingAtRate(30), at60: smoothingAtRate(60), at120: smoothingAtRate(120),
  gaze30: (() => { let x = 1; for (let i = 0; i < 30; i++) x += (0 - x) * probe().dampingAlpha(1 / 30, 10); return x; })(),
  gaze60: (() => { let x = 1; for (let i = 0; i < 60; i++) x += (0 - x) * probe().dampingAlpha(1 / 60, 10); return x; })(),
  gaze120: (() => { let x = 1; for (let i = 0; i < 120; i++) x += (0 - x) * probe().dampingAlpha(1 / 120, 10); return x; })(),
};
const fingerNode = new THREE.Bone();
const fingerProbe = [{
  node: fingerNode,
  baseQuat: fingerNode.quaternion.clone(),
  localBendAxis: new THREE.Vector3(1, 0, 0),
  digit: 'index', phalanx: 1,
}];
const fingerState = { L: fingerProbe, R: [] };
const readFingerAngle = () => fingerNode.quaternion.angleTo(fingerProbe[0].baseQuat);
probe().stepFingerArticulation(fingerState, t, 0, 'idle', 0, { name: '', env: 0, phase: 0 }, 0.016, true);
const fingerIdleAngle = readFingerAngle();
probe().stepFingerArticulation(fingerState, t + 0.016, 0, 'open', 0, { name: 'wave', env: 1, phase: 0.5 }, 0.016, false);
const fingerWaveAngle = readFingerAngle();
probe().stepFingerArticulation(fingerState, t + 0.032, 0, 'idle', 0, { name: '', env: 0, phase: 1 }, 0.016, false);
const fingerReturnAngle = readFingerAngle();
const fingerTransitionProbe = {
  idle: fingerIdleAngle,
  wave: fingerWaveAngle,
  returned: fingerReturnAngle,
  waveStep: Math.abs(fingerWaveAngle - fingerIdleAngle),
  returnStep: Math.abs(fingerReturnAngle - fingerWaveAngle),
};
const runInterruptedMixerGesture = (interrupt) => {
  frameController.actions = {}; frameController.currentRole = 'idle'; frameController.oneshotUntil = 0;
  probe().state.actionName = ''; probe().state.actionUntil = 0; probe().state.sitting = false;
  probe().state.perched = false; probe().state.sleeping = false; probe().state.speaking = false;
  probe().state.moveSpeed = 0; probe().state.nextAutoActionAt = 1e9; probe().state.nextIdleVariantAt = 1e9;
  api.triggerAction('wave', 0.8);
  for (let i = 0; i < 5; i++) { t += 0.05; mockMs = t * 1000; probe().stepLiveness(t, 0.05); }
  if (interrupt === 'walk') api.setMoving(0.8, 0, 80);
  else if (interrupt === 'sit') api.setSitting(true);
  else if (interrupt === 'speech') api.setSpeaking(true, 0.7);
  for (let i = 0; i < 35; i++) { t += 0.05; mockMs = t * 1000; probe().stepLiveness(t, 0.05); }
  const env = probe().state.actionUntil <= t ? 0 : probe().activeActionEnvelope(t).env;
  return { env, role: frameController.currentRole, finite: mixerFrameBones.armR.node.quaternion.toArray().every(Number.isFinite) };
};
const interruptedGestureProbe = {
  walk: runInterruptedMixerGesture('walk'),
  sit: runInterruptedMixerGesture('sit'),
  speech: runInterruptedMixerGesture('speech'),
};
probe().state.nextAutoActionAt = 1e9;
probe().state.nextIdleVariantAt = 1e9;
probe().state.moveSpeed = 0.8;
probe().state.moveVx = 1.0;
t += 1 / 60; mockMs = t * 1000; probe().stepLiveness(t, 1 / 60);
const movingTurn = probe().state.moveYaw;
probe().state.moveSpeed = 0;
t += 1 / 60; mockMs = t * 1000; probe().stepLiveness(t, 1 / 60);
const stoppingTurn = probe().state.moveYaw;
const turnTransitionProbe = { movingTurn, stoppingTurn };

console.log(JSON.stringify({
  auroraProbe,
  drawProbe,
  sharedSleep,
  mixerFrameGestureProbe,
  fingerTransitionProbe,
  smoothingRateProbe,
  interruptedGestureProbe,
  turnTransitionProbe,
  generatedSitClipInfo,
  rejectedGeneratedSit,
  locomotionOnlyHasNoIdle,
  mixerSeatProbe,
  additiveStackAngle,
  additiveStackRestoreError,
  mixerImpulseFallbackProbe,
  mixerFallbackGestureProbe,
  mappedClipRoles,
  modelSummary,
  aria: {
    hipsDrop: Number((hipsStand.y - hipsSit.y).toFixed(3)),
    kneeFwdDeltaZ: Number((kneeSit.z - kneeStand.z).toFixed(3)),
    tipOpenY: Number(tipOpen.y.toFixed(4)),
    tipThinkY: Number(tipThink.y.toFixed(4)),
  },
  android: {
    andrSitRole,
    andrHipsDrop: Number((andrHipsStand.y - andrHipsSit.y).toFixed(3)),
    baseChestUpZ: Number(baseChestUpZ.toFixed(3)),
    bowChestUpZ: Number(bowChestUpZ.toFixed(3)),
    afterBowChestUpZ: Number(afterBowChestUpZ.toFixed(3)),
    lookPosX: Number(lookPosX.toFixed(3)),
    lookNegX: Number(lookNegX.toFixed(3)),
  },
  synth: {
    arkitMouthSource: arkitRes.mouthSource,
    arkitMorphCount: arkitRes.morphCount,
    arkitMouthOpenIdx: arkitRes.mouthOpenIdx,
    arkitSmileIdx: arkitRes.smileIdx,
    arkitBlinkIdx: arkitRes.blinkIdx,
    jawMouthSource: jawFaceRig.mouthSource,
    hasJawBone: Boolean(jawFaceRig.jawBone),
    jawBoneAngle: Number(jawBoneAngle.toFixed(4)),
    jawMorphDriver: jawMorphRig.caps.jawDriver,
    jawMorphAngle: Number(jawMorphAngle.toFixed(4)),
    jawMorphWeight: Number(jawMorphWeight.toFixed(4)),
  },
  motionSummary,
}));
"""
    # Windows CreateProcess limits command lines to 32K; this probe is larger.
    r = subprocess.run([node, "--input-type=module", "-"], input=script,
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=45)
    assert r.returncode == 0, f"Node probe failed:\n{r.stderr}\n{r.stdout}"
    data = json.loads(r.stdout.strip().splitlines()[-1])

    assert set(data["sharedSleep"]) == {"aurora", "legacy", "aria-3d", "seed-san", "cat-cc0", "dragon-cc0"}
    for style, sleep in data["sharedSleep"].items():
        assert (sleep["entry"], sleep["settled"], sleep["waking"]) == (0, 32, 0), (style, sleep)
        assert sleep["unchangedDeadline"] and sleep["quiet"] and sleep["awake"], (style, sleep)
    draw = data["drawProbe"]
    assert (draw["runningQueue"], draw["hiddenQueue"], draw["visibleQueue"], draw["pausedQueue"]) == (1, 0, 1, 0)
    assert draw["snapshotDraws"] == draw["snapshotEncodes"] == 1 and 1_490_000 < draw["pixels"] <= 1_500_000
    aurora = data["auroraProbe"]
    stats = aurora["auroraStats"]
    assert stats["mode"] == "glb" and stats["subtype"] == "aurora_companion"
    assert all(stats["faceCapabilities"][key] for key in ("displayBlink", "speechCore", "emissiveVisor"))
    assert stats["mouthSource"] == "core-pulse" and not stats["autoRigged"]
    assert {"idle", "wave", "walk", "bow", "sit", "sleep"} <= set(stats["clips"])
    assert .7 < aurora["slowWaveScale"] < .73 and .4 < aurora["slowWaveTime"] < .45
    assert abs(aurora["fastWaveScale"] - 2 * aurora["slowWaveScale"]) < 1e-6
    assert aurora["restartedWaveTime"] == 0 and aurora["waveReturnedToIdle"]
    assert aurora["interruptedForSleep"] and aurora["heldSleep"] and aurora["wokeToIdle"]
    assert aurora["blockedBlink"] and aurora["acceptedBlink"]
    assert aurora["forcedBlinkPeak"] > .98 and aurora["forcedBlinkEnd"] == 0
    assert aurora["closedEye"] < .15 and aurora["speechGlow"] > aurora["restGlow"] * 1.3
    assert aurora["gazeMotion"] > .03 and aurora["wave"] > .35 and aurora["orbit"] > .45

    assert {"idle", "wave", "bow", "think", "stretch", "look_around", "present", "crouch", "sit", "sleep"}.issubset(set(data["mappedClipRoles"]))
    assert data["locomotionOnlyHasNoIdle"] is True
    turn = data["turnTransitionProbe"]
    assert 0 < turn["stoppingTurn"] < turn["movingTurn"] < 0.55, turn
    for event, result in data["interruptedGestureProbe"].items():
        assert result["env"] == 0, (event, result)
        assert result["finite"] is True, (event, result)
    smoothing = data["smoothingRateProbe"]
    values = [smoothing["at30"], smoothing["at60"], smoothing["at120"]]
    assert max(values) - min(values) < 1e-9, smoothing
    gaze = [smoothing["gaze30"], smoothing["gaze60"], smoothing["gaze120"]]
    assert max(gaze) - min(gaze) < 1e-9, smoothing
    finger_transition = data["fingerTransitionProbe"]
    assert finger_transition["waveStep"] < 0.08
    assert finger_transition["returnStep"] < 0.08
    frame_gestures = data["mixerFrameGestureProbe"]
    for gesture in ("wave", "stretch", "thumbs", "crouch"):
        assert frame_gestures[gesture]["peak"] > 0.2, (gesture, frame_gestures[gesture])
        assert frame_gestures[gesture]["settled"] < 1e-5, (gesture, frame_gestures[gesture])
    for gesture, threshold in (("bow", 0.05), ("lookAround", 0.05), ("present", 0.2), ("think", 0.025), ("nod", 0.025), ("shake", 0.05)):
        assert frame_gestures[gesture]["peak"] > threshold, (gesture, frame_gestures[gesture])
    for gesture in ("authoredWave", "authoredStretch", "authoredThumbs", "authoredCrouch"):
        assert frame_gestures[gesture]["peak"] < 1e-5, (gesture, frame_gestures[gesture])
    assert data["generatedSitClipInfo"]["name"] == "Noah_Auto_Sit"
    assert data["rejectedGeneratedSit"] == {"nonHumanoid": True, "incompleteSkeleton": True}
    assert data["generatedSitClipInfo"]["trackCount"] >= 6
    assert data["generatedSitClipInfo"]["thighBend"] > 0.5
    assert data["generatedSitClipInfo"]["shinBend"] > 0.5
    assert data["mixerSeatProbe"]["thighBend"] > 0.5
    assert data["mixerSeatProbe"]["shinBend"] > 0.5
    assert data["additiveStackAngle"] > 0.2
    assert data["additiveStackRestoreError"] < 1e-6
    impulse_fallback = data["mixerImpulseFallbackProbe"]
    assert impulse_fallback["missingClips"]["nod"] != 0
    assert impulse_fallback["missingClips"]["shake"] != 0
    assert impulse_fallback["authoredGestures"]["nod"] == 0
    assert impulse_fallback["authoredGestures"]["shake"] != 0
    assert impulse_fallback["authoredShake"]["shake"] == 0
    assert impulse_fallback["authoredShake"]["nod"] != 0
    assert impulse_fallback["availableButIdle"]["nod"] != 0
    assert impulse_fallback["availableButIdle"]["shake"] != 0
    fallback = data["mixerFallbackGestureProbe"]
    assert fallback["wave"]["envelope"]["waveLift"] > 0.9
    assert fallback["wave"]["peakAngles"]["armR"] > 0.5
    assert fallback["wave"]["peakAngles"]["foreR"] > 0.8
    assert fallback["wave"]["peakAngles"]["handR"] > 0.01
    assert fallback["stretch"]["envelope"]["stretchLift"] > 0.9
    assert fallback["thumbs"]["envelope"]["thumbsLift"] > 0.9
    assert fallback["thumbs"]["peakAngles"]["armR"] > 0.5
    assert fallback["thumbs"]["peakAngles"]["foreR"] > 0.8
    assert fallback["thumbs"]["peakAngles"]["handR"] > 0.1
    assert fallback["crouch"]["envelope"]["crouchLift"] > 0.9
    assert fallback["crouch"]["peakAngles"]["hips"] > 0.15
    assert fallback["crouch"]["peakAngles"]["thighL"] > 0.3
    assert fallback["crouch"]["peakAngles"]["shinL"] > 0.5
    assert fallback["crouch"]["peakAngles"]["spine"] > 0.05
    assert fallback["authoredThumbs"]["envelope"]["thumbsLift"] == 0
    assert fallback["authoredThumbs"]["peakAngles"]["armR"] == 0
    assert fallback["authoredCrouch"]["envelope"]["crouchLift"] == 0
    assert fallback["authoredCrouch"]["peakAngles"]["thighL"] == 0
    assert fallback["waveAtStart"]["waveLift"] == 0
    assert fallback["waveAtEnd"]["waveLift"] == 0
    assert fallback["stretchAtEnd"]["stretchLift"] == 0
    assert fallback["missingSkeleton"]["stretchLift"] > 0.9
    assert fallback["stretch"]["peakAngles"]["armL"] > 0.8
    assert fallback["stretch"]["peakAngles"]["armR"] > 0.8
    assert fallback["stretch"]["peakAngles"]["foreL"] > 0.2
    assert fallback["stretch"]["peakAngles"]["foreR"] > 0.2
    for key in ("wave", "stretch", "authoredWave", "authoredStretch", "androidStretch", "fantasyStretch"):
        assert fallback[key]["restoreError"] < 1e-6
    assert fallback["authoredWave"]["envelope"]["waveLift"] == 0
    assert fallback["authoredWave"]["peakAngles"]["armR"] == 0
    assert fallback["authoredStretch"]["envelope"]["stretchLift"] == 0
    assert fallback["authoredStretch"]["peakAngles"]["armL"] == 0
    assert fallback["androidStretch"]["peakAngles"]["armL"] < fallback["stretch"]["peakAngles"]["armL"]
    assert fallback["fantasyStretch"]["peakAngles"]["armL"] > fallback["stretch"]["peakAngles"]["armL"]
    ms = data["modelSummary"]
    assert ms["android"]["archetype"] == "humanoid" and ms["android"]["subtype"] == "robot_humanoid"
    assert ms["android"]["mouthSource"] == "expressive-fallback"
    assert ms["android"]["fingerCount"] >= 12
    assert ms["android"]["motionProfile"]["mechanical"] is True
    assert ms["android"]["motionProfile"]["breath"] < 0.5
    assert ms["aria-3d"]["motionProfile"]["breath"] == 1.0
    assert ms["dragon-cc0"]["motionProfile"]["gesture"] > ms["aria-3d"]["motionProfile"]["gesture"]
    assert set(["idle", "walk", "sit", "wave", "dance"]).issubset(set(ms["android"]["clips"]))
    assert ms["android"]["shortSitClamped"] is True

    for vrm_style in ("aria-3d", "seed-san"):
        assert ms[vrm_style]["archetype"] == "humanoid"
        assert ms[vrm_style]["subtype"] == "human_vrm"
        assert ms[vrm_style]["mouthSource"] == "vrm-expr"
        assert ms[vrm_style]["fingerCount"] >= 20
    assert ms["seed-san"]["tailCount"] == 0  # hair_tail* не должен стать хвостом животного

    assert ms["cat-cc0"]["archetype"] == "animal" and ms["cat-cc0"]["subtype"] == "feline"
    assert ms["dragon-cc0"]["archetype"] == "fantasy" and ms["dragon-cc0"]["subtype"] == "dragon"
    assert ms["dragon-cc0"]["wingCount"] >= 4
    assert ms["orb-obj"]["archetype"] == "sphere" and ms["orb-obj"]["subtype"] == "energy_orb"
    assert ms["lamp-obj"]["archetype"] == "object" and ms["lamp-obj"]["subtype"] == "prop_device"

    aria = data["aria"]
    assert aria["hipsDrop"] > 0.25
    assert aria["kneeFwdDeltaZ"] > 0.20
    assert aria["tipThinkY"] < aria["tipOpenY"] - 0.015

    andr = data["android"]
    assert andr["andrSitRole"] == "sit"
    assert andr["andrHipsDrop"] > 0.04
    assert andr["bowChestUpZ"] > andr["baseChestUpZ"] + 0.35
    assert abs(andr["afterBowChestUpZ"] - andr["baseChestUpZ"]) < 0.05
    assert andr["lookPosX"] > 0.25 and andr["lookNegX"] < -0.25

    synth = data["synth"]
    assert synth["arkitMouthSource"] == "morph" and synth["arkitMorphCount"] == 1
    assert synth["arkitMouthOpenIdx"] >= 2 and synth["arkitSmileIdx"] >= 1 and synth["arkitBlinkIdx"] >= 1
    assert synth["jawMouthSource"] == "jaw-bone" and synth["hasJawBone"] is True
    assert synth["jawBoneAngle"] > 0.05
    assert synth["jawMorphDriver"] == "bone"
    assert synth["jawMorphAngle"] > 0.005 and synth["jawMorphWeight"] > 0.0

    motion = data["motionSummary"]
    assert set(motion) == {"android", "aria-3d", "seed-san", "cat-cc0", "dragon-cc0"}
    for style, result in motion.items():
        assert result["mouthPeak"] > 0.10, (style, result)
        assert result["speechHeadDelta"] > 0.002, (style, result)
        assert result["walkAdvance"] > 0.50, (style, result)
        assert result["lookHeadDelta"] > 0.001, (style, result)
    for style in ("android", "cat-cc0", "dragon-cc0"):
        assert motion[style]["walkRole"] == "walk", (style, motion[style])
    for style in ("android", "aria-3d", "seed-san"):
        seated = motion[style]["seatedMotion"]
        assert seated["supported"] is True, (style, seated)
        assert seated["sitSwingLeft"] > 0.008 and seated["sitSwingRight"] > 0.008, (style, seated)
        assert seated["perchSwingLeft"] > 0.02 and seated["perchSwingRight"] > 0.02, (style, seated)
        assert seated["sitSwingLeft"] < 0.35 and seated["sitSwingRight"] < 0.35, (style, seated)
        assert seated["perchSwingLeft"] < 0.45 and seated["perchSwingRight"] < 0.45, (style, seated)
        assert seated["transitionMaxStep"] < 0.12, (style, seated)
    assert motion["aria-3d"]["waveHipDelta"] > 0.005
    assert motion["cat-cc0"]["talkRole"] == "bite"
    assert motion["cat-cc0"]["jawClipDelta"] > 0.01
    assert motion["dragon-cc0"]["talkRole"] != "bite"  # Headbutt is not a speech clip.


def _write_fake_glb(path: Path, node_names: list[str], morph_names: list[str] | None = None, clip_names: list[str] | None = None) -> None:
    gltf: dict = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": n} for n in node_names],
        "meshes": [{
            "name": "Body",
            "extras": {"targetNames": morph_names or []},
            "primitives": [],
        }],
        "animations": [{"name": c} for c in (clip_names or [])],
    }
    raw_json = json.dumps(gltf).encode("utf-8")
    pad = (4 - (len(raw_json) % 4)) % 4
    raw_json += b" " * pad
    # Минимальный валидный GLB (>= 10_000 байт для custom)
    bin_chunk = b"\x00" * 10_240
    total_len = 12 + 8 + len(raw_json) + 8 + len(bin_chunk)
    hdr = struct.pack("<3I", 0x46546C67, 2, total_len)
    j_hdr = struct.pack("<2I", len(raw_json), 0x4E4F534A)
    b_hdr = struct.pack("<2I", len(bin_chunk), 0x004E4942)
    path.write_bytes(hdr + j_hdr + raw_json + b_hdr + bin_chunk)


def _write_sphere_obj(path: Path) -> None:
    lines = ["o CrystalSphere\n"]
    segs, rings = 16, 12
    for r in range(rings + 1):
        phi = math.pi * r / rings
        for s in range(segs):
            th = 2 * math.pi * s / segs
            x = math.sin(phi) * math.cos(th)
            y = math.cos(phi)
            z = math.sin(phi) * math.sin(th)
            lines.append(f"v {x:.5f} {y:.5f} {z:.5f}\n")
    for r in range(rings):
        for s in range(segs):
            a = r * segs + s + 1
            b = r * segs + ((s + 1) % segs) + 1
            c = (r + 1) * segs + s + 1
            d = (r + 1) * segs + ((s + 1) % segs) + 1
            lines.append(f"f {a} {c} {b}\nf {b} {c} {d}\n")
    txt = "".join(lines)
    if len(txt) < 11_000:
        txt += "# pad\n" * ((11_000 - len(txt)) // 6 + 1)
    path.write_text(txt, encoding="utf-8")


def test_avatar_lib_obj_support_and_metadata_inspection(tmp_path, monkeypatch):
    from noah.ui import avatar_lib as alib

    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "avatars" / "manifest.json")

    # 1. Валидный OBJ сфера и валидный GLB с морфами сразу style_ready + Web3D
    orb = tmp_path / "orb.obj"
    _write_sphere_obj(orb)
    entry_orb = alib.register_custom(orb)
    assert entry_orb["format"] == "obj"
    assert alib.is_valid_3d_geometry_file(alib.custom_path("orb")) is True
    assert alib.style_ready("orb") is True
    assert alib.set_active("orb") is True
    meta_orb = alib.inspect_model_metadata(alib.custom_path("orb"), "orb")
    assert meta_orb["archetype"] == "sphere"

    dog_glb = tmp_path / "puppy.glb"
    _write_fake_glb(dog_glb, ["Dog_Root", "Neck", "Head", "Jaw", "Tail_01"], morph_names=["mouthOpen", "smile"], clip_names=["Idle", "Walk"])
    alib.register_custom(dog_glb)
    assert alib.style_ready("puppy") is True
    meta_dog = alib.inspect_model_metadata(alib.custom_path("puppy"), "puppy")
    assert meta_dog["archetype"] == "animal" and meta_dog["subtype"] == "canine"
    assert meta_dog["mouth_source"] == "morph"

    # 2. Невалидный GLB из нулей не считается готовым к Web3D
    zero_glb = tmp_path / "broken.glb"
    zero_glb.write_bytes(b"\x00" * 15_000)
    alib.register_custom(zero_glb)
    assert alib.is_valid_3d_geometry_file(alib.custom_path("broken")) is False
    assert alib.style_ready("broken") is False

    # 3. Web3DAssetServer разрешает .obj
    assert ".obj" in alib._WEB3D_MODEL_EXTS
    assert alib._WEB3D_MIME[".obj"].startswith("text/plain")
    srv = alib.Web3DAssetServer()
    resolved = srv._resolve_target("/models/custom/orb.obj")
    assert resolved is not None and resolved.name == "orb.obj"


def test_avatar_py_sitting_perching_actions_and_panel_studio_crlf():
    av_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    for sym in (
        "archetypeDetected",
        "def set_sitting(",
        "def is_sitting(",
        "def archetype_info(",
        "def _push_web3d_sitting(",
        "def _push_web3d_perched(",
        '"sit_toggle"',
        '"look_around"',
        '"present"',
        '".obj"',
    ):
        assert sym in av_src, f"Отсутствует {sym} в noah/ui/avatar.py"

    raw_panel = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert b"\r\n" in raw_panel and raw_panel.count(b"\n") == raw_panel.count(b"\r\n")
    from tests.panel_source import panel_implementation_source
    panel_txt = panel_implementation_source()
    ast.parse(panel_txt)
    for sym in (
        "self.avp_arch_lbl",
        "def _format_archetype_summary(",
        "def _on_preview_archetype_detected(",
        "def _avatar_test_sleep(",
        "def _avatar_reset_orbit(",
        "react_to_reply(",
        "waiting_confirm",
        '"sit_toggle"',
        '"bow"',
        '"look_around"',
        '"present"',
        '"shake"',
    ):
        assert sym in panel_txt, f"Отсутствует {sym} в noah/ui/panel.py"


def test_web3d_round2_springs_robo_arm_shake_perched_and_lighting_with_node():
    node = _node_bin()
    if not node:
        pytest.skip("Node.js не установлен в среде теста")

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
let mockMs = 0;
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
globalThis.performance = { now: () => mockMs };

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
  + '\nglobalThis.__PROBE_R2__ = () => ({ vrmRig, glbRig, roboArmRig, secondarySprings, rimLight, keyLight, currentVrm, activeRoot, state, stepLiveness });\n';

vm.runInThisContext(rawSrc, { filename: 'scene.js' });
const api = globalThis.window.NoahAvatarAPI;
const probe = globalThis.__PROBE_R2__;
let t = 0.0;
const step = (dt, n) => { for (let i = 0; i < n; i++) { t += dt; mockMs = t * 1000; probe().stepLiveness(t, dt); } };

// 1. Seed-san: robo arm + secondary springs
const resSeed = await api.setStyle('seed-san');
const stSeed = api.getStats();
step(0.03, 5);
const roboQ0 = probe().roboArmRig.upper.node.quaternion.toArray();
api.triggerAction('wave', 2.0);
step(0.03, 18);
const roboQWave = probe().roboArmRig.upper.node.quaternion.toArray();
const spring0 = probe().secondarySprings[0].rec.node.quaternion.toArray();
api.setMoving(0.85, 0.0, 95);
step(0.03, 25);
const springMove = probe().secondarySprings[0].rec.node.quaternion.toArray();
api.setMoving(0, 0, 0);

// 2. Aria-3d: VRM spring wind + perched leg kick + shake + lighting + eye contact
const resAria = await api.setStyle('aria-3d');
const stAria = api.getStats();
api.setMoving(0.7, 0.0, 80);
step(0.03, 8);
const joints = Array.from(probe().currentVrm.springBoneManager.joints);
const windJoint = joints.find((j) => j.settings && j.settings.gravityPower > 0.01);
const windMoved = windJoint ? Math.abs(windJoint.settings.gravityDir.x) + Math.abs(windJoint.settings.gravityDir.z) : 0;
api.setMoving(0, 0, 0);

api.setState('idle');
step(0.03, 15);
api.setPerched(true);
step(0.033, 45);
const shinA = probe().vrmRig.bones.shinL.node.rotation.x;
step(0.033, 22);
const shinB = probe().vrmRig.bones.shinL.node.rotation.x;
api.setPerched(false);
step(0.033, 30);

const headYaw0 = probe().vrmRig.bones.head.node.rotation.y;
api.triggerShake();
step(0.025, 3);
const headYawShake = probe().vrmRig.bones.head.node.rotation.y;

const vrmArmBase = probe().vrmRig.bones.armR.node.quaternion.clone();
const vrmForeBase = probe().vrmRig.bones.foreR.node.quaternion.clone();
const vrmThumbFinger = probe().vrmRig.fingers.R.find((f) => f.digit === 'thumb' && f.phalanx === 2);
const vrmIndexFinger = probe().vrmRig.fingers.R.find((f) => f.digit === 'index' && f.phalanx === 2);
api.triggerAction('thumbs', 0.8);
step(0.04, 6);
const thumbFlex = vrmThumbFinger ? vrmThumbFinger.baseQuat.angleTo(vrmThumbFinger.node.quaternion) : 0;
const indexFlex = vrmIndexFinger ? vrmIndexFinger.baseQuat.angleTo(vrmIndexFinger.node.quaternion) : 0;
const thumbsMotion = Math.max(
  vrmArmBase.angleTo(probe().vrmRig.bones.armR.node.quaternion),
  vrmForeBase.angleTo(probe().vrmRig.bones.foreR.node.quaternion),
);
step(0.04, 18);

const rimBefore = probe().rimLight.intensity;
api.setHovered(true);
api.setState('acting');
step(0.033, 25);
const rimAfter = probe().rimLight.intensity;
const rimColorHex = probe().rimLight.color.getHexString();

// 3. Android: shake atop mixer
await api.setStyle('android', '/builtin-models/robot-expressive.glb');
step(0.03, 15);
const androidHead0 = probe().glbRig.bones.head.node.rotation.y;
api.triggerShake();
step(0.025, 4);
const androidHeadShake = probe().glbRig.bones.head.node.rotation.y;

console.log(JSON.stringify({
  seed: { ok: resSeed.ok, hasRoboArm: stSeed.hasRoboArm, springCount: stSeed.springCount, roboQ0, roboQWave, spring0, springMove },
  aria: { ok: resAria.ok, springCount: stAria.springCount, windMoved, shinA, shinB, shinDiff: Math.abs(shinA - shinB), headYaw0, headYawShake, shakeDiff: Math.abs(headYawShake - headYaw0), thumbsMotion, thumbFlex, indexFlex, rimBefore, rimAfter, rimColorHex },
  android: { androidHead0, androidHeadShake, shakeDelta: Math.abs(androidHeadShake - androidHead0) }
}));
""";

    proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])

    seed = data["seed"]
    assert seed["ok"] is True
    assert seed["hasRoboArm"] is True
    assert seed["springCount"] >= 20
    assert any(abs(a - b) > 0.005 for a, b in zip(seed["roboQ0"], seed["roboQWave"]))
    assert any(abs(a - b) > 0.005 for a, b in zip(seed["spring0"], seed["springMove"]))

    aria = data["aria"]
    assert aria["ok"] is True
    assert aria["springCount"] >= 50
    assert aria["windMoved"] > 0.01
    assert aria["shinDiff"] > 0.05
    assert aria["shakeDiff"] > 0.08
    assert aria["thumbsMotion"] > 0.15
    assert aria["thumbFlex"] < aria["indexFlex"], aria
    assert aria["rimAfter"] > aria["rimBefore"]
    assert aria["rimColorHex"] != "38bdf8"

    android = data["android"]
    assert android["shakeDelta"] > 0.02


def test_avatar_effects_reply_reaction_and_avatar_round2(tmp_path):
    from noah.avatar_effects import classify_reply_reaction

    # 1. classify_reply_reaction
    emo, act, dur = classify_reply_reaction("Не удалось подключиться: timeout error", ok=False)
    assert emo == "alert" and act == "shake" and dur >= 2.0

    emo, act, _ = classify_reply_reaction("Привет! Чем помочь сегодня?")
    assert emo == "happy" and act == "wave"

    emo, act, _ = classify_reply_reaction("Готово! Все тесты успешно выполнены.")
    assert emo == "happy" and act == "nod"

    emo, act, _ = classify_reply_reaction("Уточните, пожалуйста, какой файл выбрать?")
    assert emo == "curious" and act == ""

    # 2. Avatar Round 2 (без системного libGL через лёгкий PySide6-stub, как в test_avatar_studio_upgrade)
    saved = {
        k: sys.modules.get(k)
        for k in ("PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "noah.ui.avatar")
    }
    try:
        ps_mod = types.ModuleType("PySide6")
        qt_core = types.ModuleType("PySide6.QtCore")
        qt_gui = types.ModuleType("PySide6.QtGui")
        qt_widgets = types.ModuleType("PySide6.QtWidgets")

        class _Qt:
            FramelessWindowHint = 1
            WindowStaysOnTopHint = 2
            Tool = 4
            WindowDoesNotAcceptFocus = 8
            WA_TranslucentBackground = 10
            WA_NoSystemBackground = 11
            WA_OpaquePaintEvent = 12
            WA_TransparentForMouseEvents = 13
            NoPen = 0
            NoBrush = 0
            transparent = 0

        class _Sig:
            def __init__(self, *_a):
                pass
            def emit(self, *_a):
                pass
            def connect(self, *_a):
                pass

        class _Timer:
            def __init__(self, *_a):
                self.timeout = _Sig()
            def start(self, *_a):
                pass
            def stop(self):
                pass
            def isActive(self):
                return False

        class _Widget:
            def __init__(self, *_a):
                self._w, self._h = 160, 160
            def setWindowFlags(self, *_a): pass
            def setAttribute(self, *_a): pass
            def setAutoFillBackground(self, *_a): pass
            def setFixedSize(self, w, h): self._w, self._h = w, h
            def width(self): return self._w
            def height(self): return self._h
            def rect(self): return (0, 0, self._w, self._h)
            def update(self): pass
            def enterEvent(self, *_a): pass
            def leaveEvent(self, *_a): pass
            def setMask(self, *_a): pass
            def clearMask(self): pass

        drawn_calls = []

        class _Color:
            def __init__(self, *a): self.args = a
            def setAlphaF(self, v): self.alpha = v

        class _Font:
            def setPixelSize(self, s): pass
            def setBold(self, b): pass

        class _Painter:
            CompositionMode_Source = 1
            CompositionMode_SourceOver = 2
            SmoothPixmapTransform = 3
            Antialiasing = 4
            def __init__(self, *_a): pass
            def setCompositionMode(self, *_a): pass
            def fillRect(self, *_a): pass
            def setRenderHint(self, *_a): pass
            def save(self): pass
            def restore(self): pass
            def translate(self, *_a): pass
            def rotate(self, *_a): pass
            def scale(self, *_a): pass
            def setClipPath(self, *_a): pass
            def setClipping(self, *_a): pass
            def drawPixmap(self, *_a): drawn_calls.append("pixmap")
            def setPen(self, *_a): pass
            def setBrush(self, *_a): pass
            def drawRoundedRect(self, *_a): drawn_calls.append("rect")
            def drawPath(self, *_a): drawn_calls.append("glow")
            def font(self): return _Font()
            def setFont(self, *_a): pass
            def drawText(self, _pt, txt): drawn_calls.append(f"text:{txt}")
            def isActive(self): return True
            def end(self): pass

        class _Path:
            def addRoundedRect(self, *_a): pass

        class _Region:
            Ellipse = 1
            def __init__(self, *_a): pass

        class _PM:
            def __init__(self, *_a): pass
            def isNull(self): return False
            def rect(self): return (0, 0, 80, 80)

        qt_core.Qt = _Qt
        qt_core.QPoint = lambda x=0, y=0: (x, y)
        qt_core.QPointF = lambda x=0, y=0: (x, y)
        qt_core.QRectF = lambda *a: a
        qt_core.QTimer = _Timer
        qt_core.Signal = _Sig
        qt_gui.QColor = _Color
        qt_gui.QPainter = _Painter
        qt_gui.QPen = lambda *a: a
        qt_gui.QBrush = lambda *a: a
        qt_gui.QLinearGradient = object
        qt_gui.QPainterPath = _Path
        qt_gui.QRegion = _Region
        qt_gui.QPixmap = _PM
        qt_gui.QRadialGradient = object
        qt_widgets.QWidget = _Widget
        qt_widgets.QMenu = object
        qt_widgets.QApplication = object

        ps_mod.QtCore = qt_core
        ps_mod.QtGui = qt_gui
        ps_mod.QtWidgets = qt_widgets
        sys.modules["PySide6"] = ps_mod
        sys.modules["PySide6.QtCore"] = qt_core
        sys.modules["PySide6.QtGui"] = qt_gui
        sys.modules["PySide6.QtWidgets"] = qt_widgets
        sys.modules.pop("noah.ui.avatar", None)

        import noah.ui.avatar as av_mod

        av = av_mod.Avatar(style="aria-3d", size=140, renderer="qpainter", roaming=False, perching=False)
        js_calls = []
        av._run_js = lambda code, _cb=None: js_calls.append(code)
        av._portrait = _PM()

        emo_r, act_r, _ = av.react_to_reply("Ошибка: файл не найден", ok=False)
        assert emo_r == "alert" and act_r == "shake"
        assert av.emotion == "alert"
        assert any("triggerShake" in c for c in js_calls)

        av.trigger_shake()
        assert av._tilt_deg < 0

        av.enterEvent(None)
        assert av._hovered is True
        assert any("setHovered(true)" in c for c in js_calls)

        av.set_sleep(True)
        assert av._sleeping is True
        av._draw_portrait_2d(_PM(), 10.0, 0.0, 0.0)
        assert "rect" in drawn_calls
        assert any(c.startswith("text:Z") or c.startswith("text:z") for c in drawn_calls)

        av.leaveEvent(None)
        assert av._hovered is False
        assert any("setHovered(false)" in c for c in js_calls)

        av.react_to_reply("Готово, задача выполнена!", ok=True)
        assert av._sleeping is False
        assert av.emotion == "happy"
        assert any("triggerNod" in c for c in js_calls)
    finally:
        sys.modules.pop("noah.ui.avatar", None)
        for k in list(sys.modules):
            if k.startswith("PySide6"):
                sys.modules.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v


def test_lowpoly_silhouette_humanoid_autorig_without_name_hint():
    node = _node_bin()
    if not node:
        pytest.skip("Node.js не установлен в среде теста")

    script = r"""
import { registerHooks } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';

const root = __ROOT__;
const vendorDir = path.join(root, 'noah/ui/web3d/vendor');
const mapAlias = new Map([
  ['three', path.join(vendorDir, 'three.module.js')],
  ['three/addons/', path.join(vendorDir, 'jsm/')],
  ['@pixiv/three-vrm', path.join(vendorDir, 'three-vrm.module.min.js')],
]);
registerHooks({
  resolve(s, c, n) {
    for (const [k, t] of mapAlias) {
      if (s === k) return n(pathToFileURL(t).href, c);
      if (k.endsWith('/') && s.startsWith(k)) return n(pathToFileURL(path.join(t, s.slice(k.length))).href, c);
    }
    return n(s, c);
  }
});

const THREE = await import('three');
const src = fs.readFileSync(path.join(root, 'noah/ui/web3d/scene.js'), 'utf8')
  .replace(/^import .*$/gm, '');
const ctx = {
  THREE,
  GLTFLoader: function(){ this.register = () => {}; },
  VRMLoaderPlugin: function(){},
  VRMUtils: {},
  console, Math, Number, String, Boolean, Array, Object, Map, Set, Float32Array, Uint16Array, Uint8Array,
  URL, URLSearchParams, performance,
  window: { innerWidth: 320, innerHeight: 320, devicePixelRatio: 1, location: { search: '' }, addEventListener: () => {} },
  document: { getElementById: () => null, createElement: () => ({ getContext: () => null, style: {} }) },
  navigator: {}, requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setTimeout, clearTimeout,
};
ctx.window.window = ctx.window; ctx.window.THREE = THREE; ctx.self = ctx.window;
vm.createContext(ctx);
vm.runInContext(src, ctx);

const grp = new THREE.Group();
grp.name = 'UnnamedMeshGroup_01';
const addBox = (cx, cy, cz, sx, sy, sz) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz));
  m.position.set(cx, cy, cz);
  grp.add(m);
};
addBox(0, 1.56, 0, 0.22, 0.24, 0.22);
addBox(0, 1.40, 0, 0.09, 0.10, 0.09);
addBox(0, 1.12, 0, 0.34, 0.48, 0.20);
addBox(0.29, 1.06, 0.02, 0.12, 0.50, 0.12);
addBox(-0.29, 1.06, 0.02, 0.12, 0.50, 0.12);
addBox(0.11, 0.44, 0, 0.14, 0.84, 0.16);
addBox(-0.11, 0.44, 0, 0.14, 0.84, 0.16);

const cls = ctx.classifyLoadedModel(grp, { url: 'http://127.0.0.1/custom.glb', styleHint: 'custom' });
if (cls.archetype !== 'humanoid' || !cls.shouldAutoRigHumanoid) {
  throw new Error('Expected humanoid + shouldAutoRigHumanoid, got: ' + JSON.stringify(cls));
}
const rigOk = ctx.autoRigStaticHumanoid(grp);
if (!rigOk) throw new Error('autoRigStaticHumanoid failed');
console.log(JSON.stringify({ ok: true, cls: cls.archetype, rigOk }));
""".replace("__ROOT__", json.dumps(str(ROOT)))

    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert '"ok":true' in proc.stdout or '"ok": true' in proc.stdout


