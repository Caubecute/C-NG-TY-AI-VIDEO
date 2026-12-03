"""Kiểm tra môi trường trước khi nhận việc: clip gameplay, ffmpeg/ffprobe, edge-tts."""
from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

from congty.plugins.video.gameplay import VIDEO_EXTS
from congty.plugins.video.render import FFMPEG_HINT

_which = shutil.which


def _has_edge_tts() -> bool:
    try:
        return importlib.util.find_spec("edge_tts") is not None
    except (ImportError, ValueError):
        return False


def _has_clip(gameplay_dir: Path) -> bool:
    gameplay_dir = Path(gameplay_dir)
    return gameplay_dir.is_dir() and any(
        p.is_file() and p.suffix.lower() in VIDEO_EXTS for p in gameplay_dir.rglob("*"))


def check_environment(company) -> list[str]:
    problems: list[str] = []
    gp = Path(company.video.gameplay_dir)
    if not _has_clip(gp):
        problems.append(f"Chưa có clip gameplay trong {gp}: bỏ vài file .mp4/.mkv/.mov "
                        "vào thư mục này rồi chạy lại.")
    for tool in ("ffmpeg", "ffprobe"):
        if _which(tool) is None:
            problems.append(f"Chưa có {tool}: {FFMPEG_HINT}.")
    if not _has_edge_tts():
        problems.append("Chưa có edge-tts (tạo giọng đọc): chạy `pip install edge-tts` "
                        "rồi chạy lại.")
    return problems
