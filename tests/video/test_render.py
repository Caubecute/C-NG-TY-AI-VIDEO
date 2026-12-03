import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from congty.plugins.video.render import build_ffmpeg_cmd, probe_duration, render

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")


def test_ffmpeg_cmd_short_vertical():
    cmd = build_ffmpeg_cmd(
        Path("clip.mp4"), 1.5, Path("a.mp3"), Path("C:/x/sub.ass"), 5.0, "short", Path("o.mp4")
    )
    assert "-stream_loop" in cmd and cmd[cmd.index("-stream_loop") + 1] == "-1"
    vf = cmd[cmd.index("-vf") + 1]
    assert "crop=1080:1920" in vf
    assert r"ass=C\:/x/sub.ass" in vf
    assert "1:a" in cmd and "-map" in cmd
    assert cmd.index("-t") > cmd.index("a.mp3")  # output option
    assert "-shortest" in cmd and cmd[-1] == "o.mp4"


def test_ffmpeg_cmd_long_and_space_path():
    cmd = build_ffmpeg_cmd(
        Path("c.mp4"), 0, Path("a.mp3"), Path("C:/x y/sub.ass"), 5, "long", Path("o.mp4")
    )
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,")
    assert r"ass='C\:/x y/sub.ass'" in vf


def _make_inputs(tmp_path):
    clip = tmp_path / "clip.mp4"
    audio = tmp_path / "a.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
         "-pix_fmt", "yuv420p", str(clip)], check=True, capture_output=True)
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=5", str(audio)],
        check=True, capture_output=True)
    ass = tmp_path / "s.ass"
    from congty.plugins.video.subtitles import write_ass
    from congty.plugins.video.tts import WordTiming
    write_ass([WordTiming("xin chào", 0.0, 2.0)], ass, "short", label="Phần 1")
    return clip, audio, ass


@needs_ffmpeg
def test_render_loops_short_clip(tmp_path):
    clip, audio, ass = _make_inputs(tmp_path)
    out = tmp_path / "o.mp4"
    assert render(clip, random.Random(0), audio, ass, "short", out) == out
    assert 4.8 <= probe_duration(out) <= 5.3
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "json", str(out)],
        check=True, capture_output=True, text=True).stdout)
    s = info["streams"][0]
    assert (s["width"], s["height"]) == (1080, 1920)


@needs_ffmpeg
def test_render_failure_raises(tmp_path):
    clip, audio, ass = _make_inputs(tmp_path)
    clip.write_bytes(b"garbage")
    with pytest.raises(Exception):
        render(clip, random.Random(0), audio, ass, "short", tmp_path / "o.mp4")


def test_missing_ffmpeg_gives_install_hint(monkeypatch):
    from congty.plugins.video import render as rmod

    def nofile(*a, **k):
        raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(rmod.subprocess, "run", nofile)
    with pytest.raises(RuntimeError) as exc:
        probe_duration(Path("a.mp3"))
    assert "winget install Gyan.FFmpeg" in str(exc.value)
    assert "ffprobe" in str(exc.value)
