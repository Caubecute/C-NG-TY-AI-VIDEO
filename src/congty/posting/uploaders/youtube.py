"""YouTube: tải lên resumable (videos.insert, uploadType=resumable).

1. POST {upload_base}/videos?uploadType=resumable&part=snippet,status (thân JSON tài nguyên
   video, X-Upload-Content-Length / -Type) → 200, URL phiên trong header Location.
2. PUT từng khúc 8 MiB (Content-Range bytes a-b/tổng) → 308 + Range (đã nhận tới đâu) hoặc
   200/201 + tài nguyên video ở khúc cuối. Rớt mạng / 5xx khi gửi khúc → hỏi phiên
   (PUT rỗng, `Content-Range: bytes */tổng`) rồi gửi tiếp từ Range + 1. Điểm cam kết là
   khúc cuối: không hỏi lại được → lỗi vĩnh viễn RECOVER (không tải lại kẻo đăng trùng).
Shorts tải y hệt (video dọc ≤ 3 phút tự thành Shorts). Riêng tư (`private`) trừ khi bật
"đã kiểm duyệt" (`da_kiem_duyet_youtube` = "1") → `public`."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..accounts import Account
from ..http import PlatformError, put_bytes
from ..outbox import Post, UploadResult
from ..platforms import PLATFORMS
from . import _common as c

DESC_MAX_BYTES = 5000  # YouTube: mô tả tối đa 5000 byte (UTF-8)
TAGS_MAX_CHARS = 450  # YouTube giới hạn 500 ký tự cho cả danh sách thẻ
_MAX_STALLS = 3


def _clean(text: str) -> str:
    return (text or "").replace("<", "").replace(">", "")  # YouTube từ chối < > trong tiêu đề/mô tả


def _tags(caption: str) -> list[str]:
    out, total = [], 0
    for t in c.hashtags(caption):
        if total + len(t) + 1 > TAGS_MAX_CHARS:
            break
        out.append(t)
        total += len(t) + 1
    return out


def _metadata(post: Post, settings: dict) -> dict:
    public = str(settings.get("da_kiem_duyet_youtube", "0")) == "1"
    return {"snippet": {"title": _clean(post.title)[:100] or "Video",
                        "description": c.cut_utf8(_clean(post.caption), DESC_MAX_BYTES),
                        "tags": _tags(post.caption)},
            "status": {"privacyStatus": "public" if public else "private"}}


def _start(token: str, size: int, meta: dict) -> str:
    base = PLATFORMS["youtube"]["upload_base"]  # đã kết thúc bằng /youtube/v3
    url = f"{base}/videos?uploadType=resumable&part=snippet,status"
    body = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    status, hdrs, raw = put_bytes(url, body, {
        **c.bearer(token), "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": c.VIDEO_TYPE},
        method="POST")
    if not 200 <= status < 300:
        raise c.error_from(status, raw)
    loc = hdrs.get("location") or ""
    if not c.same_origin(loc, base):  # không gửi token tới máy chủ khác
        raise PlatformError("YouTube không trả địa chỉ tải lên hợp lệ", False, status)
    return loc


def _next_offset(hdrs: dict) -> int:
    m = re.fullmatch(r"bytes=0-(\d+)", (hdrs.get("range") or "").strip())
    return int(m.group(1)) + 1 if m else 0


def _query(session: str, token: str, size: int) -> tuple[int, dict, bytes]:
    """Hỏi phiên resumable đã nhận tới đâu (PUT rỗng, Content-Range: bytes */tổng)."""
    return put_bytes(session, b"", {**c.bearer(token), "Content-Length": "0",
                                    "Content-Range": f"bytes */{size}"})


def _result(status: int, raw: bytes) -> UploadResult:
    with c.committed():  # YouTube đã nhận đủ: thiếu mã video → không tải lại
        video = c.parse_json(raw, status)
        vid = video.get("id")
        if not vid:
            raise PlatformError("YouTube không trả mã video", False, status)
        return UploadResult(str(vid), f"https://www.youtube.com/watch?v={vid}")


def upload(post: Post, account: Account, token: str, file_path: Path,
           settings: dict) -> UploadResult:
    size = c.file_size(file_path)
    session = _start(token, size, _metadata(post, settings))
    offset, stalls = 0, 0
    with c.open_file(file_path) as f:
        while True:
            n = min(c.CHUNK, size - offset)
            final = offset + n == size  # khúc cuối: YouTube có thể đã tạo video
            try:
                status, hdrs, raw = put_bytes(session, c.FileSlice(f, offset, n), {
                    **c.bearer(token), "Content-Type": c.VIDEO_TYPE, "Content-Length": str(n),
                    "Content-Range": f"bytes {offset}-{offset + n - 1}/{size}"})
                detail = None if status < 500 else c.error_from(status, raw).message
            except PlatformError as exc:  # mạng rớt: không rõ máy chủ đã nhận tới đâu
                status, hdrs, raw, detail = 0, {}, b"", exc.message
            if detail is not None:  # hỏi lại phiên rồi tiếp tục từ chỗ máy chủ đã nhận
                try:
                    status, hdrs, raw = _query(session, token, size)
                except PlatformError as exc:
                    if final:
                        raise c.recover_error(f"{detail}; {exc.message}") from None
                    raise
                if status not in (200, 201, 308):
                    err = c.error_from(status, raw)
                    if final:
                        raise c.recover_error(f"{detail}; {err.message}", status) from None
                    raise err
            if status in (200, 201):
                return _result(status, raw)
            if status != 308:
                raise c.error_from(status, raw)  # 4xx: YouTube từ chối rõ ràng
            new = _next_offset(hdrs)  # gửi tiếp từ byte máy chủ thật sự đã nhận
            if new >= size:
                raise c.recover_error("YouTube chưa xác nhận đã nhận đủ video", status)
            stalls = stalls + 1 if new <= offset else 0
            if stalls > _MAX_STALLS:  # máy chủ chưa có đủ dữ liệu → chưa thể đăng
                raise PlatformError("YouTube không nhận thêm dữ liệu", False, status)
            offset = new
