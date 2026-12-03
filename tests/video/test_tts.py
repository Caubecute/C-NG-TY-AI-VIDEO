import sys
import types

import pytest

from congty.plugins.video.tts import WordTiming, synthesize


def _fake(with_boundary=True):
    class Communicate:
        def __init__(self, text, voice, rate="+0%", boundary="SentenceBoundary"):
            self.args = (text, voice, rate)

        async def stream(self):
            yield {"type": "audio", "data": b"MP3"}
            if with_boundary:
                yield {"type": "WordBoundary", "offset": 0, "duration": 4_000_000, "text": "xin"}
                yield {"type": "WordBoundary", "offset": 5_000_000, "duration": 4_000_000, "text": "chào"}

    return types.SimpleNamespace(Communicate=Communicate)


def test_synthesize_uses_fake_edge_tts(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "edge_tts", _fake())
    out = tmp_path / "a.mp3"
    words = synthesize("xin chào", "vi-VN-HoaiMyNeural", "+0%", out)
    assert out.read_bytes() == b"MP3"
    assert words == [WordTiming("xin", 0.0, 0.4), WordTiming("chào", 0.5, 0.9)]


def test_synthesize_no_boundaries(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "edge_tts", _fake(False))
    with pytest.raises(RuntimeError, match="mốc thời gian"):
        synthesize("x", "v", "+0%", tmp_path / "a.mp3")


def test_synthesize_missing_module(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "edge_tts", None)
    with pytest.raises(RuntimeError, match="Chưa cài edge-tts"):
        synthesize("x", "v", "+0%", tmp_path / "a.mp3")
