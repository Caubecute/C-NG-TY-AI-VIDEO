"""Đo hàng đăng và tốc độ dựng dọc với dữ liệu tạm. Không cần tài khoản hoặc mạng."""
from __future__ import annotations

import argparse
import random
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from congty.plugins.video.render import probe_media, render
from congty.plugins.video.subtitles import write_ass
from congty.plugins.video.tts import WordTiming
from congty.posting.outbox import due_posts
from congty.store import Store


def measure_queue(root: Path) -> float:
    with Store(root / "test.db") as store:
        db = store._conn
        with db:
            for account in range(1, 11):
                db.execute("INSERT INTO accounts (platform,remote_id,created_at)"
                           " VALUES ('youtube',?,0)", (str(account),))
                db.executemany(
                    "INSERT INTO posts (project_id,account_id,platform,kind,file,scheduled_at,"
                    "created_at,status,posted_at) VALUES (1,?,'youtube','short',?,?,0,?,?)",
                    ((account, f"file{i}", i, "da_dang" if i < 1000 else "cho",
                      i if i < 1000 else None) for i in range(2000)))
        times = []
        for _ in range(33):
            start = perf_counter()
            posts = due_posts(store, 1300, 0)
            times.append((perf_counter() - start) * 1000)
            if len(posts) != 10 or any(p.file != "file1000" for p in posts):
                raise RuntimeError("Chọn sai bài đầu hàng.")
        return median(times[2:])


def measure_video(root: Path) -> float:
    clip, audio, sub = root / "clip.mp4", root / "voice.mp3", root / "sub.ass"
    for source, path in (("testsrc2=size=1280x720:rate=25:duration=4", clip),
                         ("sine=frequency=440:duration=4", audio)):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, str(path)],
                       check=True, timeout=90)
    write_ass([WordTiming("Tiếng Việt có dấu", 0, 4)], sub, "short", label="Phần 1")
    times = []
    for _ in range(6):
        start = perf_counter()
        result = render(clip, random.Random(5), audio, sub, "short", root / "result.mp4")
        times.append(perf_counter() - start)
        w, h, duration, sound = probe_media(result)
        if (w, h) != (1080, 1920) or not sound or abs(duration - 4) > 0.3:
            raise RuntimeError("Bản dọc không đạt kiểm tra hình, tiếng hoặc thời lượng.")
    return median(times[1:])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", action="store_true", help="dựng thử bằng FFmpeg")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        print(f"Chọn bài đến hạn trong 20.000 bài · trung vị 31 lượt {measure_queue(root):.3f} ms")
        if args.video:
            print(f"Dựng video dọc 4 giây · trung vị 5 lượt {measure_video(root):.3f} giây")


if __name__ == "__main__":
    main()
