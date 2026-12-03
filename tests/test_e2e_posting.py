"""Chạy thử đăng bài: nền tảng giả + AI giả + TTS giả -> kết nối YouTube/TikTok qua các tuyến
OAuth thật -> giao việc chế độ auto -> xếp hàng tự đăng -> vòng phục vụ với đồng hồ giả."""
import http.client
import json
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from congty import cli, notify
from congty.config import load_company, load_workers
from congty.engine import Engine
from congty.plugins import clear_registry
from congty.plugins.video import plugin as video_plugin
from congty.plugins.video import preflight
from congty.plugins.video.tts import WordTiming
from congty.posting import platforms
from congty.posting.uploaders import REGISTRY
from congty.runner import run_worker
from congty.scheduler import serve
from congty.secrets_store import SecretsStore
from congty.store import Store
from congty.web.server import make_server, start_in_thread
from fakes.fake_platforms import FakePlatforms

ROOT = Path(__file__).resolve().parents[1]
FAKE_CLI = ROOT / "tests" / "fakes" / "fake_cli.py"

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="cần ffmpeg và ffprobe")

STORY = ("Đêm đó, tôi nghe tiếng gõ cửa nhà số 13. Không ai đứng ngoài cả. "
         "Tôi mở cửa, và căn nhà bỗng thở dài. Từ đó tôi biết mình không đơn độc.")
KICH_BAN = (
    "## Phần 1\nĐêm đó, tôi nghe tiếng gõ cửa nhà số 13. Không ai đứng ngoài cả.\n\n"
    "## Phần 2\nTôi mở cửa, và căn nhà bỗng thở dài. Từ đó tôi biết mình không đơn độc.\n\n"
    "## Đăng bài\n- Tiêu đề YouTube: Ngôi nhà số 13\n- Caption: Ai đang gõ cửa?\n- Hashtag: #truyenma\n")


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], check=True)


def fake_synthesize(text, voice, rate, out_mp3):
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=2", out_mp3)
    words = text.split()
    step = 2.0 / max(len(words), 1)
    return [WordTiming(w, i * step, (i + 1) * step) for i, w in enumerate(words)]


class FakeClock:
    """Đồng hồ giả: giờ thật cộng một độ lệch mà test tăng tùy ý."""

    def __init__(self):
        self.offset = timedelta(0)

    def __call__(self) -> datetime:
        return datetime.now() + self.offset


def _get(port, path, body=None, method=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    c.request(method or ("POST" if body is not None else "GET"), path, body=data, headers=headers)
    r = c.getresponse()
    out = r.status, r.getheader("Location"), r.read()
    c.close()
    return out


def _connect(port, platform):
    """Làm như trình duyệt: /oauth/<nen_tang>/bat-dau -> trang đăng nhập giả -> callback."""
    st, loc, _ = _get(port, f"/oauth/{platform}/bat-dau")
    assert st == 302, st
    u = urlsplit(loc)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=15)
    c.request("GET", f"{u.path}?{u.query}")
    r = c.getresponse()
    r.read()
    c.close()
    assert r.status == 302
    cb = urlsplit(r.getheader("Location"))
    assert cb.path == f"/oauth/{platform}/callback" and cb.port == port
    st, _, body = _get(port, f"{cb.path}?{cb.query}")
    assert st == 200, body.decode()


def _posts(port):
    out = []
    for s in ("cho", "dang_tai", "da_dang", "loi"):
        out += json.loads(_get(port, f"/api/bai-dang?status={s}")[2])["posts"]
    return out


def test_e2e_posting(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "show_toast", lambda title, msg: None)
    monkeypatch.setattr(video_plugin, "synthesize", fake_synthesize)
    monkeypatch.setattr(preflight, "_has_edge_tts", lambda: True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))  # kho bí mật mặc định nằm trong tmp
    monkeypatch.setenv("APPDATA", str(tmp_path / "home" / "AppData"))
    clear_registry()

    cdir = tmp_path / "companies" / "video_ai"
    shutil.copytree(ROOT / "companies" / "video_ai", cdir)
    script = {
        "title": "Ngôi nhà số 13",
        "departments": {
            "Phòng Ý tưởng": "1. **Ngôi nhà số 13**\n2. **Tiếng gõ cửa**\n3. **Cây đa đầu làng**",
            "Phòng Content": "# Ngôi nhà số 13\n\n" + STORY,
            "Phòng Tạo nội dung": KICH_BAN,
            "Phòng Đạo diễn": '{"voice": "vi-VN-HoaiMyNeural", "rate": "+0%", "mood": "hồi hộp"}',
        },
    }
    script_path = tmp_path / "script.json"
    script_path.write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    data = yaml.safe_load((ROOT / "workers.yaml").read_text(encoding="utf-8"))
    for w in data["workers"]:
        w["command"] = [sys.executable, str(FAKE_CLI)]
        w["env"] = {"FAKE_MODE": "script", "FAKE_SCRIPT": str(script_path)}
    workers_yaml = tmp_path / "workers.yaml"
    workers_yaml.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    gp = cdir / "gameplay"
    gp.mkdir(exist_ok=True)
    for i in range(2):
        _ffmpeg("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
                "-pix_fmt", "yuv420p", gp / f"clip{i}.mp4")

    fake = FakePlatforms().start()
    fake.tiktok_post_ids = [7000000000000000001]  # có id công khai -> có đường dẫn
    platforms.override_base_urls(fake.urls())
    clock = FakeClock()
    secrets_path = tmp_path / "home" / ".config" / "congty" / "secrets.json"
    company = load_company(cdir, workers_yaml)
    server = make_server(company, load_workers(workers_yaml), cdir / "congty.db",
                         threading.Event(), port=0, clock=clock,
                         secrets_path=secrets_path)
    start_in_thread(server)
    port = server.server_address[1]
    try:
        # 1. nhập mã ứng dụng + kết nối hai tài khoản qua tuyến OAuth thật
        for app, key in (("youtube", "youtube"), ("tiktok", "tiktok")):
            cid, csec = fake.client[key]
            st, _, body = _get(port, "/api/tai-khoan/ung-dung",
                               {"nen_tang": app, "client_id": cid, "client_secret": csec})
            assert st == 200, body
        _connect(port, "youtube")
        _connect(port, "tiktok")
        accounts = json.loads(_get(port, "/api/tai-khoan")[2])["accounts"]
        assert sorted(a["platform"] for a in accounts) == ["tiktok", "youtube"]
        for a in accounts:
            st, _, body = _get(port, "/api/tai-khoan/tu-dong", {"id": a["id"], "bat": True})
            assert st == 200, body

        # 2. giao việc chế độ auto -> done -> bài đăng được xếp hàng
        code = cli.main(["--company", str(cdir), "giao", "truyện ma nhà số 13",
                         "--che-do", "auto"], clock=clock)
        assert code == 0
        posts = _posts(port)
        assert len(posts) == 5, posts  # ban_dai(YT) + 2 phần x (YT Shorts, TikTok)
        assert {p["status"] for p in posts} == {"cho"}

        # 3. các vòng phục vụ với đồng hồ giả: bài nào đến giờ thì đăng, chưa tới giờ thì giữ
        def one_round():
            with Store(cdir / "congty.db") as store:
                eng = Engine(company, load_workers(workers_yaml), store, runner=run_worker,
                             clock=clock)
                serve(eng, store, once=True, secrets=SecretsStore(secrets_path),
                      uploaders=REGISTRY)

        def state():
            return {(p["platform"], p["file"]): p for p in _posts(port)}

        def done(st, plat, f):
            return st[(plat, f)]["status"] == "da_dang" and bool(st[(plat, f)]["url"])

        # Mỗi tài khoản có hàng riêng: YouTube = bản dài ngay, Phần 1 +3 giờ, Phần 2 +6 giờ;
        # TikTok (chỉ có các phần) = Phần 1 ngay, Phần 2 +3 giờ.
        one_round()
        st = state()
        assert done(st, "youtube", "video/ban_dai.mp4") and done(st, "tiktok", "video/phan_01.mp4")
        assert {k for k, p in st.items() if p["status"] == "cho"} == {
            ("youtube", "video/phan_01.mp4"), ("youtube", "video/phan_02.mp4"),
            ("tiktok", "video/phan_02.mp4")}

        clock.offset += timedelta(hours=3, minutes=1)  # +3 giờ
        one_round()
        st = state()
        assert done(st, "youtube", "video/phan_01.mp4") and done(st, "tiktok", "video/phan_02.mp4")
        assert st[("youtube", "video/phan_02.mp4")]["status"] == "cho"

        clock.offset += timedelta(hours=3)  # +6 giờ
        one_round()
        final = _posts(port)
        assert len(final) == 5
        assert all(p["status"] == "da_dang" and p["url"] for p in final), final
    finally:
        server.shutdown()
        server.server_close()
        platforms.override_base_urls({})
        fake.stop()
        clear_registry()
