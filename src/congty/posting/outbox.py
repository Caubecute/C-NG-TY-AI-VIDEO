"""Hàng chờ đăng (bảng `posts`): tạo bài theo dự án, hẹn giờ giãn cách, xử lý bài đến hạn.

Trạng thái: `cho` → `dang_tai` → `da_dang` | `loi`; chủ dự án hủy bài `cho`/`loi` → `huy` (giữ dòng
để Đăng lại dự án / tự đăng không tạo lại bài đã hủy). Mỗi (dự án, tài khoản, tệp) chỉ có một
dòng; Thử lại dùng lại chính dòng đó. Lỗi tạm thời thử lại sau 5 phút, 30 phút, 2 giờ (tối đa 3 lần
thử lại); lỗi vĩnh viễn dừng ngay. Tài khoản cần đăng nhập lại: bài giữ `cho`, không tốn lượt.
Hết hạn mức đăng trong ngày (`PlatformError.retry_after`): hẹn lại sau đó, không tốn lượt.
Thời gian là số giây epoch do người gọi truyền vào (đồng hồ của engine) để test điều khiển được."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, fields
from functools import cache
from pathlib import Path
from typing import Callable

from .. import notify
from ..secrets_store import SecretsStore
from ..store import Store
from . import accounts as _acc
from . import oauth
from .http import PlatformError
from .platforms import PLATFORMS

STATUSES = ("cho", "dang_tai", "da_dang", "loi", "huy")
KINDS = ("video", "short", "reel", "page_video")
BACKOFF = (300.0, 1800.0, 7200.0)  # 5 phút, 30 phút, 2 giờ
MAX_RETRIES = len(BACKOFF)
DEFAULT_SPACING_HOURS = 3.0
RECOVER_MESSAGE = ("Không rõ đã đăng xong chưa — kiểm tra trên nền tảng rồi bấm Thử lại "
                   "hoặc Đánh dấu đã đăng")
LONG_FILE = "video/ban_dai.mp4"
YT_TITLE_MAX = 100
YT_DESC_MAX = 5000
TIKTOK_CAPTION_MAX = 2200
IG_CAPTION_MAX = 2200
FB_DESC_MAX = 5000

_NO_UPLOADER_LOGGED: set[str] = set()  # mỗi tiến trình chỉ báo một lần cho mỗi nền tảng


@dataclass
class Post:
    id: int
    project_id: int
    account_id: int
    platform: str
    kind: str
    file: str
    title: str
    caption: str
    scheduled_at: float
    status: str
    attempts: int
    next_try_at: float | None
    remote_id: str | None
    url: str | None
    error: str | None
    created_at: float
    posted_at: float | None = None  # giờ đăng thật (đăng xong hoặc Đánh dấu đã đăng)


@dataclass
class UploadResult:
    remote_id: str
    url: str | None = None


Uploader = Callable[[Post, _acc.Account, str, Path, dict], UploadResult]
_COLS = [f.name for f in fields(Post)]


def _post(r) -> Post:
    return Post(**{c: r[c] for c in _COLS})


def get_post(store: Store, post_id: int) -> Post | None:
    r = store._conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    return _post(r) if r else None


def list_posts(store: Store, status: str | None = None,
               project_id: int | None = None) -> list[Post]:
    sql, args = "SELECT * FROM posts WHERE 1=1", []
    if status is not None:
        sql += " AND status=?"
        args.append(status)
    if project_id is not None:
        sql += " AND project_id=?"
        args.append(project_id)
    rows = store._conn.execute(sql + " ORDER BY scheduled_at, id", args).fetchall()
    return [_post(r) for r in rows]


def spacing_hours(store: Store) -> float:
    try:
        v = float(store.get_setting("khoang_cach_dang_gio") or DEFAULT_SPACING_HOURS)
    except ValueError:
        return DEFAULT_SPACING_HOURS
    return v if 0 <= v <= 48 else DEFAULT_SPACING_HOURS


# ------------------------------------------------------------------ dang_bai.md
_PLATFORM_WORDS = {
    "youtube": ("youtube", "shorts"),
    "tiktok": ("tiktok",),
    "facebook": ("facebook", "reels", "fb"),
    "instagram": ("instagram", "reels", "ig"),
}
_HEAD_RE = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")  # "#truyenma" không phải tiêu đề
_FIELD_RE = re.compile(r"^(?:[-*+]\s*)?(?:\*\*)?([^:：\n]{1,60}?)(?:\*\*)?\s*[:：]\s*(.*)$")


def _platforms_in(text: str) -> set[str]:
    words = set(re.findall(r"[a-z]+", text.lower()))
    return {p for p, keys in _PLATFORM_WORDS.items() if words & set(keys)}


def _field_kind(key: str) -> str | None:
    k = key.lower()
    if "hashtag" in k or k.strip() in ("tag", "tags", "thẻ"):
        return "hashtags"
    if "tiêu đề" in k or "title" in k or "tựa" in k:
        return "title"
    if any(w in k for w in ("caption", "mô tả", "description", "nội dung", "chú thích", "lời")):
        return "caption"
    return None


def parse_dang_bai(text: str) -> dict:
    """Đọc dang_bai.md một cách dễ dãi. Trả
    `{"general": {...}, "youtube": {...}, ...}` với mỗi mục có thể có title/caption/hashtags."""
    out: dict[str, dict[str, str]] = {"general": {}, **{p: {} for p in _PLATFORM_WORDS}}
    section: set[str] = set()

    def put(targets: set[str], kind: str, value: str) -> None:
        for t in targets or {"general"}:
            cur = out[t].get(kind)
            out[t][kind] = f"{cur}\n{value}" if cur and kind == "caption" else (cur or value)

    for raw in unicodedata.normalize("NFC", text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        h = _HEAD_RE.match(line)
        if h:
            section = _platforms_in(h.group(1))
            continue
        m = _FIELD_RE.match(line)
        kind = _field_kind(m.group(1)) if m else None
        if m and kind:
            value = re.sub(r"^\*\*\s*", "", m.group(2).strip())  # "**Tiêu đề:** X"
            if value:
                put(_platforms_in(m.group(1)) or section, kind, value)
            continue
        body = re.sub(r"^[-*+]\s*", "", line)
        if all(w.startswith("#") for w in body.split()):
            put(section, "hashtags", body)  # dòng chỉ có hashtag
        else:
            put(section, "caption", body)  # chữ tự do (dưới tiêu đề nền tảng nếu có)
    return out


def _cut(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _join(*parts: str | None) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def _content(info: dict, platform: str, project_title: str, part: int | None) -> tuple[str, str]:
    """(tiêu đề, chú thích) đã cắt theo giới hạn nền tảng."""
    mine, gen = info.get(platform, {}), info.get("general", {})
    base = (mine.get("title") or info.get("youtube", {}).get("title") or gen.get("title")
            or project_title or "Truyện").strip()
    caption = mine.get("caption") or gen.get("caption") or ""
    tags = mine.get("hashtags") or gen.get("hashtags") or ""
    suffix = f" - Phần {part}" if part is not None else ""
    if platform == "youtube":
        title = _cut(base, YT_TITLE_MAX - len(suffix)) + suffix
        return title, _cut(_join(caption, tags), YT_DESC_MAX)
    title = _cut(base + suffix, 255)
    limit = {"tiktok": TIKTOK_CAPTION_MAX, "instagram": IG_CAPTION_MAX}.get(platform, FB_DESC_MAX)
    return title, _cut(_join(title, caption, tags), limit)


# ------------------------------------------------------------------ tạo bài
def _part_files(video_dir: Path) -> list[tuple[int, Path]]:
    out = []
    for f in video_dir.glob("phan_*.mp4"):
        m = re.fullmatch(r"phan_(\d+)\.mp4", f.name)
        if m and f.is_file():
            out.append((int(m.group(1)), f))
    return sorted(out)


def _default_duration(path: Path) -> float:
    from ..plugins.video.render import probe_duration  # nhập muộn: chỉ cần khi có FB/IG
    return probe_duration(path)


def _targets(platform: str, long: Path | None, parts: list[tuple[int, Path]],
             duration: Callable[[Path], float], log,
             skip: set[str]) -> list[tuple[str, str, int | None, str | None]]:
    """[(tệp tương đối, kind, số phần, lỗi vĩnh viễn hoặc None)] theo thứ tự đăng,
    bỏ các tệp trong `skip` (đã có bài)."""
    out: list[tuple[str, str, int | None, str | None]] = []
    if platform == "youtube" and long is not None and LONG_FILE not in skip:
        out.append((LONG_FILE, "video", None, None))
    limits = PLATFORMS.get(platform, {})
    for n, f in parts:
        rel = f"video/{f.name}"
        if rel in skip:
            continue
        if platform in ("youtube", "tiktok"):
            out.append((rel, "short", n, None))
            continue
        try:
            dur = float(duration(f))
        except Exception as exc:  # noqa: BLE001 - không đọc được thời lượng
            dur = None
            log("post", f"Không đọc được thời lượng {f.name}: {exc}")
        if platform == "facebook":
            # không rõ thời lượng → đăng video thường (Trang nhận mọi độ dài)
            too_long = dur is None or dur > float(limits.get("fb_reels_max_seconds", 90))
            out.append((rel, "page_video" if too_long else "reel", n, None))
        elif platform == "instagram":
            mx = float(limits.get("ig_reels_max_seconds", 900))
            err = None
            if dur is not None and dur > mx:
                err = (f"Video {f.name} dài {dur:.0f} giây, quá giới hạn Reels Instagram "
                       f"({mx:.0f} giây) — không đăng được lên Instagram.")
            out.append((rel, "reel", n, err))
    return out


def _logger(store: Store):
    def log(kind: str, message: str, pid: int | None = None, toast: bool = False) -> None:
        notify.log(store, kind, message, pid=pid, toast=toast)
    return log


def enqueue_project(pid: int, account_ids: list[int], store: Store, now: float,
                    spacing_hours: float, duration: Callable[[Path], float] | None = None,
                    log=None) -> list[int]:
    """Tạo bài đăng cho các tài khoản. Bản dài (YouTube) đăng ngay; các phần cách nhau
    `spacing_hours` theo thứ tự Phần 1, 2, …, tính tiếp sau bài đang chờ cuối cùng của
    tài khoản đó (nếu có). Bài (dự án, tài khoản, tệp) đã có thì bỏ qua. Trả id các dòng mới."""
    log = log or _logger(store)
    duration = cache(duration or _default_duration)  # cùng tệp, nhiều tài khoản Meta
    p = store.get_project(pid)
    folder = Path(p.folder) if p.folder else None
    if folder is None or not (folder / "video").is_dir():
        return []
    video = folder / "video"
    long = video / "ban_dai.mp4"
    long = long if long.is_file() else None
    parts = _part_files(video)
    try:
        info = parse_dang_bai((folder / "dang_bai.md").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        info = parse_dang_bai("")
    step = max(0.0, float(spacing_hours)) * 3600.0
    created: list[int] = []
    for aid in account_ids:
        a = _acc.get_account(store, aid)
        if a is None:
            continue
        existing = {r["file"] for r in store._conn.execute(
            "SELECT file FROM posts WHERE project_id=? AND account_id=?", (pid, a.id))}
        targets = _targets(a.platform, long, parts, duration, log, existing)
        if not targets:
            continue
        last = store._conn.execute(
            "SELECT MAX(scheduled_at) FROM posts WHERE account_id=? AND status='cho'",
            (a.id,)).fetchone()[0]
        slot = now if last is None else max(now, float(last) + step)
        with store._conn:
            for rel, kind, part, err in targets:
                title, caption = _content(info, a.platform, p.title or p.request, part)
                cur = store._conn.execute(
                    "INSERT OR IGNORE INTO posts (project_id, account_id, platform, kind, file,"
                    " title, caption, scheduled_at, status, attempts, error, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,0,?,?)",
                    (pid, a.id, a.platform, kind, rel, title, caption, slot,
                     "loi" if err else "cho", err, now))
                if cur.rowcount:
                    created.append(int(cur.lastrowid))
                    if not err:
                        slot += step
        for rel, _k, _n, err in targets:
            if err:
                log("error", f"{oauth.NAMES.get(a.platform, a.platform)} \"{a.name}\": {err}",
                    pid, toast=True)
    if created:
        log("post", f"Đã xếp {len(created)} bài đăng vào hàng chờ", pid)
    return created


def install_auto_post(engine, store: Store) -> None:
    """Gắn hook: dự án xong → xếp hàng cho các tài khoản bật tự đăng — kể cả tài khoản đang
    cần đăng nhập lại (bài giữ `cho`, due_posts bỏ qua tới khi đăng nhập lại; respace_overdue
    giãn cách lại nên không dồn một lúc)."""

    def hook(pid: int) -> None:
        ids = [a.id for a in _acc.list_accounts(store) if a.auto_post]
        if ids:
            enqueue_project(pid, ids, store, engine.clock().timestamp(), spacing_hours(store))

    engine.on_project_done = hook


# ------------------------------------------------------------------ đến hạn & giãn cách
def due_posts(store: Store, now: float, spacing: float | None = None) -> list[Post]:
    """Tối đa một bài / tài khoản đang ổn: bài `cho` sớm nhất (scheduled_at, id) của tài khoản,
    và chỉ khi chính bài đó đến hạn. Bài sớm nhất đang chờ thử lại thì tài khoản đó chờ theo
    (Phần sau không được đăng trước Phần trước). Ngoài giờ hẹn, bài chỉ đến hạn khi đã cách
    lần đăng THẬT gần nhất của tài khoản (`posted_at`) ít nhất `spacing` giờ (mặc định: cài đặt
    khoang_cach_dang_gio) — bài trước đăng trễ thì bài sau cũng lùi theo, không dồn."""
    step = max(0.0, float(spacing_hours(store) if spacing is None else spacing)) * 3600.0
    last = {r[0]: float(r[1]) for r in store._conn.execute(
        "SELECT account_id, MAX(posted_at) FROM posts WHERE posted_at IS NOT NULL"
        " GROUP BY account_id")}
    rows = store._conn.execute(
        "SELECT p.* FROM posts p JOIN accounts a ON a.id = p.account_id"
        " WHERE p.status='cho' AND a.status='ok'"
        " ORDER BY p.scheduled_at, p.id").fetchall()
    seen: set[int] = set()
    out = []
    for r in rows:
        if r["account_id"] in seen:
            continue
        seen.add(r["account_id"])
        prev = last.get(r["account_id"])
        if (r["scheduled_at"] <= now and (r["next_try_at"] is None or r["next_try_at"] <= now)
                and (prev is None or now >= prev + step)):
            out.append(_post(r))
    return out


def respace_overdue(store: Store, now: float, spacing_hours: float) -> None:
    """Máy tắt lâu: với mỗi tài khoản có từ 2 bài trễ trở lên, bài trễ đầu tiên đăng ngay,
    các bài sau dời lại cách nhau `spacing_hours` tính từ bây giờ (các bài tương lai bị chồng
    cũng được đẩy lùi). Chạy lại không dời thêm."""
    step = max(0.0, float(spacing_hours)) * 3600.0
    accounts = [r[0] for r in store._conn.execute(
        "SELECT account_id FROM posts WHERE status='cho' AND scheduled_at < ?"
        " GROUP BY account_id HAVING COUNT(*) >= 2", (now,))]
    with store._conn:
        for aid in accounts:
            rows = store._conn.execute(
                "SELECT id, scheduled_at FROM posts WHERE status='cho' AND account_id=?"
                " ORDER BY scheduled_at, id", (aid,)).fetchall()
            prev = now  # bài đầu tiên: đến hạn ngay (giữ nguyên giờ cũ)
            for r in rows[1:]:
                new = max(float(r["scheduled_at"]), prev + step)
                if new != r["scheduled_at"]:
                    store._conn.execute("UPDATE posts SET scheduled_at=? WHERE id=?",
                                        (new, r["id"]))
                prev = new


def recover_interrupted(store: Store) -> int:
    """Khởi động lại: bài còn `dang_tai` không tự tải lại (tránh đăng trùng) → `loi`."""
    with store._conn:
        cur = store._conn.execute(
            "UPDATE posts SET status='loi', error=?, next_try_at=NULL WHERE status='dang_tai'",
            (RECOVER_MESSAGE,))
    if cur.rowcount:
        notify.log(store, "error", f"{cur.rowcount} bài đăng bị ngắt giữa chừng. "
                   + RECOVER_MESSAGE + ".", toast=True)
    return cur.rowcount


# ------------------------------------------------------------------ xử lý
def uploader_settings(store: Store) -> dict:
    s: dict = dict(store.all_settings())
    s.setdefault("da_kiem_duyet_youtube", "0")
    s.setdefault("da_kiem_duyet_tiktok", "0")
    s["fb_reels_max_seconds"] = PLATFORMS["facebook"]["fb_reels_max_seconds"]
    s["ig_reels_max_seconds"] = PLATFORMS["instagram"]["ig_reels_max_seconds"]
    return s


def _set(store: Store, post_id: int, where_status: str, **vals) -> bool:
    sets = ", ".join(f"{k}=?" for k in vals)
    with store._conn:
        cur = store._conn.execute(f"UPDATE posts SET {sets} WHERE id=? AND status=?",
                                  (*vals.values(), post_id, where_status))
    return cur.rowcount > 0


def _label(post: Post, account: _acc.Account) -> str:
    name = oauth.NAMES.get(post.platform, post.platform)
    return f"{name} \"{account.name}\" — {Path(post.file).name}"


def process_due(store: Store, secrets: SecretsStore, uploaders: dict[str, Uploader],
                now: float, log=None) -> None:
    """Đăng các bài đến hạn (mỗi tài khoản tối đa một bài mỗi lượt)."""
    log = log or _logger(store)
    settings = uploader_settings(store)
    for post in due_posts(store, now):
        try:
            _process_one(store, secrets, uploaders, post, settings, now, log)
        except Exception as exc:  # noqa: BLE001 - một bài hỏng không chặn các bài khác
            try:
                # không rõ đã đăng chưa: không tự đăng lại (tránh trùng), chủ dự án kiểm tra
                if _set(store, post.id, "dang_tai", status="loi", error=RECOVER_MESSAGE,
                        next_try_at=None):
                    log("error", f"Đăng lỗi bất ngờ ({type(exc).__name__}: {exc}"[:300]
                        + f"). {RECOVER_MESSAGE}.", post.project_id, toast=True)
                else:
                    log("error", f"Lỗi khi xử lý bài #{post.id}: {type(exc).__name__}: {exc}"
                        [:300], post.project_id)
            except Exception:  # noqa: BLE001 - CSDL bận: để lần khởi động sau khôi phục
                pass


def _process_one(store: Store, secrets: SecretsStore, uploaders: dict[str, Uploader],
                 post: Post, settings: dict, now: float, log) -> None:
    upload = uploaders.get(post.platform)
    if upload is None:
        if post.platform not in _NO_UPLOADER_LOGGED:
            _NO_UPLOADER_LOGGED.add(post.platform)
            log("post", f"Chưa có bộ tải lên cho {oauth.NAMES.get(post.platform, post.platform)}")
        return
    account = _acc.get_account(store, post.account_id)
    if account is None or account.status != "ok":
        return
    try:
        folder = store.get_project(post.project_id).folder
    except KeyError:
        folder = None
    path = Path(folder) / post.file if folder else None
    if path is None or not path.is_file():
        msg = f"Không tìm thấy tệp video {Path(post.file).name} của dự án #{post.project_id}"
        if _set(store, post.id, "cho", status="loi", error=msg, next_try_at=None):
            log("error", f"Đăng lỗi ({_label(post, account)}): {msg}", post.project_id,
                toast=True)
        return
    if not _set(store, post.id, "cho", status="dang_tai"):
        return  # vừa bị hủy / đổi trạng thái
    try:
        token = oauth.access_token(account.id, store, secrets)
    except PlatformError as exc:
        _failed(store, post, account, exc.message, exc.permanent, now, log,
                retry_after=getattr(exc, "retry_after", None))
        return
    except Exception as exc:  # noqa: BLE001 - chưa gửi gì lên nền tảng: tạm thời, thử lại
        _failed(store, post, account, f"{type(exc).__name__}: {exc}"[:300], False, now, log)
        return
    try:
        res = upload(post, account, token, path, settings)
    except PlatformError as exc:  # bộ tải lên tự phân loại (RECOVER sau điểm cam kết)
        _failed(store, post, account, exc.message, exc.permanent, now, log,
                retry_after=getattr(exc, "retry_after", None))
        return
    # Lỗi khác (không phải PlatformError) từ bộ tải lên, và mọi lỗi từ đây: nền tảng có thể đã
    # nhận video → process_due chuyển sang `loi` với RECOVER_MESSAGE (không tự đăng lại).
    if getattr(res, "remote_id", None) is None:
        raise TypeError("bộ tải lên không trả kết quả hợp lệ")
    _set(store, post.id, "dang_tai", status="da_dang", remote_id=str(res.remote_id),
         url=getattr(res, "url", None), error=None, next_try_at=None, posted_at=now)
    log("post", f"Đã đăng {_label(post, account)}" + (f": {res.url}" if res.url else ""),
        post.project_id)


def _failed(store: Store, post: Post, account: _acc.Account, message: str, permanent: bool,
            now: float, log, retry_after: float | None = None) -> None:
    label = _label(post, account)
    if permanent:  # trước nhánh đăng nhập lại: lỗi RECOVER không bao giờ quay về `cho`
        _set(store, post.id, "dang_tai", status="loi", error=message, next_try_at=None)
        log("error", f"Đăng lỗi ({label}): {message}", post.project_id, toast=True)
        return
    cur = _acc.get_account(store, account.id)
    if cur is not None and cur.status != "ok":
        # cần đăng nhập lại: giữ nguyên chờ, không tốn lượt (oauth đã báo một lần)
        _set(store, post.id, "dang_tai", status="cho", error=message)
        return
    if retry_after is not None and retry_after > 0:
        # hết hạn mức đăng trong ngày: hẹn lại, không tính lượt thử
        _set(store, post.id, "dang_tai", status="cho", error=message,
             next_try_at=now + float(retry_after))
        log("post", f"Chưa đăng ({label}): {message}", post.project_id)
        return
    attempts = post.attempts + 1
    if attempts > MAX_RETRIES:
        _set(store, post.id, "dang_tai", status="loi", error=message, next_try_at=None,
             attempts=attempts)
        log("error", f"Đăng lỗi sau {MAX_RETRIES} lần thử lại ({label}): {message}",
            post.project_id, toast=True)
        return
    delay = BACKOFF[attempts - 1]
    _set(store, post.id, "dang_tai", status="cho", error=message, attempts=attempts,
         next_try_at=now + delay)
    log("post", f"Đăng chưa được ({label}): {message} — thử lại sau {int(delay // 60)} phút",
        post.project_id)
