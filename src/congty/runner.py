"""Chạy một CLI thợ AI qua subprocess (prompt qua stdin, có timeout)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Protocol

from .config import Worker
from .quota import detect_limit

_CREATE_NO_WINDOW = 0x08000000


@dataclass
class RunResult:
    ok: bool
    output: str
    limit_until: datetime | None
    error: str | None
    duration: float


class Runner(Protocol):
    def __call__(self, worker: Worker, prompt: str, workdir: Path) -> RunResult: ...


def run_worker(worker: Worker, prompt: str, workdir: Path,
               now: Callable[[], datetime] = datetime.now) -> RunResult:
    start = time.monotonic()

    def elapsed() -> float:
        return time.monotonic() - start

    env = {**os.environ, **worker.env}
    command = list(worker.command)
    resolved = shutil.which(command[0], path=env.get("PATH"))
    if resolved is None:
        return RunResult(False, "", None, f"Không tìm thấy lệnh {command[0]}", elapsed())
    command[0] = resolved
    flags = _CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            command, input=prompt, cwd=workdir, env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=worker.timeout_seconds, creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        return RunResult(False, "", None, f"timeout {worker.timeout_seconds}s", elapsed())
    except FileNotFoundError:
        return RunResult(False, "", None, f"Không tìm thấy lệnh {command[0]}", elapsed())

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    output = stdout.rstrip()
    # Thành công thì chỉ xét stderr: truyện trong stdout có thể chứa chữ "quota"...
    text = stdout + "\n" + stderr if proc.returncode != 0 else stderr
    limit_until = detect_limit(worker, text, now())
    if limit_until is not None:
        return RunResult(False, output, limit_until, "hết hạn mức", elapsed())
    if proc.returncode != 0:
        return RunResult(False, output, None,
                         f"exit {proc.returncode}: {stderr[-500:]}", elapsed())
    return RunResult(True, output, None, None, elapsed())
