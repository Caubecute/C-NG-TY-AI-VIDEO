"""Facebook Page: Reels (kind=reel) hoặc video thường của Trang (kind=page_video).

Reels (Reels Publishing API):
1. POST {api_base}/{page}/video_reels upload_phase=start → video_id (upload_url).
2. POST {rupload_base}/video-upload/{ver}/{video_id}, header `Authorization: OAuth <token>`,
   `offset: 0`, `file_size`, thân là tệp (gửi dạng luồng) → {"success": true}.
3. POST {api_base}/{page}/video_reels upload_phase=finish, video_id, video_state=PUBLISHED,
   description → {"success": true}.
4. GET {api_base}/{video_id}?fields=status tới khi đăng xong (lỗi xử lý → lỗi vĩnh viễn).
Điểm cam kết là finish (cả Reels lẫn video Trang): lỗi tạm thời từ đó (finish, hỏi trạng thái,
quá hạn chờ) → lỗi vĩnh viễn RECOVER, không tải lại kẻo đăng trùng.
Video Trang (phần dài hơn fb_reels_max_seconds), tải lên theo khúc (Graph `/{page}/videos`):
start (file_size) → transfer (multipart: upload_session_id, start_offset, video_file_chunk —
Graph chọn khúc qua start_offset/end_offset) → finish (title, description).
Token (Page access token) đi trong header, không nằm trên URL."""
from __future__ import annotations

import secrets as _secrets
from pathlib import Path

from ..accounts import Account
from ..http import PlatformError, request_json
from ..outbox import Post, UploadResult
from ..platforms import GRAPH_VERSION, PLATFORMS
from . import _common as c

DESC_MAX = 5000
_MAX_STALLS = 3


def rupload(kind: str, platform: str, object_id: str, token: str, file_path: Path,
            size: int) -> dict:
    """Tải cả tệp lên rupload.facebook.com (dùng chung cho Reels Facebook và Instagram)."""
    url = f"{PLATFORMS[platform]['rupload_base']}/{kind}/{GRAPH_VERSION}/{object_id}"
    with c.open_file(file_path) as f:
        _s, _h, data = c.send_stream(url, c.FileSlice(f, 0, size), size, {
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
    if data.get("success") is False:
        raise PlatformError(str(data.get("message") or "Tải video lên không thành công")[:300],
                            False, None)
    return data


_DONE = ("ready", "published", "complete")
_BAD = ("error", "upload_failed", "expired")


def _reel_state(st: dict) -> tuple[str, str] | None:
    """("ok", "") khi Reels đã đăng; ("error", lý do) khi Facebook báo hỏng; None: chưa xong."""
    if not isinstance(st, dict):
        return None
    phases = {k: st.get(k) if isinstance(st.get(k), dict) else {}
              for k in ("uploading_phase", "processing_phase", "publishing_phase")}
    for name, ph in phases.items():
        if ph.get("status") == "error" or ph.get("publish_status") == "error":
            err = ph.get("error") or ph.get("errors")
            if isinstance(err, list):
                err = err[0] if err else None
            why = err.get("message") if isinstance(err, dict) else None
            return "error", str(why or name)
    if st.get("video_status") in _BAD:
        return "error", str(st.get("video_status"))
    pub = phases["publishing_phase"]
    if pub.get("publish_status") == "published" or pub.get("status") == "complete":
        return "ok", ""
    if st.get("video_status") in _DONE and not pub:
        return "ok", ""
    return None


def _reel(post: Post, account: Account, token: str, file_path: Path, size: int,
          settings: dict) -> UploadResult:
    api = PLATFORMS["facebook"]["api_base"]
    url = f"{api}/{account.remote_id}/video_reels"
    start = request_json("POST", url, headers=c.bearer(token), form={"upload_phase": "start"})
    vid = start.get("video_id")
    if not vid:
        raise PlatformError("Facebook không trả mã video Reels", False, None)
    vid = str(vid)
    rupload("video-upload", "facebook", vid, token, file_path, size)
    with c.committed():  # điểm cam kết: finish → Facebook có thể đã đăng
        done = request_json("POST", url, headers=c.bearer(token), form={
            "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
            "description": (post.caption or "")[:DESC_MAX]})
        if done.get("success") is not True:
            raise PlatformError("Facebook chưa xác nhận đăng Reels", False, None)

    def check():
        d = request_json("GET", f"{api}/{vid}", headers=c.bearer(token),
                         params={"fields": "status"})
        return _reel_state(d.get("status"))

    with c.committed(strict=True):  # hỏi trạng thái sau finish: mọi lỗi → RECOVER
        state, why = c.poll(check, settings, "Facebook")
    if state == "error":
        raise PlatformError(f"Facebook không xử lý được Reels: {why}"[:300], True, None)
    return UploadResult(vid, f"https://www.facebook.com/reel/{vid}")


def _multipart(fields: dict, chunk, length: int) -> tuple[object, int, str]:
    boundary = "congty" + _secrets.token_hex(12)
    head = b"".join(
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n")
        .encode("utf-8") for k, v in fields.items())
    head += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"video_file_chunk\"; "
             f"filename=\"chunk.mp4\"\r\nContent-Type: application/octet-stream\r\n\r\n"
             ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return (c.Concat([head, chunk, tail]), len(head) + length + len(tail),
            f"multipart/form-data; boundary={boundary}")


def _offsets(data: dict, size: int) -> tuple[int, int]:
    try:
        start, end = int(data["start_offset"]), int(data["end_offset"])
    except (KeyError, TypeError, ValueError):
        raise PlatformError("Facebook trả vị trí tải lên không hợp lệ", False, None) from None
    if not 0 <= start <= end <= size:
        raise PlatformError("Facebook trả vị trí tải lên không hợp lệ", False, None)
    return start, end


def _page_video(post: Post, account: Account, token: str, file_path: Path,
                size: int) -> UploadResult:
    page = account.remote_id
    url = f"{PLATFORMS['facebook']['upload_base']}/{page}/videos"
    data = request_json("POST", url, headers=c.bearer(token),
                        form={"upload_phase": "start", "file_size": str(size)})
    session, vid = data.get("upload_session_id"), data.get("video_id")
    if not session or not vid:
        raise PlatformError("Facebook không mở được phiên tải video", False, None)
    start, end = _offsets(data, size)
    stalls = 0
    with c.open_file(file_path) as f:
        while start < end:
            body, length, ctype = _multipart(
                {"upload_phase": "transfer", "upload_session_id": session,
                 "start_offset": str(start)}, c.FileSlice(f, start, end - start), end - start)
            _s, _h, data = c.send_stream(url, body, length,
                                         {**c.bearer(token), "Content-Type": ctype})
            new_start, end = _offsets(data, size)
            stalls = stalls + 1 if new_start <= start else 0
            if stalls > _MAX_STALLS:
                raise PlatformError("Facebook không nhận thêm dữ liệu video", False, None)
            start = new_start
    with c.committed():  # điểm cam kết: finish → Facebook có thể đã đăng
        done = request_json("POST", url, headers=c.bearer(token), form={
            "upload_phase": "finish", "upload_session_id": session,
            "title": (post.title or "")[:255], "description": (post.caption or "")[:DESC_MAX]})
        if done.get("success") is not True:
            raise PlatformError("Facebook chưa xác nhận đăng video", False, None)
    return UploadResult(str(vid), f"https://www.facebook.com/{page}/videos/{vid}/")


def upload(post: Post, account: Account, token: str, file_path: Path,
           settings: dict) -> UploadResult:
    size = c.file_size(file_path)
    if post.kind == "page_video":
        return _page_video(post, account, token, file_path, size)
    return _reel(post, account, token, file_path, size, settings)
