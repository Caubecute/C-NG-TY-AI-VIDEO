"""Chọn clip và lọc kho tư liệu một lần cho cả loạt video."""
from __future__ import annotations

import random
from pathlib import Path

from congty.util import slugify

VIDEO_EXTS = {".mp4", ".mkv", ".mov"}


class GameplayError(Exception):
    pass


def candidates(root: Path, extensions: set[str], mood: str) -> list[Path]:
    if not root.is_dir():
        return []
    files = sorted(p for p in root.rglob("*") if p.suffix.lower() in extensions and p.is_file())
    key = slugify(mood) if (mood or "").strip() else ""
    if key in ("", "bat-ky"):
        return files
    matches = [
        p for p in files
        if any(key in slugify(part) for part in p.relative_to(root).with_suffix("").parts)
    ]
    return matches or files


def pick_clip(gameplay_dir: Path, mood: str, rng: random.Random,
              clips: list[Path] | None = None) -> Path:
    if clips is None:
        clips = candidates(Path(gameplay_dir), VIDEO_EXTS, mood)
    if not clips:
        raise GameplayError(f"Không tìm thấy clip gameplay trong {gameplay_dir}")
    return rng.choice(clips)
