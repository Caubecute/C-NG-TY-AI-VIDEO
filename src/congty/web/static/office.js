// Văn phòng 3D: ES module, app.js chỉ import() khi mở trang Văn phòng lần đầu.
import * as THREE from "./three.module.min.js";
import { OrbitControls } from "./OrbitControls.js";

const S = {
  box: null, hooks: null, renderer: null, scene: null, camera: null, controls: null,
  active: false, frame: 0,
};

function webglOk() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch (e) {
    return false;
  }
}

export function mount(box, hooks) {
  if (!webglOk()) return false;
  S.box = box;
  S.hooks = hooks;
  S.renderer = new THREE.WebGLRenderer({ antialias: true });
  S.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  S.scene = new THREE.Scene();
  S.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 400);
  S.camera.position.set(0, 30, 30);
  S.controls = new OrbitControls(S.camera, S.renderer.domElement);
  box.replaceChildren(S.renderer.domElement);
  return true;
}

export function update(snap) { /* Task 3 */ }

export function resetView() { /* Task 3 */ }

export function setActive(on) { S.active = !!on; }
