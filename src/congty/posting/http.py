"""Trợ giúp HTTP nhỏ (urllib) cho API nền tảng.

Lỗi luôn là `PlatformError(message, permanent, status)`: 4xx (trừ 408/429) → vĩnh viễn;
5xx / 429 / 408 / lỗi mạng → tạm thời. Thông điệp lỗi chỉ lấy từ thân phản hồi của nền tảng,
không bao giờ chứa URL (URL có thể mang token / khóa bí mật). Không theo chuyển hướng: token
trong header không bị mang sang máy khác."""
from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request
from urllib.parse import urlencode

USER_AGENT = "congty"
_MAX_MSG = 300


class PlatformError(Exception):
    def __init__(self, message: str, permanent: bool, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.permanent = permanent
        self.status = status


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
    return PlatformError(f"{msg} (HTTP {status})", is_permanent(status), status)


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
