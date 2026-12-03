import json

import pytest

from congty.actions import Actions, ActionError, mask_id
from congty.posting import accounts as acc
from congty.posting import platforms
from congty.secrets_store import SecretsStore
from test_engine import env  # noqa: F401

SECRET = "GOCSPX-super-secret-value"
TOKEN = "ya29.access-token-value"


@pytest.fixture
def act(env):
    return Actions(env.engine, env.store, secrets=SecretsStore(env.tmp / "sec" / "secrets.json"),
                   port=9123)


def test_masking():
    assert mask_id("1234567890abcdef") == "1234…cdef"
    assert mask_id("123456789") == "••••"
    assert mask_id("1234567890") == "1234…7890"
    assert mask_id("") == "••••"


def test_tai_khoan_empty(act):
    r = act.tai_khoan()
    assert set(r["apps"]) == {"youtube", "tiktok", "meta"}
    assert all(not a["configured"] for a in r["apps"].values())
    assert r["accounts"] == []
    assert r["redirect_uris"] == {
        p: f"http://{'localhost' if p in ('facebook', 'instagram') else '127.0.0.1'}"
           f":9123/oauth/{p}/callback"
        for p in ("youtube", "tiktok", "facebook", "instagram")}
    assert r["da_kiem_duyet"] == {"youtube": False, "tiktok": False}


def test_tai_khoan_never_returns_secrets(env, act):
    act.luu_ung_dung("youtube", "client-id-1234567890", SECRET)
    a = acc.upsert_account(env.store, "youtube", "UC1", "Kênh A", 1e12)
    act.secrets.set(acc.token_key(a.id), {"access_token": TOKEN, "refresh_token": "r-tok"})
    r = act.tai_khoan()
    text = json.dumps(r, ensure_ascii=False)
    assert SECRET not in text and TOKEN not in text and "r-tok" not in text
    assert "client-id-1234567890" not in text
    assert r["apps"]["youtube"] == {"configured": True, "client_id_masked": "clie…7890"}
    assert r["accounts"][0]["name"] == "Kênh A" and r["accounts"][0]["status"] == "ok"
    assert isinstance(r["accounts"][0]["expires_in_days"], int)


def test_luu_ung_dung_validation(act):
    for bad in (("zalo", "a", "b"), ("youtube", "", "b"), ("youtube", "a", "  ")):
        with pytest.raises(ActionError) as ei:
            act.luu_ung_dung(*bad)
        assert ei.value.status == 400
    assert act.secrets.get("app:youtube") is None


def test_go_tai_khoan_deletes_token(env, act):
    a = acc.upsert_account(env.store, "tiktok", "T1", "TT")
    b = acc.upsert_account(env.store, "tiktok", "T2", "TT2")
    act.secrets.set(acc.token_key(a.id), {"access_token": TOKEN})
    act.secrets.set(acc.token_key(b.id), {"access_token": "other"})
    act.go_tai_khoan(a.id)
    assert acc.get_account(env.store, a.id) is None
    assert act.secrets.get(acc.token_key(a.id)) is None
    assert act.secrets.get(acc.token_key(b.id)) == {"access_token": "other"}
    with pytest.raises(ActionError) as ei:
        act.go_tai_khoan(a.id)
    assert ei.value.status == 404


def test_tu_dong_and_kiem_duyet(env, act):
    a = acc.upsert_account(env.store, "youtube", "UC1", "K")
    assert acc.get_account(env.store, a.id).auto_post is False
    r = act.tu_dong(a.id, True)
    assert r["accounts"][0]["auto_post"] is True
    with pytest.raises(ActionError) as ei:
        act.tu_dong(999, True)
    assert ei.value.status == 404
    assert act.kiem_duyet("youtube", True)["da_kiem_duyet"] == {"youtube": True, "tiktok": False}
    assert env.store.get_setting("da_kiem_duyet_youtube") == "1"
    act.kiem_duyet("youtube", False)
    assert env.store.get_setting("da_kiem_duyet_youtube") == "0"
    with pytest.raises(ActionError):
        act.kiem_duyet("facebook", True)


def test_upsert_keeps_id_and_resets_status(env):
    a = acc.upsert_account(env.store, "youtube", "UC1", "Cũ", 5.0)
    acc.set_auto_post(env.store, a.id, True)
    acc.set_status(env.store, a.id, "can_dang_nhap_lai")
    b = acc.upsert_account(env.store, "youtube", "UC1", "Mới", 9.0)
    assert b.id == a.id and b.name == "Mới" and b.status == "ok" and b.auto_post is True
    with pytest.raises(ValueError):
        acc.set_status(env.store, a.id, "xấu")


def test_platforms_shape_and_override():
    P = platforms.PLATFORMS
    assert P["tiktok"]["pkce"] == "hex" and P["youtube"]["pkce"] == "s256"
    assert P["facebook"]["pkce"] is None
    assert P["facebook"]["fb_reels_max_seconds"] == 90
    assert P["instagram"]["ig_reels_max_seconds"] == 900
    for p in P.values():
        for k in ("auth_url", "token_url", "api_base", "upload_base", "scopes"):
            assert p[k]
    try:
        platforms.override_base_urls({"youtube": "http://127.0.0.1:1"})
        assert P["youtube"]["token_url"] == "http://127.0.0.1:1"
        assert P["tiktok"]["token_url"].startswith("https://")
    finally:
        platforms.override_base_urls({})
    assert P["youtube"]["token_url"].startswith("https://")
