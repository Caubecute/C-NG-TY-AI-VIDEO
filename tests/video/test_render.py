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
    assert vf.startswith("crop=") and ",scale=1080:1920,setsar=1," in vf
    assert r"ass='C\:/x/sub.ass'" in vf
    assert "1:a" in cmd and "-map" in cmd
    assert cmd.index("-t") > cmd.index("a.mp3")  # output option
    assert "-shortest" in cmd and cmd[-1] == "o.mp4"


def test_ffmpeg_cmd_long_and_space_path():
    cmd = build_ffmpeg_cmd(
        Path("c.mp4"), 0, Path("a.mp3"), Path("C:/x y/sub.ass"), 5, "long", Path("o.mp4")
    )
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("crop=") and ",scale=1920:1080,setsar=1," in vf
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


def test_cmd_without_music_crops_before_scaling():
    cmd = build_ffmpeg_cmd(
        Path("clip.mp4"), 1.5, Path("a.mp3"), Path("s.ass"), 5.0, "short", Path("o.mp4"))
    assert cmd == [
        "ffmpeg", "-y", "-stream_loop", "-1", "-ss", "1.500", "-i", "clip.mp4",
        "-i", "a.mp3", "-t", "5.000", "-map", "0:v", "-map", "1:a",
        "-vf", "crop=w='min(iw,ih*1080/1920)':h='min(ih,iw*1920/1080)':exact=1,"
        "scale=1080:1920,setsar=1,ass=s.ass", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-b:a", "160k", "-shortest", "-movflags", "+faststart", "o.mp4"]


def test_cmd_with_music_has_sidechain_and_fades():
    cmd = build_ffmpeg_cmd(
        Path("clip.mp4"), 0, Path("a.mp3"), Path("s.ass"), 30.0, "short", Path("o.mp4"),
        music=Path("m.mp3"), music_volume_db=-18.0)
    assert cmd.count("-stream_loop") == 2
    fc = cmd[cmd.index("-filter_complex") + 1]
    for part in ("sidechaincompress", "afade=t=in", "afade=t=out", "volume=-18dB", "amix"):
        assert part in fc
    assert "afade=t=out:st=27.000:d=3" in fc
    assert "[aout]" in cmd and "m.mp3" in cmd
    assert "-vf" in cmd and cmd[-1] == "o.mp4"


@needs_ffmpeg
def test_narrow_source_and_special_subtitle_path(tmp_path):
    from congty.plugins.video.render import probe_media
    from congty.plugins.video.subtitles import write_ass
    from congty.plugins.video.tts import WordTiming

    folder = tmp_path / "Phim A,B [thử] O'Brien"
    folder.mkdir()
    clip = folder / "clip.mp4"
    audio = folder / "voice.mp3"
    for src, dest in (("testsrc2=size=160x400:rate=10:duration=1", clip),
                      ("sine=frequency=440:duration=0.8", audio)):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", src, str(dest)],
                       check=True)
    sub = folder / "phụ đề.ass"
    write_ass([WordTiming("Xin chào", 0, 0.6)], sub, "short")
    out = render(clip, random.Random(1), audio, sub, "short", folder / "a.mp4")
    w, h, duration, audio_ok = probe_media(out)
    assert (w, h) == (1080, 1920) and audio_ok and duration > 0
    data = out.read_bytes()
    assert 0 < data.index(b"moov") < data.index(b"mdat")
