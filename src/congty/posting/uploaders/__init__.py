"""Bộ tải lên theo nền tảng. Mỗi mô-đun có
`upload(post, account, token, file_path, settings) -> UploadResult` (hàng chờ gọi);
lỗi luôn là `PlatformError` (vĩnh viễn hoặc tạm thời). Tải theo khúc 8 MiB, không bao giờ
nạp cả tệp vào bộ nhớ."""
from __future__ import annotations

from . import facebook, instagram, tiktok, youtube

REGISTRY = {
    "youtube": youtube.upload,
    "tiktok": tiktok.upload,
    "facebook": facebook.upload,
    "instagram": instagram.upload,
}
