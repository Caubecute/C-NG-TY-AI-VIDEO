# Nhạc nền, giao diện mượt, đăng mạng xã hội (Đợt 2b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add background music to every video, make the dashboard update smoothly, and let the owner connect YouTube / TikTok / Facebook Page / Instagram accounts and post finished videos (manually or automatically, spaced in time) through each platform's official API.

**Architecture:** Music is mixed by the existing video plugin with ffmpeg (sidechain ducking). Posting is a separate outbox (`posts` table) processed by the existing serve loop, with one uploader module per platform calling the platform API with stdlib `urllib`; OAuth runs through the existing local server (`/oauth/<platform>/...`). Secrets live outside the repo in a per-user file (DPAPI-encrypted on Windows). The dashboard gains page navigation (Tổng quan · Đăng bài · Tài khoản · Cài đặt) and keyed incremental rendering.

**Tech Stack:** Python stdlib (`urllib.request`, `hashlib`, `secrets`, `ctypes` for DPAPI), ffmpeg, existing `congty` package, vanilla JS/CSS. Tests: pytest, a fake platform HTTP server, Playwright+Chrome for UI.

**Spec:** `docs/superpowers/specs/2026-12-03-nhac-nen-giao-dien-dang-bai-design.md`

## Global Constraints

- No new third-party Python packages; no CDN / build tools. Windows target; pathlib; UTF-8.
- Music folder: `companies/video_ai/nhac/` (optional mood subfolders), extensions `.mp3 .m4a .wav .ogg`. Director JSON gains `music` (a subfolder name, `"bất kỳ"`, or `"không"`). Default music level −18 dB relative to voice (setting `music_volume_db`, default `-18`), fade in 2 s, fade out 3 s, sidechain ducking under the voice, loop if shorter. Setting `music_enabled` default on.
- Posting spacing setting `khoang_cach_dang_gio` default `3`. Long video posts immediately; parts spaced by that many hours in order Phần 1, 2, …
- Targets: `ban_dai.mp4` → YouTube; each `phan_XX.mp4` → YouTube Shorts, TikTok, Facebook Reels (Page), Instagram Reels. Facebook part longer than `fb_reels_max_seconds` (90) → Page video (`/{page-id}/videos`) instead. Instagram longer than `ig_reels_max_seconds` (900) → permanent `loi`.
- Redirect URI shown to the owner and used: `http://127.0.0.1:<port>/oauth/<nen_tang>/callback` with `<nen_tang>` in `youtube | tiktok | facebook | instagram` (Instagram uses the Facebook app + login).
- PKCE for Google and TikTok; `state` for all. YouTube/TikTok privacy `private` / `SELF_ONLY` unless the platform's "đã kiểm duyệt" switch is on.
- Post states: `cho` → `dang_tai` → `da_dang` | `loi`. Unique (project_id, account_id, file). Temporary errors retry after 5 min, 30 min, 2 h (max 3 attempts); permanent errors stop. On startup any `dang_tai` → `loi` with exactly: "Không rõ đã đăng xong chưa — kiểm tra trên nền tảng rồi bấm Thử lại hoặc Đánh dấu đã đăng". Retry reuses the same row.
- Late posts: per account, the first overdue post goes now; remaining overdue posts of that account are re-spaced from now.
- Secrets file: Windows `%APPDATA%\congty\secrets.json` (DPAPI-encrypted), else `~/.config/congty/secrets.json` mode 600. Never inside the repo; never returned by any API.
- Meta tokens: long-lived user token (~60 days) → Page token; warn 7 days before expiry ("cần đăng nhập lại") + toast.
- All UI text Vietnamese; `textContent` only; no browser dialogs.

## Rulings (planner)

- **P-A** Platform endpoints/URLs live in one module `posting/platforms.py` as a dict per platform; tests override base URLs to a fake server. Endpoints listed per task are from the official docs at plan time; implementers may WebFetch the official docs to confirm and must note any change.
- **P-B** TikTok PKCE for desktop: TikTok documents its code_challenge as the **hex** SHA-256 of the verifier (not base64url). Implementer confirms against https://developers.tiktok.com/doc/login-kit-desktop and implements what the doc says; Google uses RFC 7636 S256 base64url.
- **P-C** Plugin settings: `ToolContext` gains `settings: dict[str, str]` (default empty) filled by the engine from `Store` settings, so the video plugin reads `music_enabled` / `music_volume_db` without a store.

## Review Focus

1. OAuth callback with missing/mismatched `state` or a platform `error` param → 400 page in Vietnamese, nothing saved. (Task 4)
2. Expired token whose refresh fails → account `can_dang_nhap_lai`, its posts stay `cho` (no retry storm), one toast. (Task 5)
3. Connection drop mid-upload → temporary `loi`, retried on schedule; a permanent 4xx (e.g. video too long) → `loi` with the platform's message, other accounts unaffected. (Task 6)
4. `GET /api/tai-khoan` and the page never expose client secrets or tokens (only masked ids / names). (Task 3)
5. Music file corrupt or unreadable → the video still renders without music and logs one line, never fails the project. (Task 1)

---

## File Structure

```
src/congty/plugins/video/music.py        (new) pick_track, music filter graph
src/congty/plugins/video/{render,plugin,director,check}.py   (modify)
src/congty/plugins/__init__.py            (modify) ToolContext.settings
src/congty/engine.py                      (modify) fill ToolContext.settings; on_done hook
src/congty/secrets_store.py               (new) per-user encrypted secrets
src/congty/posting/__init__.py            (new)
src/congty/posting/platforms.py           (new) endpoint table + limits
src/congty/posting/http.py                (new) small urllib JSON/upload helpers + errors
src/congty/posting/accounts.py            (new) accounts + app credentials model
src/congty/posting/oauth.py               (new) auth URL, callback, token refresh per platform
src/congty/posting/outbox.py              (new) posts table ops, scheduling, processing loop step
src/congty/posting/uploaders/{youtube,tiktok,facebook,instagram}.py  (new)
src/congty/actions.py, web/server.py, scheduler.py, cli.py           (modify)
src/congty/web/static/{index.html,app.js,style.css}                  (modify)
tests/fakes/fake_platforms.py             (new) fake HTTP server for all 4 platforms
HUONG_DAN.md, README.md                   (modify)
```

---

### Task 1: Background music

**Files:** Create `src/congty/plugins/video/music.py`; Modify `render.py`, `plugin.py`, `director.py`, `check.py`, `plugins/__init__.py` (ToolContext.settings), `engine.py` (pass settings), `companies/video_ai/prompts/dao_dien.md`; create `companies/video_ai/nhac/.gitkeep`; Test `tests/video/test_music.py`, extend `tests/video/test_render.py`, `tests/video/test_video_plugin.py`, `tests/video/test_director.py`, `tests/test_engine.py`

**Interfaces:**
- Produces: `Direction.music: str` (default `"bất kỳ"`; `parse_direction` accepts `music`, strips/lowercases, empty → `"bất kỳ"`). `pick_track(music_dir: Path, mood: str, rng) -> Path | None` (same matching rules as `pick_clip`; `"không"` or no files → None). `music_moods(music_dir) -> list[str]` (subfolder names). `build_ffmpeg_cmd(..., music: Path | None = None, music_volume_db: float = -18.0)` — with music: add `-stream_loop -1 -i <music>`, a `-filter_complex` that applies `volume={db}dB`, fades (in 2 s at 0, out 3 s ending at duration), and `sidechaincompress` keyed by the voice, then `amix` voice+ducked music → mapped audio; without music the command is byte-identical to today. `VideoPlugin.prompt_notes(company, "dao_dien")` also lists music moods ("Các loại nhạc có sẵn: …" or "bất kỳ"). `ToolContext(company, project_folder, log, settings={})`. `check_outputs` also requires an audio stream.
- Plugin behaviour: settings `music_enabled` ("0" disables), `music_volume_db`; each output picks its own track; ffmpeg failure **with** music → log "Bỏ nhạc nền cho <file>: <lý do ngắn>" and re-render without music.

- [ ] **Step 1: Failing tests** — `test_pick_track_mood_and_none` (`rung-ron/a.mp3`, `buon/b.mp3`, mood "rùng rợn" → a; "không" → None; empty dir → None); `test_cmd_without_music_unchanged` (equals current command); `test_cmd_with_music_has_sidechain_and_fades` (contains `sidechaincompress`, `afade=t=in`, `afade=t=out`, `volume=-18dB`, `-stream_loop` twice); `test_render_with_music_has_audio_and_duration` (ffmpeg; 5 s voice sine + 2 s music → output ~5 s, one audio stream); `test_corrupt_music_falls_back` (music file of random bytes → video rendered, log line contains "Bỏ nhạc nền"); `test_music_disabled_setting`; `test_parse_direction_music`; `test_dao_dien_prompt_lists_music_moods`; `test_engine_passes_settings_to_tool_context`.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS. Update `dao_dien.md` (choose `music` from "Các loại nhạc có sẵn", or "không").
- [ ] **Step 5: Commit** `feat: background music mixed under the narration`

### Task 2: Smooth dashboard + page navigation + settings page

**Files:** Modify `web/static/index.html`, `app.js`, `style.css`, `actions.py` (cai_dat keys), `web/server.py` (cai-dat body keys), `snapshot.py` (settings in snapshot); Test extend `tests/test_web_ui.py`, `tests/test_actions.py`, `tests/test_web_server.py`

**Interfaces:**
- `Actions.cai_dat(default_mode=None, schedule_enabled=None, music_enabled: bool | None = None, music_volume_db: float | None = None, khoang_cach_dang_gio: float | None = None) -> dict` (volume range −40..0 else 400 "Âm lượng nhạc phải từ -40 đến 0 dB"; spacing 0..48 else 400). Snapshot `settings` gains `music_enabled`, `music_volume_db`, `khoang_cach_dang_gio`.
- Page: top nav tabs **Tổng quan · Đăng bài · Tài khoản · Cài đặt** (hash routing `#tong-quan` etc., default tổng quan). Đăng bài / Tài khoản show an empty state "Sẽ có ở bước sau" until Tasks 7. Cài đặt: switch Nhạc nền, slider Âm lượng nhạc (dB), number Khoảng cách đăng (giờ) — saved via `/api/cai-dat`.
- Smoothness: keyed incremental updates for worker cards and SVG edges (create once per id, update attributes/text only when changed; remove stale ids); CSS transitions ≤300 ms on card status color and bar width, disabled under `prefers-reduced-motion`; `getJson` aborts after 5000 ms (banner shows); fixes: failed mode change restores server value; armed Bỏ survives re-render; approval buttons stay disabled until the card is gone; detail panel ignores stale responses; banner positioned below the actual header height.
- [ ] **Step 1: Failing tests** — `test_edges_not_rebuilt_between_polls` (Playwright: mark an SVG path with a JS property, wait 2 polls, same element still present when data unchanged); `test_hung_server_shows_banner` (server handler sleeps 8 s → banner within 7 s); `test_settings_page_saves` (change volume → `/api/cai-dat` → snapshot shows it); `test_nav_tabs`; actions/server validation tests for new keys.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS; refresh `docs/screenshots/dashboard.png` (CONGTY_SCREENSHOT=1).
- [ ] **Step 5: Commit** `feat: smoother dashboard, navigation and settings page`

### Task 3: Secrets, accounts and app credentials

**Files:** Create `secrets_store.py`, `posting/__init__.py`, `posting/platforms.py`, `posting/accounts.py`; Modify `store.py` (accounts table), `web/server.py`, `actions.py`; Test `tests/posting/test_secrets.py`, `tests/posting/test_accounts.py`, extend `tests/test_web_server.py`

**Interfaces:**
- `SecretsStore(path: Path | None = None)` — default path per Global Constraints; `get(key) -> dict | None`, `set(key, value: dict)`, `delete(key)`; on win32 encrypt the whole JSON with DPAPI (`CryptProtectData`/`CryptUnprotectData` via ctypes); elsewhere plain JSON, file mode 0o600; atomic write; `protect`/`unprotect` functions injectable for tests. Raises if the path resolves inside the repo root (guard).
- `platforms.PLATFORMS: dict[str, dict]` with keys per platform: `auth_url`, `token_url`, `api_base`, `upload_base`, `scopes`, `pkce` ("hex"|"s256"|None), limits (`fb_reels_max_seconds=90`, `ig_reels_max_seconds=900`); `override_base_urls(mapping)` for tests.
- accounts table: `accounts(id INTEGER PK, platform TEXT, remote_id TEXT, name TEXT, auto_post INTEGER DEFAULT 0, status TEXT DEFAULT 'ok', token_expires_at REAL, created_at REAL, UNIQUE(platform, remote_id))`; status ∈ `ok | can_dang_nhap_lai`. Tokens in SecretsStore under `token:<account id>`; app credentials under `app:<platform>` (`youtube`, `tiktok`, `meta`).
- `Actions.tai_khoan() -> {"apps": {platform: {"configured": bool, "client_id_masked": "abcd…wxyz"}}, "accounts": [{id, platform, name, auto_post, status, expires_in_days}], "redirect_uris": {platform: url}, "da_kiem_duyet": {"youtube": bool, "tiktok": bool}}`; `luu_ung_dung(platform, client_id, client_secret)`; `go_tai_khoan(id)` (deletes row + token); `tu_dong(id, bool)`; `kiem_duyet(platform, bool)` (setting).
- Routes: `GET /api/tai-khoan`; `POST /api/tai-khoan/ung-dung`, `/api/tai-khoan/go`, `/api/tai-khoan/tu-dong`, `/api/tai-khoan/kiem-duyet`.
- [ ] **Step 1: Failing tests** — `test_secrets_roundtrip_and_mode_600` (POSIX); `test_secrets_dpapi_path_used_on_win32` (monkeypatch sys.platform + fake protect/unprotect: file bytes ≠ plaintext); `test_secrets_refuses_repo_path`; `test_tai_khoan_never_returns_secrets` (Review Focus 4: response text contains neither the secret nor the token); `test_masking`; `test_go_tai_khoan_deletes_token`; route tests.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: per-user secrets, accounts and app credentials`

### Task 4: OAuth connect flows (4 platforms)

**Files:** Create `posting/oauth.py`, `posting/http.py`, `tests/fakes/fake_platforms.py`; Modify `web/server.py`; Test `tests/posting/test_oauth.py`

**Interfaces:**
- `http.request_json(method, url, *, headers=None, params=None, json_body=None, form=None, timeout=60) -> dict` raising `PlatformError(message: str, permanent: bool, status: int | None)` (4xx except 408/429 → permanent; 5xx/429/network → temporary). `http.put_bytes(url, data: bytes, headers) -> tuple[int, dict, bytes]`.
- `oauth.start(platform: str, redirect_uri: str, store, secrets) -> str` (auth URL; stores `state` + verifier with 10-min expiry in secrets under `oauth_pending:<state>`). `oauth.finish(platform, query: dict, redirect_uri, store, secrets) -> dict` returning `{"accounts": [...created]}` or `{"choose": [{"remote_id","name"}], "pending_id": str}` for Facebook Pages / Instagram accounts; `oauth.choose(pending_id, remote_ids: list[str], store, secrets)`. `oauth.access_token(account_id, store, secrets) -> str` (refreshes Google/TikTok when <5 min left; on refresh failure marks account `can_dang_nhap_lai`, toasts once, raises `PlatformError(permanent=False)` with message "Tài khoản cần đăng nhập lại"); Meta: warn when <7 days.
- Platform specifics (P-A): Google auth `https://accounts.google.com/o/oauth2/v2/auth`, token `https://oauth2.googleapis.com/token`, scopes `youtube.upload youtube.readonly`, `access_type=offline&prompt=consent`, channel via `GET /youtube/v3/channels?part=snippet&mine=true`. TikTok auth `https://www.tiktok.com/v2/auth/authorize/`, token `https://open.tiktokapis.com/v2/oauth/token/`, scopes `user.info.basic,video.publish`, user via `/v2/user/info/?fields=open_id,display_name`. Meta (Facebook + Instagram) dialog `https://www.facebook.com/v25.0/dialog/oauth`, token `https://graph.facebook.com/v25.0/oauth/access_token` then `grant_type=fb_exchange_token`; Pages via `/me/accounts?fields=id,name,access_token,instagram_business_account{id,username}`; scopes Facebook `pages_show_list,pages_read_engagement,pages_manage_posts,publish_video`, Instagram adds `instagram_basic,instagram_content_publish`.
- Routes: `GET /oauth/<p>/bat-dau` → 302 to auth URL; `GET /oauth/<p>/callback` → HTML page (Vietnamese) "Đã kết nối …" or a choose form (checkboxes POST to `/oauth/chon`) or a 400 error page; these GETs are exempt from JSON-only rules but still Host-checked; the choose POST is a same-origin form → accept `application/x-www-form-urlencoded` **only** on `/oauth/chon` and require the pending_id.
- [ ] **Step 1: Failing tests** (fake platform server) — `test_youtube_connect_creates_account_with_refresh_token`; `test_tiktok_pkce_challenge_format` (per P-B) and connect; `test_facebook_choose_pages_then_accounts_created`; `test_instagram_lists_linked_accounts`; `test_callback_bad_state_400_nothing_saved` (Review Focus 1); `test_callback_error_param_400`; `test_refresh_failure_marks_relogin_and_toasts_once` (Review Focus 2); `test_meta_expiry_warning`.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: connect social accounts with OAuth`

### Task 5: Outbox, scheduling and auto-post

**Files:** Create `posting/outbox.py`; Modify `store.py` (posts table), `scheduler.py` (process due posts each iteration; startup recovery), `engine.py` (project done hook), `actions.py`, `web/server.py`; Test `tests/posting/test_outbox.py`, extend `tests/test_scheduler.py`

**Interfaces:**
- posts table per Global Constraints plus `next_try_at REAL`, `created_at REAL`; UNIQUE(project_id, account_id, file).
- `enqueue_project(pid, account_ids: list[int], store, now, spacing_hours) -> list[int]` — reads `dang_bai.md` (per-platform title/caption/hashtags; truncate: YouTube title 100, TikTok caption 2200, IG caption 2200, FB description 5000), creates rows per Global Constraints targets with scheduled times (long now; parts spaced per account); existing (pid, account, file) rows are skipped.
- `due_posts(store, now) -> list[Post]` (status `cho`, `scheduled_at <= now`, `next_try_at` null or ≤ now, account status ok; at most one per account); `respace_overdue(store, now, spacing_hours)` per Global Constraints; `recover_interrupted(store)`; `process_due(store, secrets, uploaders: dict[str, Callable], now, log)` → for each due post: set `dang_tai`, call uploader, set `da_dang` + url/remote_id, or on `PlatformError` temporary → `cho` with backoff / after 3 attempts `loi`; permanent → `loi` with message + toast.
- Uploader callable signature (Task 6 implements): `upload(post: Post, account: Account, token: str, file_path: Path, settings: dict) -> UploadResult(remote_id: str, url: str | None)`.
- Engine: when a project becomes `done`, call `on_project_done(pid)` hook → enqueue for accounts with `auto_post=1` (hook installed by serve; no-op if none).
- Actions + routes: `POST /api/dang` `{pid, account_ids}`; `GET /api/bai-dang?status=` list; `POST /api/bai-dang/thu-lai` `{id}` (loi → cho, attempts 0); `/api/bai-dang/da-dang` `{id, url?}`; `/api/bai-dang/huy` `{id}` (cho/loi → deleted).
- serve: on start `recover_interrupted`; each iteration `respace_overdue` then `process_due` (real uploaders by platform; tests inject fakes).
- [ ] **Step 1: Failing tests** — `test_enqueue_targets_and_spacing` (1 long + 3 parts, YouTube+TikTok accounts → YouTube gets long now + parts at +3h,+6h,+9h; TikTok parts only); `test_enqueue_idempotent`; `test_fb_long_part_goes_page_video` (part 100 s → target kind page_video); `test_due_one_per_account`; `test_respace_overdue`; `test_recover_interrupted_message_exact`; `test_temporary_error_backoff_then_loi_after_3`; `test_permanent_error_loi_other_accounts_continue` (Review Focus 3); `test_relogin_account_posts_stay_cho` (Review Focus 2); `test_auto_post_on_done`; route tests.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: posting outbox with spacing, retries and auto-post`

### Task 6: Platform uploaders

**Files:** Create `posting/uploaders/{__init__,youtube,tiktok,facebook,instagram}.py`; extend `tests/fakes/fake_platforms.py`; Test `tests/posting/test_uploaders.py`

**Interfaces:** each module exposes `upload(post, account, token, file_path, settings) -> UploadResult` (Task 5 signature); `uploaders.REGISTRY = {"youtube": ..., "tiktok": ..., "facebook": ..., "instagram": ...}`. Upload in 8 MiB chunks, never load whole file into memory.
- YouTube: resumable `POST {upload_base}/youtube/v3/videos?uploadType=resumable&part=snippet,status` (snippet title/description/tags, status.privacyStatus `private` unless da_kiem_duyet → `public`), then PUT chunks with `Content-Range`; result url `https://www.youtube.com/watch?v=<id>` (Shorts identical upload; vertical ≤3 min is auto-Shorts).
- TikTok: `POST /v2/post/publish/creator_info/query/` (use returned privacy options; `SELF_ONLY` unless da_kiem_duyet and `PUBLIC_TO_EVERYONE` offered), `POST /v2/post/publish/video/init/` with `source_info.source=FILE_UPLOAD`, `video_size`, `chunk_size`, `total_chunk_count`; PUT chunks to `upload_url` with `Content-Range`; poll `/v2/post/publish/status/fetch/` until `PUBLISH_COMPLETE` (timeout 10 min → temporary error).
- Facebook Reels: `POST /{page}/video_reels upload_phase=start` → `video_id`,`upload_url`; POST file to rupload with headers `Authorization: OAuth <token>`, `offset`, `file_size`; `upload_phase=finish&video_state=PUBLISHED&description=…`. Page video (long part): resumable `/{page}/videos` (start/transfer/finish) with `description`.
- Instagram: `POST /{ig}/media media_type=REELS upload_type=resumable caption=…` → id + uri; POST file to `rupload.facebook.com/ig-api-upload/<ver>/<id>` with `offset: 0`, `file_size`; poll `GET /{id}?fields=status_code` until `FINISHED` (ERROR → permanent; timeout 10 min → temporary); `POST /{ig}/media_publish creation_id=<id>`; url from `GET /{media}?fields=permalink`.
- [ ] **Step 1: Failing tests** against the fake server: one happy-path test per platform asserting the request sequence, chunk Content-Range headers, privacy value (private by default; public when da_kiem_duyet), and returned url; `test_upload_network_drop_is_temporary` (fake closes connection mid-PUT); `test_platform_400_is_permanent_with_message`; `test_ig_status_error_permanent`; `test_tiktok_poll_timeout_temporary` (with a short timeout setting); `test_chunks_not_loading_whole_file` (file 20 MiB, monkeypatch read size ≤ 8 MiB).
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS.
- [ ] **Step 5: Commit** `feat: YouTube, TikTok, Facebook and Instagram uploaders`

### Task 7: Đăng bài + Tài khoản pages, Đăng panel

**Files:** Modify `web/static/*`; Test extend `tests/test_web_ui.py`

- Tài khoản page: per platform card (YouTube, TikTok, Facebook/Instagram share "Ứng dụng Meta"): app status + form Client ID / Secret (secret input type password, never pre-filled), the exact redirect URI with a copy button, "Thêm tài khoản" (navigates to `/oauth/<p>/bat-dau` in the same tab), list of accounts (name, status badge incl. "cần đăng nhập lại" / "còn N ngày", auto-post switch, Gỡ with two-click confirm), and the "Ứng dụng đã qua kiểm duyệt" switch for YouTube/TikTok with the note that until then videos are riêng tư.
- Đăng bài page: filters (Chờ · Đang tải · Đã đăng · Lỗi), rows: platform badge, account, project title, file, scheduled time, status, link (opens new tab, `rel=noopener`), error text, buttons Thử lại / Đánh dấu đã đăng / Hủy (two-click).
- Chi tiết dự án: **Đăng** section (only when project done): checkboxes of connected accounts (auto-post ones pre-ticked), button Đăng → `/api/dang`, shows created posts.
- Snapshot/top bar: badge count of `loi` posts on the Đăng bài tab.
- [ ] **Step 1: Failing Playwright tests** — seeded accounts/posts: Tài khoản shows redirect URI and masked id and no secret text anywhere in DOM; toggling auto-post persists; Đăng bài filter shows a `loi` row with Thử lại → becomes Chờ; Đăng panel creates posts; no console errors; no `confirm(`/`alert(`/`prompt(` in app.js.
- [ ] **Steps 2–4:** FAIL → implement → full suite PASS; refresh screenshots `docs/screenshots/{dashboard,tai-khoan,dang-bai}.png`.
- [ ] **Step 5: Commit** `feat: accounts and posting pages`

### Task 8: Guide + end-to-end

**Files:** Modify `HUONG_DAN.md`, `README.md`; Test `tests/test_e2e_posting.py`

- Guide (Vietnamese, non-programmer): nhạc nền (where to put royalty-free music, mood folders, copyright warning, volume setting); per platform step-by-step app creation (Google Cloud: enable YouTube Data API v3, OAuth client type Desktop, add yourself as test user; TikTok for Developers: Login Kit Desktop + Content Posting API Direct Post, redirect URI; Meta for Developers: app type Business, Facebook Login, permissions, keep Development mode, IG professional account linked to Page), exact redirect URIs, adding accounts, auto-post + spacing, why YouTube/TikTok posts are private and how to apply for audit, what to do on "cần đăng nhập lại" and on the "Không rõ đã đăng xong chưa" message. Include screenshots.
- e2e: fake platform server + fake AI runner + patched TTS; connect a YouTube and a TikTok account through the real OAuth routes (fake auth server auto-redirects), mark auto-post, `giao` auto mode → done → posts enqueued → serve iterations with a fake clock post the long video and Phần 1, Phần 2 only after +3 h → statuses `da_dang` with URLs.
- [ ] **Steps:** write e2e (FAIL until wired) → fix wiring → full suite PASS → commit `docs: music and posting guide; e2e posting test`.
