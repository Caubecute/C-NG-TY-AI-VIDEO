"""Pick a gameplay clip from the owner's folder."""
from __future__ import annotations

import random
from pathlib import Path

from congty.util import slugify

VIDEO_EXTS = {".mp4", ".mkv", ".mov"}
_ANY_MOODS = {"", "bat-ky"}


class GameplayError(Exception):
    pass


def pick_clip(gameplay_dir: Path, mood: str, rng: random.Random) -> Path:
    gameplay_dir = Path(gameplay_dir)
    clips: list[Path] = []
    if gameplay_dir.is_dir():
        clips = sorted(
            p for p in gameplay_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS
        )
    if not clips:
        raise GameplayError(f"Không tìm thấy clip gameplay trong {gameplay_dir}")
    mood_slug = slugify(mood or "", max_len=60) if (mood or "").strip() else ""
    if mood_slug and mood_slug not in _ANY_MOODS:
        matches = []
        for clip in clips:
            rel = clip.relative_to(gameplay_dir)
            names = [*rel.parent.parts, rel.stem]
            if any(mood_slug in slugify(n) for n in names):
                matches.append(clip)
        if matches:
            return rng.choice(matches)
    return rng.choice(clips)
