"""Bộ tải lên YouTube / TikTok / Facebook / Instagram chạy với máy chủ giả (fake_platforms)."""
import hashlib
import os
import time

import pytest

from congty.posting import accounts as acc
from congty.posting import platforms
from congty.posting.accounts import Account
from congty.posting.http import PlatformError
from congty.posting.outbox import Post, UploadResult, get_post, process_due
from congty.secrets_store import SecretsStore
from congty.store import Store
from fakes.fake_platforms import DROP, FakePlatforms

MiB = 1024 * 1024
CHUNK = 8 * MiB
TOKENS = {"youtube": "ya29.TOKEN-YT", "tiktok": "act.TOKEN-TT", "facebook": "PAGE-TOKEN-FB",
          "instagram": "EAAL-TOKEN-IG"}
REMOTE = {"youtube": "UC_kenh", "tiktok": "tt-open-1", "facebook": "P1", "instagram": "IG1"}


@pytest.fixture
def fake():
    f = FakePlatforms().start()
    platforms.override_base_urls(f.urls())
    for p, t in TOKENS.items():
        f.issued[p].append(t)
    yield f
    platforms.override_base_urls({})
    f.stop()


@pytest.fixture
def up():
    from congty.posting import uploaders
    return uploaders


def settings(**kw):
    s = {"da_kiem_duyet_youtube": "0", "da_kiem_duyet_tiktok": "0",
         "fb_reels_max_seconds": 90, "ig_reels_max_seconds": 900,
         "upload_poll_interval_seconds": "0.01", "upload_poll_timeout_seconds": "5"}
    s.update(kw)
    return s


def make_post(platform, kind="short", title="Ngôi nhà số 13 - Phần 1",
              caption="Ngôi nhà số 13 - Phần 1\n\nĐừng mở cánh cửa ấy\n\n#truyenma #kinhdi"):
    return Post(id=1, project_id=1, account_id=1, platform=platform, kind=kind,
                file="video/phan_01.mp4", title=title, caption=caption, scheduled_at=0.0,
                status="dang_tai", attempts=0, next_try_at=None, remote_id=None, url=None,
                error=None, created_at=0.0)


def make_account(platform):
    return Account(1, platform, REMOTE[platform], "Kênh", True, "ok", None, 0.0)


def make_file(tmp_path, size, name="phan_01.mp4"):
    p = tmp_path / name
    with open(p, "wb") as f:
        block = os.urandom(MiB)
        left = size
        while left:
            n = min(left, MiB)
            f.write(block[:n])
            left -= n
    return p


def run(up, platform, tmp_path, size, kind="short", **kw):
    path = make_file(tmp_path, size)
    res = up.REGISTRY[platform](make_post(platform, kind), make_account(platform),
                                TOKENS[platform], path, settings(**kw))
    return res, path


def assert_no_token_in_urls(fake):
    for r in fake.requests:
        blob = r.path + "?" + "&".join(f"{k}={v}" for k, v in r.query.items())
        for t in TOKENS.values():
            assert t not in blob, f"token lộ trong URL: {r.method} {r.path}"


def sha(b):
    return hashlib.sha256(b).hexdigest()


# ------------------------------------------------------------------ đăng ký
def test_registry_has_four_platforms(up):
    assert set(up.REGISTRY) == {"youtube", "tiktok", "facebook", "instagram"}
    assert all(callable(f) for f in up.REGISTRY.values())


def test_scheduler_loads_real_registry(tmp_path):
    import congty.scheduler as sch
    store = Store(tmp_path / "a.db")
    reg = sch._load_uploaders(store)
    assert set(reg) == {"youtube", "tiktok", "facebook", "instagram"}
    assert not any(e.kind == "error" for e in store.events(10))
    store.close()


# ------------------------------------------------------------------ YouTube
def test_youtube_happy_path_private_chunks(fake, up, tmp_path):
    size = 2 * CHUNK + 12345
    res, path = run(up, "youtube", tmp_path, size, kind="video")
    seq = [(r.method, r.path) for r in fake.requests]
    assert seq == [("POST", "/upload/videos")] + [("PUT", "/upload/videos")] * 3
    init = fake.requests[0]
    assert init.query["uploadType"] == "resumable" and init.query["part"] == "snippet,status"
    assert init.bearer == TOKENS["youtube"]
    assert init.headers["x-upload-content-length"] == str(size)
    assert init.headers["x-upload-content-type"] == "video/mp4"
    meta = init.json
    assert meta["snippet"]["title"] == "Ngôi nhà số 13 - Phần 1"
    assert "Đừng mở cánh cửa ấy" in meta["snippet"]["description"]
    assert meta["snippet"]["tags"] == ["truyenma", "kinhdi"]
    assert meta["status"]["privacyStatus"] == "private"
    puts = fake.requests[1:]
    assert [r.headers["content-range"] for r in puts] == [
        f"bytes 0-{CHUNK - 1}/{size}", f"bytes {CHUNK}-{2 * CHUNK - 1}/{size}",
        f"bytes {2 * CHUNK}-{size - 1}/{size}"]
    assert all(r.bearer == TOKENS["youtube"] for r in puts)
    sid = puts[0].query["upload_id"]
    assert sha(fake.bytes_of(sid)) == sha(path.read_bytes())
    vid = fake.uploads[sid]["video_id"]
    assert isinstance(res, UploadResult)
    assert res.remote_id == vid and res.url == f"https://www.youtube.com/watch?v={vid}"
    assert_no_token_in_urls(fake)


def test_youtube_public_when_approved(fake, up, tmp_path):
    run(up, "youtube", tmp_path, 1000, da_kiem_duyet_youtube="1")
    assert fake.requests[0].json["status"]["privacyStatus"] == "public"


def test_youtube_resumes_from_308_range(fake, up, tmp_path):
    """308 cho biết máy chủ mới nhận một phần → khúc sau bắt đầu từ Range + 1."""
    size = CHUNK + 100
    calls = {"n": 0}

    def partial(f, r):
        calls["n"] += 1
        if calls["n"] == 1:  # nhận 256 KiB đầu rồi "mất" phần còn lại
            sid = r.query["upload_id"]
            f.uploads[sid]["data"] += r.body[:256 * 1024]
            return 308, b"", {"Range": f"bytes=0-{256 * 1024 - 1}"}
        return FakePlatforms._yt_put(f, r)
    fake.add_route("youtube", "PUT", r"/upload/videos", partial)
    res, path = run(up, "youtube", tmp_path, size)
    ranges = [r.headers["content-range"] for r in fake.find("youtube", "PUT")]
    assert ranges[0] == f"bytes 0-{CHUNK - 1}/{size}"
    assert ranges[1:] == [f"bytes {256 * 1024}-{size - 1}/{size}"]
    sid = fake.requests[1].query["upload_id"]
    assert sha(fake.bytes_of(sid)) == sha(path.read_bytes())
    assert res.remote_id


def test_youtube_rejects_foreign_upload_location(fake, up, tmp_path):
    """Không gửi token tới máy chủ lạ mà Location trỏ tới."""
    fake.respond_once("youtube", "POST", r"/upload/videos",
                      (200, b"", {"Location": "http://example.invalid/upload?x=1"}))
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert not fake.find("youtube", "PUT")
    assert TOKENS["youtube"] not in e.value.message


# ------------------------------------------------------------------ TikTok
def test_tiktok_happy_path_self_only(fake, up, tmp_path):
    size = 2 * CHUNK + 5 * MiB  # 2 khúc; khúc cuối lớn hơn (gộp phần dư)
    fake.tiktok_status_seq = ["PROCESSING_UPLOAD", "PROCESSING_UPLOAD", "PUBLISH_COMPLETE"]
    res, path = run(up, "tiktok", tmp_path, size)
    seq = [(r.method, r.path) for r in fake.requests]
    pid = fake.find("tiktok", "POST", r"/api/post/publish/video/init/")[0]
    assert seq[:2] == [("POST", "/api/post/publish/creator_info/query/"),
                       ("POST", "/api/post/publish/video/init/")]
    puts = fake.find("tiktok", "PUT")
    assert seq[2:4] == [("PUT", puts[0].path)] * 2
    assert seq[4:] == [("POST", "/api/post/publish/status/fetch/")] * 3
    j = pid.json
    assert j["source_info"] == {"source": "FILE_UPLOAD", "video_size": size,
                                "chunk_size": CHUNK, "total_chunk_count": 2}
    assert j["post_info"]["privacy_level"] == "SELF_ONLY"
    assert "#truyenma" in j["post_info"]["title"]
    assert j["post_info"]["disable_stitch"] is True  # theo creator_info
    assert [r.headers["content-range"] for r in puts] == [
        f"bytes 0-{CHUNK - 1}/{size}", f"bytes {CHUNK}-{size - 1}/{size}"]
    assert all(r.headers["content-type"] == "video/mp4" for r in puts)
    assert all("authorization" not in r.headers for r in puts)  # upload_url tự mang quyền
    publish_id = next(iter(k for k in fake.uploads if k.startswith("v_pub_file~")))
    assert sha(fake.bytes_of(publish_id)) == sha(path.read_bytes())
    assert all(r.json == {"publish_id": publish_id}
               for r in fake.find("tiktok", "POST", r"/api/post/publish/status/fetch/"))
    assert res.remote_id == publish_id and res.url is None  # riêng tư: chưa có id công khai
    assert_no_token_in_urls(fake)


def test_tiktok_public_when_approved_and_offered(fake, up, tmp_path):
    fake.tiktok_post_ids = [7300000000000000001]
    res, _ = run(up, "tiktok", tmp_path, 1000, da_kiem_duyet_tiktok="1")
    init = fake.find("tiktok", "POST", r"/api/post/publish/video/init/")[0].json
    assert init["post_info"]["privacy_level"] == "PUBLIC_TO_EVERYONE"
    assert init["source_info"]["chunk_size"] == 1000
    assert init["source_info"]["total_chunk_count"] == 1
    assert res.remote_id == "7300000000000000001"
    assert res.url == "https://www.tiktok.com/@truyen_ma_tt/video/7300000000000000001"


def test_tiktok_approved_but_public_not_offered_stays_private(fake, up, tmp_path):
    fake.tiktok_privacy_options = ["FOLLOWER_OF_CREATOR", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]
    run(up, "tiktok", tmp_path, 1000, da_kiem_duyet_tiktok="1")
    init = fake.find("tiktok", "POST", r"/api/post/publish/video/init/")[0].json
    assert init["post_info"]["privacy_level"] == "SELF_ONLY"


def test_tiktok_failed_status_is_permanent(fake, up, tmp_path):
    fake.tiktok_status_seq = ["PROCESSING_UPLOAD", "FAILED"]
    fake.tiktok_fail_reason = "duration_check_failed"
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000)
    assert e.value.permanent and "duration_check_failed" in e.value.message


def test_tiktok_error_code_in_200_body(fake, up, tmp_path):
    fake.respond_once("tiktok", "POST", r"/api/post/publish/creator_info/query/",
                      (200, {"data": {}, "error": {"code": "spam_risk_user_banned_from_posting",
                                                   "message": "banned", "log_id": "x"}}))
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000)
    assert e.value.permanent and "banned" in e.value.message


def test_tiktok_poll_timeout_temporary(fake, up, tmp_path):
    fake.tiktok_status_seq = ["PROCESSING_UPLOAD"]
    t0 = time.monotonic()
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000, upload_poll_timeout_seconds="0.3",
            upload_poll_interval_seconds="0.05")
    assert not e.value.permanent
    assert time.monotonic() - t0 < 5
    assert len(fake.find("tiktok", "POST", r"/api/post/publish/status/fetch/")) >= 2


def test_poll_uses_injectable_sleep_and_default_ten_minutes(fake, up, tmp_path, monkeypatch):
    from congty.posting.uploaders import _common
    clock = {"t": 1000.0}
    slept = []

    def fake_sleep(s):
        slept.append(s)
        clock["t"] += s
    monkeypatch.setattr(_common, "sleep", fake_sleep)
    monkeypatch.setattr(_common, "monotonic", lambda: clock["t"])
    fake.tiktok_status_seq = ["PROCESSING_UPLOAD"]
    s = settings()
    del s["upload_poll_timeout_seconds"], s["upload_poll_interval_seconds"]
    path = make_file(tmp_path, 1000)
    with pytest.raises(PlatformError) as e:
        up.REGISTRY["tiktok"](make_post("tiktok"), make_account("tiktok"), TOKENS["tiktok"],
                              path, s)
    assert not e.value.permanent
    assert 595 <= sum(slept) <= 615  # mặc định 10 phút


# ------------------------------------------------------------------ Facebook
def test_facebook_reel_happy_path(fake, up, tmp_path):
    size = CHUNK + 777
    res, path = run(up, "facebook", tmp_path, size, kind="reel")
    seq = [(r.method, r.path) for r in fake.requests]
    vid = next(k for k in fake.uploads if k.startswith("fbreel"))
    assert seq == [("POST", "/api/P1/video_reels"),
                   ("POST", f"/rupload/video-upload/{platforms.GRAPH_VERSION}/{vid}"),
                   ("POST", "/api/P1/video_reels")]
    start, rup, finish = fake.requests
    assert start.form["upload_phase"] == "start" and start.bearer == TOKENS["facebook"]
    assert rup.headers["authorization"] == f"OAuth {TOKENS['facebook']}"
    assert rup.headers["offset"] == "0" and rup.headers["file_size"] == str(size)
    assert sha(fake.bytes_of(vid)) == sha(path.read_bytes())
    f = fake.uploads[vid]["finish"]
    assert f["upload_phase"] == "finish" and f["video_id"] == vid
    assert f["video_state"] == "PUBLISHED"
    assert "Đừng mở cánh cửa ấy" in f["description"] and "#truyenma" in f["description"]
    assert res.remote_id == vid and res.url == f"https://www.facebook.com/reel/{vid}"
    assert_no_token_in_urls(fake)


def test_facebook_page_video_resumable(fake, up, tmp_path):
    fake.fb_transfer_chunk = 3 * MiB
    size = 7 * MiB + 9
    res, path = run(up, "facebook", tmp_path, size, kind="page_video")
    reqs = fake.find("facebook", "POST", r"/upload/P1/videos")
    assert len(reqs) == len(fake.requests) == 1 + 3 + 1  # start, 3 khúc, finish
    assert reqs[0].form["upload_phase"] == "start"
    assert reqs[0].form["file_size"] == str(size)
    assert all(r.bearer == TOKENS["facebook"] for r in reqs)
    assert all(r.headers["content-type"].startswith("multipart/form-data") for r in reqs[1:4])
    sid = next(k for k in fake.uploads if k.startswith("sess"))
    assert sha(fake.bytes_of(sid)) == sha(path.read_bytes())
    fin = fake.uploads[sid]["finish"]
    assert fin["upload_phase"] == "finish" and "Đừng mở cánh cửa ấy" in fin["description"]
    assert fin["title"] == "Ngôi nhà số 13 - Phần 1"
    vid = fake.uploads[sid]["video_id"]
    assert res.remote_id == vid and res.url == f"https://www.facebook.com/P1/videos/{vid}/"
    assert_no_token_in_urls(fake)


# ------------------------------------------------------------------ Instagram
def test_instagram_happy_path(fake, up, tmp_path):
    fake.ig_status_seq = ["IN_PROGRESS", "IN_PROGRESS", "FINISHED"]
    size = CHUNK + 4321
    res, path = run(up, "instagram", tmp_path, size, kind="reel")
    cid = next(k for k in fake.uploads if k.startswith("igc"))
    seq = [(r.method, r.path) for r in fake.requests]
    assert seq[0] == ("POST", "/api/IG1/media")
    assert seq[1] == ("POST", f"/rupload/ig-api-upload/{platforms.GRAPH_VERSION}/{cid}")
    polls = [s for s in seq[2:] if s == ("GET", f"/api/{cid}")]
    assert len(polls) == 3 and seq[2:5] == polls
    mid = fake.uploads[cid]["media_id"]
    assert seq[5:] == [("POST", "/api/IG1/media_publish"), ("GET", f"/api/{mid}")]
    create = fake.requests[0]
    f = {**create.query, **create.form}
    assert f["media_type"] == "REELS" and f["upload_type"] == "resumable"
    assert "#truyenma" in f["caption"]
    rup = fake.requests[1]
    assert rup.headers["authorization"] == f"OAuth {TOKENS['instagram']}"
    assert rup.headers["offset"] == "0" and rup.headers["file_size"] == str(size)
    assert sha(fake.bytes_of(cid)) == sha(path.read_bytes())
    assert "status_code" in fake.requests[2].query["fields"]
    assert fake.requests[5].form["creation_id"] == cid
    assert fake.requests[6].query["fields"] == "permalink"
    assert res.remote_id == mid and res.url == f"https://www.instagram.com/reel/{mid}/"
    assert_no_token_in_urls(fake)


def test_ig_status_error_permanent(fake, up, tmp_path):
    fake.ig_status_seq = ["IN_PROGRESS", "ERROR"]
    fake.ig_status_text = "Error: Video không đúng định dạng"
    with pytest.raises(PlatformError) as e:
        run(up, "instagram", tmp_path, 1000, kind="reel")
    assert e.value.permanent and "không đúng định dạng" in e.value.message
    assert not fake.find("instagram", "POST", r"/api/IG1/media_publish")


def test_ig_poll_timeout_temporary(fake, up, tmp_path):
    fake.ig_status_seq = ["IN_PROGRESS"]
    with pytest.raises(PlatformError) as e:
        run(up, "instagram", tmp_path, 1000, kind="reel", upload_poll_timeout_seconds="0.2",
            upload_poll_interval_seconds="0.05")
    assert not e.value.permanent


def test_ig_permalink_failure_still_returns_result(fake, up, tmp_path):
    """Đã đăng xong mà không lấy được permalink: không được báo lỗi (sẽ đăng trùng)."""
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "GET", r"/api/igm\d+", DROP)
    res, _ = run(up, "instagram", tmp_path, 1000, kind="reel")
    assert res.remote_id.startswith("igm") and res.url is None


# ------------------------------------------------------------------ lỗi
@pytest.mark.parametrize("platform,method,pattern,kind", [
    ("youtube", "PUT", r"/upload/videos", "short"),
    ("tiktok", "PUT", r"/upload-video/.+", "short"),
    ("facebook", "POST", r"/rupload/.+", "reel"),
    ("facebook", "POST", r"/upload/P1/videos", "page_video"),
    ("instagram", "POST", r"/rupload/.+", "reel"),
])
def test_upload_network_drop_is_temporary(fake, up, tmp_path, platform, method, pattern, kind):
    if kind == "page_video":  # rớt ở khúc transfer, không phải lúc start
        fake.respond_once("facebook", "POST", r"/upload/P1/videos",
                          (200, {"video_id": "v9", "upload_session_id": "s9",
                                 "start_offset": "0", "end_offset": "1000"}))
    fake.respond_once(platform, method, pattern, DROP)
    with pytest.raises(PlatformError) as e:
        run(up, platform, tmp_path, 1000, kind=kind)
    assert e.value.permanent is False
    assert TOKENS[platform] not in e.value.message


@pytest.mark.parametrize("platform,method,pattern,kind,body", [
    ("youtube", "POST", r"/upload/videos", "short",
     {"error": {"code": 400, "message": "Video quá dài cho tài khoản chưa xác minh"}}),
    ("youtube", "PUT", r"/upload/videos", "short",
     {"error": {"code": 400, "message": "Video quá dài cho tài khoản chưa xác minh"}}),
    ("tiktok", "POST", r"/api/post/publish/video/init/", "short",
     {"error": {"code": "invalid_param", "message": "Video quá dài cho tài khoản chưa xác minh"}}),
    ("facebook", "POST", r"/api/P1/video_reels", "reel",
     {"error": {"message": "Video quá dài cho tài khoản chưa xác minh", "code": 100}}),
    ("facebook", "POST", r"/upload/P1/videos", "page_video",
     {"error": {"message": "Video quá dài cho tài khoản chưa xác minh", "code": 100}}),
    ("instagram", "POST", r"/rupload/.+", "reel",
     {"debug_info": {"retriable": False, "type": "ProcessingFailedError",
                     "message": "Video quá dài cho tài khoản chưa xác minh"}}),
])
def test_platform_400_is_permanent_with_message(fake, up, tmp_path, platform, method, pattern,
                                                kind, body):
    fake.respond_once(platform, method, pattern, (400, body))
    with pytest.raises(PlatformError) as e:
        run(up, platform, tmp_path, 1000, kind=kind)
    assert e.value.permanent is True and e.value.status == 400
    assert "Video quá dài cho tài khoản chưa xác minh" in e.value.message
    assert TOKENS[platform] not in e.value.message


def test_rupload_retriable_debug_info_is_temporary(fake, up, tmp_path):
    fake.respond_once("instagram", "POST", r"/rupload/.+",
                      (400, {"debug_info": {"retriable": True, "type": "Transient",
                                            "message": "thử lại"}}))
    with pytest.raises(PlatformError) as e:
        run(up, "instagram", tmp_path, 1000, kind="reel")
    assert e.value.permanent is False


def test_youtube_5xx_on_chunk_is_temporary(fake, up, tmp_path):
    fake.respond_once("youtube", "PUT", r"/upload/videos",
                      (503, {"error": {"code": 503, "message": "Backend Error"}}))
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert e.value.permanent is False and "Backend Error" in e.value.message


def test_empty_file_is_permanent(fake, up, tmp_path):
    for p in ("youtube", "tiktok", "facebook", "instagram"):
        with pytest.raises(PlatformError) as e:
            run(up, p, tmp_path, 0, kind="reel" if p in ("facebook", "instagram") else "short")
        assert e.value.permanent
    assert fake.requests == []


# ------------------------------------------------------------------ bộ nhớ
def test_chunks_not_loading_whole_file(fake, up, tmp_path, monkeypatch):
    from congty.posting.uploaders import _common
    reads: list[int] = []
    real_open = _common.open_file

    class Spy:
        def __init__(self, f):
            self._f = f

        def read(self, n=-1):
            assert n is not None and 0 <= n <= CHUNK, f"đọc {n} byte một lần"
            b = self._f.read(n)
            reads.append(len(b))
            return b

        def __getattr__(self, name):
            return getattr(self._f, name)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._f.close()

    monkeypatch.setattr(_common, "open_file", lambda p: Spy(real_open(p)))
    size = 20 * MiB
    path = make_file(tmp_path, size)
    want = sha(path.read_bytes())
    for platform, kind in (("youtube", "video"), ("tiktok", "short"), ("facebook", "reel"),
                           ("facebook", "page_video"), ("instagram", "reel")):
        reads.clear()
        res = up.REGISTRY[platform](make_post(platform, kind), make_account(platform),
                                    TOKENS[platform], path, settings())
        assert res.remote_id
        assert reads and max(reads) <= CHUNK and sum(reads) == size, platform
    tt = fake.find("tiktok", "PUT")
    assert [r.headers["content-range"] for r in tt] == [
        f"bytes 0-{CHUNK - 1}/{size}", f"bytes {CHUNK}-{size - 1}/{size}"]
    for sid, u in fake.uploads.items():
        if u["data"]:
            assert sha(bytes(u["data"])) == want, sid


# ------------------------------------------------------------------ với hàng chờ
def test_outbox_drop_retries_and_400_stops_other_accounts_unaffected(fake, tmp_path):
    from congty.posting.uploaders import REGISTRY
    store = Store(tmp_path / "congty.db")
    secrets = SecretsStore(tmp_path / "sec" / "secrets.json")
    pid = store.create_project("video_ai", "truyện", "auto", False)
    folder = tmp_path / "du_an"
    (folder / "video").mkdir(parents=True)
    (folder / "video" / "phan_01.mp4").write_bytes(b"x" * 5000)
    store.set_project(pid, folder=str(folder), title="T", status="done")
    accts = {}
    for p in ("youtube", "tiktok", "facebook"):
        a = acc.upsert_account(store, p, REMOTE[p], f"TK {p}")
        secrets.set(acc.token_key(a.id), {"access_token": TOKENS[p],
                                          "expires_at": time.time() + 30 * 86400})
        accts[p] = a
    now = time.time()
    with store._conn:
        for p, kind in (("youtube", "short"), ("tiktok", "short"), ("facebook", "reel")):
            store._conn.execute(
                "INSERT INTO posts (project_id, account_id, platform, kind, file, title, caption,"
                " scheduled_at, status, attempts, created_at) VALUES (?,?,?,?,?,?,?,?,'cho',0,?)",
                (pid, accts[p].id, p, kind, "video/phan_01.mp4", "T - Phần 1", "cap", now, now))
    ids = {r["platform"]: r["id"] for r in store._conn.execute("SELECT id, platform FROM posts")}
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)
    fake.respond_once("tiktok", "POST", r"/api/post/publish/video/init/",
                      (400, {"error": {"code": "invalid_param", "message": "Video quá dài"}}))
    process_due(store, secrets, REGISTRY, now, log=lambda *a, **k: None)
    y, t, f = (get_post(store, ids[p]) for p in ("youtube", "tiktok", "facebook"))
    assert y.status == "cho" and y.attempts == 1 and y.next_try_at == now + 300
    assert t.status == "loi" and "Video quá dài" in t.error
    assert f.status == "da_dang" and f.url.startswith("https://www.facebook.com/reel/")
    for p in (y, t, f):
        assert all(tok not in (p.error or "") for tok in TOKENS.values())
    store.close()


def test_tiktok_caption_cut_by_utf16_units():
    from congty.posting.uploaders.tiktok import chunk_plan, cut_utf16
    assert cut_utf16("a" * 2300) == "a" * 2200
    s = "👻" * 1200  # mỗi emoji 2 đơn vị UTF-16
    assert cut_utf16(s) == "👻" * 1100
    assert chunk_plan(1000) == (1000, 1)
    assert chunk_plan(CHUNK) == (CHUNK, 1)
    assert chunk_plan(3 * CHUNK - 1) == (CHUNK, 2)
    big = 9_000 * MiB  # > 1000 khúc 8 MiB → nới khúc
    chunk, count = chunk_plan(big)
    assert count <= 1000 and chunk <= 64 * 1000 * 1000 and big - chunk * (count - 1) < 128e6
