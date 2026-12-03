import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from congty import plugins
from congty.plugins import ToolContext
from congty.plugins.video import plugin as vp
from congty.plugins.video.plugin import VideoPlugin, clean_narration
from congty.plugins.video.tts import WordTiming

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")


def _company(tmp_path):
    return SimpleNamespace(
        video=SimpleNamespace(gameplay_dir=tmp_path / "gp", default_voice="vi-VN-HoaiMyNeural")
    )


def test_clean_narration():
    md = "# Tiêu đề\n\n## Phần 1\n\n**Xin** _chào_ bạn.\n\n\n> Trích dẫn\n"
    assert clean_narration(md) == "Xin chào bạn.\nTrích dẫn"


def test_missing_story_returns_error(tmp_path):
    logs = []
    ctx = ToolContext(_company(tmp_path), tmp_path / "p", logs.append)
    (tmp_path / "p").mkdir()
    r = VideoPlugin().run(ctx)
    assert r.ok is False and "truyen.md" in r.error


def test_missing_scripts_returns_error(tmp_path):
    p = tmp_path / "p"
    p.mkdir()
    (p / "truyen.md").write_text("Xin chào.", encoding="utf-8")
    r = VideoPlugin().run(ToolContext(_company(tmp_path), p, lambda m: None))
    assert r.ok is False and "kich_ban" in r.error


def test_builtin_registers_video():
    plugins.clear_registry()
    plugins.load_builtin_plugins()
    assert plugins.get_plugin("video").name == "video"
    plugins.clear_registry()


@needs_ffmpeg
def test_plugin_produces_all_files(tmp_path, monkeypatch):
    gp = tmp_path / "gp"
    gp.mkdir()
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25:duration=2",
         "-pix_fmt", "yuv420p", str(gp / "c.mp4")], check=True, capture_output=True)

    def fake_synth(text, voice, rate, out_mp3):
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(out_mp3)],
            check=True, capture_output=True)
        return [WordTiming("xin", 0.0, 1.0), WordTiming("chào", 1.0, 2.0)]

    monkeypatch.setattr(vp, "synthesize", fake_synth)
    p = tmp_path / "p"
    (p / "kich_ban").mkdir(parents=True)
    (p / "truyen.md").write_text("# T\n\nXin chào cả nhà.", encoding="utf-8")
    (p / "kich_ban" / "phan_01.md").write_text("## Phần 1\nXin chào.", encoding="utf-8")
    (p / "kich_ban" / "phan_02.md").write_text("## Phần 2\nTạm biệt.", encoding="utf-8")
    (p / "dao_dien.json").write_text(
        json.dumps({"voice": "vi-VN-NamMinhNeural", "rate": "+0%", "mood": "bất kỳ"}),
        encoding="utf-8")
    logs = []
    r = VideoPlugin().run(ToolContext(_company(tmp_path), p, logs.append))
    assert r.ok, r.error
    for n in ("ban_dai", "phan_01", "phan_02"):
        assert (p / "video" / f"{n}.mp4").exists()
    assert not (p / "video" / "_tam").exists()
    assert len(r.files) == 3 and logs


def test_done_message_for_final_review_toast():
    assert VideoPlugin.done_message == "Video xong"


def test_prompt_notes_list_gameplay_moods(tmp_path):
    gp = tmp_path / "gp"
    for name in ("toi", "hang", "ban-ngay"):
        (gp / name).mkdir(parents=True)
    (gp / "le.mp4").write_bytes(b"x")
    vp_ = VideoPlugin()
    note = vp_.prompt_notes(_company(tmp_path), "dao_dien")
    assert note.splitlines()[0] == (
        "Các loại clip có sẵn (chọn đúng một tên cho mood): ban-ngay, hang, toi")
    assert vp_.prompt_notes(_company(tmp_path), "content") is None


def test_prompt_notes_any_when_no_subfolders(tmp_path):
    (tmp_path / "gp").mkdir()
    note = VideoPlugin().prompt_notes(_company(tmp_path), "dao_dien")
    assert note.splitlines()[0] == "Các loại clip có sẵn (chọn đúng một tên cho mood): bất kỳ"
