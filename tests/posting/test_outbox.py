"""Hàng chờ đăng (outbox): tạo bài, giãn cách, đến hạn, thử lại, khôi phục, tự đăng, API."""
import json
import threading
from pathlib import Path

import pytest

from congty import notify
from congty.actions import Actions, ActionError
from congty.posting import accounts as acc
from congty.posting import outbox
from congty.posting.http import PlatformError
from congty.posting.outbox import (RECOVER_MESSAGE, UploadResult, due_posts, enqueue_project,
                                   get_post, list_posts, process_due, recover_interrupted,
                                   respace_overdue)
from congty.secrets_store import SecretsStore
from congty.store import Store
from test_engine import env  # noqa: F401

H = 3600.0
T0 = 1_800_000_000.0
FAR_FUTURE = 4_102_444_800.0  # 2100-01-01: mã quyền mẫu còn hạn bất kể ngày chạy test (oauth dùng giờ thật)

DANG_BAI = """## Đăng bài
- Tiêu đề YouTube: Ngôi nhà số 13
- Caption TikTok/Reels/Shorts: Đừng bao giờ mở cánh cửa ấy
- Hashtag: #truyenma #kinhdi
"""


@pytest.fixture
def st(tmp_path, monkeypatch):
    toasts: list[str] = []
    monkeypatch.setattr(notify, "show_toast", lambda title, msg: toasts.append(msg))
    s = Store(tmp_path / "congty.db")
    s.toasts = toasts
    s.tmp = tmp_path
    yield s
    s.close()


@pytest.fixture
def secrets(tmp_path):
    return SecretsStore(tmp_path / "sec" / "secrets.json")


def make_project(store, tmp: Path, parts=3, long=True, dang_bai=DANG_BAI, title="Truyện ma"):
    pid = store.create_project("video_ai", "truyện", "auto", False)
    folder = tmp / f"du_an_{pid}"
    (folder / "video").mkdir(parents=True)
    if long:
        (folder / "video" / "ban_dai.mp4").write_bytes(b"long")
    for i in range(1, parts + 1):
        (folder / "video" / f"phan_{i:02d}.mp4").write_bytes(b"part")
    if dang_bai is not None:
        (folder / "dang_bai.md").write_text(dang_bai, encoding="utf-8")
    store.set_project(pid, folder=str(folder), title=title, status="done")
    return pid


def account(store, platform, rid=None, auto=False):
    a = acc.upsert_account(store, platform, rid or f"{platform}-1", f"Tài khoản {platform}")
    if auto:
        acc.set_auto_post(store, a.id, True)
    return a


def give_token(secrets, a, token="tok"):
    secrets.set(acc.token_key(a.id), {"access_token": token, "expires_at": FAR_FUTURE})


def posts_of(store, account_id):
    return [p for p in list_posts(store) if p.account_id == account_id]


# ---------------------------------------------------------------- tạo bài
def test_enqueue_targets_and_spacing(st):
    pid = make_project(st, st.tmp, parts=3)
    yt, tt = account(st, "youtube"), account(st, "tiktok")
    ids = enqueue_project(pid, [yt.id, tt.id], st, T0, 3)
    assert len(ids) == 7
    y = sorted(posts_of(st, yt.id), key=lambda p: p.scheduled_at)
    assert [(p.file, p.kind, p.scheduled_at) for p in y] == [
        ("video/ban_dai.mp4", "video", T0),
        ("video/phan_01.mp4", "short", T0 + 3 * H),
        ("video/phan_02.mp4", "short", T0 + 6 * H),
        ("video/phan_03.mp4", "short", T0 + 9 * H)]
    t = sorted(posts_of(st, tt.id), key=lambda p: p.scheduled_at)
    assert [(p.file, p.kind, p.scheduled_at) for p in t] == [
        ("video/phan_01.mp4", "short", T0),
        ("video/phan_02.mp4", "short", T0 + 3 * H),
        ("video/phan_03.mp4", "short", T0 + 6 * H)]
    assert all(p.status == "cho" and p.attempts == 0 and p.platform in ("youtube", "tiktok")
               for p in y + t)
    # nội dung lấy từ dang_bai.md
    assert y[0].title == "Ngôi nhà số 13"
    assert "Đừng bao giờ mở cánh cửa ấy" in y[0].caption and "#truyenma" in y[0].caption
    assert y[1].title.startswith("Ngôi nhà số 13") and "Phần 1" in y[1].title
    assert "Phần 2" in t[1].caption and "#kinhdi" in t[1].caption


def test_enqueue_idempotent(st):
    pid = make_project(st, st.tmp, parts=2)
    yt = account(st, "youtube")
    first = enqueue_project(pid, [yt.id], st, T0, 3)
    assert len(first) == 3
    assert enqueue_project(pid, [yt.id], st, T0 + 50, 3) == []
    assert len(list_posts(st)) == 3


def test_enqueue_spaces_after_pending_posts_of_same_account(st):
    yt = account(st, "youtube")
    p1 = make_project(st, st.tmp, parts=1)
    enqueue_project(p1, [yt.id], st, T0, 3)  # T0, T0+3h
    p2 = make_project(st, st.tmp, parts=1)
    enqueue_project(p2, [yt.id], st, T0 + 60, 3)
    times = sorted(p.scheduled_at for p in posts_of(st, yt.id))
    assert times == [T0, T0 + 3 * H, T0 + 6 * H, T0 + 9 * H]


def test_fb_long_part_goes_page_video(st):
    pid = make_project(st, st.tmp, parts=2)
    fb = account(st, "facebook")
    durations = {"phan_01.mp4": 60.0, "phan_02.mp4": 100.0}
    enqueue_project(pid, [fb.id], st, T0, 3, duration=lambda p: durations[p.name])
    kinds = {p.file: p.kind for p in posts_of(st, fb.id)}
    assert kinds == {"video/phan_01.mp4": "reel", "video/phan_02.mp4": "page_video"}


def test_instagram_too_long_is_loi_permanent(st):
    pid = make_project(st, st.tmp, parts=2)
    ig = account(st, "instagram")
    durations = {"phan_01.mp4": 60.0, "phan_02.mp4": 901.0}
    enqueue_project(pid, [ig.id], st, T0, 3, duration=lambda p: durations[p.name])
    by = {p.file: p for p in posts_of(st, ig.id)}
    assert by["video/phan_01.mp4"].status == "cho" and by["video/phan_01.mp4"].kind == "reel"
    bad = by["video/phan_02.mp4"]
    assert bad.status == "loi" and "900" in bad.error and "Instagram" in bad.error


def test_caption_truncation(st):
    long_title = "T" * 150
    text = (f"## Đăng bài\n- Tiêu đề YouTube: {long_title}\n"
            f"- Caption TikTok/Reels/Shorts: {'c' * 3000}\n- Hashtag: #a\n")
    pid = make_project(st, st.tmp, parts=1, dang_bai=text)
    yt, tt, ig, fb = (account(st, p) for p in ("youtube", "tiktok", "instagram", "facebook"))
    enqueue_project(pid, [yt.id, tt.id, ig.id, fb.id], st, T0, 3, duration=lambda p: 30.0)
    for p in list_posts(st):
        if p.platform == "youtube":
            assert len(p.title) <= 100
        limit = {"youtube": 5000, "tiktok": 2200, "instagram": 2200, "facebook": 5000}[p.platform]
        assert len(p.caption) <= limit
    short = next(p for p in posts_of(st, yt.id) if p.kind == "short")
    assert short.title.endswith("Phần 1")


def test_dang_bai_per_platform_sections_and_fallback(st):
    text = ("## Đăng bài\n### YouTube\nTiêu đề: Tựa YouTube\nMô tả: Mô tả YT\n"
            "### TikTok\nCaption riêng TikTok\n### Instagram\n- Caption: Chú thích IG\n"
            "Hashtag: #chung\n")
    pid = make_project(st, st.tmp, parts=1, dang_bai=text)
    yt, tt, ig = (account(st, p) for p in ("youtube", "tiktok", "instagram"))
    enqueue_project(pid, [yt.id, tt.id, ig.id], st, T0, 3, duration=lambda p: 30.0)
    y = next(p for p in posts_of(st, yt.id) if p.kind == "video")
    assert y.title == "Tựa YouTube" and "Mô tả YT" in y.caption
    t = posts_of(st, tt.id)[0]
    assert "Caption riêng TikTok" in t.caption and "Mô tả YT" not in t.caption
    i = posts_of(st, ig.id)[0]
    assert "Chú thích IG" in i.caption
    # không có dang_bai.md → dùng tên dự án
    pid2 = make_project(st, st.tmp, parts=0, dang_bai=None, title="Tên dự án")
    enqueue_project(pid2, [yt.id], st, T0, 3)
    p2 = [p for p in posts_of(st, yt.id) if p.project_id == pid2][0]
    assert p2.title == "Tên dự án"


# ---------------------------------------------------------------- đến hạn & giãn cách
def test_due_one_per_account(st):
    pid = make_project(st, st.tmp, parts=3)
    yt, tt = account(st, "youtube"), account(st, "tiktok")
    enqueue_project(pid, [yt.id, tt.id], st, T0, 0)  # khoảng cách 0: mọi bài đến hạn cùng lúc
    due = due_posts(st, T0)
    assert sorted(p.account_id for p in due) == [yt.id, tt.id]
    assert next(p for p in due if p.account_id == yt.id).file == "video/ban_dai.mp4"
    assert due_posts(st, T0 - 1) == []


def test_due_respects_next_try_at_and_account_status(st):
    pid = make_project(st, st.tmp, parts=1, long=False)
    yt = account(st, "youtube")
    [pid_post] = enqueue_project(pid, [yt.id], st, T0, 3)
    st._conn.execute("UPDATE posts SET next_try_at=? WHERE id=?", (T0 + 300, pid_post))
    st._conn.commit()
    assert due_posts(st, T0 + 10) == []
    assert [p.id for p in due_posts(st, T0 + 300)] == [pid_post]
    acc.set_status(st, yt.id, "can_dang_nhap_lai")
    assert due_posts(st, T0 + 300) == []


def test_respace_overdue(st):
    pid = make_project(st, st.tmp, parts=4, long=False)
    yt, tt = account(st, "youtube"), account(st, "tiktok")
    enqueue_project(pid, [yt.id], st, T0, 3)   # T0, +3h, +6h, +9h
    enqueue_project(pid, [tt.id], st, T0 + 8 * H, 3)  # chỉ bài đầu trễ
    now = T0 + 8.5 * H  # máy tắt: 3 bài YouTube trễ
    respace_overdue(st, now, 3)
    y = sorted(posts_of(st, yt.id), key=lambda p: (p.scheduled_at, p.id))
    assert [p.scheduled_at for p in y] == [T0, now + 3 * H, now + 6 * H, now + 9 * H]
    assert [p.file for p in y] == [f"video/phan_{i:02d}.mp4" for i in range(1, 5)]
    t = sorted(posts_of(st, tt.id), key=lambda p: p.scheduled_at)
    assert [p.scheduled_at for p in t] == [T0 + 8 * H, T0 + 11 * H, T0 + 14 * H, T0 + 17 * H]
    # chạy lại: không dời thêm (ổn định)
    respace_overdue(st, now + 60, 3)
    assert [p.scheduled_at for p in sorted(posts_of(st, yt.id), key=lambda p: (p.scheduled_at, p.id))] \
        == [T0, now + 3 * H, now + 6 * H, now + 9 * H]
    # only one overdue post per account remains due
    assert [p.file for p in due_posts(st, now) if p.account_id == yt.id] == ["video/phan_01.mp4"]


def test_spacing_counts_from_actual_posting_time(st, secrets):
    """Bài trước đăng trễ (vd. tài khoản vừa đăng nhập lại): bài sau vẫn phải cách giờ đăng
    THẬT của bài trước đủ khoảng cách, không chỉ theo giờ hẹn."""
    pid = make_project(st, st.tmp, parts=2, long=False)
    yt = account(st, "youtube")
    give_token(secrets, yt)
    p1, p2 = enqueue_project(pid, [yt.id], st, T0, 3)  # T0, T0+3h
    acc.set_status(st, yt.id, "can_dang_nhap_lai")
    up = Uploader()
    process_due(st, secrets, {"youtube": up}, T0 + 1 * H)
    assert up.calls == []
    acc.set_status(st, yt.id, "ok")  # đăng nhập lại lúc T0+2.9h
    t1 = T0 + 2.9 * H
    respace_overdue(st, t1, 3)
    process_due(st, secrets, {"youtube": up}, t1)
    assert get_post(st, p1).status == "da_dang" and get_post(st, p1).posted_at == t1
    # T0+3h: giờ hẹn của Phần 2 đã tới nhưng Phần 1 mới lên 6 phút trước
    for t in (T0 + 3 * H + 1, t1 + 3 * H - 1):
        respace_overdue(st, t, 3)
        assert due_posts(st, t) == []
        process_due(st, secrets, {"youtube": up}, t)
    assert [c[0].id for c in up.calls] == [p1]
    assert [p.id for p in due_posts(st, t1 + 3 * H)] == [p2]
    process_due(st, secrets, {"youtube": up}, t1 + 3 * H)
    assert get_post(st, p2).posted_at == t1 + 3 * H


def test_spacing_gate_per_account_and_zero_spacing(st, secrets):
    pid = make_project(st, st.tmp, parts=1, long=False)
    yt, tt = account(st, "youtube"), account(st, "tiktok")
    [y1] = enqueue_project(pid, [yt.id], st, T0, 3)
    [t1] = enqueue_project(pid, [tt.id], st, T0, 3)
    pid2 = make_project(st, st.tmp, parts=1, long=False)
    [y2] = enqueue_project(pid2, [yt.id], st, T0, 0)
    st._conn.execute("UPDATE posts SET status='da_dang', posted_at=? WHERE id=?",
                     (T0 + 2 * H, y1))
    st._conn.execute("UPDATE posts SET scheduled_at=? WHERE id=?", (T0, y2))
    st._conn.commit()
    # tài khoản TikTok không bị ảnh hưởng bởi bài YouTube vừa đăng
    assert sorted(p.id for p in due_posts(st, T0 + 2 * H, 3)) == [t1]
    assert sorted(p.id for p in due_posts(st, T0 + 5 * H, 3)) == sorted([t1, y2])
    # khoảng cách 0: không chặn
    assert sorted(p.id for p in due_posts(st, T0 + 2 * H, 0)) == sorted([t1, y2])
    # mặc định đọc cài đặt khoang_cach_dang_gio
    st.set_setting("khoang_cach_dang_gio", "1")
    assert sorted(p.id for p in due_posts(st, T0 + 3 * H)) == sorted([t1, y2])


def test_mark_posted_sets_posted_at(env, act):
    pid = _done_project(env, parts=1)
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    a, b = act.dang(pid, [yt.id])["ids"]
    act.danh_dau_da_dang(a, None)
    now = env.clock().timestamp()
    assert get_post(env.store, a).posted_at == now
    # Phần 1 (hẹn sau 3 h) vẫn phải chờ đủ 3 h kể từ lúc đánh dấu
    env.store._conn.execute("UPDATE posts SET scheduled_at=? WHERE id=?", (now, b))
    env.store._conn.commit()
    assert due_posts(env.store, now + 60) == []
    assert [p.id for p in due_posts(env.store, now + 3 * H)] == [b]


def test_old_database_gets_posted_at_column(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("""CREATE TABLE posts (
      id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL,
      account_id INTEGER NOT NULL, platform TEXT NOT NULL, kind TEXT NOT NULL,
      file TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '',
      scheduled_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'cho',
      attempts INTEGER NOT NULL DEFAULT 0, next_try_at REAL, remote_id TEXT, url TEXT,
      error TEXT, created_at REAL NOT NULL, UNIQUE(project_id, account_id, file));
      INSERT INTO posts (project_id, account_id, platform, kind, file, scheduled_at, status,
        created_at) VALUES (1, 1, 'youtube', 'video', 'video/ban_dai.mp4', 1, 'da_dang', 1);""")
    con.commit()
    con.close()
    s = Store(db)
    try:
        [p] = list_posts(s)
        assert p.posted_at is None and p.status == "da_dang"
        Store(db).close()  # mở lại: không thêm cột lần nữa
    finally:
        s.close()


# ---------------------------------------------------------------- khôi phục
def test_recover_interrupted_message_exact(st):
    pid = make_project(st, st.tmp, parts=1, long=False)
    yt = account(st, "youtube")
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)
    st._conn.execute("UPDATE posts SET status='dang_tai' WHERE id=?", (i,))
    st._conn.commit()
    assert recover_interrupted(st) == 1
    p = get_post(st, i)
    assert p.status == "loi"
    assert p.error == ("Không rõ đã đăng xong chưa — kiểm tra trên nền tảng rồi bấm Thử lại "
                       "hoặc Đánh dấu đã đăng")
    assert RECOVER_MESSAGE == p.error
    assert recover_interrupted(st) == 0


# ---------------------------------------------------------------- xử lý
class Uploader:
    def __init__(self, behaviour=None):
        self.calls = []
        self.behaviour = behaviour or (lambda post: UploadResult(f"r{post.id}",
                                                                 f"https://x/{post.id}"))

    def __call__(self, post, account, token, file_path, settings):
        self.calls.append((post, account, token, Path(file_path), dict(settings)))
        res = self.behaviour(post)
        if isinstance(res, Exception):
            raise res
        return res


def test_process_due_success_passes_settings(st, secrets):
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    give_token(secrets, yt, "AT")
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)
    st.set_setting("da_kiem_duyet_youtube", "1")
    up = Uploader()
    process_due(st, secrets, {"youtube": up}, T0)
    post, a, token, path, settings = up.calls[0]
    assert post.id == i and a.id == yt.id and token == "AT"
    assert path == Path(st.get_project(pid).folder) / "video" / "ban_dai.mp4"
    assert settings["da_kiem_duyet_youtube"] == "1" and settings["da_kiem_duyet_tiktok"] == "0"
    assert settings["fb_reels_max_seconds"] == 90 and settings["ig_reels_max_seconds"] == 900
    p = get_post(st, i)
    assert (p.status, p.remote_id, p.url, p.error) == ("da_dang", f"r{i}", f"https://x/{i}", None)


def test_temporary_error_backoff_then_loi_after_3(st, secrets):
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    give_token(secrets, yt)
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)
    up = Uploader(lambda post: PlatformError("Lỗi mạng: hết thời gian chờ", False, None))
    t = T0
    for n, delay in enumerate((300, 1800, 7200), start=1):
        process_due(st, secrets, {"youtube": up}, t)
        p = get_post(st, i)
        assert (p.status, p.attempts, p.next_try_at) == ("cho", n, t + delay)
        assert "Lỗi mạng" in p.error
        process_due(st, secrets, {"youtube": up}, t + delay - 1)  # chưa tới giờ
        assert len(up.calls) == n
        t += delay
    process_due(st, secrets, {"youtube": up}, t)  # lần thử lại thứ 3 cũng lỗi
    p = get_post(st, i)
    assert p.status == "loi" and "Lỗi mạng" in p.error
    assert len(up.calls) == 4
    assert any("Lỗi mạng" in m for m in st.toasts)


def test_permanent_error_loi_other_accounts_continue(st, secrets):
    pid = make_project(st, st.tmp, parts=1, long=False)
    yt, tt = account(st, "youtube"), account(st, "tiktok")
    give_token(secrets, yt)
    give_token(secrets, tt)
    enqueue_project(pid, [yt.id, tt.id], st, T0, 3)
    bad = Uploader(lambda post: PlatformError("Video quá dài (HTTP 400)", True, 400))
    good = Uploader()
    process_due(st, secrets, {"youtube": bad, "tiktok": good}, T0)
    y, t = posts_of(st, yt.id)[0], posts_of(st, tt.id)[0]
    assert (y.status, y.error, y.attempts) == ("loi", "Video quá dài (HTTP 400)", 0)
    assert t.status == "da_dang"
    assert len([m for m in st.toasts if "Video quá dài" in m]) == 1


def test_relogin_account_posts_stay_cho(st, secrets):
    pid = make_project(st, st.tmp, parts=2)
    yt = account(st, "youtube")
    # token hết hạn, không làm mới được (không có refresh token) → cần đăng nhập lại
    secrets.set(acc.token_key(yt.id), {"access_token": "old", "expires_at": 0})
    enqueue_project(pid, [yt.id], st, T0, 0)
    up = Uploader()
    for k in range(5):
        process_due(st, secrets, {"youtube": up}, T0 + k * 600)
    assert up.calls == []
    assert acc.get_account(st, yt.id).status == "can_dang_nhap_lai"
    ps = posts_of(st, yt.id)
    assert all(p.status == "cho" and p.attempts == 0 for p in ps)
    assert len([m for m in st.toasts if "đăng nhập lại" in m]) == 1
    assert due_posts(st, T0 + 9999) == []


def test_temporary_refresh_failure_keeps_cho_with_backoff(st, secrets, monkeypatch):
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)

    def boom(account_id, store, sec):
        raise PlatformError("Chưa làm mới được mã đăng nhập: Lỗi mạng", False, None)
    monkeypatch.setattr(outbox.oauth, "access_token", boom)
    up = Uploader()
    process_due(st, secrets, {"youtube": up}, T0)
    p = get_post(st, i)
    assert (p.status, p.attempts, p.next_try_at) == ("cho", 1, T0 + 300)
    assert up.calls == [] and acc.get_account(st, yt.id).status == "ok"


def test_missing_uploader_keeps_cho_and_logs_once(st, secrets):
    outbox._NO_UPLOADER_LOGGED.clear()
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    give_token(secrets, yt)
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)
    process_due(st, secrets, {}, T0)
    process_due(st, secrets, {}, T0 + 60)
    assert get_post(st, i).status == "cho" and get_post(st, i).attempts == 0
    msgs = [e.message for e in st.events(50) if "Chưa có bộ tải lên cho YouTube" in e.message]
    assert len(msgs) == 1


def test_missing_file_is_permanent_loi(st, secrets):
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    give_token(secrets, yt)
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)
    (Path(st.get_project(pid).folder) / "video" / "ban_dai.mp4").unlink()
    up = Uploader()
    process_due(st, secrets, {"youtube": up}, T0)
    p = get_post(st, i)
    assert p.status == "loi" and "ban_dai.mp4" in p.error and up.calls == []


def test_unexpected_uploader_exception_is_recover_loi(st, secrets):
    """Lỗi bất ngờ (không phải PlatformError) từ bộ tải lên: không biết nền tảng đã nhận video
    chưa → `loi` với RECOVER_MESSAGE, không tự tải lại (tránh đăng trùng)."""
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    give_token(secrets, yt)
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)
    up = Uploader(lambda post: ValueError("bất ngờ"))
    process_due(st, secrets, {"youtube": up}, T0)
    p = get_post(st, i)
    assert (p.status, p.error, p.next_try_at) == ("loi", RECOVER_MESSAGE, None)
    assert any("bất ngờ" in e.message and RECOVER_MESSAGE in e.message for e in st.events(20))
    process_due(st, secrets, {"youtube": up}, T0 + 9 * H)
    assert len(up.calls) == 1  # không tải lại


def test_unexpected_token_exception_is_temporary(st, secrets, monkeypatch):
    """Lỗi bất ngờ khi lấy mã đăng nhập (vd. tệp bí mật đang bị khóa): chưa gửi gì lên nền
    tảng → tạm thời, thử lại theo lịch."""
    from congty.secrets_store import SecretsBusy
    pid = make_project(st, st.tmp, parts=0)
    yt = account(st, "youtube")
    [i] = enqueue_project(pid, [yt.id], st, T0, 3)

    def busy(account_id, store, sec):
        raise SecretsBusy(sec.path)
    monkeypatch.setattr(outbox.oauth, "access_token", busy)
    up = Uploader()
    process_due(st, secrets, {"youtube": up}, T0)
    p = get_post(st, i)
    assert (p.status, p.attempts, p.next_try_at) == ("cho", 1, T0 + 300)
    assert "chương trình khác giữ" in p.error and up.calls == []


# ---------------------------------------------------------------- tự đăng
def test_auto_post_on_done(env):
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    acc.set_auto_post(env.store, yt.id, True)
    acc.upsert_account(env.store, "tiktok", "T1", "TT")  # không tự đăng
    outbox.install_auto_post(env.engine, env.store)
    pid = env.engine.start("Truyện ma làng quê", "auto")
    assert env.engine.advance(pid) == "done"
    ps = list_posts(env.store)
    assert [(p.account_id, p.file, p.status) for p in ps] == [(yt.id, "video/ban_dai.mp4", "cho")]
    assert ps[0].scheduled_at == env.clock().timestamp()
    assert ps[0].title == "Ngôi nhà số 13"


def test_done_without_hook_or_auto_accounts_is_noop(env):
    pid = env.engine.start("Truyện", "auto")
    assert env.engine.advance(pid) == "done"
    outbox.install_auto_post(env.engine, env.store)
    pid2 = env.engine.start("Truyện 2", "auto")
    assert env.engine.advance(pid2) == "done"
    assert list_posts(env.store) == []


def test_hook_error_never_fails_project(env):
    env.engine.on_project_done = lambda pid: (_ for _ in ()).throw(RuntimeError("hỏng"))
    pid = env.engine.start("Truyện", "auto")
    assert env.engine.advance(pid) == "done"
    assert env.store.get_project(pid).status == "done"
    assert any("hỏng" in e.message for e in env.store.events(50))


# ---------------------------------------------------------------- hành động
@pytest.fixture
def act(env):
    env.wake = threading.Event()
    return Actions(env.engine, env.store, wake=env.wake,
                   secrets=SecretsStore(env.tmp / "sec" / "secrets.json"))


def _done_project(env, parts=1):
    pid = env.engine.start("Truyện", "auto")
    assert env.engine.advance(pid) == "done"
    f = Path(env.store.get_project(pid).folder) / "video"
    for i in range(1, parts + 1):
        (f / f"phan_{i:02d}.mp4").write_bytes(b"x")
    return pid


def test_action_dang_and_list(env, act):
    pid = _done_project(env)
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    env.store.set_setting("khoang_cach_dang_gio", "2")
    r = act.dang(pid, [yt.id])
    assert len(r["ids"]) == 2 and env.wake.is_set()
    lst = act.bai_dang()["posts"]
    assert [(p["file"], p["account_name"], p["status"]) for p in lst] == [
        ("video/ban_dai.mp4", "Kênh", "cho"), ("video/phan_01.mp4", "Kênh", "cho")]
    now = env.clock().timestamp()
    assert [p["scheduled_at"] for p in lst] == [now, now + 2 * H]
    assert lst[0]["project_title"] == env.store.get_project(pid).title
    assert act.bai_dang("da_dang")["posts"] == []
    with pytest.raises(ActionError) as ei:
        act.bai_dang("sai")
    assert ei.value.status == 400


def test_action_dang_validation(env, act):
    pid = env.engine.start("Truyện", "step")  # chưa xong
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    with pytest.raises(ActionError) as ei:
        act.dang(pid, [yt.id])
    assert ei.value.status == 409
    done = _done_project(env)
    for bad, code in (([], 400), ([999], 404)):
        with pytest.raises(ActionError) as ei:
            act.dang(done, bad)
        assert ei.value.status == code
    with pytest.raises(ActionError) as ei:
        act.dang(12345, [yt.id])
    assert ei.value.status == 404


def test_action_thu_lai_da_dang_huy(env, act):
    pid = _done_project(env, parts=2)
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    a, b, c = act.dang(pid, [yt.id])["ids"]
    env.store._conn.execute("UPDATE posts SET status='loi', attempts=3, error='x', "
                            "next_try_at=1 WHERE id=?", (a,))
    env.store._conn.commit()
    act.thu_lai_bai(a)
    p = get_post(env.store, a)
    assert (p.status, p.attempts, p.next_try_at, p.error) == ("cho", 0, None, None)
    with pytest.raises(ActionError) as ei:
        act.thu_lai_bai(a)  # không lỗi
    assert ei.value.status == 409
    act.danh_dau_da_dang(b, "https://youtu.be/abc")
    p = get_post(env.store, b)
    assert (p.status, p.url) == ("da_dang", "https://youtu.be/abc")
    with pytest.raises(ActionError) as ei:
        act.danh_dau_da_dang(c, "javascript:alert(1)")
    assert ei.value.status == 400
    with pytest.raises(ActionError) as ei:
        act.huy_bai(b)  # đã đăng thì không hủy
    assert ei.value.status == 409
    r = act.huy_bai(c)
    assert get_post(env.store, c).status == "huy" and r["post"]["status"] == "huy"
    with pytest.raises(ActionError) as ei:
        act.huy_bai(c)  # đã hủy rồi
    assert ei.value.status == 409
    with pytest.raises(ActionError) as ei:
        act.huy_bai(99999)
    assert ei.value.status == 404
    env.store._conn.execute("UPDATE posts SET status='dang_tai' WHERE id=?", (a,))
    env.store._conn.commit()
    for fn in (lambda: act.huy_bai(a), lambda: act.danh_dau_da_dang(a, None)):
        with pytest.raises(ActionError) as ei:
            fn()
        assert ei.value.status == 409


# ---------------------------------------------------------------- route
def test_routes(env):
    from congty.web.server import make_server, start_in_thread
    from test_web_server import jreq, req

    wake = threading.Event()
    server = make_server(env.company, env.workers, env.store.db_path, wake, port=0,
                         clock=env.clock, secrets_path=env.tmp / "sec" / "secrets.json")
    start_in_thread(server)
    env.port = server.server_address[1]
    try:
        pid = _done_project(env)
        yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
        st_, r = jreq(env, "POST", "/api/dang", {"pid": pid, "account_ids": [yt.id]})
        assert st_ == 200 and len(r["ids"]) == 2
        st_, r = jreq(env, "GET", "/api/bai-dang?status=cho")
        assert st_ == 200 and len(r["posts"]) == 2
        st_, r = jreq(env, "GET", "/api/bai-dang")
        assert st_ == 200 and len(r["posts"]) == 2
        assert jreq(env, "GET", "/api/bai-dang?status=xyz")[0] == 400
        first, second = r["posts"][0]["id"], r["posts"][1]["id"]
        st_, r = jreq(env, "POST", "/api/bai-dang/da-dang", {"id": first, "url": "https://y/1"})
        assert st_ == 200 and r["post"]["status"] == "da_dang"
        assert jreq(env, "POST", "/api/bai-dang/thu-lai", {"id": first})[0] == 409
        st_, r = jreq(env, "POST", "/api/bai-dang/huy", {"id": second})
        assert st_ == 200 and r["post"]["status"] == "huy"
        st_, r = jreq(env, "GET", "/api/bai-dang?status=huy")
        assert st_ == 200 and [x["id"] for x in r["posts"]] == [second]
        # dữ liệu sai
        assert jreq(env, "POST", "/api/dang", {"pid": pid, "account_ids": "1"})[0] == 400
        assert jreq(env, "POST", "/api/dang", {"pid": pid, "account_ids": [True]})[0] == 400
        assert jreq(env, "POST", "/api/bai-dang/da-dang", {"id": first, "url": 5})[0] == 400
        assert jreq(env, "POST", "/api/bai-dang/huy", {"id": "1"})[0] == 400
        st_, h, b = req(env, "POST", "/api/bai-dang/huy", raw=b"{}",
                        headers={"Content-Type": "text/plain"})
        assert st_ == 415
        st_, h, b = req(env, "POST", "/api/dang", body={"pid": pid, "account_ids": [yt.id]},
                        headers={"Origin": "http://evil.example"})
        assert st_ == 403
        body = json.dumps(jreq(env, "GET", "/api/bai-dang")[1])
        assert "access_token" not in body
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------- sửa sau review
def test_auto_post_queues_accounts_needing_relogin_too(env):
    """Tài khoản đang cần đăng nhập lại vẫn được xếp bài (giữ Chờ, đăng sau khi đăng nhập
    lại — như HUONG_DAN mục 12 hứa), không bị bỏ qua âm thầm."""
    ok = acc.upsert_account(env.store, "youtube", "UC1", "Kênh A")
    bad = acc.upsert_account(env.store, "youtube", "UC2", "Kênh B")
    for a in (ok, bad):
        acc.set_auto_post(env.store, a.id, True)
    acc.set_status(env.store, bad.id, "can_dang_nhap_lai")
    outbox.install_auto_post(env.engine, env.store)
    pid = env.engine.start("Truyện", "auto")
    assert env.engine.advance(pid) == "done"
    now = env.clock().timestamp()
    assert {p.account_id for p in list_posts(env.store)} == {ok.id, bad.id}
    assert all(p.status == "cho" for p in list_posts(env.store))
    assert [p.account_id for p in due_posts(env.store, now)] == [ok.id]  # chờ đăng nhập lại
    acc.set_status(env.store, bad.id, "ok")  # đăng nhập lại
    assert bad.id in [p.account_id for p in due_posts(env.store, now)]


def test_cancelled_post_is_kept_and_never_requeued(env, act):
    """Hủy giữ lại dòng (trạng thái `huy`): Đăng lại dự án / tự đăng không tạo lại bài đã hủy,
    và bài đã hủy không bao giờ đến hạn."""
    pid = _done_project(env, parts=2)
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    tt = acc.upsert_account(env.store, "tiktok", "T1", "Tik")
    ids = act.dang(pid, [yt.id])["ids"]
    p2 = next(i for i in ids if get_post(env.store, i).file == "video/phan_02.mp4")
    act.huy_bai(p2)
    now = env.clock().timestamp()
    # Chi tiết: YouTube vẫn được tick sẵn (tự đăng), thêm TikTok rồi bấm Đăng
    r = act.dang(pid, [yt.id, tt.id])
    assert all(get_post(env.store, i).account_id == tt.id for i in r["ids"])
    yt_posts = [(x.file, x.status) for x in list_posts(env.store) if x.account_id == yt.id]
    assert sorted(yt_posts) == [("video/ban_dai.mp4", "cho"), ("video/phan_01.mp4", "cho"),
                                ("video/phan_02.mp4", "huy")]
    assert enqueue_project(pid, [yt.id], env.store, now + 10, 3) == []
    for t in (now, now + 100 * H):
        assert p2 not in [x.id for x in due_posts(env.store, t)]
    respace_overdue(env.store, now + 100 * H, 3)
    assert get_post(env.store, p2).status == "huy"
    assert [x["id"] for x in act.bai_dang("huy")["posts"]] == [p2]
    assert p2 not in [x["id"] for x in act.bai_dang("cho")["posts"]]


def test_cancelled_post_can_be_restored_or_marked_posted(env, act):
    pid = _done_project(env, parts=1)
    yt = acc.upsert_account(env.store, "youtube", "UC1", "Kênh")
    a, b = act.dang(pid, [yt.id])["ids"]
    act.huy_bai(a)
    act.huy_bai(b)
    before = get_post(env.store, b).scheduled_at
    act.thu_lai_bai(b)  # "Đăng lại": về hàng chờ, chính dòng đó, giữ giờ hẹn (Phần 1 sau 3 h)
    pb = get_post(env.store, b)
    assert (pb.status, pb.attempts, pb.error, pb.scheduled_at) == ("cho", 0, None, before)
    act.huy_bai(b)
    act.danh_dau_da_dang(b, "https://youtu.be/x")  # đã tự đăng tay rồi
    assert get_post(env.store, b).status == "da_dang"
    assert len(list_posts(env.store)) == 2


def test_later_part_waits_while_earlier_in_backoff(st, secrets):
    pid = make_project(st, st.tmp, parts=2, long=False)
    tt = account(st, "tiktok")
    give_token(secrets, tt)
    p1, p2 = enqueue_project(pid, [tt.id], st, T0, 0.01)  # Phần 2 lúc T0+36 s
    up = Uploader(lambda post: PlatformError("Lỗi mạng", False, None)
                  if post.id == p1 else UploadResult("r", None))
    process_due(st, secrets, {"tiktok": up}, T0)
    assert get_post(st, p1).next_try_at == T0 + 300
    # Phần 2 đã tới giờ nhưng Phần 1 còn chờ thử lại → không đăng Phần 2 trước
    assert due_posts(st, T0 + 100) == []
    process_due(st, secrets, {"tiktok": up}, T0 + 100)
    assert [c[0].id for c in up.calls] == [p1]
    assert get_post(st, p2).status == "cho"
    process_due(st, secrets, {"tiktok": up}, T0 + 300)  # tới giờ thử lại: lại là Phần 1
    assert [c[0].id for c in up.calls] == [p1, p1]
    assert get_post(st, p2).status == "cho"


def test_unexpected_failure_after_dang_tai_goes_loi_and_others_continue(st, secrets):
    pid = make_project(st, st.tmp, parts=1, long=False)
    yt, tt = account(st, "youtube"), account(st, "tiktok")
    give_token(secrets, yt)
    give_token(secrets, tt)
    enqueue_project(pid, [yt.id, tt.id], st, T0, 3)
    broken = Uploader(lambda post: None)  # kết quả hỏng: không rõ đã đăng chưa
    process_due(st, secrets, {"youtube": broken, "tiktok": Uploader()}, T0)
    y, t = posts_of(st, yt.id)[0], posts_of(st, tt.id)[0]
    assert (y.status, y.error) == ("loi", RECOVER_MESSAGE)
    assert t.status == "da_dang"


def test_dang_bai_hashtag_line_and_bold_keys():
    from congty.posting.outbox import parse_dang_bai
    info = parse_dang_bai("## Đăng bài\n**Tiêu đề YouTube:** Tựa đậm\n"
                          "- **Caption:** Chú thích\n#truyenma #kinhdi\n")
    assert info["youtube"]["title"] == "Tựa đậm"
    assert info["general"]["caption"] == "Chú thích"
    assert info["general"]["hashtags"] == "#truyenma #kinhdi"


def test_meta_duration_probed_once_per_part_per_enqueue(st):
    pid = make_project(st, st.tmp, parts=2)
    ids = [account(st, pf).id for pf in ("facebook", "instagram")]
    calls = []
    posts = enqueue_project(pid, ids, st, T0, 3, duration=lambda p: calls.append(p.name) or 60)
    assert len(posts) == 4
    assert calls == ["phan_01.mp4", "phan_02.mp4"]


def test_posts_snapshot_and_list_use_batched_queries(env):
    from congty.snapshot import snapshot

    pid = make_project(env.store, env.tmp, parts=10)
    yt = account(env.store, "youtube")
    ids = enqueue_project(pid, [yt.id], env.store, T0, 3)
    act = Actions(env.engine, env.store)
    act.huy_bai(ids[0])
    statements = []
    env.store._conn.set_trace_callback(statements.append)
    rows = act.bai_dang(pid=pid)["posts"]
    assert len(rows) == 11 and len(statements) == 1
    assert rows[0]["account_name"] == yt.name and rows[0]["project_title"] == "Truyện ma"
    assert "remote_id" not in rows[0]
    snap = snapshot(env.engine, env.store, env.clock())
    assert snap["projects"][0]["posts"] == {"cho": 10, "huy": 1}
    env.store.set_project(pid, company_id="other")
    assert not act.bai_dang()["posts"]
    with pytest.raises(ActionError, match="Không tìm thấy"):
        act.thu_lai_bai(ids[0])
