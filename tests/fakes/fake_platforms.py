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
import email.parser
import email.policy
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
        # ---- tải lên (Task 6): test đổi tùy ý
        self.uploads: dict[str, dict] = {}        # phiên tải lên → {"data": bytearray, ...}
        self.tiktok_privacy_options = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]
        self.tiktok_username = "truyen_ma_tt"
        # trạng thái trả lần lượt (giữ phần tử cuối mãi)
        self.tiktok_status_seq = ["PROCESSING_UPLOAD", "PUBLISH_COMPLETE"]
        self.tiktok_fail_reason = ""
        self.tiktok_post_ids: list[int] = []      # publicaly_available_post_id khi xong
        self.ig_status_seq = ["IN_PROGRESS", "FINISHED"]
        self.ig_status_text = ""
        self.fb_transfer_chunk = 4 * 1024 * 1024  # Graph tự chọn cỡ khúc (start/end_offset)
        # trạng thái Reels sau finish (GET /{video_id}?fields=status), giữ phần tử cuối mãi
        self.fb_reel_status_seq = [
            {"video_status": "processing", "publishing_phase": {"status": "in_progress"}},
            {"video_status": "ready", "publishing_phase": {"status": "complete",
                                                           "publish_status": "published"}}]
        self._seq = 0
        self._install_oauth_routes()
        self._install_upload_routes()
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
        out = {p: {"auth_url": f"{self.base}/{p}/auth", "token_url": f"{self.base}/{p}/token",
                   "api_base": f"{self.base}/{p}/api", "upload_base": f"{self.base}/{p}/upload"}
               for p in PLATFORM_NAMES}
        for p in ("facebook", "instagram"):
            out[p]["rupload_base"] = f"{self.base}/{p}/rupload"
        return out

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


    # ------------------------------------------------------------ tải lên (Task 6)
    def _install_upload_routes(self) -> None:
        F = FakePlatforms
        self.add_route("youtube", "POST", r"/upload/videos", F._yt_init)
        self.add_route("youtube", "PUT", r"/upload/videos", F._yt_put)
        self.add_route("tiktok", "POST", r"/api/post/publish/creator_info/query/", F._tt_creator)
        self.add_route("tiktok", "POST", r"/api/post/publish/video/init/", F._tt_init)
        self.add_route("tiktok", "PUT", r"/upload-video/([^/]+)", F._tt_put)
        self.add_route("tiktok", "POST", r"/api/post/publish/status/fetch/", F._tt_status)
        self.add_route("facebook", "POST", r"/api/([^/]+)/video_reels", F._fb_reels)
        self.add_route("facebook", "POST", r"/upload/([^/]+)/videos", F._fb_page_video)
        self.add_route("facebook", "GET", r"/api/([^/]+)", F._fb_get)
        for p in ("facebook", "instagram"):
            self.add_route(p, "POST", r"/rupload/(video-upload|ig-api-upload)/([^/]+)/([^/]+)",
                           F._rupload)
        self.add_route("instagram", "POST", r"/api/([^/]+)/media", F._ig_create)
        self.add_route("instagram", "POST", r"/api/([^/]+)/media_publish", F._ig_publish)
        self.add_route("instagram", "GET", r"/api/([^/]+)", F._ig_get)

    def _next_id(self, prefix: str) -> str:
        with self._lock:
            self._seq += 1
            return f"{prefix}{self._seq}"

    def bytes_of(self, session: str) -> bytes:
        return bytes(self.uploads[session]["data"])

    @staticmethod
    def _range(h: str) -> tuple[int, int, int] | None:
        m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", h or "")
        return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]

    # ---- YouTube resumable
    def _yt_init(self, r: Req):
        if not self._authorized(r):
            return 401, {"error": {"code": 401, "message": "Invalid Credentials"}}
        if r.query.get("uploadType") != "resumable" or r.query.get("part") != "snippet,status":
            return 400, {"error": {"code": 400, "message": "fake: query sai"}}
        size = int(r.headers.get("x-upload-content-length") or -1)
        if size <= 0 or not r.headers.get("x-upload-content-type"):
            return 400, {"error": {"code": 400, "message": "fake: thiếu X-Upload-Content-*"}}
        sid = self._next_id("yts")
        self.uploads[sid] = {"data": bytearray(), "size": size, "meta": r.json}
        loc = f"{self.base}/youtube/upload/videos?uploadType=resumable&upload_id={sid}"
        return 200, b"", {"Location": loc}

    def _yt_put(self, r: Req):
        if not self._authorized(r):
            return 401, {"error": {"code": 401, "message": "Invalid Credentials"}}
        up = self.uploads.get(r.query.get("upload_id", ""))
        if up is not None and r.headers.get("content-range") == f"bytes */{up['size']}":
            if not r.body and "video" in up:  # hỏi trạng thái phiên
                return 201, up["video"]
            if not r.body:
                rng_h = {"Range": f"bytes=0-{len(up['data']) - 1}"} if up["data"] else {}
                return 308, b"", rng_h
        rng = self._range(r.headers.get("content-range", ""))
        if up is None or rng is None:
            return 404, {"error": {"code": 404, "message": "fake: phiên không có"}}
        first, last, total = rng
        if first != len(up["data"]) or total != up["size"] or last - first + 1 != len(r.body):
            return 400, {"error": {"code": 400, "message": "fake: Content-Range sai"}}
        up["data"] += r.body
        if len(up["data"]) < total:
            return 308, b"", {"Range": f"bytes=0-{len(up['data']) - 1}"}
        vid = self._next_id("ytvid")
        up["video_id"] = vid
        up["video"] = {"kind": "youtube#video", "id": vid, **(up["meta"] or {})}
        return 201, up["video"]

    # ---- TikTok
    def _tt_err(self, status: int, code: str, msg: str = ""):
        return status, {"error": {"code": code, "message": msg, "log_id": "x"}}

    def _tt_creator(self, r: Req):
        if not self._authorized(r):
            return self._tt_err(401, "access_token_invalid", "invalid token")
        return 200, {"data": {"creator_username": self.tiktok_username,
                              "creator_nickname": "Truyện Ma",
                              "privacy_level_options": list(self.tiktok_privacy_options),
                              "comment_disabled": False, "duet_disabled": False,
                              "stitch_disabled": True, "max_video_post_duration_sec": 600},
                     "error": {"code": "ok", "message": "", "log_id": "x"}}

    def _tt_init(self, r: Req):
        if not self._authorized(r):
            return self._tt_err(401, "access_token_invalid", "invalid token")
        j = r.json or {}
        post, src = j.get("post_info") or {}, j.get("source_info") or {}
        if post.get("privacy_level") not in self.tiktok_privacy_options:
            return self._tt_err(403, "privacy_level_option_mismatch", "privacy sai")
        size, chunk, count = (src.get("video_size"), src.get("chunk_size"),
                              src.get("total_chunk_count"))
        if src.get("source") != "FILE_UPLOAD" or not all(isinstance(x, int) for x in
                                                         (size, chunk, count)):
            return self._tt_err(400, "invalid_param", "source_info sai")
        mb5, mb64 = 5 * 1000 * 1000, 64 * 1000 * 1000
        ok = (count == max(1, size // chunk) and 1 <= count <= 1000
              and (chunk == size if size < mb5 else mb5 <= chunk <= mb64)
              and size - chunk * (count - 1) <= 128 * 1000 * 1000)
        if not ok:
            return self._tt_err(400, "invalid_param", "chunk sai")
        pid = self._next_id("v_pub_file~")
        self.uploads[pid] = {"data": bytearray(), "size": size, "chunk": chunk, "count": count,
                             "post_info": post, "status_seq": list(self.tiktok_status_seq)}
        return 200, {"data": {"publish_id": pid,
                              "upload_url":
                                  f"{self.base}/tiktok/upload-video/{pid}?upload_token=u"},
                     "error": {"code": "ok", "message": "", "log_id": "x"}}

    def _tt_put(self, r: Req):
        up = self.uploads.get(r.match.group(1))
        rng = self._range(r.headers.get("content-range", ""))
        if up is None:
            return 404, b""
        if rng is None or r.headers.get("content-type") != "video/mp4":
            return 400, b""
        first, last, total = rng
        idx = len(up["data"]) // up["chunk"]
        want = up["size"] - first if idx == up["count"] - 1 else up["chunk"]
        if first != len(up["data"]) or total != up["size"] or last - first + 1 != len(r.body) \
                or len(r.body) != want:
            return 416, b""
        up["data"] += r.body
        done = len(up["data"]) == total
        rng = f"bytes 0-{len(up['data']) - 1}/{total}"
        return (201 if done else 206), b"", {"Content-Range": rng}

    def _tt_status(self, r: Req):
        if not self._authorized(r):
            return self._tt_err(401, "access_token_invalid", "invalid token")
        up = self.uploads.get((r.json or {}).get("publish_id", ""))
        if up is None:
            return self._tt_err(400, "invalid_publish_id", "không có")
        seq = up["status_seq"]
        st = seq.pop(0) if len(seq) > 1 else seq[0]
        data = {"status": st, "uploaded_bytes": len(up["data"])}
        if st == "FAILED":
            data["fail_reason"] = self.tiktok_fail_reason
        if st == "PUBLISH_COMPLETE":
            data["publicaly_available_post_id"] = list(self.tiktok_post_ids)
        return 200, {"data": data, "error": {"code": "ok", "message": "", "log_id": "x"}}

    # ---- Meta (Facebook / Instagram)
    def _graph_authorized(self, r: Req) -> bool:
        return self._authorized(r)

    def _graph_err(self, msg: str = "Invalid OAuth access token", code: int = 190):
        return 400, {"error": {"message": msg, "type": "OAuthException", "code": code}}

    def _fields(self, r: Req) -> dict[str, str]:
        return {**r.query, **r.form}

    def _fb_reels(self, r: Req):
        if not self._graph_authorized(r):
            return self._graph_err()
        f, page = self._fields(r), r.match.group(1)
        if f.get("upload_phase") == "start":
            vid = self._next_id("fbreel")
            self.uploads[vid] = {"data": bytearray(), "page": page, "kind": "reel"}
            return 200, {"video_id": vid,
                         "upload_url": f"https://rupload.facebook.com/video-upload/v25.0/{vid}"}
        if f.get("upload_phase") == "finish":
            up = self.uploads.get(f.get("video_id", ""))
            if up is None or not up.get("complete"):
                return self._graph_err("fake: chưa tải xong", 100)
            up["finish"] = f
            up["status_seq"] = [dict(x) for x in self.fb_reel_status_seq]
            return 200, {"success": True}
        return self._graph_err("fake: upload_phase sai", 100)

    def _fb_get(self, r: Req):
        if not self._graph_authorized(r):
            return self._graph_err()
        up = self.uploads.get(r.match.group(1))
        if up is None or "status_seq" not in up or r.query.get("fields") != "status":
            return self._graph_err("fake: không có đối tượng", 100)
        seq = up["status_seq"]
        return 200, {"id": r.match.group(1), "status": seq.pop(0) if len(seq) > 1 else seq[0]}

    def _rupload(self, r: Req):
        kind, ver, vid = r.match.groups()
        up = self.uploads.get(vid)
        auth = r.headers.get("authorization", "")
        if up is None:
            return 400, {"debug_info": {"retriable": False, "type": "NotFound",
                                        "message": "fake: không có phiên"}}
        if not auth.startswith("OAuth ") or auth[6:] not in self.issued[r.platform]:
            return 401, {"debug_info": {"retriable": False, "type": "AuthError",
                                        "message": "fake: thiếu OAuth"}}
        want_kind = "ig-api-upload" if r.platform == "instagram" else "video-upload"
        if kind != want_kind or r.headers.get("offset") != "0" \
                or r.headers.get("file_size") != str(len(r.body)):
            return 400, {"debug_info": {"retriable": False, "type": "BadRequest",
                                        "message": "fake: header sai"}}
        up["data"] += r.body
        up["complete"] = True
        up["version"] = ver
        return 200, {"success": True, "message": "Upload successful."}

    def _fb_page_video(self, r: Req):
        if not self._graph_authorized(r):
            return self._graph_err()
        page = r.match.group(1)
        ctype = r.headers.get("content-type", "")
        if ctype.startswith("multipart/form-data"):
            msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                f"Content-Type: {ctype}\r\n\r\n".encode() + r.body)
            f, chunk = {}, None
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if name == "video_file_chunk":
                    chunk = part.get_payload(decode=True)
                else:
                    f[name] = part.get_payload(decode=True).decode("utf-8")
        else:
            f, chunk = self._fields(r), None
        phase = f.get("upload_phase")
        if phase == "start":
            size = int(f.get("file_size") or 0)
            if size <= 0:
                return self._graph_err("fake: thiếu file_size", 100)
            vid, sid = self._next_id("fbvid"), self._next_id("sess")
            self.uploads[sid] = {"data": bytearray(), "size": size, "page": page, "video_id": vid}
            return 200, {"video_id": vid, "upload_session_id": sid, "start_offset": "0",
                         "end_offset": str(min(size, self.fb_transfer_chunk))}
        up = self.uploads.get(f.get("upload_session_id", ""))
        if up is None:
            return self._graph_err("fake: phiên không có", 100)
        if phase == "transfer":
            start = int(f.get("start_offset", "-1"))
            end = min(up["size"], start + self.fb_transfer_chunk)
            if chunk is None or start != len(up["data"]) or len(chunk) != end - start:
                return self._graph_err("fake: khúc sai", 100)
            up["data"] += chunk
            nxt = len(up["data"])
            return 200, {"start_offset": str(nxt),
                         "end_offset": str(min(up["size"], nxt + self.fb_transfer_chunk))}
        if phase == "finish":
            if len(up["data"]) != up["size"]:
                return self._graph_err("fake: chưa đủ", 100)
            up["finish"] = f
            return 200, {"success": True}
        return self._graph_err("fake: upload_phase sai", 100)

    def _ig_create(self, r: Req):
        if not self._graph_authorized(r):
            return self._graph_err()
        f = self._fields(r)
        if f.get("media_type") != "REELS" or f.get("upload_type") != "resumable":
            return self._graph_err("fake: tham số sai", 100)
        cid = self._next_id("igc")
        self.uploads[cid] = {"data": bytearray(), "ig": r.match.group(1), "create": f,
                             "status_seq": list(self.ig_status_seq)}
        return 200, {"id": cid,
                     "uri": f"https://rupload.facebook.com/ig-api-upload/v25.0/{cid}"}

    def _ig_get(self, r: Req):
        if not self._graph_authorized(r):
            return self._graph_err()
        oid = r.match.group(1)
        up = self.uploads.get(oid)
        if up is not None and "status_seq" in up:
            seq = up["status_seq"]
            st = seq.pop(0) if len(seq) > 1 else seq[0]
            if not up.get("complete") and st != "ERROR":
                st = "IN_PROGRESS"
            return 200, {"id": oid, "status_code": st, "status": self.ig_status_text or st}
        for c in self.uploads.values():
            if c.get("media_id") == oid:
                return 200, {"id": oid, "permalink": f"https://www.instagram.com/reel/{oid}/"}
        return self._graph_err("fake: không có đối tượng", 100)

    def _ig_publish(self, r: Req):
        if not self._graph_authorized(r):
            return self._graph_err()
        up = self.uploads.get(self._fields(r).get("creation_id", ""))
        if up is None or not up.get("complete"):
            return self._graph_err("fake: container chưa sẵn sàng", 9007)
        up["media_id"] = self._next_id("igm")
        return 200, {"id": up["media_id"]}
