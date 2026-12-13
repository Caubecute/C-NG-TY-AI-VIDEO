"""Máy chủ bảng điều khiển cục bộ (chỉ 127.0.0.1; mở từ xa qua Cloudflare Tunnel bằng --ten-mien). Chạy trong tiến trình `phuc-vu`.
Handler không bao giờ chạy engine: chỉ đổi trạng thái qua `Actions` rồi đánh thức vòng phục vụ."""
from __future__ import annotations

import html
import json
import mimetypes
import os
import socket
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ..actions import Actions, ActionError
from ..diagnostics import inspect_system
from ..engine import Engine
from ..posting import oauth
from ..posting.http import PlatformError
from ..secrets_store import SecretsError, SecretsStore
from ..snapshot import snapshot
from ..store import Store

STATIC_DIR = Path(__file__).resolve().parent / "static"
CHUNK = 64 * 1024
BAD_DATA = "Dữ liệu gửi lên không hợp lệ"
MAX_BODY = 1024 * 1024
# khách ngắt/treo kết nối: không phải lỗi của máy chủ
_CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)

_TYPES = {".mp4": "video/mp4", ".md": "text/plain; charset=utf-8",
          ".txt": "text/plain; charset=utf-8", ".json": "application/json; charset=utf-8",
          ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".mp3": "audio/mpeg", ".png": "image/png",
          ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".srt": "text/plain; charset=utf-8"}


def _content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _TYPES:
        return _TYPES[ext]
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


_PAGE_CSP = ("default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
             "base-uri 'none'; frame-ancestors 'none'")
_PAGE_STYLE = ("body{font-family:system-ui,sans-serif;background:#f4f5f7;color:#1d2433;margin:0}"
               "main{max-width:34rem;margin:4rem auto;background:#fff;padding:2rem;"
               "border-radius:12px;box-shadow:0 2px 12px #0001}"
               "h1{font-size:1.4rem;margin-top:0}.loi h1{color:#b42318}"
               "label{display:block;padding:.5rem 0}button{font:inherit;padding:.5rem 1.2rem;"
               "border:0;border-radius:8px;background:#2563eb;color:#fff;cursor:pointer}"
               "a{color:#2563eb}")


def _page_html(title: str, paras: list[str], extra: str = "", error: bool = False) -> bytes:
    """Trang HTML tối giản cho luồng OAuth; mọi chữ đều được escape."""
    body = "".join(f"<p>{html.escape(p)}</p>" for p in paras)
    doc = ("<!doctype html><html lang=\"vi\"><head><meta charset=\"utf-8\">"
           "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
           f"<title>{html.escape(title)} — Công ty AI</title><style>{_PAGE_STYLE}</style></head>"
           f"<body><main class=\"{'loi' if error else 'ok'}\"><h1>{html.escape(title)}</h1>"
           f"{body}{extra}<p><a href=\"/#tai-khoan\">Về trang Tài khoản</a></p></main>"
           "</body></html>")
    return doc.encode("utf-8")


def _choose_form(platform: str, res: dict) -> str:
    items = res["choose"]
    rows = "".join(
        f"<label><input type=\"checkbox\" name=\"remote_id\" value=\"{html.escape(i['remote_id'])}\""
        f"{' checked' if len(items) == 1 else ''}> {html.escape(i['name'])}</label>"
        for i in items)
    return ("<form method=\"post\" action=\"/oauth/chon\">"
            f"<input type=\"hidden\" name=\"pending_id\" value=\"{html.escape(res['pending_id'])}\">"
            f"{rows}<p><button type=\"submit\">Lưu</button></p></form>")


def _never_run(*_a, **_k):
    raise RuntimeError("web không chạy AI")


class _BadRequest(Exception):
    pass


class _Unsupported(Exception):
    pass


def _parse_range(header: str, size: int) -> tuple[int, int] | None:
    """Trả (đầu, cuối) gồm cả hai đầu; None nếu không hợp lệ/không thỏa mãn được."""
    h = header.strip()
    if not h.lower().startswith("bytes=") or "," in h:
        return None
    a, sep, b = h[6:].strip().partition("-")
    if not sep:
        return None
    try:
        if a == "":
            n = int(b)
            if n <= 0 or size == 0:
                return None
            return max(0, size - n), size - 1
        start = int(a)
        end = int(b) if b != "" else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        return None
    return start, min(end, size - 1)


class _Server(ThreadingHTTPServer):
    """Cửa sổ dòng lệnh của chủ công ty phải yên: khách ngắt kết nối thì im lặng,
    lỗi khác chỉ in một dòng (không traceback)."""

    def __init__(self, *a, **k):
        # Windows: SO_REUSEADDR cho phép hai tiến trình cùng nghe một cổng, nên cổng bận
        # sẽ không bị phát hiện. Tắt nó và đòi quyền dùng riêng cổng.
        self.allow_reuse_address = sys.platform != "win32"
        super().__init__(*a, **k)

    def server_bind(self) -> None:
        excl = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if sys.platform == "win32" and excl is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, excl, 1)
        super().server_bind()

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if exc is None or isinstance(exc, _CLIENT_GONE):
            return
        try:
            print(f"Lỗi máy chủ web: {type(exc).__name__}: {exc}", file=sys.stderr)
        except Exception:
            pass


ACCESS_HEADER = "Cf-Access-Jwt-Assertion"
NO_ACCESS_MSG = ("Chưa bật Cloudflare Access cho tên miền này: bảng điều khiển không có mật khẩu, "
                 "nên chỉ mở qua Tunnel khi đã có Access (xem HUONG_DAN.md mục 14)")
REMOTE_OAUTH_MSG = ("Kết nối tài khoản mạng xã hội chỉ làm được ngay trên máy chạy congty "
                    "(mở http://127.0.0.1:8765 trên máy đó).")


def make_server(company, workers, db_path: Path, wake: threading.Event,
                host: str = "127.0.0.1", port: int = 8765,
                clock=datetime.now, secrets_path: Path | None = None,
                remote_hosts: tuple[str, ...] = ()) -> ThreadingHTTPServer:
    db_path = Path(db_path)
    # Tên miền đi qua Cloudflare Tunnel (`--ten-mien`), ví dụ "congty.tenmien.com".
    remote = frozenset(h.strip().lower() for h in remote_hosts if h and h.strip())
    lock = threading.Lock()  # dùng chung cho mọi request (Actions)

    class Handler(BaseHTTPRequestHandler):
        server_version = "congty"
        timeout = 30  # request treo (Content-Length nói dối) không giữ luồng mãi

        def _hosts(self) -> set[str]:
            port = self.server.server_address[1]
            return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

        def _is_remote(self) -> bool:
            """Yêu cầu tới qua Cloudflare Tunnel (Host là tên miền đã khai báo bằng --ten-mien)."""
            return (self.headers.get("Host") or "").lower() in remote

        def _origins(self) -> set[str]:
            return ({f"http://{h}" for h in self._hosts()} | {f"https://{h}" for h in remote})

        def _host_ok(self) -> bool:
            """Chặn DNS rebinding: chỉ nhận Host là địa chỉ cục bộ đúng cổng, hoặc tên miền
            Tunnel đã khai báo. Qua Tunnel thì bắt buộc có dấu của Cloudflare Access (chốt an
            toàn khi quên bật Access; việc xác thực người dùng là do Access làm)."""
            if self._is_remote():
                if not (self.headers.get(ACCESS_HEADER) or "").strip():
                    self._err(403, NO_ACCESS_MSG)
                    return False
                return True
            if (self.headers.get("Host") or "").lower() not in self._hosts():
                self._err(421, "Host không hợp lệ")
                return False
            return True

        def log_message(self, *a):  # im lặng
            pass

        # ------------------------------------------------------------ helpers
        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _err(self, status: int, msg: str) -> None:
            self._json(status, {"loi": msg})

        def _page(self, status: int, title: str, paras: list[str], extra: str = "",
                  error: bool = False) -> None:
            self._send(status, _page_html(title, paras, extra, error), "text/html; charset=utf-8",
                       {"Content-Security-Policy": _PAGE_CSP, "X-Content-Type-Options": "nosniff",
                        # same-origin (không phải no-referrer): form Lưu vẫn gửi Origin thật
                        "Referrer-Policy": "same-origin"})

        def _page_guard(self, fn) -> None:
            """Như _guard nhưng trả trang HTML (luồng OAuth chạy trong tab trình duyệt)."""
            store = None
            fail = "Chưa kết nối được"
            try:
                try:
                    store, engine, actions = self._ctx()
                    fn(store, actions)
                except oauth.OAuthError as exc:
                    self._page(exc.status, fail, [str(exc)], error=True)
                except PlatformError as exc:
                    advice = ("Chưa lưu gì — kiểm tra mã ứng dụng / quyền trên trang nhà phát "
                              "triển, rồi quay lại trang Tài khoản bấm Thêm tài khoản."
                              if exc.permanent else "Chưa lưu gì — thử lại sau ít phút.")
                    self._page(502, fail, [f"Nền tảng trả lỗi: {exc.message}", advice],
                               error=True)
                except SecretsError as exc:
                    self._page(exc.status, fail, [str(exc)], error=True)
                except ActionError as exc:
                    self._page(exc.status, fail, [str(exc)], error=True)
                except _CLIENT_GONE:
                    self.close_connection = True
                except Exception as exc:  # không lộ traceback; không ghi chi tiết (có thể chứa token)
                    try:
                        if store is not None:
                            store.add_event("error", f"Lỗi kết nối tài khoản: {type(exc).__name__}")
                    except Exception:
                        pass
                    try:
                        self._page(500, "Lỗi máy chủ", [f"Lỗi máy chủ: {type(exc).__name__}"],
                                   error=True)
                    except Exception:
                        pass
            finally:
                if store is not None:
                    store.close()

        def _connected_page(self, res: dict) -> None:
            names = [f"{oauth.NAMES[a['platform']]}: {a['name']}" for a in res["accounts"]]
            self._page(200, "Đã kết nối", ["Đã kết nối " + ", ".join(names) + ".",
                                           "Có thể đóng trang này."])

        def _oauth_get(self, path: str) -> None:
            parts = path.split("/")  # ["", "oauth", nen_tang, hanh_dong]
            if (len(parts) != 4 or parts[2] not in oauth.PLATFORM_NAMES
                    or parts[3] not in ("bat-dau", "callback")):
                return self._err(404, "Không tìm thấy")
            if self.command == "HEAD":  # bắt đầu / callback có tác dụng phụ
                return self._send(405, b"", "text/plain; charset=utf-8", {"Allow": "GET"})
            platform, action = parts[2], parts[3]
            redirect = oauth.redirect_uri(self.server.server_address[1], platform)

            def f(store, actions):
                if action == "bat-dau":
                    url = oauth.start(platform, redirect, store, actions.secrets)
                    return self._send(302, b"", "text/plain; charset=utf-8",
                                      {"Location": url, "Referrer-Policy": "no-referrer"})
                q = {k: v[0] for k, v in
                     parse_qs(urlsplit(self.path).query, keep_blank_values=True).items()}
                res = oauth.finish(platform, q, redirect, store, actions.secrets)
                if "choose" in res:
                    what = "Trang Facebook" if platform == "facebook" else "tài khoản Instagram"
                    return self._page(200, f"Chọn {what}",
                                      [f"Chọn {what} muốn nối với công ty rồi bấm Lưu."],
                                      _choose_form(platform, res))
                self._connected_page(res)

            self._page_guard(f)

        def _oauth_choose(self) -> None:
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/x-www-form-urlencoded":
                return self._page(415, "Chưa kết nối được",
                                  ["Cần gửi biểu mẫu từ trang chọn Trang."], error=True)
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                return self._page(400, "Chưa kết nối được", [BAD_DATA], error=True)
            try:
                form = parse_qs(self.rfile.read(n).decode("utf-8"), keep_blank_values=True)
            except UnicodeDecodeError:
                return self._page(400, "Chưa kết nối được", [BAD_DATA], error=True)
            pending = form.get("pending_id") or [""]
            if len(pending) != 1 or not pending[0]:
                return self._page(400, "Chưa kết nối được", [BAD_DATA], error=True)

            def f(store, actions):
                res = oauth.choose(pending[0], form.get("remote_id") or [], store, actions.secrets)
                self._connected_page(res)

            self._page_guard(f)

        def _ctx(self):
            store = Store(db_path)
            engine = Engine(company, workers, store, runner=_never_run, clock=clock)
            secrets = SecretsStore(secrets_path) if secrets_path is not None else None
            return store, engine, Actions(engine, store, wake, lock, secrets=secrets,
                                          port=self.server.server_address[1])

        def _guard(self, fn) -> None:
            store = None
            try:
                try:
                    store, engine, actions = self._ctx()
                    fn(store, engine, actions)
                except ActionError as exc:
                    self._err(exc.status, str(exc))
                except SecretsError as exc:  # thông báo rõ: tệp nào, phải làm gì
                    self._err(exc.status, str(exc))
                except _BadRequest:
                    self._err(400, BAD_DATA)
                except _CLIENT_GONE:
                    self.close_connection = True  # khách đã đi/treo: im lặng, không gửi 500
                except Exception as exc:  # không bao giờ lộ traceback ra ngoài
                    try:
                        if store is not None:
                            store.add_event("error", f"Lỗi máy chủ web: {type(exc).__name__}: {exc}")
                    except Exception:
                        pass
                    try:
                        self._err(500, f"Lỗi máy chủ: {type(exc).__name__}")
                    except Exception:
                        pass
            finally:
                if store is not None:
                    store.close()

        # ------------------------------------------------------------ GET
        def do_GET(self) -> None:
            if not self._host_ok():
                return
            path = urlsplit(self.path).path
            if path == "/":
                return self._static("index.html")
            if path.startswith("/static/"):
                name = unquote(path[len("/static/"):])
                return self._static(name)
            if path == "/api/lich":
                return self._guard(lambda store, engine, actions: self._json(200, actions.lich()))
            if path == "/api/kiem-tra":
                return self._guard(lambda store, engine, actions: self._json(200, inspect_system(engine)))
            if path == "/api/trang-thai":
                def f(store, engine, actions):
                    self._json(200, snapshot(engine, store, clock()))
                return self._guard(f)
            if path == "/api/tai-khoan":
                return self._guard(lambda store, engine, actions: self._json(200, actions.tai_khoan()))
            if path == "/api/bai-dang":
                def f(store, engine, actions):
                    q = parse_qs(urlsplit(self.path).query)
                    status = (q.get("status") or [""])[0] or None
                    pid_text = (q.get("pid") or [""])[0]
                    pid = self._pid(pid_text) if pid_text else None
                    self._json(200, actions.bai_dang(status, pid))
                return self._guard(f)
            if path.startswith("/api/du-an/"):
                def f(store, engine, actions):
                    pid = self._pid(path[len("/api/du-an/"):])
                    self._json(200, actions.chi_tiet(pid))
                return self._guard(f)
            if path.startswith("/tep/"):
                return self._guard(lambda store, engine, actions: self._file(store, engine, path))
            if path.startswith("/oauth/") and self._is_remote():
                return self._page(403, "Kết nối tài khoản trên máy",
                                  [REMOTE_OAUTH_MSG], error=True)
            if path.startswith("/oauth/"):
                return self._oauth_get(path)
            self._err(404, "Không tìm thấy")

        do_HEAD = do_GET

        @staticmethod
        def _pid(text: str) -> int:
            if not text.isascii() or not text.isdigit():
                raise ActionError("Không tìm thấy dự án", 404)
            return int(text)

        def _static(self, name: str) -> None:
            if (not name or "/" in name or "\\" in name or name in (".", "..")
                    or "\x00" in name):
                return self._err(404, "Không tìm thấy")
            f = STATIC_DIR / name
            try:
                data = f.read_bytes() if f.is_file() else None
            except OSError:
                data = None
            if data is None:
                return self._err(404, "Không tìm thấy")
            self._send(200, data, _content_type(f))

        def _file(self, store: Store, engine: Engine, path: str) -> None:
            parts = path.split("/")  # ["", "tep", pid, *rel]
            if len(parts) < 4:
                return self._err(404, "Không tìm thấy")
            try:
                pid = self._pid(parts[2])
                p = store.get_project(pid)
            except (ActionError, KeyError):
                return self._err(404, "Không tìm thấy")
            if p.company_id != engine.company.id or not p.folder:
                return self._err(404, "Không tìm thấy")
            segs = [unquote(s) for s in parts[3:]]
            for s in segs:
                if (s in ("", ".", "..") or "/" in s or "\\" in s or "\x00" in s
                        or ":" in s):
                    return self._err(404, "Không tìm thấy")
            try:
                folder = Path(p.folder).resolve()
                target = folder.joinpath(*segs).resolve()
                if (not target.is_relative_to(folder) or not target.is_file()
                        or any(s.lower().startswith(("_tam", "_dung_", "_tien_do.", "_giong"))
                               for s in target.relative_to(folder).parts)):
                    return self._err(404, "Không tìm thấy")
                size = target.stat().st_size
                f = open(target, "rb")
            except (OSError, ValueError):
                return self._err(404, "Không tìm thấy")
            with f:
                ctype = _content_type(target)
                rng = self.headers.get("Range")
                if rng:
                    r = _parse_range(rng, size)
                    if r is None:
                        return self._send(416, b"", "text/plain; charset=utf-8",
                                          {"Content-Range": f"bytes */{size}",
                                           "Accept-Ranges": "bytes"})
                    start, end = r
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                else:
                    start, end = 0, size - 1
                    self.send_response(200)
                length = max(0, end - start + 1)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                # tệp do AI sinh (.html/.svg) không được chạy cùng origin với bảng điều khiển
                self.send_header("Content-Security-Policy", "sandbox")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if self.command == "HEAD":
                    return
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(CHUNK, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except OSError:
                        # trình duyệt tạm dừng/đóng video giữa chừng (kể cả hết thời gian ghi):
                        # phản hồi đã gửi dở nên chỉ đóng kết nối, không ghi lỗi
                        self.close_connection = True
                        return
                    left -= len(chunk)

        # ------------------------------------------------------------ POST
        def _body(self) -> dict:
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                raise _Unsupported()
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise _BadRequest() from None
            if n < 0 or n > MAX_BODY:
                raise _BadRequest()
            try:
                data = json.loads(self.rfile.read(n).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise _BadRequest() from None
            if not isinstance(data, dict):
                raise _BadRequest()
            return data

        @staticmethod
        def _int(d: dict, key: str, required: bool = True) -> int | None:
            v = d.get(key)
            if v is None and not required:
                return None
            if isinstance(v, bool) or not isinstance(v, int):
                raise _BadRequest()
            return v

        @staticmethod
        def _opt_str(d: dict, key: str) -> str | None:
            v = d.get(key)
            if v is None:
                return None
            if not isinstance(v, str):
                raise _BadRequest()
            return v

        @staticmethod
        def _req_str(d: dict, key: str) -> str:
            v = d.get(key)
            if not isinstance(v, str):
                raise _BadRequest()
            return v

        @staticmethod
        def _req_bool(d: dict, key: str) -> bool:
            v = d.get(key)
            if not isinstance(v, bool):
                raise _BadRequest()
            return v

        @staticmethod
        def _opt_bool(d: dict, key: str) -> bool | None:
            v = d.get(key)
            if v is not None and not isinstance(v, bool):
                raise _BadRequest()
            return v

        @staticmethod
        def _opt_num(d: dict, key: str) -> float | None:
            v = d.get(key)
            if v is None:
                return None
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise _BadRequest()
            return float(v)

        def do_POST(self) -> None:
            if not self._host_ok():
                return
            origin = self.headers.get("Origin")
            if origin is not None and origin.lower() not in self._origins():
                return self._err(403, "Nguồn gửi không hợp lệ")
            path = urlsplit(self.path).path
            if path == "/oauth/chon" and self._is_remote():
                return self._err(403, REMOTE_OAUTH_MSG)
            if path == "/oauth/chon":  # biểu mẫu cùng nguồn: nơi DUY NHẤT nhận form-urlencoded
                # form HTML gửi được từ mọi trang: bắt buộc bằng chứng cùng nguồn
                # (Origin đúng — đã kiểm ở trên — hoặc, khi thiếu Origin, Sec-Fetch-Site)
                if origin is None and \
                        (self.headers.get("Sec-Fetch-Site") or "").lower() != "same-origin":
                    return self._err(403, "Nguồn gửi không hợp lệ")
                return self._oauth_choose()
            routes = {"/api/lich", "/api/giao", "/api/giao-lo", "/api/duyet", "/api/dung-lai", "/api/bo", "/api/thu-lai", "/api/mo",
                      "/api/cai-dat", "/api/tai-khoan/ung-dung", "/api/tai-khoan/go",
                      "/api/tai-khoan/tu-dong", "/api/tai-khoan/kiem-duyet", "/api/dang",
                      "/api/bai-dang/thu-lai", "/api/bai-dang/da-dang", "/api/bai-dang/huy"}
            if path not in routes:
                return self._err(404, "Không tìm thấy")
            try:
                d = self._body()
            except _Unsupported:
                return self._err(415, "Cần gửi dữ liệu dạng application/json")
            except _BadRequest:
                return self._err(400, BAD_DATA)

            def f(store, engine, actions):
                if path == "/api/giao":
                    yc = d.get("yeu_cau")
                    if not isinstance(yc, str):
                        raise _BadRequest()
                    out = actions.giao(yc, self._opt_str(d, "che_do"))
                elif path == "/api/giao-lo":
                    out = actions.giao_lo(self._req_str(d, "yeu_cau"), self._opt_str(d, "che_do"))
                elif path == "/api/duyet":
                    out = actions.duyet(self._int(d, "pid"), self._int(d, "chon", False),
                                        self._opt_str(d, "gop_y"))
                elif path == "/api/dung-lai":
                    out = actions.dung_lai(self._int(d, "pid"), self._req_str(d, "ten"),
                                           self._opt_str(d, "giong"), self._opt_str(d, "toc_do"),
                                           self._opt_bool(d, "tat_nhac") or False)
                elif path == "/api/bo":
                    out = actions.bo(self._int(d, "pid"))
                elif path == "/api/thu-lai":
                    out = actions.thu_lai(self._int(d, "pid"))
                elif path == "/api/tai-khoan/ung-dung":
                    out = actions.luu_ung_dung(self._req_str(d, "nen_tang"),
                                               self._req_str(d, "client_id"),
                                               self._req_str(d, "client_secret"))
                elif path == "/api/tai-khoan/go":
                    out = actions.go_tai_khoan(self._int(d, "id"))
                elif path == "/api/tai-khoan/tu-dong":
                    out = actions.tu_dong(self._int(d, "id"), self._req_bool(d, "bat"))
                elif path == "/api/tai-khoan/kiem-duyet":
                    out = actions.kiem_duyet(self._req_str(d, "nen_tang"), self._req_bool(d, "bat"))
                elif path == "/api/dang":
                    ids = d.get("account_ids")
                    if not isinstance(ids, list) or any(
                            isinstance(i, bool) or not isinstance(i, int) for i in ids):
                        raise _BadRequest()
                    out = actions.dang(self._int(d, "pid"), ids)
                elif path == "/api/bai-dang/thu-lai":
                    out = actions.thu_lai_bai(self._int(d, "id"))
                elif path == "/api/bai-dang/da-dang":
                    out = actions.danh_dau_da_dang(self._int(d, "id"), self._opt_str(d, "url"))
                elif path == "/api/bai-dang/huy":
                    out = actions.huy_bai(self._int(d, "id"))
                elif path == "/api/lich":
                    if self._opt_bool(d, "reset"):
                        out = actions.luu_lich(reset=True)
                    else:
                        out = actions.luu_lich(self._req_str(d, "times"),
                                              self._req_str(d, "quiet_hours"),
                                              self._req_str(d, "request"),
                                              self._req_bool(d, "final_review"))
                elif path == "/api/cai-dat":
                    out = actions.cai_dat(
                        self._opt_str(d, "default_mode"),
                        self._opt_bool(d, "schedule_enabled"),
                        music_enabled=self._opt_bool(d, "music_enabled"),
                        music_volume_db=self._opt_num(d, "music_volume_db"),
                        khoang_cach_dang_gio=self._opt_num(d, "khoang_cach_dang_gio"))
                else:  # /api/mo
                    pid = self._int(d, "pid")
                    p = actions._project(pid)
                    if not p.folder or not Path(p.folder).is_dir():
                        raise ActionError("Dự án chưa có thư mục", 404)
                    folder = Path(p.folder)
                    if sys.platform == "win32":
                        os.startfile(folder)  # type: ignore[attr-defined]
                    out = {"path": str(folder)}
                self._json(200, out)

            self._guard(f)

    return _Server((host, port), Handler)


def start_in_thread(server: ThreadingHTTPServer) -> threading.Thread:
    t = threading.Thread(target=server.serve_forever, daemon=True, name="congty-web")
    t.start()
    return t
