"""Chạy thử toàn bộ qua bảng điều khiển: phuc-vu + web -> giao việc -> video xong -> tải có Range."""
import http.client
import json
import socket
import threading
import time
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from congty import cli, notify
from congty.plugins import clear_registry
from congty.plugins.video import plugin as video_plugin
from congty.plugins.video import preflight
from congty.plugins.video.tts import WordTiming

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


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def fake_synthesize(text, voice, rate, out_mp3):
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=2", out_mp3)
    words = text.split()
    step = 2.0 / max(len(words), 1)
    return [WordTiming(w, i * step, (i + 1) * step) for i, w in enumerate(words)]


def _req(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


def test_e2e_web(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "show_toast", lambda title, msg: None)
    monkeypatch.setattr(video_plugin, "synthesize", fake_synthesize)
    monkeypatch.setattr(preflight, "_has_edge_tts", lambda: True)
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
    import yaml
    data = yaml.safe_load((ROOT / "workers.yaml").read_text(encoding="utf-8"))
    for w in data["workers"]:
        w["command"] = [sys.executable, str(FAKE_CLI)]
        w["env"] = {"FAKE_MODE": "script", "FAKE_SCRIPT": str(script_path)}
    (tmp_path / "workers.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    gp = cdir / "gameplay"
    gp.mkdir(exist_ok=True)
    for i in range(3):
        _ffmpeg("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
                "-pix_fmt", "yuv420p", gp / f"clip{i}.mp4")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    stop = threading.Event()
    box = {}
    t = threading.Thread(target=lambda: box.update(code=cli.main(
        ["--company", str(cdir), "phuc-vu", "--cong", str(port)], _serve_stop=stop)), daemon=True)
    t.start()
    try:
        for _ in range(100):
            try:
                if _req(port, "GET", "/api/trang-thai")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("máy chủ web không lên")
        st, _h, b = _req(port, "POST", "/api/giao", {"yeu_cau": "truyện ma nhà số 13", "che_do": "auto"})
        assert st == 200, b
        status = None
        deadline = time.time() + 60
        while time.time() < deadline:
            snap = json.loads(_req(port, "GET", "/api/trang-thai")[2])
            projs = [p for p in snap["projects"] if p["id"] == 1]
            status = projs[0]["status"] if projs else None
            if status in ("done", "failed", "error"):
                break
            time.sleep(0.3)
        assert status == "done", status
        st, _h, b = _req(port, "GET", "/api/du-an/1")
        assert st == 200
        assert "video/ban_dai.mp4" in json.loads(b)["files"]
        st, h, b = _req(port, "GET", "/tep/1/video/ban_dai.mp4", headers={"Range": "bytes=0-99"})
        assert st == 206 and len(b) == 100
        assert h["Content-Range"].startswith("bytes 0-99/")
    finally:
        stop.set()
        t.join(15)
        clear_registry()
    assert not t.is_alive() and box["code"] == 0
