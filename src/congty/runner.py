"""Chạy một CLI thợ AI qua subprocess (prompt qua stdin, có timeout)."""
from __future__ import annotations

import os
import shutil
import signal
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
SHORT_STDOUT = 300  # stdout ngắn hơn: có thể là thông báo hết hạn mức


@dataclass
class RunResult:
    ok: bool
    output: str
    limit_until: datetime | None
    error: str | None
    duration: float


class Runner(Protocol):
    def __call__(self, worker: Worker, prompt: str, workdir: Path) -> RunResult: ...


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, creationflags=_CREATE_NO_WINDOW)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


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
    if not Path(workdir).is_dir():
        return RunResult(False, "", None, f"Không tìm thấy thư mục làm việc {workdir}", elapsed())
    win = sys.platform == "win32"
    try:
        proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=workdir, env=env, text=True, encoding="utf-8", errors="replace",
            creationflags=_CREATE_NO_WINDOW if win else 0,
            start_new_session=not win,
        )
    except FileNotFoundError:
        return RunResult(False, "", None, f"Không tìm thấy lệnh {command[0]}", elapsed())
    except OSError as e:
        return RunResult(False, "", None, f"lỗi chạy lệnh: {e}", elapsed())
    try:
        stdout, stderr = proc.communicate(input=prompt, timeout=worker.timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        return RunResult(False, "", None, f"timeout {worker.timeout_seconds}s", elapsed())
    except OSError as e:
        _kill_tree(proc)
        return RunResult(False, "", None, f"lỗi chạy lệnh: {e}", elapsed())
    returncode = proc.returncode
    stdout = stdout or ""
    stderr = stderr or ""
    output = stdout.rstrip()
    # Thành công thì chỉ xét stderr: truyện trong stdout có thể chứa chữ "quota"...
    # trừ khi stdout rất ngắn (CLI có thể in báo hết hạn mức ra stdout và thoát 0).
    if returncode != 0 or len(stdout.strip()) < SHORT_STDOUT:
        text = stdout + "\n" + stderr
    else:
        text = stderr
    limit_until = detect_limit(worker, text, now())
    if limit_until is not None:
        return RunResult(False, output, limit_until, "hết hạn mức", elapsed())
    if returncode != 0:
        return RunResult(False, output, None,
                         f"exit {returncode}: {(stderr.strip() or stdout.strip())[-500:]}", elapsed())
    return RunResult(True, output, None, None, elapsed())
