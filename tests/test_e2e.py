"""Chạy thử toàn bộ: CLI -> runner thật (subprocess CLI giả) -> video thật bằng ffmpeg."""
import json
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


def test_e2e_full_pipeline(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(notify, "show_toast", lambda title, msg: None)
    monkeypatch.setattr(video_plugin, "synthesize", fake_synthesize)
    monkeypatch.setattr(preflight, "_has_edge_tts", lambda: True)  # edge-tts giả ở trên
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

    workers = (ROOT / "workers.yaml").read_text(encoding="utf-8")
    import yaml
    data = yaml.safe_load(workers)
    for w in data["workers"]:
        w["command"] = [sys.executable, str(FAKE_CLI)]
        w["env"] = {"FAKE_MODE": "script", "FAKE_SCRIPT": str(script_path)}
    (tmp_path / "workers.yaml").write_text(
        yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    gp = cdir / "gameplay"
    gp.mkdir(exist_ok=True)
    for i in range(3):
        _ffmpeg("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
                "-pix_fmt", "yuv420p", gp / f"clip{i}.mp4")

    try:
        code = cli.main(["--company", str(cdir), "giao", "truyện ma nhà số 13", "--che-do", "auto"])
    finally:
        clear_registry()
    out = capsys.readouterr().out
    assert code == 0, out
    assert "done" in out, out

    folders = [p for p in (cdir / "du_an").iterdir() if p.is_dir()]
    assert len(folders) == 1 and folders[0].name.endswith("ngoi-nha-so-13"), folders
    folder = folders[0]
    assert (folder / "dang_bai.md").is_file()
    long_video = folder / "video" / "ban_dai.mp4"
    shorts = sorted((folder / "video").glob("phan_*.mp4"))
    assert len(shorts) >= 2
    for f in [long_video, *shorts]:
        assert _duration(f) > 0
