"""Mốc dựng từng tệp. Chỉ ghi sau khi FFmpeg đã thay tệp đích thành công."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from congty.engine_parts import write_json_atomic

STATE_FILE = "_tien_do.json"


def digest(*values) -> str:
    data = json.dumps(values, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def stamp(path: Path) -> list[int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return [stat.st_size, stat.st_mtime_ns] if stat.st_size else None


def read_batch(folder: Path) -> dict:
    try:
        data = json.loads((folder / "video" / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass(frozen=True)
class Job:
    name: str
    text: str
    layout: Literal["long", "short"]
    label: str | None
    key: str


class Batch:
    def __init__(self, folder: Path, jobs: list[Job]):
        self.root = folder / "video"
        self.total = len(jobs)
        self.focus = jobs[0].name if len(jobs) == 1 else None
        self.completed: dict[str, dict] = {}
        self.pending: list[Job] = []
        saved = read_batch(folder).get("files")
        self.others = {}
        if self.focus and isinstance(saved, dict):
            self.others = {name: data for name, data in saved.items() if name != self.focus}
        for job in jobs:
            old = saved.get(job.name) if isinstance(saved, dict) else None
            if (isinstance(old, dict) and old.get("key") == job.key and old.get("stamp")
                    and old["stamp"] == stamp(self.target(job))
                    and ("srt" not in old or old["srt"] == stamp(self.target(job).with_suffix(".srt")))):
                self.completed[job.name] = old
            else:
                self.pending.append(job)
        self.reused = len(self.completed)

    def target(self, job: Job) -> Path:
        return self.root / f"{job.name}.mp4"

    def save(self, current: str | None = None) -> None:
        progress = {"total": self.total, "done": len(self.completed),
                    "reused": self.reused, "current": current, "focus": self.focus}
        write_json_atomic(self.root / STATE_FILE,
                          {"files": self.others | self.completed, "progress": progress})

    def finish(self, job: Job) -> None:
        target = self.target(job)
        self.completed[job.name] = {"key": job.key, "stamp": stamp(target),
                                    "srt": stamp(target.with_suffix(".srt"))}
        self.save()
