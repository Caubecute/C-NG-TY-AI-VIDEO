"""Điểm cuối và giới hạn của từng nền tảng, gom một chỗ (tests ghi đè bằng `override_base_urls`).
Xác nhận theo tài liệu chính thức lúc lập kế hoạch; TikTok PKCE dùng SHA-256 dạng hex."""
from __future__ import annotations

import copy

GRAPH = "https://graph.facebook.com/v21.0"

PLATFORMS: dict[str, dict] = {
    "youtube": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "api_base": "https://www.googleapis.com/youtube/v3",
        "upload_base": "https://www.googleapis.com/upload/youtube/v3",
        "scopes": ["https://www.googleapis.com/auth/youtube.upload",
                   "https://www.googleapis.com/auth/youtube.readonly"],
        "pkce": "s256",
    },
    "tiktok": {
        "auth_url": "https://www.tiktok.com/v2/auth/authorize/",
        "token_url": "https://open.tiktokapis.com/v2/oauth/token/",
        "api_base": "https://open.tiktokapis.com/v2",
        "upload_base": "https://open.tiktokapis.com/v2",
        "scopes": ["user.info.basic", "video.publish", "video.upload"],
        "pkce": "hex",
    },
    "facebook": {
        "auth_url": "https://www.facebook.com/v21.0/dialog/oauth",
        "token_url": f"{GRAPH}/oauth/access_token",
        "api_base": GRAPH,
        "upload_base": "https://graph-video.facebook.com/v21.0",
        "scopes": ["pages_show_list", "pages_manage_posts", "pages_read_engagement",
                   "instagram_basic", "instagram_content_publish"],
        "pkce": None,
        "fb_reels_max_seconds": 90,
        "ig_reels_max_seconds": 900,
    },
}
# Instagram dùng ứng dụng + đăng nhập Facebook
PLATFORMS["instagram"] = copy.deepcopy(PLATFORMS["facebook"])

_PRISTINE = copy.deepcopy(PLATFORMS)
_URL_KEYS = ("auth_url", "token_url", "api_base", "upload_base")


def override_base_urls(mapping: dict[str, dict[str, str] | str] | None) -> None:
    """Ghi đè URL (cho test). `{platform: {key: url}}` hoặc `{platform: base}` đặt mọi URL
    của nền tảng đó về một địa chỉ gốc. `None`/`{}` khôi phục mặc định."""
    for name, orig in _PRISTINE.items():
        PLATFORMS[name].update({k: orig[k] for k in _URL_KEYS})
    for name, val in (mapping or {}).items():
        if isinstance(val, str):
            val = {k: val for k in _URL_KEYS}
        PLATFORMS[name].update(val)
