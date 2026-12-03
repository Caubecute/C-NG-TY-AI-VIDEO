# Công ty Video AI — Đợt 1 (Lõi công ty + ra video) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python program running on the owner's Windows PC that takes one story request through 4 AI departments (led by Claude) and outputs a long horizontal video, several short vertical videos, and posting text, with modes, schedule, quota handling and a log, controlled from the command line.

**Architecture:** One package `congty`. A SQLite store holds the only real state (projects, steps, events, worker state). The engine runs a project as a fixed pipeline of steps from the company config. Each step is either an AI department (runs a worker CLI by subprocess) or a tool plugin (the video workshop). After each AI step, the leader (Claude CLI) reviews the output and returns a JSON verdict. Workers, prompts, pipeline and quality rules come from YAML/Markdown config, so a new company needs config only (plus a plugin if it needs a non-AI step).

**Tech Stack:** Python ≥ 3.11 (stdlib `argparse`, `sqlite3`, `subprocess`), `pydantic` 2, `PyYAML`, `edge-tts` (only in `plugins/video/tts.py`, imported lazily), `ffmpeg`/`ffprobe` on PATH, `pytest`. Optional `win10toast`-free toast via PowerShell.

**Spec:** `docs/superpowers/specs/2026-12-03-cong-ty-video-ai-design.md`

## Global Constraints

- Target OS: Windows (must also run on Linux for tests). Use `pathlib`, never hard-coded `/` or `\`.
- Content language: Vietnamese. Default voices: `vi-VN-HoaiMyNeural`, `vi-VN-NamMinhNeural`.
- Leader: Claude Code CLI. Departments: Codex CLI (ChatGPT), Gemini CLI. Subscriptions only, no API keys.
- Long video: 1920×1080, whole story, subtitles bottom. Short video: 1080×1920, center-crop of gameplay, big centered subtitles, 2–4 words per chunk, "Phần X" label.
- Long story target: 10–30 min ≈ 1500–4500 words (150 words/min). Short part: 1–3 min ≈ 150–450 words. Shorts together cover the whole story.
- Gameplay: random clip (or tag match) + random start, looped to narration length; game audio removed.
- Max returns per step: 2 (config `max_returns`). Quota reserve: 20% (config `reserve_percent`). Quota windows: 5 hours and weekly.
- Modes: `step` (owner picks idea + approves story), `final` (owner approves final video only), `auto` (no approval; scheduled runs use this).
- After `max_returns` failures: project → `awaiting_approval` with best attempt and reason, no video. Scheduled runs instead drop the idea and try the next one, max 2 replacement ideas per scheduled run. Each such event and each quota stall raises a Windows toast.
- Content rule: original stories or adaptations of public-domain folk tales only; never copy copyrighted stories (put in Content department prompt and leader quality rules).
- Prompts are passed to CLIs via **stdin** (Windows command line limit 8191 chars).
- Output folder per story: `<company_dir>/du_an/<YYYY-MM-DD>_<slug>/` containing `y_tuong.md`, `truyen.md`, `kich_ban/phan_XX.md`, `dang_bai.md`, `video/ban_dai.mp4`, `video/phan_XX.mp4`, `nhat_ky.txt`.

## Review Focus

1. Story title with Vietnamese diacritics/spaces/symbols ("Ngôi nhà số 13: Lời nguyền!") → folder slug is ASCII `ngoi-nha-so-13-loi-nguyen`, never a crash or invalid Windows path. (Task 2)
2. Leader returns non-JSON or JSON wrapped in prose/code fences → extract JSON; if still invalid, retry once, then project `error` with the raw text logged — never a traceback. (Task 6)
3. Gameplay folder empty, or clip shorter than narration → empty folder gives clear `GameplayError("Không tìm thấy clip gameplay trong <dir>")`; short clip loops seamlessly to full length. (Task 9)
4. PC turned off mid-project → `congty chay` resumes from the first unfinished step; finished steps are not rerun. (Task 7)
5. Worker CLI hangs or exits non-zero without a quota message → killed after `timeout_seconds` (default 900) / marked failed, step retried on next worker, logged. (Task 4)

---

## File Structure

```
cong_ty_ai/
  pyproject.toml
  workers.yaml                          # thợ AI (dùng chung mọi công ty)
  companies/video_ai/
    company.yaml                        # phòng, quy trình, tiêu chí, lịch
    prompts/leader.md  y_tuong.md  content.md  tao_noi_dung.md  dao_dien.md
    gameplay/                           # chủ dự án bỏ clip vào (hoặc trỏ path)
  src/congty/
    config.py        # pydantic models + load
    util.py          # slugify, now(), extract_json
    store.py         # SQLite: projects, steps, events, workers
    notify.py        # log event + Windows toast
    quota.py         # quota estimate, limit detection, reset parsing
    runner.py        # run a worker CLI (subprocess, stdin, timeout)
    leader.py        # build review prompt, parse verdict
    plugins/__init__.py   # ToolPlugin protocol + registry
    plugins/video/director.py  tts.py  subtitles.py  gameplay.py  render.py  plugin.py
    engine.py        # project state machine
    scheduler.py     # schedule + quiet hours
    cli.py           # argparse entry `congty`
  tests/ ...         # one test file per module, plus fakes/fake_cli.py
```

Shared types (defined in Task 1–3, used everywhere):

```python
# config.py
class Worker(BaseModel): id: str; kind: Literal["claude","codex","gemini"]; label: str
    command: list[str]            # e.g. ["codex","exec","--skip-git-repo-check","-"]
    env: dict[str,str] = {}       # e.g. CODEX_HOME for 2nd account
    limit_patterns: list[str]     # regex, case-insensitive
    reset_patterns: list[str]     # regex with named group (?P<time>HH:MM)
    runs_per_5h: int; runs_per_week: int; timeout_seconds: int = 900
class Department(BaseModel): id: str; name: str; prompt_file: str; workers: list[str]
    output_file: str; criteria: list[str]
class Step(BaseModel): id: str; type: Literal["ai","tool"]; department: str | None = None
    plugin: str | None = None; approval_in_modes: list[Literal["step","final","auto"]] = []
class Company(BaseModel): id: str; name: str; leader: str; dir: Path
    departments: list[Department]; pipeline: list[Step]
    max_returns: int = 2; reserve_percent: int = 20
    schedule: Schedule; video: VideoSettings
class Schedule(BaseModel): enabled: bool = False; times: list[str] = []   # "HH:MM"
    quiet_hours: list[str] = []   # "HH:MM-HH:MM"; final_review: bool = False
class VideoSettings(BaseModel): gameplay_dir: Path; default_voice: str = "vi-VN-HoaiMyNeural"
    words_per_minute: int = 150
```

Pipeline for `video_ai` (company.yaml): `y_tuong` (ai, approval in `step`) → `content` (ai, approval in `step`) → `tao_noi_dung` (ai) → `dao_dien` (ai, Gemini) → `video` (tool, plugin `video`, approval in `final`).

---

### Task 1: Project skeleton + config loading

**Files:**
- Create: `pyproject.toml`, `src/congty/__init__.py`, `src/congty/config.py`, `workers.yaml`, `companies/video_ai/company.yaml`, `companies/video_ai/prompts/*.md`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: models above; `load_workers(path: Path) -> dict[str, Worker]`; `load_company(company_dir: Path) -> Company` (resolves `dir`, relative `gameplay_dir`, checks every `prompt_file` exists, every department worker id exists in workers, every `Step.department`/`plugin` is valid → raises `ConfigError(message_vi: str)`).

- [ ] **Step 1: Write failing tests**
  - `test_load_real_video_company`: `load_company(Path("companies/video_ai"))` → 4 departments with ids `{"y_tuong","content","tao_noi_dung","dao_dien"}`, pipeline ids `["y_tuong","content","tao_noi_dung","dao_dien","video"]`, `max_returns == 2`, `reserve_percent == 20`, `video.default_voice == "vi-VN-HoaiMyNeural"`.
  - `test_unknown_worker_rejected`: department referencing `"chatgpt9"` → `ConfigError` whose message contains `"chatgpt9"`.
  - `test_missing_prompt_rejected`: `prompt_file: khong_co.md` → `ConfigError` containing `"khong_co.md"`.
- [ ] **Step 2: Run** `pytest tests/test_config.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `config.py`; write `workers.yaml` with `claude1` (`["claude","-p","--output-format","text"]`), `chatgpt1` (`["codex","exec","--skip-git-repo-check","-"]`), `gemini1` (`["gemini","-p",""]` reading stdin), limit patterns `["usage limit","rate limit","quota","Individual quota reached","limit reached"]`, reset pattern `"(?:try again at|mở lại|resets? at)\\s*(?P<time>\\d{1,2}:\\d{2})"`. Departments: y_tuong `[chatgpt1, gemini1]`, content `[chatgpt1, gemini1]`, tao_noi_dung `[gemini1, chatgpt1]`, dao_dien `[gemini1, chatgpt1]`. Write the 5 prompts in Vietnamese stating role, output format (y_tuong: numbered list 5–10 ideas each with tóm tắt + lý do hút; content: full story 1500–4500 words, original/public-domain only; tao_noi_dung: Markdown with `## Phần N` sections 150–450 words each with hook + cliffhanger covering the whole story, then `## Đăng bài` with YouTube title, TikTok/Reels/Shorts caption + hashtags; dao_dien: JSON `{"voice","rate","mood"}`; leader: see Task 6).
- [ ] **Step 4: Run** tests → PASS.
- [ ] **Step 5: Commit** `feat: config models and video_ai company config`

### Task 2: Utilities + SQLite store

**Files:** Create `src/congty/util.py`, `src/congty/store.py`; Test `tests/test_util.py`, `tests/test_store.py`

**Interfaces:**
- Produces:
  - `slugify(text: str, max_len: int = 60) -> str` (strip diacritics incl. `đ→d`, lowercase, non-alnum → `-`, collapse, trim; empty → `"truyen"`).
  - `extract_json(text: str) -> dict | None` (first JSON object, tolerating ```json fences and surrounding prose).
  - `Store(db_path: Path)` with:
    `create_project(company_id: str, request: str, mode: str, scheduled: bool) -> int`;
    `get_project(pid: int) -> Project`; `set_project(pid: int, **fields)`; `list_projects(status: str | None = None) -> list[Project]`;
    `record_step(pid: int, step_id: str, status: str, attempt: int, worker_id: str | None, output_path: str | None, feedback: str | None) -> None`;
    `step_status(pid: int, step_id: str) -> str | None` (latest);
    `add_event(kind: str, message: str, pid: int | None = None, worker_id: str | None = None) -> None`; `events(limit: int = 50) -> list[Event]`;
    `worker_state(worker_id: str) -> WorkerState`; `save_worker_state(ws: WorkerState) -> None`.
  - `Project` dataclass: `id, company_id, request, mode, scheduled, status, folder, title, replacements_used, error`. Project status values: `running, awaiting_approval, waiting_quota, error, done, dropped`. Step status values: `running, accepted, returned, failed, awaiting_approval, approved`.
  - `WorkerState` dataclass: `worker_id, runs: list[float]` (timestamps), `blocked_until: float | None`, `busy_project: int | None`.

- [ ] **Step 1: Failing tests**
  - `test_slugify_vietnamese`: `slugify("Ngôi nhà số 13: Lời nguyền!") == "ngoi-nha-so-13-loi-nguyen"`; `slugify("Đêm đỏ") == "dem-do"`; `slugify("!!!") == "truyen"`.
  - `test_extract_json_fenced_and_prose`: `extract_json('Đây:\n```json\n{"verdict":"accept"}\n```\nxong') == {"verdict":"accept"}`; `extract_json("không có") is None`.
  - `test_store_roundtrip_survives_reopen`: create project, record two steps, close, reopen `Store` on same file → `step_status(pid,"y_tuong") == "accepted"`, project fields intact.
  - `test_events_order`: 3 events → `events(2)` returns the 2 newest, newest first.
- [ ] **Step 2:** `pytest tests/test_util.py tests/test_store.py -v` → FAIL.
- [ ] **Step 3: Implement** (`unicodedata.normalize("NFD")`; JSON extraction via `json.JSONDecoder().raw_decode` scanning from each `{`). Store creates tables if missing; `runs` stored as JSON text.
- [ ] **Step 4:** tests → PASS.
- [ ] **Step 5: Commit** `feat: utils and sqlite store`

### Task 3: Event log + notifications + quota

**Files:** Create `src/congty/notify.py`, `src/congty/quota.py`; Test `tests/test_notify.py`, `tests/test_quota.py`

**Interfaces:**
- Consumes: `Store`, `Worker`, `WorkerState`.
- Produces:
  - `log(store: Store, kind: str, message: str, pid: int | None = None, worker_id: str | None = None, toast: bool = False, project_folder: Path | None = None) -> None` — writes event, appends `"[HH:MM:SS] message"` line to `project_folder/nhat_ky.txt` if given, and if `toast` calls `show_toast(title="Công ty AI", message)`.
  - `show_toast(title: str, message: str) -> None` — on Windows runs PowerShell BurntToast-free toast via `[Windows.UI.Notifications]`; elsewhere no-op; never raises.
  - `usage(worker: Worker, ws: WorkerState, now: float) -> tuple[float, float]` — percent used in last 5h and last 7 days (runs / runs_per_* × 100, capped 100).
  - `is_available(worker, ws, now, reserve_percent: int, scheduled: bool) -> bool` — false if `blocked_until > now` or busy; when `scheduled`, also false if either usage > `100 - reserve_percent`.
  - `detect_limit(worker: Worker, output: str, now: datetime) -> datetime | None` — None if no limit pattern; else reset time from reset patterns (today, or tomorrow if already passed) or `now + 5h` if not parsed.

- [ ] **Step 1: Failing tests**
  - `test_usage_counts_window`: runs_per_5h=10, runs at now-1h ×3 and now-6h ×2 → 5h usage 30.0, weekly usage computed on 5 runs.
  - `test_reserve_only_for_scheduled`: 5h usage 85% → `is_available(...,20,scheduled=True) is False`, `scheduled=False` → True.
  - `test_detect_limit_with_time`: output `"Individual quota reached... try again at 09:49"` at 08:00 → 09:49 same day; at 10:00 → 09:49 next day.
  - `test_detect_limit_no_time_defaults_5h`; `test_detect_limit_none` for normal output.
  - `test_log_appends_project_file` (tmp folder, two calls → two lines in `nhat_ky.txt`), `show_toast` monkeypatched to record call when `toast=True`.
- [ ] **Step 2:** run → FAIL.  **Step 3:** implement.  **Step 4:** run → PASS.
- [ ] **Step 5: Commit** `feat: event log, toast, quota estimation`

### Task 4: Worker runner (subprocess)

**Files:** Create `src/congty/runner.py`, `tests/fakes/fake_cli.py`; Test `tests/test_runner.py`

**Interfaces:**
- Consumes: `Worker`, `detect_limit`.
- Produces:
  - `RunResult` dataclass: `ok: bool, output: str, limit_until: datetime | None, error: str | None, duration: float`.
  - `run_worker(worker: Worker, prompt: str, workdir: Path, now: Callable[[], datetime] = datetime.now) -> RunResult` — `subprocess.run(worker.command, input=prompt, cwd=workdir, env=os.environ|worker.env, capture_output=True, text=True, encoding="utf-8", timeout=worker.timeout_seconds)`; checks stdout+stderr for limit; non-zero exit without limit → `ok=False, error="exit <code>: <last 500 chars stderr>"`; `TimeoutExpired` → `ok=False, error="timeout <n>s"`; `FileNotFoundError` → `ok=False, error="Không tìm thấy lệnh <cmd[0]>"`.
  - `Runner` protocol `__call__(worker, prompt, workdir) -> RunResult` (engine takes any callable, tests inject fakes).

`fake_cli.py`: reads stdin, behaviour from env `FAKE_MODE`: `echo` (prints `OUT:` + first line of stdin), `limit` (prints "usage limit reached, try again at 23:59", exit 1), `fail` (stderr "boom", exit 2), `hang` (sleep 30).

- [ ] **Step 1: Failing tests** (worker.command = `[sys.executable, "tests/fakes/fake_cli.py"]`):
  - `test_echo_passes_prompt_via_stdin`: prompt with Vietnamese "Truyện ma\n..." 20,000 chars long → `ok`, output starts with `"OUT: Truyện ma"`.
  - `test_limit_detected` → `ok False`, `limit_until.hour == 23 and .minute == 59`.
  - `test_fail_nonzero` → `ok False`, `"boom" in error`.
  - `test_hang_times_out` with `timeout_seconds=1` → `error == "timeout 1s"`, duration < 5.
  - `test_missing_command` → error starts with `"Không tìm thấy lệnh"`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS.
- [ ] **Step 5: Commit** `feat: worker CLI runner with stdin, timeout, limit detection`

### Task 5: Tool plugin interface + video "director" parsing

**Files:** Create `src/congty/plugins/__init__.py`, `src/congty/plugins/video/__init__.py`, `src/congty/plugins/video/director.py`; Test `tests/test_plugins.py`, `tests/video/test_director.py`

**Interfaces:**
- Produces:
  - `ToolContext` dataclass: `company: Company, project_folder: Path, log: Callable[[str], None]`.
  - `ToolPlugin` protocol: `name: str`; `run(ctx: ToolContext) -> ToolResult`.
  - `ToolResult` dataclass: `ok: bool, files: list[Path], error: str | None`.
  - `register(plugin: ToolPlugin) -> None`; `get_plugin(name: str) -> ToolPlugin` (KeyError → `ConfigError`); `load_builtin_plugins() -> None` (registers `video`).
  - `Direction` dataclass: `voice: str, rate: str, mood: str`; `parse_direction(text: str, default_voice: str) -> Direction` — uses `extract_json`; voice must start with `"vi-VN-"` else default; rate must match `^[+-]\d{1,2}%$` else `"+0%"`; mood lowercase, default `"bất kỳ"`.

- [ ] **Step 1: Failing tests**: register/get roundtrip; unknown → ConfigError; `parse_direction('{"voice":"en-US-Aria","rate":"fast","mood":"Tối"}', "vi-VN-HoaiMyNeural") == Direction("vi-VN-HoaiMyNeural","+0%","tối")`; valid input kept as-is.
- [ ] **Steps 2–4:** run FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat: tool plugin registry and director parsing`

### Task 6: Leader review

**Files:** Create `src/congty/leader.py`; Modify `companies/video_ai/prompts/leader.md`; Test `tests/test_leader.py`

**Interfaces:**
- Consumes: `Company`, `Department`, `extract_json`, `Runner`, `RunResult`.
- Produces:
  - `Verdict` dataclass: `verdict: Literal["accept","return"]`, `feedback: str`, `next_instructions: str`, `chosen_index: int | None`, `title: str | None`.
  - `build_review_prompt(company: Company, dept: Department, request: str, output: str, attempt: int, history: list[str]) -> str` — leader.md text + request + department name + `criteria` as bullet list + attempt number + output; for `y_tuong` asks to set `chosen_index` (1-based); for `content` asks to set `title`; always asks for JSON only: `{"verdict","feedback","next_instructions","chosen_index","title"}`.
  - `review(runner: Runner, leader: Worker, prompt: str, workdir: Path) -> Verdict | RunResult` — runs leader; on limit/fail returns the `RunResult`; parses with `extract_json`; invalid → one retry with appended line `"Chỉ trả về JSON hợp lệ."`; still invalid → raises `LeaderError(raw_text)`.

- [ ] **Step 1: Failing tests** (fake runner callable returning scripted outputs):
  - `test_prompt_contains_criteria_and_json_schema`: prompt includes every criterion string and `"verdict"`.
  - `test_parse_accept_in_fence` → `Verdict("accept",...)`.
  - `test_garbage_then_valid_retries_once`: runner returns `"ừm"` then valid JSON → Verdict, runner called twice, second prompt ends with `"Chỉ trả về JSON hợp lệ."`.
  - `test_garbage_twice_raises` → `LeaderError` with raw text.
  - `test_limit_passthrough` → returns the RunResult with `limit_until`.
- [ ] **Steps 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat: leader review with JSON verdict`

### Task 7: Engine — project state machine

**Files:** Create `src/congty/engine.py`; Test `tests/test_engine.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `Engine(company: Company, workers: dict[str, Worker], store: Store, runner: Runner = run_worker, clock: Callable[[], datetime] = datetime.now)`.
  - `start(request: str, mode: str, scheduled: bool = False) -> int` — creates project, folder `du_an/<date>_<slug(request)>` (renamed to the leader `title` slug after `content` accepted), returns pid.
  - `advance(pid: int) -> str` — runs steps until project leaves `running`; returns new status. Per step:
    1. Skip steps with status `accepted`/`approved` (resume).
    2. AI step: pick first worker in `dept.workers` with `is_available(...)`; none → status `waiting_quota`, toast log `"Hết hạn mức: phòng <name> đang chờ, mở lại lúc HH:MM"` (earliest `blocked_until`). Prompt = department prompt + request + (for `y_tuong` only: line `"Truyện đã làm, không trùng đề tài:"` + titles of all `done` projects of this company) + previous accepted outputs (idea chosen, story, scripts) + leader `next_instructions` / `feedback`. Write output to `project_folder/dept.output_file` (`y_tuong.md`, `truyen.md`, `kich_ban.md`, `dao_dien.json`). Record run timestamp. On `limit_until` → `blocked_until`, log, retry same step with next worker. On fail → log, try next worker; all failed → project `error`.
    3. Leader review (also via availability check on `company.leader`; leader blocked → `waiting_quota`). `return` → record `returned`, rerun with feedback; after `max_returns` returns → if `scheduled` and `replacements_used < 2`: log toast, mark `dropped` reason, restart from `y_tuong` excluding this idea (increment `replacements_used`); else project `awaiting_approval` with toast `"Cần bạn duyệt: <step> chưa đạt sau 2 lần"`. `LeaderError` → project `error`, raw text in log.
    4. After `tao_noi_dung` accepted: split `kich_ban.md` into `kich_ban/phan_XX.md` (on `## Phần N` headings) and `dang_bai.md` (`## Đăng bài` section). Fewer than 1 part → treat as leader `return` with feedback `"Thiếu các phần ## Phần N"`.
    5. If `mode in step.approval_in_modes` (or `final` and `scheduled and schedule.final_review` for the video step): record `awaiting_approval`, project `awaiting_approval`, toast, stop.
    6. Tool step: `get_plugin(step.plugin).run(ctx)`; not ok → project `error`.
    7. All steps done → `done`, toast `"Xong: <title>"`.
  - `approve(pid: int, choice: int | None = None, feedback: str | None = None) -> None` — on the pending step: `feedback` given → treat as return with that feedback (doesn't count toward `max_returns`); `choice` for `y_tuong` overrides chosen idea; else mark `approved`; project → `running`.
  - `reject(pid: int) -> None` → project `dropped`.
  - `resume_all() -> None` — `advance` every project in `running` or `waiting_quota` whose blocker cleared.

- [ ] **Step 1: Failing tests** (fake runner keyed by worker id; scripted outputs; stub `video` plugin registered that writes `video/ban_dai.mp4`):
  - `test_auto_mode_runs_to_done`: all accept → status `done`; folder has `y_tuong.md, truyen.md, kich_ban/phan_01.md, kich_ban/phan_02.md, dang_bai.md, dao_dien.json, video/ban_dai.mp4, nhat_ky.txt`; folder renamed to slug of leader title.
  - `test_step_mode_pauses_for_idea_and_story`: stops `awaiting_approval` after y_tuong; `approve(pid, choice=3)` → story prompt contains idea 3; stops again after content; approve → done.
  - `test_final_mode_pauses_before_video`.
  - `test_return_then_accept_passes_feedback`: second content prompt contains leader feedback text.
  - `test_two_returns_manual_goes_awaiting_approval_no_video` and toast recorded.
  - `test_two_returns_scheduled_drops_idea_and_retries` → `replacements_used == 1`, new y_tuong prompt contains "không dùng lại ý tưởng"; after 2 replacements exhausted → `awaiting_approval`.
  - `test_limit_moves_to_next_worker`: chatgpt1 returns limit → content done by gemini1; chatgpt1 `blocked_until` set; event logged.
  - `test_all_blocked_waiting_quota_then_resume`: both blocked → `waiting_quota`; advance clock past `blocked_until`; `resume_all()` → continues.
  - `test_resume_after_restart_skips_finished`: run until `awaiting_approval` after content, create new `Engine` on same db, approve + advance → y_tuong not rerun (runner call count).
  - `test_leader_garbage_sets_error`.
  - `test_idea_prompt_lists_past_titles`: after one `done` project titled "Ngôi nhà số 13", next project's y_tuong prompt contains "Ngôi nhà số 13".
  - `test_missing_parts_counts_as_return`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS.
- [ ] **Step 5: Commit** `feat: engine state machine with modes, returns, quota failover, resume`

### Task 8: Video — TTS + subtitles

**Files:** Create `src/congty/plugins/video/tts.py`, `subtitles.py`; Test `tests/video/test_subtitles.py`, `tests/video/test_tts.py`

**Interfaces:**
- Produces:
  - `WordTiming` dataclass: `text: str, start: float, end: float` (seconds).
  - `synthesize(text: str, voice: str, rate: str, out_mp3: Path) -> list[WordTiming]` — `edge_tts.Communicate(text, voice, rate=rate)`; stream, write audio chunks, collect `WordBoundary` (offset/duration in 100-ns units ÷ 1e7). Import `edge_tts` inside function; missing → `RuntimeError("Chưa cài edge-tts: pip install edge-tts")`.
  - `chunk_words(words: list[WordTiming], per_chunk: int) -> list[WordTiming]` (joined text, start of first, end of last; also breaks after `. ! ? …`).
  - `write_ass(chunks: list[WordTiming], out: Path, layout: Literal["long","short"], label: str | None = None) -> None` — long: PlayRes 1920×1080, font size 54, bottom-center (Alignment 2), MarginV 80, `per_chunk` 8 by caller; short: PlayRes 1080×1920, font size 96 bold, white with 6px black outline, middle-center (Alignment 5), caller uses `per_chunk` 3; `label` ("Phần 2") drawn top-center for whole duration, font size 72. Times `H:MM:SS.cc`.

- [ ] **Step 1: Failing tests**
  - `test_chunk_three_words_and_sentence_break`: words "Đêm. Tôi nghe tiếng gõ cửa" with timings → chunks `["Đêm.","Tôi nghe tiếng","gõ cửa"]`, times from first/last word.
  - `test_ass_short_has_label_and_center_style`: file contains `PlayResX: 1080`, `PlayResY: 1920`, a style with alignment `5`, dialogue `Phần 2`, and time `0:00:01.50` for a chunk starting at 1.5s.
  - `test_ass_long_bottom`: `PlayResX: 1920`, alignment `2`.
  - `test_synthesize_uses_fake_edge_tts`: monkeypatch `sys.modules["edge_tts"]` with a fake `Communicate` whose `stream()` yields an audio chunk and two `WordBoundary` items (offset 0 / 5_000_000, duration 4_000_000) → mp3 written, timings `[(0.0,0.4),(0.5,0.9)]`.
- [ ] **Steps 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat: edge-tts synthesis and ASS subtitles`

### Task 9: Video — gameplay + ffmpeg render + plugin

**Files:** Create `src/congty/plugins/video/gameplay.py`, `render.py`, `plugin.py`; Test `tests/video/test_gameplay.py`, `tests/video/test_render.py`, `tests/video/test_video_plugin.py`

**Interfaces:**
- Consumes: `Direction`, `synthesize`, `chunk_words`, `write_ass`, `ToolContext/ToolResult`, `VideoSettings`.
- Produces:
  - `GameplayError(Exception)`.
  - `pick_clip(gameplay_dir: Path, mood: str, rng: random.Random) -> Path` — videos `*.mp4|*.mkv|*.mov`; prefer files whose path (filename or subfolder) contains the mood slug (`toi`, `hang`, `ban-ngay`…); else any; none → `GameplayError("Không tìm thấy clip gameplay trong <dir>")`.
  - `probe_duration(path: Path) -> float` (ffprobe).
  - `build_ffmpeg_cmd(clip: Path, clip_start: float, audio: Path, ass: Path, duration: float, layout: Literal["long","short"], out: Path) -> list[str]` — `ffmpeg -y -stream_loop -1 -ss <start> -i clip -i audio -t <duration> -map 0:v -map 1:a -vf <filter> -c:v libx264 -preset veryfast -crf 23 -c:a aac -b:a 160k -shortest out`; filter long: `scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,ass=<escaped>`; short: `scale=-2:1920,crop=1080:1920,ass=<escaped>`. ASS path escaping for Windows: replace `\` with `/` and `:` with `\:`.
  - `render(clip, rng, audio, ass, layout, out) -> Path` — duration = `probe_duration(audio)`; start = `rng.uniform(0, max(0, clip_dur - duration))` (0 if clip shorter — loop covers it); run cmd; non-zero → `RuntimeError` with last 800 chars of stderr.
  - `VideoPlugin` (`name="video"`), `run(ctx)`: reads `dao_dien.json` → `parse_direction`; long: `truyen.md` → `video/ban_dai.mp4` (8 words/chunk, layout long); each `kich_ban/phan_XX.md` (strip Markdown heading) → `video/phan_XX.mp4` (3 words/chunk, label `Phần N`). Temp audio/ass in `video/_tam/`, deleted on success. Logs each file via `ctx.log`. Any exception → `ToolResult(ok=False, error=str(e))`.

- [ ] **Step 1: Failing tests**
  - `test_pick_clip_prefers_mood` (files `toi/a.mp4`, `ban-ngay/b.mp4`, mood `"tối"` → a.mp4); `test_pick_clip_empty_dir_error` message contains the dir.
  - `test_ffmpeg_cmd_short_vertical`: contains `-stream_loop`, `-1`, `crop=1080:1920`, `-map`, `1:a`, and `ass=C\:/x/sub.ass` for `Path("C:/x/sub.ass")`-like input on string level.
  - `test_render_loops_short_clip` (needs ffmpeg; `pytest.mark.skipif(shutil.which("ffmpeg") is None)`): generate 2s test clip (`testsrc` 1280×720) and 5s sine audio, render short → output duration within 4.8–5.3s, size 1080×1920 via ffprobe.
  - `test_plugin_produces_all_files`: monkeypatch `synthesize` (writes 3s sine mp3 via ffmpeg, returns timings) and use real `render` (skip if no ffmpeg) with folder containing `truyen.md`, `kich_ban/phan_01.md`, `phan_02.md`, `dao_dien.json` → `video/ban_dai.mp4`, `phan_01.mp4`, `phan_02.mp4` exist, `_tam` removed, `ok True`.
  - `test_plugin_missing_story_returns_error` → `ok False`, error mentions `truyen.md`.
- [ ] **Steps 2–4:** FAIL → implement (register `VideoPlugin` in `load_builtin_plugins`) → PASS.
- [ ] **Step 5: Commit** `feat: gameplay picking, ffmpeg render, video plugin`

### Task 10: Scheduler + command line

**Files:** Create `src/congty/scheduler.py`, `src/congty/cli.py`; Modify `pyproject.toml` (`[project.scripts] congty = "congty.cli:main"`); Test `tests/test_scheduler.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `Engine`, `Store`, `load_company`, `load_workers`, `load_builtin_plugins`.
- Produces:
  - `in_quiet_hours(t: time, ranges: list[str]) -> bool` (supports overnight `"22:00-07:00"`).
  - `due_runs(schedule: Schedule, last_run: datetime | None, now: datetime) -> int` — number of `times` passed since `last_run` (today), 0 if not enabled or in quiet hours.
  - `serve(engine: Engine, store: Store, poll_seconds: int = 60, once: bool = False) -> None` — loop: `resume_all()`; for each due run `engine.start("Tự chọn đề tài", "auto", scheduled=True)` + `advance`; persist last run time in store event `kind="schedule"`.
  - CLI `congty --company companies/video_ai [--db congty.db] <cmd>` (Vietnamese help text):
    - `giao "<yêu cầu>" [--che-do step|final|auto]` → start + advance, prints pid + status.
    - `trang-thai` → per worker: id, label, status (`đang làm` / `rảnh tay` / `hết hạn mức tới HH:MM`), 5h %, week % (`ước tính`); then projects with status; then last 10 events.
    - `duyet <pid> [--chon N] [--gop-y "..."]`, `bo <pid>`, `chay` (resume_all once), `phuc-vu` (serve loop), `mo <pid>` (open folder: `os.startfile` on Windows, print path elsewhere).
    - Exit code 0; config errors print the Vietnamese message, exit 2.

- [ ] **Step 1: Failing tests**
  - `test_quiet_hours_overnight`: 23:30 in `["22:00-07:00"]` True, 12:00 False.
  - `test_due_runs_counts_passed_times`: times `["08:00","20:00"]`, last 07:00, now 21:00 → 2; enabled False → 0; now in quiet hours → 0.
  - `test_cli_giao_and_trang_thai` (fake runner injected via `cli.main(argv, runner=fake)`): `giao "truyện ma trường học" --che-do auto` exits 0 and prints `done`; `trang-thai` output contains `"rảnh tay"` and `"ước tính"`.
  - `test_cli_bad_company_exit_2`.
- [ ] **Steps 2–4:** FAIL → implement → PASS.
- [ ] **Step 5: Commit** `feat: scheduler and Vietnamese CLI`

### Task 11: End-to-end check + Windows setup guide

**Files:** Create `HUONG_DAN.md`, `tests/test_e2e.py`

- [ ] **Step 1: Write e2e test** (skip if no ffmpeg): real config copy in tmp, workers replaced by `fake_cli.py` scripted to produce valid outputs per department (env `FAKE_MODE=script`, `FAKE_SCRIPT=<json map department→text>`; extend fake_cli), monkeypatched `synthesize`, 3 tiny gameplay clips → `congty giao "..." --che-do auto` → `done`, 1 long + ≥2 short mp4 files playable (ffprobe duration > 0).
- [ ] **Step 2:** run full suite `pytest -v` → all PASS.
- [ ] **Step 3: Write `HUONG_DAN.md`** (Vietnamese): install Python 3.11+, ffmpeg (winget `Gyan.FFmpeg`), `pip install -e . edge-tts`; install/log in `claude`, `codex`, `gemini` CLIs; put gameplay into `companies/video_ai/gameplay/` (optional subfolders `toi`, `hang`, `ban-ngay`); edit `workers.yaml` (second account via `env: {CODEX_HOME: ...}`); commands `giao`, `trang-thai`, `duyet`, `phuc-vu`; how to auto-start `congty phuc-vu` with Task Scheduler; note quota bars are estimates.
- [ ] **Step 4: Manual smoke on owner's PC** (owner present): `congty giao "truyện ma ngắn về trường học ban đêm" --che-do step` → approve idea + story → files appear in `du_an/...`; videos play. Record any CLI flag mismatch in `workers.yaml`.
- [ ] **Step 5: Commit** `docs: Vietnamese setup guide and e2e test`
