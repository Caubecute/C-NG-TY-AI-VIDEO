"""Khóa toàn cục của engine: tại một thời điểm chỉ một tiến trình được chạy tiếp dự án.

`phuc-vu` giữ khóa suốt lúc chạy; `giao`/`duyet`/`chay`/`thu-lai` giữ khóa trong lúc chạy.
Hệ điều hành tự nhả khóa khi tiến trình chết (kể cả tắt máy), nên không có khóa "treo".
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


class EngineLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._fd: int | None = None

    def try_acquire(self) -> bool:
        """Thử lấy khóa, không chờ. True nếu lấy được (hoặc đang giữ sẵn)."""
        if self._fd is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            os.close(fd)
