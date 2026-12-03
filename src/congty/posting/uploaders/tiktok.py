"""TikTok Content Posting API — Direct Post, FILE_UPLOAD.

1. POST {api_base}/post/publish/creator_info/query/ → privacy_level_options, cài đặt người tạo.
2. POST {api_base}/post/publish/video/init/ (post_info + source_info FILE_UPLOAD, video_size,
   chunk_size, total_chunk_count) → publish_id, upload_url.
3. PUT từng khúc tới upload_url (Content-Type, Content-Range) → 206 … 201. upload_url tự mang
   quyền: không gửi token kèm.
4. POST {api_base}/post/publish/status/fetch/ tới PUBLISH_COMPLETE (FAILED → lỗi).
Điểm cam kết là khúc cuối: lỗi tạm thời từ đó (khúc cuối, hỏi trạng thái, quá hạn chờ) → lỗi
vĩnh viễn RECOVER, không tải lại kẻo đăng trùng. Video dài hơn max_video_post_duration_sec
(creator_info) → lỗi vĩnh viễn trước khi tải.
Quy tắc khúc (media transfer guide): mỗi khúc 5–64 MB; total_chunk_count = video_size //
chunk_size (khúc cuối gộp phần dư, tối đa 128 MB); tệp nhỏ hơn một khúc gửi một lần với
chunk_size = video_size; 1–1000 khúc. Riêng tư (`SELF_ONLY`) trừ khi bật "đã kiểm duyệt" và
nền tảng cho chọn `PUBLIC_TO_EVERYONE`."""
from __future__ import annotations

from pathlib import Path

from ..accounts import Account
from ..http import PlatformError, classify_error, daily_cap_error, put_bytes, request_json
from ..outbox import Post, UploadResult
from ..platforms import PLATFORMS
from . import _common as c

MAX_CHUNKS = 1000
MAX_CHUNK = 64 * 1000 * 1000
TITLE_MAX = 2200
_TEMP_FAIL = {"internal"}  # fail_reason "internal": TikTok ghi là có thể thử lại


def _api(path: str) -> str:
    return f"{PLATFORMS['tiktok']['api_base']}/post/publish/{path}"


def _call(path: str, token: str, body: dict) -> dict:
    out = request_json("POST", _api(path), headers=c.bearer(token), json_body=body)
    err = out.get("error") if isinstance(out.get("error"), dict) else {}
    code = str(err.get("code") or "ok")
    if code != "ok":  # lỗi trong thân HTTP 200
        msg = f"{str(err.get('message') or code).strip()[:300]} ({code})"
        kind = classify_error(out)
        if kind == "daily":
            raise daily_cap_error(msg, None)
        raise PlatformError(msg, kind != "transient", None)
    data = out.get("data")
    return data if isinstance(data, dict) else {}


def cut_utf16(text: str, limit: int = TITLE_MAX) -> str:
    """TikTok đếm giới hạn chú thích theo đơn vị UTF-16 (emoji tính 2)."""
    text = text or ""
    if len(text.encode("utf-16-le")) // 2 <= limit:
        return text
    out, used = [], 0
    for ch in text:
        w = 2 if ord(ch) > 0xFFFF else 1
        if used + w > limit:
            break
        out.append(ch)
        used += w
    return "".join(out)


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) theo quy tắc của TikTok, khúc ưu tiên 8 MiB."""
    if size < c.CHUNK:
        return size, 1
    chunk = c.CHUNK
    if size // chunk > MAX_CHUNKS:  # tệp rất lớn: nới khúc cho vừa 1000 khúc
        chunk = min(MAX_CHUNK, -(-size // MAX_CHUNKS))
    return chunk, size // chunk


def _privacy(info: dict, settings: dict) -> str:
    opts = info.get("privacy_level_options") or []
    approved = str(settings.get("da_kiem_duyet_tiktok", "0")) == "1"
    if approved and "PUBLIC_TO_EVERYONE" in opts:
        return "PUBLIC_TO_EVERYONE"
    if "SELF_ONLY" in opts or not opts:
        return "SELF_ONLY"
    raise PlatformError("Tài khoản TikTok không cho đăng ở chế độ riêng tư (SELF_ONLY)",
                        True, None)


def _put_chunks(url: str, file_path: Path, size: int, chunk: int, count: int) -> None:
    with c.open_file(file_path) as f:
        for i in range(count):
            start = i * chunk
            last = i == count - 1
            n = size - start if last else chunk

            def put(start=start, n=n):
                status, _h, raw = put_bytes(url, c.FileSlice(f, start, n), {
                    "Content-Type": c.VIDEO_TYPE, "Content-Length": str(n),
                    "Content-Range": f"bytes {start}-{start + n - 1}/{size}"})
                if status not in (200, 201, 206):
                    raise c.error_from(status, raw)
            if last:  # điểm cam kết: nhận đủ khúc cuối là TikTok bắt đầu đăng
                with c.committed():
                    put()
            else:
                put()


def _check_duration(file_path: Path, info: dict) -> None:
    try:
        limit = float(info.get("max_video_post_duration_sec") or 0)
    except (TypeError, ValueError):
        return
    dur = c.video_duration(file_path) if limit > 0 else None
    if dur is not None and dur > limit:
        raise PlatformError(f"Video dài {dur:.0f} giây, quá giới hạn TikTok của tài khoản này "
                            f"({limit:.0f} giây) — không đăng được lên TikTok.", True, None)


def upload(post: Post, account: Account, token: str, file_path: Path,
           settings: dict) -> UploadResult:
    size = c.file_size(file_path)
    info = _call("creator_info/query/", token, {})
    _check_duration(file_path, info)
    chunk, count = chunk_plan(size)
    init = _call("video/init/", token, {
        "post_info": {
            "title": cut_utf16(post.caption or post.title or ""),
            "privacy_level": _privacy(info, settings),
            "disable_comment": bool(info.get("comment_disabled")),
            "disable_duet": bool(info.get("duet_disabled")),
            "disable_stitch": bool(info.get("stitch_disabled")),
            "brand_content_toggle": False,
            "brand_organic_toggle": False,
        },
        "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk,
                        "total_chunk_count": count},
    })
    publish_id, upload_url = init.get("publish_id"), init.get("upload_url")
    if not publish_id or not upload_url:
        raise PlatformError("TikTok không trả địa chỉ tải lên", False, None)
    _put_chunks(str(upload_url), file_path, size, chunk, count)

    def check():
        data = _call("status/fetch/", token, {"publish_id": publish_id})
        st = data.get("status")
        if st in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED"):
            return data
        return None

    with c.committed(strict=True):  # đang đăng: mọi lỗi khi hỏi / quá hạn → không tải lại
        done = c.poll(check, settings, "TikTok")
    if done.get("status") == "FAILED":  # TikTok báo rõ là không đăng → thử lại được
        reason = str(done.get("fail_reason") or "không rõ lý do")[:200]
        raise PlatformError(f"TikTok không đăng được video: {reason}",
                            reason not in _TEMP_FAIL, None)
    with c.committed(strict=True):  # đã đăng: dữ liệu lạ không được gây tải lại
        return _result(done, info, str(publish_id))


def _result(done: dict, info: dict, publish_id: str) -> UploadResult:
    ids = done.get("publicaly_available_post_id")  # (sic) tên trường của TikTok
    first = ids[0] if isinstance(ids, list) and ids else None
    vid = str(first) if isinstance(first, (int, str)) and not isinstance(first, bool) else ""
    if not vid.isdigit():  # riêng tư / chưa duyệt / dữ liệu lạ: chưa có id công khai
        return UploadResult(publish_id, None)
    username = info.get("creator_username")
    ok_name = isinstance(username, str) and username and "/" not in username
    url = f"https://www.tiktok.com/@{username}/video/{vid}" if ok_name else None
    return UploadResult(vid, url)
