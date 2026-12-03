"""Máy chủ giả lập YouTube / TikTok / Facebook / Instagram cho test (một ThreadingHTTPServer).

Mỗi nền tảng sống dưới tiền tố `/<nen_tang>/...`; `urls()` trả bảng cho
`platforms.override_base_urls`. Tuyến (route) đăng ký theo (nền tảng, method, regex đường dẫn
sau tiền tố). Mọi request được ghi vào `requests` để test kiểm tra thứ tự / header / thân.
Tasks sau (bộ tải lên) thêm tuyến bằng `add_route` và chèn lỗi bằng `respond_once` / `DROP`.

Dùng:
    fake = FakePlatforms().start()
    platforms.override_base_urls(fake.urls())
    ...
    fake.stop(); platforms.override_base_urls({})
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets as _secrets
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit

PLATFORM_NAMES = ("youtube", "tiktok", "facebook", "instagram")
DROP = object()  # handler trả DROP → đóng kết nối không trả lời (mạng rớt)


@dataclass
class Req:
    method: str
    platform: str
    path: str                       # phần sau "/<nen_tang>", vd. "/token", "/api/channels"
    query: dict[str, str]
    headers: dict[str, str]         # khóa viết thường
    body: bytes
    form: dict[str, str] = field(default_factory=dict)
    json: Any = None
    match: re.Match | None = None

    @property
    def bearer(self) -> str | None:
        h = self.headers.get("authorization", "")
        return h[7:] if h.lower().startswith("bearer ") else None


Response = tuple  # (status, body: dict|list|bytes|str, headers: dict | None) hoặc DROP
Handler = Callable[["FakePlatforms", Req], Any]


def _first(qs: dict[str, list[str]]) -> dict[str, str]:
    return {k: v[0] for k, v in qs.items()}


def s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def hex256(verifier: str) -> str:
    return hashlib.sha256(verifier.encode()).hexdigest()


class FakePlatforms:
    def __init__(self) -> None:
        self.requests: list[Req] = []
        self._routes: list[tuple[str, str, re.Pattern, Handler]] = []
        self._once: list[tuple[str, str, re.Pattern, Any]] = []
        self._lock = threading.Lock()
        # dữ liệu giả, test đổi tùy ý
        self.client = {"youtube": ("yt-client-id-123", "yt-secret"),
                       "tiktok": ("tt-client-key-123", "tt-secret"),
                       "facebook": ("1234567890123", "meta-secret"),
                       "instagram": ("1234567890123", "meta-secret")}
        self.codes: dict[str, dict] = {}          # code → thông tin lúc cấp
        self.youtube_channels = [{"id": "UC_kenh_ma", "snippet": {"title": "Kênh Truyện Ma"}}]
        self.tiktok_user = {"open_id": "tt-open-1", "display_name": "Truyện Ma TikTok"}
        self.meta_pages = [
            {"id": "P1", "name": "Trang Truyện Ma", "access_token": "PAGE-TOKEN-1",
             "instagram_business_account": {"id": "IG1", "username": "truyen_ma"}},
            {"id": "P2", "name": "Trang Phụ", "access_token": "PAGE-TOKEN-2"},
        ]
        self.meta_long_expires_in = 60 * 86400
        self.refresh_ok = {"youtube": True, "tiktok": True}
        self.issued: dict[str, list[str]] = {p: [] for p in PLATFORM_NAMES}  # access token đã cấp
        self._install_oauth_routes()
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _handle(self):
                fake._dispatch(self)

            do_GET = do_POST = do_PUT = do_DELETE = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True

    # ------------------------------------------------------------ vòng đời
    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def urls(self) -> dict[str, dict[str, str]]:
        return {p: {"auth_url": f"{self.base}/{p}/auth", "token_url": f"{self.base}/{p}/token",
                    "api_base": f"{self.base}/{p}/api", "upload_base": f"{self.base}/{p}/upload"}
                for p in PLATFORM_NAMES}

    def start(self) -> "FakePlatforms":
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True,
                         name="fake-platforms").start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # ------------------------------------------------------------ tuyến
    def add_route(self, platform: str, method: str, pattern: str, handler: Handler) -> None:
        """Tuyến thêm sau được ưu tiên (ghi đè tuyến mặc định)."""
        with self._lock:  # an toàn khi test thêm tuyến lúc máy chủ đang phục vụ
            self._routes.insert(0, (platform, method.upper(), re.compile(pattern), handler))

    def respond_once(self, platform: str, method: str, pattern: str, response: Any) -> None:
        """Lần khớp kế tiếp trả `response` ((status, body[, headers]) hoặc DROP) thay cho tuyến."""
        with self._lock:
            self._once.append((platform, method.upper(), re.compile(pattern), response))

    def find(self, platform: str | None = None, method: str | None = None,
             path: str | None = None) -> list[Req]:
        return [r for r in self.requests
                if (platform is None or r.platform == platform)
                and (method is None or r.method == method)
                and (path is None or re.fullmatch(path, r.path))]

    # ------------------------------------------------------------ xử lý
    def _dispatch(self, h: BaseHTTPRequestHandler) -> None:
        parts = urlsplit(h.path)
        segs = parts.path.split("/", 2)  # ["", platform, rest]
        platform = segs[1] if len(segs) > 1 else ""
        sub = "/" + (segs[2] if len(segs) > 2 else "")
        n = int(h.headers.get("Content-Length") or 0)
        body = h.rfile.read(n) if n else b""
        headers = {k.lower(): v for k, v in h.headers.items()}
        req = Req(h.command, platform, sub, _first(parse_qs(parts.query, keep_blank_values=True)),
                  headers, body)
        ctype = headers.get("content-type", "").split(";")[0].strip()
        if ctype == "application/x-www-form-urlencoded":
            req.form = _first(parse_qs(body.decode("utf-8"), keep_blank_values=True))
        elif ctype == "application/json" and body:
            req.json = json.loads(body.decode("utf-8"))
        with self._lock:
            self.requests.append(req)
            resp = None
            for i, (p, m, pat, r) in enumerate(self._once):
                if p == platform and m == h.command and pat.fullmatch(sub):
                    resp = r
                    del self._once[i]
                    break
            routes = list(self._routes)
        if resp is None:
            for p, m, pat, fn in routes:
                mt = pat.fullmatch(sub)
                if p == platform and m == h.command and mt:
                    req.match = mt
                    resp = fn(self, req)
                    break
            else:
                resp = (404, {"error": {"message": f"fake: không có tuyến {h.command} {sub}"}})
        if resp is DROP:
            h.close_connection = True
            try:
                h.connection.shutdown(2)
            except OSError:
                pass
            return
        status, payload, *rest = resp
        extra = rest[0] if rest else None
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            ct = "application/json; charset=UTF-8"
        else:
            data = payload.encode("utf-8") if isinstance(payload, str) else (payload or b"")
            ct = "text/plain; charset=utf-8"
        h.send_response(status)
        h.send_header("Content-Type", ct)
        h.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(data)

    # ------------------------------------------------------------ OAuth mặc định
    def _new_token(self, platform: str, prefix: str) -> str:
        t = f"{prefix}-{_secrets.token_hex(6)}"
        self.issued[platform].append(t)
        return t

    def _install_oauth_routes(self) -> None:
        for p in PLATFORM_NAMES:
            self.add_route(p, "GET", r"/auth", FakePlatforms._auth)
            self.add_route(p, "POST", r"/token", FakePlatforms._token)
        self.add_route("youtube", "GET", r"/api/channels", FakePlatforms._yt_channels)
        self.add_route("tiktok", "GET", r"/api/user/info/", FakePlatforms._tt_user)
        for p in ("facebook", "instagram"):
            self.add_route(p, "GET", r"/api/me/accounts", FakePlatforms._meta_accounts)

    def _auth(self, r: Req):
        """Trang đăng nhập giả: người dùng đồng ý ngay → 302 về redirect_uri kèm code + state."""
        q = r.query
        cid_key = "client_key" if r.platform == "tiktok" else "client_id"
        if q.get(cid_key) != self.client[r.platform][0]:
            return 400, "client sai"
        code = f"code-{r.platform}-{_secrets.token_hex(4)}"
        self.codes[code] = dict(q)
        loc = q["redirect_uri"] + "?" + urlencode({"code": code, "state": q.get("state", "")})
        return 302, b"", {"Location": loc}

    def _token(self, r: Req):
        f, p = r.form, r.platform
        cid, csec = self.client[p]
        bad = (400, {"error": "invalid_grant", "error_description": "Bad Request"})
        if p in ("facebook", "instagram"):
            if f.get("client_id") != cid or f.get("client_secret") != csec:
                return 400, {"error": {"message": "Invalid client", "type": "OAuthException",
                                       "code": 1}}
            if f.get("grant_type") == "fb_exchange_token":
                if f.get("fb_exchange_token") not in self.issued[p]:
                    return 400, {"error": {"message": "Invalid token", "code": 190}}
                return 200, {"access_token": self._new_token(p, "EAALONG"), "token_type": "bearer",
                             "expires_in": self.meta_long_expires_in}
            info = self.codes.pop(f.get("code", ""), None)
            if info is None or info.get("redirect_uri") != f.get("redirect_uri"):
                return 400, {"error": {"message": "Invalid verification code", "code": 100}}
            return 200, {"access_token": self._new_token(p, "EAASHORT"), "token_type": "bearer",
                         "expires_in": 3600}
        key_name = "client_key" if p == "tiktok" else "client_id"
        if f.get(key_name) != cid or f.get("client_secret") != csec:
            return 401, {"error": "invalid_client", "error_description": "Unauthorized"}
        if f.get("grant_type") == "refresh_token":
            if not self.refresh_ok[p] or not f.get("refresh_token"):
                return bad
            out = {"access_token": self._new_token(p, "ACCESS2"), "expires_in": 3600,
                   "token_type": "Bearer"}
            if p == "tiktok":
                out.update(refresh_token=self._new_token(p, "REFRESH2"),
                           refresh_expires_in=180 * 86400, open_id=self.tiktok_user["open_id"])
            return 200, out
        if f.get("grant_type") != "authorization_code":
            return bad
        info = self.codes.pop(f.get("code", ""), None)
        if info is None or info.get("redirect_uri") != f.get("redirect_uri"):
            return bad
        want = hex256 if p == "tiktok" else s256
        if info.get("code_challenge_method") != "S256" \
                or want(f.get("code_verifier", "")) != info.get("code_challenge"):
            return 400, {"error": "invalid_grant", "error_description": "code_verifier sai"}
        out = {"access_token": self._new_token(p, "ACCESS1"), "expires_in": 3599,
               "refresh_token": self._new_token(p, "REFRESH1"), "token_type": "Bearer"}
        if p == "tiktok":
            out.update(open_id=self.tiktok_user["open_id"], refresh_expires_in=180 * 86400,
                       scope=info.get("scope", ""))
        return 200, out

    def _authorized(self, r: Req) -> bool:
        return r.bearer is not None and r.bearer in self.issued[r.platform]

    def _yt_channels(self, r: Req):
        if not self._authorized(r):
            return 401, {"error": {"code": 401, "message": "Invalid Credentials"}}
        return 200, {"items": self.youtube_channels}

    def _tt_user(self, r: Req):
        if not self._authorized(r):
            return 401, {"error": {"code": "access_token_invalid", "message": "invalid token"}}
        fields = r.query.get("fields", "").split(",")
        return 200, {"data": {"user": {k: v for k, v in self.tiktok_user.items() if k in fields}},
                     "error": {"code": "ok", "message": "", "log_id": "x"}}

    def _meta_accounts(self, r: Req):
        if not self._authorized(r) or not r.bearer.startswith("EAALONG"):
            return 400, {"error": {"message": "Invalid OAuth access token", "code": 190}}
        return 200, {"data": self.meta_pages}
