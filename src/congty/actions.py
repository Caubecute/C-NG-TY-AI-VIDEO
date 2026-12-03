"""Hành động của chủ công ty (nút trên bảng điều khiển). Không bao giờ tự chạy engine:
chỉ đổi trạng thái rồi đánh thức vòng phục vụ (`wake`), nơi duy nhất tiến hành dự án."""
from __future__ import annotations

import threading
from pathlib import Path

from .engine import MODES, Engine
from .engine_parts import parse_ideas, read_parts
from .scheduler import schedule_enabled as _schedule_enabled
from .snapshot import project_dict
from .store import Project, Store

DEFAULT_MODE = "step"


class ActionError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


class Actions:
    def __init__(self, engine: Engine, store: Store, wake: threading.Event | None = None,
                 lock: threading.Lock | None = None):
        self.engine = engine
        self.store = store
        self.wake = wake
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

    def cai_dat(self, default_mode: str | None = None,
                schedule_enabled: bool | None = None) -> dict:
        with self._lock:
            if default_mode is not None:
                self._check_mode(default_mode)
                self.store.set_setting("default_mode", default_mode)
            if schedule_enabled is not None:
                if schedule_enabled and not _schedule_enabled(self.engine.company, self.store):
                    # mốc nền: bật lịch không chạy bù các giờ đã qua trong ngày
                    self.store.add_event("schedule", "Bật lịch")
                self.store.set_setting("schedule_enabled", "1" if schedule_enabled else "0")
        self._wake()
        return {"default_mode": self.store.get_setting("default_mode") or DEFAULT_MODE,
                "schedule_enabled": _schedule_enabled(self.engine.company, self.store)}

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
                               for f in folder.rglob("*") if f.is_file())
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
        return {"project": project_dict(self.engine, p), "files": files, "ideas": ideas,
                "story": story, "parts": parts, "dang_bai": dang_bai, "videos": videos}
