import hashlib
import http.client
import json
import re
import threading
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from congty.posting import accounts as acc
from congty.posting import http as phttp
from congty.posting import oauth, platforms
from congty.posting.http import PlatformError
from congty.secrets_store import SecretsStore
from congty.web.server import make_server, start_in_thread
from fakes.fake_platforms import DROP, FakePlatforms, hex256, s256
from test_engine import env  # noqa: F401

REDIRECT = "http://127.0.0.1:9123/oauth/{}/callback"


@pytest.fixture
def fake():
    f = FakePlatforms().start()
    platforms.override_base_urls(f.urls())
    yield f
    platforms.override_base_urls({})
    f.stop()


@pytest.fixture
def ctx(env, fake):
    env.secrets = SecretsStore(env.tmp / "sec" / "secrets.json")
    env.fake = fake
    for app, p in (("youtube", "youtube"), ("tiktok", "tiktok"), ("meta", "facebook")):
        cid, csec = fake.client[p]
        env.secrets.set(f"app:{app}", {"client_id": cid, "client_secret": csec})
    return env


def follow_auth(url: str) -> dict:
    """Trình duyệt giả: mở trang đăng nhập (giả) và lấy query nền tảng gửi về callback."""
    u = urlsplit(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.request("GET", f"{u.path}?{u.query}")
    r = c.getresponse()
    r.read()
    c.close()
    assert r.status == 302, r.status
    return {k: v[0] for k, v in parse_qs(urlsplit(r.getheader("Location")).query).items()}


def connect(e, platform):
    redirect = REDIRECT.format(platform)
    url = oauth.start(platform, redirect, e.store, e.secrets)
    query = follow_auth(url)
    return oauth.finish(platform, query, redirect, e.store, e.secrets)


def pending_key(state: str) -> str:
    return "oauth_pending:" + hashlib.sha256(state.encode()).hexdigest()


def all_secret_text(e) -> str:
    return json.dumps({k: e.secrets.get(k) for k in e.secrets.keys()})


# ---------------------------------------------------------------- PKCE
def test_pkce_formats():
    v = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    # RFC 7636 phụ lục B
    assert oauth.pkce_challenge(v, "s256") == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert oauth.pkce_challenge(v, "hex") == hashlib.sha256(v.encode()).hexdigest()


def test_tiktok_pkce_challenge_format(ctx):
    url = oauth.start("tiktok", REDIRECT.format("tiktok"), ctx.store, ctx.secrets)
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith(platforms.PLATFORMS["tiktok"]["auth_url"] + "?")
    assert q["client_key"] == ctx.fake.client["tiktok"][0] and "client_id" not in q
    assert q["response_type"] == "code" and q["scope"] == "user.info.basic,video.publish"
    assert q["code_challenge_method"] == "S256"
    assert re.fullmatch(r"[0-9a-f]{64}", q["code_challenge"])  # hex, không phải base64url
    pending = ctx.secrets.get(pending_key(q['state']))
    v = pending["verifier"]
    assert 43 <= len(v) <= 128 and re.fullmatch(r"[A-Za-z0-9\-._~]+", v)
    assert q["code_challenge"] == hex256(v)
    assert pending["expires_at"] == pytest.approx(oauth._now() + 600, abs=5)


def test_tiktok_connect(ctx):
    r = connect(ctx, "tiktok")
    [a] = acc.list_accounts(ctx.store)
    assert r == {"accounts": [{"id": a.id, "platform": "tiktok", "name": "Truyện Ma TikTok"}]}
    assert (a.platform, a.remote_id, a.status) == ("tiktok", "tt-open-1", "ok")
    assert a.token_expires_at == pytest.approx(oauth._now() + 180 * 86400, abs=10)
    tok = ctx.secrets.get(acc.token_key(a.id))
    assert tok["access_token"].startswith("ACCESS1") and tok["refresh_token"].startswith("REFRESH1")
    [tr] = ctx.fake.find("tiktok", "POST", "/token")
    assert tr.form["grant_type"] == "authorization_code" and tr.form["code_verifier"]
    assert tr.form["client_key"] == ctx.fake.client["tiktok"][0]
    [ur] = ctx.fake.find("tiktok", "GET", "/api/user/info/")
    assert ur.query["fields"] == "open_id,display_name"
    assert ur.bearer == tok["access_token"]
    assert not [k for k in ctx.secrets.keys() if k.startswith("oauth_pending:")]


def test_youtube_connect_creates_account_with_refresh_token(ctx):
    url = oauth.start("youtube", REDIRECT.format("youtube"), ctx.store, ctx.secrets)
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert q["access_type"] == "offline" and q["prompt"] == "consent"
    assert q["scope"] == ("https://www.googleapis.com/auth/youtube.upload "
                          "https://www.googleapis.com/auth/youtube.readonly")
    assert q["code_challenge_method"] == "S256"
    v = ctx.secrets.get(pending_key(q['state']))["verifier"]
    assert q["code_challenge"] == s256(v)
    r = oauth.finish("youtube", follow_auth(url), REDIRECT.format("youtube"), ctx.store, ctx.secrets)
    [a] = acc.list_accounts(ctx.store)
    assert r["accounts"] == [{"id": a.id, "platform": "youtube", "name": "Kênh Truyện Ma"}]
    assert a.remote_id == "UC_kenh_ma"
    tok = ctx.secrets.get(acc.token_key(a.id))
    assert tok["refresh_token"].startswith("REFRESH1")
    assert tok["expires_at"] == pytest.approx(oauth._now() + 3599, abs=10)
    [cr] = ctx.fake.find("youtube", "GET", "/api/channels")
    assert cr.query == {"part": "snippet", "mine": "true"}
    assert cr.bearer == tok["access_token"]
    # nối lại cùng kênh: giữ id, đổi token
    connect(ctx, "youtube")
    [b] = acc.list_accounts(ctx.store)
    assert b.id == a.id and ctx.secrets.get(acc.token_key(a.id)) != tok


def test_facebook_choose_pages_then_accounts_created(ctx):
    url = oauth.start("facebook", REDIRECT.format("facebook"), ctx.store, ctx.secrets)
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith(platforms.PLATFORMS["facebook"]["auth_url"] + "?")
    assert q["scope"] == "pages_show_list,pages_read_engagement,pages_manage_posts,publish_video"
    assert "code_challenge" not in q and q["response_type"] == "code"
    r = oauth.finish("facebook", follow_auth(url), REDIRECT.format("facebook"), ctx.store,
                     ctx.secrets)
    assert r["choose"] == [{"remote_id": "P1", "name": "Trang Truyện Ma"},
                           {"remote_id": "P2", "name": "Trang Phụ"}]
    assert acc.list_accounts(ctx.store) == []  # chưa chọn thì chưa lưu tài khoản
    text = json.dumps(r)
    assert "PAGE-TOKEN" not in text and "EAA" not in text
    # đổi token ngắn hạn → dài hạn, rồi lấy Trang bằng token dài hạn
    t1, t2 = ctx.fake.find("facebook", "POST", "/token")
    assert "code" in t1.form and t2.form["grant_type"] == "fb_exchange_token"
    [pr] = ctx.fake.find("facebook", "GET", "/api/me/accounts")
    assert pr.query["fields"] == "id,name,access_token,instagram_business_account{id,username}"
    assert pr.bearer.startswith("EAALONG")
    with pytest.raises(oauth.OAuthError):
        oauth.choose(r["pending_id"], [], ctx.store, ctx.secrets)
    with pytest.raises(oauth.OAuthError):
        oauth.choose(r["pending_id"], ["P-khong-co"], ctx.store, ctx.secrets)
    out = oauth.choose(r["pending_id"], ["P2"], ctx.store, ctx.secrets)
    [a] = acc.list_accounts(ctx.store)
    assert out == {"accounts": [{"id": a.id, "platform": "facebook", "name": "Trang Phụ"}]}
    assert (a.remote_id, a.status) == ("P2", "ok")
    # mã Trang lấy bằng mã người dùng dài hạn không hết hạn → không bắt đăng nhập lại sau 60 ngày
    assert a.token_expires_at is None
    tok = ctx.secrets.get(acc.token_key(a.id))
    assert tok["access_token"] == "PAGE-TOKEN-2" and tok["user_access_token"].startswith("EAALONG")
    assert tok["expires_at"] is None
    # chỉ dùng được một lần
    with pytest.raises(oauth.OAuthError):
        oauth.choose(r["pending_id"], ["P1"], ctx.store, ctx.secrets)
    assert len(acc.list_accounts(ctx.store)) == 1


def test_instagram_lists_linked_accounts(ctx):
    url = oauth.start("instagram", REDIRECT.format("instagram"), ctx.store, ctx.secrets)
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert q["client_id"] == ctx.fake.client["facebook"][0]  # cùng ứng dụng Meta
    assert q["scope"] == ("pages_show_list,pages_read_engagement,pages_manage_posts,"
                          "publish_video,instagram_basic,instagram_content_publish")
    r = oauth.finish("instagram", follow_auth(url), REDIRECT.format("instagram"), ctx.store,
                     ctx.secrets)
    assert r["choose"] == [{"remote_id": "IG1", "name": "@truyen_ma"}]  # chỉ Trang có IG liên kết
    out = oauth.choose(r["pending_id"], ["IG1"], ctx.store, ctx.secrets)
    [a] = acc.list_accounts(ctx.store)
    assert out["accounts"] == [{"id": a.id, "platform": "instagram", "name": "@truyen_ma"}]
    tok = ctx.secrets.get(acc.token_key(a.id))
    assert tok["access_token"].startswith("EAALONG")
    assert tok["page_id"] == "P1" and tok["page_access_token"] == "PAGE-TOKEN-1"


def test_instagram_none_linked_is_clear_error(ctx):
    ctx.fake.meta_pages = [{"id": "P2", "name": "Trang Phụ", "access_token": "PAGE-TOKEN-2"}]
    with pytest.raises(oauth.OAuthError) as ei:
        connect(ctx, "instagram")
    assert "Instagram" in str(ei.value)


# ---------------------------------------------------------------- Review Focus 1
@pytest.mark.parametrize("bad", ["missing", "wrong", "other_platform", "expired", "reused"])
def test_callback_bad_state_400_nothing_saved(ctx, bad, monkeypatch):
    redirect = REDIRECT.format("youtube")
    url = oauth.start("youtube", redirect, ctx.store, ctx.secrets)
    query = follow_auth(url)
    if bad == "missing":
        query.pop("state")
    elif bad == "wrong":
        query["state"] = "khong-phai-state"
    elif bad == "other_platform":
        tt = oauth.start("tiktok", REDIRECT.format("tiktok"), ctx.store, ctx.secrets)
        query["state"] = parse_qs(urlsplit(tt).query)["state"][0]
    elif bad == "expired":
        t = oauth._now()
        monkeypatch.setattr(oauth, "_now", lambda: t + 601)
    elif bad == "reused":
        oauth.finish("youtube", dict(query), redirect, ctx.store, ctx.secrets)
        before = all_secret_text(ctx)
        n = len(acc.list_accounts(ctx.store))
    with pytest.raises(oauth.OAuthError) as ei:
        oauth.finish("youtube", query, redirect, ctx.store, ctx.secrets)
    assert ei.value.status == 400
    assert "Phiên đăng nhập" in str(ei.value)
    if bad == "reused":
        assert len(acc.list_accounts(ctx.store)) == n and all_secret_text(ctx) == before
    else:
        assert acc.list_accounts(ctx.store) == []
        assert not [k for k in ctx.secrets.keys() if k.startswith("token:")]
    assert not ctx.fake.find("youtube", "POST", "/token")[1 if bad == "reused" else 0:]


def test_callback_error_param_400(ctx):
    redirect = REDIRECT.format("tiktok")
    url = oauth.start("tiktok", redirect, ctx.store, ctx.secrets)
    state = parse_qs(urlsplit(url).query)["state"][0]
    with pytest.raises(oauth.OAuthError) as ei:
        oauth.finish("tiktok", {"error": "access_denied", "error_description": "Người dùng từ chối",
                                "state": state, "code": "x"}, redirect, ctx.store, ctx.secrets)
    assert ei.value.status == 400 and "từ chối" in str(ei.value)
    assert acc.list_accounts(ctx.store) == [] and not ctx.fake.find("tiktok", "POST", "/token")
    assert ctx.secrets.get(pending_key(state)) is None  # state đã dùng xong


def test_start_without_app_credentials(ctx):
    ctx.secrets.delete("app:meta")
    with pytest.raises(oauth.OAuthError) as ei:
        oauth.start("instagram", REDIRECT.format("instagram"), ctx.store, ctx.secrets)
    assert ei.value.status == 400 and "Meta" in str(ei.value)
    with pytest.raises(oauth.OAuthError):
        oauth.start("zalo", "x", ctx.store, ctx.secrets)


def test_expired_pending_entries_purged(ctx, monkeypatch):
    oauth.start("youtube", REDIRECT.format("youtube"), ctx.store, ctx.secrets)
    t = oauth._now()
    monkeypatch.setattr(oauth, "_now", lambda: t + 601)
    oauth.start("tiktok", REDIRECT.format("tiktok"), ctx.store, ctx.secrets)
    pend = [ctx.secrets.get(k) for k in ctx.secrets.keys() if k.startswith("oauth_pending:")]
    assert [p["platform"] for p in pend] == ["tiktok"]


def test_token_exchange_failure_saves_nothing_and_hides_secrets(ctx):
    ctx.fake.respond_once("youtube", "POST", "/token",
                          (400, {"error": "invalid_grant", "error_description": "Bad code"}))
    with pytest.raises(PlatformError) as ei:
        connect(ctx, "youtube")
    msg = str(ei.value)
    assert "Bad code" in msg and ei.value.permanent and ei.value.status == 400
    assert "yt-secret" not in msg and "code_verifier" not in msg and "http" not in msg
    assert acc.list_accounts(ctx.store) == []


# ---------------------------------------------------------------- access_token / refresh
def _connected(ctx, platform):
    connect(ctx, platform)
    [a] = acc.list_accounts(ctx.store)
    return a


def test_access_token_fresh_no_refresh(ctx):
    a = _connected(ctx, "youtube")
    tok = ctx.secrets.get(acc.token_key(a.id))
    assert oauth.access_token(a.id, ctx.store, ctx.secrets) == tok["access_token"]
    assert len(ctx.fake.find("youtube", "POST", "/token")) == 1


@pytest.mark.parametrize("platform", ["youtube", "tiktok"])
def test_refresh_when_less_than_5_minutes(ctx, platform, monkeypatch):
    a = _connected(ctx, platform)
    old = ctx.secrets.get(acc.token_key(a.id))
    monkeypatch.setattr(oauth, "_now", lambda: old["expires_at"] - 299)
    new = oauth.access_token(a.id, ctx.store, ctx.secrets)
    assert new.startswith("ACCESS2") and new != old["access_token"]
    rr = ctx.fake.find(platform, "POST", "/token")[-1]
    assert rr.form["grant_type"] == "refresh_token"
    assert rr.form["refresh_token"] == old["refresh_token"]
    saved = ctx.secrets.get(acc.token_key(a.id))
    assert saved["access_token"] == new
    assert saved["expires_at"] == pytest.approx(old["expires_at"] - 299 + 3600, abs=1)
    if platform == "tiktok":  # TikTok xoay vòng refresh token
        assert saved["refresh_token"].startswith("REFRESH2")
    else:  # Google không trả refresh token mới: giữ cái cũ
        assert saved["refresh_token"] == old["refresh_token"]


def test_refresh_failure_marks_relogin_and_toasts_once(ctx, monkeypatch):
    a = _connected(ctx, "youtube")
    ctx.fake.refresh_ok["youtube"] = False
    exp = ctx.secrets.get(acc.token_key(a.id))["expires_at"]
    monkeypatch.setattr(oauth, "_now", lambda: exp + 10)
    for _ in range(3):
        with pytest.raises(PlatformError) as ei:
            oauth.access_token(a.id, ctx.store, ctx.secrets)
        assert str(ei.value) == "Tài khoản cần đăng nhập lại" and ei.value.permanent is False
    assert acc.get_account(ctx.store, a.id).status == "can_dang_nhap_lai"
    assert len(ctx.toasts) == 1 and "Kênh Truyện Ma" in ctx.toasts[0]
    assert "cần đăng nhập lại" in ctx.toasts[0]
    assert len(ctx.fake.find("youtube", "POST", "/token")) == 2  # thử làm mới đúng 1 lần
    tok_text = json.dumps(ctx.secrets.get(acc.token_key(a.id)))
    assert all(tok not in e.message for e in ctx.store.events(50)
               for tok in json.loads(tok_text).values() if isinstance(tok, str) and len(tok) > 8)
    # nối lại → ok
    connect(ctx, "youtube")
    assert acc.get_account(ctx.store, a.id).status == "ok"


def test_refresh_network_error_is_temporary_not_relogin(ctx, monkeypatch):
    a = _connected(ctx, "tiktok")
    exp = ctx.secrets.get(acc.token_key(a.id))["expires_at"]
    monkeypatch.setattr(oauth, "_now", lambda: exp + 10)
    ctx.fake.respond_once("tiktok", "POST", "/token", DROP)
    with pytest.raises(PlatformError) as ei:
        oauth.access_token(a.id, ctx.store, ctx.secrets)
    assert ei.value.permanent is False
    assert acc.get_account(ctx.store, a.id).status == "ok" and ctx.toasts == []
    assert oauth.access_token(a.id, ctx.store, ctx.secrets).startswith("ACCESS2")


def test_concurrent_refresh_happens_once(ctx, monkeypatch):
    a = _connected(ctx, "tiktok")
    exp = ctx.secrets.get(acc.token_key(a.id))["expires_at"]
    monkeypatch.setattr(oauth, "_now", lambda: exp + 10)
    out = []

    def go():
        s = SecretsStore(ctx.secrets.path)
        from congty.store import Store
        st = Store(ctx.store.db_path)
        try:
            out.append(oauth.access_token(a.id, st, s))
        finally:
            st.close()

    ts = [threading.Thread(target=go) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(set(out)) == 1 and len(out) == 4
    assert len(ctx.fake.find("tiktok", "POST", "/token")) == 2


def test_meta_expiry_warning(ctx, monkeypatch):
    r = connect(ctx, "instagram")
    oauth.choose(r["pending_id"], ["IG1"], ctx.store, ctx.secrets)
    [a] = acc.list_accounts(ctx.store)
    tok = oauth.access_token(a.id, ctx.store, ctx.secrets)
    assert tok.startswith("EAALONG")
    assert ctx.toasts == []
    exp = a.token_expires_at
    assert exp == pytest.approx(oauth._now() + 60 * 86400, abs=10)
    monkeypatch.setattr(oauth, "_now", lambda: exp - 6 * 86400 - 60)
    for _ in range(2):
        assert oauth.access_token(a.id, ctx.store, ctx.secrets) == tok
    assert len(ctx.toasts) == 1
    assert "@truyen_ma" in ctx.toasts[0] and "cần đăng nhập lại" in ctx.toasts[0]
    assert "6 ngày" in ctx.toasts[0]
    assert acc.get_account(ctx.store, a.id).status == "ok"
    # check_expiry (vòng phục vụ gọi định kỳ) không cảnh báo lặp
    oauth.check_expiry(ctx.store, ctx.secrets)
    assert len(ctx.toasts) == 1
    # hết hạn hẳn → cần đăng nhập lại
    monkeypatch.setattr(oauth, "_now", lambda: exp + 1)
    with pytest.raises(PlatformError) as ei:
        oauth.access_token(a.id, ctx.store, ctx.secrets)
    assert str(ei.value) == "Tài khoản cần đăng nhập lại"
    assert acc.get_account(ctx.store, a.id).status == "can_dang_nhap_lai"
    assert len(ctx.toasts) == 2


def test_facebook_page_token_never_forces_relogin(ctx, monkeypatch):
    r = connect(ctx, "facebook")
    oauth.choose(r["pending_id"], ["P1"], ctx.store, ctx.secrets)
    [a] = acc.list_accounts(ctx.store)
    # cả tài khoản Trang lưu trước bản sửa (còn ghi hạn 60 ngày) cũng không bị bắt đăng nhập lại
    key = acc.token_key(a.id)
    ctx.secrets.set(key, dict(ctx.secrets.get(key), expires_at=oauth._now() + 60 * 86400))
    later = oauth._now() + 400 * 86400
    monkeypatch.setattr(oauth, "_now", lambda: later)
    oauth.check_expiry(ctx.store, ctx.secrets)
    assert oauth.access_token(a.id, ctx.store, ctx.secrets) == "PAGE-TOKEN-1"
    assert acc.get_account(ctx.store, a.id).status == "ok" and ctx.toasts == []


def test_check_expiry_warns_without_posting(ctx, monkeypatch):
    r = connect(ctx, "instagram")
    oauth.choose(r["pending_id"], ["IG1"], ctx.store, ctx.secrets)
    [a] = acc.list_accounts(ctx.store)
    monkeypatch.setattr(oauth, "_now", lambda: a.token_expires_at - 2 * 86400)
    oauth.check_expiry(ctx.store, ctx.secrets)
    oauth.check_expiry(ctx.store, ctx.secrets)
    assert len(ctx.toasts) == 1 and "@truyen_ma" in ctx.toasts[0]


# ---------------------------------------------------------------- http helpers
def test_request_json_error_classes(fake):
    base = fake.base
    fake.add_route("youtube", "GET", r"/x/(\d+)",
                   lambda f, r: (int(r.match.group(1)), {"error": {"message": "thông điệp"}}))
    for status, permanent in ((400, True), (403, True), (404, True), (408, False),
                              (429, False), (500, False), (503, False)):
        with pytest.raises(PlatformError) as ei:
            phttp.request_json("GET", f"{base}/youtube/x/{status}", params={"access_token": "T0K"})
        assert ei.value.status == status and ei.value.permanent is permanent
        assert "thông điệp" in str(ei.value) and "T0K" not in str(ei.value)
    fake.respond_once("youtube", "GET", r"/y", DROP)
    with pytest.raises(PlatformError) as ei:
        phttp.request_json("GET", f"{base}/youtube/y")
    assert ei.value.permanent is False and ei.value.status is None
    with pytest.raises(PlatformError) as ei:  # cổng đóng
        phttp.request_json("GET", "http://127.0.0.1:1/z", timeout=2)
    assert ei.value.permanent is False


def test_request_json_bodies_and_no_redirect(fake):
    fake.add_route("tiktok", "POST", r"/echo",
                   lambda f, r: (200, {"form": r.form, "json": r.json,
                                       "ctype": r.headers.get("content-type")}))
    out = phttp.request_json("POST", f"{fake.base}/tiktok/echo", form={"a": "1 2"})
    assert out["form"] == {"a": "1 2"} and out["ctype"].startswith("application/x-www-form")
    out = phttp.request_json("POST", f"{fake.base}/tiktok/echo", json_body={"b": "ü"})
    assert out["json"] == {"b": "ü"} and out["ctype"].startswith("application/json")
    fake.add_route("tiktok", "GET", r"/redir",
                   lambda f, r: (302, b"", {"Location": f"{f.base}/tiktok/echo"}))
    with pytest.raises(PlatformError):  # không theo chuyển hướng (không mang token đi nơi khác)
        phttp.request_json("GET", f"{fake.base}/tiktok/redir", headers={"Authorization": "Bearer x"})
    assert not fake.find("tiktok", "GET", "/echo")


def test_put_bytes_returns_status_including_308(fake):
    fake.add_route("youtube", "PUT", r"/up",
                   lambda f, r: (308, b"", {"Range": f"bytes=0-{len(r.body) - 1}"}))
    st, headers, body = phttp.put_bytes(f"{fake.base}/youtube/up", b"x" * 10,
                                        {"Content-Range": "bytes 0-9/20"})
    assert st == 308 and headers["range"] == "bytes=0-9"
    [r] = fake.find("youtube", "PUT", "/up")
    assert r.headers["content-range"] == "bytes 0-9/20" and r.body == b"x" * 10
    fake.respond_once("youtube", "PUT", r"/up", DROP)
    with pytest.raises(PlatformError) as ei:
        phttp.put_bytes(f"{fake.base}/youtube/up", b"x", {})
    assert ei.value.permanent is False


# ---------------------------------------------------------------- tuyến web
@pytest.fixture
def web(ctx):
    wake = threading.Event()
    server = make_server(ctx.company, ctx.workers, ctx.store.db_path, wake, port=0,
                         clock=ctx.clock, secrets_path=ctx.secrets.path)
    start_in_thread(server)
    ctx.port = server.server_address[1]
    yield ctx
    server.shutdown()
    server.server_close()


def wreq(e, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", e.port, timeout=10)
    h = {"Host": f"127.0.0.1:{e.port}", **(headers or {})}
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    c.close()
    return out


def web_connect(e, platform):
    st, h, _ = wreq(e, "GET", f"/oauth/{platform}/bat-dau")
    assert st == 302
    url = h["location"]
    q = follow_auth(url)
    st, h, b = wreq(e, "GET", f"/oauth/{platform}/callback?{urlencode(q)}")
    return st, h, b.decode("utf-8")


def test_web_youtube_flow(web):
    st, h, b = web_connect(web, "youtube")
    assert st == 200 and h["content-type"].startswith("text/html")
    assert "Đã kết nối" in b and "Kênh Truyện Ma" in b
    assert "default-src 'none'" in h["content-security-policy"]
    [auth] = web.fake.find("youtube", "GET", "/auth")
    assert auth.query["redirect_uri"] == f"http://127.0.0.1:{web.port}/oauth/youtube/callback"
    for tok in web.fake.issued["youtube"]:
        assert tok not in b
    assert len(acc.list_accounts(web.store)) == 1


def test_web_callback_bad_state_and_error_page(web):
    st, h, b = wreq(web, "GET", "/oauth/youtube/callback?code=abc&state=sai")
    assert st == 400 and h["content-type"].startswith("text/html")
    assert "Phiên đăng nhập" in b.decode("utf-8")
    st, h, _ = wreq(web, "GET", "/oauth/tiktok/bat-dau")
    state = parse_qs(urlsplit(h["location"]).query)["state"][0]
    st, h, b = wreq(web, "GET", f"/oauth/tiktok/callback?state={state}&error=access_denied"
                    "&error_description=%3Cscript%3Ealert(1)%3C%2Fscript%3E")
    text = b.decode("utf-8")
    assert st == 400 and "<script>" not in text and "&lt;script&gt;" in text
    assert acc.list_accounts(web.store) == []
    assert wreq(web, "GET", "/oauth/zalo/bat-dau")[0] == 404
    assert wreq(web, "GET", "/oauth/youtube/callback",
                headers={"Host": "evil.example:80"})[0] == 421


def test_web_start_without_app_is_400_page(web):
    web.secrets.delete("app:youtube")
    st, h, b = wreq(web, "GET", "/oauth/youtube/bat-dau")
    assert st == 400 and "text/html" in h["content-type"] and "YouTube" in b.decode("utf-8")


def test_web_facebook_choose_form(web):
    st, h, b = web_connect(web, "facebook")
    assert st == 200 and '<form method="post" action="/oauth/chon">' in b
    pid = re.search(r'name="pending_id" value="([^"]+)"', b).group(1)
    assert 'name="remote_id" value="P1"' in b and "Trang Truyện Ma" in b
    assert "PAGE-TOKEN" not in b and "EAA" not in b
    [auth] = web.fake.find("facebook", "GET", "/auth")  # Meta: localhost, không phải 127.0.0.1
    assert auth.query["redirect_uri"] == f"http://localhost:{web.port}/oauth/facebook/callback"
    origin = {"Origin": f"http://127.0.0.1:{web.port}"}
    form = {"Content-Type": "application/x-www-form-urlencoded", **origin}
    # JSON không được nhận ở /oauth/chon; form không được nhận ở /api/*
    st, _, _ = wreq(web, "POST", "/oauth/chon", body=json.dumps({"pending_id": pid}),
                    headers={"Content-Type": "application/json", **origin})
    assert st == 415
    assert wreq(web, "POST", "/api/giao", body="yeu_cau=x", headers=form)[0] == 415
    # thiếu pending_id / khác nguồn
    assert wreq(web, "POST", "/oauth/chon", body="remote_id=P1", headers=form)[0] == 400
    st, _, _ = wreq(web, "POST", "/oauth/chon", body=urlencode({"pending_id": pid, "remote_id": "P1"}),
                    headers={"Content-Type": "application/x-www-form-urlencoded",
                             "Origin": "http://evil.example"})
    assert st == 403
    assert acc.list_accounts(web.store) == []
    st, h, b = wreq(web, "POST", "/oauth/chon",
                    body=urlencode([("pending_id", pid), ("remote_id", "P1"), ("remote_id", "P2")]),
                    headers=form)
    text = b.decode("utf-8")
    assert st == 200 and "Đã kết nối" in text and "Trang Phụ" in text
    assert sorted(a.remote_id for a in acc.list_accounts(web.store)) == ["P1", "P2"]


def test_web_corrupt_secrets_page(web):
    web.secrets.path.write_bytes(b"{hong")
    st, h, b = wreq(web, "GET", "/oauth/youtube/bat-dau")
    assert st == 500 and str(web.secrets.path) in b.decode("utf-8")


def test_browser_facebook_flow_end_to_end(web):
    """Chrome thật: chuyển hướng qua trang đăng nhập (giả), biểu mẫu chọn Trang gửi Origin đúng
    (Referrer-Policy không được làm Origin thành null), CSP cho phép gửi form cùng nguồn."""
    sync_api = pytest.importorskip("playwright.sync_api")
    import shutil
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    with sync_api.sync_playwright() as p:
        try:
            kw = {"executable_path": chrome} if chrome else {}
            b = p.chromium.launch(**kw)
        except Exception as exc:
            pytest.skip(f"Không mở được Chrome: {exc}")
        try:
            page = b.new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(f"http://127.0.0.1:{web.port}/oauth/facebook/bat-dau")
            assert page.locator("h1").text_content() == "Chọn Trang Facebook"
            page.check('input[value="P2"]')
            page.click("button[type=submit]")
            page.wait_for_selector("text=Đã kết nối")
            assert "Trang Phụ" in page.content()
            assert errors == []
        finally:
            b.close()
    assert [a.remote_id for a in acc.list_accounts(web.store)] == ["P2"]


# ---------------------------------------------------------------- vá sau review
def test_state_and_pending_id_never_stored_raw(ctx):
    url = oauth.start("youtube", REDIRECT.format("youtube"), ctx.store, ctx.secrets)
    state = parse_qs(urlsplit(url).query)["state"][0]
    keys = ctx.secrets.keys()
    assert pending_key(state) in keys and not any(state in k for k in keys)
    r = connect(ctx, "facebook")
    pid = r["pending_id"]
    keys = ctx.secrets.keys()
    assert "oauth_choose:" + hashlib.sha256(pid.encode()).hexdigest() in keys
    assert not any(pid in k for k in keys)
    oauth.choose(pid, ["P1"], ctx.store, ctx.secrets)
    assert not any(k.startswith("oauth_choose:") for k in ctx.secrets.keys())


@pytest.mark.parametrize("state", [None, "sai", "valid_other_platform"])
def test_error_param_without_valid_state_shows_bad_state(ctx, state):
    q = {"error": "access_denied", "error_description": "Gọi số 0900 để nhận quà"}
    if state == "valid_other_platform":
        url = oauth.start("tiktok", REDIRECT.format("tiktok"), ctx.store, ctx.secrets)
        q["state"] = parse_qs(urlsplit(url).query)["state"][0]
    elif state:
        q["state"] = state
    with pytest.raises(oauth.OAuthError) as ei:
        oauth.finish("youtube", q, REDIRECT.format("youtube"), ctx.store, ctx.secrets)
    assert str(ei.value) == oauth.BAD_STATE and "0900" not in str(ei.value)


def test_web_error_page_without_state_shows_bad_state(web):
    st, h, b = wreq(web, "GET", "/oauth/tiktok/callback?error=x&error_description=G%E1%BB%8Di%200900")
    text = b.decode("utf-8")
    assert st == 400 and "Phiên đăng nhập" in text and "0900" not in text


@pytest.mark.parametrize("origin", [None, "null"])
def test_web_choose_requires_origin(web, origin):
    st, h, b = web_connect(web, "facebook")
    pid = re.search(r'name="pending_id" value="([^"]+)"', b).group(1)
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if origin is not None:
        headers["Origin"] = origin
    body = urlencode({"pending_id": pid, "remote_id": "P1"})
    assert wreq(web, "POST", "/oauth/chon", body=body, headers=headers)[0] == 403
    # Sec-Fetch-Site không phải same-origin cũng không thay được Origin
    assert wreq(web, "POST", "/oauth/chon", body=body,
                headers={**headers, "Sec-Fetch-Site": "cross-site"})[0] == 403
    assert acc.list_accounts(web.store) == []
    # trình duyệt cũ không gửi Origin nhưng có Sec-Fetch-Site: same-origin → nhận
    if origin is None:
        st, _, b = wreq(web, "POST", "/oauth/chon", body=body,
                        headers={**headers, "Sec-Fetch-Site": "same-origin"})
        assert st == 200 and "Đã kết nối" in b.decode("utf-8")


@pytest.mark.parametrize("status,permanent", [(400, True), (503, False)])
def test_web_platform_error_advice_depends_on_permanence(web, status, permanent):
    web.fake.respond_once("youtube", "POST", "/token",
                          (status, {"error": "invalid_grant", "error_description": "Mã hỏng"}))
    st, h, b = web_connect(web, "youtube")
    assert st == 502 and "Mã hỏng" in b
    assert ("thử lại sau ít phút" in b) is (not permanent)
    if permanent:
        assert "Thêm tài khoản" in b


def test_web_meta_callback_accepts_localhost_host(web):
    st, h, _ = wreq(web, "GET", "/oauth/instagram/bat-dau")
    assert st == 302
    q = follow_auth(h["location"])
    assert web.fake.find("instagram", "GET", "/auth")[0].query["redirect_uri"] == \
        f"http://localhost:{web.port}/oauth/instagram/callback"
    st, _, _ = wreq(web, "GET", f"/oauth/instagram/callback?{urlencode(q)}",
                    headers={"Host": f"localhost:{web.port}"})
    assert st == 200
