/* Bảng điều khiển Công ty AI. Mọi chữ động đặt bằng textContent / createElement (không innerHTML). */
"use strict";

const POLL_MS = 2000;
const FETCH_TIMEOUT_MS = 5000; // máy chủ treo: bỏ chờ, hiện băng đỏ, thử lại
const ARM_MS = 3000;           // nút Bỏ chờ bấm lần hai
const SVG_NS = "http://www.w3.org/2000/svg";
const BADGE = { claude: "C", codex: "G", chatgpt: "G", gemini: "Ge" };
const LABEL_MAX = 34;
const PAGES = ["tong-quan", "dang-bai", "tai-khoan", "cai-dat"];

const state = {
  snap: null,          // ảnh chụp gần nhất từ /api/trang-thai
  eventsKey: "",
  approvals: new Map(), // pid -> {key, el}
  projectRows: new Map(), // pid -> {key, el}
  leader: null,         // khung thẻ trưởng nhóm (dựng một lần)
  workers: new Map(),   // id -> khung thẻ thợ
  edges: new Map(),     // khóa -> <path>
  labels: new Map(),    // khóa -> {g, tip, rect, text, sig}
  armed: new Map(),     // khóa nút Bỏ -> lúc hết chờ (ms)
  detailSeq: 0,         // chỉ nhận câu trả lời chi tiết mới nhất
  timer: null,
  polling: false,
  pollAgain: false,
};

/* ================================================================ tiện ích DOM */
function $(id) { return document.getElementById(id); }

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

function svg(tag, attrs) {
  const e = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v));
  return e;
}

/** Chỉ đụng vào DOM khi giá trị thật sự đổi (không nháy, không mất chỗ chọn chữ). */
function setText(node, text) {
  const t = text === undefined || text === null ? "" : String(text);
  if (node.textContent !== t) node.textContent = t;
}

function setAttr(node, name, value) {
  const v = String(value);
  if (node.getAttribute(name) !== v) node.setAttribute(name, v);
}

function setHidden(node, hidden) {
  if (node.hidden !== hidden) node.hidden = hidden;
}

/** Đặt đúng thứ tự con; chỉ dời phần tử khi thứ tự khác (phần tử giữ nguyên, không dựng lại). */
function syncChildren(box, wanted) {
  const kids = box.children;
  const same = wanted.length === kids.length && wanted.every((e, i) => kids[i] === e);
  if (!same) box.replaceChildren(...wanted);
}

function button(text, cls, onClick) {
  const b = el("button", "nut" + (cls ? " " + cls : ""), text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

/** Nút nguy hiểm không dùng hộp thoại trình duyệt: bấm lần đầu chỉ đổi chữ thành
 *  "Bấm lần nữa để bỏ"; bấm lần hai trong 3 giây mới làm; quá 3 giây thì trở lại như cũ.
 *  Trạng thái chờ nhớ theo `key`, nên thẻ/dòng có dựng lại giữa hai lần bấm vẫn giữ. */
function confirmButton(text, cls, key, onConfirm) {
  let timer = null;
  let until = 0;
  const b = button(text, cls, () => {
    if (timer !== null) {
      disarm();
      onConfirm();
      return;
    }
    arm(Date.now() + ARM_MS);
  });
  function arm(at) {
    until = at;
    state.armed.set(key, at);
    b.textContent = "Bấm lần nữa để bỏ";
    b.classList.add("dang-hoi");
    timer = setTimeout(disarm, Math.max(0, at - Date.now()));
  }
  function disarm() {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    if (state.armed.get(key) === until) state.armed.delete(key);
    b.textContent = text;
    b.classList.remove("dang-hoi");
  }
  const pending = state.armed.get(key);
  if (pending && pending > Date.now()) arm(pending);
  return b;
}

function shorten(text, max) {
  const s = String(text || "");
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
}

/** Nhãn chờ duyệt dùng chung với CLI; bỏ gợi ý dòng lệnh vì trên web đã có nút. */
function waitingText(text) {
  return String(text || "").replace(/\s*\(dùng --chon\)/, "");
}

/** Bỏ dấu **đậm** kiểu markdown cho dễ đọc (vẫn là chữ thuần). */
function plainMarkdown(text) {
  return String(text || "").replace(/\*\*(.+?)\*\*/g, "$1");
}

function fileUrl(pid, rel) {
  return "/tep/" + pid + "/" + String(rel).split("/").map(encodeURIComponent).join("/");
}

/* ================================================================ thông báo */
function toast(message, isError) {
  const box = $("thong-bao");
  const item = el("div", "thong-bao-muc" + (isError ? " loi" : ""), message);
  box.prepend(item);
  while (box.children.length > 4) box.lastChild.remove();
  setTimeout(() => item.remove(), isError ? 10000 : 6000);
}

function setConnected(ok) {
  $("mat-ket-noi").hidden = ok;
}

/* ================================================================ gọi máy chủ */
async function getJson(path) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  try {
    const r = await fetch(path, { cache: "no-store", signal: ctrl.signal });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return await r.json();
  } finally {
    clearTimeout(timer);
  }
}

/** POST JSON; trả dữ liệu khi thành công, null khi lỗi (đã hiện thông báo). */
async function postJson(path, body) {
  let r;
  try {
    r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (e) {
    setConnected(false);
    toast("Không gửi được — mất kết nối với phuc-vu", true);
    return null;
  }
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) {
    toast((data && data.loi) || ("Lỗi máy chủ (" + r.status + ")"), true);
    return null;
  }
  return data || {};
}

/** Chạy một hành động: khóa các nút trong `scope` khi đang gửi, làm mới ngay khi xong.
 *  `keepLocked`: thành công thì giữ khóa (thẻ sắp biến mất/dựng lại), lỗi thì mở lại. */
async function act(scope, path, body, keepLocked) {
  const buttons = scope ? Array.from(scope.querySelectorAll("button")) : [];
  buttons.forEach((b) => { b.disabled = true; });
  const out = await postJson(path, body);
  if (!(out && keepLocked)) buttons.forEach((b) => { b.disabled = false; });
  refreshNow();
  return out;
}

/* ================================================================ vòng làm mới */
async function poll() {
  if (state.polling) { state.pollAgain = true; return; }
  state.polling = true;
  clearTimeout(state.timer);
  try {
    let data = null;
    try {
      data = await getJson("/api/trang-thai");
      setConnected(true);
    } catch (e) {
      setConnected(false);
    }
    if (data) {
      try { render(data); } catch (e) { console.error("Lỗi vẽ bảng điều khiển:", e); }
    }
  } finally {
    state.polling = false;
    if (state.pollAgain) {
      state.pollAgain = false;
      poll();
    } else {
      state.timer = setTimeout(poll, POLL_MS);
    }
  }
}

function refreshNow() { poll(); }

function render(snap) {
  state.snap = snap;
  renderTopBar(snap);
  renderSettings(snap.settings, null);
  renderLeader(snap.leader);
  renderWorkers(snap.workers);
  drawEdges();
  renderApprovals(snap.projects);
  renderProjects(snap.projects);
  renderLog(snap.events);
}

/* ================================================================ trang (#tong-quan …) */
function currentPage() {
  let h = location.hash.replace(/^#/, "");
  try { h = decodeURIComponent(h); } catch (e) { h = ""; }
  return PAGES.includes(h) ? h : "tong-quan";
}

function route() {
  const cur = currentPage();
  if (location.hash && location.hash !== "#" + cur) history.replaceState(null, "", "#" + cur);
  for (const name of PAGES) setHidden($("trang-" + name), name !== cur);
  for (const a of document.querySelectorAll(".trang-nav a")) {
    if (a.dataset.trang === cur) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  if (cur === "tong-quan") scheduleEdges();
}

/** Băng đỏ "mất kết nối" dính ngay dưới thanh trên, dù thanh trên cao bao nhiêu. */
function trackHeaderHeight() {
  const head = $("thanh-tren");
  const set = () => document.documentElement.style.setProperty("--cao-dau", head.offsetHeight + "px");
  set();
  if (window.ResizeObserver) new ResizeObserver(set).observe(head);
  else window.addEventListener("resize", set);
}

/* ================================================================ thanh trên */
function renderTopBar(snap) {
  const name = snap.company.name || snap.company.id;
  $("ten-cong-ty").textContent = name;
  document.title = "Bảng điều khiển · " + name;
  renderOtherCompanies(snap.company.others || []);
  setText($("dem-dang-lam"), snap.counts.dang_lam);
  setText($("dem-ranh"), snap.counts.ranh);
  setText($("dem-het"), snap.counts.het_han_muc);

  renderModeAndSchedule(snap.settings, null);
}

/** `force`: ô vừa lưu xong (hoặc lưu lỗi) luôn được đặt lại theo giá trị đã lưu. */
function renderModeAndSchedule(st, force) {
  const mode = $("che-do-mac-dinh");
  if (force === mode || (document.activeElement !== mode && !mode.disabled)) mode.value = st.default_mode;
  const sch = $("lich");
  if (force === sch || !sch.disabled) sch.checked = !!st.schedule_enabled;
  setText($("lich-chu"), sch.checked ? "bật" : "tắt");
}

function renderOtherCompanies(others) {
  const box = $("cong-ty-khac");
  const key = others.join("\n");
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren();
  box.hidden = others.length === 0;
  if (!others.length) return;
  box.append("Mở công ty khác: chạy ", el("code", null, "congty --company <thư mục> bang-dieu-khien"),
    " · Có: " + others.join(", "));
}

/** Gửi một thay đổi cài đặt; lỗi thì đưa ô về giá trị đã lưu ngay, không chờ lần làm mới. */
async function saveSetting(ctl, body) {
  ctl.disabled = true;
  const out = await postJson("/api/cai-dat", body);
  ctl.disabled = false;
  delete ctl.dataset.dangSua;
  if (out && state.snap) Object.assign(state.snap.settings, out);
  restoreSetting(ctl);
  refreshNow();
  return out;
}

/** Đặt lại một ô theo giá trị đã lưu (sau khi lưu xong hoặc lưu lỗi). */
function restoreSetting(ctl) {
  const st = state.snap && state.snap.settings;
  if (!st) return;
  renderModeAndSchedule(st, ctl);
  renderSettings(st, ctl);
}

async function onModeChange() {
  const out = await saveSetting($("che-do-mac-dinh"), { default_mode: $("che-do-mac-dinh").value });
  if (out) toast("Chế độ mặc định: " + out.default_mode);
}

async function onScheduleChange() {
  const out = await saveSetting($("lich"), { schedule_enabled: $("lich").checked });
  if (out) toast(out.schedule_enabled ? "Đã bật lịch" : "Đã tắt lịch");
}

/* ================================================================ trang cài đặt */
function formatNumber(n) {
  return String(Math.round(Number(n) * 100) / 100);
}

/** Không ghi đè ô chủ công ty đang sửa (`dang-sua`) hoặc đang gửi (`disabled`), trừ ô `force`. */
function renderSettings(st, force) {
  const music = $("nhac-nen");
  if (force === music || !music.disabled) music.checked = !!st.music_enabled;
  setText($("nhac-nen-chu"), music.checked ? "bật" : "tắt");
  const vol = $("am-luong-nhac");
  if (force === vol || (!vol.disabled && !vol.dataset.dangSua)) {
    const v = formatNumber(st.music_volume_db);
    if (vol.value !== v) vol.value = v;
  }
  setText($("am-luong-nhac-so"), formatNumber(vol.value) + " dB");
  const gap = $("khoang-cach-dang");
  if (force === gap || (!gap.disabled && !gap.dataset.dangSua)) {
    const v = formatNumber(st.khoang_cach_dang_gio);
    if (gap.value !== v) gap.value = v;
  }
}

async function onMusicChange() {
  const out = await saveSetting($("nhac-nen"), { music_enabled: $("nhac-nen").checked });
  if (out) toast(out.music_enabled ? "Đã bật nhạc nền" : "Đã tắt nhạc nền");
}

function onVolumeInput() {
  const vol = $("am-luong-nhac");
  vol.dataset.dangSua = "1";
  setText($("am-luong-nhac-so"), formatNumber(vol.value) + " dB");
}

async function onVolumeChange() {
  const vol = $("am-luong-nhac");
  const out = await saveSetting(vol, { music_volume_db: Number(vol.value) });
  if (out) toast("Âm lượng nhạc: " + formatNumber(out.music_volume_db) + " dB");
}

async function onGapChange() {
  const gap = $("khoang-cach-dang");
  const n = gap.valueAsNumber;
  if (!Number.isFinite(n)) {
    delete gap.dataset.dangSua;
    toast("Hãy nhập số giờ từ 0 đến 48", true);
    restoreSetting(gap);
    return;
  }
  const out = await saveSetting(gap, { khoang_cach_dang_gio: n });
  if (out) toast("Khoảng cách đăng: " + formatNumber(out.khoang_cach_dang_gio) + " giờ");
}

/* ================================================================ sơ đồ: thẻ */
/* Mỗi thẻ dựng một lần theo id; các lần làm mới sau chỉ đổi chữ/lớp/độ rộng khi khác. */
function badgeParts(worker) {
  const kind = BADGE[worker.kind] ? worker.kind : "khac";
  const text = BADGE[worker.kind] || (worker.label || worker.id || "?").charAt(0).toUpperCase();
  return { kind: kind, text: text };
}

function makeBar(label) {
  const row = el("div", "thanh-han-muc");
  const fill = el("div", "thanh-day");
  const track = el("div", "thanh-ray");
  const num = el("span", "thanh-so");
  track.append(fill);
  row.append(el("span", null, label), track, num);
  return { row: row, fill: fill, num: num };
}

function updateBar(b, pct) {
  const n = Number(pct) || 0;
  setAttr(b.fill, "class", "thanh-day" + (n >= 90 ? " do" : n >= 70 ? " cam" : ""));
  const width = Math.max(0, Math.min(100, n)) + "%";
  if (b.fill.style.width !== width) b.fill.style.width = width;
  setText(b.num, n + "%");
}

function makeCard(isLeader) {
  const v = { isLeader: isLeader };
  v.root = el("div", isLeader ? "the-truong-nhom" : "the-tho");
  v.badge = el("span", "huy-hieu");
  v.pill = el("span", "trang-thai");
  v.pillText = el("span");
  v.sep = el("span", null, "·");
  v.gio = el("span", "gio");
  v.pill.append(v.pillText, v.sep, v.gio);
  v.task = el("div", "viec");
  v.bar5 = makeBar("5 giờ");
  v.barW = makeBar("Tuần");
  const bars = el("div", "thanh-nhom");
  bars.append(v.bar5.row, v.barW.row, el("div", "uoc-tinh", "hạn mức ước tính"));
  if (isLeader) {
    v.name = el("div", "truong-nhom-ten");
    v.root.append(v.badge, v.name, el("div", "truong-nhom-vai", "Trưởng nhóm"), v.pill, v.task, bars);
  } else {
    v.name = el("span", "tho-ten");
    v.phong = el("div", "phong");
    const mid = el("div", "tho-giua");
    const line1 = el("div", "tho-dong1");
    line1.append(v.name, v.pill);
    mid.append(line1, v.phong, v.task);
    v.root.append(v.badge, mid, bars);
  }
  return v;
}

function updateCard(v, w) {
  setAttr(v.root, "class", (v.isLeader ? "the-truong-nhom" : "the-tho") + " st-" + w.status);
  const b = badgeParts(w);
  setAttr(v.badge, "class", "huy-hieu " + b.kind + (v.isLeader ? " lon" : ""));
  setText(v.badge, b.text);
  setText(v.name, v.isLeader ? "★ " + w.label : w.label);
  setAttr(v.pill, "class", "trang-thai " + w.status);
  setText(v.pillText, w.status_vi);
  const clock = w.status === "dang_lam" && w.elapsed ? w.elapsed : "";
  setHidden(v.sep, !clock);
  setHidden(v.gio, !clock);
  setText(v.gio, clock);
  let task = "chờ giao việc";
  let idle = true;
  if (w.status === "dang_lam") { task = w.task || "đang làm việc"; idle = false; }
  else if (w.status === "het_han_muc") task = "nghỉ, mở lại lúc " + (w.reopen || "?");
  setAttr(v.task, "class", "viec" + (idle ? " trong" : ""));
  setText(v.task, task);
  if (w.task) setAttr(v.task, "title", w.task);
  else if (v.task.hasAttribute("title")) v.task.removeAttribute("title");
  if (v.isLeader) setHidden(v.task, w.status !== "dang_lam");
  if (v.phong) {
    const depts = w.departments || [];
    setText(v.phong, depts.join(" · "));
    setHidden(v.phong, depts.length === 0);
  }
  updateBar(v.bar5, w.pct_5h);
  updateBar(v.barW, w.pct_week);
}

function renderLeader(w) {
  if (!state.leader) {
    state.leader = makeCard(true);
    $("truong-nhom").replaceWith(state.leader.root);
    state.leader.root.id = "truong-nhom";
  }
  updateCard(state.leader, w);
}

function renderWorkers(workers) {
  const list = workers.slice().sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const box = $("tho");
  const seen = new Set();
  for (const w of list) {
    let v = state.workers.get(w.id);
    if (!v) {
      v = makeCard(false);
      v.root.dataset.id = w.id;
      state.workers.set(w.id, v);
    }
    updateCard(v, w);
    seen.add(w.id);
  }
  for (const [id, v] of state.workers) {
    if (!seen.has(id)) { v.root.remove(); state.workers.delete(id); }
  }
  if (!list.length) {
    if (!box.querySelector(".trong-rong")) {
      box.replaceChildren(el("div", "trong-rong", "Chưa có thợ nào trong các phòng ban."));
    }
    return;
  }
  syncChildren(box, list.map((w) => state.workers.get(w.id).root));
}

/* ================================================================ sơ đồ: đường nối */
/* Mỗi đường/nhãn có khóa (thợ + loại); chỉ đổi thuộc tính khi khác, xóa khóa không còn. */
function round1(n) { return Math.round(n * 10) / 10; }

function edgeLayers() {
  const layer = $("duong-noi");
  let paths = layer.querySelector("g.lop-duong");
  let names = layer.querySelector("g.lop-nhan");
  if (!paths) {
    paths = svg("g", { class: "lop-duong" });
    names = svg("g", { class: "lop-nhan" });
    layer.replaceChildren(paths, names);
  }
  return { paths: paths, names: names };
}

function drawEdges() {
  const snap = state.snap;
  if (!snap) return;
  const area = $("so-do-than");
  const base = area.getBoundingClientRect();
  if (!base.width || !base.height) return; // trang đang ẩn: vẽ khi hiện lại
  const layer = $("duong-noi");
  setAttr(layer, "viewBox", "0 0 " + round1(base.width) + " " + round1(base.height));
  const lyr = edgeLayers();
  const lead = $("truong-nhom").getBoundingClientRect();
  const x1 = round1(lead.right - base.left);
  const y1 = round1(lead.top + lead.height / 2 - base.top);
  const links = snap.links || [];
  const byId = new Map(snap.workers.map((w) => [w.id, w]));
  const keepPaths = new Set();
  const keepLabels = new Set();
  for (const [id, v] of state.workers) {
    const w = byId.get(id);
    if (!w || !v.root.isConnected) continue;
    const r = v.root.getBoundingClientRect();
    const x2 = round1(r.left - base.left);
    const y2 = round1(r.top + r.height / 2 - base.top);
    const dx = round1(Math.max(40, (x2 - x1) * 0.5));
    const d = "M" + x1 + "," + y1 + " C" + round1(x1 + dx) + "," + y1 + " " + round1(x2 - dx) + "," + y2 + " " + x2 + "," + y2;
    const mine = links.filter((l) => l.to === w.id);
    if (!mine.length) {
      const cls = w.status === "het_han_muc" ? "dung" : "nghi";
      keepPaths.add(upsertPath(lyr.paths, id + "|nen", d, cls + " s-" + w.status, w.id, null));
      continue;
    }
    for (const l of mine) {
      const cls = l.state === "bao_cao" ? "s-bao_cao" : "s-" + w.status;
      const key = id + "|" + l.state;
      keepPaths.add(upsertPath(lyr.paths, key, d, "lien-ket " + l.state + " " + cls, w.id, l.state));
      if (l.label) {
        const y = round1((y1 + y2) / 2 + (l.state === "bao_cao" ? 14 : 0));
        keepLabels.add(upsertLabel(lyr.names, key, l, round1((x1 + x2) / 2), y));
      }
    }
  }
  for (const [key, p] of state.edges) {
    if (!keepPaths.has(key)) { p.remove(); state.edges.delete(key); }
  }
  for (const [key, item] of state.labels) {
    if (!keepLabels.has(key)) { item.g.remove(); state.labels.delete(key); }
  }
}

function upsertPath(parent, key, d, cls, to, linkState) {
  let p = state.edges.get(key);
  if (!p) {
    p = svg("path");
    parent.append(p);
    state.edges.set(key, p);
  }
  setAttr(p, "d", d);
  setAttr(p, "class", cls);
  setAttr(p, "data-to", to);
  if (linkState) setAttr(p, "data-state", linkState);
  return key;
}

function upsertLabel(parent, key, link, x, y) {
  let item = state.labels.get(key);
  if (!item) {
    const g = svg("g");
    const tip = svg("title");
    const rect = svg("rect", { rx: 9, ry: 9 });
    const text = svg("text");
    g.append(tip, rect, text);
    parent.append(g);
    item = { g: g, tip: tip, rect: rect, text: text, sig: "" };
    state.labels.set(key, item);
  }
  setAttr(item.g, "class", "nhan " + link.state);
  setAttr(item.g, "data-to", link.to);
  setText(item.tip, link.label);
  const short = shorten(link.label, LABEL_MAX);
  setText(item.text, short);
  setAttr(item.text, "x", x);
  setAttr(item.text, "y", y);
  const sig = short + "|" + x + "|" + y;
  if (item.sig !== sig) {
    item.sig = sig;
    const box = item.text.getBBox();
    setAttr(item.rect, "x", round1(box.x - 8));
    setAttr(item.rect, "y", round1(box.y - 3));
    setAttr(item.rect, "width", round1(box.width + 16));
    setAttr(item.rect, "height", round1(box.height + 6));
  }
  return key;
}

let edgeFrame = 0;
function scheduleEdges() {
  cancelAnimationFrame(edgeFrame);
  edgeFrame = requestAnimationFrame(drawEdges);
}

/* ================================================================ chờ duyệt */
function approvalKey(p) {
  return p.id + ":" + (p.pending ? p.pending.step + ":" + p.pending.kind : "-");
}

function renderApprovals(projects) {
  const waiting = projects.filter((p) => p.status === "awaiting_approval").sort((a, b) => a.id - b.id);
  const seen = new Set();
  for (const p of waiting) {
    seen.add(p.id);
    const key = approvalKey(p);
    const cur = state.approvals.get(p.id);
    if (cur && cur.key === key) continue;
    if (cur) cur.el.remove();
    state.approvals.set(p.id, { key: key, el: approvalCard(p) });
  }
  for (const [pid, entry] of state.approvals) {
    if (!seen.has(pid)) { entry.el.remove(); state.approvals.delete(pid); }
  }
  const list = $("cho-duyet-ds");
  const wanted = waiting.map((p) => state.approvals.get(p.id).el);
  const same = wanted.length === list.children.length && wanted.every((e, i) => list.children[i] === e);
  if (!same) wanted.forEach((e) => list.append(e)); // chỉ dời khi đổi thứ tự (giữ chữ đang gõ)
  $("cho-duyet").hidden = waiting.length === 0;
}

function approvalCard(p) {
  const card = el("div", "duyet-the");
  card.dataset.pid = p.id;
  const head = el("div", "duyet-dau");
  head.append(el("span", "so", "#" + p.id), el("span", "tieu-de", p.title || p.request),
    el("span", "cho", waitingText(p.waiting) || "chờ duyệt"));
  const body = el("div", "duyet-than", "Đang tải…");
  card.append(head, body);
  loadApproval(p, card, body);
  return card;
}

async function loadApproval(p, card, body) {
  let d;
  try {
    d = await getJson("/api/du-an/" + p.id);
  } catch (e) {
    body.textContent = "Chưa tải được nội dung, sẽ thử lại…";
    const entry = state.approvals.get(p.id);
    if (entry && entry.el === card) entry.key = "tai-lai"; // lần làm mới sau dựng lại
    return;
  }
  body.replaceChildren();
  const step = p.pending ? p.pending.step : "";
  if (step === "y_tuong" && d.ideas && d.ideas.length) body.append(ideaList(p, card, d.ideas));
  else if (step === "content" && d.story) body.append(el("pre", "truyen", d.story));
  else if (step === "video") body.append(videoList(p, d));
  body.append(approvalButtons(p, card, step, d));
}

function ideaList(p, card, ideas) {
  const ol = el("ol", "ds-y-tuong");
  ideas.forEach((idea, i) => {
    const li = el("li", "y-tuong");
    li.append(el("div", "y-tuong-chu", plainMarkdown(idea)),
      button("Chọn", "xanh nho", () => act(card, "/api/duyet", { pid: p.id, chon: i + 1 }, true)));
    ol.append(li);
  });
  return ol;
}

function videoList(p, d) {
  const box = el("div", "ds-video");
  const vids = d.videos || [];
  if (!vids.length) box.append(el("div", "trong-rong", "Chưa thấy tệp video trong thư mục dự án."));
  for (const rel of vids) box.append(videoFigure(p.id, rel, "320"));
  return box;
}

function videoFigure(pid, rel, width) {
  const fig = el("figure");
  const v = el("video");
  v.controls = true;
  v.preload = "metadata";
  v.src = fileUrl(pid, rel);
  if (width) v.width = Number(width);
  fig.append(el("figcaption", null, rel), v);
  return fig;
}

function approvalButtons(p, card, step, d) {
  const row = el("div", "hang-nut");
  const isVideo = step === "video";
  const ideaStep = step === "y_tuong" && d.ideas && d.ideas.length;
  if (isVideo) row.append(button("Đạt", "xanh", () => act(card, "/api/duyet", { pid: p.id }, true)));
  else if (!ideaStep) row.append(button("Duyệt", "xanh", () => act(card, "/api/duyet", { pid: p.id }, true)));
  if (!isVideo) {
    const fb = el("textarea", "gop-y");
    fb.rows = 1;
    fb.placeholder = "Góp ý để làm lại (không bắt buộc với Duyệt)";
    row.append(fb, button("Trả lại", null, () => {
      const text = fb.value.trim();
      if (!text) { toast("Hãy viết góp ý trước khi trả lại", true); fb.focus(); return; }
      act(card, "/api/duyet", { pid: p.id, gop_y: text }, true);
    }));
  }
  row.append(button("Chi tiết", null, () => openDetail(p.id)),
    confirmButton("Bỏ", "nguy", "duyet:" + p.id, () => dropProject(card, p)));
  return row;
}

function dropProject(scope, p) {
  act(scope, "/api/bo", { pid: p.id }, true);
}

/* ================================================================ dự án */
function renderProjects(projects) {
  const box = $("du-an-ds");
  const seen = new Set();
  for (const p of projects) {
    const key = JSON.stringify(p);
    const cur = state.projectRows.get(p.id);
    seen.add(p.id);
    if (cur && cur.key === key) continue;
    const row = projectRow(p);
    if (cur) cur.el.replaceWith(row);
    state.projectRows.set(p.id, { key: key, el: row });
  }
  for (const [pid, entry] of state.projectRows) {
    if (!seen.has(pid)) { entry.el.remove(); state.projectRows.delete(pid); }
  }
  if (!projects.length) {
    if (!box.querySelector(".trong-rong")) {
      box.replaceChildren(el("div", "trong-rong", "Chưa có dự án. Bấm “+ Giao việc mới” để bắt đầu."));
    }
    return;
  }
  syncChildren(box, projects.map((p) => state.projectRows.get(p.id).el));
}

function projectRow(p) {
  const row = el("div", "du-an-dong");
  const name = el("div", "du-an-ten");
  name.append(el("div", null, p.title || p.request));
  const sub = [p.mode];
  if (p.title && p.title !== p.request) sub.push(p.request);
  if (p.waiting) sub.push(waitingText(p.waiting));
  name.append(el("div", "du-an-phu", sub.join(" · ")));
  const btns = el("div", "du-an-nut");
  btns.append(button("Chi tiết", "nho", () => openDetail(p.id)));
  if (p.folder) btns.append(button("Mở thư mục", "nho", () => openFolder(row, p.id)));
  if (p.status === "error") {
    btns.append(button("Thử lại", "nho xanh", () => act(row, "/api/thu-lai", { pid: p.id }, true)),
      confirmButton("Bỏ", "nho nguy", "du-an:" + p.id, () => dropProject(row, p)));
  }
  row.append(el("span", "du-an-so", "#" + p.id), el("span", "nhan-tt tt-" + p.status, p.status_vi), name, btns);
  return row;
}

async function openFolder(scope, pid) {
  const out = await act(scope, "/api/mo", { pid: pid });
  if (out && out.path) toast("Thư mục dự án: " + out.path);
}

/* ================================================================ nhật ký */
function renderLog(events) {
  const key = JSON.stringify(events);
  if (key === state.eventsKey) return;
  state.eventsKey = key;
  const list = $("nhat-ky-ds");
  if (!events.length) {
    list.replaceChildren(el("li", "trong-rong", "Chưa có sự kiện."));
    return;
  }
  list.replaceChildren(...events.map((e) => {
    const li = el("li", e.kind === "error" ? "error" : null);
    li.append(el("span", "nk-gio", e.ts), el("span", "nk-chu", e.message));
    return li;
  }));
}

/* ================================================================ giao việc mới */
function openNewTask() {
  const dlg = $("hop-giao");
  $("giao-che-do").value = state.snap ? state.snap.settings.default_mode : "step";
  if (!dlg.open) dlg.showModal();
  $("giao-yeu-cau").focus();
}

async function submitNewTask(ev) {
  ev.preventDefault();
  const form = $("form-giao");
  const out = await act(form, "/api/giao", { yeu_cau: $("giao-yeu-cau").value, che_do: $("giao-che-do").value });
  if (!out) return;
  $("giao-yeu-cau").value = "";
  $("hop-giao").close();
  toast("Đã giao việc, dự án #" + out.pid);
}

/* ================================================================ ngăn chi tiết */
async function openDetail(pid) {
  const seq = ++state.detailSeq;
  const panel = $("chi-tiet");
  const body = $("chi-tiet-than");
  $("chi-tiet-tieu-de").textContent = "Dự án #" + pid;
  body.replaceChildren(el("div", "trong-rong", "Đang tải…"));
  panel.hidden = false;
  let d;
  try {
    d = await getJson("/api/du-an/" + pid);
  } catch (e) {
    if (seq !== state.detailSeq) return;
    body.replaceChildren(el("div", "trong-rong", "Không tải được chi tiết dự án."));
    return;
  }
  if (seq !== state.detailSeq) return; // đã mở dự án khác hoặc đã đóng ngăn
  renderDetail(d);
}

function section(title, ...children) {
  const s = el("section");
  s.append(el("h3", null, title), ...children);
  return s;
}

function renderDetail(d) {
  const p = d.project;
  $("chi-tiet-tieu-de").textContent = "#" + p.id + " · " + (p.title || p.request);
  const body = $("chi-tiet-than");
  body.replaceChildren();
  const info = el("div");
  info.append(el("div", null, "Trạng thái: " + p.status_vi + (p.waiting ? " — " + waitingText(p.waiting) : "")),
    el("div", null, "Chế độ: " + p.mode), el("div", null, "Yêu cầu: " + p.request));
  if (p.folder) info.append(el("div", "du-an-phu", "Thư mục: " + p.folder));
  body.append(section("THÔNG TIN", info));
  if (d.videos && d.videos.length) {
    body.append(section("VIDEO", ...d.videos.map((rel) => videoFigure(p.id, rel))));
  }
  if (d.dang_bai) body.append(section("ĐĂNG BÀI", el("pre", "truyen", d.dang_bai)));
  const ul = el("ul");
  for (const rel of d.files || []) {
    const li = el("li");
    const a = el("a", null, rel);
    a.href = fileUrl(p.id, rel);
    a.target = "_blank";
    a.rel = "noopener";
    li.append(a);
    ul.append(li);
  }
  body.append(section("TỆP", (d.files && d.files.length) ? ul : el("div", "trong-rong", "Chưa có tệp.")));
}

function closeDetail() {
  state.detailSeq++;
  $("chi-tiet").hidden = true;
  $("chi-tiet-than").replaceChildren(); // dừng video đang phát
}

/* ================================================================ khởi động */
function init() {
  $("che-do-mac-dinh").addEventListener("change", onModeChange);
  $("lich").addEventListener("change", onScheduleChange);
  $("nhac-nen").addEventListener("change", onMusicChange);
  $("am-luong-nhac").addEventListener("input", onVolumeInput);
  $("am-luong-nhac").addEventListener("change", onVolumeChange);
  $("khoang-cach-dang").addEventListener("input", () => { $("khoang-cach-dang").dataset.dangSua = "1"; });
  $("khoang-cach-dang").addEventListener("change", onGapChange);
  window.addEventListener("hashchange", route);
  $("nut-giao").addEventListener("click", openNewTask);
  $("form-giao").addEventListener("submit", submitNewTask);
  $("giao-huy").addEventListener("click", () => $("hop-giao").close());
  $("chi-tiet-dong").addEventListener("click", closeDetail);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("chi-tiet").hidden && !$("hop-giao").open) closeDetail();
  });
  window.addEventListener("resize", scheduleEdges);
  if (window.ResizeObserver) new ResizeObserver(scheduleEdges).observe($("so-do-than"));
  trackHeaderHeight();
  route();
  poll();
}

init();
