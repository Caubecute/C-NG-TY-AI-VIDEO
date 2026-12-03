# Công ty Video AI — Đợt 2 (Sơ đồ 2D) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local web dashboard (spec §7.8, in the spirit of the owner's "hình 1": leader on the left, AI workers on the right joined by live task lines, per-worker status and 5h/week quota bars, project list, approval panel, live log) that replaces day-to-day CLI control.

**Architecture:** `congty phuc-vu` (which already holds the engine lock and runs the schedule loop) also starts a stdlib `ThreadingHTTPServer` on `127.0.0.1` in a background thread. HTTP handlers open their own `Store` per request and only call state-changing Engine methods that never advance (`start`, `approve`, `reject`, `retry`) plus settings; then they set a `threading.Event` that wakes the serve loop, which does all advancing on the main thread. The page is static HTML/CSS/JS (no build step) that polls `GET /api/trang-thai` every 2 s and draws the diagram as SVG.

**Tech Stack:** Python stdlib (`http.server`, `threading`, `json`, `mimetypes`), existing `congty` package, plain HTML/CSS/vanilla JS + inline SVG. Tests: pytest + `http.client`; one optional Playwright (Python) smoke test with Chrome, skipped if unavailable.

**Spec:** `docs/superpowers/specs/2026-12-03-cong-ty-video-ai-design.md` (§7.8; Đợt 2 in §8)

## Global Constraints

- All UI text Vietnamese. Runs on the owner's Windows PC; pathlib only; UTF-8 everywhere.
- Server binds **127.0.0.1 only** (never 0.0.0.0). Default port **8765** (`--cong`).
- No new third-party runtime dependencies. No frontend build tools, no CDN (works offline).
- Status values shown exactly as Đợt 1 CLI: workers "đang làm" / "rảnh tay" / "hết hạn mức tới HH:MM"; quota bars labelled "5 giờ" and "Tuần" with "%" and the word "ước tính"; project statuses via existing `STATUS_VI`, waiting labels via existing `WAIT_VI`.
- Colors: đang làm = green, rảnh tay = orange, hết hạn mức = red (like hình 1). Bars: green < 70%, orange 70–89%, red ≥ 90%.
- Engine advancing happens only in the serve loop (lock holder). HTTP handlers must never call `advance`/`resume_all`.
- Live refresh ≤ 2 s polling.
- Single company per process (see Ruling D2-A below).

## Rulings (planner, binding)

- **D2-A** Company selector (§7.8 "Chọn công ty nếu có nhiều công ty"): only one company exists; the header shows the company name and a list of sibling company folders as plain text with the hint "Mở công ty khác: chạy `congty --company <thư mục> bang-dieu-khien`". A live in-page switch waits until a second company exists. Cost if wrong: owner runs a second command.
- **D2-B** Mode selector on the top bar sets the **default mode** for new tasks (persisted setting `default_mode`); the "Giao việc mới" form preselects it and can override per task.
- **D2-C** Schedule toggle overrides `schedule.enabled` from company.yaml via persisted setting `schedule_enabled` ("1"/"0"; absent = use yaml).

## Review Focus

1. Path traversal on file serving (`/tep/<pid>/../../workers.yaml`, absolute paths, `%2e%2e`) → 404, never a file outside that project's folder. (Task 4)
2. Browser video seeking needs HTTP Range; a request with `Range: bytes=100-` returns 206 with correct `Content-Range`, a bad range returns 416. (Task 4)
3. Two quick clicks on "Duyệt" / "Giao" (duplicate POST) → second approve on a non-waiting project returns 409 with a Vietnamese message, never a 500 or traceback. (Task 3)
4. Vietnamese text and HTML-special characters in requests/titles/log (`<script>`, `&`, quotes) render as text, never as HTML. (Task 5: JS uses `textContent` only; test renders a title containing `<b>x</b>`.)
5. Dashboard opened while `phuc-vu` crashed or stopped → page shows a red "Mất kết nối với phuc-vu" banner and keeps retrying, no JS exception loop. (Task 5)

---

## File Structure

```
src/congty/
  store.py          (modify) busy_label/busy_since on WorkerState; settings table
  engine.py         (modify) set busy_label/busy_since around every CLI call
  snapshot.py       (new)    pure JSON snapshot for UI + CLI status
  actions.py        (new)    validated owner actions (giao/duyet/bo/thu-lai/cai-dat), wake event
  scheduler.py      (modify) honour settings schedule_enabled; serve(wake=Event)
  web/__init__.py   (new)
  web/server.py     (new)    HTTP server, routes, file serving with Range
  web/static/index.html, app.js, style.css   (new) the dashboard
  cli.py            (modify) phuc-vu starts web; new `bang-dieu-khien`; trang-thai uses snapshot
tests/ test_store_dot2.py, test_snapshot.py, test_actions.py, test_web_server.py, test_web_ui.py, test_e2e_web.py
```

Shared shapes (defined in Task 2, consumed by Tasks 4–5):

```
snapshot(engine, store, now: datetime) -> dict:
{ "company": {"id","name","others":[str]},
  "settings": {"default_mode": "step"|"final"|"auto", "schedule_enabled": bool},
  "counts": {"dang_lam": int, "ranh": int, "het_han_muc": int},
  "leader": Worker-dict, "workers": [Worker-dict, ...],      # departments' workers, leader excluded
  "links": [{"from":"leader","to": worker_id, "label": str, "state": "giao"|"bao_cao"}],
  "projects": [Project-dict, ...]  (newest first, max 50),
  "events": [{"ts": "HH:MM:SS", "kind": str, "message": str, "worker_id": str|None}] (newest first, 50)
}
Worker-dict: {"id","label","kind","status":"dang_lam"|"ranh"|"het_han_muc",
  "status_vi": str, "task": str|None, "elapsed": "MM:SS"|None, "reopen": "HH:MM"|None,
  "pct_5h": int, "pct_week": int, "departments": [dept name, ...]}
Project-dict: {"id","title","request","status","status_vi","mode","waiting": str|None,
  "pending": {"step": str, "kind": str}|None, "folder": str|None}
```

---

### Task 1: Worker activity + settings in the store; engine records activity

**Files:** Modify `src/congty/store.py`, `src/congty/engine.py`; Test `tests/test_store_dot2.py`, extend `tests/test_engine.py`

**Interfaces:**
- Produces: `WorkerState.busy_label: str | None = None`, `WorkerState.busy_since: float | None = None` (new columns; existing DBs migrated with `ALTER TABLE ... ADD COLUMN` when missing). `Store.get_setting(key: str, default: str | None = None) -> str | None`, `Store.set_setting(key: str, value: str | None) -> None` (None deletes). Engine: before each CLI call sets `busy_label` = `f"{dept.name}: {title or request}"` for departments and `f"Duyệt {dept.name}: {title or request}"` for leader reviews, `busy_since` = clock timestamp; clears both with `busy_project` in the same `finally`.

- [ ] **Step 1: Failing tests** — `test_migrates_old_db_adds_columns` (create a DB with the Đợt-1 schema via the old CREATE statement, open `Store` → `worker_state("x").busy_label is None`, save/load a label roundtrips); `test_settings_roundtrip_and_delete`; in test_engine `test_busy_label_set_during_call` (fake runner reads `store.worker_state(...)` during the call and records `busy_label == "Phòng Ý tưởng: <request>"`-style value starting with the department name and `busy_since` not None; after the call both None).
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** full suite → PASS.
- [ ] **Step 5: Commit** `feat: record worker activity and persisted settings`

### Task 2: Snapshot builder (+ CLI status uses it)

**Files:** Create `src/congty/snapshot.py`; Modify `src/congty/cli.py` (trang-thai prints from snapshot); Test `tests/test_snapshot.py`, adjust `tests/test_cli.py`

**Interfaces:**
- Consumes: Engine (company, workers, store, `pending_step`), `quota.usage`, `STATUS_VI`/`WAIT_VI` (move both to `snapshot.py`; cli imports them from there), Store.
- Produces: `snapshot(engine, store, now: datetime) -> dict` exactly as "Shared shapes". Rules: `status` het_han_muc if `blocked_until > now`, else dang_lam if `busy_project`, else ranh. `reopen` = blocked_until as HH:MM. `elapsed` from busy_since. `links`: one per busy worker with label = busy_label, state "giao"; plus, for each worker whose latest event in the last 60 s has kind in {"bao_cao","nop"} or similar department-output event the engine already logs, state "bao_cao" — use whatever event kind the engine logs when a department output is received (read engine.py), and document it. `departments` = names of departments listing that worker. `others` = sibling folder names under the company's parent dir that contain `company.yaml`, excluding itself. Leader label must not repeat "(trưởng nhóm)" (fixes the Đợt-1 duplicate); CLI prints "(trưởng nhóm)" once.
- [ ] **Step 1: Failing tests** — `test_worker_statuses_and_bars` (three workers: blocked, busy with label+since, idle → statuses, `reopen == "18:06"`, `elapsed == "02:30"`, pct values from known runs); `test_links_for_busy_workers`; `test_projects_newest_first_with_waiting_label` (awaiting idea → `waiting == "chờ chọn ý tưởng (dùng --chon)"`); `test_counts`; `test_leader_label_not_duplicated` (CLI `trang-thai` output contains "(trưởng nhóm)" exactly once per leader line); `test_others_lists_sibling_companies`.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: status snapshot shared by CLI and dashboard`

### Task 3: Owner actions + wakeable serve loop + settings in scheduler

**Files:** Create `src/congty/actions.py`; Modify `src/congty/scheduler.py`; Test `tests/test_actions.py`, extend `tests/test_scheduler.py`

**Interfaces:**
- Produces:
  - `ActionError(Exception)` with `.status: int` (400 bad input, 404 unknown project, 409 wrong state) and Vietnamese `str()`.
  - `class Actions(engine: Engine, store: Store, wake: threading.Event | None = None)` with methods returning small dicts and setting `wake` after any change:
    `giao(request: str, mode: str | None) -> {"pid": int}` (empty/whitespace request → 400 "Yêu cầu không được để trống"; mode None → setting default_mode or "step"; invalid mode → 400);
    `duyet(pid: int, choice: int | None = None, feedback: str | None = None) -> {"ok": True}` (project not `awaiting_approval` → 409 "Dự án #N không ở trạng thái chờ duyệt"; Engine ValueError → 400 with its message);
    `bo(pid) -> {"ok": True}` (already done/dropped → 409);
    `thu_lai(pid) -> {"ok": True}` (not error → 409);
    `cai_dat(default_mode: str | None = None, schedule_enabled: bool | None = None) -> settings dict`;
    `chi_tiet(pid: int) -> dict` — `{"project": Project-dict, "files": [relative paths under folder, sorted], "ideas": [str] (from y_tuong.md via engine_parts.parse_ideas, [] if none), "story": str|None (truyen.md text), "parts": [str] (kich_ban parts), "dang_bai": str|None, "videos": [relative mp4 paths]}`.
  - `schedule_enabled(company, store) -> bool` in scheduler.py (setting overrides yaml). `due_runs` callers use it.
  - `serve(engine, store, poll_seconds=60, once=False, wake: threading.Event | None = None)`: sleeps with `wake.wait(poll_seconds)` (then `wake.clear()`) instead of `time.sleep`, so a dashboard action is picked up immediately.
- [ ] **Step 1: Failing tests** — each validation path above (status codes + message substrings); `test_giao_uses_default_mode_setting`; `test_actions_set_wake`; `test_double_approve_second_is_409` (Review Focus 3); `test_chi_tiet_lists_ideas_story_parts_videos` (tmp project folder with files); `test_schedule_enabled_setting_overrides_yaml`; `test_serve_wakes_early` (serve in a thread with poll 30 s, set wake → iteration within 1 s; stop via a flag/`once` mechanism — add optional `stop: threading.Event | None` param to serve for tests and shutdown).
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: dashboard owner actions and wakeable serve loop`

### Task 4: HTTP server

**Files:** Create `src/congty/web/__init__.py`, `src/congty/web/server.py`, placeholder `src/congty/web/static/index.html` (Task 5 fills it); Modify `pyproject.toml` to include `web/static/*` as package data; Test `tests/test_web_server.py`

**Interfaces:**
- Consumes: `snapshot`, `Actions`, `ActionError`, Engine construction pieces (company, workers, db path), `notify` not needed.
- Produces: `make_server(company: Company, workers: dict[str, Worker], db_path: Path, wake: threading.Event, host: str = "127.0.0.1", port: int = 8765, clock=datetime.now) -> ThreadingHTTPServer`; `start_in_thread(server) -> threading.Thread` (daemon). Each request builds its own `Store(db_path)` + `Engine(company, workers, store, runner=<never called>, clock=clock)` and closes the store.
  Routes:
  - `GET /` → index.html; `GET /static/<name>` → files in `web/static` only (no subdirs).
  - `GET /api/trang-thai` → snapshot JSON.
  - `GET /api/du-an/<pid>` → `Actions.chi_tiet`.
  - `GET /tep/<pid>/<relpath>` → file inside that project's folder (resolve and verify `is_relative_to(folder.resolve())`, else 404); correct content type (mp4 → `video/mp4`, md → `text/plain; charset=utf-8`); supports single `Range: bytes=a-b` / `a-` (206 + `Content-Range`, `Accept-Ranges: bytes`), invalid range → 416.
  - `POST /api/giao` `{"yeu_cau","che_do"}`; `POST /api/duyet` `{"pid","chon","gop_y"}`; `POST /api/bo` `{"pid"}`; `POST /api/thu-lai` `{"pid"}`; `POST /api/mo` `{"pid"}` (opens folder with `os.startfile` on Windows, no-op elsewhere; returns `{"path"}`); `POST /api/cai-dat` `{"default_mode","schedule_enabled"}`.
  - Errors: `ActionError` → its status + `{"loi": message}`; bad JSON / missing fields → 400 `{"loi": "Dữ liệu gửi lên không hợp lệ"}`; unknown route → 404; any other exception → 500 `{"loi": "Lỗi máy chủ: <type>"}` and logged as event kind "error" (never a traceback to the client). POST requires `Content-Type: application/json` (else 415) — blocks cross-site form posts.
  - All JSON responses UTF-8, `Cache-Control: no-store`. Silence default request logging.
- [ ] **Step 1: Failing tests** (server on port 0 in a thread, `http.client`): `test_status_json`; `test_giao_then_status_shows_project` and wake set; `test_post_requires_json_content_type` (415); `test_action_error_codes` (409 double approve); `test_file_serving_traversal_blocked` (`/tep/1/../../workers.yaml`, `/tep/1/%2e%2e/x`, absolute path → 404); `test_range_request` (file of 1000 bytes: `bytes=100-199` → 206, body length 100, `Content-Range: bytes 100-199/1000`; `bytes=2000-` → 416); `test_binds_localhost_only` (`server.server_address[0] == "127.0.0.1"`); `test_static_index_served`.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: local dashboard HTTP server with safe file serving`

### Task 5: The dashboard page (sơ đồ 2D)

**Files:** Create `src/congty/web/static/index.html`, `app.js`, `style.css`; Test `tests/test_web_ui.py` (Playwright + Chrome; `pytest.importorskip("playwright")` and skip if Chrome cannot launch)

Layout (Vietnamese labels; hình 1 spirit — clean light theme, rounded cards):
```
┌ Thanh trên: [Tên công ty]  ● 2 đang làm  ● 1 rảnh tay  ● 1 hết hạn mức   Chế độ mặc định [step▾]  Lịch [bật/tắt]  [+ Giao việc mới] ┐
├ SƠ ĐỒ NHÓM · trực tiếp ───────────────────────────────────────────────────────────────────────────────────────┤
│  [★ Claude – Trưởng nhóm]  ───(nhãn việc)───▶  [card ChatGPT 1: trạng thái · việc · 02:31 · 5 giờ ▓▓▓░ 69% · Tuần ▓░░ 48%] │
│     (card bên trái,          SVG bezier,        [card Gemini 1: hết hạn mức tới 18:06 …]                                 │
│      giữa theo chiều dọc)    nét đứt, màu theo trạng thái                                                              │
├ CHỜ DUYỆT (chỉ hiện khi có) ──────────────────────────────────────────────────────────────────────────────────────┤
│  #3 chờ chọn ý tưởng: danh sách ý tưởng, mỗi ý có nút [Chọn]  ·  ô góp ý + [Trả lại]  ·  [Bỏ]                      │
│  #4 chờ duyệt truyện: xem truyện (cuộn) · [Duyệt] · góp ý + [Trả lại] · [Bỏ]                                      │
│  #5 chờ duyệt video: <video controls> bản dài + từng phần · [Đạt] · [Bỏ]                                         │
├ DỰ ÁN ──────────────────────────────── │ NHẬT KÝ (mới nhất trên cùng, HH:MM:SS  nội dung) ─────────────────────────┤
│ #id trạng thái tiêu đề [Chi tiết][Mở thư mục][Thử lại nếu lỗi] │                                                        │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
- "Giao việc mới" opens a modal: textarea "Yêu cầu" + select chế độ (preselected default) + [Giao]. "Chi tiết" opens a side panel from `/api/du-an/<pid>` listing files (links to `/tep/...`), dang_bai text, videos with players.
- Polls `/api/trang-thai` every 2000 ms; on fetch failure shows red banner "Mất kết nối với phuc-vu — đang thử lại…" and keeps polling; banner hides on success. Action errors show the server's `loi` in a toast-like message area.
- All dynamic text set with `textContent` / `createElement` (never `innerHTML` with data). Edge drawing recomputed on resize. Worker cards ordered by worker id; a worker serving several departments shows department names under its name.
- [ ] **Step 1: Failing test** `test_dashboard_renders_and_acts`: start server (Task 4) on port 0 with a tmp company + seeded store (one busy worker with label "Phòng Content: <b>x</b>", one blocked until 18:06, one project awaiting idea choice with a y_tuong.md of 3 ideas); open page in headless Chrome; assert: leader card text contains "Trưởng nhóm"; a card shows "hết hạn mức tới 18:06"; bars show "%"; an SVG path exists for the busy link and its label text contains "<b>x</b>" literally (no `b` element inside); "Chờ duyệt" section lists 3 ideas; clicking "Chọn" on idea 2 POSTs and the store shows the project no longer awaiting (status running); stop server → banner "Mất kết nối" appears within 5 s; no console errors (collect `page.on("console")` errors → empty).
- [ ] **Step 2:** run → FAIL. **Step 3:** implement the three static files. **Step 4:** run test + full suite → PASS. Take a screenshot `docs/screenshots/dashboard.png` from the test run (written only when env `CONGTY_SCREENSHOT=1`) and commit it.
- [ ] **Step 5: Commit** `feat: 2D dashboard page`

### Task 6: Wire into CLI, guide, end-to-end

**Files:** Modify `src/congty/cli.py`, `HUONG_DAN.md`, `README.md`, `.gitignore` (add `congty.lock`); Test `tests/test_e2e_web.py`, extend `tests/test_cli.py`

**Interfaces:**
- `phuc-vu` gains `--cong PORT` (default 8765) and `--khong-web`; when web is on it creates one `wake` Event, starts `make_server` + `start_in_thread`, prints "Bảng điều khiển: http://127.0.0.1:<port>", passes `wake` to `serve`, and shuts the server down in `finally`. Port in use → Vietnamese error "Cổng <port> đang bận — dùng --cong khác", exit 2 (before acquiring nothing else).
- New command `bang-dieu-khien` = `phuc-vu` + opens the browser (`webbrowser.open`) after the server starts; same options.
- Lock behaviour unchanged (only one `phuc-vu`; dashboard actions never advance).
- [ ] **Step 1: Failing tests** — `test_cli_phuc_vu_starts_web_once` (run `phuc-vu` in a thread with `once`-like stop, fake runner; GET `/api/trang-thai` → 200); `test_port_in_use_exit_2`; `test_e2e_web` (fake runner + patched synthesize + tiny gameplay as in test_e2e; start phuc-vu with web in a thread; POST `/api/giao` mode auto; poll `/api/trang-thai` until the project status is "done" within 60 s; GET `/api/du-an/1` lists `video/ban_dai.mp4`; GET that file with Range → 206).
- [ ] **Step 2:** FAIL. **Step 3:** implement; update HUONG_DAN.md (new section "Bảng điều khiển": how to open it, what each part means, approving from the page, that it only works while `phuc-vu`/`bang-dieu-khien` is running, Task Scheduler start now gives the dashboard too) and README. **Step 4:** full suite PASS.
- [ ] **Step 5: Commit** `feat: dashboard in phuc-vu, bang-dieu-khien command, guide`
