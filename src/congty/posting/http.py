"""Trợ giúp HTTP nhỏ (urllib) cho API nền tảng.

Lỗi luôn là `PlatformError(message, permanent, status)`: 4xx (trừ 408/429) → vĩnh viễn;
5xx / 429 / 408 / lỗi mạng → tạm thời. Ngoại lệ theo mã lỗi của nền tảng (`classify_error`):
giới hạn tốc độ → tạm thời; hết hạn mức đăng trong ngày → tạm thời kèm `retry_after` (tới sau
nửa đêm giờ máy + 10 phút; hàng chờ không tính lượt thử). Thông điệp lỗi chỉ lấy từ thân phản
hồi của nền tảng, không bao giờ chứa URL (URL có thể mang token / khóa bí mật). Không theo
chuyển hướng: token trong header không bị mang sang máy khác."""
from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from urllib.parse import urlencode

USER_AGENT = "congty"
_MAX_MSG = 300


DAILY_CAP_MESSAGE = "Đã đạt giới hạn đăng trong ngày — sẽ thử lại sau"

# mã / lý do lỗi của nền tảng: giới hạn tốc độ (thử lại theo lịch thường)
_GOOGLE_TRANSIENT = {"rateLimitExceeded", "userRateLimitExceeded", "backendError"}
_TIKTOK_TRANSIENT = {"rate_limit_exceeded", "internal_error"}
_META_TRANSIENT = {1, 2, 4, 17, 32, 341, 613}
# hết hạn mức trong ngày (thử lại sau nửa đêm, không tính lượt)
_GOOGLE_DAILY = {"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded"}
_TIKTOK_DAILY = {"spam_risk_too_many_posts", "reached_active_user_cap"}
_META_DAILY = {9}
_META_DAILY_SUB = {2207042}


class PlatformError(Exception):
    def __init__(self, message: str, permanent: bool, status: int | None = None,
                 retry_after: float | None = None):
        super().__init__(message)
        self.message = message
        self.permanent = permanent
        self.status = status
        self.retry_after = retry_after  # giây; đặt khi hết hạn mức ngày


def until_after_midnight(now: datetime | None = None) -> float:
    """Số giây tới nửa đêm kế tiếp (giờ máy) + 10 phút."""
    now = now or datetime.now()
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (nxt - now).total_seconds() + 600


def classify_error(data) -> str | None:
    """"daily" (hết hạn mức ngày), "transient" (giới hạn tốc độ / lỗi tạm) hoặc None,
    theo mã lỗi trong thân phản hồi của Google / TikTok / Meta. Thân lạ → None (không ném)."""
    try:
        return _classify(data)
    except (TypeError, AttributeError, ValueError):
        return None


def _classify(data) -> str | None:
    err = data.get("error") if isinstance(data, dict) else None
    if not isinstance(err, dict):
        return None
    code = err.get("code")
    reasons = {e.get("reason") for e in err.get("errors") or [] if isinstance(e, dict)}
    if reasons & _GOOGLE_DAILY:
        return "daily"
    if reasons & _GOOGLE_TRANSIENT:
        return "transient"
    if isinstance(code, str):  # TikTok
        if code in _TIKTOK_DAILY:
            return "daily"
        return "transient" if code in _TIKTOK_TRANSIENT else None
    google = "errors" in err or isinstance(err.get("status"), str)  # code là mã HTTP
    if isinstance(code, int) and not isinstance(code, bool) and not google:  # Meta Graph
        if code in _META_DAILY or err.get("error_subcode") in _META_DAILY_SUB:
            return "daily"
        if code in _META_TRANSIENT or err.get("is_transient") is True:
            return "transient"
    return None


def daily_cap_error(detail: str, status: int | None) -> PlatformError:
    return PlatformError(f"{DAILY_CAP_MESSAGE} ({detail})", False, status,
                         retry_after=until_after_midnight())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # → HTTPError với mã 3xx, người gọi tự xử lý


_opener = urllib.request.build_opener(_NoRedirect)


def is_permanent(status: int) -> bool:
    return 400 <= status < 500 and status not in (408, 429)


def _platform_message(body: bytes) -> str | None:
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    err = data.get("error")
    if isinstance(err, dict):  # Google / Graph / TikTok API
        msg = err.get("message") or err.get("error_user_msg") or err.get("code")
        return str(msg) if msg else None
    desc = data.get("error_description") or data.get("message")
    if isinstance(err, str) and err:  # OAuth: {"error": "invalid_grant", "error_description": …}
        return f"{err}: {desc}" if desc else err
    return str(desc) if desc else None


def _error_from_body(body: bytes, status: int) -> PlatformError:
    msg = _platform_message(body) or "không có mô tả"
    msg = msg.strip()[:_MAX_MSG]
    try:
        kind = classify_error(json.loads(body.decode("utf-8")))
    except (ValueError, UnicodeDecodeError):
        kind = None
    if kind == "daily":
        return daily_cap_error(f"{msg}, HTTP {status}", status)
    permanent = is_permanent(status) and kind != "transient"
    return PlatformError(f"{msg} (HTTP {status})", permanent, status)


def _network_error(exc: BaseException) -> PlatformError:
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason if isinstance(exc.reason, BaseException) else exc
    if isinstance(exc, (TimeoutError, socket.timeout)):
        why = "hết thời gian chờ"
    elif isinstance(exc, http.client.HTTPException):
        why = type(exc).__name__
    elif isinstance(exc, OSError) and exc.strerror:
        why = exc.strerror
    else:
        why = type(exc).__name__
    return PlatformError(f"Lỗi mạng: {why}", False, None)


def _read_error_body(e: urllib.error.HTTPError) -> bytes:
    try:
        return e.read() or b""
    except Exception:
        return b""


def request_json(method: str, url: str, *, headers: dict | None = None,
                 params: dict | None = None, json_body=None, form: dict | None = None,
                 timeout: float = 60) -> dict:
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params)
    h = {"Accept": "application/json", "User-Agent": USER_AGENT}
    data = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        h["Content-Type"] = "application/json; charset=UTF-8"
    elif form is not None:
        data = urlencode(form).encode("utf-8")
        h["Content-Type"] = "application/x-www-form-urlencoded"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=h)
    try:
        with _opener.open(req, timeout=timeout) as r:
            status = r.status
            body = r.read()
    except urllib.error.HTTPError as e:
        raise _error_from_body(_read_error_body(e), e.code) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise _network_error(e) from None
    if not body.strip():
        return {}
    try:
        out = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise PlatformError(f"Nền tảng trả về dữ liệu không đọc được (HTTP {status})",
                            False, status) from None
    return out if isinstance(out, dict) else {"data": out}


def put_bytes(url: str, data, headers: dict, *, method: str = "PUT",
              timeout: float = 300) -> tuple[int, dict, bytes]:
    """Gửi một khúc dữ liệu. Trả (mã HTTP, header viết thường, thân) cho MỌI mã HTTP
    (kể cả 308 của YouTube resumable và 4xx/5xx — người gọi tự phân loại);
    chỉ lỗi mạng mới ném `PlatformError` tạm thời. `data` là bytes hoặc vật có `.read()`
    (gửi dạng luồng; khi đó người gọi phải đặt Content-Length và Content-Type)."""
    h = {"User-Agent": USER_AGENT, **headers}
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=h)
    try:
        with _opener.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, _read_error_body(e)
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise _network_error(e) from None
