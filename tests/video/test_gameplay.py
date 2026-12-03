import random

import pytest

from congty.plugins.video.gameplay import GameplayError, pick_clip


def _touch(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")


def test_pick_clip_prefers_mood(tmp_path):
    _touch(tmp_path / "toi" / "a.mp4")
    _touch(tmp_path / "ban-ngay" / "b.mp4")
    for seed in range(5):
        assert pick_clip(tmp_path, "tối", random.Random(seed)) == tmp_path / "toi" / "a.mp4"


def test_pick_clip_any_and_fallback(tmp_path):
    _touch(tmp_path / "a.mkv")
    _touch(tmp_path / "note.txt")
    assert pick_clip(tmp_path, "bất kỳ", random.Random(1)).name == "a.mkv"
    assert pick_clip(tmp_path, "hang", random.Random(1)).name == "a.mkv"


def test_pick_clip_empty_dir_error(tmp_path):
    with pytest.raises(GameplayError) as e:
        pick_clip(tmp_path, "tối", random.Random(0))
    assert str(tmp_path) in str(e.value)
    assert "Không tìm thấy clip gameplay" in str(e.value)


def test_pick_clip_missing_dir_error(tmp_path):
    with pytest.raises(GameplayError):
        pick_clip(tmp_path / "nope", "", random.Random(0))
