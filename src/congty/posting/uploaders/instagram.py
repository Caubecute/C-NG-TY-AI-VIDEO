"""Instagram Reels (Instagram Graph API qua đăng nhập Facebook, tải lên resumable).

1. POST {api_base}/{ig-user}/media?upload_type=resumable (media_type=REELS, caption) → id.
2. POST {rupload_base}/ig-api-upload/{ver}/{id}, `Authorization: OAuth <token>`, `offset: 0`,
   `file_size`, thân là tệp (luồng).
3. GET {api_base}/{id}?fields=status_code,status tới FINISHED (ERROR/EXPIRED → lỗi vĩnh viễn;
   quá hạn → lỗi tạm thời).
4. POST {api_base}/{ig-user}/media_publish creation_id=<id> → mã bài. Điểm cam kết: lỗi tạm
   thời ở bước này → lỗi vĩnh viễn RECOVER (không tải lại kẻo đăng trùng).
5. GET {api_base}/{bài}?fields=permalink → URL (lỗi ở bước này không làm hỏng kết quả: bài
   đã lên rồi, báo lỗi sẽ khiến đăng trùng).
Token là token của tài khoản (oauth.access_token), đi trong header."""
from __future__ import annotations

from pathlib import Path

from ..accounts import Account
from ..http import PlatformError, request_json
from ..outbox import Post, UploadResult
from ..platforms import PLATFORMS
from . import _common as c
from .facebook import rupload

CAPTION_MAX = 2200


def upload(post: Post, account: Account, token: str, file_path: Path,
           settings: dict) -> UploadResult:
    size = c.file_size(file_path)
    api, ig = PLATFORMS["instagram"]["api_base"], account.remote_id
    auth = c.bearer(token)
    made = request_json("POST", f"{api}/{ig}/media", headers=auth,
                        params={"upload_type": "resumable"},
                        form={"media_type": "REELS",
                              "caption": (post.caption or "")[:CAPTION_MAX]})
    cid = made.get("id")
    if not cid:
        raise PlatformError("Instagram không tạo được vùng chứa Reels", False, None)
    cid = str(cid)
    rupload("ig-api-upload", "instagram", cid, token, file_path, size)

    def check():
        d = request_json("GET", f"{api}/{cid}", headers=auth,
                         params={"fields": "status_code,status"})
        code = d.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return d
        if code in ("ERROR", "EXPIRED"):
            why = str(d.get("status") or code)[:200]
            raise PlatformError(f"Instagram không xử lý được video: {why}", True, None)
        return None

    c.poll(check, settings, "Instagram")
    with c.committed():  # điểm cam kết: media_publish → Instagram có thể đã đăng
        pub = request_json("POST", f"{api}/{ig}/media_publish", headers=auth,
                           form={"creation_id": cid})
        mid = pub.get("id")
        if not mid:
            raise PlatformError("Instagram chưa xác nhận đăng Reels", False, None)
    mid = str(mid)
    try:
        url = request_json("GET", f"{api}/{mid}", headers=auth,
                           params={"fields": "permalink"}).get("permalink")
    except Exception:  # noqa: BLE001 - bài đã lên: lỗi gì ở đây cũng không được làm đăng lại
        url = None
    return UploadResult(mid, str(url) if url else None)
