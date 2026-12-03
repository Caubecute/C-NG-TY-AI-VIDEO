"""Điểm cuối và giới hạn của từng nền tảng, gom một chỗ (tests ghi đè bằng `override_base_urls`).
Xác nhận theo tài liệu chính thức (2026-12-03): TikTok Login Kit Desktop yêu cầu code_challenge là
SHA-256 dạng **hex** của code_verifier, code_challenge_method=S256; Google dùng S256 base64url
(RFC 7636). Meta Graph API v25.0 (còn hỗ trợ tới 29/07/2028; bản mới nhất lúc này là v26.0)."""
from __future__ import annotations

import copy

GRAPH_VERSION = "v25.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"

PLATFORMS: dict[str, dict] = {
    "youtube": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "api_base": "https://www.googleapis.com/youtube/v3",
        "upload_base": "https://www.googleapis.com/upload/youtube/v3",
        "scopes": ["https://www.googleapis.com/auth/youtube.upload",
                   "https://www.googleapis.com/auth/youtube.readonly"],
        "scope_sep": " ",
        "pkce": "s256",
    },
    "tiktok": {
        "auth_url": "https://www.tiktok.com/v2/auth/authorize/",
        "token_url": "https://open.tiktokapis.com/v2/oauth/token/",
        "api_base": "https://open.tiktokapis.com/v2",
        "upload_base": "https://open.tiktokapis.com/v2",
        "scopes": ["user.info.basic", "video.publish"],
        "scope_sep": ",",
        "pkce": "hex",
    },
    "facebook": {
        "auth_url": f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth",
        "token_url": f"{GRAPH}/oauth/access_token",
        "api_base": GRAPH,
        "upload_base": f"https://graph-video.facebook.com/{GRAPH_VERSION}",
        # tải tệp Reels (Facebook) / Reels resumable (Instagram):
        # <rupload_base>/video-upload/<ver>/<id> và <rupload_base>/ig-api-upload/<ver>/<id>
        "rupload_base": "https://rupload.facebook.com",
        "scopes": ["pages_show_list", "pages_read_engagement", "pages_manage_posts",
                   "publish_video"],
        "scope_sep": ",",
        "pkce": None,
        "fb_reels_max_seconds": 90,
        "ig_reels_max_seconds": 900,
    },
}
# Instagram dùng ứng dụng + đăng nhập Facebook
PLATFORMS["instagram"] = copy.deepcopy(PLATFORMS["facebook"])
PLATFORMS["instagram"]["scopes"] += ["instagram_basic", "instagram_content_publish"]

_PRISTINE = copy.deepcopy(PLATFORMS)
_URL_KEYS = ("auth_url", "token_url", "api_base", "upload_base", "rupload_base")


def override_base_urls(mapping: dict[str, dict[str, str] | str] | None) -> None:
    """Ghi đè URL (cho test). `{platform: {key: url}}` hoặc `{platform: base}` đặt mọi URL
    của nền tảng đó về một địa chỉ gốc. `None`/`{}` khôi phục mặc định."""
    for name, orig in _PRISTINE.items():
        PLATFORMS[name].update({k: orig[k] for k in _URL_KEYS if k in orig})
    for name, val in (mapping or {}).items():
        if isinstance(val, str):
            val = {k: val for k in _URL_KEYS if k in _PRISTINE[name]}
        PLATFORMS[name].update(val)
