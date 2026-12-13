"""ffmpeg rendering: loop gameplay under narration with burned-in subtitles."""
from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


FFMPEG_HINT = "chạy `winget install Gyan.FFmpeg` rồi mở lại cửa sổ dòng lệnh"


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=_FLAGS,
        )
    except FileNotFoundError:
        raise RuntimeError(f"Chưa có {cmd[0]}: {FFMPEG_HINT}") from None


def probe_duration(path: Path) -> float:
    r = _run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        60,
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe lỗi với {path}: {r.stderr[-800:]}")
    try:
        return float(r.stdout.strip())
    except ValueError:
        raise RuntimeError(f"Không đọc được thời lượng của {path}") from None


def probe_media(path: Path) -> tuple[int, int, float, bool]:
    """Đọc cả hình, thời lượng và âm thanh bằng một lần gọi ffprobe."""
    r = _run(["ffprobe", "-v", "error", "-show_entries",
              "stream=codec_type,width,height:format=duration", "-of", "json", str(path)], 60)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe lỗi với {path}: {r.stderr[-800:]}")
    try:
        info = json.loads(r.stdout)
        streams = info["streams"]
        video = next(s for s in streams if s["codec_type"] == "video")
        duration = float(info["format"]["duration"])
        if not math.isfinite(duration):
            raise ValueError
        audio = any(s["codec_type"] == "audio" for s in streams)
        return int(video["width"]), int(video["height"]), duration, audio
    except (KeyError, TypeError, ValueError, StopIteration):
        raise RuntimeError(f"Không đọc được thông tin video {path}") from None


def probe_video(path: Path) -> tuple[int, int, float]:
    return probe_media(path)[:3]


def _escape_filter_path(path: Path) -> str:
    s = str(path).replace("\\", "/").replace(":", r"\:")
    return f"'{s}'" if " " in s else s


def _music_filter(duration: float, music_volume_db: float) -> str:
    """Nhạc: chỉnh âm lượng, mờ vào 2 s / mờ ra 3 s, tự hạ khi có giọng đọc rồi trộn với giọng."""
    fade_d = min(3.0, duration)
    fade_st = max(0.0, duration - fade_d)
    return (
        "[1:a]asplit=2[vo1][vo2];"
        f"[2:a]volume={music_volume_db:g}dB,afade=t=in:st=0:d=2,"
        f"afade=t=out:st={fade_st:.3f}:d={fade_d:g}[mu];"
        "[mu][vo1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
        "[vo2][duck]amix=inputs=2:duration=first:normalize=0[aout]"
    )


def build_ffmpeg_cmd(
    clip: Path,
    clip_start: float,
    audio: Path,
    ass: Path,
    duration: float,
    layout: Literal["long", "short"],
    out: Path,
    music: Path | None = None,
    music_volume_db: float = -18.0,
) -> list[str]:
    ass_f = _escape_filter_path(ass)
    if layout == "long":
        vf = f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,ass={ass_f}"
    else:
        vf = f"scale=-2:1920,crop=1080:1920,ass={ass_f}"
    head = ["ffmpeg", "-y", "-stream_loop", "-1", "-ss", f"{clip_start:.3f}", "-i", str(clip),
            "-i", str(audio)]
    if music is None:
        mid = ["-t", f"{duration:.3f}", "-map", "0:v", "-map", "1:a"]
    else:
        head += ["-stream_loop", "-1", "-i", str(music)]
        mid = ["-t", f"{duration:.3f}",
               "-filter_complex", _music_filter(duration, music_volume_db),
               "-map", "0:v", "-map", "[aout]"]
    return head + mid + [
        "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", str(out),
    ]


def render(
    clip: Path,
    rng: random.Random,
    audio: Path,
    ass: Path,
    layout: Literal["long", "short"],
    out: Path,
    music: Path | None = None,
    music_volume_db: float = -18.0,
) -> Path:
    duration = probe_duration(audio)
    clip_dur = probe_duration(clip)
    start = rng.uniform(0, max(0.0, clip_dur - duration))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Không để giao diện và hàng đăng nhìn thấy video đang ghi dở.
    with tempfile.TemporaryDirectory(dir=out.parent, prefix="_dung_") as work:
        draft = Path(work) / out.name
        cmd = build_ffmpeg_cmd(clip, start, audio, ass, duration, layout, draft,
                               music, music_volume_db)
        r = _run(cmd, 3600)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg lỗi: {r.stderr[-800:]}")
        draft.replace(out)
    return out
