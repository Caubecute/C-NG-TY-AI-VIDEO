/* Bảng điều khiển Công ty AI. Mọi chữ động đặt bằng textContent / createElement (không chèn HTML thô). */
"use strict";

const POLL_MS = 2000;
const FETCH_TIMEOUT_MS = 5000; // máy chủ treo: bỏ chờ, hiện băng đỏ, thử lại
const ARM_MS = 3000;           // nút Bỏ chờ bấm lần hai
const SVG_NS = "http://www.w3.org/2000/svg";
const BADGE = { claude: "C", codex: "G", chatgpt: "G", gemini: "Ge" };
const LABEL_MAX = 34;
const PAGES = ["tong-quan", "van-phong", "dang-bai", "tai-khoan", "cai-dat"];
const OFFICE_FALLBACK = "Máy/trình duyệt này không hiển thị được 3D";
const PLATFORM_VI = { youtube: "YouTube", tiktok: "TikTok", facebook: "Facebook", instagram: "Instagram" };
const POST_STATUS_VI = { cho: "Chờ đăng", dang_tai: "Đang tải lên", da_dang: "Đã đăng", loi: "Lỗi", huy: "Đã hủy" };
const KIND_VI = { video: "Video dài", short: "Shorts", reel: "Reels", page_video: "Video trên Trang" };
const EMPTY_POSTS = {
  cho: "Không có bài nào đang chờ đăng.", dang_tai: "Không có bài nào đang tải lên.",
  da_dang: "Chưa có bài nào đã đăng.", loi: "Không có bài lỗi.", huy: "Không có bài nào đã hủy.",
};
/* Mỗi thẻ là một ứng dụng; Facebook và Instagram dùng chung ứng dụng Meta. */
const APP_GROUPS = [
  { app: "youtube", title: "YouTube", platforms: ["youtube"], review: "youtube",
    idHint: "…apps.googleusercontent.com", where: "Google Cloud Console" },
  { app: "tiktok", title: "TikTok", platforms: ["tiktok"], review: "tiktok",
    idHint: "Client key trên TikTok for Developers", where: "TikTok for Developers" },
  { app: "meta", title: "Ứng dụng Meta", sub: "Facebook · Instagram", platforms: ["facebook", "instagram"],
    review: null, idHint: "App ID trên Meta for Developers", where: "Meta for Developers" },
];
const APP_OF = { youtube: "youtube", tiktok: "tiktok", facebook: "meta", instagram: "meta" };
const ADD_LABEL = { facebook: "Thêm Trang Facebook", instagram: "Thêm tài khoản Instagram" };

const state = {
  snap: null,          // ảnh chụp gần nhất từ /api/trang-thai
  eventsKey: {},      // id danh sách nhật ký -> khóa lần vẽ trước
  office: { mod: null, loading: false, failed: false }, // trang Văn phòng (office.js, tải lười)
  approvals: new Map(), // pid -> {key, el}
  stage: null, filter: "all",
  projectRows: new Map(), // pid -> {key, el}
  leader: null,         // khung thẻ trưởng nhóm (dựng một lần)
  workers: new Map(),   // id -> khung thẻ thợ
  edges: new Map(),     // khóa -> <path>
  labels: new Map(),    // khóa -> {g, tip, rect, text, sig}
  armed: new Map(),     // khóa nút Bỏ -> lúc hết chờ (ms)
  detailSeq: 0,         // chỉ nhận câu trả lời chi tiết mới nhất
  acc: { data: null, cards: new Map(), rows: new Map(), gen: 0, loading: false, again: false },
  posts: { filter: "cho", rows: new Map(), seq: 0, loaded: false },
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
function confirmButton(text, cls, key, onConfirm, armedText) {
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
    b.textContent = armedText || "Bấm lần nữa để bỏ";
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
  setText($("truc-tiep"), ok ? "Trực tiếp" : "Mất kết nối");
  $("truc-tiep").classList.toggle("offline", !ok);
}

/* ================================================================ gọi máy chủ */
async function getJson(path) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  try {
    const r = await fetch(path, { cache: "no-store", signal: ctrl.signal });
    if (!r.ok) {
      let msg = "Lỗi máy chủ (" + r.status + ")";
      try { const d = await r.json(); if (d && d.loi) msg = d.loi; } catch (e) { /* giữ msg */ }
      throw new Error(msg);
    }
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
      refreshPage();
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
  renderFlow(snap);
  renderApprovals(snap.projects);
  renderProjects(snap.projects);
  renderLog(snap.events, "nhat-ky-ds");
  renderOfficeSide(snap);
  if (state.office.mod) {
    try { state.office.mod.update(snap); } catch (e) { console.error("Lỗi vẽ văn phòng:", e); }
  }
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
  if (cur === "van-phong") ensureOffice();
  if (cur === "cai-dat") loadPlan();
  if (state.office.mod) state.office.mod.setActive(cur === "van-phong");
  if (state.snap) refreshPage();
}

/** Trang Tài khoản / Đăng bài tải dữ liệu riêng, chỉ khi đang mở. */
function refreshPage() {
  const cur = currentPage();
  if (cur === "tai-khoan") loadAccounts();
  else if (cur === "dang-bai") loadPosts();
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
  setText($("ten-cong-ty"), name);
  document.title = "Bảng điều khiển · " + name;
  renderOtherCompanies(snap.company.others || []);
  setText($("dem-dang-lam"), snap.counts.dang_lam);
  setText($("dem-ranh"), snap.counts.ranh);
  setText($("dem-het"), snap.counts.het_han_muc);
  const loi = Number(snap.posts_loi) || 0;
  for (const id of ["dem-bai-loi", "loc-loi-dem"]) {
    const b = $(id);
    setText(b, loi);
    setAttr(b, "title", loi + " bài đăng lỗi");
    setHidden(b, loi === 0);
  }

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
  if (!out) return;
  if (out.schedule_enabled) {
    try {
      const plan = await getJson("/api/lich");
      if (!plan.times.length) {
        toast("Lịch chưa có giờ chạy. Vào Cài đặt → Lịch sản xuất để thêm giờ.");
        return;
      }
    } catch (e) { /* đã lưu công tắc */ }
  }
  toast(out.schedule_enabled ? "Đã bật lịch" : "Đã tắt lịch");
}

/* ================================================================ trang cài đặt */
function showPlan(plan) {
  $("lich-gio").value = plan.times.join(", ");
  $("lich-yen").value = plan.quiet_hours.join(", ");
  $("lich-chu-de").value = plan.request;
  const review = $("lich-duyet");
  review.checked = plan.review_required || plan.final_review || (!plan.custom && !plan.times.length);
  review.disabled = !!plan.review_required;
  $("lich-canh-bao").hidden = review.checked;
  $("lich-goc").disabled = !plan.custom;
  const source = plan.custom ? "Đang dùng lịch đã lưu trên máy." : "Đang dùng lịch trong company.yaml.";
  $("lich-nguon").textContent = source + (plan.times.length ?
    " Bật hoặc tắt lịch ở Tổng quan." : " Chưa có giờ giao việc.");
}

async function loadPlan() {
  const fieldset = $("lich-o");
  if (!fieldset.disabled || fieldset.dataset.loading) return;
  fieldset.dataset.loading = "1";
  $("lich-thu-lai").hidden = true;
  try {
    showPlan(await getJson("/api/lich"));
    fieldset.disabled = false;
  } catch (e) {
    $("lich-nguon").textContent = "Không tải được lịch.";
    $("lich-thu-lai").hidden = false;
  } finally {
    delete fieldset.dataset.loading;
  }
}

async function savePlan(reset) {
  const fieldset = $("lich-o");
  if (fieldset.disabled) return;
  fieldset.disabled = true;
  fieldset.dataset.loading = "1";
  const data = reset ? { reset: true } : { times: $("lich-gio").value,
    quiet_hours: $("lich-yen").value, request: $("lich-chu-de").value,
    final_review: $("lich-duyet").checked };
  const plan = await postJson("/api/lich", data);
  if (plan) {
    showPlan(plan);
    toast(reset ? "Đã dùng lại lịch trong company.yaml." : "Đã lưu lịch. Giữ nguyên công tắc Lịch ở Tổng quan.");
    refreshNow();
  }
  fieldset.disabled = false;
  delete fieldset.dataset.loading;
}

function formatNumber(n) {
  return String(Math.round(Number(n) * 100) / 100);
}

/** Không ghi đè ô chủ công ty đang sửa (`dang-sua`) hoặc đang gửi (`disabled`), trừ ô `force`. */
function renderSettings(st, force) {
  setText($("lich-trang-thai"), st.schedule_enabled ? "Lịch đang bật" : "Lịch đang tắt");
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
  v.name = el("span", "tho-ten");
  v.phong = el("div", "phong");
  const mid = el("div", "tho-giua");
  const line1 = el("div", "tho-dong1");
  line1.append(v.name, v.pill);
  mid.append(line1, v.phong, v.task);
  v.root.append(v.badge, mid, bars);
  return v;
}

function updateCard(v, w) {
  setAttr(v.root, "class", (v.isLeader ? "the-truong-nhom" : "the-tho") + " st-" + w.status);
  const b = badgeParts(w);
  setAttr(v.badge, "class", "huy-hieu " + b.kind);
  setText(v.badge, b.text);
  setText(v.name, w.label.replace(/ \((trưởng nhóm|dựng video).*\)$/i, ""));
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
  const depts = (w.departments || []).map((name) => name.replace(/^Phòng /, ""));
  if (v.isLeader) depts.unshift("Trưởng nhóm");
  setText(v.phong, depts.join(" · "));
  setHidden(v.phong, depts.length === 0);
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
  else if (step === "video") body.append(reviewVideo(p, d, card));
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
  for (const rel of vids) box.append(videoFigure(p.id, rel, d.files, "320"));
  return box;
}

function downloadLinks(pid, rel, files) {
  const row = el("div", "tai-ban");
  const link = (title, path) => {
    const a = el("a", "nut nho", title);
    a.download = baseName(path);
    a.href = fileUrl(pid, path);
    row.append(a);
  };
  link("Tải MP4", rel);
  const subtitle = rel.slice(0, -4) + ".srt";
  if (files && files.includes(subtitle)) link("Tải phụ đề SRT", subtitle);
  return row;
}

function videoFigure(pid, rel, files, width) {
  const fig = el("figure");
  const v = el("video");
  v.controls = true;
  v.preload = "none";
  v.src = fileUrl(pid, rel);
  if (width) v.width = Number(width);
  fig.append(el("figcaption", null, rel), v, downloadLinks(pid, rel, files));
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

/* ================================================================ xưởng sản xuất */
const ICONS = {
  "tong-quan": "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  "van-phong": "M3 21h18 M5 21V4l10-2v19 M15 9h5v12 M9 8h2 M9 12h2 M9 16h2",
  "dang-bai": "M21 3 3 10l8 3 3 8z M11 13 21 3",
  "tai-khoan": "M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-2a8 6 0 0 1 16 0v2",
  "cai-dat": "M4 7h5 M14 7h6 M4 17h9 M18 17h2 M14 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0 M18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0",
  y_tuong: "M9 17c0-3-4-3-4-8a7 7 0 1 1 14 0c0 5-4 5-4 8z M10 21h4 M12 17v-5l-2-2 M12 12l2-2",
  content: "M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",
  tao_noi_dung: "M15 4h5v17H4V4h5 M9 2h6v5H9z M8 12h8 M8 16h5",
  dao_dien: "M3 10h18v11H3z M3 10 2 6l18-4 1 4z M7 5l3 3 M14 4l3 3 M7 14h10 M7 17h6",
  video: "M2 5h14v14H2z M16 10l6-4v12l-6-4 M8 10l3 2-3 2z",
  folder: "M3 19V5h7l2 3h9v11H3z M3 11h18",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6",
  activity: "M2 12h5l3-9 4 18 3-9h5",
  calendar: "M3 5h18v16H3z M3 10h18 M8 3v4 M16 3v4 M8 15h3 M14 15h2",
  team: "M14 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M3 21v-2a7 5 0 0 1 14 0v2 M17 5q5 3 0 6 M19 15q3 1 3 5",
  check: "M21 12a9 9 0 1 1-9-9 M9 11l3 3 9-10",
};
const STAGE_NAMES = { y_tuong: "Ý tưởng", content: "Viết truyện", tao_noi_dung: "Kịch bản",
  dao_dien: "Đạo diễn", video: "Dựng video" };

function icon(name) {
  const node = svg("svg", { "aria-hidden": "true", viewBox: "0 0 24 24", class: "icon",
    fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round" });
  node.append(svg("path", { d: ICONS[name] || ICONS.activity }));
  return node;
}

function stageName(id) {
  const step = state.snap.pipeline.find((s) => s.id === id);
  return STAGE_NAMES[id] || (step && step.label) || id;
}

function renderFlow(snap) {
  const box = $("cac-buoc");
  const key = JSON.stringify(snap.pipeline);
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.replaceChildren(...snap.pipeline.map((s) => {
      const b = button("", "buoc", () => {
        state.stage = state.stage === s.id ? null : s.id;
        state.filter = "all";
        $("tim-du-an").value = "";
        renderFlow(state.snap);
        renderProjects(state.snap.projects);
      });
      b.dataset.stage = s.id;
      const label = el("span");
      label.append(el("strong", null, stageName(s.id)), el("small"));
      b.append(icon(s.id), label);
      return b;
    }));
  }
  for (const b of box.children) {
    const count = snap.projects.filter((p) => p.stage === b.dataset.stage).length;
    setAttr(b, "aria-pressed", b.dataset.stage === state.stage);
    setText(b.querySelector("small"), count + " dự án");
    b.classList.toggle("co-viec", count > 0);
  }
  setHidden($("bo-loc"), !state.stage);
  if (state.stage) setText($("bo-loc"), stageName(state.stage) + "  ×");
}

function searchKey(s) {
  return s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d");
}

function visibleProjects(projects) {
  const term = searchKey($("tim-du-an").value.trim());
  const matches = projects.filter((p) => (!state.stage || p.stage === state.stage) &&
    searchKey("#" + p.id + " " + (p.title || "") + " " + p.request).includes(term));
  function fits(p, filter) {
    if (filter === "blocked") return ["waiting_quota", "error"].includes(p.status) || (p.posts && p.posts.loi);
    return filter === "all" || p.status === filter;
  }
  for (const b of $("loc-du-an").children) {
    const count = matches.filter((p) => fits(p, b.dataset.filter)).length;
    setAttr(b, "aria-pressed", b.dataset.filter === state.filter);
    setAttr(b, "data-count", count);
  }
  const out = matches.filter((p) => fits(p, state.filter));
  setText($("so-du-an"), out.length);
  return out;
}

function progressText(p) {
  const v = p.video;
  if (!v || !v.total) return "";
  const parts = [v.done + "/" + v.total + " video"];
  if (v.current || v.focus) parts.push((v.current || v.focus) + ".mp4");
  if (v.reused) parts.push("dùng lại " + v.reused);
  return parts.join(" · ");
}

function reviewVideo(p, d, card) {
  const box = el("div", "xem-video");
  const files = (d.videos || []).filter((f) => /^video\/(ban_dai|phan_\d+)\.mp4$/.test(f));
  if (!files.length) return videoList(p, d);
  const controls = el("form", "tuy-chinh");
  const player = el("video");
  player.controls = true;
  player.preload = "none";
  const video = el("select");
  for (const file of files) {
    const name = baseName(file);
    const label = name === "ban_dai.mp4" ? "Bản dài" : "Phần " + parseInt(name.slice(5), 10);
    video.add(new Option(label + " · " + name, file));
  }
  const voice = el("select");
  for (const [name, value] of [["Theo đạo diễn", ""], ["Hoài My", "vi-VN-HoaiMyNeural"], ["Nam Minh", "vi-VN-NamMinhNeural"]]) {
    voice.add(new Option(name, value));
  }
  const rate = el("select");
  rate.add(new Option("Theo đạo diễn", ""));
  for (const v of ["-10%", "-5%", "+0%", "+5%", "+10%", "+15%", "+20%"]) rate.add(new Option(v, v));
  const mute = el("input");
  mute.type = "checkbox";
  const label = el("label", "tat-nhac");
  label.append(mute, "Tắt nhạc nền cho bản này");
  const submit = el("button", "nut chinh", "Dựng lại bản này");
  submit.type = "submit";
  const preview = el("div", "xem-ban");
  const pick = () => {
    preview.replaceChildren(player, downloadLinks(p.id, video.value, d.files));
    player.src = fileUrl(p.id, video.value);
    voice.value = rate.value = "";
    mute.checked = false;
  };
  if (p.video && p.video.focus && files.includes("video/" + p.video.focus + ".mp4")) {
    video.value = "video/" + p.video.focus + ".mp4";
  }
  video.addEventListener("change", pick);
  pick();
  controls.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = baseName(video.value).slice(0, -4);
    const out = await act(card, "/api/dung-lai", { pid: p.id, ten: name, giong: voice.value || null,
      toc_do: rate.value || null, tat_nhac: mute.checked }, true);
    if (out) {
      player.pause();
      player.removeAttribute("src");
      player.load();
      state.approvals.delete(p.id);
      card.remove();
      toast("Đã giao dựng lại " + name + ".mp4. Bạn sẽ duyệt lại trước khi đăng.");
      refreshNow();
    }
  });
  controls.append(field("Video đang xem", video), field("Giọng đọc", voice), field("Tốc độ", rate),
    label, submit, el("small", "Các video khác được giữ nguyên. Nút Đạt duyệt cả dự án."));
  box.append(preview, controls);
  return box;
}

/* ================================================================ dự án */
function renderProjects(all) {
  const projects = visibleProjects(all);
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
    if (box.dataset.empty !== String(!all.length) || !box.querySelector(".trong-rong")) {
      box.dataset.empty = String(!all.length);
      const empty = el("div", "trong-rong du-an-trong");
      empty.append(icon("video"), el("strong", null, all.length ? "Không có dự án phù hợp" : "Chưa có dự án"));
      if (all.length) empty.append(button("Xóa bộ lọc", "nho", resetProjectFilters));
      else empty.append(button("Tạo video đầu tiên", "nho", openNewTask));
      box.replaceChildren(empty);
    }
    return;
  }
  syncChildren(box, projects.map((p) => state.projectRows.get(p.id).el));
}

function projectRow(p) {
  const row = el("div", "du-an-dong");
  const name = el("div", "du-an-ten");
  name.append(el("div", null, p.title || p.request));
  name.title = p.error || p.request;
  const sub = [];
  if (p.status === "done") {
    if (p.posts) {
      for (const status of ["loi", "dang_tai", "cho", "da_dang", "huy"]) {
        if (p.posts[status]) sub.push(p.posts[status] + " bài " + POST_STATUS_VI[status].toLowerCase());
      }
    } else sub.push("Chưa lên lịch đăng");
  } else if (p.waiting) sub.push(waitingText(p.waiting));
  else if (p.stage) sub.push(stageName(p.stage));
  if (p.video) sub.push(progressText(p));
  if (p.error) sub.push(p.error);
  const meta = el("div", "du-an-phu", sub.join(" · "));
  name.append(meta);
  if (p.posts && p.posts.loi) meta.classList.add("co-loi");
  if (p.video && p.video.total && p.status === "running") {
    const progress = el("progress");
    progress.max = p.video.total;
    progress.value = p.video.done;
    progress.setAttribute("aria-label", "Tiến độ dựng video");
    name.append(progress);
  }
  const btns = el("div", "du-an-nut");
  btns.append(button("Chi tiết", "nho", () => openDetail(p.id)));
  if (p.status === "awaiting_approval") {
    btns.append(button("Xem duyệt", "nho den-duyet", () => {
      const item = state.approvals.get(p.id);
      if (item) item.el.scrollIntoView({ block: "start" });
    }));
  }
  if (p.folder) {
    const folder = button("", "nho mo-thu-muc", () => openFolder(row, p.id));
    folder.append(icon("folder"));
    folder.title = "Mở thư mục";
    folder.setAttribute("aria-label", folder.title);
    btns.append(folder);
  }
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
function renderLog(events, listId) {
  const key = JSON.stringify(events);
  if (key === state.eventsKey[listId]) return;
  state.eventsKey[listId] = key;
  const list = $(listId);
  if (!events.length) {
    list.replaceChildren(el("li", "trong-rong", "Chưa có sự kiện."));
    return;
  }
  list.replaceChildren(...events.map((e) => {
    const li = el("li", e.kind === "error" ? "error" : null);
    li.dataset.kind = e.kind;
    li.append(el("span", "nk-gio", e.ts), el("span", "nk-chu", e.message));
    return li;
  }));
}

/* ================================================================ tiện ích đăng bài */
function pad2(n) { return String(n).padStart(2, "0"); }

/** Giờ địa phương "HH:MM dd/MM" từ giây epoch. */
function fmtTime(ts) {
  const d = new Date(Number(ts) * 1000);
  return pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + " " + pad2(d.getDate()) + "/" + pad2(d.getMonth() + 1);
}

/** Giờ của máy chủ (lần làm mới gần nhất) để "còn X giờ" khớp với lịch đăng thật. */
function serverNow() {
  return state.snap && Number.isFinite(state.snap.now) ? state.snap.now : Date.now() / 1000;
}

function untilText(secs) {
  if (secs < 3600) return "còn " + Math.max(1, Math.round(secs / 60)) + " phút";
  if (secs < 48 * 3600) return "còn " + Math.round(secs / 3600) + " giờ";
  return "còn " + Math.round(secs / 86400) + " ngày";
}

/** Gợi ý thời gian cho bài đăng: còn bao lâu, quá hạn, hay hẹn thử lại. */
function timeHint(x, now) {
  if (x.status !== "cho") return "";
  if (x.next_try_at && x.next_try_at > now) return "thử lại lúc " + fmtTime(x.next_try_at).slice(0, 5);
  const left = x.scheduled_at - now;
  if (left > 0) return untilText(left);
  return left > -600 ? "đến giờ đăng" : "quá hạn";
}

function platformBadge(p) {
  return el("span", "nen-tang-nhan nt-" + p, PLATFORM_VI[p] || p);
}

function baseName(rel) {
  const s = String(rel || "");
  return s.slice(s.lastIndexOf("/") + 1);
}

/** Trạng thái tài khoản cho người đọc: bad = phải đăng nhập lại mới đăng được. */
function accountStatus(a) {
  const days = a.expires_in_days;
  const has = days !== null && days !== undefined;
  if (a.status === "can_dang_nhap_lai" || (has && days < 0)) {
    return { text: "Cần đăng nhập lại", cls: "do", relogin: true, bad: true };
  }
  if (has && days <= 7) {
    return { text: days === 0 ? "Hết hạn trong hôm nay" : "Còn " + days + " ngày", cls: "cam", relogin: true, bad: false };
  }
  if (has) return { text: "Đang hoạt động · còn " + days + " ngày", cls: "xanh", relogin: false, bad: false };
  return { text: "Đang hoạt động", cls: "xanh", relogin: false, bad: false };
}

/** Chép chữ; trình duyệt không cho thì chọn sẵn để chủ công ty bấm Ctrl+C. */
async function copyText(text, node) {
  try {
    if (!navigator.clipboard || !window.isSecureContext) throw new Error("không có clipboard");
    await navigator.clipboard.writeText(text);
    toast("Đã chép");
  } catch (e) {
    const range = document.createRange();
    range.selectNodeContents(node);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
    toast(ok ? "Đã chép" : "Đã chọn sẵn — bấm Ctrl+C để chép");
  }
}

/* ================================================================ trang tài khoản */
async function loadAccounts() {
  const a = state.acc;
  if (a.loading) { a.again = true; return; }
  a.loading = true;
  const gen = a.gen;
  try {
    const d = await getJson("/api/tai-khoan");
    if (gen === a.gen) renderAccounts(d); // vừa có thay đổi: chờ câu trả lời mới hơn
  } catch (e) {
    if (!a.data) {
      $("tk-ds").replaceChildren(el("div", "khung trong-rong",
        "Chưa tải được danh sách tài khoản: " + e.message));
    }
  } finally {
    a.loading = false;
    if (a.again) { a.again = false; loadAccounts(); }
  }
}

function field(label, input) {
  const f = el("label", "truong");
  f.append(el("span", null, label), input);
  return f;
}

function makeAppCard(g) {
  const v = { g: g, uris: new Map(), empty: el("div", "trong-rong", "Chưa có tài khoản nào.") };
  v.root = el("section", "khung nen-tang");
  v.root.dataset.nenTang = g.app;

  const head = el("div", "khung-dau");
  const title = el("div", "nt-tieu-de");
  title.append(el("h2", null, g.title.toUpperCase()));
  if (g.sub) title.append(el("span", "nhat", g.sub));
  v.appState = el("span", "ung-dung-tt");
  head.append(title, v.appState);

  /* cột trái: ứng dụng + địa chỉ chuyển hướng */
  const left = el("div", "nt-cot");
  left.append(el("h3", null, "1. Ứng dụng của bạn"),
    el("div", "nt-ghi", "Tạo ứng dụng trên " + g.where + ", rồi dán mã vào đây. Khóa bí mật không bao giờ hiện lại sau khi lưu."));
  v.form = el("form", "ung-dung-form");
  v.form.autocomplete = "off";
  v.idInput = el("input", "o-ma");
  v.idInput.type = "text";
  v.idInput.autocomplete = "off";
  v.idInput.spellcheck = false;
  v.secretInput = el("input", "o-bi-mat");
  v.secretInput.type = "password";
  v.secretInput.autocomplete = "off";
  v.secretInput.placeholder = "Dán khóa bí mật";
  const save = el("button", "nut chinh", "Lưu");
  save.type = "submit";
  v.form.append(field("Client ID", v.idInput), field("Client Secret", v.secretInput), save);
  v.form.addEventListener("submit", (ev) => { ev.preventDefault(); saveApp(v); });
  left.append(v.form);
  const uriBox = el("div", "uri-hop");
  uriBox.append(el("div", "uri-nhan", "Địa chỉ chuyển hướng (Redirect URI) — dán vào trang nhà phát triển:"));
  for (const p of g.platforms) {
    const row = el("div", "uri-dong");
    if (g.platforms.length > 1) row.append(platformBadge(p));
    const code = el("code", "dia-chi-uri");
    row.append(code, button("Chép", "nho", () => copyText(code.textContent, code)));
    v.uris.set(p, code);
    uriBox.append(row);
  }
  left.append(uriBox);

  /* cột phải: tài khoản */
  const right = el("div", "nt-cot");
  const accHead = el("div", "nt-hang");
  accHead.append(el("h3", null, "2. Tài khoản"));
  const adds = el("div", "hang-nut");
  for (const p of g.platforms) adds.append(button(ADD_LABEL[p] || "Thêm tài khoản", "nho xanh", () => startOAuth(p)));
  accHead.append(adds);
  v.list = el("div", "tk-list");
  right.append(accHead, v.list);
  if (g.review) {
    const sw = el("label", "cong-tac kiem-duyet-o");
    v.review = el("input", "kiem-duyet");
    v.review.type = "checkbox";
    v.review.setAttribute("role", "switch");
    const knob = el("span", "cong-tac-nen");
    knob.setAttribute("aria-hidden", "true");
    sw.append(v.review, knob, el("span", "kiem-duyet-chu", "Ứng dụng đã qua kiểm duyệt"));
    v.review.addEventListener("change", () => toggleReview(v));
    const note = el("div", "nt-ghi",
      "Khi ứng dụng chưa được " + g.title + " kiểm duyệt, video chỉ đăng ở chế độ riêng tư (chỉ mình bạn xem). Bật khi ứng dụng đã được duyệt.");
    const box = el("div", "kiem-duyet-hop");
    box.append(sw, note);
    right.append(box);
  }

  const body = el("div", "nt-than");
  body.append(left, right);
  v.root.append(head, body);
  return v;
}

function renderAccounts(d) {
  const a = state.acc;
  a.data = d;
  const box = $("tk-ds");
  if (!a.cards.size) {
    for (const g of APP_GROUPS) a.cards.set(g.app, makeAppCard(g));
    box.replaceChildren(...Array.from(a.cards.values()).map((v) => v.root));
  }
  const seen = new Set();
  for (const v of a.cards.values()) updateAppCard(v, d, seen);
  for (const [id, entry] of a.rows) {
    if (!seen.has(id)) { entry.el.remove(); a.rows.delete(id); }
  }
}

function updateAppCard(v, d, seen) {
  const g = v.g;
  const app = (d.apps || {})[g.app] || {};
  setText(v.appState, app.configured ? "Đã có ứng dụng · " + app.client_id_masked : "Chưa nhập ứng dụng");
  setAttr(v.appState, "class", "ung-dung-tt " + (app.configured ? "co" : "chua"));
  setAttr(v.idInput, "placeholder", app.configured ? "Nhập mã mới nếu muốn thay" : g.idHint);
  for (const [p, code] of v.uris) setText(code, (d.redirect_uris || {})[p] || "");
  if (v.review && !v.review.disabled) v.review.checked = !!(d.da_kiem_duyet || {})[g.review];

  const mine = (d.accounts || []).filter((x) => g.platforms.includes(x.platform));
  const multi = g.platforms.length > 1;
  for (const x of mine) {
    seen.add(x.id);
    const key = JSON.stringify(x);
    const cur = state.acc.rows.get(x.id);
    if (cur && cur.key === key) continue;
    const row = accountRow(x, multi);
    if (cur) cur.el.replaceWith(row);
    state.acc.rows.set(x.id, { key: key, el: row });
  }
  syncChildren(v.list, mine.length ? mine.map((x) => state.acc.rows.get(x.id).el) : [v.empty]);
}

function accountRow(a, multi) {
  const row = el("div", "tk-dong");
  row.dataset.id = a.id;
  const name = el("div", "tk-ten");
  const line = el("div", "tk-ten-dong");
  if (multi) line.append(platformBadge(a.platform));
  line.append(el("span", "tk-ten-chu", a.name));
  line.title = a.name;
  const st = accountStatus(a);
  name.append(line, el("span", "tk-tt " + st.cls, st.text));
  const sw = el("label", "cong-tac");
  sw.title = "Tự đăng video mới của dự án vừa xong lên tài khoản này";
  const box = el("input", "tu-dong");
  box.type = "checkbox";
  box.setAttribute("role", "switch");
  box.setAttribute("aria-label", "Tự đăng — " + a.name);
  box.checked = !!a.auto_post;
  box.addEventListener("change", () => toggleAuto(a, box));
  const knob = el("span", "cong-tac-nen");
  knob.setAttribute("aria-hidden", "true");
  sw.append(box, knob, el("span", "cong-tac-chu", "Tự đăng"));
  const btns = el("div", "tk-nut");
  if (st.relogin) btns.append(button("Đăng nhập lại", "nho chinh", () => startOAuth(a.platform)));
  btns.append(confirmButton("Gỡ", "nho nguy", "go:" + a.id, () => removeAccount(row, a), "Bấm lần nữa để gỡ"));
  row.append(name, sw, btns);
  return row;
}

function appTitle(platform) {
  const g = APP_GROUPS.find((x) => x.app === APP_OF[platform]);
  return g ? g.title : platform;
}

/** Thêm / đăng nhập lại: mở luồng OAuth ngay trong tab này (máy chủ chuyển sang nền tảng). */
function startOAuth(platform) {
  const d = state.acc.data;
  const app = d && d.apps ? d.apps[APP_OF[platform]] : null;
  if (!app || !app.configured) {
    toast("Chưa có ứng dụng " + appTitle(platform) + " — nhập Client ID và Client Secret rồi bấm Lưu trước.", true);
    return;
  }
  location.assign("/oauth/" + platform + "/bat-dau");
}

async function saveApp(v) {
  const id = v.idInput.value.trim();
  const secret = v.secretInput.value.trim();
  if (!id || !secret) {
    toast("Cần nhập cả Client ID và Client Secret", true);
    (id ? v.secretInput : v.idInput).focus();
    return;
  }
  state.acc.gen++;
  const out = await act(v.form, "/api/tai-khoan/ung-dung", { nen_tang: v.g.app, client_id: id, client_secret: secret });
  if (!out) return;
  v.idInput.value = "";
  v.secretInput.value = "";
  renderAccounts(out);
  toast("Đã lưu ứng dụng " + v.g.title);
}

async function toggleAuto(a, box) {
  box.disabled = true;
  state.acc.gen++;
  const out = await postJson("/api/tai-khoan/tu-dong", { id: a.id, bat: box.checked });
  box.disabled = false;
  if (!out) { box.checked = !box.checked; return; }
  toast((box.checked ? "Bật" : "Tắt") + " tự đăng: " + a.name);
  renderAccounts(out);
}

async function toggleReview(v) {
  const box = v.review;
  box.disabled = true;
  state.acc.gen++;
  const out = await postJson("/api/tai-khoan/kiem-duyet", { nen_tang: v.g.review, bat: box.checked });
  box.disabled = false;
  if (!out) { box.checked = !box.checked; return; }
  toast(v.g.title + (box.checked ? ": video sẽ đăng công khai" : ": video sẽ đăng ở chế độ riêng tư"));
  renderAccounts(out);
}

async function removeAccount(row, a) {
  state.acc.gen++;
  const out = await act(row, "/api/tai-khoan/go", { id: a.id }, true);
  if (!out) return;
  renderAccounts(out);
  toast("Đã gỡ " + (PLATFORM_VI[a.platform] || a.platform) + ": " + a.name);
}

/* ================================================================ trang đăng bài */
function setPostFilter(status) {
  const p = state.posts;
  if (p.filter === status) return;
  p.filter = status;
  for (const b of document.querySelectorAll("#loc-bai .loc-nut")) {
    setAttr(b, "aria-pressed", b.dataset.status === status ? "true" : "false");
  }
  p.rows.clear();
  p.loaded = false;
  $("bai-ds").replaceChildren(el("div", "trong-rong", "Đang tải…"));
  loadPosts();
}

async function loadPosts() {
  const p = state.posts;
  const seq = ++p.seq;
  const filter = p.filter;
  let d;
  try {
    d = await getJson("/api/bai-dang?status=" + encodeURIComponent(filter));
  } catch (e) {
    if (seq === p.seq && !p.loaded) {
      $("bai-ds").replaceChildren(el("div", "trong-rong", "Chưa tải được danh sách bài đăng: " + e.message));
    }
    return;
  }
  if (seq !== p.seq) return; // đã đổi bộ lọc / có lần tải mới hơn
  p.loaded = true;
  renderPosts(d.posts || [], filter);
}

function renderPosts(posts, filter) {
  const p = state.posts;
  const box = $("bai-ds");
  const now = serverNow();
  const seen = new Set();
  for (const x of posts) {
    seen.add(x.id);
    const hint = timeHint(x, now);
    const key = JSON.stringify(x) + "|" + hint;
    const cur = p.rows.get(x.id);
    if (cur && cur.key === key) continue;
    const row = postRow(x, hint);
    if (cur) cur.el.replaceWith(row);
    p.rows.set(x.id, { key: key, el: row });
  }
  for (const [id, entry] of p.rows) {
    if (!seen.has(id)) { entry.el.remove(); p.rows.delete(id); }
  }
  if (!posts.length) {
    const msg = EMPTY_POSTS[filter] || "Không có bài nào.";
    const cur = box.querySelector(":scope > .trong-rong");
    if (!cur || cur.textContent !== msg || box.children.length !== 1) box.replaceChildren(el("div", "trong-rong", msg));
    return;
  }
  syncChildren(box, posts.map((x) => p.rows.get(x.id).el));
}

function safeUrl(u) {
  return typeof u === "string" && /^https?:\/\//i.test(u) ? u : null;
}

function postRow(x, hint) {
  const row = el("div", "bai-dong");
  row.dataset.id = x.id;
  const main = el("div", "bai-chinh");
  const line1 = el("div", "bai-dong1");
  line1.append(el("span", "bai-tk", x.account_name || "(tài khoản đã gỡ)"),
    el("span", "bai-da", "#" + x.project_id + " · " + (x.project_title || "")));
  const kind = KIND_VI[x.kind] || x.kind;
  main.append(line1, el("div", "bai-phu", baseName(x.file) + " · " + kind));
  if (x.error) main.append(el("div", x.status === "loi" ? "bai-loi" : "bai-canh-bao", x.error));
  const url = safeUrl(x.url);
  if (url) {
    const a = el("a", "bai-link", "Xem bài đăng ↗");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    main.append(a);
  }
  const when = el("div", "bai-gio");
  when.append(el("div", null, fmtTime(x.scheduled_at)));
  if (hint) when.append(el("div", "bai-goi-y" + (hint === "quá hạn" ? " qua-han" : ""), hint));
  const btns = el("div", "bai-nut");
  if (x.status === "loi") {
    btns.append(button("Thử lại", "nho xanh", () => retryPost(row, x)));
  }
  if (x.status === "huy") {
    btns.append(button("Đăng lại", "nho xanh", () => restorePost(row, x)));
  }
  if (x.status === "cho" || x.status === "loi" || x.status === "huy") {
    btns.append(confirmButton("Đánh dấu đã đăng", "nho", "da-dang:" + x.id, () => markPosted(row, x), "Bấm lần nữa để xác nhận"));
  }
  if (x.status === "cho" || x.status === "loi") {
    btns.append(confirmButton("Hủy", "nho nguy", "huy:" + x.id, () => cancelPost(row, x), "Bấm lần nữa để hủy"));
  }
  row.append(platformBadge(x.platform), main, when, el("span", "bai-tt tt-" + x.status, POST_STATUS_VI[x.status] || x.status), btns);
  return row;
}

async function retryPost(row, x) {
  const out = await act(row, "/api/bai-dang/thu-lai", { id: x.id }, true);
  if (out) toast("Đã đưa bài vào hàng chờ, sẽ đăng ở lượt tới");
}

async function restorePost(row, x) {
  const out = await act(row, "/api/bai-dang/thu-lai", { id: x.id }, true);
  if (out) toast("Đã đưa bài trở lại hàng chờ");
}

async function markPosted(row, x) {
  const out = await act(row, "/api/bai-dang/da-dang", { id: x.id }, true);
  if (out) toast("Đã đánh dấu đã đăng");
}

async function cancelPost(row, x) {
  const out = await act(row, "/api/bai-dang/huy", { id: x.id }, true);
  if (out) toast("Đã hủy bài đăng");
}

/* ================================================================ chi tiết: mục Đăng */
function dangSection(pid, seq) {
  const s = el("section", "dang-muc");
  const body = el("div", "dang-than", "Đang tải tài khoản…");
  s.append(el("h3", null, "ĐĂNG"), body);
  loadDangSection(pid, seq, s, body);
  return s;
}

async function loadDangSection(pid, seq, sec, body) {
  let acc;
  let posts;
  try {
    [acc, posts] = await Promise.all([getJson("/api/tai-khoan"), getJson("/api/bai-dang?pid=" + pid)]);
  } catch (e) {
    if (seq !== state.detailSeq) return;
    body.replaceChildren(el("div", "trong-rong", "Chưa tải được tài khoản: " + e.message));
    return;
  }
  if (seq !== state.detailSeq) return;
  body.replaceChildren();
  const accounts = acc.accounts || [];
  const list = el("div", "dang-tk-ds");
  const mini = el("div", "bai-nho-ds");
  if (!accounts.length) {
    const go = el("a", null, "Vào trang Tài khoản để thêm");
    go.href = "#tai-khoan";
    go.addEventListener("click", closeDetail);
    const empty = el("div", "trong-rong", "Chưa có tài khoản nào. ");
    empty.append(go);
    body.append(empty);
  } else {
    for (const a of accounts) {
      const st = accountStatus(a);
      const lab = el("label", "dang-tk");
      const box = el("input");
      box.type = "checkbox";
      box.dataset.account = a.id;
      box.disabled = st.bad;
      box.checked = !!a.auto_post && !st.bad;
      lab.append(box, platformBadge(a.platform), el("span", "tk-ten-chu", a.name));
      if (a.auto_post) lab.append(el("span", "nhat", "tự đăng"));
      if (st.bad) lab.append(el("span", "tk-tt do", st.text));
      list.append(lab);
    }
    const gap = state.snap ? formatNumber(state.snap.settings.khoang_cach_dang_gio) : "3";
    const row = el("div", "hang-nut");
    row.append(button("Đăng", "chinh", () => submitDang(pid, sec, list, mini)),
      el("span", "nhat", "Video dài đăng ngay lên YouTube; các phần đăng lần lượt, cách nhau " + gap + " giờ."));
    body.append(list, row);
  }
  body.append(mini);
  renderMiniPosts(mini, posts.posts || []);
}

function renderMiniPosts(box, posts) {
  if (!posts.length) {
    box.replaceChildren(el("div", "nhat", "Dự án này chưa có bài đăng nào."));
    return;
  }
  box.replaceChildren(el("div", "bai-nho-tieu-de", "Bài đăng của dự án"), ...posts.map((x) => {
    const r = el("div", "bai-nho");
    r.append(platformBadge(x.platform), el("span", "bai-nho-ten", (x.account_name || "?") + " · " + baseName(x.file)),
      el("span", "nhat", fmtTime(x.scheduled_at)), el("span", "bai-tt tt-" + x.status, POST_STATUS_VI[x.status] || x.status));
    return r;
  }));
}

async function submitDang(pid, sec, list, mini) {
  const ids = Array.from(list.querySelectorAll("input[data-account]:checked")).map((b) => Number(b.dataset.account));
  if (!ids.length) { toast("Hãy chọn ít nhất một tài khoản", true); return; }
  const out = await act(sec, "/api/dang", { pid: pid, account_ids: ids });
  if (!out) return;
  const n = (out.ids || []).length;
  toast(n ? "Đã xếp " + n + " bài vào hàng chờ đăng" : "Các bài này đã có (hoặc đã hủy), không tạo thêm — bài đã hủy: trang Đăng bài, lọc Đã hủy, bấm Đăng lại");
  renderMiniPosts(mini, out.posts || []);
}

/* ================================================================ giao việc mới */
let batchMode = false;
const taskDrafts = [{ text: "", mode: "step" }, { text: "", mode: "final" }];

function selectTaskMode(batch) {
  const input = $("giao-yeu-cau");
  const mode = $("giao-che-do");
  taskDrafts[Number(batchMode)] = { text: input.value, mode: mode.value };
  batchMode = batch;
  const draft = taskDrafts[Number(batch)];
  input.value = draft.text;
  mode.value = draft.mode;
  $("giao-don").setAttribute("aria-pressed", String(!batch));
  $("giao-lo").setAttribute("aria-pressed", String(batch));
  $("giao-mau").hidden = batch;
  $("giao-tep").hidden = !batch;
  $("giao-nhan").textContent = batch ? "Mỗi dòng một dự án" : "Yêu cầu";
  input.placeholder = batch
    ? "Bức thư gửi từ năm 2040\nChuyến tàu cuối cùng\nNgôi làng trên mây"
    : "Ví dụ: Truyện ma làng quê, giọng kể rùng rợn";
  input.rows = batch ? 7 : 5;
  updateBatch();
  input.focus();
}

function updateBatch() {
  const text = $("giao-yeu-cau").value;
  const lines = text.normalize("NFC").split(/\r\n?|\n/).map((s) => s.trim()).filter(Boolean);
  const n = new Set(lines.map((s) => s.toLowerCase().replace(/\s+/g, " "))).size;
  const long = lines.some((s) => [...s].length > 4000);
  const invalid = n > 30 || long;
  const count = $("giao-dem");
  count.classList.toggle("qua-gioi-han", invalid);
  count.textContent = long ? "Tối đa 4.000 ký tự mỗi dòng" :
    n + "/30 dự án" + (lines.length > n ? " · Bỏ " + (lines.length - n) + " dòng trùng" : "");
  $("giao-gui").textContent = batchMode ? "Giao " + n + " dự án" : "Giao";
  $("giao-gui").disabled = batchMode && (invalid || !n);
  const automatic = $("giao-che-do").value === "auto";
  $("giao-luu-y").hidden = !automatic;
  $("giao-loi").hidden = true;
}

async function importBriefs() {
  const input = $("giao-txt");
  const file = input.files[0];
  input.value = "";
  if (!file) return;
  const text = $("giao-yeu-cau");
  try {
    if (file.size > 512 * 1024) throw new Error();
    const lines = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
    if (!$("hop-giao").open || !batchMode || text.disabled) return;
    text.value = [text.value.trimEnd(), lines].filter(Boolean).join("\n");
    updateBatch();
  } catch (e) {
    $("giao-loi").textContent = "Chọn tệp TXT mã hóa UTF-8 tối đa 512 KiB.";
    $("giao-loi").hidden = false;
  }
}

function openNewTask() {
  const dlg = $("hop-giao");
  if (!batchMode) $("giao-che-do").value = state.snap ? state.snap.settings.default_mode : "step";
  if (!dlg.open) dlg.showModal();
  selectTaskMode(batchMode);
}

async function submitNewTask(ev) {
  ev.preventDefault();
  const input = $("giao-yeu-cau");
  const mode = $("giao-che-do");
  if (input.disabled || $("giao-gui").disabled) return;
  input.disabled = mode.disabled = true;
  const out = await act($("form-giao"), batchMode ? "/api/giao-lo" : "/api/giao",
    { yeu_cau: input.value, che_do: mode.value });
  input.disabled = mode.disabled = false;
  updateBatch();
  if (!out) {
    const msg = $("thong-bao").firstElementChild;
    $("giao-loi").textContent = msg ? msg.textContent : "Không giao được việc.";
    $("giao-loi").hidden = false;
    return;
  }
  resetProjectFilters();
  input.value = "";
  $("hop-giao").close();
  if (batchMode) {
    mode.value = "final";
    selectTaskMode(false);
    toast("Đã nhận " + out.pids.length + " dự án · Bỏ " + out.skipped + " dòng trùng");
  } else toast("Đã giao việc, dự án #" + out.pid);
}

async function checkSystem() {
  const dlg = $("hop-kiem-tra");
  if (!dlg.open) dlg.showModal();
  const list = $("kiem-tra-ds");
  const summary = $("kiem-tra-kq");
  list.replaceChildren();
  summary.textContent = "Đang kiểm tra trên máy…";
  $("kiem-tra-lai").disabled = true;
  try {
    const report = await getJson("/api/kiem-tra");
    summary.textContent = report.missing ? "Thiếu " + report.missing + " thành phần cần thiết" :
      "Đã đủ công cụ và tư liệu bắt buộc";
    for (const item of report.checks) {
      const row = el("div", "kiem-tra-dong");
      const info = el("div");
      info.append(el("strong", null, item.name), el("div", null, item.detail));
      const status = item.ok ? "dat" : item.optional ? "luu-y" : "thieu";
      row.append(info, el("span", status, item.ok ? "Đạt" : item.optional ? "Lưu ý" : "Thiếu"));
      list.append(row);
    }
  } catch (e) {
    summary.textContent = "Chưa đọc được trạng thái. Hãy kiểm tra kết nối và thử lại.";
  } finally {
    $("kiem-tra-lai").disabled = false;
  }
}

/* ================================================================ trang Văn phòng */
/** Cột phải của Văn phòng (giao việc nhanh, lối tắt chờ duyệt, nhật ký): chạy cả khi không có 3D. */
function renderOfficeSide(snap) {
  renderLog(snap.events, "vp-nhat-ky");
  // Giống hộp "+ Giao việc mới": theo chế độ mặc định, trừ khi người dùng đã tự chọn ở ô này.
  if (!$("vp-che-do").dataset.daChon) $("vp-che-do").value = snap.settings.default_mode;
  const n = snap.projects.filter((p) => p.status === "awaiting_approval").length;
  const link = $("vp-cho-duyet");
  setText(link, n + " dự án chờ duyệt → xem ở Tổng quan");
  setHidden(link, n === 0);
}

async function submitQuickTask(ev) {
  ev.preventDefault();
  const form = $("vp-giao");
  const out = await act(form, "/api/giao", { yeu_cau: $("vp-yeu-cau").value, che_do: $("vp-che-do").value });
  if (!out) return;
  $("vp-yeu-cau").value = "";
  toast("Đã giao việc, dự án #" + out.pid);
}

function officeFallback(box) {
  const msg = el("div", "vp-du-phong");
  const link = el("a", null, "Về Tổng quan");
  link.href = "#tong-quan";
  msg.append(el("p", null, OFFICE_FALLBACK), link);
  box.replaceChildren(msg);
}

/** Lần đầu mở trang: tải office.js (kéo theo three.js), dựng cảnh. Lỗi → thông báo dự phòng. */
async function ensureOffice() {
  const o = state.office;
  if (o.mod || o.loading || o.failed) return;
  o.loading = true;
  const box = $("vp-canh");
  try {
    const mod = await import("/static/office.js");
    const ok = mod.mount(box, { openDetail, gotoApprovals: () => { location.hash = "#tong-quan"; } });
    if (!ok) throw new Error("không tạo được WebGL");
    o.mod = mod;
    if (state.snap) mod.update(state.snap);
    mod.setActive(currentPage() === "van-phong");
  } catch (e) {
    console.warn("Văn phòng 3D không chạy được:", e);
    o.failed = true;
    officeFallback(box);
  } finally {
    o.loading = false;
  }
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
  renderDetail(d, seq);
}

function section(title, ...children) {
  const s = el("section");
  s.append(el("h3", null, title), ...children);
  return s;
}

function renderDetail(d, seq) {
  const p = d.project;
  $("chi-tiet-tieu-de").textContent = "#" + p.id + " · " + (p.title || p.request);
  const body = $("chi-tiet-than");
  body.replaceChildren();
  const info = el("div");
  info.append(el("div", null, "Trạng thái: " + p.status_vi + (p.waiting ? " — " + waitingText(p.waiting) : "")),
    el("div", null, "Chế độ: " + p.mode), el("div", null, "Yêu cầu: " + p.request));
  if (p.folder) info.append(el("div", "du-an-phu", "Thư mục: " + p.folder));
  if (p.error) info.append(el("pre", "bai-loi", p.error));
  if (p.video) info.append(el("div", "du-an-phu", progressText(p)));
  body.append(section("THÔNG TIN", info));
  if (p.status === "done") body.append(dangSection(p.id, seq));
  if (d.videos && d.videos.length) {
    body.append(section("VIDEO", ...d.videos.map((rel) => videoFigure(p.id, rel, d.files))));
  }
  if (d.dang_bai) {
    const copy = button("Sao chép nội dung", "nho", async () => {
      try {
        await navigator.clipboard.writeText(d.dang_bai);
        toast("Đã sao chép nội dung đăng bài.");
      } catch (e) {
        toast("Trình duyệt chưa cho phép sao chép. Hãy chọn và sao chép văn bản bên dưới.", true);
      }
    });
    body.append(section("NỘI DUNG ĐĂNG BÀI", copy, el("pre", "truyen", d.dang_bai)));
  }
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
function resetProjectFilters() {
  $("tim-du-an").value = "";
  state.stage = null;
  state.filter = "all";
  if (state.snap) { renderFlow(state.snap); renderProjects(state.snap.projects); }
}

function init() {
  for (const node of document.querySelectorAll("[data-icon], [data-trang]")) {
    node.prepend(icon(node.dataset.icon || node.dataset.trang));
  }
  for (const b of $("loc-du-an").children) {
    b.addEventListener("click", () => {
      state.filter = b.dataset.filter;
      if (state.snap) renderProjects(state.snap.projects);
    });
  }
  $("bo-loc").addEventListener("click", resetProjectFilters);
  $("tim-du-an").addEventListener("input", () => {
    if (state.snap) renderProjects(state.snap.projects);
  });
  for (const b of document.querySelectorAll("[data-mau]")) {
    b.addEventListener("click", () => {
      const text = $("giao-yeu-cau");
      text.setRangeText(b.dataset.mau, text.selectionStart, text.selectionEnd, "end");
      text.focus();
    });
  }
  $("che-do-mac-dinh").addEventListener("change", onModeChange);
  $("lich-form").addEventListener("submit", (e) => { e.preventDefault(); savePlan(false); });
  $("lich-thu-lai").addEventListener("click", loadPlan);
  $("lich-goc").addEventListener("click", () => savePlan(true));
  $("lich-duyet").addEventListener("change", (e) => { $("lich-canh-bao").hidden = e.target.checked; });
  $("lich").addEventListener("change", onScheduleChange);
  $("nhac-nen").addEventListener("change", onMusicChange);
  $("am-luong-nhac").addEventListener("input", onVolumeInput);
  $("am-luong-nhac").addEventListener("change", onVolumeChange);
  $("khoang-cach-dang").addEventListener("input", () => { $("khoang-cach-dang").dataset.dangSua = "1"; });
  $("khoang-cach-dang").addEventListener("change", onGapChange);
  window.addEventListener("hashchange", route);
  $("kiem-tra").addEventListener("click", checkSystem);
  $("kiem-tra-lai").addEventListener("click", checkSystem);
  $("giao-lo").addEventListener("click", () => selectTaskMode(true));
  $("giao-don").addEventListener("click", () => selectTaskMode(false));
  $("giao-nhap").addEventListener("click", () => $("giao-txt").click());
  $("giao-txt").addEventListener("change", importBriefs);
  $("giao-yeu-cau").addEventListener("input", updateBatch);
  $("giao-che-do").addEventListener("change", updateBatch);
  $("hop-giao").addEventListener("cancel", (e) => { if ($("giao-yeu-cau").disabled) e.preventDefault(); });
  $("nut-giao").addEventListener("click", openNewTask);
  $("form-giao").addEventListener("submit", submitNewTask);
  $("giao-huy").addEventListener("click", () => $("hop-giao").close());
  $("vp-giao").addEventListener("submit", submitQuickTask);
  $("vp-che-do").addEventListener("change", () => { $("vp-che-do").dataset.daChon = "1"; });
  $("vp-goc").addEventListener("click", () => { if (state.office.mod) state.office.mod.resetView(); });
  $("chi-tiet-dong").addEventListener("click", closeDetail);
  for (const b of document.querySelectorAll("#loc-bai .loc-nut")) {
    b.addEventListener("click", () => setPostFilter(b.dataset.status));
  }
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
