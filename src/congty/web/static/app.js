/* Bảng điều khiển Công ty AI. Mọi chữ động đặt bằng textContent / createElement (không innerHTML). */
"use strict";

const POLL_MS = 2000;
const SVG_NS = "http://www.w3.org/2000/svg";
const BADGE = { claude: "C", codex: "G", chatgpt: "G", gemini: "Ge" };
const LABEL_MAX = 34;

const state = {
  snap: null,          // ảnh chụp gần nhất từ /api/trang-thai
  projectsKey: "",     // tránh dựng lại danh sách dự án khi không đổi
  eventsKey: "",
  approvals: new Map(), // pid -> {key, el}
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

function button(text, cls, onClick) {
  const b = el("button", "nut" + (cls ? " " + cls : ""), text);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}

/** Nút nguy hiểm không dùng hộp thoại trình duyệt: bấm lần đầu chỉ đổi chữ thành
 *  "Bấm lần nữa để bỏ"; bấm lần hai trong 3 giây mới làm; quá 3 giây thì trở lại như cũ. */
function confirmButton(text, cls, onConfirm) {
  let timer = null;
  const b = button(text, cls, () => {
    if (timer !== null) {
      disarm();
      onConfirm();
      return;
    }
    b.textContent = "Bấm lần nữa để bỏ";
    b.classList.add("dang-hoi");
    timer = setTimeout(disarm, 3000);
  });
  function disarm() {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    b.textContent = text;
    b.classList.remove("dang-hoi");
  }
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
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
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

/** Chạy một hành động: khóa các nút trong `scope` khi đang gửi, làm mới ngay khi xong. */
async function act(scope, path, body) {
  const buttons = scope ? Array.from(scope.querySelectorAll("button")) : [];
  buttons.forEach((b) => { b.disabled = true; });
  const out = await postJson(path, body);
  buttons.forEach((b) => { b.disabled = false; });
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
  renderLeader(snap.leader);
  renderWorkers(snap.workers);
  drawEdges();
  renderApprovals(snap.projects);
  renderProjects(snap.projects);
  renderLog(snap.events);
}

/* ================================================================ thanh trên */
function renderTopBar(snap) {
  const name = snap.company.name || snap.company.id;
  $("ten-cong-ty").textContent = name;
  document.title = "Bảng điều khiển · " + name;
  renderOtherCompanies(snap.company.others || []);
  $("dem-dang-lam").textContent = snap.counts.dang_lam;
  $("dem-ranh").textContent = snap.counts.ranh;
  $("dem-het").textContent = snap.counts.het_han_muc;

  const mode = $("che-do-mac-dinh");
  if (document.activeElement !== mode && !mode.disabled) mode.value = snap.settings.default_mode;
  const sch = $("lich");
  if (!sch.disabled) sch.checked = !!snap.settings.schedule_enabled;
  $("lich-chu").textContent = sch.checked ? "bật" : "tắt";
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

async function onModeChange() {
  const sel = $("che-do-mac-dinh");
  sel.disabled = true;
  const out = await postJson("/api/cai-dat", { default_mode: sel.value });
  sel.disabled = false;
  if (out) toast("Chế độ mặc định: " + out.default_mode);
  refreshNow();
}

async function onScheduleChange() {
  const box = $("lich");
  box.disabled = true;
  const out = await postJson("/api/cai-dat", { schedule_enabled: box.checked });
  box.disabled = false;
  if (out) toast(out.schedule_enabled ? "Đã bật lịch" : "Đã tắt lịch");
  refreshNow();
}

/* ================================================================ sơ đồ: thẻ */
function badge(worker, big) {
  const kind = BADGE[worker.kind] ? worker.kind : "khac";
  const text = BADGE[worker.kind] || (worker.label || worker.id || "?").charAt(0).toUpperCase();
  return el("span", "huy-hieu " + kind + (big ? " lon" : ""), text);
}

function statusPill(w) {
  const pill = el("span", "trang-thai " + w.status, w.status_vi);
  if (w.status === "dang_lam" && w.elapsed) pill.append(el("span", null, "·"), el("span", "gio", w.elapsed));
  return pill;
}

function taskLine(w) {
  if (w.status === "dang_lam") return el("div", "viec", w.task || "đang làm việc");
  if (w.status === "het_han_muc") return el("div", "viec trong", "nghỉ, mở lại lúc " + (w.reopen || "?"));
  return el("div", "viec trong", "chờ giao việc");
}

function bar(label, pct) {
  const row = el("div", "thanh-han-muc");
  const fill = el("div", "thanh-day" + (pct >= 90 ? " do" : pct >= 70 ? " cam" : ""));
  fill.style.width = Math.max(0, Math.min(100, pct)) + "%";
  const track = el("div", "thanh-ray");
  track.append(fill);
  row.append(el("span", null, label), track, el("span", "thanh-so", pct + "%"));
  return row;
}

function quotaBars(w) {
  const box = el("div", "thanh-nhom");
  box.append(bar("5 giờ", w.pct_5h), bar("Tuần", w.pct_week), el("div", "uoc-tinh", "hạn mức ước tính"));
  return box;
}

function renderLeader(w) {
  const card = $("truong-nhom");
  card.className = "the-truong-nhom st-" + w.status;
  const title = el("div", "truong-nhom-ten", "★ " + w.label);
  card.replaceChildren(badge(w, true), title, el("div", "truong-nhom-vai", "Trưởng nhóm"),
    statusPill(w));
  if (w.status === "dang_lam") card.append(taskLine(w));
  card.append(quotaBars(w));
}

function workerCard(w) {
  const card = el("div", "the-tho st-" + w.status);
  card.dataset.id = w.id;
  const mid = el("div", "tho-giua");
  const line1 = el("div", "tho-dong1");
  line1.append(el("span", "tho-ten", w.label), statusPill(w));
  mid.append(line1);
  if (w.departments && w.departments.length > 1) mid.append(el("div", "phong", w.departments.join(" · ")));
  else if (w.departments && w.departments.length === 1) mid.append(el("div", "phong", w.departments[0]));
  const task = taskLine(w);
  if (w.task) task.title = w.task;
  mid.append(task);
  card.append(badge(w, false), mid, quotaBars(w));
  return card;
}

function renderWorkers(workers) {
  const list = workers.slice().sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const box = $("tho");
  if (!list.length) {
    box.replaceChildren(el("div", "trong-rong", "Chưa có thợ nào trong các phòng ban."));
    return;
  }
  box.replaceChildren(...list.map(workerCard));
}

/* ================================================================ sơ đồ: đường nối */
function drawEdges() {
  const snap = state.snap;
  const area = $("so-do-than");
  const layer = $("duong-noi");
  layer.replaceChildren();
  if (!snap) return;
  const base = area.getBoundingClientRect();
  layer.setAttribute("viewBox", "0 0 " + base.width + " " + base.height);
  const lead = $("truong-nhom").getBoundingClientRect();
  const x1 = lead.right - base.left;
  const y1 = lead.top + lead.height / 2 - base.top;
  const links = snap.links || [];
  const labels = [];
  for (const card of $("tho").querySelectorAll(".the-tho")) {
    const w = snap.workers.find((x) => x.id === card.dataset.id);
    if (!w) continue;
    const r = card.getBoundingClientRect();
    const x2 = r.left - base.left;
    const y2 = r.top + r.height / 2 - base.top;
    const dx = Math.max(40, (x2 - x1) * 0.5);
    const d = "M" + x1 + "," + y1 + " C" + (x1 + dx) + "," + y1 + " " + (x2 - dx) + "," + y2 + " " + x2 + "," + y2;
    const mine = links.filter((l) => l.to === w.id);
    if (!mine.length) {
      const cls = w.status === "het_han_muc" ? "dung" : "nghi";
      layer.append(svg("path", { d: d, class: cls + " s-" + w.status, "data-to": w.id }));
      continue;
    }
    for (const l of mine) {
      const cls = l.state === "bao_cao" ? "s-bao_cao" : "s-" + w.status;
      layer.append(svg("path", { d: d, class: "lien-ket " + l.state + " " + cls,
        "data-to": w.id, "data-state": l.state }));
      if (l.label) labels.push({ link: l, x: (x1 + x2) / 2, y: (y1 + y2) / 2 + (l.state === "bao_cao" ? 14 : 0) });
    }
  }
  labels.forEach(drawLabel);
}

function drawLabel(item) {
  const layer = $("duong-noi");
  const g = svg("g", { class: "nhan " + item.link.state, "data-to": item.link.to });
  const tip = svg("title");
  tip.textContent = item.link.label;
  const rect = svg("rect", { rx: 9, ry: 9 });
  const text = svg("text", { x: item.x, y: item.y });
  text.textContent = shorten(item.link.label, LABEL_MAX);
  g.append(tip, rect, text);
  layer.append(g);
  const box = text.getBBox();
  rect.setAttribute("x", box.x - 8);
  rect.setAttribute("y", box.y - 3);
  rect.setAttribute("width", box.width + 16);
  rect.setAttribute("height", box.height + 6);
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
      button("Chọn", "xanh nho", () => act(card, "/api/duyet", { pid: p.id, chon: i + 1 })));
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
  if (isVideo) row.append(button("Đạt", "xanh", () => act(card, "/api/duyet", { pid: p.id })));
  else if (!ideaStep) row.append(button("Duyệt", "xanh", () => act(card, "/api/duyet", { pid: p.id })));
  if (!isVideo) {
    const fb = el("textarea", "gop-y");
    fb.rows = 1;
    fb.placeholder = "Góp ý để làm lại (không bắt buộc với Duyệt)";
    row.append(fb, button("Trả lại", null, () => {
      const text = fb.value.trim();
      if (!text) { toast("Hãy viết góp ý trước khi trả lại", true); fb.focus(); return; }
      act(card, "/api/duyet", { pid: p.id, gop_y: text });
    }));
  }
  row.append(button("Chi tiết", null, () => openDetail(p.id)),
    confirmButton("Bỏ", "nguy", () => dropProject(card, p)));
  return row;
}

function dropProject(scope, p) {
  act(scope, "/api/bo", { pid: p.id });
}

/* ================================================================ dự án */
function renderProjects(projects) {
  const key = JSON.stringify(projects);
  if (key === state.projectsKey) return;
  state.projectsKey = key;
  const box = $("du-an-ds");
  if (!projects.length) {
    box.replaceChildren(el("div", "trong-rong", "Chưa có dự án. Bấm “+ Giao việc mới” để bắt đầu."));
    return;
  }
  box.replaceChildren(...projects.map(projectRow));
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
    btns.append(button("Thử lại", "nho xanh", () => act(row, "/api/thu-lai", { pid: p.id })),
      confirmButton("Bỏ", "nho nguy", () => dropProject(row, p)));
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
  const panel = $("chi-tiet");
  const body = $("chi-tiet-than");
  $("chi-tiet-tieu-de").textContent = "Dự án #" + pid;
  body.replaceChildren(el("div", "trong-rong", "Đang tải…"));
  panel.hidden = false;
  let d;
  try {
    d = await getJson("/api/du-an/" + pid);
  } catch (e) {
    body.replaceChildren(el("div", "trong-rong", "Không tải được chi tiết dự án."));
    return;
  }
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
  $("chi-tiet").hidden = true;
  $("chi-tiet-than").replaceChildren(); // dừng video đang phát
}

/* ================================================================ khởi động */
function init() {
  $("che-do-mac-dinh").addEventListener("change", onModeChange);
  $("lich").addEventListener("change", onScheduleChange);
  $("nut-giao").addEventListener("click", openNewTask);
  $("form-giao").addEventListener("submit", submitNewTask);
  $("giao-huy").addEventListener("click", () => $("hop-giao").close());
  $("chi-tiet-dong").addEventListener("click", closeDetail);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("chi-tiet").hidden && !$("hop-giao").open) closeDetail();
  });
  window.addEventListener("resize", scheduleEdges);
  if (window.ResizeObserver) new ResizeObserver(scheduleEdges).observe($("so-do-than"));
  poll();
}

init();
