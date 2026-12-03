"""Phần dùng chung của các bộ tải lên: đọc tệp theo lát (không nạp cả tệp vào bộ nhớ),
gửi thân dạng luồng, phân loại lỗi, chờ xử lý (poll) có hạn giờ.

Điểm cam kết: sau bước mà nền tảng có thể đã đăng bài (khúc cuối, finish, media_publish…),
lỗi tạm thời không được để hàng chờ tải lại (sẽ đăng trùng) → `committed()` đổi thành lỗi
vĩnh viễn mang RECOVER_MESSAGE để chủ dự án tự kiểm tra.

`open_file`, `sleep`, `monotonic`, `video_duration` là thuộc tính mô-đun để test thay được."""
from __future__ import annotations

import json
import re
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from ..http import PlatformError, _error_from_body, is_permanent, put_bytes

CHUNK = 8 * 1024 * 1024  # 8 MiB — bội số của 256 KiB (YouTube), trong 5–64 MB (TikTok)
VIDEO_TYPE = "video/mp4"
DEFAULT_POLL_TIMEOUT = 600.0  # 10 phút
DEFAULT_POLL_INTERVAL = 5.0
MIN_POLL_INTERVAL = 1.0  # test nhanh nhờ thay `sleep`, không nhờ hạ khoảng chờ
_MAX_MSG = 300

sleep = time.sleep
monotonic = time.monotonic


def open_file(path: Path):
    """Mở tệp video để đọc nhị phân (test thay để theo dõi cỡ mỗi lần đọc)."""
    return open(path, "rb")


def video_duration(path: Path) -> float | None:
    """Thời lượng (giây) qua ffprobe; không đọc được → None (bỏ qua kiểm tra)."""
    try:
        from ...plugins.video.render import probe_duration  # nhập muộn
        return float(probe_duration(Path(path)))
    except Exception:  # noqa: BLE001 - thiếu ffprobe / tệp lạ: để nền tảng tự kiểm
        return None


def recover_error(detail: str, status: int | None = None) -> PlatformError:
    from ..outbox import RECOVER_MESSAGE  # nhập muộn: outbox không phụ thuộc mô-đun này
    return PlatformError(f"{RECOVER_MESSAGE} ({detail})"[:600], True, status)


@contextmanager
def committed(strict: bool = False):
    """Bao bước sau điểm cam kết: lỗi tạm thời / lỗi bất ngờ → lỗi vĩnh viễn RECOVER.
    Mặc định (bao chính yêu cầu cam kết: khúc cuối, finish, media_publish) giữ nguyên lỗi
    vĩnh viễn và lỗi hết hạn mức ngày: đó là lời từ chối của nền tảng cho yêu cầu ấy, nên
    chưa đăng. `strict=True` (bao các lần HỎI trạng thái sau cam kết): MỌI lỗi → RECOVER,
    vì lỗi khi hỏi (kể cả 4xx) không cho biết bài đã lên hay chưa. Phán quyết của nền tảng
    (TikTok FAILED, Reels lỗi xử lý) được trả về như giá trị và xử lý ngoài khối này."""
    try:
        yield
    except PlatformError as exc:
        if not strict and (exc.permanent or exc.retry_after is not None):
            raise
        raise recover_error(exc.message, exc.status) from None
    except Exception as exc:  # noqa: BLE001
        raise recover_error(f"{type(exc).__name__}: {exc}"[:300]) from None


def file_size(path: Path) -> int:
    try:
        size = Path(path).stat().st_size
    except OSError as exc:
        raise PlatformError(f"Không đọc được tệp video {Path(path).name}: "
                            f"{exc.strerror or type(exc).__name__}", True, None) from None
    if size <= 0:
        raise PlatformError(f"Tệp video {Path(path).name} rỗng", True, None)
    return size


class FileSlice:
    """Đọc `length` byte từ `offset` của tệp đang mở; mỗi lần đọc tối đa CHUNK byte.
    http.client gửi thân có `.read()` theo từng khối nhỏ → không giữ cả khúc trong bộ nhớ."""

    def __init__(self, f, offset: int, length: int):
        self._f, self._pos, self._left = f, offset, length

    def read(self, n: int = -1) -> bytes:
        if self._left <= 0:
            return b""
        n = self._left if n is None or n < 0 else min(n, self._left)
        n = min(n, CHUNK)
        self._f.seek(self._pos)
        b = self._f.read(n)
        if not b:  # tệp bị cắt ngắn giữa chừng: dừng thay vì treo chờ đủ Content-Length
            raise PlatformError("Tệp video bị thay đổi trong lúc tải lên", False, None)
        self._pos += len(b)
        self._left -= len(b)
        return b


class Concat:
    """Nối nhiều phần (bytes hoặc vật có `.read`) thành một luồng đọc."""

    def __init__(self, parts: list):
        self._parts = [p if hasattr(p, "read") else _Bytes(p) for p in parts]

    def read(self, n: int = -1) -> bytes:
        while self._parts:
            b = self._parts[0].read(n)
            if b:
                return b
            self._parts.pop(0)
        return b""


class _Bytes:
    def __init__(self, b: bytes):
        self._b, self._i = b, 0

    def read(self, n: int = -1) -> bytes:
        end = len(self._b) if n is None or n < 0 else self._i + n
        out = self._b[self._i:end]
        self._i += len(out)
        return out


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def same_origin(url: str, base: str) -> bool:
    a, b = urlsplit(url), urlsplit(base)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower()) and a.scheme in (
        "http", "https")


def error_from(status: int, body: bytes) -> PlatformError:
    """Lỗi từ phản hồi thô. Hiểu thêm `debug_info` của rupload (Meta): `retriable`."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        data = None
    dbg = data.get("debug_info") if isinstance(data, dict) else None
    if isinstance(dbg, dict):
        msg = str(dbg.get("message") or dbg.get("type") or "không có mô tả").strip()[:_MAX_MSG]
        retriable = dbg.get("retriable")
        permanent = (not retriable) if isinstance(retriable, bool) else is_permanent(status)
        return PlatformError(f"{msg} (HTTP {status})", permanent, status)
    return _error_from_body(body, status)


def parse_json(body: bytes, status: int) -> dict:
    if not body.strip():
        return {}
    try:
        out = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PlatformError(f"Nền tảng trả về dữ liệu không đọc được (HTTP {status})",
                            False, status) from None
    return out if isinstance(out, dict) else {"data": out}


def send_stream(url: str, body, length: int, headers: dict, *,
                method: str = "POST") -> tuple[int, dict, dict]:
    """Gửi thân dạng luồng (Content-Length cố định). 2xx → (mã, header, JSON); khác → lỗi."""
    h = {"Content-Type": "application/octet-stream", **headers, "Content-Length": str(length)}
    status, hdrs, raw = put_bytes(url, body, h, method=method)
    if 200 <= status < 300:
        return status, hdrs, parse_json(raw, status)
    raise error_from(status, raw)


def poll_limits(settings: dict) -> tuple[float, float]:
    def num(key: str, default: float) -> float:
        try:
            v = float(settings.get(key, default))
        except (TypeError, ValueError):
            return default
        return v if v >= 0 else default
    return (num("upload_poll_timeout_seconds", DEFAULT_POLL_TIMEOUT),
            max(MIN_POLL_INTERVAL, num("upload_poll_interval_seconds", DEFAULT_POLL_INTERVAL)))


def poll(check, settings: dict, what: str):
    """Gọi `check()` tới khi nó trả khác None. Lỗi tạm thời khi hỏi (mạng, 5xx, giới hạn tốc
    độ, hạn mức) chỉ được ghi nhận rồi hỏi lại; lỗi vĩnh viễn đi ra ngay. Quá hạn → lỗi tạm thời
    (kèm lỗi gần nhất nếu có)."""
    timeout, interval = poll_limits(settings)
    deadline = monotonic() + timeout
    last: PlatformError | None = None
    while True:
        try:
            out = check()
        except PlatformError as exc:
            if exc.permanent:
                raise
            last, out = exc, None
        if out is not None:
            return out
        if monotonic() >= deadline:
            mins = timeout / 60
            span = f"{mins:g} phút" if mins >= 1 else f"{timeout:g} giây"
            extra = f" (lỗi gần nhất: {last.message})" if last else ""
            raise PlatformError(f"{what} chưa xử lý xong video sau {span}{extra}", False, None)
        sleep(interval)


def cut_utf8(text: str, limit: int) -> str:
    """Cắt theo số byte UTF-8 (không cắt đôi ký tự)."""
    b = (text or "").encode("utf-8")
    if len(b) <= limit:
        return text or ""
    return b[:limit].decode("utf-8", "ignore")


def hashtags(text: str) -> list[str]:
    out: list[str] = []
    for t in re.findall(r"#(\w+)", text or ""):
        if t not in out:
            out.append(t)
    return out
