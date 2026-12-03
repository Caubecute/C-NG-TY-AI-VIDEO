"""Pick a background music track from the owner's folder (same rules as gameplay clips)."""
from __future__ import annotations

import random
from pathlib import Path

from congty.util import slugify

MUSIC_EXTS = {".mp3", ".m4a", ".wav", ".ogg"}
_ANY_MOODS = {"", "bat-ky"}
_NO_MOODS = {"khong"}


def music_moods(music_dir: Path) -> list[str]:
    music_dir = Path(music_dir)
    if not music_dir.is_dir():
        return []
    return sorted(p.name for p in music_dir.iterdir() if p.is_dir())


def pick_track(music_dir: Path, mood: str, rng: random.Random) -> Path | None:
    """Chọn một bài nhạc nền; None nếu mood là "không" hoặc không có file nào."""
    music_dir = Path(music_dir)
    mood_slug = slugify(mood or "", max_len=60) if (mood or "").strip() else ""
    if mood_slug in _NO_MOODS or not music_dir.is_dir():
        return None
    tracks = sorted(
        p for p in music_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in MUSIC_EXTS
    )
    if not tracks:
        return None
    if mood_slug and mood_slug not in _ANY_MOODS:
        matches = []
        for t in tracks:
            rel = t.relative_to(music_dir)
            names = [*rel.parent.parts, rel.stem]
            if any(mood_slug in slugify(n) for n in names):
                matches.append(t)
        if matches:
            return rng.choice(matches)
    return rng.choice(tracks)
