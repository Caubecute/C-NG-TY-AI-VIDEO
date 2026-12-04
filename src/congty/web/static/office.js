// Văn phòng 3D: ES module, app.js chỉ import() khi mở trang Văn phòng lần đầu.
// Dữ liệu lấy từ snap.office (phòng, phòng của thợ, phòng của dự án) + snap.leader/workers.
// Chữ do người/AI viết chỉ vào trang qua textContent.
import * as THREE from "./three.module.min.js";
import { OrbitControls } from "./OrbitControls.js";

/* ================================================================ hằng số */
const ROOM_W = 10, ROOM_D = 8, CEO_W = 14, CEO_D = 9, GAP = 1.6;
const WALL_H = 0.9, WALL_T = 0.18;
const WALK_MS = 1500;
const TASK_MAX = 40;
const KIND_COLOR = { claude: 0xd97757, codex: 0x10a37f, chatgpt: 0x10a37f, gemini: 0x4285f4 };
const ROOM_COLOR = { ceo: 0xf3e3c8, tool: 0xd9e1ec, lounge: 0xd8ecd9 };
const DEPT_COLORS = [0xe4ddf4, 0xf6dfe3, 0xdcebf5, 0xf5ecd2, 0xe0f0ea, 0xefe0d6];
const STATUS_CLASS = { dang_lam: "vp-lam", ranh: "vp-ranh", het_han_muc: "vp-het" };

const S = {
  box: null, hooks: null, renderer: null, scene: null, camera: null, controls: null,
  labels: null, card: null, cardFor: null,
  home: { pos: new THREE.Vector3(), target: new THREE.Vector3() },
  active: false, raf: 0, roomsKey: "", rooms: new Map(), avatars: new Map(),
  snap: null, reduce: false, clock: new THREE.Clock(),
  seats: new Map(),   // id phòng -> Map(id thợ -> số ghế): giữ ghế khi người khác ra vào
  cardSig: null, cardTask: null,
};

/* ================================================================ bố cục (thuần, test gọi trực tiếp) */
/** Xếp phòng theo lưới: phòng CEO to ở hàng đầu giữa, còn lại chia đều 2 hàng. Tâm cảnh ở gốc tọa độ. */
export function layoutRooms(rooms) {
  const ceo = rooms.filter((r) => r.kind === "ceo");
  const rest = rooms.filter((r) => r.kind !== "ceo");
  const cols = Math.max(1, Math.ceil(rest.length / (rest.length > 3 ? 2 : 1)));
  const gridW = cols * ROOM_W + (cols - 1) * GAP;
  const out = new Map();
  let top = 0;
  ceo.forEach((r, i) => {
    out.set(r.id, { id: r.id, x: (i - (ceo.length - 1) / 2) * (CEO_W + GAP), z: top + CEO_D / 2, w: CEO_W, d: CEO_D });
  });
  if (ceo.length) top += CEO_D + GAP;
  rest.forEach((r, i) => {
    const row = Math.floor(i / cols), col = i % cols;
    out.set(r.id, { id: r.id, x: -gridW / 2 + col * (ROOM_W + GAP) + ROOM_W / 2,
      z: top + row * (ROOM_D + GAP) + ROOM_D / 2, w: ROOM_W, d: ROOM_D });
  });
  const list = rooms.map((r) => out.get(r.id));
  let minZ = Infinity, maxZ = -Infinity, minX = Infinity, maxX = -Infinity;
  for (const r of list) {
    minZ = Math.min(minZ, r.z - r.d / 2); maxZ = Math.max(maxZ, r.z + r.d / 2);
    minX = Math.min(minX, r.x - r.w / 2); maxX = Math.max(maxX, r.x + r.w / 2);
  }
  const cz = (minZ + maxZ) / 2, cx = (minX + maxX) / 2;
  return list.map((r) => ({ ...r, x: round2(r.x - cx), z: round2(r.z - cz) }));
}

/** Chỗ đứng thứ `index` trong phòng: lưới 3 cột × 3 hàng (giữa, trước, sau), quá 9 người thì lệch dần. */
export function seatFor(rect, index) {
  const i = Math.max(0, Math.floor(index));
  const col = i % 3, row = Math.floor(i / 3) % 3, lap = Math.floor(i / 9);
  const step = Math.min(1.9, rect.d / 4.2);
  return {
    x: round2(rect.x - rect.w / 2 + (col + 1) * rect.w / 4 + lap * 0.35),
    z: round2(rect.z + [0.3, 0.3 + step, 0.3 - step][row] + lap * 0.35),
  };
}

function round2(n) { return Math.round(n * 100) / 100; }

/* ================================================================ dựng cảnh */
function webglOk() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch (e) {
    return false;
  }
}

function mat(color, extra) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0.02, ...extra });
}

function boxMesh(w, h, d, material, x, y, z) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
  m.position.set(x, y, z);
  m.castShadow = true;
  m.receiveShadow = true;
  return m;
}

export function mount(box, hooks) {
  if (!webglOk()) return false;
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  } catch (e) {
    return false;
  }
  S.box = box;
  S.hooks = hooks || {};
  S.renderer = renderer;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.domElement.setAttribute("aria-hidden", "true");

  S.scene = new THREE.Scene();
  S.scene.add(new THREE.HemisphereLight(0xfff7ec, 0xb8c2d0, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.5);
  sun.position.set(-18, 34, 22);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -40, right: 40, top: 40, bottom: -40, near: 1, far: 100 });
  S.scene.add(sun);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), mat(0xe9edf2));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  S.scene.add(ground);

  S.camera = new THREE.PerspectiveCamera(28, 1, 0.5, 800);
  S.controls = new OrbitControls(S.camera, renderer.domElement);
  Object.assign(S.controls, {
    enableDamping: true, dampingFactor: 0.08, minPolarAngle: 0.25, maxPolarAngle: 1.2,
    screenSpacePanning: false,
  });
  S.controls.addEventListener("start", () => { S.moved = true; });

  S.labels = document.createElement("div");
  S.labels.className = "vp-nhan-lop";
  S.card = document.createElement("div");
  S.card.id = "vp-the";
  S.card.className = "vp-the";
  S.card.hidden = true;
  S.card.setAttribute("role", "dialog");
  box.replaceChildren(renderer.domElement, S.labels, S.card);

  const mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  S.reduce = !!(mq && mq.matches);
  if (mq && mq.addEventListener) mq.addEventListener("change", (e) => { S.reduce = e.matches; });

  const resize = () => {
    const w = Math.max(1, box.clientWidth), h = Math.max(1, box.clientHeight);
    renderer.setSize(w, h, false);
    S.camera.aspect = w / h;
    S.camera.updateProjectionMatrix();
    fitCamera(null);
    if (!S.raf) drawOnce();
  };
  if (window.ResizeObserver) new ResizeObserver(resize).observe(box);
  else window.addEventListener("resize", resize);
  resize();
  document.addEventListener("visibilitychange", syncLoop);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeCard(); });
  document.addEventListener("pointerdown", (e) => {
    if (S.card.hidden) return;
    if (S.card.contains(e.target) || (e.target.closest && e.target.closest(".vp-nhan"))) return;
    closeCard();
  });
  return true;
}

/** Phòng: sàn + tường thấp 3 mặt (mặt trước để trống làm cửa) + đồ đạc theo loại. */
function buildRoom(room, rect, index) {
  const g = new THREE.Group();
  g.position.set(rect.x, 0, rect.z);
  const baseColor = room.kind === "dept" ? DEPT_COLORS[index % DEPT_COLORS.length] : ROOM_COLOR[room.kind] || 0xe5e9ef;
  const floorMat = mat(baseColor, { emissive: new THREE.Color(0xfff2c8), emissiveIntensity: 0 });
  const floor = boxMesh(rect.w, 0.16, rect.d, floorMat, 0, 0.08, 0);
  floor.castShadow = false;
  g.add(floor);
  const wallMat = mat(0xfafbfc);
  g.add(boxMesh(rect.w, WALL_H, WALL_T, wallMat, 0, WALL_H / 2, -rect.d / 2 + WALL_T / 2));
  g.add(boxMesh(WALL_T, WALL_H, rect.d, wallMat, -rect.w / 2 + WALL_T / 2, WALL_H / 2, 0));
  g.add(boxMesh(WALL_T, WALL_H, rect.d, wallMat, rect.w / 2 - WALL_T / 2, WALL_H / 2, 0));
  const front = (rect.w - 2.4) / 2;  // cửa rộng 2.4 ở giữa mặt trước
  g.add(boxMesh(front, WALL_H * 0.5, WALL_T, wallMat, -rect.w / 2 + front / 2, WALL_H * 0.25, rect.d / 2 - WALL_T / 2));
  g.add(boxMesh(front, WALL_H * 0.5, WALL_T, wallMat, rect.w / 2 - front / 2, WALL_H * 0.25, rect.d / 2 - WALL_T / 2));

  const screens = [];
  const wood = mat(0xc8a27a), dark = mat(0x2b3440);
  if (room.kind === "ceo") {
    g.add(boxMesh(6.5, 0.18, 2.2, wood, 0, 0.95, -0.6));
    g.add(boxMesh(5.8, 0.85, 1.4, mat(0xa47e57), 0, 0.45, -0.6));
    for (const sx of [-2.4, -0.8, 0.8, 2.4]) {
      g.add(boxMesh(0.8, 0.5, 0.8, mat(0x5b6675), sx, 0.3, -2.3));
    }
    const tv = boxMesh(4, 2, 0.12, dark, 0, 2.2, -rect.d / 2 + 0.3);
    g.add(tv);
    screens.push(tv);
  } else if (room.kind === "lounge") {
    const sofa = mat(0x6d8fb3);
    g.add(boxMesh(4.2, 0.55, 1.3, sofa, -1.6, 0.4, -rect.d / 2 + 1.4));
    g.add(boxMesh(4.2, 0.9, 0.35, sofa, -1.6, 0.75, -rect.d / 2 + 0.75));
    g.add(boxMesh(1.6, 0.4, 1.0, wood, -1.6, 0.3, -rect.d / 2 + 3.0));
    const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.35, 0.28, 0.6, 12), mat(0xb5734b));
    pot.position.set(rect.w / 2 - 1, 0.45, -rect.d / 2 + 1);
    const leaf = new THREE.Mesh(new THREE.IcosahedronGeometry(0.75, 0), mat(0x4f9d5d, { flatShading: true }));
    leaf.position.set(rect.w / 2 - 1, 1.35, -rect.d / 2 + 1);
    pot.castShadow = leaf.castShadow = true;
    g.add(pot, leaf);
    const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.6, 0.6, 1.4, 14), mat(0xdfe7ee));
    cup.position.set(rect.w / 2 - 1, 0.8, rect.d / 2 - 1.6);
    cup.castShadow = true;
    g.add(cup);
  } else {
    for (let i = 0; i < 3; i++) {
      const s = seatFor({ x: 0, z: 0, w: rect.w, d: rect.d }, i);
      g.add(boxMesh(2.0, 0.12, 1.0, wood, s.x, 0.9, s.z - 1.0));
      g.add(boxMesh(1.8, 0.8, 0.8, mat(0xb08a62), s.x, 0.45, s.z - 1.0));
      const scr = boxMesh(1.1, 0.7, 0.08, dark, s.x, 1.35, s.z - 1.35);
      g.add(scr);
      screens.push(scr);
    }
    if (room.kind === "tool") {
      const big = boxMesh(3.6, 1.8, 0.12, dark, 0, 2.0, -rect.d / 2 + 0.3);
      g.add(big);
      screens.push(big);
    }
  }
  // dấu "!" chờ duyệt
  const bang = new THREE.Group();
  const orange = mat(0xf08c1a, { emissive: new THREE.Color(0xf08c1a), emissiveIntensity: 0.5 });
  bang.add(boxMesh(0.32, 1.0, 0.32, orange, 0, 0.75, 0));
  const dot = new THREE.Mesh(new THREE.SphereGeometry(0.2, 12, 10), orange);
  bang.add(dot);
  bang.position.set(rect.w / 2 - 1.1, 2.4, -rect.d / 2 + 1.1);
  bang.visible = false;
  g.add(bang);

  for (const s of screens) s.material = mat(0x2b3440, { emissive: new THREE.Color(0x6fb6ff), emissiveIntensity: 0 });
  S.scene.add(g);

  const label = labelButton("vp-nhan vp-nhan-phong", () => openCard("room", room.id));
  label.dataset.room = room.id;
  const name = document.createElement("span");
  name.className = "vp-ten";
  name.textContent = room.name;
  const count = document.createElement("span");
  count.className = "vp-dem";
  const mark = document.createElement("span");
  mark.className = "vp-cham-than";
  mark.title = "Có dự án chờ duyệt";
  mark.hidden = true;
  label.append(name, count, mark);
  S.labels.append(label);

  return { room, rect, group: g, floor: floorMat, screens, bang, label, count, mark,
    anchor: new THREE.Vector3(rect.x, 0.2, rect.z + rect.d / 2 + 0.55), sig: "" };
}

function labelButton(cls, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = cls;
  b.addEventListener("click", (e) => { e.stopPropagation(); onClick(); });
  return b;
}

function clearRooms() {
  for (const r of S.rooms.values()) {
    S.scene.remove(r.group);
    r.group.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
    r.label.remove();
  }
  S.rooms.clear();
}

function buildRooms(rooms) {
  clearRooms();
  const rects = layoutRooms(rooms);
  let dept = 0;
  rooms.forEach((room, i) => {
    S.rooms.set(room.id, buildRoom(room, rects[i], room.kind === "dept" ? dept++ : 0));
  });
  fitCamera(rects);
}

/** Góc nhìn ban đầu: nhìn chéo ~46°, lùi đủ xa để cả bề ngang lẫn bề sâu văn phòng lọt khung. */
function fitCamera(rects) {
  if (rects) S.bounds = rects;
  const list = S.bounds || [];
  let halfW = 8, halfD = 8;
  for (const r of list) {
    halfW = Math.max(halfW, Math.abs(r.x) + r.w / 2);
    halfD = Math.max(halfD, Math.abs(r.z) + r.d / 2);
  }
  const vfov = THREE.MathUtils.degToRad(S.camera.fov);
  const hfov = 2 * Math.atan(Math.tan(vfov / 2) * S.camera.aspect);
  const dist = Math.max((halfW + 1.5) / Math.tan(hfov / 2), (halfD + 2.5) * 0.9 / Math.tan(vfov / 2)) * 1.04;
  const dir = new THREE.Vector3(0, 1.05, 1).normalize();
  S.home.target.set(0, 0, 0.6);
  S.home.pos.copy(S.home.target).addScaledVector(dir, dist);
  S.controls.minDistance = dist * 0.35;
  S.controls.maxDistance = dist * 1.8;
  if (!S.moved) resetView();
}

export function resetView() {
  if (!S.camera) return;
  S.moved = false;
  S.camera.position.copy(S.home.pos);
  S.controls.target.copy(S.home.target);
  S.controls.update();
  if (!S.raf) drawOnce();
}

/* ================================================================ nhân vật */
function buildAvatar(w) {
  const color = KIND_COLOR[w.kind] || 0x8a94a3;
  const body = mat(color, { transparent: true });
  const head = mat(0xf2d3b8, { transparent: true });
  const g = new THREE.Group();
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.42, 0.7, 4, 12), body);
  torso.position.y = 0.95;
  const skull = new THREE.Mesh(new THREE.SphereGeometry(0.36, 16, 12), head);
  skull.position.y = 1.85;
  const hair = new THREE.Mesh(new THREE.SphereGeometry(0.38, 16, 8, 0, Math.PI * 2, 0, Math.PI / 2), body);
  hair.position.y = 1.9;
  torso.castShadow = skull.castShadow = hair.castShadow = true;
  const inner = new THREE.Group();
  inner.add(torso, skull, hair);
  g.add(inner);
  S.scene.add(g);

  const label = labelButton("vp-nhan vp-nhan-tho", () => openCard("worker", w.id));
  label.dataset.worker = w.id;
  const name = document.createElement("span");
  name.className = "vp-ten";
  const status = document.createElement("span");
  status.className = "vp-trang-thai";
  const task = document.createElement("span");
  task.className = "vp-viec";
  label.append(name, status, task);
  S.labels.append(label);
  return { id: w.id, group: g, inner, mats: [body, head], label, name, status, task,
    room: null, from: new THREE.Vector3(), to: new THREE.Vector3(), start: 0, walking: false,
    state: "", anchor: new THREE.Vector3() };
}

function setAvatarText(a, w) {
  const sig = JSON.stringify([w.label, w.status, w.status_vi, w.task, w.elapsed]);
  if (sig === a.textSig) return;
  a.textSig = sig;
  a.name.textContent = w.label;
  a.status.textContent = w.status_vi;
  const busy = w.status === "dang_lam" && w.task;
  a.task.textContent = busy ? shorten(w.task, TASK_MAX) + (w.elapsed ? " · " + w.elapsed : "") : "";
  a.task.hidden = !busy;
  a.label.classList.remove("vp-lam", "vp-ranh", "vp-het");
  a.label.classList.add(STATUS_CLASS[w.status] || "vp-ranh");
}

function shorten(text, max) {
  const t = String(text || "");
  return t.length > max ? t.slice(0, max - 1) + "…" : t;
}

/** Ghế trong phòng: ai đang ở thì giữ ghế cũ, người mới lấy ghế trống số nhỏ nhất. */
function assignSeats(roomOf) {
  const byRoom = new Map();
  for (const [wid, room] of roomOf) {
    if (!byRoom.has(room)) byRoom.set(room, []);
    byRoom.get(room).push(wid);
  }
  for (const room of [...S.seats.keys()]) if (!byRoom.has(room)) S.seats.delete(room);
  for (const [room, wids] of byRoom) {
    const old = S.seats.get(room) || new Map();
    const next = new Map();
    for (const wid of wids) if (old.has(wid)) next.set(wid, old.get(wid));
    const used = new Set(next.values());
    let free = 0;
    for (const wid of wids) {
      if (next.has(wid)) continue;
      while (used.has(free)) free++;
      next.set(wid, free);
      used.add(free);
    }
    S.seats.set(room, next);
  }
}

function placeAvatars(snap) {
  const office = snap.office;
  const everyone = [snap.leader, ...snap.workers];
  const seen = new Set();
  const roomOf = new Map();
  for (const w of everyone) {
    let room = office.worker_rooms[w.id];
    if (!S.rooms.has(room)) room = S.rooms.has("nghi") ? "nghi" : S.rooms.keys().next().value;
    roomOf.set(w.id, room);
  }
  assignSeats(roomOf);
  for (const w of everyone) {
    seen.add(w.id);
    let a = S.avatars.get(w.id);
    if (!a) { a = buildAvatar(w); S.avatars.set(w.id, a); }
    setAvatarText(a, w);
    const room = roomOf.get(w.id);
    const idx = S.seats.get(room).get(w.id);
    const seat = seatFor(S.rooms.get(room).rect, idx);
    a.below = idx % 2 === 1;  // hai người cạnh nhau: người thứ hai treo nhãn dưới chân, không đè
    const target = new THREE.Vector3(seat.x, 0.16, seat.z);
    a.state = w.status;
    a.label.dataset.room = room;
    if (a.room === null) {
      a.group.position.copy(target);
      a.to.copy(target);
      a.walking = false;
    } else if (!target.equals(a.to)) {
      a.from.copy(a.group.position);
      a.to.copy(target);
      a.start = performance.now();
      a.walking = !S.reduce;
      if (S.reduce) a.group.position.copy(target);
    }
    a.room = room;
    const sleep = w.status === "het_han_muc";
    for (const m of a.mats) m.opacity = sleep ? 0.55 : 1;
  }
  for (const [id, a] of S.avatars) {
    if (seen.has(id)) continue;
    S.scene.remove(a.group);
    a.label.remove();
    S.avatars.delete(id);
  }
}

function updateRooms(snap) {
  // Sáng đèn: phòng làm việc có người đang làm. Phòng họp/Góc nghỉ là chỗ ở nhà (kể cả khi thợ
  // đang làm cho công ty khác), không tính.
  const homeRooms = new Set(snap.office.rooms.filter((r) => r.kind === "ceo" || r.kind === "lounge").map((r) => r.id));
  const busyRooms = new Set();
  for (const w of [snap.leader, ...snap.workers]) {
    const room = snap.office.worker_rooms[w.id];
    if (w.status === "dang_lam" && !homeRooms.has(room)) busyRooms.add(room);
  }
  const count = new Map(), waiting = new Set();
  for (const p of snap.office.projects) {
    count.set(p.room, (count.get(p.room) || 0) + 1);
    if (p.waiting) waiting.add(p.room);
  }
  for (const [id, r] of S.rooms) {
    const lit = busyRooms.has(id), n = count.get(id) || 0, wait = waiting.has(id);
    const sig = [lit, n, wait].join("|");
    if (sig === r.sig) continue;
    r.sig = sig;
    r.floor.emissiveIntensity = lit ? 0.35 : 0;
    for (const s of r.screens) s.material.emissiveIntensity = lit ? 0.9 : 0;
    r.bang.visible = wait;
    r.count.textContent = n ? " · " + n + " dự án" : "";
    r.mark.hidden = !wait;
    r.mark.textContent = wait ? "!" : "";
    r.label.classList.toggle("vp-sang", lit);
  }
}

/* ================================================================ thẻ nổi */
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

function bar(label, pct) {
  const row = el("div", "vp-thanh");
  const v = Math.max(0, Math.min(100, Number(pct) || 0));
  const track = el("div", "vp-thanh-nen");
  const fill = el("div", "vp-thanh-day" + (v >= 90 ? " do" : v >= 70 ? " cam" : ""));
  fill.style.width = v + "%";
  track.append(fill);
  row.append(el("span", null, label), track, el("span", "vp-thanh-so", v + "%"));
  return row;
}

function openCard(kind, id) {
  S.cardFor = { kind, id };
  S.cardSig = null;
  renderCard();
}

function closeCard() {
  if (!S.card || S.card.hidden) return;
  S.card.hidden = true;
  S.cardFor = null;
  S.cardSig = null;
}

/** Dựng thẻ khi nội dung đổi. Chỉ thời gian chạy đổi thì sửa tại chỗ, để nút đang được chọn
 *  (bàn phím) hay đang bấm dở không bị thay mất mỗi 2 giây. */
function renderCard() {
  const f = S.cardFor, snap = S.snap;
  if (!f || !snap) return;
  let sig, taskText = null;
  if (f.kind === "worker") {
    const w = [snap.leader, ...snap.workers].find((x) => x.id === f.id);
    if (!w) return closeCard();
    sig = JSON.stringify(["w", w.label, w.status, w.status_vi, w.task, w.pct_5h, w.pct_week, w.departments]);
    if (w.status === "dang_lam" && w.task) taskText = w.task + (w.elapsed ? " · " + w.elapsed : "");
  } else {
    const r = snap.office.rooms.find((x) => x.id === f.id);
    if (!r) return closeCard();
    sig = JSON.stringify(["r", r.name, snap.office.projects.filter((p) => p.room === r.id),
      [snap.leader, ...snap.workers].filter((w) => snap.office.worker_rooms[w.id] === r.id).map((w) => w.label),
      !!S.hooks.gotoApprovals]);
  }
  if (sig === S.cardSig && !S.card.hidden) {
    if (S.cardTask && taskText !== null && S.cardTask.textContent !== taskText) S.cardTask.textContent = taskText;
    return;
  }
  S.cardSig = sig;
  S.cardTask = null;
  const close = el("button", "nut nho vp-dong", "Đóng");
  close.type = "button";
  close.addEventListener("click", closeCard);
  const parts = [];
  if (f.kind === "worker") {
    const w = [snap.leader, ...snap.workers].find((x) => x.id === f.id);
    if (!w) return closeCard();
    parts.push(el("h3", null, w.label + (w.id === snap.leader.id ? " · CEO" : "")));
    parts.push(el("p", "vp-the-trang-thai " + (STATUS_CLASS[w.status] || ""), w.status_vi));
    if (w.status === "dang_lam" && w.task) {
      S.cardTask = el("p", "vp-the-viec", taskText);
      parts.push(S.cardTask);
    }
    parts.push(bar("5 giờ", w.pct_5h), bar("Tuần", w.pct_week), el("p", "vp-nho", "Hạn mức là ước tính."));
    if (w.departments && w.departments.length) parts.push(el("p", "vp-nho", "Phòng ban: " + w.departments.join(", ")));
  } else {
    const r = snap.office.rooms.find((x) => x.id === f.id);
    if (!r) return closeCard();
    parts.push(el("h3", null, r.name));
    const here = snap.office.projects.filter((p) => p.room === r.id);
    const people = [snap.leader, ...snap.workers].filter((w) => snap.office.worker_rooms[w.id] === r.id);
    if (people.length) parts.push(el("p", "vp-nho", "Ở đây: " + people.map((w) => w.label).join(", ")));
    if (!here.length) parts.push(el("p", "vp-trong", "Chưa có dự án ở phòng này."));
    const list = el("div", "vp-ds");
    for (const p of here) {
      const b = el("button", "vp-du-an");
      b.type = "button";
      b.append(el("span", "vp-du-an-ten", "#" + p.id + " " + p.title));
      if (p.waiting) b.append(el("span", "vp-nhan-cho", "chờ duyệt"));
      b.addEventListener("click", () => { if (S.hooks.openDetail) S.hooks.openDetail(p.id); });
      list.append(b);
    }
    if (here.length) parts.push(list);
    if (here.some((p) => p.waiting) && S.hooks.gotoApprovals) {
      const go = el("button", "nut chinh nho", "Duyệt ở Tổng quan");
      go.type = "button";
      go.addEventListener("click", () => { closeCard(); S.hooks.gotoApprovals(); });
      parts.push(go);
    }
  }
  S.card.replaceChildren(close, ...parts);
  S.card.hidden = false;
}

/* ================================================================ cập nhật & vòng vẽ */
export function update(snap) {
  if (!S.scene || !snap || !snap.office) return;
  S.snap = snap;
  const key = JSON.stringify(snap.office.rooms);
  if (key !== S.roomsKey) {
    S.roomsKey = key;
    buildRooms(snap.office.rooms);
    S.seats.clear();
    for (const a of S.avatars.values()) a.room = null;  // phòng đổi chỗ: đặt lại, không đi bộ
  }
  updateRooms(snap);
  placeAvatars(snap);
  if (S.cardFor && !S.card.hidden) renderCard();
  if (!S.raf) drawOnce();
}

export function setActive(on) {
  S.active = !!on;
  if (!S.active) closeCard();
  syncLoop();
}

/** Trạng thái để test: phòng và điểm đến của từng nhân vật (chỉ đọc). */
export function debugState() {
  const out = {};
  for (const [id, a] of S.avatars) {
    out[id] = { room: a.room, target: { x: round2(a.to.x), z: round2(a.to.z) } };
  }
  return out;
}

function syncLoop() {
  const run = S.active && document.visibilityState === "visible" && !!S.renderer;
  if (run && !S.raf) {
    S.clock.getDelta();
    S.raf = requestAnimationFrame(frame);
  } else if (!run && S.raf) {
    cancelAnimationFrame(S.raf);
    S.raf = 0;
  }
}

function frame() {
  S.raf = requestAnimationFrame(frame);
  step(performance.now());
  S.controls.update();
  S.renderer.render(S.scene, S.camera);
  projectLabels();
}

function drawOnce() {
  if (!S.renderer || !S.active) return;
  step(performance.now());
  S.renderer.render(S.scene, S.camera);
  projectLabels();
}

function step(now) {
  const t = now / 1000;
  for (const a of S.avatars.values()) {
    const p = a.group.position;
    if (a.walking) {
      const k = Math.min(1, (now - a.start) / WALK_MS);
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      p.lerpVectors(a.from, a.to, e);
      const dx = a.to.x - a.from.x, dz = a.to.z - a.from.z;
      if (dx || dz) a.group.rotation.y = Math.atan2(dx, dz);
      a.inner.position.y = Math.abs(Math.sin(t * 14)) * 0.12;
      if (k >= 1) { a.walking = false; p.copy(a.to); a.group.rotation.y = 0; }
    } else if (a.state === "dang_lam" && !S.reduce) {
      a.inner.position.y = (Math.sin(t * 5 + a.id.length) + 1) * 0.04;
      a.group.rotation.y = Math.PI;  // quay vào bàn
    } else {
      a.inner.position.y = 0;
      a.group.rotation.y = 0;
    }
    a.inner.rotation.z = a.state === "het_han_muc" && !a.walking ? 1.25 : 0;
    a.inner.position.x = a.state === "het_han_muc" && !a.walking ? 0.9 : 0;
  }
  for (const r of S.rooms.values()) {
    if (r.bang.visible) r.bang.position.y = 2.4 + (S.reduce ? 0 : Math.sin(t * 3) * 0.15);
  }
}

const tmp = new THREE.Vector3();
function projectLabels() {
  const w = S.box.clientWidth, h = S.box.clientHeight;
  const put = (label, v, mode) => {
    tmp.copy(v).project(S.camera);
    const hide = tmp.z > 1 || tmp.z < -1 || Math.abs(tmp.x) > 1.2 || Math.abs(tmp.y) > 1.2;
    if (label.hidden !== hide) label.hidden = hide;
    if (hide) return;
    const x = Math.round((tmp.x + 1) / 2 * w), y = Math.round((1 - tmp.y) / 2 * h);
    const dy = mode === "center" ? "-50%" : mode === "below" ? "10px" : "-100%";
    label.style.transform = `translate(${x}px, ${y}px) translate(-50%, ${dy})`;
  };
  for (const r of S.rooms.values()) put(r.label, r.anchor, "center");
  for (const a of S.avatars.values()) {
    const top = a.state === "het_han_muc" && !a.walking ? 1.4 : 2.45;
    a.anchor.set(a.group.position.x, a.below ? 0.1 : top, a.group.position.z);
    put(a.label, a.anchor, a.below ? "below" : "above");
  }
}
