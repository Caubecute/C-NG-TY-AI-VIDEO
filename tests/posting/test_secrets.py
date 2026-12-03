import json
import os
import stat
import sys
from pathlib import Path

import pytest

import congty
from congty import secrets_store
from congty.secrets_store import SecretsStore


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX")
def test_secrets_roundtrip_and_mode_600(tmp_path):
    s = SecretsStore(tmp_path / "d" / "secrets.json")
    assert s.get("a") is None
    s.set("a", {"x": "1"})
    s.set("b", {"y": "ü"})
    assert s.get("a") == {"x": "1"} and s.get("b") == {"y": "ü"}
    assert stat.S_IMODE(os.stat(s.path).st_mode) == 0o600
    assert not list(s.path.parent.glob("*.tmp"))
    s.delete("a")
    s.delete("không-có")
    assert SecretsStore(s.path).get("a") is None and SecretsStore(s.path).get("b") == {"y": "ü"}


def test_secrets_dpapi_path_used_on_win32(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    calls = []

    def prot(b):
        calls.append("p")
        return b"ENC" + bytes(x ^ 0x5A for x in b)

    def unprot(b):
        calls.append("u")
        assert b.startswith(b"ENC")
        return bytes(x ^ 0x5A for x in b[3:])

    s = SecretsStore(tmp_path / "secrets.json", protect=prot, unprotect=unprot)
    s.set("app:youtube", {"client_secret": "SUPERSECRET"})
    raw = s.path.read_bytes()
    assert b"SUPERSECRET" not in raw and raw.startswith(b"ENC")
    assert s.get("app:youtube") == {"client_secret": "SUPERSECRET"}
    assert "p" in calls and "u" in calls


def test_secrets_refuses_repo_path():
    root = Path(congty.__file__).resolve().parent
    while not (root / "pyproject.toml").is_file():
        root = root.parent
    with pytest.raises(ValueError):
        SecretsStore(root / "secrets.json")
    with pytest.raises(ValueError):
        SecretsStore(root / "sub" / ".." / "x" / "secrets.json")


def test_default_path_per_platform(monkeypatch, tmp_path):
    monkeypatch.undo()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert secrets_store.default_path() == tmp_path / "congty" / "secrets.json"
    monkeypatch.setattr(sys, "platform", "linux")
    assert secrets_store.default_path() == Path.home() / ".config" / "congty" / "secrets.json"


# ---------------------------------------------------------------- Q4: nhiều luồng ghi, tệp tạm, tệp hỏng, DPAPI
def test_concurrent_writers_share_lock_no_lost_updates(tmp_path):
    import threading

    path = tmp_path / "secrets.json"
    errors = []

    def worker(n):
        s = SecretsStore(path)  # mỗi luồng một đối tượng riêng, như mỗi request web
        try:
            for i in range(25):
                s.set(f"k{n}-{i}", {"v": str(i)})
        except Exception as exc:  # pragma: no cover - chỉ khi hỏng
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data) == 8 * 25
    assert not list(tmp_path.glob("*.tmp"))


def test_pop_is_atomic_single_use(tmp_path):
    s = SecretsStore(tmp_path / "secrets.json")
    s.set("a", {"x": "1"})
    assert s.pop("a") == {"x": "1"}
    assert s.pop("a") is None and s.get("a") is None


def test_keys_lists_entries(tmp_path):
    s = SecretsStore(tmp_path / "secrets.json")
    assert s.keys() == []
    s.set("b", {})
    s.set("a", {})
    assert sorted(s.keys()) == ["a", "b"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink")
def test_preexisting_tmp_symlink_not_followed(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("nguyên vẹn", encoding="utf-8")
    d = tmp_path / "d"
    d.mkdir()
    (d / "secrets.json.tmp").symlink_to(victim)
    s = SecretsStore(d / "secrets.json")
    s.set("a", {"token": "SECRET-TOKEN"})
    assert victim.read_text(encoding="utf-8") == "nguyên vẹn"
    assert s.get("a") == {"token": "SECRET-TOKEN"}
    assert stat.S_IMODE(os.stat(s.path).st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX mode")
def test_tmp_file_is_0600_before_any_write(tmp_path, monkeypatch):
    d = tmp_path / "d"
    d.mkdir()
    loose = d / "secrets.json.tmp"
    loose.write_bytes(b"")
    os.chmod(loose, 0o644)
    modes = []
    real_fdopen = os.fdopen

    def spy_fdopen(fd, *a, **k):
        modes.append(stat.S_IMODE(os.fstat(fd).st_mode))
        return real_fdopen(fd, *a, **k)

    monkeypatch.setattr(secrets_store.os, "fdopen", spy_fdopen)
    SecretsStore(d / "secrets.json").set("a", {"token": "SECRET"})
    assert modes and all(m == 0o600 for m in modes)


@pytest.mark.parametrize("content", [b"\xff\xfe\x00rac", b"{not json", b"[1, 2]"])
def test_corrupt_file_raises_clear_error(tmp_path, content):
    path = tmp_path / "secrets.json"
    path.write_bytes(content)
    s = SecretsStore(path)
    for call in (lambda: s.get("a"), lambda: s.set("a", {"x": "1"}), lambda: s.delete("a")):
        with pytest.raises(secrets_store.SecretsCorrupt) as ei:
            call()
        msg = str(ei.value)
        assert str(s.path) in msg and "xóa" in msg and "kết nối lại" in msg
        assert "Traceback" not in msg
    assert path.read_bytes() == content  # không ghi đè tệp hỏng


def test_undecryptable_file_raises_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    def unprot(b):
        raise OSError("DPAPI thất bại (mã lỗi 13)")

    path = tmp_path / "secrets.json"
    path.write_bytes(b"ENC...")
    s = SecretsStore(path, protect=lambda b: b, unprotect=unprot)
    with pytest.raises(secrets_store.SecretsCorrupt) as ei:
        s.get("app:youtube")
    assert str(s.path) in str(ei.value)


class _FakeFn:
    def __init__(self, result=0):
        self.result = result
        self.calls = []
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        self.calls.append(args)
        return self.result


def test_dpapi_flags_signatures_and_error_code(monkeypatch):
    class Crypt32:
        CryptProtectData = _FakeFn(0)
        CryptUnprotectData = _FakeFn(0)

    class Kernel32:
        LocalFree = _FakeFn(None)

    monkeypatch.setattr(secrets_store, "_win_api",
                        lambda: (Crypt32, Kernel32, lambda: 1234))
    for fn, name in ((secrets_store.dpapi_protect, "CryptProtectData"),
                     (secrets_store.dpapi_unprotect, "CryptUnprotectData")):
        with pytest.raises(OSError) as ei:
            fn(b"du lieu")
        assert "1234" in str(ei.value)
        f = getattr(Crypt32, name)
        assert f.argtypes is not None and len(f.argtypes) == 7 and f.restype is not None
        assert f.calls[-1][5] == secrets_store.CRYPTPROTECT_UI_FORBIDDEN == 0x1
    assert Kernel32.LocalFree.calls == []  # thất bại: không giải phóng con trỏ NULL


def test_locked_file_on_read_is_busy_not_corrupt(tmp_path, monkeypatch):
    """Windows: chương trình khác (diệt virus, sao lưu) giữ tệp → PermissionError. Không
    khuyên xóa tệp (xóa sẽ mất mọi tài khoản), chỉ bảo thử lại sau."""
    path = tmp_path / "secrets.json"
    s = SecretsStore(path)
    s.set("a", {"x": "1"})
    before = path.read_bytes()
    real = Path.read_bytes

    def locked(self):
        if self == path:
            raise PermissionError(13, "The process cannot access the file")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    for call in (lambda: s.get("a"), lambda: s.set("a", {"x": "2"}), lambda: s.delete("a")):
        with pytest.raises(secrets_store.SecretsBusy) as ei:
            call()
        assert not isinstance(ei.value, secrets_store.SecretsCorrupt)
        assert isinstance(ei.value, secrets_store.SecretsError)
        msg = str(ei.value)
        assert "đang bị chương trình khác giữ" in msg and "thử lại sau ít phút" in msg
        assert "xóa" not in msg.lower() and str(path) in msg
    monkeypatch.undo()
    assert path.read_bytes() == before


def test_locked_file_on_replace_is_busy(tmp_path, monkeypatch):
    path = tmp_path / "secrets.json"
    s = SecretsStore(path)
    s.set("a", {"x": "1"})

    def locked(src, dst):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(secrets_store.os, "replace", locked)
    with pytest.raises(secrets_store.SecretsBusy):
        s.set("a", {"x": "2"})
    monkeypatch.undo()
    assert s.get("a") == {"x": "1"} and not list(tmp_path.glob("*.tmp"))
