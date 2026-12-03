import json
import random
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from congty.plugins import ToolContext
from congty.plugins.video import plugin as vp
from congty.plugins.video.music import music_moods, pick_track
from congty.plugins.video.render import probe_duration, render
from congty.plugins.video.tts import WordTiming

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg")


def _touch(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def test_pick_track_mood_and_none(tmp_path):
    _touch(tmp_path / "rung-ron" / "a.mp3")
    _touch(tmp_path / "buon" / "b.mp3")
    assert pick_track(tmp_path, "rùng rợn", random.Random(0)).name == "a.mp3"
    assert pick_track(tmp_path, "không", random.Random(0)) is None
    assert pick_track(tmp_path / "trong", "bất kỳ", random.Random(0)) is None
    (tmp_path.parent / (tmp_path.name + "_e")).mkdir()
    assert pick_track(tmp_path.parent / (tmp_path.name + "_e"), "bất kỳ", random.Random(0)) is None
    assert pick_track(tmp_path, "bất kỳ", random.Random(0)).name in {"a.mp3", "b.mp3"}
    assert music_moods(tmp_path) == ["buon", "rung-ron"]
    assert music_moods(tmp_path / "nope") == []


def _company(tmp_path):
    return SimpleNamespace(video=SimpleNamespace(
        gameplay_dir=tmp_path / "gp", default_voice="vi-VN-HoaiMyNeural"))


def _setup(tmp_path, monkeypatch, music_bytes=None):
    gp = tmp_path / "gp"
    gp.mkdir()
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
         "-pix_fmt", "yuv420p", str(gp / "c.mp4")], check=True, capture_output=True)
    nhac = tmp_path / "nhac"
    nhac.mkdir()
    if music_bytes is None:
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=2",
                        str(nhac / "m.mp3")], check=True, capture_output=True)
    else:
        (nhac / "m.mp3").write_bytes(music_bytes)

    def fake_synth(text, voice, rate, out_mp3):
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(out_mp3)],
            check=True, capture_output=True)
        return [WordTiming("xin", 0.0, 1.0)]

    monkeypatch.setattr(vp, "synthesize", fake_synth)
    p = tmp_path / "p"
    (p / "kich_ban").mkdir(parents=True)
    (p / "truyen.md").write_text("Xin chào cả nhà.", encoding="utf-8")
    (p / "kich_ban" / "phan_01.md").write_text("Xin chào.", encoding="utf-8")
    (p / "dao_dien.json").write_text(
        json.dumps({"voice": "vi-VN-NamMinhNeural", "rate": "+0%", "mood": "bất kỳ",
                    "music": "bất kỳ"}), encoding="utf-8")
    return p


@needs_ffmpeg
def test_render_with_music_has_audio_and_duration(tmp_path):
    clip = tmp_path / "clip.mp4"
    voice = tmp_path / "v.mp3"
    music = tmp_path / "m.mp3"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
                    "-pix_fmt", "yuv420p", str(clip)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                    str(voice)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=2",
                    str(music)], check=True, capture_output=True)
    ass = tmp_path / "s.ass"
    from congty.plugins.video.subtitles import write_ass
    write_ass([WordTiming("xin chào", 0.0, 2.0)], ass, "short", label="Phần 1")
    out = tmp_path / "o.mp4"
    render(clip, random.Random(0), voice, ass, "short", out, music=music, music_volume_db=-18.0)
    assert 4.8 <= probe_duration(out) <= 5.4
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type",
         "-of", "json", str(out)], check=True, capture_output=True, text=True).stdout)
    assert len(info["streams"]) == 1


@needs_ffmpeg
def test_corrupt_music_falls_back(tmp_path, monkeypatch):
    p = _setup(tmp_path, monkeypatch, music_bytes=random.Random(1).randbytes(4000))
    logs = []
    r = vp.VideoPlugin().run(ToolContext(_company(tmp_path), p, logs.append))
    assert r.ok, r.error
    assert (p / "video" / "ban_dai.mp4").exists() and (p / "video" / "phan_01.mp4").exists()
    assert any("Bỏ nhạc nền cho ban_dai.mp4" in m for m in logs)


@needs_ffmpeg
def test_music_used_when_valid_and_disabled_by_setting(tmp_path, monkeypatch):
    p = _setup(tmp_path, monkeypatch)
    used = []
    real = vp.render

    def spy(*a, **k):
        used.append(k.get("music"))
        return real(*a, **k)

    monkeypatch.setattr(vp, "render", spy)
    logs = []
    r = vp.VideoPlugin().run(ToolContext(_company(tmp_path), p, logs.append))
    assert r.ok, r.error
    assert used and all(m is not None for m in used)
    assert not any("Bỏ nhạc nền" in m for m in logs)

    used.clear()
    r = vp.VideoPlugin().run(ToolContext(_company(tmp_path), p, logs.append,
                                         {"music_enabled": "0"}))
    assert r.ok, r.error
    assert used and all(m is None for m in used)


@needs_ffmpeg
def test_music_disabled_setting(tmp_path, monkeypatch):
    test_music_used_when_valid_and_disabled_by_setting(tmp_path, monkeypatch)


def test_music_volume_setting_passed(tmp_path, monkeypatch):
    p = tmp_path / "p"
    (p / "kich_ban").mkdir(parents=True)
    (p / "truyen.md").write_text("Xin chào.", encoding="utf-8")
    (p / "kich_ban" / "phan_01.md").write_text("x", encoding="utf-8")
    _touch(tmp_path / "nhac" / "m.mp3")
    calls = []
    monkeypatch.setattr(vp, "synthesize", lambda *a, **k: [])
    monkeypatch.setattr(vp, "write_ass", lambda *a, **k: None)
    monkeypatch.setattr(vp, "pick_clip", lambda *a, **k: tmp_path / "c.mp4")
    monkeypatch.setattr(vp, "render", lambda *a, **k: calls.append(k) or a[-1])
    monkeypatch.setattr(vp, "check_outputs", lambda f: [])
    r = vp.VideoPlugin().run(ToolContext(_company(tmp_path), p, lambda m: None,
                                         {"music_volume_db": "-12"}))
    assert r.ok, r.error
    assert calls and all(c["music_volume_db"] == -12.0 for c in calls)
    assert all(c["music"].name == "m.mp3" for c in calls)


def test_dao_dien_prompt_lists_music_moods(tmp_path):
    (tmp_path / "gp").mkdir()
    _touch(tmp_path / "nhac" / "rung-ron" / "a.mp3")
    _touch(tmp_path / "nhac" / "buon" / "b.mp3")
    note = vp.VideoPlugin().prompt_notes(_company(tmp_path), "dao_dien")
    assert "Các loại nhạc có sẵn: buon, rung-ron" in note
    assert "Các loại clip có sẵn" in note


def test_dao_dien_prompt_music_any_when_no_folders(tmp_path):
    (tmp_path / "gp").mkdir()
    note = vp.VideoPlugin().prompt_notes(_company(tmp_path), "dao_dien")
    assert "Các loại nhạc có sẵn: bất kỳ" in note
