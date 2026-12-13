"""Chọn nhạc nền theo cùng quy tắc với clip gameplay."""
from __future__ import annotations

import random
from pathlib import Path

from congty.plugins.video.gameplay import candidates
from congty.util import slugify

MUSIC_EXTS = {".mp3", ".m4a", ".wav", ".ogg"}


def music_moods(music_dir: Path) -> list[str]:
    music_dir = Path(music_dir)
    if not music_dir.is_dir():
        return []
    return sorted(p.name for p in music_dir.iterdir() if p.is_dir())


def music_candidates(music_dir: Path, mood: str) -> list[Path]:
    return [] if slugify(mood or "") == "khong" else candidates(music_dir, MUSIC_EXTS, mood)


def pick_track(music_dir: Path, mood: str, rng: random.Random,
               tracks: list[Path] | None = None) -> Path | None:
    if tracks is None:
        tracks = music_candidates(Path(music_dir), mood)
    return rng.choice(tracks) if tracks else None
