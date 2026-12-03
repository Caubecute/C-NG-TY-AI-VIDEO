import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from congty.plugins import ToolContext
from congty.plugins.video import plugin as vp
from congty.plugins.video.check import check_outputs

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg")


def _video(path: Path, size: str, audio: bool = True):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
           f"color=c=black:size={size}:rate=10:duration=0.5"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", "-c:a", "aac"]
    subprocess.run(cmd + ["-pix_fmt", "yuv420p", str(path)], check=True)


def _project(tmp_path, n_parts=2) -> Path:
    p = tmp_path / "p"
    (p / "kich_ban").mkdir(parents=True)
    for i in range(1, n_parts + 1):
        (p / "kich_ban" / f"phan_{i:02d}.md").write_text("x", encoding="utf-8")
    return p


@needs_ffmpeg
def test_check_passes_for_correct_outputs(tmp_path):
    p = _project(tmp_path)
    _video(p / "video" / "ban_dai.mp4", "1920x1080")
    _video(p / "video" / "phan_01.mp4", "1080x1920")
    _video(p / "video" / "phan_02.mp4", "1080x1920")
    assert check_outputs(p) == []


@needs_ffmpeg
def test_check_reports_missing_wrong_size_and_empty(tmp_path):
    p = _project(tmp_path, 3)
    _video(p / "video" / "ban_dai.mp4", "1280x720")
    _video(p / "video" / "phan_01.mp4", "1080x1920")
    (p / "video" / "phan_02.mp4").write_bytes(b"")
    problems = check_outputs(p)
    text = "\n".join(problems)
    assert "ban_dai.mp4" in text and "1920x1080" in text and "1280x720" in text
    assert "phan_02.mp4" in text and "rỗng" in text
    assert "phan_03.mp4" in text and "Thiếu" in text
    assert not any("phan_01" in x for x in problems)


@needs_ffmpeg
def test_check_requires_audio_stream(tmp_path):
    p = _project(tmp_path, 1)
    _video(p / "video" / "ban_dai.mp4", "1920x1080")
    _video(p / "video" / "phan_01.mp4", "1080x1920", audio=False)
    problems = check_outputs(p)
    assert len(problems) == 1
    assert "phan_01.mp4" in problems[0] and "âm thanh" in problems[0]


def test_check_missing_long_video(tmp_path):
    p = _project(tmp_path, 1)
    assert any("ban_dai.mp4" in x for x in check_outputs(p))


def test_plugin_fails_when_technical_check_fails(tmp_path, monkeypatch):
    p = _project(tmp_path, 1)
    (p / "truyen.md").write_text("Xin chào.", encoding="utf-8")
    monkeypatch.setattr(vp, "synthesize", lambda *a, **k: [])
    monkeypatch.setattr(vp, "write_ass", lambda *a, **k: None)
    monkeypatch.setattr(vp, "pick_clip", lambda *a, **k: Path("c.mp4"))
    monkeypatch.setattr(vp, "render", lambda clip, rng, audio, ass, layout, out: out)
    monkeypatch.setattr(vp, "check_outputs", lambda folder: ["Thiếu video phan_01.mp4"])
    company = SimpleNamespace(video=SimpleNamespace(gameplay_dir=tmp_path,
                                                    default_voice="vi-VN-HoaiMyNeural"))
    r = vp.VideoPlugin().run(ToolContext(company, p, lambda m: None))
    assert r.ok is False
    assert "Kiểm tra kỹ thuật" in r.error and "phan_01.mp4" in r.error
