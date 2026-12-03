from pathlib import Path
from types import SimpleNamespace

from congty import plugins
from congty.plugins.video import preflight
from congty.plugins.video.plugin import VideoPlugin


def _company(gp: Path):
    return SimpleNamespace(video=SimpleNamespace(gameplay_dir=gp))


def test_preflight_all_good(tmp_path, monkeypatch):
    (tmp_path / "toi").mkdir()
    (tmp_path / "toi" / "a.mp4").write_bytes(b"x")
    monkeypatch.setattr(preflight, "_which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(preflight, "_has_edge_tts", lambda: True)
    assert VideoPlugin().check(_company(tmp_path)) == []


def test_preflight_reports_each_problem_with_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight, "_which", lambda name: None)
    monkeypatch.setattr(preflight, "_has_edge_tts", lambda: False)
    problems = VideoPlugin().check(_company(tmp_path / "gp"))
    text = "\n".join(problems)
    assert len(problems) == 4
    assert "Chưa có ffmpeg: chạy `winget install Gyan.FFmpeg` rồi mở lại cửa sổ dòng lệnh" in text
    assert "ffprobe" in text
    assert "pip install edge-tts" in text
    assert "gameplay" in text and str(tmp_path / "gp") in text


def test_check_environment_runs_pipeline_plugin_checks(monkeypatch):
    class P:
        name = "video"

        def check(self, company):
            return ["thiếu X"]

    class NoCheck:
        name = "khac"

    plugins.clear_registry()
    plugins.register(P())
    plugins.register(NoCheck())
    company = SimpleNamespace(pipeline=[
        SimpleNamespace(type="ai", plugin=None),
        SimpleNamespace(type="tool", plugin="video"),
        SimpleNamespace(type="tool", plugin="khac"),
    ])
    try:
        assert plugins.check_environment(company) == ["thiếu X"]
    finally:
        plugins.clear_registry()
