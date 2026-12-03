"""Kiểm tra kỹ thuật thành phẩm video (spec 7.3.5): đủ file, thời lượng, độ phân giải."""
from __future__ import annotations

from pathlib import Path

from congty.plugins.video.render import _run, probe_video

LONG_SIZE = (1920, 1080)
SHORT_SIZE = (1080, 1920)


def _has_audio(path: Path) -> bool:
    r = _run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
              "stream=codec_type", "-of", "csv=p=0", str(path)], 60)
    return r.returncode == 0 and "audio" in r.stdout


def _check_one(path: Path, size: tuple[int, int]) -> str | None:
    if not path.is_file():
        return f"Thiếu video {path.name}"
    if path.stat().st_size <= 0:
        return f"Video {path.name} rỗng (0 byte)"
    try:
        w, h, dur = probe_video(path)
    except Exception as e:  # noqa: BLE001 - báo lại thành lý do
        return f"Không đọc được video {path.name}: {e}"
    if dur <= 0:
        return f"Video {path.name} có thời lượng 0 giây"
    if (w, h) != size:
        return f"Video {path.name} sai độ phân giải: {w}x{h}, cần {size[0]}x{size[1]}"
    if not _has_audio(path):
        return f"Video {path.name} không có âm thanh"
    return None


def check_outputs(folder: Path) -> list[str]:
    """Danh sách lỗi (rỗng nếu đạt): ban_dai.mp4 và một phan_XX.mp4 cho mỗi kich_ban/phan_XX.md."""
    folder = Path(folder)
    video = folder / "video"
    jobs = [(video / "ban_dai.mp4", LONG_SIZE)]
    for part in sorted((folder / "kich_ban").glob("phan_*.md")):
        jobs.append((video / f"{part.stem}.mp4", SHORT_SIZE))
    return [msg for path, size in jobs if (msg := _check_one(path, size))]
