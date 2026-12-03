"""Bộ tải lên YouTube / TikTok / Facebook / Instagram chạy với máy chủ giả (fake_platforms)."""
import hashlib
import os
import time

import pytest

from congty.posting import accounts as acc
from congty.posting import platforms
from congty.posting.accounts import Account
from congty.posting.http import PlatformError
from congty.posting.http import DAILY_CAP_MESSAGE, until_after_midnight
from congty.posting.outbox import RECOVER_MESSAGE, Post, UploadResult, get_post, process_due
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


@pytest.fixture(autouse=True)
def fast_clock(monkeypatch):
    """Đồng hồ giả cho poll (khoảng chờ tối thiểu 1 s vẫn chạy tức thì); ffprobe tắt."""
    from congty.posting.uploaders import _common
    clock = {"t": 1000.0, "slept": []}

    def fake_sleep(sec):
        clock["slept"].append(sec)
        clock["t"] += sec
    monkeypatch.setattr(_common, "sleep", fake_sleep)
    monkeypatch.setattr(_common, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(_common, "video_duration", lambda path: None)
    return clock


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


def test_tiktok_poll_timeout_is_recover_not_retried(fake, up, tmp_path):
    """Sau khúc cuối TikTok đã bắt đầu đăng: quá hạn chờ → lỗi vĩnh viễn RECOVER (Q12)."""
    fake.tiktok_status_seq = ["PROCESSING_UPLOAD"]
    t0 = time.monotonic()
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000, upload_poll_timeout_seconds="3",
            upload_poll_interval_seconds="1")
    assert e.value.permanent and e.value.message.startswith(RECOVER_MESSAGE)
    assert "TikTok chưa xử lý xong" in e.value.message
    assert time.monotonic() - t0 < 5
    assert len(fake.find("tiktok", "POST", r"/api/post/publish/status/fetch/")) >= 2


def test_poll_uses_injectable_sleep_and_default_ten_minutes(fake, up, tmp_path, fast_clock):
    slept = fast_clock["slept"]
    fake.tiktok_status_seq = ["PROCESSING_UPLOAD"]
    s = settings()
    del s["upload_poll_timeout_seconds"], s["upload_poll_interval_seconds"]
    path = make_file(tmp_path, 1000)
    with pytest.raises(PlatformError) as e:
        up.REGISTRY["tiktok"](make_post("tiktok"), make_account("tiktok"), TOKENS["tiktok"],
                              path, s)
    assert e.value.permanent and RECOVER_MESSAGE in e.value.message
    assert 595 <= sum(slept) <= 615  # mặc định 10 phút
    assert set(slept) == {5.0}  # khoảng chờ mặc định 5 s


def test_poll_interval_floor_one_second():
    from congty.posting.uploaders._common import poll_limits
    assert poll_limits({"upload_poll_interval_seconds": "0.01"}) == (600.0, 1.0)
    assert poll_limits({"upload_poll_timeout_seconds": "30",
                        "upload_poll_interval_seconds": "7"}) == (30.0, 7.0)
    assert poll_limits({"upload_poll_interval_seconds": "abc"}) == (600.0, 5.0)


# ------------------------------------------------------------------ Facebook
def test_facebook_reel_happy_path(fake, up, tmp_path):
    size = CHUNK + 777
    res, path = run(up, "facebook", tmp_path, size, kind="reel")
    seq = [(r.method, r.path) for r in fake.requests]
    vid = next(k for k in fake.uploads if k.startswith("fbreel"))
    assert seq == [("POST", "/api/P1/video_reels"),
                   ("POST", f"/rupload/video-upload/{platforms.GRAPH_VERSION}/{vid}"),
                   ("POST", "/api/P1/video_reels"),
                   ("GET", f"/api/{vid}"), ("GET", f"/api/{vid}")]  # chờ đăng xong
    start, rup, finish = fake.requests[:3]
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
        run(up, "instagram", tmp_path, 1000, kind="reel", upload_poll_timeout_seconds="3")
    assert not e.value.permanent  # chưa media_publish: tải lại an toàn
    assert not fake.find("instagram", "POST", r"/api/IG1/media_publish")


def test_ig_permalink_failure_still_returns_result(fake, up, tmp_path):
    """Đã đăng xong mà không lấy được permalink: không được báo lỗi (sẽ đăng trùng)."""
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "GET", r"/api/igm\d+", DROP)
    res, _ = run(up, "instagram", tmp_path, 1000, kind="reel")
    assert res.remote_id.startswith("igm") and res.url is None


# ------------------------------------------------------------------ lỗi
@pytest.mark.parametrize("platform,method,pattern,kind,size", [
    ("youtube", "PUT", r"/upload/videos", "short", CHUNK + 10),  # khúc đầu + hỏi phiên đều rớt
    ("tiktok", "PUT", r"/upload-video/.+", "short", 2 * CHUNK),  # khúc đầu (chưa phải cuối)
    ("facebook", "POST", r"/rupload/.+", "reel", 1000),
    ("facebook", "POST", r"/upload/P1/videos", "page_video", 1000),
    ("instagram", "POST", r"/rupload/.+", "reel", 1000),
])
def test_upload_network_drop_is_temporary(fake, up, tmp_path, platform, method, pattern, kind,
                                          size):
    if platform == "youtube":
        fake.respond_once(platform, method, pattern, DROP)
    if kind == "page_video":  # rớt ở khúc transfer, không phải lúc start
        fake.respond_once("facebook", "POST", r"/upload/P1/videos",
                          (200, {"video_id": "v9", "upload_session_id": "s9",
                                 "start_offset": "0", "end_offset": "1000"}))
    fake.respond_once(platform, method, pattern, DROP)
    with pytest.raises(PlatformError) as e:
        run(up, platform, tmp_path, size, kind=kind)
    assert e.value.permanent is False
    assert RECOVER_MESSAGE not in e.value.message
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


def test_youtube_5xx_on_chunk_queries_session_and_resumes(fake, up, tmp_path):
    fake.respond_once("youtube", "PUT", r"/upload/videos",
                      (503, {"error": {"code": 503, "message": "Backend Error"}}))
    res, path = run(up, "youtube", tmp_path, 1000)
    ranges = [r.headers["content-range"] for r in fake.find("youtube", "PUT")]
    assert ranges == ["bytes 0-999/1000", "bytes */1000", "bytes 0-999/1000"]
    assert res.url.startswith("https://www.youtube.com/watch?v=")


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
    (folder / "video" / "phan_01.mp4").write_bytes(b"x" * (CHUNK + 10))
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)  # rớt giữa chừng (khúc 1)
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)  # hỏi phiên cũng rớt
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


# ------------------------------------------------------------------ Q12: sau điểm cam kết
def assert_recover(e):
    assert e.value.permanent is True
    assert e.value.message.startswith(RECOVER_MESSAGE + " (")
    assert all(t not in e.value.message for t in TOKENS.values())


def test_youtube_drop_mid_chunk_resumes_via_session_query(fake, up, tmp_path):
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)
    size = CHUNK + 100
    res, path = run(up, "youtube", tmp_path, size)
    ranges = [r.headers["content-range"] for r in fake.find("youtube", "PUT")]
    assert ranges == [f"bytes 0-{CHUNK - 1}/{size}", f"bytes */{size}",
                      f"bytes 0-{CHUNK - 1}/{size}", f"bytes {CHUNK}-{size - 1}/{size}"]
    q = fake.find("youtube", "PUT")[1]
    assert q.body == b"" and q.bearer == TOKENS["youtube"]
    sid = q.query["upload_id"]
    assert sha(fake.bytes_of(sid)) == sha(path.read_bytes()) and res.remote_id


def test_youtube_final_chunk_lost_response_query_finds_video(fake, up, tmp_path):
    """Khúc cuối đã tới máy chủ nhưng phản hồi mất: hỏi phiên → 201 có mã → thành công."""
    def lost(f, r):
        FakePlatforms._yt_put(f, r)  # máy chủ nhận đủ, tạo video
        return DROP
    fake.add_route("youtube", "PUT", r"/upload/videos", lambda f, r: (
        fake._routes.pop(0), lost(f, r))[1])  # chỉ lần đầu
    res, _ = run(up, "youtube", tmp_path, 1000)
    puts = fake.find("youtube", "PUT")
    assert [r.headers["content-range"] for r in puts] == ["bytes 0-999/1000", "bytes */1000"]
    assert res.remote_id.startswith("ytvid") and len(fake.find("youtube", "POST")) == 1


def test_youtube_final_chunk_drop_and_query_fails_is_recover(fake, up, tmp_path):
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert_recover(e)


def test_youtube_final_201_without_id_is_recover(fake, up, tmp_path):
    fake.respond_once("youtube", "PUT", r"/upload/videos", (201, {"kind": "youtube#video"}))
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert_recover(e)


def test_tiktok_final_chunk_drop_is_recover(fake, up, tmp_path):
    fake.respond_once("tiktok", "PUT", r"/upload-video/.+", DROP)
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000)
    assert_recover(e)
    assert not fake.find("tiktok", "POST", r"/api/post/publish/status/fetch/")


def test_tiktok_transient_status_errors_are_retried_within_poll(fake, up, tmp_path):
    fake.respond_once("tiktok", "POST", r"/api/post/publish/status/fetch/", DROP)
    fake.respond_once("tiktok", "POST", r"/api/post/publish/status/fetch/",
                      (500, {"error": {"code": "internal_error", "message": "lỗi"}}))
    res, _ = run(up, "tiktok", tmp_path, 1000)
    assert res.remote_id.startswith("v_pub_file~")
    assert len(fake.find("tiktok", "POST", r"/api/post/publish/status/fetch/")) == 4


def test_tiktok_status_fetch_failing_until_timeout_is_recover(fake, up, tmp_path):
    fake.add_route("tiktok", "POST", r"/api/post/publish/status/fetch/", lambda f, r: DROP)
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000, upload_poll_timeout_seconds="5")
    assert_recover(e)
    assert "Lỗi mạng" in e.value.message


def test_facebook_reel_finish_drop_is_recover(fake, up, tmp_path):
    fake.respond_once("facebook", "POST", r"/api/P1/video_reels",
                      (200, {"video_id": "fbreel77"}))
    fake.uploads["fbreel77"] = {"data": bytearray(), "page": "P1", "kind": "reel"}
    fake.respond_once("facebook", "POST", r"/api/P1/video_reels", DROP)
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel")
    assert_recover(e)


def test_facebook_reel_finish_without_success_is_recover(fake, up, tmp_path):
    fake.respond_once("facebook", "POST", r"/api/P1/video_reels",
                      (200, {"video_id": "fbreel78"}))
    fake.uploads["fbreel78"] = {"data": bytearray(), "page": "P1", "kind": "reel"}
    fake.respond_once("facebook", "POST", r"/api/P1/video_reels", (200, {"success": False}))
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel")
    assert_recover(e)


def test_facebook_reel_polls_status_until_published(fake, up, tmp_path):
    res, _ = run(up, "facebook", tmp_path, 1000, kind="reel")
    gets = fake.find("facebook", "GET", r"/api/fbreel\d+")
    assert len(gets) == 2 and all(g.query["fields"] == "status" for g in gets)
    assert all(g.bearer == TOKENS["facebook"] for g in gets)
    assert res.url == f"https://www.facebook.com/reel/{res.remote_id}"


def test_facebook_reel_processing_error_is_permanent(fake, up, tmp_path):
    fake.fb_reel_status_seq = [{"video_status": "error", "processing_phase": {
        "status": "error", "error": {"message": "Tỉ lệ khung hình không hỗ trợ"}}}]
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel")
    assert e.value.permanent and "Tỉ lệ khung hình không hỗ trợ" in e.value.message
    assert RECOVER_MESSAGE not in e.value.message


def test_facebook_reel_status_timeout_is_recover(fake, up, tmp_path):
    fake.fb_reel_status_seq = [{"video_status": "processing",
                                "publishing_phase": {"status": "not_started"}}]
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel", upload_poll_timeout_seconds="5")
    assert_recover(e)


def test_facebook_page_video_finish_drop_is_recover(fake, up, tmp_path):
    def drop_finish(f, r):
        if b"finish" in r.body:
            return DROP
        return FakePlatforms._fb_page_video(f, r)
    fake.add_route("facebook", "POST", r"/upload/([^/]+)/videos", drop_finish)
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="page_video")
    assert_recover(e)


def test_instagram_publish_drop_is_recover(fake, up, tmp_path):
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "POST", r"/api/IG1/media_publish", DROP)
    with pytest.raises(PlatformError) as e:
        run(up, "instagram", tmp_path, 1000, kind="reel")
    assert_recover(e)


def test_instagram_publish_without_id_is_recover(fake, up, tmp_path):
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "POST", r"/api/IG1/media_publish", (200, {}))
    with pytest.raises(PlatformError) as e:
        run(up, "instagram", tmp_path, 1000, kind="reel")
    assert_recover(e)


def test_recover_error_goes_to_loi_without_retry(fake, tmp_path):
    from congty.posting.uploaders import REGISTRY
    store, secrets, ids = _outbox_setup(tmp_path, ("instagram",), "reel")
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "POST", r"/api/IG1/media_publish", DROP)
    process_due(store, secrets, REGISTRY, time.time(), log=lambda *a, **k: None)
    p = get_post(store, ids["instagram"])
    assert p.status == "loi" and p.error.startswith(RECOVER_MESSAGE) and p.next_try_at is None
    store.close()


# ------------------------------------------------------------------ Q13: hạn mức / tốc độ
def _outbox_setup(tmp_path, plats, kind="short", size=5000):
    store = Store(tmp_path / "congty.db")
    secrets = SecretsStore(tmp_path / "sec" / "secrets.json")
    pid = store.create_project("video_ai", "truyện", "auto", False)
    folder = tmp_path / "du_an"
    (folder / "video").mkdir(parents=True)
    (folder / "video" / "phan_01.mp4").write_bytes(b"x" * size)
    store.set_project(pid, folder=str(folder), title="T", status="done")
    now = time.time()
    ids = {}
    for p in plats:
        a = acc.upsert_account(store, p, REMOTE[p], f"TK {p}")
        secrets.set(acc.token_key(a.id), {"access_token": TOKENS[p],
                                          "expires_at": now + 30 * 86400})
        with store._conn:
            cur = store._conn.execute(
                "INSERT INTO posts (project_id, account_id, platform, kind, file, title, caption,"
                " scheduled_at, status, attempts, created_at) VALUES (?,?,?,?,?,?,?,?,'cho',0,?)",
                (pid, a.id, p, kind, "video/phan_01.mp4", "T - Phần 1", "cap", now, now))
        ids[p] = cur.lastrowid
    return store, secrets, ids


def test_tiktok_403_daily_cap_waits_until_after_midnight_without_attempt(fake, tmp_path):
    from datetime import datetime, timedelta

    from congty.posting.uploaders import REGISTRY
    store, secrets, ids = _outbox_setup(tmp_path, ("tiktok",))
    fake.respond_once("tiktok", "POST", r"/api/post/publish/video/init/",
                      (403, {"error": {"code": "spam_risk_too_many_posts",
                                       "message": "daily post cap reached"}}))
    now = time.time()
    process_due(store, secrets, REGISTRY, now, log=lambda *a, **k: None)
    p = get_post(store, ids["tiktok"])
    midnight = (datetime.now() + timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                            microsecond=0).timestamp()
    assert p.status == "cho" and p.attempts == 0
    assert midnight + 590 <= p.next_try_at <= midnight + 610 + 5
    assert DAILY_CAP_MESSAGE in p.error
    store.close()


def test_tiktok_daily_cap_in_200_body(fake, up, tmp_path):
    fake.respond_once("tiktok", "POST", r"/api/post/publish/creator_info/query/",
                      (200, {"data": {}, "error": {"code": "reached_active_user_cap",
                                                   "message": "cap", "log_id": "x"}}))
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000)
    assert not e.value.permanent and e.value.retry_after and DAILY_CAP_MESSAGE in e.value.message


def test_youtube_403_rate_limit_is_temporary(fake, up, tmp_path):
    fake.respond_once("youtube", "POST", r"/upload/videos", (403, {"error": {
        "code": 403, "message": "Rate limit", "errors": [{"reason": "rateLimitExceeded"}]}}))
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert e.value.permanent is False and e.value.retry_after is None


def test_youtube_quota_exceeded_is_daily_cap(fake, up, tmp_path):
    fake.respond_once("youtube", "POST", r"/upload/videos", (403, {"error": {
        "code": 403, "message": "quota", "errors": [{"reason": "quotaExceeded"}]}}))
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert e.value.permanent is False and e.value.retry_after > 600


def test_meta_code_4_is_temporary(fake, up, tmp_path):
    fake.respond_once("facebook", "POST", r"/api/P1/video_reels", (400, {"error": {
        "message": "Application request limit reached", "code": 4}}))
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel")
    assert e.value.permanent is False and e.value.retry_after is None


def test_ig_publish_daily_cap_is_rescheduled_not_recover(fake, up, tmp_path):
    """Từ chối rõ ràng vì hạn mức (chưa đăng) ở media_publish: hẹn lại, không RECOVER."""
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "POST", r"/api/IG1/media_publish", (400, {"error": {
        "message": "Too many posts", "code": 9, "error_subcode": 2207042}}))
    with pytest.raises(PlatformError) as e:
        run(up, "instagram", tmp_path, 1000, kind="reel")
    assert e.value.permanent is False and e.value.retry_after
    assert RECOVER_MESSAGE not in e.value.message


def test_classify_error_codes():
    from datetime import datetime

    from congty.posting.http import classify_error
    g = lambda r: {"error": {"code": 403, "message": "x", "errors": [{"reason": r}]}}  # noqa
    assert classify_error(g("rateLimitExceeded")) == "transient"
    assert classify_error(g("userRateLimitExceeded")) == "transient"
    assert classify_error(g("quotaExceeded")) == "daily"
    assert classify_error(g("forbidden")) is None
    assert classify_error({"error": {"code": "spam_risk_too_many_posts"}}) == "daily"
    assert classify_error({"error": {"code": "rate_limit_exceeded"}}) == "transient"
    assert classify_error({"error": {"code": "invalid_param"}}) is None
    for code in (1, 2, 4, 17, 32, 341, 613):
        assert classify_error({"error": {"code": code}}) == "transient"
    assert classify_error({"error": {"code": 100, "is_transient": True}}) == "transient"
    assert classify_error({"error": {"code": 9}}) == "daily"
    assert classify_error({"error": {"code": 100, "error_subcode": 2207042}}) == "daily"
    assert classify_error({"error": {"code": 100}}) is None
    assert until_after_midnight(datetime(2026, 12, 3, 23, 0)) == 3600 + 600


# ------------------------------------------------------------------ Q14
def test_youtube_description_cut_by_utf8_bytes():
    from congty.posting.uploaders.youtube import _metadata
    post = make_post("youtube", caption="Đường về nhà ma ám " * 600)
    desc = _metadata(post, {})["snippet"]["description"]
    assert len(desc.encode("utf-8")) <= 5000 and len(desc.encode("utf-8")) > 4990
    assert "�" not in desc


def test_tiktok_too_long_for_creator_is_permanent_before_upload(fake, up, tmp_path, monkeypatch):
    from congty.posting.uploaders import _common
    monkeypatch.setattr(_common, "video_duration", lambda path: 700.0)  # creator max 600
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000)
    assert e.value.permanent and "700" in e.value.message and "600" in e.value.message
    assert not fake.find("tiktok", "POST", r"/api/post/publish/video/init/")
    assert not fake.find("tiktok", "PUT")


# ------------------------------------------------------------------ Q12 vòng 2: hỏi sau cam kết
def test_youtube_final_drop_query_4xx_is_recover(fake, up, tmp_path):
    fake.respond_once("youtube", "PUT", r"/upload/videos", DROP)
    fake.respond_once("youtube", "PUT", r"/upload/videos",
                      (404, {"error": {"code": 404, "message": "Not Found"}}))
    with pytest.raises(PlatformError) as e:
        run(up, "youtube", tmp_path, 1000)
    assert_recover(e)
    assert "Not Found" in e.value.message


@pytest.mark.parametrize("resp", [
    (401, {"error": {"code": "access_token_invalid", "message": "expired"}}),
    (400, {"error": {"code": "invalid_publish_id", "message": "không có"}}),
    (200, {"data": {}, "error": {"code": "scope_not_authorized", "message": "scope"}}),
])
def test_tiktok_status_query_4xx_after_final_chunk_is_recover(fake, up, tmp_path, resp):
    fake.respond_once("tiktok", "POST", r"/api/post/publish/status/fetch/", resp)
    with pytest.raises(PlatformError) as e:
        run(up, "tiktok", tmp_path, 1000)
    assert_recover(e)
    assert len(fake.find("tiktok", "POST", r"/api/post/publish/status/fetch/")) == 1


@pytest.mark.parametrize("ids", ["7300", [None], [{"x": 1}], [True], ["abc/def"], 5])
def test_tiktok_malformed_post_id_still_success(fake, up, tmp_path, ids):
    fake.add_route("tiktok", "POST", r"/api/post/publish/status/fetch/", lambda f, r: (
        200, {"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": ids},
              "error": {"code": "ok", "message": "", "log_id": "x"}}))
    res, _ = run(up, "tiktok", tmp_path, 1000, da_kiem_duyet_tiktok="1")
    assert res.remote_id.startswith("v_pub_file~") and res.url is None


def test_tiktok_creator_username_odd_gives_no_url(fake, up, tmp_path):
    fake.tiktok_post_ids = [7300000000000000002]
    fake.tiktok_username = None
    res, _ = run(up, "tiktok", tmp_path, 1000, da_kiem_duyet_tiktok="1")
    assert res.remote_id == "7300000000000000002" and res.url is None


def test_facebook_reel_status_query_4xx_after_finish_is_recover(fake, up, tmp_path):
    fake.respond_once("facebook", "GET", r"/api/fbreel\d+", (400, {"error": {
        "message": "Unsupported get request", "type": "GraphMethodException", "code": 100}}))
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel")
    assert_recover(e)
    assert "Unsupported get request" in e.value.message


def test_facebook_reel_status_daily_cap_after_finish_is_recover(fake, up, tmp_path):
    """Kể cả lỗi hạn mức khi HỎI (sau finish) cũng không được hẹn tải lại."""
    fake.respond_once("facebook", "GET", r"/api/fbreel\d+", (400, {"error": {
        "message": "limit", "code": 9}}))
    with pytest.raises(PlatformError) as e:
        run(up, "facebook", tmp_path, 1000, kind="reel", upload_poll_timeout_seconds="0")
    assert_recover(e)
    assert e.value.retry_after is None


def test_instagram_permalink_4xx_after_publish_still_success(fake, up, tmp_path):
    fake.ig_status_seq = ["FINISHED"]
    fake.respond_once("instagram", "GET", r"/api/igm\d+", (400, {"error": {
        "message": "Unsupported get request", "code": 100}}))
    res, _ = run(up, "instagram", tmp_path, 1000, kind="reel")
    assert res.remote_id.startswith("igm") and res.url is None


def test_instagram_permalink_unexpected_exception_after_publish_still_success(
        fake, up, tmp_path, monkeypatch):
    """Lỗi bất ngờ (không phải PlatformError) khi hỏi permalink: bài đã lên → vẫn thành công."""
    import congty.posting.uploaders.instagram as ig
    real = ig.request_json

    def flaky(method, url, **kw):
        if method == "GET" and (kw.get("params") or {}).get("fields") == "permalink":
            raise ValueError("dữ liệu lạ")
        return real(method, url, **kw)

    monkeypatch.setattr(ig, "request_json", flaky)
    fake.ig_status_seq = ["FINISHED"]
    res, _ = run(up, "instagram", tmp_path, 1000, kind="reel")
    assert res.remote_id.startswith("igm") and res.url is None


@pytest.mark.parametrize("data", [
    {"error": 5}, {"error": {"code": 100, "error_subcode": [1]}},
    {"error": {"code": 403, "errors": 7}}, {"error": {"code": 403, "errors": [{"reason": []}]}},
    {"error": {"code": ["x"]}}, [], None, "x",
])
def test_classify_error_odd_shapes_return_none(data):
    from congty.posting.http import _error_from_body, classify_error
    assert classify_error(data) is None
    import json as _json
    err = _error_from_body(_json.dumps(data).encode(), 400)
    assert err.permanent is True


def test_recover_error_never_goes_back_to_cho_when_account_needs_relogin(tmp_path):
    """Lỗi RECOVER (vĩnh viễn) xảy ra lúc tài khoản vừa bị đánh dấu cần đăng nhập lại:
    vẫn `loi`, không quay về `cho` (sẽ tải lại → đăng trùng)."""
    store, secrets, ids = _outbox_setup(tmp_path, ("youtube",))
    a = acc.find_account(store, "youtube", REMOTE["youtube"])

    def uploader(post, account, token, path, settings):
        with store._conn:
            store._conn.execute("UPDATE accounts SET status='can_dang_nhap_lai' WHERE id=?",
                                (account.id,))
        raise PlatformError(f"{RECOVER_MESSAGE} (Lỗi mạng)", True, None)
    process_due(store, secrets, {"youtube": uploader}, time.time(), log=lambda *a, **k: None)
    p = get_post(store, ids["youtube"])
    assert p.status == "loi" and p.error.startswith(RECOVER_MESSAGE) and a is not None
    store.close()
