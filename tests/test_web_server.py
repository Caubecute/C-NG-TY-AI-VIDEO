import http.client
import json
import threading
from pathlib import Path

import pytest

from congty.web.server import make_server, start_in_thread
from test_engine import env  # noqa: F401


@pytest.fixture
def srv(env):
    wake = threading.Event()
    server = make_server(env.company, env.workers, env.store.db_path, wake, port=0,
                         clock=env.clock)
    start_in_thread(server)
    env.wake = wake
    env.port = server.server_address[1]
    yield env
    server.shutdown()
    server.server_close()


def req(e, method, path, body=None, headers=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", e.port, timeout=10)
    h = dict(headers or {})
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


def jreq(e, method, path, body=None):
    st, h, b = req(e, method, path, body)
    return st, json.loads(b)


def make_project_with_file(e, name="a.bin", data=b"x" * 1000):
    pid = e.engine.start("truyện", "step")
    folder = e.tmp / "proj"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(data)
    (e.tmp / "workers.yaml").write_text("secret", encoding="utf-8")
    e.store.set_project(pid, folder=str(folder))
    return pid, folder


def test_status_json(srv):
    st, h, b = req(srv, "GET", "/api/trang-thai")
    assert st == 200
    assert h["Cache-Control"] == "no-store"
    assert "application/json" in h["Content-Type"]
    data = json.loads(b)
    assert data["company"]["id"] == srv.company.id and "workers" in data


def test_giao_then_status_shows_project(srv):
    st, r = jreq(srv, "POST", "/api/giao", {"yeu_cau": "truyện ma", "che_do": None})
    assert st == 200 and srv.wake.is_set()
    _, data = jreq(srv, "GET", "/api/trang-thai")
    assert [p["request"] for p in data["projects"]] == ["truyện ma"]
    st, d = jreq(srv, "GET", f"/api/du-an/{r['pid']}")
    assert st == 200 and d["project"]["id"] == r["pid"]


def test_post_requires_json_content_type(srv):
    st, h, b = req(srv, "POST", "/api/giao", raw=b"yeu_cau=x",
                   headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert st == 415
    st, h, b = req(srv, "POST", "/api/giao", raw=b"{}")
    assert st == 415


def test_bad_json_and_missing_fields(srv):
    st, h, b = req(srv, "POST", "/api/giao", raw=b"{nope",
                   headers={"Content-Type": "application/json"})
    assert st == 400 and json.loads(b)["loi"] == "Dữ liệu gửi lên không hợp lệ"
    st, r = jreq(srv, "POST", "/api/duyet", {"chon": 1})
    assert st == 400 and r["loi"] == "Dữ liệu gửi lên không hợp lệ"
    st, r = jreq(srv, "POST", "/api/giao", {"yeu_cau": 5})
    assert st == 400


def test_action_error_codes(srv):
    st, r = jreq(srv, "POST", "/api/giao", {"yeu_cau": "a", "che_do": "step"})
    pid = r["pid"]
    st, r = jreq(srv, "POST", "/api/duyet", {"pid": pid, "chon": 1})
    assert st == 409 and r["loi"]
    st, r = jreq(srv, "POST", "/api/duyet", {"pid": 999})
    assert st == 404
    st, r = jreq(srv, "POST", "/api/giao", {"yeu_cau": " "})
    assert st == 400


def test_unknown_route_and_500(srv, monkeypatch):
    assert req(srv, "GET", "/nope")[0] == 404
    assert req(srv, "POST", "/api/nope", {})[0] == 404
    from congty import actions

    def boom(self, *a, **k):
        raise KeyError("x")
    monkeypatch.setattr(actions.Actions, "cai_dat", boom)
    st, r = jreq(srv, "POST", "/api/cai-dat", {"default_mode": "auto"})
    assert st == 500 and r["loi"] == "Lỗi máy chủ: KeyError"
    assert "Traceback" not in json.dumps(r)
    assert any(e.kind == "error" for e in srv.store.events())


def test_cai_dat(srv):
    st, r = jreq(srv, "POST", "/api/cai-dat",
                 {"default_mode": "auto", "schedule_enabled": False})
    assert st == 200 and r["default_mode"] == "auto" and r["schedule_enabled"] is False


def test_cai_dat_music_and_spacing(srv):
    st, r = jreq(srv, "POST", "/api/cai-dat",
                 {"music_enabled": False, "music_volume_db": -24.5, "khoang_cach_dang_gio": 6})
    assert st == 200
    assert r["music_enabled"] is False and r["music_volume_db"] == -24.5
    assert r["khoang_cach_dang_gio"] == 6.0
    _, data = jreq(srv, "GET", "/api/trang-thai")
    s = data["settings"]
    assert s["music_enabled"] is False and s["music_volume_db"] == -24.5
    assert s["khoang_cach_dang_gio"] == 6.0


def test_cai_dat_validation(srv):
    st, r = jreq(srv, "POST", "/api/cai-dat", {"music_volume_db": -41})
    assert st == 400 and r["loi"] == "Âm lượng nhạc phải từ -40 đến 0 dB"
    st, r = jreq(srv, "POST", "/api/cai-dat", {"khoang_cach_dang_gio": 49})
    assert st == 400 and "0 đến 48" in r["loi"]
    for body in ({"music_enabled": "1"}, {"music_enabled": 1}, {"music_volume_db": "-10"},
                 {"music_volume_db": True}, {"khoang_cach_dang_gio": "3"},
                 {"schedule_enabled": "x"}):
        st, r = jreq(srv, "POST", "/api/cai-dat", body)
        assert st == 400 and r["loi"] == "Dữ liệu gửi lên không hợp lệ", body
    for key in ("music_enabled", "music_volume_db", "khoang_cach_dang_gio"):
        assert srv.store.get_setting(key) is None


def test_file_serving_traversal_blocked(srv):
    pid, folder = make_project_with_file(srv)
    assert req(srv, "GET", f"/tep/{pid}/a.bin")[0] == 200
    for p in (f"/tep/{pid}/../../workers.yaml", f"/tep/{pid}/%2e%2e/workers.yaml",
              f"/tep/{pid}/%2e%2e/x", f"/tep/{pid}//etc/passwd",
              f"/tep/{pid}/%2Fetc%2Fpasswd", f"/tep/{pid}/..%5Cworkers.yaml",
              f"/tep/{pid}/sub/../a.bin", f"/tep/{pid}/", f"/tep/999/a.bin",
              f"/tep/abc/a.bin"):
        assert req(srv, "GET", p)[0] == 404, p


def test_content_types(srv):
    pid, folder = make_project_with_file(srv, "v.mp4")
    (folder / "n.md").write_text("# xin chào", encoding="utf-8")
    assert req(srv, "GET", f"/tep/{pid}/v.mp4")[1]["Content-Type"] == "video/mp4"
    assert req(srv, "GET", f"/tep/{pid}/n.md")[1]["Content-Type"] == "text/plain; charset=utf-8"


def test_range_request(srv):
    data = bytes(range(250)) * 4
    pid, _ = make_project_with_file(srv, "v.mp4", data)
    st, h, b = req(srv, "GET", f"/tep/{pid}/v.mp4", headers={"Range": "bytes=100-199"})
    assert st == 206 and len(b) == 100 and b == data[100:200]
    assert h["Content-Range"] == "bytes 100-199/1000" and h["Accept-Ranges"] == "bytes"
    st, h, b = req(srv, "GET", f"/tep/{pid}/v.mp4", headers={"Range": "bytes=900-"})
    assert st == 206 and b == data[900:] and h["Content-Range"] == "bytes 900-999/1000"
    st, h, b = req(srv, "GET", f"/tep/{pid}/v.mp4", headers={"Range": "bytes=2000-"})
    assert st == 416
    st, h, b = req(srv, "GET", f"/tep/{pid}/v.mp4", headers={"Range": "bytes=5-2"})
    assert st == 416
    st, h, b = req(srv, "GET", f"/tep/{pid}/v.mp4")
    assert st == 200 and len(b) == 1000 and h["Accept-Ranges"] == "bytes"


def test_mo_folder(srv):
    pid, folder = make_project_with_file(srv)
    st, r = jreq(srv, "POST", "/api/mo", {"pid": pid})
    assert st == 200 and r["path"] == str(folder)
    assert jreq(srv, "POST", "/api/mo", {"pid": 999})[0] == 404


def test_binds_localhost_only(srv, env):
    s = make_server(env.company, env.workers, env.store.db_path, threading.Event(), port=0)
    try:
        assert s.server_address[0] == "127.0.0.1"
    finally:
        s.server_close()


def test_static_index_served(srv):
    st, h, b = req(srv, "GET", "/")
    assert st == 200 and "text/html" in h["Content-Type"]
    assert "<title>Công ty AI</title>" in b.decode("utf-8")
    assert req(srv, "GET", "/static/index.html")[0] == 200
    assert req(srv, "GET", "/static/../server.py")[0] == 404
    assert req(srv, "GET", "/static/%2e%2e/server.py")[0] == 404
    assert req(srv, "GET", "/static/nope.js")[0] == 404


def test_host_allow_list(srv):
    for host in ("evil.example", "evil.example:%d" % srv.port, "127.0.0.1", "localhost:1"):
        st, h, b = req(srv, "GET", "/api/trang-thai", headers={"Host": host})
        assert st == 421 and json.loads(b)["loi"] == "Host không hợp lệ", host
    assert req(srv, "POST", "/api/giao", {"yeu_cau": "x"}, headers={"Host": "evil.example"})[0] == 421
    for host in (f"127.0.0.1:{srv.port}", f"localhost:{srv.port}", f"[::1]:{srv.port}"):
        assert req(srv, "GET", "/api/trang-thai", headers={"Host": host})[0] == 200, host


def test_post_foreign_origin_rejected(srv):
    st, h, b = req(srv, "POST", "/api/cai-dat", {"default_mode": "auto"},
                   headers={"Origin": "http://evil.example"})
    assert st == 403
    st, h, b = req(srv, "POST", "/api/cai-dat", {"default_mode": "auto"},
                   headers={"Origin": f"http://localhost:{srv.port}"})
    assert st == 200


def test_tep_security_headers(srv):
    pid, _ = make_project_with_file(srv)
    h = req(srv, "GET", f"/tep/{pid}/a.bin")[1]
    assert h["Content-Security-Policy"] == "sandbox"
    assert h["X-Content-Type-Options"] == "nosniff"
    h = req(srv, "GET", f"/tep/{pid}/a.bin", headers={"Range": "bytes=0-9"})[1]
    assert h["Content-Security-Policy"] == "sandbox"


def test_stalled_download_is_silent_disconnect(env):
    """Trình duyệt tạm dừng video (không đọc nữa) → hết thời gian ghi: không ghi lỗi đỏ."""
    import socket
    import time
    wake = threading.Event()
    server = make_server(env.company, env.workers, env.store.db_path, wake, port=0,
                         clock=env.clock)
    server.RequestHandlerClass.timeout = 1
    start_in_thread(server)
    port = server.server_address[1]
    try:
        pid, _ = make_project_with_file(env, "v.mp4", b"x" * (50 * 1024 * 1024))
        s = socket.create_connection(("127.0.0.1", port))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        s.sendall(f"GET /tep/{pid}/v.mp4 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        time.sleep(3)
        s.close()
        time.sleep(0.5)
        assert [e.message for e in env.store.events(20) if e.kind == "error"] == []
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("exc", [BrokenPipeError(), ConnectionResetError(),
                                 ConnectionAbortedError(), TimeoutError("timed out")])
def test_handle_error_quiet_for_client_aborts(srv, capsys, exc):
    server = make_server(srv.company, srv.workers, srv.store.db_path, threading.Event(), port=0)
    try:
        try:
            raise exc
        except Exception:
            server.handle_error(None, ("127.0.0.1", 1234))
    finally:
        server.server_close()
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err == ""


def test_handle_error_one_line_for_other_errors(srv, capsys):
    server = make_server(srv.company, srv.workers, srv.store.db_path, threading.Event(), port=0)
    try:
        try:
            raise ValueError("hỏng")
        except Exception:
            server.handle_error(None, ("127.0.0.1", 1234))
    finally:
        server.server_close()
    cap = capsys.readouterr()
    text = cap.out + cap.err
    assert "Traceback" not in text
    assert len(text.strip().splitlines()) == 1 and "ValueError" in text


# ---------------------------------------------------------------- tài khoản
@pytest.fixture
def srv_tk(env):
    wake = threading.Event()
    server = make_server(env.company, env.workers, env.store.db_path, wake, port=0,
                         clock=env.clock, secrets_path=env.tmp / "sec" / "secrets.json")
    start_in_thread(server)
    env.port = server.server_address[1]
    yield env
    server.shutdown()
    server.server_close()


def test_tai_khoan_routes(srv_tk):
    e = srv_tk
    st, d = jreq(e, "GET", "/api/tai-khoan")
    assert st == 200 and d["accounts"] == []
    assert d["redirect_uris"]["youtube"] == f"http://127.0.0.1:{e.port}/oauth/youtube/callback"
    assert d["redirect_uris"]["facebook"] == f"http://localhost:{e.port}/oauth/facebook/callback"
    assert d["redirect_uris"]["instagram"] == f"http://localhost:{e.port}/oauth/instagram/callback"
    secret = "TOP-SECRET-VALUE-XYZ"
    st, r = jreq(e, "POST", "/api/tai-khoan/ung-dung",
                 {"nen_tang": "meta", "client_id": "1234567890123", "client_secret": secret})
    assert st == 200 and r["apps"]["meta"] == {"configured": True, "client_id_masked": "1234…0123"}
    st, h, b = req(e, "GET", "/api/tai-khoan")
    assert secret.encode() not in b and b"1234567890123" not in b
    from congty.posting import accounts as acc
    a = acc.upsert_account(e.store, "facebook", "P1", "Trang")
    st, r = jreq(e, "POST", "/api/tai-khoan/tu-dong", {"id": a.id, "bat": True})
    assert st == 200 and r["accounts"][0]["auto_post"] is True
    st, r = jreq(e, "POST", "/api/tai-khoan/kiem-duyet", {"nen_tang": "tiktok", "bat": True})
    assert st == 200 and r["da_kiem_duyet"]["tiktok"] is True
    st, r = jreq(e, "POST", "/api/tai-khoan/go", {"id": a.id})
    assert st == 200 and r["accounts"] == []
    st, r = jreq(e, "POST", "/api/tai-khoan/go", {"id": a.id})
    assert st == 404


def test_tai_khoan_route_validation(srv_tk):
    e = srv_tk
    assert jreq(e, "POST", "/api/tai-khoan/ung-dung", {"nen_tang": "meta"})[0] == 400
    assert jreq(e, "POST", "/api/tai-khoan/ung-dung",
                {"nen_tang": "zalo", "client_id": "a", "client_secret": "b"})[0] == 400
    assert jreq(e, "POST", "/api/tai-khoan/tu-dong", {"id": 1, "bat": "yes"})[0] == 400
    assert jreq(e, "POST", "/api/tai-khoan/kiem-duyet", {"nen_tang": "facebook", "bat": True})[0] == 400
    st, h, b = req(e, "POST", "/api/tai-khoan/go", raw=b"{}",
                   headers={"Content-Type": "text/plain"})
    assert st == 415
    st, h, b = req(e, "POST", "/api/tai-khoan/go", body={"id": 1},
                   headers={"Origin": "http://evil.example"})
    assert st == 403


def test_tai_khoan_corrupt_secrets_500_with_clear_message(srv_tk):
    e = srv_tk
    path = e.tmp / "sec" / "secrets.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"{hong")
    st, h, b = req(e, "GET", "/api/tai-khoan")
    assert st == 500 and "application/json" in h["Content-Type"]
    msg = json.loads(b)["loi"]
    assert str(path.resolve()) in msg and "xóa" in msg
    assert "Traceback" not in msg and "SecretsCorrupt" not in msg
    st, r = jreq(e, "POST", "/api/tai-khoan/ung-dung",
                 {"nen_tang": "meta", "client_id": "1234567890123", "client_secret": "s"})
    assert st == 500 and r["loi"] == msg
    assert path.read_bytes() == b"{hong"


def test_tai_khoan_locked_secrets_503_says_retry(srv_tk, monkeypatch):
    e = srv_tk
    path = (e.tmp / "sec" / "secrets.json").resolve()
    real = Path.read_bytes

    def locked(self):
        if Path(self).resolve() == path:
            raise PermissionError(13, "The process cannot access the file")
        return real(self)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"{}")
    monkeypatch.setattr(Path, "read_bytes", locked)
    st, h, b = req(e, "GET", "/api/tai-khoan")
    msg = json.loads(b)["loi"]
    assert st == 503 and "đang bị chương trình khác giữ" in msg and "xóa" not in msg.lower()


# ---------------------------------------------------------------- Cloudflare Tunnel (--ten-mien)
TUNNEL = "congty.tenmien.com"
CF = {"Host": TUNNEL, "Cf-Access-Jwt-Assertion": "jwt-cua-cloudflare"}


@pytest.fixture
def tsrv(env):
    wake = threading.Event()
    server = make_server(env.company, env.workers, env.store.db_path, wake, port=0,
                         clock=env.clock, remote_hosts=(" CongTy.TenMien.com ",))
    start_in_thread(server)
    env.wake = wake
    env.port = server.server_address[1]
    yield env
    server.shutdown()
    server.server_close()


def test_tunnel_host_needs_flag(srv):
    # không khai báo --ten-mien: tên miền lạ vẫn bị chặn như cũ, kể cả có dấu Access
    assert req(srv, "GET", "/api/trang-thai", headers=CF)[0] == 421


def test_tunnel_host_with_access_works(tsrv):
    assert req(tsrv, "GET", "/", headers=CF)[0] == 200
    assert req(tsrv, "GET", "/api/trang-thai", headers=CF)[0] == 200
    st, h, b = req(tsrv, "POST", "/api/giao", {"yeu_cau": "truyện ma", "che_do": "step"},
                   headers={**CF, "Origin": f"https://{TUNNEL}"})
    assert st == 200, b
    # máy cục bộ vẫn dùng được như cũ
    assert req(tsrv, "GET", "/api/trang-thai")[0] == 200


def test_tunnel_without_access_is_refused(tsrv):
    st, h, b = req(tsrv, "GET", "/api/trang-thai", headers={"Host": TUNNEL})
    assert st == 403 and "Cloudflare Access" in json.loads(b)["loi"]
    assert req(tsrv, "GET", "/", headers={"Host": TUNNEL, "Cf-Access-Jwt-Assertion": " "})[0] == 403
    assert req(tsrv, "POST", "/api/giao", {"yeu_cau": "x"}, headers={"Host": TUNNEL})[0] == 403


def test_tunnel_foreign_origin_rejected(tsrv):
    for origin in (f"http://{TUNNEL}", "https://evil.example", f"https://{TUNNEL}.evil.example"):
        st, h, b = req(tsrv, "POST", "/api/giao", {"yeu_cau": "x"}, headers={**CF, "Origin": origin})
        assert st == 403, origin


def test_tunnel_cannot_start_oauth(tsrv):
    st, h, b = req(tsrv, "GET", "/oauth/youtube/bat-dau", headers=CF)
    assert st == 403 and "trên máy" in b.decode("utf-8")
    st, h, b = req(tsrv, "POST", "/oauth/chon", raw=b"a=1",
                   headers={**CF, "Origin": f"https://{TUNNEL}",
                            "Content-Type": "application/x-www-form-urlencoded"})
    assert st == 403


def test_rerender_gate_validation_and_retry(srv, monkeypatch):
    pid = srv.engine.start("Truyện", "final")
    payload = {"pid": pid, "ten": "ban_dai", "giong": "vi-VN-NamMinhNeural",
               "toc_do": "-5%", "tat_nhac": True}

    def submit(**changes):
        return jreq(srv, "POST", "/api/dung-lai", {**payload, **changes})[0]

    assert submit() == 409
    done = []
    srv.engine.on_project_done = done.append
    assert srv.engine.advance(pid) == "awaiting_approval"
    for invalid in ({"ten": "../truyen"}, {"ten": "phan_99"}, {"giong": "x"},
                    {"toc_do": "0"}, {"tat_nhac": "yes"}):
        assert submit(**invalid) == 400
    seen = []
    original = srv.video.run

    def observe(ctx):
        seen.append(ctx.video_edit)
        return original(ctx)

    monkeypatch.setattr(srv.video, "run", observe)
    calls = len(srv.runner.calls)
    assert submit() == 200 and srv.wake.is_set()
    assert submit() == 409
    assert not seen
    srv.video.fail = "Lỗi thử"
    assert srv.engine.advance(pid) == "error"
    srv.video.fail = None
    srv.engine.retry(pid)
    assert srv.engine.advance(pid) == "awaiting_approval"
    assert len(seen) == 2 and seen[0] == seen[1]
    assert seen[0]["voice"] == payload["giong"] and seen[0]["mute_music"]
    assert seen[0]["rate"] == "-5%" and seen[0]["name"] == "ban_dai"
    assert not done and len(srv.runner.calls) == calls
    srv.engine.approve(pid)
    assert srv.engine.advance(pid) == "done" and done == [pid]
    assert submit() == 409


def test_batch_validation_and_atomic_enqueue(srv):
    for text in [" \n ", "X" * 4001, "\n".join(map(str, range(31))), ["a"]]:
        assert jreq(srv, "POST", "/api/giao-lo", {"yeu_cau": text})[0] == 400
    assert not srv.wake.is_set() and not srv.store.list_projects()
    code, data = jreq(srv, "POST", "/api/giao-lo", {
        "yeu_cau": "\ufeffCó mây\nCÓ   MÂY\nCo may\n\nPhần cuối"})
    assert code == 200
    assert data == {"pids": [1, 2, 3], "skipped": 1}
    projects = srv.store.list_projects()
    assert srv.wake.is_set()
    assert [p.request for p in projects] == ["Có mây", "Co may", "Phần cuối"]
    assert len({p.folder for p in projects}) == 3
    for p in projects:
        assert p.mode == "final" and p.status == "running"
        assert (Path(p.folder) / "_ngu_canh.json").exists()


def test_private_work_files_hidden_but_subtitles_visible(srv):
    pid, root = make_project_with_file(srv)
    for name in ("_giong", "_tam", "_dung_test"):
        path = root / "video" / name
        path.mkdir(parents=True)
        (path / "part.mp3").write_bytes(b"cache")
        assert req(srv, "GET", f"/tep/{pid}/video/{name}/part.mp3")[0] == 404
    (root / "video/part.srt").write_bytes(b"subtitle")
    data = jreq(srv, "GET", f"/api/du-an/{pid}")[1]
    assert not any(f.endswith(".mp3") for f in data["files"])
    assert "video/part.srt" in data["files"]
    assert req(srv, "GET", f"/tep/{pid}/video/part.srt")[2] == b"subtitle"


def test_diagnostics_local_only(srv, monkeypatch):
    monkeypatch.setattr("congty.diagnostics.shutil.which", lambda *a, **kw: "/secret/path")
    monkeypatch.setattr("congty.diagnostics.preflight._has_edge_tts", lambda: True)
    (srv.company.video.gameplay_dir / "a.MP4").write_bytes(b"clip")
    st, data = jreq(srv, "GET", "/api/kiem-tra")
    assert st == 200 and data["missing"] == 0
    assert "/secret/path" not in json.dumps(data)
    assert not srv.wake.is_set() and not srv.store.list_projects()


def test_production_plan_validation_review_and_reset(srv):
    initial = jreq(srv, "GET", "/api/lich")[1]
    body = {"times": "12:00", "quiet_hours": "20:00-06:30", "request": "Truyện",
            "final_review": True}
    for bad in ({"times": "24:00"}, {"times": ""}, {"quiet_hours": "05:00-05:00"},
                {"times": "05:70"}, {"quiet_hours": "19:00"}, {"final_review": 1}):
        assert jreq(srv, "POST", "/api/lich", {**body, **bad})[0] == 400
    assert jreq(srv, "GET", "/api/lich")[1] == initial
    assert not srv.wake.is_set()
    st, plan = jreq(srv, "POST", "/api/lich", body)
    assert st == 200 and plan["custom"] and plan["times"] == ["12:00"]
    assert srv.wake.is_set() and not srv.store.get_setting("schedule_enabled")
    assert srv.store.last_event("schedule") is not None
    assert jreq(srv, "POST", "/api/lich", {"reset": True})[1] == initial
