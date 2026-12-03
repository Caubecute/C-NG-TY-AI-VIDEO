"""Kho bí mật theo từng người dùng (token, khóa ứng dụng). Không bao giờ nằm trong repo,
không bao giờ trả ra qua API. Windows: mã hóa cả tệp bằng DPAPI; nơi khác: JSON, chế độ 600."""
from __future__ import annotations

import json
import os
import sys
import tempfile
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


CRYPTPROTECT_UI_FORBIDDEN = 0x1  # máy chủ chạy nền: không bao giờ hiện hộp thoại


class SecretsError(RuntimeError):
    """Lỗi tệp bí mật có thông báo tiếng Việt cho chủ dự án (tệp nào, phải làm gì)."""

    status = 500

    def __init__(self, path: Path, message: str):
        super().__init__(message)
        self.path = path


class SecretsCorrupt(SecretsError):
    """Tệp bí mật hỏng / không giải mã được (vd. đổi máy, đổi hồ sơ Windows)."""

    def __init__(self, path: Path):
        super().__init__(path,
                         f"Tệp bí mật bị hỏng hoặc không đọc được: {path}. "
                         "Hãy xóa tệp này, rồi nhập lại mã ứng dụng và kết nối lại các tài khoản.")


class SecretsBusy(SecretsError):
    """Windows: chương trình khác (diệt virus, sao lưu, đồng bộ) đang giữ tệp → PermissionError.
    Tệp vẫn tốt: không khuyên xóa, chỉ thử lại sau."""

    status = 503

    def __init__(self, path: Path):
        super().__init__(path,
                         f"Tệp bí mật đang bị chương trình khác giữ — thử lại sau ít phút: {path}")


def _win_api():  # pragma: no cover - chỉ chạy trên Windows
    import ctypes

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return crypt32, kernel32, ctypes.get_last_error


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32, get_last_error = _win_api()
    pblob = ctypes.POINTER(Blob)
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    # (vào, mô tả, entropy, dự phòng, lời nhắc, cờ, ra)
    fn.argtypes = [pblob, ctypes.c_void_p, pblob, ctypes.c_void_p, ctypes.c_void_p,
                   wintypes.DWORD, pblob]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data))
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    if not fn(ctypes.byref(src), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN,
              ctypes.byref(out)):
        raise OSError(f"DPAPI thất bại (mã lỗi {get_last_error()})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def dpapi_protect(data: bytes) -> bytes:
    return _dpapi(data, True)


def dpapi_unprotect(data: bytes) -> bytes:
    return _dpapi(data, False)


# Một khóa cho mỗi tệp (đường dẫn đã resolve), dùng chung cho mọi đối tượng SecretsStore
# trong tiến trình: request web, OAuth callback và bộ tải lên đều ghi token cùng lúc.
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(path), threading.Lock())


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
        self._lock = _lock_for(self.path)

    def _win(self) -> bool:
        return sys.platform == "win32"

    def _load(self) -> dict:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        except PermissionError:
            raise SecretsBusy(self.path) from None
        except OSError:
            raise SecretsCorrupt(self.path) from None
        try:
            if self._win() or self._protect is not None:
                raw = (self._unprotect or dpapi_unprotect)(raw)
            data = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError):  # DPAPI, UTF-8, JSON
            raise SecretsCorrupt(self.path) from None
        if not isinstance(data, dict):
            raise SecretsCorrupt(self.path)
        return data

    def _save(self, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if self._win() or self._protect is not None:
            raw = (self._protect or dpapi_protect)(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # mkstemp: tên riêng mỗi lần ghi, O_EXCL (không theo symlink có sẵn), quyền 600 từ đầu
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=self.path.name + ".",
                                   suffix=".tmp")
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            if isinstance(exc, PermissionError):
                raise SecretsBusy(self.path) from None
            raise

    def get(self, key: str) -> dict | None:
        with self._lock:
            v = self._load().get(key)
        return dict(v) if isinstance(v, dict) else None

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._load())

    def set(self, key: str, value: dict) -> None:
        with self._lock:
            data = self._load()
            data[key] = value
            self._save(data)

    def pop(self, key: str) -> dict | None:
        """Lấy rồi xóa trong một lần khóa (vd. `state` OAuth chỉ dùng được một lần)."""
        with self._lock:
            data = self._load()
            if key not in data:
                return None
            v = data.pop(key)
            self._save(data)
        return dict(v) if isinstance(v, dict) else None

    def delete(self, key: str) -> None:
        with self._lock:
            data = self._load()
            if key in data:
                del data[key]
                self._save(data)
