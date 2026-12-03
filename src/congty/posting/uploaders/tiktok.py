"""TikTok Content Posting API — Direct Post, FILE_UPLOAD.

1. POST {api_base}/post/publish/creator_info/query/ → privacy_level_options, cài đặt người tạo.
2. POST {api_base}/post/publish/video/init/ (post_info + source_info FILE_UPLOAD, video_size,
   chunk_size, total_chunk_count) → publish_id, upload_url.
3. PUT từng khúc tới upload_url (Content-Type, Content-Range) → 206 … 201. upload_url tự mang
   quyền: không gửi token kèm.
4. POST {api_base}/post/publish/status/fetch/ tới PUBLISH_COMPLETE (FAILED → lỗi; quá hạn →
   lỗi tạm thời).
Quy tắc khúc (media transfer guide): mỗi khúc 5–64 MB; total_chunk_count = video_size //
chunk_size (khúc cuối gộp phần dư, tối đa 128 MB); tệp nhỏ hơn một khúc gửi một lần với
chunk_size = video_size; 1–1000 khúc. Riêng tư (`SELF_ONLY`) trừ khi bật "đã kiểm duyệt" và
nền tảng cho chọn `PUBLIC_TO_EVERYONE`."""
from __future__ import annotations

from pathlib import Path

from ..accounts import Account
from ..http import PlatformError, put_bytes, request_json
from ..outbox import Post, UploadResult
from ..platforms import PLATFORMS
from . import _common as c

MAX_CHUNKS = 1000
MAX_CHUNK = 64 * 1000 * 1000
TITLE_MAX = 2200
# mã lỗi trong thân (HTTP 200) nên thử lại sau thay vì dừng hẳn
_TEMP_CODES = {"rate_limit_exceeded", "spam_risk_too_many_posts", "reached_active_user_cap",
               "internal_error"}
_TEMP_FAIL = {"internal"}  # fail_reason "internal": TikTok ghi là có thể thử lại


def _api(path: str) -> str:
    return f"{PLATFORMS['tiktok']['api_base']}/post/publish/{path}"


def _call(path: str, token: str, body: dict) -> dict:
    out = request_json("POST", _api(path), headers=c.bearer(token), json_body=body)
    err = out.get("error") if isinstance(out.get("error"), dict) else {}
    code = str(err.get("code") or "ok")
    if code != "ok":
        msg = str(err.get("message") or code).strip()[:300]
        raise PlatformError(f"{msg} ({code})", code not in _TEMP_CODES, None)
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
            n = size - start if i == count - 1 else chunk
            status, _h, raw = put_bytes(url, c.FileSlice(f, start, n), {
                "Content-Type": c.VIDEO_TYPE, "Content-Length": str(n),
                "Content-Range": f"bytes {start}-{start + n - 1}/{size}"})
            if status not in (200, 201, 206):
                raise c.error_from(status, raw)


def upload(post: Post, account: Account, token: str, file_path: Path,
           settings: dict) -> UploadResult:
    size = c.file_size(file_path)
    info = _call("creator_info/query/", token, {})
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
        if st in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
            return data
        if st == "FAILED":
            reason = str(data.get("fail_reason") or "không rõ lý do")[:200]
            raise PlatformError(f"TikTok không đăng được video: {reason}",
                                reason not in _TEMP_FAIL, None)
        return None

    done = c.poll(check, settings, "TikTok")
    ids = done.get("publicaly_available_post_id") or []  # (sic) tên trường của TikTok
    username = info.get("creator_username")
    if ids:
        vid = str(ids[0])
        url = f"https://www.tiktok.com/@{username}/video/{vid}" if username else None
        return UploadResult(vid, url)
    return UploadResult(str(publish_id), None)  # riêng tư / chưa duyệt: chưa có id công khai
