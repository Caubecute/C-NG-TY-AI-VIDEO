"""Kho bí mật theo từng người dùng (token, khóa ứng dụng). Không bao giờ nằm trong repo,
không bao giờ trả ra qua API. Windows: mã hóa cả tệp bằng DPAPI; nơi khác: JSON, chế độ 600."""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Callable


def default_path() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "congty" / "secrets.json"
    return Path.home() / ".config" / "congty" / "secrets.json"


def repo_root() -> Path | None:
    """Thư mục dự án chứa pyproject.toml, đi lên từ gói `congty` đang cài."""
    here = Path(__file__).resolve().parent
    for d in (here, *here.parents):
        if (d / "pyproject.toml").is_file():
            return d
    return None


def _dpapi(data: bytes, encrypt: bool) -> bytes:  # pragma: no cover - chỉ chạy trên Windows
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI thất bại")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def dpapi_protect(data: bytes) -> bytes:
    return _dpapi(data, True)


def dpapi_unprotect(data: bytes) -> bytes:
    return _dpapi(data, False)


class SecretsStore:
    def __init__(self, path: Path | None = None,
                 protect: Callable[[bytes], bytes] | None = None,
                 unprotect: Callable[[bytes], bytes] | None = None):
        p = Path(path) if path is not None else default_path()
        self.path = p.expanduser().resolve()
        root = repo_root()
        if root is not None and self.path.is_relative_to(root.resolve()):
            raise ValueError("Tệp bí mật không được nằm trong thư mục mã nguồn")
        self._protect = protect
        self._unprotect = unprotect
        self._lock = threading.Lock()

    def _win(self) -> bool:
        return sys.platform == "win32"

    def _load(self) -> dict:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        if self._win() or self._protect is not None:
            raw = (self._unprotect or dpapi_unprotect)(raw)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if self._win() or self._protect is not None:
            raw = (self._protect or dpapi_protect)(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def get(self, key: str) -> dict | None:
        with self._lock:
            v = self._load().get(key)
        return dict(v) if isinstance(v, dict) else None

    def set(self, key: str, value: dict) -> None:
        with self._lock:
            data = self._load()
            data[key] = value
            self._save(data)

    def delete(self, key: str) -> None:
        with self._lock:
            data = self._load()
            if key in data:
                del data[key]
                self._save(data)
