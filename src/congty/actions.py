"""Hành động của chủ công ty (nút trên bảng điều khiển). Không bao giờ tự chạy engine:
chỉ đổi trạng thái rồi đánh thức vòng phục vụ (`wake`), nơi duy nhất tiến hành dự án."""
from __future__ import annotations

import math
import threading
from pathlib import Path

from .engine import MODES, Engine
from .engine_parts import parse_briefs, parse_ideas, read_parts
from .office import current_step
from .posting import accounts as _acc
from .posting import outbox as _outbox
from .posting.oauth import redirect_uri as _redirect_uri
from .secrets_store import SecretsStore
from .util import now as _now
from .scheduler import plan_settings, schedule_enabled as _schedule_enabled, set_plan
from .snapshot import DEFAULT_MODE, project_dict, settings_dict
from .store import Project, Store


class ActionError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _in_range(value: float, lo: float, hi: float, message: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ActionError(message, 400) from None
    if not math.isfinite(v) or not lo <= v <= hi:
        raise ActionError(message, 400)
    return v


def _num(v: float) -> str:
    """Số lưu thành chuỗi gọn, không mất chữ số: -18.0 → "-18", 4.5 → "4.5"."""
    return str(int(v)) if v.is_integer() else repr(v)


APP_PLATFORMS = ("youtube", "tiktok", "meta")
REDIRECT_PLATFORMS = ("youtube", "tiktok", "facebook", "instagram")
KIEM_DUYET_PLATFORMS = ("youtube", "tiktok")


def mask_id(value: str) -> str:
    """Che mã khách hàng: 4 ký tự đầu + … + 4 ký tự cuối; quá ngắn thì chỉ ••••."""
    if len(value) < 10:
        return "••••"
    return f"{value[:4]}…{value[-4:]}"


class Actions:
    def __init__(self, engine: Engine, store: Store, wake: threading.Event | None = None,
                 lock: threading.Lock | None = None, secrets: SecretsStore | None = None,
                 port: int = 8765):
        self.engine = engine
        self.store = store
        self.wake = wake
        self._secrets = secrets
        self.port = port
        # hai lần bấm liền nhau không chạy chồng (máy chủ web dùng chung một khóa cho mọi request)
        self._lock = lock if lock is not None else threading.Lock()

    def _wake(self) -> None:
        if self.wake is not None:
            self.wake.set()

    def _project(self, pid: int) -> Project:
        try:
            p = self.store.get_project(pid)
        except KeyError:
            raise ActionError(f"Không tìm thấy dự án #{pid}", 404) from None
        if p.company_id != self.engine.company.id:
            raise ActionError(f"Không tìm thấy dự án #{pid}", 404)
        return p

    @staticmethod
    def _check_mode(mode: str) -> str:
        if mode not in MODES:
            raise ActionError(f"Chế độ không hợp lệ: {mode} (chọn step, final hoặc auto)", 400)
        return mode

    def giao(self, request: str, mode: str | None) -> dict:
        request = (request or "").strip()
        if not request:
            raise ActionError("Yêu cầu không được để trống", 400)
        with self._lock:
            if mode is None:
                mode = self.store.get_setting("default_mode") or DEFAULT_MODE
            self._check_mode(mode)
            pid = self.engine.start(request, mode)
        self._wake()
        return {"pid": pid}

    def giao_lo(self, text: str, mode: str | None) -> dict:
        try:
            requests, skipped = parse_briefs(text)
        except ValueError as exc:
            raise ActionError(str(exc)) from None
        with self._lock:
            ids = self.engine.start_many(requests, self._check_mode("final" if mode is None else mode))
        self._wake()
        return {"pids": ids, "skipped": skipped}

    def duyet(self, pid: int, choice: int | None = None, feedback: str | None = None) -> dict:
        with self._lock:
            p = self._project(pid)
            if p.status != "awaiting_approval":
                raise ActionError(f"Dự án #{pid} không ở trạng thái chờ duyệt", 409)
            try:
                self.engine.approve(pid, choice, feedback or None)
            except ValueError as exc:
                raise ActionError(str(exc), 400) from None
        self._wake()
        return {"ok": True}

    def dung_lai(self, pid: int, name: str, voice: str | None = None, rate: str | None = None,
                 mute_music: bool = False) -> dict:
        with self._lock:
            p = self._project(pid)
            if p.status != "awaiting_approval":
                raise ActionError("Dự án không chờ duyệt video", 409)
            try:
                self.engine.rerender(pid, name, voice, rate, mute_music)
            except ValueError as exc:
                raise ActionError(str(exc)) from None
        self._wake()
        return {"ok": True}

    def bo(self, pid: int) -> dict:
        with self._lock:
            p = self._project(pid)
            if p.status in ("done", "dropped"):
                raise ActionError(f"Dự án #{pid} đã kết thúc ({p.status}), không bỏ được", 409)
            self.engine.reject(pid)
        self._wake()
        return {"ok": True}

    def thu_lai(self, pid: int) -> dict:
        with self._lock:
            p = self._project(pid)
            if p.status != "error":
                raise ActionError(f"Dự án #{pid} không bị lỗi, chỉ thử lại được dự án lỗi", 409)
            try:
                self.engine.retry(pid)
            except ValueError as exc:
                raise ActionError(str(exc), 409) from None
        self._wake()
        return {"ok": True}

    def lich(self) -> dict:
        return plan_settings(self.engine.company, self.store)

    def luu_lich(self, times: str = "", quiet: str = "", request: str = "",
                 review: bool = True, reset: bool = False) -> dict:
        with self._lock:
            if reset:
                self.store.set_production_plan(None)
            else:
                try:
                    set_plan(self.engine.company, self.store, times, quiet, request, review)
                except ValueError as exc:
                    raise ActionError(str(exc)) from None
            result = self.lich()
        self._wake()
        return result

    def cai_dat(self, default_mode: str | None = None,
                schedule_enabled: bool | None = None,
                music_enabled: bool | None = None,
                music_volume_db: float | None = None,
                khoang_cach_dang_gio: float | None = None) -> dict:
        # kiểm tra hết trước khi lưu: một giá trị sai thì không lưu gì cả
        if default_mode is not None:
            self._check_mode(default_mode)
        if music_volume_db is not None:
            music_volume_db = _in_range(music_volume_db, -40.0, 0.0,
                                        "Âm lượng nhạc phải từ -40 đến 0 dB")
        if khoang_cach_dang_gio is not None:
            khoang_cach_dang_gio = _in_range(khoang_cach_dang_gio, 0.0, 48.0,
                                             "Khoảng cách đăng phải từ 0 đến 48 giờ")
        with self._lock:
            if default_mode is not None:
                self.store.set_setting("default_mode", default_mode)
            if schedule_enabled is not None:
                if schedule_enabled and not _schedule_enabled(self.engine.company, self.store):
                    # mốc nền: bật lịch không chạy bù các giờ đã qua trong ngày
                    self.store.add_event("schedule", "Bật lịch")
                self.store.set_setting("schedule_enabled", "1" if schedule_enabled else "0")
            if music_enabled is not None:
                self.store.set_setting("music_enabled", "1" if music_enabled else "0")
            if music_volume_db is not None:
                self.store.set_setting("music_volume_db", _num(music_volume_db))
            if khoang_cach_dang_gio is not None:
                self.store.set_setting("khoang_cach_dang_gio", _num(khoang_cach_dang_gio))
        self._wake()
        return settings_dict(self.engine.company, self.store)

    def chi_tiet(self, pid: int) -> dict:
        p = self._project(pid)
        folder = Path(p.folder) if p.folder else None
        files: list[str] = []
        videos: list[str] = []
        ideas: list[str] = []
        parts: list[str] = []
        story = dang_bai = None
        if folder is not None and folder.is_dir():
            try:
                files = sorted(f.relative_to(folder).as_posix()
                               for f in folder.rglob("*") if f.is_file()
                               and not any(part.startswith(("_tam", "_dung_", "_tien_do.", "_giong"))
                                           for part in f.relative_to(folder).parts))
            except OSError:
                files = []
            videos = [f for f in files if f.lower().endswith(".mp4")]
            ideas = parse_ideas(_read(folder / "y_tuong.md") or "")
            story = _read(folder / "truyen.md")
            dang_bai = _read(folder / "dang_bai.md")
            try:
                parts = read_parts(folder)
            except (OSError, UnicodeDecodeError):
                parts = []
        stage = current_step(self.engine, pid) if p.status not in ("done", "dropped") else None
        return {"project": project_dict(self.engine, p, stage), "files": files, "ideas": ideas,
                "story": story, "parts": parts, "dang_bai": dang_bai, "videos": videos}

    # ------------------------------------------------------------ tài khoản & ứng dụng
    @property
    def secrets(self) -> SecretsStore:
        if self._secrets is None:
            try:
                self._secrets = SecretsStore()
            except ValueError as exc:
                raise ActionError(str(exc), 500) from None
        return self._secrets

    def _account(self, account_id: int):
        a = _acc.get_account(self.store, account_id)
        if a is None:
            raise ActionError(f"Không tìm thấy tài khoản #{account_id}", 404)
        return a

    def tai_khoan(self) -> dict:
        """Chỉ trả mã ứng dụng đã che và tên tài khoản; không bao giờ trả khóa bí mật hay token."""
        apps = {}
        for pf in APP_PLATFORMS:
            cred = self.secrets.get(f"app:{pf}") or {}
            cid = cred.get("client_id")
            ok = bool(cid) and bool(cred.get("client_secret"))
            apps[pf] = {"configured": ok, "client_id_masked": mask_id(cid) if ok else ""}
        t = _now()
        accounts = []
        for a in _acc.list_accounts(self.store):
            days = None
            if a.token_expires_at is not None:
                days = math.floor((a.token_expires_at - t) / 86400)
            accounts.append({"id": a.id, "platform": a.platform, "name": a.name,
                             "auto_post": a.auto_post, "status": a.status,
                             "expires_in_days": days})
        return {"apps": apps, "accounts": accounts,
                "redirect_uris": {p: _redirect_uri(self.port, p) for p in REDIRECT_PLATFORMS},
                "da_kiem_duyet": {p: self.store.get_setting(f"da_kiem_duyet_{p}") == "1"
                                  for p in KIEM_DUYET_PLATFORMS}}

    def luu_ung_dung(self, platform: str, client_id: str, client_secret: str) -> dict:
        if platform not in APP_PLATFORMS:
            raise ActionError(f"Nền tảng không hợp lệ: {platform} (chọn youtube, tiktok hoặc meta)", 400)
        client_id = (client_id or "").strip()
        client_secret = (client_secret or "").strip()
        if not client_id or not client_secret:
            raise ActionError("Cần nhập cả mã ứng dụng và khóa bí mật", 400)
        with self._lock:
            self.secrets.set(f"app:{platform}", {"client_id": client_id,
                                                  "client_secret": client_secret})
        return self.tai_khoan()

    def go_tai_khoan(self, account_id: int) -> dict:
        with self._lock:
            self._account(account_id)
            _acc.delete_account(self.store, account_id)
            self.secrets.delete(_acc.token_key(account_id))
        return self.tai_khoan()

    def tu_dong(self, account_id: int, value: bool) -> dict:
        with self._lock:
            self._account(account_id)
            _acc.set_auto_post(self.store, account_id, bool(value))
        return self.tai_khoan()

    def kiem_duyet(self, platform: str, value: bool) -> dict:
        if platform not in KIEM_DUYET_PLATFORMS:
            raise ActionError(f"Nền tảng không hợp lệ: {platform} (chọn youtube hoặc tiktok)", 400)
        with self._lock:
            self.store.set_setting(f"da_kiem_duyet_{platform}", "1" if value else "0")
        return self.tai_khoan()

    # ------------------------------------------------------------ đăng bài
    def _posts(self, status: str | None = None, pid: int | None = None,
               post_id: int | None = None) -> list[dict]:
        """Lấy tên tài khoản, tiêu đề và bài đăng trong cùng một truy vấn."""
        sql = """
            SELECT b.id, b.project_id, COALESCE(NULLIF(p.title, ''), p.request) AS project_title,
                   b.account_id, a.name AS account_name, b.platform, b.kind, b.file, b.title,
                   b.caption, b.scheduled_at, b.status, b.attempts, b.next_try_at, b.url,
                   b.error, b.created_at, b.posted_at
              FROM posts b
              JOIN projects p ON p.id=b.project_id
              LEFT JOIN accounts a ON a.id=b.account_id
             WHERE p.company_id=?"""
        params: list[str | int] = [self.engine.company.id]
        for column, value in (("status", status), ("project_id", pid), ("id", post_id)):
            if value is not None:
                sql += f" AND b.{column}=?"
                params.append(value)
        rows = self.store._conn.execute(sql + " ORDER BY b.scheduled_at, b.id", params)
        return [dict(row) for row in rows]

    def _bai(self, post_id: int) -> dict:
        rows = self._posts(post_id=post_id)
        if not rows:
            raise ActionError(f"Không tìm thấy bài đăng #{post_id}", 404)
        return rows[0]

    def dang(self, pid: int, account_ids: list[int]) -> dict:
        if not account_ids:
            raise ActionError("Chưa chọn tài khoản nào để đăng", 400)
        with self._lock:
            p = self._project(pid)
            if p.status != "done":
                raise ActionError(f"Dự án #{pid} chưa xong, chưa đăng được", 409)
            for aid in account_ids:
                self._account(aid)
            if not p.folder or not (Path(p.folder) / "video").is_dir():
                raise ActionError(f"Dự án #{pid} chưa có video", 409)
            ids = _outbox.enqueue_project(pid, list(dict.fromkeys(account_ids)), self.store,
                                          self.engine.clock().timestamp(),
                                          _outbox.spacing_hours(self.store))
            posts = self._posts(pid=pid)
        self._wake()
        return {"ids": ids, "posts": posts}

    def bai_dang(self, status: str | None = None, pid: int | None = None) -> dict:
        if status is not None and status not in _outbox.STATUSES:
            raise ActionError(f"Trạng thái không hợp lệ: {status} "
                              f"(chọn {', '.join(_outbox.STATUSES)})", 400)
        return {"posts": self._posts(status, pid)}

    def thu_lai_bai(self, post_id: int) -> dict:
        """Bài lỗi (Thử lại: đến hạn ngay) hoặc đã hủy (Đăng lại: giữ giờ hẹn cũ, trễ thì đăng
        ở lượt tới) → chờ, đếm lại từ đầu, dùng lại chính dòng đó; vẫn theo giãn cách."""
        with self._lock:
            p = self._bai(post_id)
            if p["status"] not in ("loi", "huy"):
                raise ActionError(f"Bài #{post_id} không bị lỗi hay bị hủy, không thử lại được",
                                  409)
            now = self.engine.clock().timestamp()
            with self.store._conn:
                cur = self.store._conn.execute(
                    "UPDATE posts SET status='cho', attempts=0, next_try_at=NULL, error=NULL,"
                    # bài hủy giữ giờ hẹn (Phần sau không vượt lên trước Phần trước)
                    " scheduled_at=CASE WHEN status='loi' THEN MIN(scheduled_at, ?)"
                    " ELSE scheduled_at END WHERE id=? AND status IN ('loi','huy')",
                    (now, post_id))
            if not cur.rowcount:
                raise ActionError(f"Bài #{post_id} vừa đổi trạng thái, thử lại sau", 409)
            out = self._bai(post_id)
        self._wake()
        return {"post": out}

    def danh_dau_da_dang(self, post_id: int, url: str | None = None) -> dict:
        url = (url or "").strip() or None
        if url is not None and (not url.lower().startswith(("https://", "http://"))
                                or len(url) > 2000):
            raise ActionError("Đường dẫn bài đăng phải bắt đầu bằng https:// hoặc http://", 400)
        with self._lock:
            p = self._bai(post_id)
            if p["status"] not in ("cho", "loi", "huy"):
                raise ActionError(f"Bài #{post_id} đang tải hoặc đã đăng, không đánh dấu được",
                                  409)
            now = self.engine.clock().timestamp()
            with self.store._conn:
                cur = self.store._conn.execute(
                    "UPDATE posts SET status='da_dang', url=COALESCE(?, url), error=NULL,"
                    " next_try_at=NULL, posted_at=? WHERE id=? AND status IN ('cho','loi','huy')",
                    (url, now, post_id))
            if not cur.rowcount:
                raise ActionError(f"Bài #{post_id} vừa đổi trạng thái, thử lại sau", 409)
            return {"post": self._bai(post_id)}

    def huy_bai(self, post_id: int) -> dict:
        """Hủy mềm: giữ dòng với trạng thái `huy` (khóa duy nhất dự án/tài khoản/tệp vẫn còn),
        nên Đăng lại dự án hay tự đăng không xếp lại bài này. Đăng lại: thu_lai_bai."""
        with self._lock:
            p = self._bai(post_id)
            if p["status"] == "huy":
                raise ActionError(f"Bài #{post_id} đã hủy rồi", 409)
            if p["status"] not in ("cho", "loi"):
                raise ActionError(f"Bài #{post_id} đang tải hoặc đã đăng, không hủy được", 409)
            with self.store._conn:
                cur = self.store._conn.execute(
                    "UPDATE posts SET status='huy', next_try_at=NULL"
                    " WHERE id=? AND status IN ('cho','loi')", (post_id,))
            if not cur.rowcount:
                raise ActionError(f"Bài #{post_id} vừa đổi trạng thái, thử lại sau", 409)
            return {"post": self._bai(post_id)}
