from congty.plugins.video.subtitles import chunk_words, write_ass
from congty.plugins.video.tts import WordTiming


def _words():
    texts = ["Đêm.", "Tôi", "nghe", "tiếng", "gõ", "cửa"]
    return [WordTiming(t, i * 0.5, i * 0.5 + 0.4) for i, t in enumerate(texts)]


def test_chunk_three_words_and_sentence_break():
    chunks = chunk_words(_words(), 3)
    assert [c.text for c in chunks] == ["Đêm.", "Tôi nghe tiếng", "gõ cửa"]
    assert (chunks[1].start, chunks[1].end) == (0.5, 1.9)
    assert (chunks[2].start, chunks[2].end) == (2.0, 2.9)


def test_chunk_empty():
    assert chunk_words([], 3) == []


def test_ass_short_has_label_and_center_style(tmp_path):
    out = tmp_path / "s.ass"
    write_ass([WordTiming("xin chào", 1.5, 3.0)], out, "short", label="Phần 2")
    s = out.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in s and "PlayResY: 1920" in s
    assert "ScaledBorderAndShadow: yes" in s
    style = [l for l in s.splitlines() if l.startswith("Style: Default")][0]
    f = style.split(",")
    assert f[18] == "5" and f[2] == "96" and f[7] == "-1"
    assert "Phần 2" in s
    assert "0:00:01.50" in s


def test_ass_long_bottom(tmp_path):
    out = tmp_path / "l.ass"
    write_ass([WordTiming("a { b }\nc", 0, 1)], out, "long")
    s = out.read_text(encoding="utf-8")
    assert "PlayResX: 1920" in s and "PlayResY: 1080" in s
    style = [l for l in s.splitlines() if l.startswith("Style: Default")][0]
    f = style.split(",")
    assert f[18] == "2" and f[2] == "54" and f[21] == "80"
    assert "a \\{ b \\}\\Nc" in s
    assert "Label" not in s.split("[Events]")[1]
