"""Dựng gối đầu, tiếp tục khi lỗi và chỉ thay đúng bản được yêu cầu."""
from threading import Event, get_ident

import pytest

from congty.plugins import ToolContext
from congty.plugins.video import plugin as video
from congty.plugins.video.batch import read_batch
from congty.plugins.video.tts import WordTiming
from test_engine import env  # noqa: F401


@pytest.fixture
def batch(env, monkeypatch):
    root = env.tmp / "project"
    (root / "kich_ban").mkdir(parents=True)
    (root / "truyen.md").write_text("# Tên\nCâu chuyện", encoding="utf-8")
    for i in range(1, 3):
        (root / "kich_ban" / f"phan_0{i}.md").write_text(f"Lời {i}", encoding="utf-8")
    (env.company.video.gameplay_dir / "clip.mp4").write_bytes(b"video")
    (env.company.dir / "nhac" / "theme.mp3").write_bytes(b"music")
    env.audio, env.render, env.logs = [], [], []
    env.root = root
    env.ctx = ToolContext(env.company, root, env.logs.append)

    def synth(text, voice, rate, path):
        env.audio.append((path.stem, voice, rate))
        path.write_bytes(text.encode())
        return [WordTiming(text, 0, 1)]

    def render(clip, rng, audio, ass, layout, out, **options):
        env.render.append((out.stem, options.get("music")))
        out.write_bytes(audio.read_bytes())
        return out

    monkeypatch.setattr(video, "synthesize", synth)
    monkeypatch.setattr(video, "render", render)
    monkeypatch.setattr(video, "check_outputs", lambda folder: [])
    return env


def test_prepare_next_while_rendering_in_order(batch, monkeypatch):
    main = get_ident()
    prepared = Event()
    synth, render = video.synthesize, video.render

    def next_audio(*args):
        assert get_ident() != main
        if args[-1].stem == "phan_01":
            prepared.set()
        return synth(*args)

    def wait_for_next(*args, **kwargs):
        assert get_ident() == main
        assert prepared.wait(3), "phải bắt đầu tạo giọng kế tiếp khi vẫn đang dựng"
        if args[-1].stem == "ban_dai":
            assert not any(name == "phan_02" for name, *_ in batch.audio)
        return render(*args, **kwargs)

    monkeypatch.setattr(video, "synthesize", next_audio)
    monkeypatch.setattr(video, "render", wait_for_next)
    result = video.VideoPlugin().run(batch.ctx)
    assert result.ok, result.error
    assert [p.stem for p in result.files] == ["ban_dai", "phan_01", "phan_02"]
    assert [name for name, _ in batch.render] == [p.stem for p in result.files]


def test_resume_only_missing_and_changed_files(batch, monkeypatch):
    synth = video.synthesize

    def fail_last(*args):
        if args[-1].stem == "phan_02":
            raise RuntimeError("Mất mạng")
        return synth(*args)

    monkeypatch.setattr(video, "synthesize", fail_last)
    result = video.VideoPlugin().run(batch.ctx)
    assert not result.ok and "Mất mạng" in result.error
    assert not (batch.root / "video" / "_tam").exists()
    progress = read_batch(batch.root)["progress"]
    assert progress["done"] == 2 and progress["current"] == "phan_02"

    monkeypatch.setattr(video, "synthesize", synth)
    batch.render.clear()
    batch.audio.clear()
    result = video.VideoPlugin().run(batch.ctx)
    assert result.ok and len(result.files) == 3
    assert [name for name, *_ in batch.audio] == ["phan_02"]
    assert len(batch.render) == 1
    assert read_batch(batch.root)["progress"]["reused"] == 2

    (batch.root / "kich_ban" / "phan_01.md").write_text("Chỉnh sửa", encoding="utf-8")
    result.files[0].write_bytes(b"")
    batch.render.clear()
    assert video.VideoPlugin().run(batch.ctx).ok
    assert [name for name, _ in batch.render] == ["ban_dai", "phan_01"]
    batch.ctx.settings["music_enabled"] = "0"
    batch.render.clear()
    assert video.VideoPlugin().run(batch.ctx).ok
    assert len(batch.render) == 3 and all(t is None for _, t in batch.render)
    (batch.company.video.gameplay_dir / "clip.mp4").write_bytes(b"new clip")
    batch.render.clear()
    assert video.VideoPlugin().run(batch.ctx).ok and len(batch.render) == 3


def test_selective_render_validates_before_replacing(batch, monkeypatch):
    assert video.VideoPlugin().run(batch.ctx).ok
    batch.audio.clear()
    batch.render.clear()
    part = batch.root / "video" / "phan_01.mp4"
    before = part.read_bytes()
    (batch.root / "kich_ban" / "phan_01.md").write_text("Bản mới", encoding="utf-8")
    batch.ctx.video_edit = {"name": "phan_01", "voice": "vi-VN-NamMinhNeural",
                            "rate": "+10%", "mute_music": True, "revision": "a"}
    monkeypatch.setattr(video, "check_one", lambda *args: "Thiếu tiếng")
    result = video.VideoPlugin().run(batch.ctx)
    assert not result.ok and "Thiếu tiếng" in result.error
    assert part.read_bytes() == before
    monkeypatch.setattr(video, "check_one", lambda *args: None)
    assert video.VideoPlugin().run(batch.ctx).ok
    assert part.read_text(encoding="utf-8") == "Bản mới"
    assert batch.audio == [("phan_01", "vi-VN-NamMinhNeural", "+10%")]  # tiếng đã lưu từ lần kiểm tra hình bị lỗi
    assert batch.render == [("phan_01", None)] * 2
    assert read_batch(batch.root)["progress"]["focus"] == "phan_01"
    assert set(read_batch(batch.root)["files"]) == {"ban_dai", "phan_01", "phan_02"}


def test_voice_cache_music_only_corruption_and_rate(batch, monkeypatch):
    plugin = video.VideoPlugin()
    assert plugin.run(batch.ctx).ok
    output = batch.root / "video"
    assert (output / "phan_01.srt").read_text(encoding="utf-8") == (
        "1\n00:00:00,000 --> 00:00:01,000\nLời 1\n\n")
    batch.audio.clear()
    batch.ctx.settings["music_enabled"] = "0"
    assert plugin.run(batch.ctx).ok and batch.audio == []
    (output / "_giong/phan_01.mp3").write_bytes(b"bad")
    (output / "_giong/phan_02.json").write_text("[]")
    batch.ctx.settings["music_enabled"] = "1"
    assert plugin.run(batch.ctx).ok
    assert [r[0] for r in batch.audio] == ["phan_01", "phan_02"]
    monkeypatch.setattr(video, "check_one", lambda *args: None)
    batch.ctx.video_edit = {"name": "phan_01", "rate": "+15%", "revision": "x"}
    batch.audio.clear()
    assert plugin.run(batch.ctx).ok and len(batch.audio) == 1
    assert batch.audio[0][2] == "+15%"


def test_render_error_keeps_prefetched_voice_and_old_subtitle(batch, monkeypatch):
    plugin = video.VideoPlugin()
    assert plugin.run(batch.ctx).ok
    batch.audio.clear()
    batch.ctx.video_edit = {"name": "phan_01", "revision": "a"}
    (batch.root / "kich_ban/phan_01.md").write_text("Đã chỉnh", encoding="utf-8")
    monkeypatch.setattr(video, "check_one", lambda *args: "Lỗi")
    assert not plugin.run(batch.ctx).ok
    srt = batch.root / "video/phan_01.srt"
    assert "Lời 1" in srt.read_text(encoding="utf-8")
    monkeypatch.setattr(video, "check_one", lambda *args: None)
    assert plugin.run(batch.ctx).ok
    assert "Đã chỉnh" in srt.read_text(encoding="utf-8")
    assert len(batch.audio) == 1
